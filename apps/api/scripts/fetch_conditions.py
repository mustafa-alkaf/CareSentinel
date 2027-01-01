"""Download the external sources behind the combined condition knowledge base.

    python -m scripts.fetch_conditions                 # into .data/conditions-raw
    python -m scripts.fetch_conditions --check         # verify what is already there
    python -m scripts.fetch_conditions --into /tmp/x   # somewhere else

Two sources are fetched, both free, both cited in `data/conditions/README.md`:

- **DDXPlus** (Fansi Tchango et al., NeurIPS 2022 Datasets and Benchmarks), from figshare.
  1.3 million synthetic patients over 49 ICD-10-coded pathologies, with 223 evidences, age and
  sex, and a differential diagnosis rather than a single label. Released under CC-BY by its
  authors, who say so in the README this script also downloads.
- **The Disease-Symptom Knowledge Database** (Wang, Chused, Elhadad, Friedman, Markatou; AMIA
  2008), from Columbia DBMI. Disease-symptom associations extracted with MedLEE from New York
  Presbyterian discharge summaries, with **how often each disease actually occurred** — the only
  real-world frequency in the whole collection.

The raw downloads are ~180 MB and are **not committed**. What the repository carries is the small
derived knowledge base built from them by `scripts/build_condition_kb.py`, which records the
checksum of every input, so the committed artifact can always be traced back to these bytes.

Every file's SHA-256 is pinned below. A mismatch stops the script: a silently changed upstream
dataset would invalidate every number derived from it, and finding that out later is worse than
failing now.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

#: Where the raw downloads go by default: beside the repository, ignored by git.
DEFAULT_DIRECTORY = Path(__file__).resolve().parents[3] / ".data" / "conditions-raw"

USER_AGENT = "CareSentinel-research-client/1.0 (+https://github.com/mustafa-alkaf/CareSentinel)"


@dataclass(frozen=True)
class Source:
    """One file to fetch, and what it must be."""

    name: str
    url: str
    sha256: str
    #: None for a file that is used as downloaded; otherwise the member expected inside the zip.
    member: str | None = None

    @property
    def path_in(self) -> str:
        return self.member or self.name


#: figshare article 20043374 (DOI 10.6084/m9.figshare.20043374), version 15.
DDXPLUS = (
    Source(
        "ddxplus/README.md",
        "https://ndownloader.figshare.com/files/40495496",
        "8ffec260c14a6871fe4d5cb8ba7a88f3a2c7759c61be4a329fb79577ffcc7277",
    ),
    Source(
        "ddxplus/release_conditions.json",
        "https://ndownloader.figshare.com/files/62657140",
        "960112db157169215c5a5c1eac0993317d2363c0cf2dadf173735dc503810d48",
    ),
    Source(
        "ddxplus/release_evidences.json",
        "https://ndownloader.figshare.com/files/40495562",
        "980f7020ec068b290b49cca7f2ab0a2058faae37f9a94b113e10b6fe0c882f31",
    ),
    Source(
        "ddxplus/release_train_patients.zip",
        "https://ndownloader.figshare.com/files/40495568",
        "174ae1d56f36a15b7144838ecd214e1e1748a5369fc90c559529b6dc6ecfb218",
    ),
    Source(
        "ddxplus/release_validate_patients.zip",
        "https://ndownloader.figshare.com/files/40495571",
        "625a96855becf0efe5da339fd3d440aa99597d48f784957a97dacc3fceaa7e40",
    ),
    Source(
        "ddxplus/release_test_patients.zip",
        "https://ndownloader.figshare.com/files/40495565",
        "ad3bb981f3453fd7abffb35cc595a1c02197e409c581bff97c1265c33eb00d23",
    ),
)

COLUMBIA = (
    Source(
        "columbia/disease-symptom-kb.html",
        "https://people.dbmi.columbia.edu/~friedma/Projects/DiseaseSymptomKB/index.html",
        "8f8cb38b379ed5894b88558ae499b77915fe2f899c850d09706c1e26962ded9a",
    ),
)

SOURCES = DDXPLUS + COLUMBIA


def digest(path: Path) -> str:
    """SHA-256 of a file, read in blocks so a 140 MB archive does not go through memory."""
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(block)
    return hasher.hexdigest()


def fetch(source: Source, into: Path) -> Path:
    target = into / source.name
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        print(f"  · {source.name} already here")
        return target
    print(f"  · {source.name} …", end="", flush=True)
    request = urllib.request.Request(source.url, headers={"User-Agent": USER_AGENT})
    partial = target.with_suffix(target.suffix + ".part")
    with urllib.request.urlopen(request) as response, partial.open("wb") as handle:  # noqa: S310
        while block := response.read(1024 * 256):
            handle.write(block)
    partial.replace(target)
    print(f" {target.stat().st_size / 1e6:.1f} MB")
    return target


def safe_extract(archive: Path, into: Path) -> list[Path]:
    """Extract a zip, refusing any member that would write outside `into`.

    This is downloaded data. A member named `../../etc/something` is the oldest trick there is,
    and `zipfile` will happily follow it.
    """
    into.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    with zipfile.ZipFile(archive) as zipped:
        for member in zipped.infolist():
            destination = (into / member.filename).resolve()
            if not destination.is_relative_to(into.resolve()):
                raise ValueError(f"{archive.name} contains a member that escapes the directory: {member.filename!r}")
            if member.is_dir():
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            with zipped.open(member) as source, destination.open("wb") as handle:
                while block := source.read(1024 * 256):
                    handle.write(block)
            written.append(destination)
    return written


def report(into: Path) -> int:
    """Print every file with its checksum, and say whether it matches the pin."""
    missing = 0
    mismatched = 0
    print(f"{'sha256':<66} {'size':>12}  file")
    for source in SOURCES:
        path = into / source.name
        if not path.exists():
            print(f"{'(not downloaded)':<66} {'-':>12}  {source.name}")
            missing += 1
            continue
        found = digest(path)
        flag = ""
        if source.sha256 and found != source.sha256:
            flag = "  ← DOES NOT MATCH THE PINNED CHECKSUM"
            mismatched += 1
        print(f"{found:<66} {path.stat().st_size:>12,}  {source.name}{flag}")
    if mismatched:
        print(f"\n{mismatched} file(s) differ from the pinned checksum. Nothing downstream should use them.")
        return 1
    if missing:
        print(f"\n{missing} file(s) not downloaded yet.")
        return 1
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--into", type=Path, default=DEFAULT_DIRECTORY, help="Where the raw downloads go")
    parser.add_argument("--check", action="store_true", help="Only report what is there and its checksum")
    parser.add_argument("--no-extract", action="store_true", help="Leave the patient archives zipped")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.check:
        return report(args.into)

    print(f"▸ Fetching into {args.into}")
    for source in SOURCES:
        path = fetch(source, args.into)
        if source.sha256 and digest(path) != source.sha256:
            print(f"\n{source.name} does not match its pinned checksum. Refusing to go on.", file=sys.stderr)
            print("Either the upstream file changed or the download is corrupt; delete it and retry.", file=sys.stderr)
            return 1

    if not args.no_extract:
        print("▸ Extracting the patient archives")
        for source in SOURCES:
            if source.name.endswith(".zip"):
                written = safe_extract(args.into / source.name, args.into / "ddxplus")
                print(f"  · {source.name} → {len(written)} file(s)")

    print("\nDone. Next: python -m scripts.build_condition_kb")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
