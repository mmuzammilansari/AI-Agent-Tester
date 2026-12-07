"""SSRF guard: make sure a target URL points at a public bot, not at our own server.

SSRF (Server-Side Request Forgery): the user gives us a URL and our server calls it.
Without a check, someone could enter http://169.254.169.254/ (cloud metadata with
secrets), http://localhost:8000/ (our own API) or 192.168.x.x (the host's network),
and use our server to reach things they never could from outside.

Checks, in order:
1. scheme is http or https, there is a host, and no "user:pass@" in the URL
2. the host name resolves, and EVERY address it resolves to is public
3. (in the connector) redirects are never followed, so a public URL can't bounce
   us to a private one

Known limit (documented, fine for v1): DNS can change between our check and the
request ("DNS rebinding"). Pinning the resolved IP would close that gap.
"""
import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit


class UnsafeTargetError(ValueError):
    """The URL is not allowed. The message is safe to show to the user."""


def _is_public(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:   # ::ffff:10.0.0.1
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


async def check_target_url(url: str, allow_local: bool = False) -> list[str]:
    """Raise UnsafeTargetError if the URL may not be called. Returns the resolved IPs."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise UnsafeTargetError("Only http:// and https:// URLs are allowed")
    if parts.username or parts.password:
        raise UnsafeTargetError("URLs with a username or password in them are not allowed")
    host = parts.hostname
    if not host:
        raise UnsafeTargetError("The URL has no host name")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        raise UnsafeTargetError("The URL has an invalid port") from None

    try:
        infos = await asyncio.get_running_loop().getaddrinfo(
            host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise UnsafeTargetError(f"Can't find the host '{host}' (check the URL)") from None

    ips = sorted({info[4][0] for info in infos})
    if allow_local:
        return ips
    for raw in ips:
        ip = ipaddress.ip_address(raw.split("%")[0])     # strip IPv6 zone like %eth0
        if not _is_public(ip):
            raise UnsafeTargetError(
                f"'{host}' points to a private or local address. Only public bots can be "
                "tested (put the bot online, e.g. with ngrok or a free host).")
    return ips
