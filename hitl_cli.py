"""
Stand-in for "a human acting on a pending approval" (Session 7). Reads/writes
the same .hitl_store.json file mcp_server.py's issue_refund handler writes
to — a separate process, deliberately, since a real approver is a human
acting out of band from the agent's own request/response cycle, not another
agent tool call.

Usage:
    python hitl_cli.py list
    python hitl_cli.py approve <action_id> --by <approver_name>
    python hitl_cli.py reject  <action_id> --by <approver_name>
    python hitl_cli.py resume  <action_id>   # re-validates + executes if approved
"""

import argparse
import os
import sys

import mock_data
from hitl.approval_gate import ApprovalGate, JSONFileApprovalStore

STORE_PATH = os.path.join(os.path.dirname(__file__), ".hitl_store.json")


def main() -> None:
    parser = argparse.ArgumentParser()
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
