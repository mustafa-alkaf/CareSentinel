"""The adaptive symptom interview, one turn at a time.

One endpoint answers both "start an interview" and "here is the next answer", because those are
the same question asked of a transcript with nothing in it and a transcript with something in it.
Everything the next turn needs comes back in the reply, so nothing about a half-finished interview
is kept here.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from fastapi import status as http_status

from app.api.deps import AssistantRateLimit, CurrentPrincipal, DbSession, LlmGateway, SymptomRanker, require_roles
from app.core.security import Role
from app.core.time import utc_now
from app.knowledge.corpus import Passage
from app.llm.gateway import Gateway
from app.schemas.interview import (
    ExtractionRead,
    InterviewQuestion,
    InterviewRequest,
    InterviewTurnRead,
    VocabularyRead,
)
from app.schemas.knowledge import PassageRead
from app.schemas.triage import CandidateRead, ExplanationRead, TriageRead, TriageRequest
from app.services import interview as interviewing
from app.services import surveillance
from app.services.clinical_views import red_flag_view
from app.services.interview import (
    Audience,
    Extraction,
    InterviewTurn,
    Reply,
    Transcript,
    extract_complaint,
    given_extraction,
    next_turn,
)
from app.services.scheduling import local_date
from app.services.triage import Question
from app.services.triage_rules import Ruleset, get_ruleset
from app.services.triage_session import Triaged, record_triage, run_triage, unanswered_questions

router = APIRouter(prefix="/assistant/interview", tags=["assistant"])

PATIENT_CANNOT_MEASURE = (
    "Only clinical staff can take the clinician's interview, which asks for measurements such as "
    "blood pressure and respiratory rate."
)
PREAMBLE_NOTICE = "The sentence above the question was written by a local model; the question itself was not."


@router.get(
    "/vocabulary",
    response_model=VocabularyRead,
    dependencies=[Depends(require_roles(Role.PATIENT, Role.DOCTOR, Role.NURSE))],
)
def vocabulary() -> VocabularyRead:
    """Every symptom the interview can record. A name outside this list is never recorded."""
    ruleset = get_ruleset()
    return VocabularyRead(ruleset_version=ruleset.version, symptoms=dict(interviewing.vocabulary(ruleset)))


@router.post(
    "",
    response_model=InterviewTurnRead,
    dependencies=[Depends(require_roles(Role.PATIENT, Role.DOCTOR, Role.NURSE)), AssistantRateLimit],
)
def turn(
    payload: InterviewRequest, principal: CurrentPrincipal, db: DbSession, gateway: LlmGateway
) -> InterviewTurnRead:
    """Work out what to ask next, given everything said so far.

    `db` is taken for the gateway's own recording of the calls it makes, not to store the
    interview: nothing here is written to a table.
    """
    if payload.audience is Audience.CLINICIAN and not principal.has_any_role(Role.DOCTOR, Role.NURSE):
        # Not a formality. The clinician interview asks for a respiratory rate and a systolic blood
        # pressure, and a patient answering those from memory, or from a guess, feeds the rules a
        # number nobody measured — which is worse than the rule staying undecided.
        raise HTTPException(status_code=http_status.HTTP_403_FORBIDDEN, detail=PATIENT_CANNOT_MEASURE)

    ruleset = get_ruleset()
    extraction = _extraction(payload, gateway)
    transcript = Transcript(
        complaint=payload.complaint.strip(),
        age_years=payload.age_years,
        extraction=extraction,
        replies=tuple(Reply(key=reply.key, answer=reply.answer, value=reply.value) for reply in payload.replies),
    )
    return _turn_read(
        next_turn(transcript, audience=payload.audience, ruleset=ruleset, gateway=gateway),
        ruleset=ruleset,
    )


def _extraction(payload: InterviewRequest, gateway: Gateway) -> Extraction:
    """Read the complaint, or re-check an earlier turn's reading of it.

    Re-reading the same complaint on every turn would put the interview at the mercy of a model
    that answers differently the second time: a symptom that appeared on turn one and not on turn
    four would silently un-answer a rule mid-interview. So the reading is done once and handed
    back, and what comes back is checked against the vocabulary again rather than trusted.
    """
    if payload.extraction is not None:
        return given_extraction(payload.extraction.present, payload.extraction.denied)
    if not payload.complaint.strip():
        return Extraction()
    return extract_complaint(gateway, payload.complaint, age_years=payload.age_years)


def _turn_read(turn: InterviewTurn, *, ruleset: Ruleset) -> InterviewTurnRead:
    notices = [
        notice
        for notice, applies in (
            (interviewing.offline_notice(), bool(turn.transcript.complaint) and not turn.transcript.extraction.is_real),
            (PREAMBLE_NOTICE, bool(turn.preamble)),
        )
        if applies
    ]
    return InterviewTurnRead(
        question=_question_read(turn.question) if turn.question else None,
        preamble=turn.preamble,
        finished=turn.finished,
        stop_reason=turn.stop_reason.value if turn.stop_reason else None,
        history_is_complete=turn.history_is_complete,
        red_flags=red_flag_view(turn.assessment, ruleset),
        extraction=_extraction_read(turn.transcript.extraction),
        cannot_ask=[_question_read(question) for question in turn.cannot_ask],
        questions_asked=turn.transcript.questions_asked,
        questions_remaining=max(interviewing.MAX_QUESTIONS - turn.transcript.questions_asked, 0),
        notice=" ".join(notices),
    )


def _extraction_read(extraction: Extraction) -> ExtractionRead:
    return ExtractionRead(
        present=list(extraction.present),
        denied=list(extraction.denied),
        unrecognised=list(extraction.unrecognised),
        contradictory=list(extraction.contradictory),
        backend=extraction.backend,
        model=extraction.model,
    )


def _question_read(question: Question) -> InterviewQuestion:
    return InterviewQuestion(
        key=question.key,
        text=question.text,
        level=question.level,
        rule_ids=list(question.rule_ids),
        kind=question.key.partition(":")[0],
    )


@router.post(
    "/decide",
    response_model=TriageRead,
    dependencies=[Depends(require_roles(Role.PATIENT, Role.DOCTOR, Role.NURSE)), AssistantRateLimit],
)
def decide(
    payload: TriageRequest,
    principal: CurrentPrincipal,
    db: DbSession,
    gateway: LlmGateway,
    ranker: SymptomRanker,
) -> TriageRead:
    """Turn a finished interview into a triage decision, and explain it.

    The rules run first and can only raise the level; the classifier then answers from its whole
    differential rather than its top guess; the explanation comes last and changes nothing
    (ADR 0013). The decision is recorded — the level, what fired and the summary — and the words are not.
    """
    if payload.audience is Audience.CLINICIAN and not principal.has_any_role(Role.DOCTOR, Role.NURSE):
        raise HTTPException(status_code=http_status.HTTP_403_FORBIDDEN, detail=PATIENT_CANNOT_MEASURE)

    ruleset = get_ruleset()
    extraction = _extraction(payload, gateway)
    transcript = Transcript(
        complaint=payload.complaint.strip(),
        age_years=payload.age_years,
        extraction=extraction,
        replies=tuple(Reply(key=reply.key, answer=reply.answer, value=reply.value) for reply in payload.replies),
    )
    triaged = run_triage(
        transcript,
        gateway=gateway,
        ranker=ranker,
        audience=payload.audience,
        ruleset=ruleset,
        history_is_complete=payload.history_is_complete,
    )
    assessment = record_triage(
        db,
        triaged,
        session_identifier=payload.session_identifier,
        source=payload.source,
        disclaimer_acknowledged=payload.disclaimer_acknowledged,
    )
    # Counted before the commit, so the count and the decision land together. An interview is
    # anonymous, so what is counted is a syndrome, an age band and a level — there is nobody in it
    # to de-identify later (see app/services/surveillance.py).
    surveillance.store(
        db,
        surveillance.count_triage(
            assessment_id=assessment.id,
            symptoms=triaged.present,
            urgency=triaged.level,
            on=local_date(utc_now()),
            age_years=payload.age_years,
        ),
    )
    # Committed here, and nowhere deeper: `record_triage` flushes so that it can return the row it
    # built, and a flush alone is thrown away when the request's session is closed — which would
    # leave this reply naming an assessment id that is in no table.
    db.commit()
    return _triage_read(triaged, extraction, assessment_id=assessment.id, ruleset=ruleset)


def _triage_read(triaged: Triaged, extraction: Extraction, *, assessment_id: uuid.UUID, ruleset: Ruleset) -> TriageRead:
    explained = triaged.explanation
    return TriageRead(
        assessment_id=assessment_id,
        level=triaged.level,
        decided_by=triaged.result.decided_by,
        summary=triaged.result.summary(),
        explanation=ExplanationRead(
            text=explained.explanation,
            written_by_model=explained.written_by_model,
            withheld=explained.withheld.value if explained.withheld else None,
            citations=[_passage_read(passage) for passage in explained.citations],
            unsupported_numbers=list(explained.unsupported_numbers),
            support=round(explained.support, 3),
            needs_review=explained.needs_review,
            warnings=list(explained.warnings),
            corpus_version=explained.corpus_version,
            backend=explained.backend,
            model=explained.model,
            duration_ms=round(explained.duration_ms, 1),
        ),
        red_flags=red_flag_view(triaged.red_flags, ruleset) if triaged.red_flags is not None else None,
        differential=[
            CandidateRead(
                label=candidate.label, probability=round(candidate.probability, 4), rank=candidate.rank, urgency=level
            )
            for candidate, level in triaged.result.differential
        ],
        abstained=triaged.result.abstained,
        safety_netted=triaged.result.safety_netted,
        extraction=_extraction_read(extraction),
        unmapped_symptoms=list(triaged.symptoms.unmapped),
        unanswered=list(unanswered_questions(triaged)),
        history_is_complete=triaged.history_is_complete,
        ruleset_version=triaged.ruleset_version,
        notice=ruleset.notice,
    )


def _passage_read(passage: Passage) -> PassageRead:
    return PassageRead(
        reference=passage.reference,
        kind=passage.kind,
        title=passage.title,
        body=passage.body,
        citation=passage.citation,
        path=passage.path,
        source_version=passage.source_version,
        origin=passage.origin,
        tags=list(passage.tags),
    )
