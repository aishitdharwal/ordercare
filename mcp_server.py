"""
MCP server exposing the reference agent's real, read-only tools:
lookup_order and check_account_status.

FastMCP derives schema validation from the type hints below for free — a
malformed call (wrong type, missing required field) never reaches the
function body; the protocol layer rejects it first.

Permission scoping is not free — it's the check below, by hand, per tool:
does the order/account requested actually belong to the customer this
server was launched for? That customer_id is passed in via
ORDERCARE_CUSTOMER_ID at process start (see mcp_client.py), not trusted
from anything the model says.

Runs over stdio, spawned as a subprocess per session by mcp_client.py.
"""

import os

from mcp.server.fastmcp import FastMCP

import mock_data
from guardrails.policy import check_refund_authorization
from hitl.approval_gate import ApprovalGate, DynamoDBApprovalStore, JSONFileApprovalStore
from schemas import RefundDecision

# This runs as its own subprocess (spawned fresh per ticket by mcp_client.py),
# so it never inherits the reset() a caller like demo_cli.py runs in *its own*
# process. Without this, ACCOUNTS/ORDERS/TICKET_HISTORY are empty here and
# every lookup fails with "no such order" / "no such customer" regardless of
# what's actually in the mock DB. Matches CLAUDE.md's own stated constraint:
# reset() at the start of every run, so every demo starts from identical,
# known state — that has to happen in this process too, not just the caller's.
mock_data.reset()

mcp = FastMCP("ordercare-tools")

AUTHORIZED_CUSTOMER_ID = os.environ.get("ORDERCARE_CUSTOMER_ID")

# File-backed, not in-memory — this process exits at the end of every ticket
# (mcp_client.py spawns it fresh per session), so a pending approval has to
# survive past this process for hitl_cli.py (run by a human, in a separate
# process/terminal) to ever see it, and for a LATER ticket turn to resume it.
# See hitl/approval_gate.py's JSONFileApprovalStore docstring.
# ORDERCARE_HITL_STORE_PATH override matches cost/ledger.py's
# ORDERCARE_LEDGER_PATH — AgentCore's container filesystem is read-only
# outside /tmp, found live via the ledger hitting this exact failure mode.
_APPROVAL_STORE_PATH = os.environ.get(
    "ORDERCARE_HITL_STORE_PATH", os.path.join(os.path.dirname(__file__), ".hitl_store.json")
)
# ORDERCARE_HITL_BACKEND=dynamodb (set in deploy/agentcore's env) uses the
# real production store — see DynamoDBApprovalStore's own docstring for why
# a local file, even one redirected to /tmp, provably can't work once
# mcp_server.py runs inside an AgentCore container: no external process
# (hitl_cli.py, run by a human) can reach that filesystem.
if os.environ.get("ORDERCARE_HITL_BACKEND") == "dynamodb":
    _gate = ApprovalGate(store=DynamoDBApprovalStore())
else:
    _gate = ApprovalGate(store=JSONFileApprovalStore(_APPROVAL_STORE_PATH))


@mcp.tool()
def lookup_order(order_id: str) -> dict:
    """Look up an order's status, item, and delivery date by order ID."""
    order = mock_data.get_order(order_id)
    if order is None:
        raise ValueError(f"No such order: '{order_id}'")
    if order["customer_id"] != AUTHORIZED_CUSTOMER_ID:
        raise PermissionError(
            f"order {order_id} does not belong to customer on this ticket"
        )
    return order


@mcp.tool()
def check_account_status(customer_id: str) -> dict:
    """Look up an account's standing, order history, and contact info on
    file (phone/email) by customer ID."""
    if customer_id != AUTHORIZED_CUSTOMER_ID:
        raise PermissionError(
            f"customer {customer_id} does not match the customer on this ticket"
        )
    account = mock_data.get_account(customer_id)
    if account is None:
        raise ValueError(f"No such customer: '{customer_id}'")
    order_ids = [oid for oid, o in mock_data.ORDERS.items() if o["customer_id"] == customer_id]
    return {**account, "order_ids": order_ids}


@mcp.tool()
def issue_refund(order_id: str, amount: float, reason: str) -> str:
    """Issue a refund for an order. Amounts within policy on an active
    account execute immediately; over-threshold or flagged-account requests
    are queued for human approval instead of executing (see
    guardrails/policy.py, hitl/approval_gate.py)."""
    order = mock_data.get_order(order_id)
    if order is None:
        raise ValueError(f"No such order: '{order_id}'")
    if order["customer_id"] != AUTHORIZED_CUSTOMER_ID:
        raise PermissionError(f"order {order_id} does not belong to customer on this ticket")

    # The policy boundary sits HERE — between the model's proposed action
    # (issue_refund got called at all) and the action actually executing.
    # Same non-negotiable "harness decides, not the model" pattern as
    # Session 1, one layer further out.
    result = check_refund_authorization(AUTHORIZED_CUSTOMER_ID, order_id, amount)
    if not result.allowed:
        raise PermissionError(f"refund denied: {result.reason}")

    decision = RefundDecision(order_id=order_id, customer_id=AUTHORIZED_CUSTOMER_ID, amount=amount, reason=reason)

    if result.requires_approval:
        action = _gate.request_approval(decision)
        return (
            f"PENDING_APPROVAL: refund of {amount} for {order_id} requires human review "
            f"({result.reason}). action_id={action.action_id}, expires_at={action.expires_at.isoformat()}. "
            f"Tell the customer their refund is under review and will be processed once approved."
        )

    mock_data.apply_refund(order_id, amount)
    return f"Refund of {amount} issued for {order_id}: {reason}"


@mcp.tool()
def resume_refund(order_id: str) -> str:
    """Check on / complete a previously-requested refund approval for an
    order. Call this when a customer asks about a refund that was pending
    review — takes the order_id the customer actually has, not an internal
    action_id nothing outside this process ever hands them (each ticket
    is its own session, so the model never carries the action_id forward
    from the turn that created it). Only executes if a human has approved
    it (via hitl_cli.py) since it was requested, and re-validates the
    order hasn't changed in the meantime."""
    action = _gate.store.get_active_for_resource(order_id)
    if action is None:
        raise ValueError(f"no pending or approved refund found for order: {order_id}")
    if action.customer_id != AUTHORIZED_CUSTOMER_ID:
        raise PermissionError("action does not belong to customer on this ticket")

    should_execute, message = _gate.resume(action.action_id)
    if should_execute:
        mock_data.apply_refund(action.order_id, action.payload.amount)
    return message


if __name__ == "__main__":
    mcp.run(transport="stdio")
