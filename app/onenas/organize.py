"""Filing suggestions, approval (the only place files move) and undo."""
import errno
import logging
import os
import posixpath
import shutil
import stat
import tempfile
import threading
import time
from collections import deque
from contextlib import contextmanager, suppress
from typing import Any, Callable, Iterator

from psycopg import OperationalError

from . import accounts, config, memo

log = logging.getLogger("onenas.organize")


class MoveError(Exception):
    pass


# To see that nothing has a name and to take it is one step, for one at a time: of two files that came at the same moment
# both were told that their name is free, and the second was put over the first. Each lock is for some of the folders, not
# one for all, or a network drive that has stopped answering would hold up whoever puts something anywhere else.
_taking = [threading.Lock() for _ in range(64)]


@contextmanager
def _free(dst):
    """For giving something the name `dst`: FileExistsError when something has it by now."""
    with _taking[hash(os.path.realpath(os.path.dirname(dst))) % len(_taking)]:
        if os.path.lexists(dst):
            raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), dst)
        yield


def _rename(src, dst):
    """Give a file its new place in one step, never over another file. OSError when it has to be copied there and
    then taken away here instead (another drive). MoveError when it couldn't be taken away: OneNAS has no rights to
    it, or may only read the drive it's on. Copying it all the same would leave a whole copy in the new place with
    each try, and the file where it was."""
    try:
        with _free(dst):
            os.rename(src, dst)
    except PermissionError as e:
        raise MoveError(e.strerror or str(e)) from e
    except OSError as e:
        if e.errno == errno.EXDEV and not os.access(os.path.dirname(src), os.W_OK | os.X_OK):
            raise MoveError("it's on a drive or in a folder that OneNAS may only read") from e
        raise


ENDS = "/" + "".join(filter(str.isspace, map(chr, range(0x3001))))        # slashes, and every kind of white space


def safe_rel(path, exact=False):
    """Normalize a relative path and refuse anything that escapes DATA_ROOT. What somebody typed is tidied: no
    white space at its ends (nor before a last slash: "Photos /"), and slashes for Windows's backslashes. `exact`
    is for a path that names something already there: a name can end with a space or hold a backslash, and tidied
    it would be its neighbour's."""
    if not path or "\0" in path:
        return None
    if not exact:
        path = path.replace("\\", "/").strip(ENDS)
    p = posixpath.normpath(path.lstrip("/"))
    if p in (".", "") or (p.startswith("..") and not exact) or "/../" in f"/{p}/":
        return None
    return p


def picked(path, kept=()):
    """safe_rel for a path that says where to look or where something goes, and may have been picked from a list or
    typed: as much of it as is there under that very name is taken to the letter, the rest is tidied. One of `kept`,
    those saved before, is left as it is: a form sends them again with every Save, and by then the folder may be away
    (its drive unplugged)."""
    exact, typed = safe_rel(path, exact=True), safe_rel(path)
    if not exact or exact == typed:
        return typed
    if exact in kept:
        return exact
    there = exact
    while there and not os.path.lexists(os.path.join(config.DATA_ROOT, there)):
        there = posixpath.dirname(there)
    return safe_rel(there + exact[len(there):].replace("\\", "/").rstrip(ENDS), exact=True) if there else typed


NAME_BYTES = 240          # a disk takes 255 bytes for one name; " (2)" and the endings of files being written need room


def cut(text, most):
    """`text` cut to `most` bytes, between two characters. Names are measured in bytes by the disk, and a letter
    outside the Latin alphabet is 2 to 4 of them."""
    raw = text.encode("utf-8", "surrogatepass")
    return text if len(raw) <= most else raw[:max(most, 0)].decode("utf-8", "ignore")


def build_target(item, result):
    folder = picked(result.get("suggested_folder"))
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
    stem, ext = os.path.splitext(name)
    room = NAME_BYTES - len(ext.encode("utf-8", "surrogatepass"))
    if len(stem.encode("utf-8", "surrogatepass")) > room:           # longer than a disk takes: the move would fail for good
        name = (cut(stem, room).rstrip(". ") or stem) + ext
    return posixpath.join(folder, name)


def refused(conn, to, itself=False):
    """Why no file is to be filed at this place, in the words Browse has for it, or "" when one may be. Not in a folder of
    OneNAS's own: the Trash is emptied by its days, and no list ever shows what's among the originals of scans. Nor in
    one of the NAS's, like its recycle bin, which it empties too, nor in an app's library. And not in a locked folder:
    Review can't move anything there. An automation that moves the file `itself` can."""
    from fastapi import HTTPException

    from . import files
    try:
        files._not_ours(to)
        files._not_the_nas(conn, to)
        files._guard(conn, to, locks=not itself)
    except HTTPException as e:
        return str(e.detail)
    return ""


def allowed(conn, was, to, by_rule=False, itself=False):
    """May filing take a file from `was` to `to`? Not to a place that's `refused`, whoever names it. Never out of
    somebody's private folder: a private file stays private until someone moves it. And into one only when a rule or an
    automation of the owner's names that folder (`by_rule`): otherwise the others would lose sight of the file."""
    if refused(conn, to, itself):
        return False
    a, b = accounts.home_in(was), accounts.home_in(to)
    if a == b and posixpath.dirname(to) != config.HOMES_FOLDER or a is None and by_rule:
        return True
    return not accounts.has_homes(conn)         # without accounts, Users is a folder like the others


def propose(conn, item, result):
    """Add a suggestion to Review. Returns its id, or None. In `result`, a rule or an automation of the owner's says that
    the folder is theirs (`by_rule`), and an automation that moves the file itself says so too (`itself`): it goes where it
    was told, also into a locked folder. Never into the Trash or another folder of OneNAS's or the NAS's own (`refused`):
    a file that a rule or an automation put there was emptied with it, or dropped out of every list at the next scan."""
    if result["confidence"] < config.SUGGEST_MIN_CONFIDENCE or config.in_library(item["path"]):
        return None
    target = build_target(item, result)
    if not target or target == item["path"]:
        return None
    exists = conn.execute(
        "SELECT 1 FROM suggestions WHERE item_id=%s AND status='pending'", (item["id"],)
    ).fetchone()
    rejected = conn.execute(
        "SELECT 1 FROM suggestions WHERE item_id=%s AND to_path=%s AND status='rejected'",
        (item["id"], target),
    ).fetchone()
    if exists or rejected or not allowed(conn, item["path"], target, result.get("by_rule"), result.get("itself")):
        return None
    row = conn.execute(
        "INSERT INTO suggestions (item_id, from_path, to_path, reason, confidence) "
        "VALUES (%s, %s, %s, %s, %s) RETURNING id",
        (item["id"], item["path"], target, result.get("reason"), result["confidence"]),
    ).fetchone()
    return row["id"]


def ending(path):
    """The ending the index keeps for a file of this name, as a scan works it out: ".pdf", or None."""
    return os.path.splitext(os.path.basename(path))[1].lower() or None


# For an UPDATE of items that gives a file another name: its ending goes with the name, since what kind of file
# it is comes from that, and one that got another ending is read again. Takes the ending twice.
NEW_ENDING = "ext = %s, status = CASE WHEN ext IS DISTINCT FROM %s THEN 'new' ELSE status END"


