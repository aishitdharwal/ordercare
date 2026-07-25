"""
Block 9 — Spot the Fluff supporting material.

The myth tonight: "an agent is just a for-loop that calls an LLM
repeatedly." This file makes that concrete instead of abstract — show
`fake_agent_one_shot()` on screen first (this IS the myth, working
code, not a straw man), then flip to harnessed_agent.py's actual loop
and point at where they diverge.

Don't run fake_agent_one_shot() live as a "break" — it's not a failure
demo, it's a labeling exercise. It technically works for simple cases,
which is exactly why the myth is seductive.
"""

import anthropic

from tools_schema import TOOLS

client = anthropic.Anthropic()
MODEL = "claude-sonnet-5"


def fake_agent_one_shot(user_message: str) -> str:
    """
    This is what "agentic" gets stamped on constantly in the market right
    now: function-calling turned on, one call, no loop, no boundary.

    If the model proposes a tool call here, this function doesn't even
    execute it or check anything — it just reports that the model WANTED
    to call a tool and stops. No control ever actually passes anywhere.
    That's the gap the junior-level answer in Spot the Fluff can't name.
    """
    response = client.messages.create(
        model=MODEL,
        max_tokens=1024,
        tools=TOOLS,
        messages=[{"role": "user", "content": user_message}],
    )
    if response.stop_reason == "tool_use":
        return "[This 'agent' noticed it could call a tool, and... that's it. No loop.]"
    return "".join(b.text for b in response.content if b.type == "text")


# The real signal, in code: harnessed_agent.run_harnessed() has a WHILE
# loop (response.stop_reason == "tool_use") AND a harness_check() call
# inside it. Two things this fake version has neither of:
#   1. A loop that keeps going until the model is actually done
#   2. A real function deciding whether a proposed action executes
#
# That's the whole "point to the exact moment control passes" answer
# from tonight's Spot the Fluff, made literal.

if __name__ == "__main__":
    print(fake_agent_one_shot("Cancel my order ord_5001"))
