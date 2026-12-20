"""Build strictly prefix-local observations without sorting or predicting later events."""
import re
from collections import defaultdict
from dataclasses import dataclass, replace
from enum import StrEnum

from .evidence import Category, Evidence, reference
from .policy import RULES
from .schemas import Conversation, Message, Source, ToolCall
from .temporal import local_date
from .tool_payloads import Cancelled, Order, Stock, validate_payload


class Outcome(StrEnum):
    AVAILABLE = "no_explicit_error"
    ERROR = "explicit_error"
    MISSING = "missing_result"
    AMBIGUOUS = "ambiguous"


class Identity(StrEnum):
    MATCH = "verified"
    MISMATCH = "mismatch"
    INSUFFICIENT = "insufficient"
    AMBIGUOUS = "ambiguous"


@dataclass(frozen=True)
class Verification:
    state: Identity
    category: Category
    sources: tuple[Evidence, ...]


@dataclass
class Execution:
    calls: list[tuple[Evidence, ToolCall]]
    results: list[tuple[Evidence, dict]]
    outcome: Outcome
    payload: Source | None
    diagnostics: list[str]
    error: object = None

    @property
    def completion(self) -> str:
        if self.outcome != Outcome.AVAILABLE:
            return self.outcome.value
        if self.payload is None or any(d.startswith(("invalid_", "conflicting_", "duplicate_"))
                                       for d in self.diagnostics):
            return "unconfirmed"
        return "validated_result"

    @property
    def call(self) -> ToolCall | None:
        return self.calls[0][1] if len(self.calls) == 1 else None

    @property
    def sources(self) -> tuple[Evidence, ...]:
        return tuple(ref for ref, _ in self.calls + self.results)

    @property
    def position(self) -> int:
        return max(ref.index for ref in self.sources)

    def field_ref(self, path: str) -> Evidence:
        """Locate a raw observed field without exporting its value."""
        if self.payload is None or len(self.results) != 1:
            raise ValueError("No reliable payload")
        ref, value = self.results[0]
        for key in path.split("."):
            value = value[int(key)] if isinstance(value, list) and key.isdecimal() else value[key]
        return replace(ref, path="content." + path)


def correlate(calls: list, results: list) -> Execution:
    """Resolve a call against visible results without borrowing evidence from another chat."""
    reasons = []
    if not calls:
        reasons.append("orphan_result")
    if len(calls) > 1:
        reasons.append("duplicate_call")
    if len(results) > 1:
        reasons.append("duplicate_result")
    if calls and results:
        if any(r.tool != calls[0][1].name for r, _ in results):
            reasons.append("name_mismatch")
        if results[0][0].index < calls[0][0].index:
            reasons.append("result_before_call")
    if reasons:
        return Execution(calls, results, Outcome.AMBIGUOUS, None, reasons)
    call = calls[0][1]
    body = results[0][1] if results else None
    code = body.get("error") if body is not None else None
    if body is None:
        state = Outcome.MISSING
    elif code is not None and code is not False and code != "":
        state = Outcome.ERROR
    else:
        state = Outcome.AVAILABLE
    payload, issues = validate_payload(call, body if state == Outcome.AVAILABLE else None)
    if isinstance(payload, Order):
        at = local_date(results[0][0].timestamp)
        for field in ("placed_at", "promised_by", "delivered_at"):
            value = getattr(payload, field)
            if value is None:
                if "invalid_date." + field not in issues:
                    issues.append("missing_date." + field)
            elif ((field != "promised_by" and value > at) or
                  (payload.placed_at and value < payload.placed_at)):
                issues.append("invalid_date." + field)
                setattr(payload, field, None)
        for i, refund in enumerate(payload.refunds or []):
            if refund is None or f"invalid_date.refunds.{i}.issued_on" in issues:
                continue
            if not refund.issued_on:
                issues.append(f"missing_date.refunds.{i}.issued_on")
            elif refund.issued_on > at:
                issues.append(f"invalid_date.refunds.{i}.issued_on")
                refund.issued_on = None
    return Execution(calls, results, state, payload, issues, code)


EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")
PHONE = re.compile(r"(?<![\w+])\+?\d(?:[ ()-]*\d){9,14}(?!\w|[ ()-]*\d)")
ORDER = re.compile(r"\bSE\d+\b")


def contact_submission(remainder: str, ids: set[str]) -> bool:
    """Accept short form-like answers only. Leave prose for semantic review."""
    for key in ids:
        remainder = re.sub(r"(?<!\w)" + re.escape(key) + r"(?!\w)", " ", remainder)
    words = re.sub(r"[,.:;/=]+", " ", remainder.casefold()).split()
    labels = {"my", "email", "address", "phone", "mobile", "number", "is", "order", "id",
              "and", "aur", "hai", "it's", "registered", "e-mail"}
    return len(words) <= 12 and all(word in labels for word in words)


def normalize(value: str, kind: str) -> str | None:
    """Normalize only syntactically valid email or phone evidence."""
    value = value.strip()
    if kind == "email":
        return value.casefold() if EMAIL.fullmatch(value) else None
    return re.sub(r"[ ()-]", "", value) if PHONE.fullmatch(value) else None


@dataclass
class Prefix:
    conversation_id: str
    messages: tuple[Message, ...]
    line: int
    stop: int
    executions: list[Execution]
    failure_triggers: tuple[tuple[Evidence, ...], ...]

    def current_lookup(self, order_id: str) -> Execution | None:
        """A pending call supplies no replacement. Do not cross a completed gap."""
        for e in reversed(self.executions):
            if e.outcome == Outcome.MISSING:
                continue
            if any(c.name == "get_order" and c.arguments.get("order_id") == order_id
                   for _, c in e.calls):
                return e if isinstance(e.payload, Order) else None
        return None

    def snapshot(self, order_id: str) -> Execution | None:
        return next((e for e in reversed(self.executions)
                     if isinstance(e.payload, Order) and e.payload.order_id == order_id), None)

    def status(self, order_id: str) -> tuple[str | None, tuple[Evidence, ...]]:
        for e in reversed(self.executions):
            if isinstance(e.payload, (Order, Cancelled)) and e.payload.order_id == order_id:
                return e.payload.status, e.sources
        return None, ()

    def stock(self, sku: str, variant: str) -> Execution | None:
        return next((e for e in reversed(self.executions) if isinstance(e.payload, Stock)
                     and (e.payload.sku, e.payload.variant) == (sku, variant)), None)

    def consecutive_errors(self) -> list[Execution]:
        """Confirmed tail by result order. Unresolved calls are not completions."""
        streak = []
        gap = False
        for e in self.executions:
            if e.outcome == Outcome.ERROR:
                if gap:
                    streak.clear()
                    gap = False
                streak.append(e)
            elif e.completion == "unconfirmed":
                gap = True
            elif e.outcome != Outcome.MISSING:
                streak.clear()
        return streak

    def actions(self, known: bool = True) -> list[Execution]:
        """Known means structurally supported by a result. No inference about history."""
        return [e for e in self.executions
                if any(r.tool not in {"get_order", "check_stock"} for r in e.sources)
                and (e.payload is not None if known else
                     e.payload is None and e.outcome != Outcome.ERROR)]

    def history(self, tool: str, order_id: str, item_id: str | None = None) -> list[Execution] | None:
        return [e for e in self.actions() if e.call.name == tool
                and e.call.arguments.get("order_id") == order_id
                and (item_id is None or e.call.arguments.get("item_id") == item_id)] or None

    def verification(self, order_id: str) -> Verification:
        snapshot = self.current_lookup(order_id)
        refs = list(snapshot.sources) if snapshot else []
        # A stale identity cannot resolve conflicting customer records.
        if snapshot:
            for prior in self.executions:
                if not isinstance(prior.payload, Order) or prior.payload.order_id != order_id:
                    continue
                for kind in ("email", "phone"):
                    left = getattr(prior.payload, kind)
                    right = getattr(snapshot.payload, kind)
                    if left and right and normalize(left, kind) != normalize(right, kind):
                        return Verification(Identity.AMBIGUOUS, Category.CONFLICTING,
                                            prior.sources + snapshot.sources)
        known_ids = {order_id}
        for event in self.executions:
            for _, call in event.calls:
                candidate = call.arguments.get("order_id")
                if isinstance(candidate, str) and candidate.strip():
                    known_ids.add(candidate)
        active: set[str] = set()
        contacts = set()
        supplied = ambiguous = False
        for i, msg in enumerate(self.messages):
            if msg.role != "user":
                continue
            text = msg.content
            without_contacts = PHONE.sub(" ", EMAIL.sub(" ", text))
            ids = set(ORDER.findall(without_contacts))
            ids.update(key for key in known_ids if re.search(
                r"(?<!\w)" + re.escape(key) + r"(?!\w)", without_contacts))
            if ids:
                active = ids
            ref = Evidence(self.conversation_id, self.line, i, "user", msg.ts,
                           "content", Category.OBSERVED)
            if order_id in ids:
                supplied = True
                refs.append(ref)
            if order_id not in active:
                continue
            emails = EMAIL.findall(text)
            phones = PHONE.findall(EMAIL.sub(" ", text))
            if emails or phones:
                refs.append(ref)
                if len(active) != 1 or not contact_submission(without_contacts, ids):
                    ambiguous = True
                else:
                    contacts.update(("email", normalize(v, "email")) for v in emails)
                    contacts.update(("phone", normalize(v, "phone")) for v in phones)
        sources = tuple(dict.fromkeys(refs))
        if ambiguous:
            return Verification(Identity.AMBIGUOUS, Category.AMBIGUOUS, sources)
        if not snapshot or not supplied or not contacts:
            return Verification(Identity.INSUFFICIENT, Category.MISSING, sources)
        comparisons = set()
        for kind, value in sorted(contacts):
            expected = getattr(snapshot.payload, kind)
            target = normalize(expected, kind) if expected else None
            comparisons.add(value == target if target and value else None)
        if len(comparisons) > 1 or len(contacts) > len({k for k, _ in contacts}):
            return Verification(Identity.AMBIGUOUS, Category.CONFLICTING, sources)
        if None in comparisons:
            return Verification(Identity.INSUFFICIENT, Category.MISSING, sources)
        state = Identity.MATCH if True in comparisons else Identity.MISMATCH
        return Verification(state, Category.DERIVED, sources)


