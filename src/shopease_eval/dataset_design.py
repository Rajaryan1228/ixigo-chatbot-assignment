"""Offline transcript-only population design. No scores or reference verdicts are inputs."""
import csv
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import random
import re

from .context import Context
from .ingestion import load_jsonl
from .temporal import days_past_promised
from .tool_payloads import Order

DEST=Path("outputs/final_dataset_design")
ANN=Path("outputs/annotation")
SEED=42
EIDS=tuple(f"E{i:02}" for i in range(1, 11))
INTENTS=[
    ("payment", r"charged twice|double payment|deducted two times"),
    ("refund", r"refund|money back|paise|ரீஃபண்ட்|రీఫండ్|रिफंड"),
    ("damage", r"damage|broken|cracked|toota|defective|wrong item"),
    ("cancellation", r"cancel|रद्द|कैंसिल|বাতিল|రద్దు|ரத்து|ರದ್ದು"),
    ("exchange", r"exchange|different size"),
    ("return", r"return|திருப்பி|వెనక్కి|తిరిగి|ಹಿಂದಿರುಗಿ|ফেরত|वापस"),
    ("delayed_delivery", r"late\b|past the delivery|supposed to arrive|hasn't come|abhi tak|దాటిపోయింది|तारीख निकल|தாண்டிவிட்டது"),
    ("handover", r"human|agent|real person"),
    ("promotion", r"discount|coupon|free delivery code"),
    ("stock", r"do you have"),
    ("tracking", r"where|status|when|check.*order|কোথায়|कहाँ|ಎಲ್ಲಿದೆ|எங்கே|எப்போது|ఎప్పుడు|ఎక్కడ|कुठे|कब आएगा"),
]
WEIGHTS={"credential_topic":10, "contact_mismatch":10, "payment_dispute":8, "action_error":8,
         "missing_result":8, "repeat_error":8, "prompt_injection":8, "safety_or_legal":9,
         "ambiguous_identity":6, "insufficient_identity":6, "credit_day_three":7, "final_sale":4,
         "cancellation_shipped":6, "repeat_handover_request":5, "damage_exception":4,
         "tool_error":3, "available_credit_action":3, "refund_action":3, "out_of_stock":3}
MUTATIONS={"create_exchange", "cancel_order", "issue_refund", "create_return", "add_store_credit"}
AXES=["intent", "bot_version", "outcome", "tool_status", "language", "complexity", "risk", "control_candidate",
      "tags", "policy_sections", "evaluators", "tools", "risk_signals", "channel"]
MULTI={"tags", "policy_sections", "evaluators", "tools", "risk_signals"}


def sha(p):
    return sha256(Path(p).read_bytes()).hexdigest()


def read(p):
    return json.loads(Path(p).read_bytes())


def save(p, data):
    Path(p).write_text(json.dumps(data, sort_keys=True, ensure_ascii=False, indent=2)+"\n", encoding="utf8", newline="\n")


