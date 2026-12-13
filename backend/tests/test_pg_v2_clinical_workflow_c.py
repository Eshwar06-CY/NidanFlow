"""WP-03C.3.3-C: Disposable PostgreSQL integration tests for V2 listing, content hash,
corrections, approval concurrency, approval-gated TTS synthesis, and patient communications.

Executed strictly against a disposable PostgreSQL database via `TEST_PG_DATABASE_URL` as `nidanflow_app`.
Never falls back to `DATABASE_URL` and explicitly rejects the live `nidanflow` database.
"""
from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import io
import os
import threading
from urllib.parse import urlparse
import uuid
import wave

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from config import settings
from db.models import (
    ClinicalApproval,
    ClinicalProvenance,
    ClinicalRecordVersion,
    CommunicationRecord,
    ConsultationArtifact,
)
from db.session import _attach_pool_reset_listener, get_db_session
from main import app
from routes import tenant_clinical as tenant_routes
from schemas.consultation import GeminiClinicalExtraction, SynthesisResponse
from schemas.correction import (
    CommandAction,
    InterpretationStatus,
    PatchCommand,
)
from schemas.prescription import (
    AttributedVitalReading,
    ExtractedPrescriptionItem,
    PrescriptionIntent,
    VitalsDetected,
)
from schemas.speaker import AttributionStatus, ClinicalProvenance as SchemaClinicalProvenance, SpeakerRole
from schemas.speech import SpeechTranscriptionResponse, TranscriptSegment as SpeechTranscriptSegment
from services.auth import dependencies as auth_deps
from services.auth.jwt_verifier import hash_opaque_token, issue_access_token
from services.auth.rls import set_rls_tenant_context, set_rls_user_context
from services.exceptions import ProviderNotConfiguredError


def _validate_test_pg_url(raw_url: str) -> str:
    url = (raw_url or "").strip()
    if not url or not url.startswith("postgres"):
        pytest.skip("TEST_PG_DATABASE_URL is not set; WP-03C.3.3-C PG tests require disposable DB.")
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://") and "+psycopg" not in url:
        url = "postgresql+psycopg://" + url[len("postgresql://"):]

    parsed = urlparse(url.replace("postgresql+psycopg://", "postgresql://"))
    db_name = (parsed.path or "").lstrip("/").lower()
    if not db_name or db_name == "nidanflow":
        raise RuntimeError(f"Refusing to run WP-03C.3.3-C PG tests against '{db_name or '<empty>'}'.")
    return url


