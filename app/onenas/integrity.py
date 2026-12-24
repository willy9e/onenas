"""The bit-rot check: re-read stored files on a slow schedule and compare them with the checksum
taken when OneNAS first read them.

A file whose size and date are unchanged but whose contents differ was changed without anyone
saving it: a failing disk, a bad cable or memory, or silent corruption. Those are reported on
Status and as an alert, with the good copy offered back when an earlier version has it.

Runs in the worker (which only reads files). Each file is checked every INTEGRITY_DAYS days,
reading at most about READ_MB_S MB a second so it never slows the NAS down. Files over 64 MB are
checksummed in three places (the start, the middle and the end), as when they were first read.
"""
import logging
import os
import time
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from . import activity, config, db, extract

log = logging.getLogger("onenas.integrity")
router = APIRouter()

READ_MB_S = 30
BATCH = 200


def due(conn, limit=BATCH) -> list[dict[str, Any]]:
    """Files due a check: never checked, or not for INTEGRITY_DAYS. Files from before this check
    existed count from when OneNAS first saw them."""
    return conn.execute("""SELECT id, path, size, mtime, hash FROM items
                           WHERE status = 'done' AND hash IS NOT NULL AND size > 0
                             AND coalesce(verified_at, added_at, '2000-01-01') < now() - make_interval(days => %s)
                           ORDER BY coalesce(verified_at, added_at, '2000-01-01'), id LIMIT %s""",
                        (config.INTEGRITY_DAYS, limit)).fetchall()


def _same_stat(it, st) -> bool:
    if st.st_size != it["size"] or it["mtime"] is None:
        return False
    return abs(datetime.fromtimestamp(st.st_mtime, timezone.utc).timestamp() - it["mtime"].timestamp()) < 1.0


def check_one(conn, it) -> str:
    """'ok', 'changed' (an ordinary edit: the scanner reads it again), 'gone', or 'bad'."""
    full = os.path.join(config.DATA_ROOT, it["path"])
    try:
        st = os.stat(full)
    except OSError:
        return "gone"
    if not _same_stat(it, st):
        return "changed"
    try:
        now = extract.file_hash(full, st.st_size)
    except OSError as e:
        log.info("couldn't read %s for the bit-rot check: %s", it["path"], e)
        return "gone"
    if now == it["hash"]:
        conn.execute("UPDATE items SET verified_at = now() WHERE id = %s", (it["id"],))
        return "ok"
    # Same size and date, different contents. Report it once (it stays open until you say).
    if not conn.execute("SELECT 1 FROM integrity_issues WHERE item_id = %s AND resolved IS NULL", (it["id"],)).fetchone():
        conn.execute("INSERT INTO integrity_issues (item_id, path, expected, found, size) VALUES (%s, %s, %s, %s, %s)",
                     (it["id"], it["path"], it["hash"], now, it["size"]))
        log.warning("bit-rot check: %s changed without its date changing", it["path"])
    conn.execute("UPDATE items SET verified_at = now() WHERE id = %s", (it["id"],))
    return "bad"


def run_batch(conn, budget_s=60.0) -> int:
    """Check due files for up to budget_s seconds, pausing so reading stays near READ_MB_S."""
    if config.INTEGRITY_DAYS <= 0:
        return 0
    from . import tasks
    start, read, n = time.time(), 0, 0
    for it in due(conn):
        if time.time() - start > budget_s:
            break
        tasks.note(it["path"])
        check_one(conn, it)
        n += 1
        read += min(it["size"], extract.FULL_HASH_LIMIT if it["size"] <= extract.FULL_HASH_LIMIT else 3 * extract.CHUNK)
        ahead = read / (READ_MB_S * 1024 * 1024) - (time.time() - start)
        if ahead > 0:
            time.sleep(min(ahead, 5))
    if n:
        db.set_state(conn, "integrity_last", datetime.now(timezone.utc).isoformat())
    return n


def loop():
    """The worker's thread for it."""
    time.sleep(120)
    conn = db.connect()
    while True:
        try:
            config.refresh(conn)
            from . import tasks
            n = tasks.run("verify", run_batch, conn)
        except Exception as e:
            log.exception("bit-rot check: %s", e)
            n = 0
            try:
                conn.close()
            except Exception:
                pass
            conn = db.connect()
        time.sleep(30 if n else 600)


