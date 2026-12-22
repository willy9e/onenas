"""Web UI + JSON API. Run with `uvicorn onenas.api:app --host 0.0.0.0 --port 8080`."""
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from . import (
    __version__,
    accounts,
    apps,
    activity,
    albums,
    ask,
    ask_actions,
    automations,
    changes,
    cleanup,
    auth,
    background,
    backups,
    capture,
    config,
    delivery,
    configbackup,
    connections,
    db,
    extras,
    faces,
    files,
    importer,
    health,
    integrity,
    library,
    locked,
    movein,
    music,
    offsite,
    offsite_files,
    passkeys,
    pdf_forms,
    pdf_tools,
    phone,
    pictures,
    player,
    prefs,
    selfcheck,
    rename,
    reset,
    sensitive,
    responses,
    setup,
    shares,
    similar,
    storage,
    tasks,
    updates,
    uploads,
    versions,
)
from .routes import duplicates, filing_rules, items, photos, review, search, status

log = logging.getLogger("onenas.api")

@asynccontextmanager
async def lifespan(app):
    db.init()          # create or update the schema (safe to run every start)
    with db.connect() as c:
        await run_in_threadpool(extras.start, c)    # the extras added here, fetched if needed and turned on
    if not os.environ.get("ONENAS_TESTS"):
        configbackup.start_snapshots()       # a settings file for each database backup
        offsite.start()                      # copy each new backup off-site, if set up
        tasks.start("web")                   # what's being worked on, for the Tasks page
        files.start()                        # empty the Trash of old things
        accounts.ensure_homes()              # a private folder for each account
        with db.connect() as c:
            storage.tidy_removed(c)          # empty folders where a removed drive was mounted
        versions.start()                     # keep earlier versions of documents
        movein.start()                       # finish a restore: bring its database up to date
    yield


db.want_pool()                         # reuse database connections across requests (db.py)
app = FastAPI(title="OneNAS", version=__version__, lifespan=lifespan)
if responses.ON:                       # tests only: check each reply against schemas.py
    app.add_middleware(responses.CheckResponses)
STATIC = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")
app.include_router(setup.router)
app.include_router(ask_actions.router)
app.include_router(ask.router)
app.include_router(changes.router)
app.include_router(cleanup.router)
app.include_router(updates.router)
app.include_router(backups.router)
app.include_router(connections.router)
app.include_router(health.router)
app.include_router(rename.router)
app.include_router(music.router)
app.include_router(activity.router)
app.include_router(configbackup.router)
app.include_router(accounts.router)
app.include_router(apps.router)
app.include_router(importer.router)
app.include_router(storage.router)
app.include_router(passkeys.router)
app.include_router(prefs.router)
app.include_router(sensitive.router)
app.include_router(shares.router)
app.include_router(capture.router)
app.include_router(offsite.router)
app.include_router(offsite_files.router)
app.include_router(reset.router)
app.include_router(files.router)
app.include_router(locked.router)
app.include_router(similar.router)
app.include_router(integrity.router)
app.include_router(versions.router)
app.include_router(extras.router)
app.include_router(status.router)
app.include_router(search.router)
app.include_router(items.router)
app.include_router(photos.router)
app.include_router(review.router)
app.include_router(duplicates.router)
app.include_router(filing_rules.router)
app.include_router(faces.router)
app.include_router(albums.router)
app.include_router(tasks.router)
for _m in (selfcheck, pictures, uploads, phone, automations, movein, pdf_tools, pdf_forms, library, player):      # 0.20
    app.include_router(_m.router)
extras.attach(app)          # extras' routes join as they're loaded


# Reachable without signing in. The calendar feed and Home Assistant check their own token.
OPEN_EXACT = {"/login", "/sw.js", "/api/login", "/api/health", "/api/auth/state", "/api/passkeys/login/start",
              "/api/passkeys/login/finish", "/api/reset/request", "/api/reset/finish", "/api/send"}    # /api/send: a phone's own key (phone.py)
# /docedit/: the Document editor's server fetching and saving a file; each link carries a signature
# only OneNAS can make (plugins/docedit), checked there
OPEN_PREFIX = ("/static/", "/calendar/", "/api/ha/", "/s/", "/u/", "/docedit/")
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
    ("POST", r"^/api/updates/apply$", "system", "Started an update"),
    ("POST", r"^/api/backups/run$", "system", "Started a backup"),
    ("POST", r"^/api/backups/verify$", "system", "Started a restore check"),
    ("POST", r"^/api/music/organize$", "system", "Looked for where music belongs"),
)]


def add_activity(rows):
    """An extra's changes worth a line in History (extras.py)."""
    ACTIVITY.extend((m, _re.compile(p), k, d) for m, p, k, d in rows)


FILE_PATH = _re.compile(r"^/api/file/(\d+)$")
SHARE_FILE = _re.compile(r"^/s/[\w-]+/f/\d+$")


QUIET = ("/api/tasks", "/api/tasks/now", "/api/stats", "/api/health", "/api/sidebar", "/api/updates/status")   # what an open tab asks on its own


def _record(request, path):
    if path.startswith("/api/") and path not in QUIET:
        background.seen()                    # someone is using the page: background work holds off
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
    resp: Response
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
    if FILE_PATH.match(path) or SHARE_FILE.match(path) or path == "/api/locked/file" or path.startswith("/office/"):
        # The preview drawer shows PDFs in a frame on OneNAS's own page. Other sites still can't.
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        resp.headers.setdefault("Content-Security-Policy", "frame-ancestors 'self'")
    for k, v in SECURITY_HEADERS.items():
        resp.headers.setdefault(k, v)
    return resp


@app.get("/api/health")
def liveness():
    return {"ok": True, "version": __version__}


@app.get("/login")
def login_page():
    return HTMLResponse(delivery.page(STATIC / "login.html"), headers={"Cache-Control": "no-cache"})


@app.get("/sw.js")
def service_worker():
    """Offline mode's service worker (static/sw.js), served from the top so it covers every page."""
    return FileResponse(STATIC / "sw.js", media_type="text/javascript",
                        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})


@app.get("/")
def index():
    return HTMLResponse(delivery.page(STATIC / "index.html"), headers={"Cache-Control": "no-cache"})


# Outermost: compress text replies and set how long the browser keeps static files (delivery.py)
app.add_middleware(delivery.Compress)
