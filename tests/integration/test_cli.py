import json
import subprocess
import sys

from shopease_eval.cli import main


def test_outputs(record, write, tmp_path):
    path = write(record, b"{")
    original = path.read_bytes()
    args = ["audit", "--input", str(path), "--output-dir", str(tmp_path)]
    proc = subprocess.run([sys.executable, "-m", "shopease_eval.cli", *args],
                          capture_output=True, text=True)
    assert proc.returncode == 0 and "rejected 1" in proc.stdout
    summary = tmp_path / "dataset_audit.json"
    first = summary.read_bytes()
    assert json.loads(first)["valid_conversations"] == 1
    assert json.loads((tmp_path / "data_quality_issues.jsonl").read_bytes())["line"] == 2
    assert main([*args, "--strict"]) == 4
    assert summary.read_bytes() == first and path.read_bytes() == original


def test_input_errors(tmp_path, write):
    args = ["audit", "--output-dir", str(tmp_path), "--input"]
    assert main(args + [str(tmp_path / "missing")]) == 3
    assert main(args + [str(write())]) == 2
    assert main(args + [str(write(b"bad")), "--strict"]) == 4


def test_collision(tmp_path, write, record):
    path = write(record).rename(tmp_path / "dataset_audit.json")
    raw = path.read_bytes()
    assert main(["audit", "--input", str(path), "--output-dir", str(tmp_path)]) == 2
    assert path.read_bytes() == raw


def test_issue_privacy(tmp_path, write, trace):
    trace["messages"].pop()
    trace["messages"][0]["tool_calls"][0]["id"] = "person@example.com"
    path = write(trace)
    assert main(["audit", "--strict", "--input", str(path), "--output-dir", str(tmp_path)]) == 0
    issue = json.loads((tmp_path / "data_quality_issues.jsonl").read_bytes())
    assert issue["call_id"] == "[redacted]" and issue["line"] == 1


def test_summary_privacy(tmp_path, write, trace):
    trace["conversation_id"] = "person@example.com"
    trace["messages"][1]["content"] = {"error": "Contact 9876543210"}
    other = dict(trace, conversation_id="second", channel="other@example.com")
    trace["channel"] = "first@example.com"
    path = write(trace, trace, other)
    assert main(["audit", "--input", str(path), "--output-dir", str(tmp_path)]) == 0
    for name in ("dataset_audit.json", "data_quality_issues.jsonl"):
        text = (tmp_path / name).read_text()
        assert "example.com" not in text and "9876543210" not in text
    report = json.loads((tmp_path / "dataset_audit.json").read_bytes())
    assert report["by_channel"] == {"[redacted]": 2}
    assert report["error_codes"] == {"[redacted]": 2}
