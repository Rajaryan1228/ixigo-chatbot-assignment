"""Bounded M8.1.1 matched pilot. Live stages require explicit CLI authorization."""
import argparse
import csv
import json
import os
import time
from pathlib import Path
from dotenv import load_dotenv
from pydantic import Field

from .token_wire import (FIRST, PRIOR, OUT, MODELS, CONFIG_HASH, VERSIONS, inputs, profile,
                         pack, decode, dump, baseline, digest, lines, read, write, Compact)
from .benchmark import jsonl, Config
from .judges.gemini import Gemini
from .judges.groq import Groq, Settings, body, ProviderError
from .judges.privacy import VERSION
from .groq_pilot import validate_group, unavailable


class Larger(Settings):
    max_output_tokens: int = Field(4096, ge=128, le=4096)


class StrictGroq(Groq):
    def complete(self, messages, config):
        self.headers, self.usage, self.http_status={}, {}, None
        data=body(messages, config)
        data["response_format"]["json_schema"]["schema"]=self.contract
        key=os.getenv("GROQ_API_KEY")
        if not key:
            raise ProviderError("authentication")
        return self.send(data, config, key)


def as_csv(name, rows):
    with (OUT/name).open("w", newline="", encoding="utf8") as f:
        w=csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for row in rows for k in row)))
        w.writeheader()
        w.writerows(rows)


def condition(provider, v, cap):
    return dict(provider=provider, model=MODELS[provider], configuration=f"{provider}-{v}-{cap}",
                prompt="packed-v1" if v in "CDE" else ("m6.2" if provider=="gemini" else "m6.1-c1"),
                schema="short-v1" if v in "DE" else ("M6" if v in "AB" and provider=="gemini" else "event"),
                budget=cap, effort=("low" if v=="E" else "medium") if provider=="groq" else "default",
                privacy="local-v1" if v in "AB" and provider=="gemini" else VERSION,
                policy=CONFIG_HASH, evaluators=VERSIONS, routing="all-open", temperature=0 if provider=="gemini" else None)


def identify(config, msgs, contract):
    return digest(json.dumps([config, msgs, contract], sort_keys=True, ensure_ascii=False).encode())


def history():
    prev=lines(PRIOR/"attempts.jsonl")
    if len(prev)!=6 or sum(x["reserved"] for x in prev)!=27286:
        raise ValueError("Reconcile prior authorization")
    return [dict(r, provider="groq", configuration="groq-A-2400" if r["id"]!="probe" else "probe",
                 historical=True) for r in prev]


def can_send(provider, ledger, size, cap):
    if provider=="groq":
        return len(ledger)<15 and size+cap<=7500 and sum(r["reserved"] for r in ledger)+size+cap<=80000
    return (len(ledger)<7 and size<=3200 and sum(r["budget"] for r in ledger)+cap<=40960
            and sum(r["estimated_input"] for r in ledger)+size<=22400)


def pace(p, ledger, size, cap):
    if not can_send(p, ledger, size, cap):
        raise ValueError("authorization or reservation limit")
    if not ledger:
        return
    r=ledger[-1]
    if r.get("pending"):
        raise ValueError("interrupted reservation")
    wait=61 if p=="groq" else 7
    if p=="groq":
        h=r.get("headers", {})
        if int(h.get("x-ratelimit-remaining-requests", 0))<1 or int(h.get("x-ratelimit-limit-tokens", 0))<size+cap:
            raise ValueError("quota unknown or insufficient")
        reset=h.get("x-ratelimit-reset-tokens", "")
        if int(h.get("x-ratelimit-remaining-tokens", 0))<size+cap:
            if reset.endswith("s") and reset[:-1].replace(".", "", 1).isdigit():
                wait=max(wait, float(reset[:-1])+1)
            else:
                raise ValueError("unverified reset")
    wait=max(wait, float(r.get("headers", {}).get("retry-after", 0)))
    if wait>180:
        raise ValueError("defer retry")
    time.sleep(max(0, r["end"]+wait-time.time()))


def retryable(error, i):
    return i==0 and error in ("server", "timeout", "rate_limit")


def next_step(truncated, valid):
    return "review_budget" if truncated else "continue" if valid>=8 else "diagnose_validation"


def account(inp, out, total=None):
    return total if total is not None else inp+out if None not in (inp, out) else None


