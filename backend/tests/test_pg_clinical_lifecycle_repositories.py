"""WP-03C.3.2: Disposable PostgreSQL tests for Migration 0007 and TenantScopedRepository.

Executed strictly against a disposable database via `TEST_PG_DATABASE_URL` as `nidanflow_app`.
Never falls back to `DATABASE_URL` and explicitly rejects the live `nidanflow` database.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from urllib.parse import urlparse
import uuid

from alembic import command
from alembic.config import Config
from fastapi import HTTPException
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import Session

from db.models import (
    ClinicalApproval,
    ClinicalCorrectionEvent,
    ClinicalRecordVersion,
    ConsentEvent,
    PrescriptionItem,
    SpeakerMapping,
    TranscriptSegment,
    TranscriptionJob,
)
from db.repositories import TenantScopedRepository
from db.session import _attach_pool_reset_listener
from services.auth.base import StaffRole, TenantContext
from services.auth.rls import set_rls_tenant_context


def _validate_test_pg_url(raw_url: str) -> str:
    url = (raw_url or "").strip()
    if not url or not url.startswith("postgres"):
        pytest.skip(
            "TEST_PG_DATABASE_URL is not set; clinical repository PG tests never fall back to DATABASE_URL."
        )
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://") and "+psycopg" not in url:
        url = "postgresql+psycopg://" + url[len("postgresql://"):]

    parsed = urlparse(url.replace("postgresql+psycopg://", "postgresql://"))
    db_name = (parsed.path or "").lstrip("/").lower()
    if not db_name or db_name == "nidanflow":
        raise RuntimeError(
            f"Refusing to run PostgreSQL clinical lifecycle tests against '{db_name or '<empty>'}'."
        )
    return url


@pytest.fixture(scope="module")
def app_engine():
    url = _validate_test_pg_url(os.getenv("TEST_PG_DATABASE_URL", ""))
    eng = _attach_pool_reset_listener(
        create_engine(url, pool_size=2, max_overflow=0, pool_pre_ping=True, future=True)
    )
    with eng.connect() as conn:
        db_name = conn.execute(text("SELECT current_database()")).scalar_one()
        if str(db_name).lower() == "nidanflow":
            raise RuntimeError("Refusing to run against live 'nidanflow' database.")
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
def two_clinic_contexts(app_engine):
    org_id = uuid.uuid4()
    c1_id = uuid.uuid4()
    c2_id = uuid.uuid4()
    d1_id = uuid.uuid4()
    d2_id = uuid.uuid4()
    m1_id = uuid.uuid4()
    m2_id = uuid.uuid4()

    with Session(app_engine) as s:
        s.execute(
            text("INSERT INTO organizations (id, name, organization_type, status) VALUES (:id, :n, 'CLINIC_GROUP', 'ACTIVE')"),
            {"id": str(org_id), "n": f"Org-{org_id.hex[:6]}"},
        )
        s.execute(
            text("INSERT INTO clinics (id, organization_id, name, clinic_code, status) VALUES (:id, :o, 'Clinic A', :c, 'ACTIVE')"),
            {"id": str(c1_id), "o": str(org_id), "c": f"CA-{c1_id.hex[:6]}"},
        )
        s.execute(
            text("INSERT INTO clinics (id, organization_id, name, clinic_code, status) VALUES (:id, :o, 'Clinic B', :c, 'ACTIVE')"),
            {"id": str(c2_id), "o": str(org_id), "c": f"CB-{c2_id.hex[:6]}"},
        )
        s.execute(
            text("INSERT INTO users (id, email, full_name, password_hash, account_status) VALUES (:id, :e, 'Dr A', '$argon2id$v=19$m=65536,t=3,p=4$d$d', 'ACTIVE')"),
            {"id": str(d1_id), "e": f"dra-{d1_id.hex[:6]}@test.local"},
        )
        s.execute(
            text("INSERT INTO users (id, email, full_name, password_hash, account_status) VALUES (:id, :e, 'Dr B', '$argon2id$v=19$m=65536,t=3,p=4$d$d', 'ACTIVE')"),
            {"id": str(d2_id), "e": f"drb-{d2_id.hex[:6]}@test.local"},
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
        s.commit()

    ctx_a = TenantContext(
        user_id=d1_id,
        organization_id=org_id,
        clinic_id=c1_id,
        role=StaffRole.DOCTOR,
        membership_id=m1_id,
        request_reference="wp03c32-a",
    )
    ctx_b = TenantContext(
        user_id=d2_id,
        organization_id=org_id,
        clinic_id=c2_id,
        role=StaffRole.DOCTOR,
        membership_id=m2_id,
        request_reference="wp03c32-b",
    )
    return ctx_a, ctx_b


def test_migration_0007_schema_and_safe_downgrade_block(app_engine, monkeypatch):
    with Session(app_engine) as s:
        cols = s.execute(
            text(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND ("
                "(table_name = 'consent_events' AND column_name = 'consent_token_hash') OR "
                "(table_name = 'transcription_jobs' AND column_name IN ('language_preference', 'duration_seconds', 'error_message')) OR "
                "(table_name = 'transcript_segments' AND column_name = 'transcription_job_id') OR "
                "(table_name = 'speaker_mappings' AND column_name = 'segment_overrides_json') OR "
                "(table_name = 'clinical_record_versions' AND column_name IN ('detected_language', 'language_preference', 'speaker_mapping_confirmed', 'patient_reported_vitals_json')) OR "
                "(table_name = 'prescription_items' AND column_name IN ('uncertain', 'source_type')) OR "
                "(table_name = 'consultation_artifacts' AND column_name IN ('clinical_record_version_id', 'language_code')) OR "
                "(table_name = 'communication_records' AND column_name = 'language_code')"
                ")"
            )
        ).all()
        assert len(cols) == 15

    mig_url = os.getenv("TEST_PG_MIGRATION_URL", "").strip()
    if mig_url:
        mig_engine = create_engine(mig_url, future=True)
        try:
            with Session(mig_engine) as ms:
                ms.execute(text("SET ROLE nidanflow_owner"))
                rev = ms.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                assert rev == "0008_integrity_consent_expiry"
        finally:
            mig_engine.dispose()

        backend_dir = Path(__file__).resolve().parents[1]
        monkeypatch.setenv("MIGRATION_DATABASE_URL", mig_url)
        cfg = Config(str(backend_dir / "alembic.ini"))
        cfg.set_main_option("script_location", str(backend_dir / "alembic"))
        with pytest.raises(RuntimeError, match="Downgrading 0008_integrity_consent_expiry is blocked"):
            command.downgrade(cfg, "0007_clinical_lifecycle")


def test_full_clinical_lifecycle_persistence_and_tenant_isolation(app_engine, two_clinic_contexts):
    ctx_a, ctx_b = two_clinic_contexts

    # 1. Patient creation & duplicate-safe resolution in Clinic A
    with Session(app_engine, expire_on_commit=False) as s:
        set_rls_tenant_context(s, ctx_a.clinic_id)
        cp1, p1 = TenantScopedRepository.create_or_resolve_clinic_patient(
            s,
            ctx_a,
            patient_reference=f"REF-{uuid.uuid4().hex[:8]}",
            full_name="Synthetic Patient A",
            clinic_patient_number=f"MRN-{uuid.uuid4().hex[:6]}",
            preferred_language="kn",
        )
        # Re-resolving by same reference returns same patient without duplicate
        cp1_dup, _ = TenantScopedRepository.create_or_resolve_clinic_patient(
            s,
            ctx_a,
            patient_reference=p1.patient_reference,
            full_name="Synthetic Patient A",
            clinic_patient_number=cp1.clinic_patient_number,
        )
        assert cp1_dup.patient_id == p1.id

        # 2. Consultation creation
        cons = TenantScopedRepository.create_consultation(s, ctx_a, patient_id=p1.id)

        # 3. Consent recording (token hashed, never raw) + revocation as new event
        ev_grant, raw_tok = TenantScopedRepository.record_consent_event(
            s, ctx_a, consultation_id=cons.id, consent_type="RECORDING", decision="GRANTED"
        )
        assert raw_tok and ev_grant.consent_token_hash == hashlib.sha256(raw_tok.encode()).hexdigest()
        assert ev_grant.consent_token_hash != raw_tok
        TenantScopedRepository.verify_recording_consent(s, ctx_a, cons.id, raw_tok)
        with pytest.raises(HTTPException) as bad_tok:
            TenantScopedRepository.verify_recording_consent(s, ctx_a, cons.id, "wrong-token")
        assert bad_tok.value.status_code == 403
        s.commit()

    # Consent append-only check under nidanflow_app
    with Session(app_engine) as s:
        set_rls_tenant_context(s, ctx_a.clinic_id)
        with pytest.raises(ProgrammingError):
            s.execute(text("UPDATE consent_events SET decision = 'REVOKED'"))
        s.rollback()

    # 4. Transcription job & segments persist across new sessions
    with Session(app_engine, expire_on_commit=False) as s:
        set_rls_tenant_context(s, ctx_a.clinic_id)
        job = TenantScopedRepository.create_transcription_job(
            s,
            ctx_a,
            consultation_id=cons.id,
            provider="sarvam:saaras-v4-batch",
            processing_mode="batch",
            status="processing",
            language_preference="kn",
            duration_seconds=42.5,
            provider_job_reference="sarvam-job-123",
        )
        TenantScopedRepository.update_transcription_job(s, ctx_a, job_id=job.id, status="completed")
        segs = TenantScopedRepository.persist_transcript_segments(
            s,
            ctx_a,
            consultation_id=cons.id,
            transcription_job_id=job.id,
            segments=[
                {"segment_id": "seg-001", "speaker_id": "SPEAKER_00", "start_time": 0.0, "end_time": 4.2, "text": "Doctor speaking", "language": "kn"},
                {"segment_id": "seg-002", "speaker_id": "SPEAKER_00", "start_time": 4.3, "end_time": 8.0, "text": "Patient reply", "language": "kn"},
            ],
        )
        assert len(segs) == 2

        # 5. Speaker mappings + per-segment overrides
        TenantScopedRepository.save_speaker_mappings(
            s,
            ctx_a,
            consultation_id=cons.id,
            mappings=[{"speaker_id": "SPEAKER_00", "assigned_role": "DOCTOR"}],
            segment_overrides=[{"segment_id": "seg-002", "assigned_role": "PATIENT"}],
        )

        # 6. Clinical record version (separate patient-reported vs doctor-measured vitals) + Rx + provenance
        ver1 = TenantScopedRepository.create_clinical_record_version(
            s,
            ctx_a,
            consultation_id=cons.id,
            chief_complaint="Fever for 2 days",
            symptom_duration="2 days",
            clinical_assessment="Viral fever",
            vitals_json={"bp": "120/80 mmHg", "pulse": "78 bpm"},
            patient_reported_vitals_json={"temperature": "101 F (patient reported)"},
            patient_summary_json={"language": "kn", "localized_text": "ಜ್ವರಕ್ಕೆ ವಿಶ್ರಾಂತಿ ಪಡೆಯಿರಿ.", "english_text": "Take rest for fever."},
            prescription_intent="PRESCRIBED",
            detected_language="kn",
            language_preference="kn",
            speaker_mapping_confirmed=True,
        )
        TenantScopedRepository.persist_prescription_and_provenance(
            s,
            ctx_a,
            consultation_id=cons.id,
            version_id=ver1.id,
            prescription_items=[
                {
                    "medicine_name": "Dolo 650",
                    "dosage": "650 mg",
                    "frequency": "SOS",
                    "duration": "3 days",
                    "validation_status": "VERIFIED",
                    "uncertain": False,
                    "source_type": "CLINICIAN_ENTERED",
                }
            ],
            provenance_entries=[
                {
                    "clinical_field": "chief_complaint",
                    "source_segment_id": segs[1].id,
                    "source_speaker_id": "SPEAKER_00",
                    "source_role": "PATIENT",
                    "extraction_confidence_category": "HIGH",
                    "attribution_status": "CONFIRMED",
                }
            ],
        )

        # 7. Server-side canonical hash & approval (ignores untrusted client hash)
        expected_hash = TenantScopedRepository.compute_canonical_content_hash(s, ctx_a, cons.id, ver1.id)
        assert expected_hash == TenantScopedRepository.compute_canonical_content_hash(s, ctx_a, cons.id, ver1.id)
        approval = TenantScopedRepository.approve_clinical_record_version(
            s, ctx_a, cons.id, ver1.id, content_hash="0" * 64
        )
        assert approval.content_hash == expected_hash
        s.commit()

    # 8. Simulate restart (new Session): verify persistence, corrections -> new version + approval invalidation, artifacts & handoff
    with Session(app_engine, expire_on_commit=False) as s:
        set_rls_tenant_context(s, ctx_a.clinic_id)
        reloaded_segs = s.execute(
            select(TranscriptSegment).where(TranscriptSegment.consultation_id == cons.id)
        ).scalars().all()
        assert len(reloaded_segs) == 2

        reloaded_spk = s.execute(
            select(SpeakerMapping).where(SpeakerMapping.consultation_id == cons.id, SpeakerMapping.invalidated_at.is_(None))
        ).scalar_one()
        assert reloaded_spk.segment_overrides_json == [{"segment_id": "seg-002", "assigned_role": "PATIENT"}]

        reloaded_ver1 = TenantScopedRepository.get_clinical_record_version(s, ctx_a, ver1.id)
        assert reloaded_ver1.vitals_json == {"bp": "120/80 mmHg", "pulse": "78 bpm"}
        assert reloaded_ver1.patient_reported_vitals_json == {"temperature": "101 F (patient reported)"}

        # Record non-applied correction attempt (AMBIGUOUS)
        amb = TenantScopedRepository.record_correction_event(
            s, ctx_a, consultation_id=cons.id, correction_type="MEDICATION", status="AMBIGUOUS",
            original_record_version_id=ver1.id, affected_field="dosage",
        )
        assert amb.status == "AMBIGUOUS"

        # Apply correction -> creates version 2 & invalidates approval 1
        ver2, corr = TenantScopedRepository.apply_correction_create_version(
            s,
            ctx_a,
            consultation_id=cons.id,
            original_version_id=ver1.id,
            correction_type="MEDICATION",
            affected_field="duration",
            updated_prescriptions=[
                {
                    "medicine_name": "Dolo 650",
                    "dosage": "650 mg",
                    "frequency": "SOS",
                    "duration": "5 days",
                    "validation_status": "VERIFIED",
                    "uncertain": False,
                    "source_type": "CLINICIAN_EDITED",
                }
            ],
            previous_value_reference="3 days",
            proposed_value_reference="5 days",
        )
        assert ver2.version_number == 2
        assert corr.status == "APPLIED"
        old_app = s.execute(select(ClinicalApproval).where(ClinicalApproval.id == approval.id)).scalar_one()
        assert old_app.approval_status == "INVALIDATED"

        # Artifacts & communication handoff (never fabricates DELIVERED)
        art = TenantScopedRepository.record_consultation_artifact(
            s,
            ctx_a,
            consultation_id=cons.id,
            artifact_type="TTS_SUMMARY_AUDIO",
            storage_object_key=f"tts/{cons.id}/{ver2.id}.wav",
            content_type="audio/wav",
            file_size_bytes=4096,
            duration_seconds=12,
            checksum="sha256:abc",
            clinical_record_version_id=ver2.id,
            language_code="kn",
        )
        assert art.clinical_record_version_id == ver2.id

        comm = TenantScopedRepository.record_communication_handoff(
            s,
            ctx_a,
            consultation_id=cons.id,
            clinical_record_version_id=ver2.id,
            communication_channel="WHATSAPP",
            language_code="kn",
            consent_event_id=ev_grant.id,
            status="DELIVERED",  # no provider_reference -> must downgrade to HANDOFF_INITIATED
        )
        assert comm.status == "HANDOFF_INITIATED"

        # Revoke recording consent via new event
        ev_rev, _ = TenantScopedRepository.record_consent_event(
            s, ctx_a, consultation_id=cons.id, consent_type="RECORDING", decision="REVOKED"
        )
        assert ev_rev.id != ev_grant.id
        with pytest.raises(HTTPException) as rev_err:
            TenantScopedRepository.verify_recording_consent(s, ctx_a, cons.id, raw_tok)
        assert rev_err.value.status_code == 403
        s.commit()

    # 9. Cross-clinic isolation: Clinic B cannot read or reference Clinic A's patient/consultation
    with Session(app_engine) as s:
        set_rls_tenant_context(s, ctx_b.clinic_id)
        with pytest.raises(HTTPException) as not_found_cons:
            TenantScopedRepository.get_consultation(s, ctx_b, cons.id)
        assert not_found_cons.value.status_code == 404
        with pytest.raises(HTTPException) as not_found_pat:
            TenantScopedRepository.create_consultation(s, ctx_b, patient_id=p1.id)
        assert not_found_pat.value.status_code == 404
