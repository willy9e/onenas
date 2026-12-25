"""Music: albums, artists and songs from the tags in audio files, and where audio files should go.

Tagged music outside the music folder gets a filing suggestion like Music/Artist/Album/01 Title.mp3.
Audio with no tags at all (voice memos, recordings) goes to Audio/Recordings/<year>. Files already
inside the music folder, or in an app's library (iTunes, Music), are never moved, and neither is
what the Library lists as an audiobook: its author and title are tags like a song's. Like every
suggestion, nothing moves until it's approved in Review."""
import json
import os
import posixpath
import re
from contextlib import suppress

from fastapi import APIRouter, Body, HTTPException, Query

from . import accounts, config, db, formats, library, organize

router = APIRouter()
LIBRARY_HINTS = ("/itunes/", "/itunes media/", "/music/media.localized/", "/music library/", "/apple music/")
BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


def _part(s, n=120):
    s = BAD.sub("-", str(s or "")).strip(" .")
    s = re.sub(r"\s+", " ", s)
    return s[:n].rstrip(" .")


def _tag(meta, *keys):
    for k in keys:
        v = (meta or {}).get(k)
        if v and str(v).strip():
            return str(v).strip()
    return ""


def target(item, meta):
    """(folder, name, confidence, reason) for an audio file, or None when it should stay put."""
    path = item["path"]
    low = "/" + path.lower()
    music = (config.MUSIC_FOLDER or "Music").strip("/")
    if config.in_library(path) or any(h in low for h in LIBRARY_HINTS):
        return None
    from . import library
    if library.is_audiobook(path):
        return None                                   # the Library has it as an audiobook, where it is
    if low.startswith("/" + music.lower() + "/"):
        return None                                   # already in the music folder: it's yours to arrange
    ext = os.path.splitext(item["name"])[1]
    artist = _part(_tag(meta, "Album artist", "Artist"))
    album = _part(_tag(meta, "Album"))
    title = _part(_tag(meta, "Title"))
    track = re.match(r"\d+", _tag(meta, "Track"))
    if artist or album or title:
        if not artist and not album:
            return None                               # only a title: not enough to file by
        folder = posixpath.join(music, artist or "Unknown artist", album or "Singles")
        name = f"{int(track.group()):02d} {title}{ext}" if track and title else (f"{title}{ext}" if title else item["name"])
        what = ", ".join(x for x in (artist and f"artist {artist}", album and f"album {album}") if x)
        return folder, name, 0.95 if artist and album else 0.8, TAGS + what
    # no tags: a recording; file it by year
    rec = (config.RECORDINGS_FOLDER or "Audio/Recordings").strip("/")
    if low.startswith("/" + rec.lower() + "/"):
        return None
    year = item["mtime"].year if item.get("mtime") else None
    return (posixpath.join(rec, str(year)) if year else rec), item["name"], 0.75, UNTAGGED


TAGS, UNTAGGED = "Music, from the file's tags: ", "An audio recording with no music tags, filed by year"


def leave_audiobooks(conn) -> int:
    """Once per list of audiobook folders: the suggestions that were made for audiobooks before they were left
    alone (up to 0.23.14 each one was offered a place under Music) are taken out of Review. Only what still
    waits: nothing that was approved or turned down is touched."""
    from . import library
    sig = json.dumps(["audiobooks", sorted(config.AUDIOBOOK_FOLDERS)])
    if db.get_state(conn, "music_audiobooks") == sig:
        return 0
    where, args = library._where()
    n = 0
    for s in conn.execute(f"""SELECT s.id FROM suggestions s JOIN items i ON i.id = s.item_id
                              WHERE s.status = 'pending' AND (s.reason LIKE %s OR s.reason = %s) AND ({where}) = 'audiobook'""",
                          (TAGS + "%", UNTAGGED, *args)).fetchall():
        with suppress(organize.MoveError), organize._deciding(conn, s["id"]):         # one that's being approved at this moment is left to that
            n += conn.execute("DELETE FROM suggestions WHERE id = %s AND status = 'pending'", (s["id"],)).rowcount
    db.set_state(conn, "music_audiobooks", sig)
    return n


