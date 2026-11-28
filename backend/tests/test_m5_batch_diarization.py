import asyncio
import io
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
import wave

from fastapi.testclient import TestClient
import pytest
from sarvamai.core.api_error import ApiError

from main import app
from schemas.consultation import GeminiClinicalExtraction
from schemas.prescription import ExtractedPrescriptionItem, ValidationStatus, VitalsDetected
from schemas.speech import SpeechTranscriptionResponse, TranscriptSegment
from services.clinical.consent_store import consent_store
from services.exceptions import (
    AudioValidationError,
    ProviderAuthError,
    ProviderRateLimitError,
    ProviderResponseError,
)
from services.speech.job_store import job_store
from services.speech.sarvam_batch_stt import SarvamBatchSTTProvider

client = TestClient(app)


def _make_wav_bytes(seconds: float, sample_rate: int = 8000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * int(seconds * sample_rate))
    return buf.getvalue()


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


def test_transcript_segment_schema_validation():
    seg = TranscriptSegment(
        segment_id="seg-001",
        speaker_id="Speaker 00",
        start_time=0.0,
        end_time=4.5,
        text="  Stomach pain since yesterday  ",
    )
    assert seg.text == "Stomach pain since yesterday"
    assert seg.speaker_id == "Speaker 00"

    seg_no_speaker = TranscriptSegment(
        segment_id="seg-002",
        speaker_id=None,
        start_time=4.5,
        end_time=8.0,
        text="Take antacid after food",
    )
    assert seg_no_speaker.speaker_id is None

    with pytest.raises(ValueError):
        TranscriptSegment(segment_id="seg-bad-1", text="   ")

    with pytest.raises(ValueError):
        TranscriptSegment(segment_id="seg-bad-2", speaker_id="   ", text="Hello")

    with pytest.raises(ValueError):
        TranscriptSegment(
            segment_id="seg-bad-3",
            start_time=5.0,
            end_time=2.0,
            text="Out of order",
        )

    with pytest.raises(ValueError):
        TranscriptSegment(
            segment_id="seg-bad-4",
            start_time=-1.0,
            end_time=2.0,
            text="Negative start",
        )


def test_batch_parse_diarized_output_neutral_labels_and_sorting():
    payload = {
        "transcript": "Second turn First turn",
        "language_code": "kn-IN",
        "diarized_transcript": {
            "entries": [
                {
                    "speaker_id": "SPEAKER_1",
                    "start_time_seconds": 5.2,
                    "end_time_seconds": 9.8,
                    "transcript": "Second turn",
                },
                {
                    "speaker_id": "0",
                    "start_time_seconds": 0.0,
                    "end_time_seconds": 4.9,
                    "transcript": "First turn",
                },
            ]
        },
    }

    parsed = SarvamBatchSTTProvider.parse_diarized_output(
        payload=payload,
        default_language="kn-IN",
        duration_seconds=45.0,
        job_id="sarvam-job-1",
    )
    assert parsed.diarization_available is True
    assert parsed.timestamps_available is True
    assert parsed.limitation_note is None
    assert len(parsed.segments) == 2
    assert parsed.segments[0].speaker_id == "Speaker 00"
    assert parsed.segments[0].text == "First turn"
    assert parsed.segments[1].speaker_id == "Speaker 01"
    assert parsed.segments[1].text == "Second turn"


def test_batch_parse_diarized_output_missing_speakers_and_flat_transcript():
    no_speaker_payload = {
        "transcript": "Only text",
        "language_code": "hi-IN",
        "segments": [
            {"start_time_seconds": 0.0, "end_time_seconds": 3.0, "text": "Only text"}
        ],
    }
    parsed_no_spk = SarvamBatchSTTProvider.parse_diarized_output(
        no_speaker_payload, "hi-IN", 40.0, "job-2"
    )
    assert parsed_no_spk.diarization_available is False
    assert parsed_no_spk.timestamps_available is True
    assert parsed_no_spk.limitation_note is not None

    flat_payload = {"transcript": "Flat only", "language_code": "en-IN"}
    parsed_flat = SarvamBatchSTTProvider.parse_diarized_output(
        flat_payload, "en-IN", 40.0, "job-3"
    )
    assert parsed_flat.diarization_available is False
    assert parsed_flat.timestamps_available is False
    assert "flat transcript" in (parsed_flat.limitation_note or "").lower()


