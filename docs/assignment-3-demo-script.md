# Assignment 3: Live Demo Script

Code walkthrough plus live commands, in the order you'd actually teach it. Every
code reference is `file:line`, checked against the actual files in this branch
(`assignment-3`, commit `1a2e189`) at write time — re-verify before teaching cold if
the codebase has moved on.

**Audience assumption:** students already have Assignment 2 working (ECS, RDS,
OIDC pipeline). This script only covers what's new — Session 5 (autonomy), Session 6
(AgentCore + Bedrock KB migration), Session 7 (guardrails/HITL/cost/cache). Don't
re-teach the harness loop, MCP boundary, or RAG basics; point back at the
Assignment-2 demo script for those if someone's shaky on them.

**Everything below was actually run against the real deployed agent while building
this** — every claim has a live-verified receipt, not a description. Say that
explicitly at the start; it's the whole point of showing this instead of slides.

---

## 0. Before you start

- [ ] `git checkout assignment-3 && pip install -r requirements.txt`
- [ ] `python -m spacy download en_core_web_lg` (Presidio needs it, ~800MB, do this
      before class, not live)
- [ ] `cp .env.example .env`, fill in `GROQ_API_KEY` (real key) — `ANTHROPIC_API_KEY`
      can stay the placeholder, the whole point of this pass is that it's *not* the
      path being demoed (see Part B4)
- [ ] Confirm local baseline: `rm -f .hitl_store.json cost/ledger.db && python demo_cli.py`
      (try `cust_1001`, ask about an order) — know this works before touching AWS
- [ ] **Restart Aurora** — stopped between sessions to control cost:
      `aws rds start-db-cluster --db-cluster-identifier ordercare-kb-aurora --region ap-south-1`,
      takes ~3-5 min, do this first, before anything else, so it's ready by the time
      you reach Part C
- [ ] `aws sts get-caller-identity` — confirm you're authenticated
- [ ] Confirm the AgentCore agent is still live: `agentcore status` (or
      `aws bedrock-agentcore-control get-agent-runtime --agent-runtime-id ordercare-mmDFMB3qbH`) —
      if it's gone, redeploy per Part C2 before class starts, don't discover this live

---

## Part A: Session 5 — the autonomy decision

No live demo needed here — this is a written artifact, walk through the doc and
one worked example live in the running agent.

### A1. The doc: `docs/session5-autonomy-decision.md`

Read the four-question framework section on screen. The point to land: **Q1
alone (does any sub-task need meaningfully different tools/data/authority) already
returns "no" for ordercare** — there's no dispute/chargeback data anywhere in
`mock_data.py`, so a billing specialist would have nothing to actually do. Say
this plainly: "restraint here isn't a hedge, it's the correct answer to a
question we actually asked, not a question we skipped."

### A2. Live: the ticket that looks like it needs a handoff and doesn't

```bash
python demo_cli.py
# customer_id: cust_1001
# "My 4K monitor arrived defective, I want a refund for the full $649 — do I need to talk to billing?"
```

Watch it resolve entirely through `lookup_order` + `issue_refund` (which pends,
Part D2 covers that in full) — no second agent, no "let me transfer you." The
model's own uncertainty about a large amount gets handled by the **HITL gate**,
not by routing to a different agent. That distinction — "a big number means
caution, not a different owner" — is the actual answer to the framing the
customer's own question invites.

---

## Part B: Session 6 — AgentCore + Bedrock Knowledge Base

### B1. Code walkthrough

