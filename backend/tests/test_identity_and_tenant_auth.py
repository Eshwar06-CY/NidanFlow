"""Identity, RBAC, tenant isolation, background-job context, and RLS unit/API tests."""
from __future__ import annotations

from pathlib import Path
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from db.models import (
    AuditEvent,
    Base,
    ClinicalRecordVersion,
    Clinic,
    ClinicMembership,
    ClinicPatient,
    Consultation,
    Organization,
    Patient,
    User,
)
from db.repositories import TenantScopedRepository
from db.session import get_db_session
from main import app
from services.auth.base import (
    AuthenticatedIdentity,
    AuthenticationError,
    AuthorizationError,
    AuthVerifier,
    Permission,
    PortalAccessDeferredError,
    ProductActorRole,
    StaffRole,
)
from services.auth.context import resolve_tenant_context
from services.auth.dependencies import get_auth_verifier
from services.auth.job_context import BackgroundJobContext, run_in_tenant_session


class _StubAuthVerifier(AuthVerifier):
    """Test-only stub verifier; never used in production."""

    def __init__(self, tokens: dict[str, AuthenticatedIdentity]) -> None:
        self._tokens = tokens

    def verify_token(self, token: str) -> AuthenticatedIdentity:
        identity = self._tokens.get(token)
        if identity is None:
            raise AuthenticationError("Invalid or expired token.")
        return identity


def _build_sqlite_session_factory():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def _seed_two_clinics(session: Session):
    org = Organization(id=uuid.uuid4(), name="NidanCare Org", organization_type="CLINIC_GROUP", status="ACTIVE")
    clinic_a = Clinic(id=uuid.uuid4(), organization_id=org.id, name="Clinic A", clinic_code="CL-A", status="ACTIVE")
    clinic_b = Clinic(id=uuid.uuid4(), organization_id=org.id, name="Clinic B", clinic_code="CL-B", status="ACTIVE")

    doc_a = User(id=uuid.uuid4(), email="doctor.a@clinic.test", full_name="Dr. A", account_status="ACTIVE")
    rec_a = User(id=uuid.uuid4(), email="reception.a@clinic.test", full_name="Rec A", account_status="ACTIVE")
    staff_a = User(id=uuid.uuid4(), email="staff.a@clinic.test", full_name="Staff A", account_status="ACTIVE")
    doc_b = User(id=uuid.uuid4(), email="doctor.b@clinic.test", full_name="Dr. B", account_status="ACTIVE")
    portal_user = User(id=uuid.uuid4(), email="patient@clinic.test", full_name="Patient User", account_status="ACTIVE")

    session.add_all([org, clinic_a, clinic_b, doc_a, rec_a, staff_a, doc_b, portal_user])
    session.flush()

    session.add_all([
        ClinicMembership(clinic_id=clinic_a.id, user_id=doc_a.id, role=StaffRole.DOCTOR.value, status="ACTIVE"),
        ClinicMembership(clinic_id=clinic_a.id, user_id=rec_a.id, role=StaffRole.RECEPTIONIST.value, status="ACTIVE"),
        ClinicMembership(clinic_id=clinic_a.id, user_id=staff_a.id, role=StaffRole.CLINICAL_STAFF.value, status="ACTIVE"),
        ClinicMembership(clinic_id=clinic_b.id, user_id=doc_b.id, role=StaffRole.DOCTOR.value, status="ACTIVE"),
        ClinicMembership(clinic_id=clinic_a.id, user_id=portal_user.id, role=ProductActorRole.PATIENT.value, status="ACTIVE"),
    ])

    pat_a = Patient(id=uuid.uuid4(), patient_reference="PAT-A1", full_name="Patient Alpha", preferred_language="kn")
    pat_b = Patient(id=uuid.uuid4(), patient_reference="PAT-B1", full_name="Patient Beta", preferred_language="hi")
    session.add_all([pat_a, pat_b])
    session.flush()

    session.add_all([
        ClinicPatient(clinic_id=clinic_a.id, patient_id=pat_a.id, clinic_patient_number="A-001", registration_status="ACTIVE"),
        ClinicPatient(clinic_id=clinic_b.id, patient_id=pat_b.id, clinic_patient_number="B-001", registration_status="ACTIVE"),
    ])
    session.flush()

    cons_a = Consultation(
        id=uuid.uuid4(), clinic_id=clinic_a.id, patient_id=pat_a.id,
        primary_doctor_user_id=doc_a.id, consultation_status="REVIEW", consultation_type="OUTPATIENT",
    )
    cons_b = Consultation(
        id=uuid.uuid4(), clinic_id=clinic_b.id, patient_id=pat_b.id,
        primary_doctor_user_id=doc_b.id, consultation_status="REVIEW", consultation_type="OUTPATIENT",
    )
    session.add_all([cons_a, cons_b])
    session.flush()

    ver_a = ClinicalRecordVersion(
        id=uuid.uuid4(), clinic_id=clinic_a.id, consultation_id=cons_a.id,
        version_number=1, record_status="DRAFT", chief_complaint="Fever", prescription_intent="NOT_YET_DOCUMENTED",
    )
    ver_b = ClinicalRecordVersion(
        id=uuid.uuid4(), clinic_id=clinic_b.id, consultation_id=cons_b.id,
        version_number=1, record_status="DRAFT", chief_complaint="Cough", prescription_intent="NOT_YET_DOCUMENTED",
    )
    session.add_all([ver_a, ver_b])
    session.commit()

    return {
        "clinic_a": clinic_a,
        "clinic_b": clinic_b,
        "doc_a": doc_a,
        "rec_a": rec_a,
        "staff_a": staff_a,
        "doc_b": doc_b,
        "portal_user": portal_user,
        "pat_a": pat_a,
        "pat_b": pat_b,
        "cons_a": cons_a,
        "cons_b": cons_b,
        "ver_a": ver_a,
        "ver_b": ver_b,
    }


