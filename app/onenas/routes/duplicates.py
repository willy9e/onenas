"""Identical files, and setting the extra copies aside."""

from fastapi import APIRouter, Body, HTTPException, Query

from .. import accounts, organize
from .common import conn

router = APIRouter()

# ---------------------------------------------------------------- duplicates
@router.get("/api/duplicates")
def duplicates(limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0, le=100_000)):
    with conn() as c:
        groups = c.execute(
            """SELECT hash, count(*) AS copies, max(size) AS size,
                      (count(*) - 1) * max(size) AS wasted,
                      json_agg(json_build_object('id', id, 'path', path, 'mtime', mtime,
                               'ext', ext, 'kind', kind) ORDER BY mtime) AS files
               FROM items WHERE hash IS NOT NULL AND size > 0
               GROUP BY hash HAVING count(*) > 1
               ORDER BY wasted DESC LIMIT %s OFFSET %s""", (limit, offset)).fetchall()
        tot = c.execute(
            """SELECT count(*) AS groups, coalesce(sum(w), 0) AS wasted FROM (
                 SELECT (count(*) - 1) * max(size) AS w FROM items
                 WHERE hash IS NOT NULL AND size > 0
                 GROUP BY hash HAVING count(*) > 1) x""").fetchone()
    if not accounts.is_owner():          # not another account's home folder
        for g in groups:
            g["files"] = accounts.visible(g["files"])
        groups = [g for g in groups if len(g["files"]) > 1]
    return {"groups": groups, "total_groups": tot["groups"], "total_wasted": tot["wasted"]}


@router.post("/api/duplicates/resolve")
def resolve_duplicates(body: dict = Body(...)):
    """body: {keep_id, remove_ids}: extra copies go to _to_delete (undoable)."""
    keep = int(body.get("keep_id") or 0)
    remove = [int(i) for i in body.get("remove_ids") or [] if int(i) != keep]
    moved, failed = [], []
    with conn() as c:
        k = c.execute("SELECT hash FROM items WHERE id=%s", (keep,)).fetchone()
        if not k or not k["hash"]:
            raise HTTPException(404, "keeper not found")
        for rid in remove:
            r = c.execute("SELECT hash FROM items WHERE id=%s", (rid,)).fetchone()
            if not r or r["hash"] != k["hash"]:
                failed.append({"id": rid, "error": "not a copy of the kept file"})
                continue
            try:
                moved.append(organize.quarantine(c, rid))
            except (organize.MoveError, OSError) as e:
                failed.append({"id": rid, "error": str(e)})
    return {"moved": moved, "failed": failed}
