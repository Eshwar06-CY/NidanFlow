"""End-to-end tests for NF-INNOVATION-02 (Multilingual Patient Understanding),
NF-INNOVATION-03 (Patient Continuity Portal), and NF-INNOVATION-04 (Medication & Follow-up Reminders).

Runs on an isolated in-memory SQLite database so live PostgreSQL is never touched.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from config import settings
from db.models import (
    Base,
    Clinic,
    ClinicMembership,
    ClinicalRecordVersion,
    Consultation,
    Organization,
    Patient,
    PatientAccount,
    PrescriptionItem,
    User,
    UserSession,
)
from db.repositories import CONSENT_TYPE_PURPOSES, TenantScopedRepository
from db.session import get_db_session
from main import app
from routes import tenant_clinical as tenant_routes
from services.auth import context as auth_context, dependencies as auth_deps
from services.auth.base import StaffRole, TenantContext
from services.auth.jwt_verifier import hash_opaque_token, issue_access_token


@pytest.fixture()
def e2e_env(monkeypatch):
    monkeypatch.setattr(settings, "AUTH_JWT_SECRET", "test-secret-key-for-innovation-e2e-tests-32b")
    monkeypatch.setattr(settings, "AUTH_JWT_ISSUER", "nidanflow-test")
    monkeypatch.setattr(settings, "AUTH_JWT_AUDIENCE", "nidanflow-api-test")
    monkeypatch.setattr(settings, "DATABASE_URL", "")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")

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
        org = Organization(name="Innov Org", organization_type="CLINIC_GROUP", status="ACTIVE")
        s.add(org)
        s.flush()
        clinic = Clinic(organization_id=org.id, name="Innov Clinic", clinic_code="INN1", status="ACTIVE")
        s.add(clinic)
        s.flush()

        doc = User(email="doc@innov.local", full_name="Dr Innov", password_hash="$argon2id$test", account_status="ACTIVE")
        s.add(doc)
        s.flush()
        mem = ClinicMembership(clinic_id=clinic.id, user_id=doc.id, role="DOCTOR", status="ACTIVE")
        us = UserSession(
            user_id=doc.id,
            token_hash=hash_opaque_token(f"ref-innov-{doc.id}"),
            token_family_id=uuid.uuid4(),
            expires_at=datetime.now(timezone.utc) + timedelta(hours=2),
        )
        pat_a = Patient(patient_reference="PAT-INN-A", full_name="Asha Rao", preferred_language="kn")
        pat_b = Patient(patient_reference="PAT-INN-B", full_name="Ravi Kumar", preferred_language="hi")
        s.add_all([mem, us, pat_a, pat_b])
        s.flush()

        cons_approved = Consultation(
            clinic_id=clinic.id,
            patient_id=pat_a.id,
            primary_doctor_user_id=doc.id,
            consultation_status="IN_REVIEW",
            consultation_type="AMBIENT_RECORDED",
        )
        cons_draft = Consultation(
            clinic_id=clinic.id,
            patient_id=pat_a.id,
            primary_doctor_user_id=doc.id,
            consultation_status="DRAFT",
            consultation_type="AMBIENT_RECORDED",
        )
        cons_other_patient = Consultation(
            clinic_id=clinic.id,
            patient_id=pat_b.id,
            primary_doctor_user_id=doc.id,
            consultation_status="IN_REVIEW",
            consultation_type="AMBIENT_RECORDED",
        )
        s.add_all([cons_approved, cons_draft, cons_other_patient])
        s.flush()

        ver_a = ClinicalRecordVersion(
            clinic_id=clinic.id,
            consultation_id=cons_approved.id,
            version_number=1,
            record_status="DRAFT",
            chief_complaint="Acidity",
            clinical_assessment="Mild gastritis",
            vitals_json={"bp": "120/80"},
            follow_up="Review in 5 days",
            lifestyle_advice="Avoid spicy food",
            patient_summary_json={
                "language": "kn",
                "localized_text": "ನಿಮಗೆ ಸೌಮ್ಯ ಗ್ಯಾಸ್ಟ್ರೈಟಿಸ್ ಇದೆ. ಪ್ಯಾಂಟೋಪ್ರಜೋಲ್ 40mg ತೆಗೆದುಕೊಳ್ಳಿ.",
                "english_text": "You have mild gastritis. Take Pantoprazole 40mg once daily for 5 days.",
            },
            prescription_intent="PRESCRIBED",
            speaker_mapping_confirmed=True,
        )
        ver_draft = ClinicalRecordVersion(
            clinic_id=clinic.id,
            consultation_id=cons_draft.id,
            version_number=1,
            record_status="DRAFT",
            chief_complaint="Unapproved draft complaint",
            prescription_intent="NOT_YET_DOCUMENTED",
        )
        ver_b = ClinicalRecordVersion(
            clinic_id=clinic.id,
            consultation_id=cons_other_patient.id,
            version_number=1,
            record_status="DRAFT",
            chief_complaint="Patient B secret complaint",
            prescription_intent="NO_MEDICATION_PRESCRIBED",
        )
        s.add_all([ver_a, ver_draft, ver_b])
        s.flush()

        rx_verified = PrescriptionItem(
            clinic_id=clinic.id,
            clinical_record_version_id=ver_a.id,
            medicine_name="Pantoprazole",
            dosage="40mg",
            frequency="once daily",
            duration="5 days",
            validation_status="VERIFIED",
            uncertain=False,
            source_type="AI_EXTRACTED",
        )
        rx_uncertain = PrescriptionItem(
            clinic_id=clinic.id,
            clinical_record_version_id=ver_a.id,
            medicine_name="Ambiguous Syrup",
            validation_status="NEEDS_REVIEW",
            uncertain=True,
            source_type="AI_EXTRACTED",
        )
        s.add_all([rx_verified, rx_uncertain])
        s.flush()

        ctx_doc = TenantContext(
            user_id=doc.id,
            organization_id=org.id,
            clinic_id=clinic.id,
            role=StaffRole.DOCTOR,
            membership_id=mem.id,
        )
        TenantScopedRepository.approve_clinical_record_version(s, ctx_doc, cons_approved.id, ver_a.id)
        TenantScopedRepository.approve_clinical_record_version(s, ctx_doc, cons_other_patient.id, ver_b.id)
        s.commit()

        staff_tok = issue_access_token(user_id=doc.id, session_id=us.id, email=doc.email)
        staff_headers = {"Authorization": f"Bearer {staff_tok}", "X-Clinic-Id": str(clinic.id)}

    def _override_db():
        with SessionLocal() as db:
            yield db

    app.dependency_overrides[get_db_session] = _override_db
    try:
        with TestClient(app) as client:
            yield {
                "client": client,
                "SessionLocal": SessionLocal,
                "staff_headers": staff_headers,
                "cons_approved": cons_approved,
                "cons_draft": cons_draft,
                "cons_other_patient": cons_other_patient,
                "ver_a": ver_a,
                "ver_draft": ver_draft,
                "rx_verified": rx_verified,
                "rx_uncertain": rx_uncertain,
            }
    finally:
        app.dependency_overrides.pop(get_db_session, None)
        engine.dispose()


def test_innovation_02_03_04_full_flow(e2e_env):
    client = e2e_env["client"]
    h_doc = e2e_env["staff_headers"]
    cons_id = e2e_env["cons_approved"].id
    ver_id = e2e_env["ver_a"].id
    ver_draft_id = e2e_env["ver_draft"].id
    cons_draft_id = e2e_env["cons_draft"].id

    # --- Package 02: Multilingual Patient Understanding ---
    rec_tok = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/consent",
        headers=h_doc,
        json={"consent_type": "RECORDING", "decision": "GRANTED", "purpose": CONSENT_TYPE_PURPOSES["RECORDING"]},
    ).json()["consent_token"]
    audio_tok = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/consent",
        headers=h_doc,
        json={
            "consent_type": "PATIENT_AUDIO_SUMMARY",
            "decision": "GRANTED",
            "purpose": CONSENT_TYPE_PURPOSES["PATIENT_AUDIO_SUMMARY"],
        },
    ).json()["consent_token"]

    # Recording consent cannot authorize patient explanation (403)
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/patient-explanation",
        headers=h_doc,
        json={"clinical_record_version_id": str(ver_id), "consent_token": rec_tok, "language": "kn"},
    ).status_code == 403

    # Unapproved draft cannot generate patient explanation (403)
    draft_audio_tok = client.post(
        f"/api/v2/clinics/current/consultations/{cons_draft_id}/consent",
        headers=h_doc,
        json={
            "consent_type": "PATIENT_AUDIO_SUMMARY",
            "decision": "GRANTED",
            "purpose": CONSENT_TYPE_PURPOSES["PATIENT_AUDIO_SUMMARY"],
        },
    ).json()["consent_token"]
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons_draft_id}/patient-explanation",
        headers=h_doc,
        json={"clinical_record_version_id": str(ver_draft_id), "consent_token": draft_audio_tok, "language": "en"},
    ).status_code == 403

    # Valid Kannada & English explanations strictly from approved record
    exp_kn = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/patient-explanation",
        headers=h_doc,
        json={"clinical_record_version_id": str(ver_id), "consent_token": audio_tok, "language": "kn"},
    )
    assert exp_kn.status_code == 200, exp_kn.text
    assert "ಪ್ಯಾಂಟೋಪ್ರಜೋಲ್" in exp_kn.json()["explanation_text"]
    assert "Pantoprazole 40mg" in exp_kn.json()["english_reference"]

    exp_en = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/patient-explanation",
        headers=h_doc,
        json={"clinical_record_version_id": str(ver_id), "consent_token": audio_tok, "language": "en"},
    )
    assert exp_en.status_code == 200
    assert "Pantoprazole 40mg" in exp_en.json()["explanation_text"]

    # --- Package 04: Medication & Follow-up Reminder MVP ---
    # Uncertain prescription blocked (400)
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/reminders",
        headers=h_doc,
        json={
            "clinical_record_version_id": str(ver_id),
            "reminder_type": "MEDICATION",
            "channel": "PWA_PUSH",
            "title": "Ambiguous Syrup",
            "schedule_text": "Take as directed",
            "idempotency_key": "rem-uncertain-1",
            "prescription_item_id": str(e2e_env["rx_uncertain"].id),
        },
    ).status_code == 400

    # Verified medication PWA reminder succeeds and is idempotent
    rem1 = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/reminders",
        headers=h_doc,
        json={
            "clinical_record_version_id": str(ver_id),
            "reminder_type": "MEDICATION",
            "channel": "PWA_PUSH",
            "title": "Pantoprazole 40mg",
            "schedule_text": "Once daily for 5 days",
            "idempotency_key": "rem-panto-1",
            "prescription_item_id": str(e2e_env["rx_verified"].id),
        },
    )
    assert rem1.status_code == 200, rem1.text
    assert rem1.json()["status"] == "SCHEDULED"
    assert rem1.json()["duplicate_reused"] is False

    rem1_dup = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/reminders",
        headers=h_doc,
        json={
            "clinical_record_version_id": str(ver_id),
            "reminder_type": "MEDICATION",
            "channel": "PWA_PUSH",
            "title": "Pantoprazole 40mg",
            "schedule_text": "Once daily for 5 days",
            "idempotency_key": "rem-panto-1",
        },
    )
    assert rem1_dup.status_code == 200
    assert rem1_dup.json()["id"] == rem1.json()["id"]
    assert rem1_dup.json()["duplicate_reused"] is True

    # WhatsApp reminder requires WHATSAPP_COMMUNICATION consent and never fakes delivery
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/reminders",
        headers=h_doc,
        json={
            "clinical_record_version_id": str(ver_id),
            "reminder_type": "FOLLOW_UP",
            "channel": "WHATSAPP",
            "title": "Follow-up visit",
            "schedule_text": "Review in 5 days",
            "idempotency_key": "rem-wa-1",
        },
    ).status_code == 403

    wa_tok = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/consent",
        headers=h_doc,
        json={
            "consent_type": "WHATSAPP_COMMUNICATION",
            "decision": "GRANTED",
            "purpose": CONSENT_TYPE_PURPOSES["WHATSAPP_COMMUNICATION"],
        },
    ).json()["consent_token"]
    rem_wa = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/reminders",
        headers=h_doc,
        json={
            "clinical_record_version_id": str(ver_id),
            "reminder_type": "FOLLOW_UP",
            "channel": "WHATSAPP",
            "title": "Follow-up visit",
            "schedule_text": "Review in 5 days",
            "idempotency_key": "rem-wa-1",
            "consent_token": wa_tok,
        },
    )
    assert rem_wa.status_code == 200
    assert rem_wa.json()["status"] == "PENDING_PROVIDER"
    assert rem_wa.json()["provider_configured"] is False

    # Cancel follow-up reminder
    cancel_resp = client.post(
        f"/api/v2/clinics/current/reminders/{rem_wa.json()['id']}/cancel",
        headers=h_doc,
    )
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "CANCELLED"

    # --- Package 03: Patient Continuity Portal & Strict Ownership ---
    # Staff token rejected on patient endpoints (401/403)
    assert client.get("/api/v2/patient/me", headers=h_doc).status_code in (401, 403)

    # Register & login Patient A using a clinic-issued single-use activation token (AUD-001)
    import hashlib, secrets
    from db.models import PatientActivationToken
    raw_act = secrets.token_urlsafe(32)
    with e2e_env["SessionLocal"]() as s:
        cons_a = e2e_env["cons_approved"]
        s.add(
            PatientActivationToken(
                clinic_id=cons_a.clinic_id,
                patient_id=cons_a.patient_id,
                token_hash=hashlib.sha256(raw_act.encode("utf-8")).hexdigest(),
                created_by_user_id=cons_a.primary_doctor_user_id,
                expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
            )
        )
        s.commit()

    reg = client.post(
        "/api/v2/patient/auth/register",
        json={
            "patient_reference": "PAT-INN-A",
            "activation_token": raw_act,
            "email": "asha@example.com",
            "password": "SafePassword123!",
        },
    )
    assert reg.status_code == 201, reg.text
    pat_tok = reg.json()["access_token"]
    h_pat = {"Authorization": f"Bearer {pat_tok}"}

    # Patient token cannot access staff clinic routes (401/403)
    assert client.get("/api/v2/clinics/current/consultations", headers=h_pat).status_code in (401, 403)

    # Patient A sees ONLY Patient A's approved consultation (never draft, never Patient B)
    visits = client.get("/api/v2/patient/consultations", headers=h_pat)
    assert visits.status_code == 200, visits.text
    visit_items = visits.json()["items"]
    assert len(visit_items) == 1
    assert visit_items[0]["consultation_id"] == str(cons_id)
    assert visit_items[0]["chief_complaint"] == "Acidity"
    assert "synced_at" in visits.json()

    # Patient A sees ONLY Patient A's reminders
    rems = client.get("/api/v2/patient/reminders", headers=h_pat)
    assert rems.status_code == 200
    assert len(rems.json()["items"]) == 2
    assert "synced_at" in rems.json()

    # Revoking PatientAccount immediately blocks access (401)
    with e2e_env["SessionLocal"]() as s:
        acc = s.execute(select(PatientAccount).where(PatientAccount.email == "asha@example.com")).scalar_one()
        acc.status = "REVOKED"
        s.commit()
    assert client.get("/api/v2/patient/consultations", headers=h_pat).status_code == 401
