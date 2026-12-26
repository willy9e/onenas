"""PDFs that need a password: say so, ask for it, and take no for an answer.

items.pdf_lock is 'ask' (it needs one, nobody has said yet), 'skip' (you said not to ask) or 'open' (you
typed it, and its words are in the index). The password is used once, in memory: it isn't saved, logged
or put on a command line, and no unlocked copy of the file is written anywhere.
"""
from __future__ import annotations

import io
import logging
import os
import subprocess
from typing import Any

from fastapi import APIRouter, Body, HTTPException

from . import accounts, config, db, thumbs

log = logging.getLogger("onenas.pdf_password")
router = APIRouter()
OCR_PAGES = 3               # of a scan, as many as the AI's eyes look at


def needs(full: str) -> bool:
    """Does it only open with a password? (One that merely forbids printing or copying opens without.)"""
    import pikepdf
    try:
        with pikepdf.open(full):
            return False
    except pikepdf.PasswordError:
        return True
    except Exception:
        return False                                    # damaged, or not a PDF: not for this


def _ocr(png: bytes) -> str:
    """The words in a picture of a page, through memory only."""
    try:
        r = subprocess.run(["tesseract", "stdin", "stdout", "-l", config.OCR_LANG or "eng", "--psm", "3"],
                           input=png, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=90)
    except (OSError, subprocess.SubprocessError) as e:
        log.info("a page couldn't be read: %s", type(e).__name__)
        return ""
    return r.stdout.decode(errors="replace").strip() if r.returncode == 0 else ""


def words(full: str, password: str) -> str:
    """Its text, opened with this password. PermissionError when it's the wrong one."""
    import pikepdf
    import pypdfium2 as pdfium
    try:
        with pikepdf.open(full, password=password):
            pass
    except pikepdf.PasswordError:
        raise PermissionError
    out: list[str] = []
    size = 0
    pictures: list[bytes] = []
    with thumbs.pdfium_lock:                            # from opening to closing, as everywhere (thumbs.py)
        doc = pdfium.PdfDocument(full, password=password)
        try:
            for i in range(len(doc)):
                page = doc[i]
                tp = page.get_textpage()
                t = tp.get_text_bounded().strip()
                tp.close()
                page.close()
                if t:
                    out.append(t)
                    size += len(t)
                if size > config.MAX_TEXT_CHARS:
                    break
            if size < 80:                               # a scan: read what its first pages show
                for i in range(min(len(doc), OCR_PAGES)):
                    page = doc[i]
                    bitmap = page.render(scale=min(200 / 72, 4000 / max(page.get_width(), page.get_height(), 1)))
                    im = bitmap.to_pil().convert("L")
                    bitmap.close()
                    page.close()
                    buf = io.BytesIO()
                    im.save(buf, "PNG")
                    pictures.append(buf.getvalue())
        finally:
            doc.close()
    seen = "\n\n".join(t for t in map(_ocr, pictures) if t)
    text = seen if len(seen) > size else "\n\n".join(out)
    return text.replace("\x00", "")[:config.MAX_TEXT_CHARS]


def _item(c, item_id: int) -> dict[str, Any]:
    it = c.execute("SELECT id, path, hash, pdf_lock FROM items WHERE id = %s", (item_id,)).fetchone()
    if not it or not accounts.in_scope(it["path"]):
        raise HTTPException(404, "no such file")
    if not it["pdf_lock"]:
        raise HTTPException(400, "This file doesn't need a password")
    return it


@router.get("/api/locked-pdfs")
def waiting():
    """The PDFs waiting for a password."""
    sc, sp = accounts.scope_sql()
    with db.connect() as c:
        rows = c.execute(f"SELECT id, name, path FROM items WHERE pdf_lock = 'ask' {sc} ORDER BY mtime DESC NULLS LAST, id LIMIT 200", sp).fetchall()
    return {"files": rows}


@router.post("/api/locked-pdfs/skip")
def skip_all():
    """Don't ask about any of the ones waiting now."""
    sc, sp = accounts.scope_sql()
    with db.connect() as c:
        return {"skipped": c.execute(f"UPDATE items SET pdf_lock = 'skip' WHERE pdf_lock = 'ask' {sc}", sp).rowcount}


@router.post("/api/items/{item_id}/pdf-password")
def answer(item_id: int, body: dict = Body(...)):
    """{"password": "..."}: read it with this, once. {"skip": true}: leave it filed by its name, and don't ask."""
    with db.connect() as c:
        it = _item(c, item_id)
        accounts.need("organize", it["path"])
        if body.get("skip"):
            c.execute("UPDATE items SET pdf_lock = 'skip' WHERE id = %s", (item_id,))
            return {"ok": True, "words": 0}
    pw = body.get("password")
    if not isinstance(pw, str) or not pw or len(pw) > 1024:
        raise HTTPException(400, "Type the PDF's password")
    full = os.path.join(config.DATA_ROOT, it["path"])
    if not os.path.isfile(full):
        raise HTTPException(404, "That file isn't there any more")
    try:
        text = words(full, pw)
    except PermissionError:
        raise HTTPException(400, "That password doesn't open it")
    except Exception as e:
        log.warning("couldn't read %s with its password: %s", it["path"], type(e).__name__)
        raise HTTPException(400, "It opened, but couldn't be read; it may be damaged")
    # Its identical copies too: the same file, so the same password and words. All of them are filed again.
    sc, sp = accounts.scope_sql()
    with db.connect() as c:
        n = c.execute(f"UPDATE items SET pdf_lock = 'open', text_content = %s, ocr_source = NULL, vision_requested = false, status = 'extracted', "
                      f"error = NULL, updated_at = now() WHERE id = %s OR (hash = %s AND pdf_lock IS NOT NULL {sc})",
                      (text or None, item_id, it["hash"], *sp)).rowcount
    return {"ok": True, "words": len(text.split()), "copies": max(0, n - 1)}
