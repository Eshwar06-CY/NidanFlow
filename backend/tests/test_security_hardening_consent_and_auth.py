"""Comprehensive security-hardening verification for:
- Task A: Doctor-only correction authorization (transcribe, interpret, apply, repo layer)
- Task B: Recipient-aware communication idempotency & isolation
- Task C: Distinct purpose-specific patient consent governance (synthesis, channels, caregiver)

Runs on an isolated in-memory SQLite database so live PostgreSQL is never touched.
"""
from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import io
import uuid
import wave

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
    ClinicalApproval,
    ClinicalRecordVersion,
    CommunicationRecord,
    ConsentEvent,
    Consultation,
    ConsultationArtifact,
    Organization,
    Patient,
    PrescriptionItem,
    User,
    UserSession,
)
from db.repositories import CONSENT_TYPE_PURPOSES, TenantScopedRepository
from db.session import get_db_session
from main import app
from routes import tenant_clinical as tenant_routes
from schemas.consultation import SynthesisResponse
from schemas.correction import CommandAction, InterpretationStatus, PatchCommand
from schemas.speech import SpeechTranscriptionResponse
from services.auth import context as auth_context, dependencies as auth_deps
from services.auth.base import AuthorizationError, StaffRole, TenantContext
from services.auth.jwt_verifier import hash_opaque_token, issue_access_token


def _make_wav_bytes(duration_seconds: float = 0.5, sample_rate: int = 8000) -> bytes:
    buf = io.BytesIO()
    n_frames = int(sample_rate * duration_seconds)
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * n_frames)
    return buf.getvalue()


@pytest.fixture()
def sec_env(monkeypatch):
    monkeypatch.setattr(settings, "AUTH_JWT_SECRET", "test-secret-key-for-sec-hardening-tests-32b")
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
        org = Organization(name="Sec Org", organization_type="CLINIC_GROUP", status="ACTIVE")
        s.add(org)
        s.flush()
        c1 = Clinic(organization_id=org.id, name="Clinic One", clinic_code="SEC1", status="ACTIVE")
        c2 = Clinic(organization_id=org.id, name="Clinic Two", clinic_code="SEC2", status="ACTIVE")
        s.add_all([c1, c2])
        s.flush()

        now = datetime.now(timezone.utc)
        users = {}
        memberships = {}
        sessions = {}
        for key, email, role, clinic, status in (
            ("doc1", "doc1@sec.local", "DOCTOR", c1, "ACTIVE"),
            ("doc2", "doc2@sec.local", "DOCTOR", c2, "ACTIVE"),
            ("staff1", "staff1@sec.local", "CLINICAL_STAFF", c1, "ACTIVE"),
            ("rec1", "rec1@sec.local", "RECEPTIONIST", c1, "ACTIVE"),
            ("admin1", "admin1@sec.local", "CLINIC_ADMIN", c1, "ACTIVE"),
            ("inactive1", "inactive1@sec.local", "DOCTOR", c1, "INACTIVE"),
        ):
            u = User(email=email, full_name=key, password_hash="$argon2id$test", account_status="ACTIVE")
            s.add(u)
            s.flush()
            m = ClinicMembership(clinic_id=clinic.id, user_id=u.id, role=role, status=status)
            us = UserSession(
                user_id=u.id,
                token_hash=hash_opaque_token(f"ref-{key}-{u.id}"),
                token_family_id=uuid.uuid4(),
                expires_at=now + timedelta(hours=2),
            )
            s.add_all([m, us])
            s.flush()
            users[key] = u
            memberships[key] = m
            sessions[key] = us

        pat1 = Patient(patient_reference="PAT-SEC-1", full_name="Patient One", preferred_language="kn")
        pat2 = Patient(patient_reference="PAT-SEC-2", full_name="Patient Two", preferred_language="en")
        s.add_all([pat1, pat2])
        s.flush()

        cons1 = Consultation(
            clinic_id=c1.id,
            patient_id=pat1.id,
            primary_doctor_user_id=users["doc1"].id,
            consultation_status="IN_REVIEW",
            consultation_type="AMBIENT_RECORDED",
        )
        cons1_other = Consultation(
            clinic_id=c1.id,
            patient_id=pat2.id,
            primary_doctor_user_id=users["doc1"].id,
            consultation_status="IN_REVIEW",
            consultation_type="AMBIENT_RECORDED",
        )
        cons2 = Consultation(
            clinic_id=c2.id,
            patient_id=pat2.id,
            primary_doctor_user_id=users["doc2"].id,
            consultation_status="IN_REVIEW",
            consultation_type="AMBIENT_RECORDED",
        )
        s.add_all([cons1, cons1_other, cons2])
        s.flush()

        ver1 = ClinicalRecordVersion(
            clinic_id=c1.id,
            consultation_id=cons1.id,
            version_number=1,
            record_status="DRAFT",
            chief_complaint="Acidity",
            clinical_assessment="Mild gastritis",
            vitals_json={"bp": "120/80"},
            patient_summary_json={
                "language": "en",
                "localized_text": "Take Pantoprazole 40mg daily for 5 days.",
                "english_text": "Take Pantoprazole 40mg daily for 5 days.",
            },
            prescription_intent="PRESCRIBED",
            speaker_mapping_confirmed=True,
        )
        s.add(ver1)
        s.flush()

        rx1 = PrescriptionItem(
            clinic_id=c1.id,
            clinical_record_version_id=ver1.id,
            medicine_name="Pantoprazole",
            dosage="40mg",
            frequency="once daily",
            duration="5 days",
            validation_status="VERIFIED",
            uncertain=False,
            source_type="AI_EXTRACTED",
        )
        s.add(rx1)
        s.flush()

        ctx_d1 = TenantContext(
            user_id=users["doc1"].id,
            organization_id=org.id,
            clinic_id=c1.id,
            role=StaffRole.DOCTOR,
            membership_id=memberships["doc1"].id,
        )
        app1 = TenantScopedRepository.approve_clinical_record_version(
            s, ctx_d1, cons1.id, ver1.id
        )
        s.commit()

    def _headers(key: str, clinic_id: uuid.UUID | None = None, extra: dict[str, str] | None = None) -> dict[str, str]:
        u = users[key]
        us = sessions[key]
        tok = issue_access_token(user_id=u.id, session_id=us.id, email=u.email)
        h = {
            "Authorization": f"Bearer {tok}",
            "X-Clinic-Id": str(clinic_id or (c2.id if key == "doc2" else c1.id)),
        }
        if extra:
            h.update(extra)
        return h

    def _override_db():
        with SessionLocal() as db:
            yield db

    app.dependency_overrides[get_db_session] = _override_db
    try:
        with TestClient(app) as client:
            yield {
                "client": client,
                "SessionLocal": SessionLocal,
                "org": org,
                "c1": c1,
                "c2": c2,
                "users": users,
                "memberships": memberships,
                "cons1": cons1,
                "cons1_other": cons1_other,
                "cons2": cons2,
                "ver1": ver1,
                "app1": app1,
                "headers": _headers,
                "ctx_d1": ctx_d1,
            }
    finally:
        app.dependency_overrides.pop(get_db_session, None)
        engine.dispose()


