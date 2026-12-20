"""Source coordinates stay separate from sensitive observation values."""
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from .schemas import Conversation, ToolCall


class Category(StrEnum):
    OBSERVED = "observed"
    DERIVED = "derived"
    MISSING = "missing"
    AMBIGUOUS = "ambiguous"
    CONFLICTING = "conflicting"


@dataclass(frozen=True)
class Evidence:
    conversation_id: str
    line: int
    index: int
    role: str
    timestamp: datetime
    path: str
    category: Category
    tool: str | None = None
    call_id: str | None = None
    description: str | None = None


def reference(c: Conversation, line: int, index: int, path: str,
              call: ToolCall | None = None, category: Category = Category.OBSERVED) -> Evidence:
    m = c.messages[index]
    return Evidence(c.conversation_id, line, index, m.role, m.ts, path, category,
                    call.name if call else m.name, call.id if call else m.tool_call_id)
