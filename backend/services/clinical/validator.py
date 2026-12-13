import re
from dataclasses import dataclass, field
from typing import Optional

from schemas.consultation import GeminiClinicalExtraction
from schemas.prescription import (
    ExtractedPrescriptionItem,
    PrescriptionIntent,
    ValidatedPrescriptionItem,
    ValidationStatus,
    VitalsDetected,
)
from schemas.speaker import AttributionStatus, RoleAttributedSegment, SpeakerRole

AMBIGUITY_MARKERS = (
    "?",
    "unclear",
    "inaudible",
    "unknown",
    "maybe",
    "approx",
    "uncertain",
    "verify",
    "[",
)

CONFLICTING_FREQ_PAIRS = (
    ("once daily", "twice daily"),
    ("once daily", "three times"),
    ("od", "bd"),
    ("od", "tds"),
    ("bd", "tds"),
    ("before meals", "after meals"),
    ("before food", "after food"),
)


@dataclass
class DeterministicValidationResult:
    prescription: list[ValidatedPrescriptionItem]
    validation_status: ValidationStatus
    low_confidence_fields: list[str]
    missing_fields: list[str]
    clarification_required: bool
    prescription_intent: PrescriptionIntent = PrescriptionIntent.NOT_YET_DOCUMENTED
    historical_medications: list[str] = field(default_factory=list)
    caregiver_context: list[str] = field(default_factory=list)
    unassigned_clinical_flags: list[str] = field(default_factory=list)


