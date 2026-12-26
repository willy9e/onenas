"""Scan with your phone: photograph a page, OneNAS finds its edges and straightens it, you adjust the
corners if it guessed wrong, add more pages, and it saves one PDF into the inbox. From there the
inbox makes it searchable and suggests where it belongs, like anything else dropped in.

Pages wait in the cache folder (not on the NAS) until saved, and are cleared after a day."""
import contextlib
import io
import os
import posixpath
import re
import secrets
import tempfile
import time
import unicodedata
from datetime import datetime

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import FileResponse

from . import accounts, activity, config, db, files, organize, prefs

router = APIRouter()
MAX_UPLOAD = 30 * 1024 * 1024
MAX_SIDE = 3200
MAX_PAGES = 60
ID = re.compile(r"^[A-Za-z0-9_-]{16,40}$")


def _dir():
    d = os.path.join(os.environ.get("CACHE_DIR", "/cache"), "capture")
    os.makedirs(d, exist_ok=True)
    now = time.time()
    for n in os.listdir(d):                        # tidy pages nobody saved
        p = os.path.join(d, n)
        try:
            if now - os.path.getmtime(p) > 86400:
                os.unlink(p)
        except OSError:
            pass
    return d


def _path(pid):
    if not isinstance(pid, str) or not ID.match(pid):
        raise HTTPException(400, "bad page")
    p = os.path.join(_dir(), pid + ".jpg")
    if not os.path.isfile(p):
        raise HTTPException(404, "That page is gone. Take it again.")
    return p


def find_page(img):
    """The four corners of the paper in a BGR image, as fractions of its width and height
    (top-left, top-right, bottom-right, bottom-left), and whether it found them."""
    import cv2
    import numpy as np
    h, w = img.shape[:2]
    s = 900 / max(h, w)
    small = cv2.resize(img, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA) if s < 1 else img.copy()
    sh, sw = small.shape[:2]
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (5, 5), 0)
    best = None
    for lo, hi in ((30, 100), (50, 150), (75, 200)):
        edges = cv2.dilate(cv2.Canny(gray, lo, hi), np.ones((3, 3), np.uint8), iterations=2)
        cnts, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for c in sorted(cnts, key=cv2.contourArea, reverse=True)[:8]:
            area = cv2.contourArea(c)
            if area < 0.15 * sw * sh:
                break
            approx = cv2.approxPolyDP(c, 0.02 * cv2.arcLength(c, True), True)
            if len(approx) == 4 and cv2.isContourConvex(approx):
                if best is None or area > best[0]:
                    best = (area, approx.reshape(4, 2).astype("float32"))
                break
        if best:
            break
    if best is None:
        m = 0.0
        return [[m, m], [1 - m, m], [1 - m, 1 - m], [m, 1 - m]], False
    pts = order(best[1])
    return [[round(float(x) / sw, 4), round(float(y) / sh, 4)] for x, y in pts], True


def order(pts):
    import numpy as np
    pts = np.asarray(pts, dtype="float32")
    s, d = pts.sum(axis=1), np.diff(pts, axis=1).ravel()
    return np.array([pts[np.argmin(s)], pts[np.argmin(d)], pts[np.argmax(s)], pts[np.argmax(d)]], dtype="float32")


def straighten(img, corners):
    """Warp the paper flat. corners are fractions, in the order find_page gives."""
    import cv2
    import numpy as np
    h, w = img.shape[:2]
    pts = order([[min(1, max(0, float(x))) * w, min(1, max(0, float(y))) * h] for x, y in corners])
    tl, tr, br, bl = pts
    W = int(max(np.linalg.norm(br - bl), np.linalg.norm(tr - tl)))
    H = int(max(np.linalg.norm(tr - br), np.linalg.norm(tl - bl)))
    if W < 50 or H < 50:
        raise HTTPException(400, "Those corners are too close together")
    dst = np.array([[0, 0], [W - 1, 0], [W - 1, H - 1], [0, H - 1]], dtype="float32")
    return cv2.warpPerspective(img, cv2.getPerspectiveTransform(pts, dst), (W, H), flags=cv2.INTER_CUBIC)


