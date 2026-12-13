"""Regression tests for CLINIC_ADMIN walk-in patient registration (PATIENT_WRITE).

Verifies:
1. CLINIC_ADMIN can register a patient within its own clinic (server-issued patient_id).
2. CLINIC_ADMIN cannot access another clinic's patient.
3. READ_ONLY_AUDITOR cannot register patients.
4. Clinical approval and clinical correction confirmation remain forbidden to CLINIC_ADMIN.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from config import settings
from db.models import (
    Base,
    Clinic,
    ClinicMembership,
    ClinicPatient,
    ClinicalRecordVersion,
    Consultation,
    Organization,
    Patient,
    User,
    UserSession,
)
from db.session import get_db_session
from main import app
from routes import tenant_clinical as tenant_routes
from services.auth import context as auth_context, dependencies as auth_deps
from services.auth.base import Permission, ROLE_PERMISSIONS, StaffRole
from services.auth.jwt_verifier import hash_opaque_token, issue_access_token


def test_role_permission_matrix_least_privilege():
    admin_perms = ROLE_PERMISSIONS[StaffRole.CLINIC_ADMIN]
    assert Permission.PATIENT_WRITE in admin_perms
    assert Permission.PATIENT_READ in admin_perms
    assert Permission.CONSULTATION_READ in admin_perms
    assert Permission.CONSULTATION_WRITE in admin_perms
    assert Permission.CLINICAL_APPROVE not in admin_perms
    assert Permission.CLINICAL_CORRECTION_CONFIRM not in admin_perms
    assert Permission.CLINICAL_NOTE_WRITE not in admin_perms

    doc_perms = ROLE_PERMISSIONS[StaffRole.DOCTOR]
    # DOCTOR inherits EVERY CLINIC_ADMIN permission centrally
    assert admin_perms.issubset(doc_perms)
    assert Permission.CLINIC_ADMINISTER in doc_perms
    assert Permission.AUDIT_READ in doc_perms
    assert Permission.ORG_ADMINISTER not in doc_perms
    assert Permission.CONSULTATION_WRITE in doc_perms
    assert Permission.CLINICAL_NOTE_READ in doc_perms
    assert Permission.CLINICAL_NOTE_WRITE in doc_perms
    assert Permission.CLINICAL_APPROVE in doc_perms
    assert Permission.CLINICAL_CORRECTION_CONFIRM in doc_perms

    rec_perms = ROLE_PERMISSIONS[StaffRole.RECEPTIONIST]
    assert Permission.PATIENT_WRITE in rec_perms
    assert Permission.CONSULTATION_WRITE in rec_perms
    assert Permission.CLINICAL_NOTE_WRITE not in rec_perms
    assert Permission.CLINICAL_APPROVE not in rec_perms
    assert Permission.CLINICAL_CORRECTION_CONFIRM not in rec_perms

    auditor_perms = ROLE_PERMISSIONS[StaffRole.READ_ONLY_AUDITOR]
    assert Permission.PATIENT_WRITE not in auditor_perms
    assert Permission.CONSULTATION_WRITE not in auditor_perms


@pytest.fixture()
def admin_env(monkeypatch):
    monkeypatch.setattr(settings, "AUTH_JWT_SECRET", "test-secret-key-for-clinic-admin-pw-tests-32b")
    monkeypatch.setattr(settings, "AUTH_JWT_ISSUER", "nidanflow-test")
    monkeypatch.setattr(settings, "AUTH_JWT_AUDIENCE", "nidanflow-api-test")
    monkeypatch.setattr(settings, "DATABASE_URL", "")

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False, future=True)

    monkeypatch.setattr(auth_deps, "get_session_factory", lambda: SessionLocal)
    monkeypatch.setattr(auth_deps, "database_configured", lambda: True)
    monkeypatch.setattr(tenant_routes, "get_session_factory", lambda: SessionLocal)
    monkeypatch.setattr(auth_context, "set_rls_tenant_context", lambda *a, **kw: None)

    with SessionLocal() as s:
        org = Organization(name="Admin Test Org", organization_type="CLINIC_GROUP", status="ACTIVE")
        s.add(org)
        s.flush()
        c1 = Clinic(organization_id=org.id, name="Clinic A", clinic_code="ADMA", status="ACTIVE")
        c2 = Clinic(organization_id=org.id, name="Clinic B", clinic_code="ADMB", status="ACTIVE")
        s.add_all([c1, c2])
        s.flush()

        now = datetime.now(timezone.utc)
        users = {}
        sessions = {}
        for key, email, role, clinic in (
            ("admin_a", "admin-a@test.local", "CLINIC_ADMIN", c1),
            ("auditor_a", "auditor-a@test.local", "READ_ONLY_AUDITOR", c1),
            ("doc_a", "doc-a@test.local", "DOCTOR", c1),
        ):
            u = User(email=email, full_name=key, password_hash="$argon2id$test", account_status="ACTIVE")
            s.add(u)
            s.flush()
            m = ClinicMembership(clinic_id=clinic.id, user_id=u.id, role=role, status="ACTIVE")
            us = UserSession(
                user_id=u.id,
                token_hash=hash_opaque_token(f"ref-{key}-{u.id}"),
                token_family_id=uuid.uuid4(),
                expires_at=now + timedelta(hours=2),
            )
            s.add_all([m, us])
            s.flush()
            users[key] = u
            sessions[key] = us

        pat_b = Patient(patient_reference="PAT-B-OTHER", full_name="Other Clinic Patient", preferred_language="en")
        s.add(pat_b)
        s.flush()
        s.add(ClinicPatient(clinic_id=c2.id, patient_id=pat_b.id, clinic_patient_number="CP-B-001"))

        pat_a = Patient(patient_reference="PAT-A-LOCAL", full_name="Clinic A Patient", preferred_language="kn")
        s.add(pat_a)
        s.flush()
        s.add(ClinicPatient(clinic_id=c1.id, patient_id=pat_a.id, clinic_patient_number="CP-A-001"))

        cons_a = Consultation(
            clinic_id=c1.id,
            patient_id=pat_a.id,
            primary_doctor_user_id=users["doc_a"].id,
            consultation_status="IN_REVIEW",
            consultation_type="AMBIENT_RECORDED",
        )
        s.add(cons_a)
        s.flush()
        ver_a = ClinicalRecordVersion(
            clinic_id=c1.id,
            consultation_id=cons_a.id,
            version_number=1,
            record_status="DRAFT",
            chief_complaint="Fever",
            prescription_intent="NOT_YET_DOCUMENTED",
        )
        s.add(ver_a)
        s.commit()

    def _headers(key: str, clinic_id: uuid.UUID) -> dict[str, str]:
        u = users[key]
        us = sessions[key]
        tok = issue_access_token(user_id=u.id, session_id=us.id, email=u.email)
        return {"Authorization": f"Bearer {tok}", "X-Clinic-Id": str(clinic_id)}

    def _override_db():
        with SessionLocal() as db:
            yield db

    app.dependency_overrides[get_db_session] = _override_db
    try:
        with TestClient(app) as client:
            yield {
                "client": client,
                "c1": c1,
                "c2": c2,
                "pat_b": pat_b,
                "cons_a": cons_a,
                "ver_a": ver_a,
                "headers": _headers,
            }
    finally:
        app.dependency_overrides.pop(get_db_session, None)
        engine.dispose()


def test_clinic_admin_register_own_clinic_and_restrictions(admin_env):
    client = admin_env["client"]
    h_admin = admin_env["headers"]("admin_a", admin_env["c1"].id)
    h_auditor = admin_env["headers"]("auditor_a", admin_env["c1"].id)
    pat_b_id = admin_env["pat_b"].id
    cons_a_id = admin_env["cons_a"].id
    ver_a_id = admin_env["ver_a"].id

    # 1. CLINIC_ADMIN can register a walk-in patient in its own clinic (server-issued patient_id)
    reg = client.post(
        "/api/v2/clinics/current/patients",
        headers=h_admin,
        json={"full_name": "Walk-in Patient", "preferred_language": "kn", "phone": "+919876543210"},
    )
    assert reg.status_code in (200, 201), reg.text
    body = reg.json()
    assert body.get("patient_id")
    assert body.get("clinic_id") == str(admin_env["c1"].id)

    # 2. CLINIC_ADMIN cannot access another clinic's patient
    assert client.get(
        f"/api/v2/clinics/current/patients/{pat_b_id}",
        headers=h_admin,
    ).status_code == 404
    # Trying to spoof X-Clinic-Id for Clinic B is rejected (403)
    h_admin_spoof_b = admin_env["headers"]("admin_a", admin_env["c2"].id)
    assert client.get(
        f"/api/v2/clinics/current/patients/{pat_b_id}",
        headers=h_admin_spoof_b,
    ).status_code == 403

    # 3. READ_ONLY_AUDITOR cannot register patients (403)
    assert client.post(
        "/api/v2/clinics/current/patients",
        headers=h_auditor,
        json={"full_name": "Blocked Auditor Patient", "preferred_language": "en"},
    ).status_code == 403

    # 4. Clinical approval remains unavailable to CLINIC_ADMIN (403)
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons_a_id}/approve",
        headers=h_admin,
        json={"clinical_record_version_id": str(ver_a_id), "content_hash": "a" * 64},
    ).status_code == 403

    # 5. Clinical correction confirmation remains unavailable to CLINIC_ADMIN (403)
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons_a_id}/correction/interpret",
        headers=h_admin,
        json={"clinical_record_version_id": str(ver_a_id), "command_text": "Change dosage"},
    ).status_code == 403

    # 6. CLINIC_ADMIN can create a consultation in its own clinic (201)
    cons_new = client.post(
        "/api/v2/clinics/current/consultations",
        headers=h_admin,
        json={"patient_id": body["patient_id"], "consultation_type": "OPD"},
    )
    assert cons_new.status_code == 201, cons_new.text
    assert cons_new.json()["clinic_id"] == str(admin_env["c1"].id)

    # 7. CLINIC_ADMIN cannot create a consultation for another clinic's patient (404)
    assert client.post(
        "/api/v2/clinics/current/consultations",
        headers=h_admin,
        json={"patient_id": str(pat_b_id), "consultation_type": "OPD"},
    ).status_code == 404

    # 8. READ_ONLY_AUDITOR cannot create consultations (403)
    assert client.post(
        "/api/v2/clinics/current/consultations",
        headers=h_auditor,
        json={"patient_id": body["patient_id"], "consultation_type": "OPD"},
    ).status_code == 403

    # 9. Clinical note writing (speaker-mapping / reminder) remains unavailable to CLINIC_ADMIN (403)
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons_a_id}/speaker-mapping",
        headers=h_admin,
        json={
            "consent_token": "unused",
            "mappings": [{"speaker_id": "spk_0", "role": "DOCTOR", "confirmed": True}],
            "segment_overrides": [],
            "clinician_confirmed": True,
        },
    ).status_code == 403
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons_a_id}/reminders",
        headers=h_admin,
        json={
            "clinical_record_version_id": str(ver_a_id),
            "reminder_type": "FOLLOW_UP",
            "channel": "PWA_PUSH",
            "title": "Blocked",
            "schedule_text": "Tomorrow",
            "idempotency_key": "admin-block-1",
        },
    ).status_code == 403

    # 10. DOCTOR can perform CLINIC_ADMIN operations (register patient, create consultation)
    #     within its own clinic AND cannot access Clinic B's patient (404 / 403 on spoofed header)
    h_doc_a = admin_env["headers"]("doc_a", admin_env["c1"].id)
    h_doc_spoof_b = admin_env["headers"]("doc_a", admin_env["c2"].id)
    doc_reg = client.post(
        "/api/v2/clinics/current/patients",
        headers=h_doc_a,
        json={"full_name": "Doctor Registered Patient", "preferred_language": "kn"},
    )
    assert doc_reg.status_code == 201, doc_reg.text
    doc_cons = client.post(
        "/api/v2/clinics/current/consultations",
        headers=h_doc_a,
        json={"patient_id": doc_reg.json()["patient_id"], "consultation_type": "OPD"},
    )
    assert doc_cons.status_code == 201, doc_cons.text
    assert client.get(
        f"/api/v2/clinics/current/patients/{pat_b_id}",
        headers=h_doc_a,
    ).status_code == 404
    assert client.get(
        f"/api/v2/clinics/current/patients/{pat_b_id}",
        headers=h_doc_spoof_b,
    ).status_code == 403
