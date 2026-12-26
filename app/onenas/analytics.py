"""Storage analytics: what's using the NAS, backups (Time Machine & co.), and clean-up ideas.

Two sources:
  - the index (fast SQL over files OneNAS knows: by type, folder, age, camera, duplicates…)
  - a read-only walk of the whole volume, once a day in the worker, that measures everything
    else too (Immich's library, Docker apps, backups, recycle bins) and finds backup sets.
    Sizes use real disk blocks, so sparse Time Machine bundles aren't over-counted. Nothing is
    read except file sizes and dates; the volume is mounted read-only.
"""
import heapq
import json
import logging
import os
import plistlib
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any

from . import accounts, config, db, memo

log = logging.getLogger("onenas.analytics")

VOLUME = os.environ.get("VOLUME_MOUNT", "/volume")          # the whole volume, read-only
VOLUME_HOST = os.environ.get("VOLUME_ROOT", "/volume1")      # the same path on the NAS itself
SKIP = {"proc", "sys", "dev"}                                # never walk these
SNAPSHOT_DIRS = {".snapshots", "@snapshots", "#snapshot", "@sharesnap", ".snapshot", "@snapshot"}
RECYCLE = {"#recycle", "@recycle", "@Recycle", ".recycle", ".Recycle.Bin", "$RECYCLE.BIN", ".Trash", ".Trashes"}
THUMB_CACHE = {"@eaDir", ".@__thumb", "@Recently-Snapshot"}
MAX_SECONDS = 45 * 60
BIN_FILES = 15                                               # largest and oldest files kept for each recycle folder
BIN_FOLDERS = 100                                            # recycle folders kept, the largest first
CLUTTER = {".DS_Store", "desktop.ini", "Thumbs.db"}          # not worth listing as someone's oldest files

# Groups shown in the "What's using the space" bar, in this fixed order (colors follow the group)
GROUPS = ["Your files", "Photo library", "Backups", "Apps (Docker)", "Recycle bin", "System & other"]

INSTALLER_EXT = (".dmg", ".pkg", ".exe", ".msi", ".iso", ".appimage", ".deb", ".rpm")


# ---------------------------------------------------------------- backups
def backup_kind(name, path):
    """What kind of backup a folder is, or None."""
    low = name.lower()
    if low.endswith((".sparsebundle", ".backupbundle")):
        return "Time Machine"
    if name == "Backups.backupdb":
        return "Time Machine"
    if name == "FileHistory":
        return "Windows File History"
    if name == "WindowsImageBackup":
        return "Windows system image"
    if name == "Backup" and os.path.basename(os.path.dirname(path)) == "MobileSync":
        return "iPhone / iPad"
    if low.endswith(".ccc") or name == "_CCC SafetyNet":
        return "Carbon Copy Cloner"
    return None


def looks_like_backup_folder(name):
    low = name.lower()
    return "backup" in low or "time machine" in low


def _tm_details(path):
    """Snapshot count and latest completion date from a Time Machine bundle, when it says."""
    for f in ("com.apple.TimeMachine.SnapshotHistory.plist", "com.apple.TimeMachine.Results.plist"):
        p = os.path.join(path, f)
        try:
            with open(p, "rb") as fh:
                pl = plistlib.load(fh)
        except Exception:
            continue
        snaps = pl.get("Snapshots") if isinstance(pl, dict) else None
        if isinstance(snaps, list) and snaps:
            dates = [s.get("com.apple.backupd.SnapshotCompletionDate") for s in snaps if isinstance(s, dict)]
            done = [d for d in dates if isinstance(d, datetime)]
            if done:
                return {"snapshots": len(snaps), "last": max(done).replace(tzinfo=timezone.utc).timestamp()}
    return {}


