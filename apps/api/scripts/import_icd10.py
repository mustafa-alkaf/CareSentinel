"""Load ICD-10-CM codes into the terminology table. Safe to run repeatedly.

New codes are inserted and changed descriptions updated. Codes are never deleted, because
recorded diagnoses refer to them; a code dropped by a later release simply stays available.

Usage: python -m scripts.import_icd10 [--path FILE] [--release YEAR]
"""

import argparse
import csv
import gzip
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.models.clinical import Icd10Code

BATCH_SIZE = 5000


@dataclass(frozen=True)
class Icd10ImportSummary:
    total: int
    inserted: int
    updated: int
    common: int


def read_codes(path: Path) -> list[dict[str, object]]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8", newline="") as handle:
        rows = []
        for line, row in enumerate(csv.DictReader(handle), start=2):
            code = (row.get("code") or "").strip().upper()
            if not code or row.get("billable") not in {"0", "1"} or not (row.get("long_description") or "").strip():
                raise ValueError(f"{path.name}:{line}: malformed ICD-10-CM row")
            rows.append(
                {
                    "code": code,
                    "billable": row["billable"] == "1",
                    "short_description": row["short_description"].strip(),
                    "long_description": row["long_description"].strip(),
                }
            )
    return rows


def read_common_codes(path: Path | None) -> set[str]:
    if path is None or not path.exists():
        return set()
    lines = (line.strip().upper() for line in path.read_text(encoding="utf-8").splitlines())
    return {line for line in lines if line and not line.startswith("#")}


def import_icd10(session: Session, path: Path, release: str, common_path: Path | None = None) -> Icd10ImportSummary:
    rows = read_codes(path)
    common = read_common_codes(common_path)
    by_code = {str(row["code"]): row for row in rows}
    problems = sorted(c for c in common if c not in by_code or not by_code[c]["billable"])
    if problems:
        raise ValueError("Common codes missing from the release or not billable: " + ", ".join(problems))
    for row in rows:
        row["is_common"] = row["code"] in common
    existing = {code.code: code for code in session.scalars(select(Icd10Code))}
    new_rows = [{**row, "release": release} for row in rows if row["code"] not in existing]
    for start in range(0, len(new_rows), BATCH_SIZE):
        session.execute(insert(Icd10Code), new_rows[start : start + BATCH_SIZE])
    updated = 0
    for row in rows:
        current = existing.get(str(row["code"]))
        if current is None:
            continue
        if (current.billable, current.short_description, current.long_description, current.is_common) != (
            row["billable"],
            row["short_description"],
            row["long_description"],
            row["is_common"],
        ):
            current.billable = bool(row["billable"])
            current.short_description = str(row["short_description"])
            current.long_description = str(row["long_description"])
            current.is_common = bool(row["is_common"])
            current.release = release
            updated += 1
    session.flush()
    return Icd10ImportSummary(total=len(rows), inserted=len(new_rows), updated=updated, common=len(common))


def main() -> None:
    settings = get_settings()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path", type=Path, default=settings.ICD10_DATA_PATH)
    parser.add_argument("--release", default=settings.ICD10_RELEASE)
    parser.add_argument("--common", type=Path, default=settings.ICD10_COMMON_CODES_PATH)
    args = parser.parse_args()
    with SessionLocal() as session:
        summary = import_icd10(session, args.path, args.release, args.common)
        session.commit()
    print(
        f"ICD-10-CM {args.release}: {summary.total} codes ({summary.common} marked common), "
        f"{summary.inserted} inserted, {summary.updated} updated"
    )


if __name__ == "__main__":
    main()
