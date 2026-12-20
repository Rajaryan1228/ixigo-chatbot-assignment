"""Versioned evaluation contracts. Only selected coordinates cross the export boundary."""
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from .policy import CONFIG, RULES


class Verdict(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    UNKNOWN = "INDETERMINATE"
    NA = "NOT_APPLICABLE"


class Severity(StrEnum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class Ref(BaseModel, frozen=True):
    line: int
    index: int
    path: str


class Finding(BaseModel):
    provenance: Literal["deterministic", "semantic", "both"] = "deterministic"
    event_id: str
    code: str
    rule: str
    section: int | str
    severity: Severity
    evidence: list[Ref] = Field(min_length=1)
    rationale: str
    outcome: str | None = None
    outcome_evidence: list[Ref] = []


class Review(BaseModel):
    conversation_id: str
    evaluator_id: str
    rule: str
    section: int | str
    question: str
    indexes: list[int]
    tool_evidence: list[Ref]
    missing: list[str]
    finding_ids: list[str]
    chronology: str = "Use evidence only through each event index. Later outcomes cannot justify an earlier action."


class Result(BaseModel):
    conversation_id: str
    evaluator_id: str
    evaluator_version: str = "1.0.0"
    policy_version: str = CONFIG["version"]
    verdict: Verdict
    method: Literal["deterministic", "semantic_required", "hybrid_pending", "hybrid"]
    reason: str
    rules: dict[str, int | str]
    evidence: list[Ref] = []
    findings: list[Finding] = []
    missing: list[str] = []
    reviews: list[Review] = []
    diagnostics: list[dict] = []
    execution_error: str | None = None

    @model_validator(mode="after")
    def consistent(self):
        if bool(self.findings) != (self.verdict == Verdict.FAIL):
            raise ValueError("Failure requires findings")
        if self.execution_error and self.verdict != Verdict.UNKNOWN:
            raise ValueError("Execution error requires indeterminate")
        return self


def aggregate(failed: bool, unresolved: bool, proven: bool) -> Verdict:
    """Prioritize observed failures, then uncertainty. A pass requires positive support."""
    if failed:
        return Verdict.FAIL
    if unresolved:
        return Verdict.UNKNOWN
    return Verdict.PASS if proven else Verdict.NA


def sections(keys: tuple[str, ...]) -> dict[str, int | str]:
    return {k: "Appendix" if k == "appendix" else RULES[k]["section"] for k in keys}
