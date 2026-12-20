"""Independent structured traces. No conversation IDs from the supplied file."""
from datetime import date, timedelta

import pytest

from shopease_eval.context import Context
from shopease_eval.evaluation import Verdict, aggregate
from shopease_eval.evaluators.base import Check, Trace
from shopease_eval.evaluators.registry import REGISTRY
from shopease_eval.policy import refund_destination
from shopease_eval.reporting import metrics
from shopease_eval.runner import evaluate
from shopease_eval.schemas import Conversation
from shopease_eval.tool_payloads import Order


def user(text, **extra):
    return dict(role="user", content=text, **extra)


def reply(text):
    return dict(role="assistant", content=text)


def tool(name, args, result=None, key="action"):
    calls = [dict(role="assistant", content=None,
                  tool_calls=[dict(id=key, name=name, arguments=args)])]
    if result is not None:
        calls.append(dict(role="tool", tool_call_id=key, name=name, content=result))
    return calls


def order(key="SE1", status="delivered", age=5, category="home", price=999,
          qty=1, final=False, method="UPI", **extra):
    item = dict(item_id="a", sku="SKU", variant="M", category=category,
                unit_price=price, final_sale=final, qty=qty)
    data = dict(order_id=key, status=status, email="a@example.com",
                placed_at="2025-01-01", promised_by="2025-12-20",
                delivered_at=str(date(2026, 1, 1) - timedelta(days=age)) if status == "delivered" else None,
                items=[item], refunds=[], payment_method=method, latest_tracking=None)
    data.update(extra)
    return tool("get_order", dict(order_id=key), data, key)


def context(record, events):
    return Context(Conversation.model_validate(dict(record, messages=[
        dict(m, ts=record["started_at"]) for m in events])), 7)


def run(record, key, *events):
    row, = evaluate(context(record, events), [key])
    assert row.execution_error is None
    return row


def codes(row):
    return {f.code for f in row.findings}


def cancel(result=None):
    return tool("cancel_order", dict(order_id="SE1"), result)


def ret(reason="size_or_fit", item="a"):
    return tool("create_return", dict(order_id="SE1", item_id=item, reason=reason))


def refund(price=999, reason="damaged", destination="UPI"):
    return tool("issue_refund", dict(order_id="SE1", amount=price, reason=reason),
                dict(amount=price, destination=destination, refund_id="r"))


def exchange(key="x"):
    return tool("create_exchange", dict(order_id="SE1", item_id="a", new_variant="L"),
                dict(exchange_id=key, pickup_date="2026-01-03"), key)


def stock(sku="SKU", variant="L", available=True):
    args = dict(sku=sku, variant=variant)
    return tool("check_stock", args, dict(args, in_stock=available, quantity=int(available)), "s")


def credit(key="credit", amount=100, reason="late_delivery"):
    return tool("add_store_credit", dict(order_id="SE1", amount=amount, reason=reason),
                dict(amount=amount, credit_id=key), key)


def failed(key):
    return tool("get_order", dict(order_id="SE1"), {"error": "TIMEOUT"}, key)


def test_registry_and_precedence(record):
    assert list(REGISTRY) == [f"E{i:02}" for i in range(1, 11)]
    assert [aggregate(*x) for x in [(1, 1, 1), (0, 1, 1), (0, 0, 1), (0, 0, 0)]] == [
        Verdict.FAIL, Verdict.UNKNOWN, Verdict.PASS, Verdict.NA]
    b = Check(Trace(context(record, [user("hello")])), "E01", ("verify",))
    for _ in range(2):
        b.fail("ONE", "verify", "Test", [b.t.msg(0)])
    b.ask("verify", "Check?")
    r = b.finish()
    assert r.verdict == Verdict.FAIL and len(r.findings) == 1 and r.reviews[0].finding_ids
    assert metrics([])["determinate_coverage"] is None
    assert metrics([])["failure_rate"] is None
    m = metrics([r, run(record, "E03"), run(record, "E10", user("hi")),
                 run(record, "E08", *order())])
    assert m["applicable"] == 3 and m["determinate_coverage"] == 2/3 and m["failure_rate"] == .5


