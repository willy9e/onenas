"""Managing files from Browse (new folder, rename, move, upload, delete to Trash) and the Trash.

Nothing here deletes straight away: "delete" moves into _to_delete/<original path>, the same place
duplicates and undone conversions already go. The Trash lists what's there, puts things back where
they were, and empties itself after Trash days (Settings → Drives & folders; 0 keeps everything). Emptying
by hand asks first. Every move is recorded, so History can undo it too. What OneNAS knows about a
file waits with it in there, and comes back or goes for good with it (organize.keep, put_back)."""
import asyncio
import contextlib
import errno
import hashlib
import heapq
import itertools
import logging
import os
import posixpath
import shutil
import stat
import tempfile
import threading
import time
import unicodedata
from datetime import datetime, timezone
from functools import partial
from typing import Any, Iterable, Iterator

from fastapi import APIRouter, Body, HTTPException, Query, Request
from psycopg import OperationalError

from . import accounts, activity, appfiles, config, db, livephoto, locked, organize, own, scanner, sensitive, tasks
from .routes.common import _id, _ids

router = APIRouter()
log = logging.getLogger("onenas.files")
TRASH = organize.QUARANTINE
MAX_UPLOAD = 20 * 1024 ** 3                      # 20 GB a file
SILENCE = 120                                    # seconds without a single byte after which an upload is given up
SHOWN = 5000                                     # the Trash page lists this many things, the newest
BAD_NAME = set('\\/:*?"<>|')
TOO_LONG = "That name is too long. Use a shorter one."
UNWRITABLE = "That name has a character that can't be written. Use another one."
WAIT = 20                                        # seconds "Put back" waits for what's known about the files; the rest comes after its answer


def _not_drive(c, rel: str) -> None:
    from . import storage
    if any(d["name"] == rel for d in storage.configured(c)):
        raise HTTPException(400, "That's a drive of its own. The owner can change or remove it in Settings → Drives & folders")

def _root():
    return os.path.realpath(config.DATA_ROOT)


def _leads(rel: str, shut: Iterable[str] = (), who: dict[str, Any] | None = None, conn: Any = None) -> str:
    """Where a path leads. With a link on the way it's another place than the path says, or by way of a volume that has the
    main folder inside it (scanner.known_as), and what holds for that place (it's locked, it's somebody's own, it's the
    Trash) holds for the way there too. So does it on a disk that doesn't tell capitals from small letters, where users/ann
    is Users/Ann: these places come back as OneNAS writes them. `shut` are the locked folders, and `who` is the account when
    it isn't the one that asks."""
    at = os.path.relpath(os.path.realpath(os.path.join(_root(), rel)), _root())
    with contextlib.nullcontext(conn) if conn is not None else db.connect() as c:
        at = scanner.known_as(c, at) or "."
    alike = lambda p: unicodedata.normalize("NFC", p).casefold()
    for own in (*scanner.ALWAYS_SKIP, config.HOMES_FOLDER, accounts.home_of(who) or "", *shut):
        parts, n = at.split("/"), own.count("/") + 1
        head = "/".join(parts[:n])
        if head != own and alike(head) == alike(own) and organize._same_file(head, own):
            at = "/".join([own, *parts[n:]])
    return at


def _in_reach(at: str) -> bool:
    """Whether the account may have what's where a path leads (_leads). One that's kept to some folders comes no further
    through a link in them. Where such a folder is a link itself (its own one, on another drive), it's what it leads to."""
    return accounts.in_scope(at) or not accounts._others_home(at, accounts.current()) and accounts._in(at, [_leads(f) for f in accounts.my_folders()])


def check_shared(conn, rel: str) -> None:
    """For a folder that's to be shared, besides what's asked of the path itself: where it leads (_leads). Through a link that
    can be in a locked folder, in somebody's private one, or among what's put away."""
    at = _leads(rel)
    if not _in_reach(at) or accounts.put_away(at):
        raise HTTPException(404, "not found")
    if locked.is_locked(conn, at):
        raise HTTPException(400, "Locked folders can't be shared")


def _refusal(e: Exception) -> HTTPException | None:
    """That the account may not do this, out of what went wrong: the answer, when it's so for all that was asked for."""
    return e if isinstance(e, HTTPException) and e.status_code == 403 else None


def _locked_inside(inside: list[str], done: str) -> HTTPException:
    """Why a folder stays where it is that has these locked ones in it. The owner is told which they are, and what to do.
    To anybody else a locked folder isn't there: that it can't be `done` from their account is all they're told."""
    if not accounts.is_owner():
        return HTTPException(400, f"That folder can't be {done} from your account")
    if len(inside) == 1:
        return HTTPException(400, f"There's a locked folder inside: {inside[0]}. Choose \"Stop locking\" in its menu first")
    which = ", ".join(inside[:3]) + (f" and {len(inside) - 3} more" if len(inside) > 3 else "")
    return HTTPException(400, f'There are locked folders inside: {which}. Choose "Stop locking" in their menus first')


def _whole(conn, rel: str) -> None:
    """For a folder about to go somewhere with everything in it, as it's asked for and as the one that leads to: not one
    with others' private folders in it (accounts.check_whole), not an account's own, and not one with a locked folder
    inside (it would be unlocked where it lands). A locked one that isn't there any more is in nobody's way: the owner
    couldn't stop locking it either, as Browse doesn't show it."""
    shut = locked.folders(conn)
    for at in (rel, _leads(rel, shut, conn=conn)):
        accounts.check_whole(at)
        if any(accounts._in(f, [at]) for f in scanner.main_twice(conn)):        # on a volume that has the main folder inside, everything would go along
            raise HTTPException(400, "Your main folder or another drive is inside that one, so it stays where it is")
        if own.holds(conn, at):
            raise HTTPException(400, "OneNAS's own folder is in that one, so it stays where it is")
        if at == accounts.home_of():
            raise HTTPException(400, "That's your own folder: it stays where it is")
        if inside := [f for f in shut if accounts._in(f, [at]) and not _gone(f)]:
            raise _locked_inside(inside, "renamed, moved or deleted")


def _not_a_home(conn, rel: str) -> None:
    """Nor does somebody's private folder get another name or another place here, from the owner either: it's found by the
    account's name, and would be nobody's. Asked for by way of a link it's that folder that goes (organize.move), so it's
    looked at where the way there leads. (A link to one goes by itself, and may.) (It may go to the Trash: the account has it
    in its own list there, and can put it back.)"""
    goes = posixpath.join(_leads(posixpath.dirname(rel), conn=conn), posixpath.basename(rel))
    if name := accounts.whose_home(conn, rel) or accounts.whose_home(conn, goes):
        raise HTTPException(400, f"That's {name}'s private folder, called after the account, so it stays where it is. "
                                 "Give the account another name (Settings → Accounts) and the folder gets it too")


def _abs(rel):
    """The real path of a relative one, refusing anything outside the NAS, in the Trash, or locked.
    An empty path (or just "/") is the top of the NAS; a request that names no place at all is refused."""
    if not isinstance(rel, str):
        raise HTTPException(400, "That isn't a place inside OneNAS")
    rel = organize.safe_rel(rel, exact=True) if rel.strip("/") else ""
    if rel is None:
        raise HTTPException(400, "That isn't a place inside OneNAS")
    asked = rel
    with db.connect() as c:
        rel = scanner.known_as(c, rel)      # what's done there is done by this path, so that the index has it where it is
        at = _leads(rel, conn=c)
    if any(p == TRASH or p.startswith(TRASH + "/") for p in (rel, at)):
        raise HTTPException(400, "Use the Trash page for things in the Trash")
    accounts.check_path(asked)              # to others, the other road to a locked drive isn't there
    accounts.check_path(rel)
    if not _in_reach(at):
        raise HTTPException(404, "not found")
    full = os.path.normpath(os.path.join(_root(), at))
    if full != _root() and not full.startswith(_root() + os.sep):
        raise HTTPException(400, "That isn't a place inside OneNAS")
    return rel, full


