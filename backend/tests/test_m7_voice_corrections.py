import copy
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from main import app
from schemas.correction import (
    CommandAction,
    GeminiCommandLLMOutput,
    InterpretationStatus,
)
from schemas.prescription import ValidationStatus
from services.clinical.approval_store import approval_store
from services.clinical.voice_correction import (
    VoiceCorrectionInterpreter,
    correction_audit_store,
)

client = TestClient(app)


def _sample_clinical_note():
    return {
        "chiefComplaint": "Epigastric burning after meals",
        "symptomDuration": "5 days",
        "vitals": {"bp": "130/85 mmHg", "pulse": "82 bpm", "temperature": "98.4°F"},
        "assessment": "Possible gastritis",
        "prescription": [
            {
                "id": "rx-1",
                "medicine": "Paracetamol",
                "dosage": "500 mg",
                "frequency": "Twice daily",
                "duration": "5 days",
                "uncertain": False,
                "provenance": {
                    "source_segment_ids": ["seg-002"],
                    "source_speaker_id": "Speaker 01",
                    "source_role": "DOCTOR",
                    "extraction_confidence": "HIGH",
                    "attribution_status": "CONFIRMED",
                },
            },
            {
                "id": "rx-2",
                "medicine": "Pantoprazole",
                "dosage": "40 mg",
                "frequency": "Once daily before breakfast",
                "duration": "7 days",
                "uncertain": False,
                "provenance": {
                    "source_segment_ids": ["seg-003"],
                    "source_speaker_id": "Speaker 01",
                    "source_role": "DOCTOR",
                    "extraction_confidence": "HIGH",
                    "attribution_status": "CONFIRMED",
                },
            },
        ],
    }


def _interpret_with_mock(note: dict, command_text: str, llm_output: GeminiCommandLLMOutput):
    with patch.object(
        VoiceCorrectionInterpreter,
        "_call_gemini",
        new=AsyncMock(return_value=llm_output),
    ):
        resp = client.post(
            "/api/consultations/correction/interpret",
            json={
                "consultation_id": "cons-m7-1",
                "command_text": command_text,
                "initiator_role": "DOCTOR",
                "clinical_note": note,
            },
        )
    assert resp.status_code == 200
    data = resp.json()
    assert data["clinical_note_unchanged"] is True
    return data["command"]


def test_valid_dosage_frequency_duration_corrections_and_provenance_preserved():
    correction_audit_store.clear()
    note = _sample_clinical_note()
    original_snapshot = copy.deepcopy(note)

    # 1. Dosage correction
    cmd_dosage = _interpret_with_mock(
        note,
        "Change Paracetamol dosage to 650 mg",
        GeminiCommandLLMOutput(
            action=CommandAction.CHANGE_DOSAGE,
            medication_name="Paracetamol",
            proposed_value="650 mg",
        ),
    )
    assert cmd_dosage["interpretation_status"] == InterpretationStatus.READY_FOR_CONFIRMATION.value
    assert cmd_dosage["current_value"] == "500 mg"
    assert cmd_dosage["proposed_value"] == "650 mg"
    assert cmd_dosage["original_provenance"]["source_segment_ids"] == ["seg-002"]
    assert note == original_snapshot  # Interpret never mutates

    apply_dosage = client.post(
        "/api/consultations/correction/apply",
        json={
            "consultation_id": "cons-m7-1",
            "command_id": cmd_dosage["command_id"],
            "clinician_confirmed": True,
            "initiator_role": "DOCTOR",
            "command": cmd_dosage,
            "clinical_note": note,
        },
    )
    assert apply_dosage.status_code == 200
    updated_1 = apply_dosage.json()["updated_clinical_note"]
    assert updated_1["prescription"][0]["dosage"] == "650 mg"
    assert updated_1["prescription"][0]["duration"] == "5 days"
    assert updated_1["prescription"][0]["provenance"]["source_segment_ids"] == ["seg-002"]
    assert updated_1["prescription"][1] == note["prescription"][1]
    assert updated_1["chiefComplaint"] == note["chiefComplaint"]

    # 2. Frequency correction
    cmd_freq = _interpret_with_mock(
        updated_1,
        "Change Paracetamol frequency to Three times daily",
        GeminiCommandLLMOutput(
            action=CommandAction.CHANGE_FREQUENCY,
            medication_name="Paracetamol",
            proposed_value="Three times daily",
        ),
    )
    apply_freq = client.post(
        "/api/consultations/correction/apply",
        json={
            "consultation_id": "cons-m7-1",
            "command_id": cmd_freq["command_id"],
            "clinician_confirmed": True,
            "initiator_role": "DOCTOR",
            "command": cmd_freq,
            "clinical_note": updated_1,
        },
    )
    assert apply_freq.status_code == 200
    updated_2 = apply_freq.json()["updated_clinical_note"]
    assert updated_2["prescription"][0]["frequency"] == "Three times daily"

    # 3. Duration correction
    cmd_dur = _interpret_with_mock(
        updated_2,
        "Change Paracetamol duration to 3 days",
        GeminiCommandLLMOutput(
            action=CommandAction.CHANGE_DURATION,
            medication_name="Paracetamol",
            proposed_value="3 days",
        ),
    )
    apply_dur = client.post(
        "/api/consultations/correction/apply",
        json={
            "consultation_id": "cons-m7-1",
            "command_id": cmd_dur["command_id"],
            "clinician_confirmed": True,
            "initiator_role": "DOCTOR",
            "command": cmd_dur,
            "clinical_note": updated_2,
        },
    )
    assert apply_dur.status_code == 200
    updated_3 = apply_dur.json()["updated_clinical_note"]
    assert updated_3["prescription"][0]["duration"] == "3 days"
    assert updated_3["prescription"][0]["provenance"]["source_role"] == "DOCTOR"


