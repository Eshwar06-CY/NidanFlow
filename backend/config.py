import os
from pathlib import Path

from dotenv import load_dotenv

# Load root .env if present without failing when absent or overriding container env vars
_ROOT_ENV = Path(__file__).resolve().parents[1] / ".env"
if _ROOT_ENV.exists():
    load_dotenv(_ROOT_ENV, override=False)


class Settings:
    """Application configuration loaded from environment variables with safe defaults."""

    APP_NAME: str = os.getenv("APP_NAME", "NidanFlow")
    APP_VERSION: str = os.getenv("APP_VERSION", "0.1.0")
    APP_ENV: str = os.getenv("APP_ENV", os.getenv("ENVIRONMENT", "development"))

    SARVAM_API_KEY: str = os.getenv("SARVAM_API_KEY", "").strip()
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "").strip()
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip() or "gemini-3.8-flash"

    # Short sync REST path limits (<= 30s, <= 10 MB)
    MAX_AUDIO_UPLOAD_BYTES: int = int(os.getenv("MAX_AUDIO_UPLOAD_BYTES", str(10 * 1024 * 1024)))
    MAX_AUDIO_DURATION_SECONDS: int = int(os.getenv("MAX_AUDIO_DURATION_SECONDS", "30"))

    # Multi-minute Batch STT path limits (<= 600s / 10 min, <= 50 MB)
    MAX_CONSULTATION_DURATION_SECONDS: int = int(os.getenv("MAX_CONSULTATION_DURATION_SECONDS", "600"))
    MAX_BATCH_UPLOAD_BYTES: int = int(os.getenv("MAX_BATCH_UPLOAD_BYTES", str(50 * 1024 * 1024)))
    BATCH_JOB_POLL_TIMEOUT_SECONDS: int = int(os.getenv("BATCH_JOB_POLL_TIMEOUT_SECONDS", "300"))

    PROVIDER_TIMEOUT_SECONDS: float = float(os.getenv("PROVIDER_TIMEOUT_SECONDS", "30.0"))

    @property
    def sarvam_configured(self) -> bool:
        return bool(self.SARVAM_API_KEY)

    @property
    def gemini_configured(self) -> bool:
        return bool(self.GEMINI_API_KEY)

    @property
    def live_mode_ready(self) -> bool:
        return self.sarvam_configured and self.gemini_configured

    @property
    def operating_mode(self) -> str:
        return "live" if self.live_mode_ready else "demo"

    @property
    def cors_origins(self) -> list[str]:
        raw = os.getenv(
            "CORS_ORIGINS",
            "http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173,http://127.0.0.1:5173",
        )
        return [origin.strip() for origin in raw.split(",") if origin.strip()]


settings = Settings()
