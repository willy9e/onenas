"""Identical files, and setting the extra copies aside."""
import hashlib
import os
import stat
import tempfile
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query, Request

from .. import accounts, activity, config, extract, memo, organize
from .common import _id, _ids, conn

router = APIRouter()


def on_disk(row) -> bool:
    """True while the file a row (path, size, mtime) is about is on the disk as OneNAS last saw it:
    there, the same size, and not written since (its date within a second of the row's, as the
    bit-rot check compares them). Which file may stay when others are set aside is decided by this,
    not by the index alone: a file deleted or written over since the last scan, or on a drive that's
    unplugged, still has its row. A row without a size or a date isn't held against the file."""
    try:
        st = os.stat(os.path.join(config.DATA_ROOT, row["path"]), follow_symlinks=False)      # as the scanner looks
    except OSError:
        return False
    if not stat.S_ISREG(st.st_mode) or (row["size"] is not None and st.st_size != row["size"]):
        return False
    return row["mtime"] is None or abs(st.st_mtime - row["mtime"].timestamp()) < 1.0


def as_listed(r) -> None:
    """Refuses (MoveError) a file that isn't on the disk any more as its row `r` (path, size, mtime) has it. The
    list it was picked from is as old as the last scan: a copy that was edited since is no copy any more but the
    newer of the two, and an old file that was saved again is in use."""
    if not on_disk(r):
        there = os.path.lexists(os.path.join(config.DATA_ROOT, r["path"]))
        raise organize.MoveError("it changed since OneNAS last looked at it, so it stays where it is" if there else "it no longer exists")


def undamaged(alias: str = "items.") -> str:
    """For a query: " AND not a file the bit-rot check found damaged" and nobody has settled yet. What such a file
    holds isn't what its checksum says, so it's no copy of anything: not a good one to keep, and maybe not one to
    clear either (an edit that kept the file's date looks the same)."""
    return f" AND NOT EXISTS (SELECT 1 FROM integrity_issues g WHERE g.item_id = {alias}id AND g.resolved IS NULL)"


def damaged(c, *rows) -> set[int]:
    """Which of these files (rows with an id) the bit-rot check found damaged, with nobody having settled it yet."""
    return {r["item_id"] for r in c.execute("SELECT item_id FROM integrity_issues WHERE item_id = ANY(%s) AND resolved IS NULL",
                                            ([r["id"] for r in rows],))}


def as_known(c, r) -> None:
    """Refuses (MoveError) a file that may not hold what its checksum says any more: one that changed since
    (as_listed), or one that's damaged."""
    as_listed(r)
    if damaged(c, r):
        raise organize.MoveError("the bit-rot check found that it may be damaged, so it isn't taken for a copy. Settle that under Status first")


def _opens(row) -> bool:
    """Is the file there? Found out by opening it: on pooled storage, and over a network, what the disk says about a
    file that has just gone (on_disk) can be a second old."""
    try:
        with open(os.path.join(config.DATA_ROOT, row["path"]), "rb") as f:
            f.read(1)
        return True
    except OSError:
        return False


def _one_file(r, kept) -> bool:
    """Is one of `kept` not another file but `r` itself, reached in another way? Where a drive is in twice both have the
    same numbers on the disk, and so have two names of one file (a hard link), where clearing one frees nothing. Where
    drives are pooled (Unraid, mergerfs) a file in the pool and the same one on its own drive have not: they look like
    two files on two drives. There a file made beside the one turns up beside the other."""
    folder, name = os.path.split(os.path.join(config.DATA_ROOT, r["path"]))
    me, beside = os.stat(os.path.join(folder, name)), set()
    for k in kept:
        full = os.path.join(config.DATA_ROOT, k["path"])
        try:
            st = os.stat(full)
        except OSError:
            continue                    # it isn't there, and won't do for that
        if os.path.samestat(me, st):
            return True
        if st.st_dev != me.st_dev and os.path.basename(full) == name:
            beside.add(os.path.dirname(full))
    if not beside:
        return False
    try:
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".onenas-") as t:
            return any(os.path.lexists(os.path.join(d, os.path.basename(t.name))) for d in beside)
    except OSError:                     # a full drive, or one that's read-only: the look after the move (Aside._go) still tells
        return False


