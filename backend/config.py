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

    DATABASE_URL: str = os.getenv("DATABASE_URL", "").strip()
    DATABASE_POOL_SIZE: int = int(os.getenv("DATABASE_POOL_SIZE", "5"))
    DATABASE_MAX_OVERFLOW: int = int(os.getenv("DATABASE_MAX_OVERFLOW", "10"))

    SARVAM_API_KEY: str = os.getenv("SARVAM_API_KEY", "").strip()
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "").strip()
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"

    # Short sync REST path limits (<= 30s, <= 10 MB)
    MAX_AUDIO_UPLOAD_BYTES: int = int(os.getenv("MAX_AUDIO_UPLOAD_BYTES", str(10 * 1024 * 1024)))
    MAX_AUDIO_DURATION_SECONDS: int = int(os.getenv("MAX_AUDIO_DURATION_SECONDS", "30"))

    # Multi-minute Batch STT path limits (<= 600s / 10 min, <= 50 MB)
    MAX_CONSULTATION_DURATION_SECONDS: int = int(os.getenv("MAX_CONSULTATION_DURATION_SECONDS", "600"))
    MAX_BATCH_UPLOAD_BYTES: int = int(os.getenv("MAX_BATCH_UPLOAD_BYTES", str(50 * 1024 * 1024)))
    BATCH_JOB_POLL_TIMEOUT_SECONDS: int = int(os.getenv("BATCH_JOB_POLL_TIMEOUT_SECONDS", "300"))

    PROVIDER_TIMEOUT_SECONDS: float = float(os.getenv("PROVIDER_TIMEOUT_SECONDS", "45.0"))

    # Private server-side TTS audio storage (never served statically or via nginx)
    PRIVATE_AUDIO_STORAGE_DIR: str = os.getenv(
        "PRIVATE_AUDIO_STORAGE_DIR",
        str(Path(__file__).resolve().parent / "private_audio"),
    ).strip()

    # Authentication & Session Configuration (WP-03B)
    AUTH_JWT_SECRET: str = os.getenv("AUTH_JWT_SECRET", "").strip()
    AUTH_JWT_ALGORITHM: str = os.getenv("AUTH_JWT_ALGORITHM", "HS256").strip() or "HS256"
    AUTH_JWT_ISSUER: str = os.getenv("AUTH_JWT_ISSUER", "nidanflow").strip() or "nidanflow"
    AUTH_JWT_AUDIENCE: str = os.getenv("AUTH_JWT_AUDIENCE", "nidanflow-api").strip() or "nidanflow-api"
    AUTH_ACCESS_TOKEN_TTL_SECONDS: int = int(os.getenv("AUTH_ACCESS_TOKEN_TTL_SECONDS", "900"))
    AUTH_REFRESH_TOKEN_TTL_SECONDS: int = int(os.getenv("AUTH_REFRESH_TOKEN_TTL_SECONDS", "86400"))
    AUTH_REMEMBER_ME_TTL_SECONDS: int = int(os.getenv("AUTH_REMEMBER_ME_TTL_SECONDS", "2592000"))
    AUTH_RESET_TOKEN_TTL_SECONDS: int = int(os.getenv("AUTH_RESET_TOKEN_TTL_SECONDS", "900"))
    CONSENT_TOKEN_TTL_SECONDS: int = max(
        60, min(86400, int(os.getenv("CONSENT_TOKEN_TTL_SECONDS", "3600")))
    )
    AUTH_COOKIE_SECURE: bool = os.getenv("AUTH_COOKIE_SECURE", "false").strip().lower() in ("1", "true", "yes")
    AUTH_COOKIE_SAMESITE: str = os.getenv("AUTH_COOKIE_SAMESITE", "lax").strip().lower() or "lax"

    # Authentication rate limiting (QA2-SEC-001)
    AUTH_RATE_LIMIT_ENABLED: bool = os.getenv("AUTH_RATE_LIMIT_ENABLED", "true").strip().lower() in ("1", "true", "yes")
    AUTH_RATE_LIMIT_WINDOW_SECONDS: int = max(10, int(os.getenv("AUTH_RATE_LIMIT_WINDOW_SECONDS", "60")))
    AUTH_RATE_LIMIT_IP_MAX: int = max(1, int(os.getenv("AUTH_RATE_LIMIT_IP_MAX", "20")))
    AUTH_RATE_LIMIT_ACCOUNT_MAX: int = max(1, int(os.getenv("AUTH_RATE_LIMIT_ACCOUNT_MAX", "10")))

    # Legacy Release 1 route gating (QA2-SEC-002): fail closed in production/unknown envs
    ENABLE_LEGACY_R1_ROUTES: bool = (
        os.getenv("ENABLE_LEGACY_R1_ROUTES", "").strip().lower() in ("1", "true", "yes")
        if os.getenv("ENABLE_LEGACY_R1_ROUTES", "").strip()
        else os.getenv("APP_ENV", os.getenv("ENVIRONMENT", "development")).strip().lower()
        in ("demo", "development", "test", "pytest")
    )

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
