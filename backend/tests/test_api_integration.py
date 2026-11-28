import io
import wave
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from main import app
from schemas.consultation import GeminiClinicalExtraction
from schemas.prescription import ExtractedPrescriptionItem, ValidationStatus, VitalsDetected
from schemas.speech import SpeechTranscriptionResponse
from services.clinical.approval_store import approval_store
from services.clinical.consent_store import consent_store

client = TestClient(app)


def _make_wav_bytes(seconds: float = 2.0, sample_rate: int = 8000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * int(seconds * sample_rate))
    return buf.getvalue()


def _valid_approval_payload(consultation_id: str = "cons-test-1"):
    return {
        "consultation_id": consultation_id,
        "doctor_confirmed": True,
        "patient_summary": {
            "language": "kn",
            "localized_text": "ದಯವಿಟ್ಟು ವಿಶ್ರಾಂತಿ ಪಡೆಯಿರಿ",
            "english_text": "Please take rest.",
        },
        "prescription": [
            {
                "medicine_name": "Demo-Paracetamol",
                "dosage": "500 mg",
                "frequency": "Twice daily",
                "duration": "3 days",
                "uncertain": False,
            }
        ],
    }


def test_health_and_provider_status_without_keys():
    health_resp = client.get("/api/health")
    assert health_resp.status_code == 200
    assert health_resp.json()["status"] == "ok"

    status_resp = client.get("/api/status")
    assert status_resp.status_code == 200
    data = status_resp.json()
    assert data["operating_mode"] in ("demo", "live")
    assert "sarvam_configured" in data
    assert "gemini_configured" in data


