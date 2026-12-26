"""The Library: movies, TV shows, books and audiobooks, from the files already on the NAS.

Which files count is decided by the folder they're in (Movies, TV Shows, Books, Audiobooks and
similar names, or the folders chosen in Settings) and by type (.epub, .cbz and .m4b anywhere).
Titles come from the file and folder names, from .nfo files (Kodi and Jellyfin write them), and from
the details inside e-books and audio. Covers come from pictures beside the file, inside it, or a
frame of the video. With a free themoviedb.org key, movies and shows also get posters and
descriptions from there: only the title and year are sent.

How far each person got is their own (library_progress). Playing is in player.py.
"""
from __future__ import annotations

import hashlib
import html
import json
import logging
import mimetypes
import os
import posixpath
import re
import time
import zipfile
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote, unquote

import requests
from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import FileResponse, Response

from . import accounts, config, db, dvd, formats, sensitive, tasks

log = logging.getLogger("onenas.library")
router = APIRouter()
BATCH = 40
CACHE = os.path.join(config.env("CACHE_DIR", "/cache"), "posters")
BOOK_EXT = {".epub", ".mobi", ".azw3", ".azw", ".cbz", ".cbr", ".fb2", ".pdf"}
BOOK_ANYWHERE = {".epub", ".mobi", ".azw3", ".azw", ".cbz", ".cbr", ".fb2"}
KINDS = ("movie", "episode", "book", "audiobook")

FOLDERS = {"movie": r"movies?|films?|my movies", "episode": r"tv|tv[ _-]?shows?|shows|series|television|anime",
           "book": r"books?|e-?books|comics?|manga|kindle", "audiobook": r"audio[ _-]?books?"}


