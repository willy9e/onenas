"""Checks for addresses typed into the setup page's "Test" buttons.

The tests are meant to reach other machines on your network (Ollama, Immich, a mail server), so
private addresses are fine. Two things are not:
- sending a saved key or password to an address other than the one it was saved for, because
  then one request could deliver it to any server;
- cloud "metadata" addresses (169.254.x.x and friends), which hand out credentials on some hosts.
"""
import ipaddress
import re
import socket
from urllib.parse import urlsplit

METADATA_HOSTS = {"metadata.google.internal", "metadata", "instance-data", "instance-data.ec2.internal"}


class BadTarget(ValueError):
    pass


def _web(s):
    """Whether it's meant for the address of a web server, whole or not, and not for a mail server's name."""
    return "://" in s or s.lower().startswith(("http:", "https:", "/"))


def _parts(url):
    """The scheme, host and port of an address. A ValueError when it can't be one: "http://[nas", "http://nas:abc"."""
    p = urlsplit(str(url or "").strip().rstrip("/"))
    return p.scheme, (p.hostname or "").lower(), p.port or {"http": 80, "https": 443}.get(p.scheme)


def _host(s):
    if not _web(s):
        return s.lower().strip("[]")
    scheme, host, _ = _parts(s)
    if "://" not in s or re.search(r"\s", s):
        raise ValueError("not an address")
    if scheme not in ("http", "https"):
        raise BadTarget("Use an address that starts with http:// or https://")
    if urlsplit(s).username or urlsplit(s).password:
        raise BadTarget("Leave the user name and password out of the address")
    return host


def can_be(url):
    """Whether this can be a web server's address at all. Nothing is looked up and nothing is asked there, so it's for
    an address that is being saved, as check() is for one that's asked right away. "http:/nas", "htp://nas",
    "http://nas:abc", "http://my nas" and "http://192.168.1..20" can't be reached on any network."""
    try:
        scheme, host, _ = _parts(url)
        host.encode("idna")             # what looking it up begins with: no two dots in a row, no part of more than 63 letters
    except ValueError:
        return False
    return bool(host) and scheme in ("http", "https") and not re.search(r"\s", host)


def check(url_or_host):
    """Raise BadTarget unless the address is one the tests may contact."""
    s = str(url_or_host or "").strip()
    try:
        host = _host(s)
        if not host:
            raise BadTarget("Enter an address first")
        if host in METADATA_HOSTS:
            raise BadTarget("That address isn't allowed")
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return          # can't resolve: the test itself will say it couldn't connect
    except BadTarget:
        raise
    except ValueError:  # it can't be one on any network: "http://nas:abc", "http://192.168.1..20"
        raise BadTarget("That isn't an address OneNAS can use. It should look like " + ("http://192.168.1.20:11434" if _web(s) else "imap.gmail.com")) from None
    for info in infos:
        ip = ipaddress.ip_address(str(info[4][0]).split("%")[0])
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified or (
                ip.version == 6 and ip.ipv4_mapped and ip.ipv4_mapped.is_link_local):
            raise BadTarget("That address isn't allowed")


def same(a, b):
    """Whether two addresses point at the same server (scheme, host and port)."""
    try:
        one, other = _parts(a), _parts(b)
    except ValueError:          # not an address, so not the one a key was saved for either
        return False
    return bool(one[1]) and one == other
