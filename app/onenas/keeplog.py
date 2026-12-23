"""The last warnings and errors from each of OneNAS's processes, kept in the database so that Download
diagnostics (diagnostics.py) can include them: a container's own log can only be read from the NAS's
command line. Nothing is written while nothing goes wrong, and a flood (a million files failing the same
way) keeps only its latest lines and a count of the rest."""
import logging
import threading
from collections import deque

from . import db, tasks

KEEP = 400            # lines kept for each process
_lock = threading.Lock()
_buf: deque[tuple[float, str, str, str]] = deque(maxlen=150)
_dropped = 0
_proc = ""


class _Keep(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        global _dropped
        try:
            text = record.getMessage()
            if record.exc_info and record.exc_info[1] is not None:
                text += f" [{type(record.exc_info[1]).__name__}: {record.exc_info[1]}]"
        except Exception:
            return
        with _lock:
            if len(_buf) == _buf.maxlen:
                _dropped += 1
            _buf.append((record.created, record.levelname, record.name, text[:600]))


def flush() -> None:
    global _dropped
    with _lock:
        if not _buf:
            return
        rows, dropped = list(_buf), _dropped
        _buf.clear()
        _dropped = 0
    if dropped:
        rows.insert(0, (rows[0][0], "WARNING", "onenas.keeplog", f"({dropped} more lines just before this aren't kept)"))
    with db.connect() as c:
        with c.cursor() as cur:
            cur.executemany("INSERT INTO log_lines (at, proc, level, name, text) VALUES (to_timestamp(%s), %s, %s, %s, %s)",
                            [(at, _proc, lv, nm, tx) for at, lv, nm, tx in rows])
        c.execute("DELETE FROM log_lines WHERE proc = %s AND id <= (SELECT id FROM log_lines WHERE proc = %s ORDER BY id DESC OFFSET %s LIMIT 1)",
                  (_proc, _proc, KEEP))


def start(process: str) -> None:
    global _proc
    if _proc:
        return
    _proc = process
    h = _Keep(level=logging.WARNING)
    logging.getLogger().addHandler(h)
    tasks.OFTEN.append(flush)


def recent(conn, per: int = 150) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for p in ("worker", "intake", "web"):
        rows = conn.execute("SELECT at, level, name, text FROM log_lines WHERE proc = %s ORDER BY id DESC LIMIT %s", (p, per)).fetchall()
        out[p] = [f"{r['at'].strftime('%Y-%m-%d %H:%M:%S')} {r['level']} {r['name']}: {r['text']}" for r in reversed(rows)]
    return out

