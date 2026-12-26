"""Filing suggestions, approval and undo, the Trash, and move(): how any file or folder of yours is moved, whoever asks.

A move is written down first (the table "moving"), then done, then recorded with everything that hangs on it, in one go:
its row in the index, what's known about it when it goes into the Trash or comes out of it (trash_kept), its line in
History, the suggestion it came from. A crash or a power cut in the middle leaves the note. Nothing it speaks of is
emptied, forgotten or taken for new then, and recover() finishes the record, or drops the note when nothing had moved
yet. To another drive a thing is copied, read back and compared, before the original goes; anything that doesn't add up
leaves the original where it was. And nothing is ever put over something else."""
import ctypes
import errno
import hashlib
import logging
import os
import posixpath
import re
import shutil
import stat
import sys
import threading
import time
import unicodedata
from collections import deque
from contextlib import contextmanager, nullcontext, suppress
from datetime import datetime, timezone
from functools import partial
from typing import Any, Callable, Iterator

import psycopg
from psycopg import OperationalError

from . import accounts, config, db, memo, own

log = logging.getLogger("onenas.organize")


class MoveError(Exception):
    pass


class Gone(MoveError):
    """There's nothing to move at that place (any more)."""


class Taken(MoveError):
    """Something has the name it was to have, and it isn't to go beside that."""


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
    typed: as much of it as is there under that very name is taken to the letter, the rest is tidied, with a space for
    what nobody sees in it (UNSEEN), as a folder may be made by that name. One of `kept`, those saved before, is left as
    it is: a form sends them again with every Save, and by then the folder may be away (its drive unplugged)."""
    exact, typed = safe_rel(path, exact=True), safe_rel(path) and safe_rel(path.translate(UNSEEN))
    if not exact or exact == typed:
        return typed
    if exact in kept:
        return exact
    there = exact
    while there and not os.path.lexists(os.path.join(config.DATA_ROOT, there)):
        there = posixpath.dirname(there)
    return safe_rel(there + exact[len(there):].replace("\\", "/").translate(UNSEEN).rstrip(ENDS), exact=True) if there else typed


def missing(folder):
    """What to say when files are about to go into a folder that was saved, or is known by its files, under a name nobody
    gets by typing it ("Old ", with a space at its end), and none of that very name is there now. "" as a rule. picked
    tidies the name then, which is right for what somebody has just typed, but the files would land in its neighbour "Old".
    With a backslash in it, it was typed: on Windows that's a slash, and an automation's folder and Scan's were kept the
    way they were typed for a long time (up to 0.26.0). An AI may write one that way, too. A line end or a tab in it is a
    space for picked: that's no other folder either."""
    def plain(p):
        return p and p.translate(UNSEEN)
    if plain(picked(folder)) in (plain(safe_rel(folder, exact=True)), plain(safe_rel((folder or "").replace("\\", "/"), exact=True))):
        return ""
    return not_there(folder)


def not_there(folder):
    return f"There's no folder called “{folder}” right now. Its drive may be unplugged, or it was renamed."


NAME_BYTES = 240          # a disk takes 255 bytes for one name; " (2)" and the endings of files being written need room
# What nobody sees in a name, or can type again: a line end, a tab, a zero byte, which no disk takes. A name that comes with
# a file, or from an AI, gets a space there (it's for str.translate), and so does the path of a folder that isn't there yet
# (picked). In a name that somebody types it's refused (files._name).
UNSEEN = dict.fromkeys([*range(32), 127], " ")


def cut(text, most):
    """`text` cut to `most` bytes, between two characters. Names are measured in bytes by the disk, and a letter
    outside the Latin alphabet is 2 to 4 of them."""
    raw = text.encode("utf-8", "surrogatepass")
    return text if len(raw) <= most else raw[:max(most, 0)].decode("utf-8", "ignore")


# What a name that's suggested for a file may end with in place of the file's own ending: "bill.docx" for a PDF. Only these are
# taken for one. Any other dot is part of the name: "Dr. Smith referral", "2024.01 bill", "Receipt from Amazon.com".
ENDINGS = config.IMAGE_EXT | config.MEDIA_EXT | {".pdf", ".doc", ".docx", ".odt", ".rtf", ".txt", ".md", ".pages", ".xls", ".xlsx", ".csv", ".ods",
                                                 ".numbers", ".ppt", ".pptx", ".odp", ".key", ".eml", ".msg", ".epub", ".htm", ".html", ".zip"}


def with_ending(name, was):
    """A name suggested for the file that's called `was`, with that file's ending: an AI leaves it out now and then."""
    own = os.path.splitext(was)[1]
    if not own or name.lower().endswith(own.lower()):
        return name
    stem, other = os.path.splitext(name)
    return (stem if other.lower() in ENDINGS else name) + own


# Windows takes none of these in a name, and can't open a folder or a file that has one over the network. New folder and
# Rename refuse them (files.BAD_NAME); the two slashes are in there as well
SIGNS = re.compile(r'[:*?"<>|]')


def _plain(name):
    """A name that an AI thought of, without the SIGNS: "Tax: 2024" is "Tax 2024". "" when nothing is left of it, or only
    dots: "?.." isn't the folder above."""
    return " ".join(SIGNS.sub(" ", name).split()).strip(" .") if SIGNS.search(name) else name


def cant_make(conn, folder):
    """Why a folder that somebody wants files to go into can't be made, or "". What's there is taken under whatever name it
    has (over the network share more can be written), so this asks only about the part of it that isn't there yet."""
    from fastapi import HTTPException

    from . import files, storage
    at = config.DATA_ROOT
    for name in folder.split("/"):
        at = os.path.join(at, name)
        if os.path.lexists(at):
            continue
        if SIGNS.search(name):
            return "" if storage.away(conn, folder) else f"There's no folder “{name}” yet, and OneNAS makes none with : * ? \" < > or | in its name: Windows couldn't open it"
        try:
            files._name(name)
        except HTTPException as e:
            return str(e.detail)
    return ""


def build_target(item, result):
    folder = picked(result.get("suggested_folder"))
    if not folder or missing(result["suggested_folder"]):
        return None
    # New folders must hang off an existing top-level folder
    top = folder.split("/")[0]
    if not os.path.isdir(os.path.join(config.DATA_ROOT, top)):
        return None
    if SIGNS.search(folder) and not result.get("by_rule"):          # the AI's own idea. A rule's folder is the owner's (cant_make)
        at = ""
        for part in folder.split("/"):
            at = posixpath.join(at, part if os.path.lexists(os.path.join(config.DATA_ROOT, at, part)) else _plain(part))
            if at.endswith("/"):                                    # nothing is left of that one
                return None
        folder = at
    name = ((result.get("suggested_name") or "").translate(UNSEEN).strip() or item["name"]).replace("/", "-").replace("\\", "-").strip()
    name = with_ending(name.strip(". ") or item["name"], item["name"])
    if name != item["name"]:                                        # the name it has is no idea of the AI's
        stem = len(name) - len(os.path.splitext(item["name"])[1])
        name = _plain(name[:stem]) + name[stem:] if _plain(name[:stem]) else item["name"]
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


def propose(conn, item, result, make_way=None):
    """Add a suggestion to Review. Returns its id, or None. In `result`, a rule or an automation of the owner's says that
    the folder is theirs (`by_rule`), and an automation that moves the file itself says so too (`itself`): it goes where it
    was told, also into a locked folder. Never into the Trash or another folder of OneNAS's or the NAS's own (`refused`):
    a file that a rule or an automation put there was emptied with it, or dropped out of every list at the next scan.
    One that waits for the file already stays, unless the caller can `make_way` for its own: that's called when nothing
    else stands in the way of this one, so that no suggestion is taken away for one that isn't made."""
    if result["confidence"] < config.SUGGEST_MIN_CONFIDENCE or config.in_library(item["path"]):
        return None
    target = build_target(item, result)
    if not target or target == item["path"]:
        said = result.get("reason") or ""
        if (why := missing(result.get("suggested_folder"))) and said.startswith("Rule: "):     # an automation says it itself (perform)
            from . import activity
            activity.log("move", f"Rule “{said[6:]}” can't file anything. {why}", conn=conn, dedupe=3600, who="")       # not for each file
        return None
    exists = conn.execute(
        "SELECT 1 FROM suggestions WHERE item_id=%s AND status='pending'", (item["id"],)
    ).fetchone()
    rejected = conn.execute(
        "SELECT 1 FROM suggestions WHERE item_id=%s AND to_path=%s AND status='rejected'",
        (item["id"], target),
    ).fetchone()
    if (exists and not make_way) or rejected or not allowed(conn, item["path"], target, result.get("by_rule"), result.get("itself")):
        return None
    if make_way:
        make_way()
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
            if not _noreplace(part, dst):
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


def make_dirs(full, exist_ok=True, like=None, made=None):
    """Make a folder, and those above it that aren't there. Each gets the owner and the permissions of the one it's in:
    left as OneNAS's own user's, which is root's on most, nobody could put anything into it, rename it or delete it over
    SMB. One that was there stays whose it is. (Those in the Trash stay OneNAS's: things are put back or deleted here, and
    keep_shut sees to who may look into them.) `like` is another folder whose files go there: then it's that one's, and
    so on upwards. `made` is a list that gets each one made, those above first."""
    if own.within(full):                        # whoever asks for it, and whatever a rule or a setting says: this is how all that's new gets its folder
        raise PermissionError(errno.EPERM, own.SAID)
    if exist_ok and os.path.isdir(full):
        return
    above = os.path.dirname(full)
    if not os.path.isdir(above):
        make_dirs(above, like=like and os.path.dirname(like), made=made)
    try:
        os.mkdir(full)
    except OSError:
        if exist_ok and os.path.isdir(full):    # somebody else has made it meanwhile
            return
        raise
    if made is not None:
        made.append(full)
    if _trashed(os.path.relpath(full, config.DATA_ROOT) + "/"):
        return
    _as_above(full, like or above)


def keep_shut(here: str, was: str) -> None:
    """Over the NAS's own file sharing nobody gets further into the Trash's folders, down to `here`, than into those they stand
    for, down to `was`. A file is mostly open itself and shut away by its folder, and OneNAS's own folders are open to
    everybody: what was for its owner alone could be read by all the others in the Trash. Where only a group may look in, it
    still may, and where it can't be seen from here who may (_as_above), it's nobody but OneNAS. What isn't OneNAS's was
    moved in by hand, and keeps its rights. Once shut it's never opened again, nor given to another group: the folder that
    has the name by now needn't be the one that what's in here came from."""
    while here != QUARANTINE and was:
        with suppress(OSError):
            own, now = os.stat(_full(was)), os.stat(_full(here))
            if own.st_mode & 0o005 != 0o005 and now.st_uid == os.geteuid():
                rights = 0o700 | own.st_mode & now.st_mode & 0o055
                if now.st_gid != own.st_gid:
                    try:
                        if now.st_mode & 0o005 != 0o005:
                            raise PermissionError
                        os.chown(_full(here), -1, own.st_gid)
                    except OSError:             # shut before, or not running as root: its own group may be everybody's
                        rights &= 0o705
                if stat.S_IMODE(now.st_mode) != rights:
                    os.chmod(_full(here), rights)
        here, was = posixpath.dirname(here), posixpath.dirname(was)


