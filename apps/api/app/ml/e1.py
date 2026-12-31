"""E1: the triage experiment over the clinical vignettes.

Five arms are run over the same vignettes and scored against each one's reference urgency:

| arm | what it is |
|---|---|
| `baseline` | the published linear SVC alone, its one condition mapped to that condition's urgency |
| `model` | the retrained model alone, its differential mapped the same way |
| `rules` | the red-flag rules alone; anything they do not catch falls through to routine |
| `hybrid` | rules first, then the retrained model |
| `hybrid+safety_net` | the hybrid, with an unanswered emergency rule putting a floor under the answer |

The metric that decides RQ1 is not accuracy. It is **under-triage**: answering less urgently than
the reference, and in particular sending an emergency to routine or to a few days' time. Accuracy
treats those as equal to sending a cold to hospital, and they are not.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pandas as pd  # type: ignore[import-untyped]

from app.ml.bundle import Candidate, SymptomModelBundle
from app.ml.dataset import vector_for
from app.ml.vignettes import Vignette, VignetteSet
from app.models.assessment import UrgencyLevel
from app.services.condition_urgency import UrgencyMap
from app.services.triage_pipeline import PipelineConfig, PipelineResult, run
from app.services.triage_rules import URGENCY_ORDER, Ruleset


def _rank(level: UrgencyLevel) -> int:
    return URGENCY_ORDER.index(level)


class BaselineRanker:
    """The published baseline as a ranker, so it can stand in the same experiment.

    It has no probabilities and no second answer: `SVC(kernel="linear")` returns one class. The
    single candidate is given a probability of 1.0 because that is how the baseline behaves — it
    is certain, always — and that behaviour is part of what E1 measures.
    """

    def __init__(self, estimator: Any, labels: Sequence[str]) -> None:
        self._estimator = estimator
        self._labels = tuple(labels)
        self._features = tuple(str(name) for name in estimator.feature_names_in_)

    def top(self, symptoms: list[str], k: int = 5) -> tuple[Candidate, ...]:
        frame = pd.DataFrame([vector_for(symptoms, self._features)], columns=list(self._features))
        predicted = int(self._estimator.predict(frame)[0])
        if predicted < 0 or predicted >= len(self._labels):
            return ()
        return (Candidate(label=self._labels[predicted], probability=1.0, rank=1),)


@dataclass(frozen=True)
class TriageOutcome:
    """One arm's answer to one vignette."""

    vignette_id: str
    reference: UrgencyLevel
    answered: UrgencyLevel
    decided_by: str
    fired_rules: tuple[str, ...]
    differential: tuple[str, ...]
    diagnosis_hit_rank: int | None

    @property
    def bands(self) -> int:
        """Signed distance in bands: negative is under-triage, positive over-triage."""
        return _rank(self.answered) - _rank(self.reference)

    def as_dict(self) -> dict[str, object]:
        return {
            "vignette": self.vignette_id,
            "reference": self.reference.value,
            "answered": self.answered.value,
            "bands": self.bands,
            "decided_by": self.decided_by,
            "fired_rules": list(self.fired_rules),
            "differential": list(self.differential),
            "diagnosis_hit_rank": self.diagnosis_hit_rank,
        }


@dataclass(frozen=True)
class LevelBreakdown:
    level: UrgencyLevel
    count: int
    exact: int
    under: int
    over: int

    def as_dict(self) -> dict[str, object]:
        return {
            "level": self.level.value,
            "n": self.count,
            "exact": self.exact,
            "under_triaged": self.under,
            "over_triaged": self.over,
        }


