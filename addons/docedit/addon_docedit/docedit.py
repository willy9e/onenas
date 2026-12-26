"""Edit Word, Excel, PowerPoint and PDF files in OneNAS, with ONLYOFFICE Docs.

ONLYOFFICE Document Server runs in its own container (compose.json, started by the updater:
onenas/addon_services.py). The browser reaches it through OneNAS at /office/ (proxy() and
proxy_ws() below), so it works over the same address and HTTPS as the rest of OneNAS and needs no
port of its own. The server fetches the file from OneNAS and hands back the edited one over the
Docker network (/docedit/file and /docedit/save), each request carrying a signature only OneNAS
can make; the server's own messages are signed too (JWT, with the secret in state/docedit.env,
which only OneNAS and the server read).

Saving keeps the file as it was among its earlier versions first (Settings → Versions), so an edit
can be undone.
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import hmac
import json
import logging
import os
import secrets
import tempfile
import time
import weakref
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import requests
from fastapi import APIRouter, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from onenas import accounts, activity, addon_services, config, db, extract, intake, organize, versions

log = logging.getLogger("onenas.docedit")
router = APIRouter()

DS = os.environ.get("DOCEDIT_URL", "http://docedit")                  # the server, inside Docker
SELF = os.environ.get("DOCEDIT_CALLBACK", "http://web:8080")         # OneNAS, as the server reaches it
PREFIX = "/office"
LINK_HOURS = 12
SAVE_DAYS = 30            # a document may stay open for days: what's written in it is saved when it's closed, by the link from its opening

WORD = {".docx", ".doc", ".docm", ".dotx", ".dot", ".odt", ".ott", ".rtf", ".txt", ".html", ".htm", ".epub", ".fb2"}
CELL = {".xlsx", ".xls", ".xlsm", ".xltx", ".xlt", ".ods", ".ots", ".csv"}
SLIDE = {".pptx", ".ppt", ".pptm", ".potx", ".pot", ".odp", ".otp", ".ppsx", ".pps"}
PDF = {".pdf", ".djvu", ".xps", ".oxps"}
# Kept in their own format when saved; others (.doc, .xls, .ppt, .rtf…) open read-only, with a
# "Save a copy as .docx/.xlsx/.pptx" offered instead, since ONLYOFFICE writes only modern formats.
EDITABLE = {".docx", ".docm", ".dotx", ".odt", ".xlsx", ".xlsm", ".xltx", ".ods", ".csv", ".pptx", ".pptm", ".potx", ".odp", ".pdf", ".txt"}
CONVERT_TO = {**{e: "docx" for e in WORD - EDITABLE}, **{e: "xlsx" for e in CELL - EDITABLE}, **{e: "pptx" for e in SLIDE - EDITABLE}}


def doc_type(ext: str) -> str | None:
    e = ext.lower()
    return "word" if e in WORD else "cell" if e in CELL else "slide" if e in SLIDE else "pdf" if e in PDF else None


# ---------------------------------------------------------------- the shared secret
def _env_file() -> Path:
    return Path(config.env("STATE_DIR", "/state")) / "docedit.env"


def secret() -> str:
    """The secret OneNAS and the ONLYOFFICE server sign their messages with (made once)."""
    f = _env_file()
    try:
        for line in f.read_text().splitlines():
            if line.startswith("JWT_SECRET="):
                return line.split("=", 1)[1].strip()
    except OSError:
        pass
    s = secrets.token_hex(32)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(f"JWT_SECRET={s}\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, f)
    return s


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def jwt_sign(payload: dict[str, Any]) -> str:
    head = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    body = _b64(json.dumps(payload, separators=(",", ":"), default=str).encode())
    sig = hmac.new(secret().encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
    return f"{head}.{body}.{_b64(sig)}"


def jwt_read(token: str) -> dict[str, Any]:
    """The payload of a token the ONLYOFFICE server signed; refused if the signature is wrong."""
    try:
        head, body, sig = token.split(".")
        want = hmac.new(secret().encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(_b64(want), sig):
            raise ValueError("signature")
        if json.loads(base64.urlsafe_b64decode(head + "==")).get("alg") != "HS256":
            raise ValueError("alg")
        return json.loads(base64.urlsafe_b64decode(body + "=="))
    except Exception:
        raise HTTPException(403, "bad token")


def link_sig(item_id: int, key: str, until: int, what: str, by: str = "") -> str:
    msg = (f"{what}:{item_id}:{key}:{until}" + (f":{by}" if by else "")).encode()
    return hmac.new(secret().encode(), msg, hashlib.sha256).hexdigest()[:40]


def _check_link(item_id: int, key: str, until: int, sig: str, what: str, by: str = "") -> None:
    # as bytes: a letter like ö in text is an error to compare_digest, not a difference
    if until < time.time() or not hmac.compare_digest(link_sig(item_id, key, until, what, by).encode(), (sig or "").encode()):
        raise HTTPException(403, "link expired")


# ---------------------------------------------------------------- the server
def running() -> bool:
    try:
        return requests.get(f"{DS}/healthcheck", timeout=3).text.strip() == "true"
    except requests.RequestException:
        return False


@router.get("/api/docedit/status")
def status():
    st = addon_services.status("docedit")
    return {"running": running(), **st}


@router.post("/api/docedit/start")
def start():
    """Ask again for the server to be started (after an error, say)."""
    if not accounts.runs_it():
        raise HTTPException(403, "Only the owner can do that")
    secret()
    with db.connect() as c:
        st = Path(config.env("STATE_DIR", "/state"))
        (st / "addons-applied").unlink(missing_ok=True)
        addon_services.request(c)
    return {"ok": True}


def installed(conn) -> None:
    """Added: make the secret (the server's env file) before the updater starts it."""
    secret()


# ---------------------------------------------------------------- opening a file
def _item(conn, item_id: int) -> dict[str, Any]:
    it = conn.execute("SELECT id, path, name, ext, size, mtime, hash FROM items WHERE id = %s", (item_id,)).fetchone()
    if not it:
        raise HTTPException(404, "not found")
    accounts.check_path(it["path"])
    from onenas import locked
    if locked.is_locked(conn, it["path"]):
        raise HTTPException(403, "That file is in a locked folder")
    return dict(it)


def doc_key(it: dict[str, Any]) -> str:
    """ONLYOFFICE's name for this version of the file: a new one each time the file changes, so a
    stale copy in its cache is never opened."""
    stamp = f"{it['id']}:{it.get('hash') or ''}:{it.get('size')}:{it['mtime'].timestamp() if it.get('mtime') else 0}"
    return hashlib.sha256(stamp.encode()).hexdigest()[:20]


@router.get("/api/docedit/config/{item_id}")
def editor_config(item_id: int, request: Request, mode: str = "edit"):
    """What the page hands ONLYOFFICE's editor to open this file (signed)."""
    with db.connect() as c:
        it = _item(c, item_id)
    ext = (it["ext"] or "").lower()
    dt = doc_type(ext)
    if not dt:
        raise HTTPException(400, "ONLYOFFICE can't open this kind of file")
    u = accounts.current()
    can_edit = mode == "edit" and ext in EDITABLE and accounts.may("organize", it["path"])
    by = str(u.get("id") or "owner")
    key = doc_key(it)
    now = int(time.time())
    until, save_until = now + LINK_HOURS * 3600, now + SAVE_DAYS * 24 * 3600
    cfg: dict[str, Any] = {
        "document": {
            "fileType": ext.lstrip("."), "key": key, "title": it["name"],
            "url": f"{SELF}/docedit/file/{item_id}?k={key}&u={until}&s={link_sig(item_id, key, until, 'file')}",
            "permissions": {"edit": can_edit, "download": True, "print": True, "comment": can_edit, "review": can_edit},
        },
        "documentType": dt,
        "editorConfig": {
            "mode": "edit" if can_edit else "view",
            "lang": "en",
            "callbackUrl": f"{SELF}/docedit/save/{item_id}?k={key}&u={save_until}&by={by}&s={link_sig(item_id, key, save_until, 'save', by)}",
            "user": {"id": by, "name": u.get("display") or u.get("name") or "Owner"},
            "customization": {"forcesave": True, "autosave": True, "compactHeader": True, "uiTheme": "theme-system",
                              "goback": False, "feedback": False, "help": False, "chat": False},
        },
    }
    cfg["token"] = jwt_sign(cfg)
    return {"config": cfg, "api": f"{PREFIX}/web-apps/apps/api/documents/api.js", "editable": can_edit,
            "convert_to": CONVERT_TO.get(ext), "running": True}


@router.get("/docedit/file/{item_id}")
def serve_file(item_id: int, k: str = "", u: int = 0, s: str = ""):
    """The file, for the ONLYOFFICE server (no sign-in; the link's signature is the permission)."""
    _check_link(item_id, k, u, s, "file")
    with db.connect() as c:
        it = c.execute("SELECT id, path, name, ext, size, mtime, hash FROM items WHERE id = %s", (item_id,)).fetchone()
    if not it or doc_key(dict(it)) != k:
        raise HTTPException(404, "changed since it was opened")
    full = os.path.join(config.DATA_ROOT, it["path"])
    if not os.path.isfile(full):
        raise HTTPException(404, "missing")
    # a person's file, like any that OneNAS sends: whatever passes it on to the server isn't to keep a copy
    return FileResponse(full, filename=it["name"], headers={"Cache-Control": "private, no-store"})


# ---------------------------------------------------------------- saving
def _fetch_edited(url: str) -> bytes:
    """The edited file from the server. Its link names the address the browser used (through
    /office/); fetch the same path from the server directly."""
    p = urlsplit(url)
    path = p.path[len(PREFIX):] if p.path.startswith(PREFIX + "/") else p.path
    r = requests.get(f"{DS}{path}" + (f"?{p.query}" if p.query else ""), timeout=120)
    r.raise_for_status()
    return r.content


def save_bytes(conn, item_id: int, data: bytes, who: str = "") -> str:
    """Write the edited file over the original, keeping what that holds now as an earlier version, also when OneNAS
    hasn't read it since it changed. One that can't be kept isn't written over. When the save doesn't work out it's
    an OSError, the file is as it was, and the activity log says so: nobody may be looking at the editor any more."""
    it = conn.execute("SELECT id, path, ext, hash, size, mtime FROM items WHERE id = %s", (item_id,)).fetchone()
    if not it:
        raise HTTPException(404, "not found")
    full = os.path.join(config.DATA_ROOT, it["path"])
    tmp = ""
    try:
        if not versions._keep_now(conn, it):
            raise OSError("it couldn't be kept as an earlier version first")
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(full), prefix=".onenas-edit-")
        with os.fdopen(fd, "wb") as out:
            out.write(data)
        intake.match_owner(tmp, full if os.path.exists(full) else os.path.dirname(full))        # it stays whose it was
        os.replace(tmp, full)
    except OSError as e:
        if tmp:                         # under its hidden name nobody would see it there, or clear it
            with contextlib.suppress(OSError):
                os.unlink(tmp)
        log.warning("couldn't save the edited %s: %s", it["path"], e)
        activity.log("edit", f"Couldn't save {it['path']} from the document editor: {e.strerror or e}. The file is as it was", conn=conn)
        raise
    st = os.stat(full)
    h = extract.file_hash(full, st.st_size)
    conn.execute("UPDATE items SET hash = %s, size = %s, mtime = %s, status = 'new', updated_at = now() WHERE id = %s",
                 (h, st.st_size, datetime.fromtimestamp(st.st_mtime, timezone.utc), item_id))
    activity.log("edit", f"Edited {it['path']}" + (f" ({who})" if who else ""))
    return it["path"]


