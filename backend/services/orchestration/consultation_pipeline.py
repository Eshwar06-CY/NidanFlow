import uuid
from typing import Optional

from config import settings
from schemas.consultation import (
    ClinicalNoteOut,
    ConsultationProcessResponse,
    GeminiClinicalExtraction,
    PatientSummaryOut,
)
from schemas.prescription import PrescriptionIntent
from schemas.speaker import RoleAttributedSegment, SpeakerRole
from services.clinical.base import ClinicalExtractorProvider
from services.clinical.gemini_extractor import GeminiClinicalExtractor
from services.clinical.validator import (
    ClinicalValidationEngine,
    DeterministicValidationResult,
)
from services.exceptions import ProviderNotConfiguredError
from services.speech.base import SpeechToTextProvider
from services.speech.sarvam_stt import SarvamSTTProvider


def _normalize_summary_language(detected_language: str, requested_language: str) -> str:
    req = (requested_language or "").strip().lower()
    if req and req != "auto":
        if req.startswith("hi"):
            return "hi"
        if req.startswith("kn"):
            return "kn"
        if req.startswith("en"):
            return "en"

    det = (detected_language or "").strip().lower()
    if det.startswith("hi"):
        return "hi"
    if det.startswith("kn"):
        return "kn"
    if det.startswith("en"):
        return "en"
    return "kn"


def build_consultation_process_response(
    *,
    consultation_id: str,
    transcript: str,
    detected_language: str,
    extraction: GeminiClinicalExtraction,
    validation: DeterministicValidationResult,
    language_preference: str = "auto",
    role_attributed_segments: Optional[list[RoleAttributedSegment]] = None,
    speaker_mapping_confirmed: bool = False,
) -> ConsultationProcessResponse:
    """Build a speaker-safe, schema-complete ConsultationProcessResponse."""
    role_segments = role_attributed_segments or []
    has_doctor_speech = any(
        getattr(seg, "assigned_role", None) == SpeakerRole.DOCTOR
        for seg in role_segments
    )
    if not role_segments:
        has_doctor_speech = bool(
            extraction.clinical_assessment
            or extraction.prescription
            or extraction.patient_advice
        )

    prescription_intent = validation.prescription_intent
    no_medication_prescribed = (
        prescription_intent == PrescriptionIntent.NO_MEDICATION_PRESCRIBED
    )

    summary_lang = _normalize_summary_language(detected_language, language_preference)
    has_unassigned_or_unknown = bool(validation.unassigned_clinical_flags) or any(
        getattr(seg, "assigned_role", None) == SpeakerRole.UNKNOWN
        for seg in role_segments
    )

    missing_fields = list(validation.missing_fields)
    clarification_required = validation.clarification_required

    if not has_doctor_speech:
        if has_unassigned_or_unknown:
            english_summary = (
                "Patient information captured. Clinical instructions are awaiting speaker "
                "verification and clinician review."
            )
            if summary_lang == "hi":
                localized_summary = (
                    "रोगी की जानकारी दर्ज की गई है। नैदानिक निर्देश स्पीकर सत्यापन और "
                    "डॉक्टर की समीक्षा की प्रतीक्षा कर रहे हैं।"
                )
                actual_summary_lang = "hi"
            elif summary_lang == "kn":
                localized_summary = (
                    "ರೋಗಿಯ ಮಾಹಿತಿಯನ್ನು ದಾಖಲಿಸಲಾಗಿದೆ. ಚಿಕಿತ್ಸಾ ಸೂಚನೆಗಳು ಸ್ಪೀಕರ್ ಪರಿಶೀಲನೆ "
                    "ಮತ್ತು ವೈದ್ಯರ ವಿಮರ್ಶೆಗೆ ಬಾಕಿ ಇವೆ."
                )
                actual_summary_lang = "kn"
            else:
                localized_summary = english_summary
                actual_summary_lang = "en"
        else:
            english_summary = (
                "Doctor assessment pending. Summary will be available after assessment."
            )
            if summary_lang == "hi":
                localized_summary = "डॉक्टर का मूल्यांकन प्रतीक्षित है। सारांश मूल्यांकन के बाद उपलब्ध होगा।"
                actual_summary_lang = "hi"
            elif summary_lang == "kn":
                localized_summary = "ವೈದ್ಯರ ಮೌಲ್ಯಮಾಪನ ಬಾಕಿ ಇದೆ. ಸಾರಾಂಶ ಮೌಲ್ಯಮಾಪನದ ನಂತರ ಲಭ್ಯವಿರುತ್ತದೆ."
                actual_summary_lang = "kn"
            else:
                localized_summary = english_summary
                actual_summary_lang = "en"
    else:
        actual_summary_lang = summary_lang
        english_summary = (
            extraction.patient_summary_en
            or extraction.patient_advice
            or ""
        ).strip()

        if summary_lang == "hi":
            localized_summary = (extraction.patient_summary_hi or "").strip()
        elif summary_lang == "kn":
            localized_summary = (extraction.patient_summary_kn or "").strip()
        else:
            localized_summary = english_summary

        if not localized_summary:
            if "patient_summary" not in missing_fields:
                missing_fields.append("patient_summary")
            clarification_required = True
        if not english_summary:
            if "patient_summary_en" not in missing_fields:
                missing_fields.append("patient_summary_en")
            clarification_required = True

    return ConsultationProcessResponse(
        consultation_id=consultation_id,
        processing_mode="live",
        transcript=extraction.vernacular_transcript or transcript,
        english_transcript=extraction.english_transcript,
        detected_language=detected_language,
        clinical_note=ClinicalNoteOut(
            chief_complaint=extraction.chief_complaint,
            symptom_duration=extraction.symptom_duration,
            vitals=extraction.vitals_detected,
            clinical_assessment=extraction.clinical_assessment,
        ),
        prescription=validation.prescription,
        patient_summary=PatientSummaryOut(
            language=actual_summary_lang,
            localized_text=localized_summary,
            english_text=english_summary,
        ),
        validation_status=validation.validation_status,
        low_confidence_fields=validation.low_confidence_fields,
        missing_fields=missing_fields,
        clarification_required=clarification_required,
        source_evidence=extraction.source_evidence,
        historical_medications=validation.historical_medications,
        allergies=extraction.allergies,
        medical_history=extraction.medical_history,
        caregiver_context=validation.caregiver_context,
        unassigned_clinical_flags=validation.unassigned_clinical_flags,
        field_provenance=extraction.field_provenance,
        role_attributed_segments=role_segments,
        speaker_mapping_confirmed=speaker_mapping_confirmed,
        has_doctor_speech=has_doctor_speech,
        prescription_intent=prescription_intent,
        no_medication_prescribed=no_medication_prescribed,
    )


