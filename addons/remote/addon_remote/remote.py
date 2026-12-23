"""Remote access: which ways are on, what each needs from you, and how each is doing.

Turning one on writes what it needs into state/remote/<name>/ (only its own container has that folder)
and asks the updater to start it (compose.<name>.json); turning it off signs it out, removes the
container and deletes what it was given. The database keeps only which are on, and their addresses.

  private  tailscale              only devices on your own network there can open OneNAS
  public   cloudflare, pangolin   anyone can reach the sign-in page, so two-step sign-in is required
"""
import base64
import json
import logging
import os
import re
import shutil
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import requests
from fastapi import APIRouter, Body, HTTPException

from onenas import addon_services, config, db, setup, twofa

from . import tailscale

log = logging.getLogger("onenas.remote")
router = APIRouter()
KINDS = {"tailscale": "Tailscale", "cloudflare": "Cloudflare Tunnel", "pangolin": "Pangolin"}
PUBLIC = ("cloudflare", "pangolin")
NAME = re.compile(r"[a-z0-9]([a-z0-9-]{0,40}[a-z0-9])?")
CLOUDFLARED = "http://remote-cloudflare:20241"


# ---------------------------------------------------------------- what's kept
def _read(conn) -> dict[str, Any]:
    try:
        v = json.loads(db.get_state(conn, "remote") or "{}")
    except ValueError:
        v = {}
    return {"on": {k: v for k, v in (v.get("on") or {}).items() if k in KINDS}, "before": v.get("before"), "seen": v.get("seen") or {}}


def _write(conn, v: dict[str, Any]) -> None:
    db.set_state(conn, "remote", json.dumps(v))


def turned_on(conn) -> list[str]:
    return sorted(_read(conn)["on"])


def proxies() -> list[str]:
    return [f"remote-{k}" for k in KINDS]


def folder(kind: str) -> Path:
    return Path(config.env("STATE_DIR", "/state")) / "remote" / kind


def sock() -> str:
    return str(folder("tailscale") / "run" / "tailscaled.sock")


def _put(kind: str, files: dict[str, str]) -> None:
    d = folder(kind)
    for x in (d, *([d / "run", d / "data"] if kind == "tailscale" else [])):
        x.mkdir(parents=True, exist_ok=True)
    d.chmod(0o700)
    for name, text in files.items():
        tmp = d / (name + ".new")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp, d / name)


# ---------------------------------------------------------------- what each needs from you
def _bad(msg: str) -> HTTPException:
    return HTTPException(400, msg)


def _url(v: Any, what: str) -> str:
    s = str(v or "").strip().rstrip("/")
    if s and "://" not in s:
        s = "https://" + s
    u = urlsplit(s)
    if s and (u.scheme not in ("http", "https") or not u.hostname or u.username or u.password or re.search(r"[\s'\"\\]", s)):
        raise _bad(f"{what} doesn't look like an address")
    return s


def _name(v: Any) -> str:
    n = str(v or "onenas").strip().lower()
    if not NAME.fullmatch(n):
        raise _bad("A name can have letters, numbers and dashes")
    return n


def _word(text: str, *flags: str) -> str:
    """The value after a flag or NAME= in a command someone pasted whole."""
    for f in flags:
        if m := re.search(rf"(?:^|\s|-e\s*){re.escape(f)}(?:[ =]+)[\"']?([^\s\"']+)", text):
            return m[1]
    return ""


def _prepare(kind: str, b: dict[str, Any]) -> dict[str, Any]:
    """Check what was typed and write it for the container. Returns what may be kept in the database (nothing secret)."""
    if kind == "tailscale":
        v = {"name": _name(b.get("name")), "server": _url(b.get("server"), "The server")}
        _put(kind, {})
        return v
    if kind == "cloudflare":
        # The dashboard shows the token at the end of a command; the whole command is fine too
        for t in re.findall(r"[A-Za-z0-9+/=_-]{60,}", str(b.get("token") or "")):
            try:
                d = json.loads(base64.b64decode(t + "=" * (-len(t) % 4), altchars=b"-_" if "-" in t or "_" in t else None))
            except ValueError:
                continue
            if isinstance(d, dict) and {"a", "t", "s"} <= set(d):
                _put(kind, {"token": t})
                return {}
        raise _bad("That isn't a tunnel token. Copy the command Cloudflare shows when you make the tunnel; the token is the long part at the end.")
    t = str(b.get("command") or "")
    ep = _url(b.get("endpoint") or _word(t, "--endpoint", "PANGOLIN_ENDPOINT"), "The Pangolin address")
    sid = str(b.get("id") or _word(t, "--id", "NEWT_ID", "SITE_ID")).strip()
    secret = str(b.get("secret") or _word(t, "--secret", "NEWT_SECRET", "SITE_SECRET")).strip()
    if not ep or not re.fullmatch(r"[A-Za-z0-9_-]{5,100}", sid) or not re.fullmatch(r"[A-Za-z0-9_-]{16,200}", secret):
        raise _bad("Paste the command Pangolin shows when you add a site, or fill in the address, ID and secret from there")
    _put(kind, {"site.json": json.dumps({"endpoint": ep, "id": sid, "secret": secret})})
    return {"server": ep, "url": _url(b.get("url"), "The address")}


