"""
Regression tests for explicit PrescriptionIntent classification:
  1. Patient-only fever consultation -> NOT_YET_DOCUMENTED
  2. Doctor assessment with no prescription and no explicit decision -> NOT_YET_DOCUMENTED
  3. Doctor explicitly stating no medication is prescribed -> NO_MEDICATION_PRESCRIBED
  4. Doctor prescribing medication -> PRESCRIBED
  5. Patient mentioning medication without a doctor prescription -> NOT_YET_DOCUMENTED (kept in historical_medications)
  6. Doctor rejecting a previously mentioned patient medication -> excluded from prescription; intent matches explicit decision
  7. Unknown-speaker medication statement -> flagged in unassigned_clinical_flags; NOT_YET_DOCUMENTED
"""

from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from main import app
from schemas.consultation import GeminiClinicalExtraction
from schemas.prescription import (
    ExtractedPrescriptionItem,
    PrescriptionIntent,
    ValidationStatus,
    VitalsDetected,
)
from schemas.speaker import (
    AttributionStatus,
    ClinicalProvenance,
    RoleAttributedSegment,
    SpeakerRole,
)
from services.clinical.consent_store import consent_store
from services.clinical.validator import ClinicalValidationEngine

client = TestClient(app)


def _seg(seg_id: str, speaker_id: str, role: SpeakerRole, text: str) -> RoleAttributedSegment:
    return RoleAttributedSegment(
        segment_id=seg_id,
        speaker_id=speaker_id,
        assigned_role=role,
        attribution_status=(
            AttributionStatus.UNASSIGNED
            if role == SpeakerRole.UNKNOWN
            else AttributionStatus.CONFIRMED
        ),
        text=text,
        start_time=0.0,
        end_time=4.0,
    )


def _record_consent(cid: str) -> str:
    resp = client.post(
        "/api/consultations/consent",
        json={
            "consultation_id": cid,
            "recording_accepted": True,
            "caregiver_sharing_accepted": False,
            "consent_version": "1.0.0",
        },
    )
    assert resp.status_code == 200
    return resp.json()["consent_token"]


# ── 1. Patient-only fever consultation ────────────────────────────────────────

