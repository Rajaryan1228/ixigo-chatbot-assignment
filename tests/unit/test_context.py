import pytest

from shopease_eval.context import Context, Identity, Outcome
from shopease_eval.schemas import Conversation


def build(record, messages):
    return Context(Conversation.model_validate(dict(record, messages=[
        dict(m, ts=record["started_at"]) for m in messages])), 8)


def user(text):
    return dict(role="user", content=text)


def pair(key, name, args, result):
    return [dict(role="assistant", content=None, tool_calls=[
        dict(id=key, name=name, arguments=args)]),
        dict(role="tool", tool_call_id=key, name=name, content=result)]


def lookup(key="SE1"):
    items = [dict(item_id=i, sku="sku" + i, category="home", variant="red",
                  qty=1, final_sale=False, unit_price=200) for i in ("A", "B")]
    return pair(key, "get_order", dict(order_id=key), dict(
        order_id=key, items=items, email="a@example.com", phone="+91-00000-12345",
        promised_by="2026-01-01", placed_at="2025-12-01", delivered_at=None,
        refunds=[], latest_tracking=None, status="packed", payment_method="UPI"))


def test_visibility_and_late_contact(record):
    ctx = build(record, [user("SE1"), *lookup(), dict(role="assistant", content="Packed"),
                         user("A@EXAMPLE.COM")])
    assert ctx.before(2).snapshot("SE1") is None
    assert ctx.before(2).executions[0].outcome == Outcome.MISSING
    assert ctx.before(3).verification("SE1").state == Identity.INSUFFICIENT
    assert ctx.full().verification("SE1").state == Identity.MATCH
    assert {r.index for r in ctx.full().verification("SE1").sources} == {0, 1, 2, 4}


@pytest.mark.parametrize("text,state", [
    ("SE1 b@example.com", "mismatch"), ("SE1", "insufficient"),
    ("a@example.com", "insufficient"), ("SE1 +91 00000 12345", "verified"),
    ("SE1 0000012345", "mismatch"), ("SE1 SE2 a@example.com", "ambiguous"),
    ("SE1 b@example.com a@example.com", "ambiguous"),
])
def test_contacts(record, text, state):
    assert build(record, [user(text), *lookup()]).full().verification("SE1").state == state


def test_orders_items_updates(record):
    cancel = pair("c", "cancel_order", dict(order_id="SE1"),
                  dict(order_id="SE1", status="cancelled", refund_amount=200, refund_to="UPI"))
    ctx = build(record, [user("SE1 a@example.com"), *lookup(), user("SE2"),
                         *lookup("SE2"), *cancel])
    end = ctx.full()
    assert end.verification("SE1").state == "verified"
    assert end.verification("SE2").state == "insufficient"
    assert ctx.before(7).status("SE1")[0] == end.status("SE2")[0] == "packed"
    assert end.status("SE1")[0] == "cancelled"
    assert [i.item_id for i in end.snapshot("SE1").payload.items] == ["A", "B"]
    assert end.history("create_exchange", "SE1", "B") is None
    assert end.history("add_store_credit", "SE2") is None
    assert end.history("cancel_order", "SE1")[0].position == 7


def test_ambiguous(record):
    a, b = lookup()
    for events in ([a, b, b], [a, a, b], [b, a], [a, dict(b, name="wrong")], [b]):
        ctx = build(record, events)
        e, = ctx.full().executions
        assert e.outcome == "ambiguous" and e.payload is None and e.diagnostics
    assert build(record, [a, b, b]).before(2).snapshot("SE1").position == 1


def test_streak_stock_and_unknown(record):
    args = dict(sku="S", variant="red")
    stock = pair("s", "check_stock", args, dict(args, quantity=1, in_stock=True))
    failed = [m for key in ("a", "b") for m in pair(key, "get_order",
              dict(order_id="SE1"), dict(error="TIMEOUT"))]
    ctx = build(record, failed + stock + pair("n", "new_tool", {}, {"extra": 3}))
    assert [e.error for e in ctx.before(4).consecutive_errors()] == ["TIMEOUT"] * 2
    assert not ctx.full().consecutive_errors()
    assert ctx.before(5).stock("S", "red") is None
    assert ctx.full().stock("S", "red").payload.in_stock
    assert ctx.full().stock("X", "red") is None and ctx.full().stock("S", "blue") is None
    assert ctx.full().actions(False)[0].results[0][1] == {"extra": 3}


def test_conflicting_date(record):
    a, b = lookup()
    b["content"]["delivered_at"] = "2027-01-01"
    e, = build(record, [a, b]).full().executions
    assert e.payload.delivered_at is None and "invalid_date.delivered_at" in e.diagnostics
    assert e.payload.status == "packed"


def test_conflicting_snapshot(record):
    a, b = lookup()
    a["tool_calls"][0]["id"] = b["tool_call_id"] = "later"
    b["content"]["email"] = "b@example.com"
    ctx = build(record, [user("SE1 a@example.com"), *lookup(), a, b])
    assert ctx.before(4).verification("SE1").state == "verified"
    assert ctx.full().verification("SE1").category == "conflicting"


def test_order_switch(record):
    ctx = build(record, [user("SE1"), *lookup(), user("SE2"), user("a@example.com"),
                         *lookup("SE2")])
    assert ctx.full().verification("SE1").state == "insufficient"
    assert ctx.full().verification("SE2").state == "verified"


def test_email_local_part_is_not_an_order(record):
    ctx = build(record, [user("SE1@example.com"), *lookup()])
    assert ctx.full().verification("SE1").state == "insufficient"