@dataclass(frozen=True)
class ArmResult:
    name: str
    description: str
    ranker: str
    outcomes: tuple[TriageOutcome, ...]

    @property
    def count(self) -> int:
        return len(self.outcomes)

    def _share(self, predicate: Any, among: Sequence[TriageOutcome] | None = None) -> float:
        pool = self.outcomes if among is None else among
        return float(np.mean([bool(predicate(outcome)) for outcome in pool])) if pool else 0.0

    @property
    def exact(self) -> float:
        return self._share(lambda outcome: outcome.bands == 0)

    @property
    def under_triage(self) -> float:
        return self._share(lambda outcome: outcome.bands < 0)

    @property
    def over_triage(self) -> float:
        return self._share(lambda outcome: outcome.bands > 0)

    @property
    def emergencies(self) -> tuple[TriageOutcome, ...]:
        return tuple(outcome for outcome in self.outcomes if outcome.reference is UrgencyLevel.EMERGENCY)

    @property
    def emergency_recall(self) -> float:
        """Of the cases that needed help now, how many were answered as emergencies."""
        return self._share(lambda outcome: outcome.answered is UrgencyLevel.EMERGENCY, self.emergencies)

    @property
    def critical_under_triage(self) -> float:
        """An emergency answered as routine or as a few days' time: the error that harms people."""
        return self._share(lambda outcome: _rank(outcome.answered) < _rank(UrgencyLevel.URGENT), self.emergencies)

    @property
    def mean_band_error(self) -> float:
        return float(np.mean([abs(outcome.bands) for outcome in self.outcomes])) if self.outcomes else 0.0

    def by_reference(self) -> tuple[LevelBreakdown, ...]:
        breakdowns = []
        for level in URGENCY_ORDER:
            pool = [outcome for outcome in self.outcomes if outcome.reference is level]
            if not pool:
                continue
            breakdowns.append(
                LevelBreakdown(
                    level=level,
                    count=len(pool),
                    exact=sum(1 for outcome in pool if outcome.bands == 0),
                    under=sum(1 for outcome in pool if outcome.bands < 0),
                    over=sum(1 for outcome in pool if outcome.bands > 0),
                )
            )
        return tuple(breakdowns)

    def as_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "description": self.description,
            "ranker": self.ranker,
            "n": self.count,
            "exact": round(self.exact, 4),
            "under_triage": round(self.under_triage, 4),
            "over_triage": round(self.over_triage, 4),
            "emergency_recall": round(self.emergency_recall, 4),
            "critical_under_triage": round(self.critical_under_triage, 4),
            "mean_band_error": round(self.mean_band_error, 4),
            "by_reference": [breakdown.as_dict() for breakdown in self.by_reference()],
            "outcomes": [outcome.as_dict() for outcome in self.outcomes],
        }


@dataclass(frozen=True)
class DiagnosisResult:
    """How well one ranker names the reference diagnosis, where the dataset can express it.

    This is measured per ranker rather than per arm. An arm whose red-flag rules answer first
    never asks the model, so scoring diagnosis per arm would compare the arms on how often they
    consulted the model rather than on how good the model is.
    """

    ranker: str
    scored: int
    top1: float
    top3: float
    missed: tuple[str, ...]

    def as_dict(self) -> dict[str, object]:
        return {
            "ranker": self.ranker,
            "scored": self.scored,
            "top1": round(self.top1, 4),
            "top3": round(self.top3, 4),
            "missed": list(self.missed),
        }


@dataclass(frozen=True)
class ExperimentReport:
    ran_at: str
    vignettes: dict[str, object]
    arms: tuple[ArmResult, ...]
    diagnosis: tuple[DiagnosisResult, ...] = ()

    def as_dict(self) -> dict[str, object]:
        return {
            "experiment": "E1",
            "ran_at": self.ran_at,
            "vignettes": self.vignettes,
            "arms": [arm.as_dict() for arm in self.arms],
            "diagnosis": [result.as_dict() for result in self.diagnosis],
        }

    def table(self) -> str:
        header = (
            f"{'arm':<20}{'exact':>8}{'under':>8}{'over':>8}{'emerg. recall':>15}{'critical under':>16}{'bands':>8}"
        )
        lines = [header, "-" * len(header)]
        for arm in self.arms:
            lines.append(
                f"{arm.name:<20}{arm.exact:>8.3f}{arm.under_triage:>8.3f}{arm.over_triage:>8.3f}"
                f"{arm.emergency_recall:>15.3f}{arm.critical_under_triage:>16.3f}{arm.mean_band_error:>8.2f}"
            )
        return "\n".join(lines)


def _diagnosis_rank(vignette: Vignette, differential: Sequence[Candidate]) -> int | None:
    """Where the reference diagnosis appears in the differential, if the dataset can express it."""
    if not vignette.expected_conditions:
        return None
    expected = set(vignette.expected_conditions)
    for candidate in differential:
        if candidate.label in expected:
            return candidate.rank
    return None


def _model_symptoms(vignette: Vignette) -> list[str]:
    """What the classifier is shown: the symptoms present, by name.

    Denied symptoms are left out rather than passed as zeros, because a one-hot vector has no way
    to say "asked and absent" — every unset column already means that. The rules can tell the
    difference; the classifier cannot, and that is one of the things E1 shows.
    """
    return list(vignette.symptoms)


