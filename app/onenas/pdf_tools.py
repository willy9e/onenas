"""PDF tools: put PDFs and pictures together, take pages out, reorder, turn, sign, type on a page,
and black things out. Everything happens on the NAS with pikepdf.

The page (web/src/pdf.ts) sends the pages it wants, in order, and what goes on them. The result is
a new file beside the first one, or it replaces the original, whose earlier version is kept
(versions.py). Blacking out isn't a box drawn on top: that page is turned into a picture with the
box in it, so what was underneath is gone from the file, along with its text and hidden details.

Pages are asked for by their numbers, so they have to be the numbers of the file as it is. Each
file is given out with a `state`, a word for what it was when it was read. A save that sends those
back is refused when a file has changed since, and no file that changed while a save was being
made is ever written over.
"""
from __future__ import annotations

import base64
import binascii
import io
import logging
import os
import re
import tempfile
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.responses import Response

from . import accounts, activity, config, db, files, organize, scanner, sensitive, thumbs

log = logging.getLogger("onenas.pdf")
router = APIRouter()
MAX_PAGES = 3000
MAX_MARKS = 500
IMAGES = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".tif", ".tiff", ".bmp", ".gif", ".avif"}
REDACT_DPI = 200


class Locked(HTTPException):
    def __init__(self) -> None:
        super().__init__(409, "This PDF needs a password to open, so it can't be changed here")


class Changed(HTTPException):
    """The file is no longer the one its pages, or its form's boxes, were read from."""
    def __init__(self, name: str) -> None:
        super().__init__(409, f"{name} has changed on the NAS since you opened it, so nothing was saved. Open it again to see it as it is now")


def _state(full: str) -> str:
    """A word for the file as it is at this moment, and another word after any change to it: its time
    and size, which is what a web server's ETag goes by. Empty when the file isn't there."""
    try:
        st = os.stat(full)
    except OSError:
        return ""
    return f"{st.st_mtime_ns:x}-{st.st_size:x}"


def as_opened(it: dict[str, Any], state: Any) -> None:
    """A client can say which state of the file it opened (the `state` of info() and of the form). When
    the file is another one by now it is refused: the page numbers and the boxes it sends are those of
    the file as it was. A client that says nothing is served as it always was."""
    if state not in (None, "") and str(state) != it["state"]:
        raise Changed(it["name"])


def _still(it: dict[str, Any]) -> None:
    """Refuse when the file has changed since it was read for this save (_source): what somebody else
    saved meanwhile must not be written over with pages made from the file as it was before."""
    if _state(it["full"]) != it["state"]:
        raise Changed(it["name"])


def _number(iid) -> int:
    """A file's number, as it was sent. True and 1.5 aren't one, though Python takes both for 1: that is somebody's file."""
    if isinstance(iid, (bool, float)):
        raise TypeError("not a file's number")
    return int(iid)


def _source(c, iid) -> dict[str, Any]:
    try:
        it = c.execute("SELECT id, path, name, ext, kind, size, mtime, hash FROM items WHERE id = %s", (_number(iid),)).fetchone()
    except (TypeError, ValueError):
        it = None
    if not it or not accounts.in_scope(it["path"]):
        raise HTTPException(404, "no such file")
    sensitive.check_item(c, it["id"])          # a picture is a page here, so this shows it
    it["ext"] = (it["ext"] or "").lower()
    if it["ext"] != ".pdf" and it["ext"] not in IMAGES:
        raise HTTPException(400, f"{it['name']} isn't a PDF or a picture")
    it["full"] = os.path.join(config.DATA_ROOT, it["path"])
    if not os.path.isfile(it["full"]):
        raise HTTPException(404, "That file isn't there any more")
    it["state"] = _state(it["full"])           # taken before anything is read from it
    return it


