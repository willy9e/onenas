"""Your files off-site: the folders you choose, copied every night to the same place as OneNAS's
off-site backups (Settings → Backups → Off-site copy), encrypted with the same passphrase. Names
are encrypted too, so the storage company sees neither what's in your files nor what they're called.

There it keeps the current copy (files/current/<folder>) and, for FILES_OFFSITE_DAYS days, each
night's earlier versions and deleted files (files/versions/<date>/<folder>): a file you changed or
deleted by mistake, or one ransomware encrypted, can be got back as it was. After each copy a few
files are read back and compared with the ones here (the restore test). The copy of a folder that
isn't on the NAS right now (renamed, or on a drive that's unplugged) stays there as it is, and so does
that of a folder with nothing in it, as an encrypted one has until it's unlocked. That of a drive that
was taken off the list is never cleared out: see _how(). Nor is that of a drive whose
folder name another disk may have got, or of a folder on a NAS that was set up anew or had a backup
restored, until the owner says that the old files may go: see _others().

"Put back" copies a folder from there into _restored/<date>/ on the NAS; nothing of yours is
overwritten. By hand, on any computer with rclone, see README.md → Off-site backup.
"""
import hashlib
import json
import logging
import os
import random
import re
import stat
import threading
import time
from contextlib import suppress
from datetime import date, datetime, timedelta, timezone
from itertools import zip_longest
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request

from . import accounts, activity, config, db, offsite, organize

log = logging.getLogger("onenas.offsite_files")
router = APIRouter()
_lock = threading.Lock()
_put_lock = threading.Lock()                # around what's written down of folders being put back
_at_it: set[str] = set()                    # where this process is putting folders back to
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CHECK_FILES = 3
CHECK_MAX = 20 * 1024 * 1024
_began = float("inf")                       # when the round that's under way began to copy (run, which holds _lock all through it)
PUT_BACKS = 5                               # of how many folders that were put back the page tells
FEW = 5                                     # files of a copy that may be gone from the disk without it being taken for another one (_elsewhere)
ASK = 30                                    # of how many files at most the storage is asked when they were saved (_Look)
A_DAY = 26 * 3600                           # as far as all of a stick's dates can be off: exFAT keeps the time of day, and not where that is
# What says why a file couldn't be read or written, as the NAS has it, or why the storage wasn't reached: all that's told of one in a locked folder (_words)
REASON = re.compile(r": (permission denied|operation not permitted|input/output error|no such file or directory|no such device|file name too long|"
                    r"no space left on device|disk quota exceeded|read-only file system|structure needs cleaning|stale (?:nfs )?file handle|(?:is a|not a) directory|"
                    r"no route to host|network is unreachable|connection reset by peer|broken pipe|(?:connection|operation) timed out|TLS handshake timeout|"
                    r"server misbehaving|unexpected EOF)\b", re.I)
# Characters that rclone writes its own way (a carriage return as ␍, a byte that's no text as ‛ and a number): such a file has another name there
OWN_WAY = re.compile("[\x00-\x1f\x7f\ud800-\udfff\u201b\u2400-\u2426\uff0e\uff0f]")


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


def _all_in(name: str) -> str:
    """Everything in the folder of this name, as a pattern for rclone: the name as it's written, whatever characters it has."""
    return re.sub(r"([\\*?\[\]{}])", r"\\\1", name) + "/**"


def _inside(f: str) -> list[str]:
    """The chosen folders that are in this one by their names, each as it's called from here. Their own copies go to the same place
    there, into this one's."""
    top = _name(f) + os.sep
    return [n[len(top):] for n in map(_name, config.FILES_OFFSITE) if n.startswith(top)]


def _linked(f: str) -> list[str]:
    """The ones of them that are in it by a link, as patterns for rclone: as rclone skips links, this folder's copy would clear
    theirs out."""
    return ["/" + _all_in(n) for n in _inside(f) if _real(os.path.join(_name(f), n)) != os.path.join(_real(f), n)]


def _is_volume(conn, place: str) -> bool:
    """Whether that's the top of an added volume."""
    from . import storage
    with offsite._connection(conn) as c:
        return place in {d["name"] for d in storage.configured(c)}


def _at_top(conn, place: str) -> list[str]:
    """What's at the top of a chosen folder and the NAS's own because that's the top of an added volume: every "@…" folder there
    but the home folders (scanner.system_top). In a folder further down, or in the main folder, one of such a name is yours."""
    from . import scanner
    if not _is_volume(conn, place):
        return []
    try:
        return sorted(n for n in os.listdir(os.path.join(config.DATA_ROOT, place)) if scanner.system_top(n))
    except OSError:
        return []


def _is_own(rel: str, at_top: list[str]) -> bool:
    """Whether something in a chosen folder, by where it is from there, is the NAS's own or in what is: what _own's patterns say of it."""
    from . import scanner
    parts = rel.split(os.sep)
    return parts[0] in at_top or any(p in scanner.SYSTEM_DIRS for p in parts)


def _own(conn, place: str) -> list[str]:
    """The NAS's own folders in a chosen folder, as patterns for rclone: where it keeps Docker's storage, installed apps, snapshots,
    recycle bins and thumbnails, in whatever folder they are (scanner.SYSTEM_DIRS), and what's its own at the top of a volume
    (_at_top). Never your files, and Docker's alone can be a million: scans leave them all out, and so does the copy."""
    from . import scanner
    return [*map(_all_in, sorted(scanner.SYSTEM_DIRS)), *("/" + _all_in(n) for n in _at_top(conn, place))]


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
    """How the last copy went. An older OneNAS could write a name down in it that's no text (an old computer's letters), and no page, answer
    or mail can be sent with one in it: it's made fit for that here."""
    try:
        return json.loads(json.dumps(json.loads(db.get_state(conn, "files_offsite_status") or "null"), ensure_ascii=False).encode("utf-8", "replace"))
    except ValueError:
        return None


def _told(name: str, where: str, shut: list[str]) -> str:
    """What a file is called in what's said of a copy: one in a locked folder (by where it really is) as that folder, for what's in
    those isn't told, nor written down. And a name that an old computer wrote in its own letters is no text that a page can be sent."""
    return os.fsencode(next((x for x in shut if accounts._in(where, [x])), name)).decode("utf-8", "replace")