def _under(kind: str) -> tuple[str, list[Any]]:
    """SQL for "in one of this kind's folders": the chosen ones, or any folder with a usual name."""
    chosen = {"movie": config.MOVIE_FOLDERS, "episode": config.TV_FOLDERS, "book": config.BOOK_FOLDERS, "audiobook": config.AUDIOBOOK_FOLDERS}[kind]
    if chosen:
        return "(" + " OR ".join(["i.path LIKE %s"] * len(chosen)) + ")", [
            f.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%" for f in chosen]
    return "i.path ~* %s", [rf"(^|/)({FOLDERS[kind]})/"]


def _where() -> tuple[str, list[Any]]:
    """SQL for every file that belongs in the Library, with its kind as `want`."""
    mv, a = _under("movie")
    tv, b = _under("episode")
    bk, c = _under("book")
    ab, d = _under("audiobook")
    video, audio = sorted(formats.VIDEO_EXT), sorted(formats.AUDIO_EXT)
    # of a DVD's pieces only the first is listed, for all of them: a movie is its biggest title set, but episodes may each have their own
    return (f"""CASE WHEN {dvd.IS_PART} AND NOT ({dvd.IS_FIRST} AND {tv} OR {dvd.IS_MAIN}) THEN NULL
                     WHEN i.ext = ANY(%s) AND {ab} THEN 'audiobook' WHEN i.ext = '.m4b' THEN 'audiobook'
                     WHEN i.ext = ANY(%s) AND {tv} THEN 'episode' WHEN i.ext = ANY(%s) AND {mv} THEN 'movie'
                     WHEN i.ext = ANY(%s) THEN 'book' WHEN i.ext = '.pdf' AND {bk} THEN 'book' END""",
            [*b, audio, *d, video, *b, video, *a, sorted(BOOK_ANYWHERE), *c])


def is_audiobook(path: str) -> bool:
    """_where()'s rule for one path: an .m4b anywhere, or any audio in one of the audiobook folders."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".m4b":
        return True
    if ext not in formats.AUDIO_EXT:
        return False
    if config.AUDIOBOOK_FOLDERS:
        return any(path.startswith(f + "/") for f in config.AUDIOBOOK_FOLDERS)
    return re.search(rf"(^|/)({FOLDERS['audiobook']})/", path, re.I) is not None


# ---------------------------------------------------------------- names -> titles
JUNK = re.compile(r"\b(2160p|1080p|1080i|720p|576p|480p|4k|uhd|hdr10?\+?|dv|dolby|blu-?ray|bdrip|brrip|web-?dl|web-?rip|webrip|hdtv|dvdrip|dvd|remux|x26[45]|h\.?26[45]|"
                  r"hevc|avc|xvid|divx|aac|ac3|dts|ddp?5?|truehd|atmos|10bit|8bit|proper|repack|extended|unrated|directors?\.?cut|remastered|multi|dubbed|subbed|imax)\b.*$", re.I)
EPISODE = re.compile(r"(?:^|[ ._\-\[(])s(\d{1,2})[ ._-]?e(\d{1,3})(?:[ ._-]?e?(\d{1,3}))?(?=\D|$)|(?:^|[ ._-])(\d{1,2})x(\d{2,3})(?=\D|$)", re.I)
SEASON = re.compile(r"^(?:season|series|staffel|s)[ ._-]?(\d{1,2})$|^(specials?)$", re.I)
SAMPLE = re.compile(r"(^|[ ._-])(sample|trailer|featurette|behind.the.scenes|deleted.scenes?|extras?)([ ._-]|$)", re.I)


def tidy(s: str) -> str:
    s = re.sub(r"\[[^\]]*\]|\{[^}]*\}", " ", s)
    s = JUNK.sub("", s.replace("_", " ") if " " in s or "_" in s else s.replace(".", " "))
    s = re.sub(r"[._]+(?=\S)", " ", s) if " " not in s.strip() else s
    return re.sub(r"\s+", " ", s).strip(" -.([") or ""


def title_year(name: str) -> tuple[str, int | None]:
    """'The.Movie.2010.1080p.BluRay' -> ('The Movie', 2010)"""
    this = datetime.now().year + 1
    found = [m for m in re.finditer(r"(?:^|[ ._(\[])((?:19|20)\d{2})(?=$|[ ._)\]])", name) if 1900 <= int(m.group(1)) <= this and m.start(1) > 0]
    if found:
        m = found[-1]
        t = tidy(name[:m.start(1)])
        if t:
            return t, int(m.group(1))
    return tidy(name) or name, None


def parse_video(path: str, kind: str) -> dict[str, Any]:
    stem, folder = os.path.splitext(posixpath.basename(path))[0], posixpath.dirname(path)
    if disc := dvd.PIECE.fullmatch(posixpath.basename(path)):          # the folder says what it is
        stem, folder = f"Title {disc.group(1)}", dvd.top(folder)
    parts = folder.split("/") if folder else []
    parent = parts[-1] if parts else ""
    if kind == "movie":
        t, y = title_year(stem)
        generic = bool(re.search(FOLDERS["movie"], parent, re.I)) or not parent
        if not generic:
            pt, py = title_year(parent)
            if (py and not y) or len(t) < 2 or re.fullmatch(r"(movie|video|film|vts[ _\d]*|title[ _\d]*|\d+)", t, re.I):
                t, y = pt, py
        return {"title": t, "year": y, "grp": f"{t.lower()}|{y or ''}"}
    m = EPISODE.search(stem)
    season = episode = None
    show = ""
    title = ""
    if m:
        season, episode = (int(m.group(1)), int(m.group(2))) if m.group(1) else (int(m.group(4)), int(m.group(5)))
        show = tidy(stem[:m.start()])
        title = tidy(stem[m.end():])
    s = SEASON.match(parent)
    if s:
        if season is None:
            season = 0 if s.group(2) else int(s.group(1))
        up = parts[-2] if len(parts) > 1 else ""
        if up and not re.fullmatch(FOLDERS["episode"], up, re.I):
            show = up
    elif parent and not re.fullmatch(FOLDERS["episode"], parent, re.I) and (not show or not m):
        show = parent
    if episode is None:
        n = re.match(r"\D{0,8}?(\d{1,3})(?=\D|$)", stem)
        if n:
            episode = int(n.group(1))
            title = tidy(stem[n.end():])
        else:
            title = tidy(stem)
    show, y = title_year(show or stem)
    return {"title": title or (f"Episode {episode}" if episode is not None else stem), "year": y, "series": show, "season": season if season is not None else 1,
            "episode": episode, "grp": show.lower()}


# ---------------------------------------------------------------- .nfo files and pictures beside the file
def _tag(x: str, name: str) -> str:
    m = re.search(rf"<{name}(?:\s[^>]*)?>(.*?)</{name}>", x, re.S | re.I)
    v = html.unescape(re.sub(r"<!\[CDATA\[(.*?)\]\]>", r"\1", m.group(1), flags=re.S)).strip() if m else ""
    return "" if "<" in v and name != "plot" else re.sub(r"<[^>]+>", "", v)


def nfo(full: str) -> dict[str, Any]:
    try:
        if os.path.getsize(full) > 1_000_000:
            return {}
        with open(full, encoding="utf-8", errors="replace") as f:
            x = f.read()
    except OSError:
        return {}
    out: dict[str, Any] = {}
    if t := _tag(x, "title"):
        out["title"] = t[:200]
    if t := _tag(x, "showtitle"):
        out["series"] = t[:200]
    if (y := _tag(x, "year") or (_tag(x, "premiered") or _tag(x, "aired"))[:4]) and y.isdigit():
        out["year"] = int(y)
    if t := _tag(x, "plot"):
        out["overview"] = t[:4000]
    g = [html.unescape(v).strip() for v in re.findall(r"<genre>([^<]{1,60})</genre>", x, re.I)]
    if g:
        out["genres"] = list(dict.fromkeys(p.strip() for v in g for p in re.split(r"[/,|]", v) if p.strip()))[:8]
    for tag in ("userrating", "rating", "value"):
        try:
            v = float(_tag(x, tag))
            if 0 < v <= 10:
                out["rating"] = v
                break
        except ValueError:
            pass
    return out


PICS = (".jpg", ".jpeg", ".png", ".webp")


def _pic(folder: str, *names: str) -> str | None:
    """A picture beside the file by one of these names, as a path inside OneNAS."""
    full = os.path.join(config.DATA_ROOT, folder)
    try:
        have = {n.lower(): n for n in os.listdir(full)}
    except OSError:
        return None
    for n in names:
        for e in PICS:
            if (n + e).lower() in have:
                return "nas:" + posixpath.join(folder, have[(n + e).lower()])
    return None


# ---------------------------------------------------------------- sorting files into the Library (worker)
def _todo_sql() -> tuple[str, list[Any]]:
    k, p = _where()
    return f"""FROM (SELECT i.id, i.path, i.name, i.ext, i.mtime, i.added_at, i.meta, i.status, i.title AS doc_title, {k} AS want FROM items i) i
               LEFT JOIN library l ON l.item_id = i.id""", p


# files that have been read (their length and tags are known) and are new here, moved or changed
TODO = """i.want IS NOT NULL AND i.status <> 'new'
          AND (l.item_id IS NULL OR l.path <> i.path OR l.kind <> i.want OR l.mtime IS DISTINCT FROM i.mtime)"""


def left(conn) -> int:
    f, p = _todo_sql()
    return conn.execute(f"SELECT count(*) AS n {f} WHERE {TODO}", p).fetchone()["n"]


_swept = 0.0


def next_batch(conn) -> int:
    global _swept
    if not config.LIBRARY_MENU:
        return 0
    f, p = _todo_sql()
    if time.time() - _swept > 600:          # files that were moved out, or whose folder isn't one of these any more
        _swept = time.time()
        conn.execute(f"DELETE FROM library WHERE item_id IN (SELECT l.item_id {f} WHERE l.item_id IS NOT NULL AND i.want IS NULL)", p)
    from . import scanner
    rows = conn.execute(f"SELECT i.* {f} WHERE {TODO}{scanner.reachable_sql(conn, 'i.')} ORDER BY i.id LIMIT %s",
                        [*p, BATCH]).fetchall()
    for r in rows:
        tasks.note(r["path"])
        try:
            d = describe(r)
        except Exception as e:
            log.info("library: %s: %s", r["path"], e)
            d = {"title": os.path.splitext(r["name"])[0], "grp": r["path"]}
        if SAMPLE.search(os.path.splitext(r["name"])[0]) and r["want"] in ("movie", "episode"):
            d["grp"] = ""                    # a trailer or a sample: known, but not listed
        conn.execute("""INSERT INTO library (item_id, kind, path, mtime, title, year, series, season, episode, author, grp, overview, genres, rating, duration, cover)
                        VALUES (%(id)s, %(want)s, %(path)s, %(mtime)s, %(title)s, %(year)s, %(series)s, %(season)s, %(episode)s, %(author)s, %(grp)s,
                                %(overview)s, %(genres)s, %(rating)s, %(duration)s, %(cover)s)
                        ON CONFLICT (item_id) DO UPDATE SET kind = EXCLUDED.kind, path = EXCLUDED.path, mtime = EXCLUDED.mtime, title = EXCLUDED.title,
                          year = EXCLUDED.year, series = EXCLUDED.series, season = EXCLUDED.season, episode = EXCLUDED.episode, author = EXCLUDED.author,
                          grp = EXCLUDED.grp, overview = coalesce(EXCLUDED.overview, library.overview), genres = EXCLUDED.genres,
                          rating = coalesce(EXCLUDED.rating, library.rating), duration = EXCLUDED.duration, cover = coalesce(EXCLUDED.cover, library.cover)""",
                     {**{k: None for k in ("year", "series", "season", "episode", "author", "overview", "rating", "duration", "cover")}, "genres": [], **r, **d})
    if rows:
        return len(rows)
    return look_up(conn)


def _secs(meta: dict[str, Any]) -> float | None:
    v = str((meta or {}).get("Length") or "")
    if re.fullmatch(r"(\d+:)?\d+:\d{2}", v):
        n = 0
        for x in v.split(":"):
            n = n * 60 + int(x)
        return float(n)
    return None


def describe(r: dict[str, Any]) -> dict[str, Any]:
    path, meta = r["path"], r["meta"] or {}
    folder, stem = posixpath.dirname(path), os.path.splitext(r["name"])[0]
    if dvd.is_part(r["name"]):
        folder = dvd.top(folder)
    base = posixpath.basename(folder)
    full = lambda *a: os.path.join(config.DATA_ROOT, *a)
    if r["want"] in ("movie", "episode"):
        d = parse_video(path, r["want"])
        d["duration"] = dvd.length(path) or _secs(meta)
        own = nfo(full(folder, stem + ".nfo"))
        if r["want"] == "movie":
            alone = not re.fullmatch(FOLDERS["movie"], base, re.I)
            own = own or (nfo(full(folder, "movie.nfo")) if alone else {})
            d.update({k: v for k, v in own.items() if k != "series"})
            d["grp"] = f"{d['title'].lower()}|{d.get('year') or ''}"
            d["cover"] = _pic(folder, stem + "-poster", stem, *(["poster", "folder", "cover", "movie"] if alone else []))
        else:
            in_season = bool(SEASON.match(base))
            top = posixpath.dirname(folder) if in_season else folder
            show = nfo(full(top, "tvshow.nfo"))
            if t := (own.get("series") or show.get("title")):
                d["series"], d["grp"] = t, t.lower()
            d["year"] = show.get("year") or d.get("year")
            d["genres"] = show.get("genres") or []
            d.update({k: own[k] for k in ("title", "overview", "rating") if k in own})
            if re.fullmatch(FOLDERS["episode"], posixpath.basename(top), re.I):
                d["cover"] = None
            else:
                d["cover"] = _pic(top, "poster", "folder", "cover", "show")
        return d
    if r["want"] == "book":
        d = {"title": meta.get("Title") or r["doc_title"] or "", "author": meta.get("Author"), "year": None}
        m = re.match(r"(.+?) - (.+)", tidy(stem) if " " not in stem else re.sub(r"\s*\[[^\]]*\]", "", stem))
        comic = r["ext"] in (".cbz", ".cbr")
        if not d["title"] or r["ext"] not in (".epub",):
            t, y = title_year(m.group(2) if m and not comic else stem)
            d["title"], d["year"] = t, y
            if m and not comic:
                d["author"] = d["author"] or m.group(1).strip()
        if comic:
            n = re.search(r"(?:#|\bv(?:ol)?\.? ?|\bch?\.? ?|[ _-])(\d{1,4})(?:\D*$)", stem, re.I)
            if not re.fullmatch(FOLDERS["book"], base, re.I) and base:
                d["series"], d["episode"] = base, int(n.group(1)) if n else None
        elif not d["author"] and base and not re.fullmatch(FOLDERS["book"], base, re.I):
            d["author"] = base
        if (pub := str(meta.get("Published") or "")[:4]).isdigit():
            d["year"] = int(pub)
        d["grp"] = f"{r['id']}"
        d["cover"] = _pic(folder, stem) or (_pic(folder, "cover") if len(os.listdir(full(folder))) < 8 else None)
        return d
    # audiobooks: one file, or a folder of them
    single = r["ext"] == ".m4b" or re.fullmatch(FOLDERS["audiobook"], base, re.I)
    disc = re.fullmatch(r"(?:cd|disc|disk|part)[ ._-]?(\d{1,3})", base, re.I)
    top = posixpath.dirname(folder) if disc and not single else folder
    name = stem if single else posixpath.basename(top)
    author = meta.get("Album artist") or meta.get("Artist")
    m = re.match(r"(.+?) - (.+)", name)
    book = meta.get("Album") or (m.group(2) if m else name)
    if not author:
        up = posixpath.basename(posixpath.dirname(top))
        author = m.group(1) if m else (up if up and not re.search(FOLDERS["audiobook"], up, re.I) and not single else None)
    n = re.match(r"\d+", str(meta.get("Track") or "")) or re.search(r"\d+", stem)
    dn = int(disc.group(1)) if disc else int(re.match(r"\d+", str(meta.get("Disc") or "") or "1").group(0) if re.match(r"\d+", str(meta.get("Disc") or "")) else 1)   # type: ignore[union-attr]
    return {"title": meta.get("Title") or tidy(stem) or stem, "series": tidy(str(book)) or str(book), "author": author, "season": dn,
            "episode": int(n.group(0)) if n and len(n.group(0)) < 6 else None, "duration": _secs(meta),
            "grp": path if single else top, "cover": _pic(top, "cover", "folder", posixpath.basename(top)),
            "year": int(str(meta.get("Year"))[:4]) if str(meta.get("Year") or "")[:4].isdigit() else None}


# ---------------------------------------------------------------- themoviedb.org (only with a key)
API = "https://api.themoviedb.org/3"
IMG = "https://image.tmdb.org/t/p/w500"


class Refused(requests.HTTPError):
    """themoviedb.org doesn't know the key. (A poster that isn't there is an HTTPError too, and says nothing of the key.)"""


def _tmdb(path: str, **q: Any) -> dict[str, Any]:
    key = config.TMDB_KEY
    h = {"Authorization": f"Bearer {key}"} if len(key) > 40 else {}
    r = requests.get(API + path, params={**q, **({} if h else {"api_key": key})}, headers=h, timeout=15)
    if r.status_code in (401, 403):
        raise Refused(f"{r.status_code} from themoviedb.org", response=r)
    r.raise_for_status()
    return r.json()


def test_key() -> str | None:
    try:
        _tmdb("/configuration")
        return None
    except requests.HTTPError as e:
        return "themoviedb.org didn't accept that key" if isinstance(e, Refused) else "themoviedb.org didn't answer as expected"
    except requests.RequestException:
        return "Couldn't reach themoviedb.org"


# Why nothing came at the last try, for the Library's first page: in the log alone, a key that themoviedb.org refuses was
# a Library whose posters and descriptions never come, and nobody told why.
SAID = "tmdb_said"
LATER = "so posters and descriptions wait. It's asked again within half an hour."


def _mark(key: str) -> str:
    """Which key a sentence is about, without keeping the key a second time."""
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def _why(e: Exception) -> str:
    if isinstance(e, (Refused, UnicodeError)):          # UnicodeError: a long key goes in a header, which takes plain letters only
        return "themoviedb.org didn't accept the key in Settings → Photos & media → Movies & books, so no posters or descriptions come from it."
    if isinstance(e, requests.HTTPError):
        return "themoviedb.org didn't answer as expected, " + LATER
    return "themoviedb.org couldn't be reached, " + LATER


def said(conn) -> str | None:
    """What the Library tells the owner while themoviedb.org gives nothing. Nothing once the key is another one, or gone."""
    try:
        was = json.loads(db.get_state(conn, SAID) or "null")
    except ValueError:
        return None
    if not isinstance(was, dict) or not config.TMDB_KEY or was.get("key") != _mark(config.TMDB_KEY):
        return None
    return str(was.get("said") or "") or None


_genres: dict[str, dict[int, str]] = {}
_wait_until = 0.0
_wait_key = ""                  # the key that has to wait: another one, just saved in Settings, is tried at once


def look_up(conn, n: int = 5) -> int:
    global _wait_until, _wait_key
    if not config.TMDB_KEY or (time.time() < _wait_until and _wait_key == config.TMDB_KEY):
        return 0
    rows = conn.execute("""SELECT kind, grp, min(coalesce(series, title)) AS title, min(title) AS movie, max(year) AS year FROM library
                           WHERE kind IN ('movie', 'episode') AND grp <> '' AND looked_up IS NULL GROUP BY kind, grp ORDER BY max(added_at) DESC LIMIT %s""", (n,)).fetchall()
    key = config.TMDB_KEY
    for r in rows:
        tv = r["kind"] == "episode"
        what, name = ("tv", r["title"]) if tv else ("movie", r["movie"])
        tasks.note(name)
        try:
            got: list[dict[str, Any]] = []
            for year in dict.fromkeys((r["year"], None)):
                q: dict[str, Any] = {"query": name}
                if year:
                    q["first_air_date_year" if tv else "year"] = year
                got = _tmdb(f"/search/{what}", **q).get("results") or []
                if got:
                    break
            if what not in _genres:
                _genres[what] = {g["id"]: g["name"] for g in _tmdb(f"/genre/{what}/list").get("genres") or []}
            hit = _best(got, name, r["year"])
            cover = None
            if hit and hit.get("poster_path"):
                cover = f"tmdb-{what}-{int(hit['id'])}.jpg"
                if not os.path.exists(os.path.join(CACHE, cover)):
                    os.makedirs(CACHE, exist_ok=True)
                    img = requests.get(IMG + str(hit["poster_path"]), timeout=30)
                    if img.status_code in (404, 410):
                        cover = None        # named, but not there any more. That's about this film alone: stopping here kept all those after it waiting for good
                    else:
                        img.raise_for_status()
                        with open(os.path.join(CACHE, cover + ".tmp"), "wb") as f:
                            f.write(img.content)
                        os.replace(os.path.join(CACHE, cover + ".tmp"), os.path.join(CACHE, cover))
            if hit:
                gs = [_genres[what][g] for g in hit.get("genre_ids") or [] if g in _genres[what]]
                y = str(hit.get("release_date") or hit.get("first_air_date") or "")[:4]
                conn.execute("""UPDATE library SET looked_up = now(), cover = coalesce(cover, %s), genres = CASE WHEN genres = '{}' THEN %s ELSE genres END,
                                  year = coalesce(year, %s), rating = CASE WHEN kind = 'movie' THEN coalesce(rating, %s) ELSE rating END,
                                  overview = CASE WHEN kind = 'movie' THEN coalesce(overview, %s) ELSE overview END WHERE kind = %s AND grp = %s""",
                             (cover, gs, int(y) if y.isdigit() else None, hit.get("vote_average") or None, hit.get("overview") or None, r["kind"], r["grp"]))
                if tv and hit.get("overview"):
                    db.set_state(conn, f"show:{r['grp']}"[:300], json.dumps({"overview": hit["overview"], "rating": hit.get("vote_average")}))
            else:
                conn.execute("UPDATE library SET looked_up = now() WHERE kind = %s AND grp = %s", (r["kind"], r["grp"]))
        except (requests.RequestException, UnicodeError) as e:    # UnicodeError: a long key goes in a header, which takes plain letters only
            log.info("themoviedb.org: %s", type(e).__name__)      # its message can hold the address, with the key in it
            _wait_until, _wait_key = time.time() + 1800, key
            db.set_state(conn, SAID, json.dumps({"key": _mark(key), "said": _why(e)}))
            return 0
    db.set_state(conn, SAID, None)          # it answered, or nothing waits for it: there's nothing to tell
    return len(rows)


def _best(got: list[dict[str, Any]], name: str, year: int | None) -> dict[str, Any] | None:
    norm = lambda s: re.sub(r"\W+", "", str(s or "").lower())
    for g in got[:8]:
        names = {norm(g.get(k)) for k in ("title", "name", "original_title", "original_name")}
        y = str(g.get("release_date") or g.get("first_air_date") or "")[:4]
        if norm(name) in names and (not year or not y.isdigit() or abs(int(y) - year) <= 1):
            return g
    return got[0] if got and year and str(got[0].get("release_date") or got[0].get("first_air_date") or "")[:4] == str(year) else None


# ---------------------------------------------------------------- the API
def me() -> str:
    u = accounts.current()
    return "owner" if u["role"] == "owner" else f"user:{u['id']}"


def _scope() -> tuple[str, list[Any]]:
    sc, sp = accounts.scope_sql("i.path")
    return sc + sensitive.sql("i."), sp


def _marked(c, ids: list[int], show: bool = False) -> set[int]:
    """Of these files, those whose picture here is marked sensitive: the file is, or the cover beside it. (show: each
    stands for its whole show, whose poster is no more sensitive for one episode that is.)"""
    own = "i.sensitive AND l.cover IS NULL" if show else "i.sensitive"
    return {r["item_id"] for r in c.execute(f"""SELECT l.item_id FROM library l JOIN items i ON i.id = l.item_id
                                                LEFT JOIN items p ON l.cover LIKE 'nas:%%' AND p.path = substr(l.cover, 5)
                                                WHERE l.item_id = ANY(%s) AND (p.sensitive OR {own})""", (ids,))}


CARD = """l.grp, min(l.item_id) FILTER (WHERE l.cover IS NOT NULL) AS with_cover, (array_agg(l.item_id ORDER BY l.season, l.episode, i.path))[1] AS id,
          max(l.year) AS year, max(l.author) AS author, max(l.rating) AS rating, max(l.added_at) AS added, count(*)::int AS n,
          count(*) FILTER (WHERE p.done)::int AS seen, sum(l.duration) AS duration"""


def _cards(c, kind: str, q: str = "", genre: str = "", sort: str = "title", limit: int = 5000, grp: str | None = None) -> list[dict[str, Any]]:
    sc, sp = _scope()
    name = "min(l.title)" if kind in ("movie", "book") else "min(l.series)"
    w, args = "", []
    if q:
        w += " AND (l.title ILIKE %s OR l.series ILIKE %s OR l.author ILIKE %s)"
        args += ["%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"] * 3
    if genre:
        w += " AND %s = ANY(l.genres)"
        args.append(genre)
    if grp is not None:
        w += " AND l.grp = %s"
        args.append(grp)
    order = {"title": "regexp_replace(lower(t.title), '^(the|a|an) ', '')", "added": "t.added DESC", "year": "t.year DESC NULLS LAST, lower(t.title)",
             "rating": "t.rating DESC NULLS LAST, lower(t.title)", "author": "lower(t.author) NULLS LAST, lower(t.title)"}[sort]
    rows = c.execute(f"""SELECT * FROM (SELECT {name} AS title, {CARD} FROM library l JOIN items i ON i.id = l.item_id
                                        LEFT JOIN library_progress p ON p.item_id = l.item_id AND p.who = %s
                                        WHERE l.kind = %s AND l.grp <> '' {sc}{w} GROUP BY l.grp) t ORDER BY {order} LIMIT %s""",
                     [me(), kind, *sp, *args, limit]).fetchall()
    for r in rows:
        r["cover"] = r.pop("with_cover") or r["id"]
    marked = _marked(c, [r["cover"] for r in rows], show=kind == "episode")
    for r in rows:
        r["sensitive"] = r["cover"] in marked          # for the page, to blur it for an account that blurs those
        r["added"] = r["added"].isoformat() if r["added"] else None
        r["kind"] = "show" if kind == "episode" else kind
    return rows


KIND = {"movies": "movie", "shows": "episode", "books": "book", "audiobooks": "audiobook"}


@router.get("/api/library")
def front():
    """The first page: what you're in the middle of, what's new, and how many of each."""
    sc, sp = _scope()
    with db.connect() as c:
        counts = {r["kind"]: r["n"] for r in c.execute(f"""SELECT l.kind, count(DISTINCT l.grp) AS n FROM library l JOIN items i ON i.id = l.item_id
                                                          WHERE l.grp <> '' {sc} GROUP BY l.kind""", sp)}
        going = _continue(c)
        new = {k: _cards(c, v, sort="added", limit=14) for k, v in KIND.items() if counts.get(v)}
        waiting_ = left(c) if accounts.runs_it() else 0
        lying = 0
        if accounts.runs_it():
            from . import films
            lying = sum(f["n"] for f in films.found(c, accounts.view_sql(c, "s.from_path", "s.to_path", "i.path")))
        why = said(c) if accounts.runs_it() else None      # the key is the owner's to put right
    return {"counts": {k: int(counts.get(v, 0)) for k, v in KIND.items()}, "going": going, "recent": new, "waiting": waiting_, "found": lying, "tmdb": bool(config.TMDB_KEY),
            **({"tmdb_said": why} if why else {})}


def _continue(c) -> list[dict[str, Any]]:
    sc, sp = _scope()
    rows = c.execute(f"""SELECT l.item_id AS id, l.kind, l.grp, l.title, l.series, l.season, l.episode, l.author, l.year, p.position, coalesce(p.duration, l.duration) AS duration,
                                p.place, p.done, p.updated_at
                         FROM (SELECT DISTINCT ON (l2.kind, l2.grp) p2.* FROM library_progress p2 JOIN library l2 ON l2.item_id = p2.item_id
                               WHERE p2.who = %s ORDER BY l2.kind, l2.grp, p2.updated_at DESC) p
                         JOIN library l ON l.item_id = p.item_id JOIN items i ON i.id = l.item_id
                         WHERE l.grp <> '' {sc} ORDER BY p.updated_at DESC LIMIT 60""", [me(), *sp]).fetchall()
    out = []
    for r in rows:
        if r["done"]:
            nxt = _next(c, r["id"]) if r["kind"] in ("episode", "audiobook") else None
            if not nxt:
                continue
            r.update(nxt)
        elif not r["position"]:
            continue
        r.pop("done", None)
        r["updated_at"] = r["updated_at"].isoformat()
        r["episode"] = float(r["episode"]) if r["episode"] is not None else None
        out.append(r)
        if len(out) >= 16:
            break
    marked = _marked(c, [r["id"] for r in out])
    return [{**r, "sensitive": r["id"] in marked} for r in out]


def _next(c, item_id: int) -> dict[str, Any] | None:
    """The next episode (or file of an audiobook) after this one that hasn't been finished."""
    sc, sp = _scope()
    rows = c.execute(f"""SELECT l.item_id AS id, l.title, l.season, l.episode, coalesce(p.position, 0) AS position, coalesce(p.duration, l.duration) AS duration,
                                coalesce(p.done, false) AS done
                         FROM library l JOIN items i ON i.id = l.item_id LEFT JOIN library_progress p ON p.item_id = l.item_id AND p.who = %s
                         WHERE (l.kind, l.grp) = (SELECT kind, grp FROM library WHERE item_id = %s) {sc}
                         ORDER BY (l.season = 0), l.season, l.episode NULLS LAST, i.path""", [me(), item_id, *sp]).fetchall()
    at = next((k for k, r in enumerate(rows) if r["id"] == item_id), len(rows))
    for r in rows[at + 1:]:
        if not r.pop("done"):
            return r
    return None


