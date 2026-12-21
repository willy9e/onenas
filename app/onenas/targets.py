"""Checks for addresses typed into the setup page's "Test" buttons.

The tests are meant to reach other machines on your network (Ollama, Immich, a mail server), so
private addresses are fine. Two things are not:
- sending a saved key or password to an address other than the one it was saved for, because
  then one request could deliver it to any server;
- cloud "metadata" addresses (169.254.x.x and friends), which hand out credentials on some hosts.
"""
import ipaddress
import socket
from urllib.parse import urlsplit

METADATA_HOSTS = {"metadata.google.internal", "metadata", "instance-data", "instance-data.ec2.internal"}


class BadTarget(ValueError):
    pass


def _host(url_or_host):
    s = str(url_or_host or "").strip()
    if "://" in s:
        p = urlsplit(s)
        if p.scheme not in ("http", "https"):
            raise BadTarget("Use an address that starts with http:// or https://")
        if p.username or p.password:
            raise BadTarget("Leave the user name and password out of the address")
        return (p.hostname or "").lower()
    return s.lower().strip("[]")


def check(url_or_host):
    """Raise BadTarget unless the address is one the tests may contact."""
    host = _host(url_or_host)
    if not host:
        raise BadTarget("Enter an address first")
    if host in METADATA_HOSTS:
        raise BadTarget("That address isn't allowed")
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError):
        return          # can't resolve: the test itself will say it couldn't connect
    for info in infos:
        ip = ipaddress.ip_address(str(info[4][0]).split("%")[0])
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified or (
                ip.version == 6 and ip.ipv4_mapped and ip.ipv4_mapped.is_link_local):
            raise BadTarget("That address isn't allowed")


def same(a, b):
    """Whether two addresses point at the same server (scheme, host and port)."""
    def norm(u):
        p = urlsplit(str(u or "").strip().rstrip("/"))
        port = p.port or {"http": 80, "https": 443}.get(p.scheme)
        return (p.scheme, (p.hostname or "").lower(), port)
    return bool(a and b) and norm(a) == norm(b)
