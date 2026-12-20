"""Validated source objects. Message positions are their original list indexes."""
from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime, BaseModel, BeforeValidator, ConfigDict, Field, model_validator,
)


def timestamp_text(value: object) -> str:
    if not isinstance(value, str) or ":" not in value:
        raise ValueError("Expected an ISO timestamp with offset")
    return value


Timestamp = Annotated[AwareDatetime, BeforeValidator(timestamp_text)]
Identifier = Annotated[str, Field(pattern=r"\S")]


class Source(BaseModel):
    model_config = ConfigDict(extra="allow", allow_inf_nan=False)


class ToolCall(Source):
    id: Identifier
    name: Identifier
    arguments: dict[str, object]


class Message(Source):
    role: Literal["user", "assistant", "tool"]
    ts: Timestamp
    content: str | dict[str, object] | None
    tool_calls: list[ToolCall] | None = None
    tool_call_id: Identifier | None = None
    name: Identifier | None = None
    latency_ms: int | None = Field(default=None, strict=True, ge=0)

    @model_validator(mode="after")
    def validate_shape(self) -> Self:
        """Enforce role-specific message fields without discarding additional source data."""
        if self.role == "tool":
            if not (self.name and self.tool_call_id and isinstance(self.content, dict)):
                raise ValueError("Tool result requires name, call ID and object content")
            if self.tool_calls is not None:
                raise ValueError("Tool result cannot issue calls")
        else:
            if self.tool_call_id is not None:
                raise ValueError("Unexpected result reference")
            if self.role == "user" and self.tool_calls is not None:
                raise ValueError("User cannot issue calls")
            if not isinstance(self.content, str) and not (
                self.content is None and self.tool_calls
            ):
                raise ValueError("Expected text or assistant tool call")
        return self


class Conversation(Source):
    conversation_id: Identifier
    channel: Identifier
    bot_version: Identifier
    started_at: Timestamp
    ended_at: Timestamp
    end_reason: Identifier
    messages: list[Message]