class Aside:
    """One request's files that go to the Trash because others like them stay. Every place that offers that does it
    here. The index the files were found in may be an hour behind the disk, so both are looked at right before each
    move, and the one that stays right after it. A row here has the file's id, path, size, mtime and hash."""

    def __init__(self, c) -> None:
        self.c = c
        self._stop = ""                                         # why nothing more is moved for this request
        self._read: dict[tuple[str, int, int], str] = {}        # what _whole found, by path, size and date

    def _whole(self, row) -> str:
        """The checksum of all of a file, which is read once for a request."""
        with open(os.path.join(config.DATA_ROOT, row["path"]), "rb") as f:
            st = os.fstat(f.fileno())
            key = (row["path"], st.st_size, st.st_mtime_ns)
            if key not in self._read:
                self._read[key] = hashlib.file_digest(f, "blake2b").hexdigest()
        return self._read[key]

    def _why_not(self, r, k, bad: set[int]) -> str:
        """Why the file `r` can't be set aside for `k`. Empty when it can."""
        gone = "the one that would stay isn't on the disk as OneNAS last saw it, so this one stays"
        if not on_disk(k) or not _opens(k):
            return gone
        if k["id"] in bad:
            return "the bit-rot check found that the one that would stay may be damaged, so this one stays. Settle that under Status first"
        # The checksum of a big file is of its start, its middle and its end alone (extract.file_hash)
        if r["hash"] and r["hash"] == k["hash"] and (r["size"] or 0) > extract.FULL_HASH_LIMIT:
            try:
                same = self._whole(r) == self._whole(k)
            except OSError as e:
                return f"it couldn't be compared with the one that would stay ({e.strerror or e}), so it stays"
            if not same:
                return "it isn't the same all the way through as the one that would stay, so it stays"
            as_listed(r)                # reading them can take minutes
            if not on_disk(k):
                return gone
        return ""

    def move(self, r, kept) -> str:
        """Move the file `r` to the Trash while one of the files `kept` stays. Where it is now. Raises MoveError
        when it isn't done, in words for the person who asked."""
        if self._stop:
            raise organize.MoveError(self._stop)
        as_known(self.c, r)
        if _one_file(r, kept):
            raise organize.MoveError("it isn't a second copy but the very same file as the one that would stay, reached in another way, so it stays")
        bad, why = damaged(self.c, *kept), ""
        for k in kept:
            no = self._why_not(r, k, bad)
            if not no:
                return self._go(r, k)
            why = why or no
        raise organize.MoveError(why)

    def move_alone(self, r, others) -> str:
        """Move the file `r` to the Trash for what it is (an old installer), whatever else is like it. `others` are the
        files with its checksum that nobody asked for. Only when one of them is this very file, reached in another
        way, it stays: it would be gone from there too. Where it is now, or MoveError, as in move."""
        as_listed(r)
        there = [k for k in others if _opens(k)]
        if not there:
            return organize.quarantine(self.c, r["id"])
        if self._stop:
            raise organize.MoveError(self._stop)
        # When it's a second name for a file (a hard link) the other name does stay, which the look after the move sees
        if os.stat(os.path.join(config.DATA_ROOT, r["path"])).st_nlink < 2 and (k := next((k for k in there if _one_file(r, [k])), None)):
            raise organize.MoveError(f"it's the very same file as {k['path']}, reached in another way, and that one wasn't ticked, so it stays. Tick both to clear it")
        return self._go(r, there[0])

    def _go(self, r, k) -> str:
        """Moves the file `r`, and sees that `k` is still there. When it went too, the two were one file and nothing
        told so beforehand: then it goes straight back, as if nothing had happened, and the rest of the request,
        which may well be more of the same, is left alone."""
        stuck = ""

        def look(final: str) -> None:
            nonlocal stuck
            if _opens(k):
                return
            self._stop = "left as it is, since one before it turned out to be the only one there is: files here can be reached in two ways"
            try:
                organize._move(final, r["path"])
            except (organize.MoveError, OSError) as e:
                stuck = getattr(e, "strerror", None) or str(e)
                return                  # and is written down like every move, so that it can be put back by hand
            raise organize.MoveError("the one that would stay was gone as soon as this one was moved, so it was put straight back. They may be one file, reached in two ways")
        final = organize.quarantine(self.c, r["id"], look)
        if stuck:
            raise organize.MoveError(f"the one that would stay was gone as soon as this one was moved, and it couldn't be put back ({stuck}). It's in the Trash: put it back from there")
        return final


