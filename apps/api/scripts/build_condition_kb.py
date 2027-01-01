"""Build the combined condition knowledge base from three sources.

    python -m scripts.build_condition_kb
    python -m scripts.build_condition_kb --raw .data/conditions-raw --out ../../data/conditions

Run `python -m scripts.fetch_conditions` first. The output is small, committed, and auditable: for
every condition it records where each number came from, so nothing in it has to be taken on trust.

**Why combine anything.** The original dataset holds 4,920 rows describing 304 distinct symptom
profiles over 41 conditions, with no notion of how common any of them is and no way to express
"fever, and nothing else yet". Asked about a fever alone it answers AIDS, confidently, because
with almost no features set a classifier falls back to whatever its intercepts prefer. That is not
a tuning problem.

**What each source contributes, and what it cannot.**

- *DDXPlus* gives 49 ICD-10-coded conditions and 223 evidences — symptoms **and** antecedents like
  smoking or a previous pneumothorax — estimated over a million synthetic patients with age and
  sex. Its conditions are chest, respiratory and cardiac heavy: no dermatology, no hepatology, no
  endocrinology. Its class frequencies are better than uniform (URTI and viral pharyngitis on top,
  Ebola at the bottom) but are **not** prevalence: HIV initial infection at 2.8% of presentations
  is a research set, not a waiting room.
- *The Columbia Disease-Symptom Knowledge Database* gives the only real-world numbers here:
  disease-symptom associations extracted from New York Presbyterian discharge summaries, each
  disease with the number of summaries it appeared in. Those counts are **inpatient** frequencies,
  so they over-weight serious disease — nobody is admitted for a cold — and that is recorded with
  every prior taken from them rather than quietly averaged away.
- *The original symptom-disease set* keeps the 41 conditions the other two have none of: the
  hepatitides, thyroid disease, the skin conditions, malaria and typhoid. It is also the baseline
  every published number in this project is measured against, so it is kept rather than replaced.

**What this does not fix.** Synthetic data stays synthetic. No clinician has reviewed the merge.
Two of the three sources cannot tell you what walks into a clinic. The knowledge base makes the
system answer sensibly and abstain honestly; it does not make it clinically valid, and
`docs/data-card.md` says so in more detail.
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from scripts.fetch_conditions import DEFAULT_DIRECTORY, SOURCES, digest

REPO = Path(__file__).resolve().parents[3]
DEFAULT_OUT = REPO / "data" / "conditions"
KAGGLE_TRAINING = REPO / "data" / "symptom-disease" / "Training.csv"
CROSSWALK = DEFAULT_OUT / "crosswalk.json"

#: Evidences appearing in fewer than this share of a condition's patients are left out. A
#: likelihood of 0.0002 is noise in a generator, and keeping 223 of them per condition would make
#: the committed file large and the posterior no better.
MINIMUM_LIKELIHOOD = 0.01

#: Laplace smoothing. Without it, one evidence never seen with a condition gives that condition a
#: posterior of exactly zero however much else points at it — a single unusual answer silently
#: deleting a diagnosis is the classic naive-Bayes failure.
SMOOTHING = 1.0

csv.field_size_limit(10**7)

_QUOTED = re.compile(r"'([^']+)'")
_CELLS = re.compile(r"<t[dh][^>]*>(.*?)</t[dh]>", re.S | re.I)
_ROWS = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_TAGS = re.compile(r"<[^>]+>")
_UMLS = re.compile(r"UMLS:(C\d+)_(.+)")


def slug(name: str) -> str:
    """A stable id from a condition name."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


# --- DDXPlus ---------------------------------------------------------------------------------


@dataclass
class Tally:
    """Running counts for one condition while the patient file is read."""

    patients: int = 0
    evidence: Counter[str] = field(default_factory=Counter)
    ages: list[int] = field(default_factory=list)
    sexes: Counter[str] = field(default_factory=Counter)


