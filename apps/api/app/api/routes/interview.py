"""The adaptive symptom interview, one turn at a time.

One endpoint answers both "start an interview" and "here is the next answer", because those are
the same question asked of a transcript with nothing in it and a transcript with something in it.
Everything the next turn needs comes back in the reply, so nothing about a half-finished interview
is kept here.
"""

from fastapi import APIRouter, Depends, HTTPException
from fastapi import status as http_status

from app.api.deps import CurrentPrincipal, DbSession, LlmGateway, require_roles
from app.core.security import Role
from app.llm.gateway import Gateway
from app.schemas.interview import (
    ExtractionRead,
    InterviewQuestion,
    InterviewRequest,
    InterviewTurnRead,
    VocabularyRead,
)
from app.services import interview as interviewing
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
from app.services.triage import Question
from app.services.triage_rules import Ruleset, get_ruleset

router = APIRouter(prefix="/assistant/interview", tags=["assistant"])

PATIENT_CANNOT_MEASURE = (
    "Only clinical staff can take the clinician's interview, which asks for measurements such as "
    "blood pressure and respiratory rate."
)
PREAMBLE_NOTICE = "The sentence above the question was written by a local model; the question itself was not."


@router.get("/vocabulary", response_model=VocabularyRead)
def vocabulary(_: CurrentPrincipal) -> VocabularyRead:
    """Every symptom the interview can record. A name outside this list is never recorded."""
    ruleset = get_ruleset()
    return VocabularyRead(ruleset_version=ruleset.version, symptoms=dict(interviewing.vocabulary(ruleset)))


@router.post(
    "",
    response_model=InterviewTurnRead,
    dependencies=[Depends(require_roles(Role.PATIENT, Role.DOCTOR, Role.NURSE))],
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
    extraction = _extraction(payload, gateway, ruleset)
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


def _extraction(payload: InterviewRequest, gateway: Gateway, ruleset: Ruleset) -> Extraction:
    """Read the complaint, or re-check an earlier turn's reading of it.

    Re-reading the same complaint on every turn would put the interview at the mercy of a model
    that answers differently the second time: a symptom that appeared on turn one and not on turn
    four would silently un-answer a rule mid-interview. So the reading is done once and handed
    back, and what comes back is checked against the vocabulary again rather than trusted.
    """
    if payload.extraction is not None:
        return given_extraction(payload.extraction.present, payload.extraction.denied, ruleset=ruleset)
    if not payload.complaint.strip():
        return Extraction()
    return extract_complaint(gateway, payload.complaint, ruleset=ruleset, age_years=payload.age_years)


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
        extraction=ExtractionRead(
            present=list(turn.transcript.extraction.present),
            denied=list(turn.transcript.extraction.denied),
            unrecognised=list(turn.transcript.extraction.unrecognised),
            contradictory=list(turn.transcript.extraction.contradictory),
            backend=turn.transcript.extraction.backend,
            model=turn.transcript.extraction.model,
        ),
        cannot_ask=[_question_read(question) for question in turn.cannot_ask],
        questions_asked=turn.transcript.questions_asked,
        questions_remaining=max(interviewing.MAX_QUESTIONS - turn.transcript.questions_asked, 0),
        notice=" ".join(notices),
    )


def _question_read(question: Question) -> InterviewQuestion:
    return InterviewQuestion(
        key=question.key,
        text=question.text,
        level=question.level,
        rule_ids=list(question.rule_ids),
        kind=question.key.partition(":")[0],
    )
