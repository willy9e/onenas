"""The document reader (Tika) rests while there's nothing to read.

Tika is the one container that sits in memory doing nothing most of the day. When no file has been
sent to it for a while, the web container asks the updater to stop it; the moment a file needs it, it's
started again and the file waits those few seconds (extract.py already waits for a Tika that's away).
Off with READER_RESTS=false. Without the updater nothing is ever stopped.
"""
from __future__ import annotations

import logging
import os
import time

from . import config, db

log = logging.getLogger("onenas.reader")
IDLE = int(os.environ.get("READER_IDLE") or 20 * 60)     # longer than one file may take (15 minutes), so it's never stopped under one
STARTING = 5 * 60                # a busy NAS can need minutes to start it
_said: dict[str, float] = {}


def _say(key: str, every: float) -> None:
    """Note the time in the database, at most once per `every` seconds from this process."""
    now = time.time()
    if now - _said.get(key, 0.0) < every:
        return
    _said[key] = now
    try:
        with db.connect() as c:
            db.set_state(c, key, str(int(now)))
    except Exception as e:
        log.info("couldn't note %s: %s", key, e)


def used() -> None:
    """A file is being read, or just was."""
    _say("reader_used", 60)


def want() -> None:
    """A file needs the reader and it isn't answering: start it if it's resting."""
    _say("reader_wanted", 15)


def _num(conn, key: str) -> float:
    try:
        return float(db.get_state(conn, key) or 0)
    except ValueError:
        return 0.0


def resting(conn) -> bool:
    return db.get_state(conn, "reader_resting") == "1"


def wake(conn) -> bool:
    """System check wants it now: start it if it's resting. True if it's on its way: started just now, or
    in the last few minutes (it isn't resting any more then, but doesn't answer yet either)."""
    if resting(conn):
        if not _ask("start"):
            return False
        now = str(int(time.time()))
        for key, value in (("reader_resting", "0"), ("reader_used", now), ("reader_woken", now)):
            db.set_state(conn, key, value)
        return True
    return time.time() - _num(conn, "reader_woken") < STARTING


def _ask(what: str) -> bool:
    path = os.path.join(config.env("STATE_DIR", "/state"), "reader-request")
    try:
        with open(path + ".tmp", "w") as f:
            f.write(what)
        os.replace(path + ".tmp", path)
        return True
    except OSError as e:
        log.info("couldn't ask the updater to %s the document reader: %s", what, e)
        return False


_began = time.time()


def mind(conn, updater_online: bool) -> str | None:
    """Called now and then in the web container. Returns what it asked for ('stop', 'start') or None."""
    now = time.time()
    if resting(conn):
        if not config.READER_RESTS or _num(conn, "reader_wanted") >= _num(conn, "reader_rested"):
            if _ask("start"):
                db.set_state(conn, "reader_resting", "0")
                db.set_state(conn, "reader_used", str(int(now)))
                db.set_state(conn, "reader_woken", str(int(now)))
                return "start"
        return None
    if not config.READER_RESTS or not updater_online:
        return None
    if now - max(_num(conn, "reader_used"), _num(conn, "reader_wanted"), _began) > IDLE and _ask("stop"):
        db.set_state(conn, "reader_rested", str(int(now) + 1))
        db.set_state(conn, "reader_resting", "1")
        return "stop"
    return None
