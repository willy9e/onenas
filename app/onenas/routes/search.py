"""Search, its filters (facets), Browse and saved searches."""
import os
import time
from typing import Any

import psycopg
from fastapi import APIRouter, Body, HTTPException, Query, Request
from psycopg.types.json import Jsonb

from .. import accounts, config, locked, memo, organize, reading, scanner
from ..files import _in_reach, _leads
from .common import (
    ITEM_COLS,
    SORTS,
    _filters,
    _like_prefix,
    _like_within,
    _live_pairs,
    _no_nul,
    _spellfix,
    build_where,
    conn,
    log,
)
from .filing_rules import sees_typed

router = APIRouter()
# Every file that was read is near to what's asked to some degree, so "Smart only" has no end of its own: it lists
# the nearest this many, and says that many
CLOSEST = 200


def _reads_on(c) -> None:
    """Tells Postgres, for the search by meaning this connection is about to make, to read on past the nearest files
    its index hands over until it has as many as were asked for that the filters let through. Handed 400 and no more,
    a search inside one folder found nothing of it when 400 files elsewhere were nearer, and so did an account whose
    own files lay behind 400 of somebody else's. A pgvector from before its version 0.8 can't: there it stays at 400."""
    try:
        with c.transaction():           # a step of its own within the search's: refused, it alone is undone
            c.execute("SET LOCAL hnsw.iterative_scan = strict_order")
    except psycopg.Error:
        pass


@router.get("/api/search")
def search(q: str = "", mode: str = "hybrid", kind: str = "", category: str = "", tag: str = "",
           doc_type: str = "", correspondent: str = "",
           folder: str = "", ext: str = "", date_from: str = "", date_to: str = "",
           size_min: str = "", size_max: str = "", sort: str = "relevance",
           limit: int = Query(60, ge=1, le=300), offset: int = Query(0, ge=0, le=100_000), exact: str = "",
           not_kind: str = "", not_category: str = "", sensitive: str = "", person: str = ""):
    out = _search(q, mode, kind, category, tag, doc_type, correspondent, folder, ext, date_from, date_to,
                  size_min, size_max, sort, limit, offset, exact, not_kind, not_category, sensitive, person)
    with conn() as c:
        _live_pairs(c, out.get("results") or [])
    return out


