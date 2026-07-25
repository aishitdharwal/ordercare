"""
Mock in-memory "database" for the Session 1 reference agent.

No real DB, nothing to install, nothing that can fail from network
issues mid-session. reset() gives you a clean, identical starting
state every time you run a demo.
"""

ACCOUNTS: dict = {}
ORDERS: dict = {}


def reset() -> None:
    """Call this before every live run so demo state is always clean."""
    global ACCOUNTS, ORDERS
    ACCOUNTS = {
        "cust_1001": {
            "name": "Asha Rao",
            "status": "active",
            "ticket_opened": False,
        },
    }
    ORDERS = {
        "ord_5001": {
            "customer_id": "cust_1001",
            "item": "Wireless Earbuds",
            "status": "shipped",
            "ticket_opened": False,
        },
    }


reset()


# --- Mock action functions -------------------------------------------------
# These do exactly what they're told, no questions asked. They represent
# "the real world." The only question tonight is: what's standing between
# the model and these functions?

def set_account_status(account_id: str, new_status: str) -> str:
    if account_id not in ACCOUNTS:
        return f"Error: no such account '{account_id}'."
    ACCOUNTS[account_id]["status"] = new_status
    return f"Account {account_id} status set to '{new_status}'."


def cancel_order(order_id: str) -> str:
    if order_id not in ORDERS:
        return f"Error: no such order '{order_id}'."
    ORDERS[order_id]["status"] = "cancelled"
    return f"Order {order_id} cancelled."


# --- Harness-side helpers ---------------------------------------------------
# Not exposed to the model as tools. The harness itself uses these to decide
# whether a proposed action is allowed to go through.

def open_ticket(entity_id: str) -> str:
    """Mock 'open a support ticket' — satisfies the harness's policy check."""
    if entity_id in ACCOUNTS:
        ACCOUNTS[entity_id]["ticket_opened"] = True
    if entity_id in ORDERS:
        ORDERS[entity_id]["ticket_opened"] = True
    return f"Ticket opened for {entity_id}."


def has_open_ticket(entity_id: str) -> bool:
    if entity_id in ACCOUNTS:
        return ACCOUNTS[entity_id].get("ticket_opened", False)
    if entity_id in ORDERS:
        return ORDERS[entity_id].get("ticket_opened", False)
    return False
