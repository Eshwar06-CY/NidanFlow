import pytest

from schemas.consultation import GeminiClinicalExtraction
from schemas.prescription import (
    ExtractedPrescriptionItem,
    ValidationStatus,
    VitalsDetected,
)
from services.clinical.validator import ClinicalValidationEngine


def _verified_item(**overrides):
    base = dict(
        medicine_name="Demo-Paracetamol",
        dosage="500 mg",
        frequency="Twice daily",
        duration="3 days",
        route="Oral",
        source_evidence="Take 500 mg twice daily for 3 days",
        confidence_status="VERIFIED",
        explicitly_spoken=True,
    )
    base.update(overrides)
    return ExtractedPrescriptionItem(**base)


def test_verified_extraction_passes_validation():
    extraction = GeminiClinicalExtraction(
        chief_complaint="Fever for 2 days",
        symptom_duration="2 days",
        vitals_detected=VitalsDetected(bp="120/80 mmHg", pulse="82 bpm", temperature="101°F"),
        clinical_assessment="Acute febrile illness",
        prescription=[_verified_item()],
    )
    result = ClinicalValidationEngine.validate(extraction)
    assert result.validation_status == ValidationStatus.VERIFIED
    assert result.clarification_required is False
    assert result.missing_fields == []
    assert result.low_confidence_fields == []


@pytest.mark.parametrize(
    "field_to_clear",
    ["medicine_name", "dosage", "frequency", "duration"],
)
def test_missing_critical_prescription_fields_block_approval(field_to_clear):
    item = _verified_item(**{field_to_clear: ""})
    extraction = GeminiClinicalExtraction(prescription=[item])
    result = ClinicalValidationEngine.validate(extraction)
    assert result.validation_status == ValidationStatus.MISSING
    assert result.clarification_required is True
    assert f"prescription[0].{field_to_clear}" in result.missing_fields


def test_ambiguous_numerical_values_and_noisy_opd_trigger_needs_review():
    item = _verified_item(duration="5 or 7 days?", confidence_status="NEEDS_REVIEW")
    extraction = GeminiClinicalExtraction(
        vitals_detected=VitalsDetected(bp="130/85?", pulse="82 bpm"),
        prescription=[item],
    )
    result = ClinicalValidationEngine.validate(extraction)
    assert result.validation_status == ValidationStatus.NEEDS_REVIEW
    assert result.clarification_required is True
    assert "prescription[0].duration" in result.low_confidence_fields
    assert "vitals.bp" in result.low_confidence_fields


def test_conflicting_medication_instructions_flagged():
    item = _verified_item(frequency="Once daily before meals and twice daily after meals")
    extraction = GeminiClinicalExtraction(prescription=[item])
    result = ClinicalValidationEngine.validate(extraction)
    assert result.validation_status == ValidationStatus.NEEDS_REVIEW
    assert result.clarification_required is True
    assert "prescription[0].frequency" in result.low_confidence_fields


def test_doctor_correction_resolves_missing_duration():
    missing_item = _verified_item(duration=None)
    extraction = GeminiClinicalExtraction(prescription=[missing_item])
    blocked = ClinicalValidationEngine.validate(extraction)
    assert blocked.validation_status == ValidationStatus.MISSING

    corrected_item = _verified_item(duration="5 days")
    corrected_extraction = GeminiClinicalExtraction(prescription=[corrected_item])
    resolved = ClinicalValidationEngine.validate(corrected_extraction)
    assert resolved.validation_status == ValidationStatus.VERIFIED
    assert resolved.clarification_required is False


def test_empty_prescription_preserves_non_prescription_missing_fields():
    extraction = GeminiClinicalExtraction(
        chief_complaint="Stomach pain",
        prescription=[],
        missing_fields=["vitals", "symptom_duration"],
        clarification_required=True,
    )
    result = ClinicalValidationEngine.validate(extraction)
    assert result.prescription == []
    assert result.validation_status == ValidationStatus.MISSING
    assert result.missing_fields == ["vitals", "symptom_duration"]
    assert result.clarification_required is True
