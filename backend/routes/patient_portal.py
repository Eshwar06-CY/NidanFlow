"""Patient Continuity Portal & Reminder endpoints (NF-INNOVATION-03 & 04, DEF-001 & DEF-002).

Uses narrowly scoped SECURITY DEFINER RPCs and transaction-local `app.current_patient_id`
RLS context on PostgreSQL so `nidanflow_app` never holds broad access to `patient_accounts`
or cross-clinic clinical records. Exposes DOCTOR-APPROVED clinical information ONLY.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from typing import Literal, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from db.models import (
    Clinic,
    ClinicalApproval,
    ClinicalRecordVersion,
    Consultation,
    ConsultationArtifact,
    Patient,
    PatientAccount,
    PatientActivationToken,
    PatientReminder,
    PrescriptionItem,
)
from db.session import get_db_session
from services.auth.passwords import hash_password, verify_password
from services.auth.patient_auth import (
    AuthenticatedPatient,
    get_authenticated_patient,
    issue_patient_access_token,
)
from services.auth.rate_limit import enforce_auth_rate_limit, reset_account_rate_limit
from services.tts.audio_storage import (
    AudioIntegrityError,
    AudioStorageError,
    build_storage_object_key,
    read_audio_verified,
)

router = APIRouter(prefix="/api/v2/patient", tags=["patient-portal"])


class PatientRegisterRequest(BaseModel):
    patient_reference: str = Field(..., min_length=3, max_length=64)
    activation_token: str = Field(..., min_length=16, max_length=256)
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=8, max_length=128)


class PatientLoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)


class PatientProfileOut(BaseModel):
    patient_id: uuid.UUID
    patient_reference: str
    full_name: str
    preferred_language: Optional[str] = None
    email: str


class PatientAuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    patient: PatientProfileOut


class PatientPrescriptionOut(BaseModel):
    medicine_name: str
    dosage: Optional[str] = None
    frequency: Optional[str] = None
    duration: Optional[str] = None
    instructions: Optional[str] = None
    uncertain: bool = False


class PatientApprovedConsultationOut(BaseModel):
    consultation_id: uuid.UUID
    clinic_name: str
    approved_at: datetime
    version_number: int
    content_hash: str
    chief_complaint: Optional[str] = None
    clinical_assessment: Optional[str] = None
    follow_up: Optional[str] = None
    lifestyle_advice: Optional[str] = None
    patient_summary: dict
    prescriptions: list[PatientPrescriptionOut] = Field(default_factory=list)
    audio_available: bool = False
    artifact_id: Optional[uuid.UUID] = None


class PatientConsultationsResponse(BaseModel):
    items: list[PatientApprovedConsultationOut]
    synced_at: datetime


class PatientReminderOut(BaseModel):
    id: uuid.UUID
    consultation_id: uuid.UUID
    clinical_record_version_id: uuid.UUID
    reminder_type: Literal["MEDICATION", "FOLLOW_UP", "CARE_INSTRUCTION"]
    channel: Literal["WHATSAPP", "SMS", "PWA_PUSH"]
    title: str
    schedule_text: str
    scheduled_for: Optional[datetime] = None
    timezone: str
    status: str
    provider_configured: bool = False
    updated_at: datetime


class PatientRemindersResponse(BaseModel):
    items: list[PatientReminderOut]
    synced_at: datetime


def _is_pg(session: Session) -> bool:
    return session.bind is not None and session.bind.dialect.name == "postgresql"


@router.post("/auth/register", response_model=PatientAuthResponse, status_code=201)
def register_patient_account(
    payload: PatientRegisterRequest,
    request: Request,
    session: Session = Depends(get_db_session),
) -> PatientAuthResponse:
    """Activate a patient portal account using a clinic-issued patient_reference and single-use activation token."""
    enforce_auth_rate_limit(request, scope="patient_register", email=payload.email)
    normalized_email = payload.email.strip().lower()
    normalized_ref = payload.patient_reference.strip()
    raw_token = payload.activation_token.strip()
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    pw_hash = hash_password(payload.password)

    if _is_pg(session):
        try:
            row = session.execute(
                text(
                    "SELECT account_id, patient_id, patient_reference, full_name, preferred_language, email "
                    "FROM public.patient_auth_register_account(:ref, :tok_hash, :email, :pw_hash)"
                ),
                {
                    "ref": normalized_ref,
                    "tok_hash": token_hash,
                    "email": normalized_email,
                    "pw_hash": pw_hash,
                },
            ).first()
            if row is None:
                session.rollback()
                raise HTTPException(
                    status_code=400,
                    detail="Invalid or expired activation credentials.",
                )
            session.commit()
        except IntegrityError as exc:
            session.rollback()
            raise HTTPException(
                status_code=409,
                detail="Unable to complete registration with the provided details.",
            ) from exc

        token = issue_patient_access_token(
            account_id=row.account_id,
            patient_id=row.patient_id,
            email=row.email,
        )
        return PatientAuthResponse(
            access_token=token,
            patient=PatientProfileOut(
                patient_id=row.patient_id,
                patient_reference=row.patient_reference,
                full_name=row.full_name,
                preferred_language=row.preferred_language,
                email=row.email,
            ),
        )

    now = datetime.now(timezone.utc)
    patient = session.execute(
        select(Patient).where(Patient.patient_reference == normalized_ref)
    ).scalar_one_or_none()
    if patient is None:
        raise HTTPException(status_code=400, detail="Invalid or expired activation credentials.")

    act = session.execute(
        select(PatientActivationToken).where(
            PatientActivationToken.patient_id == patient.id,
            PatientActivationToken.token_hash == token_hash,
            PatientActivationToken.consumed_at.is_(None),
            PatientActivationToken.revoked_at.is_(None),
        )
    ).scalar_one_or_none()
    if act is None:
        raise HTTPException(status_code=400, detail="Invalid or expired activation credentials.")
    expires_at = act.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= now:
        raise HTTPException(status_code=400, detail="Invalid or expired activation credentials.")

    existing_email = session.execute(
        select(PatientAccount).where(PatientAccount.email == normalized_email)
    ).scalar_one_or_none()
    existing_patient = session.execute(
        select(PatientAccount).where(PatientAccount.patient_id == patient.id)
    ).scalar_one_or_none()
    if existing_email is not None or existing_patient is not None:
        raise HTTPException(
            status_code=409,
            detail="Unable to complete registration with the provided details.",
        )

    act.consumed_at = now
    account = PatientAccount(
        patient_id=patient.id,
        email=normalized_email,
        password_hash=pw_hash,
        status="ACTIVE",
    )
    session.add(account)
    session.commit()
    session.refresh(account)

    token = issue_patient_access_token(
        account_id=account.id,
        patient_id=patient.id,
        email=account.email,
    )
    return PatientAuthResponse(
        access_token=token,
        patient=PatientProfileOut(
            patient_id=patient.id,
            patient_reference=patient.patient_reference,
            full_name=patient.full_name,
            preferred_language=patient.preferred_language,
            email=account.email,
        ),
    )


@router.post("/auth/login", response_model=PatientAuthResponse)
def login_patient_account(
    payload: PatientLoginRequest,
    request: Request,
    session: Session = Depends(get_db_session),
) -> PatientAuthResponse:
    enforce_auth_rate_limit(request, scope="patient_login", email=payload.email)
    normalized_email = payload.email.strip().lower()

    if _is_pg(session):
        row = session.execute(
            text(
                "SELECT account_id, patient_id, patient_reference, full_name, "
                "preferred_language, email, status, password_hash "
                "FROM public.patient_auth_get_login_credentials(:email)"
            ),
            {"email": normalized_email},
        ).first()
        if row is None or row.status != "ACTIVE" or not verify_password(payload.password, row.password_hash):
            raise HTTPException(status_code=401, detail="Invalid email or password.")
        reset_account_rate_limit(scope="patient_login", email=normalized_email)
        token = issue_patient_access_token(
            account_id=row.account_id,
            patient_id=row.patient_id,
            email=row.email,
        )
        return PatientAuthResponse(
            access_token=token,
            patient=PatientProfileOut(
                patient_id=row.patient_id,
                patient_reference=row.patient_reference,
                full_name=row.full_name,
                preferred_language=row.preferred_language,
                email=row.email,
            ),
        )

    account = session.execute(
        select(PatientAccount).where(PatientAccount.email == normalized_email)
    ).scalar_one_or_none()
    if account is None or account.status != "ACTIVE" or not verify_password(payload.password, account.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    patient = session.get(Patient, account.patient_id)
    if patient is None:
        raise HTTPException(status_code=401, detail="Patient record not found.")

    token = issue_patient_access_token(
        account_id=account.id,
        patient_id=patient.id,
        email=account.email,
    )
    return PatientAuthResponse(
        access_token=token,
        patient=PatientProfileOut(
            patient_id=patient.id,
            patient_reference=patient.patient_reference,
            full_name=patient.full_name,
            preferred_language=patient.preferred_language,
            email=account.email,
        ),
    )


@router.get("/me", response_model=PatientProfileOut)
def get_patient_profile(
    principal: AuthenticatedPatient = Depends(get_authenticated_patient),
    session: Session = Depends(get_db_session),
) -> PatientProfileOut:
    if _is_pg(session):
        row = session.execute(
            text(
                "SELECT patient_id, patient_reference, full_name, preferred_language, email "
                "FROM public.patient_auth_get_active_profile(:account_id, :patient_id)"
            ),
            {"account_id": str(principal.account_id), "patient_id": str(principal.patient_id)},
        ).first()
        if row is None:
            raise HTTPException(status_code=404, detail="Patient not found.")
        return PatientProfileOut(
            patient_id=row.patient_id,
            patient_reference=row.patient_reference,
            full_name=row.full_name,
            preferred_language=row.preferred_language,
            email=row.email,
        )

    patient = session.get(Patient, principal.patient_id)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found.")
    return PatientProfileOut(
        patient_id=patient.id,
        patient_reference=patient.patient_reference,
        full_name=patient.full_name,
        preferred_language=patient.preferred_language,
        email=principal.email,
    )


@router.get("/consultations", response_model=PatientConsultationsResponse)
def list_patient_approved_consultations(
    principal: AuthenticatedPatient = Depends(get_authenticated_patient),
    session: Session = Depends(get_db_session),
) -> PatientConsultationsResponse:
    """Return ONLY doctor-approved consultations belonging to the authenticated patient."""
    if _is_pg(session):
        rows = session.execute(
            text(
                "SELECT consultation_id, clinic_name, approved_at, version_number, content_hash, "
                "chief_complaint, clinical_assessment, follow_up, lifestyle_advice, "
                "patient_summary, prescriptions, artifact_id "
                "FROM public.patient_portal_list_approved_consultations(:patient_id)"
            ),
            {"patient_id": str(principal.patient_id)},
        ).all()
        items = [
            PatientApprovedConsultationOut(
                consultation_id=r.consultation_id,
                clinic_name=r.clinic_name,
                approved_at=r.approved_at,
                version_number=r.version_number,
                content_hash=r.content_hash,
                chief_complaint=r.chief_complaint,
                clinical_assessment=r.clinical_assessment,
                follow_up=r.follow_up,
                lifestyle_advice=r.lifestyle_advice,
                patient_summary=dict(r.patient_summary or {}),
                prescriptions=[
                    PatientPrescriptionOut(**rx) for rx in (r.prescriptions or [])
                ],
                audio_available=r.artifact_id is not None,
                artifact_id=r.artifact_id,
            )
            for r in rows
        ]
        return PatientConsultationsResponse(items=items, synced_at=datetime.now(timezone.utc))

    rows = session.execute(
        select(Consultation, ClinicalApproval, ClinicalRecordVersion, Clinic)
        .join(ClinicalApproval, ClinicalApproval.consultation_id == Consultation.id)
        .join(ClinicalRecordVersion, ClinicalRecordVersion.id == ClinicalApproval.clinical_record_version_id)
        .join(Clinic, Clinic.id == Consultation.clinic_id)
        .where(
            Consultation.patient_id == principal.patient_id,
            ClinicalApproval.approval_status == "APPROVED",
        )
        .order_by(ClinicalApproval.approved_at.desc())
    ).all()

    items = []
    for cons, approval, ver, clinic in rows:
        rx_rows = session.execute(
            select(PrescriptionItem).where(
                PrescriptionItem.clinic_id == cons.clinic_id,
                PrescriptionItem.clinical_record_version_id == ver.id,
            )
        ).scalars().all()
        artifact = session.execute(
            select(ConsultationArtifact)
            .where(
                ConsultationArtifact.clinic_id == cons.clinic_id,
                ConsultationArtifact.consultation_id == cons.id,
                ConsultationArtifact.clinical_record_version_id == ver.id,
                ConsultationArtifact.artifact_type == "PATIENT_SUMMARY_AUDIO",
                ConsultationArtifact.deleted_at.is_(None),
            )
            .order_by(ConsultationArtifact.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        items.append(
            PatientApprovedConsultationOut(
                consultation_id=cons.id,
                clinic_name=clinic.name,
                approved_at=approval.approved_at,
                version_number=ver.version_number,
                content_hash=approval.content_hash,
                chief_complaint=ver.chief_complaint,
                clinical_assessment=ver.clinical_assessment,
                follow_up=ver.follow_up,
                lifestyle_advice=ver.lifestyle_advice,
                patient_summary=ver.patient_summary_json or {},
                prescriptions=[
                    PatientPrescriptionOut(
                        medicine_name=r.medicine_name,
                        dosage=r.dosage,
                        frequency=r.frequency,
                        duration=r.duration,
                        instructions=r.instructions,
                        uncertain=r.uncertain,
                    )
                    for r in rx_rows
                ],
                audio_available=artifact is not None,
                artifact_id=artifact.id if artifact else None,
            )
        )

    return PatientConsultationsResponse(items=items, synced_at=datetime.now(timezone.utc))


@router.get("/reminders", response_model=PatientRemindersResponse)
def list_patient_reminders(
    principal: AuthenticatedPatient = Depends(get_authenticated_patient),
    session: Session = Depends(get_db_session),
) -> PatientRemindersResponse:
    """Return ONLY reminders belonging to the authenticated patient (RLS enforced on PostgreSQL)."""
    rows = session.execute(
        select(PatientReminder)
        .where(PatientReminder.patient_id == principal.patient_id)
        .order_by(PatientReminder.created_at.desc())
    ).scalars().all()
    return PatientRemindersResponse(
        items=[
            PatientReminderOut(
                id=r.id,
                consultation_id=r.consultation_id,
                clinical_record_version_id=r.clinical_record_version_id,
                reminder_type=r.reminder_type,
                channel=r.channel,
                title=r.title,
                schedule_text=r.schedule_text,
                scheduled_for=r.scheduled_for,
                timezone=r.timezone,
                status=r.status,
                provider_configured=r.provider_configured,
                updated_at=r.updated_at,
            )
            for r in rows
        ],
        synced_at=datetime.now(timezone.utc),
    )


@router.get("/consultations/{consultation_id}/audio/{artifact_id}")
def get_patient_approved_audio(
    consultation_id: uuid.UUID,
    artifact_id: uuid.UUID,
    principal: AuthenticatedPatient = Depends(get_authenticated_patient),
    session: Session = Depends(get_db_session),
) -> Response:
    """Stream doctor-approved patient summary audio after ownership, approval, and checksum checks."""
    expected_checksum: Optional[str] = None
    expected_size: Optional[int] = None
    storage_key: str

    if _is_pg(session):
        rows = session.execute(
            text(
                "SELECT consultation_id, artifact_id "
                "FROM public.patient_portal_list_approved_consultations(:patient_id)"
            ),
            {"patient_id": str(principal.patient_id)},
        ).all()
        matched = any(
            r.consultation_id == consultation_id and r.artifact_id == artifact_id
            for r in rows
        )
        if not matched:
            raise HTTPException(status_code=404, detail="Approved audio artifact not found.")
        storage_key = build_storage_object_key(consultation_id, artifact_id)
    else:
        row = session.execute(
            select(ConsultationArtifact)
            .join(Consultation, Consultation.id == ConsultationArtifact.consultation_id)
            .join(
                ClinicalApproval,
                (ClinicalApproval.consultation_id == Consultation.id)
                & (ClinicalApproval.clinical_record_version_id == ConsultationArtifact.clinical_record_version_id),
            )
            .where(
                Consultation.id == consultation_id,
                Consultation.patient_id == principal.patient_id,
                ClinicalApproval.approval_status == "APPROVED",
                ConsultationArtifact.id == artifact_id,
                ConsultationArtifact.artifact_type == "PATIENT_SUMMARY_AUDIO",
                ConsultationArtifact.deleted_at.is_(None),
            )
        ).scalar_one_or_none()
        if row is None:
            raise HTTPException(status_code=404, detail="Approved audio artifact not found.")
        storage_key = row.storage_object_key
        expected_checksum = row.checksum
        expected_size = row.file_size_bytes

    try:
        loaded = read_audio_verified(
            storage_key,
            expected_checksum=expected_checksum,
            expected_size_bytes=expected_size,
        )
    except AudioIntegrityError as exc:
        raise HTTPException(
            status_code=500,
            detail="Audio integrity verification failed.",
        ) from exc
    except AudioStorageError as exc:
        raise HTTPException(
            status_code=404,
            detail="Audio artifact is unavailable.",
        ) from exc

    if loaded is None:
        raise HTTPException(status_code=404, detail="Audio file is unavailable.")

    audio_bytes, content_type = loaded
    return Response(
        content=audio_bytes,
        media_type=content_type or "audio/wav",
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": "inline",
        },
    )