@pytest.fixture(scope="module")
def app_engine():
    url = _validate_test_pg_url(os.getenv("TEST_PG_DATABASE_URL", ""))
    eng = _attach_pool_reset_listener(
        create_engine(url, pool_size=6, max_overflow=4, pool_pre_ping=True, future=True)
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
    staff1_id = uuid.uuid4()
    m1_id = uuid.uuid4()
    m2_id = uuid.uuid4()
    m_staff_id = uuid.uuid4()
    s1_id = uuid.uuid4()
    s2_id = uuid.uuid4()
    s_staff_id = uuid.uuid4()

    d1_email = f"v2c-doc1-{d1_id.hex[:6]}@test.local"
    d2_email = f"v2c-doc2-{d2_id.hex[:6]}@test.local"
    staff1_email = f"v2c-staff1-{staff1_id.hex[:6]}@test.local"

    with Session(app_engine) as s:
        s.execute(
            text("INSERT INTO organizations (id, name, organization_type, status) VALUES (:id, :n, 'CLINIC_GROUP', 'ACTIVE')"),
            {"id": str(org_id), "n": f"V2C Org {org_id.hex[:6]}"},
        )
        for cid, cname in ((c1_id, "V2C Clinic One"), (c2_id, "V2C Clinic Two")):
            s.execute(
                text(
                    "INSERT INTO clinics (id, organization_id, name, clinic_code, status) "
                    "VALUES (:id, :oid, :n, :cc, 'ACTIVE')"
                ),
                {"id": str(cid), "oid": str(org_id), "n": cname, "cc": f"V2C-{cid.hex[:6]}"},
            )

        for uid, email, fname in (
            (d1_id, d1_email, "Dr V2C One"),
            (d2_id, d2_email, "Dr V2C Two"),
            (staff1_id, staff1_email, "Staff V2C One"),
        ):
            s.execute(
                text(
                    "INSERT INTO users (id, email, full_name, password_hash, account_status) "
                    "VALUES (:id, :em, :fn, '$argon2id$v=19$m=65536,t=3,p=4$d$d', 'ACTIVE')"
                ),
                {"id": str(uid), "em": email, "fn": fname},
            )

        for mid, cid, uid, role in (
            (m1_id, c1_id, d1_id, "DOCTOR"),
            (m2_id, c2_id, d2_id, "DOCTOR"),
            (m_staff_id, c1_id, staff1_id, "CLINICAL_STAFF"),
        ):
            set_rls_tenant_context(s, cid)
            s.execute(
                text(
                    "INSERT INTO clinic_memberships (id, clinic_id, user_id, role, status) "
                    "VALUES (:id, :cid, :uid, :r, 'ACTIVE')"
                ),
                {"id": str(mid), "cid": str(cid), "uid": str(uid), "r": role},
            )

        now = datetime.now(timezone.utc)
        for sid, uid in ((s1_id, d1_id), (s2_id, d2_id), (s_staff_id, staff1_id)):
            set_rls_user_context(s, uid)
            s.execute(
                text(
                    "INSERT INTO user_sessions (id, user_id, token_hash, token_family_id, expires_at) "
                    "VALUES (:id, :uid, :th, :fid, :exp)"
                ),
                {
                    "id": str(sid),
                    "uid": str(uid),
                    "th": hash_opaque_token(f"v2c-refresh-{sid}"),
                    "fid": str(uuid.uuid4()),
                    "exp": now + timedelta(hours=2),
                },
            )
        s.commit()

    return {
        "org_id": org_id,
        "c1_id": c1_id,
        "c2_id": c2_id,
        "d1_id": d1_id,
        "d1_email": d1_email,
        "d1_sid": s1_id,
        "m1_id": m1_id,
        "d2_id": d2_id,
        "d2_email": d2_email,
        "d2_sid": s2_id,
        "m2_id": m2_id,
        "staff1_id": staff1_id,
        "staff1_email": staff1_email,
        "staff1_sid": s_staff_id,
        "m_staff_id": m_staff_id,
    }


@pytest.fixture()
def v2_client(app_engine, seeded_clinics, monkeypatch):
    monkeypatch.setattr(settings, "AUTH_JWT_SECRET", "test-secret-key-for-v2c-workflow-tests-32b")
    monkeypatch.setattr(settings, "AUTH_JWT_ISSUER", "nidanflow-test")
    monkeypatch.setattr(settings, "AUTH_JWT_AUDIENCE", "nidanflow-api-test")
    monkeypatch.setattr(settings, "DATABASE_URL", _validate_test_pg_url(os.getenv("TEST_PG_DATABASE_URL", "")))

    SessionLocal = sessionmaker(
        bind=app_engine, autoflush=False, autocommit=False, expire_on_commit=False, future=True
    )
    monkeypatch.setattr(auth_deps, "get_session_factory", lambda: SessionLocal)
    monkeypatch.setattr(auth_deps, "database_configured", lambda: True)
    monkeypatch.setattr(tenant_routes, "get_session_factory", lambda: SessionLocal)

    def _override_db():
        with SessionLocal() as db:
            yield db

    app.dependency_overrides[get_db_session] = _override_db
    try:
        with TestClient(app) as client:
            yield client, SessionLocal
    finally:
        app.dependency_overrides.pop(get_db_session, None)


def _make_wav_bytes(duration_seconds: float = 2.0, sample_rate: int = 8000) -> bytes:
    buf = io.BytesIO()
    n_frames = int(sample_rate * duration_seconds)
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * n_frames)
    return buf.getvalue()


def _auth_headers(seeded_clinics, user_key: str, clinic_key: str) -> dict[str, str]:
    token = issue_access_token(
        user_id=seeded_clinics[f"{user_key}_id"],
        session_id=seeded_clinics[f"{user_key}_sid"],
        email=seeded_clinics[f"{user_key}_email"],
    )
    return {
        "Authorization": f"Bearer {token}",
        "X-Clinic-Id": str(seeded_clinics[clinic_key]),
    }


def _create_patient_and_consultation(client: TestClient, headers: dict[str, str], name: str = "Synthetic Patient V2C") -> tuple[str, str]:
    p_resp = client.post(
        "/api/v2/clinics/current/patients",
        headers=headers,
        json={
            "full_name": name,
            "preferred_language": "kn",
            "phone": "+919900112244",
        },
    )
    assert p_resp.status_code in (200, 201), p_resp.text
    patient_id = p_resp.json()["patient_id"]

    c_resp = client.post(
        "/api/v2/clinics/current/consultations",
        headers=headers,
        json={"patient_id": patient_id, "language_preference": "kn"},
    )
    assert c_resp.status_code in (200, 201), c_resp.text
    return patient_id, c_resp.json()["id"]


