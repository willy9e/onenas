"""Web UI + JSON API. Run with `uvicorn onenas.api:app --host 0.0.0.0 --port 8080`."""
import json
import os
import posixpath
import time
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
import psycopg
from psycopg.types.json import Jsonb

from . import __version__, accounts, activity, ai, capture, files, inventory, locked, notify, reset, similar, taxes, units, configbackup, offsite, passkeys, shares, analytics, auth, ask, backups, connections, media_ai, music, config, db, extract, health, intake, organize, properties, rename, rules, scanner, setup, spell, thumbs, updates
from .connectors import immich

import logging
log = logging.getLogger("onenas.api")

@asynccontextmanager
async def lifespan(app):
    db.init()          # create or update the schema (safe to run every start)
    if not os.environ.get("ONENAS_TESTS"):
        configbackup.start_snapshots()       # a settings file for each database backup
        offsite.start()                      # copy each new backup off-site, if set up
        files.start()                        # empty the Trash of old things
    yield


app = FastAPI(title="OneNAS", version=__version__, lifespan=lifespan)
STATIC = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")
app.include_router(setup.router)
app.include_router(ask.router)
app.include_router(updates.router)
app.include_router(backups.router)
app.include_router(connections.router)
app.include_router(properties.router)
app.include_router(health.router)
app.include_router(rename.router)
app.include_router(music.router)
app.include_router(activity.router)
app.include_router(configbackup.router)
app.include_router(accounts.router)
app.include_router(passkeys.router)
app.include_router(shares.router)
app.include_router(capture.router)
app.include_router(offsite.router)
app.include_router(reset.router)
app.include_router(files.router)
app.include_router(locked.router)
app.include_router(taxes.router)
app.include_router(units.router)
app.include_router(inventory.router)
app.include_router(similar.router)


@app.get("/api/weekly/preview")
def weekly_preview():
    with conn() as c:
        return {"text": notify.weekly_text(c)}


@app.post("/api/weekly/send")
def weekly_send(request: Request):
    from . import mailer
    with conn() as c:
        try:
            notify.weekly(c, force=True)
        except mailer.SendError as e:
            raise HTTPException(400, str(e))
    activity.log("system", "Sent the weekly email now", request)
    return {"ok": True}

# Reachable without signing in. The calendar feed and Home Assistant check their own token.
OPEN_EXACT = {"/login", "/api/login", "/api/health", "/api/auth/state", "/api/passkeys/login/start",
              "/api/passkeys/login/finish", "/api/reset/request", "/api/reset/finish"}
