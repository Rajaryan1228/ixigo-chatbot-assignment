"""Single-worker, development-only M8.1 pilot. Dry run unless explicitly authorized."""
import argparse
import json
import os
from pathlib import Path
import re
import time

from dotenv import load_dotenv

from .benchmark import ANN, ROOT, baseline, digest, jsonl, lines, read, write
from .calibration import join, metrics
from .corrective import VERSION, accepted_stats, build, fuse_events, isolate
from .judges.base import ProviderError
from .judges.groq import Settings, Groq, estimate, schema
from .judges.privacy import VERSION as MASK, project
from .judges.schemas import Compact

OUT = Path("outputs/groq_pilot")
CFG = Path("configs/groq/development.json")
FIRST = ["conv_0156", "conv_0134", "conv_0148"]
SMOKE = [{"role":"user", "content":'Synthetic schema check. Return conversation_id "probe" and an empty decisions array.'}]


def prepare(c, rows):
    messages = build(c, rows, VERSION)
    data = json.loads(messages[1]["content"])
    if data["messages"] != project(c) or re.search(r"@|\d{6,}", json.dumps(data["messages"])):
        raise ValueError("privacy preflight")
    messages[1]["content"] = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return messages


def budget(cfg, ledger, size, remaining):
    if size > cfg.tpm:
        raise ProviderError("oversize")
    if len(ledger) >= cfg.max_requests:
        raise ProviderError("request_limit")
    if sum(x["reserved"] for x in ledger)+size > min(remaining, cfg.token_budget):
        raise ProviderError("token_limit")
    if not ledger:
        return 0
    prev = ledger[-1]
    h = prev.get("headers", {})
    if prev.get("pending"):
        raise ProviderError("interrupted_attempt")
    if len(ledger)==1 and prev.get("id")=="probe" and prev.get("error")=="authentication" and not h:
        # One separately initiated synthetic diagnostic against user-confirmed fresh quota.
        return max(0, prev["end"]+61-time.time())
    if int(h.get("x-ratelimit-remaining-requests", 0)) < 1:
        raise ProviderError("unknown_or_exhausted_daily_quota")
    if int(h.get("x-ratelimit-limit-tokens", 0)) < size or "x-ratelimit-remaining-tokens" not in h:
        raise ProviderError("unknown_or_insufficient_tpm")
    # Every group consumes over half the minute target. Wait a full rolling window.
    return max(0, prev["end"] + max(61, 60/cfg.rpm, prev.get("retry_after", 0)) - time.time())


def request(adapter, cfg, cid, messages, ledger, remaining):
    size = estimate(messages, cfg)
    prior = [r for r in ledger if r["id"]==cid]
    for attempt in range(len(prior), 1+cfg.retry_limit):
        delay = budget(cfg, ledger, size, remaining)
        if delay > 180:
            raise ProviderError("retry_later")
        time.sleep(delay)
        item = dict(id=cid, attempt=attempt+1, reserved=size, start=time.time(), pending=True)
        ledger.append(item)
        jsonl(OUT/"attempts.jsonl", ledger)
        started = time.monotonic()
        try:
            reply = adapter.complete(messages, cfg)
            item.update(input_tokens=reply.input_tokens, output_tokens=reply.output_tokens,
                        reasoning_tokens=reply.reasoning_tokens, finish=reply.finish)
            if None not in (reply.input_tokens, reply.output_tokens):
                item["reserved"] = max(size, reply.input_tokens+reply.output_tokens)
            return reply.content
        except ProviderError as exc:
            item.update(getattr(adapter, "usage", {}))
            if item.get("input_tokens") is not None and item.get("output_tokens") is not None:
                item["reserved"]=max(size, item["input_tokens"]+item["output_tokens"])
            item["error"] = exc.code
            item["http_status"] = getattr(adapter, "http_status", None)
            if exc.code == "rate_limit":
                retry = adapter.headers.get("retry-after", "")
                if not re.fullmatch(r"\d+(\.\d+)?", retry):
                    raise
                item["retry_after"] = float(retry)
            if exc.code not in ("rate_limit", "server") or attempt == cfg.retry_limit:
                raise
        finally:
            item.update(end=time.time(), pending=False, latency_ms=round((time.monotonic()-started)*1000, 2),
                        headers=adapter.headers)
            jsonl(OUT/"attempts.jsonl", ledger)
    raise ProviderError("attempts_exhausted")


