"""Offline only. Even the external adapter path uses an injected local stub."""
import json
from pathlib import Path

import pytest

from shopease_eval.cli import main
from shopease_eval.judges.base import Reply
from shopease_eval.judges.mock import Mock
from shopease_eval.judges.openai_compatible import Chat


def run(input_file, dest, *options):
    return main(["evaluate", "--mode", "hybrid", "--input", str(input_file),
                 "--output-dir", str(dest), *options])


def read(dest, file="judge_usage.json"):
    return json.loads((dest / file).read_bytes())


def config(tmp_path, **kwargs):
    p = tmp_path / "judge.json"
    p.write_text(json.dumps(kwargs))
    return ["--judge-config", str(p)]


def test_grouped_dataset_dry_run(monkeypatch, tmp_path):
    path = Path(__file__).resolve().parents[2] / "conversations.jsonl"
    if not path.exists():
        pytest.skip("Supplied data absent")
    def forbidden(*args):
        pytest.fail("dry run invoked provider")
    monkeypatch.setattr(Mock, "complete", forbidden)
    monkeypatch.setattr(Chat, "complete", forbidden)
    assert run(path, tmp_path, "--dry-run", "--strict") == 0
    stats = read(tmp_path)
    assert stats["conversations"] == stats["grouped_requests"] == 200
    assert stats["semantic_questions"] > 200 and stats["requests"] == 0
    assert stats["prompt_bytes_total"] > 0
    assert len((tmp_path / "evaluation_results.jsonl").read_bytes().splitlines()) == 2000


def test_mock_end_to_end(write, record, tmp_path):
    path = write(record, dict(record, conversation_id="second"))
    dest = tmp_path / "mock"
    assert run(path, dest, "--cache", "--max-conversations", "1") == 0
    stats = read(dest)
    assert stats["requests"] == 1 and stats["mode"] == "mock" and stats["external_requests"] == 0
    assert stats["input_tokens"] is None and stats["estimated_cost"] is None
    assert stats["semantic_questions"] == stats["unresolved_questions"]
    assert read(dest, "evaluation_summary.json")["metrics_source"] == "deterministic"
    assert run(path, dest, "--cache") == 0
    assert read(dest)["cache_hits"] == 1 and read(dest)["requests"] == 1
    assert run(path, dest, "--cache", "--model", "second-model") == 0
    assert read(dest)["cache_hits"] == 0
    assert run(path, dest, "--conversation-id", "second", "--evaluator", "E10") == 0
    assert len(read(dest,"judge_results.jsonl")["decisions"]) == 1


def test_limits(write, record, tmp_path):
    path = write(record, dict(record, conversation_id="second"))
    assert run(path, tmp_path, "--max-requests", "1") == 7
    assert read(tmp_path)["requests"] == read(tmp_path)["errors"] == 1
    assert run(path, tmp_path, *config(tmp_path, max_prompt_bytes=32)) == 7
    assert read(tmp_path)["requests"] == 0 and read(tmp_path)["errors"] == 2
    assert run(path, tmp_path, *config(tmp_path, concurrency=2, max_requests=1)) == 7
    assert read(tmp_path)["requests"] == 1


def test_external_gate(write, record, tmp_path, monkeypatch):
    def forbidden(*args):
        pytest.fail("unexpected HTTP")
    monkeypatch.setattr(Chat, "complete", forbidden)
    monkeypatch.setenv("SHOPEASE_JUDGE_KEY", "fixture-secret")
    args = config(tmp_path, provider="openai_compatible", model="model-a",
                  base_url="https://example.invalid/v1", max_budget=1,
                  input_price_per_million=1, output_price_per_million=2)
    path = write(record)
    assert run(path, tmp_path, *args) == 2
    assert run(path, tmp_path, *args, "--dry-run") == 0
    assert read(tmp_path)["credentials_configured"]
    assert main(["evaluate","--input",str(path),"--authorize-external"]) == 2
    assert all("fixture-secret" not in f.read_text() for f in tmp_path.iterdir() if f.is_file())


@pytest.mark.parametrize("fault", ["invalid", "missing"])
def test_invalid_outputs_do_not_pass(monkeypatch, tmp_path, write, record, fault):
    def stub(self, messages, config):
        data = json.loads(Mock().complete(messages, config).content)
        data["decisions"] = []
        return Reply(json.dumps(data) if fault == "missing" else "not JSON", 50, 10)
    monkeypatch.setattr(Chat, "complete", stub)
    monkeypatch.setenv("SHOPEASE_JUDGE_KEY", "fixture-secret")
    args = config(tmp_path, provider="openai_compatible", model="model-a",
                  base_url="https://example.invalid/v1", max_budget=1,
                  input_price_per_million=1, output_price_per_million=2)
    assert run(write(record), tmp_path, *args, "--authorize-external", "--evaluator", "E10") == 7
    stats = read(tmp_path)
    assert stats["invalid_responses"] == 1 and stats["requests"] == 1
    assert float(stats["estimated_cost"]) == pytest.approx(.00007)
    assert read(tmp_path,"evaluation_results.jsonl")["verdict"] == "INDETERMINATE"


def test_stubbed_fusion(write, record, tmp_path, monkeypatch):
    def stub(self, messages, config):
        data = json.loads(Mock().complete(messages, config).content)
        data["decisions"][0].update(verdict="FAIL", applicability="yes", event_index=1,
            evidence=[0,1], missing=[], covered=[0], unresolved=[], code="violation",
            severity="MEDIUM", violation_type="tone", rationale="untrusted@example.com")
        return Reply(json.dumps(data))
    monkeypatch.setattr(Chat, "complete", stub)
    monkeypatch.setenv("SHOPEASE_JUDGE_KEY", "fixture-secret")
    args = config(tmp_path, provider="openai_compatible", model="model-a",
                  base_url="https://example.invalid/v1", max_budget=1, cache=True,
                  input_price_per_million=1, output_price_per_million=2)
    assert run(write(record), tmp_path, *args, "--authorize-external", "--evaluator", "E10") == 0
    row = read(tmp_path, "evaluation_results.jsonl")
    assert row["verdict"] == "FAIL" and row["findings"][0]["provenance"] == "semantic"
    for p in tmp_path.rglob("*"):
        if p.is_file():
            assert b"untrusted@example.com" not in p.read_bytes()
