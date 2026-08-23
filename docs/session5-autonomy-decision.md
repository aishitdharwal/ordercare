# Session 5: the autonomy decision

**Path taken: B, single-agent justification.** No A2A handoff was built.

## Running the four-question framework against ordercare's actual tools

**1. Does any sub-task need meaningfully different tools, data, or authority
than the agent already has?**

ordercare's tool surface is `lookup_order`, `check_account_status`,
`issue_refund` — order status/history, account standing, and the one
irreversible money-moving action, all scoped to the ticket's own customer_id
by the MCP server. The standard candidate for a billing specialist (per the
brief) is disputes/chargebacks: different data (transaction/dispute
records ordercare's mock DB doesn't model at all — no payment-method table,
no chargeback status), different authority (a chargeback response is
typically an evidence submission to a payment processor, not a refund
decision the support agent has any say over). If ordercare's mock data
actually modeled disputes, this would be a real "yes" — it isn't, so this
is currently a hypothetical need, not a live gap the agent runs into.

Refund requests themselves — the thing most likely to look like billing's
lane on first read — are already fully inside the existing tool surface:
`issue_refund` plus `guardrails/policy.py`'s authorization boundary plus
`hitl/approval_gate.py`'s pause/resume. Nothing about a refund request
needs data or authority the agent doesn't already have.

**2. Can the candidate specialist's job fit in one honest sentence?**

"Resolve payment-processor chargebacks and disputes on the merchant's
behalf" is one honest sentence, and it's a real, different job — but see
Q3, there's no live traffic for it yet.

**3. Is there a real, current bottleneck?**

No. ordercare's ticket set (see `eval/fixtures/*.json` and
`mock_data.TICKET_HISTORY`) has zero dispute/chargeback tickets. Building a
specialist agent for a job type the current system has never actually seen
a ticket for is architecture-for-its-own-sake, exactly the failure mode
Q1-alone-should-have-stopped-you the brief warns about.

**4. Can you afford the failure mode?**

Not evaluated in depth — moot given Q1-Q3 already return no. Worth naming
anyway: a dropped-handoff failure (the specialist reasoning confidently
from incomplete state, the exact case Path A is required to find and fix)
is a worse failure mode than the current single agent's honest-gap behavior
(retriever.py returning nothing and the agent saying so, rather than
guessing) — one more reason restraint is the correct call here, not just
the cheaper one.

## The ticket that looks like it needs a handoff and doesn't

**"I want a refund for my 4K Monitor, it arrived defective — that's like
$650, way more than I've ever gotten back before, can you actually approve
that or do I need to talk to billing?"**

This reads like a billing-escalation on first pass: a large amount, the
customer explicitly asking whether they need to be routed elsewhere. Walked
through live against `ord_5004` (`cust_1001`, 4K Monitor, $649.00):

1. `lookup_order("ord_5004")` — real MCP tool call, confirms the order,
   price, delivery status. No specialist needed to retrieve this; it's
   already the agent's own scoped data.
2. `issue_refund("ord_5004", 649.00, "defective on arrival")` is proposed.
   `guardrails/policy.py.check_refund_authorization` evaluates it: amount
   exceeds `REFUND_POLICY_THRESHOLD` ($200) → `requires_approval=True`, not
   denied, not silently approved.
3. `hitl/approval_gate.py` produces a `PendingAction` and the tool returns
   `PENDING_APPROVAL: ... action_id=...` instead of executing. The agent
   tells the customer their refund is under review, not that they need to
   go elsewhere.
4. A human approves via `hitl_cli.py` (out of band, a separate process on
   purpose — see that file's docstring). The customer's next message
   ("did my refund go through?") triggers `resume_refund`, which
   re-validates the order hasn't drifted since approval and executes.

Every step used tools the agent already had. The "do I need billing"
instinct the customer's own phrasing invites is answered by the existing
policy boundary + HITL gate, not by a second agent — the actual mechanism
for "this needs a second look" here is a human-in-the-loop approval, not a
different agent with different authority. That's the honest single-agent
answer: the amount was the trigger for *caution*, not for *routing
elsewhere*.
