"""Session lifecycle, clinic registration, and password recovery services."""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone
import json
import re
from typing import Optional
import uuid

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.orm import Session, load_only

from config import settings
from db.models import (
    AuditEvent,
    Clinic,
    ClinicMembership,
    Organization,
    OrganizationMembership,
    PasswordResetToken,
    User,
    UserSession,
)
from schemas.auth import (
    AuthTokenResponse,
    ClinicMembershipSummary,
    ClinicRegisterRequest,
    ClinicRegisterResponse,
    CurrentIdentityResponse,
    UserIdentitySummary,
)
from services.auth.base import (
    AuthenticatedIdentity,
    AuthenticationError,
    ROLE_PERMISSIONS,
    StaffRole,
)
from services.auth.context import resolve_tenant_context
from services.auth.rls import set_rls_tenant_context, set_rls_user_context
from services.auth.jwt_verifier import (
    generate_opaque_token,
    hash_opaque_token,
    issue_access_token,
)
from services.auth.passwords import hash_password, validate_password_policy, verify_password

# Precomputed Argon2id dummy hash used to equalize timing when user email does not exist.
_DUMMY_ARGON2_HASH = hash_password("DummyTimingEqualizer#2026!")


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _slug_clinic_code(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "-", name.strip()).strip("-").upper()[:20]
    suffix = uuid.uuid4().hex[:6].upper()
    return f"{cleaned or 'CLINIC'}-{suffix}"


class PasswordResetDeliveryProvider(ABC):
    """Abstraction for sending password recovery tokens (no raw tokens in API responses or prod logs)."""

    @abstractmethod
    def send_reset_token(self, email: str, raw_token: str) -> bool:
        """Deliver reset token to user. Returns True only if real delivery succeeded."""


class NullPasswordResetDelivery(PasswordResetDeliveryProvider):
    """Default safe provider when no transactional email service is configured."""

    def send_reset_token(self, email: str, raw_token: str) -> bool:
        return False


def _is_postgres(session: Session) -> bool:
    return session.bind is not None and session.bind.dialect.name == "postgresql"


def _audit(
    session: Session,
    *,
    action: str,
    entity_type: str,
    entity_id: str,
    outcome: str = "SUCCESS",
    actor_user_id: Optional[uuid.UUID] = None,
    organization_id: Optional[uuid.UUID] = None,
    clinic_id: Optional[uuid.UUID] = None,
    request_reference: str = "",
    metadata: Optional[dict] = None,
) -> None:
    if clinic_id is None and _is_postgres(session):
        session.execute(
            text(
                "SELECT public.write_global_audit_event("
                ":action, :entity_type, :entity_id, :actor_user_id, :outcome, :req_ref, CAST(:meta AS jsonb))"
            ),
            {
                "action": action,
                "entity_type": entity_type,
                "entity_id": entity_id,
                "actor_user_id": str(actor_user_id) if actor_user_id else None,
                "outcome": outcome,
                "req_ref": request_reference or None,
                "meta": json.dumps(metadata or {}),
            },
        )
        return

    session.add(
        AuditEvent(
            organization_id=organization_id,
            clinic_id=clinic_id,
            actor_user_id=actor_user_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            request_reference=request_reference or None,
            outcome=outcome,
            metadata_json=metadata or {},
        )
    )


def _user_summary(user: User) -> UserIdentitySummary:
    return UserIdentitySummary(
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        account_status=user.account_status,
        is_platform_admin=False,
    )


def _list_user_memberships(session: Session, user_id: uuid.UUID) -> list[ClinicMembershipSummary]:
    rows = session.execute(
        select(ClinicMembership, Clinic)
        .join(Clinic, Clinic.id == ClinicMembership.clinic_id)
        .where(
            ClinicMembership.user_id == user_id,
            ClinicMembership.status == "ACTIVE",
            Clinic.status == "ACTIVE",
        )
    ).all()
    return [
        ClinicMembershipSummary(
            membership_id=m.id,
            organization_id=c.organization_id,
            clinic_id=c.id,
            clinic_name=c.name,
            role=m.role,
            status=m.status,
        )
        for m, c in rows
    ]


