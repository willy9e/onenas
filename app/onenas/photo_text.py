"""Text inside photos: receipts, whiteboards, signs and screenshots photographed or saved as
pictures get their words read (Tesseract, on the NAS) so search finds them. Only words Tesseract
is fairly sure of are kept, and a photo with fewer than four of them (a landscape, a face) keeps
no text at all. Runs slowly in the background, a few photos at a time. PHOTO_TEXT=false stops it.
"""
import csv
import io
import logging
import os
import re
import subprocess

from . import config, tasks

log = logging.getLogger("onenas.photo_text")
EXTS = (".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp", ".gif")      # what Tesseract reads itself
MAX_BYTES = 30 * 1024 * 1024
MIN_WORDS = 4
MIN_CONF = 70
WORD = re.compile(r"[A-Za-z]{3,}|\d[\d.,:/$-]{2,}")


def read(path: str) -> str:
    """The words Tesseract is sure of, in reading order ("" if too few)."""
    try:
        r = subprocess.run(["tesseract", path, "-", "-l", config.OCR_LANG or "eng", "--psm", "3", "tsv"],
                           capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if r.returncode:
        return ""
    lines: dict[tuple, list[str]] = {}
    good = 0
    for row in csv.DictReader(io.StringIO(r.stdout), delimiter="\t", quoting=csv.QUOTE_NONE):
        t = (row.get("text") or "").strip()
        try:
            conf = float(row.get("conf") or -1)
        except ValueError:
            continue
        if not t or conf < MIN_CONF:
            continue
        lines.setdefault((row.get("block_num"), row.get("par_num"), row.get("line_num")), []).append(t)
        if WORD.fullmatch(t.strip(".,;:!?()\"'")):
            good += 1
    if good < MIN_WORDS:
        return ""
    return "\n".join(" ".join(w) for w in lines.values())


def next_batch(conn, limit: int = 4) -> int:
    """Read a few photos not read yet. Returns how many were looked at."""
    if not config.PHOTO_TEXT:
        return 0
    from . import scanner
    rows = conn.execute(f"""SELECT id, path, size FROM items WHERE kind = 'image' AND status = 'done' AND NOT photo_text_checked
                            AND lower(ext) = ANY(%s) AND size <= %s AND coalesce(text_content, '') = ''{scanner.reachable_sql(conn)} ORDER BY id DESC LIMIT %s""",
                        (list(EXTS), MAX_BYTES, limit)).fetchall()
    for r in rows:
        tasks.note(r["path"])
        text = ""
        full = os.path.join(config.DATA_ROOT, r["path"])
        if os.path.isfile(full):
            text = read(full)
        elif scanner.moved_on(conn, r):
            continue
        conn.execute("UPDATE items SET photo_text_checked = true, text_content = CASE WHEN %s <> '' THEN %s ELSE text_content END WHERE id = %s",
                     (text, text, r["id"]))
    return len(rows)