@pytest.mark.parametrize("text", [
    "SE1 a@example.com is not my email", "Please contact the seller at a@example.com",
    '"a@example.com"', "I saw a@example.com on the receipt", "Not mine: a@example.com",
    "My friend uses a@example.com", "The courier called from +91-00000-12345",
])
def test_incidental(record, text):
    view = build(record, [user("SE1"), *lookup(), user(text)]).full()
    v = view.verification("SE1")
    assert v.state in {"ambiguous", "insufficient"}
    assert 3 in {r.index for r in v.sources} and view.messages[3].content == text


def test_requested_contact(record):
    ask = dict(role="assistant", content="Please confirm your email for this order")
    ctx = build(record, [user("SE1"), *lookup(), ask, user("My email is a@example.com"),
                         user("My email is b@example.com")])
    assert ctx.before(4).verification("SE1").state == "insufficient"
    assert ctx.before(5).verification("SE1").state == "verified"
    assert ctx.full().verification("SE1").state == "ambiguous"


def failed(key):
    return pair(key, "get_order", {"order_id": "SE1"}, {"error": "TIMEOUT"})


def test_pending_history(record):
    ctx = build(record, [*failed("a"), *failed("b"), *lookup()])
    assert len(ctx.before(5).consecutive_errors()) == 2
    assert ctx.before(5).executions[-1].outcome == Outcome.MISSING
    assert not ctx.full().consecutive_errors()
    trigger, = ctx.full().failure_triggers
    assert [r.index for r in trigger] == [1, 3]
    assert not ctx.before(3).failure_triggers
    assert ctx.before(4).failure_triggers == ctx.before(5).failure_triggers


def test_missing_and_ambiguous_history(record):
    events = [*failed("a"), *failed("b")]
    missing = build(record, events + failed("c")[:1]).full()
    assert len(missing.consecutive_errors()) == 2
    assert len(missing.failure_triggers) == 1
    for tail in ([events[-1]], [*lookup(), lookup()[1]]):
        view = build(record, events + tail).full()
        assert view.executions[-1].outcome == Outcome.AMBIGUOUS
        assert len(view.failure_triggers) == 1
        assert not view.consecutive_errors()


def test_interleaved_failures(record):
    a, b = failed("a"), failed("b")
    view = build(record, [a[0], b[0], b[1], a[1]]).full()
    assert [r.call_id for r in view.failure_triggers[0]] == ["b", "a"]
    split = build(record, [*a, *lookup(), *b]).full()
    assert len(split.consecutive_errors()) == 1 and not split.failure_triggers


def test_partial_date(record):
    a, b = lookup()
    b["content"]["delivered_at"] = "invalid"
    view = build(record, [user("SE1 a@example.com"), a, b]).full()
    assert view.status("SE1")[0] == "packed"
    e = view.snapshot("SE1")
    assert e.payload.delivered_at is None and e.payload.items[0].unit_price == 200
    assert view.verification("SE1").state == "verified"
    assert e.results[0][1]["delivered_at"] == "invalid"
    assert e.field_ref("items.0.unit_price").path == "content.items.0.unit_price"


def test_partial_item(record):
    a, b = lookup()
    del b["content"]["latest_tracking"]
    b["content"]["items"][0].update(unit_price="bad", final_sale="false")
    e, = build(record, [a, b]).full().executions
    assert e.payload is not None and e.payload.latest_tracking is None
    first, second = e.payload.items
    assert first.unit_price is None and first.final_sale is None and first.item_id == "A"
    assert second.unit_price == 200 and "invalid_result.items.0.unit_price" in e.diagnostics


def test_unreliable_order(record):
    a, b = lookup()
    for update in ({"order_id": "SE2"}, {"error": "TIMEOUT"}, {"order_id": None}):
        view = build(record, [a, dict(b, content=dict(b["content"], **update))]).full()
        assert view.snapshot("SE1") is None and view.snapshot("SE2") is None
        assert not view.actions()


def test_partial_rows_and_export(record):
    from shopease_eval.inspection import inspect_prefix

    a, b = lookup()
    body = b["content"]
    body["items"][0] = {"unit_price": -1}
    body["refunds"] = [{"refund_id": "r", "issued_on": "bad", "amount": 30,
                        "destination": "wallet", "status": "pending"}]
    body.pop("phone")
    body.pop("promised_by")
    view = build(record, [user("SE1 my email address is a@example.com"), a, b]).full()
    assert view.verification("SE1").state == "verified"
    event, = view.executions
    assert event.payload.items[0] is None
    assert event.payload.items[1].item_id == "B"
    assert event.payload.refunds[0].issued_on is None
    assert event.payload.refunds[0].amount == 30
    assert event.payload.promised_by is None
    facts = inspect_prefix(view)["executions"][0]["facts"]
    assert facts["items"][0] is None and facts["items"][1]["price"] == "200"
    assert facts["refunds"][0]["issued_on"] is None


def test_action_requires_unambiguous_valid_result(record):
    a, b = pair("a", "add_store_credit", dict(order_id="SE1", amount=100, reason="late"),
                dict(credit_id="ok", amount=100))
    for tail in ([b, b], [dict(b, content={"credit_id": "ok"})],
                 [dict(b, content=dict(b["content"], error="TIMEOUT"))]):
        assert not build(record, [a, *tail]).full().actions()


def test_history_multiple_thresholds(record):
    view = build(record, [*failed("a"), *failed("b"), *failed("c"), *lookup(),
                          *failed("d"), *failed("e")]).full()
    assert [[r.index for r in refs] for refs in view.failure_triggers] == [[1, 3], [9, 11]]
