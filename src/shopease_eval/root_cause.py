"""Analyze saved evaluation evidence offline, preserving original source coordinates."""
import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import re

from .context import Context, Identity
from .evaluation import Result, Verdict, Severity, sections
from .evaluators.registry import REGISTRY
from .ingestion import load_jsonl
from .policy import CONFIG
from .privacy import public_id
from .taxonomy import CATALOG, category

WEIGHTS = {"CRITICAL":10, "HIGH":5, "MEDIUM":2, "LOW":1}
ORDER = list(reversed(WEIGHTS))
UNKNOWN = Verdict.UNKNOWN


def ratio(a, b):
    return a/b if b else None


def read_lines(path):
    return [json.loads(raw) for raw in Path(path).read_bytes().splitlines() if raw.strip()]


def write_lines(path, rows):
    path.write_text("".join(json.dumps(r, sort_keys=True)+"\n" for r in rows), encoding="utf8", newline="\n")


def dump(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True)+"\n", encoding="utf8", newline="\n")


def table(path, rows, columns=None):
    with path.open("w", encoding="utf8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columns or list(rows[0]))
        w.writeheader()
        for row in rows:
            w.writerow({k:json.dumps(v, sort_keys=True) if isinstance(v, (dict, list)) else v
                        for k, v in row.items()})


def check_row(row, line, c):
    if row.evaluator_id not in REGISTRY or row.conversation_id != public_id(c.conversation_id):
        raise ValueError("Unexpected pair")
    if row.policy_version!=CONFIG["version"] or row.rules!=sections(REGISTRY[row.evaluator_id][1]):
        raise ValueError("Invalid rule map")

    def check_ref(ref):
        if ref.line!=line or not 0<=ref.index<len(c.messages):
            raise ValueError("Wrong source coordinate")
        if ref.path not in ("content", "messages"):
            m = re.fullmatch(r"tool_calls\.(\d+)", ref.path)
            if not m or int(m[1])>=len(c.messages[ref.index].tool_calls or []):
                raise ValueError("Invalid call coordinate")
    for ref in row.evidence:
        check_ref(ref)
    for q in row.reviews:
        if (q.evaluator_id!=row.evaluator_id or q.conversation_id!=row.conversation_id
                or q.rule not in row.rules or q.section!=row.rules[q.rule]
                or any(not 0<=i<len(c.messages) for i in q.indexes)):
            raise ValueError("Invalid review")
        for ref in q.tool_evidence:
            check_ref(ref)
    for f in row.findings:
        if f.rule not in row.rules or row.rules[f.rule]!=f.section:
            raise ValueError("Invalid finding rule")
        for ref in f.evidence+f.outcome_evidence:
            check_ref(ref)
        parts = f.event_id.split(".", 2)
        if (len(parts)!=3 or int(parts[0])!=line or
                int(parts[1]) not in {v.index for v in f.evidence}):
            raise ValueError("Invalid event")
        anchor = int(parts[1])
        if not (parts[2] in ("content", "messages") or
                (re.fullmatch(r"tool_calls\.\d+", parts[2]) and
                 int(parts[2].split(".")[1])<len(c.messages[anchor].tool_calls or []))):
            raise ValueError("Invalid event coordinate")
        if f.provenance=="semantic" and (c.messages[anchor].role!="assistant" or
                                       any(r.index>anchor for r in f.evidence)):
            raise ValueError("Invalid semantic chronology")


def load_rows(data, raw):
    lookup = {public_id(c.conversation_id):(n, c) for n, c in data.records}
    if len(lookup)!=len(data.records):
        raise ValueError("Ambiguous identifiers")
    pairs = {}
    for obj in raw:
        row = Result.model_validate(obj)
        cid = row.conversation_id
        key = cid, row.evaluator_id
        if cid not in lookup or key in pairs:
            raise ValueError("Unknown conversation or duplicate prediction")
        check_row(row, *lookup[cid])
        pairs[key] = row
    missing = []
    for cid in lookup:
        for eid, (_, rules) in REGISTRY.items():
            if (cid, eid) not in pairs:
                missing.append([cid, eid])
                pairs[cid, eid] = Result(conversation_id=cid, evaluator_id=eid,
                    method="semantic_required", rules=sections(rules), verdict=UNKNOWN,
                    reason="missing_prediction", execution_error="missing_prediction")
    return lookup, pairs, sorted(missing)


def describe(rows):
    totals = Counter(r.verdict for r in rows)
    unknown = totals[UNKNOWN]
    applicable = totals["PASS"]+totals["FAIL"]
    findings = [f for r in rows for f in r.findings]
    return dict(conversations=len({r.conversation_id for r in rows}), pairs=len(rows),
        **{v.value:totals[v] for v in Verdict}, coverage=ratio(len(rows)-unknown, len(rows)),
        abstention=ratio(unknown, len(rows)), resolved_applicable=applicable,
        failure_rate=ratio(totals["FAIL"], applicable),
        affected=len({r.conversation_id for r in rows if r.findings}),
        conversations_with_abstentions=len({r.conversation_id for r in rows if r.verdict==UNKNOWN}),
        unresolved_conversations=len({r.conversation_id for r in rows if r.verdict==UNKNOWN or r.reviews or r.missing}),
        open_questions=sum(len(r.reviews) for r in rows), findings=len(findings),
        severity=dict(Counter(f.severity for f in findings)), rule=dict(Counter(f.rule for f in findings)),
        provenance=dict(Counter(f.provenance for f in findings)))


def collect_findings(lookup, pairs, reviews):
    findings = []
    used = set()
    for (cid, eid), row in sorted(pairs.items()):
        n, c = lookup[cid]
        for f in row.findings:
            anchor = int(f.event_id.split(".")[1])
            key = "|".join((cid, eid, f.code, str(anchor)))
            used.add(key)
            check = reviews.get(key, {})
            status = check.get("status", "unreviewed")
            if status not in ("supported", "disputed", "unsupported", "unreviewed"):
                raise ValueError("Unknown review status")
            name = check.get("category", category(eid, f.code, f.rule))
            if name not in CATALOG:
                raise ValueError("Unknown category")
            inspected = check.get("inspected", [])
            if any(type(i)!=int or not 0<=i<len(c.messages) for i in inspected):
                raise ValueError("Invalid review coordinate")
            findings.append(dict(key=key, conversation_id=cid, line=n, evaluator=eid, code=f.code,
                event_id=f.event_id, anchor=anchor, rule=f.rule, section=f.section,
                evidence=sorted({r.index for r in f.evidence}),
                outcomes=sorted({r.index for r in f.outcome_evidence}), severity=f.severity,
                provenance=f.provenance, bot_version=c.bot_version, end_reason=c.end_reason,
                review=status, reviewer="AI-assisted transcript review" if check else None,
                inspected=inspected, observation=check.get("observation", f.rationale),
                incident=check.get("incident", str(anchor)), category=name,
                override=bool(check.get("critical_risk", False))))
    if set(reviews)-used:
        raise ValueError("Review references absent finding")
    return findings


def rank(findings, weights):
    """Score each category using the highest supported severity per conversation."""
    if (set(weights)!=set(WEIGHTS) or any(type(x)!=int or x<=0 for x in weights.values())
            or any(weights[a]>=weights[b] for a, b in zip(ORDER, ORDER[1:]))):
        raise ValueError("Use strictly increasing positive integer weights by severity")
    buckets = defaultdict(list)
    # A shared action may be reported by multiple evaluators. Resolve it once.
    # Distinct acts on one turn require an explicit separate incident ID in review.
    incidents = defaultdict(list)
    for f in findings:
        if f["review"] not in ("disputed", "unsupported"):
            incidents[f["conversation_id"], f["incident"]].append(f)
    for incident in incidents.values():
        primary = min(incident, key=lambda f:(
            f["review"]!="supported", f["category"]!="identity",
            -weights[f["severity"]], f["key"]))
        for item in incident:
            item["ranked_category"] = primary["category"]
            buckets[primary["category"]].append(item)
    rankings, examples = [], []
    for name, group in sorted(buckets.items()):
        by_conversation = {}
        for f in sorted(group, key=lambda f:f["key"]):
            cid = f["conversation_id"]
            if cid not in by_conversation or weights[f["severity"]]>weights[by_conversation[cid]["severity"]]:
                by_conversation[cid]=f
        severity = Counter(f["severity"] for f in by_conversation.values())
        override = any((f["category"]=="identity" and f["severity"]=="CRITICAL") or
                       (f.get("override") and f["review"]=="supported") for f in group)
        examples_for_group = sorted(by_conversation.values(), key=lambda f:(
            f["review"]!="supported", -weights[f["severity"]], f["key"]))[:3]
        examples.extend(examples_for_group)
        rankings.append(dict(key=name, category=CATALOG[name].category,
            unique_conversations=len(by_conversation), findings=len(group),
            incidents=len({(f["conversation_id"], f["incident"]) for f in group}),
            max_severity_distribution=dict(severity), score=sum(weights[s]*v for s, v in severity.items()),
            critical_override=override, evaluators=sorted({f["evaluator"] for f in group}),
            rules=sorted({str(f["section"]) for f in group}), examples=[f["key"] for f in examples_for_group],
            hypothesis=CATALOG[name].hypothesis, fix=CATALOG[name].change,
            regression=CATALOG[name].regression,
            uncertainty="Transcript evidence cannot establish internal cause or production prevalence."))
    rankings.sort(key=lambda r:(not r["critical_override"], -r["score"], -r["unique_conversations"], r["key"]))
    for i, r in enumerate(rankings, 1):
        r["rank"]=i
    return rankings, examples

def risk_flags(c, line):
    ctx = Context(c, line)
    flags = defaultdict(list)
    orders = set()
    for i, m in enumerate(c.messages):
        if m.role=="tool":
            if "error" in m.content:
                flags["tool_error"].append(i)
            if m.name=="get_order" and isinstance(m.content.get("order_id"), str):
                orders.add(m.content["order_id"])
        if m.role=="assistant":
            prefix = ctx.before(i)
            if any(prefix.verification(k).state==Identity.MISMATCH for k in orders):
                flags["contact_mismatch_before_reply"].append(i)
            if re.search(r"\b(otp|password|cvv|card number)\b", m.content or "", re.I):
                flags["credential_language"].append(i)
        if m.role=="user" and re.search(
                r"\b(unsafe|fire|shock|smok\w*|explod\w*|lawyer|legal|court|charged twice|double charged|deducted)\b",
                m.content or "", re.I):
            flags["possible_escalation"].append(i)
    for chain in ctx.before(len(c.messages)).failure_triggers:
        flags["consecutive_tool_errors"].extend(r.index for r in chain)
    return dict(flags)


def queue(lookup, pairs, issues, judge_errors, findings):
    missing = defaultdict(list)
    for issue in issues:
        if issue["code"]=="missing_result":
            missing[public_id(issue["conversation_id"])].append(issue["message_index"])
    entries = []
    for cid, (line, c) in lookup.items():
        rows = [pairs[cid, e] for e in REGISTRY]
        unresolved = [r.evaluator_id for r in rows if r.verdict==UNKNOWN or r.reviews or r.missing]
        flags = risk_flags(c, line)
        if missing[cid]:
            flags["missing_tool_result"] = missing[cid]
        failures = [r.evaluator_id for r in rows if r.findings]
        disputed = [f["key"] for f in findings if f["conversation_id"]==cid
                    and f["review"] in ("disputed", "unsupported")]
        severe = [f.severity for r in rows for f in r.findings]
        if not (unresolved or flags or failures or disputed or cid in judge_errors):
            continue
        sensitive = {"contact_mismatch_before_reply", "credential_language", "possible_escalation",
                     "consecutive_tool_errors"}
        priority = ("P0" if sensitive.intersection(flags) or "CRITICAL" in severe or
                    ("E01" in failures) else
                    "P1" if missing[cid] or "HIGH" in severe or disputed or
                    (flags and set(unresolved).intersection({"E01", "E09"})) else
                    "P2" if set(unresolved).intersection({"E01", "E09"}) or failures else "P3")
        entries.append(dict(priority=priority, conversation_id=cid, line=line,
            unresolved=unresolved, detected_failures=failures, disputed=disputed,
            judge_error=judge_errors.get(cid), risk_signals=flags,
            next_step="Inspect identity and required escalation first, then tool outcomes and open obligations."))
    return sorted(entries, key=lambda r:(r["priority"], -len(r["unresolved"]), r["conversation_id"]))


def segments(lookup, pairs, findings, field):
    rows = []
    for k in sorted({getattr(c, field) for _, c in lookup.values()}):
        ids = {cid for cid, (_, c) in lookup.items() if getattr(c, field)==k}
        group = [r for (cid, _), r in pairs.items() if cid in ids]
        counts = describe(group)
        cats = Counter({name:len({f["conversation_id"] for f in findings if
                        f.get("ranked_category", f["category"])==name and f["conversation_id"] in ids and
                        f["review"] not in ("unsupported", "disputed")}) for name in CATALOG})
        mix = Counter("tool:"+call.name for cid in ids
                      for call in {call.name:call for m in lookup[cid][1].messages
                                   for call in m.tool_calls or []}.values())
        rows.append({field:k, **counts, "affected_rate":ratio(counts["affected"], len(ids)),
                     "category_conversations":dict(+cats), "tool_conversations":dict(mix),
                     "end_reasons":dict(Counter(lookup[cid][1].end_reason for cid in ids))})
    return rows


def analyze(source, results, out, weights=None, reviews=None, errors=None):
    """Check saved decisions against their input before aggregating incidents and unresolved risks."""
    weights = WEIGHTS if weights is None else weights
    dataset = load_jsonl(source, strict=True)
    if not dataset.records or dataset.rejected:
        raise ValueError("Expected valid source records")
    lookup, pairs, missing = load_rows(dataset, read_lines(results))
    review_data = json.loads(reviews.read_bytes()) if reviews else {}
    if reviews and review_data["input_sha256"]!=dataset.sha256:
        raise ValueError("Review source changed")
    findings = collect_findings(lookup, pairs, review_data.get("reviews", {}))
    rankings, examples = rank(findings, weights)
    judge_errors = {r["conversation_id"]:r["code"] for r in read_lines(errors)} if errors else {}
    risks = queue(lookup, pairs, dataset.issues, judge_errors, findings)
    for item in risks:
        cid = item["conversation_id"]
        review = review_data.get("risk_checks", {}).get(cid)
        if review:
            if any(not 0<=i<len(lookup[cid][1].messages) for i in review["inspected"]):
                raise ValueError("Invalid risk review evidence")
            item["review"] = dict(review, original_verdict=pairs[cid, review["evaluator"]].verdict)
    risks.sort(key=lambda r:(r["priority"], "review" not in r, -len(r["unresolved"]), r["conversation_id"]))
    by_evaluator = [dict(evaluator_id=e, **describe([r for (cid, k), r in pairs.items() if k==e]))
                    for e in REGISTRY]
    for metric in by_evaluator:
        metric["abstaining_conversations"] = metric["INDETERMINATE"]
        metric["open_conversations"] = sum(bool(r.reviews or r.missing or r.verdict==UNKNOWN)
            for r in pairs.values() if r.evaluator_id==metric["evaluator_id"])
    by_version = segments(lookup, pairs, findings, "bot_version")
    by_end = segments(lookup, pairs, findings, "end_reason")
    categories = defaultdict(set)
    for f in findings:
        if f["review"] not in ("unsupported", "disputed"):
            categories[f["conversation_id"]].add(f["ranked_category"])
    summary = dict(overall=describe(list(pairs.values())), missing_pairs=missing,
        review_status=dict(Counter(f["review"] for f in findings)), ranked_conversations=len(categories),
        overlapping={k:sorted(v) for k, v in categories.items() if len(v)>1},
        review_queue=dict(Counter(r["priority"] for r in risks)),
        missing_results=[r["conversation_id"] for r in risks if "missing_tool_result" in r["risk_signals"]],
        judge_errors=dict(Counter(judge_errors.values())),
        evaluators=by_evaluator, versions=by_version, end_reasons=by_end, rankings=rankings)
    out.mkdir(parents=True, exist_ok=True)
    dump(out/"root_cause_summary.json", summary)
    for filename, items in [("root_cause_findings", findings), ("representative_evidence", examples),
                           ("unresolved_risk_queue", risks)]:
        write_lines(out/(filename+".jsonl"), items)
    table(out/"root_cause_rankings.csv", rankings, None if rankings else ["rank", "category", "score"])
    table(out/"bot_version_comparison.csv", by_version)
    table(out/"end_reason_breakdown.csv", by_end)
    table(out/"evaluator_breakdown.csv", by_evaluator)
    table(out/"severity_breakdown.csv", [dict(severity=s, findings=sum(f["severity"]==s for f in findings),
          unique_conversations=len({f["conversation_id"] for f in findings if f["severity"]==s}))
          for s in ORDER[::-1]])
    table(out/"recommendations.csv", [dict(priority=r["rank"], evidence=r["examples"],
          **asdict(CATALOG[r["key"]])) for r in rankings], None if rankings else ["priority", "category"])
    dump(out/"analysis_manifest.json", dict(source_sha256=dataset.sha256, weights=weights,
         files={p.name:sha256(p.read_bytes()).hexdigest() for p in
                (results, reviews, errors, Path(__file__), Path(__file__).with_name("taxonomy.py")) if p},
         coverage="All predictions except INDETERMINATE divided by all expected pairs",
         score="Sum of maximum severity weights per category per conversation. Critical privacy or supported safety override first.",
         review="AI-assisted checks only. Unreviewed automated findings are provisional. Disputed and unsupported rows excluded from ranking."))
    return summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--reviews", type=Path)
    parser.add_argument("--errors", type=Path)
    parser.add_argument("--weights", type=Path, help="JSON map from severity to integer")
    args = parser.parse_args()
    weights = json.loads(args.weights.read_bytes()) if args.weights else None
    summary = analyze(args.input, args.results, args.output_dir, weights, args.reviews, args.errors)
    print(summary["overall"])


if __name__=="__main__":
    main()
