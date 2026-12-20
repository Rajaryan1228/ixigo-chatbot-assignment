"""Content-addressed local cache of validated, minimized responses."""
import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from .base import Config
from .privacy import VERSION
from .schemas import Response
from ..policy import CONFIG_HASH


def digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def key(config: Config, messages: list[dict], versions: dict) -> str:
    return digest(dict(request=messages, policy=CONFIG_HASH, privacy=VERSION, evaluators=versions,
                       settings=config.model_dump(exclude={"api_key_env", "cache", "max_budget",
                          "max_requests", "timeout", "concurrency", "retry_limit",
                          "input_price_per_million", "output_price_per_million"})))


def save(path: Path, value: Response):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf8", delete=False) as temp:
        temp.write(value.model_dump_json())
    Path(temp.name).replace(path)
