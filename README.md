# WebCast 📡

> Language: **English** ・ [繁體中文](README.zh-Hant.md)

Remote browser streaming over a password-protected public URL — packaged as a
single portable Windows `.exe`.

WebCast renders a website **locally** on the host machine inside a bundled
headless Chromium, then streams only JPEG frames out to a single remote viewer
and streams input events back. The viewer sees and controls the page through any
web browser, over a public URL created by a tunnel — no software to install on
the viewer's side, no browser required on the host beyond the one bundled inside
the exe.

- **Windows only.** Single portable `.exe` via PyInstaller `--onefile`.
- **No system browser needed** — a portable Chrome for Testing build is shipped
  inside the exe and extracted on first run.
- **Single user, single session** — exactly one viewer at a time.
- **Raw CDP** — the browser is driven directly over the Chrome DevTools Protocol
  (no Playwright / Selenium / pyppeteer).
- **Capped 8–15 fps JPEG screencast**, server-side throttled.
- **Password-gated** with PBKDF2 hashing, signed session cookies, per-IP login
  lockout, and an SSRF guard on navigation.

---

## How it works

```
 Viewer (any browser)                         Host machine (this exe)
 ┌───────────────────┐   public URL    ┌──────────────────────────────────┐
 │  canvas + input   │◀──────────────▶ │  Tunnel (cloudflared / ssh)       │
 │  (viewer.html)    │     tunnel      │            │                      │
 └───────────────────┘                 │   FastAPI + Uvicorn (127.0.0.1)   │
        ▲  JPEG frames                  │            │  WS /stream          │
        │  input events                 │   BrowserManager (raw CDP)        │
        └───────────────────────────────│            │                      │
                                        │   Headless Chrome for Testing     │
                                        └──────────────────────────────────┘
```

1. Bundled Chromium is extracted once to `%LOCALAPPDATA%\WebCast\chromium\`.
2. It is launched headless with remote debugging on an auto-selected free port.
3. WebCast connects over CDP, attaches to a page target (flatten mode), sets the
   viewport to 1280×800, and starts a JPEG screencast.
4. FastAPI serves the login + viewer pages and a bidirectional `/stream`
   WebSocket. Frames go to the viewer (throttled to `fps_cap`); mouse/keyboard/
   scroll events come back and are dispatched into the page via CDP.
5. A tunnel (Cloudflare quick tunnel by default) exposes the local server on a
   public URL, shown in the system tray.

---

## Run from source

```bat
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python build\fetch_chromium.py        REM downloads Chrome for Testing into build\
python -m webcast.main
```

On first launch WebCast prompts you (via a tray dialog) to set a password, then
extracts Chromium, starts the server and tunnel, and shows the public URL in the
system tray. Open that URL in any browser, enter the password, and you'll see the
remote page. Type a URL in the top bar to navigate.

> When running from source, `build\fetch_chromium.py` must have produced
> `build\chrome-win64.zip` (or set `browser_path` in the config DB to an existing
> `chrome.exe`). The bundled exe carries Chromium inside it and needs neither.

---

## Build the single exe

```bat
build\build.bat
```

This will:

1. create a venv and install `requirements.txt` + PyInstaller,
2. download Chrome for Testing (Stable, win64) → `build\chrome-win64.zip`,
3. download `cloudflared.exe` → `build\cloudflared.exe`,
4. run PyInstaller against `build\webcast.spec`,
5. produce **`dist\WebCast.exe`**.

The result runs on a clean Windows machine with **no Python and no browser
installed**.

After the first full build, when you only changed code, use the fast rebuild
path (skips the venv, dependency install, and downloads — just re-runs
PyInstaller):

```bat
build\build.bat rebuild
```

### Expected size & first-run behaviour

- The exe is **~120–180 MB** — Chromium lives inside it. This is intended.
- On **first launch** the exe unpacks Chromium once to
  `%LOCALAPPDATA%\WebCast\chromium\<tag>\` (a few seconds). A marker file is
  written so later launches detect the existing extraction and start fast.
- Config and password live in `%LOCALAPPDATA%\WebCast\config.db`.

---

## Configuration

Settings live in `%LOCALAPPDATA%\WebCast\config.db` (SQLite, single row). You can
edit them with any SQLite tool while WebCast is stopped, or change the password
and start/stop the tunnel from the tray.

| Setting             | Default      | Meaning                                                        |
|---------------------|--------------|----------------------------------------------------------------|
| `local_port`        | `8765`       | Local port FastAPI binds (the tunnel exposes it).             |
| `fps_cap`           | `12`         | Server-side frame rate cap (clamped to 8–15 in practice).     |
| `tunnel_provider`   | `cloudflare` | `cloudflare` or `localhostrun`.                               |
| `allow_internal`    | `0`          | If `1`, the SSRF guard permits private/loopback targets.      |
| `browser_path`      | *(empty)*    | Explicit `chrome.exe` override; skips bundled extraction.     |
| `viewer_policy`     | `reject`     | `reject` a second viewer, or let it `takeover`.               |
| `language`          | `en`         | Default UI language: `en` or `zh-Hant`.                       |
| `lockout_max_attempts` | `5`       | Failed logins per IP before lockout.                          |
| `lockout_cooldown_secs` | `300`   | Lockout duration in seconds.                                  |
| `allow_remote_reboot` | `1`        | If `1`, the viewer may reboot the host (tray-toggleable).     |

### Language

- The UI is available in **English** and **Traditional Chinese (繁體中文)**.
- Set the operator default from the **tray menu → "Language"** (also applies to
  the tray and dialogs).
- Each **viewer** can switch independently via the language link at the top-right
  of the login/viewer page; the choice is saved in a cookie and doesn't affect
  anyone else.

### Tunnel providers

- **cloudflare** (default): runs the bundled `cloudflared.exe tunnel --url …`
  and uses the assigned `*.trycloudflare.com` URL. Falls back to a `cloudflared`
  on `PATH` if the bundled binary is missing.
- **localhostrun**: uses the built-in Windows OpenSSH client
  (`ssh -R 80:127.0.0.1:<port> nokey@localhost.run`) — nothing to bundle.
  Requires the Windows OpenSSH client (ships with Windows 10/11).

### Notifications (ntfy)

WebCast can push the public URL to your phone (or any device) via
[ntfy](https://ntfy.sh) whenever the tunnel comes up — handy when the exe runs
unattended and you need the fresh `*.trycloudflare.com` link.

- Manage it from the **tray menu → "Notifications (ntfy)"**: enable/disable, add
  or remove topics, set the server, and send a test notification.
- Subscribe to the same topic in the ntfy app (or `https://ntfy.sh/<topic>`) to
  receive the link. **A topic name is effectively a shared secret** — anyone who
  knows it can read your notifications, so use a random, hard-to-guess one (the
  "Add topic…" dialog generates one if you leave the field blank).
