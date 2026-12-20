"""Grouped scheduling, retry accounting and local hybrid artifacts."""
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from threading import Lock

from . import cache, gemini, sarvam
from .base import Config, Provider, ProviderError
from .fusion import fuse, fuse_events
from .mock import Mock
from .openai_compatible import Chat
from .privacy import VERSION
from .prompts import build, SYSTEM, RUBRICS
from .schemas import Response, REASONS
from .validation import validate, isolate
from ..evaluation import Result
from ..policy import CONFIG_HASH, CONFIG

TRANSIENT = {"rate_limit", "timeout", "network", "server"}
PERMANENT = {"credits_exhausted", "truncated",
        "model_unavailable",
        "authentication",
        "unsupported_parameters",
        "invalid_response",
        "request"}
ARTIFACTS = ("judge_results.jsonl", "judge_errors.jsonl", "judge_usage.json",
             "judge_disagreements.jsonl", "judge_run_manifest.json")


def price(config: Config, inputs: int, outputs: int) -> Decimal | None:
    a, b = config.input_price_per_million, config.output_price_per_million
    if a is None or b is None:
        return None
    return (Decimal(str(a)) * inputs + Decimal(str(b)) * outputs) / 1_000_000


@dataclass
class Limits:
    config: Config
    requests: int = 0
    reserved: Decimal = Decimal(0)
    lock: Lock = field(default_factory=Lock)

    def reserve(self, size: int | None):
        with self.lock:
            if self.requests >= self.config.max_requests:
                raise ProviderError("request_limit")
            if size is None:  # metadata lookup
                self.requests += 1
                return
            estimate = price(self.config, size + 512, self.config.max_output_tokens)
            limit = self.config.max_budget
            if limit is not None and (estimate is None or self.reserved + estimate > Decimal(str(limit))):
                raise ProviderError("budget_limit")
            self.requests += 1
            if estimate is not None:
                self.reserved += estimate


def configuration(args) -> Config:
    settings = json.loads(args.judge_config.read_bytes()) if args.judge_config else {}
    if not isinstance(settings, dict):
        raise ValueError("configuration")
    if args.model:
        settings["model"] = args.model
    parsed = Config.model_validate(settings)
    if args.max_requests is not None:
        settings["max_requests"] = min(parsed.max_requests, args.max_requests)
    if args.cache is not None:
        settings["cache"] = args.cache
    return Config.model_validate(settings)


def configured(config):
    if config.provider in ("gemini", "sarvam"):
        return bool(gemini.credential(config.api_key_env))
    return bool(os.getenv(config.api_key_env))


def authorize(config: Config, dry: bool, approved: bool):
    """Check configured limits before permitting provider execution."""
    if dry or config.provider == "mock":
        return
    if (not approved or config.max_budget is None or config.max_budget <= 0
            or not config.input_price_per_million or not config.output_price_per_million):
        raise ValueError("External calls require explicit approval, prices and a positive budget")
    # Google routes this retired alias to another model at different rates.
    if config.provider == "gemini" and config.model == "gemini-2.5-flash":
        raise ValueError("Redirected model ID requires an explicitly selected replacement")
    if not configured(config):
        raise ValueError("Credential unavailable")


def attempted(operation, config, limits, size, stats):
    for attempt in range(config.retry_limit + 1):
        limits.reserve(size)
        stats["attempts"] += 1
        start = time.perf_counter()
        try:
            return operation()
        except ProviderError as exc:
            if exc.code not in TRANSIENT or attempt >= config.retry_limit:
                raise
            if exc.retry_after > 120:
                raise
            delay = max(exc.retry_after, min(2, .25 * 2**attempt))
            stats["retry_causes"].append(exc.code)
        finally:
            stats["latency_ms"] += round(1000 * (time.perf_counter() - start), 3)
        time.sleep(delay)


def dispatch(provider: Provider, config: Config, messages: list[dict], limits: Limits,
             size: int, stats: dict):
    reply = attempted(lambda: provider.complete(messages, config), config, limits, size, stats)
    stats["input_tokens"] = reply.input_tokens
    stats["output_tokens"] = reply.output_tokens
    stats["reasoning_tokens"] = reply.reasoning_tokens
    stats["cached_input_tokens"] = reply.cached_input_tokens
    stats["finish"] = reply.finish
    if reply.truncated:
        raise ProviderError("truncated")
    return reply.content


