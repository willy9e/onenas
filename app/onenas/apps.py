"""Apps: every Docker container on the NAS (Immich, Tailscale, Home Assistant, OneNAS's own), whether
it's running and healthy, how long since it started and how often it restarted, its CPU and
memory, and whether a newer image is published for its tag. You can restart one (except the
updater) or read its recent log.

The web container has no Docker access. The updater container, which has it for updates, writes
what it sees to /state/apps every minute (and checks the registries once a day), and carries out
restart and log requests left in /state/apps-request.json, one at a time. While nobody has OneNAS open it looks every ten minutes instead (asking
Docker for every container's use costs a little each time): _wanted() tells it someone's looking.
"""
import json
import os
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from . import accounts, activity, updates

router = APIRouter()
STATE_DIR = os.environ.get("STATE_DIR", "/state")
NAME = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")


def _dir() -> str:
    return os.path.join(STATE_DIR, "apps")


def _lines(name: str) -> list[dict[str, Any]]:
    try:
        with open(os.path.join(_dir(), name)) as f:
            out = []
            for line in f:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        continue
            return out
    except OSError:
        return []


def _read(name: str) -> str | None:
    try:
        with open(os.path.join(_dir(), name)) as f:
            return f.read().strip()
    except OSError:
        return None


def _since(iso: str | None) -> float | None:
    """Docker's "2026-12-21T20:14:59.123456789Z" as a timestamp."""
    try:
        return datetime.fromisoformat(str(iso)[:19] + "+00:00").timestamp()
    except (ValueError, TypeError):
        return None


def _num(s: str) -> float | None:
    m = re.match(r"([\d.]+)", str(s or ""))
    return float(m.group(1)) if m else None


_wanted_at = 0.0


def _wanted() -> None:
    global _wanted_at
    if time.time() - _wanted_at < 60:
        return
    _wanted_at = time.time()
    try:
        with open(os.path.join(STATE_DIR, "apps-wanted"), "w") as f:
            f.write(str(int(_wanted_at)))
    except OSError:
        pass


def listing() -> dict[str, Any]:
    _wanted()
    alive = (_read_state("updater-alive") or "")
    online = alive.isdigit() and time.time() - int(alive) < 120
    stats = {s.get("Name"): s for s in _lines("stats.jsonl")}
    images = {i.get("id"): i for i in _lines("images.jsonl")}
    remote = {r.get("ref"): r.get("digest") for r in _lines("remote.jsonl")}
    apps = []
    for c in _lines("containers.jsonl"):
        name = str(c.get("name") or "").lstrip("/")
        st = stats.get(name, {})
        img = images.get(str(c.get("image_id") or ""), {})
        ref = c.get("image") or ""
        newer = None
        want = remote.get(ref)
        if want and img.get("digests"):
            newer = not any(str(d).endswith(str(want)) for d in img["digests"])
        ports = sorted({f"{b.get('HostPort')}→{k.split('/')[0]}" for k, v in (c.get("ports") or {}).items() for b in (v or []) if b.get("HostPort")})
        started = _since(c.get("started"))
        apps.append({"name": name, "image": ref, "state": c.get("state") or "", "health": c.get("health"),
                     "up_since": c.get("started") if c.get("state") == "running" else None,
                     "up_seconds": int(time.time() - started) if started and c.get("state") == "running" else None,
                     "restarts": int(c.get("restarts") or 0), "exit_code": c.get("exit_code"),
                     "project": c.get("project") or "", "service": c.get("service") or "", "ports": ports,
                     "cpu": _num(str(st.get("CPUPerc") or "")), "mem": st.get("MemUsage", "").split(" / ")[0] or None, "mem_pct": _num(str(st.get("MemPerc") or "")),
                     "update": newer, "built_here": "onenas" in ref or ref.startswith("sha256:"),
                     "can_restart": "updater" not in name})
    rank = {"running": 0, "restarting": 1, "paused": 2, "exited": 3, "created": 4, "dead": 5}
    apps.sort(key=lambda a: (a["project"] or "~", rank.get(str(a["state"]), 9), a["name"]))
    problems = [a["name"] for a in apps if a["state"] in ("exited", "dead", "restarting") and (a["exit_code"] or a["state"] != "exited")
                or a["health"] == "unhealthy"]
    return {"online": online, "apps": apps, "checked": _read("checked"), "updates_checked": _read("remote-checked"),
            "problems": problems, "updates": [a["name"] for a in apps if a["update"]]}


