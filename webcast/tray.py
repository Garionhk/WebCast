"""System-tray operator UI (pystray + Pillow), with tkinter dialogs.

The tray owns the foreground loop. It performs the first-run password prompt,
starts the backend and tunnel, and exposes operator actions: copy the public
URL, show it as a QR code, change the password, start/stop the tunnel, and quit
with a graceful teardown.
"""

from __future__ import annotations

import os
import tempfile
import threading
from typing import Callable, Optional

import pystray
from PIL import Image, ImageDraw

from . import autostart, i18n, resources
from .ntfy import suggest_topic

Logger = Callable[[str], None]


# ---------------------------------------------------------------------------
# tkinter helpers — each runs in its own short-lived root to avoid clashing
# with pystray's message loop.
# ---------------------------------------------------------------------------
def _ask_string(
    title: str, prompt: str, *, secret: bool = True, initial: str = ""
) -> Optional[str]:
    """Modal single-line input dialog. Returns the text, or ``None`` if cancelled.

    A hand-built ``Tk`` window is used instead of ``tkinter.simpledialog`` because
    the latter — created as a child of a *withdrawn*, ``-topmost`` root — often
    fails to receive keyboard focus on Windows, leaving the entry field unable to
    accept typed input. Here the window is shown and we explicitly force focus
    onto the entry so typing always works.
    """
    import tkinter as tk

    result: dict = {"value": None}
    # Reset any stale default root left over from a previous (destroyed) dialog.
    # tkinter does not clear ``_default_root`` when the root it points at is
    # destroyed, and a ``StringVar`` bound to that dead interpreter silently
    # ignores typed input — so we avoid ``StringVar`` entirely and read the
    # entry widget directly instead.
    tk._default_root = None
    root = tk.Tk()
    root.title(title)
    root.configure(bg="#0d1117")
    root.resizable(False, False)

    tk.Label(
        root, text=prompt, bg="#0d1117", fg="#e6edf3",
        font=("Segoe UI", 10), justify="left", wraplength=360,
    ).pack(padx=24, pady=(20, 8), anchor="w")

    entry = tk.Entry(
        root, width=40, font=("Consolas", 12),
        show="*" if secret else "", bg="#0d1117", fg="#e6edf3",
        insertbackground="#e6edf3", relief="flat",
        highlightthickness=1, highlightbackground="#30363d",
        highlightcolor="#58a6ff",
    )
    if initial:
        entry.insert(0, initial)
    entry.pack(padx=24, pady=4, ipady=6, fill="x")

    def _ok(_evt=None) -> None:
        result["value"] = entry.get()
        root.destroy()

    def _cancel(_evt=None) -> None:
        result["value"] = None
        root.destroy()

    entry.bind("<Return>", _ok)
    root.bind("<Escape>", _cancel)
    root.protocol("WM_DELETE_WINDOW", _cancel)

    btns = tk.Frame(root, bg="#0d1117")
    btns.pack(pady=(10, 20))
    tk.Button(btns, text="OK", command=_ok, width=12).pack(side="left", padx=6)
    tk.Button(btns, text="Cancel", command=_cancel, width=12).pack(
        side="left", padx=6
    )

    # Center on screen.
    root.update_idletasks()
    w, h = root.winfo_width(), root.winfo_height()
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    root.geometry(f"+{(sw - w) // 2}+{(sh - h) // 3}")

    # Force this window (and the entry within it) to the foreground and grab
    # keyboard focus so the operator can type immediately.
    root.attributes("-topmost", True)
    root.lift()
    root.focus_force()
    entry.focus_set()
    entry.icursor("end")
    entry.selection_range(0, "end")
    try:
        root.grab_set()
    except tk.TclError:
        pass

    root.mainloop()
    return result["value"]


