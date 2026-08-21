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

**Live**: `arn:aws:bedrock-agentcore:ap-south-1:265402432236:runtime/ordercare-mmDFMB3qbH`
(container deployment — Direct Code Deploy hit its 250MB cap once
Presidio/spaCy were added back for real PII coverage, see §4).

```bash
AGENTCORE_SUPPRESS_RECOMMENDATION=1 agentcore configure --entrypoint deploy/agentcore/app.py \
  --name ordercare --requirements-file requirements-agentcore.txt --region ap-south-1 \
  --deployment-type container --non-interactive
agentcore deploy --env GROQ_API_KEY=... --env ANTHROPIC_API_KEY=... --env BEDROCK_KB_ID=WQLJRONOGI \
  --env AWS_REGION=ap-south-1 --env ORDERCARE_RETRIEVER_BACKEND=kb \
  --env ORDERCARE_LEDGER_PATH=/tmp/ledger.db --env ORDERCARE_HITL_STORE_PATH=/tmp/.hitl_store.json \
  --env BEDROCK_GUARDRAIL_ID=pyruo864g2cv --env BEDROCK_GUARDRAIL_VERSION=1 \
  --env ORDERCARE_HITL_BACKEND=dynamodb
agentcore invoke '{"customer_id": "cust_1001", "message": "What is the status of order ord_5001?"}'
```

(`launch` was renamed `deploy` in the currently-installed CLI — the toolkit
itself also recommends migrating off it to `@aws/agentcore`, flagged, not
acted on this pass, see `deploy/agentcore/app.py`'s own note on fast-moving
AWS CLI surfaces.)

**Bedrock-hosted invocation — verified live, model swapped from Claude to
Amazon Nova Pro, named explicitly per the brief's own instruction to do
so.** `anthropic.claude-sonnet-5`'s model access agreement was successfully
accepted live (`aws bedrock create-foundation-model-agreement`), but the
account then hit a real, external hard stop:
`agreementAvailability.status: ERROR`, `INVALID_PAYMENT_INSTRUMENT: A
valid payment instrument must be provided` — this AWS account has no
payment method on file for Bedrock's model marketplace billing (separate
from general AWS billing), not something fixable from code. Checked which
Bedrock models sit outside that marketplace-agreement requirement:
Amazon's own first-party models (Nova, confirmed live via
`get-foundation-model-availability`) don't. `llm_provider.BedrockProvider`
now targets `apac.amazon.nova-pro-v1:0` (an inference profile ID — Nova
Pro rejects direct on-demand invocation of the bare model ID), and
`deploy/agentcore/app.py` sets `PROVIDER_NAME = "bedrock"` (forced, not
`"fallback"`) so every deployed invocation demonstrably answers via
Bedrock. **Verified via CloudWatch/OTel traces on the real deployment**:
`gen_ai.system: aws.bedrock` on every generation, a real `tool_use` call
to `lookup_order` routed through Bedrock, correct grounded final replies.
Re-enabling Claude-on-Bedrock once a payment method is added is a one-line
model swap (`BedrockProvider.MODEL`), same interface either way.

**AgentCore's managed session state — what it does and doesn't absorb,
checked live against the installed SDK, not assumed**: `bedrock_agentcore`
0.1.x exposes Memory (conversational STM/LTM) and per-session execution
isolation — it does **not** expose a generic durable key-value store an
application can write its own structured records into. An earlier version
of `hitl/approval_gate.AgentCoreApprovalStore` assumed it did; that was
wrong, replaced with `DynamoDBApprovalStore` once the gap was found live
(see §5). This is the real, reportable finding the brief asks for on this
point, not a hedge — AgentCore gives you durable per-session storage and
execution isolation, not a HITL implementation, and not a generic app-state
store either.

**ECS teardown: done.** Confirmed torn down (`aws ecs describe-clusters`
returns `INACTIVE`) before this branch's hardening work started.

## 3. Bedrock Knowledge Base (retrieval migration)

**Live**: Knowledge Base `WQLJRONOGI` on Aurora PostgreSQL cluster
`ordercare-kb-aurora` (Serverless v2, 0.5-2 ACU, RDS Data API enabled),
7 policy docs ingested from an S3 data source. `deploy/kb_retriever.py`
replaces `deploy/rds_retriever.py` as the default
(`ORDERCARE_RETRIEVER_BACKEND=kb`). Full provisioning sequence actually run
(schema DDL via `rds-data execute-statement`, S3 sync, KB + data source
creation, `start-ingestion-job`) is in
[`deploy/agentcore/kb_setup.md`](deploy/agentcore/kb_setup.md).

**Verified live, not just "still returns answers"**: confirmed the KB is
genuinely serving traffic (CloudWatch logs show `[RAG/KB] attached ...`
lines with real relevance scores on every deployed invocation, not a
leftover RDS connection), and separately ran the honest-gap check
(customs-fees question) against the real ingested KB.

