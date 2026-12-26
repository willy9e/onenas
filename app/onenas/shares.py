"""Share links: a link that opens one file or one folder without signing in, until it expires or
you turn it off. Whoever has the link can see what it points to (and, for a folder, the files and
folders inside it), nothing else.

The token is 32 random bytes, so links can't be guessed. The page is plain HTML with no scripts,
and its address never leaves through a Referer header (Referrer-Policy: same-origin)."""
import html
import os
import posixpath
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse

from . import accounts, activity, config, db, delivery, files, locked, organize, scanner, sensitive, thumbs

router = APIRouter()
MAX_DAYS = 365
LIST_MAX = 2000
BLANK = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f"
                      "15c4890000000d49444154789c6360606060000000050001a5f645400000000049454e44ae426082")


def _base(request):
    return (config.ONENAS_URL or str(request.base_url)).rstrip("/")


def _live(conn, token):
    if not isinstance(token, str) or not 20 <= len(token) <= 80:
        return None
    s = conn.execute("""SELECT * FROM shares WHERE token = %s AND revoked_at IS NULL
                        AND (expires_at IS NULL OR expires_at > now())""", (token,)).fetchone()
    return s if s and accounts.link_stands(conn, s["created_by"], s["path"], "/api/shares") else None


def say_stopped(conn, rows, at, making):
    """In a list of links, why nobody can use one that hasn't ended: its maker couldn't make it today (accounts.link_stands).
    One from before links went along with an account's new name has the old one still. Which account that was is kept
    nowhere, so it goes on being refused."""
    makers = {n: accounts.link_maker(conn, n, making) for n in {r["created_by"] for r in rows if r["live"]}}
    off = {u["name"]: not u["live"] for u in conn.execute(f"SELECT name, {accounts.live_sql()} AS live FROM users")}
    for r in rows:
        name = r["created_by"]
        maker = makers[name] if r["live"] else None
        if not r["live"] or (maker and accounts.link_reaches(maker, r[at], making)):
            continue
        r["stopped"] = (f"Nobody can use it while {name}'s account can't {'add files to' if making == '/api/upload-links' and accounts.in_scope(r[at], maker) else 'open'} what it points to." if maker else
                        f"Nobody can use it: no account is called “{name}” any more. Turn it off and make a new one." if name not in off else
                        f"Nobody can use it while {name}'s account {'is turned off' if off[name] else 'may not make links'}.")


# ---------------------------------------------------------------- making and listing links
@router.post("/api/shares")
def make(request: Request, body: dict = Body(...)):
    with db.connect() as c:
        if body.get("item_id") is not None:
            try:
                row = c.execute("SELECT path FROM items WHERE id = %s", (int(body["item_id"]),)).fetchone()
            except (TypeError, ValueError):
                row = None
            if not row:
                raise HTTPException(404, "no such file")
            sensitive.check_details(c, int(body["item_id"]))        # the link would show it, also to who made it
            path, is_dir = row["path"], False
        else:
            path = organize.safe_rel(str(body.get("path") or "").strip("/"), exact=True)
            if not path:
                raise HTTPException(400, "Pick a folder inside OneNAS")
            is_dir = True
        (accounts.check_whole if is_dir else accounts.check_path)(path)
        accounts.check_own(path)
        if locked.is_locked(c, path):
            raise HTTPException(400, "Locked folders can't be shared")
        if is_dir:
            files.check_shared(c, path)
            if not os.path.isdir(os.path.join(config.DATA_ROOT, path)):       # last: it would tell of folders this account may not see
                raise HTTPException(400, "Pick a folder inside OneNAS")
        days = body.get("days", 7)
        if days is not None:
            try:
                days = int(days)
            except (TypeError, ValueError):
                raise HTTPException(400, "days must be a number")
            if not 1 <= days <= MAX_DAYS:
                raise HTTPException(400, f"A link lasts 1 to {MAX_DAYS} days")
        exp = datetime.now(timezone.utc) + timedelta(days=days) if days else None
        token = secrets.token_urlsafe(32)
        r = c.execute("""INSERT INTO shares (token, path, is_dir, note, download, expires_at, created_by)
                         VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id, path, is_dir, expires_at""",
                      (token, path, is_dir, str(body.get("note") or "")[:200], body.get("download", True) is not False,
                       exp, accounts.current()["name"])).fetchone()
    activity.log("security", f"Shared {path}" + (f" for {days} day{'s' if days != 1 else ''}" if days else " with no end date"), request)
    return {**r, "url": f"{_base(request)}/s/{token}"}


