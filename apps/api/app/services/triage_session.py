"""One triage: a complaint and its answers in, a recorded decision and plain words out.

This is the join between the four things built separately — the interview's transcript, the
red-flag engine, the retrained classifier and the grounded explanation — and it exists so that the
order they run in is written down in one place rather than assembled differently by each caller.

The order is the fusion rule's (ADR 0013): rules first, then the classifier over the part of the
presentation it can read, then the level. The explanation comes last and changes nothing.

Two things about the recording. It happens **after** the decision and cannot affect it, and what is
stored is the decision rather than the words: the level, what fired, and the summary. A model's
sentence is not a clinical record — it is a rendering of one, reproducible from the stored rules
and the corpus version, and storing it would invite someone to treat it as the finding.
"""

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.llm.gateway import Gateway
from app.models.assessment import Assessment, AssessmentStatus, TriageResult, UrgencyLevel
from app.services.interview import Audience, Transcript, next_turn
from app.services.symptom_vocabulary import MappedSymptoms, get_vocabulary
from app.services.triage import RedFlagAssessment
from app.services.triage_explanation import Explained, explain_triage
from app.services.triage_pipeline import ConditionRanker, PipelineConfig, PipelineResult
from app.services.triage_pipeline import run as run_pipeline
from app.services.triage_rules import Ruleset, get_ruleset

logger = logging.getLogger(__name__)

__all__ = ["Triaged", "record_triage", "run_triage"]

#: The arm the clinic runs: rules and model together, without safety-netting on unanswered
#: emergency rules. E1 measured that arm; changing it is an experiment, not a setting.
CLINIC_CONFIG = PipelineConfig(
    name="rules_and_model",
    description="Red-flag rules first, then the calibrated classifier's differential.",
)


@dataclass(frozen=True, slots=True)
class Triaged:
    """Everything one triage produced: the decision, the words for it, and what was not asked."""

    result: PipelineResult
    explanation: Explained
    #: What the rules made of the answers. None only when the pipeline ran without them.
    red_flags: RedFlagAssessment | None
    #: The classifier's column names for this presentation, and what it had no column for.
    symptoms: MappedSymptoms
    #: Every symptom recorded as present, in the vocabulary's own names — what the classifier saw
    #: and what it has no column for, together. Surveillance counts from this, not from the
    #: classifier's columns, because a syndrome is defined over symptoms and not over features.
    present: frozenset[str]
    #: Questions that could still change the answer and were not asked — because the interview
    #: stopped, or because this audience cannot answer them.
    unanswered: tuple[str, ...]
    #: True only when the interview was taken to exhaustion, so an unasked symptom counts as absent.
    history_is_complete: bool
    ruleset_version: str
    #: Set when the decision was recorded; None when it was not.
    assessment_id: uuid.UUID | None = None

    @property
    def level(self) -> UrgencyLevel:
        return self.result.level


def run_triage(
    transcript: Transcript,
    *,
    gateway: Gateway | None = None,
    ranker: ConditionRanker | None = None,
    audience: Audience = Audience.PATIENT,
    ruleset: Ruleset | None = None,
    history_is_complete: bool | None = None,
    config: PipelineConfig = CLINIC_CONFIG,
) -> Triaged:
    """Decide, then explain. A pure function of the transcript, the ruleset and the classifier.

    `history_is_complete` is normally worked out by replaying the interview: it is true only when
    every question that could change the answer was asked and answered, which is the one state in
    which an unasked symptom may be read as absent (ADR 0017). A caller that already knows may
    pass it, and nothing else about the transcript is re-interpreted here.
    """
    rules = ruleset or get_ruleset()
    turn = next_turn(transcript, audience=audience, ruleset=rules)
    complete = turn.history_is_complete if history_is_complete is None else history_is_complete

    presentation = transcript.presentation(history_is_complete=complete)
    symptoms = get_vocabulary().columns_for(presentation.symptoms)
    result = run_pipeline(
        presentation,
        config,
        ranker,
        ruleset=rules,
        model_symptoms=list(symptoms.columns),
    )
    explanation = explain_triage(result, gateway=gateway)

    unanswered = tuple(
        question.key
        for question in (result.red_flags.questions if result.red_flags is not None else ())
        if question.key not in transcript.asked
    )
    return Triaged(
        result=result,
        explanation=explanation,
        red_flags=result.red_flags,
        symptoms=symptoms,
        present=frozenset(presentation.symptoms),
        unanswered=unanswered,
        history_is_complete=complete,
        ruleset_version=rules.version,
    )


def record_triage(
    db: Session,
    triaged: Triaged,
    *,
    session_identifier: str | None,
    source: str,
    disclaimer_acknowledged: bool,
) -> Assessment:
    """Store the decision — not the words — and return the assessment it belongs to.

    `matched_rules` keeps each fired rule's id, title, level and source, so a decision can be read
    back and understood after the rule file has moved on. The explanation is deliberately not
    stored: it is a rendering of this record, not part of it.
    """
    assessment = Assessment(
        session_identifier=session_identifier,
        status=AssessmentStatus.COMPLETED,
        started_at=datetime.now(UTC),
        completed_at=datetime.now(UTC),
        input_source=source,
        disclaimer_acknowledged=disclaimer_acknowledged,
    )
    db.add(assessment)
    db.flush()
    db.add(
        TriageResult(
            assessment_id=assessment.id,
            urgency_level=triaged.level,
            triggered=bool(triaged.red_flags is not None and triaged.red_flags.triggered),
            summary=triaged.result.summary(),
            matched_rules=triaged.red_flags.matched_rules() if triaged.red_flags is not None else [],
        )
    )
    db.flush()
    return assessment


def unanswered_questions(triaged: Triaged, limit: int = 6) -> Sequence[str]:
    """The most urgent questions still open, for a clinician reading the result."""
    return triaged.unanswered[:limit]
