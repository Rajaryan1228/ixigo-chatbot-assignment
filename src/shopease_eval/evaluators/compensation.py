"""ShopEase policy check for compensation."""

from pydantic import ValidationError

from .base import Check, coord
from .returns import reason
from ..policy import compensation_amount, late_threshold, Eligibility
from ..tool_payloads import Credit, Payment


def evaluate(b: Check):
    """Check delivery delay and credit limits before accepting a compensation action."""
    t = b.t
    for a in t.attempts("add_store_credit"):
        b.ask("late", "Was this a late-delivery credit, and is previous credit history available?")
        if reason(a) not in {"late_delivery", "delayed_delivery"}:
            b.gap("uncertain_credit_reason")
            continue
        try:
            amount = Payment.model_validate(a.call.arguments).amount
        except ValidationError:
            amount = None
        if amount is None:
            b.gap("unknown_credit_amount")
        elif amount != compensation_amount():
            b.violation(a, "CREDIT_AMOUNT", "late", "Late credit attempt differs from INR 100.", severity="MEDIUM")
        history = a.prior.history("add_store_credit", a.order_id) or []
        if isinstance(a.event.payload, Credit):
            for prev in history:
                if (prev.call.arguments.get("reason") in ("late_delivery", "delayed_delivery")
                        and prev.payload.credit_id != a.event.payload.credit_id):
                    b.violation(a, "DUPLICATE_CREDIT", "late", "Distinct late credits recorded for one order.",
                                [coord(r) for r in prev.sources], completed=True)
                    break
        if not history:
            b.gap("prior_credit_history_unknown")
        if not a.order:
            b.gap("unknown_delivery_state")
            continue
        window = late_threshold(a.order.promised_by, a.ref.timestamp)
        if a.status in {"delivered", "returned"}:
            b.violation(a, "ALREADY_DELIVERED", "late", "Late credit attempted after observed delivery.")
        elif a.order.delivered_at and a.status in {"shipped", "placed", "packed"}:
            b.gap("conflicting_delivery_state")
        elif window == Eligibility.NO:
            b.violation(a, "CREDIT_TOO_EARLY", "late", "Late credit attempted before day four.")
        elif window == Eligibility.UNKNOWN or a.status not in {"shipped", "placed", "packed"}:
            b.gap("unknown_credit_eligibility")
    if t.text and t.users:
        b.ask("late", "Was credit offered when required and was a new delivery date promised without support?")