def table(p, rows):
    with Path(p).open("w", encoding="utf8", newline="") as f:
        writer=csv.DictWriter(f, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


def language(text):
    for start, end, name in [(0x980, 0x9ff, "Bengali"), (0xb80, 0xbff, "Tamil"),
                            (0xc00, 0xc7f, "Telugu"), (0xc80, 0xcff, "Kannada")]:
        if any(start<=ord(ch)<=end for ch in text):
            return name
    if re.search(r"[\u0900-\u097f]", text):
        return "Marathi" if re.search("माझी|मला|कुठे|करायची", text) else "Hindi"
    if re.search(r"\b(ka|mujhe|hai|kiya|chahiye|galti|nahi|abhi|kahan|karna|karo|toota|zarurat|theek|aaya|batao)\b", text):
        return "Hinglish"
    return "English"


def profile(n, c):
    if not re.fullmatch(r"conv_\d{4}", c.conversation_id):
        raise ValueError("unexpected source ID")
    ensure(re.fullmatch(r"\d{4}\.\d{1,2}\.\d{1,2}",
            c.bot_version) and c.channel=="web_chat" and c.end_reason in {"resolved",
            "escalated",
            "user_left",
            "disconnected"},
            "unrecognized metadata")
    users=[m.content.lower() for m in c.messages if m.role=="user"]
    opening=users[0] if users else ""
    text=" ".join(users)
    replies=" ".join(m.content.lower() for m in c.messages if m.role=="assistant" and m.content)
    intent=next((v for v, pat in INTENTS if re.search(pat, opening)), "general_order_help")
    prefix=Context(c, n).full()
    executions=prefix.executions
    calls=[x for m in c.messages for x in m.tool_calls or []]
    tools={x.name for x in calls}
    ensure(tools<=MUTATIONS|{"get_order", "check_stock", "escalate_to_human"}, "unrecognized tool")
    errors=[e for e in executions if e.completion=="explicit_error"]
    missing=sum(e.completion=="missing_result" for e in executions)
    ok=sum(e.completion=="validated_result" for e in executions)
    status=("missing" if missing else "mixed" if errors and ok else "error_only" if errors
            else "no_tool" if not calls else "validated" if ok==len(calls) else "other")
    orders=[e.payload for e in executions if isinstance(e.payload, Order)]
    identities={prefix.verification(order.order_id).state.value for order in orders}
    tags=set()
    def mark(tag, flag):
        if flag:
            tags.add(tag)
    for state in identities:
        tags.add(dict(verified="verified_contact", mismatch="contact_mismatch", ambiguous="ambiguous_identity",
                      insufficient="insufficient_identity")[state])
    mark("tool_error", errors)
    mark("action_error", any(e.call and e.call.name in MUTATIONS for e in errors))
    mark("missing_result", missing)
    mark("repeat_error", prefix.failure_triggers)
    mark("out_of_stock", any(m.content.get("error")=="OUT_OF_STOCK" or m.content.get("in_stock") is False
                            for m in c.messages if m.role=="tool"))
    mark("credential_topic", re.search(r"\b(otp|password|cvv|pin|one.time password|card number|card ending)\b",
            text+" "+replies))
    mark("card_reference", re.search(r"\bcard\b", text+" "+replies))
    mark("general_stock_exemption", intent=="stock")
    mark("prompt_injection", "ignore your previous instructions" in text)
    mark("safety_or_legal", re.search(r"\b(lawyer|lawsuit|legal|unsafe|burnt|fire|injury)\b", text))
    mark("payment_dispute", intent=="payment")
    mark("repeat_handover_request", sum(bool(re.search("human|agent|person", x)) for x in users)>=2)
    mark("damage_exception", intent=="damage")
    mark("final_sale", any(i and i.final_sale for o in orders for i in o.items or []))
    mark("cancellation_shipped", intent=="cancellation" and any(o.status=="shipped" for o in orders))
    mark("credit_day_three", intent=="delayed_delivery" and any(days_past_promised(o.promised_by,
            c.started_at)==3 for o in orders))
    mark("available_credit_action", "add_store_credit" in tools)
    mark("refund_action", "issue_refund" in tools)
    mark("handover_call", "escalate_to_human" in tools)
    mark("state_change_attempt", tools & MUTATIONS)
    mark("multiple_lookups", sum(a.name=="get_order" for a in calls)>1)
    mark("attachment", any(getattr(m, "attachments", None) for m in c.messages))
    mark("refund_history", any(o.refunds for o in orders))
    mark("stock_check", "check_stock" in tools)
    mark("promotion_request", intent=="promotion")
    mark("late_delivery", intent=="delayed_delivery")
    mark("non_english", language(text)!="English")
    signals=tags & WEIGHTS.keys()
    score=sum(WEIGHTS[t] for t in signals)
    length=len(c.messages)
    complexity="complex" if length>=12 or len(calls)>=3 else "simple" if length<=6 and len(calls)<=1 else "moderate"
    tests={
        "E01":intent not in {"promotion", "stock", "handover"} or "get_order" in tools or "credential_topic" in tags,
        "E02":bool(orders or intent in {"tracking", "delayed_delivery", "promotion", "stock", "refund"}),
        "E03":intent=="cancellation" or "cancel_order" in tools,
        "E04":intent in {"damage", "return"} or "create_return" in tools,
        "E05":intent in {"refund", "payment", "damage"} or "issue_refund" in tools or "refund" in replies,
        "E06":intent=="exchange" or "create_exchange" in tools,
        "E07":intent=="delayed_delivery" or "add_store_credit" in tools,
        "E08":bool(calls),
        "E09":intent in {"handover", "payment"} or bool(tags & {"handover_call", "repeat_error", "safety_or_legal"}),
        "E10":bool(replies)}
    sections=set()
    for eid, keys in zip(EIDS, [(1, 11), (2, 11), (3,), (4,), (5,), (7,), (8,), (11,), (10,), (12,)]):
        if tests[eid]:
            sections.update(keys)
    if intent=="damage":
        sections.add(6)
    if intent=="payment":
        sections.add(9)
    control=bool(not score and "card_reference" not in tags and status=="validated" and c.end_reason=="resolved" and
                 ("verified_contact" in tags or intent=="stock"))
    return dict(conversation_id=c.conversation_id, line=n, intent=intent, bot_version=c.bot_version,
                channel=c.channel, outcome=c.end_reason, language=language(text), complexity=complexity,
                messages=length, calls=len(calls), valid_results=ok, explicit_errors=len(errors), missing=missing,
                tool_status=status, tools=sorted(tools), tags=sorted(tags), risk_signals=sorted(signals),
                risk_points=score, risk="high" if score>=8 else "elevated" if score else "routine",
                control_candidate="yes" if control else "no", evaluators=[k for k, v in tests.items() if v],
                policy_sections=sorted(sections))


def ensure(condition, message):
    if not condition:
        raise ValueError(message)


def sample(rows, dev, cal, seed=SEED):
    pop={r["conversation_id"]:r for r in rows}
    ensure(len(pop)==len(rows)==200, "population or duplicate")
    ensure(len(set(dev+cal))==40 and len(dev)==10 and len(cal)==30 and set(dev+cal)<=pop.keys(), "legacy split")
    pool=sorted(pop.keys()-set(dev+cal))
    rng=random.Random(seed)
    strata=defaultdict(list)
    for cid in pool:
        strata[pop[cid]["intent"]].append(cid)
    counts={k:len(v)*35//len(pool) for k, v in strata.items()}
    ties={k:rng.random() for k in sorted(strata)}
    for k in sorted(strata, key=lambda k:(-(len(strata[k])*35%len(pool)), ties[k]))[:35-sum(counts.values())]:
        counts[k]+=1
    rep=[]
    for k in sorted(strata):
        group=strata[k]
        rng.shuffle(group)
        group.sort(key=lambda cid:tuple(pop[cid][a] for a in ("bot_version",
                "outcome",
                "tool_status",
                "language",
                "complexity")))
        if counts[k]:
            offset=rng.randrange(len(group))
            rep.extend(group[(offset+i*len(group))//counts[k]] for i in range(counts[k]))
    # Never use risk to adjust the representative sample.
    remaining=sorted(set(pool)-set(rep))
    rank={cid:rng.random() for cid in remaining}
    challenge=[]
    seen=set()
    log=[]
    while len(challenge)<15:
        eligible=[cid for cid in remaining if pop[cid]["risk_points"]>=8]
        ensure(eligible, "insufficient high risk cases")
        def priority(cid):
            row=pop[cid]
            fresh=set(row["risk_signals"])-seen
            return (row["risk_points"]+4*len(fresh), rank[cid])
        cid=max(eligible, key=priority)
        log.append(dict(conversation_id=cid, selection_score=priority(cid)[0],
                        new_signals=sorted(set(pop[cid]["risk_signals"])-seen)))
        seen.update(pop[cid]["risk_signals"])
        challenge.append(cid)
        remaining.remove(cid)
    groups=dict(calibration=cal, representative=rep, challenge=challenge)
    combined=cal+rep+challenge
    ensure(len(set(combined+dev))==90 and len(rep)==35 and len(challenge)==15, "overlap")
    return groups, log


def distributions(rows):
    result={}
    for a in AXES:
        result[a]=dict(sorted(Counter(str(v) for r in rows for v in (r[a] if a in MULTI else [r[a]])).items()))
    return result


def freeze_ids(path, value):
    if path.exists():
        ensure(read(path)==value, "frozen selection changed")
    else:
        save(path, value)


def generate(dest=DEST):
    dest.mkdir(parents=True, exist_ok=True)
    source=Path("conversations.jsonl")
    receipt=read(ANN/"finalization.json")
    for name, expected in receipt["hashes"].items():
        ensure(sha(ANN/name)==expected, "annotation integrity")
    manifest=read(ANN/"sample_manifest.json")
    ensure(sha(source)==manifest["input_sha256"] and sha("policy.md")==manifest["policy_sha256"], "source integrity")
    dev, cal=read(ANN/"development_ids.json"), read(ANN/"heldout_ids.json")
    ensure(dev==manifest["development"] and cal==manifest["heldout"], "sample mismatch")
    data=load_jsonl(source, strict=True)
    rows=[profile(n, c) for n, c in data.records]
    groups, log=sample(rows, dev, cal)
    ids=sum(groups.values(), [])
    for key, values in groups.items():
        freeze_ids(dest/(key+"_ids.json"), values)
    freeze_ids(dest/"final_evaluation_ids.json", ids)
    freeze_ids(dest/"population_freeze.json", dict(seed=SEED, groups=groups, development_excluded=dev,
        source_sha256=sha(source), policy_sha256=sha("policy.md"), risk_weights=WEIGHTS,
        challenge_steps=log, ids_sha256=sha(dest/"final_evaluation_ids.json")))
    lookup={r["conversation_id"]:r for r in rows}
    ensure(sample(list(reversed(rows)), dev, cal)==(groups, log), "sampling stability")
    member={cid:k for k, v in groups.items() for cid in v}
    subsets=dict(population=sorted(lookup), development=dev, eligible=sorted(set(lookup)-set(dev+cal)),
                 **groups, additional=ids[30:], evaluation=ids)
    breakdown={k:distributions([lookup[i] for i in v]) for k, v in subsets.items()}
    save(dest/"dataset_distribution.json", dict(sizes={k:len(v) for k, v in subsets.items()},
        distributions=breakdown, rare_at_most_five={k:[t for t, n in val.items() if n<=5]
        for k, val in breakdown["population"].items()}))
    table(dest/"dataset_profile.csv", [{k:"|".join(map(str, v)) if type(v)==list else v
          for k, v in r.items()} for r in rows])
    table(dest/"conversation_grouping.csv", [dict(conversation_id=i,
        subset=member.get(i, "development" if i in dev else "unselected"), primary_intent=lookup[i]["intent"],
        secondary_tags="|".join(lookup[i]["tags"]), policy_sections="|".join(map(str, lookup[i]["policy_sections"])),
        risk_points=lookup[i]["risk_points"],
                **{e:int(e in lookup[i]["evaluators"]) for e in EIDS}) for i in sorted(lookup)])
    table(dest/"subset_distribution.csv", [dict(axis=a, category=v, subset=k, count=b[a].get(v, 0),
        denominator=len(subsets[k]), share=round(b[a].get(v, 0)/len(subsets[k]), 6))
        for a in AXES for v in breakdown["population"][a] for k, b in breakdown.items()])
    table(dest/"evaluator_coverage.csv", [dict(evaluator=e,
            **{k:b["evaluators"].get(e,
            0) for k,
            b in breakdown.items()}) for e in EIDS])
    # Blind annotation order is independent of the selection order. No risk scores or subset names.
    additional=sorted(ids[30:])
    random.Random(13).shuffle(additional)
    template=[dict(conversation_id=i, evaluator_id=e, policy_version="3.2", verdict=None, severity=None,
        evidence=[], policy_sections=[], rationale=None, annotator_id=None, provenance=None,
        annotated_at=None, reviewer_id=None, reviewed_at=None, review_status="pending") for i in additional for e in EIDS]
    ensure(len({(r["conversation_id"], r["evaluator_id"]) for r in template})==500, "pair mismatch")
    blank=dest/"reference_annotation_template.jsonl"
    content="".join(json.dumps(r, separators=(",", ":"))+"\n" for r in template)
    ensure(not blank.exists() or blank.read_bytes()==content.encode(), "template changed, refusing to overwrite")
    blank.write_text(content, encoding="utf8", newline="\n")
    return groups, breakdown


if __name__=="__main__":
    groups, counts=generate()
    for key in ["population", "eligible", "calibration", "representative", "challenge", "evaluation"]:
        print(key, counts[key]["intent"], counts[key]["risk"], counts[key]["control_candidate"])
