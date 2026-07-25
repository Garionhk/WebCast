"""WebCast entry point and orchestration.

Wires together config, the Chromium bootstrap, the CDP browser driver, the
FastAPI/Uvicorn server (run in a dedicated asyncio thread), the public tunnel,
and the system-tray operator UI (run on the main thread).

Run from source with:  ``python -m webcast.main``
"""

from __future__ import annotations

import asyncio
import contextlib
import threading
import time
import traceback
from datetime import datetime
from typing import Optional

import uvicorn

from . import resources
from .audio import AudioCapture
from .auth import Authenticator
from .browser import BrowserManager
from .chromium import ensure_chromium
from .config import Config
from .ntfy import NtfyStore
from .server import AppContext, create_app
from .tunnel import TunnelProvider, create_tunnel


def _log_path():
    try:
        resources.ensure_dirs()
        return resources.appdata_dir() / "webcast.log"
    except Exception:  # noqa: BLE001
        return None


def _log(msg: str) -> None:
    """Log to stderr (when a console exists) and always to a logfile.

    The frozen exe is windowed (no console), so the logfile at
    ``%LOCALAPPDATA%\\WebCast\\webcast.log`` is the only way to see what
    happened. Keep this dependency-free and never let logging raise.
    """
    line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    try:
        print("[WebCast] " + msg, flush=True)
    except Exception:  # noqa: BLE001 - stdout may be absent when windowed
        pass
    path = _log_path()
    if path is not None:
        try:
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except Exception:  # noqa: BLE001
            pass


def _log_exc(prefix: str) -> None:
    """Log the current exception with a full traceback."""
    _log(f"{prefix}\n{traceback.format_exc()}")


