"""Client address resolution behind the Next.js reverse proxy."""

import ipaddress
from functools import lru_cache

from fastapi import Request



@lru_cache(maxsize=32)
def _networks(entries: tuple[str, ...]) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    """TRUSTED_PROXIES entries: single addresses or CIDR ranges (e.g. a container network, 172.16.0.0/12)."""
    return tuple(ipaddress.ip_network(e, strict=False) for e in entries)


def is_trusted(address: str, entries: list[str]) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return any(ip in net for net in _networks(tuple(entries)))


def client_ip(request: Request) -> str:
    peer = request.client.host if request.client else "unknown"
    trusted = request.app.state.settings.trusted_proxies
    if not is_trusted(peer, trusted):
        return peer
    # Walk X-Forwarded-For from the right, skipping our own proxies; the first
    # untrusted hop is the real client. Values left of it can be spoofed.
    forwarded = [h.strip() for h in request.headers.get("x-forwarded-for", "").split(",") if h.strip()]
    for hop in reversed(forwarded):
        if not is_trusted(hop, trusted):
            return hop[:64]
    return peer
