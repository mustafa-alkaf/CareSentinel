"""Audit the advice columns of the public symptom-disease dataset.

The dataset the original project was built on ships four advice tables beside its symptom matrix:
precautions, medications, diets and lifestyle suggestions. The legacy application displayed all
four to the user beside a predicted condition. Before any of it goes into the knowledge corpus, it
is worth knowing whether each row belongs to the condition it is filed under.

Two checks, neither of which needs a clinician to run:

- **Medications, by marker therapy.** For several conditions there is a therapy that belongs to
  that condition and to nothing else in this list — isoniazid and rifampin are tuberculosis,
  levothyroxine is hypothyroidism, glucagon is hypoglycaemia, canalith repositioning is benign
  positional vertigo. Find which row each marker actually sits in. A marker that appears in more
  than one row proves nothing and is reported as ambiguous rather than counted.
- **Diets, by their own names.** Every diet list opens with a named diet — "Heart-Healthy Diet",
  "Vertigo Diet", "TB Diet" — so the column can be checked against the condition it is filed under
  without any outside knowledge at all.

The precaution and lifestyle columns are too generic to check this way: "consult doctor", "rest",
"follow up" and "stay hydrated" fit every row equally, which is its own kind of finding.

Run it with:

    python -m scripts.audit_dataset_advice              # the table
    python -m scripts.audit_dataset_advice --report out.json

What it found, and why `medications.csv` is excluded from the knowledge corpus, is written up in
docs/knowledge-corpus.md.
"""

import argparse
import ast
import csv
import json
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from app.core.config import get_settings

#: Condition -> a therapy that belongs to that condition and, in this dataset, to no other.
#: Each is a standard treatment, checkable against any formulary or guideline.
MARKER_THERAPIES: dict[str, tuple[str, ...]] = {
    "AIDS": ("antiretroviral",),
    "Acne": ("isotretinoin",),
    "Diabetes": ("metformin",),
    "Heart attack": ("thrombolytic", "nitroglycerin"),
    "Hypoglycemia": ("glucagon", "glucose tablets", "iv dextrose"),
    "Malaria": ("antimalarial",),
    "Tuberculosis": ("isoniazid", "rifampin", "pyrazinamide"),
    "Urinary tract infection": ("phenazopyridine",),
    "Varicose veins": ("compression stockings", "sclerotherapy"),
    "(vertigo) Paroymsal Positional Vertigo": ("canalith repositioning", "vestibular rehabilitation"),
    "Hypothyroidism": ("levothyroxine",),
}

#: Words that make a diet's own name recognisable as belonging to its condition. Most are simply
#: the condition's name; a few are the abbreviation the dataset uses for it.
DIET_NAMES: dict[str, tuple[str, ...]] = {
    "Tuberculosis": ("tb", "tuberculosis"),
    "Dimorphic hemmorhoids(piles)": ("hemorrhoid", "haemorrhoid", "piles"),
    "Heart attack": ("heart",),
    "Varicose veins": ("varicose",),
    "Hypothyroidism": ("hypothyroid",),
    "Hyperthyroidism": ("hyperthyroid",),
    "Hypoglycemia": ("hypoglyc",),
    "(vertigo) Paroymsal Positional Vertigo": ("vertigo",),
    "Acne": ("acne",),
    "Urinary tract infection": ("uti", "urinary"),
    "Common Cold": ("cold",),
    "Pneumonia": ("pneumonia",),
}


@dataclass(frozen=True, slots=True)
class Finding:
    """Where one marker was filed, and where it belongs."""

    marker: str
    belongs_to: str
    filed_under: str | None
    expected_row: int
    actual_row: int | None
    #: The marker matched more than one row, so it says nothing about alignment.
    ambiguous: bool = False

    @property
    def offset(self) -> int | None:
        if self.actual_row is None or self.ambiguous:
            return None
        return self.actual_row - self.expected_row

    @property
    def verdict(self) -> str:
        if self.ambiguous:
            return "ambiguous"
        if self.actual_row is None:
            return "not found"
        return "correct" if self.offset == 0 else "misplaced"

    def as_dict(self) -> dict[str, object]:
        return {
            "marker": self.marker,
            "belongs_to": self.belongs_to,
            "filed_under": self.filed_under,
            "expected_row": self.expected_row,
            "actual_row": self.actual_row,
            "offset": self.offset,
            "verdict": self.verdict,
        }


@dataclass(frozen=True, slots=True)
class ColumnAudit:
    """What the audit makes of one advice column."""

    column: str
    path: str
    method: str
    rows: int
    findings: tuple[Finding, ...]
    #: The span of rows whose entry belongs to the row after them, where the markers show one.
    shifted_band: tuple[str, ...] = ()

    @property
    def decisive(self) -> tuple[Finding, ...]:
        """Findings that say something: a marker located in exactly one row."""
        return tuple(finding for finding in self.findings if finding.verdict in {"correct", "misplaced"})

    @property
    def misplaced(self) -> tuple[Finding, ...]:
        return tuple(finding for finding in self.findings if finding.verdict == "misplaced")

    @property
    def aligned(self) -> bool:
        """True only when something was actually checked and all of it was in the right place."""
        return bool(self.decisive) and not self.misplaced

    def as_dict(self) -> dict[str, object]:
        return {
            "column": self.column,
            "path": self.path,
            "method": self.method,
            "rows": self.rows,
            "aligned": self.aligned,
            "checked": len(self.findings),
            "decisive": len(self.decisive),
            "misplaced": len(self.misplaced),
            "findings": [finding.as_dict() for finding in self.findings],
            "shifted_band": list(self.shifted_band),
        }


def _normalised(name: str) -> str:
    return " ".join(name.split()).lower()


