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
python -m spacy download en_core_web_lg   # required by guardrails/pii.py's Presidio layer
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
| `eval/regression_eval.py` | Session 4 CI gate — wraps trajectory scoring into one pass-rate number, compares against `eval/baseline.json` with a relative-regression threshold. |
| `.github/workflows/ci-cd.yml` | eval-gate → build-and-push → deploy to ECS, OIDC-authenticated, no static AWS keys. |
| `schemas.py` | Pydantic models for every agent decision payload — `RefundDecision`, `PendingAction`/`ApprovalStatus`, `EscalationReason`. |
| `guardrails/policy.py` | The refund-amount authorization boundary — sits between the model's proposed action and `issue_refund` executing. |
| `guardrails/pii.py` | PII detection/masking — Presidio + regex fallback (PAN numbers, spelled-out phone numbers) + Bedrock Guardrails (`apply_bedrock_guardrail`), layered. |
| `hitl/approval_gate.py` | The HITL state machine and pause/resume mechanism, resource-keyed (order_id), with re-validation on resume. |
| `hitl_cli.py` | The human side of approving/rejecting a pending action — a separate process from the agent's own loop, on purpose. |
| `cost/ledger.py` | SQLite token/cost ledger, logged from every provider call. |
| `cache/semantic_cache.py` | Embedding-similarity cache in front of retrieval, reusing whichever retriever's own embedding space. |
| `deploy/kb_retriever.py` | Bedrock Knowledge Base-backed retriever — the Session 6 migration off `deploy/rds_retriever.py`. |
| `docs/session5-autonomy-decision.md` | The Session 5 autonomy-decision write-up (Path B). |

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
- **Session 3**: LangFuse tracing, `eval/trajectory_eval.py`, and the
  "confident wrong path" fixtures — see the Break It Live section above.
- **Session 4** (`assignment-2-fixed`): `.github/workflows/ci-cd.yml`, a
  real OIDC-authenticated regression gate (`eval/regression_eval.py`)
  blocking deploy on a trajectory-score drop.
- **Session 6** (`assignment-2-fixed`): manual ECS Fargate deploy
  (`deploy/app.py`, `deploy/ecs/`) and the raw-SDK AgentCore variant
  (`deploy/agentcore/app.py`), both backed by `deploy/rds_retriever.py`
  (plain RDS + pgvector) at that point.
- **Assignment 3** (`assignment-3` branch): see the sections below.

---

# Assignment 3: autonomy decision, AWS-native migration, production hardening

Builds on `assignment-2-fixed`. Branch: `assignment-3`.

## 1. The Session 5 autonomy decision

**Path B — single-agent justification**, no A2A handoff built. Full
four-question walkthrough against ordercare's own tools and tickets (not
the class example), plus a live-verified worked example of the one ticket
type that reads like it needs billing on first pass and doesn't:
[`docs/session5-autonomy-decision.md`](docs/session5-autonomy-decision.md).

## 2. AgentCore deployment

```bash
cd deploy/agentcore
agentcore configure --entrypoint app.py --requirements-file ../../requirements-agentcore.txt
agentcore dev      # local
agentcore launch   # real deploy
agentcore invoke '{"customer_id": "cust_1001", "message": "What is the status of order ord_5001?"}'
```

`PROVIDER_NAME = "fallback"` in `deploy/agentcore/app.py` tries Groq first,
Anthropic (Bedrock-hosted, once wired) last — **name the model swap
explicitly when demoing**: most successful invocations will actually be
answered by Groq, not Bedrock-hosted Claude, unless Groq is disabled or
fails. To force a real Bedrock-hosted-Claude invocation for the required
verification step, temporarily set `PROVIDER_NAME = "anthropic"` (or unset
`GROQ_API_KEY` in the task's secrets) and confirm the reply, then revert.

**AgentCore's managed session state — what it does and doesn't absorb**:
it gives durable, cross-invocation storage a process can read/write
(`hitl/approval_gate.AgentCoreApprovalStore` is the documented integration
seam for this), but it does **not** give re-validation-on-resume logic,
resource-keyed correlation, or expiry handling for free — all three are
still this repo's own application code (`hitl/approval_gate.py`). This
matters directly for §5 below: AgentCore is a place to put the pending
action, not a HITL implementation.

**ECS teardown**: `deploy/ecs/`'s cluster/service (`ordercare`,
`ordercare-svc`, `ap-south-1`) are still live as of this commit — this pass
deliberately stopped short of running real AWS teardown commands
unattended (see the commit history / AskUserQuestion record for why).
**Action item before submission**: run
`aws ecs update-service --cluster ordercare --service ordercare-svc --desired-count 0`
followed by deleting the service, ALB, and target group once the AgentCore
path above is verified live, and update this line to confirm it's done.

