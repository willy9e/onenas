"""Upload links: a page where someone without an account can put files into one folder.

Whoever has the link can add files there and nothing else: they can't see what's in the folder,
change or replace anything (a name that's taken gets (2)), or reach any other folder. Each link has
an end date and a limit on how much it takes, and stops while the disk is nearly full. The token is
32 random bytes; the page's one script is OneNAS's own (static/drop.js)."""
from __future__ import annotations

import html
import logging
import os
import posixpath
import secrets
import shutil
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.responses import HTMLResponse

from . import accounts, activity, config, db, files, livephoto, locked, organize, scanner, shares

log = logging.getLogger("onenas.uploads")
router = APIRouter()
MAX_FILES = 2000
KEEP_FREE = 2 << 30              # stop when less than this is left on the disk
_slots = threading.BoundedSemaphore(8)


def _live(conn, token: str) -> dict[str, Any] | None:
    """A link that works, with who made it (maker), for as long as that account may make one. What it reaches is for _reaches."""
    if not isinstance(token, str) or not 20 <= len(token) <= 80:
        return None
    link = conn.execute("SELECT * FROM upload_links WHERE token = %s AND revoked_at IS NULL AND expires_at > now()", (token,)).fetchone()
    maker = accounts.link_maker(conn, link["created_by"], "/api/upload-links") if link else None
    return {**link, "maker": maker} if link and maker else None


@router.post("/api/upload-links")
def make(request: Request, body: dict = Body(...)):
    folder = organize.safe_rel(str(body.get("folder") or "").strip("/"), exact=True)
    if not folder:
        raise HTTPException(400, "Pick a folder inside OneNAS")
    # Before anything is said of whether it's there: that alone would give away what's in somebody's private folder.
    # The /x: Users itself may be seen by all, what's right in it may not
    files._abs(posixpath.join(folder, "x"))
    accounts.need("add", posixpath.join(folder, "x"))
    try:
        days, mb = int(body.get("days") or 14), int(body.get("max_mb") or 5120)
    except (TypeError, ValueError):
        raise HTTPException(400, "days and max_mb must be numbers")
    if not 1 <= days <= 365 or not 1 <= mb <= 200_000:
        raise HTTPException(400, "A link lasts 1 to 365 days and takes up to 200 GB")
    title = (str(body.get("title") or "").strip() or "Send files")[:120]
    token = secrets.token_urlsafe(32)
    with db.connect() as c:
        if not os.path.isdir(files._into(c, folder)):
            raise HTTPException(400, "Pick a folder inside OneNAS")
        r = c.execute("""INSERT INTO upload_links (token, folder, title, note, ask_name, max_bytes, expires_at, created_by)
                         VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id, folder, title, expires_at""",
                      (token, folder, title, str(body.get("note") or "")[:500], body.get("ask_name", True) is not False, mb << 20,
                       datetime.now(timezone.utc) + timedelta(days=days), accounts.current()["name"])).fetchone()
    activity.log("security", f"Made an upload link into {folder} for {days} day{'s' if days != 1 else ''}", request)
    return {**r, "url": f"{shares._base(request)}/u/{token}"}


@router.get("/api/upload-links")
def list_links(request: Request):
    u = accounts.current()
    with db.connect() as c:
        # Turned off is one that was before its end: with an account go all its links, also those that had ended by themselves
        rows = c.execute("""SELECT id, token, folder, title, note, ask_name, max_bytes, created_at, created_by, expires_at,
                                   CASE WHEN revoked_at < expires_at THEN revoked_at END AS revoked_at, files, bytes, last_used,
                                   (revoked_at IS NULL AND expires_at > now()) AS live
                            FROM upload_links WHERE %s OR created_by = %s ORDER BY live DESC, created_at DESC LIMIT 300""",
                         (accounts.runs_it(u), u["name"])).fetchall()
        rows = locked.named(c, request, rows, "folder")
        shares.say_stopped(c, rows, "folder", "/api/upload-links")
    base = shares._base(request)
    for r in rows:
        token = r.pop("token")
        r["url"] = f"{base}/u/{token}" if r["live"] and "stopped" not in r else None
    return rows


@router.post("/api/upload-links/{lid}/end")
def end(lid: int, request: Request):
    u = accounts.current()
    with db.connect() as c:
        r = c.execute("UPDATE upload_links SET revoked_at = now() WHERE id = %s AND revoked_at IS NULL AND (%s OR created_by = %s) RETURNING folder",
                      (lid, accounts.runs_it(u), u["name"])).fetchone()
    if r:
        activity.log("security", f"Turned off an upload link into {r['folder']}", request)
    return {"ok": True}


# ---------------------------------------------------------------- what someone with the link sees
PAGE_CSS = """.drop{border:2px dashed rgba(128,128,140,.5);border-radius:14px;padding:38px 20px;text-align:center;margin:14px 16px}
.drop.over{border-color:#4b4bc8;background:rgba(75,75,200,.07)}.field{padding:16px 16px 0}.field input{width:100%;padding:10px 12px;border-radius:9px;border:1px solid rgba(128,128,140,.45);background:transparent;color:inherit;font:inherit}
.f{display:flex;gap:12px;align-items:center;padding:10px 16px;border-top:1px solid rgba(128,128,140,.2)}.f progress{width:120px}.ok{color:#2e8b57}.bad{color:#c0392b}
button.btn{padding:9px 18px;border-radius:9px;border:0;background:#4b4bc8;color:#fff;font:inherit;font-weight:500;cursor:pointer}"""


