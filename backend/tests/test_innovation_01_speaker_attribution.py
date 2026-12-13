"""NF-INNOVATION-01: Speaker Attribution Intelligence test suite.

Covers:
1. Two-speaker consultation (DOCTOR + PATIENT)
2. Three-speaker consultation (DOCTOR + PATIENT + ATTENDANT)
3. Unknown speaker preservation (never inferred from speaking order or pitch)
4. Overlapping speech detection (distinct speakers & boundary non-overlap)
5. Incorrect initial attribution + doctor override preserving original provenance
6. Clinical validation safety: ATTENDANT-mentioned meds never become active prescriptions
7. Replaceable DiarizationProvider adapter (SarvamDiarizationAdapter)
"""
from __future__ import annotations

from schemas.consultation import GeminiClinicalExtraction
from schemas.prescription import ExtractedPrescriptionItem, PrescriptionIntent
from schemas.speaker import (
    AttributionStatus,
    ClinicalProvenance,
    SegmentRoleOverride,
    SpeakerMappingEntry,
    SpeakerRole,
)
from schemas.speech import SpeechTranscriptionResponse, TranscriptSegment
from services.clinical.speaker_mapping import SpeakerMappingStore
from services.clinical.validator import ClinicalValidationEngine
from services.speech.diarization import SarvamDiarizationAdapter, detect_overlapping_segments


def test_two_speaker_and_three_speaker_with_attendant():
    segments = [
        {
            "segment_id": "seg-001",
            "speaker_id": "Speaker 00",
            "start_time": 0.0,
            "end_time": 4.0,
            "text": "I have had acidity since yesterday.",
            "attribution_confidence": 0.94,
        },
        {
            "segment_id": "seg-002",
            "speaker_id": "Speaker 01",
            "start_time": 4.0,
            "end_time": 9.0,
            "text": "Take Pantoprazole 40mg once daily before breakfast for 5 days.",
            "attribution_confidence": 0.97,
        },
        {
            "segment_id": "seg-003",
            "speaker_id": "Speaker 02",
            "start_time": 9.5,
            "end_time": 12.0,
            "text": "He also had spicy food late last night.",
        },
    ]

    # Two-speaker subset: Speaker 00 -> PATIENT, Speaker 01 -> DOCTOR (not inferred by order!)
    role_map_2 = SpeakerMappingStore.validate_mappings(
        [
            SpeakerMappingEntry(speaker_id="Speaker 00", assigned_role=SpeakerRole.PATIENT),
            SpeakerMappingEntry(speaker_id="Speaker 01", assigned_role=SpeakerRole.DOCTOR),
        ]
    )
    derived_2 = SpeakerMappingStore.derive_role_attributed_segments(segments[:2], role_map_2)
    assert [s.assigned_role for s in derived_2] == [SpeakerRole.PATIENT, SpeakerRole.DOCTOR]
    # Boundary-touching timestamps (end=4.0, start=4.0) are NOT overlap
    assert all(not s.overlapping_speech for s in derived_2)
    assert derived_2[0].attribution_confidence == 0.94
    assert derived_2[1].attribution_status == AttributionStatus.CONFIRMED

    # Three-speaker with ATTENDANT
    role_map_3 = SpeakerMappingStore.validate_mappings(
        [
            SpeakerMappingEntry(speaker_id="Speaker 00", assigned_role=SpeakerRole.PATIENT),
            SpeakerMappingEntry(speaker_id="Speaker 01", assigned_role=SpeakerRole.DOCTOR),
            SpeakerMappingEntry(speaker_id="Speaker 02", assigned_role=SpeakerRole.ATTENDANT),
        ]
    )
    derived_3 = SpeakerMappingStore.derive_role_attributed_segments(segments, role_map_3)
    assert [s.assigned_role for s in derived_3] == [
        SpeakerRole.PATIENT,
        SpeakerRole.DOCTOR,
        SpeakerRole.ATTENDANT,
    ]
    assert derived_3[2].attribution_status == AttributionStatus.CONFIRMED
    assert derived_3[2].correction_status == "ORIGINAL"


def test_unknown_speaker_never_inferred_and_flagged_ambiguous():
    segments = [
        {"segment_id": "seg-001", "speaker_id": "Speaker 00", "start_time": 0.0, "end_time": 2.0, "text": "Hello"},
        {"segment_id": "seg-002", "speaker_id": None, "start_time": 2.5, "end_time": 4.0, "text": "Take rest"},
    ]
    # Empty mapping -> Speaker 00 remains UNKNOWN, never guessed as DOCTOR or PATIENT
    derived = SpeakerMappingStore.derive_role_attributed_segments(segments, {})
    assert derived[0].assigned_role == SpeakerRole.UNKNOWN
    assert derived[0].attribution_status == AttributionStatus.UNASSIGNED
    assert derived[0].ambiguous_attribution is True
    assert derived[0].correction_status == "AMBIGUOUS"

    assert derived[1].assigned_role == SpeakerRole.UNKNOWN
    assert derived[1].attribution_status == AttributionStatus.UNAVAILABLE
    assert derived[1].attribution_source == "UNAVAILABLE"
    assert derived[1].ambiguous_attribution is True


