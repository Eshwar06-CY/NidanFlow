"""WP-03C.3.3-B: Disposable PostgreSQL integration tests for V2 consent, transcription, speaker mapping, and extraction APIs.

Executed strictly against a disposable PostgreSQL database via `TEST_PG_DATABASE_URL` as `nidanflow_app`.
Never falls back to `DATABASE_URL` and explicitly rejects the live `nidanflow` database.
"""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import io
import os
from urllib.parse import urlparse
import uuid
import wave

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from config import settings
from db.models import ClinicalRecordVersion, ConsentEvent, TranscriptionJob, TranscriptSegment
from db.repositories import TenantScopedRepository
from db.session import _attach_pool_reset_listener, get_db_session
from main import app
from routes import tenant_clinical as tenant_routes
from schemas.consultation import GeminiClinicalExtraction
from schemas.prescription import (
    AttributedVitalReading,
    ExtractedPrescriptionItem,
    PrescriptionIntent,
    VitalsDetected,
)
from schemas.speaker import AttributionStatus, ClinicalProvenance, SpeakerRole
from schemas.speech import SpeechTranscriptionResponse, TranscriptSegment as SpeechTranscriptSegment
from services.auth import dependencies as auth_deps
from services.auth.base import StaffRole, TenantContext
from services.auth.jwt_verifier import hash_opaque_token, issue_access_token
from services.auth.rls import set_rls_tenant_context, set_rls_user_context
from services.exceptions import ProviderTimeoutError


def _validate_test_pg_url(raw_url: str) -> str:
    url = (raw_url or "").strip()
    if not url or not url.startswith("postgres"):
        pytest.skip("TEST_PG_DATABASE_URL is not set; WP-03C.3.3-B PG tests require disposable DB.")
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://") and "+psycopg" not in url:
        url = "postgresql+psycopg://" + url[len("postgresql://"):]

    parsed = urlparse(url.replace("postgresql+psycopg://", "postgresql://"))
    db_name = (parsed.path or "").lstrip("/").lower()
    if not db_name or db_name == "nidanflow":
        raise RuntimeError(f"Refusing to run WP-03C.3.3-B PG tests against '{db_name or '<empty>'}'.")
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
    staff1_id = uuid.uuid4()
    m1_id = uuid.uuid4()
    m2_id = uuid.uuid4()
    m_staff_id = uuid.uuid4()
    s1_id = uuid.uuid4()
    s2_id = uuid.uuid4()
    s_staff_id = uuid.uuid4()

    d1_email = f"v2b-doc1-{d1_id.hex[:6]}@test.local"
    d2_email = f"v2b-doc2-{d2_id.hex[:6]}@test.local"
    staff1_email = f"v2b-staff1-{staff1_id.hex[:6]}@test.local"

    with Session(app_engine) as s:
        s.execute(
            text("INSERT INTO organizations (id, name, organization_type, status) VALUES (:id, :n, 'CLINIC_GROUP', 'ACTIVE')"),
            {"id": str(org_id), "n": f"V2B Org {org_id.hex[:6]}"},
        )
        for cid, cname in ((c1_id, "V2B Clinic One"), (c2_id, "V2B Clinic Two")):
            s.execute(
                text(
                    "INSERT INTO clinics (id, organization_id, name, clinic_code, status) "
                    "VALUES (:id, :oid, :n, :cc, 'ACTIVE')"
                ),
                {"id": str(cid), "oid": str(org_id), "n": cname, "cc": f"V2B-{cid.hex[:6]}"},
            )

        for uid, email, fname in (
            (d1_id, d1_email, "Dr V2B One"),
            (d2_id, d2_email, "Dr V2B Two"),
            (staff1_id, staff1_email, "Staff V2B One"),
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
                    "th": hash_opaque_token(f"v2b-refresh-{sid}"),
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
        "ctx_d1": TenantContext(
            user_id=d1_id,
            organization_id=org_id,
            clinic_id=c1_id,
            role=StaffRole.DOCTOR,
            membership_id=m1_id,
        ),
    }


@pytest.fixture()
def v2_client(app_engine, seeded_clinics, monkeypatch):
    monkeypatch.setattr(settings, "AUTH_JWT_SECRET", "test-secret-key-for-v2b-workflow-tests-32b")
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