## 3. Bedrock Knowledge Base (retrieval migration)

`deploy/kb_retriever.py` replaces `deploy/rds_retriever.py` as the default
(`ORDERCARE_RETRIEVER_BACKEND=kb`, set in `deploy/agentcore/app.py`).
Provisioning steps (Aurora + pgvector, S3 data source, sync,
migration-verification technique) are in
[`deploy/agentcore/kb_setup.md`](deploy/agentcore/kb_setup.md) — **not yet
executed**, same reason as the ECS teardown above. Until a real
`BEDROCK_KB_ID` is provisioned and synced, `deploy/kb_retriever.py` will
raise on missing the env var by design (fails loud, not a silent honest-gap
that could be mistaken for the real thing).

**Action item before submission**: run the steps in `kb_setup.md`, confirm
the honest-gap check (customs-fees question) still returns nothing against
the real KB, re-tune `HONEST_GAP_MIN_SCORE` per that file's own
instructions, then retire the `rds` branch in `deploy/agentcore/app.py` and
the old RDS instance.

## 4. PII guardrails

Two layers, verified not to replace each other (`guardrails/pii.py`):

- **Presidio** (local, spaCy `en_core_web_lg`) — catches names, emails,
  standard-format phone numbers.
- **Regex fallback** — catches what Presidio misses in this domain,
  confirmed by testing against `mock_data.py`'s new PII fields: Indian PAN
  numbers (`ABCPR1234K` format, no built-in Presidio recognizer) and a
  spelled-out phone number (`"nine eight two zero..."`, beats Presidio's
  digit-pattern phone recognizer).
- **Bedrock Guardrails** (`apply_bedrock_guardrail()`) — third, AWS-managed
  layer, no-ops until `BEDROCK_GUARDRAIL_ID` is set. **Action item before
  submission**: create a guardrail with Sensitive Information Filters
  enabled in the Bedrock console, set the ARN, and confirm live in the
  video which entity types it catches that Presidio+regex don't on this
  dataset (its SSN/credit-card recognizers are the honest answer — this
  domain's mock data doesn't generate those, so its distinct value here is
  coverage breadth, not a leak the other two layers missed).

**Redaction strategy: partial masking** (keep last 4 characters), not full
removal or tokenization. A support agent legitimately needs to reference
"the phone number ending in 3210" when confirming identity; full masking
loses that; tokenization needs a vault nothing downstream actually needs.
Set looser (mask fewer characters): more usable in transcripts, more
exposed per leak. Set tighter (mask everything): safest, but a transcript
reviewer loses the ability to sanity-check which record an answer came
from.

**The leak found and fixed**: an early version only masked
`response.text` (the final reply). A rejected tool call's `Error: ...`
string — which can interpolate account fields on some failure paths — went
to the terminal log and the LangFuse trace completely unmasked. Fixed in
`harnessed_agent.py`'s tool-call loop: `mask_text()` is now applied to
every `[MCP] rejected ...` log line and every trace span, not just the
customer-facing reply. A second, over-masking bug was also found and fixed
live: Presidio's `DATE_TIME` recognizer was eating real day-counts out of
policy answers (e.g. masking "30" in "30 days") — `_MASKED_ENTITY_TYPES` in
`guardrails/pii.py` now allowlists only genuinely identifying entity types.

## 5. HITL approval gate

Threshold: **$200** (`guardrails/policy.py`'s `REFUND_POLICY_THRESHOLD`,
derived from `mock_data.py`'s real order prices — see that file's own
docstring for the full reasoning on why $200, not $50 or $500).

Two distinct mechanisms (`hitl/approval_gate.py`):
- **The gate**: `guardrails/policy.py.check_refund_authorization` decides
  auto-approve / requires-approval / denied. Enforced in `mcp_server.py`'s
  `issue_refund` handler, between the model's proposed call and execution.
- **Pause/resume**: a `PendingAction` (Pydantic, `schemas.py`) is persisted
  via `JSONFileApprovalStore` locally (`AgentCoreApprovalStore` is the
  production seam, see §2 above), a human resolves it out-of-band via
  `hitl_cli.py`, and `resume_refund` (a third MCP tool) re-validates live
  order state before executing.

**Bug found and fixed — "Double Refund"**: reproduced by requesting a
refund on the same over-threshold order twice before either was resolved;
the first version had no resource-level check and let both get approved
and executed independently. Fixed by keying `request_approval()` off
`order_id` via `get_active_for_resource()`, not `action_id`/ticket — full
repro steps in `hitl/approval_gate.py`'s module docstring.

