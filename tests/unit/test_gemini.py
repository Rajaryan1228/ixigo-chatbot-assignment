"""Exercise SDK serialization and retry behavior with an offline transport."""
import json
from pathlib import Path

import httpx2
import pytest
from google import genai

from shopease_eval.cli import main
from shopease_eval.judges import gemini, runner
from shopease_eval.judges.base import Config
from shopease_eval.judges.mock import Mock


@pytest.fixture
def offline(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    calls = []
    replies = []
    delays = []

    def send(self, request, **kwargs):
        calls.append(request)
        status, data = replies.pop(0)
        return httpx2.Response(status, json=data, request=request)

    monkeypatch.setattr(httpx2.Client, "send", send)
    monkeypatch.setattr(runner.time, "sleep", delays.append)
    return calls, replies, delays


def run(path, *flags, limit=5):
    Path("config.json").write_text(json.dumps(dict(provider="gemini", model="gemini-2.5-flash-lite",
        max_requests=limit, input_price_per_million=1, output_price_per_million=1, max_budget=2)))
    return main(["evaluate", "--input", str(path), "--mode", "hybrid", "--judge-config",
                 "config.json", "--output-dir", "out", *flags])


def usage():
    return json.loads(Path("out/judge_usage.json").read_bytes())


def test_local_key_precedence(offline, monkeypatch):
    Path(".env").write_text("GEMINI_API_KEY=local")
    assert gemini.credential() == "local"
    monkeypatch.setenv("GEMINI_API_KEY", "process")
    assert gemini.credential() == "process"
    with pytest.raises(ValueError):
        Config(provider="gemini", base_url="https://example.org")


@pytest.mark.parametrize("model", ["gemini-2.5-flash", "gemini-2.5-flash-lite"])
def test_offline_gates(offline, write, record, model, monkeypatch):
    monkeypatch.setattr(genai, "Client", lambda **kw: pytest.fail("unexpected client"))
    path = write(record)
    assert run(path, "--dry-run", "--model", model) == 0
    assert usage()["external_requests"] == 0 and usage()["model"] == model
    assert run(path, "--authorize-external") == 2
    Path(".env").write_text("GEMINI_API_KEY=placeholder")
    assert run(path) == 2
    assert run(path, "--authorize-external", "--model", "gemini-2.5-flash") == 2


LIMITED = (429, {"error": {"code": 429, "message": "private-detail", "status": "RESOURCE_EXHAUSTED"}})
AVAILABLE = (200, {"supportedGenerationMethods": ["generateContent"]})


def test_sdk_group_and_cache(offline, write, record, monkeypatch):
    calls, replies, delays = offline
    Path(".env").write_text("GEMINI_API_KEY=offline-placeholder")
    path = write(record)
    original = gemini.Gemini.complete

    def complete(self, messages, config):
        content = Mock().complete(messages, config).content
        replies.append((200, dict(candidates=[dict(content=dict(parts=[dict(text=content)]))],
                                  usageMetadata=dict(promptTokenCount=10, candidatesTokenCount=5,
                                                     thoughtsTokenCount=2))))
        return original(self, messages, config)

    monkeypatch.setattr(gemini.Gemini, "complete", complete)
    replies.extend([AVAILABLE, LIMITED])
    assert run(path, "--authorize-external", "--cache") == 0
    assert [c.method for c in calls] == ["GET", "POST", "POST"]
    assert delays == [.25]
    body = json.loads(calls[-1].content)
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert "decisions" in body["generationConfig"]["responseJsonSchema"]["properties"]
    assert body["systemInstruction"] and len(body["contents"]) == 1
    stats = usage()
    assert stats["input_tokens"] == 10 and stats["output_tokens"] == 7
    assert stats["retries"] == 1 and stats["model_check"]["verified"]
    assert run(path, "--authorize-external", "--cache") == 0
    assert usage()["cache_hits"] == 1 and len(calls) == 3
    assert all(b"offline-placeholder" not in p.read_bytes() for p in Path("out").rglob("*") if p.is_file())


@pytest.mark.parametrize("responses,limit,error", [
    ([LIMITED]*3, 5, "rate_limit"),
    ([(200, dict(name="models/other", supportedGenerationMethods=["generateContent"]))],
     5, "model_unavailable"),
    ([(200, {})], 5, "model_unavailable"),
    ([AVAILABLE], 1, "request_limit"),
    ([(403, {"error": {"code": 403, "message": "private-detail"}})], 5, "authentication"),
])
def test_preflight_and_limits(offline, write, record, responses, limit, error):
    calls, replies, delays = offline
    replies.extend(responses)
    Path(".env").write_text("GEMINI_API_KEY=placeholder")
    assert run(write(record, dict(record, conversation_id="second")), "--authorize-external",
               limit=limit) == 7
    assert len(calls) == len(responses) and all(c.method == "GET" for c in calls)
    assert {g["error"] for g in usage()["groups"]} == {error}
    assert "private-detail" not in str(usage())
    if error == "rate_limit":
        assert delays == [.25, .5]