def suggest(conn, item, meta):
    """Add a Review suggestion for one audio file. Returns its id, or None."""
    if not config.MUSIC_ORGANIZE:
        return None
    t = target(item, meta)
    if not t:
        return None
    folder, name, conf, reason = t
    folder = organize.safe_rel(folder)
    if not folder:
        return None
    to = posixpath.join(folder, name)
    if to == item["path"]:
        return None
    if conn.execute("SELECT 1 FROM suggestions WHERE item_id=%s AND (status='pending' OR (status='rejected' AND to_path=%s))",
                    (item["id"], to)).fetchone():
        return None
    # The folders for music and for recordings are named by the owner, in Settings: everybody's audio may go there also
    # when that's in somebody's private folder. What is in a private folder stays in it.
    if not organize.allowed(conn, item["path"], to, named=accounts.home_in(item["path"]) is None):
        return None
    return conn.execute("INSERT INTO suggestions (item_id, from_path, to_path, reason, confidence) VALUES (%s, %s, %s, %s, %s) RETURNING id",
                        (item["id"], item["path"], to, reason, conf)).fetchone()["id"]


# Every list here ends with the account's own limits (accounts.scope_sql): an account never gets the
# audio in somebody else's home folder, not its name, its tags, its cover or a count that includes it.
AUDIO = "ext = ANY(%s)"
ART = "coalesce(nullif(meta->>'Album artist', ''), nullif(meta->>'Artist', ''), 'Unknown artist')"
ALB = "coalesce(nullif(meta->>'Album', ''), CASE WHEN coalesce(meta->>'Artist', '') = '' THEN 'Recordings' ELSE 'Singles' END)"


def _q(q):
    from . import prefs
    # Music's options: recordings and voice memos (no artist or album tags) are left out unless counted
    tags = "" if prefs.mine("music.recordings") else " AND (coalesce(meta->>'Artist', '') <> '' OR coalesce(meta->>'Album', '') <> '')"
    w, p = _q0(q)
    return tags + w, p


def _q0(q):
    q = (q or "").strip()[:100]
    if not q:
        return "", []
    like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    return (" AND (name ILIKE %s OR meta->>'Artist' ILIKE %s OR meta->>'Album artist' ILIKE %s OR meta->>'Album' ILIKE %s "
            "OR meta->>'Title' ILIKE %s OR meta->>'Genre' ILIKE %s)"), [like] * 6


@router.get("/api/music/albums")
def albums(q: str = Query("", max_length=100), artist: str = Query("", max_length=300)):
    w, p = _q(q)
    if artist:
        w += f" AND {ART} = %s"
        p.append(artist)
    sc, sp = accounts.scope_sql()
    with db.connect() as c:
        rows = c.execute(f"""SELECT {ART} AS artist, {ALB} AS album, count(*) AS n, max(meta->>'Year') AS year,
                                    (array_agg(id ORDER BY (substring(meta->>'Track' FROM '^[0-9]+'))::int NULLS LAST, name))[1] AS cover
                             FROM items WHERE {AUDIO}{w}{sc} GROUP BY 1, 2 ORDER BY 1, 2 LIMIT 2000""",
                         [sorted(formats.AUDIO_EXT), *p, *sp]).fetchall()
        # the line above the albums ("12 songs · 3 artists") is about the albums listed: the same search, artist and options
        total = c.execute(f"SELECT count(*) AS n, count(DISTINCT {ART}) AS artists FROM items WHERE {AUDIO}{w}{sc}",
                          [sorted(formats.AUDIO_EXT), *p, *sp]).fetchone()
    return {"albums": rows, "tracks": total["n"], "artists": total["artists"]}


@router.get("/api/music/artists")
def artists(q: str = Query("", max_length=100)):
    w, p = _q(q)
    sc, sp = accounts.scope_sql()
    with db.connect() as c:
        return c.execute(f"""SELECT {ART} AS artist, count(*) AS n, count(DISTINCT {ALB}) AS albums, min(id) AS cover
                             FROM items WHERE {AUDIO}{w}{sc} GROUP BY 1 ORDER BY 1 LIMIT 2000""",
                         [sorted(formats.AUDIO_EXT), *p, *sp]).fetchall()


@router.get("/api/music/tracks")
def tracks(q: str = Query("", max_length=100), artist: str | None = Query(None, max_length=300),
           album: str | None = Query(None, max_length=300), limit: int = Query(500, ge=1, le=2000)):
    w, p = _q(q)
    if artist is not None:
        w += f" AND {ART} = %s"
        p.append(artist)
    if album is not None:
        w += f" AND {ALB} = %s"
        p.append(album)
    sc, sp = accounts.scope_sql()
    with db.connect() as c:
        rows = c.execute(f"""SELECT id, path, name, ext, {ART} AS artist, {ALB} AS album, meta->>'Title' AS title,
                                    meta->>'Artist' AS track_artist, meta->>'Track' AS track, meta->>'Length' AS length,
                                    meta->>'Year' AS year, meta->>'Genre' AS genre
                             FROM items WHERE {AUDIO}{w}{sc}
                             ORDER BY 5, 6, (substring(meta->>'Track' FROM '^[0-9]+'))::int NULLS LAST, name LIMIT %s""",
                         [sorted(formats.AUDIO_EXT), *p, *sp, limit]).fetchall()
    return rows


