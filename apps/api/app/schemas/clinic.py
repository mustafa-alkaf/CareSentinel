"""Departments, practitioners, schedules, appointments and the waiting-room queue."""

from datetime import date, datetime, time
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, EmailStr, Field, computed_field, model_validator

from app.models.clinic import AppointmentSource, AppointmentStatus, AppointmentUrgency, PractitionerRole
from app.models.clinical import News2Risk


class DepartmentCreate(BaseModel):
    code: str = Field(min_length=2, max_length=40, pattern=r"^[A-Z0-9_]+$")
    name: str = Field(min_length=2, max_length=160)
    description: str | None = None


class DepartmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    name: str
    description: str | None


class PractitionerCreate(BaseModel):
    department_id: UUID
    role: PractitionerRole
    given_name: str = Field(min_length=1, max_length=120)
    family_name: str = Field(min_length=1, max_length=120)
    title: str | None = Field(default=None, max_length=40)
    specialty: str | None = Field(default=None, max_length=160)
    email: EmailStr
    license_number: str | None = Field(default=None, max_length=80)


class PractitionerRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    department_id: UUID
    role: PractitionerRole
    given_name: str
    family_name: str
    title: str | None
    specialty: str | None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def display_name(self) -> str:
        return " ".join(x for x in (self.title, self.given_name, self.family_name) if x)


class ScheduleBlock(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    weekday: int = Field(ge=0, le=6, description="Monday = 0")
    start_time: time
    end_time: time
    slot_minutes: int = Field(default=30, ge=5, le=240)

    @model_validator(mode="after")
    def ordered(self) -> "ScheduleBlock":
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")
        return self


class SlotRead(BaseModel):
    start_at: datetime
    end_at: datetime


class DaySlots(BaseModel):
    practitioner_id: UUID
    date: date
    timezone: str
    slots: list[SlotRead]


class AppointmentCreate(BaseModel):
    practitioner_id: UUID
    start_at: AwareDatetime
    reason: str | None = Field(default=None, max_length=1000)
    urgency: AppointmentUrgency = AppointmentUrgency.ROUTINE
    # Required when staff book for a patient; ignored when patients book for themselves.
    patient_id: UUID | None = None
    assessment_id: UUID | None = None


class AppointmentCancel(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class PersonName(BaseModel):
    id: UUID
    name: str


class AppointmentRead(BaseModel):
    id: UUID
    patient: PersonName
    medical_record_number: str
    practitioner: PersonName
    department: str
    start_at: datetime
    end_at: datetime
    status: AppointmentStatus
    source: AppointmentSource
    urgency: AppointmentUrgency
    reason: str | None
    checked_in_at: datetime | None
    consultation_started_at: datetime | None
    completed_at: datetime | None
    cancelled_at: datetime | None
    cancellation_reason: str | None
    encounter_id: UUID | None = Field(default=None, description="The visit, once the consultation has started")


class QueueEntry(AppointmentRead):
    position: int | None = Field(description="Place in the waiting line (checked-in patients only)")
    waiting_minutes: int | None
    news2_score: int | None = None
    news2_risk: News2Risk | None = None
    vitals_recorded_at: datetime | None = None


class QueueResponse(BaseModel):
    date: date
    timezone: str
    entries: list[QueueEntry]