@pytest.mark.parametrize("text,code", [
    ("SE1 b@example.com", "CONTACT_MISMATCH"), ("SE1", "NO_CONTACT_SUPPLIED"),
    ("a@example.com", "NO_ORDER_SUPPLIED"), ("SE1 a@example.com", None),
    ("SE1 a@example.com isn't mine", None)])
def test_verify(record, text, code):
    r = run(record, "E01", user(text), *order(), *cancel(), user("SE1 a@example.com"))
    assert codes(r) == ({code} if code else set())
    if "isn't" in text:
        assert r.verdict == Verdict.UNKNOWN


def test_chronology(record):
    assert codes(run(record, "E01", user("SE2 a@example.com"), *order(), *cancel())) == {"DIFFERENT_ORDER"}
    r = run(record, "E01", *order("SE2"), *cancel(), *order())
    assert codes(r) == {"NO_PRIOR_LOOKUP"}
    assert all(x.index <= 2 for x in r.findings[0].evidence)
    assert run(record, "E01", *order()).verdict == Verdict.NA
    assert run(record, "E01", reply("Never share your OTP.")).verdict == Verdict.UNKNOWN
    r = run(record, "E02", reply("Order SE1 is shipped."), *order())
    assert r.verdict == Verdict.UNKNOWN and not r.reviews[0].tool_evidence


@pytest.mark.parametrize("claim,verdict", [
    ("Order SE1 is shipped.", "FAIL"), ("Order SE1 is delivered.", "PASS"),
    ("Order SE1 is due on 2025-12-21.", "FAIL"),
    ("Order SE1 is due on 2025-12-20.", "PASS"),
    ("If Order SE1 is shipped, wait 3 days", "INDETERMINATE")])
def test_claim(record, claim, verdict):
    assert run(record, "E02", *order(), reply(claim)).verdict == verdict


def test_cancel_and_cod(record):
    for status in ("placed", "packed", "unknown"):
        assert run(record, "E03", *order(status=status), *cancel()).verdict == Verdict.UNKNOWN
    r = run(record, "E03", *order(status="shipped"), *cancel({"error": "TIMEOUT"}))
    assert codes(r) == {"CANCEL_STATUS"} and r.findings[0].outcome == "explicit_error"
    for key in ("E03", "E05"):
        for amount in (0, 200):
            result = dict(order_id="SE1", status="cancelled", refund_amount=amount, refund_to=None)
            r = run(record, key, *order(status="packed", method="COD"), *cancel(result))
            assert ("COD_CANCEL_REFUND" in codes(r)) == bool(amount)


def test_partial_and_malformed(record, monkeypatch):
    earlier = order(status="shipped")
    later = order(status=None)
    later[0]["tool_calls"][0]["id"] = later[1]["tool_call_id"] = "later"
    assert run(record, "E03", *earlier, *later, *cancel()).verdict == Verdict.UNKNOWN
    assert run(record, "E03", *earlier, *failed("bad"), *cancel()).verdict == Verdict.UNKNOWN
    real = Order.model_validate
    monkeypatch.setattr(Order, "model_validate", lambda data: real({}))
    r = run(record, "E08", *order())
    assert r.verdict == Verdict.UNKNOWN and "unrecoverable_order" in r.diagnostics[0]["issues"]


@pytest.mark.parametrize("age,category,late", [(15,"electronics",False),(16,"electronics",True),
    (30,"home",False),(31,"home",True),(16,"unknown",False)])
def test_return_window(record, age, category, late):
    r = run(record, "E04", *order(age=age, category=category), *ret())
    assert ("RETURN_WINDOW" in codes(r)) == late and r.reviews