@router.post("/api/music/organize")
def organize_all():
    """Suggest where every audio file outside the music folder belongs (they wait in Review)."""
    if not config.MUSIC_ORGANIZE:
        raise HTTPException(409, "Filing music is off in Settings → Rules → Music & audio")
    made = 0
    with db.connect() as c:
        for it in c.execute(f"SELECT id, path, name, mtime, meta FROM items WHERE {AUDIO} LIMIT 50000",
                            [sorted(formats.AUDIO_EXT)]).fetchall():
            if suggest(c, it, it["meta"] or {}):
                made += 1
    return {"suggested": made}


# ---------------------------------------------------------------- recently added, playlists, resume
TRACK_COLS = f"""i.id, i.path, i.name, i.ext, {ART.replace('meta', 'i.meta')} AS artist, {ALB.replace('meta', 'i.meta')} AS album,
    i.meta->>'Title' AS title, i.meta->>'Artist' AS track_artist, i.meta->>'Track' AS track, i.meta->>'Length' AS length,
    i.meta->>'Year' AS year, i.meta->>'Genre' AS genre"""


@router.get("/api/music/recent")
def recent(limit: int = Query(24, ge=1, le=100)):
    """Albums with the newest songs first."""
    w, p = _q("")                                     # without the recordings an account keeps out of Music, like the other lists
    sc, sp = accounts.scope_sql()
    with db.connect() as c:
        return c.execute(f"""SELECT {ART} AS artist, {ALB} AS album, count(*) AS n, max(meta->>'Year') AS year,
                                    (array_agg(id ORDER BY (substring(meta->>'Track' FROM '^[0-9]+'))::int NULLS LAST, name))[1] AS cover,
                                    max(id) AS newest
                             FROM items WHERE {AUDIO}{w}{sc} GROUP BY 1, 2 ORDER BY newest DESC LIMIT %s""",
                         [sorted(formats.AUDIO_EXT), *p, *sp, limit]).fetchall()


def _name(v):
    n = str(v or "").strip()[:80]
    if not n:
        raise HTTPException(400, "give the playlist a name")
    return n


def _ids(v, n=2000):
    if not isinstance(v, list) or len(v) > n or not all(isinstance(i, int) and not isinstance(i, bool) for i in v):
        raise HTTPException(400, f"send up to {n} song ids")
    return v


@router.get("/api/music/playlists")
def playlists():
    """Playlists are everybody's. Each account's count and cover are of the songs it may see, like the list it opens."""
    sc, sp = accounts.scope_sql("i.path")
    with db.connect() as c:
        return c.execute(f"""SELECT p.id, p.name, count(pi.item_id) AS n, (array_agg(pi.item_id ORDER BY pi.pos))[1] AS cover
                             FROM playlists p LEFT JOIN (playlist_items pi JOIN items i ON i.id = pi.item_id{sc}) ON pi.playlist_id = p.id
                             GROUP BY p.id ORDER BY lower(p.name)""", sp).fetchall()


@router.post("/api/music/playlists")
def new_playlist(body: dict = Body(...)):
    with db.connect() as c:
        if c.execute("SELECT count(*) AS n FROM playlists").fetchone()["n"] >= 500:
            raise HTTPException(400, "that's the most playlists OneNAS keeps (500)")
        p = c.execute("INSERT INTO playlists (name) VALUES (%s) RETURNING id, name", (_name(body.get("name")),)).fetchone()
        if body.get("ids"):
            _add(c, p["id"], _ids(body["ids"]))
    return p


