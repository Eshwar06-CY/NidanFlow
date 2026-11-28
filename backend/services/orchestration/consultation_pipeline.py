import uuid
from typing import Optional

from config import settings
from schemas.consultation import (
    ClinicalNoteOut,
    ConsultationProcessResponse,
    PatientSummaryOut,
)
from services.clinical.base import ClinicalExtractorProvider
from services.clinical.gemini_extractor import GeminiClinicalExtractor
from services.clinical.validator import ClinicalValidationEngine
from services.exceptions import ProviderNotConfiguredError
from services.speech.base import SpeechToTextProvider
from services.speech.sarvam_stt import SarvamSTTProvider


def _normalize_summary_language(detected_language: str, requested_language: str) -> str:
    lang = (detected_language or requested_language or "kn").lower()
    if lang.startswith("hi"):
        return "hi"
    if lang.startswith("kn"):
        return "kn"
    return "kn"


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

        summary_lang = _normalize_summary_language(
            stt_result.detected_language, language_preference
        )
        localized_summary = (
            extraction.patient_summary_hi
            if summary_lang == "hi"
            else extraction.patient_summary_kn
        ) or extraction.patient_advice or extraction.patient_summary_en or ""

        english_summary = (
            extraction.patient_summary_en
            or extraction.patient_advice
            or "Please follow the clinician-approved instructions."
        )

        return ConsultationProcessResponse(
            consultation_id=consultation_id or f"cons-{uuid.uuid4().hex[:10]}",
            processing_mode="live",
            transcript=extraction.vernacular_transcript or stt_result.transcript,
            english_transcript=extraction.english_transcript,
            detected_language=stt_result.detected_language,
            clinical_note=ClinicalNoteOut(
                chief_complaint=extraction.chief_complaint,
                symptom_duration=extraction.symptom_duration,
                vitals=extraction.vitals_detected,
                clinical_assessment=extraction.clinical_assessment,
            ),
            prescription=validation.prescription,
            patient_summary=PatientSummaryOut(
                language=summary_lang,
                localized_text=localized_summary,
                english_text=english_summary,
            ),
            validation_status=validation.validation_status,
            low_confidence_fields=validation.low_confidence_fields,
            missing_fields=validation.missing_fields,
            clarification_required=validation.clarification_required,
            source_evidence=extraction.source_evidence,
        )
