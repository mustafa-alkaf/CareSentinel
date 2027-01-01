"""The pre-visit summary: a doctor's thirty seconds of reading, with every claim traceable.

A doctor opening the next patient in the queue has a record with allergies, a problem list, current
prescriptions, recent results and a few past visits in it. All of it matters and none of it is
quick to read, which is exactly the shape of problem a language model is good at — and exactly the
shape where a wrong sentence does damage, because a summary is read *instead of* the record.

So the grounding here works the same way as everywhere else in CareSentinel, over a different
source. For the reference assistant the sources are corpus passages retrieved for a question; for
the triage explanation they are passages the decision names; here they are **rows of this
patient's own record**, each with a reference that resolves — `allergy:<id>`, `result:<id>`. A
summary comes back with the facts it cites, and a clinician can open any of them.

Two gates are stricter here than in ADR 0016, and for one reason: the source is the record rather
than a corpus, so there is no legitimate paraphrase that introduces a number the record does not
hold.

1. **Every number must appear in the cited facts**, and a summary stating one that does not is
   refused rather than flagged. A dose, a result value or a blood pressure invented in a summary a
   doctor reads in place of the chart is the worst failure available in this system. Small
   counting numbers — "three active problems" — are ignored, as they are everywhere else.
2. **Nothing may be cited that was not given.** As everywhere.

And one addition: the facts carry **no identifiers**. No name, no date of birth, no record number
reaches the model, because the clinician already knows who they are looking at and the summary is
about the record rather than the person. That is not redaction after the event — those fields are
never assembled into a fact in the first place.

When a gate fires, or no model is installed, the structured half of the summary is shown on its
own. That half is not a degraded summary: it is the record, grouped, and it is what the screen
shows beside the narrative in any case.
"""

import json
import logging
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import StrEnum

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.knowledge.answering import lexical_support, unsupported_numbers
from app.llm.gateway import Gateway
from app.llm.stub import STUB_NOTICE, responder
from app.llm.types import Generation, LlmError, Message, Task
from app.models.clinical import AllergyStatus, VitalSigns
from app.models.identity import PatientProfile
from app.schemas.clinical import ClinicalSummary, RedFlagsRead, VitalSignsRead
from app.services import clinical, clinical_views
from app.services.scheduling import local_date

logger = logging.getLogger(__name__)

__all__ = ["Fact", "PreVisit", "Unusable", "facts_for", "summarise_before_visit"]

#: The most facts a model is shown, most important first. A record with sixty rows in it is a
#: record a summary cannot honestly cover in four sentences, and a long context is where a small
#: model starts attributing one patient's result to another's problem.
FACTS_SHOWN = 24

#: Below this share of the summary's wording appearing in the facts it cites, it is flagged for
#: review. Reported, never enforced.
SUPPORT_WARNING = 0.5

SYSTEM_PROMPT = """You write a short orientation note for a doctor about to see a patient, from \
rows of that patient's record. You do not diagnose, recommend, or decide anything.

Rules you must follow:
- Use only the facts you are given. You have no other source, and your own knowledge does not \
count.
- Put the reference of every fact you used in "citations", exactly as it is written after FACT. \
Cite nothing you did not use, and never invent a reference.
- Never state a number — a dose, a result, a blood pressure, a date — that does not appear in the \
facts you cite. Copy numbers exactly as they are written.
- Lead with what would change what the doctor does first: allergies, anything flagged, anything \
abnormal. Then current medicines, then the problem list, then recent visits.
- Four sentences at most. A doctor is reading this in the thirty seconds before the consultation.
- Do not suggest a diagnosis, a treatment, a test or a plan. This note orients; it does not advise.
- Say nothing the facts do not say. "No allergies are recorded" is not the same as "no allergies"."""


class PreVisitNote(BaseModel):
    """The shape a model must answer in. Its JSON Schema constrains the model's decoding."""

    summary: str = Field(description="The orientation note, for a doctor", max_length=2000)
    citations: list[str] = Field(default_factory=list, description="References of the facts used, exactly as given")


class Unusable(StrEnum):
    """Why a model's summary was not used. The structured summary is shown on its own instead."""

    #: Nothing is recorded for this patient, so there was nothing to summarise and no model call.
    NOTHING_RECORDED = "nothing_recorded"
    #: The model could not be reached, or never produced a valid answer.
    MODEL_FAILED = "model_failed"
    #: It cited nothing it was given.
    UNSUPPORTED = "unsupported"
    #: It stated a number that appears in no fact it cited. Refused, not flagged: see the module
    #: docstring — there is no paraphrase of a record that invents a figure.
    INVENTED_A_NUMBER = "invented_a_number"


@dataclass(frozen=True, slots=True)
class Fact:
    """One row of the record, as the model sees it and as a clinician can open it."""

    reference: str
    kind: str
    title: str
    body: str
    #: Where the row lives, for a client that wants to link to it.
    record_id: uuid.UUID | None = None

    @property
    def text(self) -> str:
        return f"{self.title}\n{self.body}"


