from enum import Enum
from typing import Any, Optional
from pydantic import BaseModel, Field

from schemas.prescription import ValidatedPrescriptionItem, ValidationStatus
from schemas.speaker import ClinicalProvenance


class CommandAction(str, Enum):
    CHANGE_DOSAGE = "CHANGE_DOSAGE"
    CHANGE_FREQUENCY = "CHANGE_FREQUENCY"
    CHANGE_DURATION = "CHANGE_DURATION"
    ADD_MEDICATION = "ADD_MEDICATION"
    REMOVE_MEDICATION = "REMOVE_MEDICATION"
    CORRECT_VITAL = "CORRECT_VITAL"
    CORRECT_ASSESSMENT = "CORRECT_ASSESSMENT"
    UPDATE_FOLLOW_UP = "UPDATE_FOLLOW_UP"
    UPDATE_DIET_LIFESTYLE = "UPDATE_DIET_LIFESTYLE"
    UNSUPPORTED = "UNSUPPORTED"


class InterpretationStatus(str, Enum):
    READY_FOR_CONFIRMATION = "READY_FOR_CONFIRMATION"
    CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"
    MISSING_VALUE = "MISSING_VALUE"
    UNSUPPORTED = "UNSUPPORTED"


class ProposedMedicationPayload(BaseModel):
    medicine_name: str = ""
    dosage: str = ""
    frequency: str = ""
    duration: str = ""


class PatchCommand(BaseModel):
    """Structured clinical note / prescription correction proposal requiring clinician confirmation."""

    command_id: str
    action: CommandAction
    target_entity: str
    target_field: str
    target_index: Optional[int] = None
    current_value: Optional[str] = None
    proposed_value: Optional[str] = None
    proposed_medication: Optional[ProposedMedicationPayload] = None
    source_command_text: str
    interpretation_status: InterpretationStatus
    requires_confirmation: bool = True
    clarification_message: Optional[str] = None
    original_provenance: Optional[ClinicalProvenance] = None


class GeminiCommandLLMOutput(BaseModel):
    """Structured output schema for Gemini voice-command interpretation."""

    action: CommandAction = CommandAction.UNSUPPORTED
    medication_name: Optional[str] = None
    vital_field: Optional[str] = Field(
        None, description="One of 'bp', 'pulse', 'temperature' when action is CORRECT_VITAL."
    )
    proposed_value: Optional[str] = None
    proposed_dosage: Optional[str] = None
    proposed_frequency: Optional[str] = None
    proposed_duration: Optional[str] = None
    clarification_message: Optional[str] = None


class VoiceCorrectionTranscribeResponse(BaseModel):
    command_text: str
    detected_language: str
    provider: str


class CorrectionInterpretRequest(BaseModel):
    consultation_id: str = Field(..., min_length=1)
    command_text: str = Field(..., min_length=1)
    initiator_role: str = Field(default="DOCTOR")
    clinical_note: dict[str, Any] = Field(default_factory=dict)


class CorrectionInterpretResponse(BaseModel):
    consultation_id: str
    command: PatchCommand
    clinical_note_unchanged: bool = True


class CorrectionApplyRequest(BaseModel):
    consultation_id: str = Field(..., min_length=1)
    command_id: str = Field(..., min_length=1)
    clinician_confirmed: bool = False
    initiator_role: str = Field(default="DOCTOR")
    command: PatchCommand
    clinical_note: dict[str, Any] = Field(default_factory=dict)


class CorrectionAuditEvent(BaseModel):
    command_id: str
    consultation_id: str
    action: CommandAction
    target_entity: str
    target_field: str
    current_value: Optional[str] = None
    proposed_value: Optional[str] = None
    source_command_text: str
    confirmed_by: str
    confirmed_at: str


class CorrectionApplyResponse(BaseModel):
    consultation_id: str
    applied: bool
    updated_clinical_note: dict[str, Any]
    prescription_validation: list[ValidatedPrescriptionItem]
    validation_status: ValidationStatus
    low_confidence_fields: list[str] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    clarification_required: bool = False
    approval_invalidated: bool = True
    audit_event: CorrectionAuditEvent
