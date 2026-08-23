"""
HITL approval gate with pause/resume (Session 7, Assignment 3 S2.5).

Two genuinely distinct mechanisms, not one feature doing double duty:

  1. The gate itself: guardrails/policy.py decides an action needs human
     sign-off; instead of running issue_refund, this module produces a
     structured PendingAction and the harness returns THAT to the customer
     ("your refund needs approval, ticket paused") instead of executing.
  2. Pause/resume: the trajectory actually halts. State — the order_id, the
     exact RefundDecision, AND a snapshot of live order state at request
     time — is persisted (see ApprovalStore below), and resume() picks the
     ticket back up from that point, not from a restarted conversation.

Persistence backend is injected (ApprovalStore), same pattern as
harnessed_agent.TicketSession's retriever= injection point: demo_cli.py and
eval both get InMemoryApprovalStore (no AWS dependency, deterministic for
tests); deploy/agentcore/app.py injects AgentCoreApprovalStore, which is
meant to persist into AgentCore's managed session state (the brief's
required backing store) rather than a hand-rolled SQLite file. That AWS
wiring needs a live AgentCore deploy to actually exercise — this pass ships
the interface and the local store fully working/tested; AgentCoreApprovalStore
is the documented integration point for whoever runs the real deploy.

--- Bug found and fixed: the "Double Refund" case ------------------------

First version of request_approval() keyed every PendingAction by a fresh
action_id and never checked for an existing pending/approved action against
the same order_id. Reproduced with this exact sequence:

  1. Ticket A requests a refund on ord_5004 (over threshold) -> action_id_1,
     status PENDING.
  2. Ticket B (a second, unrelated conversation, e.g. the customer emailing
     support twice) also requests a refund on ord_5004 -> action_id_2,
     status PENDING. Nothing rejected this — the first version only checked
     "does THIS action_id already exist," never "does a live action already
     exist FOR THIS ORDER."
  3. A human approves action_id_1 -> resume() executes it, ord_5004 refunded.
  4. The same or a different human, working through their queue, approves
     action_id_2 -> nothing stopped it, ord_5004 gets refunded a second time.

Fix, first pass: request_approval() now checks get_active_for_resource(order_id)
first and refuses to create a second PENDING/APPROVED action for an order that
already has one live — the "correlate by resource, not by ticket" requirement
from the brief, made concrete.

--- Second bug found and fixed: the same thing, across sessions -----------

The first fix only blocked a duplicate while the original request was still
PENDING or APPROVED. Found live, against the real deployed agent: request a
refund on an order in one session, let it execute (status EXECUTED), then
request a refund on the SAME order again in a LATER, separate session — the
duplicate check found nothing "active" (EXECUTED wasn't in the checked set)
and happily created a fresh PENDING approval. guardrails/policy.py's own
check_refund_authorization() has an order.get("refunded") check that should
catch this, but that flag lives in mock_data, which resets fresh on every new
mcp_server.py subprocess (every new ticket) — so it only ever protects within
one session, never across the separate sessions a real repeat customer
contact (or a second live demo run) actually produces.

Fix: get_active_for_resource() in both ApprovalStore implementations now also
treats a prior EXECUTED record for the order as active, not just
PENDING/APPROVED — the durable DynamoDB-backed check catches what the
ephemeral mock_data flag can't. Not yet fixed as of this pass: the same gap
still exists for auto-approved (under-threshold) refunds, which never go
through this module at all and rely solely on that same ephemeral
mock_data flag — worth the identical fix if a future pass touches
guardrails/policy.py.

--- Re-validation on resume -----------------------------------------------

resume() re-fetches the order's current state from mock_data and compares
it against state_snapshot captured at request time. If price or status
changed since the approval was requested (e.g. the order was independently
cancelled, or somehow refunded through another path between request and
approval), resume() refuses to execute silently — it returns a rejection
with the specific mismatch, rather than trusting the frozen snapshot. This
is deliberate: AgentCore's durable session storage gives you a place to put
the snapshot, it does not give you the comparison logic for free.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import mock_data
from schemas import ApprovalStatus, PendingAction, RefundDecision

APPROVAL_TTL_MINUTES = 15


class ApprovalStore:
    """Interface every backend implements. See module docstring for why
    this is injected rather than hardcoded."""

    def save(self, action: PendingAction) -> None:
        raise NotImplementedError

    def get(self, action_id: str) -> PendingAction | None:
        raise NotImplementedError

    def get_active_for_resource(self, order_id: str) -> PendingAction | None:
        raise NotImplementedError


class InMemoryApprovalStore(ApprovalStore):
    """Local/eval/demo backend. Not what the deployed agent uses (see
    AgentCoreApprovalStore) — this exists so the gate's own logic is fully
    testable without any AWS dependency."""

    def __init__(self):
        self._actions: dict[str, PendingAction] = {}

    def save(self, action: PendingAction) -> None:
        self._actions[action.action_id] = action

    def get(self, action_id: str) -> PendingAction | None:
        return self._actions.get(action_id)

    def get_active_for_resource(self, order_id: str) -> PendingAction | None:
        for action in self._actions.values():
            if action.order_id == order_id and action.status in (
                ApprovalStatus.PENDING, ApprovalStatus.APPROVED,
            ):
                return action
        return None


class JSONFileApprovalStore(ApprovalStore):
    """
    File-backed store, used by mcp_server.py (see that file's issue_refund
    handler). Needed because mcp_server.py runs as its own subprocess per
    ticket (mcp_client.py launches it fresh per TicketSession) — a pure
    in-memory store would lose every pending action the moment that
    subprocess exits, making cross-process pause/resume (agent pauses in
    one process, a human approves via hitl_cli.py in another, the NEXT
    ticket turn resumes) impossible to demo. Not the AgentCore-backed
    production store either way — this is the local/demo stand-in for
    "durable storage a separate process can read," same role a real
    AgentCore session serves in the actual deployment.
    """

    def __init__(self, path: str):
        self._path = path

    def _read_all(self) -> dict[str, dict]:
        p = Path(self._path)
        if not p.exists():
            return {}
        return json.loads(p.read_text())

    def _write_all(self, data: dict[str, dict]) -> None:
        Path(self._path).write_text(json.dumps(data, indent=2, default=str))

    def save(self, action: PendingAction) -> None:
        data = self._read_all()
        data[action.action_id] = json.loads(action.model_dump_json())
        self._write_all(data)

    def get(self, action_id: str) -> PendingAction | None:
        data = self._read_all()
        raw = data.get(action_id)
        return PendingAction.model_validate(raw) if raw else None

    def get_active_for_resource(self, order_id: str) -> PendingAction | None:
        data = self._read_all()
        for raw in data.values():
            if raw["order_id"] == order_id and raw["status"] in ("pending", "approved", "executed"):
                return PendingAction.model_validate(raw)
        return None

    def all_pending(self) -> list[PendingAction]:
        data = self._read_all()
        return [PendingAction.model_validate(raw) for raw in data.values() if raw["status"] == "pending"]


class DynamoDBApprovalStore(ApprovalStore):
    """
    Production backend for the deployed AgentCore agent — replaces an
    earlier version of this class that assumed `bedrock_agentcore` exposed
    a generic durable key-value session-state API to write PendingAction
    records into. It doesn't: checked live against the installed SDK
    (`bedrock_agentcore` 0.1.x) — its "session state" is Memory (STM/LTM
    conversational memory) and per-session execution isolation, not a
    place an application persists its own arbitrary structured records.
    Worth stating plainly rather than pretending it fit: this is the real,
    reportable finding the brief asks for on what AgentCore's managed
    session state does and doesn't absorb.

    DynamoDB is the honest fix: durable, and — the property that actually
    matters here — reachable from a process OTHER than the one that wrote
    it. JSONFileApprovalStore's local file works for a single-machine demo
    (mcp_server.py subprocess + hitl_cli.py, same filesystem) but is
    provably wrong for the deployed case: mcp_server.py runs inside an
    AgentCore container's ephemeral filesystem, which no external process
    (a human running hitl_cli.py from a laptop) can ever reach. Verified
    live: a refund request against the deployed agent produced a real
    PENDING_APPROVAL reply, but nothing outside that container could see
    or act on it until this store existed.

    Table: ordercare-hitl-approvals (PAY_PER_REQUEST, action_id as the
    partition key). get_active_for_resource scans with a filter rather
    than querying a GSI — acceptable at this dataset's scale (a handful of
    live approvals at once), a real limitation to flag, not hide, at any
    larger scale.
    """

    TABLE_NAME = "ordercare-hitl-approvals"

    def __init__(self, region_name: str | None = None):
        import boto3
        self._table = boto3.resource(
            "dynamodb", region_name=region_name or os.environ.get("AWS_REGION", "ap-south-1")
        ).Table(self.TABLE_NAME)

    @staticmethod
    def _to_dynamo_item(action: PendingAction) -> dict:
        # boto3's DynamoDB resource rejects native Python float outright
        # ("Float types are not supported. Use Decimal types instead.") —
        # found live, the very first real approval request against the
        # deployed agent crashed here. json.loads() on the Pydantic model's
        # own JSON dump produces float for `amount`; parse_float=Decimal
        # converts it (and any other float field) at parse time instead of
        # walking the dict by hand.
        return json.loads(action.model_dump_json(), parse_float=Decimal)

    @staticmethod
    def _from_dynamo_item(item: dict) -> PendingAction:
        # Reverse direction: Decimal isn't JSON/Pydantic-native either,
        # round-trip through str() so PendingAction's own float field
        # parses normally.
        return PendingAction.model_validate(json.loads(json.dumps(item, default=str)))

    def save(self, action: PendingAction) -> None:
        self._table.put_item(Item=self._to_dynamo_item(action))

    def get(self, action_id: str) -> PendingAction | None:
        resp = self._table.get_item(Key={"action_id": action_id})
        item = resp.get("Item")
        return self._from_dynamo_item(item) if item else None

    def get_active_for_resource(self, order_id: str) -> PendingAction | None:
        resp = self._table.scan(
            FilterExpression="order_id = :oid AND (#s = :pending OR #s = :approved OR #s = :executed)",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={
                ":oid": order_id, ":pending": "pending", ":approved": "approved", ":executed": "executed",
            },
        )
        items = resp.get("Items", [])
        return self._from_dynamo_item(items[0]) if items else None

    def all_pending(self) -> list[PendingAction]:
        resp = self._table.scan(
            FilterExpression="#s = :pending",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":pending": "pending"},
        )
        return [self._from_dynamo_item(item) for item in resp.get("Items", [])]


class ApprovalGate:
    def __init__(self, store: ApprovalStore | None = None):
        self.store = store or InMemoryApprovalStore()

    def request_approval(self, decision: RefundDecision) -> PendingAction:
        existing = self.store.get_active_for_resource(decision.order_id)
        if existing is not None:
            raise ValueError(
                f"order {decision.order_id} already has an active approval "
                f"({existing.action_id}, status={existing.status}) — refusing to "
                f"create a second one (see this module's 'Double Refund' bug writeup)"
            )

        order = mock_data.get_order(decision.order_id)
        action = PendingAction(
            action_id=str(uuid.uuid4()),
            order_id=decision.order_id,
            customer_id=decision.customer_id,
            payload=decision,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=APPROVAL_TTL_MINUTES),
            state_snapshot=dict(order) if order else {},
        )
        self.store.save(action)
        return action

    def resolve(self, action_id: str, approved: bool, resolved_by: str) -> PendingAction:
        action = self.store.get(action_id)
        if action is None:
            raise ValueError(f"no such pending action: {action_id}")
        if action.status != ApprovalStatus.PENDING:
            raise ValueError(f"action {action_id} is {action.status}, not pending — cannot resolve again")

        if datetime.now(timezone.utc) > action.expires_at:
            action.status = ApprovalStatus.EXPIRED
            self.store.save(action)
            raise ValueError(f"action {action_id} expired at {action.expires_at}, cannot approve")

        action.status = ApprovalStatus.APPROVED if approved else ApprovalStatus.REJECTED
        action.resolved_at = datetime.now(timezone.utc)
        action.resolved_by = resolved_by
        self.store.save(action)
        return action

    def resume(self, action_id: str) -> tuple[bool, str]:
        """Re-fetches live order state and refuses to execute silently if
        it drifted since the approval was requested. Returns (should_execute,
        message) — the caller (mcp_server's issue_refund handler) is
        responsible for actually mutating mock_data if should_execute is True."""
        action = self.store.get(action_id)
        if action is None:
            return False, f"no such action: {action_id}"
        if action.status != ApprovalStatus.APPROVED:
            return False, f"action {action_id} is {action.status}, not approved — nothing to resume"

        live_order = mock_data.get_order(action.order_id)
        if live_order is None:
            return False, f"order {action.order_id} no longer exists"

        # Found live against the deployed agent: DynamoDBApprovalStore's
        # read path (_from_dynamo_item) has to json.dumps(..., default=str)
        # to handle Decimal (not natively JSON-serializable) — fine for
        # typed Pydantic fields (payload.amount coerces back to float
        # automatically), but state_snapshot is an untyped dict, so its
        # numeric values come back as strings. Worse, DynamoDB's own Number
        # type strips trailing zeros on storage (Decimal('649.0') round-trips
        # as Decimal('649')), so even a plain str() comparison on both sides
        # still mismatches ("649" vs "649.0"). Raw `!=` flagged drift on
        # every single approval that had gone through Dynamo — a real false
        # positive, not a real state change: the customer was told their
        # refund was blocked for a reason that wasn't true. _values_equal
        # normalizes through float() when both sides parse as numbers, and
        # falls back to plain equality otherwise (order status is a string,
        # never numeric, so that path is unaffected).
        def _values_equal(a, b) -> bool:
            try:
                return float(a) == float(b)
            except (TypeError, ValueError):
                return a == b

        snapshot = action.state_snapshot
        drift = {
            k: (snapshot.get(k), live_order.get(k))
            for k in ("status", "price", "refunded")
            if not _values_equal(snapshot.get(k), live_order.get(k))
        }
        if drift:
            return False, f"state changed since approval, refusing to execute silently: {drift}"

        action.status = ApprovalStatus.EXECUTED
        self.store.save(action)
        return True, f"approved and re-validated, executing refund of {action.payload.amount} on {action.order_id}"
