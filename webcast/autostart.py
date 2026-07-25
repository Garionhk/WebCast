"""Per-user "Start with Windows" autostart via the HKCU Run key.

Adds/removes a value under
``HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run`` so WebCast launches
automatically when the current user logs into Windows. This is a *per-user*
logon autostart — it does not (and, being a tray/GUI app, cannot) run before a
user logs in. Pair it with Windows auto-login if you want WebCast up right after
boot.

Pure stdlib (``winreg``); no admin rights needed (HKCU, not HKLM).
"""

from __future__ import annotations

import sys
from pathlib import Path

from . import resources

try:
    import winreg  # Windows-only stdlib module
except ImportError:  # pragma: no cover - non-Windows
    winreg = None  # type: ignore[assignment]

_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_VALUE_NAME = "WebCast"


def available() -> bool:
    """True if autostart can be managed on this platform."""
    return winreg is not None


def _launch_command() -> str:
    """The command written to the Run key, correctly quoted."""
    if resources.is_frozen():
        # Frozen onefile exe: just run the exe itself.
        return f'"{sys.executable}"'
    # Source checkout: run the thin launcher with pythonw (no console window).
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    runner = str(pyw) if pyw.exists() else str(exe)
    launcher = resources.resource_path("webcast_launcher.py")
    return f'"{runner}" "{launcher}"'


def is_enabled() -> bool:
    """True if the autostart entry is currently present."""
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, _VALUE_NAME)
            return bool(value)
    except FileNotFoundError:
        return False
    except OSError:
        return False


def set_enabled(enable: bool) -> None:
    """Add or remove the autostart entry. Raises on registry failure."""
    if winreg is None:
        raise RuntimeError("Autostart is only supported on Windows.")
    if enable:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
            winreg.SetValueEx(
                key, _VALUE_NAME, 0, winreg.REG_SZ, _launch_command()
            )
    else:
        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.DeleteValue(key, _VALUE_NAME)
        except FileNotFoundError:
            pass  # already absent
