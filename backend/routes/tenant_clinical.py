"""Authenticated, tenant-scoped clinical endpoints (Release 2 foundation).

These routes derive identity, clinic membership, and role strictly from
server-verified `TenantContext` — never from client-supplied `initiator_role`
or `doctor_confirmed` fields. Existing Release 1 `/api/consultations/*`
routes remain intact until Release 2 cutover.
"""
from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
import secrets
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from config import settings
from db.models import (
    ClinicalRecordVersion,
    PatientActivationToken,
    PatientReminder,
    PrescriptionItem,
)
from db.repositories import (
    COMMUNICATION_CHANNEL_CONSENT_TYPES,
    CONSENT_TYPE_PURPOSES,
    TenantScopedRepository,
)
from db.session import get_db_session, get_session_factory
from schemas.consultation import ClinicalNoteOut
from schemas.prescription import ValidationStatus, VitalsDetected
from schemas.speaker import SegmentRoleOverride, SpeakerMappingEntry, SpeakerRole
from schemas.speech import SpeechTranscriptionResponse
from schemas.tenant_clinical import (
    ClinicPatientCreateRequest,
    ClinicPatientOut,
    ClinicPatientSearchResponse,
    ClinicalApprovalOut,
    ClinicalProvenanceOut,
    ClinicalRecordVersionOut,
    ConsentSummaryOut,
    ConsultationBundleResponse,
    PrescriptionItemOut,
    SpeakerMappingOut,
    TenantClinicalContentHashResponse,
    TenantCommunicationCreateRequest,
    TenantCommunicationOut,
    TenantConsentRequest,
    TenantConsentResponse,
    TenantConsultationCreateRequest,
    TenantConsultationListItemOut,
    TenantConsultationListResponse,
    TenantConsultationOut,
    TenantCorrectionApplyRequest,
    TenantCorrectionApplyResponse,
    TenantCorrectionInterpretRequest,
    TenantCorrectionInterpretResponse,
    TenantCorrectionTranscribeResponse,
    TenantExtractRequest,
    TenantExtractResponse,
    TenantPatientExplanationRequest,
    TenantPatientExplanationResponse,
    TenantSpeakerMappingRequest,
    TenantSpeakerMappingResponse,
    TenantSynthesisRequest,
    TenantSynthesisResponse,
    TenantTranscriptionJobStatusResponse,
    TenantTranscriptionJobSubmitResponse,
    TranscriptSegmentOut,
    TranscriptionJobSummaryOut,
)
from services.auth.base import AuthenticatedIdentity, AuthenticationError, Permission, TenantContext
from services.auth.context import require_doctor_approver, resolve_tenant_context
from services.auth.dependencies import get_authenticated_identity, get_tenant_context
from services.clinical.gemini_extractor import GeminiClinicalExtractor
from services.clinical.patient_explanation import PatientExplanationService
from services.clinical.speaker_mapping import SpeakerMappingStore
from services.clinical.validator import ClinicalValidationEngine
from services.clinical.voice_correction import (
    VoiceCorrectionApplier,
    VoiceCorrectionInterpreter,
)
from services.exceptions import NidanFlowServiceError, ProviderAuthError, ProviderNotConfiguredError
from services.orchestration.consultation_pipeline import build_consultation_process_response
from services.speech.sarvam_batch_stt import SarvamBatchSTTProvider
from services.speech.sarvam_stt import SarvamSTTProvider
from services.speech.audio_inspector import read_bounded_upload
from services.tts.audio_storage import (
    AudioStorageError,
    build_storage_object_key,
    delete_audio_best_effort,
    save_audio_atomic,
)
from services.tts.sarvam_tts import SarvamTTSProvider

router = APIRouter(prefix="/api/v2/clinics/current", tags=["tenant-clinical"])


class TenantApproveRequest(BaseModel):
    clinical_record_version_id: uuid.UUID
    content_hash: str = Field(..., min_length=16, max_length=128)


def _serialize_clinic_patient(cp, pat) -> ClinicPatientOut:
    return ClinicPatientOut(
        clinic_id=cp.clinic_id,
        patient_id=pat.id,
        patient_reference=pat.patient_reference,
        clinic_patient_number=cp.clinic_patient_number,
        full_name=pat.full_name,
        preferred_language=pat.preferred_language,
        primary_phone=pat.primary_phone,
        registration_status=cp.registration_status,
        registered_at=cp.registered_at,
    )


