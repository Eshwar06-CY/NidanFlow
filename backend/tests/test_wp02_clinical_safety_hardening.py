import asyncio
import io
import json
import time
import wave
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
import pytest

from config import settings
from main import app
from schemas.consultation import GeminiClinicalExtraction
from schemas.prescription import (
    ExtractedPrescriptionItem,
    PrescriptionIntent,
    VitalsDetected,
)
from schemas.speech import SpeechTranscriptionResponse
from services.clinical.consent_store import consent_store
from services.clinical.gemini_extractor import GeminiClinicalExtractor
from services.clinical.validator import ClinicalValidationEngine
from services.clinical.voice_correction import VoiceCorrectionInterpreter
from services.exceptions import AudioValidationError, ProviderResponseError
from services.orchestration.consultation_pipeline import ConsultationPipeline
from services.speech.audio_inspector import read_bounded_upload

client = TestClient(app)


def _make_wav_bytes(seconds: float = 1.0, sample_rate: int = 8000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * int(seconds * sample_rate))
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Priority 1: Clinical Extraction Correctness (prescription_intent & safety)
# ---------------------------------------------------------------------------


def test_gemini_extractor_preserves_explicit_no_medication_intent_and_provenance():
    payload = {
        "chief_complaint": "Mild viral URI",
        "clinical_assessment": "Self-limiting viral illness",
        "prescription": [],
        "prescription_intent": "NO_MEDICATION_PRESCRIBED",
        "no_medication_decision_evidence": "No medicines are needed right now, only rest and fluids.",
        "no_medication_decision_provenance": {
            "source_segment_ids": ["seg-doc-1"],
            "source_speaker_id": "Speaker 00",
            "source_role": "DOCTOR",
            "attribution_status": "CONFIRMED",
            "excerpt": "No medicines are needed right now, only rest and fluids.",
        },
        "patient_advice": "Rest and drink warm fluids.",
        "patient_summary_en": "No medicines needed; rest and drink warm fluids.",
    }
    extractor = GeminiClinicalExtractor(api_key="mock-key")
    with patch("services.clinical.gemini_extractor.genai.Client") as mock_client_cls:
        client_inst = MagicMock()
        client_inst.models.generate_content.return_value = MagicMock(text=json.dumps(payload))
        mock_client_cls.return_value = client_inst

        extraction = asyncio.run(extractor.extract("Doctor: No medicines needed.", "en-IN"))

    assert extraction.prescription_intent == PrescriptionIntent.NO_MEDICATION_PRESCRIBED
    assert extraction.no_medication_decision_evidence == (
        "No medicines are needed right now, only rest and fluids."
    )
    assert extraction.no_medication_decision_provenance is not None
    assert extraction.no_medication_decision_provenance.source_role.value == "DOCTOR"

    validation = ClinicalValidationEngine.validate(extraction)
    assert validation.prescription_intent == PrescriptionIntent.NO_MEDICATION_PRESCRIBED


def test_gemini_extractor_never_infers_no_medication_from_empty_rx_list():
    payload = {
        "chief_complaint": "Fever",
        "clinical_assessment": "Viral fever",
        "prescription": [],
        "prescription_intent": "NOT_YET_DOCUMENTED",
        "patient_advice": "Monitor temperature.",
    }
    extractor = GeminiClinicalExtractor(api_key="mock-key")
    with patch("services.clinical.gemini_extractor.genai.Client") as mock_client_cls:
        client_inst = MagicMock()
        client_inst.models.generate_content.return_value = MagicMock(text=json.dumps(payload))
        mock_client_cls.return_value = client_inst

        extraction = asyncio.run(extractor.extract("Doctor: Monitor temperature.", "en-IN"))

    assert extraction.prescription_intent == PrescriptionIntent.NOT_YET_DOCUMENTED
    validation = ClinicalValidationEngine.validate(extraction)
    assert validation.prescription_intent == PrescriptionIntent.NOT_YET_DOCUMENTED


def test_gemini_extractor_rejects_malformed_json_before_validation():
    extractor = GeminiClinicalExtractor(api_key="mock-key")
    with patch("services.clinical.gemini_extractor.genai.Client") as mock_client_cls:
        client_inst = MagicMock()
        client_inst.models.generate_content.return_value = MagicMock(text="{not-valid-json")
        mock_client_cls.return_value = client_inst

        with pytest.raises(ProviderResponseError, match="malformed structured clinical output"):
            asyncio.run(extractor.extract("Patient has cough.", "en-IN"))


# ---------------------------------------------------------------------------
# Priority 2: Asynchronous Runtime Safety (non-blocking Gemini calls)
# ---------------------------------------------------------------------------