def test_batch_parse_diarized_output_invalid_timestamps_raises():
    bad_payload = {
        "transcript": "Invalid",
        "diarized_transcript": {
            "entries": [
                {
                    "speaker_id": "0",
                    "start_time_seconds": 10.0,
                    "end_time_seconds": 2.0,
                    "transcript": "Bad timestamps",
                }
            ]
        },
    }
    with pytest.raises(ProviderResponseError):
        SarvamBatchSTTProvider.parse_diarized_output(bad_payload, "en-IN", 40.0, "job-bad")


def test_batch_submit_job_validates_limits_and_calls_saaras_v4():
    provider = SarvamBatchSTTProvider(api_key="test-key")

    # Over 600s rejected
    over_limit_wav = _make_wav_bytes(605.0, sample_rate=1000)
    with pytest.raises(AudioValidationError, match="600-second limit"):
        asyncio.run(
            provider.submit_job(over_limit_wav, "long.wav", "audio/wav", "kn", 605.0)
        )

    # Over 50MB rejected
    oversized_bytes = b"\x00" * (51 * 1024 * 1024)
    with pytest.raises(AudioValidationError, match="maximum allowed size"):
        asyncio.run(
            provider.submit_job(oversized_bytes, "huge.webm", "audio/webm", "kn", 120.0)
        )

    # Valid 45s WAV calls SarvamAI speech_to_text_job.create_job with Saaras v4 + diarization
    valid_45s_wav = _make_wav_bytes(45.0, sample_rate=4000)
    mock_job = MagicMock()
    mock_job.job_id = "sarvam-batch-123"
    mock_job.upload_files.return_value = True
    mock_job.start.return_value = SimpleNamespace(job_state="Running")

    mock_client = MagicMock()
    mock_client.speech_to_text_job.create_job.return_value = mock_job

    with patch("services.speech.sarvam_batch_stt.SarvamAI", return_value=mock_client):
        job_id, verified_dur = asyncio.run(
            provider.submit_job(valid_45s_wav, "opd.wav", "audio/wav", "kn", 45.0)
        )

    assert job_id == "sarvam-batch-123"
    assert verified_dur == pytest.approx(45.0, abs=0.5)
    mock_client.speech_to_text_job.create_job.assert_called_once_with(
        model="saaras:v4",
        mode="codemix",
        with_diarization=True,
        with_timestamps=True,
        timestamp_granularity="segment",
        language_code="kn-IN",
    )
    mock_job.upload_files.assert_called_once()
    mock_job.start.assert_called_once()


def test_batch_submit_job_maps_auth_and_rate_limit_errors():
    provider = SarvamBatchSTTProvider(api_key="test-key")
    valid_45s_wav = _make_wav_bytes(45.0, sample_rate=4000)

    mock_client = MagicMock()
    mock_client.speech_to_text_job.create_job.side_effect = ApiError(status_code=401, body="Unauthorized")
    with patch("services.speech.sarvam_batch_stt.SarvamAI", return_value=mock_client):
        with pytest.raises(ProviderAuthError):
            asyncio.run(provider.submit_job(valid_45s_wav, "opd.wav", "audio/wav", "kn", 45.0))

    mock_client.speech_to_text_job.create_job.side_effect = ApiError(status_code=429, body="Rate limit")
    with patch("services.speech.sarvam_batch_stt.SarvamAI", return_value=mock_client):
        with pytest.raises(ProviderRateLimitError):
            asyncio.run(provider.submit_job(valid_45s_wav, "opd.wav", "audio/wav", "kn", 45.0))


