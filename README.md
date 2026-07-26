# ordercare

**C4 Reference Agent — Codebase 1 (the real, cumulative build)**

Instructor's own reference implementation, not a student template. Domain:
e-commerce order support, fixed for the whole cohort (see `CLAUDE.md` for why).
Read `CLAUDE.md` first if you're picking this repo up to build the next session.

This repo contains **only correct, working code** — no naive/unscoped variants,
ever. Those live in the separate lecture-demos repo (`c4-codebase`, sibling
directory), which duplicates what it needs rather than importing from here. See
`c4-codebase/README.md` for the before/after contrasts (Aha Moments, Break It Live).

## Setup

```bash
pip install -r requirements.txt
cp .env.example .env   # fill in ANTHROPIC_API_KEY (and GROQ_API_KEY if using --provider groq)
```

`.env` is loaded automatically (`llm_provider.py` calls `load_dotenv()` on import) —
no need to `export` it into the shell yourself.

```bash
python demo_cli.py
python demo_cli.py --provider groq
```

`demo_cli.py` takes an optional `--provider {anthropic,groq}` (default `anthropic`).
Groq (`openai/gpt-oss-120b`, free tier) is a demo-only cost saver for live sessions —
same harness loop, same tool schema, different backend. Production stays Anthropic
per `CLAUDE.md`.

## Files

| File | What it's for |
|---|---|
| `mock_data.py` | Shared in-memory state — accounts and orders. No real DB. |
| `tools_schema.py` | Tool specs, defined once, rendered into both Anthropic and Groq wire formats. |
| `llm_provider.py` | Provider abstraction (Anthropic / Groq) so the harness loop doesn't care which backend is running. |
| `harnessed_agent.py` | The harness loop — `harness_check()` gates every tool call before it can execute. |
| `demo_cli.py` | Run the harnessed agent interactively. |

## Session history

- **Session 1** (`session-1-fixed`): the harness loop, no tools yet — just the
  control boundary. The naive/unharnessed comparison used for that session's
  live demo moved to `c4-codebase` starting Session 2 prep; it was never meant
  to be reference code.