def _hide(alias: str = "") -> str:
    from .. import sensitive
    return sensitive.sql(alias)


# ---------------------------------------------------------------- duplicates
def dupe_hashes(c) -> list[tuple[str, int, int]]:
    """(hash, copies, size) for each set of identical files, the most wasted space first. Read
    from items_hash_size_idx alone, without touching the table."""
    return [(r["hash"], r["n"], int(r["sz"])) for r in c.execute(
        """SELECT hash, count(*) AS n, max(size) AS sz FROM items WHERE hash IS NOT NULL AND size > 0
           GROUP BY hash HAVING count(*) > 1 ORDER BY (count(*) - 1) * max(size) DESC, hash""")]


def _never(c) -> str:
    """ " AND not in a folder the account that asks said never counts" (Duplicates' option: where the backups are,
    say), for a query that's run with values for its places."""
    from .. import prefs, similar
    return similar._excluded_sql(prefs.effective(c)["dupes.exclude"])


def _shown_sets(c) -> list[tuple[str, int, int]]:
    """dupe_hashes as the account that asks is shown them: made of the copies it may see, so not of those in somebody
    else's private folder, of the pictures it hides, of a file the bit-rot check found damaged, or of the ones in the
    folders it said never count. The pages are cut out of this list and the totals are its own: cut out of
    everybody's, a page could have nothing on it that the account is shown, with its own sets pages further on,
    under totals that weren't its own."""
    every = memo.get(c, "dupe-hashes", lambda: dupe_hashes(c))
    sc, sp = accounts.scope_sql()
    hide, never = _hide(), _never(c)
    bad = c.execute("SELECT count(*) AS n, coalesce(max(id), 0) AS last FROM integrity_issues WHERE resolved IS NULL").fetchone()
    if not (sc or hide or bad["n"] or never):
        return every                     # every copy counts: the list read from the index alone
    return memo.get(c, ("dupe-sets", sc, tuple(map(str, sp)), hide, bad["n"], bad["last"], never), lambda: [(r["hash"], r["n"], int(r["sz"])) for r in c.execute(
        f"""SELECT hash, count(*) AS n, max(size) AS sz FROM items WHERE hash = ANY(%s) AND size > 0{sc}{hide}{undamaged()}{never}
            GROUP BY hash HAVING count(*) > 1 ORDER BY (count(*) - 1) * max(size) DESC, hash""", [[h for h, _, _ in every], *sp])])


def counted(c) -> dict[str, int]:
    """How many extra copies the account that asks has in the sets it's shown, and what they take: the top line of
    Duplicates, and Analytics' figure that leads to it."""
    sets = _shown_sets(c)
    return {"files": sum(n - 1 for _, n, _ in sets), "bytes": sum((n - 1) * sz for _, n, sz in sets)}


