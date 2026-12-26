"""Earlier versions of documents.

OneNAS keeps a copy of each version of a document it reads (PDFs, Word, Excel, PowerPoint and the
like, up to VERSIONS_MAX_MB), so when one is changed or damaged the earlier one can be opened or
put back. Copies live in .onenas-versions/ in your NAS folder, stored once per content: the same
file in two places, or a version that comes back, takes the space once. The newest VERSIONS_KEEP
versions of each file are kept.

Runs in the web container, the one that may write to your files.
"""
import logging
import mimetypes
import os
import shutil
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from . import accounts, activity, config, db, delivery, extract, sensitive

log = logging.getLogger("onenas.versions")
router = APIRouter()

KINDS = ("pdf", "document", "spreadsheet", "presentation", "finance")
DIR = ".onenas-versions"          # the scanner skips anything named .onenas-*


def _store():
    return os.path.join(config.DATA_ROOT, DIR, "objects")


def obj_path(h: str, ext: str | None) -> str:
    return os.path.join(_store(), h[:2], h + (ext or ""))


def _kept(h: str, ext: str | None) -> str:
    """Where the kept copy with this checksum is. Copies are named with the ending the file had when they
    were kept, and it can have been renamed to another since (notes.txt to notes.md): then it's the copy
    with this checksum under whichever ending."""
    src = obj_path(h, ext)
    if os.path.isfile(src):
        return src
    d = os.path.dirname(src)
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else ():
        if os.path.splitext(f)[0] == h and os.path.isfile(os.path.join(d, f)):
            return os.path.join(d, f)
    return src


def _save_object(full: str, h: str, ext: str | None) -> bool:
    """Copy the file into the store unless that content is there already. False if the file changed
    while it was copied (it's saved next time round)."""
    dst = obj_path(h, ext)
    if os.path.exists(dst):
        return True
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(dst), prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as out, open(full, "rb") as src:
            shutil.copyfileobj(src, out, 1024 * 1024)
        if extract.file_hash(tmp, os.path.getsize(tmp)) != h:
            os.unlink(tmp)
            return False
        os.replace(tmp, dst)
        return True
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def save_current(conn, it) -> bool:
    """Keep a copy of the file as it is now (it must still match its checksum)."""
    full = os.path.join(config.DATA_ROOT, it["path"])
    if not os.path.isfile(full) or not _save_object(full, it["hash"], it["ext"]):
        return False
    conn.execute("""INSERT INTO file_versions (item_id, hash, size, mtime) VALUES (%s, %s, %s, %s)
                    ON CONFLICT (item_id, hash) DO NOTHING""", (it["id"], it["hash"], it["size"], it["mtime"]))
    return True


def _todo(conn, limit):
    return conn.execute("""SELECT i.id, i.path, i.ext, i.hash, i.size, i.mtime FROM items i
                           WHERE i.kind = ANY(%s) AND i.status = 'done' AND i.hash IS NOT NULL AND i.size BETWEEN 1 AND %s
                             AND NOT EXISTS (SELECT 1 FROM file_versions v WHERE v.item_id = i.id AND v.hash = i.hash)
                           ORDER BY i.id LIMIT %s""", (list(KINDS), config.VERSIONS_MAX_MB * 1024 * 1024, limit)).fetchall()


def prune(conn) -> int:
    """Keep each file's newest VERSIONS_KEEP versions."""
    from . import changes
    if changes.held(conn):
        return 0                                   # damaged saves mustn't push out the good versions
    return conn.execute("""DELETE FROM file_versions v USING (
                               SELECT id, row_number() OVER (PARTITION BY item_id ORDER BY saved_at DESC, id DESC) AS n FROM file_versions
                           ) r WHERE r.id = v.id AND r.n > %s""", (config.VERSIONS_KEEP,)).rowcount


