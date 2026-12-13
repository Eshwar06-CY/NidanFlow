import asyncio
import logging
import time
from typing import Optional

from google import genai
from google.genai import types

from config import settings
from schemas.consultation import (
    FieldProvenanceEntry,
    GeminiClinicalExtraction,
    GeminiClinicalExtractionResponse,
)
from schemas.speaker import ClinicalProvenance, RoleAttributedSegment
from services.clinical.base import ClinicalExtractorProvider
from services.exceptions import (
    ProviderAuthError,
    ProviderNotConfiguredError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
)

logger = logging.getLogger(__name__)

FALLBACK_EXTRACTION_MODELS = ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite")

CLINICAL_EXTRACTION_SYSTEM_PROMPT = """You are a clinical documentation extraction assistant for NidanFlow.
Follow these strict clinical safety rules:
1. Extract information ONLY from the provided consultation transcript.
2. NEVER invent medicines that were not explicitly spoken.
3. NEVER infer or guess missing dosages.
4. NEVER infer or guess missing medication durations.
5. NEVER convert a provisional assessment into a confirmed diagnosis.
6. DO NOT generate new treatment recommendations.
7. Preserve doctor corrections and self-corrections (use the latest corrected value).
8. Flag ambiguous medicine names in low_confidence_fields and set confidence_status to NEEDS_REVIEW.
9. Flag ambiguous numerical values (e.g., unclear dosage, duration, or vitals) in low_confidence_fields.
10. Mark uncertain or incomplete clinical information for doctor review with clarification_required=true.
11. If any field is unavailable or uncertain, return null (or empty list) rather than guessing.
12. For patient_summary_kn, patient_summary_hi, and patient_summary_en, write a clear, warm, patient-friendly explanation covering ONLY the patient's spoken complaint, clinician-confirmed assessment, and spoken DOCTOR instructions (no new medicines, diagnoses, precautions, or lifestyle advice). Keep patient_summary_en consistent in meaning with patient_summary_kn / patient_summary_hi. NEVER include dietary, lifestyle, or medication instructions spoken by UNKNOWN, PATIENT, ATTENDANT, or CAREGIVER speakers in patient_summary_kn, patient_summary_hi, patient_summary_en, or patient_advice. If no DOCTOR segments are present, set patient_summary_kn, patient_summary_hi, patient_summary_en, and patient_advice to null.
13. When role-attributed segments are provided ([segment_id | speaker_id | ROLE=...]), strictly enforce role boundaries:
   - DOCTOR segments may populate clinical_assessment, doctor_measured vitals, current prescription items, diet/lifestyle advice, and follow-up.
   - PATIENT segments may populate chief_complaint, symptom_duration, medical_history, historical_medications, allergies, and patient_reported vitals. Patient-mentioned or historical medications must NEVER enter current prescription.
   - ATTENDANT and CAREGIVER segments may populate caregiver_context and medical_history, NEVER current prescription or doctor orders.
   - UNKNOWN segments must NEVER be silently attributed to DOCTOR and must NEVER enter prescription or patient_summary; list any clinically relevant unassigned statements (including dietary advice and medication instructions) in unassigned_clinical_flags.
   - Retain source_segment_ids, source_speaker_id, source_role, and attribution_status in provenance for prescriptions and attributed vitals. If the doctor explicitly says they are NOT prescribing a previously mentioned medication, do NOT include it in prescription.
14. For prescription_intent, classify strictly as:
   - PRESCRIBED: when one or more doctor-attributed prescription items are extracted.
   - NO_MEDICATION_PRESCRIBED: ONLY when a DOCTOR explicitly states that no medication is needed or prescribed (e.g., "no medicines needed", "no medication required", "you don't need any tablets"). You MUST provide the exact doctor quote in no_medication_decision_evidence and doctor-attributed provenance in no_medication_decision_provenance. NEVER infer NO_MEDICATION_PRESCRIBED merely from an empty prescription list, clinical_assessment, or general patient_advice.
   - NOT_YET_DOCUMENTED: for patient-only or caregiver-only consultations, or when the doctor speaks without prescribing medication and without explicitly stating that no medication is needed."""


