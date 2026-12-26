"""Locked folders: for IDs, tax returns, medical papers. OneNAS doesn't index what's inside (so it
isn't in search, Ask, the AI, alerts, Home or the database at all), nothing in them can be shared
or moved by OneNAS, and opening one asks for the password again. It stays open in that browser for
10 minutes. Only the owner sees them; other accounts don't.

Locking a folder forgets everything OneNAS had indexed inside it, along with its thumbnails. The
files themselves don't change, and other apps on the NAS (Immich, a file manager) still see them."""
import json
import mimetypes
import os
import posixpath
import re
import time

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse

from . import accounts, activity, auth, config, db, delivery, organize

router = APIRouter()
OPEN_FOR = 10 * 60


def folders(conn):
    try:
        v = json.loads(db.get_state(conn, "locked_folders") or "[]")
    except ValueError:
        v = []
    return [f for f in v if isinstance(f, str)]


def is_locked(conn, rel, lst=None):
    return accounts._in((rel or "").strip("/"), lst if lst is not None else folders(conn))


def _spelled(rel: str) -> str:
    """A folder's path as scans meet it, with each name as the disk has it. Some disks take vault for Vault, but scans and
    the index go by the letters."""
    at = ""
    for name in rel.split("/"):
        here = posixpath.join(at, name)
        try:
            names = os.listdir(os.path.join(config.DATA_ROOT, at))
        except OSError:                         # one that may be gone through but not listed
            names = [name]
        if name not in names:
            alike = (posixpath.join(at, n) for n in names if accounts._alike(n) == accounts._alike(name))
            here = next((p for p in alike if organize._same_file(p, here)), here)
        at = here
    return at


def _meant(path: str) -> str | None:
    """The folder somebody names, by the path that scans meet it by: where a link leads, since it's the folder that is to be
    locked and not one of the ways to it. None when that's no folder in the NAS."""
    from . import files
    rel = organize.safe_rel(path.strip("/"), exact=True)
    at = files._leads(rel) if rel else "."
    if at.split("/")[0] in (".", "..") or not os.path.isdir(os.path.join(config.DATA_ROOT, at)):
        return None
    return _spelled(at)


def _moved_to(conn, f: str) -> str:
    """Where the folder is by now that was locked at `f`: there, or where a link in its place leads. That can be some other
    folder too, one that took in its files, say. A folder of another name that OneNAS knows files in is taken for that:
    nobody locked it, and with its files all that's known about them would be forgotten."""
    at = _meant(f) or f
    was, now = (accounts._alike(posixpath.basename(p)) for p in (f, at))
    if now != was and conn.execute("SELECT 1 FROM items WHERE path LIKE %s LIMIT 1", (_like(at),)).fetchone():
        return f
    return at


def follow(conn) -> None:
    """Keeps each lock on its folder, by the path that scans meet that one by (_meant). It's another path since somebody gave
    the folder other capitals, on a disk that takes both for one name, or put it elsewhere and left a link in its place. A
    scan asks for this before it begins, or it would read what's in there. Not over a lock put or ended at this moment."""
    kept, lst = db.get_state(conn, "locked_folders"), folders(conn)
    now = sorted({_moved_to(conn, f) for f in lst})
    if now != sorted(lst):
        conn.execute("UPDATE state SET value = %s WHERE key = 'locked_folders' AND value = %s", (json.dumps(now), kept))


def volumes_chosen(conn, was: list[dict[str, str]], now: list[dict[str, str]]) -> None:
    """There's another list of volumes in Drives & folders. What's locked on one whose folder has another name on it is locked
    by the new path as well, or the next scan would read it in for everybody. By the old one too: the volume is there until
    OneNAS has started again, and What changed and History name its files by it. One that's taken off the list with something
    locked on it is remembered (locked_volumes), as it can come back under another name."""
    from . import storage
    lst, known, same = folders(conn), [*was, *storage.configured(conn, "locked_volumes")], storage.same_volume

    def shut(v):                            # by the path inside it: "" for all of it
        return [f[len(v["name"]):] for f in lst if f"{f}/".startswith(f"{v['name']}/")]
    new = {d["name"] + f for v in known for d in now if same(v, d) for f in shut(v)} - set(lst)
    if new:
        _change(conn, lambda held: {*held, *new})
    db.set_state(conn, "locked_volumes", json.dumps([v for v in known if shut(v) and not any(same(v, d) for d in now)]))