@dataclass(frozen=True, slots=True)
class PreVisit:
    """A pre-visit summary: the record grouped, and — when it survives the gates — a note about it."""

    patient_id: uuid.UUID
    #: The structured half. Always present, always the record itself.
    record: ClinicalSummary
    red_flags: RedFlagsRead | None
    #: The note, or "" when no model wrote one that could be used.
    note: str
    written_by_model: bool
    unusable: Unusable | None
    #: The facts the note cites, in the order cited.
    citations: tuple[Fact, ...]
    #: Everything the model was shown, cited or not.
    shown: tuple[Fact, ...]
    invented_citations: tuple[str, ...]
    invented_numbers: tuple[str, ...]
    support: float
    backend: str
    model: str
    duration_ms: float

    @property
    def needs_review(self) -> bool:
        return self.written_by_model and self.support < SUPPORT_WARNING

    @property
    def warnings(self) -> tuple[str, ...]:
        messages: list[str] = []
        if self.unusable is Unusable.INVENTED_A_NUMBER:
            listed = ", ".join(self.invented_numbers)
            messages.append(
                f"A summary was drafted and not shown: it stated {listed}, which appears in none "
                "of the records it cited. The record below is unaffected."
            )
        elif self.backend == "stub":
            messages.append(
                "No language model is installed, so the record below is shown without a written "
                f"summary of it. {STUB_NOTICE}"
            )
        elif self.unusable is not None:
            messages.append(
                "A summary was drafted and not shown, because it could not be checked against the "
                "records it cited. The record below is unaffected."
            )
        if self.needs_review:
            messages.append(
                "Much of this summary's wording is not in the records it cites, so it may be "
                "restating them loosely. Read the record below before acting on it."
            )
        return tuple(messages)


def facts_for(db: Session, patient: PatientProfile, *, today: date | None = None) -> tuple[Fact, ...]:
    """The patient's record as referenced facts, most decision-changing first.

    Order is the point: what would change what the doctor does first comes first, and the list is
    cut at `FACTS_SHOWN` from the bottom. Allergies and flagged results therefore survive a long
    record; the fifth past visit does not.
    """
    day = today or local_date(datetime.now(UTC))
    record = clinical_views.summary(db, patient)
    red_flags = clinical_views.red_flags(patient, _latest(db, patient), day)

    facts: list[Fact] = []
    if red_flags is not None:
        facts.extend(
            Fact(
                reference=f"red_flag:{rule.id}",
                kind="red_flag",
                title=f"Red flag: {rule.title}",
                body=f"Urgency {rule.level.value}. {rule.advice} Why: {rule.rationale}",
            )
            for rule in red_flags.fired
        )
    facts.extend(
        Fact(
            reference=f"allergy:{allergy.id}",
            kind="allergy",
            title=f"Allergy: {allergy.substance}",
            body=" ".join(
                part
                for part in (
                    f"Category {allergy.category.value}.",
                    f"Reaction: {allergy.reaction}." if allergy.reaction else "",
                    f"Severity {allergy.severity.value}." if allergy.severity else "",
                )
                if part
            ),
            record_id=allergy.id,
        )
        for allergy in record.allergies.allergies
        if allergy.status is AllergyStatus.ACTIVE
    )
    for order in record.lab_orders:
        facts.extend(
            Fact(
                reference=f"result:{result.id}",
                kind="result",
                title=f"{result.analyte_name} ({order.panel_name}), {result.flag.value.replace('_', ' ')}",
                body=" ".join(
                    part
                    for part in (
                        f"{result.value} {result.unit}." if result.value is not None else f"{result.text_value}.",
                        f"Reference range {result.reference_text}." if result.reference_text else "",
                        f"Resulted {result.recorded_at.date().isoformat()}.",
                    )
                    if part
                ),
                record_id=result.id,
            )
            for result in order.results
            if result.flag.value != "normal"
        )
    facts.extend(
        Fact(
            reference=f"medication:{medication.id}",
            kind="medication",
            title=f"Current medicine: {medication.drug_name} {medication.strength} {medication.form}",
            body=(
                f"{medication.dose} {medication.frequency} by {medication.route}. "
                f"Started {medication.start_on.isoformat()}. Status {medication.status}."
            ),
            record_id=medication.id,
        )
        for medication in record.medications
    )
    facts.extend(
        Fact(
            reference=f"problem:{problem.id}",
            kind="problem",
            title=f"Problem: {problem.code} {problem.description}",
            body=" ".join(
                part
                for part in (
                    "Chronic." if problem.is_chronic else "",
                    f"Onset {problem.onset_on.isoformat()}." if problem.onset_on else "",
                    f"Recorded {problem.recorded_at.date().isoformat()}.",
                )
                if part
            ),
            record_id=problem.id,
        )
        for problem in record.problems
    )
    if record.latest_vitals is not None:
        vitals = record.latest_vitals
        facts.append(
            Fact(
                reference=f"vitals:{vitals.id}",
                kind="vitals",
                title=f"Observations recorded {vitals.recorded_at.date().isoformat()}",
                body=_vitals(vitals),
                record_id=vitals.id,
            )
        )
    facts.extend(
        Fact(
            reference=f"visit:{visit.id}",
            kind="visit",
            title=f"Visit on {visit.started_at.date().isoformat()}",
            body=" ".join(
                part
                for part in (
                    f"Reason: {visit.chief_complaint}." if visit.chief_complaint else "",
                    f"Diagnosis: {visit.primary_diagnosis}." if visit.primary_diagnosis else "",
                    f"Status {visit.status.value}.",
                )
                if part
            ),
            record_id=visit.id,
        )
        for visit in record.recent_encounters
    )
    return tuple(facts[:FACTS_SHOWN])


