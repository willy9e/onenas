"""Moving OneNAS to a new NAS, and restoring a backup.

On the old NAS you download one file: the newest backup. It has everything OneNAS knows (tags,
albums, people, accounts, settings, reminders, history), but not your files, which you copy across
yourself with the folders kept as they are. On the new NAS you give OneNAS that file. The backup
container restores it next to the empty database and then swaps the two (backup/backup.sh restore),
so a file that doesn't restore changes nothing.

After that OneNAS waits (move_waiting). It compares the restored index with what's on this NAS,
folder by folder, and lets you say where a folder is now if it's somewhere else. Only when you say
the files are here does it scan again: a scan before that would forget every file it can't find,
with its tags, and the off-site copy would clear out what's there.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import posixpath
import secrets
import shutil
import tempfile
import threading
import time
from contextlib import suppress
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.responses import FileResponse

from . import accounts, activity, addons, backups, changes, config, db, files, locked, offsite_files, organize, scanner, storage

log = logging.getLogger("onenas.movein")
router = APIRouter()
_tickets: dict[str, tuple[str, float]] = {}
SAMPLE = 60
TOLD = "move_told"          # the folders said to be somewhere else here (folder(), below), until the files are said to be here


def _p(name: str) -> str:
    return os.path.join(backups.STATE_DIR, name)


def _owner(request: Request | None = None, password: str | None = None) -> None:
    if not accounts.is_owner():
        raise HTTPException(403, "Only the owner can do that")
    if request is not None:
        from . import setup
        setup._need_password(request, password)


def waiting(conn) -> bool:
    return db.get_state(conn, "move_waiting") == "1"


def _kept(conn) -> str | None:
    """What there is to go back to (backup/backup.sh keeps it): what was here "before" the last restore that worked, whatever
    came of one after it, or the "backup" itself, once somebody has gone back. That's the one of the two that was made
    later, and databases are numbered as they're made."""
    r = conn.execute("""SELECT k.oid > d.oid AS later FROM pg_database d JOIN pg_database k ON k.datname = d.datname || '_before_restore'
                        WHERE d.datname = current_database()""").fetchone()
    return None if r is None else "backup" if r["later"] else "before"


def status() -> dict[str, Any] | None:
    try:
        with open(_p("restore-status.json")) as f:
            v = json.load(f)
        return v if isinstance(v, dict) else None
    except (OSError, ValueError):
        return None


def _say(st: dict[str, Any]) -> None:
    """Write the restore's status, as a new file put in the old one's place: the old one is often the
    backup service's own, which the pages can't write into when they run as another user (PUID)."""
    tmp = _p("restore-status.json.tmp2")
    with open(tmp, "w") as f:
        json.dump(st, f)
    os.replace(tmp, _p("restore-status.json"))


# A restore is finished, and the next one asked for, one after the other: "done" would be written over the "running" of the next
_turn = threading.RLock()


# How often bringing a backup up to this version may fail before the pages are told that it doesn't work. The first
# tries can fail for the database alone: everyone's disconnected when the two change places, and it may be starting.
STUCK = 3


def _finish() -> None:
    """The database has just changed under us: bring its tables up to this version, load its settings."""
    with _turn:
        st = status()
        if not st or st.get("state") != "swapped":
            return
        try:
            db.init()
            with db.connect() as c:
                config.invalidate()
                config.refresh(c, max_age=0)
                addons.tables_again(c)
        except Exception as e:
            # Written down, for shown(): it's tried again every few seconds, and left at a line in the log each time
            # the pages said "Restored…" for ever, with no way back
            why = (str(e).strip().splitlines() or [type(e).__name__])[0][:200]
            with suppress(OSError):
                _say({**st, "tries": int(st.get("tries") or 0) + 1, "error": why})
            raise
        st = {k: v for k, v in st.items() if k not in ("tries", "error")}
        st["state"] = "done"
        _say(st)
    log.info("restored: %s", st.get("message"))


