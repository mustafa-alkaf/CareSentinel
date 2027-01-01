"""Measure the condition ranking against DDXPlus's held-out patients.

Every threshold in `app/ml/condition_kb.py` was set by hand until this existed. This module is how
they stop being asserted: rank each held-out patient from their recorded evidence, compare against
their recorded pathology, and report what the numbers actually are.

**What this can and cannot establish.** DDXPlus supplied the prevalence priors and most of the
likelihoods, so its test split measures whether the ranking recovers the process that generated
it — self-consistency on a genuinely held-out sample of patients, not external validity. The
patients are synthetic, produced by a rule-based simulator from a commercial knowledge base; no
real person is in here and no real clinic's case mix either. A number from this file is evidence
that the arithmetic works and that one setting beats another. It is not evidence that the thing
works on patients.

The 41 conditions that came from the profile-based source are **not** represented in these
patients at all. Accuracy here says nothing about them, which is stated again wherever the numbers
are reported.
"""

import ast
import csv
import math
import statistics
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from app.ml.condition_kb import DEFAULT_TUNING, KnowledgeBase, Tuning, rank

#: DDXPlus patient files are large enough that the field-size default refuses them.
csv.field_size_limit(10_000_000)


@dataclass(frozen=True)
class Patient:
    """One held-out patient: what they presented with, and what they actually had."""

    pathology: str
    evidence: tuple[str, ...]
    age: int | None
    sex: str


def read_patients(path: Path, *, limit: int | None = None) -> Iterator[Patient]:
    """Stream the split, because the training file is 670 MB and the test file is 88 MB."""
    with path.open(newline="", encoding="utf-8") as handle:
        for index, row in enumerate(csv.DictReader(handle)):
            if limit is not None and index >= limit:
                return
            try:
                evidence = tuple(ast.literal_eval(row["EVIDENCES"]))
            except (SyntaxError, ValueError):
                continue
            try:
                age: int | None = int(row["AGE"])
            except (TypeError, ValueError):
                age = None
            yield Patient(
                pathology=row["PATHOLOGY"].strip(),
                evidence=evidence,
                age=age,
                sex=(row.get("SEX") or "").strip(),
            )


def condition_index(base: KnowledgeBase) -> dict[str, str]:
    """Condition name, normalised, to condition id — so a pathology can be matched to a condition."""
    return {_key(condition.name): condition.id for condition in base.conditions}


def _key(name: str) -> str:
    return " ".join(name.strip().lower().replace("-", " ").split())


@dataclass
class Outcome:
    """What happened on one patient."""

    pathology_known: bool
    findings_used: int
    abstained: bool
    rank_of_truth: int | None
    divergence: float


@dataclass
class Report:
    """The result of a run, with the denominators it was computed over.

    Every rate here names what it is a rate *of*. An accuracy over "patients the ranking answered"
    and an accuracy over "patients in the split" are different claims, and quoting one as the other
    is the easiest way to make an abstaining system look better than it is.
    """

    tuning: Tuning
    patients: int = 0
    #: Patients whose recorded pathology is a condition this knowledge base holds at all.
    evaluable: int = 0
    #: Of those, how many had at least one finding the knowledge base could use.
    with_findings: int = 0
    abstained: int = 0
    answered: int = 0
    top1: int = 0
    top3: int = 0
    top5: int = 0
    #: Patients the ranking answered where the truth was nowhere in the returned candidates.
    missed: int = 0
    unknown_pathologies: dict[str, int] = field(default_factory=dict)
    findings_per_patient: list[int] = field(default_factory=list)
    divergences: list[float] = field(default_factory=list)

    def record(self, outcome: Outcome, pathology: str) -> None:
        self.patients += 1
        if not outcome.pathology_known:
            self.unknown_pathologies[pathology] = self.unknown_pathologies.get(pathology, 0) + 1
            return
        self.evaluable += 1
        self.findings_per_patient.append(outcome.findings_used)
        self.divergences.append(outcome.divergence)
        if outcome.findings_used:
            self.with_findings += 1
        if outcome.abstained:
            self.abstained += 1
            return
        self.answered += 1
        position = outcome.rank_of_truth
        if position is None:
            self.missed += 1
            return
        if position <= 1:
            self.top1 += 1
        if position <= 3:
            self.top3 += 1
        if position <= 5:
            self.top5 += 1

    def as_dict(self) -> dict[str, object]:
        answered = self.answered or 1
        evaluable = self.evaluable or 1
        findings = self.findings_per_patient or [0]
        return {
            "tuning": {
                "unlisted_estimated": self.tuning.unlisted_estimated,
                "unlisted_profiles": self.tuning.unlisted_profiles,
                "shrinkage": self.tuning.shrinkage,
                "minimum_divergence": self.tuning.minimum_divergence,
                "minimum_findings": self.tuning.minimum_findings,
            },
            "counts": {
                "patients_read": self.patients,
                "pathology_in_knowledge_base": self.evaluable,
                "with_at_least_one_usable_finding": self.with_findings,
                "answered": self.answered,
                "abstained": self.abstained,
                "answered_but_truth_not_in_five": self.missed,
            },
            "of_patients_the_ranking_answered": {
                "top_1": round(self.top1 / answered, 4),
                "top_3": round(self.top3 / answered, 4),
                "top_5": round(self.top5 / answered, 4),
            },
            "of_every_evaluable_patient": {
                "answered_and_top_1": round(self.top1 / evaluable, 4),
                "answered_and_top_3": round(self.top3 / evaluable, 4),
                "answered_and_top_5": round(self.top5 / evaluable, 4),
                "abstained": round(self.abstained / evaluable, 4),
            },
            "findings_used": {
                "mean": round(statistics.fmean(findings), 2),
                "median": statistics.median(findings),
                "none_at_all": sum(1 for count in findings if count == 0),
            },
            "divergence": {
                "mean": round(statistics.fmean(self.divergences or [0.0]), 4),
                "median": round(statistics.median(self.divergences or [0.0]), 4),
            },
            "pathologies_not_in_the_knowledge_base": dict(
                sorted(self.unknown_pathologies.items(), key=lambda pair: -pair[1])
            ),
        }


