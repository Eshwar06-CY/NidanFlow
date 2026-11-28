from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile

from config import settings
from schemas.consultation import (
    ClinicalNoteOut,
    ConsentRecordRequest,
    ConsentRecordResponse,
    ConsultationApproveRequest,
    ConsultationApproveResponse,
    ConsultationExtractRequest,
    ConsultationProcessResponse,
    GeminiClinicalExtraction,
    PatientSummaryOut,
)
from schemas.correction import (
    CorrectionApplyRequest,
    CorrectionApplyResponse,
    CorrectionInterpretRequest,
    CorrectionInterpretResponse,
    VoiceCorrectionTranscribeResponse,
)
from schemas.prescription import ExtractedPrescriptionItem, ValidationStatus
from schemas.speech import TranscriptionJobStatusResponse, TranscriptionJobSubmitResponse
from schemas.speaker import SpeakerRoleMappingRequest, SpeakerRoleMappingResponse
from services.clinical.approval_store import approval_store
from services.clinical.consent_store import consent_store
from services.clinical.gemini_extractor import GeminiClinicalExtractor
from services.clinical.speaker_mapping import speaker_mapping_store
from services.clinical.validator import ClinicalValidationEngine
from services.clinical.voice_correction import (
    VoiceCorrectionApplier,
    VoiceCorrectionInterpreter,
)
from services.exceptions import NidanFlowServiceError
from services.orchestration.consultation_pipeline import (
    ConsultationPipeline,
    _normalize_summary_language,
)
from services.speech.job_store import job_store
from services.speech.sarvam_batch_stt import SarvamBatchSTTProvider
from services.speech.sarvam_stt import SarvamSTTProvider

router = APIRouter(prefix="/api", tags=["consultation"])


@router.post("/consultations/consent", response_model=ConsentRecordResponse)
def record_consultation_consent(payload: ConsentRecordRequest) -> ConsentRecordResponse:
    """Record explicit patient consent (or decline) bound to a specific consultation ID."""
    record = consent_store.record_consent(
        consultation_id=payload.consultation_id.strip(),
        recording_accepted=payload.recording_accepted,
        caregiver_sharing_accepted=payload.caregiver_sharing_accepted,
        consent_version=payload.consent_version,
    )
    return ConsentRecordResponse(
        consultation_id=record.consultation_id,
        recording_consented=record.recording_consented,
        caregiver_sharing_consented=record.caregiver_sharing_consented,
        consent_version=record.consent_version,
        recorded_at=record.recorded_at,
        consent_token=record.consent_token,
    )


