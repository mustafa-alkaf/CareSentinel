"""The one list of symptoms the system can name, assembled from the two that exist.

CareSentinel has two symptom vocabularies and needs both. The **red-flag rules** declare around
forty symptoms, each with a question written for the person answering it, and those are the only
names the rules can reason about. The **classifier** was trained on a public dataset with 132
binary columns, and those are the only names it can read. The two overlap, and where they do the
rule file says so in `dataset_column`.

Reading a complaint into only one of them is what a first version did, and it failed in a way worth
recording: somebody describing itching and a rash had nothing extracted at all, because none of
those words are red-flag vocabulary. The classifier was then handed an empty feature vector for a
complaint that is almost entirely *its* vocabulary.

So extraction reads into the union, and the difference between the two halves is kept rather than
flattened:

* A term the rules know can be **asked about** — there is a reviewed question for it — and reaches
  the rules.
* A term only the dataset knows is **recorded, never asked**: no rule is waiting on it, so nothing
  would know what to do with the answer. It reaches the classifier and nothing else.

Neither half is widened to cover the other. A question for a dataset column would be a question
nobody wrote, and a rule over one would be a rule nobody reviewed.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache

from app.ml.artifacts import symptom_columns
from app.services.triage_rules import Ruleset, get_ruleset

__all__ = ["MappedSymptoms", "Term", "Vocabulary", "get_vocabulary", "vocabulary_of"]

#: Dataset column names that read badly when spaced out, where the published file has its own
#: typos and stray spaces. Left alone in the data — the column name is the model's feature name
#: and renaming it would break the model — and given a readable label here.
_LABELS = {
    "dischromic _patches": "Discoloured patches of skin",
    "spotting_ urination": "Spotting when passing urine",
    "foul_smell_of urine": "Urine that smells unpleasant",
    "toxic_look_(typhos)": "Looking severely unwell",
    "yellowing_of_eyes": "Yellowing of the eyes",
    "swelled_lymph_nodes": "Swollen lymph nodes",
    "puffy_face_and_eyes": "Puffiness of the face and eyes",
    "extra_marital_contacts": "Sex outside a regular relationship",
    "receiving_blood_transfusion": "A blood transfusion",
    "receiving_unsterile_injections": "An injection with unsterile equipment",
}


@dataclass(frozen=True, slots=True)
class Term:
    """One symptom the system can name, and what it can do with it."""

    name: str
    label: str
    #: The reviewed question, where a rule asks about this symptom. Empty otherwise — and an empty
    #: question is precisely what makes a term recordable but not askable.
    question: str = ""
    #: The classifier's column for this symptom, where there is one.
    dataset_column: str | None = None
    #: True when the red-flag rules declare this name and can reason about it.
    in_rules: bool = False

    @property
    def can_be_asked(self) -> bool:
        return bool(self.question)


@dataclass(frozen=True, slots=True)
class MappedSymptoms:
    """Symptom names translated into the classifier's columns, and what had no column."""

    columns: tuple[str, ...] = ()
    #: Names with no column, so the classifier never saw them. Reported rather than dropped
    #: silently: a red flag the dataset never asks about is a gap worth seeing.
    unmapped: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Vocabulary:
    """Every name the system can record, with the two vocabularies still distinguishable."""

    terms: Mapping[str, Term]
    ruleset_version: str

    @property
    def askable(self) -> tuple[str, ...]:
        return tuple(name for name, term in self.terms.items() if term.can_be_asked)

    def labels(self) -> Mapping[str, str]:
        return {name: term.label for name, term in self.terms.items()}

    def known(self, names: Iterable[str]) -> tuple[frozenset[str], frozenset[str]]:
        """Split names into those this vocabulary holds and those it does not, after tidying.

        The tidying is deliberately small: case, spaces for underscores, hyphens for underscores.
        A model answering "Chest Pain" meant `chest_pain`; one answering "crushing chest pressure"
        meant something it was told not to say, and guessing at it is how invented symptoms get in.
        """
        held: set[str] = set()
        missing: set[str] = set()
        for name in names:
            cleaned = name.strip().lower().replace(" ", "_").replace("-", "_")
            if cleaned in self.terms:
                held.add(cleaned)
            elif cleaned:
                missing.add(cleaned)
        return frozenset(held), frozenset(missing)

    def columns_for(self, names: Iterable[str]) -> MappedSymptoms:
        """The classifier's own column names for these symptoms.

        A name that *is* a column passes straight through; a rule-set name is translated by its
        `dataset_column`; anything with neither is reported as unmapped. Passing an untranslated
        name to the classifier would not error — it would quietly become a column of zeros.
        """
        columns: list[str] = []
        unmapped: list[str] = []
        for name in sorted(set(names)):
            term = self.terms.get(name)
            column = term.dataset_column if term is not None else None
            (columns if column else unmapped).append(column or name)
        return MappedSymptoms(columns=tuple(dict.fromkeys(columns)), unmapped=tuple(unmapped))


def vocabulary_of(ruleset: Ruleset, columns: Sequence[str]) -> Vocabulary:
    """Merge one rule set with one set of dataset columns. Pure, for the tests and the experiments."""
    terms: dict[str, Term] = {}
    for name, spec in ruleset.symptoms.items():
        terms[name] = Term(
            name=name,
            label=spec.label,
            question=spec.question,
            dataset_column=spec.dataset_column,
            in_rules=True,
        )
    for column in columns:
        # A column the rules already cover under this exact name keeps the rule's label and
        # question; one the rules cover under a different name is reached through that name, and
        # is added here too so that a model answering with the column name is still understood.
        existing = terms.get(column)
        if existing is None:
            terms[column] = Term(name=column, label=_label(column), dataset_column=column)
        elif existing.dataset_column is None:
            terms[column] = Term(
                name=existing.name,
                label=existing.label,
                question=existing.question,
                dataset_column=column,
                in_rules=True,
            )
    return Vocabulary(terms=dict(sorted(terms.items())), ruleset_version=ruleset.version)


@lru_cache
def get_vocabulary() -> Vocabulary:
    return vocabulary_of(get_ruleset(), symptom_columns())


def _label(column: str) -> str:
    if column in _LABELS:
        return _LABELS[column]
    spaced = " ".join(column.replace("_", " ").split())
    return spaced[:1].upper() + spaced[1:]
