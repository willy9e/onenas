"""Walks the NAS and keeps the items table in step with what's on disk."""
import fnmatch
import hashlib
import json
import logging
import os
import re
import stat
import time
from datetime import datetime, timezone

from . import appfiles, config, tasks

log = logging.getLogger("onenas.scanner")


ALWAYS_SKIP = {"_to_delete", "_originals"}

# Where a NAS keeps its own things inside a volume (Docker's storage, installed apps, snapshots, recycle
# bins, thumbnail caches): never your files, and Docker's holds whole system images, a million files of them.
# Left out wherever they are, whatever the "leave out" settings say.
SYSTEM_DIRS = {"@docker", "@appstore", "@appdata", "@apphome", "@appconf", "@apptemp", "@appshare", "@database", "@tmp", "@eaDir", "@sharesnap", "@S2S",
               "@synologydrive", "@SynoDrive", "@img_bkp_cache", "@Recycle", "#recycle", "#snapshot", ".snapshots", ".@__thumb", ".qpkg", ".@qsys",
               "lost+found", "$RECYCLE.BIN", "System Volume Information", ".zfs", "overlay2", ".fscrypt"}
AT_KEPT = {"@home", "@homes"}             # at the top of a volume every other "@…" folder is the system's too
# Not files at all: the kernel's and containers' own views, which can show up inside a volume through Docker's storage
PSEUDO_FS = {"proc", "sysfs", "devtmpfs", "devpts", "tmpfs", "ramfs", "cgroup", "cgroup2", "overlay", "squashfs", "mqueue", "debugfs", "tracefs", "securityfs",
             "pstore", "bpf", "fusectl", "configfs", "hugetlbfs", "autofs", "binfmt_misc", "nsfs", "efivarfs", "rpc_pipefs", "selinuxfs"}
_pseudo: tuple[float, frozenset[str]] = (0.0, frozenset())


def excluded(name):
    return name in ALWAYS_SKIP or name in SYSTEM_DIRS or name.startswith(".onenas-") or any(fnmatch.fnmatch(name, p) for p in config.EXCLUDE)


def system_top(name: str) -> bool:
    """A folder at the top of a volume that's the NAS's own."""
    return name.startswith("@") and name not in AT_KEPT


def system_here(parent: str, name: str, volumes) -> bool:
    """Is the folder `name` inside `parent` (relative to the files; "" is the top) the NAS's own? For the
    places that list folders from disk (Browse, the folders offered for filing), so they agree with scans."""
    return name in SYSTEM_DIRS or (system_top(name) and (parent in ("", ".") or parent in volumes))


def pseudo_mounts() -> frozenset[str]:
    """Places under the files that aren't a disk's files (this container's /proc/self/mountinfo)."""
    global _pseudo
    if time.time() - _pseudo[0] < 60:
        return _pseudo[1]
    out, base = set(), config.DATA_ROOT.rstrip("/") + "/"
    try:
        with open("/proc/self/mountinfo") as f:
            for ln in f:
                left, _, right = ln.partition(" - ")
                mp = left.split(" ")[4].replace("\\040", " ") if len(left.split(" ")) > 4 else ""
                if mp.startswith(base) and right.split(" ")[0] in PSEUDO_FS:
                    out.add(mp)
    except OSError:
        pass
    _pseudo = (time.time(), frozenset(out))
    return _pseudo[1]