def _fault(said: str) -> str:
    """What OneNAS says itself when it's the storage that's at fault (offsite._plain): that names nothing, and rclone's words in brackets after it can."""
    return next((fault for fault in offsite.AT_FAULT if said.startswith(f"{fault} (")), "")


def _words(said: str, f: str, to: str = "") -> str:
    """rclone's words on a folder it couldn't copy (or put back into `to`), without the name of anything in a locked folder. rclone has a
    file's whole path in them, on the NAS or there, or where it is in the folder that it copies: from the locked folder on, only the
    reason is left. What OneNAS says itself stays: that the storage is at fault, or that it took too long (which has none of what's
    beside a name in rclone's words)."""
    from . import locked
    with db.connect() as c:
        shut = locked.folders(c)
    place, at = _place(f) or _name(f), []
    for x in shut:
        # All of the folder is in there, so any name can be one of those. Or it's called what rclone writes its own way, also in quotes: that isn't looked for
        if accounts._in(place, [x]) or (accounts._in(x, [place]) and (OWN_WAY.search(x) or re.search(r'["\\]', x) or not x.isprintable())):
            at.append((0, x))
        elif accounts._in(x, [place]):
            inside = "/".join(x.split("/")[place.count("/") + 1:])
            for way in (re.escape(os.path.join(config.DATA_ROOT, x)), re.escape(os.path.join(config.DATA_ROOT, to or place, inside)),
                        "files:(?:current|versions/[^/]+)/" + re.escape(os.path.join(_name(f), inside)), r"(?:(?<=[\s\"'(:])|^)" + re.escape(inside)):
                at += [(m.start(), x) for m in re.finditer(way + "/", said, re.I)]
    if not at or not re.search(r'[:/"]', said):
        return said
    here, x = min(at)
    why, before = REASON.findall(said), said[:here].rstrip("\"'")
    it = f"{'something' if before else 'Something'} in {x}, which is locked{': ' + why[-1] if why else ''}"
    if fault := _fault(said):
        return f"{fault} ({it[0].lower()}{it[1:]})" if why else fault
    return before + it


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


def _as_it_is(path: str) -> tuple[int, int, int] | None:
    """A file's size and its times, to tell whether it was saved again. None: it's no file (any more), or a link."""
    try:
        st = os.stat(path, follow_symlinks=False)
    except OSError:
        return None
    return (st.st_size, st.st_mtime_ns, st.st_ctime_ns) if stat.S_ISREG(st.st_mode) else None


def _moved(folder: str, top: str) -> bool:
    """Whether a folder in a chosen one (top) was renamed or moved since the copy began, or one that it's in. The files in it are as
    they were, with their dates, and only the folder's own time tells: there they're still under its old name."""
    while len(folder) > len(top):
        try:
            if os.stat(folder).st_ctime_ns > _began * 1e9:
                return True
        except OSError:                      # it's on its way right now
            return True
        folder = os.path.dirname(folder)
    return False


def _newer_there(rel: str, here: float) -> bool:
    """Whether the copy of a file is a newer one than the one here, or may be: the storage doesn't say when it was saved."""
    try:
        return (_saved(f"files:current/{rel}") or 0) > here + 2
    except (RuntimeError, offsite.Slow):
        return True


def restore_check(fs: list[str]) -> dict:
    """Read a few files back from there and compare them with the ones here. Not a link: rclone doesn't follow those. Nor one in
    a folder that's the NAS's own: those aren't copied (_own). Nor one whose name rclone writes its own way (OWN_WAY): under the name
    it has here there's none. Nor a file that was saved again, renamed or put here since the copy began, itself or with its folder, or
    is while it's read back, or one that left a newer one there in its place (_how): it differs from its copy, or has none yet, and
    nothing is wrong with either. Another one is read back in its place, a few times: where every file changes all the time, the storage
    isn't read all night. "bad" names what differs, and of one in a locked folder only that folder (_told)."""
    from . import locked, scanner
    root = config.DATA_ROOT
    with db.connect() as c:
        shut = locked.folders(c)
        leaves = {os.path.join(root, f) for f in fs if "--update" in _how(c, f, _place(f) or "")}
    pool = []
    for f in fs:
        top = os.path.join(root, f)
        at_top = _at_top(None, _place(f) or "")
        for dirpath, dirs, names in os.walk(top):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d not in scanner.SYSTEM_DIRS and not (dirpath == top and d in at_top)]
            pool += [(os.path.join(dirpath, n), top) for n in names if not n.startswith(".")]
            if len(pool) > 5000:
                break
    random.shuffle(pool)
    checked, bad, tries = 0, [], CHECK_FILES * 3
    for p, top in pool:
        if checked >= CHECK_FILES or not tries:
            break
        was, rel = _as_it_is(p), os.path.relpath(p, root)
        if not was or not 0 < was[0] <= CHECK_MAX or max(was[1:]) > _began * 1e9 or OWN_WAY.search(rel):
            continue
        tries -= 1
        told = _told(rel, os.path.relpath(os.path.join(os.path.realpath(top), os.path.relpath(p, top)), os.path.realpath(root)), shut)
        try:
            got = offsite._rclone(["hashsum", "sha256", "--download", f"files:current/{rel}"], timeout=1800).split()
        except offsite.NotThere:             # storage by buckets knows no folders, so it has none to miss: there it just says nothing
            got = []
        except RuntimeError as e:
            if told not in shut:
                raise
            raise RuntimeError(_fault(str(e)) or f"Something in {told}, which is locked, couldn't be read back"
                               + "".join(f": {why}" for why in REASON.findall(str(e))[-1:])) from None
        try:
            same = bool(got) and got[0] == _sha(p)
        except OSError:                      # it went while it was read back
            continue
        if not same and (_as_it_is(p) != was or (top in leaves and _newer_there(rel, was[1] / 1e9) if got else _moved(os.path.dirname(p), top))):
            continue
        checked += 1
        if not same:
            bad.append(told)
    return {"ok": not bad, "checked": checked, "bad": bad}