class WebCastController:
    """Owns the whole lifecycle; the tray drives it through this object."""

    def __init__(self) -> None:
        resources.ensure_dirs()
        self.config = Config()
        self.auth = Authenticator(self.config)
        self.ntfy = NtfyStore()
        # Optional system-audio capture for the opt-in Audio+Video mode.
        # Detection runs here; if unavailable, the viewer never sees the toggle.
        self.audio = AudioCapture(log=_log)
        self.chrome_path = None
        self.browser: Optional[BrowserManager] = None
        self.ctx: Optional[AppContext] = None

        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._loop_thread: Optional[threading.Thread] = None
        self._uvicorn: Optional[uvicorn.Server] = None
        self._server_task: Optional[asyncio.Task] = None
        self._browser_task: Optional[asyncio.Task] = None

        self.tunnel: Optional[TunnelProvider] = None
        self.public_url: Optional[str] = None
        # The port the server actually bound to (may differ from the configured
        # preference if that one was busy). The tunnel always follows this.
        self.local_port: int = 0
        self._stopping = False
        # Tray sets this so background events can refresh the menu.
        self.on_state_change = lambda: None

    # -- startup -----------------------------------------------------------
    def bootstrap_browser(self) -> None:
        """Extract/locate Chromium (may take a few seconds on first run)."""
        self.chrome_path = ensure_chromium(self.config, log=_log)
        self.browser = BrowserManager(self.chrome_path)

    def start_backend(self) -> None:
        """Start the asyncio loop thread running the browser + server."""
        assert self.browser is not None
        self.auth = Authenticator(self.config)
        self.ctx = AppContext(self.config, self.auth, self.browser, self.audio)
        app = create_app(self.ctx)

        # Pick the effective port now: prefer the configured one, but if it is
        # already in use (e.g. a leftover instance), fall back to a free port so
        # the server still comes up — and the tunnel will point at this exact
        # port, never a stale collision.
        self.local_port = self._choose_port()
        if self.local_port != self.config.local_port:
            _log(
                f"Configured port {self.config.local_port} is busy; "
                f"using free port {self.local_port} instead."
            )

        ready = threading.Event()
        startup_error: dict = {}

        def _run() -> None:
            try:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                self._loop = loop

                async def _startup() -> None:
                    # Bring the web server up FIRST and independently. The
                    # browser is started concurrently in the background so a
                    # slow/hanging Chromium launch can never block the server
                    # (and thus the tunnel) from coming online. The viewer just
                    # shows "connecting" until the first frame arrives.
                    #
                    # log_config=None: in a windowed (no-console) frozen exe
                    # sys.stdout/stderr are None, and uvicorn's default logging
                    # setup can crash on that — so we disable it entirely.
                    cfg = uvicorn.Config(
                        app,
                        host="127.0.0.1",
                        port=self.local_port,
                        log_config=None,
                        log_level="warning",
                        access_log=False,
                        http="h11",          # pure-Python; deterministic frozen
                        ws="websockets",
                        lifespan="off",
                    )
                    self._uvicorn = uvicorn.Server(cfg)
                    self._server_task = loop.create_task(self._uvicorn.serve())
                    self._browser_task = loop.create_task(self._start_browser_bg())
                    ready.set()

                loop.run_until_complete(_startup())
                loop.run_forever()
            except Exception as exc:  # noqa: BLE001
                _log_exc("Backend loop thread crashed during startup")
                startup_error["err"] = exc
                ready.set()

        self._loop_thread = threading.Thread(target=_run, daemon=True)
        self._loop_thread.start()

        ready.wait(timeout=15)
        if "err" in startup_error:
            raise RuntimeError(
                f"Backend failed to start: {startup_error['err']}. "
                f"Details in {_log_path()}"
            )

        # Wait for uvicorn to actually be accepting connections. If the bind
        # fails, serve() raises inside the task — detect that and surface a clear
        # error instead of bringing up a tunnel pointed at a dead origin (502).
        deadline = time.time() + 30
        while time.time() < deadline:
            if self._uvicorn and getattr(self._uvicorn, "started", False):
                break
            if self._server_task and self._server_task.done():
                exc = self._server_task.exception()
                if exc is not None:
                    _log_exc("Web server task crashed")
                    raise RuntimeError(
                        f"Web server failed to start on port "
                        f"{self.local_port}: {exc}. Close any stray "
                        f"cloudflared.exe / chrome.exe from a previous run and "
                        f"try again."
                    )
                break
            time.sleep(0.1)
        else:
            raise RuntimeError(
                f"Web server did not become ready on port "
                f"{self.local_port} within 30s. See log: {_log_path()}"
            )

        # Confirm the origin is actually reachable before exposing a tunnel.
        if not self._port_is_open("127.0.0.1", self.local_port):
            raise RuntimeError(
                f"Web server reports started but port {self.local_port} "
                f"is not accepting connections."
            )
        _log(f"Server listening on http://127.0.0.1:{self.local_port}")

    async def _start_browser_bg(self) -> None:
        """Start the browser in the background, logging success or failure.

        Never raises into the loop — failures are logged so the server/tunnel
        stay up and the operator can read webcast.log.
        """
        try:
            _log("Starting bundled Chromium / CDP session...")
            await self.browser.start()
            _log("Browser ready; screencast running.")
        except Exception:  # noqa: BLE001
            _log_exc("Browser failed to start")

    @staticmethod
    def _port_is_open(host: str, port: int, timeout: float = 2.0) -> bool:
        """True if something is accepting TCP connections on host:port."""
        import socket

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            return s.connect_ex((host, port)) == 0

    def _choose_port(self) -> int:
        """Prefer the configured port; if busy, return a free ephemeral port."""
        import socket

        desired = self.config.local_port
        if not self._port_is_open("127.0.0.1", desired):
            return desired  # nothing listening => free to use
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]

    def start_tunnel(self) -> str:
        """Start (or restart) the configured public tunnel."""
        if not self.local_port:
            raise RuntimeError("Server not started yet; cannot start tunnel.")
        # A tunnel in front of a dead origin just yields 502s — refuse early.
        if not self._port_is_open("127.0.0.1", self.local_port):
            raise RuntimeError(
                f"Local server is not listening on port "
                f"{self.local_port}; not starting the tunnel."
            )
        self.stop_tunnel()
        self.tunnel = create_tunnel(
            self.config.tunnel_provider, self.local_port
        )
        # Re-notify if the provider later reports a different URL (reconnect).
        self.tunnel.on_url_change = self._on_url_change
        _log(f"Starting tunnel ({self.config.tunnel_provider})...")
        self.public_url = self.tunnel.start()
        _log(f"Public URL: {self.public_url}")
        # Push the public URL to any configured ntfy topics (best-effort).
        try:
            self.ntfy.notify_tunnel_up(self.public_url)
        except Exception:  # noqa: BLE001 - notifications must never break startup
            _log_exc("ntfy notification failed")
        self.on_state_change()
        return self.public_url

    def _on_url_change(self, url: str) -> None:
        """Handle a changed public URL from the tunnel's reader thread."""
        if not url or url == self.public_url:
            return
        _log(f"Public URL changed: {url}")
        self.public_url = url
        try:
            self.ntfy.notify_tunnel_up(url, changed=True)
        except Exception:  # noqa: BLE001
            _log_exc("ntfy URL-change notification failed")
        self.on_state_change()

    def stop_tunnel(self) -> None:
        if self.tunnel:
            with contextlib.suppress(Exception):
                self.tunnel.stop()
        self.tunnel = None
        self.public_url = None
        self.on_state_change()

    # -- password ----------------------------------------------------------
    def has_password(self) -> bool:
        return self.config.has_password()

    def set_password(self, password: str) -> None:
        self.auth.set_password(password)

    # -- shutdown ----------------------------------------------------------
    def shutdown(self) -> None:
        """Graceful teardown of everything."""
        if self._stopping:
            return
        self._stopping = True
        _log("Shutting down...")
        with contextlib.suppress(Exception):
            self.audio.stop()
        self.stop_tunnel()

        if self._loop and self._loop.is_running():
            async def _async_stop() -> None:
                if self._browser_task and not self._browser_task.done():
                    self._browser_task.cancel()
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        await self._browser_task
                if self._uvicorn:
                    self._uvicorn.should_exit = True
                if self._server_task:
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        await asyncio.wait_for(
                            asyncio.shield(self._server_task), timeout=8
                        )
                if self.browser:
                    with contextlib.suppress(Exception):
                        await self.browser.stop()

            fut = asyncio.run_coroutine_threadsafe(_async_stop(), self._loop)
            with contextlib.suppress(Exception):
                fut.result(timeout=15)
            self._loop.call_soon_threadsafe(self._loop.stop)

        if self._loop_thread:
            self._loop_thread.join(timeout=10)
        _log("Shutdown complete.")


def main() -> None:
    from . import __version__

    _log(f"=== WebCast {__version__} starting; logfile: {_log_path()} ===")

    try:
        controller = WebCastController()

        # Chromium first — this is the slow part on a cold first run.
        try:
            controller.bootstrap_browser()
        except Exception as exc:  # noqa: BLE001
            _log_exc("Chromium bootstrap failed")
            _fatal(f"Could not prepare bundled Chromium:\n{exc}")
            return

        # The tray owns the GUI loop and the password prompt; hand over.
        from .tray import run_tray  # late import so headless tests can skip it

        run_tray(controller, log=_log)
    except Exception as exc:  # noqa: BLE001 - last-resort diagnostics
        _log_exc("Fatal error in main()")
        _fatal(f"WebCast failed to start:\n{exc}\n\nLog: {_log_path()}")


def _fatal(message: str) -> None:
    """Show a fatal error to the operator without a console window."""
    _log("FATAL: " + message)
    with contextlib.suppress(Exception):
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("WebCast", message)
        root.destroy()


if __name__ == "__main__":
    main()
