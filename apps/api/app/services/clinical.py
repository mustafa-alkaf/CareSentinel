"""Visits and the clinical record: encounters, vital signs, notes, diagnoses and allergies.

Rules worth knowing:
- A visit (encounter) opens when the doctor calls the patient in and finishes when the
  appointment is completed. New notes and diagnoses need an open visit; corrections do not.
- Notes are drafts until signed and are then immutable; corrections are signed addenda.
- A visit cannot be completed while the completing doctor still has an unsigned draft.
- Acute diagnoses resolve when their visit finishes. Chronic ones stay on the problem list
  until a clinician resolves them.
- Nothing is deleted except unsigned drafts; mistakes are marked entered-in-error.
"""

import uuid
from collections.abc import Sequence
from datetime import date, datetime

from sqlalchemy import and_, case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.time import as_utc, utc_now
from app.models.clinic import Appointment
from app.models.clinical import (
    Allergy,
    AllergyCategory,
    AllergyStatus,
    ClinicalNote,
    ClinicalStatus,
    Diagnosis,
    DiagnosisRank,
    Encounter,
    EncounterStatus,
    Icd10Code,
    NoteKind,
    NoteStatus,
    VitalSigns,
)
from app.models.identity import PatientProfile, User
from app.schemas.clinical import (
    AllergyCreate,
    AllergyUpdate,
    DiagnosisCreate,
    DiagnosisUpdate,
    NoteWrite,
    VitalSignsCreate,
    VitalSignsRead,
)
from app.services import news2
from app.services.formulary import get_formulary
from app.services.scheduling import local_date


class ClinicalError(ValueError):
    """A request that conflicts with the state of the record (HTTP 409)."""


class ClinicalNotFoundError(LookupError):
    pass


def age_on(birth: date | None, day: date) -> int | None:
    if birth is None:
        return None
    return day.year - birth.year - ((day.month, day.day) < (birth.month, birth.day))


def user_display_name(user: User | None) -> str:
    if user is None:
        return "Unknown user"
    return f"{user.first_name} {user.last_name}".strip() or (user.email or "Unknown user")


def get_or_404(db: Session, model: type, identifier: uuid.UUID):
    item = db.get(model, identifier)
    if item is None:
        raise ClinicalNotFoundError(f"{model.__name__} not found")
    return item


# --- Encounters -----------------------------------------------------------------------


def encounter_for_appointment(db: Session, appointment_id: uuid.UUID) -> Encounter | None:
    return db.scalars(select(Encounter).where(Encounter.appointment_id == appointment_id)).first()


def open_for_appointment(db: Session, appointment: Appointment, now: datetime | None = None) -> Encounter:
    """Open the visit for an appointment (idempotent) and attach any vitals taken at triage."""
    existing = encounter_for_appointment(db, appointment.id)
    if existing is not None:
        return existing
    encounter = Encounter(
        patient_id=appointment.patient_id,
        appointment_id=appointment.id,
        practitioner_id=appointment.practitioner_id,
        status=EncounterStatus.IN_PROGRESS,
        started_at=now or utc_now(),
        chief_complaint=appointment.reason,
    )
    db.add(encounter)
    db.flush()
    for vitals in db.scalars(
        select(VitalSigns).where(VitalSigns.appointment_id == appointment.id, VitalSigns.encounter_id.is_(None))
    ):
        vitals.encounter_id = encounter.id
    return encounter


def finish_for_appointment(
    db: Session, appointment: Appointment, user_id: uuid.UUID, now: datetime | None = None
) -> Encounter | None:
    encounter = encounter_for_appointment(db, appointment.id)
    if encounter is None or encounter.status == EncounterStatus.FINISHED:
        return encounter
    drafts = db.scalar(
        select(func.count())
        .select_from(ClinicalNote)
        .where(
            ClinicalNote.encounter_id == encounter.id,
            ClinicalNote.author_user_id == user_id,
            ClinicalNote.status == NoteStatus.DRAFT,
        )
    )
    if drafts:
        raise ClinicalError("Sign or discard your draft note before completing the visit")
    now = now or utc_now()
    encounter.status = EncounterStatus.FINISHED
    encounter.finished_at = now
    for diagnosis in db.scalars(
        select(Diagnosis).where(
            Diagnosis.encounter_id == encounter.id,
            Diagnosis.clinical_status == ClinicalStatus.ACTIVE,
            Diagnosis.is_chronic.is_(False),
        )
    ):
        diagnosis.clinical_status = ClinicalStatus.RESOLVED
        diagnosis.resolved_on = local_date(now)
    return encounter