@router.get("/u/{token}")
def page(token: str):
    with db.connect() as c:
        link = _live(c, token)
    if not link or not _reaches(link["maker"], link["folder"]):
        return shares._page("Link ended", shares.GONE, 404)
    left = max(0, link["max_bytes"] - link["bytes"])
    note = f'<div class="sub">{html.escape(link["note"])}</div>' if link["note"] else ""
    name = '<div class="field"><label>Your name<input id="who" maxlength="60" autocomplete="name"></label></div>' if link["ask_name"] else ""
    body = f"""<h1>{html.escape(link['title'])}</h1>{note}
      <div class="card" id="drop" data-token="{quote(token)}" data-left="{left}" data-name="{1 if link['ask_name'] else 0}">{name}
        <div class="drop"><p><b>Drop files here</b></p><p class="muted">or</p><button class="btn" id="pick" type="button">Choose files</button>
          <input type="file" id="files" multiple hidden></div>
        <div id="list"></div><div class="bar"><span class="muted">Room for {shares._size(left)} more. Works until {link['expires_at'].astimezone():%b %-d, %Y}. Only the person who sent this link can see what you send.</span></div></div>
      <script src="/static/drop.js" defer></script>"""
    doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow"><title>{html.escape(link['title'])}</title><style>{shares.CSS}{PAGE_CSS}</style></head>
<body><main><header>Sent to a OneNAS</header>{body}</main></body></html>"""
    return HTMLResponse(doc, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                                      "Content-Security-Policy": "default-src 'self'; style-src 'unsafe-inline'; script-src 'self'; frame-ancestors 'none'"})


def _theirs(folder: str, who: str) -> str:
    """The folder in the link's own that this person's files go into. When a file there has that name it gets a number:
    whoever sends doesn't get to know what's in the folder, and can't do anything about it."""
    mine, n = posixpath.join(folder, accounts.home_name(who)), 1
    rel = mine
    while os.path.lexists(at := os.path.join(config.DATA_ROOT, rel)) and not os.path.isdir(at):
        n += 1
        rel = f"{mine} ({n})"
    return rel


def _reaches(maker, rel: str) -> bool:
    """Whether the account that made a link may itself put files into this folder: not into somebody else's private
    one, nor into any once it may add none there. A link into a folder that was shared with the account ends when that does."""
    return all(accounts.link_reaches(maker, at, "/api/upload-links") for at in (rel, files._leads(rel, who=maker)))


@router.put("/u/{token}/file")
async def receive(token: str, request: Request, name: str = Query(...), who: str = Query("", max_length=60)):
    from starlette.concurrency import run_in_threadpool as pool
    if not _slots.acquire(blocking=False):
        raise HTTPException(503, "Too many files at once; try again in a moment")
    try:
        def begin():
            with db.connect() as c:
                link = _live(c, token)
                if not link:
                    raise HTTPException(404, "This link has ended")
                if link["files"] >= MAX_FILES:
                    raise HTTPException(413, "This link has taken as many files as it can")
                rel = _theirs(link["folder"], who) if link["ask_name"] and who.strip() else link["folder"]
                there = os.path.join(config.DATA_ROOT, link["folder"])
                if not os.path.isdir(there) or not _reaches(link["maker"], rel):
                    raise HTTPException(409, "The folder this link points to isn't there any more")
                full = files._comes_into(c, rel)
            fname = files._name(name.translate(organize.UNSEEN))
            files._fits(there, fname)           # said now, not after all of the file has been sent
            with files._disk():
                organize.make_dirs(full)
                free = shutil.disk_usage(full).free
            return link, full, fname, max(0, min(link["max_bytes"] - link["bytes"], free - KEEP_FREE))
        link, full, fname, room = await pool(begin)
        if int(request.headers.get("content-length") or 0) > room:
            raise HTTPException(413, "That's more than this link has room for")
        with files._disk():
            size, (fd, tmp) = 0, await pool(tempfile.mkstemp, dir=full, prefix=".onenas-upload-")
            try:
                out = os.fdopen(fd, "wb")
                try:
                    async for chunk in files._unless_silent(request).stream():
                        size += len(chunk)
                        if size > room:
                            raise HTTPException(413, "That's more than this link has room for")
                        await pool(out.write, chunk)
                finally:
                    await pool(out.close)           # on a thread too (files.upload)
                def finish():
                    want = livephoto.spot(tmp, os.path.join(full, fname))
                    with db.connect() as c:
                        # counted before it's put in place, in one step, so uploads side by side can't go over the limit
                        ok = c.execute("""UPDATE upload_links SET files = files + 1, bytes = bytes + %s, last_used = now()
                                          WHERE id = %s AND revoked_at IS NULL AND bytes + %s <= max_bytes RETURNING id""", (size, link["id"], size)).fetchone()
                        if not ok:
                            raise HTTPException(413, "That's more than this link has room for")
                        organize.match_owner(tmp, full)
                        dest = organize.place(tmp, want)
                        rel = os.path.relpath(dest, os.path.realpath(config.DATA_ROOT))
                        if files._scans_keep(c, rel):
                            scanner.index_one(c, rel)
                        _tell(c, link, who.strip())
                        return rel
                rel = await pool(finish)
            except BaseException:
                try:
                    await pool(os.unlink, tmp)
                except OSError:
                    pass
                raise
    finally:
        _slots.release()
    await pool(activity.log, "move", f"Received {rel} through an upload link", request, dedupe=60, who=who.strip() or "(upload link)")
    return {"ok": True, "bytes": size}


def _tell(conn, link, who: str) -> None:
    """One alert per link an hour, not one per file."""
    from . import notify
    if not notify.enabled() or not notify._once(conn, f"upload-link:{link['id']}", 1):
        return

    def go():
        notify.tell("Files arrived", f"{who or 'Someone'} is sending files through “{link['title']}”. They're in {link['folder']}.",
                    "#/browse/" + "/".join(quote(p) for p in link["folder"].split("/")), "upload")
    threading.Thread(target=go, daemon=True).start()