def test_1_patient_only_fever_consultation_is_not_yet_documented():
    consent_store.clear()
    cid = "intent-patient-only"
    token = _record_consent(cid)

    segments = [
        _seg("seg-1", "SPEAKER_00", SpeakerRole.PATIENT, "I have fever, so what to do now?")
    ]
    mock_extraction = GeminiClinicalExtraction(
        chief_complaint="fever",
        clinical_assessment=None,
        prescription=[],
        prescription_intent=PrescriptionIntent.NO_MEDICATION_PRESCRIBED,  # even if LLM guesses wrong
        no_medication_decision_evidence="No medication prescribed",
        no_medication_decision_provenance=ClinicalProvenance(
            source_role=SpeakerRole.PATIENT,
            source_speaker_id="SPEAKER_00",
            source_segment_ids=["seg-1"],
            attribution_status=AttributionStatus.CONFIRMED,
            excerpt="I have fever",
        ),
        vitals_detected=VitalsDetected(),
    )

    with patch("routes.consultation.GeminiClinicalExtractor") as mock_cls:
        mock_cls.return_value.extract = AsyncMock(return_value=mock_extraction)
        resp = client.post(
            "/api/consultations/extract",
            json={
                "consultation_id": cid,
                "consent_token": token,
                "transcript": "I have fever, so what to do now?",
                "detected_language": "en-IN",
                "role_attributed_segments": [s.model_dump() for s in segments],
            },
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["has_doctor_speech"] is False
    assert body["prescription_intent"] == PrescriptionIntent.NOT_YET_DOCUMENTED.value
    assert body["no_medication_prescribed"] is False


# ── 2. Doctor assessment with no prescription and no explicit decision ────────

def test_2_doctor_assessment_without_explicit_no_med_decision_is_not_yet_documented():
    consent_store.clear()
    cid = "intent-doc-no-decision"
    token = _record_consent(cid)

    segments = [
        _seg("seg-1", "SPEAKER_00", SpeakerRole.PATIENT, "I have mild headache since morning."),
        _seg("seg-2", "SPEAKER_01", SpeakerRole.DOCTOR, "It looks like tension headache. Drink water and rest."),
    ]
    mock_extraction = GeminiClinicalExtraction(
        chief_complaint="Mild headache",
        clinical_assessment="Tension headache",
        patient_advice="Drink water and rest.",
        prescription=[],
        # Even if LLM sets NO_MEDICATION_PRESCRIBED without explicit evidence/provenance,
        # deterministic validation must reject it!
        prescription_intent=PrescriptionIntent.NO_MEDICATION_PRESCRIBED,
        no_medication_decision_evidence=None,
        no_medication_decision_provenance=None,
        vitals_detected=VitalsDetected(),
    )

    with patch("routes.consultation.GeminiClinicalExtractor") as mock_cls:
        mock_cls.return_value.extract = AsyncMock(return_value=mock_extraction)
        resp = client.post(
            "/api/consultations/extract",
            json={
                "consultation_id": cid,
                "consent_token": token,
                "transcript": "I have mild headache. Drink water and rest.",
                "detected_language": "en-IN",
                "role_attributed_segments": [s.model_dump() for s in segments],
            },
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["has_doctor_speech"] is True
    assert body["prescription_intent"] == PrescriptionIntent.NOT_YET_DOCUMENTED.value
    assert body["no_medication_prescribed"] is False


# ── 3. Doctor explicitly stating no medication is prescribed ──────────────────

def test_3_doctor_explicit_no_medication_decision_sets_no_medication_prescribed():
    segments = [
        _seg("seg-1", "SPEAKER_00", SpeakerRole.PATIENT, "I have a mild cold."),
        _seg(
            "seg-2",
            "SPEAKER_01",
            SpeakerRole.DOCTOR,
            "It is a mild viral cold. No medication is needed, just steam inhalation and warm fluids.",
        ),
    ]
    extraction = GeminiClinicalExtraction(
        chief_complaint="Mild cold",
        clinical_assessment="Mild viral upper respiratory infection",
        patient_advice="Steam inhalation and warm fluids.",
        prescription=[],
        prescription_intent=PrescriptionIntent.NO_MEDICATION_PRESCRIBED,
        no_medication_decision_evidence="No medication is needed",
        no_medication_decision_provenance=ClinicalProvenance(
            source_role=SpeakerRole.DOCTOR,
            source_speaker_id="SPEAKER_01",
            source_segment_ids=["seg-2"],
            attribution_status=AttributionStatus.CONFIRMED,
            excerpt="No medication is needed",
        ),
        vitals_detected=VitalsDetected(),
    )

    result = ClinicalValidationEngine.validate(extraction, role_attributed_segments=segments)
    assert result.prescription_intent == PrescriptionIntent.NO_MEDICATION_PRESCRIBED
    assert result.prescription == []
    assert result.validation_status == ValidationStatus.VERIFIED

    # Ensure it does NOT auto-approve when other fields are missing
    extraction_with_missing = extraction.model_copy(
        update={"missing_fields": ["symptom_duration"], "clarification_required": True}
    )
    incomplete_result = ClinicalValidationEngine.validate(
        extraction_with_missing, role_attributed_segments=segments
    )
    assert incomplete_result.prescription_intent == PrescriptionIntent.NO_MEDICATION_PRESCRIBED
    assert incomplete_result.validation_status == ValidationStatus.MISSING
    assert incomplete_result.clarification_required is True


# ── 4. Doctor prescribing medication ──────────────────────────────────────────

def test_4_doctor_prescribing_medication_sets_prescribed_and_validates_fields():
    segments = [
        _seg("seg-1", "SPEAKER_00", SpeakerRole.PATIENT, "I have fever."),
        _seg("seg-2", "SPEAKER_01", SpeakerRole.DOCTOR, "Take Paracetamol 500 mg twice daily for 3 days."),
    ]
    extraction = GeminiClinicalExtraction(
        chief_complaint="Fever",
        clinical_assessment="Viral fever",
        prescription=[
            ExtractedPrescriptionItem(
                medicine_name="Paracetamol",
                dosage="500 mg",
                frequency="Twice daily",
                duration="3 days",
                confidence_status="VERIFIED",
                explicitly_spoken=True,
                source_role=SpeakerRole.DOCTOR,
                provenance=ClinicalProvenance(
                    source_role=SpeakerRole.DOCTOR,
                    source_speaker_id="SPEAKER_01",
                    source_segment_ids=["seg-2"],
                    attribution_status=AttributionStatus.CONFIRMED,
                    excerpt="Take Paracetamol 500 mg twice daily for 3 days.",
                ),
            )
        ],
        prescription_intent=PrescriptionIntent.PRESCRIBED,
        vitals_detected=VitalsDetected(),
    )

    result = ClinicalValidationEngine.validate(extraction, role_attributed_segments=segments)
    assert result.prescription_intent == PrescriptionIntent.PRESCRIBED
    assert len(result.prescription) == 1
    assert result.validation_status == ValidationStatus.VERIFIED


# ── 5. Patient mentioning medication without a doctor prescription ────────────

def test_5_patient_mentioned_medication_does_not_establish_prescribed_intent():
    segments = [
        _seg("seg-1", "SPEAKER_00", SpeakerRole.PATIENT, "I already took Dolo 650 mg at home."),
        _seg("seg-2", "SPEAKER_01", SpeakerRole.DOCTOR, "Okay, let me examine your throat first."),
    ]
    extraction = GeminiClinicalExtraction(
        chief_complaint="Fever",
        clinical_assessment="Under examination",
        prescription=[
            ExtractedPrescriptionItem(
                medicine_name="Dolo",
                dosage="650 mg",
                frequency="Once",
                duration="1 day",
                confidence_status="VERIFIED",
                explicitly_spoken=True,
                source_role=SpeakerRole.PATIENT,
                provenance=ClinicalProvenance(
                    source_role=SpeakerRole.PATIENT,
                    source_speaker_id="SPEAKER_00",
                    source_segment_ids=["seg-1"],
                    attribution_status=AttributionStatus.CONFIRMED,
                    excerpt="I already took Dolo 650 mg at home.",
                ),
            )
        ],
        vitals_detected=VitalsDetected(),
    )

    result = ClinicalValidationEngine.validate(extraction, role_attributed_segments=segments)
    assert result.prescription == []
    assert any("Dolo 650 mg" in item for item in result.historical_medications)
    assert result.prescription_intent == PrescriptionIntent.NOT_YET_DOCUMENTED


# ── 6. Doctor rejecting a previously mentioned patient medication ─────────────

def test_6_doctor_rejecting_patient_medication_keeps_rx_empty_and_respects_intent():
    segments = [
        _seg("seg-1", "SPEAKER_00", SpeakerRole.PATIENT, "I have been taking Ibuprofen 400 mg."),
        _seg(
            "seg-2",
            "SPEAKER_01",
            SpeakerRole.DOCTOR,
            "Stop taking Ibuprofen right now. No medication is needed today, just rest.",
        ),
    ]
    extraction = GeminiClinicalExtraction(
        chief_complaint="Gastric irritation",
        clinical_assessment="NSAID-induced gastritis",
        historical_medications=["Ibuprofen 400 mg (stopped by doctor)"],
        prescription=[],
        prescription_intent=PrescriptionIntent.NO_MEDICATION_PRESCRIBED,
        no_medication_decision_evidence="No medication is needed today, just rest.",
        no_medication_decision_provenance=ClinicalProvenance(
            source_role=SpeakerRole.DOCTOR,
            source_speaker_id="SPEAKER_01",
            source_segment_ids=["seg-2"],
            attribution_status=AttributionStatus.CONFIRMED,
            excerpt="No medication is needed today, just rest.",
        ),
        vitals_detected=VitalsDetected(),
    )

    result = ClinicalValidationEngine.validate(extraction, role_attributed_segments=segments)
    assert result.prescription == []
    assert result.prescription_intent == PrescriptionIntent.NO_MEDICATION_PRESCRIBED
    assert result.validation_status == ValidationStatus.VERIFIED


# ── 7. Unknown-speaker medication statement ───────────────────────────────────

def test_7_unknown_speaker_medication_or_no_med_statement_cannot_set_intent():
    segments = [
        _seg("seg-1", "SPEAKER_00", SpeakerRole.PATIENT, "I have fever."),
        _seg("seg-2", "SPEAKER_02", SpeakerRole.UNKNOWN, "Take Azithromycin 500 mg once daily for 3 days."),
    ]
    extraction = GeminiClinicalExtraction(
        chief_complaint="Fever",
        prescription=[
            ExtractedPrescriptionItem(
                medicine_name="Azithromycin",
                dosage="500 mg",
                frequency="Once daily",
                duration="3 days",
                confidence_status="VERIFIED",
                explicitly_spoken=True,
                source_role=SpeakerRole.UNKNOWN,
                provenance=ClinicalProvenance(
                    source_role=SpeakerRole.UNKNOWN,
                    source_speaker_id="SPEAKER_02",
                    source_segment_ids=["seg-2"],
                    attribution_status=AttributionStatus.UNASSIGNED,
                    excerpt="Take Azithromycin 500 mg once daily for 3 days.",
                ),
            )
        ],
        vitals_detected=VitalsDetected(),
    )

    result = ClinicalValidationEngine.validate(extraction, role_attributed_segments=segments)
    assert result.prescription == []
    assert result.prescription_intent == PrescriptionIntent.NOT_YET_DOCUMENTED
    assert len(result.unassigned_clinical_flags) >= 1
    assert result.validation_status == ValidationStatus.NEEDS_REVIEW
