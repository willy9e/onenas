"""Music: albums, artists and songs from the tags in audio files, and where audio files should go.

Tagged music outside the music folder gets a filing suggestion like Music/Artist/Album/01 Title.mp3.
Audio with no tags at all (voice memos, recordings) goes to Audio/Recordings/<year>. Files already
inside the music folder, or in an app's library (iTunes, Music), are never moved. Like every
suggestion, nothing moves until it's approved in Review."""
import os
import posixpath
import re

from fastapi import APIRouter, HTTPException, Query

from . import config, db, formats, organize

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
        return folder, name, 0.95 if artist and album else 0.8, f"Music, from the file's tags: {what}"
    # no tags: a recording; file it by year
    rec = (config.RECORDINGS_FOLDER or "Audio/Recordings").strip("/")
    if low.startswith("/" + rec.lower() + "/"):
        return None
    year = item["mtime"].year if item.get("mtime") else None
    return (posixpath.join(rec, str(year)) if year else rec), item["name"], 0.75, "An audio recording with no music tags, filed by year"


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
    return conn.execute("INSERT INTO suggestions (item_id, from_path, to_path, reason, confidence) VALUES (%s, %s, %s, %s, %s) RETURNING id",
                        (item["id"], item["path"], to, reason, conf)).fetchone()["id"]


AUDIO = "ext = ANY(%s)"
ART = "coalesce(nullif(meta->>'Album artist', ''), nullif(meta->>'Artist', ''), 'Unknown artist')"
ALB = "coalesce(nullif(meta->>'Album', ''), CASE WHEN coalesce(meta->>'Artist', '') = '' THEN 'Recordings' ELSE 'Singles' END)"


def _q(q):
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
    with db.connect() as c:
        rows = c.execute(f"""SELECT {ART} AS artist, {ALB} AS album, count(*) AS n, max(meta->>'Year') AS year,
                                    (array_agg(id ORDER BY (substring(meta->>'Track' FROM '^[0-9]+'))::int NULLS LAST, name))[1] AS cover
                             FROM items WHERE {AUDIO}{w} GROUP BY 1, 2 ORDER BY 1, 2 LIMIT 2000""",
                         [sorted(formats.AUDIO_EXT), *p]).fetchall()
        total = c.execute(f"SELECT count(*) AS n, count(DISTINCT {ART}) AS artists FROM items WHERE {AUDIO}",
                          [sorted(formats.AUDIO_EXT)]).fetchone()
    return {"albums": rows, "tracks": total["n"], "artists": total["artists"]}


@router.get("/api/music/artists")
def artists(q: str = Query("", max_length=100)):
    w, p = _q(q)
    with db.connect() as c:
        return c.execute(f"""SELECT {ART} AS artist, count(*) AS n, count(DISTINCT {ALB}) AS albums, min(id) AS cover
                             FROM items WHERE {AUDIO}{w} GROUP BY 1 ORDER BY 1 LIMIT 2000""",
                         [sorted(formats.AUDIO_EXT), *p]).fetchall()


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
    with db.connect() as c:
        rows = c.execute(f"""SELECT id, path, name, ext, {ART} AS artist, {ALB} AS album, meta->>'Title' AS title,
                                    meta->>'Artist' AS track_artist, meta->>'Track' AS track, meta->>'Length' AS length,
                                    meta->>'Year' AS year, meta->>'Genre' AS genre
                             FROM items WHERE {AUDIO}{w}
                             ORDER BY 5, 6, (substring(meta->>'Track' FROM '^[0-9]+'))::int NULLS LAST, name LIMIT %s""",
                         [sorted(formats.AUDIO_EXT), *p, limit]).fetchall()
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