# One save of a document at a time, in the order the server reported them: the last to come is the newest, however
# long the one before it takes. (A document's turn is kept for as long as a save of it is waited for.)
_saving: weakref.WeakValueDictionary[int, asyncio.Lock] = weakref.WeakValueDictionary()


def _may_save(conn, item_id: int, users: list[str]) -> bool:
    """Whether those who changed the document may still do that: their account can have been turned off, or got other
    switches or folders, while it was open."""
    it = conn.execute("SELECT path FROM items WHERE id = %s", (item_id,)).fetchone()
    if not it:
        return False
    who = [accounts.by_key(conn, "owner" if x == "owner" else f"user:{x}") if x == "owner" or x.isdecimal() else None for x in users]
    return all(u is not None and accounts.may("organize", it["path"], u) for u in who)


def _save_edited(item_id: int, url: str, users: list[str]) -> bool:
    """Fetch the document the server has saved and write it over the original. False when either didn't work out."""
    with db.connect() as c:
        if not _may_save(c, item_id, users):
            activity.log("edit", "Didn't save a document from the editor: whoever changed it can't change that file any more", conn=c, who="")
            return False
    who = ", ".join(users)
    try:
        content = _fetch_edited(url)
    except requests.RequestException as e:
        log.warning("couldn't fetch the edited file: %s", e)
        return False
    with db.connect() as c:
        try:
            save_bytes(c, item_id, content, who=who)
        except OSError:
            return False
    return True


