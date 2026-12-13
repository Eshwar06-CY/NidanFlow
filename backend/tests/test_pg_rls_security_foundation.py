"""WP-03C.2 Stage 2: PostgreSQL RLS, privilege, RPC, and connection-pool security tests.

Executed against real PostgreSQL using the least-privilege `nidanflow_app` role
(NOSUPERUSER, NOBYPASSRLS) and separate connections per actor/clinic.
"""
from __future__ import annotations

import os
import subprocess
import sys
from urllib.parse import urlparse
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DataError, ProgrammingError
from sqlalchemy.orm import Session

from db.session import _attach_pool_reset_listener
from services.auth.jwt_verifier import hash_opaque_token
from services.auth.rls import (
    get_rls_tenant_context,
    get_rls_user_context,
    set_rls_tenant_context,
    set_rls_user_context,
)


def _validate_test_pg_url(raw_url: str) -> str:
    url = (raw_url or "").strip()
    if not url or not url.startswith("postgres"):
        pytest.skip(
            "TEST_PG_DATABASE_URL is not set; PostgreSQL security tests never fall back to DATABASE_URL."
        )
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://") and "+psycopg" not in url:
        url = "postgresql+psycopg://" + url[len("postgresql://"):]

    parsed = urlparse(url.replace("postgresql+psycopg://", "postgresql://"))
    db_name = (parsed.path or "").lstrip("/").lower()
    if not db_name or db_name == "nidanflow":
        raise RuntimeError(
            f"Refusing to run PostgreSQL security tests against live database '{db_name or '<empty>'}'. "
            "Set TEST_PG_DATABASE_URL to a dedicated disposable database (e.g. nidanflow_test)."
        )
    return url


def _get_app_pg_url_or_skip() -> str:
    return _validate_test_pg_url(os.getenv("TEST_PG_DATABASE_URL", ""))