def _leads(link: str, places: list[tuple[str, str]]) -> str | None:
    """Where a link leads. One that was made on the NAS with a whole path (ln -s /volume1/…) has it as the NAS knows it, and in here
    there's nothing at that place: places are the main folder and the added volumes, by their path on the NAS and by where they are
    here. None: it's somewhere on the NAS that OneNAS doesn't see."""
    from . import storage
    to = os.path.realpath(link)
    at = None if os.path.lexists(to) else next(((path, here) for path, here in places if storage._within(to, path)), None)
    if at:
        to = os.path.realpath(os.path.join(at[1], os.path.relpath(to, at[0])))
    return to if storage._within(to, os.path.realpath(config.DATA_ROOT)) else None


def _links(done: list[str]) -> list[str]:
    """The links in the folders that were copied which lead to something that isn't in one of them. rclone passes over a link,
    and so it should (one may lead into a folder that's locked, or somebody else's), so what such a link leads to isn't off-site
    at all, though it's in the folder for whoever looks into it. Each by where it is, and one in a locked folder by that folder:
    what's in those isn't told, nor written down. Where it leads is only looked at, not gone into. Not the ones in what a copy
    leaves out, nor one that leads nowhere."""
    from . import locked, scanner, storage
    with db.connect() as c:
        shut, volumes = locked.folders(c), storage.configured(c)
    places = [(d["path"], os.path.join(config.DATA_ROOT, d["name"])) for d in volumes]
    if storage.host_root() != "/":
        places.append((storage.host_root(), config.DATA_ROOT))
    places.sort(key=lambda p: -len(p[0]))          # the main folder can be in a part of an added volume
    root = os.path.realpath(config.DATA_ROOT)
    tops = [(_real(f), _at_top(None, _place(f) or "")) for f in done]
    copied = lambda to: any(storage._within(to, t) and not _is_own(os.path.relpath(to, t), at_top) for t, at_top in tops)
    out: dict[str, str] = {}                      # by where they really are: a chosen folder can be in another one
    for f, (top, at_top) in zip(done, tops):
        folders = [top]
        while folders:
            d = folders.pop()
            try:
                with os.scandir(d) as inside:
                    for e in inside:
                        if e.is_symlink():
                            to = _leads(e.path, places)
                            if to is None or (os.path.exists(to) and not copied(to)):
                                out[e.path] = _told(os.path.join(_name(f), os.path.relpath(e.path, top)), os.path.relpath(e.path, root), shut)
                        elif (e.is_dir(follow_symlinks=False) and not e.name.startswith(".onenas-") and e.name not in scanner.SYSTEM_DIRS
                              and not (d == top and e.name in at_top)):
                            folders.append(e.path)
            except OSError:                      # a folder that can't be read, or that went meanwhile: the copy went well all the same
                continue
    return sorted(out.values())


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


def _tops(f: str) -> set[str]:
    """The top folders that a chosen folder is in: by its name, and by where it really is when that's a link."""
    return {p.split(os.sep)[0] for p in (_name(f), os.path.relpath(_real(f), os.path.realpath(config.DATA_ROOT)))}


def _whose(f: str, volumes: set[str]) -> str:
    """The name that a chosen folder's copy is asked about by (_others): the added volume it's on, also by a link, or else its top folder."""
    where = os.path.relpath(_real(f), os.path.realpath(config.DATA_ROOT)).split(os.sep)[0]
    return where if where in volumes else _name(f).split(os.sep)[0]


def _written(conn) -> dict[str, Any]:
    """What's written down of whose copies are there, as it is."""
    try:
        v = json.loads(db.get_state(conn, "files_offsite_other") or "null")
    except ValueError:
        return {}
    return v if isinstance(v, dict) else {}


def _others(conn) -> dict[str, Any]:
    """The copies there that may be another disk's, by the names that _whose gives. "asked": Drives & folders gave a volume its place on the
    NAS (may_be_another), or another filesystem is there now (_another_here), and nobody has looked yet whether what's here now is what was
    copied; with the moment. "first": the same for a volume, or for what's in the main folder, that nothing was written down of yet, as an
    older OneNAS didn't. "kept": it was looked at, and not all of the copy is here (_elsewhere); with the day of that moment. The disk from
    before may have broken, with its files nowhere else any more, so nothing is cleared out of that copy, nor any of the nights since then
    (prune), until the owner says that they may go (follow). "disks": the filesystem each volume was on the last night, and the main
    folder's under "". "there": where copies went that night (_address), or nothing after a restore. "known": the chosen folders whose
    copies there are this NAS's own. What's there of another one is from a NAS before this, or from before OneNAS was set up anew or the
    folder was left out for a while: it's looked at as well before the first night that it's copied. Only volumes that are on the list: the
    copy of one that's taken off stays as it is anyway (_how), and it's asked about again when it comes back."""
    from . import storage
    v, volumes = _written(conn), {d["name"] for d in storage.configured(conn)}
    on = {"", *volumes, *({_whose(f, volumes) for f in config.FILES_OFFSITE} - {*storage.former(conn), *storage.removed(conn)})}
    named = lambda k: {n: at for n, at in v[k].items() if n in on} if isinstance(v.get(k), dict) else {}
    chosen = {_name(f) for f in config.FILES_OFFSITE}
    return {**{k: named(k) for k in ("asked", "first", "kept", "disks")}, "there": v.get("there"), "known": [n for n in v.get("known") or [] if n in chosen]}


def _address() -> str:
    """Where copies go to, to tell whether it's another place than on the last night. Nobody has to read it, so it's only a digest."""
    at = [config.OFFSITE_KIND, config.OFFSITE_PATH, *([config.OFFSITE_HOST, config.OFFSITE_PORT, config.OFFSITE_USER] if config.OFFSITE_KIND == "sftp" else
                                                      [config.OFFSITE_ENDPOINT, config.OFFSITE_BUCKET])]
    return hashlib.sha256(json.dumps(at).encode()).hexdigest()[:16]


def may_be_another(conn, names: list[str]) -> None:
    """Drives & folders says that these volumes have just come onto the list, or to another place on the NAS: what's there under
    their names may be another disk's from now on. Within its own change of the list, so that neither is saved without the other."""
    if names:
        other, at = _others(conn), datetime.now(timezone.utc).isoformat()
        db.set_state(conn, "files_offsite_other", json.dumps({**other, "asked": {**other["asked"], **{n: at for n in names}}}))


