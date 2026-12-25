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
by. The clip of a Live Photo goes by its photo. A photo that an earlier import had to put under the
archive's date, for want of its record, gets its date and goes to its month when a later import
brings the record (_redate). Those records of Google's own are all that's left out of an export
(OWN), and the result says how many: a .json in Drive is somebody's file like any other.

The exports themselves are left where they are; delete them when you're happy with the result.
Runs in the background; its progress is on the Import page.
"""
import csv
import io
import json
import logging
import os
import posixpath
import re
import shutil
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

from . import accounts, activity, config, db, extract, formats, organize, scanner

log = logging.getLogger("onenas.importer")
router = APIRouter()
_lock = threading.Lock()
VIDEO = {".mp4", ".mov", ".m4v", ".avi", ".3gp", ".mkv", ".webm", ".mts"}
MEDIA = VIDEO | {".jpg", ".jpeg", ".png", ".heic", ".heif", ".gif", ".webp", ".tif", ".tiff", ".bmp", ".avif", ".jxl", ".dng", ".raw", ".cr2", ".nef", ".arw"}
# What Google calls the folder of Google Photos in its export, in the languages OneNAS knows that in: it's named in the
# account's own. In any other language the folder is known by the records in it (_named).
PHOTOS = r"google (?:photos|fotos|foto|фото|снимки)|fotky google|zdjęcia google"
# What Google adds to its export for itself: in Google Photos a .json beside each photo (google_dates reads those),
# one for each album and a few for all of them, and at the top a page that lists what's in the archive. Only there.
# Every .json used to be left out, and who deleted the export had lost those in Drive, which are somebody's own
# (also in a folder of theirs that's called Google Photos), and the chats, tasks and places Google gives in no other form.
OWN = re.compile(rf"^(?:(?!(?:icloud ?)?drive/)[^/]*/)*(?:(?:{PHOTOS})/.*\.json|takeout(?: \d+)?/archive_browser\.html)$", re.I)
IN_PHOTOS = re.compile(rf"(^|/)(?:{PHOTOS})/", re.I)             # in a folder of one of those names
TAKEOUT = r"Takeout(?: \d+)?"          # the folder an export of Google's is in, and what a Mac calls the next one beside it
# A folder in which a Takeout is somebody's own, and not an export to import: their Drive (Google saves an export there, if
# asked to), also under the name Apple gives a part of it ("iCloud Drive Part 1 of 2")
THEIRS = r"(?:google |icloud ?)?drive|icloud[^/]* \d+ [^/\d]+ \d+"
# What the paths of Google's export begin with (kind_of): Takeout, or the folder Google Photos by itself. Or a folder with one of
# those right in it: a Takeout that somebody gave another name, or an archive they made of what they had unpacked
TOP = re.compile(rf"{TAKEOUT}/|(?:{PHOTOS})/|(?!(?:{THEIRS})/)[^/]+/(?:takeout-[^/]*/)?(?:{TAKEOUT}/[^/]+|{PHOTOS})/", re.I)
PACKED = re.compile(rf"(?:(?!(?:{THEIRS}|\.\.)/)[^/]+/)?(?:takeout-[^/]*/)?{TAKEOUT}(?=/[^/]+/)", re.I)      # where it begins in such an archive (_plain)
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
PARTS = (re.compile(r"^(.+?)(?:(?<=Z)-\d+)?-\d{3}(?:\.zip|\.tgz|\.tar\.gz|\.tar|/Takeout)$", re.I),      # takeout-…Z-001.zip (or …Z-2-001.zip), or the folder it was unpacked into
         re.compile(r"^((?:.*/)?Takeout)(?: \d+)?$", re.I),                                # Takeout, "Takeout 2": the folders a Mac unpacks them into, side by side
         re.compile(r"^((?:.*?/)??)([^/]*icloud[^/]* )\d+( [^/\d]+ \d+)(?:\.zip|/\2\d+\3)?$", re.I))      # iCloud Photos Part 1 of 3.zip, or its folder (from Windows in another of that name)
ICLOUD_DRIVE = ("icloud drive", "iclouddrive")      # the folder with somebody's own files in an iCloud export
RECORD = re.compile(r"^(.+?)(\(\d+\))?\.json$", re.I)
STILL, CLIP = (".heic", ".heif", ".jpg", ".jpeg", ".avif"), (".mov", ".mp4")      # a Live Photo's two halves (routes/common.py pairs them)


class Entry:
    def __init__(self, path: str, size: int, when: float | None, opener: Callable[[], IO[bytes]]):
        self.path, self.size, self.when, self.open = path, size, when, opener


def _plain(entries: list[Entry]) -> list[Entry]:
    """An archive that somebody made themselves, of what they had unpacked, can have more before the paths of the export: the
    folder it was in ("My export/Takeout/Drive/…"), the number a Mac gave it ("Takeout 2/…"), the "./" that tar writes.
    That's left off, since where a file goes is found by its path in the export (as for a folder: _takeouts, _folder).
    Not with two Takeouts in it: they can be two people's, with photos of one name."""
    for e in entries:
        e.path = re.sub(r"^(\./)+", "", e.path)
    tops = {m[0] for e in entries if not LITTER.search(e.path) and (m := PACKED.match(e.path))}
    if len(tops) == 1 and (top := tops.pop()) != "Takeout":
        for e in entries:
            if e.path.startswith(f"{top}/"):
                e.path = f"Takeout{e.path[len(top):]}"
    return entries


