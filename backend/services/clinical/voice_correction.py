import asyncio
import copy
from datetime import datetime, timezone
import re
from typing import Any, Optional
import uuid

from google import genai
from google.genai import types

from config import settings
from schemas.consultation import GeminiClinicalExtraction
from schemas.correction import (
    CommandAction,
    CorrectionApplyResponse,
    CorrectionAuditEvent,
    GeminiCommandLLMOutput,
    InterpretationStatus,
    PatchCommand,
    ProposedMedicationPayload,
)
from schemas.prescription import ExtractedPrescriptionItem, VitalsDetected
from schemas.speaker import ClinicalProvenance
from services.clinical.approval_store import approval_store
from services.clinical.validator import ClinicalValidationEngine
from services.exceptions import (
    AudioValidationError,
    ProviderAuthError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
)

VOICE_COMMAND_SYSTEM_PROMPT = """You are a clinical voice-command interpreter for NidanFlow.
Convert a doctor's spoken correction command into a single structured command object.
Supported actions:
- CHANGE_DOSAGE: change dosage of an existing medication (set medication_name and proposed_value)
- CHANGE_FREQUENCY: change frequency of an existing medication (set medication_name and proposed_value)
- CHANGE_DURATION: change duration of an existing medication (set medication_name and proposed_value)
- ADD_MEDICATION: add a new medication (set medication_name, and ONLY explicitly spoken proposed_dosage/proposed_frequency/proposed_duration; NEVER invent missing values)
- REMOVE_MEDICATION: remove an existing medication (set medication_name)
- CORRECT_VITAL: update bp, pulse, or temperature (set vital_field='bp'|'pulse'|'temperature' and proposed_value)
- CORRECT_ASSESSMENT: update clinical assessment (set proposed_value)
- UPDATE_FOLLOW_UP: update follow-up instructions (set proposed_value)
- UPDATE_DIET_LIFESTYLE: update diet/lifestyle instructions (set proposed_value)
- UNSUPPORTED: if the command is outside these clinical note corrections or is completely unclear.

Strict safety rules:
1. NEVER invent missing dosage, frequency, duration, or vital values. Leave them null/empty if not spoken.
2. If the doctor says something ambiguous (e.g. 'change the tablet duration' when multiple tablets exist), preserve medication_name as null or generic and set clarification_message.
3. Do NOT apply or rewrite the clinical note yourself."""


