"""Patient registration and profile schemas."""

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

SEX_AT_BIRTH = ("female", "male", "intersex", "unknown")


class PatientContact(BaseModel):
    phone: str | None = Field(default=None, max_length=40)
    address_line_1: str | None = Field(default=None, max_length=255)
    address_line_2: str | None = Field(default=None, max_length=255)
    city: str | None = Field(default=None, max_length=120)
    state: str | None = Field(default=None, max_length=120)
    postal_code: str | None = Field(default=None, max_length=30)
    country: str | None = Field(default=None, max_length=120)
    emergency_contact_name: str | None = Field(default=None, max_length=240)
    emergency_contact_phone: str | None = Field(default=None, max_length=40)
    emergency_contact_relationship: str | None = Field(default=None, max_length=80)


class PatientDemographics(BaseModel):
    given_name: str = Field(min_length=1, max_length=120)
    family_name: str = Field(min_length=1, max_length=120)
    date_of_birth: date | None = None
    sex_at_birth: str | None = None

    @field_validator("given_name", "family_name")
    @classmethod
    def strip_names(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value

    @field_validator("date_of_birth")
    @classmethod
    def plausible_birth_date(cls, value: date | None) -> date | None:
        if value is not None and (value > date.today() or value.year < 1900):
            raise ValueError("must be a past date after 1900")
        return value

    @field_validator("sex_at_birth")
    @classmethod
    def known_sex(cls, value: str | None) -> str | None:
        if value is not None and value not in SEX_AT_BIRTH:
            raise ValueError(f"must be one of {', '.join(SEX_AT_BIRTH)}")
        return value


class PatientCreate(PatientDemographics, PatientContact):
    """Registration by clinic staff."""

    email: EmailStr | None = None


class PatientSelfRegister(PatientDemographics, PatientContact):
    """Completion of a patient's own profile; the email comes from their verified login."""


class PatientUpdate(PatientContact):
    """Fields staff may correct after registration (demographics included)."""

    given_name: str | None = Field(default=None, min_length=1, max_length=120)
    family_name: str | None = Field(default=None, min_length=1, max_length=120)
    date_of_birth: date | None = None
    sex_at_birth: str | None = None
    email: EmailStr | None = None


class PatientRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    medical_record_number: str
    given_name: str
    family_name: str
    date_of_birth: date | None
    sex_at_birth: str | None
    email: str | None
    phone: str | None
    address_line_1: str | None
    address_line_2: str | None
    city: str | None
    state: str | None
    postal_code: str | None
    country: str | None
    emergency_contact_name: str | None
    emergency_contact_phone: str | None
    emergency_contact_relationship: str | None
    has_account: bool
    is_active: bool
    created_at: datetime


class PatientSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    medical_record_number: str
    given_name: str
    family_name: str
    date_of_birth: date | None
    sex_at_birth: str | None
    phone: str | None
    email: str | None


class PatientPage(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[PatientSummary]
