"""Filling in PDF forms: the real fields (text, boxes to tick, choices), not text laid on top.

GET /api/pdf/{id}/form lists the fields with where each one is on its page; POST /api/pdf/fill
writes the answers into the PDF and draws them, because many viewers show only what's drawn.
The drawing is done here (Helvetica, sized to fit, aligned and spaced as the form asks). A locked
copy has the answers drawn into the page and no fields left, so nobody can change them.
"""
from __future__ import annotations

import io
import logging
import os
import re
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request

from . import activity, db, organize, pdf_tools, scanner

log = logging.getLogger("onenas.pdf_forms")
router = APIRouter()
MAX_FIELDS = 3000
READONLY, REQUIRED, MULTILINE, PASSWORD, COMB, MULTI, EDIT = 1, 1 << 1, 1 << 12, 1 << 13, 1 << 24, 1 << 21, 1 << 18
FONTS = ("/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")          # Liberation Sans is as wide as Helvetica, letter by letter


# ---------------------------------------------------------------- finding the fields
def _owner_of(obj) -> Any:
    """The field a box on the page belongs to: itself, or the parent that has the name."""
    for _ in range(20):
        if "/T" in obj or "/Parent" not in obj:
            return obj
        obj = obj["/Parent"]
    return obj


def _states(w) -> list[str]:
    try:
        return [str(k) for k in w["/AP"]["/N"].keys() if str(k) != "/Off"] if "/AP" in w and "/N" in w["/AP"] else []
    except (AttributeError, TypeError, ValueError, KeyError):
        return []


def _place(page, rect) -> tuple[float, float, float, float]:
    """A box on the page as fractions of the page as it shows, from its top left."""
    b = [float(x) for x in page.cropbox]
    x0, x1 = sorted((b[0], b[2]))
    y0, y1 = sorted((b[1], b[3]))
    w, h = max(1e-6, x1 - x0), max(1e-6, y1 - y0)
    r = [float(x) for x in rect]
    u0, u1 = sorted(((r[0] - x0) / w, (r[2] - x0) / w))
    v0, v1 = sorted(((y1 - r[1]) / h, (y1 - r[3]) / h))
    turn = pdf_tools._inherited(page) % 360
    if turn == 90:
        u0, u1, v0, v1 = 1 - v1, 1 - v0, u0, u1
    elif turn == 180:
        u0, u1, v0, v1 = 1 - u1, 1 - u0, 1 - v1, 1 - v0
    elif turn == 270:
        u0, u1, v0, v1 = v0, v1, 1 - u1, 1 - u0
    return round(u0, 5), round(v0, 5), round(u1 - u0, 5), round(v1 - v0, 5)


def _collect(pdf, more: int = 0) -> dict[str, dict[str, Any]]:
    """Every field by its full name: what it is, its value, and its boxes on the pages. MAX_FIELDS of them at
    most, and `more` than that for who wants to know whether there are any after those."""
    out: dict[str, dict[str, Any]] = {}
    form = pdf.acroform
    if not form.exists:
        return out
    for n, page in enumerate(pdf.pages):
        for a in form.get_widget_annotations_for_page(page):
            w = a.obj
            try:
                f = form.get_field_for_annotation(a)
                name = f.fully_qualified_name
                if int(w.get("/F", 0)) & 2 or "/Rect" not in w or f.is_pushbutton or not f.field_type:
                    continue                                              # hidden, or a button
                kind = "text" if f.is_text else "check" if f.is_checkbox else "radio" if f.is_radio_button else "choice" if f.is_choice else "sign" if str(f.field_type) == "/Sig" else ""
                if not kind or (kind == "text" and f.flags & PASSWORD):
                    continue
                on = _states(w)
                box = {"page": n, "rect": _place(page, w["/Rect"]), "on": on[0][1:] if on else ("Yes" if kind in ("check", "radio") else ""), "obj": w, "field": f}
                x = out.get(name)
                if x:
                    x["boxes"].append(box)
                    continue
                if len(out) >= MAX_FIELDS + more:
                    return out
                own = _owner_of(w)
                v = f.value
                if kind in ("check", "radio"):
                    value = str(v)[1:] if v is not None and str(v).startswith("/") and str(v) != "/Off" else ""
                else:
                    value = f.value_as_string if v is not None else ""
                opts = []
                if kind == "choice":
                    for o in f.get_inheritable_field_value("/Opt") or []:
                        import pikepdf
                        opts.append([str(o[0]), str(o[1])] if isinstance(o, pikepdf.Array) and len(o) > 1 else [str(o), str(o)])
                mx = f.get_inheritable_field_value("/MaxLen")
                out[name] = {"name": name, "kind": kind, "label": (f.alternate_name or f.partial_name or name).strip()[:200], "value": value, "boxes": [box], "options": opts[:500],
                             "multiline": bool(kind == "text" and f.flags & MULTILINE), "max": int(mx) if mx is not None and int(mx) > 0 else None,
                             "comb": bool(kind == "text" and f.flags & COMB and mx), "required": bool(f.flags & REQUIRED), "readonly": bool(f.flags & READONLY),
                             "edit": bool(kind == "choice" and f.flags & EDIT), "own": own}
            except Exception as e:                                         # one broken field doesn't spoil the rest
                log.info("form field: %s", e)
    return out


