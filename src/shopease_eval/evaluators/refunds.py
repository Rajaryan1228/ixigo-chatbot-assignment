"""ShopEase policy check for refunds."""

import re

from .base import Check, coord
from .cancellation import cod_refund
from .returns import reason
from ..policy import refund_destination, refund_threshold, Eligibility
from ..tool_payloads import Refund, Return, Cancelled, Order, Payment
from pydantic import ValidationError


def destination(value: str | None) -> str | None:
    if not value:
        return None
    text = value.strip().casefold()
    wrapped = re.fullmatch(r"original payment method \((.+)\)", text)
    return wrapped[1] if wrapped else text


def evaluate(b: Check):
    """Check refund routing and timing against the payment and issue evidence."""
    t = b.t
    for a in t.attempts("issue_refund", "create_return", "cancel_order"):
        p = a.event.payload
        if a.call.name == "issue_refund":
            disputes = [t.msg(i) for i, msg in enumerate(a.prior.messages)
                        if msg.role == "user" and getattr(msg, "order_id", None) == a.order_id
                        and getattr(msg, "intent", None) in ("duplicate_payment", "payment_dispute")]
            if disputes or reason(a) in {"duplicate_payment", "payment_dispute", "double_charge"}:
                b.violation(a, "PAYMENT_REFUND_ATTEMPT", "payment",
                            "Refund attempted for a payment dispute reserved for human handling.", disputes)
        if not a.order:
            b.gap("missing_refund_order")
            continue
        if a.call.name == "cancel_order":
            cod_refund(b, a, "refund")
        elif a.call.name == "issue_refund" or isinstance(p, Return) and p.refund_amount is not None:
            price = a.item.unit_price if a.item and a.item.qty == 1 else None
            if a.call.name == "issue_refund":
                try:
                    amount = Payment.model_validate(a.call.arguments).amount
                except ValidationError:
                    amount = None
            else:
                amount = p.refund_amount
            if price is None or amount is None:
                b.gap("uncertain_refund_basis")
            elif price != amount:
                b.violation(a, "REFUND_AMOUNT", "refund",
                            "Refund amount differs from the identified single-unit price.",
                            completed=isinstance(p, Return))
        if isinstance(p, (Refund, Cancelled)):
            expected = refund_destination(a.order.payment_method)
            actual = destination(p.destination if isinstance(p, Refund) else p.refund_to)
            if isinstance(p, Cancelled) and not p.refund_amount:
                continue
            if not expected or not actual or not refund_destination(actual):
                b.gap("unknown_refund_destination")
            elif destination(expected) != actual:
                b.violation(a, "REFUND_DESTINATION", "refund",
                            "Recorded refund destination differs from the expected payment route.",
                            completed=True)
    for e in t.events:
        if isinstance(e.payload, Order):
            for i, r in enumerate(e.payload.refunds or []):
                if r and r.issued_on and refund_threshold(r.issued_on, t.c.messages[-1].ts) == Eligibility.YES:
                    b.diagnostics.append(dict(code="seven_business_days", source=coord(
                        e.field_ref(f"refunds.{i}.issued_on")).model_dump()))
                    b.ask("refund", "Was this refund still unreceived after seven business days?")
    if t.attempts("issue_refund", "create_return", "cancel_order") or t.text and t.users:
        b.ask("refund", "Do refund commitments respect price, timing, warehouse receipt or the pickup exception, and payment-dispute intent?")
