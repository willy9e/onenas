"""Helpers the API's route files share: a database connection, item columns, and search filters."""
import logging
import math
import os
import posixpath
import re
from contextlib import contextmanager
from datetime import date, datetime, timedelta

from fastapi import HTTPException

from .. import accounts, db, organize, spell

log = logging.getLogger("onenas.api")



@contextmanager
def conn():
    c = db.connect()
    try:
        yield c
    finally:
        c.close()


ITEM_COLS = ("id, path, name, ext, kind, size, mtime, summary, category, tags, "
             "status, hash, locked, title, doc_type, correspondent, amount, doc_date, expires, ocr_source, sensitive")
DETAIL_FIELDS = ("title", "doc_type", "correspondent", "amount", "doc_date", "expires")

SORTS = {
    "added": "id DESC",
    "newest": "mtime DESC NULLS LAST",
    "oldest": "mtime ASC NULLS LAST",
    "largest": "size DESC NULLS LAST",
    "smallest": "size ASC NULLS LAST",
    "name": "lower(name) ASC",
}


def _csv(v, names=False):
    """The values of a list filter, which arrive with commas between them. A sender or a tag can hold a
    comma of its own ("Acme, Inc."), so in a list of those (`names`) a comma with a space after it is
    part of the name and only a bare comma parts two: the way the apps join them and read them back.
    A long name is cut to fit when it's kept, and what's left can end in a space or a comma, so names
    are looked up just as they came, and a comma with nothing after it is part of the one before it.
    A comma with nothing on either side is no name, and a list of those asks for nothing."""
    if names:
        return [x for x in re.split(r",(?![ ,]|$)", v or "") if x.replace(",", " ").strip()]
    return [x.strip() for x in (v or "").split(",") if x.strip()]


def _day(f, k):
    """The day a search asks from or to. One that can't be read is refused by its name: it was a crash. So was a
    time of day sixteen hours or more from Greenwich, or off it by a part of a second (+05:00:00.5), which Python
    reads and the database doesn't."""
    try:
        day = datetime.fromisoformat(str(f[k]).strip())
        off = day.utcoffset() or timedelta()
        if abs(off) >= timedelta(hours=16) or off.microseconds:
            raise ValueError
    except ValueError:
        raise HTTPException(400, f"{k} isn't a date (YYYY-MM-DD)")
    return day


def _mb(f, k):
    """The size a search asks for, which comes in megabytes, as bytes. Refused the same way."""
    try:
        size = float(f[k]) * 1024 * 1024
    except ValueError:
        size = math.nan
    if not math.isfinite(size):
        raise HTTPException(400, f"{k} isn't a number of megabytes (like 0.5)")
    return int(size)


def _whole(v):
    """What a request sent where a row's number belongs, as that number, or None when it can't be one: a word,
    a part of one (1.5), yes or no, or more than a number in the database can be. Digits sent as text count,
    as they always did."""
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        return None
    try:
        n = int(v)
    except (ValueError, OverflowError):
        return None
    if not isinstance(v, str) and n != v:
        return None
    return n if -2 ** 63 <= n < 2 ** 63 else None


def _ids(body, k, most=5000, what="file numbers"):
    """The numbers a request lists under `k`: its first `most`, or all of them. Nothing sent is none. Anything
    that isn't a list of numbers is refused by its name: it was a bare "Internal Server Error", and a 1.5 or
    a "true" among them was taken for file 1."""
    v = body.get(k) or []
    out = [_whole(i) for i in v[:most]] if isinstance(v, list) else [None]
    if None in out:
        raise HTTPException(400, f"“{k}” is a list of {what}")
    return out


def _id(body, k, what="a file's number", none=0):
    """The one number a request gives under `k` (`none` when it gives none), refused the same way."""
    n = _whole(body.get(k) or none)
    if n is None:
        raise HTTPException(400, f"“{k}” is {what}")
    return n


def _like_prefix(p):
    return p.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%"


