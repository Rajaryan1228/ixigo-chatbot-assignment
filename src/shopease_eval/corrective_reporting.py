"""Summaries for a post-hoc rerun. No inference or tuning."""
import csv
from collections import Counter
from statistics import median

from .calibration import metrics, join, bootstrap
from .corrective import (ANN, ORIGINAL, OUT, PROVIDERS, MODELS, VERSIONS, cost, accepted_stats,
                         read, lines, write, jsonl, records_for)


def usage(records, provider):
    active = [r["usage"] for r in records if not r.get("reused_pilot")]
    def total(k):
        values = [r[k] for r in active if r.get(k) is not None]
        return sum(values) if values else None
    inputs, outputs = total("input_tokens"), total("output_tokens")
    cached = total("cached_input_tokens")
    charge = None
    if inputs is not None and outputs is not None:
        charge = cost(inputs, outputs, cached) if provider=="sarvam" else 0
    return dict(attempts=total("attempts"), groups=len(active), reused=len(records)-len(active),
                retries=sum(max(0, r["attempts"]-1) for r in active),
                input_tokens=inputs, output_tokens=outputs, cached_input_tokens=cached,
                reasoning_tokens=total("reasoning_tokens"),
                missing_usage=sum(r.get("input_tokens") is None or r.get("output_tokens") is None
                                  for r in active),
                median_ms=median(r["latency_ms"] for r in active) if active else None,
                currency="INR" if provider=="sarvam" else "USD", estimated_charge=charge,
                projected_200=charge*200/len(active) if charge is not None and active else None)


def flat(path, table):
    with path.open("w", encoding="utf8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(table[0]))
        w.writeheader()
        w.writerows(table)


def report(splits):
    original = read(ORIGINAL/"calibration_metrics.json")
    costs, quality, scores, comparisons, cases = {}, {}, {}, [], []
    for provider in PROVIDERS:
        unique = []
        costs[provider], quality[provider] = {}, {}
        for stage in ("pilot", "development", "heldout"):
            folder = OUT/stage/provider
            if not (folder/"acceptance.json").exists():
                continue
            records = records_for(provider, stage, splits)
            costs[provider][stage] = usage(records, provider)
            unique.extend(r for r in records if not r.get("reused_pilot"))
            accepted = accepted_stats(records)
            events = [e for r in records for v in r["decisions"].values() for e in v]
            accepted["validated_events"] = len(events)
            accepted["events_with_evidence"] = sum(bool(e["evidence"]) for e in events)
            accepted["evidence_errors"] = sum(n for k, n in accepted["faults"].items() if k in
                {"future evidence", "missing evidence", "assistant anchor", "outside question",
                 "event", "repeated evidence"})
            accepted["per_evaluator"] = {eid:dict(valid=sum(eid in r["decisions"] for r in records),
                errors=dict(Counter(r["faults"][eid] for r in records if eid in r["faults"])))
                for eid in VERSIONS}
            quality[provider][stage] = accepted
        costs[provider]["total"] = usage(unique, provider)
        ledger = lines(OUT/(provider+"_ledger.jsonl"))
        costs[provider]["total"].update(metadata=sum(e["metadata"] for e in ledger),
            reservation_inr=round(sum(e["reserved_inr"] for e in ledger), 6))
        print(provider, costs[provider]["total"])
    write(OUT/"usage_and_cost.json", costs)
    write(OUT/"structural_acceptance.json", quality)
    for stage in ("development", "heldout"):
        if not all(stage in quality[p] for p in PROVIDERS):
            continue
        refs = lines(ANN/(stage+"_labels.jsonl"))
        scores[stage] = {}
        for provider in ("deterministic", *PROVIDERS):
            path = (ORIGINAL if provider=="deterministic" else OUT)/stage/provider/"evaluation_results.jsonl"
            predictions = lines(path)
            rows = join(refs, predictions, splits[stage])
            for r in rows:
                if r["reference"]!=r["prediction"] or r["reference_severity"]!=r["predicted_severity"]:
                    cases.append(dict(stage=stage, provider=provider, **r))
            current = dict(overall=metrics(rows), intervals=bootstrap(rows), evaluators={})
            scores[stage][provider] = current
            for eid in ("all", *VERSIONS):
                old = original[stage][provider]
                if eid=="all":
                    a, b = old["overall"], current["overall"]
                else:
                    a = old["evaluators"][eid]
                    b = metrics([r for r in rows if r["evaluator_id"]==eid])
                    current["evaluators"][eid] = b
                row = dict(stage=stage, provider=provider, evaluator=eid)
                for k in ("agreement", "kappa", "fail_precision", "fail_recall", "fail_f1", "coverage",
                          "abstention_rate", "critical_recall", "high_recall", "critical_missed", "high_missed"):
                    row["original_"+k], row["revised_"+k] = a[k], b[k]
                comparisons.append(row)
    if not scores:
        return
    write(OUT/"calibration_metrics.json", scores)
    jsonl(OUT/"disagreement_cases.jsonl", cases)
    jsonl(OUT/"critical_misses.jsonl", [r for r in cases if r["reference_severity"] in
          ("HIGH", "CRITICAL") and r["prediction"]!="FAIL"])
    flat(OUT/"model_comparison.csv", [r for r in comparisons if r["evaluator"]=="all"])
    flat(OUT/"evaluator_comparison.csv", [r for r in comparisons if r["evaluator"]!="all"])
    if "heldout" in scores:
        def rank(p):
            m = scores["heldout"][p]["overall"]
            return [v if v is not None else -1 for v in
                (m["critical_recall"], m["high_recall"], m["fail_recall"],
                 quality[p]["heldout"]["valid_rate"], m["coverage"], m["agreement"],
                 -costs[p]["heldout"]["median_ms"], -costs[p]["heldout"]["estimated_charge"])]
        best = max(PROVIDERS, key=rank)
        write(OUT/"model_selection.json", dict(analysis="post-hoc corrective", preferred=MODELS[best],
            ranks={p:rank(p) for p in PROVIDERS}, repeatability=None,
            usage="Triage only. Mandatory human review. Retain deterministic findings.",
            projected_requests=200, projected_cost=costs[best]["heldout"]["projected_200"],
            currency=costs[best]["heldout"]["currency"]))
