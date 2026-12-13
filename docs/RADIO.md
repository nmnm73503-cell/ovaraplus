# Radio tab — Radio Browser API

Ovara+ fills the **Radio** tab from the public [Radio Browser](https://www.radio-browser.info/) directory (used by many [radio-api](https://github.com/topics/radio-api) projects such as [AnowHosting/radio-browser-api-documentation](https://github.com/AnowHosting/radio-browser-api-documentation) and [Codelio-fr2/radio-api](https://github.com/Codelio-fr2/radio-api)).

No API key. A `User-Agent` header is required.

## Import stations

**Studio → Sync Radio** (runs in the background; large imports can take several minutes).

On deploy, radio sync runs when `OVARA_RADIO_BROWSER_SYNC_ON_DEPLOY=1` (default).

## Environment (optional)

```env
# Mirror (default: de1)
# OVARA_RADIO_BROWSER_API=https://de1.api.radio-browser.info/json
# OVARA_RADIO_BROWSER_USER_AGENT=OvaraPlus/1.0
# 0 = import until API returns no more pages
# OVARA_RADIO_BROWSER_LIMIT=0
# OVARA_RADIO_BROWSER_TAGS=jazz
OVARA_RADIO_BROWSER_SYNC_ON_START=0
OVARA_RADIO_BROWSER_SYNC_ON_DEPLOY=1
```

Stations are stored as `live` rows with ids `radio-{uuid}`, category `Radio`, and direct stream URLs. They appear only under **Radio**, not **Live TV**.

On phones, the section navigation stays fixed at the bottom and does not scroll sideways. Selecting a station asks the browser to start audio immediately and displays “Connecting to radio station…” while it loads. Browser autoplay rules and upstream station uptime can still block playback; confirm the station URL is publicly reachable and that you have permission to use it.