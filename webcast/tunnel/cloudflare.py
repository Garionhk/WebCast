"""Cloudflare quick-tunnel provider.

Runs the bundled ``cloudflared.exe tunnel --url http://127.0.0.1:<port>`` and
scrapes the assigned ``*.trycloudflare.com`` URL from its output. The binary is
bundled in the onefile build and extracted from ``sys._MEIPASS``; if absent we
fall back to a ``cloudflared`` found on PATH.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import threading
import time
from typing import Optional

from .. import resources
from .base import TunnelProvider

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
_URL_RE = re.compile(r"https://[-a-z0-9]+\.trycloudflare\.com")


def _resolve_cloudflared() -> Optional[str]:
    """Find cloudflared.exe: bundled first, then PATH."""
    bundled = resources.resource_path("cloudflared.exe")
    if bundled.exists():
        return str(bundled)
    bundled2 = resources.resource_path("build", "cloudflared.exe")
    if bundled2.exists():
        return str(bundled2)
    on_path = shutil.which("cloudflared")
    return on_path


class CloudflareTunnel(TunnelProvider):
    def __init__(self, local_port: int) -> None:
        super().__init__(local_port)
        self._proc: Optional[subprocess.Popen] = None
        self._reader: Optional[threading.Thread] = None

    def start(self, timeout: float = 40.0) -> str:
        exe = _resolve_cloudflared()
        if not exe:
            raise RuntimeError(
                "cloudflared.exe not found (not bundled and not on PATH)."
            )

        self._proc = subprocess.Popen(
            [
                exe,
                "tunnel",
                "--no-autoupdate",
                "--url",
                f"http://127.0.0.1:{self.local_port}",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            creationflags=_CREATE_NO_WINDOW,
        )

        url_holder: dict = {}

        def _read_output() -> None:
            assert self._proc and self._proc.stdout
            for line in self._proc.stdout:
                m = _URL_RE.search(line)
                if not m:
                    continue
                url = m.group(0)
                if "url" not in url_holder:
                    url_holder["url"] = url
                elif url != self._public_url:
                    # cloudflared reconnected with a different hostname.
                    self._public_url = url
                    cb = self.on_url_change
                    if cb is not None:
                        try:
                            cb(url)
                        except Exception:  # noqa: BLE001 - never kill the reader
                            pass

        self._reader = threading.Thread(target=_read_output, daemon=True)
        self._reader.start()

        deadline = time.time() + timeout
        while time.time() < deadline:
            if "url" in url_holder:
                self._public_url = url_holder["url"]
                return self._public_url
            if self._proc.poll() is not None:
                raise RuntimeError(
                    "cloudflared exited before reporting a URL "
                    f"(code {self._proc.returncode})."
                )
            time.sleep(0.2)

        self.stop()
        raise RuntimeError("Timed out waiting for cloudflared public URL.")

    def stop(self) -> None:
        if self._proc and self._proc.poll() is None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=5)
            except Exception:  # noqa: BLE001
                try:
                    self._proc.kill()
                except Exception:  # noqa: BLE001
                    pass
        self._proc = None
        self._public_url = None

    @property
    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None
