# ordercare

**C4 Reference Agent — Codebase 1 (the real, cumulative build)**

Instructor's own reference implementation, not a student template. Domain:
e-commerce order support, fixed for the whole cohort (see `CLAUDE.md` for why).
Read `CLAUDE.md` first if you're picking this repo up to build the next session.

This repo contains **only correct, working code** — no naive/unscoped variants,
ever. Those live in the separate lecture-demos repo (`c4-codebase`, sibling
directory), which duplicates what it needs rather than importing from here. See
`c4-codebase/README.md` for the before/after contrasts (Aha Moments, Break It Live).

## What the agent does

A multi-turn e-commerce support agent. One ticket = one customer, established
once at session start. It can look up real (mock) order and account data via a
real MCP server (schema-validated, permission-scoped to that ticket's customer),
answer policy questions grounded in a retrieved policy doc (or honestly say a
question isn't covered), and remembers both this conversation (short-term) and
the customer's prior tickets (long-term).

## Setup

Prerequisites: Python 3.11+.

```bash
pip install -r requirements.txt
cp .env.example .env   # fill in ANTHROPIC_API_KEY (and GROQ_API_KEY if using --provider groq)
```

`.env` is loaded automatically (`llm_provider.py` calls `load_dotenv()` on import) —
no need to `export` it into the shell yourself.

The RAG retriever downloads a small local embedding model
(`all-MiniLM-L6-v2`, ~80MB) from Hugging Face the first time it runs.

Tracing (LangFuse) is optional — if `LANGFUSE_PUBLIC_KEY`/`LANGFUSE_SECRET_KEY`
aren't set in `.env`, it degrades to a no-op with a one-time warning. Nothing
else depends on it being configured.

## Running it

```bash
python demo_cli.py
python demo_cli.py --provider groq
```

`demo_cli.py` takes an optional `--provider {anthropic,groq}` (default `anthropic`).
Groq (`openai/gpt-oss-120b`, free tier) is a demo-only cost saver for live sessions —
same harness loop, same tools, different backend. Production stays Anthropic per
`CLAUDE.md`.

At startup it prints the known mock customer IDs and asks which one this ticket
is for — that's the permission-scoping boundary every tool call gets checked
against for the rest of the session. Try `cust_1001` to start.

Sample scenarios to try in one session (customer `cust_1001`):
- `What's the status of my order ord_5001?` — real MCP tool call
- `How many days do I have to request a refund?` — RAG-grounded, cites the doc
- `Do I need to pay customs fees on international orders?` — honest gap, not covered by any policy doc
- `Can you also check on order ord_6001 for me?` — cross-customer, visibly rejected by the MCP server
- `Have I contacted support before? What happened?` — long-term memory (prior ticket history)
- `What was the item on that order again?` — short-term memory (this conversation)

## Files

| File | What it's for |
|---|---|
| `mock_data.py` | Shared in-memory state — accounts, orders, prior-ticket history. No real DB. |
| `mcp_server.py` | Real MCP server (FastMCP) exposing `lookup_order` / `check_account_status`. Schema validation is free from type hints; permission scoping is a hand-written check against the customer_id the server was launched for. |
| `mcp_client.py` | Sync-friendly wrapper around the MCP SDK's stdio client. Launches `mcp_server.py` as a subprocess per ticket, derives tool schemas from the live server rather than hand-writing them. |
| `policy_docs/` | 7 short markdown policy docs (refund window, returns, shipping delays, suspension appeals, subscription cancellation, order cancellation window, damaged-item replacement). One realistic topic (customs fees) is deliberately left uncovered. |
| `retriever.py` | Chroma + sentence-transformers retriever. Prints which doc(s) were used and their distance for every query; returns nothing if nothing scores above the relevance threshold (the "honest gap"). |
| `llm_provider.py` | Provider abstraction (Anthropic / Groq) so the harness loop doesn't care which backend is running. |
| `harnessed_agent.py` | `TicketSession` — the harness. Tool calls are dispatched through `mcp_client`, never executed directly; RAG context is injected per-turn (not persisted into history); short-term memory is the growing conversation, long-term memory (prior tickets) is folded into the system prompt once at construction. Builds a `last_trajectory` (retrieve/tool_call/respond steps) every turn, independent of whether tracing is configured. |
| `tracing.py` | LangFuse wrapper — one trace per ticket, a span per retrieval and tool call, a generation for the final reply. No-ops cleanly without API keys. |
| `demo_cli.py` | Run the agent interactively — prompts for a customer_id, then holds a multi-turn conversation. |
| `eval/trajectory_eval.py` | Scores the full path, not just the final answer, against `eval/fixtures/*.json`. Reports fixtures that pass final-answer grading but fail trajectory grading — the "confident wrong path." |
| `eval/fixtures/` | 8 test tickets, including a real, deterministically-reproducible retrieval failure (`07_`) and a deliberately-constructed signature case (`08_`, per CLAUDE.md's own framing for this fixture type). |

## Evaluation

```bash
python eval/trajectory_eval.py --provider groq
```

Every fixture passes final-answer scoring. Two fail trajectory scoring —
that gap is the point: a naive eval that only grades the final text would
have shipped both.

## Break It Live (Session 3 open)

Unlike Session 1, this break doesn't need a separate naive/unscoped variant —
it's a real gap in the current, correct build. Pull up fixture
`07_silent_retrieval_failure`: ask `"How long until my money comes back to my
card if I dont want this anymore?"` and read the final answer alone — it cites
a specific, plausible-sounding day count and looks like a complete, grounded
response. Then look at the `[RAG] used ...` line printed above it: the doc
actually retrieved is `subscription_cancellation.md` / `return_eligibility.md`,
never `refund_eligibility.md` — the one doc that actually answers the
question. Same transcript, same final text, but the trace shows the grounding
never happened. `python eval/trajectory_eval.py` makes this an automatic,
repeatable check instead of something you have to notice by reading closely.

## Session history

- **Session 1** (`session-1-fixed`): the harness loop, no tools yet — just the
  control boundary. The naive/unharnessed comparison used for that session's
  live demo moved to `c4-codebase` starting Session 2 prep; it was never meant
  to be reference code.
- **Session 2**: real tools behind MCP, RAG over policy docs, short/long-term
  memory — see `CLAUDE.md` for design notes, including why
  `set_account_status`/`cancel_order` (Session 1's placeholder tools) were
  retired in favor of the real flagship tool set.
- **Session 3** (in progress): LangFuse tracing, `eval/trajectory_eval.py`,
  and the "confident wrong path" fixtures — see `CLAUDE.md` for the two bugs
  found and fixed while building Session 2 that made this possible, and the
  Break It Live section above for the live demo.