def require_open(encounter: Encounter) -> None:
    if encounter.status != EncounterStatus.IN_PROGRESS:
        raise ClinicalError("This visit is finished. Add an addendum to a signed note instead.")


# --- Vital signs ----------------------------------------------------------------------


def record_vitals(
    db: Session, patient: PatientProfile, payload: VitalSignsCreate, user_id: uuid.UUID, now: datetime | None = None
) -> VitalSigns:
    now = now or utc_now()
    encounter_id = payload.encounter_id
    if payload.appointment_id is not None:
        appointment = db.get(Appointment, payload.appointment_id)
        if appointment is None or appointment.patient_id != patient.id:
            raise ClinicalError("The appointment does not belong to this patient")
        encounter = encounter_for_appointment(db, appointment.id)
        encounter_id = encounter_id or (encounter.id if encounter else None)
    if encounter_id is not None:
        encounter = db.get(Encounter, encounter_id)
        if encounter is None or encounter.patient_id != patient.id:
            raise ClinicalError("The visit does not belong to this patient")
        require_open(encounter)
    observations = payload.model_dump(exclude={"appointment_id", "encounter_id"})
    if observations["temperature_c"] is not None:
        observations["temperature_c"] = round(observations["temperature_c"], 1)
    score = news2.calculate(
        news2.News2Input(
            respiratory_rate=payload.respiratory_rate,
            spo2=payload.spo2,
            on_supplemental_oxygen=payload.on_supplemental_oxygen,
            systolic_bp=payload.systolic_bp,
            heart_rate=payload.heart_rate,
            consciousness=payload.consciousness,
            temperature_c=payload.temperature_c,
        ),
        age_on(patient.date_of_birth, local_date(now)),
    )
    vitals = VitalSigns(
        patient_id=patient.id,
        appointment_id=payload.appointment_id,
        encounter_id=encounter_id,
        recorded_by_user_id=user_id,
        recorded_at=now,
        news2_score=score.score,
        news2_risk=score.risk,
        news2_note=score.note,
        **observations,
    )
    db.add(vitals)
    db.flush()
    return vitals


def present_vitals(db: Session, items: Sequence[VitalSigns]) -> list[VitalSignsRead]:
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_({v.recorded_by_user_id for v in items})))}
    result = []
    for item in items:
        bmi = None
        if item.weight_kg and item.height_cm:
            bmi = round(item.weight_kg / (item.height_cm / 100) ** 2, 1)
        read = VitalSignsRead.model_validate(item)
        read.recorded_at = as_utc(item.recorded_at)
        read.recorded_by = user_display_name(users.get(item.recorded_by_user_id)) if item.recorded_by_user_id else None
        read.bmi = bmi
        result.append(read)
    return result


def latest_vitals(db: Session, patient_id: uuid.UUID) -> VitalSigns | None:
    return db.scalars(
        select(VitalSigns)
        .where(VitalSigns.patient_id == patient_id, VitalSigns.entered_in_error.is_(False))
        .order_by(VitalSigns.recorded_at.desc())
    ).first()


def latest_vitals_by_appointment(db: Session, appointment_ids: set[uuid.UUID]) -> dict[uuid.UUID, VitalSigns]:
    """The most recent vitals for each appointment (taken at triage or during the visit)."""
    if not appointment_ids:
        return {}
    encounters = {
        e.id: e.appointment_id
        for e in db.scalars(select(Encounter).where(Encounter.appointment_id.in_(appointment_ids)))
    }
    rows = db.scalars(
        select(VitalSigns)
        .where(
            VitalSigns.entered_in_error.is_(False),
            (VitalSigns.appointment_id.in_(appointment_ids)) | (VitalSigns.encounter_id.in_(set(encounters))),
        )
        .order_by(VitalSigns.recorded_at)
    )
    latest: dict[uuid.UUID, VitalSigns] = {}
    for row in rows:
        appointment_id = row.appointment_id or (encounters.get(row.encounter_id) if row.encounter_id else None)
        if appointment_id is not None:
            latest[appointment_id] = row
    return latest