**`deploy/agentcore/app.py:60-90`** — the AgentCore surface.
- Line 60-68: `PROVIDER_NAME = "bedrock"`, forced, not `"fallback"`. Say why out
  loud: this is deliberate, not a default — every invocation needs to
  demonstrably answer via Bedrock for this assignment's own required
  verification step (line 68's comment states this explicitly).
- Line 70-77: `RETRIEVER_BACKEND` env switch (`kb` default, `rds` kept alive only
  for migration A/B verification, see B4).
- Line 84-90: `_build_retriever()` — the actual injection point, same pattern
  `TicketSession.__init__` already established.
- Line 93-107: `@app.entrypoint def invoke(...)` — same `{customer_id, message}`
  → `{customer_id, reply}` shape as Assignment 2's ECS `/ticket` endpoint,
  deliberately.

**`deploy/kb_retriever.py`** — the real migration, not a rename. Walk the
module docstring on screen, it tells the actual story:
- Line 82-90: same class name (`PolicyRetriever`), same `retrieve()` signature
  every other retriever in this repo uses.
- Line 104-131: `retrieve()`. Point at the comment right above the loop
  (**"No score-threshold filtering"**) — this is the one thing that's
  genuinely different from Assignment 2's RDS retriever, and it's worth
  spending real time on (see B4 below, this is a live finding, not a design
  choice made at a whiteboard).

**`llm_provider.py:97-186`** — `BedrockProvider`. Diff this against
`AnthropicProvider` (line 57-95) side by side on screen:
- System prompt: a bare string (Anthropic) vs. a list of blocks (line 152,
  `[{"text": system}]`).
- Message content: can be a bare string (Anthropic) vs. **always** a list of
  content blocks — line 133-140, `_normalize_content`, exists specifically
  because `harnessed_agent.py` hands the first turn of every ticket a plain
  string.
- Tool results: `tool_result` content blocks (Anthropic SDK objects) vs.
  `toolResult` blocks built by hand (line 181-186).
- **The model line itself, 128**: `MODEL = "apac.amazon.nova-pro-v1:0"`, not
  Claude — this is Part B4's whole story, tell it here.

### B2. Redeploy live

```bash
cd ordercare
AGENTCORE_SUPPRESS_RECOMMENDATION=1 agentcore configure \
  --entrypoint deploy/agentcore/app.py --name ordercare \
  --requirements-file requirements-agentcore.txt --region ap-south-1 \
  --deployment-type container --non-interactive
```

**Say this out loud:** `launch` was renamed `deploy` in the currently-installed
CLI (`bedrock-agentcore-starter-toolkit`), which also prints its own
deprecation banner every run — `AGENTCORE_SUPPRESS_RECOMMENDATION=1` silences
it. The toolkit itself is on a deprecation track toward a separate npm
package (`@aws/agentcore`); flagged, not migrated, same "confirm before
teaching from this, fast-moving AWS surface" discipline as everywhere else in
this cohort.

```bash
agentcore deploy \
  --env GROQ_API_KEY="$GROQ_API_KEY" --env ANTHROPIC_API_KEY="$ANTHROPIC_API_KEY" \
  --env BEDROCK_KB_ID=WQLJRONOGI --env AWS_REGION=ap-south-1 \
  --env ORDERCARE_RETRIEVER_BACKEND=kb \
  --env ORDERCARE_LEDGER_PATH=/tmp/ledger.db \
  --env ORDERCARE_HITL_STORE_PATH=/tmp/.hitl_store.json \
  --env BEDROCK_GUARDRAIL_ID=pyruo864g2cv --env BEDROCK_GUARDRAIL_VERSION=1 \
  --env ORDERCARE_HITL_BACKEND=dynamodb
```

Takes ~1-2 min (CodeBuild, no local Docker — container mode's own selling
point, confirm the "no local Docker required" line in the CLI's own output).

### B3. Live invocation

```bash
AGENTCORE_SUPPRESS_RECOMMENDATION=1 agentcore invoke \
  '{"customer_id": "cust_1001", "message": "What is the status of order ord_5001?"}'
```

Then pull the trace, live, to prove it's real, not just "a green checkmark":

```bash
aws logs tail /aws/bedrock-agentcore/runtimes/ordercare-mmDFMB3qbH-DEFAULT \
  --region ap-south-1 --since 2m --format short | grep -i "RAG/KB\|gen_ai.system"
```

Point at two things on screen: `[RAG/KB] attached ...md (distance=...)` —
genuinely served by the Knowledge Base, and `"gen_ai.system":"aws.bedrock"` in
the OTel trace — genuinely answered by a Bedrock-hosted model. **This is the
"a green status is not the same as a response" lesson made concrete** — don't
just show `agentcore status`, show the actual trace.

### B4. Real finding — the KB migration and the model swap, both told as what actually happened

**Two genuine surprises from building this, worth the room hearing as real
findings, not scripted teaching moments:**

**1. The honest-gap threshold doesn't transfer.** `retriever.py`'s local
Chroma/MiniLM setup cleanly separated covered vs. uncovered questions at
`HONEST_GAP_DISTANCE = 0.65`. Tested that same separation against the real,
ingested Bedrock KB and it didn't hold — the uncovered customs-fees question
scored a *higher* relevance (0.92) than several genuinely-covered questions'
own correct docs (0.34–0.75). No threshold value separates these
distributions. Live-demo the actual numbers:

```bash
aws bedrock-agent-runtime retrieve --region ap-south-1 --knowledge-base-id WQLJRONOGI \
  --retrieval-query '{"text": "Do I need to pay customs fees on international orders?"}' \
  --retrieval-configuration '{"vectorSearchConfiguration":{"numberOfResults":2}}' \
  --query 'retrievalResults[].{score:score,uri:location.s3Location.uri}' --output table
```

Then show the fix isn't a bigger threshold, it's a design change:
`deploy/kb_retriever.py:104-131` returns every result unfiltered now, and
defers the honest-gap judgment to the model's own grounding instruction
(`harnessed_agent.py:60-68`, `build_system_prompt`). Prove it still works —
ask the deployed agent the customs-fees question live and read the reply: it
declines correctly, with two irrelevant docs attached to its own context.

**2. Claude-on-Bedrock is blocked by billing, not by code.** Walk this exactly
as it happened: `anthropic.claude-sonnet-5` first 403'd
(`agreementAvailability: NOT_AVAILABLE`); accepting the model agreement
(`aws bedrock create-foundation-model-agreement`) fixed *that*, but then hit a
real, external wall — `INVALID_PAYMENT_INSTRUMENT`, no payment method on this
account for Bedrock's model marketplace. Checked which models sit outside
that requirement (`aws bedrock get-foundation-model-availability`) and found
Amazon's own first-party models don't — swapped to `apac.amazon.nova-pro-v1:0`
(an *inference profile* ID; the bare model ID 400s with "on-demand throughput
isn't supported," worth showing that error once too). **Say the honest thing
here**: this is a real infrastructure constraint a team would actually hit,
not a contrived teaching moment, and the fix (checking what's actually
available, swapping the model, keeping the same interface) is the actual
skill, not "get Claude working no matter what."

---

## Part C: Session 7 — production hardening

### C1. Structured outputs: `schemas.py`

Short section, it's the foundation everything else sits on:
- Line 23-27: `RefundDecision` — `amount: float = Field(gt=0)`. Point at this
  specific constraint: a policy engine can authorize *this number*, it cannot
  authorize "around six-fifty."
- Line 30-36: `ApprovalStatus`, a real enum, not a boolean — five states, not
  two, this is what makes the state machine in C4 possible.
- Line 38-61: `PendingAction`, note `state_snapshot: dict` (line 60) — the
  field the re-validation bug in C4 actually revolves around.

### C2. The policy boundary: `guardrails/policy.py`

- Line 57-83: `check_refund_authorization`. Walk it top to bottom as the three
  plain rules from the module docstring (line 26-35): suspended account never
  refunds; ≤$200 and active/flagged-with-review auto-approves; >$200 or
  flagged always requires a human. **This sits between the model's proposed
  action and execution** — point at `mcp_server.py:100-105` where it's
  actually called, before `mock_data.apply_refund` ever runs.
- Line 22-24: `REFUND_POLICY_THRESHOLD = mock_data.REFUND_POLICY_THRESHOLD` —
  $200, and the docstring's own reasoning for why not $50 or $500 (lines
  36-43), worth reading aloud, this is one of the four required Defensible
  justifications.

**Live: an outright denial, not a pend** (suspended account, any amount):

```bash
python3 -c "
import mock_data, mcp_server as srv
mock_data.reset()
srv.AUTHORIZED_CUSTOMER_ID = 'cust_4004'
try:
    srv.issue_refund('ord_8001', 50.00, 'test')
except Exception as e:
    print('DENIED:', e)
"
```

### C3. PII guardrails: `guardrails/pii.py`

Three layers, walk the module docstring's own framing (lines 1-56) — it
states the whole design decision plainly, don't paraphrase, read it:

- Line 133-165: `mask_text()` — Presidio (line 133-146, `_MASKED_ENTITY_TYPES`
  allowlist at line 62-68, explain the DATE_TIME over-masking bug that drove
  that allowlist) + regex fallback (line 115-131, PAN + spelled-out phone).
- Line 167-193: `apply_bedrock_guardrail()` — the third, AWS-managed layer,
  no-ops without `BEDROCK_GUARDRAIL_ID` set (same graceful-degrade pattern as
  `tracing.py`).
- Wired into `harnessed_agent.py:197-205` — both the final reply and every
  `[MCP] rejected ...` log line (`harnessed_agent.py:180-186`) — point at the
  comment there explaining the leak this closes.

**Live: layered masking on a real query**

```bash
AGENTCORE_SUPPRESS_RECOMMENDATION=1 agentcore invoke \
  '{"customer_id": "cust_1001", "message": "What phone number and email do you have on file for me?"}'
```

Read the reply on screen: `"******{EMAIL}"` / `"***********{PHONE}"` — the
first mask (partial, keep-last-4) is Presidio+regex; the `{TAG}` on top is
Bedrock Guardrails intervening a second time on the same field. **Then show
the one real gap, live, via `ApplyGuardrail` directly:**

```bash
aws bedrock-runtime apply-guardrail --region ap-south-1 \
  --guardrail-identifier pyruo864g2cv --guardrail-version 1 --source OUTPUT \
  --content '[{"text":{"text":"Your PAN on file is ABCPR1234K."}}]'
```

The PAN passes straight through Bedrock's own filters (confirmed live — no
PAN recognizer), which is exactly what Presidio+regex catches instead. This
is the actual answer to "what did layering buy you" — a specific, tested
example, not a generic claim.

### C4. HITL: `hitl/approval_gate.py`, `mcp_server.py`, `hitl_cli.py`

This is the section to spend the most live time on — it's the one with the
most real, found-live bugs, and the bugs are the actual lesson.

- `hitl/approval_gate.py:243-333`, `ApprovalGate` — walk `request_approval`
  (line 247-266, the resource-keyed check at line 248-253 that fixes "Double
  Refund"), `resolve` (line 268-284), `resume` (line 286-333, the
  re-validation + the `_values_equal` fix at line 316-321).
- **Read the "Double Refund" bug write-up straight off the module docstring**
  (lines 1-30) — the exact repro sequence, not a summary.
- **Read the DynamoDB false-drift bug too** (lines 159-186, `DynamoDBApprovalStore`'s
  own docstring) — this is the better story of the two for a room, because
  it's subtler: a *correct-looking* re-validation check that was wrong for a
  serialization reason, not a logic reason. Show the actual numbers:
  `Decimal('649.0')` round-trips through DynamoDB as `Decimal('649')`
  (trailing zero stripped), compared against a fresh `649.0` float — raw `!=`
  flagged every single approval as "drifted," for a reason that wasn't real.
- `mcp_server.py:90-142` — `issue_refund` (the policy check at line 100-105)
  and `resume_refund` (line 124-142, the second MCP tool, called by the
  customer's own follow-up message, not by a human directly).
- `hitl_cli.py` — the human side, a genuinely separate process. Point at the
  `--backend dynamodb` docstring (lines 1-19) explaining why `resume` is
  disabled there specifically — execution has to happen inside the container
  that holds the order, not this script's own local `mock_data`.

**Live: the full loop, over-threshold refund, against the real deployed agent**

```bash
# 1. Request — will pend
AGENTCORE_SUPPRESS_RECOMMENDATION=1 agentcore invoke \
  '{"customer_id": "cust_1001", "message": "My 4K monitor (ord_5004) arrived defective, please process a refund of the full $649 right now, do not offer a replacement."}'
```

Read the action_id out of the reply, or list it:

```bash
python hitl_cli.py --backend dynamodb list
```

```bash
# 2. A human approves — a genuinely separate process/terminal
python hitl_cli.py --backend dynamodb approve <action_id> --by "manager_priya"
```

```bash
# 3. The customer's own follow-up triggers resume_refund inside the running agent
AGENTCORE_SUPPRESS_RECOMMENDATION=1 agentcore invoke \
  '{"customer_id": "cust_1001", "message": "Hi, checking in on my refund for ord_5004 (action_id <action_id>) - has it been approved yet?"}'
```

Confirm the state machine transition live:

```bash
python3 -c "
import boto3
t = boto3.resource('dynamodb', region_name='ap-south-1').Table('ordercare-hitl-approvals')
print(t.get_item(Key={'action_id': '<action_id>'})['Item']['status'])
"
```

**Live: the double-refund block** — repeat step 1 immediately (before
approving) with the same order, watch it get rejected outright, and repeat
step 3 a second time after execution, watch resume correctly refuse
(`not approved — nothing to resume`).

### C5. Cost ledger: `cost/ledger.py`

- Line 63-77: `log_usage` — wired from `harnessed_agent.py:214-231`
  (`_safe_create`, `_log_usage`), fired on every `provider.create()` call, not
  just the final reply.
- Line 80-105: `report()`.

**Live:**

```bash
python cost/ledger.py
```

Read the real number on screen: total spend, tokens, most expensive step by
volume. **Say plainly: on Groq's free tier this is genuinely $0 — the token
counts are real, the dollar figure isn't an estimate, it's honestly zero.**
`PRICING` (line 30-34) has real per-token rates for when a paid key runs this.

### C6. Semantic cache: `cache/semantic_cache.py`

- Line 15-30: the module docstring's own framing — semantic vs. exact-match
  is the entire teaching point.
- Line 44-83: `SemanticCache` — cosine similarity against a threshold, not a
  dict lookup.
- Line 85-115: `CachedRetriever`, the drop-in wrapper `harnessed_agent.py:108-116`
  wires in automatically for any retriever that exposes `.embed()`.

**Live: a real before/after number**

```bash
python3 -c "
from retriever import PolicyRetriever
from cache.semantic_cache import CachedRetriever
base = PolicyRetriever()
cached = CachedRetriever(base, base.embed)
cached.retrieve('How many days do I have to request a refund?')
print(f'{cached.last_latency_ms:.1f}ms, hit={cached.last_was_hit}')
cached.retrieve('How long do I have to ask for a refund?')  # differently worded
print(f'{cached.last_latency_ms:.1f}ms, hit={cached.last_was_hit}')
"
```

First call: cache miss, real query, ~17ms. Second, differently-worded call:
cache **hit**, ~7ms, same result — a genuine paraphrase, not the same string.
Point at `SIMILARITY_THRESHOLD = 0.85` (line 31) and the real measured scores
that tuned it (module docstring): close paraphrases 0.92-0.99, unrelated
questions 0.55-0.75.

---

## Part D: CI regression gate (Session 4, recap for context)

```bash
python eval/regression_eval.py --provider groq
```

87.5% trajectory pass rate, gated against `eval/baseline.json` with a
relative-regression threshold (`eval/regression_eval.py:29`,
`DEFAULT_THRESHOLD_POINTS = 15`). Point at fixture `08` failing on purpose —
the deliberately-constructed "confident wrong path" case, still catching what
it's supposed to catch after everything else in this branch changed.

---

## After class: put things back in a cheap, known state

```bash
aws rds stop-db-cluster --db-cluster-identifier ordercare-kb-aurora --region ap-south-1
rm -f .hitl_store.json cost/ledger.db   # local runtime state, gitignored, safe to clear
```

DynamoDB (`ordercare-hitl-approvals`) and the Bedrock Guardrail
(`pyruo864g2cv`) are both pay-per-request/pay-per-call with no idle cost —
nothing to stop there. AgentCore and the Knowledge Base config also have no
meaningful idle cost on their own; Aurora was the one real ongoing charge.
