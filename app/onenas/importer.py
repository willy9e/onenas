"""Import a Google Takeout or iCloud export: the .zip/.tgz files (or a folder they were unpacked
into), anywhere on the NAS.

Each file is unpacked into place: photos and videos into Photos/Imported/<Google|iCloud>/<year>/<month>
(by the date they were taken), Google Drive and iCloud Drive files into Imports/<…> as they were
organized there, everything else into Imports/Google <product> (Google Mail, Google Keep…) or
Imports/iCloud. A file already on the NAS (the same contents anywhere) is skipped, so albums that
repeat a photo, or a second export, add nothing twice. Photo dates come from the export's own
records (Google's .json beside each photo, or iCloud's "Photo Details.csv", which can be in another
part of an export that came in several), then the photo's EXIF or the date in the video, then the
date in the archive, and are set as the file's date, which is what OneNAS and most photo apps sort
by. The clip of a Live Photo goes by its photo. The parts of an export can be imported together or one
after another: a photo that had to be put under the archive's date, for want of its record, gets its
date and goes to its month when a later import brings the record (_put_right, _redate), and a record
that comes without its photo is kept for it (_keep). Those records of Google's own are all that's left
out of an export (OWN), and the result says how many: a .json in Drive is somebody's file like any other.

The exports themselves are left where they are; delete them when you're happy with the result.
Runs in the background; its progress is on the Import page.
"""
import contextlib
import csv
import errno
import io
import json
import logging
import os
import posixpath
import re
import shutil
import stat
import subprocess
import tarfile
import threading
import time
import uuid
import zipfile
from collections.abc import Callable, Collection, Iterator
from datetime import datetime, timezone
from typing import IO, Any

from fastapi import APIRouter, Body, HTTPException, Request

from . import accounts, activity, config, db, extract, formats, locked, organize, scanner

log = logging.getLogger("onenas.importer")
router = APIRouter()
_lock = threading.Lock()
_wanted = threading.Event()          # somebody starts an import and waits for _lock (_clear lets go of it then)
VIDEO = {".mp4", ".mov", ".m4v", ".avi", ".3gp", ".mkv", ".webm", ".mts"}
MEDIA = VIDEO | {".jpg", ".jpeg", ".png", ".heic", ".heif", ".gif", ".webp", ".tif", ".tiff", ".bmp", ".avif", ".jxl", ".dng", ".raw", ".cr2", ".nef", ".arw"}
# What Google calls the folder of Google Photos in its export, in the languages OneNAS knows that in: it's named in the
# account's own. In any other language the folder is known by the records in it (_named).
PHOTOS = (r"google (?:photos|fotos|foto|foto['’]s|фото|снимки|kuvat|fotók|fotoğraflar|fotod|φωτογραφίες|フォト|포토|相册|相簿)"
          r"|(?:fotky|zdjęcia|φωτογραφίες) google")
# What Google adds to its export for itself: in Google Photos a .json beside each photo (google_dates reads those),
# one for each album and a few for all of them, and at the top a page that lists what's in the archive. Only there.
# Every .json used to be left out, and who deleted the export had lost those in Drive, which are somebody's own
# (also in a folder of theirs that's called Google Photos), and the chats, tasks and places Google gives in no other form.
OWN = re.compile(rf"^(?:(?!(?:icloud ?)?drive/)[^/]*/)*(?:(?:{PHOTOS})/.*\.json|takeout(?: \d+)?/archive_browser\.html)$", re.I)
IN_PHOTOS = re.compile(rf"^(?:(?!(?:icloud ?)?drive/)[^/]*/)*(?:{PHOTOS})/", re.I)       # in a folder of one of those names (and not in one somebody has in Drive)
BY_YEAR = re.compile(r"(?:^|\D)(?:19|20)\d\d(?:\D|$)")          # its folders with each year's photos, in any language: "Kuvat vuodelta 2019"
TAKEOUT = r"Takeout(?: \d+)?"          # the folder an export of Google's is in, and what a Mac calls the next one beside it
# A folder in which a Takeout is somebody's own, and not an export to import: their Drive (Google saves an export there, if
# asked to), also under the name Apple gives a part of it ("iCloud Drive Part 1 of 2")
THEIRS = r"(?:google |icloud ?)?drive|icloud[^/]* \d+ [^/\d]+ \d+"
# What the paths of Google's export begin with (kind_of): Takeout, or the folder Google Photos by itself. Or a folder with one of
# those right in it: a Takeout that somebody gave another name, or an archive they made of what they had unpacked
TOP = re.compile(rf"{TAKEOUT}/|(?:{PHOTOS})/|(?!(?:{THEIRS})/)[^/]+/(?:takeout-[^/]*/)?(?:{TAKEOUT}/[^/]+|{PHOTOS})/", re.I)
PACKED = re.compile(rf"(?:(?!(?:{THEIRS}|\.\.)/)[^/]+/)?(?:takeout-[^/]*/)?{TAKEOUT}(?=/[^/]+/)", re.I)      # where it begins in such an archive (_plain)
# Google's folders in an export, by the names they have in English: with nothing but those in it, a folder is a Takeout that
# somebody gave another name (_unnamed)
PRODUCTS = re.compile(rf"{PHOTOS}|drive|mail|keep|contacts|calendar|tasks|chrome|fit|groups|blogger|voice|saved|profile|news|reminders|hangouts|timeline"
                      r"|my activity|my maps|maps(?: \(your places\))?|location history(?: \(timeline\))?|youtube(?: and youtube music)?", re.I)
# How the folders of Apple's exports are called, in any language: "iCloud Photos Part 1 of 3", "iCloud-Fotos", "iCloud Drive".
# With another word first it takes the part's numbers: "Moving to iCloud" is a folder of somebody's own
APPLES = re.compile(r"icloud[^/]*|[^/]*icloud[^/]* \d+ [^/\d]+ \d+", re.I)
APPLES_LIST = re.compile(r"(?:[^/]+/){0,3}photo details[^/]*\.csv", re.I)       # Apple's list of when the photos were taken, where an export has it
NOTES = re.compile(r"(?:[^/]+/)?icloud notes[^/]*/", re.I)          # in the export of iCloud Notes
# What a Mac and Windows leave in the folders they've shown, and a Mac beside every file it has touched on a share ("._name").
# Scans leave those out, so the ones an import brought were never seen, and counted as imported all the same
LITTER = re.compile(r"(^|/)(\.DS_Store|Thumbs\.db|\._[^/]*)$", re.I)
DRIVE = re.compile(r"(^|/)(icloud ?)?drive(/|$)", re.I)           # in somebody's Google Drive or iCloud Drive
ARCHIVE = re.compile(r"\.(zip|tgz|tar\.gz|tar)$", re.I)
EXPORT = r"^(takeout|icloud)[^/]*\.(zip|tgz|tar\.gz|tar)$"      # what Google and Apple call an export's archives, in lower case (for Postgres too)
# The folder one was unpacked into, by the names Google and Apple give those: "Takeout 2", "iCloud Photos Part 1 of 3"
# (in any language). Not one that's only called iCloud Photos or iCloud Drive: that's also what a computer calls the
# folder it keeps in step with iCloud, and there's no telling them apart by the name. (Both are for Postgres.)
FOLDER = r"(?:Takeout(?: [0-9]+)?|iCloud[^/]* [0-9]{1,3} [^/0-9]+ [0-9]{1,3})"
UNPACKED = rf"(^|/){FOLDER}/"
INTO = ("Imports/", "Photos/Imported/")      # the folders an import fills
UNFINISHED = ".onenas-import"                # the file an import is unpacking, in the folder it's bound for: a name that scans leave out
# And what Google's and Apple's things become in there. An export that's in Imports beside those was put there by somebody
FILLED = re.compile(r"^(?:Photos/Imported|Imports/(?:Google .+|iCloud|iCloud Drive))/")
STAMP = re.compile(r"(?:^|/)(takeout-\d{8}T\d{6}Z)(?=[-./]|$)", re.I)      # the moment an export of Google's was made, in the names of its parts
PARTS = (re.compile(r"^(.+?)(?:(?<=Z)-\d+)?-\d{3}(?:\.zip|\.tgz|\.tar\.gz|\.tar|/Takeout)$", re.I),      # takeout-…Z-001.zip (or …Z-2-001.zip), or the folder it was unpacked into
         re.compile(r"^((?:.*/)?Takeout)(?: \d+)?$", re.I),                                # Takeout, "Takeout 2": the folders a Mac unpacks them into, side by side
         re.compile(r"^((?:.*?/)??)([^/]*icloud[^/]* )\d+( [^/\d]+ \d+)(?:\.zip|/\2\d+\3)?$", re.I))      # iCloud Photos Part 1 of 3.zip, or its folder (from Windows in another of that name)
ICLOUD_DRIVE = ("icloud drive", "iclouddrive")      # the folder with somebody's own files in an iCloud export
RECORD = re.compile(r"^(.+?)(\(\d+\))?\.json$", re.I)
NUMBERED = re.compile(r" \(\d+\)(?=\.[^.]*$|$)")          # what a name got where it was taken: "IMG_1 (2).jpg" (_spot)
STILL, CLIP = (".heic", ".heif", ".jpg", ".jpeg", ".avif"), (".mov", ".mp4")      # a Live Photo's two halves (routes/common.py pairs them)


class Entry:
    def __init__(self, path: str, size: int, when: float | None, opener: Callable[[], IO[bytes]]):
        self.path, self.size, self.when, self.open = path, size, when, opener
        self.was = ""               # its path in an archive where the export doesn't begin at the top (_plain)


def _text(name: str) -> str:
    """A path in an export, as text. A name from an old computer can hold bytes that aren't ("café" as Windows used to write
    it). Neither the database nor a page takes such a name, and a single one ended the whole import. It's read as Windows
    meant it."""
    out = []
    for n in name.split("/"):
        raw = n.encode("utf-8", "surrogateescape")
        try:
            out.append(raw.decode())
        except UnicodeDecodeError:
            out.append(raw.decode("cp1252", "replace"))
    return "/".join(out)


def _plain(entries: list[Entry]) -> list[Entry]:
    """An archive that somebody made themselves, of what they had unpacked, can have more before the paths of the export: the
    folder it was in ("My export/Takeout/Drive/…"), the number a Mac gave it ("Takeout 2/…"), the "./" that tar writes.
    That's left off, since where a file goes is found by its path in the export (as for a folder: _takeouts, _folder).
    With two Takeouts in it they can be two people's, with photos of one name: those stay apart. But the parts of one export
    that were unpacked side by side (_export) are made one again, as the record of a photo's date can be in another part than
    the photo. Not two that both have a file of the same path: only Google's own lists are in an export more than once."""
    tops: dict[str, dict[str, set[str]]] = {}       # each export's parts, by where they begin, and what's in them
    for e in entries:
        e.path = re.sub(r"^(\./)+", "", e.path)
        if not LITTER.search(e.path) and (m := PACKED.match(e.path)):
            its = tops.setdefault(_export(m[0]) or m[0], {}).setdefault(m[0], set())
            if not e.path.lower().endswith((".json", ".html")):
                its.add(e.path[len(m[0]):])
    names: dict[str, str] = {}
    for parts in tops.values():
        one = sum(map(len, parts.values())) == len(set().union(*parts.values()))
        names |= {top: re.sub(r" \d+$", "", min(parts)) if one else top for top in parts}      # the number stays where it tells two apart (_takeout)
    if len(set(names.values())) == 1:
        names = dict.fromkeys(names, "Takeout")
    for e in entries:
        if top := next((t for t in names if e.path.startswith(f"{t}/")), None):
            e.was = e.path if "/" in top else ""
            e.path = names[top] + e.path[len(top):]
    return _unnamed(entries)


