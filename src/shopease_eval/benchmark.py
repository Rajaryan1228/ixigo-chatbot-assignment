"""Frozen M6 experiment. Only the scoring path reads reference verdicts."""
import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import random
import time

from .annotation import atomic, digest, encode
from .context import Context
from .ingestion import load_jsonl
from .judges import cache
from .judges.base import Config, ProviderError
from .judges.fusion import fuse
from .judges.gemini import Gemini
from .judges.prompts import build
from .judges.runner import attempted, authorize, dispatch, price
from .judges.sarvam import Sarvam
from .judges.validation import validate
from .runner import evaluate, VERSIONS

ROOT = Path("outputs/calibration")
ANN = Path("outputs/annotation")
PROVIDERS = ("gemini", "sarvam")
SYSTEMS = ("deterministic", *PROVIDERS)
SEED = 20261220
CRITERIA = ["critical and high recall", "end-to-end FAIL recall", "valid responses",
            "coverage", "agreement", "repeatability", "latency", "cost"]


def read(path):
    return json.loads(path.read_bytes())


def lines(path):
    return [json.loads(x) for x in path.read_bytes().splitlines()] if path.exists() else []


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic(path, encode(value))


def jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic(path, b"".join((json.dumps(row, sort_keys=True)+"\n").encode() for row in rows))


def frozen():
    receipt = read(ANN / "finalization.json")
    if receipt["final_labels"] != 400 or len(receipt["hashes"]) != 9:
        raise ValueError("Incomplete receipt")
    for name, sha in receipt["hashes"].items():
        if digest((ANN / name).read_bytes()) != sha:
            raise ValueError("Receipt mismatch")
    manifest = read(ANN / "sample_manifest.json")
    dev, held = manifest["development"], manifest["heldout"]
    if len(dev) != 10 or len(held) != 30 or len(set(dev + held)) != 40:
        raise ValueError("Split mismatch")
    for name, field in [("policy.md", "policy_sha256"), ("conversations.jsonl", "input_sha256")]:
        if digest(Path(name).read_bytes()) != manifest[field]:
            raise ValueError("Source changed")
    return dict(development=dev, heldout=held, pilot=dev[:2], repeat=random.Random(SEED).sample(dev, 5))


def config(provider):
    return Config.model_validate_json(Path(f"configs/m6_{provider}.json").read_bytes())


def signature():
    pkg = Path(__file__).parent
    files = sorted([*pkg.rglob("*.py"), *pkg.glob("policy*.json")])
    return dict(code={p.relative_to(pkg).as_posix(): digest(p.read_bytes()) for p in files},
                configs={p: config(p).model_dump() for p in PROVIDERS},
                evaluators=VERSIONS, policy="3.2", selection=CRITERIA,
                manifest=digest((ANN / "sample_manifest.json").read_bytes()))


def freeze():
    path = ROOT / "prompt_freeze_manifest.json"
    current = signature()
    if path.exists() and read(path) != current:
        raise ValueError("Frozen implementation changed")
    if not path.exists():
        for p in PROVIDERS:
            if len(lines(ROOT / "development" / p / "evaluation_results.jsonl")) != 100:
                raise ValueError("Finish development first")
        write(path, current)


def experiment():
    splits = frozen()
    manifest = dict(splits=splits, seed=SEED, selection=CRITERIA, max_logical=47,
                    max_inference=50, max_discovery=10, concurrency=1, retries=1,
                    currency={"sarvam": "INR", "gemini": "USD"}, sarvam_cap=20,
                    gemini_free_only=True, reference="AI-assisted, human-reviewed")
    path = ROOT / "benchmark_manifest.json"
    if path.exists() and read(path) != manifest:
        raise ValueError("Experiment changed")
    write(path, manifest)
    return splits