def _choose_from_list(
    title: str, prompt: str, options: list[str]
) -> Optional[str]:
    """Modal list picker. Returns the chosen string, or ``None`` if cancelled."""
    import tkinter as tk

    result: dict = {"value": None}
    root = tk.Tk()
    root.title(title)
    root.configure(bg="#0d1117")
    root.resizable(False, False)

    tk.Label(
        root, text=prompt, bg="#0d1117", fg="#e6edf3",
        font=("Segoe UI", 10), justify="left", wraplength=360,
    ).pack(padx=24, pady=(20, 8), anchor="w")

    listbox = tk.Listbox(
        root, height=min(8, max(3, len(options))), width=44,
        font=("Consolas", 11), bg="#0d1117", fg="#e6edf3",
        selectbackground="#1f6feb", relief="flat",
        highlightthickness=1, highlightbackground="#30363d",
        activestyle="none", exportselection=False,
    )
    for opt in options:
        listbox.insert("end", opt)
    if options:
        listbox.selection_set(0)
    listbox.pack(padx=24, pady=4, fill="x")

    def _ok(_evt=None) -> None:
        sel = listbox.curselection()
        if sel:
            result["value"] = options[sel[0]]
        root.destroy()

    def _cancel(_evt=None) -> None:
        result["value"] = None
        root.destroy()

    listbox.bind("<Double-Button-1>", _ok)
    listbox.bind("<Return>", _ok)
    root.bind("<Escape>", _cancel)
    root.protocol("WM_DELETE_WINDOW", _cancel)

    btns = tk.Frame(root, bg="#0d1117")
    btns.pack(pady=(10, 20))
    tk.Button(btns, text="OK", command=_ok, width=12).pack(side="left", padx=6)
    tk.Button(btns, text="Cancel", command=_cancel, width=12).pack(
        side="left", padx=6
    )

    root.update_idletasks()
    w, h = root.winfo_width(), root.winfo_height()
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    root.geometry(f"+{(sw - w) // 2}+{(sh - h) // 3}")
    root.attributes("-topmost", True)
    root.lift()
    root.focus_force()
    listbox.focus_set()
    try:
        root.grab_set()
    except tk.TclError:
        pass
    root.mainloop()
    return result["value"]


def _show_info(title: str, message: str) -> None:
    import tkinter as tk
    from tkinter import messagebox

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        messagebox.showinfo(title, message, parent=root)
    finally:
        root.destroy()


def _show_error(title: str, message: str) -> None:
    import tkinter as tk
    from tkinter import messagebox

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        messagebox.showerror(title, message, parent=root)
    finally:
        root.destroy()


def _copy_to_clipboard(text: str) -> None:
    import tkinter as tk

    root = tk.Tk()
    root.withdraw()
    try:
        root.clipboard_clear()
        root.clipboard_append(text)
        root.update()  # keep clipboard contents after destroy
    finally:
        root.destroy()


def _show_connection_window(url: str, lang: str = "en") -> None:
    """Pop up a window with the public URL (selectable) + a QR code.

    The URL is auto-copied to the clipboard so the operator can paste it onto
    the remote computer immediately. Falls back to a plain info box if the
    richer window cannot be built.
    """
    import tkinter as tk

    def L(key, **fmt):
        return i18n.t(lang, key, **fmt)

    try:
        root = tk.Tk()
        root.title(L("dlg_share_title"))
        root.configure(bg="#0d1117")
        root.resizable(False, False)
        root.attributes("-topmost", True)

        tk.Label(
            root,
            text=L("dlg_open_on_remote"),
            bg="#0d1117", fg="#e6edf3", font=("Segoe UI", 10),
        ).pack(padx=24, pady=(20, 8))

        entry = tk.Entry(
            root, width=46, font=("Consolas", 11), justify="center",
            readonlybackground="#161b22", fg="#58a6ff", relief="flat",
            highlightthickness=1, highlightbackground="#30363d",
        )
        entry.insert(0, url)
        entry.configure(state="readonly")
        entry.pack(padx=24, pady=4, ipady=6)

        # Auto-copy to clipboard.
        copied = False
        try:
            root.clipboard_clear()
            root.clipboard_append(url)
            root.update()
            copied = True
        except Exception:  # noqa: BLE001
            pass

        # Embed a QR code if Pillow's ImageTk + qrcode are available.
        photo = None
        try:
            import qrcode
            from PIL import ImageTk

            qr_img = qrcode.make(url).resize((220, 220))
            photo = ImageTk.PhotoImage(qr_img)
            qr_label = tk.Label(root, image=photo, bg="#0d1117")
            qr_label.image = photo  # keep a reference so it isn't GC'd
            qr_label.pack(padx=24, pady=12)
        except Exception:  # noqa: BLE001
            tk.Label(
                root, text=L("dlg_qr_unavailable"),
                bg="#0d1117", fg="#8b949e", font=("Segoe UI", 8),
            ).pack(pady=6)

        status = tk.Label(
            root,
            text=L("dlg_copied") if copied else "",
            bg="#0d1117", fg="#8b949e", font=("Segoe UI", 8),
        )
        status.pack()

        def do_copy() -> None:
            try:
                root.clipboard_clear()
                root.clipboard_append(url)
                root.update()
                status.configure(text=L("dlg_copied"))
            except Exception:  # noqa: BLE001
                pass

        btns = tk.Frame(root, bg="#0d1117")
        btns.pack(pady=(8, 20))
        tk.Button(btns, text=L("dlg_copy_url"), command=do_copy, width=14).pack(
            side="left", padx=6
        )
        tk.Button(btns, text=L("dlg_close"), command=root.destroy, width=14).pack(
            side="left", padx=6
        )

        # Center on screen.
        root.update_idletasks()
        w, h = root.winfo_width(), root.winfo_height()
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        root.geometry(f"+{(sw - w) // 2}+{(sh - h) // 3}")
        root.mainloop()
    except Exception:  # noqa: BLE001 - never let the UI crash startup
        _show_info("WebCast", L("dlg_public_url", url=url))