def test_overlapping_speech_detection_and_doctor_override_provenance():
    segments = [
        {"segment_id": "seg-a", "speaker_id": "Speaker 00", "start_time": 1.0, "end_time": 5.0, "text": "My head hurts"},
        {"segment_id": "seg-b", "speaker_id": "Speaker 01", "start_time": 3.5, "end_time": 6.5, "text": "Since when?"},
        {"segment_id": "seg-c", "speaker_id": "Speaker 01", "start_time": 6.5, "end_time": 8.0, "text": "Any fever?"},
    ]
    overlaps = detect_overlapping_segments(segments)
    assert overlaps == {"seg-a": ["seg-b"], "seg-b": ["seg-a"]}

    role_map = {"Speaker 00": SpeakerRole.PATIENT, "Speaker 01": SpeakerRole.DOCTOR}
    # Doctor corrects seg-b from DOCTOR -> ATTENDANT (incorrect initial attribution)
    overrides = [SegmentRoleOverride(segment_id="seg-b", assigned_role=SpeakerRole.ATTENDANT)]
    derived = SpeakerMappingStore.derive_role_attributed_segments(segments, role_map, overrides)

    assert derived[0].overlapping_speech is True
    assert derived[0].overlap_with_segment_ids == ["seg-b"]
    assert derived[0].ambiguous_attribution is True

    assert derived[1].assigned_role == SpeakerRole.ATTENDANT
    assert derived[1].original_speaker_id == "Speaker 01"
    assert derived[1].original_role == SpeakerRole.DOCTOR
    assert derived[1].attribution_source == "DOCTOR_OVERRIDE"
    assert derived[1].correction_status == "CORRECTED"

    # Non-overlapping boundary segment stays clean
    assert derived[2].overlapping_speech is False
    assert derived[2].ambiguous_attribution is False
    assert derived[2].correction_status == "ORIGINAL"


def test_attendant_mentioned_medication_never_becomes_active_prescription():
    segs = [
        {
            "segment_id": "seg-1",
            "speaker_id": "Speaker 01",
            "start_time": 0.0,
            "end_time": 4.0,
            "text": "I gave him cough syrup yesterday.",
        },
        {
            "segment_id": "seg-2",
            "speaker_id": "Speaker 00",
            "start_time": 4.5,
            "end_time": 9.0,
            "text": "Take Paracetamol 500mg twice daily for 3 days.",
        },
    ]
    attributed = SpeakerMappingStore.derive_role_attributed_segments(
        segs,
        {"Speaker 00": SpeakerRole.DOCTOR, "Speaker 01": SpeakerRole.ATTENDANT},
    )
    extraction = GeminiClinicalExtraction(
        chief_complaint="Fever and cough",
        clinical_assessment="Mild viral fever",
        prescription_intent=PrescriptionIntent.PRESCRIBED,
        prescription=[
            ExtractedPrescriptionItem(
                medicine_name="Cough syrup",
                source_role=SpeakerRole.ATTENDANT,
                explicitly_spoken=True,
                provenance=ClinicalProvenance(
                    source_segment_ids=["seg-1"],
                    source_speaker_id="Speaker 01",
                    source_role=SpeakerRole.ATTENDANT,
                    attribution_status=AttributionStatus.CONFIRMED,
                ),
            ),
            ExtractedPrescriptionItem(
                medicine_name="Paracetamol",
                dosage="500mg",
                frequency="twice daily",
                duration="3 days",
                source_role=SpeakerRole.DOCTOR,
                confidence_status="VERIFIED",
                explicitly_spoken=True,
                provenance=ClinicalProvenance(
                    source_segment_ids=["seg-2"],
                    source_speaker_id="Speaker 00",
                    source_role=SpeakerRole.DOCTOR,
                    attribution_status=AttributionStatus.CONFIRMED,
                ),
            ),
        ],
    )
    validated = ClinicalValidationEngine.validate(extraction, role_attributed_segments=attributed)
    assert len(validated.prescription) == 1
    assert validated.prescription[0].medicine_name == "Paracetamol"
    assert any("Attendant-mentioned medication: Cough syrup" in c for c in validated.caregiver_context)


def test_sarvam_diarization_adapter_preserves_metadata_and_handles_unavailable():
    adapter = SarvamDiarizationAdapter()
    diarized_stt = SpeechTranscriptionResponse(
        transcript="Hello. Hi.",
        detected_language="en-IN",
        provider="sarvam_batch",
        processing_mode="live",
        processing_status="COMPLETED",
        diarization_available=True,
        timestamps_available=True,
        segments=[
            TranscriptSegment(segment_id="s1", speaker_id="Speaker 00", start_time=0.0, end_time=2.5, text="Hello."),
            TranscriptSegment(segment_id="s2", speaker_id="Speaker 01", start_time=2.0, end_time=4.0, text="Hi."),
        ],
    )
    res = adapter.diarize(diarized_stt)
    assert res.diarization_available is True
    assert res.speaker_count == 2
    assert res.overlap_detected is True
    assert res.segments[0].attribution_source == "SARVAM_DIARIZATION"
    assert res.segments[0].overlapping_speech is True

    # Unavailable diarization -> limitation note set, no guessed roles
    plain_stt = SpeechTranscriptionResponse(
        transcript="Some speech",
        detected_language="kn-IN",
        provider="sarvam_rest",
        processing_mode="live",
        processing_status="COMPLETED",
        diarization_available=False,
        segments=[TranscriptSegment(segment_id="s1", speaker_id=None, text="Some speech")],
    )
    res2 = adapter.diarize(plain_stt)
    assert res2.diarization_available is False
    assert res2.speaker_count == 0
    assert res2.segments[0].attribution_source == "UNAVAILABLE"
    assert res2.limitation_note is not None
