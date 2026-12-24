"""Sending things to OneNAS from outside the page: an iPhone Shortcut in the share menu (or anything
that can make a web request). Each device gets its own key, which can only add files to one folder
of that account, and can be turned off by itself. Only a hash of the key is kept."""
from __future__ import annotations

import hashlib
import mimetypes
import os
import re
import secrets
import tempfile
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query, Request

from . import accounts, activity, config, db, files, organize, scanner, shares

router = APIRouter()
MAX_BYTES = 20 << 30
EXT = {"image/jpeg": ".jpg", "image/heic": ".heic", "image/heif": ".heic", "image/png": ".png", "video/quicktime": ".mov", "video/mp4": ".mp4",
       "application/pdf": ".pdf", "text/plain": ".txt", "text/html": ".html", "audio/x-m4a": ".m4a", "audio/mp4": ".m4a", "image/webp": ".webp"}


def _who() -> str:
    u = accounts.current()
    return "owner" if u["role"] == "owner" else f"user:{u['id']}"


def _default_folder(u: dict[str, Any]) -> str:
    if u["role"] in ("owner", "editor") and not u.get("folders"):
        return (organize.safe_rel(config.INBOX_FOLDER) if config.INBOX_FOLDER else None) or "Inbox"
    return accounts.home_of(u) or "Inbox"


def _hash(t: str) -> str:
    return hashlib.sha256(t.encode()).hexdigest()


@router.get("/api/phone")
def devices(request: Request):
    with db.connect() as c:
        rows = c.execute("SELECT id, name, folder, created_at, last_used, files FROM device_keys WHERE who = %s ORDER BY created_at", (_who(),)).fetchall()
    return {"devices": rows, "url": f"{shares._base(request)}/api/send", "folder": _default_folder(accounts.current())}


@router.post("/api/phone")
def add(request: Request, body: dict = Body(...)):
    u = accounts.current()
    name = (str(body.get("name") or "").strip() or "iPhone")[:60]
    folder = organize.safe_rel(str(body.get("folder") or "").strip("/")) or _default_folder(u)
    if u["role"] != "owner":
        accounts.check_path(folder)
        home = accounts.home_of(u) or ""
        if (u["role"] != "editor" or u.get("folders")) and not (folder == home or folder.startswith(home + "/")):
            raise HTTPException(403, "Your account can send into your own folder")
    with db.connect() as c:
        files._guard(c, folder + "/x")
        if c.execute("SELECT count(*) AS n FROM device_keys WHERE who = %s", (_who(),)).fetchone()["n"] >= 20:
            raise HTTPException(400, "Remove a device you don't use first")
        key = "on_" + secrets.token_urlsafe(32)
        r = c.execute("INSERT INTO device_keys (who, name, folder, key_hash) VALUES (%s, %s, %s, %s) RETURNING id", (_who(), name, folder, _hash(key))).fetchone()
    activity.log("security", f"Made a key for sending files from {name}", request)
    return {"id": r["id"], "key": key, "url": f"{shares._base(request)}/api/send", "folder": folder}


@router.delete("/api/phone/{did}")
def remove(did: int, request: Request):
    with db.connect() as c:
        r = c.execute("DELETE FROM device_keys WHERE id = %s AND (who = %s OR %s) RETURNING name", (did, _who(), accounts.is_owner())).fetchone()
    if r:
        activity.log("security", f"Turned off sending from {r['name']}", request)
    return {"ok": True}


def _account(conn, who: str) -> dict[str, Any] | None:
    if who == "owner":
        return accounts.OWNER
    r = conn.execute("""SELECT id, name, role, folders, ARRAY(SELECT path FROM folder_shares WHERE user_id = users.id) AS shared
                        FROM users WHERE id = %s AND NOT disabled""", (int(who.split(":")[1]),)).fetchone()
    return dict(r) if r else None


@router.post("/api/send")
async def send(request: Request, name: str = Query("", max_length=200)):
    """One file with the device's key (Authorization: Bearer on_…): as a form's file, which brings its
    name along (what the Shortcut does), or as the request's body."""
    from starlette.concurrency import run_in_threadpool as pool
    key = request.headers.get("authorization", "").removeprefix("Bearer ").strip()

    def begin():
        with db.connect() as c:
            d = c.execute("SELECT id, who, name, folder FROM device_keys WHERE key_hash = %s", (_hash(key),)).fetchone() if key.startswith("on_") else None
            u = _account(c, d["who"]) if d else None
            if not d or not u:
                raise HTTPException(401, "This key isn't valid. Make a new one in OneNAS: Settings → People & sharing → Send from your phone.")
            tok = accounts.CURRENT.set(u)
            try:
                if u["role"] != "owner":
                    accounts.check_path(d["folder"])
                files._guard(c, d["folder"] + "/x")
            finally:
                accounts.CURRENT.reset(tok)
        full = os.path.realpath(os.path.join(config.DATA_ROOT, d["folder"]))
        if not full.startswith(os.path.realpath(config.DATA_ROOT) + os.sep):
            raise HTTPException(400, "bad folder")
        os.makedirs(full, exist_ok=True)
        return d, full
    d, full = await pool(begin)
    ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    body: Any = request.stream()
    if ctype == "multipart/form-data":
        form = await request.form(max_files=1, max_fields=5)
        part = next((v for v in form.values() if not isinstance(v, str)), None)
        text = next((v for v in form.values() if isinstance(v, str)), "")
        name = name or (part.filename if part else "") or ""
        ctype = ((part.content_type if part else "text/plain") or "").split(";")[0].strip().lower()

        async def pieces():
            if part is None:
                yield text.encode()
            while part is not None and (b := await part.read(1 << 20)):
                yield b
        body = pieces()
    ext = EXT.get(ctype) or mimetypes.guess_extension(ctype or "") or ""
    base = re.sub(r"[\r\n\t]+", " ", name).strip()
    # A name made up here ends in the time's seconds, ".05", which is no ending: it always gets one.
    # A name the sender gave gets one only when it has none.
    bare = not base or not re.search(r"\.[A-Za-z0-9]{1,5}$", base)
    if not base:
        base = f"{'Note' if ctype == 'text/plain' else 'From ' + d['name']} {datetime.now():%Y-%m-%d %H.%M.%S}"
    if ext and bare:
        base += ext
    fname = files._name(base.replace("/", "-"))
    size, (fd, tmp) = 0, tempfile.mkstemp(dir=full, prefix=".onenas-upload-")
    try:
        with os.fdopen(fd, "wb") as out:
            async for chunk in body:
                size += len(chunk)
                if size > MAX_BYTES:
                    raise HTTPException(413, "That file is bigger than 20 GB")
                await pool(out.write, chunk)
        if not size:
            raise HTTPException(400, "Nothing was sent. In the Shortcut, check that the form's file field has the Repeat Item in it.")

        def finish():
            os.chmod(tmp, 0o644)
            dest = organize._unique(os.path.join(full, fname))
            os.replace(tmp, dest)
            rel = os.path.relpath(dest, os.path.realpath(config.DATA_ROOT))
            with db.connect() as c:
                scanner.index_one(c, rel)
                c.execute("UPDATE device_keys SET last_used = now(), files = files + 1 WHERE id = %s", (d["id"],))
            return rel
        rel = await pool(finish)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    activity.log("move", f"Received {rel} from {d['name']}", request, dedupe=60, who=d["name"])
    return {"ok": True, "message": f"Saved to {d['folder']}", "name": os.path.basename(rel)}