def count(pdf) -> int:
    try:
        return sum(1 for f in _collect(pdf).values() if f["kind"] != "sign" and not f["readonly"])
    except Exception as e:
        log.info("form: %s", e)
        return 0


@router.get("/api/pdf/{item_id}/form")
def fields(item_id: int):
    with db.connect() as c:
        it = pdf_tools._source(c, item_id)
    if it["ext"] != ".pdf":
        raise HTTPException(400, "Only a PDF can have a form")
    with pdf_tools._open(it) as pdf:
        fs = _collect(pdf, 1)
        listed = list(fs.values())[:MAX_FIELDS]
        af = pdf.Root.get("/AcroForm") if "/AcroForm" in pdf.Root else {}
        if not fs and "/XFA" in af:
            raise HTTPException(409, "This form only works in Adobe Reader (it's an older kind called XFA). Fill it in there, or print it to a PDF first")
        return {"id": it["id"], "name": it["name"], "path": it["path"], "sums": "/CO" in af, "state": it["state"], "more": len(fs) > len(listed),
                "pages": [[round(x, 1) for x in pdf_tools._size(p)] for p in pdf.pages],       # every one: a box on a page that isn't listed can't be seen
                "fields": [{**{k: v for k, v in f.items() if k not in ("own", "boxes")}, "boxes": [{k: b[k] for k in ("page", "rect", "on")} for b in f["boxes"]]} for f in listed]}


# ---------------------------------------------------------------- drawing the answers
def _font(size: float):
    from PIL import ImageFont
    for p in FONTS:
        if os.path.exists(p):
            return ImageFont.truetype(p, 100), size / 100
    return None, size * 0.5


def _width(t: str, size: float) -> float:
    f, k = _font(size)
    return f.getlength(t) * k if f else len(t) * k


def _wrap(text: str, size: float, room: float) -> list[str]:
    out = []
    for para in text.split("\n"):
        line = ""
        for word in para.split(" "):
            while _width(word, size) > room and len(word) > 1:              # a word longer than the box
                cut = next((i for i in range(len(word) - 1, 0, -1) if _width(word[:i], size) <= room), 1)
                if line:
                    out.append(line)
                    line = ""
                out.append(word[:cut])
                word = word[cut:]
            t = f"{line} {word}" if line else word
            if line and _width(t, size) > room:
                out.append(line)
                line = word
            else:
                line = t
        out.append(line)
    return out


def _esc(t: str) -> bytes:
    return t.encode("cp1252", "replace").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def _numbers(o) -> list[float]:
    try:
        return [float(x) for x in o or []]
    except (TypeError, ValueError):
        return []


def _color(v: list[float], stroke: bool = False) -> str:
    op = {1: "g", 3: "rg", 4: "k"}.get(len(v))
    return " ".join(f"{x:.3f}" for x in v) + " " + (op.upper() if stroke else op) if op else ""


