"""The bit-rot check: re-read stored files on a slow schedule and compare them with the checksum
taken when OneNAS first read them.

A file whose size and date are unchanged but whose contents differ was changed without anyone
saving it: a failing disk, a bad cable or memory, or silent corruption. So was one that's there
and that the disk doesn't give back any more. Those are reported on Status and as an alert, with
the good copy offered back when an earlier version has it.

Runs in the worker (which only reads files). Each file is checked every INTEGRITY_DAYS days,
reading at most about READ_MB_S MB a second so it never slows the NAS down. Files over 64 MB are
checksummed in three places (the start, the middle and the end), as when they were first read.
"""
import errno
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
UNREAD = ""             # what a problem says was `found` in a file that couldn't be read at all: nobody knows what it holds
_silent: dict[tuple[int, str], float] = {}      # the drives that didn't answer, and when that was (_drive_answers)


def _due(conn) -> tuple[str, list[Any]]:
    """For a query on items: is due a check, and the values that takes. Never checked, or not for INTEGRITY_DAYS; files
    from before this check existed count from when OneNAS first saw them. One that couldn't be checked at its last try
    (it's gone, it was saved since, it can't be read), or didn't match, waits a day for the next: it isn't checked, so
    it stays due, and would be first in line each round, ahead of all that can be. The files of a drive that isn't
    there right now aren't tried at all until it's back: the scan keeps them too."""
    from . import locked, storage
    away = storage.offline(conn)
    return ("""status = 'done' AND hash IS NOT NULL AND size > 0
               AND coalesce(verified_at, added_at, '2000-01-01') < now() - make_interval(days => %s)
               AND coalesce(verify_tried, '2000-01-01') < now() - interval '1 day'""" + "".join(" AND path NOT LIKE %s" for _ in away),
            [max(1, config.INTEGRITY_DAYS), *(locked._like(a) for a in away)])


def due(conn, limit=BATCH) -> list[dict[str, Any]]:
    """Files due a check, the longest unchecked first."""
    which, values = _due(conn)
    return conn.execute(f"""SELECT id, path, size, mtime, hash FROM items WHERE {which}
                            ORDER BY coalesce(verified_at, added_at, '2000-01-01'), id LIMIT %s""", (*values, limit)).fetchall()


def left(conn) -> int:
    """How many files are due a check (for Tasks)."""
    which, values = _due(conn)
    return conn.execute(f"SELECT count(*) AS n FROM items WHERE {which}", values).fetchone()["n"]


def _same_stat(it, st) -> bool:
    if st.st_size != it["size"] or it["mtime"] is None:
        return False
    return abs(datetime.fromtimestamp(st.st_mtime, timezone.utc).timestamp() - it["mtime"].timestamp()) < 1.0


def _from_disk(f, n: int) -> bytes:
    """A file's first bytes, read from the disk and not from the NAS's memory, as far as that can be asked for."""
    drop = getattr(os, "posix_fadvise", None)                   # Linux has it, and not for every kind of drive
    try:
        if drop:
            drop(f.fileno(), 0, n, getattr(os, "POSIX_FADV_DONTNEED", 4))
    except OSError:
        pass
    return f.read(n)


def _drive_answers(conn, it, st) -> bool:
    """After a file couldn't be read: does the drive it's on still give other files back? A drive that's pulled out
    while OneNAS runs, or a share that goes away, can look for days as if all its folders and files were there, and
    reading any of them fails, just as with a damaged file. So a few others are read again. First of its own top
    folder, which can be a drive by itself; then, as all of a small folder can be damaged, one of each other folder
    on the same drive. Those that gave trouble themselves come last, but they do count: the day after, that's all of
    a drive that's gone. False when none can be read: then it isn't this file. True too when there's no other to try."""
    from . import locked
    top = it["path"].split("/", 1)[0] if "/" in it["path"] else ""
    if time.time() - _silent.get((st.st_dev, top), 0) < 600:   # found out for the file before this one
        return False
    silent = False
    for others in ("""SELECT path FROM items WHERE id <> %s AND size > 0 AND path LIKE %s
                      ORDER BY verify_tried NULLS FIRST, verified_at DESC NULLS LAST, id LIMIT 30""",
                   """SELECT DISTINCT ON (split_part(path, '/', 1)) path FROM items WHERE id <> %s AND size > 0 AND path NOT LIKE %s
                      ORDER BY split_part(path, '/', 1), verify_tried NULLS FIRST, verified_at DESC NULLS LAST, id"""):
        tried = 0
        for r in conn.execute(others, (it["id"], locked._like(top) if top else "%")).fetchall():
            full = os.path.join(config.DATA_ROOT, r["path"])
            try:
                if os.stat(full).st_dev != st.st_dev:
                    continue                    # on another drive
                with open(full, "rb", buffering=0) as f:
                    if _from_disk(f, 64 * 1024):
                        return True
                continue                        # empty by now, which says nothing
            except (FileNotFoundError, PermissionError):
                continue                        # deleted since the last scan, or not OneNAS's to read: nor does that
            except OSError:
                pass
            tried += 1
            if tried >= 3:
                break
        silent = silent or tried > 0
    if silent:
        _silent[(st.st_dev, top)] = time.time()
    return not silent