def _create_patient_and_consultation(client: TestClient, headers: dict[str, str]) -> tuple[str, str]:
    p_resp = client.post(
        "/api/v2/clinics/current/patients",
        headers=headers,
        json={
            "full_name": "Synthetic Patient V2B",
            "preferred_language": "kn",
            "phone": "+919900112233",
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


def test_v2_consent_token_lifecycle_and_rbac(v2_client, seeded_clinics):
    client, SessionLocal = v2_client
    h_doc1 = _auth_headers(seeded_clinics, "d1", "c1_id")
    h_doc2 = _auth_headers(seeded_clinics, "d2", "c2_id")
    h_staff1 = _auth_headers(seeded_clinics, "staff1", "c1_id")

    _, cons_id = _create_patient_and_consultation(client, h_doc1)

    # CLINICAL_STAFF lacks CONSULTATION_WRITE -> 403
    staff_deny = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/consent",
        headers=h_staff1,
        json={"decision": "GRANTED"},
    )
    assert staff_deny.status_code == 403

    # Cross-clinic doctor cannot record consent on Clinic 1 consultation
    cross_deny = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/consent",
        headers=h_doc2,
        json={"decision": "GRANTED"},
    )
    assert cross_deny.status_code == 404

    # Doctor records consent -> opaque token returned once; DB stores only hash + expires_at
    grant_resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/consent",
        headers=h_doc1,
        json={"decision": "GRANTED", "ttl_seconds": 1800},
    )
    assert grant_resp.status_code == 200, grant_resp.text
    grant_data = grant_resp.json()
    raw_token = grant_data["consent_token"]
    assert raw_token and len(raw_token) >= 20
    assert grant_data["expires_at"] is not None

    with SessionLocal() as db:
        set_rls_tenant_context(db, seeded_clinics["c1_id"])
        set_rls_user_context(db, seeded_clinics["d1_id"])
        row = db.execute(
            select(ConsentEvent).where(ConsentEvent.id == uuid.UUID(grant_data["consent_event_id"]))
        ).scalar_one()
        assert row.consent_token_hash == hash_opaque_token(raw_token)
        assert row.consent_token_hash != raw_token
        assert row.expires_at is not None

    # Revoke consent -> subsequent transcribe fails with 403
    revoke_resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/consent",
        headers=h_doc1,
        json={"decision": "REVOKED"},
    )
    assert revoke_resp.status_code == 200
    assert revoke_resp.json()["consent_token"] is None

    trans_after_revoke = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/transcribe",
        headers=h_doc1,
        data={"consent_token": raw_token, "language": "kn", "duration_seconds": "10.0"},
        files={"file": ("sample.wav", _make_wav_bytes(10.0), "audio/wav")},
    )
    assert trans_after_revoke.status_code == 403


def test_v2_sync_transcription_releases_db_during_sarvam_and_handles_failure(
    v2_client, seeded_clinics, app_engine, monkeypatch
):
    client, SessionLocal = v2_client
    h_doc1 = _auth_headers(seeded_clinics, "d1", "c1_id")
    _, cons_id = _create_patient_and_consultation(client, h_doc1)

    grant_resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/consent",
        headers=h_doc1,
        json={"decision": "GRANTED"},
    )
    raw_token = grant_resp.json()["consent_token"]

    checked_out_during_provider: list[int] = []

    async def _mock_sync_transcribe(self, **kwargs):
        checked_out_during_provider.append(app_engine.pool.checkedout())
        return SpeechTranscriptionResponse(
            transcript="ನನಗೆ ಎರಡು ದಿನದಿಂದ ಜ್ವರ ಇದೆ. Dolo 650 mg ಬೆಳಗ್ಗೆ ಮತ್ತು ರಾತ್ರಿ ತೆಗೆದುಕೊಳ್ಳಿ.",
            detected_language="kn",
            language_preference=kwargs["language_preference"],
            duration_seconds=kwargs["duration_seconds"],
            provider="sarvam:saaras-v4",
            processing_mode="sync",
            processing_status="completed",
            segments=[
                SpeechTranscriptSegment(
                    segment_id="seg-001",
                    speaker_id="Speaker 00",
                    start_time=0.0,
                    end_time=4.5,
                    text="ನನಗೆ ಎರಡು ದಿನದಿಂದ ಜ್ವರ ಇದೆ.",
                ),
                SpeechTranscriptSegment(
                    segment_id="seg-002",
                    speaker_id="Speaker 01",
                    start_time=4.5,
                    end_time=9.0,
                    text="Dolo 650 mg ಬೆಳಗ್ಗೆ ಮತ್ತು ರಾತ್ರಿ ತೆಗೆದುಕೊಳ್ಳಿ.",
                ),
            ],
        )

    monkeypatch.setattr(tenant_routes.SarvamSTTProvider, "transcribe", _mock_sync_transcribe)

    resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/transcribe",
        headers=h_doc1,
        data={"consent_token": raw_token, "language": "kn", "duration_seconds": "9.0"},
        files={"file": ("sample.wav", _make_wav_bytes(9.0), "audio/wav")},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["status"] == "completed"
    assert data["routing_mode"] == "sync"
    assert len(data["segments"]) == 2
    # CRITICAL: Zero SQLAlchemy connections checked out during Sarvam HTTP call!
    assert checked_out_during_provider == [0]

    # Unsupported MIME rejected with 400
    bad_mime = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/transcribe",
        headers=h_doc1,
        data={"consent_token": raw_token, "language": "kn", "duration_seconds": "5.0"},
        files={"file": ("bad.txt", b"not-audio", "text/plain")},
    )
    assert bad_mime.status_code == 400

    # Provider failure persists failed job status in TX2
    async def _mock_timeout(self, **kwargs):
        raise ProviderTimeoutError("Sarvam timed out")

    monkeypatch.setattr(tenant_routes.SarvamSTTProvider, "transcribe", _mock_timeout)
    fail_resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/transcribe",
        headers=h_doc1,
        data={"consent_token": raw_token, "language": "kn", "duration_seconds": "8.0"},
        files={"file": ("sample.wav", _make_wav_bytes(8.0), "audio/wav")},
    )
    assert fail_resp.status_code == 504

    with SessionLocal() as db:
        set_rls_tenant_context(db, seeded_clinics["c1_id"])
        set_rls_user_context(db, seeded_clinics["d1_id"])
        jobs = db.execute(
            select(TranscriptionJob)
            .where(TranscriptionJob.consultation_id == uuid.UUID(cons_id))
            .order_by(TranscriptionJob.submitted_at.desc())
        ).scalars().all()
        assert jobs[0].status == "failed"
        assert jobs[0].error_code == "ProviderTimeoutError"