def _record_valid_consent(consultation_id: str = "cons-test-1", caregiver: bool = False) -> str:
    resp = client.post(
        "/api/consultations/consent",
        json={
            "consultation_id": consultation_id,
            "recording_accepted": True,
            "caregiver_sharing_accepted": caregiver,
            "consent_version": "1.0.0",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["recording_consented"] is True
    assert data["caregiver_sharing_consented"] is caregiver
    assert data["consent_token"]
    return data["consent_token"]


def test_process_consultation_blocks_missing_declined_and_mismatched_consent():
    consent_store.clear()
    wav_bytes = _make_wav_bytes(2.0)

    # 1. Missing consent
    r_missing = client.post(
        "/api/process-consultation",
        files={"file": ("test.wav", wav_bytes, "audio/wav")},
        data={"language": "kn", "duration_seconds": "2.0", "consultation_id": "cons-no-consent"},
    )
    assert r_missing.status_code == 403

    # 2. Declined consent blocks processing and cannot authorize caregiver sharing
    r_declined_rec = client.post(
        "/api/consultations/consent",
        json={
            "consultation_id": "cons-declined",
            "recording_accepted": False,
            "caregiver_sharing_accepted": True,
            "consent_version": "1.0.0",
        },
    )
    assert r_declined_rec.status_code == 200
    assert r_declined_rec.json()["recording_consented"] is False
    assert r_declined_rec.json()["caregiver_sharing_consented"] is False
    assert r_declined_rec.json()["consent_token"] == ""

    r_declined = client.post(
        "/api/process-consultation",
        files={"file": ("test.wav", wav_bytes, "audio/wav")},
        data={"language": "kn", "duration_seconds": "2.0", "consultation_id": "cons-declined"},
    )
    assert r_declined.status_code == 403

    # 3. Consent from consultation A cannot be reused for consultation B
    token_a = _record_valid_consent("cons-a", caregiver=False)
    r_reuse = client.post(
        "/api/process-consultation",
        files={"file": ("test.wav", wav_bytes, "audio/wav")},
        data={
            "language": "kn",
            "duration_seconds": "2.0",
            "consultation_id": "cons-b",
            "consent_token": token_a,
        },
    )
    assert r_reuse.status_code == 403


def test_process_consultation_rejects_unconfigured_providers():
    consent_store.clear()
    token = _record_valid_consent("cons-unconfigured")
    wav_bytes = _make_wav_bytes(2.0)
    with (
        patch("services.orchestration.consultation_pipeline.SarvamSTTProvider") as mock_stt_cls,
        patch("services.orchestration.consultation_pipeline.GeminiClinicalExtractor") as mock_gem_cls,
    ):
        mock_stt_cls.validate_audio_input.return_value = ("audio/wav", 2.0)
        mock_stt_cls.return_value.api_key = ""
        mock_gem_cls.return_value.api_key = ""
        resp = client.post(
            "/api/process-consultation",
            files={"file": ("test.wav", wav_bytes, "audio/wav")},
            data={
                "language": "kn",
                "duration_seconds": "2.0",
                "consultation_id": "cons-unconfigured",
                "consent_token": token,
            },
        )
        assert resp.status_code == 503


def test_process_consultation_success_with_mocked_providers():
    consent_store.clear()
    token = _record_valid_consent("cons-mocked-ok", caregiver=False)
    wav_bytes = _make_wav_bytes(2.0)
    mock_stt = SpeechTranscriptionResponse(
        transcript="ಹೊಟ್ಟೆಯಲ್ಲಿ ಉರಿ ಇದೆ, Demo-Antacid 10 ml ಕೊಡಿ",
        detected_language="kn-IN",
        provider="sarvam:saaras-v4",
        processing_mode="live",
        processing_status="completed",
        duration_seconds=2.0,
    )
    mock_extraction = GeminiClinicalExtraction(
        chief_complaint="Stomach burning",
        vernacular_transcript=mock_stt.transcript,
        english_transcript="Stomach burning, give Demo-Antacid 10 ml",
        symptom_duration="3 days",
        vitals_detected=VitalsDetected(bp="130/85 mmHg", pulse="82 bpm"),
        clinical_assessment="Possible gastritis",
        prescription=[
            ExtractedPrescriptionItem(
                medicine_name="Demo-Antacid",
                dosage="10 ml",
                frequency="Twice daily",
                duration=None,
                confidence_status="NEEDS_REVIEW",
                explicitly_spoken=True,
            )
        ],
        patient_summary_kn="ದಯವಿಟ್ಟು ವೈದ್ಯರ ಸಲಹೆ ಅನುಸರಿಸಿ.",
        patient_summary_en="Please follow your doctor's instructions.",
        clarification_required=True,
    )

    with (
        patch("services.orchestration.consultation_pipeline.SarvamSTTProvider") as mock_stt_cls,
        patch("services.orchestration.consultation_pipeline.GeminiClinicalExtractor") as mock_gem_cls,
    ):
        mock_stt_cls.validate_audio_input.return_value = ("audio/wav", 2.0)
        mock_stt_inst = mock_stt_cls.return_value
        mock_stt_inst.api_key = "test-sarvam"
        mock_stt_inst.transcribe = AsyncMock(return_value=mock_stt)

        mock_gem_inst = mock_gem_cls.return_value
        mock_gem_inst.api_key = "test-gemini"
        mock_gem_inst.extract = AsyncMock(return_value=mock_extraction)

        resp = client.post(
            "/api/process-consultation",
            files={"file": ("test.wav", wav_bytes, "audio/wav")},
            data={
                "language": "kn",
                "duration_seconds": "2.0",
                "consultation_id": "cons-mocked-ok",
                "consent_token": token,
            },
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["processing_mode"] == "live"
    assert body["validation_status"] == ValidationStatus.MISSING.value
    assert body["clarification_required"] is True
    assert "prescription[0].duration" in body["missing_fields"]


def test_synthesize_blocks_missing_approval():
    approval_store.clear()
    payload = _valid_approval_payload("cons-unapproved")
    resp = client.post(
        "/api/synthesize",
        json={
            "consultation_id": "cons-unapproved",
            "text": payload["patient_summary"]["localized_text"],
            "language_code": "kn-IN",
            "patient_summary": payload["patient_summary"],
            "prescription": payload["prescription"],
        },
    )
    assert resp.status_code == 403
    assert "not been approved" in resp.json()["detail"]


def test_synthesize_blocks_mismatched_consultation_and_edited_content():
    approval_store.clear()
    payload = _valid_approval_payload("cons-alpha")
    approve_resp = client.post("/api/consultations/approve", json=payload)
    assert approve_resp.status_code == 200

    # Mismatched consultation ID
    mismatch_resp = client.post(
        "/api/synthesize",
        json={
            "consultation_id": "cons-beta",
            "text": payload["patient_summary"]["localized_text"],
            "language_code": "kn-IN",
            "patient_summary": payload["patient_summary"],
            "prescription": payload["prescription"],
        },
    )
    assert mismatch_resp.status_code == 403

    # Edited prescription after approval invalidates approval
    edited_rx = [dict(payload["prescription"][0], duration="10 days")]
    edited_resp = client.post(
        "/api/synthesize",
        json={
            "consultation_id": "cons-alpha",
            "text": payload["patient_summary"]["localized_text"],
            "language_code": "kn-IN",
            "patient_summary": payload["patient_summary"],
            "prescription": edited_rx,
        },
    )
    assert edited_resp.status_code == 403
    assert "invalidated" in edited_resp.json()["detail"].lower()


def test_valid_approval_allows_synthesize_and_fallback():
    approval_store.clear()
    payload = _valid_approval_payload("cons-valid")
    approve_resp = client.post("/api/consultations/approve", json=payload)
    assert approve_resp.status_code == 200
    assert approve_resp.json()["approved"] is True

    with patch("routes.synthesis.SarvamTTSProvider") as mock_tts_cls:
        from services.exceptions import ProviderNotConfiguredError

        mock_tts_cls.return_value.synthesize = AsyncMock(
            side_effect=ProviderNotConfiguredError("SARVAM_API_KEY not configured")
        )
        synth_resp = client.post(
            "/api/synthesize",
            json={
                "consultation_id": "cons-valid",
                "text": payload["patient_summary"]["localized_text"],
                "language_code": "kn-IN",
                "patient_summary": payload["patient_summary"],
                "prescription": payload["prescription"],
            },
        )
        assert synth_resp.status_code == 200
        data = synth_resp.json()
        assert data["fallback_recommended"] is True
        assert data["audio_base64"] is None


def test_approve_allows_empty_prescription_when_no_medication_prescribed():
    approval_store.clear()
    payload = _valid_approval_payload("cons-no-rx")
    payload["prescription"] = []
    approve_resp = client.post("/api/consultations/approve", json=payload)
    assert approve_resp.status_code == 200
    assert approve_resp.json()["approved"] is True
