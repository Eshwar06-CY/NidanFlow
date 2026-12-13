"""Authentication and clinic-portal API contract schemas (/api/v1/auth/*).

Contract-only Pydantic schemas aligned with `services.auth.base` (`StaffRole`,
`Permission`, `AuthenticatedIdentity`, `TenantContext`). No placeholder auth
endpoints or fabricated tokens are wired until production AuthVerifier is implemented.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional
import uuid

from pydantic import BaseModel, Field


class ClinicRegisterRequest(BaseModel):
    clinic_name: str = Field(..., min_length=2, max_length=160)
    admin_name: str = Field(..., min_length=2, max_length=120)
    email: str = Field(..., min_length=5, max_length=254)
    phone: str = Field(..., min_length=7, max_length=24)
    password: str = Field(..., min_length=12, max_length=128)
    terms_accepted: bool = Field(..., description="Explicit acceptance of terms and privacy notice.")


class ClinicRegisterResponse(BaseModel):
    user_id: uuid.UUID
    organization_id: uuid.UUID
    clinic_id: uuid.UUID
    email: str
    role: str = "CLINIC_ADMIN"
    verification_required: bool = True
    message: str


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=254)
    password: str = Field(..., min_length=1, max_length=128)
    remember_me: bool = False


class ClinicMembershipSummary(BaseModel):
    membership_id: uuid.UUID
    organization_id: uuid.UUID
    clinic_id: uuid.UUID
    clinic_name: str
    role: str
    status: str


class UserIdentitySummary(BaseModel):
    user_id: uuid.UUID
    email: str
    full_name: str
    account_status: str
    is_platform_admin: bool = False


class AuthTokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "Bearer"
    expires_in: int = Field(..., description="Access token lifetime in seconds (e.g. 900).")
    user: UserIdentitySummary
    clinic_memberships: list[ClinicMembershipSummary] = Field(default_factory=list)


class RefreshTokenRequest(BaseModel):
    refresh_token: str = Field(..., min_length=16)


class LogoutRequest(BaseModel):
    refresh_token: Optional[str] = None
    revoke_all_sessions: bool = False


class LogoutResponse(BaseModel):
    revoked: bool = True
    sessions_revoked: int = 1


class CurrentIdentityResponse(BaseModel):
    user: UserIdentitySummary
    clinic_memberships: list[ClinicMembershipSummary] = Field(default_factory=list)
    active_clinic_id: Optional[uuid.UUID] = None
    active_role: Optional[str] = None
    permissions: list[str] = Field(default_factory=list)


class ForgotPasswordRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=254)


class ForgotPasswordResponse(BaseModel):
    accepted: bool = True
    message: str = "If an account exists for that email, a recovery link has been sent."


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=16)
    new_password: str = Field(..., min_length=12, max_length=128)


class ResetPasswordResponse(BaseModel):
    reset: bool = True
    message: str = "Password updated. All active sessions have been revoked."


class AuthErrorDetail(BaseModel):
    detail: str
    error_code: str
    request_reference: Optional[str] = None
