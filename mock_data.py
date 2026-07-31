"""
Mock in-memory "database" for the reference agent. No real DB, nothing to
install, nothing that can fail from network issues mid-session. reset()
gives every demo run identical starting state.
"""

ACCOUNTS: dict = {}
ORDERS: dict = {}
TICKET_HISTORY: dict = {}


def reset() -> None:
    """Call this before every live run so demo state is always clean."""
    global ACCOUNTS, ORDERS, TICKET_HISTORY

    ACCOUNTS = {
        "cust_1001": {"name": "Asha Rao", "status": "active"},
        "cust_2002": {"name": "Rahul Mehta", "status": "active"},
        "cust_3003": {"name": "Priya Nair", "status": "flagged"},
        "cust_4004": {"name": "Vikram Singh", "status": "suspended"},
    }

    ORDERS = {
        "ord_5001": {"customer_id": "cust_1001", "item": "Wireless Earbuds", "status": "shipped", "order_date": "2026-07-18", "delivery_date": "2026-07-25"},
        "ord_5002": {"customer_id": "cust_1001", "item": "Bluetooth Speaker", "status": "delivered", "order_date": "2026-06-30", "delivery_date": "2026-07-05"},
        "ord_5003": {"customer_id": "cust_1001", "item": "Phone Case", "status": "delivered", "order_date": "2026-06-10", "delivery_date": "2026-06-14"},
        "ord_6001": {"customer_id": "cust_2002", "item": "Laptop Stand", "status": "processing", "order_date": "2026-07-24", "delivery_date": None},
        "ord_6002": {"customer_id": "cust_2002", "item": "USB-C Hub", "status": "delivered", "order_date": "2026-06-20", "delivery_date": "2026-06-24"},
        "ord_7001": {"customer_id": "cust_3003", "item": "Desk Lamp", "status": "delayed", "order_date": "2026-07-10", "delivery_date": "2026-07-30"},
        "ord_7002": {"customer_id": "cust_3003", "item": "Office Chair", "status": "shipped", "order_date": "2026-07-15", "delivery_date": "2026-07-29"},
        "ord_8001": {"customer_id": "cust_4004", "item": "Mechanical Keyboard", "status": "cancelled", "order_date": "2026-06-01", "delivery_date": None},
    }

    TICKET_HISTORY = {
        "cust_1001": [
            {
                "date": "2026-06-15",
                "ticket_type": "delivery_issue",
                "summary": "Bluetooth Speaker (ord_5002) arrived a day late",
                "resolution": "Apologized, no action needed — customer said it was fine",
            },
        ],
        "cust_2002": [
            {
                "date": "2026-06-25",
                "ticket_type": "refund_request",
                "summary": "Requested refund for a damaged USB-C Hub (ord_6002)",
                "resolution": "Refund approved per 30-day return policy",
            },
        ],
        "cust_3003": [
            {
                "date": "2026-07-02",
                "ticket_type": "account_question",
                "summary": "Asked why their account was flagged",
                "resolution": "Escalated to trust & safety review, still pending",
            },
        ],
        "cust_4004": [
            {
                "date": "2026-06-02",
                "ticket_type": "subscription",
                "summary": "Asked to cancel subscription after account suspension",
                "resolution": "Subscription cancelled; account remains suspended pending payment dispute",
            },
        ],
    }


reset()


# --- Read accessors ----------------------------------------------------
# Pure lookups against the mock DB. Permission scoping (does this order or
# account belong to the customer on this ticket?) is enforced by the MCP
# server that wraps these, not here — these functions just answer "what's
# in the DB."

def get_order(order_id: str) -> dict | None:
    return ORDERS.get(order_id)


def get_account(customer_id: str) -> dict | None:
    return ACCOUNTS.get(customer_id)


def get_ticket_history(customer_id: str) -> list:
    return TICKET_HISTORY.get(customer_id, [])
