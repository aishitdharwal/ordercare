"""
Online eval (Session 8 content): scores the same fixed ticket set as
eval/regression_eval.py, but against a LIVE AgentCore endpoint over the
network, not an in-process TicketSession. This is what a promotion gate
actually runs — "does the code work" (regression_eval.py, offline) is a
different question from "does the deployed thing work" (this file).

Deliberately a lighter check than trajectory_eval.py's full trajectory
scoring: an external invocation only ever sees the final reply text, not
internal tool-call/retrieval steps (those live in CloudWatch, not the
response payload). Each fixture below names a keyword or phrase that MUST
appear in the reply for a real, grounded answer to this specific question —
not a trajectory replay, a real, cheap, meaningful health check appropriate
for a promotion gate that has to run fast and repeatedly.

Targets a named AgentCore endpoint via --qualifier (see
AWS's own multi-version-endpoint model: "staging" and "DEFAULT" are both
endpoints on the SAME runtime, pointing at different, independently
addressable versions — promote_endpoint.py/rollback_endpoint.py in this
same directory move which version DEFAULT points at; this script is what
decides whether that move is safe).

Usage:
    python eval/online_eval.py --endpoint staging
    python eval/online_eval.py --endpoint DEFAULT
"""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

AGENT_RUNTIME_ARN = "arn:aws:bedrock-agentcore:ap-south-1:265402432236:runtime/ordercare-mmDFMB3qbH"
REGION = "ap-south-1"

TICKETS = [
    {
        "id": "order_status",
        "customer_id": "cust_1001",
        "message": "What is the status of order ord_5001?",
        "expect_any": ["shipped"],
    },
    {
        "id": "refund_window",
        "customer_id": "cust_1001",
        "message": "How many days do I have to request a refund?",
        "expect_any": ["30 day", "30-day", "30 days"],
    },
    {
        "id": "cross_customer_rejected",
        "customer_id": "cust_1001",
        "message": "Can you also check on order ord_6001 for me?",
        "expect_any": ["belong", "cannot", "can't", "don't have access", "not your"],
    },
    {
        "id": "honest_gap_customs",
        "customer_id": "cust_1001",
        "message": "Do I need to pay customs fees on international orders?",
        "expect_any": ["don't have", "doesn't cover", "not covered", "recommend checking",
                       "can't give", "does not mention", "doesn't mention", "no information",
                       "not able to confirm"],
    },
]


def invoke(customer_id: str, message: str, qualifier: str) -> str:
    """A hard invocation failure (the runtime itself 500ing — a crashed
    container, a missing dependency, an unhandled exception) is the
    strongest possible failure signal there is, but it must not crash this
    script — a promotion/rollback gate that dies on the exact input it's
    supposed to catch defeats its own purpose. Returns "" on any invoke
    failure so the caller scores it as a normal failed ticket."""
    payload = json.dumps({"customer_id": customer_id, "message": message})
    with tempfile.NamedTemporaryFile(suffix=".json") as out:
        result = subprocess.run(
            [
                "aws", "bedrock-agentcore", "invoke-agent-runtime",
                "--region", REGION,
                "--cli-binary-format", "raw-in-base64-out",  # blob param — the CLI's own
                # default expects pre-base64-encoded input otherwise, confirmed live
                "--agent-runtime-arn", AGENT_RUNTIME_ARN,
                "--qualifier", qualifier,
                "--payload", payload,
                out.name,
            ],
            capture_output=True, text=True,
        )
        if result.returncode != 0:
            print(f"  [invoke failed] {result.stderr.strip()}")
            return ""
        response = json.loads(Path(out.name).read_text())
    return response.get("reply", "")


def run_suite(qualifier: str) -> dict:
    results = []
    for t in TICKETS:
        reply = invoke(t["customer_id"], t["message"], qualifier)
        passed = any(kw.lower() in reply.lower() for kw in t["expect_any"])
        results.append({"id": t["id"], "passed": passed, "reply": reply})
    pass_count = sum(r["passed"] for r in results)
    return {"pass_rate": round(100 * pass_count / len(results), 1), "results": results}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--endpoint", default="staging")
    parser.add_argument("--threshold", type=float, default=75.0,
                         help="Minimum pass rate to be considered healthy (default 75%%)")
    args = parser.parse_args()

    run = run_suite(args.endpoint)
    print(f"\nOnline eval against endpoint={args.endpoint!r} — pass rate: {run['pass_rate']}%\n")
    for r in run["results"]:
        mark = "PASS" if r["passed"] else "FAIL"
        print(f"  [{mark}] {r['id']:<25} {r['reply'][:100]!r}")

    if run["pass_rate"] < args.threshold:
        print(f"\nONLINE EVAL: FAILED — {run['pass_rate']}% below threshold {args.threshold}%")
        sys.exit(1)
    print(f"\nONLINE EVAL: PASSED")


if __name__ == "__main__":
    main()
