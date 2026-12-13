"""WP-03C.3.3-A: Disposable PostgreSQL integration tests for V2 patient/consultation APIs & repo helpers.

Executed strictly against a disposable PostgreSQL database via `TEST_PG_DATABASE_URL` as `nidanflow_app`.
Never falls back to `DATABASE_URL` and explicitly rejects the live `nidanflow` database.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import os
import threading
from urllib.parse import urlparse
import uuid

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from config import settings
from db.repositories import TenantScopedRepository
from db.session import _attach_pool_reset_listener, get_db_session
from main import app
from services.auth import dependencies as auth_deps
from services.auth.base import StaffRole, TenantContext
from services.auth.jwt_verifier import hash_opaque_token, issue_access_token
from services.auth.rls import set_rls_tenant_context, set_rls_user_context


def _validate_test_pg_url(raw_url: str) -> str:
    url = (raw_url or "").strip()
    if not url or not url.startswith("postgres"):
        pytest.skip("TEST_PG_DATABASE_URL is not set; V2 clinical API PG tests require disposable DB.")
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://") and "+psycopg" not in url:
        url = "postgresql+psycopg://" + url[len("postgresql://"):]

    parsed = urlparse(url.replace("postgresql+psycopg://", "postgresql://"))
    db_name = (parsed.path or "").lstrip("/").lower()
    if not db_name or db_name == "nidanflow":
        raise RuntimeError(f"Refusing to run V2 API PG tests against '{db_name or '<empty>'}'.")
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


@pytest.fixture(scope="module")
def seeded_clinics(app_engine):
    org_id = uuid.uuid4()
    c1_id = uuid.uuid4()
    c2_id = uuid.uuid4()
    d1_id = uuid.uuid4()
    d2_id = uuid.uuid4()
    m1_id = uuid.uuid4()
    m2_id = uuid.uuid4()
    s1_id = uuid.uuid4()
    s2_id = uuid.uuid4()
    d1_email = f"v2-doc1-{d1_id.hex[:6]}@test.local"
    d2_email = f"v2-doc2-{d2_id.hex[:6]}@test.local"

    with Session(app_engine) as s:
        s.execute(
            text("INSERT INTO organizations (id, name, organization_type, status) VALUES (:id, :n, 'CLINIC_GROUP', 'ACTIVE')"),
            {"id": str(org_id), "n": f"V2Org-{org_id.hex[:6]}"},
        )
        s.execute(
            text("INSERT INTO clinics (id, organization_id, name, clinic_code, status) VALUES (:id, :o, 'V2 Clinic A', :c, 'ACTIVE')"),
            {"id": str(c1_id), "o": str(org_id), "c": f"V2A-{c1_id.hex[:6]}"},
        )
        s.execute(
            text("INSERT INTO clinics (id, organization_id, name, clinic_code, status) VALUES (:id, :o, 'V2 Clinic B', :c, 'ACTIVE')"),
            {"id": str(c2_id), "o": str(org_id), "c": f"V2B-{c2_id.hex[:6]}"},
        )
        s.execute(
            text("INSERT INTO users (id, email, full_name, password_hash, account_status) VALUES (:id, :e, 'Dr V2 A', '$argon2id$v=19$m=65536,t=3,p=4$d$d', 'ACTIVE')"),
            {"id": str(d1_id), "e": d1_email},
        )
        s.execute(
            text("INSERT INTO users (id, email, full_name, password_hash, account_status) VALUES (:id, :e, 'Dr V2 B', '$argon2id$v=19$m=65536,t=3,p=4$d$d', 'ACTIVE')"),
            {"id": str(d2_id), "e": d2_email},
        )
        set_rls_tenant_context(s, c1_id)
        s.execute(
            text("INSERT INTO clinic_memberships (id, clinic_id, user_id, role, status) VALUES (:id, :c, :u, 'DOCTOR', 'ACTIVE')"),
            {"id": str(m1_id), "c": str(c1_id), "u": str(d1_id)},
        )
        set_rls_tenant_context(s, c2_id)
        s.execute(
            text("INSERT INTO clinic_memberships (id, clinic_id, user_id, role, status) VALUES (:id, :c, :u, 'DOCTOR', 'ACTIVE')"),
            {"id": str(m2_id), "c": str(c2_id), "u": str(d2_id)},
        )
        set_rls_user_context(s, d1_id)
        s.execute(
            text("INSERT INTO user_sessions (id, user_id, token_hash, token_family_id, expires_at) VALUES (:id, :u, :th, :fid, :exp)"),
            {"id": str(s1_id), "u": str(d1_id), "th": hash_opaque_token(f"s1-{s1_id}"), "fid": str(uuid.uuid4()), "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
        )
        set_rls_user_context(s, d2_id)
        s.execute(
            text("INSERT INTO user_sessions (id, user_id, token_hash, token_family_id, expires_at) VALUES (:id, :u, :th, :fid, :exp)"),
            {"id": str(s2_id), "u": str(d2_id), "th": hash_opaque_token(f"s2-{s2_id}"), "fid": str(uuid.uuid4()), "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
        )
        s.commit()

    return {
        "org_id": org_id,
        "c1_id": c1_id,
        "c2_id": c2_id,
        "d1_id": d1_id,
        "d2_id": d2_id,
        "d1_email": d1_email,
        "d2_email": d2_email,
        "s1_id": s1_id,
        "s2_id": s2_id,
        "ctx_a": TenantContext(user_id=d1_id, organization_id=org_id, clinic_id=c1_id, role=StaffRole.DOCTOR, membership_id=m1_id),
        "ctx_b": TenantContext(user_id=d2_id, organization_id=org_id, clinic_id=c2_id, role=StaffRole.DOCTOR, membership_id=m2_id),
    }


@pytest.fixture()
def v2_client(app_engine, seeded_clinics, monkeypatch):
    old_secret = settings.AUTH_JWT_SECRET
    secret = "v2-test-ephemeral-secret-" + uuid.uuid4().hex
    settings.AUTH_JWT_SECRET = secret
    SessionLocal = sessionmaker(bind=app_engine, autoflush=False, autocommit=False, expire_on_commit=False)

    def _override_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db_session] = _override_db
    monkeypatch.setattr(auth_deps, "get_session_factory", lambda: SessionLocal)
    monkeypatch.setattr(auth_deps, "database_configured", lambda: True)

    tok_a = issue_access_token(
        user_id=seeded_clinics["d1_id"],
        email=seeded_clinics["d1_email"],
        session_id=seeded_clinics["s1_id"],
    )
    tok_b = issue_access_token(
        user_id=seeded_clinics["d2_id"],
        email=seeded_clinics["d2_email"],
        session_id=seeded_clinics["s2_id"],
    )
    try:
        yield TestClient(app), tok_a, tok_b, SessionLocal
    finally:
        app.dependency_overrides.clear()
        settings.AUTH_JWT_SECRET = old_secret


def test_1_to_11_v2_patient_and_consultation_endpoints(v2_client, seeded_clinics, app_engine):
    client, tok_a, tok_b, _ = v2_client
    c1 = str(seeded_clinics["c1_id"])
    c2 = str(seeded_clinics["c2_id"])
    headers_a = {"Authorization": f"Bearer {tok_a}", "X-Clinic-Id": c1}
    headers_b = {"Authorization": f"Bearer {tok_b}", "X-Clinic-Id": c2}

    # 2. Unauthenticated search returns 401
    assert client.get("/api/v2/clinics/current/patients").status_code == 401

    # 3. Missing X-Clinic-Id fails closed (401)
    assert client.get("/api/v2/clinics/current/patients", headers={"Authorization": f"Bearer {tok_a}"}).status_code == 401

    # 5. Walk-in patient registration (optional phone omitted, server-generated references)
    reg = client.post(
        "/api/v2/clinics/current/patients",
        headers=headers_a,
        json={"full_name": "Asha Walkin", "preferred_language": "kn"},
    )
    assert reg.status_code == 201, reg.text
    pat_a = reg.json()
    assert pat_a["clinic_id"] == c1
    assert pat_a["patient_reference"].startswith("PAT-")
    assert pat_a["clinic_patient_number"].startswith("CLN-")

    # 6. Duplicate registration with explicit clinic_patient_number/patient_reference resolves existing
    dup_ref = f"PAT-DUP-{uuid.uuid4().hex[:6]}"
    dup_mrn = f"MRN-DUP-{uuid.uuid4().hex[:6]}"
    r1 = client.post(
        "/api/v2/clinics/current/patients",
        headers=headers_a,
        json={"full_name": "Ramesh Kumar", "preferred_language": "hi", "patient_reference": dup_ref, "clinic_patient_number": dup_mrn},
    )
    r2 = client.post(
        "/api/v2/clinics/current/patients",
        headers=headers_a,
        json={"full_name": "Ramesh Kumar", "preferred_language": "hi", "patient_reference": dup_ref, "clinic_patient_number": dup_mrn},
    )
    assert r1.status_code == 201 and r2.status_code == 201
    assert r1.json()["patient_id"] == r2.json()["patient_id"]

    # 7. Concurrent registration with same reference/MRN does not create duplicate clinic identities
    conc_ref = f"PAT-CONC-{uuid.uuid4().hex[:6]}"
    conc_mrn = f"MRN-CONC-{uuid.uuid4().hex[:6]}"
    barrier = threading.Barrier(2, timeout=10)

    def conc_register():
        barrier.wait(timeout=10)
        return client.post(
            "/api/v2/clinics/current/patients",
            headers=headers_a,
            json={"full_name": "Concurrent Pat", "preferred_language": "kn", "patient_reference": conc_ref, "clinic_patient_number": conc_mrn},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(conc_register)
        f2 = pool.submit(conc_register)
        res1, res2 = f1.result(timeout=15), f2.result(timeout=15)
    assert res1.status_code == 201 and res2.status_code == 201
    assert res1.json()["patient_id"] == res2.json()["patient_id"]

    # 1 & 4. Authenticated patient search succeeds and returns zero foreign records
    reg_b = client.post(
        "/api/v2/clinics/current/patients",
        headers=headers_b,
        json={"full_name": "Asha ForeignClinicB", "preferred_language": "hi"},
    )
    assert reg_b.status_code == 201
    pat_b = reg_b.json()

    srch_a = client.get("/api/v2/clinics/current/patients?q=Asha", headers=headers_a)
    assert srch_a.status_code == 200
    ids_a = {item["patient_id"] for item in srch_a.json()["items"]}
    assert pat_a["patient_id"] in ids_a
    assert pat_b["patient_id"] not in ids_a

    # 8. Consultation creation generates server-side UUID
    cons_resp = client.post(
        "/api/v2/clinics/current/consultations",
        headers=headers_a,
        json={"patient_id": pat_a["patient_id"], "consultation_type": "OPD"},
    )
    assert cons_resp.status_code == 201, cons_resp.text
    cons_id = cons_resp.json()["id"]
    assert uuid.UUID(cons_id)

    # 9. Consultation creation rejects patient from another clinic (404)
    cross_cons = client.post(
        "/api/v2/clinics/current/consultations",
        headers=headers_a,
        json={"patient_id": pat_b["patient_id"]},
    )
    assert cross_cons.status_code == 404

    # 10 & 11. Consultation retrieval returns bundle for Clinic A and 404 for Clinic B
    bundle_resp = client.get(f"/api/v2/clinics/current/consultations/{cons_id}", headers=headers_a)
    assert bundle_resp.status_code == 200
    bundle = bundle_resp.json()
    assert bundle["consultation"]["id"] == cons_id
    assert bundle["patient"]["patient_id"] == pat_a["patient_id"]
    assert "consent_token_hash" not in str(bundle)
    assert "password_hash" not in str(bundle)

    assert client.get(f"/api/v2/clinics/current/consultations/{cons_id}", headers=headers_b).status_code == 404


def test_12_to_17_job_isolation_and_approval_verification_for_synthesis(app_engine, seeded_clinics):
    ctx_a = seeded_clinics["ctx_a"]
    ctx_b = seeded_clinics["ctx_b"]

    with Session(app_engine, expire_on_commit=False) as s:
        set_rls_tenant_context(s, ctx_a.clinic_id)
        _, pat = TenantScopedRepository.create_or_resolve_clinic_patient(
            s, ctx_a, patient_reference=f"SYN-{uuid.uuid4().hex[:8]}", full_name="Synth Pat", clinic_patient_number=f"SYN-{uuid.uuid4().hex[:6]}"
        )
        cons1 = TenantScopedRepository.create_consultation(s, ctx_a, patient_id=pat.id)
        cons2 = TenantScopedRepository.create_consultation(s, ctx_a, patient_id=pat.id)
        job1 = TenantScopedRepository.create_transcription_job(
            s, ctx_a, consultation_id=cons1.id, provider="sarvam", processing_mode="sync", status="completed"
        )
        # 12. Cross-consultation job retrieval returns 404
        assert TenantScopedRepository.get_transcription_job(s, ctx_a, cons1.id, job1.id).id == job1.id
        with pytest.raises(HTTPException) as job_err:
            TenantScopedRepository.get_transcription_job(s, ctx_a, cons2.id, job1.id)
        assert job_err.value.status_code == 404

        ver1 = TenantScopedRepository.create_clinical_record_version(
            s,
            ctx_a,
            consultation_id=cons1.id,
            chief_complaint="Fever",
            patient_summary_json={"language": "kn", "localized_text": "ವಿಶ್ರಾಂತಿ ತೆಗೆದುಕೊಳ್ಳಿ", "english_text": "Take rest"},
            prescription_intent="NO_MEDICATION_PRESCRIBED",
            no_medication_decision_evidence="Doctor advised rest only",
            speaker_mapping_confirmed=True,
        )
        app1 = TenantScopedRepository.approve_clinical_record_version(s, ctx_a, cons1.id, ver1.id)
        s.commit()

    with Session(app_engine) as s:
        set_rls_tenant_context(s, ctx_a.clinic_id)
        # 13. Valid active approval & approved summary text passes
        checked_app, checked_ver = TenantScopedRepository.verify_active_approval_for_synthesis(
            s, ctx_a, cons1.id, ver1.id, "ವಿಶ್ರಾಂತಿ ತೆಗೆದುಕೊಳ್ಳಿ"
        )
        assert checked_app.id == app1.id and checked_ver.id == ver1.id

        # 17. Rejects text not derived from persisted approved summary
        with pytest.raises(HTTPException) as txt_err:
            TenantScopedRepository.verify_active_approval_for_synthesis(
                s, ctx_a, cons1.id, ver1.id, "Arbitrary unapproved instructions"
            )
        assert txt_err.value.status_code == 403

        # 16. Rejects content whose canonical hash no longer matches
        ver1_mut = TenantScopedRepository.get_clinical_record_version(s, ctx_a, ver1.id)
        ver1_mut.chief_complaint = "Tampered complaint"
        s.flush()
        with pytest.raises(HTTPException) as hash_err:
            TenantScopedRepository.verify_active_approval_for_synthesis(
                s, ctx_a, cons1.id, ver1.id, "Take rest"
            )
        assert hash_err.value.status_code == 403
        s.rollback()

    # 14 & 15. Superseding with ver2 invalidates app1; verifying ver1 or unapproved ver2 fails
    with Session(app_engine, expire_on_commit=False) as s:
        set_rls_tenant_context(s, ctx_a.clinic_id)
        ver2, _ = TenantScopedRepository.apply_correction_create_version(
            s, ctx_a, consultation_id=cons1.id, original_version_id=ver1.id,
            correction_type="NOTE", affected_field="chief_complaint", updated_fields={"chief_complaint": "High fever"},
        )
        with pytest.raises(HTTPException) as stale_err:
            TenantScopedRepository.verify_active_approval_for_synthesis(s, ctx_a, cons1.id, ver1.id, "Take rest")
        assert stale_err.value.status_code == 403

        # Approve ver2, then verify mismatched ver1 is rejected (403)
        TenantScopedRepository.approve_clinical_record_version(s, ctx_a, cons1.id, ver2.id)
        with pytest.raises(HTTPException) as ver_err:
            TenantScopedRepository.verify_active_approval_for_synthesis(s, ctx_a, cons1.id, ver1.id, "Take rest")
        assert ver_err.value.status_code == 403
        s.commit()

    # Cross-clinic verification fails with 404
    with Session(app_engine) as s:
        set_rls_tenant_context(s, ctx_b.clinic_id)
        with pytest.raises(HTTPException) as cross_err:
            TenantScopedRepository.verify_active_approval_for_synthesis(s, ctx_b, cons1.id, ver2.id, "Take rest")
        assert cross_err.value.status_code == 404
