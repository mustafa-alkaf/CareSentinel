"""Read models for the clinical record: the visit workspace, patient summary and timeline."""

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.time import as_utc
from app.models.clinic import Appointment, Practitioner
from app.models.clinical import (
    Allergy,
    AllergyStatus,
    ClinicalNote,
    ClinicalStatus,
    Diagnosis,
    DiagnosisRank,
    Encounter,
    NoteKind,
    NoteStatus,
    VitalSigns,
)
from app.models.identity import PatientProfile
from app.schemas.clinical import (
    AllergyList,
    AllergyRead,
    ClinicalSummary,
    DiagnosisRead,
    EncounterPatient,
    EncounterRead,
    EncounterSummary,
    NoteRead,
    Timeline,
    TimelineEvent,
)
from app.services import clinical
from app.services.directory import display_name

RECENT_ENCOUNTERS = 5
RISK_LABELS = {"low": "low", "low_medium": "low-medium", "medium": "medium", "high": "high"}


def _utc(value: datetime | None) -> datetime | None:
    return as_utc(value) if value else None


def allergy_list(db: Session, patient: PatientProfile) -> AllergyList:
    return AllergyList(
        reviewed_at=_utc(patient.allergies_reviewed_at),
        allergies=[AllergyRead.model_validate(a) for a in clinical.active_allergies(db, patient.id)],
    )


def _diagnosis(item: Diagnosis) -> DiagnosisRead:
    read = DiagnosisRead.model_validate(item)
    read.recorded_at = as_utc(item.recorded_at)
    return read


def _note(item: ClinicalNote) -> NoteRead:
    read = NoteRead.model_validate(item)
    read.signed_at = _utc(item.signed_at)
    read.created_at = as_utc(item.created_at)
    read.updated_at = as_utc(item.updated_at)
    return read


