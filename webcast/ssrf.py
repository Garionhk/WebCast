"""SSRF guard for the /navigate endpoint.

By default we refuse non-http(s) schemes and any URL whose host resolves to a
private, loopback, or link-local address. The public URL is internet-facing, so
without this a viewer could pivot the host into scanning the operator's LAN or
hitting cloud metadata endpoints.
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse


class SSRFError(ValueError):
    """Raised when a URL is rejected by the SSRF guard."""


# Networks we never allow to be reached when allow_internal is false.
_BLOCKED_NETWORKS = [
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
]


def _is_blocked_ip(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    if addr.is_loopback or addr.is_link_local or addr.is_multicast or addr.is_unspecified:
        return True
    for net in _BLOCKED_NETWORKS:
        if addr.version == net.version and addr in net:
            return True
    return False


def validate_url(url: str, *, allow_internal: bool = False) -> str:
    """Validate and normalise a navigation target.

    Returns the URL (with a scheme prepended if the user omitted it). Raises
    :class:`SSRFError` if the URL is unsafe or malformed.
    """
    url = (url or "").strip()
    if not url:
        raise SSRFError("Empty URL.")

    # Be forgiving about a missing scheme — default to https.
    if "://" not in url:
        url = "https://" + url

    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise SSRFError(f"Only http/https URLs are allowed (got {parsed.scheme!r}).")

    host = parsed.hostname
    if not host:
        raise SSRFError("URL has no host.")

    if allow_internal:
        return url

    # Resolve every address the host maps to and block if any is private.
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise SSRFError(f"Could not resolve host {host!r}: {exc}") from exc

    for info in infos:
        ip = info[4][0]
        # Strip IPv6 scope id if present (e.g. fe80::1%eth0).
        ip = ip.split("%", 1)[0]
        if _is_blocked_ip(ip):
            raise SSRFError(
                f"Refusing to navigate to private/loopback address ({ip}). "
                f"Set allow_internal=true to permit internal targets."
            )

    return url
