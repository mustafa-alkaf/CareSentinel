"""Departments, practitioners and their weekly schedules."""

import uuid

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.security import Principal
from app.models.clinic import Department, Practitioner, PractitionerRole, PractitionerSchedule
from app.models.identity import User
from app.schemas.clinic import ScheduleBlock


def list_departments(db: Session) -> list[Department]:
    return list(db.scalars(select(Department).where(Department.is_active.is_(True)).order_by(Department.name)).all())


def list_practitioners(
    db: Session, department_id: uuid.UUID | None = None, role: PractitionerRole | None = None
) -> list[Practitioner]:
    query = select(Practitioner).where(Practitioner.is_active.is_(True))
    if department_id is not None:
        query = query.where(Practitioner.department_id == department_id)
    if role is not None:
        query = query.where(Practitioner.role == role)
    return list(db.scalars(query.order_by(Practitioner.family_name, Practitioner.given_name)).all())


def practitioner_for_user(db: Session, user_id: uuid.UUID) -> Practitioner | None:
    return db.scalar(select(Practitioner).where(Practitioner.user_id == user_id, Practitioner.is_active.is_(True)))


def display_name(practitioner: Practitioner) -> str:
    return " ".join(x for x in (practitioner.title, practitioner.given_name, practitioner.family_name) if x)


def replace_schedule(
    db: Session, practitioner_id: uuid.UUID, blocks: list[ScheduleBlock]
) -> list[PractitionerSchedule]:
    """Replace a practitioner's whole weekly schedule. Existing appointments are not affected."""
    for i, a in enumerate(blocks):
        for b in blocks[i + 1 :]:
            if a.weekday == b.weekday and a.start_time < b.end_time and b.start_time < a.end_time:
                raise ValueError(f"Schedule blocks overlap on weekday {a.weekday}")
    db.execute(delete(PractitionerSchedule).where(PractitionerSchedule.practitioner_id == practitioner_id))
    rows = [PractitionerSchedule(practitioner_id=practitioner_id, **block.model_dump()) for block in blocks]
    db.add_all(rows)
    db.flush()
    return rows


def schedule_for(db: Session, practitioner_id: uuid.UUID) -> list[PractitionerSchedule]:
    return list(
        db.scalars(
            select(PractitionerSchedule)
            .where(PractitionerSchedule.practitioner_id == practitioner_id)
            .order_by(PractitionerSchedule.weekday, PractitionerSchedule.start_time)
        ).all()
    )


def link_practitioner_by_verified_email(db: Session, user: User, principal: Principal) -> bool:
    """Connect a staff login to the practitioner record with the same verified email."""
    if not principal.email or not principal.email_verified or practitioner_for_user(db, user.id) is not None:
        return False
    practitioner = db.scalar(
        select(Practitioner).where(
            func.lower(Practitioner.email) == principal.email.lower(), Practitioner.user_id.is_(None)
        )
    )
    if practitioner is None:
        return False
    practitioner.user_id = user.id
    return True
