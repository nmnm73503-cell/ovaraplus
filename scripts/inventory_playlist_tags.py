#!/usr/bin/env python3
"""Create a non-playable inventory of playlist entries and their supplied groups."""
import argparse
import json
import os
import re
import tempfile
import urllib.request
from pathlib import Path
from urllib.parse import urlparse


ROOT = Path(__file__).resolve().parents[1]
SOURCE = "https://shovo127.github.io/IPTV-By-Shovo/index.m3u"
MAX_BYTES = 16 * 1024 * 1024
ATTRIBUTE = re.compile(r'([\w-]+)="([^"]*)"')


def inventory(text):
    if not text.lstrip("\ufeff \r\n").startswith("#EXTM3U"):
        raise ValueError("The source is not an M3U playlist.")
    pending = None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("#EXTINF:"):
            metadata, separator, title = line.partition(",")
            attrs = dict(ATTRIBUTE.findall(metadata))
            pending = (title.strip() if separator else "", attrs)
        elif line and not line.startswith("#") and pending is not None:
            title, attrs = pending
            pending = None
            parsed = urlparse(line)
            if not title or parsed.scheme not in ("http", "https") or not parsed.hostname:
                continue
            group = attrs.get("group-title", "").strip()
            yield {
                "title": title,
                "tvg_id": attrs.get("tvg-id", "").strip(),
                "tags": [{"category": "playlist_group", "value": group, "source": "playlist"}] if group else [],
            }


def write_inventory(text, output):
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        count = tagged = 0
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=output.parent, delete=False) as file:
            tmp = file.name
            for record in inventory(text):
                file.write(json.dumps(record, ensure_ascii=False) + "\n")
                count += 1
                tagged += bool(record["tags"])
        if not count:
            raise ValueError("The playlist contains no usable entries.")
        os.replace(tmp, output)
        tmp = None
        return count, tagged
    finally:
        if tmp is not None:
            os.unlink(tmp)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "catalog-tags" / "shovo-inventory.jsonl")
    args = parser.parse_args()
    try:
        request = urllib.request.Request(SOURCE, headers={"User-Agent": "OvaraPlus-Catalog-Test/1.0"})
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES:
            raise ValueError("The playlist exceeds the inspection size limit.")
        count, tagged = write_inventory(body.decode("utf-8-sig"), args.output)
    except (OSError, UnicodeError, ValueError) as error:
        parser.exit(1, f"Inventory failed: {error}\n")
    print(f"Inventoried {count} entries; {tagged} have playlist group tags. No stream URLs stored.")


if __name__ == "__main__":
    main()
