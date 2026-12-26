"""Movies and TV shows that lie anywhere on the NAS: found by their names, and suggested in Review for the folder the
Library looks in (library.py goes by folders called Movies, TV Shows and the like).

A name says it: "Heat (1995) [1080p]", "Thor.2011.1080p.BluRay.x264", "Fargo S01E02". So does the length, so that a clip
from a phone isn't taken for one, nor what a camera has signed. Backups, photo folders and folders with other things in them
are left as they are. A folder with one movie or show in it goes whole, with its subtitles and pictures, to Movies or TV Shows on
the same drive; a file that lies among others goes by itself, with its subtitles. Nothing moves before somebody says yes in
Review (organize._approve), and what was turned down or taken back isn't suggested again.
"""
from __future__ import annotations

import logging
import os
import posixpath
import re
import time
from collections import Counter
from typing import Any, Iterable

from . import accounts, config, db, dvd, extract, formats, library, organize, storage

log = logging.getLogger("onenas.films")
EVERY = 600                                  # seconds between two looks at all videos that aren't in the Library
MB = 1024 * 1024
KIND = {"movie": "movie", "show": "episode"}                        # as the Library calls them
USUAL = {"movie": "Movies", "show": "TV Shows"}
SUBTITLES = {".srt", ".sub", ".idx", ".ass", ".ssa", ".vtt", ".sup"}

# How releases are labelled. A resolution alone isn't one: programs for home videos write that too
RELEASE = re.compile(r"\b(blu-?ray|bd-?rip|br-?rip|web-?dl|web-?rip|hd-?rip|hdtv|dvd-?rip|remux|[xh]\.?26[45]|hevc|xvid|divx|dts|ac3|yts|yify|rarbg|etrg|tgx)\b", re.I)
SIZE = re.compile(r"\b(2160p|1080[pi]|720p|576p|480p|4k|uhd)\b", re.I)
YEAR = re.compile(r"[(\[](19|20)\d{2}[)\]]")
SEASON = re.compile(r"(?:^|[ ._-])(?:season[ ._-]?\d{1,2}|s\d{1,2}(?:e\d{1,3})?)(?=$|[ ._\-(\[])", re.I)
CODE = re.compile(r"(?:^|[ ._\-\[(])s\d{1,2}[ ._-]?e\d{1,3}(?=\D|$)", re.I)
OWN = re.compile(r"\b(wedding|birthday|party|holidays?|vacation|trip|recital|graduation|family|christening|ceremony|concert|lecture|meeting|recording|webinar|zoom)\b", re.I)
# What's a part of a movie's or a show's folder, never one by itself
PART = re.compile(r"(?:season|series|staffel|s|cd|dis[ck]|dvd|part)[ ._-]?\d{1,2}|video_ts|specials?|extras?|featurettes?|samples?|subs?|subtitles?|bonus|trailers?", re.I)
HOME_DVD = re.compile(r"\b(home|camcorder|christmas|xmas|baby|school|our|my)\b|\d{1,2}[-._]\d{1,2}[-._]\d{2,4}", re.I)
BACKUP = re.compile(r"back[ ._-]?ups?\b|time ?machine|^[@#]", re.I)
# Everything lands in these, so none of them is a movie's own
HEAPS = {"downloads", "download", "desktop", "inbox", "_inbox", "documents", "docs", "misc", "unsorted", "temp", "tmp", "new folder", "uploads", "to sort",
         "videos", "video", "media", "torrents", "complete", "completed", "stuff", "files", "shared", "public", "home"}

_next = 0.0


def _labelled(name: str) -> bool:
    return bool(RELEASE.search(name)) or bool(YEAR.search(name) and SIZE.search(name))


def what(r: dict[str, Any], folder: str) -> tuple[str, float] | None:
    """Is this video a movie or an episode, by its own name or by that of the folder that's its own, and how surely?"""
    meta = r["meta"] or {}
    if meta.get("Make") or meta.get("Model"):                       # a phone or a camera has signed it
        return None
    if "disc" in r:
        return _on_dvd(r, folder)
    stem = os.path.splitext(r["name"])[0]
    secs, size = library._secs(meta), r["size"] or 0
    lasts = lambda minutes, mb: secs >= minutes * 60 if secs is not None else size >= mb * MB
    names = [n for n in (stem, folder) if n]
    if CODE.search(stem):
        return ("show", 0.95) if lasts(5, 50) else None
    if lasts(5, 50) and SEASON.search(folder) and (library.EPISODE.search(stem) or re.match(r"\D{0,8}?\d{1,3}(?=\D|$)", stem)):
        return "show", 0.9
    if not lasts(40, 500):
        return None
    dated = [n for n in names if library.title_year(n)[1]]
    if any(RELEASE.search(n) for n in names) and dated:
        return "movie", 0.95
    if any(YEAR.search(n) and SIZE.search(n) for n in dated):
        return "movie", 0.93
    if lasts(60, 700):
        if any(RELEASE.search(n) for n in names):
            return "movie", 0.8
        if any(YEAR.search(n) for n in dated) and not any(OWN.search(n) for n in names):
            return "movie", 0.8
    return None