def unfinished() -> bool:
    """Whether a restore's last step is still to be done: the backup is in place, and not brought up to this version yet."""
    return (status() or {}).get("state") == "swapped"


def shown() -> dict[str, Any] | None:
    """The restore's status as the pages are told it. One that's in place and can't be brought up to this version, try
    after try, has failed for them, with why and what to do: that isn't busy, so they offer the way back, which the
    backup service takes as ever. It stays "swapped" in the file and is tried again: a newer OneNAS may be able to."""
    st = status()
    if not st:
        return st
    if st.get("state") == "swapped" and int(st.get("tries") or 0) >= STUCK:
        st = {**st, "state": "failed", "stuck": True, "message": f"{st.get('message') or 'Restored'}, but this version of OneNAS can't bring it up to date: "
              f"{str(st.get('error') or 'it failed').rstrip('. ')}. If it was made by a newer OneNAS, update this one, and it goes on by itself. "
              "If not, go back to what was here before."}
    return {k: v for k, v in st.items() if k not in ("tries", "error")}


def start() -> None:
    def loop() -> None:
        while True:
            try:
                _finish()
            except Exception as e:
                log.warning("finishing the restore: %s", e)
            time.sleep(4)
    threading.Thread(target=loop, name="movein", daemon=True).start()


# ---------------------------------------------------------------- leaving: one file to take along
@router.post("/api/move/ticket")
def ticket(request: Request, body: dict = Body(...)):
    """A one-time address for downloading a backup (it holds every account and setting, so it asks for your password)."""
    _owner(request, body.get("password"))
    have = backups.listing()
    if not have:
        raise HTTPException(409, "There's no backup yet. Press Back up now first, and wait until it's done.")
    name = str(body.get("file") or have[0]["file"])
    if name not in {b["file"] for b in have}:
        raise HTTPException(404, "That backup isn't there any more")
    t = secrets.token_urlsafe(24)
    now = time.time()
    for k in [k for k, (_, at) in _tickets.items() if now - at > 600]:
        _tickets.pop(k, None)
    _tickets[t] = (name, now)
    activity.log("security", f"Downloaded the backup {name}", request)
    return {"url": f"/api/move/file?ticket={t}", "file": name}


