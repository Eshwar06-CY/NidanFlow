"""Remove unnecessary FOR UPDATE lock on public.patients inside patient_auth_register_account.

PostgreSQL applies UPDATE RLS policies to SELECT ... FOR UPDATE, which caused
pre-authentication patient lookup to return 0 rows even with patients_owner_definer_select_policy.
The activation token row itself remains locked with FOR UPDATE to guarantee atomic single-use.

Revision ID: 0014_fix_register_rpc_lock
Revises: 0013_patient_activation_fixes
"""
from __future__ import annotations

from alembic import op

revision = "0014_fix_register_rpc_lock"
down_revision = "0013_patient_activation_fixes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.patient_auth_register_account(
            p_patient_reference text,
            p_activation_token_hash text,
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
            v_token_id uuid;
            v_account public.patient_accounts%ROWTYPE;
            v_email text;
            v_ref text;
            v_hash text;
            v_now timestamptz := pg_catalog.clock_timestamp();
        BEGIN
            v_ref := trim(COALESCE(p_patient_reference, ''));
            v_email := lower(trim(COALESCE(p_email, '')));
            v_hash := lower(trim(COALESCE(p_activation_token_hash, '')));

            IF v_ref = '' OR v_email = '' OR COALESCE(p_password_hash, '') = '' THEN
                RETURN;
            END IF;
            IF v_hash !~ '^[0-9a-f]{64}$' THEN
                RETURN;
            END IF;

            -- Read-only lookup (do NOT use FOR UPDATE on public.patients; token row holds the lock)
            SELECT * INTO v_patient
            FROM public.patients p
            WHERE p.patient_reference = v_ref
            LIMIT 1;

            IF NOT FOUND THEN
                RETURN;
            END IF;

            -- Atomically verify & lock unexpired, unconsumed, unrevoked token bound to this patient
            SELECT t.id INTO v_token_id
            FROM public.patient_activation_tokens t
            WHERE t.patient_id = v_patient.id
              AND t.token_hash = v_hash
              AND t.consumed_at IS NULL
              AND t.revoked_at IS NULL
              AND t.expires_at > v_now
            LIMIT 1
            FOR UPDATE;

            IF NOT FOUND THEN
                RETURN;
            END IF;

            -- Consume token atomically before creating account (single-use enforcement)
            UPDATE public.patient_activation_tokens
            SET consumed_at = v_now
            WHERE id = v_token_id;

            INSERT INTO public.patient_accounts (
                id, patient_id, email, password_hash, status, created_at, updated_at
            )
            VALUES (
                pg_catalog.gen_random_uuid(), v_patient.id, v_email, p_password_hash, 'ACTIVE', v_now, v_now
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
        REVOKE ALL ON FUNCTION public.patient_auth_register_account(text, text, text, text) FROM PUBLIC;

        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'nidanflow_app') THEN
                GRANT EXECUTE ON FUNCTION public.patient_auth_register_account(text, text, text, text) TO nidanflow_app;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    raise RuntimeError(
        "Downgrade of 0014_fix_register_rpc_lock is blocked to keep the hardened "
        "patient registration RPC consistent. Restore from a verified backup if needed."
    )
