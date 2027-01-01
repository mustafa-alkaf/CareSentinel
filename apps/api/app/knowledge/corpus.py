"""The knowledge corpus: what the assistant is allowed to answer from.

A grounded answer needs something to be grounded *in*, and that something has to be checkable. So
the corpus is not scraped text: it is assembled from the reference data CareSentinel already runs
on, which means every passage can name the file, the version and the entry it came from, and a
reviewer can open that entry and see whether the answer was fair to it.

Eight kinds of passage, all from files in this repository:

| Kind | From | Count |
|---|---|---|
| `red_flag_rule` | `data/triage/red-flags.yaml` | 47 |
| `drug` | `data/formulary/formulary.json` | 66 |
| `interaction` | the same file | 33 |
| `drug_class` | the same file | ~16 |
| `lab_panel` | `data/labs/catalogue.json` | 9 |
| `condition` | `data/symptom-disease/*.csv` | 41 |
| `urgency` | `data/triage/condition-urgency.yaml` | 41 |
| `scoring` | the NEWS2 implementation | 1 |

What this corpus is *not* is a medical library. It holds the clinic's own reference data and
simplified teaching summaries of public guidance; it does not hold the guidance itself, and no
passage is a quotation. Where a passage rests on published guidance, it names it — and the answer
that uses it has to carry that name too, so nobody mistakes the summary for the source. The
question set for the grounding experiment is written against this corpus, and the experiment
reports what the corpus does not cover.

Passages are whole entries, not sliced text. A drug, a rule, a panel and a condition are each
short enough to stand alone, and keeping them whole means a citation points at something a person
can look up rather than at "chunk 14".
"""

import ast
import csv
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from hashlib import blake2b, sha256
from pathlib import Path
from typing import Any

from app.services.condition_urgency import UrgencyMap, get_urgency_map
from app.services.formulary import get_formulary
from app.services.lab_catalogue import get_catalogue
from app.services.triage_rules import (
    AllCondition,
    AnyCondition,
    Condition,
    FactCondition,
    NotCondition,
    ObservationCondition,
    Ruleset,
    SymptomCondition,
    get_ruleset,
)

__all__ = ["Corpus", "Passage", "build_corpus", "get_corpus", "slug"]

# A passage longer than this is split on paragraph boundaries. None of the current sources produce
# one, but a corpus that silently truncated would be worse than one that splits.
MAX_PASSAGE_CHARACTERS = 1600


