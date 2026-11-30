import asyncio
import json
from unittest.mock import MagicMock, patch
import pytest

from schemas.consultation import (
    FieldProvenanceEntry,
    GeminiClinicalExtraction,
    GeminiClinicalExtractionResponse,
)
from schemas.prescription import (
    AttributedVitalReading,
    ExtractedPrescriptionItem,
    VitalsDetected,
)
from schemas.speaker import (
    AttributionStatus,
    ClinicalProvenance,
    SpeakerRole,
)
from services.clinical.gemini_extractor import GeminiClinicalExtractor
from services.exceptions import (
    ProviderAuthError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
)


def _has_additional_properties(schema_obj, path="root") -> list[str]:
    """Recursively search for 'additionalProperties' key in JSON schema structure."""
    violations = []
    if isinstance(schema_obj, dict):
        for k, v in schema_obj.items():
            if k == "additionalProperties":
                violations.append(f"{path}.{k}")
            violations.extend(_has_additional_properties(v, f"{path}.{k}"))
    elif isinstance(schema_obj, list):
        for i, item in enumerate(schema_obj):
            violations.extend(_has_additional_properties(item, f"{path}[{i}]"))
    return violations


def test_gemini_schema_has_no_additional_properties():
    """Verify that GeminiClinicalExtractionResponse schema completely excludes additionalProperties."""
    schema = GeminiClinicalExtractionResponse.model_json_schema()
    violations = _has_additional_properties(schema)
    assert not violations, f"Schema contains additionalProperties at: {violations}"

    # Also verify the serialized schema string has no additionalProperties keys
    schema_str = json.dumps(schema)
    assert '"additionalProperties"' not in schema_str

    # Contrast with GeminiClinicalExtraction which has dict[str, ClinicalProvenance]
    base_schema = GeminiClinicalExtraction.model_json_schema()
    base_violations = _has_additional_properties(base_schema)
    assert len(base_violations) > 0, "Base schema should contain additionalProperties for dict field"


def test_field_provenance_entry_validation():
    """Verify FieldProvenanceEntry validates field_name is non-empty."""
    prov = ClinicalProvenance(
        source_segment_ids=["seg-1"],
        source_speaker_id="SPEAKER_00",
        source_role=SpeakerRole.DOCTOR,
        attribution_status=AttributionStatus.CONFIRMED,
    )
    entry = FieldProvenanceEntry(field_name="  chief_complaint  ", provenance=prov)
    assert entry.field_name == "chief_complaint"

    with pytest.raises(ValueError):
        FieldProvenanceEntry(field_name="", provenance=prov)

    with pytest.raises(ValueError):
        FieldProvenanceEntry(field_name="   ", provenance=prov)


def test_conversion_empty_provenance_list():
    extractor = GeminiClinicalExtractor(api_key="mock-key")
    wire_json = json.dumps({
        "chief_complaint": "Headache",
        "field_provenance": [],
    })
    mock_resp = MagicMock(text=wire_json)
    with patch("services.clinical.gemini_extractor.genai.Client") as mock_client_cls:
        client = MagicMock()
        client.models.generate_content.return_value = mock_resp
        mock_client_cls.return_value = client

        result = asyncio.run(extractor.extract("Patient has headache", "en-IN"))
        assert isinstance(result, GeminiClinicalExtraction)
        assert result.chief_complaint == "Headache"
        assert result.field_provenance == {}


def test_conversion_single_and_multiple_provenance_entries():
    extractor = GeminiClinicalExtractor(api_key="mock-key")
    wire_json = json.dumps({
        "chief_complaint": "Fever for 2 days",
        "clinical_assessment": "Viral fever",
        "prescription": [
            {
                "medicine_name": "Paracetamol",
                "dosage": "500mg",
                "frequency": "TDS",
                "duration": "3 days",
            }
        ],
        "field_provenance": [
            {
                "field_name": "chief_complaint",
                "provenance": {
                    "source_segment_ids": ["seg-0"],
                    "source_speaker_id": "SPEAKER_01",
                    "source_role": "PATIENT",
                    "attribution_status": "CONFIRMED",
                },
            },
            {
                "field_name": "clinical_assessment",
                "provenance": {
                    "source_segment_ids": ["seg-1"],
                    "source_speaker_id": "SPEAKER_00",
                    "source_role": "DOCTOR",
                    "attribution_status": "CONFIRMED",
                },
            },
        ],
    })
    mock_resp = MagicMock(text=wire_json)
    with patch("services.clinical.gemini_extractor.genai.Client") as mock_client_cls:
        client = MagicMock()
        client.models.generate_content.return_value = mock_resp
        mock_client_cls.return_value = client

        result = asyncio.run(extractor.extract("Doctor patient dialog", "en-IN"))
        assert isinstance(result, GeminiClinicalExtraction)
        assert len(result.field_provenance) == 2
        assert "chief_complaint" in result.field_provenance
        assert "clinical_assessment" in result.field_provenance

        # Check full fidelity of ClinicalProvenance attributes
        cc_prov = result.field_provenance["chief_complaint"]
        assert cc_prov.source_segment_ids == ["seg-0"]
        assert cc_prov.source_speaker_id == "SPEAKER_01"
        assert cc_prov.source_role == SpeakerRole.PATIENT
        assert cc_prov.attribution_status == AttributionStatus.CONFIRMED


