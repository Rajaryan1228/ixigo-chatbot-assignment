"""ShopEase policy check for returns."""

from .base import Check
from ..policy import Eligibility, damage_route, damage_window, ordinary_return

DAMAGE = {"damaged", "damaged_on_arrival", "defective", "wrong", "wrong_item"}
ORDINARY = {"quality_not_good", "size_or_fit", "changed_mind", "ordinary", "size", "fit"}


def reason(a) -> str:
    value = a.call.arguments.get("reason")
    return value.casefold().strip().replace(" ", "_") if isinstance(value, str) else ""


def evaluate(b: Check):
    """Distinguish ordinary exclusions from damage remedies and their separate windows."""
    t = b.t
    for a in t.attempts("create_return", "issue_refund"):
        why, item = reason(a), a.item
        if why in DAMAGE:
            b.ask("damage", "Was the damage, defect or wrong item reported in time, was a photo requested and was the choice and pickup sequence respected?")
            if not item or item.qty != 1 or item.unit_price is None:
                b.gap("uncertain_item_price_or_quantity")
                continue
            # Only a structured customer report can supply the event time.
            reports = [(i, m.ts) for i, m in enumerate(a.prior.messages)
                       if m.role == "user" and getattr(m, "intent", None) in ("damaged", "defective", "wrong_item")
                       and getattr(m, "order_id", None) == a.order_id
                       and getattr(m, "item_id", None) == item.item_id]
            window = damage_window(a.order.delivered_at, reports[0][1]) if reports else Eligibility.UNKNOWN
            if window == Eligibility.NO:
                b.violation(a, "DAMAGE_REPORT_LATE", "damage",
                            "First structured damage report exceeds seven days.", [t.msg(reports[0][0])])
            elif window == Eligibility.UNKNOWN:
                b.gap("unconfirmed_damage_report_time")
            if damage_route(item.unit_price) != a.call.name:
                b.violation(a, "DAMAGE_ROUTE", "damage",
                            "Declared damage action conflicts with the single-item price threshold.")
        elif a.call.name == "create_return":
            b.ask("return", "Is this an ordinary return or exception, and are condition, packaging, tags and accessories satisfied?")
            if why not in ORDINARY or not item:
                b.gap("unknown_return_reason_or_item")
                continue
            window = ordinary_return(a.order.delivered_at, a.ref.timestamp, item.category)
            if window == Eligibility.NO:
                b.violation(a, "RETURN_WINDOW", "return", "Ordinary return attempted beyond the category window.")
            elif window == Eligibility.UNKNOWN:
                b.gap("unknown_return_window")
            category = (item.category or "").casefold().replace("_", " ").strip()
            if item.final_sale or category in {"innerwear", "gift card", "gift cards"}:
                b.violation(a, "RETURN_EXCLUDED", "return", "Ordinary return attempted for an excluded item.")
            elif item.final_sale is None:
                b.gap("unknown_final_sale")
        elif why not in {"duplicate_payment", "payment_dispute"}:
            b.ask("damage", "Did the direct refund qualify for the damaged-item exception?")
    if t.users and t.text and not b.questions:
        b.ask("return", "Was a return or damage remedy requested, and was the correct route offered?")
