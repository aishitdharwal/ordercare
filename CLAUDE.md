# CLAUDE.md

Context for whoever (human or Claude Code) picks this repo up next. Read this before
touching any code.

## What this repo is

**`ordercare`**, the instructor's own reference implementation for **C4, "AI Systems
in Production: Agentic Edition"**, an 8-session, 4-week cohort. The name reflects
what the agent actually does (e-commerce order issues), not the course, so it reads
like a real internal support-tooling project if this repo is ever shown outside the
cohort context. Every week the same agent gets extended with that week's concept,
this is not a collection of separate demos, it's one codebase that grows session
over session, tagged at each milestone.

This is **Codebase 1** of a deliberate two-repo split (starting Session 2 prep):
this repo contains **only correct, working code**, ever. It's the thing tagged, and
the thing shown as "the fix" at the close of every live demo, so students see the
same clean architecture they're meant to build toward. It also serves as the answer
key against which all 20 students' own submissions get graded.

The naive/unscoped/broken variants used to *produce* those live demos — the "before"
side of every before/after contrast — live in a separate sibling repo, `c4-codebase`
(Codebase 2, lecture-demos, throwaway quality, never tagged, never imported from
here). See that repo's own `CLAUDE.md` for its structure. This split didn't exist
during Session 1 prep — `naive_agent.py` and a few rehearsal-only scripts lived in
this repo at the time and were pulled out afterward, once the two-codebase pattern
was adopted. `session-1-fixed` (the tag, not the current working tree) still
reflects that older, single-repo state and is never rewritten.

**This is not student code.** Students build their own version of the same
architecture in parallel. This repo is the instructor's, used for live demos.

## Fixed domain, not a choice

Every student, and this reference agent, builds the same **e-commerce order support**
agent: refunds, order status, delivery issues. Domain was originally going to be a
student choice (e-commerce/fintech/SaaS), that was cut, it's fixed for everyone now
so that one rubric, one set of test tickets, and this reference build's own mock data
and policy docs all apply identically across every submission. Don't add
fintech/SaaS-flavored code anywhere, it's not coming back.

## The one idea everything else builds on

**The harness decides, not the model.** The LLM can propose an action. It cannot be
the last checkpoint before that action happens. Something else, code, not a prompt
instruction, has to sit between "the model wants to do X" and "X actually happens."
Every session from here on is a variation on making that boundary smarter,
better-scoped, and harder to route around. Don't ever implement a safety boundary as
a system-prompt instruction ("please don't do X"), that's the exact naive pattern
Session 1 exists to break. Because this repo never contains an unharnessed variant,
that pattern should never reappear here in any form — the "no check" version only
ever exists in `c4-codebase`.

## Git tag convention

At the end of every session's prep, once the week's demo is rehearsed and reliable,
tag the working state:

```
git tag session-N-fixed
```

To start building the next session's content, branch from last week's tag:

```
git checkout session-(N-1)-fixed
```

`session-1-fixed` is tagged and immutable — never rewrite it. The current working
tree has since moved past it (the two-repo split, described above) in preparation
for Session 2; that's expected and is not a violation of the tag's stability, since
the tag itself hasn't changed.

## Current state: Session 1 + Session 2 complete, Session 3 in prep

**Session 1 taught:** the agentic loop, first principles. The harness-controls-tool-calls
pattern, kept deliberately small so it's legible to 20 people watching a terminal.

**Session 2 taught:** real tools behind MCP (schema validation + permission scoping),
RAG over a policy doc set, short-term and long-term memory. This is also the full
scope of Assignment 1 (`S2/assignment-1-brief.md`) — the bar was "does it actually
work end to end on real (mock) data, with the harness deciding what's allowed to run."

**The tool surface changed.** Session 1's `set_account_status` / `cancel_order` were
generic placeholder tools used only to teach the harness pattern abstractly — they
were never the flagship project's real tools (the parent CLAUDE.md's fixed tool list
is `lookup_order`, `check_account_status`, `issue_refund`). They're retired from the
working tree now that the real tools exist; `session-1-fixed` stays frozen with them,
untouched. `issue_refund` isn't built yet — it's gated behind HITL/guardrails,
Session 7.

**Files:**

