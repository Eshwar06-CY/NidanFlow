"""Add PostgreSQL 16 NULLS NOT DISTINCT unique index for recipient-aware communication handoff idempotency.

Uses native `NULLS NOT DISTINCT` instead of `COALESCE(col, '')` so two NULL values are treated
as equal for idempotency while NULL and empty string '' remain distinct without collision risk.

Revision ID: 0009_comm_idempotency_idx
Revises: 0008_integrity_consent_expiry
"""
from __future__ import annotations

from alembic import op

revision = "0009_comm_idempotency_idx"
down_revision = "0008_integrity_consent_expiry"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE UNIQUE INDEX uq_communication_handoff_idempotency
        ON communication_records (
            clinic_id,
            consultation_id,
            clinical_record_version_id,
            communication_channel,
            recipient_type,
            language_code,
            recipient_contact_reference
        )
        NULLS NOT DISTINCT
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_communication_handoff_idempotency")