- Settings and the full topic list are stored as JSON at
  `%LOCALAPPDATA%\WebCast\ntfy.json`, which you can hand-edit:

  ```json
  {
    "enabled": true,
    "server": "https://ntfy.sh",
    "topics": ["webcast-8f3a1c2b4d5e"],
    "priority": "default",
    "notify_on_tunnel": true
  }
  ```

  Point `server` at a self-hosted ntfy instance if you don't want to use the
  public `ntfy.sh`. Notifications are best-effort and dependency-free (plain
  `urllib`); a failing ntfy server never affects the tunnel.

### Audio (opt-in)

By default WebCast streams **video only**. The viewer can turn on **sound** with
the **🔊 button** in the top bar — it streams the host's audio to the viewer over
a separate WebSocket.

- **What's captured:** the host's **default output device**, via WASAPI loopback
  (`pyaudiowpatch`). That means *whatever is playing on the machine* — the bundled
  Chromium's audio, and any other app's sound too. This box is expected to be
  dedicated to WebCast.
- **How it plays:** raw PCM over `/audio`, decoded by the browser's Web Audio API
  — works in any browser, nothing to install. Audio/video sync is loose (separate
  streams); it's meant for watching video / listening remotely, not lip-sync.
- **Opt-in per viewer:** off by default; the click is also what satisfies the
  browser's audio-autoplay gesture requirement. Only shown when the host can
  actually capture audio.
- **No effect on video-only use:** if `pyaudiowpatch` isn't installed or no audio
  device is present, the button simply never appears and everything else works as
  before. Nothing is captured until a viewer enables sound.

> Audio adds ~1.5 Mbps (48 kHz stereo PCM) on top of the video while enabled.
> See [docs/av-streaming-plan.md](docs/av-streaming-plan.md) for the design and
> the muxed-A/V upgrade path if tight sync is ever needed.

