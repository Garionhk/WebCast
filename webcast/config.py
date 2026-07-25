"""SQLite-backed configuration manager.

A single SQLite file at ``%LOCALAPPDATA%\\WebCast\\config.db`` holds one row of
settings plus the password hash material. Pure stdlib ``sqlite3`` — no native
deps — so it packages cleanly into the onefile exe.
"""

from __future__ import annotations

import secrets
import sqlite3
import threading
from pathlib import Path
from typing import Optional

from . import resources

# Default values applied when the config row is first created.
DEFAULTS = {
    "local_port": 8765,
    "fps_cap": 12,
    "tunnel_provider": "cloudflare",  # cloudflare | localhostrun
    "allow_internal": 0,              # SSRF guard: 0 = block private ranges
    "browser_path": "",              # explicit chrome.exe override (optional)
    "viewer_policy": "reject",       # reject | takeover
    "lockout_max_attempts": 5,
    "lockout_cooldown_secs": 300,
    "language": "en",                # UI default language: en | zh-Hant
    "allow_remote_reboot": 1,        # 1 = viewer may reboot the host machine
}


class Config:
    """Thread-safe accessor for the single-row settings table.

    A lock guards writes because the tray thread and the asyncio server thread
    may both touch config (e.g. changing the password while serving).
    """

    def __init__(self, db_path: Optional[Path] = None) -> None:
        resources.ensure_dirs()
        self.db_path = Path(db_path) if db_path else resources.config_db_path()
        self._lock = threading.Lock()
        self._init_schema()

    # -- low level ---------------------------------------------------------
    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    password_hash TEXT,
                    password_salt TEXT,
                    password_iterations INTEGER,
                    local_port INTEGER NOT NULL,
                    fps_cap INTEGER NOT NULL,
                    tunnel_provider TEXT NOT NULL,
                    allow_internal INTEGER NOT NULL,
                    browser_path TEXT NOT NULL,
                    viewer_policy TEXT NOT NULL,
                    lockout_max_attempts INTEGER NOT NULL,
                    lockout_cooldown_secs INTEGER NOT NULL,
                    cookie_secret TEXT NOT NULL,
                    language TEXT NOT NULL DEFAULT 'en',
                    allow_remote_reboot INTEGER NOT NULL DEFAULT 1
                )
                """
            )
            # Migrate older databases that predate a newly-added column.
            existing_cols = {
                r["name"] for r in conn.execute("PRAGMA table_info(settings)")
            }
            if "language" not in existing_cols:
                conn.execute(
                    "ALTER TABLE settings ADD COLUMN language TEXT NOT NULL "
                    "DEFAULT 'en'"
                )
            if "allow_remote_reboot" not in existing_cols:
                conn.execute(
                    "ALTER TABLE settings ADD COLUMN allow_remote_reboot "
                    "INTEGER NOT NULL DEFAULT 1"
                )
            row = conn.execute("SELECT id FROM settings WHERE id = 1").fetchone()
            if row is None:
                conn.execute(
                    """
                    INSERT INTO settings (
                        id, password_hash, password_salt, password_iterations,
                        local_port, fps_cap, tunnel_provider, allow_internal,
                        browser_path, viewer_policy, lockout_max_attempts,
                        lockout_cooldown_secs, cookie_secret
                    ) VALUES (1, NULL, NULL, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        DEFAULTS["local_port"],
                        DEFAULTS["fps_cap"],
                        DEFAULTS["tunnel_provider"],
                        DEFAULTS["allow_internal"],
                        DEFAULTS["browser_path"],
                        DEFAULTS["viewer_policy"],
                        DEFAULTS["lockout_max_attempts"],
                        DEFAULTS["lockout_cooldown_secs"],
                        secrets.token_hex(32),
                    ),
                )

    # -- generic getters/setters ------------------------------------------
    def get(self, key: str):
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT {key} FROM settings WHERE id = 1"
            ).fetchone()
            return row[key] if row else None

    def set(self, key: str, value) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                f"UPDATE settings SET {key} = ? WHERE id = 1", (value,)
            )

    def all(self) -> dict:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM settings WHERE id = 1").fetchone()
            return dict(row) if row else {}

    # -- typed convenience accessors --------------------------------------
    @property
    def local_port(self) -> int:
        return int(self.get("local_port"))

    @property
    def fps_cap(self) -> int:
        return int(self.get("fps_cap"))

    @property
    def tunnel_provider(self) -> str:
        return str(self.get("tunnel_provider"))

    @property
    def allow_internal(self) -> bool:
        return bool(self.get("allow_internal"))

    @property
    def browser_path(self) -> str:
        return str(self.get("browser_path") or "")

    @property
    def viewer_policy(self) -> str:
        return str(self.get("viewer_policy"))

    @property
    def lockout_max_attempts(self) -> int:
        return int(self.get("lockout_max_attempts"))

    @property
    def lockout_cooldown_secs(self) -> int:
        return int(self.get("lockout_cooldown_secs"))

    @property
    def cookie_secret(self) -> str:
        return str(self.get("cookie_secret"))

    @property
    def language(self) -> str:
        return str(self.get("language") or "en")

    @property
    def allow_remote_reboot(self) -> bool:
        return bool(self.get("allow_remote_reboot"))

    # -- password material -------------------------------------------------
    def has_password(self) -> bool:
        return bool(self.get("password_hash"))

    def get_password_material(self):
        with self._connect() as conn:
            row = conn.execute(
                "SELECT password_hash, password_salt, password_iterations "
                "FROM settings WHERE id = 1"
            ).fetchone()
            if not row or not row["password_hash"]:
                return None
            return (
                row["password_hash"],
                row["password_salt"],
                int(row["password_iterations"]),
            )

    def set_password_material(self, hash_hex: str, salt_hex: str, iterations: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE settings SET password_hash = ?, password_salt = ?, "
                "password_iterations = ? WHERE id = 1",
                (hash_hex, salt_hex, iterations),
            )