@router.get("/api/duplicates")
def duplicates(limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0, le=100_000)):
    hide = _hide()                       # not the pictures an account hides: their names and folders are told here
    with conn() as c:
        dup = _shown_sets(c)
        page = dup[offset:offset + limit]
        files: dict[str, list] = {}
        if page:
            # nor the copies in the folders the account said never count: they're no part of its sets, or of the totals
            for r in c.execute(
                    f"""SELECT hash, json_agg(json_build_object('id', id, 'path', path, 'mtime', mtime, 'ext', ext,
                              'kind', kind) ORDER BY mtime) AS files
                       FROM items WHERE hash = ANY(%s) AND size > 0{hide}{undamaged()}{_never(c)} GROUP BY hash""", ([h for h, _, _ in page],)):
                files[r["hash"]] = r["files"]
        groups: list[dict[str, Any]] = [{"hash": h, "copies": n, "size": sz, "wasted": (n - 1) * sz, "files": files.get(h, [])}
                                        for h, n, sz in page]
        tot = {"groups": len(dup), "wasted": sum((n - 1) * sz for _, n, sz in dup)}
    if not accounts.is_owner():          # not another account's home folder
        for g in groups:
            g["files"] = accounts.visible(g["files"])
    for g in groups:                     # a set that isn't shown whole (to this account, or for a damaged file) counts what is shown
        if len(g["files"]) < g["copies"]:
            g["copies"], g["wasted"] = len(g["files"]), max(0, len(g["files"]) - 1) * g["size"]
    groups = [g for g in groups if len(g["files"]) > 1]         # and with one file left it's no set
    # trash_days: how long the Trash keeps a copy set aside here before it deletes it (0: until it's emptied by hand)
    return {"groups": groups, "total_groups": tot["groups"], "total_wasted": tot["wasted"], "trash_days": config.TRASH_DAYS}


def _copies(n: int) -> str:
    return f"{n:,} duplicate cop{'y' if n == 1 else 'ies'}"


@router.post("/api/duplicates/resolve")
def resolve_duplicates(request: Request, body: dict = Body(...)):
    """body: {keep_id, remove_ids}: extra copies go to _to_delete (undoable)."""
    keep = _id(body, "keep_id")
    remove = [i for i in _ids(body, "remove_ids", None) if i != keep]
    moved, failed = [], []
    with conn() as c:
        k = c.execute("SELECT id, path, hash, size, mtime FROM items WHERE id=%s", (keep,)).fetchone()
        seen = accounts.seen(c, [keep, *remove])
        if not k or not k["hash"] or keep not in seen:
            raise HTTPException(404, "keeper not found")
        if not on_disk(k):          # or its "extra" copies are all there is
            raise HTTPException(409, "The copy you're keeping isn't on the disk as OneNAS last saw it, so nothing was moved")
        if damaged(c, k):
            raise HTTPException(409, "The bit-rot check found that the copy you're keeping may be damaged, so nothing was moved. Settle that under Status first")
        failed += [{"id": i, "error": "not a copy of the kept file"} for i in remove if i not in seen]
        remove = [i for i in remove if i in seen]
        aside = Aside(c)
        for rid in remove:
            r = c.execute("SELECT id, path, hash, size, mtime FROM items WHERE id=%s", (rid,)).fetchone()
            if not r or r["hash"] != k["hash"]:
                failed.append({"id": rid, "error": "not a copy of the kept file"})
                continue
            try:
                moved.append(aside.move(r, [k]))
            except (organize.MoveError, OSError) as e:
                failed.append({"id": rid, "error": getattr(e, "strerror", None) or str(e)})
    if moved:
        activity.log("delete", f"Moved {_copies(len(moved))} to the Trash", request)
    return {"moved": moved, "failed": failed}


