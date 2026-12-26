"""Clean-up plan: what could go to free space, in one list: extra copies of the same file, the
not-best of similar photos, big videos you haven't touched in years, installers, and leftover
junk files. You tick what to clear; it goes to the Trash (nothing is deleted outright), where it
waits for TRASH_DAYS days in case you want it back.
"""
from typing import Any, NamedTuple

from fastapi import APIRouter, Body, HTTPException, Request

from . import accounts, activity, analytics, config, db, files, memo, organize, similar
from .routes.common import _ids

router = APIRouter()
SHOW = 300
JUNK_NAMES = (".DS_Store", "Thumbs.db", "desktop.ini", "ehthumbs.db", ".localized")
COLS = "id, path, name, kind, ext, size, mtime"


def _not_trash() -> str:
    return f"path NOT LIKE '{files.TRASH}/%%' AND path NOT LIKE '\\_to\\_delete/%%'"


class Section(NamedTuple):
    """A section of files that are on the list for what they are, whatever else there is."""
    key: str
    label: str
    why: str
    which: str                      # the condition a file is listed by...
    args: tuple[Any, ...] = ()      # ...and what fills its places


# plan() lists files by these, and trash() knows by them which ones simply go when they're ticked
ALONE = (
    Section("old_videos", "Big videos not touched in 2 years", "Over 500 MB and unchanged for two years. Worth a look, not always worth keeping.",
            "kind = 'video' AND size > 500*1024*1024 AND mtime < now() - interval '2 years'"),
    Section("installers", "Old installers and disk images", "Installers (.dmg, .exe, .iso, …) older than 90 days; you can download them again.",
            "lower(ext) = ANY(%s) AND mtime < now() - interval '90 days'", (list(analytics.INSTALLER_EXT),)),
    Section("junk", "Leftover system files", "Thumbs.db, .DS_Store and similar files computers leave behind.",
            "(name = ANY(%s) OR name LIKE '.\\_%%')", (list(JUNK_NAMES),)),
)


How = tuple[str, tuple[str, ...]]


def _how(conn) -> How:
    """Duplicates' options, which this list goes by too: how much alike photos have to be, and the folders that
    never count (backups): what's in those is no copy to clear, and not one for whose sake another is cleared."""
    from . import prefs
    p = prefs.effective(conn)
    return p["dupes.strict"], tuple(p["dupes.exclude"])


def _extra_copies(conn, hashes: list[str], never: tuple[str, ...], damaged: bool = False) -> list[Any]:
    """Of the files with each of these checksums, all but the one that's kept: the oldest-named copy (shortest
    path, then first seen). A file the bit-rot check found damaged is neither, unless those are to be counted too."""
    from . import sensitive
    from .routes.duplicates import undamaged
    if not hashes:
        return []
    return conn.execute(f"""SELECT {COLS} FROM (
              SELECT *, row_number() OVER (PARTITION BY hash ORDER BY length(path), id) AS n, count(*) OVER (PARTITION BY hash) AS c
              FROM items WHERE hash = ANY(%s) AND size > 0 AND {_not_trash()}{similar._excluded_sql(never)}{"" if damaged else undamaged()}) d
              WHERE c > 1 AND n > 1{sensitive.sql()} ORDER BY size DESC""", (hashes,)).fetchall()


def _copies_and_alike(conn, how: How, limit: int | None = 200) -> tuple[list[Any], list[dict[str, Any]]]:
    """The extra copies there are, and the groups of similar photos. The extra copies are left out of the groups:
    of a photo that's there twice, one could be the best of its group and the other an extra copy, and between
    the two sections every one of them was listed."""
    from .routes.duplicates import dupe_hashes
    strict, never = how
    extra = [r for r in _extra_copies(conn, [h for h, _, _ in memo.get(conn, "dupe-hashes", lambda: dupe_hashes(conn))], never)
             if not config.in_library(r["path"])]
    return extra, similar.groups(conn, limit, strict, never, without={r["id"] for r in extra})[0]