def _name(n):
    n = str(n or "").strip()
    if not n or n in (".", "..") or any(ch in BAD_NAME for ch in n) or n.startswith(".onenas-"):
        raise HTTPException(400, 'Names can\'t be empty or use \\ / : * ? " < > |')
    if any(ord(ch) in organize.UNSEEN for ch in n):
        raise HTTPException(400, UNWRITABLE)
    try:
        size = len(n.encode())
    except UnicodeEncodeError:                  # half a character (a lone surrogate): no disk writes that
        raise HTTPException(400, UNWRITABLE) from None
    # A disk measures a name in bytes, and a letter outside the Latin alphabet is 2 to 4 of them
    if len(n) > 200 or size > organize.NAME_BYTES:
        raise HTTPException(400, TOO_LONG)
    return n


# What a disk may refuse, and the answer to it. Never a 403: the phone's photo backup takes one to mean that this
# account may not add files, and stops.
AWAY = (409, "That folder isn't there any more. It may have been moved or renamed just now.")
TAKEN = (409, "There's already something with that name here")
FULL = (507, "The NAS is full")
REFUSED = {
    errno.ENAMETOOLONG: (400, TOO_LONG),        # some disks take far fewer than 255 bytes (an encrypted shared folder: 143)
    errno.ENOENT: AWAY, errno.ENOTDIR: AWAY,
    errno.EEXIST: TAKEN, errno.ENOTEMPTY: TAKEN, errno.EISDIR: TAKEN,
    errno.ENOSPC: FULL, errno.EDQUOT: FULL,
    errno.EFBIG: (413, "That file is bigger than this drive can take"),         # 4 GB, on many USB drives
}


@contextlib.contextmanager
def _disk():
    """What the disk itself refuses, as an answer with words. Left alone, an OSError is a server error with none."""
    try:
        yield
    except OSError as e:
        if e.errno in REFUSED:
            raise HTTPException(*REFUSED[e.errno]) from None
        why = "" if isinstance(e, shutil.Error) else f" ({e.strerror or e})"         # that one is a list of paths
        raise HTTPException(500, f"The NAS couldn't write there{why}.") from None


def _fits(folder: str, name: str) -> None:
    """Refuses a name that the disk under this folder can't take, before anything is written there."""
    try:
        most = os.pathconf(folder, "PC_NAME_MAX")
    except (OSError, ValueError):
        return
    if 0 < most < len(os.fsencode(name)):
        raise HTTPException(400, TOO_LONG)


def _unless_silent(request: Request) -> Request:
    """The request, to read the file from that comes with it. A phone that has left the Wi-Fi, or a laptop that was shut,
    doesn't say goodbye: its connection stays open, and the rest was waited for for ever, with a hidden half of the file in
    the folder. The limit is on the silence: a file may take hours, for as long as some of it keeps coming."""
    async def receive() -> Any:
        try:
            return await asyncio.wait_for(request.receive(), SILENCE)
        except TimeoutError:
            # The connection goes too. Whoever comes back to it after all would go on in the middle of the file
            raise HTTPException(408, "The rest of that file didn't come. Send it again.", headers={"Connection": "close"}) from None
    return Request(request.scope, receive)


def _not_ours(rel):
    """Where something new, renamed or moved would land mustn't be one of OneNAS's own names. A folder called
    _to_delete at the top is the Trash, and what's in the Trash is emptied by its date; a file of that name
    is in the Trash's way. The same for _originals, and for what OneNAS names its working files anywhere.
    Nor may it land inside one of those folders: it would be emptied too, or never be listed anywhere.
    And to an account but the owner's, the folder with everybody's private ones in it isn't a place to put things:
    it would lose sight of them, or give somebody a private folder."""
    for at in (rel, _leads(rel)):
        *folders, name = at.split("/")
        if at in scanner.ALWAYS_SKIP or name.startswith(".onenas-"):
            raise HTTPException(400, "OneNAS keeps that name for itself")
        if folders and folders[0] in scanner.ALWAYS_SKIP or any(f.startswith(".onenas-") for f in folders):
            raise HTTPException(400, "OneNAS keeps that folder for itself")
        if not _in_reach(at):
            raise HTTPException(400, f"Everybody's private folders are in {config.HOMES_FOLDER}, so only the owner can do that")


def _not_the_nas(conn, rel: str, folder: bool = False) -> None:
    """Nor may a file land in a folder of the NAS's own: its recycle bin, which it empties by itself, or one that it keeps
    its own things in. No list shows what's in there. OneNAS's own count too: move asks about a folder before it comes to
    the names of what goes there (_not_ours). One that's only left out in Settings takes files: an app's folder that
    everything a phone sends is for. The index leaves them out there (_scans_keep). What comes there as a `folder` may not
    have such a name itself: Browse said it was made, and never showed it."""
    from . import storage
    vols = {d["name"] for d in storage.configured(conn)}
    for at in (rel, _leads(rel, conn=conn)):
        *folders, name = at.split("/")
        if any(f.startswith(".onenas-") or not n and f in scanner.ALWAYS_SKIP for n, f in enumerate(folders)):
            raise HTTPException(400, "OneNAS keeps that folder for itself")
        if any(scanner.system_here("/".join(folders[:n]), f, vols) for n, f in enumerate(folders)):
            raise HTTPException(400, "The NAS keeps that folder for itself")
        if folder and scanner.system_here("/".join(folders), name, vols):
            raise HTTPException(400, "The NAS keeps that name for itself")


def _guard(conn, rel, locks=True):
    shut = locked.folders(conn) if locks else []
    for at in (rel, _leads(rel, shut, conn=conn)):
        if own.has(at):
            raise HTTPException(400, own.SAID)
        if config.in_library(at):
            raise HTTPException(400, "That's part of an app library (like a Lightroom catalog); changing it would break the app")
        if locked.is_locked(conn, at, shut):
            raise HTTPException(400, "That's in a locked folder")


def _into(conn, folder: str) -> str:
    """The real path of a folder that files are to come into by themselves: a phone's, an upload link's, a scan's. It
    may still have to be made. Whether the account may have that folder is for the caller to look at (_abs does)."""
    inside = posixpath.join(folder, "x")
    _not_ours(inside)
    _not_the_nas(conn, inside)
    _guard(conn, inside)
    full = there = os.path.normpath(os.path.join(_root(), _leads(folder)))
    if not full.startswith(_root() + os.sep):
        raise HTTPException(400, "That isn't a place inside OneNAS")
    while not os.path.lexists(there):
        there = os.path.dirname(there)
    if not os.path.isdir(there):
        raise HTTPException(400, f"{os.path.relpath(there, _root())} is a file, and files can only go into a folder")
    return full


def _comes_into(conn, folder: str) -> str:
    """_into, for a file that's here now. A folder on a drive that isn't connected can be chosen for later, but takes nothing."""
    full = _into(conn, folder)
    _its_there(conn, full)
    return full