def _unnamed(entries: list[Entry]) -> list[Entry]:
    """A Takeout that somebody gave another name ("Moms export") is a Takeout all the same: that name is left off here too.
    Drive's files used to go to "Imports/Google Moms export/Drive". It has Google Photos or Google's own page right in it, and
    nothing but Google's folders. A folder of theirs, with Google Photos and other things in it, keeps its name."""
    paths = [e.path.split("/") for e in entries if not LITTER.search(e.path)]
    top = {p[0] for p in paths}
    name = top.pop() if len(top) == 1 else ""
    if not name or re.fullmatch(rf"{TAKEOUT}|{THEIRS}", name, re.I) or PRODUCTS.fullmatch(name):
        return entries
    folders, loose = {p[1] for p in paths if len(p) > 2}, {p[1].lower() for p in paths if len(p) == 2}
    if loose <= {"archive_browser.html"} and all(PRODUCTS.fullmatch(f) or f.lower().startswith("google ") for f in folders) \
            and (loose or any(re.fullmatch(PHOTOS, f, re.I) for f in folders)):
        for e in entries:
            if e.path.startswith(f"{name}/"):
                e.path = f"Takeout{e.path[len(name):]}"
    return entries


def _refused(path: str, when: float | None, why: str) -> Entry:
    """Something in an export that can't be imported. It's told with the files that couldn't be, when its turn comes."""
    def go() -> IO[bytes]:
        raise OSError(why)
    return Entry(path, 0, when, go)


def _led(path: str, to: str, files: dict[str, Any], links: dict[str, str]) -> Any | None:
    """The file in an archive that a link in it leads to, maybe by way of others. A link is never followed out of the archive."""
    for _ in range(20):                 # they can lead round in a circle
        at = posixpath.normpath(to if to.startswith("/") else posixpath.join(posixpath.dirname(path), to))
        if at not in links:
            return files.get(at)
        path, to = at, links[at]
    return None


AWAY = "it's a link, and what it leads to isn't a file in this archive: that wasn't imported"


def _zip(full: str) -> tuple[list[Entry], Callable[[], None]]:
    z = zipfile.ZipFile(full)

    def opener(i: zipfile.ZipInfo) -> Callable[[], IO[bytes]]:
        return lambda: z.open(i)

    def when(i: zipfile.ZipInfo) -> float | None:
        return time.mktime(i.date_time + (0, 0, -1)) if i.date_time[0] > 1980 else None
    # A link is in there as a small file with nothing in it but where it leads. That came along as a photo no program could open
    those, links = [i for i in z.infolist() if not i.is_dir()], {}
    for i in those:
        if stat.S_ISLNK(i.external_attr >> 16) and i.file_size < 5000:
            with contextlib.suppress(Exception):                    # one that can't be read is told when its turn comes, as any file is
                links[posixpath.normpath(i.filename)] = z.read(i).decode("utf-8", "replace")
    files = {posixpath.normpath(i.filename): i for i in those if posixpath.normpath(i.filename) not in links}
    out = []
    for i in sorted(those, key=lambda i: posixpath.normpath(i.filename) in links):       # the file itself first, and then what else it's called
        at = posixpath.normpath(i.filename)
        to = _led(at, links[at], files, links) if at in links else i
        out.append(Entry(i.filename, to.file_size, when(to), opener(to)) if to else _refused(i.filename, when(i), AWAY))
    return _plain(out), z.close


def _tar(full: str) -> tuple[list[Entry], Callable[[], None]]:
    t = tarfile.open(full)

    def opener(m: tarfile.TarInfo) -> Callable[[], IO[bytes]]:
        def go() -> IO[bytes]:
            f = t.extractfile(m)
            if f is None:
                raise OSError(f"can't read {m.name}")
            return f
        return go

    def when(m: tarfile.TarInfo) -> float | None:
        return float(m.mtime) if m.mtime else None
    # Links used to be passed over without a word. One can be a file's second name (its place is given from the top of the
    # archive then), or lead to a file by the way from where it is itself
    those = [m for m in t.getmembers() if m.isfile() or m.islnk() or m.issym()]
    files = {posixpath.normpath(m.name): m for m in those if m.isfile()}
    links = {posixpath.normpath(m.name): f"/{m.linkname}" if m.islnk() else m.linkname for m in those if not m.isfile()}
    files |= {f"/{n}": m for n, m in files.items()}
    links |= {f"/{n}": to for n, to in links.items()}
    out = []
    for m in sorted(those, key=lambda m: not m.isfile()):       # the file itself first, and then what else it's called
        to = m if m.isfile() else _led(posixpath.normpath(m.name), links[posixpath.normpath(m.name)], files, links)
        name = _text(m.name)
        out.append(Entry(name, to.size, when(to), opener(to)) if to else _refused(name, when(m), AWAY))
    return _plain(out), t.close


def _archives(full: str) -> list[str]:
    """The names of the exports' archives in a folder that was chosen for an import, by typing its path or
    on the phone. They're imported along with it (start). They used to be taken for files of an unpacked
    export and copied to Imports as they are, and the page said so many files were imported when nothing
    in them was. In somebody's own iCloud Drive, though, an archive is a file of theirs."""
    if os.path.basename(full).lower() in ICLOUD_DRIVE:
        return []
    try:
        return sorted(n for n in os.listdir(full) if re.match(EXPORT, n.lower()) and os.path.isfile(p := os.path.join(full, n)) and not os.path.islink(p))
    except OSError:                     # not a folder, or one that can't be read
        return []


def _rel(full: str) -> str:
    """The path on the NAS of something that's in there."""
    return os.path.relpath(full, config.DATA_ROOT).replace(os.sep, "/")


def _apart(rel: str) -> bool:
    """Is that a place whose files aren't for everybody who may look into Imports? In somebody's private folder, left out of
    OneNAS, or among what was deleted: a recycle bin has that of private and of locked folders too."""
    parts = rel.split("/")
    return (accounts._in(rel, [config.HOMES_FOLDER, *config.EXCLUDE_FOLDERS]) or parts[0] in scanner.ALWAYS_SKIP
            or any(p in scanner.SYSTEM_DIRS for p in parts))


def _dirs(full: str) -> list[str]:
    """The names of the folders in a folder. No links, no hidden ones, and none of the NAS's own (it puts an @eaDir into every
    folder with pictures)."""
    try:
        with os.scandir(full) as those:
            return sorted(d.name for d in those if d.is_dir(follow_symlinks=False) and d.name not in scanner.SYSTEM_DIRS and not d.name.startswith("."))
    except OSError:                     # not a folder, or one that can't be read
        return []


def _takeouts(full: str, shut: Collection[str] = ()) -> list[str]:
    """The Takeouts in a folder that was chosen for an import, by their paths in it. Windows unpacks an archive into a folder
    called after it, "takeout-…-001", with Takeout inside it, and some unpack theirs into a folder they made for that. Who
    chose that folder got Drive's files in "Imports/Google takeout-…-001/Takeout/Drive". So each is imported as an
    export of its own, like the archives in it (start), and as if it had been chosen itself: what goes together is
    told by their names (_export), and two people's, side by side, don't get each other's dates.

    Only one with folders in it, as Google's has one for each of its products: an album can be called Takeout too. And
    not in somebody's Drive (THEIRS), nor one that's locked or in a folder that is (`shut`)."""
    if re.fullmatch(THEIRS, os.path.basename(full), re.I):
        return []
    here = _dirs(full)
    here += [f"{d}/{n}" for d in here if re.match("takeout-", d, re.I) for n in _dirs(os.path.join(full, d))]
    return [p for p in here if re.fullmatch(TAKEOUT, posixpath.basename(p), re.I) and _dirs(os.path.join(full, p))
            and not locked.is_locked(None, _rel(os.path.join(full, p)), shut)]


def _folder(full: str, shut: Collection[str] = ()) -> tuple[list[Entry], Callable[[], None]]:
    """What's in a folder, but for the exports in it that are imported by themselves. `shut`: the folders that are locked."""
    out: list[Entry] = []
    links: list[tuple[str, os.stat_result]] = []
    real = os.path.realpath(full)
    own: set[str] = set()               # the files met in here, by where they really are
    others = {*_archives(full), *_takeouts(full, shut)}       # exports of their own, not files of this one
    # A folder that the owner left out of OneNAS stays out of Imports too. But not when the export is in one: that's what was chosen
    left_out = [] if accounts._in(_rel(full), config.EXCLUDE_FOLDERS) else config.EXCLUDE_FOLDERS
    # A Mac unpacks every part of a Takeout beside the last one: Takeout, "Takeout 2", "Takeout 3". The number
    # is left off: where a file goes, and which record is a photo's, is found by its path in the export.
    top = re.sub(r"^(Takeout) \d+$", r"\1", os.path.basename(full), flags=re.I)

    def inside(p: str) -> str:
        """The path of a file or a folder in the export."""
        return _text(os.path.normpath(os.path.join(top, os.path.relpath(p, full))))

    def itself(p: str) -> str:
        """Where the contents of one of these are: its own place, or for a link another file of this export's. A link can lead
        to anything on the disk, outside OneNAS's folders or in a locked one. What it led to was copied into Imports, for
        everybody to read who may look in there. Asked whenever a file is opened: that can be hours after the folder was gone
        through, and by then it can have been locked, or the file or a folder on the way to it have become a link."""
        to = os.path.realpath(p)
        if not to.startswith(real + os.sep):
            raise OSError("it's a link to a file outside the folder you picked, which an import doesn't follow: that file wasn't imported")
        if locked.is_locked(None, _rel(os.path.join(full, os.path.relpath(to, real))), shut):
            raise OSError("it's in a locked folder: that file wasn't imported")
        if to not in own:               # in a recycle bin, say, or an archive that's imported by itself
            raise OSError("it's a link to a file that isn't one of this export's: that file wasn't imported")
        return to

    def opener(p: str) -> Callable[[], IO[bytes]]:
        return lambda: open(itself(p), "rb")

    def refused(ex: OSError) -> None:
        """What can't be looked at is told with the files that couldn't be imported, when its turn comes. One broken
        link used to end the whole import, and a folder that OneNAS may not open was left out without a word."""
        p = str(ex.filename)
        if p == full:
            raise ex                    # the export itself: run() says that nothing in it can be read
        lost = os.path.islink(p) and not isinstance(ex, PermissionError)

        out.append(_refused(inside(p), None, "it's a link to something that isn't there" if lost else str(ex.strerror)))
    for dp, dirs, names in os.walk(full, onerror=refused):
        # A drive keeps its own index and what was deleted in hidden folders. In somebody's Drive one is theirs
        # (.obsidian, .git) and comes along, as it does from the archive; what the NAS makes in every folder (@eaDir) doesn't.
        theirs = DRIVE.search(inside(dp))
        # What an import brought isn't part of an export either, whoever picks the folder that has those folders in it
        dirs[:] = [d for d in dirs if d not in scanner.SYSTEM_DIRS and (theirs or not d.startswith("."))
                   and os.path.relpath(os.path.join(dp, d), full) not in others and f"{_rel(os.path.join(dp, d))}/" not in INTO]
        for d in list(dirs):
            p = os.path.join(dp, d)
            if os.path.islink(p):       # it can lead out of the export, or round in a circle. Nothing used to say that what's in there isn't here
                out.append(_refused(inside(p), None, "it's a link to a folder, which an import doesn't follow: what's in that folder wasn't imported"))
            elif locked.is_locked(None, _rel(p), shut):
                dirs.remove(d)
                out.append(_refused(inside(p), None, "it's a locked folder: what's in there wasn't imported"))
            elif accounts._in(_rel(p), left_out):
                dirs.remove(d)
                out.append(_refused(inside(p), None, "it's a folder that's left out of OneNAS: what's in there wasn't imported"))
        for n in names:
            if dp == full and n in others:
                continue
            p = os.path.join(dp, n)
            try:
                st = os.stat(p)
            except OSError as ex:
                refused(ex)
                continue
            if os.path.islink(p):
                links.append((p, st))
            elif stat.S_ISREG(st.st_mode):
                own.add(os.path.join(real, os.path.relpath(p, full)))
                out.append(Entry(inside(p), st.st_size, st.st_mtime, opener(p)))
            else:                       # opened, a pipe waits for ever for somebody to write into it
                out.append(_refused(inside(p), None, "it isn't a file"))
    for p, st in links:                 # after the files they lead to, which have their contents too
        try:
            itself(p)
            out.append(Entry(inside(p), st.st_size, st.st_mtime, opener(p)))
        except OSError as ex:
            out.append(_refused(inside(p), None, str(ex)))
    return _unnamed(out), lambda: None


