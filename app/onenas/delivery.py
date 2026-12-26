"""How the page's own files reach the browser quickly.

- Compression: text replies (HTML, JavaScript, CSS, JSON, SVG) are gzipped when the browser
  accepts it. Pictures, videos and downloads are left alone (already compressed, and a video's
  byte ranges must stay exact). Static files are compressed once and kept in memory.
- Versioned file names: index.html and login.html name each script and style with a short hash
  of its contents (/static/app.js?v=3f2a…). A request that carries ?v= may be kept by the browser
  for a year; the next update changes the hash, so the browser fetches the new file then.

And how a person's own files are sent: kept by the browser, but not shown without asking (file_reply), and
shown in the page only when that's safe; anything else is saved (shown).
"""
from __future__ import annotations

import gzip
import hashlib
import mimetypes
import os
import re
import threading
from pathlib import Path
from typing import Any

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.responses import FileResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

COMPRESSIBLE = re.compile(r"^(text/|application/(json|javascript|xml|manifest\+json)|image/svg\+xml)")
MIN_SIZE = 1024
MAX_SIZE = 8 << 20     # bigger text files (a user's log, a CSV) stream as they are
LONG = "public, max-age=31536000, immutable"

_hashes: dict[tuple[str, float], str] = {}
_pages: dict[tuple[str, float], str] = {}
_lock = threading.Lock()


def file_hash(p: Path) -> str:
    """A short hash of a file's contents, remembered until the file changes."""
    try:
        key = (str(p), p.stat().st_mtime)
    except OSError:
        return "0"
    with _lock:
        if key not in _hashes:
            _hashes[key] = hashlib.sha256(p.read_bytes()).hexdigest()[:12]
        return _hashes[key]


ASSET = re.compile(r'(?P<attr>(?:src|href)=")/static/(?P<path>[\w./-]+\.(?:js|css|webmanifest|svg|png|woff2))"')


def page(p: Path) -> str:
    """index.html or login.html with each /static/ file named by its content hash."""
    key = (str(p), p.stat().st_mtime)
    with _lock:
        if key in _pages:
            return _pages[key]
    root = p.parent

    def sub(m: re.Match[str]) -> str:
        f = root / m["path"]
        return f'{m["attr"]}/static/{m["path"]}?v={file_hash(f)}"' if f.is_file() else m[0]

    html = ASSET.sub(sub, p.read_text("utf-8"))
    with _lock:
        _pages[key] = html
    return html


# What may open in the page itself. Anything else downloads: a web page or an XML file from the share could
# run its scripts as OneNAS, with the sign-in of whoever opened it. A list of what's fine, since the kinds
# that aren't are many (.xht, .xsl, .rdf, .svgz…) and differ from one system to the next.
SHOWN = {"application/pdf", "application/json", "text/plain", "text/csv", "text/markdown", "text/css", "text/vtt", "text/tab-separated-values"}


def shown(name: str) -> str:
    """How a file of yours is sent (Content-Disposition): "inline" (shown in the page) or "attachment" (downloaded).
    It goes by what the browser is told, not by the ending: that's worked out from the whole name (mimetypes, as
    FileResponse does it), which makes page.html.gz a web page and drawing.svgz a picture that can hold scripts,
    whether they're really compressed or not."""
    t = mimetypes.guess_type(name)[0] or "text/plain"
    ok = t in SHOWN or (t.startswith(("image/", "video/", "audio/")) and "xml" not in t)
    return "inline" if ok else "attachment"