def test_gemini_extractor_does_not_block_event_loop():
    payload = {
        "chief_complaint": "Headache",
        "prescription": [],
        "prescription_intent": "NOT_YET_DOCUMENTED",
    }

    def slow_generate_content(**kwargs):
        time.sleep(0.12)
        return MagicMock(text=json.dumps(payload))

    async def run_concurrent():
        extractor = GeminiClinicalExtractor(api_key="mock-key")
        ticks = 0

        async def ticker():
            nonlocal ticks
            for _ in range(5):
                await asyncio.sleep(0.02)
                ticks += 1

        with patch("services.clinical.gemini_extractor.genai.Client") as mock_client_cls:
            client_inst = MagicMock()
            client_inst.models.generate_content.side_effect = slow_generate_content
            mock_client_cls.return_value = client_inst

            res, _ = await asyncio.gather(
                extractor.extract("Patient has headache.", "en-IN"),
                ticker(),
            )
            return res, ticks

    result, ticks = asyncio.run(run_concurrent())
    assert result.chief_complaint == "Headache"
    assert ticks >= 3


def test_voice_correction_interpreter_does_not_block_event_loop():
    llm_payload = {
        "action": "CORRECT_VITAL",
        "vital_field": "bp",
        "proposed_value": "130/80 mmHg",
    }

    def slow_generate_content(**kwargs):
        time.sleep(0.12)
        return MagicMock(text=json.dumps(llm_payload))

    async def run_concurrent():
        interpreter = VoiceCorrectionInterpreter(api_key="mock-key")
        ticks = 0

        async def ticker():
            nonlocal ticks
            for _ in range(5):
                await asyncio.sleep(0.02)
                ticks += 1

        with patch("services.clinical.voice_correction.genai.Client") as mock_client_cls:
            client_inst = MagicMock()
            client_inst.models.generate_content.side_effect = slow_generate_content
            mock_client_cls.return_value = client_inst

            cmd, _ = await asyncio.gather(
                interpreter.interpret("Change BP to 130/80", {"vitals": {"bp": "120/80"}}),
                ticker(),
            )
            return cmd, ticks

    cmd, ticks = asyncio.run(run_concurrent())
    assert cmd.proposed_value == "130/80 mmHg"
    assert ticks >= 3


# ---------------------------------------------------------------------------
# Priority 3: Audio Upload Safety (bounded chunked reading)
# ---------------------------------------------------------------------------


def test_read_bounded_upload_stops_reading_early_on_oversized_stream():
    class FakeUpload:
        def __init__(self, chunk_size: int, total_chunks: int):
            self.chunk_size = chunk_size
            self.total_chunks = total_chunks
            self.reads = 0

        async def read(self, size: int = -1) -> bytes:
            if self.reads >= self.total_chunks:
                return b""
            self.reads += 1
            return b"x" * self.chunk_size

    upload = FakeUpload(chunk_size=1024, total_chunks=100)  # 100 KB total
    with pytest.raises(AudioValidationError, match="exceeds the maximum allowed size"):
        asyncio.run(read_bounded_upload(upload, max_bytes=4096, chunk_size=1024))

    # Stopped at chunk 5 (5120 > 4096), never read all 100 chunks
    assert upload.reads == 5


def test_oversized_upload_rejected_before_provider_on_all_audio_routes(monkeypatch):
    consent_store.clear()
    token_resp = client.post(
        "/api/consultations/consent",
        json={"consultation_id": "cons-oversize", "recording_accepted": True},
    )
    token = token_resp.json()["consent_token"]

    monkeypatch.setattr(settings, "MAX_AUDIO_UPLOAD_BYTES", 1024)
    monkeypatch.setattr(settings, "MAX_BATCH_UPLOAD_BYTES", 2048)

    oversized_short = b"a" * 2048
    oversized_batch = b"b" * 4096

    r1 = client.post(
        "/api/speech/transcribe",
        files={"file": ("big.wav", oversized_short, "audio/wav")},
        data={"consent_confirmed": "true"},
    )
    assert r1.status_code == 400

    r2 = client.post(
        "/api/process-consultation",
        files={"file": ("big.wav", oversized_short, "audio/wav")},
        data={"consultation_id": "cons-oversize", "consent_token": token},
    )
    assert r2.status_code == 400

    r3 = client.post(
        "/api/consultations/correction/transcribe",
        files={"file": ("big.wav", oversized_short, "audio/wav")},
        data={"initiator_role": "DOCTOR"},
    )
    assert r3.status_code == 400

    r4 = client.post(
        "/api/consultations/transcribe",
        files={"file": ("big.wav", oversized_batch, "audio/wav")},
        data={"consultation_id": "cons-oversize", "consent_token": token},
    )
    assert r4.status_code == 400


# ---------------------------------------------------------------------------
# Priority 4: Consent Enforcement on /api/speech/transcribe
# ---------------------------------------------------------------------------


