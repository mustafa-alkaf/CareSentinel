"""Compare reusable inference output with committed reference cases."""

import argparse
import json
from pathlib import Path

from app.ml.exceptions import NoRecognizedSymptomsError
from app.ml.inference import infer

DEFAULT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "baseline_prediction_cases.json"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture", type=Path, default=DEFAULT)
    parser.add_argument("symptoms", nargs="*")
    args = parser.parse_args()
    cases = (
        [{"name": "command-line", "symptoms": args.symptoms}] if args.symptoms else json.loads(args.fixture.read_text())
    )
    differences = []
    for case in cases:
        try:
            output = infer(case["symptoms"])
            actual = output.raw_label
        except NoRecognizedSymptomsError:
            actual = "no_recognized_symptoms"
        expected = case.get("raw_label", actual)
        ok = actual == expected
        print(f"{case['name']}: {'PASS' if ok else 'FAIL'} raw={actual}")
        if not ok:
            differences.append({"case": case["name"], "expected": expected, "actual": actual})
    if differences:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
