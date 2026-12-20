"""Offline matched comparisons and separate one-conversation screens."""
import csv
from collections import Counter
from statistics import mean
from shopease_eval.alignment import *
from shopease_eval.calibration import metrics, join, ratio
from shopease_eval.token_wire import PRIOR
from shopease_eval.benchmark import VERSIONS, ANN

def emit(name, rows):
    with (OUT/name).open("w", newline="", encoding="utf8") as f:
        w=csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
        w.writeheader()
        w.writerows(rows)


def classify(pairs):
    m=metrics(pairs)
    tp, fp, fn, tn=[sum((x["reference"]=="FAIL", x["prediction"]=="FAIL")==key for x in pairs)
                 for key in [(True, True), (False, True), (True, False), (False, False)]]
    matrix=m.pop("matrix")
    scores={k:ratio(2*matrix[k][k], sum(matrix[k].values())+sum(row[k] for row in matrix.values())) for k in matrix}
    macro=mean(x for x in scores.values() if x is not None)
    weighted=sum((v or 0)*sum(matrix[k].values()) for k, v in scores.items())/len(pairs)
    return dict(n=len(pairs), TP=tp, FP=fp, FN=fn, TN=tn, precision=ratio(tp, tp+fp), recall=ratio(tp, tp+fn),
                f1=ratio(2*tp, 2*tp+fp+fn), binary_accuracy=(tp+tn)/len(pairs), agreement=m["agreement"],
                kappa=m["kappa"], high_recall=m["high_recall"], critical_recall=m["critical_recall"],
                high_support=sum(r["reference_severity"]=="HIGH" and r["reference"]=="FAIL" for r in pairs),
                critical_support=sum(r["reference_severity"]=="CRITICAL" and r["reference"]=="FAIL" for r in pairs),
                macro_f1=macro, weighted_f1=weighted, coverage=m["coverage"], abstention=m["abstention_rate"]), dict(
                binary_reference_then_prediction_FAIL_first=[[tp, fn], [fp, tn]], four_class=matrix)


def evaluate_records(refs, records):
    ids=[r["conversation_id"] for r in records]
    assert ids==FIRST[:len(ids)]
    pred=[x for r in records for x in r["predictions"]]
    assert len(pred)==len(ids)*10
    truth=[r for r in refs if r["conversation_id"] in ids]
    paired=join(truth, pred, ids)
    sem=[]
    for rec in records:
        for eid, events in rec["decisions"].items():
            v={d["verdict"] for d in events}
            sem.append(dict(conversation_id=rec["conversation_id"], evaluator_id=eid,
                verdict=next(k for k in ("FAIL", "INDETERMINATE", "PASS", "NOT_APPLICABLE") if k in v)))
    return paired, join(truth, sem, ids)


def total(rows, k):
    return sum(float(r[k]) for r in rows) if rows and all(r.get(k) not in ("", None) for r in rows) else None