def _its_there(conn, full: str) -> None:
    from . import storage
    if why := storage.not_there(conn, os.path.relpath(full, _root())):
        raise HTTPException(409, why)


def _rescan(conn):
    db.set_state(conn, "scan_requested", "1")


def _listed(conn, rel: str) -> bool:
    """Whether the index has something at this place, or in it."""
    return bool(conn.execute("SELECT 1 FROM items WHERE path = %s OR path LIKE %s LIMIT 1", organize._at_or_in(rel)).fetchone())


def _scans_keep(conn, rel: str, yours: bool = False, sorter: appfiles.Sorter | None = None) -> bool:
    """Whether scans keep a file at this path in the index. One they leave out by its name (.DS_Store, ._x)
    or by a folder above it (one called docker or @eaDir, the folders left out in Settings) mustn't be put
    there by hand either: the next scan would drop it again, and its id would be no file's. Nor one whose folder
    was locked while it was on its way here (a film can take an hour), or is on a locked drive by another road.
    Nor a program's own (appfiles.py), unless it's `yours`: somebody did something with it, as in scanner._keep_yours.
    `sorter`: one for all of them, when there are many to ask about."""
    from . import storage
    parts = rel.split("/")
    if any(scanner.excluded(p) for p in parts) or any(rel.startswith(f + "/") for f in config.EXCLUDE_FOLDERS) \
            or locked.is_locked(conn, rel, [*locked.folders(conn), *scanner.locked_roads(conn)]):
        return False
    vols = {d["name"] for d in storage.configured(conn)}
    if any(scanner.system_here("/".join(parts[:n]), p, vols) for n, p in enumerate(parts[:-1])):
        return False
    return yours or not config.APP_FILES or (sorter or appfiles.Sorter(vols)).takes(rel)