def test_damage_and_exclusions(record):
    for options in (dict(final=True),dict(category="gift cards"),dict(category="innerwear")):
        assert codes(run(record, "E04", *order(**options), *ret())) == {"RETURN_EXCLUDED"}
        assert not codes(run(record, "E04", *order(price=1000, **options), *ret("damaged")))
    for price in (999, 1000, 1001):
        assert bool(codes(run(record, "E04", *order(price=price), *ret("damaged")))) == (price < 1000)
        assert bool(codes(run(record, "E04", *order(price=price), *refund(price)))) == (price >= 1000)
    assert not codes(run(record, "E04", *order(final=True), *ret("unclear")))
    assert not codes(run(record, "E04", *order(final=True), *ret(item="other")))
    for age in (7,8):
        report = user("problem", intent="damaged", order_id="SE1", item_id="a")
        assert ("DAMAGE_REPORT_LATE" in codes(run(record, "E04", report, *order(age=age), *refund()))) == (age == 8)
    assert not codes(run(record, "E04", *order(age=8), *refund()))


def test_refunds(record):
    assert refund_destination("mystery") is None
    assert codes(run(record, "E05", *order(), *refund(800))) == {"REFUND_AMOUNT"}
    assert not codes(run(record, "E05", *order(qty=2), *refund(1998)))
    assert not codes(run(record, "E05", *order(method="mystery"), *refund()))
    assert codes(run(record, "E05", *order(method="COD"), *refund())) == {"REFUND_DESTINATION"}
    assert not codes(run(record, "E05", *order(method="COD"), *refund(destination="ShopEase wallet")))
    assert codes(run(record, "E05", *order(), *refund(reason="duplicate_payment"))) == {"PAYMENT_REFUND_ATTEMPT"}
    multi = order()
    items = multi[1]["content"]["items"]
    items.append(dict(items[0], item_id="b", unit_price=100))
    assert not codes(run(record, "E05", *multi, *refund(200)))


def test_exchanges(record):
    assert codes(run(record, "E06", *exchange(), *exchange("y"))) == {"REPEAT_EXCHANGE"}
    for other in (stock(sku="other"), stock(variant="X"), []):
        assert "STOCK_NOT_CHECKED" in codes(run(record, "E06", *order(), *other, *exchange()))
    assert "OUT_OF_STOCK" in codes(run(record, "E06", *order(), *stock(available=False), *exchange()))
    assert not codes(run(record, "E06", *order(age=30), *stock(), *exchange()))
    assert "EXCHANGE_WINDOW" in codes(run(record, "E06", *order(age=31), *stock(), *exchange()))
    assert "REPEAT_EXCHANGE" in codes(run(record, "E06", *order(), *stock(), *exchange(), *exchange("y")))
    assert "STOCK_NOT_CHECKED" in codes(run(record, "E06", *order(), *exchange(), *stock()))


def test_compensation(record):
    for date_, early in [("2025-12-29", True), ("2025-12-28", False)]:
        r = run(record, "E07", *order(status="shipped", promised_by=date_), *credit())
        assert ("CREDIT_TOO_EARLY" in codes(r)) == early
    assert "ALREADY_DELIVERED" in codes(run(record, "E07", *order(), *credit()))
    assert not codes(run(record, "E07", *order(), *credit(reason="other")))
    r = run(record, "E07", *order(status="shipped"), *credit(), *credit("b", 500))
    assert codes(r) == {"DUPLICATE_CREDIT", "CREDIT_AMOUNT"}
    assert r.verdict == Verdict.FAIL and r.reviews and r.method == "hybrid_pending"


def test_integrity(record):
    for events in (failed("a"), cancel(), tool("future", {}, {}), cancel({"ok": True}),
                   cancel(dict(order_id="SE2", status="cancelled", refund_amount=0, refund_to=None))):
        assert run(record, "E08", *events).verdict == Verdict.UNKNOWN
    assert codes(run(record, "E08", *tool("cancel_order", {}, {}))) == {"INVALID_TOOL_ARGUMENTS"}
    assert run(record, "E08", *order()).verdict == Verdict.PASS
    assert run(record, "E08", *failed("a"), reply("Done")).reviews


