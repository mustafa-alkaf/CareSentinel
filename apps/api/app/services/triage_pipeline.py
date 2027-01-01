"""The triage pipeline: red-flag rules first, then the model, fused by a stated rule.

Phase 2 builds the first two stages. The grounded local model and its citations come in Phase 3
and slot in behind the same fusion rule, which is why that rule is written down here rather than
left implicit in whichever stage happens to answer.

The rule, in order:

1. **A red flag that fires decides the level.** Nothing downstream may lower it (ADR 0012).
2. **Otherwise the model answers from its whole differential, not its top answer.** The urgency of
   a differential is set by the worst thing it could plausibly be, so the level is the most urgent
   among the candidates it gives real weight to.
3. **Abstention is not reassurance.** When the model has no candidate it is confident enough to
   name -- or was given nothing to name one from -- the pipeline returns "needs an appointment in
   the next few days", never "routine".
4. **Optionally, an undecided emergency rule puts a floor under the answer.** A rule nobody has
   answered the questions for is not the same as a rule that is false. Whether safety-netting on
   those is worth its over-triage is measured, not assumed; it is an arm of E1.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from app.ml.bundle import Candidate
from app.models.assessment import UrgencyLevel
from app.services.condition_urgency import UrgencyMap, get_urgency_map
from app.services.triage import RedFlagAssessment, assess
from app.services.triage_rules import Presentation, Ruleset, highest

# A candidate below this is not part of the differential and does not raise the urgency.
INCLUSION_THRESHOLD = 0.10
# Where an abstention lands: not routine, because "we do not know" is not "you are well".
ABSTENTION_LEVEL = UrgencyLevel.SOON
# Where an unanswered emergency rule lands when safety-netting is on. Urgent, not emergency:
# nobody has established that the rule is true, only that it has not been ruled out.
SAFETY_NET_LEVEL = UrgencyLevel.URGENT


class ConditionRanker(Protocol):
    """Anything that can rank conditions for a list of symptoms."""

    def top(self, symptoms: list[str], k: int = 5) -> tuple[Candidate, ...]: ...


@dataclass(frozen=True)
class PipelineConfig:
    """One arm of the pipeline, so the arms of E1 differ in configuration rather than in code."""

    name: str
    description: str
    use_rules: bool = True
    use_model: bool = True
    safety_net: bool = False
    inclusion_threshold: float = INCLUSION_THRESHOLD


@dataclass(frozen=True)
class PipelineResult:
    level: UrgencyLevel
    decided_by: str
    red_flags: RedFlagAssessment | None
    differential: tuple[tuple[Candidate, UrgencyLevel | None], ...]
    abstained: bool
    safety_netted: bool

    @property
    def unmapped_conditions(self) -> tuple[str, ...]:
        """Candidates the urgency map has no entry for; they cannot raise the level."""
        return tuple(candidate.label for candidate, level in self.differential if level is None)

    def summary(self) -> str:
        if self.decided_by == "red_flag" and self.red_flags is not None:
            return self.red_flags.summary()
        if self.abstained:
            return "No red flag fired and no condition is clear enough to name: needs to be seen in the next few days."
        if self.decided_by == "safety_net":
            return "No red flag fired, but an emergency rule is unanswered: needs to be seen within 24 hours."
        if not self.differential:
            return "No red flag fired and no condition was suggested."
        worst = ", ".join(
            candidate.label for candidate, level in self.differential if level is not None and level is self.level
        )
        return f"No red flag fired. The differential is led by what would need seeing soonest: {worst}."


def _differential(
    ranker: ConditionRanker,
    symptoms: Sequence[str],
    urgency: UrgencyMap,
    threshold: float,
) -> tuple[tuple[Candidate, UrgencyLevel | None], ...]:
    candidates = ranker.top(list(symptoms), 5)
    return tuple(
        (candidate, urgency.urgency_of(candidate.label))
        for candidate in candidates
        if candidate.probability >= threshold
    )


def run(
    presentation: Presentation,
    config: PipelineConfig,
    ranker: ConditionRanker | None = None,
    *,
    ruleset: Ruleset | None = None,
    urgency: UrgencyMap | None = None,
    model_symptoms: Sequence[str] | None = None,
) -> PipelineResult:
    """Run one arm over one presentation.

    `model_symptoms` lets the classifier see the names it was trained on while the rules see
    theirs; by default both read the presentation's symptoms.
    """
    urgency = urgency or get_urgency_map()
    red_flags = assess(presentation, ruleset) if config.use_rules else None

    if red_flags is not None and red_flags.level is not None:
        return PipelineResult(red_flags.level, "red_flag", red_flags, (), abstained=False, safety_netted=False)

    differential: tuple[tuple[Candidate, UrgencyLevel | None], ...] = ()
    if config.use_model and ranker is not None:
        symptoms = model_symptoms if model_symptoms is not None else sorted(presentation.symptoms)
        # An all-zero feature vector is not a presentation. Asked one, this classifier does not
        # abstain -- it names whichever class wins on zeros and gives it a probability of 1.0,
        # which the fusion rule below would read as a differential and act on. Found by running
        # a real complaint the rules have no vocabulary for: nothing reached the classifier, and
        # it answered "Dimorphic hemmorhoids(piles)", certain, about somebody with a rash.
        if symptoms:
            differential = _differential(ranker, symptoms, urgency, config.inclusion_threshold)

    model_level = highest(level for _, level in differential if level is not None)
    abstained = config.use_model and ranker is not None and model_level is None

    floor: UrgencyLevel | None = None
    if config.safety_net and red_flags is not None:
        unanswered = [outcome for outcome in red_flags.undecided if outcome.rule.level is UrgencyLevel.EMERGENCY]
        if unanswered:
            floor = SAFETY_NET_LEVEL

    options: list[tuple[UrgencyLevel, str]] = []
    if model_level is not None:
        options.append((model_level, "model"))
    if abstained:
        options.append((ABSTENTION_LEVEL, "abstention"))
    if floor is not None:
        options.append((floor, "safety_net"))
    if not options:
        # Nothing raised anything: the rules used alone are a filter, not a triage system, and
        # everything they do not catch falls through to routine. E1 counts what that costs.
        options.append((UrgencyLevel.ROUTINE, "default"))

    level, decided_by = max(options, key=lambda option: _rank(option[0]))
    return PipelineResult(
        level=level,
        decided_by=decided_by,
        red_flags=red_flags,
        differential=differential,
        abstained=abstained,
        safety_netted=decided_by == "safety_net",
    )


def _rank(level: UrgencyLevel) -> int:
    from app.services.triage_rules import URGENCY_ORDER

    return URGENCY_ORDER.index(level)


# What the application itself runs. The experiment's other arms live with the experiment
# (app/ml/e1.py) because they exist to be measured, not to be used.
DEFAULT = PipelineConfig("hybrid", "Red-flag rules, then the classifier's differential")
