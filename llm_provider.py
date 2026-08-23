"""
Thin provider abstraction so the harness loop in naive_agent.py /
harnessed_agent.py runs identically against either backend:

- AnthropicProvider — the documented stack (CLAUDE.md), used in prod / every
  session past this one.
- GroqProvider — free-tier, demo-only substitute for this session's live runs,
  selected via `--provider groq` on demo_cli.py.

The harness logic (the actual Session 1 lesson) never sees provider-specific
message shapes — it only sees ToolCall / ModelResponse. Swapping backends
must never change what harness_check() does or how the loop is shaped.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()  # loads ANTHROPIC_API_KEY / GROQ_API_KEY from .env, once, on import


@dataclass
class ToolCall:
    id: str
    name: str
    input: dict


@dataclass
class ModelResponse:
    stop_reason: str  # "tool_use" or "end"
    text: str
    tool_calls: list = field(default_factory=list)
    raw: object = None  # provider-native response, needed to replay history
    input_tokens: int = 0
    output_tokens: int = 0
    model: str = ""


class Provider:
    """Common interface both backends implement."""

    def create(self, system: str, messages: list, tools: list) -> ModelResponse:
        raise NotImplementedError

    def append_assistant_turn(self, messages: list, response: ModelResponse) -> None:
        raise NotImplementedError

    def append_tool_results(self, messages: list, response: ModelResponse, results: dict) -> None:
        raise NotImplementedError


class AnthropicProvider(Provider):
    MODEL = "claude-sonnet-5"

    def __init__(self):
        import anthropic
        self._client = anthropic.Anthropic()

    def create(self, system, messages, tools):
        resp = self._client.messages.create(
            model=self.MODEL,
            max_tokens=1024,
            system=system,
            tools=tools,
            messages=messages,
        )
        tool_calls = [
            ToolCall(id=b.id, name=b.name, input=b.input)
            for b in resp.content if b.type == "tool_use"
        ]
        text = "".join(b.text for b in resp.content if b.type == "text")
        stop_reason = "tool_use" if resp.stop_reason == "tool_use" else "end"
        return ModelResponse(
            stop_reason=stop_reason, text=text, tool_calls=tool_calls, raw=resp,
            input_tokens=resp.usage.input_tokens, output_tokens=resp.usage.output_tokens,
            model=self.MODEL,
        )

    def append_assistant_turn(self, messages, response):
        messages.append({"role": "assistant", "content": response.raw.content})

    def append_tool_results(self, messages, response, results):
        messages.append({
            "role": "user",
            "content": [
                {"type": "tool_result", "tool_use_id": tc.id, "content": results[tc.id]}
                for tc in response.tool_calls
            ],
        })


class BedrockProvider(Provider):
    """Bedrock-hosted model via boto3's Converse API — genuinely different
    wire format from AnthropicProvider's direct `anthropic` SDK call (this
    is the "name the model swap" distinction Assignment 3 §2.2 requires):
    system is a list of blocks, message content is always a list of
    content blocks (never a bare string), tool results come back as
    toolUse/toolResult blocks instead of Anthropic SDK objects, and usage
    is `resp["usage"]["inputTokens"/"outputTokens"]` instead of
    `.usage.input_tokens`. Tool schemas reuse the Anthropic wire format
    (harnessed_agent._tools() routes "bedrock" through anthropic_tools())
    since Converse's toolSpec.inputSchema.json is the same JSON Schema
    shape Anthropic's input_schema already is — only the wrapper differs,
    translated in _to_tool_spec below.

    **Model: Amazon Nova Pro, not Claude.** `anthropic.claude-sonnet-5`'s
    model access agreement itself was successfully accepted live
    (`aws bedrock create-foundation-model-agreement`), but the account then
    hit `INVALID_PAYMENT_INSTRUMENT` from Bedrock's model-marketplace
    billing — a real, external blocker (add a payment method in the AWS
    Billing console), not something fixable from code. Amazon's own
    first-party models don't sit behind that same marketplace agreement —
    confirmed live via `get-foundation-model-availability`:
    amazon.nova-pro-v1:0 and mistral.mistral-large-2402-v1:0 both showed
    agreement:AVAILABLE with zero setup, while every Anthropic model on
    this account showed the same payment block. Nova Pro requires an
    inference profile ID (`apac.amazon.nova-pro-v1:0`), not the bare model
    ID — direct on-demand invocation of amazon.nova-pro-v1:0 itself 400s
    with "on-demand throughput isn't supported."""

    MODEL = "apac.amazon.nova-pro-v1:0"

    def __init__(self):
        import boto3
        self._client = boto3.client("bedrock-runtime", region_name=os.environ.get("AWS_REGION", "ap-south-1"))

    @staticmethod
    def _normalize_content(content) -> list:
        """The very first user turn each ticket sends comes in as a bare
        string (harnessed_agent.py builds `{"role": "user", "content": user_text}`
        directly, not through any provider) — Converse rejects that, every
        message needs content as a list of blocks."""
        if isinstance(content, str):
            return [{"text": content}]
        return content

    @staticmethod
    def _to_tool_spec(tools: list) -> dict:
        return {"tools": [
            {"toolSpec": {"name": t["name"], "description": t.get("description", ""),
                          "inputSchema": {"json": t["input_schema"]}}}
            for t in tools
        ]}

    def create(self, system, messages, tools):
        converse_messages = [
            {"role": m["role"], "content": self._normalize_content(m["content"])}
            for m in messages
        ]
        kwargs = {
            "modelId": self.MODEL,
            "system": [{"text": system}],
            "messages": converse_messages,
        }
        if tools:
            kwargs["toolConfig"] = self._to_tool_spec(tools)

        resp = self._client.converse(**kwargs)
        message = resp["output"]["message"]
        tool_calls = [
            ToolCall(id=b["toolUse"]["toolUseId"], name=b["toolUse"]["name"], input=b["toolUse"]["input"])
            for b in message["content"] if "toolUse" in b
        ]
        text = "".join(b["text"] for b in message["content"] if "text" in b)
        text = re.sub(r"<thinking>.*?</thinking>\s*", "", text, flags=re.DOTALL).strip()
        stop_reason = "tool_use" if resp["stopReason"] == "tool_use" else "end"
        usage = resp.get("usage", {})
        return ModelResponse(
            stop_reason=stop_reason, text=text, tool_calls=tool_calls, raw=message,
            input_tokens=usage.get("inputTokens", 0), output_tokens=usage.get("outputTokens", 0),
            model=self.MODEL,
        )

    def append_assistant_turn(self, messages, response):
        messages.append({"role": "assistant", "content": response.raw["content"]})

    def append_tool_results(self, messages, response, results):
        messages.append({
            "role": "user",
            "content": [
                {"toolResult": {"toolUseId": tc.id, "content": [{"text": str(results[tc.id])}]}}
                for tc in response.tool_calls
            ],
        })