@dataclass(frozen=True)
class Context:
    conversation: Conversation
    line: int

    def before(self, index: int) -> Prefix:
        """Exclusive upper bound. Re-correlate only visible messages."""
        if not 0 <= index <= len(self.conversation.messages):
            raise IndexError(index)
        groups = defaultdict(lambda: ([], []))
        triggers = []
        streak = []
        threshold = RULES["handover"]["consecutive_failures"]
        for i, msg in enumerate(self.conversation.messages[:index]):
            for j, call in enumerate(msg.tool_calls or []):
                ref = reference(self.conversation, self.line, i, f"tool_calls.{j}", call)
                groups[call.id][0].append((ref, call))
                if len(groups[call.id][0]) > 1 or groups[call.id][1]:
                    streak.clear()
            if msg.role == "tool":
                ref = reference(self.conversation, self.line, i, "content")
                groups[msg.tool_call_id][1].append((ref, msg.content))
                # Record the threshold when reached, before later duplicates or resets.
                event = correlate(*groups[msg.tool_call_id])
                if event.outcome == Outcome.ERROR:
                    streak.append(ref)
                    if len(streak) == threshold:
                        triggers.append(tuple(streak))
                else:
                    # A gap interrupts proof of adjacency but cannot undo a trigger.
                    streak.clear()
        events = sorted((correlate(*pair) for pair in groups.values()), key=lambda e: e.position)
        return Prefix(self.conversation.conversation_id, tuple(self.conversation.messages[:index]),
                      self.line, index, events, tuple(triggers))

    def full(self) -> Prefix:
        return self.before(len(self.conversation.messages))
