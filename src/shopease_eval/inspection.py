"""Descriptive context inventory and privacy-limited inspection."""
import json
from collections import Counter
from pathlib import Path

from .context import Context, Execution, Outcome, Prefix
from .ingestion import Dataset
from .policy import CONFIG, CONFIG_HASH
from .privacy import public_id, safe_ref, token
from .tool_payloads import Cancelled, Order, Stock


def facts(event: Execution) -> dict:
    """Project only selected typed observations. Tokenize identifiers and variants."""
    p = event.payload
    if p is None:
        return {}
    result = {}
    for field in ("order_id", "item_id", "sku", "variant", "new_variant"):
        value = event.call.arguments.get(field)
        if isinstance(value, str):
            result[field] = token(value)
    if isinstance(p, (Order, Cancelled)):
        result["status"] = None if p.status is None else p.status if p.status in {
            "placed", "packed", "shipped", "delivered", "cancelled", "returned"
        } else "other"
    if isinstance(p, Order):
        result.update(promised_by=p.promised_by, delivered_at=p.delivered_at,
                      tracking_available=p.latest_tracking is not None,
                      payment_method=None if p.payment_method is None else p.payment_method if p.payment_method in {
                          "Cash on delivery", "ShopEase wallet", "UPI"} else "other",
                      items=None if p.items is None else [None if i is None else
                             dict(item_id=token(i.item_id), sku=token(i.sku) if i.sku else None,
                                  category=None if i.category is None else i.category if i.category in {
                                      "electronics", "apparel", "beauty", "home", "footwear",
                                      "innerwear", "gift cards", "accessories"} else "other",
                                  price=str(i.unit_price) if i.unit_price is not None else None,
                                  final_sale=i.final_sale) for i in p.items],
                      refunds=None if p.refunds is None else [None if r is None else
                              dict(issued_on=r.issued_on, amount=str(r.amount) if r.amount is not None else None,
                                   status=token(r.status) if r.status else None) for r in p.refunds])
    if isinstance(p, Stock):
        result["in_stock"] = p.in_stock
    for field in ("amount", "refund_amount", "pickup_date", "resolution"):
        if field in type(p).model_fields:
            result[field] = getattr(p, field)
    return result


def inspect_prefix(prefix: Prefix) -> dict:
    orders = set()
    events = []
    for e in prefix.executions:
        for _, call in e.calls:
            key = call.arguments.get("order_id")
            if isinstance(key, str) and key.strip():
                orders.add(key)
        events.append(dict(outcome=e.outcome, sources=[safe_ref(r) for r in e.sources],
                           diagnostics=e.diagnostics, facts=facts(e),
                           validated=e.payload is not None))
    verification = []
    for order in sorted(orders):
        v = prefix.verification(order)
        verification.append(dict(order=token(order), state=v.state, category=v.category,
                                 sources=[safe_ref(r) for r in v.sources]))
    return dict(conversation_id=public_id(prefix.conversation_id), line=prefix.line,
                failure_triggers=[[safe_ref(r) for r in refs] for refs in prefix.failure_triggers],
                before=prefix.stop, executions=events, verification=verification,
                policy_version=CONFIG["version"], config_sha256=CONFIG_HASH)


def build_audit(data: Dataset) -> tuple[dict, list[dict]]:
    outcomes, diagnostics, states = Counter(), Counter(), Counter()
    issues = []
    failures = 0
    for line, c in data.records:
        try:
            view = inspect_prefix(Context(c, line).full())
        except Exception as exc:
            failures += 1
            issues.append(dict(line=line, conversation_id=public_id(c.conversation_id),
                               code="construction_failure", kind=type(exc).__name__))
            continue
        states.update(v["state"] for v in view["verification"])
        for e in view["executions"]:
            outcome = e["outcome"]
            outcomes[outcome] += 1
            diagnostics.update(e["diagnostics"])
            if e["diagnostics"] or outcome in (Outcome.MISSING, Outcome.AMBIGUOUS):
                issues.append(dict(line=line, conversation_id=view["conversation_id"],
                                   sources=e["sources"], outcome=outcome, diagnostics=e["diagnostics"]))
    dates = {k: v for k, v in diagnostics.items() if k.startswith(("missing_date.", "invalid_date."))}
    return dict(processed=len(data.records), rejected_input=data.rejected, failures=failures,
                source_sha256=data.sha256, policy_version=CONFIG["version"], config_sha256=CONFIG_HASH,
                outcomes={key: outcomes[key] for key in Outcome},
                missing_results=outcomes[Outcome.MISSING], ambiguous=outcomes[Outcome.AMBIGUOUS],
                verification_unit="one per distinct order_id in tool arguments per conversation at end",
                verification=states, date_observations=dates, payload_diagnostics=diagnostics), issues


def export(data: Dataset, source: Path, directory: Path, key: str | None) -> int:
    if data.rejected or not data.records:
        print("Context requires valid input. Run audit for diagnostics.")
        return 4
    if key is not None:
        for line, c in data.records:
            if c.conversation_id == key:
                report = inspect_prefix(Context(c, line).full())
                break
        else:
            print("Conversation unavailable")
            return 2
        files = {"inspection.json": json.dumps(report, default=str, sort_keys=True, indent=2) + "\n"}
    else:
        report, issues = build_audit(data)
        files = {"context_audit.json": json.dumps(report, sort_keys=True, indent=2) + "\n",
                 "context_issues.jsonl": "".join(json.dumps(i, sort_keys=True) + "\n" for i in issues)}
    directory.mkdir(parents=True, exist_ok=True)
    for name in files:
        target = directory / name
        if target.is_symlink() or (target.exists() and (
                target.samefile(source) or target.stat().st_nlink > 1 or not target.is_file())):
            return 2
    for name, text in files.items():
        (directory / name).write_text(text, encoding="utf8", newline="\n")
    print("Generated", ", ".join(files))
    return 4 if report.get("failures") else 0