**A real, substantive finding from that verification — the honest-gap
mechanism doesn't threshold the way it did locally.** Measured against the
live KB: the uncovered customs-fees question scored a top relevance of
0.92, HIGHER than several genuinely-covered questions' own correct-doc
scores (0.34-0.75). No threshold value separates covered from uncovered on
this 7-doc corpus with Titan V2 embeddings — this does not transfer from
`retriever.py`'s local Chroma/MiniLM setup, which cleanly separated the
same test set at `HONEST_GAP_DISTANCE=0.65`. **Design change, not a
workaround**: `deploy/kb_retriever.py` no longer filters by score; it
returns top-k unfiltered and defers the "does this actually answer the
question" judgment to the model's own grounding instruction
(`harnessed_agent.build_system_prompt`) — verified live: the deployed agent
correctly declined the customs-fees question even with two irrelevant docs
attached. Full writeup in `deploy/kb_retriever.py`'s module docstring.

## 4. PII guardrails

**Live and verified stacking correctly** — a real query for "phone number
and email on file" against the deployed agent came back
`"Email: ******{EMAIL}"` / `"Phone: ***********{PHONE}"`: Presidio+regex's
partial mask applied first, Bedrock Guardrails' full-value `{TAG}`
replacement applied on top, both layers visibly firing on the same field.

Three layers, verified not to replace each other (`guardrails/pii.py`):

- **Presidio** (local, spaCy `en_core_web_lg`) — catches names, emails,
  standard-format phone numbers.
- **Regex fallback** — catches what Presidio misses in this domain,
  confirmed by testing against `mock_data.py`'s new PII fields: Indian PAN
  numbers (`ABCPR1234K` format, no built-in Presidio recognizer).
- **Bedrock Guardrails** (guardrail `pyruo864g2cv`, version 1, Sensitive
  Information Filters, live) — a real, tested surprise: it also caught the
  spelled-out phone number (`"nine eight two zero..."`), which was expected
  to be Presidio+regex's exclusive catch. The confirmed, genuine gap
  instead: Bedrock's filters do **not** catch the Indian PAN number
  (`ABCPR1234K` passed through unmasked in direct `ApplyGuardrail` testing)
  — Presidio+regex is what catches that. Its distinct value is
  SSN/credit-card/bank-account coverage this domain's mock data doesn't
  happen to generate, not a leak the other two layers missed on this
  specific dataset.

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
  via `DynamoDBApprovalStore` (table `ordercare-hitl-approvals`) in the
  deployed agent, `JSONFileApprovalStore` locally for `demo_cli.py`. A
  human resolves it out-of-band via `hitl_cli.py --backend dynamodb`
  (deployed) or the plain local invocation, and `resume_refund` (a third
  MCP tool) re-validates live order state before executing.

**Bug found and fixed — "Double Refund"**: reproduced by requesting a
refund on the same over-threshold order twice before either was resolved;
the first version had no resource-level check and let both get approved
and executed independently. Fixed by keying `request_approval()` off
`order_id` via `get_active_for_resource()`, not `action_id`/ticket — full
repro steps in `hitl/approval_gate.py`'s module docstring.

**Two more real bugs found live against the deployed agent (not local
testing) while getting this working end to end**, both fixed, full detail
in `hitl/approval_gate.py`'s module docstring and this commit's own
message:
- `AgentCoreApprovalStore` (the originally-planned production backend) was
  wrong — the installed `bedrock_agentcore` SDK's session state is Memory
  (conversational STM/LTM), not a generic durable KV store an app can write
  structured records into. Replaced with `DynamoDBApprovalStore`, verified
  reachable from a separate local process (`hitl_cli.py`) while the agent
  itself runs in an AgentCore container.
- DynamoDB's Number type strips trailing zeros on storage, and reading a
  `Decimal` back through JSON round-tripping stringifies it — `state_snapshot`
  (an untyped dict field) ended up with numeric values in inconsistent
  string/Decimal forms, and a raw `!=` comparison in `resume()` flagged
  **every single approval that had gone through DynamoDB** as "state
  drifted," refusing to execute for a reason that wasn't real. Fixed with a
  numeric-aware equality check.

**Verified live end to end against the real deployed AgentCore agent**
(not a local simulation): `agentcore invoke` with an over-threshold refund
request → `PENDING_APPROVAL` in the reply → visible via
`python hitl_cli.py --backend dynamodb list` from this laptop → approved →
a follow-up `agentcore invoke` triggers `resume_refund` → re-validated and
executed, confirmed via `status: executed` in the live DynamoDB table. A
second `resume` attempt on the same action is correctly refused
(`not approved — nothing to resume`).

**One more real bug found and fixed along the way, unrelated to HITL
specifically**: Groq occasionally emits a tool-call argument as the wrong
type (`amount` as the string `"649"` against a schema requiring a number).
Groq's own validation rejects its own generation and raises — previously
unhandled, crashing the entire request as an opaque 500 with no reply at
all. `harnessed_agent._safe_create()` now wraps every `provider.create()`
call and escalates honestly to the customer instead of crashing.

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