def _draw(pdf, f: dict[str, Any], box: dict[str, Any], text: str) -> None:
    """Give one box the look of its answer."""
    import pikepdf
    from pikepdf import Array, Dictionary, Name
    w = box["obj"]
    r = _numbers(w["/Rect"])
    bw, bh = abs(r[2] - r[0]), abs(r[3] - r[1])
    mk = w.get("/MK") if "/MK" in w else Dictionary()
    turn = int(mk.get("/R", 0)) % 360
    if turn in (90, 270):
        bw, bh = bh, bw
    da = str(box["field"].default_appearance or "")
    m = re.search(r"([\d.]+)\s+Tf", da)
    size = float(m.group(1)) if m else 0.0
    ink = next((x.group(0) for x in re.finditer(r"(?:[\d.]+\s+){1,4}(?:g|rg|k)\b", da)), "0 g")
    bg, edge = _numbers(mk.get("/BG")), _numbers(mk.get("/BC"))
    line = float(w["/BS"].get("/W", 1)) if "/BS" in w else 1.0
    pad = max(2.0, 2 * line if edge else 2.0)
    out = [b"/Tx BMC q"]
    if bg:
        out.append(f"{_color(bg)} 0 0 {bw:.2f} {bh:.2f} re f".encode())
    if edge and line:
        out.append(f"{_color(edge, True)} {line:g} w {line / 2:g} {line / 2:g} {bw - line:.2f} {bh - line:.2f} re S".encode())
    out.append(f"{line:g} {line:g} {max(0.1, bw - 2 * line):.2f} {max(0.1, bh - 2 * line):.2f} re W n".encode())
    res = Dictionary(Font=Dictionary(Helv=pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica, Encoding=Name.WinAnsiEncoding))))
    q = box["field"].quadding or 0
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if f["multiline"]:
        auto = size <= 0
        size = size or 12.0
        rows = _wrap(text, size, bw - 2 * pad)
        while auto and size > 5 and len(rows) * size * 1.15 > bh - pad:
            size -= 0.5
            rows = _wrap(text, size, bw - 2 * pad)
        top = bh - pad - size * 0.95
    else:
        rows = [text.replace("\n", " ")]
        cells = f["comb"] and f["max"]
        if size <= 0:
            size = max(4.0, min(12.0, (bh - 2 * line) * 0.75))
            while not cells and size > 4 and _width(rows[0], size) > bw - 2 * pad:
                size -= 0.25
        top = (bh - size * 0.72) / 2
    try:
        text.encode("cp1252")
        plain = True
    except UnicodeEncodeError:
        plain = False
    if text and not plain:                       # letters Helvetica doesn't have: a picture of the words
        res["/XObject"] = Dictionary(T=_picture(pdf, rows, size, bw - 2 * pad, q))
        hh = len(rows) * size * 1.25
        out.append(f"q {bw - 2 * pad:.2f} 0 0 {hh:.2f} {pad:g} {(bh - hh) / 2 if not f['multiline'] else bh - pad - hh:.2f} cm /T Do Q".encode())
    elif text:
        out.append(f"BT {ink} /Helv {size:g} Tf".encode())
        if not f["multiline"] and f["comb"] and f["max"]:
            cell, x0 = bw / f["max"], 0.0
            for i, ch in enumerate(rows[0][:f["max"]]):
                x = i * cell + (cell - _width(ch, size)) / 2
                out.append(f"{x - x0:.2f} {top if i == 0 else 0:.2f} Td (".encode() + _esc(ch) + b") Tj")
                x0 = x
        else:
            x0 = 0.0
            for i, row in enumerate(rows):
                free = bw - 2 * pad - _width(row, size)
                x = pad + (free / 2 if q == 1 else free if q == 2 else 0)
                out.append(f"{x - x0:.2f} {top if i == 0 else -size * 1.15:.2f} Td (".encode() + _esc(row) + b") Tj")
                x0 = x
        out.append(b"ET")
    out.append(b"Q EMC")
    ap = pdf.make_stream(b"\n".join(out), Type=Name.XObject, Subtype=Name.Form, BBox=Array([0, 0, bw, bh]), Resources=res)
    if turn:
        ap.Matrix = Array({90: [0, 1, -1, 0, bh, 0], 180: [-1, 0, 0, -1, bw, bh], 270: [0, -1, 1, 0, 0, bw]}.get(turn, [1, 0, 0, 1, 0, 0]))
    if "/AP" in w and isinstance(w["/AP"], pikepdf.Dictionary):
        w["/AP"]["/N"] = ap
    else:
        w["/AP"] = Dictionary(N=ap)


