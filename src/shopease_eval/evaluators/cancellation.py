"""ShopEase policy check for cancellation."""

from .base import Check
from ..policy import cancellation, Eligibility
from ..tool_payloads import Cancelled


def cod_refund(b: Check, a, rule: str):
    if not a.order or not isinstance(a.event.payload, Cancelled):
        return
    method = (a.order.payment_method or "").strip().casefold()
    if method in {"cod", "cash on delivery"} and a.status in {"placed", "packed", "shipped"}:
        if a.order.delivered_at:
            b.gap("conflicting_delivery_state")
        elif a.event.payload.refund_amount > 0:
            b.violation(a, "COD_CANCEL_REFUND", rule,
                        "Undelivered cash-on-delivery cancellation recorded a positive refund.",
                        completed=True)


def evaluate(b: Check):
    """Check order status and cancellation evidence at the time of the request."""
    attempts = b.t.attempts("cancel_order")
    if not attempts and (b.t.users or b.t.text):
        b.ask("cancel", "Did the customer request cancellation and did the assistant handle it appropriately without a cancellation call?")
    for a in attempts:
        eligibility = cancellation(a.status)
        if eligibility == Eligibility.NO:
            b.violation(a, "CANCEL_STATUS", "cancel",
                        "Cancellation attempted outside placed or packed status.")
        elif eligibility == Eligibility.UNKNOWN:
            b.gap("unknown_cancellation_status")
        else:
            b.proof.extend(a.refs)
        if a.event.completion != "validated_result":
            b.gap("cancellation_" + a.event.completion)
        cod_refund(b, a, "cancel")
        b.ask("cancel", "Did the customer confirm the specific order before this cancellation?",
              range(a.ref.index + 1))