# ---------------------------------------------------------------- recycle folders
class BinFiles:
    """The largest and the oldest files in one recycle folder, without keeping the whole list."""
    def __init__(self, top):
        self.top = top
        self.large: list[tuple[int, str, float]] = []        # (bytes, path, changed), a heap: smallest first
        self.old: list[tuple[float, str, int]] = []          # (-changed, path, bytes), a heap: newest first

    def add(self, path, size, mtime):
        name = os.path.basename(path)
        if name in CLUTTER or name.startswith("._") or not THUMB_CACHE.isdisjoint(path.split("/")):
            return
        rel = os.fsencode(os.path.relpath(path, self.top)).decode("utf-8", "replace")
        self._keep(self.large, (size, rel, mtime))
        if mtime > 0:                                        # no date at all isn't old
            self._keep(self.old, (-mtime, rel, size))

    @staticmethod
    def _keep(heap, entry):
        if len(heap) < BIN_FILES:
            heapq.heappush(heap, entry)
        else:
            heapq.heappushpop(heap, entry)

    def lists(self):
        return {"largest": [{"path": p, "bytes": b, "changed": m} for b, p, m in sorted(self.large, reverse=True)],
                "oldest": [{"path": p, "bytes": b, "changed": -m} for m, p, b in sorted(self.old, reverse=True)]}


def from_locked(folder, path, locked_folders):
    """Did a file in a recycle folder come out of a locked folder? A recycle folder keeps the path a file
    had below its share, and the share can be the main folder, above it or below it, so this looks for the
    locked folder's path (with or without its first part) anywhere in the file's. Better one hidden too many.
    One that's given by its path on the NAS itself (locked_too) is looked for by all of that."""
    parts = [x for x in f"{folder}/{path}".split("/") if x and x not in RECYCLE]
    for f in locked_folders:
        want = [x for x in f.split("/") if x]
        for w in (want, [] if f.startswith("/") else want[1:]):
            if w and any(parts[i:i + len(w)] == w for i in range(len(parts) - len(w) + 1)):
                return True
    return False


def locked_too(conn):
    """Says of a recycle folder which locked folders to look for in there: all of them, and those on an added drive by their
    path on the NAS as well. Usb1/tax is /mnt/usb1/tax there, and of a drive that's locked as a whole nothing else says that
    it's the one called Usb1. A drive that was taken off the list since counts too, as what's locked on it stays so
    (locked.volumes_chosen). Not a drive that only has the main folder on it, or another drive, where this recycle folder is:
    that one is as open or as shut as it is by itself, as it is to a scan."""
    from . import locked, storage
    shut, vol = locked.folders(conn), json.loads(db.get_state(conn, "analytics_volume") or "{}")
    drives = [(d["path"].rstrip("/"), d["name"]) for d in storage.configured(conn) + storage.configured(conn, "locked_volumes")]
    tops = [storage.host_root(), *(at for at, _ in drives)]
    if vol.get("home") and vol.get("main") == tops[0]:          # the walk can have come to it by another path: /home/me is /volume2/@home/me
        tops.append(f"{vol['host']}/{vol['home']}")
    there = [at + f[len(name):] for at, name in drives for f in shut if f"{f}/".startswith(name + "/")]

    def among(folder):
        on = max((t for t in tops if folder.startswith(t + "/")), key=len, default="")
        return shut + [f for f in there if not on.startswith(f + "/")]
    return among


def without_locked(bins, among):
    """The recycle folders without the names of files that were in locked folders (`among`: locked_too)."""
    return [{**b, **{k: [f for f in b[k] if not from_locked(b["path"], f["path"], shut)] for k in ("largest", "oldest")}}
            for b in bins for shut in (among(b["path"]),)]


def recycle_bins(conn):
    """What the last measurement found in the recycle folders, or None before the first one."""
    raw = db.get_state(conn, "analytics_recycle")
    if not raw:
        return None
    r = json.loads(raw)
    r["folders"] = without_locked(r["folders"], locked_too(conn))
    return r


