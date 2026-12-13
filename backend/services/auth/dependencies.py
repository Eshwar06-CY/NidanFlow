"""FastAPI dependency helpers for provider-neutral authentication and tenant context."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional
import uuid

from fastapi import Depends, Header
from sqlalchemy import select
from sqlalchemy.orm import Session

from db.models import User, UserSession
from db.session import database_configured, get_db_session, get_session_factory
from services.auth.base import (
    AuthenticatedIdentity,
    AuthenticationError,
    AuthVerifier,
    TenantContext,
)
from services.auth.context import resolve_tenant_context
from services.auth.jwt_verifier import LocalJWTAuthVerifier
from services.auth.rls import set_rls_user_context


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def get_auth_verifier() -> AuthVerifier:
    """Return concrete LocalJWTAuthVerifier (fails closed if AUTH_JWT_SECRET is unconfigured)."""
    return LocalJWTAuthVerifier()


def _verify_active_user_and_session(
    db: Session,
    user_id_str: str,
    session_id_str: str,
) -> None:
    now = datetime.now(timezone.utc)
    user_uuid = uuid.UUID(user_id_str)
    session_uuid = uuid.UUID(session_id_str)

    user = db.execute(
        select(User.id).where(User.id == user_uuid, User.account_status == "ACTIVE")
    ).scalar_one_or_none()
    if user is None:
        raise AuthenticationError("Authenticated user account is missing or inactive.")

    if db.bind is not None and db.bind.dialect.name == "postgresql":
        set_rls_user_context(db, user_uuid)

    user_sess = db.execute(
        select(UserSession).where(
            UserSession.id == session_uuid,
            UserSession.user_id == user_uuid,
        )
    ).scalar_one_or_none()
    if (
        user_sess is None
        or user_sess.revoked_at is not None
        or _as_utc(user_sess.expires_at) <= now
    ):
        raise AuthenticationError("Session has been revoked or expired.")


def get_authenticated_identity(
    authorization: Optional[str] = Header(default=None),
    verifier: AuthVerifier = Depends(get_auth_verifier),
) -> AuthenticatedIdentity:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AuthenticationError("Missing or invalid Bearer authorization header.")
    token = authorization[7:].strip()
    if not token:
        raise AuthenticationError("Empty Bearer token.")

    if isinstance(verifier, LocalJWTAuthVerifier):
        claims = verifier.decode_claims(token)
        if database_configured():
            with get_session_factory()() as db:
                _verify_active_user_and_session(db, str(claims["sub"]), str(claims["sid"]))
        return AuthenticatedIdentity(
            subject=str(claims["sub"]),
            email=str(claims["email"]).strip().lower(),
            provider="local_jwt",
        )

    return verifier.verify_token(token)


def get_tenant_context(
    x_clinic_id: Optional[str] = Header(default=None, alias="X-Clinic-Id"),
    x_request_id: Optional[str] = Header(default="", alias="X-Request-Id"),
    identity: AuthenticatedIdentity = Depends(get_authenticated_identity),
    session: Session = Depends(get_db_session),
) -> TenantContext:
    if not x_clinic_id or not x_clinic_id.strip():
        raise AuthenticationError("X-Clinic-Id header is required for tenant-scoped operations.")
    try:
        clinic_uuid = uuid.UUID(x_clinic_id.strip())
    except ValueError as exc:
        raise AuthenticationError("X-Clinic-Id must be a valid UUID.") from exc

    return resolve_tenant_context(
        session=session,
        identity=identity,
        requested_clinic_id=clinic_uuid,
        request_reference=(x_request_id or "").strip(),
    )
