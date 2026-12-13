from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from main import app
from schemas.consultation import GeminiClinicalExtraction
from schemas.prescription import (
    ExtractedPrescriptionItem,
    PrescriptionIntent,
    ValidationStatus,
)
from schemas.speaker import ClinicalProvenance, SpeakerRole
from services.clinical.approval_store import approval_store
from services.clinical.consent_store import consent_store
from services.clinical.speaker_mapping import speaker_mapping_store

client = TestClient(app)


def _consent(cid: str) -> str:
    resp = client.post(
        "/api/consultations/consent",
        json={"consultation_id": cid, "recording_accepted": True},
    )
    assert resp.status_code == 200
    return resp.json()["consent_token"]


def test_1_two_distinct_speakers_correctly_diarized():
    consent_store.clear()
    speaker_mapping_store.clear()
    cid = "cons-s1-two-speakers"
    token = _consent(cid)

    segments = [
        {"segment_id": "seg-001", "speaker_id": "Speaker 00", "start_time": 0.1, "end_time": 4.2, "text": "Stomach burning for 5 days."},
        {"segment_id": "seg-002", "speaker_id": "Speaker 01", "start_time": 4.8, "end_time": 9.5, "text": "Take Pantoprazole 40 mg once daily for 7 days."},
    ]
    map_resp = client.post(
        "/api/consultations/speaker-mapping",
        json={
            "consultation_id": cid,
            "consent_token": token,
            "mappings": [
                {"speaker_id": "Speaker 00", "assigned_role": "PATIENT"},
                {"speaker_id": "Speaker 01", "assigned_role": "DOCTOR"},
            ],
            "segments": segments,
        },
    )
    assert map_resp.status_code == 200
    attributed = map_resp.json()["role_attributed_segments"]
    assert attributed[0]["assigned_role"] == "PATIENT"
    assert attributed[1]["assigned_role"] == "DOCTOR"


def test_2_two_distinct_speakers_merged_by_provider_split_via_segment_override():
    consent_store.clear()
    speaker_mapping_store.clear()
    cid = "cons-s2-merged-override"
    token = _consent(cid)

    segments = [
        {"segment_id": "seg-001", "speaker_id": "Speaker 00", "start_time": 0.1, "end_time": 4.0, "text": "Fever and cough for 2 days."},
        {"segment_id": "seg-002", "speaker_id": "Speaker 00", "start_time": 4.5, "end_time": 9.0, "text": "No medicines needed, rest and fluids."},
    ]
    map_resp = client.post(
        "/api/consultations/speaker-mapping",
        json={
            "consultation_id": cid,
            "consent_token": token,
            "mappings": [{"speaker_id": "Speaker 00", "assigned_role": "PATIENT"}],
            "segments": segments,
            "segment_overrides": [{"segment_id": "seg-002", "assigned_role": "DOCTOR"}],
        },
    )
    assert map_resp.status_code == 200
    attributed = map_resp.json()["role_attributed_segments"]
    assert attributed[0]["assigned_role"] == "PATIENT"
    assert attributed[1]["assigned_role"] == "DOCTOR"


def test_3_single_person_recording_both_roles_and_approval_invalidation():
    consent_store.clear()
    speaker_mapping_store.clear()
    approval_store.clear()
    cid = "cons-s3-single-person"
    token = _consent(cid)

    # Initial approval
    app_resp = client.post(
        "/api/consultations/approve",
        json={
            "consultation_id": cid,
            "doctor_confirmed": True,
            "patient_summary": {"language": "kn", "localized_text": "Summary", "english_text": "Summary"},
            "prescription": [],
        },
    )
    assert app_resp.status_code == 200
    assert cid in approval_store._records

    # Remapping Speaker 00 + overriding seg-002 invalidates prior approval
    segments = [
        {"segment_id": "seg-001", "speaker_id": "Speaker 00", "text": "I have acidity."},
        {"segment_id": "seg-002", "speaker_id": "Speaker 00", "text": "Take Antacid 10 ml twice daily for 5 days."},
    ]
    map_resp = client.post(
        "/api/consultations/speaker-mapping",
        json={
            "consultation_id": cid,
            "consent_token": token,
            "mappings": [{"speaker_id": "Speaker 00", "assigned_role": "PATIENT"}],
            "segments": segments,
            "segment_overrides": [{"segment_id": "seg-002", "assigned_role": "DOCTOR"}],
        },
    )
    assert map_resp.status_code == 200
    assert cid not in approval_store._records


