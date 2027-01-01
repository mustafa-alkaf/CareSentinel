"""Removing identifiers from prompts and answers before they are written down.

Every language-model call in CareSentinel is logged: without the prompt, the answer and the
latency there is nothing to evaluate, to debug or to report in the thesis. But a prompt about a
patient contains the patient, so what is logged is not what was sent.

Two kinds of identifier are handled differently, because they can be found in different ways.

*Patterned* identifiers — e-mail addresses, record numbers, UUIDs, telephone numbers, full dates —
have a shape, so they are found by their shape wherever they appear, including in text the patient
typed. *Named* identifiers — a person's name, a street — have no shape; a regular expression that
tried would redact "Mr Lung" and miss "cough". The caller knows them, because the caller fetched
the record, so it passes them in: see `Redactor.for_patient`.

What survives redaction is clinical: symptoms, measurements, an age band, the model's reasoning.
That is the part worth keeping, and the part the experiments measure.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date

__all__ = ["Redactor", "age_band", "redact"]

# Ordered: each pattern runs over the text left by the ones before it, so the more specific
# shapes (an e-mail address, which contains dots and digits) come before the looser ones.
_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("[email]", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]{2,}\b")),
    ("[mrn]", re.compile(r"\bCS-[0-9A-Z]{4}-[0-9A-Z]{4}\b", re.IGNORECASE)),
    ("[id]", re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.IGNORECASE)),
    ("[url]", re.compile(r"\bhttps?://\S+", re.IGNORECASE)),
    # A full date identifies a birth; a year or a month alone does not, and clinical text is full
    # of useful ones ("since 2024", "three days"). Only complete dates go.
    ("[date]", re.compile(r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?\b")),
    ("[date]", re.compile(r"\b\d{1,2}[/.]\d{1,2}[/.]\d{2,4}\b")),
    # Telephone numbers, account numbers and anything else long enough to be an identifier.
    # Written with separators, or as one run of 7 or more digits: a measurement never is.
    ("[number]", re.compile(r"(?<![\w.])\+?\d[\d\s().-]{7,}\d(?![\w.])")),
    ("[number]", re.compile(r"(?<![\w.])\d{7,}(?![\w.])")),
)

# Words that are nobody's name, however the caller spells them, and that carry clinical meaning.
# A patient called "Fever" would lose their name from the log; the alternative is losing the
# symptom from every log.
_NEVER_REDACTED = frozenset({"fever", "pain", "cough", "rash", "none", "unknown", "nil", "patient"})

_MINIMUM_NAME_LENGTH = 3


@dataclass(frozen=True, slots=True)
class Redactor:
    """Removes the patterned identifiers, plus whatever names the caller knows about."""

    names: tuple[str, ...] = ()

    @classmethod
    def for_patient(cls, *parts: str | None) -> "Redactor":
        """A redactor for one person, built from whatever identifies them in the record.

        Pass the name, and anything else free-text and personal that the prompt may quote. Each
        part is split into words, so "Aisha Rahman" also covers "Aisha" and "Rahman" alone.
        """
        return cls(names=_name_variants(parts))

    def __call__(self, text: str) -> str:
        return self.redact(text)

    def redact(self, text: str) -> str:
        if not text:
            return text
        for replacement, pattern in _PATTERNS:
            text = pattern.sub(replacement, text)
        for name in self.names:
            # Whole words only, so "Ng" does not hollow out "coughiNg"; case-insensitively,
            # because free text is typed by people.
            text = re.sub(rf"\b{re.escape(name)}\b", "[name]", text, flags=re.IGNORECASE)
        return text


def redact(text: str, names: Iterable[str] = ()) -> str:
    """Redact one string. Equivalent to `Redactor(...)(text)`, for the one-off case."""
    return Redactor(names=_name_variants(tuple(names)))(text)


def _name_variants(parts: Sequence[str | None]) -> tuple[str, ...]:
    """Every word worth redacting from the given name-ish strings, longest first.

    Longest first matters: redacting "Aisha Rahman" before "Aisha" leaves one `[name]` rather
    than two, which reads better and leaks no more.
    """
    variants: set[str] = set()
    for part in parts:
        if not part:
            continue
        cleaned = " ".join(part.split())
        for candidate in (cleaned, *cleaned.split(" ")):
            stripped = candidate.strip(".,'\"-")
            if len(stripped) >= _MINIMUM_NAME_LENGTH and stripped.lower() not in _NEVER_REDACTED:
                variants.add(stripped)
    return tuple(sorted(variants, key=lambda name: (-len(name), name)))


# Age bands wide enough that a band plus a district does not single anyone out, and narrow enough
# that the clinical difference between a baby, a child and an older adult survives. The same bands
# are what the triage rules reason about.
_BANDS: tuple[tuple[int, str], ...] = (
    (1, "under 1"),
    (5, "1-4"),
    (12, "5-11"),
    (18, "12-17"),
    (40, "18-39"),
    (65, "40-64"),
    (80, "65-79"),
)


def age_band(age_years: int | None) -> str:
    """The band an age falls in, for a prompt or a log. `None` becomes "unknown"."""
    if age_years is None:
        return "unknown"
    if age_years < 0:
        raise ValueError("age cannot be negative")
    for ceiling, label in _BANDS:
        if age_years < ceiling:
            return label
    return "80 and over"


def age_band_on(date_of_birth: date | None, today: date) -> str:
    """The band someone born on `date_of_birth` falls in on `today`."""
    if date_of_birth is None:
        return "unknown"
    years = today.year - date_of_birth.year - ((today.month, today.day) < (date_of_birth.month, date_of_birth.day))
    return age_band(years)
