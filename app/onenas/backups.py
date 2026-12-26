"""Backups of OneNAS's own data, made by the backup container (backup/backup.sh).

The web page only reads what that container writes (status in /state, files in /backups) and
asks it for a backup now by leaving a request file. It never runs pg_dump itself."""
import json
import os
import re
import time
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException

STATE_DIR = os.environ.get("STATE_DIR", "/state")
BACKUP_DIR = os.environ.get("BACKUPS_MOUNT", "/backups")
NAME = re.compile(r"^onenas-(\d{4}-\d{2}-\d{2})_(\d{2})(\d{2})\.dump$")

router = APIRouter()


def _read(name):
    try:
        with open(os.path.join(STATE_DIR, name)) as f:
            return f.read()
    except OSError:
        return None


def listing():
    out: list[dict[str, Any]] = []
    try:
        names = os.listdir(BACKUP_DIR)
    except OSError:
        return out
    for n in names:
        m = NAME.match(n)
        if not m:
            continue
        try:
            size = os.stat(os.path.join(BACKUP_DIR, n)).st_size
        except OSError:
            continue
        out.append({"file": n, "day": m.group(1), "time": f"{m.group(2)}:{m.group(3)}", "bytes": size,
                    "env": os.path.exists(os.path.join(BACKUP_DIR, n[:-5] + ".env")),
                    "settings": os.path.exists(os.path.join(BACKUP_DIR, n[:-5] + ".settings.json"))})
    return sorted(out, key=lambda b: b["file"], reverse=True)


def said() -> dict[str, Any] | None:
    """How the last backup went, as the backup service wrote it down (backup.sh, status). For as long as it makes one it
    keeps a file there, and its "running" says so (busy). With that file gone the backup has ended, and how couldn't be
    written down, as on a full disk: taken at its word then, the pages would wait for it for good, and "Back up now" would
    be refused. An older service's "running" says nothing of a file, and is taken at its word as before."""
    busy = os.path.join(STATE_DIR, "backup-busy")
    # (looked for before and after: the service makes the file and then says "running", and says how it ended before
    # it takes the file away)
    before = os.path.exists(busy)
    try:
        status = json.loads(_read("backup-status.json") or "null")
    except ValueError:
        status = None
    if not isinstance(status, dict):
        return None
    if status.pop("busy", None) is True and status.get("state") == "running" and not before and not os.path.exists(busy):
        status.update(state="failed", message="The backup ended, but the backup service couldn't write down how it went. The disk that OneNAS keeps "
                                              "its state on may be full. Look at that, then press Back up now.")
    return status


def info():
    alive = (_read("backup-alive") or "").strip()
    status = said()
    files = listing()
    try:
        verify = json.loads(_read("backup-verify.json") or "null")
    except ValueError:
        verify = None
    return {
        "verify": verify if isinstance(verify, dict) else None,
        "verify_days": int(os.environ["BACKUP_VERIFY_DAYS"]) if os.environ.get("BACKUP_VERIFY_DAYS", "").isdigit() else 30,
        "online": alive.isdigit() and time.time() - int(alive) < 180,
        "status": status,
        "files": files[:30],
        "count": len(files),
        "total_bytes": sum(b["bytes"] for b in files),
        "keep": int(os.environ["BACKUP_KEEP"]) if os.environ.get("BACKUP_KEEP", "").isdigit() else 14,
        "hour": os.environ.get("BACKUP_HOUR", "3"),
        "dir": os.environ.get("BACKUP_DIR", "") or "the backups folder inside OneNAS's folder",
    }


@router.get("/api/backups")
def get_backups():
    return info()


def _ask(name):
    """Leave the backup service a request (backup.sh). It goes by the file being there, and that much can be done on a full disk
    too; the time in it is only for somebody who looks."""
    path = os.path.join(STATE_DIR, name)
    os.makedirs(STATE_DIR, exist_ok=True)
    try:
        with open(path, "w") as f:
            f.write(datetime.now(timezone.utc).isoformat())
    except OSError as e:
        if not os.path.exists(path):
            raise HTTPException(500, f"OneNAS couldn't ask the backup service, as it can't write to the disk it keeps its state on ({e.strerror or e}).") from None


@router.post("/api/backups/verify")
def verify_now():
    """Ask the backup container to restore the newest backup into a scratch database and read it back."""
    st = info()
    if not st["online"]:
        raise HTTPException(409, "The backup service isn't running on the NAS. Run install.sh on the NAS once to add it.")
    if not st["files"]:
        raise HTTPException(409, "There's no backup to check yet.")
    _ask("verify-request")
    return {"ok": True}


@router.post("/api/backups/run")
def run_now():
    st = info()
    if not st["online"]:
        raise HTTPException(409, "The backup service isn't running on the NAS. Run install.sh on the NAS once to add it.")
    if st["status"] and st["status"].get("state") == "running":
        raise HTTPException(409, "A backup is already running.")
    _ask("backup-request")
    return {"ok": True}
