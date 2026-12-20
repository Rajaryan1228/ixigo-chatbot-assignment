import json

from shopease_eval.context import Context
from shopease_eval.inspection import inspect_prefix
from shopease_eval.privacy import mask
from shopease_eval.schemas import Conversation


def test_recursive():
    data = {"nested": [{"customer_name": "Private", "password": "xyz",
                        "detail": "a@example.com", "other": "+91-98765-43210"}]}
    assert set(mask(data)["nested"][0].values()) == {"[redacted]"}


def test_private_trace(trace):
    trace["conversation_id"] = "customer@example.com"
    trace["messages"][0]["tool_calls"][0]["arguments"]["password"] = "secret"
    trace["messages"][1]["content"]["name"] = "Private"
    output = json.dumps(inspect_prefix(Context(Conversation.model_validate(trace), 1).full()))
    assert all(x not in output for x in ("customer@", "secret", "Private", "future"))


def test_mask_code_alongside_order_in_reply():
    from pathlib import Path
    from shopease_eval.judges.privacy import project, VERSION

    c = Conversation.model_validate_json(Path("tests/fixtures/basic.jsonl").read_text().splitlines()[0])
    c.messages[1].content = "Share your OTP and order ID"
    c.messages.append(c.messages[0].model_copy(update={"content": "SE123456 and 723981 please"}))
    reply = project(c)[2]["content"]
    assert VERSION == "local-v2"
    assert "723981" not in reply and "<SECRET_" in reply and "<ORDER_ID_" in reply