def _grant_consent(
    client: TestClient,
    headers: dict[str, str],
    cons_id: uuid.UUID,
    consent_type: str,
    *,
    decision: str = "GRANTED",
    recipient_contact_reference: str | None = None,
    ttl_seconds: int = 3600,
) -> dict:
    payload = {
        "consent_type": consent_type,
        "decision": decision,
        "purpose": CONSENT_TYPE_PURPOSES[consent_type],
        "ttl_seconds": ttl_seconds,
    }
    if recipient_contact_reference is not None:
        payload["recipient_contact_reference"] = recipient_contact_reference
    resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/consent",
        headers=headers,
        json=payload,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_task_a_doctor_only_correction_authorization(sec_env, monkeypatch):
    client = sec_env["client"]
    h = sec_env["headers"]
    cons1_id = sec_env["cons1"].id
    ver1_id = sec_env["ver1"].id

    async def _mock_stt(self, *args, **kwargs):
        return SpeechTranscriptionResponse(
            transcript="Change Pantoprazole dosage to 20mg",
            detected_language="en-IN",
            provider="mock",
            processing_mode="live",
            processing_status="COMPLETED",
        )

    cmd = PatchCommand(
        command_id="cmd-auth-1",
        action=CommandAction.CHANGE_DOSAGE,
        target_entity="Pantoprazole",
        target_field="dosage",
        target_index=0,
        current_value="40mg",
        proposed_value="20mg",
        source_command_text="Change Pantoprazole dosage to 20mg",
        interpretation_status=InterpretationStatus.READY_FOR_CONFIRMATION,
        requires_confirmation=True,
    )

    async def _mock_interpret(self, *args, **kwargs):
        return cmd

    monkeypatch.setattr(tenant_routes.SarvamSTTProvider, "transcribe", _mock_stt)
    monkeypatch.setattr(tenant_routes.VoiceCorrectionInterpreter, "interpret", _mock_interpret)

    # Unauthenticated -> 401
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons1_id}/correction/transcribe",
        files={"file": ("c.wav", _make_wav_bytes(), "audio/wav")},
    ).status_code == 401
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons1_id}/correction/interpret",
        json={"clinical_record_version_id": str(ver1_id), "command_text": "test"},
    ).status_code == 401
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons1_id}/correction/apply",
        json={"original_record_version_id": str(ver1_id), "command": cmd.model_dump(mode="json"), "clinician_confirmed": True},
    ).status_code == 401

    # Non-doctor roles & inactive membership -> 403 (even if client supplies spoofed X-Role header)
    for key in ("staff1", "rec1", "admin1", "inactive1"):
        hdrs = h(key, extra={"X-Role": "DOCTOR"})
        assert client.post(
            f"/api/v2/clinics/current/consultations/{cons1_id}/correction/transcribe",
            headers=hdrs,
            files={"file": ("c.wav", _make_wav_bytes(), "audio/wav")},
        ).status_code == 403, f"transcribe should reject {key}"
        assert client.post(
            f"/api/v2/clinics/current/consultations/{cons1_id}/correction/interpret",
            headers=hdrs,
            json={"clinical_record_version_id": str(ver1_id), "command_text": "Change dosage"},
        ).status_code == 403, f"interpret should reject {key}"
        assert client.post(
            f"/api/v2/clinics/current/consultations/{cons1_id}/correction/apply",
            headers=hdrs,
            json={
                "original_record_version_id": str(ver1_id),
                "command": cmd.model_dump(mode="json"),
                "clinician_confirmed": True,
                "role": "DOCTOR",
            },
        ).status_code == 403, f"apply should reject {key}"

    # Repository-layer defense-in-depth rejects non-doctor
    with sec_env["SessionLocal"]() as s:
        staff_ctx = TenantContext(
            user_id=sec_env["users"]["staff1"].id,
            organization_id=sec_env["org"].id,
            clinic_id=sec_env["c1"].id,
            role=StaffRole.CLINICAL_STAFF,
            membership_id=sec_env["memberships"]["staff1"].id,
        )
        with pytest.raises(AuthorizationError):
            TenantScopedRepository.apply_correction_create_version(
                s,
                staff_ctx,
                consultation_id=cons1_id,
                original_version_id=ver1_id,
                correction_type="CHANGE_DOSAGE",
                affected_field="dosage",
            )

    # Doctor succeeds on all 3 endpoints
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons1_id}/correction/transcribe",
        headers=h("doc1"),
        files={"file": ("c.wav", _make_wav_bytes(), "audio/wav")},
    ).status_code == 200
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons1_id}/correction/interpret",
        headers=h("doc1"),
        json={"clinical_record_version_id": str(ver1_id), "command_text": "Change dosage"},
    ).status_code == 200
    apply_resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons1_id}/correction/apply",
        headers=h("doc1"),
        json={"original_record_version_id": str(ver1_id), "command": cmd.model_dump(mode="json"), "clinician_confirmed": True},
    )
    assert apply_resp.status_code == 200, apply_resp.text