OPEN_PREFIX = ("/static/", "/calendar/", "/api/ha/", "/s/")
SETUP_EXACT = {"/api/setup/password"}          # only while no password exists yet
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
SECURITY_HEADERS = {
    "X-Frame-Options": "DENY",                          # can't be shown inside another site (clickjacking)
    "Content-Security-Policy": "frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}


def _cross_site(request: Request):
    """True for a change (POST, PUT, ...) sent by another website (CSRF)."""
    if request.method in SAFE_METHODS:
        return False
    site = request.headers.get("sec-fetch-site")
    if site and site not in ("same-origin", "none"):
        return True
    origin = request.headers.get("origin")
    if origin is None:
        return False                    # not a browser form or script (curl, Home Assistant, tests)
    from urllib.parse import urlsplit
    return origin == "null" or urlsplit(origin).netloc.lower() != (request.headers.get("host") or "").lower()


# What goes in the activity log, by request: (method, path pattern, kind, description). Sign-ins,
# password and two-step changes, and settings are logged where they happen (setup.py).
import re as _re
ACTIVITY = [(m, _re.compile(p), k, d) for m, p, k, d in (
    ("POST", r"^/api/suggestions/(\d+)/approve$", "move", "Approved a filing suggestion (#{0})"),
    ("POST", r"^/api/suggestions/bulk$", "move", "Approved or rejected suggestions in bulk"),
    ("POST", r"^/api/suggestions/(\d+)/undo$", "move", "Undid a Review decision (#{0})"),
    ("POST", r"^/api/suggestions/undo$", "move", "Undid Review decisions in bulk"),
    ("POST", r"^/api/moves/(\d+)/undo$", "move", "Undid a move (#{0})"),
    ("POST", r"^/api/moves/batch/([\w-]+)/undo$", "move", "Undid a bulk rename"),
    ("POST", r"^/api/rename/apply$", "move", "Renamed files in bulk"),
    ("POST", r"^/api/duplicates/resolve$", "delete", "Moved duplicate copies to _to_delete"),
    ("POST", r"^/api/rules$", "settings", "Made a filing rule"),
    ("PUT", r"^/api/rules/(\d+)$", "settings", "Changed a filing rule (#{0})"),
    ("DELETE", r"^/api/rules/(\d+)$", "settings", "Deleted a filing rule (#{0})"),
    ("POST", r"^/api/suggestions/(\d+)/rule$", "settings", "Made a filing rule from Review"),
    ("POST", r"^/api/properties$", "settings", "Added a property"),
    ("DELETE", r"^/api/properties/(\d+)$", "settings", "Deleted a property (#{0})"),
    ("GET", r"^/api/properties/(\d+)/export$", "download", "Exported a property's documents (#{0})"),
    ("POST", r"^/api/updates/apply$", "system", "Started an update"),
    ("POST", r"^/api/backups/run$", "system", "Started a backup"),
    ("POST", r"^/api/backups/verify$", "system", "Started a restore check"),
    ("POST", r"^/api/music/organize$", "system", "Looked for where music belongs"),
)]
FILE_PATH = _re.compile(r"^/api/file/(\d+)$")
SHARE_FILE = _re.compile(r"^/s/[\w-]+/f/\d+$")


def _record(request, path):
    try:
        m = FILE_PATH.match(path)
        if m and request.method == "GET":
            rng = request.headers.get("range") or ""
            if rng and not rng.startswith("bytes=0-"):
                return                       # the rest of a video or song already logged
            with db.connect() as c:
                row = c.execute("SELECT path FROM items WHERE id=%s", (int(m.group(1)),)).fetchone()
            if row:
                activity.log("download", f"Opened {row['path']}", request, dedupe=600)
            return
        for meth, rx, kind, desc in ACTIVITY:
            if meth == request.method:
                mm = rx.match(path)
                if mm:
                    activity.log(kind, desc.format(*mm.groups()), request)
                    return
    except Exception:
        pass


@app.middleware("http")
async def auth_and_settings(request: Request, call_next):
    if time.time() - config._refreshed > 10:      # pick up settings saved by the other container
        try:
            with db.connect() as c:
                config.refresh(c)
        except Exception:
            pass
    # The path routing uses. (request.url is rebuilt from the Host header, which a client can fake.)
    path = request.scope.get("path") or "/"
    if _cross_site(request):
        resp = JSONResponse({"detail": "Request blocked: it came from another website"}, status_code=403)
    elif path in OPEN_EXACT or path.startswith(OPEN_PREFIX):
        resp = await call_next(request)
    else:
        if not auth.has_password():               # double-check before treating this as a new install
            try:
                with db.connect() as c:
                    config.refresh(c, max_age=0)
            except Exception:
                pass
        user = None if (not auth.has_password() and path in SETUP_EXACT) else await run_in_threadpool(setup.who, request)
        if not auth.has_password() and path in SETUP_EXACT:
            resp = await call_next(request)
        elif user is None:
            if path.startswith("/api/"):
                msg = "Please sign in" if auth.has_password() else "Create a password first"
                resp = JSONResponse({"detail": msg, "needs_password": not auth.has_password()}, status_code=401)
            else:
                resp = RedirectResponse("/login")
        elif path.startswith("/api/") and not accounts.allowed(user, request.method, path):
            resp = JSONResponse({"detail": "Your account can't do that. Ask the owner."}, status_code=403)
        else:
            accounts.CURRENT.set(user)
            resp = await call_next(request)
            if resp.status_code < 400:
                await run_in_threadpool(_record, request, path)
    if FILE_PATH.match(path) or SHARE_FILE.match(path) or path == "/api/locked/file":
        # The preview drawer shows PDFs in a frame on OneNAS's own page. Other sites still can't.
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        resp.headers.setdefault("Content-Security-Policy", "frame-ancestors 'self'")
    for k, v in SECURITY_HEADERS.items():
        resp.headers.setdefault(k, v)
    return resp


@app.get("/api/health")
def health():
    return {"ok": True, "version": __version__}


@app.get("/login")
def login_page():
    return FileResponse(STATIC / "login.html", headers={"Cache-Control": "no-cache"})


@contextmanager
def conn():
    c = db.connect()
    try:
        yield c
    finally:
        c.close()


ITEM_COLS = ("id, path, name, ext, kind, size, mtime, summary, category, tags, "
             "status, hash, locked, title, doc_type, correspondent, amount, doc_date, expires, ocr_source")
DETAIL_FIELDS = ("title", "doc_type", "correspondent", "amount", "doc_date", "expires")

SORTS = {
    "added": "id DESC",
    "newest": "mtime DESC NULLS LAST",
    "oldest": "mtime ASC NULLS LAST",
    "largest": "size DESC NULLS LAST",
    "smallest": "size ASC NULLS LAST",
    "name": "lower(name) ASC",
}


def _csv(v):
    return [x for x in (v or "").split(",") if x.strip()]


def _like_prefix(p):
    return p.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%"


def build_where(f, skip=()):
    """Filters -> (sql, params). `skip` leaves out one facet's own filter."""
    sql, params = [], []
    if f.get("kind") and "kind" not in skip:
        sql.append("kind = ANY(%s)"); params.append(_csv(f["kind"]))
    if f.get("category") and "category" not in skip:
        cats = _csv(f["category"])
        if "__none__" in cats:
            sql.append("(category IS NULL OR category = ANY(%s))")
        else:
            sql.append("category = ANY(%s)")
        params.append([c for c in cats if c != "__none__"])
    if f.get("tag") and "tag" not in skip:
        sql.append("tags @> %s::text[]"); params.append(_csv(f["tag"]))
    if f.get("doc_type") and "doc_type" not in skip:
        sql.append("doc_type = ANY(%s)"); params.append(_csv(f["doc_type"]))
    if f.get("correspondent") and "correspondent" not in skip:
        sql.append("correspondent = ANY(%s)"); params.append(_csv(f["correspondent"]))
    if f.get("folder"):
        folder = organize.safe_rel(f["folder"])
        if folder:
            sql.append("path LIKE %s"); params.append(_like_prefix(folder))
    if f.get("ext"):
        e = f["ext"].lower()
        sql.append("ext = %s"); params.append(e if e.startswith(".") else "." + e)
    if f.get("date_from"):
        sql.append("mtime >= %s"); params.append(f["date_from"])
    if f.get("date_to"):
        sql.append("mtime < %s")
        params.append((datetime.fromisoformat(f["date_to"]) + timedelta(days=1)).isoformat())
    if f.get("size_min"):
        sql.append("size >= %s"); params.append(int(float(f["size_min"]) * 1024 * 1024))
    if f.get("size_max"):
        sql.append("size <= %s"); params.append(int(float(f["size_max"]) * 1024 * 1024))
    if f.get("q") and f.get("_kw_filter"):
        sql.append("(tsv @@ websearch_to_tsquery('english', %s) OR meta_tsv @@ websearch_to_tsquery('english', %s) OR name ILIKE %s)")
        params += [f["q"], f["q"], f"%{f['q']}%"]
    sc, sp = accounts.scope_sql()          # an account limited to some folders sees only those
    return ("".join(" AND " + s for s in sql)) + sc, params + sp


def _filters(**kw):
    return {k: v for k, v in kw.items() if v not in (None, "")}


def _spellfix(c, q):
    """When nothing matches the words as typed, the query with typos fixed (or None)."""
    def hit(qq):
        return c.execute("SELECT 1 FROM items WHERE tsv @@ websearch_to_tsquery('english', %s) "
                         "OR meta_tsv @@ websearch_to_tsquery('english', %s) OR name ILIKE %s LIMIT 1",
                         (qq, qq, f"%{qq}%")).fetchone()
    if hit(q):
        return None
    try:
        fixed = spell.correct(c, q)
    except Exception as e:   # never let spelling help break search
        log.info("spelling fix failed for %r: %s", q, e)
        return None
    return fixed if fixed and hit(fixed) else None   # the word list can hold words from deleted files


LIVE_STILL = {".heic", ".heif", ".jpg", ".jpeg"}
LIVE_MOTION = (".mov", ".MOV", ".mp4", ".MP4")


def _live_pairs(c, rows):
    """Mark photos that are Live Photos on the NAS: a still with a short video of the same name
    next to it (IMG_0068.HEIC + IMG_0068.MOV, the way iPhones export them)."""
    stills = [r for r in rows if (r.get("ext") or "").lower() in LIVE_STILL and r.get("path")]
    if not stills:
        return rows
    want = {}
    for r in stills:
        stem = os.path.splitext(r["path"])[0]
        for e in LIVE_MOTION:
            want[stem + e] = r
    for m in c.execute("SELECT id, path FROM items WHERE path = ANY(%s) AND (size IS NULL OR size < 50000000)",
                       (list(want),)):
        want[m["path"]].setdefault("live_id", m["id"])
    return rows


@app.get("/api/search")
def search(q: str = "", mode: str = "hybrid", kind: str = "", category: str = "", tag: str = "",
           doc_type: str = "", correspondent: str = "",
           folder: str = "", ext: str = "", date_from: str = "", date_to: str = "",
           size_min: str = "", size_max: str = "", sort: str = "relevance",
           limit: int = Query(60, ge=1, le=300), offset: int = Query(0, ge=0, le=100_000), exact: str = ""):
    out = _search(q, mode, kind, category, tag, doc_type, correspondent, folder, ext, date_from, date_to,
                  size_min, size_max, sort, limit, offset, exact)
    with conn() as c:
        _live_pairs(c, out.get("results") or [])
    return out


def _search(q: str = "", mode: str = "hybrid", kind: str = "", category: str = "", tag: str = "",
           doc_type: str = "", correspondent: str = "",
           folder: str = "", ext: str = "", date_from: str = "", date_to: str = "",
           size_min: str = "", size_max: str = "", sort: str = "relevance",
           limit: int = 60, offset: int = 0, exact: str = ""):
    q = q.strip()
    original, corrected = q, None
    if q and not exact:
        with conn() as c:
            corrected = _spellfix(c, q)
        if corrected:
            q = corrected
    f = _filters(kind=kind, category=category, tag=tag, folder=folder, ext=ext,
                 date_from=date_from, date_to=date_to, size_min=size_min, size_max=size_max,
                 doc_type=doc_type, correspondent=correspondent)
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
    scores, rows = {}, {}
    for lst in (kw, sem):
        for rank, r in enumerate(lst):
            scores[r["id"]] = scores.get(r["id"], 0) + 1 / (60 + rank)
            if r["id"] not in rows or (r.get("snippet") and not rows[r["id"]].get("snippet")):
                rows[r["id"]] = r
    merged = sorted(rows.values(), key=lambda r: scores[r["id"]], reverse=True)
    return {"results": merged[offset:offset + limit], "total": max(total, len(merged)), "note": note, **fix}


@app.get("/api/facets")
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


@app.get("/api/browse")
def browse(path: str = "", sort: str = "name"):
    folder = organize.safe_rel(path) if path else ""
    if path and not folder:
        raise HTTPException(400, "bad path")
    prefix = f"{folder}/" if folder else ""
    start = len(prefix) + 1
    like = _like_prefix(folder) if folder else "%"
    order = SORTS.get(sort, SORTS["name"])
    mine = accounts.current()["folders"]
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
        files = c.execute(
            f"""SELECT {ITEM_COLS} FROM items
                WHERE path LIKE %s AND strpos(substr(path, %s), '/') = 0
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
                        and not config.library_dir(e.name) and not e.name.startswith("."):
                    rel = f"{prefix}{e.name}"
                    if locked.is_locked(None, rel, lockd) and not accounts.is_owner():
                        continue
                    folders.append({"name": e.name, "files": 0, "bytes": 0, "mtime": None})
    except OSError:
        pass
    for f in folders:
        f["locked"] = locked.is_locked(None, f"{prefix}{f['name']}", lockd)
    folders = [f for f in folders if accounts.is_owner() or not f["locked"]]
    folders.sort(key=lambda f: f["name"].lower())
    return {"path": folder, "folders": folders, "files": files}


@app.get("/api/folders")
def folders(depth: int = Query(3, ge=1, le=4)):
    return scanner.list_folders(depth=min(depth, 4), limit=1000)


@app.get("/api/items/{item_id}")
def item(item_id: int):
    with conn() as c:
        row = c.execute(
            f"SELECT {ITEM_COLS}, meta, error, mime, ocr_state, ocr_error, left(text_content, 8000) AS text_preview, "
            "length(text_content) AS text_len FROM items WHERE id=%s", (item_id,)).fetchone()
        if not row:
            raise HTTPException(404)
        accounts.check_path(row["path"])
        row["copies"] = []
        if row["hash"]:
            sc, sp = accounts.scope_sql()
            row["copies"] = c.execute(
                f"SELECT id, path FROM items WHERE hash=%s AND id<>%s {sc} LIMIT 10",
                (row["hash"], item_id, *sp)).fetchall()
        row["conversion"] = c.execute(
            "SELECT id, original, at FROM conversions WHERE item_id=%s AND restored_at IS NULL ORDER BY id DESC LIMIT 1",
            (item_id,)).fetchone()
        row["suggestion"] = c.execute(
            "SELECT id, to_path FROM suggestions WHERE item_id=%s AND status='pending'",
            (item_id,)).fetchone()
        _live_pairs(c, [row])
    row["has_thumb"] = thumbs.can_thumb(row)
    return row


@app.patch("/api/items/{item_id}")
def edit_item(item_id: int, body: dict = Body(...)):
    sets, params = [], []
    if "category" in body:
        cat = body["category"] or None
        if cat and cat not in config.CATEGORIES:
            raise HTTPException(400, "unknown category")
        sets.append("category=%s"); params.append(cat)
    if "tags" in body:
        tags = sorted({str(t).strip().lower()[:40] for t in body["tags"] if str(t).strip()})
        sets.append("tags=%s"); params.append(tags)
    if "summary" in body:
        sets.append("summary=%s"); params.append((body["summary"] or "")[:1000] or None)
    for f in ("title", "correspondent"):
        if f in body:
            sets.append(f"{f}=%s"); params.append((str(body[f] or "")).strip()[:160] or None)
    if "doc_type" in body:
        dt = body["doc_type"] or None
        if dt and dt not in config.DOC_TYPES:
            raise HTTPException(400, "unknown document type")
        sets.append("doc_type=%s"); params.append(dt)
    if "amount" in body:
        a = ai._amount(body["amount"])
        if body["amount"] not in (None, "") and a is None:
            raise HTTPException(400, "amount must be a number")
        sets.append("amount=%s"); params.append(a)
    for f in ("doc_date", "expires"):
        if f in body:
            d = ai._date(body[f]) if body[f] else None
            if body[f] and not d:
                raise HTTPException(400, f"{f} must be a date (YYYY-MM-DD)")
            sets.append(f"{f}=%s"); params.append(d)
    if not sets:
        raise HTTPException(400, "nothing to change")
    with conn() as c:
        c.execute(f"UPDATE items SET {', '.join(sets)}, locked=true, updated_at=now() WHERE id=%s",
                  [*params, item_id])
    return item(item_id)


@app.post("/api/items/bulk")
def bulk_edit(body: dict = Body(...)):
    ids = [int(i) for i in body.get("ids") or []][:5000]
    if not ids:
        raise HTTPException(400, "no ids")
    add = [str(t).strip().lower()[:40] for t in body.get("add_tags") or [] if str(t).strip()]
    remove = [str(t).strip().lower() for t in body.get("remove_tags") or [] if str(t).strip()]
    with conn() as c:
        if add or remove:
            c.execute("UPDATE items SET tags = (SELECT coalesce(array_agg(DISTINCT t ORDER BY t), '{}') "
                      "FROM unnest(tags || %s::text[]) t WHERE NOT t = ANY(%s::text[])), "
                      "locked=true, updated_at=now() WHERE id = ANY(%s)", (add, remove, ids))
        if "category" in body:
            cat = body["category"] or None
            if cat and cat not in config.CATEGORIES:
                raise HTTPException(400, "unknown category")
            c.execute("UPDATE items SET category=%s, locked=true, updated_at=now() WHERE id = ANY(%s)",
                      (cat, ids))
    return {"updated": len(ids)}


@app.post("/api/items/{item_id}/vision")
def request_vision(item_id: int):
    with conn() as c:
        row = c.execute("SELECT kind, ext FROM items WHERE id=%s", (item_id,)).fetchone()
        if not row or row["kind"] not in ("pdf", "image"):
            raise HTTPException(400, "Only PDFs and images on the NAS can be read with vision")
        if (row.get("ext") or "") in config.RAW_EXT:
            raise HTTPException(400, "RAW photos aren't documents, so they aren't read with vision")
        c.execute("UPDATE items SET vision_requested=true, ocr_source=NULL, status='extracted' WHERE id=%s", (item_id,))
    return {"ok": True}


@app.post("/api/items/{item_id}/searchable")
def request_searchable(item_id: int):
    with conn() as c:
        row = c.execute("SELECT ext FROM items WHERE id=%s", (item_id,)).fetchone()
        if not row or row["ext"] != ".pdf":
            raise HTTPException(400, "Only PDFs on the NAS can be made searchable")
        c.execute("UPDATE items SET ocr_state='queued', ocr_error=NULL WHERE id=%s", (item_id,))
    return {"ok": True}


@app.post("/api/searchable/all")
def searchable_all():
    """Queue every PDF not checked yet. The intake container skips the ones that already have text."""
    with conn() as c:
        n = c.execute("UPDATE items SET ocr_state='queued' WHERE ext='.pdf' AND ocr_state IS NULL "
                      "AND path NOT LIKE '\\_%%'").rowcount
    return {"queued": n}


@app.post("/api/conversions/{cid}/restore")
def restore_conversion(cid: int):
    with conn() as c:
        try:
            final = intake.restore(c, cid)
        except (organize.MoveError, OSError) as e:
            raise HTTPException(409, str(e))
    return {"ok": True, "path": final}


@app.get("/api/intake")
def intake_status():
    with conn() as c:
        st = {k: db.get_state(c, k) for k in ("intake_alive", "mail_last", "mail_error")}
        q = {r["ocr_state"]: r["n"] for r in c.execute(
            "SELECT ocr_state, count(*) AS n FROM items WHERE ocr_state IS NOT NULL GROUP BY 1")}
        unchecked = c.execute("SELECT count(*) AS n FROM items WHERE ext='.pdf' "
                              "AND ocr_state IS NULL").fetchone()["n"]
        recent = c.execute("SELECT sender, subject, files, at FROM mail_imports ORDER BY at DESC LIMIT 8").fetchall()
        mail_total = c.execute("SELECT count(*) AS n, coalesce(sum(jsonb_array_length(files)),0) AS files "
                               "FROM mail_imports").fetchone()
        inbox = intake.inbox_rel()
        waiting = c.execute("SELECT count(*) AS n FROM items WHERE path LIKE %s",
                            ((inbox or "\0") + "/%",)).fetchone()["n"] if inbox else 0
    alive = st["intake_alive"] and time.time() - int(st["intake_alive"]) < 120
    return {"online": bool(alive), "inbox": inbox, "in_inbox": waiting, "auto_file": config.AUTO_FILE,
            "mail_enabled": config.MAIL_ENABLED, "mail_last": st["mail_last"], "mail_error": st["mail_error"],
            "mail_recent": recent, "mail_emails": mail_total["n"], "mail_files": int(mail_total["files"]),
            "ocr": q, "pdf_unchecked": unchecked}


@app.post("/api/mail/check")
def mail_check():
    with conn() as c:
        db.set_state(c, "mail_requested", "1")
    return {"ok": True}


@app.post("/api/reprocess")
def reprocess(body: dict = Body(default={})):
    """Queue files for another AI pass (e.g. to extract key details from older files)."""
    scope = body.get("scope", "missing_details")
    docs = "kind IN ('pdf','document','spreadsheet','presentation','email')"
    where = {"missing_details": f"status='done' AND doc_type IS NULL AND {docs}",
             "documents": f"status='done' AND {docs}",
             "errors": "status='error'"}.get(scope)
    if not where:
        raise HTTPException(400, "unknown scope")
    with conn() as c:
        n = c.execute(f"UPDATE items SET status='extracted', error=NULL WHERE {where}").rowcount
    return {"queued": n}


# ---------------------------------------------------------------- files & previews
def _nas_file(item_id):
    with conn() as c:
        row = c.execute("SELECT path, name FROM items WHERE id=%s", (item_id,)).fetchone()
    if not row:
        raise HTTPException(404)
    accounts.check_path(row["path"])
    root = os.path.realpath(config.DATA_ROOT)
    full = os.path.realpath(os.path.join(root, row["path"]))
    if not full.startswith(root + os.sep) or not os.path.isfile(full):
        raise HTTPException(404)
    return full, row["name"]


@app.get("/api/file/{item_id}")
def open_file(item_id: int, download: bool = False):
    full, name = _nas_file(item_id)
    # Never render HTML/SVG from the share inline: they could run scripts in OneNAS's page
    risky = os.path.splitext(name)[1].lower() in (".html", ".htm", ".xhtml", ".svg", ".xml", ".js")
    return FileResponse(full, filename=name,
                        content_disposition_type="attachment" if (download or risky) else "inline",
                        headers={"X-Content-Type-Options": "nosniff"})


@app.get("/api/thumb/{item_id}")
def thumb(item_id: int, size: str = "", why: str = ""):
    with conn() as c:
        row = c.execute("SELECT id, path, ext, mtime, kind, title, left(text_content, 6000) AS text FROM items WHERE id=%s",
                        (item_id,)).fetchone()
    if not row:
        raise HTTPException(404)
    accounts.check_path(row["path"])
    px = thumbs.LARGE if size == "large" else thumbs.SIZE
    out = thumbs.get(row, px)
    if not out:
        if why:     # what went wrong, for a person checking (the file's own name isn't in it)
            return JSONResponse({"thumbnail": False, "type_supported": thumbs.can_thumb(row), "why": thumbs.why(row, px)}, status_code=404)
        raise HTTPException(404)
    return FileResponse(out, media_type="image/jpeg", headers={"Cache-Control": "max-age=604800"})


# ---------------------------------------------------------------- photos & videos (Immich)
@app.get("/api/immich/video/{asset_id}")
def immich_video(asset_id: str, request: Request):
    """Streams Immich's playable version of a video, with seeking (Range) passed through."""
    if not immich.enabled() or not immich.valid_id(asset_id):
        raise HTTPException(404)
    try:
        up = immich.video_stream(asset_id, request.headers.get("range"))
    except Exception:
        raise HTTPException(502, "Couldn't reach Immich")
    if up.status_code not in (200, 206):
        up.close()
        raise HTTPException(404 if up.status_code == 404 else 502)
    headers = {k: up.headers[k] for k in ("Content-Length", "Content-Range", "Accept-Ranges") if k in up.headers}
    headers.setdefault("Accept-Ranges", "bytes")

    def body():
        try:
            yield from up.iter_content(256 * 1024)
        finally:
            up.close()
    return StreamingResponse(body(), status_code=up.status_code, headers=headers,
                             media_type=up.headers.get("Content-Type", "video/mp4"))


# ---------------------------------------------------------------- analytics
@app.get("/api/analytics")
def get_analytics():
    with conn() as c:
        idx = analytics.index_stats(c)
        raw = db.get_state(c, "analytics_volume")
        running = db.get_state(c, "analytics_running") == "1" or db.get_state(c, "analytics_requested") == "1"
    vol = json.loads(raw) if raw else None
    if vol:
        for b in vol.get("backups", []):
            b["status"] = analytics.backup_status(b)
    return {"index": idx, "volume": vol, "running": running, "backup_warn_days": config.BACKUP_WARN_DAYS,
            "groups": analytics.GROUPS}


@app.post("/api/analytics/scan")
def analytics_scan():
    with conn() as c:
        db.set_state(c, "analytics_requested", "1")
    return {"ok": True}


# ---------------------------------------------------------------- map
def _coord(v, lim):
    try:
        f = float(str(v).strip())
    except (TypeError, ValueError):
        return None
    return round(f, 6) if -lim <= f <= lim else None


@app.get("/api/map/points")
def map_points():
    """Geotagged things: Immich photos/videos, plus NAS files whose metadata has GPS
    (files in your photo folders are left to Immich so they don't show twice)."""
    out = {"immich": [], "files": [], "immich_error": None}
    if immich.enabled():
        try:
            out["immich"] = immich.map_markers()
        except Exception as e:
            out["immich_error"] = f"Couldn't get map data from Immich ({type(e).__name__})"
    with conn() as c:
        rows = c.execute("SELECT id, name, kind, path, meta->>'geo:lat' AS lat, meta->>'geo:long' AS lon, meta->'track' AS track "
                         "FROM items WHERE meta ? 'geo:lat' AND meta ? 'geo:long' LIMIT 50000").fetchall()
    skip_photos = immich.enabled()
    for r in rows:
        lat, lon = _coord(r["lat"], 90), _coord(r["lon"], 180)
        if lat is None or lon is None or (lat == 0 and lon == 0):
            continue
        if skip_photos and r["kind"] in ("image", "video") and extract.in_photo_folder(r["path"]):
            continue
        f = {"id": r["id"], "lat": lat, "lon": lon, "name": r["name"], "kind": r["kind"], "folder": os.path.dirname(r["path"])}
        if isinstance(r.get("track"), list) and len(r["track"]) > 1:
            f["track"] = r["track"]
        out["files"].append(f)
    return out


# ---------------------------------------------------------------- photos (Immich)
def _kind(kind):
    return {"photos": "IMAGE", "videos": "VIDEO"}.get(kind)


@app.get("/api/photos")
def photos(q: str = "", kind: str = ""):
    if not immich.enabled():
        return {"enabled": False, "results": []}
    try:
        with conn() as c:
            caps = media_ai.caption_search(c, q) if kind != "videos" else []
        smart = immich.smart_search(q, kind=_kind(kind))
        seen = {p["id"] for p in caps}
        return {"enabled": True, "results": caps + [p for p in smart if p["id"] not in seen]}
    except Exception as e:
        log.warning("photo search failed: %s", e)
        return {"enabled": True, "results": [], "error": f"Couldn't search Immich ({type(e).__name__})"}


@app.get("/api/photos/timeline")
def photo_timeline(page: int = Query(1, ge=1, le=10_000), kind: str = ""):
    if not immich.enabled():
        return {"enabled": False, "items": [], "next": None}
    try:
        res = immich.timeline(page, kind=_kind(kind))
        ids = [a["id"] for a in res["items"]]
        if ids:
            with conn() as c:
                caps = {r["asset_id"]: r["caption"] for r in c.execute(
                    "SELECT asset_id, caption FROM photo_captions WHERE asset_id = ANY(%s)", (ids,))}
            for a in res["items"]:
                a["caption"] = caps.get(a["id"])
        return {"enabled": True, **res}
    except Exception as e:
        log.warning("photo timeline failed: %s", e)
        return {"enabled": True, "items": [], "next": None, "error": f"Couldn't reach Immich ({type(e).__name__})"}


@app.get("/api/immich/asset/{asset_id}")
def immich_asset(asset_id: str):
    if not immich.enabled() or not immich.valid_id(asset_id):
        raise HTTPException(404)
    try:
        return immich.asset(asset_id)
    except Exception:
        raise HTTPException(502, "Couldn't reach Immich")


@app.get("/api/immich/thumb/{asset_id}")
def immich_thumb(asset_id: str, size: str = "thumbnail", kind: str = ""):
    if not immich.enabled() or size not in ("thumbnail", "preview") or not immich.valid_id(asset_id):
        raise HTTPException(404)
    try:
        data, ctype = immich.thumbnail_sized(asset_id, size)
    except Exception:
        # No thumbnail from Immich. For a video, make one from its original (any format ffmpeg reads)
        out = thumbs.immich_video_frame(asset_id) if kind == "video" else None
        if not out:
            raise HTTPException(404)
        return FileResponse(out, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})
    return Response(content=data, media_type=ctype, headers={"Cache-Control": "max-age=86400"})


# ---------------------------------------------------------------- review queue
# How Review can group pending suggestions. Only these fixed SQL expressions are ever used.
GROUP_BY = {
    "to": "regexp_replace(s.to_path, '/?[^/]*$', '')",          # the folder they'd move to
    "from": "regexp_replace(s.from_path, '/?[^/]*$', '')",      # the folder they're in now
    "category": "coalesce(nullif(i.category, ''), '(no category)')",
}


KINDS = ("document", "image", "video", "other")
KIND_GROUPS = {"document": ["pdf", "document", "spreadsheet", "presentation", "finance", "ebook", "email", "calendar", "contact"],
               "image": ["image", "design"], "video": ["video"]}


def _view_filter(f):
    """Review's extra filters, from a saved view or the query string: max_conf, kind, src (text in the
    folder it's in now) and q (text in the file name). Returns SQL and parameters."""
    sql, params = "", []
    try:
        mx = float(f.get("max_conf") if f.get("max_conf") not in (None, "") else 1)
    except (TypeError, ValueError):
        raise HTTPException(400, "bad max_conf")
    if mx < 1:
        sql += " AND s.confidence < %s - 1e-6"
        params.append(max(0.0, mx))
    kind = f.get("kind") or ""
    if kind:
        if kind not in KINDS:
            raise HTTPException(400, "unknown kind")
        if kind == "other":
            sql += " AND coalesce(i.kind, '') <> ALL(%s)"
            params.append([k for g in KIND_GROUPS.values() for k in g])
        else:
            sql += " AND i.kind = ANY(%s)"
            params.append(KIND_GROUPS[kind])
    for k, col in (("src", "regexp_replace(s.from_path, '/?[^/]*$', '')"), ("q", "regexp_replace(s.from_path, '^.*/', '')")):
        v = str(f.get(k) or "").strip()[:200]
        if v:
            sql += f" AND {col} ILIKE %s"
            params.append("%" + v.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
    return sql, params


def _group_filter(by, key, min_conf, extra=None):
    """SQL and parameters for "pending suggestions in this group" (by must be a GROUP_BY key)."""
    sql, params = "s.status = 'pending' AND s.confidence >= %s - 1e-6", [min_conf]   # REAL: 0.9 is 0.8999…
    if extra:
        x, xp = _view_filter(extra)
        sql += x
        params += xp
    if by:
        if by not in GROUP_BY:
            raise HTTPException(400, "unknown grouping")
        if key is not None:
            sql += f" AND {GROUP_BY[by]} = %s"
            params.append(key)
    return sql, params


@app.get("/api/suggestions")
def suggestions(status: str = "pending", limit: int = Query(200, ge=1, le=1000),
                by: str = "", key: str | None = None, min_conf: float = Query(0, ge=0, le=1),
                max_conf: float = Query(1, ge=0, le=1), kind: str = "", src: str = Query("", max_length=200),
                q: str = Query("", max_length=200)):
    extra = {"max_conf": max_conf, "kind": kind, "src": src, "q": q}
    with conn() as c:
        if by or min_conf or any(extra[k] for k in ("kind", "src", "q")) or max_conf < 1:
            where, params = _group_filter(by, key, min_conf, extra)
        else:
            where, params = "s.status = %s", [status]
        return c.execute(
            f"""SELECT s.*, i.summary, i.category, i.tags, i.size, i.ext, i.kind, i.correspondent, i.doc_type
                FROM suggestions s JOIN items i ON i.id = s.item_id
                WHERE {where} ORDER BY s.confidence DESC, s.created_at DESC LIMIT %s""",
            (*params, limit)).fetchall()


@app.get("/api/suggestions/groups")
def suggestion_groups(by: str = "to", min_conf: float = Query(0, ge=0, le=1), max_conf: float = Query(1, ge=0, le=1),
                      kind: str = "", src: str = Query("", max_length=200), q: str = Query("", max_length=200)):
    """Pending suggestions grouped, so a whole group can be approved or rejected at once."""
    if by not in GROUP_BY:
        raise HTTPException(400, "unknown grouping")
    where, params = _group_filter("", None, min_conf, {"max_conf": max_conf, "kind": kind, "src": src, "q": q})
    with conn() as c:
        groups = c.execute(
            f"""SELECT {GROUP_BY[by]} AS key, count(*) AS n, round(avg(s.confidence)::numeric, 2)::float AS avg_conf,
                       (array_agg(regexp_replace(s.from_path, '^.*/', '') ORDER BY s.confidence DESC))[1:3] AS examples
                FROM suggestions s JOIN items i ON i.id = s.item_id
                WHERE {where}
                GROUP BY 1 ORDER BY n DESC, key LIMIT 200""", params).fetchall()
        total = c.execute("SELECT count(*) AS n FROM suggestions WHERE status = 'pending'").fetchone()["n"]
    return {"total": total, "groups": groups}


# ---------------------------------------------------------------- saved Review views
VIEW_KEYS = {"by": str, "min": float, "max": float, "kind": str, "src": str, "q": str}


@app.get("/api/review/views")
def review_views():
    with conn() as c:
        raw = db.get_state(c, "review_views")
    try:
        return json.loads(raw) if raw else []
    except ValueError:
        return []


@app.put("/api/review/views")
def save_review_views(body: list = Body(...)):
    """The named filter sets shown above Review (at most 30)."""
    out = clean_review_views(body)
    with conn() as c:
        db.set_state(c, "review_views", json.dumps(out))
    return out


def clean_review_views(body):
    out = []
    for v in body[:30]:
        if not isinstance(v, dict) or not str(v.get("name") or "").strip():
            raise HTTPException(400, "each view needs a name")
        view = {"name": str(v["name"]).strip()[:60]}
        for k, t in VIEW_KEYS.items():
            if v.get(k) not in (None, ""):
                try:
                    view[k] = t(v[k]) if t is float else str(v[k])[:200]
                except (TypeError, ValueError):
                    raise HTTPException(400, f"bad {k}")
        if view.get("by", "to") not in GROUP_BY or view.get("kind", "") not in ("", *KINDS):
            raise HTTPException(400, "bad grouping or kind")
        for k in ("min", "max"):
            if k in view:
                view[k] = min(1.0, max(0.0, view[k]))
        out.append(view)
    return out


# ---------------------------------------------------------------- rules from Review
# Folders everything lands in: "every file in here goes to X" would be wrong
CATCH_ALL = {"downloads", "download", "desktop", "inbox", "scans", "scan", "scanned", "documents", "docs", "misc",
             "unsorted", "temp", "tmp", "new folder", "camera uploads", "dcim", "camera roll", "uploads", "_inbox", "to sort"}


def _rule_from(c, sid, folder):
    """A rule that files files like this suggestion's into `folder`, matched on the sender the AI
    found or else the folder the file is in now. Returns (rule, description)."""
    s = c.execute("""SELECT s.*, i.correspondent, i.name FROM suggestions s JOIN items i ON i.id = s.item_id
                     WHERE s.id = %s""", (sid,)).fetchone()
    if not s:
        raise HTTPException(404, "no such suggestion")
    folder = organize.safe_rel(folder or posixpath.dirname(s["to_path"]))
    if not folder or not os.path.isdir(os.path.join(config.DATA_ROOT, folder.split("/")[0])):
        raise HTTPException(400, "pick a folder inside an existing top-level folder")
    who = (s["correspondent"] or "").strip()
    src = posixpath.dirname(s["from_path"])
    if len(who) >= 3:
        rule = {"name": f"{who} → {folder}", "field": "any", "match_type": "contains", "pattern": who[:200]}
        describe = f"files from {who}"
    elif src and posixpath.basename(src).lower() not in CATCH_ALL:
        rule = {"name": f"{src} → {folder}", "field": "path", "match_type": "contains", "pattern": (src + "/")[:200]}
        describe = f"files in {src}"
    else:
        raise HTTPException(400, "this file has no sender to match on, and it's in a catch-all folder, so a rule "
                                 "would catch too much. Make one in Rules instead")
    rule.update(target_folder=folder, enabled=True, priority=100, add_tags=[], set_category=None)
    return rule, describe


@app.get("/api/suggestions/{sid}/rule")
def rule_preview(sid: int, folder: str = Query("", max_length=500)):
    with conn() as c:
        rule, describe = _rule_from(c, sid, folder)
        where, params = rules.sql_where(rule)
        n = c.execute(f"""SELECT count(*) AS n FROM suggestions WHERE status = 'pending' AND id <> %s
                          AND item_id IN (SELECT id FROM items WHERE {where})""", (sid, *params)).fetchone()["n"]
    return {"rule": rule, "describe": describe, "folder": rule["target_folder"], "waiting": n}


@app.post("/api/suggestions/{sid}/rule")
def rule_create(sid: int, body: dict = Body(default={})):
    """Make the rule, and point the other waiting suggestions it matches at its folder."""
    with conn() as c:
        rule, _ = _rule_from(c, sid, str(body.get("folder") or ""))
        rules.validate(rule)
        rid = c.execute("""INSERT INTO rules (name, field, match_type, pattern, target_folder, priority)
                           VALUES (%(name)s, %(field)s, %(match_type)s, %(pattern)s, %(target_folder)s, %(priority)s)
                           RETURNING id""", rule).fetchone()["id"]
        rules.invalidate()
        where, params = rules.sql_where(rule)
        moved = c.execute(f"""UPDATE suggestions SET to_path = %s || '/' || regexp_replace(to_path, '^.*/', ''),
                                     reason = %s, confidence = 1.0
                              WHERE status = 'pending' AND item_id IN (SELECT id FROM items WHERE {where})""",
                          (rule["target_folder"], f"Rule: {rule['name']}", *params)).rowcount
    return {"id": rid, "name": rule["name"], "retargeted": moved}


@app.post("/api/suggestions/{sid}/approve")
def approve(sid: int, body: dict = Body(default={})):
    with conn() as c:
        try:
            return {"to_path": organize.approve(c, sid, body.get("to_path"))}
        except (organize.MoveError, OSError) as e:
            raise HTTPException(409, str(e))


@app.post("/api/suggestions/{sid}/reject")
def reject(sid: int):
    with conn() as c:
        organize.reject(c, sid)
    return {"ok": True}


@app.post("/api/suggestions/bulk")
def bulk(body: dict = Body(...)):
    """Approve or reject the given ids, or a whole group: {"group": {"by", "key", "min_conf"}}."""
    action, ids = body.get("action"), body.get("ids") or []
    if action not in ("approve", "reject"):
        raise HTTPException(400, "action must be approve or reject")
    done, failed = [], []
    with conn() as c:
        g = body.get("group")
        if isinstance(g, dict):
            try:
                min_conf = min(1.0, max(0.0, float(g.get("min_conf") or 0)))
            except (TypeError, ValueError):
                raise HTTPException(400, "bad min_conf")
            if g.get("key") is None and not g.get("all"):
                raise HTTPException(400, "pick a group")
            where, params = _group_filter(g.get("by") or "to", None if g.get("all") else str(g["key"]), min_conf,
                                          {k: g.get(k) for k in ("max_conf", "kind", "src", "q")})
            ids = [r["id"] for r in c.execute(
                f"SELECT s.id FROM suggestions s JOIN items i ON i.id = s.item_id WHERE {where} "
                "ORDER BY s.confidence DESC LIMIT 5000", params)]
        for sid in ids:
            try:
                if action == "approve":
                    organize.approve(c, int(sid))
                elif action == "reject":
                    organize.reject(c, int(sid))
                done.append(sid)
            except Exception as e:
                failed.append({"id": sid, "error": str(e)})
    return {"done": done, "failed": failed}


@app.get("/api/sidebar")
def sidebar():
    """The sidebar's bottom card: space on the NAS volume, OneNAS's own backups, and status."""
    with conn() as c:
        raw = db.get_state(c, "analytics_volume")
        ollama_ok = db.get_state(c, "ollama_ok")
    disk = None
    try:
        d = (json.loads(raw) if raw else {}).get("disk") or {}
        if d.get("total"):
            disk = {"used": int(d.get("used") or 0), "total": int(d["total"])}
    except (ValueError, TypeError, AttributeError):
        pass
    b = backups.info()
    last = b["files"][0] if b["files"] else None
    st = b["status"] or {}
    if not b["online"] and not last:
        backup = {"state": "off", "label": "Not backed up"}
    elif st.get("state") == "running":
        backup = {"state": "running", "label": "Backing up…"}
    elif st.get("state") == "failed":
        backup = {"state": "failed", "label": "Last backup failed"}
    elif last:
        backup = {"state": "ok", "label": "Backed up", "day": last["day"], "time": last["time"]}
    else:
        backup = {"state": "off", "label": "Not backed up yet"}
    if b.get("verify"):
        backup["verified"] = {"ok": bool(b["verify"].get("ok")), "at": b["verify"].get("at")}
    return {"disk": disk, "backup": backup, "ai_ok": ollama_ok != "0", "version": __version__}


HISTORY_STATUSES = ("", "approved", "rejected", "failed")


def _history_where(status, q):
    """The WHERE clause for Review's History: a status (or every decision) and text in either path."""
    if status not in HISTORY_STATUSES:
        raise HTTPException(400, "unknown status")
    where, params = ["s.status = %s" if status else "s.status <> 'pending'"], [status] if status else []
    if q.strip():
        like = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append("(s.from_path ILIKE %s OR s.to_path ILIKE %s)")
        params += [like, like]
    return " AND ".join(where), params


@app.get("/api/suggestions/history")
def suggestion_history(status: str = "", q: str = Query("", max_length=300),
                       limit: int = Query(200, ge=1, le=1000), offset: int = Query(0, ge=0)):
    """Decisions made in Review, newest first, each with whether it can be undone."""
    with conn() as c:
        where, params = _history_where(status, q)
        rows = c.execute(
            f"""SELECT s.id, s.item_id, s.from_path, s.to_path, s.status, s.error, s.decided_at, s.confidence,
                       i.ext, i.kind, m.id AS move_id, m.undone_at,
                       EXISTS (SELECT 1 FROM suggestions p WHERE p.item_id = s.item_id AND p.status = 'pending') AS has_pending
                FROM suggestions s LEFT JOIN items i ON i.id = s.item_id
                LEFT JOIN LATERAL (SELECT id, undone_at FROM moves WHERE suggestion_id = s.id ORDER BY id DESC LIMIT 1) m ON true
                WHERE {where} ORDER BY s.decided_at DESC NULLS LAST, s.id DESC LIMIT %s OFFSET %s""",
            (*params, limit, offset)).fetchall()
        counts = {r["status"]: r["n"] for r in c.execute(
            "SELECT status, count(*) AS n FROM suggestions WHERE status <> 'pending' GROUP BY status")}
        total = c.execute(f"SELECT count(*) AS n FROM suggestions s WHERE {where}", params).fetchone()["n"]
    for r in rows:
        r["can_undo"] = not r["has_pending"] and r["item_id"] is not None
    return {"rows": rows, "counts": counts, "total": total}


BULK_UNDO_MAX = 5000


@app.post("/api/suggestions/undo")
def undo_decisions(body: dict = Body(...)):
    """Undo many Review decisions: {"ids": [...]} or {"filter": {"status", "q"}} (everything History
    shows for that filter). Newest first; one that can't be undone is skipped, not fatal."""
    ids, flt = body.get("ids"), body.get("filter")
    with conn() as c:
        if isinstance(ids, list) and ids and not flt:
            if len(ids) > BULK_UNDO_MAX or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
                raise HTTPException(400, f"ids must be up to {BULK_UNDO_MAX} numbers")
            order = c.execute("""SELECT id FROM suggestions WHERE id = ANY(%s) AND status <> 'pending'
                                 ORDER BY decided_at DESC NULLS LAST, id DESC""", (ids,)).fetchall()
        elif isinstance(flt, dict) and not ids:
            where, params = _history_where(str(flt.get("status") or ""), str(flt.get("q") or "")[:300])
            order = c.execute(f"""SELECT s.id FROM suggestions s WHERE {where}
                                  ORDER BY s.decided_at DESC NULLS LAST, s.id DESC LIMIT %s""",
                              (*params, BULK_UNDO_MAX)).fetchall()
        else:
            raise HTTPException(400, "send ids or a filter")
        done = moved = 0
        skipped = []
        for r in order:
            try:
                if organize.reopen(c, r["id"]).startswith("moved back"):
                    moved += 1
                done += 1
            except (organize.MoveError, OSError) as e:
                skipped.append({"id": r["id"], "reason": str(e)})
    return {"ok": True, "done": done, "moved_back": moved, "skipped": len(skipped), "why": skipped[:5]}


@app.post("/api/suggestions/{sid}/undo")
def undo_decision(sid: int):
    with conn() as c:
        try:
            return {"ok": True, "result": organize.reopen(c, sid)}
        except (organize.MoveError, OSError) as e:
            raise HTTPException(409, str(e))


@app.get("/api/moves")
def moves(limit: int = Query(300, ge=1, le=2000)):
    with conn() as c:
        return c.execute("SELECT * FROM moves ORDER BY moved_at DESC LIMIT %s", (limit,)).fetchall()


@app.post("/api/moves/{mid}/undo")
def undo(mid: int):
    with conn() as c:
        try:
            return {"path": organize.undo(c, mid)}
        except (organize.MoveError, OSError) as e:
            raise HTTPException(409, str(e))


# ---------------------------------------------------------------- duplicates
@app.get("/api/duplicates")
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
    return {"groups": groups, "total_groups": tot["groups"], "total_wasted": tot["wasted"]}


@app.post("/api/duplicates/resolve")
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


# ---------------------------------------------------------------- rules
RULE_FIELDS = ("name", "enabled", "field", "match_type", "pattern", "set_category",
               "add_tags", "target_folder", "priority")


def _rule_body(body):
    r = {
        "name": (body.get("name") or "").strip()[:100] or "Untitled rule",
        "enabled": bool(body.get("enabled", True)),
        "field": body.get("field") or "any",
        "match_type": body.get("match_type") or "contains",
        "pattern": (body.get("pattern") or "").strip(),
        "set_category": body.get("set_category") or None,
        "add_tags": [str(t).strip().lower()[:40] for t in body.get("add_tags") or [] if str(t).strip()],
        "target_folder": organize.safe_rel(body.get("target_folder") or "") or None,
        "priority": int(body.get("priority") or 100),
    }
    if r["set_category"] and r["set_category"] not in config.CATEGORIES:
        raise HTTPException(400, "unknown category")
    try:
        rules.validate(r)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return r


@app.get("/api/rules")
def list_rules():
    with conn() as c:
        return c.execute("SELECT * FROM rules ORDER BY priority, id").fetchall()


@app.post("/api/rules")
def create_rule(body: dict = Body(...)):
    r = _rule_body(body)
    with conn() as c:
        row = c.execute(
            f"INSERT INTO rules ({', '.join(RULE_FIELDS)}) VALUES ({', '.join(['%s'] * len(RULE_FIELDS))}) "
            "RETURNING *", [r[k] for k in RULE_FIELDS]).fetchone()
    rules.invalidate()
    return row


@app.put("/api/rules/{rid}")
def update_rule(rid: int, body: dict = Body(...)):
    r = _rule_body(body)
    with conn() as c:
        row = c.execute(
            f"UPDATE rules SET {', '.join(k + '=%s' for k in RULE_FIELDS)} WHERE id=%s RETURNING *",
            [*[r[k] for k in RULE_FIELDS], rid]).fetchone()
    rules.invalidate()
    if not row:
        raise HTTPException(404)
    return row


@app.delete("/api/rules/{rid}")
def delete_rule(rid: int):
    with conn() as c:
        c.execute("DELETE FROM rules WHERE id=%s", (rid,))
    rules.invalidate()
    return {"ok": True}


@app.post("/api/rules/test")
def test_rule(body: dict = Body(...)):
    r = _rule_body(body)
    where, params = rules.sql_where(r)
    with conn() as c:
        try:
            with c.transaction():
                c.execute("SET LOCAL statement_timeout = '15s'")     # a slow pattern can't tie up the database
                n = c.execute(f"SELECT count(*) AS n FROM items WHERE {where}", params).fetchone()["n"]
                sample = c.execute(f"SELECT id, path, name FROM items WHERE {where} "
                                   "ORDER BY mtime DESC NULLS LAST LIMIT 8", params).fetchall()
        except psycopg.errors.QueryCanceled:
            raise HTTPException(400, "That pattern took too long to check. Make it simpler")
    return {"matched": n, "sample": sample}


@app.post("/api/rules/{rid}/apply")
def apply_rule(rid: int):
    with conn() as c:
        r = c.execute("SELECT * FROM rules WHERE id=%s", (rid,)).fetchone()
        if not r:
            raise HTTPException(404)
        try:
            with c.transaction():
                c.execute("SET LOCAL statement_timeout = '60s'")
                return rules.apply_now(c, r)
        except psycopg.errors.QueryCanceled:
            raise HTTPException(400, "That rule took too long to apply. Make its pattern simpler")


# ---------------------------------------------------------------- saved searches
@app.get("/api/saved")
def list_saved():
    with conn() as c:
        return c.execute("SELECT * FROM saved_searches ORDER BY lower(name)").fetchall()


@app.post("/api/saved")
def create_saved(body: dict = Body(...)):
    name = (body.get("name") or "").strip()[:80]
    params = {k: str(v) for k, v in (body.get("params") or {}).items() if v not in (None, "")}
    if not name:
        raise HTTPException(400, "name required")
    with conn() as c:
        return c.execute("INSERT INTO saved_searches (name, params) VALUES (%s, %s) RETURNING *",
                         (name, Jsonb(params))).fetchone()


@app.put("/api/saved/{sid}/watch")
def watch_saved(sid: int, body: dict = Body(...)):
    """The bell: tell me when something new matches this search (through Alerts)."""
    on = bool(body.get("on"))
    with conn() as c:
        r = c.execute("UPDATE saved_searches SET watch = %s, watch_last_id = (SELECT coalesce(max(id), 0) FROM items) "
                      "WHERE id = %s RETURNING *", (on, sid)).fetchone()
    if not r:
        raise HTTPException(404)
    return r


@app.delete("/api/saved/{sid}")
def delete_saved(sid: int):
    with conn() as c:
        c.execute("DELETE FROM saved_searches WHERE id=%s", (sid,))
    return {"ok": True}


# ---------------------------------------------------------------- status
@app.get("/api/config")
def get_config():
    try:
        with conn() as c:
            latest = db.get_state(c, "update_latest") or ""
    except Exception:
        latest = ""
    return {"update_available": bool(updates.ver(latest) and updates.ver(latest) > updates.ver(__version__)),
            "update_latest": latest,"version": __version__, "setup_done": config.SETUP_DONE, "has_password": bool(config.AUTH["hash"]),
            "doc_types": config.DOC_TYPES, "vision_mode": config.VISION_MODE,
            "categories": config.CATEGORIES,
            "immich": immich.enabled(), "immich_url": config.IMMICH_PUBLIC_URL, "media_tabs": config.MEDIA_TABS, "music_menu": config.MUSIC_MENU,
            "thumb_exts": thumbs.thumb_exts(), "me": accounts.me(), "inbox": config.INBOX_FOLDER or "Scans",
            "alerts": notify.enabled()}


@app.get("/api/stats")
def stats():
    with conn() as c:
        status = c.execute("SELECT status, count(*) AS n FROM items GROUP BY status").fetchall()
        cats = c.execute(
            "SELECT coalesce(category,'(untagged)') AS category, count(*) AS n FROM items "
            "GROUP BY 1 ORDER BY n DESC").fetchall()
        kinds = c.execute("SELECT kind, count(*) AS n, coalesce(sum(size),0) AS bytes FROM items "
                          "GROUP BY 1 ORDER BY 3 DESC").fetchall()
        totals = c.execute("SELECT count(*) AS n, coalesce(sum(size),0) AS bytes FROM items").fetchone()
        pending = c.execute("SELECT count(*) AS n FROM suggestions WHERE status='pending'").fetchone()["n"]
        errors = c.execute("SELECT path, error FROM items WHERE status='error' "
                           "ORDER BY updated_at DESC LIMIT 20").fetchall()
        st = {k: db.get_state(c, k) for k in ("last_scan", "scan_running", "ollama_ok")}
        due = c.execute("SELECT count(*) AS n FROM items WHERE expires BETWEEN current_date AND current_date + 30"
                        ).fetchone()["n"]
        missing = c.execute("SELECT count(*) AS n FROM items WHERE status='done' AND doc_type IS NULL AND "
                            "kind IN ('pdf','document','spreadsheet','presentation','email')"
                            ).fetchone()["n"]
    return {"due_30": due, "missing_details": missing, "status": status, "categories": cats, "kinds": kinds, "totals": totals, "pending": pending,
            "errors": errors, "state": st, "categories_all": config.CATEGORIES,
            "immich": immich.enabled()}


@app.post("/api/scan")
def request_scan():
    with conn() as c:
        db.set_state(c, "scan_requested", "1")
    return {"ok": True}


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})