@router.get("/api/move/file")
def file(ticket: str = Query(..., max_length=80)):
    _owner()
    name, at = _tickets.pop(ticket, ("", 0.0))
    if not name or time.time() - at > 600:
        raise HTTPException(404, "That download link has been used. Press the button again.")
    return FileResponse(os.path.join(backups.BACKUP_DIR, name), filename=name, media_type="application/octet-stream", headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------- arriving
def _sample(conn, folder: str) -> list[str]:
    """Some of the files the index has in a folder ("" for the ones at the top): the same ones each time."""
    w, p = ("path LIKE %s", files._like(folder) + "/%") if folder else ("position('/' in path) = 0 AND %s = ''", "")
    return [r["path"] for r in conn.execute(f"SELECT path FROM items WHERE {w} ORDER BY md5(id::text) LIMIT {SAMPLE}", (p,)).fetchall()]


def _here(paths: list[str]) -> int:
    """How many of these are on this NAS. Not what's behind a link: a scan doesn't follow those, and would forget it."""
    root = os.path.realpath(config.DATA_ROOT)
    return sum(os.path.isfile(p) and os.path.realpath(p) == p for p in (os.path.join(root, p) for p in paths))


def _scanned(conn, folders: list[str]) -> list[str]:
    """Those of these folders that scans go into (scanner.walk). They pass by the Trash, the NAS's own folders, app
    libraries, what's locked or left out in Settings, and links: files said to be in there would be forgotten."""
    vols = {d["name"] for d in storage.configured(conn)}
    out = {*locked.folders(conn), *config.EXCLUDE_FOLDERS, *storage.removed(conn)}

    def passed_by(rel: str) -> bool:
        above, name = posixpath.split(rel)
        return (rel in out or scanner.excluded(name) or config.library_dir(name) or scanner.system_here(above, name, vols)
                or os.path.islink(os.path.join(config.DATA_ROOT, rel)) or (above != "" and passed_by(above)))
    return [f for f in folders if not passed_by(f)]


def _folders(conn) -> list[dict[str, Any]]:
    """Each top folder in the index: how many files, and how many of a sample are on this NAS. Those that aren't here
    come first, also when they're small: the pages show the first of a long list, and only there can it be said
    where they are now. The files of one that nobody sees are forgotten once scanning starts."""
    out = []
    for r in conn.execute("""SELECT CASE WHEN position('/' in path) > 0 THEN split_part(path, '/', 1) ELSE '' END AS folder, count(*) AS n
                             FROM items GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 200""").fetchall():
        got = _sample(conn, r["folder"])
        out.append({"folder": r["folder"], "files": r["n"], "found": round(100 * _here(got) / max(1, len(got)))})
    return sorted(out, key=lambda f: f["found"] >= 50)


def _found(fs: list[dict[str, Any]], empty: int = 0) -> int:
    """How much of all the files is here, in whole percent. The page shows this figure and ready() goes
    by the same one: at 94.6 the page said 95 and "They're here", and was turned down every time."""
    total = sum(f["files"] for f in fs)
    return round(sum(f["files"] * f["found"] for f in fs) / total) if total else empty


@router.get("/api/move")
def info():
    _owner()
    bk = backups.info()
    here: list[str] = []
    with db.connect() as c:
        w = waiting(c)
        fs = _folders(c) if w else []
        if w:
            try:
                here = _scanned(c, sorted(d for d in os.listdir(config.DATA_ROOT) if not d.startswith((".", "@", "#")) and os.path.isdir(os.path.join(config.DATA_ROOT, d))))[:200]
            except OSError:
                pass
        kept = _kept(c)
    return {"online": bk["online"], "backups": bk["files"], "status": shown(), "waiting": w, "folders": fs,
            "found": _found(fs), "here": here, "kept": kept is not None, "went_back": kept == "backup",
            "uploaded": os.path.isfile(_p("restore/upload.dump")), "data_root": config.DATA_ROOT}


# One backup file arrives at a time: the page says "Received" for the one that is then restored, so a
# second one mustn't take its place meanwhile. _arriving is the one on its way, with when it last got a
# piece. A sender that left without closing its connection (a phone out of range) would hold the place
# for ever, so one that has been quiet for QUIET seconds makes way for the next.
QUIET = 30
_arriving: dict[str, float] | None = None


@router.put("/api/move/upload")
async def upload(request: Request):
    """The backup file from the old NAS, as the request's body."""
    global _arriving
    from starlette.concurrency import run_in_threadpool as pool
    _owner()
    if _arriving and time.monotonic() - _arriving["at"] < QUIET:
        raise HTTPException(409, "A backup file is already being sent to this NAS. Wait for it to finish.")
    mine = _arriving = {"at": time.monotonic()}      # nothing waits between the look and this, so two can't both get in
    d, tmp, size = _p("restore"), "", 0

    def begin() -> tuple[int, str, int]:
        os.makedirs(d, exist_ok=True)
        for old in os.listdir(d):                    # the half-sent files of sends that never ended: they'd take up the room
            if old.startswith(".upload") and old.endswith(".part"):
                os.unlink(os.path.join(d, old))
        room = shutil.disk_usage(d).free - (1 << 30)
        # a file of its own (made so that only OneNAS can read it): two sends never write into the same one
        return (*tempfile.mkstemp(dir=d, prefix=".upload-", suffix=".part"), room)

    def clear() -> None:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)
    try:
        # What waits for the disk is done on a thread, not only the writing: this runs on the one loop that answers
        # everybody, and with a disk that has to wake up first every page waited along
        fd, tmp, room = await pool(begin)
        f = os.fdopen(fd, "wb")
        try:
            async for chunk in request.stream():
                mine["at"] = time.monotonic()
                if not size and not chunk.startswith(b"PGDMP"):
                    raise HTTPException(400, "That isn't a OneNAS backup. Pick the file named onenas-….dump")
                size += len(chunk)
                if size > room:
                    raise HTTPException(413, "There isn't enough free space on this NAS for that file")
                await pool(f.write, chunk)
                mine["at"] = time.monotonic()
        finally:
            await pool(f.close)
        if not size:
            raise HTTPException(400, "Nothing was sent")
        if _arriving is not mine:
            raise HTTPException(409, "This file stopped arriving for a while, and another backup file was sent to this NAS meanwhile. If this is the one you want, send it again.")
        await pool(os.replace, tmp, os.path.join(d, "upload.dump"))
    finally:
        try:
            await pool(clear)
        except asyncio.CancelledError:               # the request was given up meanwhile: then here, rather than leave it lying
            clear()
            raise
        finally:
            if _arriving is mine:
                _arriving = None
    return {"ok": True, "bytes": size}