def _read(conn, it, full, st) -> str | None:
    """The file's checksum now. UNREAD when it's there and the disk doesn't give it back, at two tries: a cable that
    sits loose makes one fail. None when it couldn't be read and that says nothing about the file itself: its drive
    was pulled out in the middle of this, OneNAS may not read it any more, or it's on a share and in use there."""
    for _ in range(2):
        try:
            return extract.file_hash(full, st.st_size)
        except OSError as e:
            log.info("couldn't read %s for the bit-rot check: %s", it["path"], e)
            try:
                there = _same_stat(it, os.stat(full))
            except OSError:
                there = False
            if not there or isinstance(e, PermissionError) or e.errno in (errno.EBUSY, errno.ETXTBSY) or not _drive_answers(conn, it, st):
                return None
    return UNREAD


def _later(conn, it, said: str) -> str:
    """It couldn't be checked now, or isn't what it should be: it's looked at again in a day (_due)."""
    conn.execute("UPDATE items SET verify_tried = now() WHERE id = %s", (it["id"],))
    return said


def check_one(conn, it) -> str:
    """'ok', 'changed' (an ordinary edit: the scanner reads it again), 'gone', 'bad' (it changed without its date
    changing) or 'unreadable' (it's there, and the disk doesn't give it back)."""
    full = os.path.join(config.DATA_ROOT, it["path"])
    try:
        st = os.stat(full)
    except OSError:
        return _later(conn, it, "gone")
    if not _same_stat(it, st):
        return _later(conn, it, "changed")
    now = _read(conn, it, full, st)
    was = conn.execute("SELECT id, expected, found FROM integrity_issues WHERE item_id = %s AND resolved IS NULL", (it["id"],)).fetchone()
    if not now:
        # It isn't checked, and is tried again in a day. One that's there and can't be read is a problem like one that
        # changed: reported once, and open until it reads again or its good copy is put back.
        if now == UNREAD and not was:
            conn.execute("INSERT INTO integrity_issues (item_id, path, expected, found, size) VALUES (%s, %s, %s, %s, %s)",
                         (it["id"], it["path"], it["hash"], UNREAD, it["size"]))
            log.warning("bit-rot check: %s is there and the disk doesn't give it back", it["path"])
        return _later(conn, it, "gone" if now is None else "unreadable")        # its row last, as in accept
    if now == it["hash"]:
        # A problem is over when the file is what it was again: put right from a backup with its date kept, or the disk
        # gives it back. Not when it was only saved anew since, so that the index has what's in it now: that can be the
        # damage under another date, and whether it's fine is for a person to say.
        if was and (was["found"] == UNREAD or was["expected"] == now):
            conn.execute("UPDATE integrity_issues SET resolved = 'sound', resolved_at = now() WHERE id = %s", (was["id"],))
            activity.log("system", f"The bit-rot check found {it['path']} as it should be again", conn=conn, who="")
        conn.execute("UPDATE items SET verified_at = now(), verify_tried = NULL WHERE id = %s", (it["id"],))      # its row last, as in accept
        return "ok"
    # Same size and date, different contents. Report it once (it stays open until you say).
    if not was:
        conn.execute("INSERT INTO integrity_issues (item_id, path, expected, found, size) VALUES (%s, %s, %s, %s, %s)",
                     (it["id"], it["path"], it["hash"], now, it["size"]))
        log.warning("bit-rot check: %s changed without its date changing", it["path"])
    elif was["found"] == UNREAD:                # it reads again, and isn't what it was
        conn.execute("UPDATE integrity_issues SET found = %s WHERE id = %s", (now, was["id"]))
    return _later(conn, it, "bad")              # it isn't checked while it's damaged: looked at again tomorrow, it may have been put right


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
    conn = db.reconnect()
    while True:
        try:
            config.refresh(conn)
            from . import tasks
            n = tasks.run("verify", run_batch, conn)
        except Exception as e:
            log.exception("bit-rot check: %s", e)
            n = 0
            conn = db.reconnect(conn)
        time.sleep(30 if n else 600)