def compare():
    refs=inputs()
    original=read(OLD/"matched_cases.json")
    hist=list(csv.DictReader((OLD/"token_usage.csv").open()))
    ledger=lines(LEDGER)
    assert ledger[:12]==historical()
    rows=[];per=[];dis=[];mat={};evidence={};effort=[];configs={}
    stats=read(OLD/"completion_analysis.json")
    faults=read(OLD/"validation_analysis.json")
    def add(name, pairs, sem, usage, rel, errors, scope):
        valid=[x for x in sem if not x["absent"]]
        n=len(pairs)
        assert n in (10, 20, 30)
        columns=dict(system=name, scope=scope)
        score, cm=classify(pairs)
        mat[name]=cm
        for eid in VERSIONS:
            sub=[r for r in pairs if r["evaluator_id"]==eid]
            assert len(sub)==n//10
            per.append(dict(**columns, evaluator=eid, **classify(sub)[0]))
        for x in pairs:
            s=next(r for r in sem if (x["conversation_id"], x["evaluator_id"])==(r["conversation_id"], r["evaluator_id"]))
            if x["reference"]!=x["prediction"] or x["reference"]=="FAIL" or (not s["absent"] and s["prediction"]!=x["prediction"]):
                dis.append(dict(**columns, **x, semantic=None if s["absent"] else s["prediction"]))
        counts=Counter(v for item in errors.values() for v in item.values())
        evidence[name]=dict(faults=errors, counts=dict(counts))
        tokens=total(usage, "total")
        latency=total(usage, "latency_ms")
        decisions=sum(r["reference"]==r["prediction"] for r in pairs)
        r=dict(**columns, **score, completion=rel["completed"], schema=rel["structural"], truncation=rel["truncated"],
            valid=len(valid) if not name.startswith("rules") else None,
                    semantic_acceptance=len(valid)/n if not name.startswith("rules") else None,
            conditional_accuracy=ratio(sum(x["reference"]==x["prediction"] for x in valid), len(valid)),
            semantic_tp=sum(x["prediction"]==x["reference"]=="FAIL" for x in valid) if valid else None,
            missing_evidence=counts["missing evidence"]/n if usage else None,
            future_evidence=counts["future evidence"]/n if usage else None,
            input_tokens=total(usage, "input_tokens"), completion_tokens=total(usage, "output_tokens"),
            reasoning_tokens=total(usage, "reasoning_tokens"), total_tokens=tokens,
            correct_per_1000=ratio(decisions*1000, tokens), tp_per_1000=ratio(score["TP"]*1000, tokens),
            mean_latency_ms=latency/(n/10) if latency else None, estimated_usd=0 if usage else None)
        rows.append(r)
        return r

    names=["rules", "gemini-A-4096", "gemini-D-4096", "groq-A-2400", "groq-D-4096", "sarvam-history"]
    for name in names:
        group=original[name]
        use=[r for r in hist if r["configuration"]==name]
        r=add(name, group["pairs"], group["semantic"],
                use,
                stats[name],
                faults[name],
                "matched" if len(group["ids"])==3 else "screen")
        if name in ("rules", "gemini-A-4096", "gemini-D-4096", "groq-A-2400"):
            sub=FIRST[:1]
            key=name+"-screen"
            faults[key]={k:v for k, v in faults[name].items() if k in sub}
            # Historical A response status is uniform on all three cases. D is complete for each.
            add(key, [x for x in group["pairs"] if x["conversation_id"] in sub],
                [x for x in group["semantic"] if x["conversation_id"] in sub],
                [x for x in use if x["id"] in sub], stats[name], faults[key], "screen")
        if name.startswith("gemini"):
            expected=(28, 30, 17408, .8842, 29) if "-A-" in name else (24, 28, 10687, .6679, 27)
            assert (round(r["agreement"]*30), r["valid"],
                    r["total_tokens"],
                    round(r["kappa"],
                    4),
                    round(r["coverage"]*30))==expected
            assert r["precision"]==1 and r["recall"]==.5 and round(r["f1"], 4)==.6667
        if name=="groq-D-4096":
            assert (r["valid"], r["completion"], r["schema"],
                    r["input_tokens"],
                    r["completion_tokens"],
                    r["reasoning_tokens"],
                    r["total_tokens"])==(6,
                    1,
                    1,
                    2720,
                    2504,
                    1878, 5224)
    plan=preflight()
    for stage in STAGES:
        use=[r for r in ledger[12:] if r["configuration"]==stage]
        configs[stage]=dict(**plan[stage], status="NOT_RUN" if not use else "MATCHED" if len(use)==3 else "SCREEN_ONLY",
                case_status={cid:("EXECUTED" if any(x["id"]==cid for x in use) else "NOT_RUN") for cid in FIRST})
        if not use:
            rows.append(dict(system=stage, scope="NOT_RUN"))
            continue
        records=[read(OUT/stage/(r["id"]+".json")) for r in use]
        for rec, u in zip(records, use):
            assert rec["key"]==u["key"]==plan[stage]["cases"][u["id"]]["key"]
        for count in sorted({1, len(records)}):
            group=records[:count]
            taken=use[:count]
            pairs, sem=evaluate_records(refs, group)
            name=stage+"-screen" if count==1 else stage
            rel=dict(completed=mean(x["complete"] for x in taken), structural=mean(x["structural"] for x in taken),
                     truncated=mean(x["error"]=="truncated" for x in taken))
            r=add(name, pairs, sem, taken, rel, {x["conversation_id"]:x["faults"] for x in group},
                  "matched" if count==3 else "screen" if count==1 else "partial")
            if stage.startswith("groq") and count==1:
                effort.append(r)
    write(OUT/"experimental_configurations.json", configs)
    write(OUT/"confusion_matrices.json", mat)
    write(OUT/"evidence_validation_analysis.json", evidence)
    emit("configuration_comparison.csv", rows)
    emit("classification_metrics.csv", [dict(list(r.items())[:19]) for r in rows])
    emit("per_evaluator_metrics.csv", per)
    emit("development_disagreements.csv", dis)
    emit("reasoning_effort_comparison.csv", effort or [dict(system=s, status="NOT_RUN") for s in STAGES[1:]])
    emit("token_usage.csv", [x for x in hist if x["configuration"] in names]+ledger[12:])
    write(OUT/"run_manifest.json", dict(ids=FIRST, reference_count=len(refs), prior_attempts=12,
          source_commit=read(OUT/"baseline.json")["commit"],
                  policy_version="3.2",
                  evaluators=VERSIONS,
                  reference_hash=digest((ANN/"development_labels.jsonl").read_bytes()),
                  ledger_sha256=digest(LEDGER.read_bytes()),
          totals={p:dict(attempts=len([x for x in ledger if x["provider"]==p]),
                    reserved=sum(x["reserved"] for x in ledger if x["provider"]==p)) for p in ["gemini", "groq"]}))
    for r in rows:
        print(r["system"], r.get("n"), r.get("agreement"), r.get("valid"), r.get("TP"), r.get("FP"), r.get("total_tokens"))


if __name__=="__main__":
    compare()
