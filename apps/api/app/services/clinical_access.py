"""Who may see and write a patient's clinical record.

Demographics and appointments are visible to all clinic staff, but the clinical record (visits,
vitals, notes, diagnoses, allergies) is limited to clinicians who are caring for the patient:

- a doctor who has (or had) an appointment or a visit with the patient;
- a nurse while the patient has an appointment at the clinic today.

Any other doctor or nurse can "break the glass": state a reason and get access for a few hours.
Every grant is stored and listed for the clinic administrator. Receptionists, administrators and
analysts never see clinical records. Patients see their own record through separate endpoints.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.core.security import Principal, Role
from app.core.time import utc_now
from app.models.clinic import Appointment, AppointmentStatus, Practitioner
from app.models.clinical import EmergencyAccessGrant, Encounter
from app.services.directory import practitioner_for_user
from app.services.scheduling import local_date, local_day_bounds

CLINICAL_ROLES = (Role.DOCTOR, Role.NURSE)
EMERGENCY_ACCESS_HOURS = 4


class AccessBasis(StrEnum):
    TREATING = "treating"
    EMERGENCY = "emergency"


class ClinicalAccessDenied(PermissionError):
    def __init__(self, message: str, *, can_request_emergency: bool) -> None:
        super().__init__(message)
        self.can_request_emergency = can_request_emergency


@dataclass(frozen=True)
class AccessDecision:
    basis: AccessBasis | None
    can_request_emergency: bool
    emergency_expires_at: datetime | None = None


def _doctor_relationship(db: Session, practitioner: Practitioner, patient_id: uuid.UUID) -> bool:
    appointment = exists().where(
        Appointment.patient_id == patient_id,
        Appointment.practitioner_id == practitioner.id,
        Appointment.status != AppointmentStatus.CANCELLED,
    )
    visit = exists().where(Encounter.patient_id == patient_id, Encounter.practitioner_id == practitioner.id)
    return bool(db.scalar(select(appointment | visit)))


def _nurse_relationship(db: Session, patient_id: uuid.UUID, now: datetime) -> bool:
    start, end = local_day_bounds(local_date(now))
    today = exists().where(
        Appointment.patient_id == patient_id,
        Appointment.status != AppointmentStatus.CANCELLED,
        Appointment.start_at >= start,
        Appointment.start_at < end,
    )
    return bool(db.scalar(select(today)))


def active_grant(db: Session, user_id: uuid.UUID, patient_id: uuid.UUID, now: datetime) -> EmergencyAccessGrant | None:
    return db.scalars(
        select(EmergencyAccessGrant)
        .where(
            EmergencyAccessGrant.user_id == user_id,
            EmergencyAccessGrant.patient_id == patient_id,
            EmergencyAccessGrant.expires_at > now,
        )
        .order_by(EmergencyAccessGrant.expires_at.desc())
    ).first()


def decide(
    db: Session, principal: Principal, user_id: uuid.UUID, patient_id: uuid.UUID, now: datetime | None = None
) -> AccessDecision:
    now = now or utc_now()
    if not principal.has_any_role(*CLINICAL_ROLES):
        return AccessDecision(None, can_request_emergency=False)
    practitioner = practitioner_for_user(db, user_id)
    if practitioner is not None and practitioner.is_active:
        if principal.has_any_role(Role.DOCTOR) and _doctor_relationship(db, practitioner, patient_id):
            return AccessDecision(AccessBasis.TREATING, can_request_emergency=False)
        if principal.has_any_role(Role.NURSE) and _nurse_relationship(db, patient_id, now):
            return AccessDecision(AccessBasis.TREATING, can_request_emergency=False)
    grant = active_grant(db, user_id, patient_id, now)
    if grant is not None:
        return AccessDecision(AccessBasis.EMERGENCY, can_request_emergency=False, emergency_expires_at=grant.expires_at)
    return AccessDecision(None, can_request_emergency=True)


def require_clinical_access(
    db: Session, principal: Principal, user_id: uuid.UUID, patient_id: uuid.UUID, now: datetime | None = None
) -> AccessBasis:
    decision = decide(db, principal, user_id, patient_id, now)
    if decision.basis is None:
        if decision.can_request_emergency:
            raise ClinicalAccessDenied(
                "You are not caring for this patient. Request emergency access to open their record.",
                can_request_emergency=True,
            )
        raise ClinicalAccessDenied("Your role does not give access to clinical records", can_request_emergency=False)
    return decision.basis


def grant_emergency_access(
    db: Session,
    principal: Principal,
    user_id: uuid.UUID,
    patient_id: uuid.UUID,
    reason: str,
    now: datetime | None = None,
) -> EmergencyAccessGrant:
    now = now or utc_now()
    if not principal.has_any_role(*CLINICAL_ROLES):
        raise ClinicalAccessDenied("Only doctors and nurses can request emergency access", can_request_emergency=False)
    existing = active_grant(db, user_id, patient_id, now)
    if existing is not None:
        return existing
    grant = EmergencyAccessGrant(
        user_id=user_id,
        patient_id=patient_id,
        reason=reason.strip(),
        granted_at=now,
        expires_at=now + timedelta(hours=EMERGENCY_ACCESS_HOURS),
    )
    db.add(grant)
    db.flush()
    return grant