def test_unauthenticated_access_is_rejected_401():
    client = TestClient(app)
    resp = client.get(f"/api/v2/clinics/current/patients/{uuid.uuid4()}")
    assert resp.status_code == 401


def test_unauthorized_clinician_approval_blocked_and_patient_portal_deferred(monkeypatch):
    engine, factory = _build_sqlite_session_factory()
    with factory() as s:
        data = _seed_two_clinics(s)

    # Stub PostgreSQL set_config for SQLite unit test
    monkeypatch.setattr("services.auth.context.set_rls_tenant_context", lambda *_args, **_kw: None)

    verifier = _StubAuthVerifier({
        "tok-doc-a": AuthenticatedIdentity(subject="sub-doc-a", email="doctor.a@clinic.test", provider="stub"),
        "tok-rec-a": AuthenticatedIdentity(subject="sub-rec-a", email="reception.a@clinic.test", provider="stub"),
        "tok-staff-a": AuthenticatedIdentity(subject="sub-staff-a", email="staff.a@clinic.test", provider="stub"),
        "tok-portal": AuthenticatedIdentity(subject="sub-pat", email="patient@clinic.test", provider="stub"),
    })

    def _override_db():
        with factory() as sess:
            yield sess

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_auth_verifier] = lambda: verifier
    try:
        client = TestClient(app)
        clinic_a_id = str(data["clinic_a"].id)
        cons_a_id = str(data["cons_a"].id)
        ver_a_id = str(data["ver_a"].id)

        # Receptionist cannot read clinical record or approve
        rec_approve = client.post(
            f"/api/v2/clinics/current/consultations/{cons_a_id}/approve",
            headers={"Authorization": "Bearer tok-rec-a", "X-Clinic-Id": clinic_a_id},
            json={"clinical_record_version_id": ver_a_id, "content_hash": "a" * 64},
        )
        assert rec_approve.status_code == 403

        # Clinical staff cannot approve even if they have note read/write
        staff_approve = client.post(
            f"/api/v2/clinics/current/consultations/{cons_a_id}/approve",
            headers={"Authorization": "Bearer tok-staff-a", "X-Clinic-Id": clinic_a_id},
            json={"clinical_record_version_id": ver_a_id, "content_hash": "a" * 64},
        )
        assert staff_approve.status_code == 403

        # Patient portal role is deferred and rejected on staff endpoints
        portal_resp = client.get(
            f"/api/v2/clinics/current/patients/{data['pat_a'].id}",
            headers={"Authorization": "Bearer tok-portal", "X-Clinic-Id": clinic_a_id},
        )
        assert portal_resp.status_code == 403
        assert "deferred" in portal_resp.json()["detail"].lower()

        # Authenticated DOCTOR in Clinic A succeeds and approval records server-derived user_id
        doc_approve = client.post(
            f"/api/v2/clinics/current/consultations/{cons_a_id}/approve",
            headers={"Authorization": "Bearer tok-doc-a", "X-Clinic-Id": clinic_a_id},
            json={"clinical_record_version_id": ver_a_id, "content_hash": "b" * 64},
        )
        assert doc_approve.status_code == 200
        assert doc_approve.json()["approved_by_user_id"] == str(data["doc_a"].id)

        # Verify audit trail captured both denied and approved events
        with factory() as sess:
            actions = [e.action for e in sess.execute(select(AuditEvent)).scalars().all()]
            assert "CLINICAL_APPROVAL_DENIED" in actions
            assert "CLINICAL_RECORD_APPROVED" in actions
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_cross_clinic_patient_consultation_and_clinical_record_access_blocked(monkeypatch):
    engine, factory = _build_sqlite_session_factory()
    with factory() as s:
        data = _seed_two_clinics(s)

    monkeypatch.setattr("services.auth.context.set_rls_tenant_context", lambda *_args, **_kw: None)

    verifier = _StubAuthVerifier({
        "tok-doc-a": AuthenticatedIdentity(subject="sub-doc-a", email="doctor.a@clinic.test", provider="stub"),
    })

    def _override_db():
        with factory() as sess:
            yield sess

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_auth_verifier] = lambda: verifier
    try:
        client = TestClient(app)
        clinic_a_id = str(data["clinic_a"].id)
        clinic_b_id = str(data["clinic_b"].id)

        # Doctor A attempting to spoof X-Clinic-Id for Clinic B -> 403 Forbidden
        spoof_resp = client.get(
            f"/api/v2/clinics/current/patients/{data['pat_b'].id}",
            headers={"Authorization": "Bearer tok-doc-a", "X-Clinic-Id": clinic_b_id},
        )
        assert spoof_resp.status_code == 403

        # Doctor A in Clinic A requesting Clinic B's patient -> 404 (not in Clinic A)
        cross_pat = client.get(
            f"/api/v2/clinics/current/patients/{data['pat_b'].id}",
            headers={"Authorization": "Bearer tok-doc-a", "X-Clinic-Id": clinic_a_id},
        )
        assert cross_pat.status_code == 404

        # Doctor A in Clinic A requesting Clinic B's consultation -> 404
        cross_cons = client.get(
            f"/api/v2/clinics/current/consultations/{data['cons_b'].id}",
            headers={"Authorization": "Bearer tok-doc-a", "X-Clinic-Id": clinic_a_id},
        )
        assert cross_cons.status_code == 404

        # Doctor A in Clinic A requesting Clinic B's clinical record version -> 404
        cross_ver = client.get(
            f"/api/v2/clinics/current/clinical-records/{data['ver_b'].id}",
            headers={"Authorization": "Bearer tok-doc-a", "X-Clinic-Id": clinic_a_id},
        )
        assert cross_ver.status_code == 404
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_background_job_tenant_context_propagation(monkeypatch):
    engine, factory = _build_sqlite_session_factory()
    recorded_rls: list[str] = []

    monkeypatch.setattr(
        "services.auth.job_context.set_rls_tenant_context",
        lambda _s, cid: recorded_rls.append(f"set:{cid}"),
    )
    monkeypatch.setattr(
        "services.auth.job_context.clear_rls_tenant_context",
        lambda _s: recorded_rls.append("cleared"),
    )

    clinic_id = uuid.uuid4()
    job_ctx = BackgroundJobContext(clinic_id=clinic_id, correlation_id="job-123")

    result = run_in_tenant_session(
        factory,
        job_ctx,
        lambda _sess, ctx: str(ctx.clinic_id),
    )
    assert result == str(clinic_id)
    assert recorded_rls == [f"set:{clinic_id}", "cleared"]
    engine.dispose()


def test_rls_policy_sql_is_fail_closed_when_tenant_context_absent():
    sql_path = Path(__file__).resolve().parents[1] / "db" / "sql" / "rls_tenant_policies.sql"
    content = sql_path.read_text(encoding="utf-8")
    assert "ENABLE ROW LEVEL SECURITY" in content
    assert "FORCE ROW LEVEL SECURITY" in content
    assert "NULLIF(current_setting(''app.current_clinic_id'', true), '''')::uuid" in content
