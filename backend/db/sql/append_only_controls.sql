-- NF-DBD-001: Append-Only Controls for Consent and Audit History
--
-- Restricts UPDATE, DELETE, and TRUNCATE permissions on consent_events and
-- audit_events for the runtime application database role (replace :app_role
-- or `nidanflow_app` with the least-privilege runtime PostgreSQL role).
--
-- Apply this script with a privileged migration/admin role after creating
-- the runtime application role.

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'nidanflow_app') THEN
        REVOKE UPDATE, DELETE, TRUNCATE ON TABLE consent_events FROM nidanflow_app;
        REVOKE UPDATE, DELETE, TRUNCATE ON TABLE audit_events FROM nidanflow_app;
        GRANT SELECT, INSERT ON TABLE consent_events TO nidanflow_app;
        GRANT SELECT, INSERT ON TABLE audit_events TO nidanflow_app;
    END IF;
END
$$;

-- Defense-in-depth trigger preventing mutation/deletion of historical events
-- even if executed by a non-exempted role.
CREATE OR REPLACE FUNCTION prevent_append_only_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'Table % is append-only; % operations are prohibited.', TG_TABLE_NAME, TG_OP;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_consent_events_append_only ON consent_events;
CREATE TRIGGER trg_consent_events_append_only
    BEFORE UPDATE OR DELETE ON consent_events
    FOR EACH ROW EXECUTE FUNCTION prevent_append_only_mutation();

DROP TRIGGER IF EXISTS trg_audit_events_append_only ON audit_events;
CREATE TRIGGER trg_audit_events_append_only
    BEFORE UPDATE OR DELETE ON audit_events
    FOR EACH ROW EXECUTE FUNCTION prevent_append_only_mutation();