def test_v2_batch_transcription_submit_and_poll_idempotent(
    v2_client, seeded_clinics, app_engine, monkeypatch
):
    client, _ = v2_client
    h_doc1 = _auth_headers(seeded_clinics, "d1", "c1_id")
    _, cons_id = _create_patient_and_consultation(client, h_doc1)

    raw_token = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/consent",
        headers=h_doc1,
        json={"decision": "GRANTED"},
    ).json()["consent_token"]

    checked_out_batch: list[int] = []

    async def _mock_submit_job(self, **kwargs):
        checked_out_batch.append(app_engine.pool.checkedout())
        return "sarvam-batch-ref-123", kwargs["duration_seconds"]

    poll_calls = 0

    async def _mock_poll_job_once(self, **kwargs):
        nonlocal poll_calls
        poll_calls += 1
        checked_out_batch.append(app_engine.pool.checkedout())
        return (
            "completed",
            SpeechTranscriptionResponse(
                transcript="Batch segment one.",
                detected_language="en",
                language_preference="en",
                duration_seconds=45.0,
                provider="sarvam:saaras-v4-batch",
                processing_mode="batch",
                processing_status="completed",
                segments=[
                    SpeechTranscriptSegment(
                        segment_id="seg-001",
                        speaker_id="Speaker 00",
                        start_time=0.0,
                        end_time=45.0,
                        text="Batch segment one.",
                    )
                ],
            ),
            None,
        )

    monkeypatch.setattr(tenant_routes.SarvamBatchSTTProvider, "submit_job", _mock_submit_job)
    monkeypatch.setattr(tenant_routes.SarvamBatchSTTProvider, "poll_job_once", _mock_poll_job_once)

    submit_resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/transcribe",
        headers=h_doc1,
        data={"consent_token": raw_token, "language": "en", "duration_seconds": "45.0"},
        files={"file": ("long.wav", _make_wav_bytes(45.0), "audio/wav")},
    )
    assert submit_resp.status_code == 200, submit_resp.text
    submit_data = submit_resp.json()
    assert submit_data["status"] == "processing"
    assert submit_data["routing_mode"] == "batch"
    assert submit_data["provider_job_reference"] == "sarvam-batch-ref-123"
    job_id = submit_data["job_id"]

    poll_1 = client.get(
        f"/api/v2/clinics/current/consultations/{cons_id}/transcribe/{job_id}",
        headers={**h_doc1, "X-Consent-Token": raw_token},
    )
    assert poll_1.status_code == 200, poll_1.text
    assert poll_1.json()["status"] == "completed"
    assert len(poll_1.json()["segments"]) == 1

    # Second poll returns already-persisted segments without calling Sarvam again
    poll_2 = client.get(
        f"/api/v2/clinics/current/consultations/{cons_id}/transcribe/{job_id}",
        headers={**h_doc1, "X-Consent-Token": raw_token},
    )
    assert poll_2.status_code == 200
    assert len(poll_2.json()["segments"]) == 1
    assert poll_calls == 1
    assert checked_out_batch == [0, 0]


