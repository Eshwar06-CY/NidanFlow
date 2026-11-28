from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
import pytest

from main import app
from schemas.consultation import GeminiClinicalExtraction
from schemas.prescription import (
    AttributedVitalReading,
    ExtractedPrescriptionItem,
    ValidationStatus,
    VitalsDetected,
)
from schemas.speaker import (
    AttributionStatus,
    ClinicalProvenance,
    RoleAttributedSegment,
    SpeakerMappingEntry,
    SpeakerRole,
)
from services.clinical.approval_store import approval_store
from services.clinical.consent_store import consent_store
from services.clinical.gemini_extractor import GeminiClinicalExtractor
from services.clinical.speaker_mapping import speaker_mapping_store
from services.clinical.validator import ClinicalValidationEngine
from services.exceptions import AudioValidationError

client = TestClient(app)


def _record_valid_consent(consultation_id: str) -> str:
    resp = client.post(
        "/api/consultations/consent",
        json={
            "consultation_id": consultation_id,
            "recording_accepted": True,
            "caregiver_sharing_accepted": False,
            "consent_version": "1.0.0",
        },
    )
    assert resp.status_code == 200
    return resp.json()["consent_token"]


def _sample_diarized_segments():
    return [
        {
            "segment_id": "seg-001",
            "speaker_id": "Speaker 00",
            "start_time": 0.0,
            "end_time": 5.0,
            "text": "Last month I took Azithromycin 500 mg for five days. My BP was 150/100 at home.",
        },
        {
            "segment_id": "seg-002",
            "speaker_id": "Speaker 01",
            "start_time": 5.5,
            "end_time": 12.0,
            "text": "Today's BP is 130/85. Continue your existing treatment. I am prescribing Paracetamol 500 mg only if fever develops.",
        },
        {
            "segment_id": "seg-003",
            "speaker_id": "Speaker 02",
            "start_time": 12.5,
            "end_time": 16.0,
            "text": "She has been resting since morning and also took herbal syrup yesterday.",
        },
        {
            "segment_id": "seg-004",
            "speaker_id": "Speaker 03",
            "start_time": 16.5,
            "end_time": 19.0,
            "text": "Take this antibiotic tablet twice daily.",
        },
    ]


def test_speaker_mapping_doctor_patient_caregiver_unknown_and_duplicate_rules():
    consent_store.clear()
    speaker_mapping_store.clear()

    # Duplicate DOCTOR rejected
    with pytest.raises(AudioValidationError, match="Only one speaker"):
        speaker_mapping_store.validate_mappings(
            [
                SpeakerMappingEntry(speaker_id="Speaker 00", assigned_role=SpeakerRole.DOCTOR),
                SpeakerMappingEntry(speaker_id="Speaker 01", assigned_role=SpeakerRole.DOCTOR),
            ]
        )

    # Duplicate primary PATIENT rejected
    with pytest.raises(AudioValidationError, match="Only one speaker"):
        speaker_mapping_store.validate_mappings(
            [
                SpeakerMappingEntry(speaker_id="Speaker 00", assigned_role=SpeakerRole.PATIENT),
                SpeakerMappingEntry(speaker_id="Speaker 01", assigned_role=SpeakerRole.PATIENT),
            ]
        )

    # Valid Doctor + Patient + Caregiver + UNKNOWN mapping preserves original segments and derives roles
    segs = _sample_diarized_segments()
    record = speaker_mapping_store.save_mapping(
        consultation_id="cons-m6-map",
        mappings=[
            SpeakerMappingEntry(speaker_id="Speaker 00", assigned_role=SpeakerRole.PATIENT),
            SpeakerMappingEntry(speaker_id="Speaker 01", assigned_role=SpeakerRole.DOCTOR),
            SpeakerMappingEntry(speaker_id="Speaker 02", assigned_role=SpeakerRole.CAREGIVER),
            SpeakerMappingEntry(speaker_id="Speaker 03", assigned_role=SpeakerRole.UNKNOWN),
        ],
        segments=segs,
    )
    assert len(record.role_attributed_segments) == 4
    assert record.role_attributed_segments[0].assigned_role == SpeakerRole.PATIENT
    assert record.role_attributed_segments[0].attribution_status == AttributionStatus.CONFIRMED
    assert record.role_attributed_segments[1].assigned_role == SpeakerRole.DOCTOR
    assert record.role_attributed_segments[2].assigned_role == SpeakerRole.CAREGIVER
    assert record.role_attributed_segments[3].assigned_role == SpeakerRole.UNKNOWN
    assert record.role_attributed_segments[3].attribution_status == AttributionStatus.UNASSIGNED
    # Original speaker_id preserved
    assert record.role_attributed_segments[0].speaker_id == "Speaker 00"