@pytest.fixture(scope="module")
def app_engine():
    url = _get_app_pg_url_or_skip()
    eng = _attach_pool_reset_listener(
        create_engine(url, pool_size=1, max_overflow=0, pool_pre_ping=True, future=True)
    )
    with eng.connect() as conn:
        db_name = conn.execute(text("SELECT current_database()")).scalar_one()
        if str(db_name).lower() == "nidanflow":
            raise RuntimeError("Refusing to execute PostgreSQL security tests on live 'nidanflow' database.")
        row = conn.execute(
            text("SELECT current_user, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
        ).first()
        assert row is not None
        assert row[0] == "nidanflow_app", f"Expected nidanflow_app runtime role, got {row[0]}"
        assert row[1] is False and row[2] is False, "Runtime role must be NOSUPERUSER NOBYPASSRLS"
    try:
        yield eng
    finally:
        eng.dispose()


@pytest.fixture(scope="module")
def seeded_two_clinics(app_engine):
    """Seed two isolated clinics, users, patients, consultations, consent & audit rows."""
    org_id = uuid.uuid4()
    c1_id = uuid.uuid4()
    c2_id = uuid.uuid4()
    u1_id = uuid.uuid4()
    u2_id = uuid.uuid4()
    p1_id = uuid.uuid4()
    p2_id = uuid.uuid4()
    cons1_id = uuid.uuid4()
    cons2_id = uuid.uuid4()
    u1_email = f"rls-u1-{uuid.uuid4().hex[:8]}@test.local"
    u2_email = f"rls-u2-{uuid.uuid4().hex[:8]}@test.local"

    with Session(app_engine) as s:
        s.execute(
            text("INSERT INTO organizations (id, name, organization_type, status) VALUES (:id, :name, 'CLINIC_GROUP', 'ACTIVE')"),
            {"id": str(org_id), "name": f"RLS Org {org_id.hex[:6]}"},
        )
        s.execute(
            text("INSERT INTO clinics (id, organization_id, name, clinic_code, status) VALUES (:id, :org, :name, :code, 'ACTIVE')"),
            {"id": str(c1_id), "org": str(org_id), "name": "RLS Clinic 1", "code": f"R1-{c1_id.hex[:6]}"},
        )
        s.execute(
            text("INSERT INTO clinics (id, organization_id, name, clinic_code, status) VALUES (:id, :org, :name, :code, 'ACTIVE')"),
            {"id": str(c2_id), "org": str(org_id), "name": "RLS Clinic 2", "code": f"R2-{c2_id.hex[:6]}"},
        )
        s.execute(
            text("INSERT INTO users (id, email, full_name, password_hash, account_status) VALUES (:id, :email, 'Doc One', '$argon2id$v=19$m=65536,t=3,p=4$dummy$dummy', 'ACTIVE')"),
            {"id": str(u1_id), "email": u1_email},
        )
        s.execute(
            text("INSERT INTO users (id, email, full_name, password_hash, account_status) VALUES (:id, :email, 'Doc Two', '$argon2id$v=19$m=65536,t=3,p=4$dummy$dummy', 'ACTIVE')"),
            {"id": str(u2_id), "email": u2_email},
        )

        # Clinic 1 seed
        set_rls_tenant_context(s, c1_id)
        s.execute(
            text("INSERT INTO clinic_memberships (id, clinic_id, user_id, role, status) VALUES (:id, :cid, :uid, 'DOCTOR', 'ACTIVE')"),
            {"id": str(uuid.uuid4()), "cid": str(c1_id), "uid": str(u1_id)},
        )
        s.execute(
            text("SELECT public.create_or_link_clinic_patient(:pid, :pref, 'Pat One', NULL, NULL, NULL, 'kn', :cpn, :uid)"),
            {"pid": str(p1_id), "pref": f"PAT-{p1_id.hex[:8]}", "cpn": f"C1-{p1_id.hex[:6]}", "uid": str(u1_id)},
        )
        s.execute(
            text("INSERT INTO consultations (id, clinic_id, patient_id, primary_doctor_user_id, consultation_status, consultation_type) VALUES (:id, :cid, :pid, :uid, 'CREATED', 'OPD')"),
            {"id": str(cons1_id), "cid": str(c1_id), "pid": str(p1_id), "uid": str(u1_id)},
        )
        s.execute(
            text("INSERT INTO consent_events (id, clinic_id, consultation_id, patient_id, consent_type, decision, consent_version, purpose, capture_method) VALUES (:id, :cid, :cons, :pid, 'RECORDING', 'GRANTED', '1.0', 'rls_test', 'UI')"),
            {"id": str(uuid.uuid4()), "cid": str(c1_id), "cons": str(cons1_id), "pid": str(p1_id)},
        )
        s.execute(
            text("INSERT INTO audit_events (id, clinic_id, actor_user_id, action, entity_type, entity_id, outcome) VALUES (:id, :cid, :uid, 'CLINIC_TEST_EVENT', 'consultation', :cons, 'SUCCESS')"),
            {"id": str(uuid.uuid4()), "cid": str(c1_id), "uid": str(u1_id), "cons": str(cons1_id)},
        )

        # Clinic 2 seed
        set_rls_tenant_context(s, c2_id)
        s.execute(
            text("INSERT INTO clinic_memberships (id, clinic_id, user_id, role, status) VALUES (:id, :cid, :uid, 'DOCTOR', 'ACTIVE')"),
            {"id": str(uuid.uuid4()), "cid": str(c2_id), "uid": str(u2_id)},
        )
        s.execute(
            text("SELECT public.create_or_link_clinic_patient(:pid, :pref, 'Pat Two', NULL, NULL, NULL, 'hi', :cpn, :uid)"),
            {"pid": str(p2_id), "pref": f"PAT-{p2_id.hex[:8]}", "cpn": f"C2-{p2_id.hex[:6]}", "uid": str(u2_id)},
        )
        s.execute(
            text("INSERT INTO consultations (id, clinic_id, patient_id, primary_doctor_user_id, consultation_status, consultation_type) VALUES (:id, :cid, :pid, :uid, 'CREATED', 'OPD')"),
            {"id": str(cons2_id), "cid": str(c2_id), "pid": str(p2_id), "uid": str(u2_id)},
        )
        s.execute(
            text("INSERT INTO audit_events (id, clinic_id, actor_user_id, action, entity_type, entity_id, outcome) VALUES (:id, :cid, :uid, 'CLINIC_TEST_EVENT', 'consultation', :cons, 'SUCCESS')"),
            {"id": str(uuid.uuid4()), "cid": str(c2_id), "uid": str(u2_id), "cons": str(cons2_id)},
        )
        s.commit()

    return {
        "c1_id": c1_id,
        "c2_id": c2_id,
        "u1_id": u1_id,
        "u2_id": u2_id,
        "u1_email": u1_email,
        "u2_email": u2_email,
        "p1_id": p1_id,
        "p2_id": p2_id,
        "cons1_id": cons1_id,
        "cons2_id": cons2_id,
    }


def test_1_cross_clinic_select_denial(app_engine, seeded_two_clinics):
    d = seeded_two_clinics
    with Session(app_engine) as s:
        set_rls_tenant_context(s, d["c1_id"])
        assert s.execute(text("SELECT id FROM consultations WHERE id = :id"), {"id": str(d["cons2_id"])}).first() is None
        assert s.execute(text("SELECT id FROM clinic_patients WHERE clinic_id = :cid"), {"cid": str(d["c2_id"])}).first() is None
        assert s.execute(text("SELECT id FROM patients WHERE id = :pid"), {"pid": str(d["p2_id"])}).first() is None
        assert s.execute(text("SELECT id FROM audit_events WHERE clinic_id = :cid"), {"cid": str(d["c2_id"])}).first() is None
        assert s.execute(text("SELECT id FROM consultations WHERE id = :id"), {"id": str(d["cons1_id"])}).first() is not None


def test_2_cross_clinic_insert_update_delete_denial(app_engine, seeded_two_clinics):
    d = seeded_two_clinics
    with Session(app_engine) as s:
        set_rls_tenant_context(s, d["c1_id"])
        with pytest.raises(ProgrammingError):
            s.execute(
                text("INSERT INTO consultations (id, clinic_id, patient_id, consultation_status, consultation_type) VALUES (:id, :cid, :pid, 'CREATED', 'OPD')"),
                {"id": str(uuid.uuid4()), "cid": str(d["c2_id"]), "pid": str(d["p2_id"])},
            )
        s.rollback()

    with Session(app_engine) as s:
        set_rls_tenant_context(s, d["c1_id"])
        upd = s.execute(
            text("UPDATE consultations SET consultation_status = 'COMPLETED' WHERE id = :id"),
            {"id": str(d["cons2_id"])},
        )
        assert upd.rowcount == 0
        dlt = s.execute(
            text("DELETE FROM consultations WHERE id = :id"),
            {"id": str(d["cons2_id"])},
        )
        assert dlt.rowcount == 0
        s.rollback()


def test_3_and_4_missing_clinic_and_user_context_fail_closed(app_engine):
    with Session(app_engine) as s:
        assert get_rls_tenant_context(s) is None
        assert get_rls_user_context(s) is None
        assert s.execute(text("SELECT count(*) FROM consultations")).scalar_one() == 0
        assert s.execute(text("SELECT count(*) FROM clinic_memberships")).scalar_one() == 0
        assert s.execute(text("SELECT count(*) FROM user_sessions")).scalar_one() == 0
        assert s.execute(text("SELECT count(*) FROM patients")).scalar_one() == 0
        assert s.execute(text("SELECT count(*) FROM audit_events")).scalar_one() == 0


def test_5_invalid_uuid_context_fails_closed(app_engine):
    with Session(app_engine) as s:
        s.execute(text("SELECT set_config('app.current_clinic_id', 'not-a-uuid', true)"))
        with pytest.raises(DataError):
            s.execute(text("SELECT id FROM consultations")).all()
        s.rollback()


def test_6_membership_lookup_before_clinic_context(app_engine, seeded_two_clinics):
    d = seeded_two_clinics
    with Session(app_engine) as s:
        set_rls_user_context(s, d["u1_id"])
        assert get_rls_tenant_context(s) is None
        rows = s.execute(text("SELECT clinic_id, user_id FROM clinic_memberships")).all()
        assert len(rows) >= 1
        assert all(str(r[1]) == str(d["u1_id"]) for r in rows)
        assert all(str(r[0]) != str(d["c2_id"]) for r in rows)


def test_7_user_session_isolation(app_engine, seeded_two_clinics):
    d = seeded_two_clinics
    s1_id = uuid.uuid4()
    s2_id = uuid.uuid4()
    with Session(app_engine) as s:
        set_rls_user_context(s, d["u1_id"])
        s.execute(
            text("INSERT INTO user_sessions (id, user_id, token_hash, token_family_id, expires_at) VALUES (:id, :uid, :th, :fid, clock_timestamp() + interval '1 hour')"),
            {"id": str(s1_id), "uid": str(d["u1_id"]), "th": hash_opaque_token(f"tok1-{s1_id}"), "fid": str(uuid.uuid4())},
        )
        set_rls_user_context(s, d["u2_id"])
        s.execute(
            text("INSERT INTO user_sessions (id, user_id, token_hash, token_family_id, expires_at) VALUES (:id, :uid, :th, :fid, clock_timestamp() + interval '1 hour')"),
            {"id": str(s2_id), "uid": str(d["u2_id"]), "th": hash_opaque_token(f"tok2-{s2_id}"), "fid": str(uuid.uuid4())},
        )
        s.commit()

    with Session(app_engine) as s:
        set_rls_user_context(s, d["u1_id"])
        assert s.execute(text("SELECT id FROM user_sessions WHERE id = :id"), {"id": str(s2_id)}).first() is None
        assert s.execute(text("SELECT id FROM user_sessions WHERE id = :id"), {"id": str(s1_id)}).first() is not None
        with pytest.raises(ProgrammingError):
            s.execute(text("DELETE FROM user_sessions WHERE id = :id"), {"id": str(s1_id)})
        s.rollback()


def test_8_password_hash_cannot_be_updated_directly(app_engine, seeded_two_clinics):
    d = seeded_two_clinics
    with Session(app_engine) as s:
        with pytest.raises(ProgrammingError):
            s.execute(
                text("UPDATE users SET password_hash = 'tampered' WHERE id = :id"),
                {"id": str(d["u1_id"])},
            )
        s.rollback()


def test_9_password_reset_tokens_no_direct_access(app_engine):
    with Session(app_engine) as s:
        with pytest.raises(ProgrammingError):
            s.execute(text("SELECT * FROM password_reset_tokens")).all()
        s.rollback()


def test_10_atomic_password_reset_token_lifecycle(app_engine, seeded_two_clinics):
    d = seeded_two_clinics
    raw_tok = f"reset-{uuid.uuid4().hex}"
    tok_hash = hash_opaque_token(raw_tok)
    unknown_hash = hash_opaque_token(f"unknown-{uuid.uuid4().hex}")

    with Session(app_engine) as s:
        # Both nonexistent and existing email return None (void)
        r_missing = s.execute(
            text("SELECT public.auth_create_password_reset_token(:email, :th, 900)"),
            {"email": "missing@test.local", "th": unknown_hash},
        ).scalar_one_or_none()
        r_exists = s.execute(
            text("SELECT public.auth_create_password_reset_token(:email, :th, 900)"),
            {"email": d["u1_email"], "th": tok_hash},
        ).scalar_one_or_none()
        assert r_missing == r_exists and r_missing in (None, "")
        s.commit()

    with Session(app_engine) as s:
        uid = s.execute(
            text("SELECT public.auth_complete_password_reset(:th, :pw)"),
            {"th": tok_hash, "pw": "$argon2id$v=19$m=65536,t=3,p=4$newhash$newhashval123456"},
        ).scalar_one_or_none()
        assert str(uid) == str(d["u1_id"])
        # Second consumption attempt fails atomically
        uid2 = s.execute(
            text("SELECT public.auth_complete_password_reset(:th, :pw)"),
            {"th": tok_hash, "pw": "$argon2id$v=19$m=65536,t=3,p=4$newhash2$newhashval123456"},
        ).scalar_one_or_none()
        assert uid2 is None
        s.commit()


def test_11_refresh_token_rotation_and_reuse_detection(app_engine, seeded_two_clinics):
    d = seeded_two_clinics
    fam_id = uuid.uuid4()
    s1_id = uuid.uuid4()
    s2_id = uuid.uuid4()
    s3_id = uuid.uuid4()
    t1_hash = hash_opaque_token(f"r1-{s1_id}")
    t2_hash = hash_opaque_token(f"r2-{s2_id}")
    t3_hash = hash_opaque_token(f"r3-{s3_id}")

    with Session(app_engine) as s:
        set_rls_user_context(s, d["u1_id"])
        s.execute(
            text("INSERT INTO user_sessions (id, user_id, token_hash, token_family_id, expires_at) VALUES (:id, :uid, :th, :fid, clock_timestamp() + interval '1 hour')"),
            {"id": str(s1_id), "uid": str(d["u1_id"]), "th": t1_hash, "fid": str(fam_id)},
        )
        s.commit()

    with Session(app_engine) as s:
        rot = s.execute(
            text("SELECT outcome, user_id, token_family_id FROM public.auth_rotate_refresh_session(:th, :nsid, :nth, 'pytest', '127.0.0.1')"),
            {"th": t1_hash, "nsid": str(s2_id), "nth": t2_hash},
        ).first()
        assert rot is not None and rot[0] == "ROTATED"
        s.commit()

    # Replaying t1_hash must detect reuse and revoke t2_hash in the same family
    with Session(app_engine) as s:
        replay = s.execute(
            text("SELECT outcome, user_id, token_family_id FROM public.auth_rotate_refresh_session(:th, :nsid, :nth, 'pytest', '127.0.0.1')"),
            {"th": t1_hash, "nsid": str(s3_id), "nth": t3_hash},
        ).first()
        assert replay is not None and replay[0] == "REUSE_DETECTED"
        s.commit()

    with Session(app_engine) as s:
        row = s.execute(
            text("SELECT revoked_at FROM public.auth_lookup_session_by_token_hash(:th)"),
            {"th": t2_hash},
        ).first()
        assert row is not None and row[0] is not None


def test_12_audit_global_writes_controlled_and_clinic_isolated(app_engine, seeded_two_clinics):
    d = seeded_two_clinics
    with Session(app_engine) as s:
        # Direct NULL clinic_id insert is blocked by RLS
        with pytest.raises(ProgrammingError):
            s.execute(
                text("INSERT INTO audit_events (id, clinic_id, action, entity_type, entity_id, outcome) VALUES (:id, NULL, 'AUTH_LOGIN_SUCCESS', 'user', '1', 'SUCCESS')"),
                {"id": str(uuid.uuid4())},
            )
        s.rollback()

    with Session(app_engine) as s:
        # Disallowed action rejected by RPC
        with pytest.raises(ProgrammingError):
            s.execute(
                text("SELECT public.write_global_audit_event('FABRICATED_ACTION', 'user', '1', NULL, 'SUCCESS', NULL, '{}'::jsonb)")
            )
        s.rollback()

    with Session(app_engine) as s:
        aid = s.execute(
            text("SELECT public.write_global_audit_event('AUTH_LOGIN_SUCCESS', 'user', :eid, :uid, 'SUCCESS', 'req-1', '{}'::jsonb)"),
            {"eid": str(d["u1_id"]), "uid": str(d["u1_id"])},
        ).scalar_one()
        assert aid is not None
        s.commit()

    # Global event is NOT visible to clinic-scoped SELECT
    with Session(app_engine) as s:
        set_rls_tenant_context(s, d["c1_id"])
        assert s.execute(text("SELECT id FROM audit_events WHERE clinic_id IS NULL")).first() is None


def test_13_append_only_blocks_update_delete_truncate(app_engine, seeded_two_clinics):
    d = seeded_two_clinics
    for tbl in ("consent_events", "audit_events"):
        with Session(app_engine) as s:
            set_rls_tenant_context(s, d["c1_id"])
            with pytest.raises(ProgrammingError):
                s.execute(text(f"UPDATE {tbl} SET clinic_id = clinic_id"))
            s.rollback()
        with Session(app_engine) as s:
            set_rls_tenant_context(s, d["c1_id"])
            with pytest.raises(ProgrammingError):
                s.execute(text(f"DELETE FROM {tbl}"))
            s.rollback()
        with Session(app_engine) as s:
            with pytest.raises(ProgrammingError):
                s.execute(text(f"TRUNCATE TABLE {tbl}"))
            s.rollback()


def test_14_connection_pool_tenant_isolation(app_engine, seeded_two_clinics):
    d = seeded_two_clinics
    with Session(app_engine) as s1:
        set_rls_tenant_context(s1, d["c1_id"])
        assert get_rls_tenant_context(s1) == str(d["c1_id"])
        s1.commit()

    # Reuse the single pooled connection without setting tenant context
    with Session(app_engine) as s2:
        assert get_rls_tenant_context(s2) is None
        assert s2.execute(text("SELECT count(*) FROM consultations")).scalar_one() == 0


def test_15_alembic_requires_migration_database_url(monkeypatch):
    monkeypatch.delenv("MIGRATION_DATABASE_URL", raising=False)
    backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "current"],
        cwd=backend_dir,
        capture_output=True,
        text=True,
        env={k: v for k, v in os.environ.items() if k != "MIGRATION_DATABASE_URL"},
    )
    assert proc.returncode != 0
    assert "MIGRATION_DATABASE_URL is required" in (proc.stderr + proc.stdout)