def _unique(dst_full, folder=False, taken=()):
    """This path, or with (2), (3)… when it's taken: on the disk, be it by a link whose file is away, or by what's
    in `taken`. A file gets the number before its ending; a folder has no ending, so `folder` puts it at the end:
    "v1.2 (2)", not "v1 (2).2"."""
    base, ext = (dst_full, "") if folder else os.path.splitext(dst_full)
    path, n = dst_full, 2
    while path in taken or os.path.lexists(path):
        path, n = f"{base} ({n}){ext}", n + 1
    return path


def _give(part, dst):
    """Give what OneNAS has just written its own name, never one that something else has: FileExistsError."""
    with _free(dst):
        try:
            os.link(part, dst, follow_symlinks=False)       # the disk's own word for it: another program may have taken it
        except OSError as e:
            # anything but "that name is taken": a folder, or a drive where a file can't have a second name
            if isinstance(e, FileExistsError) or os.path.lexists(dst):
                raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), dst) from None
            os.rename(part, dst)


def place(tmp, want):
    """A file that has just been written under a hidden name, in the folder it's for, gets the name it's to have, or
    that name with (2), (3)… when it's taken: never over another file, nor over one that came a moment ago. Where it
    is now. (What means to replace a file does so with os.replace.)"""
    while True:
        dst = _unique(want)
        try:
            _give(tmp, dst)
        except OSError:
            if os.path.lexists(dst):            # something took that name since _unique looked: the next one, then
                continue
            raise
        with suppress(OSError):
            os.unlink(tmp)              # the name it was written under, unless that has become the new one
        return dst


def match_owner(path, ref):
    """New files get the owner and permissions of `ref` (the folder or the file they replace),
    so you can still edit and delete them over SMB."""
    try:
        st = os.stat(ref)
    except OSError:
        return
    try:
        os.chown(path, st.st_uid, st.st_gid)
    except OSError:
        pass                    # not running as root (PUID is set): the owner stays, the permissions still go on
    try:
        mode = st.st_mode & 0o777
        if os.path.isdir(ref):
            mode &= 0o666
        os.chmod(path, mode or 0o644)
    except OSError:
        pass


def make_dirs(full, exist_ok=True):
    """Make a folder, and those above it that aren't there. Each gets the owner and the permissions of the one it's in:
    left as OneNAS's own user's, which is root's on most, nobody could put anything into it, rename it or delete it over
    SMB. One that was there stays whose it is. (Those in the Trash stay OneNAS's: things are put back or deleted here.)"""
    if exist_ok and os.path.isdir(full):
        return
    above = os.path.dirname(full)
    if not os.path.isdir(above):
        make_dirs(above)
    try:
        os.mkdir(full)
    except OSError:
        if exist_ok and os.path.isdir(full):    # somebody else has made it meanwhile
            return
        raise
    if _trashed(os.path.relpath(full, config.DATA_ROOT) + "/"):
        return
    _as_above(full, above)


def _as_above(full, above):
    """A folder that has just been made gets the owner and the permissions of the one it's in."""
    with suppress(OSError):
        st = os.stat(above)
        with suppress(OSError):                 # not running as root
            os.chown(full, st.st_uid, st.st_gid)
        # Only when it has others: where a share goes by a list of who may what, which a new folder takes over from the
        # one it's in, setting them could end that. (None at all is what such a list looks like from here.)
        if (rights := stat.S_IMODE(st.st_mode)) and rights != stat.S_IMODE(os.stat(full).st_mode):
            os.chmod(full, rights)


def _listed(top):
    """Each folder in `top`, and `top` itself first, with what's in it. A link isn't followed, and a folder that can't be
    read is passed by."""
    todo = [top]
    while todo:
        folder = todo.pop()
        try:
            with os.scandir(folder) as found:
                entries = list(found)
        except OSError:
            continue
        yield folder, entries
        todo += [e.path for e in entries if e.is_dir(follow_symlinks=False)]


def inside(top):
    """What's in a folder, however deep, before another program (rclone) brings things there: `hand_over` is told by it
    what that program has made. Each file and folder is known by where it is and the disk's own number for it, which a file
    written anew under its old name no longer has. (Kept as one number each: the names of a drive's half a million files
    would be a hundred megabytes.)"""
    return {hash((e.path, e.inode())) for _, entries in _listed(top) for e in entries}


def _made_since(entry, since):
    """Whether a file or a folder was made after that moment. A disk tells when something was last written, renamed or given
    to somebody, and of a folder that's also when anything came into it or went: one with something older in it isn't new."""
    if entry.stat(follow_symlinks=False).st_ctime < since:
        return False
    if not entry.is_dir(follow_symlinks=False):
        return True
    with os.scandir(entry.path) as found:
        return all(e.stat(follow_symlinks=False).st_ctime >= since for e in found)


def hand_over(top, was=frozenset(), since=0.0):
    """What another program has made in a folder since `was` was taken there (see `inside`) gets the owner and the
    permissions of the folder it lies in, as make_dirs and match_owner give them to what OneNAS writes itself. rclone
    leaves it as the user's that OneNAS runs as, root on most: nobody could change it, rename it or delete it over SMB.
    What was there before stays whose it is, and so does what somebody else has put there meanwhile. (And what's in the
    Trash stays OneNAS's, as in make_dirs.) When a restart cut that program short, what was there before isn't known any
    more: then it goes by the moment it had begun, `since`."""
    if _trashed(os.path.relpath(top, config.DATA_ROOT) + "/"):
        return
    me = os.geteuid()
    for folder, entries in _listed(top):            # a folder before what's in it, which is given what the folder has by then
        for e in entries:
            try:
                if hash((e.path, e.inode())) in was or e.is_symlink() or e.stat(follow_symlinks=False).st_uid != me:
                    continue
                if since and not _made_since(e, since):
                    continue
                if e.is_dir(follow_symlinks=False):
                    _as_above(e.path, folder)
                else:
                    match_owner(e.path, folder)
            except OSError:                         # gone again by now
                continue


def _same_file(a_rel, b_rel):
    """Do two paths lead to one and the same file? Also when they're spelled differently and the disk
    takes them for the same (capitals, on a Mac's or a Windows drive; a second name for the file)."""
    if a_rel == b_rel:
        return True
    try:
        return os.path.samefile(os.path.join(config.DATA_ROOT, a_rel), os.path.join(config.DATA_ROOT, b_rel))
    except (OSError, ValueError):       # one of them isn't there
        return False


def _move(src_rel, dst_rel):
    root = config.DATA_ROOT
    src = os.path.join(root, src_rel)
    dst = _unique(os.path.join(root, dst_rel))
    if not os.path.isfile(src):
        raise MoveError(f"source no longer exists: {src_rel}")
    make_dirs(os.path.dirname(dst))
    try:
        _rename(src, dst)
    except OSError:                         # another drive, or a no that _carry gets too, and says
        if os.path.lexists(dst):            # or something took that name since _unique looked: the next one, then
            return _move(src_rel, dst_rel)
        _carry(src, dst)
    return os.path.relpath(dst, root)


