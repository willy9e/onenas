"""Words for media: transcripts of voice memos/recordings/videos, and descriptions of photos.

Transcripts go to any OpenAI-compatible speech-to-text server (speaches, whisper.cpp's server,
LocalAI, or OpenAI): POST {TRANSCRIBE_URL}/audio/transcriptions. Only the audio track is sent,
shrunk to 16 kHz mono first. Music (files with artist/album tags) is skipped. A transcript is
added to the file's searchable text and the file goes back through the AI for a summary.

Photo descriptions come from the AI add-on, which looks at Immich's preview of each photo; they're
stored in OneNAS (Immich isn't changed) and searched together with Immich's own search.
"""
import logging
import os
import subprocess
import tempfile

import requests

from . import config, db, extract, reading, tasks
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
        r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k",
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
    return conn.execute(
        "SELECT id, path, kind, meta FROM items WHERE status='done' AND transcript_state IS NULL "
        "AND kind = ANY(%s) ORDER BY mtime DESC NULLS LAST LIMIT 20", (kinds(),)).fetchall()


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
def captions_next(conn, batch=4):
    """Describe a few Immich photos that don't have a description yet (newest first)."""
    if not (config.PHOTO_CAPTIONS and immich.enabled()) or (a_i := reading.ai()) is None:
        return 0
    page = int(db.get_state(conn, "captions_page") or 1)
    done = 0
    for pg in ([1, page] if page > 1 else [1]):          # always look at the newest first
        try:
            res = immich.timeline(pg, size=100, kind="IMAGE")
        except Exception as e:
            log.info("captions: couldn't list photos (%s)", e)
            return 0
        ids = [a["id"] for a in res["items"]]
        have = {r["asset_id"] for r in conn.execute("SELECT asset_id FROM photo_captions WHERE asset_id = ANY(%s)", (ids,))}
        todo = [a for a in res["items"] if a["id"] not in have]
        for a in todo[: batch - done]:
            try:
                data, _ = immich.thumbnail_sized(a["id"], "preview")
                cap = a_i.caption(data)
            except requests.RequestException as e:
                log.info("captions: %s", e)
                return done
            if cap:
                conn.execute("INSERT INTO photo_captions (asset_id, caption, type, taken) VALUES (%s, %s, %s, %s) "
                             "ON CONFLICT (asset_id) DO UPDATE SET caption=EXCLUDED.caption, at=now()",
                             (a["id"], cap, a.get("type"), a.get("taken")))
                done += 1
        if done >= batch:
            return done
        if pg == page and not todo:
            db.set_state(conn, "captions_page", str(res["next"] or 1))     # this page is finished: move on
    return done


def caption_search(conn, q, limit=60):
    rows = conn.execute(
        "SELECT asset_id, caption, type, taken, ts_rank(tsv, websearch_to_tsquery('english', %s)) AS r FROM photo_captions "
        "WHERE tsv @@ websearch_to_tsquery('english', %s) ORDER BY r DESC LIMIT %s", (q, q, limit)).fetchall()
    return [{"id": r["asset_id"], "type": r["type"], "taken": r["taken"], "caption": r["caption"],
             "url": f"{config.IMMICH_PUBLIC_URL}/photos/{r['asset_id']}"} for r in rows]