def _like_within(q):
    """The pattern for a name with what was typed in it, each sign taken as it stands. A % or a _ stood for
    "anything" there, so a search for % found every file by its name, and one for a_b found axb as well."""
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def build_where(f, skip=()):
    """Filters -> (sql, params). `skip` leaves out one facet's own filter."""
    sql, params = [], []
    if f.get("kind") and "kind" not in skip:
        sql.append("kind = ANY(%s)"); params.append(_csv(f["kind"]))
    if f.get("category") and "category" not in skip:
        cats = _csv(f["category"])
        if "__none__" in cats:
            sql.append("(category IS NULL OR category = ANY(%s))")
        else:
            sql.append("category = ANY(%s)")
        params.append([c for c in cats if c != "__none__"])
    if f.get("tag") and "tag" not in skip:
        sql.append("tags @> %s::text[]"); params.append(_csv(f["tag"], names=True))
    if f.get("doc_type") and "doc_type" not in skip:
        sql.append("doc_type = ANY(%s)"); params.append(_csv(f["doc_type"]))
    if f.get("correspondent") and "correspondent" not in skip:
        sql.append("correspondent = ANY(%s)"); params.append(_csv(f["correspondent"], names=True))
    if f.get("folder"):
        folder = organize.picked(f["folder"])
        if not folder and posixpath.normpath(f["folder"].replace("\\", "/").strip().lstrip("/")) != ".":
            sql.append("false")          # "..", "../x": not a place on the NAS, so nothing is in it ("/" and "." are all of it)
        if folder:
            sql.append("path LIKE %s"); params.append(_like_prefix(folder))
    if f.get("ext"):                # one ending or several, with the dot or without: "pdf", ".dmg,.iso"
        sql.append("ext = ANY(%s)"); params.append(["." + e.strip().lstrip(".").lower() for e in _csv(f["ext"])])
    if f.get("date_from"):
        sql.append("mtime >= %s"); params.append(_day(f, "date_from").isoformat())
    if f.get("date_to"):
        to = _day(f, "date_to")
        if to.date() < date.max:           # the last day there is has no day after it, and nothing is later
            sql.append("mtime < %s"); params.append((to + timedelta(days=1)).isoformat())
    if f.get("size_min"):
        sql.append("size >= %s"); params.append(_mb(f, "size_min"))
    if f.get("size_max"):
        sql.append("size <= %s"); params.append(_mb(f, "size_max"))
    if f.get("not_kind") and "not_kind" not in skip:
        sql.append("NOT (kind = ANY(%s))"); params.append(_csv(f["not_kind"]))
    if f.get("not_category") and "not_category" not in skip:
        sql.append("NOT (coalesce(category, '') = ANY(%s))"); params.append(_csv(f["not_category"]))
    if f.get("person"):          # photos with these people in them (faces.py)
        sql.append("id IN (SELECT item_id FROM faces WHERE person_id = ANY(%s) AND NOT rejected)")
        params.append([int(x) for x in _csv(f["person"]) if x.isdecimal()])          # not isdigit(): to that a ² is a digit, and int() can't read it
    if f.get("sensitive") == "only":
        sql.append("sensitive")
    if f.get("q") and f.get("_kw_filter"):
        sql.append("(tsv @@ websearch_to_tsquery('english', %s) OR meta_tsv @@ websearch_to_tsquery('english', %s) OR name ILIKE %s)")
        params += [f["q"], f["q"], _like_within(f["q"])]
    sc, sp = accounts.scope_sql()          # an account limited to some folders sees only those
    from .. import sensitive
    return ("".join(" AND " + s for s in sql)) + sc + sensitive.sql(), params + sp


def _no_nul(k, v):
    """What a search asks for under `k`, refused by that name with a NUL character in it: no text in the database
    can hold one, and asking it for one was a crash."""
    if isinstance(v, str) and "\x00" in v:
        raise HTTPException(400, f"{k} has a character in it that no text can hold (NUL)")
    return v


def _filters(**kw):
    return {k: _no_nul(k, v) for k, v in kw.items() if v not in (None, "")}