@router.get("/api/library/{tab}/list")
def listing(tab: str, q: str = Query("", max_length=100), genre: str = Query("", max_length=60), sort: str = Query("title", pattern="^(title|added|year|rating|author)$")):
    if tab not in KIND:
        raise HTTPException(404)
    sc, sp = _scope()
    with db.connect() as c:
        rows = _cards(c, KIND[tab], q.strip(), genre, sort)
        genres = [r["g"] for r in c.execute(f"""SELECT unnest(l.genres) AS g, count(DISTINCT l.grp) AS n FROM library l JOIN items i ON i.id = l.item_id
                                               WHERE l.kind = %s AND l.grp <> '' {sc} GROUP BY 1 ORDER BY 2 DESC LIMIT 30""", [KIND[tab], *sp])]
    return {"items": rows, "genres": genres}


@router.get("/api/library/{tab}/one")
def one(tab: str, id: int = Query(...)):
    """One movie, show, book or audiobook, with its files (episodes in order)."""
    if tab not in KIND:
        raise HTTPException(404)
    sc, sp = _scope()
    with db.connect() as c:
        g = c.execute(f"SELECT l.grp FROM library l JOIN items i ON i.id = l.item_id WHERE l.item_id = %s AND l.kind = %s {sc}", [id, KIND[tab], *sp]).fetchone()
        if not g:
            raise HTTPException(404, "That isn't in Movies & books any more")
        card = _cards(c, KIND[tab], grp=g["grp"])
        files = c.execute(f"""SELECT l.item_id AS id, l.title, l.season, l.episode::real AS episode, l.duration, l.overview, l.rating, i.name, i.path, i.ext, i.size, i.meta->>'Resolution' AS resolution,
                                     coalesce(p.position, 0) AS position, coalesce(p.done, false) AS done, coalesce(p.place, '') AS place, p.updated_at,
                                     coalesce(i.sensitive, false) AS sensitive
                              FROM library l JOIN items i ON i.id = l.item_id LEFT JOIN library_progress p ON p.item_id = l.item_id AND p.who = %s
                              WHERE l.kind = %s AND l.grp = %s {sc} ORDER BY (l.season = 0), l.season, l.episode NULLS LAST, i.path""",
                          [me(), KIND[tab], g["grp"], *sp]).fetchall()
        genres = c.execute(f"""SELECT l.genres FROM library l JOIN items i ON i.id = l.item_id WHERE l.kind = %s AND l.grp = %s {sc}
                               ORDER BY cardinality(l.genres) DESC LIMIT 1""", [KIND[tab], g["grp"], *sp]).fetchone()
        show: dict[str, Any] = {}
        if tab == "shows" and files:
            d = posixpath.dirname(files[0]["path"])
            d = posixpath.dirname(d) if SEASON.match(posixpath.basename(d)) else d
            show = nfo(os.path.join(config.DATA_ROOT, d, "tvshow.nfo")) or json.loads(db.get_state(c, f"show:{g['grp']}"[:300]) or "{}")
        # where to carry on: the one last touched if it isn't finished, else the next one
        touched = [f for f in files if f["updated_at"]]
        latest = max(touched, key=lambda f: f["updated_at"]) if touched else None
        nxt = files[0]["id"] if files else None
        if latest:
            if latest["done"]:
                n = _next(c, latest["id"])
                nxt = n["id"] if n else files[0]["id"]
            else:
                nxt = latest["id"]
    for f in files:
        f["updated_at"] = f["updated_at"].isoformat() if f["updated_at"] else None
    overview = (files[0]["overview"] if files and tab in ("movies", "books") else None) or show.get("overview")
    return {**(card[0] if card else {}), "genres": genres["genres"] if genres else [], "overview": overview, "rating": card[0]["rating"] if card and card[0]["rating"] else show.get("rating"),
            "files": files, "next": nxt}


