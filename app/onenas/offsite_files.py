"""Your files off-site: the folders you choose, copied every night to the same place as OneNAS's
off-site backups (Settings → Backups → Off-site copy), encrypted with the same passphrase. Names
are encrypted too, so the storage company sees neither what's in your files nor what they're called.

There it keeps the current copy (files/current/<folder>) and, for FILES_OFFSITE_DAYS days, each
night's earlier versions and deleted files (files/versions/<date>/<folder>): a file you changed or
deleted by mistake, or one ransomware encrypted, can be got back as it was. After each copy a few
files are read back and compared with the ones here (the restore test). The copy of a folder that
isn't on the NAS right now (renamed, or on a drive that's unplugged) stays there as it is, and that
of a drive that was taken off the list is never cleared out: see _how().

"Put back" copies a folder from there into _restored/<date>/ on the NAS; nothing of yours is
overwritten. By hand, on any computer with rclone, see README.md → Off-site backup.
"""
import hashlib
import json
import logging
import os
import random
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Body, HTTPException, Request

from . import accounts, activity, config, db, offsite

log = logging.getLogger("onenas.offsite_files")
router = APIRouter()
_lock = threading.Lock()
_put_lock = threading.Lock()                # around what's written down of folders being put back
_at_it: set[str] = set()                    # where this process is putting folders back to
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CHECK_FILES = 3
CHECK_MAX = 20 * 1024 * 1024


def _real(f: str) -> str:
    return os.path.realpath(os.path.join(config.DATA_ROOT, f))


def _place(f: str) -> str | None:
    """Where in the main folder a chosen folder really is, which for a link isn't what it's called. None: no such folder
    is there, or the link leads out of the main folder."""
    root, full = os.path.realpath(config.DATA_ROOT), _real(f)
    return os.path.relpath(full, root) if full.startswith(root + os.sep) and os.path.isdir(full) else None


def _name(f: str) -> str:
    """What a chosen folder's copy is called there: as it's chosen, also when that's a link (and "./Docs" is Docs)."""
    return os.path.relpath(os.path.join(config.DATA_ROOT, f), config.DATA_ROOT)


def _linked(f: str) -> list[str]:
    """The chosen folders that are in this one by a link, as patterns for rclone. Their own copies go to the same place there,
    and as rclone skips links, this folder's would clear them out."""
    top = _name(f) + os.sep
    inside = [n[len(top):] for n in map(_name, config.FILES_OFFSITE) if n.startswith(top) and _real(n) != os.path.join(_real(f), n[len(top):])]
    return ["/" + re.sub(r"([\\*?\[\]{}])", r"\\\1", n) + "/**" for n in inside]


def folders() -> list[str]:
    """The chosen folders that are there. One on an added drive that isn't connected, or that was just taken off the list, is not,
    whatever is in the folder the drive leaves behind (nothing, a .DS_Store, a file sent to it meanwhile): its copy would be
    cleared out as if every file on it had been deleted. Scans leave the same ones out."""
    there = {f: p for f in config.FILES_OFFSITE if (p := _place(f))}
    if not there:
        return []
    from . import storage
    with db.connect() as c:
        away = {*storage.offline(c), *storage.removed(c)}
    return [f for f, p in there.items() if p.split(os.sep)[0] not in away]


def _none_there() -> str:
    """Why nothing can be copied when folders() has nothing."""
    names = ", ".join(config.FILES_OFFSITE[:3]) + (", …" if len(config.FILES_OFFSITE) > 3 else "")
    return f"None of the folders to copy is on the NAS ({names}). Were they renamed or moved, or is a drive missing?"


def configured() -> bool:
    return offsite.configured() and bool(config.FILES_OFFSITE)


def status(conn):
    try:
        return json.loads(db.get_state(conn, "files_offsite_status") or "null")
    except ValueError:
        return None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _status(conn, **kw):
    kw["at"] = _now()
    with offsite._connection(conn) as c:
        db.set_state(c, "files_offsite_status", json.dumps(kw))


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def restore_check(fs: list[str]) -> dict:
    """Read a few files back from there and compare them with the ones here. Not a link: rclone doesn't follow those."""
    root = config.DATA_ROOT
    pool = []
    for f in fs:
        for dirpath, dirs, names in os.walk(os.path.join(root, f)):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            pool += [os.path.join(dirpath, n) for n in names if not n.startswith(".")]
            if len(pool) > 5000:
                break
    pool = [p for p in pool if os.path.isfile(p) and not os.path.islink(p) and 0 < os.path.getsize(p) <= CHECK_MAX]
    picked = random.sample(pool, min(CHECK_FILES, len(pool)))
    bad = []
    for p in picked:
        rel = os.path.relpath(p, root)
        got = offsite._rclone(["hashsum", "sha256", "--download", f"files:current/{rel}"], timeout=1800).split()
        if not got or got[0] != _sha(p):
            bad.append(rel)
    return {"ok": not bad, "checked": len(picked), "bad": bad}


