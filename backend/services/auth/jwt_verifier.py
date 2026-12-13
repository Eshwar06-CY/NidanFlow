"""Concrete LocalJWTAuthVerifier and token utilities."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import secrets
from typing import Optional
import uuid

import jwt
from jwt import InvalidTokenError

from config import settings
from services.auth.base import AuthenticatedIdentity, AuthenticationError, AuthVerifier

_MIN_JWT_SECRET_LENGTH = 32


def generate_opaque_token() -> str:
    """Generate a cryptographically secure URL-safe opaque token (256-bit entropy)."""
    return secrets.token_urlsafe(32)


def hash_opaque_token(raw_token: str) -> str:
    """Return the SHA-256 hex digest of an opaque token for at-rest storage."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _require_signing_secret(secret: Optional[str] = None) -> str:
    raw = (secret if secret is not None else settings.AUTH_JWT_SECRET).strip()
    if not raw or len(raw) < _MIN_JWT_SECRET_LENGTH:
        raise AuthenticationError(
            "Authentication signing secret is not configured or does not meet minimum length."
        )
    return raw


def issue_access_token(
    *,
    user_id: uuid.UUID,
    email: str,
    session_id: uuid.UUID,
    secret: Optional[str] = None,
    ttl_seconds: Optional[int] = None,
) -> str:
    """Issue a short-lived signed JWT access token (15 minutes by default)."""
    signing_key = _require_signing_secret(secret)
    ttl = ttl_seconds if ttl_seconds is not None else settings.AUTH_ACCESS_TOKEN_TTL_SECONDS
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "email": email.strip().lower(),
        "sid": str(session_id),
        "typ": "access",
        "jti": str(uuid.uuid4()),
        "iss": settings.AUTH_JWT_ISSUER,
        "aud": settings.AUTH_JWT_AUDIENCE,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl)).timestamp()),
    }
    return jwt.encode(payload, signing_key, algorithm=settings.AUTH_JWT_ALGORITHM)


class LocalJWTAuthVerifier(AuthVerifier):
    """JWT-based AuthVerifier validating signature, expiry, issuer, audience, and session claim."""

    def __init__(
        self,
        secret: Optional[str] = None,
        algorithm: Optional[str] = None,
        issuer: Optional[str] = None,
        audience: Optional[str] = None,
    ) -> None:
        self._secret = secret
        self._algorithm = algorithm or settings.AUTH_JWT_ALGORITHM
        self._issuer = issuer or settings.AUTH_JWT_ISSUER
        self._audience = audience or settings.AUTH_JWT_AUDIENCE

    def decode_claims(self, token: str) -> dict:
        signing_key = _require_signing_secret(self._secret)
        try:
            claims = jwt.decode(
                token,
                signing_key,
                algorithms=[self._algorithm],
                issuer=self._issuer,
                audience=self._audience,
                options={"require": ["sub", "email", "sid", "exp", "iat", "iss", "aud"]},
            )
        except InvalidTokenError as exc:
            raise AuthenticationError("Invalid or expired access token.") from exc

        if claims.get("typ") == "patient_access" or (
            "typ" in claims and claims.get("typ") != "access"
        ):
            raise AuthenticationError("Patient or unsupported token type rejected on staff endpoint.")

        try:
            uuid.UUID(str(claims["sub"]))
            uuid.UUID(str(claims["sid"]))
        except (ValueError, KeyError) as exc:
            raise AuthenticationError("Malformed identity or session claim in token.") from exc

        return claims

    def verify_token(self, token: str) -> AuthenticatedIdentity:
        claims = self.decode_claims(token)
        return AuthenticatedIdentity(
            subject=str(claims["sub"]),
            email=str(claims["email"]).strip().lower(),
            provider="local_jwt",
        )