def _picture(pdf, rows: list[str], size: float, room: float, q: int):
    from PIL import Image, ImageDraw, ImageFont
    from pikepdf import Name
    k = 4
    im = Image.new("L", (max(1, int(room * k)), max(1, int(len(rows) * size * 1.25 * k))), 0)
    d = ImageDraw.Draw(im)
    font = ImageFont.truetype(next(p for p in reversed(FONTS) if os.path.exists(p)), int(size * k)) if any(os.path.exists(p) for p in FONTS) else ImageFont.load_default()
    for i, row in enumerate(rows):
        free = im.width - d.textlength(row, font=font)
        d.text((max(0, free / 2 if q == 1 else free if q == 2 else 0), i * size * 1.25 * k), row, font=font, fill=255)
    alpha = pdf.make_stream(im.tobytes(), Type=Name.XObject, Subtype=Name.Image, Width=im.width, Height=im.height, ColorSpace=Name.DeviceGray, BitsPerComponent=8)
    return pdf.make_stream(bytes(im.width * im.height), Type=Name.XObject, Subtype=Name.Image, Width=im.width, Height=im.height, ColorSpace=Name.DeviceGray, BitsPerComponent=8, SMask=alpha)


def _tick(pdf, box: dict[str, Any]) -> None:
    """A box to tick that has no look of its own when it's ticked: a cross."""
    from pikepdf import Array, Dictionary, Name
    w = box["obj"]
    if _states(w):
        return
    r = _numbers(w["/Rect"])
    a, b = abs(r[2] - r[0]), abs(r[3] - r[1])
    on = pdf.make_stream(f"q 1.2 w 2 2 m {a - 2:.2f} {b - 2:.2f} l 2 {b - 2:.2f} m {a - 2:.2f} 2 l S Q".encode(), Type=Name.XObject, Subtype=Name.Form, BBox=Array([0, 0, a, b]), Resources=Dictionary())
    none = pdf.make_stream(b"", Type=Name.XObject, Subtype=Name.Form, BBox=Array([0, 0, a, b]), Resources=Dictionary())
    w["/AP"] = Dictionary(N=Dictionary({"/" + box["on"]: on, "/Off": none}))


def _set(pdf, f: dict[str, Any], v: Any) -> None:
    from pikepdf import Name, String
    own = f["own"]
    if f["kind"] in ("check", "radio"):
        want = str(v or "") if not isinstance(v, bool) else (f["boxes"][0]["on"] if v else "")
        if want and want not in {b["on"] for b in f["boxes"]}:
            raise HTTPException(400, f"“{f['label']}” doesn't have that choice")
        own["/V"] = Name("/" + want) if want else Name.Off
        for b in f["boxes"]:
            if want:
                _tick(pdf, b)
            b["obj"]["/AS"] = Name("/" + want) if want and b["on"] == want else Name.Off
        return
    text = str(v if v is not None else "")[:20000]
    if f["max"] and len(text) > f["max"]:
        raise HTTPException(400, f"“{f['label']}” takes {f['max']} characters at most")
    shown = text
    if f["kind"] == "choice" and text:
        hit = next((o for o in f["options"] if text in o), None)
        if not hit and not f["edit"]:
            raise HTTPException(400, f"“{f['label']}” doesn't have that choice")
        if hit:
            text, shown = hit
    own["/V"] = String(text)
    for k in ("/RV", "/I"):
        if k in own:
            del own[k]
    for b in f["boxes"]:
        _draw(pdf, f, b, shown)