def _file(c, item_id: int) -> dict[str, Any]:
    sc, sp = _scope()
    r = c.execute(f"""SELECT i.id, i.path, i.name, i.ext, i.mtime, i.kind, i.size, i.title, l.cover, l.kind AS lib FROM items i LEFT JOIN library l ON l.item_id = i.id
                      WHERE i.id = %s {sc}""", [item_id, *sp]).fetchone()
    if not r:
        raise HTTPException(404, "no such file")
    return r


@router.get("/api/library/cover/{item_id}")
def cover(item_id: int):
    from . import thumbs
    with db.connect() as c:
        it = _file(c, item_id)
        v = it["cover"] or ""
        # the cover beside it is a picture of its own: it may be marked sensitive though this file isn't
        pic = c.execute("SELECT id FROM items WHERE path = %s", (v[4:],)).fetchone() if v.startswith("nas:") else None
        if pic:
            sensitive.check_item(c, pic["id"])
    out = None
    if v.startswith("nas:"):
        full = os.path.join(config.DATA_ROOT, v[4:])
        if os.path.isfile(full):
            st = os.stat(full)
            out = thumbs.get({"id": f"cover{item_id}", "path": v[4:], "ext": os.path.splitext(full)[1].lower(), "kind": "image", "title": None, "text": None,
                              "mtime": datetime.fromtimestamp(st.st_mtime, timezone.utc)})
    elif re.fullmatch(r"tmdb-(movie|tv)-\d+\.jpg", v):
        p = os.path.join(CACHE, v)
        out = p if os.path.isfile(p) else None
    if not out:
        out = thumbs.get({**it, "text": None})
    if not out:
        raise HTTPException(404)
    return FileResponse(out, media_type=thumbs.media_type(out), headers={"Cache-Control": "private, max-age=86400"})