def after_a_restore(conn) -> None:
    """The files are said to be here, after a backup of OneNAS was restored (movein.ready). They can be from an older backup than the copies
    are, or not all of them, on a new NAS or the same one, and the alarm says nothing of what differs then: none of the copies is known
    to be this NAS's own any more, so each is looked at before the first night."""
    db.set_state(conn, "files_offsite_other", json.dumps({**_written(conn), "there": ""}))


def _another_here(conn, away: set[str]) -> None:
    """The disk that's put in for a broken one gets the same place from most NASes (/volume2 again), and then there's nothing to
    choose in Drives & folders. But it's another filesystem than on the last night: that's asked about like another place. So is the
    main folder's, which moves to a new NAS together with OneNAS. This only ever asks. What tells is what's on the disk, so a NAS that
    says the wrong thing here, or nothing, does no harm."""
    from . import storage
    volumes = {d["name"] for d in storage.configured(conn)}
    now = {n: storage.filesystem(n) for n in {"", *volumes} - away}
    with conn.transaction():
        conn.execute("SELECT 1 FROM state WHERE key = 'drives' FOR UPDATE")               # a choice of volumes made this moment waits for this
        other, at = _others(conn), datetime.now(timezone.utc).isoformat()
        was, theirs = other["disks"], {_whose(f, volumes) for f in config.FILES_OFFSITE}
        another = {n for n, fs in now.items() if n in was and storage.apart(was[n], fs)}
        ask = another - {""} | (theirs - volumes if "" in another else set())
        known = other["known"] if other["there"] == _address() else []                    # anywhere else, nothing is this NAS's own
        if other["there"] is None and (db.get_state(conn, "files_offsite_day") or (status(conn) or {}).get("state") in ("done", "failed", "running")):
            known = sorted({_name(f) for f in config.FILES_OFFSITE})                      # an older OneNAS copied them, and wrote nothing down of it
        db.set_state(conn, "files_offsite_other", json.dumps({
            **other, "asked": {**dict.fromkeys(ask, at), **other["asked"]},               # one that's asked already keeps its moment
            "first": {**dict.fromkeys(volumes & theirs & {*now} - {*was} | (set() if "" in was else theirs - volumes), at), **other["first"]},
            # what's known of a disk stays known on a night on which the NAS doesn't say it
            "disks": {**was, **{n: [a or b for a, b in zip_longest(fs, was[n])] if n in was and n not in another else fs for n, fs in now.items()}},
            "there": _address(), "known": known}))


def _listed(there: str, *how: str):
    """What's in a folder there, one after the other: how big each thing is (as it's here, not as it's encrypted) and its name. A folder's
    ends with a slash."""
    for line in offsite._rclone(["lsf", "--format=sp", *how, there], timeout=24 * 3600 if how else 600).split("\n"):
        size, _, name = line.partition(";")
        if name:
            yield int(size) if size.isdigit() else -1, name


def _saved(there: str) -> float | None:
    """When the file that this is the copy of was saved. Asked for one by one: storage by buckets keeps that with each file, not in its lists.
    None: it isn't there any more, or the storage doesn't know."""
    try:
        return datetime.fromisoformat(json.loads(offsite._rclone(["lsjson", "--no-mimetype", there], timeout=600))[0]["ModTime"]).timestamp()
    except (offsite.NotThere, ValueError, LookupError, TypeError):
        return None


class _Look:
    """What comes of comparing the files there with the ones here (_compared): how many there are, how many aren't here, and which are
    here with another size or the same one. Of those a few, picked blindly, for the storage to be asked when they were saved."""

    def __init__(self) -> None:
        self.met = self.gone = self.other = self.same = 0
        self.others: list[tuple[str, float]] = []
        self.sames: list[tuple[str, float]] = []

    def meet(self, there: str, size: int, here: str) -> None:
        self.met += 1
        try:
            st = os.stat(here, follow_symlinks=False)
        except (OSError, ValueError):
            self.gone += 1
            return
        if size < 0 or not stat.S_ISREG(st.st_mode):
            return
        alike = st.st_size == size
        self.same, self.other = self.same + alike, self.other + (not alike)
        some, n = (self.sames, self.same) if alike else (self.others, self.other)
        if len(some) < ASK:
            some.append((there, st.st_mtime))
        elif (i := random.randrange(n)) < ASK:
            some[i] = there, st.st_mtime

    def older(self) -> float:
        """How many files are here only as they were before they were copied, as far as the few that are asked about tell. One that was saved
        since is the newer one here, and nothing is wrong with that. Where most of the others have a new date though they're as big as
        ever, the disk was filled by something that doesn't keep dates: they tell nothing then, and each that's bigger or smaller may be an
        older one. (An hour or two is what a stick with exFAT is off by when the clocks change, and up to a day when the NAS is told
        where it is.)"""
        since = lambda some: [at - then for there, at in some if (then := _saved(there)) is not None]
        of_all = lambda by, than, n: sum(x < -than for x in by) * n / max(len(by), 1)
        by = since(self.sames)
        if len(by) > FEW and sum(x > A_DAY for x in by) * 2 > len(by):
            return self.other
        return of_all(by, A_DAY, self.same) + of_all(since(self.others), 2 * 3600, self.other)


def _compared(fs: list[str], enough: bool = False) -> _Look:
    """Looks for every file that's there of these chosen folders on the NAS (the copy lists them all each night anyway). One folder is listed
    after the other, for the memory's sake: there can be a million files. enough: more than a few that are missing tell all."""
    from . import scanner
    seen, hidden = _Look(), _Look()
    for f in fs:
        here, there, volume = os.path.join(config.DATA_ROOT, f), f"files:current/{_name(f)}", _is_volume(None, _place(f) or "")
        try:
            tops = list(_listed(there))
        except offsite.NotThere:
            continue                         # nothing of it was ever copied
        # What an older OneNAS sent there of the NAS's own (_own) tells nothing: a snapshot is gone after a week
        at_top = [n[:-1] for _, n in tops if n.endswith("/") and volume and scanner.system_top(n[:-1])]
        for big, top in tops:
            inside = [(big, "")]             # it's a file
            if top.endswith("/"):
                if _is_own(top[:-1], at_top):
                    continue
                inside = _listed(f"{there}/{top[:-1]}", "--recursive", "--files-only")
            for size, rel in ((size, top + n) for size, n in inside):
                name = rel.rpartition("/")[2]
                # Nor does a .DS_Store, which is on every disk. And some have another name here, as rclone writes them its own way (a Mac's
                # folder has its picture in "Icon" with a carriage return, which is lost on the way).
                if name in (".DS_Store", "Icon") or name.startswith("._") or OWN_WAY.search(rel) or _is_own(rel, at_top):
                    continue
                (hidden if rel.startswith(".") or "/." in rel else seen).meet(f"{there}/{rel}", size, os.path.join(here, rel))
                if seen.gone > FEW and enough:
                    return seen
    return seen if seen.met else hidden      # hidden ones count only when they're all there is: caches and the like come and go