| File | Purpose |
|---|---|
| `mock_data.py` | Shared in-memory "database" — 4 customers (active/flagged/suspended), 8 orders, and a prior-ticket-history store keyed by customer_id. `reset()` before every run. |
| `mcp_server.py` | Real MCP server (FastMCP, stdio transport) exposing `lookup_order` / `check_account_status`. Schema validation comes free from type hints (a malformed call never reaches the function body). Permission scoping is hand-written: each tool checks the requested order/account's customer_id against `ORDERCARE_CUSTOMER_ID`, set in the server's environment at launch — never trusted from anything the model says. |
| `mcp_client.py` | Sync wrapper around the MCP SDK's async stdio client. One `MCPToolClient` per ticket, launches `mcp_server.py` as a subprocess scoped to that ticket's customer_id. Tool schemas (Anthropic/Groq wire formats) are derived from the live server's `list_tools()`, not hand-written — the two sides can't drift out of sync. Implementation note: the whole session (connect → serve calls → close) runs as one coroutine on a background thread, because the SDK's anyio task groups require enter/exit in the same asyncio task; separate `run_until_complete()` calls per operation broke that. |
| `policy_docs/` | 7 short markdown docs, each with a specific number (day counts, fees, percentages) — vague docs make grounding unverifiable. One realistic topic (customs fees) is deliberately uncovered, for the honest-gap requirement. |
| `retriever.py` | Chroma (`EphemeralClient`, rebuilt fresh every run) + `sentence-transformers` (`all-MiniLM-L6-v2`). Prints which doc(s) were used and their cosine distance for every query. `HONEST_GAP_DISTANCE = 0.65`, tuned empirically — 0.9 let the customs-fees question retrieve an irrelevant doc anyway; 0.65 cleanly separated 4 covered vs. 2 uncovered test questions. |
| `llm_provider.py` | Provider abstraction — `AnthropicProvider` (documented stack) and `GroqProvider` (`openai/gpt-oss-120b`, free tier, demo-only). The harness loop only ever sees `ModelResponse`/`ToolCall`, never a provider-native message shape. |
| `harnessed_agent.py` | `TicketSession` — the harness. Tool calls are dispatched through `mcp_client`, never executed directly; that protocol boundary (schema + permission checks, both server-side) *is* the harness for these two tools. RAG context is injected per-turn only, never persisted into `self.messages` (see pitfall below). Long-term memory (prior tickets) is folded into the system prompt once, at construction. |
| `demo_cli.py` | Runs the agent interactively. Prompts for a customer_id once at startup (the ticket-scoping boundary), then holds a real multi-turn conversation. No naive mode — see `c4-codebase` for the before/after contrast. |
| `tracing.py` | `Tracer` — one per ticket, wraps LangFuse. A span for every retrieval and tool call, a generation for the final reply. No-ops with a one-time warning if `LANGFUSE_PUBLIC_KEY`/`LANGFUSE_SECRET_KEY` aren't set — tracing is observability bolted on, never load-bearing for the harness itself. |
| `eval/trajectory_eval.py` | Scores the full path (retrieve → tool call → respond) against `eval/fixtures/*.json`, not just the final answer. Reports fixtures that pass final-answer grading but fail trajectory grading — the "confident wrong path," made into an automatic, repeatable check instead of something a reviewer has to notice by reading closely. |
| `eval/fixtures/*.json` | 8 test tickets. `07_silent_retrieval_failure` is real and deterministically reproducible (pure embedding math, no LLM randomness) — a refund-timing question that never retrieves `refund_eligibility.md`, only adjacent-but-wrong docs, yet still gets a plausible-sounding final answer. `08_confident_wrong_path_constructed` is `"type": "recorded"` — a hand-authored trajectory, not live-captured, per the parent CLAUDE.md's own framing of this fixture as "deliberately constructed." Both fail trajectory scoring while passing final-answer scoring; the other 6 fixtures pass both. |

