"""Bundled Chromium bootstrap: first-run extraction and path resolution.

Chrome for Testing (win64) is shipped *inside* the exe as a single zip data
file. The first time WebCast runs it extracts that zip once to
``%LOCALAPPDATA%\\WebCast\\chromium\\<version>\\`` and drops a version marker.
On every later launch we detect the marker and skip straight to launching — we
never re-extract to PyInstaller's volatile ``_MEIPASS`` temp dir.
"""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path
from typing import Callable, Optional

from . import resources
from .config import Config

# Name of the bundled Chromium zip (placed in build/ and added via the spec).
CHROMIUM_ZIP_NAME = "chrome-win64.zip"
MARKER_NAME = ".webcast-extracted"


def _bundled_zip() -> Optional[Path]:
    """Locate the bundled Chromium zip if present in this build."""
    p = resources.resource_path("chrome-win64.zip")
    if p.exists():
        return p
    # Also look under a build/ prefix for source checkouts.
    p2 = resources.resource_path("build", "chrome-win64.zip")
    return p2 if p2.exists() else None


def _zip_version_tag(zip_path: Path) -> str:
    """Derive a stable folder name from the zip so re-runs are idempotent.

    We use the zip file's size as a cheap content tag; any new Chromium drop
    changes the size and therefore extracts into a fresh versioned folder.
    """
    return f"chrome-win64-{zip_path.stat().st_size}"


def _find_chrome_exe(root: Path) -> Optional[Path]:
    """Find chrome.exe somewhere under an extracted Chromium tree."""
    direct = root / "chrome-win64" / "chrome.exe"
    if direct.exists():
        return direct
    flat = root / "chrome.exe"
    if flat.exists():
        return flat
    for candidate in root.rglob("chrome.exe"):
        return candidate
    return None


def ensure_chromium(config: Config,
                    log: Optional[Callable[[str], None]] = None) -> Path:
    """Ensure a usable chrome.exe exists and return its path.

    Resolution order:
      1. Explicit ``browser_path`` override from config.
      2. Already-extracted build under appdata (fast path).
      3. First-run extraction of the bundled zip into appdata.

    Raises RuntimeError with a clear message if Chromium cannot be provided.
    """
    log = log or (lambda _m: None)

    # 1. Explicit override.
    override = config.browser_path
    if override:
        op = Path(override)
        if op.exists():
            log(f"Using configured browser_path: {op}")
            return op
        raise RuntimeError(
            f"Configured browser_path does not exist: {override}"
        )

    root = resources.chromium_root()
    root.mkdir(parents=True, exist_ok=True)

    zip_path = _bundled_zip()
    target_dir: Path

    if zip_path is not None:
        target_dir = root / _zip_version_tag(zip_path)
    else:
        # No bundled zip (e.g. running from source without fetch_chromium).
        # Try to find any previously extracted build.
        existing = _find_chrome_exe(root)
        if existing:
            log(f"Using previously extracted Chromium: {existing}")
            return existing
        raise RuntimeError(
            "No bundled Chromium zip found and none extracted yet. "
            "Run build/fetch_chromium.py (or set browser_path in config)."
        )

    marker = target_dir / MARKER_NAME

    # 2. Fast path — already extracted.
    if marker.exists():
        chrome = _find_chrome_exe(target_dir)
        if chrome:
            log(f"Chromium already extracted: {chrome}")
            return chrome
        # Marker present but binary missing — fall through to re-extract.
        log("Extraction marker present but chrome.exe missing; re-extracting.")

    # 3. First-run extraction.
    log(f"Extracting bundled Chromium to {target_dir} (first run only)...")
    if target_dir.exists():
        shutil.rmtree(target_dir, ignore_errors=True)
    target_dir.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(target_dir)
    except Exception as exc:  # noqa: BLE001 - surface a clean message
        shutil.rmtree(target_dir, ignore_errors=True)
        raise RuntimeError(f"Failed to extract bundled Chromium: {exc}") from exc

    chrome = _find_chrome_exe(target_dir)
    if not chrome:
        raise RuntimeError(
            "Chromium extracted but chrome.exe was not found in the archive."
        )

    marker.write_text("ok", encoding="utf-8")
    log(f"Chromium ready: {chrome}")
    return chrome
