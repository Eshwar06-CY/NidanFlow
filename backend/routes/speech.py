from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from config import settings
from schemas.speech import SpeechTranscriptionResponse
from services.clinical.consent_store import consent_store
from services.exceptions import NidanFlowServiceError
from services.speech.audio_inspector import read_bounded_upload
from services.speech.sarvam_stt import SarvamSTTProvider

router = APIRouter(prefix="/api/speech", tags=["speech"])


@router.post("/transcribe", response_model=SpeechTranscriptionResponse)
async def transcribe_audio(
    file: UploadFile = File(...),
    language: str = Form("auto"),
    duration_seconds: Optional[float] = Form(None),
    consultation_id: Optional[str] = Form(None),
    consent_token: Optional[str] = Form(None),
    consent_confirmed: bool = Form(False),
) -> SpeechTranscriptionResponse:
    """
    Transcribe a short audio clip (<= 30 seconds) using Sarvam Saaras v4.

    Consent boundary:
    - If consultation_id or consent_token is supplied, recording consent is verified
      against consultation consent_store.
    - Otherwise (standalone transcription), explicit consent_confirmed=true is required.
    """
    if (consultation_id and consultation_id.strip()) or (consent_token and consent_token.strip()):
        consent_ok, reason = consent_store.verify_recording_consent(consultation_id, consent_token)
        if not consent_ok:
            raise HTTPException(status_code=403, detail=reason)
    elif not consent_confirmed:
        raise HTTPException(
            status_code=403,
            detail=(
                "Explicit recording consent confirmation (consent_confirmed=true) is required "
                "for standalone speech transcription, or provide consultation_id and consent_token."
            ),
        )

    provider = SarvamSTTProvider()
    try:
        audio_bytes = await read_bounded_upload(file, settings.MAX_AUDIO_UPLOAD_BYTES)
        return await provider.transcribe(
            audio_bytes=audio_bytes,
            filename=file.filename or "recording.webm",
            content_type=file.content_type or "",
            language_preference=language,
            duration_seconds=duration_seconds,
        )
    except NidanFlowServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
