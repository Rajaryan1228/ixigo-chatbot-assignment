"""Sarvam Token Factory V2. Never persist transport bodies or model reasoning."""
import json
import time
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

from .base import Config, ProviderError, Reply
from .gemini import credential
from .openai_compatible import NoRedirect
from .schemas import output_schema


def retry_delay(value):
    if not value:
        return 0
    try:
        return max(0, int(value))
    except ValueError:
        try:
            return max(0, parsedate_to_datetime(value).timestamp() - time.time())
        except (ValueError, TypeError, OverflowError):
            return 0


def parse(body):
    try:
        choice = body["choices"][0]
        text = choice["message"]["content"]
        usage = body.get("usage") or {}
        details = usage.get("completion_tokens_details") or {}
        counts = (usage.get("prompt_tokens"), usage.get("completion_tokens"),
                  details.get("reasoning_tokens", usage.get("reasoning_tokens")))
        if any(n is not None and (type(n) is not int or n < 0) for n in counts):
            raise ValueError()
        if not isinstance(text, str) and text is not None:
            raise ValueError()
        cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens",
                    usage.get("cached_tokens"))
        if cached is not None and (type(cached) is not int or cached < 0 or
                                   counts[0] is None or cached > counts[0]):
            raise ValueError()
        reason = choice.get("finish_reason")
        return Reply(text or "", *counts, truncated=reason == "length",
                     cached_input_tokens=cached,
                     finish=reason if reason in ("stop", "length", "content_filter") else None)
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        raise ProviderError("invalid_response") from None


class Sarvam:
    def complete(self, messages: list[dict], config: Config) -> Reply:
        key = credential("SARVAM_API_KEY")
        if not key:
            raise ProviderError("authentication")
        if config.provider != "sarvam" or config.base_url != "https://api.sarvam.ai/v2":
            raise ProviderError("request")
        body = dict(model=config.model, messages=messages, max_tokens=config.max_output_tokens,
                    reasoning_effort=None, stream=False)
        if config.temperature is not None:
            body["temperature"] = config.temperature
        if config.json_mode:
            body["response_format"] = dict(type="json_schema", json_schema=dict(
                name="evaluation", strict=True, schema=output_schema(config.prompt_version)))
        req = Request(config.base_url + "/chat/completions", data=json.dumps(body).encode(),
                      headers={"api-subscription-key": key, "Content-Type": "application/json"})
        try:
            with build_opener(NoRedirect).open(req, timeout=config.timeout) as res:
                return parse(json.loads(res.read(4_000_000)))
        except HTTPError as exc:
            code = {401: "authentication", 403: "authentication", 402: "credits_exhausted",
                    404: "model_unavailable", 408: "timeout", 429: "rate_limit"}.get(exc.code)
            if exc.code in (400, 403, 429):
                detail = exc.read(8192).lower()
                if any(t in detail for t in (b"insufficient credit", b"credit balance",
                                              b"credits exhausted", b"insufficient balance")):
                    code = "credits_exhausted"
            raise ProviderError(code or ("server" if exc.code >= 500 else "request"),
                                retry_delay((exc.headers or {}).get("Retry-After"))) from None
        except (TimeoutError, URLError, OSError) as exc:
            raise ProviderError("timeout" if isinstance(getattr(exc, "reason", exc), TimeoutError)
                                else "network") from None
        except ValueError:
            raise ProviderError("invalid_response") from None
