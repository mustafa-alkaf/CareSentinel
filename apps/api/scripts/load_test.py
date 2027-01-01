"""Run E4: measure what the API costs to call, and record the result.

    ./scripts/run-load.sh            # from the repository root: seeds, starts, measures
    python -m scripts.load_test --help

It needs a running API that trusts the browser tests' throwaway signing keys, which is what
`scripts/run-load.sh` arranges. Tokens are signed here with the same key the browser tests use
rather than with a second mechanism, so there is one way to be a role in this repository
([ADR 0007](../../docs/adr/0007-browser-tests-sign-their-own-tokens.md)).

The scenarios are chosen to be the clinic's real traffic, not the API's most flattering
endpoints: the waiting-room board a receptionist leaves open, a patient search, a record being
read, a patient's own timeline, the analyst's series, and the surveillance forecast — which is
the only one that fits a regression for every request and is therefore expected to be the slow
one. The identifiers they need are discovered from the seeded demo clinic at startup, so a
scenario is never measuring a 404.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path
from typing import Any

import httpx
import jwt

from app.services.load import Call, Run, measure

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
AUTH_DIR = REPOSITORY_ROOT / "apps" / "web" / "tests" / "e2e" / ".auth"
REPORT_PATH = REPOSITORY_ROOT / "docs" / "experiments" / "e4-load.json"
DEFAULT_BASE_URL = "http://127.0.0.1:8000"
AUDIENCE = "caresentinel-api"

#: Matches apps/web/tests/e2e/support/session.ts, so a role means the same thing in both.
DEMO_USERS: dict[str, tuple[str, list[str]]] = {
    "patient": ("patient.demo", ["patient"]),
    "doctor": ("doctor.demo", ["doctor"]),
    "nurse": ("nurse.demo", ["nurse"]),
    "reception": ("reception.demo", ["receptionist"]),
    "admin": ("admin.demo", ["clinic_admin"]),
    "analyst": ("analyst.demo", ["public_health_analyst"]),
}


def sign_tokens(issuer: str, lifetime_seconds: int = 7200) -> dict[str, str]:
    """An access token per demo role, signed with the key the API has been told to trust."""
    private_key = (AUTH_DIR / "private.pem").read_text()
    kid = (AUTH_DIR / "kid.txt").read_text().strip()
    now = int(time.time())
    tokens = {}
    for role, (username, roles) in DEMO_USERS.items():
        claims = {
            "iss": issuer,
            "aud": AUDIENCE,
            "sub": f"load-{username}",
            "iat": now,
            "exp": now + lifetime_seconds,
            "preferred_username": username,
            "email": f"{username}@caresentinel.local",
            "email_verified": True,
            "given_name": "Load",
            "family_name": "Test",
            "realm_access": {"roles": roles},
        }
        tokens[role] = jwt.encode(claims, private_key, algorithm="RS256", headers={"kid": kid})
    return tokens


def discover(base_url: str, tokens: dict[str, str]) -> dict[str, str]:
    """Identifiers from the seeded demo clinic, so no scenario measures a 404."""
    found: dict[str, str] = {}
    with httpx.Client(base_url=base_url, timeout=30.0) as client:
        staff = {"Authorization": f"Bearer {tokens['reception']}"}
        patients = client.get("/api/v1/patients", params={"limit": 5}, headers=staff)
        patients.raise_for_status()
        rows = patients.json()
        items = rows["items"] if isinstance(rows, dict) else rows
        if not items:
            raise SystemExit("The demo clinic has no patients. Run `python -m scripts.seed_demo_clinic` first.")
        found["patient_id"] = items[0]["id"]

        doctor = {"Authorization": f"Bearer {tokens['doctor']}"}
        encounters = client.get(f"/api/v1/patients/{found['patient_id']}/encounters", headers=doctor)
        if encounters.status_code == 200 and encounters.json():
            found["encounter_id"] = encounters.json()[0]["id"]
    return found


def scenarios(found: dict[str, str]) -> list[Call]:
    patient_id = found["patient_id"]
    calls = [
        Call("health (no token)", "GET", "/api/v1/health"),
        Call("platform (no token)", "GET", "/api/v1/platform"),
        Call("symptom catalogue (no token)", "GET", "/api/v1/symptoms"),
        Call("who am I", "GET", "/api/v1/me", role="nurse"),
        Call("waiting-room board", "GET", "/api/v1/queue", role="nurse"),
        Call("patient search", "GET", "/api/v1/patients?search=a&limit=20", role="reception"),
        Call("read a patient", "GET", f"/api/v1/patients/{patient_id}", role="doctor"),
        Call("clinical summary", "GET", f"/api/v1/patients/{patient_id}/clinical-summary", role="doctor"),
        Call("patient timeline", "GET", f"/api/v1/patients/{patient_id}/timeline", role="doctor"),
        Call("free slots", "GET", "/api/v1/practitioners", role="reception"),
        Call("audit log", "GET", "/api/v1/audit-events?limit=25", role="admin"),
        Call(
            "surveillance counts",
            "GET",
            "/api/v1/surveillance/counts?syndrome=all_presentations&interval=day",
            role="analyst",
        ),
        Call(
            "forecast (poisson)",
            "GET",
            "/api/v1/surveillance/forecast?syndrome=all_presentations&horizon=7&method=poisson",
            role="analyst",
        ),
        Call(
            "forecast (seasonal naive)",
            "GET",
            "/api/v1/surveillance/forecast?syndrome=all_presentations&horizon=7&method=seasonal_naive",
            role="analyst",
        ),
    ]
    if "encounter_id" in found:
        calls.append(Call("read a visit", "GET", f"/api/v1/encounters/{found['encounter_id']}", role="doctor"))
    return calls


def write_report(run: Run, path: Path, base_url: str, note: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {
        "experiment": "E4 load",
        "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "base_url": base_url,
        "note": note,
        **run.as_report(),
    }
    path.write_text(json.dumps(report, indent=2) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument(
        "--issuer",
        default="http://e2e.caresentinel.invalid/realms/caresentinel",
        help="Must match the running API's OIDC_ISSUER.",
    )
    parser.add_argument("--concurrency", type=int, default=10, help="Requests in flight at once.")
    parser.add_argument("--seconds", type=float, default=20.0, help="How long to measure for.")
    parser.add_argument("--warmup", type=float, default=3.0, help="Discarded first pass.")
    parser.add_argument("--report", type=Path, default=REPORT_PATH, help="Where to write the result.")
    parser.add_argument("--no-report", action="store_true", help="Print the table and write nothing.")
    parser.add_argument(
        "--note",
        default="",
        help="What this run was, recorded beside the numbers (machine, database, configuration).",
    )
    arguments = parser.parse_args(argv)

    tokens = sign_tokens(arguments.issuer)
    found = discover(arguments.base_url, tokens)
    calls = scenarios(found)
    print(f"Measuring {len(calls)} endpoints at concurrency {arguments.concurrency} for {arguments.seconds:.0f}s…")
    run = asyncio.run(
        measure(
            arguments.base_url,
            calls,
            tokens,
            concurrency=arguments.concurrency,
            seconds=arguments.seconds,
            warmup_seconds=arguments.warmup,
        )
    )
    print()
    print(run.table())

    broken = [timing for timing in run.timings if timing.unexpected or timing.errors]
    if broken:
        print("\nEndpoints that did not answer as expected:")
        for timing in broken:
            print(f"  {timing.name}: {timing.unexpected} unexpected, {timing.errors} transport errors")

    if not arguments.no_report:
        write_report(run, arguments.report, arguments.base_url, arguments.note)
        print(f"\nWrote {arguments.report}")
    return 1 if broken else 0


if __name__ == "__main__":
    raise SystemExit(main())
