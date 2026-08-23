"""
Token/cost ledger (Session 7, Assignment 3 S2.8). SQLite, deliberately
hand-rolled — no managed AWS service gives per-ticket LLM token cost the
way this does, so there's nothing worth migrating onto AgentCore/Bedrock
here (unlike retrieval, compute, and the policy boundary, all migrated
elsewhere this pass).

Every provider call logs one row: ticket, step (retrieve/tool_call/respond,
matching harnessed_agent.TrajectoryStep.kind), provider, model, token
counts, and estimated cost. `report()` answers the two questions the brief
asks for with a real number: total spend across a test run, and which
ticket/step is the most expensive.

Pricing table is Anthropic's published per-million-token rates as of this
build (see PRICING below) — approximate for Groq (free tier, $0) and any
model not listed, logged as token counts only in that case, cost=None
rather than a fabricated number.
"""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

# AgentCore's container filesystem is read-only outside /tmp — found live,
# a deployed invocation crashed with "sqlite3.OperationalError: unable to
# open database file" writing next to this module. ORDERCARE_LEDGER_PATH
# lets the deploy path point this at /tmp; local runs (demo_cli.py, eval)
# keep the old next-to-this-file default, unaffected.
#
# Known, unresolved gap, found live doing a Session 8 dry run: this only
# fixes the CRASH, not the deeper problem. /tmp inside an AgentCore
# container is still not reachable from any external process once the
# invocation ends -- there's no way to `cat` or query a file inside a
# managed serverless container from a laptop. So report() / running this
# module directly against ORDERCARE_LEDGER_PATH's default will show real
# rows for local runs (demo_cli.py, eval) but $0 / 0 tokens for the
# deployed agent, no matter how much real traffic hit it -- the write
# succeeds, the read from outside the container just isn't possible.
# Same class of bug hitl/approval_gate.py's own docstring documents
# fixing for the approval store (a local file, even redirected to /tmp,
# "provably can't work" once mcp_server.py runs inside the container) --
# that fix moved to DynamoDB; this file was never given the equivalent
# fix. Until it is, treat any cost number shown by running this module
# locally as local-dev-only, never as the deployed agent's real spend.
DB_PATH = Path(os.environ.get("ORDERCARE_LEDGER_PATH", str(Path(__file__).parent / "ledger.db")))

# USD per 1M tokens, (input, output). Update if llm_provider.py's MODEL
# constant changes — deliberately not fetched from an API, so it can't
# silently go stale without a diff showing it.
PRICING = {
    "claude-sonnet-5": (3.00, 15.00),
    "claude-sonnet-4-5": (3.00, 15.00),
    "gpt-oss-120b": (0.0, 0.0),  # Groq free tier
}


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS usage (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_id TEXT NOT NULL,
            step TEXT NOT NULL,
            provider TEXT NOT NULL,
            model TEXT NOT NULL,
            input_tokens INTEGER NOT NULL,
            output_tokens INTEGER NOT NULL,
            cost_usd REAL,
            created_at TEXT NOT NULL
        )
    """)
    return conn


def log_usage(ticket_id: str, step: str, provider: str, model: str,
              input_tokens: int, output_tokens: int) -> None:
    rates = PRICING.get(model)
    cost = None
    if rates is not None:
        cost = (input_tokens / 1_000_000) * rates[0] + (output_tokens / 1_000_000) * rates[1]

    with closing(_connect()) as conn:
        conn.execute(
            "INSERT INTO usage (ticket_id, step, provider, model, input_tokens, output_tokens, cost_usd, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (ticket_id, step, provider, model, input_tokens, output_tokens, cost,
             datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()


def report() -> dict:
    with closing(_connect()) as conn:
        total_cost = conn.execute("SELECT COALESCE(SUM(cost_usd), 0) FROM usage").fetchone()[0]
        total_tokens = conn.execute("SELECT COALESCE(SUM(input_tokens + output_tokens), 0) FROM usage").fetchone()[0]
        by_step = conn.execute(
            "SELECT step, SUM(cost_usd), SUM(input_tokens + output_tokens), COUNT(*) "
            "FROM usage GROUP BY step ORDER BY SUM(cost_usd) DESC NULLS LAST"
        ).fetchall()

    return {
        "total_cost_usd": round(total_cost, 6),
        "total_tokens": total_tokens,
        "by_step": [
            {"step": s, "cost_usd": round(c or 0, 6), "tokens": t, "calls": n}
            for s, c, t, n in by_step
        ],
    }


if __name__ == "__main__":
    r = report()
    print(f"Total spend: ${r['total_cost_usd']} across {r['total_tokens']} tokens\n")
    print(f"{'step':<15} {'cost_usd':<12} {'tokens':<10} calls")
    for row in r["by_step"]:
        print(f"{row['step']:<15} {row['cost_usd']:<12} {row['tokens']:<10} {row['calls']}")
    if r["by_step"]:
        most_expensive = max(r["by_step"], key=lambda x: x["cost_usd"])
        print(f"\nMost expensive step: {most_expensive['step']} (${most_expensive['cost_usd']})")