def _like(f):
    return f.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%"


def _change(conn, new) -> None:
    """Changes the list of locked folders by what it is at that moment: two folders may be locked at once, or one while another
    is unlocked, on the phone and on the computer. Whoever wrote down last what they had read before took the other's lock off."""
    with conn.transaction():
        conn.execute("INSERT INTO state(key, value) VALUES ('locked_folders', '[]') ON CONFLICT (key) DO NOTHING")
        conn.execute("SELECT 1 FROM state WHERE key = 'locked_folders' FOR UPDATE")
        db.set_state(conn, "locked_folders", json.dumps(sorted(new(folders(conn)))))


def as_there(conn, place: str, to: str) -> list[str]:
    """A folder is about to be put back into another one (`to`) from a copy of what was at `place`: what's locked there is locked
    in `to` as well, before anything of it comes, or it would lie open beside the locked one, be read and turn up in searches.
    Gives back what was locked for it, for not_there() once all has come."""
    lst = folders(conn)
    here = [os.path.join(to, *f.split("/")[place.count("/") + 1:]) for f in lst if accounts._in(f, [place])]
    if to not in here and is_locked(conn, place, lst):
        here.append(to)
    if here:
        _change(conn, lambda now: {*now, *here})
    return here


def not_there(conn, here: list[str]) -> None:
    """Of what as_there locked, the folders that nothing has come for aren't on the list any more."""
    gone = {f for f in here if not os.path.isdir(os.path.join(config.DATA_ROOT, f))}
    if gone:
        _change(conn, lambda now: set(now) - gone)


def forget(conn, f):
    """Drop what was indexed inside a newly locked folder, and its thumbnails."""
    from . import thumbs
    rows = conn.execute("SELECT id, path, ext, mtime, kind FROM items WHERE path LIKE %s", (_like(f),)).fetchall()
    for r in rows:
        for size in (thumbs.SIZE, thumbs.LARGE):
            for p in (thumbs._cache_path(r, size), thumbs._legacy_path(r, size)):
                try:
                    os.unlink(p)
                except (OSError, Exception):
                    pass
    conn.execute("DELETE FROM items WHERE path LIKE %s", (_like(f),))
    # and about what went from it to the Trash, or is only just back from there
    conn.execute("DELETE FROM trash_kept WHERE item->>'path' LIKE %s OR path LIKE %s", (_like(f), _like(f)))
    conn.execute("DELETE FROM import_left WHERE dest LIKE %s OR export = %s OR export LIKE %s", (_like(f), f, _like(f)))    # and what an import knew of it
    conn.execute("UPDATE shares SET revoked_at = now() WHERE revoked_at IS NULL AND (path = %s OR path LIKE %s)", (f, _like(f)))
    # Nor does anything wait in Review to go in there. One that's being approved at this very moment is left to that
    # (organize._deciding): its lock is tried for a few hundred at a time, as the database has room for only so many.
    to = [r["id"] for r in conn.execute("SELECT id FROM suggestions WHERE status = 'pending' AND to_path LIKE %s", (_like(f),))]
    for i in range(0, len(to), 500):
        conn.execute(f"""WITH free AS MATERIALIZED (SELECT id FROM suggestions WHERE id = ANY(%s) AND pg_try_advisory_xact_lock({organize.DECIDING}, (id %% 2147483648)::int))
                         DELETE FROM suggestions s USING free WHERE s.id = free.id AND s.status = 'pending'""", (to[i:i + 500],))
    return len(rows)


def _need_password(request, pw):
    addr = request.client.host if request.client else "?"
    if auth.locked_for(addr):
        raise HTTPException(429, "Too many wrong passwords. Try again later.")
    if not auth.check_password(pw, config.AUTH["hash"]):
        auth.failed(addr)
        raise HTTPException(403, "Your password isn't right")
    auth.succeeded(addr)


