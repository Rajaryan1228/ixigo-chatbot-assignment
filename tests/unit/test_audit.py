from shopease_eval.audit import audit
from shopease_eval.ingestion import load_jsonl


def test_error(trace, write):
    trace["messages"][1]["content"] = {"error": "BROKEN"}
    result = audit(load_jsonl(write(trace, trace)))
    assert result["error_codes"] == {"BROKEN": 1}
    assert result["errors_by_tool"] == {"future": 1}
    assert result["no_explicit_error"] == 0
    assert result["duplicate_conversation_ids"] == ["example"]


def test_empty(write):
    report = audit(load_jsonl(write()))
    assert report["physical_lines"] == 0 and report["earliest_start"] is None
    assert report["messages_per_conversation"] == dict(min=None, max=None, mean=None)
