"""Search, its filters (facets), Browse and saved searches."""
import os
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query
from psycopg.types.json import Jsonb

from .. import accounts, ai, config, locked, organize, scanner
from .common import (
    ITEM_COLS,
    SORTS,
    _filters,
    _like_prefix,
    _live_pairs,
    _spellfix,
    build_where,
    conn,
)

router = APIRouter()

@router.get("/api/search")
def search(q: str = "", mode: str = "hybrid", kind: str = "", category: str = "", tag: str = "",
           doc_type: str = "", correspondent: str = "",
           folder: str = "", ext: str = "", date_from: str = "", date_to: str = "",
           size_min: str = "", size_max: str = "", sort: str = "relevance",
           limit: int = Query(60, ge=1, le=300), offset: int = Query(0, ge=0, le=100_000), exact: str = "",
           not_kind: str = "", not_category: str = "", sensitive: str = ""):
    out = _search(q, mode, kind, category, tag, doc_type, correspondent, folder, ext, date_from, date_to,
                  size_min, size_max, sort, limit, offset, exact, not_kind, not_category, sensitive)
    with conn() as c:
        _live_pairs(c, out.get("results") or [])
    return out


def _search(q: str = "", mode: str = "hybrid", kind: str = "", category: str = "", tag: str = "",
           doc_type: str = "", correspondent: str = "",
           folder: str = "", ext: str = "", date_from: str = "", date_to: str = "",
           size_min: str = "", size_max: str = "", sort: str = "relevance",
           limit: int = 60, offset: int = 0, exact: str = "", not_kind: str = "", not_category: str = "", sensitive: str = ""):
    q = q.strip()
    original, corrected = q, None
    if q and not exact:
        with conn() as c:
            corrected = _spellfix(c, q)
        if corrected:
            q = corrected
    f = _filters(kind=kind, category=category, tag=tag, folder=folder, ext=ext,
                 date_from=date_from, date_to=date_to, size_min=size_min, size_max=size_max,
                 doc_type=doc_type, correspondent=correspondent, not_kind=not_kind, not_category=not_category, sensitive=sensitive)
    where, params = build_where(f)
    order = SORTS.get(sort)
    note = None
    with conn() as c:
        if not q:
            rows = c.execute(
                f"SELECT {ITEM_COLS}, NULL AS snippet FROM items WHERE true {where} "
                f"ORDER BY {order or SORTS['newest']} LIMIT %s OFFSET %s",
                [*params, limit, offset]).fetchall()
            total = c.execute(f"SELECT count(*) AS n FROM items WHERE true {where}", params).fetchone()["n"]
            return {"results": rows, "total": total, "note": None}

        n = limit + offset
        kw = []
        if mode in ("keyword", "hybrid") or order:
            kw = c.execute(
                f"""SELECT {ITEM_COLS},
                       ts_headline('english', left(coalesce(text_content, ''), 50000), query,
                         'MaxFragments=2,MaxWords=18,MinWords=6,StartSel=<mark>,StopSel=</mark>') AS snippet
                    FROM items, websearch_to_tsquery('english', %s) query
                    WHERE (tsv @@ query OR meta_tsv @@ query OR name ILIKE %s) {where}
                    ORDER BY {order or 'ts_rank(tsv, query) + 2 * ts_rank(meta_tsv, query) DESC, mtime DESC NULLS LAST'}
                    LIMIT %s""",
                [q, f"%{q}%", *params, n]).fetchall()
        total = c.execute(
            f"SELECT count(*) AS n FROM items WHERE (tsv @@ websearch_to_tsquery('english', %s) "
            f"OR meta_tsv @@ websearch_to_tsquery('english', %s) OR name ILIKE %s) {where}",
            [q, q, f"%{q}%", *params]).fetchone()["n"]
        sem = []
        if mode in ("semantic", "hybrid") and not order:
            try:
                vec = str(ai.embed(q, kind="query"))
                sem = c.execute(
                    f"""SELECT {ITEM_COLS}, NULL AS snippet FROM items
                        WHERE embedding IS NOT NULL {where}
                        ORDER BY embedding <=> %s::vector LIMIT %s""",
                    [*params, vec, n]).fetchall()
            except ai.OllamaDown:
                note = "Smart search is offline (Ollama unreachable) - showing keyword results."
    fix = {"corrected": corrected, "original": original} if corrected else {}
    if order or mode == "keyword" or not sem:
        return {"results": kw[offset:offset + limit], "total": total, "note": note, **fix}
    if mode == "semantic":
        return {"results": sem[offset:offset + limit], "total": max(total, len(sem)), "note": note, **fix}
    scores: dict[int, float] = {}
    by_id: dict[int, Any] = {}
    for lst in (kw, sem):
        for rank, r in enumerate(lst):
            scores[r["id"]] = scores.get(r["id"], 0) + 1 / (60 + rank)
            if r["id"] not in by_id or (r.get("snippet") and not by_id[r["id"]].get("snippet")):
                by_id[r["id"]] = r
    merged = sorted(by_id.values(), key=lambda r: scores[r["id"]], reverse=True)
    return {"results": merged[offset:offset + limit], "total": max(total, len(merged)), "note": note, **fix}


