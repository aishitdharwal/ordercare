# Session 6 — Bedrock AgentCore Deploy Path

Manual steps against real AWS/Bedrock — not automated by Claude this pass. Cross-
reference `S6/aws-prep-runbook.md` §4 and §1 (Bedrock model access has real approval
lead time — request that first, independent of everything else here).

## What's already built (this repo)

- `deploy/agentcore/app.py` — `harnessed_agent.TicketSession` wrapped in
  `BedrockAgentCoreApp`. Deliberately structured to diff cleanly against
  `deploy/app.py` (the ECS/FastAPI path) for Act 4c's live comparison.

## Steps, in order

0. **RDS, same as the ECS path:** provision the shared RDS PostgreSQL instance and run
   `deploy/rds_seed.py` against it once, if not already done for the ECS deploy — see
   `S6/aws-prep-runbook.md` §3. One instance, seeded once, read by all three deployed
   variants (this one, and the LangGraph/CrewAI variants in `c4-codebase/`). Skipping
   this doesn't crash the deploy; every retrieval just silently returns an honest gap
   instead of real policy context, which is worse than a crash because nothing signals
   that seeding was missed.
1. **Confirm Bedrock model access is approved** (see the runbook) — nothing below
   works until it is.
2. **Confirm current `bedrock-agentcore` package and `agentcore` CLI behavior** against
   AWS docs — this file's assumptions (the `BedrockAgentCoreApp` class,
   `@app.entrypoint` decorator, `app.run()`) come from this pass's research, not a
   verified local install.
3. `pip install -r requirements.txt -r deploy/requirements-deploy.txt` (installs
   `bedrock-agentcore` alongside the agent's normal deps).
4. `agentcore configure` — scaffolds/points AgentCore at `deploy/agentcore/app.py`.
5. `agentcore dev` — local invocation endpoint. Test a real ticket
   (`{"customer_id": "cust_1001", "message": "..."}`) against it before touching real
   infrastructure — see `S6/invocation-scripts/`.
6. `agentcore launch` — the real deploy, on real AWS infrastructure. **Must include
   all three required env vars, every time**, or the runtime's environment is
   silently reset and the deploy crashes on first real invocation:
   ```bash
   agentcore launch --env BEDROCK_KB_ID=WQLJRONOGI --env ORDERCARE_LEDGER_PATH=/tmp/ledger.db --env ORDERCARE_HITL_BACKEND=dynamodb
   ```
   None of these are recorded in `.bedrock_agentcore.yaml` or any `.env` file —
   found live during a Session 8 dry run: a plain `agentcore launch` wiped all
   three, producing three consecutive real bugs across two separate launches:
   `KeyError: BEDROCK_KB_ID` in `kb_retriever.py`; `sqlite3.OperationalError:
   unable to open database file` in `cost/ledger.py` (its own docstring already
   documents the `/tmp`-only-writable constraint this works around); and, worst,
   `issue_refund` silently failing with `PermissionError: /app/.hitl_store.json`
   while the agent's reply to the customer confidently claimed the refund was
   queued for approval — a real hallucinated-success case on the one irreversible
   action this whole system takes. Without `ORDERCARE_HITL_BACKEND=dynamodb`, the
   server falls back to a local JSON store that "provably can't work" inside the
   container per `mcp_server.py`'s own comment (no external process, e.g.
   `hitl_cli.py`, can reach it — not even `/tmp`, since a human approving it runs
   in a completely separate process). `BEDROCK_KB_ID` is the KB created per
   `kb_setup.md`; run `aws bedrock-agent list-knowledge-bases` if the ID's been lost.
7. **Invoke it live** once up, confirm the response actually comes from Bedrock-hosted
   Claude, not a stub — check the model ID in the response/logs if AgentCore surfaces
   it, don't just trust that a reply came back.

## Note on state, matching deploy/app.py's own docstring

Same simplification as the ECS path: one `TicketSession` per invocation, no cross-
request memory. AgentCore's Memory/session-support feature could carry that across
calls, but wiring it up is deliberately out of scope for this session — Session 7 is
where real state/session handling gets taught, and `c4-codebase/session6_langgraph/`
is where the LangGraph variant's checkpointer previews what that would look like for a
framework that already has state-holding built in.

## Teardown (same day)

Confirm via `agentcore` CLI or the console that the runtime is fully torn down, not
merely idle — an idle-but-provisioned AgentCore runtime is exactly the always-on cost
the cohort's ₹1,000 discipline exists to prevent.
