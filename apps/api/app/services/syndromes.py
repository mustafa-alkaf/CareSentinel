"""The syndrome groups in data/surveillance/syndromes.yaml, and the privacy policy beside them.

Validated when it is loaded, like the red-flag rules: a symptom name the vocabulary does not know
stops the API from starting rather than leaving a syndrome that silently matches nobody. A
surveillance system that reports no outbreaks looks exactly like a quiet week.

A syndrome is not a diagnosis. It is a shape a presentation has, counted because counting it
notices something days before the diagnoses are confirmed — which is the only reason surveillance
is worth building at all.
"""

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from app.core.config import get_settings
from app.services.symptom_vocabulary import get_vocabulary

#: The band reported when a date of birth is not recorded, and the district when no address is.
UNKNOWN = "unknown"
#: Codes are matched by their first characters, so a prefix has to look like the start of one:
#: a letter, two digits, and at most four more characters.
_CODE_START = 3
_CODE_LONGEST = 7


class SyndromeError(ValueError):
    """The syndrome file is malformed, and the counts built from it cannot be trusted."""


@dataclass(frozen=True, slots=True)
class Syndrome:
    """One syndrome group, and the two ways a presentation can fall into it."""

    key: str
    label: str
    definition: str
    #: Conjunction of alternatives: every clause needs one of its names present. Fever AND
    #: (cough OR sore throat) is two clauses, which is not the same as one clause of four names.
    clauses: tuple[frozenset[str], ...]
    #: Code prefixes. A visit coded J11.1 matches the prefix J11 whatever the interview said.
    icd10: tuple[str, ...]

    def matches_symptoms(self, present: Collection[str]) -> bool:
        """True when every clause has at least one of its names among `present`."""
        if not self.clauses:
            return False
        return all(any(name in present for name in clause) for clause in self.clauses)

    def matches_code(self, code: str) -> bool:
        """True when a coded diagnosis begins with one of this syndrome's prefixes."""
        cleaned = code.replace(".", "").strip().upper()
        return any(cleaned.startswith(prefix) for prefix in self.icd10)


@dataclass(frozen=True, slots=True)
class Privacy:
    """What is withheld, and how far a location is generalised before it is stored.

    Both belong in the reviewed data file rather than in code: they are the promise made to the
    people being counted, and a promise that can be changed in a patch is not one.
    """

    minimum_count: int
    postal_prefix_length: int

    def district(self, postal_code: str | None, city: str | None) -> str:
        """The district an event is recorded against — never an address, never a full postcode."""
        if postal_code:
            letters = "".join(character for character in postal_code.upper() if character.isalnum())
            if letters:
                return letters[: self.postal_prefix_length]
        if city:
            return city.strip().title() or UNKNOWN
        return UNKNOWN


@dataclass(frozen=True, slots=True)
class SyndromeCatalogue:
    """Every syndrome counted here, with the version that says which definitions were used."""

    version: str
    notice: str
    #: Lower bounds of the age bands, ascending. The last band is open-ended.
    age_bands: tuple[int, ...]
    privacy: Privacy
    syndromes: tuple[Syndrome, ...]

    def of_symptoms(self, names: Collection[str]) -> tuple[str, ...]:
        """The syndromes a set of recorded symptoms falls into, in file order."""
        return tuple(syndrome.key for syndrome in self.syndromes if syndrome.matches_symptoms(names))

    def of_codes(self, codes: Iterable[str]) -> tuple[str, ...]:
        """The syndromes a visit's diagnosis codes fall into, in file order."""
        coded = [code for code in codes if code]
        return tuple(syndrome.key for syndrome in self.syndromes if any(syndrome.matches_code(code) for code in coded))

    def band(self, age_years: int | None) -> str:
        """The age band an age is reported as: `25-44`, `65+`, or `unknown`."""
        if age_years is None or age_years < 0:
            return UNKNOWN
        bounds = self.age_bands
        for lower, upper in zip(bounds, bounds[1:], strict=False):
            if age_years < upper:
                return f"{lower}-{upper - 1}"
        return f"{bounds[-1]}+"

    @property
    def keys(self) -> tuple[str, ...]:
        return tuple(syndrome.key for syndrome in self.syndromes)

    @property
    def bands(self) -> tuple[str, ...]:
        """Every age band's label, in order, as `band` would report it."""
        bounds = self.age_bands
        spans = [f"{lower}-{upper - 1}" for lower, upper in zip(bounds, bounds[1:], strict=False)]
        return (*spans, f"{bounds[-1]}+")

    def labels(self) -> dict[str, str]:
        return {syndrome.key: syndrome.label for syndrome in self.syndromes}