@router.get("/api/facets")
def facets(q: str = "", kind: str = "", category: str = "", tag: str = "",
           doc_type: str = "", correspondent: str = "",
           folder: str = "", ext: str = "", date_from: str = "", date_to: str = "",
           size_min: str = "", size_max: str = "", exact: str = ""):
    q = q.strip()
    if q and not exact:
        with conn() as c:
            q = _spellfix(c, q) or q
    f = _filters(q=q, kind=kind, category=category, tag=tag, folder=folder,
                 ext=ext, date_from=date_from, date_to=date_to, size_min=size_min, size_max=size_max,
                 doc_type=doc_type, correspondent=correspondent)
    f["_kw_filter"] = True
    out = {}
    with conn() as c:
        w, p = build_where(f, skip=("kind",))
        out["kind"] = c.execute(f"SELECT kind AS v, count(*) AS n FROM items WHERE true {w} "
                                "GROUP BY 1 ORDER BY 2 DESC", p).fetchall()
        w, p = build_where(f, skip=("category",))
        out["category"] = c.execute(
            f"SELECT coalesce(category, '__none__') AS v, count(*) AS n FROM items WHERE true {w} "
            "GROUP BY 1 ORDER BY 2 DESC", p).fetchall()
        w, p = build_where(f, skip=("doc_type",))
        out["doc_type"] = c.execute(f"SELECT doc_type AS v, count(*) AS n FROM items WHERE doc_type IS NOT NULL {w} "
                                    "GROUP BY 1 ORDER BY 2 DESC", p).fetchall()
        w, p = build_where(f, skip=("correspondent",))
        out["correspondent"] = c.execute(
            f"SELECT correspondent AS v, count(*) AS n FROM items WHERE correspondent IS NOT NULL {w} "
            "GROUP BY 1 ORDER BY 2 DESC LIMIT 25", p).fetchall()
        w, p = build_where(f)
        out["tag"] = c.execute(
            f"SELECT t AS v, count(*) AS n FROM items, unnest(tags) t WHERE true {w} "
            "GROUP BY 1 ORDER BY 2 DESC LIMIT 40", p).fetchall()
        out["year"] = c.execute(
            f"SELECT extract(year FROM mtime)::int AS v, count(*) AS n FROM items "
            f"WHERE mtime IS NOT NULL {w} GROUP BY 1 ORDER BY 1 DESC LIMIT 30", p).fetchall()
    return out


@router.get("/api/suggest")
def suggest(q: str = "", limit: int = Query(5, ge=1, le=12)):
    """What the search box offers while you type: the best few files (fewer when only a few match
    well), and folders, categories and senders whose names match."""
    q = q.strip()
    if len(q) < 2:
        return {"files": [], "folders": [], "categories": [], "senders": []}
    from .. import sensitive as sens
    sc, sp = accounts.scope_sql()
    hide = sens.sql()
    like = f"%{q.replace('%', '').replace('_', ' ')}%"
    with conn() as c:
        rows = c.execute(
            f"""SELECT {ITEM_COLS}, ts_rank(tsv, query) + 2 * ts_rank(meta_tsv, query)
                       + CASE WHEN name ILIKE %s OR title ILIKE %s THEN 1 ELSE 0 END AS score
                FROM items, websearch_to_tsquery('english', %s) query
                WHERE (tsv @@ query OR meta_tsv @@ query OR name ILIKE %s OR title ILIKE %s)
                      AND path NOT LIKE '\\_to\\_delete/%%'{sc}{hide}
                ORDER BY score DESC, mtime DESC NULLS LAST LIMIT %s""",
            [like, like, q, like, like, *sp, limit * 2]).fetchall()
        if not rows:            # a typo: try the spelling fix
            fixed = _spellfix(c, q)
            if fixed:
                rows = c.execute(
                    f"""SELECT {ITEM_COLS}, ts_rank(tsv, query) AS score FROM items, websearch_to_tsquery('english', %s) query
                        WHERE (tsv @@ query OR meta_tsv @@ query){sc}{hide} ORDER BY score DESC LIMIT %s""",
                    [fixed, *sp, limit]).fetchall()
        # as many as are good: drop the tail once scores fall well below the best
        if rows:
            best = float(rows[0]["score"] or 0)
            rows = [r for i, r in enumerate(rows) if i < 2 or float(r["score"] or 0) >= best * 0.25][:limit]
        folders = c.execute(
            f"""SELECT f AS folder, count(*) AS n FROM (
                  SELECT regexp_replace(path, '/[^/]*$', '') AS f FROM items WHERE path ILIKE %s{sc}{hide} LIMIT 5000) x
                WHERE f ILIKE %s GROUP BY f ORDER BY length(f), n DESC LIMIT 4""", [like, *sp, like]).fetchall()
        cats = [r["category"] for r in c.execute(
            f"SELECT category, count(*) AS n FROM items WHERE category ILIKE %s{sc} GROUP BY 1 ORDER BY n DESC LIMIT 3", [like, *sp])]
        senders = [r["correspondent"] for r in c.execute(
            f"SELECT correspondent, count(*) AS n FROM items WHERE correspondent ILIKE %s{sc} GROUP BY 1 ORDER BY n DESC LIMIT 3", [like, *sp])]
    for r in rows:
        r.pop("score", None)
    return {"files": rows, "folders": [{"path": f["folder"], "n": f["n"]} for f in folders if f["folder"]], "categories": cats, "senders": senders}