def clean(img):
    """Make paper white and ink dark: even out shadows and lighting, keep it greyscale."""
    import cv2
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    bg = cv2.medianBlur(cv2.dilate(gray, cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9))), 31)
    norm = cv2.divide(gray, bg, scale=255)
    return cv2.normalize(norm, None, 0, 255, cv2.NORM_MINMAX)


@router.post("/api/capture/page")
async def add_page(request: Request):
    """The photo as the request body (image/jpeg, png or heic). Returns where the paper is."""
    from starlette.concurrency import run_in_threadpool as pool
    body = await request.body()
    if not body:
        raise HTTPException(400, "No photo came through")
    if len(body) > MAX_UPLOAD:
        raise HTTPException(413, "That photo is too big (30 MB at most)")
    return await pool(_keep_page, body)     # on a thread: it takes a NAS a second or two, and everybody else would wait along


def _keep_page(body):
    import cv2
    import numpy as np
    from PIL import Image, ImageOps
    try:
        try:
            import pillow_heif
            pillow_heif.register_heif_opener()
            try:
                import pillow_jxl  # noqa: F401  (JPEG XL)
            except Exception:
                pass
        except ImportError:
            pass
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(body))).convert("RGB")
    except Exception:
        raise HTTPException(400, "That isn't a photo OneNAS can read")
    im.thumbnail((MAX_SIDE, MAX_SIDE))
    pid = secrets.token_urlsafe(16)
    with files._disk():
        im.save(os.path.join(_dir(), pid + ".jpg"), "JPEG", quality=90)
    img = cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)
    corners, found = find_page(img)
    return {"id": pid, "width": im.width, "height": im.height, "corners": corners, "found": found}


@router.get("/api/capture/page/{pid}")
def page_image(pid: str):
    return FileResponse(_path(pid), media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})


# A file's name can have 255 bytes, and a scan's gets " (999)" and ".pdf" after it
NAME_BYTES = 240
FLAG_LETTERS = "".join(map(chr, range(0x1F1E6, 0x1F200)))     # a flag is two of these


def _joined(ch):
    """Whether a character belongs to the one before it: an accent or another mark, the selector after
    an emoji, a skin tone, the joiner between the people of a family, a tag (the flag of Wales ends in those)."""
    return (unicodedata.category(ch) in ("Mn", "Mc", "Me") or ch == "\u200d"
            or "\U0001f3fb" <= ch <= "\U0001f3ff" or "\U000e0020" <= ch <= "\U000e007f")


def _name(raw):
    """What a scan is called: at most 120 letters, as ever, and no more bytes than the disk takes for a
    name (in most scripts a letter is two or three bytes, so 120 of them are too many). It's never cut
    inside a letter with its accents, or inside an emoji made of several."""
    whole = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", str(raw or "")).strip(" .")
    whole = whole.encode("utf-8", "ignore").decode("utf-8")        # half of a pair of surrogates can't be written, in a name either
    n = whole[:120].encode("utf-8")[:NAME_BYTES].decode("utf-8", "ignore")
    cut = whole[len(n):len(n) + 1]                                  # the first character that didn't fit, if one didn't
    if cut and (_joined(cut) or n.endswith("\u200d")):
        while n:                                                    # the last letter or emoji goes whole: with its marks,
            while n and _joined(n[-1]):                             # and with what it's joined to
                n = n[:-1]
            n = n[:-1]
            if not n.endswith("\u200d"):
                break
    elif cut and cut in FLAG_LETTERS and (len(n) - len(n.rstrip(FLAG_LETTERS))) % 2:
        n = n[:-1]                                                  # half a flag
    return n.strip(" .") or "Scan " + datetime.now().strftime("%Y-%m-%d %H.%M")


