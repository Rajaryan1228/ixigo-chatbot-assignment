"""Native Gemini Developer API. No SDK client until an authorized cache miss."""
import os
from contextlib import contextmanager
from pathlib import Path

from dotenv import dotenv_values

from .base import Config, ProviderError, Reply
from .schemas import output_schema


def credential(name="GEMINI_API_KEY"):
    value = os.environ.get(name)
    if value is None:
        value = dotenv_values(Path(".env"), interpolate=False).get(name)
    return (value or "").strip()


@contextmanager
def translated_errors():
    from google.genai.errors import APIError
    import httpx2
    try:
        yield
    except APIError as exc:
        code = {401: "authentication", 403: "authentication", 404: "model_unavailable",
                408: "timeout", 429: "rate_limit"}.get(exc.code)
        raise ProviderError(code or ("server" if exc.code >= 500 else "request")) from None
    except (TimeoutError, httpx2.TimeoutException):
        raise ProviderError("timeout") from None
    except (OSError, httpx2.TransportError):
        raise ProviderError("network") from None
    except ProviderError:
        raise
    except Exception:
        raise ProviderError("provider_error") from None


class Gemini:
    client = None

    def verify(self, config: Config):
        """Check configured model availability separately from inference."""
        from google import genai
        from google.genai import types
        with translated_errors():
            if self.client is None:
                key = credential()
                if not key:
                    raise ProviderError("authentication")
                self.client = genai.Client(
                    api_key=key, vertexai=False,
                    http_options=types.HttpOptions(
                        base_url="https://generativelanguage.googleapis.com",
                        timeout=max(1, int(config.timeout * 1000)),
                        retry_options=types.HttpRetryOptions(attempts=1)))
            model = self.client.models.get(model=config.model)
            if model.name and model.name.removeprefix("models/") != config.model:
                raise ProviderError("model_unavailable")
            if "generateContent" not in (model.supported_actions or []):
                raise ProviderError("model_unavailable")

    def complete(self, messages: list[dict], config: Config) -> Reply:
        """Request structured output and return provider usage with the reply."""
        from google.genai import types
        with translated_errors():
            result = self.client.models.generate_content(
                model=config.model, contents=messages[1]["content"],
                config=types.GenerateContentConfig(
                    system_instruction=messages[0]["content"],
                    response_mime_type="application/json",
                    response_json_schema=getattr(self, "contract", None) or output_schema(config.prompt_version),
                    max_output_tokens=config.max_output_tokens,
                    temperature=config.temperature, seed=config.seed,
                    automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True)))
            usage = result.usage_metadata
            output = usage.candidates_token_count if usage else None
            self.visible = output
            self.total = getattr(usage, "total_token_count", None)
            if output is not None:
                output += usage.thoughts_token_count or 0
            reason = result.candidates[0].finish_reason if result.candidates else None
            return Reply(result.text or "", usage.prompt_token_count if usage else None, output,
                         usage.thoughts_token_count if usage else None,
                         reason == "MAX_TOKENS", usage.cached_content_token_count if usage else None,
                         reason.value if reason else None)
