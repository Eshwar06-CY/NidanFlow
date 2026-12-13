"""Comprehensive WP-03B security tests for passwords, JWTs, refresh rotation, RBAC, and reset."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from config import settings
from db.models import (
    AuditEvent,
    Base,
    Clinic,
    ClinicMembership,
    Organization,
    PasswordResetToken,
    User,
    UserSession,
)
from db.session import get_db_session
from main import app
from services.auth.base import AuthenticationError, StaffRole
from services.auth.jwt_verifier import LocalJWTAuthVerifier, hash_opaque_token, issue_access_token
from services.auth.passwords import hash_password, verify_password
from services.auth.session_service import (
    PasswordResetDeliveryProvider,
    initiate_password_reset,
)

TEST_SECRET = "wp03b_test_signing_secret_at_least_32_chars_long!"


def _build_sqlite_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


@pytest.fixture
def auth_client(monkeypatch):
    engine, factory = _build_sqlite_factory()
    monkeypatch.setattr(settings, "AUTH_JWT_SECRET", TEST_SECRET)
    monkeypatch.setattr("services.auth.dependencies.database_configured", lambda: True)
    monkeypatch.setattr("services.auth.dependencies.get_session_factory", lambda: factory)
    monkeypatch.setattr("services.auth.context.set_rls_tenant_context", lambda s, cid: None)

    def _override_db():
        s = factory()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db_session] = _override_db
    try:
        yield TestClient(app), factory
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


# ── 1. Password Security ────────────────────────────────────────────────────


def test_argon2id_hash_and_verification():
    pw = "ClinicalSafePassword#2026"
    h = hash_password(pw)
    assert h.startswith("$argon2id$")
    assert verify_password(pw, h) is True
    assert verify_password("WrongPassword#2026", h) is False
    assert verify_password("", h) is False
    assert verify_password(pw, "not-a-valid-hash") is False
    assert verify_password(pw, "$2b$12$legacybcryptunsupported") is False
    assert verify_password(pw, None) is False

    with pytest.raises(ValueError):
        hash_password("short")


# ── 2. Access Tokens & Fail-Closed Secret ───────────────────────────────────


def test_access_token_validation_and_fail_closed(monkeypatch):
    uid = uuid.uuid4()
    sid = uuid.uuid4()

    # Fail closed when secret is missing
    monkeypatch.setattr(settings, "AUTH_JWT_SECRET", "")
    with pytest.raises(AuthenticationError):
        issue_access_token(user_id=uid, email="doc@clinic.in", session_id=sid)
    with pytest.raises(AuthenticationError):
        LocalJWTAuthVerifier().verify_token("any.token.here")

    monkeypatch.setattr(settings, "AUTH_JWT_SECRET", TEST_SECRET)
    tok = issue_access_token(user_id=uid, email="doc@clinic.in", session_id=sid, ttl_seconds=900)
    ident = LocalJWTAuthVerifier().verify_token(tok)
    assert ident.subject == str(uid)
    assert ident.email == "doc@clinic.in"

    # Expired token rejected
    expired_tok = issue_access_token(user_id=uid, email="doc@clinic.in", session_id=sid, ttl_seconds=-10)
    with pytest.raises(AuthenticationError):
        LocalJWTAuthVerifier().verify_token(expired_tok)

    # Invalid signature rejected
    with pytest.raises(AuthenticationError):
        LocalJWTAuthVerifier(secret="different_secret_also_at_least_32_characters!").verify_token(tok)

    # Malformed token rejected
    with pytest.raises(AuthenticationError):
        LocalJWTAuthVerifier().verify_token("not.a.jwt")


# ── 3. Registration, Login, Session Validation & Refresh Rotation ───────────


def test_register_login_me_refresh_rotation_reuse_detection_and_logout(auth_client):
    client, factory = auth_client

    # Invalid registration (terms not accepted)
    r_terms = client.post(
        "/api/v1/auth/register",
        json={
            "clinic_name": "Indiranagar Clinic",
            "admin_name": "Dr. Kavya",
            "email": "kavya@clinic.in",
            "phone": "+919800000001",
            "password": "ValidPassword123!",
            "terms_accepted": False,
        },
    )
    assert r_terms.status_code == 400

    # Valid registration
    r_reg = client.post(
        "/api/v1/auth/register",
        json={
            "clinic_name": "Indiranagar Clinic",
            "admin_name": "Dr. Kavya",
            "email": "kavya@clinic.in",
            "phone": "+919800000001",
            "password": "ValidPassword123!",
            "terms_accepted": True,
        },
    )
    assert r_reg.status_code == 201
    clinic_id = r_reg.json()["clinic_id"]

    # Duplicate registration rejected with generic anti-enumeration message
    r_dup = client.post(
        "/api/v1/auth/register",
        json={
            "clinic_name": "Another Clinic",
            "admin_name": "Other",
            "email": "kavya@clinic.in",
            "phone": "+919800000002",
            "password": "ValidPassword123!",
            "terms_accepted": True,
        },
    )
    assert r_dup.status_code == 409

    # Wrong password -> 401
    r_bad_pw = client.post(
        "/api/v1/auth/login",
        json={"email": "kavya@clinic.in", "password": "WrongPassword123!"},
    )
    assert r_bad_pw.status_code == 401

    # Valid login -> 200 + HttpOnly cookie + access token
    r_login = client.post(
        "/api/v1/auth/login",
        json={"email": "kavya@clinic.in", "password": "ValidPassword123!"},
    )
    assert r_login.status_code == 200
    login_data = r_login.json()
    access_1 = login_data["access_token"]
    refresh_1 = login_data["refresh_token"]
    assert "nf_refresh_token" in r_login.cookies

    # /me with Bearer + X-Clinic-Id returns verified role & permissions
    r_me = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {access_1}", "X-Clinic-Id": clinic_id},
    )
    assert r_me.status_code == 200
    assert r_me.json()["active_role"] == "CLINIC_ADMIN"
    assert "CLINIC_ADMINISTER" in r_me.json()["permissions"]

    # Cookie-based refresh without X-Requested-With CSRF header -> 403
    r_csrf = client.post("/api/v1/auth/refresh")
    assert r_csrf.status_code == 403

    # Valid refresh rotation
    r_ref = client.post(
        "/api/v1/auth/refresh",
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert r_ref.status_code == 200
    access_2 = r_ref.json()["access_token"]
    refresh_2 = r_ref.json()["refresh_token"]
    assert refresh_2 != refresh_1

    # Previous access token (bound to rotated session_id) is now revoked -> 401
    r_old_access = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {access_1}"},
    )
    assert r_old_access.status_code == 401

    # Replaying refresh_1 triggers reuse detection and revokes the entire session family!
    r_reuse = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": refresh_1},
    )
    assert r_reuse.status_code == 401
    assert "reuse detected" in r_reuse.json()["detail"].lower()

    # Subsequent refresh with refresh_2 is also rejected because family was revoked
    r_after_reuse = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": refresh_2},
    )
    assert r_after_reuse.status_code == 401

    # Re-login and verify logout invalidates access & refresh tokens
    r_login_2 = client.post(
        "/api/v1/auth/login",
        json={"email": "kavya@clinic.in", "password": "ValidPassword123!"},
    )
    access_3 = r_login_2.json()["access_token"]
    refresh_3 = r_login_2.json()["refresh_token"]
    r_out = client.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {access_3}", "X-Requested-With": "XMLHttpRequest"},
    )
    assert r_out.status_code == 200
    assert r_out.json()["revoked"] is True

    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {access_3}"}).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_3}).status_code == 401


# ── 4. Tenant Isolation & Tampered X-Clinic-Id ──────────────────────────────


def test_cross_clinic_and_disabled_user_or_membership_rejected(auth_client):
    client, factory = auth_client
    with factory() as s:
        org = Organization(id=uuid.uuid4(), name="Org", organization_type="CLINIC_GROUP", status="ACTIVE")
        c1 = Clinic(id=uuid.uuid4(), organization_id=org.id, name="C1", clinic_code="C1", status="ACTIVE")
        c2 = Clinic(id=uuid.uuid4(), organization_id=org.id, name="C2", clinic_code="C2", status="ACTIVE")
        u = User(
            id=uuid.uuid4(),
            email="doc1@clinic.in",
            full_name="Dr One",
            password_hash=hash_password("DoctorPass#2026!"),
            account_status="ACTIVE",
        )
        s.add_all([org, c1, c2, u])
        s.flush()
        s.add(ClinicMembership(clinic_id=c1.id, user_id=u.id, role=StaffRole.DOCTOR.value, status="ACTIVE"))
        s.commit()
        c1_id, c2_id, u_id = str(c1.id), str(c2.id), u.id

    tok = client.post(
        "/api/v1/auth/login",
        json={"email": "doc1@clinic.in", "password": "DoctorPass#2026!"},
    ).json()["access_token"]

    # Authorized clinic -> 200
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}", "X-Clinic-Id": c1_id}).status_code == 200
    # Tampered / non-member X-Clinic-Id -> 403
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}", "X-Clinic-Id": c2_id}).status_code == 403

    # Disabled user -> 401
    with factory() as s:
        usr = s.execute(select(User).where(User.id == u_id)).scalar_one()
        usr.account_status = "DISABLED"
        s.commit()
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}", "X-Clinic-Id": c1_id}).status_code == 401


# ── 5. Password Reset Flow ──────────────────────────────────────────────────


def test_password_reset_flow_and_session_revocation(auth_client):
    client, factory = auth_client
    client.post(
        "/api/v1/auth/register",
        json={
            "clinic_name": "Reset Clinic",
            "admin_name": "Dr. Reset",
            "email": "reset@clinic.in",
            "phone": "+919800000009",
            "password": "OldPassword#2026!",
            "terms_accepted": True,
        },
    )
    login_res = client.post(
        "/api/v1/auth/login",
        json={"email": "reset@clinic.in", "password": "OldPassword#2026!"},
    ).json()
    active_access = login_res["access_token"]

    # Unknown account returns generic 202 (anti-enumeration)
    r_unk = client.post("/api/v1/auth/forgot-password", json={"email": "nobody@clinic.in"})
    assert r_unk.status_code == 202

    # Capture raw token via delivery provider abstraction
    captured = {}

    class _CaptureProvider(PasswordResetDeliveryProvider):
        def send_reset_token(self, email: str, raw_token: str) -> bool:
            captured["token"] = raw_token
            return True

    with factory() as s:
        assert initiate_password_reset(s, email="reset@clinic.in", delivery_provider=_CaptureProvider()) is True

    raw_reset = captured["token"]
    # Verify raw token is NOT stored in DB (only SHA-256 hash)
    with factory() as s:
        row = s.execute(select(PasswordResetToken)).scalar_one()
        assert row.token_hash == hash_opaque_token(raw_reset)
        assert row.token_hash != raw_reset

    # Successful password reset revokes active sessions
    r_reset = client.post(
        "/api/v1/auth/reset-password",
        json={"token": raw_reset, "new_password": "NewStrongPassword#2026!"},
    )
    assert r_reset.status_code == 200

    # Prior access token is now rejected
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {active_access}"}).status_code == 401
    # Reusing reset token fails
    assert client.post(
        "/api/v1/auth/reset-password",
        json={"token": raw_reset, "new_password": "AnotherPassword#2026!"},
    ).status_code == 400
    # New password works
    assert client.post(
        "/api/v1/auth/login",
        json={"email": "reset@clinic.in", "password": "NewStrongPassword#2026!"},
    ).status_code == 200
