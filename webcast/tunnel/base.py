"""Abstract tunnel provider interface."""

from __future__ import annotations

import abc
from typing import Callable, Optional


class TunnelProvider(abc.ABC):
    """A backend that exposes a local port on a public URL."""

    def __init__(self, local_port: int) -> None:
        self.local_port = local_port
        self._public_url: Optional[str] = None
        # Optional callback invoked (from the output-reader thread) whenever the
        # provider reports a *different* public URL after the initial one — e.g.
        # a quick tunnel that reconnects with a new hostname. Set by the owner.
        self.on_url_change: Optional[Callable[[str], None]] = None

    @abc.abstractmethod
    def start(self) -> str:
        """Start the tunnel and return the public URL. Blocks until ready."""

    @abc.abstractmethod
    def stop(self) -> None:
        """Tear the tunnel down."""

    @property
    @abc.abstractmethod
    def is_running(self) -> bool:
        ...

    @property
    def public_url(self) -> Optional[str]:
        return self._public_url
