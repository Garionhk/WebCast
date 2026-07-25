"""Resource and path resolution helpers.

Handles two distinct location concerns:

* ``resource_path`` resolves *bundled* read-only assets (templates, icon,
  the Chromium zip, cloudflared.exe). When frozen by PyInstaller these live
  under ``sys._MEIPASS``; in a source checkout they live next to the package.
* ``appdata_dir`` resolves the *writable* per-user data directory under
  ``%LOCALAPPDATA%\\WebCast`` where the config DB and the extracted Chromium
  build are stored across runs.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "WebCast"


def is_frozen() -> bool:
    """True when running from a PyInstaller onefile/onedir bundle."""
    return getattr(sys, "frozen", False)


def _meipass() -> Path:
    """Root directory for bundled resources at runtime."""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base)
    # Source checkout: resources are bundled relative to the project root,
    # which is the parent of the ``webcast`` package directory.
    return Path(__file__).resolve().parent.parent


def resource_path(*parts: str) -> Path:
    """Resolve a path to a bundled resource.

    In a frozen build resources are added under ``_MEIPASS`` preserving their
    relative layout (e.g. ``webcast/templates/login.html``). In a source
    checkout the same relative path resolves against the project root.
    """
    return _meipass().joinpath(*parts)


def package_path(*parts: str) -> Path:
    """Resolve a path inside the installed ``webcast`` package directory."""
    return Path(__file__).resolve().parent.joinpath(*parts)


def appdata_dir() -> Path:
    """Writable per-user data directory (``%LOCALAPPDATA%\\WebCast``)."""
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    if not base:
        base = str(Path.home() / "AppData" / "Local")
    return Path(base) / APP_NAME


def ensure_dirs() -> Path:
    """Create the appdata directory tree if missing, return its path."""
    d = appdata_dir()
    d.mkdir(parents=True, exist_ok=True)
    (d / "chromium").mkdir(parents=True, exist_ok=True)
    return d


def config_db_path() -> Path:
    return appdata_dir() / "config.db"


def chromium_root() -> Path:
    return appdata_dir() / "chromium"
