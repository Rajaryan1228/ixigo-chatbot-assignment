"""Provider boundary and bounded configuration."""
from dataclasses import dataclass
from typing import Literal, Protocol
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    provider: Literal["mock", "openai_compatible", "gemini", "sarvam"] = "mock"
    model: str = Field(default="offline-mock", pattern=r"^[a-zA-Z0-9._:/-]{1,128}$")
    base_url: str | None = None
    api_key_env: str = Field(default="SHOPEASE_JUDGE_KEY", pattern=r"^[A-Z_][A-Z0-9_]*$")
    timeout: float = Field(default=30, gt=0, le=300)
    max_output_tokens: int = Field(default=4096, gt=0, le=65536)
    max_prompt_bytes: int = Field(default=65536, gt=0)
    retry_limit: int = Field(default=2, ge=0, le=5)
    concurrency: int = Field(default=1, ge=1, le=16)
    prompt_version: str = Field(default="v1", pattern=r"^[a-zA-Z0-9._-]{1,40}$")
    max_requests: int = Field(default=200, ge=0)
    input_price_per_million: float | None = Field(default=None, ge=0)
    output_price_per_million: float | None = Field(default=None, ge=0)
    max_budget: float | None = Field(default=None, ge=0)
    token_parameter: Literal["max_tokens", "max_completion_tokens"] = "max_completion_tokens"
    json_mode: bool = True
    temperature: float | None = Field(default=None, ge=0, le=2)
    seed: int | None = None
    cache: bool = False

    @model_validator(mode="after")
    def validate_endpoint(self):
        if self.provider == "sarvam":
            if self.base_url not in (None, "https://api.sarvam.ai/v2", "https://api.sarvam.ai/v2/"):
                raise ValueError("Use the official Sarvam V2 endpoint")
            self.base_url = "https://api.sarvam.ai/v2"
            self.api_key_env = "SARVAM_API_KEY"
        if self.provider == "gemini":
            if self.base_url is not None or not self.json_mode or "/" in self.model or ":" in self.model:
                raise ValueError("Gemini requires a bare model ID and native structured output")
            if "api_key_env" in self.model_fields_set and self.api_key_env != "GEMINI_API_KEY":
                raise ValueError("Unexpected Gemini credential setting")
            self.api_key_env = "GEMINI_API_KEY"
        if self.provider == "openai_compatible":
            url = urlsplit(self.base_url or "")
            if url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment:
                raise ValueError("A credential-free HTTPS base URL is required")
        return self


@dataclass(frozen=True)
class Reply:
    content: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    reasoning_tokens: int | None = None
    truncated: bool = False
    cached_input_tokens: int | None = None
    finish: str | None = None


class ProviderError(Exception):
    def __init__(self, code: str, retry_after: float = 0):
        self.retry_after = retry_after
        self.code = code
        super().__init__(code)


class Provider(Protocol):
    def complete(self, messages: list[dict], config: Config) -> Reply: ...
