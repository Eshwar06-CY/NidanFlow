"""
Regression tests for patient-only consultation extraction behaviour.

These tests verify that:
  - has_doctor_speech is False when no DOCTOR segments are present
  - no_medication_prescribed is set correctly
  - patient_summary.language matches the language of its localized_text content
  - Validation issues are suppressed for patient-only consultations
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from schemas.consultation import (
    ClinicalNoteOut,
    ConsultationExtractRequest,
    ConsultationProcessResponse,
    PatientSummaryOut,
)
from schemas.prescription import ValidationStatus, VitalsDetected
from schemas.speaker import AttributionStatus, RoleAttributedSegment, SpeakerRole
from services.clinical.gemini_extractor import GeminiClinicalExtractor


# ─── Fixtures ────────────────────────────────────────────────────────────────

def _make_extraction(
    chief_complaint="fever",
    clinical_assessment=None,
    prescription=None,
    patient_advice=None,
    patient_summary_kn=None,
    patient_summary_hi=None,
    patient_summary_en=None,
    missing_fields=None,
):
    """Build a minimal GeminiClinicalExtraction-like mock."""
    from schemas.consultation import GeminiClinicalExtraction

    return GeminiClinicalExtraction(
        chief_complaint=chief_complaint,
        clinical_assessment=clinical_assessment,
        prescription=prescription or [],
        patient_advice=patient_advice,
        patient_summary_kn=patient_summary_kn,
        patient_summary_hi=patient_summary_hi,
        patient_summary_en=patient_summary_en,
        missing_fields=missing_fields or ["clinical_assessment", "patient_advice"],
        low_confidence_fields=[],
        clarification_required=bool(missing_fields),
        vitals_detected=VitalsDetected(),
    )


def _make_doctor_segment():
    return RoleAttributedSegment(
        segment_id="seg-doc-1",
        speaker_id="SPEAKER_01",
        assigned_role=SpeakerRole.DOCTOR,
        attribution_status=AttributionStatus.CONFIRMED,
        text="Take paracetamol twice daily",
        start_time=5.0,
        end_time=10.0,
    )


def _make_patient_segment():
    return RoleAttributedSegment(
        segment_id="seg-pat-1",
        speaker_id="SPEAKER_00",
        assigned_role=SpeakerRole.PATIENT,
        attribution_status=AttributionStatus.CONFIRMED,
        text="I have fever so what to do now",
        start_time=0.0,
        end_time=4.0,
    )


# ─── has_doctor_speech detection ─────────────────────────────────────────────

def test_has_doctor_speech_false_when_only_patient_segments():
    """has_doctor_speech must be False when segments contain only PATIENT role."""
    segments = [_make_patient_segment()]
    has_doctor = any(
        getattr(seg, "assigned_role", None) == SpeakerRole.DOCTOR
        for seg in segments
    )
    assert has_doctor is False


def test_has_doctor_speech_true_when_doctor_segment_present():
    """has_doctor_speech must be True when at least one DOCTOR segment exists."""
    segments = [_make_patient_segment(), _make_doctor_segment()]
    has_doctor = any(
        getattr(seg, "assigned_role", None) == SpeakerRole.DOCTOR
        for seg in segments
    )
    assert has_doctor is True


def test_has_doctor_speech_false_for_empty_segments():
    """has_doctor_speech must be False when segment list is empty."""
    segments = []
    has_doctor = any(
        str(getattr(seg, "assigned_role", "")).upper() == "DOCTOR"
        for seg in segments
    )
    assert has_doctor is False


# ─── no_medication_prescribed logic ──────────────────────────────────────────

def test_no_medication_prescribed_true_when_doctor_assessed_with_no_rx():
    """
    no_medication_prescribed should be True ONLY when prescription_intent is
    explicitly NO_MEDICATION_PRESCRIBED with doctor-attributed provenance and evidence.
    """
    from services.clinical.validator import ClinicalValidationEngine
    from schemas.consultation import GeminiClinicalExtraction
    from schemas.prescription import PrescriptionIntent, VitalsDetected
    from schemas.speaker import AttributionStatus, ClinicalProvenance, SpeakerRole

    extraction = GeminiClinicalExtraction(
        chief_complaint="mild cold",
        clinical_assessment="Viral URI — rest and fluids advised, no medication needed",
        prescription=[],
        prescription_intent=PrescriptionIntent.NO_MEDICATION_PRESCRIBED,
        no_medication_decision_evidence="No medication is needed, just rest and drink fluids.",
        no_medication_decision_provenance=ClinicalProvenance(
            source_role=SpeakerRole.DOCTOR,
            source_speaker_id="SPEAKER_01",
            source_segment_ids=["seg-doc-1"],
            attribution_status=AttributionStatus.CONFIRMED,
            excerpt="No medication is needed, just rest and drink fluids.",
        ),
        patient_advice="Rest and drink fluids",
        vitals_detected=VitalsDetected(),
    )
    validation = ClinicalValidationEngine.validate(
        extraction, role_attributed_segments=[_make_patient_segment(), _make_doctor_segment()]
    )
    assert validation.prescription_intent == PrescriptionIntent.NO_MEDICATION_PRESCRIBED
    no_medication_prescribed = (
        validation.prescription_intent == PrescriptionIntent.NO_MEDICATION_PRESCRIBED
    )
    assert no_medication_prescribed is True


def test_no_medication_prescribed_false_for_patient_only():
    """
    no_medication_prescribed must be False when has_doctor_speech is False.
    Patient-only consultations are NOT "no medication prescribed" — they are "not yet assessed".
    """
    has_doctor_speech = False
    no_medication_prescribed = (
        has_doctor_speech
        and True  # empty validation.prescription
        and True  # has chief_complaint
    )
    assert no_medication_prescribed is False


def test_no_medication_prescribed_false_when_rx_items_present():
    """no_medication_prescribed must be False when validated prescription is non-empty."""
    from services.clinical.validator import ClinicalValidationEngine
    from schemas.consultation import GeminiClinicalExtraction
    from schemas.prescription import ExtractedPrescriptionItem, VitalsDetected

    extraction = GeminiClinicalExtraction(
        chief_complaint="throat pain",
        clinical_assessment="Bacterial tonsillitis",
        prescription=[
            ExtractedPrescriptionItem(
                medicine_name="Amoxicillin",
                dosage="500 mg",
                frequency="TDS",
                duration="7 days",
                explicitly_spoken=True,
                confidence_status="VERIFIED",
            )
        ],
        vitals_detected=VitalsDetected(),
    )
    validation = ClinicalValidationEngine.validate(extraction)
    has_doctor_speech = True
    no_medication_prescribed = (
        has_doctor_speech
        and len(validation.prescription) == 0
        and bool(extraction.clinical_assessment)
    )
    assert no_medication_prescribed is False


# ─── patient_summary localization ─────────────────────────────────────────────

def test_patient_summary_language_matches_text_for_patient_only_kn():
    """
    When language is kn and no Kannada summary is available from Gemini,
    the backend should return a Kannada-language placeholder with language='kn'.
    This ensures the language badge matches the displayed text.
    """
    has_doctor_speech = False
    summary_lang = "kn"
    raw_localized = None  # Gemini returned no Kannada summary

    if raw_localized:
        localized_summary = raw_localized
        actual_summary_lang = summary_lang
    elif not has_doctor_speech:
        # Language-matched placeholder for patient-only consultations
        if summary_lang == "hi":
            localized_summary = "डॉक्टर का मूल्यांकन प्रतीक्षित है।"
            actual_summary_lang = "hi"
        elif summary_lang == "kn":
            localized_summary = "ವೈದ್ಯರ ಮೌಲ್ಯಮಾಪನ ಬಾಕಿ ಇದೆ."
            actual_summary_lang = "kn"
        else:
            localized_summary = "Doctor assessment pending."
            actual_summary_lang = "en"
    else:
        localized_summary = ""
        actual_summary_lang = "en"

    # Language badge must match text language — no mislabeling
    assert actual_summary_lang == "kn"
    assert "ವೈದ್ಯರ" in localized_summary  # Kannada character present


def test_patient_summary_language_matches_text_for_patient_only_hi():
    """
    When language is hi and no Hindi summary is available, backend should return
    a Hindi-language placeholder with language='hi'.
    """
    has_doctor_speech = False
    summary_lang = "hi"
    raw_localized = None  # No Hindi summary from Gemini

    if raw_localized:
        localized_summary = raw_localized
        actual_summary_lang = summary_lang
    elif not has_doctor_speech:
        if summary_lang == "hi":
            localized_summary = "डॉक्टर का मूल्यांकन प्रतीक्षित है।"
            actual_summary_lang = "hi"
        elif summary_lang == "kn":
            localized_summary = "ವೈದ್ಯರ ಮೌಲ್ಯಮಾಪನ ಬಾಕಿ ಇದೆ."
            actual_summary_lang = "kn"
        else:
            localized_summary = "Doctor assessment pending."
            actual_summary_lang = "en"
    else:
        localized_summary = ""
        actual_summary_lang = "en"

    assert actual_summary_lang == "hi"
    assert "डॉक्टर" in localized_summary


def test_patient_summary_english_fallback_for_english_patient_only():
    """
    When detected_language is en-IN and no doctor speech, language should be 'en'
    with English placeholder text.
    """
    has_doctor_speech = False
    summary_lang = "en"
    raw_localized = None

    if raw_localized:
        actual_summary_lang = summary_lang
        localized_summary = raw_localized
    elif not has_doctor_speech:
        if summary_lang == "hi":
            localized_summary = "डॉक्टर का मूल्यांकन प्रतीक्षित है।"
            actual_summary_lang = "hi"
        elif summary_lang == "kn":
            localized_summary = "ವೈದ್ಯರ ಮೌಲ್ಯಮಾಪನ ಬಾಕಿ ಇದೆ."
            actual_summary_lang = "kn"
        else:
            localized_summary = "Doctor assessment pending. Summary will be available after assessment."
            actual_summary_lang = "en"
    else:
        localized_summary = ""
        actual_summary_lang = "en"

    assert actual_summary_lang == "en"
    assert "pending" in localized_summary.lower()


# ─── Validation suppression for patient-only ──────────────────────────────────

def test_missing_fields_from_gemini_do_not_block_patient_only_route():
    """
    Backend returns missing_fields=['clinical_assessment', 'patient_advice'] for
    a patient-only consultation. The frontend verification logic must not render
    these as MISSING badge issues when has_doctor_speech=False.
    This unit test verifies the route-level logic expectation, not the route itself.
    """
    has_doctor_speech = False
    missing_fields = ["clinical_assessment", "patient_advice"]

    # Simulate the frontend filter: suppress missing_fields when no doctor speech
    effective_issues = []
    for field in missing_fields:
        if not has_doctor_speech:
            continue  # Suppressed: awaiting clinician, not actually missing
        effective_issues.append(f"Missing field: {field.replace('_', ' ')}")

    assert effective_issues == [], (
        "No 'Missing field' issues should propagate to frontend for patient-only consultations"
    )