def test_medication_addition_removal_and_validation_rerun():
    note = _sample_clinical_note()

    # 4. Add medication without duration -> ClinicalValidationEngine reruns & flags MISSING
    cmd_add = _interpret_with_mock(
        note,
        "Add Cetirizine 10 mg once daily",
        GeminiCommandLLMOutput(
            action=CommandAction.ADD_MEDICATION,
            medication_name="Cetirizine",
            proposed_dosage="10 mg",
            proposed_frequency="Once daily",
            proposed_duration=None,
        ),
    )
    assert cmd_add["interpretation_status"] == InterpretationStatus.READY_FOR_CONFIRMATION.value
    apply_add = client.post(
        "/api/consultations/correction/apply",
        json={
            "consultation_id": "cons-m7-2",
            "command_id": cmd_add["command_id"],
            "clinician_confirmed": True,
            "initiator_role": "DOCTOR",
            "command": cmd_add,
            "clinical_note": note,
        },
    )
    assert apply_add.status_code == 200
    add_data = apply_add.json()
    assert len(add_data["updated_clinical_note"]["prescription"]) == 3
    assert add_data["validation_status"] == ValidationStatus.MISSING.value
    assert add_data["clarification_required"] is True
    assert "prescription[2].duration" in add_data["missing_fields"]

    # 5. Remove medication
    cmd_rem = _interpret_with_mock(
        add_data["updated_clinical_note"],
        "Remove Cetirizine",
        GeminiCommandLLMOutput(
            action=CommandAction.REMOVE_MEDICATION,
            medication_name="Cetirizine",
        ),
    )
    apply_rem = client.post(
        "/api/consultations/correction/apply",
        json={
            "consultation_id": "cons-m7-2",
            "command_id": cmd_rem["command_id"],
            "clinician_confirmed": True,
            "initiator_role": "DOCTOR",
            "command": cmd_rem,
            "clinical_note": add_data["updated_clinical_note"],
        },
    )
    assert apply_rem.status_code == 200
    rem_data = apply_rem.json()
    assert len(rem_data["updated_clinical_note"]["prescription"]) == 2
    assert rem_data["validation_status"] == ValidationStatus.VERIFIED.value


def test_ambiguous_unsupported_missing_value_and_unconfirmed_rejected():
    note = _sample_clinical_note()

    # 6. Ambiguous target (matches both or neither when generic)
    cmd_amb = _interpret_with_mock(
        note,
        "Change duration to 3 days",
        GeminiCommandLLMOutput(
            action=CommandAction.CHANGE_DURATION,
            medication_name=None,
            proposed_value="3 days",
        ),
    )
    assert cmd_amb["interpretation_status"] == InterpretationStatus.CLARIFICATION_REQUIRED.value

    # Attempting to apply ambiguous command is rejected (400)
    bad_apply_amb = client.post(
        "/api/consultations/correction/apply",
        json={
            "consultation_id": "cons-m7-3",
            "command_id": cmd_amb["command_id"],
            "clinician_confirmed": True,
            "initiator_role": "DOCTOR",
            "command": cmd_amb,
            "clinical_note": note,
        },
    )
    assert bad_apply_amb.status_code == 400

    # 7. Unsupported command
    cmd_unsup = _interpret_with_mock(
        note,
        "Play music",
        GeminiCommandLLMOutput(
            action=CommandAction.UNSUPPORTED,
            clarification_message="Unsupported command.",
        ),
    )
    assert cmd_unsup["interpretation_status"] == InterpretationStatus.UNSUPPORTED.value

    # 8. Missing proposed value
    cmd_missing = _interpret_with_mock(
        note,
        "Change Paracetamol duration",
        GeminiCommandLLMOutput(
            action=CommandAction.CHANGE_DURATION,
            medication_name="Paracetamol",
            proposed_value="",
        ),
    )
    assert cmd_missing["interpretation_status"] == InterpretationStatus.MISSING_VALUE.value

    # 9/10. Unconfirmed correction (clinician_confirmed=False) rejected (400)
    cmd_ok = _interpret_with_mock(
        note,
        "Change Paracetamol duration to 3 days",
        GeminiCommandLLMOutput(
            action=CommandAction.CHANGE_DURATION,
            medication_name="Paracetamol",
            proposed_value="3 days",
        ),
    )
    unconfirmed_resp = client.post(
        "/api/consultations/correction/apply",
        json={
            "consultation_id": "cons-m7-3",
            "command_id": cmd_ok["command_id"],
            "clinician_confirmed": False,
            "initiator_role": "DOCTOR",
            "command": cmd_ok,
            "clinical_note": note,
        },
    )
    assert unconfirmed_resp.status_code == 400


