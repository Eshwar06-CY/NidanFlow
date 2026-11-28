import asyncio
import os
import tempfile
from typing import Optional

import httpx
from sarvamai import SarvamAI
from sarvamai.core.api_error import ApiError

from config import settings
from schemas.speech import SpeechTranscriptionResponse
from services.exceptions import (
    AudioValidationError,
    ProviderAuthError,
    ProviderNotConfiguredError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
)
from services.speech.audio_inspector import inspect_audio_duration_seconds
from services.speech.base import SpeechToTextProvider

ALLOWED_AUDIO_MIME_TYPES = {
    "audio/webm",
    "audio/wav",
    "audio/x-wav",
    "audio/wave",
    "audio/mpeg",
    "audio/mp3",
    "audio/ogg",
    "audio/mp4",
    "audio/m4a",
    "audio/x-m4a",
    "audio/flac",
}

LANGUAGE_CODE_MAP = {
    "auto": "unknown",
    "kn": "kn-IN",
    "hi": "hi-IN",
    "en": "en-IN",
}


class SarvamSTTProvider(SpeechToTextProvider):
    """Sarvam Saaras v4 synchronous REST speech-to-text integration (<=30s)."""

    MODEL = "saaras:v4"

    def __init__(self, api_key: Optional[str] = None, timeout_seconds: Optional[float] = None):
        self.api_key = (api_key if api_key is not None else settings.SARVAM_API_KEY).strip()
        self.timeout_seconds = timeout_seconds or settings.PROVIDER_TIMEOUT_SECONDS

    @staticmethod
    def normalize_mime_type(content_type: str) -> str:
        return (content_type or "").split(";")[0].strip().lower()

    @classmethod
    def validate_audio_input(
        cls,
        audio_bytes: bytes,
        content_type: str,
        duration_seconds: Optional[float],
        max_duration_seconds: Optional[int] = None,
        max_bytes: Optional[int] = None,
    ) -> tuple[str, float]:
        effective_max_bytes = max_bytes if max_bytes is not None else settings.MAX_AUDIO_UPLOAD_BYTES
        effective_max_duration = (
            max_duration_seconds
            if max_duration_seconds is not None
            else settings.MAX_AUDIO_DURATION_SECONDS
        )

        if not audio_bytes:
            raise AudioValidationError("Uploaded audio file is empty.")

        if len(audio_bytes) > effective_max_bytes:
            max_mb = max(1, effective_max_bytes // (1024 * 1024))
            raise AudioValidationError(
                f"Audio file exceeds the maximum allowed size of {max_mb} MB."
            )

        normalized_mime = cls.normalize_mime_type(content_type)
        if normalized_mime not in ALLOWED_AUDIO_MIME_TYPES:
            raise AudioValidationError(
                f"Unsupported audio MIME type '{normalized_mime or 'unknown'}'. "
                "Supported formats: webm, wav, mp3, ogg, m4a, flac."
            )

        if duration_seconds is not None and duration_seconds > effective_max_duration:
            raise AudioValidationError(
                f"Audio clip duration ({duration_seconds:.1f}s) exceeds the "
                f"{effective_max_duration}-second limit. "
                "Please record a shorter clip instead of truncating clinical audio."
            )

        actual_duration = inspect_audio_duration_seconds(audio_bytes, normalized_mime)
        if actual_duration > effective_max_duration:
            raise AudioValidationError(
                f"Actual audio duration ({actual_duration:.1f}s) exceeds the "
                f"{effective_max_duration}-second limit. "
                "Please record a shorter clip instead of truncating clinical audio."
            )

        return normalized_mime, actual_duration

    async def transcribe(
        self,
        audio_bytes: bytes,
        filename: str,
        content_type: str,
        language_preference: str = "auto",
        duration_seconds: Optional[float] = None,
    ) -> SpeechTranscriptionResponse:
        normalized_mime, verified_duration = self.validate_audio_input(
            audio_bytes, content_type, duration_seconds
        )

        if not self.api_key:
            raise ProviderNotConfiguredError(
                "SARVAM_API_KEY is not configured. Set SARVAM_API_KEY in the backend environment to enable live speech recognition."
            )

        sarvam_lang = LANGUAGE_CODE_MAP.get(language_preference, "unknown")
        suffix = os.path.splitext(filename or "recording.webm")[1] or ".webm"
        temp_path: Optional[str] = None

        def _call_sdk(path: str):
            client = SarvamAI(
                api_subscription_key=self.api_key,
                timeout=self.timeout_seconds,
            )
            with open(path, "rb") as audio_file:
                return client.speech_to_text.transcribe(
                    file=(filename or f"clip{suffix}", audio_file, normalized_mime),
                    model=self.MODEL,
                    mode="codemix",
                    language_code=sarvam_lang,
                )

        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                tmp.write(audio_bytes)
                temp_path = tmp.name

            response = await asyncio.to_thread(_call_sdk, temp_path)
        except ApiError as exc:
            status = getattr(exc, "status_code", None)
            if status in (401, 403):
                raise ProviderAuthError("Sarvam API authentication failed. Check SARVAM_API_KEY.") from exc
            if status == 429:
                raise ProviderRateLimitError("Sarvam API rate limit exceeded. Please retry shortly.") from exc
            raise ProviderResponseError(
                f"Sarvam speech-to-text returned HTTP {status or 'error'}."
            ) from exc
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                "Sarvam speech-to-text request timed out. Please try again."
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderResponseError(
                "Network error while communicating with Sarvam speech-to-text."
            ) from exc
        except ValueError as exc:
            raise ProviderResponseError("Sarvam speech-to-text returned invalid JSON.") from exc
        finally:
            if temp_path and os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except OSError:
                    pass

        transcript = (getattr(response, "transcript", None) or "").strip()
        if not transcript:
            raise ProviderResponseError("Sarvam speech-to-text returned an empty transcript.")

        detected_language = getattr(response, "language_code", None) or sarvam_lang
        return SpeechTranscriptionResponse(
            transcript=transcript,
            detected_language=detected_language,
            provider="sarvam:saaras-v4",
            processing_mode="live",
            processing_status="completed",
            duration_seconds=round(verified_duration, 2),
        )


SarvamRESTSTTProvider = SarvamSTTProvider
