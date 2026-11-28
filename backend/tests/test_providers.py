import asyncio
import io
import struct
import wave
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from sarvamai.core.api_error import ApiError

from services.clinical.gemini_extractor import GeminiClinicalExtractor
from services.exceptions import (
    AudioValidationError,
    ProviderAuthError,
    ProviderNotConfiguredError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
)
from services.speech.sarvam_stt import SarvamSTTProvider
from services.tts.sarvam_tts import SarvamTTSProvider


def _make_wav_bytes(seconds: float, sample_rate: int = 8000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * int(seconds * sample_rate))
    return buf.getvalue()


def _make_minimal_webm_bytes(seconds: float) -> bytes:
    """Build a minimal valid EBML WebM header + Segment + Info(TimecodeScale=1ms, Duration)."""
    duration_ms = seconds * 1000.0
    duration_elem = b"\x44\x89\x88" + struct.pack(">d", duration_ms)
    timecode_scale_elem = b"\x2a\xd7\xb1\x83" + (1_000_000).to_bytes(3, "big")
    info_payload = timecode_scale_elem + duration_elem
    info_elem = b"\x15\x49\xa9\x66" + bytes([0x80 | len(info_payload)]) + info_payload
    segment_elem = b"\x18\x53\x80\x67" + bytes([0x80 | len(info_elem)]) + info_elem
    ebml_header = b"\x1a\x45\xdf\xa3\x84\x42\x86\x81\x01"
    return ebml_header + segment_elem


def _make_streaming_webm_bytes(seconds: float) -> bytes:
    """Build a streaming WebM (no Info.Duration 0x4489, using Cluster Timecode 0xE7 + SimpleBlock)."""
    cluster_ms = int(seconds * 1000)
    tc_bytes = cluster_ms.to_bytes(4, "big")
    timecode_elem = b"\xe7" + bytes([0x80 | len(tc_bytes)]) + tc_bytes
    # SimpleBlock: track 1 (0x81), rel_ts=0 (0x0000), flags=0x80, 1 dummy byte
    sb_payload = b"\x81\x00\x00\x80\x00"
    simple_block_elem = b"\xa3" + bytes([0x80 | len(sb_payload)]) + sb_payload
    cluster_elem = b"\x1f\x43\xb6\x75\x01\xff\xff\xff\xff\xff\xff\xff" + timecode_elem + simple_block_elem
    segment_elem = b"\x18\x53\x80\x67\x01\xff\xff\xff\xff\xff\xff\xff" + cluster_elem
    ebml_header = b"\x1a\x45\xdf\xa3\x84\x42\x86\x81\x01"
    return ebml_header + segment_elem


def test_sarvam_stt_missing_api_key():
    provider = SarvamSTTProvider(api_key="")
    wav_bytes = _make_wav_bytes(2.0)
    with pytest.raises(ProviderNotConfiguredError):
        asyncio.run(provider.transcribe(wav_bytes, "clip.wav", "audio/wav", "kn", 2.0))


def test_sarvam_stt_rejects_over_30_second_clip_by_metadata():
    provider = SarvamSTTProvider(api_key="test-key")
    wav_bytes = _make_wav_bytes(2.0)
    with pytest.raises(AudioValidationError, match="30-second limit"):
        asyncio.run(provider.transcribe(wav_bytes, "clip.wav", "audio/wav", "kn", 35.0))


def test_sarvam_stt_rejects_over_30_second_wav_when_duration_omitted():
    provider = SarvamSTTProvider(api_key="test-key")
    long_wav = _make_wav_bytes(32.0, sample_rate=1000)
    with pytest.raises(AudioValidationError, match="Actual audio duration"):
        asyncio.run(provider.transcribe(long_wav, "clip.wav", "audio/wav", "kn", None))


def test_sarvam_stt_rejects_over_30_second_wav_when_duration_manipulated():
    provider = SarvamSTTProvider(api_key="test-key")
    long_wav = _make_wav_bytes(32.0, sample_rate=1000)
    with pytest.raises(AudioValidationError, match="Actual audio duration"):
        asyncio.run(provider.transcribe(long_wav, "clip.wav", "audio/wav", "kn", 5.0))


def test_sarvam_stt_rejects_over_30_second_webm_when_duration_omitted():
    provider = SarvamSTTProvider(api_key="test-key")
    long_webm = _make_minimal_webm_bytes(35.0)
    with pytest.raises(AudioValidationError, match="Actual audio duration"):
        asyncio.run(provider.transcribe(long_webm, "clip.webm", "audio/webm", "kn", None))