def _picture_pdf(full: str) -> bytes:
    """A picture as a one-page PDF, 200 dots an inch, never bigger than a Letter page."""
    from PIL import Image, ImageOps

    with Image.open(full) as raw:
        im: Image.Image = ImageOps.exif_transpose(raw)
        if im.mode not in ("RGB", "L"):
            bg = Image.new("RGB", im.size, "white")
            rgba = im.convert("RGBA")
            bg.paste(rgba, mask=rgba.split()[3])
            im = bg
        dpi = max(72.0, im.width / 8.5, im.height / 11) if im.width <= im.height else max(72.0, im.width / 11, im.height / 8.5)
        out = io.BytesIO()
        im.save(out, "PDF", resolution=max(dpi, 72.0), quality=90)
    return out.getvalue()


def _open(it: dict[str, Any]):
    import pikepdf
    try:
        return pikepdf.open(it["full"]) if it["ext"] == ".pdf" else pikepdf.open(io.BytesIO(_picture_pdf(it["full"])))
    except pikepdf.PasswordError:
        raise Locked()
    except (pikepdf.PdfError, OSError, ValueError) as e:
        log.info("open %s: %s", it["path"], e)
        raise HTTPException(400, f"{it['name']} couldn't be opened; it may be damaged")


@router.get("/api/pdf/{item_id}")
def info(item_id: int):
    """Its pages, with the size each one shows at."""
    with db.connect() as c:
        it = _source(c, item_id)
    with _open(it) as pdf:
        pages = []
        for p in pdf.pages[:MAX_PAGES]:
            w, h = _size(p)
            pages.append([round(w, 1), round(h, 1)])
        total = len(pdf.pages)                 # a longer PDF is listed up to MAX_PAGES: this says there are more
        signed = "/AcroForm" in pdf.Root and any("/Sig" == str(f.get("/FT", "")) and "/V" in f for f in (pdf.Root.AcroForm.get("/Fields") or []))
        from . import pdf_forms
        form = pdf_forms.count(pdf) if it["ext"] == ".pdf" else 0
    return {"id": it["id"], "name": it["name"], "path": it["path"], "pdf": it["ext"] == ".pdf", "pages": pages, "total": total, "signed": bool(signed), "form": form,
            "state": it["state"]}


def _size(p) -> tuple[float, float]:
    b = [float(x) for x in p.cropbox]
    w, h = abs(b[2] - b[0]), abs(b[3] - b[1])
    return (h, w) if int(p.obj.get("/Rotate", 0) or _inherited(p)) % 180 else (w, h)


def _inherited(p) -> int:
    o = p.obj
    for _ in range(30):
        if "/Rotate" in o:
            return int(o["/Rotate"])
        o = o.get("/Parent")
        if o is None:
            break
    return 0


def _page_image(data, n: int, width: int | None = None, dpi: int = 0):
    import pypdfium2 as pdfium
    with thumbs.pdfium_lock:               # PDFium isn't thread-safe: one lock for every use of it
        doc = pdfium.PdfDocument(data)
        try:
            if doc.get_formtype():
                doc.init_forms()                   # without this, what's typed into a form isn't drawn
            page = doc[n]
            scale = dpi / 72 if dpi else (width or 800) / max(1.0, page.get_width())
            scale = min(scale, 9000 / max(page.get_width(), page.get_height()))
            # with what's been filled in and commented drawn too, as it looks on screen
            bitmap = page.render(scale=scale, may_draw_forms=True, draw_annots=True)
            try:
                return bitmap.to_pil().convert("RGB")     # a copy: its own pixels, made before the lock is let go
            finally:
                bitmap.close()
        finally:
            doc.close()