# ---------------------------------------------------------------- how each is doing
def _cloudflare(_v: dict[str, Any]) -> dict[str, Any]:
    try:
        n = int(requests.get(f"{CLOUDFLARED}/ready", timeout=4).json().get("readyConnections") or 0)
    except (requests.RequestException, ValueError, AttributeError):
        return {"step": "starting"}
    if not n:
        return {"step": "error", "said": "It isn't connected to Cloudflare. If this lasts more than a minute, the token may be wrong or the tunnel deleted."}
    hosts = []
    try:
        cfg = requests.get(f"{CLOUDFLARED}/config", timeout=4).json()
        hosts = [r["hostname"] for r in ((cfg.get("config") or cfg).get("ingress") or [])
                 if r.get("hostname") and re.fullmatch(r"http://web:8080/?", str(r.get("service") or ""))]
    except (requests.RequestException, ValueError, AttributeError, TypeError):
        pass
    hosts = [h for h in hosts if "*" not in h]
    return {"step": "on", "url": f"https://{hosts[0]}"} if hosts else {"step": "route"}


def _pangolin(v: dict[str, Any]) -> dict[str, Any]:
    # Its container writes this while it's connected and removes it when it isn't
    if not (folder("pangolin") / "healthy").exists():
        try:
            waited = time.time() - (folder("pangolin") / "site.json").stat().st_mtime
        except OSError:
            waited = 0
        if waited > 120:                 # it connects in seconds when the details are right
            return {"step": "starting", "said": f"Still not connected after {int(waited // 60)} minutes. Check the address, ID and secret against the "
                                                "site's page in Pangolin (a secret is shown only once: make a new one if unsure), then turn this off and on again."}
        return {"step": "starting"}
    return {"step": "on" if v.get("url") else "route", "url": v.get("url") or ""}


def _tailscale(v: dict[str, Any]) -> dict[str, Any]:
    try:
        return tailscale.look(sock(), v.get("name") or "onenas", v.get("server") or "")
    except tailscale.Away:
        return {"step": "starting"}
    except tailscale.Refused as e:
        return {"step": "error", "said": str(e)}


LOOK = {"tailscale": _tailscale, "cloudflare": _cloudflare, "pangolin": _pangolin}


def look(kind: str, v: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"url": "", "said": "", "link": "", **LOOK[kind](v)}
    if out["step"] == "starting":
        s = addon_services.status(f"remote.{kind}")
        if s["error"]:
            out.update(step="error", said=str(s["error"])[-400:])
        elif s["pulling"] or s["waiting"] or not s["applied"]:
            out["step"] = "fetching"
    return out


# ---------------------------------------------------------------- in the background
_last = 0.0


def worker(conn) -> int:
    """Every ten minutes: what's served kept in step with Tailscale (its name can change there), when its
    sign-in ends, and OneNAS's own address in links kept pointing to where it now is."""
    global _last
    if time.time() - _last < 600:
        return 0
    _last = time.time()
    st = _read(conn)
    seen = {}
    for k, v in st["on"].items():
        try:
            r = look(k, v)
        except Exception as e:
            log.info("remote access, %s: %s", k, e)
            continue
        old = (st["seen"].get(k) or {}).get("url")
        seen[k] = {"url": r["url"] or old or "", "expires": r.get("expires"), "step": r["step"]}
        if old and r["url"] and r["url"] != old and config.ONENAS_URL == old:
            _links(conn, r["url"])
    st = _read(conn)                          # it may have been changed meanwhile
    _write(conn, {**st, "seen": {k: v for k, v in seen.items() if k in st["on"]}})
    return 0


def coming_up(conn, days: int, past: int) -> list[dict[str, Any]]:
    """Tailscale signs a machine out after some months, unless you turn that off there."""
    d = tailscale.when((_read(conn)["seen"].get("tailscale") or {}).get("expires"))
    if d is None or not (date.today() - timedelta(days=past) <= d.date() <= date.today() + timedelta(days=days)):
        return []
    return [{"id": None, "title": "Remote access: Tailscale needs you to sign in again", "name": "Tailscale", "expires": d.date(), "source": "remote", "what": "remote",
             "label": "Signs out", "warn_days": 14, "path": "", "link": "#/remote", "icon": "link"}]


