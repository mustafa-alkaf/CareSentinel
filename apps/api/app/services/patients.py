"""Patient registration, search and account linking."""

import secrets
import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.security import Principal
from app.models.identity import PatientProfile, User
from app.schemas.patients import PatientCreate, PatientRead, PatientSelfRegister, PatientUpdate

# Crockford base32 without look-alike characters (no I, L, O, U).
_MRN_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


class PatientNotFoundError(LookupError):
    pass


class PatientAlreadyRegisteredError(ValueError):
    pass


def generate_mrn(db: Session) -> str:
    """Random, non-sequential medical record number such as ``CS-7KQ2-M9XA``.

    Non-sequential numbers do not reveal how many patients the clinic has or let anyone guess others.
    """
    for _ in range(10):
        body = "".join(secrets.choice(_MRN_ALPHABET) for _ in range(8))
        mrn = f"CS-{body[:4]}-{body[4:]}"
        if db.scalar(select(PatientProfile.id).where(PatientProfile.medical_record_number == mrn)) is None:
            return mrn
    raise RuntimeError("Could not allocate a unique medical record number")


def to_read(patient: PatientProfile) -> PatientRead:
    return PatientRead.model_validate(
        {
            **{c.key: getattr(patient, c.key) for c in PatientProfile.__table__.columns},
            "has_account": patient.user_id is not None,
        }
    )


def create_patient(db: Session, payload: PatientCreate) -> PatientProfile:
    patient = PatientProfile(
        medical_record_number=generate_mrn(db),
        **payload.model_dump(exclude={"email"}),
        email=str(payload.email).lower() if payload.email else None,
        is_active=True,
    )
    db.add(patient)
    db.flush()
    return patient


def register_self(
    db: Session, user_id: uuid.UUID, principal: Principal, payload: PatientSelfRegister
) -> PatientProfile:
    """Create the signed-in user's own patient profile."""
    if patient_for_user(db, user_id) is not None:
        raise PatientAlreadyRegisteredError("A patient profile already exists for this account")
    patient = PatientProfile(
        medical_record_number=generate_mrn(db),
        user_id=user_id,
        email=principal.email.lower() if principal.email and principal.email_verified else None,
        is_active=True,
        **payload.model_dump(),
    )
    db.add(patient)
    db.flush()
    return patient


def update_patient(patient: PatientProfile, payload: PatientUpdate | PatientSelfRegister) -> PatientProfile:
    changes = payload.model_dump(exclude_unset=True)
    if "email" in changes and changes["email"]:
        changes["email"] = str(changes["email"]).lower()
    for key, value in changes.items():
        setattr(patient, key, value)
    return patient


def get_patient(db: Session, patient_id: uuid.UUID) -> PatientProfile:
    patient = db.get(PatientProfile, patient_id)
    if patient is None or not patient.is_active:
        raise PatientNotFoundError(str(patient_id))
    return patient


def patient_for_user(db: Session, user_id: uuid.UUID) -> PatientProfile | None:
    return db.scalar(select(PatientProfile).where(PatientProfile.user_id == user_id))


def search_patients(db: Session, search: str, limit: int, offset: int) -> tuple[int, list[PatientProfile]]:
    query = select(PatientProfile).where(PatientProfile.is_active.is_(True))
    terms = search.strip().lower().split()
    for term in terms:
        pattern = f"%{term}%"
        query = query.where(
            or_(
                func.lower(PatientProfile.given_name).like(pattern),
                func.lower(PatientProfile.family_name).like(pattern),
                func.lower(PatientProfile.medical_record_number).like(pattern),
                func.lower(PatientProfile.email).like(pattern),
                PatientProfile.phone.like(pattern),
            )
        )
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(
        query.order_by(PatientProfile.family_name, PatientProfile.given_name, PatientProfile.id)
        .limit(limit)
        .offset(offset)
    ).all()
    return total, list(rows)


def link_patient_by_verified_email(db: Session, user: User, principal: Principal) -> bool:
    """Attach a reception-registered record to the patient's new login.

    Only a *verified* email may claim an existing clinical record: anyone can register an
    account with someone else's address, and linking on an unverified email would hand
    them that person's health record.
    """
    if not principal.email or not principal.email_verified or patient_for_user(db, user.id) is not None:
        return False
    candidates = db.scalars(
        select(PatientProfile).where(
            func.lower(PatientProfile.email) == principal.email.lower(),
            PatientProfile.user_id.is_(None),
            PatientProfile.is_active.is_(True),
        )
    ).all()
    if len(candidates) != 1:  # none, or ambiguous: leave it to staff
        return False
    candidates[0].user_id = user.id
    return True
