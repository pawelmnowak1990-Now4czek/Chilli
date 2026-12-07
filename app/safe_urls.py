"""Which addresses the server may fetch when it reads a saved link or an RSS feed.

Without this check, a link (or a redirect from a harmless-looking link) could make the server
fetch addresses that only it can reach: the database container, other services on the home
network, or the cloud provider's metadata endpoint (169.254.169.254), and store the answer as a save.
This is called SSRF (server-side request forgery).

The rule: only http and https, and every IP address the host name resolves to must be a public one.
app/fetch.py checks the first address and every redirect target before requesting it.

Known limit: the name is resolved here and then again by httpx when it connects, so a DNS server
that changes its answer between the two (DNS rebinding) could still slip through. For a
single-owner server that only fetches what its owner saves, this check closes the practical cases.
"""

import ipaddress
import socket
from collections.abc import Callable
from urllib.parse import urlsplit

from app.config import settings


class BlockedAddress(Exception):
    """The address is not allowed to be fetched."""


# Returns the IP addresses (as text) for a host name. Replaced in tests, so they need no DNS.
Resolver = Callable[[str], list[str]]


def resolve(host: str) -> list[str]:
    """All IP addresses of `host`, the way the operating system resolves them."""
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as error:
        raise BlockedAddress(f"cannot resolve host: {host}") from error
    # Each entry is (family, type, proto, canonname, sockaddr); the address is sockaddr[0].
    return sorted({str(info[4][0]) for info in infos})


def is_public(address: str) -> bool:
    """Whether an IP address is reachable on the public internet (not private, loopback,
    link-local, reserved...). An IPv6 address that wraps an IPv4 one is judged by the IPv4 one."""
    ip = ipaddress.ip_address(address.split("%")[0])  # "%eth0" = IPv6 zone, not part of the address
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global


def check(url: str, resolver: Resolver | None = None) -> None:
    """Raises BlockedAddress when `url` must not be fetched. Does nothing when
    FETCH_PRIVATE_ADDRESSES is on (then only the scheme is checked)."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise BlockedAddress(f"only http and https can be fetched: {url}")
    host = parts.hostname
    if not host:
        raise BlockedAddress(f"no host in the address: {url}")
    if settings.fetch_private_addresses:
        return
    addresses = (resolver or resolve)(host)
    if not addresses:
        raise BlockedAddress(f"cannot resolve host: {host}")
    for address in addresses:
        if not is_public(address):
            raise BlockedAddress(
                f"{host} points to a private or local address; set FETCH_PRIVATE_ADDRESSES=true "
                "to allow it"
            )
