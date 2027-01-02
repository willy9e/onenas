"""Keeping background work out of the way of the person using Nasby.

- The worker runs at a lower CPU priority and idle disk priority (lower_priority()), so a page
  never waits behind a scan, AI tagging or a LibreOffice thumbnail.
- The web app notes when someone is using the page (seen()); heavy background steps call
  wait_while_busy() first and hold off for a little while someone is clicking around.
- Thumbnails are made ahead of time while it's quiet (thumbs_ahead()), newest files first, so a
  folder or the photo timeline opens with its pictures ready instead of making each on first view.
  The film strips of videos (strips_ahead()) follow the thumbnails.
"""
from __future__ import annotations

import ctypes
import logging
import os
import platform
import time

from . import db

log = logging.getLogger("nasby.background")

BUSY_FOR = 20           # seconds after the last click that count as "someone is using it"
_last_seen = 0.0


def lower_priority() -> None:
    """Lower this process's CPU priority, and make its disk reads wait for everyone else's."""
    try:
        os.nice(10)
    except OSError:
        pass
    # ioprio_set(IOPRIO_WHO_PROCESS, 0, IOPRIO_CLASS_IDLE << 13)
    nr = {"x86_64": 251, "aarch64": 30, "arm64": 30}.get(platform.machine())
    if nr is None:
        return
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.syscall(nr, 1, 0, 3 << 13) != 0:
            log.info("idle disk priority not available (errno %s)", ctypes.get_errno())
    except Exception as e:
        log.info("idle disk priority not available: %s", e)


def seen(conn=None) -> None:
    """The page was used just now (called by the web app for requests from the page). Written at
    most every 10 seconds."""
    global _last_seen
    now = time.time()
    if now - _last_seen < 10:
        return
    _last_seen = now
    try:
        if conn is not None:
            db.set_state(conn, "ui_seen", str(int(now)))
        else:
            with db.connect() as c:
                db.set_state(c, "ui_seen", str(int(now)))
    except Exception:
        pass


def busy(conn) -> bool:
    try:
        return time.time() - float(db.get_state(conn, "ui_seen") or 0) < BUSY_FOR
    except (TypeError, ValueError):
        return False


def wait_while_busy(conn, most: float = 60) -> None:
    """Hold off (up to `most` seconds) while someone is using the page."""
    end = time.time() + most
    from . import tasks
    with tasks.holding():
        while time.time() < end and busy(conn):
            time.sleep(3)


# ---------------------------------------------------------------- thumbnails ahead of time
BATCH = 24


def thumbs_ahead(conn) -> int:
    """Make the next few missing thumbnails: files added since the last pass first, then on down
    through older ones. Returns how many files it went through (0 when there's nothing left to do)."""
    from . import thumbs
    if not os.access(thumbs.CACHE_DIR, os.W_OK):
        return 0
    newest = conn.execute("SELECT coalesce(max(id), 0) AS m FROM items").fetchone()["m"]
    if db.get_state(conn, "thumbs_ahead_top") is None:      # first run: from the newest file down
        db.set_state(conn, "thumbs_ahead_top", str(newest))
        db.set_state(conn, "thumbs_ahead_low", str(newest + 1))
    top = int(db.get_state(conn, "thumbs_ahead_top") or 0)
    low = db.get_state(conn, "thumbs_ahead_low")
    exts = thumbs.thumb_exts()
    cols = "id, path, ext, mtime, kind, title, left(text_content, 6000) AS text"
    if newest > top:
        rows = conn.execute(f"SELECT {cols} FROM items WHERE id > %s AND ext = ANY(%s) AND status <> 'error' "
                            "ORDER BY id LIMIT %s", (top, exts, BATCH)).fetchall()
        next_top = rows[-1]["id"] if rows else newest
        _make(rows)
        db.set_state(conn, "thumbs_ahead_top", str(next_top))
        return len(rows)
    lo = int(low or 0)
    if lo <= 1:
        return 0
    rows = conn.execute(f"SELECT {cols} FROM items WHERE id < %s AND ext = ANY(%s) AND status <> 'error' "
                        "ORDER BY id DESC LIMIT %s", (lo, exts, BATCH)).fetchall()
    db.set_state(conn, "thumbs_ahead_low", str(rows[-1]["id"] if rows else 0))
    _make(rows)
    return len(rows)


def _make(rows) -> int:
    from . import tasks, thumbs
    made = 0
    for r in rows:
        tasks.note(r["path"])
        if thumbs.cached(r) is None and thumbs.get(r):
            made += 1
    return made


# ---------------------------------------------------------------- film strips ahead of time
def _converting(folder: str) -> bool:
    """A video is being turned into something the browser plays right now: one folder for each (player.py)."""
    try:
        # pieces arrive every few seconds while it converts; a folder left by a restart or a paused movie is quiet
        return any(time.time() - os.path.getmtime(os.path.join(folder, n)) < 120 for n in os.listdir(folder))
    except OSError:
        return False


def _thumbs_left(conn) -> bool:
    top = db.get_state(conn, "thumbs_ahead_top")
    if top is None or int(db.get_state(conn, "thumbs_ahead_low") or 0) > 1:
        return True
    return conn.execute("SELECT coalesce(max(id), 0) AS m FROM items").fetchone()["m"] > int(top)


def strips_ahead(conn) -> int:
    """Make the film strip of the next video (strips.py), in the order of thumbs_ahead() and behind it,
    and once a day clear the strips of files that are gone. Returns 1 if it went through a video."""
    from . import player, strips, thumbs
    if not os.access(thumbs.CACHE_DIR, os.W_OK):
        return 0
    if time.time() - float(db.get_state(conn, "strips_swept") or 0) > 24 * 3600:
        strips.sweep(conn)
        db.set_state(conn, "strips_swept", str(int(time.time())))
    if _converting(player.DIR) or _thumbs_left(conn):
        return 0
    newest = conn.execute("SELECT coalesce(max(id), 0) AS m FROM items").fetchone()["m"]
    if db.get_state(conn, "strips_ahead_top") is None:
        db.set_state(conn, "strips_ahead_top", str(newest))
        db.set_state(conn, "strips_ahead_low", str(newest + 1))
    top = int(db.get_state(conn, "strips_ahead_top") or 0)
    cols = "SELECT id, path, ext, mtime, kind FROM items WHERE kind = 'video' AND status <> 'error'"
    if newest > top:
        row = conn.execute(f"{cols} AND id > %s ORDER BY id LIMIT 1", (top,)).fetchone()
        db.set_state(conn, "strips_ahead_top", str(row["id"] if row else newest))
    else:
        low = int(db.get_state(conn, "strips_ahead_low") or 0)
        if low <= 1:
            return 0
        row = conn.execute(f"{cols} AND id < %s ORDER BY id DESC LIMIT 1", (low,)).fetchone()
        db.set_state(conn, "strips_ahead_low", str(row["id"] if row else 0))
    if not row:
        return 0
    from . import tasks
    tasks.note(row["path"])
    strips.make(row)
    return 1