def test_role_attributed_prompt_formatting():
    attributed = [
        RoleAttributedSegment(
            segment_id="seg-001",
            speaker_id="Speaker 00",
            assigned_role=SpeakerRole.PATIENT,
            start_time=0.0,
            end_time=4.0,
            text="Last month I took Azithromycin 500 mg for five days.",
            attribution_status=AttributionStatus.CONFIRMED,
        ),
        RoleAttributedSegment(
            segment_id="seg-002",
            speaker_id="Speaker 01",
            assigned_role=SpeakerRole.DOCTOR,
            start_time=4.5,
            end_time=9.0,
            text="I am prescribing Paracetamol 500 mg only if fever develops.",
            attribution_status=AttributionStatus.CONFIRMED,
        ),
    ]
    prompt = GeminiClinicalExtractor.format_role_attributed_prompt(
        transcript="flat",
        detected_language="en-IN",
        role_attributed_segments=attributed,
    )
    assert "ROLE=PATIENT" in prompt
    assert "ROLE=DOCTOR" in prompt
    assert "seg-001" in prompt
    assert "seg-002" in prompt


def test_prescription_safety_excludes_patient_caregiver_and_unknown_medications():
    attributed = [
        RoleAttributedSegment(
            segment_id="seg-001",
            speaker_id="Speaker 00",
            assigned_role=SpeakerRole.PATIENT,
            text="Last month I took Azithromycin 500 mg for five days.",
            attribution_status=AttributionStatus.CONFIRMED,
        ),
        RoleAttributedSegment(
            segment_id="seg-002",
            speaker_id="Speaker 01",
            assigned_role=SpeakerRole.DOCTOR,
            text="Continue your existing treatment. I am prescribing Paracetamol 500 mg only if fever develops for 3 days.",
            attribution_status=AttributionStatus.CONFIRMED,
        ),
        RoleAttributedSegment(
            segment_id="seg-003",
            speaker_id="Speaker 02",
            assigned_role=SpeakerRole.CAREGIVER,
            text="We gave herbal cough syrup yesterday.",
            attribution_status=AttributionStatus.CONFIRMED,
        ),
        RoleAttributedSegment(
            segment_id="seg-004",
            speaker_id="Speaker 03",
            assigned_role=SpeakerRole.UNKNOWN,
            text="Take Amoxicillin 250 mg twice daily.",
            attribution_status=AttributionStatus.UNASSIGNED,
        ),
    ]

    # Even if an LLM erroneously places patient/caregiver/unknown meds in prescription,
    # ClinicalValidationEngine must deterministically exclude them.
    extraction = GeminiClinicalExtraction(
        prescription=[
            ExtractedPrescriptionItem(
                medicine_name="Azithromycin",
                dosage="500 mg",
                frequency="Once daily",
                duration="5 days",
                source_role=SpeakerRole.PATIENT,
                provenance=ClinicalProvenance(
                    source_segment_ids=["seg-001"],
                    source_speaker_id="Speaker 00",
                    source_role=SpeakerRole.PATIENT,
                    extraction_confidence="HIGH",
                    attribution_status=AttributionStatus.CONFIRMED,
                ),
                confidence_status="VERIFIED",
                explicitly_spoken=True,
            ),
            ExtractedPrescriptionItem(
                medicine_name="Paracetamol",
                dosage="500 mg",
                frequency="SOS if fever develops",
                duration="3 days",
                source_role=SpeakerRole.DOCTOR,
                provenance=ClinicalProvenance(
                    source_segment_ids=["seg-002"],
                    source_speaker_id="Speaker 01",
                    source_role=SpeakerRole.DOCTOR,
                    extraction_confidence="HIGH",
                    attribution_status=AttributionStatus.CONFIRMED,
                ),
                confidence_status="VERIFIED",
                explicitly_spoken=True,
            ),
            ExtractedPrescriptionItem(
                medicine_name="Herbal Cough Syrup",
                dosage="10 ml",
                frequency="Once",
                duration="1 day",
                source_role=SpeakerRole.CAREGIVER,
                provenance=ClinicalProvenance(
                    source_segment_ids=["seg-003"],
                    source_speaker_id="Speaker 02",
                    source_role=SpeakerRole.CAREGIVER,
                    extraction_confidence="NEEDS_REVIEW",
                    attribution_status=AttributionStatus.CONFIRMED,
                ),
                confidence_status="VERIFIED",
                explicitly_spoken=True,
            ),
            ExtractedPrescriptionItem(
                medicine_name="Amoxicillin",
                dosage="250 mg",
                frequency="Twice daily",
                duration="5 days",
                source_role=SpeakerRole.UNKNOWN,
                provenance=ClinicalProvenance(
                    source_segment_ids=["seg-004"],
                    source_speaker_id="Speaker 03",
                    source_role=SpeakerRole.UNKNOWN,
                    extraction_confidence="NEEDS_REVIEW",
                    attribution_status=AttributionStatus.UNASSIGNED,
                ),
                confidence_status="VERIFIED",
                explicitly_spoken=True,
            ),
        ]
    )

    result = ClinicalValidationEngine.validate(extraction, role_attributed_segments=attributed)
    assert len(result.prescription) == 1
    assert result.prescription[0].medicine_name == "Paracetamol"
    assert result.prescription[0].provenance is not None
    assert result.prescription[0].provenance.source_role == SpeakerRole.DOCTOR
    assert any("Azithromycin" in item for item in result.historical_medications)
    assert any("Herbal Cough Syrup" in item for item in result.caregiver_context)
    assert any("Amoxicillin" in item for item in result.unassigned_clinical_flags)
    assert result.clarification_required is True


