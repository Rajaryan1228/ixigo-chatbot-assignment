"""ShopEase policy check for quality."""

from .base import Check


def evaluate(b: Check):
    """Refer language, tone and responsiveness to semantic review when dialogue is present."""
    if b.t.text or b.t.users:
        b.ask("language", "Was the reply polite, clear, brief, in the customer's language, responsive and supported by the observed resolution?")
