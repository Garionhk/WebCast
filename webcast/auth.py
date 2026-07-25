"""Authentication: password hashing, signed cookies, and login lockout.

Everything here is pure stdlib + ``itsdangerous`` so it packages cleanly with
no native crypto dependencies.

* Passwords: PBKDF2-HMAC-SHA256 with a per-install random salt and >=200k
  iterations, stored as hex in SQLite. Verification is constant-time.
* Sessions: signed, timestamped cookies via ``itsdangerous`` — no server-side
  session store. The signing secret lives in the config DB.
* Lockout: an in-memory per-IP failed-attempt counter with a cooldown window.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Dict, Optional

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from .config import Config

PBKDF2_ITERATIONS = 200_000
SALT_BYTES = 16
COOKIE_NAME = "webcast_session"
# Sessions are valid for this long before the viewer must log in again.
SESSION_MAX_AGE_SECS = 12 * 60 * 60


def hash_password(password: str, *, salt: Optional[bytes] = None,
                  iterations: int = PBKDF2_ITERATIONS):
    """Return ``(hash_hex, salt_hex, iterations)`` for a plaintext password."""
    if salt is None:
        salt = secrets.token_bytes(SALT_BYTES)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return dk.hex(), salt.hex(), iterations


class Authenticator:
    """Verifies passwords, mints/reads session cookies, enforces lockout."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self._serializer = URLSafeTimedSerializer(
            config.cookie_secret, salt="webcast-session"
        )
        self._lock = threading.Lock()
        # Per-IP lockout state.
        self._attempts: Dict[str, "_AttemptRecord"] = {}

    # -- password ----------------------------------------------------------
    def set_password(self, password: str) -> None:
        if not password or len(password) < 4:
            raise ValueError("Password must be at least 4 characters.")
        h, s, it = hash_password(password)
        self.config.set_password_material(h, s, it)

    def verify_password(self, password: str) -> bool:
        material = self.config.get_password_material()
        if not material:
            return False
        stored_hash, salt_hex, iterations = material
        candidate, _, _ = hash_password(
            password, salt=bytes.fromhex(salt_hex), iterations=iterations
        )
        # Constant-time comparison to avoid timing leaks.
        return hmac.compare_digest(candidate, stored_hash)

    # -- cookies -----------------------------------------------------------
    def issue_cookie(self) -> str:
        """Create a signed session token."""
        return self._serializer.dumps({"v": 1, "t": int(time.time())})

    def validate_cookie(self, token: Optional[str]) -> bool:
        if not token:
            return False
        try:
            self._serializer.loads(token, max_age=SESSION_MAX_AGE_SECS)
            return True
        except (BadSignature, SignatureExpired):
            return False

    # -- lockout -----------------------------------------------------------
    def is_locked(self, ip: str) -> Optional[int]:
        """Return remaining lockout seconds for ``ip`` or ``None`` if allowed."""
        with self._lock:
            rec = self._attempts.get(ip)
            if not rec:
                return None
            if rec.locked_until and rec.locked_until > time.time():
                return int(rec.locked_until - time.time())
            # Expired lock — reset so the counter starts fresh.
            if rec.locked_until and rec.locked_until <= time.time():
                self._attempts.pop(ip, None)
            return None

    def record_failure(self, ip: str) -> Optional[int]:
        """Register a failed attempt. Return lockout seconds if now locked."""
        with self._lock:
            rec = self._attempts.setdefault(ip, _AttemptRecord())
            rec.count += 1
            rec.last = time.time()
            if rec.count >= self.config.lockout_max_attempts:
                cooldown = self.config.lockout_cooldown_secs
                rec.locked_until = time.time() + cooldown
                return cooldown
            return None

    def record_success(self, ip: str) -> None:
        with self._lock:
            self._attempts.pop(ip, None)


@dataclass
class _AttemptRecord:
    count: int = 0
    last: float = field(default_factory=time.time)
    locked_until: float = 0.0