def test_batch_poll_job_once_states():
    provider = SarvamBatchSTTProvider(api_key="test-key")
    mock_client = MagicMock()

    # 1. Processing
    job_running = MagicMock()
    job_running.get_status.return_value = SimpleNamespace(job_state="Running")
    with patch("services.speech.sarvam_batch_stt.SarvamAI", return_value=mock_client), patch(
        "services.speech.sarvam_batch_stt.SpeechToTextJob", return_value=job_running
    ):
        state, result, err = asyncio.run(provider.poll_job_once("job-run", "kn", 45.0))
    assert state == "processing"
    assert result is None
    assert err is None

    # 2. Failed
    job_failed = MagicMock()
    job_failed.get_status.return_value = SimpleNamespace(
        job_state="Failed", error_message="Audio corrupted"
    )
    with patch("services.speech.sarvam_batch_stt.SarvamAI", return_value=mock_client), patch(
        "services.speech.sarvam_batch_stt.SpeechToTextJob", return_value=job_failed
    ):
        state, result, err = asyncio.run(provider.poll_job_once("job-fail", "kn", 45.0))
    assert state == "failed"
    assert result is None
    assert err == "Audio corrupted"

    # 3. Completed with diarized JSON output
    def _write_output(output_dir: str) -> bool:
        out_file = Path(output_dir) / "opd.wav.json"
        out_file.write_text(
            json.dumps(
                {
                    "transcript": "Doctor hello Patient hello",
                    "language_code": "en-IN",
                    "diarized_transcript": {
                        "entries": [
                            {
                                "speaker_id": "0",
                                "start_time_seconds": 0.0,
                                "end_time_seconds": 2.0,
                                "transcript": "Doctor hello",
                            },
                            {
                                "speaker_id": "1",
                                "start_time_seconds": 2.5,
                                "end_time_seconds": 4.5,
                                "transcript": "Patient hello",
                            },
                        ]
                    },
                }
            ),
            encoding="utf-8",
        )
        return True

    job_done = MagicMock()
    job_done.get_status.return_value = SimpleNamespace(job_state="Completed")
    job_done.download_outputs.side_effect = _write_output

    with patch("services.speech.sarvam_batch_stt.SarvamAI", return_value=mock_client), patch(
        "services.speech.sarvam_batch_stt.SpeechToTextJob", return_value=job_done
    ):
        state, result, err = asyncio.run(provider.poll_job_once("job-done", "en", 45.0))
    assert state == "completed"
    assert err is None
    assert result is not None
    assert result.diarization_available is True
    assert len(result.segments) == 2
    assert result.segments[0].speaker_id == "Speaker 00"
    assert result.segments[1].speaker_id == "Speaker 01"


