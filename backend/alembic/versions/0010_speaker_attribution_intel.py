"""Add ATTENDANT role to speaker_mappings.ck_speaker_role (NF-INNOVATION-01).

Preserves CAREGIVER for full backward compatibility.

Revision ID: 0010_speaker_attendant_role
Revises: 0009_comm_idempotency_idx
"""
from __future__ import annotations

from alembic import op
from sqlalchemy import text

revision = "0010_speaker_attendant_role"
down_revision = "0009_comm_idempotency_idx"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_speaker_role", "speaker_mappings", type_="check")
    op.create_check_constraint(
        "ck_speaker_role",
        "speaker_mappings",
        "assigned_role IN ('DOCTOR','PATIENT','CAREGIVER','ATTENDANT','UNKNOWN')",
    )


def downgrade() -> None:
    conn = op.get_bind()
    attendant_count = conn.execute(
        text("SELECT COUNT(*) FROM speaker_mappings WHERE assigned_role = 'ATTENDANT'")
    ).scalar_one()
    if attendant_count > 0:
        raise RuntimeError(
            "Cannot downgrade 0010_speaker_attendant_role while speaker_mappings rows use ATTENDANT."
        )
    op.drop_constraint("ck_speaker_role", "speaker_mappings", type_="check")
    op.create_check_constraint(
        "ck_speaker_role",
        "speaker_mappings",
        "assigned_role IN ('DOCTOR','PATIENT','CAREGIVER','UNKNOWN')",
    )