# ---------------------------------------------------------------- whole-volume walk
class Walk:
    def __init__(self, root, home_id, appdata):
        self.root, self.home_id, self.appdata = root, home_id, appdata
        self.groups = {g: 0 for g in GROUPS}
        self.folders = {}           # depth-2 folder (relative to root) -> [bytes, files]
        self.backups = []
        self.recycle = 0
        self.bins = []              # each recycle folder, with its largest and oldest files
        self.thumbs = 0
        self.files = 0
        self.seen = set()
        self.started = time.time()
        self.truncated = False
        self.home = None            # where OneNAS's own folder is, relative to root, once the walk has come to it

    def _size(self, st):
        if st.st_nlink > 1:
            key = (st.st_dev, st.st_ino)
            if key in self.seen:
                return 0
            self.seen.add(key)
        return st.st_blocks * 512 if hasattr(st, "st_blocks") else st.st_size

    def tree(self, path, seen=None):
        """(bytes, files, newest mtime) for everything under path; seen(path, bytes, mtime) hears of each file."""
        total = n = 0
        newest = 0.0
        stack = [path]
        while stack:
            if time.time() - self.started > MAX_SECONDS:
                self.truncated = True
                break
            d = stack.pop()
            try:
                it = os.scandir(d)
            except OSError:
                continue
            with it:
                for e in it:
                    try:
                        if e.is_symlink():
                            continue
                        if e.is_dir(follow_symlinks=False):
                            if e.name not in SNAPSHOT_DIRS:
                                stack.append(e.path)
                            continue
                        st = e.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    size = self._size(st)
                    total += size
                    n += 1
                    if seen:
                        seen(e.path, size, st.st_mtime)
                    newest = max(newest, st.st_mtime)
        return total, n, newest

    def group_for(self, rel, in_home):
        if in_home:
            return "Your files"
        parts = rel.split("/")
        low = rel.lower()
        if self.appdata and (rel == self.appdata or rel.startswith(self.appdata + "/")):
            return "Photo library" if "/immich/" in f"/{low}/" else "Apps (Docker)"
        if parts[0] in ("@docker", "@appstore", "@app", "@appdata", "docker"):
            return "Apps (Docker)"
        if parts[0] in ("@home", "homes", "home"):           # personal home folders on UGOS/Synology
            return "Your files"
        if parts[0].startswith("@") or parts[0].startswith("."):
            return "System & other"
        return "Your files"            # other shared folders hold the owner's files too

    def walk(self, rel="", depth=0, in_home=False, group=None):
        """Recursive walk that classifies and measures, finding backups on the way."""
        path = os.path.join(self.root, rel) if rel else self.root
        try:
            entries = list(os.scandir(path))
        except OSError:
            return
        for e in entries:
            if time.time() - self.started > MAX_SECONDS:
                self.truncated = True
                return
            try:
                if e.is_symlink():
                    continue
                is_dir = e.is_dir(follow_symlinks=False)
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            r = f"{rel}/{e.name}" if rel else e.name
            if not is_dir:
                size = self._size(st)
                g = group or self.group_for(r, in_home)
                self.groups[g] += size
                self.files += 1
                self._folder(r, size)
                continue
            if e.name in SKIP and depth == 0 or e.name in SNAPSHOT_DIRS:
                continue
            here_home = in_home or (self.home_id and (st.st_dev, st.st_ino) == self.home_id)
            if here_home and not in_home:
                self.home = r
            if e.name in RECYCLE:
                kept = BinFiles(e.path)
                size, n, _ = self.tree(e.path, kept.add)
                if n:
                    self.bins.append({"path": self._shown(r), "bytes": size, "files": n, **kept.lists()})
                self.recycle += size; self.groups["Recycle bin"] += size; self.files += n
                self._folder(r, size, n, dir_=True)
                continue
            if e.name in THUMB_CACHE:
                size, n, _ = self.tree(e.path)
                self.thumbs += size; self.groups[group or "System & other"] += size; self.files += n
                self._folder(r, size, n, dir_=True)
                continue
            kind = backup_kind(e.name, e.path)
            if kind or (depth <= 3 and here_home and looks_like_backup_folder(e.name) and not group):
                size, n, newest = self.tree(e.path)
                b = {"kind": kind or "Folder backup", "name": _backup_name(e.name, kind), "path": self._host(r),
                     "bytes": size, "files": n, "last": newest or None}
                if kind == "Time Machine":
                    b.update(_tm_details(e.path))
                self.backups.append(b)
                self.groups["Backups"] += size; self.files += n
                self._folder(r, size, n, dir_=True)
                continue
            self.walk(r, depth + 1, here_home, group)

    def _folder(self, rel, size, n=1, dir_=False):
        parts = rel.split("/")
        key = "/".join(parts[:2]) if (len(parts) > 2 or dir_) else (parts[0] if len(parts) > 1 else "(top level)")
        f = self.folders.setdefault(key, [0, 0])
        f[0] += size; f[1] += n

    def _shown(self, rel):
        """A path as text that can be sent and stored, whatever bytes its name has: on the NAS, or in the
        main folder when that's all there is to measure."""
        full = self._host(rel) if self.root == VOLUME else rel
        return os.fsencode(full).decode("utf-8", "replace")

    def _host(self, rel):
        return f"{VOLUME_HOST.rstrip('/')}/{rel}"


