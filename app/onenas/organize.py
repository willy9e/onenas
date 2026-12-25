"""Filing suggestions, approval and undo, and move(): how any file or folder of yours is moved, whoever asks.

A move is written down first (the table "moving"), then done, then recorded with everything that hangs on
it, in one go. A crash or a power cut in the middle leaves the note, and recover() finishes the record or
drops it. To another drive it's a copy, read back and compared, before the original goes; anything that
doesn't add up leaves the original where it was."""
import ctypes
import errno
import hashlib
import logging
import os
import posixpath
import shutil
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any

import psycopg

from . import accounts, config, db

log = logging.getLogger("onenas.organize")


class MoveError(Exception):
    pass


def safe_rel(path):
    """Normalize a relative path and refuse anything that escapes DATA_ROOT."""
    if not path or "\0" in path:
        return None
    p = posixpath.normpath(path.replace("\\", "/").strip().lstrip("/"))
    if p in (".", "") or p.startswith("..") or "/../" in f"/{p}/":
        return None
    return p


def build_target(item, result):
    folder = safe_rel(result.get("suggested_folder"))
    if not folder:
        return None
    # New folders must hang off an existing top-level folder
    top = folder.split("/")[0]
    if not os.path.isdir(os.path.join(config.DATA_ROOT, top)):
        return None
    orig_ext = os.path.splitext(item["name"])[1]
    name = (result.get("suggested_name") or item["name"]).replace("/", "-").replace("\\", "-").strip()
    name = name.strip(". ") or item["name"]
    if orig_ext and not name.lower().endswith(orig_ext.lower()):
        name = os.path.splitext(name)[0] + orig_ext
    return posixpath.join(folder, name)


def leaves_home(src: str, dst: str, by_rule: bool = False) -> bool:
    """Would this take a file out of someone's private folder, or put one into it? Filing never does the first:
    a private file stays private until someone moves it. Only a rule or automation, which name the folder, does the second."""
    a, b = accounts.home_in(src), accounts.home_in(dst)
    return a != b and (a is not None or not by_rule)


def propose(conn, item, result):
    if result["confidence"] < config.SUGGEST_MIN_CONFIDENCE or config.in_library(item["path"]):
        return None
    target = build_target(item, result)
    if not target or target == item["path"] or leaves_home(item["path"], target, bool(result.get("by_rule"))):
        return None
    exists = conn.execute(
        "SELECT 1 FROM suggestions WHERE item_id=%s AND status='pending'", (item["id"],)
    ).fetchone()
    rejected = conn.execute(
        "SELECT 1 FROM suggestions WHERE item_id=%s AND to_path=%s AND status='rejected'",
        (item["id"], target),
    ).fetchone()
    if exists or rejected:
        return None
    row = conn.execute(
        "INSERT INTO suggestions (item_id, from_path, to_path, reason, confidence) "
        "VALUES (%s, %s, %s, %s, %s) RETURNING id",
        (item["id"], item["path"], target, result.get("reason"), result["confidence"]),
    ).fetchone()
    return row["id"]


def _unique(dst_full):
    if not os.path.lexists(dst_full):
        return dst_full
    base, ext = os.path.splitext(dst_full)
    n = 2
    while os.path.lexists(f"{base} ({n}){ext}"):
        n += 1
    return f"{base} ({n}){ext}"


# ---------------------------------------------------------------- on the disk
Sig = tuple[int, int]             # size and date; not the inode, which exFAT makes up anew each time
TMP = ".onenas-moving-"          # a copy that isn't finished; the scanner and the Trash pass over .onenas- names
CHUNK = 4 * 1024 * 1024


def _sig(st: os.stat_result) -> Sig:
    return st.st_size, st.st_mtime_ns


def _rename(src: str, dst: str) -> None:
    """Rename, but never over something that's there (os.rename does, without a word)."""
    if sys.platform == "linux":
        libc = ctypes.CDLL(None, use_errno=True)
        if hasattr(libc, "renameat2"):
            if libc.renameat2(-100, os.fsencode(src), -100, os.fsencode(dst), 1) == 0:      # AT_FDCWD, RENAME_NOREPLACE
                return
            e = ctypes.get_errno()
            if e not in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP):       # those: this filesystem can't promise it
                raise OSError(e, os.strerror(e), src, None, dst)
    if os.path.lexists(dst):
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), src, None, dst)
    os.rename(src, dst)


