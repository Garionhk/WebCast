"""ntfy push-notification support.

Sends notifications (most usefully the public tunnel URL) to one or more
`ntfy <https://ntfy.sh>`_ topics. Topics and settings are persisted as JSON at
``%LOCALAPPDATA%\\WebCast\\ntfy.json`` — kept separate from the SQLite config so
the operator can hand-edit the topic list with any text editor.

Publishing uses only the standard library (``urllib``), so it adds no packaging
dependencies. Every network call is best-effort and time-boxed: a failing or
unreachable ntfy server must never break the tunnel or block the tray.
"""

from __future__ import annotations

import json
import secrets
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import List, Optional

from . import resources

DEFAULT_SERVER = "https://ntfy.sh"

# Applied when the JSON file does not exist yet or is missing keys.
_DEFAULTS = {
    "enabled": False,
    "server": DEFAULT_SERVER,
    "topics": [],            # list[str]
    "priority": "default",   # min | low | default | high | max
    "notify_on_tunnel": True,
}


def _ntfy_json_path() -> Path:
    return resources.appdata_dir() / "ntfy.json"


def suggest_topic() -> str:
    """A random, hard-to-guess topic name (topics are effectively secrets)."""
    return "webcast-" + secrets.token_hex(6)


def _ascii_header(value: str) -> Optional[str]:
    """Return ``value`` if it is safe as an HTTP header, else ``None``.

    ntfy header fields (Title/Tags/…) must be latin-1 encodable. Non-ASCII
    titles (e.g. Chinese) are folded into the message body by the caller
    instead of being sent as a header.
    """
    try:
        value.encode("latin-1")
        return value
    except UnicodeEncodeError:
        return None


class NtfyStore:
    """JSON-backed ntfy settings + topic list with a best-effort publisher.

    Thread-safe: the tray thread edits settings while the server/controller
    thread may publish, so a lock guards both the in-memory state and the file.
    """

    def __init__(self, path: Optional[Path] = None) -> None:
        resources.ensure_dirs()
        self._path = Path(path) if path else _ntfy_json_path()
        self._lock = threading.RLock()
        self._data = dict(_DEFAULTS)
        self._load()

    # -- persistence -------------------------------------------------------
    def _load(self) -> None:
        with self._lock:
            data = dict(_DEFAULTS)
            try:
                raw = json.loads(self._path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    data.update(raw)
            except FileNotFoundError:
                pass
            except (ValueError, OSError):
                # Corrupt or unreadable file: fall back to defaults rather than
                # crashing. The next save rewrites it cleanly.
                pass
            # Normalise the topic list to a de-duplicated list of strings.
            topics = data.get("topics") or []
            if isinstance(topics, str):
                topics = [topics]
            clean: List[str] = []
            for t in topics:
                t = str(t).strip()
                if t and t not in clean:
                    clean.append(t)
            data["topics"] = clean
            data["enabled"] = bool(data.get("enabled"))
            data["server"] = str(data.get("server") or DEFAULT_SERVER).rstrip("/")
            data["notify_on_tunnel"] = bool(data.get("notify_on_tunnel"))
            self._data = data

    def _save(self) -> None:
        with self._lock:
            tmp = self._path.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps(self._data, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            tmp.replace(self._path)

    @property
    def path(self) -> Path:
        return self._path

    # -- settings accessors ------------------------------------------------
    @property
    def enabled(self) -> bool:
        with self._lock:
            return bool(self._data["enabled"])

    def set_enabled(self, value: bool) -> None:
        with self._lock:
            self._data["enabled"] = bool(value)
            self._save()

    @property
    def server(self) -> str:
        with self._lock:
            return str(self._data["server"])

    def set_server(self, value: str) -> None:
        value = (value or "").strip().rstrip("/") or DEFAULT_SERVER
        if not value.startswith(("http://", "https://")):
            value = "https://" + value
        with self._lock:
            self._data["server"] = value
            self._save()

    @property
    def priority(self) -> str:
        with self._lock:
            return str(self._data["priority"])

    @property
    def notify_on_tunnel(self) -> bool:
        with self._lock:
            return bool(self._data["notify_on_tunnel"])

    def topics(self) -> List[str]:
        with self._lock:
            return list(self._data["topics"])

    # -- topic management --------------------------------------------------
    def add_topic(self, topic: str) -> bool:
        """Add a topic. Returns True if it was newly added."""
        topic = (topic or "").strip()
        if not topic:
            return False
        with self._lock:
            if topic in self._data["topics"]:
                return False
            self._data["topics"].append(topic)
            self._save()
            return True

    def remove_topic(self, topic: str) -> bool:
        """Remove a topic. Returns True if it was present."""
        with self._lock:
            if topic in self._data["topics"]:
                self._data["topics"].remove(topic)
                self._save()
                return True
            return False

    def clear_topics(self) -> None:
        with self._lock:
            self._data["topics"] = []
            self._save()

    # -- publishing --------------------------------------------------------
    def publish(
        self,
        message: str,
        *,
        title: Optional[str] = None,
        click: Optional[str] = None,
        tags: Optional[str] = None,
        priority: Optional[str] = None,
        timeout: float = 8.0,
    ) -> tuple[int, List[str]]:
        """POST ``message`` to every configured topic.

        Returns ``(ok_count, errors)``. Never raises; failures are collected as
        human-readable strings. Non-ASCII titles are folded into the body since
        ntfy carries the title in an HTTP header.
        """
        with self._lock:
            server = str(self._data["server"])
            topics = list(self._data["topics"])
            prio = priority or str(self._data["priority"])

        errors: List[str] = []
        if not topics:
            return 0, ["No ntfy topics configured."]

        header_title = _ascii_header(title) if title else None
        body = message
        if title and header_title is None:
            # Title can't ride in a header; prepend it to the (UTF-8) body.
            body = f"{title}\n{message}"

        ok = 0
        for topic in topics:
            url = f"{server}/{topic}"
            headers = {"Content-Type": "text/plain; charset=utf-8"}
            if header_title:
                headers["Title"] = header_title
            if click:
                headers["Click"] = click
            if tags and _ascii_header(tags):
                headers["Tags"] = tags
            if prio and prio != "default":
                headers["Priority"] = prio
            req = urllib.request.Request(
                url, data=body.encode("utf-8"), headers=headers, method="POST"
            )
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    if 200 <= resp.status < 300:
                        ok += 1
                    else:
                        errors.append(f"{topic}: HTTP {resp.status}")
            except urllib.error.HTTPError as exc:
                errors.append(f"{topic}: HTTP {exc.code}")
            except (urllib.error.URLError, OSError) as exc:
                errors.append(f"{topic}: {exc}")
        return ok, errors

    def publish_async(self, message: str, **kwargs) -> None:
        """Fire-and-forget publish on a daemon thread (never blocks caller)."""
        threading.Thread(
            target=lambda: self.publish(message, **kwargs), daemon=True
        ).start()

    def notify_tunnel_up(self, url: str, *, changed: bool = False) -> None:
        """Send the 'tunnel is live' notification if enabled and configured.

        ``changed=True`` marks a follow-up notification sent when the public URL
        changed after the tunnel was already up (e.g. a reconnect).
        """
        if not self.enabled or not self.notify_on_tunnel:
            return
        if not self.topics():
            return
        self.publish_async(
            url,
            title="WebCast URL changed" if changed else "WebCast is live",
            click=url,
            tags="satellite,globe_with_meridians",
        )
