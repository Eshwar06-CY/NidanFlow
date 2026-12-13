"""SQLAlchemy models for the NidanFlow persistent data foundation.

Tenant ownership is represented directly on clinic-owned rows. Composite
foreign keys prevent accidentally linking a row in one clinic to a resource
owned by another clinic. Authentication/authorization remains an application
responsibility and is intentionally not inferred from request payloads.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow,
        onupdate=utcnow, server_default=func.now()
    )


class User(Base, TimestampMixin):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True, index=True)
    phone: Mapped[str | None] = mapped_column(String(32))
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    external_identity_reference: Mapped[str | None] = mapped_column(String(255), unique=True)
    account_status: Mapped[str] = mapped_column(String(24), nullable=False, default="INVITED")


class Organization(Base, TimestampMixin):
    __tablename__ = "organizations"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    organization_type: Mapped[str] = mapped_column(String(40), nullable=False, default="CLINIC_GROUP")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ACTIVE")


class Clinic(Base, TimestampMixin):
    __tablename__ = "clinics"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    clinic_code: Mapped[str] = mapped_column(String(64), nullable=False)
    address: Mapped[str | None] = mapped_column(Text)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Kolkata")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ACTIVE")
    __table_args__ = (UniqueConstraint("organization_id", "clinic_code", name="uq_clinics_org_code"),)


class OrganizationMembership(Base):
    __tablename__ = "organization_memberships"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ACTIVE")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    __table_args__ = (UniqueConstraint("organization_id", "user_id", name="uq_org_membership"),)


class ClinicMembership(Base):
    __tablename__ = "clinic_memberships"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    clinic_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("clinics.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ACTIVE")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    __table_args__ = (UniqueConstraint("clinic_id", "user_id", name="uq_clinic_membership"),)


class Patient(Base, TimestampMixin):
    """Patient identity record; clinic access is granted only through ClinicPatient."""
    __tablename__ = "patients"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    patient_reference: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    date_of_birth: Mapped[date | None] = mapped_column(Date)
    sex: Mapped[str | None] = mapped_column(String(32))
    primary_phone: Mapped[str | None] = mapped_column(String(32))
    preferred_language: Mapped[str] = mapped_column(String(16), nullable=False, default="kn")


class ClinicPatient(Base):
    """Clinic-specific patient relationship and registration number."""
    __tablename__ = "clinic_patients"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    clinic_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("clinics.id", ondelete="RESTRICT"), nullable=False
    )
    patient_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("patients.id", ondelete="RESTRICT"), nullable=False
    )
    clinic_patient_number: Mapped[str] = mapped_column(String(64), nullable=False)
    registration_status: Mapped[str] = mapped_column(String(24), nullable=False, default="ACTIVE")
    registered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    __table_args__ = (
        UniqueConstraint("clinic_id", "patient_id", name="uq_clinic_patient"),
        UniqueConstraint("clinic_id", "clinic_patient_number", name="uq_clinic_patient_number"),
        UniqueConstraint("clinic_id", "id", name="uq_clinic_patient_scope_id"),
        Index("ix_clinic_patients_patient", "patient_id", "clinic_id"),
    )


class Consultation(Base, TimestampMixin):
    __tablename__ = "consultations"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    clinic_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinics.id", ondelete="RESTRICT"), nullable=False)
    patient_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    primary_doctor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    consultation_status: Mapped[str] = mapped_column(String(32), nullable=False, default="CREATED")
    consultation_type: Mapped[str] = mapped_column(String(32), nullable=False, default="OPD")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    __table_args__ = (
        ForeignKeyConstraint(
            ["clinic_id", "patient_id"], ["clinic_patients.clinic_id", "clinic_patients.patient_id"],
            ondelete="RESTRICT", name="fk_consultation_clinic_patient"
        ),
        UniqueConstraint("clinic_id", "id", name="uq_consultation_scope_id"),
        Index("ix_consultations_clinic_status_started", "clinic_id", "consultation_status", "started_at"),
        Index("ix_consultations_clinic_patient_started", "clinic_id", "patient_id", "started_at"),
    )


class ConsentEvent(Base):
    __tablename__ = "consent_events"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    clinic_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    consultation_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patients.id", ondelete="RESTRICT"), nullable=False)
    consent_type: Mapped[str] = mapped_column(String(40), nullable=False)
    decision: Mapped[str] = mapped_column(String(24), nullable=False)
    consent_version: Mapped[str] = mapped_column(String(32), nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    captured_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    capture_method: Mapped[str] = mapped_column(String(32), nullable=False)
    evidence_reference: Mapped[str | None] = mapped_column(String(255))
    consent_token_hash: Mapped[str | None] = mapped_column(String(64))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        ForeignKeyConstraint(
            ["clinic_id", "consultation_id"], ["consultations.clinic_id", "consultations.id"],
            ondelete="RESTRICT", name="fk_consent_consultation_scope"
        ),
        CheckConstraint("decision IN ('GRANTED','DECLINED','REVOKED')", name="ck_consent_decision"),
        Index("ix_consent_consultation_type_time", "consultation_id", "consent_type", "captured_at"),
        Index("ix_consent_events_token_hash", "clinic_id", "consultation_id", "consent_token_hash"),
        Index("ix_consent_events_expiry", "clinic_id", "consultation_id", "consent_type", "expires_at"),
    )


class ConsultationArtifact(Base):
    __tablename__ = "consultation_artifacts"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    clinic_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    consultation_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    artifact_type: Mapped[str] = mapped_column(String(40), nullable=False)
    storage_object_key: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)
    content_type: Mapped[str | None] = mapped_column(String(120))
    file_size_bytes: Mapped[int | None] = mapped_column(Integer)
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    checksum: Mapped[str | None] = mapped_column(String(128))
    processing_status: Mapped[str] = mapped_column(String(24), nullable=False, default="STORED")
    retention_policy_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    clinical_record_version_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    language_code: Mapped[str | None] = mapped_column(String(16))
    __table_args__ = (
        ForeignKeyConstraint(
            ["clinic_id", "consultation_id"], ["consultations.clinic_id", "consultations.id"],
            ondelete="RESTRICT", name="fk_artifact_consultation_scope"
        ),
        ForeignKeyConstraint(
            ["clinic_id", "clinical_record_version_id"],
            ["clinical_record_versions.clinic_id", "clinical_record_versions.id"],
            ondelete="RESTRICT", name="fk_artifact_version_scope"
        ),
    )


class TranscriptionJob(Base):
    __tablename__ = "transcription_jobs"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    clinic_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    consultation_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    provider_job_reference: Mapped[str | None] = mapped_column(String(255))
    processing_mode: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(80))
    error_metadata: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    language_preference: Mapped[str | None] = mapped_column(String(16))
    duration_seconds: Mapped[float | None] = mapped_column(Float)
    error_message: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (
        ForeignKeyConstraint(
            ["clinic_id", "consultation_id"], ["consultations.clinic_id", "consultations.id"],
            ondelete="RESTRICT", name="fk_transcription_job_consultation_scope"
        ),
        UniqueConstraint("clinic_id", "id", name="uq_transcription_job_scope_id"),
        UniqueConstraint(
            "clinic_id", "consultation_id", "id", name="uq_transcription_job_consultation_scope"
        ),
        Index("ix_transcription_jobs_clinic_consultation", "clinic_id", "consultation_id", "submitted_at"),
    )


class TranscriptSegment(Base):
    __tablename__ = "transcript_segments"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    clinic_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    consultation_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    segment_reference: Mapped[str] = mapped_column(String(100), nullable=False)
    speaker_id: Mapped[str] = mapped_column(String(64), nullable=False, default="UNKNOWN")
    start_time: Mapped[float | None] = mapped_column(Float)
    end_time: Mapped[float | None] = mapped_column(Float)
    transcript_text: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str | None] = mapped_column(String(16))
    transcription_job_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    __table_args__ = (
        ForeignKeyConstraint(
            ["clinic_id", "consultation_id"], ["consultations.clinic_id", "consultations.id"],
            ondelete="RESTRICT", name="fk_transcript_consultation_scope"
        ),
        ForeignKeyConstraint(
            ["clinic_id", "consultation_id", "transcription_job_id"],
            ["transcription_jobs.clinic_id", "transcription_jobs.consultation_id", "transcription_jobs.id"],
            ondelete="RESTRICT", name="fk_segment_job_scope"
        ),
        UniqueConstraint("consultation_id", "segment_reference", name="uq_transcript_segment_ref"),
        UniqueConstraint("clinic_id", "id", name="uq_transcript_segment_scope_id"),
        Index("ix_transcript_segments_clinic_consultation", "clinic_id", "consultation_id"),
    )


class SpeakerMapping(Base):
    __tablename__ = "speaker_mappings"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    clinic_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    consultation_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    speaker_id: Mapped[str] = mapped_column(String(64), nullable=False)
    assigned_role: Mapped[str] = mapped_column(String(24), nullable=False, default="UNKNOWN")
    confirmed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    mapping_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    segment_overrides_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    __table_args__ = (
        ForeignKeyConstraint(
            ["clinic_id", "consultation_id"], ["consultations.clinic_id", "consultations.id"],
            ondelete="RESTRICT", name="fk_speaker_mapping_consultation_scope"
        ),
        UniqueConstraint("consultation_id", "speaker_id", "mapping_version", name="uq_speaker_mapping_version"),
        CheckConstraint("assigned_role IN ('DOCTOR','PATIENT','CAREGIVER','ATTENDANT','UNKNOWN')", name="ck_speaker_role"),
        Index("ix_speaker_mappings_clinic_consultation", "clinic_id", "consultation_id"),
    )


class ClinicalRecordVersion(Base):
    __tablename__ = "clinical_record_versions"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    clinic_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    consultation_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    parent_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clinical_record_versions.id", ondelete="RESTRICT"))
    record_status: Mapped[str] = mapped_column(String(24), nullable=False, default="DRAFT")
    chief_complaint: Mapped[str | None] = mapped_column(Text)
    symptom_duration: Mapped[str | None] = mapped_column(String(200))
    clinical_assessment: Mapped[str | None] = mapped_column(Text)
    vitals_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    lifestyle_advice: Mapped[str | None] = mapped_column(Text)
    precautions: Mapped[str | None] = mapped_column(Text)
    follow_up: Mapped[str | None] = mapped_column(Text)
    patient_summary_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    historical_medications: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    allergies: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    medical_history: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    caregiver_context: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    unassigned_clinical_flags: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    no_medication_decision_evidence: Mapped[str | None] = mapped_column(Text)
    no_medication_decision_provenance: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    prescription_intent: Mapped[str] = mapped_column(String(32), nullable=False, default="NOT_YET_DOCUMENTED")
    detected_language: Mapped[str | None] = mapped_column(String(16))
    language_preference: Mapped[str | None] = mapped_column(String(16))
    speaker_mapping_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    patient_reported_vitals_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    __table_args__ = (
        ForeignKeyConstraint(
            ["clinic_id", "consultation_id"], ["consultations.clinic_id", "consultations.id"],
            ondelete="RESTRICT", name="fk_clinical_version_consultation_scope"
        ),
        UniqueConstraint("consultation_id", "version_number", name="uq_clinical_version"),
        UniqueConstraint("clinic_id", "id", name="uq_clinical_version_scope_id"),
        CheckConstraint("version_number > 0", name="ck_clinical_version_positive"),
        CheckConstraint("prescription_intent IN ('NOT_YET_DOCUMENTED','NO_MEDICATION_PRESCRIBED','PRESCRIBED')", name="ck_prescription_intent"),
    )


class PrescriptionItem(Base):
    __tablename__ = "prescription_items"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    clinic_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    clinical_record_version_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    medicine_name: Mapped[str] = mapped_column(String(240), nullable=False)
    dosage: Mapped[str | None] = mapped_column(String(200))
    frequency: Mapped[str | None] = mapped_column(String(200))
    duration: Mapped[str | None] = mapped_column(String(200))
    instructions: Mapped[str | None] = mapped_column(Text)
    validation_status: Mapped[str] = mapped_column(String(24), nullable=False, default="NEEDS_REVIEW")
    provenance_reference: Mapped[str | None] = mapped_column(String(255))
    uncertain: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False, default="AI_EXTRACTED")
    __table_args__ = (
        ForeignKeyConstraint(
            ["clinic_id", "clinical_record_version_id"],
            ["clinical_record_versions.clinic_id", "clinical_record_versions.id"],
            ondelete="RESTRICT", name="fk_prescription_version_scope"
        ),
        CheckConstraint(
            "source_type IN ('AI_EXTRACTED', 'CLINICIAN_ENTERED', 'CLINICIAN_EDITED')",
            name="ck_prescription_source_type",
        ),
        Index("ix_prescription_items_clinic_version", "clinic_id", "clinical_record_version_id"),
    )


class ClinicalProvenance(Base):
    __tablename__ = "clinical_provenance"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    clinic_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    consultation_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    clinical_record_version_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    clinical_field: Mapped[str] = mapped_column(String(120), nullable=False)
    source_segment_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    source_speaker_id: Mapped[str | None] = mapped_column(String(64))
    source_role: Mapped[str] = mapped_column(String(24), nullable=False, default="UNKNOWN")
    extraction_confidence_category: Mapped[str | None] = mapped_column(String(24))
    attribution_status: Mapped[str] = mapped_column(String(24), nullable=False, default="UNVERIFIED")
    __table_args__ = (
        ForeignKeyConstraint(
            ["clinic_id", "consultation_id"], ["consultations.clinic_id", "consultations.id"],
            ondelete="RESTRICT", name="fk_provenance_consultation_scope"
        ),
        ForeignKeyConstraint(
            ["clinic_id", "clinical_record_version_id"],
            ["clinical_record_versions.clinic_id", "clinical_record_versions.id"],
            ondelete="RESTRICT", name="fk_provenance_version_scope"
        ),
        ForeignKeyConstraint(
            ["clinic_id", "source_segment_id"], ["transcript_segments.clinic_id", "transcript_segments.id"],
            ondelete="RESTRICT", name="fk_provenance_segment_scope"
        ),
        Index("ix_clinical_provenance_clinic_consultation", "clinic_id", "consultation_id"),
        Index("ix_clinical_provenance_clinic_version", "clinic_id", "clinical_record_version_id"),
    )


class ClinicalApproval(Base):
    __tablename__ = "clinical_approvals"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    clinic_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    consultation_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    clinical_record_version_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    approved_by_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    approval_status: Mapped[str] = mapped_column(String(24), nullable=False, default="APPROVED")
    content_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    hash_algorithm: Mapped[str] = mapped_column(String(24), nullable=False, default="SHA-256")
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    invalidation_reason: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (
        ForeignKeyConstraint(
            ["clinic_id", "consultation_id"], ["consultations.clinic_id", "consultations.id"],
            ondelete="RESTRICT", name="fk_approval_consultation_scope"
        ),
        ForeignKeyConstraint(
            ["clinic_id", "clinical_record_version_id"], ["clinical_record_versions.clinic_id", "clinical_record_versions.id"],
            ondelete="RESTRICT", name="fk_approval_version_scope"
        ),
        Index("ix_approvals_consultation_approved", "consultation_id", "approved_at"),
        Index(
            "uq_one_active_approval_per_consultation",
            "consultation_id",
            unique=True,
            postgresql_where=text("approval_status = 'APPROVED'"),
        ),
    )


class ClinicalCorrectionEvent(Base):
    """Every correction attempt, including rejected and ambiguous proposals."""
    __tablename__ = "clinical_correction_events"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    clinic_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    consultation_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    original_record_version_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    updated_record_version_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    command_reference: Mapped[str | None] = mapped_column(String(128))
    correction_type: Mapped[str] = mapped_column(String(40), nullable=False)
    affected_field: Mapped[str | None] = mapped_column(String(120))
    previous_value_reference: Mapped[str | None] = mapped_column(String(255))
    proposed_value_reference: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PROPOSED")
    initiating_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    confirmed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolution_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    __table_args__ = (
        ForeignKeyConstraint(
            ["clinic_id", "consultation_id"], ["consultations.clinic_id", "consultations.id"],
            ondelete="RESTRICT", name="fk_correction_consultation_scope"
        ),
        ForeignKeyConstraint(
            ["clinic_id", "original_record_version_id"],
            ["clinical_record_versions.clinic_id", "clinical_record_versions.id"],
            ondelete="RESTRICT", name="fk_correction_original_version_scope"
        ),
        ForeignKeyConstraint(
            ["clinic_id", "updated_record_version_id"],
            ["clinical_record_versions.clinic_id", "clinical_record_versions.id"],
            ondelete="RESTRICT", name="fk_correction_updated_version_scope"
        ),
        CheckConstraint(
            "status IN ('PROPOSED','APPLIED','REJECTED','AMBIGUOUS','EXPIRED')",
            name="ck_clinical_correction_status"
        ),
        Index("ix_correction_clinic_status_created", "clinic_id", "status", "created_at"),
        Index("ix_correction_consultation_created", "consultation_id", "created_at"),
    )

class CommunicationRecord(Base):
    __tablename__ = "communication_records"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    clinic_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    consultation_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    clinical_record_version_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    recipient_patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patients.id", ondelete="RESTRICT"), nullable=False)
    recipient_type: Mapped[str] = mapped_column(String(24), nullable=False, default="PATIENT")
    recipient_contact_reference: Mapped[str | None] = mapped_column(String(255))
    communication_channel: Mapped[str] = mapped_column(String(24), nullable=False)
    consent_event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("consent_events.id", ondelete="RESTRICT"))
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING")
    provider_reference: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_reason: Mapped[str | None] = mapped_column(Text)
    language_code: Mapped[str | None] = mapped_column(String(16))
    __table_args__ = (
        ForeignKeyConstraint(
            ["clinic_id", "consultation_id"], ["consultations.clinic_id", "consultations.id"],
            ondelete="RESTRICT", name="fk_communication_consultation_scope"
        ),
        ForeignKeyConstraint(
            ["clinic_id", "clinical_record_version_id"], ["clinical_record_versions.clinic_id", "clinical_record_versions.id"],
            ondelete="RESTRICT", name="fk_communication_version_scope"
        ),
        Index("ix_communication_clinic_status_created", "clinic_id", "status", "created_at"),
    )


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("organizations.id", ondelete="RESTRICT"), index=True)
    clinic_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clinics.id", ondelete="RESTRICT"), index=True)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(100), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(100), nullable=False)
    event_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    request_reference: Mapped[str | None] = mapped_column(String(128))
    outcome: Mapped[str] = mapped_column(String(24), nullable=False, default="SUCCESS")
    metadata_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class UserSession(Base):
    """Persistent refresh-token session with family-based rotation and reuse detection."""

    __tablename__ = "user_sessions"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    token_family_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    parent_session_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user_sessions.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    user_agent: Mapped[str | None] = mapped_column(String(255))
    ip_address: Mapped[str | None] = mapped_column(String(64))
    revocation_reason: Mapped[str | None] = mapped_column(String(64))
    __table_args__ = (
        Index("ix_user_sessions_user_active", "user_id", "revoked_at", "expires_at"),
    )


class PasswordResetToken(Base):
    """Single-use, time-limited, SHA-256 hashed password recovery token."""

    __tablename__ = "password_reset_tokens"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PatientAccount(Base):
    """Separate patient portal authentication identity linked 1:1 to a Patient record."""

    __tablename__ = "patient_accounts"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    patient_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("patients.id", ondelete="RESTRICT"), nullable=False, unique=True
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ACTIVE")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    __table_args__ = (
        CheckConstraint("status IN ('ACTIVE','SUSPENDED','REVOKED')", name="ck_patient_account_status"),
    )


class PatientActivationToken(Base):
    """Clinic-issued, expiring, single-use SHA-256 token authorizing patient account activation (AUD-001)."""

    __tablename__ = "patient_activation_tokens"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    clinic_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("clinics.id", ondelete="RESTRICT"), nullable=False
    )
    patient_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("patients.id", ondelete="RESTRICT"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    __table_args__ = (
        CheckConstraint("length(token_hash) = 64", name="ck_pat_activation_token_hash_len"),
    )


class PatientReminder(Base):
    """Idempotent, consent-aware medication/follow-up/care-instruction reminder (NF-INNOVATION-04)."""

    __tablename__ = "patient_reminders"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    clinic_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    patient_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("patients.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    consultation_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    clinical_record_version_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    reminder_type: Mapped[str] = mapped_column(String(32), nullable=False)
    channel: Mapped[str] = mapped_column(String(24), nullable=False, default="PWA_PUSH")
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    schedule_text: Mapped[str] = mapped_column(String(240), nullable=False)
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Kolkata")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING_PROVIDER")
    provider_configured: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    provider_reference: Mapped[str | None] = mapped_column(String(255))
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    __table_args__ = (
        ForeignKeyConstraint(
            ["clinic_id", "consultation_id"], ["consultations.clinic_id", "consultations.id"],
            ondelete="RESTRICT", name="fk_reminder_consultation_scope",
        ),
        ForeignKeyConstraint(
            ["clinic_id", "clinical_record_version_id"],
            ["clinical_record_versions.clinic_id", "clinical_record_versions.id"],
            ondelete="RESTRICT", name="fk_reminder_version_scope",
        ),
        UniqueConstraint("patient_id", "idempotency_key", name="uq_patient_reminder_idempotency"),
        CheckConstraint(
            "reminder_type IN ('MEDICATION','FOLLOW_UP','CARE_INSTRUCTION')",
            name="ck_reminder_type",
        ),
        CheckConstraint(
            "channel IN ('WHATSAPP','SMS','PWA_PUSH')",
            name="ck_reminder_channel",
        ),
        CheckConstraint(
            "status IN ('SCHEDULED','PENDING_PROVIDER','SENT','FAILED','CANCELLED')",
            name="ck_reminder_status",
        ),
        Index("ix_patient_reminders_clinic_patient", "clinic_id", "patient_id"),
    )