@router.get("/patients", response_model=ClinicPatientSearchResponse)
def search_tenant_patients(
    q: str = Query(default="", max_length=120),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(get_tenant_context),
    session: Session = Depends(get_db_session),
) -> ClinicPatientSearchResponse:
    rows, total = TenantScopedRepository.search_clinic_patients(
        session, ctx, query=q, limit=limit, offset=offset
    )
    return ClinicPatientSearchResponse(
        items=[_serialize_clinic_patient(cp, pat) for cp, pat in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("/patients", response_model=ClinicPatientOut, status_code=201)
def register_tenant_patient(
    payload: ClinicPatientCreateRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    session: Session = Depends(get_db_session),
) -> ClinicPatientOut:
    cpn = (payload.clinic_patient_number or "").strip() or f"CLN-{uuid.uuid4().hex[:8].upper()}"
    pref = (payload.patient_reference or "").strip() or f"PAT-{uuid.uuid4().hex[:12].upper()}"
    cp, pat = TenantScopedRepository.create_or_resolve_clinic_patient(
        session,
        ctx,
        patient_reference=pref,
        full_name=payload.full_name,
        clinic_patient_number=cpn,
        date_of_birth=payload.date_of_birth,
        sex=payload.sex,
        primary_phone=payload.phone.strip() if payload.phone else None,
        preferred_language=payload.preferred_language.strip(),
    )
    session.commit()
    return _serialize_clinic_patient(cp, pat)


@router.get("/patients/{patient_id}")
def get_tenant_patient(
    patient_id: uuid.UUID,
    ctx: TenantContext = Depends(get_tenant_context),
    session: Session = Depends(get_db_session),
) -> dict:
    clinic_patient, patient = TenantScopedRepository.get_clinic_patient(session, ctx, patient_id)
    session.commit()
    return {
        "clinic_id": str(clinic_patient.clinic_id),
        "patient_id": str(patient.id),
        "clinic_patient_number": clinic_patient.clinic_patient_number,
        "full_name": patient.full_name,
        "preferred_language": patient.preferred_language,
    }


@router.post("/consultations", response_model=TenantConsultationOut, status_code=201)
def create_tenant_consultation(
    payload: TenantConsultationCreateRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    session: Session = Depends(get_db_session),
) -> TenantConsultationOut:
    cons = TenantScopedRepository.create_consultation(
        session,
        ctx,
        patient_id=payload.patient_id,
        primary_doctor_user_id=payload.primary_doctor_user_id,
        consultation_type=payload.consultation_type.strip(),
    )
    session.commit()
    return TenantConsultationOut(
        id=cons.id,
        clinic_id=cons.clinic_id,
        patient_id=cons.patient_id,
        primary_doctor_user_id=cons.primary_doctor_user_id,
        consultation_status=cons.consultation_status,
        consultation_type=cons.consultation_type,
        started_at=cons.started_at,
    )


@router.get("/consultations", response_model=TenantConsultationListResponse)
def list_tenant_consultations(
    status: Optional[str] = Query(default=None, max_length=32),
    patient_id: Optional[uuid.UUID] = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(get_tenant_context),
    session: Session = Depends(get_db_session),
) -> TenantConsultationListResponse:
    rows, total = TenantScopedRepository.list_clinic_consultations(
        session,
        ctx,
        status=status,
        patient_id=patient_id,
        limit=limit,
        offset=offset,
    )
    items = [
        TenantConsultationListItemOut(
            id=entry["consultation"].id,
            clinic_id=entry["consultation"].clinic_id,
            patient_id=entry["consultation"].patient_id,
            patient_reference=entry["patient"].patient_reference if entry["patient"] else None,
            patient_name=entry["patient"].full_name if entry["patient"] else None,
            preferred_language=entry["patient"].preferred_language if entry["patient"] else None,
            primary_doctor_user_id=entry["consultation"].primary_doctor_user_id,
            consultation_status=entry["consultation"].consultation_status,
            consultation_type=entry["consultation"].consultation_type,
            started_at=entry["consultation"].started_at,
            latest_version_number=entry["latest_version_number"],
            has_active_approval=entry["has_active_approval"],
        )
        for entry in rows
    ]
    return TenantConsultationListResponse(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/consultations/{consultation_id}", response_model=ConsultationBundleResponse)
def get_tenant_consultation(
    consultation_id: uuid.UUID,
    ctx: TenantContext = Depends(get_tenant_context),
    session: Session = Depends(get_db_session),
) -> ConsultationBundleResponse:
    bundle = TenantScopedRepository.get_consultation_bundle(session, ctx, consultation_id)
    cons = bundle["consultation"]
    cp = bundle["clinic_patient"]
    pat = bundle["patient"]
    consent = bundle["latest_consent"]
    job = bundle["latest_transcription_job"]
    ver = bundle["latest_clinical_record_version"]
    app_row = bundle["active_approval"]
    ver_hash = (
        TenantScopedRepository.compute_canonical_content_hash(
            session, ctx, consultation_id, ver.id
        )
        if ver is not None
        else None
    )

    return ConsultationBundleResponse(
        consultation=TenantConsultationOut(
            id=cons.id,
            clinic_id=cons.clinic_id,
            patient_id=cons.patient_id,
            primary_doctor_user_id=cons.primary_doctor_user_id,
            consultation_status=cons.consultation_status,
            consultation_type=cons.consultation_type,
            started_at=cons.started_at,
        ),
        patient=_serialize_clinic_patient(cp, pat) if cp and pat else None,
        latest_consent=ConsentSummaryOut(
            id=consent.id,
            consent_type=consent.consent_type,
            decision=consent.decision,
            consent_version=consent.consent_version,
            purpose=consent.purpose,
            captured_at=consent.captured_at,
            expires_at=consent.expires_at,
        )
        if consent
        else None,
        latest_transcription_job=TranscriptionJobSummaryOut(
            id=job.id,
            provider=job.provider,
            provider_job_reference=job.provider_job_reference,
            processing_mode=job.processing_mode,
            status=job.status,
            language_preference=job.language_preference,
            duration_seconds=job.duration_seconds,
            submitted_at=job.submitted_at,
            completed_at=job.completed_at,
            error_code=job.error_code,
            error_message=job.error_message,
        )
        if job
        else None,
        transcript_segments=[
            TranscriptSegmentOut(
                id=s.id,
                transcription_job_id=s.transcription_job_id,
                segment_reference=s.segment_reference,
                speaker_id=s.speaker_id,
                start_time=s.start_time,
                end_time=s.end_time,
                transcript_text=s.transcript_text,
                language=s.language,
            )
            for s in bundle["transcript_segments"]
        ],
        speaker_mappings=[
            SpeakerMappingOut(
                id=m.id,
                speaker_id=m.speaker_id,
                assigned_role=m.assigned_role,
                mapping_version=m.mapping_version,
                confirmed_at=m.confirmed_at,
                segment_overrides=m.segment_overrides_json or [],
            )
            for m in bundle["speaker_mappings"]
        ],
        latest_clinical_record_version=ClinicalRecordVersionOut(
            id=ver.id,
            version_number=ver.version_number,
            parent_version_id=ver.parent_version_id,
            record_status=ver.record_status,
            chief_complaint=ver.chief_complaint,
            symptom_duration=ver.symptom_duration,
            clinical_assessment=ver.clinical_assessment,
            vitals=ver.vitals_json or {},
            patient_reported_vitals=ver.patient_reported_vitals_json or {},
            lifestyle_advice=ver.lifestyle_advice,
            precautions=ver.precautions,
            follow_up=ver.follow_up,
            patient_summary=ver.patient_summary_json or {},
            historical_medications=ver.historical_medications or [],
            allergies=ver.allergies or [],
            medical_history=ver.medical_history or [],
            caregiver_context=ver.caregiver_context or [],
            unassigned_clinical_flags=ver.unassigned_clinical_flags or [],
            no_medication_decision_evidence=ver.no_medication_decision_evidence,
            no_medication_decision_provenance=ver.no_medication_decision_provenance or {},
            prescription_intent=ver.prescription_intent,
            detected_language=ver.detected_language,
            language_preference=ver.language_preference,
            speaker_mapping_confirmed=ver.speaker_mapping_confirmed,
            content_hash=ver_hash,
            created_at=ver.created_at,
        )
        if ver
        else None,
        prescription_items=[
            PrescriptionItemOut(
                id=rx.id,
                medicine_name=rx.medicine_name,
                dosage=rx.dosage,
                frequency=rx.frequency,
                duration=rx.duration,
                instructions=rx.instructions,
                validation_status=rx.validation_status,
                provenance_reference=rx.provenance_reference,
                uncertain=rx.uncertain,
                source_type=rx.source_type,
            )
            for rx in bundle["prescription_items"]
        ],
        clinical_provenance=[
            ClinicalProvenanceOut(
                id=p.id,
                clinical_field=p.clinical_field,
                source_segment_id=p.source_segment_id,
                source_speaker_id=p.source_speaker_id,
                source_role=p.source_role,
                extraction_confidence_category=p.extraction_confidence_category,
                attribution_status=p.attribution_status,
            )
            for p in bundle["clinical_provenance"]
        ],
        active_approval=ClinicalApprovalOut(
            id=app_row.id,
            clinical_record_version_id=app_row.clinical_record_version_id,
            approved_by_user_id=app_row.approved_by_user_id,
            approval_status=app_row.approval_status,
            content_hash=app_row.content_hash,
            hash_algorithm=app_row.hash_algorithm,
            approved_at=app_row.approved_at,
        )
        if app_row
        else None,
    )


@router.get("/clinical-records/{version_id}")
def get_tenant_clinical_record(
    version_id: uuid.UUID,
    ctx: TenantContext = Depends(get_tenant_context),
    session: Session = Depends(get_db_session),
) -> dict:
    version = TenantScopedRepository.get_clinical_record_version(session, ctx, version_id)
    return {
        "id": str(version.id),
        "clinic_id": str(version.clinic_id),
        "consultation_id": str(version.consultation_id),
        "version_number": version.version_number,
        "record_status": version.record_status,
        "prescription_intent": version.prescription_intent,
    }


@router.post("/consultations/{consultation_id}/approve")
def approve_tenant_consultation(
    consultation_id: uuid.UUID,
    payload: TenantApproveRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    session: Session = Depends(get_db_session),
) -> dict:
    approval = TenantScopedRepository.approve_clinical_record_version(
        session=session,
        ctx=ctx,
        consultation_id=consultation_id,
        version_id=payload.clinical_record_version_id,
        content_hash=payload.content_hash,
    )
    session.commit()
    return {
        "approval_id": str(approval.id),
        "clinic_id": str(approval.clinic_id),
        "consultation_id": str(approval.consultation_id),
        "clinical_record_version_id": str(approval.clinical_record_version_id),
        "approved_by_user_id": str(approval.approved_by_user_id),
        "approval_status": approval.approval_status,
        "content_hash": approval.content_hash,
    }


def _resolve_tx_context(
    db: Session,
    identity: AuthenticatedIdentity,
    x_clinic_id: Optional[str],
    x_request_id: Optional[str],
) -> TenantContext:
    if not x_clinic_id or not x_clinic_id.strip():
        raise AuthenticationError("X-Clinic-Id header is required for tenant-scoped operations.")
    try:
        clinic_uuid = uuid.UUID(x_clinic_id.strip())
    except ValueError as exc:
        raise AuthenticationError("X-Clinic-Id must be a valid UUID.") from exc

    return resolve_tenant_context(
        session=db,
        identity=identity,
        requested_clinic_id=clinic_uuid,
        request_reference=(x_request_id or "").strip(),
    )


def _serialize_segment_out(seg) -> TranscriptSegmentOut:
    return TranscriptSegmentOut(
        id=seg.id,
        segment_reference=seg.segment_reference,
        speaker_id=seg.speaker_id,
        start_time=seg.start_time,
        end_time=seg.end_time,
        transcript_text=seg.transcript_text,
        language=seg.language,
    )


def _serialize_clinical_record_version(ver) -> ClinicalRecordVersionOut:
    return ClinicalRecordVersionOut(
        id=ver.id,
        version_number=ver.version_number,
        parent_version_id=ver.parent_version_id,
        record_status=ver.record_status,
        chief_complaint=ver.chief_complaint,
        symptom_duration=ver.symptom_duration,
        clinical_assessment=ver.clinical_assessment,
        vitals=ver.vitals_json or {},
        patient_reported_vitals=ver.patient_reported_vitals_json or {},
        lifestyle_advice=ver.lifestyle_advice,
        precautions=ver.precautions,
        follow_up=ver.follow_up,
        patient_summary=ver.patient_summary_json or {},
        historical_medications=ver.historical_medications or [],
        allergies=ver.allergies or [],
        medical_history=ver.medical_history or [],
        caregiver_context=ver.caregiver_context or [],
        unassigned_clinical_flags=ver.unassigned_clinical_flags or [],
        no_medication_decision_evidence=ver.no_medication_decision_evidence,
        no_medication_decision_provenance=ver.no_medication_decision_provenance or {},
        prescription_intent=ver.prescription_intent,
        detected_language=ver.detected_language,
        language_preference=ver.language_preference,
        speaker_mapping_confirmed=ver.speaker_mapping_confirmed,
        created_at=ver.created_at,
    )


def _compute_extraction_input_fingerprint(db_segments, db_mappings) -> str:
    payload = {
        "segments": [
            {
                "id": str(s.id),
                "ref": s.segment_reference,
                "speaker_id": s.speaker_id,
                "text": s.transcript_text,
                "lang": s.language,
            }
            for s in db_segments
        ],
        "mappings": [
            {
                "speaker_id": m.speaker_id,
                "assigned_role": m.assigned_role,
                "mapping_version": m.mapping_version,
                "confirmed_at": m.confirmed_at.isoformat() if m.confirmed_at else None,
                "overrides": m.segment_overrides_json or [],
            }
            for m in db_mappings
        ],
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _segments_from_stt_result(stt_result: SpeechTranscriptionResponse) -> list[dict]:
    if stt_result.segments:
        return [
            {
                "segment_id": seg.segment_id,
                "speaker_id": seg.speaker_id or "UNKNOWN",
                "start_time": seg.start_time,
                "end_time": seg.end_time,
                "text": seg.text,
                "language": stt_result.detected_language,
            }
            for seg in stt_result.segments
        ]
    if stt_result.transcript and stt_result.transcript.strip():
        return [
            {
                "segment_id": "seg-001",
                "speaker_id": "UNKNOWN",
                "start_time": 0.0,
                "end_time": stt_result.duration_seconds,
                "text": stt_result.transcript.strip(),
                "language": stt_result.detected_language,
            }
        ]
    return []


@router.post(
    "/consultations/{consultation_id}/consent",
    response_model=TenantConsentResponse,
)
def record_tenant_consent(
    consultation_id: uuid.UUID,
    payload: TenantConsentRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    session: Session = Depends(get_db_session),
) -> TenantConsentResponse:
    event, raw_token = TenantScopedRepository.record_consent_event(
        session,
        ctx,
        consultation_id=consultation_id,
        consent_type=payload.consent_type,
        decision=payload.decision,
        consent_version=payload.consent_version,
        purpose=payload.purpose,
        capture_method=payload.capture_method,
        recipient_contact_reference=payload.recipient_contact_reference,
        ttl_seconds=payload.ttl_seconds,
    )
    session.commit()
    return TenantConsentResponse(
        consent_event_id=event.id,
        consultation_id=event.consultation_id,
        patient_id=event.patient_id,
        consent_type=event.consent_type,
        decision=event.decision,
        consent_version=event.consent_version,
        purpose=event.purpose,
        captured_at=event.captured_at,
        expires_at=event.expires_at,
        consent_token=raw_token if event.decision == "GRANTED" else None,
    )


@router.post(
    "/consultations/{consultation_id}/transcribe",
    response_model=TenantTranscriptionJobSubmitResponse,
)
async def submit_tenant_transcription(
    consultation_id: uuid.UUID,
    file: UploadFile = File(...),
    consent_token: str = Form(...),
    language: str = Form("auto"),
    duration_seconds: Optional[float] = Form(None),
    identity: AuthenticatedIdentity = Depends(get_authenticated_identity),
    x_clinic_id: Optional[str] = Header(default=None, alias="X-Clinic-Id"),
    x_request_id: Optional[str] = Header(default="", alias="X-Request-Id"),
) -> TenantTranscriptionJobSubmitResponse:
    # TX1a: Authenticate, authorize, verify consultation ownership & consent BEFORE buffering audio.
    with get_session_factory()() as db:
        ctx = _resolve_tx_context(db, identity, x_clinic_id, x_request_id)
        ctx.require_permission(Permission.CONSULTATION_WRITE)
        TenantScopedRepository.get_consultation(db, ctx, consultation_id)
        TenantScopedRepository.verify_recording_consent(db, ctx, consultation_id, consent_token)
        db.commit()

    try:
        audio_bytes = await read_bounded_upload(file, settings.MAX_BATCH_UPLOAD_BYTES)
        filename = file.filename or "consultation.webm"
        content_type = file.content_type or ""
        _, verified_duration = SarvamSTTProvider.validate_audio_input(
            audio_bytes=audio_bytes,
            content_type=content_type,
            duration_seconds=duration_seconds,
            max_duration_seconds=settings.MAX_CONSULTATION_DURATION_SECONDS,
            max_bytes=settings.MAX_BATCH_UPLOAD_BYTES,
        )
    except NidanFlowServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    routing_mode = (
        "sync" if verified_duration <= settings.MAX_AUDIO_DURATION_SECONDS else "batch"
    )
    initial_provider = (
        "sarvam:saaras-v4" if routing_mode == "sync" else "sarvam:saaras-v4-batch"
    )

    # TX1b: Create SUBMITTED job, commit & release DB session before Sarvam HTTP call.
    with get_session_factory()() as db:
        ctx = _resolve_tx_context(db, identity, x_clinic_id, x_request_id)
        ctx.require_permission(Permission.CONSULTATION_WRITE)
        TenantScopedRepository.verify_recording_consent(db, ctx, consultation_id, consent_token)
        job = TenantScopedRepository.create_transcription_job(
            db,
            ctx,
            consultation_id=consultation_id,
            provider=initial_provider,
            processing_mode=routing_mode,
            status="SUBMITTED",
            language_preference=language,
            duration_seconds=verified_duration,
        )
        job_id = job.id
        db.commit()

    # External Sarvam HTTP call executes outside any open SQLAlchemy session or DB lock.
    stt_result: Optional[SpeechTranscriptionResponse] = None
    sarvam_job_id: Optional[str] = None
    provider_error: Optional[NidanFlowServiceError] = None
    try:
        if routing_mode == "sync":
            stt_result = await SarvamSTTProvider().transcribe(
                audio_bytes=audio_bytes,
                filename=filename,
                content_type=content_type,
                language_preference=language,
                duration_seconds=verified_duration,
            )
        else:
            sarvam_job_id, _ = await SarvamBatchSTTProvider().submit_job(
                audio_bytes=audio_bytes,
                filename=filename,
                content_type=content_type,
                language_preference=language,
                duration_seconds=verified_duration,
            )
    except NidanFlowServiceError as exc:
        provider_error = exc

    # TX2: Re-verify consent and persist completion/segments or failure status.
    with get_session_factory()() as db:
        ctx = _resolve_tx_context(db, identity, x_clinic_id, x_request_id)
        ctx.require_permission(Permission.CONSULTATION_WRITE)

        if provider_error is not None:
            TenantScopedRepository.update_transcription_job(
                db,
                ctx,
                job_id=job_id,
                status="failed",
                error_code=type(provider_error).__name__,
                error_message=str(provider_error),
            )
            db.commit()
            raise HTTPException(
                status_code=provider_error.status_code,
                detail=str(provider_error),
            ) from provider_error

        try:
            TenantScopedRepository.verify_recording_consent(
                db, ctx, consultation_id, consent_token
            )
        except HTTPException:
            TenantScopedRepository.update_transcription_job(
                db,
                ctx,
                job_id=job_id,
                status="failed",
                error_code="CONSENT_INVALIDATED",
                error_message="Recording consent became invalid during transcription.",
            )
            db.commit()
            raise

        if routing_mode == "sync" and stt_result is not None:
            updated_job = TenantScopedRepository.update_transcription_job(
                db,
                ctx,
                job_id=job_id,
                status="completed",
                provider=stt_result.provider,
            )
            seg_rows = TenantScopedRepository.persist_transcript_segments(
                db,
                ctx,
                consultation_id=consultation_id,
                transcription_job_id=job_id,
                segments=_segments_from_stt_result(stt_result),
            )
            stt_result.job_id = str(job_id)
            serialized_segments = [_serialize_segment_out(s) for s in seg_rows]
            db.commit()
            return TenantTranscriptionJobSubmitResponse(
                job_id=job_id,
                consultation_id=consultation_id,
                status=updated_job.status,
                routing_mode=updated_job.processing_mode,
                provider=updated_job.provider,
                provider_job_reference=updated_job.provider_job_reference,
                duration_seconds=updated_job.duration_seconds,
                language_preference=updated_job.language_preference,
                result=stt_result,
                segments=serialized_segments,
            )

        updated_job = TenantScopedRepository.update_transcription_job(
            db,
            ctx,
            job_id=job_id,
            status="processing",
            provider_job_reference=sarvam_job_id,
        )
        db.commit()
        return TenantTranscriptionJobSubmitResponse(
            job_id=job_id,
            consultation_id=consultation_id,
            status=updated_job.status,
            routing_mode=updated_job.processing_mode,
            provider=updated_job.provider,
            provider_job_reference=updated_job.provider_job_reference,
            duration_seconds=updated_job.duration_seconds,
            language_preference=updated_job.language_preference,
            result=None,
            segments=[],
        )


@router.get(
    "/consultations/{consultation_id}/transcribe/{job_id}",
    response_model=TenantTranscriptionJobStatusResponse,
)
async def get_tenant_transcription_status(
    consultation_id: uuid.UUID,
    job_id: uuid.UUID,
    x_consent_token: str = Header(..., alias="X-Consent-Token", min_length=1),
    identity: AuthenticatedIdentity = Depends(get_authenticated_identity),
    x_clinic_id: Optional[str] = Header(default=None, alias="X-Clinic-Id"),
    x_request_id: Optional[str] = Header(default="", alias="X-Request-Id"),
) -> TenantTranscriptionJobStatusResponse:
    # TX1: Verify consent and inspect current job state, then release DB session.
    with get_session_factory()() as db:
        ctx = _resolve_tx_context(db, identity, x_clinic_id, x_request_id)
        ctx.require_permission(Permission.CONSULTATION_READ)
        TenantScopedRepository.verify_recording_consent(db, ctx, consultation_id, x_consent_token)
        job = TenantScopedRepository.get_transcription_job(db, ctx, consultation_id, job_id)

        routing_mode = job.processing_mode
        current_status = job.status
        sarvam_job_id = job.provider_job_reference
        lang_pref = job.language_preference
        duration_seconds = job.duration_seconds
        provider = job.provider
        error_code = job.error_code
        error_message = job.error_message

        should_poll = (
            routing_mode == "batch"
            and current_status == "processing"
            and bool(sarvam_job_id)
        )
        if should_poll:
            # Polling mutates job status and persists segments in TX2; enforce write permission before calling Sarvam.
            ctx.require_permission(Permission.CONSULTATION_WRITE)
        else:
            seg_rows = TenantScopedRepository.list_transcript_segments(db, ctx, consultation_id)
            serialized_segments = [
                _serialize_segment_out(s)
                for s in seg_rows
                if s.transcription_job_id == job_id
            ]
            db.commit()
            return TenantTranscriptionJobStatusResponse(
                job_id=job_id,
                consultation_id=consultation_id,
                status=current_status,
                routing_mode=routing_mode,
                provider=provider,
                provider_job_reference=sarvam_job_id,
                duration_seconds=duration_seconds,
                language_preference=lang_pref,
                error_code=error_code,
                error_message=error_message,
                segments=serialized_segments,
            )
        db.commit()

    # External Sarvam poll executes outside any open SQLAlchemy session or DB lock.
    poll_error: Optional[NidanFlowServiceError] = None
    state = "processing"
    stt_result: Optional[SpeechTranscriptionResponse] = None
    err_msg: Optional[str] = None
    try:
        state, stt_result, err_msg = await SarvamBatchSTTProvider().poll_job_once(
            sarvam_job_id=sarvam_job_id or "",
            language_preference=lang_pref,
            duration_seconds=duration_seconds,
        )
    except NidanFlowServiceError as exc:
        poll_error = exc

    # TX2: Lock job row, re-verify consent, and idempotently persist completed segments or error state.
    with get_session_factory()() as db:
        ctx = _resolve_tx_context(db, identity, x_clinic_id, x_request_id)
        ctx.require_permission(Permission.CONSULTATION_WRITE)
        TenantScopedRepository.verify_recording_consent(db, ctx, consultation_id, x_consent_token)
        locked_job = TenantScopedRepository.get_transcription_job_for_update(
            db, ctx, consultation_id, job_id
        )

        if poll_error is not None:
            next_status = "failed" if isinstance(poll_error, ProviderAuthError) else locked_job.status
            TenantScopedRepository.update_transcription_job(
                db,
                ctx,
                job_id=job_id,
                status=next_status,
                error_code=type(poll_error).__name__,
                error_message=str(poll_error),
            )
            db.commit()
            raise HTTPException(status_code=poll_error.status_code, detail=str(poll_error)) from poll_error

        if locked_job.status == "completed":
            seg_rows = TenantScopedRepository.list_transcript_segments(db, ctx, consultation_id)
            serialized_segments = [
                _serialize_segment_out(s)
                for s in seg_rows
                if s.transcription_job_id == job_id
            ]
            db.commit()
            return TenantTranscriptionJobStatusResponse(
                job_id=job_id,
                consultation_id=consultation_id,
                status=locked_job.status,
                routing_mode=locked_job.processing_mode,
                provider=locked_job.provider,
                provider_job_reference=locked_job.provider_job_reference,
                duration_seconds=locked_job.duration_seconds,
                language_preference=locked_job.language_preference,
                error_code=locked_job.error_code,
                error_message=locked_job.error_message,
                segments=serialized_segments,
            )

        if state == "completed" and stt_result is not None:
            updated_job = TenantScopedRepository.update_transcription_job(
                db,
                ctx,
                job_id=job_id,
                status="completed",
            )
            seg_rows = TenantScopedRepository.persist_transcript_segments(
                db,
                ctx,
                consultation_id=consultation_id,
                transcription_job_id=job_id,
                segments=_segments_from_stt_result(stt_result),
            )
            serialized_segments = [_serialize_segment_out(s) for s in seg_rows]
        elif state == "failed":
            updated_job = TenantScopedRepository.update_transcription_job(
                db,
                ctx,
                job_id=job_id,
                status="failed",
                error_code="BATCH_PROVIDER_FAILED",
                error_message=err_msg or "Sarvam Batch STT job failed.",
            )
            serialized_segments = []
        else:
            updated_job = locked_job
            serialized_segments = []

        db.commit()
        return TenantTranscriptionJobStatusResponse(
            job_id=job_id,
            consultation_id=consultation_id,
            status=updated_job.status,
            routing_mode=updated_job.processing_mode,
            provider=updated_job.provider,
            provider_job_reference=updated_job.provider_job_reference,
            duration_seconds=updated_job.duration_seconds,
            language_preference=updated_job.language_preference,
            error_code=updated_job.error_code,
            error_message=updated_job.error_message,
            segments=serialized_segments,
        )


@router.post(
    "/consultations/{consultation_id}/speaker-mapping",
    response_model=TenantSpeakerMappingResponse,
)
def save_tenant_speaker_mapping(
    consultation_id: uuid.UUID,
    payload: TenantSpeakerMappingRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    session: Session = Depends(get_db_session),
) -> TenantSpeakerMappingResponse:
    ctx.require_permission(Permission.CLINICAL_NOTE_WRITE)
    if not payload.clinician_confirmed:
        raise HTTPException(
            status_code=400,
            detail="Explicit clinician confirmation (clinician_confirmed=true) is required.",
        )
    if not payload.mappings:
        raise HTTPException(
            status_code=400,
            detail="At least one speaker mapping entry is required.",
        )

    TenantScopedRepository.verify_recording_consent(
        session, ctx, consultation_id, payload.consent_token
    )
    db_segments = TenantScopedRepository.list_transcript_segments(
        session, ctx, consultation_id
    )
    if not db_segments:
        raise HTTPException(
            status_code=400,
            detail="Cannot confirm speaker mapping before transcript segments are persisted.",
        )

    role_map = SpeakerMappingStore.validate_mappings(payload.mappings)
    raw_segments = [
        {
            "segment_id": seg.segment_reference,
            "speaker_id": seg.speaker_id,
            "start_time": seg.start_time,
            "end_time": seg.end_time,
            "text": seg.transcript_text,
        }
        for seg in db_segments
    ]
    role_attributed = SpeakerMappingStore.derive_role_attributed_segments(
        segments=raw_segments,
        role_map=role_map,
        segment_overrides=payload.segment_overrides,
    )

    saved_rows = TenantScopedRepository.save_speaker_mappings(
        session,
        ctx,
        consultation_id=consultation_id,
        mappings=[m.model_dump(mode="json") for m in payload.mappings],
        segment_overrides=[o.model_dump(mode="json") for o in payload.segment_overrides],
    )
    session.commit()

    mapping_version = saved_rows[0].mapping_version if saved_rows else 1
    confirmed_at = (
        saved_rows[0].confirmed_at if saved_rows and saved_rows[0].confirmed_at else datetime.now(timezone.utc)
    )
    return TenantSpeakerMappingResponse(
        consultation_id=consultation_id,
        confirmed=True,
        mapping_version=mapping_version,
        confirmed_at=confirmed_at,
        mappings=[
            SpeakerMappingOut(
                id=m.id,
                speaker_id=m.speaker_id,
                assigned_role=m.assigned_role,
                mapping_version=m.mapping_version,
                confirmed_at=m.confirmed_at,
                segment_overrides=m.segment_overrides_json or [],
            )
            for m in saved_rows
        ],
        role_attributed_segments=role_attributed,
    )


@router.post(
    "/consultations/{consultation_id}/extract",
    response_model=TenantExtractResponse,
)
async def extract_tenant_clinical_record(
    consultation_id: uuid.UUID,
    payload: TenantExtractRequest,
    identity: AuthenticatedIdentity = Depends(get_authenticated_identity),
    x_clinic_id: Optional[str] = Header(default=None, alias="X-Clinic-Id"),
    x_request_id: Optional[str] = Header(default="", alias="X-Request-Id"),
) -> TenantExtractResponse:
    # TX1: Verify consent and read persisted segments & confirmed speaker mappings.
    with get_session_factory()() as db:
        ctx = _resolve_tx_context(db, identity, x_clinic_id, x_request_id)
        ctx.require_permission(Permission.CLINICAL_NOTE_WRITE)
        TenantScopedRepository.verify_recording_consent(
            db, ctx, consultation_id, payload.consent_token
        )
        db_segments = TenantScopedRepository.list_transcript_segments(db, ctx, consultation_id)
        if not db_segments:
            raise HTTPException(
                status_code=400,
                detail="Cannot run clinical extraction before transcript segments are persisted.",
            )
        db_mappings = TenantScopedRepository.list_active_speaker_mappings(
            db, ctx, consultation_id
        )
        if not db_mappings or any(m.confirmed_at is None for m in db_mappings):
            raise HTTPException(
                status_code=409,
                detail="Clinician-confirmed speaker mapping is required before clinical extraction.",
            )

        input_fingerprint = _compute_extraction_input_fingerprint(db_segments, db_mappings)

        raw_segments = [
            {
                "segment_id": seg.segment_reference,
                "speaker_id": seg.speaker_id,
                "start_time": seg.start_time,
                "end_time": seg.end_time,
                "text": seg.transcript_text,
            }
            for seg in db_segments
        ]
        segment_ref_to_uuid = {seg.segment_reference: seg.id for seg in db_segments}
        transcript_text = "\n".join(
            seg.transcript_text for seg in db_segments if seg.transcript_text
        ).strip()
        detected_language = (
            (payload.detected_language or "").strip()
            or next((seg.language for seg in db_segments if seg.language), None)
            or "auto"
        )

        mapping_confirmed = True
        role_map = {
            m.speaker_id: SpeakerRole(m.assigned_role)
            for m in db_mappings
        }
        raw_overrides = [
            SegmentRoleOverride(**ov)
            for ov in (db_mappings[0].segment_overrides_json or [])
        ]
        role_segments = SpeakerMappingStore.derive_role_attributed_segments(
            segments=raw_segments,
            role_map=role_map,
            segment_overrides=raw_overrides,
        )
        db.commit()

    # External Gemini call and deterministic validation run outside any open DB transaction/lock.
    try:
        extraction = await GeminiClinicalExtractor().extract(
            transcript=transcript_text,
            detected_language=detected_language,
            role_attributed_segments=role_segments or None,
            language_preference=payload.language_preference,
        )
    except NidanFlowServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    validation = ClinicalValidationEngine.validate(
        extraction,
        role_attributed_segments=role_segments or None,
    )
    process_resp = build_consultation_process_response(
        consultation_id=str(consultation_id),
        transcript=transcript_text,
        detected_language=detected_language,
        extraction=extraction,
        validation=validation,
        language_preference=payload.language_preference,
        role_attributed_segments=role_segments,
        speaker_mapping_confirmed=mapping_confirmed,
    )

    # TX2: Lock consultation, re-verify consent and input fingerprint, then atomically persist version & children.
    with get_session_factory()() as db:
        ctx = _resolve_tx_context(db, identity, x_clinic_id, x_request_id)
        ctx.require_permission(Permission.CLINICAL_NOTE_WRITE)
        TenantScopedRepository.lock_consultation(db, ctx, consultation_id)
        TenantScopedRepository.verify_recording_consent(
            db, ctx, consultation_id, payload.consent_token
        )

        fresh_segments = TenantScopedRepository.list_transcript_segments(db, ctx, consultation_id)
        fresh_mappings = TenantScopedRepository.list_active_speaker_mappings(
            db, ctx, consultation_id
        )
        if not fresh_mappings or _compute_extraction_input_fingerprint(fresh_segments, fresh_mappings) != input_fingerprint:
            raise HTTPException(
                status_code=409,
                detail="Consultation transcript or speaker mappings changed during clinical extraction. Please retry extraction.",
            )

        vitals_obj = process_resp.clinical_note.vitals
        patient_reported_list = list(getattr(vitals_obj, "patient_reported", None) or [])
        patient_reported_payload = (
            {"readings": [r.model_dump(mode="json") for r in patient_reported_list]}
            if patient_reported_list
            else {}
        )

        version = TenantScopedRepository.create_clinical_record_version(
            db,
            ctx,
            consultation_id=consultation_id,
            auto_chain_parent=True,
            record_status="DRAFT",
            chief_complaint=process_resp.clinical_note.chief_complaint,
            symptom_duration=process_resp.clinical_note.symptom_duration,
            clinical_assessment=process_resp.clinical_note.clinical_assessment,
            vitals_json=vitals_obj.model_dump(mode="json"),
            patient_reported_vitals_json=patient_reported_payload,
            lifestyle_advice=extraction.patient_advice,
            patient_summary_json=process_resp.patient_summary.model_dump(),
            historical_medications=process_resp.historical_medications,
            allergies=process_resp.allergies,
            medical_history=process_resp.medical_history,
            caregiver_context=process_resp.caregiver_context,
            unassigned_clinical_flags=process_resp.unassigned_clinical_flags,
            no_medication_decision_evidence=extraction.no_medication_decision_evidence,
            no_medication_decision_provenance=(
                extraction.no_medication_decision_provenance.model_dump()
                if extraction.no_medication_decision_provenance
                else {}
            ),
            prescription_intent=validation.prescription_intent.value,
            detected_language=detected_language,
            language_preference=payload.language_preference,
            speaker_mapping_confirmed=mapping_confirmed,
        )

        rx_payload = [
            {
                "medicine_name": rx.medicine_name,
                "dosage": rx.dosage,
                "frequency": rx.frequency,
                "duration": rx.duration,
                "instructions": None,
                "validation_status": rx.validation_status.value,
                "provenance_reference": (
                    ", ".join(rx.provenance.source_segment_ids)
                    if rx.provenance and rx.provenance.source_segment_ids
                    else None
                ),
                "uncertain": rx.validation_status != ValidationStatus.VERIFIED,
                "source_type": "AI_EXTRACTED",
            }
            for rx in process_resp.prescription
        ]
        prov_payload = [
            {
                "clinical_field": field_name,
                "source_segment_id": (
                    segment_ref_to_uuid.get(prov.source_segment_ids[0])
                    if prov.source_segment_ids
                    else None
                ),
                "source_speaker_id": prov.source_speaker_id,
                "source_role": prov.source_role.value,
                "extraction_confidence_category": prov.extraction_confidence,
                "attribution_status": prov.attribution_status.value,
            }
            for field_name, prov in process_resp.field_provenance.items()
        ]

        rx_rows, prov_rows = TenantScopedRepository.persist_prescription_and_provenance(
            db,
            ctx,
            consultation_id=consultation_id,
            version_id=version.id,
            prescription_items=rx_payload,
            provenance_entries=prov_payload,
        )

        # Invalidate any prior active approval if re-extracting over an existing consultation.
        TenantScopedRepository.invalidate_active_approvals(
            db, ctx, consultation_id, "New clinical record version extracted."
        )

        serialized_version = _serialize_clinical_record_version(version)
        content_hash = TenantScopedRepository.compute_canonical_content_hash(
            db, ctx, consultation_id, version.id
        )
        serialized_version.content_hash = content_hash
        serialized_rx = [
            PrescriptionItemOut(
                id=rx.id,
                medicine_name=rx.medicine_name,
                dosage=rx.dosage,
                frequency=rx.frequency,
                duration=rx.duration,
                instructions=rx.instructions,
                validation_status=rx.validation_status,
                provenance_reference=rx.provenance_reference,
                uncertain=rx.uncertain,
                source_type=rx.source_type,
            )
            for rx in rx_rows
        ]
        serialized_prov = [
            ClinicalProvenanceOut(
                id=p.id,
                clinical_field=p.clinical_field,
                source_segment_id=p.source_segment_id,
                source_speaker_id=p.source_speaker_id,
                source_role=p.source_role,
                extraction_confidence_category=p.extraction_confidence_category,
                attribution_status=p.attribution_status,
            )
            for p in prov_rows
        ]
        db.commit()

    return TenantExtractResponse(
        consultation_id=consultation_id,
        clinical_record_version_id=serialized_version.id,
        version_number=serialized_version.version_number,
        clinical_record_version=serialized_version,
        prescription_items=serialized_rx,
        clinical_provenance=serialized_prov,
        content_hash=content_hash,
        process_response=process_resp,
    )


@router.get(
    "/consultations/{consultation_id}/clinical-records/{version_id}/hash",
    response_model=TenantClinicalContentHashResponse,
)
def get_tenant_clinical_content_hash(
    consultation_id: uuid.UUID,
    version_id: uuid.UUID,
    ctx: TenantContext = Depends(get_tenant_context),
    session: Session = Depends(get_db_session),
) -> TenantClinicalContentHashResponse:
    ctx.require_permission(Permission.CLINICAL_NOTE_READ)
    version = TenantScopedRepository.get_clinical_record_version(session, ctx, version_id)
    if version.consultation_id != consultation_id:
        raise HTTPException(
            status_code=404,
            detail="Clinical record version not found for this consultation.",
        )
    content_hash = TenantScopedRepository.compute_canonical_content_hash(
        session, ctx, consultation_id, version_id
    )
    return TenantClinicalContentHashResponse(
        consultation_id=consultation_id,
        clinical_record_version_id=version.id,
        version_number=version.version_number,
        content_hash=content_hash,
        hash_algorithm="SHA-256",
    )


@router.post(
    "/consultations/{consultation_id}/correction/transcribe",
    response_model=TenantCorrectionTranscribeResponse,
)
async def transcribe_tenant_correction_command(
    consultation_id: uuid.UUID,
    file: UploadFile = File(...),
    language: str = Form("en"),
    duration_seconds: Optional[float] = Form(None),
    identity: AuthenticatedIdentity = Depends(get_authenticated_identity),
    x_clinic_id: Optional[str] = Header(default=None, alias="X-Clinic-Id"),
    x_request_id: Optional[str] = Header(default="", alias="X-Request-Id"),
) -> TenantCorrectionTranscribeResponse:
    with get_session_factory()() as db:
        ctx = _resolve_tx_context(db, identity, x_clinic_id, x_request_id)
        ctx.require_permission(Permission.CLINICAL_CORRECTION_CONFIRM)
        require_doctor_approver(ctx)
        TenantScopedRepository.get_consultation(db, ctx, consultation_id)
        db.commit()

    try:
        audio_bytes = await read_bounded_upload(file, settings.MAX_AUDIO_UPLOAD_BYTES)
        stt_res = await SarvamSTTProvider().transcribe(
            audio_bytes=audio_bytes,
            filename=file.filename or "correction.webm",
            content_type=file.content_type or "",
            language_preference=language,
            duration_seconds=duration_seconds,
        )
    except NidanFlowServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    return TenantCorrectionTranscribeResponse(
        command_text=stt_res.transcript,
        detected_language=stt_res.detected_language,
        provider=stt_res.provider,
    )


@router.post(
    "/consultations/{consultation_id}/correction/interpret",
    response_model=TenantCorrectionInterpretResponse,
)
async def interpret_tenant_correction_command(
    consultation_id: uuid.UUID,
    payload: TenantCorrectionInterpretRequest,
    identity: AuthenticatedIdentity = Depends(get_authenticated_identity),
    x_clinic_id: Optional[str] = Header(default=None, alias="X-Clinic-Id"),
    x_request_id: Optional[str] = Header(default="", alias="X-Request-Id"),
) -> TenantCorrectionInterpretResponse:
    with get_session_factory()() as db:
        ctx = _resolve_tx_context(db, identity, x_clinic_id, x_request_id)
        ctx.require_permission(Permission.CLINICAL_CORRECTION_CONFIRM)
        require_doctor_approver(ctx)
        ver = TenantScopedRepository.get_clinical_record_version(
            db, ctx, payload.clinical_record_version_id
        )
        if ver.consultation_id != consultation_id:
            raise HTTPException(
                status_code=404,
                detail="Clinical record version not found for this consultation.",
            )
        latest_ver_id = db.execute(
            select(ClinicalRecordVersion.id)
            .where(
                ClinicalRecordVersion.clinic_id == ctx.clinic_id,
                ClinicalRecordVersion.consultation_id == consultation_id,
            )
            .order_by(ClinicalRecordVersion.version_number.desc())
            .limit(1)
        ).scalar_one_or_none()
        if latest_ver_id != ver.id:
            raise HTTPException(
                status_code=409,
                detail="Target clinical record version is stale; reload latest version first.",
            )
        note_snapshot = ClinicalNoteOut(
            chief_complaint=ver.chief_complaint,
            symptom_duration=ver.symptom_duration,
            vitals=VitalsDetected(**(ver.vitals_json or {})),
            clinical_assessment=ver.clinical_assessment,
        )
        db.commit()

    try:
        patch_cmd = await VoiceCorrectionInterpreter().interpret(
            command_text=payload.command_text,
            clinical_note=note_snapshot,
        )
    except NidanFlowServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    with get_session_factory()() as db:
        ctx = _resolve_tx_context(db, identity, x_clinic_id, x_request_id)
        ctx.require_permission(Permission.CLINICAL_CORRECTION_CONFIRM)
        require_doctor_approver(ctx)
        latest_ver_id = db.execute(
            select(ClinicalRecordVersion.id)
            .where(
                ClinicalRecordVersion.clinic_id == ctx.clinic_id,
                ClinicalRecordVersion.consultation_id == consultation_id,
            )
            .order_by(ClinicalRecordVersion.version_number.desc())
            .limit(1)
        ).scalar_one_or_none()
        if latest_ver_id != payload.clinical_record_version_id:
            raise HTTPException(
                status_code=409,
                detail="Clinical record version changed while interpreting correction. Please retry.",
            )
        corr_event = TenantScopedRepository.record_correction_event(
            db,
            ctx,
            consultation_id=consultation_id,
            original_record_version_id=payload.clinical_record_version_id,
            correction_type=(
                patch_cmd.action.value
                if hasattr(patch_cmd.action, "value")
                else str(patch_cmd.action)
            ),
            affected_field=patch_cmd.target_field,
            proposed_value_reference=str(patch_cmd.proposed_value or "")[:255],
            status="PROPOSED",
        )
        corr_event_id = corr_event.id
        db.commit()

    return TenantCorrectionInterpretResponse(
        consultation_id=consultation_id,
        clinical_record_version_id=payload.clinical_record_version_id,
        correction_event_id=corr_event_id,
        command=patch_cmd,
        clinical_note_unchanged=True,
    )


@router.post(
    "/consultations/{consultation_id}/correction/apply",
    response_model=TenantCorrectionApplyResponse,
)
def apply_tenant_correction_command(
    consultation_id: uuid.UUID,
    payload: TenantCorrectionApplyRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    session: Session = Depends(get_db_session),
) -> TenantCorrectionApplyResponse:
    ctx.require_permission(Permission.CLINICAL_CORRECTION_CONFIRM)
    require_doctor_approver(ctx)
    if not payload.clinician_confirmed:
        raise HTTPException(
            status_code=400,
            detail="Explicit clinician confirmation (clinician_confirmed=true) is required.",
        )

    TenantScopedRepository.lock_consultation(session, ctx, consultation_id)
    orig = TenantScopedRepository.get_clinical_record_version(
        session, ctx, payload.original_record_version_id
    )
    if orig.consultation_id != consultation_id:
        raise HTTPException(
            status_code=404,
            detail="Clinical record version not found for this consultation.",
        )

    prior_rx = session.execute(
        select(PrescriptionItem).where(
            PrescriptionItem.clinic_id == ctx.clinic_id,
            PrescriptionItem.clinical_record_version_id == orig.id,
        )
    ).scalars().all()
    note_snapshot = {
        "vitals": dict(orig.vitals_json or {}),
        "assessment": orig.clinical_assessment,
        "followUpInstructions": orig.follow_up,
        "dietLifestyleInstructions": orig.lifestyle_advice,
        "prescription": [
            {
                "id": str(r.id),
                "medicine": r.medicine_name,
                "dosage": r.dosage,
                "frequency": r.frequency,
                "duration": r.duration,
                "instructions": r.instructions,
                "provenance_reference": r.provenance_reference,
                "uncertain": r.uncertain,
                "source_type": r.source_type,
            }
            for r in prior_rx
        ],
    }
    try:
        applied = VoiceCorrectionApplier.apply(
            consultation_id=str(consultation_id),
            command=payload.command,
            clinical_note=note_snapshot,
            clinician_confirmed=True,
        )
    except NidanFlowServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    updated_note = applied.updated_clinical_note
    updated_fields = {
        "clinical_assessment": updated_note.get("assessment"),
        "follow_up": updated_note.get("followUpInstructions"),
        "lifestyle_advice": updated_note.get("dietLifestyleInstructions"),
        "vitals_json": updated_note.get("vitals") or {},
    }
    updated_prescriptions = [
        {
            "medicine_name": row.get("medicine") or row.get("medicine_name") or "",
            "dosage": row.get("dosage"),
            "frequency": row.get("frequency"),
            "duration": row.get("duration"),
            "instructions": row.get("instructions"),
            "validation_status": "NEEDS_REVIEW" if row.get("uncertain") else "VERIFIED",
            "provenance_reference": row.get("provenance_reference"),
            "uncertain": bool(row.get("uncertain")),
            "source_type": "CLINICIAN_EDITED",
        }
        for row in (updated_note.get("prescription") or [])
    ]
    new_version, corr_event = TenantScopedRepository.apply_correction_create_version(
        session,
        ctx,
        consultation_id=consultation_id,
        original_version_id=orig.id,
        correction_type=(
            payload.command.action.value
            if hasattr(payload.command.action, "value")
            else str(payload.command.action)
        ),
        affected_field=payload.command.target_field,
        updated_fields=updated_fields,
        updated_prescriptions=updated_prescriptions,
        command_reference=payload.command_reference,
        previous_value_reference=str(applied.audit_event.current_value or "")[:255],
        proposed_value_reference=str(applied.audit_event.proposed_value or "")[:255],
    )
    content_hash = TenantScopedRepository.compute_canonical_content_hash(
        session, ctx, consultation_id, new_version.id
    )
    serialized = _serialize_clinical_record_version(new_version)
    serialized.content_hash = content_hash
    session.commit()

    return TenantCorrectionApplyResponse(
        consultation_id=consultation_id,
        original_record_version_id=orig.id,
        updated_record_version_id=new_version.id,
        version_number=new_version.version_number,
        content_hash=content_hash,
        correction_event_id=corr_event.id,
        status=corr_event.status,
        clinical_record_version=serialized,
    )


@router.post(
    "/consultations/{consultation_id}/synthesize",
    response_model=TenantSynthesisResponse,
)
async def synthesize_tenant_patient_audio(
    consultation_id: uuid.UUID,
    payload: TenantSynthesisRequest,
    identity: AuthenticatedIdentity = Depends(get_authenticated_identity),
    x_clinic_id: Optional[str] = Header(default=None, alias="X-Clinic-Id"),
    x_request_id: Optional[str] = Header(default="", alias="X-Request-Id"),
) -> TenantSynthesisResponse:
    with get_session_factory()() as db:
        ctx = _resolve_tx_context(db, identity, x_clinic_id, x_request_id)
        ctx.require_permission(Permission.CLINICAL_NOTE_WRITE)
        consultation = TenantScopedRepository.get_consultation(db, ctx, consultation_id)
        TenantScopedRepository.verify_consent_token(
            db,
            ctx,
            consultation_id,
            payload.consent_token,
            consent_type="PATIENT_AUDIO_SUMMARY",
            purpose=CONSENT_TYPE_PURPOSES["PATIENT_AUDIO_SUMMARY"],
            patient_id=consultation.patient_id,
        )
        TenantScopedRepository.verify_active_approval_for_synthesis(
            db, ctx, consultation_id, payload.clinical_record_version_id, requested_text=payload.text
        )
        db.commit()

    fallback_resp: Optional[TenantSynthesisResponse] = None
    tts_result = None
    try:
        tts_result = await SarvamTTSProvider().synthesize(
            text=payload.text,
            language_code=payload.language_code,
            speaker=payload.speaker,
        )
    except ProviderNotConfiguredError as exc:
        fallback_resp = TenantSynthesisResponse(
            consultation_id=consultation_id,
            clinical_record_version_id=payload.clinical_record_version_id,
            artifact_id=None,
            provider="browser-fallback-recommended",
            audio_base64=None,
            content_type=None,
            language_code=payload.language_code,
            speaker=payload.speaker,
            fallback_recommended=True,
            message=str(exc),
        )
    except NidanFlowServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    if fallback_resp is not None:
        return fallback_resp

    with get_session_factory()() as db:
        ctx = _resolve_tx_context(db, identity, x_clinic_id, x_request_id)
        ctx.require_permission(Permission.CLINICAL_NOTE_WRITE)
        consultation = TenantScopedRepository.get_consultation(db, ctx, consultation_id)
        TenantScopedRepository.verify_consent_token(
            db,
            ctx,
            consultation_id,
            payload.consent_token,
            consent_type="PATIENT_AUDIO_SUMMARY",
            purpose=CONSENT_TYPE_PURPOSES["PATIENT_AUDIO_SUMMARY"],
            patient_id=consultation.patient_id,
        )
        TenantScopedRepository.verify_active_approval_for_synthesis(
            db, ctx, consultation_id, payload.clinical_record_version_id, requested_text=payload.text
        )

        audio_bytes = (
            base64.b64decode(tts_result.audio_base64)
            if tts_result.audio_base64
            else b""
        )
        if not audio_bytes:
            raise HTTPException(status_code=502, detail="TTS provider returned empty audio.")
        content_type = tts_result.content_type or "audio/wav"
        checksum = hashlib.sha256(audio_bytes).hexdigest()
        artifact = TenantScopedRepository.record_consultation_artifact(
            db,
            ctx,
            consultation_id=consultation_id,
            artifact_type="PATIENT_SUMMARY_AUDIO",
            storage_object_key=f"tts/{consultation_id}/{uuid.uuid4()}.wav",
            content_type=content_type,
            file_size_bytes=len(audio_bytes),
            checksum=checksum,
            clinical_record_version_id=payload.clinical_record_version_id,
            language_code=payload.language_code,
        )
        canonical_key = build_storage_object_key(consultation_id, artifact.id)
        artifact.storage_object_key = canonical_key
        artifact_id = artifact.id

        try:
            save_audio_atomic(
                canonical_key,
                audio_bytes,
                expected_checksum=checksum,
                content_type=content_type,
            )
        except AudioStorageError as exc:
            db.rollback()
            raise HTTPException(
                status_code=500,
                detail="Failed to persist synthesized audio artifact.",
            ) from exc

        try:
            db.commit()
        except Exception:
            delete_audio_best_effort(canonical_key)
            raise

    return TenantSynthesisResponse(
        consultation_id=consultation_id,
        clinical_record_version_id=payload.clinical_record_version_id,
        artifact_id=artifact_id,
        provider=tts_result.provider,
        audio_base64=tts_result.audio_base64,
        content_type=tts_result.content_type,
        language_code=tts_result.language_code,
        speaker=tts_result.speaker,
        fallback_recommended=False,
        message=None,
    )


@router.post(
    "/consultations/{consultation_id}/communications",
    response_model=TenantCommunicationOut,
)
def record_tenant_communication(
    consultation_id: uuid.UUID,
    payload: TenantCommunicationCreateRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    session: Session = Depends(get_db_session),
) -> TenantCommunicationOut:
    ctx.require_permission(Permission.CLINICAL_NOTE_WRITE)
    consultation = TenantScopedRepository.lock_consultation(session, ctx, consultation_id)
    required_consent_type = COMMUNICATION_CHANNEL_CONSENT_TYPES[payload.communication_channel]
    channel_consent = TenantScopedRepository.verify_consent_token(
        session,
        ctx,
        consultation_id,
        payload.consent_token,
        consent_type=required_consent_type,
        purpose=CONSENT_TYPE_PURPOSES[required_consent_type],
        patient_id=consultation.patient_id,
    )
    if payload.recipient_type == "CAREGIVER":
        if not payload.caregiver_consent_token:
            raise HTTPException(
                status_code=403,
                detail="Caregiver sharing requires explicit CAREGIVER_SHARING consent token.",
            )
        TenantScopedRepository.verify_consent_token(
            session,
            ctx,
            consultation_id,
            payload.caregiver_consent_token,
            consent_type="CAREGIVER_SHARING",
            purpose=CONSENT_TYPE_PURPOSES["CAREGIVER_SHARING"],
            patient_id=consultation.patient_id,
            recipient_contact_reference=payload.recipient_contact_reference,
        )
    rec, duplicate_reused = TenantScopedRepository.record_communication_handoff_idempotent(
        session,
        ctx,
        consultation_id=consultation_id,
        clinical_record_version_id=payload.clinical_record_version_id,
        communication_channel=payload.communication_channel,
        language_code=payload.language_code,
        recipient_type=payload.recipient_type,
        recipient_contact_reference=payload.recipient_contact_reference,
        consent_event_id=channel_consent.id,
        status="HANDOFF_INITIATED",
        provider_reference=None,
    )
    session.commit()
    return TenantCommunicationOut(
        id=rec.id,
        consultation_id=rec.consultation_id,
        clinical_record_version_id=rec.clinical_record_version_id,
        recipient_patient_id=rec.recipient_patient_id,
        recipient_type=rec.recipient_type,
        communication_channel=rec.communication_channel,
        status=rec.status,
        language_code=rec.language_code,
        provider_reference=rec.provider_reference,
        delivery_configured=False,
        created_at=rec.created_at,
        duplicate_reused=duplicate_reused,
    )


@router.get(
    "/consultations/{consultation_id}/communications",
    response_model=list[TenantCommunicationOut],
)
def list_tenant_communications(
    consultation_id: uuid.UUID,
    ctx: TenantContext = Depends(get_tenant_context),
    session: Session = Depends(get_db_session),
) -> list[TenantCommunicationOut]:
    rows = TenantScopedRepository.list_consultation_communications(
        session, ctx, consultation_id
    )
    return [
        TenantCommunicationOut(
            id=rec.id,
            consultation_id=rec.consultation_id,
            clinical_record_version_id=rec.clinical_record_version_id,
            recipient_patient_id=rec.recipient_patient_id,
            recipient_type=rec.recipient_type,
            communication_channel=rec.communication_channel,
            status=rec.status,
            language_code=rec.language_code,
            provider_reference=rec.provider_reference,
            delivery_configured=bool(rec.provider_reference),
            created_at=rec.created_at,
            duplicate_reused=False,
        )
        for rec in rows
    ]


@router.post(
    "/consultations/{consultation_id}/patient-explanation",
    response_model=TenantPatientExplanationResponse,
)
async def generate_tenant_patient_explanation(
    consultation_id: uuid.UUID,
    payload: TenantPatientExplanationRequest,
    identity: AuthenticatedIdentity = Depends(get_authenticated_identity),
    x_clinic_id: Optional[str] = Header(default=None, alias="X-Clinic-Id"),
    x_request_id: Optional[str] = Header(default="", alias="X-Request-Id"),
) -> TenantPatientExplanationResponse:
    """Generate a multilingual patient-friendly explanation strictly from an approved record."""
    with get_session_factory()() as db:
        ctx = _resolve_tx_context(db, identity, x_clinic_id, x_request_id)
        ctx.require_permission(Permission.CLINICAL_NOTE_WRITE)
        consultation = TenantScopedRepository.get_consultation(db, ctx, consultation_id)
        TenantScopedRepository.verify_consent_token(
            db,
            ctx,
            consultation_id,
            payload.consent_token,
            consent_type="PATIENT_AUDIO_SUMMARY",
            purpose=CONSENT_TYPE_PURPOSES["PATIENT_AUDIO_SUMMARY"],
            patient_id=consultation.patient_id,
        )
        approval, ver = TenantScopedRepository.verify_active_approval_for_synthesis(
            db, ctx, consultation_id, payload.clinical_record_version_id
        )
        initial_hash = approval.content_hash
        rx_rows = db.execute(
            select(PrescriptionItem).where(
                PrescriptionItem.clinic_id == ctx.clinic_id,
                PrescriptionItem.clinical_record_version_id == ver.id,
            )
        ).scalars().all()
        snapshot = {
            "chief_complaint": ver.chief_complaint,
            "symptom_duration": ver.symptom_duration,
            "clinical_assessment": ver.clinical_assessment,
            "prescription_intent": ver.prescription_intent,
            "prescriptions": [
                {
                    "medicine_name": r.medicine_name,
                    "dosage": r.dosage,
                    "frequency": r.frequency,
                    "duration": r.duration,
                    "instructions": r.instructions,
                    "uncertain": r.uncertain,
                }
                for r in rx_rows
            ],
            "follow_up": ver.follow_up,
            "lifestyle_advice": ver.lifestyle_advice,
            "precautions": ver.precautions,
            "patient_summary": ver.patient_summary_json or {},
        }
        db.commit()

    try:
        result = await PatientExplanationService().generate(
            approved_snapshot=snapshot,
            language=payload.language,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # TX2: Revalidate consent, active approval, and unchanged canonical hash before returning
    with get_session_factory()() as db:
        ctx = _resolve_tx_context(db, identity, x_clinic_id, x_request_id)
        ctx.require_permission(Permission.CLINICAL_NOTE_WRITE)
        consultation = TenantScopedRepository.get_consultation(db, ctx, consultation_id)
        TenantScopedRepository.verify_consent_token(
            db,
            ctx,
            consultation_id,
            payload.consent_token,
            consent_type="PATIENT_AUDIO_SUMMARY",
            purpose=CONSENT_TYPE_PURPOSES["PATIENT_AUDIO_SUMMARY"],
            patient_id=consultation.patient_id,
        )
        approval2, _ = TenantScopedRepository.verify_active_approval_for_synthesis(
            db, ctx, consultation_id, payload.clinical_record_version_id
        )
        if approval2.content_hash != initial_hash:
            raise HTTPException(
                status_code=409,
                detail="Clinical record changed during explanation generation. Please retry.",
            )
        db.commit()

    return TenantPatientExplanationResponse(
        consultation_id=consultation_id,
        clinical_record_version_id=payload.clinical_record_version_id,
        content_hash=initial_hash,
        language=result.language,
        explanation_text=result.explanation_text,
        english_reference=result.english_reference,
        provider=result.provider,
        fallback_used=result.fallback_used,
        safety_note=result.safety_note,
    )


class TenantReminderCreateRequest(BaseModel):
    clinical_record_version_id: uuid.UUID
    reminder_type: str = Field(..., pattern="^(MEDICATION|FOLLOW_UP|CARE_INSTRUCTION)$")
    channel: str = Field(default="PWA_PUSH", pattern="^(WHATSAPP|SMS|PWA_PUSH)$")
    title: str = Field(..., min_length=1, max_length=240)
    schedule_text: str = Field(..., min_length=1, max_length=240)
    scheduled_for: Optional[datetime] = None
    timezone: str = Field(default="Asia/Kolkata", min_length=2, max_length=64)
    idempotency_key: str = Field(..., min_length=1, max_length=128)
    consent_token: Optional[str] = Field(default=None, max_length=256)
    prescription_item_id: Optional[uuid.UUID] = None


class TenantReminderOut(BaseModel):
    id: uuid.UUID
    clinic_id: uuid.UUID
    patient_id: uuid.UUID
    consultation_id: uuid.UUID
    clinical_record_version_id: uuid.UUID
    reminder_type: str
    channel: str
    title: str
    schedule_text: str
    scheduled_for: Optional[datetime] = None
    timezone: str
    status: str
    provider_configured: bool = False
    duplicate_reused: bool = False


@router.post(
    "/consultations/{consultation_id}/reminders",
    response_model=TenantReminderOut,
)
def create_tenant_patient_reminder(
    consultation_id: uuid.UUID,
    payload: TenantReminderCreateRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    session: Session = Depends(get_db_session),
) -> TenantReminderOut:
    """Create an idempotent, approval-gated reminder strictly from approved records."""
    ctx.require_permission(Permission.CLINICAL_NOTE_WRITE)
    consultation = TenantScopedRepository.lock_consultation(session, ctx, consultation_id)
    TenantScopedRepository.verify_active_approval_for_synthesis(
        session, ctx, consultation_id, payload.clinical_record_version_id
    )

    if payload.channel in ("WHATSAPP", "SMS"):
        required_type = COMMUNICATION_CHANNEL_CONSENT_TYPES[payload.channel]
        TenantScopedRepository.verify_consent_token(
            session,
            ctx,
            consultation_id,
            payload.consent_token,
            consent_type=required_type,
            purpose=CONSENT_TYPE_PURPOSES[required_type],
            patient_id=consultation.patient_id,
        )

    if payload.reminder_type == "MEDICATION" and payload.prescription_item_id is not None:
        rx = session.execute(
            select(PrescriptionItem).where(
                PrescriptionItem.clinic_id == ctx.clinic_id,
                PrescriptionItem.clinical_record_version_id == payload.clinical_record_version_id,
                PrescriptionItem.id == payload.prescription_item_id,
            )
        ).scalar_one_or_none()
        if rx is None:
            raise HTTPException(status_code=404, detail="Prescription item not found on approved version.")
        if rx.uncertain:
            raise HTTPException(
                status_code=400,
                detail="Cannot create a medication reminder from an uncertain/ambiguous prescription.",
            )

    existing = session.execute(
        select(PatientReminder).where(
            PatientReminder.patient_id == consultation.patient_id,
            PatientReminder.idempotency_key == payload.idempotency_key.strip(),
        )
    ).scalar_one_or_none()
    if existing is not None:
        if existing.clinic_id != ctx.clinic_id:
            raise HTTPException(status_code=409, detail="Reminder idempotency key conflict.")
        return TenantReminderOut(
            id=existing.id,
            clinic_id=existing.clinic_id,
            patient_id=existing.patient_id,
            consultation_id=existing.consultation_id,
            clinical_record_version_id=existing.clinical_record_version_id,
            reminder_type=existing.reminder_type,
            channel=existing.channel,
            title=existing.title,
            schedule_text=existing.schedule_text,
            scheduled_for=existing.scheduled_for,
            timezone=existing.timezone,
            status=existing.status,
            provider_configured=existing.provider_configured,
            duplicate_reused=True,
        )

    initial_status = "SCHEDULED" if payload.channel == "PWA_PUSH" else "PENDING_PROVIDER"
    rem = PatientReminder(
        clinic_id=ctx.clinic_id,
        patient_id=consultation.patient_id,
        consultation_id=consultation.id,
        clinical_record_version_id=payload.clinical_record_version_id,
        reminder_type=payload.reminder_type,
        channel=payload.channel,
        title=payload.title.strip(),
        schedule_text=payload.schedule_text.strip(),
        scheduled_for=payload.scheduled_for,
        timezone=payload.timezone.strip(),
        status=initial_status,
        provider_configured=False,
        idempotency_key=payload.idempotency_key.strip(),
    )
    session.add(rem)
    session.flush()
    TenantScopedRepository.record_audit_event(
        session,
        ctx,
        "PATIENT_REMINDER_CREATED",
        "patient_reminder",
        str(rem.id),
        metadata={
            "consultation_id": str(consultation_id),
            "reminder_type": rem.reminder_type,
            "channel": rem.channel,
            "status": rem.status,
        },
    )
    session.commit()
    return TenantReminderOut(
        id=rem.id,
        clinic_id=rem.clinic_id,
        patient_id=rem.patient_id,
        consultation_id=rem.consultation_id,
        clinical_record_version_id=rem.clinical_record_version_id,
        reminder_type=rem.reminder_type,
        channel=rem.channel,
        title=rem.title,
        schedule_text=rem.schedule_text,
        scheduled_for=rem.scheduled_for,
        timezone=rem.timezone,
        status=rem.status,
        provider_configured=rem.provider_configured,
        duplicate_reused=False,
    )


@router.post(
    "/reminders/{reminder_id}/cancel",
    response_model=TenantReminderOut,
)
def cancel_tenant_patient_reminder(
    reminder_id: uuid.UUID,
    ctx: TenantContext = Depends(get_tenant_context),
    session: Session = Depends(get_db_session),
) -> TenantReminderOut:
    ctx.require_permission(Permission.CLINICAL_NOTE_WRITE)
    rem = session.execute(
        select(PatientReminder).where(
            PatientReminder.clinic_id == ctx.clinic_id,
            PatientReminder.id == reminder_id,
        )
    ).scalar_one_or_none()
    if rem is None:
        raise HTTPException(status_code=404, detail="Reminder not found in this clinic.")
    rem.status = "CANCELLED"
    TenantScopedRepository.record_audit_event(
        session,
        ctx,
        "PATIENT_REMINDER_CANCELLED",
        "patient_reminder",
        str(rem.id),
        metadata={"consultation_id": str(rem.consultation_id)},
    )
    session.commit()
    return TenantReminderOut(
        id=rem.id,
        clinic_id=rem.clinic_id,
        patient_id=rem.patient_id,
        consultation_id=rem.consultation_id,
        clinical_record_version_id=rem.clinical_record_version_id,
        reminder_type=rem.reminder_type,
        channel=rem.channel,
        title=rem.title,
        schedule_text=rem.schedule_text,
        scheduled_for=rem.scheduled_for,
        timezone=rem.timezone,
        status=rem.status,
        provider_configured=rem.provider_configured,
        duplicate_reused=False,
    )


class PatientActivationTokenRequest(BaseModel):
    ttl_hours: int = Field(default=72, ge=1, le=168)


class PatientActivationTokenResponse(BaseModel):
    patient_id: uuid.UUID
    patient_reference: str
    activation_token: str
    expires_at: datetime


@router.post(
    "/patients/{patient_id}/activation-token",
    response_model=PatientActivationTokenResponse,
    status_code=201,
)
def issue_patient_activation_token(
    patient_id: uuid.UUID,
    payload: PatientActivationTokenRequest = PatientActivationTokenRequest(),
    ctx: TenantContext = Depends(get_tenant_context),
    session: Session = Depends(get_db_session),
) -> PatientActivationTokenResponse:
    """Issue a single-use, expiring activation token for a patient linked to this clinic (AUD-001)."""
    ctx.require_permission(Permission.PATIENT_WRITE)
    _link, patient = TenantScopedRepository.get_clinic_patient(session, ctx, patient_id)

    now = datetime.now(timezone.utc)
    # Revoke any previously unused tokens for this clinic+patient.
    prior_tokens = session.execute(
        select(PatientActivationToken).where(
            PatientActivationToken.clinic_id == ctx.clinic_id,
            PatientActivationToken.patient_id == patient.id,
            PatientActivationToken.consumed_at.is_(None),
            PatientActivationToken.revoked_at.is_(None),
        )
    ).scalars().all()
    for pt in prior_tokens:
        pt.revoked_at = now

    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    expires_at = now + timedelta(hours=payload.ttl_hours)

    record = PatientActivationToken(
        clinic_id=ctx.clinic_id,
        patient_id=patient.id,
        token_hash=token_hash,
        created_by_user_id=ctx.user_id,
        expires_at=expires_at,
    )
    session.add(record)
    session.flush()
    TenantScopedRepository.record_audit_event(
        session,
        ctx,
        "PATIENT_ACTIVATION_TOKEN_ISSUED",
        "patient",
        str(patient.id),
        metadata={"token_id": str(record.id), "expires_at": expires_at.isoformat()},
    )
    session.commit()
    return PatientActivationTokenResponse(
        patient_id=patient.id,
        patient_reference=patient.patient_reference,
        activation_token=raw_token,
        expires_at=expires_at,
    )