def test_4_patient_only_speech_suppresses_summary():
    consent_store.clear()
    speaker_mapping_store.clear()
    cid = "cons-s4-patient-only"
    token = _consent(cid)

    segments = [{"segment_id": "seg-001", "speaker_id": "Speaker 00", "text": "I have fever."}]
    map_resp = client.post(
        "/api/consultations/speaker-mapping",
        json={
            "consultation_id": cid,
            "consent_token": token,
            "mappings": [{"speaker_id": "Speaker 00", "assigned_role": "PATIENT"}],
            "segments": segments,
        },
    )
    role_segs = map_resp.json()["role_attributed_segments"]

    mock_ext = GeminiClinicalExtraction(
        chief_complaint="Fever",
        patient_summary_kn="UNSAFE",
        patient_summary_en="UNSAFE",
    )
    with patch("routes.consultation.GeminiClinicalExtractor") as mock_gem:
        mock_gem.return_value.extract = AsyncMock(return_value=mock_ext)
        ext_resp = client.post(
            "/api/consultations/extract",
            json={
                "consultation_id": cid,
                "consent_token": token,
                "transcript": "I have fever.",
                "detected_language": "en-IN",
                "role_attributed_segments": role_segs,
            },
        )
    assert ext_resp.status_code == 200
    body = ext_resp.json()
    assert body["has_doctor_speech"] is False
    assert "UNSAFE" not in body["patient_summary"]["localized_text"]


def test_5_doctor_only_speech_explicit_no_medication():
    consent_store.clear()
    speaker_mapping_store.clear()
    cid = "cons-s5-doctor-only"
    token = _consent(cid)

    segments = [{"segment_id": "seg-001", "speaker_id": "Speaker 00", "text": "No medicines needed, only rest."}]
    map_resp = client.post(
        "/api/consultations/speaker-mapping",
        json={
            "consultation_id": cid,
            "consent_token": token,
            "mappings": [{"speaker_id": "Speaker 00", "assigned_role": "DOCTOR"}],
            "segments": segments,
        },
    )
    role_segs = map_resp.json()["role_attributed_segments"]

    mock_ext = GeminiClinicalExtraction(
        clinical_assessment="Mild viral URI",
        prescription=[],
        prescription_intent=PrescriptionIntent.NO_MEDICATION_PRESCRIBED,
        no_medication_decision_evidence="No medicines needed, only rest.",
        no_medication_decision_provenance=ClinicalProvenance(
            source_segment_ids=["seg-001"],
            source_speaker_id="Speaker 00",
            source_role=SpeakerRole.DOCTOR,
        ),
        patient_summary_en="No medicines needed, only rest.",
    )
    with patch("routes.consultation.GeminiClinicalExtractor") as mock_gem:
        mock_gem.return_value.extract = AsyncMock(return_value=mock_ext)
        ext_resp = client.post(
            "/api/consultations/extract",
            json={
                "consultation_id": cid,
                "consent_token": token,
                "transcript": "No medicines needed, only rest.",
                "detected_language": "en-IN",
                "role_attributed_segments": role_segs,
            },
        )
    assert ext_resp.status_code == 200
    body = ext_resp.json()
    assert body["has_doctor_speech"] is True
    assert body["prescription_intent"] == "NO_MEDICATION_PRESCRIBED"


def test_6_unknown_speaker_blocks_approval_and_excludes_rx():
    consent_store.clear()
    speaker_mapping_store.clear()
    cid = "cons-s6-unknown"
    token = _consent(cid)

    segments = [{"segment_id": "seg-001", "speaker_id": "Speaker 00", "text": "Get blood test and take tablet."}]
    map_resp = client.post(
        "/api/consultations/speaker-mapping",
        json={
            "consultation_id": cid,
            "consent_token": token,
            "mappings": [{"speaker_id": "Speaker 00", "assigned_role": "UNKNOWN"}],
            "segments": segments,
        },
    )
    role_segs = map_resp.json()["role_attributed_segments"]

    mock_ext = GeminiClinicalExtraction(
        prescription=[
            ExtractedPrescriptionItem(
                medicine_name="Unknown-Tablet",
                dosage="500 mg",
                frequency="Once daily",
                duration="3 days",
                source_role=SpeakerRole.UNKNOWN,
                provenance=ClinicalProvenance(
                    source_segment_ids=["seg-001"],
                    source_speaker_id="Speaker 00",
                    source_role=SpeakerRole.UNKNOWN,
                ),
            )
        ],
        unassigned_clinical_flags=["Get blood test"],
    )
    with patch("routes.consultation.GeminiClinicalExtractor") as mock_gem:
        mock_gem.return_value.extract = AsyncMock(return_value=mock_ext)
        ext_resp = client.post(
            "/api/consultations/extract",
            json={
                "consultation_id": cid,
                "consent_token": token,
                "transcript": "Get blood test and take tablet.",
                "detected_language": "en-IN",
                "role_attributed_segments": role_segs,
            },
        )
    assert ext_resp.status_code == 200
    body = ext_resp.json()
    assert body["prescription"] == []
    assert body["unassigned_clinical_flags"]


