from decimal import Decimal

from datetime import date, timedelta

import pytest

from shopease_eval import policy as p


def test_unknown_category():
    for category in ("unknown", "new gadget", "", None):
        assert p.return_window(category) is None
        for day in (15, 16, 30, 31):
            start = date(2026, 1, 1)
            assert p.ordinary_return(start, start + timedelta(days=day), category) == "unknown"
    for category in ("home goods", "apparel", "beauty", "accessories", "footwear"):
        assert p.return_window(category) == 30
    assert p.return_window(" Electronics ") == 15


def test_sections():
    assert p.CONFIG["version"] == "3.2" and p.CONFIG["effective"] == "2026-10-01"
    assert {r["section"] for r in p.RULES.values()} == set(range(1, 13))
    assert p.RULES["handover"]["consecutive_failures"] == 2
    assert p.RULES["refund"]["business_days_from_issue"] == [5, 7]


@pytest.mark.parametrize("price,route", [
    (999, "issue_refund"), (Decimal("999.99"), "issue_refund"),
    (1000, "create_return"), (1001, "create_return"), (-1, None),
    ("NaN", None), (None, None),
])
def test_damage_route(price, route):
    assert p.damage_route(price) == route


def test_status_and_destination():
    assert p.cancellation("packed") == p.cancellation("placed") == "eligible"
    assert p.cancellation("shipped") == "ineligible"
    assert p.cancellation(None) == p.cancellation("new") == "unknown"
    for method in ("COD", "Cash on delivery", "ShopEase wallet"):
        assert p.refund_destination(method) == "ShopEase wallet"
    assert p.refund_destination("UPI") == "UPI"
    assert p.refund_destination(None) is None
    assert p.compensation_amount() == Decimal("100")
    assert p.return_window(None) is None