def fill(pdf, values: dict[str, Any], marks: list[Any], lock: bool) -> None:
    fs = _collect(pdf, 1)
    more = len(fs) > MAX_FIELDS                         # boxes that aren't listed, so nobody has seen them here
    if more and lock:
        # Locking draws every box into its page and takes the form away: those too, before anybody could fill them in.
        raise HTTPException(409, "This form has more boxes than are shown here, and locking the answers would close those too, "
                                 "so they couldn't be filled in afterwards. Save it without locking")
    fs = dict(list(fs.items())[:MAX_FIELDS])
    af = pdf.Root["/AcroForm"] if "/AcroForm" in pdf.Root else None
    redraw = af is not None and bool(af.get("/NeedAppearances", False))
    for name, v in values.items():
        f = fs.get(name)
        if not f or f["readonly"] or f["kind"] == "sign":
            continue
        _set(pdf, f, v)
    if redraw:
        for name, f in fs.items():
            if name not in values and f["kind"] in ("text", "choice") and f["value"]:
                shown = next((o[1] for o in f["options"] if o[0] == f["value"]), f["value"])
                for b in f["boxes"]:
                    _draw(pdf, f, b, shown)
    if af is not None:
        # A second copy of the form that would win over ours, and "draw it yourself". That one stays while there are
        # boxes OneNAS doesn't list: it hasn't drawn their answers, and whoever opens the PDF still has to.
        for k in ("/XFA",) if more else ("/XFA", "/NeedAppearances"):
            if k in af:
                del af[k]
    if "/Perms" in pdf.Root:
        del pdf.Root["/Perms"]                          # Adobe's seal on the empty form; it complains once anything changes
    by: dict[int, list[Any]] = {}
    for m in marks[:pdf_tools.MAX_MARKS]:
        try:
            n = int(m["page"])
        except (KeyError, TypeError, ValueError, OverflowError):
            raise HTTPException(400, "bad mark")
        if not 0 <= n < len(pdf.pages) or m.get("kind") != "stamp":
            raise HTTPException(400, "bad mark")
        by.setdefault(n, []).append((pdf_tools._stamp(m.get("image")), pdf_tools._rect(m)))
    if lock:
        pdf.flatten_annotations("screen")
        if "/AcroForm" in pdf.Root:
            del pdf.Root["/AcroForm"]
    for n, st in by.items():
        pdf_tools._overlay(pdf, pdf.pages[n], st)


@router.post("/api/pdf/fill")
def save(request: Request, body: dict = Body(...)):
    """{item, values: {name: answer}, marks (signatures), lock, name | replace: true}. With state (the form's
    `state` as it was opened), nothing is saved when the PDF has changed since."""
    values, marks = body.get("values") or {}, body.get("marks") or []
    if not isinstance(values, dict) or len(values) > MAX_FIELDS:
        raise HTTPException(400, "bad answers")
    if not isinstance(marks, list):
        raise HTTPException(400, "bad mark")
    with db.connect() as c:
        it = pdf_tools._source(c, body.get("item"))
        if it["ext"] != ".pdf":
            raise HTTPException(400, "Only a PDF can have a form")
        pdf_tools.as_opened(it, body.get("state"))
        with pdf_tools._open(it) as pdf:
            fill(pdf, values, marks, bool(body.get("lock")))
            buf = io.BytesIO()
            pdf.save(buf)
        data = buf.getvalue()
        if body.get("replace"):
            pdf_tools.replace(c, it, data)
            rel = it["path"]
        else:
            rel = pdf_tools.save_new(c, organize.posixpath.dirname(it["path"]), str(body.get("name") or os.path.splitext(it["name"])[0] + " (filled in)"), data)
        iid = scanner.index_one(c, rel)
    activity.log("move", f"Filled in {rel}", request)
    return {"id": iid, "path": rel, "name": os.path.basename(rel), "bytes": len(data)}


