"""Typed local tool observations. Extra fields remain available to callers."""
from collections import Counter
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BeforeValidator, Field, StrictBool, ValidationError

from .schemas import Identifier, Source, ToolCall

Money = Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]
Count = Annotated[int, Field(strict=True, ge=0)]
def parse_day(value: object) -> date:
    if not isinstance(value, str):
        raise ValueError("Expected date string")
    return date.fromisoformat(value)


Day = Annotated[date, BeforeValidator(parse_day)]


class Lookup(Source):
    order_id: Identifier


class ReturnArgs(Lookup):
    item_id: Identifier
    reason: Identifier
    resolution: Literal["refund", "replacement"] | None = None


class ExchangeArgs(Lookup):
    item_id: Identifier
    new_variant: Identifier


class Payment(Lookup):
    amount: Money
    reason: Identifier


class Variant(Source):
    sku: Identifier
    variant: Identifier


class Escalation(Source):
    reason: Identifier
    summary: Identifier


class Item(Source):
    item_id: Identifier
    sku: Identifier | None
    variant: Identifier | None
    category: Identifier | None
    unit_price: Money | None
    final_sale: StrictBool | None
    qty: Count | None


class Refund(Source):
    refund_id: Identifier
    amount: Money
    destination: Identifier


class PriorRefund(Source):
    refund_id: Identifier
    amount: Money | None
    destination: Identifier | None
    status: Identifier | None
    issued_on: Day | None


class Order(Lookup):
    status: Identifier | None
    email: Identifier | None = None
    phone: Identifier | None = None
    promised_by: Day | None
    delivered_at: Day | None
    placed_at: Day | None
    payment_method: Identifier | None
    latest_tracking: str | None
    items: list[Item | None] | None
    refunds: list[PriorRefund | None] | None


class Cancelled(Lookup):
    status: Literal["cancelled"]
    refund_amount: Money
    refund_to: Identifier | None


class Return(Source):
    return_id: Identifier
    pickup_date: Day
    resolution: Literal["refund", "replacement"] | None = None
    refund_amount: Money | None = None


class Exchange(Source):
    exchange_id: Identifier
    pickup_date: Day


class Credit(Source):
    credit_id: Identifier
    amount: Money


class Stock(Variant):
    in_stock: StrictBool
    quantity: Count


class Ticket(Source):
    ticket_id: Identifier
    expected_wait_minutes: Count


TOOLS = {
    "get_order": (Lookup, Order), "cancel_order": (Lookup, Cancelled),
    "create_return": (ReturnArgs, Return), "issue_refund": (Payment, Refund),
    "check_stock": (Variant, Stock), "create_exchange": (ExchangeArgs, Exchange),
    "add_store_credit": (Payment, Credit), "escalate_to_human": (Escalation, Ticket),
}
DATES = {"issued_on", "placed_at", "delivered_at", "promised_by", "pickup_date"}


def partial_order(args: Lookup, body: dict) -> tuple[Order | None, list[str]]:
    """Isolate bad leaves on a copy. Never repair identity or change array indexes."""
    if body.get("order_id") != args.order_id:
        return None, ["conflicting_order_id"]
    clean = dict(body)
    for group in ("items", "refunds"):
        if isinstance(body.get(group), list):
            clean[group] = [dict(row) if isinstance(row, dict) else row for row in body[group]]
    issues = []
    try:
        result = Order.model_validate(clean)
    except ValidationError as exc:
        for error in exc.errors(include_input=False):
            path = error["loc"]
            field = path[-1]
            kind = "invalid_date." if field in DATES else "invalid_result."
            issues.append(kind + ".".join(map(str, path)))
            if field in ("item_id", "refund_id"):
                # An unidentifiable row cannot support item-specific facts.
                clean[path[0]][path[1]] = None
            else:
                parent = clean
                for key in path[:-1]:
                    if parent is None:
                        break
                    parent = parent[key]
                if parent is not None:
                    parent[field] = None
        try:
            result = Order.model_validate(clean)
        except ValidationError:
            return None, issues + ["unrecoverable_order"]
    items = result.items or []
    ids = Counter(i.item_id for i in items if i is not None)
    if any(n > 1 for n in ids.values()):
        issues.append("duplicate_item")
        result.items = [i if i and ids[i.item_id] == 1 else None for i in items]
    if not result.email and not result.phone:
        issues.append("missing_contact")
    return result, issues


def validate_payload(call: ToolCall, body: dict | None) -> tuple[Source | None, list[str]]:
    """Validate arguments even when no usable result exists. Never log field values."""
    if call.name not in TOOLS:
        return None, ["unknown_tool"]
    args_type, result_type = TOOLS[call.name]
    issues = []
    try:
        args = args_type.model_validate(call.arguments)
    except ValidationError:
        issues.append("invalid_arguments")
    if body is None:
        return None, issues
    if body.get("error") not in (None, False, ""):
        return None, issues + ["explicit_error"]
    if result_type is Order and not issues:
        return partial_order(args, body)
    try:
        result = result_type.model_validate(body)
    except ValidationError as exc:
        for error in exc.errors(include_input=False):
            field = error["loc"][-1]
            issues.append(("invalid_date." if field in DATES else "invalid_result.") + str(field))
        return None, issues
    if issues:
        return None, issues
    shared = args_type.model_fields.keys() & result_type.model_fields.keys()
    for key in sorted({"order_id", "sku", "variant", "amount", "resolution"} & shared):
        expected = getattr(args, key, None)
        if expected is not None and getattr(result, key, expected) != expected:
            issues.append("conflicting_" + key)
    return (None if issues else result), issues
