"""Clinical terminology lookups for clinicians."""

from fastapi import APIRouter, Depends, Query

from app.api.deps import DbSession, require_roles
from app.core.security import Role
from app.schemas.clinical import Icd10Read
from app.services.clinical import search_icd10

router = APIRouter(
    prefix="/terminology", tags=["terminology"], dependencies=[Depends(require_roles(Role.DOCTOR, Role.NURSE))]
)


@router.get("/icd10", response_model=list[Icd10Read])
def icd10(
    db: DbSession,
    q: str = Query(min_length=2, max_length=100, description="A code prefix (J45) or words from the description"),
    limit: int = Query(20, ge=1, le=50),
    billable_only: bool = Query(True, description="Only complete codes that can be recorded as a diagnosis"),
) -> list[Icd10Read]:
    return [Icd10Read.model_validate(code) for code in search_icd10(db, q, limit, billable_only)]
