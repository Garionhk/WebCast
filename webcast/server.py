"""FastAPI application: auth, navigation, and the single-viewer WS stream.

Bound to 127.0.0.1; the tunnel exposes it publicly, so it is treated as
hostile-internet-facing. Exactly one viewer may stream at a time.
"""

from __future__ import annotations

import asyncio
import contextlib
from typing import Optional

from fastapi import FastAPI, Form, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import i18n, resources
from .audio import AudioCapture
from .auth import COOKIE_NAME, SESSION_MAX_AGE_SECS, Authenticator
from .browser import BrowserManager
from .config import Config
from .ssrf import SSRFError, validate_url

LANG_COOKIE = "webcast_lang"
LANG_MAX_AGE = 365 * 24 * 60 * 60


class AppContext:
    """Shared runtime objects handed to the FastAPI app via app.state."""

    def __init__(self, config: Config, auth: Authenticator,
                 browser: BrowserManager,
                 audio: Optional[AudioCapture] = None) -> None:
        self.config = config
        self.auth = auth
        self.browser = browser
        # Optional system-audio source for the opt-in Audio+Video mode. When
        # None or unavailable, the viewer's sound toggle is never offered.
        self.audio = audio
        # Single-viewer lock: the currently connected viewer socket (or None).
        self.active_viewer: Optional[WebSocket] = None
        self._viewer_lock = asyncio.Lock()


def _reboot_host() -> None:
    """Reboot the host machine after a short grace delay (Windows)."""
    import subprocess
    import sys

    if sys.platform == "win32":
        creation = 0x08000000  # CREATE_NO_WINDOW
        # /r reboot, /t 5 five-second delay, /f force-close apps.
        subprocess.Popen(
            ["shutdown", "/r", "/t", "5", "/f",
             "/c", "WebCast: remote reboot requested."],
            creationflags=creation,
        )
    else:  # pragma: no cover - Windows-only app
        subprocess.Popen(["shutdown", "-r", "+1"])


def _client_ip(request: Request) -> str:
    if request.client:
        return request.client.host
    return "unknown"


def _ws_client_ip(ws: WebSocket) -> str:
    if ws.client:
        return ws.client.host
    return "unknown"


def _render_template(name: str, lang: str, **subs: str) -> str:
    """Read a bundled template and apply localized ``{{ key }}`` substitutions.

    The full i18n string table for ``lang`` is merged in first, then any
    explicit ``subs`` (e.g. an error message) override on top.
    """
    path = resources.resource_path("webcast", "templates", name)
    if not path.exists():
        path = resources.package_path("templates", name)
    html = path.read_text(encoding="utf-8")

    lang = i18n.normalize(lang)
    other = "zh-Hant" if lang == "en" else "en"
    values = dict(i18n.strings(lang))
    values["html_lang"] = lang
    values["other_lang"] = other
    values.update(subs)

    for key, value in values.items():
        html = html.replace("{{ " + key + " }}", str(value))
    return html


def _resolve_lang(cookies: dict, config: Config) -> str:
    """Pick the UI language: per-viewer cookie first, else the configured default."""
    return i18n.normalize(cookies.get(LANG_COOKIE) or config.language)


