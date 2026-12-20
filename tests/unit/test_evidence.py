from shopease_eval.context import Context
from shopease_eval.schemas import Conversation


def test_coordinates(trace):
    c = Conversation.model_validate(trace)
    call, result = Context(c, 19).full().executions[0].sources
    assert (call.line, call.index, call.path, call.role) == (19, 0, "tool_calls.0", "assistant")
    assert result.index == 1 and result.timestamp == c.ended_at
    assert result.conversation_id == c.conversation_id and result.category == "observed"
    assert call.call_id == result.call_id == "a" and result.tool == "future"
