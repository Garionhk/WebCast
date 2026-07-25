"""Pluggable public-tunnel providers."""

from .base import TunnelProvider
from .cloudflare import CloudflareTunnel
from .localhostrun import LocalhostRunTunnel


def create_tunnel(provider: str, local_port: int) -> TunnelProvider:
    """Factory: build a tunnel provider by config name."""
    provider = (provider or "cloudflare").lower()
    if provider == "cloudflare":
        return CloudflareTunnel(local_port)
    if provider in ("localhostrun", "localhost.run", "localhost_run"):
        return LocalhostRunTunnel(local_port)
    raise ValueError(f"Unknown tunnel provider: {provider!r}")


__all__ = [
    "TunnelProvider",
    "CloudflareTunnel",
    "LocalhostRunTunnel",
    "create_tunnel",
]