@router.post("/api/capture/save")
def save(request: Request, body: dict = Body(...)):
    """{"pages": [{"id", "corners"}], "name", "color": false} → one PDF in the inbox."""
    import cv2
    from PIL import Image
    pages = body.get("pages")
    if not isinstance(pages, list) or not pages or len(pages) > MAX_PAGES:
        raise HTTPException(400, f"Send 1 to {MAX_PAGES} pages")
    look = body.get("look") or ("color" if body.get("color") else "bw")
    if look not in ("color", "gray", "bw"):
        raise HTTPException(400, "look: color, gray or bw")
    done = []
    for p in pages:
        if not isinstance(p, dict):
            raise HTTPException(400, "bad page")
        img = cv2.imread(_path(p.get("id")))
        c = p.get("corners")
        if not (isinstance(c, list) and len(c) == 4 and all(isinstance(x, list) and len(x) == 2 for x in c)):
            raise HTTPException(400, "each page needs four corners")
        flat = straighten(img, c)
        rot = int(p.get("rotate") or 0) % 360
        if rot in (90, 180, 270):
            flat = cv2.rotate(flat, {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}[rot])
        if look == "color":
            done.append(Image.fromarray(cv2.cvtColor(flat, cv2.COLOR_BGR2RGB)))
        elif look == "gray":
            done.append(Image.fromarray(cv2.cvtColor(flat, cv2.COLOR_BGR2GRAY)))
        else:
            done.append(Image.fromarray(clean(flat)).convert("L"))
    # Scan's options: a folder of its own, or the inbox (where scans get filed like anything else)
    said = str(body.get("folder") or "")
    asked = organize.picked(said)
    if (why := organize.missing(said)) and said == prefs.mine("scan.folder"):         # tidied already, when it was saved
        raise HTTPException(409, why)
    if asked:
        folder, _ = files._abs(asked)               # not the Trash, nor where a link leads out of the NAS
        accounts.check_path(posixpath.join(folder, "x"))
    elif body.get("review") is False and config.INBOX_FOLDER:
        folder = "Scans"
    else:
        folder = organize.safe_rel(config.INBOX_FOLDER) if config.INBOX_FOLDER else "Scans"
    if not folder:
        folder = "Scans"
    if not asked and not accounts.may("add", posixpath.join(folder, "x")):
        folder = accounts.home_of() or folder           # an account that adds no files elsewhere keeps its scans in its own folder
    accounts.need("add", posixpath.join(folder, "x"))
    name = _name(body.get("name"))
    # A scan goes only where an upload could: not into a locked folder or an app's library. That holds
    # for the inbox and Scans as much as for a folder the request names
    with db.connect() as c:
        files._comes_into(c, folder)
    dest_dir = os.path.join(config.DATA_ROOT, folder)
    # Letter-ish resolution: a page about 8.5 inches wide
    dpi = max(150, min(400, int(done[0].width / 8.5)))
    with files._disk():
        organize.make_dirs(dest_dir)                # a folder that isn't there yet is made, at the top too
        # Made under a name of its own: two scans saved at once are often called the same, after the minute it is
        fd, tmp = tempfile.mkstemp(dir=dest_dir, prefix=".onenas-upload-")
        try:
            with os.fdopen(fd, "w+b") as out:
                done[0].save(out, "PDF", save_all=True, append_images=done[1:], resolution=dpi)
            organize.match_owner(tmp, dest_dir)
            dest = organize.place(tmp, os.path.join(dest_dir, name + ".pdf"))
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
    for p in pages:
        try:
            os.unlink(_path(p.get("id")))
        except (HTTPException, OSError):
            pass
    rel = os.path.relpath(dest, config.DATA_ROOT)
    with db.connect() as c:
        db.set_state(c, "scan_requested", "1")
    activity.log("move", f"Scanned {len(done)} page{'s' if len(done) != 1 else ''} into {rel}", request)
    return {"path": rel, "pages": len(done), "inbox": bool(config.INBOX_FOLDER) and folder == organize.safe_rel(config.INBOX_FOLDER)}
