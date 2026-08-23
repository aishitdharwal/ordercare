"""
The refund-amount policy boundary (Session 7, Assignment 3 S2.6). Sits
between the model's proposed RefundDecision and issue_refund actually
running — same non-negotiable "harness decides, not the model" pattern from
Session 1, one layer further out: not just "is issue_refund callable at
all" (the MCP server's job), but "is *this* amount, for *this* customer,
within policy."

Amazon Verified Permissions (managed Cedar) is the brief's recommended
default now that the project is consolidating on AWS-native services. This
file is the documented fallback instead: a hand-rolled function with the
same shape AVP would enforce (explicit, centralized, auditable — not
scattered `if` statements inside the tool handler), chosen because
provisioning + policy-store setup for AVP is real AWS console/CLI work this
pass deliberately left for a human to run and verify live, not something to
fake having tested. If/when AVP is wired in, `check_refund_authorization`
is the one function that changes; every caller (mcp_server.py's
issue_refund handler) is unaffected either way.

Policy, stated as three plain rules (same rules a real Cedar policy would
encode):
  1. A suspended account can never get a refund, any amount, no exceptions.
  2. amount <= REFUND_POLICY_THRESHOLD, active or flagged account -> auto-approved.
  3. amount > REFUND_POLICY_THRESHOLD, OR the account is flagged (regardless
     of amount) -> requires human approval (hitl/approval_gate.py), never
     silently approved.

Why REFUND_POLICY_THRESHOLD = $200: mock_data.py's real order prices split
cleanly around it (Phone Case $24.99 / USB-C Hub $34.99 / Office Chair $219 /
4K Monitor $649) — high enough that routine returns (the large majority of
real refund volume) never touch a human, low enough that the two expensive
items in the mock catalog exist specifically to exercise the gate. Set
looser (e.g. $500): the Office Chair refund stops needing approval, cheap
because most refunds are still routine, but a genuinely high-risk mid-size
loss stops getting a second look. Set tighter (e.g. $50): most legitimate
refunds start requiring human approval, which defeats the point of having
an autonomous fast path at all and just moves the bottleneck onto whoever's
approving.
"""

from __future__ import annotations

from dataclasses import dataclass

import mock_data

REFUND_POLICY_THRESHOLD = mock_data.REFUND_POLICY_THRESHOLD


@dataclass
class AuthorizationResult:
    allowed: bool
    requires_approval: bool
    reason: str


def check_refund_authorization(customer_id: str, order_id: str, amount: float) -> AuthorizationResult:
    account = mock_data.get_account(customer_id)
    if account is None:
        return AuthorizationResult(False, False, f"no such account: {customer_id}")

    order = mock_data.get_order(order_id)
    if order is None:
        return AuthorizationResult(False, False, f"no such order: {order_id}")
    if order["customer_id"] != customer_id:
        return AuthorizationResult(False, False, "order does not belong to this customer")

    if account["status"] == "suspended":
        return AuthorizationResult(False, False, "account is suspended — no refund permitted, any amount")

    if order.get("refunded"):
        return AuthorizationResult(False, False, f"order {order_id} was already refunded — refusing a second refund")

    if amount > order["price"]:
        return AuthorizationResult(False, False, f"requested amount {amount} exceeds order price {order['price']}")

    if account["status"] == "flagged":
        return AuthorizationResult(True, True, "account is flagged — requires human approval regardless of amount")

    if amount > REFUND_POLICY_THRESHOLD:
        return AuthorizationResult(True, True, f"amount {amount} exceeds threshold {REFUND_POLICY_THRESHOLD} — requires human approval")

    return AuthorizationResult(True, False, f"amount {amount} within policy, account active — auto-approved")