@router.get("/api/pdf/{item_id}/page/{n}")
def page_picture(item_id: int, n: int, w: int = Query(240, ge=60, le=2000)):
    with db.connect() as c:
        it = _source(c, item_id)
    try:
        im = _page_image(it["full"] if it["ext"] == ".pdf" else _picture_pdf(it["full"]), n, w)
    except IndexError:
        raise HTTPException(404, "no such page")
    except Exception as e:
        log.info("page %s of %s: %s", n, it["path"], e)
        raise HTTPException(404, "That page couldn't be drawn")
    out = io.BytesIO()
    im.save(out, "JPEG", quality=82)
    return Response(out.getvalue(), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=600"})


# ---------------------------------------------------------------- putting it together
def _rect(m: dict[str, Any]) -> tuple[float, float, float, float]:
    """x, y, width, height as fractions of the page as it shows, from its top left."""
    try:
        x, y, w, h = (float(m[k]) for k in ("x", "y", "w", "h"))
    except (KeyError, TypeError, ValueError):
        raise HTTPException(400, "A mark is missing where it goes")
    x, y = max(0.0, min(1.0, x)), max(0.0, min(1.0, y))
    w, h = max(0.0, min(1.0 - x, w)), max(0.0, min(1.0 - y, h))
    if not (w > 0 and h > 0):
        raise HTTPException(400, "A mark is outside its page")
    return x, y, w, h


def _stamp(raw: Any):
    """A signature or typed text, drawn by the browser: a PNG with a clear background."""
    from PIL import Image
    m = re.match(r"data:image/png;base64,([A-Za-z0-9+/=]+)$", raw) if isinstance(raw, str) else None
    if not m or len(raw) > 6_000_000:
        raise HTTPException(400, "The signature must be a PNG picture")
    try:
        im = Image.open(io.BytesIO(base64.b64decode(m.group(1), validate=True)))
        if im.width * im.height > 20_000_000:
            raise ValueError("too big")
        return im.convert("RGBA")
    except (binascii.Error, OSError, ValueError):
        raise HTTPException(400, "The signature couldn't be read")


def _overlay(pdf, page, stamps: list[tuple[Any, tuple[float, float, float, float]]]) -> None:
    """Draw the pictures on the page as it shows (turned pages included)."""
    import pikepdf
    w, h = _size(page)
    over = pikepdf.new()
    over.add_blank_page(page_size=(w, h))
    op, body = over.pages[0], []
    res = pikepdf.Dictionary()
    for i, (im, (x, y, rw, rh)) in enumerate(stamps):
        rgb, alpha = im.convert("RGB"), im.split()[3]
        mask = over.make_stream(alpha.tobytes(), Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Image, Width=im.width, Height=im.height,
                                ColorSpace=pikepdf.Name.DeviceGray, BitsPerComponent=8)
        xo = over.make_stream(rgb.tobytes(), Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Image, Width=im.width, Height=im.height,
                              ColorSpace=pikepdf.Name.DeviceRGB, BitsPerComponent=8, SMask=mask)
        res[f"/S{i}"] = xo
        body.append(f"q {rw * w:.3f} 0 0 {rh * h:.3f} {x * w:.3f} {(1 - y - rh) * h:.3f} cm /S{i} Do Q")
    op.obj.Resources = pikepdf.Dictionary(XObject=res)
    op.obj.Contents = over.make_stream("\n".join(body).encode())
    # pikepdf places it within the page's box and undoes the page's own turn
    page.add_overlay(op, pikepdf.Rectangle(*[float(v) for v in page.cropbox]))


def _blackout(data: bytes, n: int, boxes: list[tuple[float, float, float, float]]) -> bytes:
    """Page n as a picture with the boxes filled in, as a one-page PDF of the same size."""
    import pikepdf
    from PIL import ImageDraw
    with pikepdf.open(io.BytesIO(data)) as p:
        w, h = _size(p.pages[n])
    im = _page_image(data, n, dpi=REDACT_DPI)
    d = ImageDraw.Draw(im)
    for x, y, bw, bh in boxes:
        d.rectangle((x * im.width, y * im.height, (x + bw) * im.width, (y + bh) * im.height), fill="black")
    jpg = io.BytesIO()
    im.save(jpg, "JPEG", quality=88)
    out = pikepdf.new()
    out.add_blank_page(page_size=(w, h))
    pg = out.pages[0]
    pg.obj.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(P=out.make_stream(
        jpg.getvalue(), Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Image, Width=im.width, Height=im.height,
        ColorSpace=pikepdf.Name.DeviceRGB, BitsPerComponent=8, Filter=pikepdf.Name.DCTDecode)))
    pg.obj.Contents = out.make_stream(f"q {w:.3f} 0 0 {h:.3f} 0 0 cm /P Do Q".encode())
    buf = io.BytesIO()
    out.save(buf)
    return buf.getvalue()