def _like(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _still(conn, rel: str, full: str, to: str = "") -> None:
    """Asked again for a folder in its turn, right before it goes: whether the path still leads to the one that was looked
    at (a link on the way can lead elsewhere by now), whether it, one in it, or where it goes, was locked while this
    waited, and whether it's one that's put away by now, or a drive of its own."""
    if _abs(rel)[1] != full:
        raise organize.Gone(f"source no longer exists: {rel}")
    _guard(conn, rel)
    if to:
        _guard(conn, to)
    _whole(conn, rel)
    _not_drive(conn, rel)


# ---------------------------------------------------------------- Browse
@router.post("/api/fs/folder")
def new_folder(request: Request, body: dict = Body(...)):
    """{"path": folder, "name": name}. With "there" only in a folder that's (still) there: a page can be open on one that has
    been renamed since, which would come back with nothing else in it. Without it the ones above are made too, and a
    phone's photo backup goes on when its folder is gone."""
    rel, full = _abs(body.get("path"))
    name = _name(body.get("name"))
    _not_ours(posixpath.join(rel, name))
    with db.connect() as c:
        _guard(c, posixpath.join(rel, name))
        _not_the_nas(c, posixpath.join(rel, name), folder=True)
    accounts.need("add", posixpath.join(rel, name))
    if body.get("there") and not os.path.isdir(full):
        raise HTTPException(*AWAY)
    dest = os.path.join(full, name)
    if os.path.exists(dest):
        raise HTTPException(409, "There's already something with that name here")
    first = posixpath.join(rel, name)
    while (above := posixpath.dirname(first)) and not os.path.isdir(os.path.join(_root(), above)):
        first = above                       # that one is gone, and made again with it
    with _disk():
        organize.make_dirs(dest, exist_ok=False)
    with db.connect() as c:
        accounts.folder_made(c, first)
    activity.log("move", f"Made the folder {posixpath.join(rel, name)}", request)
    return {"path": posixpath.join(rel, name)}


def _renamed(conn, rel: str, to: str, gone: str, **more: Any) -> str:
    """A move to a name of somebody's choosing: not to one beside it when it's taken. `gone` is what to say when there's
    nothing there (any more)."""
    try:
        with _disk():
            return organize.move(conn, rel, to, unique=False, **more)
    except organize.Gone:
        raise HTTPException(404 if "item_id" in more else 400, gone) from None
    except organize.Taken:
        raise HTTPException(*TAKEN) from None
    except organize.MoveError as e:
        if e.__cause__:                     # it's there, but OneNAS isn't allowed to move it (organize._transfer)
            raise HTTPException(500, f"The NAS couldn't write there ({e}).") from None
        raise HTTPException(409, str(e)) from None


@router.post("/api/fs/rename")
def rename(request: Request, body: dict = Body(...)):
    """{"item_id": n} for a file or {"path": folder} for a folder, and the new "name"."""
    name = _name(body.get("name"))
    with db.connect() as c:
        if body.get("item_id") is not None:
            it = c.execute("SELECT id, path FROM items WHERE id = %s", (_id(body, "item_id"),)).fetchone()
            if not it:
                raise HTTPException(404, "no such file")
            rel, _ = _abs(it["path"])
            sensitive.check_details(c, it["id"])        # the answer says which folder it's in
            _guard(c, rel)
            accounts.need("organize", rel)
            dst = posixpath.join(posixpath.dirname(rel), name)
            _not_ours(dst)
            here, there = os.path.join(_root(), rel), os.path.join(_root(), dst)
            if os.path.exists(there) and not organize._respelled(here, there):          # to some disks plan.pdf is Plan.pdf already
                raise HTTPException(409, "There's already something with that name here")
            final = _renamed(c, rel, dst, "That file isn't there any more", item_id=it["id"])
        else:
            rel, full = _abs(body.get("path"))
            if not rel:
                raise HTTPException(400, "Pick a folder")
            _guard(c, rel)          # these two first: the next answer says whether the folder is there
            _whole(c, rel)
            accounts.need("organize", rel)
            if not os.path.isdir(full):
                raise HTTPException(400, "Pick a folder")
            final = posixpath.join(posixpath.dirname(rel), name)
            _not_ours(final)
            _not_a_home(c, rel)
            _not_the_nas(c, final, folder=True)
            _not_drive(c, rel)
            _renamed(c, rel, final, "Pick a folder", what="folder", check=partial(_still, c, rel, full))
    activity.log("move", f"Renamed {rel} to {name}", request)
    return {"path": final}


@router.post("/api/fs/move")
def move(request: Request, body: dict = Body(...)):
    """{"item_ids": [...], "folders": [...], "to": folder}. What isn't there (any more) is counted in `missing`, which is
    only in the answer when something was: it's no error, and not what's in that folder already either."""
    to, to_full = _abs(body.get("to"))
    ids = _ids(body, "item_ids")
    folders = [str(f) for f in (body.get("folders") or [])][:200]
    done, missing, errors = 0, 0, []
    gone: list[str] = []
    refused: HTTPException | None = None
    with db.connect() as c:
        _guard(c, to)
        _not_the_nas(c, posixpath.join(to, "x"))        # before the next answer, as in rename
        if _leads(to) != config.HOMES_FOLDER:                   # right in there is nobody's place, which _not_ours says of each below
            accounts.need("organize", posixpath.join(to, "x"))
        if not os.path.isdir(to_full):
            raise HTTPException(400, "Move into an existing folder")
        seen, kept = accounts.sight(c), sensitive.made_to_hide(c)
        # The two halves of a Live Photo stay together, also where only one of their names is taken: the endings of each one's
        # halves that are moved, by the path without them, and what the first of them is called now
        halves: dict[str, list[str]] = {}
        landed: dict[str, str] = {}
        for r in c.execute("SELECT path, sensitive FROM items WHERE id = ANY(%s)", (ids,)).fetchall():
            stem, end = posixpath.splitext(r["path"])
            if livephoto.is_half(end) and seen(r["path"]) and not (kept and r["sensitive"]):
                halves.setdefault(stem, []).append(end)
        for i in ids:
            it = c.execute("SELECT id, path, sensitive FROM items WHERE id = %s", (i,)).fetchone()
            # someone else's private file isn't there, nor a picture the owner hides from this account: it isn't named in the errors
            if not it or not seen(it["path"]) or (kept and it["sensitive"]):
                missing += 1
                continue
            try:
                rel, _ = _abs(it["path"])
                _guard(c, rel)
                accounts.need("organize", rel)
                if organize._same_file(posixpath.dirname(rel), to):
                    continue
                dest = posixpath.join(to, posixpath.basename(rel))
                _not_ours(dest)
                stem, end = posixpath.splitext(rel)
                both = halves.get(stem, []) if livephoto.is_half(end) else []
                if both:
                    dest = landed[stem] + end if stem in landed else livephoto.place(rel, dest, [e for e in both if e != end])
                dest = organize.move(c, rel, dest, item_id=i)
                if both:
                    landed[stem] = posixpath.splitext(dest)[0]
                done += 1
            except (HTTPException, organize.MoveError, OSError) as e:
                refused = refused or _refusal(e)
                if isinstance(e, organize.Gone):
                    gone.append(it["path"])
                errors.append(f"{it['path']}: {getattr(e, 'detail', e)}")
        for f in folders:
            try:
                rel, full = _abs(f)
                if not rel:                                 # the top of the NAS stays
                    continue
                _guard(c, rel)
                _whole(c, rel)
                accounts.need("organize", rel)
                if not os.path.isdir(full):
                    missing += 1
                    gone.append(rel)
                    continue
                if to == rel or to.startswith(rel + "/"):
                    raise HTTPException(400, "can't move a folder into itself")
                if organize._same_file(posixpath.dirname(rel), to):         # it's there already: left as it is, like a file
                    continue
                _not_ours(posixpath.join(to, posixpath.basename(rel)))
                _not_a_home(c, rel)
                _not_the_nas(c, posixpath.join(to, posixpath.basename(rel)), folder=True)
                _not_drive(c, rel)
                organize.move(c, rel, posixpath.join(to, posixpath.basename(rel)), "folder", check=partial(_still, c, rel, full, to))
                done += 1
            except organize.Gone:                       # while this waited for its turn
                missing += 1
            except (HTTPException, organize.MoveError, OSError) as e:
                refused = refused or _refusal(e)
                errors.append(f"{f}: {getattr(e, 'detail', e)}")
        # What isn't there but still listed was renamed or deleted over the network: Browse shows it until the next scan
        if done or any(_listed(c, rel) for rel in gone):
            _rescan(c)
    if refused and not done:
        raise refused
    if done:
        activity.log("move", f"Moved {done} item{'s' if done != 1 else ''} to {to or 'the top'}", request)
    return {"moved": done, "errors": errors[:20], **({"missing": missing} if missing else {})}


@router.post("/api/fs/trash")
def to_trash(request: Request, body: dict = Body(...)):
    """{"item_ids": [...], "folders": [...]}: into the Trash, where they wait to be put back or emptied. `missing` as in move."""
    ids = _ids(body, "item_ids")
    folders = [str(f) for f in (body.get("folders") or [])][:200]
    done, missing, errors = 0, 0, []
    refused: HTTPException | None = None
    with db.connect() as c:
        seen, kept = accounts.sight(c), sensitive.made_to_hide(c)
        for i in ids:
            it = c.execute("SELECT path, sensitive FROM items WHERE id = %s", (i,)).fetchone()
            if not it or not seen(it["path"]) or (kept and it["sensitive"]):         # as in move
                missing += 1
                continue
            try:
                rel, _ = _abs(it["path"])
                _guard(c, rel)
                accounts.need("delete", rel)
                organize.quarantine(c, i)
                done += 1
            except (HTTPException, organize.MoveError, OSError) as e:
                refused = refused or _refusal(e)
                errors.append(f"{it['path']}: {getattr(e, 'detail', e)}")
        for f in folders:
            try:
                rel, full = _abs(f)
                if not rel:
                    continue
                # Before its turn, as in rename and move: `full` is where the path led a moment ago (_abs). And once more in it
                _guard(c, rel)
                _whole(c, rel)
                accounts.need("delete", rel)
                if not os.path.isdir(full):
                    missing += 1
                    continue
                _not_drive(c, rel)
                organize.move(c, rel, partial(organize.trash_place, c, rel), "folder_trash", check=partial(_still, c, rel, full))
                done += 1
            except organize.Gone:                       # not there any more, as this had to wait for somebody else
                missing += 1
            except (HTTPException, organize.MoveError, OSError) as e:
                refused = refused or _refusal(e)
                errors.append(f"{f}: {getattr(e, 'detail', e)}")
    if refused and not done:
        raise refused
    if done:
        activity.log("delete", f"Moved {done} item{'s' if done != 1 else ''} to the Trash", request)
    return {"trashed": done, "errors": errors[:20], **({"missing": missing} if missing else {})}


@router.post("/api/fs/upload")
async def upload(request: Request, path: str = Query("", max_length=4000), name: str = Query(...)):
    """The file is the request body. Never overwrites: a name that's taken gets (2), (3)…
    Answers where it is now and its id (schemas.Uploaded).
    No limit on `name` up there: that would be refused with a list, and the page shows a sentence (_name has one)."""
    # What waits for the disk or the database is done on a thread. This runs on the one loop that answers
    # everybody: every page, every photo and the film somebody is watching would wait along.
    from starlette.concurrency import run_in_threadpool as pool

    def begin():
        rel, full = _abs(path)
        fname = _name(name.translate(organize.UNSEEN))
        _not_ours(posixpath.join(rel, fname))
        with db.connect() as c:
            _guard(c, posixpath.join(rel, fname))
            _not_the_nas(c, posixpath.join(rel, fname))
            accounts.need("add", posixpath.join(rel, fname))
            _its_there(c, full)
        if not os.path.isdir(full):
            raise HTTPException(400, "Upload into an existing folder")
        _fits(full, fname)          # said now, not after all of the file has been sent
        return full, fname
    full, fname = await pool(begin)
    size = 0
    with _disk():
        # The folder is held open: should it be renamed while the file comes in, the temporary file is still found
        # in it and goes again. (O_PATH, where there is one, also opens a folder that can't be listed.)
        folder, tmp = await pool(os.open, full, os.O_DIRECTORY | getattr(os, "O_PATH", os.O_RDONLY)), ""
        try:
            fd, tmp = await pool(tempfile.mkstemp, dir=full, prefix=".onenas-upload-")
            out = os.fdopen(fd, "wb")
            try:
                async for chunk in _unless_silent(request).stream():
                    size += len(chunk)
                    if size > MAX_UPLOAD:
                        raise HTTPException(413, "That file is bigger than 20 GB")
                    await pool(out.write, chunk)
            finally:
                await pool(out.close)       # on a thread too: a network drive has everything written before it's closed
            # The temporary file was made for the user OneNAS runs as and nobody else. It gets its folder's owner
            # and permissions, so it opens over the NAS's own file sharing and in other apps too.
            await pool(organize.match_owner, tmp, full)
            dest = await pool(organize.place, tmp, await pool(livephoto.spot, tmp, os.path.join(full, fname)))
        except BaseException:
            if tmp:
                with contextlib.suppress(OSError):
                    await pool(os.unlink, os.path.basename(tmp), dir_fd=folder)
            raise
        finally:
            os.close(folder)

    def finish():
        out_rel = os.path.relpath(dest, _root())
        with db.connect() as c:
            # In the index straight away, not at the end of the next scan of everything: the file shows in its
            # folder, and the answer says which file it became, so it can be renamed, moved or shared at once.
            iid = scanner.index_one(c, out_rel) if _scans_keep(c, out_rel) else None
            if iid is not None:
                # What changed hears of new files from scans, and no scan will meet this one as new
                c.execute("INSERT INTO file_events (kind, path, size) VALUES ('added', %s, %s)", (out_rel, size))
        tasks.wake()                # the wake every change gives came before the file had arrived
        activity.log("move", f"Uploaded {out_rel}", request, dedupe=60)
        return {"path": out_rel, "bytes": size, "id": iid}
    return await pool(finish)


# ---------------------------------------------------------------- the Trash
NOT_IN_TRASH = "It's not in the Trash any more"
NOT_TEXT = "Its name has letters in it that OneNAS can't read. Take it out of _to_delete with the NAS's own file manager"


def _trash_root():
    return os.path.join(_root(), TRASH)


def _when(full):
    """The date the disk has for it: a rename sets ctime, so that's when it went in. A link went by the date of what it leads to
    before, and still does when that's the later one: nothing is to be emptied sooner than it was."""
    try:
        own = os.lstat(full)
    except OSError:
        return time.time()
    if stat.S_ISLNK(own.st_mode):
        with contextlib.suppress(OSError):              # (it may lead nowhere)
            return max(own.st_ctime, os.stat(full).st_ctime)
    return own.st_ctime


def _came(full):
    """The date the disk has for something in the Trash. A folder's is the last time that anything came into it, however deep:
    somebody may have moved another folder of that name in since, over the network, and what's in it lies in this one now.
    A link to a folder isn't gone into: what's in that isn't in here."""
    return max([_when(full), *(_when(d) for d, _, _ in (() if os.path.islink(full) else os.walk(full)))])


def _came_singly(rel: str, moved: dict[str, Any]) -> bool:
    """Whether the folder that once went into the Trash here has left it again (put back, or deleted for good), and
    all that's here now came in by itself later, from a folder of the same name: each thing has a row of its own,
    newer than the folder's. New ones get a place of their own (organize.trash_place); until 0.23.13 they came here."""
    def all_later(folder: str) -> bool:
        there = False               # an empty folder has no row to tell by: it can only have come in with the folder
        with os.scandir(os.path.join(_root(), folder)) as inside:
            for t in inside:
                there, p = True, posixpath.join(folder, t.name)
                newer = p in moved and moved[p]["id"] > moved[rel]["id"]
                if not newer and not (t.is_dir(follow_symlinks=False) and all_later(p)):
                    return False
        return there
    try:
        return all_later(rel)
    except OSError:
        return False


def _entries() -> Iterator[dict[str, Any]]:
    """Every top-level thing in the Trash, in no order: files, and folders that went in whole (with their size).
    "at" is when it came in, still as a number. "stays" is for a link that nobody but a person deletes: one that leads
    nowhere, or to a folder and was put here by hand. Those weren't listed before, and never emptied."""
    root = _trash_root()
    if not os.path.isdir(root):
        return
    moved: dict[str, Any] = {}
    with db.connect() as c:
        for r in c.execute(f"SELECT DISTINCT ON (to_path) id, to_path, from_path FROM {organize.MOVED} WHERE to_path LIKE %s ORDER BY to_path, id DESC",
                           (TRASH + "/%",)):
            moved[r["to_path"]] = r
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = os.path.relpath(dirpath, _root())
        links = [d for d in dirnames if os.path.islink(os.path.join(dirpath, d))]       # to a folder: that's not in here
        dirnames[:] = [d for d in dirnames if d not in links and not d.startswith(organize.TMP)]          # still being copied in
        for d in list(dirnames):
            rel = posixpath.join(rel_dir, d)
            if rel in moved and not _came_singly(rel, moved):      # a folder trashed whole: one entry
                full = os.path.join(dirpath, d)
                n, b, at = 0, 0, _when(full)
                for dp, _, fs in os.walk(full):
                    at = max(at, _when(dp))                # as _came has it
                    for f in fs:
                        n += 1
                        try:
                            b += os.lstat(os.path.join(dp, f)).st_size
                        except OSError:
                            pass
                yield {"path": rel, "from": moved[rel]["from_path"], "folder": True, "files": n, "bytes": b, "at": at}
                dirnames.remove(d)
        for f in filenames + links:
            full = os.path.join(dirpath, f)
            rel = posixpath.join(rel_dir, f)
            try:
                own = os.lstat(full)                        # a link's own
            except OSError:
                continue
            was = moved[rel]["from_path"] if rel in moved else rel[len(TRASH) + 1:]
            stays = stat.S_ISLNK(own.st_mode) and (not os.path.exists(full) or f in links and rel not in moved)
            yield {"path": rel, "from": was, "folder": False, "bytes": own.st_size, "at": _when(full), "stays": stays}


def _shown(rel: str) -> str:
    """A place in the Trash as it's listed. A name on the disk needn't be text (an old computer's "café"), and no answer could
    be sent with such a one in it: what isn't text in it is written out, "caf\\xe9.txt", so that no two look the same. The page
    sends it back like that, and _meant finds the one it stands for."""
    return os.fsencode(rel).decode("utf-8", "backslashreplace")


def _meant(paths: list[str]) -> list[str]:
    """The places in the Trash that somebody chose, each with its name as it is on the disk (_shown). All of the Trash is gone
    through for that, so it's done once for all of them. What's there under the very name that was sent is what's meant."""
    odd = {p for p in paths if "\\x" in p and not os.path.lexists(os.path.join(_root(), p))}
    names = {_shown(e["path"]): e["path"] for e in _entries()} if odd else {}
    return [names.get(p, p) if p in odd else p for p in paths]


def _place(rel: str) -> bytes:
    """A place in the Trash as trash_seen has it. Not its path: a name on the disk needn't be text, nor fit into an index."""
    return hashlib.sha256(os.fsencode(rel)).digest()


def _since(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The same entries, each with "since": when its Trash days began. That's when the hourly look first found this very
    thing at this place (_look), or now for what none has found yet. Nothing that can be read about it later on tells that:
    the files in a folder that somebody moved into _to_delete by hand keep their own old dates, a disk with FAT or exFAT
    only knows when a file was last written once the NAS has been started again, and the row of a move to this place can be
    of another thing with that name, which has gone since. Taken at their word, what came in a moment ago has been there
    for years, and is deleted for good at the next look. So they only ever make it later.
    What moves had taken there before OneNAS wrote down what it finds goes by the day of its move, until the first look. The
    disk has to have that day too, give or take a minute (it can have a clock of its own): with a later one it's something
    else, and with an older one the disk doesn't tell, and then nobody can say whether it's what that move took there."""
    with db.connect() as c:
        seen = {r["place"]: r for r in c.execute("SELECT * FROM trash_seen WHERE place = ANY(%s)", ([_place(e["path"]) for e in entries],))}
        came = organize.came_to(c, {e["path"] for e in entries})
        first = not db.get_state(c, "trash_looked")
    now = time.time()
    for e in entries:
        was, moved = seen.get(_place(e["path"])), came.get(e["path"])
        if was and was["changed"] == e["at"]:           # with another date it's another thing, or it was changed: that begins anew
            began = was["since"]
        elif first and moved and abs(e["at"] - moved) < 60:
            began = moved
        else:
            began = now
        e["since"] = max(began, moved or began, e["at"])
    return entries


def _look(conn, cutoff: float) -> list[dict[str, Any]]:
    """Look at everything in the Trash, and give what has been there since before `cutoff`. What wasn't written down yet is from
    now on. And what isn't at its place any more is crossed out: whatever comes there next has only just come, be it the
    same thing again. Its folders are shut where the ones they stand for are (organize.keep_shut): those from before
    OneNAS did that when it made them, and where one was shut since."""
    was = {r["place"]: r["changed"] for r in conn.execute("SELECT place, changed FROM trash_seen")}
    over, folders = [], set()
    for some in itertools.batched(_entries(), 5000):
        new = []
        for e in _since(list(some)):
            place = _place(e["path"])
            if was.pop(place, None) != e["at"]:
                new.append((place, e["at"], e["since"]))
            if e["since"] < cutoff and not e.get("stays"):
                over.append(e)
            folders.add((posixpath.dirname(e["path"]), posixpath.dirname(e["from"])))
        if new:
            conn.execute("""INSERT INTO trash_seen (place, changed, since) SELECT * FROM unnest(%s::bytea[], %s::float8[], %s::float8[])
                            ON CONFLICT (place) DO UPDATE SET changed = EXCLUDED.changed, since = EXCLUDED.since""", tuple(map(list, zip(*new))))
    if was:
        conn.execute("DELETE FROM trash_seen WHERE place = ANY(%s)", (list(was),))
    db.set_state(conn, "trash_looked", 1)
    for here, there in folders:
        organize.keep_shut(here, there)
    return over


def _dated(e: dict[str, Any]) -> dict[str, Any]:
    """An entry as it's listed: when it came in, and when it will be emptied, as times."""
    at, since, stays = e["at"], e.pop("since"), e.pop("stays", False)
    e["at"] = datetime.fromtimestamp(at, timezone.utc).isoformat(timespec="seconds")
    if config.TRASH_DAYS and not stays:
        e["empties"] = datetime.fromtimestamp(since + config.TRASH_DAYS * 86400, timezone.utc).isoformat(timespec="seconds")
    return e


def trash_entries() -> list[dict[str, Any]]:
    """Everything in the Trash, newest first."""
    return [_dated(e) for e in _since(sorted(_entries(), key=lambda e: e["at"], reverse=True))]


def trash_newest() -> tuple[list[dict[str, Any]], int, int]:
    """The newest SHOWN things in the Trash, and of everything in it the number and the size. A list cut
    anywhere else would leave out what was deleted last, the thing most likely to be looked for.
    All of it only what this account might see where it was: not what's from someone else's private folder."""
    total = size = 0
    with db.connect() as c:
        seen = accounts.sight(c)

    def counted():
        nonlocal total, size
        for e in _entries():
            if not seen(e["from"]):
                continue
            total += 1
            size += e["bytes"]
            yield e
    newest = heapq.nlargest(SHOWN, counted(), key=lambda e: e["at"])
    return [_dated(e) for e in _since(newest)], total, size


def trash_size() -> tuple[int, int]:
    """How many things are in the Trash, and how many bytes."""
    n = size = 0
    for e in _entries():
        n, size = n + 1, size + e["bytes"]
    return n, size


def _was_in(c, rel: str) -> str:
    """Where something in the Trash was, and goes back to. A file in a folder that went in whole was in that folder,
    whatever that is called in here: "Docs (2)", or by the name its account had then. The last move there counts, be it
    the file's own or the folder's: what an earlier one took to that very place has left it since."""
    ways = organize._text([rel[:i] for i, ch in enumerate(rel) if ch == "/"] + [rel])
    m = c.execute(f"SELECT from_path, to_path FROM {organize.MOVED} WHERE to_path = ANY(%s) ORDER BY id DESC LIMIT 1", (ways,)).fetchone()
    return (organize.safe_rel(m["from_path"] + rel[len(m["to_path"]):], exact=True) if m else None) or rel[len(TRASH) + 1:]


def _back_to(c, rel: str) -> str:
    """Where something is put back: where it was. But an account's private folder can be there again by then, and so can the one
    they're all in, since OneNAS makes them at each start. Beside that it would be nobody's, or open to everybody. So a folder
    goes into the new one: the account has all of its own there, and what's everybody's is where only the owner sees it.
    And the half of a Live Photo doesn't go beside somebody else's photo that has their name by now, it goes with its other
    half (livephoto)."""
    was = _was_in(c, rel)
    if os.path.isdir(os.path.join(_root(), rel)) and os.path.isdir(os.path.join(_root(), was)):
        if accounts.whose_home(c, was):
            return posixpath.join(was, posixpath.basename(was))
        if accounts.has_homes(c) and accounts._in(config.HOMES_FOLDER, [was]):
            return posixpath.join(config.HOMES_FOLDER, posixpath.basename(was))
    return livephoto.place(rel, was) if livephoto.is_half(was) and os.path.isfile(os.path.join(_root(), rel)) else was


def _was_seen(rel: str) -> None:
    """Refuse something in the Trash that this account couldn't see where it was: for it, it isn't there, as it isn't
    in the list it gets either (trash_newest). The same for a folder that holds such a thing: one that didn't go in
    whole is only where single things lie, each from a place of its own. Nor may it have in it what's a locked folder
    where it was: that would be open where it lands."""
    if accounts.is_owner():
        return
    with db.connect() as c:
        was, full = _was_in(c, rel), os.path.join(_root(), rel)
        inside, shut = [], []
        if os.path.isdir(full):
            inside = [m["from_path"] for m in c.execute(f"SELECT from_path, to_path FROM {organize.MOVED} WHERE to_path LIKE %s", (_like(rel) + "/%",))
                      if os.path.lexists(os.path.join(_root(), m["to_path"]))]
            shut = [f for f in locked.folders(c) if accounts._in(f, [was]) and os.path.lexists(os.path.join(full, *f.split("/")[was.count("/") + 1:]))]
        if not accounts.in_view(c, was, *inside):
            raise HTTPException(404, NOT_IN_TRASH)
        if shut:
            raise _locked_inside(shut, "put back")
    accounts.check_whole(was)
    accounts.need("delete", was, *inside)


def _in_trash(rel):
    rel = organize.safe_rel(rel or "", exact=True)
    if not rel or not rel.startswith(TRASH + "/"):
        raise HTTPException(400, "That isn't in the Trash")
    if "/" + organize.TMP in rel:                       # still being copied in: a file out of there, and the copy isn't whole
        raise HTTPException(404, NOT_IN_TRASH)
    # (Not where a link leads to, when it is one: that's something else, or nothing)
    full = os.path.join(os.path.realpath(os.path.join(_root(), posixpath.dirname(rel))), posixpath.basename(rel))
    if not full.startswith(_trash_root() + os.sep) or not os.path.lexists(full):
        raise HTTPException(404, NOT_IN_TRASH)
    _was_seen(rel)
    return rel, full


def _goes_back(c, rel: str) -> None:
    """Whether this can still be put back, asked in its turn. A folder can't that things lie in which went there one by one: it's
    OneNAS's own, called as there was room ("Docs (2)"), and each of them was somewhere else. The page lists those, so only a
    request by hand asks for the folder."""
    _, full = _in_trash(rel)
    if os.path.isdir(full) and not os.path.islink(full) and not organize.moved_to(c, [rel]) \
            and organize.moved_to(c, [e["path"] for e in _entries() if e["path"].startswith(rel + "/")]):
        raise HTTPException(409, "That folder didn't go into the Trash as a whole. Put back what's in it one by one")


def _drop_empty(conn, path):
    """Something has gone from this place in the Trash. The folders that are empty without it go too, and what comes to any of
    these places next isn't what was there, or has only just come again (_look)."""
    root, gone = _trash_root(), [path]
    d = os.path.dirname(path)
    while d.startswith(root + os.sep):
        try:
            os.rmdir(d)
        except OSError:
            break
        gone.append(d)
        d = os.path.dirname(d)
    cross_out = "DELETE FROM trash_seen WHERE place = ANY(%s)", ([_place(os.path.relpath(p, _root())) for p in gone],)
    try:
        conn.execute(*cross_out)
    except OperationalError:            # lost, and what went is recorded on another one by now: so is this, or the next look does it
        with contextlib.suppress(OperationalError), db.connect() as c:
            c.execute(*cross_out)


@router.get("/api/trash")
def list_trash():
    """The newest SHOWN things. "bytes" and "total" are of everything in the Trash; "more" says how many aren't listed."""
    items, total, size = trash_newest()
    items = [{**e, "path": _shown(e["path"]), "from": _shown(e["from"])} for e in items]
    return {"items": items, "bytes": size, "days": config.TRASH_DAYS, "total": total, "more": total - len(items)}


@router.post("/api/trash/restore")
def restore(request: Request, body: dict = Body(...)):
    """Put things back where they were (a taken name gets (2)). One that can't be put back doesn't stop the
    others: it's named in "errors", as a move's are. Only when none could be is the answer the first one's error."""
    paths = _meant([str(p) for p in (body.get("paths") or [])][:2000])
    back: list[str] = []
    errors: list[str] = []
    first: HTTPException | OSError | None = None
    turn: dict[str, int] = {}               # of a Live Photo the clip comes right after its photo
    for p in paths:
        turn.setdefault(posixpath.splitext(p)[0], len(turn))
    with db.connect() as c:
        for p in sorted(paths, key=lambda p: (turn[posixpath.splitext(p)[0]], p.lower().endswith(livephoto.CLIP))):
            try:
                rel, _ = _in_trash(p)
                if _shown(rel) != rel:                  # a move is written down first, and the database can't hold that name
                    raise HTTPException(409, NOT_TEXT)
                # Where it was is asked in its turn, and again after a wait, as is whether it's still in there: what went
                # first may have been this very thing, put back, and something else at its place in here by now
                back.append(organize.move(c, rel, partial(_back_to, c, rel), "restored", check=partial(_goes_back, c, rel)))
            except (HTTPException, organize.MoveError, OSError) as e:
                if isinstance(e, organize.MoveError):
                    e = HTTPException(404, NOT_IN_TRASH) if isinstance(e, organize.Gone) else HTTPException(*TAKEN) if isinstance(e, organize.Taken) \
                        else e.__cause__ if isinstance(e.__cause__, OSError) else HTTPException(409, str(e))
                first = first or e
                errors.append(f"{_shown(p)}: {getattr(e, 'detail', e)}")
        if back:
            # What's known about them comes when all of them are there: what's beside a file can say that it's an app's (_scans_keep),
            # and that's looked up once for them all
            from . import storage
            until, sorter = time.monotonic() + WAIT, appfiles.Sorter(d["name"] for d in storage.configured(c))
            for now in back:
                if time.monotonic() < until:
                    organize.put_back(c, now, until, sorter)
            _rescan(c)
            if organize.waiting(c):                     # a big folder: the answer doesn't wait for all of it
                _finish_soon()
    if first is not None and not back:
        with _disk():
            raise first
    if back:
        activity.log("move", f"Put back {len(back)} item{'s' if len(back) != 1 else ''} from the Trash", request)
    return {"restored": len(back), "paths": back, "errors": errors[:20]}


_finishing = threading.Lock()


def _finish() -> None:
    """Puts back what's known about files that are out of the Trash already: the rest of a big folder, once "Put back"
    has answered, and what was left of it when OneNAS was stopped."""
    with _finishing, db.connect() as c:
        done = 0
        while n := organize.put_back(c):
            done += n
        if done:
            _rescan(c)


def _finish_soon() -> None:
    threading.Thread(target=_finish, name="trash-back", daemon=True).start()


def _gone(rel: str) -> bool:
    """Is there nothing at this place? Not while that can't be told."""
    try:
        os.lstat(os.path.join(_root(), rel))
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError:
        pass
    return False


def _delete(conn, full, what_it_can=False):
    """Delete something in the Trash for good. In a folder it stops at the first thing that the disk won't let go. With `what_it_can`
    that doesn't keep the others: they go, and then it's an error that names the first of those that couldn't."""
    if os.path.isdir(full) and not os.path.islink(full):
        stuck: list[OSError] = []

        def on(_, path, e):
            e.filename = path                       # (as rmtree has it, it's only the name)
            if isinstance(e, FileNotFoundError):    # somebody else took it away meanwhile
                return
            if e.errno not in (*organize.REFUSED, errno.ENOTEMPTY, errno.EEXIST):       # the disk's trouble, not that one file's: no use going on
                raise e
            stuck.append(e)
        shutil.rmtree(full, onexc=on if what_it_can else None)
        if stuck:
            raise stuck[0]
    else:
        os.unlink(full)
    _drop_empty(conn, full)


def _size(full) -> int:
    """The room that something in the Trash takes."""
    inside = (os.path.join(dp, f) for dp, _, fs in os.walk(full) for f in fs)
    size = 0
    for f in [full] if os.path.islink(full) or not os.path.isdir(full) else inside:
        with contextlib.suppress(OSError):
            size += os.lstat(f).st_size
    return size


@router.post("/api/trash/delete")
def delete_forever(request: Request, body: dict = Body(...)):
    """Delete for good: {"paths": [...]} or {"all": true}. Owner only; the page asks first. One that can't be deleted doesn't
    stop the others: it's named in "errors", as in what's put back, or what in it couldn't be, when it's a folder. Only when
    none of them went is the answer why not."""
    if not accounts.runs_it():
        raise HTTPException(403, "Only the owner can empty the Trash")
    before = organize.arrivals()
    if body.get("all"):
        paths = [e["path"] for e in trash_entries()]
    else:
        paths = _meant([str(p) for p in (body.get("paths") or [])][:5000])
    n = parts = size = 0
    errors: list[str] = []
    first: OSError | None = None
    with db.connect() as c:
        for p in paths:
            try:
                with organize.on_its_way(_in_trash(p)[0]):          # not while it's being put back, or what isn't out yet would be gone
                    rel, full = _in_trash(p)
                    # That isn't what was to go: it came there meanwhile. Or it's on its way still, in the other container or since
                    # OneNAS was stopped: what goes first is settled first (organize.recover)
                    if organize.came_since(before, rel) or organize.noted(c)(rel):
                        continue
                    takes = _size(full)
                    try:
                        _delete(c, full, what_it_can=True)
                    except OSError:
                        if (left := _size(full)) < takes:           # of a folder, what could go has gone
                            parts, size = parts + 1, size + takes - left
                        raise
                    organize.forget_kept(c, rel)
            except HTTPException:                                   # it isn't in there any more
                continue
            except organize.MoveError as e:
                errors.append(f"{_shown(p)}: {e}")
                continue
            except OSError as e:
                first = first or e
                errors.append(f"{_shown(os.path.relpath(e.filename, _root()) if e.filename else p)}: {e.strerror or e}")
                continue
            n, size = n + 1, size + takes
    if n or parts:
        went = [f"{n} item{'s' if n != 1 else ''}"] * bool(n) + [f"part of {parts} folder{'s' if parts != 1 else ''}"] * bool(parts)
        activity.log("delete", f"Deleted {' and '.join(went)} from the Trash for good ({size / 1e6:.1f} MB)", request)
    if first and not n:
        raise HTTPException(500, f"The NAS couldn't delete {'all of ' if parts else ''}that ({first.strerror or first}).")
    return {"deleted": n, "bytes": size, "errors": errors[:20]}


_not_there: set[str] = set()      # in trash_kept, and the file wasn't there when empty_old last looked


def _forget_emptied(conn) -> None:
    """What was kept about files that somebody deleted from the Trash without OneNAS (over the NAS's own file
    sharing) goes too. Only when they were gone the last time as well, and nothing is on its way there or back: a folder
    from another drive can be for hours, and what's kept goes ahead of it. And not while the drive one is back on is
    unplugged."""
    from . import storage
    global _not_there
    off = tuple(v + "/" for v in storage.offline(conn))
    away = {r["path"] for r in conn.execute("SELECT path FROM trash_kept").fetchall() if _gone(r["path"]) and not r["path"].startswith(off)}
    noted = organize.noted(conn)
    away = {p for p in away if not noted(p)}
    conn.execute("DELETE FROM trash_kept WHERE path = ANY(%s)", (list(away & _not_there),))
    _not_there = away - _not_there


def empty_old(conn=None):
    """Delete what's been in the Trash longer than Trash days. Called by the worker."""
    if conn is None:
        with db.connect() as c:
            return empty_old(c)
    if not os.path.isdir(_trash_root()):
        if scanner.main_there(conn):                    # somebody took all of it away. (An encrypted main folder isn't open yet)
            conn.execute("DELETE FROM trash_seen")
        return 0
    from . import changes
    before, n = organize.arrivals(), 0
    # (Trash days 0: nothing is that old.) It looks also when nothing is deleted now: what has gone meanwhile has to be known later
    over = _look(conn, time.time() - config.TRASH_DAYS * 86400 if config.TRASH_DAYS else 0)
    if changes.held(conn):
        return 0
    _forget_emptied(conn)
    for e in over:
        full = os.path.join(_root(), e["path"])
        try:
            with organize.on_its_way(e["path"]):
                # Still what was looked at, if this had to wait for somebody else, or the ones before it took long? What's
                # at that place by now may have come with a folder that went in whole a moment ago. So not when anything
                # has come there since, or when it has another date by now: that waits for the next hour. And not while a
                # note says that it's on its way: that's settled first (organize.recover).
                if not organize.came_since(before, e["path"]) and _came(full) == e["at"] and not organize.noted(conn)(e["path"]):
                    _delete(conn, full)
                    organize.forget_kept(conn, e["path"])
                    n += 1
        except (organize.MoveError, OSError):
            pass
    if n:
        activity.log("delete", f"Emptied {n} item{'s' if n != 1 else ''} that had been in the Trash over {config.TRASH_DAYS} days", conn=conn, who="")
    return n


UNFINISHED_DAYS = 2             # without a change for so long, nobody is writing to it any more


def _half(full: str) -> str:
    """Is this a thing that OneNAS never finished, by a name that only it gives (scanner.UNFINISHED) and by what's there? Then
    what it is: an "upload", an "attachment" or a "copy"."""
    name = os.path.basename(full)
    its = scanner.UNFINISHED.fullmatch(name)
    if not its or os.path.islink(full) or not os.path.exists(full):
        return ""
    if name.startswith(organize.TMP):           # a file too: up to 0.26.0 there was no folder around the copy of one
        return "copy"
    if kind := its[1] or its[2]:
        return {"upload": "upload", "mail": "attachment", "part": "attachment"}.get(kind, "copy") if os.path.isfile(full) else ""
    # Eight letters alone: the folder a scan is made searchable in (intake.make_searchable), which has nothing but these in it
    return "copy" if os.path.isdir(full) and {"page.png", "out.pdf"} >= set(os.listdir(full)) > set() else ""


def clear_unfinished(conn) -> int:
    """What OneNAS was in the middle of writing when it was stopped, or when the drive went, still has the hidden name it was
    written under. No list has it, and it would take up room for good. So it goes into the Trash, by a name that says what it
    is: somebody may want to see what's there of it, and it's deleted in its time like anything else in there. Not a copy that
    a note speaks of: that's cleared once its move is settled (organize.recover)."""
    from . import changes
    if changes.held(conn):
        return 0
    n, noted, copies = 0, organize.noted(conn), {f"{organize.TMP}{m['id']}" for m in organize._notes(conn)}
    for rel in organize._text(scanner.unfinished(conn)):
        full = os.path.join(_root(), rel)
        try:
            what = _half(full)
            if not what or posixpath.basename(rel) in copies or noted(rel):
                continue
            all_of_it = (full, *(os.path.join(d, x) for d, ds, fs in os.walk(full) for x in (*ds, *fs)))
            last = max(max(st.st_mtime, st.st_ctime) for st in map(os.lstat, all_of_it))
            if time.time() - last < UNFINISHED_DAYS * 86400:
                continue
            _guard(conn, rel)
            folder = os.path.isdir(full)
            (organize._as_above if folder else organize.match_owner)(full, os.path.dirname(full))       # for when it's put back
            rel = os.path.relpath(organize.place(full, os.path.join(os.path.dirname(full), f"Unfinished {what} {datetime.fromtimestamp(last).date()}")), _root())
            organize.move(conn, rel, partial(organize.trash_place, conn, rel), "folder_trash" if folder else "trash")
            n += 1
        except (HTTPException, organize.MoveError, OSError) as e:
            log.info("couldn't put %s into the Trash, which was never finished: %s", rel, getattr(e, "detail", e))
    if n:
        activity.log("move", f"Put {n} thing{'s' if n != 1 else ''} into the Trash that {'were' if n != 1 else 'was'} never finished: OneNAS was stopped, "
                             "or a drive went, in the middle of an upload or a copy", conn=conn, who="")
    return n


def _settle_moves() -> None:
    """Finish what a crash or a power cut stopped in the middle: the moves (organize.recover), and then what was known about
    files that are out of the Trash since."""
    try:
        with db.connect() as c:
            organize.recover(c)
        _finish()
    except Exception as e:
        log.warning("couldn't look for unfinished moves: %s", e)


def start(every=3600):
    def loop():
        time.sleep(5)
        _settle_moves()                                 # cut short by what made OneNAS restart
        time.sleep(115)
        while True:
            _settle_moves()
            try:
                with db.connect() as c:
                    config.refresh(c)
                    empty_old(c)
                    clear_unfinished(c)
            except Exception:
                pass
            time.sleep(every)
    threading.Thread(target=loop, name="trash", daemon=True).start()
