import json
from pathlib import Path

import pytest

from shopease_eval.cli import main
from shopease_eval.ingestion import load_jsonl
from shopease_eval.inspection import build_audit


def test_inspection(trace, write, tmp_path, monkeypatch):
    trace["messages"].pop()
    path = write(trace)
    monkeypatch.chdir(tmp_path)
    assert main(["inspect", "--input", str(path), "--conversation-id", "example"]) == 0
    report = json.loads(Path("outputs/context/inspection.json").read_bytes())
    assert report["policy_version"] == "3.2"
    assert report["executions"][0]["outcome"] == "missing_result"
    assert main(["context-audit", "--input", str(path)]) == 0
    assert json.loads(Path("outputs/context/context_audit.json").read_bytes())["missing_results"] == 1


def test_dataset_context():
    path = Path(__file__).resolve().parents[2] / "conversations.jsonl"
    if not path.exists():
        pytest.skip("Supplied dataset unavailable")
    report, issues = build_audit(load_jsonl(path, strict=True))
    assert report["processed"] == 200 and report["failures"] == 0
    assert report["outcomes"] == dict(explicit_error=19, no_explicit_error=281,
                                      missing_result=3, ambiguous=0)
    assert {i["conversation_id"] for i in issues if i["outcome"] == "missing_result"} == {
        "conv_0051", "conv_0090", "conv_0175"}
    assert not any(k.startswith("invalid") for k in report["payload_diagnostics"])