@router.post("/consultations/transcribe", response_model=TranscriptionJobSubmitResponse)
async def submit_consultation_transcription(
    file: UploadFile = File(...),
    language: str = Form("auto"),
    duration_seconds: Optional[float] = Form(None),
    consultation_id: Optional[str] = Form(None),
    consent_token: Optional[str] = Form(None),
) -> TranscriptionJobSubmitResponse:
    """Route <=30s clips to sync REST STT and >30s..<=600s clips to async Batch STT with diarization."""
    consent_ok, reason = consent_store.verify_recording_consent(consultation_id, consent_token)
    if not consent_ok:
        raise HTTPException(status_code=403, detail=reason)

    audio_bytes = await file.read()
    content_type = file.content_type or ""
    filename = file.filename or "consultation.webm"
    cons_id = consultation_id.strip()

    try:
        _, verified_duration = SarvamSTTProvider.validate_audio_input(
            audio_bytes,
            content_type,
            duration_seconds,
            max_duration_seconds=settings.MAX_CONSULTATION_DURATION_SECONDS,
            max_bytes=settings.MAX_BATCH_UPLOAD_BYTES,
        )

        if verified_duration <= settings.MAX_AUDIO_DURATION_SECONDS:
            rest_provider = SarvamSTTProvider()
            stt_result = await rest_provider.transcribe(
                audio_bytes=audio_bytes,
                filename=filename,
                content_type=content_type,
                language_preference=language,
                duration_seconds=verified_duration,
            )
            record = job_store.create_job(
                consultation_id=cons_id,
                routing_mode="sync",
                provider=stt_result.provider,
                status="completed",
                duration_seconds=verified_duration,
                language_preference=language,
                result=stt_result,
            )
            return TranscriptionJobSubmitResponse(
                job_id=record.job_id,
                consultation_id=cons_id,
                status=record.status,
                routing_mode=record.routing_mode,
                provider=record.provider,
                duration_seconds=record.duration_seconds,
                result=stt_result,
            )

        batch_provider = SarvamBatchSTTProvider()
        sarvam_job_id, _ = await batch_provider.submit_job(
            audio_bytes=audio_bytes,
            filename=filename,
            content_type=content_type,
            language_preference=language,
            duration_seconds=verified_duration,
        )
        record = job_store.create_job(
            consultation_id=cons_id,
            routing_mode="batch",
            provider="sarvam:saaras-v4-batch",
            status="processing",
            duration_seconds=verified_duration,
            language_preference=language,
            sarvam_job_id=sarvam_job_id,
        )
        return TranscriptionJobSubmitResponse(
            job_id=record.job_id,
            consultation_id=cons_id,
            status=record.status,
            routing_mode=record.routing_mode,
            provider=record.provider,
            duration_seconds=record.duration_seconds,
            result=None,
        )
    except NidanFlowServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.get("/consultations/transcribe/{job_id}", response_model=TranscriptionJobStatusResponse)
async def get_consultation_transcription_status(
    job_id: str,
    consultation_id: str = Query(..., min_length=1),
    consent_token: str = Query(..., min_length=1),
) -> TranscriptionJobStatusResponse:
    """Poll transcription job status, strictly bound to consultation_id and consent_token."""
    consent_ok, reason = consent_store.verify_recording_consent(consultation_id, consent_token)
    if not consent_ok:
        raise HTTPException(status_code=403, detail=reason)

    record = job_store.get_job(job_id)
    if not record:
        raise HTTPException(status_code=404, detail="Transcription job not found.")

    if record.consultation_id != consultation_id.strip():
        raise HTTPException(
            status_code=403,
            detail="Access denied: transcription job belongs to a different consultation.",
        )

    if record.routing_mode == "batch" and record.status == "processing" and record.sarvam_job_id:
        batch_provider = SarvamBatchSTTProvider()
        try:
            state, result, err_msg = await batch_provider.poll_job_once(
                sarvam_job_id=record.sarvam_job_id,
                language_preference=record.language_preference,
                duration_seconds=record.duration_seconds,
            )
            record.status = state
            if result is not None:
                result.job_id = record.job_id
                record.result = result
            if err_msg:
                record.error_message = err_msg
        except NidanFlowServiceError as exc:
            record.status = "failed"
            record.error_message = str(exc)

    return TranscriptionJobStatusResponse(
        job_id=record.job_id,
        consultation_id=record.consultation_id,
        status=record.status,
        routing_mode=record.routing_mode,
        provider=record.provider,
        error_message=record.error_message,
        result=record.result,
    )


@router.post("/consultations/speaker-mapping", response_model=SpeakerRoleMappingResponse)
def save_speaker_role_mapping(payload: SpeakerRoleMappingRequest) -> SpeakerRoleMappingResponse:
    """Record clinician-confirmed speaker-to-role mapping and invalidate any prior approval."""
    consent_ok, reason = consent_store.verify_recording_consent(
        payload.consultation_id, payload.consent_token
    )
    if not consent_ok:
        raise HTTPException(status_code=403, detail=reason)

    try:
        record = speaker_mapping_store.save_mapping(
            consultation_id=payload.consultation_id,
            mappings=payload.mappings,
            segments=payload.segments,
        )
    except NidanFlowServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    approval_store.invalidate(payload.consultation_id)
    return SpeakerRoleMappingResponse(
        consultation_id=record.consultation_id,
        confirmed=True,
        confirmed_at=record.confirmed_at,
        mappings=record.mappings,
        role_attributed_segments=record.role_attributed_segments,
    )