def _open(full: str, shut: Collection[str] = ()):
    if os.path.isdir(full):
        return _folder(full, shut)
    if full.lower().endswith(".zip"):
        return _zip(full)
    return _tar(full)


def _still(src: str, shut: Collection[str]) -> str:
    """Where an export is, for opening it. That it leads nowhere else and isn't locked was looked at when it was picked
    (start), but the parts of a big one wait hours for their turn."""
    full = os.path.join(config.DATA_ROOT, src)
    if os.path.realpath(full) != os.path.normpath(os.path.join(os.path.realpath(config.DATA_ROOT), src)):
        raise OSError(errno.ELOOP, "it's a link now, or in a folder that is one")
    if locked.is_locked(None, src, shut):
        raise OSError(errno.EACCES, "it's in a locked folder")
    return full


def _why(ex: Exception) -> str:
    """Why an export can't be read, in words. ("File is not a zip file" is what a half-downloaded one gives.)"""
    if isinstance(ex, FileNotFoundError):
        return "it isn't there any more"
    if isinstance(ex, OSError) and ex.strerror:
        return ex.strerror
    return "it's damaged, or not all of it was downloaded or copied. Get it again, and import that one"


# ---------------------------------------------------------------- where each file goes, and its date
def kind_of(paths: list[str]) -> str:
    """Whose export this is. Google's has Takeout at its top, or is the folder Google Photos by itself (TOP). A folder of one
    of those names further in used to make it Google's as well: Apple's export, with an old Takeout that somebody keeps
    in their iCloud Drive, went to "Imports/Google iCloud Drive".

    Apple's has folders of Apple's names at its top (APPLES), or right in the folder somebody unpacked it into, and no others
    beside them; or Apple's list of the photos' dates. The word iCloud in any name at all used to do. So a folder of
    somebody's own with a note about "moving to iCloud" in it was taken for Apple's: its papers lost the folders they were
    in, and its pictures went by their dates."""
    there = [p.replace("\\", "/").lstrip("/") for p in paths]
    if any(TOP.match(p) for p in there):
        return "google"
    if any(APPLES_LIST.fullmatch(p) for p in there):
        return "icloud"
    folders = [p.split("/")[:-1] for p in there if not LITTER.search(p)]
    for n in (0, 1):
        names = {f[n] for f in folders if len(f) > n}
        if names and all(APPLES.fullmatch(x) for x in names):
            return "icloud"
        if len(names) != 1:
            break
    return "other"


def _takeout(path: str) -> tuple[str, list[str]]:
    """A file's path inside the Takeout it's in, in parts, and whose that is when an archive has more than one ("Dad", for
    Dad/Takeout/Drive/…; the others' names are left off, _plain). No parts for a file that isn't in one."""
    p = path.replace("\\", "/").lstrip("/")
    m = PACKED.match(p)
    top = m[0] if m else "Takeout" if p.lower().startswith("takeout/") else ""
    if not top:
        return "", []
    whose = "" if top.lower() == "takeout" else top.split("/")[0]
    if part := PARTS[0].match(f"{whose}/Takeout"):          # the parts of one export are one person's
        whose = part[1]
    if "/" in top and (n := re.search(r" \d+$", top)):      # and these are two people's, side by side in one folder
        whose += n[0]
    return whose, p[len(top) + 1:].split("/")


def _product(path: str) -> str:
    """Which of Google's products a file of its export is from: the name of the folder right under Takeout, in lower case."""
    _, parts = _takeout(path)
    return parts[0].lower() if len(parts) > 1 else ""


def _named(dates: Collection[str], paths: Collection[str] = ()) -> set[str]:
    """What the folder of Google Photos is called in this export, in lower case, going by what's in it: the folder right
    under Takeout that has albums with Google's records of their photos (google_dates). Google names it in the
    account's language, and OneNAS knew it as Google Photos and Google Fotos: from an export in Italian or Polish
    ("Google Foto", "Zdjęcia Google") the photos went to Imports as files, not to Photos/Imported by year and month.
    With it that folder's path and those of the albums that have such records: only in those is a .json taken for one of
    Google's (_own). A part of an export that has photos and none of the records (`paths`: what's in it) shows the folder by
    the ones it has for each year (BY_YEAR).

    Never Drive: somebody may keep an album of an old export there, records and all. And Drive isn't called that
    everywhere either ("Диск", "Dysk"), so the name has to have Google in it, as Google Photos' has. Drive under such a
    name was taken for Google Photos on account of one old album: all its pictures were sorted by date, and every
    .json in it was left out as Google's own."""
    out: set[str] = set()
    years = (p for p in paths if BY_YEAR.search(posixpath.basename(posixpath.dirname(p))) and posixpath.splitext(p)[1].lower() in MEDIA)
    for name in (*dates, *years):
        _, parts = _takeout(name)
        if len(parts) == 3 and "google" in (its := parts[0].lower()) and its != "google drive":
            album = posixpath.dirname(name.replace("\\", "/").lstrip("/").lower())
            out |= {its, album, posixpath.dirname(album)}
    return out


def _photos(product: str, named: Collection[str]) -> bool:
    """Is that Google Photos, by the name of its folder (_product)?"""
    return product in named or bool(re.fullmatch(PHOTOS, product, re.I))


def _notes(paths: Collection[str]) -> set[str]:
    """The folders of the notes in an export of iCloud Notes, by their paths in lower case: in each is the note's text, called
    like the folder, and beside it the pictures that are in the note. They're known by that also where Apple calls iCloud
    Notes by another name (NOTES). The two names are the same, but for a number the folder can have, and for the end of a
    long one: a "P.txt" that lies in the folder Photos doesn't make a note of that."""
    out: set[str] = set()
    for p in paths:
        folder, name = posixpath.split(p.replace("\\", "/").lstrip("/").lower())
        text, its = posixpath.splitext(name)[0], posixpath.basename(folder)
        if name.endswith(".txt") and "/" in folder and (text in (its, re.sub(r"[ _-]*\(?\d+\)?$", "", its)) or len(text) >= 20 and text[:20] == its[:20]):
            out.add(folder)
    return out


def _beside(paths: Collection[str]) -> set[str]:
    """The folders that somebody packed together with Apple's export, by their names in lower case, with a "/" at the end.
    Apple's own loses its name on the way to Imports/iCloud. These did too: Taxes/2023.pdf and House/2023.pdf became
    "2023.pdf" and "2023 (2).pdf", and nothing said any more which was which."""
    there = [p.replace("\\", "/").lstrip("/") for p in paths]
    tops = {p.split("/")[0] for p in there if "/" in p and not LITTER.search(p)}
    apples = {t for t in tops if APPLES.fullmatch(t)} | {p.split("/")[0] for p in there if APPLES_LIST.fullmatch(p)}
    return {f"{t.lower()}/" for t in tops - apples} if len(tops) > 1 else set()


def _own(path: str, kind: str, dates: dict[str, float] | None = None, named: Collection[str] = ()) -> bool:
    """Is this one of the files Google adds to its export for itself (OWN)? The folder of Google Photos has another
    name in some languages ("Google Foto", "Zdjęcia Google"): where OneNAS doesn't know that, it's every .json in an
    album with records in it, and beside the albums (named). And it has none when only one year's folder in it was picked:
    there a photo's record is one google_dates found a date in. What's in any other folder of a Takeout is somebody's own,
    also the record of a photo that they keep in their Drive, whatever that's called in their language."""
    if kind == "icloud":
        return False
    p = path.replace("\\", "/").lstrip("/")
    if kind == "google" and (product := _product(p)) and not _photos(product, named):
        return False
    if kind == "google" and (OWN.match(p) or p.lower().endswith(".json") and posixpath.dirname(p).lower() in named):
        return True
    return bool(dates and _photo_of(path) in dates and not DRIVE.search(posixpath.dirname(p)))


def _drive(path: str) -> list[str] | None:
    """For a file in somebody's iCloud Drive: its path in there, in parts. None for any other file of Apple's export."""
    parts = path.replace("\\", "/").lstrip("/").split("/")
    i = next((k for k, x in enumerate(parts) if x.lower() in ICLOUD_DRIVE), None)
    return None if i is None else parts[i + 1:]


def _month(when: float | None) -> str:
    d = datetime.fromtimestamp(when) if when else None
    return f"{d:%Y}/{d:%m}" if d else "Undated"


