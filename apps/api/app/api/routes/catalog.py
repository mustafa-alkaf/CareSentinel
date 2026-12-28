"""Read-only clinical knowledge endpoints."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import require_roles
from app.core.security import Role
from app.db.session import get_db
from app.models.clinical_knowledge import ReviewStatus, Symptom
from app.models.governance import DatasetVersion, ModelVersion
from app.schemas.catalog import ConditionDetail, ConditionPage, SymptomPage, SymptomRead, VersionPage, VersionRead
from app.services.catalog import condition_detail, list_conditions, list_symptoms

router = APIRouter()
Db = Annotated[Session, Depends(get_db)]


@router.get("/symptoms", response_model=SymptomPage, tags=["clinical knowledge"])
def symptoms(
    db: Db,
    search: str | None = None,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    active_only: bool = True,
):
    total, items = list_symptoms(db, search, limit, offset, active_only)
    return SymptomPage(total=total, limit=limit, offset=offset, items=items)


@router.get("/symptoms/{symptom_id}", response_model=SymptomRead, tags=["clinical knowledge"])
def symptom(symptom_id: UUID, db: Db):
    item = db.get(Symptom, symptom_id)
    if item is None:
        raise HTTPException(404, "Symptom not found")
    return item


@router.get("/conditions", response_model=ConditionPage, tags=["clinical knowledge"])
def conditions(
    db: Db,
    search: str | None = None,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    review_status: ReviewStatus | None = None,
    active_only: bool = True,
):
    total, items = list_conditions(db, search, limit, offset, active_only, review_status)
    return ConditionPage(total=total, limit=limit, offset=offset, items=items)


@router.get("/conditions/{condition_id}", response_model=ConditionDetail, tags=["clinical knowledge"])
def condition(condition_id: UUID, db: Db):
    item = condition_detail(db, condition_id)
    if item is None:
        raise HTTPException(404, "Condition not found")
    return item


def version_page(db: Session, model: type[ModelVersion] | type[DatasetVersion], limit: int, offset: int) -> VersionPage:
    total = db.scalar(select(func.count()).select_from(model)) or 0
    rows = db.scalars(select(model).order_by(model.created_at.desc()).limit(limit).offset(offset)).all()
    return VersionPage(total=total, limit=limit, offset=offset, items=[VersionRead.model_validate(row) for row in rows])


@router.get(
    "/model-versions",
    response_model=VersionPage,
    tags=["governance"],
    dependencies=[Depends(require_roles(Role.CLINIC_ADMIN, Role.PUBLIC_HEALTH_ANALYST))],
)
def model_versions(db: Db, limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
    return version_page(db, ModelVersion, limit, offset)


@router.get(
    "/dataset-versions",
    response_model=VersionPage,
    tags=["governance"],
    dependencies=[Depends(require_roles(Role.CLINIC_ADMIN, Role.PUBLIC_HEALTH_ANALYST))],
)
def dataset_versions(db: Db, limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
    return version_page(db, DatasetVersion, limit, offset)