def walk(root, skip_paths=(), volumes=(), twice=None, sorter: appfiles.Sorter | None = None):
    """Files under root. skip_paths: folders (relative to DATA_ROOT) to leave out entirely, like
    locked folders. volumes: the names of the volumes added beside the main folder. twice: a set that
    is given the places where the main folder itself turns up again inside one of those volumes (on a
    UGREEN /home is a part of /volume2, on a Synology /volume1/homes): it's the same folder by another
    road, so it isn't walked, or everything in it would be indexed twice. sorter: takes out programs' own
    folders and files (appfiles.py)."""
    base = config.DATA_ROOT
    pseudo = pseudo_mounts()
    try:
        me = os.stat(base)
        main = (me.st_dev, me.st_ino)
    except OSError:
        main = None
    for dirpath, dirnames, filenames in os.walk(root):
        tasks.beat()                        # a long first scan is still work getting done
        there = set(dirnames)
        if main and volumes and dirpath != base and os.path.relpath(dirpath, base).split(os.sep)[0] in volumes:
            for d in list(dirnames):
                try:
                    st = os.stat(os.path.join(dirpath, d))
                except OSError:
                    continue
                if (st.st_dev, st.st_ino) == main:
                    dirnames.remove(d)
                    if twice is not None:
                        twice.add(os.path.relpath(os.path.join(dirpath, d), base).replace(os.sep, "/"))
        dirnames[:] = [d for d in dirnames if not excluded(d) and not config.library_dir(d)]
        if dirpath == base or (os.path.dirname(dirpath) == base and os.path.basename(dirpath) in volumes):
            dirnames[:] = [d for d in dirnames if not system_top(d)]
        if pseudo:
            dirnames[:] = [d for d in dirnames if os.path.join(dirpath, d) not in pseudo]
        if skip_paths:
            rel = os.path.relpath(dirpath, base)
            dirnames[:] = [d for d in dirnames if os.path.normpath(os.path.join(rel, d)).replace(os.sep, "/") not in skip_paths]
        if sorter:
            rel = os.path.relpath(dirpath, base).replace(os.sep, "/")
            dirnames[:], filenames = sorter.sort("" if rel == "." else rel, dirnames, filenames, there)
        for f in filenames:
            if excluded(f):
                continue
            full = os.path.join(dirpath, f)
            try:
                st = os.stat(full, follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode):
                yield full, st


# One file, added or looked at again outside a scan
UPSERT = """
INSERT INTO items (path, name, ext, size, mtime, seen_at)
VALUES (%s, %s, %s, %s, %s, %s)
ON CONFLICT (path) DO UPDATE SET
    seen_at = EXCLUDED.seen_at,
    status = CASE WHEN items.size IS DISTINCT FROM EXCLUDED.size
                    OR items.mtime IS DISTINCT FROM EXCLUDED.mtime
                  THEN 'new' ELSE items.status END,
    hash   = CASE WHEN items.size IS DISTINCT FROM EXCLUDED.size
                    OR items.mtime IS DISTINCT FROM EXCLUDED.mtime
                  THEN NULL ELSE items.hash END,
    changed_at = CASE WHEN items.size IS DISTINCT FROM EXCLUDED.size
                        OR items.mtime IS DISTINCT FROM EXCLUDED.mtime
                      THEN now() ELSE items.changed_at END,
    size = EXCLUDED.size,
    mtime = EXCLUDED.mtime,
    updated_at = now()
"""

# A scan only writes what's new or changed. It used to touch every row on every pass (to mark it seen),
# which on a library of 200,000 files meant rewriting all of them, and about 800 MB of the database's log,
# each time, to say nothing had happened. What it saw is kept in a scratch table for the length of the
# scan instead, and what's missing from that is what's gone.
CHANGED = """
UPDATE items i SET seen_at = %s, status = 'new', hash = NULL, changed_at = now(), size = s.size, mtime = s.mtime, updated_at = now()
FROM unnest(%s::text[], %s::bigint[], %s::timestamptz[]) AS s(path, size, mtime)
WHERE i.path = s.path AND (i.size IS DISTINCT FROM s.size OR i.mtime IS DISTINCT FROM s.mtime)
"""
ADDED = """
INSERT INTO items (path, name, ext, size, mtime, seen_at)
SELECT s.path, s.name, s.ext, s.size, s.mtime, %s
FROM unnest(%s::text[], %s::text[], %s::text[], %s::bigint[], %s::timestamptz[]) AS s(path, name, ext, size, mtime)
WHERE NOT EXISTS (SELECT 1 FROM items i WHERE i.path = s.path)
ON CONFLICT (path) DO NOTHING
"""