def test_sarvam_stt_streaming_webm_without_header_duration():
    short_streaming = _make_streaming_webm_bytes(4.5)
    mime, dur = SarvamSTTProvider.validate_audio_input(short_streaming, "audio/webm;codecs=opus", None)
    assert mime == "audio/webm"
    assert 4.4 <= dur <= 4.6

    long_streaming = _make_streaming_webm_bytes(33.0)
    with pytest.raises(AudioValidationError, match="Actual audio duration"):
        SarvamSTTProvider.validate_audio_input(long_streaming, "audio/webm;codecs=opus", 5.0)


def test_sarvam_stt_rejects_malformed_audio():
    provider = SarvamSTTProvider(api_key="test-key")
    with pytest.raises(AudioValidationError, match="Malformed"):
        asyncio.run(provider.transcribe(b"not-a-valid-wav", "clip.wav", "audio/wav", "kn", 2.0))


def test_sarvam_stt_rejects_unsupported_mime_type():
    provider = SarvamSTTProvider(api_key="test-key")
    with pytest.raises(AudioValidationError, match="Unsupported audio MIME type"):
        asyncio.run(provider.transcribe(b"fake-audio", "notes.txt", "text/plain", "kn", 5.0))


@pytest.mark.parametrize(
    "status_code,exc_type",
    [
        (401, ProviderAuthError),
        (429, ProviderRateLimitError),
        (500, ProviderResponseError),
    ],
)
def test_sarvam_stt_http_error_mapping(status_code, exc_type):
    provider = SarvamSTTProvider(api_key="test-key")
    wav_bytes = _make_wav_bytes(2.0)

    with patch("services.speech.sarvam_stt.SarvamAI") as mock_sdk_cls:
        mock_client = MagicMock()
        mock_client.speech_to_text.transcribe.side_effect = ApiError(
            status_code=status_code, body={"error": "test"}
        )
        mock_sdk_cls.return_value = mock_client

        with pytest.raises(exc_type):
            asyncio.run(provider.transcribe(wav_bytes, "clip.wav", "audio/wav", "kn", 2.0))


def test_sarvam_stt_timeout_and_malformed_json():
    provider = SarvamSTTProvider(api_key="test-key")
    wav_bytes = _make_wav_bytes(2.0)

    with patch("services.speech.sarvam_stt.SarvamAI") as mock_sdk_cls:
        mock_client = MagicMock()
        mock_client.speech_to_text.transcribe.side_effect = httpx.TimeoutException("timed out")
        mock_sdk_cls.return_value = mock_client

        with pytest.raises(ProviderTimeoutError):
            asyncio.run(provider.transcribe(wav_bytes, "clip.wav", "audio/wav", "kn", 2.0))

    with patch("services.speech.sarvam_stt.SarvamAI") as mock_sdk_cls:
        mock_client = MagicMock()
        mock_client.speech_to_text.transcribe.side_effect = ValueError("bad json")
        mock_sdk_cls.return_value = mock_client

        with pytest.raises(ProviderResponseError):
            asyncio.run(provider.transcribe(wav_bytes, "clip.wav", "audio/wav", "kn", 2.0))


def test_gemini_extractor_missing_key_and_malformed_output():
    extractor = GeminiClinicalExtractor(api_key="")
    with pytest.raises(ProviderNotConfiguredError):
        asyncio.run(extractor.extract("Patient has fever", "hi-IN"))

    extractor_with_key = GeminiClinicalExtractor(api_key="test-key")
    mock_response = MagicMock(text="{invalid json")
    with patch("services.clinical.gemini_extractor.genai.Client") as mock_genai_cls:
        mock_client = MagicMock()
        mock_client.models.generate_content.return_value = mock_response
        mock_genai_cls.return_value = mock_client

        with pytest.raises(ProviderResponseError, match="malformed"):
            asyncio.run(extractor_with_key.extract("Patient has fever", "hi-IN"))


def test_sarvam_tts_missing_key_and_invalid_base64():
    tts = SarvamTTSProvider(api_key="")
    with pytest.raises(ProviderNotConfiguredError):
        asyncio.run(tts.synthesize("Hello", "kn-IN"))

    tts_with_key = SarvamTTSProvider(api_key="test-key")
    bad_resp = MagicMock(audios=["!!!not-base64!!!"])
    with patch("services.tts.sarvam_tts.SarvamAI") as mock_sdk_cls:
        mock_client = MagicMock()
        mock_client.text_to_speech.convert.return_value = bad_resp
        mock_sdk_cls.return_value = mock_client

        with pytest.raises(ProviderResponseError, match="base64"):
            asyncio.run(tts_with_key.synthesize("Hello", "kn-IN"))
