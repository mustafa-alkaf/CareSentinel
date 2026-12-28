"""Presenting emergency ("break the glass") access grants for review."""

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.time import as_utc
from app.models.clinical import EmergencyAccessGrant
from app.models.identity import PatientProfile, User
from app.schemas.clinical import EmergencyAccessRead
from app.services.clinical import user_display_name


def present_grants(db: Session, grants: Sequence[EmergencyAccessGrant]) -> list[EmergencyAccessRead]:
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_({g.user_id for g in grants})))}
    patients = {
        p.id: p for p in db.scalars(select(PatientProfile).where(PatientProfile.id.in_({g.patient_id for g in grants})))
    }
    result = []
    for grant in grants:
        patient = patients[grant.patient_id]
        result.append(
            EmergencyAccessRead(
                id=grant.id,
                user_id=grant.user_id,
                user_name=user_display_name(users.get(grant.user_id)),
                patient_id=patient.id,
                patient_name=f"{patient.given_name} {patient.family_name}",
                medical_record_number=patient.medical_record_number,
                reason=grant.reason,
                granted_at=as_utc(grant.granted_at),
                expires_at=as_utc(grant.expires_at),
            )
        )
    return result
