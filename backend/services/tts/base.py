from abc import ABC, abstractmethod

from schemas.consultation import SynthesisResponse


class TextToSpeechProvider(ABC):
    """Abstract interface for regional text-to-speech providers."""

    @abstractmethod
    async def synthesize(
        self,
        text: str,
        language_code: str,
        speaker: str = "anushka",
    ) -> SynthesisResponse:
        """Synthesize patient-facing speech audio for the given text and language."""
