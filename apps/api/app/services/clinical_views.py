"""Read models for the clinical record: the visit workspace, patient summary and timeline."""

import uuid
from datetime import UTC, date, datetime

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
from app.models.identity import PatientProfile, User
from app.models.labs import LabOrder, LabOrderStatus, LabResult, ResultFlag
from app.models.medication import Prescription, PrescriptionStatus
from app.schemas.clinical import (
    AllergyList,
    AllergyRead,
    ClinicalSummary,
    DiagnosisRead,
    EncounterPatient,
    EncounterRead,
    EncounterSummary,
    NoteRead,
    RedFlagQuestionRead,
    RedFlagRuleRead,
    RedFlagsRead,
    Timeline,
    TimelineEvent,
)
from app.schemas.labs import LabOrderRead, LabResultRead, LabWorklistEntry
from app.schemas.medication import AlertRead, PrescriptionRead
from app.services import clinical, labs, prescribing, triage
from app.services.directory import display_name
from app.services.lab_catalogue import get_catalogue
from app.services.scheduling import local_date
from app.services.triage_rules import Rule, Ruleset, get_ruleset

RECENT_ENCOUNTERS = 5
# With only a set of observations recorded, most rules are undecided. Showing the few questions
# that would change the answer is useful; showing forty is not.
RED_FLAG_QUESTIONS = 6
RISK_LABELS = {"low": "low", "low_medium": "low-medium", "medium": "medium", "high": "high"}
FLAG_LABELS = {
    ResultFlag.LOW: "low",
    ResultFlag.HIGH: "high",
    ResultFlag.CRITICAL_LOW: "critically low",
    ResultFlag.CRITICAL_HIGH: "critically high",
    ResultFlag.NORMAL: "normal",
}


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


def prescription_reads(db: Session, prescriptions: list[Prescription]) -> list[PrescriptionRead]:
    today = local_date(clinical.utc_now())
    alerts = prescribing.alerts_for(db, [p.id for p in prescriptions])
    prescriber_ids = {p.prescriber_user_id for p in prescriptions if p.prescriber_user_id}
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_(prescriber_ids)))} if prescriber_ids else {}
    return [
        PrescriptionRead(
            id=p.id,
            encounter_id=p.encounter_id,
            drug_code=p.drug_code,
            drug_name=p.drug_name,
            strength=p.strength,
            form=p.form,
            route=p.route,
            dose=p.dose,
            frequency=p.frequency,
            duration_days=p.duration_days,
            quantity=p.quantity,
            instructions=p.instructions,
            start_on=p.start_on,
            end_on=p.end_on,
            status=prescribing.display_status(p, today),
            prescriber_name=clinical.user_display_name(users.get(p.prescriber_user_id))
            if p.prescriber_user_id
            else "Unknown user",
            issued_at=as_utc(p.issued_at),
            override_reason=p.override_reason,
            stop_reason=p.stop_reason,
            stopped_at=_utc(p.stopped_at),
            alerts=[AlertRead.model_validate(a) for a in alerts[p.id]],
        )
        for p in prescriptions
    ]


def current_medications(db: Session, patient_id: uuid.UUID) -> list[PrescriptionRead]:
    return prescription_reads(db, prescribing.current_prescriptions(db, patient_id, local_date(clinical.utc_now())))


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
        prescriptions=prescription_reads(
            db,
            list(
                db.scalars(
                    select(Prescription)
                    .where(Prescription.encounter_id == encounter.id)
                    .order_by(Prescription.issued_at)
                )
            ),
        ),
        medications=current_medications(db, patient.id),
        lab_orders=lab_order_reads(
            db,
            list(
                db.scalars(select(LabOrder).where(LabOrder.encounter_id == encounter.id).order_by(LabOrder.ordered_at))
            ),
        ),
        allergies=allergy_list(db, patient),
        red_flags=red_flags(patient, vitals[-1] if vitals else None, local_date(datetime.now(UTC))),
    )


def _rule_read(rule: Rule) -> RedFlagRuleRead:
    return RedFlagRuleRead(
        id=rule.id,
        title=rule.title,
        level=rule.level,
        category=rule.category,
        advice=rule.advice,
        rationale=rule.rationale,
        source=rule.source,
    )


def red_flag_view(
    assessment: triage.RedFlagAssessment, ruleset: Ruleset, *, questions: int = RED_FLAG_QUESTIONS
) -> RedFlagsRead:
    """One assessment as the API reports it, wherever it was run.

    The visit workspace and the symptom interview run the same rules over different evidence, and a
    rule that fires has to read the same in both: the same title, the same advice, the same
    ruleset version. One function, so they cannot drift apart.
    """
    return RedFlagsRead(
        ruleset_version=assessment.ruleset_version,
        level=assessment.level,
        summary=assessment.summary(),
        fired=[_rule_read(outcome.rule) for outcome in assessment.fired],
        unanswered=[_rule_read(outcome.rule) for outcome in assessment.near_misses],
        questions=[
            RedFlagQuestionRead(key=question.key, text=question.text, level=question.level)
            for question in assessment.questions[:questions]
        ],
        notice=ruleset.notice,
    )


def red_flags(patient: PatientProfile, vitals: VitalSigns | None, today: date) -> RedFlagsRead | None:
    """What the red-flag rules make of the observations recorded in this visit.

    The symptom history is not structured yet, so the rules see the measurements and the ACVPU
    level and nothing else. Everything that depends on a symptom therefore stays undecided, which
    is why the questions are worth showing: they are what the clinician still has to ask.
    """
    if vitals is None:
        return None
    ruleset = get_ruleset()
    age = clinical.age_on(patient.date_of_birth, today)
    return red_flag_view(triage.assess(triage.presentation_from_record(vitals, age), ruleset), ruleset)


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