def check() -> dict[str, Any]:
    from onenas import selfcheck as sc
    with db.connect() as c:
        on = _read(c)["on"]
    if not on:
        return sc.off("No way in from outside is turned on.", "", "#/remote")
    bad: list[str] = []
    wait: list[str] = []
    good: list[str] = []
    for k, v in on.items():
        r = look(k, v)
        if r["step"] == "on":
            left = (d - datetime.now(timezone.utc)).days if (d := tailscale.when(r.get("expires"))) else 999
            (wait if left < 14 else good).append(f"{KINDS[k]}: {r['url']}" + (f", signs out in {max(left, 0)} days" if left < 14 else ""))
        elif r["step"] == "error":
            bad.append(f"{KINDS[k]}: {r['said'] or 'not connected'}"[:200])
        else:
            wait.append(f"{KINDS[k]} isn't finished setting up")
    if bad:
        return sc.fail("; ".join(bad + wait), "See Remote access for what it's missing.", "#/remote")
    if wait:
        return sc.warn("; ".join(wait + good), "Finish it on the Remote access page.", "#/remote")
    return sc.ok("; ".join(good))


# ---------------------------------------------------------------- on and off
def _links(conn, url: str) -> None:
    setup._save(conn, "onenas_url", url)
    setup._reload(conn)


def _off(conn, kind: str) -> None:
    st = _read(conn)
    if st["on"].pop(kind, None) is None:
        return
    url = (st["seen"].pop(kind, None) or {}).get("url")
    if kind == "tailscale":
        try:
            tailscale.logout(sock())          # the machine leaves your list there, and its key is worthless
        except (tailscale.Away, tailscale.Refused) as e:
            log.info("couldn't sign out of Tailscale: %s", e)
    if url and config.ONENAS_URL == url:
        _links(conn, st["before"] or "")
        st["before"] = None
    _write(conn, st)
    shutil.rmtree(folder(kind), ignore_errors=True)


def removed(conn) -> None:
    for k in list(_read(conn)["on"]):
        _off(conn, k)


def _kind(kind: str) -> str:
    if kind not in KINDS:
        raise HTTPException(404, "No such way in")
    return kind


@router.get("/api/remote")
def state():
    with db.connect() as c:
        st = _read(c)
        rows = []
        for k, name in KINDS.items():
            r: dict[str, Any] = {"kind": k, "name": name, "public": k in PUBLIC, "on": k in st["on"]}
            if r["on"]:
                r.update(look(k, st["on"][k]))
                r["qr"] = twofa.qr_svg(r["link"]) if r["step"] == "signin" and r["link"] else twofa.qr_svg(r["url"]) if r["url"] else None
                old = st["seen"].get(k) or {}
                if r["url"] and (old.get("url") != r["url"] or old.get("expires") != r.get("expires")):
                    if old.get("url") and config.ONENAS_URL == old["url"]:
                        _links(c, r["url"])
                    st["seen"][k] = {"url": r["url"], "expires": r.get("expires"), "step": r["step"]}
                    _write(c, st)
            rows.append(r)
    return {"ways": rows, "links": config.ONENAS_URL, "twofa": bool(config.AUTH["totp"])}


@router.post("/api/remote/links")
def links(body: dict = Body(...)):
    """Use one of these addresses in alerts and share links."""
    kind = _kind(str(body.get("kind") or ""))
    with db.connect() as c:
        st = _read(c)
        url = (st["seen"].get(kind) or {}).get("url")
        if kind not in st["on"] or not url:
            raise HTTPException(409, "That one has no address yet")
        if config.ONENAS_URL not in [x.get("url") for x in st["seen"].values()]:
            st["before"] = config.ONENAS_URL
        _write(c, st)
        _links(c, url)
    return {"ok": True}


@router.post("/api/remote/tailscale/name")
def name(body: dict = Body(...)):
    n = _name(body.get("name"))
    with db.connect() as c:
        st = _read(c)
        if "tailscale" not in st["on"]:
            raise HTTPException(409, "Tailscale isn't on")
        try:
            tailscale.rename(sock(), n)
        except (tailscale.Away, tailscale.Refused) as e:
            raise HTTPException(502, f"Tailscale didn't take the name: {e}")
        st["on"]["tailscale"]["name"] = n
        _write(c, st)
    return {"ok": True}


@router.post("/api/remote/{kind}/on")
def turn_on(kind: str, body: dict = Body(default={})):
    _kind(kind)
    if kind in PUBLIC and not config.AUTH["totp"]:
        raise HTTPException(409, "Anyone on the internet could try your password there. Turn on two-step sign-in first (Settings → Security).")
    with db.connect() as c:
        st = _read(c)
        if kind in st["on"]:
            raise HTTPException(409, "It's already on. Turn it off first to set it up another way.")
        if addon_services.status(f"remote.{kind}")["applied"]:       # its last container would keep the old settings
            raise HTTPException(409, "It's still being turned off. Try again in a few seconds.")
        v = _prepare(kind, body or {})
        st["on"][kind] = v
        _write(c, st)
        addon_services.request(c)
    return {"ok": True}


@router.post("/api/remote/{kind}/off")
def turn_off(kind: str):
    _kind(kind)
    with db.connect() as c:
        _off(c, kind)
        addon_services.request(c)
    return {"ok": True}
