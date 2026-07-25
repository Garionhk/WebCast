"""Download Chrome for Testing (Stable, win64) into build/chrome-win64.zip.

Reads Google's Chrome-for-Testing JSON feed, picks the Stable channel ``chrome``
``win64`` download, and saves the zip next to this script. The build spec then
bundles that zip as a data file inside the onefile exe.

Usage:  python build/fetch_chromium.py
"""

from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

FEED_URL = (
    "https://googlechromelabs.github.io/chrome-for-testing/"
    "last-known-good-versions-with-downloads.json"
)
OUT_NAME = "chrome-win64.zip"


def _http_get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "WebCast-build"})
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310
        return resp.read()


def main() -> int:
    out_dir = Path(__file__).resolve().parent
    out_path = out_dir / OUT_NAME

    if out_path.exists():
        print(f"[fetch_chromium] {out_path} already exists; skipping download.")
        print("[fetch_chromium] Delete it to force a re-download.")
        return 0

    print("[fetch_chromium] Fetching Chrome-for-Testing version feed...")
    feed = json.loads(_http_get(FEED_URL).decode("utf-8"))

    try:
        stable = feed["channels"]["Stable"]
        version = stable["version"]
        downloads = stable["downloads"]["chrome"]
    except KeyError as exc:  # noqa: PERF203
        print(f"[fetch_chromium] Unexpected feed structure: missing {exc}")
        return 2

    url = None
    for entry in downloads:
        if entry.get("platform") == "win64":
            url = entry.get("url")
            break
    if not url:
        print("[fetch_chromium] No win64 chrome download found in feed.")
        return 3

    print(f"[fetch_chromium] Stable version: {version}")
    print(f"[fetch_chromium] Downloading: {url}")
    data = _http_get(url)
    out_path.write_bytes(data)
    size_mb = len(data) / (1024 * 1024)
    print(f"[fetch_chromium] Saved {out_path} ({size_mb:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
