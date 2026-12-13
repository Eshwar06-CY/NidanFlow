# NidanFlow Authentication & Clinic Portal API Contract (`/api/v1/auth`)

**Status:** Contract Prepared (Backend implementation deferred to WP-03B; `get_auth_verifier()` remains fail-closed with HTTP 401 until wired).  
**Aligned With:** `backend/services/auth/base.py` (`StaffRole`, `Permission`, `AuthVerifier`, `TenantContext`), `backend/services/auth/context.py`, `backend/schemas/auth.py`, `backend/db/models.py`.

---

## 1. Conventions & Headers

- **Base Namespace:** `/api/v1/auth`
- **Authorization Header:** `Authorization: Bearer <access_token>`
- **Tenant Selection Header (for clinic-scoped endpoints):** `X-Clinic-Id: <clinic_uuid>`
- **Tracing Header (optional):** `X-Request-Id: <uuid>`
- **Password Policy:** Minimum 12 characters, hashed with **Argon2id** (`argon2-cffi`). Never stored or transmitted in plaintext; never stored in `localStorage` or `sessionStorage`.

---

## 2. Endpoints

### `POST /api/v1/auth/register` — Clinic Administrator Registration
- **Auth:** Public (rate-limited).
- **Request (`ClinicRegisterRequest`):** `clinic_name`, `admin_name`, `email`, `phone`, `password`, `terms_accepted` (must be `true`).
- **Response (`201 Created`, `ClinicRegisterResponse`):** `user_id`, `organization_id`, `clinic_id`, `email`, `role: "CLINIC_ADMIN"`, `verification_required: true`, `message`.
- **DB Transaction:** Creates `User` (`ACTIVE` or pending verification), `Organization`, `Clinic`, `OrganizationMembership(ORGANIZATION_ADMIN)`, `ClinicMembership(CLINIC_ADMIN)`, and `AuditEvent(CLINIC_REGISTERED)`.
- **Errors:** `400` (`terms_accepted=false`), `409` (`email_already_registered`), `422` (validation), `429` (rate limit).

### `POST /api/v1/auth/login` — User Sign-In
- **Auth:** Public (rate-limited).
- **Request (`LoginRequest`):** `email`, `password`, `remember_me` (`false` = 24h refresh TTL, `true` = 30d refresh TTL).
- **Response (`200 OK`, `AuthTokenResponse`):** `access_token` (JWT, 900s TTL), `refresh_token` (opaque, SHA-256 hashed in `user_sessions`), `token_type: "Bearer"`, `expires_in: 900`, `user`, `clinic_memberships`.
- **Errors:** `401` (`invalid_credentials` or inactive account; audits `AUTH_LOGIN_FAILED`), `429` (rate limit).

### `POST /api/v1/auth/refresh` — Access & Refresh Token Rotation
- **Auth:** Public (requires valid `refresh_token`).
- **Request (`RefreshTokenRequest`):** `refresh_token`.
- **Response (`200 OK`, `AuthTokenResponse`):** Rotated `access_token` + new `refresh_token`.
- **Reuse Detection:** Presenting an already-rotated or revoked refresh token revokes the entire `family_id` in `user_sessions`, logs `AUTH_REFRESH_REUSE_DETECTED`, and returns `401`.

### `POST /api/v1/auth/logout` — Session Revocation
- **Auth:** `Bearer <access_token>` (`get_authenticated_identity`).
- **Request (`LogoutRequest`):** `refresh_token` (optional), `revoke_all_sessions` (`bool`).
- **Response (`200 OK`, `LogoutResponse`):** `revoked: true`, `sessions_revoked`.
- **Errors:** `401` (`missing_or_invalid_token`).

### `GET /api/v1/auth/me` — Current Identity & Active Clinic Permissions
- **Auth:** `Bearer <access_token>`; optional `X-Clinic-Id` header.
- **Response (`200 OK`, `CurrentIdentityResponse`):** `user`, `clinic_memberships`, `active_clinic_id`, `active_role`, `permissions` (derived from `ROLE_PERMISSIONS[StaffRole]`).
- **Tenant Check:** If `X-Clinic-Id` is provided, runs `resolve_tenant_context` (sets `app.current_clinic_id` RLS); returns `403` if user lacks active `ClinicMembership`.

### `POST /api/v1/auth/forgot-password` — Initiate Password Recovery
- **Auth:** Public (rate-limited, anti-enumeration).
- **Request (`ForgotPasswordRequest`):** `email`.
- **Response (`202 Accepted`, `ForgotPasswordResponse`):** Generic confirmation message regardless of account existence.

### `POST /api/v1/auth/reset-password` — Complete Password Recovery
- **Auth:** Public (single-use recovery token, 15-min TTL, SHA-256 hashed).
- **Request (`ResetPasswordRequest`):** `token`, `new_password`.
- **Response (`200 OK`, `ResetPasswordResponse`):** Updates `password_hash`, revokes all active `user_sessions`, audits `AUTH_PASSWORD_RESET_COMPLETED`.
- **Errors:** `400` (`invalid_or_expired_reset_token`).

---

## 3. Token Lifecycle, RBAC & Error Format

- **Access Token Expiry:** 15 minutes (`900s`). Expired or tampered tokens return `401 Unauthorized` via `AuthVerifier.verify_token`.
- **RBAC Enforcement:** Every protected clinic endpoint depends on `get_tenant_context` (`services/auth/dependencies.py`), which verifies `User`, active `ClinicMembership`, active `Clinic`, rejects `ProductActorRole` (`PortalAccessDeferredError`, `403`), sets transaction-local PostgreSQL RLS (`app.current_clinic_id`), and checks `Permission` via `TenantContext.require_permission(...)`.
- **Standard Error Format (`AuthErrorDetail`):**
  ```json
  {
    "detail": "User does not hold an active membership for this clinic.",
    "error_code": "TENANT_ACCESS_DENIED",
    "request_reference": "req-123"
  }
  ```