def _not_its_own(conn) -> float:
    """What was kept before this moment isn't this database's to clear (0: it has been here for a month, and all of it is). A new one
    knows of no version. On a new NAS that's what OneNAS starts with, with the files there already, until the backup that knows them is
    put back (movein). And one that was just put back doesn't know what the one before it kept, which can be gone back to."""
    # Its first scan here, or while that's still to come, when a backup was put back (movein.ready)
    if since := db.get_state(conn, "changes_since") or db.get_state(conn, "moved_in_at"):
        at = datetime.fromisoformat(since)
    else:
        at = conn.execute("SELECT coalesce(min(added_at), now()) AS at FROM items").fetchone()["at"]
    return at.timestamp() if at > datetime.now(timezone.utc) - timedelta(days=30) else 0


def collect(conn) -> int:
    """Delete stored copies no version points to any more (their file was deleted, or pruned). A file that's in
    the Trash still has its versions (organize.keep)."""
    root = _store()
    from . import changes
    if not os.path.isdir(root) or changes.held(conn):
        return 0
    # asked in one go: a file on its way into or out of the Trash is in one of the two at any moment
    keep = {r["hash"] for r in conn.execute("""SELECT hash FROM file_versions UNION
                                               SELECT v->>'hash' FROM trash_kept, jsonb_array_elements(linked->'file_versions') v""")}
    n, older = 0, _not_its_own(conn)
    for sub in os.listdir(root):
        d = os.path.join(root, sub)
        for f in os.listdir(d) if os.path.isdir(d) else ():
            if f.startswith(".tmp-") and time.time() - os.path.getmtime(os.path.join(d, f)) < 3600:
                continue
            if os.path.splitext(f)[0] not in keep:
                try:
                    if not f.startswith(".tmp-") and os.path.getmtime(os.path.join(d, f)) < older:
                        continue
                    os.unlink(os.path.join(d, f)); n += 1
                except OSError:
                    pass
    return n


def run_batch(conn, limit=100) -> int:
    if not config.VERSIONS:
        return 0
    n = 0
    for it in _todo(conn, limit):
        try:
            n += save_current(conn, it)
        except OSError as e:
            log.info("couldn't keep a version of %s: %s", it["path"], e)
    if n:
        prune(conn)
    return n


def start(every=120):
    """A thread in the web container: copy new versions, and once a day tidy the store."""
    def run():
        time.sleep(30)
        last_collect = 0.0
        while True:
            try:
                with db.connect() as c:
                    config.refresh(c)
                    from . import tasks
                    n = tasks.run("versions", run_batch, c)
                    if time.time() - last_collect > 24 * 3600:
                        prune(c)
                        collect(c)
                        last_collect = time.time()
                if n:
                    continue
            except Exception as e:
                log.exception("versions: %s", e)
            time.sleep(every)
    threading.Thread(target=run, name="versions", daemon=True).start()


