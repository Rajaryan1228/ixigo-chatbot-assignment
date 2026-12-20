"""Offline scoring against frozen reviewed annotations. No provider calls."""
from collections import Counter
import json
import unicodedata
import csv
from math import ceil
import random
from statistics import median

from .benchmark import ANN, ROOT, SEED, SYSTEMS, PROVIDERS, VERSIONS, lines, jsonl, write

CLASSES = ("PASS", "FAIL", "INDETERMINATE", "NOT_APPLICABLE")
FAIL, UNKNOWN = CLASSES[1:3]
LEVELS = [None, "LOW", "MEDIUM", "HIGH", "CRITICAL"]


def ratio(n, d):
    return n/d if d else None


def indexed(rows):
    result = {}
    for r in rows:
        k = r["conversation_id"], r["evaluator_id"]
        if k in result or r["verdict"] not in CLASSES:
            raise ValueError("Invalid or duplicate verdict")
        result[k] = r
    return result


def severity(r):
    return max((f["severity"] for f in r.get("findings", [])), default=r.get("severity"),
               key=LEVELS.index)


def join(refs, predictions, ids):
    truth, pred = indexed(refs), indexed(predictions)
    expected = {(c, e) for c in ids for e in VERSIONS}
    if truth.keys() != expected or pred.keys()-expected:
        raise ValueError("Split or pair mismatch")
    rows = []
    for k, r in truth.items():
        p = pred.get(k, {"verdict": UNKNOWN})
        rows.append(dict(conversation_id=k[0], evaluator_id=k[1], reference=r["verdict"],
                         prediction=p["verdict"], reference_severity=r.get("severity"),
                         predicted_severity=severity(p), absent=k not in pred))
    return rows


def metrics(rows):
    n = len(rows)
    counts = Counter((r["reference"], r["prediction"]) for r in rows)
    matrix = {a: {b: counts[a, b] for b in CLASSES} for a in CLASSES}
    support = {a: sum(matrix[a].values()) for a in CLASSES}
    predicted = {a: sum(matrix[b][a] for b in CLASSES) for a in CLASSES}
    hits = sum(matrix[a][a] for a in CLASSES)
    chance = sum(support[a]*predicted[a] for a in CLASSES)
    tp = counts[FAIL, FAIL]
    fp, fn = predicted[FAIL]-tp, support[FAIL]-tp
    covered = n-predicted[UNKNOWN]
    selective_fn = fn-counts[FAIL, UNKNOWN]
    f1 = [ratio(2*matrix[a][a], support[a]+predicted[a]) for a in CLASSES]
    m = dict(n=n, agreement=ratio(hits, n), kappa=ratio(n*hits-chance, n*n-chance),
             fail_precision=ratio(tp, tp+fp), fail_recall=ratio(tp, tp+fn),
             fail_f1=ratio(2*tp, 2*tp+fp+fn), false_positives=fp, false_negatives=fn,
             macro_f1=ratio(sum(v for v in f1 if v is not None), sum(v is not None for v in f1)),
             coverage=ratio(covered, n), abstention_rate=ratio(n-covered, n),
             selective_precision=ratio(tp, tp+fp), selective_recall=ratio(tp, tp+selective_fn),
             selective_f1=ratio(2*tp, 2*tp+fp+selective_fn),
             selective_agreement=ratio(hits-counts[UNKNOWN, UNKNOWN], covered),
             missing_predictions=sum(r["absent"] for r in rows),
             severity_disagreements=sum(r["prediction"]==r["reference"]==FAIL and
                r["reference_severity"]!=r["predicted_severity"] for r in rows),
             applicability_disagreements=sum((r["prediction"]==CLASSES[3]) !=
                (r["reference"]==CLASSES[3]) for r in rows), support=support, matrix=matrix)
    for level in ("HIGH", "CRITICAL"):
        cases = [r for r in rows if r["reference"]==FAIL and r["reference_severity"]==level]
        missed = sum(r["prediction"]!=FAIL for r in cases)
        m[level.lower()+"_missed"] = missed
        m[level.lower()+"_recall"] = ratio(len(cases)-missed, len(cases))
    return m


def bootstrap(rows):
    rng = random.Random(SEED)
    groups = {}
    for r in rows:
        groups.setdefault(r["conversation_id"], []).append(r)
    values = list(groups.values())
    stats = {"agreement": [], "fail_recall": []}
    for _ in range(500):
        batch = [r for g in rng.choices(values, k=len(values)) for r in g]
        fail = [r for r in batch if r["reference"]==FAIL]
        stats["agreement"].append(sum(r["reference"]==r["prediction"] for r in batch)/len(batch))
        if fail:
            stats["fail_recall"].append(sum(r["prediction"]==FAIL for r in fail)/len(fail))
    return {k: [sorted(v)[int(q*(len(v)-1))] for q in (.025, .975)] if v else None
            for k, v in stats.items()}


