"""Threshold questions only. Callers supply the relevant dated evidence."""
import hashlib
import json
import re
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from importlib.resources import files

from .temporal import DateInput, business_days, calendar_days, days_past_promised

_RAW = files(__package__).joinpath("policy_v3_2.json").read_bytes()
CONFIG_HASH = hashlib.sha256(_RAW).hexdigest()
CONFIG = json.loads(_RAW)
RULES = CONFIG["rules"]


class Eligibility(StrEnum):
    YES = "eligible"
    NO = "ineligible"
    UNKNOWN = "unknown"


def decision(value: bool | None) -> Eligibility:
    """Preserve missing facts as uncertainty rather than failed eligibility."""
    if value is None:
        return Eligibility.UNKNOWN
    return Eligibility.YES if value else Eligibility.NO


STANDARD_CATEGORIES = {
    "apparel", "clothing", "footwear", "home", "home goods", "beauty",
    "beauty products", "accessories", "innerwear", "gift card", "gift cards",
}


def return_window(category: str | None) -> int | None:
    """Time only. Exclusions such as innerwear are separate policy questions."""
    key = (category or "").strip().casefold()
    if key == "electronics":
        return RULES["return"]["electronics"]
    if key not in STANDARD_CATEGORIES:
        return None
    return RULES["return"]["days"]


def within(start: DateInput, at: DateInput, limit: int | None) -> Eligibility:
    days = calendar_days(start, at)
    return decision(days <= limit if days is not None and limit is not None else None)


def ordinary_return(start: DateInput, at: DateInput, category: str | None) -> Eligibility:
    return within(start, at, return_window(category))


def damage_window(start: DateInput, at: DateInput) -> Eligibility:
    return within(start, at, RULES["damage"]["days"])


def exchange_window(start: DateInput, at: DateInput) -> Eligibility:
    return within(start, at, RULES["exchange"]["days"])


def damage_route(price: Decimal | int | str | None) -> str | None:
    """Use the lower-price remedy only below the threshold. Equality takes the other route."""
    rule = RULES["damage"]
    try:
        value = Decimal(str(price))
    except InvalidOperation:
        return None
    if not value.is_finite() or value < 0:
        return None
    return rule["below" if value < Decimal(rule["threshold_inr"]) else "otherwise"]


def cancellation(status: str | None) -> Eligibility:
    state = (status or "").strip().casefold()
    if state in RULES["cancel"]["allowed"]:
        return Eligibility.YES
    return decision(False if state in {"shipped", "delivered", "returned", "cancelled"} else None)


def refund_destination(method: str | None) -> str | None:
    if not method or not method.strip():
        return None
    if method.strip().casefold() in RULES["refund"]["wallet_methods"]:
        return "ShopEase wallet"
    if re.fullmatch(r"UPI|(?:credit|debit) card(?: ending [0-9]{4})?", method.strip(), re.I):
        return method.strip()
    return None


def late_threshold(promised: DateInput, at: DateInput) -> Eligibility:
    """Require strictly more than the configured delay before compensation applies."""
    days = days_past_promised(promised, at)
    return decision(None if days is None else days > RULES["late"]["more_than_days"])


def compensation_amount() -> Decimal:
    return Decimal(RULES["late"]["offer_inr"])


def refund_threshold(issued: DateInput, at: DateInput) -> Eligibility:
    """Check elapsed weekdays since issuance. Timing alone cannot prove nonreceipt."""
    days = business_days(issued, at)
    return decision(None if days is None else days >= RULES["refund"]["business_days_from_issue"][1])