def _as_above(full, above):
    """A folder that has just been made gets the owner and the permissions of the one it's in (or is like: make_dirs)."""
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


# ---------------------------------------------------------------- on the disk
TMP = ".onenas-moving-"         # and the note's number: a hidden folder beside the new place, with a copy that isn't finished in it
BETWEEN = "-name"               # and this after it: what something of yours is called for a moment, when only the spelling of its name changes
CHUNK = 4 * 1024 * 1024
# What a disk answers when something can't be moved in one step: the new place is on another drive, or this one can't
# do it at all. After any other no (it's full, it doesn't take that name, no rights) a copy wouldn't get further.
COPY_INSTEAD = (errno.EXDEV, errno.ENOSYS, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EINVAL)
# What a disk answers when it doesn't let a file go: it can only be read, it isn't ours to delete from, or the
# file is in use. After any other error (a network drive that stopped answering) it may be gone all the same.
REFUSED = (errno.EROFS, errno.EACCES, errno.EPERM, errno.EBUSY, errno.ETXTBSY)
# What a disk answers when it doesn't take the rights a file has somewhere else.
NO_RIGHTS = (errno.EPERM, errno.EACCES, errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS)


def _as_found(folder: str) -> str:
    """A folder's path as scans find it, which is the only one that the index knows its files by: without the links on the way (scans don't
    follow them), and in its own spelling on a disk that takes another for the same (capitals, on a USB or a Windows drive). As it is when
    it's in the Trash, or leads out of the main folder. ("" is the top of that one: a link can lead there too.)"""
    root = os.path.realpath(config.DATA_ROOT)
    at = os.path.realpath(os.path.join(root, folder))
    if _trashed(folder + "/") or at != root and not at.startswith(root + os.sep):
        return folder
    if at == root:
        return ""
    found = ""
    for part in at[len(root) + 1:].split("/"):
        found = _spelled(found, part)
    return found


def _spelled(folder: str, part: str) -> str:
    """This name in this folder, in the spelling it has there when the disk takes the two for the same."""
    alike = lambda p: unicodedata.normalize("NFC", p).casefold()
    here, other = posixpath.join(folder, part), posixpath.join(folder, part.swapcase())
    if not part.isascii() or here != other and _same_file(here, other):
        with suppress(OSError):                 # it isn't there yet
            names = os.listdir(_full(folder))
            if part not in names:
                part = next((n for n in names if alike(n) == alike(part) and _same_file(here, posixpath.join(folder, n))), part)
    return posixpath.join(folder, part)


def _in_found(to: str | Callable[[], str]) -> str:
    """Where something goes, in a folder as scans find it."""
    rel = to() if callable(to) else to
    return posixpath.join(_as_found(posixpath.dirname(rel)), posixpath.basename(rel))


def _full(rel: str) -> str:
    return os.path.join(config.DATA_ROOT, rel)


def _sig(st: os.stat_result) -> tuple[int, int, int]:
    """What a file is known by while it's copied: its size, its date, and when the disk last wrote anything down about it. (A
    program can give a file back the date it had, as those with encrypted containers do.) Not the disk's number for it, which
    exFAT makes up anew each time."""
    return st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _noreplace(src: str, dst: str) -> bool:
    """Linux's own way to give something a name only when nothing has it, in one step, whoever else is writing there right
    now (Samba, an app). False where there's none: another system, or a filesystem that can't promise it."""
    if sys.platform != "linux":
        return False
    libc = ctypes.CDLL(None, use_errno=True)
    if not hasattr(libc, "renameat2"):
        return False
    if libc.renameat2(-100, os.fsencode(src), -100, os.fsencode(dst), 1) == 0:      # AT_FDCWD, RENAME_NOREPLACE
        return True
    e = ctypes.get_errno()
    if e in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP):
        return False
    raise OSError(e, os.strerror(e), src, None, dst)


def _respelled(src: str, dst: str) -> bool:
    """Is `dst` the name that `src` has already, but for its capitals or accents, on a disk that doesn't tell them apart?
    That one isn't taken by something else."""
    alike = lambda p: unicodedata.normalize("NFC", os.path.basename(p)).casefold()
    if src == dst or alike(src) != alike(dst) or os.path.dirname(src) != os.path.dirname(dst):
        return False
    try:
        return os.path.samefile(src, dst) and os.path.basename(dst) not in os.listdir(os.path.dirname(dst))
    except OSError:                         # one of them isn't there
        return False


def _rename(src: str, dst: str) -> None:
    """Give a file or a folder its new place in one step, but never over something that's there (os.rename does that,
    without a word): FileExistsError."""
    if _respelled(src, dst):
        os.rename(src, dst)
        return
    with _free(dst):
        if not _noreplace(src, dst):
            os.rename(src, dst)


def _respell(src: str, dst: str, between: str) -> None:
    """Give something the other spelling of its own name (_respelled) where asking for it changes nothing: Linux takes the two
    for names of one file, says yes and leaves it as it was. It gets there by way of a name in between. If it can't have the
    new one it has the old one back. (And when the disk refuses that too, it's in between: _waits.)"""
    _rename(src, between)
    try:
        _rename(between, dst)
    except OSError:
        if os.path.lexists(between):            # else it was done all the same, and only the answer got lost (_left)
            _rename(between, src)
            raise
    if os.path.basename(dst) not in os.listdir(os.path.dirname(dst)):
        raise MoveError("the disk it's on has a spelling of its own for that name")      # and lists it by that one, before and after


def _transfer(src: str, dst: str, tmp: str, sure: Callable[[], Exception | None] | None = None) -> None:
    """What's at `src` becomes `dst`, also on another drive, where it has to be copied. The copy is made in the hidden
    folder `tmp` beside its new place and gets its name in one step, when all of it is there: one that stops half way (the
    drive full or unplugged, a read error) leaves nothing that looks like the file, or like the folder with a part of its
    files. The original goes only after that. If it can't go, the copy goes instead. So when this raises, the original is
    still there, whole, and nothing of ours is at `dst`: a move that fails leaves everything as it was, and not one copy
    more with every try. (But for a network drive that stops answering, and may have done it all the same: _left.) `sure` is
    asked once it's there, and may say why it can't be."""
    folder = os.path.isdir(src) and not os.path.islink(src)
    try:
        _rename(src, dst)
    except OSError as e:
        if isinstance(e, PermissionError) and not folder:
            raise MoveError(e.strerror or str(e)) from e
        if e.errno not in COPY_INSTEAD:
            raise
    else:
        if why := sure and sure():
            _rename(dst, src)
            raise why
        if _respelled(src, dst):                # still
            _respell(src, dst, tmp + BETWEEN)
        # On the disk before the database is told, which writes down at once what it's told. Some disks take half a minute:
        # after a power cut in between, the file would be where it was, and OneNAS would look for it at its new place
        for d in {os.path.dirname(src), os.path.dirname(dst)}:
            _sync_dir(d)
        return
    if folder and (os.path.realpath(dst) + os.sep).startswith(os.path.realpath(src) + os.sep):
        raise OSError("can't move a folder into itself")
    # Said before hours of copying. Copied all the same, there would be a whole copy more with each try, and the original where it was
    if not all(os.access(d, os.W_OK | os.X_OK) for d in ([os.path.dirname(src), src] if folder else [os.path.dirname(src)])):
        raise MoveError("it's on a drive or in a folder that OneNAS may only read")
    _discard(tmp)                               # the name is this move's own
    was = _stamps(src, folder)
    try:
        os.mkdir(tmp, 0o700)
        part = os.path.join(tmp, os.path.basename(dst))
        _copy(src, part, was)
        _give(part, dst)                        # never over something that took the name meanwhile
        _sync_dir(os.path.dirname(dst))         # and it has its name for good before the original goes
        why = sure and sure() or _take_away(src, dst, folder, was)
        if why:
            with suppress(FileNotFoundError):   # it's on a drive that has just been pulled out
                os.rename(dst, os.path.join(tmp, TMP))
            raise why
    finally:
        _discard(tmp)
    if folder and os.path.lexists(src):
        log.warning("moved %s, but something in it changed or couldn't be removed and is still there", src)


def _copy(src: str, dst: str, was: dict[str, tuple[int, int, int]]) -> None:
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
        os.mkdir(dst, 0o700)
        for f in (os.path.join(src, n) for n in os.listdir(src)):
            try:
                _copy(f, os.path.join(dst, os.path.basename(f)), was)
            except FileNotFoundError:           # a file deleted meanwhile, as programs do with those they need for a moment
                if f not in was or os.path.lexists(f):
                    raise
        _sync_dir(dst)
    elif link:
        os.symlink(os.readlink(src), dst)
    elif not stat.S_ISREG(os.lstat(src).st_mode):
        raise MoveError(f"{name} isn't a file or a folder, so it can't go to another drive")
    else:
        before = _sig(os.lstat(src))
        _copy_data(src, dst)
        # Written to while it was read, as a virtual machine's disk is all the time, the copy may be half of the one and half of the other
        if os.lstat(dst).st_size != before[0] or not _as_it_was(src, before, dst):
            raise MoveError(f"{name} changed while it was being copied")
    _same_owner(src, dst)
    try:
        shutil.copystat(src, dst, follow_symlinks=False)
    except OSError as e:
        # Rights the new drive doesn't take (exFAT has none, a share can have rules of its own) are no reason not to
        # move something there. A file's date has to be right, though: it may be all that tells when a photo was taken
        if e.errno not in NO_RIGHTS or not (folder or link) and abs(os.lstat(dst).st_mtime - os.lstat(src).st_mtime) >= 2:
            raise


def _as_it_was(path: str, had: tuple[int, int, int], copy: str) -> bool:
    """Is a file or a link still what it was when it was copied? A drive that keeps dates to two seconds knows one it has just been
    given to the nanosecond for a while. So a date that's only that much off may be the same one, or the file was saved
    again right then: what's in it tells. It does too when the disk has only written down something else about it: its
    rights, say, or another date and then this one again."""
    now = _sig(os.lstat(path))
    if now == had or now[0] != had[0] or abs(now[1] - had[1]) >= 2_000_000_000:
        return now == had
    holds = os.readlink if os.path.islink(path) else _digest
    return holds(path) == holds(copy)


