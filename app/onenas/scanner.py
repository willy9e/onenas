"""Walks the NAS and keeps the items table in step with what's on disk."""
import fnmatch
import logging
import os
import stat
from datetime import datetime, timezone

from . import config, tasks

log = logging.getLogger("onenas.scanner")


ALWAYS_SKIP = {"_to_delete", "_originals"}


def excluded(name):
    return name in ALWAYS_SKIP or name.startswith(".onenas-") or any(fnmatch.fnmatch(name, p) for p in config.EXCLUDE)


def walk(root, skip_paths=()):
    """Files under root. skip_paths: folders (relative to DATA_ROOT) to leave out entirely, like
    locked folders."""
    base = config.DATA_ROOT
    for dirpath, dirnames, filenames in os.walk(root):
        tasks.beat()                        # a long first scan is still work getting done
        dirnames[:] = [d for d in dirnames if not excluded(d) and not config.library_dir(d)]
        if skip_paths:
            rel = os.path.relpath(dirpath, base)
            dirnames[:] = [d for d in dirnames if os.path.normpath(os.path.join(rel, d)).replace(os.sep, "/") not in skip_paths]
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
    n = 0
    for p in config.EXCLUDE_FOLDERS:
        n += conn.execute("DELETE FROM items WHERE path = %s OR path LIKE %s",
                          (p, p.replace("%", r"\%").replace("_", r"\_") + "/%")).rowcount
    if n:
        log.info("left out %d files in excluded folders", n)
    return n


def forget_libraries(conn):
    """Drop what an older version indexed inside app libraries, with the filing suggestions for those
    files (pending and rejected; approved ones were moved out, so they stay). Runs at every start."""
    n = conn.execute("DELETE FROM items WHERE path ~* %s", (config.library_sql_regex(),)).rowcount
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


def scan(conn, sub=None):
    """Pass over DATA_ROOT, or just the folder `sub` inside it. Returns number of files seen."""
    start = datetime.now(timezone.utc)
    root = config.DATA_ROOT
    top = os.path.join(root, sub) if sub else root
    batch, count = [], 0
    from . import changes, locked, storage
    away = storage.offline(conn)
    left_out = set(config.EXCLUDE_FOLDERS)
    forget_excluded(conn)
    skip = set(locked.folders(conn)) | left_out | set(away)
    if sub and (locked.is_locked(conn, sub, skip) or any(sub == p or sub.startswith(p + "/") for p in left_out | set(away))):
        return 0
    with conn.cursor() as cur:
        for full, st in walk(top, skip):
            rel = os.path.relpath(full, root)
            name = os.path.basename(rel)
            ext = os.path.splitext(name)[1].lower() or None
            mtime = datetime.fromtimestamp(st.st_mtime, timezone.utc)
            batch.append((rel, name, ext, st.st_size, mtime, start))
            count += 1
            if len(batch) >= 500:
                cur.executemany(UPSERT, batch)
                batch.clear()
        if batch:
            cur.executemany(UPSERT, batch)
        # Anything not seen this pass is gone from disk
        if sub:
            cur.execute("DELETE FROM items WHERE seen_at < %s AND (path = %s OR path LIKE %s) RETURNING path, size",
                        (start, sub, sub.replace("%", r"\%").replace("_", r"\_") + "/%"))
        else:
            # a volume that isn't there right now keeps its files in the index until it's back
            keep = " ".join("AND path NOT LIKE %s" for _ in away)
            likes = [a.replace("%", r"\%").replace("_", r"\_") + "/%" for a in away]
            cur.execute(f"DELETE FROM items WHERE seen_at < %s {keep} RETURNING path, size", (start, *likes))
        gone = cur.fetchall()
        removed = len(gone)
        changes.record_scan(conn, start, gone)
    log.info("scan done: %d files, %d removed", count, removed)
    return count


def list_folders(root=None, depth=2, limit=300):
    """Existing folders (relative paths) up to `depth` levels, for the LLM to choose from."""
    root = root or config.DATA_ROOT
    out = []
    for dirpath, dirnames, _ in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not excluded(d) and not d.startswith(".") and not config.library_dir(d))
        rel = os.path.relpath(dirpath, root)
        level = 0 if rel == "." else rel.count(os.sep) + 1
        if level >= depth:
            dirnames[:] = []
        if rel != ".":
            out.append(rel)
        if len(out) >= limit:
            break
    return out
