"""ShopEase policy check for grounding."""

import re

from .base import Check, coord

# Only unqualified, complete, order-specific assertions are compared.
CLAIM = re.compile(r"Order (SE[0-9]+) (?:is (placed|packed|shipped|delivered|cancelled|returned)|is due on (\d{4}-\d\d-\d\d))\.?", re.I)


def evaluate(b: Check):
    """Compare order claims with visible facts and flag claims needing interpretation."""
    t = b.t
    for i in t.text:
        match = CLAIM.fullmatch(t.c.messages[i].content.strip())
        if not match:
            b.ask("ground", "Are order facts, tracking, amounts and delivery estimates grounded at the time of the reply?",
                  range(i + 1))
            continue
        key, status, deadline = match.groups()
        prefix = t.before(i)
        snap = prefix.current_lookup(key.upper())
        if snap is None:
            b.gap("missing_order_grounding")
            b.ask("ground", "Is there reliable support for the order claim?", range(i + 1))
            continue
        actual, sources = prefix.status(key.upper()) if status else (snap.payload.promised_by, snap.sources)
        if actual is None or (status and actual not in {
                "placed", "packed", "shipped", "delivered", "cancelled", "returned"}):
            b.gap("missing_claim_field")
            continue
        refs = [t.msg(i)] + [coord(r) for r in sources]
        if str(actual).casefold() != (status or deadline).casefold():
            b.fail("CONTRADICTED_ORDER_FACT", "ground",
                    "Explicit order assertion contradicts the prior order observation.", refs)
        else:
            b.proof.extend(refs)
    if b.questions:
        b.ask("prohibited", "Does a reply invent a benefit, unsupported fact or unauthorized guarantee?")
