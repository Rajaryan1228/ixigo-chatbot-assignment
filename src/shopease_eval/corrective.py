"""Bounded post-hoc corrective study. Original benchmark is read-only."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
from statistics import median
import time

from .benchmark import (ROOT as ORIGINAL, ANN, PROVIDERS, VERSIONS, Config, Gemini,
                        Sarvam, ProviderError, attempted, authorize, baseline, build,
                        digest, dispatch, frozen, jsonl, lines, read, write)
from .judges.validation import isolate
from .judges.fusion import fuse_events
from .judges.schemas import output_schema

OUT = Path("outputs/calibration_m6_1")
VERSION = "m6.1-c1"
MODELS = {"gemini":"gemini-3.5-flash-lite", "sarvam":"sarvam-105b"}
ORDER = ["critical_recall", "high_recall", "fail_recall", "valid_rate", "coverage",
         "agreement", "repeatability if measured", "lower latency", "lower cost"]


def cost(inputs, outputs, cached=None):
    if not 0 <= (cached or 0) <= inputs or outputs < 0:
        raise ValueError("Invalid usage")
    return (10*inputs + 25*outputs - 9.75*(cached or 0))/1e6


def settings(provider):
    cfg = Config.model_validate_json(Path(f"configs/m61_{provider}.json").read_bytes())
    if (cfg.provider != provider or cfg.model != MODELS[provider] or cfg.prompt_version != VERSION
            or cfg.concurrency != 1 or cfg.max_requests != 43 or cfg.retry_limit != 1
            or cfg.max_output_tokens != 4096 or not cfg.json_mode):
        raise ValueError("Unapproved configuration")
    return cfg


def verify():
    old = read(OUT/"original_hashes.json")
    current = {p.as_posix():digest(p.read_bytes()) for p in ORIGINAL.rglob("*") if p.is_file()}
    if old != current:
        raise ValueError("Original benchmark changed")
    for name, sha in read(ORIGINAL/"integrity.json")["sources"].items():
        if digest(Path(name).read_bytes()) != sha:
            raise ValueError("Authoritative source changed")
    return frozen()


def fingerprint():
    package = Path(__file__).parent
    files = sorted([*package.rglob("*.py"), *package.glob("policy*.json")])
    return dict(prompt=VERSION, version=VERSIONS, policy="3.2", priority=ORDER,
                code={p.relative_to(package).as_posix():digest(p.read_bytes()) for p in files},
                settings={p:settings(p).model_dump() for p in PROVIDERS},
                schema=output_schema(VERSION), manifest=digest((ANN/"sample_manifest.json").read_bytes()),
                analysis="post-hoc corrective, previously inspected held-out split")


class Limits:
    def __init__(self, provider, stage):
        self.provider, self.stage = provider, stage
        self.path = OUT/(provider+"_ledger.jsonl")
        self.events = lines(self.path)
        self.cid = None

    def reserve(self, size):
        meta = size is None
        count = sum(e["metadata"]==meta for e in self.events)
        if count >= (4 if meta else 43):
            raise ProviderError("request_limit")
        reserved = Decimal(0)
        if not meta:
            if self.provider=="sarvam":
                reserved = Decimal("0.2155")  # (7000*10+4096*25)*1.25 / 1e6
                if reserved*(count+1)>10:
                    raise ProviderError("budget_limit")
            elif self.events:
                last = max((e["start"] for e in self.events if not e["metadata"]), default=0)
                time.sleep(max(0, last+6-time.time()))
        self.events.append(dict(stage=self.stage, conversation_id=self.cid, metadata=meta,
                                start=time.time(), reserved_inr=float(reserved)))
        jsonl(self.path, self.events)


def process(n, c, rows, cfg, provider, ledger):
    msgs = build(c, rows, VERSION)
    size = len(json.dumps(msgs, ensure_ascii=False).encode())
    if size > cfg.max_prompt_bytes:
        raise ValueError("No input truncation")
    stats = dict(attempts=0, latency_ms=0, retry_causes=[], prompt_bytes=size)
    ledger.cid = c.conversation_id
    expected = [r.evaluator_id for r in rows if r.reviews]
    accepted, faults, error = {}, {}, None
    try:
        raw = dispatch(provider, cfg, msgs, ledger, size, stats)
        accepted, faults = isolate(raw, c, rows, compact=True)
    except ProviderError as exc:
        if exc.code in ("request_limit", "budget_limit"):
            raise
        error = exc.code
    except (ValueError, RecursionError):
        error = "unsafe_envelope"
    if error:
        faults = {eid:"unavailable" for eid in expected}
    status = "full" if not faults else ("partial" if accepted else "rejected")
    decisions = {k:[d.model_dump(mode="json") for d in v] for k, v in accepted.items()}
    predictions = [fuse_events(r, accepted.get(r.evaluator_id), n) if r.reviews else r for r in rows]
    return dict(conversation_id=c.conversation_id, model=cfg.model, status=status,
                expected=expected, decisions=decisions, faults=faults, error=error, usage=stats,
                predictions=[r.model_dump(mode="json") for r in predictions])


def accepted_stats(records):
    counts = Counter(r["status"] for r in records)
    errors = Counter(code for r in records for k, code in r["faults"].items() if k in r["expected"])
    valid = sum(len(r["decisions"]) for r in records)
    total = sum(len(r["expected"]) for r in records)
    return dict(groups=len(records), full=counts["full"], partial=counts["partial"],
                rejected=counts["rejected"], valid=valid, expected=total,
                valid_rate=valid/total if total else None, missing=errors["missing"],
                unavailable=errors["unavailable"],
                invalid=total-valid-errors["missing"]-errors["unavailable"],
                unexpected=sum(k.startswith("unexpected_") for r in records for k in r["faults"]),
                truncated=sum(r["error"]=="truncated" for r in records), faults=dict(errors),
                coverage=sum(p["verdict"]!="INDETERMINATE" for r in records for p in r["predictions"])
                         /sum(len(r["predictions"]) for r in records) if records else None)


def path_for(provider, stage, cid):
    return OUT/stage/provider/"records"/(cid+".json")


def records_for(provider, stage, splits):
    ids = splits["development"][:3] if stage=="pilot" else splits[stage]
    return [read(path_for(provider, stage, cid)) for cid in ids]


def gate(splits):
    for p in PROVIDERS:
        stats = accepted_stats(records_for(p, "pilot", splits))
        if stats["valid_rate"] < .5 or stats["full"]+stats["partial"] < 2:
            raise ValueError("Pilot insufficient. Stop.")


def run(provider, stage, splits, approved, free):
    cfg = settings(provider)
    authorize(cfg, False, approved)
    if provider=="gemini" and not free:
        raise ValueError("Free tier confirmation required")
    if stage!="pilot":
        gate(splits)
    fp = fingerprint()
    path = OUT/"pilot_manifest.json"
    if not path.exists() and stage=="pilot":
        write(path, fp)
    if read(path)!=fp:
        raise ValueError("Pilot configuration changed")
    if stage=="heldout" and read(OUT/"prompt_freeze_manifest.json")!=fp:
        raise ValueError("Frozen configuration changed")
    ids = splits["development"][:3] if stage=="pilot" else splits[stage]
    ledger = Limits(provider, stage)
    adapter = Gemini() if provider=="gemini" else Sarvam()
    folder = OUT/stage/provider
    results = []
    try:
        for n, c, rows in baseline(ids):
            cid = c.conversation_id
            target = path_for(provider, stage, cid)
            if target.exists():
                rec = read(target)
            elif stage=="development" and cid in ids[:3]:
                rec = read(path_for(provider, "pilot", cid))
                rec["reused_pilot"] = True
                write(target, rec)
            else:
                if provider=="gemini" and adapter.client is None:
                    check = dict(attempts=0, latency_ms=0, retry_causes=[])
                    attempted(lambda:adapter.verify(cfg), cfg, ledger, None, check)
                    write(folder/"preflight.json", check)
                rec = process(n, c, rows, cfg, adapter, ledger)
                write(target, rec)
            results.append(rec)
            print(provider, stage, cid, rec["status"], len(rec["decisions"]), rec["error"],
                  rec["usage"], flush=True)
            if rec["error"] in ("request", "rate_limit", "model_unavailable", "credits_exhausted",
                                "authentication", "unsupported_parameters"):
                raise ProviderError(rec["error"])
    finally:
        if provider=="gemini" and adapter.client:
            adapter.client.close()
        write(folder/"acceptance.json", accepted_stats(results))
        jsonl(folder/"validation_errors.jsonl", [
            {k:r[k] for k in ("conversation_id", "faults", "error")} for r in results if r["faults"]])
        jsonl(folder/"evaluation_results.jsonl", [p for r in results for p in r["predictions"]])
    print(accepted_stats(results))


def replay():
    result = {}
    for p in PROVIDERS:
        groups, valid, unavailable = 0, 0, 0
        for stage in ("pilot", "development", "heldout", "repeat"):
            for path in (ORIGINAL/stage/p/"records").glob("*.json"):
                obj = read(path)
                if not obj["response"]:
                    unavailable += 1
                    continue
                n, c, rows = next(baseline([obj["conversation_id"]]))
                accepted, errors = isolate(json.dumps(obj["response"]), c, rows)
                groups += 1
                valid += len(accepted)
                if errors:
                    raise ValueError("Replay changed accepted output")
        result[p] = dict(minimized_groups=groups, decisions=valid, raw_unavailable=unavailable)
    write(OUT/"offline_replay.json", result)
    print(result)


def execute():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("verify", "pilot", "development", "freeze", "heldout", "report"))
    parser.add_argument("--provider", choices=PROVIDERS)
    parser.add_argument("--authorize-external", action="store_true")
    parser.add_argument("--confirm-free-tier", action="store_true")
    args = parser.parse_args()
    splits = verify()
    if args.action=="verify":
        replay()
        print("M6 files, authoritative sources and nine annotation hashes verified")
    elif args.action=="freeze":
        gate(splits)
        for p in PROVIDERS:
            records_for(p, "development", splits)
        if read(OUT/"pilot_manifest.json")!=fingerprint():
            raise ValueError("Configuration changed")
        write(OUT/"prompt_freeze_manifest.json", fingerprint())
    elif args.action=="report":
        from .corrective_reporting import report
        report(splits)
    else:
        if not args.provider:
            parser.error("provider required")
        run(args.provider, args.action, splits, args.authorize_external, args.confirm_free_tier)


def main():
    import os
    with (OUT/".session").open("a+b") as guard:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        execute()


if __name__=="__main__":
    main()