def evaluate(
    patients: Iterator[Patient] | Sequence[Patient],
    *,
    knowledge_base: KnowledgeBase,
    tuning: Tuning = DEFAULT_TUNING,
    findings_limit: int | None = None,
) -> Report:
    """Rank every patient and tally the result.

    `findings_limit` keeps only the first N findings a patient reported. This matters more than
    anything else in the file: a DDXPlus patient arrives with a **fully answered interview**, a
    median of twenty findings, which is not remotely how somebody uses a symptom checker. Scoring
    on the full record measures the ranking in its easiest possible regime. Truncating to the first
    few is a proxy — the recorded order is the simulator's interview order, not a real consultation
    — but it is the regime the product is actually used in, and the one the reported bug lived in.
    """
    by_name = condition_index(knowledge_base)
    report = Report(tuning=tuning)
    for patient in patients:
        truth = by_name.get(_key(patient.pathology))
        if truth is None:
            report.record(
                Outcome(pathology_known=False, findings_used=0, abstained=True, rank_of_truth=None, divergence=0.0),
                patient.pathology,
            )
            continue
        findings = [found for found in (knowledge_base.finding_for(key) for key in patient.evidence) if found]
        findings = list(dict.fromkeys(findings))
        if findings_limit is not None:
            findings = findings[:findings_limit]
        ranking = rank(findings, limit=5, knowledge_base=knowledge_base, tuning=tuning)
        position = next(
            (candidate.rank for candidate in ranking.candidates if candidate.condition.id == truth),
            None,
        )
        report.record(
            Outcome(
                pathology_known=True,
                findings_used=len(ranking.findings_used),
                abstained=not ranking.enough_information,
                rank_of_truth=position,
                divergence=ranking.divergence,
            ),
            patient.pathology,
        )
    return report


#: What a confidently wrong answer costs relative to an abstention, when one number is needed to
#: order a grid. This is a **value judgement and not a measurement**: it says that putting the wrong
#: condition at rank 1 is three times as bad as saying "not enough information", which is the
#: judgement this whole change was made on. It is written here so it can be argued with, and the
#: risk-coverage table is reported beside every selection so a reader can pick differently.
WRONG_ANSWER_COST = 3.0


@dataclass(frozen=True)
class SweepResult:
    """One setting and what it scored, with the score it was selected on named explicitly."""

    tuning: Tuning
    report: Report

    @property
    def selection_score(self) -> float:
        """Top-1 over every evaluable patient, minus the cost of the answers that were wrong.

        Selecting on accuracy-given-an-answer alone would reward a setting that abstains on
        everything hard and answers only the easy cases. Selecting on accuracy over *all* patients
        has the opposite flaw: abstaining scores zero and so does a wrong answer, which makes
        "always answer" free and the abstention threshold pointless. Neither is the objective, so
        the cost of being wrong is stated rather than implied.
        """
        return self._score(self.report.top1)

    @property
    def selection_score_top_3(self) -> float:
        """The same score against top-3, which is closer to the claim the product actually makes.

        The app shows a ranked differential of five with a probability on each and "not a diagnosis"
        above it. Judging that on top-1 holds it to a claim it does not make; judging it on top-5
        lets anything through. Top-3 is the compromise, and both are reported because the choice
        changes which threshold wins.
        """
        return self._score(self.report.top3)

    def _score(self, right_count: int) -> float:
        if not self.report.evaluable:
            return 0.0
        right = right_count / self.report.evaluable
        wrong = (self.report.answered - right_count) / self.report.evaluable
        return right - WRONG_ANSWER_COST * wrong

    def risk_coverage(self) -> dict[str, float]:
        """Coverage is the share it answered; risk is how often those answers put truth below 1."""
        evaluable = self.report.evaluable or 1
        answered = self.report.answered or 1
        return {
            "coverage": round(self.report.answered / evaluable, 4),
            "risk_top_1": round((self.report.answered - self.report.top1) / answered, 4),
            "risk_top_3": round((self.report.answered - self.report.top3) / answered, 4),
        }


