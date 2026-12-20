"""Freeze selected D requests offline after population selection. No inference adapters invoked."""
from math import ceil
from statistics import mean
import csv
from pathlib import Path
from .dataset_design import DEST, ANN, EIDS, read, save, table, sha, ensure, freeze_ids
from .token_trial import condition, identify, pack, baseline, profile, VERSIONS
from .token_wire import wire

HISTORY=Path("outputs/token_optimization")


def assumptions():
    with (HISTORY/"token_usage.csv").open(encoding="utf8") as f:
        rows=list(csv.DictReader(f))
    result={}
    for p in ["gemini", "groq"]:
        sample=[x for x in rows if x["configuration"]==p+"-D-4096"]
        result[p]=dict(n=len(sample), mean_completion=mean(float(r["output_tokens"]) for r in sample),
                       mean_latency_ms=mean(float(r["latency_ms"]) for r in sample))
    return result


def estimate(records, p, observed):
    count=len(records)
    total=sum(r["estimated_input"] for r in records)
    caps=[r["reserved"] for r in records]
    # Sequential greedy packing with no reset assumptions within a quota window.
    days=1
    used=0
    for value in caps:
        if p=="groq" and used+value>200000:
            days+=1
            used=0
        used+=value
    expected=round(count*observed["mean_completion"])
    return dict(requests=count, estimated_input=total, completion_cap_sum=count*4096,
        estimated_combined_reservation=total+count*4096, peak_request=max(caps),
        expected_completion_proxy=expected, expected_consumption_proxy=total+expected,
        blocked=[r["conversation_id"] for r in records if not r["fits"]],
        daily_windows_if_unused=days if p=="groq" else ceil(count/500),
        minutes_excluding_daily_resets=round(((count-1)*(61 if p=="groq" else 7)
             +count*observed["mean_latency_ms"]/1000)/60, 2))


def freeze(dest=DEST, portable=False):
    groups=read(dest/"population_freeze.json")["groups"]
    ids=groups["calibration"]+groups["representative"]+groups["challenge"]
    ensure(ids==read(dest/"final_evaluation_ids.json") and len(set(ids))==80, "population drift")
    ensure(set(EIDS)==set(VERSIONS), "registry drift")
    history=read(DEST/"preservation.json")["hashes"]
    if not portable:
        ensure(all(sha(f)==h for f, h in history.items()), "historical drift")
    for name in ("BRIEF.md", "policy.md", "conversations.jsonl", "outputs/annotation/finalization.json"):
        ensure(sha(name)==history[name], "source drift")
    settings={p:condition(p, "D", 4096) for p in ("gemini", "groq")}
    models=read(Path("outputs/calibration/prompt_freeze_manifest.json"))
    cases=[]
    # Build local review queues for the chosen 80 only. No provider, inference or prediction exports.
    for n, c, rows in baseline(ids):
        ensure(len(rows)==10 and not any(r.execution_error for r in rows), "invalid baseline")
        subset=next(k for k, v in groups.items() if c.conversation_id in v)
        for p, opt in settings.items():
            messages, contract=pack(c, rows, p, "D")
            size=profile(c, rows, p, "D")[1]
            ensure(contract==wire(True), "schema mismatch")
            cases.append(dict(conversation_id=c.conversation_id, subset=subset, provider=p,
                estimated_input=size, max_completion=4096, reserved=size+4096,
                fits=size+4096<=7500 if p=="groq" else size<=200000, identity=identify(opt, messages, contract)))
    ensure(len({(r["provider"], r["conversation_id"]) for r in cases})==160, "duplicate reservation")
    table(dest/"token_estimates.csv", cases)
    obs=assumptions()
    quotas=dict(currency="USD", spend_ceiling=0, external_requests=0, retries=0, workers=1,
        historical_proxy=obs, availability="Last user dashboard limits and recorded headers only. Live remaining quota unknown.",
        limits=dict(gemini=dict(rpm=15, internal_rpm=10, input_tpm=250000, internal_input_tpm=200000, rpd=500),
                    groq=dict(rpm=10, internal_rpm=8, tpm=8000, internal_combined_tpm=7500, rpd=100, tpd=200000)),
        scenarios={})
    for p in settings:
        quotas["scenarios"][p]={}
        for name, group in {**groups, "additional":ids[30:], "all":ids}.items():
            records=[r for r in cases if r["subset"] in groups and r["conversation_id"] in group and r["provider"]==p]
            quotas["scenarios"][p][name]=estimate(records, p, obs[p])
    save(dest/"quota_feasibility.json", quotas)
    frozen=dict(commit=read(DEST/"preservation.json")["commit"], population=sha(dest/"population_freeze.json"),
        ids=sha(dest/"final_evaluation_ids.json"), policy_version="3.2", evaluators=VERSIONS,
        deterministic=dict(mode="deterministic",
                package_hashes={k:h for k,
                h in history.items() if k.startswith("src/shopease_eval/")}),
        design_sources={p:sha(p) for p in ["src/shopease_eval/dataset_design.py",
                "src/shopease_eval/dataset_freeze.py"]},
        development_privacy="local-v2", candidates=settings,
                wire_schema=wire(True),
                request_identities=sha(dest/"token_estimates.csv"),
        historical_settings=models["configs"], historical_hashes={k:h for k, h in history.items()
        if k.startswith(("configs/", "outputs/calibration/",
                "outputs/full_evaluation/",
                "outputs/root_cause/",
                "outputs/annotation/"))
        or k in ("BRIEF.md", "policy.md", "conversations.jsonl", "requirements-lock.txt", "pyproject.toml")},
        status="proposal only, no provider promotion", frozen_source_snapshot=sha(DEST/"preservation.json"))
    freeze_ids(dest/"configuration_freeze_manifest.json", frozen)
    report=dict(unique_evaluation_ids=len(set(ids)), sizes={k:len(v) for k, v in groups.items()},
        excluded_development=read(ANN/"development_ids.json"),
                calibration_order_preserved=groups["calibration"]==read(ANN/"heldout_ids.json"),
        mutually_exclusive=sum(map(len, groups.values()))==len(set(ids)),
        development_overlap=sorted(set(ids)&set(read(ANN/"development_ids.json"))),
        original_hashes={k:sha(k) for k in ("BRIEF.md", "policy.md", "conversations.jsonl")},
        annotation_receipt=sha(ANN/"finalization.json"),
                annotation_hashes_verified=len(read(ANN/"finalization.json")["hashes"]),
        blank_pairs=500, blank_template_sha256=sha(dest/"reference_annotation_template.jsonl"),
        configuration_manifest_sha256=sha(dest/"configuration_freeze_manifest.json"), external_calls=0,
        original_preservation_entries=len(history))
    ensure(report["calibration_order_preserved"] and report["mutually_exclusive"] and not report["development_overlap"],
            "overlap")
    save(dest/"dataset_integrity_report.json", report)
    return quotas


if __name__=="__main__":
    result=freeze()
    for provider, groups in result["scenarios"].items():
        for key in ("calibration", "additional", "all"):
            print(provider, key, groups[key])