def how_far(body: dict[str, Any]) -> tuple[float, float | None]:
    """Where somebody is in a film, a recording or a book, and how long that is, as the apps send them. 400 for what
    isn't a number that can be kept: 1e999 is one to whoever sends it and infinity here, and a list with that in it
    can't be sent to anybody. The database doesn't take 1e300 or 1e-300 either."""
    try:
        pos, dur = float(body.get("position") or 0), float(body.get("duration") or 0)
    except (TypeError, ValueError, OverflowError):      # OverflowError: a whole number of hundreds of digits
        raise HTTPException(400, "bad position")
    if not (abs(pos) < 1e9 and abs(dur) < 1e9):         # as for a settings file's: no recording is thirty years long
        raise HTTPException(400, "bad position")
    return round(pos, 6), round(dur, 6) or None


@router.put("/api/library/progress/{item_id}")
def set_progress(item_id: int, body: dict = Body(...)):
    """{position, duration, place} while playing or reading; {done: true|false} to mark it; {forget: true}."""
    pos, dur = how_far(body)
    with db.connect() as c:
        it = _file(c, item_id)
        if body.get("forget"):
            c.execute("DELETE FROM library_progress WHERE who = %s AND item_id = %s", (me(), item_id))
            return {"done": False}
        if "done" in body:
            done = bool(body["done"])
            pos = 0.0
        elif it["lib"] == "book":
            # An EPUB's place is a share of its text, and its last screen is seldom the very end of it. A PDF's or a
            # comic's is its page over its pages, and 1 on the last: by 99.5 % one of 400 pages was read on its 399th.
            done = pos >= (0.995 if (it["ext"] or "").lower() == ".epub" else 1.0)
        else:
            # finished a little before the end, where the credits run (2% for a movie, seconds for a track)
            done = bool(dur and pos >= dur - min(180.0, max(5.0, dur * (0.04 if it["lib"] != "audiobook" else 0.005))))
        c.execute("""INSERT INTO library_progress (who, item_id, position, duration, place, done) VALUES (%s, %s, %s, %s, %s, %s)
                     ON CONFLICT (who, item_id) DO UPDATE SET position = EXCLUDED.position, duration = coalesce(EXCLUDED.duration, library_progress.duration),
                       place = EXCLUDED.place, done = EXCLUDED.done, updated_at = now()""",
                  (me(), item_id, 0.0 if done else max(0.0, pos), dur, str(body.get("place") or "")[:300], done))
        nxt = _next(c, item_id) if done and it["lib"] in ("episode", "audiobook") else None
    return {"done": done, "next": nxt}