def _zip(full: str) -> tuple[list[Entry], Callable[[], None]]:
    z = zipfile.ZipFile(full)

    def opener(i: zipfile.ZipInfo) -> Callable[[], IO[bytes]]:
        return lambda: z.open(i)
    out = [Entry(i.filename, i.file_size, time.mktime(i.date_time + (0, 0, -1)) if i.date_time[0] > 1980 else None, opener(i))
           for i in z.infolist() if not i.is_dir()]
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
    out = [Entry(m.name, m.size, float(m.mtime) if m.mtime else None, opener(m)) for m in t.getmembers() if m.isfile()]
    return _plain(out), t.close


def _archives(full: str) -> list[str]:
    """The names of the exports' archives in a folder that was chosen for an import, by typing its path or
    on the phone. They're imported along with it (start). They used to be taken for files of an unpacked
    export and copied to Imports as they are, and the page said so many files were imported when nothing
    in them was. In somebody's own iCloud Drive, though, an archive is a file of theirs."""
    if os.path.basename(full).lower() in ICLOUD_DRIVE:
        return []
    try:
        return sorted(n for n in os.listdir(full) if re.match(EXPORT, n.lower()) and os.path.isfile(os.path.join(full, n)))
    except OSError:                     # not a folder, or one that can't be read
        return []


def _dirs(full: str) -> list[str]:
    """The names of the folders in a folder. No links, no hidden ones, and none of the NAS's own (it puts an @eaDir into every
    folder with pictures)."""
    try:
        with os.scandir(full) as those:
            return sorted(d.name for d in those if d.is_dir(follow_symlinks=False) and d.name not in scanner.SYSTEM_DIRS and not d.name.startswith("."))
    except OSError:                     # not a folder, or one that can't be read
        return []


def _takeouts(full: str) -> list[str]:
    """The Takeouts in a folder that was chosen for an import, by their paths in it. Windows unpacks an archive into a folder
    called after it, "takeout-…-001", with Takeout inside it, and some unpack theirs into a folder they made for that. Who
    chose that folder got Drive's files in "Imports/Google takeout-…-001/Takeout/Drive". So each is imported as an
    export of its own, like the archives in it (start), and as if it had been chosen itself: what goes together is
    told by their names (_export), and two people's, side by side, don't get each other's dates.

    Only one with folders in it, as Google's has one for each of its products: an album can be called Takeout too. And
    not in somebody's Drive (THEIRS)."""
    if re.fullmatch(THEIRS, os.path.basename(full), re.I):
        return []
    here = _dirs(full)
    here += [f"{d}/{n}" for d in here if re.match("takeout-", d, re.I) for n in _dirs(os.path.join(full, d))]
    return [p for p in here if re.fullmatch(TAKEOUT, posixpath.basename(p), re.I) and _dirs(os.path.join(full, p))]


