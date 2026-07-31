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

import mock_data
from llm_provider import Provider
from mcp_client import MCPToolClient
from retriever import PolicyRetriever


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

    def __init__(self, customer_id: str, provider: Provider, provider_name: str):
        self.customer_id = customer_id
        self.provider = provider
        self.provider_name = provider_name
        self.mcp_client = MCPToolClient(customer_id)
        self.mcp_client.connect()
        self.retriever = PolicyRetriever()
        self.system_prompt = build_system_prompt(customer_id)
        self.messages: list = []

    def _tools(self) -> list:
        if self.provider_name == "anthropic":
            return self.mcp_client.anthropic_tools()
        return self.mcp_client.groq_tools()

    def handle_message(self, user_text: str) -> str:
        # Retrieved context is scoped to *this* question only — it gets sent
        # to the model for this turn but is never permanently written into
        # self.messages. Baking it into history made the model treat every
        # past retrieval as a still-open item to re-answer on every later
        # turn, snowballing into a growing recap each reply.
        chunks = self.retriever.retrieve(user_text)
        if chunks:
            context = "\n\n".join(f"[{c['doc_id']}]\n{c['text']}" for c in chunks)
            augmented_text = f"{user_text}\n\n(Retrieved policy context for this question only:\n{context})"
        else:
            augmented_text = user_text

        self.messages.append({"role": "user", "content": user_text})
        working = self.messages[:-1] + [{"role": "user", "content": augmented_text}]

        tools = self._tools()
        response = self.provider.create(self.system_prompt, working, tools)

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
                    print(f"  [MCP] rejected {tc.name}({tc.input}) -> {result}")
                results[tc.id] = result

            self.provider.append_tool_results(working, response, results)
            self.provider.append_tool_results(self.messages, response, results)
            response = self.provider.create(self.system_prompt, working, tools)

        self.provider.append_assistant_turn(self.messages, response)
        return response.text

    def close(self) -> None:
        self.mcp_client.close()
