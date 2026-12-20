from datetime import date, timedelta

import pytest

from shopease_eval import policy as p
from shopease_eval.temporal import business_days, calendar_days, local_date

START = date(2026, 1, 2)


def test_deadline():
    for day, state in [(1, "ineligible"), (5, "ineligible"), (8, "ineligible"), (9, "eligible")]:
        assert p.late_threshold("2026-11-05", date(2026, 11, day)) == state
    assert p.days_past_promised("2026-11-05", "2026-11-01") == -4
    for bad in (None, "invalid"):
        assert p.late_threshold(bad, START) == "unknown"
    assert p.late_threshold("2026-11-05", "2026-11-08T18:29:59Z") == "ineligible"
    assert p.late_threshold("2026-11-05", "2026-11-08T18:30:00Z") == "eligible"
    assert p.refund_threshold("2026-11-05", "2026-11-01") == "unknown"


@pytest.mark.parametrize("fn,days,args", [
    (p.ordinary_return, 30, ("apparel",)), (p.ordinary_return, 15, ("Electronics",)),
    (p.damage_window, 7, ()), (p.exchange_window, 30, ()),
])
def test_inclusive(fn, days, args):
    assert fn(START, START + timedelta(days), *args) == "eligible"
    assert fn(START, START + timedelta(days + 1), *args) == "ineligible"
    assert fn(START, START - timedelta(1), *args) == "unknown"


def test_late_and_refund():
    assert p.late_threshold(START, "2026-01-05") == "ineligible"
    assert p.late_threshold(START, "2026-01-06") == "eligible"
    assert business_days(START, "2026-01-04") == 0
    assert business_days(START, "2026-01-13") == 7
    assert p.refund_threshold(START, "2026-01-12") == "ineligible"
    assert p.refund_threshold(START, "2026-01-13") == "eligible"
    assert p.refund_threshold(None, START) == "unknown"


def test_zone():
    assert local_date("2026-01-01T18:30:00Z") == START
    assert calendar_days("2026-01-01T18:29:59Z", START) == 1
    for x in (None, "bad", "2026-02-30", "2026-01-01T00:00:00"):
        assert calendar_days(x, START) is None and business_days(x, START) is None
