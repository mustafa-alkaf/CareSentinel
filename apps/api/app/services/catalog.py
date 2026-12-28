"""Clinical knowledge query service."""

from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.models.clinical_knowledge import (
    Condition,
    ConditionAlias,
    ConditionMedication,
    ConditionPrecaution,
    ConditionSymptom,
    DietRecommendation,
    MedicationKnowledge,
    ReviewStatus,
    Symptom,
    WorkoutRecommendation,
)
from app.schemas.catalog import ConditionDetail, NamedItem, OrderedItem


def list_symptoms(db: Session, search: str | None, limit: int, offset: int, active_only: bool):
    filters: list[ColumnElement[bool]] = []
    if active_only:
        filters.append(Symptom.is_active.is_(True))
    if search:
        term = f"%{search.strip()}%"
        filters.append(or_(Symptom.name.ilike(term), Symptom.code.ilike(term), Symptom.normalized_name.ilike(term)))
    total = db.scalar(select(func.count()).select_from(Symptom).where(*filters)) or 0
    items = db.scalars(select(Symptom).where(*filters).order_by(Symptom.name).limit(limit).offset(offset)).all()
    return total, items


def list_conditions(
    db: Session, search: str | None, limit: int, offset: int, active_only: bool, review_status: ReviewStatus | None
):
    filters: list[ColumnElement[bool]] = []
    if active_only:
        filters.append(Condition.is_active.is_(True))
    if review_status:
        filters.append(Condition.review_status == review_status)
    if search:
        term = f"%{search.strip()}%"
        filters.append(or_(Condition.name.ilike(term), Condition.code.ilike(term)))
    total = db.scalar(select(func.count()).select_from(Condition).where(*filters)) or 0
    items = db.scalars(select(Condition).where(*filters).order_by(Condition.name).limit(limit).offset(offset)).all()
    return total, items


def condition_detail(db: Session, condition_id: UUID) -> ConditionDetail | None:
    condition = db.get(Condition, condition_id)
    if condition is None:
        return None
    symptoms = db.scalars(
        select(Symptom)
        .join(ConditionSymptom)
        .where(ConditionSymptom.condition_id == condition.id)
        .order_by(Symptom.name)
    ).all()
    precautions = db.scalars(
        select(ConditionPrecaution)
        .where(ConditionPrecaution.condition_id == condition.id)
        .order_by(ConditionPrecaution.position)
    ).all()
    diets = db.scalars(
        select(DietRecommendation)
        .where(DietRecommendation.condition_id == condition.id)
        .order_by(DietRecommendation.position)
    ).all()
    workouts = db.scalars(
        select(WorkoutRecommendation)
        .where(WorkoutRecommendation.condition_id == condition.id)
        .order_by(WorkoutRecommendation.position)
    ).all()
    meds = db.execute(
        select(MedicationKnowledge, ConditionMedication.note)
        .join(ConditionMedication)
        .where(ConditionMedication.condition_id == condition.id)
        .order_by(MedicationKnowledge.name)
    ).all()
    aliases = db.scalars(
        select(ConditionAlias.alias)
        .where(ConditionAlias.condition_id == condition.id, ConditionAlias.is_active.is_(True))
        .order_by(ConditionAlias.alias)
    ).all()
    return ConditionDetail.model_validate(condition).model_copy(
        update={
            "symptoms": list(symptoms),
            "precautions": [OrderedItem(position=x.position, text=x.instruction) for x in precautions],
            "medications": [NamedItem(name=x.name, note=note) for x, note in meds],
            "diets": [OrderedItem(position=x.position, text=x.recommendation) for x in diets],
            "workouts": [OrderedItem(position=x.position, text=x.recommendation) for x in workouts],
            "aliases": list(aliases),
            "provenance": {
                "source_file": condition.source_file,
                "source_identifier": condition.source_identifier,
                "content_version": condition.content_version,
            },
        }
    )
