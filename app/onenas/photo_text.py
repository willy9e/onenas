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

from . import config, shipping, tasks

log = logging.getLogger("onenas.photo_text")
EXTS = (".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp", ".gif")      # what Tesseract reads itself
MAX_BYTES = 30 * 1024 * 1024
MIN_WORDS = 4
MIN_CONF = 70
WORD = re.compile(r"[A-Za-z]{3,}|\d[\d.,:/$-]{2,}")


def read(path: str) -> str:
    """The words Tesseract is sure of, in reading order ("" if too few)."""
    return _words(path, _upright(path))[0]


def _upright(path: str) -> bytes | None:
    """The picture the way up it's shown, when that isn't how it's stored: a phone held upright saves it
    sideways with a note to turn it, which Tesseract doesn't read."""
    from PIL import Image, ImageOps
    try:
        with Image.open(path) as im:
            if im.getexif().get(0x0112, 1) in (0, 1):
                return None
            out = io.BytesIO()
            ImageOps.exif_transpose(im).convert("RGB").save(out, "PNG", compress_level=1)
            return out.getvalue()
    except Exception:
        return None


def read_turned(path: str, ext: str) -> list[str]:
    """The words on a page whose text may run sideways or upside down: each way up it was read, the one with the
    most words first. (Tesseract makes out some sideways text by itself, in a poor order, so the page as it is can
    score as well as the page turned.) For a label or two, not for every photo: it's up to four readings."""
    from PIL import Image

    from . import reading
    try:
        page = reading.page_images(path, ext, 1, 2400)
        if not page:
            return []
        with Image.open(io.BytesIO(page[0])) as opened:
            im = opened.convert("L")
    except Exception as e:
        log.info("couldn't turn %s: %s", path, e)
        return []
    found: list[tuple[int, str]] = []
    for turn in (0, 90, 270, 180):
        out = io.BytesIO()
        im.rotate(turn, expand=True).save(out, "PNG", compress_level=1)
        text, good = _words("stdin", out.getvalue())
        if text:
            found.append((good, text))
        if turn and good >= 25 and good == max(n for n, _ in found) and sum(n == good for n, _ in found) == 1:
            break                                      # plainly the right way up
    return [t for _, t in sorted(found, key=lambda f: -f[0])]


def _words(path: str, picture: bytes | None = None) -> tuple[str, int]:
    """(the text, how many real words it has) of a picture, from a file or as bytes."""
    try:
        r = subprocess.run(["tesseract", "stdin" if picture else path, "-", "-l", config.OCR_LANG or "eng", "--psm", "3", "tsv"],
                           input=picture, capture_output=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return "", 0
    if r.returncode:
        return "", 0
    lines: dict[tuple, list[str]] = {}
    good = 0
    for row in csv.DictReader(io.StringIO(r.stdout.decode(errors="replace")), delimiter="\t", quoting=csv.QUOTE_NONE):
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
        return "", good
    return "\n".join(" ".join(w) for w in lines.values()), good


def next_batch(conn, limit: int = 4) -> int:
    """Read a few photos not read yet. Returns how many were looked at."""
    if not config.PHOTO_TEXT:
        return 0
    from . import scanner
    rows = conn.execute(f"""SELECT id, path, name, ext, kind, size, pdf_lock FROM items WHERE kind = 'image' AND status = 'done' AND NOT photo_text_checked
                            AND lower(ext) = ANY(%s) AND size <= %s AND coalesce(text_content, '') = ''{scanner.reachable_sql(conn)} ORDER BY id DESC LIMIT %s""",
                        (list(EXTS), MAX_BYTES, limit)).fetchall()
    for r in rows:
        tasks.note(r["path"])
        text = ""
        full = os.path.join(config.DATA_ROOT, r["path"])
        if os.path.isfile(full):
            text = read(full)
        if scanner.moved_on(conn, r):
            continue
        conn.execute("UPDATE items SET photo_text_checked = true, text_content = CASE WHEN %s <> '' THEN %s ELSE text_content END WHERE id = %s",
                     (text, text, r["id"]))
        try:
            shipping.apply(conn, {**r, "text_content": text})      # a photo of a shipping label
        except Exception as e:
            log.info("couldn't look for a label in %s: %s", r["path"], e)
    return len(rows)
