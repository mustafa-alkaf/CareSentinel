"""Shared helpers for clinical routes: error translation and access checks."""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.security import Principal, Role
from app.models.identity import PatientProfile, User
from app.services import clinical
from app.services.clinical_access import ClinicalAccessDenied, require_clinical_access

# Sent with 403 responses when the user may "break the glass" for this record.
EMERGENCY_ACCESS_HEADER = "X-Emergency-Access"


@contextmanager
def clinical_errors(db: Session) -> Iterator[None]:
    """Turn refusals from the clinical services into HTTP errors.

    A refusal can come after a service has already changed an object, so the session is
    rolled back first: nothing half-applied may be flushed or committed later.
    """
    try:
        yield
    except (ClinicalAccessDenied, clinical.ClinicalNotFoundError, clinical.ClinicalError, PermissionError) as exc:
        db.rollback()
        raise _http_error(exc) from exc


def _http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, ClinicalAccessDenied):
        headers = {EMERGENCY_ACCESS_HEADER: "available"} if exc.can_request_emergency else None
        return HTTPException(status.HTTP_403_FORBIDDEN, str(exc), headers=headers)
    if isinstance(exc, clinical.ClinicalNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(exc))
    if isinstance(exc, clinical.ClinicalError):
        return HTTPException(status.HTTP_409_CONFLICT, str(exc))
    return HTTPException(status.HTTP_403_FORBIDDEN, str(exc))


def load_patient(db: Session, patient_id: uuid.UUID) -> PatientProfile:
    patient = db.get(PatientProfile, patient_id)
    if patient is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient not found")
    return patient


def clinical_patient(
    db: Session, principal: Principal, user_id: uuid.UUID, patient_id: uuid.UUID, *, doctor_only: bool = False
) -> PatientProfile:
    """The patient, after checking the caller may work on their clinical record."""
    patient = load_patient(db, patient_id)
    if doctor_only and not principal.has_any_role(Role.DOCTOR):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only doctors can do this")
    with clinical_errors(db):
        require_clinical_access(db, principal, user_id, patient.id)
    return patient


def current_user(db: Session, user_id: uuid.UUID) -> User:
    user = db.get(User, user_id)
    if user is None:  # provisioned on every authenticated request, so this means a race with deletion
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Unknown user")
    return user
