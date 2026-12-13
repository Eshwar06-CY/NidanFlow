"""Remediate AUD-001, AUD-002, and AUD-004:
- AUD-001: Clinic-issued, expiring, single-use SHA-256 patient activation tokens
  and hardened 4-arg patient_auth_register_account RPC (drops insecure 3-arg overload).
- AUD-002: Enforce clinic scope in create_or_link_clinic_patient so a clinic cannot
  silently link a patient belonging to another clinic.
- AUD-004: Add explicit SET search_path = pg_catalog, public to current_patient_uuid().

Revision ID: 0013_patient_activation_fixes
Revises: 0012_patient_rls_and_security
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0013_patient_activation_fixes"
down_revision = "0012_patient_rls_and_security"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        op.create_table(
            "patient_activation_tokens",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("clinic_id", sa.Uuid(), nullable=False),
            sa.Column("patient_id", sa.Uuid(), nullable=False),
            sa.Column("token_hash", sa.String(length=64), nullable=False),
            sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.CheckConstraint("length(token_hash) = 64", name="ck_pat_activation_token_hash_len"),
            sa.ForeignKeyConstraint(["clinic_id"], ["clinics.id"], ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["patient_id"], ["patients.id"], ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("token_hash", name="uq_pat_activation_token_hash"),
        )
        op.create_index("ix_pat_activation_clinic_patient", "patient_activation_tokens", ["clinic_id", "patient_id"])
        return

    op.execute(
        """
        -- AUD-004: Explicit search_path on current_patient_uuid()
        CREATE OR REPLACE FUNCTION public.current_patient_uuid()
        RETURNS uuid
        LANGUAGE plpgsql
        STABLE
        SET search_path = pg_catalog, public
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

        -- AUD-002: Enforce clinic scope in create_or_link_clinic_patient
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
            v_patient_exists boolean := false;
            v_linked_here boolean := false;
        BEGIN
            IF v_clinic_id IS NULL THEN
                RAISE EXCEPTION 'Clinic context (app.current_clinic_id) is required'
                    USING ERRCODE = '42501';
            END IF;

            IF p_patient_id IS NOT NULL THEN
                SELECT EXISTS (SELECT 1 FROM public.patients WHERE id = v_pid)
                INTO v_patient_exists;
            END IF;

            IF v_patient_exists THEN
                SELECT EXISTS (
                    SELECT 1 FROM public.clinic_patients
                    WHERE clinic_id = v_clinic_id AND patient_id = v_pid
                ) INTO v_linked_here;

                IF NOT v_linked_here THEN
                    -- Reject cross-clinic patient UUID linking without exposing PII.
                    RAISE EXCEPTION 'Cross-clinic patient linking is not permitted.'
                        USING ERRCODE = '42501';
                END IF;
                -- Idempotent same-clinic return.
                RETURN v_pid;
            END IF;

            INSERT INTO public.patients (
                id, patient_reference, full_name, date_of_birth, sex, primary_phone, preferred_language
            ) VALUES (
                v_pid, p_patient_reference, p_full_name, p_date_of_birth, p_sex, p_primary_phone,
                COALESCE(NULLIF(p_preferred_language, ''), 'kn')
            );

            INSERT INTO public.clinic_patients (
                id, clinic_id, patient_id, clinic_patient_number, registration_status, created_by
            ) VALUES (
                pg_catalog.gen_random_uuid(), v_clinic_id, v_pid, p_clinic_patient_number, 'ACTIVE', p_created_by
            );

            RETURN v_pid;
        END;
        $$;
        REVOKE ALL ON FUNCTION public.create_or_link_clinic_patient(
            uuid, text, text, date, text, text, text, text, uuid
        ) FROM PUBLIC;

        -- AUD-001: Clinic-issued, expiring, single-use patient activation tokens
        CREATE TABLE IF NOT EXISTS public.patient_activation_tokens (
            id uuid PRIMARY KEY,
            clinic_id uuid NOT NULL REFERENCES public.clinics(id) ON DELETE RESTRICT,
            patient_id uuid NOT NULL REFERENCES public.patients(id) ON DELETE RESTRICT,
            token_hash varchar(64) NOT NULL,
            created_by_user_id uuid NULL REFERENCES public.users(id) ON DELETE SET NULL,
            expires_at timestamptz NOT NULL,
            consumed_at timestamptz NULL,
            revoked_at timestamptz NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_pat_activation_token_hash UNIQUE (token_hash),
            CONSTRAINT ck_pat_activation_token_hash_len CHECK (length(token_hash) = 64)
        );
        CREATE INDEX IF NOT EXISTS ix_pat_activation_clinic_patient
            ON public.patient_activation_tokens (clinic_id, patient_id);

        ALTER TABLE public.patient_activation_tokens ENABLE ROW LEVEL SECURITY;
        ALTER TABLE public.patient_activation_tokens FORCE ROW LEVEL SECURITY;

        DROP POLICY IF EXISTS patient_activation_tokens_select_policy ON public.patient_activation_tokens;
        CREATE POLICY patient_activation_tokens_select_policy ON public.patient_activation_tokens
            FOR SELECT
            USING (
                current_user = 'nidanflow_owner'
                OR clinic_id = public.current_clinic_uuid()
            );

        DROP POLICY IF EXISTS patient_activation_tokens_insert_policy ON public.patient_activation_tokens;
        CREATE POLICY patient_activation_tokens_insert_policy ON public.patient_activation_tokens
            FOR INSERT
            WITH CHECK (clinic_id = public.current_clinic_uuid());

        DROP POLICY IF EXISTS patient_activation_tokens_update_policy ON public.patient_activation_tokens;
        CREATE POLICY patient_activation_tokens_update_policy ON public.patient_activation_tokens
            FOR UPDATE
            USING (
                current_user = 'nidanflow_owner'
                OR clinic_id = public.current_clinic_uuid()
            )
            WITH CHECK (
                current_user = 'nidanflow_owner'
                OR clinic_id = public.current_clinic_uuid()
            );

        -- Remove insecure 3-arg registration RPC (allowed claim by patient_reference alone)
        DROP FUNCTION IF EXISTS public.patient_auth_register_account(text, text, text);

        -- Create hardened 4-arg registration RPC requiring atomic single-use activation token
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

            SELECT * INTO v_patient
            FROM public.patients p
            WHERE p.patient_reference = v_ref
            LIMIT 1
            FOR UPDATE;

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
                GRANT SELECT, INSERT, UPDATE ON TABLE public.patient_activation_tokens TO nidanflow_app;
                GRANT EXECUTE ON FUNCTION public.current_patient_uuid() TO nidanflow_app;
                GRANT EXECUTE ON FUNCTION public.create_or_link_clinic_patient(
                    uuid, text, text, date, text, text, text, text, uuid
                ) TO nidanflow_app;
                GRANT EXECUTE ON FUNCTION public.patient_auth_register_account(text, text, text, text) TO nidanflow_app;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    """Explicitly refuses silent downgrade.

    Downgrading 0013_patient_activation_fixes would reintroduce:
    - AUD-001: unauthenticated patient account takeover via 3-arg registration RPC.
    - AUD-002: cross-clinic patient linking inside create_or_link_clinic_patient.
    - AUD-004: missing explicit search_path on current_patient_uuid().

    If rollback is genuinely required in an isolated environment, restore from a
    verified pre-migration backup instead of silently restoring insecure permissions.
    """
    raise RuntimeError(
        "Downgrade of 0013_patient_activation_fixes is blocked because it would "
        "restore insecure patient registration (AUD-001) and cross-clinic linking "
        "(AUD-002) controls. Restore from a verified backup if rollback is required."
    )