class VoiceCorrectionInterpreter:
    """Interprets clinician voice commands into unapplied PatchCommand proposals."""

    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None):
        self.api_key = (api_key if api_key is not None else settings.GEMINI_API_KEY).strip()
        self.model = (model if model is not None else settings.GEMINI_MODEL).strip() or "gemini-3-flash-preview"

    @staticmethod
    def _match_medication_rows(
        med_name: Optional[str],
        prescription: list[dict[str, Any]],
    ) -> list[tuple[int, dict[str, Any]]]:
        if not med_name or not med_name.strip():
            return []
        needle = med_name.strip().lower()
        exact = [
            (idx, row)
            for idx, row in enumerate(prescription)
            if (row.get("medicine") or row.get("medicine_name") or "").strip().lower() == needle
        ]
        if exact:
            return exact
        return [
            (idx, row)
            for idx, row in enumerate(prescription)
            if needle in (row.get("medicine") or row.get("medicine_name") or "").strip().lower()
        ]

    @staticmethod
    def _extract_provenance(row: dict[str, Any]) -> Optional[ClinicalProvenance]:
        raw = row.get("provenance")
        if not raw:
            return None
        if isinstance(raw, ClinicalProvenance):
            return raw
        try:
            return ClinicalProvenance.model_validate(raw)
        except Exception:
            return None

    @staticmethod
    def _rule_based_fallback(command_text: str) -> GeminiCommandLLMOutput:
        text = (command_text or "").strip()
        lower = text.lower()

        if any(k in lower for k in ("weather", "joke", "open youtube", "play music")):
            return GeminiCommandLLMOutput(
                action=CommandAction.UNSUPPORTED,
                clarification_message="Command is outside supported clinical note corrections.",
            )

        if "duration" in lower:
            m_val = re.search(r"(?:to|for)\s+(.+)$", text, re.IGNORECASE)
            proposed = m_val.group(1).strip(" .") if m_val else None
            m_med = re.search(r"(?:change|update|set)\s+([a-zA-Z0-9\-\s]+?)\s+duration", text, re.IGNORECASE)
            med = m_med.group(1).strip() if m_med else None
            return GeminiCommandLLMOutput(
                action=CommandAction.CHANGE_DURATION,
                medication_name=med,
                proposed_value=proposed,
            )

        if "dosage" in lower or "dose" in lower:
            m_val = re.search(r"(?:to)\s+(.+)$", text, re.IGNORECASE)
            proposed = m_val.group(1).strip(" .") if m_val else None
            m_med = re.search(r"(?:change|update|set)\s+([a-zA-Z0-9\-\s]+?)\s+(?:dosage|dose)", text, re.IGNORECASE)
            med = m_med.group(1).strip() if m_med else None
            return GeminiCommandLLMOutput(
                action=CommandAction.CHANGE_DOSAGE,
                medication_name=med,
                proposed_value=proposed,
            )

        if "frequency" in lower:
            m_val = re.search(r"(?:to)\s+(.+)$", text, re.IGNORECASE)
            proposed = m_val.group(1).strip(" .") if m_val else None
            m_med = re.search(r"(?:change|update|set)\s+([a-zA-Z0-9\-\s]+?)\s+frequency", text, re.IGNORECASE)
            med = m_med.group(1).strip() if m_med else None
            return GeminiCommandLLMOutput(
                action=CommandAction.CHANGE_FREQUENCY,
                medication_name=med,
                proposed_value=proposed,
            )

        if lower.startswith("add "):
            rest = text[4:].strip(" .")
            parts = rest.split()
            med = parts[0] if parts else None
            return GeminiCommandLLMOutput(
                action=CommandAction.ADD_MEDICATION,
                medication_name=med,
            )

        if lower.startswith("remove ") or lower.startswith("delete "):
            med = re.sub(r"^(remove|delete)\s+", "", text, flags=re.IGNORECASE).strip(" .")
            return GeminiCommandLLMOutput(
                action=CommandAction.REMOVE_MEDICATION,
                medication_name=med or None,
            )

        return GeminiCommandLLMOutput(
            action=CommandAction.UNSUPPORTED,
            clarification_message="Could not map spoken command to a supported clinical correction.",
        )

    async def _call_gemini(
        self,
        command_text: str,
        clinical_note: dict[str, Any],
    ) -> GeminiCommandLLMOutput:
        if not self.api_key:
            return self._rule_based_fallback(command_text)

        meds = [
            (r.get("medicine") or r.get("medicine_name") or "").strip()
            for r in (clinical_note.get("prescription") or [])
            if (r.get("medicine") or r.get("medicine_name") or "").strip()
        ]
        vitals = clinical_note.get("vitals") or {}
        prompt = (
            f"Current medications: {', '.join(meds) if meds else 'None'}\n"
            f"Current vitals: BP={vitals.get('bp') or ''}, Pulse={vitals.get('pulse') or ''}, Temp={vitals.get('temperature') or ''}\n"
            f"Current assessment: {clinical_note.get('assessment') or ''}\n"
            f"Doctor voice command: {command_text.strip()}"
        )

        client = genai.Client(
            api_key=self.api_key,
            http_options=types.HttpOptions(timeout=int(settings.PROVIDER_TIMEOUT_SECONDS * 1000)),
        )
        try:
            response = await asyncio.to_thread(
                client.models.generate_content,
                model=self.model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=VOICE_COMMAND_SYSTEM_PROMPT,
                    response_mime_type="application/json",
                    response_schema=GeminiCommandLLMOutput,
                    temperature=0.0,
                ),
            )
        except Exception as exc:
            msg = str(exc).lower()
            if "401" in msg or "403" in msg or "api key" in msg:
                raise ProviderAuthError("Gemini API authentication failed.") from exc
            if "429" in msg or "quota" in msg or "rate" in msg:
                raise ProviderRateLimitError("Gemini API rate limit exceeded.") from exc
            if "timeout" in msg or "timed out" in msg:
                raise ProviderTimeoutError("Gemini voice command interpretation timed out.") from exc
            raise ProviderResponseError("Gemini voice command interpretation failed.") from exc

        raw_text = getattr(response, "text", None)
        if not raw_text:
            raise ProviderResponseError("Gemini returned an empty command interpretation.")
        try:
            return GeminiCommandLLMOutput.model_validate_json(raw_text)
        except Exception as exc:
            raise ProviderResponseError("Gemini returned malformed command output.") from exc

    async def interpret(
        self,
        command_text: str,
        clinical_note: dict[str, Any],
    ) -> PatchCommand:
        cleaned = (command_text or "").strip()
        if not cleaned:
            raise AudioValidationError("Voice correction command text cannot be empty.")

        llm_out = await self._call_gemini(cleaned, clinical_note)
        return self.build_patch_command(cleaned, llm_out, clinical_note)

    @classmethod
    def build_patch_command(
        cls,
        command_text: str,
        llm_out: GeminiCommandLLMOutput,
        clinical_note: dict[str, Any],
    ) -> PatchCommand:
        cmd_id = f"cmd-{uuid.uuid4().hex[:10]}"
        prescription = clinical_note.get("prescription") or []
        vitals = clinical_note.get("vitals") or {}
        action = llm_out.action

        if action == CommandAction.UNSUPPORTED:
            return PatchCommand(
                command_id=cmd_id,
                action=CommandAction.UNSUPPORTED,
                target_entity="unsupported",
                target_field="none",
                source_command_text=command_text,
                interpretation_status=InterpretationStatus.UNSUPPORTED,
                requires_confirmation=True,
                clarification_message=llm_out.clarification_message
                or "Unsupported voice command. Please specify a medication, vital, assessment, follow-up, or diet update.",
            )

        if action in (
            CommandAction.CHANGE_DOSAGE,
            CommandAction.CHANGE_FREQUENCY,
            CommandAction.CHANGE_DURATION,
            CommandAction.REMOVE_MEDICATION,
        ):
            field_map = {
                CommandAction.CHANGE_DOSAGE: "dosage",
                CommandAction.CHANGE_FREQUENCY: "frequency",
                CommandAction.CHANGE_DURATION: "duration",
                CommandAction.REMOVE_MEDICATION: "medication",
            }
            target_field = field_map[action]
            matches = cls._match_medication_rows(llm_out.medication_name, prescription)

            if not llm_out.medication_name or not llm_out.medication_name.strip():
                if len(prescription) == 1:
                    matches = [(0, prescription[0])]
                elif len(prescription) > 1:
                    return PatchCommand(
                        command_id=cmd_id,
                        action=action,
                        target_entity="medication:ambiguous",
                        target_field=target_field,
                        proposed_value=llm_out.proposed_value,
                        source_command_text=command_text,
                        interpretation_status=InterpretationStatus.CLARIFICATION_REQUIRED,
                        requires_confirmation=True,
                        clarification_message="Multiple medications are present. Please specify which medication to modify.",
                    )

            if len(matches) == 0:
                return PatchCommand(
                    command_id=cmd_id,
                    action=action,
                    target_entity=f"medication:{llm_out.medication_name or 'unknown'}",
                    target_field=target_field,
                    proposed_value=llm_out.proposed_value,
                    source_command_text=command_text,
                    interpretation_status=InterpretationStatus.CLARIFICATION_REQUIRED,
                    requires_confirmation=True,
                    clarification_message=f"Could not uniquely match '{llm_out.medication_name or 'medication'}' in the current prescription.",
                )

            if len(matches) > 1:
                names = ", ".join(
                    (r.get("medicine") or r.get("medicine_name") or "Unknown")
                    for _, r in matches
                )
                return PatchCommand(
                    command_id=cmd_id,
                    action=action,
                    target_entity=f"medication:{llm_out.medication_name}",
                    target_field=target_field,
                    proposed_value=llm_out.proposed_value,
                    source_command_text=command_text,
                    interpretation_status=InterpretationStatus.CLARIFICATION_REQUIRED,
                    requires_confirmation=True,
                    clarification_message=f"Ambiguous medication target ({names}). Please specify the exact medicine name.",
                )

            idx, row = matches[0]
            med_label = (row.get("medicine") or row.get("medicine_name") or "").strip()
            provenance = cls._extract_provenance(row)
            current_val = (
                med_label
                if action == CommandAction.REMOVE_MEDICATION
                else (row.get(target_field) or "")
            )

            if action != CommandAction.REMOVE_MEDICATION and (
                not llm_out.proposed_value or not llm_out.proposed_value.strip()
            ):
                return PatchCommand(
                    command_id=cmd_id,
                    action=action,
                    target_entity=f"medication:{med_label}",
                    target_field=target_field,
                    target_index=idx,
                    current_value=current_val,
                    proposed_value=None,
                    source_command_text=command_text,
                    interpretation_status=InterpretationStatus.MISSING_VALUE,
                    requires_confirmation=True,
                    clarification_message=f"Missing proposed {target_field} value for {med_label}.",
                    original_provenance=provenance,
                )

            proposed_val = (
                "Remove medication"
                if action == CommandAction.REMOVE_MEDICATION
                else llm_out.proposed_value.strip()
            )
            return PatchCommand(
                command_id=cmd_id,
                action=action,
                target_entity=f"medication:{med_label}",
                target_field=target_field,
                target_index=idx,
                current_value=current_val,
                proposed_value=proposed_val,
                source_command_text=command_text,
                interpretation_status=InterpretationStatus.READY_FOR_CONFIRMATION,
                requires_confirmation=True,
                original_provenance=provenance,
            )

        if action == CommandAction.ADD_MEDICATION:
            med_name = (llm_out.medication_name or "").strip()
            if not med_name:
                return PatchCommand(
                    command_id=cmd_id,
                    action=action,
                    target_entity="medication:new",
                    target_field="medication",
                    source_command_text=command_text,
                    interpretation_status=InterpretationStatus.MISSING_VALUE,
                    requires_confirmation=True,
                    clarification_message="Medication name is missing from the add-medication command.",
                )
            med_payload = ProposedMedicationPayload(
                medicine_name=med_name,
                dosage=(llm_out.proposed_dosage or "").strip(),
                frequency=(llm_out.proposed_frequency or "").strip(),
                duration=(llm_out.proposed_duration or "").strip(),
            )
            summary_parts = [med_payload.medicine_name]
            if med_payload.dosage:
                summary_parts.append(med_payload.dosage)
            if med_payload.frequency:
                summary_parts.append(med_payload.frequency)
            if med_payload.duration:
                summary_parts.append(med_payload.duration)
            return PatchCommand(
                command_id=cmd_id,
                action=action,
                target_entity=f"medication:{med_name}",
                target_field="medication",
                current_value="Not prescribed",
                proposed_value=" | ".join(summary_parts),
                proposed_medication=med_payload,
                source_command_text=command_text,
                interpretation_status=InterpretationStatus.READY_FOR_CONFIRMATION,
                requires_confirmation=True,
            )

        if action == CommandAction.CORRECT_VITAL:
            vital_field = (llm_out.vital_field or "").strip().lower()
            if vital_field not in ("bp", "pulse", "temperature"):
                return PatchCommand(
                    command_id=cmd_id,
                    action=action,
                    target_entity="vitals:unknown",
                    target_field="vitals",
                    proposed_value=llm_out.proposed_value,
                    source_command_text=command_text,
                    interpretation_status=InterpretationStatus.CLARIFICATION_REQUIRED,
                    requires_confirmation=True,
                    clarification_message="Specify which vital reading to update (bp, pulse, or temperature).",
                )
            if not llm_out.proposed_value or not llm_out.proposed_value.strip():
                return PatchCommand(
                    command_id=cmd_id,
                    action=action,
                    target_entity=f"vitals.{vital_field}",
                    target_field=vital_field,
                    current_value=vitals.get(vital_field) or "",
                    source_command_text=command_text,
                    interpretation_status=InterpretationStatus.MISSING_VALUE,
                    requires_confirmation=True,
                    clarification_message=f"Missing proposed value for {vital_field}.",
                )
            return PatchCommand(
                command_id=cmd_id,
                action=action,
                target_entity=f"vitals.{vital_field}",
                target_field=vital_field,
                current_value=vitals.get(vital_field) or "",
                proposed_value=llm_out.proposed_value.strip(),
                source_command_text=command_text,
                interpretation_status=InterpretationStatus.READY_FOR_CONFIRMATION,
                requires_confirmation=True,
            )

        if action in (
            CommandAction.CORRECT_ASSESSMENT,
            CommandAction.UPDATE_FOLLOW_UP,
            CommandAction.UPDATE_DIET_LIFESTYLE,
        ):
            note_key_map = {
                CommandAction.CORRECT_ASSESSMENT: ("clinical_assessment", "assessment"),
                CommandAction.UPDATE_FOLLOW_UP: ("follow_up_instructions", "followUpInstructions"),
                CommandAction.UPDATE_DIET_LIFESTYLE: (
                    "diet_lifestyle_instructions",
                    "dietLifestyleInstructions",
                ),
            }
            target_field, note_key = note_key_map[action]
            if not llm_out.proposed_value or not llm_out.proposed_value.strip():
                return PatchCommand(
                    command_id=cmd_id,
                    action=action,
                    target_entity=target_field,
                    target_field=target_field,
                    current_value=clinical_note.get(note_key) or "",
                    source_command_text=command_text,
                    interpretation_status=InterpretationStatus.MISSING_VALUE,
                    requires_confirmation=True,
                    clarification_message=f"Missing proposed text for {target_field}.",
                )
            return PatchCommand(
                command_id=cmd_id,
                action=action,
                target_entity=target_field,
                target_field=target_field,
                current_value=clinical_note.get(note_key) or "",
                proposed_value=llm_out.proposed_value.strip(),
                source_command_text=command_text,
                interpretation_status=InterpretationStatus.READY_FOR_CONFIRMATION,
                requires_confirmation=True,
            )

        return PatchCommand(
            command_id=cmd_id,
            action=CommandAction.UNSUPPORTED,
            target_entity="unsupported",
            target_field="none",
            source_command_text=command_text,
            interpretation_status=InterpretationStatus.UNSUPPORTED,
            requires_confirmation=True,
        )


