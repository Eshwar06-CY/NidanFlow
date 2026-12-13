"""Server-derived clinic context resolution and RBAC enforcement."""
from __future__ import annotations

import uuid

import json

from sqlalchemy import select, text
from sqlalchemy.orm import Session, load_only

from db.models import AuditEvent, Clinic, ClinicMembership, User
from services.auth.base import (
    AuthenticatedIdentity,
    AuthenticationError,
    AuthorizationError,
    Permission,
    PortalAccessDeferredError,
    ProductActorRole,
    StaffRole,
    TenantContext,
)
from services.auth.rls import set_rls_tenant_context, set_rls_user_context


def resolve_tenant_context(
    session: Session,
    identity: AuthenticatedIdentity,
    requested_clinic_id: uuid.UUID,
    request_reference: str = "",
) -> TenantContext:
    """
    Resolve an authenticated user's active membership for `requested_clinic_id`.

    Never trusts client-supplied roles or clinic ownership claims without verifying
    an active User and active ClinicMembership in PostgreSQL, then binds the
    transaction-local PostgreSQL RLS context to the verified clinic_id.
    """
    normalized_email = identity.email.strip().lower()
    user = session.execute(
        select(User)
        .options(load_only(User.id, User.email, User.account_status))
        .where(
            User.email == normalized_email,
            User.account_status == "ACTIVE",
        )
    ).scalar_one_or_none()

    if user is None:
        raise AuthenticationError("Authenticated user account is missing or inactive.")

    if session.bind is not None and session.bind.dialect.name == "postgresql":
        set_rls_user_context(session, user.id)

    row = session.execute(
        select(ClinicMembership, Clinic)
        .join(Clinic, Clinic.id == ClinicMembership.clinic_id)
        .where(
            ClinicMembership.user_id == user.id,
            ClinicMembership.clinic_id == requested_clinic_id,
            ClinicMembership.status == "ACTIVE",
            Clinic.status == "ACTIVE",
        )
    ).first()

    if row is None:
        if session.bind is not None and session.bind.dialect.name == "postgresql":
            session.execute(
                text(
                    "SELECT public.write_global_audit_event("
                    ":action, :entity_type, :entity_id, :actor_user_id, :outcome, :req_ref, CAST(:meta AS jsonb))"
                ),
                {
                    "action": "TENANT_ACCESS_DENIED",
                    "entity_type": "clinic",
                    "entity_id": str(requested_clinic_id),
                    "actor_user_id": str(user.id),
                    "outcome": "DENIED",
                    "req_ref": request_reference or None,
                    "meta": json.dumps({"reason": "no_active_clinic_membership"}),
                },
            )
        else:
            session.add(
                AuditEvent(
                    clinic_id=None,
                    actor_user_id=user.id,
                    action="TENANT_ACCESS_DENIED",
                    entity_type="clinic",
                    entity_id=str(requested_clinic_id),
                    request_reference=request_reference or None,
                    outcome="DENIED",
                    metadata_json={"reason": "no_active_clinic_membership"},
                )
            )
        session.commit()
        raise AuthorizationError("User does not hold an active membership for this clinic.")

    membership, clinic = row

    if membership.role in {r.value for r in ProductActorRole}:
        raise PortalAccessDeferredError()

    try:
        staff_role = StaffRole(membership.role)
    except ValueError as exc:
        raise AuthorizationError(f"Unsupported clinic membership role: {membership.role}") from exc

    set_rls_tenant_context(session, clinic.id)

    return TenantContext(
        user_id=user.id,
        organization_id=clinic.organization_id,
        clinic_id=clinic.id,
        role=staff_role,
        membership_id=membership.id,
        request_reference=request_reference,
    )


def require_doctor_approver(context: TenantContext) -> None:
    """Enforce server-derived DOCTOR role and CLINICAL_APPROVE permission."""
    if context.role != StaffRole.DOCTOR:
        raise AuthorizationError(
            "Only an authenticated DOCTOR in this clinic may approve clinical documentation."
        )
    context.require_permission(Permission.CLINICAL_APPROVE)