def _folder(full: str) -> tuple[list[Entry], Callable[[], None]]:
    out: list[Entry] = []
    others = {*_archives(full), *_takeouts(full)}       # exports of their own, not files of this one
    # A Mac unpacks every part of a Takeout beside the last one: Takeout, "Takeout 2", "Takeout 3". The number
    # is left off: where a file goes, and which record is a photo's, is found by its path in the export.
    top = re.sub(r"^(Takeout) \d+$", r"\1", os.path.basename(full), flags=re.I)

    def inside(p: str) -> str:
        """The path of a file or a folder in the export."""
        return os.path.normpath(os.path.join(top, os.path.relpath(p, full)))

    def opener(p: str) -> Callable[[], IO[bytes]]:
        return lambda: open(p, "rb")

    def refused(ex: OSError) -> None:
        """What can't be looked at is told with the files that couldn't be imported, when its turn comes. One broken
        link used to end the whole import, and a folder that OneNAS may not open was left out without a word."""
        p = str(ex.filename)
        if p == full:
            raise ex                    # the export itself: run() says that nothing in it can be read
        lost = os.path.islink(p) and not isinstance(ex, PermissionError)

        def go() -> IO[bytes]:
            raise OSError("it's a link to something that isn't there" if lost else ex.strerror)
        out.append(Entry(inside(p), 0, None, go))

    def unfollowed(p: str) -> None:
        """A link to a folder stays unfollowed: it can lead out of the export, or round in a circle. It's told with the
        files that couldn't be imported, like a broken link. Nothing used to say that what's in that folder isn't here."""
        def go() -> IO[bytes]:
            raise OSError("it's a link to a folder, which an import doesn't follow: what's in that folder wasn't imported")
        out.append(Entry(inside(p), 0, None, go))
    for dp, dirs, names in os.walk(full, onerror=refused):
        # A drive keeps its own index and what was deleted in hidden folders. In somebody's Drive one is theirs
        # (.obsidian, .git) and comes along, as it does from the archive; what the NAS makes in every folder (@eaDir) doesn't.
        theirs = DRIVE.search(inside(dp))
        dirs[:] = [d for d in dirs if d not in scanner.SYSTEM_DIRS and (theirs or not d.startswith("."))
                   and os.path.relpath(os.path.join(dp, d), full) not in others]
        for d in dirs:
            if os.path.islink(os.path.join(dp, d)):
                unfollowed(os.path.join(dp, d))
        for n in names:
            if dp == full and n in others:
                continue
            p = os.path.join(dp, n)
            try:
                st = os.stat(p)
            except OSError as ex:
                refused(ex)
                continue
            out.append(Entry(inside(p), st.st_size, st.st_mtime, opener(p)))
    return out, lambda: None


def _open(full: str):
    if os.path.isdir(full):
        return _folder(full)
    if full.lower().endswith(".zip"):
        return _zip(full)
    return _tar(full)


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
    in their iCloud Drive, went to "Imports/Google iCloud Drive"."""
    if any(TOP.match(p.replace("\\", "/").lstrip("/")) for p in paths):
        return "google"
    joined = "\n".join(paths[:2000]).lower()
    if "icloud" in joined or "photo details.csv" in joined:
        return "icloud"
    return "other"


def _product(path: str) -> str:
    """Which of Google's products a file of its export is from: the name of the folder right under Takeout, in lower case."""
    parts = path.replace("\\", "/").lstrip("/").split("/", 2)
    return parts[1].lower() if len(parts) > 2 and parts[0].lower() == "takeout" else ""


def _named(dates: dict[str, float]) -> set[str]:
    """What the folder of Google Photos is called in this export, in lower case, going by what's in it: the folder right
    under Takeout that has albums with Google's records of their photos (google_dates). Google names it in the
    account's language, and OneNAS knew it as Google Photos and Google Fotos: from an export in Italian or Polish
    ("Google Foto", "Zdjęcia Google") the photos went to Imports as files, not to Photos/Imported by year and month.
    With it the albums that have such records, by their paths: only in those is a .json taken for one of Google's (_own).

    Never Drive: somebody may keep an album of an old export there, records and all. And Drive isn't called that
    everywhere either ("Диск", "Dysk"), so the name has to have Google in it, as Google Photos' has. Drive under such a
    name was taken for Google Photos on account of one old album: all its pictures were sorted by date, and every
    .json in it was left out as Google's own."""
    out: set[str] = set()
    for name in dates:
        parts = name.replace("\\", "/").lstrip("/").lower().split("/")
        if len(parts) == 4 and parts[0] == "takeout" and "google" in parts[1] and parts[1] != "google drive":
            out |= {parts[1], "/".join(parts[:3])}
    return out