def _write(cur, start, batch) -> None:
    paths = [b[0] for b in batch]
    sizes, mtimes = [b[3] for b in batch], [b[4] for b in batch]
    cur.execute(CHANGED, (start, paths, sizes, mtimes))
    cur.execute(ADDED, (start, paths, [b[1] for b in batch], [b[2] for b in batch], sizes, mtimes))
    cur.execute("INSERT INTO scan_seen SELECT unnest(%s::text[])", (paths,))



NEW_IMAGES_017 = (".avif", ".avifs", ".jxl", ".jfif", ".jpe", ".apng", ".hif", ".heics", ".dib", ".ico", ".tga", ".qoi", ".jp2", ".j2k")


def reread_new_images(conn):
    """Once (0.17): pictures in formats OneNAS used to file as "other" (AVIF, JPEG XL...) are read
    again as photos, so they get their date, place, thumbnail and a proper description."""
    from . import db
    if db.get_state(conn, "reread_images_017"):
        return 0
    n = conn.execute("UPDATE items SET status = 'new', summary = NULL, tags = '{}', category = NULL WHERE lower(ext) = ANY(%s) AND NOT locked",
                     (list(NEW_IMAGES_017),)).rowcount
    db.set_state(conn, "reread_images_017", "1")
    if n:
        log.info("reading %d pictures again in formats newly treated as images", n)
    return n


def forget_excluded(conn):
    """Drop what's indexed inside folders now left out (Settings → Drives & folders). Not counted as
    deletions in What changed: the files are still there."""
    from . import db
    n = 0
    for p in config.EXCLUDE_FOLDERS:
        n += db.delete_many(conn, "items", "path = %s OR path LIKE %s", (p, p.replace("%", r"\%").replace("_", r"\_") + "/%"))
    if n:
        log.info("left out %d files in excluded folders", n)
    return n


def forget_system(conn) -> int:
    """Once per list of system folders: drop what was indexed inside them before they were left out (a volume
    added in 0.23.1 brought Docker's storage with it). Not deletions: nothing is recorded in What changed,
    and what was recorded for them is taken back, so they don't count toward the mass-change alarm."""
    from . import db, storage
    vols = sorted(d["name"] for d in storage.configured(conn))
    sig = hashlib.sha256(json.dumps([sorted(SYSTEM_DIRS), sorted(AT_KEPT), vols]).encode()).hexdigest()[:16]
    if db.get_state(conn, "system_dirs") == sig:
        return 0
    esc = re.escape
    named = "(^|/)(" + "|".join(esc(x) for x in sorted(SYSTEM_DIRS)) + ")(/|$)"
    tops = "^(" + "|".join(["@[^/]*"] + [esc(v) + "/@[^/]*" for v in vols]) + ")(/|$)"
    kept = "^(" + "|".join(["@homes?"] + [esc(v) + "/@homes?" for v in vols]) + ")(/|$)"
    where = "(path ~ %s OR (path ~ %s AND path !~ %s))"
    n = db.delete_many(conn, "items", where, (named, tops, kept))
    db.delete_many(conn, "file_events", where, (named, tops, kept))
    db.set_state(conn, "system_dirs", sig)
    if n:
        log.info("forgot %d files inside the NAS's own system folders (Docker's storage, app data, snapshots)", n)
    return n


def forget_libraries(conn):
    """Drop what an older version indexed inside app libraries, with the filing suggestions for those
    files (pending and rejected; approved ones were moved out, so they stay). Runs at every start."""
    from . import db
    n = db.delete_many(conn, "items", "path ~* %s", (config.library_sql_regex(),))
    if n:
        log.info("forgot %d files inside app libraries (Lightroom catalogs, Photos libraries, ...)", n)
    return n


def index_one(conn, rel: str) -> int | None:
    """Add (or refresh) one file in the index right away, without waiting for the next scan;
    the worker reads and files it as usual. Its id, or None if it isn't there."""
    full = os.path.join(config.DATA_ROOT, rel)
    try:
        st = os.stat(full)
    except OSError:
        return None
    name = os.path.basename(rel)
    ext = os.path.splitext(name)[1].lower() or None
    conn.execute(UPSERT, (rel, name, ext, st.st_size, datetime.fromtimestamp(st.st_mtime, timezone.utc), datetime.now(timezone.utc)))
    row = conn.execute("SELECT id FROM items WHERE path = %s", (rel,)).fetchone()
    return row["id"] if row else None


