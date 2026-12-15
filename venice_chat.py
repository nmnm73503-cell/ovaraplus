#!/usr/bin/env python3
"""Interactive Venice chat REPL for Ovara+."""

from __future__ import annotations

from venice_client import get_venice_client


def main() -> None:
    client, model = get_venice_client()
    messages = [{"role": "system", "content": "You are a helpful assistant."}]
    print(f"Venice chat · model={model}")
    print("Type a message and press Enter. Commands: /exit  /clear  /reset")
    print("-" * 48)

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
            messages = [{"role": "system", "content": "You are a helpful assistant."}]
            print("(context cleared)")
            continue

        messages.append({"role": "user", "content": user})
        try:
            response = client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=0.4,
                max_tokens=1024,
            )
            reply = (response.choices[0].message.content or "").strip()
        except Exception as error:
            messages.pop()
            print(f"error> {error}")
            continue

        messages.append({"role": "assistant", "content": reply})
        print(f"venice> {reply}\n")


if __name__ == "__main__":
    main()