def validate_group(raw, n, c, rows):
    accepted, faults = isolate(raw, c, rows, compact=True)
    try:
        Compact.model_validate_json(raw)
        structural = True
    except ValueError:
        structural = False
    expected = [r.evaluator_id for r in rows if r.reviews]
    predictions = [fuse_events(r, accepted.get(r.evaluator_id), n) if r.reviews else r for r in rows]
    return dict(conversation_id=c.conversation_id, expected=expected, structural=structural,
                status="full" if not faults else ("partial" if accepted else "rejected"),
                decisions={k:[e.model_dump(mode="json") for e in v] for k, v in accepted.items()},
                faults=faults, error=None, predictions=[r.model_dump(mode="json") for r in predictions])


def unavailable(n, c, rows, error):
    record=validate_group(json.dumps(dict(conversation_id=c.conversation_id, decisions=[])), n, c, rows)
    record.update(error=error, structural=False, faults={k:"unavailable" for k in record["expected"]})
    return record


def cached(path, identity):
    if path.exists():
        record=read(path)
        if record["identity"] != identity:
            raise ProviderError("cache_mismatch")
        return record


def run(mode, remaining):
    cfg=Settings.model_validate_json(CFG.read_bytes())
    receipt=read(ANN/"finalization.json")
    for name in ("development_ids.json", "development_labels.jsonl", "sample_manifest.json"):
        if digest((ANN/name).read_bytes()) != receipt["hashes"][name]:
            raise ValueError("split changed")
    original=read(OUT/"baseline.json")["sha256"]
    for name in ("conversations.jsonl", "policy.md", "outputs/annotation/finalization.json"):
        if digest(Path(name).read_bytes()) != original[name]:
            raise ValueError("source changed")
    dev=read(ANN/"development_ids.json")
    ids=FIRST+[cid for cid in dev if cid not in FIRST]
    if len(dev)!=10 or set(ids)!=set(dev):
        raise ValueError("development only")
    jobs={c.conversation_id:(n, c, rows, prepare(c, rows)) for n, c, rows in baseline(ids)}
    probe=cfg.model_copy(update={"max_output_tokens":512, "retry_limit":0})
    sizes={"probe":estimate(SMOKE, probe), **{cid:estimate(job[3], cfg) for cid, job in jobs.items()}}
    write(OUT/"dry_run.json", dict(estimates=sizes, total=sum(sizes.values()), mask=MASK))
    print("Offline estimates", sizes, sum(sizes.values()), flush=True)
    if mode=="dry":
        return
    load_dotenv(".env", override=False, interpolate=False)
    if not os.getenv(cfg.api_key_env):
        raise ValueError("missing key")
    ledger=lines(OUT/"attempts.jsonl")
    manifest=dict(model=cfg.model, mask=MASK, config=read(CFG), schema=schema(), ids=ids,
                  selection="Both development failures, then exchange and escalation, then manifest order.",
                  prompt_hashes={k:digest(json.dumps(v[3]).encode()) for k, v in jobs.items()})
    path=OUT/"run_manifest.json"
    if path.exists() and read(path)!=manifest:
        raise ValueError("configuration changed")
    write(path, manifest)
    adapter=Groq()
    records=[]
    hits=0
    stop=None
    smoke=OUT/"smoke.json"
    try:
        diagnostic = mode=="smoke" and len(ledger)==1 and ledger[0].get("error")=="authentication"
        if diagnostic:
            write(OUT/"initial_smoke.json", read(smoke))
            probe=probe.model_copy(update={"retry_limit":1})
        if not smoke.exists() or diagnostic:
            try:
                raw=request(adapter, probe, "probe", SMOKE, ledger, remaining)
                result=Compact.model_validate_json(raw)
                ok=result.conversation_id=="probe" and result.decisions==[]
                write(smoke, dict(success=ok, model=cfg.model, strict=True, usage=ledger[-1]))
            except (ValueError, ProviderError) as exc:
                write(smoke, dict(success=False, error=getattr(exc, "code", "invalid_response")))
        if not read(smoke)["success"]:
            raise ProviderError("smoke_failed")
        if mode=="smoke":
            return
        for cid in ids:
            if len(records)==3:
                stats=accepted_stats(records)
                if stats["valid_rate"]<.8 or not all(r["structural"] and r["decisions"] for r in records):
                    raise ProviderError("initial_gate")
            n, c, rows, messages=jobs[cid]
            identity=digest(json.dumps([manifest, cid], sort_keys=True).encode())
            target=OUT/"records"/(cid+".json")
            record=cached(target, identity)
            if record:
                hits+=1
            else:
                try:
                    last=next((r for r in reversed(ledger) if r["id"]==cid), {})
                    if last.get("error")=="truncated":
                        raise ProviderError("truncated")
                    raw=request(adapter, cfg, cid, messages, ledger, remaining)
                    record=validate_group(raw, n, c, rows)
                except ProviderError as exc:
                    if exc.code!="truncated":
                        raise
                    record=unavailable(n, c, rows, exc.code)
                except (ValueError, RecursionError):
                    record=validate_group(json.dumps(dict(conversation_id=cid, decisions=[])), n, c, rows)
                    record.update(error="invalid_envelope", structural=False)
                record["identity"]=identity
                write(target, record)
            records.append(record)
            print(cid, record["status"], len(record["decisions"]), record["faults"], flush=True)
            if record["error"] and record["error"]!="truncated":
                raise ProviderError(record["error"])
    except ProviderError as exc:
        stop=exc.code
        print("Stopped", stop, flush=True)
    finally:
        summarize(records, ledger, hits, stop)
    if stop:
        raise SystemExit(2)