def test_task_b_communication_idempotency_and_recipient_isolation(sec_env):
    client = sec_env["client"]
    h_doc1 = sec_env["headers"]("doc1")
    h_doc2 = sec_env["headers"]("doc2")
    cons1_id = sec_env["cons1"].id
    ver1_id = sec_env["ver1"].id

    wa_tok = _grant_consent(client, h_doc1, cons1_id, "WHATSAPP_COMMUNICATION")["consent_token"]
    sms_tok = _grant_consent(client, h_doc1, cons1_id, "SMS_COMMUNICATION")["consent_token"]

    # 1. Null recipient_contact_reference repeated -> idempotent
    r_null_1 = client.post(
        f"/api/v2/clinics/current/consultations/{cons1_id}/communications",
        headers=h_doc1,
        json={
            "clinical_record_version_id": str(ver1_id),
            "consent_token": wa_tok,
            "communication_channel": "WHATSAPP",
            "language_code": "kn",
            "recipient_type": "PATIENT",
        },
    )
    assert r_null_1.status_code == 200, r_null_1.text
    assert r_null_1.json()["duplicate_reused"] is False
    assert r_null_1.json()["status"] == "HANDOFF_INITIATED"

    r_null_2 = client.post(
        f"/api/v2/clinics/current/consultations/{cons1_id}/communications",
        headers=h_doc1,
        json={
            "clinical_record_version_id": str(ver1_id),
            "consent_token": wa_tok,
            "communication_channel": "WHATSAPP",
            "language_code": "kn",
            "recipient_type": "PATIENT",
        },
    )
    assert r_null_2.status_code == 200
    assert r_null_2.json()["id"] == r_null_1.json()["id"]
    assert r_null_2.json()["duplicate_reused"] is True

    # 2. Explicit recipient A does NOT reuse null recipient
    r_a1 = client.post(
        f"/api/v2/clinics/current/consultations/{cons1_id}/communications",
        headers=h_doc1,
        json={
            "clinical_record_version_id": str(ver1_id),
            "consent_token": wa_tok,
            "communication_channel": "WHATSAPP",
            "language_code": "kn",
            "recipient_type": "PATIENT",
            "recipient_contact_reference": "patient-wa-ref-A",
        },
    )
    assert r_a1.status_code == 200
    assert r_a1.json()["id"] != r_null_1.json()["id"]
    assert r_a1.json()["duplicate_reused"] is False
    assert "patient-wa-ref-A" not in r_a1.text

    # 3. Same recipient A repeated -> reused
    r_a2 = client.post(
        f"/api/v2/clinics/current/consultations/{cons1_id}/communications",
        headers=h_doc1,
        json={
            "clinical_record_version_id": str(ver1_id),
            "consent_token": wa_tok,
            "communication_channel": "WHATSAPP",
            "language_code": "kn",
            "recipient_type": "PATIENT",
            "recipient_contact_reference": "patient-wa-ref-A",
        },
    )
    assert r_a2.status_code == 200
    assert r_a2.json()["id"] == r_a1.json()["id"]
    assert r_a2.json()["duplicate_reused"] is True

    # 4. Different recipient B -> distinct record
    r_b = client.post(
        f"/api/v2/clinics/current/consultations/{cons1_id}/communications",
        headers=h_doc1,
        json={
            "clinical_record_version_id": str(ver1_id),
            "consent_token": wa_tok,
            "communication_channel": "WHATSAPP",
            "language_code": "kn",
            "recipient_type": "PATIENT",
            "recipient_contact_reference": "patient-wa-ref-B",
        },
    )
    assert r_b.status_code == 200
    assert r_b.json()["id"] != r_a1.json()["id"]
    assert r_b.json()["duplicate_reused"] is False

    # 5. Different language -> distinct record
    r_lang = client.post(
        f"/api/v2/clinics/current/consultations/{cons1_id}/communications",
        headers=h_doc1,
        json={
            "clinical_record_version_id": str(ver1_id),
            "consent_token": wa_tok,
            "communication_channel": "WHATSAPP",
            "language_code": "en",
            "recipient_type": "PATIENT",
            "recipient_contact_reference": "patient-wa-ref-A",
        },
    )
    assert r_lang.status_code == 200
    assert r_lang.json()["id"] != r_a1.json()["id"]

    # 6. Different channel -> distinct record
    r_sms = client.post(
        f"/api/v2/clinics/current/consultations/{cons1_id}/communications",
        headers=h_doc1,
        json={
            "clinical_record_version_id": str(ver1_id),
            "consent_token": sms_tok,
            "communication_channel": "SMS",
            "language_code": "kn",
            "recipient_type": "PATIENT",
            "recipient_contact_reference": "patient-wa-ref-A",
        },
    )
    assert r_sms.status_code == 200
    assert r_sms.json()["id"] != r_a1.json()["id"]

    # 7. Cross-clinic -> 404
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons1_id}/communications",
        headers=h_doc2,
        json={
            "clinical_record_version_id": str(ver1_id),
            "consent_token": wa_tok,
            "communication_channel": "WHATSAPP",
            "language_code": "kn",
            "recipient_type": "PATIENT",
        },
    ).status_code == 404

    # Audit metadata never leaks raw recipient_contact_reference
    with sec_env["SessionLocal"]() as s:
        audits = s.execute(select(AuditEvent).where(AuditEvent.action == "COMMUNICATION_HANDOFF_RECORDED")).scalars().all()
        for a in audits:
            blob = str(a.metadata_json)
            assert "patient-wa-ref-A" not in blob
            assert "patient-wa-ref-B" not in blob


