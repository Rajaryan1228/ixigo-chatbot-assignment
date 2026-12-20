import hashlib

import pytest

from shopease_eval.ingestion import InvalidDataset, load_jsonl


def test_mixed_input(record, write):
    path = write(b"", b"{", b" ", {}, record, record, b"\xff", {"conversation_id": 1})
    raw = path.read_bytes()
    data = load_jsonl(path)
    assert data.blank_lines == 2 and data.physical_lines == 8 and data.rejected == 5
    assert [line for line, _ in data.records] == [5]
    assert {i["line"] for i in data.issues} == {2, 4, 6, 7, 8}
    assert {i["code"] for i in data.issues} == {
        "invalid_schema", "invalid_utf8", "malformed_json", "duplicate_id"}
    with pytest.raises(InvalidDataset) as exc:
        load_jsonl(path, strict=True)
    assert exc.value.dataset.issues == data.issues
    assert data.sha256 == hashlib.sha256(raw).hexdigest() and raw == path.read_bytes()


@pytest.mark.parametrize("order,expected", [
    ([0, 1], set()), ([0], {"missing_result"}), ([1], {"orphan_result"}),
    ([0, 0, 1], {"duplicate_call"}), ([0, 1, 1], {"duplicate_result"}),
    ([1, 0], {"result_before_call", "non_monotonic_timestamp"}),
])
def test_correlation(trace, write, order, expected):
    trace["messages"] = [trace["messages"][i] for i in order]
    data = load_jsonl(write(trace), strict=True)
    assert {i["code"] for i in data.issues} == expected
    assert all(i["line"] == 1 and i["message_index"] is not None for i in data.issues)


def test_scope_and_mismatch(trace, write):
    trace["messages"][1]["name"] = "other"
    data = load_jsonl(write(trace, dict(trace, conversation_id="b")), strict=True)
    assert [(i["code"], i["conversation_id"]) for i in data.issues] == [
        ("name_mismatch", "example"), ("name_mismatch", "b")]


def test_bounds(record, write):
    record["ended_at"] = "2025-12-31T12:00:00Z"
    assert [i["code"] for i in load_jsonl(write(record)).issues] == [
        "end_before_start", "outside_bounds", "outside_bounds"]


def test_missing_timestamp(record, write):
    del record["messages"][1]["ts"]
    issue, = load_jsonl(write(record)).issues
    assert issue["location"] == ("messages", 1, "ts") and issue["severity"] == "fatal"


def test_duplicate_keys(write):
    data = load_jsonl(write(b'{"a":1,"a":2}'))
    assert data.rejected == 1 and data.issues[0]["code"] == "malformed_json"