def summary(db: Session, patient: PatientProfile, *, reviewed_results_only: bool = False) -> ClinicalSummary:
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
        medications=current_medications(db, patient.id),
        lab_orders=lab_order_reads(db, labs.orders_for_patient(db, patient.id, reviewed_only=reviewed_results_only)),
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


def timeline(
    db: Session, patient: PatientProfile, limit: int = 200, *, reviewed_results_only: bool = False
) -> Timeline:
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
    today = local_date(clinical.utc_now())
    for rx in db.scalars(
        select(Prescription).where(
            Prescription.patient_id == patient.id, Prescription.status != PrescriptionStatus.ENTERED_IN_ERROR
        )
    ):
        course = f" for {rx.duration_days} days" if rx.duration_days else ""
        events.append(
            TimelineEvent(
                kind="prescription",
                occurred_at=as_utc(rx.issued_at),
                title=f"Prescribed {rx.drug_name} {rx.strength} {rx.form}",
                detail=f"{rx.dose} {rx.frequency}{course}",
                status=prescribing.display_status(rx, today),
                reference_id=rx.id,
                encounter_id=rx.encounter_id,
            )
        )
    for lab_order in labs.orders_for_patient(db, patient.id):
        if lab_order.status == LabOrderStatus.CANCELLED:
            continue
        reviewed = lab_order.reviewed_at is not None
        if lab_order.resulted_at is not None and (reviewed or not reviewed_results_only):
            rows = labs.results_for(db, [lab_order.id])[lab_order.id]
            abnormal = [r for r in rows if r.flag in labs.ABNORMAL_FLAGS]
            events.append(
                TimelineEvent(
                    kind="lab",
                    occurred_at=as_utc(lab_order.resulted_at),
                    title=f"{lab_order.panel_name} results",
                    detail=", ".join(f"{r.analyte_name} {FLAG_LABELS[r.flag]}" for r in abnormal[:4])
                    if abnormal
                    else "All results within the reference range",
                    status="reviewed" if reviewed else "awaiting review",
                    reference_id=lab_order.id,
                    encounter_id=lab_order.encounter_id,
                )
            )
        elif not reviewed_results_only:
            events.append(
                TimelineEvent(
                    kind="lab",
                    occurred_at=as_utc(lab_order.ordered_at),
                    title=f"{lab_order.panel_name} requested",
                    detail=lab_order.clinical_details,
                    status=lab_order.status.value,
                    reference_id=lab_order.id,
                    encounter_id=lab_order.encounter_id,
                )
            )
    events.sort(key=lambda event: event.occurred_at, reverse=True)
    return Timeline(patient_id=patient.id, events=events[:limit])


# --- Laboratory tests -----------------------------------------------------------------


def _lab_result(result: LabResult, names: dict[uuid.UUID, str]) -> LabResultRead:
    return LabResultRead(
        id=result.id,
        analyte_code=result.analyte_code,
        analyte_name=result.analyte_name,
        value=result.value,
        text_value=result.text_value,
        unit=result.unit,
        decimals=result.decimals,
        flag=result.flag,
        reference_text=result.reference_text,
        note=result.note,
        recorded_at=as_utc(result.recorded_at),
        recorded_by=names.get(result.recorded_by_user_id) if result.recorded_by_user_id else None,
    )


def lab_order_reads(db: Session, orders: list[LabOrder]) -> list[LabOrderRead]:
    catalogue = get_catalogue()
    results = labs.results_for(db, [o.id for o in orders])
    user_ids = {o.ordered_by_user_id for o in orders} | {o.reviewed_by_user_id for o in orders}
    user_ids |= {r.recorded_by_user_id for group in results.values() for r in group}
    known = {u for u in user_ids if u is not None}
    names = (
        {u.id: clinical.user_display_name(u) for u in db.scalars(select(User).where(User.id.in_(known)))}
        if known
        else {}
    )
    reads = []
    for order in orders:
        panel = catalogue.panels.get(order.panel_code)
        rows = results[order.id]
        reads.append(
            LabOrderRead(
                id=order.id,
                encounter_id=order.encounter_id,
                patient_id=order.patient_id,
                panel_code=order.panel_code,
                panel_name=order.panel_name,
                specimen=panel.specimen if panel else "",
                priority=order.priority,
                status=order.status,
                clinical_details=order.clinical_details,
                ordered_at=as_utc(order.ordered_at),
                ordered_by=names.get(order.ordered_by_user_id, "Unknown user")
                if order.ordered_by_user_id
                else "Unknown user",
                collected_at=_utc(order.collected_at),
                resulted_at=_utc(order.resulted_at),
                cancel_reason=order.cancel_reason,
                reviewed_at=_utc(order.reviewed_at),
                reviewed_by=names.get(order.reviewed_by_user_id) if order.reviewed_by_user_id else None,
                review_comment=order.review_comment,
                has_critical_result=any(r.flag in labs.CRITICAL_FLAGS for r in rows),
                results=[_lab_result(r, names) for r in rows],
            )
        )
    return reads


def lab_worklist(db: Session) -> list[LabWorklistEntry]:
    orders = labs.awaiting_review(db)
    patients = (
        {
            p.id: p
            for p in db.scalars(select(PatientProfile).where(PatientProfile.id.in_({o.patient_id for o in orders})))
        }
        if orders
        else {}
    )
    entries = []
    for order, read in zip(orders, lab_order_reads(db, orders), strict=True):
        patient = patients[order.patient_id]
        entries.append(
            LabWorklistEntry(
                order=read,
                patient_name=f"{patient.given_name} {patient.family_name}",
                medical_record_number=patient.medical_record_number,
            )
        )
    return entries
