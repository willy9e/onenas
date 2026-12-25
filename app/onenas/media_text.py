"""Words for media: transcripts of voice memos/recordings/videos, and descriptions of photos.

Transcripts go to any OpenAI-compatible speech-to-text server (speaches, whisper.cpp's server,
LocalAI, or OpenAI): POST {TRANSCRIBE_URL}/audio/transcriptions. Only the audio track is sent,
shrunk to 16 kHz mono first. Music (files with artist/album tags) is skipped. A transcript is
added to the file's searchable text and the file goes back through the AI for a summary.

Photo descriptions come from the AI add-on, which looks at Immich's preview of each photo; they're
stored in OneNAS (Immich isn't changed) and searched together with Immich's own search.
"""
import io
import logging
import os
import subprocess
import tempfile
import time

import requests

from . import config, db, extract, formats, reading, tasks
from .connectors import immich

log = logging.getLogger("onenas.media")



class TranscribeError(Exception):
    pass


# ---------------------------------------------------------------- transcripts
def transcribe_enabled():
    return bool(config.TRANSCRIBE_URL) and config.TRANSCRIBE_SCOPE != "off"


def _endpoint(base=None):
    base = (base or config.TRANSCRIBE_URL).rstrip("/")
    if base.endswith("/audio/transcriptions"):
        return base
    return base + ("/audio/transcriptions" if base.endswith("/v1") else "/v1/audio/transcriptions")


def transcribe_file(path, url=None, model=None, key=None, max_min=None, wait_min=60):
    """Transcript text for an audio/video file. Raises TranscribeError, also when no answer comes for wait_min minutes."""
    max_s = int((max_min or config.TRANSCRIBE_MAX_MIN) * 60)
    with tempfile.TemporaryDirectory() as td:
        audio = os.path.join(td, "a.mp3")
        r = subprocess.run(["ffmpeg", "-v", "error", *formats.MEDIA_ONLY, "-i", path, "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k",
                            "-t", str(max_s), "-y", audio], capture_output=True, text=True, timeout=1800)
        if r.returncode or not os.path.exists(audio) or os.path.getsize(audio) < 1000:
            raise TranscribeError("no audio track" if "does not contain any stream" in r.stderr or not r.stderr.strip()
                                  else f"couldn't read the audio: {r.stderr.strip()[-160:]}")
        k = config.TRANSCRIBE_KEY if key is None else key      # None: the saved key; "": none
        headers = {"Authorization": f"Bearer {k}"} if k else {}
        try:
            with open(audio, "rb") as f:
                resp = requests.post(_endpoint(url), headers=headers, timeout=wait_min * 60,
                                     files={"file": ("audio.mp3", f, "audio/mpeg")},
                                     data={"model": model or config.TRANSCRIBE_MODEL, "response_format": "json"})
        except requests.ReadTimeout:
            raise TranscribeError(f"the speech-to-text server hasn't answered within {'a minute' if wait_min == 1 else f'{wait_min} minutes'}. "
                                  "It may still be loading its model: try again in a while")
        except UnicodeError:                                   # the key goes in a header, which takes plain letters only
            raise TranscribeError("the key has a character in it that can't be in a key. Copy it again, all of it")
        except (requests.RequestException, ValueError) as e:   # ValueError: two dots in a row in the address
            raise TranscribeError(f"couldn't reach the speech-to-text server ({type(e).__name__})")
    if resp.status_code >= 400:
        raise TranscribeError(f"speech-to-text server said {resp.status_code}: {resp.text[:160]}")
    try:
        said = resp.json()
    except ValueError:
        said = resp.text
    text = said.get("text") if isinstance(said, dict) else said
    return text.strip() if isinstance(text, str) else ""


def kinds() -> list[str]:
    return ["audio"] + (["video"] if config.TRANSCRIBE_SCOPE == "audio+video" else [])


def _candidates(conn):
    """The newest first, and on until there are none left. Whoever goes through them says of each what became of it
    (transcript_state) before the next: songs are only passed over, and a library full of them mustn't take the whole turn."""
    from . import scanner
    while rows := conn.execute(
            "SELECT id, path, kind, meta FROM items WHERE status='done' AND transcript_state IS NULL "
            f"AND kind = ANY(%s){scanner.reachable_sql(conn)} ORDER BY mtime DESC NULLS LAST LIMIT 20", (kinds(),)).fetchall():
        yield from rows