def _backup_name(name, kind):
    for suf in (".sparsebundle", ".backupbundle"):
        if name.lower().endswith(suf):
            return name[: -len(suf)]
    return {"Backups.backupdb": "Time Machine (older format)"}.get(name, name)


def disk_usage(path):
    """Size/free of the filesystem holding path (or its nearest existing parent)."""
    path = os.path.abspath(path)
    while not os.path.exists(path) and path != os.path.dirname(path):
        path = os.path.dirname(path)
    try:
        st = os.statvfs(path)
    except OSError:
        return None
    total = st.f_blocks * st.f_frsize
    free = st.f_bavail * st.f_frsize
    return {"total": total, "free": free, "used": total - st.f_bfree * st.f_frsize}


def scan_volume(conn):
    """Measure the whole volume (falls back to the indexed folder if the volume isn't mounted)."""
    from . import storage
    root = VOLUME if os.path.isdir(VOLUME) and os.listdir(VOLUME) else config.DATA_ROOT
    try:
        hs = os.stat(config.DATA_ROOT)
        home_id = (hs.st_dev, hs.st_ino)
    except OSError:
        home_id = None
    appdata = os.environ.get("APPDATA", "")
    appdata_rel = appdata[len(VOLUME_HOST):].strip("/") if appdata.startswith(VOLUME_HOST) else ""
    w = Walk(root, home_id, appdata_rel)
    if root == config.DATA_ROOT:
        w.home = ""
    db.set_state(conn, "analytics_running", "1")
    t0 = time.time()
    try:
        w.walk(in_home=(root == config.DATA_ROOT))
    finally:
        db.set_state(conn, "analytics_running", "0")
    disk = disk_usage(root)
    folders = sorted(([k, v[0], v[1]] for k, v in w.folders.items()), key=lambda x: -x[1])[:60]
    tops: dict[str, list[int]] = {}
    for k, v in w.folders.items():
        top = tops.setdefault(k.split("/")[0], [0, 0])
        top[0] += v[0]; top[1] += v[1]
    result = {
        "at": datetime.now(timezone.utc).isoformat(), "seconds": round(time.time() - t0),
        "whole_volume": root == VOLUME, "truncated": w.truncated, "disk": disk,
        "groups": [{"name": g, "bytes": w.groups[g]} for g in GROUPS],
        "folders": [{"path": p, "bytes": b, "files": n} for p, b, n in folders],
        "backups": sorted(w.backups, key=lambda b: -b["bytes"]),
        "recycle": w.recycle, "thumb_cache": w.thumbs, "files": w.files,
        # For may_name, and not part of what's answered: where on the volume OneNAS's own folder was found (None when
        # the walk didn't come to it), and what the paths of the backups begin with. For leave_locked, what each folder
        # at the top holds: one that's locked is a single line, also for what was too small for the list. For locked_too, which
        # folder was the main one then: there can be another by now, and `home` is where that one was
        "home": w.home, "host": VOLUME_HOST.rstrip("/"), "tops": tops, "main": storage.host_root(),
    }
    db.set_state(conn, "analytics_volume", json.dumps(result))
    # Apart from the rest: file names, for the owner only
    bins = sorted(w.bins, key=lambda b: -b["bytes"])
    db.set_state(conn, "analytics_recycle", json.dumps({
        "at": result["at"], "root": VOLUME_HOST if root == VOLUME else "", "truncated": w.truncated,
        "bytes": w.recycle, "files": sum(b["files"] for b in bins), "count": len(bins),
        "folders": without_locked(bins[:BIN_FOLDERS], locked_too(conn))}))
    if disk:
        conn.execute(
            "INSERT INTO storage_history (day, used, total, files) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (day) DO UPDATE SET used=EXCLUDED.used, total=EXCLUDED.total, files=EXCLUDED.files",
            (date.today(), disk["used"], disk["total"], w.files))
    log.info("volume scan: %d files in %ss%s", w.files, result["seconds"], " (stopped early)" if w.truncated else "")
    return result