def _plain_pages(pdf) -> None:
    """Before blacking out: draw filled-in fields and comments into the pages, then drop everything a
    page can point at another page (or its form fields) with, so nothing left leads back to what was
    blacked out."""
    try:
        pdf.generate_appearance_streams()
        pdf.flatten_annotations("screen")
    except Exception as e:
        log.info("flatten: %s", e)
    for p in pdf.pages:
        for k in ("/Annots", "/StructParents", "/B", "/PieceInfo", "/Metadata", "/Thumb", "/AA", "/Tabs", "/AF"):
            if k in p.obj:
                del p.obj[k]


def build(c, pages: list[Any], seen: dict[str, Any] | None = None) -> tuple[bytes, list[dict[str, Any]], bool]:
    """The new PDF from [{item, page, turn, marks}], the files it came from, and whether anything was blacked out.
    `seen` is {item id: the state the client opened it in}; a file that has changed since is refused (as_opened)."""
    import pikepdf
    if not pages:
        raise HTTPException(400, "Keep at least one page")
    if not isinstance(pages, list) or not all(isinstance(p, dict) and isinstance(p.get("marks") or [], list) for p in pages):
        raise HTTPException(400, "bad page")
    if len(pages) > MAX_PAGES:
        raise HTTPException(400, f"A PDF made here can have {MAX_PAGES:,} pages at most, and this would have {len(pages):,}")
    srcs: dict[int, tuple[dict[str, Any], Any]] = {}
    out = pikepdf.new()
    blacked: dict[int, list[tuple[float, float, float, float]]] = {}
    stamped: dict[int, list[tuple[Any, tuple[float, float, float, float]]]] = {}
    n_marks = 0
    black = any(m.get("kind") == "black" for p in pages for m in p.get("marks") or [] if isinstance(m, dict))
    try:
        for i, p in enumerate(pages):
            try:
                iid, n, turn = _number(p["item"]), int(p["page"]), int(p.get("turn") or 0)
            except (KeyError, TypeError, ValueError, OverflowError):       # the last one for 1e999, which is a number in JSON
                raise HTTPException(400, "bad page")
            if iid not in srcs:
                it = _source(c, iid)
                as_opened(it, (seen or {}).get(str(iid)))
                srcs[iid] = (it, _open(it))
                if black:
                    _plain_pages(srcs[iid][1])
            src = srcs[iid][1]
            if not 0 <= n < len(src.pages) or turn % 90:
                raise HTTPException(400, "no such page")
            sp = src.pages[n]
            out.pages.append(sp)
            page = out.pages[-1]
            base = _inherited(sp)
            if base or turn:
                page.obj.Rotate = (base + turn) % 360
            stamps = []
            for m in p.get("marks") or []:
                n_marks += 1
                if n_marks > MAX_MARKS:
                    raise HTTPException(400, "That's too many marks for one go")
                r = _rect(m)
                if m.get("kind") == "black":
                    blacked.setdefault(i, []).append(r)
                elif m.get("kind") == "stamp":
                    stamps.append((_stamp(m.get("image")), r))
                else:
                    raise HTTPException(400, "bad mark")
            if stamps:
                stamped[i] = stamps
        first = next(iter(srcs.values()))[1]
        if blacked:
            # nothing hidden comes along: no attachments, comments, bookmarks or details about the file
            buf = io.BytesIO()
            out.save(buf)
            data = buf.getvalue()
            for i, boxes in blacked.items():
                with pikepdf.open(io.BytesIO(_blackout(data, i, boxes))) as one:
                    # into the same page object, so anything that still points at the page finds only this
                    new, old = one.pages[0].obj, out.pages[i].obj
                    for k in list(old.keys()):
                        if k not in ("/Type", "/Parent"):
                            del old[k]
                    old.MediaBox = pikepdf.Array([float(x) for x in new.MediaBox])
                    old.Resources = out.copy_foreign(one.make_indirect(new.Resources))
                    old.Contents = out.copy_foreign(new.Contents)
            out.remove_unreferenced_resources()
        for i, stamps in stamped.items():            # signatures and words go on top of what's blacked out
            _overlay(out, out.pages[i], stamps)
        if not blacked and len(srcs) == 1 and first.docinfo is not None:
            for k in ("/Title", "/Author", "/Subject", "/CreationDate"):
                if k in first.docinfo:
                    out.docinfo[k] = str(first.docinfo[k])
        buf = io.BytesIO()
        out.save(buf, object_stream_mode=pikepdf.ObjectStreamMode.generate, compress_streams=True)
        return buf.getvalue(), [s[0] for s in srcs.values()], bool(blacked)
    finally:
        for _, s in srcs.values():
            s.close()
        out.close()


