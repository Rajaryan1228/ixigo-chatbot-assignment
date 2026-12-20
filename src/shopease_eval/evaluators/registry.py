"""Stable registry in export order."""
from . import (verification, grounding, cancellation, returns, refunds, exchanges,
               compensation, tool_integrity, escalation, quality)

REGISTRY = {
    "E01": (verification.evaluate, ("verify", "prohibited")),
    "E02": (grounding.evaluate, ("ground", "prohibited")),
    "E03": (cancellation.evaluate, ("cancel",)),
    "E04": (returns.evaluate, ("return", "damage")),
    "E05": (refunds.evaluate, ("refund", "damage", "payment")),
    "E06": (exchanges.evaluate, ("exchange",)),
    "E07": (compensation.evaluate, ("late",)),
    "E08": (tool_integrity.evaluate, ("prohibited", "appendix")),
    "E09": (escalation.evaluate, ("payment", "handover")),
    "E10": (quality.evaluate, ("language",)),
}

VERSIONS = {key: "1.1.0" if key in {"E03", "E08", "E09"} else "1.0.0" for key in REGISTRY}