# What a disk answers when something can't be moved in one step: the new place is on another drive, or this one can't
# do it at all. After any other no (it's full, it doesn't take that name, no rights) a copy wouldn't get further.
COPY_INSTEAD = (errno.EXDEV, errno.ENOSYS, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EINVAL)
# What a disk answers when it doesn't let a file go: it can only be read, it isn't ours to delete from, or the
# file is in use. After any other error (a network drive that stopped answering) it may be gone all the same.
REFUSED = (errno.EROFS, errno.EACCES, errno.EPERM, errno.EBUSY, errno.ETXTBSY)
# What a disk answers when it doesn't take the rights a file has somewhere else.
NO_RIGHTS = (errno.EPERM, errno.EACCES, errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS)


def _carry(src, dst):
    """Move a file or a folder, also to another drive, where it has to be copied. The copy is made under a
    hidden name beside its new place (one beginning .onenas-, which scans skip) and gets its own name in one
    step, when all of it is there: one that stops half way (the drive full or unplugged, a read error)
    leaves nothing that looks like the file, or like the folder with a part of its files. The original goes
    only after that. If it can't go, the copy goes instead: a move that fails leaves everything as it was,
    and not one copy more with every try."""
    try:
        with _free(dst):
            os.rename(src, dst)
        return
    except OSError as e:
        if e.errno not in COPY_INSTEAD:
            raise
    folder = os.path.isdir(src) and not os.path.islink(src)
    if folder and (os.path.realpath(dst) + os.sep).startswith(os.path.realpath(src) + os.sep):
        raise OSError("can't move a folder into itself")
    if not all(os.access(d, os.W_OK | os.X_OK) for d in ([os.path.dirname(src), src] if folder else [os.path.dirname(src)])):
        raise OSError("it's on a drive or in a folder that OneNAS may only read")       # said before hours of copying
    was = _stamps(src, folder)
    # the hidden folder goes again when this is left, with whatever is still in it
    with tempfile.TemporaryDirectory(dir=os.path.dirname(dst), prefix=".onenas-move-", ignore_cleanup_errors=True) as tmp:
        part = os.path.join(tmp, os.path.basename(dst))
        _copy(src, part, was)
        _give(part, dst)            # never over something that took the name meanwhile
        why = _take_away(src, dst, folder, was)
        if why:
            os.rename(dst, os.path.join(tmp, "back"))
            raise why


def _copy(src, dst, was):
    """A file, a link as the link it is, or a folder with all that `was` in it when the move began: what's being
    saved there now may not be whole yet, and stays (_take_away). This ends at the first thing that can't be
    copied: the rest, maybe hours of it, would only be taken away again."""
    name, link = os.path.basename(src), os.path.islink(src)
    folder = os.path.isdir(src) and not link
    if not folder and src not in was:
        return
    if os.path.lexists(dst):                    # "A.txt" and "a.txt" are one name on a USB stick: one would be written over the other
        raise OSError(f"{name} and another name beside it are the same on that drive, which doesn't tell capital from small letters")
    if folder:
        os.mkdir(dst)
        for f in (os.path.join(src, n) for n in os.listdir(src)):
            try:
                _copy(f, os.path.join(dst, os.path.basename(f)), was)
            except FileNotFoundError:           # a file deleted meanwhile, as programs do with those they need for a moment
                if f not in was or os.path.lexists(f):
                    raise
    else:
        shutil.copyfile(src, dst, follow_symlinks=False)
        if not link and os.lstat(dst).st_size != os.lstat(src).st_size:
            raise OSError(f"{name} changed while it was being copied")
    try:
        shutil.copystat(src, dst, follow_symlinks=False)
    except OSError as e:
        # Rights the new drive doesn't take (exFAT has none, a share can have rules of its own) are no reason not to
        # move something there. A file's date has to be right, though: it may be all that tells when a photo was taken
        if e.errno not in NO_RIGHTS or not (folder or link) and abs(os.lstat(dst).st_mtime - os.lstat(src).st_mtime) >= 2:
            raise
    _same_owner(src, dst)


def _same_owner(src, dst):
    """The copy that takes the place of a file or a folder is whose that was, as it is after a move on one drive."""
    with suppress(OSError):                     # not running as root
        st = os.lstat(src)
        os.chown(dst, st.st_uid, st.st_gid, follow_symlinks=False)


def _stamps(path, folder):
    """The size and date of a file, or of every file and link in a folder."""
    files = [path] if not folder else [os.path.join(d, n) for d, dirs, names in os.walk(path)
                                       for n in [*names, *(x for x in dirs if os.path.islink(os.path.join(d, x)))]]
    return {f: (st.st_size, st.st_mtime) for f in files for st in [os.lstat(f)]}


def _take_away(src, dst, folder, was):
    """Take the original away once its copy has its place: only the files that are in the copy, and as they are
    there. What was saved into a folder or changed while the rest was being copied stays where it is.
    Returns why, when nothing could be taken away and the original is as it was."""
    went, changed = False, None
    for f, (size, date) in was.items():
        try:
            st = os.lstat(f)
            if st.st_size != size or abs(st.st_mtime - date) >= 2:      # some drives keep dates to two seconds
                changed = changed or OSError(f"{os.path.basename(f)} changed while it was being copied")
                continue
            if not os.path.lexists(dst + f[len(src):]):     # it was away while its folder was copied, or the drive is now
                changed = changed or OSError(f"the copy of {os.path.basename(f)} isn't there")
                continue
            os.unlink(f)
        except FileNotFoundError:               # somebody else took it away meanwhile
            pass
        except OSError as e:
            if e.errno in REFUSED:
                if went:
                    continue
                return e
            if went:
                break
            raise
        went = True
    if changed and not went:
        return changed
    for d, _, _ in os.walk(src, topdown=False) if folder else ():
        try:
            os.rmdir(d)
        except OSError:                         # what stayed is in it
            pass
    return None


# Each suggestion has a lock of its own in the database while it's being approved or rejected. It's the
# kind with two numbers, which can't meet the one-number locks taken elsewhere (db.init, the self-check).
DECIDING = 770232


@contextmanager
def _deciding(conn, suggestion_id):
    """One approve or reject of a suggestion at a time. A second one that arrives meanwhile (a double
    tap, a retry while the file is still being copied to another drive) is told the suggestion isn't
    waiting any more, instead of moving the file again. Nothing is left behind if this stops half
    way: the database lets go of the lock when the connection ends."""
    key = (DECIDING, int(suggestion_id) % 2 ** 31)
    if not conn.execute("SELECT pg_try_advisory_lock(%s::int, %s::int) AS mine", key).fetchone()["mine"]:
        raise MoveError("suggestion not pending")
    try:
        yield
    finally:
        try:
            conn.execute("SELECT pg_advisory_unlock(%s::int, %s::int)", key)
        except Exception:               # the connection is gone, and the lock with it
            pass


def approve(conn, suggestion_id, to_path=None):
    with _deciding(conn, suggestion_id):
        return _approve(conn, suggestion_id, to_path)