def _search(q: str = "", mode: str = "hybrid", kind: str = "", category: str = "", tag: str = "",
           doc_type: str = "", correspondent: str = "",
           folder: str = "", ext: str = "", date_from: str = "", date_to: str = "",
           size_min: str = "", size_max: str = "", sort: str = "relevance",
           limit: int = 60, offset: int = 0, exact: str = "", not_kind: str = "", not_category: str = "", sensitive: str = "",
           person: str = ""):
    q = _no_nul("q", q).strip()
    original, corrected = q, None
    if q and not exact:
        with conn() as c:
            corrected = _spellfix(c, q)
        if corrected:
            q = corrected
    f = _filters(kind=kind, category=category, tag=tag, folder=folder, ext=ext,
                 date_from=date_from, date_to=date_to, size_min=size_min, size_max=size_max,
                 doc_type=doc_type, correspondent=correspondent, not_kind=not_kind, not_category=not_category, sensitive=sensitive,
                 person=person)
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

        def by_words():
            return c.execute(
                f"""SELECT {ITEM_COLS},
                       ts_headline('english', left(coalesce(text_content, ''), 50000), query,
                         'MaxFragments=2,MaxWords=18,MinWords=6,StartSel=<mark>,StopSel=</mark>') AS snippet
                    FROM items, websearch_to_tsquery('english', %s) query
                    WHERE (tsv @@ query OR meta_tsv @@ query OR name ILIKE %s) {where}
                    ORDER BY {order or 'ts_rank(tsv, query) + 2 * ts_rank(meta_tsv, query) DESC, mtime DESC NULLS LAST'}
                    LIMIT %s""",
                [q, _like_within(q), *params, n]).fetchall()

        kw = by_words() if mode in ("keyword", "hybrid") or order else []
        total = c.execute(
            f"SELECT count(*) AS n FROM items WHERE (tsv @@ websearch_to_tsquery('english', %s) "
            f"OR meta_tsv @@ websearch_to_tsquery('english', %s) OR name ILIKE %s) {where}",
            [q, q, _like_within(q), *params]).fetchone()["n"]
        sem = []
        if mode in ("semantic", "hybrid") and not order:
            try:
                vec = str(reading.embed(q, kind="query"))
                # Postgres's index for nearness hands over the 40 nearest files and stops unless it's told to look
                # further, and the search's filters are laid over those alone: the list ended at 40, and a search in
                # one folder could find nothing of it. So it's told, as for photos (pictures.py), and to read on from there
                with c.transaction():
                    c.execute("SET LOCAL hnsw.ef_search = 400")
                    _reads_on(c)
                    sem = c.execute(
                        f"""SELECT {ITEM_COLS}, NULL AS snippet FROM items
                            WHERE embedding IS NOT NULL {where}
                            ORDER BY embedding <=> %s::vector LIMIT %s""",
                        [*params, vec, CLOSEST if mode == "semantic" else n]).fetchall()
            except reading.AIDown:
                if reading.can_embed():          # not turned on isn't worth a note on every search
                    note = "Search by meaning isn't answering right now, so these are matches by words."
            except Exception as e:               # the AI's computer refused: the model for this isn't downloaded there, or has no memory left
                log.warning("search by meaning didn't work: %s", e)
                note = "Search by meaning isn't working right now, so these are matches by words."
        if mode == "semantic" and not order and not sem:
            # "Smart only" with nothing to show by meaning: the matches by words, which the count is of, and why
            kw = by_words()
            if not note:
                note = ("Nothing here has been read for its meaning yet, so these are matches by words." if reading.can_embed()
                        else "Search by meaning isn't turned on, so these are matches by words.")
        if mode == "semantic" and order:
            # "Smart only" in an order that was chosen (an account's usual order comes with every search). By meaning
            # there's one order, the nearest first, so these are the matches by words: not what was asked for, so it says so
            note = ("Search by meaning can only show the best match first, so in this order these are matches by words." if reading.can_embed()
                    else "Search by meaning isn't turned on, so these are matches by words.")
    fix = {"corrected": corrected, "original": original} if corrected else {}
    if order or mode == "keyword" or not sem:
        return {"results": kw[offset:offset + limit], "total": total, "note": note, **fix}
    if mode == "semantic":
        # The count is of this list, not of the files with the words in them: "Load more" goes to its end, and ends there
        return {"results": sem[offset:offset + limit], "total": len(sem), "note": note, **fix}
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
           size_min: str = "", size_max: str = "", exact: str = "",
           not_kind: str = "", not_category: str = "", sensitive: str = "", person: str = ""):
    q = _no_nul("q", q).strip()
    if q and not exact:
        with conn() as c:
            q = _spellfix(c, q) or q
    f = _filters(q=q, kind=kind, category=category, tag=tag, folder=folder,
                 ext=ext, date_from=date_from, date_to=date_to, size_min=size_min, size_max=size_max,
                 doc_type=doc_type, correspondent=correspondent, not_kind=not_kind, not_category=not_category,
                 sensitive=sensitive, person=person)
    # The words are matched once (m below), and each filter's counts come from those matches,
    # all in one query: the slow part, the text match, isn't repeated six times.
    src, pre, pre_p = "items", "", []
    if q:
        mw, mp = build_where({"q": q, "_kw_filter": True})
        src = "m"
        pre = ("WITH m AS MATERIALIZED (SELECT id, name, path, ext, kind, size, mtime, category, tags, doc_type, "
               f"correspondent, sensitive FROM items WHERE true {mw}) ")
        pre_p = mp
    parts, params = [], list(pre_p)

    def add(facet: str, col: str, skip: tuple[str, ...], cond: str = "true", frm: str = "") -> None:
        w, p = build_where({k: v for k, v in f.items() if k != "q"}, skip=skip)
        parts.append(f"SELECT '{facet}' AS f, ({col})::text AS v, count(*) AS n FROM {src}{frm} WHERE {cond} {w} GROUP BY 2")
        params.extend(p)

    # Picking a kind or a category lifts the search's "never show these" for it (both apps stop sending it then),
    # so these two lists count without theirs: every kind stays on offer, with the number a click on it gives.
    add("kind", "kind", ("kind", "not_kind"))
    add("category", "coalesce(category, '__none__')", ("category", "not_category"))
    add("doc_type", "doc_type", ("doc_type",), "doc_type IS NOT NULL")
    add("correspondent", "correspondent", ("correspondent",), "correspondent IS NOT NULL")
    add("tag", "t", (), frm=", unnest(tags) t")
    add("year", "extract(year FROM mtime)::int", (), "mtime IS NOT NULL")
    with conn() as c:
        rows = c.execute(pre + " UNION ALL ".join(parts), params).fetchall()
    out: dict[str, list[dict]] = {k: [] for k in ("kind", "category", "doc_type", "correspondent", "tag", "year")}
    for r in rows:
        out[r["f"]].append({"v": int(r["v"]) if r["f"] == "year" else r["v"], "n": r["n"]})
    for k, lim in (("kind", 99), ("category", 99), ("doc_type", 99), ("correspondent", 25), ("tag", 40)):
        out[k] = sorted(out[k], key=lambda x: -x["n"])[:lim]
    out["year"] = sorted(out["year"], key=lambda x: -x["v"])[:30]
    return out


