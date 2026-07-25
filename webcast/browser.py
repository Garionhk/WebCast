"""Headless Chromium driver over the raw Chrome DevTools Protocol.

No Playwright / Selenium / pyppeteer. We launch a portable Chrome for Testing
subprocess with remote debugging enabled, speak CDP over a WebSocket, attach to
a page target (flatten mode), drive a screencast, and forward input events.

Two distinct "session id" concepts appear and must not be confused:

* ``self._session_id`` — the CDP page session id from ``Target.attachToTarget``
  (flatten). It is attached to every page/input command we send.
* the per-frame ``sessionId`` carried inside each ``Page.screencastFrame``
  event payload — used only as the argument to ``Page.screencastFrameAck``.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Dict, Optional

import websockets

# Hide child-process console windows on Windows (this is a windowed app).
_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

VIEWPORT_WIDTH = 1280
VIEWPORT_HEIGHT = 800
SCREENCAST_QUALITY = 60


def _assign_kill_on_close_job(proc: subprocess.Popen):
    """Put a Windows process into a Job Object that kills the whole tree.

    With ``JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`` set, when our process exits and
    the job handle is closed — even on a crash or a force-kill — Windows
    terminates every process in the job, including all of Chromium's child
    processes (renderer/GPU/utility). Returns the job handle (keep it alive) or
    None if unavailable.
    """
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        class _BASIC(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class _IO(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in (
                "ReadOperationCount", "WriteOperationCount",
                "OtherOperationCount", "ReadTransferCount",
                "WriteTransferCount", "OtherTransferCount")]

        class _EXT(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", _BASIC),
                ("IoInfo", _IO),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return None

        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
        info = _EXT()
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        JobObjectExtendedLimitInformation = 9
        if not kernel32.SetInformationJobObject(
            job, JobObjectExtendedLimitInformation,
            ctypes.byref(info), ctypes.sizeof(info),
        ):
            kernel32.CloseHandle(job)
            return None

        # proc._handle is the OS process HANDLE created by Popen.
        if not kernel32.AssignProcessToJobObject(job, int(proc._handle)):
            kernel32.CloseHandle(job)
            return None
        return job
    except Exception:  # noqa: BLE001 - best-effort; fall back to taskkill
        return None


def _kill_process_tree(pid: int) -> None:
    """Force-kill a process and all of its descendants (Windows: taskkill /T)."""
    if not pid:
        return
    if sys.platform == "win32":
        with contextlib.suppress(Exception):
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=_CREATE_NO_WINDOW,
                timeout=10,
            )
    else:  # pragma: no cover - Windows-only app
        with contextlib.suppress(Exception):
            os.kill(pid, 9)


def _free_port() -> int:
    """Pick a currently-free localhost TCP port for the debugging endpoint."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class CDPClient:
    """Minimal async CDP client with request/response correlation + events."""

    def __init__(self, ws_url: str) -> None:
        self._ws_url = ws_url
        self._ws: Optional[websockets.WebSocketClientProtocol] = None
        self._id = 0
        self._pending: Dict[int, asyncio.Future] = {}
        self._handlers: Dict[str, list] = {}
        self._recv_task: Optional[asyncio.Task] = None
        self._closed = False

    async def connect(self) -> None:
        # max_size None: screencast frames can be large base64 blobs.
        self._ws = await websockets.connect(
            self._ws_url, max_size=None, ping_interval=None
        )
        self._recv_task = asyncio.create_task(self._recv_loop())

    def on(self, method: str, callback: Callable) -> None:
        """Register an event handler. Callback receives (params, session_id)."""
        self._handlers.setdefault(method, []).append(callback)

    async def send(self, method: str, params: Optional[dict] = None,
                   session_id: Optional[str] = None,
                   timeout: float = 20.0) -> dict:
        """Send a CDP command and await its result.

        A timeout guards against a command that never gets a response (which
        would otherwise hang startup forever).
        """
        if self._ws is None or self._closed:
            raise RuntimeError("CDP connection is not open.")
        self._id += 1
        msg_id = self._id
        message = {"id": msg_id, "method": method, "params": params or {}}
        if session_id:
            message["sessionId"] = session_id
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[msg_id] = fut
        await self._ws.send(json.dumps(message))
        try:
            return await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError as exc:
            self._pending.pop(msg_id, None)
            raise RuntimeError(
                f"CDP command {method!r} timed out after {timeout}s."
            ) from exc

    async def _recv_loop(self) -> None:
        try:
            assert self._ws is not None
            async for raw in self._ws:
                msg = json.loads(raw)
                if "id" in msg:
                    fut = self._pending.pop(msg["id"], None)
                    if fut and not fut.done():
                        if "error" in msg:
                            fut.set_exception(
                                RuntimeError(
                                    f"CDP error: {msg['error'].get('message')}"
                                )
                            )
                        else:
                            fut.set_result(msg.get("result", {}))
                else:
                    method = msg.get("method")
                    for cb in self._handlers.get(method, []):
                        try:
                            cb(msg.get("params", {}), msg.get("sessionId"))
                        except Exception:  # noqa: BLE001 - never kill the loop
                            pass
        except (websockets.ConnectionClosed, asyncio.CancelledError):
            pass
        finally:
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(RuntimeError("CDP connection closed."))
            self._pending.clear()

    async def close(self) -> None:
        self._closed = True
        if self._recv_task:
            self._recv_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._recv_task
        if self._ws:
            with contextlib.suppress(Exception):
                await self._ws.close()


