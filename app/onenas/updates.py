"""Check GitHub for new OneNAS versions and hand updates to the updater container.

The web app never touches Docker itself: it writes a request file into the shared
state folder, and the small `updater` container (which has the Docker socket) fetches
that git tag and rebuilds the web + worker containers.
"""
import json
import os
import re
import time
from datetime import datetime, timezone

import requests
from fastapi import APIRouter, Body, HTTPException

from . import __version__, config, db

router = APIRouter()
STATE_DIR = os.environ.get("STATE_DIR", "/state")
TAG_RE = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")


def ver(tag):
    m = TAG_RE.fullmatch(str(tag or ""))
    return tuple(int(x) for x in m.groups()) if m else None


def _headers(raw=False):
    h = {"Accept": "application/vnd.github.raw" if raw else "application/vnd.github+json", "User-Agent": "OneNAS"}
    if config.GITHUB_TOKEN:
        h["Authorization"] = f"Bearer {config.GITHUB_TOKEN}"
    return h


def _raw(repo, path, ref):
    r = requests.get(f"{config.GITHUB_API}/repos/{repo}/contents/{path}", params={"ref": ref},
                     headers=_headers(raw=True), timeout=15)
    return r


def changelog_since(repo, ref, current):
    """The CHANGELOG sections newer than the running version."""
    try:
        r = _raw(repo, "CHANGELOG.md", ref)
        r.raise_for_status()
    except requests.RequestException:
        return ""
    out = []
    for sec in r.text.split("\n## ")[1:]:
        v = ver(sec.split(" ", 1)[0].strip())
        if v and v > ver(current):
            out.append("## " + sec.strip())
    return "\n\n".join(out)[:8000]


def due(conn, now=None):
    """Whether the automatic check should run: never when it's off, else once per period since the
    last check (kept in the database, so restarts don't check again early)."""
    every = config.UPDATE_EVERY.get(config.UPDATE_CHECK)
    if not every:
        return False
    last = db.get_state(conn, "update_checked")
    try:
        last = datetime.fromisoformat(last).timestamp() if last else 0
    except ValueError:
        last = 0
    return (now if now is not None else time.time()) - last >= every


def check(conn):
    """A release is a commit on the update branch whose app/onenas/__init__.py has a higher version."""
    repo, branch = config.UPDATE_REPO, config.UPDATE_BRANCH
    now = datetime.now(timezone.utc).isoformat()
    if not repo:
        return {"ok": False, "message": "No update source is set."}
    try:
        c = requests.get(f"{config.GITHUB_API}/repos/{repo}/commits/{branch}", headers=_headers(), timeout=15)
        if c.status_code in (401, 403, 404, 422):
            msg = ("GitHub refused the request. For a private repo, add a token that can read it."
                   if not config.GITHUB_TOKEN else "GitHub refused the token, or the repo/branch doesn't exist.")
            db.set_state(conn, "update_error", msg)
            return {"ok": False, "message": msg}
        c.raise_for_status()
        sha = c.json()["sha"]
        v = _raw(repo, "app/onenas/__init__.py", sha)
        v.raise_for_status()
    except requests.RequestException as e:
        db.set_state(conn, "update_error", f"Couldn't reach GitHub ({type(e).__name__})")
        return {"ok": False, "message": "Couldn't reach GitHub."}
    except UnicodeError:                                      # the token goes in a header, which takes plain letters only
        msg = "The GitHub token has a character in it that can't be in a token. Copy it again, all of it."
        db.set_state(conn, "update_error", msg)
        return {"ok": False, "message": msg}
    m = re.search(r'__version__\s*=\s*"([^"]+)"', v.text)
    latest = "v" + m.group(1) if m and ver(m.group(1)) else ""
    if latest and ver(latest) > ver(__version__):
        # A version is merged a few minutes before it's published (its tag, which add-ons are downloaded
        # from). Offered in between, an update would come without its add-ons. So: not until the tag is there.
        try:
            t = requests.get(f"{config.GITHUB_API}/repos/{repo}/git/ref/tags/{latest}", headers=_headers(), timeout=15)
        except requests.RequestException:
            t = None
        if t is None or t.status_code == 404:
            db.set_state(conn, "update_checked", now)
            db.set_state(conn, "update_error", "")
            return {"ok": True, "latest": db.get_state(conn, "update_latest") or "", "message": f"{latest} is being published. Check again in a few minutes."}
    notes = changelog_since(repo, sha, __version__) if latest and ver(latest) > ver(__version__) else ""
    for k, val in (("update_latest", latest), ("update_sha", sha), ("update_notes", notes),
                   ("update_checked", now), ("update_error", "")):
        db.set_state(conn, k, val)
    return {"ok": True, "latest": latest}


def _read(name):
    try:
        with open(os.path.join(STATE_DIR, name)) as f:
            return f.read()
    except OSError:
        return None


def info(conn):
    latest = db.get_state(conn, "update_latest") or ""
    alive = _read("updater-alive")
    try:
        status = json.loads(_read("update-status.json") or "null")
    except ValueError:
        status = None
    # A finished update for another version is left over from an older install (for example one
    # from before a reinstall): showing it next to the installed version would contradict it.
    if isinstance(status, dict) and status.get("state") == "done" and \
            str(status.get("tag") or "").lstrip("v") not in ("", __version__):
        status = None
    log = (_read("update.log") or "")[-20000:]
    return {
        "current": __version__, "latest": latest,
        "available": bool(ver(latest) and ver(latest) > ver(__version__)),
        "notes": db.get_state(conn, "update_notes") or "", "checked": db.get_state(conn, "update_checked"),
        "error": db.get_state(conn, "update_error") or "",
        # an older updater doesn't say it's alive while it's busy with the system tools
        "updater_online": bool(alive and alive.strip().isdigit() and time.time() - int(alive.strip()) < 120) or system_info()["state"] == "running",
        "status": status, "log": log,
        "repo": config.UPDATE_REPO, "branch": config.UPDATE_BRANCH, "auto_check": config.UPDATE_CHECK,
        "deployed": (_read("deployed-version") or "").strip(), "system": system_info(),
    }


