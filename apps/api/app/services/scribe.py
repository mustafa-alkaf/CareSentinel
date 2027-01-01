"""The scribe: rough notes in, a draft SOAP note and candidate codes out, nothing saved.

A doctor types or dictates "cough 3/7, no fever, chest clear, prob viral, fluids and review if
worse" and has to turn it into a structured note and a billable code. That is clerical work a model
does well, and it is clerical work with two dangerous edges.

The first is **the note itself**, which becomes part of the clinical record the moment it is
signed. A model reorganising rough notes into subjective, objective, assessment and plan is
rearranging what the doctor said; a model *completing* them — adding an observation nobody made, a
blood pressure nobody took — is writing a record. So every number in the draft must appear in the
rough notes or in the observations already recorded for the visit, and a draft that states one
that does not is discarded rather than flagged. The doctor would be the one signing it.

The second is **the code**. An ICD-10 code is a claim about a diagnosis, it goes on a bill, and
a plausible-looking code that does not exist — or exists as a category heading rather than a
diagnosis — is the easiest thing in this domain for a model to produce. So a suggested code is
never taken on trust: it is looked up in `icd10_codes`, dropped if it is not there or is not
billable, and the description shown is **the table's**, never the model's wording of it. A code the
model described as "acute bronchitis" that the table calls something else is shown as the table
calls it.

**Nothing here writes anything.** The draft is returned, the doctor edits it, and saving goes
through the ordinary notes and diagnoses endpoints under their own rules — which is also where the
append-only record and the signature live ([ADR 0009](../../../../docs/adr/0009-clinical-record-is-append-only.md)).
A scribe that saved its own draft would be a model writing in the record.
"""

import json
import logging
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.knowledge.answering import unsupported_numbers
from app.llm.gateway import Gateway
from app.llm.stub import STUB_NOTICE, responder
from app.llm.types import Generation, LlmError, Message, Task
from app.models.clinical import Encounter, Icd10Code, VitalSigns
from app.services import clinical

logger = logging.getLogger(__name__)

__all__ = ["Drafted", "ScribeDraft", "SuggestedCode", "Withheld", "draft_note"]

#: The most codes a draft offers. A doctor choosing between four is choosing; one choosing between
#: twelve is reading a list, and the point of suggesting at all is to save that reading.
CODES_SUGGESTED = 4

#: Longest rough note accepted. Long enough for a full consultation; short enough that a pasted
#: document cannot become the prompt.
MAX_NOTES_CHARACTERS = 6000

SYSTEM_PROMPT = """You rewrite a doctor's rough notes from a consultation as a structured SOAP \
note. You are a scribe: you organise what they wrote and you add nothing to it.

Rules you must follow:
- Use only what the rough notes and the recorded observations say. Never add a symptom, a finding, \
an observation or a history that is not there.
- Never state a number — an observation, a dose, a duration, a date — that does not appear in what \
you were given. Copy numbers exactly as they are written.
- Put each part where it belongs. Subjective: what the patient reported. Objective: what was \
examined or measured. Assessment: what the doctor concluded. Plan: what was decided. Leave a \
section empty rather than filling it with something from another section.
- Expand the doctor's shorthand into plain clinical English, keeping their meaning exactly. "3/7" \
is three days. Do not soften, strengthen, or reinterpret a finding.
- Suggest up to four ICD-10-CM codes for the assessment, most likely first, with the code as you \
believe it is written. Suggest nothing if the notes do not support a diagnosis.
- This is a draft for a doctor to edit and sign. It is not a record, and you are not deciding \
anything."""


class ScribeDraft(BaseModel):
    """The shape a model must answer in. Its JSON Schema constrains the model's decoding."""

    subjective: str = Field(default="", description="What the patient reported", max_length=4000)
    objective: str = Field(default="", description="What was examined or measured", max_length=4000)
    assessment: str = Field(default="", description="What the doctor concluded", max_length=4000)
    plan: str = Field(default="", description="What was decided", max_length=4000)
    codes: list[str] = Field(default_factory=list, description="Candidate ICD-10-CM codes, most likely first")


class Withheld(StrEnum):
    """Why a draft was not returned. The doctor writes the note themselves, as before."""

    #: Nothing was typed, so there was nothing to organise and no model call.
    NOTHING_TO_ORGANISE = "nothing_to_organise"
    #: The model could not be reached, or never produced a valid answer.
    MODEL_FAILED = "model_failed"
    #: The draft stated a number that appears in neither the notes nor the recorded observations.
    INVENTED_A_NUMBER = "invented_a_number"
    #: The model returned an empty note: nothing to show, and nothing wrong either.
    NOTHING_WRITTEN = "nothing_written"