class Ledger:
    """Durable, conservative reservations include failed attempts and metadata."""
    def __init__(self, cfg, stage, cap, budget, root=ROOT):
        self.cfg, self.stage = cfg, stage
        self.path = root / (cfg.provider + "_attempts.jsonl")
        self.events = lines(self.path)
        self.discovery = sum(r["provider"] == cfg.provider for r in lines(root / "discovery.jsonl"))
        self.cap = min(50, cap, cfg.max_requests)
        self.budget = Decimal(str(min(budget, 20, cfg.max_budget)))
        self.cid = None
        self.last = 0

    def reserve(self, size):
        meta = size is None
        if meta:
            if self.discovery + sum(r["metadata"] for r in self.events) >= 10:
                raise ProviderError("request_limit")
            amount = Decimal(0)
        else:
            if sum(not r["metadata"] for r in self.events) >= self.cap:
                raise ProviderError("request_limit")
            amount = price(self.cfg, max(19000, size+2000), self.cfg.max_output_tokens) * Decimal("1.25")
            if sum(Decimal(r["reservation"]) for r in self.events)+amount > self.budget:
                raise ProviderError("budget_limit")
            if self.cfg.provider == "gemini" and self.last:
                time.sleep(max(0, 6 - (time.monotonic()-self.last)))
            self.last = time.monotonic()
        self.events.append(dict(stage=self.stage, conversation_id=self.cid, metadata=meta,
                                reservation=str(amount), utc=datetime.now(timezone.utc).isoformat()))
        jsonl(self.path, self.events)


def baseline(ids):
    lookup = {c.conversation_id: (n, c) for n, c in load_jsonl("conversations.jsonl", strict=True).records}
    for cid in ids:
        n, c = lookup[cid]
        yield n, c, evaluate(Context(c, n))


def process(n, c, rows, cfg, adapter, ledger, path, stage):
    cid = c.conversation_id
    messages = build(c, rows, cfg.prompt_version)
    identity = cache.key(cfg, messages, VERSIONS)
    stored = path / "records" / (cid+".json")
    if stored.exists():
        result = read(stored)
        if result["identity"] != identity:
            raise ValueError("Stale checkpoint")
        return result
    if stage == "development":
        pilot = ROOT / "pilot" / cfg.provider / "records" / stored.name
        if pilot.exists() and read(pilot)["identity"] == identity:
            result = read(pilot)
            result["usage"] = dict(cache_hit=True, attempts=0, latency_ms=0, retry_causes=[])
            write(stored, result)
            return result
    stats = dict(attempts=0, latency_ms=0, retry_causes=[], cache_hit=False)
    ledger.cid = cid
    size = len(json.dumps(messages, ensure_ascii=False).encode())
    response, error = None, None
    if size > cfg.max_prompt_bytes:
        raise ValueError("Prompt exceeds reviewed bounds")
    try:
        raw = dispatch(adapter, cfg, messages, ledger, size, stats)
        response = validate(raw, c, rows)
        if {d.evaluator_id for d in response.decisions} != {r.evaluator_id for r in rows if r.reviews}:
            error = "missing_evaluators"
    except ProviderError as exc:
        if exc.code in ("budget_limit", "request_limit"):
            raise
        error = exc.code
    except (ValueError, RecursionError) as exc:
        allowed = {"rule or rationale", "coverage", "applicability", "severity", "missing evidence",
                   "unresolved applicability", "event", "future evidence", "assistant anchor",
                   "repeated evidence", "invalid violation type", "outside question", "unexpected evaluator"}
        error = str(exc) if str(exc) in allowed else "invalid_response"
    decisions = {d.evaluator_id: d for d in response.decisions} if response else {}
    final = [fuse(r, decisions.get(r.evaluator_id), n)[0] if r.reviews else r for r in rows]
    result = dict(identity=identity, conversation_id=cid, usage=stats, error=error,
                  response=response.model_dump(mode="json") if response else None,
                  predictions=[r.model_dump(mode="json") for r in final])
    write(stored, result)
    print(stage, cfg.provider, cid, error or "validated", stats, flush=True)
    return result


