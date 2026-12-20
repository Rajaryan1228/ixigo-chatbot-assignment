import pytest
from pydantic import ValidationError

from shopease_eval.schemas import Conversation


def test_text_and_extras(record):
    record["extra"] = 42
    record["messages"][0]["attachments"] = [{"type": "photo"}]
    c = Conversation.model_validate(record)
    assert c.extra == 42 and c.messages[0].attachments == [{"type": "photo"}]
    assert c.messages[1].content == "Hi" and c.started_at.tzinfo


def test_future_tool(trace):
    call, result = Conversation.model_validate(trace).messages
    assert call.content is None and call.tool_calls[0].name == "future"
    assert result.content == {"value": 1}


@pytest.mark.parametrize("change", [
    {"role": "unknown"}, {"ts": "bad"}, {"ts": "2026-01-01T00:00:00"},
    {"ts": 123}, {"content": "text"}, {"latency_ms": -1},
    {"latency_ms": True}, {"latency_ms": "2"}, {"tool_call_id": None},
])
def test_invalid_message(trace, change):
    trace["messages"][1].update(change)
    with pytest.raises(ValidationError):
        Conversation.model_validate(trace)


def test_null_without_call(record):
    record["messages"][1]["content"] = None
    with pytest.raises(ValidationError):
        Conversation.model_validate(record)
