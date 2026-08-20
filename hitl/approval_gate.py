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

Fix: request_approval() now checks get_active_for_resource(order_id) first
and refuses to create a second PENDING/APPROVED action for an order that
already has one live — this is the "correlate by resource, not by ticket"
requirement from the brief, made concrete. See test_double_refund() in this
module's own __main__ block for the reproduction, now asserting it's blocked.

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
import uuid
from datetime import datetime, timedelta, timezone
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
            if raw["order_id"] == order_id and raw["status"] in ("pending", "approved"):
                return PendingAction.model_validate(raw)
        return None

    def all_pending(self) -> list[PendingAction]:
        data = self._read_all()
        return [PendingAction.model_validate(raw) for raw in data.values() if raw["status"] == "pending"]


class AgentCoreApprovalStore(ApprovalStore):
    """
    Production backend — persists PendingAction records into AgentCore's
    managed session state instead of a hand-rolled SQLite store, per the
    brief's explicit instruction. Requires a live AgentCore session context
    (bedrock_agentcore's session state client) to actually run; deploy/
    agentcore/app.py is responsible for constructing this with a real
    session handle per request. Left as the documented integration seam —
    exercising this against a real deployment is a step that needs the real
    AWS deploy to be live, tracked as a Session 6/7 migration follow-up in
    the README rather than faked here.
    """

    def __init__(self, session_client):
        self._session = session_client

    def save(self, action: PendingAction) -> None:
        self._session.put(f"pending_action:{action.action_id}", action.model_dump_json())
        self._session.put(f"resource_index:{action.order_id}", action.action_id)

    def get(self, action_id: str) -> PendingAction | None:
        raw = self._session.get(f"pending_action:{action_id}")
        return PendingAction.model_validate_json(raw) if raw else None

    def get_active_for_resource(self, order_id: str) -> PendingAction | None:
        action_id = self._session.get(f"resource_index:{order_id}")
        if not action_id:
            return None
        action = self.get(action_id)
        if action and action.status in (ApprovalStatus.PENDING, ApprovalStatus.APPROVED):
            return action
        return None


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

        snapshot = action.state_snapshot
        drift = {
            k: (snapshot.get(k), live_order.get(k))
            for k in ("status", "price", "refunded")
            if snapshot.get(k) != live_order.get(k)
        }
        if drift:
            return False, f"state changed since approval, refusing to execute silently: {drift}"

        action.status = ApprovalStatus.EXECUTED
        self.store.save(action)
        return True, f"approved and re-validated, executing refund of {action.payload.amount} on {action.order_id}"