def read_ddxplus_patients(path: Path, *, limit: int | None = None) -> dict[str, Tally]:
    """Stream the patient file and tally evidence per pathology.

    Streamed rather than loaded: the training split is 670 MB as text, and the only thing wanted
    from it is a count per (condition, evidence) pair.
    """
    tallies: dict[str, Tally] = defaultdict(Tally)
    with path.open(newline="") as handle:
        for index, row in enumerate(csv.DictReader(handle)):
            if limit is not None and index >= limit:
                break
            tally = tallies[row["PATHOLOGY"]]
            tally.patients += 1
            tally.sexes[row["SEX"]] += 1
            try:
                tally.ages.append(int(row["AGE"]))
            except (TypeError, ValueError):
                pass
            # "['E_7', 'E_54_@_V_180']" — a categorical answer keeps its value, because "burning
            # pain" and "a cramp" are different evidence, not two readings of the same one.
            tally.evidence.update(_QUOTED.findall(row["EVIDENCES"]))
    return dict(tallies)


def ddxplus_vocabulary(evidences: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """One entry per answerable thing: a binary evidence, or one value of a categorical one."""
    vocabulary: dict[str, dict[str, Any]] = {}
    for code, definition in evidences.items():
        kind = {"B": "binary", "C": "categorical", "M": "multiple"}.get(definition.get("data_type"), "binary")
        question = definition.get("question_en") or definition.get("question_fr") or code
        is_antecedent = bool(definition.get("is_antecedent"))
        if kind == "binary":
            vocabulary[code] = {
                "question": question,
                "kind": "binary",
                "antecedent": is_antecedent,
                "source": "ddxplus",
            }
            continue
        meanings = definition.get("value_meaning") or {}
        for value in definition.get("possible-values", []):
            key = f"{code}_@_{value}"
            meaning = meanings.get(str(value), {})
            vocabulary[key] = {
                "question": question,
                "answer": meaning.get("en") or meaning.get("fr") or str(value),
                "kind": f"{kind}-answer",
                "parent": code,
                "antecedent": is_antecedent,
                "source": "ddxplus",
            }
    return vocabulary


# --- The Columbia Disease-Symptom Knowledge Database ---------------------------------------


@dataclass(frozen=True)
class ColumbiaDisease:
    umls: str
    name: str
    occurrences: int
    symptoms: tuple[tuple[str, str], ...]


def read_columbia(path: Path) -> list[ColumbiaDisease]:
    """Parse the published table: a disease row, then its symptoms in the rows beneath it.

    The file is a Word export, so it is parsed with regular expressions rather than an HTML
    parser: there is one table in it and its shape has not changed since 2010. Anything that does
    not look like the expected shape is skipped rather than guessed at.
    """
    raw = path.read_text(encoding="windows-1252", errors="replace")
    diseases: list[ColumbiaDisease] = []
    current: dict[str, Any] | None = None

    for row in _ROWS.findall(raw):
        cells = [html.unescape(re.sub(r"\s+", " ", _TAGS.sub(" ", cell))).strip() for cell in _CELLS.findall(row)]
        if len(cells) < 3:
            continue
        disease_cell, count_cell, symptom_cell = cells[0], cells[1], cells[2]

        if disease_cell:
            if current:
                diseases.append(ColumbiaDisease(**current))
            match = _UMLS.match(disease_cell)
            if not match or not count_cell.replace(",", "").strip().isdigit():
                current = None
                continue
            current = {
                "umls": match.group(1),
                "name": match.group(2).strip(),
                "occurrences": int(count_cell.replace(",", "")),
                "symptoms": (),
            }
        if current is None:
            continue
        for part in symptom_cell.split("^"):
            found = _UMLS.match(part.strip())
            if found:
                current["symptoms"] = (*current["symptoms"], (found.group(1), found.group(2).strip()))

    if current:
        diseases.append(ColumbiaDisease(**current))
    return diseases


# --- The original symptom-disease set ----------------------------------------------------------


def read_kaggle(path: Path) -> tuple[dict[str, dict[str, float]], dict[str, int], list[str]]:
    """Likelihoods over **distinct profiles**, not rows.

    4,920 rows hold 304 distinct profiles; counting rows would weight a condition by how many
    times its profile happens to have been copied.
    """
    with path.open(newline="") as handle:
        rows = list(csv.reader(handle))
    header = [column.strip() for column in rows[0]]
    symptoms = [column for column in header[:-1] if column]
    profiles: dict[str, set[tuple[int, ...]]] = defaultdict(set)
    for row in rows[1:]:
        if not row or not row[-1].strip():
            continue
        vector = tuple(1 if value.strip() == "1" else 0 for value in row[: len(symptoms)])
        profiles[row[-1].strip()].add(vector)

    likelihoods: dict[str, dict[str, float]] = {}
    counts: dict[str, int] = {}
    for condition, vectors in profiles.items():
        counts[condition] = len(vectors)
        totals: Counter[str] = Counter()
        for vector in vectors:
            for index, present in enumerate(vector):
                if present:
                    totals[symptoms[index]] += 1
        likelihoods[condition] = {
            f"kaggle:{name}": round(total / len(vectors), 4) for name, total in totals.items() if total
        }
    return likelihoods, counts, symptoms


# --- Putting them together ----------------------------------------------------------------------


def load_crosswalk(path: Path) -> dict[str, Any]:
    """The hand-written mappings between the three vocabularies, or empty if there are none yet."""
    if not path.exists():
        return {"findings": {}, "conditions": {}, "reviewed_by": "nobody"}
    return json.loads(path.read_text())


def canonical_keys(crosswalk: dict[str, Any], source: str) -> dict[str, str]:
    """source-specific evidence key → canonical finding, from the crosswalk's `findings`."""
    mapping: dict[str, str] = {}
    for finding, definition in crosswalk.get("findings", {}).items():
        for key in definition.get(source, []):
            mapping[key] = finding
    return mapping


def to_canonical(likelihoods: dict[str, float], mapping: dict[str, str]) -> dict[str, float]:
    """Translate a condition's likelihoods into the canonical vocabulary.

    Several source keys may map to one finding — DDXPlus records pain by anatomical site, so six
    of its values are "chest pain" — and the finding takes the **largest** of them. The union
    would be larger, but only under an independence assumption between sites that is plainly
    false for one patient's pain, and a lower bound that is defensible beats an upper bound that
    is not. Keys with no canonical finding keep their own name, so nothing is discarded.
    """
    canonical: dict[str, float] = {}
    for key, value in likelihoods.items():
        name = mapping.get(key, key)
        canonical[name] = max(canonical.get(name, 0.0), value)
    return canonical


def build(raw: Path, out: Path, *, limit: int | None = None) -> dict[str, Any]:
    ddx_directory = raw / "ddxplus"
    conditions_file = ddx_directory / "release_conditions.json"
    evidences_file = ddx_directory / "release_evidences.json"
    patients_file = ddx_directory / "release_train_patients"
    columbia_file = raw / "columbia" / "disease-symptom-kb.html"

    for needed in (conditions_file, evidences_file, patients_file, columbia_file):
        if not needed.exists():
            raise SystemExit(f"{needed} is missing. Run: python -m scripts.fetch_conditions")

    print("▸ Reading DDXPlus definitions")
    ddx_conditions = json.loads(conditions_file.read_text())
    ddx_evidences = json.loads(evidences_file.read_text())
    vocabulary = ddxplus_vocabulary(ddx_evidences)
    print(f"  · {len(ddx_conditions)} conditions, {len(vocabulary)} answerable evidences")

    print("▸ Counting a million patients (streamed)")
    tallies = read_ddxplus_patients(patients_file, limit=limit)
    total_patients = sum(tally.patients for tally in tallies.values())
    print(f"  · {total_patients:,} patients over {len(tallies)} pathologies")

    print("▸ Reading the Columbia disease-symptom database")
    columbia = read_columbia(columbia_file)
    columbia_by_name = {disease.name.lower(): disease for disease in columbia}
    columbia_total = sum(disease.occurrences for disease in columbia)
    print(f"  · {len(columbia)} diseases, {columbia_total:,} recorded occurrences")

    print("▸ Reading the original symptom-disease set")
    kaggle_likelihoods, kaggle_profiles, kaggle_symptoms = read_kaggle(KAGGLE_TRAINING)
    print(f"  · {len(kaggle_likelihoods)} conditions over {sum(kaggle_profiles.values())} distinct profiles")

    crosswalk = load_crosswalk(CROSSWALK)
    condition_map: dict[str, str] = {k: v for k, v in crosswalk.get("conditions", {}).items() if not k.startswith("_")}
    ddx_to_canonical = canonical_keys(crosswalk, "ddxplus")
    kaggle_to_canonical = canonical_keys(crosswalk, "symptom_disease")

    for name in kaggle_symptoms:
        key = f"kaggle:{name}"
        vocabulary[key] = {
            "question": f"Do you have {name.replace('_', ' ').strip()}?",
            "kind": "binary",
            "antecedent": False,
            "source": "symptom-disease",
        }

    # The canonical findings are the vocabulary a caller should ask in: they are the only keys both
    # halves of the knowledge base have an opinion about. The source-specific keys stay listed, so
    # it is always visible which of them a finding was assembled from.
    for finding, definition in crosswalk.get("findings", {}).items():
        vocabulary[finding] = {
            "question": definition.get("question", finding),
            "kind": "binary",
            "antecedent": False,
            "source": "crosswalk",
            "assembled_from": {
                "ddxplus": definition.get("ddxplus", []),
                "symptom_disease": definition.get("symptom_disease", []),
            },
        }

    built: list[dict[str, Any]] = []

    for code, definition in ddx_conditions.items():
        name = definition.get("cond-name-eng") or code
        tally = tallies.get(name) or tallies.get(code)
        if tally is None or not tally.patients:
            continue
        raw_likelihoods = {
            key: count / tally.patients
            for key, count in tally.evidence.items()
            if count / tally.patients >= MINIMUM_LIKELIHOOD
        }
        likelihoods = {key: round(value, 4) for key, value in to_canonical(raw_likelihoods, ddx_to_canonical).items()}
        crosscheck = columbia_by_name.get(condition_map.get(name, "").lower())
        built.append(
            {
                "id": slug(name),
                "name": name,
                "icd10": definition.get("icd10-id"),
                "severity": definition.get("severity"),
                "sources": ["ddxplus"] + (["columbia"] if crosscheck else []),
                "prevalence": {
                    "value": round(tally.patients / total_patients, 6),
                    "source": "ddxplus-sampling",
                    "observations": tally.patients,
                    "caveat": (
                        "The generator's own sampling frequency, which is better than uniform and is not prevalence."
                    ),
                    **(
                        {
                            "columbia_crosscheck": {
                                "disease": crosscheck.name,
                                "share_of_inpatient_diagnoses": round(crosscheck.occurrences / columbia_total, 6),
                                "observations": crosscheck.occurrences,
                            }
                        }
                        if crosscheck
                        else {}
                    ),
                },
                "age": _age_summary(tally.ages),
                "sex": {key: round(value / tally.patients, 4) for key, value in sorted(tally.sexes.items())},
                "evidence": dict(sorted(likelihoods.items(), key=lambda pair: -pair[1])),
            }
        )

    for condition, source_likelihoods in sorted(kaggle_likelihoods.items()):
        likelihoods = {
            key: round(value, 4) for key, value in to_canonical(source_likelihoods, kaggle_to_canonical).items()
        }
        mapped = condition_map.get(condition, condition).lower()
        disease = columbia_by_name.get(mapped)
        # Columbia's counts are real, and they are not the quantity a symptom checker needs. They
        # count diseases *recorded in a discharge summary*, comorbidities included: most admitted
        # patients have hypertension, few were admitted because of it. Used as a prior it made
        # hypertension the leading explanation for a headache with a fever and a stiff neck. So it
        # is recorded as a cross-check on the associations and never as a presentation frequency.
        prevalence: dict[str, Any] = {
            "value": None,
            "source": "none",
            "caveat": (
                "No presentation-frequency source covers this condition. The knowledge base gives "
                "it the median of its group and says so here."
            ),
        }
        if disease is not None:
            prevalence["columbia_crosscheck"] = {
                "disease": disease.name,
                "umls": disease.umls,
                "share_of_inpatient_diagnoses": round(disease.occurrences / columbia_total, 6),
                "observations": disease.occurrences,
                "caveat": (
                    "Share of discharge summaries mentioning this disease at one hospital in 2004, "
                    "comorbidities included. Evidence that the condition and its symptoms are real; "
                    "not evidence of how often it is the reason somebody came in."
                ),
            }
        built.append(
            {
                "id": slug(condition),
                "name": condition,
                "icd10": None,
                "severity": None,
                "sources": ["symptom-disease"] + (["columbia"] if disease else []),
                "prevalence": prevalence,
                "age": None,
                "sex": None,
                "profiles": kaggle_profiles[condition],
                "evidence": dict(sorted(likelihoods.items(), key=lambda pair: -pair[1])),
            }
        )

    out.mkdir(parents=True, exist_ok=True)
    report = {
        "built_from": {
            "ddxplus_patients": total_patients,
            "ddxplus_conditions": len([c for c in built if "ddxplus" in c["sources"]]),
            "columbia_diseases": len(columbia),
            "columbia_occurrences": columbia_total,
            "symptom_disease_conditions": len(kaggle_likelihoods),
            "symptom_disease_profiles": sum(kaggle_profiles.values()),
        },
        "conditions": len(built),
        "evidence": len(vocabulary),
        "with_a_frequency_source": sum(1 for c in built if c["prevalence"]["value"] is not None),
        "minimum_likelihood": MINIMUM_LIKELIHOOD,
        "crosswalk_reviewed_by": crosswalk.get("reviewed_by", "nobody"),
    }

    (out / "conditions.json").write_text(json.dumps({"conditions": built}, indent=1) + "\n")
    (out / "evidence.json").write_text(json.dumps({"evidence": vocabulary}, indent=1) + "\n")
    (out / "sources.json").write_text(json.dumps(_provenance(raw, report), indent=1) + "\n")
    return report


def _age_summary(ages: list[int]) -> dict[str, float] | None:
    if not ages:
        return None
    ordered = sorted(ages)
    return {
        "mean": round(statistics.fmean(ordered), 1),
        "p25": ordered[len(ordered) // 4],
        "median": ordered[len(ordered) // 2],
        "p75": ordered[(3 * len(ordered)) // 4],
    }


def _provenance(raw: Path, report: dict[str, Any]) -> dict[str, Any]:
    """Every input file with its checksum, so a committed number can be traced to its bytes."""
    files = []
    for source in SOURCES:
        path = raw / source.name
        files.append(
            {
                "file": source.name,
                "url": source.url,
                "sha256": digest(path) if path.exists() else None,
                "matches_pin": (digest(path) == source.sha256) if path.exists() and source.sha256 else None,
            }
        )
    files.append(
        {
            "file": "data/symptom-disease/Training.csv",
            "url": "committed in this repository",
            "sha256": digest(KAGGLE_TRAINING),
            "matches_pin": None,
        }
    )
    return {
        "sources": [
            {
                "name": "DDXPlus",
                "citation": (
                    "Fansi Tchango, A., Goel, R., Wen, Z., Martel, J., Ghosn, J. DDXPlus: A New Dataset "
                    "For Automatic Medical Diagnosis. NeurIPS 2022 Datasets and Benchmarks."
                ),
                "doi": "10.6084/m9.figshare.20043374",
                "licence": "CC-BY (stated by the authors in the dataset's own README)",
                "contributes": (
                    "49 ICD-10-coded conditions, 223 evidences, likelihoods and demographics "
                    "over ~1M synthetic patients"
                ),
            },
            {
                "name": "Disease-Symptom Knowledge Database",
                "citation": (
                    "Wang, X., Chused, A., Elhadad, N., Friedman, C., Markatou, M. Automated Knowledge "
                    "Acquisition from Clinical Narrative Reports. AMIA Annual Symposium 2008."
                ),
                "url": "https://people.dbmi.columbia.edu/~friedma/Projects/DiseaseSymptomKB/index.html",
                "licence": "Public research release by Columbia DBMI; cite the paper.",
                "contributes": "Real disease frequencies and symptom associations from discharge summaries (inpatient)",
            },
            {
                "name": "Medicine Recommendation System Dataset",
                "citation": "Noor Saeed, Kaggle.",
                "licence": "Unclear; see data/symptom-disease/README.md and docs/data-card.md",
                "contributes": (
                    "41 conditions the other two do not cover, and the baseline every published "
                    "number is measured against"
                ),
            },
        ],
        "inputs": files,
        "report": report,
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, default=DEFAULT_DIRECTORY, help="Where the downloads are")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Where to write the knowledge base")
    parser.add_argument("--limit", type=int, default=None, help="Read only this many patients (for a quick check)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    report = build(args.raw, args.out, limit=args.limit)
    print("\n▸ Built")
    for key, value in report.items():
        print(f"  {key}: {value}")
    if report["crosswalk_reviewed_by"] == "nobody":
        print("\nNote: the vocabulary crosswalk is hand-written and unreviewed.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