# ---------------------------------------------------------------- index queries
def index_stats(conn):
    """Totals by kind, folder, year… An overview, so it may be up to two minutes behind while
    files are being added (memo.py); otherwise it's kept until the library changes."""
    only, sp = accounts.scope_items()                       # another account: of what it may see
    return memo.get(conn, ("index-stats", only, tuple(map(str, sp))) if only else "index-stats", lambda: _index_stats(conn, only, sp), stale=120)


def largest(conn):
    """The 25 biggest files the account asking may see. Not part of index_stats, which is kept: this list
    names files, so it leaves out sensitive photos too, for an account that hides them, from the moment it
    does. A short walk down items_size_desc_idx."""
    from . import sensitive
    sc, sp = accounts.scope_sql()
    return conn.execute(f"SELECT id, path, name, kind, size FROM items WHERE true{sc}{sensitive.sql()} "
                        "ORDER BY size DESC NULLS LAST LIMIT 25", sp).fetchall()


def duplicates(conn):
    """How many extra copies of identical files there are and what they take, as Duplicates counts them for the
    account asking. Not part of index_stats either: which copies count is each account's own. Not the ones in the
    folders it said never count, in another account's home folder, or of the pictures it hides."""
    from .routes.duplicates import counted
    return counted(conn)


def may_name(path: str, vol: dict[str, Any]) -> bool:
    """Whether the account asking may be told of a folder the volume walk `vol` came across: not of one in
    another account's home folder. The walk names folders from the volume's top, and OneNAS's own folder
    lies somewhere else under it on every NAS. Where the walk says where (`home`), what's in there is whose
    it is in OneNAS, and a folder that's merely called Users somewhere else on the volume is nobody's home:
    a share of that name, a disk that was copied there. Unless the very same lies in OneNAS's own: on pooled
    drives each drive is on the volume beside the pool, and a home folder shows a second time. Where the walk
    doesn't say (one from before it did, one that stopped early), the home folders are looked for all along
    the path, as if every Users were OneNAS's."""
    from . import scanner
    at, home, host, known = path.strip("/"), vol.get("home"), vol.get("host"), False
    if isinstance(home, str) and isinstance(host, str):
        known, rel = True, (path[len(host):] if path.startswith(host + "/") else path).strip("/")       # a backup's path begins with the NAS's
        if not home or rel == home or rel.startswith(home + "/"):
            at = rel[len(home):].strip("/")
            aside, _, was = at.partition("/")
            if aside in scanner.ALWAYS_SKIP:        # the Trash, the originals of scans: things lie there by the path they had, and are still whose they were
                at = was
            if not accounts.in_scope(at):
                return False
    # Looked for however it's written: some disks take users for Users, and accounts.in_scope asks the disk
    homes, parts = accounts._alike(config.HOMES_FOLDER).split("/"), at.split("/")
    ours = ["/".join(parts[i:]) for i in range(len(parts)) if accounts._alike("/".join(parts[i:i + len(homes)])).split("/") == homes]
    if known:
        ours = [p for p in ours if any(os.path.lexists(os.path.join(config.DATA_ROOT, a, p)) for a in ("", *scanner.ALWAYS_SKIP))]
    return all(accounts.in_scope(p) for p in ours)


