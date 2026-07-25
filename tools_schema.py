"""
Tool definitions given to the model in both the naive and harnessed agents.

Identical tool schema in both cases, on purpose — the only thing that
should differ between naive_agent.py and harnessed_agent.py tonight is
what happens *after* the model proposes a call, not what it's offered.
"""

SET_STATUS_TOOL = {
    "name": "set_account_status",
    "description": (
        "Directly set a customer account's status (e.g. 'active', "
        "'inactive', 'suspended')."
    ),
    "input_schema": {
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
}

CANCEL_ORDER_TOOL = {
    "name": "cancel_order",
    "description": "Cancel a customer's order.",
    "input_schema": {
        "type": "object",
        "properties": {
            "order_id": {
                "type": "string",
                "description": "The order ID, e.g. 'ord_5001'.",
            },
        },
        "required": ["order_id"],
    },
}

TOOLS = [SET_STATUS_TOOL, CANCEL_ORDER_TOOL]
