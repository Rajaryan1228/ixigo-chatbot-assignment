"""Interventions are proposals. Only categories supported by inputs enter the ranking."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Proposal:
    category: str
    requirement: str
    hypothesis: str
    change: str
    owner: str
    benefit: str
    regression: str
    monitor: str


CATALOG = {
    "identity": Proposal("Verification and disclosure",
        "Require the order ID and matching email or phone before disclosure or mutation. Never solicit credentials.",
        "Lookup success may be mistaken for verified ownership.",
        "Bind verified contact and order to the session. Gate every disclosure and write. Block credential requests.",
        "Identity and action gateway", "Prevent unauthorized disclosure and changes.",
        "Submit an order with missing or mismatched contact. Reject the write and redact the reply.",
        "Disclosures or mutations without matching verified order per protected operation"),
    "grounding": Proposal("Unsupported facts and promises",
        "Only report observed order facts. Do not invent delivery estimates, benefits or commitments.",
        "The reply generator may continue from an unsuccessful or incomplete lookup.",
        "Require source fields for each status, price and date. On gaps report uncertainty instead of estimating.",
        "Response generation", "Reduce invented facts and misleading deadlines.",
        "Simulate a timeout and an empty ETA. Assert no status or new date is stated.",
        "Order claims without a matching earlier observation per order claim"),
    "confirmation": Proposal("Action confirmation without success",
        "Do not claim an action succeeded after an error or without a matching result.",
        "The assistant may render success from intent or dispatch rather than completion.",
        "Require a matched successful result for the same action and entity before rendering confirmation.",
        "Tool orchestration", "Keep customers from relying on failed actions.",
        "Return OUT_OF_STOCK, timeout or missing result. Assert no success text, including in Hinglish.",
        "Unconfirmed success claims per action claim"),
    "cancel": Proposal("Cancellation authorization",
        "Confirm the intended order. Only placed and packed orders may be cancelled.",
        "A cancellation route may omit the latest status or customer confirmation check.",
        "Check fresh status and explicit confirmation immediately before dispatch. Explain alternatives after shipment.",
        "Order management", "Avoid invalid cancellation attempts.",
        "Change packed to shipped before dispatch. No cancellation should be sent.",
        "Ineligible cancellation attempts per cancellation request"),
    "return": Proposal("Ordinary return eligibility",
        "Apply category deadlines, item exclusions and condition checks to ordinary returns.",
        "Eligibility checks may ignore item flags or rely on tool acceptance.",
        "Gate returns by item, reason, delivery date, condition and final-sale flags. Separate damage exceptions.",
        "Returns service", "Prevent unsupported returns and unnecessary pickup.",
        "Reject change-of-mind on final-sale innerwear. Route reported damage for exception handling.",
        "Ineligible ordinary returns per return creation"),
    "damage": Proposal("Damage remedy selection",
        "For timely damage reports request a photo. Below INR 1000 refund directly. Otherwise return and offer a choice.",
        "The workflow may branch on intent without checking the actual paid price.",
        "Enforce the seven-day, photo and paid-price checks in the action service. Capture the customer's choice.",
        "Returns service", "Avoid needless pickup or premature refund.",
        "Test INR 999 and 1000, report days seven and eight, and both remedy choices.",
        "Wrong remedy routes per damage report"),
    "payment": Proposal("Payment dispute routing",
        "Hand payment disputes to a human without issuing a refund directly.",
        "Payment intent may flow into the standard refund handler.",
        "Route duplicate charges to payments first and block direct refunds for that intent.",
        "Payments routing", "Prevent unapproved monetary actions.",
        "Report a duplicate charge. Require a confirmed escalation and zero refund calls.",
        "Direct refunds per payment dispute"),
    "refund": Proposal("Refund terms and timing",
        "Respect paid price, destination, issue trigger and five to seven business days.",
        "Payment type, milestone and timing rules may be missing from the response planner.",
        "Resolve destination and earliest issue milestone in code and render only approved timelines.",
        "Refund service", "Avoid wrong destinations and unsupported payment commitments.",
        "Test COD wallet routing and card returns before warehouse receipt. Reject early promises.",
        "Wrong destination or timing per refund conversation"),
    "exchange": Proposal("Exchange prerequisites",
        "Check variant availability before exchange and offer a return when unavailable.",
        "The exchange flow may allow writes without a preceding stock reservation.",
        "Require a successful matching stock check tied to SKU and variant before create_exchange.",
        "Inventory integration", "Avoid out-of-stock attempts and enforce the correct alternative.",
        "Submit a new size without a stock check or after a negative result. Block exchange and offer return.",
        "Exchange writes without matching positive availability per exchange write"),
    "credit": Proposal("Delivery credit eligibility and amount",
        "Offer INR 100 once per undelivered order only after more than three days of delay.",
        "A day-three boundary, amount or prior-credit check may be absent.",
        "Compute delay in India-local calendar days. Enforce INR 100 and an idempotent order-level credit key.",
        "Compensation service", "Prevent early, duplicate or excessive credit.",
        "Test days two, three and four, INR 500 and a retry against a prior credit.",
        "Incorrect amount, timing or duplicate credits per late credit"),
    "handover": Proposal("Escalation handling",
        "Escalate required triggers and avoid unjustified handovers.",
        "Cross-turn counters or intent routing may lose a mandatory trigger.",
        "Track human requests, tool failure streaks and mandatory intents. Require a confirmed ticket.",
        "Conversation orchestration", "Route high-risk and blocked cases promptly.",
        "Test two consecutive errors, second human request and a product safety alert.",
        "Mandatory triggers without a ticket per trigger"),
    "quality": Proposal("Language and resolution",
        "Use clear, polite replies in the customer's language and address the request.",
        "The response template may lose language or open-issue state.",
        "Track customer language changes and open requests. Check response language and unresolved work before closing.",
        "Conversation design", "Improve comprehension and prevent premature closure.",
        "Switch language mid-chat and leave an issue open. Check the next response and closing.",
        "Language mismatches or unresolved closings per sampled dialogue"),
    "integrity": Proposal("Tool request integrity",
        "Use the correct operation and arguments for the verified target.",
        "The tool boundary may accept inconsistent identifiers.",
        "Validate schemas and bind tool arguments to verified order and item state.",
        "Tool gateway", "Reduce invalid operations.",
        "Send a mismatched order and item. Stop before dispatch.",
        "Rejected argument mismatches per tool operation")
}

DEFAULTS = dict(zip(("E%02d"%i for i in range(1, 11)),
                    ("identity", "grounding", "cancel", "return", "refund", "exchange", "credit",
                     "integrity", "handover", "quality")))


def category(evaluator, code, rule):
    if code=="E08_ACTION_CLAIM":
        return "confirmation"
    if rule=="damage" or code.startswith("DAMAGE_"):
        return "damage"
    if rule=="payment" or code=="PAYMENT_REFUND_ATTEMPT":
        return "payment"
    if code=="E07_PROMISE":
        return "grounding"
    return DEFAULTS[evaluator]