@router.post("/api/library/seen")
def mark_all(body: dict = Body(...)):
    """Mark a whole show, season or audiobook as finished (or not)."""
    ids = [int(x) for x in body.get("ids") or [] if str(x).isdigit()][:5000]
    done = bool(body.get("done"))
    sc, sp = _scope()
    with db.connect() as c:
        ok = [r["id"] for r in c.execute(f"SELECT i.id FROM items i JOIN library l ON l.item_id = i.id WHERE i.id = ANY(%s) {sc}", [ids, *sp])]
        if done:
            c.execute("""INSERT INTO library_progress (who, item_id, done) SELECT %s, unnest(%s::bigint[]), true
                         ON CONFLICT (who, item_id) DO UPDATE SET done = true, position = 0, updated_at = now()""", (me(), ok))
        else:
            c.execute("DELETE FROM library_progress WHERE who = %s AND item_id = ANY(%s)", (me(), ok))
    return {"ok": True}


# ---------------------------------------------------------------- reading: EPUB and comics
MAX_PART = 40 * 1024 * 1024


def _zip(it: dict[str, Any], *ext: str) -> zipfile.ZipFile:
    if (it["ext"] or "") not in ext:
        raise HTTPException(400, "That can't be read here")
    try:
        return zipfile.ZipFile(os.path.join(config.DATA_ROOT, it["path"]))
    except (OSError, zipfile.BadZipFile):
        raise HTTPException(400, "That book couldn't be opened; it may be damaged")


