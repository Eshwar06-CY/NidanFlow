"""WP-03C.3.2-R1: Hash sensitivity, composite FK, consent expiry, and multi-connection concurrency tests.

Executed strictly against a disposable PostgreSQL database via `TEST_PG_DATABASE_URL` as `nidanflow_app`.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import os
import threading
from urllib.parse import urlparse
import uuid

from fastapi import HTTPException
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from db.models import (
    ClinicalApproval,
    ClinicalProvenance,
    ClinicalRecordVersion,
    ConsentEvent,
    PrescriptionItem,
    SpeakerMapping,
)
from db.repositories import TenantScopedRepository
from db.session import _attach_pool_reset_listener
from services.auth.base import StaffRole, TenantContext
from services.auth.rls import set_rls_tenant_context


def _validate_test_pg_url(raw_url: str) -> str:
    url = (raw_url or "").strip()
    if not url or not url.startswith("postgres"):
        pytest.skip("TEST_PG_DATABASE_URL is not set; R1 hardening PG tests require disposable DB.")
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://") and "+psycopg" not in url:
        url = "postgresql+psycopg://" + url[len("postgresql://"):]

    parsed = urlparse(url.replace("postgresql+psycopg://", "postgresql://"))
    db_name = (parsed.path or "").lstrip("/").lower()
    if not db_name or db_name == "nidanflow":
        raise RuntimeError(f"Refusing to run R1 hardening tests against '{db_name or '<empty>'}'.")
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
def clinic_ctx(app_engine):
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
            {"id": str(org_id), "n": f"R1Org-{org_id.hex[:6]}"},
        )
        s.execute(
            text("INSERT INTO clinics (id, organization_id, name, clinic_code, status) VALUES (:id, :o, 'R1 Clinic A', :c, 'ACTIVE')"),
            {"id": str(c1_id), "o": str(org_id), "c": f"R1A-{c1_id.hex[:6]}"},
        )
        s.execute(
            text("INSERT INTO clinics (id, organization_id, name, clinic_code, status) VALUES (:id, :o, 'R1 Clinic B', :c, 'ACTIVE')"),
            {"id": str(c2_id), "o": str(org_id), "c": f"R1B-{c2_id.hex[:6]}"},
        )
        s.execute(
            text("INSERT INTO users (id, email, full_name, password_hash, account_status) VALUES (:id, :e, 'Dr R1 A', '$argon2id$v=19$m=65536,t=3,p=4$d$d', 'ACTIVE')"),
            {"id": str(d1_id), "e": f"r1a-{d1_id.hex[:6]}@test.local"},
        )
        s.execute(
            text("INSERT INTO users (id, email, full_name, password_hash, account_status) VALUES (:id, :e, 'Dr R1 B', '$argon2id$v=19$m=65536,t=3,p=4$d$d', 'ACTIVE')"),
            {"id": str(d2_id), "e": f"r1b-{d2_id.hex[:6]}@test.local"},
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

    return (
        TenantContext(user_id=d1_id, organization_id=org_id, clinic_id=c1_id, role=StaffRole.DOCTOR, membership_id=m1_id),
        TenantContext(user_id=d2_id, organization_id=org_id, clinic_id=c2_id, role=StaffRole.DOCTOR, membership_id=m2_id),
    )


def _create_full_consultation(session: Session, ctx: TenantContext):
    _, pat = TenantScopedRepository.create_or_resolve_clinic_patient(
        session,
        ctx,
        patient_reference=f"R1REF-{uuid.uuid4().hex[:8]}",
        full_name="Synthetic R1 Patient",
        clinic_patient_number=f"R1MRN-{uuid.uuid4().hex[:6]}",
    )
    cons = TenantScopedRepository.create_consultation(session, ctx, patient_id=pat.id)
    TenantScopedRepository.save_speaker_mappings(
        session,
        ctx,
        consultation_id=cons.id,
        mappings=[{"speaker_id": "SPEAKER_00", "assigned_role": "DOCTOR"}],
        segment_overrides=[
            {"segment_id": "seg-002", "assigned_role": "PATIENT"},
            {"segment_id": "seg-001", "assigned_role": "DOCTOR"},
        ],
    )
    ver = TenantScopedRepository.create_clinical_record_version(
        session,
        ctx,
        consultation_id=cons.id,
        chief_complaint="Fever",
        symptom_duration="2 days",
        clinical_assessment="Viral fever",
        vitals_json={"bp": "120/80", "pulse": "76"},
        patient_reported_vitals_json={"temperature": "101 F"},
        lifestyle_advice="Hydration",
        precautions="Return if persistent",
        follow_up="3 days",
        patient_summary_json={"language": "kn", "localized_text": "ವಿಶ್ರಾಂತಿ ಪಡೆಯಿರಿ", "english_text": "Take rest"},
        historical_medications=["Metformin 500mg"],
        allergies=["Penicillin"],
        medical_history=["Type 2 Diabetes"],
        caregiver_context=["Spouse present"],
        unassigned_clinical_flags=[],
        no_medication_decision_evidence="",
        prescription_intent="PRESCRIBED",
        detected_language="kn",
        language_preference="kn",
        speaker_mapping_confirmed=True,
    )
    rx_rows, prov_rows = TenantScopedRepository.persist_prescription_and_provenance(
        session,
        ctx,
        consultation_id=cons.id,
        version_id=ver.id,
        prescription_items=[
            {
                "medicine_name": "Dolo 650",
                "dosage": "650 mg",
                "frequency": "SOS",
                "duration": "3 days",
                "instructions": "After food",
                "validation_status": "VERIFIED",
                "uncertain": False,
                "source_type": "CLINICIAN_ENTERED",
            }
        ],
        provenance_entries=[
            {
                "clinical_field": "chief_complaint",
                "source_speaker_id": "SPEAKER_00",
                "source_role": "PATIENT",
                "extraction_confidence_category": "HIGH",
                "attribution_status": "CONFIRMED",
            }
        ],
    )
    return pat, cons, ver, rx_rows[0], prov_rows[0]


def test_a_canonical_hash_determinism_and_field_sensitivity(app_engine, clinic_ctx):
    ctx_a, _ = clinic_ctx
    with Session(app_engine, expire_on_commit=False) as s:
        set_rls_tenant_context(s, ctx_a.clinic_id)
        _, cons, ver, rx, prov = _create_full_consultation(s, ctx_a)
        base_hash = TenantScopedRepository.compute_canonical_content_hash(s, ctx_a, cons.id, ver.id)

        # Equivalent dict key order & reordered segment overrides produce identical hash
        ver.vitals_json = {"pulse": "76", "bp": "120/80"}
        spk = s.execute(select(SpeakerMapping).where(SpeakerMapping.consultation_id == cons.id)).scalar_one()
        spk.segment_overrides_json = [
            {"segment_id": "seg-001", "assigned_role": "DOCTOR"},
            {"segment_id": "seg-002", "assigned_role": "PATIENT"},
        ]
        s.flush()
        assert TenantScopedRepository.compute_canonical_content_hash(s, ctx_a, cons.id, ver.id) == base_hash

        # Changing each clinically relevant field MUST change the hash
        mutations = [
            ("chief_complaint", lambda: setattr(ver, "chief_complaint", "Cough")),
            ("symptom_duration", lambda: setattr(ver, "symptom_duration", "5 days")),
            ("clinical_assessment", lambda: setattr(ver, "clinical_assessment", "URI")),
            ("vitals_json", lambda: setattr(ver, "vitals_json", {"bp": "130/85", "pulse": "76"})),
            ("patient_reported_vitals_json", lambda: setattr(ver, "patient_reported_vitals_json", {"temperature": "102 F"})),
            ("lifestyle_advice", lambda: setattr(ver, "lifestyle_advice", "Warm fluids")),
            ("precautions", lambda: setattr(ver, "precautions", "Monitor fever")),
            ("follow_up", lambda: setattr(ver, "follow_up", "5 days")),
            ("allergies", lambda: setattr(ver, "allergies", ["Sulfa"])),
            ("historical_medications", lambda: setattr(ver, "historical_medications", ["Aspirin"])),
            ("medical_history", lambda: setattr(ver, "medical_history", ["Hypertension"])),
            ("caregiver_context", lambda: setattr(ver, "caregiver_context", ["Daughter present"])),
            ("unassigned_clinical_flags", lambda: setattr(ver, "unassigned_clinical_flags", ["Unresolved statement"])),
            ("no_medication_decision_evidence", lambda: setattr(ver, "no_medication_decision_evidence", "Doctor stated none")),
            ("detected_language", lambda: setattr(ver, "detected_language", "hi")),
            ("language_preference", lambda: setattr(ver, "language_preference", "en")),
            ("speaker_mapping_confirmed", lambda: setattr(ver, "speaker_mapping_confirmed", False)),
            ("patient_summary_json", lambda: setattr(ver, "patient_summary_json", {"language": "kn", "localized_text": "Changed", "english_text": "Take rest"})),
            ("rx_uncertain", lambda: setattr(rx, "uncertain", True)),
            ("rx_instructions", lambda: setattr(rx, "instructions", "Before food")),
            ("rx_source_type", lambda: setattr(rx, "source_type", "CLINICIAN_EDITED")),
            ("provenance", lambda: setattr(prov, "source_role", "DOCTOR")),
            ("segment_override", lambda: setattr(spk, "segment_overrides_json", [{"segment_id": "seg-002", "assigned_role": "CAREGIVER"}])),
        ]
        seen = {base_hash}
        for name, mutate in mutations:
            mutate()
            s.flush()
            new_h = TenantScopedRepository.compute_canonical_content_hash(s, ctx_a, cons.id, ver.id)
            assert new_h not in seen, f"Hash did not change after mutating {name}"
            seen.add(new_h)
        s.rollback()


def test_b_same_consultation_transcript_job_composite_fk(app_engine, clinic_ctx):
    ctx_a, ctx_b = clinic_ctx
    with Session(app_engine, expire_on_commit=False) as s:
        set_rls_tenant_context(s, ctx_a.clinic_id)
        _, pat = TenantScopedRepository.create_or_resolve_clinic_patient(
            s, ctx_a, patient_reference=f"FKP-{uuid.uuid4().hex[:8]}", full_name="FK Pat", clinic_patient_number=f"FKM-{uuid.uuid4().hex[:6]}"
        )
        cons_1 = TenantScopedRepository.create_consultation(s, ctx_a, patient_id=pat.id)
        cons_2 = TenantScopedRepository.create_consultation(s, ctx_a, patient_id=pat.id)
        job_1 = TenantScopedRepository.create_transcription_job(
            s, ctx_a, consultation_id=cons_1.id, provider="sarvam", processing_mode="sync", status="completed"
        )
        # Valid same-clinic, same-consultation succeeds
        segs = TenantScopedRepository.persist_transcript_segments(
            s, ctx_a, consultation_id=cons_1.id, transcription_job_id=job_1.id,
            segments=[{"segment_id": "seg-1", "speaker_id": "SPK_0", "text": "Hello"}],
        )
        assert len(segs) == 1
        s.commit()

    # Same-clinic, different-consultation fails in repository
    with Session(app_engine) as s:
        set_rls_tenant_context(s, ctx_a.clinic_id)
        with pytest.raises(HTTPException) as exc:
            TenantScopedRepository.persist_transcript_segments(
                s, ctx_a, consultation_id=cons_2.id, transcription_job_id=job_1.id,
                segments=[{"segment_id": "seg-2", "speaker_id": "SPK_0", "text": "Mismatch"}],
            )
        assert exc.value.status_code == 400
        s.rollback()

    # Bypassing repository via direct SQL INSERT still fails at DB composite FK level
    with Session(app_engine) as s:
        set_rls_tenant_context(s, ctx_a.clinic_id)
        with pytest.raises(IntegrityError):
            s.execute(
                text(
                    "INSERT INTO transcript_segments (id, clinic_id, consultation_id, transcription_job_id, segment_reference, speaker_id, transcript_text) "
                    "VALUES (:id, :cid, :cons, :job, 'seg-bypass', 'SPK_0', 'Bypass')"
                ),
                {"id": str(uuid.uuid4()), "cid": str(ctx_a.clinic_id), "cons": str(cons_2.id), "job": str(job_1.id)},
            )
        s.rollback()

    # Cross-clinic fails
    with Session(app_engine) as s:
        set_rls_tenant_context(s, ctx_b.clinic_id)
        with pytest.raises(HTTPException) as exc:
            TenantScopedRepository.persist_transcript_segments(
                s, ctx_b, consultation_id=cons_1.id, transcription_job_id=job_1.id,
                segments=[{"segment_id": "seg-3", "speaker_id": "SPK_0", "text": "Cross"}],
            )
        assert exc.value.status_code == 404


def test_c_consent_expiry_binding_and_revocation(app_engine, clinic_ctx):
    ctx_a, ctx_b = clinic_ctx
    t0 = datetime(2026, 12, 12, 10, 0, 0, tzinfo=timezone.utc)
    with Session(app_engine, expire_on_commit=False) as s:
        set_rls_tenant_context(s, ctx_a.clinic_id)
        _, pat = TenantScopedRepository.create_or_resolve_clinic_patient(
            s, ctx_a, patient_reference=f"CONSP-{uuid.uuid4().hex[:8]}", full_name="Consent Pat", clinic_patient_number=f"CONSM-{uuid.uuid4().hex[:6]}"
        )
        cons = TenantScopedRepository.create_consultation(s, ctx_a, patient_id=pat.id)

        # Out-of-bounds TTL rejected
        with pytest.raises(HTTPException):
            TenantScopedRepository.record_consent_event(
                s, ctx_a, consultation_id=cons.id, consent_type="RECORDING", decision="GRANTED", ttl_seconds=10
            )

        ev, tok = TenantScopedRepository.record_consent_event(
            s, ctx_a, consultation_id=cons.id, consent_type="RECORDING", decision="GRANTED", ttl_seconds=120, now=t0
        )
        assert ev.expires_at == t0 + timedelta(seconds=120)
        assert ev.consent_token_hash != tok

        # Valid before expiry
        TenantScopedRepository.verify_recording_consent(
            s, ctx_a, cons.id, tok, patient_id=pat.id, purpose="ambient_clinical_recording", now=t0 + timedelta(seconds=60)
        )
        # Wrong patient / purpose / clinic fails
        with pytest.raises(HTTPException):
            TenantScopedRepository.verify_recording_consent(s, ctx_a, cons.id, tok, patient_id=uuid.uuid4(), now=t0 + timedelta(seconds=10))
        with pytest.raises(HTTPException):
            TenantScopedRepository.verify_recording_consent(s, ctx_a, cons.id, tok, purpose="other", now=t0 + timedelta(seconds=10))
        # Expired fails
        with pytest.raises(HTTPException, match="expired") as exp_err:
            TenantScopedRepository.verify_recording_consent(s, ctx_a, cons.id, tok, now=t0 + timedelta(seconds=120))
        assert exp_err.value.status_code == 403

        # Historical NULL-expiry grant row fails closed
        s.add(
            ConsentEvent(
                clinic_id=ctx_a.clinic_id,
                consultation_id=cons.id,
                patient_id=pat.id,
                consent_type="RECORDING",
                decision="GRANTED",
                consent_version="1.0.0",
                purpose="ambient_clinical_recording",
                captured_at=t0 + timedelta(seconds=200),
                capture_method="LEGACY",
                consent_token_hash=ev.consent_token_hash,
                expires_at=None,
            )
        )
        s.flush()
        with pytest.raises(HTTPException):
            TenantScopedRepository.verify_recording_consent(s, ctx_a, cons.id, tok, now=t0 + timedelta(seconds=201))

        # Fresh grant then revocation invalidates token
        _, tok2 = TenantScopedRepository.record_consent_event(
            s, ctx_a, consultation_id=cons.id, consent_type="RECORDING", decision="GRANTED", ttl_seconds=300, now=t0 + timedelta(seconds=300)
        )
        TenantScopedRepository.record_consent_event(
            s, ctx_a, consultation_id=cons.id, consent_type="RECORDING", decision="REVOKED", now=t0 + timedelta(seconds=310)
        )
        with pytest.raises(HTTPException):
            TenantScopedRepository.verify_recording_consent(s, ctx_a, cons.id, tok2, now=t0 + timedelta(seconds=320))
        s.commit()

    with Session(app_engine) as s:
        set_rls_tenant_context(s, ctx_b.clinic_id)
        with pytest.raises(HTTPException):
            TenantScopedRepository.verify_recording_consent(s, ctx_b, cons.id, tok2, now=t0 + timedelta(seconds=305))


def test_d_concurrent_approval_vs_correction_and_mapping(app_engine, clinic_ctx):
    ctx_a, _ = clinic_ctx

    # Scenario A: Concurrent approval vs correction
    with Session(app_engine, expire_on_commit=False) as s:
        set_rls_tenant_context(s, ctx_a.clinic_id)
        _, cons_a, ver_a, _, _ = _create_full_consultation(s, ctx_a)
        s.commit()

    barrier_a = threading.Barrier(2, timeout=10)

    def run_approve():
        with Session(app_engine) as s1:
            set_rls_tenant_context(s1, ctx_a.clinic_id)
            barrier_a.wait(timeout=10)
            TenantScopedRepository.approve_clinical_record_version(s1, ctx_a, cons_a.id, ver_a.id)
            s1.commit()

    def run_correct():
        with Session(app_engine) as s2:
            set_rls_tenant_context(s2, ctx_a.clinic_id)
            barrier_a.wait(timeout=10)
            TenantScopedRepository.apply_correction_create_version(
                s2, ctx_a, consultation_id=cons_a.id, original_version_id=ver_a.id,
                correction_type="NOTE", affected_field="clinical_assessment",
                updated_fields={"clinical_assessment": "Updated URI"},
            )
            s2.commit()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(run_approve)
        f2 = pool.submit(run_correct)
        f1.result(timeout=15)
        f2.result(timeout=15)

    with Session(app_engine) as s:
        set_rls_tenant_context(s, ctx_a.clinic_id)
        active = s.execute(
            select(ClinicalApproval).where(
                ClinicalApproval.consultation_id == cons_a.id,
                ClinicalApproval.approval_status == "APPROVED",
            )
        ).scalars().all()
        assert len(active) <= 1
        versions = s.execute(
            select(ClinicalRecordVersion).where(ClinicalRecordVersion.consultation_id == cons_a.id)
        ).scalars().all()
        assert len(versions) == 2

    # Scenario B: Two simultaneous approvals
    with Session(app_engine, expire_on_commit=False) as s:
        set_rls_tenant_context(s, ctx_a.clinic_id)
        _, cons_b, ver_b, _, _ = _create_full_consultation(s, ctx_a)
        s.commit()

    barrier_b = threading.Barrier(2, timeout=10)

    def run_sim_approve():
        with Session(app_engine) as s_sim:
            set_rls_tenant_context(s_sim, ctx_a.clinic_id)
            barrier_b.wait(timeout=10)
            TenantScopedRepository.approve_clinical_record_version(s_sim, ctx_a, cons_b.id, ver_b.id)
            s_sim.commit()

    with ThreadPoolExecutor(max_workers=2) as pool:
        fa = pool.submit(run_sim_approve)
        fb = pool.submit(run_sim_approve)
        fa.result(timeout=15)
        fb.result(timeout=15)

    with Session(app_engine) as s:
        set_rls_tenant_context(s, ctx_a.clinic_id)
        active_b = s.execute(
            select(ClinicalApproval).where(
                ClinicalApproval.consultation_id == cons_b.id,
                ClinicalApproval.approval_status == "APPROVED",
            )
        ).scalars().all()
        assert len(active_b) == 1
        assert active_b[0].content_hash == TenantScopedRepository.compute_canonical_content_hash(
            s, ctx_a, cons_b.id, ver_b.id
        )

    # Scenario C: Speaker mapping update vs approval
    with Session(app_engine, expire_on_commit=False) as s:
        set_rls_tenant_context(s, ctx_a.clinic_id)
        _, cons_c, ver_c, _, _ = _create_full_consultation(s, ctx_a)
        s.commit()

    barrier_c = threading.Barrier(2, timeout=10)

    def run_map_update():
        with Session(app_engine) as sm:
            set_rls_tenant_context(sm, ctx_a.clinic_id)
            barrier_c.wait(timeout=10)
            TenantScopedRepository.save_speaker_mappings(
                sm, ctx_a, consultation_id=cons_c.id,
                mappings=[{"speaker_id": "SPEAKER_00", "assigned_role": "PATIENT"}],
                segment_overrides=[],
            )
            sm.commit()

    def run_approve_c():
        with Session(app_engine) as sa:
            set_rls_tenant_context(sa, ctx_a.clinic_id)
            barrier_c.wait(timeout=10)
            TenantScopedRepository.approve_clinical_record_version(sa, ctx_a, cons_c.id, ver_c.id)
            sa.commit()

    with ThreadPoolExecutor(max_workers=2) as pool:
        fm = pool.submit(run_map_update)
        fa_c = pool.submit(run_approve_c)
        fm.result(timeout=15)
        fa_c.result(timeout=15)

    with Session(app_engine) as s:
        set_rls_tenant_context(s, ctx_a.clinic_id)
        active_c = s.execute(
            select(ClinicalApproval).where(
                ClinicalApproval.consultation_id == cons_c.id,
                ClinicalApproval.approval_status == "APPROVED",
            )
        ).scalars().all()
        assert len(active_c) <= 1
        if active_c:
            assert active_c[0].content_hash == TenantScopedRepository.compute_canonical_content_hash(
                s, ctx_a, cons_c.id, ver_c.id
            )
