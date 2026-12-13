"""WP-03C.2: PostgreSQL RLS policies, SECURITY DEFINER RPCs, privileges, and append-only triggers.

Revision ID: 0005_rls_and_append_only
Revises: 0004_auth_sessions
"""
from __future__ import annotations

from alembic import op

revision = "0005_rls_and_append_only"
down_revision = "0004_auth_sessions"
branch_labels = None
depends_on = None

STANDARD_CLINIC_TABLES = (
    "clinic_patients",
    "consultations",
    "consent_events",
    "consultation_artifacts",
    "transcription_jobs",
    "transcript_segments",
    "speaker_mappings",
    "clinical_record_versions",
    "prescription_items",
    "clinical_provenance",
    "clinical_approvals",
    "clinical_correction_events",
    "communication_records",
)

ALL_RLS_TABLES = (
    *STANDARD_CLINIC_TABLES,
    "clinic_memberships",
    "audit_events",
    "user_sessions",
    "patients",
)


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    # 1. Transaction-local GUC helper functions (SECURITY INVOKER, fail-closed)
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.current_user_uuid()
        RETURNS uuid
        LANGUAGE sql
        STABLE
        SECURITY INVOKER
        SET search_path = pg_catalog, public
        AS $$
            SELECT NULLIF(pg_catalog.current_setting('app.current_user_id', true), '')::uuid;
        $$;

        CREATE OR REPLACE FUNCTION public.current_clinic_uuid()
        RETURNS uuid
        LANGUAGE sql
        STABLE
        SECURITY INVOKER
        SET search_path = pg_catalog, public
        AS $$
            SELECT NULLIF(pg_catalog.current_setting('app.current_clinic_id', true), '')::uuid;
        $$;
        """
    )

    # 2. Controlled SECURITY DEFINER RPCs
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.write_global_audit_event(
            p_action text,
            p_entity_type text,
            p_entity_id text,
            p_actor_user_id uuid,
            p_outcome text,
            p_request_reference text,
            p_metadata jsonb DEFAULT '{}'::jsonb
        )
        RETURNS uuid
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            v_id uuid := pg_catalog.gen_random_uuid();
            v_meta jsonb;
        BEGIN
            IF p_action NOT IN (
                'AUTH_LOGIN_SUCCESS',
                'AUTH_LOGIN_FAILED',
                'AUTH_LOGOUT',
                'AUTH_REFRESH_ROTATED',
                'AUTH_REFRESH_REUSE_DETECTED',
                'AUTH_TOKEN_REFRESHED',
                'AUTH_PASSWORD_RESET_REQUESTED',
                'AUTH_PASSWORD_RESET_COMPLETED',
                'TENANT_ACCESS_DENIED'
            ) THEN
                RAISE EXCEPTION 'Disallowed global audit action: %', p_action
                    USING ERRCODE = '42501';
            END IF;

            v_meta := COALESCE(p_metadata, '{}'::jsonb) || jsonb_build_object(
                '_provenance',
                jsonb_build_object(
                    'source', 'write_global_audit_event',
                    'session_user', session_user,
                    'effective_owner', current_user,
                    'txid', pg_catalog.txid_current()
                )
            );

            INSERT INTO public.audit_events (
                id,
                organization_id,
                clinic_id,
                actor_user_id,
                action,
                entity_type,
                entity_id,
                event_timestamp,
                request_reference,
                outcome,
                metadata_json
            ) VALUES (
                v_id,
                NULL,
                NULL,
                p_actor_user_id,
                p_action,
                p_entity_type,
                p_entity_id,
                pg_catalog.clock_timestamp(),
                p_request_reference,
                COALESCE(NULLIF(p_outcome, ''), 'SUCCESS'),
                v_meta
            );

            RETURN v_id;
        END;
        $$;

        CREATE OR REPLACE FUNCTION public.auth_lookup_session_by_token_hash(
            p_token_hash text
        )
        RETURNS TABLE (
            session_id uuid,
            user_id uuid,
            token_family_id uuid,
            expires_at timestamptz,
            revoked_at timestamptz,
            account_status text
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        BEGIN
            IF p_token_hash IS NULL OR p_token_hash !~ '^[0-9a-f]{64}$' THEN
                RETURN;
            END IF;

            RETURN QUERY
            SELECT
                s.id,
                s.user_id,
                s.token_family_id,
                s.expires_at,
                s.revoked_at,
                u.account_status::text
            FROM public.user_sessions s
            JOIN public.users u ON u.id = s.user_id
            WHERE s.token_hash = p_token_hash;
        END;
        $$;

        CREATE OR REPLACE FUNCTION public.auth_rotate_refresh_session(
            p_token_hash text,
            p_new_session_id uuid,
            p_new_token_hash text,
            p_user_agent text DEFAULT NULL,
            p_ip_address text DEFAULT NULL
        )
        RETURNS TABLE (
            outcome text,
            user_id uuid,
            email text,
            token_family_id uuid,
            expires_at timestamptz
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            v_now timestamptz := pg_catalog.clock_timestamp();
            v_sess public.user_sessions%ROWTYPE;
            v_user public.users%ROWTYPE;
        BEGIN
            IF p_token_hash IS NULL OR p_token_hash !~ '^[0-9a-f]{64}$'
               OR p_new_token_hash IS NULL OR p_new_token_hash !~ '^[0-9a-f]{64}$' THEN
                RETURN QUERY SELECT 'NOT_FOUND'::text, NULL::uuid, NULL::text, NULL::uuid, NULL::timestamptz;
                RETURN;
            END IF;

            SELECT * INTO v_sess
            FROM public.user_sessions s
            WHERE s.token_hash = p_token_hash
            FOR UPDATE;

            IF NOT FOUND THEN
                RETURN QUERY SELECT 'NOT_FOUND'::text, NULL::uuid, NULL::text, NULL::uuid, NULL::timestamptz;
                RETURN;
            END IF;

            IF v_sess.revoked_at IS NOT NULL THEN
                UPDATE public.user_sessions
                SET revoked_at = v_now,
                    revocation_reason = 'refresh_token_reuse_detected'
                WHERE public.user_sessions.token_family_id = v_sess.token_family_id
                  AND public.user_sessions.revoked_at IS NULL;

                RETURN QUERY SELECT 'REUSE_DETECTED'::text, v_sess.user_id, NULL::text, v_sess.token_family_id, v_sess.expires_at;
                RETURN;
            END IF;

            IF v_sess.expires_at <= v_now THEN
                UPDATE public.user_sessions
                SET revoked_at = v_now,
                    revocation_reason = 'expired'
                WHERE id = v_sess.id;

                RETURN QUERY SELECT 'EXPIRED'::text, v_sess.user_id, NULL::text, v_sess.token_family_id, v_sess.expires_at;
                RETURN;
            END IF;

            SELECT * INTO v_user FROM public.users u WHERE u.id = v_sess.user_id;
            IF NOT FOUND OR v_user.account_status <> 'ACTIVE' THEN
                UPDATE public.user_sessions
                SET revoked_at = v_now,
                    revocation_reason = 'user_inactive'
                WHERE id = v_sess.id;

                RETURN QUERY SELECT 'USER_INACTIVE'::text, v_sess.user_id, NULL::text, v_sess.token_family_id, v_sess.expires_at;
                RETURN;
            END IF;

            UPDATE public.user_sessions
            SET revoked_at = v_now,
                last_used_at = v_now,
                revocation_reason = 'rotated'
            WHERE id = v_sess.id;

            INSERT INTO public.user_sessions (
                id,
                user_id,
                token_hash,
                token_family_id,
                parent_session_id,
                created_at,
                expires_at,
                last_used_at,
                user_agent,
                ip_address
            ) VALUES (
                p_new_session_id,
                v_user.id,
                p_new_token_hash,
                v_sess.token_family_id,
                v_sess.id,
                v_now,
                v_sess.expires_at,
                v_now,
                COALESCE(LEFT(p_user_agent, 255), v_sess.user_agent),
                COALESCE(LEFT(p_ip_address, 64), v_sess.ip_address)
            );

            RETURN QUERY SELECT 'ROTATED'::text, v_user.id, v_user.email::text, v_sess.token_family_id, v_sess.expires_at;
        END;
        $$;

        CREATE OR REPLACE FUNCTION public.auth_revoke_session_by_token_hash(
            p_token_hash text,
            p_reason text DEFAULT 'logout'
        )
        RETURNS uuid
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            v_user_id uuid;
        BEGIN
            IF p_token_hash IS NULL OR p_token_hash !~ '^[0-9a-f]{64}$' THEN
                RETURN NULL;
            END IF;

            UPDATE public.user_sessions
            SET revoked_at = pg_catalog.clock_timestamp(),
                revocation_reason = COALESCE(NULLIF(p_reason, ''), 'logout')
            WHERE token_hash = p_token_hash
              AND revoked_at IS NULL
            RETURNING user_id INTO v_user_id;

            RETURN v_user_id;
        END;
        $$;

        CREATE OR REPLACE FUNCTION public.auth_create_password_reset_token(
            p_email text,
            p_token_hash text,
            p_ttl_seconds integer DEFAULT 900
        )
        RETURNS void
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            v_user_id uuid;
            v_now timestamptz := pg_catalog.clock_timestamp();
        BEGIN
            IF p_ttl_seconds IS NULL OR p_ttl_seconds < 60 OR p_ttl_seconds > 3600 THEN
                RAISE EXCEPTION 'Invalid reset token TTL: %', p_ttl_seconds;
            END IF;
            IF p_token_hash IS NULL OR p_token_hash !~ '^[0-9a-f]{64}$' THEN
                RAISE EXCEPTION 'Invalid reset token hash format';
            END IF;

            SELECT id INTO v_user_id
            FROM public.users
            WHERE email = lower(trim(COALESCE(p_email, '')))
              AND account_status = 'ACTIVE';

            IF v_user_id IS NULL THEN
                RETURN;
            END IF;

            UPDATE public.password_reset_tokens
            SET consumed_at = v_now
            WHERE user_id = v_user_id
              AND consumed_at IS NULL;

            INSERT INTO public.password_reset_tokens (
                id,
                user_id,
                token_hash,
                created_at,
                expires_at
            ) VALUES (
                pg_catalog.gen_random_uuid(),
                v_user_id,
                p_token_hash,
                v_now,
                v_now + make_interval(secs => p_ttl_seconds)
            );
        END;
        $$;

        CREATE OR REPLACE FUNCTION public.auth_complete_password_reset(
            p_token_hash text,
            p_new_password_hash text
        )
        RETURNS uuid
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            v_now timestamptz := pg_catalog.clock_timestamp();
            v_user_id uuid;
        BEGIN
            IF p_token_hash IS NULL OR p_token_hash !~ '^[0-9a-f]{64}$' THEN
                RETURN NULL;
            END IF;
            IF p_new_password_hash IS NULL OR length(trim(p_new_password_hash)) < 20 THEN
                RAISE EXCEPTION 'Invalid password hash';
            END IF;

            UPDATE public.password_reset_tokens
            SET consumed_at = v_now
            WHERE token_hash = p_token_hash
              AND consumed_at IS NULL
              AND expires_at > v_now
            RETURNING user_id INTO v_user_id;

            IF v_user_id IS NULL THEN
                RETURN NULL;
            END IF;

            UPDATE public.users
            SET password_hash = p_new_password_hash,
                updated_at = v_now
            WHERE id = v_user_id
              AND account_status = 'ACTIVE';

            IF NOT FOUND THEN
                RAISE EXCEPTION 'User account is inactive or missing';
            END IF;

            UPDATE public.user_sessions
            SET revoked_at = v_now,
                revocation_reason = 'password_reset'
            WHERE user_id = v_user_id
              AND revoked_at IS NULL;

            RETURN v_user_id;
        END;
        $$;

        CREATE OR REPLACE FUNCTION public.create_or_link_clinic_patient(
            p_patient_id uuid,
            p_patient_reference text,
            p_full_name text,
            p_date_of_birth date,
            p_sex text,
            p_primary_phone text,
            p_preferred_language text,
            p_clinic_patient_number text,
            p_created_by uuid
        )
        RETURNS uuid
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            v_clinic_id uuid := public.current_clinic_uuid();
            v_pid uuid := COALESCE(p_patient_id, pg_catalog.gen_random_uuid());
        BEGIN
            IF v_clinic_id IS NULL THEN
                RAISE EXCEPTION 'Clinic context (app.current_clinic_id) is required'
                    USING ERRCODE = '42501';
            END IF;

            IF p_patient_id IS NULL OR NOT EXISTS (SELECT 1 FROM public.patients WHERE id = v_pid) THEN
                INSERT INTO public.patients (
                    id, patient_reference, full_name, date_of_birth, sex, primary_phone, preferred_language
                ) VALUES (
                    v_pid, p_patient_reference, p_full_name, p_date_of_birth, p_sex, p_primary_phone,
                    COALESCE(NULLIF(p_preferred_language, ''), 'kn')
                );
            END IF;

            INSERT INTO public.clinic_patients (
                id, clinic_id, patient_id, clinic_patient_number, registration_status, created_by
            ) VALUES (
                pg_catalog.gen_random_uuid(), v_clinic_id, v_pid, p_clinic_patient_number, 'ACTIVE', p_created_by
            );

            RETURN v_pid;
        END;
        $$;
        """
    )

    # 3. Enable & FORCE ROW LEVEL SECURITY + Policies
    for tbl in STANDARD_CLINIC_TABLES:
        op.execute(f"ALTER TABLE public.{tbl} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE public.{tbl} FORCE ROW LEVEL SECURITY;")
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation_policy ON public.{tbl};")
        op.execute(
            f"""
            CREATE POLICY tenant_isolation_policy ON public.{tbl}
                FOR ALL
                USING (clinic_id = public.current_clinic_uuid())
                WITH CHECK (clinic_id = public.current_clinic_uuid());
            """
        )

    op.execute(
        """
        ALTER TABLE public.clinic_memberships ENABLE ROW LEVEL SECURITY;
        ALTER TABLE public.clinic_memberships FORCE ROW LEVEL SECURITY;
        DROP POLICY IF EXISTS tenant_isolation_policy ON public.clinic_memberships;
        DROP POLICY IF EXISTS clinic_memberships_select_policy ON public.clinic_memberships;
        DROP POLICY IF EXISTS clinic_memberships_write_policy ON public.clinic_memberships;
        CREATE POLICY clinic_memberships_select_policy ON public.clinic_memberships
            FOR SELECT
            USING (
                clinic_id = public.current_clinic_uuid()
                OR user_id = public.current_user_uuid()
            );
        CREATE POLICY clinic_memberships_insert_policy ON public.clinic_memberships
            FOR INSERT
            WITH CHECK (clinic_id = public.current_clinic_uuid());
        CREATE POLICY clinic_memberships_update_policy ON public.clinic_memberships
            FOR UPDATE
            USING (clinic_id = public.current_clinic_uuid())
            WITH CHECK (clinic_id = public.current_clinic_uuid());
        CREATE POLICY clinic_memberships_delete_policy ON public.clinic_memberships
            FOR DELETE
            USING (clinic_id = public.current_clinic_uuid());

        ALTER TABLE public.audit_events ENABLE ROW LEVEL SECURITY;
        ALTER TABLE public.audit_events FORCE ROW LEVEL SECURITY;
        DROP POLICY IF EXISTS tenant_isolation_policy ON public.audit_events;
        DROP POLICY IF EXISTS audit_events_select_policy ON public.audit_events;
        DROP POLICY IF EXISTS audit_events_insert_policy ON public.audit_events;
        CREATE POLICY audit_events_select_policy ON public.audit_events
            FOR SELECT
            USING (clinic_id = public.current_clinic_uuid());
        CREATE POLICY audit_events_insert_policy ON public.audit_events
            FOR INSERT
            WITH CHECK (
                (clinic_id IS NOT NULL AND clinic_id = public.current_clinic_uuid())
                OR (clinic_id IS NULL AND current_user = 'nidanflow_owner')
            );

        ALTER TABLE public.user_sessions ENABLE ROW LEVEL SECURITY;
        ALTER TABLE public.user_sessions FORCE ROW LEVEL SECURITY;
        DROP POLICY IF EXISTS user_sessions_self_policy ON public.user_sessions;
        CREATE POLICY user_sessions_self_policy ON public.user_sessions
            FOR ALL
            USING (
                user_id = public.current_user_uuid()
                OR current_user = 'nidanflow_owner'
            )
            WITH CHECK (
                user_id = public.current_user_uuid()
                OR current_user = 'nidanflow_owner'
            );

        ALTER TABLE public.patients ENABLE ROW LEVEL SECURITY;
        ALTER TABLE public.patients FORCE ROW LEVEL SECURITY;
        DROP POLICY IF EXISTS patients_clinic_select_policy ON public.patients;
        DROP POLICY IF EXISTS patients_clinic_insert_policy ON public.patients;
        DROP POLICY IF EXISTS patients_clinic_update_policy ON public.patients;
        CREATE POLICY patients_clinic_select_policy ON public.patients
            FOR SELECT
            USING (
                EXISTS (
                    SELECT 1 FROM public.clinic_patients cp
                    WHERE cp.patient_id = patients.id
                      AND cp.clinic_id = public.current_clinic_uuid()
                )
            );
        CREATE POLICY patients_clinic_insert_policy ON public.patients
            FOR INSERT
            WITH CHECK (public.current_clinic_uuid() IS NOT NULL);
        CREATE POLICY patients_clinic_update_policy ON public.patients
            FOR UPDATE
            USING (
                EXISTS (
                    SELECT 1 FROM public.clinic_patients cp
                    WHERE cp.patient_id = patients.id
                      AND cp.clinic_id = public.current_clinic_uuid()
                )
            )
            WITH CHECK (
                EXISTS (
                    SELECT 1 FROM public.clinic_patients cp
                    WHERE cp.patient_id = patients.id
                      AND cp.clinic_id = public.current_clinic_uuid()
                )
            );
        """
    )

    # 4. Append-only triggers (UPDATE, DELETE, and TRUNCATE)
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.prevent_append_only_mutation()
        RETURNS TRIGGER
        LANGUAGE plpgsql
        SECURITY INVOKER
        SET search_path = pg_catalog, public
        AS $$
        BEGIN
            RAISE EXCEPTION 'Table % is append-only; % operations are prohibited.', TG_TABLE_NAME, TG_OP
                USING ERRCODE = '42501';
        END;
        $$;

        DROP TRIGGER IF EXISTS trg_consent_events_append_only ON public.consent_events;
        CREATE TRIGGER trg_consent_events_append_only
            BEFORE UPDATE OR DELETE ON public.consent_events
            FOR EACH ROW EXECUTE FUNCTION public.prevent_append_only_mutation();

        DROP TRIGGER IF EXISTS trg_consent_events_no_truncate ON public.consent_events;
        CREATE TRIGGER trg_consent_events_no_truncate
            BEFORE TRUNCATE ON public.consent_events
            FOR EACH STATEMENT EXECUTE FUNCTION public.prevent_append_only_mutation();

        DROP TRIGGER IF EXISTS trg_audit_events_append_only ON public.audit_events;
        CREATE TRIGGER trg_audit_events_append_only
            BEFORE UPDATE OR DELETE ON public.audit_events
            FOR EACH ROW EXECUTE FUNCTION public.prevent_append_only_mutation();

        DROP TRIGGER IF EXISTS trg_audit_events_no_truncate ON public.audit_events;
        CREATE TRIGGER trg_audit_events_no_truncate
            BEFORE TRUNCATE ON public.audit_events
            FOR EACH STATEMENT EXECUTE FUNCTION public.prevent_append_only_mutation();
        """
    )

    # 5. Least-privilege grants & revocations for nidanflow_app + PUBLIC
    op.execute(
        """
        REVOKE TRUNCATE ON TABLE public.consent_events, public.audit_events FROM PUBLIC;

        REVOKE ALL ON FUNCTION public.current_user_uuid() FROM PUBLIC;
        REVOKE ALL ON FUNCTION public.current_clinic_uuid() FROM PUBLIC;
        REVOKE ALL ON FUNCTION public.write_global_audit_event(text, text, text, uuid, text, text, jsonb) FROM PUBLIC;
        REVOKE ALL ON FUNCTION public.auth_lookup_session_by_token_hash(text) FROM PUBLIC;
        REVOKE ALL ON FUNCTION public.auth_rotate_refresh_session(text, uuid, text, text, text) FROM PUBLIC;
        REVOKE ALL ON FUNCTION public.auth_revoke_session_by_token_hash(text, text) FROM PUBLIC;
        REVOKE ALL ON FUNCTION public.auth_create_password_reset_token(text, text, integer) FROM PUBLIC;
        REVOKE ALL ON FUNCTION public.auth_complete_password_reset(text, text) FROM PUBLIC;
        REVOKE ALL ON FUNCTION public.create_or_link_clinic_patient(uuid, text, text, date, text, text, text, text, uuid) FROM PUBLIC;
        REVOKE ALL ON FUNCTION public.prevent_append_only_mutation() FROM PUBLIC;

        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'nidanflow_app') THEN
                GRANT USAGE ON SCHEMA public TO nidanflow_app;
                GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO nidanflow_app;

                REVOKE ALL ON TABLE public.alembic_version FROM nidanflow_app;
                REVOKE ALL ON TABLE public.password_reset_tokens FROM nidanflow_app;

                -- Append-only tables: SELECT + INSERT only
                REVOKE ALL ON TABLE public.consent_events, public.audit_events FROM nidanflow_app;
                GRANT SELECT, INSERT ON TABLE public.consent_events, public.audit_events TO nidanflow_app;

                -- Users: no DELETE, and no direct UPDATE on password_hash
                REVOKE ALL ON TABLE public.users FROM nidanflow_app;
                GRANT SELECT, INSERT ON TABLE public.users TO nidanflow_app;
                GRANT UPDATE (full_name, phone, account_status, updated_at) ON TABLE public.users TO nidanflow_app;

                -- Global/session tables without DELETE
                REVOKE ALL ON TABLE public.user_sessions, public.patients, public.organizations, public.clinics, public.organization_memberships FROM nidanflow_app;
                GRANT SELECT, INSERT, UPDATE ON TABLE public.user_sessions, public.patients, public.organizations, public.clinics, public.organization_memberships TO nidanflow_app;

                -- Standard clinic-scoped tables
                GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE
                    public.clinic_memberships,
                    public.clinic_patients,
                    public.consultations,
                    public.consultation_artifacts,
                    public.transcription_jobs,
                    public.transcript_segments,
                    public.speaker_mappings,
                    public.clinical_record_versions,
                    public.prescription_items,
                    public.clinical_provenance,
                    public.clinical_approvals,
                    public.clinical_correction_events,
                    public.communication_records
                TO nidanflow_app;

                -- Function execution permissions
                GRANT EXECUTE ON FUNCTION public.current_user_uuid() TO nidanflow_app;
                GRANT EXECUTE ON FUNCTION public.current_clinic_uuid() TO nidanflow_app;
                GRANT EXECUTE ON FUNCTION public.write_global_audit_event(text, text, text, uuid, text, text, jsonb) TO nidanflow_app;
                GRANT EXECUTE ON FUNCTION public.auth_lookup_session_by_token_hash(text) TO nidanflow_app;
                GRANT EXECUTE ON FUNCTION public.auth_rotate_refresh_session(text, uuid, text, text, text) TO nidanflow_app;
                GRANT EXECUTE ON FUNCTION public.auth_revoke_session_by_token_hash(text, text) TO nidanflow_app;
                GRANT EXECUTE ON FUNCTION public.auth_create_password_reset_token(text, text, integer) TO nidanflow_app;
                GRANT EXECUTE ON FUNCTION public.auth_complete_password_reset(text, text) TO nidanflow_app;
                GRANT EXECUTE ON FUNCTION public.create_or_link_clinic_patient(uuid, text, text, date, text, text, text, text, uuid) TO nidanflow_app;
                GRANT EXECUTE ON FUNCTION public.prevent_append_only_mutation() TO nidanflow_app;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_events_no_truncate ON public.audit_events;
        DROP TRIGGER IF EXISTS trg_audit_events_append_only ON public.audit_events;
        DROP TRIGGER IF EXISTS trg_consent_events_no_truncate ON public.consent_events;
        DROP TRIGGER IF EXISTS trg_consent_events_append_only ON public.consent_events;
        DROP FUNCTION IF EXISTS public.prevent_append_only_mutation();

        DROP POLICY IF EXISTS patients_clinic_update_policy ON public.patients;
        DROP POLICY IF EXISTS patients_clinic_insert_policy ON public.patients;
        DROP POLICY IF EXISTS patients_clinic_select_policy ON public.patients;
        DROP POLICY IF EXISTS user_sessions_self_policy ON public.user_sessions;
        DROP POLICY IF EXISTS audit_events_insert_policy ON public.audit_events;
        DROP POLICY IF EXISTS audit_events_select_policy ON public.audit_events;
        DROP POLICY IF EXISTS clinic_memberships_delete_policy ON public.clinic_memberships;
        DROP POLICY IF EXISTS clinic_memberships_update_policy ON public.clinic_memberships;
        DROP POLICY IF EXISTS clinic_memberships_insert_policy ON public.clinic_memberships;
        DROP POLICY IF EXISTS clinic_memberships_select_policy ON public.clinic_memberships;
        """
    )

    for tbl in STANDARD_CLINIC_TABLES:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation_policy ON public.{tbl};")

    for tbl in ALL_RLS_TABLES:
        op.execute(f"ALTER TABLE public.{tbl} NO FORCE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE public.{tbl} DISABLE ROW LEVEL SECURITY;")

    op.execute(
        """
        DROP FUNCTION IF EXISTS public.create_or_link_clinic_patient(uuid, text, text, date, text, text, text, text, uuid);
        DROP FUNCTION IF EXISTS public.auth_complete_password_reset(text, text);
        DROP FUNCTION IF EXISTS public.auth_create_password_reset_token(text, text, integer);
        DROP FUNCTION IF EXISTS public.auth_revoke_session_by_token_hash(text, text);
        DROP FUNCTION IF EXISTS public.auth_rotate_refresh_session(text, uuid, text, text, text);
        DROP FUNCTION IF EXISTS public.auth_lookup_session_by_token_hash(text);
        DROP FUNCTION IF EXISTS public.write_global_audit_event(text, text, text, uuid, text, text, jsonb);
        DROP FUNCTION IF EXISTS public.current_clinic_uuid();
        DROP FUNCTION IF EXISTS public.current_user_uuid();
        """
    )