# --- Notes ----------------------------------------------------------------------------


def _has_content(note: ClinicalNote) -> bool:
    return any((value or "").strip() for value in (note.subjective, note.objective, note.assessment, note.plan))


def create_note(
    db: Session, encounter: Encounter, author: User, payload: NoteWrite, now: datetime | None = None
) -> ClinicalNote:
    require_open(encounter)
    existing = db.scalars(
        select(ClinicalNote).where(
            ClinicalNote.encounter_id == encounter.id,
            ClinicalNote.author_user_id == author.id,
            ClinicalNote.status == NoteStatus.DRAFT,
        )
    ).first()
    if existing is not None:
        raise ClinicalError("You already have a draft note for this visit")
    note = ClinicalNote(
        encounter_id=encounter.id,
        patient_id=encounter.patient_id,
        author_user_id=author.id,
        author_name=user_display_name(author),
        kind=NoteKind.PROGRESS,
        status=NoteStatus.DRAFT,
        **payload.model_dump(),
    )
    db.add(note)
    db.flush()
    return note


def _own_draft(note: ClinicalNote, user_id: uuid.UUID) -> None:
    if note.author_user_id != user_id:
        raise PermissionError("Only the author can change a draft note")
    if note.status != NoteStatus.DRAFT:
        raise ClinicalError("Signed notes cannot be changed. Add an addendum instead.")


def update_note(note: ClinicalNote, user_id: uuid.UUID, payload: NoteWrite) -> ClinicalNote:
    _own_draft(note, user_id)
    for field, value in payload.model_dump().items():
        setattr(note, field, value)
    return note


def sign_note(note: ClinicalNote, user_id: uuid.UUID, now: datetime | None = None) -> ClinicalNote:
    _own_draft(note, user_id)
    if not _has_content(note):
        raise ClinicalError("Write at least one section before signing")
    note.status = NoteStatus.SIGNED
    note.signed_at = now or utc_now()
    return note


def discard_note(db: Session, note: ClinicalNote, user_id: uuid.UUID) -> None:
    _own_draft(note, user_id)
    db.delete(note)


def add_addendum(db: Session, note: ClinicalNote, author: User, body: str, now: datetime | None = None) -> ClinicalNote:
    if note.status != NoteStatus.SIGNED or note.kind != NoteKind.PROGRESS:
        raise ClinicalError("Addenda can only be added to a signed progress note")
    now = now or utc_now()
    addendum = ClinicalNote(
        encounter_id=note.encounter_id,
        patient_id=note.patient_id,
        author_user_id=author.id,
        author_name=user_display_name(author),
        kind=NoteKind.ADDENDUM,
        status=NoteStatus.SIGNED,
        amends_note_id=note.id,
        body=body.strip(),
        signed_at=now,
    )
    db.add(addendum)
    db.flush()
    return addendum


def notes_for_encounter(db: Session, encounter_id: uuid.UUID, viewer_id: uuid.UUID) -> list[ClinicalNote]:
    """Signed notes, plus the viewer's own drafts (other people's drafts are not yet part of the record)."""
    return list(
        db.scalars(
            select(ClinicalNote)
            .where(
                ClinicalNote.encounter_id == encounter_id,
                (ClinicalNote.status == NoteStatus.SIGNED) | (ClinicalNote.author_user_id == viewer_id),
            )
            .order_by(ClinicalNote.created_at)
        )
    )


# --- Diagnoses ------------------------------------------------------------------------