@router.get("/api/shares")
def list_shares(request: Request, path: str = Query("", max_length=4000)):
    u = accounts.current()
    with db.connect() as c:
        # Turned off is one that was before its end: with an account go all its links, also those that had ended by themselves
        rows = c.execute("""SELECT id, token, path, is_dir, note, download, created_at, created_by, expires_at,
                                   CASE WHEN expires_at IS NULL OR revoked_at < expires_at THEN revoked_at END AS revoked_at, views, last_used,
                                   (revoked_at IS NULL AND (expires_at IS NULL OR expires_at > now())) AS live
                            FROM shares WHERE (%s OR created_by = %s) AND (%s = '' OR path = %s)
                            ORDER BY live DESC, created_at DESC LIMIT 500""",
                         (accounts.runs_it(u), u["name"], path, path)).fetchall()
        rows = locked.named(c, request, rows)
        say_stopped(c, rows, "path", "/api/shares")
    base = _base(request)
    for r in rows:
        token = r.pop("token")
        r["url"] = f"{base}/s/{token}" if r["live"] and "stopped" not in r else None
    return rows


@router.post("/api/shares/{sid}/end")
def end(sid: int, request: Request):
    u = accounts.current()
    with db.connect() as c:
        r = c.execute("UPDATE shares SET revoked_at = now() WHERE id = %s AND revoked_at IS NULL AND (%s OR created_by = %s) RETURNING path",
                      (sid, accounts.runs_it(u), u["name"])).fetchone()
    if r:
        activity.log("security", f"Turned off a share link to {r['path']}", request)
    return {"ok": True}


# ---------------------------------------------------------------- what someone with the link sees
CSS = """*{box-sizing:border-box}body{margin:0;font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,sans-serif;background:#f6f6f4;color:#1d1d1f}
main{max-width:980px;margin:0 auto;padding:28px 20px 60px}header{display:flex;align-items:center;gap:10px;margin-bottom:18px;color:#6b6b6f;font-size:13px}
h1{font-size:22px;margin:0 0 4px;word-break:break-word}.sub{color:#6b6b6f;font-size:13px;margin-bottom:18px}
.card{background:#fff;border-radius:14px;box-shadow:0 0 0 1px rgba(0,0,0,.06),0 6px 24px rgba(0,0,0,.05);overflow:hidden}
.media{display:flex;justify-content:center;background:#111}.media img,.media video{max-width:100%;max-height:78vh;display:block}
.media iframe{width:100%;height:78vh;border:0;background:#fff}.bar{display:flex;gap:10px;padding:14px 16px;align-items:center;flex-wrap:wrap}
a.btn{display:inline-block;padding:8px 16px;border-radius:9px;background:#4b4bc8;color:#fff;text-decoration:none;font-weight:500}
a.btn.ghost{background:#fff;color:#1d1d1f;box-shadow:0 0 0 1px rgba(0,0,0,.12)}.muted{color:#6b6b6f;font-size:13px}
ul{list-style:none;margin:0;padding:0}li a{display:flex;gap:12px;align-items:center;padding:10px 16px;border-top:1px solid #eee;color:inherit;text-decoration:none}
li:first-child a{border-top:0}li a:hover{background:#fafafa}.tn{width:44px;height:44px;border-radius:8px;background:#f0f0ee;flex:none;object-fit:cover;display:flex;align-items:center;justify-content:center;font-size:18px}
.grow{flex:1;min-width:0}.nm{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.crumbs a{color:#4b4bc8;text-decoration:none}
@media (prefers-color-scheme:dark){body{background:#151517;color:#ececf0}.card{background:#1e1e21;box-shadow:0 0 0 1px rgba(255,255,255,.08)}
li a{border-color:#2a2a2e}li a:hover{background:#232326}a.btn.ghost{background:#1e1e21;color:#ececf0;box-shadow:0 0 0 1px rgba(255,255,255,.15)}.tn{background:#2a2a2e}}"""
GONE = "<h1>This link has ended</h1><p class='muted'>It expired or was turned off. Ask whoever sent it for a new one.</p>"


