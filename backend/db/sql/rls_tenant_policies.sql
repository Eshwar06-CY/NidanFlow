-- NF-DBD-001: Tenant-Isolation PostgreSQL Row-Level Security (RLS) Policies
--
-- IMPORTANT:
--   Do NOT enable RLS prematurely before authenticated, transaction-local
--   tenant context (`SET LOCAL app.current_clinic_id = '<uuid>'`) is
--   established for all API requests and background jobs.
--
-- Fail-closed behavior:
--   When `app.current_clinic_id` is unset or empty, `NULLIF(..., '')::uuid`
--   evaluates to NULL, and `clinic_id = NULL` evaluates to UNKNOWN (false),
--   denying all tenant-scoped row access by default.

-- Helper expression used across all clinic-scoped tables:
--   clinic_id = NULLIF(current_setting('app.current_clinic_id', true), '')::uuid

DO $$
DECLARE
    tbl TEXT;
    clinic_tables TEXT[] := ARRAY[
        'clinic_memberships',
        'clinic_patients',
        'consultations',
        'consent_events',
        'consultation_artifacts',
        'transcription_jobs',
        'transcript_segments',
        'speaker_mappings',
        'clinical_record_versions',
        'prescription_items',
        'clinical_provenance',
        'clinical_approvals',
        'clinical_correction_events',
        'communication_records',
        'audit_events'
    ];
BEGIN
    FOREACH tbl IN ARRAY clinic_tables LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY;', tbl);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY;', tbl);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation_policy ON %I;', tbl);
        EXECUTE format(
            'CREATE POLICY tenant_isolation_policy ON %I
             USING (clinic_id = NULLIF(current_setting(''app.current_clinic_id'', true), '''')::uuid)
             WITH CHECK (clinic_id = NULLIF(current_setting(''app.current_clinic_id'', true), '''')::uuid);',
            tbl
        );
    END LOOP;
END
$$;