def _held(conn) -> str | None:
    """On hold (lots of files changed at once, or see changes.waits): the good copies there stay as they are. Says so
    on the page, and gives back what it said; None when a copy may go."""
    from . import changes
    with offsite._connection(conn) as c:
        h = changes.held(c)
    if not h:
        return None
    said = changes.waits(h)
    _status(conn, state="held", message=said, folders=folders())
    return said


def _how(conn, f: str, place: str) -> str:
    """What rclone is to do: "sync", so that the copy is as the folder is now, without what's gone from it. Not where a volume was that's
    off the list now (storage.former): all of the volume's would go for the little that's in a folder of its name, and it may have
    broken, with its files nowhere else any more. That little is added to them."""
    from . import storage
    with offsite._connection(conn) as c:
        former = storage.former(c)
    return "copy" if any(p.split(os.sep)[0] in former for p in (_name(f), place)) else "sync"


def _copied(conn, f: str, today: str) -> bool | None:
    """Copy one folder there. False when it isn't on the NAS (any more), None when a hold came: its copy stays as it is.
    Something that can't be read is tried again, three times in all. rclone would do that by itself, but not look whether the
    folder is still there, and a stick that was pulled out can read as an empty folder: the next try would clear out its copy.
    The Trash needn't be left out: that's _to_delete at the top, and one of that name inside a chosen folder is yours."""
    tries = 3
    while (place := _place(f)) and f in folders():
        if _held(conn):
            return None
        try:
            offsite._rclone([_how(conn, f, place), os.path.join(config.DATA_ROOT, place), f"files:current/{_name(f)}",
                             "--backup-dir", f"files:versions/{today}/{_name(f)}", "--exclude", ".onenas-*/**",
                             # and the files OneNAS is still writing, an upload under way: half of one is no use there
                             "--exclude", ".onenas-*",
                             *[a for p in _linked(f) for a in ("--exclude", p)], "--retries", "1"], timeout=24 * 3600)
            return True
        except RuntimeError as e:
            tries -= 1
            if not tries:
                raise
            log.info("copying %s off-site: %s", f, e)
    return False


def run(conn, force=False) -> bool | None:
    """Copy the chosen folders there (nightly, or now). True when done, False when it failed. conn: None, so that none is
    kept while it goes (offsite._connection)."""
    if not configured():
        return None
    today = date.today().isoformat()
    with offsite._connection(conn) as c:
        last = db.get_state(c, "files_offsite_day")
        if not force and (last == today or not 1 <= datetime.now().hour <= 6):
            return None
        from . import changes
        if not force:
            changes.watch(c)
        if _held(c):
            return None
    if not _lock.acquire(blocking=False):
        return None
    fs: list[str] = []
    done: list[str] = []
    alert = ""
    try:
        fs = folders()
        t0 = time.time()
        for i, f in enumerate(fs):
            _status(conn, state="running", message=f"Copying {f} ({i + 1} of {len(fs)})", folders=fs)
            from . import tasks
            with tasks.running("offsite", f):
                there = _copied(conn, f, today)
            if there is None:            # a hold came in the hours that the ones before it took: the rest stays here
                return None
            if there:                    # if not, its drive went meanwhile, or while it was copied
                tasks.done("offsite", 1)
                done.append(f)
        if _held(conn):                  # it came during the last one: the old nights stay there
            return None
        if not done:                     # not a copy that went well: nothing of yours went there tonight
            raise RuntimeError(_none_there())
        gone = prune()
        check = restore_check(done)
        with offsite._connection(conn) as c:
            db.set_state(c, "files_offsite_day", today)
        n, chosen = len(done), len(config.FILES_OFFSITE)
        what = f"{n} of {chosen} folders" if n < chosen else f"{n} folder{'s' if n != 1 else ''}"
        msg = f"Copied {what} in {max(1, int(time.time() - t0))} s"
        _status(conn, state="done" if check["ok"] else "failed", message=msg if check["ok"] else
                f"{msg}, but {len(check['bad'])} file(s) read back differently: {', '.join(check['bad'][:3])}",
                folders=done, versions_removed=gone, check=check)
        activity.log("system", f"Copied {n} folder(s) off-site", who="")
        if not check["ok"]:
            alert = "Off-site copy of your files didn't read back the same"
    except Exception as e:
        _status(conn, state="failed", message=str(e)[:300], folders=fs)
        log.warning("off-site file copy failed: %s", e)
        alert = f"Off-site copy of your files failed: {str(e)[:200]}"
    finally:
        _lock.release()
    if alert:            # after the lock: it can take a minute, and Copy now is to start in the meantime
        _alert(conn, alert)
    return not alert