def _own(path: str, kind: str, dates: dict[str, float] | None = None, named: Collection[str] = ()) -> bool:
    """Is this one of the files Google adds to its export for itself (OWN)? The folder of Google Photos has another
    name in some languages ("Google Foto", "Zdjęcia Google"): where OneNAS doesn't know that, it's every .json in an
    album with records in it (named). And it has none when only one year's folder in it was picked: there a photo's
    record is one google_dates found a date in."""
    if kind == "icloud":
        return False
    p = path.replace("\\", "/").lstrip("/")
    if kind == "google" and (OWN.match(p) or p.lower().endswith(".json") and posixpath.dirname(p).lower() in named):
        return True
    return bool(dates and _photo_of(path) in dates and not DRIVE.search(posixpath.dirname(p)))


def _drive(path: str) -> list[str] | None:
    """For a file in somebody's iCloud Drive: its path in there, in parts. None for any other file of Apple's export."""
    parts = path.replace("\\", "/").lstrip("/").split("/")
    i = next((k for k, x in enumerate(parts) if x.lower() in ICLOUD_DRIVE), None)
    return None if i is None else parts[i + 1:]


def target(path: str, kind: str, when: float | None, named: Collection[str] = ()) -> str | None:
    """Where a file in the export goes on the NAS, or None to leave it out (the export's own records). `named`: what
    the folder of Google Photos is called in this export, where its records tell (_named)."""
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
    if ext in MEDIA and (kind != "google" or IN_PHOTOS.search(p) or _product(p) in named):
        d = datetime.fromtimestamp(when) if when else None
        sub = f"{d:%Y}/{d:%m}" if d else "Undated"
        return f"Photos/Imported/{src}/{sub}/{name}"
    parts = p.split("/")
    if kind == "google":
        if parts[0].lower() == "takeout":
            parts = parts[1:]
        product = parts[0] if len(parts) > 1 else "Other"
        rest = parts[1:] if len(parts) > 1 else parts
        label = {"drive": "Google Drive", "mail": "Google Mail", "keep": "Google Keep", "contacts": "Google Contacts",
                 "calendar": "Google Calendar"}.get(product.lower(), f"Google {product}" if not product.lower().startswith("google") else product)
        return "/".join(["Imports", label, *rest])
    if kind == "icloud":
        return "/".join(["Imports", "iCloud", *parts[1:]]) if len(parts) > 1 else f"Imports/iCloud/{name}"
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
    if path in by_name:
        return by_name[path]
    stem, ext = posixpath.splitext(path)
    if stem in by_name:              # it came to Google without an extension, and its record has none either
        return by_name[stem]
    if ext.lower() in CLIP:          # a Live Photo has one record, the photo's
        for still in (stem + x for e in STILL for x in (e, e.upper())):
            if still in by_name:
                return by_name[still]
    # Google cuts long names to 46 characters in the .json's name: the longest record the photo's name
    # begins with (a long one: "IMG_1" isn't the record of IMG_10.jpg). Found by shortening the path, not
    # by going through the records: with every part of a big export read together there are hundreds of
    # thousands of them.
    folder = len(path) - len(posixpath.basename(path))
    for n in range(len(path) - 1, folder, -1):
        if len(path[folder:n].encode()) < 40:
            break
        if path[:n] in by_name:
            return by_name[path[:n]]
    return None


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
    taken like the one in a photo (exif_date), so what was taken together stays together. Others write the moment, in UTC."""
    try:
        r = subprocess.run(["ffprobe", "-v", "quiet", "-print_format", "json", "-show_entries", "format_tags", *formats.MEDIA_ONLY, path],
                           capture_output=True, text=True, errors="replace", timeout=60)
        tags = {k.lower(): v.split(";")[0] for k, v in json.loads(r.stdout)["format"]["tags"].items()}
        clock = tags.get("com.apple.quicktime.creationdate")
        at = datetime.fromisoformat(clock).replace(tzinfo=None) if clock else datetime.fromisoformat(tags["creation_time"])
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
NOT_IN_EXPORT = f"""(path ~ '^Imports/(Google|iCloud) Drive/' OR path !~ '{UNPACKED}')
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


