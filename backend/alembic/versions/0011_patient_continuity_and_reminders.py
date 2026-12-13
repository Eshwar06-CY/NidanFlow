"""Add patient_accounts and patient_reminders tables (NF-INNOVATION-03 & 04).

Revision ID: 0011_patient_pwa_reminders
Revises: 0010_speaker_attendant_role
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0011_patient_pwa_reminders"
down_revision = "0010_speaker_attendant_role"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "patient_accounts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("patient_id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="ACTIVE"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("status IN ('ACTIVE','SUSPENDED','REVOKED')", name="ck_patient_account_status"),
        sa.ForeignKeyConstraint(["patient_id"], ["patients.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("patient_id"),
        sa.UniqueConstraint("email"),
    )
    op.create_index("ix_patient_accounts_email", "patient_accounts", ["email"], unique=True)

    op.create_table(
        "patient_reminders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("clinic_id", sa.Uuid(), nullable=False),
        sa.Column("patient_id", sa.Uuid(), nullable=False),
        sa.Column("consultation_id", sa.Uuid(), nullable=False),
        sa.Column("clinical_record_version_id", sa.Uuid(), nullable=False),
        sa.Column("reminder_type", sa.String(length=32), nullable=False),
        sa.Column("channel", sa.String(length=24), nullable=False, server_default="PWA_PUSH"),
        sa.Column("title", sa.String(length=240), nullable=False),
        sa.Column("schedule_text", sa.String(length=240), nullable=False),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=True),
        sa.Column("timezone", sa.String(length=64), nullable=False, server_default="Asia/Kolkata"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="PENDING_PROVIDER"),
        sa.Column("provider_configured", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("provider_reference", sa.String(length=255), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint(
            "reminder_type IN ('MEDICATION','FOLLOW_UP','CARE_INSTRUCTION')",
            name="ck_reminder_type",
        ),
        sa.CheckConstraint("channel IN ('WHATSAPP','SMS','PWA_PUSH')", name="ck_reminder_channel"),
        sa.CheckConstraint(
            "status IN ('SCHEDULED','PENDING_PROVIDER','SENT','FAILED','CANCELLED')",
            name="ck_reminder_status",
        ),
        sa.ForeignKeyConstraint(
            ["clinic_id", "consultation_id"],
            ["consultations.clinic_id", "consultations.id"],
            ondelete="RESTRICT",
            name="fk_reminder_consultation_scope",
        ),
        sa.ForeignKeyConstraint(
            ["clinic_id", "clinical_record_version_id"],
            ["clinical_record_versions.clinic_id", "clinical_record_versions.id"],
            ondelete="RESTRICT",
            name="fk_reminder_version_scope",
        ),
        sa.ForeignKeyConstraint(["patient_id"], ["patients.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("patient_id", "idempotency_key", name="uq_patient_reminder_idempotency"),
    )
    op.create_index("ix_patient_reminders_clinic_patient", "patient_reminders", ["clinic_id", "patient_id"])
    op.create_index("ix_patient_reminders_patient_id", "patient_reminders", ["patient_id"])

    # Grant least-privilege runtime access if nidanflow_app role exists (no superuser/BYPASSRLS)
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'nidanflow_app') THEN
                GRANT SELECT, INSERT, UPDATE ON patient_accounts TO nidanflow_app;
                GRANT SELECT, INSERT, UPDATE ON patient_reminders TO nidanflow_app;
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.drop_table("patient_reminders")
    op.drop_table("patient_accounts")