def create_app(ctx: AppContext) -> FastAPI:
    app = FastAPI(title="WebCast", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.ctx = ctx

    # Bundled static assets (self-contained; no external CDNs).
    static_dir = resources.resource_path("webcast", "static")
    if not static_dir.exists():
        static_dir = resources.package_path("static")
    if static_dir.exists():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    def authed(request: Request) -> bool:
        return ctx.auth.validate_cookie(request.cookies.get(COOKIE_NAME))

    def lang_of(request: Request) -> str:
        return _resolve_lang(request.cookies, ctx.config)

    # -- pages -------------------------------------------------------------
    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request):
        if not authed(request):
            return RedirectResponse("/login", status_code=302)
        audio_ok = bool(ctx.audio and ctx.audio.available)
        return HTMLResponse(
            _render_template(
                "viewer.html", lang_of(request),
                audio_available="1" if audio_ok else "0",
                allow_reboot="1" if ctx.config.allow_remote_reboot else "0",
            )
        )

    @app.get("/login", response_class=HTMLResponse)
    async def login_page(request: Request):
        if authed(request):
            return RedirectResponse("/", status_code=302)
        return HTMLResponse(
            _render_template("login.html", lang_of(request), error="")
        )

    @app.get("/setlang")
    async def set_language(request: Request, code: str = "en", next: str = "/"):
        # Persist the viewer's language choice in a cookie and bounce back.
        lang = i18n.normalize(code)
        # Only allow local relative redirects to avoid open-redirects.
        target = next if next.startswith("/") and not next.startswith("//") else "/"
        resp = RedirectResponse(target, status_code=302)
        resp.set_cookie(
            LANG_COOKIE, lang, max_age=LANG_MAX_AGE, httponly=False,
            samesite="lax",
        )
        return resp

    @app.post("/login", response_class=HTMLResponse)
    async def login_submit(request: Request, password: str = Form(...)):
        lang = lang_of(request)
        ip = _client_ip(request)
        remaining = ctx.auth.is_locked(ip)
        if remaining is not None:
            return HTMLResponse(
                _render_template(
                    "login.html", lang,
                    error=i18n.t(lang, "err_retry_in", n=remaining),
                ),
                status_code=429,
            )

        if ctx.auth.verify_password(password):
            ctx.auth.record_success(ip)
            resp = RedirectResponse("/", status_code=302)
            resp.set_cookie(
                COOKIE_NAME,
                ctx.auth.issue_cookie(),
                max_age=SESSION_MAX_AGE_SECS,
                httponly=True,
                samesite="lax",
            )
            return resp

        cooldown = ctx.auth.record_failure(ip)
        if cooldown is not None:
            msg = i18n.t(lang, "err_locked", n=cooldown)
            status = 429
        else:
            msg = i18n.t(lang, "err_incorrect_password")
            status = 401
        return HTMLResponse(
            _render_template("login.html", lang, error=msg), status_code=status
        )

    @app.post("/logout")
    async def logout():
        resp = RedirectResponse("/login", status_code=302)
        resp.delete_cookie(COOKIE_NAME)
        return resp

    @app.post("/reboot")
    async def reboot(request: Request):
        if not authed(request):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        if not ctx.config.allow_remote_reboot:
            return JSONResponse({"error": "reboot disabled"}, status_code=403)
        try:
            _reboot_host()
        except Exception as exc:  # noqa: BLE001
            return JSONResponse(
                {"error": f"Reboot failed: {exc}"}, status_code=500
            )
        return JSONResponse({"ok": True})

    # -- navigation --------------------------------------------------------
    @app.post("/navigate")
    async def navigate(request: Request):
        if not authed(request):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        body = await request.json()
        raw = body.get("url", "")
        try:
            url = validate_url(raw, allow_internal=ctx.config.allow_internal)
        except SSRFError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        try:
            await ctx.browser.navigate(url)
        except Exception as exc:  # noqa: BLE001
            return JSONResponse(
                {"error": f"Navigation failed: {exc}"}, status_code=502
            )
        return JSONResponse({"ok": True, "url": url})

    # -- stream ------------------------------------------------------------
    @app.websocket("/stream")
    async def stream(ws: WebSocket):
        # Authenticate via the signed session cookie.
        if not ctx.auth.validate_cookie(ws.cookies.get(COOKIE_NAME)):
            await ws.close(code=4401)
            return

        await ws.accept()
        lang = _resolve_lang(ws.cookies, ctx.config)

        # Enforce the single-viewer policy.
        async with ctx._viewer_lock:
            if ctx.active_viewer is not None:
                policy = ctx.config.viewer_policy
                if policy == "takeover":
                    old = ctx.active_viewer
                    old_lang = getattr(old, "_webcast_lang", lang)
                    with contextlib.suppress(Exception):
                        await old.send_json(
                            {"type": "kicked",
                             "message": i18n.t(old_lang, "ws_kicked")}
                        )
                    with contextlib.suppress(Exception):
                        await old.close(code=4000)
                    ctx.active_viewer = ws
                else:  # reject
                    with contextlib.suppress(Exception):
                        await ws.send_json(
                            {"type": "busy",
                             "message": i18n.t(lang, "ws_busy")}
                        )
                    await ws.close(code=4001)
                    return
            else:
                ctx.active_viewer = ws
            ws._webcast_lang = lang  # remember for takeover messaging

        # Tell the client the emulated viewport size.
        with contextlib.suppress(Exception):
            await ws.send_json(
                {
                    "type": "hello",
                    "w": ctx.browser.viewport_width,
                    "h": ctx.browser.viewport_height,
                }
            )

        send_task = asyncio.create_task(_frame_sender(ws, ctx))
        try:
            await _input_receiver(ws, ctx)
        except WebSocketDisconnect:
            pass
        except Exception:  # noqa: BLE001
            pass
        finally:
            send_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await send_task
            async with ctx._viewer_lock:
                if ctx.active_viewer is ws:
                    ctx.active_viewer = None
            with contextlib.suppress(Exception):
                await ws.close()

    # -- audio (opt-in) ----------------------------------------------------
    @app.websocket("/audio")
    async def audio_stream(ws: WebSocket):
        """Stream host system audio (WASAPI loopback) as raw PCM to the viewer.

        Independent of the single-viewer video lock: it is a secondary channel
        the same authenticated viewer opens when they enable sound. Capture is
        started lazily by the first subscriber and stopped when the last leaves.
        """
        if not ctx.auth.validate_cookie(ws.cookies.get(COOKIE_NAME)):
            await ws.close(code=4401)
            return
        if not (ctx.audio and ctx.audio.available):
            await ws.close(code=4404)  # audio not available on this host
            return

        await ws.accept()
        loop = asyncio.get_running_loop()
        queue = ctx.audio.subscribe(loop)
        try:
            # Tell the client the PCM format before any samples arrive.
            await ws.send_json(ctx.audio.format)
            while True:
                chunk = await queue.get()
                await ws.send_bytes(chunk)
        except WebSocketDisconnect:
            pass
        except Exception:  # noqa: BLE001 - viewer gone / send failed
            pass
        finally:
            ctx.audio.unsubscribe(queue)
            with contextlib.suppress(Exception):
                await ws.close()

    return app