class GeminiClinicalExtractor(ClinicalExtractorProvider):
    """Google Gen AI SDK clinical extractor using Pydantic structured output."""

    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None):
        self.api_key = (api_key if api_key is not None else settings.GEMINI_API_KEY).strip()
        self.model = (model if model is not None else settings.GEMINI_MODEL).strip() or "gemini-3.8-flash"

    @staticmethod
    def format_role_attributed_prompt(
        transcript: str,
        detected_language: str,
        role_attributed_segments: Optional[list[RoleAttributedSegment]] = None,
        language_preference: str = "auto",
    ) -> str:
        pref_line = (
            f"Requested patient summary language: {language_preference}\n"
            if language_preference and language_preference != "auto"
            else ""
        )
        if role_attributed_segments:
            lines = []
            for seg in role_attributed_segments:
                ts = (
                    f"{seg.start_time:.2f}s-{seg.end_time:.2f}s"
                    if seg.start_time is not None and seg.end_time is not None
                    else "time-unavailable"
                )
                spk = seg.speaker_id or "unidentified"
                lines.append(
                    f"[{seg.segment_id} | {ts} | {spk} | ROLE={seg.assigned_role.value} | STATUS={seg.attribution_status.value}] {seg.text}"
                )
            formatted_segments = "\n".join(lines)
            return (
                f"Detected language: {detected_language}\n"
                f"{pref_line}"
                f"Role-attributed consultation segments (clinician-confirmed mapping):\n"
                f"{formatted_segments}"
            )
        return (
            f"Detected language: {detected_language}\n"
            f"{pref_line}"
            f"Consultation transcript:\n{transcript.strip()}"
        )

    async def extract(
        self,
        transcript: str,
        detected_language: str,
        role_attributed_segments: Optional[list[RoleAttributedSegment]] = None,
        language_preference: str = "auto",
    ) -> GeminiClinicalExtraction:
        if not self.api_key:
            raise ProviderNotConfiguredError(
                "GEMINI_API_KEY is not configured. Set GEMINI_API_KEY in the backend environment to enable clinical extraction."
            )

        if not transcript or not transcript.strip():
            raise ProviderResponseError("Cannot extract clinical data from an empty transcript.")

        client = genai.Client(
            api_key=self.api_key,
            http_options=types.HttpOptions(timeout=int(settings.PROVIDER_TIMEOUT_SECONDS * 1000)),
        )
        prompt = self.format_role_attributed_prompt(
            transcript=transcript,
            detected_language=detected_language,
            role_attributed_segments=role_attributed_segments,
            language_preference=language_preference,
        )

        models_to_try = [self.model]
        for fb in FALLBACK_EXTRACTION_MODELS:
            if fb not in models_to_try:
                models_to_try.append(fb)

        response = None
        last_error = None
        used_model = self.model

        for model_candidate in models_to_try:
            start_time = time.perf_counter()
            used_model = model_candidate
            logger.info(
                "Attempting Gemini clinical extraction: model=%s, transcript_chars=%d, segments_count=%d",
                model_candidate,
                len(transcript),
                len(role_attributed_segments) if role_attributed_segments else 0,
            )
            try:
                response = await asyncio.to_thread(
                    client.models.generate_content,
                    model=model_candidate,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=CLINICAL_EXTRACTION_SYSTEM_PROMPT,
                        response_mime_type="application/json",
                        response_schema=GeminiClinicalExtractionResponse,
                        temperature=0.1,
                    ),
                )
                duration_ms = int((time.perf_counter() - start_time) * 1000)
                logger.info(
                    "Gemini extraction response received in %d ms: model=%s",
                    duration_ms,
                    model_candidate,
                )
                break
            except Exception as exc:
                duration_ms = int((time.perf_counter() - start_time) * 1000)
                message = str(exc).lower()
                logger.warning(
                    "Gemini extraction attempt failed after %d ms: model=%s, error_type=%s, message=%s",
                    duration_ms,
                    model_candidate,
                    type(exc).__name__,
                    str(exc),
                )
                last_error = exc

                if "api key" in message or "unauthorized" in message or "permission" in message or "401" in message or "403" in message:
                    raise ProviderAuthError("Gemini API authentication failed. Check GEMINI_API_KEY.") from exc

                if model_candidate != models_to_try[-1]:
                    continue

        if response is None:
            message = str(last_error).lower() if last_error else ""
            if "api key" in message or "unauthorized" in message or "permission" in message or "401" in message or "403" in message:
                raise ProviderAuthError("Gemini API authentication failed. Check GEMINI_API_KEY.") from last_error
            if "429" in message or "quota" in message or "rate" in message:
                raise ProviderRateLimitError("Gemini API rate limit exceeded. Please retry shortly.") from last_error
            if "timeout" in message or "timed out" in message or "deadline_exceeded" in message or "504" in message:
                raise ProviderTimeoutError("Gemini clinical extraction request timed out.") from last_error
            if "503" in message or "unavailable" in message or "high demand" in message:
                raise ProviderResponseError("Gemini model is temporarily experiencing high demand (HTTP 503). Please retry.") from last_error
            if "additionalproperties" in message or "schema" in message:
                raise ProviderResponseError(f"Gemini API schema rejection: {type(last_error).__name__}.") from last_error
            raise ProviderResponseError("Gemini clinical extraction failed.") from last_error

        raw_text = getattr(response, "text", None)
        if not raw_text:
            raise ProviderResponseError("Gemini returned an empty response.")

        try:
            wire_response = GeminiClinicalExtractionResponse.model_validate_json(raw_text)
        except Exception as exc:
            logger.error("Gemini structured output failed wire schema validation: %s", type(exc).__name__)
            raise ProviderResponseError("Gemini returned malformed structured clinical output.") from exc

        provenance_dict: dict[str, ClinicalProvenance] = {}
        for entry in wire_response.field_provenance:
            fn = entry.field_name.strip() if entry.field_name else ""
            if not fn:
                logger.error("Encountered empty field_name in Gemini field_provenance entry.")
                raise ProviderResponseError("Gemini returned invalid field provenance with an empty field_name.")
            if fn in provenance_dict:
                logger.error("Duplicate field_name '%s' detected in Gemini field_provenance.", fn)
                raise ProviderResponseError(f"Gemini returned duplicate field provenance for field: '{fn}'.")
            provenance_dict[fn] = entry.provenance

        return GeminiClinicalExtraction(
            chief_complaint=wire_response.chief_complaint,
            vernacular_transcript=wire_response.vernacular_transcript,
            english_transcript=wire_response.english_transcript,
            symptom_duration=wire_response.symptom_duration,
            vitals_detected=wire_response.vitals_detected,
            clinical_assessment=wire_response.clinical_assessment,
            prescription=wire_response.prescription,
            prescription_intent=wire_response.prescription_intent,
            no_medication_decision_evidence=wire_response.no_medication_decision_evidence,
            no_medication_decision_provenance=wire_response.no_medication_decision_provenance,
            patient_advice=wire_response.patient_advice,
            patient_summary_kn=wire_response.patient_summary_kn,
            patient_summary_hi=wire_response.patient_summary_hi,
            patient_summary_en=wire_response.patient_summary_en,
            low_confidence_fields=wire_response.low_confidence_fields,
            missing_fields=wire_response.missing_fields,
            clarification_required=wire_response.clarification_required,
            source_evidence=wire_response.source_evidence,
            historical_medications=wire_response.historical_medications,
            allergies=wire_response.allergies,
            medical_history=wire_response.medical_history,
            caregiver_context=wire_response.caregiver_context,
            unassigned_clinical_flags=wire_response.unassigned_clinical_flags,
            field_provenance=provenance_dict,
        )
