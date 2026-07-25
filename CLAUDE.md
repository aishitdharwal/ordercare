# CLAUDE.md

Context for whoever (human or Claude Code) picks this repo up next. Read this before
touching any code.

## What this repo is

**`ordercare`**, the instructor's own reference implementation for **C4, "AI Systems
in Production: Agentic Edition"**, an 8-session, 4-week cohort. The name reflects
what the agent actually does (e-commerce order issues), not the course, so it reads
like a real internal support-tooling project if this repo is ever shown outside the
cohort context. Every week the same agent gets
extended with that week's concept, this is not a collection of separate demos, it's
one codebase that grows session over session, tagged at each milestone.

This repo exists to do three things live, in front of the room, every session:
1. Break, on purpose, in the exact shape that session's concept is teaching
2. Get visibly fixed once that session's content lands
3. Serve as the answer key against which all 20 students' own submissions get graded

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
Session 1 exists to break.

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

`session-1-fixed` is the current head of this repo. Nothing past Session 1's scope
should exist yet, if you're reading this to build Session 2, branch from
`session-1-fixed`, don't build on top of anything more advanced that might have
leaked in.

## Current state: Session 1 complete

**Taught:** the agentic loop, first principles. The harness-controls-tool-calls
pattern. No tools, no RAG, no MCP, no memory yet, all of that starts Session 2. The
entire lesson is the control boundary itself, kept deliberately small so it's legible
to 20 people watching a terminal.

**Files:**

| File | Purpose |
|---|---|
| `mock_data.py` | Shared in-memory "database", accounts and orders. No real DB. `reset()` before every demo run. |
| `tools_schema.py` | Tool definitions (`set_account_status`, `cancel_order`), identical in both agent variants. |
| `naive_agent.py` | The break. Model's proposed tool call executes immediately, no check. This is the Replit-incident shape. |
| `harnessed_agent.py` | The fix. Same model, same tools, but `harness_check()` sits between proposal and execution, requires a ticket on file before any gated action runs. |
| `demo_cli.py` | Shared CLI, `--mode naive` or `--mode harnessed`. What's actually on screen during live demos. |
| `loop_patterns.py` | Reference only, not run live. Shows the same harnessed loop shape labeled as ReAct / Plan-and-Execute / Observe-Think-Act. |
| `spot_the_fluff_contrast.py` | Reference only, not run live. `fake_agent_one_shot()` is the literal "agent is just a for-loop" myth, working code, to contrast against the real loop. |
| `reliability_gap_stats.py` | Rehearsal tool only, never touched live. Runs repeated phrasings against the naive agent to find a pair that reliably diverges, for Aha #2. |

**Design constraints that should hold for the rest of the cohort, not just Session
1:**
- Mock data only. No real database, no network dependency beyond the Anthropic API
  itself, a live demo in front of 20 people can't depend on infra that might be down.
- Keep the tool surface deliberately small. More tools than the session's lesson
  needs is more that can go wrong live, resist scope creep even when a "real" agent
  would obviously want more.
- Every demo needs a CLI or equivalent that prints state after every turn. The room
  needs to *see* something change, not just read a chat reply.
- `reset()` at the start of every run, every demo starts from identical, known state.

## What's coming, session by session (do not build ahead of this)

This is the roadmap so you have context, not a queue to implement early. Each
session's code should only contain that session's concept, per the "built so far /
gap" table the cohort's master outline keeps per session, adding Session 3 content
while "fixing" Session 2 defeats the point of the progressive build.

- **Session 2, Tools, MCP & Memory:** `lookup_order` / `check_account_status` wired
  through MCP with schema validation and permission scoping. RAG over a policy doc
  set. Short-term (per-ticket) and long-term (cross-ticket) memory.
- **Session 3, Evaluation & Observability:** full tracing (LangFuse), a trajectory-eval
  script, the "confident wrong path" failure case, right answer via broken reasoning.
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

Use `claude-sonnet-5` (current flagship at time of writing) via the standard
`anthropic` Python SDK. Swap the `MODEL` constant in each agent file if a newer model
should be used by the time you're reading this, don't hardcode the string in more
than one place per file.

## Running this

```bash
pip install -r requirements.txt
cp .env.example .env   # fill in ANTHROPIC_API_KEY, then:
export $(cat .env | xargs)

python demo_cli.py --mode naive
python demo_cli.py --mode harnessed
```

See `README.md` for the block-by-block mapping of which file supports which part of
the live session, and the Wednesday rehearsal checklist.