def _digest(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


def _keep_details(src: str, dst: str) -> None:
    """Owner, dates and permissions, as far as the other drive keeps them (exFAT has no owners)."""
    st = os.stat(src)
    try:
        os.chown(dst, st.st_uid, st.st_gid)
    except OSError:
        pass
    try:
        shutil.copystat(src, dst)
    except OSError:
        os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))


def _copy_file(src: str, dst: str) -> Sig:
    """Copy, flush to the disk, read it back and compare. Returns what the original looked like."""
    h = hashlib.sha256()
    # no one else on the NAS can read the copy while it's made; it gets the original's permissions at the end
    with open(src, "rb") as a, open(os.open(dst, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as b:
        before = _sig(os.fstat(a.fileno()))
        while chunk := a.read(CHUNK):
            h.update(chunk)
            b.write(chunk)
        b.flush()
        os.fsync(b.fileno())
        if sys.platform == "linux":                       # so it's read back from the disk, not from memory
            os.posix_fadvise(b.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
    if _digest(dst) != h.hexdigest():
        raise MoveError("the copy on the other drive didn't match, so the original was left where it is")
    _keep_details(src, dst)
    if _sig(os.stat(src)) != before:
        raise MoveError("the file changed while it was being copied, so it was left where it is")
    return before


def _inside(top: str) -> dict[str, Sig | None]:
    """Everything in a folder by its path in there; None for a folder."""
    out: dict[str, Sig | None] = {}

    def fail(e: OSError) -> None:
        raise e                                           # a folder that can't be read can't be called copied
    for d, dirs, files in os.walk(top, onerror=fail):
        for n in dirs + files:
            full = os.path.join(d, n)
            folder = os.path.isdir(full) and not os.path.islink(full)
            out[os.path.relpath(full, top)] = None if folder else _sig(os.lstat(full))
    return out


def _copy_folder(src: str, dst: str) -> dict[str, Sig | None]:
    os.mkdir(dst, 0o700)
    had = _inside(src)
    for rel, sig in had.items():                          # os.walk gives a folder before what's in it
        a, b = os.path.join(src, rel), os.path.join(dst, rel)
        if sig is None:
            os.mkdir(b, 0o700)
        elif os.path.islink(a):
            os.symlink(os.readlink(a), b)
        elif os.path.isfile(a):
            _copy_file(a, b)
        else:
            raise MoveError(f"{rel} isn't a file or a folder, so it can't go to another drive")
    if _inside(src) != had:
        raise MoveError("the folder changed while it was being copied, so it was left where it is")
    for rel in [r for r, sig in reversed(had.items()) if sig is None] + ["."]:
        _keep_details(os.path.join(src, rel), os.path.join(dst, rel))
    return had


def _remove_copied(top: str, had: dict[str, Sig | None]) -> None:
    """Remove a folder that has been copied and compared; what changed since then stays."""
    gone = 0
    for rel, sig in had.items():
        full = os.path.join(top, rel)
        try:
            if sig is not None and _sig(os.lstat(full)) == sig:
                os.unlink(full)
                gone += 1
        except OSError:
            if not gone:
                raise
    for rel in [r for r, sig in reversed(had.items()) if sig is None] + ["."]:
        try:
            os.rmdir(os.path.normpath(os.path.join(top, rel)))
        except OSError:
            pass
    if os.path.lexists(top):
        log.warning("moved %s, but something in it changed or couldn't be removed and is still there", top)


def _discard(path: str) -> None:
    """A copy of ours that isn't needed."""
    try:
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path)
        elif os.path.lexists(path):
            os.unlink(path)
    except OSError as e:
        log.warning("couldn't remove the unfinished copy %s: %s", path, e)


def _sync_dir(path: str) -> None:
    try:
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


def _transfer(src: str, dst: str, tmp: str) -> None:
    """src becomes dst. If this raises, src is still there, whole, and nothing of ours is left at dst."""
    try:
        return _rename(src, dst)
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
    _discard(tmp)                                         # the name is this move's own
    had: dict[str, Sig | None] = {}
    folder, link, sig = False, os.path.islink(src), _sig(os.lstat(src))
    try:
        if link:
            os.symlink(os.readlink(src), tmp)
        elif os.path.isdir(src):
            folder, had = True, _copy_folder(src, tmp)
        else:
            sig = _copy_file(src, tmp)
        _rename(tmp, dst)
    except BaseException:
        _discard(tmp)
        raise
    _sync_dir(os.path.dirname(dst))
    try:
        if folder:
            _remove_copied(src, had)
        elif _sig(os.lstat(src)) != sig:
            raise MoveError("the file changed while it was being copied, so it was left where it is")
        else:
            os.unlink(src)
    except (OSError, MoveError):
        _discard(dst)
        raise


# ---------------------------------------------------------------- written down before, recorded after
LOCK = 770232                    # with the note's id: held for as long as the move runs, gone if the process is


def _like(folder: str) -> str:
    return folder.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%"


def _item_at(conn, item_id: int | None, path: str) -> None:
    """The file's row follows it. A scan may have met the file at its new place already: that row goes, the
    one with your tags stays."""
    if item_id is None:
        return
    conn.execute("DELETE FROM items WHERE path = %s AND id <> %s AND EXISTS (SELECT 1 FROM items WHERE id = %s)", (path, item_id, item_id))
    conn.execute("UPDATE items SET path = %s, name = %s, seen_at = now(), updated_at = now() WHERE id = %s", (path, os.path.basename(path), item_id))


def _add_move(conn, m: dict[str, Any]) -> None:
    conn.execute("INSERT INTO moves (suggestion_id, item_id, from_path, to_path, batch) VALUES (%s, %s, %s, %s, %s)",
                 (m["suggestion_id"], m["item_id"], m["from_path"], m["to_path"], m["batch"]))


def _did_file(conn, m: dict[str, Any]) -> None:
    _item_at(conn, m["item_id"], m["to_path"])
    if m["suggestion_id"] is not None:
        conn.execute("UPDATE suggestions SET status='approved', to_path=%s, decided_at=now() WHERE id=%s", (m["to_path"], m["suggestion_id"]))
    _add_move(conn, m)


def _did_undo(conn, m: dict[str, Any]) -> None:
    it = conn.execute("SELECT id FROM items WHERE path = %s", (m["from_path"],)).fetchone()
    _item_at(conn, it and it["id"], m["to_path"])
    conn.execute("UPDATE moves SET undone_at = now() WHERE id = %s", (m["ref"],))


def _did_trash(conn, m: dict[str, Any]) -> None:
    _add_move(conn, m)
    conn.execute("DELETE FROM items WHERE id = %s", (m["item_id"],))      # the scanner passes over the Trash


def move_rows(conn, old: str, new: str) -> None:
    """A folder's files move in the index too, keeping their ids (and everything linked)."""
    conn.execute("UPDATE items SET path = %s::text || substr(path, %s), updated_at = now() WHERE path LIKE %s", (new, len(old) + 1, _like(old)))


def _did_folder(conn, m: dict[str, Any]) -> None:
    old, new = m["from_path"], m["to_path"]            # a scan may have met the files at the new place already
    conn.execute("DELETE FROM items d WHERE d.path LIKE %s AND EXISTS (SELECT 1 FROM items i WHERE i.path = %s::text || substr(d.path, %s))",
                 (_like(new), old, len(new) + 1))
    move_rows(conn, old, new)


def _did_folder_trash(conn, m: dict[str, Any]) -> None:
    _add_move(conn, m)
    conn.execute("DELETE FROM items WHERE path LIKE %s", (_like(m["from_path"]),))


def _did_unconvert(conn, m: dict[str, Any]) -> None:
    """The original of a searchable PDF is back (intake.restore)."""
    c = conn.execute("SELECT item_id FROM conversions WHERE id = %s", (m["ref"],)).fetchone()
    if not c:
        return
    st = os.stat(os.path.join(config.DATA_ROOT, m["to_path"]))
    _item_at(conn, c["item_id"], m["to_path"])
    conn.execute("UPDATE items SET ext=%s, size=%s, mtime=%s, hash=NULL, status='new', ocr_state='skipped' WHERE id=%s",
                 (os.path.splitext(m["to_path"])[1].lower() or None, st.st_size, datetime.fromtimestamp(st.st_mtime, timezone.utc), c["item_id"]))
    conn.execute("UPDATE conversions SET restored_at=now() WHERE id=%s", (m["ref"],))


DID: dict[str, Callable[[Any, dict[str, Any]], None]] = {
    "file": _did_file, "undo": _did_undo, "trash": _did_trash, "folder": _did_folder, "folder_trash": _did_folder_trash,
    "restored": _add_move, "unconvert": _did_unconvert, "aside": lambda conn, m: None}


def _begin(conn, what: str, src: str, dst: str, **more: Any) -> dict[str, Any]:
    with conn.transaction():
        conn.execute("SET LOCAL synchronous_commit = on")                # on the disk before the file moves
        m = conn.execute("""INSERT INTO moving (what, from_path, to_path, item_id, suggestion_id, ref, batch, target)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING *""",
                         (what, src, dst, *(more.get(k) for k in ("item_id", "suggestion_id", "ref", "batch", "target")))).fetchone()
        conn.execute("SELECT pg_advisory_lock(%s, %s)", (LOCK, m["id"]))
    return dict(m)


def _forget(conn, m: dict[str, Any]) -> None:
    try:
        conn.execute("DELETE FROM moving WHERE id = %s", (m["id"],))
    except psycopg.Error as e:
        log.warning("couldn't clear the note of a move that didn't happen: %s", e)      # recover() will


def _release(conn, m: dict[str, Any]) -> None:
    try:
        conn.execute("SELECT pg_advisory_unlock(%s, %s)", (LOCK, m["id"]))
    except psycopg.Error:
        pass                                              # the connection is gone, and the lock with it


def _record(conn, m: dict[str, Any]) -> None:
    with conn.transaction():
        noted = conn.execute("DELETE FROM moving WHERE id = %s RETURNING id", (m["id"],)).fetchone()
        if not noted and conn.execute("SELECT 1 FROM moves WHERE from_path = %s AND to_path = %s AND moved_at >= %s",
                                      (m["from_path"], m["to_path"], m["started_at"])).fetchone():
            return                                        # the database went away meanwhile, and recover() was first
        DID[m["what"]](conn, m)


def _record_surely(conn, m: dict[str, Any]) -> None:
    """The file has moved, so the record has to follow: a database that's just restarting gets a moment."""
    for wait in (1, 3, 10):
        try:
            return _record(conn, m)
        except psycopg.OperationalError as e:
            log.warning("couldn't record a move yet: %s", e)
            time.sleep(wait)
        try:
            with db.connect() as c:
                return _record(c, m)
        except psycopg.OperationalError:
            pass
    _record(conn, m)                                      # still no: the note stays, for recover()


def _tmp(m: dict[str, Any], dst: str) -> str:
    return os.path.join(os.path.dirname(dst), f"{TMP}{m['id']}")


def _go(conn, m: dict[str, Any], wanted: str, unique: bool = True) -> None:
    """The move itself. Another file may take the name at the last moment: then the next one that's free."""
    root = config.DATA_ROOT
    for _ in range(20):
        dst = os.path.join(root, m["to_path"])
        try:
            return _transfer(os.path.join(root, m["from_path"]), dst, _tmp(m, dst))
        except FileExistsError:
            if not unique:
                raise MoveError("there's already something with that name there") from None
            m["to_path"] = os.path.relpath(_unique(wanted), root)
            conn.execute("UPDATE moving SET to_path = %s WHERE id = %s", (m["to_path"], m["id"]))
    raise MoveError("couldn't find a free name there")


def _start(conn, what: str, src_rel: str, dst_rel: str, unique: bool, **more: Any) -> tuple[dict[str, Any], str]:
    root = config.DATA_ROOT
    if not os.path.lexists(os.path.join(root, src_rel)):
        raise MoveError(f"source no longer exists: {src_rel}")
    wanted = os.path.join(root, dst_rel)
    os.makedirs(os.path.dirname(wanted), exist_ok=True)
    return _begin(conn, what, src_rel, os.path.relpath(_unique(wanted), root) if unique else dst_rel, **more), wanted


def move(conn, src_rel: str, dst_rel: str, what: str = "file", *, unique: bool = True, item_id: int | None = None,
         suggestion_id: int | None = None, ref: int | None = None, batch: str | None = None) -> str:
    """Move a file or a folder (paths inside the main folder) and record it as `what` (DID). A name that's
    taken gets (2), or with unique=False it's refused. Returns where it is now."""
    if what in ("file", "undo", "trash", "aside", "unconvert") and not os.path.isfile(os.path.join(config.DATA_ROOT, src_rel)):
        raise MoveError(f"source no longer exists: {src_rel}")
    m, wanted = _start(conn, what, src_rel, dst_rel, unique, item_id=item_id, suggestion_id=suggestion_id, ref=ref, batch=batch)
    try:
        try:
            _go(conn, m, wanted, unique)
        except BaseException:
            _forget(conn, m)
            raise
        _record_surely(conn, m)
    finally:
        _release(conn, m)
    return m["to_path"]


@contextmanager
def set_aside(conn, src_rel: str, dst_rel: str, target_rel: str) -> Iterator[str]:
    """Put an original out of the way while its replacement goes to target_rel. If that doesn't happen,
    here or in a crash, the original goes back."""
    m, wanted = _start(conn, "original", src_rel, dst_rel, True, target=target_rel)
    try:
        try:
            _go(conn, m, wanted)
        except BaseException:
            _forget(conn, m)
            raise
        try:
            yield m["to_path"]
        except BaseException:
            _put_back(conn, m)
            raise
        _forget(conn, m)
    finally:
        _release(conn, m)


def _put_back(conn, m: dict[str, Any]) -> None:
    src = os.path.join(config.DATA_ROOT, m["from_path"])
    _transfer(os.path.join(config.DATA_ROOT, m["to_path"]), src, _tmp(m, src))
    _forget(conn, m)


# ---------------------------------------------------------------- after a crash
def _folder_part(conn, m: dict[str, Any]) -> None:
    """A folder that was copied whole, and only partly removed: the rows of the files that are gone follow the copy."""
    old, new, root = m["from_path"], m["to_path"], config.DATA_ROOT
    for r in conn.execute("SELECT id, path FROM items WHERE path LIKE %s", (_like(old),)).fetchall():
        to = new + r["path"][len(old):]
        if not os.path.lexists(os.path.join(root, r["path"])) and os.path.lexists(os.path.join(root, to)):
            _item_at(conn, r["id"], to)


def _settle(conn, m: dict[str, Any]) -> str:
    """One move that was cut short. Only what's plain from the disk is acted on; no file of yours is removed."""
    root = config.DATA_ROOT
    src, dst = os.path.join(root, m["from_path"]), os.path.join(root, m["to_path"])
    here, there = os.path.lexists(src), os.path.lexists(dst)
    names = f"{m['from_path']} to {m['to_path']}"
    _discard(_tmp(m, dst))
    if m["what"] == "original":
        _discard(_tmp(m, src))
        made = os.path.join(root, m["target"])
        if there and not here and not os.path.lexists(made):
            _put_back(conn, m)
            return f"Put {m['from_path']} back: making it searchable was cut short"
        # The searchable one is in place, and only that wasn't noted. When it has the original's name, what's
        # there may still be the original (copied to another drive, not yet removed)
        if there and os.path.isfile(made) and (not here or (made == src and _digest(src) != _digest(dst))):
            with conn.transaction():
                conn.execute("INSERT INTO conversions (item_id, path, original) VALUES ((SELECT id FROM items WHERE path = %s), %s, %s)",
                             (m["target"], m["target"], m["to_path"]))
                conn.execute("DELETE FROM moving WHERE id = %s", (m["id"],))
            return f"Recorded that {m['target']} was made searchable; its original is {m['to_path']}"
        _forget(conn, m)
        if here and not there:
            return ""
        return f"Making {m['from_path']} searchable was cut short. " + ("Both it and its original were left alone" if here else "It's missing")
    if there and not here:
        _record(conn, m)
        return f"Recorded a move that was cut short: {names}"
    if here and there and m["what"] == "folder":
        _folder_part(conn, m)
    _forget(conn, m)
    if here and there:
        return f"A move was cut short: {names}. Both are there, and were left alone"
    return "" if here else f"A move was cut short: {names}. Neither is there"


def recover(conn) -> int:
    """Settle the moves a crash or a power cut left unfinished. Not those still running, here or in the other
    container (they hold their lock), nor those with a drive that isn't there now: they wait for it."""
    from . import activity, storage
    rows = conn.execute("SELECT * FROM moving ORDER BY id").fetchall()
    if not rows or db.get_state(conn, "move_waiting") == "1":            # just restored: your files may not be here yet
        return 0
    away, n = set(storage.offline(conn)), 0
    for m in rows:
        if away & {str(m[k] or "").split("/")[0] for k in ("from_path", "to_path", "target")}:
            continue
        if not conn.execute("SELECT pg_try_advisory_lock(%s, %s) AS got", (LOCK, m["id"])).fetchone()["got"]:
            continue
        try:
            now = conn.execute("SELECT * FROM moving WHERE id = %s", (m["id"],)).fetchone()
            if now:                                       # else it finished while we looked
                n += 1
                if said := _settle(conn, dict(now)):
                    log.warning("%s", said)
                    activity.log("move", said, conn=conn, who="")
        except (OSError, MoveError, psycopg.Error) as e:
            log.warning("couldn't settle an unfinished move (%s to %s): %s", m["from_path"], m["to_path"], e)
        finally:
            _release(conn, m)
    return n


# ---------------------------------------------------------------- suggestions, undo, Trash
def approve(conn, suggestion_id, to_path=None):
    s = conn.execute(
        "SELECT s.*, i.path AS current_path FROM suggestions s JOIN items i ON i.id = s.item_id "
        "WHERE s.id=%s", (suggestion_id,)
    ).fetchone()
    if not s or s["status"] != "pending":
        raise MoveError("suggestion not pending")
    target = safe_rel(to_path) if to_path else s["to_path"]
    if not target:
        raise MoveError("invalid target path")
    if config.in_library(s["from_path"]) or config.in_library(target):
        raise MoveError("that's part of an app library (like a Lightroom catalog); moving it would break the app")
    if s["current_path"] != s["from_path"]:
        raise MoveError("file has moved since this suggestion was made")
    try:
        return move(conn, s["from_path"], target, item_id=s["item_id"], suggestion_id=suggestion_id)
    except (MoveError, OSError) as e:
        conn.execute("UPDATE suggestions SET status='failed', error=%s, decided_at=now() WHERE id=%s",
                     (str(e)[:500], suggestion_id))
        raise


def reject(conn, suggestion_id):
    conn.execute(
        "UPDATE suggestions SET status='rejected', decided_at=now() WHERE id=%s AND status='pending'",
        (suggestion_id,),
    )


def undo(conn, move_id):
    m = conn.execute("SELECT * FROM moves WHERE id=%s", (move_id,)).fetchone()
    if not m or m["undone_at"]:
        raise MoveError("move not found or already undone")
    if os.path.exists(os.path.join(config.DATA_ROOT, m["from_path"])):
        raise MoveError("something already exists at the original location")
    return move(conn, m["to_path"], m["from_path"], "undo", ref=move_id, unique=False)


def reopen(conn, suggestion_id):
    """Undo a decision from Review and put the suggestion back in the queue.
    Approved: the file moves back where it was (unless History already did that).
    Rejected or failed: it just waits in Review again. Returns what happened."""
    s = conn.execute("SELECT * FROM suggestions WHERE id=%s", (suggestion_id,)).fetchone()
    if not s or s["status"] == "pending":
        raise MoveError("nothing to undo: this suggestion is already waiting in Review")
    if conn.execute("SELECT 1 FROM suggestions WHERE item_id=%s AND status='pending' AND id<>%s",
                    (s["item_id"], suggestion_id)).fetchone():
        raise MoveError("this file already has another suggestion waiting in Review")
    from_path, what = s["from_path"], "back in Review"
    if s["status"] == "approved":
        m = conn.execute("SELECT * FROM moves WHERE suggestion_id=%s ORDER BY id DESC LIMIT 1",
                         (suggestion_id,)).fetchone()
        if m and not m["undone_at"]:
            from_path = undo(conn, m["id"])
            what = "moved back and back in Review"
        elif not conn.execute("SELECT 1 FROM items WHERE id=%s AND path=%s", (s["item_id"], s["from_path"])).fetchone():
            raise MoveError("the file isn't where it was before this move any more")
    conn.execute("UPDATE suggestions SET status='pending', decided_at=NULL, error=NULL, from_path=%s WHERE id=%s",
                 (from_path, suggestion_id))
    return what


QUARANTINE = "_to_delete"


def quarantine(conn, item_id):
    """Move a file into the Trash, _to_delete/<original path>. Undoable until the Trash empties (files.empty_old)."""
    it = conn.execute("SELECT id, path FROM items WHERE id=%s", (item_id,)).fetchone()
    if not it:
        raise MoveError("no such file")
    return move(conn, it["path"], posixpath.join(QUARANTINE, it["path"]), "trash", item_id=it["id"])
