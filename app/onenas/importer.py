"""Import a Google Takeout or iCloud export: the .zip/.tgz files (or a folder they were unpacked
into), anywhere on the NAS.

Each file is unpacked into place: photos and videos into Photos/Imported/<Google|iCloud>/<year>/<month>
(by the date they were taken), Google Drive and iCloud Drive files into Imports/<…> as they were
organized there, everything else into Imports/Google <product> (Google Mail, Google Keep…) or
Imports/iCloud. A file already on the NAS (the same contents anywhere) is skipped, so albums that
repeat a photo, or a second export, add nothing twice. Photo dates come from the export's own
records (Google's .json beside each photo, which can be in another part of an export that came in
several; iCloud's "Photo Details.csv"), then the photo's EXIF, then the date in the archive, and
are set as the file's date, which is what OneNAS and most photo apps sort by.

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
import tarfile
import threading
import time
import zipfile
from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from typing import IO, Any

from fastapi import APIRouter, Body, HTTPException, Request

from . import accounts, activity, config, db, extract, organize

log = logging.getLogger("onenas.importer")
router = APIRouter()
_lock = threading.Lock()
MEDIA = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".gif", ".webp", ".tif", ".tiff", ".bmp", ".avif", ".jxl", ".dng", ".raw", ".cr2", ".nef", ".arw",
         ".mp4", ".mov", ".m4v", ".avi", ".3gp", ".mkv", ".webm", ".mts"}
SKIP = re.compile(r"(^|/)(archive_browser\.html|print-subscriptions\.json|shared_album_comments\.json|user-generated-memory-titles\.json|"
                  r"metadata(\(\d+\))?\.json|\.DS_Store|Thumbs\.db)$|\.json$", re.I)
ARCHIVE = re.compile(r"\.(zip|tgz|tar\.gz|tar)$", re.I)
PART = re.compile(r"^(.+)-\d{3}(\.zip|\.tgz|\.tar\.gz|\.tar)$", re.I)


class Entry:
    def __init__(self, path: str, size: int, when: float | None, opener: Callable[[], IO[bytes]]):
        self.path, self.size, self.when, self.open = path, size, when, opener


def _zip(full: str) -> tuple[list[Entry], Callable[[], None]]:
    z = zipfile.ZipFile(full)

    def opener(i: zipfile.ZipInfo) -> Callable[[], IO[bytes]]:
        return lambda: z.open(i)
    out = [Entry(i.filename, i.file_size, time.mktime(i.date_time + (0, 0, -1)) if i.date_time[0] > 1980 else None, opener(i))
           for i in z.infolist() if not i.is_dir()]
    return out, z.close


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
    return out, t.close


def _folder(full: str) -> tuple[list[Entry], Callable[[], None]]:
    out = []

    def opener(p: str) -> Callable[[], IO[bytes]]:
        return lambda: open(p, "rb")
    for dp, dirs, names in os.walk(full):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for n in names:
            p = os.path.join(dp, n)
            st = os.stat(p)
            out.append(Entry(os.path.relpath(p, os.path.dirname(full)), st.st_size, st.st_mtime, opener(p)))
    return out, lambda: None


def _open(full: str):
    if os.path.isdir(full):
        return _folder(full)
    if full.lower().endswith(".zip"):
        return _zip(full)
    return _tar(full)


# ---------------------------------------------------------------- where each file goes, and its date
def kind_of(paths: list[str]) -> str:
    joined = "\n".join(paths[:2000]).lower()
    if "takeout/" in joined or "google photos/" in joined:
        return "google"
    if "icloud" in joined or "photo details.csv" in joined:
        return "icloud"
    return "other"


def target(path: str, kind: str, when: float | None) -> str | None:
    """Where a file in the export goes on the NAS, or None to leave it out (the export's own records)."""
    p = path.replace("\\", "/").lstrip("/")
    if SKIP.search(p):
        return None
    name = posixpath.basename(p)
    ext = os.path.splitext(name)[1].lower()
    src = {"google": "Google", "icloud": "iCloud"}.get(kind, "Import")
    if ext in MEDIA and (kind != "google" or "/google photos/" in f"/{p.lower()}" or "/google fotos/" in f"/{p.lower()}"):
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
        low = [x.lower() for x in parts]
        i = next((k for k, x in enumerate(low) if x in ("icloud drive", "iclouddrive")), None)
        if i is not None:
            return "/".join(["Imports", "iCloud Drive", *parts[i + 1:]])
        return "/".join(["Imports", "iCloud", *parts[1:]]) if len(parts) > 1 else f"Imports/iCloud/{name}"
    return "/".join(["Imports", *parts])


def _stays(path: str, dest_rel: str) -> bool:
    """Does this file of an export stay inside the folders an import fills? Where a file goes is made
    from its own name in the export, and a name with ".." in it led out of them: into another
    account's folder, or out of the NAS altogether, anywhere OneNAS can write. No real export has
    such a name; an archive made to do harm has. So the name is checked, and then the place itself."""
    if ".." in path.replace("\\", "/").split("/"):
        return False
    return ".." not in dest_rel.split("/") and dest_rel.startswith(("Imports/", "Photos/Imported/"))


def _place(path: str, kind: str, when: float | None) -> str:
    """Where a file of an export goes (target()), refused when that isn't inside the import's folders."""
    dest_rel = target(path, kind, when) or ""
    if not _stays(path, dest_rel):
        raise ValueError("its name leads out of the folders an import fills")
    return dest_rel


def google_dates(entries: list[Entry]) -> dict[str, float]:
    """photo path → when it was taken, from the .json Google writes beside each photo."""
    out = {}
    for e in entries:
        if not e.path.lower().endswith(".json") or e.size > 200_000:
            continue
        try:
            with e.open() as f:
                d = json.load(f)
        except Exception:
            continue
        ts = ((d.get("photoTakenTime") or {}).get("timestamp")) if isinstance(d, dict) else None
        if not ts:
            continue
        base = re.sub(r"(\.supplemental-metadata|\.supplemental-meta\w*|\.suppl\w*)?(\(\d+\))?\.json$", "", e.path, flags=re.I)
        out[base] = float(ts)
        num = re.search(r"\((\d+)\)\.json$", e.path)
        if num:        # "IMG_1.jpg(1).json" belongs to "IMG_1(1).jpg"
            stem, ext = os.path.splitext(base)
            out[f"{stem}({num.group(1)}){ext}"] = float(ts)
    return out


def _photo_date(by_name: dict[str, float], e: Entry) -> float | None:
    if e.path in by_name:
        return by_name[e.path]
    # Google cuts long names to 46 characters in the .json's name: the longest record the photo's path
    # begins with. Found by shortening the path, not by going through the records: with every part of a
    # big export read together there are hundreds of thousands of them.
    for n in range(len(e.path) - 1, 39, -1):
        if e.path[:n] in by_name:
            return by_name[e.path[:n]]
    return None


def _export(src: str) -> str | None:
    """Which export an archive is a part of. A big Takeout comes as takeout-…-001.zip, -002.zip and so
    on: its path without the part's number. None for one that isn't a part."""
    m = PART.match(src)
    return f"{m[1]}{m[2].lower()}" if m else None


ICLOUD_FORMATS = ("%A %B %d,%Y %I:%M %p %Z", "%A %B %d,%Y %I:%M %p", "%B %d,%Y %I:%M %p %Z", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%SZ")


def icloud_dates(entries: list[Entry]) -> dict[str, float]:
    """photo name → when it was taken, from iCloud's "Photo Details.csv" files."""
    out = {}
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
                            out[name] = datetime.strptime(when, fmt).replace(tzinfo=timezone.utc).timestamp()
                            break
                        except ValueError:
                            continue
        except Exception:
            continue
    return out


def exif_date(path: str) -> float | None:
    try:
        from PIL import Image
        with Image.open(path) as im:
            ex = im.getexif()
            raw = ex.get_ifd(0x8769).get(36867) or ex.get(306)
        return datetime.strptime(str(raw), "%Y:%m:%d %H:%M:%S").timestamp() if raw else None
    except Exception:
        return None


# ---------------------------------------------------------------- the job
def status(conn) -> dict[str, Any] | None:
    try:
        return json.loads(db.get_state(conn, "import_status") or "null")
    except ValueError:
        return None


def _save(conn, st: dict[str, Any]) -> None:
    st["at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    db.set_state(conn, "import_status", json.dumps(st))


def _here(full: str, size: int, h: str) -> bool:
    """Is this very file at its place already, under its name or a numbered copy of it ("name (2).jpg",
    as organize._unique names them)? The list of what's on the NAS only has the files the worker has
    read, and after a big import that takes it hours. An import started again before then (after Stop,
    a full disk, or a restart of OneNAS in the middle) brought each of those files a second time."""
    base, ext = os.path.splitext(full)
    p, n = full, 1
    while os.path.exists(p):
        if os.path.isfile(p) and os.path.getsize(p) == size and extract.file_hash(p, size) == h:
            return True
        n += 1
        p = f"{base} ({n}){ext}"
    return False


def run(conn, sources: list[str]) -> dict[str, Any]:
    """Import each export (paths relative to the NAS). Returns the final status."""
    root = config.DATA_ROOT
    st: dict[str, Any] = {"state": "running", "sources": sources, "done": 0, "total": 0, "imported": 0, "duplicates": 0, "dated": 0,
                          "bytes": 0, "errors": [], "folders": [], "message": "Reading the exports"}
    _save(conn, st)
    have = {r["hash"] for r in conn.execute("SELECT hash FROM items WHERE hash IS NOT NULL")}
    folders: set[str] = set()
    db.set_state(conn, "import_cancel", None)

    def stopped() -> bool:
        if not db.get_state(conn, "import_cancel"):
            return False
        st["state"] = "cancelled"
        st["message"] = "Stopped. What was imported stays."
        return True

    try:
        # A big Google export comes in parts, and the record of a photo's date is often in another part
        # than the photo. So the records of every part of such an export are read before any of it is
        # unpacked. (Of that export only: two people's exports, picked together, hold the same paths.)
        parts: dict[str, list[str]] = {}
        for src in sources:
            if key := _export(src):
                parts.setdefault(key, []).append(src)
        own: dict[str, dict[str, float]] = {}            # each part's records
        shared: dict[str, dict[str, float]] = {}         # and those of all the parts of its export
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
                        own[src] = google_dates(entries) if kind_of([e.path for e in entries]) == "google" else {}
                    finally:
                        close()
                    shared.setdefault(key, {}).update(own[src])
                except Exception as ex:          # one that can't be read fails the import when its turn comes, as before
                    log.info("couldn't read the dates in %s: %s", src, ex)
        for src in sources:
            full = os.path.join(root, src)
            entries, close = _open(full)
            try:
                kind = kind_of([e.path for e in entries])
                dates = own.get(src)
                if dates is None:
                    dates = google_dates(entries) if kind == "google" else {}
                others = shared.get(_export(src) or "", {})
                icloud = icloud_dates(entries) if kind == "icloud" else {}
                todo = [(e, t) for e in entries if (t := target(e.path, kind, None))]
                need = sum(e.size for e, _ in todo)
                free = shutil.disk_usage(root).free
                if need + (1 << 30) > free:
                    raise RuntimeError(f"{src} needs {need / 1e9:.1f} GB unpacked and the NAS has {free / 1e9:.1f} GB free")
                st["total"] += len(todo)
                st["message"] = f"Importing {src}"
                for n, (e, plain) in enumerate(todo):
                    if n % 50 == 0:
                        _save(conn, st)
                        if stopped():
                            return st
                    when = _photo_date(dates, e) or _photo_date(others, e) or icloud.get(posixpath.basename(e.path))
                    media = os.path.splitext(plain)[1].lower() in MEDIA
                    tmp = ""
                    try:
                        dest_rel = _place(e.path, kind, when or e.when)
                        # Unpacked in the folder it's bound for, under a name that scans leave out. Except a photo
                        # with no record of its date: the date inside it says which year and month it belongs
                        # in, so it's unpacked beside the year folders and read before one is chosen. (The folder
                        # used to be chosen first, from the archive's date, and the photo read only afterwards.)
                        undated = media and not when and plain.startswith("Photos/Imported/")
                        folder = os.path.join(root, plain.rsplit("/", 2)[0] if undated else posixpath.dirname(dest_rel))
                        os.makedirs(folder, exist_ok=True)
                        tmp = os.path.join(folder, ".onenas-import-" + posixpath.basename(dest_rel))
                        with e.open() as fi, open(tmp, "wb") as fo:
                            shutil.copyfileobj(fi, fo, 1 << 20)
                        size = os.path.getsize(tmp)
                        h = extract.file_hash(tmp, size)
                        if media and not when and h not in have:
                            when = exif_date(tmp)
                            if undated:
                                dest_rel = _place(e.path, kind, when or e.when)
                        if h in have or _here(os.path.join(root, dest_rel), size, h):
                            os.unlink(tmp)
                            have.add(h)
                            st["duplicates"] += 1
                        else:
                            dest = organize._unique(os.path.join(root, dest_rel))
                            os.makedirs(os.path.dirname(dest), exist_ok=True)
                            os.replace(tmp, dest)
                            have.add(h)
                            if when and media:
                                os.utime(dest, (when, when))
                                st["dated"] += 1
                            elif e.when:
                                os.utime(dest, (e.when, e.when))
                            st["imported"] += 1
                            st["bytes"] += e.size
                            folders.add(dest_rel.split("/")[0] + "/" + dest_rel.split("/")[1] if "/" in dest_rel else dest_rel)
                    except Exception as ex:
                        if tmp and os.path.exists(tmp):
                            os.unlink(tmp)
                        if len(st["errors"]) < 50:
                            st["errors"].append(f"{e.path}: {ex}"[:300])
                    st["done"] += 1
            finally:
                close()
        st["state"] = "done"
        st["folders"] = sorted(folders)
        st["message"] = f"Imported {st['imported']:,} files; {st['duplicates']:,} were already on the NAS"
        db.set_state(conn, "scan_requested", "1")
        return st
    except Exception as ex:
        st["state"] = "failed"
        st["message"] = str(ex)[:300]
        return st
    finally:
        st["folders"] = sorted(folders)
        _save(conn, st)


# ---------------------------------------------------------------- API
def candidates(conn) -> list[dict[str, Any]]:
    """Exports OneNAS can see: archives named like Takeout's or iCloud's, and folders called Takeout."""
    sc, sp = accounts.scope_sql()
    rows = conn.execute(f"""SELECT path, size FROM items WHERE (lower(name) ~ '^(takeout|icloud)[^/]*\\.(zip|tgz|tar\\.gz|tar)$')
                            AND path NOT LIKE '\\_to\\_delete/%%'{sc} ORDER BY path""", sp).fetchall()
    out = [{"path": r["path"], "size": r["size"], "folder": False} for r in rows]
    dirs = conn.execute(f"""SELECT DISTINCT substring(path from '^(.*?/Takeout)/') AS p FROM items WHERE path ~ '/Takeout/'{sc} LIMIT 20""", sp).fetchall()
    for d in dirs:
        if d["p"] and not d["p"].startswith(("Imports/", "_to_delete/")):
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
        rel = organize.safe_rel(str(p))
        full = os.path.join(config.DATA_ROOT, rel or "")
        if not rel or not (os.path.isdir(full) or (os.path.isfile(full) and ARCHIVE.search(rel))):
            raise HTTPException(400, f"Not an export OneNAS can read: {p}")
        srcs.append(rel)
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
    threading.Thread(target=go, daemon=True).start()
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
