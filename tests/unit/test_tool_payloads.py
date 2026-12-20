import pytest

from shopease_eval.context import Context
from shopease_eval.schemas import Conversation, ToolCall
from shopease_eval.tool_payloads import TOOLS, validate_payload


@pytest.mark.parametrize("name", sorted(TOOLS))
def test_malformed(name):
    p, errors = validate_payload(ToolCall(id="x", name=name, arguments={}), {})
    assert p is None and "invalid_arguments" in errors and len(errors) > 1


def test_credit(trace):
    a, b = trace["messages"]
    a["tool_calls"][0].update(name="add_store_credit",
                              arguments=dict(order_id="SE1", reason="late", amount=100))
    b["name"] = "add_store_credit"
    for body, state, known in [({"error": "TIMEOUT"}, "explicit_error", False),
                               ({"amount": 100}, "no_explicit_error", False),
                               ({"amount": 99, "credit_id": "X"}, "no_explicit_error", False),
                               ({"amount": 100, "credit_id": "X"}, "no_explicit_error", True)]:
        b["content"] = body
        view = Context(Conversation.model_validate(trace), 1).full()
        assert view.executions[0].outcome == state
        assert bool(view.actions()) == known
        if not known and state != "explicit_error":
            assert view.actions(False)[0].diagnostics


def test_bad_date():
    call = ToolCall(id="r", name="create_return", arguments=dict(order_id="a", item_id="b", reason="size"))
    assert validate_payload(call, dict(return_id="r", pickup_date=0)) == (None, ["invalid_date.pickup_date"])