def _token(request):
    from .setup import COOKIE
    return request.cookies.get(COOKIE, "")


def is_open(conn, request):
    row = conn.execute("SELECT unlocked_until FROM sessions WHERE token_hash = %s", (auth._digest(_token(request)),)).fetchone()
    return bool(row and row["unlocked_until"] and row["unlocked_until"].timestamp() > time.time())


def closed(conn, request) -> list[str]:
    """The locked folders, for as long as they aren't open in this browser. What's in them isn't named there then, to the
    owner either."""
    lst = folders(conn)
    return [] if lst and is_open(conn, request) else lst


def view_sql(conn, request, *cols):
    """accounts.view_sql for the lists of what went on (What changed, History, what was decided in Review), which keeps
    from the owner too what names something in a folder that's closed. They go back to before it was locked, and nothing
    is deleted from them: opened, or not locked any more, it's all there again."""
    if not accounts.is_owner():
        return accounts.view_sql(conn, *cols)
    shut = [_like(f) for f in closed(conn, request)]
    return "".join(f" AND NOT {col} LIKE ANY(%s::text[])" for col in cols if shut), [shut for _ in cols if shut]


def named(conn, request, rows, key="path"):
    """Of the links and shared folders that a page lists, those it may name (`key` is the place). What's in a locked folder
    comes back to the owner once it's opened in this browser; the folder itself is known to the owner, and not there for others."""
    shut, at = closed(conn, request), posixpath.dirname if accounts.is_owner() else str
    return [r for r in rows if not is_locked(conn, at(r[key]), shut)]


# The fields of what goes through unsaid that hold a word of OneNAS's own, or a time: a folder can be called Text, Done or 2026, too.
# And how the Admin's own browser looks, which came from there
OWN_WORDS = frozenset(("format", "field", "match_type", "by", "kind", "state", "night", "at", "made", "browser"))


def unsaid(conn, v, shut: list[str] | None = None, admin=False):
    """What an Admin is told in place of `v` (a text, or lists and such of them): not the name of a locked folder, nor that
    there is one. The owner gets it all, or with `admin` what an Admin would. A text that says so is left out of a list, as is
    a row with such a text anywhere in it, and empty elsewhere: where that can come back to be saved, the caller sees to it
    that nothing goes by it (setup.instead). It's judged by what somebody can have written there, not by what a field is
    called, nor by OWN_WORDS."""
    if accounts.is_owner() and not admin:
        return v
    if shut is None:
        shut = folders(conn)
    if not shut:
        return v
    names = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(f) for f in shut) + r")(?!\w)|\blocked folder|\bwhich is locked", re.IGNORECASE)

    def go(x):
        if isinstance(x, str):
            return "" if names.search(x) else x
        if isinstance(x, dict):
            return {k: y if k in OWN_WORDS else go(y) for k, y in x.items()}
        if isinstance(x, (list, tuple)):
            return [go(y) for y in x if not says(y)]
        return x

    def says(x) -> bool:                # a saved search without its folder would be one for all files: that isn't emptied in its row
        if isinstance(x, dict):
            return any(says(y) for k, y in x.items() if k not in OWN_WORDS)
        return isinstance(x, str) and bool(names.search(x))
    return go(v)


def _owner():
    if not accounts.is_owner():
        raise HTTPException(404, "not found")


@router.get("/api/locked")
def list_locked(request: Request):
    _owner()
    with db.connect() as c:
        lst = folders(c)
        op = is_open(c, request)
    return {"folders": lst, "open": op}


