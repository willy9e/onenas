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

from fastapi import APIRouter, HTTPException, Request

from . import accounts, activity, db, tasks

log = logging.getLogger("onenas.compact")
router = APIRouter()
TABLES = ("items", "file_events")
WORTH = 500 * 1024 * 1024         # say so on System check from half a gigabyte of empty room that's also half the table
SOME = 100 * 1024 * 1024          # from here the button is there, without a warning


def look(conn) -> dict[str, Any]:
    """Sizes, and about how much of each table is empty room. The estimate is what the rows would take
    (their count and average widths, from the database's own statistics) against what's on disk; it
    leaves the indexes out, so compacting usually wins back more."""
    tables: list[dict[str, Any]] = []
    for t in TABLES:
        r = conn.execute("""SELECT pg_table_size(c.oid) AS heap, pg_total_relation_size(c.oid) AS total, greatest(c.reltuples, 0) AS n,
                                   (SELECT coalesce(sum(avg_width * (1 - null_frac)), 0) FROM pg_stats WHERE schemaname = 'public' AND tablename = c.relname) AS width
                            FROM pg_class c WHERE c.oid = %s::regclass""", (t,)).fetchone()
        known = float(r["width"]) > 0
        free = max(0, int(r["heap"] - float(r["n"]) * (float(r["width"]) + 32) * 1.15)) if known else 0
        tables.append({"name": t, "size": int(r["total"]), "free": free if free >= 0.2 * int(r["heap"]) and free >= 1_000_000 else 0})
    try:
        last = json.loads(db.get_state(conn, "compacted") or "null")
    except ValueError:
        last = None
    free = sum(x["free"] for x in tables)
    return {"size": int(conn.execute("SELECT pg_database_size(current_database()) AS b").fetchone()["b"]), "tables": tables, "free": free,
            "worth": free >= WORTH and free >= 0.5 * sum(x["size"] for x in tables), "running": db.get_state(conn, "compact_requested") == "1", "last": last}


def run(conn) -> None:
    """In the worker, when asked."""
    before = int(conn.execute("SELECT pg_database_size(current_database()) AS b").fetchone()["b"])
    at = time.time()
    try:
        for t in TABLES:
            tasks.beat()
            conn.execute(f"VACUUM (FULL, ANALYZE) {t}")
        after = int(conn.execute("SELECT pg_database_size(current_database()) AS b").fetchone()["b"])
        db.set_state(conn, "compacted", json.dumps({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "before": before, "after": after,
                                                    "seconds": round(time.time() - at)}))
        log.info("compacted the database: %.0f MB to %.0f MB in %.0f s", before / 1e6, after / 1e6, time.time() - at)
        activity.log("system", f"Compacted the database: {before / 1e6:,.0f} MB to {after / 1e6:,.0f} MB", conn=conn, who="")
    finally:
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
