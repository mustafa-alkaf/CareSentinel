"""Laboratory tests: requesting them, recording results and the doctor's review.

Doctors request and review; doctors and nurses record results and mark specimens collected.
Patients see their own results only once a doctor has reviewed them (see clinical_record).
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.clinical_support import clinical_errors, clinical_patient
from app.api.deps import CurrentPrincipal, CurrentUserId, DbSession, require_roles
from app.core.security import Principal, Role
from app.models.labs import LabOrder, LabResult
from app.schemas.labs import (
    AnalyteRead,
    LabOrderCancel,
    LabOrderRead,
    LabResultsCreate,
    LabReview,
    LabWorklistEntry,
    PanelRead,
)
from app.services import labs
from app.services.clinical_views import lab_order_reads, lab_worklist
from app.services.lab_catalogue import Panel, get_catalogue

router = APIRouter(
    prefix="/lab-orders", tags=["laboratory"], dependencies=[Depends(require_roles(Role.DOCTOR, Role.NURSE))]
)
terminology = APIRouter(
    prefix="/terminology", tags=["terminology"], dependencies=[Depends(require_roles(Role.DOCTOR, Role.NURSE))]
)


def panel_read(panel: Panel) -> PanelRead:
    return PanelRead(
        code=panel.code,
        name=panel.name,
        specimen=panel.specimen,
        analytes=[
            AnalyteRead(
                code=a.code,
                name=a.name,
                unit=a.unit,
                decimals=a.decimals,
                reference=a.range_for(None, None).describe(a.decimals),
                note=a.note,
            )
            for a in panel.analytes
        ],
    )


@terminology.get("/lab-panels", response_model=list[PanelRead])
def lab_panels(q: str = Query("", max_length=100), limit: int = Query(20, ge=1, le=50)) -> list[PanelRead]:
    return [panel_read(panel) for panel in get_catalogue().search(q, limit)]


def _order(
    db: DbSession, order_id: UUID, principal: Principal, user_id: UUID, *, doctor_only: bool = False
) -> LabOrder:
    lab_order = db.get(LabOrder, order_id)
    if lab_order is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Laboratory request not found")
    clinical_patient(db, principal, user_id, lab_order.patient_id, doctor_only=doctor_only)
    return lab_order


def _read(db: DbSession, lab_order: LabOrder) -> LabOrderRead:
    db.commit()
    return lab_order_reads(db, [lab_order])[0]


@router.get("/worklist", response_model=list[LabWorklistEntry], dependencies=[Depends(require_roles(Role.DOCTOR))])
def worklist(db: DbSession):
    """Results nobody has reviewed yet, critical ones first. No care relationship is needed to
    see that a result is waiting; opening the record still is."""
    return lab_worklist(db)


@router.get("/{order_id}", response_model=LabOrderRead)
def read_order(order_id: UUID, db: DbSession, principal: CurrentPrincipal, user_id: CurrentUserId):
    return lab_order_reads(db, [_order(db, order_id, principal, user_id)])[0]


@router.post("/{order_id}/collected", response_model=LabOrderRead)
def mark_collected(order_id: UUID, db: DbSession, principal: CurrentPrincipal, user_id: CurrentUserId):
    lab_order = _order(db, order_id, principal, user_id)
    with clinical_errors(db):
        labs.collect(db, lab_order)
    return _read(db, lab_order)


@router.post("/{order_id}/results", response_model=LabOrderRead, status_code=201)
def record_results(
    order_id: UUID,
    payload: LabResultsCreate,
    db: DbSession,
    principal: CurrentPrincipal,
    user_id: CurrentUserId,
):
    lab_order = _order(db, order_id, principal, user_id)
    with clinical_errors(db):
        labs.record_results(db, get_catalogue(), lab_order, payload.results, user_id)
    return _read(db, lab_order)


@router.post("/{order_id}/review", response_model=LabOrderRead, dependencies=[Depends(require_roles(Role.DOCTOR))])
def review_results(
    order_id: UUID, payload: LabReview, db: DbSession, principal: CurrentPrincipal, user_id: CurrentUserId
):
    lab_order = _order(db, order_id, principal, user_id, doctor_only=True)
    with clinical_errors(db):
        labs.review(db, lab_order, payload, user_id)
    return _read(db, lab_order)


@router.post("/{order_id}/cancel", response_model=LabOrderRead, dependencies=[Depends(require_roles(Role.DOCTOR))])
def cancel_order(
    order_id: UUID, payload: LabOrderCancel, db: DbSession, principal: CurrentPrincipal, user_id: CurrentUserId
):
    lab_order = _order(db, order_id, principal, user_id, doctor_only=True)
    with clinical_errors(db):
        labs.cancel(db, lab_order, payload.reason)
    return _read(db, lab_order)


@router.delete("/{order_id}/results/{result_id}", response_model=LabOrderRead)
def mark_result_entered_in_error(
    order_id: UUID, result_id: UUID, db: DbSession, principal: CurrentPrincipal, user_id: CurrentUserId
):
    """Nothing is deleted: the result is marked as entered in error and leaves the record."""
    lab_order = _order(db, order_id, principal, user_id)
    result = db.get(LabResult, result_id)
    if result is None or result.order_id != lab_order.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Result not found")
    with clinical_errors(db):
        labs.mark_entered_in_error(db, result)
    return _read(db, lab_order)