def settle(conn):
    """What a restart cut short is said to be: folders that were being put back, and a copy that still says
    "running" with nobody at it (as offsite.settle does for backups)."""
    with _put_lock:
        lost = [p for p in _put_backs(conn)["going"] if p["to"] not in _at_it]
    for p in lost:
        _ended(conn, p, "it was cut short when OneNAS restarted")
    if (status(conn) or {}).get("state") != "running" or not _lock.acquire(blocking=False):
        return
    try:
        s = status(conn) or {}               # asked again: one that was just ending has said so by now
        if s.get("state") == "running":
            from . import changes
            again = " It goes on at night, or when you press Copy now." if configured() and not changes.held(conn) else ""
            _status(conn, **{**s, "state": "failed", "message": f"The copy was cut short when OneNAS restarted.{again}"})
    finally:
        _lock.release()


def _alert(conn, text):
    try:
        from . import notify
        if notify.enabled() and "backup" in config.NOTIFY_EVENTS and offsite._first(conn, "files_offsite:fail"):
            notify.send("Off-site copy problem", text, "#/settings/backups", "backup", "high")
    except Exception:
        pass


def versions() -> list[str]:
    """The nights kept there (newest first). A storage that can't be asked raises: that isn't one with none."""
    try:
        out = offsite._rclone(["lsf", "files:versions", "--dirs-only"], timeout=600)
    except offsite.NotThere:             # nothing has changed or been deleted since the first copy
        return []
    return sorted((d.strip("/") for d in out.split() if DAY.match(d.strip("/"))), reverse=True)


def prune() -> int:
    """Remove nights older than FILES_OFFSITE_DAYS. Returns how many went."""
    cut = (date.today() - timedelta(days=config.FILES_OFFSITE_DAYS)).isoformat()
    n = 0
    try:
        nights = versions()
    except RuntimeError:                 # what was copied tonight is there: old nights can go another time
        return 0
    for d in nights:
        if d < cut:
            try:
                offsite._rclone(["purge", f"files:versions/{d}"], timeout=3600)
                n += 1
            except RuntimeError as e:        # it won't (a key that isn't allowed to delete), and tonight's copy is there all the same
                log.info("the night of %s stays off-site: %s", d, e)
    return n


# ---------------------------------------------------------------- putting a folder back
# What's written down of it is kept apart from the copy's status: the two go on side by side, and neither
# may write over what the other said.
def _put_backs(conn) -> dict:
    """The folders being put back now ("going"), and how the one that ended last went ("last")."""
    try:
        return json.loads(db.get_state(conn, "files_offsite_put_backs") or "null") or {"going": [], "last": None}
    except ValueError:
        return {"going": [], "last": None}


def _begun(conn, one: dict) -> dict:
    """Write down that a folder is being put back. Gives back the one that's at it when it is already: it was
    pressed twice."""
    with _put_lock:
        put = _put_backs(conn)
        for p in put["going"]:
            if p["to"] in _at_it and (p["folder"], p["night"]) == (one["folder"], one["night"]):
                return p
        db.set_state(conn, "files_offsite_put_backs", json.dumps({**put, "going": [*put["going"], one]}))
        _at_it.add(one["to"])
    return one


def _ended(conn, one: dict, error="") -> None:
    """Write down how it went: on the page until the next one ends, and in History."""
    if error and os.path.isdir(os.path.join(config.DATA_ROOT, one["to"])):        # it looks like the whole folder, and isn't
        error = f"{error.rstrip('. ')}. What had come by then is in {one['to']}: put it back again to get all of it."
    went = {**one, "at": _now(), "ok": not error, **({"error": error} if error else {})}
    with _put_lock:
        going = [p for p in _put_backs(conn)["going"] if p["to"] != one["to"]]
        db.set_state(conn, "files_offsite_put_backs", json.dumps({"going": going, "last": went}))
    activity.log("system", f"Putting back {one['folder']} failed: {error}" if error else f"Put back {one['folder']} into {one['to']}", who="", conn=conn)


