"""localhost.run tunnel provider via the built-in Windows OpenSSH client.

Windows 10/11 ship ``ssh``, so nothing needs bundling. We run
``ssh -R 80:127.0.0.1:<port> nokey@localhost.run`` and scrape the assigned
``*.lhr.life`` / ``*.localhost.run`` URL from stdout.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import threading
import time
from typing import Optional

from .base import TunnelProvider

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
_URL_RE = re.compile(r"https://[-a-z0-9.]+\.(?:lhr\.life|localhost\.run)")


class LocalhostRunTunnel(TunnelProvider):
    def __init__(self, local_port: int) -> None:
        super().__init__(local_port)
        self._proc: Optional[subprocess.Popen] = None
        self._reader: Optional[threading.Thread] = None

    def start(self, timeout: float = 40.0) -> str:
        ssh = shutil.which("ssh")
        if not ssh:
            raise RuntimeError(
                "OpenSSH client (ssh) not found. Install the Windows OpenSSH "
                "client or switch tunnel_provider to cloudflare."
            )

        self._proc = subprocess.Popen(
            [
                ssh,
                "-o", "StrictHostKeyChecking=no",
                "-o", "UserKnownHostsFile=NUL",
                "-o", "ServerAliveInterval=30",
                "-R", f"80:127.0.0.1:{self.local_port}",
                "nokey@localhost.run",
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
                    # ssh reconnected with a different hostname.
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
                    "ssh tunnel exited before reporting a URL "
                    f"(code {self._proc.returncode})."
                )
            time.sleep(0.2)

        self.stop()
        raise RuntimeError("Timed out waiting for localhost.run public URL.")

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