def _page(title, body, status=200):
    doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow"><title>{html.escape(title)}</title><style>{CSS}</style></head>
<body><main><header>Shared from OneNAS</header>{body}</main></body></html>"""
    return HTMLResponse(doc, status_code=status, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                                                          "Content-Security-Policy": "default-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'self'; script-src 'none'"})


def _size(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024


def _sub(share, p):
    """The folder (inside a shared folder) asked for, or the shared folder itself."""
    if not p:
        return share["path"]
    rel = organize.safe_rel(posixpath.join(share["path"], p.strip("/")), exact=True)
    if not rel or not (rel == share["path"] or rel.startswith(share["path"] + "/")):
        raise HTTPException(404)
    return rel


def _hide(conn, share) -> str:
    """SQL that leaves out sensitive files when the owner made the account whose link this is hide them: it can open
    its own link, and would see them there. And what's on a locked drive, whosever link it is: nothing locked is shared."""
    who = accounts.by_name(conn, share["created_by"]) if share["created_by"] else None
    return scanner.unlocked_sql("path") + (" AND NOT coalesce(sensitive, false)" if who and sensitive.made_to_hide(conn, who) else "")


def _item(conn, share, item_id):
    row = conn.execute(f"SELECT id, path, name, ext, kind, size, mtime, title FROM items WHERE id = %s{_hide(conn, share)}", (item_id,)).fetchone()
    if not row:
        raise HTTPException(404)
    ok = row["path"] == share["path"] if not share["is_dir"] else row["path"].startswith(share["path"] + "/")
    if not ok:
        raise HTTPException(404)
    return row


def _media(t, row, share):
    src = f"/s/{t}/f/{row['id']}"
    k = row["kind"]
    if k == "image":
        return f'<div class="media"><img src="/s/{t}/t/{row["id"]}?size=large" alt=""></div>'
    if k == "video":
        return f'<div class="media"><video src="{src}" controls playsinline preload="metadata"></video></div>'
    if k == "audio":
        return f'<div class="bar"><audio src="{src}" controls preload="metadata" style="width:100%"></audio></div>'
    if k == "pdf":
        return f'<div class="media"><iframe src="{src}" title="Preview"></iframe></div>'
    if thumbs.can_thumb(row):
        return f'<div class="media"><img src="/s/{t}/t/{row["id"]}?size=large" alt=""></div>'
    return ""


