"""Your files off-site: the folders you choose, copied every night to the same place as OneNAS's
off-site backups (Settings → Backups → Off-site copy), encrypted with the same passphrase. Names
are encrypted too, so the storage company sees neither what's in your files nor what they're called.

There it keeps the current copy (files/current/<folder>) and, for FILES_OFFSITE_DAYS days, each
night's earlier versions and deleted files (files/versions/<date>/<folder>): a file you changed or
deleted by mistake, or one ransomware encrypted, can be got back as it was. After each copy a few
files are read back and compared with the ones here (the restore test).

"Put back" copies a folder from there into _restored/<date>/ on the NAS; nothing of yours is
overwritten. By hand, on any computer with rclone, see README.md → Off-site backup.
"""
import hashlib
import json
import logging
import os
import random
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Body, HTTPException, Request

from . import accounts, activity, config, db, offsite

log = logging.getLogger("onenas.offsite_files")
router = APIRouter()
_lock = threading.Lock()
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CHECK_FILES = 3
CHECK_MAX = 20 * 1024 * 1024


def folders() -> list[str]:
    """The chosen folders that exist."""
    root = os.path.realpath(config.DATA_ROOT)
    out = []
    for f in config.FILES_OFFSITE:
        full = os.path.realpath(os.path.join(root, f))
        if full.startswith(root + os.sep) and os.path.isdir(full):
            out.append(os.path.relpath(full, root))
    return out


def configured() -> bool:
    return offsite.configured() and bool(config.FILES_OFFSITE)


def status(conn):
    try:
        return json.loads(db.get_state(conn, "files_offsite_status") or "null")
    except ValueError:
        return None