def _keep_yours(cur, unseen: str, skip, volumes) -> None:
    """Files the sorter took for a program's stay when you've done something with them: edited their
    details, or put them in an album or playlist."""
    cur.execute(f"""SELECT i.path FROM items i WHERE (i.locked OR EXISTS (SELECT 1 FROM album_items a WHERE a.item_id = i.id)
                      OR EXISTS (SELECT 1 FROM playlist_items p WHERE p.item_id = i.id)) AND {unseen}""")
    keep = []
    for r in cur.fetchall():
        p = r["path"] if isinstance(r, dict) else r[0]
        parts = p.split("/")
        if any(excluded(x) for x in parts) or config.in_library(p) or any(p.startswith(s + "/") for s in skip) \
                or any(system_here("/".join(parts[:i]), parts[i], volumes) for i in range(len(parts) - 1)):
            continue                    # left out for another reason
        if os.path.lexists(os.path.join(config.DATA_ROOT, p)):
            keep.append(p)
    if keep:
        cur.execute("INSERT INTO scan_seen SELECT unnest(%s::text[])", (keep,))


def _still_there(rows, root) -> tuple[list, list[str]]:
    """Of the files that left the index: (the ones gone from the disk, the paths only left out now)."""
    gone, left = [], []
    for r in rows:
        p = r["path"] if isinstance(r, dict) else r[0]
        if os.path.lexists(os.path.join(root, p)):
            left.append(p)
        else:
            gone.append(r)
    return gone, left


def scan(conn, sub=None):
    """Pass over DATA_ROOT, or just the folder `sub` inside it. Returns number of files seen."""
    start = datetime.now(timezone.utc)
    root = config.DATA_ROOT
    top = os.path.join(root, sub) if sub else root
    batch, count = [], 0
    from . import changes, db, locked, storage
    away = storage.offline(conn)
    left_out = set(config.EXCLUDE_FOLDERS)
    forget_excluded(conn)
    forget_system(conn)
    skip = set(locked.folders(conn)) | left_out | set(away)
    if sub and (locked.is_locked(conn, sub, skip) or any(sub == p or sub.startswith(p + "/") for p in left_out | set(away))):
        return 0
    volumes = {d["name"] for d in storage.configured(conn)}
    sorter = appfiles.Sorter(volumes) if config.APP_FILES else None
    if sub and sorter and not sorter.start(sub):
        return 0
    with conn.cursor() as cur:
        cur.execute("CREATE TEMP TABLE IF NOT EXISTS scan_seen (path text)")
        cur.execute("TRUNCATE scan_seen")
        twice: set[str] = set()
        try:           # where the NAS's own list of mounts says the main folder is, besides what the walk meets
            twice |= {f"{v['name']}/{v['main_inside']}" for v in storage.overview(conn)["volumes"] if v.get("main_inside") and v.get("indexed") == "added"}
        except Exception as e:
            log.info("couldn't ask where the main folder is among the volumes: %s", e)
        skip |= twice
        for full, st in walk(top, skip, volumes, twice, sorter):
            rel = os.path.relpath(full, root)
            name = os.path.basename(rel)
            ext = os.path.splitext(name)[1].lower() or None
            mtime = datetime.fromtimestamp(st.st_mtime, timezone.utc)
            batch.append((rel, name, ext, st.st_size, mtime))
            count += 1
            if len(batch) >= 2000:
                _write(cur, start, batch)
                batch.clear()
        if batch:
            _write(cur, start, batch)
        cur.execute("ANALYZE scan_seen")
        forget_twice(conn, twice, bool(sub))
        # Anything not seen this pass is gone from disk
        unseen = ("NOT EXISTS (SELECT 1 FROM scan_seen s WHERE s.path = i.path) "
                  # nor what's just being moved: its row, with its tags, follows it (organize.py)
                  "AND NOT EXISTS (SELECT 1 FROM moving m WHERE i.path = m.from_path OR starts_with(i.path, m.from_path || '/'))")
        if sorter:
            _keep_yours(cur, unseen, skip, volumes)
        if sub:
            cur.execute(f"DELETE FROM items i WHERE {unseen} AND (i.path = %s OR i.path LIKE %s) RETURNING i.path, i.size",
                        (sub, sub.replace("%", r"\%").replace("_", r"\_") + "/%"))
        else:
            # a volume that isn't there right now keeps its files in the index until it's back
            keep = " ".join("AND i.path NOT LIKE %s" for _ in away)
            likes = [a.replace("%", r"\%").replace("_", r"\_") + "/%" for a in away]
            cur.execute(f"DELETE FROM items i WHERE {unseen} {keep} RETURNING i.path, i.size", likes)
        gone, left = _still_there(cur.fetchall(), root)
        if left:                # not deletions, so not in What changed, and no part of the mass-change alarm
            cur.execute("DELETE FROM file_events WHERE path = ANY(%s)", (left,))
            log.info("left %d files out of the index that are still on the disk (programs' files, or left out in Settings)", len(left))
        removed = len(gone)
        cur.execute("TRUNCATE scan_seen")
        changes.record_scan(conn, start, gone)
    took = time.time() - start.timestamp()
    log.info("scan done: %d files, %d removed, %.0f s", count, removed, took)
    if not sub:
        note_scan(conn, count, removed, took)
        db.set_state(conn, "app_files", json.dumps(sorter.report()) if sorter else None)
    return count


