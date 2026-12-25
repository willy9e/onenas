"""Filing suggestions, approval (the only place files move) and undo."""
import errno
import os
import posixpath
import shutil
import stat
import tempfile
import threading
from contextlib import contextmanager, suppress

from . import config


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
    if not path:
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


def allowed(conn, was, to, named=False, itself=False):
    """May a file at `was` be suggested the place `to`? Not one that's `refused`, whoever names it. And none in somebody's
    private folder, nor outside the one the file is in: the others would lose sight of it, or all of them would get to
    see it. Unless the folder is `named`, by a rule or an automation of the owner's."""
    from . import accounts
    if refused(conn, to, itself):
        return False
    if named or (accounts.home_in(was) == accounts.home_in(to) and posixpath.dirname(to) != config.HOMES_FOLDER):
        return True
    return not accounts.has_accounts(conn)      # without accounts, Users is a folder like the others


def propose(conn, item, result):
    """Add a suggestion to Review. Returns its id, or None. In `result`, a rule or an automation of the owner's says that
    the folder is theirs (`named`), and an automation that moves the file itself says so too (`itself`): it goes where it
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
    if exists or rejected or not allowed(conn, item["path"], target, result.get("named"), result.get("itself")):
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


def _unique(dst_full, folder=False):
    """This path, or with (2), (3)… when it's taken, be it by a link whose file is away. A file gets the number
    before its ending; a folder has no ending, so `folder` puts it at the end: "v1.2 (2)", not "v1 (2).2"."""
    if not os.path.lexists(dst_full):
        return dst_full
    base, ext = (dst_full, "") if folder else os.path.splitext(dst_full)
    n = 2
    while os.path.lexists(f"{base} ({n}){ext}"):
        n += 1
    return f"{base} ({n}){ext}"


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
    with suppress(OSError):
        st = os.stat(above)
        with suppress(OSError):                 # not running as root
            os.chown(full, st.st_uid, st.st_gid)
        # Only when it has others: where a share goes by a list of who may what, which a new folder takes over from the
        # one it's in, setting them could end that. (None at all is what such a list looks like from here.)
        if (rights := stat.S_IMODE(st.st_mode)) and rights != stat.S_IMODE(os.stat(full).st_mode):
            os.chmod(full, rights)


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
    was put back from it. What comes out of the Trash this way is listed again, what goes back in isn't."""
    m = conn.execute("SELECT * FROM moves WHERE id=%s", (move_id,)).fetchone()
    if not m or m["undone_at"]:
        raise MoveError("move not found or already undone")
    if os.path.exists(os.path.join(config.DATA_ROOT, m["from_path"])):
        raise MoveError("something already exists at the original location")
    if _whole_folder(conn, m):
        final = _move_folder(conn, m["to_path"], m["from_path"])
    elif _trashed(m["from_path"]):          # it was put back from the Trash: it goes there again as anything does
        went = conn.execute("SELECT item_id FROM moves WHERE to_path=%s AND id<%s ORDER BY id DESC LIMIT 1",
                            (m["from_path"], move_id)).fetchone()
        final = set_aside(conn, m["to_path"], went and went["item_id"])
    else:
        final = _move(m["to_path"], m["from_path"])
    if _trashed(final):
        _unlist(conn, m["to_path"])
    conn.execute(
        f"UPDATE items SET path=%s, name=%s, {NEW_ENDING}, seen_at=now(), updated_at=now() "
        "WHERE path=%s",
        (final, os.path.basename(final), ending(final), ending(final), m["to_path"]),
    )
    conn.execute("UPDATE moves SET undone_at=now() WHERE id=%s", (move_id,))
    if _trashed(m["to_path"]):
        _list_again(conn, m["to_path"], final)
    return final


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
    """A whole folder, moved as Browse does it, and like there not out of a locked one. Nor onto a drive
    that isn't there right now: what's put into the empty folder it leaves on the NAS is out of sight as
    soon as the drive is back."""
    from . import files, locked, storage
    if locked.is_locked(conn, src_rel):
        raise MoveError("That's in a locked folder")
    if locked.is_locked(conn, dst_rel, storage.offline(conn)):
        raise MoveError("The drive it was on isn't connected right now")
    dst = os.path.join(config.DATA_ROOT, dst_rel)
    make_dirs(os.path.dirname(dst))
    files._mv(os.path.join(config.DATA_ROOT, src_rel), dst)
    return dst_rel


def _unlist(conn, rel):
    """What was at `rel`, a file or a folder with all that's in it, is in the Trash now, where nothing is
    listed: its rows go, as they do when something is sent there (quarantine, files.to_trash)."""
    from . import files
    conn.execute("DELETE FROM items WHERE path=%s OR path LIKE %s", (rel, files._like(rel) + "/%"))


def _list_again(conn, was, rel):
    """What was at `was` in the Trash is back at `rel`. Its rows went when it was sent there, so it's listed
    as new, and now, not when the next scan comes round: a file here, the files of a folder by a scan that's
    asked for. Not a file where scans don't look any more: a folder may have been locked, or left out in
    Settings, since."""
    from . import files, locked, scanner
    files._drop_empty(os.path.join(files._root(), was))
    if os.path.isdir(os.path.join(config.DATA_ROOT, rel)):
        files._rescan(conn)
    elif not (locked.is_locked(conn, rel, [*locked.folders(conn), *config.EXCLUDE_FOLDERS])
              or any(scanner.excluded(name) for name in rel.split("/"))):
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


def set_aside(conn, rel, item_id=None, look=None):
    """Move a file into the Trash, with a row in moves that says where it was. Undoable from History; never deletes.
    `look`, when given, is called with its new place before anything is written down: one that raises has put the
    file back."""
    final = _move(rel, trash_place(conn, rel))
    if look:
        look(final)
    conn.execute("INSERT INTO moves (item_id, from_path, to_path) VALUES (%s, %s, %s)", (item_id, rel, final))
    return final


def quarantine(conn, item_id, look=None):
    """Move an indexed file into the Trash."""
    it = conn.execute("SELECT id, path FROM items WHERE id=%s", (item_id,)).fetchone()
    if not it:
        raise MoveError("no such file")
    final = set_aside(conn, it["path"], it["id"], look)
    # The scanner skips _to_delete, so the file drops out of the index on the next scan.
    conn.execute("DELETE FROM items WHERE id=%s", (it["id"],))
    return final
