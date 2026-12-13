"""
Regression tests for unknown speaker attribution, patient summary safety,
speaker reassignment invalidation, and approval/audio gating:
  1. All transcript segments UNKNOWN
  2. Patient symptoms plus UNKNOWN medication instructions
  3. UNKNOWN dietary instructions excluded from patient summary
  4. UNKNOWN medication instructions excluded from active prescription
  5. Speaker reassignment to DOCTOR
  6. Reassignment to PATIENT
  7. Reassignment invalidating previous extraction and approval
  8. Doctor-confirmed medication entering prescription review
  9. Incomplete dosage or frequency requiring clarification
  10. Patient summary regenerated after confirmed doctor attribution
  11. Approval blocked while unassigned clinical instructions remain unresolved
  12. No unverified clinical instruction reaching the approved patient audio summary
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
    SpeakerRole,
)
from services.clinical.approval_store import approval_store
from services.clinical.consent_store import consent_store
from services.clinical.speaker_mapping import speaker_mapping_store

client = TestClient(app)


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


def _observed_three_segments():
    return [
        {
            "segment_id": "seg-1",
            "speaker_id": "Speaker 00",
            "start_time": 0.0,
            "end_time": 4.0,
            "text": "I have cold, fever and slightly chest pain.",
        },
        {
            "segment_id": "seg-2",
            "speaker_id": "Speaker 01",
            "start_time": 4.5,
            "end_time": 9.0,
            "text": "Okay, so do one thing, stop having high oily foods and don't consume cold or cold foods.",
        },
        {
            "segment_id": "seg-3",
            "speaker_id": "Speaker 01",
            "start_time": 9.5,
            "end_time": 15.0,
            "text": "or cold drinks and take Cetirizine daily and Cromocyn 650 mg for two days, both the medicines.",
        },
    ]


def _save_mapping(cid: str, token: str, mappings: list[dict], segments: list[dict]):
    resp = client.post(
        "/api/consultations/speaker-mapping",
        json={
            "consultation_id": cid,
            "consent_token": token,
            "mappings": mappings,
            "segments": segments,
        },
    )
    assert resp.status_code == 200
    return resp.json()


# ── 1, 2, 3, 4: All UNKNOWN / Patient + UNKNOWN diet & meds ──────────────────

def test_1_to_4_all_unknown_segments_exclude_diet_and_meds_from_rx_and_summary():
    consent_store.clear()
    speaker_mapping_store.clear()
    approval_store.clear()

    cid = "unk-all-1"
    token = _record_consent(cid)
    segs = _observed_three_segments()
    _save_mapping(
        cid,
        token,
        mappings=[
            {"speaker_id": "Speaker 00", "assigned_role": "UNKNOWN"},
            {"speaker_id": "Speaker 01", "assigned_role": "UNKNOWN"},
        ],
        segments=segs,
    )

    # Simulate LLM leaking UNKNOWN dietary & medication advice into summary and rx
    leaking_extraction = GeminiClinicalExtraction(
        chief_complaint="cold, fever and slight chest pain",
        prescription=[
            ExtractedPrescriptionItem(
                medicine_name="Cetirizine",
                dosage=None,
                frequency="daily",
                duration="2 days",
                source_role=SpeakerRole.UNKNOWN,
                provenance=ClinicalProvenance(
                    source_role=SpeakerRole.UNKNOWN,
                    source_speaker_id="Speaker 01",
                    source_segment_ids=["seg-3"],
                    attribution_status=AttributionStatus.UNASSIGNED,
                    excerpt="take Cetirizine daily",
                ),
            ),
            ExtractedPrescriptionItem(
                medicine_name="Cromocyn",
                dosage="650 mg",
                frequency=None,
                duration="two days",
                source_role=SpeakerRole.UNKNOWN,
                provenance=ClinicalProvenance(
                    source_role=SpeakerRole.UNKNOWN,
                    source_speaker_id="Speaker 01",
                    source_segment_ids=["seg-3"],
                    attribution_status=AttributionStatus.UNASSIGNED,
                    excerpt="Cromocyn 650 mg for two days",
                ),
            ),
        ],
        patient_advice="Stop having high oily foods and take Cetirizine daily.",
        patient_summary_kn="ಎಣ್ಣೆಯುಕ್ತ ಆಹಾರ ಸೇವಿಸಬೇಡಿ ಮತ್ತು ಸೆಟಿರಿಜಿನ್ ತೆಗೆದುಕೊಳ್ಳಿ.",
        patient_summary_en="Stop having high oily foods and take Cetirizine daily.",
        unassigned_clinical_flags=[
            "Dietary advice (UNKNOWN): stop having high oily foods and cold drinks.",
            "Medication instruction (UNKNOWN): take Cetirizine daily and Cromocyn 650 mg for two days.",
        ],
        vitals_detected=VitalsDetected(),
    )

    with patch("routes.consultation.GeminiClinicalExtractor") as mock_cls:
        mock_cls.return_value.extract = AsyncMock(return_value=leaking_extraction)
        resp = client.post(
            "/api/consultations/extract",
            json={
                "consultation_id": cid,
                "consent_token": token,
                "transcript": " ".join(s["text"] for s in segs),
                "detected_language": "kn-IN",
            },
        )

    assert resp.status_code == 200
    body = resp.json()

    # 1 & 2: No doctor speech, intent is NOT_YET_DOCUMENTED
    assert body["has_doctor_speech"] is False
    assert body["prescription_intent"] == PrescriptionIntent.NOT_YET_DOCUMENTED.value
    assert body["no_medication_prescribed"] is False
    assert body["validation_status"] == ValidationStatus.NEEDS_REVIEW.value

    # 4: UNKNOWN medication instructions excluded from active prescription
    assert body["prescription"] == []
    assert len(body["unassigned_clinical_flags"]) >= 2

    # 3: UNKNOWN dietary & medication instructions excluded from patient summary (KN and EN)
    kn_text = body["patient_summary"]["localized_text"]
    en_text = body["patient_summary"]["english_text"]
    assert "ಸೆಟಿರಿಜಿನ್" not in kn_text
    assert "ಎಣ್ಣೆಯುಕ್ತ" not in kn_text
    assert "Cetirizine" not in en_text
    assert "oily foods" not in en_text
    assert "awaiting speaker verification" in en_text.lower()


def test_2_patient_symptoms_plus_unknown_medication_instructions():
    consent_store.clear()
    speaker_mapping_store.clear()
    cid = "unk-pat-plus-unk"
    token = _record_consent(cid)
    segs = _observed_three_segments()
    _save_mapping(
        cid,
        token,
        mappings=[
            {"speaker_id": "Speaker 00", "assigned_role": "PATIENT"},
            {"speaker_id": "Speaker 01", "assigned_role": "UNKNOWN"},
        ],
        segments=segs,
    )

    extraction = GeminiClinicalExtraction(
        chief_complaint="cold, fever and slight chest pain",
        prescription=[],
        unassigned_clinical_flags=[],  # Even if LLM omitted unassigned_clinical_flags
        vitals_detected=VitalsDetected(),
    )
    with patch("routes.consultation.GeminiClinicalExtractor") as mock_cls:
        mock_cls.return_value.extract = AsyncMock(return_value=extraction)
        resp = client.post(
            "/api/consultations/extract",
            json={
                "consultation_id": cid,
                "consent_token": token,
                "transcript": " ".join(s["text"] for s in segs),
                "detected_language": "en-IN",
            },
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["has_doctor_speech"] is False
    assert body["prescription"] == []
    assert len(body["unassigned_clinical_flags"]) >= 1
    assert body["clarification_required"] is True


# ── 5, 6, 7, 8, 9, 10: Reassignment, invalidation, doctor rx, incomplete fields, summary regen

def test_5_to_10_speaker_reassignment_invalidation_and_doctor_rx_validation():
    consent_store.clear()
    speaker_mapping_store.clear()
    approval_store.clear()

    cid = "reassign-flow-1"
    token = _record_consent(cid)
    segs = _observed_three_segments()

    # Step A: Initially Speaker 01 is UNKNOWN, Speaker 00 is PATIENT
    map_resp_1 = _save_mapping(
        cid,
        token,
        mappings=[
            {"speaker_id": "Speaker 00", "assigned_role": "PATIENT"},
            {"speaker_id": "Speaker 01", "assigned_role": "UNKNOWN"},
        ],
        segments=segs,
    )
    assert map_resp_1["role_attributed_segments"][1]["assigned_role"] == "UNKNOWN"

    # Simulate an existing prior approval that must be invalidated on reassignment
    prior_summary = {"language": "en", "localized_text": "Old", "english_text": "Old"}
    prior_mappings = [{"speaker_id": "Speaker 00", "assigned_role": "PATIENT"}]
    approval_store.record_approval(
        consultation_id=cid,
        patient_summary=prior_summary,
        prescription=[],
        speaker_mappings=prior_mappings,
    )
    ok_before, _ = approval_store.verify_approval(
        consultation_id=cid,
        patient_summary=prior_summary,
        prescription=[],
        speaker_mappings=prior_mappings,
    )
    assert ok_before is True

    # Step B (5 & 7): Reassign Speaker 01 -> DOCTOR (invalidates prior approval!)
    map_resp_2 = _save_mapping(
        cid,
        token,
        mappings=[
            {"speaker_id": "Speaker 00", "assigned_role": "PATIENT"},
            {"speaker_id": "Speaker 01", "assigned_role": "DOCTOR"},
        ],
        segments=segs,
    )
    ok_after, _ = approval_store.verify_approval(
        consultation_id=cid,
        patient_summary=prior_summary,
        prescription=[],
        speaker_mappings=prior_mappings,
    )
    assert ok_after is False  # 7: Approval invalidated!
    assert map_resp_2["role_attributed_segments"][1]["assigned_role"] == "DOCTOR"
    assert map_resp_2["role_attributed_segments"][1]["attribution_status"] == "CONFIRMED"

    # Step C (8, 9, 10): Re-run extraction with Speaker 01 as DOCTOR.
    # Cetirizine is missing dosage, Cromocyn is missing frequency -> incomplete fields flagged!
    doctor_extraction = GeminiClinicalExtraction(
        chief_complaint="cold, fever and slight chest pain",
        clinical_assessment="Acute upper respiratory infection",
        prescription=[
            ExtractedPrescriptionItem(
                medicine_name="Cetirizine",
                dosage=None,  # missing dosage
                frequency="daily",
                duration="2 days",
                confidence_status="NEEDS_REVIEW",
                explicitly_spoken=True,
                source_role=SpeakerRole.DOCTOR,
                provenance=ClinicalProvenance(
                    source_role=SpeakerRole.DOCTOR,
                    source_speaker_id="Speaker 01",
                    source_segment_ids=["seg-3"],
                    attribution_status=AttributionStatus.CONFIRMED,
                    excerpt="take Cetirizine daily",
                ),
            ),
            ExtractedPrescriptionItem(
                medicine_name="Cromocyn",
                dosage="650 mg",
                frequency=None,  # missing frequency
                duration="2 days",
                confidence_status="NEEDS_REVIEW",
                explicitly_spoken=True,
                source_role=SpeakerRole.DOCTOR,
                provenance=ClinicalProvenance(
                    source_role=SpeakerRole.DOCTOR,
                    source_speaker_id="Speaker 01",
                    source_segment_ids=["seg-3"],
                    attribution_status=AttributionStatus.CONFIRMED,
                    excerpt="Cromocyn 650 mg for two days",
                ),
            ),
        ],
        prescription_intent=PrescriptionIntent.PRESCRIBED,
        patient_advice="Avoid high oily foods and cold drinks.",
        patient_summary_kn="ಎಣ್ಣೆಯುಕ್ತ ಮತ್ತು ತಂಪು ಆಹಾರವನ್ನು ತಪ್ಪಿಸಿ.",
        patient_summary_en="Avoid high oily foods and cold drinks.",
        vitals_detected=VitalsDetected(),
    )

    with patch("routes.consultation.GeminiClinicalExtractor") as mock_cls:
        mock_cls.return_value.extract = AsyncMock(return_value=doctor_extraction)
        extract_resp = client.post(
            "/api/consultations/extract",
            json={
                "consultation_id": cid,
                "consent_token": token,
                "transcript": " ".join(s["text"] for s in segs),
                "detected_language": "kn-IN",
            },
        )

    assert extract_resp.status_code == 200
    body = extract_resp.json()
    # 8: Doctor-confirmed medication enters prescription review
    assert body["has_doctor_speech"] is True
    assert body["prescription_intent"] == PrescriptionIntent.PRESCRIBED.value
    assert len(body["prescription"]) == 2
    # 9: Incomplete dosage / frequency requires clarification
    assert body["validation_status"] == ValidationStatus.MISSING.value
    assert body["clarification_required"] is True
    assert "prescription[0].dosage" in body["missing_fields"]
    assert "prescription[1].frequency" in body["missing_fields"]
    # 10: Patient summary regenerated after confirmed doctor attribution
    assert "ಎಣ್ಣೆಯುಕ್ತ" in body["patient_summary"]["localized_text"]
    assert "oily foods" in body["patient_summary"]["english_text"]

    # Step D (6): Reassign Speaker 01 -> PATIENT (and Speaker 00 -> UNKNOWN)
    map_resp_3 = _save_mapping(
        cid,
        token,
        mappings=[
            {"speaker_id": "Speaker 00", "assigned_role": "UNKNOWN"},
            {"speaker_id": "Speaker 01", "assigned_role": "PATIENT"},
        ],
        segments=segs,
    )
    assert map_resp_3["role_attributed_segments"][1]["assigned_role"] == "PATIENT"


# ── 11 & 12: Approval & Audio generation blocked while unassigned remain ──────

def test_11_and_12_approval_and_audio_blocked_while_unassigned_remain():
    consent_store.clear()
    speaker_mapping_store.clear()
    approval_store.clear()

    cid = "block-unassigned-1"
    token = _record_consent(cid)
    segs = _observed_three_segments()
    _save_mapping(
        cid,
        token,
        mappings=[
            {"speaker_id": "Speaker 00", "assigned_role": "PATIENT"},
            {"speaker_id": "Speaker 01", "assigned_role": "UNKNOWN"},
        ],
        segments=segs,
    )

    # 11: Attempt to approve while unassigned_clinical_flags or UNKNOWN speaker mapping exists
    approve_resp = client.post(
        "/api/consultations/approve",
        json={
            "consultation_id": cid,
            "doctor_confirmed": True,
            "unassigned_clinical_flags": [
                "Medication instruction (UNKNOWN): take Cetirizine daily."
            ],
            "patient_summary": {
                "language": "kn",
                "localized_text": "ರೋಗಿಯ ಮಾಹಿತಿಯನ್ನು ದಾಖಲಿಸಲಾಗಿದೆ.",
                "english_text": "Patient information captured.",
            },
            "prescription": [],
            "speaker_mappings": [
                {"speaker_id": "Speaker 00", "assigned_role": "PATIENT"},
                {"speaker_id": "Speaker 01", "assigned_role": "UNKNOWN"},
            ],
        },
    )
    assert approve_resp.status_code == 400
    assert "unassigned" in approve_resp.json()["detail"].lower() or "unresolved" in approve_resp.json()["detail"].lower()

    # Even without unassigned_clinical_flags in payload, speaker_mapping_store has UNKNOWN & no DOCTOR
    approve_resp_2 = client.post(
        "/api/consultations/approve",
        json={
            "consultation_id": cid,
            "doctor_confirmed": True,
            "patient_summary": {
                "language": "kn",
                "localized_text": "ರೋಗಿಯ ಮಾಹಿತಿಯನ್ನು ದಾಖಲಿಸಲಾಗಿದೆ.",
                "english_text": "Patient information captured.",
            },
            "prescription": [],
            "speaker_mappings": [
                {"speaker_id": "Speaker 00", "assigned_role": "PATIENT"},
                {"speaker_id": "Speaker 01", "assigned_role": "UNKNOWN"},
            ],
        },
    )
    assert approve_resp_2.status_code == 400
    assert "unresolved" in approve_resp_2.json()["detail"].lower()

    # 12: Attempt to synthesize patient audio must be blocked (403)
    synth_resp = client.post(
        "/api/synthesize",
        json={
            "consultation_id": cid,
            "text": "Stop having high oily foods and take Cetirizine daily.",
            "language_code": "kn-IN",
            "patient_summary": {
                "language": "kn",
                "localized_text": "Stop having high oily foods and take Cetirizine daily.",
                "english_text": "Stop having high oily foods and take Cetirizine daily.",
            },
            "prescription": [],
            "speaker_mappings": [
                {"speaker_id": "Speaker 00", "assigned_role": "PATIENT"},
                {"speaker_id": "Speaker 01", "assigned_role": "UNKNOWN"},
            ],
        },
    )
    assert synth_resp.status_code == 403