def plan(conn, how: How) -> dict[str, Any]:
    from . import sensitive
    groups = []
    hide = sensitive.sql()              # an owner who hides sensitive pictures isn't shown their names here either

    def add(key, label, why, rows, kept=0):
        rows = [r for r in rows if not config.in_library(r["path"])]
        if rows:
            groups.append({"key": key, "label": label, "why": why, "files": len(rows),
                           "bytes": int(sum(r["size"] or 0 for r in rows)), "kept": kept, "items": rows[:SHOW]})
    extra, alike = _copies_and_alike(conn, how)
    add("duplicates", "Extra copies", "Files exactly the same as another; one copy of each is kept.", extra)
    # Similar photos: all but the best of each group
    sim_ids = [p["id"] for g in alike for p in g["photos"] if p["id"] != g["best"]]
    sim = conn.execute(f"SELECT {COLS} FROM items WHERE id = ANY(%s) ORDER BY size DESC", (sim_ids,)).fetchall() if sim_ids else []
    add("similar", "Similar photos", "Near-identical shots (bursts, retakes); the sharpest of each is kept.", sim)
    for x in ALONE:
        add(x.key, x.label, x.why, conn.execute(f"SELECT {COLS} FROM items WHERE {x.which} AND {_not_trash()}{hide} ORDER BY size DESC", x.args).fetchall())
    things, size = files.trash_size()                # all of it, not what its page lists
    return {"groups": groups, "bytes": sum(g["bytes"] for g in groups),
            "trash": {"files": things, "bytes": size}, "trash_days": config.TRASH_DAYS, "by_options": True}


@router.get("/api/cleanup")
def get_plan():
    from . import sensitive
    with db.connect() as c:
        # kept until files change. The plan without the pictures the owner hides is another plan, and so is one
        # by other options: one worked out before the owner chose those mustn't be what's sent after.
        how = _how(c)
        return memo.get(c, ("cleanup-plan", sensitive.hiding(), how), lambda: plan(c, how))


def _alone(conn, ids: list[int], sections: tuple[Section, ...] = ALONE) -> set[int]:
    """Which of these files are on the list for what they are (in one of these sections)."""
    which = " OR ".join(x.which for x in sections)
    return {r["id"] for r in conn.execute(f"SELECT id FROM items WHERE id = ANY(%s) AND ({which}) AND {_not_trash()}",
                                          (ids, *(a for x in sections for a in x.args)))}


def _like(conn, asked: list[Any], how: How) -> tuple[dict[int, list[Any]], set[int]]:
    """For each of these files, the files of which one is to be left when it goes, itself among them: those with its
    checksum and, for a photo, its group of similar photos with the copies of those. And which photos are the best
    of their group."""
    rows: dict[int, Any] = {}

    def add(which: str, keys) -> None:
        rows.update((r["id"], r) for r in conn.execute(
            f"SELECT id, path, size, mtime, hash FROM items WHERE size > 0 AND {_not_trash()}{similar._excluded_sql(how[1])} AND {which} = ANY(%s)", (sorted(keys),)))
    add("hash", {r["hash"] for r in asked if r["hash"]})
    alike: list[list[int]] = []
    best: set[int] = set()
    if any(r["kind"] == "image" and r["phash"] for r in asked):
        near = {r["id"] for r in asked} | set(rows)
        for g in _copies_and_alike(conn, how, None)[1]:
            ids = [p["id"] for p in g["photos"]]
            if not near.isdisjoint(ids):
                alike.append(ids)
                best.add(g["best"])
        add("id", {i for ids in alike for i in ids})
        add("hash", {r["hash"] for r in rows.values() if r["hash"]})
    # What hangs together, by a checksum or by a group, is one family
    up: dict[Any, Any] = {}

    def top(x):
        while x in up:
            x = up[x]
        return x
    for x, i in [(r["hash"], i) for i, r in rows.items() if r["hash"]] + [(ids[0], i) for ids in alike for i in ids]:
        if top(x) != top(i):
            up[top(i)] = top(x)
    family: dict[Any, list[Any]] = {}
    for i, r in rows.items():
        family.setdefault(top(i), []).append(r)
    return {r["id"]: family.get(top(r["id"]), []) for r in asked}, best