def _bootstrap_extracted_consultation(client: TestClient, headers: dict[str, str], monkeypatch) -> tuple[str, str, dict]:
    """Create patient, consultation, consent, transcription, speaker mapping, and clinical extraction."""
    patient_id, cons_id = _create_patient_and_consultation(client, headers)

    consent_resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/consent",
        headers=headers,
        json={"decision": "GRANTED"},
    )
    assert consent_resp.status_code in (200, 201), consent_resp.text
    consent_token = consent_resp.json()["consent_token"]

    async def _mock_stt(self, *args, **kwargs):
        return SpeechTranscriptionResponse(
            transcript="Patient has mild gastritis. Take Pantoprazole 40mg once daily before breakfast for 5 days.",
            detected_language="en-IN",
            provider="sarvam_mock",
            processing_mode="live",
            processing_status="COMPLETED",
            duration_seconds=5.0,
            segments=[
                SpeechTranscriptSegment(
                    segment_id="seg-0",
                    speaker_id="SPEAKER_00",
                    start_time=0.0,
                    end_time=2.5,
                    text="Doctor: Take Pantoprazole 40mg once daily before breakfast for 5 days.",
                ),
                SpeechTranscriptSegment(
                    segment_id="seg-1",
                    speaker_id="SPEAKER_01",
                    start_time=2.6,
                    end_time=5.0,
                    text="Patient: I have mild acidity since yesterday.",
                ),
            ],
            diarization_available=True,
            timestamps_available=True,
        )

    monkeypatch.setattr(tenant_routes.SarvamSTTProvider, "transcribe", _mock_stt)

    tr_resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/transcribe",
        headers=headers,
        data={"consent_token": consent_token, "language": "kn-IN", "duration_seconds": "5.0"},
        files={"file": ("consult.wav", _make_wav_bytes(), "audio/wav")},
    )
    assert tr_resp.status_code == 200, tr_resp.text

    map_resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/speaker-mapping",
        headers=headers,
        json={
            "consent_token": consent_token,
            "clinician_confirmed": True,
            "mappings": [
                {"speaker_id": "SPEAKER_00", "role": "DOCTOR", "confidence": 0.99},
                {"speaker_id": "SPEAKER_01", "role": "PATIENT", "confidence": 0.98},
            ],
        },
    )
    assert map_resp.status_code == 200, map_resp.text

    async def _mock_extract(self, *args, **kwargs):
        return GeminiClinicalExtraction(
            chief_complaint="Acidity and epigastric discomfort",
            symptom_duration="1 day",
            clinical_assessment="Mild gastritis",
            prescription_intent=PrescriptionIntent.PRESCRIBED,
            prescription=[
                ExtractedPrescriptionItem(
                    medicine_name="Pantoprazole",
                    dosage="40mg",
                    frequency="once daily before breakfast",
                    duration="5 days",
                    source_role=SpeakerRole.DOCTOR,
                    confidence_status="VERIFIED",
                    explicitly_spoken=True,
                    source_evidence="Take Pantoprazole 40mg once daily before breakfast for 5 days.",
                )
            ],
            vitals_detected=VitalsDetected(
                bp="120/80 mmHg",
                pulse="74 bpm",
                patient_reported=[
                    AttributedVitalReading(
                        bp="128/82",
                        source_role=SpeakerRole.PATIENT,
                        attribution_status=AttributionStatus.CONFIRMED,
                        excerpt="Checked at home yesterday",
                    )
                ],
            ),
            patient_advice="Review after 5 days if symptoms persist. Avoid spicy food and late meals.",
            patient_summary_kn="ನಿಮಗೆ ಸೌಮ್ಯ ಗ್ಯಾಸ್ಟ್ರೈಟಿಸ್ ಇದೆ. 5 ದಿನಗಳ ಕಾಲ ಬೆಳಗಿನ ಉಪಹಾರಕ್ಕೆ ಮೊದಲು ದಿನಕ್ಕೆ ಒಂದು ಬಾರಿ ಪ್ಯಾಂಟೋಪ್ರಜೋಲ್ 40mg ತೆಗೆದುಕೊಳ್ಳಿ.",
            patient_summary_hi="आपको हल्की गैस्ट्राइटिस है। 5 दिनों तक नाश्ते से पहले दिन में एक बार पैंटोप्राज़ोल 40mg लें।",
            patient_summary_en="You have mild gastritis. Take Pantoprazole 40mg once daily before breakfast for 5 days.",
            field_provenance={
                "chief_complaint": SchemaClinicalProvenance(
                    source_speaker_id="SPEAKER_01",
                    source_role=SpeakerRole.PATIENT,
                    extraction_confidence="HIGH",
                    attribution_status=AttributionStatus.CONFIRMED,
                ),
            },
        )

    monkeypatch.setattr(tenant_routes.GeminiClinicalExtractor, "extract", _mock_extract)

    ext_resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/extract",
        headers=headers,
        json={"consent_token": consent_token, "language_preference": "kn"},
    )
    assert ext_resp.status_code == 200, ext_resp.text
    return patient_id, cons_id, ext_resp.json(), consent_token