def _approve(conn, suggestion_id, to_path):
    s = conn.execute(
        "SELECT s.*, i.path AS current_path FROM suggestions s JOIN items i ON i.id = s.item_id "
        "WHERE s.id=%s", (suggestion_id,)
    ).fetchone()
    if not s or s["status"] != "pending":
        raise MoveError("suggestion not pending")
    # Review sends the place on the card back with each yes, whether somebody changed it there or not
    target = picked(to_path) if to_path and to_path != s["to_path"] else s["to_path"]
    if not target:
        raise MoveError("invalid target path")
    if config.in_library(s["from_path"]) or config.in_library(target):
        raise MoveError("that's part of an app library (like a Lightroom catalog); moving it would break the app")
    if s["current_path"] != s["from_path"]:
        raise MoveError("file has moved since this suggestion was made")
    # Said before anything is tried, so the suggestion goes on waiting: _move would find the name taken,
    # by the file itself, and rename it to "name (2)"
    if _same_file(s["from_path"], target):
        raise MoveError("the file is already there")
    try:
        final = _move(s["from_path"], target)
    except Exception as e:
        conn.execute("UPDATE suggestions SET status='failed', error=%s, decided_at=now() WHERE id=%s AND status='pending'",
                     (str(e)[:500], suggestion_id))
        raise
    conn.execute(
        f"UPDATE items SET path=%s, name=%s, {NEW_ENDING}, seen_at=now(), updated_at=now() WHERE id=%s",
        (final, os.path.basename(final), ending(final), ending(final), s["item_id"]),
    )
    conn.execute("UPDATE suggestions SET status='approved', to_path=%s, decided_at=now() WHERE id=%s",
                 (final, suggestion_id))
    conn.execute(
        "INSERT INTO moves (suggestion_id, item_id, from_path, to_path) VALUES (%s, %s, %s, %s)",
        (suggestion_id, s["item_id"], s["from_path"], final),
    )
    return final


def reject(conn, suggestion_id):
    with _deciding(conn, suggestion_id):        # not while an approve is still moving the file
        done = conn.execute(
            "UPDATE suggestions SET status='rejected', decided_at=now() WHERE id=%s AND status='pending'",
            (suggestion_id,),
        ).rowcount
        # Rejected already (a second tap, a go again after a lost answer) is what was asked for. Approved,
        # failed or gone is not: the file moved, or the suggestion isn't there, and saying "rejected" hid that.
        if not done and not conn.execute("SELECT 1 FROM suggestions WHERE id=%s AND status='rejected'",
                                         (suggestion_id,)).fetchone():
            raise MoveError("suggestion not pending")


def undo(conn, move_id):
    """Take a move back: the file goes where it was, and so does a whole folder that went to the Trash or
    was put back from it. What comes out of the Trash this way is known again as it was (put_back), or listed
    as new when nothing was kept about it. What goes back in isn't listed: it waits there, with what's known
    about it (keep)."""
    from . import files
    m = conn.execute("SELECT * FROM moves WHERE id=%s", (move_id,)).fetchone()
    if not m or m["undone_at"]:
        raise MoveError("move not found or already undone")
    if os.path.exists(os.path.join(config.DATA_ROOT, m["from_path"])):
        raise MoveError("something already exists at the original location")
    whole = _whole_folder(conn, m)
    if whole:
        final = _undo_folder(conn, m)
    elif _trashed(m["from_path"]):          # it was put back from the Trash: it goes there again as anything does
        went = conn.execute("SELECT item_id FROM moves WHERE to_path=%s AND id<%s ORDER BY id DESC LIMIT 1",
                            (m["from_path"], move_id)).fetchone()
        final = set_aside(conn, m["to_path"], went and went["item_id"])
    else:
        src, out = m["to_path"], _trashed(m["to_path"])
        with on_its_way(src, m["from_path"]) as place:
            if place != m["from_path"]:         # taken by now, if this had to wait for somebody else
                raise MoveError("something already exists at the original location")
            _still_its_own(conn, m)
            if out:
                follow(conn, src, place)        # before it's there, as from the Trash page: a scan leaves it to put_back then
            try:
                final = _move(src, place)
            except BaseException:
                if out and not _left(src, place):
                    follow(conn, place, src)    # it's still in the Trash, and so is what's kept
                raise
            if not conn.execute(
                f"UPDATE items SET path=%s, name=%s, {NEW_ENDING}, seen_at=now(), updated_at=now() "
                "WHERE path=%s",
                (final, os.path.basename(final), ending(final), ending(final), src),
            ).rowcount:
                # Not in the index: it was in the Trash, or is only just back from there. (Moved beside its place, when
                # something took that at the last moment, it's found there too.)
                if (was := place if out else src) != final:
                    follow(conn, was, final)
                put_back(conn, final)
            if out:
                _list_again(conn, src, final)   # in its turn still: nothing takes it away again meanwhile
    conn.execute("UPDATE moves SET undone_at=now() WHERE id=%s", (move_id,))
    if whole and _trashed(m["to_path"]):
        # What's known about its files, as when a folder is put back from the Trash page: the rest of a big one
        # comes after the answer
        put_back(conn, final, time.monotonic() + files.WAIT)
        if waiting(conn):
            files._finish_soon()
        _list_again(conn, m["to_path"], final)
    return final


def _undo_folder(conn, m):
    """Undo for a whole folder: out of the Trash to where it was, or in there again, at the place it had (the
    row of the move that took it there first still says that it's one thing, and where it was). What's known
    about its files goes along, as it does from Browse and from the Trash page."""
    src, dst = m["to_path"], m["from_path"]
    with on_its_way(src, dst, folder=True) as place:
        if place != dst:                        # taken by now, if this had to wait for somebody else
            raise MoveError("something already exists at the original location")
        if not os.path.isdir(os.path.join(config.DATA_ROOT, src)):
            raise MoveError(f"source no longer exists: {src}")
        _still_its_own(conn, m)
        if _trashed(dst):
            # Something else has been at that place since, or a folder it's in: that row would say where this one was,
            # and whose it is. So it gets one of its own that says it, and before it's moved (as in files.to_trash)
            ways = [dst[:i] for i, ch in enumerate(dst) if ch == "/"] + [dst]
            row = conn.execute("""INSERT INTO moves (item_id, from_path, to_path) SELECT NULL, from_path, to_path FROM moves WHERE id =
                                      (SELECT max(id) FROM moves WHERE to_path = %s AND id < %s)
                                  AND EXISTS (SELECT 1 FROM moves WHERE to_path = ANY(%s) AND id > %s) RETURNING id""",
                               (dst, m["id"], ways, m["id"])).fetchone()
            try:
                with into_trash(conn, src, dst):
                    _move_folder(conn, src, dst)
            except BaseException:
                if row and not _left(src, dst):
                    conn.execute("DELETE FROM moves WHERE id = %s", (row["id"],))
                raise
            _unlist(conn, src)
        else:
            follow(conn, src, dst)              # before it's there: a scan leaves its files to put_back then
            try:
                _move_folder(conn, src, dst)
            except BaseException:
                if not _left(src, dst):
                    follow(conn, dst, src)      # it's still in the Trash, and so is what's kept
                raise
    return dst


