"""Groq strict Chat Completions using the shared no-redirect transport."""
import json
import math
import os
import re
from typing import Literal

from pydantic import Field

from .base import Config, Reply, ProviderError
from .openai_compatible import Chat
from .schemas import Compact, REASONS


class Settings(Config):
    provider: Literal["openai_compatible"] = "openai_compatible"
    model: Literal["openai/gpt-oss-120b"] = "openai/gpt-oss-120b"
    base_url: Literal["https://api.groq.com/openai/v1"] = "https://api.groq.com/openai/v1"
    api_key_env: Literal["GROQ_API_KEY"] = "GROQ_API_KEY"
    reasoning_effort: Literal["low", "medium", "high"] = "medium"
    concurrency: Literal[1] = 1
    strict: Literal[True] = True
    max_output_tokens: int = Field(2400, ge=128, le=3000)
    max_requests: int = Field(15, ge=1, le=15)
    token_budget: int = Field(80000, ge=1, le=80000)
    rpm: int = Field(8, ge=1, le=8)
    tpm: int = Field(7000, ge=1, le=7000)
    retry_limit: int = Field(1, ge=0, le=1)


def schema():
    root = Compact.model_json_schema()
    defs = root.pop("$defs")

    def inline(node):
        if isinstance(node, list):
            return [inline(x) for x in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            return inline(defs[node["$ref"].split("/")[-1]])
        return {k:inline(v) for k, v in node.items() if k not in ("title", "minLength", "maxLength")}

    result = inline(root)
    result["properties"]["decisions"]["items"]["properties"]["id"]["enum"] = list(REASONS)
    return result


def body(messages, cfg):
    return dict(model=cfg.model, messages=messages, reasoning_effort=cfg.reasoning_effort,
                include_reasoning=False, max_completion_tokens=cfg.max_output_tokens,
                response_format=dict(type="json_schema", json_schema=dict(
                    name="support_review", strict=True, schema=schema())))


def estimate(messages, cfg):
    payload = body(messages, cfg)
    limit = payload.pop("max_completion_tokens")
    # Approximation for compact English/JSON. Reserve the full reasoning + output cap.
    size = sum(len(m["content"].encode()) for m in messages)
    size += len(json.dumps(payload["response_format"], separators=(",", ":")).encode())
    return math.ceil(size / 3.25) + 220 + limit


class Groq(Chat):
    agent = "ShopEase-Eval/0.1.0 (Python; structured-output evaluation)"

    def complete(self, messages, config):
        """Send a grouped request through the Groq transport."""
        self.usage = {}
        self.http_status = None
        self.headers = {}
        key = os.getenv(config.api_key_env)
        if not key:
            raise ProviderError("authentication")
        return self.send(body(messages, config), config, key)

    def capture(self, headers):
        """Keep rate-limit metadata separate from the model response."""
        self.headers = {k.lower():str(v) for k, v in headers.items()
                        if re.fullmatch(r"retry-after|x-ratelimit-(limit|remaining|reset)-(requests|tokens)", k, re.I)
                        and re.fullmatch(r"[\d.smhd]+", str(v))}

    def parse(self, result, text, counts, config):
        if result["model"] != config.model:
            raise ProviderError("model_mismatch")
        finish = result["choices"][0]["finish_reason"]
        reasoning = (result["usage"].get("completion_tokens_details") or {}).get("reasoning_tokens")
        if reasoning is not None and (type(reasoning) is not int or reasoning < 0):
            raise ProviderError("invalid_response")
        self.usage = dict(input_tokens=counts[0], output_tokens=counts[1], reasoning_tokens=reasoning)
        if finish != "stop":
            raise ProviderError("truncated" if finish == "length" else "invalid_response")
        return Reply(text, *counts, reasoning_tokens=reasoning, finish=finish)

    def classify(self, exc):
        # Never retain the server message or failed generation.
        try:
            info=json.loads(exc.read(1000000))["error"]
            code=info.get("code")
            if code in ("json_validate_failed", "context_length_exceeded", "model_not_found",
                        "invalid_request_error", "request_too_large", "invalid_json"):
                return code
            if "max_completion_tokens" in str(info.get("message", "")):
                return "completion_limit"
        except (ValueError, TypeError, AttributeError, KeyError, OSError):
            pass
        return "unsupported_parameters"
