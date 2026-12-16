"""Venice AI client helpers for Ovara+ (stdlib only, no SDK dependency).

Talks to the OpenAI-compatible /chat/completions endpoint over urllib so the
same code runs on the host and inside the slim container.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_BASE_URL = "https://api.venice.ai/api/v1"
# Cheapest tier that still has vision + response schema + 1M context.
DEFAULT_MODEL = "glm-5-3-flash-uncensored"
RETRY_STATUS = {408, 429, 500, 502, 503, 504}


class VeniceError(RuntimeError):
    """Venice call failure. `status` is the HTTP code, or None if unreachable."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status

    @property
    def retryable(self) -> bool:
        return self.status in RETRY_STATUS


def load_dotenv(path: Path | None = None) -> None:
    """Load KEY=VALUE pairs from .env into os.environ (does not override)."""
    env_path = path or (ROOT / ".env")
    if not env_path.is_file():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip("'").strip('"')
        if key and key not in os.environ:
            os.environ[key] = value


def venice_settings() -> dict[str, str]:
    load_dotenv()
    api_key = os.environ.get("VENICE_API_KEY", "").strip()
    if not api_key:
        raise ValueError("VENICE_API_KEY is missing. Set it in .env (see .env.example).")
    return {
        "api_key": api_key,
        "base_url": os.environ.get("VENICE_BASE_URL", DEFAULT_BASE_URL).strip().rstrip("/") or DEFAULT_BASE_URL,
        "model": os.environ.get("VENICE_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL,
    }


def _post(path: str, payload: dict, *, api_key: str, base_url: str, timeout: int = 120) -> dict:
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        f"{base_url}{path}",
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:400]
        if error.code == 401:
            raise VeniceError(
                "401 from Venice - VENICE_API_KEY is invalid or revoked. "
                "Get a fresh key at https://venice.ai/settings/api",
                status=401,
            ) from error
        raise VeniceError(f"HTTP {error.code} from Venice: {detail}", status=error.code) from error
    except urllib.error.URLError as error:
        raise VeniceError(f"Cannot reach Venice at {base_url}: {error.reason}") from error


def chat_completion(
    prompt: str,
    *,
    system: str = "You are a helpful assistant.",
    model: str | None = None,
    temperature: float = 0.2,
    max_tokens: int = 256,
    retries: int = 3,
) -> str:
    """Single-turn completion. Retries transient failures with backoff."""
    settings = venice_settings()
    payload = {
        "model": model or settings["model"],
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    last: Exception | None = None
    for attempt in range(retries):
        try:
            data = _post(
                "/chat/completions",
                payload,
                api_key=settings["api_key"],
                base_url=settings["base_url"],
            )
            return (data["choices"][0]["message"].get("content") or "").strip()
        except VeniceError as error:
            last = error
            if not error.retryable or attempt == retries - 1:
                raise
            time.sleep(2**attempt)
    raise last or VeniceError("Venice request failed")


def chat_messages(
    messages: list[dict],
    *,
    model: str | None = None,
    temperature: float = 0.4,
    max_tokens: int = 1024,
) -> str:
    """Multi-turn completion for the REPL; caller owns the history list."""
    settings = venice_settings()
    data = _post(
        "/chat/completions",
        {
            "model": model or settings["model"],
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        },
        api_key=settings["api_key"],
        base_url=settings["base_url"],
    )
    return (data["choices"][0]["message"].get("content") or "").strip()


if __name__ == "__main__":
    reply = chat_completion("Reply with exactly: venice-ok")
    print(json.dumps({"ok": True, "reply": reply}, ensure_ascii=False))