def _practitioner_names(db: Session, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    return {p.id: display_name(p) for p in db.scalars(select(Practitioner).where(Practitioner.id.in_(ids)))}


def encounter_detail(db: Session, encounter: Encounter, viewer_id: uuid.UUID) -> EncounterRead:
    patient = db.get(PatientProfile, encounter.patient_id)
    assert patient is not None
    vitals = db.scalars(
        select(VitalSigns)
        .where(VitalSigns.encounter_id == encounter.id, VitalSigns.entered_in_error.is_(False))
        .order_by(VitalSigns.recorded_at)
    ).all()
    diagnoses = db.scalars(
        select(Diagnosis)
        .where(Diagnosis.encounter_id == encounter.id)
        .order_by(Diagnosis.rank != DiagnosisRank.PRIMARY, Diagnosis.recorded_at)
    ).all()
    return EncounterRead(
        id=encounter.id,
        status=encounter.status,
        appointment_id=encounter.appointment_id,
        patient=EncounterPatient(
            id=patient.id,
            name=f"{patient.given_name} {patient.family_name}",
            medical_record_number=patient.medical_record_number,
            date_of_birth=patient.date_of_birth,
            sex_at_birth=patient.sex_at_birth,
        ),
        practitioner_id=encounter.practitioner_id,
        practitioner_name=_practitioner_names(db, {encounter.practitioner_id}).get(encounter.practitioner_id, ""),
        started_at=as_utc(encounter.started_at),
        finished_at=_utc(encounter.finished_at),
        chief_complaint=encounter.chief_complaint,
        vitals=clinical.present_vitals(db, vitals),
        notes=[_note(n) for n in clinical.notes_for_encounter(db, encounter.id, viewer_id)],
        diagnoses=[_diagnosis(d) for d in diagnoses],
        allergies=allergy_list(db, patient),
    )


def encounter_summaries(db: Session, encounters: list[Encounter]) -> list[EncounterSummary]:
    names = _practitioner_names(db, {e.practitioner_id for e in encounters})
    primaries = {
        d.encounter_id: f"{d.code} {d.description}"
        for d in db.scalars(
            select(Diagnosis).where(
                Diagnosis.encounter_id.in_({e.id for e in encounters}),
                Diagnosis.rank == DiagnosisRank.PRIMARY,
                Diagnosis.clinical_status != ClinicalStatus.ENTERED_IN_ERROR,
            )
        )
    }
    return [
        EncounterSummary(
            id=e.id,
            status=e.status,
            practitioner_name=names.get(e.practitioner_id, ""),
            started_at=as_utc(e.started_at),
            finished_at=_utc(e.finished_at),
            chief_complaint=e.chief_complaint,
            primary_diagnosis=primaries.get(e.id),
        )
        for e in encounters
    ]


def summary(db: Session, patient: PatientProfile) -> ClinicalSummary:
    encounters = list(
        db.scalars(
            select(Encounter)
            .where(Encounter.patient_id == patient.id)
            .order_by(Encounter.started_at.desc())
            .limit(RECENT_ENCOUNTERS)
        )
    )
    latest = clinical.latest_vitals(db, patient.id)
    return ClinicalSummary(
        allergies=allergy_list(db, patient),
        problems=[_diagnosis(d) for d in clinical.problem_list(db, patient.id)],
        latest_vitals=clinical.present_vitals(db, [latest])[0] if latest else None,
        recent_encounters=encounter_summaries(db, encounters),
    )


def _vitals_detail(v: VitalSigns) -> str:
    parts = []
    if v.systolic_bp is not None:
        parts.append(f"BP {v.systolic_bp}/{v.diastolic_bp}")
    if v.heart_rate is not None:
        parts.append(f"HR {v.heart_rate}")
    if v.respiratory_rate is not None:
        parts.append(f"RR {v.respiratory_rate}")
    if v.spo2 is not None:
        parts.append(f"SpO2 {v.spo2}%")
    if v.temperature_c is not None:
        parts.append(f"T {v.temperature_c:.1f}°C")
    return ", ".join(parts) or "Observations recorded"


def _first_line(*texts: str | None) -> str | None:
    for text in texts:
        if text and text.strip():
            line = text.strip().splitlines()[0]
            return line if len(line) <= 160 else line[:157] + "..."
    return None


def timeline(db: Session, patient: PatientProfile, limit: int = 200) -> Timeline:
    """Everything that happened to the patient, newest first. Drafts and entered-in-error items are left out."""
    events: list[TimelineEvent] = []
    appointments = db.scalars(select(Appointment).where(Appointment.patient_id == patient.id)).all()
    encounters = db.scalars(select(Encounter).where(Encounter.patient_id == patient.id)).all()
    names = _practitioner_names(db, {a.practitioner_id for a in appointments} | {e.practitioner_id for e in encounters})
    visited = {e.appointment_id for e in encounters}
    for a in appointments:
        if a.id in visited:
            continue  # the visit itself is the more useful event
        events.append(
            TimelineEvent(
                kind="appointment",
                occurred_at=as_utc(a.start_at),
                title=f"Appointment with {names.get(a.practitioner_id, 'the clinic')}",
                detail=a.reason,
                status=a.status.value,
                reference_id=a.id,
            )
        )
    for summary_item in encounter_summaries(db, list(encounters)):
        events.append(
            TimelineEvent(
                kind="encounter",
                occurred_at=summary_item.started_at,
                title=f"Visit with {summary_item.practitioner_name}",
                detail=summary_item.primary_diagnosis or summary_item.chief_complaint,
                status=summary_item.status.value,
                reference_id=summary_item.id,
                encounter_id=summary_item.id,
            )
        )
    for v in db.scalars(
        select(VitalSigns).where(VitalSigns.patient_id == patient.id, VitalSigns.entered_in_error.is_(False))
    ):
        title = "Vital signs"
        if v.news2_score is not None and v.news2_risk is not None:
            title += f" (NEWS2 {v.news2_score}, {RISK_LABELS[v.news2_risk.value]} risk)"
        events.append(
            TimelineEvent(
                kind="vitals",
                occurred_at=as_utc(v.recorded_at),
                title=title,
                detail=_vitals_detail(v),
                reference_id=v.id,
                encounter_id=v.encounter_id,
            )
        )
    for d in db.scalars(
        select(Diagnosis).where(
            Diagnosis.patient_id == patient.id, Diagnosis.clinical_status != ClinicalStatus.ENTERED_IN_ERROR
        )
    ):
        events.append(
            TimelineEvent(
                kind="diagnosis",
                occurred_at=as_utc(d.recorded_at),
                title=f"Diagnosis: {d.description}",
                detail=f"ICD-10-CM {d.code}" + (" (chronic)" if d.is_chronic else ""),
                status=d.clinical_status.value,
                reference_id=d.id,
                encounter_id=d.encounter_id,
            )
        )
    for n in db.scalars(
        select(ClinicalNote).where(ClinicalNote.patient_id == patient.id, ClinicalNote.status == NoteStatus.SIGNED)
    ):
        kind = "Addendum" if n.kind == NoteKind.ADDENDUM else "Visit note"
        events.append(
            TimelineEvent(
                kind="note",
                occurred_at=as_utc(n.signed_at or n.created_at),
                title=f"{kind} signed by {n.author_name}",
                detail=_first_line(n.body, n.assessment, n.plan, n.subjective),
                reference_id=n.id,
                encounter_id=n.encounter_id,
            )
        )
    for allergy in db.scalars(
        select(Allergy).where(Allergy.patient_id == patient.id, Allergy.status != AllergyStatus.ENTERED_IN_ERROR)
    ):
        events.append(
            TimelineEvent(
                kind="allergy",
                occurred_at=as_utc(allergy.created_at),
                title=f"Allergy recorded: {allergy.substance}",
                detail=allergy.reaction,
                status=allergy.status.value,
                reference_id=allergy.id,
            )
        )
    events.sort(key=lambda event: event.occurred_at, reverse=True)
    return Timeline(patient_id=patient.id, events=events[:limit])