def _read_state(name: str) -> str | None:
    try:
        with open(os.path.join(STATE_DIR, name)) as f:
            return f.read().strip()
    except OSError:
        return None


_asking = threading.Lock()         # one request is written at a time (the web app is one process)
WAIT = 10.0                        # seconds a request waits for the updater to take the one before it


def _ask(action: str, name: str) -> None:
    if not accounts.is_owner():
        raise HTTPException(403, "Only the owner can do that")
    if not NAME.fullmatch(name):
        raise HTTPException(400, "bad name")
    lst = listing()
    if not lst["online"]:
        raise HTTPException(409, "The updater isn't running, and it's what reaches Docker. Run install.sh on the NAS to add it.")
    if job := updates.busy():                  # the app would restart once that's through: many minutes after it was asked for
        raise HTTPException(409, f"The updater is busy with {job}. Try again when it's done.")
    app = next((a for a in lst["apps"] if a["name"] == name), None)
    if not app:
        raise HTTPException(404, "No such app")
    if action == "restart" and not app["can_restart"]:
        raise HTTPException(400, "The updater can't restart itself")
    # One request at a time. The updater takes this one file once in each turn of its loop: about every
    # five seconds when it has nothing else to do, longer apart when it has (an app that takes its time to
    # stop, a registry that doesn't answer). A request written before the last one was taken took its place, and the first
    # was never carried out, though the page had said "Restarting…". So this one waits for the last to
    # be taken, and says so when that takes too long.
    req = os.path.join(STATE_DIR, "apps-request.json")
    until = time.monotonic() + WAIT
    mine = _asking.acquire(timeout=WAIT)
    try:
        while mine and os.path.exists(req) and time.monotonic() < until:
            time.sleep(0.25)
        if not mine or os.path.exists(req):
            raise HTTPException(409, "The updater is still busy with the last request. Try again in a minute.")
        tmp = req + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"action": action, "name": name, "at": time.time()}, f)
        os.replace(tmp, req)
    finally:
        if mine:
            _asking.release()


@router.get("/api/apps")
def get_apps():
    return listing()


@router.post("/api/apps/refresh")
def refresh():
    with open(os.path.join(STATE_DIR, "apps-refresh"), "w") as f:
        f.write("1")
    return {"ok": True}


@router.post("/api/apps/{name}/restart")
def restart(name: str, request: Request):
    _ask("restart", name)
    activity.log("system", f"Restarted the app {name}", request)
    return {"ok": True}


@router.post("/api/apps/{name}/logs")
def ask_logs(name: str):
    _ask("logs", name)
    try:
        os.unlink(os.path.join(_dir(), "logs", f"{name}.txt"))
    except OSError:
        pass
    return {"ok": True}


@router.get("/api/apps/{name}/logs")
def get_logs(name: str):
    if not accounts.is_owner():
        raise HTTPException(403, "Only the owner can read logs")
    if not NAME.fullmatch(name):
        raise HTTPException(400, "bad name")
    p = os.path.join(_dir(), "logs", f"{name}.txt")
    try:
        with open(p, errors="replace") as f:
            text = f.read()[-200_000:]
        return {"ready": True, "text": text, "at": datetime.fromtimestamp(os.path.getmtime(p), timezone.utc).isoformat(timespec="seconds")}
    except OSError:
        return {"ready": False, "text": "", "at": None}