def read_column(path: Path, key: str, value: str) -> list[tuple[str, str]]:
    """The advice column in file order: (condition, raw cell)."""
    with path.open(newline="", encoding="utf-8") as handle:
        return [((row.get(key) or "").strip(), row.get(value) or "") for row in csv.DictReader(handle)]


def items(cell: str) -> list[str]:
    """The dataset stores lists as Python literals in a CSV cell. Read them as data, never as code."""
    try:
        parsed = ast.literal_eval(cell)
    except (ValueError, SyntaxError):
        return [cell] if cell else []
    if isinstance(parsed, list | tuple):
        return [str(item) for item in parsed]
    return [str(parsed)]


def audit_medications(data_dir: Path) -> ColumnAudit:
    """Locate each marker therapy, and report where it was filed."""
    rows = read_column(data_dir / "medications.csv", "Disease", "Medication")
    conditions = [name for name, _ in rows]
    index = {_normalised(name): position for position, name in enumerate(conditions)}
    contents = [" ".join(items(cell)).lower() for _, cell in rows]

    findings = []
    for condition, markers in MARKER_THERAPIES.items():
        position = index.get(_normalised(condition))
        if position is None:
            continue
        matches = [row for row, text in enumerate(contents) if any(term in text for term in markers)]
        findings.append(
            Finding(
                marker=markers[0],
                belongs_to=condition,
                filed_under=conditions[matches[0]] if matches else None,
                expected_row=position,
                actual_row=matches[0] if matches else None,
                ambiguous=len(matches) > 1,
            )
        )
    findings.sort(key=lambda finding: finding.expected_row)
    return ColumnAudit(
        column="medications",
        path="data/symptom-disease/medications.csv",
        method="marker therapy, located by name",
        rows=len(rows),
        findings=tuple(findings),
        shifted_band=_shifted_band(findings, conditions),
    )


def audit_diets(data_dir: Path) -> ColumnAudit:
    """Check each diet list's own opening name against the condition it is filed under."""
    rows = read_column(data_dir / "diets.csv", "Disease", "Diet")
    conditions = [name for name, _ in rows]
    index = {_normalised(name): position for position, name in enumerate(conditions)}
    named = [items(cell)[0].lower() if items(cell) else "" for _, cell in rows]

    findings = []
    for condition, words in DIET_NAMES.items():
        position = index.get(_normalised(condition))
        if position is None:
            continue
        matches = [row for row, name in enumerate(named) if any(_word(word, name) for word in words)]
        findings.append(
            Finding(
                marker=words[0],
                belongs_to=condition,
                filed_under=conditions[matches[0]] if matches else None,
                expected_row=position,
                actual_row=matches[0] if matches else None,
                ambiguous=len(matches) > 1,
            )
        )
    findings.sort(key=lambda finding: finding.expected_row)
    return ColumnAudit(
        column="diets",
        path="data/symptom-disease/diets.csv",
        method="the diet's own name, checked against the condition",
        rows=len(rows),
        findings=tuple(findings),
        shifted_band=_shifted_band(findings, conditions),
    )


def _word(needle: str, haystack: str) -> bool:
    """Match a whole word, so "cold" does not match "Low-Glycemic" and "tb" does not match "tbsp"."""
    return re.search(rf"\b{re.escape(needle)}", haystack) is not None


def _shifted_band(findings: Sequence[Finding], conditions: Sequence[str]) -> tuple[str, ...]:
    """The span of rows whose entry belongs to the next row down, where the markers show one.

    Stated as a span rather than a count: the markers only sample the table, so the rows between
    two of them are bracketed by the finding, not individually checked.
    """
    shifted = [finding for finding in findings if finding.offset == -1]
    if not shifted:
        return ()
    first = min(finding.actual_row for finding in shifted if finding.actual_row is not None)
    last = max(finding.expected_row for finding in shifted) - 1
    return tuple(conditions[first : last + 1]) if last >= first else ()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-dir", type=Path, default=None, help="Defaults to SYMPTOM_DATA_DIR.")
    parser.add_argument("--report", type=Path, default=None, help="Write the findings as JSON.")
    args = parser.parse_args(argv)

    data_dir = args.data_dir or get_settings().SYMPTOM_DATA_DIR
    audits = [audit_medications(data_dir), audit_diets(data_dir)]

    for audit in audits:
        print(f"\n{audit.path}  ({audit.rows} rows; checked by {audit.method})")
        print(f"  {'marker':26s} {'belongs to':34s} {'filed under':34s} offset")
        for finding in audit.findings:
            offset = f"{finding.offset:+d}" if finding.offset is not None else finding.verdict
            print(
                f"  {finding.marker[:26]:26s} {finding.belongs_to[:34]:34s} "
                f"{(finding.filed_under or '-')[:34]:34s} {offset}"
            )
        if audit.aligned:
            print(f"  All {len(audit.decisive)} decisive markers are filed under the right condition.")
        elif audit.misplaced:
            print(f"  {len(audit.misplaced)} of {len(audit.decisive)} decisive markers are filed under the wrong one.")
            if audit.shifted_band:
                print(
                    f"  The entries for these {len(audit.shifted_band)} rows belong to the row after them: "
                    f"{audit.shifted_band[0]} … {audit.shifted_band[-1]}."
                )
        else:
            print("  Nothing decisive: no marker was located in exactly one row.")

    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            json.dumps(
                {
                    "dataset": str(data_dir),
                    "marker_therapies": {name: list(terms) for name, terms in MARKER_THERAPIES.items()},
                    "diet_names": {name: list(words) for name, words in DIET_NAMES.items()},
                    "columns": [audit.as_dict() for audit in audits],
                },
                indent=2,
            )
            + "\n"
        )
        print(f"\nWrote {args.report}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