def target(path: str, kind: str, when: float | None, named: Collection[str] = ()) -> str | None:
    """Where a file in the export goes on the NAS, or None to leave it out (the export's own records). `named`: what
    the folder of Google Photos is called in this export, where its records tell (_named); for Apple's, the notes' folders
    (_notes) and those that are somebody's own (_beside)."""
    p = path.replace("\\", "/").lstrip("/")
    if LITTER.search(p) or _own(path, kind, None, named):
        return None
    name = posixpath.basename(p)
    ext = os.path.splitext(name)[1].lower()
    src = {"google": "Google", "icloud": "iCloud"}.get(kind, "Import")
    # What's in somebody's iCloud Drive stays as it was organized there, as the page says, pictures and videos too. Those
    # went by their dates like the photos of iCloud Photos: a scanned receipt came apart from the papers it lay with.
    theirs = _drive(p) if kind == "icloud" else None
    if theirs is not None:
        return "/".join(["Imports", "iCloud Drive", *theirs])
    # What's in a note stays beside it, like a picture in Google Keep: nothing says any more which note an "Image (2).jpeg" was in
    product = _product(p) if kind == "google" else ""
    if ext in MEDIA and ((_photos(product, named) if product else IN_PHOTOS.search(p)) if kind == "google"
                         else kind != "icloud" or not NOTES.match(p) and posixpath.dirname(p).lower() not in named):
        return f"Photos/Imported/{src}/{_month(when)}/{name}"
    parts = p.split("/")
    if kind == "google":
        whose, its = _takeout(p)
        parts = its or parts
        product = parts[0] if len(parts) > 1 else "Other"
        rest = parts[1:] if len(parts) > 1 else parts
        label = {"drive": "Google Drive", "mail": "Google Mail", "keep": "Google Keep", "contacts": "Google Contacts",
                 "calendar": "Google Calendar"}.get(product.lower(), f"Google {product}" if not product.lower().startswith("google") else product)
        # Two people's in one archive stay apart
        return "/".join(["Imports", f"{label} ({whose})" if whose else label, *rest])
    if kind == "icloud":
        return "/".join(["Imports", "iCloud", *(parts if len(parts) == 1 or f"{parts[0].lower()}/" in named else parts[1:])])
    return "/".join(["Imports", *parts])


def _stays(path: str, dest_rel: str) -> bool:
    """Does this file of an export stay inside the folders an import fills? Where a file goes is made
    from its own name in the export, and a name with ".." in it led out of them: into another
    account's folder, or out of the NAS altogether, anywhere OneNAS can write. No real export has
    such a name; an archive made to do harm has. So the name is checked, and then the place itself."""
    if ".." in path.replace("\\", "/").split("/"):
        return False
    return ".." not in dest_rel.split("/") and dest_rel.startswith(INTO)


def _place(path: str, kind: str, when: float | None, named: Collection[str] = ()) -> str:
    """Where a file of an export goes (target()), refused when that isn't inside the import's folders."""
    dest_rel = target(path, kind, when, named) or ""
    if not _stays(path, dest_rel):
        raise ValueError("its name leads out of the folders an import fills")
    return dest_rel


def _photo_of(path: str) -> str | None:
    """The photo that a .json of Google's is about, by its name. That one is called after the photo,
    "IMG_1.jpg.supplemental-metadata.json" (in older exports "IMG_1.jpg.json"), but cut to 46 characters
    before the ".json": "….png.supplemental-me.json" and "….jpeg..json" are records too."""
    m = RECORD.match(path)
    if not m:
        return None
    name, tail = posixpath.splitext(m[1])
    if not ".supplemental-metadata".startswith(tail.lower()):
        name = m[1]
    if m[2]:        # "IMG_1.jpg(1).json" belongs to "IMG_1(1).jpg", and says nothing about "IMG_1.jpg"
        stem, ext = posixpath.splitext(name)
        name = f"{stem}{m[2]}{ext}"
    return name


def google_dates(entries: list[Entry]) -> dict[str, float]:
    """photo path → when it was taken, from the .json Google writes beside each photo."""
    out = {}
    for e in entries:
        name = _photo_of(e.path)
        if name is None or e.size > 200_000:
            continue
        try:
            with e.open() as f:
                at = float(json.load(f)["photoTakenTime"]["timestamp"])
            datetime.fromtimestamp(at)
        except Exception:            # another .json of the export's, or a date that makes no sense
            continue
        out[name] = at
    return out


def _photo_date(by_name: dict[str, float], path: str) -> float | None:
    name = _record_of(by_name, path)
    return None if name is None else by_name[name]


def _record_of(by_name: Collection[str], path: str) -> str | None:
    """Which of these records (by the photos' names) is this photo's."""
    if path in by_name:
        return path
    stem, ext = posixpath.splitext(path)
    if stem in by_name:              # it came to Google without an extension, and its record has none either
        return stem
    if ext.lower() in CLIP:          # a Live Photo has one record, the photo's
        for still in (stem + x for e in STILL for x in (e, e.upper())):
            if still in by_name:
                return still
    # Google cuts long names to 46 characters in the .json's name: the longest record the photo's name
    # begins with (a long one: "IMG_1" isn't the record of IMG_10.jpg). Found by shortening the path, not
    # by going through the records: with every part of a big export read together there are hundreds of
    # thousands of them.
    folder = len(path) - len(posixpath.basename(path))
    for n in range(len(path) - 1, folder, -1):
        if len(path[folder:n].encode()) < 40:
            break
        if path[:n] in by_name:
            return path[:n]
    return None


def _lent(record: str, path: str) -> bool:
    """Is a record that was found for this photo or clip (_record_of) another one's: the photo's, for the clip of a Live Photo?"""
    return posixpath.splitext(path)[1].lower() in CLIP and posixpath.splitext(record)[1].lower() in STILL


def _join(records: dict[str, float], more: dict[str, float]) -> dict[str, float]:
    """Adds the records of another part of an export to those of the first. Two photos of one name get neither's date (0.0)."""
    for name, at in more.items():
        if records.setdefault(name, at) != at:
            records[name] = 0.0
    return records


def _export(src: str) -> str | None:
    """Which export an archive is a part of. A big Takeout comes as takeout-…-001.zip, -002.zip and so on
    (some may be unpacked already), iCloud's as … Part 1 of 3.zip: its path without the part's number.
    Google's newer names have a number before the part's, "…Z-2-001.zip": what makes them one export is the
    moment before it, when it was made. None for one that isn't a part."""
    m = next((m for p in PARTS if (m := p.match(src))), None)
    return "".join(m.groups()) if m else None


