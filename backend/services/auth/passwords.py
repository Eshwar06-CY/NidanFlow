"""Argon2id password hashing and constant-time verification."""
from __future__ import annotations

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_MIN_PASSWORD_LENGTH = 12
_MAX_PASSWORD_LENGTH = 128

_hasher = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=2,
    hash_len=32,
    salt_len=16,
    type=Type.ID,
)


def validate_password_policy(password: str) -> None:
    """Enforce password length policy without logging or returning the password."""
    if not isinstance(password, str) or len(password) < _MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {_MIN_PASSWORD_LENGTH} characters long.")
    if len(password) > _MAX_PASSWORD_LENGTH:
        raise ValueError(f"Password must not exceed {_MAX_PASSWORD_LENGTH} characters.")


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    validate_password_policy(password)
    return _hasher.hash(password)


def verify_password(password: str, stored_hash: str | None) -> bool:
    """Verify a password against an Argon2id hash; returns False on any mismatch or malformed hash."""
    if not password or not stored_hash or not isinstance(stored_hash, str):
        return False
    if not stored_hash.startswith("$argon2id$"):
        return False
    try:
        return bool(_hasher.verify(stored_hash, password))
    except (VerifyMismatchError, InvalidHashError, VerificationError, ValueError):
        return False