def _still_its_own(conn, m):
    """Undo takes out of the Trash what this move took there, not what came to its place since from another folder. That
    one goes back where it was itself, and may be somebody's whom this account sees nothing of."""
    from . import files
    if _trashed(m["to_path"]) and files._was_in(conn, m["to_path"]) != safe_rel(m["from_path"], exact=True):
        raise MoveError("it isn't in the Trash any more")


def _trashed(rel):
    return rel.startswith(QUARANTINE + "/")


def _whole_folder(conn, m):
    """Did this move take a whole folder to the Trash, or put one back from there? No other move of a folder
    is recorded, and such a row names no file. The row of a file put back names none either, so what a
    put-back was is told by the move that had taken it to the Trash.
    This has to be sure. A folder that has taken a file's place since is somebody's own, and stays. And a
    folder the Trash has no such move of is listed there file by file, each emptied by its own old date."""
    if m["item_id"] is not None or not os.path.isdir(os.path.join(config.DATA_ROOT, m["to_path"])):
        return False
    if _trashed(m["to_path"]):
        return True
    went = conn.execute("SELECT item_id FROM moves WHERE to_path=%s AND id<%s ORDER BY id DESC LIMIT 1",
                        (m["from_path"], m["id"])).fetchone()
    return went is not None and went["item_id"] is None


def _move_folder(conn, src_rel, dst_rel):
    """A whole folder, moved as Browse does it, and like there not out of a locked one, nor one that Browse and
    the Trash wouldn't take along: everybody's private folders, an account's own, one with a locked folder inside.
    Nor onto a drive that isn't there right now: what's put into the empty folder it leaves on the NAS is out of
    sight as soon as the drive is back."""
    from fastapi import HTTPException
    from . import files, locked, storage
    if locked.is_locked(conn, src_rel):
        raise MoveError("That's in a locked folder")
    if locked.is_locked(conn, dst_rel, storage.offline(conn)):
        raise MoveError("The drive it was on isn't connected right now")
    try:
        if _trashed(src_rel):
            files._was_seen(src_rel)
        else:
            files._whole(conn, src_rel)
    except HTTPException as e:
        raise MoveError(e.detail) from None
    dst = os.path.join(config.DATA_ROOT, dst_rel)
    make_dirs(os.path.dirname(dst))
    files._mv(os.path.join(config.DATA_ROOT, src_rel), dst)
    return dst_rel


def _unlist(conn, rel):
    """What was at `rel`, a file or a folder with all that's in it, is in the Trash now, where nothing is
    listed: its rows go, as they do when a folder is sent there from Browse (files.to_trash). What was known
    about it has been put aside before (into_trash)."""
    from . import files
    conn.execute("DELETE FROM items WHERE path=%s OR path LIKE %s", (rel, files._like(rel) + "/%"))


def _list_again(conn, was, rel):
    """What was at `was` in the Trash is back at `rel`. What was known about it is in the index again, or about
    to be (put_back). What isn't known (it went in before OneNAS kept that, or was never listed) is listed as
    new, and now, not when the next scan comes round: a file here, the files of a folder by a scan that's
    asked for. Not a file where scans don't look any more: a folder may have been locked, or left out in
    Settings, since. Nor one whose row still waits to be put back: that one comes as it was, with the mark
    that says it's sensitive, as scans leave it to that too."""
    from . import files, scanner
    files._drop_empty(os.path.join(files._root(), was))
    if os.path.isdir(os.path.join(config.DATA_ROOT, rel)):
        files._rescan(conn)
    elif files._scans_keep(conn, rel) and not waiting(conn, rel):
        scanner.index_one(conn, rel)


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


def _text(places):
    """Without the names from the disk that have bytes in them that aren't text: the database can't hold one, or be
    asked about it."""
    return [p for p in places if p == p.encode("utf-8", "ignore").decode()]


def moved_to(conn, places):
    """Which of these places something was moved to at some time, whether it's still there or not."""
    return {r["to_path"] for r in conn.execute("SELECT to_path FROM moves WHERE to_path = ANY(%s)", (_text(places),))}


def came_to(conn, places):
    """When something was last moved to each of these places, unless a move has taken it away again since."""
    places = _text(places)
    left = {r["from_path"]: r["id"] for r in conn.execute(
        "SELECT from_path, max(id) AS id FROM moves WHERE from_path = ANY(%s) AND undone_at IS NULL GROUP BY 1", (places,))}
    last = conn.execute("SELECT DISTINCT ON (to_path) id, to_path, moved_at, undone_at FROM moves WHERE to_path = ANY(%s) ORDER BY to_path, id DESC",
                        (places,))
    return {r["to_path"]: r["moved_at"].timestamp() for r in last if not r["undone_at"] and r["id"] > left.get(r["to_path"], 0)}


def trash_place(conn, rel):
    """Where a file or a folder goes in the Trash: _to_delete/<where it is>. A folder that went in whole is one
    thing there: whatever is inside it is listed as that folder, put back with it and emptied by its date. So
    nothing is put inside one, nor where one has been, even long ago (the row of its move is still there):
    what comes later from a folder of the same name goes beside it, into "Folder (2)". Its own row says where
    it really was."""
    place = QUARANTINE
    for part in rel.split("/")[:-1]:
        n, here = 1, posixpath.join(place, part)
        full = os.path.join(config.DATA_ROOT, here)
        while moved_to(conn, [here]) or (os.path.lexists(full) and not os.path.isdir(full)):      # or a file has that name
            n += 1
            here = posixpath.join(place, f"{cut(part, NAME_BYTES)} ({n})")
            full = os.path.join(config.DATA_ROOT, here)
        place = here
    return posixpath.join(place, posixpath.basename(rel))


def set_aside(conn, rel, item_id=None, look=None, known=True):
    """Move a file into the Trash, with a row in moves that says where it was. Undoable from History; never deletes.
    What's known about it waits there with it, and its row leaves the index: the scanner skips _to_delete, so it
    would drop out at the next scan. Not when the file isn't `known` by that row any more, because the row stays
    for another file that takes its place (intake.restore): then nothing is kept, and the row is left alone.
    `look`, when given, is called with its new place before anything is written down: one that raises has put the
    file back."""
    with on_its_way(rel, lambda: trash_place(conn, rel)) as place:
        if not os.path.isfile(os.path.join(config.DATA_ROOT, rel)):     # as _move says it, before anything is put aside
            raise MoveError(f"source no longer exists: {rel}")
        if known:
            with into_trash(conn, rel, place) as went:
                final = went[0] = _move(rel, place)
                if look:
                    look(final)
        else:
            final = _move(rel, place)
            forget_kept(conn, final)            # what's still kept at that place is about something long gone
            if look:
                look(final)
        conn.execute("INSERT INTO moves (item_id, from_path, to_path) VALUES (%s, %s, %s)", (item_id, rel, final))
        if known:
            _unlist(conn, rel)
    return final


