# NidanFlow — WP-03C.2 Stage 2-R2: Security Corrections & Verification Report

**Project:** `D:\NidhanFlow`  
**Date:** 2026-12-11  
**Baseline:** WP-03C.2-R3 + Migration `0005_rls_and_append_only` + Stage 2-R1 Audit  
**Final Verdict:** `ACCEPTABLE`

---

## 1. Executive Summary & Final Verdict

All five findings from the WP-03C.2 Stage 2-R1 Security Acceptance Audit have been resolved and verified:

1. **Patient insertion isolation:** Direct `INSERT` on `public.patients` was revoked from `nidanflow_app`, and `patients_clinic_insert_policy` was tightened to require `current_user = 'nidanflow_owner' AND public.current_clinic_uuid() IS NOT NULL`. Patient creation now proceeds exclusively through `public.create_or_link_clinic_patient(...)`.
2. **Global `users` table least privilege:** Table-level `SELECT` on `public.users` was revoked from `nidanflow_app` and replaced with column-level `SELECT` on the 8 non-secret columns (excluding `password_hash`). `login_with_password` now uses the narrowly scoped `SECURITY DEFINER` function `public.auth_get_login_credentials(p_email text)`, and all non-login ORM `User` queries project non-secret columns via `load_only(...)` or `select(User.id)`.
3. **`user_sessions` owner exception:** Preserved untouched (`user_id = public.current_user_uuid() OR current_user = 'nidanflow_owner'`), with verified negative testing confirming `nidanflow_app` cannot `SET ROLE nidanflow_owner`.
4. **Verified post-0005 backup:** Created `backups/nidanflow_post_0005_20261211_231700.dump` (`141,695` bytes) before applying Migration `0006` and verified readability with `pg_restore --list` (exit code `0`).
5. **PostgreSQL security test isolation:** `backend/tests/test_pg_rls_security_foundation.py` now requires `TEST_PG_DATABASE_URL`, never falls back to `DATABASE_URL`, and explicitly rejects live `nidanflow` database targets. All 17 PostgreSQL security tests passed against a dedicated disposable `nidanflow_test` database with zero writes to live `nidanflow`.

**Final Verdict:** `ACCEPTABLE`

---

## 2. Pre-Change Git Status & Preservation Confirmation

- Branch: `main...origin/main`
- All existing Release 1, WP-02, WP-LIVE, Phase 1, and WP-03B uncommitted modifications and untracked files were preserved untouched.
- No destructive Git commands (`reset`, `clean`, `stash`, `checkout`, `rebase`) were executed, and no commits or pushes were made.
- Frozen architecture documents (`NF-PRD`, `NF-DBD`, `NF-SEC`) and historical migrations (`0001`–`0005`) were not modified.

---

## 3. Backup Path, Timestamp, Size & Verification

- **Path:** `backups/nidanflow_post_0005_20261211_231700.dump`
- **Format:** PostgreSQL custom format (`pg_dump -Fc`)
- **Timestamp:** `2026-12-11 23:17:01` (`2026-12-11 17:47:01 UTC`)
- **Size:** `141,695` bytes
- **Source DB:** `nidanflow`, PostgreSQL `16.16`, Alembic revision `0005_rls_and_append_only`
- **Verification:** `pg_restore --list` completed with `PG_RESTORE_LIST_FULL_EXIT=0` (`282` TOC entries). Not restored over the live database. Existing `backups/nidanflow_pre_0004_20261211_225109.dump` (`76,382` bytes) was preserved.

---

## 4. Migration Filename & Revision

- **File:** `backend/alembic/versions/0006_security_least_privilege.py`
- **Revision:** `0006_security_least_privilege`
- **Down Revision:** `0005_rls_and_append_only`
- **Applied:** Verified via `SELECT version_num FROM alembic_version` -> `0006_security_least_privilege`.

---

## 5. Patient Table Grants & RLS Policy Evidence

Queried from `information_schema.role_table_grants` and `pg_policies` on live `nidanflow`:

- **Grants for `nidanflow_app` on `public.patients`:** `SELECT`, `UPDATE` only (`INSERT` and `DELETE` revoked).
- **Policies on `public.patients` (`ENABLE` + `FORCE ROW LEVEL SECURITY`):**
  - `patients_clinic_insert_policy` (`INSERT`): `WITH CHECK ((CURRENT_USER = 'nidanflow_owner'::name) AND (current_clinic_uuid() IS NOT NULL))`
  - `patients_clinic_select_policy` (`SELECT`): `USING (EXISTS (SELECT 1 FROM clinic_patients cp WHERE cp.patient_id = patients.id AND cp.clinic_id = current_clinic_uuid()))`
  - `patients_clinic_update_policy` (`UPDATE`): `USING` & `WITH CHECK` require matching `clinic_patients` row for `current_clinic_uuid()`.

---

## 6. User Table & Column-Level Grants

Queried from `information_schema.role_table_grants` and `information_schema.role_column_grants` for `nidanflow_app` on `public.users`:

- **Table-level:** `INSERT` only (`SELECT`, `UPDATE`, `DELETE` revoked at table level).
- **Column-level `SELECT` (8 columns):** `account_status`, `created_at`, `email`, `external_identity_reference`, `full_name`, `id`, `phone`, `updated_at` (**`password_hash` excluded**).
- **Column-level `UPDATE` (4 columns):** `account_status`, `full_name`, `phone`, `updated_at` (**`password_hash` excluded**).
- **Column-level `INSERT` (9 columns):** All columns for `register_clinic_admin`.

---

## 7. Login Credentials RPC Ownership, Privileges & Contract