def file_reply(request: Request, path: str, **kw: Any) -> Response:
    """A person's file, sent as FileResponse does. The browser may keep it, but asks each time before it shows it
    again: the file may have changed since, or whoever opened it have signed out. Left to itself it decides that
    from the file's age. When what it has is still right it's told just that (304), not sent it all again.
    It asks with a tag: FileResponse's, made of the file's date and size, and what the file is sent as. A browser
    that's told "not changed" goes by the kind it kept: page.html, only ever saved, may be called page.txt by now,
    and shown, and would then run its scripts as a page of OneNAS."""
    r = FileResponse(path, stat_result=os.stat(path), **kw)
    # Opened on a page of its own, it isn't to be kept at all: Back would show that page out of the browser's memory, without
    # asking. (Not so a PDF: its viewer's page isn't kept, and the preview shows PDFs in a frame, which asks the same way.)
    alone = "text/html" in request.headers.get("accept", "") and r.media_type != "application/pdf"
    r.headers["cache-control"] = "private, no-store" if alone else "private, no-cache"
    sent_as = f"{r.media_type} {r.headers.get('content-disposition', '').split(';')[0]}"
    r.headers["etag"] = f'{r.headers["etag"][:-1]}-{hashlib.sha1(sent_as.encode()).hexdigest()[:8]}"'
    has = [tag.strip().removeprefix("W/") for tag in request.headers.get("if-none-match", "").split(",")]
    if r.headers["etag"] not in has:
        return r
    return Response(status_code=304, headers={k: v for k, v in r.headers.items()
                                              if k not in ("content-length", "content-type", "accept-ranges")})


class Compress:
    """ASGI middleware: gzip text replies, and set how long the browser may keep static files."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        req = Headers(scope=scope)
        gz_ok = "gzip" in req.get("accept-encoding", "")
        path: str = scope.get("path", "")
        versioned = b"v=" in scope.get("query_string", b"")
        static = path.startswith("/static/") or (path.startswith("/addons/") and path.endswith("/web.js"))
        start: Message | None = None
        body: list[bytes] = []
        passthrough = False

        async def wrapped(msg: Message) -> None:
            nonlocal start, passthrough
            if msg["type"] == "http.response.start":
                h = MutableHeaders(raw=msg["headers"])
                if static and msg["status"] == 200:
                    if versioned:
                        h["cache-control"] = LONG
                    elif "cache-control" not in h:
                        h["cache-control"] = "public, max-age=604800" if "/fonts/" in path or "/brand/" in path or "/vendor/" in path else "no-cache"
                ctype = h.get("content-type", "")
                size = int(h.get("content-length") or 0)
                if (not gz_ok or msg["status"] not in (200, 201) or "content-encoding" in h or "content-range" in h
                        or not COMPRESSIBLE.match(ctype) or ctype.startswith("text/event-stream")
                        or size > MAX_SIZE or "attachment" in h.get("content-disposition", "")):
                    passthrough = True
                    await send(msg)
                    return
                start = msg
                return
            if passthrough or start is None:
                await send(msg)
                return
            body.append(msg.get("body", b""))
            if msg.get("more_body"):
                return
            raw = b"".join(body)
            h = MutableHeaders(raw=start["headers"])
            if len(raw) >= MIN_SIZE:
                raw = _gzip(path if static else "", raw)
                h["content-encoding"] = "gzip"
                h["content-length"] = str(len(raw))
                vary = h.get("vary")
                h["vary"] = f"{vary}, Accept-Encoding" if vary else "Accept-Encoding"
            await send(start)
            await send({"type": "http.response.body", "body": raw, "more_body": False})

        await self.app(scope, receive, wrapped)


_gz: dict[tuple[str, str], bytes] = {}


def _gzip(key: str, raw: bytes) -> bytes:
    """gzip a reply. A static file's compressed copy is kept (keyed by its contents' hash)."""
    if not key:
        return gzip.compress(raw, compresslevel=5)
    h = hashlib.sha1(raw).hexdigest()
    with _lock:
        hit = _gz.get((key, h))
    if hit is not None:
        return hit
    out = gzip.compress(raw, compresslevel=9)
    with _lock:
        if len(_gz) > 200:
            _gz.clear()
        _gz[(key, h)] = out
    return out
