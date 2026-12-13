"""WP-03C.2 Stage 2-R2: Least-privilege refinements for patients and users.

Revision ID: 0006_security_least_privilege
Revises: 0005_rls_and_append_only
"""
from __future__ import annotations

from alembic import op

revision = "0006_security_least_privilege"
down_revision = "0005_rls_and_append_only"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    op.execute(
        """
        -- 1. Patient insertion isolation: require create_or_link_clinic_patient()
        DROP POLICY IF EXISTS patients_clinic_insert_policy ON public.patients;
        CREATE POLICY patients_clinic_insert_policy ON public.patients
            FOR INSERT
            WITH CHECK (
                current_user = 'nidanflow_owner'
                AND public.current_clinic_uuid() IS NOT NULL
            );

        -- 2. Narrowly scoped login credentials RPC (exact email match, single row)
        CREATE OR REPLACE FUNCTION public.auth_get_login_credentials(p_email text)
        RETURNS TABLE (
            user_id uuid,
            email text,
            full_name text,
            account_status text,
            password_hash text
        )
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT
                u.id,
                u.email::text,
                u.full_name::text,
                u.account_status::text,
                u.password_hash::text
            FROM public.users u
            WHERE u.email = lower(trim(COALESCE(p_email, '')))
            LIMIT 1;
        $$;

        REVOKE ALL ON FUNCTION public.auth_get_login_credentials(text) FROM PUBLIC;

        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'nidanflow_app') THEN
                -- Revoke direct INSERT on patients; retain SELECT and UPDATE under RLS
                REVOKE INSERT ON TABLE public.patients FROM nidanflow_app;

                -- Revoke table-level SELECT on users; grant non-secret columns only
                REVOKE SELECT ON TABLE public.users FROM nidanflow_app;
                GRANT SELECT (
                    id,
                    email,
                    phone,
                    full_name,
                    external_identity_reference,
                    account_status,
                    created_at,
                    updated_at
                ) ON TABLE public.users TO nidanflow_app;

                GRANT EXECUTE ON FUNCTION public.auth_get_login_credentials(text) TO nidanflow_app;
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
                GRANT INSERT ON TABLE public.patients TO nidanflow_app;
                GRANT SELECT ON TABLE public.users TO nidanflow_app;
            END IF;
        END
        $$;

        DROP FUNCTION IF EXISTS public.auth_get_login_credentials(text);

        DROP POLICY IF EXISTS patients_clinic_insert_policy ON public.patients;
        CREATE POLICY patients_clinic_insert_policy ON public.patients
            FOR INSERT
            WITH CHECK (public.current_clinic_uuid() IS NOT NULL);
        """
    )