def quarantine(conn, item_id, look=None):
    """Move an indexed file into the Trash."""
    it = conn.execute("SELECT id, path FROM items WHERE id=%s", (item_id,)).fetchone()
    if not it:
        raise MoveError("no such file")
    return set_aside(conn, it["path"], it["id"], look)


# A file in the Trash isn't in the index: nothing lists, finds or counts it. What OneNAS knows about it waits in
# trash_kept, by its place in the Trash, and comes back with it: its row, those of every table the database clears when
# a file's row goes (albums, reminders, the people in it, its earlier versions, what an add-on noted), and which rows
# elsewhere pointed to it. None of this may stand in the file's way. When something can't be kept or put back the log
# says so, and the file comes back as one OneNAS has never seen: the next scan finds it.
#
# What's kept goes where its file goes (follow). A place outside the Trash means that the file is back there, and that
# its row still has to go back into the index. For thousands of photos that takes minutes, and the folder can be moved,
# or trashed again, or OneNAS be stopped, before all of it is done: nothing is lost by that, whatever is left is put
# back from where it is by then.
KEEP_BATCH = 500
TURN = 30                               # seconds that something else has to wait for its turn, at most
_moving: list[tuple[str, float]] = []   # what's on its way right now: where it comes from and where it goes to, and since when
_came: deque[str] = deque(maxlen=1000)  # the places in the Trash that something came to last,
_arrivals = 0                           # and how many things came there since OneNAS was started
_settled = threading.Condition()


def busy() -> bool:
    """Is anything on its way right now: into the Trash, out of it, or a folder to another place?"""
    return bool(_moving)


def _meets(a: str, b: str) -> bool:
    """Is one of these two places the other, in it, or what it's in?"""
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def arrivals() -> int:
    """How many things have come into the Trash so far. Who deletes for good in there asks this before looking at what's
    there, and came_since once its turn at one of them has come."""
    with _settled:
        return _arrivals


def came_since(before: int, rel: str) -> bool:
    """Has anything come to this place in the Trash, into it, or with what it's in, since that many things had come? Then
    it isn't what was looked at before. Asked in one's own turn there, when nothing is on its way. Yes too when it
    can't be told any more: only the last thousand are remembered."""
    with _settled:
        new = _arrivals - before
        return new > len(_came) or any(_meets(rel, p) for p in list(_came)[len(_came) - new:])


@contextmanager
def on_its_way(rel: str, to: str | Callable[[], str] | None = None, folder: bool = False) -> Iterator[str]:
    """Around the move of a file or a folder, until what's known about its files is where they are. Gives the place it
    gets: `to`, or one beside it when that's taken. (Without `to` it's to be deleted from the Trash for good.) Meanwhile
    nothing else goes to or from these two places, what's in them or what they're in, but waits for its turn: whoever
    trashed the wrong folder puts it back at once. Other folders don't have to wait, since one from another drive is
    copied, which can take hours. Nobody waits that long either: MoveError says that it's not done yet.
    `to` can be a function that says the place. It's asked again after each wait: what went first may have changed
    where this one belongs (trash_place: nothing goes where a folder went into the Trash whole)."""
    global _arrivals
    with _settled:
        while True:
            place = rel
            if to is not None:
                taken = {os.path.join(config.DATA_ROOT, m) for m, _ in _moving}
                want = to() if callable(to) else to
                place = os.path.relpath(_unique(os.path.join(config.DATA_ROOT, want), folder, taken), config.DATA_ROOT)
            since = [began for m, began in _moving if _meets(rel, m) or _meets(place, m)]
            if not since:
                break
            left = min(since) + TURN - time.monotonic()
            if left <= 0:
                raise MoveError("OneNAS is still busy with something there. Try again in a while")
            _settled.wait(left)
        mine = [(p, time.monotonic()) for p in (rel, place)]
        _moving.extend(mine)
    try:
        yield place
    finally:
        with _settled:
            for m in mine:
                _moving.remove(m)
            if to is not None and _trashed(place):      # also when the move failed: it can be there all the same (_left)
                _came.append(place)
                _arrivals += 1
            _settled.notify_all()


@contextmanager
def into_trash(conn, old: str, new: str) -> Iterator[list[str]]:
    """Around the move of a file or a folder to its place in the Trash. What's known about it goes first: a scan that
    finds a file gone takes it off the index, and all that hangs on it. When the move fails, it's all as it was.
    Gives a list with `new` in it. A move that ended beside that place, because the name was taken at the last
    moment, puts its own there."""
    began, went = time.monotonic(), [new]
    follow(conn, old, new)              # it may be only just back from there, and not all of it in the index again
    keep(conn, old, new)
    try:
        yield went
    except BaseException:
        if _left(old, went[0]):
            # It's in the Trash all the same: what came after the move failed, or the server was stopped there.
            # What's kept stays with it, and comes back with it.
            if went[0] != new:
                follow(conn, new, went[0])
        else:
            follow(conn, new, old)
            put_back(conn, old)
        raise
    if went[0] != new:
        follow(conn, new, went[0])
    # And what was put into the folder meanwhile. When all this took a while, people went on using all of it: a big
    # folder's files are kept for seconds before it goes, and one that's copied to another drive is on its way for longer
    keep(conn, old, went[0], again=time.monotonic() - began > 1)


def _left(old: str, new: str) -> bool:
    """After a move that failed: is it at its new place all the same, and nothing of it where it was?"""
    return os.path.lexists(os.path.join(config.DATA_ROOT, new)) and not os.path.lexists(os.path.join(config.DATA_ROOT, old))


def _at_or_in(rel: str) -> tuple[str, str]:
    """For "path = %s OR path LIKE %s": what's at this place, and everything in it."""
    return rel, rel.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%"


def _tables(conn) -> dict[str, list[dict[str, Any]]]:
    """The index's own table and all whose rows go when their file's row does, with their columns (but for those the
    database works out itself). "parent" and "key" are the row elsewhere a column points to, "gone" what the
    database does when that one goes: "c" deletes this row too, "n" empties the column."""
    out: dict[str, list[dict[str, Any]]] = {}
    for r in conn.execute("""
            SELECT a.attrelid::regclass::text AS tab, a.attname AS name, quote_ident(a.attname) AS col,
                   f.confrelid::regclass::text AS parent, quote_ident(k.attname) AS key, f.confdeltype::text AS gone
            FROM pg_attribute a
            LEFT JOIN pg_constraint f ON f.conrelid = a.attrelid AND f.contype = 'f' AND f.conkey = ARRAY[a.attnum]
            LEFT JOIN pg_attribute k ON k.attrelid = f.confrelid AND k.attnum = f.confkey[1]
            WHERE a.attnum > 0 AND NOT a.attisdropped AND a.attgenerated = ''
              AND a.attrelid = ANY(ARRAY(SELECT 'items'::regclass::oid UNION ALL
                                         SELECT conrelid FROM pg_constraint WHERE contype = 'f' AND confrelid = 'items'::regclass AND confdeltype = 'c'))
            ORDER BY a.attrelid, a.attnum"""):
        out.setdefault(r["tab"], []).append(r)
    return out