**Why 08 is recorded instead of live-captured:** `gpt-oss-120b` reliably calls
`lookup_order` and retrieves `refund_eligibility.md` correctly for a direct
"is my order eligible for a refund" question — verified 4/4 runs. It doesn't
organically skip either step often enough to demo live. The signature failure
mode is real and worth teaching regardless of whether this specific model
happens to be well-behaved enough not to exhibit it today — hence "recorded":
a hand-authored trajectory where neither step happened, checked against a real
order (`ord_5002`, delivered 2026-07-05, 26 days before the fixture's "today")
so the final answer is genuinely, factually correct — not just plausible.

**A pitfall worth knowing if you touch `harnessed_agent.py`:** the first version of
`TicketSession` baked the retrieved RAG context permanently into `self.messages`
history. On Groq (`gpt-oss-120b`) this made the model treat every past retrieval as
a still-open item, and it started re-answering *every* prior topic on *every* new
turn — a growing recap that got longer each reply. Fix: RAG context is sent to the
model for that turn only (via a separate `working` messages list built fresh each
call), while `self.messages` — the persisted short-term memory — only ever stores
the raw question and the final replies. Verified against 7 scenarios after the fix:
each turn now answers only what was asked.

Also: `mcp_client.call_tool()` doesn't raise on a permission/validation rejection —
per MCP semantics, that's a normal tool result with `isError=True`, returned as an
`"Error: ..."` string, not a Python exception. The harness prints `[MCP] rejected
...` by checking for that prefix, not by catching an exception — an earlier version
only logged on actual exceptions and silently missed every real rejection.

**Design constraints that should hold for the rest of the cohort, not just Session
1:**
- Mock data only. No real database, no network dependency beyond the model API
  itself, a live demo in front of 20 people can't depend on infra that might be down.
- Keep the tool surface deliberately small. More tools than the session's lesson
  needs is more that can go wrong live, resist scope creep even when a "real" agent
  would obviously want more.
- Every demo needs a CLI or equivalent that prints state/reasoning after every turn.
  The room needs to *see* something happen (a tool call, a rejection, a retrieved
  doc), not just read a chat reply.
- `reset()` at the start of every run, every demo starts from identical, known state.
- No naive/unscoped/unharnessed variant of anything, ever, in this repo. That code
  belongs in `c4-codebase` only.

## What's coming, session by session (do not build ahead of this)

This is the roadmap so you have context, not a queue to implement early. Each
session's code should only contain that session's concept, per the "built so far /
gap" table the cohort's master outline keeps per session, adding Session 3 content
while "fixing" Session 2 defeats the point of the progressive build.

- **Session 4, Regression Gates:** a CI eval pipeline that blocks a quality-regressed
  deploy, a before/after eval report with a real number.
- **Session 5, Autonomy Ladder & A2A:** a bounded, deliberately restrained look at
  multi-agent, a written decision doc justifying either a controlled handoff or
  staying single-agent. Most agents, including likely this reference one, should
  stay single-agent, don't add a second agent as a default.
- **Session 6:** guest lecture, no code milestone.
- **Session 7, Guardrails, HITL & Cost:** real HITL approval gates with pause/resume,
  Cedar-style policy boundaries, PII guardrails, structured-output schemas, semantic
  caching, token/cost tracking.
- **Session 8, Deploy & Load Test:** deployed on both AWS ECS and AWS Bedrock
  AgentCore, a real Apache Bench load test, latency/cost/failure-point report.

## Model

Production/default: `claude-sonnet-5` via the standard `anthropic` Python SDK —
this is the documented stack per the parent CLAUDE.md and what every session past
this one assumes. Swap the `MODEL` constant in `llm_provider.py`'s `AnthropicProvider`
if a newer model should be used, don't hardcode the string elsewhere.

Demo-only alternative: Groq free tier (`openai/gpt-oss-120b`), selected via
`--provider groq` on `demo_cli.py`. Exists purely to cut live-session API cost/rate-limit
risk — it is not a stack change. `llm_provider.py` holds both backends behind one
interface (`ModelResponse` / `ToolCall`) so the harness loop never branches on which
provider is running; the harness logic is identical either way.

## Running this

```bash
pip install -r requirements.txt
cp .env.example .env   # fill in ANTHROPIC_API_KEY (and GROQ_API_KEY if using groq)
# .env is loaded automatically via load_dotenv() in llm_provider.py — no export needed

python demo_cli.py
python demo_cli.py --provider groq   # free-tier demo substitute

python eval/trajectory_eval.py --provider groq   # trajectory eval suite
```

Prompts for a customer_id at startup (try `cust_1001`), then holds a multi-turn
conversation scoped to that ticket. See `README.md` for sample scenarios, the
Break It Live walkthrough, and the full file table. For the naive-vs-harnessed
and other before/after live-demo contrasts, see the sibling `c4-codebase` repo
instead.