def run_groups(records, rows: list[Result], config: Config, directory: Path,
               versions: dict, dry: bool, approved: bool) -> tuple[list[Result], dict, int]:
    """Schedule grouped reviews and account for attempts separately from cache hits."""
    authorize(config, dry, approved)
    compact = config.prompt_version == "m6.1-c1"
    mode = "dry_run" if dry else config.provider
    provider = {"mock": Mock, "openai_compatible": Chat,
            "gemini": gemini.Gemini,
            "sarvam": sarvam.Sarvam}[config.provider]()
    check = dict(attempts=0, latency_ms=0, retry_causes=[], verified=False)
    check_lock = Lock()

    def preflight():
        with check_lock:
            if "error" in check:
                raise ProviderError(check["error"])
            if not check["verified"]:
                try:
                    attempted(lambda: provider.verify(config), config, limits, None, check)
                except ProviderError as exc:
                    check["error"] = exc.code
                    raise
                check["verified"] = True

    limits = Limits(config)
    count = len(versions)
    groups = [(line, c, rows[i*count:(i+1)*count]) for i, (line, c) in enumerate(records)]
    jobs = [(line, c, group) for line, c, group in groups if any(r.reviews for r in group)]

    def worker(job):
        line, c, group = job
        stats = dict(conversation_id=group[0].conversation_id, attempts=0, latency_ms=0,
                     retry_causes=[], cache_hit=False, input_tokens=None, output_tokens=None,
                     prompt_bytes=0, questions=sum(len(r.reviews) for r in group))
        try:
            messages = build(c, group, config.prompt_version)
            size = len(json.dumps(messages, ensure_ascii=False).encode())
            stats["prompt_bytes"] = size
            if size > config.max_prompt_bytes:
                raise ProviderError("oversized")
            if dry:
                return stats, None, []
            identity = cache.key(config, messages, versions)
            path = directory / ".judge_cache" / (identity + ".json")
            response = None
            if config.cache and not compact and path.is_file() and not path.is_symlink():
                try:
                    response = validate(path.read_text(encoding="utf8"), c, group)
                    stats["cache_hit"] = True
                except (OSError, ValueError, RecursionError):
                    pass
            if response is None:
                if config.provider == "gemini":
                    preflight()
                raw = dispatch(provider, config, messages, limits, size, stats)
                try:
                    accepted, faults = isolate(raw, c, group, compact=compact)
                    response = Response(conversation_id=group[0].conversation_id,
                                        decisions=[d for events in accepted.values() for d in events])
                    if faults:
                        stats["validation_errors"] = faults
                except (ValueError, RecursionError):
                    raise ProviderError("invalid_response") from None
            missing = sorted({r.evaluator_id for r in group if r.reviews}
                             - {d.evaluator_id for d in response.decisions})
            if config.cache and not compact and not missing and not stats.get("validation_errors") and not stats["cache_hit"]:
                cache.save(path, response)
            return stats, response, missing
        except ProviderError as exc:
            code = exc.code if exc.code in TRANSIENT | PERMANENT | {
                "budget_limit", "request_limit", "oversized"} else "provider_error"
        except Exception:
            code = "judge_execution_error"
        stats["error"] = code
        return stats, None, []

    results, errors, disagreements, logs = [], [], [], []
    replacements = {}
    with ThreadPoolExecutor(max_workers=config.concurrency) as pool:
        for (line, c, group), (stats, response, missing) in zip(jobs, pool.map(worker, jobs)):
            logs.append(stats)
            cid = group[0].conversation_id
            if "error" in stats or missing or stats.get("validation_errors"):
                errors.append(dict(conversation_id=cid, code=stats.get("error", "missing_evaluators"),
                                   missing_evaluators=missing, validation_errors=stats.get("validation_errors",
                                           {}),
                                           mode=mode))
            decisions = {}
            if response is not None:
                results.append(dict(mode=mode, model=config.model, **response.model_dump(mode="json")))
                decisions = {d.evaluator_id: d for d in response.decisions}
            for row in group:
                if not row.reviews or dry:
                    continue
                if compact and response:
                    related = [d for d in response.decisions if d.evaluator_id == row.evaluator_id]
                    fused, conflict = fuse_events(row, related, line), None
                else:
                    fused, conflict = fuse(row, decisions.get(row.evaluator_id), line)
                if conflict:
                    disagreements.append(conflict)
                # Offline mock responses are never scored.
                if mode != "mock":
                    replacements[id(row)] = fused
    final = [replacements.get(id(r), r) for r in rows]
    if isinstance(provider, gemini.Gemini) and provider.client is not None:
        provider.client.close()
    sizes = [s["prompt_bytes"] for s in logs]
    paid_usage = [s for s in logs if s["input_tokens"] is not None and s["output_tokens"] is not None]
    inputs = sum(s["input_tokens"] for s in paid_usage)
    outputs = sum(s["output_tokens"] for s in paid_usage)
    estimate = price(config, inputs, outputs) if paid_usage else None
    manifest = dict(mode=mode, provider=config.provider, model=config.model,
                    prompt_version=config.prompt_version, prompt_hash=cache.digest(
                        [config.prompt_version, SYSTEM, RUBRICS, REASONS, Response.model_json_schema()]),
                    privacy_version=VERSION, policy_version=CONFIG["version"], policy_hash=CONFIG_HASH,
                    evaluator_versions=versions, settings=config.model_dump(exclude={"api_key_env", "base_url"}),
                    endpoint_hash=cache.digest(config.base_url),
                    credentials_configured=configured(config) if config.provider != "mock" else None)
    usage = dict(mode=mode, provider=config.provider, model=config.model, conversations=len(groups),
                 grouped_requests=len(jobs), semantic_questions=sum(s["questions"] for s in logs),
                 request_limit=config.max_requests, requests=limits.requests,
                 external_requests=0 if config.provider == "mock" else limits.requests,
                 cache_hits=sum(s["cache_hit"] for s in logs),
                 model_check=check if config.provider == "gemini" else None,
                 retries=max(0, check["attempts"]-1) + sum(max(0, s["attempts"]-1) for s in logs),
                 valid_responses=sum(not s["cache_hit"] and s["attempts"] > 0 and "error" not in s for s in logs)
                                 - sum(e["code"] == "missing_evaluators" for e in errors),
                 invalid_responses=sum(e["code"] in ("invalid_response", "missing_evaluators") for e in errors),
                 unresolved_questions=sum(len(r.reviews) for r in final),
                 credentials_configured=manifest["credentials_configured"],
                 prompt_bytes_total=sum(sizes), prompt_bytes_max=max(sizes, default=0),
                 latency_ms=check["latency_ms"] + sum(s["latency_ms"] for s in logs),
                 input_tokens=total_tokens(logs, "input_tokens"),
                 output_tokens=total_tokens(logs, "output_tokens"), responses_with_usage=len(paid_usage),
                 estimated_cost=str(estimate) if estimate is not None else None,
                 estimated_reservation=str(limits.reserved) if config.max_budget is not None else None,
                 errors=len(errors), groups=logs)
    for name, obj in zip(ARTIFACTS, (results, errors, usage, disagreements, manifest)):
        text = ("".join(json.dumps(r, sort_keys=True) + "\n" for r in obj) if isinstance(obj, list)
                else json.dumps(obj, indent=2, sort_keys=True) + "\n")
        (directory / name).write_text(text, encoding="utf8", newline="\n")
    print(f"{mode} model={config.model} groups={len(jobs)} questions={usage['semantic_questions']} "
          f"bytes={sum(sizes)} attempts={limits.requests}/{config.max_requests} "
          f"credentials={usage['credentials_configured']} errors={len(errors)}")
    return final, manifest, len(errors)


def total_tokens(logs: list[dict], field: str) -> int | None:
    counts = [s[field] for s in logs if s[field] is not None]
    return sum(counts) if counts else None