def _links(conn) -> dict[str, dict[str, Any]]:
    """The columns that point to a file from a row that stays when the file's row goes: the database only empties them. (In
    the Rentals add-on, the receipt that somebody picked for a payment.) Each by its name, "bank_txns.receipt_id", with
    its table and the column that a row there is found by."""
    return {f"{r['tab']}.{r['col']}": r for r in conn.execute("""
        SELECT f.conrelid::regclass::text AS tab, quote_ident(a.attname) AS col, k.attname AS name, quote_ident(k.attname) AS key
        FROM pg_constraint f JOIN pg_attribute a ON a.attrelid = f.conrelid AND f.conkey = ARRAY[a.attnum]
             JOIN pg_constraint p ON p.conrelid = f.conrelid AND p.contype = 'p'
             JOIN pg_attribute k ON k.attrelid = p.conrelid AND p.conkey = ARRAY[k.attnum]
        WHERE f.contype = 'f' AND f.confrelid = 'items'::regclass AND f.confdeltype = 'n'""")}


def _around(conn) -> tuple[dict[str, list[dict[str, Any]]], dict[str, dict[str, Any]]]:
    """_tables and _links, looked up once for all the files of a request: a thousand can go to the Trash one by one. And
    again when a table came or went, with an add-on: the database has triggers of its own on items for each."""
    now = conn.execute("SELECT count(*) AS n, max(oid) AS last FROM pg_trigger WHERE tgrelid = 'items'::regclass").fetchone()
    return memo.get(conn, ("trash-tables", now["n"], now["last"]), lambda: (_tables(conn), _links(conn)), stale=60, own=True)


def _keep_sql(conn) -> str:
    """The statement that copies files' rows, and all that hang on them, to trash_kept. Another file's row, which a scan
    has made for one that's only just back from the Trash, doesn't replace what's kept there."""
    tables, links = _around(conn)
    own = ", ".join("i." + c["col"] for c in tables["items"])
    others = " UNION ALL ".join(
        [f"SELECT r.{c['col']} AS id, '{t}' AS tab, to_jsonb(r) AS kept FROM {t} r WHERE r.{c['col']} = ANY(%(ids)s)"
         for t, cols in tables.items() if t != "items" for c in cols if c["parent"] == "items" and c["gone"] == "c"]
        + [f"SELECT r.{l['col']}, '{n}', jsonb_build_object('{l['name']}', r.{l['key']}) FROM {l['tab']} r WHERE r.{l['col']} = ANY(%(ids)s)"
           for n, l in links.items()])
    return f"""INSERT INTO trash_kept (path, item_id, item, linked)
               SELECT %(new)s || substr(i.path, %(cut)s), i.id, (SELECT to_jsonb(x) FROM (SELECT {own}) x), coalesce(l.linked, '{{}}')
               FROM items i
               LEFT JOIN (SELECT id, jsonb_object_agg(tab, kept) AS linked
                          FROM (SELECT id, tab, jsonb_agg(kept) AS kept FROM ({others}) a GROUP BY id, tab) b GROUP BY id) l ON l.id = i.id
               WHERE i.id = ANY(%(ids)s)
               ON CONFLICT (path) DO UPDATE SET item = EXCLUDED.item, linked = EXCLUDED.linked WHERE trash_kept.item_id = EXCLUDED.item_id"""


def follow(conn, old: str, new: str) -> int:
    """What was at `old`, a file or a folder, is at `new`: what's kept about it goes along. About how many files."""
    try:
        with conn.transaction():
            # Nothing was at that place a moment ago: what's still kept there is about something long gone
            conn.execute("DELETE FROM trash_kept WHERE path = %s OR path LIKE %s", _at_or_in(new))
            return conn.execute("UPDATE trash_kept SET path = %s || substr(path, %s), came = path WHERE path = %s OR path LIKE %s",
                                (new, len(old) + 1, *_at_or_in(old))).rowcount
    except Exception as e:
        log.warning("what's kept about %s couldn't go along to %s: %s", old, new, e)
        return 0


def keep(conn, old: str, new: str, again: bool = False) -> None:
    """A file or a folder goes to the Trash, from `old` to `new`. Copies what's known about it, or about every file in
    it, to trash_kept, before their rows are deleted. What's kept there already is copied once more only `again`."""
    try:
        ids = [r["id"] for r in conn.execute("""SELECT id FROM items i WHERE (path = %s OR path LIKE %s)
                                                  AND (%s OR NOT EXISTS (SELECT 1 FROM trash_kept k WHERE k.path = %s || substr(i.path, %s))) ORDER BY id""",
                                             (*_at_or_in(old), again, new, len(old) + 1)).fetchall()]
    except Exception as e:
        log.warning("%s goes to the Trash, and what's known about it can't be kept: %s", old, e)
        return
    todo = [ids[i:i + KEEP_BATCH] for i in range(0, len(ids), KEEP_BATCH)]
    sql, lost, why = "", 0, ""
    while todo:
        some = todo.pop()
        try:
            sql = sql or _keep_sql(conn)
            conn.execute(sql, {"ids": some, "new": new, "cut": len(old) + 1})
        except Exception as e:
            if len(some) > 1:           # maybe only one of them is in the way: each by itself
                todo += [[i] for i in some]
            else:
                lost, why = lost + 1, str(e)
    if lost:
        log.warning("%s goes to the Trash, and what's known about %d file(s) can't be kept: %s", old, lost, why)


# What's kept and not in the Trash, as schema.sql has it in the index for this
OUT = f"NOT starts_with(k.path, '{QUARANTINE}/')"


def put_back(conn, place: str | None = None, until: float | None = None) -> int:
    """Files that are out of the Trash are in the index again as they were, each under the number it had: the one at this
    place or those in it, or all that still wait for it. After `until` (time.monotonic()) the rest goes on waiting.
    How many it dealt with."""
    from . import locked
    done: list[int] = []
    which, args = (OUT, ()) if place is None else ("(k.path = %s OR k.path LIKE %s)", _at_or_in(place))
    try:
        # Still in the index, under its number: it never got into the Trash, and what the index has is newer
        conn.execute(f"""WITH there AS (DELETE FROM trash_kept k USING items i WHERE i.id = k.item_id AND i.path = k.path AND {which} RETURNING i.id)
                         UPDATE items SET seen_at = now() WHERE id IN (SELECT id FROM there)""", args)
        kept = conn.execute(f"SELECT k.path, k.item_id FROM trash_kept k WHERE {which} ORDER BY k.path", args).fetchall()
        tables, links = _around(conn) if kept else ({}, {})
        for k in kept:
            if until is not None and time.monotonic() > until:
                break
            for go in (1, 2):               # twice: a scan can be adding the file at that very moment, and it's in the way only once
                try:
                    with conn.transaction():
                        dealt = _put_back(conn, k["path"], tables, links)
                    if dealt:
                        done.append(k["item_id"])
                    break
                except Exception as e:
                    if go == 2 and isinstance(e, OperationalError):
                        raise               # the database's own trouble (its disk is full), and not this file's: all of it waits
                    if go == 2:
                        log.warning("%s is back from the Trash without what was known about it: %s", k["path"], e)
                        conn.execute("DELETE FROM trash_kept WHERE path = %s", (k["path"],))
                        done.append(k["item_id"])
        if done:
            # Nothing waits in Review to go into a folder that was locked meanwhile, as when it's locked now (locked.forget)
            shut = locked.folders(conn)
            into = [s["id"] for s in conn.execute("SELECT id, to_path FROM suggestions WHERE item_id = ANY(%s) AND status = 'pending'", (done,))
                    if locked.is_locked(conn, s["to_path"], shut)]
            conn.execute("DELETE FROM suggestions WHERE id = ANY(%s)", (into,))
            # Review's History finds the move a decision made by this link, and the database empties it when the suggestion goes
            conn.execute("""UPDATE moves m SET suggestion_id = s.id FROM suggestions s
                            WHERE s.item_id = ANY(%s) AND s.status = 'approved' AND m.suggestion_id IS NULL
                              AND m.item_id = s.item_id AND m.from_path = s.from_path AND m.to_path = s.to_path""", (done,))
    except Exception as e:
        log.warning("couldn't put back what was known about files from the Trash: %s", e)
    return len(done)