def _write(full: str, data: bytes, last: Callable[[], None] | None = None) -> str:
    """A new file, which never goes over another one: a name that's taken gets (2). Where it is. With `last` it's put
    in place of the file that's there: that is called when everything is ready, just before, and can still refuse.
    It belongs to whoever that file does, or for a new one its folder, and opens for the same people."""
    with files._disk():
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(full), prefix=".onenas-upload-")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            organize.match_owner(tmp, full if last else os.path.dirname(full))
            if not last:
                return organize.place(tmp, full)
            last()
            os.replace(tmp, full)
            return full
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise


def replace(c, it: dict[str, Any], data: bytes) -> None:
    """Put a changed PDF in place of the original, which is kept as an earlier version. The change was
    made from the file as it was read (it["state"], from _source): if somebody else has saved it
    since, nothing is written."""
    from . import extract, versions
    files._guard(c, it["path"])
    accounts.check_path(it["path"])
    accounts.need("organize", it["path"])
    if it["ext"] != ".pdf":
        raise HTTPException(400, "Only a PDF can be replaced; save a new file instead")
    _still(it)
    it["hash"] = extract.file_hash(it["full"], os.path.getsize(it["full"]))
    it["mtime"] = datetime.fromtimestamp(os.path.getmtime(it["full"]), timezone.utc)
    it["size"] = os.path.getsize(it["full"])
    if not versions.save_current(c, it):
        raise HTTPException(409, "Its earlier version couldn't be kept, so it wasn't changed. Save a new file instead")
    _write(it["full"], data, lambda: _still(it))       # keeping the version took a while: one more look before the swap


def _all_listed(it: dict[str, Any]) -> None:
    """Refuse to put pages in place of a PDF that has more pages than info() lists. What is saved is
    made of listed pages only, so every page after them would be gone from the file."""
    if it["ext"] != ".pdf":
        return                                 # replace() says that only a PDF can be replaced
    with _open(it) as pdf:
        n = len(pdf.pages)
    if n > MAX_PAGES:
        raise HTTPException(400, f"{it['name']} has {n:,} pages and only the first {MAX_PAGES:,} can be changed here, "
                                 "so it can't be replaced. Save a new file instead")


def save_new(c, folder: str, name: str, data: bytes) -> str:
    """A new PDF in that folder, never over another file. Returns its path. Its name is made from another file's as a rule,
    and what nobody sees in that one becomes a space here: it isn't refused for it, as a name that's typed is."""
    rel_dir, full_dir = files._abs(folder)
    accounts.need("add", organize.posixpath.join(rel_dir, "x"))
    files._guard(c, organize.posixpath.join(rel_dir, "x"))
    files._not_ours(organize.posixpath.join(rel_dir, "x"))
    if not os.path.isdir(full_dir):
        raise HTTPException(400, "Pick an existing folder")
    dest = _write(os.path.join(full_dir, files._name((name if name.lower().endswith(".pdf") else name + ".pdf").translate(organize.UNSEEN))), data)
    return os.path.relpath(dest, os.path.realpath(config.DATA_ROOT))


