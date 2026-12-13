from schemas.consultation import GeminiClinicalExtraction
from schemas.prescription import AttributedVitalReading, VitalsDetected
from schemas.speaker import AttributionStatus, RoleAttributedSegment, SpeakerRole
from services.clinical.validator import ClinicalValidationEngine


def test_patient_reported_vitals_never_leak_into_primary_doctor_vitals():
    segs = [
        RoleAttributedSegment(
            segment_id="seg-001",
            speaker_id="Speaker 00",
            assigned_role=SpeakerRole.PATIENT,
            attribution_status=AttributionStatus.CONFIRMED,
            text="At home my BP was 150/95 and pulse was 102.",
        ),
        RoleAttributedSegment(
            segment_id="seg-002",
            speaker_id="Speaker 01",
            assigned_role=SpeakerRole.DOCTOR,
            attribution_status=AttributionStatus.CONFIRMED,
            text="Rest and monitor for 2 days.",
        ),
    ]
    # Simulate Gemini mistakenly copying patient-reported BP/pulse into top-level vitals_detected
    ext = GeminiClinicalExtraction(
        chief_complaint="Elevated home BP",
        clinical_assessment="Observation",
        vitals_detected=VitalsDetected(
            bp="150/95",
            pulse="102",
            temperature="100.2 F",
            doctor_measured=[],
            patient_reported=[
                AttributedVitalReading(
                    bp="150/95",
                    pulse="102",
                    source_role=SpeakerRole.PATIENT,
                    source_speaker_id="Speaker 00",
                    source_segment_ids=["seg-001"],
                )
            ],
        ),
        patient_advice="Rest and monitor.",
    )

    val = ClinicalValidationEngine.validate(ext, role_attributed_segments=segs)
    assert ext.vitals_detected.bp is None
    assert ext.vitals_detected.pulse is None
    assert ext.vitals_detected.temperature is None
    assert len(ext.vitals_detected.patient_reported) == 1
    assert ext.vitals_detected.patient_reported[0].bp == "150/95"
    assert val.prescription == []


def test_doctor_measured_vitals_populate_primary_vitals():
    segs = [
        RoleAttributedSegment(
            segment_id="seg-001",
            speaker_id="Speaker 01",
            assigned_role=SpeakerRole.DOCTOR,
            attribution_status=AttributionStatus.CONFIRMED,
            text="BP is 124/82 mmHg and pulse is 78 bpm.",
        ),
    ]
    ext = GeminiClinicalExtraction(
        chief_complaint="Checkup",
        clinical_assessment="Normal vitals",
        vitals_detected=VitalsDetected(
            doctor_measured=[
                AttributedVitalReading(
                    bp="124/82 mmHg",
                    pulse="78 bpm",
                    source_role=SpeakerRole.DOCTOR,
                    source_speaker_id="Speaker 01",
                    source_segment_ids=["seg-001"],
                )
            ]
        ),
        patient_advice="Maintain healthy diet.",
    )
    ClinicalValidationEngine.validate(ext, role_attributed_segments=segs)
    assert ext.vitals_detected.bp == "124/82 mmHg"
    assert ext.vitals_detected.pulse == "78 bpm"
    assert ext.vitals_detected.temperature is None


def test_missing_duration_and_assessment_are_not_fabricated():
    segs = [
        RoleAttributedSegment(
            segment_id="seg-001",
            speaker_id="Speaker 00",
            assigned_role=SpeakerRole.PATIENT,
            attribution_status=AttributionStatus.CONFIRMED,
            text="I have headache.",
        ),
        RoleAttributedSegment(
            segment_id="seg-002",
            speaker_id="Speaker 01",
            assigned_role=SpeakerRole.DOCTOR,
            attribution_status=AttributionStatus.CONFIRMED,
            text="Drink water.",
        ),
    ]
    ext = GeminiClinicalExtraction(
        chief_complaint="Headache",
        symptom_duration=None,
        clinical_assessment=None,
        missing_fields=["symptom_duration", "clinical_assessment"],
        patient_advice="Drink water.",
    )
    val = ClinicalValidationEngine.validate(ext, role_attributed_segments=segs)
    assert ext.symptom_duration is None
    assert ext.clinical_assessment is None
    assert "symptom_duration" in val.missing_fields
    assert "clinical_assessment" in val.missing_fields
    assert val.clarification_required is True