@router.post("/docedit/save/{item_id}")
async def callback(item_id: int, request: Request, k: str = "", u: int = 0, s: str = "", by: str = ""):
    """The server's report on an open file. Status 2 (everyone closed it) and 6 (saved while open)
    carry the edited file. Always answered {"error": 0} once handled, as ONLYOFFICE expects."""
    _check_link(item_id, k, u, s, "save", by)
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(400, "bad body")
    tok = body.get("token") or (request.headers.get("AuthorizationJwt", "").removeprefix("Bearer ").strip())
    if not tok:
        raise HTTPException(403, "unsigned")
    data = jwt_read(tok)
    data = data.get("payload", data)
    if data.get("key") != k:
        raise HTTPException(403, "wrong document")
    st = int(data.get("status") or 0)
    if st in (2, 6) and data.get("url"):
        # Who changed it last. The link is of whoever opened it last, who may only be looking
        users = [str(x) for x in (data.get("users") or [])] or [by or "owner"]
        turn = _saving.get(item_id) or _saving.setdefault(item_id, asyncio.Lock())
        async with turn:
            # Not here, where every request of everybody's is answered from: the server may take two minutes over the file
            if not await run_in_threadpool(_save_edited, item_id, str(data["url"]), users):
                return JSONResponse({"error": 1})            # the editor tells whoever has it open
    return {"error": 0}


