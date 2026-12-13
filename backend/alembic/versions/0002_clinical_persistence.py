"""Clinical workflow persistence: artifacts, transcript, records and approval.

Revision ID: 0002_clinical_persistence
Revises: 0001_tenant_foundation
"""
from alembic import op
import sqlalchemy as sa

revision = "0002_clinical_persistence"
down_revision = "0001_tenant_foundation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "consultation_artifacts",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("clinic_id", sa.Uuid(), nullable=False),
        sa.Column("consultation_id", sa.Uuid(), nullable=False),
        sa.Column("artifact_type", sa.String(40), nullable=False),
        sa.Column("storage_object_key", sa.String(512), nullable=False),
        sa.Column("content_type", sa.String(120)),
        sa.Column("file_size_bytes", sa.Integer()),
        sa.Column("duration_seconds", sa.Integer()),
        sa.Column("checksum", sa.String(128)),
        sa.Column("processing_status", sa.String(24), nullable=False, server_default="STORED"),
        sa.Column("retention_policy_id", sa.Uuid()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(
            ["clinic_id", "consultation_id"], ["consultations.clinic_id", "consultations.id"],
            ondelete="RESTRICT", name="fk_artifact_consultation_scope"
        ),
        sa.UniqueConstraint("storage_object_key", name="uq_consultation_artifact_object_key"),
    )
    op.create_index("ix_consultation_artifacts_clinic_id", "consultation_artifacts", ["clinic_id"])
    op.create_index("ix_consultation_artifacts_consultation_id", "consultation_artifacts", ["consultation_id"])

    op.create_table(
        "transcription_jobs",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("consultation_id", sa.Uuid(), sa.ForeignKey("consultations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("provider", sa.String(64), nullable=False),
        sa.Column("provider_job_reference", sa.String(255)),
        sa.Column("processing_mode", sa.String(24), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("error_code", sa.String(80)),
        sa.Column("error_metadata", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
    )
    op.create_index("ix_transcription_jobs_consultation_id", "transcription_jobs", ["consultation_id"])

    op.create_table(
        "transcript_segments",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("consultation_id", sa.Uuid(), sa.ForeignKey("consultations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("segment_reference", sa.String(100), nullable=False),
        sa.Column("speaker_id", sa.String(64), nullable=False, server_default="UNKNOWN"),
        sa.Column("start_time", sa.Float()),
        sa.Column("end_time", sa.Float()),
        sa.Column("transcript_text", sa.Text(), nullable=False),
        sa.Column("language", sa.String(16)),
        sa.UniqueConstraint("consultation_id", "segment_reference", name="uq_transcript_segment_ref"),
    )
    op.create_index("ix_transcript_segments_consultation_id", "transcript_segments", ["consultation_id"])

    op.create_table(
        "speaker_mappings",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("consultation_id", sa.Uuid(), sa.ForeignKey("consultations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("speaker_id", sa.String(64), nullable=False),
        sa.Column("assigned_role", sa.String(24), nullable=False, server_default="UNKNOWN"),
        sa.Column("confirmed_by_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("mapping_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("confirmed_at", sa.DateTime(timezone=True)),
        sa.Column("invalidated_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("consultation_id", "speaker_id", "mapping_version", name="uq_speaker_mapping_version"),
        sa.CheckConstraint("assigned_role IN ('DOCTOR','PATIENT','CAREGIVER','UNKNOWN')", name="ck_speaker_role"),
    )
    op.create_index("ix_speaker_mappings_consultation_id", "speaker_mappings", ["consultation_id"])

    op.create_table(
        "clinical_record_versions",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("clinic_id", sa.Uuid(), nullable=False),
        sa.Column("consultation_id", sa.Uuid(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("parent_version_id", sa.Uuid(), sa.ForeignKey("clinical_record_versions.id", ondelete="RESTRICT")),
        sa.Column("record_status", sa.String(24), nullable=False, server_default="DRAFT"),
        sa.Column("chief_complaint", sa.Text()),
        sa.Column("symptom_duration", sa.String(200)),
        sa.Column("clinical_assessment", sa.Text()),
        sa.Column("vitals_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("lifestyle_advice", sa.Text()),
        sa.Column("precautions", sa.Text()),
        sa.Column("follow_up", sa.Text()),
        sa.Column("patient_summary_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("prescription_intent", sa.String(32), nullable=False, server_default="NOT_YET_DOCUMENTED"),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["clinic_id", "consultation_id"], ["consultations.clinic_id", "consultations.id"],
            ondelete="RESTRICT", name="fk_clinical_version_consultation_scope"
        ),
        sa.UniqueConstraint("consultation_id", "version_number", name="uq_clinical_version"),
        sa.UniqueConstraint("clinic_id", "id", name="uq_clinical_version_scope_id"),
        sa.CheckConstraint("version_number > 0", name="ck_clinical_version_positive"),
        sa.CheckConstraint(
            "prescription_intent IN ('NOT_YET_DOCUMENTED','NO_MEDICATION_PRESCRIBED','PRESCRIBED')",
            name="ck_prescription_intent"
        ),
    )
    op.create_index("ix_clinical_record_versions_clinic_id", "clinical_record_versions", ["clinic_id"])
    op.create_index("ix_clinical_record_versions_consultation_id", "clinical_record_versions", ["consultation_id"])

    op.create_table(
        "prescription_items",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("clinical_record_version_id", sa.Uuid(), sa.ForeignKey("clinical_record_versions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("medicine_name", sa.String(240), nullable=False),
        sa.Column("dosage", sa.String(200)),
        sa.Column("frequency", sa.String(200)),
        sa.Column("duration", sa.String(200)),
        sa.Column("instructions", sa.Text()),
        sa.Column("validation_status", sa.String(24), nullable=False, server_default="NEEDS_REVIEW"),
        sa.Column("provenance_reference", sa.String(255)),
    )
    op.create_index("ix_prescription_items_clinical_record_version_id", "prescription_items", ["clinical_record_version_id"])

    op.create_table(
        "clinical_provenance",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("consultation_id", sa.Uuid(), sa.ForeignKey("consultations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("clinical_record_version_id", sa.Uuid(), sa.ForeignKey("clinical_record_versions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("clinical_field", sa.String(120), nullable=False),
        sa.Column("source_segment_id", sa.Uuid(), sa.ForeignKey("transcript_segments.id", ondelete="RESTRICT")),
        sa.Column("source_speaker_id", sa.String(64)),
        sa.Column("source_role", sa.String(24), nullable=False, server_default="UNKNOWN"),
        sa.Column("extraction_confidence_category", sa.String(24)),
        sa.Column("attribution_status", sa.String(24), nullable=False, server_default="UNVERIFIED"),
    )
    op.create_index("ix_clinical_provenance_consultation_id", "clinical_provenance", ["consultation_id"])
    op.create_index("ix_clinical_provenance_clinical_record_version_id", "clinical_provenance", ["clinical_record_version_id"])

    op.create_table(
        "clinical_approvals",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("clinic_id", sa.Uuid(), nullable=False),
        sa.Column("consultation_id", sa.Uuid(), nullable=False),
        sa.Column("clinical_record_version_id", sa.Uuid(), nullable=False),
        sa.Column("approved_by_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("approval_status", sa.String(24), nullable=False, server_default="APPROVED"),
        sa.Column("content_hash", sa.String(128), nullable=False),
        sa.Column("hash_algorithm", sa.String(24), nullable=False, server_default="SHA-256"),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("invalidated_at", sa.DateTime(timezone=True)),
        sa.Column("invalidation_reason", sa.Text()),
        sa.ForeignKeyConstraint(
            ["clinic_id", "consultation_id"], ["consultations.clinic_id", "consultations.id"],
            ondelete="RESTRICT", name="fk_approval_consultation_scope"
        ),
        sa.ForeignKeyConstraint(
            ["clinic_id", "clinical_record_version_id"],
            ["clinical_record_versions.clinic_id", "clinical_record_versions.id"],
            ondelete="RESTRICT", name="fk_approval_version_scope"
        ),
    )
    op.create_index("ix_clinical_approvals_clinic_id", "clinical_approvals", ["clinic_id"])
    op.create_index("ix_clinical_approvals_consultation_id", "clinical_approvals", ["consultation_id"])
    op.create_index("ix_approvals_consultation_approved", "clinical_approvals", ["consultation_id", "approved_at"])

    op.create_table(
        "clinical_correction_events",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("clinic_id", sa.Uuid(), nullable=False),
        sa.Column("consultation_id", sa.Uuid(), nullable=False),
        sa.Column("original_record_version_id", sa.Uuid(), nullable=False),
        sa.Column("updated_record_version_id", sa.Uuid(), nullable=False),
        sa.Column("command_reference", sa.String(128)),
        sa.Column("correction_type", sa.String(40), nullable=False),
        sa.Column("affected_field", sa.String(120), nullable=False),
        sa.Column("previous_value_reference", sa.String(255)),
        sa.Column("proposed_value_reference", sa.String(255)),
        sa.Column("confirmed_by_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["clinic_id", "consultation_id"], ["consultations.clinic_id", "consultations.id"],
            ondelete="RESTRICT", name="fk_correction_consultation_scope"
        ),
        sa.ForeignKeyConstraint(
            ["clinic_id", "original_record_version_id"],
            ["clinical_record_versions.clinic_id", "clinical_record_versions.id"],
            ondelete="RESTRICT", name="fk_correction_original_version_scope"
        ),
        sa.ForeignKeyConstraint(
            ["clinic_id", "updated_record_version_id"],
            ["clinical_record_versions.clinic_id", "clinical_record_versions.id"],
            ondelete="RESTRICT", name="fk_correction_updated_version_scope"
        ),
    )
    op.create_index("ix_clinical_correction_events_clinic_id", "clinical_correction_events", ["clinic_id"])
    op.create_index("ix_clinical_correction_events_consultation_id", "clinical_correction_events", ["consultation_id"])

    op.create_table(
        "communication_records",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("clinic_id", sa.Uuid(), nullable=False),
        sa.Column("consultation_id", sa.Uuid(), nullable=False),
        sa.Column("clinical_record_version_id", sa.Uuid(), nullable=False),
        sa.Column("recipient_patient_id", sa.Uuid(), sa.ForeignKey("patients.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("recipient_type", sa.String(24), nullable=False, server_default="PATIENT"),
        sa.Column("recipient_contact_reference", sa.String(255)),
        sa.Column("communication_channel", sa.String(24), nullable=False),
        sa.Column("consent_event_id", sa.Uuid(), sa.ForeignKey("consent_events.id", ondelete="RESTRICT")),
        sa.Column("status", sa.String(24), nullable=False, server_default="PENDING"),
        sa.Column("provider_reference", sa.String(255)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("delivered_at", sa.DateTime(timezone=True)),
        sa.Column("failure_reason", sa.Text()),
        sa.ForeignKeyConstraint(
            ["clinic_id", "consultation_id"], ["consultations.clinic_id", "consultations.id"],
            ondelete="RESTRICT", name="fk_communication_consultation_scope"
        ),
        sa.ForeignKeyConstraint(
            ["clinic_id", "clinical_record_version_id"],
            ["clinical_record_versions.clinic_id", "clinical_record_versions.id"],
            ondelete="RESTRICT", name="fk_communication_version_scope"
        ),
    )
    op.create_index("ix_communication_records_clinic_id", "communication_records", ["clinic_id"])
    op.create_index("ix_communication_records_consultation_id", "communication_records", ["consultation_id"])
    op.create_index("ix_communication_clinic_status_created", "communication_records", ["clinic_id", "status", "created_at"])


def downgrade() -> None:
    op.drop_table("communication_records")
    op.drop_table("clinical_correction_events")
    op.drop_table("clinical_approvals")
    op.drop_table("clinical_provenance")
    op.drop_table("prescription_items")
    op.drop_table("clinical_record_versions")
    op.drop_table("speaker_mappings")
    op.drop_table("transcript_segments")
    op.drop_table("transcription_jobs")
    op.drop_table("consultation_artifacts")