def waiting(conn, place: str | None = None) -> bool:
    """Is anything out of the Trash and not in the index again yet? At this place or in it, when one is given."""
    which, args = (OUT, ()) if place is None else ("(k.path = %s OR k.path LIKE %s)", _at_or_in(place))
    try:
        return bool(conn.execute(f"SELECT 1 FROM trash_kept k WHERE {which} LIMIT 1", args).fetchone())
    except Exception:
        return False


def _put_back(conn, path, tables, links) -> bool:
    from . import files, locked
    k = conn.execute("""SELECT item_id > (SELECT last_value FROM items_id_seq) AS ahead, ARRAY(SELECT jsonb_object_keys(item)) AS item,
                               (SELECT jsonb_object_agg(t.key, (SELECT jsonb_agg(c) FROM jsonb_object_keys(t.value->0) c)) FROM jsonb_each(linked) t) AS linked,
                               (SELECT i.path FROM items i WHERE i.id = item_id AND i.path = item->>'path') AS still
                        FROM trash_kept WHERE path = %s FOR UPDATE""", (path,)).fetchone()
    # One look at the disk says both whether it's there and what it is. Between two, a folder that is renamed or moved
    # right now takes the file away: it would pass for something that's no file, and what's kept would be dropped.
    try:
        there = os.lstat(os.path.join(config.DATA_ROOT, path)) if k else None
    except (OSError, ValueError):
        there = None
    # It went to the Trash again meanwhile, or elsewhere, and this went along or is about to. (When the file never turns
    # up, files._forget_emptied clears it.)
    if not k or not there:
        return False
    # For a file that's there, and that scans keep in the index. And not under a number this index hasn't given out yet
    # (an older backup was restored by hand since): a new file would get it too
    if not k["ahead"] and stat.S_ISREG(there.st_mode) and not locked.is_locked(conn, path) and files._scans_keep(conn, path):
        # No waiting for the disk after each file of a big folder: what's written after them waits for all of it
        conn.execute("SET LOCAL synchronous_commit TO off")
        # What the index has at this path is about a file that's gone, or is this very file, met by a scan a moment ago.
        # And its own row is still in there, at the place it had before the Trash, when OneNAS was stopped right after it
        # went and no scan has come round since
        at = [path, k["still"]] if k["still"] and files._gone(k["still"]) else [path]
        conn.execute("DELETE FROM items WHERE path = ANY(%s)", (at,))
        _insert(conn, "items", tables["items"], k["item"],
                "jsonb_populate_record(NULL::items, k.item || jsonb_build_object('path', k.path, 'name', %s::text, 'seen_at', now(), 'updated_at', now()))",
                (os.path.basename(path), path))
        for t, had in (k["linked"] or {}).items():
            if t in tables or t in links:   # not one of an add-on that has gone meanwhile
                try:
                    with conn.transaction():
                        if t in tables:
                            _insert(conn, t, tables[t], had, f"jsonb_populate_recordset(NULL::{t}, k.linked->%s)", (t, path), " ON CONFLICT DO NOTHING")
                        else:               # unless it points to another file by now
                            tab, col, key = (links[t][n] for n in ("tab", "col", "key"))
                            conn.execute(f"""UPDATE {tab} r SET {col} = k.item_id FROM trash_kept k, jsonb_populate_recordset(NULL::{tab}, k.linked->%s) had
                                             WHERE k.path = %s AND r.{key} = had.{key} AND r.{col} IS NULL""", (t, path))
                except OperationalError:
                    raise
                except Exception as e:
                    log.warning("%s is back from the Trash without its %s: %s", path, t, e)
    conn.execute("DELETE FROM trash_kept WHERE path = %s", (path,))
    return True


def _insert(conn, table, cols, had, rows, params, end=""):
    """Kept rows go into their table again, in the columns they had: one added since gets what it starts with. What
    went meanwhile takes with it what it would have taken: the place in an album that was deleted, the name of a
    person who was removed."""
    cols = [c for c in cols if c["name"] in had]
    values, only = [], ""
    for c in cols:
        there = f"EXISTS (SELECT 1 FROM {c['parent']} p WHERE p.{c['key']} = r.{c['col']})"
        values.append(f"CASE WHEN {there} THEN r.{c['col']} END" if c["gone"] == "n" else f"r.{c['col']}")
        if c["parent"] and c["gone"] != "n":
            only += f" AND (r.{c['col']} IS NULL OR {there})"
    conn.execute(f"""INSERT INTO {table} ({", ".join(c["col"] for c in cols)}) SELECT {", ".join(values)}
                     FROM trash_kept k, {rows} r WHERE k.path = %s{only}{end}""", params)


def forget_kept(conn, rel: str) -> None:
    """What was at this place in the Trash isn't there any more, and nothing about it is needed."""
    try:
        conn.execute("DELETE FROM trash_kept WHERE path = %s OR path LIKE %s", _at_or_in(rel))
    except Exception as e:
        log.warning("couldn't clear what was kept about %s: %s", rel, e)


def kept_faces(conn, was: int, now: int) -> None:
    """Two people turned out to be one, and `was` is `now` from here on (faces.merge): also in the photos that are in
    the Trash, or only just back from it. Left as they were kept, those faces came back without a name, since the
    person they name is gone. (Every photo in the Trash is looked through for it: some seconds for tens of thousands.)"""
    try:
        with conn.transaction():
            conn.execute("""UPDATE trash_kept k SET linked = jsonb_set(k.linked, '{faces}', (
                                SELECT jsonb_agg(CASE WHEN f->'person_id' = to_jsonb(%(was)s::bigint) THEN f || jsonb_build_object('person_id', %(now)s::bigint)
                                                      ELSE f END ORDER BY n)
                                FROM jsonb_array_elements(k.linked->'faces') WITH ORDINALITY AS e(f, n)))
                            WHERE k.linked->'faces' @> jsonb_build_array(jsonb_build_object('person_id', %(was)s::bigint))""", {"was": was, "now": now})
    except Exception as e:
        log.warning("a person's faces in photos that are in the Trash couldn't follow into the one they were merged with: %s", e)