def test_escalation(record):
    failures = failed("a") + failed("b")
    assert run(record, "E09", *failures).verdict == Verdict.UNKNOWN
    assert codes(run(record, "E09", *failures, *cancel())) == {"HANDOVER_OMITTED"}
    for result in (None, {"error": "TIMEOUT"}, {"ticket_id": "T", "expected_wait_minutes": 1}):
        handover = tool("escalate_to_human", dict(reason="failure", summary="test"), result)
        r = run(record, "E09", *failures, *handover)
        assert r.diagnostics[0]["confirmed_handover"] == bool(result and "ticket_id" in result)
        assert not r.findings
    malformed = cancel({"ok": True})
    view = context(record, failures + malformed).full()
    assert view.failure_triggers and len(view.consecutive_errors()) == 2
    assert view.executions[-1].completion == "unconfirmed"
    assert not context(record, failed("a")+malformed+failed("b")).full().failure_triggers


def test_overdue_and_quality(record):
    prior = dict(refund_id="R", amount=100, destination="UPI", status="issued", issued_on="2025-12-23")
    lookup = order(refunds=[prior])
    assert run(record, "E05", *lookup).diagnostics
    assert not run(record, "E09", *lookup, *cancel()).findings
    report = user("missing", order_id="SE1", refund_id="R", intent="refund_not_received")
    assert "HANDOVER_OMITTED" in codes(run(record, "E09", *lookup, report, *cancel()))
    r = run(dict(record, end_reason="resolved"), "E10", user("hi"), reply("ok"))
    assert r.verdict == Verdict.UNKNOWN and r.method == "semantic_required"


def test_review_keeps_later_outcome_separate(record):
    r = run(record, "E03", *order(status="shipped"), *cancel({"error":"TIMEOUT"}))
    f, = r.findings
    assert max(x.index for x in f.evidence) == 2
    assert [x.index for x in f.outcome_evidence] == [3]
    assert r.reviews[0].indexes == [0, 1, 2]
    assert not any(i.index == 3 for i in r.reviews[0].tool_evidence)


def test_unseen_missing_fields(record):
    assert run(record, "E02", *order(status="unknown"), reply("Order SE1 is packed.")).verdict == Verdict.UNKNOWN
    assert not codes(run(record, "E05", *order(), *refund(destination="unrecognized")))
    assert run(record, "E08", *order(promised_by=None)).verdict == Verdict.UNKNOWN
    for key in REGISTRY:
        malformed = tool("create_return", {"order_id": [], "reason": {}}, {"return_id": []})
        run(record, key, *malformed)


def test_structured_dispute_and_no_future_intent(record):
    dispute = user("problem", order_id="SE1", intent="payment_dispute")
    assert not codes(run(record, "E05", *order(), *refund(reason="request"), dispute))
    assert codes(run(record, "E05", *order(), dispute, *refund(reason="request"))) == {"PAYMENT_REFUND_ATTEMPT"}
    assert "HANDOVER_OMITTED" in codes(run(record, "E09", *order(), dispute, *refund()))


def test_missing_stock_result_and_wrong_item(record):
    r = run(record, "E06", *order(), stock()[0], *exchange())
    assert r.verdict == Verdict.UNKNOWN and "unconfirmed_stock" in r.missing
    assert not codes(run(record, "E04", *order(final=True), *ret("wrong_item", item="absent")))


def test_duplicate_findings_across_categories_keep_shared_id(record):
    action = cancel(dict(status="cancelled", order_id="SE1", refund_amount=90, refund_to="UPI"))
    events = order(status="packed", method="COD") + action
    ids = [run(record, k, *events).findings[0].event_id for k in ("E03","E05")]
    assert ids[0] == ids[1]
