"""Who's really asking, when a request comes through a proxy.

Everyone who comes in through one (the Remote access add-on's containers, or a reverse proxy of your
own) would otherwise look like the same address, the proxy's: five wrong passwords from one person
would lock out all of them, and the activity log couldn't tell them apart. The proxy says who it is
in X-Forwarded-For. Anyone can send that header, so it's believed only from a proxy OneNAS knows:
an add-on's own container, or an address in ONENAS_TRUSTED_PROXIES (.env).
"""
import ipaddress
import logging
import socket
import time
from typing import Any

from . import config

log = logging.getLogger("onenas.clients")
IP = ipaddress.IPv4Address | ipaddress.IPv6Address
_found: tuple[float, frozenset[IP]] = (0.0, frozenset())


def _ip(s: str) -> IP | None:
    try:
        a = ipaddress.ip_address(s.strip().split("%")[0])
    except ValueError:
        return None
    return (a.ipv4_mapped or a) if isinstance(a, ipaddress.IPv6Address) else a


def networks(text: str | None):
    out = []
    for part in (text or "").replace(",", " ").split():
        try:
            out.append(ipaddress.ip_network(part, strict=False))
        except ValueError:
            log.warning("ONENAS_TRUSTED_PROXIES: %s isn't an address or a network", part)
    return out


NETWORKS = networks(config.env("ONENAS_TRUSTED_PROXIES"))


def stale() -> bool:
    return time.time() - _found[0] > 60


def refresh() -> None:
    """The addresses the add-ons' own proxies have now (they change when a container is made again)."""
    global _found
    from . import addons
    ips = set()
    for names in addons.call_all("proxies"):
        for n in names:
            try:
                ips |= {a for i in socket.getaddrinfo(n, None) if (a := _ip(str(i[4][0])))}
            except OSError:
                pass                                # it isn't running
    _found = (time.time(), frozenset(ips))


def trusted(a: IP | None) -> bool:
    return a is not None and (a in _found[1] or any(a in n for n in NETWORKS))


def forwarded(scope: Any) -> str:
    """The X-Forwarded-For header, or nothing (most requests: then there's nothing to look up)."""
    return ",".join(v.decode("latin-1") for k, v in scope.get("headers") or [] if k == b"x-forwarded-for")


def real(scope: Any, header: str) -> Any:
    """The request with its sender's own address. Read from the right: each proxy adds whoever it heard
    from at the end, so what stands before the first address we don't trust could be made up."""
    peer = scope.get("client")
    if not peer or not trusted(_ip(peer[0])):
        return scope
    for part in reversed(header.split(",")):
        a = _ip(part)
        if a is None:
            break
        if not trusted(a):
            return {**scope, "client": (str(a), 0)}
    return scope