@dataclass(frozen=True, slots=True)
class SuggestedCode:
    """One candidate diagnosis code, as the ICD-10-CM table has it."""

    code: str
    description: str
    billable: bool
    #: Where the model put it in its own ordering, from 1.
    rank: int


@dataclass(frozen=True, slots=True)
class Drafted:
    """A draft note, the codes that survived lookup, and what was thrown away."""

    subjective: str
    objective: str
    assessment: str
    plan: str
    codes: tuple[SuggestedCode, ...]
    #: Codes the model suggested that the table does not hold, or holds only as a heading. Shown so
    #: that a gap in the imported release looks like a gap rather than like a model that stayed
    #: quiet.
    rejected_codes: tuple[str, ...]
    #: True only when a language model organised this. False for the offline scribe, which hands
    #: the notes back unchanged, and for a draft that was discarded.
    written_by_model: bool
    withheld: Withheld | None
    invented_numbers: tuple[str, ...]
    #: What the model was given, so a clinician can see the draft beside its source.
    notes: str
    observations: str
    backend: str
    model: str
    duration_ms: float

    @property
    def empty(self) -> bool:
        return not any((self.subjective, self.objective, self.assessment, self.plan))

    @property
    def warnings(self) -> tuple[str, ...]:
        messages: list[str] = []
        if self.withheld is Withheld.INVENTED_A_NUMBER:
            listed = ", ".join(self.invented_numbers)
            messages.append(
                f"A draft was written and discarded: it stated {listed}, which appears in neither "
                "your notes nor the recorded observations. Nothing has been saved either way."
            )
        elif self.backend == "stub":
            messages.append(
                "No language model is installed, so your notes are returned unchanged in the "
                f"subjective section rather than organised. {STUB_NOTICE}"
            )
        if self.rejected_codes:
            listed = ", ".join(self.rejected_codes)
            messages.append(
                f"These suggested codes are not billable ICD-10-CM codes in this release and were dropped: {listed}."
            )
        if self.withheld is not Withheld.NOTHING_TO_ORGANISE:
            messages.append("This is a draft. Nothing is saved until you edit it and sign it.")
        return tuple(messages)


def draft_note(
    db: Session,
    gateway: Gateway | None,
    encounter: Encounter,
    notes: str,
    *,
    codes: int = CODES_SUGGESTED,
) -> Drafted:
    """Organise rough notes into a draft, and look up every code it suggests. Saves nothing.

    Never raises. A draft that cannot be produced, or cannot be checked against its own source,
    leaves the doctor exactly where they started: with what they typed.
    """
    started = time.perf_counter()
    text = " ".join(notes.split())[:MAX_NOTES_CHARACTERS]
    observations = _observations(clinical.latest_vitals(db, encounter.patient_id), encounter)

    def without(reason: Withheld, *, backend: str = "", model: str = "", numbers: Sequence[str] = ()) -> Drafted:
        return Drafted(
            subjective=text if reason is Withheld.MODEL_FAILED else "",
            objective="",
            assessment="",
            plan="",
            codes=(),
            rejected_codes=(),
            written_by_model=False,
            withheld=reason,
            invented_numbers=tuple(numbers),
            notes=text,
            observations=observations,
            backend=backend,
            model=model,
            duration_ms=(time.perf_counter() - started) * 1000,
        )

    if not text:
        return without(Withheld.NOTHING_TO_ORGANISE)
    if gateway is None:
        return without(Withheld.MODEL_FAILED, backend="stub")

    try:
        reply = gateway.ask(
            Task.SCRIBE_NOTE,
            (Message("system", SYSTEM_PROMPT), Message("user", _prompt(text, observations))),
            ScribeDraft,
            max_tokens=900,
        )
    except LlmError as error:
        logger.warning("note_not_drafted", extra={"code": error.code}, exc_info=True)
        return without(Withheld.MODEL_FAILED, backend="stub")

    backend, model = reply.completion.backend, reply.completion.model
    draft = reply.value
    sections = {
        "subjective": " ".join(draft.subjective.split()),
        "objective": " ".join(draft.objective.split()),
        "assessment": " ".join(draft.assessment.split()),
        "plan": " ".join(draft.plan.split()),
    }
    if not any(sections.values()):
        return without(Withheld.NOTHING_WRITTEN, backend=backend, model=model)

    # The source is everything the doctor wrote plus everything the visit already recorded. A
    # figure outside both was added by the model, and the doctor would be the one signing it.
    source = _Source(f"{text}\n{observations}")
    if numbers := unsupported_numbers(" ".join(sections.values()), (source,)):
        logger.warning("draft_invented_a_number", extra={"numbers": list(numbers)})
        return without(Withheld.INVENTED_A_NUMBER, backend=backend, model=model, numbers=numbers)

    kept, rejected = _codes(db, draft.codes, codes)
    return Drafted(
        **sections,
        codes=kept,
        rejected_codes=rejected,
        # The offline scribe answers through this same path: it returns the notes unchanged, which
        # passes every gate because there is nothing in it that was not in the source. That is the
        # right outcome and it is reached without a special case — but it is not a model writing,
        # and a screen must not say it was.
        written_by_model=backend != "stub",
        withheld=None,
        invented_numbers=(),
        notes=text,
        observations=observations,
        backend=backend,
        model=model,
        duration_ms=(time.perf_counter() - started) * 1000,
    )