def _shown(conn) -> tuple[dict | None, list[dict]]:
    """The status as the apps read it, with how the folder put back last went as "restored", and the ones being put
    back. The iPhone app takes one that failed for the end of the one it asked for when the folder and night are the
    same, so what the last try came to isn't shown while that same one is tried again."""
    from . import changes
    st, put = status(conn) or {}, _put_backs(conn)
    if st.get("state") == "held":                 # as it is now: that hold may have been lifted since, or be another one
        h = changes.held(conn)
        st["message"] = changes.waits(h) if h else "On hold no longer: it goes on at night, or when you press Copy now."
    old = st.pop("restored", None)                # an older OneNAS kept it in the status, whose time was then its own
    last = put["last"] or (old and {**old, "at": st["at"]})
    if last and not any((p["folder"], p["night"]) == (last["folder"], last["night"]) for p in put["going"]):
        st = {**(st if "state" in st else {"at": last["at"]}), "restored": last}
    return (st if "state" in st or "restored" in st else None), put["going"]


# ---------------------------------------------------------------- Settings → Backups
@router.get("/api/offsite/files")
def get_files():
    with db.connect() as c:
        st, putting = _shown(c)
    there = folders()
    return {"configured": configured(), "destination_ready": offsite.configured(), "folders": config.FILES_OFFSITE,
            "missing": [f for f in config.FILES_OFFSITE if f not in there], "days": config.FILES_OFFSITE_DAYS,
            "status": st, "putting_back": putting}


@router.get("/api/offsite/files/versions")
def list_versions():
    if not configured():
        raise HTTPException(400, "Off-site copies of your files aren't set up")
    try:
        return {"nights": versions()}
    except (RuntimeError, offsite.Slow) as e:
        raise HTTPException(400, str(e))


@router.post("/api/offsite/files/run")
def run_now(request: Request):
    if not configured():
        raise HTTPException(400, "Choose folders and set up where off-site copies go first")
    # run() would copy nothing in any of these cases, and by then the answer has said that it's copying
    if not folders():
        raise HTTPException(409, _none_there())
    if _lock.locked():
        raise HTTPException(409, "Your folders are already being copied there. This page shows how it goes.")
    with db.connect() as c:
        if said := _held(c):
            raise HTTPException(409, said)

    threading.Thread(target=lambda: run(None, force=True), daemon=True).start()
    activity.log("system", "Started copying files off-site", request)
    return {"ok": True}


@router.post("/api/offsite/files/restore")
def restore(request: Request, body: dict = Body(...)):
    """Copy a folder back from there into _restored/<when>/<folder>: the current copy, or a night's
    earlier versions and deleted files."""
    if not accounts.is_owner():
        raise HTTPException(403, "Only the owner can do that")
    if not configured():
        raise HTTPException(400, "Off-site copies of your files aren't set up")
    folder = str(body.get("folder") or "").strip().strip("/")
    night = str(body.get("night") or "current")
    if folder not in config.FILES_OFFSITE or (night != "current" and not DAY.match(night)):
        raise HTTPException(400, "Choose one of the folders copied off-site")
    src = f"files:current/{_name(folder)}" if night == "current" else f"files:versions/{night}/{_name(folder)}"
    stamp = datetime.now().strftime("%Y-%m-%d %H%M%S")         # to the second: each try has a place of its own
    dest = os.path.join(config.DATA_ROOT, "_restored", f"{stamp} {night}", folder)
    one = {"folder": folder, "night": night, "to": os.path.relpath(dest, config.DATA_ROOT), "at": _now()}
    with db.connect() as c:
        at_it = _begun(c, one)
    if at_it is not one:
        return {"ok": True, "to": at_it["to"]}

    def go():
        error = ""
        try:
            offsite._rclone(["copy", src, dest], timeout=24 * 3600)
            if not os.path.isdir(dest):            # storage by buckets knows no folders: it has none to miss
                raise offsite.NotThere()
        except offsite.NotThere:
            error = ("there's nothing of it in the off-site copy" if night == "current" else
                     "nothing of it was changed or deleted that night, so there's nothing to put back")
        except Exception as e:
            error = str(e)[:300] or "the copy stopped"
            log.warning("putting back %s failed: %s", folder, error)
        try:
            with db.connect() as c:                # not before: it takes hours, and the pages need the connections
                _ended(c, one, error)
        finally:
            _at_it.discard(one["to"])
    threading.Thread(target=go, daemon=True).start()
    activity.log("system", f"Started putting back {folder} ({night}) from off-site", request)
    return {"ok": True, "to": one["to"]}
