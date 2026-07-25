"""Internationalisation: English and Traditional Chinese string catalogs.

Languages are identified by ``en`` and ``zh-Hant``. ``t(lang, key)`` returns a
localized string, falling back to English (then the key itself) when a string
is missing. ``strings(lang)`` returns the whole dict for a language, used to
fill template placeholders and to hand a JS string table to the viewer page.
"""

from __future__ import annotations

DEFAULT = "en"

# Display names (used in the language switcher / tray submenu).
LANGUAGES = {
    "en": "English",
    "zh-Hant": "繁體中文",
}

STRINGS = {
    "en": {
        # -- login page --
        "login_title": "WebCast — Sign in",
        "login_subtitle": "Enter the password to view the remote browser.",
        "password_label": "Password",
        "sign_in": "Sign in",
        # -- login errors (server) --
        "err_incorrect_password": "Incorrect password.",
        "err_locked": "Too many attempts. Locked for {n}s.",
        "err_retry_in": "Too many attempts. Try again in {n}s.",
        # -- viewer page --
        "viewer_title": "WebCast — Viewer",
        "url_placeholder": "Enter a URL and press Enter…",
        "go": "Go",
        "logout": "Logout",
        "reboot": "⏻ Reboot",
        "reboot_confirm": "Reboot the remote machine now? It will disconnect.",
        "reboot_failed": "Reboot failed.",
        "reboot_sent": "Reboot command sent. The machine will restart shortly.",
        "connecting": "Connecting…",
        "disconnected_reconnecting": "Disconnected. Reconnecting…",
        "disconnected": "Disconnected.",
        "sound_enable": "🔊 Sound",
        "sound_disable": "🔇 Mute",
        "ws_busy": ("A viewer is already connected. "
                    "Only one viewer is allowed at a time."),
        "ws_kicked": "Disconnected: another viewer took over.",
        "lang_switch": "中文",  # label that switches TO the other language
        # -- tray menu --
        "tray_url_running": "URL: {url}",
        "tray_url_not_running": "URL: (tunnel not running)",
        "tray_show_link": "Show link + QR code",
        "tray_copy_url": "Copy public URL",
        "tray_show_qr": "Show QR code (image viewer)",
        "tray_set_password": "Set / change password",
        "tray_language": "Language",
        "tray_notifications": "Notifications (ntfy)",
        "tray_allow_reboot": "Allow remote reboot",
        "tray_autostart": "Start with Windows",
        "tray_start_tunnel": "Start tunnel",
        "tray_stop_tunnel": "Stop tunnel",
        "tray_quit": "Quit",
        # -- ntfy notifications submenu --
        "ntfy_enabled": "Enabled",
        "ntfy_add_topic": "Add topic…",
        "ntfy_remove_topic": "Remove topic…",
        "ntfy_set_server": "Set server…",
        "ntfy_send_test": "Send test notification",
        # -- dialogs --
        "dlg_share_title": "WebCast — Share this link",
        "dlg_open_on_remote": "Open this URL on the remote computer, then log in:",
        "dlg_copy_url": "Copy URL",
        "dlg_close": "Close",
        "dlg_copied": "Copied to clipboard.",
        "dlg_qr_unavailable": "(Scan-able QR unavailable)",
        "dlg_set_password_title": "WebCast — Set password",
        "dlg_change_password_title": "WebCast — Change password",
        "dlg_enter_password": "Enter a new password (min 4 chars):",
        "dlg_confirm_password": "Confirm the password:",
        "dlg_password_mismatch": "Passwords did not match. Try again.",
        "dlg_password_saved": "Password saved.",
        "dlg_password_required": ("A password is required before the tunnel can "
                                  "start. Exiting."),
        "dlg_no_url": "No public URL yet. Start the tunnel first.",
        "dlg_copied_to": "Copied to clipboard:\n{url}",
        "dlg_public_url": "Public URL:\n{url}",
        "dlg_tunnel_started": "Tunnel started:\n{url}",
        "dlg_tunnel_stopped": "Tunnel stopped.",
        "dlg_tunnel_start_failed": "Failed to start tunnel:\n{err}",
        "dlg_backend_failed": "Failed to start backend:\n{err}",
        "dlg_qr_failed": "Could not render QR code:\n{err}",
        "dlg_autostart_failed": "Could not change autostart setting:\n{err}",
        # -- ntfy dialogs --
        "dlg_ntfy_add_title": "WebCast — Add ntfy topic",
        "dlg_ntfy_add_prompt": ("Enter an ntfy topic name (leave blank to "
                                "generate a random one):"),
        "dlg_ntfy_remove_title": "WebCast — Remove ntfy topic",
        "dlg_ntfy_remove_prompt": "Select a topic to remove:",
        "dlg_ntfy_server_title": "WebCast — ntfy server",
        "dlg_ntfy_server_prompt": "ntfy server base URL:",
        "dlg_ntfy_server_saved": "ntfy server set to:\n{url}",
        "dlg_ntfy_topic_added": ("Topic added:\n{topic}\n\nSubscribe to it in "
                                 "the ntfy app (or {server}/{topic}) to receive "
                                 "the public URL when the tunnel starts."),
        "dlg_ntfy_topic_exists": "That topic is already in the list.",
        "dlg_ntfy_topic_removed": "Topic removed:\n{topic}",
        "dlg_ntfy_no_topics": "No ntfy topics are configured. Add one first.",
        "dlg_ntfy_test_sent": "Test notification sent to {n} topic(s).",
        "dlg_ntfy_test_failed": "Could not send the test notification:\n{err}",
        "dlg_ntfy_enabled": "ntfy notifications enabled.",
        "dlg_ntfy_disabled": "ntfy notifications disabled.",
    },
    "zh-Hant": {
        # -- login page --
        "login_title": "WebCast — 登入",
        "login_subtitle": "請輸入密碼以檢視遠端瀏覽器。",
        "password_label": "密碼",
        "sign_in": "登入",
        # -- login errors (server) --
        "err_incorrect_password": "密碼錯誤。",
        "err_locked": "嘗試次數過多，已鎖定 {n} 秒。",
        "err_retry_in": "嘗試次數過多，請於 {n} 秒後再試。",
        # -- viewer page --
        "viewer_title": "WebCast — 檢視器",
        "url_placeholder": "輸入網址並按 Enter…",
        "go": "前往",
        "logout": "登出",
        "reboot": "⏻ 重新開機",
        "reboot_confirm": "確定要立即重新啟動遠端電腦嗎？連線將中斷。",
        "reboot_failed": "重新開機失敗。",
        "reboot_sent": "已送出重新開機指令，電腦即將重新啟動。",
        "connecting": "連線中…",
        "disconnected_reconnecting": "已斷線，重新連線中…",
        "disconnected": "已斷線。",
        "sound_enable": "🔊 聲音",
        "sound_disable": "🔇 靜音",
        "ws_busy": "已有檢視者連線。同一時間僅允許一位檢視者。",
        "ws_kicked": "已斷線：另一位檢視者已接手。",
        "lang_switch": "EN",  # label that switches TO the other language
        # -- tray menu --
        "tray_url_running": "網址：{url}",
        "tray_url_not_running": "網址：（通道未啟動）",
        "tray_show_link": "顯示連結 + QR 碼",
        "tray_copy_url": "複製公開網址",
        "tray_show_qr": "顯示 QR 碼（圖片檢視器）",
        "tray_set_password": "設定 / 變更密碼",
        "tray_language": "語言",
        "tray_notifications": "通知 (ntfy)",
        "tray_allow_reboot": "允許遠端重新開機",
        "tray_autostart": "開機時自動啟動",
        "tray_start_tunnel": "啟動通道",
        "tray_stop_tunnel": "停止通道",
        "tray_quit": "結束",
        # -- ntfy notifications submenu --
        "ntfy_enabled": "啟用",
        "ntfy_add_topic": "新增主題…",
        "ntfy_remove_topic": "移除主題…",
        "ntfy_set_server": "設定伺服器…",
        "ntfy_send_test": "傳送測試通知",
        # -- dialogs --
        "dlg_share_title": "WebCast — 分享此連結",
        "dlg_open_on_remote": "在遠端電腦開啟此網址，然後登入：",
        "dlg_copy_url": "複製網址",
        "dlg_close": "關閉",
        "dlg_copied": "已複製到剪貼簿。",
        "dlg_qr_unavailable": "（無法顯示可掃描的 QR 碼）",
        "dlg_set_password_title": "WebCast — 設定密碼",
        "dlg_change_password_title": "WebCast — 變更密碼",
        "dlg_enter_password": "輸入新密碼（至少 4 個字元）：",
        "dlg_confirm_password": "確認密碼：",
        "dlg_password_mismatch": "兩次密碼不符，請重試。",
        "dlg_password_saved": "密碼已儲存。",
        "dlg_password_required": "啟動通道前必須先設定密碼。即將結束。",
        "dlg_no_url": "尚未取得公開網址，請先啟動通道。",
        "dlg_copied_to": "已複製到剪貼簿：\n{url}",
        "dlg_public_url": "公開網址：\n{url}",
        "dlg_tunnel_started": "通道已啟動：\n{url}",
        "dlg_tunnel_stopped": "通道已停止。",
        "dlg_tunnel_start_failed": "通道啟動失敗：\n{err}",
        "dlg_backend_failed": "後端啟動失敗：\n{err}",
        "dlg_qr_failed": "無法產生 QR 碼：\n{err}",
        "dlg_autostart_failed": "無法變更自動啟動設定：\n{err}",
        # -- ntfy dialogs --
        "dlg_ntfy_add_title": "WebCast — 新增 ntfy 主題",
        "dlg_ntfy_add_prompt": "輸入 ntfy 主題名稱（留空則自動產生隨機名稱）：",
        "dlg_ntfy_remove_title": "WebCast — 移除 ntfy 主題",
        "dlg_ntfy_remove_prompt": "選擇要移除的主題：",
        "dlg_ntfy_server_title": "WebCast — ntfy 伺服器",
        "dlg_ntfy_server_prompt": "ntfy 伺服器網址：",
        "dlg_ntfy_server_saved": "ntfy 伺服器已設定為：\n{url}",
        "dlg_ntfy_topic_added": ("已新增主題：\n{topic}\n\n請在 ntfy App 訂閱此主題"
                                 "（或 {server}/{topic}），通道啟動時即會收到公開網址。"),
        "dlg_ntfy_topic_exists": "此主題已在清單中。",
        "dlg_ntfy_topic_removed": "已移除主題：\n{topic}",
        "dlg_ntfy_no_topics": "尚未設定 ntfy 主題，請先新增一個。",
        "dlg_ntfy_test_sent": "測試通知已傳送至 {n} 個主題。",
        "dlg_ntfy_test_failed": "無法傳送測試通知：\n{err}",
        "dlg_ntfy_enabled": "已啟用 ntfy 通知。",
        "dlg_ntfy_disabled": "已停用 ntfy 通知。",
    },
}


def normalize(lang: str) -> str:
    """Map an arbitrary language code to a supported one."""
    if not lang:
        return DEFAULT
    if lang in STRINGS:
        return lang
    # Be lenient: zh, zh-TW, zh-HK, zh_Hant → Traditional Chinese.
    low = lang.lower().replace("_", "-")
    if low.startswith("zh"):
        return "zh-Hant"
    return DEFAULT


def t(lang: str, key: str, **fmt) -> str:
    """Localized string for ``key`` in ``lang`` with optional formatting."""
    lang = normalize(lang)
    s = STRINGS[lang].get(key)
    if s is None:
        s = STRINGS[DEFAULT].get(key, key)
    if fmt:
        try:
            return s.format(**fmt)
        except Exception:  # noqa: BLE001
            return s
    return s


def strings(lang: str) -> dict:
    """Full string dict for a language (English keys merged underneath)."""
    lang = normalize(lang)
    merged = dict(STRINGS[DEFAULT])
    merged.update(STRINGS[lang])
    return merged
