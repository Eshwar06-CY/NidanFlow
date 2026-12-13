"""WP-03C.3.2: Additive schema migration for persistent clinical lifecycle.

Revision ID: 0007_persistent_clinical_lifecycle
Revises: 0006_security_least_privilege
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0007_clinical_lifecycle"
down_revision = "0006_security_least_privilege"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A. Consent: SHA-256 hash of server-issued opaque consent token (never raw token)
    op.add_column("consent_events", sa.Column("consent_token_hash", sa.String(64), nullable=True))
    op.create_index(
        "ix_consent_events_token_hash",
        "consent_events",
        ["clinic_id", "consultation_id", "consent_token_hash"],
    )

    # B. Transcription jobs & segments
    op.add_column("transcription_jobs", sa.Column("language_preference", sa.String(16), nullable=True))
    op.add_column("transcription_jobs", sa.Column("duration_seconds", sa.Float(), nullable=True))
    op.add_column("transcription_jobs", sa.Column("error_message", sa.Text(), nullable=True))
    op.create_unique_constraint("uq_transcription_job_scope_id", "transcription_jobs", ["clinic_id", "id"])
    op.create_index(
        "ix_transcription_jobs_clinic_consultation",
        "transcription_jobs",
        ["clinic_id", "consultation_id", "submitted_at"],
    )

    op.add_column("transcript_segments", sa.Column("transcription_job_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_segment_job_scope",
        "transcript_segments",
        "transcription_jobs",
        ["clinic_id", "transcription_job_id"],
        ["clinic_id", "id"],
        ondelete="RESTRICT",
    )

    # C. Speaker mappings: persist per-segment role overrides
    op.add_column(
        "speaker_mappings",
        sa.Column("segment_overrides_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
    )

    # D. Clinical record versions: language, speaker confirmation, separate patient-reported vitals
    op.add_column("clinical_record_versions", sa.Column("detected_language", sa.String(16), nullable=True))
    op.add_column("clinical_record_versions", sa.Column("language_preference", sa.String(16), nullable=True))
    op.add_column(
        "clinical_record_versions",
        sa.Column("speaker_mapping_confirmed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "clinical_record_versions",
        sa.Column("patient_reported_vitals_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
    )

    # E. Prescription items: uncertainty and source_type attribution
    op.add_column(
        "prescription_items",
        sa.Column("uncertain", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )
    op.add_column(
        "prescription_items",
        sa.Column("source_type", sa.String(32), nullable=False, server_default="AI_EXTRACTED"),
    )
    op.create_check_constraint(
        "ck_prescription_source_type",
        "prescription_items",
        "source_type IN ('AI_EXTRACTED', 'CLINICIAN_ENTERED', 'CLINICIAN_EDITED')",
    )

    # F. Consultation artifacts & communication records: version & language linkage
    op.add_column("consultation_artifacts", sa.Column("clinical_record_version_id", sa.Uuid(), nullable=True))
    op.add_column("consultation_artifacts", sa.Column("language_code", sa.String(16), nullable=True))
    op.create_foreign_key(
        "fk_artifact_version_scope",
        "consultation_artifacts",
        "clinical_record_versions",
        ["clinic_id", "clinical_record_version_id"],
        ["clinic_id", "id"],
        ondelete="RESTRICT",
    )

    op.add_column("communication_records", sa.Column("language_code", sa.String(16), nullable=True))


def downgrade() -> None:
    raise RuntimeError(
        "Downgrading 0007_persistent_clinical_lifecycle is blocked because dropping "
        "clinical lifecycle columns (consent_token_hash, segment_overrides_json, "
        "patient_reported_vitals_json, source_type, etc.) would silently destroy "
        "persisted clinical, consent, or provenance data. Restore from a verified pre-0007 backup instead."
    )
