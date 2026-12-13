"""Transaction-local PostgreSQL Row-Level Security (RLS) context helpers."""
from __future__ import annotations

from typing import Optional
import uuid

from sqlalchemy import text
from sqlalchemy.orm import Session


def set_rls_tenant_context(session: Session, clinic_id: uuid.UUID) -> None:
    """Bind `app.current_clinic_id` for the current PostgreSQL transaction only (`is_local=true`)."""
    session.execute(
        text("SELECT set_config('app.current_clinic_id', :clinic_id, true)"),
        {"clinic_id": str(clinic_id)},
    )


def clear_rls_tenant_context(session: Session) -> None:
    """Clear `app.current_clinic_id` for the current PostgreSQL transaction."""
    session.execute(text("SELECT set_config('app.current_clinic_id', '', true)"))


def get_rls_tenant_context(session: Session) -> Optional[str]:
    """Return the active transaction-local `app.current_clinic_id` value, or None if unset."""
    value = session.execute(
        text("SELECT NULLIF(current_setting('app.current_clinic_id', true), '')")
    ).scalar_one_or_none()
    return str(value) if value is not None else None


def set_rls_user_context(session: Session, user_id: uuid.UUID) -> None:
    """Bind `app.current_user_id` for the current PostgreSQL transaction only (`is_local=true`)."""
    session.execute(
        text("SELECT set_config('app.current_user_id', :user_id, true)"),
        {"user_id": str(user_id)},
    )


def clear_rls_user_context(session: Session) -> None:
    """Clear `app.current_user_id` for the current PostgreSQL transaction."""
    session.execute(text("SELECT set_config('app.current_user_id', '', true)"))


def get_rls_user_context(session: Session) -> Optional[str]:
    """Return the active transaction-local `app.current_user_id` value, or None if unset."""
    value = session.execute(
        text("SELECT NULLIF(current_setting('app.current_user_id', true), '')")
    ).scalar_one_or_none()
    return str(value) if value is not None else None


def set_rls_patient_context(session: Session, patient_id: uuid.UUID) -> None:
    """Bind `app.current_patient_id` for the current PostgreSQL transaction only (`is_local=true`)."""
    session.execute(
        text("SELECT set_config('app.current_patient_id', :patient_id, true)"),
        {"patient_id": str(patient_id)},
    )


def clear_rls_patient_context(session: Session) -> None:
    """Clear `app.current_patient_id` for the current PostgreSQL transaction."""
    session.execute(text("SELECT set_config('app.current_patient_id', '', true)"))


def get_rls_patient_context(session: Session) -> Optional[str]:
    """Return the active transaction-local `app.current_patient_id` value, or None if unset."""
    value = session.execute(
        text("SELECT NULLIF(current_setting('app.current_patient_id', true), '')")
    ).scalar_one_or_none()
    return str(value) if value is not None else None
