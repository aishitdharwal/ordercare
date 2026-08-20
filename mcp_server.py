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
    """Look up an account's standing and order history by customer ID."""
    if customer_id != AUTHORIZED_CUSTOMER_ID:
        raise PermissionError(
            f"customer {customer_id} does not match the customer on this ticket"
        )
    account = mock_data.get_account(customer_id)
    if account is None:
        raise ValueError(f"No such customer: '{customer_id}'")
    order_ids = [oid for oid, o in mock_data.ORDERS.items() if o["customer_id"] == customer_id]
    return {**account, "order_ids": order_ids}


if __name__ == "__main__":
    mcp.run(transport="stdio")