def test_speech_transcribe_enforces_consent_boundary():
    consent_store.clear()
    wav_bytes = _make_wav_bytes(1.0)

    # 1. Missing both standalone consent_confirmed and consultation consent -> 403
    r_missing = client.post(
        "/api/speech/transcribe",
        files={"file": ("clip.wav", wav_bytes, "audio/wav")},
        data={"language": "kn"},
    )
    assert r_missing.status_code == 403

    # 2. Providing consultation_id without valid consent_token -> 403 (even if consent_confirmed=true)
    r_bad_cons = client.post(
        "/api/speech/transcribe",
        files={"file": ("clip.wav", wav_bytes, "audio/wav")},
        data={
            "language": "kn",
            "consultation_id": "cons-speech-1",
            "consent_token": "wrong-token",
            "consent_confirmed": "true",
        },
    )
    assert r_bad_cons.status_code == 403

    # 3. Standalone consent_confirmed=true -> allowed
    mock_stt = SpeechTranscriptionResponse(
        transcript="Hello",
        detected_language="en-IN",
        provider="sarvam:saaras-v4",
        processing_mode="live",
        processing_status="completed",
        duration_seconds=1.0,
    )
    with patch("routes.speech.SarvamSTTProvider") as mock_stt_cls:
        mock_stt_cls.return_value.transcribe = AsyncMock(return_value=mock_stt)
        r_standalone = client.post(
            "/api/speech/transcribe",
            files={"file": ("clip.wav", wav_bytes, "audio/wav")},
            data={"language": "en", "consent_confirmed": "true"},
        )
        assert r_standalone.status_code == 200
        assert r_standalone.json()["transcript"] == "Hello"


# ---------------------------------------------------------------------------
# Priority 5: Pipeline Consistency (ConsultationPipeline vs /extract)
# ---------------------------------------------------------------------------


def test_consultation_pipeline_preserves_clinical_fields_and_blocks_summary_without_doctor():
    wav_bytes = _make_wav_bytes(1.0)
    mock_stt = SpeechTranscriptionResponse(
        transcript="ನನಗೆ 3 ದಿನದಿಂದ ಜ್ವರ ಇದೆ, ಪೆನ್ಸಿಲಿನ್ ಅಲರ್ಜಿ ಇದೆ.",
        detected_language="kn-IN",
        provider="sarvam:saaras-v4",
        processing_mode="live",
        processing_status="completed",
        duration_seconds=1.0,
    )
    # Patient-only extraction (no assessment, no prescription, no patient_advice)
    # but Gemini erroneously populated patient_summary_kn
    mock_extraction = GeminiClinicalExtraction(
        chief_complaint="Fever",
        symptom_duration="3 days",
        vitals_detected=VitalsDetected(),
        clinical_assessment=None,
        prescription=[],
        patient_advice=None,
        patient_summary_kn="UNSAFE LLM SUMMARY THAT MUST BE SUPPRESSED",
        patient_summary_en="UNSAFE ENGLISH SUMMARY",
        historical_medications=["Metformin 500mg (past)"],
        allergies=["Penicillin"],
        medical_history=["Type 2 Diabetes"],
        caregiver_context=["Daughter accompanied patient"],
        unassigned_clinical_flags=["Unattributed diet note"],
    )

    mock_stt_provider = MagicMock()
    mock_stt_provider.api_key = "test-sarvam"
    mock_stt_provider.transcribe = AsyncMock(return_value=mock_stt)

    mock_extractor = MagicMock()
    mock_extractor.api_key = "test-gemini"
    mock_extractor.extract = AsyncMock(return_value=mock_extraction)

    pipeline = ConsultationPipeline(
        stt_provider=mock_stt_provider,
        clinical_extractor=mock_extractor,
    )
    res = asyncio.run(
        pipeline.process_consultation(
            audio_bytes=wav_bytes,
            filename="test.wav",
            content_type="audio/wav",
            language_preference="kn",
            duration_seconds=1.0,
            consultation_id="cons-pipeline-consistency",
        )
    )

    assert res.has_doctor_speech is False
    assert "UNSAFE" not in res.patient_summary.localized_text
    assert "UNSAFE" not in res.patient_summary.english_text
    assert res.historical_medications == ["Metformin 500mg (past)"]
    assert res.allergies == ["Penicillin"]
    assert res.medical_history == ["Type 2 Diabetes"]
    assert res.caregiver_context == ["Daughter accompanied patient"]
    assert "Unattributed diet note" in res.unassigned_clinical_flags
    assert res.prescription_intent == PrescriptionIntent.NOT_YET_DOCUMENTED


def test_extract_endpoint_respects_language_preference_over_detected_english():
    consent_store.clear()
    token_resp = client.post(
        "/api/consultations/consent",
        json={"consultation_id": "cons-lang-pref", "recording_accepted": True},
    )
    token = token_resp.json()["consent_token"]

    mock_extraction = GeminiClinicalExtraction(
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
            )
        ],
        patient_summary_kn="ಕನ್ನಡ ಸಾರಾಂಶ",
        patient_summary_hi="हिंदी सारांश",
        patient_summary_en="Take Paracetamol 500 mg twice daily for 3 days.",
    )
    with patch("routes.consultation.GeminiClinicalExtractor") as mock_gem_cls:
        mock_gem_cls.return_value.extract = AsyncMock(return_value=mock_extraction)
        resp = client.post(
            "/api/consultations/extract",
            json={
                "consultation_id": "cons-lang-pref",
                "consent_token": token,
                "transcript": "Fever for 2 days, take Paracetamol 500 mg twice daily for 3 days.",
                "detected_language": "en-IN",
                "language_preference": "hi",
            },
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["patient_summary"]["language"] == "hi"
    assert body["patient_summary"]["localized_text"] == "हिंदी सारांश"
