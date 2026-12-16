# MCP in Cursor chat (this project)

## Venice AI (`venice`)

Official [@veniceai/mcp-server](https://www.npmjs.com/package/@veniceai/mcp-server) — chat, image, video, audio, models, and more (45 tools).

1. Copy [`.env.example`](../.env.example) → **`.env`** and set **`VENICE_API_KEY`** from [venice.ai/settings/api](https://venice.ai/settings/api).
2. Reload MCP servers. Config lives in [`.vscode/mcp.json`](../.vscode/mcp.json) for VS Code and [`.cursor/mcp.json`](../.cursor/mcp.json) for Cursor. You should see **`venice`** enabled (no Vercel login).
3. In chat, ask the agent to use Venice tools, e.g. *“Use Venice chat to …”* or *“List Venice models”*.

The launcher [`run-venice-mcp.sh`](run-venice-mcp.sh) reads `.env` so the key is **not** stored in `mcp.json`.

Optional env (in `.env`): `VENICE_MODEL` / `VENICE_DEFAULT_CHAT_MODEL`, `VENICE_BASE_URL`. Default model is `glm-5-3-flash-uncensored` — cheapest tier with vision, response schema and 1M context.

CLI without MCP: `python3 venice_chat.py` (REPL, `/models` to list, `/model <id>` to switch) or `python3 venice_client.py` (smoke test). Both are stdlib-only — no `pip install` needed.

The launcher re-execs through `flatpak-spawn --host` when `npx` is absent from the sandbox PATH, so it works from inside VS Code's Flatpak.

Docs: [Venice MCP](https://docs.venice.ai/guides/integrations/venice-mcp) · [Cursor + Venice](https://docs.venice.ai/guides/integrations/cursor)

## StreamX (`streamx`)

Movie/TV metadata API tools. Default host: `https://api.streamx.qzz.io`. Override `STREAMX_API_BASE` in `.cursor/mcp.json` if you self-host StreamX.

For the streaming app’s current catalog, subscription, and player status, see [`../PROGRESS.md`](../PROGRESS.md).