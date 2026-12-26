"""Web UI + JSON API. Run with `uvicorn onenas.api:app --host 0.0.0.0 --port 8080`."""
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

import psycopg
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders

from . import (
    __version__,
    accounts,
    activity,
    addons,
    albums,
    apps,
    ask_actions,
    auth,
    automations,
    background,
    backups,
    capture,
    changes,
    cleanup,
    recycle,
    clients,
    compact,
    config,
    configbackup,
    connections,
    db,
    deadlines,
    delivery,
    diagnostics,
    faces,
    files,
    health,
    importer,
    integrity,
    keeplog,
    library,
    locked,
    meaning,
    memo,
    movein,
    music,
    offsite,
    offsite_files,
    passkeys,
    pdf_forms,
    pdf_password,
    pdf_tools,
    phone,
    pictures,
    player,
    prefs,
    reader,
    rename,
    reset,
    responses,
    selfcheck,
    sensitive,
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
    try:
        db.init()      # create or update the schema (safe to run every start)
    except Exception as e:
        # A backup that has been put back and can't be brought up to this version: the way back from it is on the pages, so
        # they're there all the same after a restart. It's tried again all the time (movein.start)
        if not movein.unfinished():
            raise
        log.warning("starting on a restored backup that couldn't be brought up to this version: %s", e)
    with db.connect() as c:
        await run_in_threadpool(addons.start, c)    # the add-ons added here, fetched if needed and turned on
    if not os.environ.get("ONENAS_TESTS"):
        configbackup.start_snapshots()       # a settings file for each database backup
        offsite.start()                      # copy each new backup off-site, if set up
        keeplog.start("web")
        tasks.start("web")                   # what's being worked on, for the Tasks page
        tasks.OFTEN.append(_mind_reader)
        tasks.OFTEN.append(storage.pass_on)      # the worker wants to know which disks are in the drives' places
        tasks.RESTS.append(addons.catch_up)      # an add-on that couldn't be fetched at start: again, until it's here
        tasks.RESTS.append(pictures.chip_model)  # the graphics chip's model, when the chip is on and it isn't here
        files.start()                        # empty the Trash of old things
        accounts.ensure_homes()              # a private folder for each account
        storage.start()                      # empty folders where a removed drive was mounted
        with db.connect() as c:
            importer.settle(c)               # an import that was cut off when OneNAS last stopped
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
app.include_router(deadlines.router)
app.include_router(changes.router)
app.include_router(cleanup.router)
app.include_router(recycle.router)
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
app.include_router(addons.router)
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
for _m in (selfcheck, diagnostics, compact, pictures, meaning, uploads, phone, automations, movein, pdf_tools, pdf_forms, pdf_password, library, player):      # 0.20
    app.include_router(_m.router)
addons.attach(app)          # add-ons' routes join as they're loaded


# Reachable without signing in. The calendar feed and Home Assistant check their own token.
OPEN_EXACT = {"/login", "/sw.js", "/api/login", "/api/health", "/api/auth/state", "/api/passkeys/login/start",
              "/api/passkeys/login/finish", "/api/reset/request", "/api/reset/finish", "/api/send"}    # /api/send: a phone's own key (phone.py)
# /docedit/: the Document editor's server fetching and saving a file; each link carries a signature
# only OneNAS can make (addons/docedit), checked there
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
# password and two-step changes, and settings are logged where they happen (setup.py). So is what's done to many
# files at once (Review in bulk, Tidy names, Duplicates): that answers also when it could be done to none of them.
import re as _re

ACTIVITY = [(m, _re.compile(p), k, d) for m, p, k, d in (
    ("POST", r"^/api/suggestions/(\d+)/approve$", "move", "Approved a filing suggestion (#{0})"),
    ("POST", r"^/api/suggestions/(\d+)/undo$", "move", "Undid a Review decision (#{0})"),
    ("POST", r"^/api/moves/(\d+)/undo$", "move", "Undid a move (#{0})"),
    ("POST", r"^/api/rules$", "settings", "Made a filing rule"),
    ("PUT", r"^/api/rules/(\d+)$", "settings", "Changed a filing rule (#{0})"),
    ("DELETE", r"^/api/rules/(\d+)$", "settings", "Deleted a filing rule (#{0})"),
    ("POST", r"^/api/suggestions/(\d+)/rule$", "settings", "Made a filing rule from Review"),
    ("POST", r"^/api/updates/apply$", "system", "Started an update"),
    ("POST", r"^/api/updates/system$", "system", "Changed or started the system tools' refresh"),
    ("POST", r"^/api/backups/run$", "system", "Started a backup"),
    ("POST", r"^/api/backups/verify$", "system", "Started a restore check"),
    ("POST", r"^/api/music/organize$", "system", "Looked for where music belongs"),
)]


def add_activity(rows):
    """An add-on's changes worth a line in History (addons.py)."""
    ACTIVITY.extend((m, _re.compile(p), k, d) for m, p, k, d in rows)


FILE_PATH = _re.compile(r"^/api/file/(\d+)$")
SHARE_FILE = _re.compile(r"^/s/[\w-]+/f/\d+$")


def _mind_reader() -> None:
    """The document reader rests while there's nothing to read (reader.py)."""
    with db.connect() as c:
        reader.mind(c, updates.info(c)["updater_online"])


# What a page sends by itself while you watch or listen: no reason for the background loops to look again
NO_WAKE = ("/api/login", "/api/logout", "/api/play/", "/api/library/progress", "/api/library/seen", "/api/music/position", "/api/prefs", "/api/ask", "/api/selfcheck")
# What an open tab asks on its own. Not somebody using OneNAS: Settings watching how far search by meaning or
# photo search has got (the last three) would hold off the very work it's watching.
QUIET = ("/api/tasks", "/api/tasks/now", "/api/stats", "/api/health", "/api/sidebar", "/api/updates/status",
         "/api/meaning", "/api/pictures", "/api/pictures/chip")
# The same for the pages that ask again by themselves for as long as they're open: Status as often as you've set it (the
# iPhone app's asks for the checks and for updates too), Remote access, and while something is under way Import, Move in,
# Analytics, off-site copies, Apps, Updates, AI, System check (it compacts the database) and a document whose editor is
# still starting. Only the asking (GET): pressing a button on one of them is using OneNAS.
WATCHED = ("/api/ai", "/api/ai/pull", "/api/analytics", "/api/apps", "/api/backups", "/api/database", "/api/docedit/status",
           "/api/drives", "/api/import", "/api/intake", "/api/integrity", "/api/move", "/api/offsite", "/api/offsite/files",
           "/api/remote", "/api/selfcheck", "/api/storage", "/api/updates")
# Some of what a page asks again is also what somebody asks who opens another one: the iPhone app's Cloud drives reads the
# settings every few seconds while a copy runs. That can't go by the address, so an app says it with this header: 1.
BY_ITSELF = "x-onenas-by-itself"
# Of what a page sends by itself, what moves, removes or marks no file: the Map's kept list stays good
# through these (memo.touched). Ask isn't among them: what it's asked to do can move files.
NO_TOUCH = ("/api/play/", "/api/library/progress", "/api/library/seen", "/api/music/position", "/api/prefs")


def _asked_by_itself(request, path):
    """Whether this comes from a page that's open, and not from somebody who's using OneNAS."""
    return path in QUIET or (request.method == "GET" and (path in WATCHED or request.headers.get(BY_ITSELF) == "1"))


def _to_record(request, path):
    """The line in the activity log a request is worth, as a function to run, or None (most requests)."""
    if path.startswith("/api/") and not _asked_by_itself(request, path):
        background.seen()                    # someone is using the page: background work holds off
    if request.method == "GET":
        m = FILE_PATH.match(path)
        rng = request.headers.get("range") or ""
        if m and (not rng or rng.startswith("bytes=0-")):        # not the rest of a video already logged
            return lambda: _record_open(int(m.group(1)), request)
        return None
    for meth, rx, kind, desc in ACTIVITY:
        if meth == request.method and (mm := rx.match(path)):
            return lambda: activity.log(kind, desc.format(*mm.groups()), request)
    return None


def _record_open(item_id, request):
    with db.connect() as c:
        row = c.execute("SELECT path FROM items WHERE id=%s", (item_id,)).fetchone()
    if row:         # a picture that plays under the mouse asks for the file too, and says so (livePlay in photos.ts): nobody opened it
        activity.log("download", f"{'Played a preview of' if request.query_params.get('preview') else 'Opened'} {row['path']}", request, dedupe=600)


def _refresh_settings(max_age):
    try:
        with db.connect() as c:
            config.refresh(c, max_age=max_age)
    except Exception:
        pass


class Guard:
    """Every request: who's asking and whether they may, the security headers, and the activity log.
    Plain ASGI, not @app.middleware("http"): that copies each piece of a reply through a queue, which
    slows big files and adds to every thumbnail."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if via := clients.forwarded(scope):           # came through a proxy: whose request is it?
            if clients.stale():
                await run_in_threadpool(clients.refresh)
            scope = clients.real(scope, via)
        request = Request(scope, receive)
        # The path routing uses. (request.url is rebuilt from the Host header, which a client can fake.)
        path = scope.get("path") or "/"
        no, user = await self.check(request, path)
        if no is None and scope["method"] not in SAFE_METHODS and path.startswith("/api/") and not path.startswith(NO_WAKE):
            await run_in_threadpool(tasks.wake)      # something's being changed: the background loops look again now

        async def out(msg):
            if msg["type"] == "http.response.start":
                if user is not None and scope["method"] not in SAFE_METHODS and path.startswith("/api/") and not path.startswith(NO_TOUCH):
                    memo.touched()                   # ...and now it has been changed: the Map's list from before isn't shown again
                h = MutableHeaders(raw=msg["headers"])
                if FILE_PATH.match(path) or SHARE_FILE.match(path) or path == "/api/locked/file" or path.startswith("/office/"):
                    # The preview drawer shows PDFs in a frame on OneNAS's own page. Other sites still can't.
                    h.setdefault("X-Frame-Options", "SAMEORIGIN")
                    h.setdefault("Content-Security-Policy", "frame-ancestors 'self'")
                for k, v in SECURITY_HEADERS.items():
                    h.setdefault(k, v)
                if path.startswith("/api/") and (kind := h.get("content-type", "")) and not kind.startswith(("image/", "video/", "audio/")):
                    # An answer is for now. The page somebody goes Back to takes the ones the browser still has, without
                    # asking: "nobody is signed in" from before they signed in, or a list of whoever was before them.
                    # So is what's made when it's asked for: a year's papers for the taxes, a list for the insurance.
                    h.setdefault("Cache-Control", "no-store")
                if user is not None and "no-store" not in h.get("cache-control", ""):
                    # A small picture, say, that the browser may keep for days, or a file, which it asks about each time
                    # but not when somebody goes Back to it or opens a closed tab again: it's kept for the cookie it came
                    # with. Signed out, or signed in as somebody else, the browser asks again, and is told no.
                    h.add_vary_header("Cookie")
                if user is not None and msg["status"] < 400:
                    note = _to_record(request, path)
                    if note:
                        try:
                            await run_in_threadpool(note)
                        except Exception:
                            pass
            await send(msg)

        if user is not None:
            accounts.CURRENT.set(user)
        await (no or self.app)(scope, receive, out)

    async def check(self, request, path):
        """(the reply that says no, or None; the signed-in account, or None)"""
        if time.time() - config._refreshed > 10:      # pick up settings saved by the other container
            await run_in_threadpool(_refresh_settings, 10)
        if _cross_site(request):
            return JSONResponse({"detail": "Request blocked: it came from another website"}, status_code=403), None
        if path in OPEN_EXACT or path.startswith(OPEN_PREFIX):
            return None, None
        if not auth.has_password():                   # double-check before treating this as a new install
            await run_in_threadpool(_refresh_settings, 0)
            if not auth.has_password() and path in SETUP_EXACT:
                return None, None
        user = await run_in_threadpool(setup.who, request)
        if user is None:
            if path.startswith("/api/"):
                msg = "Please sign in" if auth.has_password() else "Create a password first"
                return JSONResponse({"detail": msg, "needs_password": not auth.has_password()}, status_code=401), None
            return RedirectResponse("/login"), None
        if path.startswith("/api/") and not accounts.allowed(user, request.method, path):
            return JSONResponse({"detail": "Your account can't do that. Ask the owner."}, status_code=403), None
        if user["role"] != "owner" and path.startswith("/api/items/") and not await run_in_threadpool(accounts.item_open, user, path):
            return JSONResponse({"detail": "not found"}, status_code=404), None
        return None, user


app.add_middleware(Guard)
FileResponse.chunk_size = 1 << 20          # big files in 1 MB pieces (Starlette's 64 KB costs a thread hop each)


@app.exception_handler(psycopg.DataError)
async def zero_byte(request: Request, e: psycopg.DataError) -> JSONResponse:
    """A zero byte (NUL) in what was sent, in a name or a search, say: no text in the database can hold one. psycopg refuses it
    in a text, the database in JSON, and here that's said in words, whatever was asked for. Anything else the database finds
    wrong with a value is still a server error."""
    if not isinstance(e, psycopg.errors.UntranslatableCharacter) and (e.sqlstate or "NUL (0x00)" not in str(e)):
        raise e
    # should it ever have come from somewhere else (a file, a model's answer), this is what's left to find that by
    log.warning("%s %s: %s", request.method, getattr(request.scope.get("route"), "path", ""), str(e).split("\n")[0])
    return JSONResponse({"detail": "There's a character in it that no text can hold (NUL)"}, status_code=400)


@app.get("/api/health")
def liveness():
    return {"ok": True, "version": __version__}


# For the sign-in page and the app: not to be kept. A browser that keeps a page shows it again just as it was when somebody
# goes Back, after signing out too: with the password still in it, or the pictures of whoever was signed in. (Safari keeps
# it all the same over plain http: signed-out.ts in the web app sees to that.)
NOT_KEPT = {"Cache-Control": "no-store"}


@app.get("/login")
def login_page():
    return HTMLResponse(delivery.page(STATIC / "login.html"), headers=NOT_KEPT)


@app.get("/sw.js")
def service_worker():
    """Offline mode's service worker (static/sw.js), served from the top so it covers every page."""
    return FileResponse(STATIC / "sw.js", media_type="text/javascript",
                        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})


@app.get("/")
def index():
    return HTMLResponse(delivery.page(STATIC / "index.html"), headers=NOT_KEPT)


# Outermost: compress text replies and set how long the browser keeps static files (delivery.py)
app.add_middleware(delivery.Compress)
