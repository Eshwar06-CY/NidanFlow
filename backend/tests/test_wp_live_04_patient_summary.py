from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from main import app
from schemas.consultation import GeminiClinicalExtraction
from schemas.prescription import ExtractedPrescriptionItem, PrescriptionIntent
from services.clinical.consent_store import consent_store
from services.exceptions import ProviderTimeoutError

client = TestClient(app)


def _consent(cid: str) -> str:
    resp = client.post(
        "/api/consultations/consent",
        json={"consultation_id": cid, "recording_accepted": True},
    )
    assert resp.status_code == 200
    return resp.json()["consent_token"]


def _rx():
    return [
        ExtractedPrescriptionItem(
            medicine_name="Pantoprazole",
            dosage="40 mg",
            frequency="Once daily",
            duration="7 days",
            confidence_status="VERIFIED",
            explicitly_spoken=True,
        )
    ]


def test_1_kannada_summary_generation():
    consent_store.clear()
    token = _consent("cons-sum-kn")
    ext = GeminiClinicalExtraction(
        clinical_assessment="Gastritis",
        prescription=_rx(),
        prescription_intent=PrescriptionIntent.PRESCRIBED,
        patient_summary_kn="ದಿನಕ್ಕೆ ಒಂದು ಬಾರಿ 7 ದಿನ ತೆಗೆದುಕೊಳ್ಳಿ.",
        patient_summary_en="Take once daily for 7 days.",
    )
    with patch("routes.consultation.GeminiClinicalExtractor") as mock_gem:
        mock_gem.return_value.extract = AsyncMock(return_value=ext)
        resp = client.post(
            "/api/consultations/extract",
            json={
                "consultation_id": "cons-sum-kn",
                "consent_token": token,
                "transcript": "Take Pantoprazole 40 mg.",
                "detected_language": "kn-IN",
                "language_preference": "kn",
            },
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["patient_summary"]["language"] == "kn"
    assert body["patient_summary"]["localized_text"] == "ದಿನಕ್ಕೆ ಒಂದು ಬಾರಿ 7 ದಿನ ತೆಗೆದುಕೊಳ್ಳಿ."
    assert body["patient_summary"]["english_text"] == "Take once daily for 7 days."


def test_2_hindi_summary_generation():
    consent_store.clear()
    token = _consent("cons-sum-hi")
    ext = GeminiClinicalExtraction(
        clinical_assessment="Gastritis",
        prescription=_rx(),
        prescription_intent=PrescriptionIntent.PRESCRIBED,
        patient_summary_hi="सात दिन तक रोज एक बार लें।",
        patient_summary_en="Take once daily for 7 days.",
    )
    with patch("routes.consultation.GeminiClinicalExtractor") as mock_gem:
        mock_gem.return_value.extract = AsyncMock(return_value=ext)
        resp = client.post(
            "/api/consultations/extract",
            json={
                "consultation_id": "cons-sum-hi",
                "consent_token": token,
                "transcript": "Take Pantoprazole 40 mg.",
                "detected_language": "hi-IN",
                "language_preference": "hi",
            },
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["patient_summary"]["language"] == "hi"
    assert body["patient_summary"]["localized_text"] == "सात दिन तक रोज एक बार लें।"


def test_3_english_summary_generation():
    consent_store.clear()
    token = _consent("cons-sum-en")
    ext = GeminiClinicalExtraction(
        clinical_assessment="Gastritis",
        prescription=_rx(),
        prescription_intent=PrescriptionIntent.PRESCRIBED,
        patient_summary_kn="ಕನ್ನಡ",
        patient_summary_en="Take Pantoprazole 40 mg once daily for 7 days.",
    )
    with patch("routes.consultation.GeminiClinicalExtractor") as mock_gem:
        mock_gem.return_value.extract = AsyncMock(return_value=ext)
        resp = client.post(
            "/api/consultations/extract",
            json={
                "consultation_id": "cons-sum-en",
                "consent_token": token,
                "transcript": "Take Pantoprazole 40 mg once daily for 7 days.",
                "detected_language": "en-IN",
                "language_preference": "en",
            },
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["patient_summary"]["language"] == "en"
    assert body["patient_summary"]["localized_text"] == "Take Pantoprazole 40 mg once daily for 7 days."
    assert body["patient_summary"]["english_text"] == "Take Pantoprazole 40 mg once daily for 7 days."


def test_4_explicit_language_preference_overrides_detected_and_no_silent_substitution():
    consent_store.clear()
    token = _consent("cons-sum-override")
    # Gemini returned English only, omitting Hindi
    ext = GeminiClinicalExtraction(
        clinical_assessment="Gastritis",
        prescription=_rx(),
        prescription_intent=PrescriptionIntent.PRESCRIBED,
        patient_summary_hi=None,
        patient_summary_en="Take Pantoprazole 40 mg once daily.",
    )
    with patch("routes.consultation.GeminiClinicalExtractor") as mock_gem:
        mock_gem.return_value.extract = AsyncMock(return_value=ext)
        resp = client.post(
            "/api/consultations/extract",
            json={
                "consultation_id": "cons-sum-override",
                "consent_token": token,
                "transcript": "Take Pantoprazole 40 mg.",
                "detected_language": "en-IN",
                "language_preference": "hi",
            },
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["patient_summary"]["language"] == "hi"
    assert body["patient_summary"]["localized_text"] == ""
    assert "patient_summary" in body["missing_fields"]
    assert body["clarification_required"] is True


def test_5_empty_summary_never_injects_generic_placeholder():
    consent_store.clear()
    token = _consent("cons-sum-empty")
    ext = GeminiClinicalExtraction(
        clinical_assessment="Viral fever",
        prescription=_rx(),
        prescription_intent=PrescriptionIntent.PRESCRIBED,
        patient_summary_kn=None,
        patient_summary_hi=None,
        patient_summary_en=None,
        patient_advice=None,
    )
    with patch("routes.consultation.GeminiClinicalExtractor") as mock_gem:
        mock_gem.return_value.extract = AsyncMock(return_value=ext)
        resp = client.post(
            "/api/consultations/extract",
            json={
                "consultation_id": "cons-sum-empty",
                "consent_token": token,
                "transcript": "Take Pantoprazole 40 mg.",
                "detected_language": "en-IN",
                "language_preference": "en",
            },
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["patient_summary"]["localized_text"] == ""
    assert body["patient_summary"]["english_text"] == ""
    assert "Please follow" not in body["patient_summary"]["english_text"]
    assert "patient_summary" in body["missing_fields"]
    assert "patient_summary_en" in body["missing_fields"]


def test_6_provider_failure_returns_error_without_fabricated_summary():
    consent_store.clear()
    token = _consent("cons-sum-fail")
    with patch("routes.consultation.GeminiClinicalExtractor") as mock_gem:
        mock_gem.return_value.extract = AsyncMock(
            side_effect=ProviderTimeoutError("Gemini timed out")
        )
        resp = client.post(
            "/api/consultations/extract",
            json={
                "consultation_id": "cons-sum-fail",
                "consent_token": token,
                "transcript": "Take Pantoprazole 40 mg.",
                "detected_language": "en-IN",
                "language_preference": "en",
            },
        )
    assert resp.status_code == 504


def test_7_approval_blocks_empty_and_generic_placeholder_summaries_and_allows_edited():
    base_rx = [
        {
            "medicine_name": "Pantoprazole",
            "dosage": "40 mg",
            "frequency": "Once daily",
            "duration": "7 days",
            "uncertain": False,
        }
    ]
    r_empty = client.post(
        "/api/consultations/approve",
        json={
            "consultation_id": "cons-app-empty",
            "doctor_confirmed": True,
            "patient_summary": {"language": "en", "localized_text": "", "english_text": ""},
            "prescription": base_rx,
        },
    )
    assert r_empty.status_code == 400

    r_placeholder = client.post(
        "/api/consultations/approve",
        json={
            "consultation_id": "cons-app-placeholder",
            "doctor_confirmed": True,
            "patient_summary": {
                "language": "en",
                "localized_text": "Please follow the clinician-approved instructions.",
                "english_text": "Please follow the clinician-approved instructions.",
            },
            "prescription": base_rx,
        },
    )
    assert r_placeholder.status_code == 400

    r_edited = client.post(
        "/api/consultations/approve",
        json={
            "consultation_id": "cons-app-edited",
            "doctor_confirmed": True,
            "patient_summary": {
                "language": "en",
                "localized_text": "Take Pantoprazole 40 mg once daily before breakfast for 7 days.",
                "english_text": "Take Pantoprazole 40 mg once daily before breakfast for 7 days.",
            },
            "prescription": base_rx,
        },
    )
    assert r_edited.status_code == 200
    assert r_edited.json()["approved"] is True
