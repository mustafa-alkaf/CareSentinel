"""Write `docs/api-surface.md`: every route the API serves and the access it demands.

The table is generated because a permission table maintained by hand is wrong as soon as
somebody adds a route, and a wrong one is worse than none — it is read as a statement about
what is protected. `tests/test_api_surface.py` fails if the committed copy is stale.

    python -m scripts.api_surface           # write the table
    python -m scripts.api_surface --check   # fail if the committed copy is out of date
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from app.api.surface import as_markdown
from app.main import app

DESTINATION = Path(__file__).resolve().parents[3] / "docs" / "api-surface.md"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Report whether the committed table is current.")
    parser.add_argument("--out", type=Path, default=DESTINATION, help="Where to write the table.")
    arguments = parser.parse_args(argv)

    table = as_markdown(app)
    if arguments.check:
        current = arguments.out.read_text() if arguments.out.exists() else ""
        if current == table:
            print(f"{arguments.out} is current.")
            return 0
        print(f"{arguments.out} is out of date. Run `python -m scripts.api_surface`.", file=sys.stderr)
        return 1

    arguments.out.parent.mkdir(parents=True, exist_ok=True)
    arguments.out.write_text(table)
    print(f"Wrote {arguments.out} ({table.count(chr(10))} lines).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