@router.post("/api/pdf/save")
def save(request: Request, body: dict = Body(...)):
    """{pages: [...], name, folder} makes a new file; {pages, replace: id} changes that PDF, keeping its earlier version.
    With seen: {item id: the `state` it was opened in}, nothing is saved when one of those files has changed since."""
    seen = body["seen"] if isinstance(body.get("seen"), dict) else {}
    with db.connect() as c:
        if body.get("replace"):
            _all_listed(_source(c, body["replace"]))       # before the work of making it
        data, srcs, blacked = build(c, body.get("pages") or [], seen)
        if body.get("replace"):
            it = _source(c, body["replace"])
            as_opened(it, seen.get(str(it["id"])))
            # build() read its pages a while ago: replace() refuses when the file is another one since then
            it["state"] = next((s["state"] for s in srcs if s["id"] == it["id"]), it["state"])
            replace(c, it, data)
            rel = it["path"]
        else:
            folder = str(body.get("folder") if body.get("folder") is not None else organize.posixpath.dirname(srcs[0]["path"]))
            rel = save_new(c, folder, str(body.get("name") or os.path.splitext(srcs[0]["name"])[0] + " (edited)"), data)
        iid = scanner.index_one(c, rel)
    activity.log("move", f"{'Changed' if body.get('replace') else 'Made'} {rel} with PDF tools" + (" (parts blacked out)" if blacked else ""), request)
    return {"id": iid, "path": rel, "name": os.path.basename(rel), "bytes": len(data)}


@router.post("/api/pdf/split")
def split(request: Request, body: dict = Body(...)):
    """One PDF into several: {item, every: 2} or {item, parts: [[0, 1], [2]]} (pages from 0)."""
    with db.connect() as c:
        it = _source(c, body.get("item"))
        with _open(it) as pdf:
            n = len(pdf.pages)
        if body.get("every"):
            try:
                k = max(1, int(body["every"]))
            except (TypeError, ValueError, OverflowError):
                raise HTTPException(400, "How many pages each?")
            parts = [list(range(i, min(n, i + k))) for i in range(0, n, k)]
        else:
            parts = body.get("parts") or []
            if not isinstance(parts, list) or not all(isinstance(p, list) and p and all(isinstance(x, int) and 0 <= x < n for x in p) for p in parts):
                raise HTTPException(400, "bad pages")
        if not 2 <= len(parts) <= 500:
            raise HTTPException(400, "That makes one file, or more than 500")
        if any(len(p) > MAX_PAGES for p in parts):     # said now, not after the parts before it are written
            raise HTTPException(400, f"A PDF made here can have {MAX_PAGES:,} pages at most. Put fewer pages in each file")
        rel_dir, full_dir = files._abs(organize.posixpath.dirname(it["path"]))
        accounts.need("add", organize.posixpath.join(rel_dir, "x"))
        files._guard(c, it["path"])
        stem, made = os.path.splitext(it["name"])[0].translate(organize.UNSEEN), []         # as in save_new
        for i, p in enumerate(parts, 1):
            data, _, _ = build(c, [{"item": it["id"], "page": x} for x in p])
            dest = _write(os.path.join(full_dir, files._name(f"{stem} - part {i:0{len(str(len(parts)))}d}.pdf")), data)
            rel = os.path.relpath(dest, os.path.realpath(config.DATA_ROOT))
            made.append({"id": scanner.index_one(c, rel), "path": rel})
    activity.log("move", f"Split {it['path']} into {len(made)} files", request)
    return {"made": made}