@router.get("/api/browse")
def browse(path: str = "", sort: str = "name", hidden: int = 0):
    folder = organize.safe_rel(path) if path else ""
    if path and not folder:
        raise HTTPException(400, "bad path")
    prefix = f"{folder}/" if folder else ""
    start = len(prefix) + 1
    like = _like_prefix(folder) if folder else "%"
    order = SORTS.get(sort, SORTS["name"])
    mine = accounts.my_folders()
    if folder and not mine and not accounts.in_scope(folder):
        raise HTTPException(404, "not found")                # another account's home folder
    if mine and not accounts.in_scope(folder):
        # Above an account's folders: show only the way down to them, nothing beside them
        below = sorted({f[len(prefix):].split("/")[0] for f in mine if f.startswith(prefix)})
        if not below:
            raise HTTPException(404, "not found")
        with conn() as c:
            folders = [c.execute("SELECT %s AS name, count(*) AS files, coalesce(sum(size), 0) AS bytes, max(mtime) AS mtime "
                                 "FROM items WHERE path LIKE %s", (n, _like_prefix(prefix + n))).fetchone() for n in below]
        return {"path": folder, "folders": folders, "files": []}
    with conn() as c:
        folders = c.execute(
            """SELECT * FROM (
                 SELECT split_part(substr(path, %s), '/', 1) AS name, count(*) AS files,
                        coalesce(sum(size), 0) AS bytes, max(mtime) AS mtime
                 FROM items WHERE path LIKE %s AND strpos(substr(path, %s), '/') > 0
                 GROUP BY 1) f ORDER BY lower(name)""",
            (start, like, start)).fetchall()
        from .. import sensitive
        files = c.execute(
            f"""SELECT {ITEM_COLS} FROM items
                WHERE path LIKE %s AND strpos(substr(path, %s), '/') = 0{sensitive.sql()}
                ORDER BY {order} LIMIT 3000""",
            (like, start)).fetchall()
        lockd = locked.folders(c)
    # Folders on disk with nothing indexed yet (a new folder, a locked one) still show
    have = {f["name"] for f in folders}
    full = os.path.join(config.DATA_ROOT, folder) if folder else config.DATA_ROOT
    try:
        with os.scandir(full) as it:
            for e in it:
                if e.name not in have and e.is_dir(follow_symlinks=False) and not scanner.excluded(e.name) \
                        and not config.library_dir(e.name) and (hidden or not e.name.startswith(".")):
                    rel = f"{prefix}{e.name}"
                    if locked.is_locked(None, rel, lockd) and not accounts.is_owner():
                        continue
                    folders.append({"name": e.name, "files": 0, "bytes": 0, "mtime": None})
    except OSError:
        pass
    for f in folders:
        f["locked"] = locked.is_locked(None, f"{prefix}{f['name']}", lockd)
    folders = [f for f in folders if accounts.is_owner() or (not f["locked"] and accounts.in_scope(f"{prefix}{f['name']}/"))]
    folders.sort(key=lambda f: f["name"].lower())
    return {"path": folder, "folders": folders, "files": files}


@router.get("/api/folders")
def folders(depth: int = Query(3, ge=1, le=4)):
    return scanner.list_folders(depth=min(depth, 4), limit=1000)


# ---------------------------------------------------------------- saved searches
@router.get("/api/saved")
def list_saved():
    with conn() as c:
        return c.execute("SELECT * FROM saved_searches ORDER BY lower(name)").fetchall()


@router.post("/api/saved")
def create_saved(body: dict = Body(...)):
    name = (body.get("name") or "").strip()[:80]
    params = {k: str(v) for k, v in (body.get("params") or {}).items() if v not in (None, "")}
    if not name:
        raise HTTPException(400, "name required")
    with conn() as c:
        return c.execute("INSERT INTO saved_searches (name, params) VALUES (%s, %s) RETURNING *",
                         (name, Jsonb(params))).fetchone()


@router.put("/api/saved/{sid}/watch")
def watch_saved(sid: int, body: dict = Body(...)):
    """The bell: tell me when something new matches this search (through Alerts)."""
    on = bool(body.get("on"))
    with conn() as c:
        r = c.execute("UPDATE saved_searches SET watch = %s, watch_last_id = (SELECT coalesce(max(id), 0) FROM items) "
                      "WHERE id = %s RETURNING *", (on, sid)).fetchone()
    if not r:
        raise HTTPException(404)
    return r


@router.delete("/api/saved/{sid}")
def delete_saved(sid: int):
    with conn() as c:
        c.execute("DELETE FROM saved_searches WHERE id=%s", (sid,))
    return {"ok": True}