# ---------------------------------------------------------------- folders that are copies of each other
@router.get("/api/duplicates/folders")
def folder_pairs(limit: int = Query(40, ge=1, le=200)):
    """Pairs of folders holding the same files (a backup copied twice, a phone's photos imported
    into two places, the same files on two drives): how many they share, how much space that is,
    and whether one is entirely inside the other. Not the folders the account said never count (backups)."""
    from .. import prefs, similar
    from .search import PARENT
    with conn() as c:
        never = tuple(prefs.effective(c)["dupes.exclude"])
        hashes = [h for h, _, _ in memo.get(c, "dupe-hashes", lambda: dupe_hashes(c))]
        if not hashes:
            return {"pairs": []}
        sc, sp = accounts.scope_sql()
        hide = _hide()                   # pictures the account hides don't count, here or in the folders' totals
        rows = memo.get(c, ("dupe-folders", sc, tuple(map(str, sp)), hide, never, limit), lambda: [dict(r) for r in c.execute(f"""
            WITH f AS (SELECT hash, {PARENT} AS folder, max(size) AS size FROM items
                       WHERE hash = ANY(%s) AND size > 0{sc}{hide}{undamaged()}{similar._excluded_sql(never)} GROUP BY 1, 2)
            SELECT a.folder AS a, b.folder AS b, count(*) AS files, sum(a.size)::bigint AS bytes
            FROM f a JOIN f b ON a.hash = b.hash AND a.folder < b.folder
            GROUP BY 1, 2 ORDER BY 4 DESC LIMIT %s""", [hashes, *sp, limit])])
        out = []
        for r in rows:
            n = {k: c.execute(f"SELECT count(*) AS n FROM items WHERE {PARENT} = %s{hide}", (r[k],)).fetchone()["n"] for k in ("a", "b")}
            out.append({**r, "a_files": n["a"], "b_files": n["b"],
                        "a_inside_b": r["files"] >= n["a"], "b_inside_a": r["files"] >= n["b"]})
    return {"pairs": out}


@router.post("/api/duplicates/folders/resolve")
def resolve_folder(request: Request, body: dict = Body(...)):
    """{keep, remove}: the files in `remove` that `keep` also has go to _to_delete (undoable).
    Files only `remove` has stay where they are."""
    from .search import PARENT
    def folder(v):        # "" is the top of the NAS folder
        return "" if not (v or "").strip("/") else organize.safe_rel(v, exact=True)
    keep, rem = folder(body.get("keep")), folder(body.get("remove"))
    if keep is None or rem is None or keep == rem:
        raise HTTPException(400, "Pick two different folders")
    for f in (keep, rem):
        if f and not accounts.in_scope(f + "/x"):          # the files right in it are what moves
            raise HTTPException(404, "not found")
    moved, failed = [], []
    with conn() as c:
        # each file that would go, with its copies in the folder that stays: it goes while one of them is there
        # (a picture the account hides isn't its to set aside, or to be told the name of; nor does it count as the
        # copy of one the account is shown, as it doesn't in the lists). Not the empty files, which the lists leave
        # out too: they all have the one checksum, whatever they're called and are for.
        hide = _hide("r.") + _hide("k.")
        goes: dict[int, tuple[Any, list[dict[str, Any]]]] = {}
        for r in c.execute(f"""SELECT r.id, r.path, r.size, r.mtime, r.hash, k.id AS k_id, k.path AS k_path, k.size AS k_size, k.mtime AS k_mtime FROM items r
                               JOIN items k ON k.hash = r.hash AND k.size > 0 AND {PARENT.replace('path', 'k.path')} = %s
                               WHERE {PARENT.replace('path', 'r.path')} = %s AND r.hash IS NOT NULL AND r.size > 0{hide}
                               ORDER BY r.id""", (keep, rem)):
            goes.setdefault(r["id"], (r, []))[1].append({"hash": r["hash"], **{x: r["k_" + x] for x in ("id", "path", "size", "mtime")}})
        aside = Aside(c)
        for r, kept in goes.values():
            try:
                moved.append(aside.move(r, kept))
            except (organize.MoveError, OSError) as e:
                failed.append({"id": r["id"], "error": getattr(e, "strerror", None) or str(e)})
    if moved:
        activity.log("delete", f"Moved {_copies(len(moved))} from {rem or 'the top'} to the Trash", request)
    return {"moved": moved, "failed": failed}
