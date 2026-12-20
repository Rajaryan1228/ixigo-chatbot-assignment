import json
from pathlib import Path

import pytest


@pytest.fixture
def record():
    return json.loads((Path(__file__).parent / "fixtures/basic.jsonl").read_bytes())


@pytest.fixture
def trace(record):
    record["messages"] = [
        dict(role="assistant", content=None, ts=record["started_at"],
             tool_calls=[dict(id="a", name="future", arguments={})]),
        dict(role="tool", content={"value": 1}, ts=record["ended_at"],
             tool_call_id="a", name="future", latency_ms=10),
    ]
    return record


@pytest.fixture
def write(tmp_path):
    def save(*rows):
        path = tmp_path / "sample.jsonl"
        path.write_bytes(b"".join((r if isinstance(r, bytes) else json.dumps(r).encode())
                                  + b"\r\n" for r in rows))
        return path
    return save