def restore_version(conn, item_id: int, vid: int) -> str:
    """Write version vid over the file. The file as it is now is kept as a version first, so putting
    a version back can be undone: whatever it holds, also what was written since OneNAS last read it
    (the index's checksum is an hour old at times). Only what the bit-rot check found damaged isn't
    kept (it isn't worth keeping): one that can't be read is looked at by that check then and there.
    A file that can't be kept isn't written over."""
    it = conn.execute("SELECT id, path, ext, hash, size, mtime FROM items WHERE id = %s", (item_id,)).fetchone()
    v = conn.execute("SELECT * FROM file_versions WHERE id = %s AND item_id = %s", (vid, item_id)).fetchone()
    if not it or not v:
        raise HTTPException(404, "no such version")
    src = _kept(v["hash"], it["ext"])
    if not os.path.isfile(src):
        raise HTTPException(410, "That version's copy is missing from .onenas-versions")
    full = os.path.join(config.DATA_ROOT, it["path"])
    why = ""
    try:
        kept = _keep_now(conn, it)
    except OSError as e:
        log.info("couldn't keep %s as it is now: %s", it["path"], e)
        why = f" ({e.strerror or e})"
        kept = _unreadable(conn, it)
    if not kept:
        # In words that say what can be done: the version itself opens whatever became of the file.
        raise HTTPException(409, f"The file as it is now couldn't be kept as a version first{why}, so it wasn't changed. "
                                 "You can still open the earlier version and save it under another name")
    from . import intake
    tmp = ""
    try:
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(full), prefix=".onenas-restore-")
        with os.fdopen(fd, "wb") as out, open(src, "rb") as s:
            shutil.copyfileobj(s, out, 1024 * 1024)
        # A temporary file is made for OneNAS alone to read. What's put back belongs to who the file belonged to,
        # with the rights it had (its folder's, when it's gone), so it still opens over the share and in other apps.
        intake.match_owner(tmp, full if os.path.exists(full) else os.path.dirname(full))
        os.replace(tmp, full)
    except OSError as e:
        # No room on the disk, no rights in the folder, a drive that went away. The file itself is as it was: the
        # copy is written beside it and takes its place in one step. Said in words, which both apps show.
        left = _set_aside(tmp, os.path.dirname(src))
        log.warning("couldn't put a version of %s back: %s%s", it["path"], e, f" (what was written of it is still beside it: {left})" if left else "")
        raise HTTPException(500, f"Couldn't put that version back: {e.strerror or e}. The file is as it was.") from e
    st = os.stat(full)
    # It's a version OneNAS kept now: whatever the bit-rot check had found in the file is over. (Before the file's own
    # row: the lists it was left out of, Duplicates', are kept until that changes.)
    conn.execute("UPDATE integrity_issues SET resolved = 'restored', resolved_at = now() WHERE item_id = %s AND resolved IS NULL", (item_id,))
    conn.execute("UPDATE items SET hash = %s, size = %s, mtime = %s, status = 'new' WHERE id = %s",
                 (v["hash"], st.st_size, datetime.fromtimestamp(st.st_mtime, timezone.utc), item_id))
    conn.execute("UPDATE file_versions SET saved_at = now() WHERE id = %s", (vid,))     # it's the newest again
    return it["path"]


def _set_aside(tmp: str, store: str) -> str:
    """The copy that restore_version couldn't finish doesn't stay in the person's folder, where its hidden
    name would keep it out of sight for good: it goes to the store, as one of the unfinished copies that
    collect() clears there. When it can't go there (the store is on another drive, or in another of the
    NAS's shares) it's removed: it's OneNAS's own, made a moment ago, and nobody's file. "" when nothing is
    left in the folder, or its name when it can't be removed either."""
    if not tmp or not os.path.exists(tmp):
        return ""
    name = os.path.basename(tmp)
    try:
        os.rename(tmp, os.path.join(store, name.replace(".onenas-", ".tmp-", 1)))
        return ""
    except OSError:
        pass
    try:
        os.unlink(tmp)
    except OSError:
        return name
    return ""


def _unreadable(conn, it) -> bool:
    """The file couldn't be kept as it is now. Is that because the disk doesn't give it back? Then there's nothing in it
    to keep, and no reason to wait until the bit-rot check comes by in its turn, weeks from now perhaps: it looks at
    this one file now, and what it finds is on Status like anything it finds. Not so a file that was saved since
    OneNAS last read it, one OneNAS may not read, or one whose drive is away: those may be somebody's work."""
    from . import integrity
    if not it["hash"]:
        return False                # never read as it is now: there's nothing to check it against
    try:
        return integrity.check_one(conn, it) == "unreadable"
    except OSError:
        return False


def _keep_now(conn, it) -> bool:
    """Keep what the file holds now as a version, also what was written since OneNAS last read it. True
    when it's kept, or holds nothing worth keeping: it's gone, or it's what the bit-rot check found
    damaged. The document editor's save uses this too (addons/docedit)."""
    from .integrity import _same_stat
    full = os.path.join(config.DATA_ROOT, it["path"])
    try:
        st = os.stat(full)
    except FileNotFoundError:
        return True
    bad = conn.execute("SELECT expected, found FROM integrity_issues WHERE item_id = %s AND resolved IS NULL", (it["id"],)).fetchone()
    try:
        now = extract.file_hash(full, st.st_size)
    except OSError:
        if bad and bad["expected"] == it["hash"] and _same_stat(it, st):
            return True             # not saved again since it was found damaged, and the disk doesn't even give that back now
        raise
    if bad and bad["found"] == now:
        return True
    return save_current(conn, {**it, "hash": now, "size": st.st_size, "mtime": datetime.fromtimestamp(st.st_mtime, timezone.utc)})


