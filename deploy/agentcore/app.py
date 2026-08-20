"""
Session 6: the same `ordercare` agent as deploy/app.py, wrapped for Bedrock
AgentCore instead of FastAPI/uvicorn.

This file is the whole point of Act 4c / Aha 2 in S6/session-6-outline.md:
diff this against deploy/app.py and count how little actually changed.
Same imports (mock_data, TicketSession, get_provider), same per-request
TicketSession lifecycle, same "one request, one ticket turn, no cross-
request memory" simplification and the same reasoning for it. The only
real difference is which framework owns the HTTP server, request routing,
and deploy mechanics — BedrockAgentCoreApp here, FastAPI+uvicorn+ECS there.

Confirm the current bedrock-agentcore API surface before relying on this —
flagged repeatedly in S6/session-6-outline.md and S6/research-cloud-agentic-
services.md as a fast-moving package; the shape below (BedrockAgentCoreApp,
@app.entrypoint, app.run()) matches AWS's own docs and sample repos as of
this pass's research, not hand-verified against a real install.

Vector store: RDS-backed (rds_retriever.py), not local Chroma — see that
file's own docstring and rds_seed.py. Injected via TicketSession's
retriever= parameter so harnessed_agent.py itself never changes; same
pattern deploy/app.py uses.

Provider: "fallback" (llm_provider.FallbackProvider), Groq first then
Anthropic last, per direct instruction to prioritize Groq across all
three Session 6 variants. **Real tension worth naming to the room, not
glossed over:** this means most successful invocations here will actually
be answered by Groq, not by Bedrock-hosted Claude — the opposite of what
the "confirm the response came from Bedrock-hosted Claude" verification
step (S6/session-6-live-demo.md, Part B3) originally checked for. AgentCore
is still what's running the container; the model behind the reply is a
separate question now. Worth stating both facts plainly during the live
invocation rather than letting the room assume "on AgentCore" implies
"answered by Claude."
"""

import sys
from pathlib import Path

# `agentcore dev`/`agentcore deploy` (Direct Code Deploy) put source_path
# (ordercare/, per .bedrock_agentcore.yaml) on sys.path, not this file's own
# directory or its siblings. mock_data.py/harnessed_agent.py/llm_provider.py
# resolve fine because they live at that root; rds_retriever.py doesn't, it
# lives one level up from this file (deploy/), a subdirectory the runner
# never adds. Caught live via `agentcore dev` failing with `ModuleNotFoundError:
# No module named 'rds_retriever'` on this pass, before the real cloud
# deploy hit the same problem silently. Resolved by `__file__`, not cwd or
# PYTHONPATH, so it holds regardless of how the process gets launched.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bedrock_agentcore import BedrockAgentCoreApp

import mock_data
from harnessed_agent import TicketSession
from llm_provider import get_provider
from rds_retriever import PolicyRetriever as RDSPolicyRetriever

app = BedrockAgentCoreApp()

PROVIDER_NAME = "fallback"  # Groq first, Anthropic last — see module docstring.

mock_data.reset()


@app.entrypoint
def invoke(payload: dict) -> dict:
    """AgentCore's invocation contract: a JSON-serializable payload in,
    a JSON-serializable payload out. Same {customer_id, message} ->
    {customer_id, reply} shape as deploy/app.py's /ticket endpoint,
    deliberately, so the two deploy targets are answering an equivalent
    question, not different ones."""
    customer_id = payload["customer_id"]
    message = payload["message"]

    if customer_id not in mock_data.ACCOUNTS:
        return {"error": f"Unknown customer_id: {customer_id}"}

    provider = get_provider(PROVIDER_NAME)
    session = TicketSession(customer_id, provider, PROVIDER_NAME, retriever=RDSPolicyRetriever())
    try:
        reply = session.handle_message(message)
    finally:
        session.close()

    return {"customer_id": customer_id, "reply": reply}


if __name__ == "__main__":
    app.run()