# ---------------------------------------------------------------- "save a copy as" (.doc → .docx…)
@router.post("/api/docedit/convert/{item_id}")
def convert(item_id: int):
    """A modern copy of an old-format file (report.doc → report.docx) beside it, to edit."""
    with db.connect() as c:
        it = _item(c, item_id)
    accounts.need("add", it["path"])
    ext = (it["ext"] or "").lower()
    to = CONVERT_TO.get(ext)
    if not to:
        raise HTTPException(400, "Nothing to convert")
    key = doc_key(it)
    until = int(time.time()) + 600
    url = f"{SELF}/docedit/file/{item_id}?k={key}&u={until}&s={link_sig(item_id, key, until, 'file')}"
    req = {"async": False, "filetype": ext.lstrip("."), "key": key + "c", "outputtype": to, "title": it["name"], "url": url}
    try:
        r = requests.post(f"{DS}/converter", json={"token": jwt_sign(req)}, headers={"Accept": "application/json"}, timeout=180)
        out = r.json()
    except (requests.RequestException, ValueError) as e:
        raise HTTPException(502, f"The editor couldn't convert it: {e}")
    if out.get("error") or not out.get("fileUrl"):
        raise HTTPException(502, f"The editor couldn't convert it (error {out.get('error')})")
    try:
        data = _fetch_edited(out["fileUrl"])
    except requests.RequestException as e:
        raise HTTPException(502, f"The editor couldn't convert it: {e}")
    folder = os.path.dirname(os.path.join(config.DATA_ROOT, it["path"]))
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".onenas-edit-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        intake.match_owner(tmp, folder)
        full = organize.place(tmp, os.path.join(folder, f"{os.path.splitext(it['name'])[0]}.{to}"))
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    rel = os.path.relpath(full, config.DATA_ROOT)
    from onenas import scanner
    with db.connect() as c:
        new_id = scanner.index_one(c, rel)
    activity.log("edit", f"Made {rel} from {it['path']}")
    return {"ok": True, "path": rel, "id": new_id}


