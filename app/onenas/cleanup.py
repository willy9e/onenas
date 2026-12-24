"""Clean-up plan: what could go to free space, in one list: extra copies of the same file, the
not-best of similar photos, big videos you haven't touched in years, installers, and leftover
junk files. You tick what to clear; it goes to the Trash (nothing is deleted outright), where it
waits for TRASH_DAYS days in case you want it back.
"""
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request

from . import accounts, activity, analytics, config, db, files, memo, organize, similar

router = APIRouter()
SHOW = 300
JUNK_NAMES = (".DS_Store", "Thumbs.db", "desktop.ini", "ehthumbs.db", ".localized")
COLS = "id, path, name, kind, ext, size, mtime"


def _not_trash() -> str:
    return f"path NOT LIKE '{files.TRASH}/%%' AND path NOT LIKE '\\_to\\_delete/%%'"


def plan(conn) -> dict[str, Any]:
    from . import sensitive
    groups = []
    nt = _not_trash()
    hide = sensitive.sql()              # an owner who hides sensitive pictures isn't shown their names here either

    def add(key, label, why, rows, kept=0):
        rows = [r for r in rows if not config.in_library(r["path"])]
        if rows:
            groups.append({"key": key, "label": label, "why": why, "files": len(rows),
                           "bytes": int(sum(r["size"] or 0 for r in rows)), "kept": kept, "items": rows[:SHOW]})
    # Extra copies: keep the oldest-named copy (shortest path, then first seen) of each
    from .routes.duplicates import dupe_hashes
    hashes = [h for h, _, _ in memo.get(conn, "dupe-hashes", lambda: dupe_hashes(conn))]
    dup = conn.execute(f"""SELECT {COLS} FROM (
              SELECT *, row_number() OVER (PARTITION BY hash ORDER BY length(path), id) AS n, count(*) OVER (PARTITION BY hash) AS c
              FROM items WHERE hash = ANY(%s) AND size > 0 AND {nt}) d WHERE c > 1 AND n > 1{hide} ORDER BY size DESC""",
                       (hashes,)).fetchall() if hashes else []
    add("duplicates", "Extra copies", "Files exactly the same as another; one copy of each is kept.", dup)
    # Similar photos: all but the best of each group
    sim_ids = [p["id"] for g in similar.groups(conn, limit=200)[0] for p in g["photos"] if p["id"] != g["best"]]
    sim = conn.execute(f"SELECT {COLS} FROM items WHERE id = ANY(%s) ORDER BY size DESC", (sim_ids,)).fetchall() if sim_ids else []
    add("similar", "Similar photos", "Near-identical shots (bursts, retakes); the sharpest of each is kept.", sim)
    vids = conn.execute(f"""SELECT {COLS} FROM items WHERE kind = 'video' AND size > 500*1024*1024 AND mtime < now() - interval '2 years'
                            AND {nt}{hide} ORDER BY size DESC""").fetchall()
    add("old_videos", "Big videos not touched in 2 years", "Over 500 MB and unchanged for two years. Worth a look, not always worth keeping.", vids)
    inst = conn.execute(f"""SELECT {COLS} FROM items WHERE lower(ext) = ANY(%s) AND mtime < now() - interval '90 days' AND {nt}{hide}
                            ORDER BY size DESC""", (list(analytics.INSTALLER_EXT),)).fetchall()
    add("installers", "Old installers and disk images", "Installers (.dmg, .exe, .iso, …) older than 90 days; you can download them again.", inst)
    junk = conn.execute(f"SELECT {COLS} FROM items WHERE (name = ANY(%s) OR name LIKE '.\\_%%') AND {nt}{hide} ORDER BY size DESC",
                        (list(JUNK_NAMES),)).fetchall()
    add("junk", "Leftover system files", "Thumbs.db, .DS_Store and similar files computers leave behind.", junk)
    things, size = files.trash_size()                # all of it, not what its page lists
    return {"groups": groups, "bytes": sum(g["bytes"] for g in groups),
            "trash": {"files": things, "bytes": size}, "trash_days": config.TRASH_DAYS}