@router.post("/api/cleanup/trash")
def trash(request: Request, body: dict = Body(...)):
    """{"ids": [...], "similar": [...]}: those files to the Trash. An old video, an installer or a leftover file goes as
    asked. One that's on the list because another like it stays goes only while one does, whatever was ticked with it:
    when all of them were, or the list is older than what's on the disk, one stays and is named in `errors`. `similar`:
    which of them were ticked under Similar photos, where a better shot of the same is what stays. For the others only
    another copy will do then. (An older iPhone app doesn't say which: there either does.)"""
    from .routes.duplicates import Aside, as_known, damaged
    if not accounts.is_owner():
        raise HTTPException(403, "Only the owner can clear space")
    ids, alike = _ids(body, "ids"), _ids(body, "similar", None)
    n, freed, errors = 0, 0, []
    with db.connect() as c:
        asked = {r["id"]: r for r in c.execute("SELECT id, path, size, mtime, hash, kind, phash FROM items WHERE id = ANY(%s)", (ids,))
                 if not config.in_library(r["path"])}
        how = _how(c)
        alone, leftover = _alone(c, list(asked)), _alone(c, list(asked), tuple(x for x in ALONE if x.key == "junk"))
        hashes = sorted({r["hash"] for i, r in asked.items() if r["hash"] and i not in leftover})
        extra = {r["id"] for r in _extra_copies(c, hashes, how[1], damaged=True)}
        # One that's on the list only for what it is goes as asked: whether another like it is there still, and a good copy,
        # says nothing then. Listed as an extra copy as well, it may have been ticked for that. (Not so a leftover file:
        # there can be tens of thousands that are all the same, and holding each against all the others takes minutes.)
        simply = leftover | (alone - {r["id"] for r in _extra_copies(c, hashes, how[1])})
        same: dict[str, list[Any]] = {}
        for k in c.execute(f"SELECT id, path, size, mtime, hash FROM items WHERE hash = ANY(%s) AND {_not_trash()}",
                           ([asked[i]["hash"] for i in alone - leftover],)):
            same.setdefault(k["hash"], []).append(k)
        like, best = _like(c, [r for i, r in asked.items() if i not in simply], how)
        lesser = {asked[i]["hash"] for i in alike if i in asked}
        aside = Aside(c)
        going = set(asked)              # until one turns out to be the last of its kind
        # The one the plan would keep comes first: when all of its kind were ticked that one stays, and the rest can go
        for i, r in sorted(asked.items(), key=lambda x: (x[0] not in best, len(x[1]["path"]), x[0])):
            stay = [k for k in like.get(i, []) if k["id"] not in (asked if i in alone else going)]
            twins = [k for k in stay if r["hash"] and k["hash"] == r["hash"]]
            exact = "similar" in body and r["hash"] not in lesser
            if exact:                   # ticked as an extra copy: on a list from before its twin was deleted, it's the last one
                stay = twins
            elif i in extra:            # listed as exactly the same as another: one that only looks like it will do when that one goes too
                # ...or when that one is damaged, and so no copy of anything, and this one was ticked for the better shot that
                # stays. Ticked as an extra copy, on a list from before the damage was found, it's the last good one: it stays
                if twins and r["hash"] in lesser:
                    bad = damaged(c, *twins)
                    twins = [k for k in twins if k["id"] not in bad]
                stay = twins or stay
            try:
                if stay:
                    aside.move(r, stay)
                elif i in alone:
                    aside.move_alone(r, [k for k in same.get(r["hash"], []) if k["id"] not in asked])
                else:
                    as_known(c, r)      # or it isn't one that can stay for the others
                    going.discard(i)
                    raise organize.MoveError("it isn't on this list any more, so it stays" if len(like[i]) < 2 else
                                             "its other copy isn't there any more, so it stays" if exact else "nothing else like it would be left, so it stays")
                n += 1
                freed += r["size"] or 0
            except (organize.MoveError, OSError) as e:      # OSError: no rights to it, a full disk, a drive that's gone
                errors.append(f"{r['path']}: {getattr(e, 'strerror', None) or e}")
    if n:
        activity.log("delete", f"Clean-up: moved {n} file{'s' if n != 1 else ''} to the Trash", request)
    return {"trashed": n, "bytes": freed, "errors": errors[:20]}