def _on_dvd(r: dict[str, Any], folder: str) -> tuple[str, float] | None:
    """The same for a copy of a DVD, which has no name but its folder's. People put their own videos on DVDs as well."""
    name = folder.split(" / ")[0]
    if not name or dvd.DISC.fullmatch(name):
        return None
    secs = r["secs"]
    lasts = lambda minutes, mb: secs >= minutes * 60 if secs else r["size"] >= mb * MB
    if SEASON.search(folder) and lasts(15, 500):
        return "show", 0.85
    if not lasts(60, 2000):
        return None
    if RELEASE.search(name) or YEAR.search(name) and not OWN.search(name):
        return "movie", 0.9
    return None if OWN.search(name) or HOME_DVD.search(name) else ("movie", 0.75)


def _discs(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A DVD's pieces as one: the first of its biggest title set, with the size and length of all of that, and which files are its."""
    out: list[dict[str, Any]] = []
    at: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        if dvd.is_part(r["name"]):
            at.setdefault(posixpath.dirname(r["path"]), []).append(r)
        else:
            out.append(r)
    for its in at.values():
        sets: dict[str, list[dict[str, Any]]] = {}
        for r in its:
            if m := dvd.PIECE.fullmatch(r["name"]):
                sets.setdefault(m.group(1), []).append(r)
        if not sets:
            continue
        main = max(sorted(sets.items()), key=lambda s: sum(r["size"] or 0 for r in s[1]))[1]
        first = next((r for r in main if dvd.PIECE.fullmatch(r["name"]).group(2) == "1"), None)       # type: ignore[union-attr]
        if first and first["want"] is None:                         # else the Library has it already
            out.append({**first, "size": sum(r["size"] or 0 for r in main), "disc": {r["id"] for r in its},
                        "secs": dvd.length(first["path"]) or sum(library._secs(r["meta"] or {}) or 0 for r in main)})
    return sorted(out, key=lambda r: r["path"])


def _left_alone(path: str) -> bool:
    """In a backup, among photos or in something of an app's: it stays where it is, whatever it's called."""
    return (extract.in_photo_folder(path) or config.in_library(path) or path.startswith(organize.QUARANTINE + "/")
            or any(BACKUP.search(p) and not _labelled(p) and not YEAR.search(p) for p in path.split("/")[:-1]))


def _base(path: str, drives: Iterable[str]) -> str:
    """The top of what it's on: a drive, somebody's private folder, or "" for the main folder. It stays on that."""
    if home := accounts.home_in(path):
        return home
    top = path.split("/")[0]
    return top if top in drives else ""


def _own_folder(path: str, base: str) -> str:
    """The folder that's this video's own, or its show's: "" when it lies in one for all sorts of things."""
    at = posixpath.dirname(path)
    while PART.fullmatch(posixpath.basename(at)) and (up := posixpath.dirname(at)) != base and up and posixpath.basename(up).lower() not in HEAPS:
        at = up
    return "" if at in ("", base) or posixpath.basename(at).lower() in HEAPS else at


def _whole(conn, folder: str, films: set[int], many: int) -> bool | None:
    """Can this folder go as it is? Not when there's more in it than movies and what comes with them (False). None: not
    all its videos have been read yet, so that can't be told. `films` are the files of its movies, `many` how many movies that is."""
    k, args = library._where()
    f = conn.execute(f"""SELECT count(*) AS n, count(*) FILTER (WHERE status = 'new' AND kind = 'video') AS unread,
                                count(*) FILTER (WHERE kind = ANY(%s)) AS papers, count(*) FILTER (WHERE kind = 'image') AS pictures,
                                coalesce(sum(size), 0) AS size, coalesce(sum(size) FILTER (WHERE id = ANY(%s)), 0) AS films,
                                count(*) FILTER (WHERE want IS NOT NULL) AS there
                         FROM (SELECT i.id, i.status, i.kind, i.size, {k} AS want FROM items i WHERE i.path LIKE %s) i""",
                     (["pdf", "document", "spreadsheet", "presentation", "email", "finance"], list(films), *args, organize._at_or_in(folder)[1])).fetchone()
    if f["unread"]:
        return None
    return (not f["there"] and f["papers"] <= 3 + 2 * many and f["pictures"] <= 20 + 5 * many
            and f["n"] <= 40 + 10 * len(films) and 10 * f["films"] >= 7 * f["size"])


def _goes_to(conn, kind: str, base: str) -> str | None:
    """The folder for movies or shows on that drive: one that's there already, else a new one. When folders were chosen in
    Settings only those count for the Library, so it has to be one of them."""
    chosen = {"movie": config.MOVIE_FOLDERS, "show": config.TV_FOLDERS}[kind]
    drives = {d["name"] for d in storage.configured(conn)}
    if chosen:
        return next((f for f in chosen if _base(f + "/x", drives) == base), None)
    usual = re.compile(library.FOLDERS[KIND[kind]], re.I)
    try:
        with os.scandir(os.path.join(config.DATA_ROOT, base)) as found:
            there = sorted(e.name for e in found if usual.fullmatch(e.name) and e.is_dir(follow_symlinks=False))
    except OSError:
        return None                          # the drive has gone just now
    if there:
        return posixpath.join(base, there[0])
    # Not at the top, but deeper: where most of what the Library has from there is
    at: Counter[str] = Counter()
    for r in conn.execute("SELECT path FROM library WHERE kind = %s AND path LIKE %s", (KIND[kind], organize._at_or_in(base)[1] if base else "%")):
        parts = r["path"].split("/")[:-1]
        if _base(r["path"], drives) == base and not _left_alone(r["path"]):
            if n := next((n for n, p in enumerate(parts) if usual.fullmatch(p)), None):
                at["/".join(parts[:n + 1])] += 1
    return at.most_common(1)[0][0] if at else posixpath.join(base, USUAL[kind])


class Asked:
    """What was suggested before: no folder or file comes up twice, whatever was said to it, and none that something waits for."""

    def __init__(self, conn):
        self.places = {r["from_path"] for r in conn.execute("SELECT from_path FROM suggestions WHERE found IS NOT NULL")}
        self.items = {r["item_id"] for r in conn.execute("SELECT item_id FROM suggestions WHERE status = 'pending'")}


def _suggest(conn, asked: Asked, item_id: int, was: str, to: str, kind: str, sure: float, folder: bool, reason: str) -> int:
    """One more in Review, unless this was decided before, or something waits for it already. How many it made: 0 or 1."""
    if sure < config.SUGGEST_MIN_CONFIDENCE or was == to or not organize.safe_rel(to) or not organize.allowed(conn, was, to):
        return 0
    if was in asked.places or item_id in asked.items:
        return 0
    asked.places.add(was)
    asked.items.add(item_id)
    conn.execute("INSERT INTO suggestions (item_id, from_path, to_path, reason, confidence, folder, found) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                 (item_id, was, to, reason, sure, folder, kind))
    return 1


def _title(path: str, kind: str) -> str:
    d = library.parse_video(path, KIND[kind])
    name = d["series"] if kind == "show" else f"{d['title']} ({d['year']})" if d["year"] else d["title"]
    return re.sub(r'[\\/:*?"<>|]+', " ", name).strip(" .") or "Unnamed"


def _loose(conn, asked: Asked, r: dict[str, Any], kind: str, sure: float, into: str) -> int:
    """A video that lies among other things: it goes into a folder of its own there, and its subtitles come along."""
    title = _title(r["path"], kind)
    dest, stem = posixpath.join(into, title), os.path.splitext(r["path"])[0]
    n = _suggest(conn, asked, r["id"], r["path"], posixpath.join(dest, r["name"]), kind, sure, False, f"Looks like a {kind}: {title}")
    if n:
        for s in conn.execute("SELECT id, path, name FROM items WHERE starts_with(path, %s) AND ext = ANY(%s)", (stem + ".", list(SUBTITLES))).fetchall():
            n += _suggest(conn, asked, s["id"], s["path"], posixpath.join(dest, s["name"]), kind, sure, False, f"Subtitles of {title}")
    return n


def forget_moved(conn) -> None:
    """A folder that was moved or renamed by hand meanwhile isn't where its suggestion says any more."""
    conn.execute("""DELETE FROM suggestions s USING items i WHERE i.id = s.item_id AND s.status = 'pending' AND s.folder
                    AND NOT starts_with(i.path, s.from_path || '/')""")


def next_batch(conn) -> int:
    """All videos outside the Library's folders, looked through once in a while. How many suggestions that made."""
    global _next
    if not (config.LIBRARY_MENU and config.MOVIES_ORGANIZE) or time.time() < _next:
        return 0
    _next = time.time() + EVERY
    from . import scanner
    forget_moved(conn)
    k, args = library._where()
    rows = conn.execute(f"""SELECT * FROM (SELECT i.id, i.path, i.name, i.size, i.meta, {k} AS want FROM items i
                                           WHERE i.kind = 'video' AND i.ext = ANY(%s) AND i.status <> 'new'{scanner.reachable_sql(conn, 'i.')}) i
                            WHERE want IS NULL OR name ILIKE 'VTS%%.vob' ORDER BY path""", [*args, sorted(formats.VIDEO_EXT)]).fetchall()
    drives = {d["name"] for d in storage.configured(conn)}
    folders: dict[str, list[tuple[dict[str, Any], str, float]]] = {}
    loose: list[tuple[dict[str, Any], str, float]] = []
    for r in _discs(rows):
        if _left_alone(r["path"]) or library.SAMPLE.search(os.path.splitext(r["name"])[0]):
            continue
        own = _own_folder(r["path"], _base(r["path"], drives))
        inner = posixpath.basename(posixpath.dirname(r["path"]))
        if it := what(r, f"{posixpath.basename(own)} / {inner}" if own and inner != posixpath.basename(own) else posixpath.basename(own)):
            if own:
                folders.setdefault(own, []).append((r, *it))
            elif "disc" not in r:
                loose.append((r, *it))
    asked = Asked(conn)
    into: dict[tuple[str, str], str | None] = {}

    def place(kind: str, path: str) -> str | None:
        key = kind, _base(path, drives)
        if key not in into:
            into[key] = _goes_to(conn, *key)
        return into[key]

    n = 0
    gone: list[str] = []                     # gone: folders that go whole, with what's in them
    for own, films in sorted(folders.items()):
        if any(own.startswith(g + "/") for g in gone):
            continue
        kind = "show" if any(k == "show" for _, k, _ in films) else "movie"
        inside = [f for o, fs in folders.items() if o == own or o.startswith(own + "/") for f in fs]
        whole = _whole(conn, own, {i for r, _, _ in inside for i in r.get("disc", (r["id"],))}, len(inside))
        if whole is None:                    # the next look will tell
            continue
        if not whole or len({k for _, k, _ in inside}) > 1:
            loose += [f for f in films if "disc" not in f[0]]              # a DVD's files stay together
            continue
        gone.append(own)
        if to := place(kind, own):
            first = max(films, key=lambda f: f[0]["size"] or 0)
            many = len(inside)
            said = f"{many} movies" if kind == "movie" and many > 1 else f"a {kind}" + (f", {many} episodes" if kind == "show" and many > 1 else "")
            if PART.fullmatch(posixpath.basename(own)):          # a season at the top of a drive: whose it is has to be said
                to = posixpath.join(to, _title(first[0]["path"], kind))
            n += _suggest(conn, asked, first[0]["id"], own, posixpath.join(to, posixpath.basename(own)), kind, min(s for _, _, s in inside), True,
                          f"Looks like {said}: {_title(first[0]['path'], kind)}. The whole folder goes")
    for r, kind, sure in loose:
        if to := place(kind, r["path"]):
            n += _loose(conn, asked, r, kind, sure, to)
    if n:
        log.info("found movies and shows outside the Library's folders: %d new suggestions in Review", n)
    return n


def found(conn, seen: tuple[str, list[Any]]) -> list[dict[str, Any]]:
    """What was found and waits in Review, by where it would go. `seen` leaves out what this account may not see."""
    return conn.execute(f"""SELECT s.found AS kind, regexp_replace(s.to_path, '/[^/]*$', '') AS "to", count(*) AS n, max(s.id) AS newest,
                                   (array_agg(regexp_replace(s.from_path, '^.*/', '') ORDER BY s.confidence DESC, s.from_path))[1:4] AS examples
                            FROM suggestions s JOIN items i ON i.id = s.item_id
                            WHERE s.status = 'pending' AND s.folder AND s.found IS NOT NULL{seen[0]}
                            GROUP BY 1, 2 ORDER BY n DESC, 2""", seen[1]).fetchall()
