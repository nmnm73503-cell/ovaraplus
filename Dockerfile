FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl ffmpeg openssl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# wasmtime runs the vidsrc.sh WASM decryptor for direct (ad-free) streams.
RUN pip install --no-cache-dir wasmtime==29.0.1

WORKDIR /app

COPY app.py \
    providors.py recommendations.py radio_browser.py \
    catalog_sources.py catalog_metadata.py country_data.py m3u_radio.py \
    vod_bulk.py vod_catalog.py omdb_browse.py pricing.py playback_sessions.py playlist_refresh.py i18n.py famous_search.py vidsrc_sh.py \
    app.js index.html styles.css config.js ./
COPY catalog ./catalog
COPY assets ./assets
COPY android/ovara-plus.apk ./android/ovara-plus.apk
COPY scripts/enrich_tvmaze_catalog.py ./enrich_tvmaze_catalog.py
COPY scripts/enrich_wikidata_movies.py ./enrich_wikidata_movies.py

ENV OVARA_HOST=0.0.0.0
ENV OVARA_DATA_DIR=/data

EXPOSE 8768

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python3 -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('PORT', os.environ.get('OVARA_PORT', '8768')) + '/api/health')"

CMD ["python3", "app.py"]
