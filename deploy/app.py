"""
Session 6: the HTTP entrypoint that makes `ordercare` deployable at all.

Sessions 1-5 only ever ran this agent through `demo_cli.py` — a local process
talking to stdin/stdout. Neither ECS (behind an ALB) nor Bedrock AgentCore
(via BedrockAgentCoreApp) can drive that; both need a real HTTP surface: a
health check an ALB/task can poll, and one endpoint that takes a ticket
message and returns a reply.

This file is that surface, and only that. It does not change anything about
`harnessed_agent.TicketSession` — the agent's own logic (classify -> retrieve
-> decide -> act via MCP-scoped tool calls) is untouched. That's deliberate:
Session 6's whole point is that the agent doesn't change, only what runs
around it does.

deploy/agentcore/app.py wraps this same TicketSession a second way, through
BedrockAgentCoreApp instead of FastAPI/uvicorn — see that file for the
"how little code changes between deploy targets" comparison (Act 4c / Aha 2
of S6/session-6-outline.md).

Vector store: RDS-backed (rds_retriever.py), not local Chroma — injected via
TicketSession's retriever= parameter so harnessed_agent.py's own logic never
changes. See rds_retriever.py and rds_seed.py.

One TicketSession per request, not one long-lived session per customer.
That's a deliberate simplification for this session's demo: it keeps the
service stateless at the HTTP layer (any task/instance can answer any
request, which is what makes ECS's multi-task scaling and AgentCore's
session isolation both trivially correct here) at the cost of not carrying
conversation memory across separate HTTP calls. Session 7 is where real
session/state handling for a deployed agent gets real treatment; this file
intentionally doesn't reach for it early.
"""

import os

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

import mock_data
from harnessed_agent import TicketSession
from llm_provider import get_provider
from rds_retriever import PolicyRetriever as RDSPolicyRetriever

app = FastAPI(title="ordercare", version="session-6")

PROVIDER_NAME = os.environ.get("ORDERCARE_PROVIDER", "fallback")

# Same reasoning as mcp_server.py's own reset() call: this process needs its
# own populated mock DB (for /health and the customer_id check below) — it
# doesn't share memory with the per-ticket MCP server subprocess, which
# resets independently.
mock_data.reset()


class TicketRequest(BaseModel):
    customer_id: str
    message: str


class TicketResponse(BaseModel):
    customer_id: str
    reply: str


@app.get("/health")
def health() -> dict:
    """Polled by the ALB's target group (ECS) as a liveness/readiness check.
    Deliberately cheap: no model call, no MCP subprocess spun up — just
    confirms the process is up and can see its own mock data store."""
    return {"status": "ok", "known_customers": len(mock_data.ACCOUNTS)}


@app.post("/ticket", response_model=TicketResponse)
def handle_ticket(req: TicketRequest) -> TicketResponse:
    """One request, one ticket turn. Spins up a scoped TicketSession (which
    itself launches a customer_id-scoped MCP server subprocess, per
    mcp_client.py), gets one reply, tears the session down. Real ticket
    ID/session-persistence handling is explicitly out of scope for this
    session's deploy demo — see the module docstring."""
    if req.customer_id not in mock_data.ACCOUNTS:
        raise HTTPException(status_code=404, detail=f"Unknown customer_id: {req.customer_id}")

    provider = get_provider(PROVIDER_NAME)
    session = TicketSession(req.customer_id, provider, PROVIDER_NAME, retriever=RDSPolicyRetriever())
    try:
        reply = session.handle_message(req.message)
    finally:
        session.close()

    return TicketResponse(customer_id=req.customer_id, reply=reply)