class BrowserManager:
    """Owns the Chromium subprocess, the CDP session, and the screencast."""

    def __init__(self, chrome_path: Path) -> None:
        self.chrome_path = Path(chrome_path)
        self._proc: Optional[subprocess.Popen] = None
        self._pid: Optional[int] = None
        self._job = None  # Windows Job Object handle (kill-on-close)
        self._profile_dir: Optional[str] = None
        self._port: Optional[int] = None
        self._cdp: Optional[CDPClient] = None
        self._session_id: Optional[str] = None  # CDP page session id

        # Latest screencast frame state. The server's per-viewer sender loop
        # polls ``frame_seq`` and forwards ``latest_frame`` at the fps cap.
        self.latest_frame: Optional[str] = None  # base64 jpeg
        self.frame_seq: int = 0
        self.viewport_width = VIEWPORT_WIDTH
        self.viewport_height = VIEWPORT_HEIGHT
        self._started = False

    # -- lifecycle ---------------------------------------------------------
    async def start(self) -> None:
        """Launch Chromium, connect CDP, attach a page, begin screencasting."""
        self._port = _free_port()
        self._profile_dir = tempfile.mkdtemp(prefix="webcast-profile-")

        args = [
            str(self.chrome_path),
            "--headless=new",
            f"--remote-debugging-port={self._port}",
            f"--user-data-dir={self._profile_dir}",
            "--disable-gpu",
            "--hide-scrollbars",
            f"--window-size={VIEWPORT_WIDTH},{VIEWPORT_HEIGHT}",
            # Park any window Chrome might still create far off-screen so it can
            # never be visible (new-headless occasionally pops a stray window on
            # some Windows GPU/driver setups).
            "--window-position=-32000,-32000",
            "--no-startup-window",
            "--no-first-run",
            "--no-default-browser-check",
            "--remote-debugging-address=127.0.0.1",
            "--disable-features=Translate",
            # Let media play (with sound) without a prior user gesture, so the
            # host actually produces audio the WASAPI loopback can capture.
            "--autoplay-policy=no-user-gesture-required",
        ]
        # CREATE_NO_WINDOW suppresses a console; CREATE_NEW_PROCESS_GROUP keeps
        # the child detached. We do NOT pass an initial URL on the command line
        # (combined with --no-startup-window) so Chrome opens no startup window;
        # the working page is created entirely via CDP (Target.createTarget).
        self._proc = subprocess.Popen(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=_CREATE_NO_WINDOW,
        )
        self._pid = self._proc.pid
        # Tie the whole Chromium tree to this process so it can never be
        # orphaned: if WebCast exits/crashes, Windows kills the job's processes.
        self._job = _assign_kill_on_close_job(self._proc)

        ws_url = await self._poll_browser_ws()
        self._cdp = CDPClient(ws_url)
        await self._cdp.connect()

        # Create a fresh page target and attach in flatten mode.
        created = await self._cdp.send(
            "Target.createTarget", {"url": "about:blank"}
        )
        target_id = created["targetId"]
        attached = await self._cdp.send(
            "Target.attachToTarget", {"targetId": target_id, "flatten": True}
        )
        self._session_id = attached["sessionId"]

        # Page setup on the page session.
        await self._cdp.send("Page.enable", session_id=self._session_id)
        await self._cdp.send(
            "Emulation.setDeviceMetricsOverride",
            {
                "width": VIEWPORT_WIDTH,
                "height": VIEWPORT_HEIGHT,
                "deviceScaleFactor": 1,
                "mobile": False,
            },
            session_id=self._session_id,
        )

        # Forward screencast frames.
        self._cdp.on("Page.screencastFrame", self._on_screencast_frame)
        await self._cdp.send(
            "Page.startScreencast",
            {
                "format": "jpeg",
                "quality": SCREENCAST_QUALITY,
                "maxWidth": VIEWPORT_WIDTH,
                "maxHeight": VIEWPORT_HEIGHT,
                "everyNthFrame": 1,
            },
            session_id=self._session_id,
        )
        self._started = True

    async def _poll_browser_ws(self, timeout: float = 30.0) -> str:
        """Poll /json/version until the browser-level ws URL is available."""
        deadline = time.time() + timeout
        url = f"http://127.0.0.1:{self._port}/json/version"
        last_err: Optional[Exception] = None
        while time.time() < deadline:
            if self._proc and self._proc.poll() is not None:
                raise RuntimeError(
                    "Chromium exited during startup "
                    f"(code {self._proc.returncode})."
                )
            try:
                data = await asyncio.to_thread(self._http_get_json, url)
                ws = data.get("webSocketDebuggerUrl")
                if ws:
                    return ws
            except Exception as exc:  # noqa: BLE001
                last_err = exc
            await asyncio.sleep(0.25)
        raise RuntimeError(
            f"Timed out waiting for Chromium DevTools endpoint: {last_err}"
        )

    @staticmethod
    def _http_get_json(url: str) -> dict:
        with urllib.request.urlopen(url, timeout=2) as resp:  # noqa: S310 - localhost
            return json.loads(resp.read().decode("utf-8"))

    def _on_screencast_frame(self, params: dict, _session_id) -> None:
        """Handle a screencast frame: store it and ack using the FRAME's id."""
        self.latest_frame = params.get("data")
        self.frame_seq += 1
        meta = params.get("metadata") or {}
        # Update viewport size if the page reports a different device size.
        dw = meta.get("deviceWidth")
        dh = meta.get("deviceHeight")
        if dw:
            self.viewport_width = int(dw)
        if dh:
            self.viewport_height = int(dh)
        frame_session = params.get("sessionId")
        if self._cdp and frame_session is not None:
            asyncio.create_task(
                self._ack_frame(frame_session)
            )

    async def _ack_frame(self, frame_session_id: int) -> None:
        assert self._cdp is not None
        with contextlib.suppress(Exception):
            await self._cdp.send(
                "Page.screencastFrameAck",
                {"sessionId": frame_session_id},
                session_id=self._session_id,
            )

    # -- navigation --------------------------------------------------------
    async def navigate(self, url: str) -> None:
        if not self._cdp:
            raise RuntimeError("Browser not started.")
        await self._cdp.send(
            "Page.navigate", {"url": url}, session_id=self._session_id
        )

    # -- input forwarding --------------------------------------------------
    def _scale(self, x: float, y: float, cw: float, ch: float):
        """Scale viewer-canvas coordinates to the emulated viewport."""
        if not cw or not ch:
            return x, y
        sx = x * (self.viewport_width / cw)
        sy = y * (self.viewport_height / ch)
        return sx, sy

    async def mouse_event(self, action: str, x: float, y: float,
                          cw: float, ch: float, button: str = "none",
                          click_count: int = 0, buttons: int = 0) -> None:
        sx, sy = self._scale(x, y, cw, ch)
        type_map = {
            "move": "mouseMoved",
            "down": "mousePressed",
            "up": "mouseReleased",
        }
        await self._cdp.send(
            "Input.dispatchMouseEvent",
            {
                "type": type_map.get(action, "mouseMoved"),
                "x": sx,
                "y": sy,
                "button": button,
                "buttons": buttons,
                "clickCount": click_count,
            },
            session_id=self._session_id,
        )

    async def wheel_event(self, x: float, y: float, cw: float, ch: float,
                          delta_x: float, delta_y: float) -> None:
        sx, sy = self._scale(x, y, cw, ch)
        await self._cdp.send(
            "Input.dispatchMouseEvent",
            {
                "type": "mouseWheel",
                "x": sx,
                "y": sy,
                "deltaX": delta_x,
                "deltaY": delta_y,
            },
            session_id=self._session_id,
        )

    async def key_event(self, action: str, key: str = "", code: str = "",
                        key_code: int = 0, text: str = "",
                        modifiers: int = 0) -> None:
        ev_type = "keyDown" if action == "down" else "keyUp"
        params = {
            "type": ev_type,
            "key": key,
            "code": code,
            "windowsVirtualKeyCode": key_code,
            "nativeVirtualKeyCode": key_code,
            "modifiers": modifiers,
        }
        # Include text only on keyDown for printable characters so that
        # Chromium generates the corresponding input.
        if ev_type == "keyDown" and text:
            params["text"] = text
            params["unmodifiedText"] = text
        await self._cdp.send(
            "Input.dispatchKeyEvent", params, session_id=self._session_id
        )

    async def insert_text(self, text: str) -> None:
        """Insert composed/pasted text directly (IME-friendly)."""
        await self._cdp.send(
            "Input.insertText", {"text": text}, session_id=self._session_id
        )

    # -- teardown ----------------------------------------------------------
    async def stop(self) -> None:
        """Graceful teardown: stop screencast, close target, kill tree, clean up.

        Chromium spawns child processes (renderer/GPU/utility); terminating just
        the parent can orphan them. We therefore force-kill the whole process
        tree, then close the Job Object as a final guarantee.
        """
        if self._cdp and self._session_id:
            with contextlib.suppress(Exception):
                await self._cdp.send(
                    "Page.stopScreencast", session_id=self._session_id
                )
        if self._cdp:
            with contextlib.suppress(Exception):
                await self._cdp.close()

        # Ask the parent to exit gracefully first...
        if self._proc and self._proc.poll() is None:
            with contextlib.suppress(Exception):
                self._proc.terminate()
            try:
                await asyncio.to_thread(self._proc.wait, 3)
            except Exception:  # noqa: BLE001
                pass

        # ...then force-kill the entire Chromium tree (parent + all children).
        if self._pid:
            await asyncio.to_thread(_kill_process_tree, self._pid)

        # Closing the job handle kills anything still left in the job.
        if self._job is not None:
            with contextlib.suppress(Exception):
                import ctypes

                ctypes.windll.kernel32.CloseHandle(self._job)
            self._job = None

        if self._profile_dir:
            await asyncio.to_thread(
                shutil.rmtree, self._profile_dir, True
            )
        self._started = False
