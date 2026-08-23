"""
Pydantic models for every agent decision payload (Session 7, Assignment 3 S2.7).

Why this exists: a policy engine (guardrails/policy.py) can only authorize a
*value* — this order_id, this amount, this customer — never a sentence. A
free-text "I'll refund $650 for order ord_5004" is something the policy
checker would have to regex or hope its way through; an adversarial or just
ambiguous phrasing ("refund the full order, that's like six fifty or so")
breaks a text-parser in a way it structurally cannot break a
RefundDecision(order_id=..., amount=650.00, ...) the model was forced to
emit via tool-use, because the provider's structured-output/tool-use layer
rejects a malformed payload before this code ever sees it.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, Field


class RefundDecision(BaseModel):
    order_id: str
    customer_id: str
    amount: float = Field(gt=0)
    reason: str


class ApprovalStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    EXECUTED = "executed"


class PendingAction(BaseModel):
    """
    A HITL approval-gate record. Keyed by resource (order_id), not by
    ticket — see hitl/approval_gate.py's own docstring for why keying off
    the ticket instead of the resource being mutated is the exact bug that
    lets two overlapping tickets against the same order both get approved.
    """

    action_id: str
    order_id: str
    customer_id: str
    action_type: str = "issue_refund"
    payload: RefundDecision
    status: ApprovalStatus = ApprovalStatus.PENDING
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    expires_at: datetime
    resolved_at: datetime | None = None
    resolved_by: str | None = None

    # The exact snapshot of live state the approval was requested against —
    # order status/price at request time — so resume() can detect drift
    # instead of blindly re-executing against whatever mock_data says now.
    state_snapshot: dict = Field(default_factory=dict)


class EscalationReason(BaseModel):
    ticket_summary: str
    reason: str
    category: str = Field(description="e.g. 'outside_policy', 'ambiguous_request', 'requires_human_judgment'")