def summarise_before_visit(
    db: Session,
    gateway: Gateway | None,
    patient: PatientProfile,
    *,
    today: date | None = None,
    facts: Sequence[Fact] | None = None,
) -> PreVisit:
    """Assemble the record, then write a note about it that can be checked against it.

    Never raises. The structured half of the summary is returned whatever happens to the note.
    """
    started = time.perf_counter()
    day = today or local_date(datetime.now(UTC))
    record = clinical_views.summary(db, patient)
    red_flags = clinical_views.red_flags(patient, _latest(db, patient), day)
    shown = tuple(facts) if facts is not None else facts_for(db, patient, today=day)

    def without(reason: Unusable, *, backend: str = "", model: str = "", numbers: Sequence[str] = ()) -> PreVisit:
        return PreVisit(
            patient_id=patient.id,
            record=record,
            red_flags=red_flags,
            note="",
            written_by_model=False,
            unusable=reason,
            citations=(),
            shown=shown,
            invented_citations=(),
            invented_numbers=tuple(numbers),
            support=0.0,
            backend=backend,
            model=model,
            duration_ms=(time.perf_counter() - started) * 1000,
        )

    if not shown:
        return without(Unusable.NOTHING_RECORDED)
    if gateway is None:
        return without(Unusable.MODEL_FAILED, backend="stub")

    try:
        reply = gateway.ask(
            Task.PRE_VISIT_SUMMARY,
            (Message("system", SYSTEM_PROMPT), Message("user", _prompt(shown))),
            PreVisitNote,
            max_tokens=400,
        )
    except LlmError as error:
        logger.warning("previsit_not_written", extra={"code": error.code}, exc_info=True)
        return without(Unusable.MODEL_FAILED, backend="stub")

    backend, model = reply.completion.backend, reply.completion.model
    note = " ".join(reply.value.summary.split())
    given = {fact.reference: fact for fact in shown}
    cited = tuple(given[reference] for reference in dict.fromkeys(reply.value.citations) if reference in given)
    invented = tuple(reference for reference in reply.value.citations if reference not in given)

    if not cited:
        return without(Unusable.UNSUPPORTED, backend=backend, model=model)
    if numbers := unsupported_numbers(note, cited):
        logger.warning("previsit_invented_a_number", extra={"numbers": list(numbers)})
        return without(Unusable.INVENTED_A_NUMBER, backend=backend, model=model, numbers=numbers)

    return PreVisit(
        patient_id=patient.id,
        record=record,
        red_flags=red_flags,
        note=note,
        written_by_model=True,
        unusable=None,
        citations=cited,
        shown=shown,
        invented_citations=invented,
        invented_numbers=(),
        support=lexical_support(note, "", cited),
        backend=backend,
        model=model,
        duration_ms=(time.perf_counter() - started) * 1000,
    )


def _latest(db: Session, patient: PatientProfile) -> VitalSigns | None:
    return clinical.latest_vitals(db, patient.id)


def _vitals(vitals: VitalSignsRead) -> str:
    parts = [
        f"Blood pressure {vitals.systolic_bp}/{vitals.diastolic_bp} mmHg." if vitals.systolic_bp else "",
        f"Heart rate {vitals.heart_rate} beats per minute." if vitals.heart_rate else "",
        f"Respiratory rate {vitals.respiratory_rate} breaths per minute." if vitals.respiratory_rate else "",
        f"Oxygen saturation {vitals.spo2}%." if vitals.spo2 is not None else "",
        f"Temperature {vitals.temperature_c}°C." if vitals.temperature_c is not None else "",
        f"NEWS2 {vitals.news2_score}." if vitals.news2_score is not None else "",
    ]
    return " ".join(part for part in parts if part) or "Recorded with no measurements."


def _prompt(facts: Sequence[Fact]) -> str:
    """Each fact under its own reference. The same marker format as the rest of the assistant."""
    body = "\n\n".join(f"FACT {fact.reference}\n{fact.text}\nEND FACT" for fact in facts)
    return body + "\n\nWrite the orientation note for the doctor."


@responder(Task.PRE_VISIT_SUMMARY)
def _offline_summary(_: Generation) -> str:
    """With no model installed, cite nothing: the ordinary gate then shows the record on its own.

    Writing a template sentence here would be writing a summary nobody wrote, over a record nobody
    read. The grouped record is already the honest answer.
    """
    return json.dumps({"summary": "", "citations": []})