def _prompt_set_password(controller, *, change: bool) -> bool:
    """Prompt for and persist a password. Returns True on success."""
    lang = controller.config.language
    title = i18n.t(lang, "dlg_change_password_title" if change
                   else "dlg_set_password_title")
    while True:
        pw1 = _ask_string(title, i18n.t(lang, "dlg_enter_password"))
        if pw1 is None:
            return False  # cancelled
        pw2 = _ask_string(title, i18n.t(lang, "dlg_confirm_password"))
        if pw2 is None:
            return False
        if pw1 != pw2:
            _show_error("WebCast", i18n.t(lang, "dlg_password_mismatch"))
            continue
        try:
            controller.set_password(pw1)
        except ValueError as exc:
            _show_error("WebCast", str(exc))
            continue
        _show_info("WebCast", i18n.t(controller.config.language, "dlg_password_saved"))
        return True


# ---------------------------------------------------------------------------
# Icon
# ---------------------------------------------------------------------------
def _load_icon() -> Image.Image:
    for path in (
        resources.resource_path("webcast", "assets", "icon.png"),
        resources.package_path("assets", "icon.png"),
    ):
        if path.exists():
            try:
                return Image.open(path).convert("RGBA")
            except Exception:  # noqa: BLE001
                pass
    # Fallback: draw a simple broadcast-dot icon.
    img = Image.new("RGBA", (64, 64), (13, 17, 23, 255))
    d = ImageDraw.Draw(img)
    d.ellipse((22, 22, 42, 42), fill=(46, 160, 67, 255))
    d.arc((10, 10, 54, 54), start=300, end=60, fill=(88, 166, 255, 255), width=4)
    d.arc((2, 2, 62, 62), start=300, end=60, fill=(88, 166, 255, 255), width=4)
    return img