def transcribe_next(conn):
    """Transcribe one file. Returns 1 if it did something."""
    if not transcribe_enabled():
        return 0
    for it in _candidates(conn):
        meta = it["meta"] or {}
        if it["kind"] == "audio" and (meta.get("Album") or meta.get("Artist")):
            conn.execute("UPDATE items SET transcript_state='skipped' WHERE id=%s", (it["id"],))   # music
            continue
        if it["kind"] == "video" and extract.in_photo_folder(it["path"]):
            conn.execute("UPDATE items SET transcript_state='skipped' WHERE id=%s", (it["id"],))   # family videos (Immich)
            continue
        tasks.note(it["path"])
        try:
            text = transcribe_file(os.path.join(config.DATA_ROOT, it["path"]))
        except TranscribeError as e:
            log.info("transcript failed for %s: %s", it["path"], e)
            conn.execute("UPDATE items SET transcript_state='failed', error=%s WHERE id=%s", (f"transcript: {e}"[:500], it["id"]))
            return 1
        except (OSError, subprocess.TimeoutExpired) as e:
            conn.execute("UPDATE items SET transcript_state='failed', error=%s WHERE id=%s", (f"transcript: {e}"[:500], it["id"]))
            return 1
        if not text:
            conn.execute("UPDATE items SET transcript_state='skipped' WHERE id=%s", (it["id"],))
            return 1
        # add to the searchable text and send it through the AI for a summary, details and filing
        conn.execute("UPDATE items SET text_content = trim(both from coalesce(text_content, '') || E'\\n\\nTranscript:\\n' || %s), "
                     "transcript_state='done', status='extracted', error=NULL, updated_at=now() WHERE id=%s",
                     (text[: config.MAX_TEXT_CHARS], it["id"]))
        log.info("transcribed %s (%d chars)", it["path"], len(text))
        return 1
    return 0


# ---------------------------------------------------------------- photo descriptions
# One that was set aside is tried again after ten minutes: a photo that has only just come has no preview until Immich has
# made it. Then after as long again as it has waited by then, and in the end once a day.
AGAIN = "tried < now() - least(greatest(tried - at, interval '10 minutes'), interval '1 day')"
_saw = 0.0              # when the AI last described the plain picture (_sees)


def captions_left(conn) -> int | None:
    """How many of Immich's photos have no description yet, for Tasks. None: not known (see captions_next). Those that
    were set aside are among them: they aren't described, and they aren't forgotten."""
    new = _new_left(conn)
    return None if new is None else new + captions_aside(conn)


def captions_aside(conn) -> int:
    """How many of them couldn't be described when it was their turn, and wait for their next try (for Tasks)."""
    return conn.execute("SELECT count(*) AS n FROM photo_captions_aside").fetchone()["n"]


def _new_left(conn) -> int | None:
    """How many of them haven't had their turn yet, as captions_next last counted them."""
    left = db.get_state(conn, "captions_left") or ""
    return int(left) if left.isdigit() else None


def _sees(a_i) -> bool:
    """Does the AI describe pictures at all? Asked with a plain one after it failed at a photo: some photos make a model
    stop (a very long one, say), and then it's that photo. Without its model, or the memory for it, it's all of them."""
    global _saw
    if time.time() - _saw < 600:
        return True
    from PIL import Image
    plain = io.BytesIO()
    Image.new("RGB", (640, 480), (90, 140, 200)).save(plain, "JPEG")
    try:
        a_i.caption(plain.getvalue())
    except requests.RequestException:
        return False
    _saw = time.time()
    return True


def _describe(a_i, asset_id) -> str | None:
    """A photo's description. "" when there's none to be had of this photo now: Immich has no preview of it (it said
    so, having listed the photo a moment ago), or the AI has no words for it, or fails at it and not at others. None
    when Immich or the AI doesn't answer: then there's no more of them for now."""
    try:
        data, _ = immich.thumbnail_sized(asset_id, "preview")
    except requests.HTTPError as e:
        log.info("captions: no preview of %s (%s)", asset_id, e)
        return ""
    except requests.RequestException as e:
        log.info("captions: %s", e)
        return None
    try:
        return a_i.caption(data)
    except (requests.HTTPError, requests.ReadTimeout) as e:
        log.info("captions: the AI couldn't describe %s (%s)", asset_id, e)
        return "" if _sees(a_i) else None
    except requests.RequestException as e:
        log.info("captions: %s", e)
        return None


def _gone(asset_id) -> bool:
    """Is a photo that couldn't be described again not in Immich any more? (Deleted there since it was set aside.) Immich
    answers 400 or 404 then. Any other no, as while it's being restarted, says nothing of the photo."""
    try:
        immich.asset(asset_id)
    except requests.HTTPError as e:
        return e.response is not None and e.response.status_code in (400, 404)
    except requests.RequestException:
        pass
    return False


def _keep(conn, a, cap) -> None:
    conn.execute("INSERT INTO photo_captions (asset_id, caption, type, taken) VALUES (%s, %s, %s, %s) "
                 "ON CONFLICT (asset_id) DO UPDATE SET caption=EXCLUDED.caption, at=now()", (a["id"], cap, a.get("type"), a.get("taken")))


