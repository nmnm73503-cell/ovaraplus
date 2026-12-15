# MCP in Cursor chat (this project)

## Venice AI (`venice`)

Official [@veniceai/mcp-server](https://www.npmjs.com/package/@veniceai/mcp-server) — chat, image, video, audio, models, and more (45 tools).

1. Copy [`.env.example`](../.env.example) → **`.env`** and set **`VENICE_API_KEY`** from [venice.ai/settings/api](https://venice.ai/settings/api).
2. **Cursor → Settings → MCP** → reload servers. You should see **`venice`** enabled (no Vercel login).
3. In chat, ask the agent to use Venice tools, e.g. *“Use Venice chat to …”* or *“List Venice models”*.

The launcher [`run-venice-mcp.sh`](run-venice-mcp.sh) reads `.env` so the key is **not** stored in `mcp.json`.

Optional env (in `.env`): `VENICE_MODEL` / `VENICE_DEFAULT_CHAT_MODEL`, `VENICE_BASE_URL`.

CLI without MCP: `python3 venice_chat.py` or `python3 venice_client.py` (requires `pip install openai`).

Docs: [Venice MCP](https://docs.venice.ai/guides/integrations/venice-mcp) · [Cursor + Venice](https://docs.venice.ai/guides/integrations/cursor)

## StreamX (`streamx`)

Movie/TV metadata API tools. Default host: `https://api.streamx.qzz.io`. Override `STREAMX_API_BASE` in `.cursor/mcp.json` if you self-host StreamX.

For the streaming app’s current catalog, subscription, and player status, see [`../PROGRESS.md`](../PROGRESS.md).