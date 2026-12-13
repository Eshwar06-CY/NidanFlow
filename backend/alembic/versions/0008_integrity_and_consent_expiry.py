"""WP-03C.3.2-R1: Same-consultation transcript/job FK and consent-token expiry.

Revision ID: 0008_integrity_consent_expiry
Revises: 0007_clinical_lifecycle
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0008_integrity_consent_expiry"
down_revision = "0007_clinical_lifecycle"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Correction B: Enforce (clinic_id, consultation_id, transcription_job_id) integrity in DB
    op.create_unique_constraint(
        "uq_transcription_job_consultation_scope",
        "transcription_jobs",
        ["clinic_id", "consultation_id", "id"],
    )
    op.drop_constraint("fk_segment_job_scope", "transcript_segments", type_="foreignkey")
    op.create_foreign_key(
        "fk_segment_job_scope",
        "transcript_segments",
        "transcription_jobs",
        ["clinic_id", "consultation_id", "transcription_job_id"],
        ["clinic_id", "consultation_id", "id"],
        ondelete="RESTRICT",
    )

    # Correction C: Additive consent expiry column (preserves historical append-only rows)
    op.add_column("consent_events", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(
        "ix_consent_events_expiry",
        "consent_events",
        ["clinic_id", "consultation_id", "consent_type", "expires_at"],
    )


def downgrade() -> None:
    raise RuntimeError(
        "Downgrading 0008_integrity_consent_expiry is blocked because dropping "
        "consent_events.expires_at or weakening fk_segment_job_scope would compromise "
        "persisted consent expiry and same-consultation integrity. Restore from a pre-0008 backup instead."
    )
