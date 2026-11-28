from abc import ABC, abstractmethod

from schemas.consultation import GeminiClinicalExtraction


class ClinicalExtractorProvider(ABC):
    """Abstract interface for structured clinical information extraction."""

    @abstractmethod
    async def extract(self, transcript: str, detected_language: str) -> GeminiClinicalExtraction:
        """Extract structured clinical fields from a consultation transcript."""