def sweep(
    patients: Sequence[Patient],
    *,
    knowledge_base: KnowledgeBase,
    grid: Sequence[Tuning],
    findings_limit: int | None = None,
) -> list[SweepResult]:
    """Score every setting on the same patients, best first.

    `findings_limit` should be set to the regime the product is used in. Tuning on the full
    twenty-finding interview optimises for a situation that never arises in the app.
    """
    results = [
        SweepResult(
            tuning=setting,
            report=evaluate(patients, knowledge_base=knowledge_base, tuning=setting, findings_limit=findings_limit),
        )
        for setting in grid
    ]
    return sorted(results, key=lambda result: -result.selection_score)


def default_grid() -> list[Tuning]:
    """The settings worth trying, around the hand-set ones.

    Deliberately small: a grid this coarse over a 134,530-patient split already costs minutes, and
    a finer one would be fitting the simulator rather than learning anything.
    """
    grid: list[Tuning] = []
    for unlisted_estimated in (0.001, 0.005, 0.02):
        for unlisted_profiles in (0.05, 0.1, 0.2):
            for shrinkage in (2.0, 4.0, 8.0):
                grid.append(
                    Tuning(
                        unlisted_estimated=unlisted_estimated,
                        unlisted_profiles=unlisted_profiles,
                        shrinkage=shrinkage,
                    )
                )
    return grid


def divergence_grid(base: Tuning) -> list[Tuning]:
    """Thresholds for when to answer at all, holding the likelihood settings fixed."""
    from dataclasses import replace

    return [
        replace(base, minimum_divergence=divergence, minimum_findings=findings)
        for divergence in (0.0, 0.01, 0.02, 0.05, 0.1)
        for findings in (1, 2, 3)
    ]


def how_many_findings_it_takes(
    patients: Sequence[Patient],
    *,
    knowledge_base: KnowledgeBase,
    tuning: Tuning = DEFAULT_TUNING,
    limits: Sequence[int] = (1, 2, 3, 4, 5, 8, 12, 20),
) -> list[dict[str, object]]:
    """Accuracy and abstention as a function of how much the patient has said so far.

    This is the curve the reported bug asked for. The old classifier answered confidently from one
    symptom; the question is not only whether this one abstains there, but whether it *stops*
    abstaining soon enough to be useful.
    """
    rows: list[dict[str, object]] = []
    for limit in limits:
        report = evaluate(patients, knowledge_base=knowledge_base, tuning=tuning, findings_limit=limit)
        evaluable = report.evaluable or 1
        answered = report.answered or 1
        rows.append(
            {
                "findings_given": limit,
                "abstained": round(report.abstained / evaluable, 4),
                "answered": report.answered,
                "top_1_when_answered": round(report.top1 / answered, 4),
                "top_3_when_answered": round(report.top3 / answered, 4),
                "top_1_of_all_evaluable": round(report.top1 / evaluable, 4),
                "top_1_interval_when_answered": wilson(report.top1, report.answered),
            }
        )
    return rows


def coverage(patients: Sequence[Patient], *, knowledge_base: KnowledgeBase) -> dict[str, object]:
    """How much of each patient's evidence the knowledge base can read.

    For DDXPlus patients this is essentially all of it, because the knowledge base holds DDXPlus's
    own evidence vocabulary: the crosswalk's 61 canonical findings are the subset both halves of
    the knowledge base can speak about, not the whole of what it can read. Recording the number
    anyway is the point — it is what makes the accuracy below a measure of self-consistency rather
    than of generalisation, and a reader should be able to see that rather than take it on trust.
    """
    recognised: list[int] = []
    offered: list[int] = []
    for patient in patients:
        offered.append(len(patient.evidence))
        recognised.append(sum(1 for key in patient.evidence if knowledge_base.finding_for(key)))
    total_offered = sum(offered) or 1
    return {
        "patients": len(offered),
        "evidence_items_offered": sum(offered),
        "evidence_items_recognised": sum(recognised),
        "share_recognised": round(sum(recognised) / total_offered, 4),
        "median_offered_per_patient": statistics.median(offered or [0]),
        "median_recognised_per_patient": statistics.median(recognised or [0]),
    }


def wilson(successes: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """A Wilson interval, because a proportion near 1 needs one that does not leave [0, 1]."""
    if total == 0:
        return (0.0, 0.0)
    proportion = successes / total
    denominator = 1 + z**2 / total
    centre = (proportion + z**2 / (2 * total)) / denominator
    spread = z * math.sqrt(proportion * (1 - proportion) / total + z**2 / (4 * total**2)) / denominator
    return (round(max(0.0, centre - spread), 4), round(min(1.0, centre + spread), 4))