def _add(c, pid, ids):
    sc, sp = accounts.scope_sql()                     # a song is put on a playlist by somebody who can see it
    top = c.execute("SELECT coalesce(max(pos), 0) AS m FROM playlist_items WHERE playlist_id=%s", (pid,)).fetchone()["m"]
    real = {r["id"] for r in c.execute(f"SELECT id FROM items WHERE id = ANY(%s) AND {AUDIO}{sc}", (ids, sorted(formats.AUDIO_EXT), *sp))}
    n = 0
    for i in ids:
        if i in real and c.execute("INSERT INTO playlist_items (playlist_id, item_id, pos) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                                   (pid, i, top + n + 1)).rowcount:
            n += 1
    return n


def _pl(c, pid):
    p = c.execute("SELECT id, name FROM playlists WHERE id=%s", (pid,)).fetchone()
    if not p:
        raise HTTPException(404, "no such playlist")
    return p


@router.get("/api/music/playlists/{pid}")
def playlist(pid: int):
    with db.connect() as c:
        p = _pl(c, pid)
        sc, sp = accounts.scope_sql("i.path")
        p["tracks"] = c.execute(f"""SELECT {TRACK_COLS} FROM playlist_items pi JOIN items i ON i.id = pi.item_id
                                    WHERE pi.playlist_id = %s{sc} ORDER BY pi.pos""", (pid, *sp)).fetchall()
    return p


@router.put("/api/music/playlists/{pid}")
def edit_playlist(pid: int, body: dict = Body(...)):
    """Rename ({"name"}) and/or set the order ({"ids": every song, in order}; songs left out are removed)."""
    with db.connect() as c:
        _pl(c, pid)
        if "name" in body:
            c.execute("UPDATE playlists SET name=%s WHERE id=%s", (_name(body["name"]), pid))
        if "ids" in body:
            place = {i: n for n, i in enumerate(_ids(body["ids"]))}        # sent twice: its last place counts
            # The account sends back the list it was shown, and that list leaves out the songs in other
            # people's home folders. Those are not "left out" by it: they stay on the playlist, each
            # where it was, and the account's own songs take the other places in the order it asked for.
            sc, sp = accounts.scope_sql("i.path")
            have = c.execute(f"""SELECT pi.item_id AS id, i.id IS NOT NULL AS mine FROM playlist_items pi LEFT JOIN items i ON i.id = pi.item_id{sc}
                                 WHERE pi.playlist_id = %s ORDER BY pi.pos, pi.item_id""", (*sp, pid)).fetchall()
            mine = [r["id"] for r in have if r["mine"]]
            want = iter(sorted((i for i in mine if i in place), key=place.__getitem__))
            order = [next(want) if r["mine"] else r["id"] for r in have if not r["mine"] or r["id"] in place]
            c.execute("DELETE FROM playlist_items WHERE playlist_id=%s AND item_id = ANY(%s)", (pid, [i for i in mine if i not in place]))
            c.execute("""UPDATE playlist_items pi SET pos = o.n FROM unnest(%s::bigint[]) WITH ORDINALITY AS o(id, n)
                         WHERE pi.playlist_id = %s AND pi.item_id = o.id""", (order, pid))
    return playlist(pid)


@router.post("/api/music/playlists/{pid}/add")
def add_to_playlist(pid: int, body: dict = Body(...)):
    with db.connect() as c:
        _pl(c, pid)
        return {"added": _add(c, pid, _ids(body.get("ids")))}


@router.delete("/api/music/playlists/{pid}")
def delete_playlist(pid: int):
    """Deletes the playlist only; the songs stay where they are."""
    with db.connect() as c:
        c.execute("DELETE FROM playlists WHERE id=%s", (pid,))
    return {"ok": True}


# Long audio (audiobooks, podcasts, lectures) picks up where you stopped: each account has its own places
@router.put("/api/music/position/{item_id}")
def save_position(item_id: int, body: dict = Body(...)):
    pos, dur = library.how_far(body)
    sc, sp = accounts.scope_sql()                     # a file the account can't see is, here too, as if it weren't there
    with db.connect() as c:
        if dur and pos >= dur - 30:                   # finished: start from the top next time
            c.execute("DELETE FROM listen_progress WHERE who=%s AND item_id=%s", (library.me(), item_id))
        else:
            c.execute(f"""INSERT INTO listen_progress (who, item_id, position, duration) SELECT %s, id, %s, %s FROM items WHERE id=%s{sc}
                          ON CONFLICT (who, item_id) DO UPDATE SET position=EXCLUDED.position, duration=EXCLUDED.duration, updated_at=now()""",
                      (library.me(), max(0.0, pos), dur, item_id, *sp))
    return {"ok": True}


@router.get("/api/music/position/{item_id}")
def get_position(item_id: int):
    sc, sp = accounts.scope_sql("i.path")
    with db.connect() as c:
        r = c.execute(f"""SELECT pp.position, pp.duration FROM listen_progress pp JOIN items i ON i.id = pp.item_id
                          WHERE pp.who=%s AND pp.item_id=%s{sc}""", (library.me(), item_id, *sp)).fetchone()
    return r or {"position": 0, "duration": None}


@router.get("/api/music/continue")
def continue_listening():
    sc, sp = accounts.scope_sql("i.path")
    with db.connect() as c:
        return c.execute(f"""SELECT {TRACK_COLS}, pp.position, pp.duration FROM listen_progress pp JOIN items i ON i.id = pp.item_id
                             WHERE pp.who=%s AND pp.position > 30{sc} ORDER BY pp.updated_at DESC LIMIT 12""", (library.me(), *sp)).fetchall()
