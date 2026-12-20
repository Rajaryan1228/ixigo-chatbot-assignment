"""Local inspection export. Never serialize message bodies or raw tool payloads."""
import hashlib
import re
from dataclasses import asdict

from .evidence import Evidence
from .tool_payloads import TOOLS


def token(value: str) -> str:
    return "id_" + hashlib.sha256(value.encode("utf8", "replace")).hexdigest()[:16]


def public_id(value: str) -> str:
    return value if re.fullmatch(r"(?:conv|call)_\d{1,8}", value) else token(value)


def mask(value: object) -> object:
    """Recursively suppress contact strings and sensitive diagnostic keys."""
    if isinstance(value, dict):
        return {str(mask(str(k))): "[redacted]" if re.search(
            r"name|contact|email|phone|password|secret|token|card|cvv|otp|credential|content|body|summary|address|description|arguments|api.key",
            str(k), re.I) else mask(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [mask(v) for v in value]
    if isinstance(value, str) and ("@" in value or re.search(r"(?:\d[ ().+-]*){10}", value)):
        return "[redacted]"
    return value


def safe_ref(ref: Evidence) -> dict:
    fields = asdict(ref)
    fields.pop("description")
    fields["timestamp"] = ref.timestamp.isoformat()
    fields["conversation_id"] = public_id(ref.conversation_id)
    fields["call_id"] = public_id(ref.call_id) if ref.call_id else None
    fields["tool"] = ref.tool if ref.tool in TOOLS or ref.tool is None else token(ref.tool)
    if not re.fullmatch(r"(?:content|tool_calls\.\d+)(?:\.\w+)*", ref.path):
        fields["path"] = "[redacted]"
    return fields
