"""Assessment orchestration, inference, alias resolution, and persistence."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ml.inference import infer
from app.ml.normalization import normalize
from app.ml.safety import SAFETY_MESSAGES
from app.models.assessment import (
    Assessment,
    AssessmentStatus,
    AssessmentSymptom,
    AssessmentSymptomSource,
    PredictionCandidate,
    PredictionResult,
    PredictionResultStatus,
)
from app.models.clinical_knowledge import Condition, ConditionAlias, Symptom
from app.models.governance import InferenceLog
from app.schemas.assessment import PredictionRequest, PredictionResponse
from app.services.catalog import condition_detail


def create_shell(db: Session, session_identifier: str | None, source: str, ack: bool) -> Assessment:
    item = Assessment(
        session_identifier=session_identifier,
        status=AssessmentStatus.STARTED,
        started_at=datetime.now(UTC),
        input_source=source,
        disclaimer_acknowledged=ack,
    )
    db.add(item)
    db.flush()
    return item


def predict_and_persist(db: Session, payload: PredictionRequest) -> PredictionResponse:
    request_id = str(uuid.uuid4())
    values = payload.symptoms or [payload.symptom_text or ""]
    assessment = create_shell(db, payload.session_identifier, payload.source, payload.disclaimer_acknowledged)
    assessment.raw_input = ", ".join(values)
    output = infer(values)
    alias = db.scalar(
        select(ConditionAlias).where(
            ConditionAlias.normalized_alias == normalize(output.raw_label), ConditionAlias.is_active.is_(True)
        )
    )
    condition = (
        db.get(Condition, alias.condition_id)
        if alias
        else db.scalar(select(Condition).where(Condition.normalized_name == normalize(output.raw_label)))
    )
    recognized_models = {normalize(x): x for x in output.matches.recognized}
    symptoms = {x.normalized_name: x for x in db.scalars(select(Symptom)).all()}
    raw_entries = [x.strip() for value in values for x in value.split(",") if x.strip()]
    for order, raw in enumerate(raw_entries):
        key = normalize(raw)
        symptom = symptoms.get(key)
        suggestion = output.matches.suggestions.get(raw)
        db.add(
            AssessmentSymptom(
                assessment_id=assessment.id,
                symptom_id=symptom.id if symptom else None,
                raw_text=raw,
                normalized_text=key,
                source=AssessmentSymptomSource.USER,
                is_recognized=key in recognized_models or symptom is not None,
                input_order=order,
                suggested_correction=suggestion,
            )
        )
    status = "partial_match" if output.matches.unknown else ("success" if condition else "condition_not_mapped")
    result = PredictionResult(
        assessment_id=assessment.id,
        predicted_condition_id=condition.id if condition else None,
        result_status=PredictionResultStatus.COMPLETED,
        insufficient_information=False,
        raw_model_output=output.raw_label,
        resolved_alias=alias.alias if alias else None,
        model_version_text=output.model_version,
        dataset_version_text=output.dataset_version,
        inference_duration_ms=output.duration_ms,
    )
    db.add(result)
    db.flush()
    if condition:
        db.add(
            PredictionCandidate(
                prediction_result_id=result.id, condition_id=condition.id, rank=1, score=None, probability=None
            )
        )
    db.add(
        InferenceLog(
            assessment_id=assessment.id,
            request_id=request_id,
            duration_ms=output.duration_ms,
            input_feature_count=output.input_feature_count,
            output_json={"result_status": status},
            succeeded=True,
            raw_model_label=output.raw_label,
            canonical_condition_id=condition.id if condition else None,
        )
    )
    assessment.status = AssessmentStatus.COMPLETED
    assessment.completed_at = datetime.now(UTC)
    db.flush()
    details = condition_detail(db, condition.id) if condition else None
    return PredictionResponse(
        assessment_id=assessment.id,
        request_id=request_id,
        result_status=status,
        predicted_condition=condition.name if condition else output.raw_label,
        raw_model_label=output.raw_label,
        canonical_condition=condition.name if condition else None,
        canonical_condition_id=condition.id if condition else None,
        resolved_alias=alias.alias if alias else None,
        recognized_symptoms=[x.replace("_", " ").replace(".1", "") for x in output.matches.recognized],
        unknown_symptoms=output.matches.unknown,
        duplicate_symptoms=output.matches.duplicates,
        suggestions=output.matches.suggestions,
        safety_messages=SAFETY_MESSAGES,
        model={"name": "Baseline SVC", "version": output.model_version},
        dataset={"name": "Symptom CSV", "version": output.dataset_version},
        input_feature_count=output.input_feature_count,
        condition_details=details,
        generated_at=datetime.now(UTC),
    )


def load_persisted_result(db: Session, assessment: Assessment) -> PredictionResponse | None:
    result = db.scalar(select(PredictionResult).where(PredictionResult.assessment_id == assessment.id))
    if result is None:
        return None
    log = db.scalar(
        select(InferenceLog).where(InferenceLog.assessment_id == assessment.id).order_by(InferenceLog.created_at.desc())
    )
    rows = db.scalars(
        select(AssessmentSymptom)
        .where(AssessmentSymptom.assessment_id == assessment.id)
        .order_by(AssessmentSymptom.input_order)
    ).all()
    condition = db.get(Condition, result.predicted_condition_id) if result.predicted_condition_id else None
    recognized: list[str] = []
    duplicates: list[str] = []
    seen: set[str] = set()
    for row in rows:
        if not row.is_recognized:
            continue
        if row.normalized_text in seen:
            duplicates.append(row.raw_text)
        else:
            recognized.append(row.normalized_text)
            seen.add(row.normalized_text)
    unknown = [x.raw_text for x in rows if not x.is_recognized]
    suggestions = {x.raw_text: x.suggested_correction for x in rows if x.suggested_correction}
    return PredictionResponse(
        assessment_id=assessment.id,
        request_id=log.request_id if log else "",
        result_status=(log.output_json.get("result_status", "success") if log else "success"),
        predicted_condition=condition.name if condition else result.raw_model_output,
        raw_model_label=result.raw_model_output,
        canonical_condition=condition.name if condition else None,
        canonical_condition_id=condition.id if condition else None,
        resolved_alias=result.resolved_alias,
        recognized_symptoms=recognized,
        unknown_symptoms=unknown,
        duplicate_symptoms=duplicates,
        suggestions=suggestions,
        safety_messages=SAFETY_MESSAGES,
        model={"name": "Baseline SVC", "version": result.model_version_text or "unknown"},
        dataset={"name": "Symptom CSV", "version": result.dataset_version_text or "unknown"},
        input_feature_count=(log.input_feature_count or len(recognized)) if log else len(recognized),
        condition_details=condition_detail(db, condition.id) if condition else None,
        generated_at=result.created_at,
    )