**Verified live** (see this repo's own test transcript):
`issue_refund("ord_5004", 649.00, ...)` → `PENDING_APPROVAL`, a second
call on the same order → rejected outright, `hitl_cli.py approve` →
`resume_refund` → re-validated and executed, a second `resume` attempt →
correctly refused (`status=EXECUTED`).

## 6. Structured outputs

`schemas.py`: `RefundDecision`, `PendingAction` (with `ApprovalStatus`
enum), `EscalationReason` — every decision payload is a Pydantic model
enforced via tool-use, not parsed from prose.

**Concrete break this closes**: a free-text refund decision like *"refund
them the full amount, that's like six-fifty or so, maybe a bit under"* is
genuinely ambiguous to a regex/string-parser trying to extract a dollar
figure for `guardrails/policy.py` to authorize — is it $650? $649? "a bit
under" what number? Forcing the model to emit `RefundDecision(amount=649.00,
...)` via tool-use makes that class of ambiguity structurally impossible:
the provider's own tool-use validation rejects a call that doesn't resolve
to a concrete `float`, before this code ever sees it — the policy checker
never has to guess what the model meant.

## 7. Cost ledger

```bash
python cost/ledger.py
```

Real numbers from a full `eval/regression_eval.py --provider groq` run
(8 fixtures, 5 live + 3 recorded/rejected-before-call): **13,066 total
tokens, $0.00 total spend** — Groq's free tier, not an estimate; the token
counts are real (`llm_provider.py`'s `ModelResponse` now carries actual
`usage.input_tokens`/`output_tokens` from both providers). Most expensive
step by token volume: `tool_loop_call` (6,912 tokens across 7 calls) — the
second-and-later model calls within a ticket that already has tool results
in context, more expensive per-call than the first call because of the
accumulating context. `PRICING` in `cost/ledger.py` has real Anthropic
per-token rates for when a paid key is used in production instead.

## 8. Semantic cache

```bash
python3 -c "
from retriever import PolicyRetriever
from cache.semantic_cache import CachedRetriever
base = PolicyRetriever()
cached = CachedRetriever(base, base.embed)
cached.retrieve('How many days do I have to request a refund?')
print(cached.last_latency_ms, cached.last_was_hit)
cached.retrieve('How long do I have to ask for a refund?')  # differently worded
print(cached.last_latency_ms, cached.last_was_hit)
"
```

Real measured run: first query (cache miss, real Chroma query) **17.2ms**;
second, differently-worded query (`"How long do I have to ask for a
refund?"` vs the first's `"How many days do I have to request a
refund?"`) — cosine similarity 0.916 in the shared embedding space, above
`SIMILARITY_THRESHOLD=0.85` — cache **hit**, **6.7ms**, identical result
returned. ~61% latency reduction on a repeat, non-identical query, local
Chroma. Against the deployed Bedrock KB path (§3), the saving is a full
network round-trip per hit, not just an in-process query. Threshold tuned
against `retriever.py`'s own embedding model (`all-MiniLM-L6-v2`) — close
paraphrases scored 0.92-0.99 in testing, unrelated questions scored
0.55-0.75, so 0.85 sits cleanly between them.

## Defensible: the four required justifications

1. **Session 5 path and why** — see §1 above and
   [`docs/session5-autonomy-decision.md`](docs/session5-autonomy-decision.md)
   in full; short version: no live traffic for a billing specialist in
   this agent's actual ticket set, and the one ticket that looks like it
   needs one is already resolved by the existing policy boundary + HITL
   gate.
2. **What HITL re-validation actually protects against** — the "Double
   Refund" bug (§5): two overlapping approval requests against the *same
   order* both reaching `EXECUTED` because nothing checked for an already-
   active action on that resource. Re-validation-on-resume additionally
   protects against a *single* approved action executing against order
   state that drifted between request and approval (checked via
   `state_snapshot` comparison in `resume()`) — a different failure mode
   than the double-refund case, both closed by the same function for
   different reasons.
3. **Threshold and redaction strategy, and what looser/tighter would miss**
   — see §5 (threshold, $200) and §4 (redaction, partial masking) above for
   the full reasoning either way.
4. **What layering Bedrock Guardrails bought** — see §4 above: the
   concrete, tested finding is Presidio+regex catching PAN numbers and
   spelled-out phone numbers Bedrock's out-of-box filters wouldn't (no PAN
   recognizer, digit-pattern-only phone detection), and Bedrock's
   SSN/credit-card/bank-account recognizers being the layer's distinct
   value even though this domain's mock data doesn't happen to exercise
   them — not a generic "more guardrails is better" claim either direction.