def test_16_direct_patient_insert_denied_and_rpc_atomic(app_engine, seeded_two_clinics):
    d = seeded_two_clinics
    with Session(app_engine) as s:
        set_rls_tenant_context(s, d["c1_id"])
        with pytest.raises(ProgrammingError):
            s.execute(
                text(
                    "INSERT INTO patients (id, patient_reference, full_name, preferred_language) "
                    "VALUES (:id, :ref, 'Direct Orphan', 'kn')"
                ),
                {"id": str(uuid.uuid4()), "ref": f"ORPHAN-{uuid.uuid4().hex[:6]}"},
            )
        s.rollback()

    new_pid = uuid.uuid4()
    with Session(app_engine) as s:
        set_rls_tenant_context(s, d["c1_id"])
        returned = s.execute(
            text("SELECT public.create_or_link_clinic_patient(:pid, :pref, 'Linked Pat', NULL, NULL, NULL, 'kn', :cpn, :uid)"),
            {"pid": str(new_pid), "pref": f"PAT-{new_pid.hex[:8]}", "cpn": f"C1-{new_pid.hex[:6]}", "uid": str(d["u1_id"])},
        ).scalar_one()
        assert str(returned) == str(new_pid)
        link = s.execute(
            text("SELECT clinic_id, patient_id FROM clinic_patients WHERE patient_id = :pid"),
            {"pid": str(new_pid)},
        ).first()
        assert link is not None and str(link[0]) == str(d["c1_id"])
        s.commit()

    # Cross-clinic isolation still hides new_pid from Clinic 2
    with Session(app_engine) as s:
        set_rls_tenant_context(s, d["c2_id"])
        assert s.execute(text("SELECT id FROM patients WHERE id = :pid"), {"pid": str(new_pid)}).first() is None