def test_v2_full_workflow_speaker_mapping_extraction_bundle_and_mid_gemini_revocation(
    v2_client, seeded_clinics, app_engine, monkeypatch
):
    client, SessionLocal = v2_client
    h_doc1 = _auth_headers(seeded_clinics, "d1", "c1_id")
    h_doc2 = _auth_headers(seeded_clinics, "d2", "c2_id")
    _, cons_id = _create_patient_and_consultation(client, h_doc1)

    raw_token = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/consent",
        headers=h_doc1,
        json={"decision": "GRANTED"},
    ).json()["consent_token"]

    # Speaker mapping before transcription -> 400
    pre_map = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/speaker-mapping",
        headers=h_doc1,
        json={
            "consent_token": raw_token,
            "clinician_confirmed": True,
            "mappings": [{"speaker_id": "Speaker 00", "assigned_role": "PATIENT"}],
        },
    )
    assert pre_map.status_code == 400

    async def _mock_stt(self, **kwargs):
        return SpeechTranscriptionResponse(
            transcript="Patient has fever for 2 days. Doctor prescribes Dolo 650 mg twice daily for 3 days.",
            detected_language="en",
            language_preference="en",
            duration_seconds=12.0,
            provider="sarvam:saaras-v4",
            processing_mode="sync",
            processing_status="completed",
            segments=[
                SpeechTranscriptSegment(
                    segment_id="seg-001",
                    speaker_id="Speaker 00",
                    start_time=0.0,
                    end_time=6.0,
                    text="I have had fever for 2 days.",
                ),
                SpeechTranscriptSegment(
                    segment_id="seg-002",
                    speaker_id="Speaker 01",
                    start_time=6.0,
                    end_time=12.0,
                    text="Take Dolo 650 mg twice daily for 3 days.",
                ),
            ],
        )

    monkeypatch.setattr(tenant_routes.SarvamSTTProvider, "transcribe", _mock_stt)
    t_resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/transcribe",
        headers=h_doc1,
        data={"consent_token": raw_token, "language": "en", "duration_seconds": "12.0"},
        files={"file": ("visit.wav", _make_wav_bytes(12.0), "audio/wav")},
    )
    assert t_resp.status_code == 200

    # Unconfirmed speaker mapping -> 400
    unconfirmed_map = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/speaker-mapping",
        headers=h_doc1,
        json={
            "consent_token": raw_token,
            "clinician_confirmed": False,
            "mappings": [{"speaker_id": "Speaker 00", "assigned_role": "PATIENT"}],
        },
    )
    assert unconfirmed_map.status_code == 400

    # Confirmed speaker mapping
    map_resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/speaker-mapping",
        headers=h_doc1,
        json={
            "consent_token": raw_token,
            "clinician_confirmed": True,
            "mappings": [
                {"speaker_id": "Speaker 00", "assigned_role": "PATIENT"},
                {"speaker_id": "Speaker 01", "assigned_role": "DOCTOR"},
            ],
        },
    )
    assert map_resp.status_code == 200, map_resp.text
    assert map_resp.json()["confirmed"] is True
    assert len(map_resp.json()["role_attributed_segments"]) == 2

    # Extraction with DB connection-pool assertion
    checked_out_gemini: list[int] = []

    async def _mock_gemini_extract(self, **kwargs):
        checked_out_gemini.append(app_engine.pool.checkedout())
        return GeminiClinicalExtraction(
            chief_complaint="Fever",
            symptom_duration="2 days",
            vitals_detected=VitalsDetected(bp="120/80"),
            clinical_assessment="Acute febrile illness",
            prescription=[
                ExtractedPrescriptionItem(
                    medicine_name="Dolo",
                    dosage="650 mg",
                    frequency="twice daily",
                    duration="3 days",
                    provenance=ClinicalProvenance(
                        source_segment_ids=["seg-002"],
                        source_speaker_id="Speaker 01",
                        source_role=SpeakerRole.DOCTOR,
                        extraction_confidence="HIGH",
                        attribution_status=AttributionStatus.CONFIRMED,
                    ),
                )
            ],
            prescription_intent=PrescriptionIntent.PRESCRIBED,
            patient_summary_en="You have fever for 2 days. Take Dolo 650 mg twice daily for 3 days.",
            field_provenance={
                "chief_complaint": ClinicalProvenance(
                    source_segment_ids=["seg-001"],
                    source_speaker_id="Speaker 00",
                    source_role=SpeakerRole.PATIENT,
                    extraction_confidence="HIGH",
                    attribution_status=AttributionStatus.CONFIRMED,
                ),
            },
        )

    monkeypatch.setattr(tenant_routes.GeminiClinicalExtractor, "extract", _mock_gemini_extract)
    ext_resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/extract",
        headers=h_doc1,
        json={"consent_token": raw_token, "language_preference": "en"},
    )
    assert ext_resp.status_code == 200, ext_resp.text
    ext_data = ext_resp.json()
    assert ext_data["version_number"] == 1
    assert ext_data["clinical_record_version"]["chief_complaint"] == "Fever"
    assert ext_data["clinical_record_version"]["speaker_mapping_confirmed"] is True
    assert len(ext_data["prescription_items"]) == 1
    assert ext_data["prescription_items"][0]["medicine_name"] == "Dolo"
    assert len(ext_data["clinical_provenance"]) == 1
    assert ext_data["clinical_provenance"][0]["source_segment_id"] is not None
    # CRITICAL: Zero SQLAlchemy connections checked out during Gemini HTTP call!
    assert checked_out_gemini == [0]

    # Bundle recovery endpoint returns complete persisted lifecycle
    bundle_resp = client.get(f"/api/v2/clinics/current/consultations/{cons_id}", headers=h_doc1)
    assert bundle_resp.status_code == 200, bundle_resp.text
    bundle = bundle_resp.json()
    assert len(bundle["transcript_segments"]) == 2
    assert len(bundle["speaker_mappings"]) == 2
    assert bundle["latest_clinical_record_version"]["id"] == ext_data["clinical_record_version_id"]

    # Cross-clinic doctor cannot extract on Clinic 1 consultation
    cross_ext = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/extract",
        headers=h_doc2,
        json={"consent_token": raw_token, "language_preference": "en"},
    )
    assert cross_ext.status_code in (403, 404)

    # Mid-Gemini consent revocation prevents TX2 persistence
    async def _mock_gemini_with_mid_revoke(self, **kwargs):
        with SessionLocal() as db:
            set_rls_tenant_context(db, seeded_clinics["c1_id"])
            set_rls_user_context(db, seeded_clinics["d1_id"])
            TenantScopedRepository.record_consent_event(
                db,
                seeded_clinics["ctx_d1"],
                consultation_id=uuid.UUID(cons_id),
                consent_type="RECORDING",
                decision="REVOKED",
            )
            db.commit()
        return await _mock_gemini_extract(self, **kwargs)

    monkeypatch.setattr(tenant_routes.GeminiClinicalExtractor, "extract", _mock_gemini_with_mid_revoke)
    revoked_ext = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/extract",
        headers=h_doc1,
        json={"consent_token": raw_token, "language_preference": "en"},
    )
    assert revoked_ext.status_code == 403

    with SessionLocal() as db:
        set_rls_tenant_context(db, seeded_clinics["c1_id"])
        set_rls_user_context(db, seeded_clinics["d1_id"])
        versions = db.execute(
            select(ClinicalRecordVersion).where(
                ClinicalRecordVersion.consultation_id == uuid.UUID(cons_id)
            )
        ).scalars().all()
        assert len(versions) == 1