# ---------------------------------------------------------------- /office/: the server, through OneNAS
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers",
       "transfer-encoding", "upgrade", "host", "content-length", "cookie"}


def _fwd_headers(request: Request) -> dict[str, str]:
    h = {k: v for k, v in request.headers.items() if k.lower() not in HOP}
    h["X-Forwarded-Host"] = request.headers.get("host", "")
    h["X-Forwarded-Proto"] = request.headers.get("x-forwarded-proto") or request.url.scheme
    h["X-Forwarded-Prefix"] = PREFIX
    return h


@router.api_route(PREFIX + "/{rest:path}", methods=["GET", "POST", "PUT", "HEAD", "OPTIONS"], include_in_schema=False)
async def proxy(rest: str, request: Request):
    """ONLYOFFICE's pages, scripts and fonts for the editor in the browser (signed-in only: this
    path isn't open, so OneNAS's sign-in check runs first)."""
    if ".." in rest.split("/"):
        raise HTTPException(400, "bad path")
    body = await request.body() if request.method in ("POST", "PUT") else None
    try:
        r = await run_in_threadpool(lambda: requests.request(
            request.method, f"{DS}/{rest}", params=list(request.query_params.multi_items()), headers=_fwd_headers(request),
            data=body, stream=True, timeout=(5, 300), allow_redirects=False))
    except requests.RequestException:
        return Response("The document editor isn't running yet.", status_code=503, media_type="text/plain")
    out = {k: v for k, v in r.headers.items() if k.lower() not in HOP | {"content-encoding", "x-frame-options"}}
    if r.headers.get("content-encoding"):
        out["content-encoding"] = r.headers["content-encoding"]
    return StreamingResponse(r.raw.stream(64 * 1024, decode_content=False), status_code=r.status_code,
                             headers=out, background=BackgroundTask(r.close))


@router.websocket(PREFIX + "/{rest:path}")
async def proxy_ws(ws: WebSocket, rest: str):
    """ONLYOFFICE's live connection (typing, co-editing, saving). WebSockets skip OneNAS's
    sign-in middleware, so the session is checked here."""
    from onenas import auth
    with db.connect() as c:
        user = auth.session_user(c, ws.cookies.get(auth.COOKIE, ""))
    origin = ws.headers.get("origin")                 # another site's page may open one with this browser's cookie
    foreign = origin is not None and urlsplit(origin).netloc.lower() != (ws.headers.get("host") or "").lower()
    if user is None or foreign or ".." in rest.split("/"):
        await ws.close(code=4401)
        return
    from websockets.asyncio.client import connect
    q = ws.url.query
    target = f"{DS.replace('http', 'ws', 1)}/{rest}" + (f"?{q}" if q else "")
    hdrs = {"X-Forwarded-Host": ws.headers.get("host", ""), "X-Forwarded-Proto": "https" if ws.url.scheme == "wss" else "http",
            "X-Forwarded-Prefix": PREFIX}
    await ws.accept()
    try:
        async with connect(target, additional_headers=hdrs, max_size=None, open_timeout=10) as up:
            async def down():
                async for m in up:
                    await (ws.send_bytes(m) if isinstance(m, bytes) else ws.send_text(m))

            async def upward():
                while True:
                    m = await ws.receive()
                    if m["type"] == "websocket.disconnect":
                        return
                    await up.send(m["bytes"] if m.get("bytes") is not None else m.get("text") or "")
            tasks = [asyncio.create_task(down()), asyncio.create_task(upward())]
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in pending:
                t.cancel()
    except Exception as e:
        log.info("editor connection ended: %s", e)
    try:
        await ws.close()
    except Exception:
        pass