_NAMES: dict[tuple, tuple[float, list[tuple[str, int]]]] = {}


def _names(c, col: str, sc: str, sp: list) -> list[tuple[str, int]]:
    """Every category or sender with how many files it has, most first: a short list, kept for
    two minutes, so typing doesn't count the whole library on each key."""
    key = (col, sc, tuple(map(str, sp)))
    hit = _NAMES.get(key)
    if hit and time.monotonic() - hit[0] < 120 and not os.environ.get("ONENAS_TESTS"):
        return hit[1]
    rows = [(r["v"], r["n"]) for r in c.execute(
        f"SELECT {col} AS v, count(*) AS n FROM items WHERE {col} IS NOT NULL{sc} GROUP BY 1 ORDER BY n DESC LIMIT 500", sp)]
    if len(_NAMES) > 50:
        _NAMES.clear()
    _NAMES[key] = (time.monotonic(), rows)
    return rows


@router.get("/api/suggest")
def suggest(q: str = "", limit: int = Query(5, ge=1, le=12)):
    """What the search box offers while you type: the best few files (fewer when only a few match
    well), and folders, categories and senders whose names match."""
    q = _no_nul("q", q).strip()
    if len(q) < 2:
        return {"files": [], "folders": [], "categories": [], "senders": [], "people": []}
    from .. import sensitive as sens
    sc, sp = accounts.scope_sql()
    hide = sens.sql()
    like = _like_within(q)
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
        low = q.lower()
        cats = [k for k, _ in _names(c, "category", sc, sp) if low in k.lower()][:3]
        senders = [k for k, _ in _names(c, "correspondent", sc, sp) if low in k.lower()][:3]
        from .. import faces
        people = faces.match_names(c, q)
    for r in rows:
        r.pop("score", None)
    return {"files": rows, "folders": [{"path": f["folder"], "n": f["n"]} for f in folders if f["folder"]], "categories": cats, "senders": senders,
            "people": people}


# The folder a file is in ('' at the top). items_parent_idx indexes this same expression, so
# listing one folder's files reads just those rows.
PARENT = "(CASE WHEN strpos(path, '/') > 0 THEN regexp_replace(path, '/[^/]*$', '') ELSE '' END)"


def _subfolders(c, start: int, like: str) -> list[dict]:
    """A folder's subfolders with their file counts and sizes, of what this account may see. Adding these up for a
    folder near the top reads much of the library, so the answer is kept until files change (memo.py)."""
    sc, sp = accounts.scope_sql()
    rows = memo.get(c, ("subfolders", start, like, *sp), lambda: [dict(r) for r in c.execute(
        f"""SELECT * FROM (
             SELECT split_part(substr(path, %s), '/', 1) AS name, count(*) AS files,
                    coalesce(sum(size), 0) AS bytes, max(mtime) AS mtime
             FROM items WHERE path LIKE %s AND strpos(substr(path, %s), '/') > 0{sc}
             GROUP BY 1) f ORDER BY lower(name)""",
        (start, like, start, *sp))])
    return [dict(r) for r in rows]          # the caller adds to these


BROWSE_MAX = 3000           # the most files of one folder Browse lists. The iPhone app takes a list this long as cut short, so it stays


