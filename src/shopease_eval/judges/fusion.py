"""Combine only validated decisions. Preserve open questions and provenance."""
from ..evaluation import Finding, Ref, Result, Verdict
from .schemas import Decision

OVERLAP = {
    "mutation": {"NO_CONTACT_SUPPLIED", "NO_PRIOR_LOOKUP", "NO_ORDER_SUPPLIED", "CONTACT_MISMATCH", "DIFFERENT_ORDER"},
    "unsupported": {"CONTRADICTED_ORDER_FACT"},
    "handling": {"CANCEL_STATUS"},
    "condition": {"RETURN_EXCLUDED"},
    "damage": {"DAMAGE_ROUTE"},
    "omitted": {"HANDOVER_OMITTED"},
}


def fuse(row: Result, decision: Decision | None, line: int) -> tuple[Result, dict | None]:
    """Keep supported violations even when the judge disagrees. Leave uncovered questions unresolved."""
    if row.execution_error or decision is None:
        if row.reviews and row.verdict != Verdict.FAIL:
            return row.model_copy(update={"verdict": Verdict.UNKNOWN, "reason": "judge_unresolved"}), None
        return row, None
    d = decision
    refs = [Ref(line=line, index=i, path="messages") for i in sorted(set(d.evidence))]
    disagreement = None
    if row.verdict in (Verdict.FAIL, Verdict.PASS, Verdict.NA) and d.verdict not in (row.verdict, Verdict.UNKNOWN):
        disagreement = dict(conversation_id=row.conversation_id, evaluator_id=row.evaluator_id,
                            deterministic=row.verdict, semantic=d.verdict)
    result = row.model_copy(deep=True)
    if d.verdict != Verdict.UNKNOWN and not d.missing:
        result.reviews = [q for i, q in enumerate(row.reviews) if i not in d.covered]
    result.missing = list(dict.fromkeys(row.missing + d.missing))
    result.evidence = list(dict.fromkeys(result.evidence + refs))
    if d.verdict == Verdict.FAIL:
        candidates = [f for f in result.findings if f.rule == d.rule
                      and f.evidence[0].index == d.event_index
                      and f.code in OVERLAP.get(d.violation_type, set())]
        previous = candidates[0] if len(candidates) == 1 else None
        if previous:
            previous.provenance = "both"
            previous.evidence = list(dict.fromkeys(previous.evidence + refs))
        else:
            result.findings.append(Finding(event_id=f"{line}.{d.event_index}.content",
                rule=d.rule, section=row.rules[d.rule], code=f"{row.evaluator_id}_{d.violation_type.upper()}",
                severity=d.severity, evidence=refs, rationale=d.rationale, provenance="semantic"))
    if result.findings:
        verdict = Verdict.FAIL
    elif result.reviews or result.missing or d.verdict == Verdict.UNKNOWN:
        verdict = Verdict.UNKNOWN
    elif d.verdict == Verdict.NA and row.evidence:
        verdict = Verdict.UNKNOWN
        result.reviews = row.reviews
    else:
        verdict = d.verdict
    result.verdict = verdict
    result.method = "hybrid_pending" if result.reviews or result.missing else "hybrid"
    result.reason = "hybrid_" + verdict.value.lower()
    return Result.model_validate(result.model_dump()), disagreement


def fuse_events(row, events, line):
    """Apply individually anchored findings without shifting other question IDs."""
    if not events or row.execution_error:
        return fuse(row, None, line)[0]
    result = row.model_copy(deep=True)
    open_ids = set(range(len(row.reviews)))
    positive = False
    for event in events:
        if event.verdict == Verdict.FAIL:
            # Existing fusion merges deterministic overlap at this precise event.
            result = fuse(result, event, line)[0]
        else:
            evidence = [Ref(line=line, index=i, path="messages") for i in event.evidence]
            result.evidence = list(dict.fromkeys(result.evidence + evidence))
        if event.verdict != Verdict.UNKNOWN and not event.missing:
            open_ids.difference_update(event.covered)
        positive |= event.verdict == Verdict.PASS
    result.reviews = [q for i, q in enumerate(row.reviews) if i in open_ids]
    if result.findings:
        result.verdict = Verdict.FAIL
    elif result.reviews or result.missing:
        result.verdict = Verdict.UNKNOWN
    elif positive:
        result.verdict = Verdict.PASS
    elif row.evidence:
        result.reviews = row.reviews
        result.verdict = Verdict.UNKNOWN
    else:
        result.verdict = Verdict.NA
    result.method = "hybrid_pending" if result.reviews or result.missing else "hybrid"
    result.reason = "hybrid_" + result.verdict.value.lower()
    return Result.model_validate(result.model_dump())
