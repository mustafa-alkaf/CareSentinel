"""Assessment orchestration, inference, alias resolution, and persistence."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ml.condition_kb import Ranking, get_knowledge_base, rank
from app.ml.exceptions import NoRecognizedSymptomsError
from app.ml.inference import InferenceOutput, infer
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
from app.schemas.assessment import (
    DifferentialItem,
    FollowUpQuestion,
    PredictionRequest,
    PredictionResponse,
)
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


def rank_conditions(raw_entries: list[str]) -> tuple[Ranking, set[str]]:
    """Rank the conditions, and say which of the entries the knowledge base understood.

    The second value matters because the legacy symptom vocabulary and the knowledge base do not
    recognise the same words: `sore_throat` is a finding here and not a column there. Reporting it
    as an ignored, unsupported symptom while ranking on it would be a lie about what was used.
    """
    base = get_knowledge_base()
    understood: set[str] = set()
    findings = []
    for entry in raw_entries:
        found = base.finding_for(entry)
        if found is None:
            continue
        understood.add(normalize(entry))
        findings.append(found)
    # Duplicates would count one finding twice in the product, so each is used once.
    return rank(list(dict.fromkeys(findings)), knowledge_base=base), understood


def differential_fields(ranking: Ranking) -> dict[str, object]:
    """The knowledge-base part of a prediction response."""
    return {
        "differential": [
            DifferentialItem(
                condition=candidate.condition.name,
                probability=candidate.probability,
                rank=candidate.rank,
                icd10=candidate.condition.icd10,
                sources=list(candidate.condition.sources),
                supported_by=[name.replace("_", " ") for name in candidate.supported_by],
            )
            for candidate in ranking.candidates
        ],
        "enough_information": ranking.enough_information,
        "ask_about": [FollowUpQuestion(id=finding.id, question=finding.question) for finding in ranking.ask_about],
        "ranking_notice": ranking.reason,
    }


def _stored_ranking(fields: dict[str, object]) -> dict[str, object]:
    """The same fields as plain JSON, so reading an assessment back shows what it actually answered.

    The relational candidate table can only hold conditions that exist in the catalogue, and the
    knowledge base knows ninety, so the audit record carries the whole ranking.
    """
    differential = fields["differential"]
    ask_about = fields["ask_about"]
    assert isinstance(differential, list)
    assert isinstance(ask_about, list)
    return {
        "differential": [item.model_dump() for item in differential],
        "enough_information": fields["enough_information"],
        "ask_about": [item.model_dump() for item in ask_about],
        "ranking_notice": fields["ranking_notice"],
    }


def _candidate_rows(db: Session, result_id: uuid.UUID, ranking: Ranking) -> list[PredictionCandidate]:
    """Rows for the ranked conditions the catalogue also knows, renumbered to stay contiguous.

    A condition the knowledge base ranks but the catalogue has never heard of cannot be stored
    here — the foreign key is to `conditions` — so it is dropped from the relational view and kept
    only in the inference log. The ranks are then reassigned, because the table requires them to be
    unique and positive, and a gap would misreport how many candidates there were.
    """
    if not ranking.candidates:
        return []
    names = {normalize(candidate.condition.name) for candidate in ranking.candidates}
    known = {
        row.normalized_name: row.id
        for row in db.scalars(select(Condition).where(Condition.normalized_name.in_(names))).all()
    }
    rows: list[PredictionCandidate] = []
    for candidate in ranking.candidates:
        condition_id = known.get(normalize(candidate.condition.name))
        if condition_id is None:
            continue
        rows.append(
            PredictionCandidate(
                prediction_result_id=result_id,
                condition_id=condition_id,
                rank=len(rows) + 1,
                score=None,
                probability=candidate.probability,
                explanation=(
                    "Supported by " + ", ".join(name.replace("_", " ") for name in candidate.supported_by)
                    if candidate.supported_by
                    else None
                ),
            )
        )
    return rows


def _resolve(db: Session, label: str) -> tuple[Condition | None, ConditionAlias | None]:
    """Find the catalogue condition a label names, by alias first and then by name."""
    alias = db.scalar(
        select(ConditionAlias).where(
            ConditionAlias.normalized_alias == normalize(label), ConditionAlias.is_active.is_(True)
        )
    )
    if alias is not None:
        return db.get(Condition, alias.condition_id), alias
    return db.scalar(select(Condition).where(Condition.normalized_name == normalize(label))), None


def _replayed_ranking(stored: dict[str, object]) -> dict[str, object]:
    """Rebuild the response fields from an inference log written by an earlier request."""
    differential = stored.get("differential") or []
    ask_about = stored.get("ask_about") or []
    assert isinstance(differential, list)
    assert isinstance(ask_about, list)
    return {
        "differential": [DifferentialItem.model_validate(item) for item in differential],
        # An assessment recorded before the knowledge base existed has no ranking at all; treating
        # that silence as "enough information" keeps the old rows readable without inventing one.
        "enough_information": bool(stored.get("enough_information", True)),
        "ask_about": [FollowUpQuestion.model_validate(item) for item in ask_about],
        "ranking_notice": str(stored.get("ranking_notice", "")),
    }


def _baseline(values: list[str], understood: set[str]) -> InferenceOutput | None:
    """Run the legacy classifier, tolerating input it has no column for.

    The classifier knows 132 symptom columns and the knowledge base knows 61 findings under names
    of their own: plain `fever` is a finding here and not a column there. Letting the classifier's
    vocabulary reject the request would mean the knowledge base never got to answer — so it is
    allowed to fail, and only a request that *nothing* recognises is refused.
    """
    try:
        return infer(values)
    except NoRecognizedSymptomsError:
        if not understood:
            raise
        return None


def predict_and_persist(db: Session, payload: PredictionRequest) -> PredictionResponse:
    request_id = str(uuid.uuid4())
    values = payload.symptoms or [payload.symptom_text or ""]
    assessment = create_shell(db, payload.session_identifier, payload.source, payload.disclaimer_acknowledged)
    assessment.raw_input = ", ".join(values)
    raw_entries = [x.strip() for value in values for x in value.split(",") if x.strip()]
    # The knowledge base is what answers now. The legacy classifier still runs, because every
    # published number in this project is measured against it and `raw_model_label` is what the
    # baseline comparison needs — but it no longer decides what the person is told. It is the thing
    # that answered AIDS for a fever.
    ranking, understood = rank_conditions(raw_entries)
    output = _baseline(values, understood)
    leader = ranking.candidates[0].condition.name if ranking.candidates else None
    reported = leader if (ranking.enough_information and leader) else None
    condition, alias = _resolve(db, reported) if reported else (None, None)
    matches = output.matches if output else None
    recognized_models = {normalize(x): x for x in (matches.recognized if matches else [])}
    symptoms = {x.normalized_name: x for x in db.scalars(select(Symptom)).all()}
    unknown: list[str] = []
    duplicates: list[str] = []
    seen: set[str] = set()
    for order, raw in enumerate(raw_entries):
        key = normalize(raw)
        symptom = symptoms.get(key)
        suggestion = matches.suggestions.get(raw) if matches else None
        recognized = key in recognized_models or key in understood or symptom is not None
        if not recognized:
            unknown.append(raw)
        elif key in seen:
            duplicates.append(raw)
        seen.add(key)
        db.add(
            AssessmentSymptom(
                assessment_id=assessment.id,
                symptom_id=symptom.id if symptom else None,
                raw_text=raw,
                normalized_text=key,
                source=AssessmentSymptomSource.USER,
                is_recognized=recognized,
                input_order=order,
                suggested_correction=suggestion,
            )
        )
    status = "partial_match" if unknown else ("success" if condition else "condition_not_mapped")
    if not ranking.enough_information:
        status = "not_enough_information"
    # "none" rather than a blank: an assessment the baseline could not take part in is a different
    # thing from one where it was never asked, and the audit trail should tell them apart.
    model_version = output.model_version if output else "none"
    dataset_version = output.dataset_version if output else "none"
    duration = output.duration_ms if output else 0.0
    # Without a baseline vector, what the request actually used is the findings the ranking used.
    feature_count = output.input_feature_count if output else len(ranking.findings_used)
    result = PredictionResult(
        assessment_id=assessment.id,
        predicted_condition_id=condition.id if condition else None,
        result_status=PredictionResultStatus.COMPLETED,
        insufficient_information=not ranking.enough_information,
        raw_model_output=output.raw_label if output else None,
        resolved_alias=alias.alias if alias else None,
        model_version_text=model_version,
        dataset_version_text=dataset_version,
        inference_duration_ms=duration,
    )
    db.add(result)
    db.flush()
    fields = differential_fields(ranking)
    for row in _candidate_rows(db, result.id, ranking):
        db.add(row)
    db.add(
        InferenceLog(
            assessment_id=assessment.id,
            request_id=request_id,
            duration_ms=duration,
            input_feature_count=feature_count,
            output_json={"result_status": status, **_stored_ranking(fields)},
            succeeded=True,
            raw_model_label=output.raw_label if output else None,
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
        # The leader of the ranking, or nothing — never the classifier's guess.
        predicted_condition=reported,
        raw_model_label=output.raw_label if output else None,
        canonical_condition=condition.name if condition else None,
        canonical_condition_id=condition.id if condition else None,
        resolved_alias=alias.alias if alias else None,
        recognized_symptoms=[
            raw.replace("_", " ").replace(".1", "")
            for raw in dict.fromkeys(raw_entries)
            if normalize(raw) not in {normalize(x) for x in unknown}
        ],
        unknown_symptoms=unknown,
        duplicate_symptoms=duplicates,
        suggestions=matches.suggestions if matches else {},
        safety_messages=SAFETY_MESSAGES,
        model={"name": "Baseline SVC", "version": model_version},
        dataset={"name": "Symptom CSV", "version": dataset_version},
        input_feature_count=feature_count,
        condition_details=details if ranking.enough_information else None,
        generated_at=datetime.now(UTC),
        **fields,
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
    replayed = _replayed_ranking(log.output_json if log else {})
    # The stored flag is what the request decided at the time; the column is the same decision, and
    # is what a reader without an inference log has to go on.
    enough = bool(replayed["enough_information"]) and not result.insufficient_information
    replayed["enough_information"] = enough
    return PredictionResponse(
        assessment_id=assessment.id,
        request_id=log.request_id if log else "",
        result_status=(log.output_json.get("result_status", "success") if log else "success"),
        predicted_condition=(condition.name if condition else result.raw_model_output) if enough else None,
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
        condition_details=condition_detail(db, condition.id) if condition and enough else None,
        generated_at=result.created_at,
        **replayed,
    )
