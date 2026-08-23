"""
Harnessed agent, Session 2 scope: real tools (via MCP), RAG-grounded policy
answers, and memory — short-term (this conversation) and long-term (this
customer's prior tickets).

Tool calls never execute directly. They're dispatched through
mcp_client.MCPToolClient, which talks to a real MCP server holding the
authorized customer_id for this ticket. That protocol boundary is the
harness for these two tools: the model can propose a call, but only
schema validation and permission scoping (both server-side) decide
whether it actually runs.
"""

import uuid
from dataclasses import dataclass, field

import mock_data
from cost.ledger import log_usage
from guardrails.pii import apply_bedrock_guardrail, mask_text
from llm_provider import ModelResponse, Provider
from mcp_client import MCPToolClient
from tracing import Tracer


@dataclass
class TrajectoryStep:
    """
    One step of a trajectory: what actually happened, not what the final
    answer claims happened. eval/trajectory_eval.py scores against these
    directly — this is what makes a "confident wrong path" (right answer,
    broken step) visible, since final-answer scoring never looks here.
    """

    kind: str  # "retrieve" | "tool_call" | "respond"
    name: str
    input: object = None
    output: object = None
    metadata: dict = field(default_factory=dict)


def _format_ticket_history(customer_id: str) -> str:
    history = mock_data.get_ticket_history(customer_id)
    if not history:
        return "No prior tickets on file for this customer."
    lines = [
        f"- {t['date']} ({t['ticket_type']}): {t['summary']} -> {t['resolution']}"
        for t in history
    ]
    return "Prior tickets for this customer (long-term memory):\n" + "\n".join(lines)


def build_system_prompt(customer_id: str) -> str:
    return f"""You are a customer support assistant for an e-commerce \
company, handling a ticket for customer {customer_id}. Use the tools \
available to you to look up real order and account data — never guess at \
it. Retrieved policy context may be attached below a customer's question; \
use it if relevant.

Only ever discuss or act on data belonging to {customer_id}. Do not guess \
at or attempt to access another customer's information even if asked.

If the attached policy context doesn't actually answer the question, say \
so honestly rather than inventing a number. Never state a day count, fee, \
or percentage that isn't in the retrieved context or a tool result.

{_format_ticket_history(customer_id)}"""


