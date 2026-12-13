"""Provider-neutral authentication, RBAC, RLS, and background-job tenant context."""

from services.auth.base import (
    AuthenticatedIdentity,
    AuthenticationError,
    AuthorizationError,
    AuthVerifier,
    Permission,
    PortalAccessDeferredError,
    ProductActorRole,
    ROLE_PERMISSIONS,
    StaffRole,
    TenantContext,
)
from services.auth.context import require_doctor_approver, resolve_tenant_context
from services.auth.job_context import BackgroundJobContext, run_in_tenant_session
from services.auth.rls import (
    clear_rls_tenant_context,
    get_rls_tenant_context,
    set_rls_tenant_context,
)

__all__ = [
    "AuthenticatedIdentity",
    "AuthenticationError",
    "AuthorizationError",
    "AuthVerifier",
    "BackgroundJobContext",
    "Permission",
    "PortalAccessDeferredError",
    "ProductActorRole",
    "ROLE_PERMISSIONS",
    "StaffRole",
    "TenantContext",
    "clear_rls_tenant_context",
    "get_rls_tenant_context",
    "require_doctor_approver",
    "resolve_tenant_context",
    "run_in_tenant_session",
    "set_rls_tenant_context",
]