@dataclass(frozen=True, slots=True)
class Passage:
    """One thing the assistant may cite, and everything needed to check the citation."""

    kind: str
    source_id: str
    title: str
    body: str
    #: Repository-relative file the passage was built from.
    path: str
    #: The version of that file, so a citation pins a revision and not just a name.
    source_version: str
    #: The published guidance this rests on, where there is one. Empty when the passage is the
    #: clinic's own reference data, which is itself the authority for questions about the clinic.
    origin: str = ""
    tags: tuple[str, ...] = ()

    @property
    def reference(self) -> str:
        """The short, stable handle an answer cites: `drug:ciprofloxacin`."""
        return f"{self.kind}:{self.source_id}"

    @property
    def citation(self) -> str:
        """The human-readable citation shown beside an answer."""
        base = f"{self.title} — {self.path} ({self.source_version})"
        return f"{base}, after {self.origin}" if self.origin else base

    @property
    def text(self) -> str:
        """Title and body together: what is embedded, and what a model is shown."""
        return f"{self.title}\n{self.body}"

    @property
    def sha256(self) -> str:
        return sha256(self.text.encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class Corpus:
    """Every passage, with a version that changes whenever any passage does."""

    passages: tuple[Passage, ...]
    #: Version of each file the corpus was built from, for the record.
    components: Mapping[str, str]

    def __post_init__(self) -> None:
        seen: dict[str, str] = {}
        for passage in self.passages:
            if passage.reference in seen:
                raise ValueError(f"two passages share the reference {passage.reference}")
            seen[passage.reference] = passage.title
        if not self.passages:
            raise ValueError("the corpus is empty")

    def select(self, references: Sequence[str]) -> tuple["Passage", ...]:
        """The named passages, in the order named, skipping any reference the corpus does not hold.

        Skipping rather than raising: a condition the urgency map knows and the catalogue does not
        describe is a gap in the reference data, and an explanation built from the passages that do
        exist is better than no explanation at all.
        """
        held = {passage.reference: passage for passage in self.passages}
        return tuple(held[reference] for reference in dict.fromkeys(references) if reference in held)

    @property
    def checksum(self) -> str:
        """A hash over every passage, so a rebuild that changed nothing produces the same id."""
        digest = sha256()
        for passage in sorted(self.passages, key=lambda item: item.reference):
            digest.update(passage.reference.encode())
            digest.update(b"\0")
            digest.update(passage.text.encode())
            digest.update(b"\0")
        return digest.hexdigest()

    @property
    def version(self) -> str:
        """`<component versions>+<content hash>`: readable, and different when the content is."""
        versions = {self.components[name] for name in sorted(self.components)}
        components = (
            versions.pop() if len(versions) == 1 else "-".join(self.components[n] for n in sorted(self.components))
        )
        return f"{components}+{self.checksum[:8]}"

    def by_kind(self, kind: str) -> tuple[Passage, ...]:
        return tuple(passage for passage in self.passages if passage.kind == kind)

    def get(self, reference: str) -> Passage | None:
        for passage in self.passages:
            if passage.reference == reference:
                return passage
        return None

    @property
    def counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for passage in self.passages:
            counts[passage.kind] = counts.get(passage.kind, 0) + 1
        return counts


def build_corpus(
    *,
    ruleset: Ruleset | None = None,
    urgency: UrgencyMap | None = None,
    formulary: Any | None = None,
    catalogue: Any | None = None,
    symptom_data_dir: Path | None = None,
) -> Corpus:
    """Assemble the whole corpus from the reference data. Deterministic: no clock, no randomness."""
    from app.core.config import get_settings

    settings = get_settings()
    rules = ruleset or get_ruleset()
    urgencies = urgency or get_urgency_map()
    drugs = formulary or get_formulary()
    labs = catalogue or get_catalogue()
    data_dir = symptom_data_dir or settings.SYMPTOM_DATA_DIR

    passages: list[Passage] = [
        *_red_flag_passages(rules),
        *_formulary_passages(drugs),
        *_lab_passages(labs),
        *_condition_passages(data_dir),
        *_urgency_passages(urgencies),
        *_scoring_passages(),
    ]
    split = tuple(part for passage in passages for part in _split(passage))
    return Corpus(
        passages=split,
        components={
            "red-flags": rules.version,
            "formulary": drugs.version,
            "labs": labs.version,
            "urgency": urgencies.version,
        },
    )


# --- Red-flag rules ------------------------------------------------------------------------


def _red_flag_passages(ruleset: Ruleset) -> Iterable[Passage]:
    path = "data/triage/red-flags.yaml"
    for rule in ruleset.rules:
        source = ruleset.sources.get(rule.source)
        origin = f"{source.title} ({source.publisher})" if source else ""
        body = (
            f"Urgency: {rule.level.value}. Category: {rule.category}.\n"
            f"This rule fires when {_describe(rule.when, ruleset)}.\n"
            f"Why: {rule.rationale}\n"
            f"What to do: {rule.advice}"
        )
        yield Passage(
            kind="red_flag_rule",
            source_id=rule.id,
            title=rule.title,
            body=body,
            path=path,
            source_version=ruleset.version,
            origin=origin,
            tags=("red flag", rule.category, rule.level.value),
        )


def _describe(condition: Condition, ruleset: Ruleset) -> str:
    """Render a rule's condition as English, so a rule can be retrieved by what it is about.

    A passage reading "fires when oxygen saturation is at most 91%" is findable by somebody asking
    about low oxygen; the parsed tree is not.
    """
    match condition:
        case SymptomCondition(name=name):
            spec = ruleset.symptoms.get(name)
            return spec.label.lower() if spec else name.replace("_", " ")
        case FactCondition(name=name):
            spec = ruleset.facts.get(name)
            return spec.label.lower() if spec else name.replace("_", " ")
        case ObservationCondition(name=name, at_least=low, at_most=high):
            observation = ruleset.observations.get(name)
            label = observation.label.lower() if observation else name.replace("_", " ")
            unit = f" {observation.unit}" if observation and observation.unit else ""
            if low is not None and high is not None:
                return f"{label} is between {low:g} and {high:g}{unit}"
            if low is not None:
                return f"{label} is at least {low:g}{unit}"
            if high is not None:
                return f"{label} is at most {high:g}{unit}"
            return f"{label} is recorded"
        case AllCondition(parts=parts):
            return " and ".join(_describe(part, ruleset) for part in parts)
        case AnyCondition(parts=parts):
            return "(" + " or ".join(_describe(part, ruleset) for part in parts) + ")"
        case NotCondition(part=part):
            return f"there is no {_describe(part, ruleset)}"
    return "its conditions are met"


# --- The formulary -------------------------------------------------------------------------


def _formulary_passages(formulary: Any) -> Iterable[Passage]:
    path = "data/formulary/formulary.json"
    version = formulary.version
    classes = formulary.classes

    for drug in sorted(formulary.drugs.values(), key=lambda item: item.code):
        products = "; ".join(f"{product.strength} {product.form} ({product.route})" for product in drug.products)
        class_names = ", ".join(classes[code].name for code in drug.classes if code in classes) or "unclassified"
        lines = [f"Drug classes: {class_names}.", f"Available as: {products}."]
        if drug.synonyms:
            lines.insert(0, f"Also known as: {', '.join(drug.synonyms)}.")
        if getattr(drug, "caution", None):
            lines.append(f"Caution: {drug.caution}")
        lines.append(
            "CareSentinel checks every prescription of this medicine for allergies, interactions and "
            "duplicate therapy before it can be signed."
        )
        yield Passage(
            kind="drug",
            source_id=drug.code,
            title=drug.name,
            body="\n".join(lines),
            path=path,
            source_version=version,
            tags=("formulary", "medicine", *drug.classes),
        )

    for entry in sorted(classes.values(), key=lambda item: item.code):
        lines = [f"Medicines in this class: {', '.join(_class_members(formulary, entry.code)) or 'none listed'}."]
        if entry.cross_reactive:
            names = ", ".join(classes[code].name for code in entry.cross_reactive if code in classes)
            lines.append(
                f"An allergy to this class is treated as a possible allergy to: {names}. "
                "A prescription that crosses it raises an allergy alert."
            )
        if entry.duplicate_severity:
            lines.append(
                f"Prescribing two medicines from this class at once raises a "
                f"{entry.duplicate_severity.value} duplicate-therapy alert."
            )
        yield Passage(
            kind="drug_class",
            source_id=entry.code,
            title=f"{entry.name} (drug class)",
            body="\n".join(lines),
            path=path,
            source_version=version,
            tags=("formulary", "drug class"),
        )

    for interaction in formulary.rules:
        # Most interaction rules are written between drug *classes*, which is what makes them
        # worth having: one rule covers every anticoagulant against every NSAID. But a clinician
        # asks about warfarin and ibuprofen, and a passage that says only "anticoagulant with
        # NSAID" cannot be found by either name — the rule that answers the question was invisible
        # to a search for it. So each class side is expanded into the medicines it covers.
        applies = _applies_to(interaction, formulary)
        yield Passage(
            kind="interaction",
            source_id=interaction.id,
            title=f"Interaction: {_side(interaction.a, formulary)} with {_side(interaction.b, formulary)}",
            body=(
                f"Severity: {interaction.severity.value}.\n"
                + (f"{applies}\n" if applies else "")
                + f"Effect: {interaction.effect}\n"
                f"Advice: {interaction.advice}\n"
                + (
                    "A contraindicated pair is refused outright; a major alert needs a written reason, "
                    "which is kept with the prescription."
                    if interaction.severity.value in {"contraindicated", "major"}
                    else "The alert is kept with the prescription."
                )
            ),
            path=path,
            source_version=version,
            tags=("formulary", "interaction", interaction.severity.value),
        )


def _class_members(formulary: Any, code: str) -> list[str]:
    return sorted(drug.name for drug in formulary.drugs.values() if code in drug.classes)


def _applies_to(interaction: Any, formulary: Any) -> str:
    """Name the medicines a class-level interaction actually covers, so it can be found by them.

    Empty when both sides already name individual drugs: the title says it, and repeating it would
    only weight those names twice.
    """
    if not any(item.startswith("class:") for item in (*interaction.a, *interaction.b)):
        return ""
    left, right = _side_members(interaction.a, formulary), _side_members(interaction.b, formulary)
    if not left or not right:
        return ""
    return f"Applies to any of: {', '.join(left)} — taken with any of: {', '.join(right)}."


def _side_members(side: Sequence[str], formulary: Any) -> list[str]:
    """Every medicine on one side of a rule: the drug itself, or a class's members."""
    names: set[str] = set()
    for item in side:
        kind, _, code = item.partition(":")
        if kind == "class":
            names.update(_class_members(formulary, code))
        elif (drug := formulary.drugs.get(code)) is not None:
            names.add(drug.name)
    return sorted(names)


def _side(side: Sequence[str], formulary: Any) -> str:
    names = []
    classes = {code: entry.name for code, entry in formulary.classes.items()}
    drugs = {code: drug.name for code, drug in formulary.drugs.items()}
    for item in sorted(side):
        # Both sides are written `class:<code>` or `drug:<code>`. Looking a drug up by the whole
        # string found nothing and fell back to printing it, so 22 of the 33 interaction passages
        # were titled "Interaction: drug:simvastatin with drug:clarithromycin" -- a citation naming
        # an internal code to a clinician, in the part of the passage retrieval weights most.
        kind, _, code = item.partition(":")
        names.append(classes.get(code, code) if kind == "class" else drugs.get(code, code))
    return " or ".join(names)


# --- The laboratory catalogue -----------------------------------------------------------------


def _lab_passages(catalogue: Any) -> Iterable[Passage]:
    path = "data/labs/catalogue.json"
    for panel in sorted(catalogue.panels.values(), key=lambda item: item.code):
        lines = [f"Specimen: {panel.specimen}.", "Analytes and reference ranges:"]
        for analyte in panel.analytes:
            ranges = "; ".join(_range(entry) for entry in analyte.ranges)
            line = f"- {analyte.name} ({analyte.unit}): {ranges}"
            critical = []
            if analyte.critical_low is not None:
                critical.append(f"below {analyte.critical_low:g}")
            if analyte.critical_high is not None:
                critical.append(f"above {analyte.critical_high:g}")
            if critical:
                line += f". Critical {' or '.join(critical)} {analyte.unit}"
            if analyte.note:
                line += f". {analyte.note.rstrip('.')}"
            lines.append(line + ".")
        lines.append(
            "Results are flagged on the server against the range for that patient's sex and age, and a "
            "patient sees a result only after a doctor has reviewed it."
        )
        yield Passage(
            kind="lab_panel",
            source_id=panel.code,
            title=f"{panel.name} (laboratory panel)",
            body="\n".join(lines),
            path=path,
            source_version=catalogue.version,
            tags=("laboratory", "reference range"),
        )


def _range(entry: Any) -> str:
    bounds = []
    if entry.low is not None:
        bounds.append(f"{entry.low:g}")
    if entry.high is not None:
        bounds.append(f"{entry.high:g}")
    span = "-".join(bounds) if bounds else "no stated range"
    qualifiers = []
    if getattr(entry, "sex", None):
        qualifiers.append(str(entry.sex))
    if entry.min_age is not None:
        qualifiers.append(f"age {entry.min_age} and over")
    return f"{span} ({', '.join(qualifiers)})" if qualifiers else span


# --- The condition catalogue -------------------------------------------------------------------


def _condition_passages(data_dir: Path) -> Iterable[Passage]:
    """One passage per condition, from the public symptom-disease dataset.

    The dataset's advice columns are coarse — "avoid fatty spicy food" is not clinical guidance —
    so every passage says where it came from and what it is not.

    **The dataset's `medications.csv` is deliberately not used.** Its medication lists are shifted
    by one row for fourteen conditions, which puts compression stockings and leg elevation under
    *Heart attack* and isotretinoin under *vertigo*. The legacy application displayed that column
    to patients. `python -m scripts.audit_dataset_advice` reproduces the finding, and
    docs/knowledge-corpus.md records it. Medicine information in this corpus comes from the
    curated formulary instead, which is the only place CareSentinel lets a medicine be named.
    """
    path = "data/symptom-disease"
    descriptions = _csv_map(data_dir / "description.csv", "Disease", "Description")
    diets = _csv_map(data_dir / "diets.csv", "Disease", "Diet")
    workouts = _csv_group(data_dir / "workout_df.csv", "disease", "workout")
    precautions = _precautions(data_dir / "precautions_df.csv")
    version = _dataset_version(data_dir)

    for name in sorted(descriptions):
        lines = [descriptions[name]]
        if steps := precautions.get(name):
            lines.append("Precautions in the catalogue: " + "; ".join(steps) + ".")
        if listed := _listed(diets.get(name)):
            lines.append("Dietary suggestions in the catalogue: " + ", ".join(listed) + ".")
        if advice := workouts.get(name):
            lines.append("Lifestyle suggestions in the catalogue: " + "; ".join(sorted(set(advice))) + ".")
        lines.append(
            "This entry comes from a public teaching dataset, not from clinical guidance. It is general "
            "information and it is not personalised. It names no medicine: the dataset's medication column "
            "is misaligned and is excluded from this corpus, so medicines come from the clinic's formulary."
        )
        yield Passage(
            kind="condition",
            source_id=slug(name),
            title=name.strip(),
            body="\n".join(lines),
            path=path,
            source_version=version,
            origin="the public symptom-disease teaching dataset",
            tags=("condition", "patient information"),
        )


def _csv_map(path: Path, key: str, value: str) -> dict[str, str]:
    rows: dict[str, str] = {}
    if not path.exists():
        return rows
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            name = (row.get(key) or "").strip()
            if name:
                rows.setdefault(name, " ".join((row.get(value) or "").split()))
    return rows


def _csv_group(path: Path, key: str, value: str) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {}
    if not path.exists():
        return groups
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            name = (row.get(key) or "").strip()
            item = " ".join((row.get(value) or "").split())
            if name and item:
                groups.setdefault(name, []).append(item)
    return groups


def _precautions(path: Path) -> dict[str, list[str]]:
    rows: dict[str, list[str]] = {}
    if not path.exists():
        return rows
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            name = (row.get("Disease") or "").strip()
            if not name:
                continue
            steps = [
                " ".join((row.get(column) or "").split())
                for column in ("Precaution_1", "Precaution_2", "Precaution_3", "Precaution_4")
            ]
            rows.setdefault(name, [step for step in steps if step and step.lower() != "nan"])
    return rows


def _listed(value: str | None) -> list[str]:
    """The dataset stores lists as Python literals in a CSV cell; read them as data, never as code."""
    if not value:
        return []
    try:
        parsed = ast.literal_eval(value)
    except (ValueError, SyntaxError):
        return [value]
    if isinstance(parsed, list | tuple):
        return [str(item).strip() for item in parsed if str(item).strip()]
    return [str(parsed)]


def _dataset_version(data_dir: Path) -> str:
    """A short hash of the dataset files, so the corpus version moves if the data does."""
    digest = blake2b(digest_size=6)
    for name in ("description.csv", "diets.csv", "workout_df.csv", "precautions_df.csv"):
        path = data_dir / name
        digest.update(path.read_bytes() if path.exists() else b"")
    return f"dataset-{digest.hexdigest()}"


def slug(name: str) -> str:
    """The stable handle for a name: `(Vertigo) Paroxysmal Positional Vertigo` -> a reference id.

    Public because a caller that already knows which entry it wants — the triage explanation knows
    the condition its own classifier named — builds the reference itself rather than searching.
    """
    return "-".join("".join(ch.lower() if ch.isalnum() else " " for ch in name).split())


# --- Urgency and scoring -------------------------------------------------------------------------


def _urgency_passages(urgency: UrgencyMap) -> Iterable[Passage]:
    path = "data/triage/condition-urgency.yaml"
    for condition in sorted(urgency.conditions.values(), key=lambda item: item.label):
        yield Passage(
            kind="urgency",
            source_id=slug(condition.label),
            title=f"How soon to be seen with {condition.label.strip().lower()}",
            body=(
                f"CareSentinel treats {condition.label.strip()} as {condition.urgency.value}: "
                f"{_urgency_sentence(condition.urgency.value)}\n"
                f"Why: {condition.note}\n"
                "This is the urgency the triage pipeline assigns a condition, not a diagnosis, and red-flag "
                "rules can raise it but never lower it."
            ),
            path=path,
            source_version=urgency.version,
            tags=("triage", "urgency", condition.urgency.value),
        )


def _urgency_sentence(level: str) -> str:
    return {
        "emergency": "help is needed now.",
        "urgent": "it should be assessed within 24 hours.",
        "soon": "it should be seen within the next few days.",
        "routine": "a routine appointment is appropriate.",
    }.get(level, "it should be assessed.")


def _scoring_passages() -> Iterable[Passage]:
    """NEWS2, described from the implementation that actually runs.

    Written here rather than read from a file because the score is code: `app/services/news2.py`
    is the authority, and this passage exists so the copilot can answer "what does a NEWS2 of 7
    mean?" with the thresholds the clinic actually applies. The test for this passage reads those
    thresholds out of the implementation, so the two cannot drift apart silently.
    """
    from app.services.news2 import MINIMUM_AGE

    yield Passage(
        kind="scoring",
        source_id="news2",
        title="NEWS2 early warning score",
        body=(
            "CareSentinel calculates the National Early Warning Score 2 when a nurse records observations, "
            "and stores the score with those observations so it is never recalculated afterwards.\n"
            "Seven parameters are scored, each 0 to 3: respiratory rate, oxygen saturation (scale 1), "
            "whether the patient is on supplemental oxygen, systolic blood pressure, pulse, level of "
            "consciousness (ACVPU) and temperature. Anything other than alert scores 3 for consciousness.\n"
            "Risk bands: 0-4 is low, unless any single parameter scores 3, which is low-medium on its own; "
            "5-6 is medium; 7 or more is high.\n"
            f"A score is produced only when all seven observations are present, and not at all under "
            f"{MINIMUM_AGE}, because NEWS2 is validated for adults. Scale 2, for confirmed hypercapnic "
            "respiratory failure, needs a clinician's decision and is never applied automatically."
        ),
        path="apps/api/app/services/news2.py",
        source_version="RCP-2017",
        origin="the Royal College of Physicians' National Early Warning Score 2 (2017)",
        tags=("scoring", "news2", "deterioration"),
    )


# --- Splitting -------------------------------------------------------------------------------------


def _split(passage: Passage) -> list[Passage]:
    """Split an over-long passage on paragraph boundaries, numbering the parts in the reference."""
    if len(passage.text) <= MAX_PASSAGE_CHARACTERS:
        return [passage]
    from dataclasses import replace

    parts: list[str] = []
    current = ""
    for paragraph in passage.body.split("\n"):
        candidate = f"{current}\n{paragraph}" if current else paragraph
        if len(candidate) > MAX_PASSAGE_CHARACTERS and current:
            parts.append(current)
            current = paragraph
        else:
            current = candidate
    if current:
        parts.append(current)
    return [
        replace(
            passage,
            source_id=f"{passage.source_id}#{index + 1}",
            title=f"{passage.title} (part {index + 1} of {len(parts)})",
            body=part,
        )
        for index, part in enumerate(parts)
    ]


def corpus_summary(corpus: Corpus) -> dict[str, Any]:
    """What the build script prints and the corpus registration stores."""
    return {
        "version": corpus.version,
        "checksum": corpus.checksum,
        "passages": len(corpus.passages),
        "by_kind": corpus.counts,
        "components": dict(corpus.components),
        "characters": sum(len(passage.text) for passage in corpus.passages),
        "with_named_source": sum(1 for passage in corpus.passages if passage.origin),
    }


@lru_cache
def get_corpus() -> Corpus:
    """The corpus, built once. It depends only on files that do not change while the API runs."""
    return build_corpus()


def as_json(corpus: Corpus) -> str:
    """The corpus as JSON, for review and for the thesis appendix."""
    return json.dumps(
        {
            "version": corpus.version,
            "components": dict(corpus.components),
            "passages": [
                {
                    "reference": passage.reference,
                    "title": passage.title,
                    "body": passage.body,
                    "citation": passage.citation,
                    "tags": list(passage.tags),
                }
                for passage in sorted(corpus.passages, key=lambda item: item.reference)
            ],
        },
        indent=2,
        ensure_ascii=False,
    )
