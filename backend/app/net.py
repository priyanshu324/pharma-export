"""Client address resolution behind the Next.js reverse proxy, and the optional origin lock."""

import hmac
import ipaddress
from functools import lru_cache

from fastapi import Request

# Header the website's proxy adds to every API request when the origin lock is on (PROXY_SHARED_SECRET).
PROXY_SECRET_HEADER = "x-origin-secret"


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


def is_health_check(path: str) -> bool:
    """Liveness, readiness and worker checks stay reachable by the host's health probes without the secret."""
    return path == "/api/health" or path.startswith("/api/health/")


def proxy_secret_valid(request: Request) -> bool:
    """True when the origin lock is on and the request carries the shared secret (constant-time comparison)."""
    expected = request.app.state.settings.proxy_shared_secret
    if not expected:
        return False
    supplied = request.headers.get(PROXY_SECRET_HEADER, "")
    return hmac.compare_digest(supplied.encode(), expected.encode())


def client_ip(request: Request) -> str:
    settings = request.app.state.settings
    peer = request.client.host if request.client else "unknown"
    # Behind the origin lock the website's proxy states the visitor's address in its own header. Only a request
    # that proves it came through that proxy is believed; a malformed value falls back to the peer address.
    if settings.proxy_client_ip_header and proxy_secret_valid(request):
        stated = request.headers.get(settings.proxy_client_ip_header, "").split(",")[0].strip()
        try:
            ipaddress.ip_address(stated)
            return stated[:64]
        except ValueError:
            pass
    trusted = settings.trusted_proxies
    if not is_trusted(peer, trusted):
        return peer
    # Walk X-Forwarded-For from the right, skipping our own proxies; the first
    # untrusted hop is the real client. Values left of it can be spoofed.
    forwarded = [h.strip() for h in request.headers.get("x-forwarded-for", "").split(",") if h.strip()]
    for hop in reversed(forwarded):
        if not is_trusted(hop, trusted):
            return hop[:64]
    return peer
