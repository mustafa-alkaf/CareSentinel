"""Ordering laboratory tests, recording results and the doctor's review.

Results are flagged on the server against the reference range for this patient, and the range
is stored with the result. Critical results are marked so they stand out wherever they appear.
"""

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.time import utc_now
from app.models.clinical import Encounter
from app.models.identity import PatientProfile
from app.models.labs import LabOrder, LabOrderStatus, LabPriority, LabResult, ResultFlag
from app.schemas.labs import LabOrderCreate, LabResultEntry, LabReview
from app.services import clinical
from app.services.lab_catalogue import Analyte, LabCatalogue, LabCatalogueError, Panel
from app.services.scheduling import local_date

CRITICAL_FLAGS = (ResultFlag.CRITICAL_LOW, ResultFlag.CRITICAL_HIGH)
ABNORMAL_FLAGS = (*CRITICAL_FLAGS, ResultFlag.LOW, ResultFlag.HIGH)
FLAG_ORDER = {
    ResultFlag.CRITICAL_LOW: 0,
    ResultFlag.CRITICAL_HIGH: 0,
    ResultFlag.LOW: 1,
    ResultFlag.HIGH: 1,
    ResultFlag.NORMAL: 2,
}


def order(
    db: Session,
    catalogue: LabCatalogue,
    encounter: Encounter,
    payload: LabOrderCreate,
    user_id: uuid.UUID,
    now: datetime | None = None,
) -> LabOrder:
    clinical.require_open(encounter)
    try:
        panel = catalogue.panel(payload.panel_code)
    except LabCatalogueError as exc:
        raise clinical.ClinicalError(str(exc)) from exc
    open_orders = db.scalars(
        select(LabOrder).where(
            LabOrder.encounter_id == encounter.id,
            LabOrder.panel_code == panel.code,
            LabOrder.status.in_((LabOrderStatus.ORDERED, LabOrderStatus.COLLECTED)),
        )
    ).first()
    if open_orders is not None:
        raise clinical.ClinicalError(f"{panel.name} is already requested for this visit")
    lab_order = LabOrder(
        patient_id=encounter.patient_id,
        encounter_id=encounter.id,
        ordered_by_user_id=user_id,
        panel_code=panel.code,
        panel_name=panel.name,
        catalogue_version=catalogue.version,
        priority=LabPriority(payload.priority),
        status=LabOrderStatus.ORDERED,
        clinical_details=payload.clinical_details,
        ordered_at=now or utc_now(),
    )
    db.add(lab_order)
    db.flush()
    return lab_order


def cancel(db: Session, lab_order: LabOrder, reason: str, now: datetime | None = None) -> LabOrder:
    if lab_order.status in (LabOrderStatus.RESULTED, LabOrderStatus.CANCELLED):
        raise clinical.ClinicalError("This request already has results or was cancelled")
    lab_order.status = LabOrderStatus.CANCELLED
    lab_order.cancel_reason = reason.strip()
    lab_order.updated_at = now or utc_now()
    db.flush()
    return lab_order


def collect(db: Session, lab_order: LabOrder, now: datetime | None = None) -> LabOrder:
    if lab_order.status != LabOrderStatus.ORDERED:
        raise clinical.ClinicalError("Only a requested test can be marked as collected")
    lab_order.status = LabOrderStatus.COLLECTED
    lab_order.collected_at = now or utc_now()
    db.flush()
    return lab_order


def _patient_context(db: Session, patient_id: uuid.UUID, when: datetime) -> tuple[str | None, int | None]:
    patient = db.get(PatientProfile, patient_id)
    assert patient is not None
    return patient.sex_at_birth, clinical.age_on(patient.date_of_birth, local_date(when))


def _result(
    analyte: Analyte,
    entry: LabResultEntry,
    order_id: uuid.UUID,
    sex: str | None,
    age_years: int | None,
    now: datetime,
    user_id: uuid.UUID,
) -> LabResult:
    flag, reference = ResultFlag.NORMAL, analyte.range_for(sex, age_years)
    if entry.value is not None:
        flag, reference = analyte.flag(entry.value, sex, age_years)
    return LabResult(
        order_id=order_id,
        analyte_code=analyte.code,
        analyte_name=analyte.name,
        value=entry.value,
        text_value=entry.text_value,
        unit=analyte.unit,
        decimals=analyte.decimals,
        flag=flag,
        reference_low=reference.low,
        reference_high=reference.high,
        reference_text=reference.describe(analyte.decimals),
        note=analyte.note,
        recorded_at=now,
        recorded_by_user_id=user_id,
    )


