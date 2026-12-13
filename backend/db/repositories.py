"""Tenant-scoped PostgreSQL repository operations for NidanFlow."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from enum import Enum
import hashlib
import json
import secrets
from typing import Any, Optional
import uuid

from fastapi import HTTPException
from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from config import settings

from db.models import (
    AuditEvent,
    ClinicalApproval,
    ClinicalCorrectionEvent,
    ClinicalProvenance,
    ClinicalRecordVersion,
    ClinicPatient,
    CommunicationRecord,
    ConsentEvent,
    Consultation,
    ConsultationArtifact,
    Patient,
    PrescriptionItem,
    SpeakerMapping,
    TranscriptSegment,
    TranscriptionJob,
)
from services.auth.base import AuthorizationError, Permission, TenantContext
from services.auth.context import require_doctor_approver


CONSENT_TYPE_PURPOSES: dict[str, str] = {
    "RECORDING": "ambient_clinical_recording",
    "AI_PROCESSING": "ai_clinical_processing",
    "PATIENT_AUDIO_SUMMARY": "patient_audio_summary_generation",
    "WHATSAPP_COMMUNICATION": "patient_whatsapp_communication",
    "SMS_COMMUNICATION": "patient_sms_communication",
    "EMAIL_COMMUNICATION": "patient_email_communication",
    "CAREGIVER_SHARING": "caregiver_summary_sharing",
}

COMMUNICATION_CHANNEL_CONSENT_TYPES: dict[str, str] = {
    "WHATSAPP": "WHATSAPP_COMMUNICATION",
    "SMS": "SMS_COMMUNICATION",
    "EMAIL": "EMAIL_COMMUNICATION",
    "IN_CLINIC": "PATIENT_AUDIO_SUMMARY",
}


def hash_contact_reference(contact_reference: str) -> str:
    """Return a deterministic SHA-256 reference token without exposing raw contact info."""
    normalized = (contact_reference or "").strip().lower()
    return f"recipient_sha256:{hashlib.sha256(normalized.encode('utf-8')).hexdigest()}"


def _normalize_optional_contact_reference(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


class TenantScopedRepository:
    """All clinical and patient reads/writes are scoped to `TenantContext.clinic_id`."""

    @staticmethod
    def record_audit_event(
        session: Session,
        ctx: TenantContext,
        action: str,
        entity_type: str,
        entity_id: str,
        outcome: str = "SUCCESS",
        metadata: Optional[dict] = None,
    ) -> AuditEvent:
        event = AuditEvent(
            organization_id=ctx.organization_id,
            clinic_id=ctx.clinic_id,
            actor_user_id=ctx.user_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            request_reference=ctx.request_reference or None,
            outcome=outcome,
            metadata_json=metadata or {},
        )
        session.add(event)
        session.flush()
        if outcome == "DENIED":
            session.commit()
        return event

    @classmethod
    def get_clinic_patient(
        cls,
        session: Session,
        ctx: TenantContext,
        patient_id: uuid.UUID,
    ) -> tuple[ClinicPatient, Patient]:
        try:
            ctx.require_permission(Permission.PATIENT_READ)
        except AuthorizationError:
            cls.record_audit_event(
                session, ctx, "PATIENT_READ_DENIED", "patient", str(patient_id), outcome="DENIED"
            )
            raise

        row = session.execute(
            select(ClinicPatient, Patient)
            .join(Patient, Patient.id == ClinicPatient.patient_id)
            .where(
                ClinicPatient.clinic_id == ctx.clinic_id,
                ClinicPatient.patient_id == patient_id,
            )
        ).first()
        if row is None:
            raise HTTPException(status_code=404, detail="Patient not found in this clinic.")

        cls.record_audit_event(
            session, ctx, "PATIENT_READ", "patient", str(patient_id), outcome="SUCCESS"
        )
        return row[0], row[1]

    @classmethod
    def get_consultation(
        cls,
        session: Session,
        ctx: TenantContext,
        consultation_id: uuid.UUID,
    ) -> Consultation:
        try:
            ctx.require_permission(Permission.CONSULTATION_READ)
        except AuthorizationError:
            cls.record_audit_event(
                session,
                ctx,
                "CONSULTATION_READ_DENIED",
                "consultation",
                str(consultation_id),
                outcome="DENIED",
            )
            raise

        consultation = session.execute(
            select(Consultation).where(
                Consultation.clinic_id == ctx.clinic_id,
                Consultation.id == consultation_id,
            )
        ).scalar_one_or_none()
        if consultation is None:
            raise HTTPException(status_code=404, detail="Consultation not found in this clinic.")
        return consultation

    @classmethod
    def get_clinical_record_version(
        cls,
        session: Session,
        ctx: TenantContext,
        version_id: uuid.UUID,
    ) -> ClinicalRecordVersion:
        try:
            ctx.require_permission(Permission.CLINICAL_NOTE_READ)
        except AuthorizationError:
            cls.record_audit_event(
                session,
                ctx,
                "CLINICAL_RECORD_READ_DENIED",
                "clinical_record_version",
                str(version_id),
                outcome="DENIED",
            )
            raise

        version = session.execute(
            select(ClinicalRecordVersion).where(
                ClinicalRecordVersion.clinic_id == ctx.clinic_id,
                ClinicalRecordVersion.id == version_id,
            )
        ).scalar_one_or_none()
        if version is None:
            raise HTTPException(
                status_code=404, detail="Clinical record version not found in this clinic."
            )
        return version

    @classmethod
    def approve_clinical_record_version(
        cls,
        session: Session,
        ctx: TenantContext,
        consultation_id: uuid.UUID,
        version_id: uuid.UUID,
        content_hash: Optional[str] = None,
    ) -> ClinicalApproval:
        """
        Transactionally approve a specific clinical_record_version as the authenticated DOCTOR.
        Always computes the canonical SHA-256 hash server-side (never trusts client-supplied hashes).
        """
        try:
            require_doctor_approver(ctx)
        except AuthorizationError:
            cls.record_audit_event(
                session,
                ctx,
                "CLINICAL_APPROVAL_DENIED",
                "clinical_record_version",
                str(version_id),
                outcome="DENIED",
                metadata={"role": ctx.role.value},
            )
            raise

        version = cls.get_clinical_record_version(session, ctx, version_id)
        if version.consultation_id != consultation_id:
            raise HTTPException(
                status_code=400,
                detail="Clinical record version does not belong to the specified consultation.",
            )

        consultation_stmt = select(Consultation).where(
            Consultation.clinic_id == ctx.clinic_id,
            Consultation.id == consultation_id,
        )
        if session.bind is not None and session.bind.dialect.name == "postgresql":
            consultation_stmt = consultation_stmt.with_for_update()
        consultation = session.execute(consultation_stmt).scalar_one_or_none()
        if consultation is None:
            raise HTTPException(status_code=404, detail="Consultation not found in this clinic.")

        server_hash = cls.compute_canonical_content_hash(session, ctx, consultation_id, version_id)
        _ = content_hash  # Client-supplied hashes are never trusted or persisted.

        now = datetime.now(timezone.utc)
        active_prior = session.execute(
            select(ClinicalApproval).where(
                ClinicalApproval.clinic_id == ctx.clinic_id,
                ClinicalApproval.consultation_id == consultation_id,
                ClinicalApproval.approval_status == "APPROVED",
            )
        ).scalars().all()
        for prev in active_prior:
            prev.approval_status = "INVALIDATED"
            prev.invalidated_at = now
            prev.invalidation_reason = "Superseded by newer clinician approval."

        approval = ClinicalApproval(
            clinic_id=ctx.clinic_id,
            consultation_id=consultation_id,
            clinical_record_version_id=version_id,
            approved_by_user_id=ctx.user_id,
            approval_status="APPROVED",
            content_hash=server_hash,
            hash_algorithm="SHA-256",
            approved_at=now,
        )
        session.add(approval)
        session.flush()

        cls.record_audit_event(
            session,
            ctx,
            "CLINICAL_RECORD_APPROVED",
            "clinical_approval",
            str(approval.id),
            outcome="SUCCESS",
            metadata={
                "consultation_id": str(consultation_id),
                "clinical_record_version_id": str(version_id),
                "content_hash": server_hash,
            },
        )
        return approval

    @staticmethod
    def _lock_consultation(
        session: Session,
        ctx: TenantContext,
        consultation_id: uuid.UUID,
    ) -> Consultation:
        stmt = select(Consultation).where(
            Consultation.clinic_id == ctx.clinic_id,
            Consultation.id == consultation_id,
        )
        if session.bind is not None and session.bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update()
        consultation = session.execute(stmt).scalar_one_or_none()
        if consultation is None:
            raise HTTPException(status_code=404, detail="Consultation not found in this clinic.")
        return consultation

    @classmethod
    def create_or_resolve_clinic_patient(
        cls,
        session: Session,
        ctx: TenantContext,
        *,
        patient_reference: str,
        full_name: str,
        clinic_patient_number: str,
        date_of_birth: Optional[date] = None,
        sex: Optional[str] = None,
        primary_phone: Optional[str] = None,
        preferred_language: str = "kn",
    ) -> tuple[ClinicPatient, Patient]:
        ctx.require_permission(Permission.PATIENT_WRITE)
        ref = patient_reference.strip()
        cpn = clinic_patient_number.strip()

        existing = session.execute(
            select(ClinicPatient, Patient)
            .join(Patient, Patient.id == ClinicPatient.patient_id)
            .where(
                ClinicPatient.clinic_id == ctx.clinic_id,
                (Patient.patient_reference == ref) | (ClinicPatient.clinic_patient_number == cpn),
            )
        ).first()
        if existing is not None:
            return existing[0], existing[1]

        pid = uuid.uuid4()
        try:
            with session.begin_nested():
                if session.bind is not None and session.bind.dialect.name == "postgresql":
                    pid = session.execute(
                        text(
                            "SELECT public.create_or_link_clinic_patient("
                            ":pid, :pref, :name, :dob, :sex, :phone, :lang, :cpn, :uid)"
                        ),
                        {
                            "pid": str(pid),
                            "pref": ref,
                            "name": full_name.strip(),
                            "dob": date_of_birth,
                            "sex": sex,
                            "phone": primary_phone,
                            "lang": preferred_language or "kn",
                            "cpn": cpn,
                            "uid": str(ctx.user_id),
                        },
                    ).scalar_one()
                else:
                    patient = Patient(
                        id=pid,
                        patient_reference=ref,
                        full_name=full_name.strip(),
                        date_of_birth=date_of_birth,
                        sex=sex,
                        primary_phone=primary_phone,
                        preferred_language=preferred_language or "kn",
                    )
                    session.add(patient)
                    session.flush()
                    session.add(
                        ClinicPatient(
                            clinic_id=ctx.clinic_id,
                            patient_id=pid,
                            clinic_patient_number=cpn,
                            registration_status="ACTIVE",
                            created_by=ctx.user_id,
                        )
                    )
                    session.flush()
        except IntegrityError as exc:
            existing_after = session.execute(
                select(ClinicPatient, Patient)
                .join(Patient, Patient.id == ClinicPatient.patient_id)
                .where(
                    ClinicPatient.clinic_id == ctx.clinic_id,
                    or_(Patient.patient_reference == ref, ClinicPatient.clinic_patient_number == cpn),
                )
            ).first()
            if existing_after is not None:
                return existing_after[0], existing_after[1]
            raise HTTPException(
                status_code=409,
                detail="Patient reference conflicts with an existing record.",
            ) from exc

        row = session.execute(
            select(ClinicPatient, Patient)
            .join(Patient, Patient.id == ClinicPatient.patient_id)
            .where(
                ClinicPatient.clinic_id == ctx.clinic_id,
                ClinicPatient.patient_id == pid,
            )
        ).first()
        assert row is not None
        cls.record_audit_event(session, ctx, "PATIENT_CREATED", "patient", str(pid))
        return row[0], row[1]

    @classmethod
    def create_consultation(
        cls,
        session: Session,
        ctx: TenantContext,
        *,
        patient_id: uuid.UUID,
        primary_doctor_user_id: Optional[uuid.UUID] = None,
        consultation_type: str = "OPD",
        consultation_status: str = "CREATED",
    ) -> Consultation:
        ctx.require_permission(Permission.CONSULTATION_WRITE)
        link = session.execute(
            select(ClinicPatient).where(
                ClinicPatient.clinic_id == ctx.clinic_id,
                ClinicPatient.patient_id == patient_id,
            )
        ).scalar_one_or_none()
        if link is None:
            raise HTTPException(status_code=404, detail="Patient not found in this clinic.")

        consultation = Consultation(
            clinic_id=ctx.clinic_id,
            patient_id=patient_id,
            primary_doctor_user_id=primary_doctor_user_id or ctx.user_id,
            consultation_status=consultation_status,
            consultation_type=consultation_type,
            started_at=datetime.now(timezone.utc),
            created_by=ctx.user_id,
        )
        session.add(consultation)
        session.flush()
        cls.record_audit_event(session, ctx, "CONSULTATION_CREATED", "consultation", str(consultation.id))
        return consultation

    @classmethod
    def lock_consultation(
        cls,
        session: Session,
        ctx: TenantContext,
        consultation_id: uuid.UUID,
    ) -> Consultation:
        """Acquire a row-level FOR UPDATE lock on the tenant-scoped consultation."""
        return cls._lock_consultation(session, ctx, consultation_id)

    @classmethod
    def record_consent_event(
        cls,
        session: Session,
        ctx: TenantContext,
        *,
        consultation_id: uuid.UUID,
        consent_type: str,
        decision: str,
        consent_version: str = "1.0.0",
        purpose: str = "ambient_clinical_recording",
        capture_method: str = "UI_MODAL",
        evidence_reference: Optional[str] = None,
        recipient_contact_reference: Optional[str] = None,
        ttl_seconds: Optional[int] = None,
        now: Optional[datetime] = None,
    ) -> tuple[ConsentEvent, str]:
        ctx.require_permission(Permission.CONSULTATION_WRITE)
        consultation = cls.get_consultation(session, ctx, consultation_id)
        normalized_type = (consent_type or "").strip().upper()
        if normalized_type not in CONSENT_TYPE_PURPOSES:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported consent type '{consent_type}'.",
            )
        expected_purpose = CONSENT_TYPE_PURPOSES[normalized_type]
        normalized_purpose = (purpose or "").strip()
        if normalized_purpose != expected_purpose:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Consent type '{normalized_type}' requires purpose "
                    f"'{expected_purpose}'."
                ),
            )
        effective_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        effective_ttl = settings.CONSENT_TOKEN_TTL_SECONDS if ttl_seconds is None else int(ttl_seconds)
        if effective_ttl < 60 or effective_ttl > 86400:
            raise HTTPException(
                status_code=400,
                detail="Consent token TTL must be between 60 and 86400 seconds.",
            )

        normalized_recipient = _normalize_optional_contact_reference(recipient_contact_reference)
        if normalized_type == "CAREGIVER_SHARING" and decision == "GRANTED" and not normalized_recipient:
            raise HTTPException(
                status_code=400,
                detail="CAREGIVER_SHARING consent requires recipient_contact_reference.",
            )

        effective_evidence = evidence_reference
        if normalized_recipient is not None:
            effective_evidence = hash_contact_reference(normalized_recipient)

        raw_token = secrets.token_urlsafe(24) if decision == "GRANTED" else ""
        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest() if raw_token else None
        expires_at = (
            effective_now + timedelta(seconds=effective_ttl)
            if decision == "GRANTED"
            else None
        )
        event = ConsentEvent(
            clinic_id=ctx.clinic_id,
            consultation_id=consultation.id,
            patient_id=consultation.patient_id,
            consent_type=normalized_type,
            decision=decision,
            consent_version=consent_version,
            purpose=normalized_purpose,
            captured_at=effective_now,
            captured_by_user_id=ctx.user_id,
            capture_method=capture_method,
            evidence_reference=effective_evidence,
            consent_token_hash=token_hash,
            expires_at=expires_at,
        )
        session.add(event)
        session.flush()
        cls.record_audit_event(
            session,
            ctx,
            "CONSENT_RECORDED",
            "consent_event",
            str(event.id),
            metadata={
                "consent_type": normalized_type,
                "purpose": normalized_purpose,
                "decision": decision,
                "recipient_bound": bool(normalized_recipient),
            },
        )
        return event, raw_token

    @classmethod
    def verify_consent_token(
        cls,
        session: Session,
        ctx: TenantContext,
        consultation_id: uuid.UUID,
        raw_consent_token: Optional[str],
        *,
        consent_type: str,
        purpose: Optional[str] = None,
        patient_id: Optional[uuid.UUID] = None,
        recipient_contact_reference: Optional[str] = None,
        now: Optional[datetime] = None,
    ) -> ConsentEvent:
        ctx.require_permission(Permission.CONSULTATION_READ)
        normalized_type = (consent_type or "").strip().upper()
        expected_purpose = purpose if purpose is not None else CONSENT_TYPE_PURPOSES.get(normalized_type, "")
        if not raw_consent_token or not raw_consent_token.strip():
            raise HTTPException(
                status_code=403,
                detail=f"Active '{normalized_type}' consent token is required.",
            )
        effective_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        latest = session.execute(
            select(ConsentEvent)
            .where(
                ConsentEvent.clinic_id == ctx.clinic_id,
                ConsentEvent.consultation_id == consultation_id,
                ConsentEvent.consent_type == normalized_type,
            )
            .order_by(ConsentEvent.captured_at.desc(), ConsentEvent.id.desc())
            .limit(1)
        ).scalar_one_or_none()
        if latest is None or latest.decision != "GRANTED" or not latest.consent_token_hash:
            raise HTTPException(
                status_code=403,
                detail=f"Active '{normalized_type}' consent is required.",
            )
        if patient_id is not None and latest.patient_id != patient_id:
            raise HTTPException(status_code=403, detail="Consent does not match the specified patient.")
        if expected_purpose and latest.purpose != expected_purpose:
            raise HTTPException(status_code=403, detail="Consent purpose mismatch.")
        if latest.expires_at is None:
            raise HTTPException(status_code=403, detail="Consent grant lacks an expiration timestamp.")
        exp = latest.expires_at if latest.expires_at.tzinfo else latest.expires_at.replace(tzinfo=timezone.utc)
        if exp <= effective_now:
            raise HTTPException(status_code=403, detail=f"'{normalized_type}' consent token has expired.")
        candidate_hash = hashlib.sha256(raw_consent_token.strip().encode("utf-8")).hexdigest()
        if not secrets.compare_digest(latest.consent_token_hash, candidate_hash):
            raise HTTPException(status_code=403, detail="Invalid or mismatched patient consent token.")
        if normalized_type == "CAREGIVER_SHARING":
            normalized_recipient = _normalize_optional_contact_reference(recipient_contact_reference)
            if not normalized_recipient or not latest.evidence_reference:
                raise HTTPException(
                    status_code=403,
                    detail="Caregiver sharing requires explicit recipient-bound consent.",
                )
            expected_ref = hash_contact_reference(normalized_recipient)
            if not secrets.compare_digest(latest.evidence_reference, expected_ref):
                raise HTTPException(
                    status_code=403,
                    detail="Caregiver sharing consent does not authorize the requested recipient.",
                )
        return latest

    @classmethod
    def verify_recording_consent(
        cls,
        session: Session,
        ctx: TenantContext,
        consultation_id: uuid.UUID,
        raw_consent_token: str,
        *,
        patient_id: Optional[uuid.UUID] = None,
        purpose: str = "ambient_clinical_recording",
        now: Optional[datetime] = None,
    ) -> ConsentEvent:
        return cls.verify_consent_token(
            session,
            ctx,
            consultation_id,
            raw_consent_token,
            consent_type="RECORDING",
            purpose=purpose,
            patient_id=patient_id,
            now=now,
        )

    @classmethod
    def create_transcription_job(
        cls,
        session: Session,
        ctx: TenantContext,
        *,
        consultation_id: uuid.UUID,
        provider: str,
        processing_mode: str,
        status: str,
        language_preference: str = "auto",
        duration_seconds: Optional[float] = None,
        provider_job_reference: Optional[str] = None,
    ) -> TranscriptionJob:
        ctx.require_permission(Permission.CONSULTATION_WRITE)
        cls.get_consultation(session, ctx, consultation_id)
        job = TranscriptionJob(
            clinic_id=ctx.clinic_id,
            consultation_id=consultation_id,
            provider=provider,
            provider_job_reference=provider_job_reference,
            processing_mode=processing_mode,
            status=status,
            language_preference=language_preference,
            duration_seconds=duration_seconds,
        )
        session.add(job)
        session.flush()
        return job

    @classmethod
    def update_transcription_job(
        cls,
        session: Session,
        ctx: TenantContext,
        *,
        job_id: uuid.UUID,
        status: str,
        provider: Optional[str] = None,
        provider_job_reference: Optional[str] = None,
        error_code: Optional[str] = None,
        error_message: Optional[str] = None,
        error_metadata: Optional[dict] = None,
    ) -> TranscriptionJob:
        ctx.require_permission(Permission.CONSULTATION_WRITE)
        job = session.execute(
            select(TranscriptionJob).where(
                TranscriptionJob.clinic_id == ctx.clinic_id,
                TranscriptionJob.id == job_id,
            )
        ).scalar_one_or_none()
        if job is None:
            raise HTTPException(status_code=404, detail="Transcription job not found in this clinic.")
        job.status = status
        if provider is not None:
            job.provider = provider
        if provider_job_reference is not None:
            job.provider_job_reference = provider_job_reference
        if status in ("completed", "failed"):
            job.completed_at = datetime.now(timezone.utc)
        job.error_code = error_code
        job.error_message = error_message
        if error_metadata is not None:
            job.error_metadata = error_metadata
        session.flush()
        return job

    @classmethod
    def persist_transcript_segments(
        cls,
        session: Session,
        ctx: TenantContext,
        *,
        consultation_id: uuid.UUID,
        transcription_job_id: uuid.UUID,
        segments: list[dict],
    ) -> list[TranscriptSegment]:
        ctx.require_permission(Permission.CONSULTATION_WRITE)
        cls.get_consultation(session, ctx, consultation_id)
        job = session.execute(
            select(TranscriptionJob).where(
                TranscriptionJob.clinic_id == ctx.clinic_id,
                TranscriptionJob.id == transcription_job_id,
            )
        ).scalar_one_or_none()
        if job is None:
            raise HTTPException(status_code=404, detail="Transcription job not found in this clinic.")
        if job.consultation_id != consultation_id:
            raise HTTPException(
                status_code=400,
                detail="Transcription job does not belong to the specified consultation.",
            )
        existing = session.execute(
            select(TranscriptSegment)
            .where(
                TranscriptSegment.clinic_id == ctx.clinic_id,
                TranscriptSegment.consultation_id == consultation_id,
                TranscriptSegment.transcription_job_id == transcription_job_id,
            )
            .order_by(TranscriptSegment.start_time.asc().nulls_last(), TranscriptSegment.segment_reference.asc())
        ).scalars().all()
        if existing:
            return list(existing)

        other_job_refs = set(
            session.execute(
                select(TranscriptSegment.segment_reference).where(
                    TranscriptSegment.clinic_id == ctx.clinic_id,
                    TranscriptSegment.consultation_id == consultation_id,
                    TranscriptSegment.transcription_job_id != transcription_job_id,
                )
            ).scalars().all()
        )
        job_prefix = str(transcription_job_id)[:8]

        created: list[TranscriptSegment] = []
        for idx, seg in enumerate(segments):
            raw_ref = str(seg.get("segment_id") or f"seg-{idx + 1:03d}")
            seg_ref = f"{job_prefix}:{raw_ref}" if raw_ref in other_job_refs else raw_ref
            row = TranscriptSegment(
                clinic_id=ctx.clinic_id,
                consultation_id=consultation_id,
                transcription_job_id=transcription_job_id,
                segment_reference=seg_ref[:100],
                speaker_id=str(seg.get("speaker_id") or "UNKNOWN"),
                start_time=seg.get("start_time"),
                end_time=seg.get("end_time"),
                transcript_text=str(seg.get("text") or "").strip(),
                language=seg.get("language"),
            )
            session.add(row)
            created.append(row)
        session.flush()
        return created

    @classmethod
    def list_transcript_segments(
        cls,
        session: Session,
        ctx: TenantContext,
        consultation_id: uuid.UUID,
    ) -> list[TranscriptSegment]:
        ctx.require_permission(Permission.CONSULTATION_READ)
        cls.get_consultation(session, ctx, consultation_id)
        latest_completed_job = session.execute(
            select(TranscriptionJob)
            .where(
                TranscriptionJob.clinic_id == ctx.clinic_id,
                TranscriptionJob.consultation_id == consultation_id,
                TranscriptionJob.status == "completed",
            )
            .order_by(TranscriptionJob.completed_at.desc(), TranscriptionJob.submitted_at.desc())
            .limit(1)
        ).scalar_one_or_none()

        stmt = select(TranscriptSegment).where(
            TranscriptSegment.clinic_id == ctx.clinic_id,
            TranscriptSegment.consultation_id == consultation_id,
        )
        if latest_completed_job is not None:
            stmt = stmt.where(TranscriptSegment.transcription_job_id == latest_completed_job.id)
        stmt = stmt.order_by(TranscriptSegment.start_time.asc().nulls_last(), TranscriptSegment.segment_reference.asc())
        return list(session.execute(stmt).scalars().all())

    @classmethod
    def list_active_speaker_mappings(
        cls,
        session: Session,
        ctx: TenantContext,
        consultation_id: uuid.UUID,
    ) -> list[SpeakerMapping]:
        ctx.require_permission(Permission.CONSULTATION_READ)
        cls.get_consultation(session, ctx, consultation_id)
        return list(
            session.execute(
                select(SpeakerMapping)
                .where(
                    SpeakerMapping.clinic_id == ctx.clinic_id,
                    SpeakerMapping.consultation_id == consultation_id,
                    SpeakerMapping.invalidated_at.is_(None),
                )
                .order_by(SpeakerMapping.speaker_id.asc())
            ).scalars().all()
        )

    @classmethod
    def invalidate_active_approvals(
        cls,
        session: Session,
        ctx: TenantContext,
        consultation_id: uuid.UUID,
        reason: str,
    ) -> int:
        now = datetime.now(timezone.utc)
        active = session.execute(
            select(ClinicalApproval).where(
                ClinicalApproval.clinic_id == ctx.clinic_id,
                ClinicalApproval.consultation_id == consultation_id,
                ClinicalApproval.approval_status == "APPROVED",
            )
        ).scalars().all()
        for row in active:
            row.approval_status = "INVALIDATED"
            row.invalidated_at = now
            row.invalidation_reason = reason
        session.flush()
        return len(active)

    @classmethod
    def save_speaker_mappings(
        cls,
        session: Session,
        ctx: TenantContext,
        *,
        consultation_id: uuid.UUID,
        mappings: list[dict],
        segment_overrides: Optional[list[dict]] = None,
    ) -> list[SpeakerMapping]:
        ctx.require_permission(Permission.CONSULTATION_WRITE)
        if not mappings:
            raise HTTPException(
                status_code=400,
                detail="At least one speaker mapping entry is required.",
            )
        cls._lock_consultation(session, ctx, consultation_id)
        now = datetime.now(timezone.utc)

        prior = session.execute(
            select(SpeakerMapping).where(
                SpeakerMapping.clinic_id == ctx.clinic_id,
                SpeakerMapping.consultation_id == consultation_id,
                SpeakerMapping.invalidated_at.is_(None),
            )
        ).scalars().all()
        max_all_versions = session.execute(
            select(func.max(SpeakerMapping.mapping_version)).where(
                SpeakerMapping.clinic_id == ctx.clinic_id,
                SpeakerMapping.consultation_id == consultation_id,
            )
        ).scalar_one_or_none()
        next_version = (max_all_versions or 0) + 1
        for m in prior:
            m.invalidated_at = now

        saved: list[SpeakerMapping] = []
        overrides_list = list(segment_overrides or [])
        for entry in mappings:
            row = SpeakerMapping(
                clinic_id=ctx.clinic_id,
                consultation_id=consultation_id,
                speaker_id=str(entry["speaker_id"]).strip(),
                assigned_role=str(entry.get("assigned_role") or "UNKNOWN").strip(),
                confirmed_by_user_id=ctx.user_id,
                mapping_version=next_version,
                confirmed_at=now,
                segment_overrides_json=overrides_list,
            )
            session.add(row)
            saved.append(row)

        cls.invalidate_active_approvals(
            session, ctx, consultation_id, "Speaker-role mapping modified."
        )
        session.flush()
        cls.record_audit_event(
            session,
            ctx,
            "SPEAKER_MAPPING_CONFIRMED",
            "consultation",
            str(consultation_id),
            metadata={"mapping_version": next_version, "speaker_count": len(saved)},
        )
        return saved

    @classmethod
    def create_clinical_record_version(
        cls,
        session: Session,
        ctx: TenantContext,
        *,
        consultation_id: uuid.UUID,
        parent_version_id: Optional[uuid.UUID] = None,
        record_status: str = "DRAFT",
        chief_complaint: Optional[str] = None,
        symptom_duration: Optional[str] = None,
        clinical_assessment: Optional[str] = None,
        vitals_json: Optional[dict] = None,
        patient_reported_vitals_json: Optional[dict] = None,
        lifestyle_advice: Optional[str] = None,
        precautions: Optional[str] = None,
        follow_up: Optional[str] = None,
        patient_summary_json: Optional[dict] = None,
        historical_medications: Optional[list] = None,
        allergies: Optional[list] = None,
        medical_history: Optional[list] = None,
        caregiver_context: Optional[list] = None,
        unassigned_clinical_flags: Optional[list] = None,
        no_medication_decision_evidence: Optional[str] = None,
        no_medication_decision_provenance: Optional[dict] = None,
        prescription_intent: str = "NOT_YET_DOCUMENTED",
        detected_language: Optional[str] = None,
        language_preference: Optional[str] = None,
        speaker_mapping_confirmed: bool = False,
        auto_chain_parent: bool = False,
    ) -> ClinicalRecordVersion:
        ctx.require_permission(Permission.CLINICAL_NOTE_WRITE)
        cls._lock_consultation(session, ctx, consultation_id)
        latest_row = session.execute(
            select(ClinicalRecordVersion.id, ClinicalRecordVersion.version_number)
            .where(
                ClinicalRecordVersion.clinic_id == ctx.clinic_id,
                ClinicalRecordVersion.consultation_id == consultation_id,
            )
            .order_by(ClinicalRecordVersion.version_number.desc())
            .limit(1)
        ).first()
        next_ver = (latest_row[1] if latest_row else 0) + 1
        effective_parent_id = (
            (latest_row[0] if latest_row else None)
            if auto_chain_parent
            else parent_version_id
        )

        version = ClinicalRecordVersion(
            clinic_id=ctx.clinic_id,
            consultation_id=consultation_id,
            version_number=next_ver,
            parent_version_id=effective_parent_id,
            record_status=record_status,
            chief_complaint=chief_complaint,
            symptom_duration=symptom_duration,
            clinical_assessment=clinical_assessment,
            vitals_json=dict(vitals_json or {}),
            patient_reported_vitals_json=dict(patient_reported_vitals_json or {}),
            lifestyle_advice=lifestyle_advice,
            precautions=precautions,
            follow_up=follow_up,
            patient_summary_json=dict(patient_summary_json or {}),
            historical_medications=list(historical_medications or []),
            allergies=list(allergies or []),
            medical_history=list(medical_history or []),
            caregiver_context=list(caregiver_context or []),
            unassigned_clinical_flags=list(unassigned_clinical_flags or []),
            no_medication_decision_evidence=no_medication_decision_evidence,
            no_medication_decision_provenance=dict(no_medication_decision_provenance or {}),
            prescription_intent=prescription_intent,
            detected_language=detected_language,
            language_preference=language_preference,
            speaker_mapping_confirmed=speaker_mapping_confirmed,
            created_by=ctx.user_id,
        )
        session.add(version)
        session.flush()
        cls.record_audit_event(
            session,
            ctx,
            "CLINICAL_RECORD_VERSION_CREATED",
            "clinical_record_version",
            str(version.id),
            metadata={"consultation_id": str(consultation_id), "version_number": next_ver},
        )
        return version

    @classmethod
    def persist_prescription_and_provenance(
        cls,
        session: Session,
        ctx: TenantContext,
        *,
        consultation_id: uuid.UUID,
        version_id: uuid.UUID,
        prescription_items: list[dict],
        provenance_entries: Optional[list[dict]] = None,
    ) -> tuple[list[PrescriptionItem], list[ClinicalProvenance]]:
        ctx.require_permission(Permission.CLINICAL_NOTE_WRITE)
        version = cls.get_clinical_record_version(session, ctx, version_id)
        if version.consultation_id != consultation_id:
            raise HTTPException(status_code=400, detail="Version does not belong to consultation.")

        rx_rows: list[PrescriptionItem] = []
        for item in prescription_items:
            row = PrescriptionItem(
                clinic_id=ctx.clinic_id,
                clinical_record_version_id=version_id,
                medicine_name=str(item["medicine_name"]).strip(),
                dosage=item.get("dosage"),
                frequency=item.get("frequency"),
                duration=item.get("duration"),
                instructions=item.get("instructions"),
                validation_status=str(item.get("validation_status") or "NEEDS_REVIEW"),
                provenance_reference=item.get("provenance_reference"),
                uncertain=bool(item.get("uncertain", True)),
                source_type=str(item.get("source_type") or "AI_EXTRACTED"),
            )
            session.add(row)
            rx_rows.append(row)

        prov_rows: list[ClinicalProvenance] = []
        for prov in provenance_entries or []:
            row = ClinicalProvenance(
                clinic_id=ctx.clinic_id,
                consultation_id=consultation_id,
                clinical_record_version_id=version_id,
                clinical_field=str(prov["clinical_field"]),
                source_segment_id=prov.get("source_segment_id"),
                source_speaker_id=prov.get("source_speaker_id"),
                source_role=str(prov.get("source_role") or "UNKNOWN"),
                extraction_confidence_category=prov.get("extraction_confidence_category"),
                attribution_status=str(prov.get("attribution_status") or "UNVERIFIED"),
            )
            session.add(row)
            prov_rows.append(row)

        session.flush()
        return rx_rows, prov_rows

    @staticmethod
    def _normalize_canonical_value(value: Any) -> Any:
        if isinstance(value, Enum):
            return value.value
        if isinstance(value, uuid.UUID):
            return str(value)
        if isinstance(value, datetime):
            dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).isoformat()
        if isinstance(value, date):
            return value.isoformat()
        if isinstance(value, Decimal):
            return format(value.normalize(), "f")
        if isinstance(value, dict):
            return {
                str(k): TenantScopedRepository._normalize_canonical_value(v)
                for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))
            }
        if isinstance(value, (list, tuple)):
            return [TenantScopedRepository._normalize_canonical_value(v) for v in value]
        if isinstance(value, str):
            return value.strip()
        return value

    @classmethod
    def compute_canonical_content_hash(
        cls,
        session: Session,
        ctx: TenantContext,
        consultation_id: uuid.UUID,
        version_id: uuid.UUID,
    ) -> str:
        """Deterministically hash all clinically relevant persisted content for an approved record."""
        version = cls.get_clinical_record_version(session, ctx, version_id)
        if version.consultation_id != consultation_id:
            raise HTTPException(status_code=400, detail="Version does not belong to consultation.")

        rx_rows = session.execute(
            select(PrescriptionItem).where(
                PrescriptionItem.clinic_id == ctx.clinic_id,
                PrescriptionItem.clinical_record_version_id == version_id,
            )
        ).scalars().all()
        spk_rows = session.execute(
            select(SpeakerMapping).where(
                SpeakerMapping.clinic_id == ctx.clinic_id,
                SpeakerMapping.consultation_id == consultation_id,
                SpeakerMapping.invalidated_at.is_(None),
            )
        ).scalars().all()
        prov_rows = session.execute(
            select(ClinicalProvenance).where(
                ClinicalProvenance.clinic_id == ctx.clinic_id,
                ClinicalProvenance.consultation_id == consultation_id,
                ClinicalProvenance.clinical_record_version_id == version_id,
            )
        ).scalars().all()

        summary = version.patient_summary_json or {}
        norm = cls._normalize_canonical_value
        canonical_payload = {
            "clinical_record_version_id": str(version.id),
            "version_number": version.version_number,
            "chief_complaint": (version.chief_complaint or "").strip(),
            "symptom_duration": (version.symptom_duration or "").strip(),
            "clinical_assessment": (version.clinical_assessment or "").strip(),
            "vitals": norm(version.vitals_json or {}),
            "patient_reported_vitals": norm(version.patient_reported_vitals_json or {}),
            "lifestyle_advice": (version.lifestyle_advice or "").strip(),
            "precautions": (version.precautions or "").strip(),
            "follow_up": (version.follow_up or "").strip(),
            "allergies": norm(version.allergies or []),
            "historical_medications": norm(version.historical_medications or []),
            "medical_history": norm(version.medical_history or []),
            "caregiver_context": norm(version.caregiver_context or []),
            "unassigned_clinical_flags": norm(version.unassigned_clinical_flags or []),
            "prescription_intent": version.prescription_intent,
            "no_medication_decision_evidence": (version.no_medication_decision_evidence or "").strip(),
            "no_medication_decision_provenance": norm(version.no_medication_decision_provenance or {}),
            "detected_language": (version.detected_language or "").strip(),
            "language_preference": (version.language_preference or "").strip(),
            "speaker_mapping_confirmed": bool(version.speaker_mapping_confirmed),
            "patient_summary": {
                "language": (summary.get("language") or "").strip(),
                "localized_text": (summary.get("localized_text") or "").strip(),
                "english_text": (summary.get("english_text") or "").strip(),
            },
            "prescription": sorted(
                [
                    {
                        "medicine_name": (r.medicine_name or "").strip(),
                        "dosage": (r.dosage or "").strip(),
                        "frequency": (r.frequency or "").strip(),
                        "duration": (r.duration or "").strip(),
                        "instructions": (r.instructions or "").strip(),
                        "uncertain": bool(r.uncertain),
                        "source_type": (r.source_type or "AI_EXTRACTED").strip(),
                        "validation_status": (r.validation_status or "").strip(),
                        "provenance_reference": (r.provenance_reference or "").strip(),
                    }
                    for r in rx_rows
                ],
                key=lambda x: (
                    x["medicine_name"],
                    x["dosage"],
                    x["frequency"],
                    x["duration"],
                    x["instructions"],
                    x["source_type"],
                    str(x["uncertain"]),
                ),
            ),
            "speaker_mappings": sorted(
                [
                    {
                        "speaker_id": (m.speaker_id or "").strip(),
                        "assigned_role": (m.assigned_role or "UNKNOWN").strip(),
                        "confirmed": m.confirmed_at is not None,
                        "segment_overrides": sorted(
                            [
                                {
                                    "segment_id": str(ov.get("segment_id") or "").strip(),
                                    "assigned_role": str(ov.get("assigned_role") or "UNKNOWN").strip(),
                                }
                                for ov in (m.segment_overrides_json or [])
                            ],
                            key=lambda o: (o["segment_id"], o["assigned_role"]),
                        ),
                    }
                    for m in spk_rows
                ],
                key=lambda x: x["speaker_id"],
            ),
            "clinical_provenance": sorted(
                [
                    {
                        "clinical_field": (p.clinical_field or "").strip(),
                        "source_segment_id": str(p.source_segment_id) if p.source_segment_id else "",
                        "source_speaker_id": (p.source_speaker_id or "").strip(),
                        "source_role": (p.source_role or "UNKNOWN").strip(),
                        "extraction_confidence_category": (p.extraction_confidence_category or "").strip(),
                        "attribution_status": (p.attribution_status or "").strip(),
                    }
                    for p in prov_rows
                ],
                key=lambda x: (
                    x["clinical_field"],
                    x["source_role"],
                    x["source_speaker_id"],
                    x["source_segment_id"],
                    x["attribution_status"],
                ),
            ),
        }
        encoded = json.dumps(canonical_payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    @classmethod
    def record_correction_event(
        cls,
        session: Session,
        ctx: TenantContext,
        *,
        consultation_id: uuid.UUID,
        correction_type: str,
        status: str,
        affected_field: Optional[str] = None,
        original_record_version_id: Optional[uuid.UUID] = None,
        command_reference: Optional[str] = None,
        previous_value_reference: Optional[str] = None,
        proposed_value_reference: Optional[str] = None,
        resolution_reason: Optional[str] = None,
    ) -> ClinicalCorrectionEvent:
        ctx.require_permission(Permission.CLINICAL_NOTE_WRITE)
        cls.get_consultation(session, ctx, consultation_id)
        event = ClinicalCorrectionEvent(
            clinic_id=ctx.clinic_id,
            consultation_id=consultation_id,
            original_record_version_id=original_record_version_id,
            command_reference=command_reference,
            correction_type=correction_type,
            affected_field=affected_field,
            previous_value_reference=previous_value_reference,
            proposed_value_reference=proposed_value_reference,
            status=status,
            initiating_user_id=ctx.user_id,
            resolution_reason=resolution_reason,
        )
        session.add(event)
        session.flush()
        return event

    @classmethod
    def apply_correction_create_version(
        cls,
        session: Session,
        ctx: TenantContext,
        *,
        consultation_id: uuid.UUID,
        original_version_id: uuid.UUID,
        correction_type: str,
        affected_field: str,
        updated_fields: Optional[dict] = None,
        updated_prescriptions: Optional[list[dict]] = None,
        command_reference: Optional[str] = None,
        previous_value_reference: Optional[str] = None,
        proposed_value_reference: Optional[str] = None,
    ) -> tuple[ClinicalRecordVersion, ClinicalCorrectionEvent]:
        ctx.require_permission(Permission.CLINICAL_CORRECTION_CONFIRM)
        require_doctor_approver(ctx)
        cls._lock_consultation(session, ctx, consultation_id)
        orig = cls.get_clinical_record_version(session, ctx, original_version_id)
        if orig.consultation_id != consultation_id:
            raise HTTPException(status_code=400, detail="Original version does not belong to consultation.")

        latest_version_id = session.execute(
            select(ClinicalRecordVersion.id)
            .where(
                ClinicalRecordVersion.clinic_id == ctx.clinic_id,
                ClinicalRecordVersion.consultation_id == consultation_id,
            )
            .order_by(ClinicalRecordVersion.version_number.desc())
            .limit(1)
        ).scalar_one_or_none()
        if latest_version_id is not None and latest_version_id != orig.id:
            raise HTTPException(
                status_code=409,
                detail="Target clinical record version is stale; reload the latest version before applying corrections.",
            )

        fields = dict(updated_fields or {})
        new_version = cls.create_clinical_record_version(
            session,
            ctx,
            consultation_id=consultation_id,
            parent_version_id=orig.id,
            record_status="DRAFT",
            chief_complaint=fields.get("chief_complaint", orig.chief_complaint),
            symptom_duration=fields.get("symptom_duration", orig.symptom_duration),
            clinical_assessment=fields.get("clinical_assessment", orig.clinical_assessment),
            vitals_json=fields.get("vitals_json", orig.vitals_json),
            patient_reported_vitals_json=fields.get(
                "patient_reported_vitals_json", orig.patient_reported_vitals_json
            ),
            lifestyle_advice=fields.get("lifestyle_advice", orig.lifestyle_advice),
            precautions=fields.get("precautions", orig.precautions),
            follow_up=fields.get("follow_up", orig.follow_up),
            patient_summary_json=fields.get("patient_summary_json", orig.patient_summary_json),
            historical_medications=orig.historical_medications,
            allergies=orig.allergies,
            medical_history=orig.medical_history,
            caregiver_context=orig.caregiver_context,
            unassigned_clinical_flags=orig.unassigned_clinical_flags,
            no_medication_decision_evidence=orig.no_medication_decision_evidence,
            no_medication_decision_provenance=orig.no_medication_decision_provenance,
            prescription_intent=fields.get("prescription_intent", orig.prescription_intent),
            detected_language=orig.detected_language,
            language_preference=orig.language_preference,
            speaker_mapping_confirmed=orig.speaker_mapping_confirmed,
        )

        prior_prov = session.execute(
            select(ClinicalProvenance).where(
                ClinicalProvenance.clinic_id == ctx.clinic_id,
                ClinicalProvenance.consultation_id == consultation_id,
                ClinicalProvenance.clinical_record_version_id == orig.id,
            )
        ).scalars().all()
        prov_payload = [
            {
                "clinical_field": p.clinical_field,
                "source_segment_id": p.source_segment_id,
                "source_speaker_id": p.source_speaker_id,
                "source_role": p.source_role,
                "extraction_confidence_category": p.extraction_confidence_category,
                "attribution_status": p.attribution_status,
            }
            for p in prior_prov
        ]

        if updated_prescriptions is not None:
            cls.persist_prescription_and_provenance(
                session,
                ctx,
                consultation_id=consultation_id,
                version_id=new_version.id,
                prescription_items=updated_prescriptions,
                provenance_entries=prov_payload,
            )
        else:
            prior_rx = session.execute(
                select(PrescriptionItem).where(
                    PrescriptionItem.clinic_id == ctx.clinic_id,
                    PrescriptionItem.clinical_record_version_id == orig.id,
                )
            ).scalars().all()
            cls.persist_prescription_and_provenance(
                session,
                ctx,
                consultation_id=consultation_id,
                version_id=new_version.id,
                prescription_items=[
                    {
                        "medicine_name": r.medicine_name,
                        "dosage": r.dosage,
                        "frequency": r.frequency,
                        "duration": r.duration,
                        "instructions": r.instructions,
                        "validation_status": r.validation_status,
                        "provenance_reference": r.provenance_reference,
                        "uncertain": r.uncertain,
                        "source_type": r.source_type,
                    }
                    for r in prior_rx
                ],
                provenance_entries=prov_payload,
            )

        cls.invalidate_active_approvals(
            session, ctx, consultation_id, f"Clinical correction applied ({affected_field})."
        )
        now = datetime.now(timezone.utc)
        corr = ClinicalCorrectionEvent(
            clinic_id=ctx.clinic_id,
            consultation_id=consultation_id,
            original_record_version_id=orig.id,
            updated_record_version_id=new_version.id,
            command_reference=command_reference,
            correction_type=correction_type,
            affected_field=affected_field,
            previous_value_reference=previous_value_reference,
            proposed_value_reference=proposed_value_reference,
            status="APPLIED",
            initiating_user_id=ctx.user_id,
            confirmed_by_user_id=ctx.user_id,
            confirmed_at=now,
        )
        session.add(corr)
        session.flush()
        cls.record_audit_event(
            session,
            ctx,
            "CLINICAL_CORRECTION_APPLIED",
            "clinical_correction_event",
            str(corr.id),
            metadata={
                "original_version_id": str(orig.id),
                "updated_version_id": str(new_version.id),
                "affected_field": affected_field,
            },
        )
        return new_version, corr

    @classmethod
    def record_consultation_artifact(
        cls,
        session: Session,
        ctx: TenantContext,
        *,
        consultation_id: uuid.UUID,
        artifact_type: str,
        storage_object_key: str,
        content_type: Optional[str] = None,
        file_size_bytes: Optional[int] = None,
        duration_seconds: Optional[int] = None,
        checksum: Optional[str] = None,
        clinical_record_version_id: Optional[uuid.UUID] = None,
        language_code: Optional[str] = None,
    ) -> ConsultationArtifact:
        ctx.require_permission(Permission.CONSULTATION_WRITE)
        cls.get_consultation(session, ctx, consultation_id)
        artifact = ConsultationArtifact(
            clinic_id=ctx.clinic_id,
            consultation_id=consultation_id,
            artifact_type=artifact_type,
            storage_object_key=storage_object_key,
            content_type=content_type,
            file_size_bytes=file_size_bytes,
            duration_seconds=duration_seconds,
            checksum=checksum,
            processing_status="STORED",
            clinical_record_version_id=clinical_record_version_id,
            language_code=language_code,
        )
        session.add(artifact)
        session.flush()
        return artifact

    @classmethod
    def record_communication_handoff(
        cls,
        session: Session,
        ctx: TenantContext,
        *,
        consultation_id: uuid.UUID,
        clinical_record_version_id: uuid.UUID,
        communication_channel: str,
        language_code: Optional[str] = None,
        consent_event_id: Optional[uuid.UUID] = None,
        status: str = "HANDOFF_INITIATED",
        provider_reference: Optional[str] = None,
    ) -> CommunicationRecord:
        ctx.require_permission(Permission.CLINICAL_NOTE_READ)
        consultation = cls.get_consultation(session, ctx, consultation_id)
        version = cls.get_clinical_record_version(session, ctx, clinical_record_version_id)
        if version.consultation_id != consultation_id:
            raise HTTPException(status_code=400, detail="Version does not belong to consultation.")
        # Never fabricate delivery confirmation on handoff initiation
        effective_status = "HANDOFF_INITIATED" if status == "DELIVERED" and not provider_reference else status
        rec = CommunicationRecord(
            clinic_id=ctx.clinic_id,
            consultation_id=consultation.id,
            clinical_record_version_id=version.id,
            recipient_patient_id=consultation.patient_id,
            recipient_type="PATIENT",
            communication_channel=communication_channel,
            consent_event_id=consent_event_id,
            status=effective_status,
            provider_reference=provider_reference,
            language_code=language_code,
        )
        session.add(rec)
        session.flush()
        cls.record_audit_event(
            session,
            ctx,
            "COMMUNICATION_HANDOFF_RECORDED",
            "communication_record",
            str(rec.id),
            metadata={"channel": communication_channel, "status": effective_status},
        )
        return rec

    @classmethod
    def record_communication_handoff_idempotent(
        cls,
        session: Session,
        ctx: TenantContext,
        *,
        consultation_id: uuid.UUID,
        clinical_record_version_id: uuid.UUID,
        communication_channel: str,
        language_code: Optional[str] = None,
        recipient_type: str = "PATIENT",
        recipient_contact_reference: Optional[str] = None,
        consent_event_id: Optional[uuid.UUID] = None,
        status: str = "HANDOFF_INITIATED",
        provider_reference: Optional[str] = None,
    ) -> tuple[CommunicationRecord, bool]:
        """Idempotently record an approval-gated patient communication handoff.

        Returns `(record, duplicate_reused)`. Never fabricates DELIVERED/SENT status
        without an external provider reference.
        """
        ctx.require_permission(Permission.CONSULTATION_WRITE)
        consultation = cls._lock_consultation(session, ctx, consultation_id)
        # Enforce active approval on the exact clinical version before communication
        cls.verify_active_approval_for_synthesis(
            session, ctx, consultation_id, clinical_record_version_id
        )

        normalized_contact = _normalize_optional_contact_reference(recipient_contact_reference)
        normalized_language = (
            language_code.strip() if language_code is not None and language_code.strip() else None
        )
        existing = session.execute(
            select(CommunicationRecord)
            .where(
                CommunicationRecord.clinic_id == ctx.clinic_id,
                CommunicationRecord.consultation_id == consultation_id,
                CommunicationRecord.clinical_record_version_id == clinical_record_version_id,
                CommunicationRecord.communication_channel == communication_channel,
                CommunicationRecord.recipient_type == recipient_type,
                (
                    CommunicationRecord.language_code.is_(None)
                    if normalized_language is None
                    else CommunicationRecord.language_code == normalized_language
                ),
                (
                    CommunicationRecord.recipient_contact_reference.is_(None)
                    if normalized_contact is None
                    else CommunicationRecord.recipient_contact_reference == normalized_contact
                ),
            )
            .order_by(CommunicationRecord.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if existing is not None:
            return existing, True

        effective_status = (
            "HANDOFF_INITIATED"
            if status in ("DELIVERED", "SENT") and not provider_reference
            else status
        )
        rec = CommunicationRecord(
            clinic_id=ctx.clinic_id,
            consultation_id=consultation.id,
            clinical_record_version_id=clinical_record_version_id,
            recipient_patient_id=consultation.patient_id,
            recipient_type=recipient_type,
            recipient_contact_reference=normalized_contact,
            communication_channel=communication_channel,
            consent_event_id=consent_event_id,
            status=effective_status,
            provider_reference=provider_reference,
            language_code=normalized_language,
        )
        session.add(rec)
        session.flush()
        cls.record_audit_event(
            session,
            ctx,
            "COMMUNICATION_HANDOFF_RECORDED",
            "communication_record",
            str(rec.id),
            metadata={
                "consultation_id": str(consultation_id),
                "clinical_record_version_id": str(clinical_record_version_id),
                "channel": communication_channel,
                "status": effective_status,
            },
        )
        return rec, False

    @classmethod
    def list_consultation_communications(
        cls,
        session: Session,
        ctx: TenantContext,
        consultation_id: uuid.UUID,
    ) -> list[CommunicationRecord]:
        ctx.require_permission(Permission.CONSULTATION_READ)
        cls.get_consultation(session, ctx, consultation_id)
        return list(
            session.execute(
                select(CommunicationRecord)
                .where(
                    CommunicationRecord.clinic_id == ctx.clinic_id,
                    CommunicationRecord.consultation_id == consultation_id,
                )
                .order_by(CommunicationRecord.created_at.desc(), CommunicationRecord.id.desc())
            ).scalars().all()
        )

    @classmethod
    def list_clinic_consultations(
        cls,
        session: Session,
        ctx: TenantContext,
        *,
        status: Optional[str] = None,
        patient_id: Optional[uuid.UUID] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        """List clinic-scoped consultations with patient-safe summary fields only."""
        ctx.require_permission(Permission.CONSULTATION_READ)
        effective_limit = max(1, min(int(limit), 100))
        effective_offset = max(0, int(offset))

        base_stmt = select(Consultation).where(Consultation.clinic_id == ctx.clinic_id)
        if status and status.strip():
            base_stmt = base_stmt.where(Consultation.consultation_status == status.strip())
        if patient_id is not None:
            base_stmt = base_stmt.where(Consultation.patient_id == patient_id)

        total = session.execute(
            select(func.count()).select_from(base_stmt.subquery())
        ).scalar_one()
        consultations = list(
            session.execute(
                base_stmt.order_by(
                    Consultation.started_at.desc().nulls_last(),
                    Consultation.id.desc(),
                )
                .limit(effective_limit)
                .offset(effective_offset)
            ).scalars().all()
        )

        items: list[dict[str, Any]] = []
        for cons in consultations:
            pat_row = session.execute(
                select(Patient)
                .join(ClinicPatient, ClinicPatient.patient_id == Patient.id)
                .where(
                    ClinicPatient.clinic_id == ctx.clinic_id,
                    Patient.id == cons.patient_id,
                )
                .limit(1)
            ).scalar_one_or_none()
            latest_ver_num = session.execute(
                select(func.max(ClinicalRecordVersion.version_number)).where(
                    ClinicalRecordVersion.clinic_id == ctx.clinic_id,
                    ClinicalRecordVersion.consultation_id == cons.id,
                )
            ).scalar_one_or_none()
            active_app = session.execute(
                select(ClinicalApproval.id)
                .where(
                    ClinicalApproval.clinic_id == ctx.clinic_id,
                    ClinicalApproval.consultation_id == cons.id,
                    ClinicalApproval.approval_status == "APPROVED",
                )
                .limit(1)
            ).scalar_one_or_none()
            items.append(
                {
                    "consultation": cons,
                    "patient": pat_row,
                    "latest_version_number": latest_ver_num,
                    "has_active_approval": active_app is not None,
                }
            )
        return items, int(total)

    @classmethod
    def search_clinic_patients(
        cls,
        session: Session,
        ctx: TenantContext,
        *,
        query: str = "",
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[tuple[ClinicPatient, Patient]], int]:
        """Search clinic-linked patients within `ctx.clinic_id` without creating records."""
        ctx.require_permission(Permission.PATIENT_READ)
        effective_limit = max(1, min(int(limit), 100))
        effective_offset = max(0, int(offset))

        base_stmt = (
            select(ClinicPatient, Patient)
            .join(Patient, Patient.id == ClinicPatient.patient_id)
            .where(ClinicPatient.clinic_id == ctx.clinic_id)
        )
        cleaned = (query or "").strip()
        if cleaned:
            escaped = cleaned.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            pattern = f"%{escaped}%"
            base_stmt = base_stmt.where(
                or_(
                    Patient.full_name.ilike(pattern, escape="\\"),
                    Patient.patient_reference.ilike(pattern, escape="\\"),
                    ClinicPatient.clinic_patient_number.ilike(pattern, escape="\\"),
                    Patient.primary_phone.ilike(pattern, escape="\\"),
                )
            )

        total = session.execute(
            select(func.count()).select_from(base_stmt.subquery())
        ).scalar_one()
        rows = session.execute(
            base_stmt.order_by(
                Patient.full_name.asc(),
                ClinicPatient.clinic_patient_number.asc(),
                Patient.id.asc(),
            )
            .limit(effective_limit)
            .offset(effective_offset)
        ).all()
        return [(r[0], r[1]) for r in rows], int(total)

    @classmethod
    def get_transcription_job(
        cls,
        session: Session,
        ctx: TenantContext,
        consultation_id: uuid.UUID,
        job_id: uuid.UUID,
    ) -> TranscriptionJob:
        """Retrieve a transcription job strictly scoped to clinic and consultation."""
        ctx.require_permission(Permission.CONSULTATION_READ)
        job = session.execute(
            select(TranscriptionJob).where(
                TranscriptionJob.clinic_id == ctx.clinic_id,
                TranscriptionJob.consultation_id == consultation_id,
                TranscriptionJob.id == job_id,
            )
        ).scalar_one_or_none()
        if job is None:
            raise HTTPException(
                status_code=404,
                detail="Transcription job not found for this consultation in this clinic.",
            )
        return job

    @classmethod
    def get_transcription_job_for_update(
        cls,
        session: Session,
        ctx: TenantContext,
        consultation_id: uuid.UUID,
        job_id: uuid.UUID,
    ) -> TranscriptionJob:
        """Retrieve and row-lock a transcription job strictly scoped to clinic and consultation."""
        ctx.require_permission(Permission.CONSULTATION_WRITE)
        job = session.execute(
            select(TranscriptionJob)
            .where(
                TranscriptionJob.clinic_id == ctx.clinic_id,
                TranscriptionJob.consultation_id == consultation_id,
                TranscriptionJob.id == job_id,
            )
            .with_for_update()
        ).scalar_one_or_none()
        if job is None:
            raise HTTPException(
                status_code=404,
                detail="Transcription job not found for this consultation in this clinic.",
            )
        return job

    @classmethod
    def get_consultation_bundle(
        cls,
        session: Session,
        ctx: TenantContext,
        consultation_id: uuid.UUID,
    ) -> dict[str, Any]:
        """Load the full clinic-scoped consultation state for recovery without leaking secrets."""
        consultation = cls.get_consultation(session, ctx, consultation_id)

        patient_row = session.execute(
            select(ClinicPatient, Patient)
            .join(Patient, Patient.id == ClinicPatient.patient_id)
            .where(
                ClinicPatient.clinic_id == ctx.clinic_id,
                ClinicPatient.patient_id == consultation.patient_id,
            )
        ).first()

        latest_consent = session.execute(
            select(ConsentEvent)
            .where(
                ConsentEvent.clinic_id == ctx.clinic_id,
                ConsentEvent.consultation_id == consultation.id,
                ConsentEvent.consent_type == "RECORDING",
            )
            .order_by(ConsentEvent.captured_at.desc(), ConsentEvent.id.desc())
            .limit(1)
        ).scalar_one_or_none()

        latest_job = session.execute(
            select(TranscriptionJob)
            .where(
                TranscriptionJob.clinic_id == ctx.clinic_id,
                TranscriptionJob.consultation_id == consultation.id,
            )
            .order_by(TranscriptionJob.submitted_at.desc(), TranscriptionJob.id.desc())
            .limit(1)
        ).scalar_one_or_none()

        segments = session.execute(
            select(TranscriptSegment)
            .where(
                TranscriptSegment.clinic_id == ctx.clinic_id,
                TranscriptSegment.consultation_id == consultation.id,
            )
            .order_by(
                TranscriptSegment.start_time.asc().nulls_last(),
                TranscriptSegment.segment_reference.asc(),
                TranscriptSegment.id.asc(),
            )
        ).scalars().all()

        active_mappings = session.execute(
            select(SpeakerMapping)
            .where(
                SpeakerMapping.clinic_id == ctx.clinic_id,
                SpeakerMapping.consultation_id == consultation.id,
                SpeakerMapping.invalidated_at.is_(None),
            )
            .order_by(SpeakerMapping.speaker_id.asc(), SpeakerMapping.id.asc())
        ).scalars().all()

        latest_version = session.execute(
            select(ClinicalRecordVersion)
            .where(
                ClinicalRecordVersion.clinic_id == ctx.clinic_id,
                ClinicalRecordVersion.consultation_id == consultation.id,
            )
            .order_by(ClinicalRecordVersion.version_number.desc())
            .limit(1)
        ).scalar_one_or_none()

        rx_items: list[PrescriptionItem] = []
        provenance_rows: list[ClinicalProvenance] = []
        if latest_version is not None:
            rx_items = session.execute(
                select(PrescriptionItem)
                .where(
                    PrescriptionItem.clinic_id == ctx.clinic_id,
                    PrescriptionItem.clinical_record_version_id == latest_version.id,
                )
                .order_by(PrescriptionItem.medicine_name.asc(), PrescriptionItem.id.asc())
            ).scalars().all()
            provenance_rows = session.execute(
                select(ClinicalProvenance)
                .where(
                    ClinicalProvenance.clinic_id == ctx.clinic_id,
                    ClinicalProvenance.consultation_id == consultation.id,
                    ClinicalProvenance.clinical_record_version_id == latest_version.id,
                )
                .order_by(ClinicalProvenance.clinical_field.asc(), ClinicalProvenance.id.asc())
            ).scalars().all()

        active_approval = session.execute(
            select(ClinicalApproval)
            .where(
                ClinicalApproval.clinic_id == ctx.clinic_id,
                ClinicalApproval.consultation_id == consultation.id,
                ClinicalApproval.approval_status == "APPROVED",
            )
            .order_by(ClinicalApproval.approved_at.desc())
            .limit(1)
        ).scalar_one_or_none()

        return {
            "consultation": consultation,
            "clinic_patient": patient_row[0] if patient_row else None,
            "patient": patient_row[1] if patient_row else None,
            "latest_consent": latest_consent,
            "latest_transcription_job": latest_job,
            "transcript_segments": segments,
            "speaker_mappings": active_mappings,
            "latest_clinical_record_version": latest_version,
            "prescription_items": rx_items,
            "clinical_provenance": provenance_rows,
            "active_approval": active_approval,
        }

    @classmethod
    def verify_active_approval_for_synthesis(
        cls,
        session: Session,
        ctx: TenantContext,
        consultation_id: uuid.UUID,
        version_id: uuid.UUID,
        requested_text: Optional[str] = None,
    ) -> tuple[ClinicalApproval, ClinicalRecordVersion]:
        """Verify active DB approval, recomputed canonical hash, and approved summary text match."""
        ctx.require_permission(Permission.CLINICAL_NOTE_READ)
        version = cls.get_clinical_record_version(session, ctx, version_id)
        if version.consultation_id != consultation_id:
            raise HTTPException(
                status_code=400,
                detail="Clinical record version does not belong to the specified consultation.",
            )

        active_approval = session.execute(
            select(ClinicalApproval)
            .where(
                ClinicalApproval.clinic_id == ctx.clinic_id,
                ClinicalApproval.consultation_id == consultation_id,
                ClinicalApproval.approval_status == "APPROVED",
            )
            .order_by(ClinicalApproval.approved_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if active_approval is None:
            raise HTTPException(
                status_code=403,
                detail="Consultation has no active clinician approval.",
            )
        if active_approval.clinical_record_version_id != version_id:
            raise HTTPException(
                status_code=403,
                detail="Approval does not match the requested clinical record version.",
            )

        expected_hash = cls.compute_canonical_content_hash(session, ctx, consultation_id, version_id)
        if not secrets.compare_digest(active_approval.content_hash, expected_hash):
            raise HTTPException(
                status_code=403,
                detail="Approval invalidated: clinical record or speaker mapping changed after approval.",
            )

        if requested_text is not None:
            cleaned_requested = (requested_text or "").strip()
            summary = version.patient_summary_json or {}
            allowed_texts = {
                t
                for t in (
                    (summary.get("localized_text") or "").strip(),
                    (summary.get("english_text") or "").strip(),
                )
                if t
            }
            if not cleaned_requested or cleaned_requested not in allowed_texts:
                raise HTTPException(
                    status_code=403,
                    detail="Requested synthesis text does not match the approved patient summary.",
                )

        return active_approval, version
