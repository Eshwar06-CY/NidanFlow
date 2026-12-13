"""Security and regression tests for durable private TTS audio storage and patient retrieval."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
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
    ClinicalApproval,
    ClinicalRecordVersion,
    Consultation,
    ConsultationArtifact,
    Organization,
    Patient,
    PatientAccount,
    User,
    UserSession,
)
from db.session import get_db_session
from main import app
from routes import tenant_clinical as tenant_routes
from services.auth import context as auth_context, dependencies as auth_deps
from services.auth.jwt_verifier import hash_opaque_token, issue_access_token
from services.auth.patient_auth import issue_patient_access_token
from services.tts.audio_storage import (
    AudioIntegrityError,
    AudioStorageError,
    build_storage_object_key,
    read_audio_verified,
    resolve_storage_path,
    save_audio_atomic,
)


def _fake_wav() -> bytes:
    # Minimal valid RIFF/WAVE header + PCM payload
    return b"RIFF$\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00\x22\x56\x00\x00\x44\xac\x00\x00\x02\x00\x10\x00data\x04\x00\x00\x00\x01\x02\x03\x04"


def test_storage_path_traversal_and_atomic_integrity(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "PRIVATE_AUDIO_STORAGE_DIR", str(tmp_path))

    for bad_key in (
        "",
        "../escape.wav",
        "tts/../../etc/passwd.wav",
        "/etc/passwd.wav",
        "tts\\bad\\file.wav",
        "tts/bad\x00.wav",
        "tts/not-a-wav.mp3",
    ):
        with pytest.raises(AudioStorageError):
            resolve_storage_path(bad_key)

    with pytest.raises(AudioStorageError):
        save_audio_atomic("tts/a/b.wav", b"")

    key = build_storage_object_key(uuid.uuid4(), uuid.uuid4())
    wav = _fake_wav()
    sha, size = save_audio_atomic(key, wav)
    assert size == len(wav)
    assert sha == hashlib.sha256(wav).hexdigest()

    loaded = read_audio_verified(key, expected_checksum=sha, expected_size_bytes=size)
    assert loaded is not None and loaded[0] == wav

    # Tamper with file -> checksum mismatch rejected
    p = resolve_storage_path(key)
    p.write_bytes(wav[:-1] + b"\x99")
    with pytest.raises(AudioIntegrityError):
        read_audio_verified(key, expected_checksum=sha, expected_size_bytes=size)


@pytest.fixture()
def audio_env(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "AUTH_JWT_SECRET", "test-secret-key-for-audio-retrieval-tests-32b!")
    monkeypatch.setattr(settings, "AUTH_JWT_ISSUER", "nidanflow-test")
    monkeypatch.setattr(settings, "AUTH_JWT_AUDIENCE", "nidanflow-api-test")
    monkeypatch.setattr(settings, "AUTH_JWT_ALGORITHM", "HS256")
    monkeypatch.setattr(settings, "PRIVATE_AUDIO_STORAGE_DIR", str(tmp_path))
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

    wav_bytes = _fake_wav()
    sha = hashlib.sha256(wav_bytes).hexdigest()

    with SessionLocal() as s:
        org = Organization(name="Audio Org", organization_type="CLINIC_GROUP", status="ACTIVE")
        s.add(org)
        s.flush()
        clinic = Clinic(organization_id=org.id, name="Audio Clinic", clinic_code="AUD1", status="ACTIVE")
        s.add(clinic)
        s.flush()
        doc = User(email="doc@audio.local", full_name="Dr Audio", password_hash="$argon2id$test", account_status="ACTIVE")
        s.add(doc)
        s.flush()
        mem = ClinicMembership(clinic_id=clinic.id, user_id=doc.id, role="DOCTOR", status="ACTIVE")
        us = UserSession(
            user_id=doc.id,
            token_hash=hash_opaque_token(f"aud-{doc.id}"),
            token_family_id=uuid.uuid4(),
            expires_at=datetime.now(timezone.utc) + timedelta(hours=2),
        )
        pat_a = Patient(patient_reference="PAT-AUD-A", full_name="Patient A", preferred_language="kn")
        pat_b = Patient(patient_reference="PAT-AUD-B", full_name="Patient B", preferred_language="hi")
        s.add_all([mem, us, pat_a, pat_b])
        s.flush()

        acc_a = PatientAccount(patient_id=pat_a.id, email="pata@audio.local", password_hash="$argon2id$test", status="ACTIVE")
        acc_b = PatientAccount(patient_id=pat_b.id, email="patb@audio.local", password_hash="$argon2id$test", status="ACTIVE")
        s.add_all([acc_a, acc_b])
        s.flush()

        cons_app = Consultation(clinic_id=clinic.id, patient_id=pat_a.id, primary_doctor_user_id=doc.id, consultation_status="APPROVED", consultation_type="OPD")
        cons_draft = Consultation(clinic_id=clinic.id, patient_id=pat_a.id, primary_doctor_user_id=doc.id, consultation_status="DRAFT", consultation_type="OPD")
        s.add_all([cons_app, cons_draft])
        s.flush()

        ver_app = ClinicalRecordVersion(clinic_id=clinic.id, consultation_id=cons_app.id, version_number=1, record_status="APPROVED", prescription_intent="NO_MEDICATION_PRESCRIBED")
        ver_draft = ClinicalRecordVersion(clinic_id=clinic.id, consultation_id=cons_draft.id, version_number=1, record_status="DRAFT", prescription_intent="NOT_YET_DOCUMENTED")
        s.add_all([ver_app, ver_draft])
        s.flush()

        s.add(
            ClinicalApproval(
                clinic_id=clinic.id,
                consultation_id=cons_app.id,
                clinical_record_version_id=ver_app.id,
                approved_by_user_id=doc.id,
                approval_status="APPROVED",
                content_hash="a" * 64,
            )
        )

        # Approved artifact (valid file on disk)
        art_ok_id = uuid.uuid4()
        key_ok = build_storage_object_key(cons_app.id, art_ok_id)
        save_audio_atomic(key_ok, wav_bytes, expected_checksum=sha)
        art_ok = ConsultationArtifact(
            id=art_ok_id,
            clinic_id=clinic.id,
            consultation_id=cons_app.id,
            clinical_record_version_id=ver_app.id,
            artifact_type="PATIENT_SUMMARY_AUDIO",
            storage_object_key=key_ok,
            content_type="audio/wav",
            file_size_bytes=len(wav_bytes),
            checksum=sha,
        )

        # Deleted artifact
        art_del_id = uuid.uuid4()
        key_del = build_storage_object_key(cons_app.id, art_del_id)
        save_audio_atomic(key_del, wav_bytes, expected_checksum=sha)
        art_del = ConsultationArtifact(
            id=art_del_id,
            clinic_id=clinic.id,
            consultation_id=cons_app.id,
            clinical_record_version_id=ver_app.id,
            artifact_type="PATIENT_SUMMARY_AUDIO",
            storage_object_key=key_del,
            content_type="audio/wav",
            file_size_bytes=len(wav_bytes),
            checksum=sha,
            deleted_at=datetime.now(timezone.utc),
        )

        # Missing file artifact
        art_miss_id = uuid.uuid4()
        key_miss = build_storage_object_key(cons_app.id, art_miss_id)
        art_miss = ConsultationArtifact(
            id=art_miss_id,
            clinic_id=clinic.id,
            consultation_id=cons_app.id,
            clinical_record_version_id=ver_app.id,
            artifact_type="PATIENT_SUMMARY_AUDIO",
            storage_object_key=key_miss,
            content_type="audio/wav",
            file_size_bytes=len(wav_bytes),
            checksum=sha,
        )

        # Corrupted checksum artifact
        art_bad_id = uuid.uuid4()
        key_bad = build_storage_object_key(cons_app.id, art_bad_id)
        save_audio_atomic(key_bad, wav_bytes, expected_checksum=sha)
        resolve_storage_path(key_bad).write_bytes(wav_bytes[:-1] + b"\xff")
        art_bad = ConsultationArtifact(
            id=art_bad_id,
            clinic_id=clinic.id,
            consultation_id=cons_app.id,
            clinical_record_version_id=ver_app.id,
            artifact_type="PATIENT_SUMMARY_AUDIO",
            storage_object_key=key_bad,
            content_type="audio/wav",
            file_size_bytes=len(wav_bytes),
            checksum=sha,
        )

        # Draft consultation artifact
        art_draft_id = uuid.uuid4()
        key_draft = build_storage_object_key(cons_draft.id, art_draft_id)
        save_audio_atomic(key_draft, wav_bytes, expected_checksum=sha)
        art_draft = ConsultationArtifact(
            id=art_draft_id,
            clinic_id=clinic.id,
            consultation_id=cons_draft.id,
            clinical_record_version_id=ver_draft.id,
            artifact_type="PATIENT_SUMMARY_AUDIO",
            storage_object_key=key_draft,
            content_type="audio/wav",
            file_size_bytes=len(wav_bytes),
            checksum=sha,
        )

        s.add_all([art_ok, art_del, art_miss, art_bad, art_draft])
        s.commit()

        tok_a = issue_patient_access_token(account_id=acc_a.id, patient_id=pat_a.id, email=acc_a.email)
        tok_b = issue_patient_access_token(account_id=acc_b.id, patient_id=pat_b.id, email=acc_b.email)
        tok_staff = issue_access_token(user_id=doc.id, session_id=us.id, email=doc.email)

    def _override_db():
        with SessionLocal() as db:
            yield db

    app.dependency_overrides[get_db_session] = _override_db
    try:
        with TestClient(app) as client:
            yield {
                "client": client,
                "wav": wav_bytes,
                "cons_app_id": cons_app.id,
                "cons_draft_id": cons_draft.id,
                "art_ok_id": art_ok_id,
                "art_del_id": art_del_id,
                "art_miss_id": art_miss_id,
                "art_bad_id": art_bad_id,
                "art_draft_id": art_draft_id,
                "h_pat_a": {"Authorization": f"Bearer {tok_a}"},
                "h_pat_b": {"Authorization": f"Bearer {tok_b}"},
                "h_staff": {"Authorization": f"Bearer {tok_staff}"},
            }
    finally:
        app.dependency_overrides.pop(get_db_session, None)


def test_patient_audio_retrieval_security_matrix(audio_env):
    client = audio_env["client"]
    c_app = audio_env["cons_app_id"]
    c_draft = audio_env["cons_draft_id"]

    # 1. Authorized patient retrieves approved consultation audio
    r_ok = client.get(
        f"/api/v2/patient/consultations/{c_app}/audio/{audio_env['art_ok_id']}",
        headers=audio_env["h_pat_a"],
    )
    assert r_ok.status_code == 200
    assert r_ok.content == audio_env["wav"]
    assert r_ok.headers["content-type"].startswith("audio/wav")
    assert r_ok.headers["cache-control"] == "no-store"
    assert r_ok.headers["x-content-type-options"] == "nosniff"

    # 2. Another patient cannot retrieve it
    assert (
        client.get(
            f"/api/v2/patient/consultations/{c_app}/audio/{audio_env['art_ok_id']}",
            headers=audio_env["h_pat_b"],
        ).status_code
        == 404
    )

    # 3. Unauthenticated request rejected
    assert (
        client.get(f"/api/v2/patient/consultations/{c_app}/audio/{audio_env['art_ok_id']}").status_code
        == 401
    )

    # 4. Staff token cannot access patient audio endpoint
    assert (
        client.get(
            f"/api/v2/patient/consultations/{c_app}/audio/{audio_env['art_ok_id']}",
            headers=audio_env["h_staff"],
        ).status_code
        in (401, 403)
    )

    # 5. Draft consultation audio cannot be retrieved
    assert (
        client.get(
            f"/api/v2/patient/consultations/{c_draft}/audio/{audio_env['art_draft_id']}",
            headers=audio_env["h_pat_a"],
        ).status_code
        == 404
    )

    # 6. Deleted artifact cannot be retrieved
    assert (
        client.get(
            f"/api/v2/patient/consultations/{c_app}/audio/{audio_env['art_del_id']}",
            headers=audio_env["h_pat_a"],
        ).status_code
        == 404
    )

    # 7. Missing file returns controlled 404 without leaking path
    r_miss = client.get(
        f"/api/v2/patient/consultations/{c_app}/audio/{audio_env['art_miss_id']}",
        headers=audio_env["h_pat_a"],
    )
    assert r_miss.status_code == 404
    assert "private_audio" not in r_miss.text

    # 8. Checksum mismatch returns controlled 500 without leaking path
    r_bad = client.get(
        f"/api/v2/patient/consultations/{c_app}/audio/{audio_env['art_bad_id']}",
        headers=audio_env["h_pat_a"],
    )
    assert r_bad.status_code == 500
    assert "private_audio" not in r_bad.text