@router.post("/api/move/restore")
def restore(request: Request, body: dict = Body(...)):
    """Put a backup in place of what's here: the uploaded one, one from the backup folder, or undo the last restore."""
    _owner(request, body.get("password"))
    what = str(body.get("file") or "")
    bk = backups.info()
    if not bk["online"]:
        raise HTTPException(409, "The backup service isn't running on this NAS, and it does the restoring. Run install.sh once to add it.")
    if what == "upload":
        if not os.path.isfile(_p("restore/upload.dump")):
            raise HTTPException(409, "Pick the backup file first")
    elif what != "undo" and what not in {b["file"] for b in bk["files"]}:
        raise HTTPException(404, "That backup isn't there any more")
    doing, waits = "Started restoring a backup", "Waiting for the backup service"
    if what == "undo":
        with db.connect() as c:
            if _kept(c) == "backup":
                doing = "Went to the restored backup again"
            else:           # worded like what the backup service says of it then: the page goes by that for whose password it will be (movein.ts)
                doing, waits = "Undid a restore", "Waiting to put back what was here before"
    with _turn:
        if (status() or {}).get("state") == "running":
            raise HTTPException(409, "A restore is already running")
        try:
            _finish()               # the one before, if it's only just in place: when this one fails, that's what OneNAS goes on with
        except Exception as e:      # but never in the way of going back from a backup that can't be used here
            log.warning("finishing the restore before this one: %s", e)
        _say({"state": "running", "message": waits, "items": 0, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
        # Under another name first, like the status: the backup service looks every few seconds and takes what it finds
        # for the whole request. One it met in the instant before the name was in it was no backup's, and was dropped
        tmp = _p("restore-request.tmp2")
        with open(tmp, "w") as f:
            f.write(what)
        os.replace(tmp, _p("restore-request"))
    activity.log("security", doing, request)
    return {"ok": True}


def _in(a: str, b: str) -> bool:
    """Is folder a the folder b, or inside it?"""
    return a == b or a.startswith(b + "/")


def _renamed(body: dict) -> list[tuple[str, str]]:
    """The folders that are somewhere else here, each as (where it was, where it is now): the one a
    request names, or all the ones in its "pairs"."""
    raw = body["pairs"] if "pairs" in body else [body]
    if not isinstance(raw, list) or not raw:
        raise HTTPException(400, "Say which folder it was, and where it is now")
    if len(raw) > 200:
        raise HTTPException(400, "That's more folders than can be told at once (200)")
    pairs: list[tuple[str, str]] = []
    for p in raw:
        old, new = (organize.safe_rel(str(p.get(k) or "").strip("/"), exact=True) if isinstance(p, dict) else None for k in ("from", "to"))
        if not old or not new or old == new:
            raise HTTPException(400, "Say which folder it was, and where it is now")
        if not os.path.isdir(os.path.join(config.DATA_ROOT, new)):
            raise HTTPException(400, f"There's no folder {new} on this NAS")
        pairs.append((old, new))
    for n, (a, _) in enumerate(pairs):
        for b, _ in pairs[n + 1:]:
            if a == b:
                raise HTTPException(400, f"{a} was given two places. Say where it is once.")
            if _in(a, b) or _in(b, a):
                raise HTTPException(400, f"{a if _in(a, b) else b} is inside {b if _in(a, b) else a}. Say where one of the two is, not both.")
    return pairs


def _in_the_way(conn, was: str, new: str) -> list[int]:
    """Where both folders had a file of the same name, there's room for one of the two, with its tags: the ids of the
    others. The one that stays is the one that's really here, told by its size and then its time, as a scan tells
    whether a file has changed. Where that says nothing, it's the one that was in this place already."""
    def fits(path: str, size: int | None, mtime: datetime | None) -> int:
        try:
            st = os.stat(os.path.join(config.DATA_ROOT, path))
        except OSError:
            return 0
        # not every disk knows the time to the second
        return 0 if st.st_size != size else 2 if mtime and abs(st.st_mtime - mtime.timestamp()) <= 2 else 1
    both = conn.execute("""SELECT a.id, a.size, a.mtime, b.id AS there, b.size AS there_size, b.mtime AS there_mtime, b.path
                           FROM items a JOIN items b ON b.path = %s || substr(a.path, %s) WHERE a.path LIKE %s""",
                        (new, len(was) + 1, files._like(was) + "/%")).fetchall()
    return [r["there"] if fits(r["path"], r["size"], r["mtime"]) > fits(r["path"], r["there_size"], r["there_mtime"]) else r["id"] for r in both]


@router.post("/api/move/folder")
def folder(request: Request, body: dict = Body(...)):
    """A folder from the old NAS is somewhere else here: point its files (and their tags) at the new place.
    {"from", "to"} for one, or {"pairs": [{"from", "to"}, ...]} for several, all meant by the names the
    backup had: two folders that changed places, or a chain of new names, can only be told together."""
    _owner()
    pairs = _renamed(body)
    with db.connect() as c:
        with c.transaction():
            # One at a time: a second telling waits here for the first to be done, and then sees what that one did
            if not c.execute("SELECT 1 FROM state WHERE key = 'move_waiting' AND value = '1' FOR UPDATE").fetchone():
                raise HTTPException(409, "This is only for right after a restore")
            for _, new in pairs:
                if not _scanned(c, [new]):
                    raise HTTPException(400, f"OneNAS doesn't look in {new}, so it would forget the files there, with their tags. Put them in another folder on this NAS, and say that one.")
            taken = [old for n, (old, _) in enumerate(pairs) if any(_in(old, to) or _in(to, old) for m, (_, to) in enumerate(pairs) if m != n)]
            # Told again (the button pressed twice, another device, an answer that got lost and the same sent once
            # more), two folders that changed places would change back, and in a chain of new names the files that
            # have just come to a name would go on with the ones that had left it. What's in a folder then is there
            # and not where it's said to be. Where no other folder moves in, it takes half of the files to say so:
            # the pages offer this for a folder with fewer than that found, and what they ask for has to go.
            moves = []                  # of each folder: whether more of its files are where this puts them
            for old, new in pairs:
                got = _sample(c, old)
                there, then = _here(got), _here([new + p[len(old):] for p in got])
                moves.append(then > there)
                if there > then and (old in taken or there * 2 >= len(got)):
                    raise HTTPException(409, f"On this NAS more of the files of {old} are in {old} than in {new}, so nothing was changed. You may have said already where your folders are now: look at the list again.")
            # While the files are still being copied here, nothing on the disk says any of that, and the pages show those
            # folders as they did before it was told. So what's told is kept, with some of the files it moved, until "They're
            # here": the very same folders told again while those files are still where that put them is the same telling a
            # second time. So are folders that changed places, or a chain of new names, when they're told again among others,
            # or after others were. (Anything else is taken at its word, so a wrong one can be put right. When two folders
            # never changed places, it's the same words that put that right: they count as soon as the files on the disk bear
            # them out, for each of the folders.)
            try:
                told = {(str(old), str(new)): [int(i) for i in some] for old, new, some in json.loads(db.get_state(c, TOLD) or "[]")}
            except (ValueError, TypeError):
                told = {}
            done = [pair for pair, some in told.items() if pair in pairs
                    and c.execute("SELECT 1 FROM items WHERE id = ANY(%s) AND path LIKE %s LIMIT 1", (some, files._like(pair[1]) + "/%")).fetchone()]
            just_now = set(list(told)[-len(pairs):]) == set(pairs)          # the last ones told are at the end
            if (just_now or any(old in taken for old, _ in done)) and not all(moves[pairs.index(pair)] for pair in done):
                raise HTTPException(409, f"You've said already that {done[0][0]} is now {done[0][1]}, so nothing was changed. Look at the list again.")
            for old, new in pairs:
                told.pop((old, new), None)
                told[old, new] = [r["id"] for r in c.execute("SELECT id FROM items WHERE path LIKE %s ORDER BY id LIMIT 20", (files._like(old) + "/%",))]
            db.set_state(c, TOLD, json.dumps([[old, new, some] for (old, new), some in told.items()]))
            # A folder that another one moves into leaves first, for a place no file has. Told one after
            # the other, "Photos is now Pictures" put both folders' files under Pictures, and "Pictures is
            # now Old pictures" then took them all along: one folder's tags were gone after the scan.
            away = {old: f"\x01{secrets.token_hex(8)}/{n}" for n, old in enumerate(taken)}
            back = sum(organize.move_rows(c, old, to) for old, to in away.items())
            for old, new in pairs:
                was = away.get(old, old)
                c.execute("DELETE FROM items WHERE id = ANY(%s)", (_in_the_way(c, was, new),))
                if was != old:          # a booking or a recipe that was made of one is for those who could see it in its folder: that place says nobody's
                    c.execute("UPDATE gone_files SET path = %s || substr(path, %s) WHERE starts_with(path, %s)", (old, len(was) + 1, was + "/"))
                back += organize.move_rows(c, was, new)
            # What's locked in there, linked to, shared or sent to is there now, too. (What was in the new place already is here as well)
            accounts.folder_moved(c, dict(pairs), fresh=False)
        config.refresh(c, max_age=0)
        if back:                                    # some were only just back from the Trash, and aren't in the index again yet
            files._finish_soon()
        fs = _folders(c)
    for old, new in pairs:
        activity.log("move", f"After a restore: {old} is now {new}", request)
    return {"folders": fs}


@router.post("/api/move/ready")
def ready(request: Request, body: dict = Body(default={})):
    """The files are here: scan again, and let the off-site copy and clean-ups carry on."""
    _owner()
    with db.connect() as c:
        if waiting(c):
            found = _found(_folders(c), empty=100)      # no files in the index: none to forget
            if found < 95 and not body.get("anyway"):
                raise HTTPException(409, f"Only about {found}% of the files are here so far. Files that aren't here are forgotten, with their tags, once you go on.")
            # (before a scan can begin: it passes by a volume that has another disk in its place)
            storage.disks_anew(c, {d["name"] for d in storage.configured(c) if _here(got := _sample(c, d["name"])) * 2 >= len(got)})
            # (and before the copies go on: no alarm goes off for what differs, so what's off-site is compared with the files before it follows them)
            offsite_files.after_a_restore(c)
            db.set_state(c, "move_waiting", None)
            db.set_state(c, TOLD, None)
            if (changes.held(c) or {}).get("by") == "move":
                changes.release(c)
            db.set_state(c, "scan_requested", "1")
            # since when a thing is in the Trash is from the day of the backup, and it may have been out of there since (files._look)
            c.execute("DELETE FROM trash_seen")
            # the first look around finds what differs between the two NASes; that isn't news
            db.set_state(c, "changes_since", None)
            # nor does it know the versions that were kept here before it (versions._not_its_own)
            db.set_state(c, "moved_in_at", datetime.now(timezone.utc).isoformat())
    activity.log("system", "Said the files are here after a restore; scanning again", request)
    return {"ok": True}