### Remote reboot

The viewer can **reboot the host machine** with the red **⏻ Reboot** button
(top bar). It POSTs to `/reboot`, which runs `shutdown /r` after a short grace
delay. It always asks for confirmation first, requires a valid session, and can
be turned off entirely from the **tray menu → "Allow remote reboot"** (or by
setting `allow_remote_reboot = 0`). When disabled, the button is hidden and the
endpoint refuses with `403`.

### URL-change notifications

Cloudflare quick tunnels can reconnect with a *new* `*.trycloudflare.com`
hostname. WebCast watches the tunnel output and, if the public URL changes, it
updates the tray and **re-sends the new URL to ntfy** (titled "WebCast URL
changed") — so a reconnect never leaves you with a dead link.

### Start with Windows

The **tray menu → "Start with Windows"** toggle makes WebCast launch
automatically when you log into this Windows account. It's a per-user logon
autostart (a `HKCU\…\Run` entry — no admin rights needed).

> This runs at **logon**, not before it. WebCast is a tray/GUI app and needs an
> interactive desktop, so it can't run in the pre-login (session 0) context. If
> you want it up right after boot with no one at the keyboard, combine this
> toggle with Windows **auto-login** for the account.

---

## Security notes

- **Treat the public URL as hostile-internet-facing.** Anyone with the URL can
  reach the login page; only the password protects the session.
- **Password**: stored as a PBKDF2-HMAC-SHA256 hash (≥200,000 iterations,
  per-install random salt) in SQLite. Never stored or logged in plaintext. No
  native crypto dependencies.
- **Sessions**: signed, timestamped cookies (`itsdangerous`), `HttpOnly` +
  `SameSite=Lax`. No server-side session store beyond the lockout counter.
- **Login lockout**: after `lockout_max_attempts` failures from an IP, that IP is
  locked out for `lockout_cooldown_secs`.
- **SSRF guard**: `/navigate` refuses non-`http(s)` schemes and any host that
  resolves into private / loopback / link-local ranges (127/8, 10/8, 172.16/12,
  192.168/16, 169.254/16, `::1`, `fc00::/7`, …) unless `allow_internal` is set.
- **Single user / single session**: exactly one browser session and one active
  viewer. A second viewer is rejected (or takes over, per `viewer_policy`).
- **Bound to localhost**: the server only listens on `127.0.0.1`; exposure is
  solely through the tunnel you control. Stopping the tunnel from the tray takes
  it offline immediately.

> The bundled Chrome for Testing is a stock Chromium build with no profile data;
> it runs in a throwaway temp profile that is deleted on exit.

---

## Project layout

```
webcast/
  main.py            entry: config, server thread, tunnel, tray, chromium bootstrap
  config.py          SQLite config manager
  chromium.py        first-run extraction to appdata + path resolution
  auth.py            PBKDF2 hashing, cookie signing, lockout
  server.py          FastAPI app, routes, WS stream, single-viewer lock
  browser.py         CDP client: launch, navigate, screencast, input
  ssrf.py            URL validation / private-range blocking
  ntfy.py            ntfy push notifications + JSON topic store
  audio.py           WASAPI loopback capture for the opt-in audio stream
  resources.py       bundled-resource + appdata path resolution
  tray.py            pystray icon + menu (+ tkinter dialogs)
  tunnel/            base / cloudflare / localhostrun providers
  templates/         login.html, viewer.html
  assets/            icon.png, icon.ico
build/
  build.bat          download Chromium + cloudflared, run PyInstaller
  fetch_chromium.py  pulls Chrome for Testing (Stable, win64) into build/
  webcast.spec       onefile spec: bundles chromium zip, cloudflared.exe, templates, assets
requirements.txt
README.md
```

---

## Troubleshooting

- **Tray says the tunnel failed**: Cloudflare quick tunnels are occasionally
  rate-limited or blocked on some networks. Use the tray to retry, or switch
  `tunnel_provider` to `localhostrun`.
- **Viewer shows "A viewer is already connected"**: that's the single-viewer
  policy. Close the other tab, or set `viewer_policy = takeover`.
- **Black screen**: the page may be loading; the screencast only emits on visual
  change. Navigate somewhere from the URL bar to force a repaint.
- **First launch is slow**: that's the one-time Chromium extraction. Subsequent
  launches are fast.
