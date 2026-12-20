import csv
import json
from pathlib import Path

import pytest

from shopease_eval.cli import main
from shopease_eval.evaluators.registry import REGISTRY


def lines(folder, name="evaluation_results"):
    return [json.loads(x) for x in (folder / (name + ".jsonl")).read_bytes().splitlines()]


def command(path, out, *args):
    return main(["evaluate", "--input", str(path), "--output-dir", str(out), *args])


def test_selection_and_private_exports(write, tmp_path, record):
    private = "customer@example.org"
    record["conversation_id"] = private
    record["messages"][0]["content"] = "SecretName " + private
    record["messages"][1]["content"] = "OTP 123456"
    path = write(dict(record, conversation_id="skip"), record)
    raw = path.read_bytes()
    out = tmp_path / "reports"
    assert command(path, out, "--conversation-id", private, "--evaluator", "E10",
                   "--evaluator", "E01") == 0
    assert [r["evaluator_id"] for r in lines(out)] == ["E01", "E10"]
    assert len(list(out.iterdir())) == 7
    assert len(lines(out, "semantic_review_queue")) == 2
    for p in out.iterdir():
        assert all(x not in p.read_text() for x in (private, "SecretName", "123456"))
    assert command(path, out, "--conversation-id", "absent") == 2
    assert path.read_bytes() == raw


def test_ingestion_and_destination(write, tmp_path, record):
    path = write(record, b"{")
    dest = tmp_path / "reports"
    assert command(path, dest, "--strict") == 4 and not lines(dest)
    assert command(path, dest) == 0 and len(lines(dest)) == 10
    assert lines(dest, "evaluation_errors")[0]["line"] == 2
    assert json.loads((dest / "run_manifest.json").read_bytes())["rejected"] == 1
    assert command(tmp_path / "absent", dest) == 3
    path = path.rename(tmp_path / "evaluation_results.jsonl")
    before = path.read_bytes()
    assert command(path, tmp_path) == 5 and path.read_bytes() == before


def test_exception_isolation(write, tmp_path, record, monkeypatch):
    def broken(check):
        raise ValueError("private information")
    monkeypatch.setitem(REGISTRY, "E03", (broken, ("cancel",)))
    assert command(write(record), tmp_path) == 6
    rows = lines(tmp_path)
    assert len(rows) == 10
    assert rows[2]["verdict"] == "INDETERMINATE" and rows[2]["execution_error"] == "ValueError"
    assert rows[3]["execution_error"] is None
    assert len(lines(tmp_path, "evaluation_errors")) == 1
    assert "private information" not in str(rows)


def test_dataset_repeat(tmp_path):
    path = Path(__file__).resolve().parents[2] / "conversations.jsonl"
    if not path.exists():
        pytest.skip("Original dataset absent")
    folders = [tmp_path / "one", tmp_path / "two"]
    for d in folders:
        assert command(path, d, "--strict") == 0
    a, b = folders
    for file in a.iterdir():
        if file.name == "run_manifest.json":
            x, y = (json.loads((p / file.name).read_bytes()) for p in folders)
            for obj in (x, y):
                assert obj.pop("evaluation_seconds") >= 0
            assert x == y
        else:
            assert file.read_bytes() == (b / file.name).read_bytes()
    rows = lines(a)
    assert len(rows) == len({(r["conversation_id"],r["evaluator_id"]) for r in rows}) == 2000
    assert not lines(a, "evaluation_errors")
    assert [r["evaluator_id"] for r in rows[:10]] == list(REGISTRY)
    assert sum(len(r["reviews"]) for r in rows) == len(lines(a, "semantic_review_queue"))
    with (a / "findings.csv").open() as f:
        findings = list(csv.DictReader(f))
    assert len(findings) == sum(len(r["findings"]) for r in rows)
    assert all(json.loads(f["evidence"]) and f["section"] and f["severity"] for f in findings)
    # These attempted actions were inspected against raw trace coordinates.
    assert any(f["conversation_id"] == "conv_0057" and f["code"] == "CANCEL_STATUS"
               and f["outcome"] == "explicit_error" for f in findings)
    assert any(f["conversation_id"] == "conv_0081" and f["code"] == "CREDIT_AMOUNT"
               and f["event_id"] == "86.6.tool_calls.0" for f in findings)
