"""Hashing and text/metadata extraction (Apache Tika, with Tesseract OCR)."""
import fnmatch
import hashlib
import json
import logging
import mimetypes
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

import requests

from . import config, formats, raw, tasks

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


def tika(path, ocr=True):
    """Returns (text, metadata dict, mime)."""
    headers = {"Accept": "application/json", "X-Tika-PDFOcrStrategy": "auto"}
    if not ocr:
        headers["X-Tika-OCRskipOcr"] = "true"
    with open(path, "rb") as f:
        r = requests.put(f"{config.TIKA_URL}/rmeta/text", data=f, headers=headers, timeout=900)
    r.raise_for_status()
    docs = r.json() or [{}]
    main = docs[0]
    text = "\n\n".join(d.get("X-TIKA:content", "") or "" for d in docs)
    meta: dict[str, Any] = {}
    for k, v in main.items():
        if k.startswith("X-TIKA:") or k.startswith("X-Parsed-By"):
            continue
        v = v if isinstance(v, str) else json.dumps(v, default=str)
        meta[k] = v.replace("\x00", "")[:500]
    if len(docs) > 1:
        meta["_parts"] = len(docs)
    return clean_text(text), meta, main.get("Content-Type")


def in_photo_folder(path):
    parts = [p.lower() for p in path.split("/")[:-1]]
    pats = [p.lower() for p in config.PHOTO_FOLDERS]
    return any(fnmatch.fnmatch(part, pat) for part in parts for pat in pats)


MAIL_ARCHIVE_MAX_MB = 4096


def _base(digest):
    return {"digest": digest, "text": None, "meta": {}, "mime": None, "done": False,
            "fields": {}, "tags": [], "category": None}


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
                meta["Messages"] = parts - 1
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
    sets += ["hash=%s", "text_content=%s", "meta=%s", "mime=%s", "status=%s", "error=NULL", "updated_at=now()"]
    params += [out["digest"], out["text"], json.dumps(out["meta"], default=str), out["mime"],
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


def process_batch(conn, limit=None):
    """Extract a batch of files, EXTRACT_WORKERS at a time. Database writes stay on this thread."""
    workers = config.EXTRACT_WORKERS
    rows = conn.execute(
        "SELECT id, path, size, ext FROM items WHERE status = 'new' "
        "ORDER BY mtime DESC NULLS LAST LIMIT %s",
        (limit or workers * 5,),
    ).fetchall()
    if not rows:
        return 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_work, row): row for row in rows}
        for fut in as_completed(futures):
            row = futures[fut]
            tasks.note(row["path"])
            try:
                _save(conn, row, fut.result())
            except FileNotFoundError:
                conn.execute("DELETE FROM items WHERE id=%s", (row["id"],))
            except Exception as e:  # keep going; one bad file shouldn't stop the queue
                log.warning("extract failed for %s: %s", row["path"], e)
                conn.execute(
                    "UPDATE items SET status='error', error=%s, updated_at=now() WHERE id=%s",
                    (f"extract: {e}"[:1000], row["id"]),
                )
    return len(rows)