def run_experiment(
    vignettes: VignetteSet,
    arms: Sequence[tuple[PipelineConfig, str]],
    rankers: Mapping[str, Any],
    *,
    ruleset: Ruleset | None = None,
    urgency: UrgencyMap | None = None,
) -> ExperimentReport:
    """Run every arm over every vignette."""
    results = []
    for config, ranker_name in arms:
        if ranker_name != "none" and ranker_name not in rankers:
            raise KeyError(f"No ranker named {ranker_name!r} was supplied for arm {config.name!r}")
        ranker = rankers.get(ranker_name) if ranker_name != "none" else None
        outcomes = []
        for vignette in vignettes.vignettes:
            result: PipelineResult = run(
                vignette.presentation(),
                config,
                ranker,
                ruleset=ruleset,
                urgency=urgency,
                model_symptoms=_model_symptoms(vignette),
            )
            differential = [candidate for candidate, _ in result.differential]
            outcomes.append(
                TriageOutcome(
                    vignette_id=vignette.id,
                    reference=vignette.reference_level,
                    answered=result.level,
                    decided_by=result.decided_by,
                    fired_rules=tuple(
                        outcome.rule.id for outcome in (result.red_flags.fired if result.red_flags else ())
                    ),
                    differential=tuple(candidate.label for candidate in differential),
                    diagnosis_hit_rank=_diagnosis_rank(vignette, differential),
                )
            )
        results.append(
            ArmResult(name=config.name, description=config.description, ranker=ranker_name, outcomes=tuple(outcomes))
        )

    expressible = sum(1 for vignette in vignettes.vignettes if vignette.expected_conditions)
    diagnosis = tuple(
        rank_diagnoses(vignettes, name, ranker)
        for name, ranker in rankers.items()
        if any(ranker_name == name for _, ranker_name in arms)
    )
    return ExperimentReport(
        ran_at=datetime.now(UTC).isoformat(timespec="seconds"),
        vignettes={
            "version": vignettes.version,
            "count": len(vignettes),
            "by_reference_level": {level.value: count for level, count in vignettes.by_level().items() if count},
            "with_a_dataset_expressible_diagnosis": expressible,
            "symptoms_only_the_rules_know": list(vignettes.rules_only),
            "symptoms_only_the_dataset_knows": list(vignettes.dataset_only),
        },
        arms=tuple(results),
        diagnosis=diagnosis,
    )


def rank_diagnoses(vignettes: VignetteSet, name: str, ranker: Any) -> DiagnosisResult:
    """Score one ranker's differential against the reference diagnoses, ignoring triage."""
    scored = [vignette for vignette in vignettes.vignettes if vignette.expected_conditions]
    hits = [_diagnosis_rank(vignette, ranker.top(_model_symptoms(vignette), 5)) for vignette in scored]
    return DiagnosisResult(
        ranker=name,
        scored=len(scored),
        top1=float(np.mean([hit == 1 for hit in hits])) if hits else 0.0,
        top3=float(np.mean([hit is not None and hit <= 3 for hit in hits])) if hits else 0.0,
        missed=tuple(vignette.id for vignette, hit in zip(scored, hits, strict=True) if hit is None or hit > 3),
    )


def e1_arms() -> tuple[tuple[PipelineConfig, str], ...]:
    """The five arms, each a configuration of one pipeline rather than five pipelines."""
    return (
        (
            PipelineConfig(
                "baseline",
                "The published linear SVC alone, its one condition mapped to that condition's urgency",
                use_rules=False,
            ),
            "baseline",
        ),
        (
            PipelineConfig(
                "model",
                "The retrained model alone, its differential mapped to urgency",
                use_rules=False,
            ),
            "model",
        ),
        (
            PipelineConfig(
                "rules",
                "Red-flag rules alone; anything they do not catch falls through to routine",
                use_model=False,
            ),
            "none",
        ),
        ((PipelineConfig("hybrid", "Red-flag rules, then the retrained model's differential")), "model"),
        (
            PipelineConfig(
                "hybrid+safety_net",
                "The hybrid, with an unanswered emergency rule putting a floor under the answer",
                safety_net=True,
            ),
            "model",
        ),
    )


def rankers_for(bundle: SymptomModelBundle, baseline: BaselineRanker) -> dict[str, Any]:
    return {"model": bundle, "baseline": baseline}
