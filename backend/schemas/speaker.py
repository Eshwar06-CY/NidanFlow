from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field


class SpeakerRole(str, Enum):
    DOCTOR = "DOCTOR"
    PATIENT = "PATIENT"
    ATTENDANT = "ATTENDANT"
    CAREGIVER = "CAREGIVER"
    UNKNOWN = "UNKNOWN"


class AttributionStatus(str, Enum):
    CONFIRMED = "CONFIRMED"
    UNASSIGNED = "UNASSIGNED"
    UNAVAILABLE = "UNAVAILABLE"


class ClinicalProvenance(BaseModel):
    """Source attribution metadata linking extracted clinical fields to transcript segments.

    Note: extraction_confidence is an uncalibrated categorical indicator ('HIGH' or 'NEEDS_REVIEW'),
    not a calibrated probability.
    """

    source_segment_ids: list[str] = Field(default_factory=list)
    source_speaker_id: Optional[str] = None
    source_role: SpeakerRole = SpeakerRole.UNKNOWN
    extraction_confidence: str = Field(
        default="NEEDS_REVIEW",
        description="Uncalibrated categorical indicator ('HIGH' or 'NEEDS_REVIEW').",
    )
    attribution_status: AttributionStatus = AttributionStatus.UNASSIGNED
    excerpt: Optional[str] = None


class SpeakerMappingEntry(BaseModel):
    speaker_id: str = Field(..., min_length=1)
    assigned_role: SpeakerRole = SpeakerRole.UNKNOWN


class SegmentRoleOverride(BaseModel):
    segment_id: str = Field(..., min_length=1)
    assigned_role: SpeakerRole = SpeakerRole.UNKNOWN


class RoleAttributedSegment(BaseModel):
    """Derived transcript segment with clinician-confirmed speaker role and attribution provenance."""

    segment_id: str = Field(..., min_length=1)
    speaker_id: Optional[str] = None
    assigned_role: SpeakerRole = SpeakerRole.UNKNOWN
    start_time: Optional[float] = Field(None, ge=0.0)
    end_time: Optional[float] = Field(None, ge=0.0)
    text: str = Field(..., min_length=1)
    attribution_status: AttributionStatus = AttributionStatus.UNASSIGNED
    attribution_confidence: Optional[float] = Field(None, ge=0.0, le=1.0)
    attribution_source: str = Field(default="CLINICIAN_MAPPING")
    correction_status: str = Field(default="ORIGINAL")
    original_speaker_id: Optional[str] = None
    original_role: Optional[SpeakerRole] = None
    overlapping_speech: bool = False
    overlap_with_segment_ids: list[str] = Field(default_factory=list)
    ambiguous_attribution: bool = False


class SpeakerRoleMappingRequest(BaseModel):
    consultation_id: str = Field(..., min_length=1)
    consent_token: str = Field(..., min_length=1)
    mappings: list[SpeakerMappingEntry] = Field(default_factory=list)
    segments: list[dict] = Field(default_factory=list)
    segment_overrides: list[SegmentRoleOverride] = Field(default_factory=list)


class SpeakerRoleMappingResponse(BaseModel):
    consultation_id: str
    confirmed: bool
    confirmed_at: str
    mappings: list[SpeakerMappingEntry]
    role_attributed_segments: list[RoleAttributedSegment]
