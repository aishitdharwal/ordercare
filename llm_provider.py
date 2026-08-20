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

    CANDIDATES = [
        ("groq", "openai/gpt-oss-120b"),
        ("groq", "openai/gpt-oss-20b"),
        ("anthropic", "claude-sonnet-5"),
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
    if name == "fallback":
        return FallbackProvider()
    raise ValueError(f"Unknown provider: {name!r} (expected 'anthropic', 'groq', or 'fallback')")
