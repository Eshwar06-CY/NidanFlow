from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """Structured response model for the API health check endpoint."""

    status: str = Field(..., description="Current operational status of the backend service")
    application: str = Field(..., description="Application name")
    version: str = Field(..., description="Application semantic version")
    database: str = Field(default="not_configured", description="Database connectivity state")


class ProviderStatusResponse(BaseModel):
    """Configuration readiness status without exposing secrets."""

    status: str
    operating_mode: str = Field(..., description="'live' when both providers are configured, else 'demo'")
    sarvam_configured: bool
    gemini_configured: bool
    live_mode_ready: bool
    max_audio_duration_seconds: int
    max_consultation_duration_seconds: int = 600
    gemini_model: str
