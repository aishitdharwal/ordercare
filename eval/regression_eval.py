"""
The CI regression gate (Session 4). Wraps trajectory_eval.py's per-fixture
scoring into a single number — trajectory pass rate, not final-answer pass
rate, since final-answer scoring is exactly what a "confident wrong path"
sneaks past (see trajectory_eval.py's own docstring and README's Break It
Live section) — and compares it against a stored baseline.

Relative regression, not an absolute bar: fails only if the score drops more
than REGRESSION_THRESHOLD_POINTS below baseline, not if it's simply under some
fixed number. An absolute threshold lets a score drift downward forever as
long as it never dips below the line; relative regression catches the drift
itself.

Usage:
    python eval/regression_eval.py                     # run gate against baseline
    python eval/regression_eval.py --update-baseline    # (re)write baseline.json
    python eval/regression_eval.py --provider groq
"""

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from eval.trajectory_eval import load_fixtures, score_fixture

BASELINE_PATH = Path(__file__).parent / "baseline.json"
DEFAULT_THRESHOLD_POINTS = 15


def run_suite(provider_name: str) -> dict:
    fixtures = load_fixtures()
    results = [score_fixture(f, provider_name) for f in fixtures]
    pass_count = sum(r["trajectory_pass"] for r in results)
    pass_rate = round(100 * pass_count / len(results), 1)
    return {"pass_rate": pass_rate, "results": results}


def load_baseline() -> dict:
    if not BASELINE_PATH.exists():
        return {"pass_rate": 0.0}
    return json.loads(BASELINE_PATH.read_text())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", choices=["anthropic", "groq"], default="anthropic")
    parser.add_argument("--update-baseline", action="store_true")
    parser.add_argument(
        "--threshold", type=float,
        default=float(os.environ.get("REGRESSION_THRESHOLD_POINTS", DEFAULT_THRESHOLD_POINTS)),
    )
    args = parser.parse_args()

    run = run_suite(args.provider)

    print(f"\nRegression eval (trajectory scoring) — pass rate: {run['pass_rate']}%\n")
    for r in run["results"]:
        mark = "PASS" if r["trajectory_pass"] else "FAIL"
        print(f"  [{mark}] {r['id']}  {'; '.join(r['notes']) if r['notes'] else ''}")

    if args.update_baseline:
        BASELINE_PATH.write_text(json.dumps({"pass_rate": run["pass_rate"]}, indent=2) + "\n")
        print(f"\nBaseline updated: {run['pass_rate']}%")
        return

    baseline = load_baseline()
    drop = baseline["pass_rate"] - run["pass_rate"]
    print(f"\nBaseline: {baseline['pass_rate']}%  |  Current: {run['pass_rate']}%  |  "
          f"Drop: {drop:.1f} points  |  Threshold: {args.threshold} points")

    if drop > args.threshold:
        print(f"\nREGRESSION GATE: FAILED — dropped {drop:.1f} points, exceeds {args.threshold}-point threshold.")
        sys.exit(1)

    print("\nREGRESSION GATE: PASSED")


if __name__ == "__main__":
    main()
