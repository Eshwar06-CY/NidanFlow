from config import settings
from db.session import check_database_connection, database_configured
from schemas.health import HealthResponse


def get_health_status() -> HealthResponse:
    """Return API and optional database connectivity health without exposing secrets."""
    database_status = "not_configured"
    overall_status = "ok"
    if database_configured():
        try:
            database_status = "connected" if check_database_connection() else "unavailable"
        except Exception:
            database_status = "unavailable"
            overall_status = "degraded"

    return HealthResponse(
        status=overall_status,
        application=settings.APP_NAME,
        version=settings.APP_VERSION,
        database=database_status,
    )
