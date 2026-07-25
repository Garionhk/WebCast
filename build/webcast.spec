# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for WebCast — single windowed onefile exe.

Bundles:
  * the Chromium zip (build/chrome-win64.zip) as a data file,
  * cloudflared.exe (build/cloudflared.exe) as a binary,
  * the HTML templates, static assets, and the tray icon.

Resources are resolved at runtime via webcast.resources.resource_path(), which
checks sys._MEIPASS. Build with:  pyinstaller build/webcast.spec
"""

import os
import sys
from PyInstaller.utils.hooks import collect_submodules

# ``SPECPATH`` is the directory containing this spec (build/). The project root
# is its parent.
BUILD_DIR = os.path.abspath(SPECPATH)
ROOT = os.path.dirname(BUILD_DIR)

# Make the ``webcast`` package importable at spec-eval time so
# collect_submodules("webcast") can enumerate it.
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

block_cipher = None

# --- data files (read-only resources) --------------------------------------
datas = [
    (os.path.join(ROOT, "webcast", "templates"), "webcast/templates"),
    (os.path.join(ROOT, "webcast", "assets"), "webcast/assets"),
]

# Optional bundled static dir.
_static = os.path.join(ROOT, "webcast", "static")
if os.path.isdir(_static):
    datas.append((_static, "webcast/static"))

# Chromium zip — placed at the bundle root so resource_path("chrome-win64.zip")
# resolves it.
_chromium_zip = os.path.join(BUILD_DIR, "chrome-win64.zip")
if os.path.isfile(_chromium_zip):
    datas.append((_chromium_zip, "."))
else:
    print("WARNING: build/chrome-win64.zip not found. "
          "Run build/fetch_chromium.py before packaging.")

# --- binaries --------------------------------------------------------------
binaries = []
_cloudflared = os.path.join(BUILD_DIR, "cloudflared.exe")
if os.path.isfile(_cloudflared):
    binaries.append((_cloudflared, "."))
else:
    print("WARNING: build/cloudflared.exe not found. "
          "Cloudflare tunnel will fall back to PATH at runtime.")

# --- hidden imports --------------------------------------------------------
hiddenimports = []
# tray is imported lazily inside main(); collect the whole package to be safe.
hiddenimports += collect_submodules("webcast")
hiddenimports += collect_submodules("uvicorn")
hiddenimports += collect_submodules("websockets")
hiddenimports += [
    "uvicorn.logging",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.lifespan.off",
    "uvicorn.lifespan.on",
    "h11",                  # forced pure-Python HTTP impl
    "websockets.legacy",
    "websockets.legacy.server",
    "anyio._backends._asyncio",
    "pystray._win32",
    "multipart",            # python-multipart, used lazily by FastAPI Form()
    "python_multipart",
    "PIL.ImageTk",          # embedded QR code in the connection window
    "pyaudiowpatch",        # optional WASAPI loopback audio (Audio+Video mode)
    "_portaudiowpatch",     # its native extension (PortAudio statically linked)
]

a = Analysis(
    # Entry point is a thin launcher at the project root that imports the
    # ``webcast`` package absolutely. Using ``webcast/main.py`` directly would
    # run it as ``__main__`` with no parent package and break relative imports.
    [os.path.join(ROOT, "webcast_launcher.py")],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter.test", "test", "unittest"],
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="WebCast",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=False,            # windowed app (no console)
    disable_windowed_traceback=False,
    icon=os.path.join(ROOT, "webcast", "assets", "icon.ico")
        if os.path.isfile(os.path.join(ROOT, "webcast", "assets", "icon.ico"))
        else None,
)
