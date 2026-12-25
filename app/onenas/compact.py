"""Compact database (System check). Removing files from the index (a volume taken out, a folder left
out, the NAS's own folders that an older version indexed) leaves their room inside the database's files:
it's used again for new rows, but the files on disk never get smaller by themselves. Compacting rewrites
the two tables that hold nearly all of it. The worker does it, since nothing can read a table while it's
being rewritten and the pages would otherwise hang on one request for minutes."""
import json
import logging
import time
from datetime import datetime, timezone
from typing import Any

import psycopg
from fastapi import APIRouter, HTTPException, Request

from . import accounts, activity, db, tasks

log = logging.getLogger("onenas.compact")
router = APIRouter()
TABLES = ("items", "file_events")
WORTH = 500 * 1024 * 1024         # say so on System check from half a gigabyte of empty room that's also half the table
SOME = 100 * 1024 * 1024          # from here the button is there, without a warning
_half: dict[str, Any] = {}        # a run that a table being read held up: the tables still to do, and the size it began with


# What a table's rows and its long texts take on disk. The widths in pg_stats don't count long texts: those are
# in a table of their own (TOAST), four pieces to a page. Its count is -1 until it's been looked at.
ROWS = """SELECT pg_relation_size(c.oid) AS heap, pg_total_relation_size(c.oid) AS total, greatest(c.reltuples, 0) AS n,
                 coalesce(pg_relation_size(t.oid), 0) AS long, coalesce(t.reltuples, -1) AS pieces,
                 (SELECT coalesce(sum(avg_width * (1 - null_frac)), 0) FROM pg_stats WHERE schemaname = 'public' AND tablename = c.relname) AS width
          FROM pg_class c LEFT JOIN pg_class t ON t.oid = c.reltoastrelid WHERE c.oid = %s::regclass"""
# Its indexes, with the average width of what each one holds
INDEXES = """SELECT i.relname AS name, m.amname AS kind, pg_relation_size(i.oid) AS size, greatest(least(i.reltuples, c.reltuples), 0) AS n,
                    bool_or(o.opcname = 'gin_trgm_ops') AS trigrams, bool_and(s.avg_width IS NOT NULL) AS known,
                    coalesce(sum(s.avg_width * (1 - s.null_frac)), 0) AS width
             FROM pg_index x JOIN pg_class i ON i.oid = x.indexrelid JOIN pg_class c ON c.oid = x.indrelid JOIN pg_am m ON m.oid = i.relam
                  JOIN pg_opclass o ON o.oid = x.indclass[0]
                  CROSS JOIN LATERAL unnest(x.indkey::int2[]) WITH ORDINALITY AS k(col, pos)
                  LEFT JOIN pg_attribute a ON a.attrelid = CASE WHEN k.col = 0 THEN i.oid ELSE c.oid END AND a.attnum = CASE WHEN k.col = 0 THEN k.pos ELSE k.col END
                  LEFT JOIN pg_stats s ON s.schemaname = 'public' AND s.tablename = CASE WHEN k.col = 0 THEN i.relname ELSE c.relname END AND s.attname = a.attname
             WHERE c.oid = %s::regclass GROUP BY 1, 2, 3, 4"""


def _index_room(x: dict[str, Any]) -> int:
    """About how much of an index is empty room. One in use is never packed full, so it counts from twice what
    it needs. The word and meaning indexes can't be worked out from the statistics: nothing is claimed for them."""
    n, width = float(x["n"]), float(x["width"])
    if not x["known"]:
        return 0
    if x["kind"] == "btree":
        needs = n * (width + 24) / 0.9
    elif x["trigrams"]:
        needs = n * (width + 4) * 6              # a few bytes for every three letters in a row
    else:
        return 0
    return max(0, int(x["size"] - needs)) if x["size"] >= 2 * needs else 0


def look(conn) -> dict[str, Any]:
    """Sizes, and about how much of each table and its indexes is empty room: what the rows would take (their
    count and average widths, from the database's own statistics) against what's on disk. It errs on the low side."""
    tables: list[dict[str, Any]] = []
    for t in TABLES:
        r = conn.execute(ROWS, (t,)).fetchone()
        free = 0
        if float(r["width"]) > 0:
            rows = int(r["heap"] - float(r["n"]) * (float(r["width"]) + 32) * 1.15)
            free += rows if rows >= 0.2 * int(r["heap"]) else 0
        if float(r["pieces"]) >= 0:
            long = int(r["long"] - float(r["pieces"]) * 2100)
            free += long if long >= 0.2 * int(r["long"]) else 0
        free += sum(_index_room(x) for x in conn.execute(INDEXES, (t,)).fetchall())
        tables.append({"name": t, "size": int(r["total"]), "free": free if free >= max(1_000_000, 0.1 * int(r["total"])) else 0})
    try:
        last = json.loads(db.get_state(conn, "compacted") or "null")
    except ValueError:
        last = None
    free = sum(x["free"] for x in tables)
    return {"size": int(conn.execute("SELECT pg_database_size(current_database()) AS b").fetchone()["b"]), "tables": tables, "free": free,
            "worth": free >= WORTH and free >= 0.5 * sum(x["size"] for x in tables), "running": db.get_state(conn, "compact_requested") == "1", "last": last}


def _size(conn) -> int:
    return int(conn.execute("SELECT pg_database_size(current_database()) AS b").fetchone()["b"])


def _rewrite(conn, table: str) -> bool:
    """Write the table anew, or say that something is reading it for long: a backup keeps every table open until it's
    done. That isn't waited for, since every page that needs the table would wait behind this until then."""
    for _ in range(20):
        try:
            with conn.transaction():
                conn.execute(f"LOCK TABLE {table} IN ACCESS EXCLUSIVE MODE NOWAIT")
            conn.execute("SET lock_timeout = '2s'")             # somebody may have come in between
            conn.execute(f"VACUUM (FULL) {table}")
            break
        except psycopg.errors.LockNotAvailable:
            time.sleep(0.1)                                     # a page has it for a moment
        finally:
            conn.execute("RESET lock_timeout")
    else:
        return False
    conn.execute(f"ANALYZE {table}")
    return True


def run(conn) -> None:
    """In the worker, when asked. What a backup holds up stays asked for, and the worker's next round goes on with it."""
    at, held_up = time.time(), False
    todo = _half.pop("todo", None) or list(TABLES)
    before = _half.pop("before", None) or _size(conn)
    try:
        while todo:
            tasks.beat()
            if not _rewrite(conn, todo[0]):
                _half.update(todo=todo, before=before)
                held_up = True
                return
            todo = todo[1:]
        after = _size(conn)
        db.set_state(conn, "compacted", json.dumps({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "before": before, "after": after,
                                                    "seconds": round(time.time() - at)}))
        log.info("compacted the database: %.0f MB to %.0f MB in %.0f s", before / 1e6, after / 1e6, time.time() - at)
        activity.log("system", f"Compacted the database: {before / 1e6:,.0f} MB to {after / 1e6:,.0f} MB", conn=conn, who="")
    finally:
        if not held_up:
            db.set_state(conn, "compact_requested", "0")


def _owner() -> None:
    if not accounts.is_owner():
        raise HTTPException(403, "Only the owner can do that")


@router.get("/api/database")
def state():
    _owner()
    with db.connect() as c:
        return look(c)


@router.post("/api/database/compact")
def compact(request: Request):
    _owner()
    with db.connect() as c:
        if db.get_state(c, "compact_requested") != "1":
            db.set_state(c, "compact_requested", "1")
            activity.log("system", "Asked for the database to be compacted", request, conn=c)
    tasks.wake()
    return {"ok": True}