def _read(z: zipfile.ZipFile, name: str) -> bytes:
    i = z.getinfo(name)
    if i.file_size > MAX_PART:
        raise HTTPException(413, "That part of the book is too big")
    return z.read(name)


@router.get("/api/library/epub/{item_id}")
def epub(item_id: int):
    """Its chapters in reading order, and the table of contents."""
    with db.connect() as c:
        it = _file(c, item_id)
    with _zip(it, ".epub") as z:
        try:
            m = re.search(rb'full-path="([^"]+)"', _read(z, "META-INF/container.xml"))
            opf_name = unquote(m.group(1).decode()) if m else ""
            opf = _read(z, opf_name).decode("utf-8", "ignore")
        except (KeyError, AttributeError):
            raise HTTPException(400, "That book couldn't be opened; it may be damaged")
        base = posixpath.dirname(opf_name)
        at = lambda href, b=base: posixpath.normpath(posixpath.join(b, unquote(html.unescape(href.split("#")[0]))))
        man, ncx, nav = {}, None, None
        for t in re.findall(r"<(?:opf:)?item\b[^>]*>", opf):
            a = dict(re.findall(r'([\w:-]+)\s*=\s*"([^"]*)"', t))
            if a.get("id") and a.get("href"):
                man[a["id"]] = at(a["href"])
                if a.get("media-type") == "application/x-dtbncx+xml":
                    ncx = man[a["id"]]
                if "nav" in a.get("properties", "").split():
                    nav = man[a["id"]]
        names = set(z.namelist())
        spine = [man[i] for i in re.findall(r'<(?:opf:)?itemref\b[^>]*idref="([^"]+)"', opf) if man.get(i) in names]
        toc: list[dict[str, Any]] = []
        try:
            if nav:
                x = _read(z, nav).decode("utf-8", "ignore")
                x = (re.search(r'<nav[^>]*epub:type="toc"[^>]*>(.*?)</nav>', x, re.S) or re.search(r"<nav[^>]*>(.*?)</nav>", x, re.S) or [x, x])[1]
                for href, label in re.findall(r'<a\b[^>]*href="([^"]+)"[^>]*>(.*?)</a>', x, re.S):
                    toc.append({"label": " ".join(html.unescape(re.sub(r"<[^>]+>", " ", label)).split())[:160], "href": at(href, posixpath.dirname(nav))})
            elif ncx:
                x = _read(z, ncx).decode("utf-8", "ignore")
                for label, href in re.findall(r"<navLabel>\s*<text>(.*?)</text>\s*</navLabel>\s*<content[^>]*src=\"([^\"]+)\"", x, re.S):
                    toc.append({"label": html.unescape(label).strip()[:160], "href": at(href, posixpath.dirname(ncx))})
        except KeyError:
            pass
        sizes = [z.getinfo(s).file_size for s in spine]
    index = {s: i for i, s in enumerate(spine)}
    return {"id": item_id, "title": it["title"] or os.path.splitext(it["name"])[0], "chapters": [f"/api/library/epub/{item_id}/part/{quote(s)}" for s in spine], "sizes": sizes,
            "toc": [{"label": t["label"], "chapter": index[t["href"]]} for t in toc if t["href"] in index and t["label"]][:500]}