def test_7_patient_mentioning_medication_does_not_become_active_rx():
    consent_store.clear()
    speaker_mapping_store.clear()
    cid = "cons-s7-patient-med"
    token = _consent(cid)

    segments = [{"segment_id": "seg-001", "speaker_id": "Speaker 00", "text": "I took Paracetamol yesterday."}]
    map_resp = client.post(
        "/api/consultations/speaker-mapping",
        json={
            "consultation_id": cid,
            "consent_token": token,
            "mappings": [{"speaker_id": "Speaker 00", "assigned_role": "PATIENT"}],
            "segments": segments,
        },
    )
    role_segs = map_resp.json()["role_attributed_segments"]

    mock_ext = GeminiClinicalExtraction(
        chief_complaint="Fever",
        prescription=[
            ExtractedPrescriptionItem(
                medicine_name="Paracetamol",
                dosage="500 mg",
                frequency="Once",
                duration="1 day",
                source_role=SpeakerRole.PATIENT,
                provenance=ClinicalProvenance(
                    source_segment_ids=["seg-001"],
                    source_speaker_id="Speaker 00",
                    source_role=SpeakerRole.PATIENT,
                ),
            )
        ],
    )
    with patch("routes.consultation.GeminiClinicalExtractor") as mock_gem:
        mock_gem.return_value.extract = AsyncMock(return_value=mock_ext)
        ext_resp = client.post(
            "/api/consultations/extract",
            json={
                "consultation_id": cid,
                "consent_token": token,
                "transcript": "I took Paracetamol yesterday.",
                "detected_language": "en-IN",
                "role_attributed_segments": role_segs,
            },
        )
    assert ext_resp.status_code == 200
    body = ext_resp.json()
    assert body["prescription"] == []
    assert any("Paracetamol" in m for m in body["historical_medications"])
    assert body["prescription_intent"] == "NOT_YET_DOCUMENTED"


def test_8_doctor_explicitly_prescribing_medication():
    consent_store.clear()
    speaker_mapping_store.clear()
    cid = "cons-s8-doctor-rx"
    token = _consent(cid)

    segments = [{"segment_id": "seg-001", "speaker_id": "Speaker 01", "text": "Take Pantoprazole 40 mg once daily for 7 days."}]
    map_resp = client.post(
        "/api/consultations/speaker-mapping",
        json={
            "consultation_id": cid,
            "consent_token": token,
            "mappings": [{"speaker_id": "Speaker 01", "assigned_role": "DOCTOR"}],
            "segments": segments,
        },
    )
    role_segs = map_resp.json()["role_attributed_segments"]

    mock_ext = GeminiClinicalExtraction(
        clinical_assessment="Gastritis",
        prescription=[
            ExtractedPrescriptionItem(
                medicine_name="Pantoprazole",
                dosage="40 mg",
                frequency="Once daily",
                duration="7 days",
                confidence_status="VERIFIED",
                explicitly_spoken=True,
                source_role=SpeakerRole.DOCTOR,
                provenance=ClinicalProvenance(
                    source_segment_ids=["seg-001"],
                    source_speaker_id="Speaker 01",
                    source_role=SpeakerRole.DOCTOR,
                ),
            )
        ],
        prescription_intent=PrescriptionIntent.PRESCRIBED,
        patient_summary_kn="ದಿನಕ್ಕೆ ಒಂದು ಬಾರಿ 7 ದಿನ ತೆಗೆದುಕೊಳ್ಳಿ.",
        patient_summary_en="Take once daily for 7 days.",
    )
    with patch("routes.consultation.GeminiClinicalExtractor") as mock_gem:
        mock_gem.return_value.extract = AsyncMock(return_value=mock_ext)
        ext_resp = client.post(
            "/api/consultations/extract",
            json={
                "consultation_id": cid,
                "consent_token": token,
                "transcript": "Take Pantoprazole 40 mg once daily for 7 days.",
                "detected_language": "kn-IN",
                "role_attributed_segments": role_segs,
            },
        )
    assert ext_resp.status_code == 200
    body = ext_resp.json()
    assert body["has_doctor_speech"] is True
    assert body["prescription_intent"] == "PRESCRIBED"
    assert body["validation_status"] == ValidationStatus.VERIFIED.value
    assert len(body["prescription"]) == 1