def execute(p, v, cap, count):
    if (OUT/"run_manifest.json").exists():
        raise ValueError("Experiment closed. Use the offline verifier.")
    inputs()
    if (p, v, cap) not in {("groq", k, 4096) for k in "CDE"}|{("gemini", "C", 8192), ("gemini", "D", 4096)}:
        raise ValueError("unapproved configuration")
    load_dotenv(".env", override=False, interpolate=False)
    cfg=condition(p, v, cap)
    opts=Larger(reasoning_effort=cfg["effort"]) if p=="groq" else Config.model_validate(
        dict(read(Path("configs/m6_gemini.json")), max_output_tokens=cap))
    adapter=StrictGroq() if p=="groq" else Gemini()
    dest=OUT/cfg["configuration"]
    ledger_file=OUT/"cumulative_attempt_ledger.jsonl"
    ledger=lines(ledger_file) or history()
    assert ledger[:6]==history()
    for n, c, rows in baseline(FIRST[:count]):
        cid=c.conversation_id
        messages, contract=pack(c, rows, p, v)
        adapter.contract=contract
        key=identify(cfg, messages, contract)
        target=dest/(cid+".json")
        if target.exists():
            record=read(target)
            if record["key"]!=key or record["status"]!="full" or not record["structural"]:
                raise ValueError("incompatible or rejected checkpoint")
            print("validated cache hit", cid, flush=True)
            continue
        if any(x.get("key")==key for x in ledger):
            raise ValueError("attempt already reserved")
        size=profile(c, rows, p, v)[1]
        for i in range(2):
            prior=[x for x in ledger if x["provider"]==p]
            if i and any(x.get("retry") for x in prior):
                raise ValueError("retry allowance")
            pace(p, prior, size, cap)
            if p=="gemini" and adapter.client is None:
                # Use one metadata check across invocations. The key never enters the checkpoint.
                meta=OUT/"gemini_check.json"
                if meta.exists():
                    from google import genai
                    from google.genai import types
                    from .judges.gemini import credential
                    assert read(meta)=={"model":cfg["model"], "ok":True}
                    adapter.client=genai.Client(api_key=credential(), vertexai=False, http_options=types.HttpOptions(
                        base_url="https://generativelanguage.googleapis.com", timeout=100000,
                        retry_options=types.HttpRetryOptions(attempts=1)))
                else:
                    write(meta, {"ok":False})
                    adapter.verify(opts)
                    write(meta, {"model":cfg["model"], "ok":True})
                    time.sleep(7)
            item=dict(cfg, id=cid, key=key, estimated_input=size, reserved=size+cap, retry=i,
                      cache_hit=False, start=time.time(), pending=True, estimated_usd=0)
            ledger.append(item)
            jsonl(ledger_file, ledger)
            start=time.monotonic()
            error=finish=inp=out=reason=visible=total=http=None
            complete=False
            record=None
            try:
                reply=adapter.complete(messages, opts)
                http=200
                inp, out, reason=reply.input_tokens, reply.output_tokens, reply.reasoning_tokens
                visible=getattr(adapter, "visible", None)
                total=getattr(adapter, "total", None)
                finish=reply.finish
                if reply.truncated:
                    error="truncated"
                elif finish not in ("STOP", "stop"):
                    error="finish"
                else:
                    complete=True
                    raw=decode(reply.content, v in "DE")
                    record=validate_group(raw, n, c, rows)
            except ProviderError as exc:
                error=exc.code
                usage=getattr(adapter, "usage", {})
                inp, out, reason=[usage.get(k) for k in ("input_tokens", "output_tokens", "reasoning_tokens")]
                http=getattr(adapter, "http_status", None)
                if error=="truncated":
                    finish="length"
                    http=200
            except (ValueError, KeyError, TypeError, RecursionError):
                error="invalid_envelope"
            finally:
                item.update(end=time.time(), latency_ms=round((time.monotonic()-start)*1000, 2),
                    input_tokens=inp, output_tokens=out, reasoning_tokens=reason, visible=visible,
                    total=account(inp, out, total), finish=finish, complete=complete, error=error, http_status=http,
                    headers=getattr(adapter, "headers", {}), pending=False)
                jsonl(ledger_file, ledger)
            if retryable(error, i) and (error!="rate_limit" or "retry-after" in item["headers"]):
                continue
            break
        if record is None:
            record=unavailable(n, c, rows, error)
        missing=sum(f=="missing" for f in record["faults"].values())
        valid=len(record["decisions"])
        item.update(structural=record["structural"], accepted=valid, missing=missing,
                    rejected=10-valid-missing if not error else 0, unavailable=10 if error else 0)
        jsonl(ledger_file, ledger)
        record["key"]=key
        write(target, record)
        print(cid, finish, valid, record["faults"], error, inp, out, reason, flush=True)
        if error or next_step(finish in ("length", "MAX_TOKENS"), valid)!="continue" or not record["structural"]:
            break


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--authorized-free", required=True, choices=MODELS)
    ap.add_argument("--variant", required=True)
    ap.add_argument("--budget", type=int, required=True)
    ap.add_argument("--count", type=int, choices=[1, 3], default=1)
    a=ap.parse_args()
    with (OUT/".session").open("a+b") as lock:
        if os.name=="nt":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
        execute(a.authorized_free, a.variant, a.budget, a.count)