def _elsewhere(f: str, first: bool = False) -> bool:
    """Whether a part of what's there of a chosen folder isn't in it on the NAS: its copy is another disk's then, or this one's from
    before that part went. The same disk at another place has it all, but for the odd file that was deleted since the last copy.
    A new one can have nearly all of it too, as much as could still be read from the old one, or all of it as it was when an older
    backup was made, and it's the rest that's off-site and nowhere else. So more than a few files that are missing or older here are
    enough, or one in ten of a small copy: when it's the same disk after all, the owner can say so, and nothing is lost meanwhile. So is
    it when most files are bigger or smaller than there: another stick from the same camera. first: nothing says that it is another
    disk, only that nothing is known of the one that was copied, so what was deleted on an ordinary day has to pass: it takes more than
    one in ten that are missing, and more than a few, or most of them."""
    seen = _compared([f], enough=not first)
    many = lambda n: n > FEW or n * 10 > seen.met
    if seen.gone * 2 > seen.met or (many(seen.gone) if not first else seen.gone > FEW and seen.gone * 10 > seen.met):
        return True
    if seen.other > FEW and seen.other * 2 > seen.met:
        return True
    old = seen.older()
    return many(old if first else old + seen.gone)


def _main_elsewhere(fs: list[str]) -> bool:
    """The same for the chosen folders of the main folder, when nothing is known of the disk that was copied. It's one disk, so they tell
    together: what's done in one of them on an ordinary day (an inbox is emptied, dumps are written anew) is little of it all."""
    seen = _compared(fs)
    return seen.gone > FEW and seen.gone * 10 > seen.met or seen.older() > FEW


def _tell_apart(conn, fs: list[str]) -> None:
    """Looks at the copies that may be another disk's (_others): is what's here now what is off-site? A volume that's asked about not
    before OneNAS has started with what was chosen in Drives & folders: until then the disk from before may be what's mounted, and its
    files would all be found. (Of the others nothing says that they'll be another one then.) One that isn't connected waits as well.
    Where not all of what's there of a chosen folder is here, its copy is kept. That's decided once: after a night that only added to
    the copy, both disks' files are in it. fs: the folders that are about to be copied, for the page: with a big volume the look takes a
    while."""
    from . import storage, tasks
    with offsite._connection(conn) as c:
        volumes, away = {d["name"] for d in storage.configured(c)}, {*storage.offline(c), *storage.removed(c)}
        _another_here(c, away)
        other = _others(c)
        away |= {*storage.former(c), *(volumes & {*other["asked"]} if storage.applied() != storage._digest(storage.configured(c)) else ())}
    look: dict[str, list[str]] = {}          # by whose copy it is, and with nothing of it chosen there's no copy to tell it by: asked again when there is
    for f in config.FILES_OFFSITE:
        name = _whose(f, volumes)
        doubt = name in other["asked"] or _name(f) not in other["known"]
        if name not in away and (doubt or name in other["first"]):
            look.setdefault(name if doubt or name in volumes else "", []).append(f)       # "": those of the main folder, all together
    for name, chosen in look.items():
        # One in the main folder that isn't there says nothing of the disk: it was renamed, or it isn't back yet on a new one. Its copy stays as it is
        # meanwhile (_copied), and it's looked at when it's there again
        theirs = [f for f in chosen if name in volumes or _place(f)]
        if not theirs:
            continue
        names, what = {_whose(f, volumes) for f in theirs}, name or "the main folder"
        _status(conn, state="running", message=f"Looking whether what's in {what} is still what was copied", folders=fs)
        since = next((at for k in ("asked", "first") for n, at in other[k].items() if n in names), None)
        try:
            with tasks.running("offsite", what):
                another = (any(_elsewhere(f, first=name not in other["asked"] and _name(f) in other["known"]) for f in theirs) if name else
                           _main_elsewhere(theirs))
        except (RuntimeError, offsite.Slow) as e:
            why = str(e)
            for f in theirs:
                why = _words(why, f)
            if not _answers():
                raise RuntimeError(why) from None
            log.info("couldn't look whether what's in %s is still what was copied: %s", what, why)
            continue                         # till it can be told, its copy is only added to (_how), and the other folders are copied as ever
        with offsite._connection(conn) as c, c.transaction():
            c.execute("SELECT 1 FROM state WHERE key = 'drives' FOR UPDATE")          # a choice of volumes made this moment waits for this
            now = _others(c)
            if any(now["asked"].get(n) != other["asked"].get(n) for n in names):      # it was given yet another place meanwhile: that's looked at the next time
                continue
            day = (datetime.fromisoformat(since) if since else datetime.now()).astimezone().date().isoformat()       # as the nights are called
            left = {k: {n: at for n, at in now[k].items() if n not in names} for k in ("asked", "first")}
            db.set_state(c, "files_offsite_other", json.dumps({**now, **left, "known": sorted({*now["known"]} - {*map(_name, chosen)} | {*map(_name, theirs)}),
                                                                "kept": {**dict.fromkeys(names, day), **now["kept"]} if another else now["kept"]}))
        if another:
            log.info("not all of what's off-site of %s is in it now: its copy is only added to", what)
            activity.log("system", f"Off-site: not all of what was copied of {what} is in it now, or only as an older version, so nothing is cleared out of its copy", who="")


def _kept(conn) -> list[str]:
    """What has a chosen folder in it whose copy is kept as it is, and only added to (_others): volumes, and top folders of the main folder."""
    return sorted(n for n in _others(conn)["kept"] if any(n in _tops(f) for f in config.FILES_OFFSITE))


