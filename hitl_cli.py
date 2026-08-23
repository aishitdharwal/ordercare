"""
Stand-in for "a human acting on a pending approval" (Session 7). A separate
process, deliberately, since a real approver is a human acting out of band
from the agent's own request/response cycle, not another agent tool call.

Two backends:
  --backend local (default): reads/writes .hitl_store.json, for the local
    demo_cli.py flow (mcp_server.py subprocess + this script, same machine).
  --backend dynamodb: talks to the real ordercare-hitl-approvals table the
    DEPLOYED AgentCore agent uses (see hitl/approval_gate.DynamoDBApprovalStore
    for why a local file can't work against a deployed container).
    **`resume` is intentionally unsupported here** — actually executing the
    refund has to happen inside the SAME process whose mock_data holds the
    order (the running container), not this script's own separate in-memory
    mock_data. Against a deployed agent: approve here, then trigger the
    agent's `resume_refund` MCP tool by sending the customer a follow-up
    message (e.g. `agentcore invoke`), not by running `resume` in this CLI.

Usage:
    python hitl_cli.py list [--backend dynamodb]
    python hitl_cli.py approve <action_id> --by <approver_name> [--backend dynamodb]
    python hitl_cli.py reject  <action_id> --by <approver_name> [--backend dynamodb]
    python hitl_cli.py resume  <action_id>   # local backend only — re-validates + executes if approved
"""

import argparse
import os
import sys

import mock_data
from hitl.approval_gate import ApprovalGate, DynamoDBApprovalStore, JSONFileApprovalStore

STORE_PATH = os.path.join(os.path.dirname(__file__), ".hitl_store.json")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", choices=["local", "dynamodb"], default="local")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list")

    approve_p = sub.add_parser("approve")
    approve_p.add_argument("action_id")
    approve_p.add_argument("--by", default="human-reviewer")

    reject_p = sub.add_parser("reject")
    reject_p.add_argument("action_id")
    reject_p.add_argument("--by", default="human-reviewer")

    resume_p = sub.add_parser("resume")
    resume_p.add_argument("action_id")

    args = parser.parse_args()

    if args.backend == "dynamodb":
        if args.command == "resume":
            print("`resume` isn't supported against --backend dynamodb — see this file's own "
                  "docstring. Trigger the deployed agent's resume_refund tool instead, e.g.:\n"
                  '  agentcore invoke \'{"customer_id": "...", "message": "did my refund get approved?"}\'')
            sys.exit(1)
        gate = ApprovalGate(store=DynamoDBApprovalStore())
    else:
        mock_data.reset()
        gate = ApprovalGate(store=JSONFileApprovalStore(STORE_PATH))

    if args.command == "list":
        pending = gate.store.all_pending()
        if not pending:
            print("No pending approvals.")
            return
        for a in pending:
            print(f"{a.action_id}  order={a.order_id}  customer={a.customer_id}  "
                  f"amount={a.payload.amount}  reason={a.payload.reason!r}  expires={a.expires_at.isoformat()}")
        return

    if args.command == "approve":
        action = gate.resolve(args.action_id, approved=True, resolved_by=args.by)
        if args.backend == "dynamodb":
            print(f"Approved {action.action_id} — trigger the deployed agent's resume_refund tool "
                  f"to execute, e.g.:\n  agentcore invoke '{{\"customer_id\": \"{action.customer_id}\", "
                  f"\"message\": \"did my refund get approved?\"}}'")
        else:
            print(f"Approved {action.action_id} — call `python hitl_cli.py resume {action.action_id}` to execute.")
        return

    if args.command == "reject":
        action = gate.resolve(args.action_id, approved=False, resolved_by=args.by)
        print(f"Rejected {action.action_id}.")
        return

    if args.command == "resume":
        should_execute, message = gate.resume(args.action_id)
        print(message)
        if should_execute:
            action = gate.store.get(args.action_id)
            mock_data.apply_refund(action.order_id, action.payload.amount)
            print(f"Executed: refund of {action.payload.amount} applied to {action.order_id}.")
        else:
            sys.exit(1)


if __name__ == "__main__":
    main()