class GroqProvider(Provider):
    MODEL = "openai/gpt-oss-120b"

    def __init__(self):
        from groq import Groq
        self._client = Groq()

    def create(self, system, messages, tools):
        full_messages = [{"role": "system", "content": system}] + messages
        resp = self._client.chat.completions.create(
            model=self.MODEL,
            messages=full_messages,
            tools=tools,
        )
        msg = resp.choices[0].message
        tool_calls = [
            ToolCall(id=tc.id, name=tc.function.name, input=json.loads(tc.function.arguments))
            for tc in (msg.tool_calls or [])
        ]
        stop_reason = "tool_use" if tool_calls else "end"
        usage = getattr(resp, "usage", None)
        return ModelResponse(
            stop_reason=stop_reason, text=msg.content or "", tool_calls=tool_calls, raw=msg,
            input_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            output_tokens=getattr(usage, "completion_tokens", 0) or 0,
            model=self.MODEL,
        )

    def append_assistant_turn(self, messages, response):
        entry = {"role": "assistant", "content": response.raw.content}
        if response.tool_calls:
            entry["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.name, "arguments": json.dumps(tc.input)},
                }
                for tc in response.tool_calls
            ]
        messages.append(entry)

    def append_tool_results(self, messages, response, results):
        for tc in response.tool_calls:
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": results[tc.id]})


class FallbackProvider(Provider):
    """Tries each (provider, model) candidate in order until one
    successfully returns a create() response, then locks onto that
    provider for the rest of the session. AnthropicProvider's and
    GroqProvider's append_assistant_turn/append_tool_results build
    genuinely different, provider-specific message shapes (content blocks
    vs. tool_calls dicts), so switching backends mid-conversation would
    corrupt the message history — falling back is only safe before the
    first successful call, not between turns of an already-started ticket.

    Groq first (free tier, cost control), Anthropic last (the documented,
    paid, most reliable backend) — per direct instruction to prioritize
    Groq across all three Session 6 variants (raw SDK, LangGraph, CrewAI).

    **Reconfirm before teaching from this: Groq's hosted model roster
    changes over time — check gpt-oss-20b's current availability/name
    against Groq's live model list before session week, same discipline
    this cohort applies to Bedrock model IDs elsewhere. Do NOT add
    llama-3.1-8b-instant to this candidate list — this repo's own history
    (c4-codebase/CLAUDE.md) documents it hallucinating tool calls to
    nonexistent tools and crashing with a hard API error in 2/6 runs
    during Session 1 prep, worse than any wording problem a bigger model
    might have.**
    """

    # "anthropic" (direct API) dropped from this list for now — no valid
    # ANTHROPIC_API_KEY on this account (.env still has the placeholder),
    # and Bedrock-hosted Claude is separately blocked on the account's
    # missing Bedrock marketplace payment instrument (see
    # BedrockProvider's own docstring). "bedrock" (Nova Pro) is a real,
    # working last resort in the meantime — swap "anthropic" back in once
    # either blocker clears.
    CANDIDATES = [
        ("groq", "openai/gpt-oss-120b"),
        ("groq", "openai/gpt-oss-20b"),
        ("bedrock", "apac.amazon.nova-pro-v1:0"),
    ]

    def __init__(self):
        self._active: Provider | None = None

    def create(self, system, messages, tools):
        if self._active is not None:
            return self._active.create(system, messages, tools)

        last_error: Exception | None = None
        for provider_name, model in self.CANDIDATES:
            try:
                candidate = get_provider(provider_name)
                candidate.MODEL = model
                response = candidate.create(system, messages, tools)
            except Exception as e:
                print(f"  [PROVIDER] {provider_name}:{model} failed ({e!r}), trying next")
                last_error = e
                continue
            self._active = candidate
            print(f"  [PROVIDER] using {provider_name}:{model}")
            return response

        raise RuntimeError(f"All providers failed; last error: {last_error!r}") from last_error

    def append_assistant_turn(self, messages, response):
        self._active.append_assistant_turn(messages, response)

    def append_tool_results(self, messages, response, results):
        self._active.append_tool_results(messages, response, results)


def get_provider(name: str) -> Provider:
    if name == "anthropic":
        return AnthropicProvider()
    if name == "groq":
        return GroqProvider()
    if name == "bedrock":
        return BedrockProvider()
    if name == "fallback":
        return FallbackProvider()
    raise ValueError(f"Unknown provider: {name!r} (expected 'anthropic', 'groq', 'bedrock', or 'fallback')")