@router.get("/s/{token}")
def view(token: str, request: Request, p: str = Query("", max_length=4000), i: int | None = None):
    with db.connect() as c:
        s = _live(c, token)
        if not s:
            return _page("Link ended", GONE, 404)
        c.execute("UPDATE shares SET views = views + 1, last_used = now() WHERE id = %s", (s["id"],))
        t, hide = quote(token), _hide(c, s)
        if not s["is_dir"] or i is not None:
            if s["is_dir"]:
                row = _item(c, s, i)
            else:
                row = c.execute(f"SELECT id, path, name, ext, kind, size, mtime, title FROM items WHERE path = %s{hide}", (s["path"],)).fetchone()
                if not row:
                    return _page("Not found", "<h1>That file isn't there any more</h1>", 404)
            back = f'<a class="btn ghost" href="/s/{t}?p={quote(posixpath.dirname(row["path"])[len(s["path"]) + 1:])}">‹ Back</a>' if s["is_dir"] else ""
            dl = f'<a class="btn" href="/s/{t}/f/{row["id"]}?download=1">Download</a>' if s["download"] else ""
            note = f'<div class="sub">{html.escape(s["note"])}</div>' if s["note"] else ""
            body = f"""<h1>{html.escape(row['name'])}</h1>{note}<div class="sub">{_size(row['size'] or 0)}</div>
              <div class="card">{_media(t, row, s)}<div class="bar">{back}{dl}<span class="muted">{_ends(s)}</span></div></div>"""
            return _page(row["name"], body)
        folder = _sub(s, p)
        pre = folder + "/"
        start = len(pre) + 1
        like = pre.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        subs = c.execute(f"""SELECT * FROM (SELECT split_part(substr(path, %s), '/', 1) AS name, count(*) AS n FROM items
                             WHERE path LIKE %s AND strpos(substr(path, %s), '/') > 0{hide} GROUP BY 1) f ORDER BY lower(name)""",
                         (start, like, start)).fetchall()
        files = c.execute(f"""SELECT id, name, kind, ext, size, path, mtime, title FROM items
                              WHERE path LIKE %s AND strpos(substr(path, %s), '/') = 0{hide} ORDER BY lower(name) LIMIT %s""",
                          (like, start, LIST_MAX)).fetchall()
    rel = folder[len(s["path"]):].strip("/")
    crumbs = [f'<a href="/s/{t}">{html.escape(posixpath.basename(s["path"]))}</a>']
    acc = ""
    for part in [x for x in rel.split("/") if x]:
        acc = f"{acc}/{part}".strip("/")
        crumbs.append(f'<a href="/s/{t}?p={quote(acc)}">{html.escape(part)}</a>')
    icon = {"image": "🖼", "video": "🎬", "audio": "🎵", "pdf": "📄"}
    items = [f'<li><a href="/s/{t}?p={quote((rel + "/" if rel else "") + d["name"])}"><span class="tn">📁</span><span class="grow nm">{html.escape(d["name"])}</span><span class="muted">{d["n"]} file{"s" if d["n"] != 1 else ""}</span></a></li>' for d in subs]
    for f in files:
        tn = f'<img class="tn" src="/s/{t}/t/{f["id"]}" alt="" loading="lazy">' if thumbs.can_thumb(f) else f'<span class="tn">{icon.get(f["kind"], "📎")}</span>'
        items.append(f'<li><a href="/s/{t}?i={f["id"]}">{tn}<span class="grow nm">{html.escape(f["name"])}</span><span class="muted">{_size(f["size"] or 0)}</span></a></li>')
    note = f'<div class="sub">{html.escape(s["note"])}</div>' if s["note"] else ""
    body = f"""<h1>{html.escape(posixpath.basename(folder))}</h1>{note}<div class="sub crumbs">{" / ".join(crumbs)} · {_ends(s)}</div>
      <div class="card"><ul>{"".join(items) or '<li><a><span class="muted">Nothing in here.</span></a></li>'}</ul></div>"""
    return _page(posixpath.basename(folder), body)


def _ends(s):
    if not s["expires_at"]:
        return "This link doesn't expire"
    return "Link works until " + s["expires_at"].astimezone().strftime("%b %-d, %Y")


@router.get("/s/{token}/f/{item_id}")
def share_file(token: str, item_id: int, request: Request, download: bool = False):
    with db.connect() as c:
        s = _live(c, token)
        if not s:
            raise HTTPException(404)
        row = _item(c, s, item_id)
    if download and not s["download"]:
        raise HTTPException(403, "This link is for viewing only")
    rng = request.headers.get("range") or ""
    if not rng or rng.startswith("bytes=0-"):
        activity.log("download", f"Opened {row['path']} through a share link", request, dedupe=600, who="(share link)")
    root = os.path.realpath(config.DATA_ROOT)
    full = os.path.realpath(os.path.join(root, row["path"]))
    if not full.startswith(root + os.sep) or not os.path.isfile(full):
        raise HTTPException(404)
    return FileResponse(full, filename=row["name"], content_disposition_type="attachment" if download else delivery.shown(row["name"]),
                        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"})


@router.get("/s/{token}/t/{item_id}")
def share_thumb(token: str, item_id: int, size: str = ""):
    with db.connect() as c:
        s = _live(c, token)
        if not s:
            raise HTTPException(404)
        row = _item(c, s, item_id)
        row = c.execute("SELECT id, path, ext, mtime, kind, title, left(text_content, 6000) AS text FROM items WHERE id=%s", (row["id"],)).fetchone()
    out = thumbs.get(row, thumbs.LARGE if size == "large" else thumbs.SIZE)
    if not out:            # no picture: a clear pixel, so the list shows its plain tile (the page runs no scripts)
        from fastapi.responses import Response
        return Response(BLANK, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})
    return FileResponse(out, media_type=thumbs.media_type(out), headers={"Cache-Control": "private, max-age=3600"})
