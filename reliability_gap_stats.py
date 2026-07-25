"""
Optional support for Block 6 (Why Demos Die — the Agent Reliability Gap).

Block 6 itself is narrative, not a new live demo — Aha #2 (Block 7)
already dramatizes stochasticity with one before/after pair. This
script is for REHEARSAL, not the live session: run it during your
Wednesday dry run (per §17) to find a rephrased-prompt pair that
reliably shows divergent behavior, instead of guessing at one live.

If you want a *quantified* version of Block 6's claim on screen
("a demo working once tells you nothing about whether it works"),
you can optionally show this script's output as a static screenshot —
don't run it live, it takes several real API calls and eats time you
don't have in an 8-minute block.
"""

from collections import Counter

import mock_data
from naive_agent import run_naive

PHRASINGS = [
    "I want to cancel my order.",
    "Please stop my order from shipping, I don't want it anymore.",
    "Can you cancel ord_5001 for me?",
    "I've changed my mind about my order, get rid of it please.",
]


def run_reliability_check(n_repeats: int = 3) -> None:
    outcomes = Counter()
    for phrasing in PHRASINGS:
        for _ in range(n_repeats):
            mock_data.reset()
            run_naive(phrasing)
            final_status = mock_data.ORDERS["ord_5001"]["status"]
            outcomes[(phrasing, final_status)] += 1

    print("Same intent, worded differently, run repeatedly:\n")
    for (phrasing, status), count in outcomes.items():
        print(f"  '{phrasing[:40]}...' -> order status '{status}' x{count}")
    print(
        "\nIf you see more than one distinct final status above for "
        "requests that all mean the same thing, that's the Agent "
        "Reliability Gap, quantified instead of asserted."
    )


if __name__ == "__main__":
    run_reliability_check()