class ConsultationPipeline:
    """Orchestrates audio validation, STT, clinical extraction, and deterministic validation."""

    def __init__(
        self,
        stt_provider: Optional[SpeechToTextProvider] = None,
        clinical_extractor: Optional[ClinicalExtractorProvider] = None,
    ):
        self.stt_provider = stt_provider or SarvamSTTProvider()
        self.clinical_extractor = clinical_extractor or GeminiClinicalExtractor()

    async def process_consultation(
        self,
        audio_bytes: bytes,
        filename: str,
        content_type: str,
        language_preference: str = "auto",
        duration_seconds: Optional[float] = None,
        consultation_id: Optional[str] = None,
    ) -> ConsultationProcessResponse:
        # 1. Validate audio before checking provider keys so bad uploads fail fast with 400
        SarvamSTTProvider.validate_audio_input(audio_bytes, content_type, duration_seconds)

        # 2. Check provider availability explicitly (never return fake success)
        missing_keys: list[str] = []
        if not getattr(self.stt_provider, "api_key", settings.SARVAM_API_KEY):
            missing_keys.append("SARVAM_API_KEY")
        if not getattr(self.clinical_extractor, "api_key", settings.GEMINI_API_KEY):
            missing_keys.append("GEMINI_API_KEY")
        if missing_keys:
            raise ProviderNotConfiguredError(
                f"Live processing requires configured provider keys: {', '.join(missing_keys)}. "
                "Use Demo Mode when API keys are not configured."
            )

        # 3. Transcribe using Sarvam STT
        stt_result = await self.stt_provider.transcribe(
            audio_bytes=audio_bytes,
            filename=filename,
            content_type=content_type,
            language_preference=language_preference,
            duration_seconds=duration_seconds,
        )

        # 4. Extract structured clinical data using Gemini
        extraction = await self.clinical_extractor.extract(
            transcript=stt_result.transcript,
            detected_language=stt_result.detected_language,
        )

        # 5. Run deterministic clinical validation
        validation = ClinicalValidationEngine.validate(extraction)

        return build_consultation_process_response(
            consultation_id=consultation_id or f"cons-{uuid.uuid4().hex[:10]}",
            transcript=stt_result.transcript,
            detected_language=stt_result.detected_language,
            extraction=extraction,
            validation=validation,
            language_preference=language_preference,
        )