class CorrectionAuditStore:
    """In-memory audit log of clinician-confirmed voice correction events."""

    def __init__(self) -> None:
        self._events: dict[str, list[CorrectionAuditEvent]] = {}

    def record(self, event: CorrectionAuditEvent) -> None:
        self._events.setdefault(event.consultation_id, []).append(event)

    def get_events(self, consultation_id: str) -> list[CorrectionAuditEvent]:
        return list(self._events.get(consultation_id, []))

    def clear(self) -> None:
        self._events.clear()


correction_audit_store = CorrectionAuditStore()


class VoiceCorrectionApplier:
    """Applies clinician-confirmed PatchCommands safely, re-validates, and invalidates prior approval."""

    @staticmethod
    def apply(
        consultation_id: str,
        command: PatchCommand,
        clinical_note: dict[str, Any],
        clinician_confirmed: bool,
    ) -> CorrectionApplyResponse:
        if not clinician_confirmed:
            raise AudioValidationError(
                "Explicit clinician confirmation is required before applying any voice correction."
            )
        if command.interpretation_status != InterpretationStatus.READY_FOR_CONFIRMATION:
            raise AudioValidationError(
                command.clarification_message
                or "Cannot apply an ambiguous, incomplete, or unsupported correction command."
            )

        updated = copy.deepcopy(clinical_note)
        prescription = list(updated.get("prescription") or [])
        vitals = dict(updated.get("vitals") or {})

        if command.action in (
            CommandAction.CHANGE_DOSAGE,
            CommandAction.CHANGE_FREQUENCY,
            CommandAction.CHANGE_DURATION,
        ):
            idx = command.target_index
            if idx is None or idx < 0 or idx >= len(prescription):
                raise AudioValidationError("Target medication row index is out of range.")
            if not command.proposed_value or not command.proposed_value.strip():
                raise AudioValidationError("Proposed medication field value cannot be empty.")
            row = dict(prescription[idx])
            row[command.target_field] = command.proposed_value.strip()
            prescription[idx] = row
            updated["prescription"] = prescription

        elif command.action == CommandAction.REMOVE_MEDICATION:
            idx = command.target_index
            if idx is None or idx < 0 or idx >= len(prescription):
                raise AudioValidationError("Target medication row index is out of range.")
            prescription.pop(idx)
            updated["prescription"] = prescription

        elif command.action == CommandAction.ADD_MEDICATION:
            med = command.proposed_medication
            if not med or not med.medicine_name.strip():
                raise AudioValidationError("Cannot add medication without a medicine name.")
            new_row = {
                "id": f"rx-voice-{uuid.uuid4().hex[:6]}",
                "medicine": med.medicine_name.strip(),
                "dosage": med.dosage.strip(),
                "frequency": med.frequency.strip(),
                "duration": med.duration.strip(),
                "uncertain": not (
                    med.medicine_name.strip()
                    and med.dosage.strip()
                    and med.frequency.strip()
                    and med.duration.strip()
                ),
            }
            prescription.append(new_row)
            updated["prescription"] = prescription

        elif command.action == CommandAction.CORRECT_VITAL:
            if command.target_field not in ("bp", "pulse", "temperature"):
                raise AudioValidationError("Unsupported vital target field.")
            if not command.proposed_value or not command.proposed_value.strip():
                raise AudioValidationError("Proposed vital value cannot be empty.")
            vitals[command.target_field] = command.proposed_value.strip()
            updated["vitals"] = vitals

        elif command.action == CommandAction.CORRECT_ASSESSMENT:
            updated["assessment"] = (command.proposed_value or "").strip()

        elif command.action == CommandAction.UPDATE_FOLLOW_UP:
            updated["followUpInstructions"] = (command.proposed_value or "").strip()

        elif command.action == CommandAction.UPDATE_DIET_LIFESTYLE:
            updated["dietLifestyleInstructions"] = (command.proposed_value or "").strip()

        else:
            raise AudioValidationError("Unsupported correction action.")

        # Re-run deterministic ClinicalValidationEngine on updated prescription & vitals
        extracted_items = [
            ExtractedPrescriptionItem(
                medicine_name=(r.get("medicine") or r.get("medicine_name") or "").strip(),
                dosage=(r.get("dosage") or "").strip(),
                frequency=(r.get("frequency") or "").strip(),
                duration=(r.get("duration") or "").strip(),
                confidence_status="NEEDS_REVIEW" if r.get("uncertain") else "VERIFIED",
                explicitly_spoken=True,
            )
            for r in (updated.get("prescription") or [])
        ]
        validation = ClinicalValidationEngine.validate(
            GeminiClinicalExtraction(
                vitals_detected=VitalsDetected(
                    bp=vitals.get("bp"),
                    pulse=vitals.get("pulse"),
                    temperature=vitals.get("temperature"),
                ),
                prescription=extracted_items,
            )
        )

        # Sync uncertain flag on updated prescription rows from validation
        for idx, val_item in enumerate(validation.prescription):
            if idx < len(updated.get("prescription") or []):
                updated["prescription"][idx]["uncertain"] = (
                    val_item.validation_status.value != "VERIFIED"
                )

        # Invalidate any prior server-side approval
        approval_store.invalidate(consultation_id)

        event = CorrectionAuditEvent(
            command_id=command.command_id,
            consultation_id=consultation_id.strip(),
            action=command.action,
            target_entity=command.target_entity,
            target_field=command.target_field,
            current_value=command.current_value,
            proposed_value=command.proposed_value,
            source_command_text=command.source_command_text,
            confirmed_by="DOCTOR",
            confirmed_at=datetime.now(timezone.utc).isoformat(),
        )
        correction_audit_store.record(event)

        return CorrectionApplyResponse(
            consultation_id=consultation_id.strip(),
            applied=True,
            updated_clinical_note=updated,
            prescription_validation=validation.prescription,
            validation_status=validation.validation_status,
            low_confidence_fields=validation.low_confidence_fields,
            missing_fields=validation.missing_fields,
            clarification_required=validation.clarification_required,
            approval_invalidated=True,
            audit_event=event,
        )
