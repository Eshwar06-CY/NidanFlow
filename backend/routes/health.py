from fastapi import APIRouter

from config import settings
from schemas.health import HealthResponse, ProviderStatusResponse
from services.health import get_health_status

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health", response_model=HealthResponse, summary="Health check")
def health_check() -> HealthResponse:
    """Verify that the NidanFlow backend API is running."""
    return get_health_status()


@router.get("/status", response_model=ProviderStatusResponse, summary="Provider configuration status")
def provider_status() -> ProviderStatusResponse:
    """Report whether Sarvam and Gemini keys are configured without exposing secrets."""
    return ProviderStatusResponse(
        status="ok",
        operating_mode=settings.operating_mode,
        sarvam_configured=settings.sarvam_configured,
        gemini_configured=settings.gemini_configured,
        live_mode_ready=settings.live_mode_ready,
        max_audio_duration_seconds=settings.MAX_AUDIO_DURATION_SECONDS,
        max_consultation_duration_seconds=settings.MAX_CONSULTATION_DURATION_SECONDS,
        gemini_model=settings.GEMINI_MODEL,
    )
