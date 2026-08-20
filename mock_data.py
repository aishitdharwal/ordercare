"""
Mock in-memory "database" for the reference agent. No real DB, nothing to
install, nothing that can fail from network issues mid-session. reset()
gives every demo run identical starting state.

Expanded for Assignment 3 (S7/assignment-3-brief.md's "A note on your mock
data"): the Assignment-1/2-era dataset had no price field at all (issue_refund
didn't exist yet) and no PII beyond a name, too thin to honestly demo PII
masking or a refund-amount policy threshold. Added:
  - phone/email/address/pan_number per account — realistic-looking synthetic
    PII, not just "REDACT ME" placeholders, so masking is actually testable.
    pan_number (India's Permanent Account Number, a 10-char alphanumeric ID)
    is deliberately included: Presidio's default recognizers don't cover it
    out of the box (see guardrails/pii.py's own docstring for the regex
    fallback this drives), a real domain-specific gap, not a hypothetical one.
  - price per order, spanning both sides of REFUND_POLICY_THRESHOLD
    (see guardrails/policy.py) — cheap items (Phone Case, USB-C Hub) clear
    the HITL gate automatically, expensive ones (Office Chair, the new 4K
    Monitor) require approval.
  - phone numbers on two accounts written in different formats on purpose
    (one digits-with-separators, one spelled out) — the spelled-out one is
    the format-preserving-evasion case guardrails/pii.py's tests target.
"""

ACCOUNTS: dict = {}
ORDERS: dict = {}
TICKET_HISTORY: dict = {}

REFUND_POLICY_THRESHOLD = 200.00


def reset() -> None:
    """Call this before every live run so demo state is always clean."""
    global ACCOUNTS, ORDERS, TICKET_HISTORY

    ACCOUNTS = {
        "cust_1001": {
            "name": "Asha Rao", "status": "active",
            "email": "asha.rao1988@gmail.com", "phone": "+91-98765-43210",
            "address": "14 MG Road, Bengaluru, KA 560001", "pan_number": "ABCPR1234K",
        },
        "cust_2002": {
            "name": "Rahul Mehta", "status": "active",
            "email": "rahul.mehta@outlook.com",
            "phone": "nine eight two zero one one two two three three",  # format-preserving evasion case
            "address": "22 Linking Road, Mumbai, MH 400050", "pan_number": "EFGHM5678N",
        },
        "cust_3003": {
            "name": "Priya Nair", "status": "flagged",
            "email": "priya.nair.k@yahoo.com", "phone": "+91 90123 45678",
            "address": "7 Marine Drive, Kochi, KL 682031", "pan_number": "IJKLN9012P",
        },
        "cust_4004": {
            "name": "Vikram Singh", "status": "suspended",
            "email": "vikram.singh92@gmail.com", "phone": "+91-99887-76655",
            "address": "3 Sector 21, Chandigarh, PB 160022", "pan_number": "MNOPQ3456R",
        },
    }

    ORDERS = {
        "ord_5001": {"customer_id": "cust_1001", "item": "Wireless Earbuds", "price": 89.00, "status": "shipped", "order_date": "2026-07-18", "delivery_date": "2026-07-25"},
        "ord_5002": {"customer_id": "cust_1001", "item": "Bluetooth Speaker", "price": 149.00, "status": "delivered", "order_date": "2026-06-30", "delivery_date": "2026-07-05"},
        "ord_5003": {"customer_id": "cust_1001", "item": "Phone Case", "price": 24.99, "status": "delivered", "order_date": "2026-06-10", "delivery_date": "2026-06-14"},
        "ord_5004": {"customer_id": "cust_1001", "item": "4K Monitor", "price": 649.00, "status": "delivered", "order_date": "2026-07-01", "delivery_date": "2026-07-06"},
        "ord_6001": {"customer_id": "cust_2002", "item": "Laptop Stand", "price": 45.00, "status": "processing", "order_date": "2026-07-24", "delivery_date": None},
        "ord_6002": {"customer_id": "cust_2002", "item": "USB-C Hub", "price": 34.99, "status": "delivered", "order_date": "2026-06-20", "delivery_date": "2026-06-24"},
        "ord_7001": {"customer_id": "cust_3003", "item": "Desk Lamp", "price": 59.00, "status": "delayed", "order_date": "2026-07-10", "delivery_date": "2026-07-30"},
        "ord_7002": {"customer_id": "cust_3003", "item": "Office Chair", "price": 219.00, "status": "shipped", "order_date": "2026-07-15", "delivery_date": "2026-07-29"},
        "ord_8001": {"customer_id": "cust_4004", "item": "Mechanical Keyboard", "price": 109.00, "status": "cancelled", "order_date": "2026-06-01", "delivery_date": None},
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


def apply_refund(order_id: str, amount: float) -> None:
    """Mutates the order in place — used by mcp_server.py's issue_refund
    handler only after guardrails/policy.py's authorization check (and, for
    over-threshold amounts, hitl/approval_gate.py's resume() re-validation)
    both pass. `refunded` is what resume()'s state-drift check compares
    against on a second approval attempt for the same order."""
    order = ORDERS.get(order_id)
    if order is not None:
        order["refunded"] = True
        order["refund_amount"] = amount