def main_twice(conn) -> set[str]:
    """Where the last full scan met the main folder again inside a volume ("Volume2/@home/me")."""
    from . import db
    try:
        return set(json.loads(db.get_state(conn, "main_twice") or "[]"))
    except ValueError:
        return set()


def forget_twice(conn, twice: set[str], part: bool = False) -> None:
    """What was indexed there before OneNAS noticed is forgotten, not recorded as deleted: the files are
    all still in the main folder, and thousands of "deletions" would set off the mass-change alarm."""
    from . import db
    n = 0
    for p in sorted(twice):
        args = (p, p.replace("%", r"\%").replace("_", r"\_") + "/%")
        n += db.delete_many(conn, "items", "path = %s OR path LIKE %s", args)
        db.delete_many(conn, "file_events", "path = %s OR path LIKE %s", args)
    if n:
        log.info("forgot %d files that were indexed twice: %s is the main folder itself, inside a volume", n, ", ".join(sorted(twice)))
    known = main_twice(conn)
    if (twice - known) if part else (twice != known):
        db.set_state(conn, "main_twice", json.dumps(sorted(twice | known if part else twice)))


def note_scan(conn, files: int, removed: int, seconds: float) -> None:
    """The last few full scans, for Download diagnostics: how many files and how long each took."""
    from . import db
    try:
        last = json.loads(db.get_state(conn, "scan_stats") or "[]")
    except ValueError:
        last = []
    new = conn.execute("SELECT count(*) AS n FROM items WHERE status = 'new'").fetchone()
    last.append({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "files": files, "removed": removed,
                 "seconds": round(seconds, 1), "to_read": new["n"] if isinstance(new, dict) else new[0]})
    db.set_state(conn, "scan_stats", json.dumps(last[-8:]))


def list_folders(root=None, depth=2, limit=300, volumes=()):
    """Existing folders (relative paths) up to `depth` levels, for the LLM to choose from."""
    root = root or config.DATA_ROOT
    out = []
    for dirpath, dirnames, _ in os.walk(root):
        rel = os.path.relpath(dirpath, root)
        dirnames[:] = sorted(d for d in dirnames if not excluded(d) and not d.startswith(".") and not config.library_dir(d) and not system_here(rel, d, volumes))
        level = 0 if rel == "." else rel.count(os.sep) + 1
        if level >= depth:
            dirnames[:] = []
        if rel != ".":
            out.append(rel)
        if len(out) >= limit:
            break
    return out