def record_results(
    db: Session,
    catalogue: LabCatalogue,
    lab_order: LabOrder,
    entries: list[LabResultEntry],
    user_id: uuid.UUID,
    now: datetime | None = None,
) -> list[LabResult]:
    """Record every analyte of a panel at once. Results cannot be changed afterwards."""
    if lab_order.status not in (LabOrderStatus.ORDERED, LabOrderStatus.COLLECTED):
        raise clinical.ClinicalError("Results can only be recorded for a requested test")
    try:
        panel: Panel = catalogue.panel(lab_order.panel_code)
        analytes = [panel.analyte(entry.analyte_code) for entry in entries]
    except LabCatalogueError as exc:
        raise clinical.ClinicalError(str(exc)) from exc
    if len({entry.analyte_code for entry in entries}) != len(entries):
        raise clinical.ClinicalError("Each analyte can only be given once")
    now = now or utc_now()
    sex, age_years = _patient_context(db, lab_order.patient_id, now)
    results = [
        _result(analyte, entry, lab_order.id, sex, age_years, now, user_id)
        for analyte, entry in zip(analytes, entries, strict=True)
    ]
    db.add_all(results)
    lab_order.status = LabOrderStatus.RESULTED
    lab_order.resulted_at = now
    db.flush()
    return results


def review(
    db: Session, lab_order: LabOrder, payload: LabReview, user_id: uuid.UUID, now: datetime | None = None
) -> LabOrder:
    """A doctor accepts responsibility for the results; the patient can then see them."""
    if lab_order.status != LabOrderStatus.RESULTED:
        raise clinical.ClinicalError("There are no results to review yet")
    if lab_order.reviewed_at is not None:
        raise clinical.ClinicalError("These results were already reviewed")
    lab_order.reviewed_at = now or utc_now()
    lab_order.reviewed_by_user_id = user_id
    lab_order.review_comment = payload.comment
    db.flush()
    return lab_order


def mark_entered_in_error(db: Session, result: LabResult) -> LabResult:
    if result.entered_in_error:
        raise clinical.ClinicalError("This result is already marked as entered in error")
    result.entered_in_error = True
    db.flush()
    return result


def orders_for_patient(db: Session, patient_id: uuid.UUID, *, reviewed_only: bool = False) -> list[LabOrder]:
    query = select(LabOrder).where(LabOrder.patient_id == patient_id)
    if reviewed_only:
        query = query.where(LabOrder.reviewed_at.is_not(None))
    return list(db.scalars(query.order_by(LabOrder.ordered_at.desc())))


def results_for(db: Session, order_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[LabResult]]:
    grouped: dict[uuid.UUID, list[LabResult]] = {order_id: [] for order_id in order_ids}
    if order_ids:
        for result in db.scalars(
            select(LabResult).where(LabResult.order_id.in_(order_ids), LabResult.entered_in_error.is_(False))
        ):
            grouped[result.order_id].append(result)
    for results in grouped.values():
        results.sort(key=lambda r: (FLAG_ORDER[r.flag], r.analyte_name))
    return grouped


def awaiting_review(db: Session) -> list[LabOrder]:
    """Resulted tests nobody has reviewed yet, the critical ones first."""
    orders = list(
        db.scalars(select(LabOrder).where(LabOrder.status == LabOrderStatus.RESULTED, LabOrder.reviewed_at.is_(None)))
    )
    results = results_for(db, [o.id for o in orders])
    orders.sort(
        key=lambda o: (
            0 if any(r.flag in CRITICAL_FLAGS for r in results[o.id]) else 1,
            0 if any(r.flag in ABNORMAL_FLAGS for r in results[o.id]) else 1,
            o.resulted_at or o.ordered_at,
        )
    )
    return orders