@router.get("/api/browse")
def browse(request: Request, path: str = "", sort: str = "name", hidden: int = 0):
    folder = organize.safe_rel(path, exact=True) if path else ""
    if path and not folder:
        raise HTTPException(400, "bad path")
    asked = folder                               # the answer names this one: where it leads can be a locked drive, which isn't there for everybody
    with conn() as c:
        folder = scanner.known_as(c, folder)     # by way of a volume that has the main folder inside: a phone's backup may go there, and looks first
    prefix = f"{folder}/" if folder else ""
    start = len(prefix) + 1
    like = _like_prefix(folder) if folder else "%"
    order = SORTS.get(sort, SORTS["name"])
    mine = accounts.my_folders()
    if folder and (accounts.put_away(folder) or not mine and not all(accounts.in_scope(p) for p in (asked, folder))):
        raise HTTPException(404, "not found")                # another account's home folder, or one no page shows
    if mine and not accounts.in_scope(folder):
        # Above an account's folders: show only the way down to them, nothing beside them
        below = sorted({f[len(prefix):].split("/")[0] for f in mine if f.startswith(prefix)})
        if not below:
            raise HTTPException(404, "not found")
        sc, sp = accounts.scope_sql()
        with conn() as c:
            folders = [c.execute("SELECT %s AS name, count(*) AS files, coalesce(sum(size), 0) AS bytes, max(mtime) AS mtime "
                                 f"FROM items WHERE path LIKE %s{sc}", (n, _like_prefix(prefix + n), *sp)).fetchone() for n in below]
        return {"path": asked, "folders": folders, "files": []}
    with conn() as c:
        folders = _subfolders(c, start, like)
        from .. import sensitive
        sc, sp = accounts.scope_sql()
        files = c.execute(
            f"""SELECT {ITEM_COLS} FROM items
                WHERE {PARENT} = %s{sensitive.sql()}{sc}
                ORDER BY {order} LIMIT %s""",
            (folder, *sp, BROWSE_MAX + 1)).fetchall()     # one more than it lists, to know whether there are more
        _live_pairs(c, files)
        lockd = locked.folders(c)
        leads: tuple[str, ...] = (folder, _leads(folder, lockd)) if folder else ()
        is_locked = any(locked.is_locked(None, at, lockd) for at in leads)
        shut = is_locked and not locked.is_open(c, request)
    if folder and not accounts.is_owner() and (not all(_in_reach(at) and not locked.is_locked(None, at, lockd) for at in leads)
                                               or leads[-1] != folder and accounts.put_away(leads[-1])):
        # To other accounts a locked folder isn't there, nor somebody's private one that a link on the NAS leads to:
        # the answer a folder that never was gets, word for word
        return {"path": asked, "folders": [], "files": [], "missing": True}
    if shut:
        # The owner is told nothing that's in a locked folder, or in what a link leads to in one, before it was opened
        # with the password in this browser (locked.py): no folder's name either. Empty and not refused: the iPhone
        # app takes a folder with nothing in it as the one to ask about, and shows its page for the password.
        return {"path": asked, "folders": [], "files": [], "locked": True}
    # Folders on disk with nothing indexed yet (a new folder, a locked one) still show
    have = {f["name"] for f in folders}
    full = os.path.join(config.DATA_ROOT, folder) if folder else config.DATA_ROOT
    # Nothing indexed here and no such folder on disk: mistyped, or moved, renamed or deleted since. That's said
    # in the reply, not refused: an app may list a folder before it makes it (the iPhone's photo backup does).
    missing = bool(folder) and not folders and not files and not os.path.isdir(full)
    from .. import storage
    with conn() as c:
        vols = {d["name"] for d in storage.configured(c)}
        again = scanner.main_twice(c)             # the main folder met again inside a volume: it's shown once, as itself
    folders = [f for f in folders if not scanner.system_here(folder or "", f["name"], vols)      # the NAS's own (@docker, @kvm…): never shown
               and f"{folder + '/' if folder else ''}{f['name']}" not in again]
    try:
        with os.scandir(full) as it:
            for e in it:
                if e.name not in have and e.is_dir(follow_symlinks=False) and not scanner.excluded(e.name) and not scanner.system_here(folder or "", e.name, vols) \
                        and not config.library_dir(e.name) and f"{prefix}{e.name}" not in again and (hidden or not e.name.startswith(".")):
                    rel = f"{prefix}{e.name}"
                    if locked.is_locked(None, rel, lockd) and not accounts.is_owner():
                        continue
                    folders.append({"name": e.name, "files": 0, "bytes": 0, "mtime": None})
    except OSError:
        pass
    ways = {prefix, *(f"{at}/" for at in leads)}            # what a folder is by the way a link leads to it, it is here too
    for f in folders:
        f["locked"] = any(locked.is_locked(None, w + f["name"], lockd) for w in ways)
    folders = [f for f in folders if accounts.is_owner() or (not f["locked"] and all(_in_reach(w + f["name"]) for w in ways))]
    folders.sort(key=lambda f: f["name"].lower())
    out: dict[str, Any] = {"path": asked, "folders": folders, "files": files[:BROWSE_MAX]}
    if len(files) > BROWSE_MAX:
        out["more"] = True
    if missing:
        out["missing"] = True
    if is_locked:
        out["locked"] = True
    return out