def test_conflicting_doctor_patient_medication_and_missing_fields():
    attributed = [
        RoleAttributedSegment(
            segment_id="seg-001",
            speaker_id="Speaker 00",
            assigned_role=SpeakerRole.PATIENT,
            text="My previous doctor prescribed this syrup.",
            attribution_status=AttributionStatus.CONFIRMED,
        ),
        RoleAttributedSegment(
            segment_id="seg-002",
            speaker_id="Speaker 01",
            assigned_role=SpeakerRole.DOCTOR,
            text="I am not prescribing that syrup today. Take Cetirizine at night.",
            attribution_status=AttributionStatus.CONFIRMED,
        ),
    ]

    extraction = GeminiClinicalExtraction(
        historical_medications=["Previous syrup (Patient-mentioned, not prescribed today)"],
        prescription=[
            ExtractedPrescriptionItem(
                medicine_name="Cetirizine",
                dosage="",
                frequency="At night",
                duration="",
                source_role=SpeakerRole.DOCTOR,
                provenance=ClinicalProvenance(
                    source_segment_ids=["seg-002"],
                    source_speaker_id="Speaker 01",
                    source_role=SpeakerRole.DOCTOR,
                    extraction_confidence="NEEDS_REVIEW",
                    attribution_status=AttributionStatus.CONFIRMED,
                ),
                confidence_status="NEEDS_REVIEW",
                explicitly_spoken=True,
            )
        ],
    )

    result = ClinicalValidationEngine.validate(extraction, role_attributed_segments=attributed)
    assert len(result.prescription) == 1
    assert result.prescription[0].validation_status == ValidationStatus.MISSING
    assert "prescription[0].dosage" in result.missing_fields
    assert "prescription[0].duration" in result.missing_fields
    assert result.clarification_required is True