async def _frame_sender(ws: WebSocket, ctx: AppContext) -> None:
    """Push the latest screencast frame to the viewer at the fps cap.

    Screencast frames only arrive on visual change; we additionally cap the
    rate by sending at most one frame per ``1/fps_cap`` interval and dropping
    intermediate frames (we always send only the most recent one).
    """
    fps = max(1, min(15, ctx.config.fps_cap))
    interval = 1.0 / fps
    last_seq = -1
    browser = ctx.browser
    while True:
        if browser.frame_seq != last_seq and browser.latest_frame is not None:
            last_seq = browser.frame_seq
            try:
                await ws.send_json(
                    {
                        "type": "frame",
                        "data": browser.latest_frame,
                        "w": browser.viewport_width,
                        "h": browser.viewport_height,
                    }
                )
            except Exception:  # noqa: BLE001 - viewer gone
                return
        await asyncio.sleep(interval)


async def _input_receiver(ws: WebSocket, ctx: AppContext) -> None:
    """Receive input events from the viewer and forward them to the browser."""
    browser = ctx.browser
    while True:
        msg = await ws.receive_json()
        mtype = msg.get("type")
        try:
            if mtype == "mouse":
                await browser.mouse_event(
                    action=msg.get("action", "move"),
                    x=float(msg.get("x", 0)),
                    y=float(msg.get("y", 0)),
                    cw=float(msg.get("cw", 0)),
                    ch=float(msg.get("ch", 0)),
                    button=msg.get("button", "none"),
                    click_count=int(msg.get("clickCount", 0)),
                    buttons=int(msg.get("buttons", 0)),
                )
            elif mtype == "wheel":
                await browser.wheel_event(
                    x=float(msg.get("x", 0)),
                    y=float(msg.get("y", 0)),
                    cw=float(msg.get("cw", 0)),
                    ch=float(msg.get("ch", 0)),
                    delta_x=float(msg.get("deltaX", 0)),
                    delta_y=float(msg.get("deltaY", 0)),
                )
            elif mtype == "key":
                await browser.key_event(
                    action=msg.get("action", "down"),
                    key=msg.get("key", ""),
                    code=msg.get("code", ""),
                    key_code=int(msg.get("keyCode", 0)),
                    text=msg.get("text", ""),
                    modifiers=int(msg.get("modifiers", 0)),
                )
            elif mtype == "text":
                await browser.insert_text(msg.get("text", ""))
            elif mtype == "navigate":
                raw = msg.get("url", "")
                try:
                    url = validate_url(
                        raw, allow_internal=ctx.config.allow_internal
                    )
                    await browser.navigate(url)
                except SSRFError as exc:
                    await ws.send_json({"type": "error", "message": str(exc)})
            elif mtype == "resize":
                # Viewport is fixed; the canvas scales client-side. Ignored.
                pass
        except Exception as exc:  # noqa: BLE001 - never kill the receive loop
            with contextlib.suppress(Exception):
                await ws.send_json({"type": "error", "message": str(exc)})
