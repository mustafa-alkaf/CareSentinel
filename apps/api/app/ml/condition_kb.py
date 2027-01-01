"""Rank conditions from findings, and refuse to rank them when the findings say almost nothing.

The classifier this replaces was 93% accurate on its own benchmark and returned **AIDS** for a
fever, **Bronchial Asthma** for a fever with a cough, and a confident diagnosis of haemorrhoids for
no symptoms at all. Neither fact contradicts the other: a discriminative model over 304 idealised
profiles has never been asked about one symptom, and with almost no features set it falls back to
whatever its intercepts prefer. Accuracy on that benchmark was never evidence about this question.

What is used instead is the thing a symptom checker has always been: a **likelihood per finding per
condition, weighted by how common the condition is**. It is assembled from three sources by
`scripts/build_condition_kb.py` and committed in `data/conditions/`.

**Naive Bayes, and why that is defensible here.** Findings are treated as conditionally independent
given the condition, which is false — pain that is crushing and pain that radiates to the jaw are
not independent observations. The assumption is made anyway, as every published symptom checker of
this shape makes it, because the alternative needs joint distributions nobody has. What it costs is
*calibration*: a posterior of 0.9 is a ranking signal, not a 90% chance. So the probabilities are
reported as a ranking and the interface says as much.

**Three things this gets right that the classifier could not.**

1. *Not answering.* If the findings barely move the posterior off the prior, the answer is that
   there is not enough information yet — with the questions that would discriminate most. An empty
   input now returns nothing at all rather than haemorrhoids.
2. *Prevalence.* Fever resolves towards the things that actually cause fever in the populations
   these sources describe, not towards whichever class the model's intercept favoured.
3. *Saying where a number came from.* Every condition carries its source, and a likelihood derived
   from five idealised profiles is shrunk towards uninformative in proportion to how little is
   behind it, rather than competing at face value with one estimated from 60,000 patients.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.core.config import get_settings

#: What "this finding is not listed for this condition" is worth — and it is worth very different
#: things in the two halves of the knowledge base, which is why it is not one number.
#:
#: For a condition estimated from tens of thousands of patients, the build pruned anything under
#: 1%, so absence really does mean "under one percent".
UNLISTED_LIKELIHOOD_ESTIMATED = 0.005
#: For a condition described by five to ten idealised profiles, absence means only "those few
#: profiles did not mention it". That is weak evidence, and treating it as strong was a mistake
#: worth recording: urinary tract infection lists urinary symptoms and nothing else, so a patient
#: with a urinary complaint *and a fever* was penalised for the fever — the dataset simply never
#: wrote it down. One unlisted finding at 0.005 deletes a diagnosis outright, which is the classic
#: way a naive-Bayes symptom checker talks itself out of the right answer.
UNLISTED_LIKELIHOOD_PROFILES = 0.1

#: Likelihoods from the original symptom-disease set rest on 5–10 idealised profiles and are nearly
#: all 0 or 1. Taken at face value they would beat estimates from tens of thousands of patients
#: every time. Each is shrunk towards 0.5 as though this many uninformative observations had been
#: added, which is small enough to keep the signal and large enough to stop 1.0 meaning certainty.
SHRINKAGE_OBSERVATIONS = 4.0

#: How much the evidence must move the ranking before an answer is offered at all. The Jensen-
#: Shannon divergence between the prior and the posterior, in bits, where 0 is "the findings
#: changed nothing" and 1 is "they changed everything".
#:
#: **E6 found that this threshold never fires.** Across 8,000 held-out DDXPlus patients the median
#: divergence from a single finding is already 0.93, and every value from 0.0 to 0.1 produced
#: identical results in every regime. It is kept because a finding from the profile-based half of
#: the knowledge base could in principle leave the posterior flat where a DDXPlus evidence key
#: never does — but that is a guard which has not been shown to do anything, not a tuned
#: parameter, and it should be described that way. See docs/e6-conditions.md.
MINIMUM_DIVERGENCE = 0.02

#: Below this many findings nothing is offered regardless of divergence: one finding can move a
#: posterior a long way and still be a single symptom, which is not a presentation.
#:
#: **E6 put this number where the evidence does.** On held-out patients, with a wrong answer
#: counted as three times as costly as an abstention, answering from one finding scores -0.26 and
#: answering from two scores +0.24 against top-3 — the sign change lands exactly here. Judged
#: against top-1 instead, three would be the right floor; the product shows a ranked differential
#: of five with a probability on each, so top-3 is the claim being scored. Both figures are
#: reported in docs/e6-conditions.md so the choice of criterion can be argued with.
MINIMUM_FINDINGS = 2


@dataclass(frozen=True)
class Tuning:
    """The five numbers above, in one place, so they can be varied rather than edited.

    Every one of them was chosen by hand to make a handful of clinical pictures come out sensibly.
    That is a defensible way to get started and an indefensible way to finish, so they are a value
    a caller passes in: the evaluation in `app/services/condition_eval.py` sweeps them on the
    DDXPlus validation split and reports the result on the held-out test split. The defaults are
    the hand-set ones until that sweep says otherwise.
    """

    unlisted_estimated: float = UNLISTED_LIKELIHOOD_ESTIMATED
    unlisted_profiles: float = UNLISTED_LIKELIHOOD_PROFILES
    shrinkage: float = SHRINKAGE_OBSERVATIONS
    minimum_divergence: float = MINIMUM_DIVERGENCE
    minimum_findings: int = MINIMUM_FINDINGS


DEFAULT_TUNING = Tuning()


def _normalise_finding(name: str) -> str:
    """Compare finding names without caring about case, separators or a `kaggle:` prefix."""
    cleaned = name.strip().lower().removeprefix("kaggle:")
    return re.sub(r"[^a-z0-9]+", "_", cleaned).strip("_")


class KnowledgeBaseError(RuntimeError):
    """The knowledge base is missing or unreadable, which is a deployment fault, not a bad input."""


@dataclass(frozen=True)
class Condition:
    """One condition, its likelihoods, and where each number came from."""

    id: str
    name: str
    icd10: str | None
    severity: int | None
    sources: tuple[str, ...]
    prevalence: float | None
    prevalence_source: str
    likelihoods: dict[str, float]
    #: Distinct profiles behind the likelihoods, when they come from the profile-based source.
    profiles: int | None = None

    @property
    def from_profiles(self) -> bool:
        return self.profiles is not None

    def likelihood(self, finding: str, tuning: Tuning = DEFAULT_TUNING) -> float:
        """P(finding | this condition), shrunk if it rests on very few observations.

        Shrinkage applies only to a likelihood that was actually **observed**. A finding the build
        pruned is not an observation with a small sample behind it — it is a finding this condition
        is not associated with — so it keeps the floor. Shrinking the floor as well was a real bug
        here: it turned "urinary symptoms have nothing to do with this" into 0.225 for every
        five-profile condition, which flattened the differential so far that AIDS could compete for
        a urinary complaint on the strength of fever alone. That is the original bug wearing a
        different hat.
        """
        if finding not in self.likelihoods:
            return tuning.unlisted_profiles if self.from_profiles else tuning.unlisted_estimated
        value = self.likelihoods[finding]
        if not self.from_profiles or self.profiles is None:
            return value
        weight = self.profiles
        return (value * weight + 0.5 * tuning.shrinkage) / (weight + tuning.shrinkage)


@dataclass(frozen=True)
class Finding:
    """One answerable thing, as the knowledge base knows it."""

    id: str
    question: str
    kind: str
    source: str
    antecedent: bool = False
    assembled_from: dict[str, list[str]] = field(default_factory=dict)

    @property
    def canonical(self) -> bool:
        """True for the findings both halves of the knowledge base have an opinion about."""
        return self.source == "crosswalk"


@dataclass(frozen=True)
class KnowledgeBase:
    conditions: tuple[Condition, ...]
    findings: dict[str, Finding]
    built_from: dict[str, Any]
    #: Every name a finding answers to — its own id, and each source key the crosswalk folds into
    #: it — normalised. Built once on load, because a frozen dataclass holding dicts is not
    #: hashable and so cannot memoise a method of its own.
    index: dict[str, str] = field(default_factory=dict)

    @property
    def by_id(self) -> dict[str, Condition]:
        return {condition.id: condition for condition in self.conditions}

    def canonical_findings(self) -> tuple[Finding, ...]:
        return tuple(finding for finding in self.findings.values() if finding.canonical)

    def finding_for(self, name: str) -> str | None:
        """The finding a caller means by `name`, or None if the knowledge base has no such thing.

        Callers speak the original dataset's vocabulary — `high_fever`, `skin_rash` — because that
        is what the symptom catalogue and every existing screen use. Those names are translated to
        the canonical findings through the committed crosswalk, so a request does not have to know
        that the knowledge base was assembled from three sources with three vocabularies.
        """
        return self.index.get(_normalise_finding(name))

    def questions(self, ids: tuple[str, ...]) -> tuple[Finding, ...]:
        return tuple(self.findings[key] for key in ids if key in self.findings)

    def priors(self) -> dict[str, float]:
        """A prior per condition, assembled from sources that do not share a scale.

        **Frequencies are comparable only within the source that measured them.** DDXPlus says
        URTI is 6% of its generated presentations; the Columbia database says hypertension is 10%
        of diagnoses in discharge summaries. Those two numbers cannot be put in one distribution:
        the first is a share of people walking in, the second a share of people admitted, and
        normalising them together made hypertension outrank meningitis-shaped presentations on
        prior alone.

        So each source is normalised **within itself**, and the sources are then mixed in
        proportion to how many conditions each contributes. That mixing weight assumes a condition
        from one source is as likely to present as a condition from another, which is not true
        either — but it is a stated assumption about coverage rather than an arithmetic error
        about scale.

        A condition no source covers is given the median of its source group rather than dropped,
        because dropping it would delete it from every differential in silence.
        """
        groups: dict[str, list[Condition]] = {}
        for condition in self.conditions:
            groups.setdefault(condition.prevalence_source, []).append(condition)

        combined: dict[str, float] = {}
        total_conditions = sum(len(members) for members in groups.values()) or 1
        for members in groups.values():
            known = sorted(c.prevalence for c in members if c.prevalence)
            fallback = known[len(known) // 2] if known else 1.0
            within = {c.id: (c.prevalence or fallback) for c in members}
            scale = sum(within.values()) or 1.0
            weight = len(members) / total_conditions
            for key, value in within.items():
                combined[key] = weight * value / scale

        total = sum(combined.values()) or 1.0
        return {key: value / total for key, value in combined.items()}


@dataclass(frozen=True)
class Candidate:
    condition: Condition
    probability: float
    rank: int
    #: The findings that argued for this condition, most telling first.
    supported_by: tuple[str, ...]


@dataclass(frozen=True)
class Ranking:
    """What the knowledge base makes of a set of findings — including "not enough"."""

    candidates: tuple[Candidate, ...]
    enough_information: bool
    divergence: float
    findings_used: tuple[str, ...]
    findings_unknown: tuple[str, ...]
    #: When there is not enough: the findings that would separate the leaders fastest.
    ask_about: tuple[Finding, ...] = ()
    reason: str = ""


def _load(directory: Path) -> KnowledgeBase:
    conditions_file = directory / "conditions.json"
    evidence_file = directory / "evidence.json"
    sources_file = directory / "sources.json"
    if not conditions_file.exists() or not evidence_file.exists():
        raise KnowledgeBaseError(
            f"No condition knowledge base in {directory}. Build it with: "
            "python -m scripts.fetch_conditions && python -m scripts.build_condition_kb"
        )

    conditions = tuple(
        Condition(
            id=item["id"],
            name=item["name"],
            icd10=item.get("icd10"),
            severity=item.get("severity"),
            sources=tuple(item.get("sources", ())),
            prevalence=(item.get("prevalence") or {}).get("value"),
            prevalence_source=(item.get("prevalence") or {}).get("source", "none"),
            likelihoods=dict(item.get("evidence", {})),
            profiles=item.get("profiles"),
        )
        for item in json.loads(conditions_file.read_text())["conditions"]
    )
    findings = {
        key: Finding(
            id=key,
            question=value.get("question", key),
            kind=value.get("kind", "binary"),
            source=value.get("source", "unknown"),
            antecedent=bool(value.get("antecedent")),
            assembled_from=value.get("assembled_from", {}),
        )
        for key, value in json.loads(evidence_file.read_text())["evidence"].items()
    }
    built_from: dict[str, Any] = {}
    if sources_file.exists():
        built_from = json.loads(sources_file.read_text()).get("report", {})

    # A finding's own id first, then the source keys folded into it, so a canonical finding wins
    # a collision with the source key it was assembled from.
    index: dict[str, str] = {_normalise_finding(key): key for key in findings}
    for key, finding in findings.items():
        if finding.canonical:
            for source_keys in finding.assembled_from.values():
                for source_key in source_keys:
                    index[_normalise_finding(source_key)] = key

    return KnowledgeBase(conditions=conditions, findings=findings, built_from=built_from, index=index)


@lru_cache(maxsize=1)
def get_knowledge_base() -> KnowledgeBase:
    """The knowledge base, read once. Its files are committed and change only with a deploy."""
    return _load(Path(get_settings().CONDITION_KB_DIR))


def _jensen_shannon(first: dict[str, float], second: dict[str, float]) -> float:
    """Divergence between two distributions over the same conditions, in bits, 0 to 1."""
    keys = set(first) | set(second)
    middle = {key: (first.get(key, 0.0) + second.get(key, 0.0)) / 2 for key in keys}

    def relative(distribution: dict[str, float]) -> float:
        total = 0.0
        for key in keys:
            p, m = distribution.get(key, 0.0), middle[key]
            if p > 0 and m > 0:
                total += p * math.log2(p / m)
        return total

    return max(0.0, (relative(first) + relative(second)) / 2)


def rank(
    present: list[str],
    *,
    absent: list[str] | None = None,
    limit: int = 5,
    knowledge_base: KnowledgeBase | None = None,
    tuning: Tuning = DEFAULT_TUNING,
) -> Ranking:
    """Rank conditions by P(condition | findings), or say there is not enough to rank them.

    `absent` is only what was **asked and denied**. A finding nobody was asked about is unknown,
    not absent, and treating silence as a denial is how a symptom checker talks itself out of the
    right answer: a patient who was never asked about chest pain has not told you they have none.
    """
    base = knowledge_base or get_knowledge_base()
    denied = absent or []

    known = set(base.findings)
    used = tuple(f for f in present if f in known)
    denied_used = tuple(f for f in denied if f in known)
    unknown = tuple(f for f in [*present, *denied] if f not in known)

    priors = base.priors()
    posteriors: dict[str, float] = {}
    support: dict[str, list[tuple[float, str]]] = {}

    for condition in base.conditions:
        log_probability = math.log(priors[condition.id])
        reasons: list[tuple[float, str]] = []
        for finding in used:
            likelihood = condition.likelihood(finding, tuning)
            log_probability += math.log(likelihood)
            reasons.append((likelihood, finding))
        for finding in denied_used:
            log_probability += math.log(max(1e-6, 1.0 - condition.likelihood(finding, tuning)))
        posteriors[condition.id] = log_probability
        support[condition.id] = sorted(reasons, reverse=True)

    largest = max(posteriors.values())
    weights = {key: math.exp(value - largest) for key, value in posteriors.items()}
    total = sum(weights.values())
    posterior = {key: value / total for key, value in weights.items()}

    divergence = _jensen_shannon(priors, posterior)
    by_id = base.by_id
    ordered = sorted(posterior.items(), key=lambda pair: -pair[1])

    enough = len(used) >= tuning.minimum_findings and divergence >= tuning.minimum_divergence
    reason = ""
    if not used:
        reason = "No recognised findings were given, so there is nothing to reason from."
    elif len(used) < tuning.minimum_findings:
        reason = (
            f"Only {len(used)} finding was given. One symptom is consistent with too much to "
            "narrow down, however confident a model would look about it."
        )
    elif divergence < tuning.minimum_divergence:
        reason = (
            "These findings barely change which conditions are likely, so any ranking would be "
            "reporting how common things are rather than anything about this presentation."
        )

    candidates = tuple(
        Candidate(
            condition=by_id[condition_id],
            probability=round(probability, 4),
            rank=position,
            supported_by=tuple(name for _, name in support[condition_id][:3]),
        )
        for position, (condition_id, probability) in enumerate(ordered[:limit], start=1)
    )

    return Ranking(
        candidates=candidates if enough else (),
        enough_information=enough,
        divergence=round(divergence, 4),
        findings_used=used,
        findings_unknown=unknown,
        ask_about=() if enough else _most_discriminating(base, posterior, used, denied_used),
        reason=reason,
    )


def _most_discriminating(
    base: KnowledgeBase,
    posterior: dict[str, float],
    already_present: tuple[str, ...],
    already_absent: tuple[str, ...],
    limit: int = 5,
) -> tuple[Finding, ...]:
    """The canonical findings whose answer would most change the ranking.

    Scored by how evenly a finding splits the current posterior mass: a finding half the likely
    conditions share and half do not halves the field whichever way it is answered, while one that
    nearly every candidate shares tells you nothing. This is the standard greedy information-gain
    question selection, restricted to the canonical findings so that both halves of the knowledge
    base can answer it.
    """
    asked = set(already_present) | set(already_absent)
    by_id = base.by_id
    leaders = sorted(posterior.items(), key=lambda pair: -pair[1])[:20]
    scored: list[tuple[float, Finding]] = []
    for finding in base.canonical_findings():
        if finding.id in asked:
            continue
        share = sum(weight * by_id[condition_id].likelihood(finding.id) for condition_id, weight in leaders)
        mass = sum(weight for _, weight in leaders) or 1.0
        fraction = share / mass
        scored.append((abs(fraction - 0.5), finding))
    scored.sort(key=lambda pair: pair[0])
    return tuple(finding for _, finding in scored[:limit])
