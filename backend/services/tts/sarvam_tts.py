import asyncio
import base64
from typing import Optional

import httpx
from sarvamai import SarvamAI
from sarvamai.core.api_error import ApiError

from config import settings
from schemas.consultation import SynthesisResponse
from services.exceptions import (
    AudioValidationError,
    ProviderAuthError,
    ProviderNotConfiguredError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
)
from services.tts.base import TextToSpeechProvider

SUPPORTED_TTS_LANGUAGES = {"kn-IN", "hi-IN"}

DEFAULT_SPEAKER_BY_LANGUAGE = {
    "kn-IN": "chaitra_kn_conversation",
    "hi-IN": "ritu_hi_medical",
}


class SarvamTTSProvider(TextToSpeechProvider):
    """Sarvam Bulbul v4 Flash text-to-speech integration via official sarvamai SDK."""

    MODEL = "bulbul:v4-flash"

    def __init__(self, api_key: Optional[str] = None, timeout_seconds: Optional[float] = None):
        self.api_key = (api_key if api_key is not None else settings.SARVAM_API_KEY).strip()
        self.timeout_seconds = timeout_seconds or settings.PROVIDER_TIMEOUT_SECONDS

    async def synthesize(
        self,
        text: str,
        language_code: str,
        speaker: str = "auto",
        pace: float = 0.95,
        audio_format: str = "wav",
    ) -> SynthesisResponse:
        if language_code not in SUPPORTED_TTS_LANGUAGES:
            raise AudioValidationError(
                f"Unsupported TTS language_code '{language_code}'. Supported: kn-IN, hi-IN."
            )

        if not self.api_key:
            raise ProviderNotConfiguredError(
                "SARVAM_API_KEY is not configured. Regional Sarvam TTS is unavailable; use browser speech synthesis fallback."
            )

        chosen_speaker = (
            DEFAULT_SPEAKER_BY_LANGUAGE[language_code]
            if not speaker or speaker in ("auto", "default")
            else speaker
        )

        def _call_sdk():
            client = SarvamAI(
                api_subscription_key=self.api_key,
                timeout=self.timeout_seconds,
            )
            return client.text_to_speech.convert(
                text=text.strip(),
                language_code=language_code,
                speaker=chosen_speaker,
                model=self.MODEL,
                pace=pace,
                output_audio_codec=audio_format,
                enable_preprocessing=True,
            )

        try:
            response = await asyncio.to_thread(_call_sdk)
        except ApiError as exc:
            status = getattr(exc, "status_code", None)
            if status in (401, 403):
                raise ProviderAuthError("Sarvam TTS authentication failed. Check SARVAM_API_KEY.") from exc
            if status == 429:
                raise ProviderRateLimitError("Sarvam TTS rate limit exceeded. Please retry shortly.") from exc
            raise ProviderResponseError(f"Sarvam TTS returned HTTP {status or 'error'}.") from exc
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Sarvam text-to-speech request timed out.") from exc
        except httpx.HTTPError as exc:
            raise ProviderResponseError("Network error while communicating with Sarvam TTS.") from exc
        except ValueError as exc:
            raise ProviderResponseError("Sarvam TTS returned invalid JSON.") from exc

        audios = getattr(response, "audios", None)
        if not isinstance(audios, list) or not audios or not isinstance(audios[0], str):
            raise ProviderResponseError("Sarvam TTS response did not include audio data.")

        raw_audio_b64 = audios[0].strip()
        try:
            base64.b64decode(raw_audio_b64, validate=True)
        except Exception as exc:
            raise ProviderResponseError("Sarvam TTS returned invalid base64 audio.") from exc

        return SynthesisResponse(
            provider="sarvam:bulbul-v4-flash",
            audio_base64=raw_audio_b64,
            content_type=f"audio/{audio_format}",
            language_code=language_code,
            speaker=chosen_speaker,
            fallback_recommended=False,
            message="Synthesized using Sarvam Bulbul v4 Flash.",
        )