def test_r1_p1_1_patient_reported_vitals_and_p1_4_require_speaker_mapping(
    v2_client, seeded_clinics, monkeypatch
):
    client, _ = v2_client
    h_doc1 = _auth_headers(seeded_clinics, "d1", "c1_id")
    _, cons_id = _create_patient_and_consultation(client, h_doc1)

    raw_token = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/consent",
        headers=h_doc1,
        json={"decision": "GRANTED"},
    ).json()["consent_token"]

    async def _mock_stt(self, **kwargs):
        return SpeechTranscriptionResponse(
            transcript="My home BP was 150/95 and pulse 88. Doctor measured BP 122/78. Patient also takes Metformin 500 mg.",
            detected_language="en",
            language_preference="en",
            duration_seconds=10.0,
            provider="sarvam:saaras-v4",
            processing_mode="sync",
            processing_status="completed",
            segments=[
                SpeechTranscriptSegment(
                    segment_id="seg-001",
                    speaker_id="Speaker 00",
                    start_time=0.0,
                    end_time=5.0,
                    text="My home BP was 150/95 and pulse 88. I take Metformin 500 mg.",
                ),
                SpeechTranscriptSegment(
                    segment_id="seg-002",
                    speaker_id="Speaker 01",
                    start_time=5.0,
                    end_time=10.0,
                    text="Clinic BP is 122/78.",
                ),
            ],
        )

    monkeypatch.setattr(tenant_routes.SarvamSTTProvider, "transcribe", _mock_stt)
    assert (
        client.post(
            f"/api/v2/clinics/current/consultations/{cons_id}/transcribe",
            headers=h_doc1,
            data={"consent_token": raw_token, "language": "en", "duration_seconds": "10.0"},
            files={"file": ("visit.wav", _make_wav_bytes(10.0), "audio/wav")},
        ).status_code
        == 200
    )

    # P1-4: Extraction without confirmed speaker mapping is blocked with 409
    no_map_ext = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/extract",
        headers=h_doc1,
        json={"consent_token": raw_token, "language_preference": "en"},
    )
    assert no_map_ext.status_code == 409

    # Confirm speaker mapping (Speaker 00=PATIENT, Speaker 01=DOCTOR)
    assert (
        client.post(
            f"/api/v2/clinics/current/consultations/{cons_id}/speaker-mapping",
            headers=h_doc1,
            json={
                "consent_token": raw_token,
                "clinician_confirmed": True,
                "mappings": [
                    {"speaker_id": "Speaker 00", "assigned_role": "PATIENT"},
                    {"speaker_id": "Speaker 01", "assigned_role": "DOCTOR"},
                ],
            },
        ).status_code
        == 200
    )

    # P1-1: Multiple patient-reported readings + doctor-measured reading + patient-mentioned Rx
    async def _mock_gemini_mixed_vitals(self, **kwargs):
        return GeminiClinicalExtraction(
            chief_complaint="Hypertension follow-up",
            vitals_detected=VitalsDetected(
                bp="150/95",  # Deliberately wrong top-level BP to verify validator clears to doctor_measured
                doctor_measured=[
                    AttributedVitalReading(
                        bp="122/78",
                        source_role=SpeakerRole.DOCTOR,
                        source_speaker_id="Speaker 01",
                        source_segment_ids=["seg-002"],
                        attribution_status=AttributionStatus.CONFIRMED,
                    )
                ],
                patient_reported=[
                    AttributedVitalReading(
                        bp="150/95",
                        source_role=SpeakerRole.PATIENT,
                        source_speaker_id="Speaker 00",
                        source_segment_ids=["seg-001"],
                        attribution_status=AttributionStatus.CONFIRMED,
                    ),
                    AttributedVitalReading(
                        pulse="88",
                        source_role=SpeakerRole.PATIENT,
                        source_speaker_id="Speaker 00",
                        source_segment_ids=["seg-001"],
                        attribution_status=AttributionStatus.CONFIRMED,
                    ),
                ],
            ),
            prescription=[
                ExtractedPrescriptionItem(
                    medicine_name="Metformin",
                    dosage="500 mg",
                    provenance=ClinicalProvenance(
                        source_segment_ids=["seg-001"],
                        source_speaker_id="Speaker 00",
                        source_role=SpeakerRole.PATIENT,
                        extraction_confidence="HIGH",
                        attribution_status=AttributionStatus.CONFIRMED,
                    ),
                )
            ],
            prescription_intent=PrescriptionIntent.NOT_YET_DOCUMENTED,
            patient_summary_en="Your clinic BP is 122/78.",
        )

    monkeypatch.setattr(tenant_routes.GeminiClinicalExtractor, "extract", _mock_gemini_mixed_vitals)
    ext_resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/extract",
        headers=h_doc1,
        json={"consent_token": raw_token, "language_preference": "en"},
    )
    assert ext_resp.status_code == 200, ext_resp.text
    ver = ext_resp.json()["clinical_record_version"]
    assert ver["vitals"]["bp"] == "122/78"
    assert len(ver["patient_reported_vitals"]["readings"]) == 2
    assert ver["patient_reported_vitals"]["readings"][0]["bp"] == "150/95"
    assert ver["patient_reported_vitals"]["readings"][1]["pulse"] == "88"
    assert ext_resp.json()["prescription_items"] == []
    assert "Metformin 500 mg (Patient-mentioned)" in ver["historical_medications"]

    # Survives bundle recovery
    bundle = client.get(f"/api/v2/clinics/current/consultations/{cons_id}", headers=h_doc1).json()
    assert len(bundle["latest_clinical_record_version"]["patient_reported_vitals"]["readings"]) == 2