@router.post("/consultations/extract", response_model=ConsultationProcessResponse)
async def extract_clinical_note_from_transcript(
    payload: ConsultationExtractRequest,
) -> ConsultationProcessResponse:
    """Run Gemini clinical extraction + deterministic validation on a consented transcript."""
    consent_ok, reason = consent_store.verify_recording_consent(
        payload.consultation_id, payload.consent_token
    )
    if not consent_ok:
        raise HTTPException(status_code=403, detail=reason)

    saved_mapping = speaker_mapping_store.get_mapping(payload.consultation_id)
    role_segments = payload.role_attributed_segments or (
        saved_mapping.role_attributed_segments if saved_mapping else []
    )
    mapping_confirmed = bool(role_segments) and (
        saved_mapping is not None or bool(payload.speaker_mappings)
    )

    extractor = GeminiClinicalExtractor()
    try:
        extraction = await extractor.extract(
            transcript=payload.transcript,
            detected_language=payload.detected_language,
            role_attributed_segments=role_segments or None,
        )
    except NidanFlowServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    validation = ClinicalValidationEngine.validate(
        extraction,
        role_attributed_segments=role_segments or None,
    )
    summary_lang = _normalize_summary_language(payload.detected_language, "auto")
    localized_summary = (
        extraction.patient_summary_hi if summary_lang == "hi" else extraction.patient_summary_kn
    ) or extraction.patient_advice or extraction.patient_summary_en or ""
    english_summary = (
        extraction.patient_summary_en
        or extraction.patient_advice
        or "Please follow the clinician-approved instructions."
    )

    return ConsultationProcessResponse(
        consultation_id=payload.consultation_id.strip(),
        processing_mode="live",
        transcript=extraction.vernacular_transcript or payload.transcript,
        english_transcript=extraction.english_transcript,
        detected_language=payload.detected_language,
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
        historical_medications=validation.historical_medications,
        allergies=extraction.allergies,
        medical_history=extraction.medical_history,
        caregiver_context=validation.caregiver_context,
        unassigned_clinical_flags=validation.unassigned_clinical_flags,
        field_provenance=extraction.field_provenance,
        role_attributed_segments=role_segments,
        speaker_mapping_confirmed=mapping_confirmed,
    )


@router.post("/process-consultation", response_model=ConsultationProcessResponse)
async def process_consultation(
    file: UploadFile = File(...),
    language: str = Form("auto"),
    duration_seconds: Optional[float] = Form(None),
    consultation_id: Optional[str] = Form(None),
    consent_token: Optional[str] = Form(None),
) -> ConsultationProcessResponse:
    """Validate consent and <=30s audio, then run Sarvam sync STT + Gemini extraction + validation."""
    consent_ok, reason = consent_store.verify_recording_consent(consultation_id, consent_token)
    if not consent_ok:
        raise HTTPException(status_code=403, detail=reason)

    audio_bytes = await file.read()
    pipeline = ConsultationPipeline()
    try:
        return await pipeline.process_consultation(
            audio_bytes=audio_bytes,
            filename=file.filename or "consultation.webm",
            content_type=file.content_type or "",
            language_preference=language,
            duration_seconds=duration_seconds,
            consultation_id=consultation_id.strip() if consultation_id else None,
        )
    except NidanFlowServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.post("/consultations/approve", response_model=ConsultationApproveResponse)