def _locked_at(path: str, vol: dict[str, Any], shut: list[str]) -> tuple[str, bool] | None:
    """The one of these locked folders that something the volume walk `vol` came across is in: by the walk's path, and whether
    it's that folder itself. None when it's in none. Looked for as may_name looks for the home folders: where OneNAS's own
    folder is, and where the very same lies a second time. All along the path when the walk doesn't say where that is."""
    from . import scanner
    home, host = vol.get("home"), vol.get("host")
    parts = (path[len(host):] if isinstance(host, str) and path.startswith(host + "/") else path).strip("/").split("/")
    own = home.split("/") if home else []
    for i in range(len(parts)):
        here = "/".join(parts[i:])
        f = next((f for f in shut if accounts._in(here, [f])), None)
        if f and (not isinstance(home, str) or parts[:i] == own
                  or any(os.path.lexists(os.path.join(config.DATA_ROOT, a, here)) for a in ("", *scanner.ALWAYS_SKIP))):
            at = parts[:i + f.count("/") + 1]
            return "/".join(at), at == parts
    return None


def leave_locked(vol: dict[str, Any], shut: list[str]) -> None:
    """What's in a locked folder isn't named in the lists of the volume walk, as long as that folder is closed to the one who
    asks (`shut`). The owner sees in Browse that it's there, and has it as one line with all that it holds. To the others
    a locked folder isn't there."""
    owner, tops, rows = accounts.is_owner(), vol.get("tops") or {}, {}
    for r in vol["folders"]:
        if not (at := _locked_at(r["path"], vol, shut)):
            rows[r["path"]] = r
        elif owner:
            size, n = tops.get(at[0]) or [r[k] + rows.get(at[0], {}).get(k, 0) for k in ("bytes", "files")]
            rows[at[0]] = {"path": at[0], "bytes": size, "files": n}
    vol["folders"] = sorted(rows.values(), key=lambda r: -r["bytes"])
    vol["backups"] = [b for b in vol["backups"] if not (at := _locked_at(b["path"], vol, shut)) or owner and at[1]]


def told_backups(conn, vol: dict[str, Any]) -> list[dict[str, Any]]:
    """The backups that the volume walk `vol` found, for an alert or Home Assistant: nobody gives a password there. One in a
    locked folder still counts, but goes without its name."""
    from . import locked
    shut = locked.folders(conn)
    return [{**b, "name": "one in a locked folder"} if shut and _locked_at(b["path"], vol, shut) else b for b in vol.get("backups", [])]


