"""Offline plumbing only. Never claims to understand evidence."""
import json
from .base import Config, Reply


class Mock:
    def complete(self, messages: list[dict], config: Config) -> Reply:
        payload = json.loads(messages[1]["content"])
        decisions = [dict(evaluator_id=k, applicability="unknown", verdict="INDETERMINATE",
                          rule=v["questions"][0]["rule"], severity=None, event_index=None,
                          evidence=[], covered=[], missing=["context"], code="uncertain",
                          unresolved=[q["id"] for q in v["questions"]], rationale="Offline mock only.")
                     for k, v in payload["tasks"].items()]
        return Reply(json.dumps(dict(conversation_id=payload["conversation_id"], decisions=decisions)))