def _kept_says(names: list[str]) -> str:
    """For the page, in the words of the copy: the iPhone app shows those as they come, and an older one has no button for it."""
    disk, it, copy = ("another disk's", "it", "its copy") if len(names) == 1 else ("other disks'", "them", "their copies")
    return (f"What's in {', '.join(names)} may be {disk} now: when OneNAS looked, not all of what was copied of {it} before was in {it}, or only as an older version. "
            f"So nothing is cleared out of {copy}. What's there now is added to {it}, and files that this replaces are kept as earlier versions, until you press "
            "“The old files may go” in the web app (Settings → Backups)")


def _bare(place: str) -> bool:
    """Whether there's nothing in a chosen folder but what a NAS or a Mac leaves in one: a shared folder that's encrypted and not
    unlocked, or a disk mounted in the main folder that isn't there, looks just like one that somebody emptied."""
    from . import scanner
    for _, dirs, names in os.walk(os.path.join(config.DATA_ROOT, place)):
        if any(n not in (".DS_Store", "Icon\r") and not n.startswith(("._", ".onenas-")) for n in names):
            return False
        dirs[:] = [d for d in dirs if d not in scanner.SYSTEM_DIRS and not d.startswith(".onenas-")]
    return True


def _how(conn, f: str, place: str) -> list[str]:
    """What rclone is to do: "sync", so that the copy is as the folder is now, without what's gone from it. Not when there's nothing in
    the folder (_bare): what's there stays until there is something here again. Not where a volume was that's
    off the list now (storage.former): all of the volume's would go for the little that's in a folder of its name, and it may have
    broken, with its files nowhere else any more. That little is added to them. Nor on a volume that another disk may have taken
    the place of, or for a folder whose copy may be from another NAS (_others): what's there may be all that's left of the old one, and
    the new one's files are added to it. Before that has been looked at, and where it never is, a file that's older here doesn't take the
    newer one's place there either (--update). That would be gone after the days set, as only a copy that's known to be another one's has
    its nights kept (prune), and whoever looks the night after finds the two alike."""
    from . import storage
    with offsite._connection(conn) as c:
        other, former = _others(c), storage.former(c)
    tops = {p.split(os.sep)[0] for p in (_name(f), place)}
    if _name(f) not in other["known"] or tops & {*former, *other["asked"], *other["first"]}:
        return ["copy", "--update"]
    return ["copy"] if tops & {*other["kept"]} or _bare(place) else ["sync"]


def _hold_came() -> bool:
    """Asked every now and then while a folder is copied (offsite.stopped_when), with a connection for just that look: the
    copying takes hours, and the pages need the connections meanwhile."""
    from . import changes
    try:
        with db.connect() as c:
            return bool(changes.held(c))
    except Exception:                    # the database is away for a moment: that's no word to stop on
        return False


def _copied(conn, f: str, today: str) -> bool | None:
    """Copy one folder there. False when it isn't on the NAS (any more), None when a hold came: its copy stays as it is by then.
    Something that can't be read is tried again, three times in all. rclone would do that by itself, but not look whether the
    folder is still there, and a stick that was pulled out can read as an empty folder: the next try would clear out its copy.
    The Trash needn't be left out: that's _to_delete at the top, and one of that name inside a chosen folder is yours."""
    tries = 3
    while (place := _place(f)) and f in folders():
        if _held(conn):
            return None
        try:
            (how, *more), linked = _how(conn, f, place), _linked(f)
            # An app's data in @appdata can be chosen by itself: its copy is in this one's, in a place that this one leaves out
            others_in_it = bool(linked) or any(_is_own(n, _at_top(conn, place)) for n in _inside(f))
            # A hold that comes while it's copied ends the copying: a big folder takes hours, in which good copies would go on being
            # replaced by what has just changed all at once. Where a file is there whole or not at all, that is: over SFTP rclone
            # writes straight into the file, and one that's cut off would stay in the copy as half of itself. There it's copied to its end.
            with offsite.stopped_when(_hold_came if config.OFFSITE_KIND == "s3" else None):
                offsite._rclone([how, os.path.join(config.DATA_ROOT, place), f"files:current/{_name(f)}",
                                 "--backup-dir", f"files:versions/{today}/{_name(f)}", "--exclude", ".onenas-*/**",
                                 # and the files OneNAS is still writing, an upload under way: half of one is no use there
                                 "--exclude", ".onenas-*",
                                 *[a for p in (*linked, *_own(conn, place)) for a in ("--exclude", p)],
                                 # What an older OneNAS sent there of the NAS's own goes like anything that's gone from the folder: kept
                                 # for the days set. Not where another chosen folder's copy is in what's left out, which would go with it.
                                 *(["--delete-excluded"] if how == "sync" and not others_in_it else []), *more, "--retries", "1"], timeout=24 * 3600)
            return True
        except offsite.Stopped:              # for a hold, which the top of the loop finds and says; if it's lifted again by then, once more
            continue
        except RuntimeError as e:
            tries, why = tries - 1, _words(str(e), f)
            if not tries:
                raise RuntimeError(why) from None
            log.info("copying %s off-site: %s", f, why)
    return False


def _answers() -> bool:
    """Whether the storage can be asked at all, after a folder couldn't be copied. If it can't, that's what is wrong, and the
    folders after it would each wait for it in turn."""
    try:
        versions()
        return True
    except (RuntimeError, offsite.Slow):
        return False


