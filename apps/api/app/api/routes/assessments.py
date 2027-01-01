"""Anonymous symptom assessment endpoints."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import PublicRateLimit
from app.db.session import get_db
from app.ml.exceptions import ModelMetadataError, ModelUnavailableError, NoRecognizedSymptomsError
from app.models.assessment import Assessment
from app.schemas.assessment import (
    AssessmentCreate,
    AssessmentRead,
    AssessmentShell,
    PredictionRequest,
    PredictionResponse,
)
from app.services.assessments import create_shell, load_persisted_result, predict_and_persist

router = APIRouter(prefix="/assessments", tags=["assessments"])
Db = Annotated[Session, Depends(get_db)]


@router.post("", response_model=AssessmentShell, status_code=201, dependencies=[PublicRateLimit])
def create(payload: AssessmentCreate, db: Db):
    item = create_shell(db, payload.session_identifier, payload.source, payload.disclaimer_acknowledged)
    db.commit()
    return AssessmentShell(assessment_id=item.id, status=item.status.value, started_at=item.started_at)


@router.post("/predict", response_model=PredictionResponse, dependencies=[PublicRateLimit])
def predict(payload: PredictionRequest, db: Db):
    try:
        result = predict_and_persist(db, payload)
        db.commit()
        return result
    except NoRecognizedSymptomsError as exc:
        db.rollback()
        raise HTTPException(422, {"result_status": "no_recognized_symptoms", "message": str(exc)}) from exc
    except (ModelUnavailableError, ModelMetadataError) as exc:
        db.rollback()
        raise HTTPException(503, "Prediction model is unavailable") from exc


@router.get("/{assessment_id}", response_model=AssessmentRead)
def get_assessment(assessment_id: UUID, db: Db):
    item = db.get(Assessment, assessment_id)
    if item is None:
        raise HTTPException(404, "Assessment not found")
    return AssessmentRead(
        assessment_id=item.id,
        status=item.status.value,
        started_at=item.started_at,
        completed_at=item.completed_at,
        session_identifier=item.session_identifier,
        result=load_persisted_result(db, item),
    )


@router.get("/{assessment_id}/result", response_model=PredictionResponse)
def get_result(assessment_id: UUID, db: Db):
    item = db.get(Assessment, assessment_id)
    if item is None:
        raise HTTPException(404, "Assessment not found")
    result = load_persisted_result(db, item)
    if result is None:
        raise HTTPException(404, "Assessment result not found")
    return result
