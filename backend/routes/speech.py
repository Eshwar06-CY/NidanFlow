from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from schemas.speech import SpeechTranscriptionResponse
from services.exceptions import NidanFlowServiceError
from services.speech.sarvam_stt import SarvamSTTProvider

router = APIRouter(prefix="/api/speech", tags=["speech"])


@router.post("/transcribe", response_model=SpeechTranscriptionResponse)
async def transcribe_audio(
    file: UploadFile = File(...),
    language: str = Form("auto"),
    duration_seconds: Optional[float] = Form(None),
) -> SpeechTranscriptionResponse:
    """Transcribe a short clinical audio clip (<= 30 seconds) using Sarvam Saaras v4."""
    audio_bytes = await file.read()
    provider = SarvamSTTProvider()
    try:
        return await provider.transcribe(
            audio_bytes=audio_bytes,
            filename=file.filename or "recording.webm",
            content_type=file.content_type or "",
            language_preference=language,
            duration_seconds=duration_seconds,
        )
    except NidanFlowServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
