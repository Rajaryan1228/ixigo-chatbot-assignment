"""Read source bytes once, retaining physical lines and safe diagnostics."""
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import NoReturn

from pydantic import ValidationError

from .schemas import Conversation


@dataclass
class Dataset:
    records: list[tuple[int, Conversation]] = field(default_factory=list)
    issues: list[dict] = field(default_factory=list)
    physical_lines: int = 0
    blank_lines: int = 0
    sha256: str = ""

    @property
    def rejected(self) -> int:
        return self.physical_lines - self.blank_lines - len(self.records)


class InvalidDataset(ValueError):
    """Strict validation failed. The complete diagnostics remain available."""

    def __init__(self, dataset: Dataset):
        self.dataset = dataset
        super().__init__(f"{dataset.rejected} rejected records")


def validate_trace(c: Conversation, line: int) -> list[dict]:
    """Compare first calls and results per ID, reporting repetitions separately."""
    issues = []

    def warn(code: str, index: int | None = None, **details: object) -> None:
        issues.append(dict(severity="warning", code=code, line=line,
                           conversation_id=c.conversation_id, message_index=index, **details))

    if c.ended_at < c.started_at:
        warn("end_before_start")
    calls: dict[str, tuple[int, str]] = {}
    results: dict[str, tuple[int, str]] = {}
    for i, m in enumerate(c.messages):
        if i and m.ts < c.messages[i - 1].ts:
            warn("non_monotonic_timestamp", i)
        if not c.started_at <= m.ts <= c.ended_at:
            warn("outside_bounds", i)
        for call in m.tool_calls or []:
            if call.id in calls:
                warn("duplicate_call", i, call_id=call.id, tool=call.name)
            else:
                calls[call.id] = (i, call.name)
        if m.role == "tool" and m.tool_call_id and m.name:
            key = m.tool_call_id
            if key in results:
                warn("duplicate_result", i, call_id=key, tool=m.name)
            results.setdefault(key, (i, m.name))
    for key, (i, name) in calls.items():
        if key not in results:
            warn("missing_result", i, call_id=key, tool=name)
    for i, m in enumerate(c.messages):
        key = m.tool_call_id
        if not key:
            continue
        if key not in calls:
            warn("orphan_result", i, call_id=key, tool=m.name)
            continue
        j, name = calls[key]
        if i < j:
            warn("result_before_call", i, call_id=key, call_index=j, tool=m.name)
        if name != m.name:
            warn("name_mismatch", i, call_id=key, tool=m.name, expected=name)
    return issues


def reject_constant(token: str) -> NoReturn:
    raise ValueError("Non-JSON numeric constant")


def unique_object(pairs: list[tuple[str, object]]) -> dict:
    """Prevent silent loss when an object repeats a key."""
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return obj


def load_jsonl(path: str | Path, *, strict: bool = False) -> Dataset:
    """Keep the first schema-valid record per ID. Never log message bodies."""
    data = Dataset()
    digest = hashlib.sha256()
    seen: dict[str, int] = {}
    with Path(path).open("rb") as source:
        for line, raw in enumerate(source, 1):
            digest.update(raw)
            data.physical_lines = line
            error = dict(line=line, severity="fatal")
            try:
                text = raw.decode("utf-8")
                if not text.strip():
                    data.blank_lines += 1
                    continue
                obj = json.loads(text, parse_constant=reject_constant,
                                 object_pairs_hook=unique_object)
            except UnicodeDecodeError:
                data.issues.append(dict(error, code="invalid_utf8"))
                continue
            except (ValueError, RecursionError):
                data.issues.append(dict(error, code="malformed_json"))
                continue
            if isinstance(obj, dict) and isinstance(obj.get("conversation_id"), str):
                error["conversation_id"] = obj["conversation_id"]
            try:
                c = Conversation.model_validate(obj)
            except ValidationError as exc:
                for detail in exc.errors(include_input=False, include_context=False):
                    loc = detail["loc"]
                    index = loc[1] if loc[:1] == ("messages",) and len(loc) > 1 else None
                    data.issues.append(dict(error, code="invalid_schema", location=loc,
                                            reason=detail["type"], message_index=index))
                continue
            key = c.conversation_id
            if key in seen:
                data.issues.append(dict(error, code="duplicate_id", first_line=seen[key]))
                continue
            seen[key] = line
            data.records.append((line, c))
            data.issues.extend(validate_trace(c, line))
    data.sha256 = digest.hexdigest()
    if strict and data.rejected:
        raise InvalidDataset(data)
    return data