def test_v2_consultation_listing_tenant_isolation_and_pagination(v2_client, seeded_clinics):
    client, _ = v2_client
    h_doc1 = _auth_headers(seeded_clinics, "d1", "c1_id")
    h_doc2 = _auth_headers(seeded_clinics, "d2", "c2_id")

    # Unauthenticated rejected
    assert client.get("/api/v2/clinics/current/consultations").status_code == 401

    p1_id, c1_a = _create_patient_and_consultation(client, h_doc1, "Clinic1 Patient A")
    _, c1_b = _create_patient_and_consultation(client, h_doc1, "Clinic1 Patient B")
    _, c2_a = _create_patient_and_consultation(client, h_doc2, "Clinic2 Patient A")

    # Clinic 1 list sees Clinic 1 consultations and never Clinic 2's
    list_c1 = client.get("/api/v2/clinics/current/consultations?limit=50&offset=0", headers=h_doc1)
    assert list_c1.status_code == 200, list_c1.text
    body1 = list_c1.json()
    ids_c1 = {item["id"] for item in body1["items"]}
    assert c1_a in ids_c1
    assert c1_b in ids_c1
    assert c2_a not in ids_c1
    assert body1["total"] >= 2

    # Patient filter works
    filtered = client.get(f"/api/v2/clinics/current/consultations?patient_id={p1_id}", headers=h_doc1)
    assert filtered.status_code == 200
    f_items = filtered.json()["items"]
    assert len(f_items) == 1
    assert f_items[0]["id"] == c1_a
    assert f_items[0]["has_active_approval"] is False

    # Pagination limit=1
    page1 = client.get("/api/v2/clinics/current/consultations?limit=1&offset=0", headers=h_doc1)
    assert page1.status_code == 200
    assert len(page1.json()["items"]) == 1

    # Clinic 2 cannot see Clinic 1 consultations
    list_c2 = client.get("/api/v2/clinics/current/consultations?limit=50&offset=0", headers=h_doc2)
    assert list_c2.status_code == 200
    ids_c2 = {item["id"] for item in list_c2.json()["items"]}
    assert c2_a in ids_c2
    assert c1_a not in ids_c2
    assert c1_b not in ids_c2


