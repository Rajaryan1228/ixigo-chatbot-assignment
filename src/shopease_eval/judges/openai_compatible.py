"""Chat Completions HTTP adapter. No SDK, implicit retries or redirects."""
import json
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPRedirectHandler

from .base import Config, ProviderError, Reply


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Chat:
    def complete(self, messages: list[dict], config: Config) -> Reply:
        key = os.environ.get(config.api_key_env)
        if not key:
            raise ProviderError("authentication")
        body = dict(messages=messages, model=config.model)
        body[config.token_parameter] = config.max_output_tokens
        for option in ("temperature", "seed"):
            if getattr(config, option) is not None:
                body[option] = getattr(config, option)
        if config.json_mode:
            body["response_format"] = {"type": "json_object"}
        return self.send(body, config, key)

    def send(self, body, config, key):
        request = Request(config.base_url.rstrip("/") + "/chat/completions",
                          data=json.dumps(body, ensure_ascii=False).encode(),
                          headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
        if getattr(self, "agent", None):
            request.add_header("User-Agent", self.agent)
        try:
            with build_opener(NoRedirect).open(request, timeout=config.timeout) as response:
                self.capture(getattr(response, "headers", {}))
                result = json.loads(response.read(4_000_000))
            usage = result.get("usage") or {}
            counts = [usage.get(k) for k in ("prompt_tokens", "completion_tokens")]
            if any(x is not None and (type(x) is not int or x < 0) for x in counts):
                raise ProviderError("invalid_response")
            text = result["choices"][0]["message"]["content"]
            if not isinstance(text, str):
                raise ProviderError("invalid_response")
            return self.parse(result, text, counts, config)
        except HTTPError as exc:
            self.capture(exc.headers or {})
            self.http_status = exc.code
            code = {401: "authentication", 403: "authentication", 408: "timeout",
                    429: "rate_limit", 413: "oversize", 400: "unsupported_parameters",
                    422: "unsupported_parameters"}.get(exc.code)
            if hasattr(self, "classify") and exc.code in (400, 422):
                code = self.classify(exc)
            raise ProviderError(code or ("server" if exc.code >= 500 else "request")) from None
        except (TimeoutError, URLError) as exc:
            raise ProviderError("timeout" if isinstance(getattr(exc, "reason", exc), TimeoutError)
                                else "network") from None
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise ProviderError("invalid_response") from None

    def capture(self, headers):
        pass

    def parse(self, result, text, counts, config):
        return Reply(text, *counts)
