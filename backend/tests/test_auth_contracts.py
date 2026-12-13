import uuid

import pytest
from pydantic import ValidationError

from schemas.auth import (
    AuthTokenResponse,
    ClinicMembershipSummary,
    ClinicRegisterRequest,
    CurrentIdentityResponse,
    ForgotPasswordRequest,
    LoginRequest,
    LogoutRequest,
    RefreshTokenRequest,
    ResetPasswordRequest,
    UserIdentitySummary,
)


def test_clinic_register_request_enforces_min_password_and_fields():
    valid = ClinicRegisterRequest(
        clinic_name="Koramangala Clinic",
        admin_name="Dr. Ananya Rao",
        email="admin@clinic.in",
        phone="+919800000000",
        password="StrongPassword123!",
        terms_accepted=True,
    )
    assert valid.clinic_name == "Koramangala Clinic"

    with pytest.raises(ValidationError):
        ClinicRegisterRequest(
            clinic_name="Koramangala Clinic",
            admin_name="Dr. Ananya Rao",
            email="admin@clinic.in",
            phone="+919800000000",
            password="short",
            terms_accepted=True,
        )


def test_auth_token_and_identity_contract_schemas():
    uid = uuid.uuid4()
    cid = uuid.uuid4()
    oid = uuid.uuid4()
    mid = uuid.uuid4()

    user = UserIdentitySummary(
        user_id=uid,
        email="doc@clinic.in",
        full_name="Dr. Rao",
        account_status="ACTIVE",
    )
    membership = ClinicMembershipSummary(
        membership_id=mid,
        organization_id=oid,
        clinic_id=cid,
        clinic_name="Koramangala Clinic",
        role="DOCTOR",
        status="ACTIVE",
    )
    token_resp = AuthTokenResponse(
        access_token="jwt.placeholder.contract",
        refresh_token="refresh_token_placeholder_value",
        expires_in=900,
        user=user,
        clinic_memberships=[membership],
    )
    assert token_resp.token_type == "Bearer"
    assert token_resp.expires_in == 900

    me = CurrentIdentityResponse(
        user=user,
        clinic_memberships=[membership],
        active_clinic_id=cid,
        active_role="DOCTOR",
        permissions=["CLINICAL_APPROVE", "PATIENT_READ"],
    )
    assert me.active_role == "DOCTOR"

    assert LoginRequest(email="doc@clinic.in", password="pw").remember_me is False
    assert RefreshTokenRequest(refresh_token="a" * 24).refresh_token
    assert LogoutRequest(revoke_all_sessions=True).revoke_all_sessions is True
    assert ForgotPasswordRequest(email="doc@clinic.in").email == "doc@clinic.in"
    assert ResetPasswordRequest(token="b" * 24, new_password="NewStrongPassword1!").token