def summarize(records, ledger, hits, stop):
    ids=[r["conversation_id"] for r in records]
    usage={k:sum(r[k] for r in ledger if r.get(k)!=None) if any(r.get(k)!=None for r in ledger) else None
           for k in ("input_tokens", "output_tokens", "reasoning_tokens", "latency_ms")}
    write(OUT/"judge_usage.json", dict(**usage, cache_hits=hits, attempts=len(ledger),
          responses=sum(r.get("finish")=="stop" for r in ledger)))
    write(OUT/"quota.json", dict(reserved=sum(x["reserved"] for x in ledger), stop=stop,
          headers=ledger[-1].get("headers") if ledger else None))
    jsonl(OUT/"judge_errors.jsonl", [x for x in ledger if x.get("error")]+[
          dict(id=r["conversation_id"], faults=r["faults"]) for r in records if r["faults"]])
    write(OUT/"acceptance.json", dict(**accepted_stats(records), structural=sum(r["structural"] for r in records)))
    if not ids:
        return
    refs=[r for r in lines(ANN/"development_labels.jsonl") if r["conversation_id"] in ids]
    predictions=[p for r in records for p in r["predictions"]]
    jsonl(OUT/"evaluation_results.jsonl", predictions)
    systems={"groq":predictions}
    for sys in ("deterministic", "gemini", "sarvam"):
        systems[sys]=[r for r in lines(ROOT/"development"/sys/"evaluation_results.jsonl") if r["conversation_id"] in ids]
    semantic=[]
    for r in records:
        for eid, events in r["decisions"].items():
            verdicts={e["verdict"] for e in events}
            verdict=next(v for v in ("FAIL", "INDETERMINATE", "PASS", "NOT_APPLICABLE") if v in verdicts)
            semantic.append(dict(conversation_id=r["conversation_id"], evaluator_id=eid, verdict=verdict))
    if semantic:
        systems["groq_events_only"]=semantic
    scores={}
    matrices={}
    details={}
    for sys, preds in systems.items():
        paired=join(refs, preds, ids)
        score=metrics(paired)
        matrices[sys]=score.pop("matrix")
        scores[sys]=score
        for x in paired:
            key=x["conversation_id"]+"/"+x["evaluator_id"]
            details.setdefault(key, dict(reference=x["reference"]))[sys]=x["prediction"]
    if not semantic:
        scores["groq_events_only"]=None
        matrices["groq_events_only"]=None
    write(OUT/"comparison.json", dict(ids=ids, metrics=scores))
    write(OUT/"confusion.json", matrices)
    write(OUT/"disagreements.json", {k:v for k, v in details.items() if len(set(v.values()))>1 or "FAIL" in v.values()})


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--authorize", choices=["smoke", "development"], default="dry")
    parser.add_argument("--daily-headroom", type=int, default=0, help="Confirmed available tokens before M8.1")
    args=parser.parse_args()
    with (OUT/".session").open("a+b") as lock:
        if os.name=="nt":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
        run(args.authorize, args.daily_headroom)