@router.post("/api/locked")
def lock(request: Request, body: dict = Body(...)):
    _owner()
    rel = _meant(str(body.get("path") or ""))
    if not rel:
        raise HTTPException(400, "Pick a folder inside OneNAS")
    try:
        # In its turn: it, or a folder it's in, may be on its way to another place (to another drive that takes a while),
        # and the old one would be locked
        with organize.on_its_way(rel), db.connect() as c:
            if not os.path.isdir(os.path.join(config.DATA_ROOT, rel)):
                raise HTTPException(400, "Pick a folder inside OneNAS")
            lst = folders(c)
            if any(rel == f or rel.startswith(f + "/") for f in lst):          # to the letter, as scans go by it
                return {"folders": lst}
            # Only the same folder by another spelling goes off the list. One that's locked inside it stays on: it had its lock
            # before this one, and would be open to all when this one isn't to be locked any more
            _change(c, lambda held: [f for f in held if f.count("/") > rel.count("/") or not accounts._in(f, [rel])] + [rel])
            n, lst = forget(c, rel), folders(c)
    except organize.MoveError as e:
        raise HTTPException(409, str(e)) from None
    activity.log("security", f"Locked {rel} (forgot {n} indexed file{'s' if n != 1 else ''})", request)
    return {"folders": sorted(lst), "forgot": n}


@router.post("/api/locked/remove")
def unlock_for_good(request: Request, body: dict = Body(...)):
    _owner()
    _need_password(request, body.get("password"))
    rel = str(body.get("path") or "").strip("/")
    at = _meant(rel)                    # the same folder by the address of a link to it, or in other capitals
    with db.connect() as c:
        _change(c, lambda held: [f for f in held if f != rel and (at is None or _meant(f) != at)])
        db.set_state(c, "scan_requested", "1")
        lst = folders(c)
    activity.log("security", f"Stopped locking {at or rel}; OneNAS will index it again", request)
    return {"folders": lst}


@router.post("/api/locked/open", dependencies=[Depends(auth.one_try)])
def open_locked(request: Request, body: dict = Body(...)):
    """Enter the password to see locked folders in this browser for 10 minutes."""
    _owner()
    _need_password(request, body.get("password"))
    with db.connect() as c:
        c.execute("UPDATE sessions SET unlocked_until = now() + %s * interval '1 second' WHERE token_hash = %s",
                  (OPEN_FOR, auth._digest(_token(request))))
    activity.log("security", "Opened the locked folders", request)
    return {"open_for": OPEN_FOR}


@router.post("/api/locked/close")
def close_locked(request: Request):
    with db.connect() as c:
        c.execute("UPDATE sessions SET unlocked_until = NULL WHERE token_hash = %s", (auth._digest(_token(request)),))
    return {"ok": True}


def _inside(conn, request, rel):
    from . import files
    _owner()
    rel = organize.safe_rel((rel or "").strip("/"), exact=True)
    if not rel or not any(is_locked(conn, at) for at in (rel, files._leads(rel))):          # a link may lead in there
        raise HTTPException(404, "not found")
    if not is_open(conn, request):
        raise HTTPException(423, "Locked. Enter your password to open it.")
    root = os.path.realpath(config.DATA_ROOT)
    full = os.path.realpath(os.path.join(root, rel))
    if not full.startswith(root + os.sep):
        raise HTTPException(404, "not found")
    return rel, full


@router.get("/api/locked/list")
def list_inside(request: Request, path: str = Query(..., max_length=4000)):
    with db.connect() as c:
        rel, full = _inside(c, request, path)
    if not os.path.isdir(full):
        raise HTTPException(404, "not found")
    out = {"path": rel, "folders": [], "files": []}
    with os.scandir(full) as it:
        for e in sorted(it, key=lambda e: e.name.lower()):
            if e.name.startswith("."):
                continue
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            if e.is_dir(follow_symlinks=False):
                out["folders"].append({"name": e.name, "mtime": st.st_mtime})
            elif e.is_file(follow_symlinks=False):
                out["files"].append({"name": e.name, "path": posixpath.join(rel, e.name), "size": st.st_size, "mtime": st.st_mtime,
                                     "ext": os.path.splitext(e.name)[1].lower()})
    return out


@router.get("/api/locked/file")
def locked_file(request: Request, path: str = Query(..., max_length=4000), download: bool = False):
    with db.connect() as c:
        rel, full = _inside(c, request, path)
    if not os.path.isfile(full):
        raise HTTPException(404, "not found")
    activity.log("download", f"Opened {rel} (locked)", request, dedupe=600)
    return FileResponse(full, filename=os.path.basename(full), media_type=mimetypes.guess_type(full)[0] or "application/octet-stream",
                        content_disposition_type="attachment" if download else delivery.shown(full),
                        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})
