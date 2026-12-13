"""SQLAlchemy engine and session helpers.

The prototype remains runnable in demo mode without PostgreSQL. Set DATABASE_URL
to enable persistence infrastructure. Schema changes are applied only through
explicit Alembic migrations, never implicitly at application startup.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Generator

from fastapi import HTTPException
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from config import settings


def _normalized_database_url() -> str | None:
    raw = settings.DATABASE_URL.strip()
    if not raw:
        return None
    if raw.startswith("postgres://"):
        return "postgresql+psycopg://" + raw[len("postgres://"):]
    if raw.startswith("postgresql://") and "+psycopg" not in raw:
        return "postgresql+psycopg://" + raw[len("postgresql://"):]
    return raw


def database_configured() -> bool:
    return _normalized_database_url() is not None


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    url = _normalized_database_url()
    if not url:
        raise RuntimeError("DATABASE_URL is not configured. Set it to enable persistent storage.")
    return _attach_pool_reset_listener(
        create_engine(
            url,
            pool_pre_ping=True,
            pool_size=settings.DATABASE_POOL_SIZE,
            max_overflow=settings.DATABASE_MAX_OVERFLOW,
            pool_recycle=1800,
            future=True,
        )
    )


def _attach_pool_reset_listener(engine: Engine) -> Engine:
    if engine.dialect.name == "postgresql":
        @event.listens_for(engine, "checkout")
        def _reset_rls_gucs_on_checkout(dbapi_connection, _connection_record, _connection_proxy):
            with dbapi_connection.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_catalog.set_config('app.current_clinic_id', '', false), "
                    "pg_catalog.set_config('app.current_user_id', '', false), "
                    "pg_catalog.set_config('app.current_patient_id', '', false)"
                )
            dbapi_connection.commit()
    return engine


@lru_cache(maxsize=1)
def get_session_factory():
    return sessionmaker(bind=get_engine(), autoflush=False, autocommit=False, expire_on_commit=False)


def get_db_session() -> Generator[Session, None, None]:
    if not database_configured():
        raise HTTPException(status_code=503, detail="Persistent database is not configured.")
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


def check_database_connection() -> bool:
    if not database_configured():
        return False
    with get_engine().connect() as connection:
        connection.execute(text("SELECT 1"))
    return True


def verify_runtime_db_role() -> tuple[str, bool, bool]:
    """Verify runtime DB connection is NOSUPERUSER and NOBYPASSRLS; fail closed otherwise."""
    engine = get_engine()
    if engine is None or engine.dialect.name != "postgresql":
        return ("none", False, False)
    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT current_user, rolsuper, rolbypassrls "
                "FROM pg_roles WHERE rolname = current_user"
            )
        ).first()
    if row is None:
        raise RuntimeError("Unable to verify runtime PostgreSQL role privileges.")
    rolname, rolsuper, rolbypassrls = str(row[0]), bool(row[1]), bool(row[2])
    if rolsuper or rolbypassrls:
        raise RuntimeError(
            f"Runtime database role '{rolname}' violates least-privilege policy "
            f"(rolsuper={rolsuper}, rolbypassrls={rolbypassrls}). "
            "Runtime connections must use a NOSUPERUSER NOBYPASSRLS role (nidanflow_app)."
        )
    return (rolname, rolsuper, rolbypassrls)


def dispose_database_engine() -> None:
    """Dispose cached engine/session factory; useful for controlled shutdown and tests."""
    factory = get_session_factory.cache_info()
    if factory.currsize:
        get_session_factory.cache_clear()
    engine_cache = get_engine.cache_info()
    if engine_cache.currsize:
        engine = get_engine()
        engine.dispose()
        get_engine.cache_clear()