@router.get("/api/cleanup")
def get_plan():
    from . import sensitive
    with db.connect() as c:
        # kept until files change. The plan without the pictures the owner hides is another plan: one worked
        # out before the owner chose to hide them mustn't be what's sent after.
        return memo.get(c, ("cleanup-plan", sensitive.hiding()), lambda: plan(c))


def _last_ones(conn, ids: list[int]) -> set[int]:
    """Of these files that are to go, the ones that would leave nothing in their place: files with
    other copies (the same checksum) or, for a photo without any, others alike (its group of similar
    photos), when none of those that stay is on the disk as OneNAS last saw it. The plan is made from
    the index, which still lists a file deleted since the last scan or on a drive that's unplugged. A
    file that's one of a kind (an old installer), or whose copies are all to go as well, isn't one of
    these."""
    from .routes.duplicates import on_disk
    if not ids:
        return set()
    going = set(ids)
    there: dict[int, bool] = {}           # for each file with others that stay: is one of those on the disk?
    mine = {r["id"]: r["hash"] for r in conn.execute("SELECT id, hash FROM items WHERE id = ANY(%s) AND hash IS NOT NULL AND size > 0", (ids,))}
    copies: dict[str, list[dict[str, Any]]] = {}
    for r in conn.execute(f"SELECT id, hash, path, size, mtime FROM items WHERE hash = ANY(%s) AND size > 0 AND {_not_trash()}",
                          (sorted(set(mine.values())),)).fetchall():
        if r["id"] not in going:
            copies.setdefault(r["hash"], []).append(r)
    found = {h: any(on_disk(k) for k in rows) for h, rows in copies.items()}       # one look for each set of copies
    for i, h in mine.items():
        if h in found:
            there[i] = found[h]
    if conn.execute("SELECT 1 FROM items WHERE id = ANY(%s) AND kind = 'image' AND phash <> 0 LIMIT 1", (ids,)).fetchone():
        alike = []                        # (the photos of a group that go, the ones that stay)
        for g in similar.groups(conn, limit=200)[0]:
            group = {p["id"] for p in g["photos"]}
            if group & going and group - going:
                alike.append((group & going, group - going))
        rows = {r["id"]: r for r in conn.execute("SELECT id, path, size, mtime FROM items WHERE id = ANY(%s)",
                                                 (sorted({i for _, stay in alike for i in stay}),))}
        for go, stay in alike:
            ok = any(on_disk(rows[i]) for i in stay if i in rows)
            for i in go:
                there.setdefault(i, ok)       # one with a copy that stays goes by that: a photo like it isn't that picture
    return {i for i, ok in there.items() if not ok}


@router.post("/api/cleanup/trash")
def trash(request: Request, body: dict = Body(...)):
    """{"ids": [...]}: those files to the Trash."""
    from .routes.duplicates import as_listed
    if not accounts.is_owner():
        raise HTTPException(403, "Only the owner can clear space")
    ids = [int(i) for i in (body.get("ids") or [])][:5000]
    n, freed, errors = 0, 0, []
    with db.connect() as c:
        last = _last_ones(c, ids)
        for i in ids:
            r = c.execute("SELECT path, size, mtime FROM items WHERE id = %s", (i,)).fetchone()
            if not r or config.in_library(r["path"]):
                continue
            if i in last:
                errors.append(f"{r['path']}: the copy (or the photo like it) that would be kept isn't on the disk as OneNAS last saw it, so this one stays")
                continue
            try:
                as_listed(r)            # an old installer that was saved again this morning isn't one either
                organize.quarantine(c, i)
                n += 1
                freed += r["size"] or 0
            except (organize.MoveError, OSError) as e:      # OSError: no rights to it, a full disk, a drive that's gone
                errors.append(f"{r['path']}: {getattr(e, 'strerror', None) or e}")
    activity.log("delete", f"Clean-up: moved {n} file{'s' if n != 1 else ''} to the Trash", request)
    return {"trashed": n, "bytes": freed, "errors": errors[:20]}