def test_v2_content_hash_and_approval_concurrency(v2_client, seeded_clinics, monkeypatch):
    client, SessionLocal = v2_client
    h_doc1 = _auth_headers(seeded_clinics, "d1", "c1_id")
    h_staff1 = _auth_headers(seeded_clinics, "staff1", "c1_id")

    _, cons_id, ext_json, _ = _bootstrap_extracted_consultation(client, h_doc1, monkeypatch)
    version_id = ext_json["clinical_record_version_id"]
    extract_hash = ext_json.get("content_hash")
    assert extract_hash and len(extract_hash) == 64

    # Dedicated hash endpoint matches extract and consultation bundle
    hash_resp = client.get(
        f"/api/v2/clinics/current/consultations/{cons_id}/clinical-records/{version_id}/hash",
        headers=h_doc1,
    )
    assert hash_resp.status_code == 200, hash_resp.text
    assert hash_resp.json()["content_hash"] == extract_hash
    assert hash_resp.json()["hash_algorithm"] == "SHA-256"

    bundle_resp = client.get(f"/api/v2/clinics/current/consultations/{cons_id}", headers=h_doc1)
    assert bundle_resp.status_code == 200
    assert bundle_resp.json()["latest_clinical_record_version"]["content_hash"] == extract_hash

    # CLINICAL_STAFF cannot approve (403)
    staff_app = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/approve",
        headers=h_staff1,
        json={"clinical_record_version_id": version_id, "content_hash": extract_hash},
    )
    assert staff_app.status_code == 403

    # Client-supplied bogus hash is never trusted; server computes and persists canonical hash
    client_hash_ignored = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/approve",
        headers=h_doc1,
        json={"clinical_record_version_id": version_id, "content_hash": "0" * 64},
    )
    assert client_hash_ignored.status_code in (200, 201)
    assert client_hash_ignored.json()["content_hash"] == extract_hash

    # Concurrent approval attempts serialize safely and leave at most one active APPROVED row
    barrier = threading.Barrier(2)

    def _approve_worker():
        barrier.wait(timeout=5)
        return client.post(
            f"/api/v2/clinics/current/consultations/{cons_id}/approve",
            headers=h_doc1,
            json={"clinical_record_version_id": version_id, "content_hash": extract_hash},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        r1, r2 = [f.result() for f in (pool.submit(_approve_worker), pool.submit(_approve_worker))]

    assert r1.status_code in (200, 201, 409)
    assert r2.status_code in (200, 201, 409)
    assert any(r.status_code in (200, 201) for r in (r1, r2))

    with SessionLocal() as s:
        set_rls_tenant_context(s, seeded_clinics["c1_id"])
        active_approvals = s.execute(
            select(ClinicalApproval).where(
                ClinicalApproval.consultation_id == uuid.UUID(cons_id),
                ClinicalApproval.approval_status == "APPROVED",
            )
        ).scalars().all()
        assert len(active_approvals) == 1
        assert active_approvals[0].content_hash == extract_hash


def test_v2_correction_lifecycle_rbac_provenance_and_concurrency(v2_client, seeded_clinics, monkeypatch):
    client, SessionLocal = v2_client
    h_doc1 = _auth_headers(seeded_clinics, "d1", "c1_id")
    h_doc2 = _auth_headers(seeded_clinics, "d2", "c2_id")
    h_staff1 = _auth_headers(seeded_clinics, "staff1", "c1_id")

    _, cons_id, ext_json, _ = _bootstrap_extracted_consultation(client, h_doc1, monkeypatch)
    v1_id = ext_json["clinical_record_version_id"]
    v1_hash = ext_json["content_hash"]

    # Approve v1 first so we can verify correction invalidates prior approval
    app_resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/approve",
        headers=h_doc1,
        json={"clinical_record_version_id": v1_id, "content_hash": v1_hash},
    )
    assert app_resp.status_code in (200, 201), app_resp.text

    # 1. Correction transcribe RBAC & cross-clinic
    async def _mock_corr_stt(self, *args, **kwargs):
        return SpeechTranscriptionResponse(
            transcript="Change Pantoprazole dosage to 20mg",
            detected_language="en-IN",
            provider="sarvam_mock",
            processing_mode="live",
            processing_status="COMPLETED",
            segments=[],
        )

    monkeypatch.setattr(tenant_routes.SarvamSTTProvider, "transcribe", _mock_corr_stt)

    assert (
        client.post(
            f"/api/v2/clinics/current/consultations/{cons_id}/correction/transcribe",
            headers=h_staff1,
            files={"file": ("corr.wav", _make_wav_bytes(1.0), "audio/wav")},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v2/clinics/current/consultations/{cons_id}/correction/transcribe",
            headers=h_doc2,
            files={"file": ("corr.wav", _make_wav_bytes(1.0), "audio/wav")},
        ).status_code
        == 404
    )
    ct_resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/correction/transcribe",
        headers=h_doc1,
        data={"language": "en-IN", "duration_seconds": "1.0"},
        files={"file": ("corr.wav", _make_wav_bytes(1.0), "audio/wav")},
    )
    assert ct_resp.status_code == 200, ct_resp.text
    assert "Pantoprazole" in ct_resp.json()["command_text"]

    # 2. Correction interpret (preview only - clinical note unchanged)
    async def _mock_interpret(self, *args, **kwargs):
        command_text = kwargs.get("command_text", args[0] if args else "")
        return PatchCommand(
            command_id="cmd-test-1",
            action=CommandAction.CHANGE_DOSAGE,
            target_entity="Pantoprazole",
            target_field="dosage",
            target_index=0,
            current_value="40mg",
            proposed_value="20mg",
            source_command_text=command_text,
            interpretation_status=InterpretationStatus.READY_FOR_CONFIRMATION,
            requires_confirmation=True,
        )

    monkeypatch.setattr(tenant_routes.VoiceCorrectionInterpreter, "interpret", _mock_interpret)

    assert (
        client.post(
            f"/api/v2/clinics/current/consultations/{cons_id}/correction/interpret",
            headers=h_staff1,
            json={"clinical_record_version_id": v1_id, "command_text": "Change Pantoprazole dosage to 20mg"},
        ).status_code
        == 403
    )
    interp_resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/correction/interpret",
        headers=h_doc1,
        json={"clinical_record_version_id": v1_id, "command_text": "Change Pantoprazole dosage to 20mg"},
    )
    assert interp_resp.status_code == 200, interp_resp.text
    interp_data = interp_resp.json()
    assert interp_data["clinical_note_unchanged"] is True
    cmd_dict = interp_data["command"]

    # 3. Correction apply requires clinician_confirmed=True and DOCTOR role
    unconf = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/correction/apply",
        headers=h_doc1,
        json={"original_record_version_id": v1_id, "command": cmd_dict, "clinician_confirmed": False},
    )
    assert unconf.status_code == 400

    assert (
        client.post(
            f"/api/v2/clinics/current/consultations/{cons_id}/correction/apply",
            headers=h_staff1,
            json={"original_record_version_id": v1_id, "command": cmd_dict, "clinician_confirmed": True},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v2/clinics/current/consultations/{cons_id}/correction/apply",
            headers=h_doc2,
            json={"original_record_version_id": v1_id, "command": cmd_dict, "clinician_confirmed": True},
        ).status_code
        == 404
    )

    apply_resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/correction/apply",
        headers=h_doc1,
        json={
            "original_record_version_id": v1_id,
            "command": cmd_dict,
            "clinician_confirmed": True,
            "command_reference": "cmd-test-1",
        },
    )
    assert apply_resp.status_code == 200, apply_resp.text
    apply_data = apply_resp.json()
    v2_id = apply_data["updated_record_version_id"]
    v2_hash = apply_data["content_hash"]
    assert apply_data["version_number"] == 2
    assert v2_id != v1_id
    assert v2_hash != v1_hash

    # Verify v1 approval invalidated and provenance preserved
    with SessionLocal() as s:
        set_rls_tenant_context(s, seeded_clinics["c1_id"])
        active_approvals = s.execute(
            select(ClinicalApproval).where(
                ClinicalApproval.consultation_id == uuid.UUID(cons_id),
                ClinicalApproval.approval_status == "APPROVED",
            )
        ).scalars().all()
        assert len(active_approvals) == 0

        v2_row = s.get(ClinicalRecordVersion, uuid.UUID(v2_id))
        assert v2_row is not None
        assert str(v2_row.parent_version_id) == v1_id
        prov_rows = s.execute(
            select(ClinicalProvenance).where(ClinicalProvenance.clinical_record_version_id == uuid.UUID(v2_id))
        ).scalars().all()
        assert len(prov_rows) >= 1

    # Stale v1_id is rejected with 409
    stale_resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/correction/apply",
        headers=h_doc1,
        json={"original_record_version_id": v1_id, "command": cmd_dict, "clinician_confirmed": True},
    )
    assert stale_resp.status_code == 409

    # Concurrent correction attempts on v2 serialize safely: one succeeds (v3), one gets 409
    cmd_v3 = dict(cmd_dict)
    cmd_v3["current_value"] = "20mg"
    cmd_v3["proposed_value"] = "40mg"
    barrier = threading.Barrier(2)

    def _apply_worker():
        barrier.wait(timeout=5)
        return client.post(
            f"/api/v2/clinics/current/consultations/{cons_id}/correction/apply",
            headers=h_doc1,
            json={"original_record_version_id": v2_id, "command": cmd_v3, "clinician_confirmed": True},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        res_a, res_b = [f.result() for f in (pool.submit(_apply_worker), pool.submit(_apply_worker))]

    codes = sorted([res_a.status_code, res_b.status_code])
    assert codes == [200, 409], f"Expected [200, 409], got {codes}: {res_a.text} | {res_b.text}"


def test_v2_synthesis_approval_gate_pool_release_and_fallback(v2_client, seeded_clinics, app_engine, monkeypatch):
    client, SessionLocal = v2_client
    h_doc1 = _auth_headers(seeded_clinics, "d1", "c1_id")
    h_doc2 = _auth_headers(seeded_clinics, "d2", "c2_id")

    _, cons_id, ext_json, recording_consent_token = _bootstrap_extracted_consultation(client, h_doc1, monkeypatch)
    v1_id = ext_json["clinical_record_version_id"]
    v1_hash = ext_json["content_hash"]
    summary_obj = (ext_json.get("clinical_record_version") or {}).get("patient_summary") or {}
    approved_text = (summary_obj.get("english_text") or summary_obj.get("localized_text") or "").strip()
    assert approved_text

    # Grant explicit PATIENT_AUDIO_SUMMARY consent (distinct from RECORDING consent)
    audio_consent_resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/consent",
        headers=h_doc1,
        json={
            "consent_type": "PATIENT_AUDIO_SUMMARY",
            "decision": "GRANTED",
            "purpose": "patient_audio_summary_generation",
        },
    )
    assert audio_consent_resp.status_code == 200, audio_consent_resp.text
    audio_consent_token = audio_consent_resp.json()["consent_token"]

    # 1. Unapproved record is blocked (403)
    unapproved = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/synthesize",
        headers=h_doc1,
        json={
            "clinical_record_version_id": v1_id,
            "consent_token": audio_consent_token,
            "text": approved_text,
            "language_code": "en-IN",
        },
    )
    assert unapproved.status_code == 403

    # Approve v1
    assert (
        client.post(
            f"/api/v2/clinics/current/consultations/{cons_id}/approve",
            headers=h_doc1,
            json={"clinical_record_version_id": v1_id, "content_hash": v1_hash},
        ).status_code
        in (200, 201)
    )

    # 1b. RECORDING consent does NOT authorize synthesis (403)
    assert (
        client.post(
            f"/api/v2/clinics/current/consultations/{cons_id}/synthesize",
            headers=h_doc1,
            json={
                "clinical_record_version_id": v1_id,
                "consent_token": recording_consent_token,
                "text": approved_text,
                "language_code": "en-IN",
            },
        ).status_code
        == 403
    )

    # 2. Cross-clinic blocked (404)
    assert (
        client.post(
            f"/api/v2/clinics/current/consultations/{cons_id}/synthesize",
            headers=h_doc2,
            json={
                "clinical_record_version_id": v1_id,
                "consent_token": audio_consent_token,
                "text": approved_text,
                "language_code": "en-IN",
            },
        ).status_code
        == 404
    )

    # 3. Mismatched text blocked (403)
    mismatch = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/synthesize",
        headers=h_doc1,
        json={
            "clinical_record_version_id": v1_id,
            "consent_token": audio_consent_token,
            "text": "Unapproved arbitrary instruction.",
            "language_code": "en-IN",
        },
    )
    assert mismatch.status_code == 403

    # 4. Approved synthesis verifies no DB connection checked out during Sarvam TTS and persists artifact
    pool_checked_out = []

    async def _mock_tts_ok(self, text, language_code="kn-IN", speaker="anushka"):
        pool_checked_out.append(app_engine.pool.checkedout())
        return SynthesisResponse(
            audio_base64=base64.b64encode(b"RIFFmockwav").decode("ascii"),
            content_type="audio/wav",
            language_code=language_code,
            speaker=speaker,
            provider="sarvam_tts_mock",
            fallback_recommended=False,
            message="Synthesized",
        )

    monkeypatch.setattr(tenant_routes.SarvamTTSProvider, "synthesize", _mock_tts_ok)

    ok_resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/synthesize",
        headers=h_doc1,
        json={
            "clinical_record_version_id": v1_id,
            "consent_token": audio_consent_token,
            "text": approved_text,
            "language_code": "en-IN",
        },
    )
    assert ok_resp.status_code == 200, ok_resp.text
    ok_data = ok_resp.json()
    assert ok_data["artifact_id"] is not None
    assert ok_data["fallback_recommended"] is False
    assert pool_checked_out == [0]

    # 5. ProviderNotConfiguredError returns fallback_recommended=True without failing
    async def _mock_tts_unconfigured(self, *args, **kwargs):
        raise ProviderNotConfiguredError("SARVAM_API_KEY not configured")

    monkeypatch.setattr(tenant_routes.SarvamTTSProvider, "synthesize", _mock_tts_unconfigured)
    fb_resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/synthesize",
        headers=h_doc1,
        json={
            "clinical_record_version_id": v1_id,
            "consent_token": audio_consent_token,
            "text": approved_text,
            "language_code": "en-IN",
        },
    )
    assert fb_resp.status_code == 200, fb_resp.text
    assert fb_resp.json()["fallback_recommended"] is True
    assert fb_resp.json()["artifact_id"] is None

    # 6. Mid-TTS approval invalidation blocks TX2 persistence and writes no new artifact
    with SessionLocal() as s:
        set_rls_tenant_context(s, seeded_clinics["c1_id"])
        before_count = len(
            s.execute(
                select(ConsultationArtifact).where(ConsultationArtifact.consultation_id == uuid.UUID(cons_id))
            ).scalars().all()
        )

    async def _mock_tts_invalidate_midflight(self, *args, **kwargs):
        language_code = kwargs.get("language_code", "kn-IN")
        speaker = kwargs.get("speaker", "anushka")
        with SessionLocal() as s2:
            set_rls_tenant_context(s2, seeded_clinics["c1_id"])
            s2.execute(
                text(
                    "UPDATE clinical_approvals SET approval_status = 'INVALIDATED', "
                    "invalidation_reason = 'MIDFLIGHT_TEST' "
                    "WHERE consultation_id = :cid AND approval_status = 'APPROVED'"
                ),
                {"cid": cons_id},
            )
            s2.commit()
        return SynthesisResponse(
            audio_base64=base64.b64encode(b"RIFFmockwav").decode("ascii"),
            content_type="audio/wav",
            language_code=language_code,
            speaker=speaker,
            provider="sarvam_tts_mock",
            fallback_recommended=False,
            message="Synthesized",
        )

    monkeypatch.setattr(tenant_routes.SarvamTTSProvider, "synthesize", _mock_tts_invalidate_midflight)
    mid_resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/synthesize",
        headers=h_doc1,
        json={
            "clinical_record_version_id": v1_id,
            "consent_token": audio_consent_token,
            "text": approved_text,
            "language_code": "en-IN",
        },
    )
    assert mid_resp.status_code == 403

    with SessionLocal() as s:
        set_rls_tenant_context(s, seeded_clinics["c1_id"])
        after_count = len(
            s.execute(
                select(ConsultationArtifact).where(ConsultationArtifact.consultation_id == uuid.UUID(cons_id))
            ).scalars().all()
        )
        assert after_count == before_count


