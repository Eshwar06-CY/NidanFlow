from db.models import Base


def test_expected_database_domains_are_declared():
    expected = {
        "users", "organizations", "clinics", "organization_memberships",
        "clinic_memberships", "patients", "clinic_patients", "consultations",
        "consent_events", "consultation_artifacts", "transcription_jobs",
        "transcript_segments", "speaker_mappings", "clinical_record_versions",
        "prescription_items", "clinical_provenance", "clinical_approvals",
        "clinical_correction_events", "communication_records", "audit_events",
    }
    assert expected.issubset(set(Base.metadata.tables))


def test_consultation_patient_relationship_is_tenant_scoped():
    table = Base.metadata.tables["consultations"]
    constraints = [c for c in table.foreign_key_constraints if c.name == "fk_consultation_clinic_patient"]
    assert len(constraints) == 1
    fk = constraints[0]
    assert [element.parent.name for element in fk.elements] == ["clinic_id", "patient_id"]
    assert [element.target_fullname for element in fk.elements] == [
        "clinic_patients.clinic_id", "clinic_patients.patient_id"
    ]


def test_rls_sensitive_child_tables_have_direct_clinic_scope():
    for table_name in (
        "transcript_segments", "speaker_mappings", "clinical_provenance",
        "prescription_items", "transcription_jobs",
    ):
        table = Base.metadata.tables[table_name]
        assert "clinic_id" in table.c


def test_clinical_children_use_composite_tenant_foreign_keys():
    expected = {
        "transcript_segments": "fk_transcript_consultation_scope",
        "speaker_mappings": "fk_speaker_mapping_consultation_scope",
        "clinical_provenance": "fk_provenance_consultation_scope",
        "prescription_items": "fk_prescription_version_scope",
    }
    for table_name, constraint_name in expected.items():
        table = Base.metadata.tables[table_name]
        assert any(c.name == constraint_name for c in table.foreign_key_constraints)


def test_release_one_clinical_fields_are_preserved_per_version():
    table = Base.metadata.tables["clinical_record_versions"]
    expected = {
        "historical_medications", "allergies", "medical_history",
        "caregiver_context", "unassigned_clinical_flags",
        "no_medication_decision_evidence", "no_medication_decision_provenance",
    }
    assert expected.issubset(set(table.c.keys()))


def test_prescription_intent_preserves_three_distinct_states():
    table = Base.metadata.tables["clinical_record_versions"]
    check = next(c for c in table.constraints if c.name == "ck_prescription_intent")
    assert "NOT_YET_DOCUMENTED" in str(check.sqltext)
    assert "NO_MEDICATION_PRESCRIBED" in str(check.sqltext)
    assert "PRESCRIBED" in str(check.sqltext)


def test_approval_is_bound_to_consultation_and_exact_clinical_version():
    table = Base.metadata.tables["clinical_approvals"]
    names = {constraint.name for constraint in table.foreign_key_constraints}
    assert "fk_approval_consultation_scope" in names
    assert "fk_approval_version_scope" in names


def test_only_one_active_approval_per_consultation_index_is_declared():
    table = Base.metadata.tables["clinical_approvals"]
    index = next(i for i in table.indexes if i.name == "uq_one_active_approval_per_consultation")
    assert index.unique is True
    assert index.dialect_options["postgresql"]["where"] is not None


def test_consent_decisions_are_constrained_and_append_only_by_database_role_policy():
    table = Base.metadata.tables["consent_events"]
    checks = {c.name for c in table.constraints if c.__class__.__name__ == "CheckConstraint"}
    assert "ck_consent_decision" in checks


def test_correction_attempts_include_non_applied_outcomes():
    table = Base.metadata.tables["clinical_correction_events"]
    assert {"status", "initiating_user_id", "resolved_by_user_id", "resolution_reason"}.issubset(set(table.c.keys()))
    check = next(c for c in table.constraints if c.name == "ck_clinical_correction_status")
    for status in ("PROPOSED", "APPLIED", "REJECTED", "AMBIGUOUS", "EXPIRED"):
        assert status in str(check.sqltext)
