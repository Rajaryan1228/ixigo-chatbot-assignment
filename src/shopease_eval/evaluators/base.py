"""Shared per-conversation trace and evidence accumulator."""
from dataclasses import dataclass
from functools import lru_cache

from ..context import Context, Execution, Prefix
from ..evaluation import Finding, Ref, Result, Review, Severity, Verdict, aggregate, sections
from ..evidence import Evidence
from ..privacy import public_id
from ..schemas import ToolCall
from ..tool_payloads import Cancelled, Item, Order


def coord(r: Evidence) -> Ref:
    return Ref(line=r.line, index=r.index, path=r.path)


@dataclass
class Attempt:
    ref: Evidence
    call: ToolCall
    event: Execution
    prior: Prefix

    @property
    def order_id(self) -> str:
        key = self.call.arguments.get("order_id")
        return key if isinstance(key, str) else ""

    @property
    def snapshot(self) -> Execution | None:
        return self.prior.current_lookup(self.order_id)

    @property
    def order(self) -> Order | None:
        return self.snapshot.payload if self.snapshot else None

    @property
    def item(self) -> Item | None:
        items = self.order.items if self.order else None
        key = self.call.arguments.get("item_id")
        if not items:
            return None
        if key is None and self.call.name == "issue_refund" and len(items) == 1:
            return items[0]
        return next((i for i in items if i and i.item_id == key), None)

    @property
    def status(self) -> str | None:
        if not self.order:
            return None
        for e in reversed(self.prior.executions):
            if e.position <= self.snapshot.position:
                break
            if isinstance(e.payload, Cancelled) and e.payload.order_id == self.order_id:
                return e.payload.status
        return self.order.status

    @property
    def refs(self) -> list[Ref]:
        refs = [coord(self.ref)]
        if self.snapshot:
            refs.extend(coord(r) for r in self.snapshot.sources)
            refs.extend(coord(r) for e in self.prior.executions if e.position > self.snapshot.position
                        and isinstance(e.payload, Cancelled) and e.payload.order_id == self.order_id
                        for r in e.sources)
        return refs

    @property
    def completed_refs(self) -> list[Ref]:
        return self.refs + [coord(r) for r, _ in self.event.results]


class Trace:
    def __init__(self, context: Context):
        self.c = context.conversation
        self.line = context.line
        self.key = public_id(self.c.conversation_id)
        self.before = lru_cache(maxsize=None)(context.before)
        self.full = self.before(len(self.c.messages))
        self.events = self.full.executions
        self.calls = sorted((Attempt(r, call, e, self.before(r.index))
                             for e in self.events for r, call in e.calls),
                            key=lambda a: (a.ref.index, a.ref.path))
        self.text = [i for i, m in enumerate(self.c.messages)
                     if m.role == "assistant" and isinstance(m.content, str) and m.content.strip()]
        self.users = [i for i, m in enumerate(self.c.messages) if m.role == "user"]

    def attempts(self, *names: str) -> list[Attempt]:
        return [a for a in self.calls if a.call.name in names]

    def msg(self, i: int) -> Ref:
        return Ref(line=self.line, index=i, path="content")


class Check:
    def __init__(self, trace: Trace, key: str, rules: tuple[str, ...]):
        self.t = trace
        self.key = key
        self.rules = sections(rules)
        self.findings = {}
        self.questions = {}
        self.missing = []
        self.diagnostics = []
        self.proof = []

    def fail(self, code: str, rule: str, why: str, refs: list[Ref],
             severity: str = "HIGH", outcome: str | None = None, outcome_evidence=()):
        anchor = refs[0]
        event = f"{anchor.line}.{anchor.index}.{anchor.path}"
        self.findings[event, code] = Finding(event_id=event, code=code, rule=rule,
            section=self.rules[rule], severity=Severity(severity), rationale=why,
            evidence=list(dict.fromkeys(refs)), outcome=outcome, outcome_evidence=list(outcome_evidence))

    def violation(self, a: Attempt, code: str, rule: str, why: str,
                  extra=(), severity="HIGH", completed=False):
        refs = a.completed_refs if completed else a.refs
        self.fail(code, rule, why, refs + list(extra), severity, a.event.completion,
                  [coord(r) for r, _ in a.event.results])

    def gap(self, code: str):
        if code not in self.missing:
            self.missing.append(code)

    def ask(self, rule: str, question: str, indexes=None):
        """Queue an unresolved policy question for semantic review."""
        targets = range(len(self.t.c.messages)) if indexes is None else indexes
        self.questions.setdefault((rule, question), set()).update(targets)

    def finish(self) -> Result:
        """Collect findings and outstanding evidence gaps into one evaluator decision."""
        t = self.t
        findings = list(self.findings.values())
        refs = [coord(r) for e in t.events for r in e.sources]
        reviews = [Review(conversation_id=t.key, evaluator_id=self.key, rule=k,
                   section=self.rules[k], question=q, indexes=sorted(indices),
                   tool_evidence=[r for r in refs if r.index in indices],
                   missing=self.missing, finding_ids=[f.event_id + "/" + f.code for f in findings])
                   for (k, q), indices in self.questions.items()]
        verdict = aggregate(bool(findings), bool(reviews or self.missing), bool(self.proof))
        method = "deterministic"
        if reviews:
            method = "hybrid_pending" if findings or self.proof or self.diagnostics else "semantic_required"
        return Result(conversation_id=t.key, evaluator_id=self.key, verdict=verdict,
                      rules=self.rules, method=method, reason={
                          Verdict.FAIL: "established_violation", Verdict.UNKNOWN: "unresolved_obligation",
                          Verdict.PASS: "obligations_verified", Verdict.NA: "no_applicable_event"}[verdict],
                      evidence=list(dict.fromkeys(self.proof)), findings=findings,
                      reviews=reviews, missing=self.missing, diagnostics=self.diagnostics)
