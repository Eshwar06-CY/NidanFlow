"""Provider-neutral identity, RBAC, and tenant context definitions."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
import uuid

from fastapi import HTTPException


class StaffRole(str, Enum):
    """Clinic and organization staff roles enforced by backend RBAC."""

    ORGANIZATION_ADMIN = "ORGANIZATION_ADMIN"
    CLINIC_ADMIN = "CLINIC_ADMIN"
    DOCTOR = "DOCTOR"
    CLINICAL_STAFF = "CLINICAL_STAFF"
    RECEPTIONIST = "RECEPTIONIST"
    READ_ONLY_AUDITOR = "READ_ONLY_AUDITOR"


class ProductActorRole(str, Enum):
    """Product actors whose portal authentication and permissions are deferred beyond Release 2."""

    PATIENT = "PATIENT"
    AUTHORIZED_CAREGIVER = "AUTHORIZED_CAREGIVER"


class Permission(str, Enum):
    PATIENT_READ = "PATIENT_READ"
    PATIENT_WRITE = "PATIENT_WRITE"
    CONSULTATION_READ = "CONSULTATION_READ"
    CONSULTATION_WRITE = "CONSULTATION_WRITE"
    CLINICAL_NOTE_READ = "CLINICAL_NOTE_READ"
    CLINICAL_NOTE_WRITE = "CLINICAL_NOTE_WRITE"
    CLINICAL_APPROVE = "CLINICAL_APPROVE"
    CLINICAL_CORRECTION_CONFIRM = "CLINICAL_CORRECTION_CONFIRM"
    AUDIT_READ = "AUDIT_READ"
    CLINIC_ADMINISTER = "CLINIC_ADMINISTER"
    ORG_ADMINISTER = "ORG_ADMINISTER"


_CLINIC_ADMIN_PERMISSIONS: frozenset[Permission] = frozenset({
    Permission.CLINIC_ADMINISTER,
    Permission.PATIENT_READ,
    Permission.PATIENT_WRITE,
    Permission.CONSULTATION_READ,
    Permission.CONSULTATION_WRITE,
    Permission.AUDIT_READ,
})

_DOCTOR_CLINICAL_PERMISSIONS: frozenset[Permission] = frozenset({
    Permission.PATIENT_READ,
    Permission.PATIENT_WRITE,
    Permission.CONSULTATION_READ,
    Permission.CONSULTATION_WRITE,
    Permission.CLINICAL_NOTE_READ,
    Permission.CLINICAL_NOTE_WRITE,
    Permission.CLINICAL_APPROVE,
    Permission.CLINICAL_CORRECTION_CONFIRM,
})

ROLE_PERMISSIONS: dict[StaffRole, frozenset[Permission]] = {
    StaffRole.ORGANIZATION_ADMIN: frozenset({
        Permission.ORG_ADMINISTER,
        Permission.CLINIC_ADMINISTER,
        Permission.AUDIT_READ,
    }),
    StaffRole.CLINIC_ADMIN: _CLINIC_ADMIN_PERMISSIONS,
    # DOCTOR centrally inherits all CLINIC_ADMIN permissions plus all clinical permissions.
    StaffRole.DOCTOR: _CLINIC_ADMIN_PERMISSIONS | _DOCTOR_CLINICAL_PERMISSIONS,
    StaffRole.CLINICAL_STAFF: frozenset({
        Permission.PATIENT_READ,
        Permission.CONSULTATION_READ,
        Permission.CLINICAL_NOTE_READ,
        Permission.CLINICAL_NOTE_WRITE,
    }),
    StaffRole.RECEPTIONIST: frozenset({
        Permission.PATIENT_READ,
        Permission.PATIENT_WRITE,
        Permission.CONSULTATION_WRITE,
    }),
    StaffRole.READ_ONLY_AUDITOR: frozenset({
        Permission.CONSULTATION_READ,
        Permission.CLINICAL_NOTE_READ,
        Permission.AUDIT_READ,
    }),
}


class AuthenticationError(HTTPException):
    def __init__(self, detail: str = "Authentication required.") -> None:
        super().__init__(status_code=401, detail=detail)


class AuthorizationError(HTTPException):
    def __init__(self, detail: str = "Insufficient permissions for this clinic resource.") -> None:
        super().__init__(status_code=403, detail=detail)


class PortalAccessDeferredError(AuthorizationError):
    def __init__(self) -> None:
        super().__init__(
            detail="Patient and caregiver portal authentication is deferred and not permitted on clinic staff endpoints."
        )


@dataclass(frozen=True)
class AuthenticatedIdentity:
    """Verified caller identity returned by a pluggable AuthVerifier."""

    subject: str
    email: str
    provider: str


class AuthVerifier(ABC):
    """Provider-neutral authentication interface (no hardcoded IdP or secrets)."""

    @abstractmethod
    def verify_token(self, token: str) -> AuthenticatedIdentity:
        """Verify a bearer token and return an AuthenticatedIdentity, or raise AuthenticationError."""


@dataclass(frozen=True)
class TenantContext:
    """Server-derived tenant and RBAC context bound to an authenticated clinic membership."""

    user_id: uuid.UUID
    organization_id: uuid.UUID
    clinic_id: uuid.UUID
    role: StaffRole
    membership_id: uuid.UUID
    request_reference: str = ""

    def has_permission(self, permission: Permission) -> bool:
        return permission in ROLE_PERMISSIONS.get(self.role, frozenset())

    def require_permission(self, permission: Permission) -> None:
        if not self.has_permission(permission):
            raise AuthorizationError(
                f"Role '{self.role.value}' lacks required permission '{permission.value}'."
            )