def _on_nas(conn, tmp: str, h: str, unpacked: list[str], large: bool, brought: list[str]) -> bool:
    """Is a file of an export (unpacked as tmp) really on the NAS, when the list has one with its checksum (_present)?

    The list is as old as the last scan. Who took away what an import had brought, to start over, and imported again
    within the hour was told that all of it was "already on the NAS", and who deleted the export after that had lost
    it. So one of those files has to be there still, as OneNAS last saw it (on_disk) or with the same in it.

    For a file of over 64 MB (large) that's not enough. Its checksum is of its size and of three pieces of it, the start,
    the middle and the end (extract.file_hash), and two images of one memory card or disk, taken a year apart, can have
    all of those in common: the second one was "already on the NAS" too. So those are compared all the way through, with
    what was here before and with what this import has brought so far (brought), which no scan has found yet."""
    from .routes.duplicates import on_disk, undamaged
    rows = conn.execute(f"SELECT path, size, mtime FROM items WHERE hash = %s AND {NOT_IN_EXPORT}{undamaged()}", (h, unpacked)).fetchall()
    return (not large and any(on_disk(r) for r in rows)
            or any(_alike(tmp, p) for p in (*brought, *(os.path.join(config.DATA_ROOT, r["path"]) for r in rows))))


def _redate(conn, e: Entry, kind: str, when: float, named: Collection[str], tmp: str, size: int, h: str, batch: str) -> tuple[str, str] | None:
    """Puts right a photo that is here already, under the month of the download. An earlier import found no record of
    when it was taken, since the part of the export with its record couldn't be read then or wasn't picked, and the
    photo itself doesn't say. Importing that part later left it where it was, being "already on the NAS". It gets its
    date now and goes to its own month, as a move that History shows and can undo (in one row for all of an import's).

    Only the very file that import put there, still in that folder, under the name and with the date it gave it: not
    one that somebody has moved, renamed or given another date since, nor one that was put back there in History. So
    nothing outside Photos/Imported. Also one the worker hasn't read yet, which the list has without a checksum: who
    gets the part again at once and imports it had each of those a second time, in its own month. What it holds is
    looked at in any case: one that the bit-rot check found damaged isn't the one in the export any more.

    Gives where it was and where it is now: the same place for one that was taken in the month of the download, where
    only the day was wrong. None when there was nothing to put right."""
    root = config.DATA_ROOT
    was, to = _place(e.path, kind, e.when, named), _place(e.path, kind, when, named)
    if not was.startswith("Photos/Imported/"):
        return None
    folder, (stem, ext) = posixpath.dirname(was), posixpath.splitext(posixpath.basename(was))
    names = [was, *(f"{folder}/{stem} ({n}){ext}" for n in range(2, 10))]
    for r in conn.execute("SELECT id, path FROM items WHERE hash = %s AND starts_with(path, %s) OR hash IS NULL AND path = ANY(%s) ORDER BY path",
                          (h, f"{folder}/", names)).fetchall():
        old = os.path.join(root, r["path"])
        its = rf"{re.escape(folder)}/{re.escape(stem)}( \(\d+\))?{re.escape(ext)}"       # or the numbered name it got where its own was taken
        if not re.fullmatch(its, r["path"]) or not os.path.isfile(old) or os.path.islink(old):
            continue
        try:
            at = os.path.getmtime(old)
            if os.path.getsize(old) != size or e.when and abs(at - e.when) > 2 or abs(at - when) <= 2 or not _alike(old, tmp):
                continue
            new_rel = r["path"]
            if folder != posixpath.dirname(to):
                new, there = _spot(os.path.join(root, to), tmp, size, h, when, _half(to, STILL + CLIP))
                new_rel = os.path.relpath(new, root)
                # Not when a copy of it is in its own month already, or while the list still has something by the name it would get
                if there or conn.execute("SELECT 1 FROM items WHERE path = %s", (new_rel,)).fetchone():
                    return None
            os.utime(old, (when, when))
            try:
                final = organize._move(r["path"], new_rel) if new_rel != r["path"] else new_rel
            except (organize.MoveError, OSError):
                os.utime(old, (at, at))         # as it was: with its own date it would count as put right
                raise
            date = datetime.fromtimestamp(os.path.getmtime(os.path.join(root, final)), timezone.utc)
        except (organize.MoveError, OSError) as ex:
            log.info("couldn't put %s in its own month: %s", r["path"], ex)
            return None
        # With the date a scan will find. By that alone it would be a changed file, and be read (and described by the AI) all over again
        conn.execute(f"UPDATE items SET path = %s, name = %s, mtime = %s, {organize.NEW_ENDING}, seen_at = now(), updated_at = now() WHERE id = %s",
                     (final, os.path.basename(final), date, organize.ending(final), organize.ending(final), r["id"]))
        if final != r["path"]:
            conn.execute("INSERT INTO moves (item_id, from_path, to_path, batch) VALUES (%s, %s, %s, %s)", (r["id"], r["path"], final, batch))
        return r["path"], final
    return None


