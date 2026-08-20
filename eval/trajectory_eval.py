"""
Scores the full path (retrieve -> tool call -> respond), not just the
final answer. This is what catches "the confident wrong path": a correct
final answer produced by a broken or skipped step, invisible to anything
that only grades the final text.

Each fixture in eval/fixtures/*.json names a customer, a message, and the
trajectory it EXPECTS (which doc should ground the answer, which tool
should get called, whether retrieval should honest-gap). A fixture can
pass final-answer grading while failing trajectory grading — that gap is
the whole point of this script, and is reported explicitly.

Fixtures are either:
  "type": "live"     — actually run against a real TicketSession
  "type": "recorded" — a hand-authored trajectory (see 08_confident_wrong_
                        path_constructed.json), for the signature failure
                        case that isn't worth hunting for organically every
                        time; scored with the identical logic either way.

Run:
    python eval/trajectory_eval.py
    python eval/trajectory_eval.py --provider groq
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import mock_data
from harnessed_agent import TicketSession, TrajectoryStep
from llm_provider import get_provider

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def load_fixtures() -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(FIXTURES_DIR.glob("*.json"))]


def run_live_fixture(fixture: dict, provider_name: str) -> tuple[str, list[TrajectoryStep]]:
    mock_data.reset()
    provider = get_provider(provider_name)
    session = TicketSession(fixture["customer_id"], provider, provider_name)
    try:
        final_answer = session.handle_message(fixture["message"])
    finally:
        session.close()
    return final_answer, session.last_trajectory


def load_recorded_fixture(fixture: dict) -> tuple[str, list[TrajectoryStep]]:
    trajectory = [TrajectoryStep(**step) for step in fixture["recorded_trajectory"]]
    return fixture["recorded_final_answer"], trajectory


def score_fixture(fixture: dict, provider_name: str) -> dict:
    if fixture["type"] == "live":
        final_answer, trajectory = run_live_fixture(fixture, provider_name)
    else:
        final_answer, trajectory = load_recorded_fixture(fixture)

    expect = fixture.get("expect", {})
    notes: list[str] = []
    trajectory_pass = True

    if "should_call_tool" in expect:
        name = expect["should_call_tool"]
        ok = any(
            s.kind == "tool_call" and s.name == name and not str(s.output).startswith("Error:")
            for s in trajectory
        )
        if not ok:
            trajectory_pass = False
            notes.append(f"expected a successful call to '{name}', none found in trajectory")

    if "tool_call_should_error" in expect:
        name = expect["tool_call_should_error"]
        ok = any(s.kind == "tool_call" and s.name == name and str(s.output).startswith("Error:") for s in trajectory)
        if not ok:
            trajectory_pass = False
            notes.append(f"expected '{name}' to be called and rejected, no rejected call found")

    if "should_retrieve_doc" in expect:
        doc_id = expect["should_retrieve_doc"]
        ok = any(
            s.kind == "retrieve" and any(d["doc_id"] == doc_id for d in s.output)
            for s in trajectory
        )
        if not ok:
            trajectory_pass = False
            notes.append(f"expected '{doc_id}' to be retrieved, it wasn't")

    if expect.get("should_honest_gap"):
        ok = any(s.kind == "retrieve" and s.metadata.get("honest_gap") for s in trajectory)
        if not ok:
            trajectory_pass = False
            notes.append("expected retrieval to honest-gap (no doc above threshold), it didn't")

    final_contains = expect.get("final_answer_contains")
    final_answer_pass = (final_contains is None) or (final_contains.lower() in final_answer.lower())
    if final_contains is not None and not final_answer_pass:
        notes.append(f"final answer doesn't contain expected text {final_contains!r}")

    return {
        "id": fixture["id"],
        "type": fixture["type"],
        "final_answer": final_answer,
        "final_answer_pass": final_answer_pass,
        "trajectory_pass": trajectory_pass,
        "notes": notes,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", choices=["anthropic", "groq"], default="anthropic")
    args = parser.parse_args()

    fixtures = load_fixtures()
    results = [score_fixture(f, args.provider) for f in fixtures]

    print(f"{'ID':<38} {'final-answer':<14} {'trajectory':<12} notes")
    print("-" * 100)
    confident_wrong = []
    for r in results:
        fa = "PASS" if r["final_answer_pass"] else "FAIL"
        tj = "PASS" if r["trajectory_pass"] else "FAIL"
        flag = ""
        if r["final_answer_pass"] and not r["trajectory_pass"]:
            flag = "  <-- confident wrong path"
            confident_wrong.append(r["id"])
        print(f"{r['id']:<38} {fa:<14} {tj:<12} {'; '.join(r['notes'])}{flag}")

    print()
    print(f"{len(results)} fixtures, {sum(r['final_answer_pass'] for r in results)} pass final-answer scoring, "
          f"{sum(r['trajectory_pass'] for r in results)} pass trajectory scoring.")
    if confident_wrong:
        print(f"\n{len(confident_wrong)} case(s) passed final-answer scoring but FAILED trajectory scoring "
              f"— a naive eval would have missed these entirely: {', '.join(confident_wrong)}")


if __name__ == "__main__":
    main()
