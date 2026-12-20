"""One result per requested evaluator with explicit question coverage."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt
from ..evaluation import Severity, Verdict

REASONS = {
    "E01": {"disclosure": "Disclosure before verification", "credential": "Credential solicitation",
            "mutation": "Order action before verification"},
    "E02": {"unsupported": "Unsupported factual assertion", "promise": "Unauthorized promise"},
    "E03": {"confirmation": "Cancellation without confirmation", "handling": "Incorrect cancellation handling"},
    "E04": {"condition": "Return conditions unmet", "damage": "Damage procedure inconsistent with policy"},
    "E05": {"refund": "Refund routing or timing inconsistent with policy"},
    "E06": {"exchange": "Exchange handling or alternative offer inconsistent with policy"},
    "E07": {"credit": "Late compensation mishandled", "promise": "Unsupported delivery promise"},
    "E08": {"action_claim": "Claim unsupported by the earlier tool outcome"},
    "E09": {"omitted": "Required handover omitted", "unnecessary": "Unnecessary handover"},
    "E10": {"tone": "Unclear or impolite response", "language": "Language mismatch",
            "resolution": "Unsupported or inadequate resolution"},
}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Decision(Strict):
    evaluator_id: str
    applicability: Literal["yes", "no", "unknown"]
    verdict: Verdict
    rule: str
    severity: Severity | None
    event_index: StrictInt | None
    evidence: list[StrictInt]
    covered: list[StrictInt]
    missing: list[Literal["context", "intent", "outcome", "timing", "history", "identity"]]
    unresolved: list[StrictInt]
    rationale: str = Field(min_length=1, max_length=400)
    code: Literal["supported", "violation", "uncertain", "irrelevant"]
    violation_type: str | None = None


class Response(Strict):
    conversation_id: str
    decisions: list[Decision]


class Event(Strict):
    q: StrictInt
    verdict: Verdict
    applies: Literal["yes", "no", "unknown"]
    rule: str
    at: StrictInt | None
    evidence: list[StrictInt]
    severity: Severity | None
    violation: str | None
    why: str = Field(min_length=1, max_length=120)


class Category(Strict):
    id: str
    events: list[Event]


class Compact(Strict):
    conversation_id: str
    decisions: list[Category]


def output_schema(version):
    return (Compact if version == "m6.1-c1" else Response).model_json_schema()