# ---------------------------------------------------------------- the system tools inside the images
def _stamp(name):
    v = (_read(name) or "").strip()
    return datetime.fromtimestamp(int(v), timezone.utc).isoformat() if v.isdigit() else None


def system_info():
    """The monthly refresh of ffmpeg, LibreOffice and the rest (updater/updater.sh does it)."""
    try:
        st = json.loads(_read("system-refresh.json") or "{}")
    except ValueError:
        st = {}
    st = st if isinstance(st, dict) else {}
    try:
        old = time.time() - datetime.fromisoformat(str(st.get("at")).replace("Z", "+00:00")).timestamp()
    except ValueError:
        old = 0
    if st.get("state") == "running" and old > 3 * 3600:        # the NAS was turned off in the middle
        st.update(state="failed", message="It stopped partway. OneNAS kept what it had; try it again.")
    waiting = os.path.exists(os.path.join(STATE_DIR, "system-refresh-now"))
    return {"auto": not os.path.exists(os.path.join(STATE_DIR, "system-refresh-off")), "done": _stamp("system-refreshed"),
            "state": "queued" if waiting else st.get("state"), "message": str(st.get("message") or ""), "at": st.get("at")}


def busy() -> str:
    """The long job of its own that the updater is at, or about to start ('' when there's none). Whatever else it's asked
    for waits until that's through."""
    try:
        status = json.loads(_read("update-status.json") or "null")
    except ValueError:
        status = None
    if isinstance(status, dict) and status.get("state") in ("queued", "running"):
        return "an update of OneNAS"
    if system_info()["state"] in ("queued", "running"):
        return "the refresh of the system tools"
    if (_read("chip-status") or "").strip() == "building":
        return "building the worker for the graphics chip"
    return "downloading an add-on's server" if (_read("addons-pulling") or "").strip() else ""


@router.post("/api/updates/system")
def system(body: dict = Body(default={})):
    """{auto: true|false} turns the monthly refresh on or off; {now: true} asks for one."""
    os.makedirs(STATE_DIR, exist_ok=True)
    off = os.path.join(STATE_DIR, "system-refresh-off")
    if isinstance(body.get("auto"), bool):
        if body["auto"]:
            if os.path.exists(off):
                os.unlink(off)
        else:
            open(off, "w").close()
    if body.get("now"):
        with db.connect() as c:
            st = info(c)
        if not st["updater_online"]:
            raise HTTPException(409, "The updater isn't running on the NAS. Run install.sh on the NAS once to add it.")
        if (st["status"] or {}).get("state") in ("queued", "running") or st["system"]["state"] in ("queued", "running"):
            raise HTTPException(409, "An update or a refresh is already running.")
        open(os.path.join(STATE_DIR, "system-refresh-now"), "w").close()
    return system_info()


@router.post("/api/updates/restart")
def restart():
    """Restart OneNAS itself (its pages, worker and inbox; not the database, and not other apps on the NAS).
    The updater does it, since a container can't restart its own group."""
    from . import activity
    with db.connect() as c:
        st = info(c)
        if not st["updater_online"]:
            raise HTTPException(409, "The updater isn't running, so OneNAS can't restart itself from here. On the NAS, in OneNAS's folder: docker compose restart web worker intake")
        if (st["status"] or {}).get("state") in ("queued", "running") or st["system"]["state"] in ("queued", "running"):
            raise HTTPException(409, "An update or a refresh is running: it restarts OneNAS itself when it's done.")
        if job := busy():
            raise HTTPException(409, f"The updater is busy with {job}. Try again when it's done.")
        activity.log("system", "Restarted OneNAS from Settings", conn=c)
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(os.path.join(STATE_DIR, "restart-request"), "w") as f:
        f.write(str(int(time.time())))
    return {"ok": True}


@router.get("/api/updates")
def get_updates():
    with db.connect() as c:
        return info(c)


@router.post("/api/updates/check")
def check_now():
    with db.connect() as c:
        r = check(c)
        out = info(c)
    out["check"] = r
    return out


@router.post("/api/updates/apply")
def apply(body: dict = Body(default={})):
    with db.connect() as c:
        st = info(c)
    tag = st["latest"]
    with db.connect() as c:
        sha = db.get_state(c, "update_sha") or ""
    if not ver(tag) or not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise HTTPException(400, "No version to install. Check for updates first.")
    if not st["updater_online"]:
        raise HTTPException(409, "The updater isn't running on the NAS. Run install.sh on the NAS once to add it.")
    if st["status"] and st["status"].get("state") == "running":
        raise HTTPException(409, "An update is already running.")
    os.makedirs(STATE_DIR, exist_ok=True)
    path = os.path.join(STATE_DIR, "update-request.json")
    fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"tag": tag, "sha": sha, "repo": config.UPDATE_REPO, "branch": config.UPDATE_BRANCH,
                   "token": config.GITHUB_TOKEN or ""}, f)
    os.replace(path + ".tmp", path)
    with open(os.path.join(STATE_DIR, "update-status.json"), "w") as f:
        json.dump({"state": "queued", "tag": tag, "message": f"Waiting for the updater to start {tag}",
                   "at": datetime.now(timezone.utc).isoformat()}, f)
    return {"ok": True, "tag": tag}