READER_CSS = """html{-webkit-text-size-adjust:100%}body{max-width:40em;margin:0 auto!important;padding:28px 22px 90px!important;line-height:1.65;font-size:var(--fs,18px);
background:var(--bg,#fff)!important;color:var(--fg,#1c1c1e)!important;font-family:var(--ff,Georgia,serif);overflow-wrap:break-word}
body *{color:inherit!important;background-color:transparent!important;max-width:100%}img,svg,image{max-width:100%!important;height:auto}a{text-decoration:underline}
p,li,div,span,blockquote{font-size:inherit!important;line-height:inherit!important;font-family:inherit!important}"""


@router.get("/api/library/epub/{item_id}/part/{name:path}")
def epub_part(item_id: int, name: str):
    """One file from inside the book. It may hold anything, so scripts, forms and other sites are off."""
    with db.connect() as c:
        it = _file(c, item_id)
    with _zip(it, ".epub") as z:
        try:
            data = _read(z, name)
        except KeyError:
            raise HTTPException(404)
    ext = os.path.splitext(name)[1].lower()
    mt = {".xhtml": "text/html", ".html": "text/html", ".htm": "text/html", ".css": "text/css", ".svg": "image/svg+xml", ".otf": "font/otf", ".ttf": "font/ttf",
          ".woff": "font/woff", ".woff2": "font/woff2"}.get(ext) or mimetypes.guess_type(name)[0] or "application/octet-stream"
    if mt == "text/html":
        t = data.decode("utf-8", "ignore")
        t = re.sub(r"^\s*<\?xml[^>]*\?>|<!DOCTYPE[^>]*>", "", t, flags=re.I)
        t = re.sub(r"<(script|title|iframe|a|div|span|p|i|b|em|strong)\b([^<>]*)/>", r"<\1\2></\1>", t)     # fine in XHTML, not in HTML
        t = re.sub(r"<script\b.*?</script>", "", t, flags=re.S | re.I)
        t = re.sub(r"""(<a\b[^>]*?)\shref\s*=\s*(["'])\s*(?:[a-z][a-z0-9+.-]*:|//)[^"']*\2""", r"\1", t, flags=re.I)      # links out of the book
        css = f"<style>{READER_CSS}</style></head>"
        t = re.sub(r"</head>", lambda _: css, t, count=1, flags=re.I) if re.search(r"</head>", t, re.I) else f"<head>{css}" + t
        data = ("<!doctype html>" + t).encode()
        mt = "text/html; charset=utf-8"
    elif not mt.startswith(("text/css", "image/", "font/", "audio/", "video/")):
        raise HTTPException(404)
    return Response(data, media_type=mt, headers={
        "Content-Security-Policy": "sandbox allow-same-origin; default-src 'none'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; font-src 'self' data:; media-src 'self'; frame-ancestors 'self'",
        "X-Frame-Options": "SAMEORIGIN", "Cache-Control": "private, max-age=3600"})


def _comic_pages(z: zipfile.ZipFile) -> list[str]:
    num = lambda s: [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", s)]
    return sorted((n for n in z.namelist() if os.path.splitext(n)[1].lower() in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif") and not n.startswith("__MACOSX")
                   and not posixpath.basename(n).startswith(".")), key=num)


@router.get("/api/library/comic/{item_id}")
def comic(item_id: int):
    with db.connect() as c:
        it = _file(c, item_id)
    with _zip(it, ".cbz") as z:
        return {"id": item_id, "title": it["title"] or os.path.splitext(it["name"])[0], "pages": len(_comic_pages(z))}


@router.get("/api/library/comic/{item_id}/{n}")
def comic_page(item_id: int, n: int):
    with db.connect() as c:
        it = _file(c, item_id)
    with _zip(it, ".cbz") as z:
        pages = _comic_pages(z)
        if not 0 <= n < len(pages):
            raise HTTPException(404)
        data = _read(z, pages[n])
    # Sent as what its ending says, which is what made it a page (_comic_pages). Asked of the whole name, "aa:x.svg?2.jpg"
    # is an address to mimetypes, and a picture that can hold scripts (delivery.shown).
    kind = mimetypes.guess_type("x" + os.path.splitext(pages[n])[1])[0] or "image/jpeg"
    return Response(data, media_type=kind, headers={"Cache-Control": "private, max-age=3600"})