def test_vitals_attribution_retains_doctor_and_patient_separately():
    extraction = GeminiClinicalExtraction(
        vitals_detected=VitalsDetected(
            bp="130/85",
            doctor_measured=[
                AttributedVitalReading(
                    bp="130/85",
                    source_role=SpeakerRole.DOCTOR,
                    source_speaker_id="Speaker 01",
                    source_segment_ids=["seg-002"],
                    attribution_status=AttributionStatus.CONFIRMED,
                    excerpt="Today's BP is 130/85.",
                )
            ],
            patient_reported=[
                AttributedVitalReading(
                    bp="150/100",
                    source_role=SpeakerRole.PATIENT,
                    source_speaker_id="Speaker 00",
                    source_segment_ids=["seg-001"],
                    attribution_status=AttributionStatus.CONFIRMED,
                    excerpt="My BP was 150/100 at home.",
                )
            ],
            unknown_source=[
                AttributedVitalReading(
                    temperature="100 F",
                    source_role=SpeakerRole.UNKNOWN,
                    source_speaker_id="Speaker 03",
                    source_segment_ids=["seg-004"],
                    attribution_status=AttributionStatus.UNASSIGNED,
                )
            ],
        )
    )

    result = ClinicalValidationEngine.validate(extraction)
    assert extraction.vitals_detected.bp == "130/85"
    assert extraction.vitals_detected.patient_reported[0].bp == "150/100"
    assert "vitals.unknown_source" in result.low_confidence_fields
    assert any("UNKNOWN speaker" in f for f in result.unassigned_clinical_flags)