def new_issues(conn, since_id: int) -> list[dict[str, Any]]:
    return conn.execute("SELECT id, path, found FROM integrity_issues WHERE resolved IS NULL AND id > %s ORDER BY id", (since_id,)).fetchall()


def alerts(new: list[dict[str, Any]]) -> list[tuple[str, str, str, str, str]]:
    """What's told of these new problems (new_issues): of the files that changed, and of those that can't be read."""
    out = []
    for unread in (False, True):
        rows = [g for g in new if (g["found"] == UNREAD) == unread]
        if not rows:
            continue
        what = rows[0]["path"] if len(rows) == 1 else f"{len(rows)} files, starting with {rows[0]['path']}"
        if unread:
            out.append(("A file can't be read", f"{what}{' is' if len(rows) == 1 else ', are'} there but can't be read: the disk gives an error "
                        "instead. That's a sign of a failing disk. See Status.", "#/status", "disk", "high"))
        else:
            out.append(("A file changed by itself", f"{what} changed without being saved (same size and date). "
                        "That's a sign of a failing disk or memory. See Status.", "#/status", "disk", "high"))
    return out


# ---------------------------------------------------------------- the API
@router.get("/api/integrity")
def status():
    """How far the check has got, and what it found."""
    with db.connect() as c:
        which, values = _due(c)
        s = c.execute(f"""SELECT count(*) AS files,
                                  count(*) FILTER (WHERE verified_at > now() - make_interval(days => %s)) AS checked,
                                  count(*) FILTER (WHERE {which}) AS due
                           FROM items WHERE status = 'done' AND hash IS NOT NULL AND size > 0""",
                      (max(1, config.INTEGRITY_DAYS), *values)).fetchone()
        # unreadable: the file is there and the disk doesn't give it back (the others changed without their date changing)
        issues = c.execute("""SELECT g.id, g.item_id, g.path, g.size, g.found_at, g.found = %s AS unreadable,
                                     EXISTS (SELECT 1 FROM file_versions v WHERE v.item_id = g.item_id AND v.hash = g.expected) AS has_good_copy
                              FROM integrity_issues g WHERE g.resolved IS NULL ORDER BY g.found_at DESC LIMIT 500""", (UNREAD,)).fetchall()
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
    holds now is what it's checked against from here on. Not a file that still can't be read: nobody knows what
    that holds, and settled it would be a good copy again for Duplicates."""
    with db.connect() as c:
        g = _issue(c, iid)
        it = c.execute("SELECT path, size, mtime, hash FROM items WHERE id = %s", (g["item_id"],)).fetchone()
        now = _holds(it, g["found"])
        if now == UNREAD:
            raise HTTPException(409, "This file still can't be read, so it can't be taken as it is. Put a good copy in its place, from your "
                                     "own backup if OneNAS has none: the problem goes by itself once the file can be read again.")
        if now and now != it["hash"]:       # nor does a photo look like it did: it's looked at again (similar)
            c.execute("UPDATE items SET hash = %s, phash = NULL WHERE id = %s", (now, g["item_id"]))
        c.execute("UPDATE integrity_issues SET resolved = 'accepted', resolved_at = now() WHERE id = %s", (iid,))
        # a file's row last: the lists it was left out of (Duplicates') are kept until one of those changes (memo)
        c.execute("UPDATE items SET verified_at = now(), verify_tried = NULL WHERE id = %s", (g["item_id"],))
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
        c.execute("UPDATE items SET verified_at = now(), verify_tried = NULL WHERE id = %s", (g["item_id"],))      # last, as in accept
    activity.log("system", f"Restored the good copy of {g['path']}", request)
    return {"ok": True}
