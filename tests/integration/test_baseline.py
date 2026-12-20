from pathlib import Path

import pytest

from shopease_eval.audit import audit
from shopease_eval.ingestion import load_jsonl


def test_supplied_data():
    root = Path(__file__).resolve().parents[2]
    path = root / "conversations.jsonl"
    if not path.exists():
        path = root / "data/raw/conversations.jsonl"
    if not path.exists():
        pytest.skip("Original dataset unavailable")
    raw = path.read_bytes()
    r = audit(load_jsonl(path, strict=True))
    assert raw == path.read_bytes()
    assert r["sha256"] == "f69c9becf2f2249a4b7bb7c50c9b8949bc1bc3b6d0d2a6f2ef670b0b60aa5439"
    assert (r["physical_lines"], r["blank_lines"]) == (205, 5)
    assert r["valid_conversations"] == r["unique_conversation_ids"] == 200
    assert r["by_role"] == dict(user=653, assistant=968, tool=300)
    assert r["messages"] == 1921 and r["null_assistant_content"] == 303
    assert r["messages_per_conversation"] == dict(min=3, max=14, mean=9.605)
    assert r["by_bot_version"] == {"2026.10.4": 116, "2026.11.1": 84}
    assert r["by_end_reason"] == dict(resolved=152, user_left=26, escalated=15, disconnected=7)
    assert r["calls_by_tool"] == dict(get_order=185, create_return=34, cancel_order=22,
        escalate_to_human=15, add_store_credit=13, check_stock=13, create_exchange=12,
        issue_refund=9)
    assert (r["tool_calls"], r["no_explicit_error"], r["explicit_errors"]) == (303, 281, 19)
    assert r["error_codes"] == dict(TIMEOUT=10, OUT_OF_STOCK=4, NOT_FOUND=3,
                                    ORDER_ALREADY_SHIPPED=2)
    assert r["issue_counts"] == {"missing_result": 3}
    assert [(i["conversation_id"], i["call_id"], i["tool"]) for i in r["trace_issues"]] == [
        (key, "call_1", "get_order") for key in ("conv_0051", "conv_0090", "conv_0175")]
