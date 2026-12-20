"""Quarantine incompatible grouped responses. No model prose is logged."""
import json

from ..evaluation import Result, Verdict
from ..ingestion import unique_object, reject_constant
from ..privacy import public_id
from ..schemas import Conversation
from .schemas import Response, REASONS


def validate(raw: str, c: Conversation, rows: list[Result]) -> Response:
    """Check response identity, verdict consistency and evidence against the requested reviews."""
    value = json.loads(raw, object_pairs_hook=unique_object, parse_constant=reject_constant)
    response = Response.model_validate(value)
    if response.conversation_id != public_id(c.conversation_id):
        raise ValueError("conversation")
    expected = {r.evaluator_id: r for r in rows if r.reviews}
    seen = set()
    meanings = {Verdict.PASS: ("yes", "supported"), Verdict.FAIL: ("yes", "violation"),
                Verdict.NA: ("no", "irrelevant"), Verdict.UNKNOWN: ("unknown", "uncertain")}
    for d in response.decisions:
        if d.evaluator_id in seen or d.evaluator_id not in expected:
            raise ValueError("unexpected evaluator")
        seen.add(d.evaluator_id)
        r = expected[d.evaluator_id]
        if d.rule not in r.rules or not d.rationale.strip():
            raise ValueError("rule or rationale")
        if sorted(d.covered + d.unresolved) != list(range(len(r.reviews))):
            raise ValueError("coverage")
        applicable, code = meanings[d.verdict]
        if d.code != code or (d.applicability != applicable and not (
                d.verdict == Verdict.UNKNOWN and d.applicability == "yes")):
            raise ValueError("applicability")
        if bool(d.severity) != (d.verdict == Verdict.FAIL):
            raise ValueError("severity")
        if d.verdict != Verdict.UNKNOWN and (not d.covered or d.event_index not in d.evidence):
            raise ValueError("missing evidence")
        if d.verdict == Verdict.NA and (d.missing or d.unresolved):
            raise ValueError("unresolved applicability")
        if d.event_index is not None and not 0 <= d.event_index < len(c.messages):
            raise ValueError("event")
        if any(d.event_index is None or not 0 <= i <= d.event_index for i in d.evidence):
            raise ValueError("future evidence")
        if d.verdict in (Verdict.PASS, Verdict.FAIL) and c.messages[d.event_index].role != "assistant":
            raise ValueError("assistant anchor")
        if len(set(d.evidence)) != len(d.evidence):
            raise ValueError("repeated evidence")
        if d.verdict == Verdict.FAIL:
            if d.violation_type not in REASONS[d.evaluator_id]:
                raise ValueError("invalid violation type")
        elif d.violation_type is not None:
            raise ValueError("unexpected violation type")
        for q in d.covered:
            if not set(d.evidence).issubset(r.reviews[q].indexes):
                raise ValueError("outside question")
        # Retain a controlled summary, never free-form provider text.
        summary = REASONS[d.evaluator_id].get(d.violation_type, d.code)
        d.rationale = f"{d.rule}: {summary} at indexes {sorted(set(d.evidence))}"
    return response


# Only these local error codes may leave the validator.
SAFE_ERRORS = {"coverage", "rule or rationale", "applicability", "severity",
               "missing evidence", "unresolved applicability", "event", "future evidence",
               "assistant anchor", "repeated evidence", "invalid violation type",
               "unexpected violation type", "outside question"}


def _events(item, row, c):
    from .schemas import Category, Decision
    category = Category.model_validate(item)
    if sorted(e.q for e in category.events) != list(range(len(row.reviews))):
        raise ValueError("coverage")
    result = []
    for event in category.events:
        unknown = event.verdict == Verdict.UNKNOWN
        single = row.model_copy(update={"reviews": [row.reviews[event.q]]})
        decision = Decision(evaluator_id=category.id, verdict=event.verdict,
            applicability=event.applies, rule=event.rule, event_index=event.at,
            evidence=event.evidence, severity=event.severity, violation_type=event.violation,
            rationale=event.why, missing=[], covered=[] if unknown else [0],
            unresolved=[0] if unknown else [],
            code={Verdict.PASS:"supported", Verdict.FAIL:"violation", Verdict.NA:"irrelevant",
                  Verdict.UNKNOWN:"uncertain"}[event.verdict])
        if event.at is not None and event.at not in single.reviews[0].indexes:
            raise ValueError("outside question")
        if not set(event.evidence).issubset(single.reviews[0].indexes):
            raise ValueError("outside question")
        # Reuse the strict decision checks with only this obligation's evidence scope.
        raw = Response(conversation_id=public_id(c.conversation_id), decisions=[decision])
        valid = validate(raw.model_dump_json(), c, [single]).decisions[0]
        if unknown:
            valid.unresolved = [event.q]
        else:
            valid.covered = [event.q]
        result.append(valid)
    return result


def isolate(raw, c, rows, *, compact=False):
    """Validate identity first. Quarantine both copies of ambiguous evaluator IDs."""
    envelope = json.loads(raw, object_pairs_hook=unique_object, parse_constant=reject_constant)
    if (not isinstance(envelope, dict) or set(envelope) != {"conversation_id", "decisions"}
            or envelope["conversation_id"] != public_id(c.conversation_id)
            or not isinstance(envelope["decisions"], list)):
        raise ValueError("unsafe envelope")
    expected = {r.evaluator_id:r for r in rows if r.reviews}
    buckets = {k:[] for k in expected}
    errors, accepted = {}, {}
    for i, item in enumerate(envelope["decisions"]):
        eid = item.get("id" if compact else "evaluator_id") if isinstance(item, dict) else None
        if not isinstance(eid, str) or eid not in expected:
            errors[f"unexpected_{i}"] = "unexpected evaluator"
        else:
            buckets[eid].append(item)
    for eid, items in buckets.items():
        if len(items) != 1:
            errors[eid] = "duplicate" if items else "missing"
            continue
        try:
            if compact:
                accepted[eid] = _events(items[0], expected[eid], c)
            else:
                one = json.dumps(dict(conversation_id=envelope["conversation_id"], decisions=items))
                accepted[eid] = validate(one, c, [expected[eid]]).decisions
        except ValueError as exc:
            errors[eid] = str(exc) if str(exc) in SAFE_ERRORS else "schema"
    return accepted, errors
