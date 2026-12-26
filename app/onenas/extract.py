"""Hashing and text/metadata extraction (Apache Tika, with Tesseract OCR)."""
import fnmatch
import hashlib
import io
import json
import logging
import mimetypes
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

import requests

from . import config, filetypes, formats, pdf_password, raw, reader, tasks

log = logging.getLogger("onenas.extract")

CHUNK = 4 * 1024 * 1024
FULL_HASH_LIMIT = 64 * 1024 * 1024


def file_hash(path, size):
    """blake2b of the whole file; for big files, size + first/middle/last 4 MB."""
    h = hashlib.blake2b(digest_size=20)
    h.update(str(size).encode())
    with open(path, "rb") as f:
        if size <= FULL_HASH_LIMIT:
            for block in iter(lambda: f.read(1024 * 1024), b""):
                h.update(block)
        else:
            for off in (0, size // 2, max(0, size - CHUNK)):
                f.seek(off)
                h.update(f.read(CHUNK))
    return h.hexdigest()


def clean_text(s):
    if not s:
        return None
    s = s.replace("\x00", "").strip()
    return s[: config.MAX_TEXT_CHARS] or None


# ---------------------------------------------------------------- Tika (4.x; tika/tika-config.json is its settings)
class TikaDown(RuntimeError):
    """Nobody's answering there (it's restarting, or stopped): the file waits, it isn't at fault."""


NO_OCR = {"pdf-parser": {"ocr": {"strategy": "NO_OCR"}}, "tesseract-ocr-parser": {"skipOcr": True}}
WAIT = 150                      # seconds to give a Tika that's restarting, or being woken from its rest
NOISE = {"File Name", "File Modified Date", "File Size", "resourceName"}      # Tika's own temporary copy


class _Form:
    """A file and Tika's settings for it as one multipart body, read from disk as it's sent (requests'
    own files= would hold the whole file in memory, and mail archives can be gigabytes)."""

    def __init__(self, f, size, settings):
        self.type = "multipart/form-data; boundary=" + (b := "onenas-7f3a9c51")
        head = (f'--{b}\r\nContent-Disposition: form-data; name="config"; filename="config.json"\r\nContent-Type: application/json\r\n\r\n'
                f'{json.dumps(settings)}\r\n--{b}\r\nContent-Disposition: form-data; name="file"; filename="file"\r\n'
                "Content-Type: application/octet-stream\r\n\r\n").encode()
        tail = f"\r\n--{b}--\r\n".encode()
        self.parts, self.size = [io.BytesIO(head), f, io.BytesIO(tail)], len(head) + size + len(tail)

    def __len__(self):
        return self.size

    def read(self, n=-1):
        for p in self.parts:
            if chunk := p.read(n):
                return chunk
        return b""


def _ask_tika(path, ocr):
    with open(path, "rb") as f:
        if ocr:
            return requests.put(f"{config.TIKA_URL}/rmeta/text", data=f, headers={"Accept": "application/json"}, timeout=900)
        form = _Form(f, os.path.getsize(path), NO_OCR)
        return requests.post(f"{config.TIKA_URL}/rmeta/config/text", data=form, timeout=900,
                             headers={"Accept": "application/json", "Content-Type": form.type})


def tika(path, ocr=True):
    """Returns (text, metadata dict, mime)."""
    end = time.time() + WAIT
    while True:
        try:
            reader.used()
            r = _ask_tika(path, ocr)
            reader.used()
            if r.status_code != 429:            # 429: all its readers are busy
                break
        except requests.exceptions.Timeout:
            raise RuntimeError("took more than 15 minutes to read")
        except requests.exceptions.ConnectionError as e:
            reader.want()                       # resting? it's started again, and this file waits for it
            if time.time() > end:
                raise TikaDown(f"the document reader isn't answering ({type(e).__name__})")
        if time.time() > end + 900:
            raise TikaDown("the document reader is busy")
        time.sleep(3)
    if r.status_code == 503:                    # the process reading this file ran out of memory or time
        raise RuntimeError(f"the document reader gave up on it: {r.text[:200]}")
    if r.status_code == 413:
        raise RuntimeError("too big for the document reader")
    r.raise_for_status()
    docs = r.json() or [{}]
    main = docs[0]
    text = "\n\n".join(d.get("X-TIKA:content") or d.get("tk:content") or "" for d in docs)
    meta: dict[str, Any] = {}
    for k, v in main.items():
        k = k.removeprefix("img:")              # the names from before Tika 4, as in files read earlier
        if k.startswith(("X-TIKA:", "tk:", "X-Parsed-By", "zip:", "Content-Type-Parser")) or k in NOISE:
            continue
        v = v if isinstance(v, str) else json.dumps(v, default=str)
        meta[k] = v.replace("\x00", "")[:500]
    if len(docs) > 1:
        # Tika stops when it has plenty of text (output-limits), and what it saw by then isn't all there is
        cut = any(k.lower().replace("_", "-").endswith("write-limit-reached") for d in docs for k in d)
        meta["_parts"] = 1 if cut else len(docs)
    return clean_text(text), meta, main.get("Content-Type")


def in_photo_folder(path):
    parts = [p.lower() for p in path.split("/")[:-1]]
    pats = [p.lower() for p in config.PHOTO_FOLDERS]
    return any(fnmatch.fnmatch(part, pat) for part in parts for pat in pats)


MAIL_ARCHIVE_MAX_MB = 4096


def _base(digest):
    return {"digest": digest, "text": None, "meta": {}, "mime": None, "done": False,
            "fields": {}, "tags": [], "category": None, "pdf_lock": None}


def _work(row):
    """Runs in a worker thread: disk + readers only, no database access. Returns a dict:
    text/meta/mime, done (True = no AI pass needed), fields (key details), tags, category."""
    full = os.path.join(config.DATA_ROOT, row["path"])
    ext = (row["ext"] or "").lower()
    out = _base(file_hash(full, row["size"] or 0))
    size_mb = (row["size"] or 0) / 1024 / 1024
    out["mime"] = mimetypes.guess_type(full)[0]

    if ext in config.RAW_EXT:
        # Camera RAW: a photo, not a document. Camera details + GPS + Lightroom rating/keywords; no AI.
        try:
            meta = raw.metadata(full, ext)
        except Exception as e:
            log.info("couldn't read RAW details for %s: %s", row["path"], e)
            meta = {"RAW format": ext.lstrip(".").upper()}
        res = formats.xmp_merge(formats.Result(None, meta), formats.sidecar_xmp(full))
        out.update(text=res["text"], meta=res["meta"], tags=res["tags"], fields=res["fields"], mime="image/x-raw",
                   done=True, category="Media")
        return out

    res = formats.read(full, ext)
    if res is not None:
        text, meta = res["text"], dict(res["meta"])
        limit = MAIL_ARCHIVE_MAX_MB if ext in formats.MAIL_ARCHIVE_EXT else config.MAX_EXTRACT_MB
        if res["tika"] and size_mb <= limit:
            try:
                t, m, mime = tika(full, ocr=False)
            except Exception as e:
                if ext != ".zip":
                    raise
                log.info("couldn't read inside %s: %s", row["path"], e)
                t, m, mime = None, {"Contents": "couldn't read the files inside"}, None
            parts = m.pop("_parts", 1)
            if ext in formats.MAIL_ARCHIVE_EXT and parts > 1:
                meta.setdefault("Messages", parts - 1)
            if ext == ".zip" and parts > 1:
                meta["Documents read"] = parts - 1
            if ext == ".zip":
                m = {k: v for k, v in m.items() if k in ("Contents",)}
            meta = {**m, **meta}
            text = "\n\n".join(x for x in (text, t) if x) or None
            out["mime"] = mime or out["mime"]
        out.update(text=clean_text(text), meta=meta, fields=res["fields"], tags=res["tags"],
                   category=res["category"], done=not res["ai"])
        return out

    too_big = size_mb > config.MAX_EXTRACT_MB
    text, meta, mime = None, {}, None
    if not too_big and ext not in config.MEDIA_EXT and ext not in config.BINARY_SKIP_EXT:
        is_image = ext in config.IMAGE_EXT
        text, meta, mime = tika(full, ocr=(config.OCR_IMAGES or not is_image))
        meta.pop("_parts", None)
    if ext == ".pdf" and not (text or "").strip() and pdf_password.needs(full):
        out["pdf_lock"] = "ask"
    # Photos are handled by Immich; no LLM pass for them. Images outside your photo folders
    # (screenshots, phone photos of receipts) can be read by the vision model instead.
    is_media = ext in config.MEDIA_EXT or (ext in config.IMAGE_EXT and (config.VISION_MODE == "off" or in_photo_folder(row["path"])))
    res = formats.Result(text, meta)
    if ext in config.IMAGE_EXT:
        formats.xmp_merge(res, formats.sidecar_xmp(full))
    out.update(text=clean_text(res["text"]), meta=res["meta"], mime=mime or out["mime"], done=is_media,
               tags=res["tags"], fields=res["fields"] if is_media else {}, category="Media" if is_media else None)
    return out


def _requeue_photos_for_sidecar(conn, path):
    """A changed .xmp sidecar means its photo's rating/keywords changed: read the photo again."""
    base = path[:-4]
    like = base.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + ".%"
    conn.execute("UPDATE items SET status='new' WHERE status='done' AND kind='image' "
                 "AND path LIKE %s AND path NOT ILIKE '%%.xmp'", (like,))


FIELD_SQL = {"title": "%s::text", "correspondent": "%s::text", "doc_type": "%s::text",
             "doc_date": "%s::date", "expires": "%s::date", "amount": "%s::numeric"}


def _save(conn, row, out):
    filetypes.fill(row["path"], out)
    f = {k: v for k, v in (out.get("fields") or {}).items() if k in FIELD_SQL and v not in (None, "")}
    if f.get("doc_type") and f["doc_type"] not in config.DOC_TYPES:
        f.pop("doc_type")
    sets = [f"{k} = CASE WHEN locked THEN {k} ELSE coalesce({FIELD_SQL[k]}, {k}) END" for k in f]
    params = list(f.values())
    if out.get("tags"):
        sets.append("tags = CASE WHEN locked THEN tags ELSE (SELECT coalesce(array_agg(DISTINCT t ORDER BY t), '{}') "
                    "FROM unnest(coalesce(tags, '{}') || %s::text[]) t) END")
        params.append([str(t)[:40] for t in out["tags"]])
    if out.get("category"):
        sets.append("category = CASE WHEN locked THEN category ELSE %s END")
        params.append(out["category"])
    # A PDF with a password: the same file as before keeps your answer, and the words you opened it for
    sets += ["text_content = CASE WHEN pdf_lock = 'open' AND %s::text IS NOT NULL AND hash = %s THEN text_content ELSE %s END",
             "pdf_lock = CASE WHEN %s::text IS NOT NULL AND pdf_lock IS NOT NULL AND hash = %s THEN pdf_lock ELSE %s::text END"]
    params += [out["pdf_lock"], out["digest"], out["text"], out["pdf_lock"], out["digest"], out["pdf_lock"]]
    # What's looked for in a file only after this went with the old text, or was found in it, and is looked for again: the
    # words in a photo (photo_text), what's said in a recording (media_text), what the AI sees in a scan (reading), the
    # date something expires (expiry). Not that date in a file whose details were changed by hand: it may have been taken away
    sets += ["hash=%s", "meta=%s", "mime=%s", "status=%s", "error=NULL", "updated_at=now()",
             "photo_text_checked=false", "transcript_state=NULL", "ocr_source=NULL", "expiry_checked=expiry_checked AND locked"]
    params += [out["digest"], json.dumps(out["meta"], default=str), out["mime"],
               "done" if out["done"] else "extracted"]
    conn.execute(f"UPDATE items SET {', '.join(sets)} WHERE id=%s", [*params, row["id"]])
    if (row["ext"] or "").lower() in formats.AUDIO_EXT:
        from . import music
        it = conn.execute("SELECT id, path, name, mtime FROM items WHERE id=%s", (row["id"],)).fetchone()
        if it:
            try:
                music.suggest(conn, it, out.get("meta") or {})
            except Exception as e:      # a filing suggestion is a nicety: never fail the file over it
                log.info("music suggestion skipped for %s: %s", row["path"], e)
    if (row["ext"] or "").lower() == ".xmp":
        _requeue_photos_for_sidecar(conn, row["path"])


_waiting: set[int] = set()        # files that need Tika, while it's not there


def tika_up() -> bool:
    try:
        return requests.get(f"{config.TIKA_URL}/tika", timeout=5).ok
    except requests.RequestException:
        reader.want()
        return False


def retry_failed(conn) -> int:
    """Files that couldn't be read or filed get three more tries by themselves, after an hour, six hours
    and a day and a half: most failures pass (a busy disk, a reader out of memory, an AI that timed out).
    Ones that stopped OneNAS itself ("gave up") wait for you."""
    return conn.execute("""UPDATE items SET status = CASE WHEN error LIKE 'ai:%%' THEN 'extracted' ELSE 'new' END, error = NULL, tries = tries + 1
                           WHERE status = 'error' AND tries < 3 AND coalesce(error, '') NOT LIKE 'gave up:%%'
                             AND updated_at < now() - interval '1 hour' * power(6, tries)""").rowcount


def retry_unread(conn) -> int:
    """Files marked as errors only because Tika was away (OneNAS did that before 0.21.3) are read again."""
    return conn.execute("""UPDATE items SET status = 'new', error = NULL WHERE status = 'error' AND
                           (error LIKE 'extract: HTTPConnectionPool(%%' OR error LIKE 'extract: (''Connection aborted%%')""").rowcount


# A file that takes the worker down with it (more memory than OneNAS may use, a crash in a reader) would
# do so again after every restart. So the files being read are written down first. Found there at the next
# start, they're suspects, read again one at a time; the one that stops OneNAS a second time is given up on.
_suspects: list[int] = []
GAVE_UP = "gave up: OneNAS stopped twice while reading this file. It may need more memory than OneNAS may use (WORKER_MEMORY in .env)."


def _ids(raw) -> list[int]:
    try:
        return [int(x) for x in json.loads(raw or "[]")]
    except (ValueError, TypeError):
        return []


def after_a_stop(conn) -> None:
    """At the worker's start: what was it reading when it stopped?"""
    from . import db
    now, sus = _ids(db.get_state(conn, "reading_now")), _ids(db.get_state(conn, "reading_suspects"))
    if len(now) == 1 and now[0] in sus:
        conn.execute("UPDATE items SET status = 'error', error = %s, updated_at = now() WHERE id = %s AND status = 'new'", (GAVE_UP, now[0]))
        log.warning("gave up on file %s: OneNAS stopped twice while reading it", now[0])
        sus.remove(now[0])
    elif now:
        sus = sorted(set(sus) | set(now))
    _suspects[:] = sus
    if now or sus:
        db.set_state(conn, "reading_suspects", json.dumps(sus))
        db.set_state(conn, "reading_now", "[]")


def _look_again(conn) -> None:
    """Once: files that changed since they were first seen. The words in a photo, a recording's transcript and the like used
    to be looked for only once, so a file that was read again lost them for good. (Since then _save sees to it.) Only what
    isn't there is looked for, and no date in a file whose details were changed by hand: it may have been taken away.
    Nothing on a locked drive: the AI isn't to see that (scanner.note_locked_roads)."""
    from . import db, scanner
    if not db.get_state(conn, "text_follows_edits"):
        changed = "changed_at IS NOT NULL" + scanner.unlocked_sql("path")
        conn.execute(f"""UPDATE items SET photo_text_checked = false, expiry_checked = expiry_checked AND locked,
                            transcript_state = CASE WHEN transcript_state = 'done' AND coalesce(text_content, '') NOT LIKE '%Transcript:%'
                                                    THEN NULL ELSE transcript_state END
                         WHERE {changed} AND (photo_text_checked OR expiry_checked OR transcript_state = 'done')""")
        # Scans the AI had read. What only the rules have read it takes when nothing new is waiting for it
        conn.execute(f"""UPDATE items SET ocr_source = NULL, read_by = 'rules'
                         WHERE {changed} AND ocr_source = 'vision' AND length(coalesce(text_content, '')) < 80""")
        db.set_state(conn, "text_follows_edits", "1")


def process_batch(conn, limit=None):
    """Extract a batch of files, EXTRACT_WORKERS at a time. Database writes stay on this thread."""
    from . import db, scanner
    _look_again(conn)
    workers, here = config.EXTRACT_WORKERS, scanner.reachable_sql(conn)
    if _waiting and tika_up():
        _waiting.clear()
    rows = []
    if _suspects:
        rows = conn.execute(f"SELECT id, path, size, ext, seen_at FROM items WHERE status = 'new' AND id = ANY(%s) AND NOT id = ANY(%s){here} LIMIT 1", (_suspects, list(_waiting))).fetchall()
        if not rows and not (set(_suspects) & _waiting):
            _suspects.clear()
            db.set_state(conn, "reading_suspects", "[]")
    if not rows:
        rows = conn.execute(
            f"SELECT id, path, size, ext, seen_at FROM items WHERE status = 'new' AND NOT id = ANY(%s) AND NOT id = ANY(%s){here} "
            "ORDER BY mtime DESC NULLS LAST LIMIT %s",
            (list(_waiting), _suspects, limit or workers * 5),
        ).fetchall()
    if not rows:
        return 0
    db.set_state(conn, "reading_now", json.dumps([r["id"] for r in rows]))
    try:
        return _batch(conn, rows, workers)
    finally:
        try:
            db.set_state(conn, "reading_now", "[]")
        except Exception:
            pass


def _batch(conn, rows, workers) -> int:
    from . import scanner
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_work, row): row for row in rows}
        for fut in as_completed(futures):
            row = futures[fut]
            tasks.note(row["path"])
            try:
                out = fut.result()
                if not scanner.moved_on(conn, row):
                    _save(conn, row, out)
            except FileNotFoundError:
                if not scanner.moved_on(conn, row):
                    # seen_at: not one that was moved meanwhile, or is back from the Trash by now, with the number it had
                    conn.execute("DELETE FROM items WHERE id=%s AND seen_at=%s", (row["id"], row["seen_at"]))
            except TikaDown as e:       # not this file's fault: read it when Tika is back, others meanwhile
                log.info("%s: %s", row["path"], e)
                _waiting.add(row["id"])
            except Exception as e:  # keep going; one bad file shouldn't stop the queue
                log.warning("extract failed for %s: %s", row["path"], e)
                conn.execute(
                    "UPDATE items SET status='error', error=%s, updated_at=now() WHERE id=%s",
                    (f"extract: {e}"[:1000], row["id"]),
                )
    return len(rows)