def register_clinic_admin(
    session: Session,
    payload: ClinicRegisterRequest,
    *,
    request_reference: str = "",
) -> ClinicRegisterResponse:
    if not payload.terms_accepted:
        raise HTTPException(
            status_code=400,
            detail="Agreement to terms and privacy notice is required.",
        )

    try:
        validate_password_policy(payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    normalized_email = payload.email.strip().lower()
    existing = session.execute(
        select(User.id).where(User.email == normalized_email)
    ).scalar_one_or_none()
    if existing is not None:
        # Generic message to limit account enumeration
        raise HTTPException(
            status_code=409,
            detail="Unable to complete registration with the provided details.",
        )

    user = User(
        id=uuid.uuid4(),
        email=normalized_email,
        phone=payload.phone.strip(),
        full_name=payload.admin_name.strip(),
        password_hash=hash_password(payload.password),
        account_status="ACTIVE",
    )
    org = Organization(
        id=uuid.uuid4(),
        name=payload.clinic_name.strip(),
        organization_type="CLINIC_GROUP",
        status="ACTIVE",
    )
    clinic = Clinic(
        id=uuid.uuid4(),
        organization_id=org.id,
        name=payload.clinic_name.strip(),
        clinic_code=_slug_clinic_code(payload.clinic_name),
        status="ACTIVE",
    )
    session.add_all([user, org])
    session.flush()
    session.add(clinic)
    session.flush()

    if _is_postgres(session):
        set_rls_user_context(session, user.id)
        set_rls_tenant_context(session, clinic.id)

    org_member = OrganizationMembership(
        id=uuid.uuid4(),
        organization_id=org.id,
        user_id=user.id,
        role=StaffRole.ORGANIZATION_ADMIN.value,
        status="ACTIVE",
    )
    clinic_member = ClinicMembership(
        id=uuid.uuid4(),
        clinic_id=clinic.id,
        user_id=user.id,
        role=StaffRole.CLINIC_ADMIN.value,
        status="ACTIVE",
    )
    session.add_all([org_member, clinic_member])

    _audit(
        session,
        action="CLINIC_REGISTERED",
        entity_type="clinic",
        entity_id=str(clinic.id),
        actor_user_id=user.id,
        organization_id=org.id,
        clinic_id=clinic.id,
        request_reference=request_reference,
    )
    session.commit()

    return ClinicRegisterResponse(
        user_id=user.id,
        organization_id=org.id,
        clinic_id=clinic.id,
        email=user.email,
        role=StaffRole.CLINIC_ADMIN.value,
        verification_required=False,
        message="Clinic administrator account created.",
    )


def login_with_password(
    session: Session,
    *,
    email: str,
    password: str,
    remember_me: bool = False,
    user_agent: str = "",
    ip_address: str = "",
    request_reference: str = "",
) -> tuple[AuthTokenResponse, str, int]:
    normalized_email = email.strip().lower()
    if _is_postgres(session):
        cred = session.execute(
            text(
                "SELECT user_id, email, full_name, account_status, password_hash "
                "FROM public.auth_get_login_credentials(:email)"
            ),
            {"email": normalized_email},
        ).first()
        user_id = cred.user_id if cred is not None else None
        user_email = cred.email if cred is not None else normalized_email
        user_full_name = cred.full_name if cred is not None else ""
        user_status = cred.account_status if cred is not None else ""
        stored_hash = cred.password_hash if cred is not None else _DUMMY_ARGON2_HASH
    else:
        user = session.execute(
            select(User).where(User.email == normalized_email)
        ).scalar_one_or_none()
        user_id = user.id if user is not None else None
        user_email = user.email if user is not None else normalized_email
        user_full_name = user.full_name if user is not None else ""
        user_status = user.account_status if user is not None else ""
        stored_hash = user.password_hash if user is not None else _DUMMY_ARGON2_HASH

    password_ok = verify_password(password, stored_hash)
    if user_id is None or not password_ok or user_status != "ACTIVE":
        _audit(
            session,
            action="AUTH_LOGIN_FAILED",
            entity_type="user",
            entity_id=str(user_id) if user_id else "unknown",
            outcome="DENIED",
            actor_user_id=user_id,
            request_reference=request_reference,
            metadata={"reason": "invalid_credentials_or_inactive"},
        )
        session.commit()
        raise AuthenticationError("Invalid email or password.")

    now = datetime.now(timezone.utc)
    refresh_ttl = (
        settings.AUTH_REMEMBER_ME_TTL_SECONDS
        if remember_me
        else settings.AUTH_REFRESH_TOKEN_TTL_SECONDS
    )
    raw_refresh = generate_opaque_token()
    session_id = uuid.uuid4()
    family_id = uuid.uuid4()

    if _is_postgres(session):
        set_rls_user_context(session, user_id)

    db_session = UserSession(
        id=session_id,
        user_id=user_id,
        token_hash=hash_opaque_token(raw_refresh),
        token_family_id=family_id,
        created_at=now,
        expires_at=now + timedelta(seconds=refresh_ttl),
        last_used_at=now,
        user_agent=user_agent[:255] if user_agent else None,
        ip_address=ip_address[:64] if ip_address else None,
    )
    session.add(db_session)
    session.flush()

    access_token = issue_access_token(
        user_id=user_id,
        email=user_email,
        session_id=session_id,
    )
    memberships = _list_user_memberships(session, user_id)

    _audit(
        session,
        action="AUTH_LOGIN_SUCCESS",
        entity_type="user_session",
        entity_id=str(session_id),
        actor_user_id=user_id,
        request_reference=request_reference,
    )
    session.commit()

    resp = AuthTokenResponse(
        access_token=access_token,
        refresh_token=raw_refresh,
        expires_in=settings.AUTH_ACCESS_TOKEN_TTL_SECONDS,
        user=UserIdentitySummary(
            user_id=user_id,
            email=user_email,
            full_name=user_full_name,
            account_status=user_status,
            is_platform_admin=False,
        ),
        clinic_memberships=memberships,
    )
    return resp, raw_refresh, refresh_ttl


def rotate_refresh_session(
    session: Session,
    *,
    raw_refresh_token: str,
    user_agent: str = "",
    ip_address: str = "",
    request_reference: str = "",
) -> tuple[AuthTokenResponse, str, int]:
    if not raw_refresh_token or len(raw_refresh_token.strip()) < 16:
        raise AuthenticationError("Invalid refresh token.")

    token_hash = hash_opaque_token(raw_refresh_token.strip())

    if _is_postgres(session):
        new_raw_refresh = generate_opaque_token()
        new_session_id = uuid.uuid4()
        new_token_hash = hash_opaque_token(new_raw_refresh)
        row = session.execute(
            text(
                "SELECT outcome, user_id, email, token_family_id, expires_at "
                "FROM public.auth_rotate_refresh_session("
                ":tok_hash, :new_sid, :new_tok_hash, :ua, :ip)"
            ),
            {
                "tok_hash": token_hash,
                "new_sid": str(new_session_id),
                "new_tok_hash": new_token_hash,
                "ua": user_agent[:255] if user_agent else None,
                "ip": ip_address[:64] if ip_address else None,
            },
        ).first()
        if row is None or row.outcome == "NOT_FOUND":
            raise AuthenticationError("Invalid refresh token.")
        if row.outcome == "REUSE_DETECTED":
            _audit(
                session,
                action="AUTH_REFRESH_REUSE_DETECTED",
                entity_type="user_session",
                entity_id=str(row.token_family_id),
                outcome="DENIED",
                actor_user_id=row.user_id,
                request_reference=request_reference,
                metadata={"token_family_id": str(row.token_family_id)},
            )
            session.commit()
            raise AuthenticationError("Refresh token reuse detected; session family revoked.")
        if row.outcome == "EXPIRED":
            session.commit()
            raise AuthenticationError("Refresh token has expired.")
        if row.outcome == "USER_INACTIVE":
            session.commit()
            raise AuthenticationError("User account is inactive or missing.")

        now = datetime.now(timezone.utc)
        remaining_seconds = max(60, int((_as_utc(row.expires_at) - now).total_seconds()))
        user = session.execute(
            select(User)
            .options(load_only(User.id, User.email, User.full_name, User.account_status))
            .where(User.id == row.user_id)
        ).scalar_one()
        set_rls_user_context(session, user.id)
        access_token = issue_access_token(
            user_id=user.id,
            email=user.email,
            session_id=new_session_id,
        )
        memberships = _list_user_memberships(session, user.id)
        _audit(
            session,
            action="AUTH_REFRESH_ROTATED",
            entity_type="user_session",
            entity_id=str(new_session_id),
            actor_user_id=user.id,
            request_reference=request_reference,
        )
        session.commit()
        resp = AuthTokenResponse(
            access_token=access_token,
            refresh_token=new_raw_refresh,
            expires_in=settings.AUTH_ACCESS_TOKEN_TTL_SECONDS,
            user=_user_summary(user),
            clinic_memberships=memberships,
        )
        return resp, new_raw_refresh, remaining_seconds

    stmt = select(UserSession).where(UserSession.token_hash == token_hash)
    if session.bind is not None and session.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    existing = session.execute(stmt).scalar_one_or_none()

    if existing is None:
        raise AuthenticationError("Invalid refresh token.")

    now = datetime.now(timezone.utc)

    # Refresh token reuse detection: revoke the entire family immediately
    if existing.revoked_at is not None:
        family_rows = session.execute(
            select(UserSession).where(
                UserSession.token_family_id == existing.token_family_id,
                UserSession.revoked_at.is_(None),
            )
        ).scalars().all()
        for row in family_rows:
            row.revoked_at = now
            row.revocation_reason = "refresh_token_reuse_detected"

        _audit(
            session,
            action="AUTH_REFRESH_REUSE_DETECTED",
            entity_type="user_session",
            entity_id=str(existing.id),
            outcome="DENIED",
            actor_user_id=existing.user_id,
            request_reference=request_reference,
            metadata={"token_family_id": str(existing.token_family_id)},
        )
        session.commit()
        raise AuthenticationError("Refresh token reuse detected; session family revoked.")

    if _as_utc(existing.expires_at) <= now:
        existing.revoked_at = now
        existing.revocation_reason = "expired"
        session.commit()
        raise AuthenticationError("Refresh token has expired.")

    user = session.execute(select(User).where(User.id == existing.user_id)).scalar_one_or_none()
    if user is None or user.account_status != "ACTIVE":
        existing.revoked_at = now
        existing.revocation_reason = "user_inactive"
        session.commit()
        raise AuthenticationError("User account is inactive or missing.")

    # Preserve remaining session horizon from original expiry (bounded by max TTL)
    remaining_seconds = max(
        60,
        int((_as_utc(existing.expires_at) - now).total_seconds()),
    )

    existing.revoked_at = now
    existing.last_used_at = now
    existing.revocation_reason = "rotated"

    new_raw_refresh = generate_opaque_token()
    new_session_id = uuid.uuid4()
    replacement = UserSession(
        id=new_session_id,
        user_id=user.id,
        token_hash=hash_opaque_token(new_raw_refresh),
        token_family_id=existing.token_family_id,
        parent_session_id=existing.id,
        created_at=now,
        expires_at=_as_utc(existing.expires_at),
        last_used_at=now,
        user_agent=user_agent[:255] if user_agent else existing.user_agent,
        ip_address=ip_address[:64] if ip_address else existing.ip_address,
    )
    session.add(replacement)
    session.flush()

    access_token = issue_access_token(
        user_id=user.id,
        email=user.email,
        session_id=new_session_id,
    )
    memberships = _list_user_memberships(session, user.id)

    _audit(
        session,
        action="AUTH_TOKEN_REFRESHED",
        entity_type="user_session",
        entity_id=str(new_session_id),
        actor_user_id=user.id,
        request_reference=request_reference,
    )
    session.commit()

    resp = AuthTokenResponse(
        access_token=access_token,
        refresh_token=new_raw_refresh,
        expires_in=settings.AUTH_ACCESS_TOKEN_TTL_SECONDS,
        user=_user_summary(user),
        clinic_memberships=memberships,
    )
    return resp, new_raw_refresh, remaining_seconds


def logout_sessions(
    session: Session,
    *,
    user_id: uuid.UUID,
    session_id: Optional[uuid.UUID],
    raw_refresh_token: Optional[str] = None,
    revoke_all: bool = False,
    request_reference: str = "",
) -> int:
    now = datetime.now(timezone.utc)
    revoked_count = 0

    if _is_postgres(session):
        set_rls_user_context(session, user_id)

    if revoke_all:
        rows = session.execute(
            select(UserSession).where(
                UserSession.user_id == user_id,
                UserSession.revoked_at.is_(None),
            )
        ).scalars().all()
        for row in rows:
            row.revoked_at = now
            row.revocation_reason = "logout_all"
            revoked_count += 1
    else:
        target_ids: list[uuid.UUID] = []
        if session_id is not None:
            target_ids.append(session_id)
        if raw_refresh_token:
            tok_hash = hash_opaque_token(raw_refresh_token.strip())
            by_tok = session.execute(
                select(UserSession).where(
                    UserSession.token_hash == tok_hash,
                    UserSession.user_id == user_id,
                )
            ).scalar_one_or_none()
            if by_tok is not None:
                target_ids.append(by_tok.id)

        if target_ids:
            rows = session.execute(
                select(UserSession).where(
                    UserSession.id.in_(target_ids),
                    UserSession.user_id == user_id,
                    UserSession.revoked_at.is_(None),
                )
            ).scalars().all()
            for row in rows:
                row.revoked_at = now
                row.revocation_reason = "logout"
                revoked_count += 1

    _audit(
        session,
        action="AUTH_LOGOUT",
        entity_type="user",
        entity_id=str(user_id),
        actor_user_id=user_id,
        request_reference=request_reference,
        metadata={"sessions_revoked": revoked_count, "revoke_all": revoke_all},
    )
    session.commit()
    return revoked_count


def get_current_identity_details(
    session: Session,
    *,
    identity: AuthenticatedIdentity,
    requested_clinic_id: Optional[uuid.UUID] = None,
    request_reference: str = "",
) -> CurrentIdentityResponse:
    user = session.execute(
        select(User)
        .options(load_only(User.id, User.email, User.full_name, User.account_status))
        .where(
            User.email == identity.email.strip().lower(),
            User.account_status == "ACTIVE",
        )
    ).scalar_one_or_none()
    if user is None:
        raise AuthenticationError("Authenticated user account is missing or inactive.")

    if _is_postgres(session):
        set_rls_user_context(session, user.id)

    memberships = _list_user_memberships(session, user.id)
    active_clinic_id = None
    active_role = None
    permissions: list[str] = []

    if requested_clinic_id is not None:
        ctx = resolve_tenant_context(
            session=session,
            identity=identity,
            requested_clinic_id=requested_clinic_id,
            request_reference=request_reference,
        )
        active_clinic_id = ctx.clinic_id
        active_role = ctx.role.value
        permissions = sorted(p.value for p in ROLE_PERMISSIONS.get(ctx.role, frozenset()))

    return CurrentIdentityResponse(
        user=_user_summary(user),
        clinic_memberships=memberships,
        active_clinic_id=active_clinic_id,
        active_role=active_role,
        permissions=permissions,
    )


def initiate_password_reset(
    session: Session,
    *,
    email: str,
    delivery_provider: Optional[PasswordResetDeliveryProvider] = None,
    request_reference: str = "",
) -> bool:
    """Create a single-use hashed reset token if user exists. Returns True only if delivered."""
    normalized_email = email.strip().lower()
    user = session.execute(
        select(User)
        .options(load_only(User.id, User.email, User.account_status))
        .where(
            User.email == normalized_email,
            User.account_status == "ACTIVE",
        )
    ).scalar_one_or_none()

    if user is None:
        return False

    now = datetime.now(timezone.utc)
    raw_token = generate_opaque_token()
    tok_hash = hash_opaque_token(raw_token)
    if _is_postgres(session):
        session.execute(
            text("SELECT public.auth_create_password_reset_token(:email, :tok_hash, :ttl)"),
            {
                "email": normalized_email,
                "tok_hash": tok_hash,
                "ttl": settings.AUTH_RESET_TOKEN_TTL_SECONDS,
            },
        )
    else:
        reset_row = PasswordResetToken(
            id=uuid.uuid4(),
            user_id=user.id,
            token_hash=tok_hash,
            created_at=now,
            expires_at=now + timedelta(seconds=settings.AUTH_RESET_TOKEN_TTL_SECONDS),
        )
        session.add(reset_row)
    _audit(
        session,
        action="AUTH_PASSWORD_RESET_REQUESTED",
        entity_type="user",
        entity_id=str(user.id),
        actor_user_id=user.id,
        request_reference=request_reference,
    )
    session.commit()

    provider = delivery_provider or NullPasswordResetDelivery()
    return provider.send_reset_token(user.email, raw_token)


def complete_password_reset(
    session: Session,
    *,
    raw_token: str,
    new_password: str,
    request_reference: str = "",
) -> None:
    try:
        validate_password_policy(new_password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    tok_hash = hash_opaque_token(raw_token.strip())
    if _is_postgres(session):
        new_pw_hash = hash_password(new_password)
        reset_user_id = session.execute(
            text("SELECT public.auth_complete_password_reset(:tok_hash, :pw_hash)"),
            {"tok_hash": tok_hash, "pw_hash": new_pw_hash},
        ).scalar_one_or_none()
        if reset_user_id is None:
            raise HTTPException(
                status_code=400,
                detail="Invalid or expired password reset token.",
            )
        _audit(
            session,
            action="AUTH_PASSWORD_RESET_COMPLETED",
            entity_type="user",
            entity_id=str(reset_user_id),
            actor_user_id=reset_user_id,
            request_reference=request_reference,
        )
        session.commit()
        return

    stmt = select(PasswordResetToken).where(PasswordResetToken.token_hash == tok_hash)
    if session.bind is not None and session.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    reset_row = session.execute(stmt).scalar_one_or_none()

    now = datetime.now(timezone.utc)
    if (
        reset_row is None
        or reset_row.consumed_at is not None
        or _as_utc(reset_row.expires_at) <= now
    ):
        raise HTTPException(
            status_code=400,
            detail="Invalid or expired password reset token.",
        )

    user = session.execute(select(User).where(User.id == reset_row.user_id)).scalar_one_or_none()
    if user is None or user.account_status != "ACTIVE":
        raise HTTPException(status_code=400, detail="Invalid or expired password reset token.")

    reset_row.consumed_at = now
    user.password_hash = hash_password(new_password)

    # Revoke all active sessions on password reset
    active_sessions = session.execute(
        select(UserSession).where(
            UserSession.user_id == user.id,
            UserSession.revoked_at.is_(None),
        )
    ).scalars().all()
    for sess in active_sessions:
        sess.revoked_at = now
        sess.revocation_reason = "password_reset"

    _audit(
        session,
        action="AUTH_PASSWORD_RESET_COMPLETED",
        entity_type="user",
        entity_id=str(user.id),
        actor_user_id=user.id,
        request_reference=request_reference,
    )
    session.commit()
