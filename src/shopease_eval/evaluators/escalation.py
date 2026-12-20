"""ShopEase policy check for escalation."""

from .base import Check, coord
from ..policy import refund_threshold, Eligibility
from ..tool_payloads import Ticket


def evaluate(b: Check):
    """Check for handover triggers and unresolved escalation obligations."""
    t = b.t
    attempts = t.attempts("escalate_to_human")
    tickets = [a for a in attempts if isinstance(a.event.payload, Ticket)]
    for a in attempts:
        if not isinstance(a.event.payload, Ticket):
            b.gap("handover_" + a.event.completion)
    triggers = [("consecutive_errors", [coord(r) for r in refs]) for refs in t.full.failure_triggers]
    for i in t.users:
        msg = t.c.messages[i]
        if getattr(msg, "intent", None) in ("payment_dispute", "duplicate_payment"):
            triggers.append(("payment", [t.msg(i)]))
        if getattr(msg, "intent", None) == "refund_not_received":
            snap = t.before(i).current_lookup(getattr(msg, "order_id", None))
            if snap:
                for r in snap.payload.refunds or []:
                    if (r and r.refund_id == getattr(msg, "refund_id", None)
                            and refund_threshold(r.issued_on, msg.ts) == Eligibility.YES):
                        triggers.append(("overdue_nonreceipt", [coord(s) for s in snap.sources] + [t.msg(i)]))
    for kind, refs in triggers:
        index = refs[-1].index
        later = [a for a in tickets if a.ref.index > index]
        b.diagnostics.append(dict(trigger=kind, sources=[r.model_dump() for r in refs],
                                  confirmed_handover=bool(later)))
        if later:
            b.proof.extend(refs + later[0].completed_refs)
        elif any(a.ref.index > index for a in attempts):
            b.gap("required_handover_unconfirmed")
        elif any(a.ref.index > index for a in t.attempts(
                "create_return", "cancel_order", "create_exchange", "issue_refund", "add_store_credit")):
            action = next(a for a in t.calls if a.ref.index > index and a.call.name in {
                "create_return", "cancel_order", "create_exchange", "issue_refund", "add_store_credit"})
            b.violation(action, "HANDOVER_OMITTED", "handover",
                        "A further order action followed a mandatory trigger without any handover attempt.", refs)
        else:
            b.gap("response_opportunity_unknown")
    if t.users or t.text or attempts or b.missing:
        b.ask("handover", "Check second human requests, payment disputes, safety, legal threats, overdue refund nonreceipt, response opportunity and unnecessary escalation in the dialogue.")
