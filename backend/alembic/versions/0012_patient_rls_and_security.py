"""DEF-001 & DEF-002: Enable RLS/FORCE RLS on patient_accounts and patient_reminders,
revoke direct password_hash access on patient_accounts, and add narrowly scoped
SECURITY DEFINER RPCs for patient authentication and approved-record retrieval.

Revision ID: 0012_patient_rls_and_security
Revises: 0011_patient_pwa_reminders
"""
from __future__ import annotations

from alembic import op

revision = "0012_patient_rls_and_security"
down_revision = "0011_patient_pwa_reminders"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    op.execute(
        """
        -- 1. Helper returning transaction-local app.current_patient_id (fail-closed NULL)
        CREATE OR REPLACE FUNCTION public.current_patient_uuid()
        RETURNS uuid
        LANGUAGE plpgsql
        STABLE
        AS $$
        DECLARE
            raw text;
        BEGIN
            raw := NULLIF(current_setting('app.current_patient_id', true), '');
            IF raw IS NULL THEN
                RETURN NULL;
            END IF;
            RETURN raw::uuid;
        EXCEPTION WHEN invalid_text_representation THEN
            RETURN NULL;
        END;
        $$;

        REVOKE ALL ON FUNCTION public.current_patient_uuid() FROM PUBLIC;

        -- 2. Enable RLS and FORCE RLS on patient_accounts
        ALTER TABLE public.patient_accounts ENABLE ROW LEVEL SECURITY;
        ALTER TABLE public.patient_accounts FORCE ROW LEVEL SECURITY;

        DROP POLICY IF EXISTS patient_accounts_select_policy ON public.patient_accounts;
        CREATE POLICY patient_accounts_select_policy ON public.patient_accounts
            FOR SELECT
            USING (
                current_user = 'nidanflow_owner'
                OR patient_id = public.current_patient_uuid()
            );

        DROP POLICY IF EXISTS patient_accounts_insert_policy ON public.patient_accounts;
        CREATE POLICY patient_accounts_insert_policy ON public.patient_accounts
            FOR INSERT
            WITH CHECK (current_user = 'nidanflow_owner');

        DROP POLICY IF EXISTS patient_accounts_update_policy ON public.patient_accounts;
        CREATE POLICY patient_accounts_update_policy ON public.patient_accounts
            FOR UPDATE
            USING (current_user = 'nidanflow_owner')
            WITH CHECK (current_user = 'nidanflow_owner');

        -- 3. Enable RLS and FORCE RLS on patient_reminders
        ALTER TABLE public.patient_reminders ENABLE ROW LEVEL SECURITY;
        ALTER TABLE public.patient_reminders FORCE ROW LEVEL SECURITY;

        DROP POLICY IF EXISTS patient_reminders_select_policy ON public.patient_reminders;
        CREATE POLICY patient_reminders_select_policy ON public.patient_reminders
            FOR SELECT
            USING (
                clinic_id = public.current_clinic_uuid()
                OR patient_id = public.current_patient_uuid()
            );

        DROP POLICY IF EXISTS patient_reminders_insert_policy ON public.patient_reminders;
        CREATE POLICY patient_reminders_insert_policy ON public.patient_reminders
            FOR INSERT
            WITH CHECK (clinic_id = public.current_clinic_uuid());

        DROP POLICY IF EXISTS patient_reminders_update_policy ON public.patient_reminders;
        CREATE POLICY patient_reminders_update_policy ON public.patient_reminders
            FOR UPDATE
            USING (clinic_id = public.current_clinic_uuid())
            WITH CHECK (clinic_id = public.current_clinic_uuid());

        -- 3b. SELECT-only owner-definer policies for SECURITY DEFINER patient RPCs.
        --     nidanflow_owner is NOT BYPASSRLS, so FORCE RLS still applies inside
        --     owner-owned SECURITY DEFINER functions. These policies grant NO direct
        --     access to nidanflow_app (whose CURRENT_USER is never nidanflow_owner).
        DROP POLICY IF EXISTS patients_owner_definer_select_policy ON public.patients;
        CREATE POLICY patients_owner_definer_select_policy ON public.patients
            FOR SELECT
            USING (CURRENT_USER = 'nidanflow_owner'::name);

        DROP POLICY IF EXISTS consultations_owner_definer_select_policy ON public.consultations;
        CREATE POLICY consultations_owner_definer_select_policy ON public.consultations
            FOR SELECT
            USING (CURRENT_USER = 'nidanflow_owner'::name);

        DROP POLICY IF EXISTS clinical_record_versions_owner_definer_select_policy ON public.clinical_record_versions;
        CREATE POLICY clinical_record_versions_owner_definer_select_policy ON public.clinical_record_versions
            FOR SELECT
            USING (CURRENT_USER = 'nidanflow_owner'::name);

        DROP POLICY IF EXISTS clinical_approvals_owner_definer_select_policy ON public.clinical_approvals;
        CREATE POLICY clinical_approvals_owner_definer_select_policy ON public.clinical_approvals
            FOR SELECT
            USING (CURRENT_USER = 'nidanflow_owner'::name);

        DROP POLICY IF EXISTS prescription_items_owner_definer_select_policy ON public.prescription_items;
        CREATE POLICY prescription_items_owner_definer_select_policy ON public.prescription_items
            FOR SELECT
            USING (CURRENT_USER = 'nidanflow_owner'::name);

        DROP POLICY IF EXISTS consultation_artifacts_owner_definer_select_policy ON public.consultation_artifacts;
        CREATE POLICY consultation_artifacts_owner_definer_select_policy ON public.consultation_artifacts
            FOR SELECT
            USING (CURRENT_USER = 'nidanflow_owner'::name);

        -- 4. Narrowly scoped SECURITY DEFINER RPC: patient login credentials lookup
        CREATE OR REPLACE FUNCTION public.patient_auth_get_login_credentials(p_email text)
        RETURNS TABLE (
            account_id uuid,
            patient_id uuid,
            patient_reference text,
            full_name text,
            preferred_language text,
            email text,
            status text,
            password_hash text
        )
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT
                pa.id,
                pa.patient_id,
                p.patient_reference::text,
                p.full_name::text,
                p.preferred_language::text,
                pa.email::text,
                pa.status::text,
                pa.password_hash::text
            FROM public.patient_accounts pa
            JOIN public.patients p ON p.id = pa.patient_id
            WHERE pa.email = lower(trim(COALESCE(p_email, '')))
            LIMIT 1;
        $$;
        REVOKE ALL ON FUNCTION public.patient_auth_get_login_credentials(text) FROM PUBLIC;

        -- 5. Narrowly scoped SECURITY DEFINER RPC: atomic patient account registration
        CREATE OR REPLACE FUNCTION public.patient_auth_register_account(
            p_patient_reference text,
            p_email text,
            p_password_hash text
        )
        RETURNS TABLE (
            account_id uuid,
            patient_id uuid,
            patient_reference text,
            full_name text,
            preferred_language text,
            email text
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            v_patient public.patients%ROWTYPE;
            v_account public.patient_accounts%ROWTYPE;
            v_email text;
            v_ref text;
        BEGIN
            v_ref := trim(COALESCE(p_patient_reference, ''));
            v_email := lower(trim(COALESCE(p_email, '')));
            IF v_ref = '' OR v_email = '' OR COALESCE(p_password_hash, '') = '' THEN
                RAISE EXCEPTION 'Invalid patient registration parameters.' USING ERRCODE = '22023';
            END IF;

            SELECT * INTO v_patient
            FROM public.patients p
            WHERE p.patient_reference = v_ref
            LIMIT 1;

            IF NOT FOUND THEN
                RETURN;
            END IF;

            INSERT INTO public.patient_accounts (
                id, patient_id, email, password_hash, status, created_at, updated_at
            )
            VALUES (
                gen_random_uuid(), v_patient.id, v_email, p_password_hash, 'ACTIVE', now(), now()
            )
            RETURNING * INTO v_account;

            RETURN QUERY SELECT
                v_account.id,
                v_patient.id,
                v_patient.patient_reference::text,
                v_patient.full_name::text,
                v_patient.preferred_language::text,
                v_account.email::text;
        END;
        $$;
        REVOKE ALL ON FUNCTION public.patient_auth_register_account(text, text, text) FROM PUBLIC;

        -- 6. Narrowly scoped SECURITY DEFINER RPC: verify active patient account & profile
        CREATE OR REPLACE FUNCTION public.patient_auth_get_active_profile(
            p_account_id uuid,
            p_patient_id uuid
        )
        RETURNS TABLE (
            patient_id uuid,
            patient_reference text,
            full_name text,
            preferred_language text,
            email text
        )
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT
                p.id,
                p.patient_reference::text,
                p.full_name::text,
                p.preferred_language::text,
                pa.email::text
            FROM public.patient_accounts pa
            JOIN public.patients p ON p.id = pa.patient_id
            WHERE pa.id = p_account_id
              AND pa.patient_id = p_patient_id
              AND pa.status = 'ACTIVE'
            LIMIT 1;
        $$;
        REVOKE ALL ON FUNCTION public.patient_auth_get_active_profile(uuid, uuid) FROM PUBLIC;

        -- 7. Narrowly scoped SECURITY DEFINER RPC: list ONLY doctor-approved consultations for current patient
        CREATE OR REPLACE FUNCTION public.patient_portal_list_approved_consultations(
            p_patient_id uuid
        )
        RETURNS TABLE (
            consultation_id uuid,
            clinic_name text,
            approved_at timestamptz,
            version_number integer,
            content_hash text,
            chief_complaint text,
            clinical_assessment text,
            follow_up text,
            lifestyle_advice text,
            patient_summary jsonb,
            prescriptions jsonb,
            artifact_id uuid
        )
        LANGUAGE plpgsql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            v_ctx_patient uuid;
        BEGIN
            v_ctx_patient := public.current_patient_uuid();
            IF v_ctx_patient IS NULL OR v_ctx_patient <> p_patient_id THEN
                RAISE EXCEPTION 'Patient context mismatch.' USING ERRCODE = '42501';
            END IF;

            RETURN QUERY
            SELECT
                c.id AS consultation_id,
                cl.name::text AS clinic_name,
                ca.approved_at,
                crv.version_number,
                ca.content_hash::text,
                crv.chief_complaint::text,
                crv.clinical_assessment::text,
                crv.follow_up::text,
                crv.lifestyle_advice::text,
                COALESCE(crv.patient_summary_json::jsonb, '{}'::jsonb) AS patient_summary,
                COALESCE(
                    (
                        SELECT jsonb_agg(
                            jsonb_build_object(
                                'medicine_name', rx.medicine_name,
                                'dosage', rx.dosage,
                                'frequency', rx.frequency,
                                'duration', rx.duration,
                                'instructions', rx.instructions,
                                'uncertain', rx.uncertain
                            )
                            ORDER BY rx.id
                        )
                        FROM public.prescription_items rx
                        WHERE rx.clinic_id = c.clinic_id
                          AND rx.clinical_record_version_id = crv.id
                    ),
                    '[]'::jsonb
                ) AS prescriptions,
                (
                    SELECT art.id
                    FROM public.consultation_artifacts art
                    WHERE art.clinic_id = c.clinic_id
                      AND art.consultation_id = c.id
                      AND art.clinical_record_version_id = crv.id
                      AND art.artifact_type = 'PATIENT_SUMMARY_AUDIO'
                      AND art.deleted_at IS NULL
                    ORDER BY art.created_at DESC
                    LIMIT 1
                ) AS artifact_id
            FROM public.consultations c
            JOIN public.clinical_approvals ca
              ON ca.consultation_id = c.id
             AND ca.clinic_id = c.clinic_id
             AND ca.approval_status = 'APPROVED'
            JOIN public.clinical_record_versions crv
              ON crv.id = ca.clinical_record_version_id
             AND crv.clinic_id = c.clinic_id
            JOIN public.clinics cl
              ON cl.id = c.clinic_id
            WHERE c.patient_id = v_ctx_patient
            ORDER BY ca.approved_at DESC;
        END;
        $$;
        REVOKE ALL ON FUNCTION public.patient_portal_list_approved_consultations(uuid) FROM PUBLIC;

        -- 8. Least-privilege grants for nidanflow_app
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'nidanflow_app') THEN
                -- Revoke broad access on patient_accounts; allow non-secret columns only
                REVOKE ALL ON TABLE public.patient_accounts FROM nidanflow_app;
                GRANT SELECT (
                    id, patient_id, email, status, created_at, updated_at
                ) ON TABLE public.patient_accounts TO nidanflow_app;

                -- Grant EXECUTE on narrowly scoped RPCs and helper
                GRANT EXECUTE ON FUNCTION public.current_patient_uuid() TO nidanflow_app;
                GRANT EXECUTE ON FUNCTION public.patient_auth_get_login_credentials(text) TO nidanflow_app;
                GRANT EXECUTE ON FUNCTION public.patient_auth_register_account(text, text, text) TO nidanflow_app;
                GRANT EXECUTE ON FUNCTION public.patient_auth_get_active_profile(uuid, uuid) TO nidanflow_app;
                GRANT EXECUTE ON FUNCTION public.patient_portal_list_approved_consultations(uuid) TO nidanflow_app;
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
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'nidanflow_app') THEN
                GRANT SELECT, INSERT, UPDATE ON TABLE public.patient_accounts TO nidanflow_app;
            END IF;
        END
        $$;

        DROP FUNCTION IF EXISTS public.patient_portal_list_approved_consultations(uuid);
        DROP FUNCTION IF EXISTS public.patient_auth_get_active_profile(uuid, uuid);
        DROP FUNCTION IF EXISTS public.patient_auth_register_account(text, text, text);
        DROP FUNCTION IF EXISTS public.patient_auth_get_login_credentials(text);

        DROP POLICY IF EXISTS consultation_artifacts_owner_definer_select_policy ON public.consultation_artifacts;
        DROP POLICY IF EXISTS prescription_items_owner_definer_select_policy ON public.prescription_items;
        DROP POLICY IF EXISTS clinical_approvals_owner_definer_select_policy ON public.clinical_approvals;
        DROP POLICY IF EXISTS clinical_record_versions_owner_definer_select_policy ON public.clinical_record_versions;
        DROP POLICY IF EXISTS consultations_owner_definer_select_policy ON public.consultations;
        DROP POLICY IF EXISTS patients_owner_definer_select_policy ON public.patients;

        DROP POLICY IF EXISTS patient_reminders_update_policy ON public.patient_reminders;
        DROP POLICY IF EXISTS patient_reminders_insert_policy ON public.patient_reminders;
        DROP POLICY IF EXISTS patient_reminders_select_policy ON public.patient_reminders;
        ALTER TABLE public.patient_reminders NO FORCE ROW LEVEL SECURITY;
        ALTER TABLE public.patient_reminders DISABLE ROW LEVEL SECURITY;

        DROP POLICY IF EXISTS patient_accounts_update_policy ON public.patient_accounts;
        DROP POLICY IF EXISTS patient_accounts_insert_policy ON public.patient_accounts;
        DROP POLICY IF EXISTS patient_accounts_select_policy ON public.patient_accounts;
        ALTER TABLE public.patient_accounts NO FORCE ROW LEVEL SECURITY;
        ALTER TABLE public.patient_accounts DISABLE ROW LEVEL SECURITY;

        DROP FUNCTION IF EXISTS public.current_patient_uuid();
        """
    )