def _begun(sources: list[str]) -> dict[str, Any]:
    return {"state": "running", "sources": sources, "done": 0, "total": 0, "imported": 0, "duplicates": 0, "dated": 0,
            "bytes": 0, "errors": [], "failed": 0, "folders": [], "message": "Reading the exports"}


def _clear(root: str) -> None:
    """Takes away what an import that was cut off left behind: the file it was unpacking when the power went or OneNAS
    was restarted (UNFINISHED). Scans leave that name out, so it was on no list, and it stayed for good, taking up
    room, unless a later import happened to unpack into the very same folder. Only a file of that name, only in the
    folders an import fills, and only from run(): there's one import at a time (_lock), so none is being written now."""
    for top in INTO:
        for dp, dirs, names in os.walk(os.path.join(root, top)):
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
    # The unpacked exports among them, and what one of the archives was unpacked into beside it: that has its name, "iCloud
    # Photos" too. Not a folder that was picked for the archives in it, or that an import fills
    unpacked = [s for s in sources if os.path.isdir(os.path.join(root, s)) and not _archives(os.path.join(root, s))]
    unpacked += [ARCHIVE.sub("", s) for s in sources if re.match(EXPORT, posixpath.basename(s).lower())]
    unpacked = [s for s in unpacked if not FILLED.match(f"{s}/") and not any(d.startswith(f"{s}/") for d in INTO)]
    have = _present(conn, unpacked)
    sure: set[str] = set()              # what's on the NAS for certain: this import brought it, or looked
    big: dict[str, list[str]] = {}      # but a file of over 64 MB is known by three pieces of it only: where the ones it brought are, by their checksum
    folders: set[str] = set()
    left_out = stay = redated = 0
    dateless: dict[str, int] = {}       # how many photos of an export went by the archive's date, for want of any other
    batch = f"import-{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"      # for History: the photos this import puts in their own months (_redate)
    unread: dict[str, str] = {}         # the exports that can't be read, and why

    def stopped() -> bool:
        if not db.get_state(conn, "import_cancel"):
            return False
        st["state"] = "cancelled"
        st["message"] = "Stopped. What was imported stays."
        return True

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
        called: dict[str, set[str]] = {}                 # and what they show the folder of Google Photos to be called (_named)
        for key, group in parts.items():
            if len(group) < 2:
                continue                                 # only one part of it was picked: read when its turn comes
            for src in group:
                st["message"] = f"Reading the dates in {src}"
                _save(conn, st)
                if stopped():
                    return st
                try:
                    entries, close = _open(os.path.join(root, src))
                    try:
                        own[src] = _dates(entries, kind_of([e.path for e in entries]))
                    finally:
                        close()
                    called.setdefault(key, set()).update(_named(own[src]))
                    all_parts = shared.setdefault(key, {})
                    for name, at in own[src].items():
                        if all_parts.setdefault(name, at) != at:
                            all_parts[name] = 0.0        # two photos of that name: neither's date, for a photo in a third part
                except Exception as ex:          # one that can't be read: that's said when its turn comes
                    log.info("couldn't read the dates in %s: %s", src, ex)
        for src in sources:
            full = os.path.join(root, src)
            try:
                entries, close = _open(full)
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
                others = shared.get(_export(src) or "", {})
                named = _named(dates) | called.get(_export(src) or "", set()) if kind == "google" else set()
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
                        folder = os.path.join(root, plain.rsplit("/", 2)[0] if undated else posixpath.dirname(dest_rel))
                        organize.make_dirs(folder)
                        tmp = os.path.join(folder, UNFINISHED)      # one at a time, so one name does: its own with more to it can be too long
                        if os.path.lexists(tmp):
                            os.unlink(tmp)      # not written over: an import cut off at the wrong moment left it as a second name of its last file
                        with e.open() as fi, open(tmp, "wb") as fo:
                            shutil.copyfileobj(fi, fo, 1 << 20)
                        size = os.path.getsize(tmp)
                        h = extract.file_hash(tmp, size)
                        large = size > extract.FULL_HASH_LIMIT
                        elsewhere = h in sure or h in have and _on_nas(conn, tmp, h, unpacked, large, big.get(h, []))
                        # Apple's list in another part has only names, which come round again: the date in the photo goes before it
                        listed = _photo_date(others, posixpath.basename(e.path)) if kind == "icloud" and undated else None
                        if media and not when and (not elsewhere or listed or stem in live):
                            inside = None if stem in live and ext in VIDEO else _inside(tmp, ext)
                            when = inside or listed
                            if undated:
                                dest_rel = _place(e.path, kind, when or e.when, named)
                        if stem in live and _half(plain, STILL):
                            live[stem] = when or live[stem]
                        # Here already, but maybe under the month of the download, when its date has only come now. Not only
                        # for one with a record of its own: the clip of a Live Photo goes where its photo goes
                        went = _redate(conn, e, kind, when, named, tmp, size, h, batch) if when and media else None
                        dest, known = os.path.join(root, dest_rel), elsewhere or h in there or went is not None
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
                            os.unlink(tmp)
                            have.add(h)
                            stay += h in there
                            st["duplicates"] += 1
                        else:
                            into = os.path.dirname(dest)
                            organize.make_dirs(into)
                            organize.match_owner(tmp, into)
                            dest = organize.place(tmp, dest)        # never over a file that took the name a moment ago
                            have.add(h)
                            if when and media:
                                os.utime(dest, (when, when))
                                st["dated"] += 1
                            elif e.when:
                                os.utime(dest, (e.when, e.when))
                            if undated and not when and (key := _export(src)):
                                dateless[key] = dateless.get(key, 0) + 1
                            st["imported"] += 1
                            st["bytes"] += e.size
                            folders.add(dest_rel.split("/")[0] + "/" + dest_rel.split("/")[1] if "/" in dest_rel else dest_rel)
                        if not large:
                            sure.add(h)
                        elif not elsewhere:
                            big.setdefault(h, []).append(dest)
                    except Exception as ex:
                        if tmp and os.path.exists(tmp):
                            os.unlink(tmp)
                        st["failed"] += 1
                        if len(st["errors"]) < 50:
                            st["errors"].append(f"{e.path}: {ex}"[:300])
                    st["done"] += 1
            finally:
                close()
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
        if waiting := sum(dateless.get(key, 0) for key in {_export(n) or "" for n in names}):
            # "Import that one" isn't enough then: the photos it has the dates of are in the others (_redate)
            st["message"] += (f". {waiting:,} photos went to the month of the export, since nothing says when they were taken: that can be in what couldn't "
                              "be read. Once you have it again, import it together with the other parts, and they go to their own month")
        return st
    except Exception as ex:
        st["state"] = "failed"
        st["message"] = str(ex)[:300]
        return st
    finally:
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