def _status(conn, **kw):
    kw["at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    db.set_state(conn, "files_offsite_status", json.dumps(kw))


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def restore_check(fs: list[str]) -> dict:
    """Read a few files back from there and compare them with the ones here."""
    root = config.DATA_ROOT
    pool = []
    for f in fs:
        for dirpath, dirs, names in os.walk(os.path.join(root, f)):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            pool += [os.path.join(dirpath, n) for n in names if not n.startswith(".")]
            if len(pool) > 5000:
                break
    pool = [p for p in pool if os.path.isfile(p) and 0 < os.path.getsize(p) <= CHECK_MAX]
    picked = random.sample(pool, min(CHECK_FILES, len(pool)))
    bad = []
    for p in picked:
        rel = os.path.relpath(p, root)
        got = offsite._rclone(["hashsum", "sha256", "--download", f"files:current/{rel}"], timeout=1800).split()
        if not got or got[0] != _sha(p):
            bad.append(rel)
    return {"ok": not bad, "checked": len(picked), "bad": bad}


def _held(conn) -> str | None:
    """On hold, because lots of files changed at once: the good copies there stay as they are. Says so on the
    page, and gives back what it said; None when a copy may go."""
    from . import changes
    if not changes.held(conn):
        return None
    said = "On hold: a lot of files changed at once. Say it's fine on What changed, and it carries on."
    _status(conn, state="held", message=said, folders=folders())
    return said


def run(conn, force=False) -> bool | None:
    """Copy the chosen folders there (nightly, or now). True when done, False when it failed."""
    if not configured():
        return None
    last = db.get_state(conn, "files_offsite_day")
    today = date.today().isoformat()
    if not force and (last == today or not 1 <= datetime.now().hour <= 6):
        return None
    from . import changes
    if not force:
        changes.watch(conn)
    if _held(conn) or not _lock.acquire(blocking=False):
        return None
    fs = folders()
    try:
        t0 = time.time()
        for i, f in enumerate(fs):
            _status(conn, state="running", message=f"Copying {f} ({i + 1} of {len(fs)})", folders=fs)
            from . import tasks
            with tasks.running("offsite", f):
                offsite._rclone(["sync", os.path.join(config.DATA_ROOT, f), f"files:current/{f}",
                                 "--backup-dir", f"files:versions/{today}/{f}", "--exclude", ".onenas-*/**",
                                 "--exclude", "_to_delete/**"], timeout=24 * 3600)
            tasks.done("offsite", 1)
        gone = prune()
        check = restore_check(fs)
        db.set_state(conn, "files_offsite_day", today)
        msg = f"Copied {len(fs)} folder{'s' if len(fs) != 1 else ''} in {max(1, int(time.time() - t0))} s"
        _status(conn, state="done" if check["ok"] else "failed", message=msg if check["ok"] else
                f"{msg}, but {len(check['bad'])} file(s) read back differently: {', '.join(check['bad'][:3])}",
                folders=fs, versions_removed=gone, check=check)
        activity.log("system", f"Copied {len(fs)} folder(s) off-site", who="")
        if not check["ok"]:
            _alert(conn, "Off-site copy of your files didn't read back the same")
        return check["ok"]
    except Exception as e:
        _status(conn, state="failed", message=str(e)[:300], folders=fs)
        log.warning("off-site file copy failed: %s", e)
        _alert(conn, f"Off-site copy of your files failed: {str(e)[:200]}")
        return False
    finally:
        _lock.release()


def settle(conn):
    """A "running" that nobody is at any more, left by a restart: say so (as offsite.settle does for backups)."""
    if (status(conn) or {}).get("state") != "running" or not _lock.acquire(blocking=False):
        return
    try:
        s = status(conn) or {}               # asked again: one that was just ending has said so by now
        if s.get("state") == "running":
            from . import changes
            again = " It goes on at night, or when you press Copy now." if configured() and not changes.held(conn) else ""
            _status(conn, **{**s, "state": "failed", "message": f"The copy was cut short when OneNAS restarted.{again}"})
    finally:
        _lock.release()


def _alert(conn, text):
    try:
        from . import notify
        if notify.enabled() and "backup" in config.NOTIFY_EVENTS and notify._once(conn, "files_offsite:fail", 24):
            notify.send("Off-site copy problem", text, "#/settings/backups", "backup", "high")
    except Exception:
        pass


def versions() -> list[str]:
    """The nights kept there (newest first)."""
    try:
        out = offsite._rclone(["lsf", "files:versions", "--dirs-only"], timeout=600)
    except RuntimeError:
        return []
    return sorted((d.strip("/") for d in out.split() if DAY.match(d.strip("/"))), reverse=True)


def prune() -> int:
    """Remove nights older than FILES_OFFSITE_DAYS. Returns how many went."""
    cut = (date.today() - timedelta(days=config.FILES_OFFSITE_DAYS)).isoformat()
    n = 0
    for d in versions():
        if d < cut:
            offsite._rclone(["purge", f"files:versions/{d}"], timeout=3600)
            n += 1
    return n


# ---------------------------------------------------------------- Settings → Backups
@router.get("/api/offsite/files")
def get_files():
    with db.connect() as c:
        st = status(c)
    return {"configured": configured(), "destination_ready": offsite.configured(), "folders": config.FILES_OFFSITE,
            "missing": [f for f in config.FILES_OFFSITE if f not in folders()], "days": config.FILES_OFFSITE_DAYS, "status": st}


@router.get("/api/offsite/files/versions")
def list_versions():
    if not configured():
        raise HTTPException(400, "Off-site copies of your files aren't set up")
    try:
        return {"nights": versions()}
    except offsite.Slow as e:
        raise HTTPException(400, str(e))


@router.post("/api/offsite/files/run")
def run_now(request: Request):
    if not configured():
        raise HTTPException(400, "Choose folders and set up where off-site copies go first")
    # run() would start nothing in either case, and by then the answer has said that it's copying
    if _lock.locked():
        raise HTTPException(409, "Your folders are already being copied there. This page shows how it goes.")
    with db.connect() as c:
        if said := _held(c):
            raise HTTPException(409, said)

    def go():
        with db.connect() as c:
            run(c, force=True)
    threading.Thread(target=go, daemon=True).start()
    activity.log("system", "Started copying files off-site", request)
    return {"ok": True}


@router.post("/api/offsite/files/restore")
def restore(request: Request, body: dict = Body(...)):
    """Copy a folder back from there into _restored/<when>/<folder>: the current copy, or a night's
    earlier versions and deleted files."""
    if not accounts.is_owner():
        raise HTTPException(403, "Only the owner can do that")
    if not configured():
        raise HTTPException(400, "Off-site copies of your files aren't set up")
    folder = str(body.get("folder") or "").strip().strip("/")
    night = str(body.get("night") or "current")
    if folder not in config.FILES_OFFSITE or (night != "current" and not DAY.match(night)):
        raise HTTPException(400, "Choose one of the folders copied off-site")
    src = f"files:current/{folder}" if night == "current" else f"files:versions/{night}/{folder}"
    stamp = datetime.now().strftime("%Y-%m-%d %H%M")
    dest = os.path.join(config.DATA_ROOT, "_restored", f"{stamp} {night}", folder)

    def go():
        with db.connect() as c:
            try:
                offsite._rclone(["copy", src, dest], timeout=24 * 3600)
                _status(c, **{**(status(c) or {}), "restored": {"folder": folder, "night": night, "to": os.path.relpath(dest, config.DATA_ROOT), "ok": True}})
            except Exception as e:
                _status(c, **{**(status(c) or {}), "restored": {"folder": folder, "night": night, "ok": False, "error": str(e)[:300]}})
    threading.Thread(target=go, daemon=True).start()
    activity.log("system", f"Started putting back {folder} ({night}) from off-site", request)
    return {"ok": True, "to": os.path.relpath(dest, config.DATA_ROOT)}
