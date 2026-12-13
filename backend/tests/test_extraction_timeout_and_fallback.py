import asyncio
import json
from unittest.mock import MagicMock, patch
import pytest

from config import settings
from schemas.consultation import GeminiClinicalExtractionResponse
from services.clinical.gemini_extractor import GeminiClinicalExtractor
from services.exceptions import (
    ProviderAuthError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
)


def _sample_valid_gemini_json():
    return json.dumps({
        "chief_complaint": "Acute epigastric pain",
        "symptom_duration": "3 days",
        "vitals": {
            "bp": "120/80 mmHg",
            "pulse": "72 bpm",
            "temperature": "98.6 F",
            "doctor_measured": [],
            "patient_reported": [],
            "caregiver_reported": [],
            "unknown_source": [],
        },
        "clinical_assessment": "Suspected gastritis",
        "prescription": [
            {
                "medicine_name": "Pantoprazole",
                "dosage": "40 mg",
                "frequency": "Once daily before breakfast",
                "duration": "14 days",
                "instructions": "Take 30 minutes before meal",
                "validation_status": "VERIFIED",
            }
        ],
        "field_provenance": [
            {
                "field_name": "chief_complaint",
                "provenance": {
                    "source_segment_ids": ["seg-1"],
                    "source_speaker_id": "SPEAKER_01",
                    "source_role": "PATIENT",
                    "attribution_status": "CONFIRMED",
                },
            }
        ],
        "patient_summary": {
            "language": "hi",
            "localized_text": "पेट में दर्द के लिए दवा दी गई है।",
            "english_text": "Medication prescribed for stomach pain.",
        },
        "source_evidence": [],
    })


def test_gemini_client_http_options_timeout_configuration():
    """Verify that Gemini client initializes with configured PROVIDER_TIMEOUT_SECONDS in milliseconds."""
    extractor = GeminiClinicalExtractor(api_key="mock-key-12345")
    with patch("services.clinical.gemini_extractor.genai.Client") as mock_client_cls:
        client_instance = MagicMock()
        mock_resp = MagicMock(text=_sample_valid_gemini_json())
        client_instance.models.generate_content.return_value = mock_resp
        mock_client_cls.return_value = client_instance

        asyncio.run(extractor.extract("Patient has stomach pain.", "en-IN"))

        mock_client_cls.assert_called_once()
        _, kwargs = mock_client_cls.call_args
        assert "http_options" in kwargs
        expected_timeout_ms = int(settings.PROVIDER_TIMEOUT_SECONDS * 1000)
        assert kwargs["http_options"].timeout == expected_timeout_ms


def test_fallback_on_primary_model_deadline_exceeded():
    """Verify that when primary model hits 504 Deadline Exceeded, extractor falls back to secondary model."""
    extractor = GeminiClinicalExtractor(api_key="mock-key-12345")
    with patch("services.clinical.gemini_extractor.genai.Client") as mock_client_cls:
        client_instance = MagicMock()
        mock_client_cls.return_value = client_instance

        # Primary model times out with 504; fallback succeeds
        primary_err = Exception("504 Deadline Exceeded: Operation did not complete within deadline")
        success_resp = MagicMock(text=_sample_valid_gemini_json())

        client_instance.models.generate_content.side_effect = [primary_err, success_resp]

        result = asyncio.run(extractor.extract("Patient has stomach pain.", "en-IN"))

        assert client_instance.models.generate_content.call_count == 2
        calls = client_instance.models.generate_content.call_args_list
        primary_model_called = calls[0].kwargs["model"]
        fallback_model_called = calls[1].kwargs["model"]

        assert primary_model_called == settings.GEMINI_MODEL
        assert fallback_model_called != primary_model_called
        assert result.chief_complaint == "Acute epigastric pain"
        assert len(result.prescription) == 1
        assert result.prescription[0].medicine_name == "Pantoprazole"


def test_fallback_on_primary_model_quota_exhausted():
    """Verify that when primary model hits 429 Resource Exhausted, extractor falls back to alternative model."""
    extractor = GeminiClinicalExtractor(api_key="mock-key-12345")
    with patch("services.clinical.gemini_extractor.genai.Client") as mock_client_cls:
        client_instance = MagicMock()
        mock_client_cls.return_value = client_instance

        # Primary model exhausted; fallback succeeds
        primary_err = Exception("429 Resource exhausted: quota exceeded for model")
        success_resp = MagicMock(text=_sample_valid_gemini_json())

        client_instance.models.generate_content.side_effect = [primary_err, success_resp]

        result = asyncio.run(extractor.extract("Patient has stomach pain.", "en-IN"))

        assert client_instance.models.generate_content.call_count == 2
        assert result.clinical_assessment == "Suspected gastritis"


def test_all_models_fail_with_timeout_raises_provider_timeout_error():
    """Verify that when all models fail with timeout, ProviderTimeoutError is raised."""
    extractor = GeminiClinicalExtractor(api_key="mock-key-12345")
    with patch("services.clinical.gemini_extractor.genai.Client") as mock_client_cls:
        client_instance = MagicMock()
        mock_client_cls.return_value = client_instance

        timeout_err = Exception("504 Deadline Exceeded: Operation timed out")
        client_instance.models.generate_content.side_effect = timeout_err

        with pytest.raises(ProviderTimeoutError, match="timed out"):
            asyncio.run(extractor.extract("Patient has stomach pain.", "en-IN"))


def test_all_models_fail_with_quota_raises_provider_rate_limit_error():
    """Verify that when all models fail with quota exhaustion, ProviderRateLimitError is raised."""
    extractor = GeminiClinicalExtractor(api_key="mock-key-12345")
    with patch("services.clinical.gemini_extractor.genai.Client") as mock_client_cls:
        client_instance = MagicMock()
        mock_client_cls.return_value = client_instance

        rate_limit_err = Exception("429 Resource exhausted: Rate limit exceeded")
        client_instance.models.generate_content.side_effect = rate_limit_err

        with pytest.raises(ProviderRateLimitError, match="rate limit exceeded"):
            asyncio.run(extractor.extract("Patient has stomach pain.", "en-IN"))


def test_auth_error_fails_immediately_without_fallback_retry():
    """Verify that 403 Invalid API Key does not attempt fallback models."""
    extractor = GeminiClinicalExtractor(api_key="mock-key-12345")
    with patch("services.clinical.gemini_extractor.genai.Client") as mock_client_cls:
        client_instance = MagicMock()
        mock_client_cls.return_value = client_instance

        client_instance.models.generate_content.side_effect = Exception("403 Forbidden: Invalid API Key")

        with pytest.raises(ProviderAuthError):
            asyncio.run(extractor.extract("Patient has stomach pain.", "en-IN"))

        # Should fail on first attempt without looping through fallbacks
        assert client_instance.models.generate_content.call_count == 1
