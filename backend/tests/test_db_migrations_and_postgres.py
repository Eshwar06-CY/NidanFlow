"""Database SQL script checks and PostgreSQL migration/constraint integration tests."""
from __future__ import annotations

import os
from pathlib import Path
import uuid

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from db.models import (
    ClinicalApproval,
    ClinicalRecordVersion,
    Clinic,
    ClinicPatient,
    ConsentEvent,
    Consultation,
    Organization,
    Patient,
    User,
)
from services.auth.rls import clear_rls_tenant_context, get_rls_tenant_context, set_rls_tenant_context

BACKEND_DIR = Path(__file__).resolve().parents[1]
SQL_DIR = BACKEND_DIR / "db" / "sql"


def test_append_only_and_rls_sql_scripts_exist_and_cover_required_tables():
    append_sql = (SQL_DIR / "append_only_controls.sql").read_text(encoding="utf-8")
    assert "REVOKE UPDATE, DELETE, TRUNCATE ON TABLE consent_events" in append_sql
    assert "REVOKE UPDATE, DELETE, TRUNCATE ON TABLE audit_events" in append_sql
    assert "trg_consent_events_append_only" in append_sql
    assert "trg_audit_events_append_only" in append_sql

    rls_sql = (SQL_DIR / "rls_tenant_policies.sql").read_text(encoding="utf-8")
    for tbl in (
        "consultations",
        "consent_events",
        "transcript_segments",
        "speaker_mappings",
        "clinical_record_versions",
        "prescription_items",
        "clinical_provenance",
        "clinical_approvals",
        "clinical_correction_events",
        "audit_events",
    ):
        assert f"'{tbl}'" in rls_sql


def _get_postgres_url_or_skip() -> str:
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        candidate = "postgresql+psycopg://nidanflow:local_dev_only_change_me@localhost:5432/nidanflow"
        try:
            eng = create_engine(candidate, pool_pre_ping=True)
            with eng.connect() as conn:
                conn.execute(text("SELECT 1"))
            eng.dispose()
            return candidate
        except Exception:
            pytest.skip("PostgreSQL is not reachable for live migration/constraint tests.")
    return url


def test_alembic_upgrade_downgrade_and_postgres_constraints(monkeypatch):
    mig_url = os.getenv("MIGRATION_DATABASE_URL", "").strip()
    if not mig_url:
        pytest.skip("MIGRATION_DATABASE_URL not set for disposable PostgreSQL migration cycle test.")
    pg_url = _get_postgres_url_or_skip()
    monkeypatch.setenv("MIGRATION_DATABASE_URL", mig_url)
    monkeypatch.setenv("DATABASE_URL", pg_url)

    alembic_cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))

    # Full forward, downgrade, and re-upgrade cycle
    command.upgrade(alembic_cfg, "head")
    command.downgrade(alembic_cfg, "base")
    command.upgrade(alembic_cfg, "head")

    engine = create_engine(pg_url, future=True)
    try:
        with Session(engine) as session:
            org = Organization(id=uuid.uuid4(), name="Test Org", organization_type="CLINIC", status="ACTIVE")
            session.add(org)
            session.flush()
            c1 = Clinic(id=uuid.uuid4(), organization_id=org.id, name="C1", clinic_code=f"C1-{uuid.uuid4().hex[:6]}", status="ACTIVE")
            c2 = Clinic(id=uuid.uuid4(), organization_id=org.id, name="C2", clinic_code=f"C2-{uuid.uuid4().hex[:6]}", status="ACTIVE")
            doc = User(id=uuid.uuid4(), email=f"doc-{uuid.uuid4().hex[:6]}@test.local", full_name="Dr Test", account_status="ACTIVE")
            pat = Patient(id=uuid.uuid4(), patient_reference=f"PAT-{uuid.uuid4().hex[:6]}", full_name="Test Patient", preferred_language="kn")
            session.add_all([c1, c2, doc, pat])
            session.flush()

            set_rls_tenant_context(session, c1.id)
            session.add(ClinicPatient(clinic_id=c1.id, patient_id=pat.id, clinic_patient_number="P-1"))
            session.flush()

            cons = Consultation(
                id=uuid.uuid4(), clinic_id=c1.id, patient_id=pat.id, primary_doctor_user_id=doc.id,
                consultation_status="REVIEW", consultation_type="OUTPATIENT",
            )
            session.add(cons)
            session.flush()

            # Consent history supports GRANTED and REVOKED independently
            session.add_all([
                ConsentEvent(
                    clinic_id=c1.id, consultation_id=cons.id, patient_id=pat.id,
                    consent_type="RECORDING", decision="GRANTED", consent_version="1.0.0",
                    purpose="ambient_recording", capture_method="UI_MODAL",
                ),
                ConsentEvent(
                    clinic_id=c1.id, consultation_id=cons.id, patient_id=pat.id,
                    consent_type="CAREGIVER_SHARING", decision="DECLINED", consent_version="1.0.0",
                    purpose="caregiver_sharing", capture_method="UI_MODAL",
                ),
            ])

            v1 = ClinicalRecordVersion(
                id=uuid.uuid4(), clinic_id=c1.id, consultation_id=cons.id, version_number=1,
                record_status="DRAFT", chief_complaint="Fever", prescription_intent="NOT_YET_DOCUMENTED",
            )
            v2 = ClinicalRecordVersion(
                id=uuid.uuid4(), clinic_id=c1.id, consultation_id=cons.id, version_number=2,
                parent_version_id=None, record_status="DRAFT", chief_complaint="Fever",
                prescription_intent="NO_MEDICATION_PRESCRIBED",
                no_medication_decision_evidence="No medication required",
                no_medication_decision_provenance={"source_role": "DOCTOR"},
            )
            session.add_all([v1, v2])
            session.flush()

            # One active APPROVED record allowed per consultation
            a1 = ClinicalApproval(
                clinic_id=c1.id, consultation_id=cons.id, clinical_record_version_id=v1.id,
                approved_by_user_id=doc.id, approval_status="APPROVED", content_hash="h1" * 32,
            )
            session.add(a1)
            session.flush()

            a2 = ClinicalApproval(
                clinic_id=c1.id, consultation_id=cons.id, clinical_record_version_id=v2.id,
                approved_by_user_id=doc.id, approval_status="APPROVED", content_hash="h2" * 32,
            )
            session.add(a2)
            with pytest.raises(IntegrityError):
                session.flush()
            session.rollback()

            # Transaction-local RLS context helper check
            set_rls_tenant_context(session, c1.id)
            assert get_rls_tenant_context(session) == str(c1.id)
            clear_rls_tenant_context(session)
            assert get_rls_tenant_context(session) is None
            session.rollback()
    finally:
        engine.dispose()
