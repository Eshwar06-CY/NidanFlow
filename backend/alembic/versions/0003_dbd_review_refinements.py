"""Tighten tenant RLS columns and preserve complete clinical workflow states.

Revision ID: 0003_dbd_review_refinements
Revises: 0002_clinical_persistence
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0003_dbd_review_refinements"
down_revision = "0002_clinical_persistence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Direct tenant keys support simple, indexable RLS policies.
    for table in ("transcription_jobs", "transcript_segments", "speaker_mappings", "clinical_provenance", "prescription_items"):
        op.add_column(table, sa.Column("clinic_id", sa.Uuid(), nullable=True))

    op.execute("""
        UPDATE transcription_jobs j
        SET clinic_id = c.clinic_id
        FROM consultations c
        WHERE j.consultation_id = c.id AND j.clinic_id IS NULL
    """)
    op.execute("""
        UPDATE transcript_segments s
        SET clinic_id = c.clinic_id
        FROM consultations c
        WHERE s.consultation_id = c.id AND s.clinic_id IS NULL
    """)
    op.execute("""
        UPDATE speaker_mappings s
        SET clinic_id = c.clinic_id
        FROM consultations c
        WHERE s.consultation_id = c.id AND s.clinic_id IS NULL
    """)
    op.execute("""
        UPDATE clinical_provenance p
        SET clinic_id = v.clinic_id
        FROM clinical_record_versions v
        WHERE p.clinical_record_version_id = v.id AND p.clinic_id IS NULL
    """)
    op.execute("""
        UPDATE prescription_items p
        SET clinic_id = v.clinic_id
        FROM clinical_record_versions v
        WHERE p.clinical_record_version_id = v.id AND p.clinic_id IS NULL
    """)

    for table in ("transcription_jobs", "transcript_segments", "speaker_mappings", "clinical_provenance", "prescription_items"):
        op.alter_column(table, "clinic_id", existing_type=sa.Uuid(), nullable=False)
        op.create_index(f"ix_{table}_clinic_id", table, ["clinic_id"])

    op.create_unique_constraint("uq_transcript_segment_scope_id", "transcript_segments", ["clinic_id", "id"])
    op.create_foreign_key(
        "fk_transcription_job_consultation_scope", "transcription_jobs", "consultations",
        ["clinic_id", "consultation_id"], ["clinic_id", "id"], ondelete="RESTRICT"
    )
    op.create_foreign_key(
        "fk_transcript_consultation_scope", "transcript_segments", "consultations",
        ["clinic_id", "consultation_id"], ["clinic_id", "id"], ondelete="RESTRICT"
    )
    op.create_foreign_key(
        "fk_speaker_mapping_consultation_scope", "speaker_mappings", "consultations",
        ["clinic_id", "consultation_id"], ["clinic_id", "id"], ondelete="RESTRICT"
    )
    op.create_foreign_key(
        "fk_prescription_version_scope", "prescription_items", "clinical_record_versions",
        ["clinic_id", "clinical_record_version_id"], ["clinic_id", "id"], ondelete="RESTRICT"
    )
    op.create_foreign_key(
        "fk_provenance_consultation_scope", "clinical_provenance", "consultations",
        ["clinic_id", "consultation_id"], ["clinic_id", "id"], ondelete="RESTRICT"
    )
    op.create_foreign_key(
        "fk_provenance_version_scope", "clinical_provenance", "clinical_record_versions",
        ["clinic_id", "clinical_record_version_id"], ["clinic_id", "id"], ondelete="RESTRICT"
    )
    op.create_foreign_key(
        "fk_provenance_segment_scope", "clinical_provenance", "transcript_segments",
        ["clinic_id", "source_segment_id"], ["clinic_id", "id"], ondelete="RESTRICT"
    )

    # Preserve all structured Release 1 extraction outputs in each immutable version.
    clinical_json = postgresql.JSONB(astext_type=sa.Text())
    for name in (
        "historical_medications", "allergies", "medical_history",
        "caregiver_context", "unassigned_clinical_flags"
    ):
        op.add_column(
            "clinical_record_versions",
            sa.Column(name, clinical_json, nullable=False, server_default=sa.text("'[]'::jsonb"))
        )
    op.add_column(
        "clinical_record_versions",
        sa.Column("no_medication_decision_evidence", sa.Text(), nullable=True)
    )
    op.add_column(
        "clinical_record_versions",
        sa.Column(
            "no_medication_decision_provenance", clinical_json,
            nullable=False, server_default=sa.text("'{}'::jsonb")
        )
    )

    # A correction attempt exists even when it is rejected or remains ambiguous.
    op.alter_column("clinical_correction_events", "original_record_version_id", existing_type=sa.Uuid(), nullable=True)
    op.alter_column("clinical_correction_events", "updated_record_version_id", existing_type=sa.Uuid(), nullable=True)
    op.alter_column("clinical_correction_events", "affected_field", existing_type=sa.String(120), nullable=True)
    op.alter_column("clinical_correction_events", "confirmed_by_user_id", existing_type=sa.Uuid(), nullable=True)
    op.alter_column("clinical_correction_events", "confirmed_at", existing_type=sa.DateTime(timezone=True), nullable=True)
    op.add_column(
        "clinical_correction_events",
        sa.Column("status", sa.String(24), nullable=False, server_default="APPLIED")
    )
    op.add_column(
        "clinical_correction_events",
        sa.Column("initiating_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    )
    op.add_column(
        "clinical_correction_events",
        sa.Column("resolved_by_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    )
    op.add_column(
        "clinical_correction_events",
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "clinical_correction_events",
        sa.Column("resolution_reason", sa.Text(), nullable=True)
    )
    op.add_column(
        "clinical_correction_events",
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    )
    op.create_check_constraint(
        "ck_clinical_correction_status", "clinical_correction_events",
        "status IN ('PROPOSED','APPLIED','REJECTED','AMBIGUOUS','EXPIRED')"
    )
    op.create_index(
        "ix_correction_clinic_status_created", "clinical_correction_events",
        ["clinic_id", "status", "created_at"]
    )

    # At most one active approval for each consultation, while retaining history.
    op.create_index(
        "uq_one_active_approval_per_consultation",
        "clinical_approvals",
        ["consultation_id"],
        unique=True,
        postgresql_where=sa.text("approval_status = 'APPROVED'")
    )


def downgrade() -> None:
    op.drop_index("uq_one_active_approval_per_consultation", table_name="clinical_approvals")
    op.drop_index("ix_correction_clinic_status_created", table_name="clinical_correction_events")
    op.drop_constraint("ck_clinical_correction_status", "clinical_correction_events", type_="check")
    op.drop_column("clinical_correction_events", "created_at")
    op.drop_column("clinical_correction_events", "resolution_reason")
    op.drop_column("clinical_correction_events", "resolved_at")
    op.drop_column("clinical_correction_events", "resolved_by_user_id")
    op.drop_column("clinical_correction_events", "initiating_user_id")
    op.drop_column("clinical_correction_events", "status")
    op.alter_column("clinical_correction_events", "confirmed_at", existing_type=sa.DateTime(timezone=True), nullable=False)
    op.alter_column("clinical_correction_events", "confirmed_by_user_id", existing_type=sa.Uuid(), nullable=False)
    op.alter_column("clinical_correction_events", "affected_field", existing_type=sa.String(120), nullable=False)
    op.alter_column("clinical_correction_events", "updated_record_version_id", existing_type=sa.Uuid(), nullable=False)
    op.alter_column("clinical_correction_events", "original_record_version_id", existing_type=sa.Uuid(), nullable=False)

    op.drop_column("clinical_record_versions", "no_medication_decision_provenance")
    op.drop_column("clinical_record_versions", "no_medication_decision_evidence")
    for name in (
        "unassigned_clinical_flags", "caregiver_context", "medical_history",
        "allergies", "historical_medications"
    ):
        op.drop_column("clinical_record_versions", name)

    for name, table in (
        ("fk_provenance_segment_scope", "clinical_provenance"),
        ("fk_provenance_version_scope", "clinical_provenance"),
        ("fk_provenance_consultation_scope", "clinical_provenance"),
        ("fk_prescription_version_scope", "prescription_items"),
        ("fk_speaker_mapping_consultation_scope", "speaker_mappings"),
        ("fk_transcript_consultation_scope", "transcript_segments"),
        ("fk_transcription_job_consultation_scope", "transcription_jobs"),
    ):
        op.drop_constraint(name, table, type_="foreignkey")
    op.drop_constraint("uq_transcript_segment_scope_id", "transcript_segments", type_="unique")
    for table in ("transcription_jobs", "transcript_segments", "speaker_mappings", "clinical_provenance", "prescription_items"):
        op.drop_index(f"ix_{table}_clinic_id", table_name=table)
        op.drop_column(table, "clinic_id")