@router.get("/api/import")
def get_import():
    with db.connect() as c:
        st = status(c)
        # An import is a thread of this process. It holds _lock from before it writes "running" until it
        # has written how it ended, so "running" with the lock free is what a restart of OneNAS in the
        # middle left behind. Nothing ever changed it: the page said Importing for ever, Stop did nothing
        # and the exports stayed hidden, so it couldn't be started again.
        if st and st.get("state") == "running" and _lock.acquire(blocking=False):
            try:
                # Read again now that none can be running: one that ended since the first look has written
                # how, and that stays.
                st = status(c)
                if st and st.get("state") == "running":
                    st["state"] = "failed"
                    st["message"] = "Stopped when OneNAS restarted. Import again to go on: what's already here is skipped."
                    db.set_state(c, "scan_requested", "1")       # how much that is wasn't written down any more
                    _save(c, st)
            finally:
                _lock.release()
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
    for p in paths:
        rel = organize.picked(str(p))
        full = os.path.join(config.DATA_ROOT, rel or "")
        if not rel or not (os.path.isdir(full) or (os.path.isfile(full) and ARCHIVE.search(rel))):
            raise HTTPException(400, f"Not an export OneNAS can read: {p}")
        for one in (*(f"{rel}/{n}" for n in _takeouts(full)), rel):
            srcs += [*(f"{one}/{n}" for n in _archives(os.path.join(config.DATA_ROOT, one))), one]
    srcs = list(dict.fromkeys(srcs))      # one named twice would only be unpacked twice
    if not srcs:
        raise HTTPException(400, "Choose an export")
    if not _lock.acquire(timeout=1):      # not at once: get_import holds it too, for a moment, to look at what a restart left
        raise HTTPException(409, "An import is already running")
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