def captions_next(conn, batch=4):
    """Describe a few Immich photos that don't have a description yet (newest first).

    How many are left is kept for Tasks (captions_left). Immich's list doesn't say how many photos there are, so that's known when
    it comes to the last page and none are left before it. New photos come on the first page. If they're more than fit on it, some
    may be on pages it has been through already ("behind"), and it takes another round to know. So it does when it finds one where
    none were left: somebody put old photos in, and they go in between the others.

    A photo that can't be described (_describe) is set aside for a while (AGAIN) and has had its turn, like one that was: at such
    a photo the turn ended, every time, and no photo after it was ever described."""
    if not (config.PHOTO_CAPTIONS and immich.enabled()) or (a_i := reading.ai()) is None:
        return 0
    page = int(db.get_state(conn, "captions_page") or 1)
    clean = float(db.get_state(conn, "captions_clean") or 0)       # the time of the latest description when the first page had none left
    before = _new_left(conn)
    known, behind = before is not None, db.get_state(conn, "captions_left") == "behind"
    done = tried = left = 0                              # tried: described, or set aside
    away = False                                         # Immich or the AI doesn't answer
    pages = [1, page] if page > 1 else [1]               # always look at the newest first
    for pg in pages:
        try:
            res = immich.timeline(pg, size=100, kind="IMAGE")
        except Exception as e:
            log.info("captions: couldn't list photos (%s)", e)
            if known:
                return done                              # the number from before stands
            away = True
            break
        ids = [a["id"] for a in res["items"]]
        have = {r["asset_id"]: r["at"].timestamp() for r in conn.execute(
            """SELECT asset_id, at FROM photo_captions WHERE asset_id = ANY(%s)
               UNION ALL SELECT asset_id, at FROM photo_captions_aside WHERE asset_id = ANY(%s)""", (ids, ids))}
        todo = [a for a in res["items"] if a["id"] not in have]
        left += len(todo)
        if known and pg > 1 and todo and (res["next"] or not before):              # none were left here: there may be more on any page
            known, behind = False, True
        elif todo and res["next"] and not 0 < have.get(ids[-1], 0) <= clean:       # it ends with a new one, so there may be more on the next
            known, behind = False, behind or pg < page
        elif pg == page and not res["next"] and not behind:
            known = True
        for a in todo[: batch - tried]:
            cap = _describe(a_i, a["id"])
            if cap is None:
                batch, away = tried, True                # no more of them for now
                break
            tried += 1
            if cap:
                _keep(conn, a, cap)
                done += 1
            else:
                conn.execute("INSERT INTO photo_captions_aside (asset_id, type, taken) VALUES (%s, %s, %s) ON CONFLICT (asset_id) DO NOTHING",
                             (a["id"], a.get("type"), a.get("taken")))
        if pg == 1 and tried == len(todo) and (tried or not clean):
            latest = conn.execute("SELECT max(at) AS at FROM (SELECT at FROM photo_captions UNION ALL SELECT at FROM photo_captions_aside) x").fetchone()["at"]
            db.set_state(conn, "captions_clean", str(latest.timestamp()) if latest else "")
        if pg == page and not todo:
            page = res["next"] or 1                      # this page is finished: move on
            db.set_state(conn, "captions_page", str(page))
            behind = behind and page > 1
            if before != 0 and page > 1 and len(pages) < 20:       # at once, a few pages at most. With none left there's no hurry
                pages.append(page)
    db.set_state(conn, "captions_left", str(left - tried) if known else "behind" if behind else "")
    # With what this turn has left, those that were set aside have another try. One at least: a photo that came today would
    # wait for all the older ones, and with a big library that's weeks
    for r in conn.execute(f"SELECT asset_id AS id, type, taken FROM photo_captions_aside WHERE {AGAIN} ORDER BY tried LIMIT %s",
                          (0 if away else max(1, batch - tried),)).fetchall():
        cap = _describe(a_i, r["id"])
        if cap is None:
            break
        if cap:
            _keep(conn, r, cap)
            done += 1
        if cap or _gone(r["id"]):
            conn.execute("DELETE FROM photo_captions_aside WHERE asset_id = %s", (r["id"],))
        else:
            conn.execute("UPDATE photo_captions_aside SET tried = now() WHERE asset_id = %s", (r["id"],))
    return done


def caption_search(conn, q, limit=60):
    rows = conn.execute(
        "SELECT asset_id, caption, type, taken, ts_rank(tsv, websearch_to_tsquery('english', %s)) AS r FROM photo_captions "
        "WHERE tsv @@ websearch_to_tsquery('english', %s) ORDER BY r DESC LIMIT %s", (q, q, limit)).fetchall()
    return [{"id": r["asset_id"], "type": r["type"], "taken": r["taken"], "caption": r["caption"],
             "url": f"{config.IMMICH_PUBLIC_URL}/photos/{r['asset_id']}"} for r in rows]