def _copy_data(src: str, dst: str) -> None:
    """What's in a file, written to the disk, read back from there and compared."""
    h = hashlib.sha256()
    # no one else on the NAS can read the copy while it's made; it gets the original's permissions at the end
    with open(src, "rb") as a, open(os.open(dst, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as b:
        while chunk := a.read(CHUNK):
            h.update(chunk)
            b.write(chunk)
        b.flush()
        os.fsync(b.fileno())
        if sys.platform == "linux":             # so it's read back from the disk, not from memory
            os.posix_fadvise(b.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
    if _digest(dst) != h.hexdigest():
        raise MoveError("the copy on the other drive didn't match, so the original was left where it is")


def _digest(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


def _same_owner(src: str, dst: str) -> None:
    """The copy that takes the place of a file or a folder is whose that was, as it is after a move on one drive."""
    with suppress(OSError):                     # not running as root
        st = os.lstat(src)
        os.chown(dst, st.st_uid, st.st_gid, follow_symlinks=False)


def _stamps(path: str, folder: bool) -> dict[str, tuple[int, int, int]]:
    """The size and date of a file, or of every file and link in a folder."""
    files = [path] if not folder else [os.path.join(d, n) for d, dirs, names in os.walk(path)
                                       for n in [*names, *(x for x in dirs if os.path.islink(os.path.join(d, x)))]]
    out = {}
    for f in files:
        with suppress(FileNotFoundError):       # deleted since that was listed
            out[f] = _sig(os.lstat(f))
    return out


def _take_away(src: str, dst: str, folder: bool, was: dict[str, tuple[int, int, int]]) -> Exception | None:
    """Take the original away once its copy has its place: only the files that are in the copy, and as they are
    there. What was saved into a folder or changed while the rest was being copied stays where it is.
    Returns why, when nothing could be taken away and the original is as it was."""
    went, changed = False, None
    for f, had in was.items():
        copy = dst + f[len(src):]
        try:
            os.lstat(f)
            if not os.path.lexists(copy):       # it was away while its folder was copied, or the drive is now
                changed = changed or MoveError(f"the copy of {os.path.basename(f)} isn't there")
                continue
            if not _as_it_was(f, had, copy):
                changed = changed or MoveError(f"{os.path.basename(f)} changed while it was being copied")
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
    if folder:
        _clear(src, dst)
    return None


def _clear(src: str, dst: str) -> None:
    """The folders of an original whose files have gone go too: those that are in the copy, and that nothing has stayed in."""
    for d, _, _ in os.walk(src, topdown=False):
        if os.path.isdir(dst + d[len(src):]):
            with suppress(OSError):
                os.rmdir(d)


def _discard(path: str) -> None:
    """A copy of ours that isn't needed. (A folder that may only be read is copied with its rights, and has to be given
    others before anything in it can go.)"""
    try:
        if os.path.isdir(path) and not os.path.islink(path):
            for d, dirs, _ in os.walk(path):
                for sub in (os.path.join(d, n) for n in dirs):
                    if not os.path.islink(sub):
                        with suppress(OSError):
                            os.chmod(sub, 0o700)
            shutil.rmtree(path)
        elif os.path.lexists(path):
            os.unlink(path)
    except OSError as e:
        log.warning("couldn't remove the unfinished copy %s: %s", path, e)


def _sync_dir(path: str) -> None:
    with suppress(OSError):
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _left(old: str, new: str) -> bool:
    """After a move that failed: is it at its new place all the same, and nothing of it where it was?"""
    return os.path.lexists(_full(new)) and not os.path.lexists(_full(old))


def _alike(a: str, b: str) -> bool:
    """Do two files look like one and its copy? The size and the date say so, as they do for a scan."""
    try:
        x, y = os.lstat(a), os.lstat(b)
    except OSError:
        return False
    return x.st_size == y.st_size and abs(x.st_mtime - y.st_mtime) < 2


# ---------------------------------------------------------------- written down before, recorded after
LOCK = 770233                   # with the note's number: held for as long as the move runs, gone if the process is. (770232 is DECIDING)
_running: dict[int, int] = {}   # the notes of moves that run in this process, and on which thread: the lock tells the others, but not
                                # its own connection, nor anybody any more when the database was restarted meanwhile
SETTLED = "moves_settled"       # the notes of the last ones that were taken for cut short and recorded, for who moved them (_seen_to)
IN_TURN = ("trash", "aside", "folder_trash", "restored", "undo", "folder", "home", "filed", "unfiled")      # what's done in its turn (on_its_way)
FOLDERS = ("folder", "folder_trash", "home", "filed", "unfiled")      # filed: a whole folder, by a suggestion in Review (films.py); unfiled: that taken back


def _notes(conn) -> list[dict[str, Any]]:
    """The moves that are written down and not recorded yet. Last those for which another one has to be through first: the
    original of a searchable copy goes back once that copy is out of its place."""
    return conn.execute("SELECT * FROM moving ORDER BY what = 'unconvert', id").fetchall()


def _kept_moves(what: str, src: str, dst: str) -> bool:
    """Does what's known about it go into trash_kept with this move, or come out of there? (Not a searchable copy's: that's
    its original's from then on.)"""
    return what != "aside" and _trashed(src) != _trashed(dst)


def _places(m: dict[str, Any]) -> list[str]:
    return [p for p in (m["from_path"], m["to_path"], m["target"]) if p]


def noted(conn) -> Callable[[str], bool]:
    """Tells of a place whether a note speaks of it, of something in it or of what it's in. Then that's on its way there or
    back, or was when OneNAS was stopped: nothing in the Trash is deleted for good before it's settled."""
    places = [p for m in _notes(conn) for p in _places(m)]
    return lambda rel: any(_meets(rel, p) for p in places)


def _hold(conn, note: int) -> bool:
    """Take on a move that was cut short. False while somebody still runs it, here or in the other container."""
    if note in _running or not conn.execute("SELECT pg_try_advisory_lock(%s, %s) AS got", (LOCK, note)).fetchone()["got"]:
        return False
    _running[note] = threading.get_ident()
    return True


def _release(conn, note: int) -> None:
    _running.pop(note, None)
    with suppress(psycopg.Error):               # the connection is gone, and the lock with it
        conn.execute("SELECT pg_advisory_unlock(%s, %s)", (LOCK, note))


def _begin(conn, what: str, src: str, dst: str, until: float, passed: set[int], more: dict[str, Any],
           along: Callable[[], Any] | None = None) -> dict[str, Any] | None:
    """Write a move down, on the disk, before anything moves. Into the Trash or out of it, what's kept goes ahead of it in the
    same moment: a note says that too, whatever happens next. None when another note spoke of one of these places. That one
    comes first, or what's kept about its files would be taken for something long gone (follow), and a file would be looked for
    in a folder that has just gone elsewhere: one that was cut short has been settled now, or can't be yet (`passed`), and one
    that still runs has had a moment, though not after `until`. None too when another process has come and gone since the
    places were looked at. Then they have to be looked at again. `along` is what this move comes from: that's true from the
    same moment on, or neither is."""
    cut = mine = None
    try:
        with conn.transaction():
            conn.execute("SET LOCAL synchronous_commit = on")                # on the disk before the file moves
            conn.execute("SELECT pg_advisory_xact_lock(%s, 0)", (LOCK,))     # a look and a note at a time
            for m in _notes(conn):
                if m["id"] in passed or _running.get(m["id"]) == threading.get_ident() or not any(_meets(a, b) for a in (src, dst) for b in _places(m)):
                    continue
                if _hold(conn, m["id"]):
                    cut = m["id"]
                break
            else:
                if not os.path.lexists(_full(src)):
                    return None                 # it has done the same, note and all
                if _kept_moves(what, src, dst) and os.path.lexists(_full(dst)):         # what's kept there is about what has just come there
                    if what == "restored":
                        raise Taken("there's already something with that name there")
                    return None
                it = conn.execute("SELECT path FROM items WHERE id = %s", (more["item_id"],)).fetchone() if what in ("file", "trash") and "item_id" in more else None
                if it and os.path.lexists(_full(it["path"])) and not _same_file(it["path"], src):
                    raise Gone(f"source no longer exists: {src}")       # it has taken that one elsewhere, and this is the next one of its name
                mine = conn.execute("""INSERT INTO moving (what, from_path, to_path, item_id, suggestion_id, ref, batch, target, size)
                                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING *""",
                                    (what, src, dst, *(more.get(k) for k in ("item_id", "suggestion_id", "ref", "batch", "target", "size")))).fetchone()
                if _kept_moves(what, src, dst):
                    follow(conn, src, dst)
                if along:
                    along()
                conn.execute("SELECT pg_advisory_lock(%s, %s)", (LOCK, mine["id"]))
                _running[mine["id"]] = threading.get_ident()
    except BaseException:                       # nothing is noted then, and nothing held
        if held := cut or (mine["id"] if mine else 0):
            _release(conn, held)
        raise
    if mine:
        return dict(mine)
    if cut is None:
        # A big folder on its way to another drive has been at it for longer than that already: there's no use in waiting. But a
        # second, as it may be an old one that was cut short, and that recover() is just looking at once more
        long = (datetime.now(timezone.utc) - m["started_at"]).total_seconds() > TURN
        if time.monotonic() > until - (max(TURN - 1, 0) if long else 0):
            raise MoveError(BUSY)
        time.sleep(0.1)
    elif not _settle_it(conn, cut, now=True):
        passed.add(cut)
    return None


def _no_drive(conn, src: str, dst: str) -> MoveError | None:
    """Why something can't go to where nothing can go right now (storage.not_there): the original would go, and all there is of it would be
    out of sight as soon as the drive is back."""
    from . import storage
    if src.split("/")[0] == dst.split("/")[0] or not (why := storage.not_there(conn, dst)):
        return None
    return MoveError(why)


def _drives_there(conn, src: str, dst: str) -> None:
    """Refuses what goes to such a drive, or comes from one: when that folder isn't empty, as something was sent there meanwhile, what's in it
    can have the name of something on the drive, and all that's known about that would go along with it."""
    from . import storage

    def another(rel: str, size: int | None) -> bool:
        try:
            now = os.lstat(_full(rel)).st_size
        except OSError:                         # or none at all
            return True
        return size is not None and now != size
    if why := _no_drive(conn, src, dst):
        raise why
    if storage.away(conn, src):
        if any(another(r["path"], r["size"]) for r in conn.execute("SELECT path, size FROM items WHERE path = %s OR path LIKE %s", _at_or_in(src))):
            raise MoveError("The drive it's on isn't connected right now")


@contextmanager
def _noted(conn, what: str, src: str, to: str | Callable[[], str], unique: bool = True, check: Callable[[], Any] | None = None,
           along: Callable[[], Any] | None = None, **more: Any) -> Iterator[dict[str, Any]]:
    """Around a move: its turn, its place, and its note, which is gone by the end unless what it says isn't recorded."""
    passed: set[int] = set()
    until, sized = time.monotonic() + TURN, "size" in more
    while True:
        folder = os.path.isdir(_full(src))
        with on_its_way(src, to, folder) if what in IN_TURN else nullcontext() as place:
            if not (os.path.isdir if what in FOLDERS else os.path.lexists if what in ("restored", "undo") else os.path.isfile)(_full(src)):
                raise Gone(f"source no longer exists: {src}")
            if place is None:
                assert isinstance(to, str)
                place = os.path.relpath(_unique(_full(to)), config.DATA_ROOT) if unique else to
            elif not unique and place != to:
                assert isinstance(to, str)
                if not _respelled(_full(src), _full(to)):
                    raise Taken("there's already something with that name there")
                place = to
            _drives_there(conn, src, place)
            if check:
                check()
            if not (folder or sized):
                more["size"] = os.lstat(_full(src)).st_size                     # tells it from the next one of its name (_settle)
            m = _begin(conn, what, src, place, until, passed, more, along)
            if m:
                try:
                    yield m
                finally:
                    _release(conn, m["id"])
                return


def move(conn, src: str, to: str | Callable[[], str], what: str = "file", *, unique: bool = True, check: Callable[[], Any] | None = None,
         look: Callable[[str], Any] | None = None, along: Callable[[], Any] | None = None, **more: Any) -> str:
    """Move a file or a folder (paths in the main folder) and record it as `what` (DID). `to` is its new place, or a
    function that says it (on_its_way). When that's taken it gets (2), or with unique=False it's refused: Taken. `check` is
    asked in its turn, right before: it raises when this mustn't be done any more. So does `look` right after, with the new
    place: then it goes straight back. `along`: see _begin. More that goes into the note: item_id, suggestion_id, batch, `ref` (the move this
    undoes), `target` (the file that is to stay when this one is set aside because of it). Returns where it is now."""
    from . import scanner
    if isinstance(to, str):
        # A rule may name a folder in the main one by way of a volume that has that inside it. (Only the folder it goes into:
        # what's called as the main one is there can't be put in that one's place, and gets a name beside it)
        to = accounts.among_homes(posixpath.join(scanner.known_as(conn, posixpath.dirname(to)), posixpath.basename(to)))
    if what != "home":                          # that one is what the account's name says, also when it's a link
        if os.path.isdir(_full(src)) and not os.path.islink(_full(src)):
            src = _as_found(src)
        to = partial(_in_found, to) if callable(to) else _in_found(to)
    with _noted(conn, what, src, to, unique, check, along, **more) as m:
        began, failed = time.monotonic(), None
        try:
            # What's known goes first. Into the Trash: a scan that finds a file gone takes it off the index, and all that hangs on
            # it. (Out of there it went with the note: a scan that finds the file again leaves it to put_back then)
            if _trashed(m["to_path"]) and _kept_moves(what, src, m["to_path"]):
                keep(conn, src, m["to_path"])
            _go(conn, m, to, unique and what != "restored")
            if look:
                _looked(m, look)
        except BaseException as e:
            if not _left(src, m["to_path"]):
                if not _waits(m):               # else the note stays, for recover()
                    _call_off(conn, m)
                raise
            failed = e          # it went all the same: a network drive has done it and its answer got lost, or it can't go back
        # What people did meanwhile counts too, when all this took a while: a big folder's files are kept for seconds
        # before it goes, and one that's copied to another drive is on its way for longer
        if _record_surely(conn, m, failed is not None or time.monotonic() - began > 1):
            _after(conn, m)
        if failed is not None and not isinstance(failed, OSError):
            raise failed
        return m["to_path"]


def _go(conn, m: dict[str, Any], to: str | Callable[[], str], unique: bool = True) -> None:
    """The move itself. Something else may take the name at the last moment: then it's the next one that's free."""
    from . import storage
    src = _full(m["from_path"])
    if own.within(src) or own.within(_full(m["to_path"])) or own.holds(conn, m["from_path"]):
        raise MoveError(own.SAID)

    def sure() -> MoveError | None:             # it was pulled out right then: this is in the folder underneath
        with suppress(psycopg.Error):
            return _no_drive(conn, m["from_path"], m["to_path"])
        return None
    ask = [sure] if any(d["name"] == m["to_path"].split("/")[0] for d in storage.configured(conn)) else []       # only an added drive can be
    for _ in range(20):
        dst = _full(m["to_path"])
        make_dirs(os.path.dirname(dst), like=os.path.dirname(src) if m["what"] == "original" else None, made=m.setdefault("made", []))
        if _trashed(m["to_path"]):
            keep_shut(posixpath.dirname(m["to_path"]), posixpath.dirname(m["from_path"]))
        try:
            return _transfer(src, dst, _tmp(m, dst), *ask)
        except FileExistsError:
            if not unique:
                raise Taken("there's already something with that name there") from None
            want = _full(to() if callable(to) else to)
            place = os.path.relpath(_unique(want, True) if os.path.isdir(src) else _unique(want), config.DATA_ROOT)
            with conn.transaction():
                if _trashed(place):
                    follow(conn, m["to_path"], place)
                conn.execute("UPDATE moving SET to_path = %s WHERE id = %s", (place, m["id"]))
            m["to_path"] = place
        except FileNotFoundError:
            # The folder in the Trash it was to go into was empty, and has just been cleared away (files._drop_empty). Anywhere else
            # it may be the drive that's gone, after hours of copying: once more, it would all go to the folder underneath
            if not _trashed(m["to_path"]) or not os.path.lexists(src) or os.path.isdir(os.path.dirname(dst)):
                raise
    raise MoveError("couldn't find a free name there")


def _tmp(m: dict[str, Any], beside: str) -> str:
    return os.path.join(os.path.dirname(beside), f"{TMP}{m['id']}")


def _waits(m: dict[str, Any]) -> str | None:
    """Where it is when it has neither its old name nor its new one: only the spelling was to change, and that stopped half way
    (_respell). No list shows it there, and scans leave it out."""
    at = _tmp(m, _full(m["from_path"])) + BETWEEN
    return at if os.path.lexists(at) else None


def _looked(m: dict[str, Any], look: Callable[[str], Any]) -> None:
    """The look at what became of it. A MoveError from it says why the file can't stay in the Trash."""
    try:
        look(m["to_path"])
    except MoveError as why:
        src = _full(m["from_path"])
        try:
            _transfer(_full(m["to_path"]), src, _tmp(m, src))
        except (MoveError, OSError) as e:       # and is written down like every move, so that it can be put back by hand
            raise MoveError(f"{why}, and it couldn't be put back ({getattr(e, 'strerror', None) or e}). It's in the Trash: put it back from there") from e
        raise MoveError(f"{why}, so it was put straight back") from None


def _call_off(conn, m: dict[str, Any]) -> None:
    """It didn't move: what's kept about it is where it was, and the note goes. (Gone already? Then somebody has seen to all of that.)"""
    src, dst = m["from_path"], m["to_path"]
    known = _kept_moves(m["what"], src, dst)
    try:
        with conn.transaction():
            noted = _forget(conn, m)
            if noted and known and _kept_at(conn, dst):
                follow(conn, dst, src)
        if noted and known and _trashed(dst):
            put_back(conn, src)
    except psycopg.Error as e:
        log.warning("couldn't clear the note of a move that didn't happen: %s", e)      # recover() will
    _unmake(m)


def _unmake(m: dict[str, Any]) -> None:
    """The folders that were made for something (_go) go again when it didn't go there. Not one that something is in: another
    file may have come meanwhile. (One that's just on its way into it makes it again.)"""
    for d in reversed(m.get("made") or []):
        with suppress(OSError):
            os.rmdir(d)


def _forget(conn, m: dict[str, Any]) -> bool:
    """The note goes. Whether it was still there."""
    return bool(conn.execute("DELETE FROM moving WHERE id = %s RETURNING id", (m["id"],)).fetchone())


def _seen_to(conn, m: dict[str, Any]) -> bool:
    """This one's note is gone. Is there nothing left to record? The connection of who moves it was cut, and whoever needed one of the
    places next took it for a move that was cut short (_begin), or recover() did. Recorded then, it may have gone on from there: by what
    this one knows, its files would be looked for where they aren't any more, and what's known about them forgotten."""
    if m.get("cut") or str(m["id"]) in (db.get_state(conn, SETTLED) or "").split():
        return True
    # It was called off, as nothing had moved yet, or recorded in part. Has somebody gone on with it since? (Nobody begins to until this is recorded)
    conn.execute("SELECT pg_advisory_xact_lock(%s, 0)", (LOCK,))
    return not os.path.lexists(_full(m["to_path"])) or any(
        n["id"] > m["id"] and any(_meets(a, b) for a in (m["from_path"], m["to_path"]) for b in _places(n)) for n in _notes(conn))


def _record(conn, m: dict[str, Any], again: bool = False, part: bool = False) -> bool:
    """All that hangs on a move, in one go with the end of its note. What's known about something that went into the Trash
    is copied `again` when that may have changed meanwhile. `part`: it's in both places. A folder was copied whole, and only
    some of the originals are gone. False when somebody else has seen to it."""
    src, dst = m["from_path"], m["to_path"]
    with conn.transaction():
        # Not noted any more? What was recorded before may be only some of what there was to see, so it's done again, but not said twice
        # in History
        gone = not _forget(conn, m)
        if gone and _seen_to(conn, m):
            return False
        m.update(part=part, gone=gone, told=gone and bool(conn.execute("SELECT 1 FROM moves WHERE from_path = %s AND to_path = %s AND moved_at >= %s",
                                                            (src, dst, m["started_at"])).fetchone()))
        if _trashed(src) and _kept_moves(m["what"], src, dst) and _kept_at(conn, src):
            follow(conn, src, dst, gone)        # recover() saw it in the Trash still and called this off, and then it went all the same
        if os.path.isdir(_full(dst)):
            _others(conn, src, dst)
        if _trashed(dst) and m["what"] != "aside":
            keep(conn, src, dst, again=again or gone)
        DID[m["what"]](conn, m)
        if m.get("cut") and not part:
            conn.execute("INSERT INTO state (key, value) VALUES (%s, %s) ON CONFLICT (key) DO UPDATE SET value = right(state.value || ' ' || EXCLUDED.value, 1000)",
                         (SETTLED, str(m["id"])))
    return True


def _others(conn, old: str, new: str) -> None:
    """A folder has gone elsewhere, and with it a file whose own move into it, or within it, was cut short and can't be settled yet (_begin):
    its note says from here on where that is."""
    inside = _at_or_in(old)[1]
    for n in conn.execute("SELECT * FROM moving WHERE from_path LIKE %s OR to_path LIKE %s OR target LIKE %s", (inside,) * 3).fetchall():
        for col in ("from_path", "to_path", "target"):
            # Not what's still there, or there again. And a file's row doesn't go into the Trash, so where it was is as it was
            if (n[col] or "").startswith(old + "/") and not os.path.lexists(_full(n[col])) and not (col == "from_path" and _trashed(new)):
                conn.execute(f"UPDATE moving SET {col} = %s WHERE id = %s", (new + n[col][len(old):], n["id"]))


def _record_surely(conn, m: dict[str, Any], again: bool = False) -> bool:
    """The file has moved, so the record has to follow: a database that's just restarting gets a moment. (At once when only this
    connection was cut: the others take the move for one that was cut short.)"""
    for wait in (0, 1, 3, 10):
        try:
            return _record(conn, m, again)
        except (OperationalError, psycopg.IntegrityError) as e:     # or a row that came to its place at this very moment
            log.warning("couldn't record a move yet: %s", e)
            time.sleep(wait)
        try:
            with db.connect() as c:
                return _record(c, m, True)
        except (OperationalError, psycopg.IntegrityError):
            pass
    return _record(conn, m, again)                                          # still no: the note stays, for recover()


def _after(conn, m: dict[str, Any]) -> None:
    """What there is to do once a move is recorded."""
    from . import files
    if _trashed(m["from_path"]):
        files._drop_empty(conn, os.path.join(files._root(), m["from_path"]))
    if m["what"] == "home":
        _home_done(conn, m)
    if m["what"] in ("folder", "home", "filed", "unfiled"):
        config.refresh(conn, max_age=0)         # some settings name a folder: the one with all private folders in it, say (accounts.folder_moved)
    if m.get("back"):                           # not before the index has the new place: a row a scan made for such a file is on its way there too
        files._finish_soon()


# What a move means for all that's written down, by its kind: called in the transaction that ends its note.
def _item_at(conn, item_id: int | None, path: str) -> None:
    """The file's row follows it. A scan may have met the file at its new place already: that row goes, the one with your
    tags stays. seen_at says "touched just now": a scan that's under way would forget it otherwise (scanner.scan)."""
    if item_id is None:
        return
    was = conn.execute("SELECT path FROM items WHERE id = %s", (item_id,)).fetchone()
    conn.execute("DELETE FROM items WHERE path = %s AND id <> %s AND EXISTS (SELECT 1 FROM items WHERE id = %s)", (path, item_id, item_id))
    conn.execute(f"UPDATE items SET path = %s, name = %s, {NEW_ENDING}, seen_at = now(), updated_at = now() WHERE id = %s",
                 (path, os.path.basename(path), ending(path), ending(path), item_id))
    if was and was["path"] != path and conn.execute("SELECT 1 FROM shares WHERE path IN (%s, %s) LIMIT 1", (was["path"], path)).fetchone():
        accounts.shares_moved(conn, {was["path"]: path})


def _add_move(conn, m: dict[str, Any]) -> None:
    if not m["told"]:           # (a suggestion can have gone since, with a folder that was locked)
        conn.execute("""INSERT INTO moves (suggestion_id, item_id, from_path, to_path, batch)
                        VALUES ((SELECT id FROM suggestions WHERE id = %s), %s, %s, %s, %s)""",
                     (m["suggestion_id"], m["item_id"], m["from_path"], m["to_path"], m["batch"]))


def _undone(conn, m: dict[str, Any]) -> None:
    if m["ref"] is not None and not m["part"]:
        conn.execute("UPDATE moves SET undone_at = now() WHERE id = %s", (m["ref"],))


def _did_file(conn, m: dict[str, Any]) -> None:
    if _trashed(m["to_path"]):                  # with the folder it was filed into, before this could be recorded (_others): what's known about it is kept there
        conn.execute("DELETE FROM items WHERE id = %s", (m["item_id"],))
    else:
        # One that's only just back from the Trash may have been moved by the row that a scan had made for it. What's known about it
        # goes along, whether that still waits to be put back into the index or has taken the place of that row a moment ago
        m["back"] = follow(conn, m["from_path"], m["to_path"], m["gone"])
        if not m["told"] and not conn.execute("SELECT 1 FROM items WHERE id = %s", (m["item_id"],)).fetchone():
            if it := conn.execute("SELECT id FROM items WHERE path = %s", (m["from_path"],)).fetchone():
                m["item_id"] = it["id"]
        _item_at(conn, m["item_id"], m["to_path"])
    if m["suggestion_id"] is not None:
        conn.execute("UPDATE suggestions SET status='approved', to_path=%s, error=NULL, decided_at=now() WHERE id=%s", (m["to_path"], m["suggestion_id"]))
    _add_move(conn, m)


def _rows_follow(conn, old: str, new: str, went: list[int] | None = None) -> None:
    """The files of a folder that's elsewhere now are there in the index too, keeping their ids (and everything linked): all, or those that `went`."""
    conn.execute("UPDATE items SET path = %s || substr(path, %s), seen_at = now(), updated_at = now() WHERE path LIKE %s AND (%s::bigint[] IS NULL OR id = ANY(%s))",
                 (new, len(old) + 1, _at_or_in(old)[1], went, went))


def move_rows(conn, old: str, new: str) -> int:
    """A folder has another name since a backup (movein.folder): its files go by that in the index. So do those only just back from the
    Trash that aren't in there again yet, how many this returns, and what was being moved in the middle of that backup."""
    waiting = follow(conn, old, new)
    _rows_follow(conn, old, new)
    for col in ("from_path", "to_path", "target"):      # (the old name of a private folder is what that note is there to say: _home_done)
        conn.execute(f"UPDATE moving SET {col} = %s || substr({col}, %s) WHERE ({col} = %s OR {col} LIKE %s) AND NOT (what = 'renamed' AND %s)",
                     (new, len(old) + 1, *_at_or_in(old), col == "from_path"))
    return waiting


def _went(conn, m: dict[str, Any]) -> list[int]:
    """The rows of what went: of a file, or of those in a folder. Not of the files that are where the folder was: what came into it
    while it was copied to another drive, or into one that was made by its name right after it had gone. When only a `part`
    of the originals had gone, also not of those whose original is there. And only of those that are at the new place when the drive was
    pulled out right then, or when they may have gone elsewhere before, with a move that was cut short and can't be settled yet: that one
    looks for them where they were. This is looked at once, and the record changes these rows and no others."""
    from . import storage
    old, new = m["from_path"], m["to_path"]
    rows = conn.execute("SELECT id, path FROM items WHERE path = %s OR path LIKE %s", _at_or_in(old)).fetchall()
    here, there = (lambda p: os.path.lexists(_full(p))), (lambda p: os.path.lexists(_full(new + p[len(old):])))
    away, before = storage.away(conn, old), [n["from_path"] for n in _notes(conn)]
    rows = [r for r in rows if not (away or any(r["path"] == p or r["path"].startswith(p + "/") for p in before)) or there(r["path"])]
    if os.path.lexists(_full(old)):
        rows = [r for r in rows if r["path"] == old or not here(r["path"]) or there(r["path"]) and not m["part"]]
    return [r["id"] for r in rows]


def _did_folder(conn, m: dict[str, Any]) -> None:
    old, new = m["from_path"], m["to_path"]
    m["back"] = follow(conn, old, new, m["gone"])       # first: one that's being put back into the index right now is waited for with that
    went = _went(conn, m)
    # A scan may have met the files at the new place already
    conn.execute("DELETE FROM items d WHERE d.path LIKE %s AND EXISTS (SELECT 1 FROM items i WHERE i.path = %s || substr(d.path, %s) AND i.id = ANY(%s))",
                 (_at_or_in(new)[1], old, len(new) + 1, went))
    _rows_follow(conn, old, new, went)
    if m["what"] != "home":                     # (recorded a second time: what points to the new place by now went along the first)
        accounts.folder_moved(conn, {old: new}, fresh=not m["gone"])


def _did_filed(conn, m: dict[str, Any]) -> None:
    """A folder that Review filed. The suggestion goes first: what else waits for files in there follows the folder, and that one stays."""
    if not m["part"]:
        conn.execute("UPDATE suggestions SET status='approved', to_path=%s, error=NULL, decided_at=now() WHERE id=%s", (m["to_path"], m["suggestion_id"]))
    _did_folder(conn, m)
    if not m["told"]:
        conn.execute("""INSERT INTO moves (suggestion_id, from_path, to_path, folder)
                        VALUES ((SELECT id FROM suggestions WHERE id = %s), %s, %s, true)""", (m["suggestion_id"], m["from_path"], m["to_path"]))


def _did_unfiled(conn, m: dict[str, Any]) -> None:
    _did_folder(conn, m)
    _undone(conn, m)


def _did_home(conn, m: dict[str, Any]) -> None:
    """An account's own folder has its new name. More than the index goes by that, and it isn't lost either when this ends here."""
    _did_folder(conn, m)
    if not m["gone"]:
        conn.execute("INSERT INTO moving (what, from_path, to_path) VALUES ('renamed', %s, %s)", (m["from_path"], m["to_path"]))


def _home_done(conn, m: dict[str, Any]) -> None:
    """Once: by who gave the folder its name, or by whoever came across the note that says this is left to do."""
    ends = m["from_path"], m["to_path"]
    with conn.transaction():
        if conn.execute("DELETE FROM moving WHERE what = 'renamed' AND from_path = %s AND to_path = %s RETURNING id", ends).fetchone():
            accounts._home_renamed(conn, *ends)


def _unlist(conn, m: dict[str, Any]) -> None:
    """What was there, a file or a folder with all that's in it, is in the Trash now, where nothing is listed: the rows of what
    `_went` go, and what was known about it is kept (keep)."""
    old, new, went = m["from_path"], m["to_path"], _went(conn, m)
    with suppress(psycopg.Error), conn.transaction():           # all of them were kept before it went: what's still on the list is about nothing in there
        conn.execute("DELETE FROM trash_kept k USING items i WHERE i.id = k.item_id AND (k.path = %s OR k.path LIKE %s) AND i.id <> ALL(%s)", (*_at_or_in(new), went))
    conn.execute("DELETE FROM items WHERE (path = %s OR path LIKE %s) AND id = ANY(%s)", (*_at_or_in(old), went))


def _did_trash(conn, m: dict[str, Any]) -> None:
    """The line in History is also what says that a folder went into the Trash whole: without it, it would be emptied file by
    file, by dates from long before it was deleted."""
    _add_move(conn, m)
    _unlist(conn, m)
    _undone(conn, m)


def _did_aside(conn, m: dict[str, Any]) -> None:
    """The searchable copy of a scan goes, as its original comes back. Its row stays, for that one (_did_unconvert)."""
    _add_move(conn, m)
    forget_kept(conn, m["to_path"])             # what's still kept at that place is about something long gone


def _did_restored(conn, m: dict[str, Any]) -> None:
    if m["part"]:
        _keep_split(conn, m)
    else:
        _add_move(conn, m)


def _did_undo(conn, m: dict[str, Any]) -> None:
    """It's back where it was. What comes out of the Trash this way is put back into the index next (undo, put_back)."""
    old, new = m["from_path"], m["to_path"]
    if _trashed(new):
        # A whole folder, at the place it had in the Trash: the row of the move that took it there first still says that it's
        # one thing, and where it was. But something else has been at that place since, or a folder it's in: that row would
        # say where this one was, and whose it is. So it gets one of its own that says it
        ways = [new[:i] for i, ch in enumerate(new) if ch == "/"] + [new]
        conn.execute("""INSERT INTO moves (item_id, from_path, to_path) SELECT NULL, from_path, to_path FROM moves WHERE id =
                            (SELECT max(id) FROM moves WHERE to_path = %s AND id < %s)
                        AND EXISTS (SELECT 1 FROM moves WHERE to_path = ANY(%s) AND id > %s)
                        AND EXISTS (SELECT 1 FROM moves WHERE id = %s AND undone_at IS NULL)""", (new, m["ref"], ways, m["ref"], m["ref"]))
        _unlist(conn, m)
    elif _trashed(old):
        if m["part"]:
            _keep_split(conn, m)
    else:
        m["back"] = follow(conn, old, new, m["gone"])       # as in _did_file
        if it := conn.execute("SELECT id FROM items WHERE path = %s", (old,)).fetchone():
            _item_at(conn, it["id"], new)
    _undone(conn, m)


def _did_original(conn, m: dict[str, Any]) -> None:
    """A scan was made searchable. What was known about it is about the searchable copy from here on."""
    from . import intake
    rel, st = m["target"], os.stat(_full(m["target"]))
    it = conn.execute("SELECT id FROM items WHERE path = ANY(%s) ORDER BY path = %s DESC LIMIT 1", ([m["from_path"], rel], m["from_path"])).fetchone()
    if it:
        _item_at(conn, it["id"], rel)
        conn.execute("""UPDATE items SET size=%s, mtime=%s, hash=NULL, status='new', ocr_state='done', ocr_error=NULL, ocr_source=NULL WHERE id=%s""",
                     (st.st_size, datetime.fromtimestamp(st.st_mtime, timezone.utc), it["id"]))
    conn.execute("INSERT INTO conversions (item_id, path, original, size) VALUES (%s, %s, %s, %s)", (it and it["id"], rel, m["to_path"], st.st_size))
    intake._remember(conn, rel, "converted")


def _did_unconvert(conn, m: dict[str, Any]) -> None:
    """The original of a searchable copy is back (intake.restore)."""
    from . import intake, scanner
    rel, iid, st = m["to_path"], m["item_id"], os.stat(_full(m["to_path"]))
    if iid is None and m["size"] is None:       # OneNAS 0.26 wrote neither down: the row is the one its copy has
        copy = conn.execute("SELECT item_id FROM conversions WHERE id = %s", (m["ref"],)).fetchone()
        iid = copy and copy["item_id"]
    if iid is None:
        iid = scanner.index_one(conn, rel)
    else:
        _item_at(conn, iid, rel)
    conn.execute("UPDATE items SET ext=%s, size=%s, mtime=%s, hash=NULL, status='new', ocr_state='skipped' WHERE id=%s",
                 (ending(rel), st.st_size, datetime.fromtimestamp(st.st_mtime, timezone.utc), iid))
    conn.execute("UPDATE conversions SET restored_at=now() WHERE id=%s", (m["ref"],))
    intake._remember(conn, rel, "put back")     # in the inbox it would be a new scan, and made searchable again


DID: dict[str, Callable[[Any, dict[str, Any]], None]] = {
    "file": _did_file, "folder": _did_folder, "home": _did_home, "filed": _did_filed, "unfiled": _did_unfiled, "trash": _did_trash, "folder_trash": _did_trash, "aside": _did_aside,
    "restored": _did_restored, "undo": _did_undo, "original": _did_original, "unconvert": _did_unconvert}


@contextmanager
def set_aside(conn, src_rel: str, dst_rel: str, target_rel: str, size: int | None = None) -> Iterator[dict[str, Any]]:
    """Put an original out of the way while its replacement, of that size, goes to target_rel. If that doesn't happen, here or
    in a crash, the original goes back. Gives the note: "to_path" is where the original is, "target" where its replacement
    is, for who gave it another name to say, and once it's over "back" says where the original went back to, or "stuck" why
    it couldn't (recover tries again)."""
    with _noted(conn, "original", src_rel, dst_rel, target=target_rel, size=size) as m:
        try:
            try:
                _go(conn, m, dst_rel)
            except OSError:
                if not _left(src_rel, m["to_path"]):
                    raise
            yield m
        except BaseException:
            try:
                _go_back(conn, m)
            except (MoveError, OSError, psycopg.Error) as e:
                m["stuck"] = getattr(e, "strerror", None) or str(e)
                log.warning("%s is in %s now, and couldn't be put back: %s", src_rel, m["to_path"], e)
            raise
        _record_surely(conn, m)


def _go_back(conn, m: dict[str, Any]) -> None:
    """An original goes back to its place, with its row, or beside it when another file has its name by now: a scanner that
    names every scan the same has put the next one there."""
    here, back = _full(m["to_path"]), _full(m["from_path"])
    while os.path.lexists(here):                                # else it never went
        _drives_there(conn, m["to_path"], m["from_path"])
        back = _unique(_full(m["from_path"]))
        make_dirs(os.path.dirname(back))
        with suppress(FileExistsError):                         # the next name, then
            _transfer(here, back, _tmp(m, back))
            break
    m["back"] = os.path.relpath(back, config.DATA_ROOT)
    with conn.transaction():
        if it := conn.execute("SELECT id FROM items WHERE path = %s", (m["from_path"],)).fetchone():
            _item_at(conn, it["id"], m["back"])                 # also when that's its old place: it was away for a moment
        _forget(conn, m)
    _unmake(m)


def unconvert(conn, original: str, to: str, conv_id: int, item_id: int | None, copy: str | None) -> str:
    """The original of a searchable copy goes back, to `to`, and the copy into the Trash. Noted as one: neither is without
    the other when this is cut short in between. `item_id` is the row that's the original's from here on, None when it's to
    be a file of its own. `copy` is where the copy is, None when it isn't there any more. Returns where the original is."""
    with _noted(conn, "unconvert", original, to, False, item_id=item_id, ref=conv_id, target=copy) as m:
        put = None
        try:
            if copy:
                put = move(conn, copy, lambda: trash_place(conn, copy), "aside")
            _go(conn, m, to)
        except BaseException:
            if not _left(original, m["to_path"]):
                if put:                         # its original can't come (no room there): the copy comes back
                    undo(conn, conn.execute("SELECT max(id) AS id FROM moves WHERE to_path = %s", (put,)).fetchone()["id"])
                _call_off(conn, m)
                raise
        _record_surely(conn, m)
        return m["to_path"]


# ---------------------------------------------------------------- after a crash
def _ends(m: dict[str, Any], off: set[str]) -> tuple[bool, bool]:
    """Is it at its old place, and at its new one? As far as that can be seen: not on a drive that's `off`."""
    old, new = m["from_path"], m["to_path"]
    src, dst = _full(old), _full(new)
    if _respelled(src, dst) or _respelled(dst, src):        # Ann, that was to be ann: it's there by both names, and has one of them
        return _respelled(src, dst), _respelled(dst, src)
    return old not in off and os.path.lexists(src), new not in off and os.path.lexists(dst)


def _keep_split(conn, m: dict[str, Any]) -> None:
    """Something was on its way out of the Trash, and is in both places. What's known about a file goes with the one outside,
    which is all of it (_transfer), but not with another one of that name: then it's still about the one in the Trash."""
    old, new = m["from_path"], m["to_path"]
    for r in conn.execute("SELECT path FROM trash_kept WHERE path = %s OR path LIKE %s", _at_or_in(new)).fetchall():
        was = old + r["path"][len(new):]
        if os.path.lexists(_full(was)) and not _alike(_full(was), _full(r["path"])):
            conn.execute("UPDATE trash_kept SET path = %s WHERE path = %s", (was, r["path"]))


def _made(m: dict[str, Any], here: bool) -> str | None:
    """Where the replacement of an original is that went out of its way: at the note's target, or beside that when something
    else had the name (place). It's known by its size. Without one (OneNAS 0.23.18 wrote none down) it's what is there, if
    that isn't the original itself."""
    base, ext = os.path.splitext(m["target"])
    for rel in (m["target"], *(f"{base} ({n}){ext}" for n in range(2, 10))):
        full = _full(rel)
        if not os.path.isfile(full):
            return None
        if m["size"] is None:
            return rel if not here or rel == m["from_path"] and _digest(full) != _digest(_full(m["to_path"])) else None
        if os.path.getsize(full) == m["size"] and not (rel == m["from_path"] and _alike(full, _full(m["to_path"]))):
            return rel
    return None


def _settle_original(conn, m: dict[str, Any], here: bool, there: bool) -> str:
    src, dst = m["from_path"], m["to_path"]
    if there and (made := _made(m, here)):
        m["target"] = made
        if not _record(conn, m):
            return ""
        return f"Recorded that {made} was made searchable; its original is {dst}"
    if there and not (here and _alike(_full(src), _full(dst))):
        _go_back(conn, m)
        conn.execute("UPDATE items SET ocr_error = 'its searchable copy couldn''t be saved' WHERE path = %s AND strpos(ocr_error, %s) > 0", (m["back"], dst))
        return f"Put {src} back{'' if m['back'] == src else ' as ' + posixpath.basename(m['back'])}: making it searchable was cut short"
    _forget(conn, m)
    if here and not there:
        return ""
    return f"Making {src} searchable was cut short. " + ("Both it and its original were left alone" if here else "It's missing")


def _settle_name(conn, m: dict[str, Any], at: str) -> str:
    """Something that's still in between two spellings of its name gets the new one, or one beside that when something else
    has it by now."""
    want = _full(m["to_path"])
    if m["what"] == "home":
        with suppress(OSError):                 # an empty one, made for the account when it had none
            os.rmdir(want)
    place = _unique(want, os.path.isdir(at))
    _rename(at, place)
    m["to_path"] = os.path.relpath(place, config.DATA_ROOT)
    if not _record(conn, m, True):
        return ""
    _after(conn, m)
    return f"Recorded a move that was cut short: {m['from_path']} to {m['to_path']}"


def _one_drive(src: str, dst: str) -> bool:
    """Are both on the same drive? Nothing is copied then, and a file that has its new place is gone from the old one."""
    a, b = (os.stat(os.path.dirname(_full(p))).st_dev for p in (src, dst))
    return a == b


def _main_away(conn, m: dict[str, Any]) -> bool:
    """Had it to do with the main folder, and isn't that there at all? After a power cut a NAS may have an empty one in its place: an
    encrypted folder is only opened when somebody has typed its password. What was being moved isn't missing then."""
    from . import scanner, storage
    drives = {d["name"] for d in storage.configured(conn)}
    if all(p.split("/")[0] in drives for p in (m["from_path"], m["to_path"])):
        return False
    return drives | scanner.ALWAYS_SKIP >= set(os.listdir(config.DATA_ROOT)) or not scanner.main_there(conn)


def _some_gone(conn, folder: str) -> bool:
    """Isn't all of it there any more? After it was copied to another drive, the files go one by one."""
    return any(not os.path.lexists(_full(r["path"])) for r in conn.execute("SELECT path FROM items WHERE path LIKE %s", (_at_or_in(folder)[1],)))


def _settle(conn, m: dict[str, Any], away: set[str], now: bool) -> str | None:
    """One move that was cut short. Only what's plain from the disk is acted on; no file of yours is removed. What to say of
    it, "" when nothing had happened. None when it has to wait: it had to do with a drive that's away, or with the main folder
    itself, and isn't plainly at its new place. (`now`: somebody needs its old place, and it's still there, all of it.)"""
    what, src, dst = m["what"], m["from_path"], m["to_path"]
    names = f"{src} to {dst}"
    if what == "renamed":
        _home_done(conn, m)
        return f"Finished the new name of a private folder: {names}"
    if at := _waits(m):
        return _settle_name(conn, m, at)
    off = {p for p in _places(m) if p.split("/")[0] in away}
    here, there = _ends(m, off)
    if not here and not there and _main_away(conn, m):
        return None
    if off and (what in ("original", "unconvert") or not (there or now and here and not _some_gone(conn, src))):
        return None
    for end in (src, dst):
        _discard(_tmp(m, _full(end)))
    if what == "original":
        return _settle_original(conn, m, here, there)
    if here and there and m["size"] is not None and os.lstat(_full(dst)).st_size == m["size"] != os.lstat(_full(src)).st_size and _one_drive(src, dst):
        here = False                            # a scanner calls each of its files the same: this is the next one
    if what == "home" and here and there:
        with suppress(OSError):                 # an empty one, made for the account when it was there again under its new name
            os.rmdir(_full(dst))
            there = False
    if what == "unconvert" and here and there:
        if _alike(_full(src), _full(dst)):
            here = False                        # it's back, all of it, and the one in _originals just hadn't gone yet
        elif dst == m["target"]:
            there = False                       # that's its searchable copy
    if here and there and os.path.isdir(_full(src)) and not os.path.islink(_full(src)) and not _stamps(_full(src), True):
        _clear(_full(src), _full(dst))          # its files had all gone, and only the empty folders hadn't yet
        here = os.path.lexists(_full(src))
    # The account has its new name already, or the copy is out of its original's place: this is what was left to do
    if here and (what == "home" and not there or what == "unconvert" and m["target"] and not os.path.lexists(_full(m["target"]))):
        _go(conn, m, dst, what != "home")
        here, there = False, True
    if there and not here:
        if what == "trash" and m["target"] and m["target"] not in off and not os.path.lexists(_full(m["target"])):
            _transfer(_full(dst), _full(src), _tmp(m, _full(src)))
            _call_off(conn, m)
            return f"Put {src} back: {m['target']}, which was to stay, isn't there"
        if not _record(conn, m, True):
            return ""                           # who moved it was only without a connection for a moment
        _after(conn, m)
        return f"Recorded a move that was cut short: {names}"
    if here and there:
        if os.path.isdir(_full(dst)) or _trashed(src):
            if not _record(conn, m, True, part=True):
                return ""
            _after(conn, m)
        else:
            _call_off(conn, m)
        return f"A move was cut short: {names}. Both are there, and were left alone"
    if here:
        _call_off(conn, m)
        return ""
    _forget(conn, m)
    return f"A move was cut short: {names}. Neither is there"


def _settle_it(conn, note: int, now: bool = False) -> bool:
    """Settle a move that was cut short, say so, and let go of it (_hold). Whether that could be done."""
    from . import activity, storage
    m = None
    try:
        m = conn.execute("SELECT * FROM moving WHERE id = %s", (note,)).fetchone()
        if not m:                               # it was finished while we looked
            return True
        if db.get_state(conn, "move_waiting") == "1":                       # just restored: your files may not be here yet
            return False
        said = _settle(conn, dict(m, cut=True), {*storage.offline(conn), *storage.cant_tell(conn)}, now)
        if said:
            log.warning("%s", said)
            activity.log("move", said, conn=conn, who="")
        return said is not None
    except (OSError, MoveError, psycopg.Error) as e:
        log.warning("couldn't settle an unfinished move (%s to %s): %s", m and m["from_path"], m and m["to_path"], e)
        return False
    finally:
        _release(conn, note)


def recover(conn) -> int:
    """Settle the moves a crash or a power cut left unfinished. Not those still running, here or in the other container (they
    hold their lock), nor those with a drive that isn't there now: they wait for it. How many it settled."""
    n = sum(_hold(conn, m["id"]) and _settle_it(conn, m["id"]) for m in _notes(conn))
    if n:
        db.set_state(conn, "scan_requested", "1")
    return n


# ---------------------------------------------------------------- suggestions, and undo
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
    if s["folder"]:
        return _approve_folder(conn, s, target)
    if s["current_path"] != s["from_path"]:
        raise MoveError("file has moved since this suggestion was made")
    # Said before anything is tried, so the suggestion goes on waiting: move would find the name taken,
    # by the file itself, and rename it to "name (2)"
    if _same_file(s["from_path"], target):
        raise MoveError("the file is already there")
    from . import livephoto
    _drives_there(conn, s["from_path"], _in_found(target))
    try:
        return move(conn, s["from_path"], livephoto.place(s["from_path"], target), item_id=s["item_id"], suggestion_id=suggestion_id)
    except Exception as e:
        if str(e) != BUSY:                      # that's no reason not to be asked again
            conn.execute("UPDATE suggestions SET status='failed', error=%s, decided_at=now() WHERE id=%s AND status='pending'",
                         (str(e)[:500], suggestion_id))
        raise


def _approve_folder(conn, s: dict[str, Any], target: str) -> str:
    """A whole folder, as when it's moved in Browse: not one with a locked folder in it, or somebody's own."""
    from fastapi import HTTPException

    from . import files
    src = s["from_path"]
    if not s["current_path"].startswith(src + "/"):
        raise MoveError("the folder has moved since this suggestion was made")
    if _same_file(src, target):
        raise MoveError("the folder is already there")
    if target.startswith(src + "/"):
        raise MoveError("can't move a folder into itself")

    def check() -> None:
        try:
            files._still(conn, src, full, posixpath.dirname(target))
        except HTTPException as e:
            raise MoveError(str(e.detail)) from None
    try:
        try:
            full = files._abs(src)[1]
        except HTTPException as e:
            raise MoveError(str(e.detail)) from None
        _drives_there(conn, src, _in_found(target))
        final = move(conn, src, target, "filed", suggestion_id=s["id"], check=check)
    except Exception as e:
        if str(e) != BUSY:
            conn.execute("UPDATE suggestions SET status='failed', error=%s, decided_at=now() WHERE id=%s AND status='pending'", (str(e)[:500], s["id"]))
        raise
    files._rescan(conn)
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
    dst = m["from_path"]
    _not_locked(conn, m)
    src = _listed_as(conn, m["item_id"], m["to_path"])
    if os.path.exists(_full(dst)):
        if not _respelled(_full(src), _full(_in_found(dst))):       # plan.pdf is Plan.pdf itself, to some disks
            raise MoveError("something already exists at the original location")
    whole = _whole_folder(conn, m)
    if _trashed(dst) and not whole:             # it was put back from the Trash: it goes there again as anything does
        went = conn.execute("SELECT item_id FROM moves WHERE to_path=%s AND id<%s ORDER BY id DESC LIMIT 1", (dst, move_id)).fetchone()
        item = went and went["item_id"]
        return trash(conn, _listed_as(conn, item, src), item, ref=move_id, check=lambda: _not_locked(conn, m))
    _undoable(conn, m, whole)
    try:
        final = move(conn, src, dst, "unfiled" if m["folder"] else "undo", unique=False, ref=move_id, check=lambda: _undoable(conn, m, whole))        # still, if it had to wait
    except Taken:                               # by now, if this had to wait for somebody else
        raise MoveError("something already exists at the original location") from None
    if not _trashed(dst):
        # What's known about a big folder's files comes after the answer, as when it's put back from the Trash page
        put_back(conn, final, time.monotonic() + files.WAIT)
        if waiting(conn, final):
            files._finish_soon()
        if _trashed(src):
            _list_again(conn, final)
    return final


def _not_locked(conn, m) -> None:
    """OneNAS moves nothing in a locked folder. So Undo takes nothing out of one, also when the move `m` took it there before
    that was locked, and puts nothing into one. Only what's in the Trash goes back to where it was, as from the Trash page.
    Asked before anything else: any other answer says something about what's in there."""
    from . import files, locked
    shut = [] if _trashed(m["to_path"]) else locked.folders(conn)
    if shut and any(locked.is_locked(conn, at, shut) for rel in (m["to_path"], m["from_path"]) for at in (rel, files._leads(rel, shut))):
        raise MoveError("That's in a locked folder")


def _undoable(conn, m, whole: bool) -> None:
    """Is it still what the move `m` took there, and may it go back? Not out of a locked folder or into one (_not_locked). A
    folder like from Browse: not one that Browse and the Trash wouldn't take along: everybody's private folders, an account's
    own, one with a locked folder inside. Nor onto a drive that isn't there right now: what's put into the empty folder it
    leaves on the NAS is out of sight as soon as the drive is back."""
    from fastapi import HTTPException
    from . import files, locked, storage
    src, dst = m["to_path"], m["from_path"]
    _not_locked(conn, m)
    # Undo takes out of the Trash what this move took there, not what came to its place since from another folder. That
    # one goes back where it was itself, and may be somebody's whom this account sees nothing of
    if _trashed(src) and files._was_in(conn, src) != safe_rel(dst, exact=True):
        raise MoveError("it isn't in the Trash any more")
    if not (os.path.isdir if whole else os.path.isfile)(_full(src)):
        raise Gone(f"source no longer exists: {src}")
    if not whole:
        if not _trashed(src) and _elsewhere(conn, m["item_id"], src):
            raise Gone("that file has been moved or renamed since, and another one has its name there now")
        return
    # Another folder may have that name by now. (What was in this one tells, as far as it's known still)
    if m["folder"] and conn.execute("""SELECT 1 FROM suggestions s JOIN items i ON i.id = s.item_id
                                       WHERE s.id = %s AND NOT starts_with(i.path, %s || '/')""", (m["suggestion_id"], src)).fetchone():
        raise Gone("that folder, or what was in it, has been moved or renamed since")
    if locked.is_locked(conn, dst, storage.offline(conn)):
        raise MoveError("The drive it was on isn't connected right now")
    try:
        if _trashed(src):
            files._was_seen(src)
        else:
            files._whole(conn, src)
    except HTTPException as e:
        raise MoveError(e.detail) from None


def _listed_as(conn, item_id: int | None, rel: str) -> str:
    """The path that OneNAS knows this file by now, when `rel` leads to it too: a disk that doesn't tell capitals apart has it by the name
    it had before it or its folder got others."""
    it = conn.execute("SELECT path FROM items WHERE id = %s", (item_id,)).fetchone()
    return it["path"] if it and _same_file(it["path"], rel) else rel


def _elsewhere(conn, item_id: int | None, rel: str) -> bool:
    """Is this file in another place by now, as far as OneNAS knows, in the Trash maybe? Then what's at `rel` is the next one that got
    the name: a scanner calls every scan the same."""
    at = [r["path"] for r in conn.execute(f"""SELECT path FROM items WHERE id = %(id)s UNION ALL
                                              SELECT path FROM trash_kept WHERE item_id = %(id)s AND starts_with(path, '{QUARANTINE}/')""", {"id": item_id})]
    return not any(_same_file(p, rel) for p in at) and any(os.path.lexists(_full(p)) for p in at)


def _trashed(rel):
    return rel.startswith(QUARANTINE + "/")


def _whole_folder(conn, m):
    """Did this move take a whole folder to the Trash, or put one back from there, or file one? No other move of a folder
    is recorded, and such a row names no file. The row of a file put back names none either, so what a
    put-back was is told by the move that had taken it to the Trash.
    This has to be sure. A folder that has taken a file's place since is somebody's own, and stays. And a
    folder the Trash has no such move of is listed there file by file, each emptied by its own old date."""
    if m["item_id"] is not None or not os.path.isdir(os.path.join(config.DATA_ROOT, m["to_path"])):
        return False
    if m["folder"]:                             # filed by Review, with all that's in it (_did_filed)
        return True
    if _trashed(m["to_path"]):
        return True
    went = conn.execute("SELECT item_id FROM moves WHERE to_path=%s AND id<%s ORDER BY id DESC LIMIT 1",
                        (m["from_path"], m["id"])).fetchone()
    return went is not None and went["item_id"] is None


def _list_again(conn, rel):
    """What was in the Trash is back at `rel`. What was known about it is in the index again, or about
    to be (put_back). What isn't known (it went in before OneNAS kept that, or was never listed) is listed as
    new, and now, not when the next scan comes round: a file here, the files of a folder by a scan that's
    asked for. Not a file where scans don't look any more: a folder may have been locked, or left out in
    Settings, since. Nor one whose row still waits to be put back: that one comes as it was, with the mark
    that says it's sensitive, as scans leave it to that too."""
    from . import files, scanner
    if os.path.isdir(_full(rel)):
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
    _not_locked(conn, s)        # nor does anything wait in Review to go into a locked folder, or it would be named there (locked.forget)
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
        elif not conn.execute("SELECT 1 FROM items WHERE id=%s AND (path=%s OR %s AND starts_with(path, %s || '/'))",
                              (s["item_id"], s["from_path"], s["folder"], s["from_path"])).fetchone():
            raise MoveError("the file isn't where it was before this move any more")
    conn.execute("UPDATE suggestions SET status='pending', decided_at=NULL, error=NULL, from_path=%s WHERE id=%s",
                 (from_path, suggestion_id))
    return what


# ---------------------------------------------------------------- the Trash
QUARANTINE = "_to_delete"
# Every move there was, and as the last ones those that are written down and not recorded yet. What OneNAS was stopped in the
# middle of may be in the Trash already, and is there what it will be when that's settled. (In a query, in place of "moves".)
MOVED = """(SELECT id, from_path, to_path, moved_at, undone_at FROM moves
            UNION ALL SELECT 4611686018427387904 + id, from_path, to_path, started_at, NULL FROM moving) AS moved"""


def _text(places):
    """Without the names from the disk that have bytes in them that aren't text: the database can't hold one, or be
    asked about it."""
    return [p for p in places if p == p.encode("utf-8", "ignore").decode()]


def moved_to(conn, places):
    """Which of these places something was moved to at some time, whether it's still there or not."""
    return {r["to_path"] for r in conn.execute(f"SELECT to_path FROM {MOVED} WHERE to_path = ANY(%s)", (_text(places),))}


def came_to(conn, places):
    """When something was last moved to each of these places, unless a move has taken it away again since."""
    places = _text(places)
    left = {r["from_path"]: r["id"] for r in conn.execute(
        f"SELECT from_path, max(id) AS id FROM {MOVED} WHERE from_path = ANY(%s) AND undone_at IS NULL GROUP BY 1", (places,))}
    last = conn.execute(f"SELECT DISTINCT ON (to_path) id, to_path, moved_at, undone_at FROM {MOVED} WHERE to_path = ANY(%s) ORDER BY to_path, id DESC",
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
        n, here = 1, _spelled(place, part)
        full = os.path.join(config.DATA_ROOT, here)
        while moved_to(conn, [here]) or (os.path.lexists(full) and not os.path.isdir(full)):      # or a file has that name
            n += 1
            here = _spelled(place, f"{cut(part, NAME_BYTES)} ({n})")
            full = os.path.join(config.DATA_ROOT, here)
        place = here
    return posixpath.join(place, posixpath.basename(rel))


def trash(conn, rel, item_id=None, look=None, stays=None, ref=None, check=None):
    """Move a file into the Trash, with a row in moves that says where it was. Undoable from History; never deletes.
    What's known about it waits there with it, and its row leaves the index: the scanner skips _to_delete, so it
    would drop out at the next scan. `look`, when given, is called with its new place before anything is recorded: a
    MoveError from it says why the file can't stay there, and it goes straight back. `stays` is the file that this one
    goes for, a copy of it: should that turn out to be gone too when this was cut short, this one comes back. `check` and
    `ref` are move's."""
    return move(conn, rel, lambda: trash_place(conn, rel), "trash", check=check, look=look, item_id=item_id, target=stays, ref=ref)


def quarantine(conn, item_id, look=None, stays=None):
    """Move an indexed file into the Trash."""
    it = conn.execute("SELECT id, path FROM items WHERE id=%s", (item_id,)).fetchone()
    if not it:
        raise MoveError("no such file")
    return trash(conn, it["path"], it["id"], look, stays)


# A file in the Trash isn't in the index: nothing lists, finds or counts it. What OneNAS knows about it waits in
# trash_kept, by its place in the Trash, and comes back with it: its row, those of every table the database clears when
# a file's row goes (albums, reminders, the people in it, its earlier versions, what an add-on noted), and which rows
# elsewhere pointed to it. None of this may stand in the file's way. When something can't be kept or put back the log
# says so, and the file comes back as one OneNAS has never seen: the next scan finds it.
#
# What's kept goes where its file goes (follow), and while that's on its way a note says so (_begin): what's kept is ahead
# of it then. A place outside the Trash means that the file is back there, and that its row still has to go back into the
# index. For thousands of photos that takes minutes, and the folder can be moved,
# or trashed again, or OneNAS be stopped, before all of it is done: nothing is lost by that, whatever is left is put
# back from where it is by then.
KEEP_BATCH = 500
TURN = 30                               # seconds that something else has to wait for its turn, at most
BUSY = "OneNAS is still busy with something there. Try again in a while"
_moving: list[tuple[str, float, int]] = []      # what's on its way right now: where it comes from and where it goes to, since when, and on which thread
_came: deque[str] = deque(maxlen=1000)  # the places in the Trash that something came to last,
_arrivals = 0                           # and how many things came there since OneNAS was started
_settled = threading.Condition()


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
    copied, which can take hours. Nobody waits that long either: MoveError says that it's not done yet. What's a part of
    something bigger, on the same thread, is in that one's turn already.
    `to` can be a function that says the place. It's asked again after each wait: what went first may have changed
    where this one belongs (trash_place: nothing goes where a folder went into the Trash whole)."""
    global _arrivals
    me = threading.get_ident()
    with _settled:
        while True:
            place, others = rel, [m for m in _moving if m[2] != me]
            if to is not None:
                want = to() if callable(to) else to
                place = os.path.relpath(_unique(_full(want), folder, {_full(m) for m, _, _ in others}), config.DATA_ROOT)
            since = [began for m, began, _ in others if _meets(rel, m) or _meets(place, m)]
            if not since:
                break
            left = min(since) + TURN - time.monotonic()
            if left <= 0:
                raise MoveError(BUSY)
            _settled.wait(left)
        mine = [(p, time.monotonic(), me) for p in (rel, place)]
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


def follow(conn, old: str, new: str, again: bool = False) -> int:
    """What was at `old`, a file or a folder, is at `new`: what's kept about it goes along. About how many files. (`again`: some of it may
    have gone there before.)"""
    try:
        with conn.transaction():
            # Nothing was at that place a moment ago: what's still kept there is about something long gone
            if not again:
                conn.execute("DELETE FROM trash_kept WHERE path = %s OR path LIKE %s", _at_or_in(new))
            there = {"new": new, "cut": len(old) + 1, "old": old, "in": _at_or_in(old)[1]}
            return conn.execute("""UPDATE trash_kept k SET path = %(new)s || substr(path, %(cut)s) WHERE (path = %(old)s OR path LIKE %(in)s)
                                   AND NOT EXISTS (SELECT 1 FROM trash_kept n WHERE n.path = %(new)s || substr(k.path, %(cut)s))""", there).rowcount
    except Exception as e:
        log.warning("what's kept about %s couldn't go along to %s: %s", old, new, e)
        return 0


def keep(conn, old: str, new: str, again: bool = False) -> None:
    """A file or a folder goes to the Trash, from `old` to `new`. Copies what's known about it, or about every file in
    it, to trash_kept, before their rows are deleted. What's kept there already is copied once more only `again`."""
    try:
        with conn.transaction():        # (each of these on its own, as in _put_back: what goes wrong here isn't to spoil what this is a part of)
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
            with conn.transaction():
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
# What has gone ahead of its file, which may be in the Trash still: when that was cut short, what's at the new place by now
# can be somebody's own file of that name
AHEAD = f"""EXISTS (SELECT 1 FROM moving m WHERE starts_with(m.from_path, '{QUARANTINE}/')
                    AND (k.path = m.to_path OR starts_with(k.path, m.to_path || '/')))"""


def put_back(conn, place: str | None = None, until: float | None = None, sorter=None) -> int:
    """Files that are out of the Trash are in the index again as they were, each under the number it had: the one at this
    place or those in it, or all that still wait for it. After `until` (time.monotonic()) the rest goes on waiting.
    `sorter`: one for many places, for when what goes there is all there. How many it dealt with."""
    from . import appfiles, locked, storage
    done: list[int] = []
    which, args = (OUT, ()) if place is None else ("(k.path = %s OR k.path LIKE %s)", _at_or_in(place))
    which = f"{which} AND NOT {AHEAD}"
    try:
        # Still in the index, under its number: it never got into the Trash, and what the index has is newer
        conn.execute(f"""WITH there AS (DELETE FROM trash_kept k USING items i WHERE i.id = k.item_id AND i.path = k.path AND {which} RETURNING i.id)
                         UPDATE items SET seen_at = now() WHERE id IN (SELECT id FROM there)""", args)
        kept = conn.execute(f"SELECT k.path, k.item_id FROM trash_kept k WHERE {which} ORDER BY k.path", args).fetchall()
        tables, links = _around(conn) if kept else ({}, {})
        sorter = sorter or appfiles.Sorter(d["name"] for d in storage.configured(conn))
        for k in kept:
            if until is not None and time.monotonic() > until:
                break
            for go in (1, 2):               # twice: a scan can be adding the file at that very moment, and it's in the way only once
                try:
                    with conn.transaction():
                        dealt = _put_back(conn, k["path"], tables, links, sorter)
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
            # Review's History finds the move a decision made by this link, and the database empties it when the suggestion goes.
            # (Held while that's written: with one that goes right now, as its file is put into the Trash again, none of them got its link)
            conn.execute("""UPDATE moves m SET suggestion_id = s.id
                            FROM (SELECT * FROM suggestions WHERE item_id = ANY(%s) AND status = 'approved' FOR KEY SHARE) s
                            WHERE m.suggestion_id IS NULL AND m.item_id = s.item_id AND m.from_path = s.from_path AND m.to_path = s.to_path""", (done,))
    except Exception as e:
        log.warning("couldn't put back what was known about files from the Trash: %s", e)
    return len(done)


def _kept_at(conn, place: str) -> bool:
    """Is anything kept about this place, or what's in it?"""
    with suppress(psycopg.Error), conn.transaction():           # (on its own, as in keep)
        return bool(conn.execute("SELECT 1 FROM trash_kept WHERE path = %s OR path LIKE %s LIMIT 1", _at_or_in(place)).fetchone())
    return False


def waiting(conn, place: str | None = None) -> bool:
    """Is anything out of the Trash and not in the index again yet? At this place or in it, when one is given."""
    which, args = (OUT, ()) if place is None else ("(k.path = %s OR k.path LIKE %s)", _at_or_in(place))
    try:
        return bool(conn.execute(f"SELECT 1 FROM trash_kept k WHERE {which} LIMIT 1", args).fetchone())
    except Exception:
        return False


def _put_back(conn, path, tables, links, sorter) -> bool:
    from . import files, locked
    k = conn.execute("""SELECT item_id > (SELECT last_value FROM items_id_seq) AS ahead, ARRAY(SELECT jsonb_object_keys(item)) AS item,
                               coalesce((item->>'locked')::boolean, false) OR linked ?| '{album_items,playlist_items}' AS yours,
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
    if not k["ahead"] and stat.S_ISREG(there.st_mode) and not locked.is_locked(conn, path) and files._scans_keep(conn, path, k["yours"], sorter):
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
        with conn.transaction():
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