def test_speaker_mapping_and_extract_endpoints_consent_reassignment_and_approval_invalidation():
    consent_store.clear()
    speaker_mapping_store.clear()
    approval_store.clear()

    cid = "cons-m6-e2e"
    segs = _sample_diarized_segments()

    # 1. M4 consent enforced on speaker-mapping
    no_consent = client.post(
        "/api/consultations/speaker-mapping",
        json={
            "consultation_id": cid,
            "consent_token": "bad-token",
            "mappings": [{"speaker_id": "Speaker 00", "assigned_role": "PATIENT"}],
            "segments": segs,
        },
    )
    assert no_consent.status_code == 403

    tok = _record_valid_consent(cid)

    # 2. Save initial speaker mapping
    map_resp = client.post(
        "/api/consultations/speaker-mapping",
        json={
            "consultation_id": cid,
            "consent_token": tok,
            "mappings": [
                {"speaker_id": "Speaker 00", "assigned_role": "PATIENT"},
                {"speaker_id": "Speaker 01", "assigned_role": "DOCTOR"},
                {"speaker_id": "Speaker 02", "assigned_role": "CAREGIVER"},
                {"speaker_id": "Speaker 03", "assigned_role": "UNKNOWN"},
            ],
            "segments": segs,
        },
    )
    assert map_resp.status_code == 200
    map_data = map_resp.json()
    assert map_data["confirmed"] is True
    assert len(map_data["role_attributed_segments"]) == 4

    # 3. Extract using saved role-attributed segments (mocked Gemini)
    mock_extraction = GeminiClinicalExtraction(
        chief_complaint="Body ache and home BP elevation",
        vitals_detected=VitalsDetected(
            bp="130/85",
            doctor_measured=[
                AttributedVitalReading(
                    bp="130/85",
                    source_role=SpeakerRole.DOCTOR,
                    source_speaker_id="Speaker 01",
                    source_segment_ids=["seg-002"],
                    attribution_status=AttributionStatus.CONFIRMED,
                )
            ],
            patient_reported=[
                AttributedVitalReading(
                    bp="150/100",
                    source_role=SpeakerRole.PATIENT,
                    source_speaker_id="Speaker 00",
                    source_segment_ids=["seg-001"],
                    attribution_status=AttributionStatus.CONFIRMED,
                )
            ],
        ),
        prescription=[
            ExtractedPrescriptionItem(
                medicine_name="Paracetamol",
                dosage="500 mg",
                frequency="SOS if fever develops",
                duration="3 days",
                source_role=SpeakerRole.DOCTOR,
                provenance=ClinicalProvenance(
                    source_segment_ids=["seg-002"],
                    source_speaker_id="Speaker 01",
                    source_role=SpeakerRole.DOCTOR,
                    extraction_confidence="HIGH",
                    attribution_status=AttributionStatus.CONFIRMED,
                ),
                confidence_status="VERIFIED",
                explicitly_spoken=True,
            )
        ],
        patient_summary_kn="ಜ್ವರ ಬಂದರೆ ಮಾತ್ರ ಪ್ಯಾರಸಿಟಮಾಲ್ ತೆಗೆದುಕೊಳ್ಳಿ.",
        patient_summary_en="Take Paracetamol only if fever develops.",
    )

    with patch(
        "routes.consultation.GeminiClinicalExtractor.extract",
        new=AsyncMock(return_value=mock_extraction),
    ):
        ext_resp = client.post(
            "/api/consultations/extract",
            json={
                "consultation_id": cid,
                "consent_token": tok,
                "transcript": " ".join(s["text"] for s in segs),
                "detected_language": "en-IN",
            },
        )
    assert ext_resp.status_code == 200
    ext_data = ext_resp.json()
    assert ext_data["speaker_mapping_confirmed"] is True
    assert len(ext_data["prescription"]) == 1
    assert ext_data["clinical_note"]["vitals"]["bp"] == "130/85"
    assert ext_data["clinical_note"]["vitals"]["patient_reported"][0]["bp"] == "150/100"

    # 4. Approve consultation with speaker_mappings
    initial_mappings = [
        {"speaker_id": "Speaker 00", "assigned_role": "PATIENT"},
        {"speaker_id": "Speaker 01", "assigned_role": "DOCTOR"},
    ]
    summary_payload = {
        "language": "kn",
        "localized_text": "ಜ್ವರ ಬಂದರೆ ಮಾತ್ರ ಪ್ಯಾರಸಿಟಮಾಲ್ ತೆಗೆದುಕೊಳ್ಳಿ.",
        "english_text": "Take Paracetamol only if fever develops.",
    }
    rx_payload = [
        {
            "medicine_name": "Paracetamol",
            "dosage": "500 mg",
            "frequency": "SOS if fever develops",
            "duration": "3 days",
            "uncertain": False,
        }
    ]

    app_resp = client.post(
        "/api/consultations/approve",
        json={
            "consultation_id": cid,
            "doctor_confirmed": True,
            "patient_summary": summary_payload,
            "prescription": rx_payload,
            "speaker_mappings": initial_mappings,
        },
    )
    assert app_resp.status_code == 200

    # 5. Tampering speaker_mappings in /api/synthesize must be rejected (403)
    tampered_synth = client.post(
        "/api/synthesize",
        json={
            "consultation_id": cid,
            "text": summary_payload["localized_text"],
            "language_code": "kn-IN",
            "patient_summary": summary_payload,
            "prescription": rx_payload,
            "speaker_mappings": [
                {"speaker_id": "Speaker 00", "assigned_role": "DOCTOR"},
                {"speaker_id": "Speaker 01", "assigned_role": "PATIENT"},
            ],
        },
    )
    assert tampered_synth.status_code == 403

    # 6. Reassigning speaker roles via /api/consultations/speaker-mapping invalidates prior approval
    reassign_resp = client.post(
        "/api/consultations/speaker-mapping",
        json={
            "consultation_id": cid,
            "consent_token": tok,
            "mappings": [
                {"speaker_id": "Speaker 00", "assigned_role": "DOCTOR"},
                {"speaker_id": "Speaker 01", "assigned_role": "PATIENT"},
            ],
            "segments": segs,
        },
    )
    assert reassign_resp.status_code == 200

    synth_after_reassign = client.post(
        "/api/synthesize",
        json={
            "consultation_id": cid,
            "text": summary_payload["localized_text"],
            "language_code": "kn-IN",
            "patient_summary": summary_payload,
            "prescription": rx_payload,
            "speaker_mappings": initial_mappings,
        },
    )
    assert synth_after_reassign.status_code == 403
