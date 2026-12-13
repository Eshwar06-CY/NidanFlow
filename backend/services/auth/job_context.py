"""Background-job tenant context propagation."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional, TypeVar
import uuid

from sqlalchemy.orm import Session, sessionmaker

from services.auth.rls import clear_rls_tenant_context, set_rls_tenant_context

T = TypeVar("T")


@dataclass(frozen=True)
class BackgroundJobContext:
    """Explicit tenant context carried by asynchronous/background workers."""

    clinic_id: uuid.UUID
    actor_user_id: Optional[uuid.UUID] = None
    correlation_id: str = ""


def run_in_tenant_session(
    session_factory: sessionmaker[Session],
    job_context: BackgroundJobContext,
    fn: Callable[[Session, BackgroundJobContext], T],
) -> T:
    """
    Execute `fn(session, job_context)` inside a transaction bound to `job_context.clinic_id`
    via PostgreSQL transaction-local RLS context.
    """
    if not isinstance(job_context.clinic_id, uuid.UUID):
        raise ValueError("BackgroundJobContext.clinic_id must be a valid UUID.")

    session = session_factory()
    try:
        set_rls_tenant_context(session, job_context.clinic_id)
        result = fn(session, job_context)
        session.commit()
        return result
    except Exception:
        session.rollback()
        raise
    finally:
        try:
            clear_rls_tenant_context(session)
        except Exception:
            pass
        session.close()