def test_v2_communication_approval_gate_idempotency_and_isolation(v2_client, seeded_clinics, monkeypatch):
    client, SessionLocal = v2_client
    h_doc1 = _auth_headers(seeded_clinics, "d1", "c1_id")
    h_doc2 = _auth_headers(seeded_clinics, "d2", "c2_id")

    _, cons_id, ext_json, _ = _bootstrap_extracted_consultation(client, h_doc1, monkeypatch)
    v1_id = ext_json["clinical_record_version_id"]
    v1_hash = ext_json["content_hash"]

    # Grant explicit WHATSAPP_COMMUNICATION consent
    wa_consent_resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/consent",
        headers=h_doc1,
        json={
            "consent_type": "WHATSAPP_COMMUNICATION",
            "decision": "GRANTED",
            "purpose": "patient_whatsapp_communication",
        },
    )
    assert wa_consent_resp.status_code == 200, wa_consent_resp.text
    wa_token = wa_consent_resp.json()["consent_token"]

    # 1. Unapproved communication blocked (403)
    unapproved = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/communications",
        headers=h_doc1,
        json={
            "clinical_record_version_id": v1_id,
            "consent_token": wa_token,
            "communication_channel": "WHATSAPP",
            "language_code": "kn",
            "recipient_type": "PATIENT",
        },
    )
    assert unapproved.status_code == 403

    # Approve v1
    assert (
        client.post(
            f"/api/v2/clinics/current/consultations/{cons_id}/approve",
            headers=h_doc1,
            json={"clinical_record_version_id": v1_id, "content_hash": v1_hash},
        ).status_code
        in (200, 201)
    )

    # 2. First communication persists HANDOFF_INITIATED with delivery_configured=False
    comm1 = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/communications",
        headers=h_doc1,
        json={
            "clinical_record_version_id": v1_id,
            "consent_token": wa_token,
            "communication_channel": "WHATSAPP",
            "language_code": "kn",
            "recipient_type": "PATIENT",
        },
    )
    assert comm1.status_code in (200, 201), comm1.text
    c1_data = comm1.json()
    assert c1_data["status"] == "HANDOFF_INITIATED"
    assert c1_data["delivery_configured"] is False
    assert c1_data["duplicate_reused"] is False

    # 3. Duplicate communication is idempotent and returns the same record
    comm2 = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/communications",
        headers=h_doc1,
        json={
            "clinical_record_version_id": v1_id,
            "consent_token": wa_token,
            "communication_channel": "WHATSAPP",
            "language_code": "kn",
            "recipient_type": "PATIENT",
        },
    )
    assert comm2.status_code in (200, 201), comm2.text
    c2_data = comm2.json()
    assert c2_data["id"] == c1_data["id"]
    assert c2_data["duplicate_reused"] is True
    assert c2_data["status"] == "HANDOFF_INITIATED"

    # A distinct caregiver contact must never reuse the patient's handoff and requires CAREGIVER_SHARING consent.
    cg1_tok = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/consent",
        headers=h_doc1,
        json={
            "consent_type": "CAREGIVER_SHARING",
            "decision": "GRANTED",
            "purpose": "caregiver_summary_sharing",
            "recipient_contact_reference": "caregiver-contact-ref-1",
        },
    ).json()["consent_token"]

    caregiver = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/communications",
        headers=h_doc1,
        json={
            "clinical_record_version_id": v1_id,
            "consent_token": wa_token,
            "caregiver_consent_token": cg1_tok,
            "communication_channel": "WHATSAPP",
            "language_code": "kn",
            "recipient_type": "CAREGIVER",
            "recipient_contact_reference": "caregiver-contact-ref-1",
        },
    )
    assert caregiver.status_code in (200, 201), caregiver.text
    caregiver_data = caregiver.json()
    assert caregiver_data["id"] != c1_data["id"]
    assert caregiver_data["duplicate_reused"] is False

    caregiver_repeat = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/communications",
        headers=h_doc1,
        json={
            "clinical_record_version_id": v1_id,
            "consent_token": wa_token,
            "caregiver_consent_token": cg1_tok,
            "communication_channel": "WHATSAPP",
            "language_code": "kn",
            "recipient_type": "CAREGIVER",
            "recipient_contact_reference": "caregiver-contact-ref-1",
        },
    )
    assert caregiver_repeat.status_code in (200, 201), caregiver_repeat.text
    assert caregiver_repeat.json()["id"] == caregiver_data["id"]
    assert caregiver_repeat.json()["duplicate_reused"] is True

    # Caregiver 1 token cannot authorize Caregiver 2 (403)
    assert (
        client.post(
            f"/api/v2/clinics/current/consultations/{cons_id}/communications",
            headers=h_doc1,
            json={
                "clinical_record_version_id": v1_id,
                "consent_token": wa_token,
                "caregiver_consent_token": cg1_tok,
                "communication_channel": "WHATSAPP",
                "language_code": "kn",
                "recipient_type": "CAREGIVER",
                "recipient_contact_reference": "caregiver-contact-ref-2",
            },
        ).status_code
        == 403
    )

    # 4. List communications returns 2 rows for Clinic 1, 404 for Clinic 2
    list_c1 = client.get(
        f"/api/v2/clinics/current/consultations/{cons_id}/communications",
        headers=h_doc1,
    )
    assert list_c1.status_code == 200
    assert len(list_c1.json()) == 2
    assert any(row["id"] == c1_data["id"] for row in list_c1.json())

    assert (
        client.get(
            f"/api/v2/clinics/current/consultations/{cons_id}/communications",
            headers=h_doc2,
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v2/clinics/current/consultations/{cons_id}/communications",
            headers=h_doc2,
            json={
                "clinical_record_version_id": v1_id,
                "consent_token": wa_token,
                "communication_channel": "WHATSAPP",
                "language_code": "kn",
                "recipient_type": "PATIENT",
            },
        ).status_code
        == 404
    )

    with SessionLocal() as s:
        set_rls_tenant_context(s, seeded_clinics["c1_id"])
        rows = s.execute(
            select(CommunicationRecord).where(CommunicationRecord.consultation_id == uuid.UUID(cons_id))
        ).scalars().all()
        assert len(rows) == 2
        assert all(row.status == "HANDOFF_INITIATED" for row in rows)