ICLOUD_FORMATS = ("%A %B %d,%Y %I:%M %p %Z", "%A %B %d,%Y %I:%M %p", "%B %d,%Y %I:%M %p %Z", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%SZ")


def icloud_dates(entries: list[Entry]) -> dict[str, float]:
    """photo name → when it was taken, from iCloud's "Photo Details.csv" files. They have only the names, and
    in a folder with several parts of an export there can be two photos of one name, each with its own date:
    that name gets neither (0.0), and the date in the photo decides."""
    out: dict[str, float] = {}
    for e in entries:
        if not e.path.lower().endswith(".csv") or "photo details" not in e.path.lower():
            continue
        try:
            with e.open() as f:
                rows = csv.DictReader(io.TextIOWrapper(f, encoding="utf-8", errors="replace"))
                for r in rows:
                    name, when = r.get("imgName") or "", (r.get("originalCreationDate") or "").strip()
                    for fmt in ICLOUD_FORMATS:
                        try:
                            at = datetime.strptime(when, fmt).replace(tzinfo=timezone.utc).timestamp()
                        except ValueError:
                            continue
                        if out.setdefault(name, at) != at:
                            out[name] = 0.0
                        break
        except Exception:
            continue
    return out


def _names(entries: list[Entry], kind: str, dates: Collection[str]) -> set[str]:
    """What target() has to know of an export besides a file's path (its `named`)."""
    paths = [e.path for e in entries]
    return _named(dates, paths) if kind == "google" else _notes(paths) | _beside(paths) if kind == "icloud" else set()


def _dates(entries: list[Entry], kind: str) -> dict[str, float]:
    """An export's own records of when its photos were taken: by the photo's path from Google (also in a folder that
    doesn't say whose it is, like one year of Google Photos), by its name alone from iCloud."""
    return icloud_dates(entries) if kind == "icloud" else google_dates(entries)


def _recorded(path: str, kind: str, dates: dict[str, float], others: dict[str, float]) -> float | None:
    """When a photo was taken: from the records in its own archive (dates), or in the other parts of the
    export (others). Those of iCloud's other parts aren't used yet: they have only names, which on an
    iPhone come round again, so the date in the photo goes before them. And Apple's list is of the photos
    in iCloud Photos: it says nothing about a picture of such a name in somebody's iCloud Drive."""
    if kind == "icloud":
        return _photo_date(dates, posixpath.basename(path)) if _drive(path) is None else None
    return _photo_date(dates, path) or _photo_date(others, path)


def _half(dest: str, of: tuple[str, ...]) -> bool:
    """Is this one of a Live Photo's two halves (STILL or CLIP), going by where it's bound for?"""
    return dest.startswith("Photos/Imported/") and dest.lower().endswith(of)


def exif_date(path: str) -> float | None:
    try:
        from PIL import Image
        with Image.open(path) as im:
            ex = im.getexif()
            raw = ex.get_ifd(0x8769).get(36867) or ex.get(306)
        return datetime.strptime(str(raw), "%Y:%m:%d %H:%M:%S").timestamp() if raw else None
    except Exception:
        return None


def video_date(path: str) -> float | None:
    """When a video was recorded, as it says itself. An iPhone writes the time on its clock into it, and that's
    taken like the one in a photo (exif_date), so what was taken together stays together. Others write the moment, in UTC,
    and some cameras the time on their clock as if that were UTC: which it is, the file's date tells (formats._clock)."""
    try:
        r = subprocess.run(["ffprobe", "-v", "quiet", "-print_format", "json", "-show_entries", "format=duration:format_tags", *formats.MEDIA_ONLY, path],
                           capture_output=True, text=True, errors="replace", timeout=60)
        form = json.loads(r.stdout)["format"]
        tags = {k.lower(): v.split(";")[0] for k, v in form["tags"].items()}
        clock = tags.get("com.apple.quicktime.creationdate")
        at = datetime.fromisoformat(clock).replace(tzinfo=None) if clock \
            else datetime.fromisoformat(formats._clock(tags["creation_time"], path, float(form.get("duration") or 0)))
        return at.timestamp() if at.year > 1980 and at.timestamp() < time.time() + 86400 else None      # a clock that was never set
    except Exception:
        return None


def _inside(path: str, ext: str) -> float | None:
    """When a photo or a video was taken, as it says itself."""
    return video_date(path) if ext.lower() in VIDEO else exif_date(path)


# ---------------------------------------------------------------- the job
def status(conn) -> dict[str, Any] | None:
    try:
        return json.loads(db.get_state(conn, "import_status") or "null")
    except ValueError:
        return None


def _save(conn, st: dict[str, Any]) -> None:
    st["at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    db.set_state(conn, "import_status", json.dumps(st))


def _together(other: str, tmp: str, ext: str, when: float | None) -> bool:
    """Is a photo or clip on the NAS of the same moment as the one that's being imported (tmp, going by `when`): the other
    half of its Live Photo? By the dates the two go by, give or take a minute, since Apple's lists have no seconds. Or by
    what they say themselves: from two parts of an export one half can go by Apple's list and the other by the clock of
    the phone, and on a journey that's hours away from it. Without a date it's nobody's other half: a picture that was
    saved from the web has nothing to do with somebody's video of that name."""
    if when and abs(os.path.getmtime(other) - when) < 64:
        return True
    mine = _inside(tmp, ext)
    its = _inside(other, os.path.splitext(other)[1]) if mine else None
    return bool(mine and its and abs(mine - its) < 5)


def _alike(a: str, b: str) -> bool:
    """Are two files the same all the way through? One that can't be read is no copy to count on."""
    try:
        with open(a, "rb") as fa, open(b, "rb") as fb:
            while True:
                x, y = fa.read(1 << 20), fb.read(1 << 20)
                if x != y:
                    return False
                if not x:
                    return True
    except OSError:
        return False


def _spot(full: str, tmp: str, size: int, h: str, when: float | None, half: bool) -> tuple[str, bool]:
    """Where a file (unpacked as tmp) goes that's bound for `full`: there, or under a numbered name when that's taken
    ("name (2).jpg", as organize._unique names them). And whether this very file is at one of those already. The list of
    what's on the NAS only has the files the worker has read, and after a big import that takes it hours. An import
    started again before then (after Stop, a full disk, or a restart of OneNAS in the middle) brought each of those files
    a second time.

    A photo and a clip of one name are one Live Photo to OneNAS. So for either of those (half) a name is taken too when
    another picture's photo or clip has it, one that isn't of the same moment. Two phones have an IMG_7 in one month:
    the second one's photo became "IMG_7 (2)", and its clip, IMG_7.MOV, was played with the first one's."""
    base, ext = os.path.splitext(full)
    free, p, n = "", full, 1
    while True:
        if os.path.lexists(p):                  # a link whose file is away has the name too
            if os.path.isfile(p) and os.path.getsize(p) == size and extract.file_hash(p, size) == h and (size <= extract.FULL_HASH_LIMIT or _alike(p, tmp)):
                return p, True
        else:
            stem = os.path.splitext(p)[0]
            others = [o for x in (*STILL, *CLIP) for o in (stem + x, stem + x.upper()) if os.path.exists(o)] if half else []
            if not free and all(_together(o, tmp, ext, when) for o in others):
                free = p
            if not others:
                return free, False
        n += 1
        p = f"{base} ({n}){ext}"


# For a query on items: not what's only in an unpacked export (see _present; it takes the ones that are being imported)
NOT_IN_EXPORT = f"""(path ~ '^Imports/(Google|iCloud) Drive( \\([^/]*\\))?/' OR path !~ '{UNPACKED}')
                    AND NOT EXISTS (SELECT 1 FROM unnest(%s::text[]) AS f WHERE starts_with(path, f || '/'))"""


def _present(conn, unpacked: list[str]) -> set[str]:
    """What's on the NAS already, by its contents: a file that is one of these isn't imported. An unpacked export
    is read like any folder, and then all of it was "already on the NAS", in the export itself: nothing was
    imported, and who deleted the export after that, as the page says to, had lost it. So what's only in an
    unpacked export isn't among them: one of these folders, or one that's known by its name (UNPACKED). An old
    Takeout in somebody's Drive has come along with that, and is a folder of theirs.

    Nor is a file that the bit-rot check found damaged: it doesn't hold what its checksum says any more. It counted
    all the same, so the good copy of it in an export was left there, where the page says to delete it afterwards."""
    from .routes.duplicates import undamaged
    return {r["hash"] for r in conn.execute(f"SELECT hash FROM items WHERE hash IS NOT NULL AND {NOT_IN_EXPORT}{undamaged()}", (unpacked,))}


# For a query on items: what no import that writes down where a photo waits for its date (import_left) can have brought, and
# nobody has changed since OneNAS first saw it. (For a year is how long that's kept.)
BEFORE = """(added_at < greatest((SELECT value::timestamptz FROM state WHERE key = 'import_left_since'), now() - interval '1 year')
             AND changed_at IS NULL) AS before"""


class _Unsure:
    """The files on the NAS that the list can't tell by their contents. Those the worker hasn't read yet, which after a big
    import takes it hours, wherever they have been put since. And those the last scan didn't meet, for a file that isn't where
    the list has it: moved or renamed over the network, it has its size and date still. Either was brought a second time by the
    next import of the same export, and the page ticks every part of it each time."""

    def __init__(self, conn, unpacked: list[str]):
        self.conn, self.unpacked = conn, unpacked
        self.listed: dict[int, list[dict[str, Any]]] = {}
        self.photos: dict[str, list[dict[str, Any]]] = {}       # those of them that an import brought, by the name they had in it (_where)
        for r in conn.execute(f"""SELECT id, path, size, mtime, added_at, {BEFORE} FROM items
                                  WHERE hash IS NULL AND size > 0 AND mtime IS NOT NULL AND {NOT_IN_EXPORT}""", (unpacked,)):
            self.listed.setdefault(r["size"], []).append(r)
            if r["path"].startswith("Photos/Imported/"):
                self.photos.setdefault(NUMBERED.sub("", posixpath.basename(r["path"])), []).append(r)
        self.met: dict[tuple[int, int], list[str]] | None = None

    def moved(self, row: dict[str, Any]) -> list[str]:
        """Where the file of this row may be now, when it isn't in its place. The whole NAS is gone through for that, once in an
        import that needs it."""
        if row["mtime"] is None or os.path.lexists(os.path.join(config.DATA_ROOT, row["path"])):
            return []
        if self.met is None:
            self.met = self._meet()
        at = int(row["mtime"].timestamp())
        return [p for t in (at - 1, at, at + 1) for p in self.met.get((row["size"], t), [])]

    def _meet(self) -> dict[tuple[int, int], list[str]]:
        from . import storage
        conn, met, batch = self.conn, {}, []        # type: ignore[var-annotated]
        shut = {*locked.folders(conn), *config.EXCLUDE_FOLDERS, *storage.offline(conn), *storage.removed(conn)}

        def put() -> None:
            for r in conn.execute(f"""SELECT path, size, at FROM unnest(%s::text[], %s::bigint[], %s::bigint[]) AS n(path, size, at)
                                      WHERE NOT EXISTS (SELECT 1 FROM items i WHERE i.path = n.path) AND {NOT_IN_EXPORT}""",
                                  (*(list(x) for x in zip(*batch, strict=True)), self.unpacked)):
                met.setdefault((r["size"], r["at"]), []).append(os.path.join(config.DATA_ROOT, r["path"]))
            batch.clear()
        for full, st in scanner.walk(config.DATA_ROOT, shut, [d["name"] for d in storage.configured(conn)]):
            rel = os.path.relpath(full, config.DATA_ROOT)
            if _text(rel) != rel:       # the list has none of those
                continue
            batch.append((rel, st.st_size, int(st.st_mtime)))
            if len(batch) >= 5000:
                put()
        if batch:
            put()
        return met

    def has(self, tmp: str, size: int, at: float | None, name: str) -> bool:
        """Is this file (unpacked as tmp) one of those the worker hasn't read yet? By its size and the date it would get here, or its
        name, and then it's compared: a camera's raw pictures can all be of one size."""
        return any(_alike(tmp, p) for r in self.listed.get(size, []) if at and abs(r["mtime"].timestamp() - at) <= 2 or posixpath.basename(r["path"]) == name
                   for p in (os.path.join(config.DATA_ROOT, r["path"]), *self.moved(r)))


def _on_nas(conn, tmp: str, h: str, unpacked: list[str], large: bool, brought: list[str], unsure: _Unsure) -> bool:
    """Is a file of an export (unpacked as tmp) really on the NAS, when the list has one with its checksum (_present)?

    The list is as old as the last scan. Who took away what an import had brought, to start over, and imported again
    within the hour was told that all of it was "already on the NAS", and who deleted the export after that had lost
    it. So one of those files has to be there still, as OneNAS last saw it (on_disk) or with the same in it. Or it's
    somewhere else since (unsure.moved).

    For a file of over 64 MB (large) that's not enough. Its checksum is of its size and of three pieces of it, the start,
    the middle and the end (extract.file_hash), and two images of one memory card or disk, taken a year apart, can have
    all of those in common: the second one was "already on the NAS" too. So those are compared all the way through, with
    what was here before and with what this import has brought so far (brought), which no scan has found yet."""
    from .routes.duplicates import on_disk, undamaged
    rows = conn.execute(f"SELECT path, size, mtime FROM items WHERE hash = %s AND {NOT_IN_EXPORT}{undamaged()}", (h, unpacked)).fetchall()
    return (not large and any(on_disk(r) for r in rows)
            or any(_alike(tmp, p) for p in (*brought, *(os.path.join(config.DATA_ROOT, r["path"]) for r in rows)))
            or any(_alike(tmp, p) for r in rows for p in unsure.moved(r)))


def _as_before(e: Entry, tmp: str, shut: Collection[str]) -> bool:
    """Is a file (unpacked as tmp) where an older OneNAS put it, from an archive with two Takeouts in it: "Imports/Google
    Dad/Takeout/Drive/…"? By that name it's in an unpacked export, and those don't count as being on the NAS (_present). So
    all of it came a second time, to where it goes now. Only that very place: anywhere else it can be an export that somebody
    has unpacked in Imports, to delete it afterwards."""
    old = f"Imports/Google {e.was}"
    full = os.path.join(config.DATA_ROOT, old)
    return bool(e.was) and os.path.isfile(full) and not locked.is_locked(None, old, shut) and os.path.getsize(full) == os.path.getsize(tmp) and _alike(full, tmp)


def _which(src: str) -> str:
    """Which export an archive or a folder is from, for import_left. Google's are told by the moment they were made, whatever
    folder the parts are in; others by their path without the part's number."""
    m = STAMP.search(src)
    return m[1] if m else _export(src) or src


def _kept(conn, export: str) -> dict[str, float]:
    """The records of this export that came in earlier imports, without their photos."""
    return {r["path"]: r["taken"] for r in conn.execute("SELECT path, taken FROM import_left WHERE export = %s AND taken IS NOT NULL", (export,))}


def _keep(conn, records: dict[str, dict[str, float]], met: dict[str, set[str]]) -> None:
    """Keeps the records (by their export) that no photo in this import had (met), for the import of the part that has it. Each
    export is taken out of `records` when that's done: once is enough."""
    while records:
        export, its = records.popitem()
        left = [(name, at) for name, at in its.items() if name not in met.get(export, ())]
        for i in range(0, len(left), 5000):
            conn.execute("""INSERT INTO import_left (export, path, taken) SELECT %s, * FROM unnest(%s::text[], %s::double precision[])
                            ON CONFLICT (export, path) DO UPDATE SET at = now(), taken = CASE WHEN coalesce(import_left.taken, excluded.taken) = excluded.taken
                                                                                              THEN excluded.taken ELSE 0 END""",
                         (export, *(list(x) for x in zip(*left[i:i + 5000], strict=True))))


def _untouched(rel: str, given: float | None, tmp: str = "") -> bool:
    """Is a photo that an import put at `rel`, with the date `given`, still as it left it: not one that somebody has moved, or
    given another date since? With the export's own copy at hand (tmp) it's compared: one that the bit-rot check found damaged
    isn't that photo any more."""
    p = os.path.join(config.DATA_ROOT, rel)
    return (os.path.isfile(p) and not os.path.islink(p) and (given is None or abs(os.path.getmtime(p) - given) <= 2)
            and (not tmp or os.path.getsize(tmp) == os.path.getsize(p) and _alike(p, tmp)))


def _to_month(conn, item_id: int | None, rel: str, given: float | None, to: str, when: float, batch: str, tmp: str = "", h: str = "") -> tuple[str, str] | None:
    """Gives a photo that an import put at `rel` (_untouched) the date it was taken, and moves it to its own month: `to` is the
    place it would get there today. That's a move that History shows and can undo, in one row for all of an import's. Gives
    where it was and where it is now: the same place for one that was taken in the month of the download, where only the day
    was wrong. None when there was nothing to put right."""
    if not _untouched(rel, given, tmp):
        return None
    shut = locked.folders(conn)         # one can have been locked while an import wrote down where its photos went
    if locked.is_locked(None, rel, shut) or locked.is_locked(None, to, shut):
        return None
    root = config.DATA_ROOT
    old = os.path.join(root, rel)
    at, size = os.path.getmtime(old), os.path.getsize(old)
    if abs(at - when) <= 2:
        return None
    new_rel = rel
    if posixpath.dirname(rel) != posixpath.dirname(to):
        new, there = _spot(os.path.join(root, to), tmp or old, size, h or extract.file_hash(old, size), when, _half(to, STILL + CLIP))
        new_rel = os.path.relpath(new, root)
        # Not when a copy of it is in its own month already, or while the list still has something by the name it would get
        if there or conn.execute("SELECT 1 FROM items WHERE path = %s", (new_rel,)).fetchone():
            return None
    os.utime(old, (when, when))
    try:
        final = organize.move(conn, rel, new_rel, item_id=item_id, batch=batch) if new_rel != rel else new_rel
    except (organize.MoveError, OSError):
        os.utime(old, (at, at))         # as it was: with its own date it would count as put right
        raise
    # With the date a scan will find. By that alone it would be a changed file, and be read (and described by the AI) all over again
    date = datetime.fromtimestamp(os.path.getmtime(os.path.join(root, final)), timezone.utc)
    conn.execute("UPDATE items SET mtime = %s, updated_at = now() WHERE id = %s", (date, item_id))
    return rel, final


def _put_right(conn, export: str, kind: str, batch: str, stopped: Callable[[], bool], more: dict[str, float]) -> Iterator[tuple[str, str, str]]:
    """The photos of this export that came without a date, when their records have come without them (_keep): they get their
    dates, and go to their own months (_to_month). Nothing else would ever do that when the parts of an export are imported
    one after another, each deleted when it's done: the photos stayed in the month of the download, and nothing said so. Gives
    each one's path in the export, where it was and where it is now.

    `more`: the records this import has of that very export. The clip of a Live Photo goes by its photo's, and that wasn't kept
    when the photo was with it. (A photo whose own record is there was in this import too, and has been seen to: _redate.)

    One that somebody has moved or dated since stays written down where it was, and so does one that couldn't go yet: the
    next import tries again."""
    here = conn.execute("""SELECT l.path, l.dest, l.given, i.id FROM import_left l LEFT JOIN items i ON i.path = l.dest
                           WHERE l.export = %s AND l.dest IS NOT NULL ORDER BY l.path""", (export,)).fetchall()
    dates = _kept(conn, export) if here else {}
    for n, r in enumerate(here if dates or more else []):
        if n % 50 == 49 and stopped():
            return
        when = _recorded(r["path"], kind, dates, {})
        if not when and (its := _record_of(more, r["path"])) and _lent(its, r["path"]):
            when = more[its]
        if not when:
            continue
        to = "/".join([*r["dest"].split("/")[:3], _month(when), posixpath.basename(r["path"])])
        try:
            went = _to_month(conn, r["id"], r["dest"], r["given"], to, when, batch)
        except (organize.MoveError, OSError) as ex:
            log.info("couldn't put %s in its own month: %s", r["dest"], ex)
            continue
        if went:
            _settled(conn, r["dest"])
            yield r["path"], *went


def _note(conn, export: str, path: str, dest: str) -> None:
    """Writes down where a photo is that came without a date (_put_right, _redate)."""
    conn.execute("""INSERT INTO import_left (export, path, dest, given) VALUES (%s, %s, %s, %s)
                    ON CONFLICT (export, path) DO UPDATE SET at = now(), dest = excluded.dest, given = excluded.given""",
                 (export, path, dest, os.path.getmtime(os.path.join(config.DATA_ROOT, dest))))


def _settled(conn, dest: str) -> None:
    """The photo that waited for its date there isn't there any more. All that was written down about it goes: a photo can be in
    an export more than once, in its year and in albums. The next one of its name may get this very place."""
    conn.execute("DELETE FROM import_left WHERE dest = %s AND taken IS NULL", (dest,))
    conn.execute("UPDATE import_left SET dest = NULL, given = NULL WHERE dest = %s", (dest,))


def _dateless(conn, r: dict[str, Any], at: float, month: str, when: float | None) -> bool:
    """Did an older OneNAS put this photo there (its row; `at`: the file's date) for want of a date? It wrote nothing down. So by
    what an import gave such a photo: the date of the download, and that month. That's from not long before OneNAS first saw
    it, and the photo itself knows nothing of it.

    Not one that somebody has given another date since, or moved there, nor one that was put back there in History. And with
    its date at hand (`when`) only if that's earlier, and in another month: two people's exports can both have a photo,
    each with a date of its own, and it doesn't go to and fro between those."""
    if not r["before"] or not -86400 < r["added_at"].timestamp() - at < 366 * 86400 or abs(r["mtime"].timestamp() - at) > 2:
        return False
    if month not in ("Undated", _month(at)) or when and (when > at or _month(when) == month):
        return False
    its = _inside(os.path.join(config.DATA_ROOT, r["path"]), posixpath.splitext(r["path"])[1])
    return not (its and abs(its - at) <= 2 or conn.execute("SELECT 1 FROM moves WHERE to_path = %s LIMIT 1", (r["path"],)).fetchone())


def _where(conn, e: Entry, kind: str, named: Collection[str], h: str, unsure: _Unsure, when: float | None = None) -> list[dict[str, Any]]:
    """The places where an earlier import may have put this photo for want of its date: under the month of the download.
    `when`: its date, once that's known.

    Which those were is written down (import_left). So it's found before any scan has met it, and also with an export that was
    asked for anew: that has other dates, in another month. By its name alone, as it can come again in an album (they're
    compared: _untouched).

    From before it was, it's a file in one of the folders for a month, under the name it gets there or a numbered one, where
    that was taken: with the date it has in this very archive, or one that tells as much (_dateless). Not one that somebody has
    renamed, and nothing outside Photos/Imported. Also one the worker hasn't read yet, which the list has without a checksum:
    who gets the part again at once and imports it had each of those a second time, in its own month."""
    was = _place(e.path, kind, e.when, named)
    if not was.startswith("Photos/Imported/"):
        return []
    top, name = "/".join(was.split("/")[:3]), posixpath.basename(was)
    noted = conn.execute("""SELECT i.id, l.dest AS path, l.given FROM import_left l LEFT JOIN items i ON i.path = l.dest
                            WHERE l.dest IS NOT NULL AND regexp_replace(l.path, '^.*/', '') = %s ORDER BY l.path <> %s, l.path""", (name, e.path)).fetchall()
    listed = conn.execute(f"SELECT id, path, mtime, added_at, {BEFORE} FROM items WHERE hash = %s AND starts_with(path, %s) ORDER BY path", (h, f"{top}/")).fetchall()
    stem, ext = posixpath.splitext(name)
    its = re.compile(rf"{re.escape(top)}/(\d{{4}}/\d\d|Undated)/{re.escape(stem)}( \(\d+\))?{re.escape(ext)}")
    out, known = [], {r["path"] for r in noted}
    for r in (*listed, *unsure.photos.get(NUMBERED.sub("", name), ())):
        m = its.fullmatch(r["path"])
        full = os.path.join(config.DATA_ROOT, r["path"])
        if not m or r["path"] in known or not os.path.isfile(full):
            continue
        at = os.path.getmtime(full)
        if m[1] == _month(e.when) and (not e.when or abs(at - e.when) <= 2) or _dateless(conn, r, at, m[1], when):
            out.append({**r, "given": at})
    return [*noted, *out]


def _redate(conn, e: Entry, kind: str, when: float, named: Collection[str], tmp: str, h: str, unsure: _Unsure, batch: str) -> tuple[str, str] | None:
    """Puts right a photo that is here already, under the month of the download (_where). An earlier import found no record of
    when it was taken, since the part of the export with its record couldn't be read then or wasn't picked, and the
    photo itself doesn't say. Importing that part later left it where it was, being "already on the NAS". It gets its
    date now and goes to its own month (_to_month)."""
    for r in _where(conn, e, kind, named, h, unsure, when):
        to = "/".join([*r["path"].split("/")[:3], _month(when), posixpath.basename(e.path)])
        try:
            went = _to_month(conn, r["id"], r["path"], r["given"], to, when, batch, tmp, h)
        except (organize.MoveError, OSError) as ex:
            log.info("couldn't put %s in its own month: %s", r["path"], ex)
            return None
        if went:
            _settled(conn, r["path"])
            return went
    return None


def _begun(sources: list[str]) -> dict[str, Any]:
    return {"state": "running", "sources": sources, "done": 0, "total": 0, "imported": 0, "duplicates": 0, "dated": 0,
            "bytes": 0, "errors": [], "failed": 0, "folders": [], "message": "Reading the exports"}


def _clear(root: str, leave: Callable[[], bool] = lambda: False) -> None:
    """Takes away what an import that was cut off left behind: the file it was unpacking when the power went or OneNAS
    was restarted (UNFINISHED). Scans leave that name out, so it was on no list, and it stayed for good, taking up
    room, unless a later import happened to unpack into the very same folder. Only a file of that name, only in the
    folders an import fills, and only by who holds _lock: there's one import at a time, so none is being written now."""
    for top in INTO:
        for dp, dirs, names in os.walk(os.path.join(root, top)):
            if leave():
                return
            dirs[:] = [d for d in dirs if d not in scanner.SYSTEM_DIRS]
            left = os.path.join(dp, UNFINISHED)
            if UNFINISHED in names and os.path.isfile(left) and not os.path.islink(left):
                try:
                    os.unlink(left)
                except OSError as ex:
                    log.info("couldn't take away %s: %s", left, ex)


def run(conn, sources: list[str]) -> dict[str, Any]:
    """Import each export (paths relative to the NAS). Returns the final status."""
    root = config.DATA_ROOT
    st = _begun(sources)
    _clear(root)
    shut = set(locked.folders(conn))
    conn.execute("DELETE FROM import_left WHERE at < now() - interval '1 year'")
    # The unpacked exports among them, and what one of the archives was unpacked into beside it: that has its name, "iCloud
    # Photos" too. Not a folder that was picked for the archives in it, or that an import fills
    unpacked = [s for s in sources if os.path.isdir(os.path.join(root, s)) and not _archives(os.path.join(root, s))]
    unpacked += [ARCHIVE.sub("", s) for s in sources if re.match(EXPORT, posixpath.basename(s).lower())]
    unpacked = [s for s in unpacked if not FILLED.match(f"{s}/") and not any(d.startswith(f"{s}/") for d in INTO)]
    have, unsure = _present(conn, unpacked), _Unsure(conn, unpacked)
    sure: set[str] = set()              # what's on the NAS for certain: this import brought it, or looked
    big: dict[str, list[str]] = {}      # but a file of over 64 MB is known by three pieces of it only: where the ones it brought are, by their checksum
    folders: set[str] = set()
    left_out = stay = redated = 0
    dateless: dict[str, set[str]] = {}  # the photos of an export (_which) that went by the archive's date, for want of any other
    records: dict[str, dict[str, float]] = {}       # and all the records of one, and those that photos in this import had (_keep)
    met: dict[str, set[str]] = {}
    kinds: dict[str, str] = {}
    made: list[str] = []                # the folders this import made, or took a photo out of
    batch = f"import-{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"      # for History: the photos this import puts in their own months (_redate)
    unread: dict[str, str] = {}         # the exports that can't be read, and why

    def still(src: str) -> str:
        shut.update(locked.folders(conn))       # one can have been locked since this began
        return _still(src, shut)

    def stopped() -> bool:
        if not db.get_state(conn, "import_cancel"):
            return False
        st["state"] = "cancelled"
        st["message"] = "Stopped. What was imported stays."
        return True

    def folder_for(full: str) -> str:
        """Makes a folder, and writes down which of those on the way there it had to make."""
        new, p = [], full
        while not os.path.isdir(p) and len(p) > len(root):
            new.append(p)
            p = os.path.dirname(p)
        organize.make_dirs(full)
        made.extend(new)
        return full

    def emptied(was: str) -> list[str]:
        """The folders of the month and the year that a photo has just left."""
        month = os.path.dirname(os.path.join(root, was))
        return [month, os.path.dirname(month)]

    try:
        # A big export comes in parts, and the record of a photo's date is often in another part than the
        # photo. So the records of every part of such an export are read before any of it is unpacked.
        # (Of that export only: two people's exports, picked together, hold the same paths.)
        parts: dict[str, list[str]] = {}
        for src in sources:
            if key := _export(src):
                parts.setdefault(key, []).append(src)
        own: dict[str, dict[str, float]] = {}            # each part's records
        shared: dict[str, dict[str, float]] = {}         # and those of all the parts of its export
        called: dict[str, set[str]] = {}                 # and what they show the folder of Google Photos to be called (_names)
        for key, group in parts.items():
            if len(group) < 2:
                continue                                 # only one part of it was picked: read when its turn comes
            for src in group:
                st["message"] = f"Reading the dates in {src}"
                _save(conn, st)
                if stopped():
                    return st
                try:
                    entries, close = _open(still(src), shut)
                    try:
                        kind = kind_of([e.path for e in entries])
                        own[src] = _dates(entries, kind)
                    finally:
                        close()
                    called.setdefault(key, set()).update(_names(entries, kind, own[src]))
                    _join(shared.setdefault(key, {}), own[src])
                except Exception as ex:          # one that can't be read: that's said when its turn comes
                    log.info("couldn't read the dates in %s: %s", src, ex)
        for src in sources:
            try:
                entries, close = _open(still(src), shut)
            except Exception as ex:
                # A part that was only half downloaded, say. It used to end the import, with no word about which one
                # it was. The others are imported all the same.
                log.info("couldn't read %s: %s", src, ex)
                unread[src] = _why(ex)
                st["failed"] += 1
                st["errors"].insert(0, f"{src}: can't be read: {unread[src]}"[:300])
                continue
            try:
                kind = kind_of([e.path for e in entries])
                dates = own.get(src)
                if dates is None:
                    dates = _dates(entries, kind)
                others, which = shared.get(_export(src) or "", {}), _which(src)
                # The records that came with another part before this one. What's in the next folder called Takeout, or the next
                # "iCloud Photos Part 1 of 3", can be somebody else's: the date in the photo goes before those (listed)
                last: dict[str, float] = {}
                if kind != "other":
                    kinds[which] = kind
                    before = _kept(conn, which)
                    if kind == "google" and STAMP.search(src):
                        others = _join(before, others)
                    else:
                        last = _join(before, others if kind == "icloud" else {})
                    _join(records.setdefault(which, {}), dates)
                named = _names(entries, kind, {**last, **others, **dates}) | called.get(_export(src) or "", set())
                todo = [(e, t) for e in entries if not _own(e.path, kind, dates, named) and (t := target(e.path, kind, None, named))]
                left_out += sum(_own(e.path, kind, dates, named) for e in entries if not LITTER.search(e.path))
                # A folder that's no export of Google's or Apple's, nor a part of one: its files are on the NAS as they
                # are. They aren't copied, and the page says that they are only in there.
                there: set[str] = set()
                if src in unpacked and kind == "other" and not re.search(UNPACKED, f"{src}/"):
                    there = {r["hash"] for r in conn.execute("SELECT hash FROM items WHERE hash IS NOT NULL AND starts_with(path, %s)", (f"{src}/",))} - have
                # A Live Photo is a photo and a short clip of the same name, and OneNAS plays it when the two are
                # in one folder. So a clip without a record goes by its photo's date, and after it, whatever date
                # is in the clip. (live: their path without the extension → that date, once it's known)
                photos = {posixpath.splitext(e.path)[0] for e, t in todo if _half(t, STILL)}
                live: dict[str, float | None] = {}
                given: dict[str, str] = {}               # and → the name one with no date got on the NAS
                for e, t in todo:
                    stem = posixpath.splitext(e.path)[0]
                    if _half(t, CLIP) and stem in photos and not _recorded(e.path, kind, dates, others):
                        live[stem] = None
                todo.sort(key=lambda x: _half(x[1], CLIP) and posixpath.splitext(x[0].path)[0] in live)
                need = sum(e.size for e, _ in todo)
                free = shutil.disk_usage(root).free
                if todo and need + (1 << 30) > free:
                    raise RuntimeError(f"{src} needs {need / 1e9:.1f} GB unpacked and the NAS has {free / 1e9:.1f} GB free")
                st["total"] += len(todo)
                st["message"] = f"Importing {src}"
                for n, (e, plain) in enumerate(todo):
                    if n % 50 == 0:
                        _save(conn, st)
                        shut.update(locked.folders(conn))
                        if stopped():
                            return st
                    stem = posixpath.splitext(e.path)[0]
                    when = _recorded(e.path, kind, dates, others) or (live.get(stem) if _half(plain, CLIP) else None)
                    ext = os.path.splitext(plain)[1].lower()
                    media = ext in MEDIA
                    tmp = ""
                    try:
                        dest_rel = _place(e.path, kind, when or e.when, named)
                        # Unpacked in the folder it's bound for, under a name that scans leave out. Except a photo
                        # or video with no record of its date: the date inside it says which year and month it belongs
                        # in, so it's unpacked beside the year folders and read before one is chosen. (The folder
                        # used to be chosen first, from the archive's date, and the photo read only afterwards.)
                        undated = media and not when and plain.startswith("Photos/Imported/")
                        folder = folder_for(os.path.join(root, plain.rsplit("/", 2)[0] if undated else posixpath.dirname(dest_rel)))
                        tmp = os.path.join(folder, UNFINISHED)      # one at a time, so one name does: its own with more to it can be too long
                        if os.path.lexists(tmp):
                            os.unlink(tmp)      # not written over: an import cut off at the wrong moment left it as a second name of its last file
                        with e.open() as fi, open(tmp, "wb") as fo:
                            shutil.copyfileobj(fi, fo, 1 << 20)
                        if e.when:
                            os.utime(tmp, (e.when, e.when))      # the date in a video is read by it (video_date)
                        size = os.path.getsize(tmp)
                        h = extract.file_hash(tmp, size)
                        large = size > extract.FULL_HASH_LIMIT
                        elsewhere = h in sure or h in have and _on_nas(conn, tmp, h, unpacked, large, big.get(h, []), unsure) or _as_before(e, tmp, shut)
                        # Apple's list in another part has only names, which come round again: the date in the photo goes before it
                        its = posixpath.basename(e.path) if kind == "icloud" else e.path
                        listed = _photo_date(last, its) if undated else None
                        if media and not when and (not elsewhere or listed or stem in live):
                            inside = None if stem in live and ext in VIDEO else _inside(tmp, ext)
                            when = inside or listed
                            if undated:
                                dest_rel = _place(e.path, kind, when or e.when, named)
                        elsewhere = elsewhere or unsure.has(tmp, size, when or e.when, posixpath.basename(e.path))
                        if stem in live and _half(plain, STILL):
                            live[stem] = when or live[stem]
                        # Here already, but maybe under the month of the download, when its date has only come now. Not only
                        # for one with a record of its own: the clip of a Live Photo goes where its photo goes
                        went = _redate(conn, e, kind, when, named, tmp, h, unsure, batch) if when and media else None
                        # Or it's here, and waits for its date as this one does. That can come with another part of this export too
                        waits = next((r["path"] for r in _where(conn, e, kind, named, h, unsure) if _untouched(r["path"], r["given"], tmp)),
                                     None) if undated and not when and kind != "other" else None
                        if waits:
                            _note(conn, which, e.path, waits)
                        dest, known = os.path.join(root, dest_rel), elsewhere or h in there or went is not None or waits is not None
                        half = _half(dest_rel, STILL + CLIP)
                        if not known or half and not when:
                            dest, here = _spot(dest, tmp, size, h, when, half)
                            known = known or here
                            if half and not when:        # no moment to tell its other half by: that's the one with its name in the export
                                beside = given.get(stem, "") + os.path.splitext(dest)[1]
                                if not known and os.path.dirname(beside) == os.path.dirname(dest) and not os.path.exists(beside):
                                    dest = beside
                                given[stem] = os.path.splitext(dest)[0]
                        if known:
                            if went:
                                st["dated"] += 1
                                redated += went[0] != went[1]
                                folders.add("/".join(plain.split("/")[:2]))
                                made += emptied(went[0])
                            os.unlink(tmp)
                            have.add(h)
                            stay += h in there
                            st["duplicates"] += 1
                        else:
                            into = folder_for(os.path.dirname(dest))
                            organize.match_owner(tmp, into)
                            dest = organize.place(tmp, dest)        # never over a file that took the name a moment ago
                            have.add(h)
                            if when and media:
                                os.utime(dest, (when, when))
                                st["dated"] += 1
                            elif e.when:
                                os.utime(dest, (e.when, e.when))
                            if undated and not when and kind != "other":
                                dateless.setdefault(which, set()).add(e.path)
                                at = _rel(dest)
                                _settled(conn, at)          # one that was here once
                                _note(conn, which, e.path, at)
                            st["imported"] += 1
                            st["bytes"] += e.size
                            folders.add(dest_rel.split("/")[0] + "/" + dest_rel.split("/")[1] if "/" in dest_rel else dest_rel)
                        if not large:
                            sure.add(h)
                        elif not elsewhere:
                            big.setdefault(h, []).append(dest)
                        if media and (kind == "google" or kind == "icloud" and plain.startswith("Photos/Imported/")):
                            met.setdefault(which, set()).update(x for some in (dates, others, last)
                                                                if (x := _record_of(some, its)) is not None and not _lent(x, its))
                    except Exception as ex:
                        if tmp and os.path.exists(tmp):
                            os.unlink(tmp)
                        st["failed"] += 1
                        if len(st["errors"]) < 50:
                            st["errors"].append(f"{e.path}: {ex}"[:300])
                    st["done"] += 1
            finally:
                close()
        its_own = {key: some for key, some in records.items() if STAMP.fullmatch(key)}
        _keep(conn, records, met)
        for key, kind in kinds.items():
            for path, was, now in _put_right(conn, key, kind, batch, stopped, its_own.get(key, {})):
                st["dated"] += 1
                redated += was != now
                folders.add("Photos/Imported")
                made += emptied(was)
                dateless.get(key, set()).discard(path)
            if st["state"] != "running":
                return st
        st["state"] = "failed" if unread else "done"      # "Didn't finish" on the page. "Last import" sounds as if everything were here
        st["folders"] = sorted(folders)
        st["message"] = f"Imported {st['imported']:,} files; {st['duplicates']:,} were already on the NAS"
        if stay:
            st["message"] += f" ({stay:,} of them only in the folder you picked: keep that)"
        if redated:
            st["message"] += f"; {redated:,} photos that were here without the date they were taken got it and went to that month's folder (History shows each move)"
        if left_out:
            st["message"] += f"; {left_out:,} of Google's own records (of the photos, the albums and the export) were left out"
        if st["failed"] > len(st["errors"]):       # "50" was all it ever said
            st["message"] += f"; {st['failed']:,} couldn't be imported (the first {len(st['errors'])} are listed)"
        names = list(unread)
        if len(names) == 1:
            st["message"] += f". Nothing in {names[0]} was imported, because it can't be read: {unread[names[0]]}"
        elif names:
            st["message"] += (f". {len(names)} exports can't be read, so nothing in them was imported: {', '.join(names[:5])}"
                              + (f" and {len(names) - 5:,} more" if len(names) > 5 else ""))
        # Where the photos are that nothing gave a date, and that this can still come (_put_right). It used to be said only of an
        # export with a part that couldn't be read, and not when the parts are imported one after another
        if waiting := sum(len(dateless.get(key, ())) for key in {_which(n) for n in names}):
            st["message"] += (f". {waiting:,} photos went to the month of the export, since nothing says when they were taken: that can be in what couldn't "
                              "be read. Once you have it again, import it, and they go to their own month")
        rest = sum(map(len, dateless.values())) - waiting
        if rest and any(_export(s) and dateless.get(_which(s)) for s in sources if s not in unread):
            st["message"] += (f". {rest:,} photos went to the month of the export, since nothing says when they were taken. If that's in another part of it, "
                              "they go to their own month once you've imported that too")
        return st
    except Exception as ex:
        st["state"] = "failed"
        st["message"] = str(ex)[:300]
        return st
    finally:
        for p in sorted(set(made), key=len, reverse=True):      # those with nothing in them: what was to go there is on the NAS already, or went to its own month
            with contextlib.suppress(OSError):
                os.rmdir(p)
        try:
            _keep(conn, records, met)           # also when it was stopped: the next part may be imported without this one
        except Exception as ex:
            log.warning("couldn't keep the records of the photos that weren't here: %s", ex)
        st["folders"] = sorted(folders)
        if st["state"] == "done" or st["imported"] or st["dated"]:       # what came before a Stop or a failure too: it was found with the hourly scan
            db.set_state(conn, "scan_requested", "1")
        _save(conn, st)


# ---------------------------------------------------------------- API
def candidates(conn) -> list[dict[str, Any]]:
    """Exports OneNAS can see: archives named like Takeout's or iCloud's, the folders they were unpacked into
    (FOLDER; for "Takeout 2" see _folder), and an iCloud folder with Apple's list of the photos' dates in it."""
    sc, sp = accounts.scope_sql()
    archive = f"lower(name) ~ '{EXPORT}'"
    rows = conn.execute(f"""SELECT path, size FROM items WHERE {archive}
                            AND path NOT LIKE '\\_to\\_delete/%%'{sc} ORDER BY path""", sp).fetchall()
    out = [{"path": r["path"], "size": r["size"], "folder": False} for r in rows]
    # All of them: a big export has dozens of parts, and one that's unpacked but isn't on the page looks imported.
    # But not the folder the archives themselves are kept in, when that's called Takeout: everything on the
    # page is ticked at first, and importing that folder brought a second copy of every archive.
    dirs = conn.execute(f"""SELECT DISTINCT coalesce(substring(path from '^((?:.*/)?{FOLDER})/'),
                                                     substring(path from '^((?:.*/)?iCloud[^/]*)/(?:[^/]+/)?Photo Details[^/]*\\.csv$')) AS p FROM items
                            WHERE (path ~ '{UNPACKED}' OR name LIKE 'Photo Details%%.csv') AND NOT {archive}{sc} ORDER BY p""", sp).fetchall()
    for d in dirs:
        if d["p"] and not d["p"].startswith("_to_delete/") and not FILLED.match(f"{d['p']}/"):
            out.append({"path": d["p"], "size": None, "folder": True})
    return out


def settle(conn) -> dict[str, Any] | None:
    """How the import is getting on, or how the last one ended. (Also asked when OneNAS starts, for one that a restart cut off.)

    An import is a thread of this process. It holds _lock from before it writes "running" until it has written how it
    ended, so "running" with the lock free is what a restart of OneNAS in the middle left behind. Nothing ever changed it:
    the page said Importing for ever, Stop did nothing and the exports stayed hidden, so it couldn't be started again.
    And the file it was unpacking then, under its hidden name, took up room until the next import, if there ever was one."""
    st = status(conn)
    if not st or st.get("state") != "running" or not _lock.acquire(blocking=False):
        return st
    busy = False
    try:
        # Read again now that none can be running: one that ended since the first look has written how, and that stays.
        st = status(conn)
        if st and st.get("state") == "running":
            st["state"] = "failed"
            st["message"] = "Stopped when OneNAS restarted. Import again to go on: what's already here is skipped."

            def tidy() -> None:
                try:
                    _clear(config.DATA_ROOT, _wanted.is_set)        # an import that's to start does this itself, first of all
                finally:
                    _lock.release()
            try:
                db.set_state(conn, "scan_requested", "1")       # how much that is wasn't written down any more
                _save(conn, st)
            finally:                    # also when the disk is too full to write that: this may be what filled it
                threading.Thread(target=tidy, daemon=True).start()
                busy = True
        return st
    finally:
        if not busy:
            _lock.release()


def at_start() -> None:
    """When OneNAS starts: settles an import that was cut off when it last stopped."""
    try:
        with db.connect() as c:
            settle(c)
    except Exception as ex:             # the disk is full, say: OneNAS starts all the same
        log.warning("couldn't tidy up after an import that was cut off: %s", ex)


@router.get("/api/import")
def get_import():
    with db.connect() as c:
        st = settle(c)
        return {"candidates": candidates(c), "status": st}


@router.post("/api/import")
def start(request: Request, body: dict = Body(...)):
    if not accounts.is_owner():
        raise HTTPException(403, "Only the owner can import")
    paths = body.get("paths")
    if not isinstance(paths, list):
        raise HTTPException(400, "Choose an export")
    # Every one that's asked for: a big Takeout comes in dozens of parts and the page ticks them all.
    # Only the first 50 were taken, nothing said so, and the rest looked imported like the others.
    srcs: list[str] = []
    with db.connect() as c:
        shut = locked.folders(c)
    for p in paths:
        rel = organize.picked(str(p))
        full = os.path.join(config.DATA_ROOT, rel or "")
        if not rel or not (os.path.isdir(full) or (os.path.isfile(full) and ARCHIVE.search(rel))):
            raise HTTPException(400, f"Not an export OneNAS can read: {p}")
        # What's imported can be read by everybody who may look into Imports
        leads = os.path.relpath(os.path.realpath(full), os.path.realpath(config.DATA_ROOT)).replace(os.sep, "/")
        if leads == ".." or leads.startswith("../"):
            raise HTTPException(400, f"{rel} is a link that leads out of OneNAS's folders. Choose the export itself")
        if leads == ".":
            raise HTTPException(400, f"{rel} is a link that leads to all of the NAS. Choose the export itself")
        if locked.is_locked(None, rel, shut) or locked.is_locked(None, leads, shut):
            raise HTTPException(400, f"{rel} is in a locked folder. Move the export out of it first")
        if _apart(leads) and not _apart(rel):
            raise HTTPException(400, f"{rel} is a link that leads to {leads}, and what's in there isn't for everybody. Choose the export itself")
        # By a link it's the place that this leads to: by that name the list has what's in there, and knows it for the export's own
        # (_present). Under the link's it was all "already on the NAS", in the export itself
        rel, full = leads, os.path.join(config.DATA_ROOT, leads)
        ones = [f"{rel}/{n}" for n in _takeouts(full)]
        if f"{rel}/" in INTO or FILLED.match(f"{rel}/") and os.path.isdir(full) and not re.fullmatch(FOLDER, posixpath.basename(rel), re.I):
            # One of the folders an import fills: what's in there is imported already. It was copied once more, into Imports/Imports.
            # Somebody can have put an export there, though
            ones += [one for n in _dirs(full) if re.fullmatch(FOLDER, n, re.I) and (one := f"{rel}/{n}") not in ones]
            if away := next((one for one in ones if locked.is_locked(None, one, shut)), None):
                raise HTTPException(400, f"{away} is in a locked folder. Move the export out of it first, or choose the others by themselves")
            packed = [f"{rel}/{n}" for n in _archives(full)]
            if not ones and not packed:
                raise HTTPException(400, f"{rel} is where OneNAS puts what it has imported, and there's no export in it. Choose the export itself")
            srcs += packed
        else:                   # with what else is in there. What's locked in it is told then (_folder)
            ones = [one for one in ones if not locked.is_locked(None, one, shut)] + [rel]
        for one in ones:
            srcs += [*(f"{one}/{n}" for n in _archives(os.path.join(config.DATA_ROOT, one))), one]
    srcs = list(dict.fromkeys(srcs))      # one named twice would only be unpacked twice
    if not srcs:
        raise HTTPException(400, "Choose an export")
    _wanted.set()
    try:
        # Not at once: settle holds it too, to look at what a restart left and to clear that away
        if not _lock.acquire(timeout=3):
            raise HTTPException(409, "An import is already running")
    finally:
        _wanted.clear()
    # For the Tasks page and the activity log, where dozens of names don't fit a line
    named = ", ".join(srcs) if len(srcs) <= 3 else f"{srcs[0]} and {len(srcs) - 1:,} more"

    def go():
        try:
            with db.connect() as c:
                from . import tasks
                with tasks.running("import", named):
                    run(c, srcs)
                tasks.done("import", 1)
        finally:
            _lock.release()
    try:
        # Written here, and not by the job once it gets going: the page asks how it's going as soon as it has
        # this answer. Until then it was told how the last import ended, and showed that and didn't look again.
        with db.connect() as c:
            db.set_state(c, "import_cancel", None)       # an old Stop. From here on one is for this import
            _save(c, _begun(srcs))
        threading.Thread(target=go, daemon=True).start()
    except Exception:
        _lock.release()
        raise
    activity.log("system", f"Started importing {named}", request)
    return {"ok": True}


@router.post("/api/import/cancel")
def cancel():
    with db.connect() as c:
        db.set_state(c, "import_cancel", "1")
    return {"ok": True}


def iter_entries(full: str) -> Iterator[Entry]:
    entries, close = _open(full)
    try:
        yield from entries
    finally:
        close()