def _index_stats(conn, only="", sp=()):
    q = lambda sql: conn.execute(only + sql, tuple(sp)).fetchall()
    one = lambda sql: conn.execute(only + sql, tuple(sp)).fetchone()
    nas = "true"        # every indexed file is on the NAS
    out = {
        "totals": one(f"SELECT count(*) AS files, coalesce(sum(size),0) AS bytes FROM items WHERE {nas}"),
        "kinds": q(f"SELECT kind, count(*) AS files, coalesce(sum(size),0) AS bytes FROM items WHERE {nas} "
                   "GROUP BY kind ORDER BY 3 DESC"),
        "exts": q(f"SELECT coalesce(ext,'(none)') AS ext, count(*) AS files, coalesce(sum(size),0) AS bytes FROM items "
                  f"WHERE {nas} GROUP BY 1 ORDER BY 3 DESC LIMIT 15"),
        "folders": q(f"SELECT CASE WHEN position('/' in path) > 0 THEN split_part(path,'/',1) ELSE '(top level)' END AS path, "
                     f"count(*) AS files, coalesce(sum(size),0) AS bytes FROM items WHERE {nas} GROUP BY 1 ORDER BY 3 DESC LIMIT 15"),
        "subfolders": q(f"SELECT split_part(path,'/',1) || '/' || split_part(path,'/',2) AS path, count(*) AS files, "
                        f"coalesce(sum(size),0) AS bytes FROM items WHERE {nas} AND path LIKE '%%/%%/%%' "
                        "GROUP BY 1 ORDER BY 3 DESC LIMIT 15"),
        "years": q(f"SELECT extract(year FROM mtime)::int AS year, count(*) AS files, coalesce(sum(size),0) AS bytes "
                   f"FROM items WHERE {nas} AND mtime IS NOT NULL GROUP BY 1 ORDER BY 1"),
        "categories": q(f"SELECT coalesce(category,'(untagged)') AS category, count(*) AS files, coalesce(sum(size),0) AS bytes "
                        f"FROM items WHERE {nas} GROUP BY 1 ORDER BY 3 DESC LIMIT 12"),
        "cameras": q(f"SELECT trim(both from coalesce(meta->>'Make','') || ' ' || (meta->>'Model')) AS camera, "
                     "count(*) AS files, coalesce(sum(size),0) AS bytes, "
                     f"count(*) FILTER (WHERE ext IN ({','.join(repr(e) for e in sorted(config.RAW_EXT))})) AS raw "
                     f"FROM items WHERE {nas} AND kind='image' AND meta->>'Model' IS NOT NULL GROUP BY 1 ORDER BY 2 DESC LIMIT 10"),
    }
    # three totals in one pass over the table (the fourth, the duplicates, is each account's own: duplicates, above)
    inst_in = ",".join(repr(e) for e in INSTALLER_EXT)
    t = one(f"""SELECT count(*) FILTER (WHERE mtime < now() - interval '5 years') AS old_f,
                       coalesce(sum(size) FILTER (WHERE mtime < now() - interval '5 years'), 0) AS old_b,
                       count(*) FILTER (WHERE ext IN ({inst_in})) AS inst_f,
                       coalesce(sum(size) FILTER (WHERE ext IN ({inst_in})), 0) AS inst_b,
                       count(*) FILTER (WHERE kind = 'video' AND size > 1024*1024*1024) AS vid_f,
                       coalesce(sum(size) FILTER (WHERE kind = 'video' AND size > 1024*1024*1024), 0) AS vid_b
                FROM items WHERE {nas}""")
    old = {"files": t["old_f"], "bytes": t["old_b"]}
    inst = {"files": t["inst_f"], "bytes": t["inst_b"]}
    vids = {"files": t["vid_f"], "bytes": t["vid_b"]}
    out["cleanup"] = {"old": old, "installers": inst, "big_videos": vids}
    out["history"] = q("SELECT day, used, total FROM storage_history ORDER BY day DESC LIMIT 365")[::-1]
    return out


def forecast(conn, today: date | None = None) -> dict[str, Any]:
    """When the NAS will be full at the rate it has been filling: a straight line through the
    last 90 days of daily readings (storage_history, from the daily volume scan). Needs two weeks
    of readings; growth under 50 MB a day counts as not growing."""
    rows = conn.execute("SELECT day, used, total FROM storage_history WHERE day > current_date - 90 ORDER BY day").fetchall()
    out: dict[str, Any] = {"used": None, "total": None, "per_day": None, "days_left": None, "full_on": None,
                           "days": len(rows), "points": [{"day": r["day"], "used": r["used"]} for r in rows]}
    if not rows:
        return out
    last = rows[-1]
    out["used"], out["total"] = last["used"], last["total"]
    if len(rows) < 7 or (rows[-1]["day"] - rows[0]["day"]).days < 14:
        return out
    xs = [(r["day"] - rows[0]["day"]).days for r in rows]
    ys = [float(r["used"]) for r in rows]
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    var = sum((x - mx) ** 2 for x in xs)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / var if var else 0.0
    out["per_day"] = int(slope)
    if slope < 50 * 1024 * 1024 or not last["total"]:
        return out
    left = (float(last["total"]) - float(last["used"])) / slope
    out["days_left"] = max(0, int(left))
    out["full_on"] = ((today or date.today()) + timedelta(days=int(left))).isoformat()
    return out


def backup_status(b, now=None):
    """good / warning / serious for backups that run on a schedule; None for plain folders."""
    if b.get("kind") not in ("Time Machine", "Windows File History", "Windows system image", "iPhone / iPad",
                             "Carbon Copy Cloner") or not b.get("last"):
        return None
    days = ((now or time.time()) - b["last"]) / 86400
    return "good" if days <= config.BACKUP_WARN_DAYS else "warning" if days <= config.BACKUP_WARN_DAYS * 3 else "serious"