def _not_copied(done: list[str], failed: list[tuple[str, str]]) -> str:
    """What's said of a night on which folders couldn't be copied: which ones, and why."""
    names, whys = [f for f, _ in failed], {why for _, why in failed}
    if len(whys) == 1:
        said = f"{', '.join(names[:3])}{f' and {len(names) - 3} more' if len(names) > 3 else ''} {'wasn' if len(names) == 1 else 'weren'}'t copied: {failed[0][1]}"
    else:
        said = "Not copied: " + "; ".join(f"{f} ({why[:150]})" for f, why in failed[:3]) + (f"; and {len(failed) - 3} more" if len(failed) > 3 else "")
    return f"Copied {len(done)} of {len(config.FILES_OFFSITE)} folders. {said}" if done else said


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
    global _began
    fs: list[str] = []
    done: list[str] = []
    failed: list[tuple[str, str]] = []   # the folders that couldn't be copied, each with the reason
    alert = ""
    try:
        fs = folders()
        _tell_apart(conn, fs)
        t0 = _began = time.time()
        for i, f in enumerate(fs):
            _status(conn, state="running", message=f"Copying {f} ({i + 1} of {len(fs)})", folders=fs)
            from . import tasks
            try:
                with tasks.running("offsite", f):
                    there = _copied(conn, f, today)
            except (RuntimeError, offsite.Slow) as e:
                # One folder that can't be copied (a file in it that nobody may read) isn't the end of the ones after it: they were
                # never copied then, night after night. Unless it's the storage that has gone away.
                if not _answers():
                    raise
                failed.append((f, str(e)))
                log.info("copying %s off-site failed: %s", f, e)
                continue
            if there is None:            # a hold came in the hours that the ones before it took: the rest stays here
                return None
            if there:                    # if not, its drive went meanwhile, or while it was copied
                tasks.done("offsite", 1)
                done.append(f)
        if _held(conn):                  # it came during the last one: the old nights stay there
            return None
        if failed:                       # not a night that's done: no old night is cleared out, and it's tried again
            raise RuntimeError(_not_copied(done, failed))
        if not done:                     # not a copy that went well: nothing of yours went there tonight
            raise RuntimeError(_none_there())
        gone = prune(conn)
        check = restore_check(done)
        links = _links(done)
        with offsite._connection(conn) as c:
            db.set_state(c, "files_offsite_day", today)
        n, chosen = len(done), len(config.FILES_OFFSITE)
        what = f"{n} of {chosen} folders" if n < chosen else f"{n} folder{'s' if n != 1 else ''}"
        msg = f"Copied {what} in {max(1, int(time.time() - t0))} s"
        if not check["ok"]:
            msg += f", but {len(check['bad'])} file{'s' if len(check['bad']) != 1 else ''} read back differently: {', '.join(check['bad'][:3])}"
        if links:                        # or "Copied 1 folder" reads as if all that's in it were there now
            shown = list(dict.fromkeys(links))[:3]          # a locked folder stands for all of its links
            more = sum(x not in shown for x in links)
            msg += (f". {len(links)} link{'s' if len(links) != 1 else ''} in {'it' if n == 1 else 'them'} lead{'s' if len(links) == 1 else ''} to what isn't in a "
                    f"chosen folder, and that isn't copied: {', '.join(shown)}{f' and {more} more' if more else ''}")
        if bare := [f for f in done if _bare(f)]:
            msg += (f". There's nothing in {', '.join(bare[:3])}{f' and {len(bare) - 3} more' if len(bare) > 3 else ''} right now, so "
                    f"{'its copy stays as it is' if len(bare) == 1 else 'their copies stay as they are'}")
        _status(conn, state="done" if check["ok"] else "failed", message=msg, folders=done, versions_removed=gone, check=check)
        activity.log("system", f"Copied {n} folder{'s' if n != 1 else ''} off-site", who="")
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
    from . import locked
    for p in lost:
        _ended(conn, p, "it was cut short when OneNAS restarted")
        locked.not_there(conn, [x for x in locked.folders(conn) if accounts._in(x, [p["to"]])])         # what was to be locked there, and hadn't come yet
        # What had come by then is given to whom the main folder belongs to, as at the end of any other. Beside the start of
        # OneNAS, as it can be a lot
        threading.Thread(target=organize.hand_over, args=(os.path.join(config.DATA_ROOT, os.path.dirname(p["to"])),), daemon=True).start()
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
            notify.tell("Off-site copy problem", text, "#/settings/backups", "backup", "high")
    except Exception:
        pass


def versions() -> list[str]:
    """The nights kept there (newest first). A storage that can't be asked raises: that isn't one with none."""
    try:
        out = offsite._rclone(["lsf", "files:versions", "--dirs-only"], timeout=600)
    except offsite.NotThere:             # nothing has changed or been deleted since the first copy
        return []
    return sorted((d.strip("/") for d in out.split() if DAY.match(d.strip("/"))), reverse=True)


def prune(conn=None) -> int:
    """Remove nights older than FILES_OFFSITE_DAYS. Returns how many went. None goes of those since there may be another disk whose
    copy is kept (_others): where the new one has another file under the name of an old one, or an older one that was put back onto
    it, the old one is in the night on which that was copied, and nowhere else."""
    with offsite._connection(conn) as c:
        kept = _others(c)["kept"]
        since = [kept[n] for n in _kept(c)]
    cut = min([(date.today() - timedelta(days=config.FILES_OFFSITE_DAYS)).isoformat(), *since])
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
    """The folders being put back now ("going"), how the one that ended last went ("last"), and that one with the few that
    ended before it ("ended", the newest first)."""
    try:
        return json.loads(db.get_state(conn, "files_offsite_put_backs") or "null") or {"going": [], "last": None}
    except ValueError:
        return {"going": [], "last": None}


def _lately(put: dict) -> list[dict]:
    """The ones that ended, the newest first. An older OneNAS wrote down the last one only."""
    return put.get("ended") or [p for p in [put["last"]] if p]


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
    """Write down how it went: on the page and in History. The few that ended before it stay on the page beside it: two that
    were asked for one after the other can both have ended by the time somebody looks, and the first may be the one that
    failed. Not an earlier try of this same folder and night, which this one is the word on now; nor what had ended a day
    and more before this one was asked for, which was on the page then."""
    if error and os.path.isdir(os.path.join(config.DATA_ROOT, one["to"])):        # it looks like the whole folder, and isn't
        error = f"{error.rstrip('. ')}. What had come by then is in {one['to']}: put it back again to get all of it."
    went = {**one, "at": _now(), "ok": not error, **({"error": error} if error else {})}
    since = (datetime.fromisoformat(one["at"]) - timedelta(days=1)).isoformat(timespec="seconds")
    with _put_lock:
        put = _put_backs(conn)
        going = [p for p in put["going"] if p["to"] != one["to"]]
        before = [p for p in _lately(put) if (p["folder"], p["night"]) != (one["folder"], one["night"]) and p["at"] >= since]
        db.set_state(conn, "files_offsite_put_backs", json.dumps({"going": going, "last": went, "ended": [went, *before][:PUT_BACKS]}))
    activity.log("system", f"Putting back {one['folder']} failed: {error}" if error else f"Put back {one['folder']} into {one['to']}", who="", conn=conn)


