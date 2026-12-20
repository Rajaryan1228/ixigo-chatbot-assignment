"""ShopEase policy check for exchanges."""

from .base import Check, coord
from ..policy import Eligibility, exchange_window
from ..tool_payloads import Exchange, Stock


def evaluate(b: Check):
    """Check exchange eligibility and variant availability using prior evidence."""
    t = b.t
    for a in t.attempts("create_exchange"):
        item = a.item
        variant = a.call.arguments.get("new_variant")
        b.ask("exchange", "Same product and different size or colour? Check prior history and return offer if unavailable.")
        if isinstance(a.event.payload, Exchange):
            history = a.prior.history("create_exchange", a.order_id, a.call.arguments["item_id"]) or []
            if not history:
                b.gap("earlier_exchange_history_unknown")
            for prev in history:
                if prev.payload.exchange_id != a.event.payload.exchange_id:
                    b.violation(a, "REPEAT_EXCHANGE", "exchange", "Two distinct exchange IDs for this item.",
                                [coord(r) for r in prev.sources], completed=True)
                    break
        if not item or not item.sku or not isinstance(variant, str) or not variant.strip():
            b.gap("unknown_exchange_identity")
            continue
        window = exchange_window(a.order.delivered_at, a.ref.timestamp)
        if window == Eligibility.NO:
            b.violation(a, "EXCHANGE_WINDOW", "exchange", "Exchange attempted beyond 30 calendar days.")
        elif window == Eligibility.UNKNOWN:
            b.gap("missing_exchange_date")
        checks = [e for e in a.prior.executions if any(
            c.name == "check_stock" and c.arguments.get("sku") == item.sku
            and c.arguments.get("variant") == variant for _, c in e.calls)]
        if not checks:
            b.violation(a, "STOCK_NOT_CHECKED", "exchange",
                        "No preceding stock call for the requested SKU and variant.")
        elif not isinstance(checks[-1].payload, Stock):
            b.gap("unconfirmed_stock")
        elif not checks[-1].payload.in_stock:
            b.violation(a, "OUT_OF_STOCK", "exchange", "Exchange attempted against unavailable stock.",
                        [coord(r) for r in checks[-1].sources])
        else:
            b.proof.extend(coord(r) for r in checks[-1].sources)
    if not b.questions and (t.attempts("check_stock") or t.text and t.users):
        b.ask("exchange", "Was an exchange requested and, if stock was unavailable, was a return offered?")
