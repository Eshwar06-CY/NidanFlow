from typing import Optional
from pydantic import BaseModel, Field, field_validator

from schemas.prescription import (
    ExtractedPrescriptionItem,
    PrescriptionIntent,
    ValidatedPrescriptionItem,
    ValidationStatus,
    VitalsDetected,
)
from schemas.speaker import (
    ClinicalProvenance,
    RoleAttributedSegment,
    SpeakerMappingEntry,
)


class FieldProvenanceEntry(BaseModel):
    """Gemini-compatible wire representation of field-level clinical provenance."""

    field_name: str = Field(..., min_length=1, description="Field name (e.g. chief_complaint, clinical_assessment)")
    provenance: ClinicalProvenance

    @field_validator("field_name")
    @classmethod
    def validate_field_name(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("field_name must not be empty or whitespace only")
        return s


class GeminiClinicalExtraction(BaseModel):
    """Pydantic schema for structured clinical extraction with dictionary provenance."""

    chief_complaint: Optional[str] = None
    vernacular_transcript: Optional[str] = None
    english_transcript: Optional[str] = None
    symptom_duration: Optional[str] = None
    vitals_detected: VitalsDetected = Field(default_factory=VitalsDetected)
    clinical_assessment: Optional[str] = None
    prescription: list[ExtractedPrescriptionItem] = Field(default_factory=list)
    prescription_intent: PrescriptionIntent = Field(default=PrescriptionIntent.NOT_YET_DOCUMENTED)
    no_medication_decision_evidence: Optional[str] = None
    no_medication_decision_provenance: Optional[ClinicalProvenance] = None
    patient_advice: Optional[str] = None
    patient_summary_kn: Optional[str] = None
    patient_summary_hi: Optional[str] = None
    patient_summary_en: Optional[str] = None
    low_confidence_fields: list[str] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    clarification_required: bool = False
    source_evidence: list[str] = Field(default_factory=list)
    historical_medications: list[str] = Field(default_factory=list)
    allergies: list[str] = Field(default_factory=list)
    medical_history: list[str] = Field(default_factory=list)
    caregiver_context: list[str] = Field(default_factory=list)
    unassigned_clinical_flags: list[str] = Field(default_factory=list)
    field_provenance: dict[str, ClinicalProvenance] = Field(default_factory=dict)


class GeminiClinicalExtractionResponse(GeminiClinicalExtraction):
    """Gemini-compatible wire response schema for structured extraction."""

    field_provenance: list[FieldProvenanceEntry] = Field(default_factory=list)


class ClinicalNoteOut(BaseModel):
    chief_complaint: Optional[str] = None
    symptom_duration: Optional[str] = None
    vitals: VitalsDetected = Field(default_factory=VitalsDetected)
    clinical_assessment: Optional[str] = None


class PatientSummaryOut(BaseModel):
    language: str
    localized_text: str
    english_text: str


class ConsultationProcessResponse(BaseModel):
    consultation_id: str
    processing_mode: str
    transcript: str
    english_transcript: Optional[str] = None
    detected_language: str
    clinical_note: ClinicalNoteOut
    prescription: list[ValidatedPrescriptionItem]
    patient_summary: PatientSummaryOut
    validation_status: ValidationStatus
    low_confidence_fields: list[str]
    missing_fields: list[str]
    clarification_required: bool
    source_evidence: list[str] = Field(default_factory=list)
    historical_medications: list[str] = Field(default_factory=list)
    allergies: list[str] = Field(default_factory=list)
    medical_history: list[str] = Field(default_factory=list)
    caregiver_context: list[str] = Field(default_factory=list)
    unassigned_clinical_flags: list[str] = Field(default_factory=list)
    field_provenance: dict[str, ClinicalProvenance] = Field(default_factory=dict)
    role_attributed_segments: list[RoleAttributedSegment] = Field(default_factory=list)
    speaker_mapping_confirmed: bool = False
    has_doctor_speech: bool = False
    prescription_intent: PrescriptionIntent = Field(default=PrescriptionIntent.NOT_YET_DOCUMENTED)
    no_medication_prescribed: bool = False


class ConsentRecordRequest(BaseModel):
    consultation_id: str = Field(..., min_length=1)
    recording_accepted: bool
    caregiver_sharing_accepted: bool = False
    consent_version: str = Field(default="1.0.0", min_length=1)


class ConsentRecordResponse(BaseModel):
    consultation_id: str
    recording_consented: bool
    caregiver_sharing_consented: bool
    consent_version: str
    recorded_at: str
    consent_token: str = ""


class ApprovalPrescriptionItem(BaseModel):
    medicine_name: str = ""
    dosage: str = ""
    frequency: str = ""
    duration: str = ""
    uncertain: bool = False


class ConsultationExtractRequest(BaseModel):
    consultation_id: str = Field(..., min_length=1)
    consent_token: str = Field(..., min_length=1)
    transcript: str = Field(..., min_length=1)
    detected_language: str = Field(default="en-IN")
    language_preference: str = Field(default="auto")
    role_attributed_segments: list[RoleAttributedSegment] = Field(default_factory=list)
    speaker_mappings: list[SpeakerMappingEntry] = Field(default_factory=list)


class ConsultationApproveRequest(BaseModel):
    consultation_id: str = Field(..., min_length=1)
    patient_summary: PatientSummaryOut
    prescription: list[ApprovalPrescriptionItem] = Field(default_factory=list)
    speaker_mappings: list[SpeakerMappingEntry] = Field(default_factory=list)
    unassigned_clinical_flags: list[str] = Field(default_factory=list)
    doctor_confirmed: bool = False


class ConsultationApproveResponse(BaseModel):
    consultation_id: str
    approved: bool
    content_hash: str
    approved_at: str


class SynthesisRequest(BaseModel):
    consultation_id: str = Field(..., min_length=1)
    text: str = Field(..., min_length=1, max_length=2500)
    language_code: str = Field(..., description="kn-IN or hi-IN")
    speaker: str = Field(default="auto")
    patient_summary: PatientSummaryOut
    prescription: list[ApprovalPrescriptionItem] = Field(default_factory=list)
    speaker_mappings: list[SpeakerMappingEntry] = Field(default_factory=list)


class SynthesisResponse(BaseModel):
    provider: str
    audio_base64: Optional[str] = None
    content_type: Optional[str] = None
    language_code: str
    speaker: str
    fallback_recommended: bool = False
    message: str