def test_r1_p1_2_stale_state_rejection_and_concurrent_version_ancestry(
    v2_client, seeded_clinics, monkeypatch
):
    client, SessionLocal = v2_client
    h_doc1 = _auth_headers(seeded_clinics, "d1", "c1_id")
    _, cons_id = _create_patient_and_consultation(client, h_doc1)

    raw_token = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/consent",
        headers=h_doc1,
        json={"decision": "GRANTED"},
    ).json()["consent_token"]

    async def _mock_stt(self, **kwargs):
        return SpeechTranscriptionResponse(
            transcript="Fever for 2 days.",
            detected_language="en",
            language_preference="en",
            duration_seconds=5.0,
            provider="sarvam:saaras-v4",
            processing_mode="sync",
            processing_status="completed",
            segments=[
                SpeechTranscriptSegment(
                    segment_id="seg-001",
                    speaker_id="Speaker 00",
                    start_time=0.0,
                    end_time=5.0,
                    text="Fever for 2 days.",
                )
            ],
        )

    monkeypatch.setattr(tenant_routes.SarvamSTTProvider, "transcribe", _mock_stt)
    assert (
        client.post(
            f"/api/v2/clinics/current/consultations/{cons_id}/transcribe",
            headers=h_doc1,
            data={"consent_token": raw_token, "language": "en", "duration_seconds": "5.0"},
            files={"file": ("v.wav", _make_wav_bytes(5.0), "audio/wav")},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v2/clinics/current/consultations/{cons_id}/speaker-mapping",
            headers=h_doc1,
            json={
                "consent_token": raw_token,
                "clinician_confirmed": True,
                "mappings": [{"speaker_id": "Speaker 00", "assigned_role": "DOCTOR"}],
            },
        ).status_code
        == 200
    )

    # Modify speaker mapping mid-Gemini -> TX2 returns 409 Conflict and persists nothing
    async def _mock_gemini_with_stale_mapping(self, **kwargs):
        with SessionLocal() as db:
            set_rls_tenant_context(db, seeded_clinics["c1_id"])
            set_rls_user_context(db, seeded_clinics["d1_id"])
            TenantScopedRepository.save_speaker_mappings(
                db,
                seeded_clinics["ctx_d1"],
                consultation_id=uuid.UUID(cons_id),
                mappings=[{"speaker_id": "Speaker 00", "assigned_role": "PATIENT"}],
            )
            db.commit()
        return GeminiClinicalExtraction(chief_complaint="Fever", patient_summary_en="Rest well.")

    monkeypatch.setattr(tenant_routes.GeminiClinicalExtractor, "extract", _mock_gemini_with_stale_mapping)
    stale_resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/extract",
        headers=h_doc1,
        json={"consent_token": raw_token, "language_preference": "en"},
    )
    assert stale_resp.status_code == 409

    # Two concurrent extraction requests -> sequential version_numbers and valid parent_version_id chaining
    barrier = asyncio.Barrier(2)

    async def _mock_gemini_concurrent(self, **kwargs):
        await asyncio.wait_for(barrier.wait(), timeout=5)
        return GeminiClinicalExtraction(
            chief_complaint="Fever",
            clinical_assessment="Viral fever",
            patient_summary_en="Hydrate and rest.",
        )

    monkeypatch.setattr(tenant_routes.GeminiClinicalExtractor, "extract", _mock_gemini_concurrent)

    def _call_extract():
        return client.post(
            f"/api/v2/clinics/current/consultations/{cons_id}/extract",
            headers=h_doc1,
            json={"consent_token": raw_token, "language_preference": "en"},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        r1, r2 = list(pool.map(lambda _: _call_extract(), range(2)))
    assert r1.status_code == 200, r1.text
    assert r2.status_code == 200, r2.text

    with SessionLocal() as db:
        set_rls_tenant_context(db, seeded_clinics["c1_id"])
        set_rls_user_context(db, seeded_clinics["d1_id"])
        vers = db.execute(
            select(ClinicalRecordVersion)
            .where(ClinicalRecordVersion.consultation_id == uuid.UUID(cons_id))
            .order_by(ClinicalRecordVersion.version_number.asc())
        ).scalars().all()
        assert [v.version_number for v in vers] == [1, 2]
        assert vers[0].parent_version_id is None
        assert vers[1].parent_version_id == vers[0].id


def test_r1_p1_3_concurrent_batch_polling_and_multi_job_segments(
    v2_client, seeded_clinics, monkeypatch
):
    client, _ = v2_client
    h_doc1 = _auth_headers(seeded_clinics, "d1", "c1_id")
    _, cons_id = _create_patient_and_consultation(client, h_doc1)

    raw_token = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/consent",
        headers=h_doc1,
        json={"decision": "GRANTED"},
    ).json()["consent_token"]

    async def _mock_submit_job(self, **kwargs):
        return f"sarvam-job-{uuid.uuid4().hex[:6]}", kwargs["duration_seconds"]

    barrier = asyncio.Barrier(2)

    async def _mock_poll_concurrent(self, **kwargs):
        await asyncio.wait_for(barrier.wait(), timeout=5)
        return (
            "completed",
            SpeechTranscriptionResponse(
                transcript="Concurrent batch segment.",
                detected_language="en",
                language_preference="en",
                duration_seconds=45.0,
                provider="sarvam:saaras-v4-batch",
                processing_mode="batch",
                processing_status="completed",
                segments=[
                    SpeechTranscriptSegment(
                        segment_id="seg-001",
                        speaker_id="Speaker 00",
                        start_time=0.0,
                        end_time=45.0,
                        text="Concurrent batch segment.",
                    )
                ],
            ),
            None,
        )

    monkeypatch.setattr(tenant_routes.SarvamBatchSTTProvider, "submit_job", _mock_submit_job)
    monkeypatch.setattr(tenant_routes.SarvamBatchSTTProvider, "poll_job_once", _mock_poll_concurrent)

    job_1 = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/transcribe",
        headers=h_doc1,
        data={"consent_token": raw_token, "language": "en", "duration_seconds": "45.0"},
        files={"file": ("b1.wav", _make_wav_bytes(45.0), "audio/wav")},
    ).json()["job_id"]

    def _poll():
        return client.get(
            f"/api/v2/clinics/current/consultations/{cons_id}/transcribe/{job_1}",
            headers={**h_doc1, "X-Consent-Token": raw_token},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        p1, p2 = list(pool.map(lambda _: _poll(), range(2)))
    assert p1.status_code == 200, p1.text
    assert p2.status_code == 200, p2.text
    assert len(p1.json()["segments"]) == 1
    assert len(p2.json()["segments"]) == 1

    # Second transcription job on the SAME consultation also emitting seg-001 succeeds without uq_transcript_segment_ref collision
    async def _mock_sync_second_job(self, **kwargs):
        return SpeechTranscriptionResponse(
            transcript="Second job segment.",
            detected_language="en",
            language_preference="en",
            duration_seconds=5.0,
            provider="sarvam:saaras-v4",
            processing_mode="sync",
            processing_status="completed",
            segments=[
                SpeechTranscriptSegment(
                    segment_id="seg-001",
                    speaker_id="Speaker 00",
                    start_time=0.0,
                    end_time=5.0,
                    text="Second job segment.",
                )
            ],
        )

    monkeypatch.setattr(tenant_routes.SarvamSTTProvider, "transcribe", _mock_sync_second_job)
    job_2_resp = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/transcribe",
        headers=h_doc1,
        data={"consent_token": raw_token, "language": "en", "duration_seconds": "5.0"},
        files={"file": ("s2.wav", _make_wav_bytes(5.0), "audio/wav")},
    )
    assert job_2_resp.status_code == 200, job_2_resp.text
    assert job_2_resp.json()["segments"][0]["segment_reference"].endswith(":seg-001")