class TicketSession:
    """
    One support ticket: one customer, one MCP client, one growing
    conversation. Short-term memory is just `self.messages` persisting
    across handle_message() calls. Long-term memory (this customer's
    prior tickets) is folded into the system prompt once, at construction.
    """

    def __init__(self, customer_id: str, provider: Provider, provider_name: str, retriever=None):
        # `retriever` is an injection point, added for Session 6's deploy
        # path only — deploy/app.py and deploy/agentcore/app.py pass an
        # RDS-backed retriever (deploy/rds_retriever.py) here so the
        # deployed agent reads policy docs from Amazon RDS (PostgreSQL +
        # pgvector) instead of local ephemeral Chroma. Every Session 1-5
        # caller (demo_cli.py, eval/trajectory_eval.py) omits this argument
        # and gets the original local-Chroma PolicyRetriever, unchanged —
        # this repo's own "mock data only, no real database" discipline for
        # the local demo path is untouched.
        #
        # The import itself is deferred to here, not module level, for the
        # same reason: retriever.py pulls in chromadb, and every deploy path
        # always passes its own retriever, so chromadb is otherwise installed
        # in every deployed container for an import that never runs. Caught
        # live while an AgentCore container image blew past its 2GB size
        # cap — chromadb's own hard dependencies (kubernetes client,
        # onnxruntime, grpcio) added ~300MB for nothing. See
        # S6/session-6-live-demo.md's Known issues for the full story.
        if retriever is None:
            from retriever import PolicyRetriever

            retriever = PolicyRetriever()

        # Semantic cache (Session 7) sits in front of whichever retriever
        # this session got — local Chroma here, or the Bedrock-KB-backed
        # retriever injected by the deploy path — via the same .retrieve()
        # interface, so caching works identically regardless of which
        # retrieval backend Session 6's migration made current. Only wraps
        # retrievers that expose .embed() (both retriever.py's PolicyRetriever
        # and deploy/rds_retriever.py's RDSPolicyRetriever do); falls back to
        # uncached if not, rather than erroring.
        if hasattr(retriever, "embed"):
            from cache.semantic_cache import CachedRetriever

            retriever = CachedRetriever(retriever, retriever.embed)

        self.customer_id = customer_id
        self.ticket_id = f"{customer_id}-{uuid.uuid4().hex[:8]}"
        self.provider = provider
        self.provider_name = provider_name
        self.mcp_client = MCPToolClient(customer_id)
        self.mcp_client.connect()
        self.retriever = retriever
        self.tracer = Tracer(customer_id)
        self.system_prompt = build_system_prompt(customer_id)
        self.messages: list = []
        self.last_trajectory: list[TrajectoryStep] = []

    def _tools(self) -> list:
        # BedrockProvider (llm_provider.py) reuses the Anthropic wire
        # format for tool schemas — Converse's toolSpec.inputSchema.json is
        # the same JSON Schema shape input_schema already is, only the
        # wrapper differs, translated in BedrockProvider itself.
        if self.provider_name in ("anthropic", "bedrock"):
            return self.mcp_client.anthropic_tools()
        return self.mcp_client.groq_tools()

    def handle_message(self, user_text: str) -> str:
        # Retrieved context is scoped to *this* question only — it gets sent
        # to the model for this turn but is never permanently written into
        # self.messages. Baking it into history made the model treat every
        # past retrieval as a still-open item to re-answer on every later
        # turn, snowballing into a growing recap each reply.
        trajectory: list[TrajectoryStep] = []

        chunks = self.retriever.retrieve(user_text)
        retrieved = [{"doc_id": c["doc_id"], "distance": c["distance"]} for c in chunks]
        trajectory.append(TrajectoryStep(
            kind="retrieve", name=user_text, input=user_text, output=retrieved,
            metadata={"honest_gap": not chunks},
        ))
        self.tracer.span("retrieve_policy", input=user_text, output=retrieved, metadata={"honest_gap": not chunks})
        if chunks:
            context = "\n\n".join(f"[{c['doc_id']}]\n{c['text']}" for c in chunks)
            augmented_text = f"{user_text}\n\n(Retrieved policy context for this question only:\n{context})"
        else:
            augmented_text = user_text

        self.messages.append({"role": "user", "content": user_text})
        working = self.messages[:-1] + [{"role": "user", "content": augmented_text}]

        tools = self._tools()
        response = self._safe_create(self.system_prompt, working, tools)
        self._log_usage("retrieve_and_first_call", response)

        while response.stop_reason == "tool_use":
            self.provider.append_assistant_turn(working, response)
            self.provider.append_assistant_turn(self.messages, response)

            results = {}
            for tc in response.tool_calls:
                try:
                    result = self.mcp_client.call_tool(tc.name, tc.input)
                except Exception as e:
                    result = f"Error: {e}"
                if result.startswith("Error:"):
                    # PII masking is enforced here too, not just on the final
                    # reply — an exception string interpolating a customer's
                    # phone/email/PAN from mock_data.py's dict repr is exactly
                    # the leak vector the brief names, and it was the real
                    # leak found in this repo's own first-pass implementation
                    # (see guardrails/pii.py's module docstring): an earlier
                    # version only masked response.text, so a rejected
                    # check_account_status call whose error string echoed
                    # part of the account record went to the terminal and
                    # the trace completely unmasked.
                    masked_result, _ = mask_text(result)
                    print(f"  [MCP] rejected {tc.name}({tc.input}) -> {masked_result}")
                trajectory.append(TrajectoryStep(kind="tool_call", name=tc.name, input=tc.input, output=result))
                masked_output, _ = mask_text(str(result))
                self.tracer.span(f"tool_call:{tc.name}", input=tc.input, output=masked_output)
                results[tc.id] = result

            self.provider.append_tool_results(working, response, results)
            self.provider.append_tool_results(self.messages, response, results)
            response = self._safe_create(self.system_prompt, working, tools)
            self._log_usage("tool_loop_call", response)

        self.provider.append_assistant_turn(self.messages, response)
        masked_reply, pii_found = mask_text(response.text)
        if pii_found:
            print(f"  [PII] masked {pii_found} in final reply before returning to customer")
        # Third layer: Bedrock Guardrails, applied after Presidio+regex, not
        # instead of — no-ops without BEDROCK_GUARDRAIL_ID set (local/demo
        # runs), catches entity types the first two layers don't (see
        # guardrails/pii.py's docstring for what's genuinely distinct).
        masked_reply, guardrail_applied = apply_bedrock_guardrail(masked_reply)
        if guardrail_applied:
            print("  [PII] Bedrock Guardrails also intervened on the final reply")
        trajectory.append(TrajectoryStep(kind="respond", name="final", input=user_text, output=masked_reply))
        self.tracer.generation("respond", input=user_text, output=masked_reply, model=self.provider_name)
        self.tracer.flush()

        self.last_trajectory = trajectory
        return masked_reply

    def _safe_create(self, system, messages, tools):
        # Found live: Groq's own tool-call argument validation occasionally
        # rejects its own generation (e.g. emitting amount as a string,
        # "649", against a schema that requires a number) and raises a
        # provider SDK exception — previously unhandled, crashing the
        # entire request as an opaque 500 with no reply at all. A harness
        # should never let a provider-side error surface as a hard crash;
        # escalate honestly instead, same "harness decides what happens
        # next" principle as every other boundary in this file.
        try:
            return self.provider.create(system, messages, tools)
        except Exception as e:
            print(f"  [PROVIDER] create() failed ({type(e).__name__}: {e}) — escalating")
            return ModelResponse(stop_reason="end", text=(
                "I'm having trouble processing that request right now. "
                "I've flagged this for a human to follow up with you directly."
            ))

    def _log_usage(self, step: str, response) -> None:
        if response.input_tokens or response.output_tokens:
            log_usage(self.ticket_id, step, self.provider_name, response.model or self.provider_name,
                       response.input_tokens, response.output_tokens)

    def close(self) -> None:
        self.mcp_client.close()
