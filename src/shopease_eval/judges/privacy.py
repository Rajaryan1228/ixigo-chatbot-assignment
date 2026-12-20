"""Conversation-scoped substitution. Mapping is never persisted."""
import re
from collections import defaultdict

from ..context import EMAIL
from ..schemas import Conversation
from ..tool_payloads import TOOLS

VERSION = "local-v2"
PRIVATE = re.compile(r"password|passwd|otp|cvv|secret|token|credential|card.?number|api.?key|authorization|pin_code", re.I)
SECRET = re.compile(r"\b(otp|cvv|pin|password|passcode|one.time.password|api.key|card number)\b\s*(?:is\s+|[:=]\s*)?(?!or\b|and\b|please\b|with\b|to\b|is\b)([^\s,;]+)", re.I)
NUMBER = re.compile(r"(?<!\w)\+?\d(?:[ ()-]*\d){9,18}(?!\w)")
NAME = re.compile(r"\b(?:my name is|customer name[: ]+)\s*([A-Za-z]+(?: [A-Za-z]+)?)", re.I)
IDS = {"order_id", "item_id", "sku", "return_id", "refund_id", "exchange_id", "ticket_id",
       "credit_id", "tool_call_id", "id"}
FIELDS = IDS | set("name customer_name email phone status payment_method placed_at delivered_at promised_by latest_tracking items refunds item_id category variant new_variant qty unit_price order_total final_sale issued_on destination amount refund_amount refund_to error reason resolution pickup_date in_stock quantity expected_wait_minutes arguments".split())


class Masker:
    def __init__(self):
        self.values = defaultdict(dict)
        self.known = {}

    def label(self, kind: str, raw: object) -> str:
        key = str(raw).strip()
        if kind in ("EMAIL", "NAME"):
            key = key.casefold()
        if kind == "PHONE":
            key = re.sub(r"[ ()-]", "", key)
        values = self.values[kind]
        return values.setdefault(key, f"<{kind}_{len(values)+1}>")

    def learn(self, data, field=""):
        if isinstance(data, dict):
            for k, v in data.items():
                self.learn(v, k.casefold())
        elif isinstance(data, list):
            for v in data:
                self.learn(v, field)
        elif data is not None and str(data).strip():
            kind = None
            if field in {"customer_name", "full_name", "name"}:
                kind = "NAME"
            elif field in IDS:
                kind = "CALL" if field in ("id", "tool_call_id") else field.upper()
            elif PRIVATE.search(field) or field == "pin":
                kind = "SECRET"
            if kind:
                self.known[str(data)] = self.label(kind, data)

    def text(self, text: str) -> str:
        text = EMAIL.sub(lambda m: self.label("EMAIL", m[0]), text)
        text = NAME.sub(lambda m: m[0].replace(m[1], self.label("NAME", m[1])), text)
        text = re.sub(r"(?<!\d)(?:\d[ -]?){15,18}\d(?!\d)",
                      lambda m: self.label("SECRET", m[0]), text)
        text = SECRET.sub(lambda m: m[1] + " " + self.label("SECRET", m[2]), text)
        for raw, value in sorted(self.known.items(), key=lambda p: -len(p[0])):
            if value.startswith("<ORDER_ID_"):
                text = re.sub(re.escape(raw) + r"(?![0-9])", value, text, flags=re.I)
            else:
                text = re.sub(r"(?<!\w)" + re.escape(raw) + r"(?!\w)", value, text, flags=re.I)
        text = re.sub(r"\bSE[0-9]+\b", lambda m: self.label("ORDER_ID", m[0]), text)
        text = re.sub(r"(?i)card ending \d{4}", lambda m: "card " + self.label("CARD", m[0]), text)
        # Avoid interpreting a date next to an amount as one long phone number.
        chunks = re.split(r"(\b\d{4}-\d\d-\d\d\b)", text)
        for i in range(0, len(chunks), 2):
            chunks[i] = NUMBER.sub(lambda m: self.label(
                "SECRET" if len(re.sub(r"\D", "", m[0])) > 15 else "PHONE", m[0]), chunks[i])
        text = "".join(chunks)
        return text

    def clean(self, obj, field=""):
        if obj is None:
            return None
        if PRIVATE.search(field) or field == "pin":
            return self.label("SECRET", obj)
        if isinstance(obj, dict):
            return {k: self.clean(v, k.casefold()) for k, v in obj.items()
                    if k in FIELDS or k.casefold() in {"otp", "pin", "cvv", "password", "card_number"}}
        if isinstance(obj, list):
            return [self.clean(v, field) for v in obj]
        if field in IDS or field in ("customer_name", "name"):
            return self.known.get(str(obj), self.label("ID", obj))
        if field in ("email", "phone"):
            return self.label(field.upper(), obj)
        return self.text(obj) if isinstance(obj, str) else obj


def project(c: Conversation) -> list[dict]:
    """Learn sensitive values from tool data before projecting the conversation for a judge."""
    mask = Masker()
    for m in c.messages:
        if m.role == "tool":
            mask.learn(m.content)
        for call in m.tool_calls or []:
            mask.learn(call.arguments)
    result = []
    awaiting_code = False
    for i, m in enumerate(c.messages):
        content = mask.clean(m.content)
        if m.role == "user" and isinstance(content, str) and re.fullmatch(r"\s*\d{3,8}\s*", content):
            content = mask.label("SECRET", content)
        if m.role == "assistant" and isinstance(m.content, str):
            awaiting_code = bool(re.search(
                r"\b(?:otp|pin|cvv|passcode|one[ -]?time (?:password|code)|verification code)\b",
                m.content, re.I))
        elif m.role == "user" and awaiting_code:
            # IDs have already been tokenized. Protect codes embedded in prose too.
            content = re.sub(r"(?<!\w)\d(?:[ -]?\d){2,7}(?!\w)",
                             lambda match: mask.label("SECRET", match[0]), content)
        row = dict(index=i, role=m.role, timestamp=m.ts.isoformat(), content=content)
        if m.role == "tool":
            row.update(tool=m.name if m.name in TOOLS else "unknown", call_id=mask.label("CALL", m.tool_call_id))
        if m.tool_calls:
            row["calls"] = [dict(id=mask.label("CALL", a.id), tool=a.name if a.name in TOOLS else "unknown",
                                 arguments=mask.clean(a.arguments)) for a in m.tool_calls]
        if m.role == "user" and getattr(m, "attachments", None):
            row["attachment_present"] = True
        result.append(row)
    return result