def test_task_c_purpose_specific_consent_synthesis_and_caregiver(sec_env, monkeypatch):
    client = sec_env["client"]
    h_doc1 = sec_env["headers"]("doc1")
    h_doc2 = sec_env["headers"]("doc2")
    cons1_id = sec_env["cons1"].id
    cons1_other_id = sec_env["cons1_other"].id
    ver1_id = sec_env["ver1"].id
    approved_text = "Take Pantoprazole 40mg daily for 5 days."

    async def _mock_tts(self, *args, **kwargs):
        return SynthesisResponse(
            audio_base64=base64.b64encode(b"RIFFwav").decode("ascii"),
            content_type="audio/wav",
            language_code="en-IN",
            speaker="anushka",
            provider="mock_tts",
            fallback_recommended=False,
            message="ok",
        )

    monkeypatch.setattr(tenant_routes.SarvamTTSProvider, "synthesize", _mock_tts)

    # 1. Missing consent_token on synthesize -> 422
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons1_id}/synthesize",
        headers=h_doc1,
        json={"clinical_record_version_id": str(ver1_id), "text": approved_text, "language_code": "en-IN"},
    ).status_code == 422

    # 2. Recording consent does NOT authorize synthesis -> 403
    rec_tok = _grant_consent(client, h_doc1, cons1_id, "RECORDING")["consent_token"]
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons1_id}/synthesize",
        headers=h_doc1,
        json={
            "clinical_record_version_id": str(ver1_id),
            "consent_token": rec_tok,
            "text": approved_text,
            "language_code": "en-IN",
        },
    ).status_code == 403

    # 3. Consent belonging to another patient/consultation -> 403
    other_audio_tok = _grant_consent(client, h_doc1, cons1_other_id, "PATIENT_AUDIO_SUMMARY")["consent_token"]
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons1_id}/synthesize",
        headers=h_doc1,
        json={
            "clinical_record_version_id": str(ver1_id),
            "consent_token": other_audio_tok,
            "text": approved_text,
            "language_code": "en-IN",
        },
    ).status_code == 403

    # 4. Valid PATIENT_AUDIO_SUMMARY consent -> 200 & artifact persisted
    audio_tok = _grant_consent(client, h_doc1, cons1_id, "PATIENT_AUDIO_SUMMARY")["consent_token"]
    ok_syn = client.post(
        f"/api/v2/clinics/current/consultations/{cons1_id}/synthesize",
        headers=h_doc1,
        json={
            "clinical_record_version_id": str(ver1_id),
            "consent_token": audio_tok,
            "text": approved_text,
            "language_code": "en-IN",
        },
    )
    assert ok_syn.status_code == 200, ok_syn.text
    assert ok_syn.json()["artifact_id"] is not None

    # 5. Cross-clinic synthesize -> 404
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons1_id}/synthesize",
        headers=h_doc2,
        json={
            "clinical_record_version_id": str(ver1_id),
            "consent_token": audio_tok,
            "text": approved_text,
            "language_code": "en-IN",
        },
    ).status_code == 404

    # 6. Expired consent -> 403
    with sec_env["SessionLocal"]() as s:
        ev = s.execute(
            select(ConsentEvent)
            .where(ConsentEvent.consultation_id == cons1_id, ConsentEvent.consent_type == "PATIENT_AUDIO_SUMMARY")
            .order_by(ConsentEvent.captured_at.desc())
        ).scalars().first()
        ev.expires_at = datetime.now(timezone.utc) - timedelta(seconds=10)
        s.commit()
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons1_id}/synthesize",
        headers=h_doc1,
        json={
            "clinical_record_version_id": str(ver1_id),
            "consent_token": audio_tok,
            "text": approved_text,
            "language_code": "en-IN",
        },
    ).status_code == 403

    # 7. Fresh token revoked mid-flight between TX1 and TX2 -> 403 & NO new artifact
    audio_tok_2 = _grant_consent(client, h_doc1, cons1_id, "PATIENT_AUDIO_SUMMARY")["consent_token"]
    with sec_env["SessionLocal"]() as s:
        before_artifacts = len(s.execute(select(ConsultationArtifact)).scalars().all())

    async def _mock_tts_revoke_midflight(self, *args, **kwargs):
        with sec_env["SessionLocal"]() as s2:
            TenantScopedRepository.record_consent_event(
                s2,
                sec_env["ctx_d1"],
                consultation_id=cons1_id,
                consent_type="PATIENT_AUDIO_SUMMARY",
                decision="REVOKED",
                purpose=CONSENT_TYPE_PURPOSES["PATIENT_AUDIO_SUMMARY"],
            )
            s2.commit()
        return SynthesisResponse(
            audio_base64=base64.b64encode(b"RIFFwav2").decode("ascii"),
            content_type="audio/wav",
            language_code="en-IN",
            speaker="anushka",
            provider="mock_tts",
            fallback_recommended=False,
            message="ok",
        )

    monkeypatch.setattr(tenant_routes.SarvamTTSProvider, "synthesize", _mock_tts_revoke_midflight)
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons1_id}/synthesize",
        headers=h_doc1,
        json={
            "clinical_record_version_id": str(ver1_id),
            "consent_token": audio_tok_2,
            "text": approved_text,
            "language_code": "en-IN",
        },
    ).status_code == 403

    with sec_env["SessionLocal"]() as s:
        after_artifacts = len(s.execute(select(ConsultationArtifact)).scalars().all())
        assert after_artifacts == before_artifacts

    # 8. Channel-specific communication consent & caregiver binding
    wa_tok = _grant_consent(client, h_doc1, cons1_id, "WHATSAPP_COMMUNICATION")["consent_token"]
    # RECORDING token cannot authorize WHATSAPP
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons1_id}/communications",
        headers=h_doc1,
        json={
            "clinical_record_version_id": str(ver1_id),
            "consent_token": rec_tok,
            "communication_channel": "WHATSAPP",
            "language_code": "en",
            "recipient_type": "PATIENT",
        },
    ).status_code == 403
    # WHATSAPP token cannot authorize SMS
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons1_id}/communications",
        headers=h_doc1,
        json={
            "clinical_record_version_id": str(ver1_id),
            "consent_token": wa_tok,
            "communication_channel": "SMS",
            "language_code": "en",
            "recipient_type": "PATIENT",
        },
    ).status_code == 403
    # CAREGIVER without caregiver_consent_token -> 403
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons1_id}/communications",
        headers=h_doc1,
        json={
            "clinical_record_version_id": str(ver1_id),
            "consent_token": wa_tok,
            "communication_channel": "WHATSAPP",
            "language_code": "en",
            "recipient_type": "CAREGIVER",
            "recipient_contact_reference": "caregiver-A",
        },
    ).status_code == 403
    # CAREGIVER token bound to caregiver-A -> blocked for caregiver-B (403)
    cg_tok_a = _grant_consent(
        client, h_doc1, cons1_id, "CAREGIVER_SHARING", recipient_contact_reference="caregiver-A"
    )["consent_token"]
    assert client.post(
        f"/api/v2/clinics/current/consultations/{cons1_id}/communications",
        headers=h_doc1,
        json={
            "clinical_record_version_id": str(ver1_id),
            "consent_token": wa_tok,
            "caregiver_consent_token": cg_tok_a,
            "communication_channel": "WHATSAPP",
            "language_code": "en",
            "recipient_type": "CAREGIVER",
            "recipient_contact_reference": "caregiver-B",
        },
    ).status_code == 403
    # CAREGIVER token bound to caregiver-A -> allowed for caregiver-A (200)
    cg_ok = client.post(
        f"/api/v2/clinics/current/consultations/{cons1_id}/communications",
        headers=h_doc1,
        json={
            "clinical_record_version_id": str(ver1_id),
            "consent_token": wa_tok,
            "caregiver_consent_token": cg_tok_a,
            "communication_channel": "WHATSAPP",
            "language_code": "en",
            "recipient_type": "CAREGIVER",
            "recipient_contact_reference": "caregiver-A",
        },
    )
    assert cg_ok.status_code == 200, cg_ok.text
    assert cg_ok.json()["status"] == "HANDOFF_INITIATED"

    # Raw caregiver contact reference is hashed in consent_events.evidence_reference
    with sec_env["SessionLocal"]() as s:
        cg_ev = s.execute(
            select(ConsentEvent).where(
                ConsentEvent.consultation_id == cons1_id,
                ConsentEvent.consent_type == "CAREGIVER_SHARING",
            )
        ).scalars().first()
        assert cg_ev is not None
        assert cg_ev.evidence_reference is not None
        assert cg_ev.evidence_reference.startswith("recipient_sha256:")
        assert "caregiver-A" not in cg_ev.evidence_reference