class ClinicalValidationEngine:
    """Deterministic clinical safety validator independent of LLM confidence scores."""

    @staticmethod
    def _has_ambiguity(value: str | None) -> bool:
        if not value:
            return False
        lowered = value.strip().lower()
        if any(marker in lowered for marker in AMBIGUITY_MARKERS):
            return True
        # Detect ambiguous numeric ranges like "5 or 7" or "2/3 days"
        if re.search(r"\b\d+\s+(or|/)\s+\d+\b", lowered):
            return True
        return False

    @staticmethod
    def _has_conflicting_instructions(frequency: str | None, duration: str | None) -> bool:
        combined = f"{frequency or ''} {duration or ''}".strip().lower()
        if not combined:
            return False
        for first, second in CONFLICTING_FREQ_PAIRS:
            if first in combined and second in combined:
                return True
        return False

    @classmethod
    def validate_vitals(cls, vitals: VitalsDetected) -> list[str]:
        uncertain_vitals: list[str] = []
        for field_name in ("bp", "pulse", "temperature"):
            value = getattr(vitals, field_name, None)
            if cls._has_ambiguity(value):
                uncertain_vitals.append(f"vitals.{field_name}")
        return uncertain_vitals

    @classmethod
    def validate_prescription_item(
        cls,
        item: ExtractedPrescriptionItem,
        index: int,
    ) -> tuple[ValidatedPrescriptionItem, list[str], list[str]]:
        missing: list[str] = []
        needs_review: list[str] = []
        reasons: list[str] = []
        prefix = f"prescription[{index}]"

        if not item.medicine_name or not item.medicine_name.strip():
            missing.append(f"{prefix}.medicine_name")
            reasons.append("Missing medicine name.")
        elif cls._has_ambiguity(item.medicine_name) or len(item.medicine_name.strip()) < 2:
            needs_review.append(f"{prefix}.medicine_name")
            reasons.append("Ambiguous medicine name requires verification.")

        if not item.dosage or not item.dosage.strip():
            missing.append(f"{prefix}.dosage")
            reasons.append("Missing dosage.")
        elif cls._has_ambiguity(item.dosage):
            needs_review.append(f"{prefix}.dosage")
            reasons.append("Ambiguous dosage value.")

        if not item.frequency or not item.frequency.strip():
            missing.append(f"{prefix}.frequency")
            reasons.append("Missing frequency.")
        elif cls._has_ambiguity(item.frequency):
            needs_review.append(f"{prefix}.frequency")
            reasons.append("Ambiguous frequency instruction.")

        if not item.duration or not item.duration.strip():
            missing.append(f"{prefix}.duration")
            reasons.append("Missing medication duration.")
        elif cls._has_ambiguity(item.duration):
            needs_review.append(f"{prefix}.duration")
            reasons.append("Uncertain medication duration.")

        if cls._has_conflicting_instructions(item.frequency, item.duration):
            needs_review.append(f"{prefix}.frequency")
            reasons.append("Conflicting medication instructions detected.")

        if not item.explicitly_spoken or (item.confidence_status or "").upper() != "VERIFIED":
            if f"{prefix}.medicine_name" not in missing and f"{prefix}.medicine_name" not in needs_review:
                needs_review.append(f"{prefix}.verification")
                reasons.append("Clinician verification required for extracted medication.")

        if missing:
            status = ValidationStatus.MISSING
        elif needs_review:
            status = ValidationStatus.NEEDS_REVIEW
        else:
            status = ValidationStatus.VERIFIED

        validated = ValidatedPrescriptionItem(
            **item.model_dump(),
            validation_status=status,
            validation_reasons=reasons,
        )
        return validated, missing, needs_review

    @classmethod
    def _resolve_item_role(
        cls,
        item: ExtractedPrescriptionItem,
        seg_by_id: dict[str, RoleAttributedSegment],
    ) -> Optional[SpeakerRole]:
        if item.provenance and item.provenance.source_segment_ids and seg_by_id:
            roles = {
                seg_by_id[sid].assigned_role
                for sid in item.provenance.source_segment_ids
                if sid in seg_by_id
            }
            if SpeakerRole.DOCTOR in roles:
                return SpeakerRole.DOCTOR
            if roles:
                return next(iter(roles))
        if item.provenance and item.provenance.source_role:
            return item.provenance.source_role
        return item.source_role

    @classmethod
    def _resolve_prescription_intent(
        cls,
        extraction: GeminiClinicalExtraction,
        validated_rx: list[ValidatedPrescriptionItem],
        seg_by_id: dict[str, RoleAttributedSegment],
        enforce_speaker_roles: bool,
    ) -> PrescriptionIntent:
        """Deterministically classify prescription intent using only doctor-attributed evidence."""
        if validated_rx:
            return PrescriptionIntent.PRESCRIBED

        if enforce_speaker_roles:
            has_doctor_speech = any(
                seg.assigned_role == SpeakerRole.DOCTOR for seg in seg_by_id.values()
            )
            if not has_doctor_speech:
                return PrescriptionIntent.NOT_YET_DOCUMENTED

        if extraction.prescription_intent != PrescriptionIntent.NO_MEDICATION_PRESCRIBED:
            return PrescriptionIntent.NOT_YET_DOCUMENTED

        prov = extraction.no_medication_decision_provenance
        evidence = (
            extraction.no_medication_decision_evidence
            or (prov.excerpt if prov else None)
            or ""
        ).strip()
        if not evidence or prov is None:
            return PrescriptionIntent.NOT_YET_DOCUMENTED

        if enforce_speaker_roles:
            if prov.source_segment_ids:
                cited_roles = {
                    seg_by_id[sid].assigned_role
                    for sid in prov.source_segment_ids
                    if sid in seg_by_id
                }
                if SpeakerRole.DOCTOR not in cited_roles:
                    return PrescriptionIntent.NOT_YET_DOCUMENTED
            elif prov.source_role != SpeakerRole.DOCTOR:
                return PrescriptionIntent.NOT_YET_DOCUMENTED
        elif prov.source_role != SpeakerRole.DOCTOR:
            return PrescriptionIntent.NOT_YET_DOCUMENTED

        return PrescriptionIntent.NO_MEDICATION_PRESCRIBED

    @classmethod
    def validate(
        cls,
        extraction: GeminiClinicalExtraction,
        role_attributed_segments: Optional[list[RoleAttributedSegment]] = None,
    ) -> DeterministicValidationResult:
        missing_fields = list(dict.fromkeys(extraction.missing_fields))
        low_confidence_fields = list(dict.fromkeys(extraction.low_confidence_fields))
        historical_medications = list(dict.fromkeys(extraction.historical_medications))
        caregiver_context = list(dict.fromkeys(extraction.caregiver_context))
        unassigned_flags = list(dict.fromkeys(extraction.unassigned_clinical_flags))

        seg_by_id = {
            s.segment_id: s for s in (role_attributed_segments or [])
        }
        enforce_speaker_roles = bool(role_attributed_segments)

        # Ensure primary vitals reflect ONLY doctor-measured vitals when speaker roles are enforced.
        # Patient-reported, caregiver-reported, and unknown-source vitals must never populate
        # primary doctor-measured vital fields without independent clinician confirmation.
        if enforce_speaker_roles:
            doc_bp = next(
                (v.bp for v in reversed(extraction.vitals_detected.doctor_measured) if v.bp),
                None,
            )
            doc_pulse = next(
                (v.pulse for v in reversed(extraction.vitals_detected.doctor_measured) if v.pulse),
                None,
            )
            doc_temp = next(
                (
                    v.temperature
                    for v in reversed(extraction.vitals_detected.doctor_measured)
                    if v.temperature
                ),
                None,
            )
            extraction.vitals_detected.bp = doc_bp
            extraction.vitals_detected.pulse = doc_pulse
            extraction.vitals_detected.temperature = doc_temp
        elif extraction.vitals_detected.doctor_measured:
            doc_v = extraction.vitals_detected.doctor_measured[-1]
            if doc_v.bp and not extraction.vitals_detected.bp:
                extraction.vitals_detected.bp = doc_v.bp
            if doc_v.pulse and not extraction.vitals_detected.pulse:
                extraction.vitals_detected.pulse = doc_v.pulse
            if doc_v.temperature and not extraction.vitals_detected.temperature:
                extraction.vitals_detected.temperature = doc_v.temperature

        if extraction.vitals_detected.unknown_source:
            low_confidence_fields.append("vitals.unknown_source")
            unassigned_flags.append(
                "Vital measurement from UNKNOWN speaker requires clinician verification."
            )

        if enforce_speaker_roles and any(
            s.assigned_role == SpeakerRole.UNKNOWN for s in seg_by_id.values()
        ):
            if not unassigned_flags:
                unassigned_flags.append(
                    "Speaker attribution unresolved: one or more transcript segments are assigned to UNKNOWN and require clinician verification."
                )
            low_confidence_fields.append("speaker_attribution")

        validated_rx: list[ValidatedPrescriptionItem] = []
        rx_idx = 0
        for item in extraction.prescription:
            resolved_role = cls._resolve_item_role(item, seg_by_id)
            med_desc = " ".join(
                part
                for part in (item.medicine_name, item.dosage, item.frequency, item.duration)
                if part and part.strip()
            ).strip() or "Unnamed medication"

            if resolved_role == SpeakerRole.PATIENT:
                historical_medications.append(f"{med_desc} (Patient-mentioned)")
                continue
            if resolved_role in (SpeakerRole.CAREGIVER, SpeakerRole.ATTENDANT):
                label = "Attendant" if resolved_role == SpeakerRole.ATTENDANT else "Caregiver"
                caregiver_context.append(f"{label}-mentioned medication: {med_desc}")
                continue
            if enforce_speaker_roles and resolved_role != SpeakerRole.DOCTOR:
                unassigned_flags.append(
                    f"Unassigned medication instruction requires clinician verification: {med_desc}"
                )
                low_confidence_fields.append(f"prescription[{rx_idx}].speaker_attribution")
                continue

            if resolved_role == SpeakerRole.DOCTOR and item.provenance:
                item.provenance.source_role = SpeakerRole.DOCTOR
                item.provenance.attribution_status = AttributionStatus.CONFIRMED
            if resolved_role is not None:
                item.source_role = resolved_role

            validated_item, item_missing, item_review = cls.validate_prescription_item(item, rx_idx)
            validated_rx.append(validated_item)
            missing_fields.extend(item_missing)
            low_confidence_fields.extend(item_review)
            rx_idx += 1

        uncertain_vitals = cls.validate_vitals(extraction.vitals_detected)
        low_confidence_fields.extend(uncertain_vitals)

        # Deduplicate while preserving order
        missing_fields = list(dict.fromkeys(missing_fields))
        low_confidence_fields = list(dict.fromkeys(low_confidence_fields))
        historical_medications = list(dict.fromkeys(historical_medications))
        caregiver_context = list(dict.fromkeys(caregiver_context))
        unassigned_flags = list(dict.fromkeys(unassigned_flags))

        if missing_fields or any(r.validation_status == ValidationStatus.MISSING for r in validated_rx):
            overall_status = ValidationStatus.MISSING
        elif (
            low_confidence_fields
            or unassigned_flags
            or extraction.clarification_required
            or any(r.validation_status == ValidationStatus.NEEDS_REVIEW for r in validated_rx)
        ):
            overall_status = ValidationStatus.NEEDS_REVIEW
        else:
            overall_status = ValidationStatus.VERIFIED

        clarification_required = overall_status != ValidationStatus.VERIFIED
        prescription_intent = cls._resolve_prescription_intent(
            extraction=extraction,
            validated_rx=validated_rx,
            seg_by_id=seg_by_id,
            enforce_speaker_roles=enforce_speaker_roles,
        )

        return DeterministicValidationResult(
            prescription=validated_rx,
            validation_status=overall_status,
            low_confidence_fields=low_confidence_fields,
            missing_fields=missing_fields,
            clarification_required=clarification_required,
            prescription_intent=prescription_intent,
            historical_medications=historical_medications,
            caregiver_context=caregiver_context,
            unassigned_clinical_flags=unassigned_flags,
        )
