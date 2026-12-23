"""Tailscale, asked through the socket its program listens on (its "LocalAPI", which its own apps use).
It answers whoever runs as the same user as it does, so both containers run as PUID (compose.tailscale.json).

What OneNAS sets up there: a machine named onenas; https on its .ts.net name, passed on to the web
container; http sent to https. Nothing public (Tailscale's Funnel stays off)."""
import http.client
import json
import logging
import os
import socket
import threading
import time
from datetime import datetime
from typing import Any
from urllib.parse import quote

log = logging.getLogger("onenas.remote")
WEB = os.environ.get("REMOTE_WEB", "http://web:8080")         # OneNAS, inside Docker


class Away(Exception):
    """Its container isn't running (yet)."""


class Refused(Exception):
    """It answered, with an error."""


class _Conn(http.client.HTTPConnection):
    def __init__(self, path: str, timeout: float):
        super().__init__("local-tailscaled.sock", timeout=timeout)
        self._path = path

    def connect(self):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(self.timeout)
        s.connect(self._path)
        self.sock = s


def ask(sock: str, method: str, path: str, body: Any = None, timeout: float = 10, raw: bool = False) -> Any:
    c = _Conn(sock, timeout)
    try:
        c.request(method, f"/localapi/v0/{path}", json.dumps(body) if body is not None else None, {"Content-Type": "application/json"} if body is not None else {})
        r = c.getresponse()
        b = r.read()
    except (OSError, http.client.HTTPException) as e:
        raise Away(f"{type(e).__name__}: {e}")
    finally:
        c.close()
    if r.status >= 400:
        text = b.decode(errors="replace").strip()
        try:
            text = json.loads(text).get("error") or text
        except (ValueError, AttributeError):
            pass
        raise Refused(text[:300] or f"HTTP {r.status}")
    if raw:
        return b
    return json.loads(b) if b.strip() else None


# ---------------------------------------------------------------- signing in
_asked: dict[str, float] = {}


def sign_in(sock: str, name: str, server: str) -> None:
    """Ask for a sign-in link; it then shows in the status as AuthURL. At most every 30 seconds."""
    if time.time() - _asked.get(sock, 0) < 30:
        return
    _asked[sock] = time.time()
    p = ask(sock, "GET", "prefs")
    p.pop("Config", None)                     # its keys: never sent back
    # OneNAS only answers there: it takes no names, routes or settings from the network
    p.update(WantRunning=True, LoggedOut=False, Hostname=name, CorpDNS=False, RouteAll=False, ShieldsUp=False)
    if server:
        p["ControlURL"] = server
    ask(sock, "POST", "start", {"UpdatePrefs": p}, timeout=20)
    ask(sock, "POST", "login-interactive", timeout=20)


def rename(sock: str, name: str) -> None:
    ask(sock, "PATCH", "prefs", {"Hostname": name, "HostnameSet": True})


def logout(sock: str) -> None:
    ask(sock, "POST", "logout", timeout=15)


# ---------------------------------------------------------------- what it passes on
def _serve(sock: str, host: str, https: bool) -> None:
    """Pages at its address, set again only when something about it changed (a new name, https turned on)."""
    page = {"Handlers": {"/": {"Proxy": WEB}}}
    if https:
        want = {"TCP": {"443": {"HTTPS": True}, "80": {"HTTP": True}},
                "Web": {f"{host}:443": page, f"{host}:80": {"Handlers": {"/": {"Redirect": f"301:https://{host}${{REQUEST_URI}}"}}}}}
    else:                                     # still private: Tailscale encrypts everything between devices
        want = {"TCP": {"80": {"HTTP": True}}, "Web": {f"{host}:80": page}}
    have = ask(sock, "GET", "serve-config") or {}
    if {k: v for k, v in have.items() if v} != want:
        ask(sock, "POST", "serve-config", want)


_cert: dict[str, str] = {}                    # name -> "getting", "ok" or why not


def _get_cert(sock: str, host: str) -> None:
    """Fetched ahead, so the first visit doesn't wait for it (or fail)."""
    if _cert.get(host) in ("getting", "ok"):
        return
    _cert[host] = "getting"

    def go():
        try:
            ask(sock, "GET", f"cert/{quote(host)}?type=cert", timeout=180, raw=True)
            _cert[host] = "ok"
        except (Away, Refused) as e:
            log.warning("Tailscale couldn't get a certificate for %s: %s", host, e)
            _cert[host] = str(e)
    threading.Thread(target=go, daemon=True).start()


def _https_link(sock: str) -> str:
    """Where the owner turns https on for their network, in one click."""
    try:
        return str((ask(sock, "POST", "query-feature?feature=serve", timeout=15) or {}).get("URL") or "")
    except (Away, Refused):
        return ""


# ---------------------------------------------------------------- how it's doing
def look(sock: str, name: str, server: str) -> dict[str, Any]:
    st = ask(sock, "GET", "status")
    state, me = st.get("BackendState"), st.get("Self") or {}
    if state in ("NoState", "NeedsLogin"):
        url = st.get("AuthURL") or ""
        why = ""
        if not url:
            try:
                sign_in(sock, name, server)
                for _ in range(12):
                    st = ask(sock, "GET", "status?peers=false")
                    if url := st.get("AuthURL") or "":
                        break
                    if st.get("BackendState") not in ("NoState", "NeedsLogin"):
                        break
                    time.sleep(0.5)
            except Refused as e:
                why = str(e)
        if not url and not why and (h := [x for x in st.get("Health") or [] if "logged out" not in x.lower()]):
            why = h[0][:300]
        return {"step": "signin", "link": url, "said": why, "again": bool(me.get("Expired"))}
    if state == "NeedsMachineAuth":
        return {"step": "approve", "link": "https://login.tailscale.com/admin/machines", "said": ""}
    if state != "Running":
        if state == "Stopped":
            ask(sock, "PATCH", "prefs", {"WantRunning": True, "WantRunningSet": True})
        return {"step": "starting", "said": ""}
    host = (me.get("DNSName") or "").rstrip(".")
    https = host in (st.get("CertDomains") or [])
    out: dict[str, Any] = {"step": "on", "said": "", "name": host.split(".")[0], "https": https, "expires": me.get("KeyExpiry"),
                           "network": (st.get("CurrentTailnet") or {}).get("Name") or "", "devices": _devices(st)}
    if not host:
        return {**out, "said": "Turn on MagicDNS in Tailscale's settings (the DNS page), so OneNAS gets a name.", "link": "https://login.tailscale.com/admin/dns"}
    _serve(sock, host, https)
    out["url"] = f"{'https' if https else 'http'}://{host}"
    if https:
        _get_cert(sock, host)
        out["cert"] = _cert.get(host, "")
    else:
        out["https_link"] = _https_link(sock)
    return out


def _devices(st: dict[str, Any]) -> list[dict[str, Any]]:
    users = st.get("User") or {}
    out = []
    for p in (st.get("Peer") or {}).values():
        if not p.get("HostName") or p.get("ShareeNode"):
            continue
        out.append({"name": str(p.get("DNSName") or "").split(".")[0] or str(p["HostName"]), "os": p.get("OS") or "", "online": bool(p.get("Online")),
                    "who": (users.get(str(p.get("UserID"))) or {}).get("DisplayName") or "",
                    "path": "" if not p.get("Active") else "direct" if p.get("CurAddr") else "relayed"})
    return sorted(out, key=lambda d: (not d["online"], str(d["name"]).lower()))[:50]


def when(s: Any) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.year > 2000 else None
    except ValueError:
        return None
