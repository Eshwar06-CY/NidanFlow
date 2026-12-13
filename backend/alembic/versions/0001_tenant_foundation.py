"""Initial identity, tenant, patient, consultation and consent schema.

Revision ID: 0001_tenant_foundation
Revises:
"""
from alembic import op
import sqlalchemy as sa

revision = "0001_tenant_foundation"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("phone", sa.String(32)),
        sa.Column("full_name", sa.String(200), nullable=False),
        sa.Column("password_hash", sa.String(255)),
        sa.Column("external_identity_reference", sa.String(255)),
        sa.Column("account_status", sa.String(24), nullable=False, server_default="INVITED"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("email", name="uq_users_email"),
        sa.UniqueConstraint("external_identity_reference", name="uq_users_external_identity"),
    )
    op.create_index("ix_users_email", "users", ["email"])

    op.create_table(
        "organizations",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("organization_type", sa.String(40), nullable=False, server_default="CLINIC_GROUP"),
        sa.Column("status", sa.String(24), nullable=False, server_default="ACTIVE"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "clinics",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("clinic_code", sa.String(64), nullable=False),
        sa.Column("address", sa.Text()),
        sa.Column("timezone", sa.String(64), nullable=False, server_default="Asia/Kolkata"),
        sa.Column("status", sa.String(24), nullable=False, server_default="ACTIVE"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("organization_id", "clinic_code", name="uq_clinics_org_code"),
    )
    op.create_index("ix_clinics_organization_id", "clinics", ["organization_id"])

    op.create_table(
        "organization_memberships",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("role", sa.String(40), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="ACTIVE"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("organization_id", "user_id", name="uq_org_membership"),
    )
    op.create_index("ix_organization_memberships_organization_id", "organization_memberships", ["organization_id"])
    op.create_index("ix_organization_memberships_user_id", "organization_memberships", ["user_id"])

    op.create_table(
        "clinic_memberships",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("clinic_id", sa.Uuid(), sa.ForeignKey("clinics.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("role", sa.String(40), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="ACTIVE"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("clinic_id", "user_id", name="uq_clinic_membership"),
    )
    op.create_index("ix_clinic_memberships_clinic_id", "clinic_memberships", ["clinic_id"])
    op.create_index("ix_clinic_memberships_user_id", "clinic_memberships", ["user_id"])

    op.create_table(
        "patients",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("patient_reference", sa.String(64), nullable=False),
        sa.Column("full_name", sa.String(200), nullable=False),
        sa.Column("date_of_birth", sa.Date()),
        sa.Column("sex", sa.String(32)),
        sa.Column("primary_phone", sa.String(32)),
        sa.Column("preferred_language", sa.String(16), nullable=False, server_default="kn"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("patient_reference", name="uq_patients_patient_reference"),
    )
    op.create_index("ix_patients_patient_reference", "patients", ["patient_reference"])

    op.create_table(
        "clinic_patients",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("clinic_id", sa.Uuid(), sa.ForeignKey("clinics.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("patient_id", sa.Uuid(), sa.ForeignKey("patients.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("clinic_patient_number", sa.String(64), nullable=False),
        sa.Column("registration_status", sa.String(24), nullable=False, server_default="ACTIVE"),
        sa.Column("registered_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.UniqueConstraint("clinic_id", "patient_id", name="uq_clinic_patient"),
        sa.UniqueConstraint("clinic_id", "clinic_patient_number", name="uq_clinic_patient_number"),
        sa.UniqueConstraint("clinic_id", "id", name="uq_clinic_patient_scope_id"),
    )
    op.create_index("ix_clinic_patients_patient", "clinic_patients", ["patient_id", "clinic_id"])

    op.create_table(
        "consultations",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("clinic_id", sa.Uuid(), nullable=False),
        sa.Column("patient_id", sa.Uuid(), nullable=False),
        sa.Column("primary_doctor_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("consultation_status", sa.String(32), nullable=False, server_default="CREATED"),
        sa.Column("consultation_type", sa.String(32), nullable=False, server_default="OPD"),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["clinic_id", "patient_id"],
            ["clinic_patients.clinic_id", "clinic_patients.patient_id"],
            ondelete="RESTRICT", name="fk_consultation_clinic_patient"
        ),
        sa.UniqueConstraint("clinic_id", "id", name="uq_consultation_scope_id"),
    )
    op.create_index("ix_consultations_clinic_status_started", "consultations", ["clinic_id", "consultation_status", "started_at"])
    op.create_index("ix_consultations_clinic_patient_started", "consultations", ["clinic_id", "patient_id", "started_at"])

    op.create_table(
        "consent_events",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("clinic_id", sa.Uuid(), nullable=False),
        sa.Column("consultation_id", sa.Uuid(), nullable=False),
        sa.Column("patient_id", sa.Uuid(), sa.ForeignKey("patients.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("consent_type", sa.String(40), nullable=False),
        sa.Column("decision", sa.String(24), nullable=False),
        sa.Column("consent_version", sa.String(32), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("captured_by_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("capture_method", sa.String(32), nullable=False),
        sa.Column("evidence_reference", sa.String(255)),
        sa.ForeignKeyConstraint(
            ["clinic_id", "consultation_id"], ["consultations.clinic_id", "consultations.id"],
            ondelete="RESTRICT", name="fk_consent_consultation_scope"
        ),
        sa.CheckConstraint("decision IN ('GRANTED','DECLINED','REVOKED')", name="ck_consent_decision"),
    )
    op.create_index("ix_consent_events_clinic_id", "consent_events", ["clinic_id"])
    op.create_index("ix_consent_events_consultation_id", "consent_events", ["consultation_id"])
    op.create_index("ix_consent_consultation_type_time", "consent_events", ["consultation_id", "consent_type", "captured_at"])

    op.create_table(
        "audit_events",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="RESTRICT")),
        sa.Column("clinic_id", sa.Uuid(), sa.ForeignKey("clinics.id", ondelete="RESTRICT")),
        sa.Column("actor_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("entity_type", sa.String(100), nullable=False),
        sa.Column("entity_id", sa.String(100), nullable=False),
        sa.Column("event_timestamp", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("request_reference", sa.String(128)),
        sa.Column("outcome", sa.String(24), nullable=False, server_default="SUCCESS"),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
    )
    op.create_index("ix_audit_events_organization_id", "audit_events", ["organization_id"])
    op.create_index("ix_audit_events_clinic_id", "audit_events", ["clinic_id"])
    op.create_index("ix_audit_events_event_timestamp", "audit_events", ["event_timestamp"])


def downgrade() -> None:
    op.drop_table("audit_events")
    op.drop_table("consent_events")
    op.drop_table("consultations")
    op.drop_table("clinic_patients")
    op.drop_table("patients")
    op.drop_table("clinic_memberships")
    op.drop_table("organization_memberships")
    op.drop_table("clinics")
    op.drop_table("organizations")
    op.drop_table("users")