def search_icd10(db: Session, query: str, limit: int = 20, billable_only: bool = True) -> list[Icd10Code]:
    """Codes starting with the query, or whose description contains every word of it.

    Ranked by how often this clinic records the code, then the curated common primary-care
    list, then descriptions starting with the first word, then general (shorter) codes.
    """
    text = query.strip()
    words = [word for word in text.lower().split() if word]
    if not words:
        return []
    description = func.lower(Icd10Code.long_description)
    code_like = text.upper().replace(" ", "")
    matches = Icd10Code.code.startswith(code_like, autoescape=True) | and_(
        *[description.contains(word, autoescape=True) for word in words]
    )
    usage = (
        select(Diagnosis.code, func.count().label("uses"))
        .where(Diagnosis.clinical_status != ClinicalStatus.ENTERED_IN_ERROR)
        .group_by(Diagnosis.code)
        .subquery()
    )
    statement = (
        select(Icd10Code)
        .outerjoin(usage, usage.c.code == Icd10Code.code)
        .where(matches, *([Icd10Code.billable.is_(True)] if billable_only else []))
        .order_by(
            case((Icd10Code.code.startswith(code_like, autoescape=True), 0), else_=1),
            func.coalesce(usage.c.uses, 0).desc(),
            Icd10Code.is_common.desc(),
            case((description.startswith(words[0], autoescape=True), 0), else_=1),
            func.length(Icd10Code.code),
            func.length(Icd10Code.long_description),
            Icd10Code.code,
        )
        .limit(limit)
    )
    return list(db.scalars(statement))


def add_diagnosis(
    db: Session, encounter: Encounter, payload: DiagnosisCreate, user_id: uuid.UUID, now: datetime | None = None
) -> Diagnosis:
    require_open(encounter)
    code = db.get(Icd10Code, payload.code.strip().upper())
    if code is None:
        raise ClinicalError("Unknown ICD-10-CM code")
    if not code.billable:
        raise ClinicalError("Choose a complete code: this is a category heading")
    duplicate = db.scalars(
        select(Diagnosis).where(
            Diagnosis.encounter_id == encounter.id,
            Diagnosis.code == code.code,
            Diagnosis.clinical_status != ClinicalStatus.ENTERED_IN_ERROR,
        )
    ).first()
    if duplicate is not None:
        raise ClinicalError("This diagnosis is already recorded for the visit")
    diagnosis = Diagnosis(
        patient_id=encounter.patient_id,
        encounter_id=encounter.id,
        code=code.code,
        description=code.long_description,
        rank=payload.rank,
        clinical_status=ClinicalStatus.ACTIVE,
        is_chronic=payload.is_chronic,
        onset_on=payload.onset_on,
        comment=payload.comment,
        recorded_by_user_id=user_id,
        recorded_at=now or utc_now(),
    )
    _save_ranked(db, diagnosis)
    return diagnosis


def _ensure_no_other_primary(db: Session, encounter_id: uuid.UUID, diagnosis_id: uuid.UUID | None) -> None:
    query = select(Diagnosis.id).where(
        Diagnosis.encounter_id == encounter_id,
        Diagnosis.rank == DiagnosisRank.PRIMARY,
        Diagnosis.clinical_status != ClinicalStatus.ENTERED_IN_ERROR,
    )
    if diagnosis_id is not None:
        query = query.where(Diagnosis.id != diagnosis_id)
    with db.no_autoflush:
        other = db.scalars(query).first()
    if other is not None:
        raise ClinicalError("This visit already has a primary diagnosis")


def _save_ranked(db: Session, diagnosis: Diagnosis) -> None:
    """Insert a new diagnosis. The unique index still guards against two simultaneous requests."""
    if diagnosis.rank == DiagnosisRank.PRIMARY:
        _ensure_no_other_primary(db, diagnosis.encounter_id, diagnosis.id)
    try:
        with db.begin_nested():  # added inside the savepoint so a failure leaves the session usable
            db.add(diagnosis)
            db.flush()
    except IntegrityError as exc:
        raise ClinicalError("This visit already has a primary diagnosis") from exc


