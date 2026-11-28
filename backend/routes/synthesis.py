from fastapi import APIRouter, HTTPException

from schemas.consultation import SynthesisRequest, SynthesisResponse
from services.clinical.approval_store import approval_store
from services.exceptions import NidanFlowServiceError, ProviderNotConfiguredError
from services.tts.sarvam_tts import SarvamTTSProvider

router = APIRouter(prefix="/api", tags=["synthesis"])


@router.post("/synthesize", response_model=SynthesisResponse)
async def synthesize_patient_audio(payload: SynthesisRequest) -> SynthesisResponse:
    """Synthesize approved patient summary audio via Sarvam Bulbul v4 Flash."""
    is_valid, reason = approval_store.verify_approval(
        consultation_id=payload.consultation_id,
        patient_summary=payload.patient_summary.model_dump(),
        prescription=[item.model_dump() for item in payload.prescription],
        speaker_mappings=[m.model_dump() for m in payload.speaker_mappings],
    )
    if not is_valid:
        raise HTTPException(status_code=403, detail=reason)

    requested_text = payload.text.strip()
    approved_texts = {
        payload.patient_summary.localized_text.strip(),
        payload.patient_summary.english_text.strip(),
    }
    if requested_text not in approved_texts:
        raise HTTPException(
            status_code=403,
            detail="Requested synthesis text does not match the approved patient summary.",
        )

    provider = SarvamTTSProvider()
    try:
        return await provider.synthesize(
            text=payload.text,
            language_code=payload.language_code,
            speaker=payload.speaker,
        )
    except ProviderNotConfiguredError as exc:
        return SynthesisResponse(
            provider="browser-fallback-recommended",
            audio_base64=None,
            content_type=None,
            language_code=payload.language_code,
            speaker=payload.speaker,
            fallback_recommended=True,
            message=str(exc),
        )
    except NidanFlowServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