@dataclass(frozen=True, slots=True)
class _Source:
    """The rough notes and the recorded observations, as one thing to check numbers against."""

    body: str

    @property
    def reference(self) -> str:
        return "scribe:source"

    @property
    def text(self) -> str:
        return self.body


def _codes(db: Session, suggested: Sequence[str], limit: int) -> tuple[tuple[SuggestedCode, ...], tuple[str, ...]]:
    """Look every suggested code up, keep the billable ones, and use the table's own description.

    A code is a claim that goes on a bill. The model's spelling of it is a guess and its wording of
    what it means is another guess; the table is the authority for both.
    """
    kept: list[SuggestedCode] = []
    rejected: list[str] = []
    for raw in dict.fromkeys(suggested):
        cleaned = re.sub(r"[^A-Z0-9.]", "", raw.strip().upper())
        found = db.get(Icd10Code, cleaned) if cleaned else None
        if found is None or not found.billable:
            rejected.append(raw.strip() or raw)
            continue
        kept.append(
            SuggestedCode(
                code=found.code,
                description=found.long_description,
                billable=found.billable,
                rank=len(kept) + 1,
            )
        )
        if len(kept) == limit:
            break
    return tuple(kept), tuple(rejected)


def _observations(vitals: VitalSigns | None, encounter: Encounter) -> str:
    """What the visit has already measured, in the words a note would use for it."""
    if vitals is None or vitals.entered_in_error:
        return ""
    parts = [
        f"blood pressure {vitals.systolic_bp}/{vitals.diastolic_bp} mmHg" if vitals.systolic_bp else "",
        f"heart rate {vitals.heart_rate}" if vitals.heart_rate else "",
        f"respiratory rate {vitals.respiratory_rate}" if vitals.respiratory_rate else "",
        f"oxygen saturation {vitals.spo2}%" if vitals.spo2 is not None else "",
        f"temperature {vitals.temperature_c}°C" if vitals.temperature_c is not None else "",
        f"NEWS2 {vitals.news2_score}" if vitals.news2_score is not None else "",
    ]
    recorded = ", ".join(part for part in parts if part)
    return f"Recorded this visit: {recorded}." if recorded else ""


def _prompt(notes: str, observations: str) -> str:
    """The observations, then the notes. The marker format is the offline scribe's too."""
    measured = f"RECORDED OBSERVATIONS: {observations}\n\n" if observations else ""
    return f"{measured}ROUGH NOTES: {notes}\n\nWrite the draft."


# One line, not DOTALL: the notes are whitespace-normalised to a single line before they reach the
# prompt, and matching across lines would swallow the instruction that follows them.
_NOTES = re.compile(r"^ROUGH NOTES: (?P<text>.*)$", re.MULTILINE)


@responder(Task.SCRIBE_NOTE)
def _offline_draft(request: Generation) -> str:
    """With no model installed, hand the notes back unchanged in the subjective section.

    Verbatim on purpose. A word-matcher cannot tell an examination finding from a symptom, and
    guessing which section a sentence belongs in would move a finding into a heading a doctor then
    signs. Returning the text unchanged organises nothing and misplaces nothing.
    """
    body = "\n\n".join(message.content for message in request.messages)
    found = _NOTES.search(body)
    return json.dumps(
        {
            "subjective": found.group("text").strip() if found else "",
            "objective": "",
            "assessment": "",
            "plan": "",
            "codes": [],
        }
    )
