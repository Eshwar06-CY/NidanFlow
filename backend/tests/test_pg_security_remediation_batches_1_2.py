"""PostgreSQL integration & security tests for DEF-001, DEF-002, DEF-006, and DEF-009.

Executed strictly against disposable `nidanflow_test` as `nidanflow_app` (NOSUPERUSER, NOBYPASSRLS).
Never touches live `nidanflow`.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os
from urllib.parse import urlparse
import uuid

from fastapi.testclient import TestClient
import jwt
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, ProgrammingError
from sqlalchemy.orm import Session, sessionmaker

from config import settings
from db.repositories import CONSENT_TYPE_PURPOSES, TenantScopedRepository
from db.session import _attach_pool_reset_listener, get_db_session
from main import app
from routes import tenant_clinical as tenant_routes
from services.auth import dependencies as auth_deps
from services.auth.base import AuthenticationError, StaffRole, TenantContext
from services.auth.jwt_verifier import LocalJWTAuthVerifier, hash_opaque_token, issue_access_token
from services.auth.patient_auth import issue_patient_access_token, verify_patient_access_token
from services.auth.rls import set_rls_patient_context, set_rls_tenant_context, set_rls_user_context


def _validate_test_pg_url(raw_url: str) -> str:
    url = (raw_url or "").strip()
    if not url or not url.startswith("postgres"):
        pytest.skip("TEST_PG_DATABASE_URL is not set; PG security remediation tests require disposable DB.")
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://") and "+psycopg" not in url:
        url = "postgresql+psycopg://" + url[len("postgresql://"):]

    parsed = urlparse(url.replace("postgresql+psycopg://", "postgresql://"))
    db_name = (parsed.path or "").lstrip("/").lower()
    if not db_name or db_name == "nidanflow":
        raise RuntimeError(f"Refusing to run PG security remediation tests against '{db_name or '<empty>'}'.")
    return url


@pytest.fixture(scope="module")
def app_engine():
    url = _validate_test_pg_url(os.getenv("TEST_PG_DATABASE_URL", ""))
    eng = _attach_pool_reset_listener(
        create_engine(url, pool_size=4, max_overflow=2, pool_pre_ping=True, future=True)
    )
    with eng.connect() as conn:
        assert str(conn.execute(text("SELECT current_database()")).scalar_one()).lower() != "nidanflow"
        row = conn.execute(
            text("SELECT current_user, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
        ).first()
        assert row is not None and row[0] == "nidanflow_app"
        assert row[1] is False and row[2] is False
    try:
        yield eng
    finally:
        eng.dispose()


@pytest.fixture()
def pg_sec_env(app_engine, monkeypatch):
    monkeypatch.setattr(settings, "AUTH_JWT_SECRET", "test-secret-key-for-pg-sec-remediation-32b!")
    monkeypatch.setattr(settings, "AUTH_JWT_ISSUER", "nidanflow-test")
    monkeypatch.setattr(settings, "AUTH_JWT_AUDIENCE", "nidanflow-api-test")
    monkeypatch.setattr(settings, "AUTH_JWT_ALGORITHM", "HS256")
    monkeypatch.setattr(settings, "DATABASE_URL", _validate_test_pg_url(os.getenv("TEST_PG_DATABASE_URL", "")))

    SessionLocal = sessionmaker(
        bind=app_engine, autoflush=False, autocommit=False, expire_on_commit=False, future=True
    )
    monkeypatch.setattr(auth_deps, "get_session_factory", lambda: SessionLocal)
    monkeypatch.setattr(auth_deps, "database_configured", lambda: True)
    monkeypatch.setattr(tenant_routes, "get_session_factory", lambda: SessionLocal)

    org_id = uuid.uuid4()
    c1_id = uuid.uuid4()
    c2_id = uuid.uuid4()
    suffix = uuid.uuid4().hex[:6]

    users = {}
    sids = {}
    mems = {}
    with SessionLocal() as s:
        s.execute(
            text("INSERT INTO organizations (id, name, organization_type, status) VALUES (:id, :n, 'CLINIC_GROUP', 'ACTIVE')"),
            {"id": str(org_id), "n": f"SecRem Org {suffix}"},
        )
        for cid, cname in ((c1_id, f"SecRem C1 {suffix}"), (c2_id, f"SecRem C2 {suffix}")):
            s.execute(
                text(
                    "INSERT INTO clinics (id, organization_id, name, clinic_code, status) "
                    "VALUES (:id, :oid, :n, :cc, 'ACTIVE')"
                ),
                {"id": str(cid), "oid": str(org_id), "n": cname, "cc": f"SR-{cid.hex[:6]}"},
            )
        now = datetime.now(timezone.utc)
        for key, role, cid in (
            ("doc1", "DOCTOR", c1_id),
            ("doc2", "DOCTOR", c2_id),
            ("rec1", "RECEPTIONIST", c1_id),
            ("admin1", "CLINIC_ADMIN", c1_id),
        ):
            uid = uuid.uuid4()
            sid = uuid.uuid4()
            mid = uuid.uuid4()
            email = f"sr-{key}-{suffix}@test.local"
            s.execute(
                text(
                    "INSERT INTO users (id, email, full_name, password_hash, account_status) "
                    "VALUES (:id, :em, :fn, '$argon2id$v=19$m=65536,t=3,p=4$d$d', 'ACTIVE')"
                ),
                {"id": str(uid), "em": email, "fn": f"User {key}"},
            )
            set_rls_tenant_context(s, cid)
            s.execute(
                text(
                    "INSERT INTO clinic_memberships (id, clinic_id, user_id, role, status) "
                    "VALUES (:id, :cid, :uid, :r, 'ACTIVE')"
                ),
                {"id": str(mid), "cid": str(cid), "uid": str(uid), "r": role},
            )
            set_rls_user_context(s, uid)
            s.execute(
                text(
                    "INSERT INTO user_sessions (id, user_id, token_hash, token_family_id, expires_at) "
                    "VALUES (:id, :uid, :th, :fid, :exp)"
                ),
                {
                    "id": str(sid),
                    "uid": str(uid),
                    "th": hash_opaque_token(f"sr-ref-{sid}"),
                    "fid": str(uuid.uuid4()),
                    "exp": now + timedelta(hours=2),
                },
            )
            users[key] = (uid, email)
            sids[key] = sid
            mems[key] = mid

        # Create patients, consultations, approved & draft versions across clinics
        set_rls_tenant_context(s, c1_id)
        pat_a_ref = f"PAT-SRA-{suffix}"
        pat_a_id = s.execute(
            text(
                "SELECT public.create_or_link_clinic_patient("
                ":pid, :pref, :fn, NULL, NULL, :ph, :pl, :cpn, :cb)"
            ),
            {
                "pid": str(uuid.uuid4()),
                "pref": pat_a_ref,
                "fn": "PG Patient A",
                "ph": "+919900001111",
                "pl": "kn",
                "cpn": f"CP-SRA-{suffix}",
                "cb": str(users["doc1"][0]),
            },
        ).scalar_one()

        cons_a_app = uuid.uuid4()
        cons_a_draft = uuid.uuid4()
        for cid_val, st in ((cons_a_app, "IN_REVIEW"), (cons_a_draft, "DRAFT")):
            s.execute(
                text(
                    "INSERT INTO consultations (id, clinic_id, patient_id, primary_doctor_user_id, "
                    "consultation_status, consultation_type) VALUES (:id, :cid, :pid, :uid, :st, 'AMBIENT_RECORDED')"
                ),
                {"id": str(cid_val), "cid": str(c1_id), "pid": str(pat_a_id), "uid": str(users["doc1"][0]), "st": st},
            )
        ver_a = uuid.uuid4()
        ver_draft = uuid.uuid4()
        s.execute(
            text(
                "INSERT INTO clinical_record_versions (id, clinic_id, consultation_id, version_number, "
                "record_status, chief_complaint, clinical_assessment, patient_summary_json, "
                "prescription_intent, speaker_mapping_confirmed) "
                "VALUES (:id, :cid, :cons, 1, 'DRAFT', 'Acidity', 'Mild gastritis', "
                "CAST(:ps AS jsonb), 'PRESCRIBED', true)"
            ),
            {
                "id": str(ver_a),
                "cid": str(c1_id),
                "cons": str(cons_a_app),
                "ps": '{"language":"en","localized_text":"Take Pantoprazole 40mg.","english_text":"Take Pantoprazole 40mg."}',
            },
        )
        s.execute(
            text(
                "INSERT INTO clinical_record_versions (id, clinic_id, consultation_id, version_number, "
                "record_status, chief_complaint, prescription_intent) "
                "VALUES (:id, :cid, :cons, 1, 'DRAFT', 'Hidden Draft', 'NOT_YET_DOCUMENTED')"
            ),
            {"id": str(ver_draft), "cid": str(c1_id), "cons": str(cons_a_draft)},
        )
        ctx_d1 = TenantContext(
            user_id=users["doc1"][0],
            organization_id=org_id,
            clinic_id=c1_id,
            role=StaffRole.DOCTOR,
            membership_id=mems["doc1"],
        )
        TenantScopedRepository.approve_clinical_record_version(s, ctx_d1, cons_a_app, ver_a)
        s.execute(
            text(
                "INSERT INTO patient_reminders (id, clinic_id, patient_id, consultation_id, "
                "clinical_record_version_id, reminder_type, channel, title, schedule_text, "
                "timezone, status, provider_configured, idempotency_key) "
                "VALUES (:id, :cid, :pid, :cons, :ver, 'MEDICATION', 'PWA_PUSH', "
                "'Pantoprazole 40mg', 'Once daily', 'Asia/Kolkata', 'SCHEDULED', false, :ik)"
            ),
            {
                "id": str(uuid.uuid4()),
                "cid": str(c1_id),
                "pid": str(pat_a_id),
                "cons": str(cons_a_app),
                "ver": str(ver_a),
                "ik": f"pg-rem-a-{suffix}",
            },
        )

        # Clinic 2 Patient B (cross-clinic & cross-patient)
        set_rls_tenant_context(s, c2_id)
        pat_b_ref = f"PAT-SRB-{suffix}"
        pat_b_id = s.execute(
            text(
                "SELECT public.create_or_link_clinic_patient("
                ":pid, :pref, :fn, NULL, NULL, :ph, :pl, :cpn, :cb)"
            ),
            {
                "pid": str(uuid.uuid4()),
                "pref": pat_b_ref,
                "fn": "PG Patient B",
                "ph": "+919900002222",
                "pl": "hi",
                "cpn": f"CP-SRB-{suffix}",
                "cb": str(users["doc2"][0]),
            },
        ).scalar_one()
        cons_b = uuid.uuid4()
        ver_b = uuid.uuid4()
        s.execute(
            text(
                "INSERT INTO consultations (id, clinic_id, patient_id, primary_doctor_user_id, "
                "consultation_status, consultation_type) VALUES (:id, :cid, :pid, :uid, 'IN_REVIEW', 'AMBIENT_RECORDED')"
            ),
            {"id": str(cons_b), "cid": str(c2_id), "pid": str(pat_b_id), "uid": str(users["doc2"][0])},
        )
        s.execute(
            text(
                "INSERT INTO clinical_record_versions (id, clinic_id, consultation_id, version_number, "
                "record_status, chief_complaint, prescription_intent) "
                "VALUES (:id, :cid, :cons, 1, 'DRAFT', 'Patient B Private', 'NO_MEDICATION_PRESCRIBED')"
            ),
            {"id": str(ver_b), "cid": str(c2_id), "cons": str(cons_b)},
        )
        ctx_d2 = TenantContext(
            user_id=users["doc2"][0],
            organization_id=org_id,
            clinic_id=c2_id,
            role=StaffRole.DOCTOR,
            membership_id=mems["doc2"],
        )
        TenantScopedRepository.approve_clinical_record_version(s, ctx_d2, cons_b, ver_b)
        s.execute(
            text(
                "INSERT INTO patient_reminders (id, clinic_id, patient_id, consultation_id, "
                "clinical_record_version_id, reminder_type, channel, title, schedule_text, "
                "timezone, status, provider_configured, idempotency_key) "
                "VALUES (:id, :cid, :pid, :cons, :ver, 'FOLLOW_UP', 'PWA_PUSH', "
                "'Clinic B Follow-up', 'Next week', 'Asia/Kolkata', 'SCHEDULED', false, :ik)"
            ),
            {
                "id": str(uuid.uuid4()),
                "cid": str(c2_id),
                "pid": str(pat_b_id),
                "cons": str(cons_b),
                "ver": str(ver_b),
                "ik": f"pg-rem-b-{suffix}",
            },
        )
        s.commit()

    def _staff_headers(key: str, clinic_id: uuid.UUID | None = None) -> dict[str, str]:
        uid, email = users[key]
        tok = issue_access_token(user_id=uid, session_id=sids[key], email=email)
        return {
            "Authorization": f"Bearer {tok}",
            "X-Clinic-Id": str(clinic_id or (c2_id if key == "doc2" else c1_id)),
        }

    def _override_db():
        with SessionLocal() as db:
            yield db

    app.dependency_overrides[get_db_session] = _override_db
    try:
        with TestClient(app) as client:
            yield {
                "client": client,
                "SessionLocal": SessionLocal,
                "suffix": suffix,
                "c1_id": c1_id,
                "c2_id": c2_id,
                "pat_a_id": pat_a_id,
                "pat_a_ref": pat_a_ref,
                "pat_b_id": pat_b_id,
                "pat_b_ref": pat_b_ref,
                "cons_a_app": cons_a_app,
                "ver_a": ver_a,
                "cons_b": cons_b,
                "staff_headers": _staff_headers,
            }
    finally:
        app.dependency_overrides.pop(get_db_session, None)


def test_def_001_and_002_patient_portal_rls_and_db_security_as_nidanflow_app(pg_sec_env):
    client = pg_sec_env["client"]
    SessionLocal = pg_sec_env["SessionLocal"]
    suffix = pg_sec_env["suffix"]

    # DEF-002: Verify RLS + FORCE RLS on patient_accounts and patient_reminders
    with SessionLocal() as s:
        rls_rows = s.execute(
            text(
                "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity "
                "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' AND c.relname IN ('patient_accounts', 'patient_reminders') "
                "ORDER BY c.relname"
            )
        ).all()
        assert len(rls_rows) == 2
        for name, rls_on, force_on in rls_rows:
            assert rls_on is True, f"RLS not enabled on {name}"
            assert force_on is True, f"FORCE RLS not enabled on {name}"

        # DEF-002: Direct SELECT password_hash from patient_accounts must be DENIED to nidanflow_app
        with pytest.raises((ProgrammingError, DBAPIError)):
            s.execute(text("SELECT password_hash FROM public.patient_accounts LIMIT 1")).all()
        s.rollback()

        # DEF-002: Direct INSERT into patient_accounts must be DENIED to nidanflow_app
        with pytest.raises((ProgrammingError, DBAPIError)):
            s.execute(
                text(
                    "INSERT INTO public.patient_accounts (id, patient_id, email, password_hash, status) "
                    "VALUES (:id, :pid, :em, 'x', 'ACTIVE')"
                ),
                {"id": str(uuid.uuid4()), "pid": str(pg_sec_env["pat_a_id"]), "em": f"bad-{suffix}@test.local"},
            )
        s.rollback()

        # DEF-002: Unscoped SELECT on patient_reminders returns 0 rows (fail-closed)
        assert s.execute(text("SELECT COUNT(*) FROM public.patient_reminders")).scalar_one() == 0

        # DEF-001: Calling approved consultation RPC without matching app.current_patient_id fails closed
        with pytest.raises(DBAPIError):
            s.execute(
                text("SELECT * FROM public.patient_portal_list_approved_consultations(:pid)"),
                {"pid": str(pg_sec_env["pat_a_id"])},
            ).all()
        s.rollback()

    # AUD-001: Issue single-use activation token via authenticated clinic endpoint
    h_doc = pg_sec_env["staff_headers"]("doc1")
    h_doc2 = pg_sec_env["staff_headers"]("doc2")
    tok_resp_a = client.post(
        f"/api/v2/clinics/current/patients/{pg_sec_env['pat_a_id']}/activation-token",
        headers=h_doc,
        json={"ttl_hours": 24},
    )
    assert tok_resp_a.status_code == 201, tok_resp_a.text
    act_tok_a = tok_resp_a.json()["activation_token"]

    # Clinic B cannot issue activation token for Clinic A patient
    assert (
        client.post(
            f"/api/v2/clinics/current/patients/{pg_sec_env['pat_a_id']}/activation-token",
            headers=h_doc2,
            json={"ttl_hours": 24},
        ).status_code
        == 404
    )

    # Registration without valid token / wrong patient / unknown ref all return generic 400 (no enumeration)
    em_a = f"pg-pat-a-{suffix}@test.local"
    assert (
        client.post(
            "/api/v2/patient/auth/register",
            json={"patient_reference": pg_sec_env["pat_a_ref"], "email": em_a, "password": "SafePassword123!"},
        ).status_code
        == 422
    )
    bad_tok = client.post(
        "/api/v2/patient/auth/register",
        json={
            "patient_reference": pg_sec_env["pat_a_ref"],
            "activation_token": "invalid-token-value-1234567890",
            "email": em_a,
            "password": "SafePassword123!",
        },
    )
    assert bad_tok.status_code == 400
    assert bad_tok.json()["detail"] == "Invalid or expired activation credentials."

    wrong_pat = client.post(
        "/api/v2/patient/auth/register",
        json={
            "patient_reference": pg_sec_env["pat_b_ref"],
            "activation_token": act_tok_a,
            "email": f"wrong-{suffix}@test.local",
            "password": "SafePassword123!",
        },
    )
    assert wrong_pat.status_code == 400
    assert wrong_pat.json()["detail"] == "Invalid or expired activation credentials."

    # DEF-001 + AUD-001: Register Patient A via API with valid activation token
    reg_a = client.post(
        "/api/v2/patient/auth/register",
        json={
            "patient_reference": pg_sec_env["pat_a_ref"],
            "activation_token": act_tok_a,
            "email": em_a,
            "password": "SafePassword123!",
        },
    )
    assert reg_a.status_code == 201, reg_a.text

    # Reused activation token rejected with generic 400
    reused = client.post(
        "/api/v2/patient/auth/register",
        json={
            "patient_reference": pg_sec_env["pat_a_ref"],
            "activation_token": act_tok_a,
            "email": f"reuse-{suffix}@test.local",
            "password": "SafePassword123!",
        },
    )
    assert reused.status_code == 400
    assert reused.json()["detail"] == "Invalid or expired activation credentials."

    # Expired activation token rejected with generic 400
    tok_resp_b = client.post(
        f"/api/v2/clinics/current/patients/{pg_sec_env['pat_b_id']}/activation-token",
        headers=h_doc2,
        json={"ttl_hours": 1},
    )
    assert tok_resp_b.status_code == 201
    act_tok_b = tok_resp_b.json()["activation_token"]
    with SessionLocal() as s:
        set_rls_tenant_context(s, pg_sec_env["c2_id"])
        s.execute(
            text(
                "UPDATE public.patient_activation_tokens "
                "SET expires_at = now() - interval '10 minutes' "
                "WHERE patient_id = :pid"
            ),
            {"pid": str(pg_sec_env["pat_b_id"])},
        )
        s.commit()
    exp_resp = client.post(
        "/api/v2/patient/auth/register",
        json={
            "patient_reference": pg_sec_env["pat_b_ref"],
            "activation_token": act_tok_b,
            "email": f"exp-{suffix}@test.local",
            "password": "SafePassword123!",
        },
    )
    assert exp_resp.status_code == 400
    assert exp_resp.json()["detail"] == "Invalid or expired activation credentials."

    # Duplicate registration with a fresh token blocked (409 generic)
    tok_resp_a2 = client.post(
        f"/api/v2/clinics/current/patients/{pg_sec_env['pat_a_id']}/activation-token",
        headers=h_doc,
        json={"ttl_hours": 24},
    )
    assert tok_resp_a2.status_code == 201
    dup = client.post(
        "/api/v2/patient/auth/register",
        json={
            "patient_reference": pg_sec_env["pat_a_ref"],
            "activation_token": tok_resp_a2.json()["activation_token"],
            "email": em_a,
            "password": "SafePassword123!",
        },
    )
    assert dup.status_code == 409

    # Login Patient A
    login_a = client.post("/api/v2/patient/auth/login", json={"email": em_a, "password": "SafePassword123!"})
    assert login_a.status_code == 200, login_a.text
    h_pat_a = {"Authorization": f"Bearer {login_a.json()['access_token']}"}

    # Patient A sees ONLY Patient A's approved consultation (never draft, never Patient B!)
    visits_a = client.get("/api/v2/patient/consultations", headers=h_pat_a)
    assert visits_a.status_code == 200, visits_a.text
    items_a = visits_a.json()["items"]
    assert len(items_a) == 1
    assert items_a[0]["consultation_id"] == str(pg_sec_env["cons_a_app"])
    assert items_a[0]["chief_complaint"] == "Acidity"

    # Patient A sees ONLY Patient A's reminders (never Clinic B / Patient B!)
    rems_a = client.get("/api/v2/patient/reminders", headers=h_pat_a)
    assert rems_a.status_code == 200, rems_a.text
    rem_titles = [r["title"] for r in rems_a.json()["items"]]
    assert rem_titles == ["Pantoprazole 40mg"]

    # Cross-patient RPC check: Patient A context cannot fetch Patient B's consultations
    with SessionLocal() as s:
        set_rls_patient_context(s, pg_sec_env["pat_a_id"])
        with pytest.raises(DBAPIError):
            s.execute(
                text("SELECT * FROM public.patient_portal_list_approved_consultations(:pid)"),
                {"pid": str(pg_sec_env["pat_b_id"])},
            ).all()
        s.rollback()


def test_aud_001_002_003_004_security_remediation(pg_sec_env):
    """Verify AUD-001 (RPC bypass), AUD-002 (cross-clinic link), AUD-003 (pool reset), AUD-004 (search_path)."""
    from sqlalchemy import create_engine
    from db.session import _attach_pool_reset_listener

    SessionLocal = pg_sec_env["SessionLocal"]
    c1_id = pg_sec_env["c1_id"]
    c2_id = pg_sec_env["c2_id"]
    pat_a_id = pg_sec_env["pat_a_id"]
    pat_a_ref = pg_sec_env["pat_a_ref"]
    suffix = pg_sec_env["suffix"]

    with SessionLocal() as s:
        # AUD-001: Insecure 3-arg patient_auth_register_account overload must NOT exist
        with pytest.raises(DBAPIError):
            s.execute(
                text("SELECT * FROM public.patient_auth_register_account(:r, :e, 'fake')"),
                {"r": pat_a_ref, "e": f"bypass-{suffix}@evil.test"},
            ).all()
        s.rollback()

        # AUD-001: Direct 4-arg RPC with wrong hash returns 0 rows
        row = s.execute(
            text("SELECT * FROM public.patient_auth_register_account(:r, :h, :e, 'fake')"),
            {"r": pat_a_ref, "h": "0" * 64, "e": f"bypass2-{suffix}@evil.test"},
        ).first()
        assert row is None
        s.rollback()

        # AUD-002: Clinic B CANNOT silently link Clinic A's patient UUID
        set_rls_tenant_context(s, c2_id)
        with pytest.raises(DBAPIError):
            s.execute(
                text(
                    "SELECT public.create_or_link_clinic_patient("
                    ":pid, 'ignored', 'Ignored', NULL, NULL, NULL, 'en', :cp, NULL)"
                ),
                {"pid": str(pat_a_id), "cp": f"HIJACK-{suffix}"},
            ).scalar_one()
        s.rollback()

        # Verify Clinic B still cannot read Clinic A's patient PII
        set_rls_tenant_context(s, c2_id)
        assert (
            s.execute(text("SELECT id FROM public.patients WHERE id = :pid"), {"pid": str(pat_a_id)}).first()
            is None
        )
        s.rollback()

        # AUD-002: Same-clinic linking (Clinic A) remains idempotent
        set_rls_tenant_context(s, c1_id)
        linked = s.execute(
            text(
                "SELECT public.create_or_link_clinic_patient("
                ":pid, :ref, 'PG Patient A', NULL, NULL, '+919900001111', 'kn', :cp, NULL)"
            ),
            {"pid": str(pat_a_id), "ref": pat_a_ref, "cp": f"CP-IDEM-{suffix}"},
        ).scalar_one()
        assert linked == pat_a_id
        s.rollback()

        # AUD-004: public.current_patient_uuid() has explicit search_path
        cfg = s.execute(
            text(
                "SELECT proconfig FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                "WHERE n.nspname = 'public' AND p.proname = 'current_patient_uuid'"
            )
        ).scalar_one()
        assert cfg is not None and any("search_path=pg_catalog, public" in c for c in cfg)

    # AUD-003: Connection pool checkout reset listener clears app.current_patient_id
    test_url = _validate_test_pg_url(os.getenv("TEST_PG_DATABASE_URL", ""))
    pool_engine = _attach_pool_reset_listener(
        create_engine(test_url, pool_size=1, max_overflow=0, future=True)
    )
    try:
        with pool_engine.connect() as conn:
            conn.execute(
                text("SELECT pg_catalog.set_config('app.current_patient_id', :pid, false)"),
                {"pid": str(pat_a_id)},
            )
            conn.commit()
        # Next checkout must clear session-level app.current_patient_id
        with pool_engine.connect() as conn:
            leaked = conn.execute(
                text("SELECT NULLIF(current_setting('app.current_patient_id', true), '')")
            ).scalar_one_or_none()
            assert leaked is None
    finally:
        pool_engine.dispose()


def test_def_006_receptionist_restricted_and_admin_preserved(pg_sec_env):
    client = pg_sec_env["client"]
    h_rec = pg_sec_env["staff_headers"]("rec1")
    h_admin = pg_sec_env["staff_headers"]("admin1")
    h_doc = pg_sec_env["staff_headers"]("doc1")
    cons_id = pg_sec_env["cons_a_app"]
    ver_id = pg_sec_env["ver_a"]

    # RECEPTIONIST retains walk-in patient registration
    reg_p = client.post(
        "/api/v2/clinics/current/patients",
        headers=h_rec,
        json={"full_name": "Rec Walk-in", "preferred_language": "en"},
    )
    assert reg_p.status_code in (200, 201), reg_p.text

    # RECEPTIONIST denied clinical operations (403)
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/speaker-mapping",
        headers=h_rec,
        json={
            "consent_token": "tok",
            "clinician_confirmed": True,
            "mappings": [{"speaker_id": "Speaker 00", "assigned_role": "DOCTOR"}],
        },
    ).status_code == 403
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/patient-explanation",
        headers=h_rec,
        json={"clinical_record_version_id": str(ver_id), "consent_token": "tok", "language": "kn"},
    ).status_code == 403
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/synthesize",
        headers=h_rec,
        json={"clinical_record_version_id": str(ver_id), "consent_token": "tok", "text": "hi", "language_code": "en-IN"},
    ).status_code == 403
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/communications",
        headers=h_rec,
        json={
            "clinical_record_version_id": str(ver_id),
            "consent_token": "tok",
            "communication_channel": "WHATSAPP",
            "language_code": "en",
            "recipient_type": "PATIENT",
        },
    ).status_code == 403
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/reminders",
        headers=h_rec,
        json={
            "clinical_record_version_id": str(ver_id),
            "reminder_type": "FOLLOW_UP",
            "channel": "PWA_PUSH",
            "title": "Follow-up",
            "schedule_text": "Next week",
            "idempotency_key": "rec-blocked-1",
        },
    ).status_code == 403
    assert client.post(
        f"/api/v2/clinics/current/reminders/{uuid.uuid4()}/cancel",
        headers=h_rec,
    ).status_code == 403
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/approve",
        headers=h_rec,
        json={"clinical_record_version_id": str(ver_id), "content_hash": "a" * 64},
    ).status_code == 403

    # CLINIC_ADMIN retains PATIENT_WRITE but cannot approve
    reg_adm = client.post(
        "/api/v2/clinics/current/patients",
        headers=h_admin,
        json={"full_name": "Admin Walk-in", "preferred_language": "kn"},
    )
    assert reg_adm.status_code in (200, 201), reg_adm.text
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/approve",
        headers=h_admin,
        json={"clinical_record_version_id": str(ver_id), "content_hash": "a" * 64},
    ).status_code == 403

    # DOCTOR retains reminder creation
    rem_doc = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/reminders",
        headers=h_doc,
        json={
            "clinical_record_version_id": str(ver_id),
            "reminder_type": "FOLLOW_UP",
            "channel": "PWA_PUSH",
            "title": "Doctor Follow-up",
            "schedule_text": "In 5 days",
            "idempotency_key": f"doc-ok-{pg_sec_env['suffix']}",
        },
    )
    assert rem_doc.status_code == 200, rem_doc.text


def test_def_009_jwt_consistency_and_token_boundaries(pg_sec_env, monkeypatch):
    client = pg_sec_env["client"]
    h_doc = pg_sec_env["staff_headers"]("doc1")

    pat_tok = issue_patient_access_token(
        account_id=uuid.uuid4(),
        patient_id=pg_sec_env["pat_a_id"],
        email="pat@test.local",
    )
    # 1. Patient token explicitly rejected by staff LocalJWTAuthVerifier
    with pytest.raises(AuthenticationError):
        LocalJWTAuthVerifier().decode_claims(pat_tok)

    # 2. Patient token rejected on staff API endpoint
    assert client.get(
        "/api/v2/clinics/current/consultations",
        headers={"Authorization": f"Bearer {pat_tok}", "X-Clinic-Id": str(pg_sec_env["c1_id"])},
    ).status_code == 401

    # 3. Staff token rejected on patient API endpoint (401/403)
    assert client.get("/api/v2/patient/me", headers=h_doc).status_code in (401, 403)

    # 4. Short signing secret (< 32 chars) rejected by patient auth
    monkeypatch.setattr(settings, "AUTH_JWT_SECRET", "too-short-secret-20")
    with pytest.raises(Exception) as exc_info:
        verify_patient_access_token(pat_tok)
    assert getattr(exc_info.value, "status_code", None) == 503

    # 5. Wrong issuer rejected
    monkeypatch.setattr(settings, "AUTH_JWT_SECRET", "test-secret-key-for-pg-sec-remediation-32b!")
    bad_iss_tok = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "pid": str(pg_sec_env["pat_a_id"]),
            "email": "p@test.local",
            "typ": "patient_access",
            "iss": "wrong-issuer",
            "aud": settings.AUTH_JWT_AUDIENCE,
            "iat": int(datetime.now(timezone.utc).timestamp()),
            "exp": int((datetime.now(timezone.utc) + timedelta(minutes=10)).timestamp()),
        },
        settings.AUTH_JWT_SECRET,
        algorithm=settings.AUTH_JWT_ALGORITHM,
    )
    with pytest.raises(Exception) as exc_info2:
        verify_patient_access_token(bad_iss_tok)
    assert getattr(exc_info2.value, "status_code", None) == 401