def approve_consultation(payload: ConsultationApproveRequest) -> ConsultationApproveResponse:
    """Record explicit server-side approval bound to consultation ID and reviewed content hash."""
    if not payload.doctor_confirmed:
        raise HTTPException(
            status_code=400,
            detail="Explicit clinician confirmation (doctor_confirmed=true) is required.",
        )

    extracted_items = [
        ExtractedPrescriptionItem(
            medicine_name=item.medicine_name,
            dosage=item.dosage,
            frequency=item.frequency,
            duration=item.duration,
            confidence_status="NEEDS_REVIEW" if item.uncertain else "VERIFIED",
            explicitly_spoken=not item.uncertain,
        )
        for item in payload.prescription
    ]

    validation = ClinicalValidationEngine.validate(
        GeminiClinicalExtraction(prescription=extracted_items)
    )
    if validation.validation_status != ValidationStatus.VERIFIED:
        raise HTTPException(
            status_code=400,
            detail="Cannot approve consultation while critical prescription fields are missing or uncertain.",
        )

    record = approval_store.record_approval(
        consultation_id=payload.consultation_id,
        patient_summary=payload.patient_summary.model_dump(),
        prescription=[item.model_dump() for item in payload.prescription],
        speaker_mappings=[m.model_dump() for m in payload.speaker_mappings],
    )
    return ConsultationApproveResponse(
        consultation_id=record.consultation_id,
        approved=True,
        content_hash=record.content_hash,
        approved_at=record.approved_at,
    )


@router.post("/consultations/correction/transcribe", response_model=VoiceCorrectionTranscribeResponse)
async def transcribe_voice_correction_command(
    file: UploadFile = File(...),
    language: str = Form("en"),
    duration_seconds: Optional[float] = Form(None),
    initiator_role: str = Form("DOCTOR"),
) -> VoiceCorrectionTranscribeResponse:
    """Transcribe a clinician push-to-talk correction command (<=30s) without mutating consultation records."""
    if initiator_role.strip().upper() != "DOCTOR":
        raise HTTPException(
            status_code=403,
            detail="Only clinician-initiated voice commands can request clinical corrections.",
        )

    audio_bytes = await file.read()
    stt = SarvamSTTProvider()
    try:
        stt_res = await stt.transcribe(
            audio_bytes=audio_bytes,
            filename=file.filename or "correction.webm",
            content_type=file.content_type or "",
            language_preference=language,
            duration_seconds=duration_seconds,
        )
    except NidanFlowServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    return VoiceCorrectionTranscribeResponse(
        command_text=stt_res.transcript,
        detected_language=stt_res.detected_language,
        provider=stt_res.provider,
    )


@router.post("/consultations/correction/interpret", response_model=CorrectionInterpretResponse)
async def interpret_voice_correction_command(
    payload: CorrectionInterpretRequest,
) -> CorrectionInterpretResponse:
    """Interpret a clinician correction command into an unapplied PatchCommand proposal."""
    if payload.initiator_role.strip().upper() != "DOCTOR":
        raise HTTPException(
            status_code=403,
            detail="Patient or caregiver speech cannot initiate clinical note corrections.",
        )

    interpreter = VoiceCorrectionInterpreter()
    try:
        patch_cmd = await interpreter.interpret(
            command_text=payload.command_text,
            clinical_note=payload.clinical_note,
        )
    except NidanFlowServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    return CorrectionInterpretResponse(
        consultation_id=payload.consultation_id.strip(),
        command=patch_cmd,
        clinical_note_unchanged=True,
    )


@router.post("/consultations/correction/apply", response_model=CorrectionApplyResponse)
def apply_voice_correction_command(
    payload: CorrectionApplyRequest,
) -> CorrectionApplyResponse:
    """Apply a clinician-confirmed PatchCommand, re-validate, and invalidate prior approval."""
    if payload.initiator_role.strip().upper() != "DOCTOR":
        raise HTTPException(
            status_code=403,
            detail="Only a clinician may confirm and apply clinical corrections.",
        )

    try:
        return VoiceCorrectionApplier.apply(
            consultation_id=payload.consultation_id,
            command=payload.command,
            clinical_note=payload.clinical_note,
            clinician_confirmed=payload.clinician_confirmed,
        )
    except NidanFlowServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