# ---------------------------------------------------------------------------
# Tray runner
# ---------------------------------------------------------------------------
def run_tray(controller, log: Optional[Logger] = None) -> None:
    log = log or (lambda _m: None)

    # Localization helper bound to the operator's configured language.
    def T(key, **fmt):
        return i18n.t(controller.config.language, key, **fmt)

    def cur_lang() -> str:
        return controller.config.language

    # 1. First-run password prompt (before anything is exposed).
    if not controller.has_password():
        ok = _prompt_set_password(controller, change=False)
        if not ok:
            _show_error("WebCast", T("dlg_password_required"))
            return

    # 2. Start the backend (browser + server).
    try:
        controller.start_backend()
    except Exception as exc:  # noqa: BLE001
        _show_error("WebCast", T("dlg_backend_failed", err=exc))
        controller.shutdown()
        return

    # 3. Start the tunnel (best-effort; operator can retry from the menu).
    try:
        controller.start_tunnel()
    except Exception as exc:  # noqa: BLE001
        log(f"Tunnel failed to start: {exc}")
        _show_error("WebCast", T("dlg_tunnel_start_failed", err=exc))
    else:
        # Show the link (+ QR) immediately so it can be used on another machine.
        if controller.public_url:
            _show_connection_window(controller.public_url, cur_lang())

    icon = pystray.Icon("WebCast", _load_icon(), "WebCast")

    # -- menu actions ------------------------------------------------------
    def _run_in_thread(fn) -> None:
        threading.Thread(target=fn, daemon=True).start()

    def _require_url():
        url = controller.public_url
        if not url:
            _show_error("WebCast", T("dlg_no_url"))
            return None
        return url

    def action_copy_url(_icon=None, _item=None) -> None:
        url = _require_url()
        if not url:
            return
        _copy_to_clipboard(url)
        _show_info("WebCast", T("dlg_copied_to", url=url))

    def action_show_url(_icon=None, _item=None) -> None:
        url = _require_url()
        if not url:
            return
        lang = cur_lang()
        # Run in its own thread so the tray menu loop isn't blocked.
        _run_in_thread(lambda: _show_connection_window(url, lang))

    def action_show_qr(_icon=None, _item=None) -> None:
        url = _require_url()
        if not url:
            return
        try:
            import qrcode

            qr_img = qrcode.make(url)
            tmp = os.path.join(tempfile.gettempdir(), "webcast_qr.png")
            qr_img.save(tmp)
            os.startfile(tmp)  # noqa: S606 - open default image viewer
        except Exception as exc:  # noqa: BLE001
            _show_error("WebCast", T("dlg_qr_failed", err=exc))

    def action_change_password(_icon=None, _item=None) -> None:
        _prompt_set_password(controller, change=True)

    def action_start_tunnel(_icon=None, _item=None) -> None:
        def _do() -> None:
            try:
                controller.start_tunnel()
                icon.update_menu()
                if controller.public_url:
                    _show_connection_window(controller.public_url, cur_lang())
            except Exception as exc:  # noqa: BLE001
                _show_error("WebCast", T("dlg_tunnel_start_failed", err=exc))
            icon.update_menu()
        _run_in_thread(_do)

    def action_stop_tunnel(_icon=None, _item=None) -> None:
        controller.stop_tunnel()
        icon.update_menu()
        _show_info("WebCast", T("dlg_tunnel_stopped"))

    def make_set_lang(code: str):
        def _set(_icon=None, _item=None) -> None:
            controller.config.set("language", code)
            icon.update_menu()
        return _set

    # -- ntfy notification actions ----------------------------------------
    ntfy = controller.ntfy

    def action_ntfy_toggle(_icon=None, _item=None) -> None:
        new_state = not ntfy.enabled
        ntfy.set_enabled(new_state)
        icon.update_menu()
        _show_info(
            "WebCast",
            T("dlg_ntfy_enabled") if new_state else T("dlg_ntfy_disabled"),
        )

    def action_ntfy_add_topic(_icon=None, _item=None) -> None:
        topic = _ask_string(
            T("dlg_ntfy_add_title"), T("dlg_ntfy_add_prompt"), secret=False
        )
        if topic is None:
            return  # cancelled
        topic = topic.strip() or suggest_topic()
        if ntfy.add_topic(topic):
            _show_info(
                "WebCast",
                T("dlg_ntfy_topic_added", topic=topic, server=ntfy.server),
            )
        else:
            _show_info("WebCast", T("dlg_ntfy_topic_exists"))

    def action_ntfy_remove_topic(_icon=None, _item=None) -> None:
        topics = ntfy.topics()
        if not topics:
            _show_info("WebCast", T("dlg_ntfy_no_topics"))
            return
        topic = _choose_from_list(
            T("dlg_ntfy_remove_title"), T("dlg_ntfy_remove_prompt"), topics
        )
        if topic and ntfy.remove_topic(topic):
            _show_info("WebCast", T("dlg_ntfy_topic_removed", topic=topic))

    def action_ntfy_set_server(_icon=None, _item=None) -> None:
        url = _ask_string(
            T("dlg_ntfy_server_title"), T("dlg_ntfy_server_prompt"),
            secret=False, initial=ntfy.server,
        )
        if url is None:
            return
        ntfy.set_server(url)
        _show_info("WebCast", T("dlg_ntfy_server_saved", url=ntfy.server))

    def action_ntfy_send_test(_icon=None, _item=None) -> None:
        if not ntfy.topics():
            _show_info("WebCast", T("dlg_ntfy_no_topics"))
            return

        def _do() -> None:
            ok, errors = ntfy.publish(
                controller.public_url or "WebCast test notification.",
                title="WebCast test",
                click=controller.public_url or None,
                tags="satellite",
            )
            if ok:
                _show_info("WebCast", T("dlg_ntfy_test_sent", n=ok))
            else:
                _show_error(
                    "WebCast",
                    T("dlg_ntfy_test_failed", err="; ".join(errors) or "unknown"),
                )

        _run_in_thread(_do)

    def action_toggle_reboot(_icon=None, _item=None) -> None:
        new_state = 0 if controller.config.allow_remote_reboot else 1
        controller.config.set("allow_remote_reboot", new_state)
        icon.update_menu()

    def action_toggle_autostart(_icon=None, _item=None) -> None:
        try:
            autostart.set_enabled(not autostart.is_enabled())
        except Exception as exc:  # noqa: BLE001
            _show_error("WebCast", T("dlg_autostart_failed", err=exc))
        icon.update_menu()

    def action_quit(_icon=None, _item=None) -> None:
        icon.visible = False
        controller.shutdown()
        icon.stop()

    # Refresh menu text when state changes (e.g. tunnel URL appears).
    controller.on_state_change = lambda: icon.update_menu()

    def url_caption(_item) -> str:
        url = controller.public_url
        return T("tray_url_running", url=url) if url else T("tray_url_not_running")

    def tunnel_running(_item) -> bool:
        return controller.tunnel is not None and controller.tunnel.is_running

    language_menu = pystray.Menu(
        *[
            pystray.MenuItem(
                name,
                make_set_lang(code),
                checked=(lambda item, c=code: cur_lang() == c),
                radio=True,
            )
            for code, name in i18n.LANGUAGES.items()
        ]
    )

    notifications_menu = pystray.Menu(
        pystray.MenuItem(
            lambda item: T("ntfy_enabled"),
            action_ntfy_toggle,
            checked=lambda item: ntfy.enabled,
        ),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(lambda item: T("ntfy_add_topic"), action_ntfy_add_topic),
        pystray.MenuItem(
            lambda item: T("ntfy_remove_topic"), action_ntfy_remove_topic
        ),
        pystray.MenuItem(lambda item: T("ntfy_set_server"), action_ntfy_set_server),
        pystray.MenuItem(lambda item: T("ntfy_send_test"), action_ntfy_send_test),
    )

    icon.menu = pystray.Menu(
        pystray.MenuItem(url_caption, action_show_url, default=True, enabled=True),
        pystray.MenuItem(lambda item: T("tray_show_link"), action_show_url),
        pystray.MenuItem(lambda item: T("tray_copy_url"), action_copy_url),
        pystray.MenuItem(lambda item: T("tray_show_qr"), action_show_qr),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(lambda item: T("tray_set_password"), action_change_password),
        pystray.MenuItem(lambda item: T("tray_language"), language_menu),
        pystray.MenuItem(lambda item: T("tray_notifications"), notifications_menu),
        pystray.MenuItem(
            lambda item: T("tray_allow_reboot"),
            action_toggle_reboot,
            checked=lambda item: controller.config.allow_remote_reboot,
        ),
        pystray.MenuItem(
            lambda item: T("tray_autostart"),
            action_toggle_autostart,
            checked=lambda item: autostart.is_enabled(),
            visible=lambda item: autostart.available(),
        ),
        pystray.MenuItem(
            lambda item: T("tray_start_tunnel"),
            action_start_tunnel,
            visible=lambda item: not tunnel_running(item),
        ),
        pystray.MenuItem(
            lambda item: T("tray_stop_tunnel"),
            action_stop_tunnel,
            visible=lambda item: tunnel_running(item),
        ),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(lambda item: T("tray_quit"), action_quit),
    )

    log("Tray is running. WebCast is live.")
    icon.run()