def test_r1_p2_1_to_4_auth_before_audio_poll_rbac_empty_mapping_and_consent_header(
    v2_client, seeded_clinics, monkeypatch
):
    client, _ = v2_client
    h_doc1 = _auth_headers(seeded_clinics, "d1", "c1_id")
    h_doc2 = _auth_headers(seeded_clinics, "d2", "c2_id")
    h_staff1 = _auth_headers(seeded_clinics, "staff1", "c1_id")
    _, cons_id = _create_patient_and_consultation(client, h_doc1)

    raw_token = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/consent",
        headers=h_doc1,
        json={"decision": "GRANTED"},
    ).json()["consent_token"]

    # P2-1: Unauthorized / cross-clinic / revoked consent with MALFORMED audio returns 403/404, NOT 400
    assert (
        client.post(
            f"/api/v2/clinics/current/consultations/{cons_id}/transcribe",
            headers=h_staff1,
            data={"consent_token": raw_token, "language": "en"},
            files={"file": ("bad.txt", b"not-audio", "text/plain")},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v2/clinics/current/consultations/{cons_id}/transcribe",
            headers=h_doc2,
            data={"consent_token": raw_token, "language": "en"},
            files={"file": ("bad.txt", b"not-audio", "text/plain")},
        ).status_code
        == 404
    )

    # P2-2 & P2-4: Batch job polling rejects CLINICAL_STAFF before calling Sarvam, and rejects query-only consent_token
    async def _mock_submit_job(self, **kwargs):
        return "sarvam-rbac-job", kwargs["duration_seconds"]

    poll_calls = 0

    async def _mock_poll_should_not_run(self, **kwargs):
        nonlocal poll_calls
        poll_calls += 1
        return "processing", None, None

    monkeypatch.setattr(tenant_routes.SarvamBatchSTTProvider, "submit_job", _mock_submit_job)
    monkeypatch.setattr(tenant_routes.SarvamBatchSTTProvider, "poll_job_once", _mock_poll_should_not_run)

    batch_job_id = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/transcribe",
        headers=h_doc1,
        data={"consent_token": raw_token, "language": "en", "duration_seconds": "45.0"},
        files={"file": ("long.wav", _make_wav_bytes(45.0), "audio/wav")},
    ).json()["job_id"]

    # P2-4: Query param without X-Consent-Token header -> 422
    assert (
        client.get(
            f"/api/v2/clinics/current/consultations/{cons_id}/transcribe/{batch_job_id}",
            headers=h_doc1,
            params={"consent_token": raw_token},
        ).status_code
        == 422
    )

    # P2-2: CLINICAL_STAFF cannot trigger Sarvam poll -> 403 and poll_calls == 0
    assert (
        client.get(
            f"/api/v2/clinics/current/consultations/{cons_id}/transcribe/{batch_job_id}",
            headers={**h_staff1, "X-Consent-Token": raw_token},
        ).status_code
        == 403
    )
    assert poll_calls == 0

    # P2-3: Empty speaker mapping rejected (400) without deactivating valid mappings
    async def _mock_sync_ok(self, **kwargs):
        return SpeechTranscriptionResponse(
            transcript="Valid speech.",
            detected_language="en",
            language_preference="en",
            duration_seconds=5.0,
            provider="sarvam:saaras-v4",
            processing_mode="sync",
            processing_status="completed",
            segments=[
                SpeechTranscriptSegment(
                    segment_id="seg-001",
                    speaker_id="Speaker 00",
                    start_time=0.0,
                    end_time=5.0,
                    text="Valid speech.",
                )
            ],
        )

    monkeypatch.setattr(tenant_routes.SarvamSTTProvider, "transcribe", _mock_sync_ok)
    assert (
        client.post(
            f"/api/v2/clinics/current/consultations/{cons_id}/transcribe",
            headers=h_doc1,
            data={"consent_token": raw_token, "language": "en", "duration_seconds": "5.0"},
            files={"file": ("ok.wav", _make_wav_bytes(5.0), "audio/wav")},
        ).status_code
        == 200
    )
    v1_map = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/speaker-mapping",
        headers=h_doc1,
        json={
            "consent_token": raw_token,
            "clinician_confirmed": True,
            "mappings": [{"speaker_id": "Speaker 00", "assigned_role": "DOCTOR"}],
        },
    )
    assert v1_map.status_code == 200
    assert v1_map.json()["mapping_version"] == 1

    empty_map = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/speaker-mapping",
        headers=h_doc1,
        json={"consent_token": raw_token, "clinician_confirmed": True, "mappings": []},
    )
    assert empty_map.status_code == 400

    v2_map = client.post(
        f"/api/v2/clinics/current/consultations/{cons_id}/speaker-mapping",
        headers=h_doc1,
        json={
            "consent_token": raw_token,
            "clinician_confirmed": True,
            "mappings": [{"speaker_id": "Speaker 00", "assigned_role": "PATIENT"}],
        },
    )
    assert v2_map.status_code == 200
    assert v2_map.json()["mapping_version"] == 2