def test_17_users_password_hash_select_denied_and_login_rpc_works(app_engine, seeded_two_clinics):
    d = seeded_two_clinics
    with Session(app_engine) as s:
        with pytest.raises(ProgrammingError):
            s.execute(text("SELECT password_hash FROM users WHERE id = :id"), {"id": str(d["u1_id"])}).all()
        s.rollback()
    with Session(app_engine) as s:
        with pytest.raises(ProgrammingError):
            s.execute(text("SELECT * FROM users WHERE id = :id"), {"id": str(d["u1_id"])}).all()
        s.rollback()

    with Session(app_engine) as s:
        non_secret = s.execute(
            text("SELECT id, email, full_name, account_status FROM users WHERE id = :id"),
            {"id": str(d["u1_id"])},
        ).first()
        assert non_secret is not None and non_secret[1] == d["u1_email"]

        cred = s.execute(
            text("SELECT user_id, email, full_name, account_status, password_hash FROM public.auth_get_login_credentials(:email)"),
            {"email": d["u1_email"]},
        ).first()
        assert cred is not None and str(cred[0]) == str(d["u1_id"]) and cred[4]

        missing = s.execute(
            text("SELECT user_id FROM public.auth_get_login_credentials('nobody@test.local')")
        ).first()
        assert missing is None


def test_18_runtime_cannot_assume_owner_and_test_isolation_guards(app_engine, monkeypatch):
    with Session(app_engine) as s:
        with pytest.raises(ProgrammingError):
            s.execute(text("SET ROLE nidanflow_owner"))
        s.rollback()

    # Negative isolation tests: missing TEST_PG_DATABASE_URL never falls back to DATABASE_URL
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://nidanflow_app:pw@postgres:5432/nidanflow")
    with pytest.raises(pytest.skip.Exception):
        _validate_test_pg_url("")

    # Live 'nidanflow' target is explicitly rejected
    with pytest.raises(RuntimeError, match="Refusing to run PostgreSQL security tests"):
        _validate_test_pg_url("postgresql+psycopg://nidanflow_app:pw@postgres:5432/nidanflow")