FOLDERS_MAX = 1000          # a list this long may have been cut: the pickers say so and take a typed path


@router.get("/api/folders")
def folders(depth: int = Query(3, ge=1, le=4)):
    """The folders to pick from ("Move to…", the folder boxes), up to `depth` levels down: the ones this
    account's Browse shows. So nothing of another account's home folder but what was shared with this one,
    and no locked folder or what's in it, for the owner either (that takes the password, and nothing can be
    moved into one). The list is filled a level at a time: when there are more folders than it holds, the
    deepest are the ones left out, not whole folders late in the alphabet. The level it runs out in is shared
    out evenly, so a folder with one for every movie in it doesn't push out what's in the folders beside it."""
    from .. import storage
    with conn() as c:
        lockd = locked.folders(c)
        vols = {d["name"] for d in storage.configured(c)}
        again = scanner.main_twice(c)             # the main folder met again inside a volume, with its locked and private folders
    shared = accounts.shared_with(accounts.current())
    out: list[str] = []
    level = [""]
    for _ in range(depth):
        below: list[str] = []
        found: list[tuple[int, str]] = []         # each with its place among the folders beside it
        for parent in level:
            try:
                with os.scandir(os.path.join(config.DATA_ROOT, parent)) as it:
                    names = sorted(e.name for e in it if e.is_dir(follow_symlinks=False) and not e.name.startswith(".")
                                   and not scanner.excluded(e.name) and not config.library_dir(e.name)
                                   and not scanner.system_here(parent, e.name, vols))
            except OSError:
                continue
            nth = 0
            for n in names:
                rel = f"{parent}/{n}" if parent else n
                if rel in again or locked.is_locked(None, rel, lockd):
                    continue
                if accounts.in_scope(rel):
                    found.append((nth, rel))
                    nth += 1
                elif not any(s.startswith(rel + "/") for s in shared):
                    continue                      # somebody else's: only the way down to a folder shared with this account is walked
                below.append(rel)
        room = FOLDERS_MAX - len(out)
        if len(found) > room:                     # the first of every folder, then the second of each, and so on until it's full
            out += [rel for _, rel in sorted(found, key=lambda f: f[0])[:room]]
            break
        out += [rel for _, rel in found]
        level = below
    return sorted(out, key=lambda p: p.split("/"))          # a folder, then what's in it: the order a walk gives


# ---------------------------------------------------------------- saved searches
def given(c):
    """Whether this account is told what a kept search asks for: not one that looks in a folder it can't see, somebody's private
    one or a locked one. The search names that folder, and mostly is named after it."""
    typed = sees_typed(c)
    return lambda asks: typed(organize.picked(str((asks or {}).get("folder") or "")) or "")


def _saved(c, sid: int):
    """One of the household's saved searches by its number, which is easily guessed: one that's told to this account."""
    r = c.execute("SELECT * FROM saved_searches WHERE id = %s", (sid,)).fetchone()
    return r if r and given(c)(r["params"]) else None


@router.get("/api/saved")
def list_saved():
    with conn() as c:
        told = given(c)
        return [r for r in c.execute("SELECT * FROM saved_searches ORDER BY lower(name)") if told(r["params"])]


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
        if not _saved(c, sid):
            raise HTTPException(404)
        r = c.execute("UPDATE saved_searches SET watch = %s, watch_last_id = (SELECT coalesce(max(id), 0) FROM items) "
                      "WHERE id = %s RETURNING *", (on, sid)).fetchone()
        c.execute("DELETE FROM watch_told WHERE search_id = %s", (sid,))          # what it told of was before that
    if not r:
        raise HTTPException(404)
    return r


@router.delete("/api/saved/{sid}")
def delete_saved(sid: int):
    with conn() as c:
        if _saved(c, sid):
            c.execute("DELETE FROM saved_searches WHERE id=%s", (sid,))
    return {"ok": True}
