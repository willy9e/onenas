"""Looking inside the NAS's own recycle folders: list what's there and open a file. Nothing here changes one.

The worker finds and measures the recycle folders (analytics.py) through its read-only view of the volume.
This runs in the web container, which has the main folder and the drives added in Settings → Drives & folders,
and no more. So only recycle folders inside those can be opened; the others are listed with their sizes.

Owner only. Only a recycle folder the last measurement found can be asked for, links are never followed out of
it, and what was in a locked folder isn't shown."""
import json
import mimetypes
import os
import posixpath
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse

from . import accounts, activity, analytics, config, db, delivery, storage

router = APIRouter()
MOST = 2000                # files and folders sent for one folder


def on_disk(conn, folder: str, whole: bool) -> str | None:
    """Where a recycle folder, named by its path on the NAS, is for this container; None when it can't be reached."""
    root = os.path.realpath(config.DATA_ROOT)
    if not whole:                                            # measured from the main folder: already relative to it
        places = [("", "")]
    else:
        places = [(d["path"], d["name"]) for d in storage.configured(conn)]
        if os.environ.get("NAS_ROOT"):
            places.append((storage.host_root(), ""))
    for host, name in places:
        top = host.rstrip("/") + "/" if whole else ""
        if folder.startswith(top):
            full = os.path.join(root, name, folder[len(top):])
            if os.path.realpath(full) == full and os.path.isdir(full):
                return full
    return None


def _state(conn):
    raw = db.get_state(conn, "analytics_recycle")
    return json.loads(raw) if raw else {"folders": [], "root": ""}


def page(conn):
    """What the last measurement found, and which of the folders can be opened."""
    r = analytics.recycle_bins(conn)
    if r:
        for b in r["folders"]:
            b["opens"] = on_disk(conn, b["path"], bool(r["root"])) is not None
    return r


def _find(conn, folder: str, path: str) -> str:
    """The real place of `path` inside the recycle folder `folder`, or 404."""
    if not accounts.runs_it():
        raise HTTPException(403, "Only the owner can see the recycle bin")
    st = _state(conn)
    parts = path.split("/") if path else []
    if folder not in [b["path"] for b in st["folders"]] or "\0" in path or any(p in ("", ".", "..") for p in parts):
        raise HTTPException(404, "It isn't in the recycle bin")
    if analytics.from_locked(folder, path, analytics.locked_too(conn)(folder)):
        raise HTTPException(404, "It isn't in the recycle bin")
    top = on_disk(conn, folder, bool(st["root"]))
    if not top:
        raise HTTPException(404, "OneNAS can't open this recycle folder: it's on a drive that isn't added in Settings → Drives & folders")
    full = os.path.join(top, *parts)
    if os.path.realpath(full) != full or not os.path.exists(full):        # gone, or a link to somewhere else
        raise HTTPException(404, "It isn't in the recycle bin any more")
    return full


@router.get("/api/recycle/list")
def list_inside(folder: str = Query(..., max_length=4000), path: str = Query("", max_length=4000)):
    """One folder inside a recycle folder, straight from the disk: its folders by name, its files largest first."""
    with db.connect() as c:
        full = _find(c, folder, path)
        hidden = analytics.locked_too(c)(folder)
    if not os.path.isdir(full):
        raise HTTPException(404, "That isn't a folder")
    folders: list[dict[str, Any]] = []
    files: list[dict[str, Any]] = []
    try:
        with os.scandir(full) as it:
            for e in it:
                try:
                    st = e.stat(follow_symlinks=False)
                    is_dir, is_file = e.is_dir(follow_symlinks=False), e.is_file(follow_symlinks=False)
                except OSError:
                    continue
                name = os.fsencode(e.name).decode("utf-8", "replace")
                rel = posixpath.join(path, name)
                if not (is_dir or is_file) or analytics.from_locked(folder, rel, hidden):
                    continue
                # a name that isn't text can be shown but not asked for
                (folders if is_dir else files).append({"name": name, "path": rel, "bytes": 0 if is_dir else st.st_size,
                                                       "changed": st.st_mtime, "opens": name == e.name})
    except OSError:
        raise HTTPException(403, "OneNAS isn't allowed to read this folder")
    folders.sort(key=lambda x: x["name"].lower())
    files.sort(key=lambda x: (-x["bytes"], x["name"].lower()))
    return {"folder": folder, "path": path, "folders": folders[:MOST], "files": files[:MOST],
            "more": max(0, len(folders) - MOST) + max(0, len(files) - MOST)}


@router.get("/api/recycle/file")
def open_file(request: Request, folder: str = Query(..., max_length=4000), path: str = Query(..., max_length=4000), download: bool = False):
    with db.connect() as c:
        full = _find(c, folder, path)
    if not os.path.isfile(full):
        raise HTTPException(404, "That isn't a file")
    if not os.access(full, os.R_OK):
        raise HTTPException(403, "OneNAS isn't allowed to read this file")
    activity.log("download", f"Opened {path} (recycle bin)", request, dedupe=600)
    return FileResponse(full, filename=os.path.basename(full), media_type=mimetypes.guess_type(full)[0] or "application/octet-stream",
                        content_disposition_type="attachment" if download else delivery.shown(full),
                        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})
