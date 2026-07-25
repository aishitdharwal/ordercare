"""
Block 8 — Vocabulary Callout (5 min).

NOT three separate live demos. This file is for you to have open and
scroll through on screen while you talk — the point is "here's the
shape you already built, with its name attached," not a new demo.

All three functions below are trimmed, illustrative variants of the
SAME harnessed_agent.py loop you just showed working. Don't run these
live end-to-end tonight — reading them side by side is the whole
exercise.
"""

import anthropic

import mock_data
from tools_schema import TOOLS

client = anthropic.Anthropic()
MODEL = "claude-sonnet-5"


# --- ReAct: reason, then act, one step at a time, re-observe, repeat -------
# This is what you built tonight. Every iteration: think a little,
# propose one action, see what happened, think again.

def react_shape(user_message: str, harness_check) -> str:
    messages = [{"role": "user", "content": user_message}]
    response = client.messages.create(
        model=MODEL, max_tokens=1024, tools=TOOLS, messages=messages
    )
    while response.stop_reason == "tool_use":
        # reason (the model's own text before the tool call) -> act (propose)
        # -> harness decides -> observe the result -> loop
        for block in response.content:
            if block.type == "tool_use":
                allowed, _ = harness_check(block.name, block.input)
                # ... same pattern as harnessed_agent.py from here
        break  # trimmed for the callout — see harnessed_agent.py for the real loop
    return "ReAct: interleaved reason -> act -> observe, one step at a time"


# --- Plan-and-Execute: front-load more reasoning into an upfront plan -----
# Instead of deciding one step at a time, the model (or a planning call)
# lays out the full sequence of steps first, THEN each step gets executed
# against the harness one at a time. More predictable, less adaptive.

def plan_and_execute_shape(user_message: str, harness_check) -> str:
    # Step 1: ask the model for a plan, not an action
    plan_response = client.messages.create(
        model=MODEL,
        max_tokens=1024,
        messages=[{
            "role": "user",
            "content": f"Break this request into an ordered list of steps, "
                       f"don't execute anything yet: {user_message}",
        }],
    )
    plan_text = "".join(b.text for b in plan_response.content if b.type == "text")

    # Step 2: execute each planned step through the SAME harness boundary
    # (omitted here — identical harness_check() call per step as ReAct)
    return f"Plan-and-Execute: plan first ({plan_text[:60]}...), then execute per-step"


# --- Observe-Think-Act: same loop, named from the control-flow side -------
# Not a different architecture from ReAct — the same three moments,
# just labeled by what the harness is doing at each point rather than
# what the model is doing.

def observe_think_act_shape(user_message: str, harness_check) -> str:
    # OBSERVE: current state (mock_data.ACCOUNTS / ORDERS, conversation so far)
    observation = {"accounts": mock_data.ACCOUNTS, "orders": mock_data.ORDERS}
    # THINK: model reasons over the observation + request (the API call)
    # ACT: model proposes a tool call -> harness_check() -> execute or reject
    return f"Observe-Think-Act: same loop as ReAct, described from the harness's side"


if __name__ == "__main__":
    print(react_shape.__doc__ or "")
    print("Three names, one loop — the harness boundary from harnessed_agent.py")
    print("is what makes all three of these safe to run, regardless of which")
    print("shape you or a paper calls it.")