def test_conversion_duplicate_field_name_rejection():
    extractor = GeminiClinicalExtractor(api_key="mock-key")
    wire_json = json.dumps({
        "chief_complaint": "Fever",
        "field_provenance": [
            {
                "field_name": "chief_complaint",
                "provenance": {
                    "source_segment_ids": ["seg-0"],
                    "source_speaker_id": "SPEAKER_01",
                    "source_role": "PATIENT",
                    "attribution_status": "CONFIRMED",
                },
            },
            {
                "field_name": "chief_complaint",
                "provenance": {
                    "source_segment_ids": ["seg-1"],
                    "source_speaker_id": "SPEAKER_01",
                    "source_role": "PATIENT",
                    "attribution_status": "CONFIRMED",
                },
            },
        ],
    })
    mock_resp = MagicMock(text=wire_json)
    with patch("services.clinical.gemini_extractor.genai.Client") as mock_client_cls:
        client = MagicMock()
        client.models.generate_content.return_value = mock_resp
        mock_client_cls.return_value = client

        with pytest.raises(ProviderResponseError, match="duplicate field provenance"):
            asyncio.run(extractor.extract("Doctor patient dialog", "en-IN"))


def test_conversion_empty_or_whitespace_field_name_rejection():
    extractor = GeminiClinicalExtractor(api_key="mock-key")
    wire_json = json.dumps({
        "chief_complaint": "Fever",
        "field_provenance": [
            {
                "field_name": "   ",
                "provenance": {
                    "source_segment_ids": ["seg-0"],
                    "source_speaker_id": "SPEAKER_01",
                    "source_role": "PATIENT",
                    "attribution_status": "CONFIRMED",
                },
            }
        ],
    })
    mock_resp = MagicMock(text=wire_json)
    with patch("services.clinical.gemini_extractor.genai.Client") as mock_client_cls:
        client = MagicMock()
        client.models.generate_content.return_value = mock_resp
        mock_client_cls.return_value = client

        with pytest.raises(ProviderResponseError):
            asyncio.run(extractor.extract("Doctor patient dialog", "en-IN"))


def test_gemini_extractor_error_mappings():
    extractor = GeminiClinicalExtractor(api_key="mock-key")

    with patch("services.clinical.gemini_extractor.genai.Client") as mock_client_cls:
        client = MagicMock()
        client.models.generate_content.side_effect = Exception("403 Forbidden: Invalid API Key")
        mock_client_cls.return_value = client

        with pytest.raises(ProviderAuthError):
            asyncio.run(extractor.extract("test transcript", "en-IN"))

    with patch("services.clinical.gemini_extractor.genai.Client") as mock_client_cls:
        client = MagicMock()
        client.models.generate_content.side_effect = Exception("429 Resource exhausted: quota exceeded")
        mock_client_cls.return_value = client

        with pytest.raises(ProviderRateLimitError):
            asyncio.run(extractor.extract("test transcript", "en-IN"))

    with patch("services.clinical.gemini_extractor.genai.Client") as mock_client_cls:
        client = MagicMock()
        client.models.generate_content.side_effect = Exception("Deadline exceeded: timed out waiting")
        mock_client_cls.return_value = client

        with pytest.raises(ProviderTimeoutError):
            asyncio.run(extractor.extract("test transcript", "en-IN"))

    with patch("services.clinical.gemini_extractor.genai.Client") as mock_client_cls:
        client = MagicMock()
        client.models.generate_content.side_effect = ValueError("additionalProperties is not supported in the Gemini API.")
        mock_client_cls.return_value = client

        with pytest.raises(ProviderResponseError, match="schema rejection"):
            asyncio.run(extractor.extract("test transcript", "en-IN"))