def test_transcribe_endpoint_sync_vs_batch_routing_and_consent_isolation():
    consent_store.clear()
    job_store.clear()

    # Check /api/status exposes 600s limit
    status_resp = client.get("/api/status")
    assert status_resp.status_code == 200
    assert status_resp.json()["max_consultation_duration_seconds"] == 600

    cid_short = "cons-m5-short"
    tok_short = _record_valid_consent(cid_short)
    wav_short = _make_wav_bytes(5.0)

    sync_result = SpeechTranscriptionResponse(
        transcript="Short clip text",
        detected_language="kn-IN",
        provider="sarvam:saaras-v3-rest",
        processing_mode="live",
        processing_status="completed",
        duration_seconds=5.0,
    )

    with patch("routes.consultation.SarvamSTTProvider.transcribe", new=AsyncMock(return_value=sync_result)):
        resp_short = client.post(
            "/api/consultations/transcribe",
            files={"file": ("short.wav", wav_short, "audio/wav")},
            data={
                "language": "kn",
                "duration_seconds": "5.0",
                "consultation_id": cid_short,
                "consent_token": tok_short,
            },
        )
    assert resp_short.status_code == 200
    short_data = resp_short.json()
    assert short_data["routing_mode"] == "sync"
    assert short_data["status"] == "completed"
    assert short_data["result"]["transcript"] == "Short clip text"

    # Multi-minute (>30s) routes to batch
    cid_long = "cons-m5-long"
    tok_long = _record_valid_consent(cid_long)
    wav_long = _make_wav_bytes(45.0, sample_rate=4000)

    batch_diarized = SpeechTranscriptionResponse(
        transcript="Speaker 00 line Speaker 01 line",
        detected_language="hi-IN",
        provider="sarvam:saaras-v4-batch",
        processing_mode="live",
        processing_status="completed",
        duration_seconds=45.0,
        job_id="sarvam-job-xyz",
        diarization_available=True,
        timestamps_available=True,
        segments=[
            TranscriptSegment(
                segment_id="seg-001",
                speaker_id="Speaker 00",
                start_time=0.0,
                end_time=12.0,
                text="Speaker 00 line",
            ),
            TranscriptSegment(
                segment_id="seg-002",
                speaker_id="Speaker 01",
                start_time=13.0,
                end_time=25.0,
                text="Speaker 01 line",
            ),
        ],
    )

    with patch(
        "routes.consultation.SarvamBatchSTTProvider.submit_job",
        new=AsyncMock(return_value=("sarvam-job-xyz", 45.0)),
    ):
        resp_long = client.post(
            "/api/consultations/transcribe",
            files={"file": ("long.wav", wav_long, "audio/wav")},
            data={
                "language": "hi",
                "duration_seconds": "45.0",
                "consultation_id": cid_long,
                "consent_token": tok_long,
            },
        )
    assert resp_long.status_code == 200
    long_data = resp_long.json()
    assert long_data["routing_mode"] == "batch"
    assert long_data["status"] == "processing"
    batch_job_id = long_data["job_id"]

    # Cross-consultation polling must be rejected (403)
    cross_poll = client.get(
        f"/api/consultations/transcribe/{batch_job_id}",
        params={"consultation_id": cid_short, "consent_token": tok_short},
    )
    assert cross_poll.status_code == 403

    # Missing consent token on polling must be rejected (422/403)
    no_tok_poll = client.get(
        f"/api/consultations/transcribe/{batch_job_id}",
        params={"consultation_id": cid_long, "consent_token": "wrong-token"},
    )
    assert no_tok_poll.status_code == 403

    # Valid polling completes job
    with patch(
        "routes.consultation.SarvamBatchSTTProvider.poll_job_once",
        new=AsyncMock(return_value=("completed", batch_diarized, None)),
    ):
        ok_poll = client.get(
            f"/api/consultations/transcribe/{batch_job_id}",
            params={"consultation_id": cid_long, "consent_token": tok_long},
        )
    assert ok_poll.status_code == 200
    poll_data = ok_poll.json()
    assert poll_data["status"] == "completed"
    assert poll_data["result"]["diarization_available"] is True
    assert len(poll_data["result"]["segments"]) == 2

    # Extraction endpoint enforces consent and returns structured note
    mock_extraction = GeminiClinicalExtraction(
        chief_complaint="Fever for 2 days",
        symptom_duration="2 days",
        vitals=VitalsDetected(temperature="101 F"),
        clinical_assessment="Viral fever",
        prescription=[
            ExtractedPrescriptionItem(
                medicine_name="Paracetamol",
                dosage="500 mg",
                frequency="SOS",
                duration="3 days",
                validation_status=ValidationStatus.VERIFIED,
            )
        ],
        patient_summary_localized="बुखार के लिए आराम करें",
        patient_summary_english="Rest for fever",
    )

    bad_extract = client.post(
        "/api/consultations/extract",
        json={
            "consultation_id": cid_long,
            "consent_token": "invalid-token",
            "transcript": "Fever for 2 days",
            "detected_language": "hi-IN",
        },
    )
    assert bad_extract.status_code == 403

    with patch(
        "routes.consultation.GeminiClinicalExtractor.extract",
        new=AsyncMock(return_value=mock_extraction),
    ):
        ok_extract = client.post(
            "/api/consultations/extract",
            json={
                "consultation_id": cid_long,
                "consent_token": tok_long,
                "transcript": "Fever for 2 days",
                "detected_language": "hi-IN",
            },
        )
    assert ok_extract.status_code == 200
    assert ok_extract.json()["clinical_note"]["chief_complaint"] == "Fever for 2 days"