def update_diagnosis(
    db: Session, diagnosis: Diagnosis, payload: DiagnosisUpdate, now: datetime | None = None
) -> Diagnosis:
    """Apply a change only after checking the diagnosis as it would be afterwards."""
    if diagnosis.clinical_status == ClinicalStatus.ENTERED_IN_ERROR:
        raise ClinicalError("This diagnosis was marked as entered in error and cannot be changed")
    changes = {
        field: value
        for field, value in payload.model_dump(exclude_unset=True).items()
        if field in ("clinical_status", "rank", "is_chronic", "comment") and value is not None
    }
    status = changes.get("clinical_status", diagnosis.clinical_status)
    resolved_on = diagnosis.resolved_on
    if changes.get("clinical_status") == ClinicalStatus.RESOLVED:
        resolved_on = payload.resolved_on or local_date(now or utc_now())
    elif changes.get("clinical_status") == ClinicalStatus.ACTIVE:
        resolved_on = None
    if resolved_on and diagnosis.onset_on and resolved_on < diagnosis.onset_on:
        raise ClinicalError("The resolution date cannot be before the onset date")
    rank = changes.get("rank", diagnosis.rank)
    if status != ClinicalStatus.ENTERED_IN_ERROR and rank == DiagnosisRank.PRIMARY:
        _ensure_no_other_primary(db, diagnosis.encounter_id, diagnosis.id)

    for field, value in changes.items():
        setattr(diagnosis, field, value)
    diagnosis.resolved_on = resolved_on
    return diagnosis


def problem_list(db: Session, patient_id: uuid.UUID) -> list[Diagnosis]:
    """Active diagnoses, one entry per code (the most recent), chronic conditions first."""
    rows = db.scalars(
        select(Diagnosis)
        .where(Diagnosis.patient_id == patient_id, Diagnosis.clinical_status == ClinicalStatus.ACTIVE)
        .order_by(Diagnosis.recorded_at.desc())
    )
    latest: dict[str, Diagnosis] = {}
    for row in rows:
        latest.setdefault(row.code, row)
    return sorted(latest.values(), key=lambda d: not d.is_chronic)


# --- Allergies ------------------------------------------------------------------------


def active_allergies(db: Session, patient_id: uuid.UUID) -> list[Allergy]:
    return list(
        db.scalars(
            select(Allergy)
            .where(Allergy.patient_id == patient_id, Allergy.status == AllergyStatus.ACTIVE)
            .order_by(Allergy.created_at)
        )
    )


def add_allergy(
    db: Session, patient: PatientProfile, payload: AllergyCreate, user_id: uuid.UUID, now: datetime | None = None
) -> Allergy:
    substance = payload.substance.strip()
    for existing in active_allergies(db, patient.id):
        if existing.substance.lower() == substance.lower():
            raise ClinicalError("This allergy is already recorded")
    drug_code, drug_class = _allergen(payload, substance)
    allergy = Allergy(
        patient_id=patient.id,
        **{**payload.model_dump(), "substance": substance, "drug_code": drug_code, "drug_class": drug_class},
        status=AllergyStatus.ACTIVE,
        recorded_by_user_id=user_id,
    )
    db.add(allergy)
    patient.allergies_reviewed_at = now or utc_now()
    db.flush()
    return allergy


def _allergen(payload: AllergyCreate, substance: str) -> tuple[str | None, str | None]:
    """The formulary drug or class a medication allergy refers to, so prescribing can check it."""
    if payload.category != AllergyCategory.MEDICATION:
        if payload.drug_code or payload.drug_class:
            raise ClinicalError("Only a medication allergy can name a drug or drug class")
        return None, None
    formulary = get_formulary()
    if payload.drug_code and payload.drug_code not in formulary.drugs:
        raise ClinicalError(f"'{payload.drug_code}' is not in the formulary")
    if payload.drug_class and payload.drug_class not in formulary.classes:
        raise ClinicalError(f"'{payload.drug_class}' is not a drug class in the formulary")
    if payload.drug_code or payload.drug_class:
        return payload.drug_code, payload.drug_class
    return formulary.resolve_substance(substance)


def update_allergy(allergy: Allergy, payload: AllergyUpdate) -> Allergy:
    if allergy.status == AllergyStatus.ENTERED_IN_ERROR:
        raise ClinicalError("This allergy was marked as entered in error and cannot be changed")
    for field, value in payload.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(allergy, field, value)
    return allergy


def confirm_allergies_reviewed(db: Session, patient: PatientProfile, now: datetime | None = None) -> None:
    """Record that the list (possibly empty: no known allergies) was confirmed with the patient."""
    patient.allergies_reviewed_at = now or utc_now()
