"""Departments, practitioners, weekly schedules and bookable slots."""

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import IntegrityError

from app.api.deps import CurrentUserId, DbSession, get_current_principal, require_any_role, require_roles
from app.core.config import get_settings
from app.core.security import STAFF_ROLES, Role
from app.models.clinic import Department, Practitioner, PractitionerRole
from app.schemas.clinic import (
    DaySlots,
    DepartmentCreate,
    DepartmentRead,
    PractitionerCreate,
    PractitionerRead,
    ScheduleBlock,
    SlotRead,
)
from app.services import directory as service
from app.services.scheduling import available_slots

router = APIRouter(tags=["clinic directory"], dependencies=[Depends(get_current_principal)])
admin_only = Depends(require_roles(Role.CLINIC_ADMIN))
# Patients book from the directory, so every role reads it — but a token with no role at all
# is an account mid-setup, and the clinic's departments and doctors are not a public list.
any_role = Depends(require_any_role())


def _practitioner(db: DbSession, practitioner_id: UUID) -> Practitioner:
    practitioner = db.get(Practitioner, practitioner_id)
    if practitioner is None or not practitioner.is_active:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Practitioner not found")
    return practitioner


@router.get("/departments", response_model=list[DepartmentRead], dependencies=[any_role])
def departments(db: DbSession) -> list[Department]:
    return service.list_departments(db)


@router.post("/departments", response_model=DepartmentRead, status_code=201, dependencies=[admin_only])
def create_department(payload: DepartmentCreate, db: DbSession) -> Department:
    department = Department(**payload.model_dump(), is_active=True)
    db.add(department)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "A department with this code already exists") from exc
    return department


@router.get("/practitioners", response_model=list[PractitionerRead], dependencies=[any_role])
def practitioners(
    db: DbSession, department_id: UUID | None = None, role: PractitionerRole | None = None
) -> list[Practitioner]:
    return service.list_practitioners(db, department_id, role)


@router.get("/practitioners/me", response_model=PractitionerRead, dependencies=[Depends(require_roles(*STAFF_ROLES))])
def my_practitioner_record(db: DbSession, user_id: CurrentUserId) -> Practitioner:
    practitioner = service.practitioner_for_user(db, user_id)
    if practitioner is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Your account is not linked to a practitioner record")
    return practitioner


@router.post("/practitioners", response_model=PractitionerRead, status_code=201, dependencies=[admin_only])
def create_practitioner(payload: PractitionerCreate, db: DbSession) -> Practitioner:
    if db.get(Department, payload.department_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown department")
    practitioner = Practitioner(**{**payload.model_dump(), "email": str(payload.email).lower()}, is_active=True)
    db.add(practitioner)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "A practitioner with this email already exists") from exc
    return practitioner


@router.get("/practitioners/{practitioner_id}/schedule", response_model=list[ScheduleBlock])
def schedule(practitioner_id: UUID, db: DbSession) -> list[ScheduleBlock]:
    _practitioner(db, practitioner_id)
    return [ScheduleBlock.model_validate(row) for row in service.schedule_for(db, practitioner_id)]


@router.put("/practitioners/{practitioner_id}/schedule", response_model=list[ScheduleBlock], dependencies=[admin_only])
def replace_schedule(practitioner_id: UUID, blocks: list[ScheduleBlock], db: DbSession) -> list[ScheduleBlock]:
    _practitioner(db, practitioner_id)
    try:
        rows = service.replace_schedule(db, practitioner_id, blocks)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    db.commit()
    return [ScheduleBlock.model_validate(row) for row in rows]


@router.get("/practitioners/{practitioner_id}/slots", response_model=DaySlots)
def slots(practitioner_id: UUID, db: DbSession, day: Annotated[date, Query(alias="date")]) -> DaySlots:
    _practitioner(db, practitioner_id)
    found = available_slots(db, practitioner_id, day)
    return DaySlots(
        practitioner_id=practitioner_id,
        date=day,
        timezone=get_settings().CLINIC_TIMEZONE,
        slots=[SlotRead(start_at=s.start_at, end_at=s.end_at) for s in found],
    )