def load_syndromes(path: Path) -> SyndromeCatalogue:
    """Read and validate the syndrome file. Raises `SyndromeError` on anything it cannot trust."""
    try:
        document = yaml.safe_load(path.read_text())
    except FileNotFoundError as error:
        raise SyndromeError(f"No syndrome definitions at {path}") from error
    except yaml.YAMLError as error:
        raise SyndromeError(f"{path} is not valid YAML: {error}") from error
    if not isinstance(document, dict):
        raise SyndromeError(f"{path} should contain a mapping")

    version = str(document.get("version") or "").strip()
    if not version:
        raise SyndromeError("the syndrome file needs a version")
    notice = str(document.get("notice") or "").strip()
    if not notice:
        raise SyndromeError("the syndrome file needs a notice: every count shown carries it")

    known = set(get_vocabulary().terms)
    syndromes = tuple(_syndrome(entry, known=known) for entry in _entries(document))
    if not syndromes:
        raise SyndromeError("the syndrome file defines no syndromes")
    keys = [syndrome.key for syndrome in syndromes]
    if len(keys) != len(set(keys)):
        raise SyndromeError("two syndromes share a key")
    return SyndromeCatalogue(
        version=version,
        notice=notice,
        age_bands=_age_bands(document.get("age_bands")),
        privacy=_privacy(document.get("privacy")),
        syndromes=syndromes,
    )


def _entries(document: dict[str, Any]) -> Sequence[Any]:
    entries = document.get("syndromes")
    if not isinstance(entries, list):
        raise SyndromeError("syndromes should be a list")
    return entries


def _syndrome(entry: Any, *, known: set[str]) -> Syndrome:
    if not isinstance(entry, dict):
        raise SyndromeError("each syndrome should be a mapping")
    key = str(entry.get("key") or "").strip()
    if not key or not key.replace("_", "").isalnum():
        raise SyndromeError(f"{entry.get('key')!r} is not a usable syndrome key")
    label = str(entry.get("label") or "").strip()
    definition = str(entry.get("definition") or "").strip()
    if not label or not definition:
        raise SyndromeError(f"{key} needs a label and a definition")

    clauses = tuple(_clause(clause, key=key, known=known) for clause in entry.get("symptoms") or ())
    codes = tuple(_prefix(code, key=key) for code in entry.get("icd10") or ())
    if not clauses and not codes:
        raise SyndromeError(f"{key} matches nothing: give it symptoms, codes, or both")
    return Syndrome(key=key, label=label, definition=definition, clauses=clauses, icd10=codes)


def _clause(clause: Any, *, key: str, known: set[str]) -> frozenset[str]:
    if not isinstance(clause, list) or not clause:
        raise SyndromeError(f"{key}: each entry under symptoms should be a non-empty list of alternatives")
    names = [str(name).strip() for name in clause]
    unknown = sorted(name for name in names if name not in known)
    if unknown:
        raise SyndromeError(f"{key}: no symptom is called {', '.join(unknown)}")
    return frozenset(names)


def _prefix(code: Any, *, key: str) -> str:
    """An ICD-10 code starts with a letter and two digits — `J11`, `A09`, `U07`.

    Checked in full, because every shape that is not checked is a prefix that matches nothing:
    `NONSENSE` begins with a letter and is alphanumeric throughout, and would have been accepted
    by a looser rule and then quietly matched no diagnosis ever recorded.
    """
    prefix = str(code).replace(".", "").strip().upper()
    rest = prefix[_CODE_START:]
    shaped = (
        _CODE_START <= len(prefix) <= _CODE_LONGEST
        and prefix[0].isalpha()
        and prefix[1].isdigit()
        and prefix[2].isalnum()
        and (not rest or rest.isalnum())
    )
    if not shaped:
        raise SyndromeError(f"{key}: {code!r} is not the start of an ICD-10 code")
    return prefix


def _age_bands(value: Any) -> tuple[int, ...]:
    if not isinstance(value, list) or not value:
        raise SyndromeError("age_bands should be a list of the bands' lower bounds")
    try:
        bounds = tuple(int(bound) for bound in value)
    except (TypeError, ValueError) as error:
        raise SyndromeError("age_bands should be whole years") from error
    if bounds[0] != 0 or list(bounds) != sorted(set(bounds)):
        raise SyndromeError("age_bands should start at 0 and ascend without repeats")
    return bounds


def _privacy(value: Any) -> Privacy:
    if not isinstance(value, dict):
        raise SyndromeError("privacy should be a mapping")
    try:
        minimum = int(str(value.get("minimum_count")))
        length = int(str(value.get("postal_prefix_length")))
    except (TypeError, ValueError) as error:
        raise SyndromeError("privacy needs a whole minimum_count and postal_prefix_length") from error
    if minimum < 1:
        raise SyndromeError("a minimum_count below 1 suppresses nothing")
    if length < 1:
        raise SyndromeError("a postal_prefix_length below 1 records no district at all")
    return Privacy(minimum_count=minimum, postal_prefix_length=length)


@lru_cache
def get_syndromes() -> SyndromeCatalogue:
    """The syndrome catalogue, loaded once per process."""
    return load_syndromes(get_settings().SYNDROME_DEFINITIONS_PATH)