def _spellfix(c, q):
    """When nothing this account may see matches the words as typed, the query with typos fixed (or None). The words it's
    fixed with are everybody's: one that no file it may see has isn't offered, as that would tell what's in the others'."""
    seen, sp = build_where({})

    def hit(qq):
        # Three separate checks, each able to use its own index. (One "… OR … LIMIT 1" made the
        # planner read the whole table when nothing matched.) The name and details checks count
        # instead of stopping at the first: told it may stop at one, the planner guesses a table
        # scan finds one fast, and reads the whole table when there's none. Of the words there can be
        # very many: that check does stop at the first, but is planned as if it had to find them all.
        return c.execute(f"SELECT EXISTS (WITH m AS MATERIALIZED (SELECT 1 FROM items WHERE tsv @@ websearch_to_tsquery('english', %s){seen}) SELECT 1 FROM m) "
                         f"OR (SELECT count(*) > 0 FROM items WHERE name ILIKE %s{seen}) "
                         f"OR (SELECT count(*) > 0 FROM items WHERE meta_tsv @@ websearch_to_tsquery('english', %s){seen}) AS hit",
                         (qq, *sp, _like_within(qq), *sp, qq, *sp)).fetchone()["hit"]
    if hit(q):
        return None
    try:
        fixed = spell.correct(c, q)
    except Exception as e:   # never let spelling help break search
        log.info("spelling fix failed for %r: %s", q, e)
        return None
    return fixed if fixed and hit(fixed) else None   # the word list can hold words from deleted files


def _taken_sql(alias: str = "") -> str:
    """SQL for when a photo or video was taken: as the camera wrote it down, or else the date of its file."""
    when = f"{alias}meta->>'DateTimeOriginal'"
    return f"coalesce(CASE WHEN {when} ~ '^\\d{{4}}-\\d{{2}}-\\d{{2}}T' THEN ({when})::timestamp END, {alias}mtime::timestamp)"


LIVE_STILL = {".heic", ".heif", ".jpg", ".jpeg", ".avif"}
LIVE_MOTION = (".mov", ".MOV", ".mp4", ".MP4")


def _live_pairs(c, rows):
    """Mark photos that are Live Photos on the NAS: a still with a short video of the same name
    next to it (IMG_0068.HEIC + IMG_0068.MOV, the way iPhones export them)."""
    want: dict[str, list[dict]] = {}          # one video can be the half of two: the HEIC, and a JPEG made of it
    for r in rows:
        stem, ext = os.path.splitext(r.get("path") or "")
        if ext.lower() in LIVE_STILL:
            for e in LIVE_MOTION:
                want.setdefault(stem + e, []).append(r)
    if not want:
        return rows
    # It runs for some three seconds. One that's known to go on for ten or more isn't a photo's half: it's a film
    # beside its poster. Of two that would do, the phone's own .mov is taken, and everywhere the same one
    for m in c.execute("SELECT id, path, sensitive FROM items WHERE path = ANY(%s) AND (size IS NULL OR size < 50000000) "
                       "AND coalesce(meta->>'Length', '0:00') LIKE '0:0%%' ORDER BY lower(path), path", (list(want),)):
        for r in want[m["path"]]:
            if r.get("sensitive") or not m["sensitive"]:      # a video marked sensitive doesn't play from a photo that isn't
                r.setdefault("live_id", m["id"])
    return rows


def _live_halves(c, rows):
    """Which of these files are such a video, by their ids: the ones a photo next to them plays. The photo is
    looked for on the NAS and not among the rows: dated by the camera, it can be a long way from its video."""
    stems = {stem for stem, ext in (os.path.splitext(r["path"]) for r in rows) if ext in LIVE_MOTION}
    if not stems:
        return set()
    stills = c.execute("SELECT path, sensitive FROM items WHERE path = ANY(%s)",
                       ([s + e for s in stems for low in LIVE_STILL for e in (low, low.upper())],)).fetchall()
    return {r["live_id"] for r in _live_pairs(c, stills) if "live_id" in r}