def run(args, splits):
    stage, provider = args.stage, args.provider
    path = ROOT / stage / provider
    ids = splits[stage]
    if stage in ("repeat", "heldout") and provider != "deterministic" and not (ROOT/"prompt_freeze_manifest.json").exists():
        raise ValueError("Freeze before live evaluation")
    if provider == "deterministic":
        jsonl(path / "evaluation_results.jsonl",
              [r.model_dump(mode="json") for _, _, rows in baseline(ids) for r in rows])
        return
    cfg = config(provider)
    if cfg.provider != provider or cfg.retry_limit > 1 or cfg.concurrency != 1 or cfg.max_output_tokens > 4096:
        raise ValueError("Outside approved configuration")
    if provider == "gemini" and not args.confirm_free_tier:
        raise ValueError("Free project confirmation required")
    expected = {"sarvam": ("sarvam-105b", 10, 25), "gemini": ("gemini-3.5-flash-lite", .30, 2.50)}
    if (cfg.model, cfg.input_price_per_million, cfg.output_price_per_million) != expected[provider]:
        raise ValueError("Unapproved model or price")
    authorize(cfg, False, args.authorize_external)
    if stage in ("repeat", "heldout"):
        if not (ROOT / "prompt_freeze_manifest.json").exists():
            raise ValueError("Freeze first")
        freeze()
    if stage == "development" and not (ROOT / "pilot" / provider / "judge_usage.json").exists():
        raise ValueError("Pilot first")
    ledger = Ledger(cfg, stage, args.max_attempts, args.max_inr if provider=="sarvam" else 1)
    adapter = Gemini() if provider == "gemini" else Sarvam()
    records = []
    check = dict(attempts=0, latency_ms=0, retry_causes=[])
    try:
        if provider == "gemini" and any(not (path/"records"/(k+".json")).exists() for k in ids):
            attempted(lambda: adapter.verify(cfg), cfg, ledger, None, check)
        for n, c, rows in baseline(ids):
            result = process(n, c, rows, cfg, adapter, ledger, path, stage)
            records.append(result)
            if result["error"] in ("authentication", "credits_exhausted", "model_unavailable",
                                    "rate_limit", "request", "unsupported_parameters"):
                break
    finally:
        if provider == "gemini" and adapter.client:
            adapter.client.close()
        jsonl(path / "evaluation_results.jsonl", [p for r in records for p in r["predictions"]])
        jsonl(path / "judge_results.jsonl", [r["response"] for r in records if r["response"]])
        jsonl(path / "judge_errors.jsonl", [dict(conversation_id=r["conversation_id"], error=r["error"])
                                          for r in records if r["error"]])
        write(path / "judge_usage.json", dict(model=cfg.model, preflight=check,
            groups=[dict(conversation_id=r["conversation_id"], error=r["error"], **r["usage"]) for r in records]))
    if len(records) != len(ids):
        raise ValueError("Stopped on provider error")


@contextmanager
def exclusive():
    ROOT.mkdir(parents=True, exist_ok=True)
    with (ROOT / ".session").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["run", "score", "freeze"])
    parser.add_argument("--provider", choices=SYSTEMS, default="deterministic")
    parser.add_argument("--stage", choices=["pilot", "development", "heldout", "repeat"], default="development")
    parser.add_argument("--authorize-external", action="store_true")
    parser.add_argument("--confirm-free-tier", action="store_true")
    parser.add_argument("--max-attempts", type=int, default=50)
    parser.add_argument("--max-inr", type=float, default=20)
    args = parser.parse_args()
    with exclusive():
        splits = experiment()
        if args.action == "run":
            run(args, splits)
        elif args.action == "freeze":
            freeze()
        else:
            from .calibration import report
            report(args.stage, splits)


if __name__ == "__main__":
    main()