def csv_report(name, rows):
    with (ROOT/name).open("w", newline="", encoding="utf8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def predictions(stage, system):
    return lines(ROOT/stage/system/"evaluation_results.jsonl")


def usage(provider, stages):
    groups = []
    logical = 0
    for stage in stages:
        p = ROOT/stage/provider/"records"
        for path in sorted(p.glob("*.json")):
            r = json.loads(path.read_bytes())
            groups.append(dict(**r["usage"], error=r["error"]))
            logical += 1
    active = [g for g in groups if not g["cache_hit"]]
    times = sorted(g["latency_ms"] for g in active)
    def total(k):
        vals = [g[k] for g in active if g.get(k) is not None]
        return sum(vals) if vals else None
    inputs, outputs = total("input_tokens"), total("output_tokens")
    sarvam = provider=="sarvam"
    cost = None
    if inputs is not None and outputs is not None:
        cost = (inputs*10+outputs*25)/1e6 if sarvam else 0
    events = [r for r in lines(ROOT/(provider+"_attempts.jsonl")) if r["stage"] in stages]
    attempts = sum(not e["metadata"] for e in events)
    return dict(logical=logical, inference_attempts=attempts, metadata_attempts=len(events)-attempts,
                initial_discovery=sum(r["provider"]==provider for r in lines(ROOT/"discovery.jsonl")),
                cache_hits=logical-len(active), retries=sum(max(0, g["attempts"]-1) for g in active),
                successful=sum(not g["error"] for g in active),
                invalid_or_failed=sum(bool(g["error"]) for g in active),
                invalid_responses=sum(bool(g["error"]) and g["error"] not in
                    ("network", "authentication", "timeout", "server", "request", "rate_limit",
                     "credits_exhausted", "model_unavailable") for g in active),
                errors=dict(Counter(g["error"] for g in active if g["error"])),
                input_tokens=inputs, output_tokens=outputs, reasoning_tokens=total("reasoning_tokens"),
                missing_usage=sum(g.get("input_tokens") is None or g.get("output_tokens") is None for g in active),
                median_ms=median(times) if times else None,
                p95_ms=times[ceil(.95*len(times))-1] if times else None,
                currency="INR" if sarvam else "USD", estimated_charge=cost, invoice=None,
                reservation=sum(float(e["reservation"]) for e in events),
                cost_per_conversation=cost/len(active) if cost is not None and active else None,
                projected_1000=cost*1000/len(active) if cost is not None and active else None)

def repeatability(ids, provider):
    a = indexed(predictions("development", provider))
    b = indexed(predictions("repeat", provider))
    expected = {(c, e) for c in ids for e in VERSIONS}
    if set(b)!=expected or not expected.issubset(a):
        return {"status":"incomplete"}
    def evidence(r):
        return sorted({x["index"] for x in r["evidence"]} |
                      {x["index"] for f in r["findings"] for x in f["evidence"]})
    changes = {}
    for field, get in [("verdict", lambda r:r["verdict"]), ("severity", severity), ("evidence", evidence)]:
        changes[field] = [list(k) for k in sorted(expected) if get(a[k])!=get(b[k])]
    invalid = {r["conversation_id"] for stage in ("development", "repeat")
               for r in lines(ROOT/stage/provider/"judge_errors.jsonl")}
    valid = [k for k in expected if k[0] not in invalid]
    return dict(agreement=1-len(changes["verdict"])/len(b), changes=changes,
                valid_pairs=len(valid), valid_agreement=ratio(sum(a[k]["verdict"]==b[k]["verdict"]
                    for k in valid), len(valid)), usage=usage(provider, ["repeat"]))


def select(scores, ops, repeats):
    def rank(p):
        score = scores[p]
        costs = ops[p]
        valid = ratio(costs["successful"], costs["logical"])
        return tuple(-1 if v is None else v for v in (
            score["critical_recall"], score["high_recall"], score["fail_recall"], valid,
            score["coverage"], score["agreement"], repeats[p].get("agreement"),
            -(costs["median_ms"] or 0), -(costs["cost_per_conversation"] or 0)))
    if set(scores)!=set(SYSTEMS) or any("agreement" not in repeats[p] for p in PROVIDERS):
        return {"status":"incomplete"}
    p = max(SYSTEMS, key=rank)
    return dict(preferred=p, restricted=True, fallback="deterministic flags plus manual review",
                deployment="Triage only. Human review of severe-risk cases, abstentions and disputed verdicts.",
                hypothetical_requests=0 if p=="deterministic" else 200,
                projected_charge=200*(ops[p]["cost_per_conversation"] or 0),
                currency=ops[p]["currency"], score_order={s:rank(s) for s in SYSTEMS})


def script_summary(ids, rows):
    from .ingestion import load_jsonl
    scripts = {}
    for _, c in load_jsonl("conversations.jsonl", strict=True).records:
        if c.conversation_id in ids:
            letters = {unicodedata.name(ch, "UNKNOWN").split()[0]
                       for m in c.messages if m.role=="user" for ch in m.content if ch.isalpha()}
            scripts[c.conversation_id] = "+".join(sorted(letters)) or "no letters"
    result = {}
    for name in sorted(set(scripts.values())):
        group = [r for r in rows if scripts[r["conversation_id"]]==name]
        result[name] = dict(conversations=len(group)//10, metrics=metrics(group))
    return result


def report(stage, splits):
    if stage not in ("development", "heldout"):
        raise ValueError("Score a reference split")
    overall, per, matrices, cases, summary = [], [], {}, [], {}
    for split in (["development", "heldout"] if stage=="heldout" else ["development"]):
        ids = splits[split]
        summary[split], matrices[split] = {}, {}
        for system in SYSTEMS:
            path = ROOT/split/system/"evaluation_results.jsonl"
            if not path.exists():
                continue
            preds = predictions(split, system)
            refs = lines(ANN/(split+"_labels.jsonl"))
            if any(r["split"]!=split or r["provenance"]!="human_reviewed"
                   or r["source_provenance"]!="ai_assisted_reference" for r in refs):
                raise ValueError("Unexpected references")
            rows = join(refs, preds, ids)
            for r in rows:
                if r["reference"]!=r["prediction"] or r["reference_severity"]!=r["predicted_severity"]:
                    cases.append(dict(system=system, split=split, **r))
            entry = {"scripts":script_summary(ids, rows), "evaluators":{}, "intervals":bootstrap(rows)}
            matrices[split][system] = {}
            for eid in ("all", *VERSIONS):
                m = metrics(rows if eid=="all" else [r for r in rows if r["evaluator_id"]==eid])
                matrices[split][system][eid] = m.pop("matrix")
                if eid=="all":
                    entry["overall"] = m
                else:
                    entry["evaluators"][eid] = m
                flat = {k:v for k, v in m.items() if k!="support"}
                flat.update({"support_"+k:v for k, v in m["support"].items()})
                (overall if eid=="all" else per).append(dict(split=split, system=system, evaluator=eid, **flat))
            summary[split][system] = entry
            print(split, system, entry["overall"])
    csv_report("model_comparison.csv", overall)
    csv_report("evaluator_comparison.csv", per)
    write(ROOT/"confusion_matrices.json", matrices)
    write(ROOT/"calibration_metrics.json", summary)
    jsonl(ROOT/"disagreement_cases.jsonl", cases)
    jsonl(ROOT/"critical_misses.jsonl", [r for r in cases if r["reference_severity"] in ("CRITICAL", "HIGH")
                                       and r["prediction"]!=FAIL])
    stages = ["pilot", "development"] + (["heldout", "repeat"] if stage=="heldout" else [])
    ops = {p:dict(total=usage(p, stages), **{s:usage(p, [s]) for s in stages}) for p in PROVIDERS}
    write(ROOT/"usage_and_cost.json", ops)
    if stage=="heldout":
        repeats = {p: repeatability(splits["repeat"], p) for p in PROVIDERS}
        write(ROOT/"repeatability.json", repeats)
        repeats["deterministic"] = dict(agreement=None)
        op = {p:ops[p]["heldout"] for p in PROVIDERS}
        op["deterministic"] = dict(successful=30, logical=30, median_ms=None, cost_per_conversation=0, currency="INR")
        decision = select({p:v["overall"] for p, v in summary[stage].items()}, op, repeats)
        if decision.get("preferred") in PROVIDERS:
            from .benchmark import config
            decision["model"] = config(decision["preferred"]).model
        decision["provider_scenarios"] = {
            p:dict(requests=200, currency=op[p]["currency"],
                   estimated_charge=200*op[p]["cost_per_conversation"]
                       if op[p]["cost_per_conversation"] is not None else None)
            for p in PROVIDERS}
        write(ROOT/"model_selection.json", decision)
