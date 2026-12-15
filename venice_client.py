"""Venice AI OpenAI-compatible client helpers for Ovara+."""

from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_BASE_URL = "https://api.venice.ai/api/v1"
DEFAULT_MODEL = "zai-org-glm-5-2"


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


def get_venice_client():
    """Return an OpenAI SDK client pointed at Venice."""
    try:
        from openai import OpenAI
    except ImportError as error:
        raise ImportError("Install the OpenAI SDK: pip install openai") from error

    settings = venice_settings()
    return OpenAI(api_key=settings["api_key"], base_url=settings["base_url"]), settings["model"]


def chat_completion(prompt: str, *, system: str = "You are a helpful assistant.") -> str:
    """Small /chat/completions helper used for smoke tests and app integration."""
    client, model = get_venice_client()
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        temperature=0.2,
        max_tokens=256,
    )
    choice = response.choices[0].message
    return (choice.content or "").strip()


if __name__ == "__main__":
    reply = chat_completion("Reply with exactly: venice-ok")
    print(json.dumps({"ok": True, "reply": reply}, ensure_ascii=False))