- **Function:** `public.auth_get_login_credentials(p_email text)`
- **Attributes (`pg_proc`):** `owner = nidanflow_owner`, `prosecdef = t` (`SECURITY DEFINER`), `LANGUAGE sql STABLE`, `SET search_path = pg_catalog, public`.
- **Privileges:** `REVOKE ALL FROM PUBLIC; GRANT EXECUTE TO nidanflow_app;`
- **Contract:** Performs exact lowercase-trimmed email lookup (`WHERE u.email = lower(trim(COALESCE(p_email, ''))) LIMIT 1`) and returns `(user_id, email, full_name, account_status, password_hash)`. Never exposes bulk user lists or returns `password_hash` in API responses.

---

## 8. Evidence Ordinary Application Queries Cannot Access `password_hash`

- `login_with_password` (`backend/services/auth/session_service.py`) calls `public.auth_get_login_credentials(:email)` on PostgreSQL.
- `_verify_active_user_and_session` (`backend/services/auth/dependencies.py`), `resolve_tenant_context` (`backend/services/auth/context.py`), `rotate_refresh_session`, `get_current_identity_details`, and `initiate_password_reset` (`backend/services/auth/session_service.py`) use `select(User.id)` or `.options(load_only(...))` excluding `User.password_hash`.
- Verified in `test_17_users_password_hash_select_denied_and_login_rpc_works`: both `SELECT password_hash FROM users` and `SELECT * FROM users` under `nidanflow_app` fail with `InsufficientPrivilege`.

---

## 9. Session RLS Preservation Evidence

- `user_sessions_self_policy` (`FOR ALL`) remains `(user_id = current_user_uuid()) OR (CURRENT_USER = 'nidanflow_owner'::name)` with `FORCE ROW LEVEL SECURITY`.
- `test_18_runtime_cannot_assume_owner_and_test_isolation_guards` confirmed `SET ROLE nidanflow_owner` as `nidanflow_app` raises `InsufficientPrivilege`.

---

## 10. PostgreSQL Test Isolation Implementation & Negative-Test Results

- `backend/tests/test_pg_rls_security_foundation.py` uses `_validate_test_pg_url(os.getenv("TEST_PG_DATABASE_URL", ""))`:
  - Never falls back to `DATABASE_URL` (skips if `TEST_PG_DATABASE_URL` is unset).
  - Raises `RuntimeError` if URL database name or `SELECT current_database()` is `nidanflow`.
- **Negative tests (`test_18`):** Confirmed empty `TEST_PG_DATABASE_URL` skips even when `DATABASE_URL` is set, and a live `nidanflow` target raises `RuntimeError`.
- **Disposable DB execution (`nidanflow_test`, dropped after run):** `17 passed, 0 failed, 0 skipped` in `3.29s`.
- **Live DB row-count check:** `organizations = 9`, `users = 15` unchanged before and after running `test_pg_rls_security_foundation.py` and the full container `pytest` suite.

---

## 11. Full Backend, Frontend, Build & Docker Results

- **Disposable PostgreSQL Security Suite (`TEST_PG_DATABASE_URL` -> `nidanflow_test`):** `17 passed, 0 failed` (`3.29s`).
- **Full Backend Container Suite (`python -m pytest tests -q --tb=short`):** `135 passed, 17 skipped` (`16.60s`). *(16 PG security tests skipped when `TEST_PG_DATABASE_URL` is unset; 1 disposable migration cycle test skipped when `MIGRATION_DATABASE_URL` is unset in runtime container.)*
- **Frontend Unit Tests (`node --test src/services/patientCareSharing.test.js`):** `3 passed, 0 failed`.
- **Frontend Production Build (`npm run build`):** Exit code `0` (`vite build` in `10.40s`).
- **Docker Compose Health:** `nidanflow-backend` (`healthy`), `nidanflow-frontend` (`healthy`), `nidanflow-postgres` (`healthy`).

---

## 12. Authentication & Patient Workflow Smoke-Test Results

Executed via `FastAPI TestClient` inside `nidanflow-backend` against live `nidanflow_app` PostgreSQL (`0006_security_least_privilege`) using synthetic data and an ephemeral `AUTH_JWT_SECRET`:

- `POST /api/v1/auth/register` -> `201 Created`
- `POST /api/v1/auth/login` (via `auth_get_login_credentials`) -> `200 OK`
- `GET /api/v1/auth/me` (with `X-Clinic-Id`) -> `200 OK`
- `POST /api/v1/auth/refresh` (via `auth_rotate_refresh_session`) -> `200 OK`
- `POST /api/v1/auth/forgot-password` (via `auth_create_password_reset_token`) -> `202 Accepted`
- `SELECT public.create_or_link_clinic_patient(...)` + `GET /api/v2/clinics/current/patients/{patient_id}` -> `200 OK`
- `POST /api/v1/auth/logout` -> `200 OK`

---

## 13. Remaining Risks, Limitations & Deferred Work

1. **Release 1 Cutover (`WP-03C.3`):** Release 1 routes (`/api/consultations/*`, `/api/speech/*`, `/api/synthesize`) remain in-memory and unauthenticated until `WP-03C.3`.
2. **Configuration & Email Delivery:** `AUTH_JWT_SECRET` in `.env` remains blank for local Demo Mode unless configured; `NullPasswordResetDelivery` remains a non-delivering stub.
3. **Custom GUC Threat Model:** Custom GUCs (`app.current_clinic_id`, `app.current_user_id`) protect against ORM filter omissions and pool leaks, not arbitrary SQL execution under `nidanflow_app`.

---

## 14. Scope Confirmation

**Explicit Confirmation:** WP-03C.3 (persistent clinical lifecycle cutover), patient application development, appointments, medication reminders, and notification services were **NOT** started.

**Final Verdict: `ACCEPTABLE`**
