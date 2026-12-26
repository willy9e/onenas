"""Sending things to OneNAS from outside the page: an iPhone Shortcut in the share menu (or anything
that can make a web request). Each device gets its own key, which can only add files to one folder
of that account, and can be turned off by itself. Only a hash of the key is kept."""
from __future__ import annotations

import hashlib
import mimetypes
import os
import re
import secrets
import stat
import tempfile
import threading
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request

from . import accounts, activity, config, db, files, livephoto, organize, scanner, shares

router = APIRouter()
MAX_BYTES = 20 << 30
EXT = {"image/jpeg": ".jpg", "image/heic": ".heic", "image/heif": ".heic", "image/png": ".png", "video/quicktime": ".mov", "video/mp4": ".mp4",
       "application/pdf": ".pdf", "text/plain": ".txt", "text/html": ".html", "audio/x-m4a": ".m4a", "audio/mp4": ".m4a", "image/webp": ".webp"}
# Types that say nothing about what the file is. No ending comes of them (Python's table would answer
# ".bin", and a photo called IMG_1.bin is neither shown nor read): the file's first bytes are asked
# instead (_ending). Not "binary/octet-stream": the iPhone app sends that to have a name kept as it is.
UNSAID = ("", "application/octet-stream")
# Films, sound and HEIC photos share one wrapper, which says what's inside at its ninth byte
BRANDS = {**dict.fromkeys((b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1"), ".heic"),
          **dict.fromkeys((b"isom", b"iso2", b"mp41", b"mp42", b"avc1", b"M4V "), ".mp4"), b"qt  ": ".mov", b"M4A ": ".m4a"}
READ_AGAIN = 64 << 20       # no more than this of what's stored is read again to compare it with what was just sent
# What this process stored through /api/send: where, then its size, its time and a hash of every byte, taken
# as they arrived. A second try of the same send is known by it without reading the stored file again, which
# for a film would take longer than the phone waits for its answer. Gone when OneNAS restarts.
_stored: dict[str, tuple[int, int, str]] = {}
# For so long a second try is known by what its device sent (device_sent), wherever the first one is by then (_delivered).
# Without a name it's only for a moment: the same words can well be sent twice in a day ("I'm home"), each time as a note
# that's named after its own second.
A_DAY, A_MOMENT = "1 day", "10 minutes"
# One send at a time looks for its name and takes it. Two at the same moment were both told that a name is
# free, and the second replaced the first; and a second try that overlaps the first wouldn't find it.
_placing = threading.Lock()


def _who() -> str:
    u = accounts.current()
    return "owner" if u["role"] == "owner" else f"user:{u['id']}"


def _default_folder(u: dict[str, Any]) -> str:
    if u["role"] in ("owner", "editor") and not u.get("folders"):
        return (organize.safe_rel(config.INBOX_FOLDER) if config.INBOX_FOLDER else None) or "Inbox"
    return accounts.home_of(u) or "Inbox"


def _is_another(asked: str, folder: str) -> bool:
    """Is what was asked for a folder of its own, and not `folder`, which safe_rel made of it? Cutting the spaces off a
    path's ends and taking a \\ for a / is right for a path somebody typed. But a folder can really be called "Odd " or
    "a\\b": the key would be for one of nearly the same name, which the first file sent would then make."""
    if not asked or ".." in asked.split("/"):       # with .. in it, it could lead out of the NAS's folder through a link
        return False
    return not organize._same_file(asked, folder) and os.path.isdir(os.path.join(config.DATA_ROOT, asked))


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
    asked = str(body.get("folder") or "")
    # Nothing asked for is the usual folder. One that can't be had is refused: with a key for the usual one in its
    # place, the phone's files would land where nobody looks for them.
    folder = organize.safe_rel(asked.strip("/")) if asked.strip() else _default_folder(u)
    if not folder:
        raise HTTPException(400, "Files can't go into that folder. Pick another one inside OneNAS.")
    if u["role"] != "owner":
        files._abs(folder)
        if not accounts.sends_into(u, folder):
            raise HTTPException(403, "Your account can send into your own folder")
    if _is_another(asked.strip("/"), folder):
        raise HTTPException(400, "Files can't go into a folder whose name begins or ends with a space, or has a \\ in it. Pick another, or rename it in your NAS's own file manager first.")
    with db.connect() as c:
        files._into(c, folder)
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


def _ending(head: bytes) -> str:
    """The ending a file's first bytes call for: the handful of kinds a phone sends, each known by how it
    begins. "" for anything else, which keeps the name it came with."""
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if head.startswith(b"%PDF-"):
        return ".pdf"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return ".webp"
    return BRANDS.get(head[8:12], "") if head[4:8] == b"ftyp" else ""


def _longest(folder: str) -> int:
    """How many bytes a file's name may have in this folder, with some left over for " (2)", as organize.NAME_BYTES has.
    Most disks take 255 in all; an encrypted shared folder takes 143 (files._fits)."""
    try:
        most = os.pathconf(folder, "PC_NAME_MAX")
    except (OSError, ValueError):
        most = 0
    return min(organize.NAME_BYTES, most - 15) if most > 0 else organize.NAME_BYTES


def _sha(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _remember(path: str, size: int, mtime: int, whole: str) -> None:
    _stored.pop(path, None)
    _stored[path] = (size, mtime, whole)
    while len(_stored) > 1000:                  # the oldest go first
        del _stored[next(iter(_stored))]


def _delivered(c, u: dict[str, Any], device: int, want: str, size: int, whole: str) -> str | None:
    """The file an earlier try of this same send left: the NAS stored it, the answer got lost on the way back,
    and the phone sends it again. It came from the same device, for the same folder and under the same name
    (`want`), with the same size and the same hash of every byte. Since then it may have been moved, renamed or
    filed, or OneNAS has made it searchable (then it's the size of that copy). Not one that somebody has changed,
    that's in the Trash or gone, or that's where this account may not look: what was sent is stored then, as if
    for the first time."""
    rows = c.execute("""SELECT i.path, s.mtime,
                               (SELECT v.size FROM conversions v WHERE v.item_id = i.id AND v.restored_at IS NULL ORDER BY v.id DESC LIMIT 1) AS made
                          FROM device_sent s JOIN items i ON i.id = s.item_id
                         WHERE s.device = %s AND s.want = %s AND s.size = %s AND s.hash = %s AND s.at > now() - %s::interval
                         ORDER BY s.at DESC""", (device, want, size, whole, A_MOMENT if want.endswith("/") else A_DAY)).fetchall()
    accounts.CURRENT.set(u)                     # in this call's own copy of the context (run_in_threadpool)
    for r in rows:
        at = os.path.join(files._root(), r["path"])
        try:
            st = os.stat(at, follow_symlinks=False)
        except OSError:
            continue
        if ((st.st_size, st.st_mtime_ns) == (size, r["mtime"]) or st.st_size == r["made"]) and accounts.in_view(c, r["path"]):
            return at
    return None


def _earlier(want: str, size: int, whole: str) -> str | None:
    """The same where nothing is written down of an earlier try (it was cut off before that, or came days ago):
    it's looked for where it would be. It has the name this one would get, or that name with (2), (3)…
    up to the first that's free (organize._unique's order: another file may have had the name first), and
    it is this very file: the same size and the same hash of every byte, because a wrong yes would drop
    what was sent. A file this process stored and nobody has touched since is known by the hash taken as it
    arrived. Any other is read again, the newest first, up to READ_AGAIN in all: a film would take
    longer than the phone waits. In doubt the answer is None, and it's stored as a second copy, as before."""
    same: list[tuple[str, int]] = []
    for at, free in livephoto.numbered(want):
        if free is not None:                    # but the clip of a Live Photo may have a number further on (livephoto.spot)
            continue
        try:
            st = os.stat(at, follow_symlinks=False)
            if stat.S_ISREG(st.st_mode) and st.st_size == size:
                same.append((at, st.st_mtime_ns))
        except OSError:
            pass
    if same:
        # On a volume that takes IMG_1.JPG for IMG_1.jpg, only a name spelled the way the folder has it counts:
        # the answer names the file, and the index would list it a second time under the other spelling.
        try:
            names = set(os.listdir(os.path.dirname(want)))
        except OSError:
            return None
        same = [(at, mtime) for at, mtime in same if os.path.basename(at) in names]
    left = READ_AGAIN
    for at, mtime in reversed(same):
        known = _stored.get(at)
        if known and known[:2] == (size, mtime):
            if known[2] == whole:
                return at
            continue                            # stored here from other bytes: another file, without reading it
        if size <= left:
            left -= size
            try:
                if _sha(at) == whole:
                    return at
            except OSError:
                pass
    return None


@router.post("/api/send")
async def send(request: Request, name: str = ""):
    """One file with the device's key (Authorization: Bearer on_…): as a form's file, which brings its
    name along (what the Shortcut does), or as the request's body. Sent a second time because the first
    answer got lost, it's stored once (_delivered, _earlier)."""
    from starlette.concurrency import run_in_threadpool as pool
    key = request.headers.get("authorization", "").removeprefix("Bearer ").strip()

    def begin():
        with db.connect() as c:
            d = c.execute("SELECT id, who, name, folder FROM device_keys WHERE key_hash = %s", (_hash(key),)).fetchone() if key.startswith("on_") else None
            u = accounts.by_key(c, d["who"]) if d else None
            if not d or not u:
                raise HTTPException(401, "This key isn't valid. Make a new one in OneNAS: Settings → People & sharing → Send from your phone.")
            tok = accounts.CURRENT.set(u)
            try:
                if u["role"] != "owner":
                    files._abs(d["folder"])
                    # It may have been more than it is now when the key was made: an editor, or one that sees all folders
                    if not accounts.sends_into(u, d["folder"]):
                        raise HTTPException(403, f"Your account can't put files into {d['folder']} any more. Make a new key in OneNAS: "
                                                 "Settings → People & sharing → Send from your phone.")
                full = files._comes_into(c, d["folder"])
            finally:
                accounts.CURRENT.reset(tok)
        with files._disk():
            organize.make_dirs(full)
        return d, u, full
    d, u, full = await pool(begin)
    ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    heard = files._unless_silent(request)
    body: Any = heard.stream()
    if ctype == "multipart/form-data":
        with files._disk():                     # it's kept in a temporary file until all of it is here
            form = await heard.form(max_files=1, max_fields=5)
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
    said = ctype not in UNSAID
    ext = (EXT.get(ctype) or mimetypes.guess_extension(ctype) or "") if said else ""
    base = re.sub(r"[\x00-\x1f\x7f]+", " ", name).strip()
    # A name made up here ends in the time's seconds, ".05", which is no ending: it always gets one.
    # A name the sender gave gets one only when it has none, and a number after a number is none there either
    # ("Scan 10.30.05", "Report v1.2"). Nor is it after a letter, when what the file is was said ("Invoice No.5").
    # After another ending it's one, "big.pdf.001" is a part of a bigger file, and so "film.001" may be, of no known type.
    bare = not re.search(r"\.[A-Za-z0-9]{1,5}$", base)
    if number := re.fullmatch(r"(.+)\.\d{1,5}", base):
        bare = number[1][-1].isdigit() or said and not any(mimetypes.guess_type(number[1]))
    named = bool(base)
    if not named:
        base = f"{'Note' if ctype == 'text/plain' else 'From ' + d['name']} {datetime.now():%Y-%m-%d %H.%M.%S}"
    if ext and bare:
        base += ext
    # What a name can't have becomes a dash, and one that's too long is cut before its ending. A page is called what its
    # title is, with a question mark or a colon in it or two hundred letters long, and nobody at the phone sees a refusal
    # or is asked for another name.
    base, most = "".join("-" if ch in files.BAD_NAME else ch for ch in base), _longest(full)
    if len(base) > 200 or len(base.encode("utf-8", "surrogatepass")) > most:
        end = m.group() if (m := re.search(r"\.[A-Za-z0-9]{1,12}$", base)) else ""       # .webarchive too, which is how Safari shares a page
        base = organize.cut(base.removesuffix(end)[:180], most - 20).rstrip(" .") + end         # an ending that's only found below still fits
    fname = files._name(base)
    with files._disk():
        size, head, (fd, tmp) = 0, b"", await pool(tempfile.mkstemp, dir=full, prefix=".onenas-upload-")
        whole, placed = hashlib.sha256(), False     # a hash of every byte; whether the temporary file became the stored one
        try:
            out = os.fdopen(fd, "wb")

            def put(chunk: bytes) -> None:
                out.write(chunk)
                whole.update(chunk)
            try:
                async for chunk in body:
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise HTTPException(413, "That file is bigger than 20 GB")
                    if len(head) < 16:              # the first bytes can come a few at a time
                        head += chunk[:16 - len(head)]
                    await pool(put, chunk)
            finally:
                await pool(out.close)               # on a thread too (files.upload)
            if not size:
                raise HTTPException(400, "Nothing was sent. In the Shortcut, check that the form's file field has the Repeat Item in it.")
            if not said and bare and (end := _ending(head)):
                try:
                    fname = files._name(fname + end)
                except HTTPException:
                    pass                            # too long with the ending: it keeps the name it has, rather than be refused now it's all here

            def finish():
                nonlocal placed
                want = livephoto.spot(tmp, os.path.join(full, fname))
                sent = os.path.join(d["folder"], fname if named else ""), size, whole.hexdigest()
                with _placing, db.connect() as c:       # until it's written down what this device sent
                    dest = _delivered(c, u, d["id"], *sent) or _earlier(os.path.join(full, fname), *sent[1:])
                    again, mtime = dest is not None, 0  # already here from an earlier try: answered as then, and not stored twice
                    if dest is None:
                        organize.match_owner(tmp, full)
                        mtime = os.stat(tmp).st_mtime_ns    # the file's own time, which it keeps under its new name
                        dest = organize.place(tmp, want)
                        placed = True
                        _remember(dest, size, mtime, whole.hexdigest())
                    rel = os.path.relpath(dest, os.path.realpath(config.DATA_ROOT))
                    # The earlier try's file as well: it may have been cut off before this
                    if files._scans_keep(c, rel) and (item := scanner.index_one(c, rel)) and not again:
                        c.execute("DELETE FROM device_sent WHERE at < now() - %s::interval", (A_DAY,))
                        c.execute("INSERT INTO device_sent (device, want, size, hash, mtime, item_id) VALUES (%s, %s, %s, %s, %s, %s)",
                                  (d["id"], *sent, mtime, item))
                    c.execute("UPDATE device_keys SET last_used = now(), files = files + %s WHERE id = %s", (0 if again else 1, d["id"]))
                return rel, again
            rel, again = await pool(finish)
        finally:
            if not placed:                          # refused, cut off, or here already: the temporary file goes
                try:
                    await pool(os.unlink, tmp)
                except OSError:
                    pass
    if not again:
        await pool(activity.log, "move", f"Received {rel} from {d['name']}", request, dedupe=60, who=d["name"])
    folder = (os.path.dirname(rel) or "the main folder") if again else d["folder"]         # where it is by now
    return {"ok": True, "message": f"Saved to {folder}", "name": os.path.basename(rel)}
