#!/usr/bin/env python3
"""Interactive Venice chat REPL for Ovara+.

Commands: /exit  /clear  /model [id]  /models  /system [text]
"""

from __future__ import annotations

import json
import os
import urllib.request

from venice_client import DEFAULT_BASE_URL, chat_messages, venice_settings

SYSTEM_DEFAULT = "You are a helpful assistant."


def list_models(base_url: str) -> list[str]:
    """Fetch text model ids from the public catalog (no auth needed)."""
    url = f"{base_url}/models?type=text"
    with urllib.request.urlopen(url, timeout=30) as response:
        data = json.loads(response.read().decode("utf-8"))
    return sorted(model["id"] for model in data.get("data", []))


def main() -> None:
    settings = venice_settings()
    model = settings["model"]
    system = SYSTEM_DEFAULT
    messages = [{"role": "system", "content": system}]
    print(f"Venice chat - model={model}")
    print("Commands: /exit  /clear  /model <id>  /models  /system <text>")
    print("-" * 56)

    while True:
        try:
            user = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nbye")
            return

        if not user:
            continue
        if user in {"/exit", "/quit", ":q"}:
            print("bye")
            return
        if user in {"/clear", "/reset"}:
            messages = [{"role": "system", "content": system}]
            print("(context cleared)")
            continue
        if user == "/models":
            try:
                for name in list_models(settings["base_url"] or DEFAULT_BASE_URL):
                    print(f"  {name}")
            except Exception as error:
                print(f"error> {error}")
            continue
        if user.startswith("/model"):
            _, _, wanted = user.partition(" ")
            if not wanted.strip():
                print(f"model> {model}")
            else:
                model = wanted.strip()
                os.environ["VENICE_MODEL"] = model
                print(f"model> {model}")
            continue
        if user.startswith("/system"):
            _, _, wanted = user.partition(" ")
            system = wanted.strip() or SYSTEM_DEFAULT
            messages[0] = {"role": "system", "content": system}
            print(f"system> {system}")
            continue

        messages.append({"role": "user", "content": user})
        try:
            reply = chat_messages(messages, model=model)
        except Exception as error:
            messages.pop()
            print(f"error> {error}")
            continue

        messages.append({"role": "assistant", "content": reply})
        print(f"venice> {reply}\n")


if __name__ == "__main__":
    main()