def new_issues(conn, since_id: int) -> list[dict[str, Any]]:
    return conn.execute("SELECT id, path FROM integrity_issues WHERE resolved IS NULL AND id > %s ORDER BY id", (since_id,)).fetchall()


# ---------------------------------------------------------------- the API
@router.get("/api/integrity")
def status():
    """How far the check has got, and what it found."""
    with db.connect() as c:
        s = c.execute("""SELECT count(*) AS files,
                                 count(*) FILTER (WHERE verified_at > now() - make_interval(days => %s)) AS checked,
                                 count(*) FILTER (WHERE coalesce(verified_at, added_at, '2000-01-01') < now() - make_interval(days => %s)) AS due
                          FROM items WHERE status = 'done' AND hash IS NOT NULL AND size > 0""",
                      (max(1, config.INTEGRITY_DAYS), max(1, config.INTEGRITY_DAYS))).fetchone()
        issues = c.execute("""SELECT g.id, g.item_id, g.path, g.size, g.found_at,
                                     EXISTS (SELECT 1 FROM file_versions v WHERE v.item_id = g.item_id AND v.hash = g.expected) AS has_good_copy
                              FROM integrity_issues g WHERE g.resolved IS NULL ORDER BY g.found_at DESC LIMIT 500""").fetchall()
        last = db.get_state(c, "integrity_last")
        fixed = c.execute("SELECT count(*) AS n FROM integrity_issues WHERE resolved IS NOT NULL").fetchone()["n"]
    return {"on": config.INTEGRITY_DAYS > 0, "days": config.INTEGRITY_DAYS, "files": s["files"], "checked": s["checked"],
            "due": s["due"], "last": last, "issues": issues, "resolved": fixed}


def _issue(c, iid):
    g = c.execute("SELECT * FROM integrity_issues WHERE id = %s AND resolved IS NULL", (iid,)).fetchone()
    if not g:
        raise HTTPException(404, "no such problem (or it's already sorted out)")
    return g


def _holds(it, found: str) -> str | None:
    """The checksum of what a file holds now, which needn't be what the check `found` in it: it may have been put
    right since, from your own backup. By the old answer the good file would count as a copy of a damaged one.
    None when it was saved again since the index last saw it: then it's read again anyway."""
    full = os.path.join(config.DATA_ROOT, it["path"])
    try:
        st = os.stat(full)
        return extract.file_hash(full, st.st_size) if it["hash"] and _same_stat(it, st) else None
    except OSError:
        return found                    # it can't be read right now


@router.post("/api/integrity/{iid}/accept")
def accept(iid: int, request: Request):
    """It's fine: you changed the file with something that kept its date, or put it right yourself. What it
    holds now is what it's checked against from here on."""
    with db.connect() as c:
        g = _issue(c, iid)
        it = c.execute("SELECT path, size, mtime, hash FROM items WHERE id = %s", (g["item_id"],)).fetchone()
        now = _holds(it, g["found"])
        if now and now != it["hash"]:       # nor does a photo look like it did: it's looked at again (similar)
            c.execute("UPDATE items SET hash = %s, phash = NULL WHERE id = %s", (now, g["item_id"]))
        c.execute("UPDATE integrity_issues SET resolved = 'accepted', resolved_at = now() WHERE id = %s", (iid,))
        # a file's row last: the lists it was left out of (Duplicates') are kept until one of those changes (memo)
        c.execute("UPDATE items SET verified_at = now() WHERE id = %s", (g["item_id"],))
    activity.log("system", f"Marked {g['path']} as changed on purpose", request)
    return {"ok": True}


@router.post("/api/integrity/{iid}/restore")
def restore(iid: int, request: Request):
    """Put back the copy OneNAS kept of the file as it was (an earlier version with the expected contents)."""
    from . import versions
    with db.connect() as c:
        g = _issue(c, iid)
        v = c.execute("SELECT id FROM file_versions WHERE item_id = %s AND hash = %s", (g["item_id"], g["expected"])).fetchone()
        if not v:
            raise HTTPException(409, "OneNAS doesn't have a good copy of this file. Restore it from your own backup.")
        versions.restore_version(c, g["item_id"], v["id"])
        c.execute("UPDATE integrity_issues SET resolved = 'restored', resolved_at = now() WHERE id = %s", (iid,))
        c.execute("UPDATE items SET verified_at = now() WHERE id = %s", (g["item_id"],))        # last, as in accept
    activity.log("system", f"Restored the good copy of {g['path']}", request)
    return {"ok": True}
