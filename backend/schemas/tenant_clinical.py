"""Pydantic schemas for authenticated, tenant-scoped V2 clinical endpoints."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal, Optional
import uuid

from pydantic import BaseModel, Field

from schemas.consultation import ConsultationProcessResponse
from schemas.correction import PatchCommand
from schemas.speaker import (
    RoleAttributedSegment,
    SegmentRoleOverride,
    SpeakerMappingEntry,
)
from schemas.speech import SpeechTranscriptionResponse


class ClinicPatientCreateRequest(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=200)
    preferred_language: str = Field(..., min_length=2, max_length=16)
    phone: Optional[str] = Field(default=None, max_length=32)
    date_of_birth: Optional[date] = None
    sex: Optional[str] = Field(default=None, max_length=32)
    clinic_patient_number: Optional[str] = Field(default=None, max_length=64)
    patient_reference: Optional[str] = Field(default=None, max_length=64)


class ClinicPatientOut(BaseModel):
    clinic_id: uuid.UUID
    patient_id: uuid.UUID
    patient_reference: str
    clinic_patient_number: str
    full_name: str
    preferred_language: str
    primary_phone: Optional[str] = None
    registration_status: str
    registered_at: datetime


class ClinicPatientSearchResponse(BaseModel):
    items: list[ClinicPatientOut]
    total: int
    limit: int
    offset: int


class TenantConsultationCreateRequest(BaseModel):
    patient_id: uuid.UUID
    consultation_type: str = Field(default="OPD", min_length=1, max_length=32)
    primary_doctor_user_id: Optional[uuid.UUID] = None


class TenantConsultationOut(BaseModel):
    id: uuid.UUID
    clinic_id: uuid.UUID
    patient_id: uuid.UUID
    primary_doctor_user_id: Optional[uuid.UUID] = None
    consultation_status: str
    consultation_type: str
    started_at: Optional[datetime] = None


class ConsentSummaryOut(BaseModel):
    id: uuid.UUID
    consent_type: str
    decision: str
    consent_version: str
    purpose: str
    captured_at: datetime
    expires_at: Optional[datetime] = None


class TranscriptionJobSummaryOut(BaseModel):
    id: uuid.UUID
    provider: str
    provider_job_reference: Optional[str] = None
    processing_mode: str
    status: str
    language_preference: Optional[str] = None
    duration_seconds: Optional[float] = None
    submitted_at: datetime
    completed_at: Optional[datetime] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None


class TranscriptSegmentOut(BaseModel):
    id: uuid.UUID
    transcription_job_id: Optional[uuid.UUID] = None
    segment_reference: str
    speaker_id: str
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    transcript_text: str
    language: Optional[str] = None


class SpeakerMappingOut(BaseModel):
    id: uuid.UUID
    speaker_id: str
    assigned_role: str
    mapping_version: int
    confirmed_at: Optional[datetime] = None
    segment_overrides: list[dict[str, Any]] = Field(default_factory=list)


class PrescriptionItemOut(BaseModel):
    id: uuid.UUID
    medicine_name: str
    dosage: Optional[str] = None
    frequency: Optional[str] = None
    duration: Optional[str] = None
    instructions: Optional[str] = None
    validation_status: str
    provenance_reference: Optional[str] = None
    uncertain: bool
    source_type: str


class ClinicalProvenanceOut(BaseModel):
    id: uuid.UUID
    clinical_field: str
    source_segment_id: Optional[uuid.UUID] = None
    source_speaker_id: Optional[str] = None
    source_role: str
    extraction_confidence_category: Optional[str] = None
    attribution_status: str


class ClinicalRecordVersionOut(BaseModel):
    id: uuid.UUID
    version_number: int
    parent_version_id: Optional[uuid.UUID] = None
    record_status: str
    chief_complaint: Optional[str] = None
    symptom_duration: Optional[str] = None
    clinical_assessment: Optional[str] = None
    vitals: dict[str, Any] = Field(default_factory=dict)
    patient_reported_vitals: dict[str, Any] = Field(default_factory=dict)
    lifestyle_advice: Optional[str] = None
    precautions: Optional[str] = None
    follow_up: Optional[str] = None
    patient_summary: dict[str, Any] = Field(default_factory=dict)
    historical_medications: list[Any] = Field(default_factory=list)
    allergies: list[Any] = Field(default_factory=list)
    medical_history: list[Any] = Field(default_factory=list)
    caregiver_context: list[Any] = Field(default_factory=list)
    unassigned_clinical_flags: list[Any] = Field(default_factory=list)
    no_medication_decision_evidence: Optional[str] = None
    no_medication_decision_provenance: dict[str, Any] = Field(default_factory=dict)
    prescription_intent: str
    detected_language: Optional[str] = None
    language_preference: Optional[str] = None
    speaker_mapping_confirmed: bool
    content_hash: Optional[str] = None
    created_at: datetime


class ClinicalApprovalOut(BaseModel):
    id: uuid.UUID
    clinical_record_version_id: uuid.UUID
    approved_by_user_id: uuid.UUID
    approval_status: str
    content_hash: str
    hash_algorithm: str
    approved_at: datetime


class ConsultationBundleResponse(BaseModel):
    consultation: TenantConsultationOut
    patient: Optional[ClinicPatientOut] = None
    latest_consent: Optional[ConsentSummaryOut] = None
    latest_transcription_job: Optional[TranscriptionJobSummaryOut] = None
    transcript_segments: list[TranscriptSegmentOut] = Field(default_factory=list)
    speaker_mappings: list[SpeakerMappingOut] = Field(default_factory=list)
    latest_clinical_record_version: Optional[ClinicalRecordVersionOut] = None
    prescription_items: list[PrescriptionItemOut] = Field(default_factory=list)
    clinical_provenance: list[ClinicalProvenanceOut] = Field(default_factory=list)
    active_approval: Optional[ClinicalApprovalOut] = None


class TenantConsentRequest(BaseModel):
    consent_type: Literal[
        "RECORDING",
        "AI_PROCESSING",
        "PATIENT_AUDIO_SUMMARY",
        "WHATSAPP_COMMUNICATION",
        "SMS_COMMUNICATION",
        "EMAIL_COMMUNICATION",
        "CAREGIVER_SHARING",
    ] = "RECORDING"
    decision: Literal["GRANTED", "REVOKED", "DECLINED"] = "GRANTED"
    consent_version: str = Field(default="1.0.0", min_length=1, max_length=32)
    purpose: str = Field(default="ambient_clinical_recording", min_length=1, max_length=128)
    capture_method: str = Field(default="UI_MODAL", min_length=1, max_length=64)
    recipient_contact_reference: Optional[str] = Field(default=None, max_length=255)
    ttl_seconds: Optional[int] = Field(default=None, ge=60, le=86400)


class TenantConsentResponse(BaseModel):
    consent_event_id: uuid.UUID
    consultation_id: uuid.UUID
    patient_id: uuid.UUID
    consent_type: str
    decision: str
    consent_version: str
    purpose: str
    captured_at: datetime
    expires_at: Optional[datetime] = None
    consent_token: Optional[str] = None


class TenantTranscriptionJobSubmitResponse(BaseModel):
    job_id: uuid.UUID
    consultation_id: uuid.UUID
    status: str
    routing_mode: str
    provider: str
    provider_job_reference: Optional[str] = None
    duration_seconds: Optional[float] = None
    language_preference: str = "auto"
    result: Optional[SpeechTranscriptionResponse] = None
    segments: list[TranscriptSegmentOut] = Field(default_factory=list)


class TenantTranscriptionJobStatusResponse(BaseModel):
    job_id: uuid.UUID
    consultation_id: uuid.UUID
    status: str
    routing_mode: str
    provider: str
    provider_job_reference: Optional[str] = None
    duration_seconds: Optional[float] = None
    language_preference: str = "auto"
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    segments: list[TranscriptSegmentOut] = Field(default_factory=list)


class TenantSpeakerMappingRequest(BaseModel):
    consent_token: str = Field(..., min_length=1)
    mappings: list[SpeakerMappingEntry] = Field(default_factory=list)
    segment_overrides: list[SegmentRoleOverride] = Field(default_factory=list)
    clinician_confirmed: bool = False


class TenantSpeakerMappingResponse(BaseModel):
    consultation_id: uuid.UUID
    confirmed: bool
    mapping_version: int
    confirmed_at: datetime
    mappings: list[SpeakerMappingOut] = Field(default_factory=list)
    role_attributed_segments: list[RoleAttributedSegment] = Field(default_factory=list)


class TenantExtractRequest(BaseModel):
    consent_token: str = Field(..., min_length=1)
    language_preference: str = Field(default="auto", min_length=1, max_length=16)
    detected_language: Optional[str] = Field(default=None, max_length=16)


class TenantExtractResponse(BaseModel):
    consultation_id: uuid.UUID
    clinical_record_version_id: uuid.UUID
    version_number: int
    clinical_record_version: ClinicalRecordVersionOut
    prescription_items: list[PrescriptionItemOut] = Field(default_factory=list)
    clinical_provenance: list[ClinicalProvenanceOut] = Field(default_factory=list)
    content_hash: Optional[str] = None
    process_response: ConsultationProcessResponse


class TenantConsultationListItemOut(BaseModel):
    id: uuid.UUID
    clinic_id: uuid.UUID
    patient_id: uuid.UUID
    patient_reference: Optional[str] = None
    patient_name: Optional[str] = None
    preferred_language: Optional[str] = None
    primary_doctor_user_id: Optional[uuid.UUID] = None
    consultation_status: str
    consultation_type: str
    started_at: Optional[datetime] = None
    latest_version_number: Optional[int] = None
    has_active_approval: bool = False


class TenantConsultationListResponse(BaseModel):
    items: list[TenantConsultationListItemOut]
    total: int
    limit: int
    offset: int


class TenantClinicalContentHashResponse(BaseModel):
    consultation_id: uuid.UUID
    clinical_record_version_id: uuid.UUID
    version_number: int
    content_hash: str
    hash_algorithm: str = "SHA-256"


class TenantCorrectionTranscribeResponse(BaseModel):
    command_text: str
    detected_language: str
    provider: str


class TenantCorrectionInterpretRequest(BaseModel):
    clinical_record_version_id: uuid.UUID
    command_text: str = Field(..., min_length=1, max_length=2000)


class TenantCorrectionInterpretResponse(BaseModel):
    consultation_id: uuid.UUID
    clinical_record_version_id: uuid.UUID
    correction_event_id: uuid.UUID
    command: PatchCommand
    clinical_note_unchanged: bool = True


class TenantCorrectionApplyRequest(BaseModel):
    original_record_version_id: uuid.UUID
    command: PatchCommand
    clinician_confirmed: bool = False
    command_reference: Optional[str] = Field(default=None, max_length=128)


class TenantCorrectionApplyResponse(BaseModel):
    consultation_id: uuid.UUID
    original_record_version_id: uuid.UUID
    updated_record_version_id: uuid.UUID
    version_number: int
    content_hash: str
    correction_event_id: uuid.UUID
    status: str
    clinical_record_version: ClinicalRecordVersionOut


class TenantSynthesisRequest(BaseModel):
    clinical_record_version_id: uuid.UUID
    consent_token: str = Field(..., min_length=1, max_length=256)
    text: str = Field(..., min_length=1, max_length=4000)
    language_code: str = Field(default="kn-IN", min_length=2, max_length=16)
    speaker: str = Field(default="anushka", min_length=1, max_length=64)


class TenantSynthesisResponse(BaseModel):
    consultation_id: uuid.UUID
    clinical_record_version_id: uuid.UUID
    artifact_id: Optional[uuid.UUID] = None
    provider: str
    audio_base64: Optional[str] = None
    content_type: Optional[str] = None
    language_code: str
    speaker: str
    fallback_recommended: bool = False
    message: Optional[str] = None


class TenantCommunicationCreateRequest(BaseModel):
    clinical_record_version_id: uuid.UUID
    consent_token: str = Field(..., min_length=1, max_length=256)
    caregiver_consent_token: Optional[str] = Field(default=None, max_length=256)
    communication_channel: Literal["WHATSAPP", "SMS", "EMAIL", "IN_CLINIC"] = "WHATSAPP"
    language_code: str = Field(default="kn", min_length=2, max_length=16)
    recipient_type: Literal["PATIENT", "CAREGIVER"] = "PATIENT"
    recipient_contact_reference: Optional[str] = Field(default=None, max_length=255)


class TenantCommunicationOut(BaseModel):
    id: uuid.UUID
    consultation_id: uuid.UUID
    clinical_record_version_id: uuid.UUID
    recipient_patient_id: uuid.UUID
    recipient_type: str
    communication_channel: str
    status: str
    language_code: Optional[str] = None
    provider_reference: Optional[str] = None
    delivery_configured: bool = False
    created_at: datetime
    duplicate_reused: bool = False


class TenantPatientExplanationRequest(BaseModel):
    clinical_record_version_id: uuid.UUID
    consent_token: str = Field(..., min_length=1, max_length=256)
    language: Literal["kn", "hi", "en"] = "kn"


class TenantPatientExplanationResponse(BaseModel):
    consultation_id: uuid.UUID
    clinical_record_version_id: uuid.UUID
    content_hash: str
    language: str
    explanation_text: str
    english_reference: str
    provider: str
    fallback_used: bool = False
    safety_note: str
