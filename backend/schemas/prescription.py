from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field

from schemas.speaker import AttributionStatus, ClinicalProvenance, SpeakerRole


class ValidationStatus(str, Enum):
    VERIFIED = "VERIFIED"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    MISSING = "MISSING"


class PrescriptionIntent(str, Enum):
    NOT_YET_DOCUMENTED = "NOT_YET_DOCUMENTED"
    NO_MEDICATION_PRESCRIBED = "NO_MEDICATION_PRESCRIBED"
    PRESCRIBED = "PRESCRIBED"


class AttributedVitalReading(BaseModel):
    bp: Optional[str] = None
    pulse: Optional[str] = None
    temperature: Optional[str] = None
    source_role: SpeakerRole = SpeakerRole.UNKNOWN
    source_speaker_id: Optional[str] = None
    source_segment_ids: list[str] = Field(default_factory=list)
    attribution_status: AttributionStatus = AttributionStatus.UNASSIGNED
    excerpt: Optional[str] = None


class VitalsDetected(BaseModel):
    bp: Optional[str] = None
    pulse: Optional[str] = None
    temperature: Optional[str] = None
    doctor_measured: list[AttributedVitalReading] = Field(default_factory=list)
    patient_reported: list[AttributedVitalReading] = Field(default_factory=list)
    caregiver_reported: list[AttributedVitalReading] = Field(default_factory=list)
    unknown_source: list[AttributedVitalReading] = Field(default_factory=list)


class ExtractedPrescriptionItem(BaseModel):
    """Raw medication item extracted by the LLM before deterministic validation."""

    medicine_name: Optional[str] = None
    dosage: Optional[str] = None
    frequency: Optional[str] = None
    duration: Optional[str] = None
    route: Optional[str] = None
    source_evidence: Optional[str] = None
    source_role: Optional[SpeakerRole] = None
    provenance: Optional[ClinicalProvenance] = None
    confidence_status: str = Field(default="NEEDS_REVIEW")
    explicitly_spoken: bool = Field(default=False)


class ValidatedPrescriptionItem(ExtractedPrescriptionItem):
    """Medication item enriched with deterministic validation status and reasons."""

    validation_status: ValidationStatus = Field(default=ValidationStatus.NEEDS_REVIEW)
    validation_reasons: list[str] = Field(default_factory=list)