def space(conn) -> dict[str, Any]:
    r = conn.execute("""SELECT count(*) AS versions, count(DISTINCT item_id) AS files FROM file_versions""").fetchone()
    b = conn.execute("SELECT coalesce(sum(size), 0) AS bytes FROM (SELECT DISTINCT hash, size FROM file_versions) x").fetchone()
    return {"versions": r["versions"], "files": r["files"], "bytes": int(b["bytes"])}


# ---------------------------------------------------------------- the API
def _item(c, item_id):
    sc, sp = accounts.scope_sql()
    it = c.execute(f"SELECT id, path, name, ext, hash FROM items WHERE id = %s {sc}", (item_id, *sp)).fetchone()
    if not it:
        raise HTTPException(404, "no such file")
    sensitive.check_details(c, item_id)
    return it


@router.get("/api/items/{item_id}/versions")
def list_versions(item_id: int):
    """The kept versions of a file, newest first. current: the file is like this now."""
    with db.connect() as c:
        it = _item(c, item_id)
        rows = c.execute("SELECT id, size, mtime, saved_at, hash FROM file_versions WHERE item_id = %s ORDER BY saved_at DESC, id DESC",
                         (item_id,)).fetchall()
        damaged = c.execute("SELECT 1 FROM integrity_issues WHERE item_id = %s AND resolved IS NULL", (item_id,)).fetchone()
    for r in rows:
        # a damaged file isn't like any kept version any more, so every one can be put back
        r["current"] = r.pop("hash") == it["hash"] and not damaged
    return rows


@router.get("/api/items/{item_id}/versions/{vid}/file")
def open_version(item_id: int, vid: int, request: Request):
    with db.connect() as c:
        it = _item(c, item_id)
        v = c.execute("SELECT hash, saved_at FROM file_versions WHERE id = %s AND item_id = %s", (vid, item_id)).fetchone()
    if not v:
        raise HTTPException(404, "no such version")
    src = _kept(v["hash"], it["ext"])
    it["ext"] = os.path.splitext(src)[1] or None      # what kind of file this version is: as it was kept, not as the file is called now
    if not os.path.isfile(src):
        raise HTTPException(410, "That version's copy is missing")
    stem, ext = os.path.splitext(it["name"])
    # Sent as the kind of file it was kept as, not the kind its name says now: notes.txt can be renamed to
    # notes.html, and its versions would then open as pages of OneNAS's own site and run their scripts.
    # And like any file (open_file), never shown in the browser under a name that says it's a page.
    kept = os.path.splitext(src)[1].lower()
    shown = "inline" if delivery.shown(it["name"]) == delivery.shown("x" + kept) == "inline" else "attachment"
    activity.log("download", f"Opened an earlier version of {it['path']}", request, dedupe=600)
    return delivery.file_reply(request, src, filename=f"{stem} (version from {v['saved_at']:%Y-%m-%d}){ext}",
                               media_type=mimetypes.guess_type("x" + kept)[0] or "application/octet-stream",
                               content_disposition_type=shown, headers={"X-Content-Type-Options": "nosniff"})


@router.post("/api/items/{item_id}/versions/{vid}/restore")
def restore(item_id: int, vid: int, request: Request):
    """Put this version back. The file as it is now is kept as a version too, so this can be undone."""
    with db.connect() as c:
        accounts.need("organize", _item(c, item_id)["path"])
        path = restore_version(c, item_id, vid)
    activity.log("move", f"Put back an earlier version of {path}", request)
    return {"ok": True, "path": path}


@router.get("/api/versions")
def summary():
    """Space the kept versions take."""
    with db.connect() as c:
        out = space(c)
    return {**out, "on": config.VERSIONS, "keep": config.VERSIONS_KEEP, "max_mb": config.VERSIONS_MAX_MB}
