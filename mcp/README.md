# StreamX in Cursor chat

The **StreamX** MCP server exposes movie/TV search, metadata, scores, and streaming tools to this project's Cursor agent.

## Use in chat

1. Open **Cursor Settings → MCP** and confirm `streamx` and `vercel` are listed (from `.cursor/mcp.json`).
2. Click **Needs login** on **vercel** once to authorize deploy/logs in chat.
3. Ask things like: *Search StreamX for Dune*, *Get scores for tt0133093*, *Trending movies on StreamX*.

## Point at your own API (`ovara` on Vercel)

When your Vercel project **`ovara`** is public (turn off **Deployment Protection** if you use SSO), set:

```json
"STREAMX_API_BASE": "https://your-ovara-deployment.vercel.app"
```

in `.cursor/mcp.json`, then reload MCP in Cursor.

Hosted default (no keys): `https://api.streamx.qzz.io`