def test_patient_and_caregiver_cannot_initiate_corrections_and_approval_invalidated():
    approval_store.clear()
    note = _sample_clinical_note()
    cid = "cons-m7-sec"
    summary = {
        "language": "kn",
        "localized_text": "ದಯವಿಟ್ಟು ಔಷಧಿ ತೆಗೆದುಕೊಳ್ಳಿ",
        "english_text": "Please take medication.",
    }
    rx_initial = [
        {
            "medicine_name": "Paracetamol",
            "dosage": "500 mg",
            "frequency": "Twice daily",
            "duration": "5 days",
            "uncertain": False,
        }
    ]

    # 15 & 16. Patient and Caregiver speech cannot initiate corrections
    for role in ("PATIENT", "CAREGIVER"):
        r_interp = client.post(
            "/api/consultations/correction/interpret",
            json={
                "consultation_id": cid,
                "command_text": "Change Paracetamol duration to 3 days",
                "initiator_role": role,
                "clinical_note": note,
            },
        )
        assert r_interp.status_code == 403

        r_apply = client.post(
            "/api/consultations/correction/apply",
            json={
                "consultation_id": cid,
                "command_id": "cmd-fake",
                "clinician_confirmed": True,
                "initiator_role": role,
                "command": {
                    "command_id": "cmd-fake",
                    "action": "CHANGE_DURATION",
                    "target_entity": "medication:Paracetamol",
                    "target_field": "duration",
                    "target_index": 0,
                    "proposed_value": "3 days",
                    "source_command_text": "Change Paracetamol duration to 3 days",
                    "interpretation_status": "READY_FOR_CONFIRMATION",
                    "requires_confirmation": True,
                },
                "clinical_note": note,
            },
        )
        assert r_apply.status_code == 403

    # 13 & 14. Approve first, then apply voice correction -> invalidates approval & changes hash
    app_resp = client.post(
        "/api/consultations/approve",
        json={
            "consultation_id": cid,
            "doctor_confirmed": True,
            "patient_summary": summary,
            "prescription": rx_initial,
        },
    )
    assert app_resp.status_code == 200
    old_hash = app_resp.json()["content_hash"]

    cmd_dur = _interpret_with_mock(
        note,
        "Change Paracetamol duration to 3 days",
        GeminiCommandLLMOutput(
            action=CommandAction.CHANGE_DURATION,
            medication_name="Paracetamol",
            proposed_value="3 days",
        ),
    )
    apply_resp = client.post(
        "/api/consultations/correction/apply",
        json={
            "consultation_id": cid,
            "command_id": cmd_dur["command_id"],
            "clinician_confirmed": True,
            "initiator_role": "DOCTOR",
            "command": cmd_dur,
            "clinical_note": note,
        },
    )
    assert apply_resp.status_code == 200
    assert apply_resp.json()["approval_invalidated"] is True

    # Old approval must now be rejected on /api/synthesize (403)
    synth_resp = client.post(
        "/api/synthesize",
        json={
            "consultation_id": cid,
            "text": summary["localized_text"],
            "language_code": "kn-IN",
            "patient_summary": summary,
            "prescription": rx_initial,
        },
    )
    assert synth_resp.status_code == 403

    # Re-approving with updated prescription produces a different SHA-256 content_hash
    rx_updated = [
        {
            "medicine_name": "Paracetamol",
            "dosage": "500 mg",
            "frequency": "Twice daily",
            "duration": "3 days",
            "uncertain": False,
        }
    ]
    reapp_resp = client.post(
        "/api/consultations/approve",
        json={
            "consultation_id": cid,
            "doctor_confirmed": True,
            "patient_summary": summary,
            "prescription": rx_updated,
        },
    )
    assert reapp_resp.status_code == 200
    assert reapp_resp.json()["content_hash"] != old_hash
