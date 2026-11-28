from abc import ABC, abstractmethod
from typing import Optional

from schemas.speech import SpeechTranscriptionResponse


class SpeechToTextProvider(ABC):
    """Abstract interface for speech-to-text providers."""

    @abstractmethod
    async def transcribe(
        self,
        audio_bytes: bytes,
        filename: str,
        content_type: str,
        language_preference: str = "auto",
        duration_seconds: Optional[float] = None,
    ) -> SpeechTranscriptionResponse:
        """Transcribe an audio clip and return a structured transcription response."""
