"""Authentication & session management endpoints (/api/v1/auth/*)."""
from __future__ import annotations

from typing import Optional
import uuid

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Request, Response
from sqlalchemy.orm import Session

from config import settings
from db.session import get_db_session
from schemas.auth import (
    AuthTokenResponse,
    ClinicRegisterRequest,
    ClinicRegisterResponse,
    CurrentIdentityResponse,
    ForgotPasswordRequest,
    ForgotPasswordResponse,
    LoginRequest,
    LogoutRequest,
    LogoutResponse,
    RefreshTokenRequest,
    ResetPasswordRequest,
    ResetPasswordResponse,
)
from services.auth.base import AuthenticatedIdentity, AuthenticationError, AuthVerifier
from services.auth.dependencies import get_auth_verifier, get_authenticated_identity
from services.auth.jwt_verifier import LocalJWTAuthVerifier
from services.auth.session_service import (
    complete_password_reset,
    get_current_identity_details,
    initiate_password_reset,
    login_with_password,
    logout_sessions,
    register_clinic_admin,
    rotate_refresh_session,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

REFRESH_COOKIE_NAME = "nf_refresh_token"
REFRESH_COOKIE_PATH = "/api/v1/auth"


def _set_refresh_cookie(response: Response, raw_refresh: str, max_age: int) -> None:
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=raw_refresh,
        max_age=max_age,
        httponly=True,
        secure=settings.AUTH_COOKIE_SECURE,
        samesite=settings.AUTH_COOKIE_SAMESITE,
        path=REFRESH_COOKIE_PATH,
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.AUTH_COOKIE_SECURE,
        samesite=settings.AUTH_COOKIE_SAMESITE,
    )


@router.post("/register", response_model=ClinicRegisterResponse, status_code=201)
def register(
    payload: ClinicRegisterRequest,
    x_request_id: Optional[str] = Header(default="", alias="X-Request-Id"),
    session: Session = Depends(get_db_session),
) -> ClinicRegisterResponse:
    return register_clinic_admin(
        session,
        payload,
        request_reference=(x_request_id or "").strip(),
    )


@router.post("/login", response_model=AuthTokenResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    x_request_id: Optional[str] = Header(default="", alias="X-Request-Id"),
    session: Session = Depends(get_db_session),
) -> AuthTokenResponse:
    token_resp, raw_refresh, ttl = login_with_password(
        session,
        email=payload.email,
        password=payload.password,
        remember_me=payload.remember_me,
        user_agent=request.headers.get("user-agent", ""),
        ip_address=request.client.host if request.client else "",
        request_reference=(x_request_id or "").strip(),
    )
    _set_refresh_cookie(response, raw_refresh, ttl)
    return token_resp


@router.post("/refresh", response_model=AuthTokenResponse)
def refresh(
    request: Request,
    response: Response,
    payload: Optional[RefreshTokenRequest] = None,
    nf_refresh_token: Optional[str] = Cookie(default=None),
    x_requested_with: Optional[str] = Header(default=None, alias="X-Requested-With"),
    x_request_id: Optional[str] = Header(default="", alias="X-Request-Id"),
    session: Session = Depends(get_db_session),
) -> AuthTokenResponse:
    # CSRF defense for cookie-authenticated refresh: require custom X-Requested-With header
    using_cookie = payload is None and bool(nf_refresh_token)
    if using_cookie and (x_requested_with or "").strip() != "XMLHttpRequest":
        raise HTTPException(
            status_code=403,
            detail="Missing CSRF protection header for cookie-based refresh.",
        )

    raw_token = payload.refresh_token if payload is not None else (nf_refresh_token or "")
    if not raw_token:
        raise AuthenticationError("Refresh token is required.")

    token_resp, new_refresh, ttl = rotate_refresh_session(
        session,
        raw_refresh_token=raw_token,
        user_agent=request.headers.get("user-agent", ""),
        ip_address=request.client.host if request.client else "",
        request_reference=(x_request_id or "").strip(),
    )
    _set_refresh_cookie(response, new_refresh, ttl)
    return token_resp


@router.post("/logout", response_model=LogoutResponse)
def logout(
    response: Response,
    payload: Optional[LogoutRequest] = None,
    authorization: Optional[str] = Header(default=None),
    nf_refresh_token: Optional[str] = Cookie(default=None),
    x_request_id: Optional[str] = Header(default="", alias="X-Request-Id"),
    identity: AuthenticatedIdentity = Depends(get_authenticated_identity),
    verifier: AuthVerifier = Depends(get_auth_verifier),
    session: Session = Depends(get_db_session),
) -> LogoutResponse:
    session_id: Optional[uuid.UUID] = None
    if isinstance(verifier, LocalJWTAuthVerifier) and authorization:
        claims = verifier.decode_claims(authorization[7:].strip())
        session_id = uuid.UUID(str(claims["sid"]))

    count = logout_sessions(
        session,
        user_id=uuid.UUID(identity.subject),
        session_id=session_id,
        raw_refresh_token=(payload.refresh_token if payload else None) or nf_refresh_token,
        revoke_all=bool(payload.revoke_all_sessions) if payload else False,
        request_reference=(x_request_id or "").strip(),
    )
    _clear_refresh_cookie(response)
    return LogoutResponse(revoked=True, sessions_revoked=count)


@router.get("/me", response_model=CurrentIdentityResponse)
def me(
    x_clinic_id: Optional[str] = Header(default=None, alias="X-Clinic-Id"),
    x_request_id: Optional[str] = Header(default="", alias="X-Request-Id"),
    identity: AuthenticatedIdentity = Depends(get_authenticated_identity),
    session: Session = Depends(get_db_session),
) -> CurrentIdentityResponse:
    clinic_uuid: Optional[uuid.UUID] = None
    if x_clinic_id and x_clinic_id.strip():
        try:
            clinic_uuid = uuid.UUID(x_clinic_id.strip())
        except ValueError as exc:
            raise AuthenticationError("X-Clinic-Id must be a valid UUID.") from exc

    return get_current_identity_details(
        session,
        identity=identity,
        requested_clinic_id=clinic_uuid,
        request_reference=(x_request_id or "").strip(),
    )


@router.post("/forgot-password", response_model=ForgotPasswordResponse, status_code=202)
def forgot_password(
    payload: ForgotPasswordRequest,
    x_request_id: Optional[str] = Header(default="", alias="X-Request-Id"),
    session: Session = Depends(get_db_session),
) -> ForgotPasswordResponse:
    initiate_password_reset(
        session,
        email=payload.email,
        request_reference=(x_request_id or "").strip(),
    )
    return ForgotPasswordResponse()


@router.post("/reset-password", response_model=ResetPasswordResponse)
def reset_password(
    payload: ResetPasswordRequest,
    x_request_id: Optional[str] = Header(default="", alias="X-Request-Id"),
    session: Session = Depends(get_db_session),
) -> ResetPasswordResponse:
    complete_password_reset(
        session,
        raw_token=payload.token,
        new_password=payload.new_password,
        request_reference=(x_request_id or "").strip(),
    )
    return ResetPasswordResponse()