def _shown(conn) -> tuple[dict | None, list[dict], list[dict]]:
    """The status as the apps read it, with how the folder put back last went as "restored"; the ones being put back; and
    the last one with the few that ended before it. The iPhone app takes one that failed for the end of the one it asked
    for when the folder and night are the same, so what the last try came to isn't shown while that same one is tried again."""
    from . import changes
    st, put = status(conn) or {}, _put_backs(conn)
    if st.get("state") == "held":                 # as it is now: that hold may have been lifted since, or be another one
        h = changes.held(conn)
        st["message"] = changes.waits(h) if h else "On hold no longer: it goes on at night, or when you press Copy now."
    elif st.get("state") == "done" and (kept := _kept(conn)):          # as it is now too: the owner may have said that they may go
        st["message"] = f"{st.get('message') or 'Copied'}. {_kept_says(kept)}"
    old = st.pop("restored", None)                # an older OneNAS kept it in the status, whose time was then its own
    last = put["last"] or (old and {**old, "at": st["at"]})
    tried_again = {(p["folder"], p["night"]) for p in put["going"]}
    ended = [p for p in _lately(put) or ([last] if last else []) if (p["folder"], p["night"]) not in tried_again]
    if last and (last["folder"], last["night"]) not in tried_again:
        st = {**(st if "state" in st else {"at": last["at"]}), "restored": last}
    return (st if "state" in st or "restored" in st else None), put["going"], ended


# ---------------------------------------------------------------- Settings → Backups
@router.get("/api/offsite/files")
def get_files():
    from . import locked
    with db.connect() as c:
        st, putting, put_back = _shown(c)
        kept = _kept(c)
        shut = locked.folders(c)
    there, told = folders(), locked.unsaid(None, put_back, shut)
    if st and "restored" in st and told != put_back:         # it's the first of them, for an Admin too: not a row whose folder was emptied
        st = {**st, "restored": told[0]} if told else ({k: v for k, v in st.items() if k != "restored"} if "state" in st else None)
    return locked.unsaid(None, {"configured": configured(), "destination_ready": offsite.configured(), "folders": config.FILES_OFFSITE,
            "missing": [f for f in config.FILES_OFFSITE if f not in there], "days": config.FILES_OFFSITE_DAYS,
            "status": st, "putting_back": putting, "put_back": put_back, "other_disk": kept}, shut)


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


@router.post("/api/offsite/files/follow")
def follow(request: Request, body: dict = Body(...)):
    """The owner says that what's there of a volume and isn't on it any more may go (_others). From the next copy on, its copy is
    as the disk under that name is now; what leaves it then is kept with that night's deleted files, for the days set."""
    if not accounts.is_owner():
        raise HTTPException(403, "Only the owner can do that")
    names = body.get("volumes")
    from . import storage
    with db.connect() as c, c.transaction():
        c.execute("SELECT 1 FROM state WHERE key = 'drives' FOR UPDATE")              # a choice of volumes made this moment waits for this
        other = _others(c)
        if not isinstance(names, list) or not names or not {*map(str, names)} <= {*other["kept"], *(d["name"] for d in storage.configured(c))}:
            raise HTTPException(400, "Name what the old files of may go, as this page lists it")
        db.set_state(c, "files_offsite_other", json.dumps({**other, "kept": {n: day for n, day in other["kept"].items() if n not in names}}))
    activity.log("system", f"Off-site: what isn't in {', '.join(map(str, names))} any more may go from the copy there", request)
    return {"ok": True}


@router.post("/api/offsite/files/restore")
def restore(request: Request, body: dict = Body(...)):
    """Copy a folder back from there into _restored/<when>/<folder>: the current copy, or a night's
    earlier versions and deleted files. What's locked in it is locked there too, and all of it is the
    owner's alone, until it's given to somebody (accounts._others_home)."""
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
    dest = os.path.join(config.DATA_ROOT, accounts.RESTORED, f"{stamp} {night}", folder)
    one = {"folder": folder, "night": night, "to": os.path.relpath(dest, config.DATA_ROOT), "at": _now()}
    from . import locked
    with db.connect() as c:
        at_it = _begun(c, one)
        if at_it is not one:
            return {"ok": True, "to": at_it["to"]}
        shut = locked.as_there(c, _place(folder) or _name(folder), one["to"])

    def go():
        error, around = "", os.path.dirname(dest)
        made, up = [], around
        while not os.path.lexists(up):
            made.append(up)
            up = os.path.dirname(up)
        try:
            # rclone would make the folders as the user OneNAS runs as, and leaves what it brings as that one's: nobody
            # could move the files back to where they belong from a computer. They're whose the main folder is, like all
            # that OneNAS makes there
            try:
                organize.make_dirs(around)
            except OSError as e:
                raise RuntimeError(f"its folder couldn't be made on the NAS ({e.strerror})") from None
            was = organize.inside(around)
            try:
                offsite._rclone(["copy", src, dest], timeout=24 * 3600)
            finally:
                organize.hand_over(around, was)
                for f in made:                     # nothing came: what was made for it a moment ago isn't left there, empty
                    with suppress(OSError):
                        os.rmdir(f)
            if not os.path.isdir(dest):            # storage by buckets knows no folders: it has none to miss
                raise offsite.NotThere()
        except offsite.NotThere:
            error = ("there's nothing of it in the off-site copy" if night == "current" else
                     "nothing of it was changed or deleted that night, so there's nothing to put back")
        except Exception as e:
            error = _words(str(e), folder, one["to"])[:300] or "the copy stopped"
            log.warning("putting back %s failed: %s", folder, error)
        try:
            with db.connect() as c:                # not before: it takes hours, and the pages need the connections
                locked.not_there(c, shut)
                _ended(c, one, error)
        finally:
            _at_it.discard(one["to"])
    threading.Thread(target=go, daemon=True).start()
    activity.log("system", f"Started putting back {folder} ({night}) from off-site", request)
    return {"ok": True, "to": one["to"]}
