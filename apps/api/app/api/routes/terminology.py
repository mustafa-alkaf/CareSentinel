"""Clinical terminology lookups for clinicians."""

from fastapi import APIRouter, Depends, Query

from app.api.deps import DbSession, require_roles
from app.core.security import Role
from app.schemas.clinical import Icd10Read
from app.schemas.medication import DrugRead, ProductRead
from app.services.clinical import search_icd10
from app.services.formulary import Drug, get_formulary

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


def drug_read(drug: Drug) -> DrugRead:
    formulary = get_formulary()
    return DrugRead(
        code=drug.code,
        name=drug.name,
        synonyms=list(drug.synonyms),
        classes=[formulary.classes[c].name for c in drug.classes],
        products=[ProductRead(strength=p.strength, form=p.form, route=p.route) for p in drug.products],
        caution=drug.caution,
    )


@router.get("/drugs", response_model=list[DrugRead])
def drugs(
    q: str = Query(min_length=2, max_length=100, description="A drug name, an alternative name or a drug class"),
    limit: int = Query(20, ge=1, le=50),
) -> list[DrugRead]:
    return [drug_read(drug) for drug in get_formulary().search(q, limit)]
