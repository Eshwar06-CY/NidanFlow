from config import settings
from schemas.health import HealthResponse


def get_health_status() -> HealthResponse:
    """Return the current health metadata for the NidanFlow backend."""
    return HealthResponse(
        status="ok",
        application=settings.APP_NAME,
        version=settings.APP_VERSION,
    )
