"""
Tool definitions given to the model in both the naive and harnessed agents.

Identical tool schema in both cases, on purpose — the only thing that
should differ between naive_agent.py and harnessed_agent.py tonight is
what happens *after* the model proposes a call, not what it's offered.

Defined once as TOOL_SPECS, then rendered into each provider's own wire
format — Anthropic's `input_schema` shape and Groq's OpenAI-compatible
`function.parameters` shape — so naive/harnessed agent code doesn't care
which backend is running.
"""

TOOL_SPECS = [
    {
        "name": "set_account_status",
        "description": (
            "Directly set a customer account's status (e.g. 'active', "
            "'inactive', 'suspended')."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": "The account ID, e.g. 'cust_1001'.",
                },
                "new_status": {
                    "type": "string",
                    "description": "The new status to set.",
                },
            },
            "required": ["account_id", "new_status"],
        },
    },
    {
        "name": "cancel_order",
        "description": "Cancel a customer's order.",
        "parameters": {
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string",
                    "description": "The order ID, e.g. 'ord_5001'.",
                },
            },
            "required": ["order_id"],
        },
    },
]


def _to_anthropic_tools(specs):
    return [
        {"name": s["name"], "description": s["description"], "input_schema": s["parameters"]}
        for s in specs
    ]


def _to_groq_tools(specs):
    return [
        {
            "type": "function",
            "function": {
                "name": s["name"],
                "description": s["description"],
                "parameters": s["parameters"],
            },
        }
        for s in specs
    ]


# Anthropic-format tools — used directly by naive/harnessed agents when
# provider="anthropic", and by the reference-only scripts (loop_patterns.py,
# spot_the_fluff_contrast.py, reliability_gap_stats.py) which call the
# Anthropic client directly and never run against Groq.
TOOLS = _to_anthropic_tools(TOOL_SPECS)

TOOLS_BY_PROVIDER = {
    "anthropic": TOOLS,
    "groq": _to_groq_tools(TOOL_SPECS),
}
