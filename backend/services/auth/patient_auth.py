"""Separate patient-portal JWT authentication & ownership enforcement (NF-INNOVATION-03).

Aligned with staff JWT rules (DEF-009):
- Minimum signing secret length: 32 characters
- Algorithm: `settings.AUTH_JWT_ALGORITHM`
- Issuer & audience validation required
- Explicit token-type separation (`typ="patient_access"`)
- Binds transaction-local PostgreSQL RLS context (`app.current_patient_id`) via verified server state
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import uuid

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from config import settings
from db.models import Patient, PatientAccount
from db.session import get_db_session
from services.auth.rls import set_rls_patient_context

PATIENT_TOKEN_TYPE = "patient_access"
_MIN_JWT_SECRET_LENGTH = 32
_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthenticatedPatient:
    account_id: uuid.UUID
    patient_id: uuid.UUID
    email: str


def _require_signing_secret() -> str:
    raw = (settings.AUTH_JWT_SECRET or "").strip()
    if not raw or len(raw) < _MIN_JWT_SECRET_LENGTH:
        raise HTTPException(
            status_code=503,
            detail="Authentication signing secret is not configured or does not meet minimum length.",
        )
    return raw


def issue_patient_access_token(
    *,
    account_id: uuid.UUID,
    patient_id: uuid.UUID,
    email: str,
    ttl_minutes: int = 120,
) -> str:
    secret = _require_signing_secret()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(account_id),
        "pid": str(patient_id),
        "email": email.strip().lower(),
        "typ": PATIENT_TOKEN_TYPE,
        "iss": settings.AUTH_JWT_ISSUER,
        "aud": settings.AUTH_JWT_AUDIENCE,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=ttl_minutes)).timestamp()),
    }
    return jwt.encode(payload, secret, algorithm=settings.AUTH_JWT_ALGORITHM)


def verify_patient_access_token(token: str) -> AuthenticatedPatient:
    secret = _require_signing_secret()
    try:
        decoded = jwt.decode(
            token,
            secret,
            algorithms=[settings.AUTH_JWT_ALGORITHM],
            issuer=settings.AUTH_JWT_ISSUER,
            audience=settings.AUTH_JWT_AUDIENCE,
            options={"require": ["sub", "pid", "email", "typ", "exp", "iat", "iss", "aud"]},
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired patient session.") from exc

    if decoded.get("typ") != PATIENT_TOKEN_TYPE:
        raise HTTPException(
            status_code=403,
            detail="Staff tokens cannot be used on patient portal endpoints.",
        )
    try:
        account_id = uuid.UUID(str(decoded["sub"]))
        patient_id = uuid.UUID(str(decoded["pid"]))
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="Malformed patient session token.") from exc

    return AuthenticatedPatient(
        account_id=account_id,
        patient_id=patient_id,
        email=str(decoded.get("email") or "").strip().lower(),
    )


def get_authenticated_patient(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    session: Session = Depends(get_db_session),
) -> AuthenticatedPatient:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="Patient authentication required.")
    principal = verify_patient_access_token(credentials.credentials)

    is_pg = session.bind is not None and session.bind.dialect.name == "postgresql"
    if is_pg:
        row = session.execute(
            text(
                "SELECT patient_id, patient_reference, full_name, preferred_language, email "
                "FROM public.patient_auth_get_active_profile(:account_id, :patient_id)"
            ),
            {"account_id": str(principal.account_id), "patient_id": str(principal.patient_id)},
        ).first()
        if row is None:
            raise HTTPException(status_code=401, detail="Patient portal account is inactive or revoked.")
        set_rls_patient_context(session, principal.patient_id)
        return principal

    account = session.execute(
        select(PatientAccount).where(
            PatientAccount.id == principal.account_id,
            PatientAccount.patient_id == principal.patient_id,
            PatientAccount.status == "ACTIVE",
        )
    ).scalar_one_or_none()
    if account is None:
        raise HTTPException(status_code=401, detail="Patient portal account is inactive or revoked.")
    patient = session.get(Patient, account.patient_id)
    if patient is None:
        raise HTTPException(status_code=401, detail="Patient record not found.")
    return principal
