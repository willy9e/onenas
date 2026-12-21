"""Small JPEG thumbnails for images, PDFs, documents and more, cached on disk.

A file that can't be drawn leaves a .none marker beside where its thumbnail would be, holding the
reason, so it isn't tried again on every view (it is when the file changes) and /api/thumb/<id>?why=1
can say why."""
import os
import subprocess
import tempfile
import threading
import time

from . import config, formats, raw

CACHE_DIR = os.environ.get("CACHE_DIR", "/cache")
SIZE = 400
LARGE = 1600            # for the preview panel
MAX_SOURCE_BYTES = 400 * 1024 * 1024      # big RAW files (100+ MP) are fine: only the preview is read

PIL_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".heic", ".heif"}

try:
    from PIL import Image, ImageOps
    try:
        from pillow_heif import register_heif_opener
        register_heif_opener()
    except Exception:  # HEIC support is optional
        pass
except Exception:  # Pillow missing: no image thumbnails
    Image = None  # type: ignore[assignment]


# Raised when how a type's thumbnail is made changes, so old cached ones are made again
VIDEO_THUMB_VERSION = "v2"     # v2: a frame a tenth of the way in, skipping black ones


_REMOTE = threading.Semaphore(2)   # at most two videos read from Immich at once


def immich_video_frame(asset_id):
    """A thumbnail made from an Immich video's original when Immich has none (a codec it
    couldn't read, or still processing). Cached, so each video is read once."""
    from .connectors import immich
    path = os.path.join(CACHE_DIR, f"immich-{asset_id}-{VIDEO_THUMB_VERSION}.jpg")
    if os.path.exists(path):
        return path
    miss = path + ".none"
    if os.path.exists(miss) and time.time() - os.path.getmtime(miss) < 6 * 3600:
        return None                     # tried recently and failed: don't hammer Immich
    os.makedirs(CACHE_DIR, exist_ok=True)
    url, headers = immich.original_url(asset_id)
    with _REMOTE:
        if os.path.exists(path):
            return path
        im = formats.video_frame(url, SIZE, headers=headers, timeout=25)
        if im is None:
            open(miss, "w").close()
            return None
        im = im.convert("RGB")
        im.thumbnail((SIZE, SIZE))
        im.save(path + ".tmp", "JPEG", quality=82)
        os.replace(path + ".tmp", path)
    return path


def _cache_path(item, size=SIZE):
    stamp = int(item["mtime"].timestamp()) if item.get("mtime") else 0
    ver = f"-{VIDEO_THUMB_VERSION}" if (item.get("ext") or "").lower() in formats.VIDEO_EXT else ""
    os.makedirs(CACHE_DIR, exist_ok=True)
    return os.path.join(CACHE_DIR, f"{item['id']}-{stamp}{ver}{'' if size == SIZE else f'-{size}'}.jpg")


# Plain text and code: the first lines, drawn as a page
TEXT_EXT = {".txt", ".md", ".markdown", ".log", ".csv", ".tsv", ".json", ".yaml", ".yml", ".toml", ".ini", ".conf",
            ".cfg", ".sh", ".bash", ".zsh", ".py", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".css", ".scss", ".html",
            ".htm", ".xml", ".sql", ".go", ".rs", ".java", ".c", ".h", ".cpp", ".hpp", ".cs", ".rb", ".php",
            ".swift", ".kt", ".ps1", ".bat", ".srt", ".vtt", ".tex", ".r", ".lua", ".pl", ".env", ".properties"}
# Documents that may hold their own preview picture; else their text, drawn as a page
DOC_TEXT_EXT = {".doc", ".docx", ".odt", ".rtf", ".pages", ".xls", ".xlsx", ".xlsm", ".ods", ".numbers",
                ".ppt", ".pptx", ".odp", ".key", ".eml", ".msg", ".epub", ".mobi"}
NONE_FOR = 6 * 3600        # a failed thumbnail is tried again after this long


def can_thumb(item):
    ext = item.get("ext") or ""
    return (ext in PIL_EXT or ext == ".pdf" or ext in config.RAW_EXT
            or ext in formats.THUMB_EXT or ext in TEXT_EXT or ext in DOC_TEXT_EXT)


def thumb_exts():
    return sorted(PIL_EXT | {".pdf"} | config.RAW_EXT | formats.THUMB_EXT | TEXT_EXT | DOC_TEXT_EXT)


def _save(im, out, size):
    im.thumbnail((size, size))
    if im.mode not in ("RGB", "L"):
        im = im.convert("RGB")
    im.save(out, "JPEG", quality=82)


def _image(src, out, size=SIZE):
    with Image.open(src) as im:
        _save(ImageOps.exif_transpose(im), out, size)


def _raw(src, out, size=SIZE):
    _save(raw.preview(src), out, size)


def _pdf(src, out, size=SIZE):
    """The first page: pdfium (Chrome's PDF engine) first, then poppler, then Ghostscript."""
    errors = []
    try:
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(src)
        try:
            page = doc[0]
            w, h = page.get_size()
            im = page.render(scale=max(0.1, min(4.0, size / max(w, h, 1)))).to_pil()
        finally:
            doc.close()
        _save(im, out, size)
        return
    except Exception as e:
        errors.append(f"pdfium: {type(e).__name__}: {e}"[:200])
    with tempfile.TemporaryDirectory() as td:
        prefix = os.path.join(td, "p")
        r = subprocess.run(["pdftoppm", "-jpeg", "-f", "1", "-l", "1", "-scale-to", str(size), "-singlefile", src, prefix],
                           timeout=60, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if r.returncode == 0 and os.path.exists(prefix + ".jpg"):
            os.replace(prefix + ".jpg", out)
            return
        errors.append(f"pdftoppm: {r.stderr.decode(errors='replace').strip()[:200] or r.returncode}")
        gs = os.path.join(td, "g.jpg")
        r = subprocess.run(["gs", "-q", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-sDEVICE=jpeg", "-dFirstPage=1", "-dLastPage=1",
                            "-r100", "-o", gs, src], timeout=60, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if r.returncode == 0 and os.path.exists(gs) and Image is not None:
            with Image.open(gs) as im:
                _save(im, out, size)
            return
        errors.append(f"ghostscript: {r.stderr.decode(errors='replace').strip()[:200] or r.returncode}")
    raise RuntimeError("; ".join(errors))


def _text_page(text, size=SIZE, title=""):
    """A white page with the first lines of the text, like a document seen from a distance."""
    from PIL import ImageDraw, ImageFont
    W, H = 400, 500
    im = Image.new("RGB", (W, H), (255, 255, 255))
    d = ImageDraw.Draw(im)
    try:
        head, body = ImageFont.load_default(size=19), ImageFont.load_default(size=13)
    except TypeError:                       # Pillow without FreeType
        head = body = ImageFont.load_default()
    y = 26
    if title:
        d.text((26, y), title[:34], fill=(24, 24, 27), font=head)
        y += 34
    lines = []
    for raw_line in (text or "").replace("\t", "    ").splitlines():
        raw_line = raw_line.rstrip()
        while len(raw_line) > 52:
            lines.append(raw_line[:52]); raw_line = raw_line[52:]
        lines.append(raw_line)
        if len(lines) > 40:
            break
    for line in lines:
        if y > H - 24:
            break
        d.text((26, y), line, fill=(90, 90, 98), font=body)
        y += 18
    d.rectangle([0, 0, W - 1, H - 1], outline=(228, 228, 225))
    return im


def _flat(im):
    """Transparent pictures on white."""
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, mask=im.split()[-1])
        return bg
    return im


def _read_text(src, limit=6000):
    with open(src, "rb") as f:
        data = f.read(limit)
    if b"\x00" in data[:2000]:
        return None                          # binary after all
    return data.decode("utf-8", errors="replace")


def why(item, size=SIZE):
    """The reason the last try at this file's thumbnail failed, or None."""
    try:
        with open(_cache_path(item, size) + ".none") as f:
            return f.read() or "unknown"
    except OSError:
        return None


def _failed(out, reason):
    try:
        with open(out + ".none", "w") as f:
            f.write(str(reason)[:600])
    except OSError:
        pass


def get(item, size=SIZE):
    """Path to a cached thumbnail, generating it if needed; None if not possible."""
    if not can_thumb(item):
        return None
    out = _cache_path(item, size)
    if os.path.exists(out):
        return out
    try:
        if time.time() - os.path.getmtime(out + ".none") < NONE_FOR:
            return None
    except OSError:
        pass
    ext = (item.get("ext") or "").lower()
    src = os.path.join(config.DATA_ROOT, item["path"])
    try:
        big_ok = item["ext"] in formats.VIDEO_EXT or item["ext"] in formats.AUDIO_EXT or item["ext"] in (".gcode", ".3mf")
        if os.path.getsize(src) > MAX_SOURCE_BYTES and not big_ok:     # those only read a small part
            return None
        tmp = out + ".tmp.jpg"
        if item["ext"] == ".pdf":
            _pdf(src, tmp, size)
        elif Image is None:
            return None
        elif ext in TEXT_EXT:
            text = _read_text(src)
            if not text or not text.strip():
                _failed(out, "empty or not text"); return None
            _save(_text_page(text, size), tmp, size)
        elif ext in DOC_TEXT_EXT:
            # its own preview picture if it has one, else the words OneNAS read from it
            im = formats.thumbnail(src, ext, size) if ext in formats.THUMB_EXT else None
            if im is None:
                text = (item.get("text") or "").strip()
                if not text:
                    _failed(out, "no preview inside the file, and no text read from it yet"); return None
                im = _text_page(text, size, item.get("title") or "")
            _save(_flat(im), tmp, size)
        elif item["ext"] in config.RAW_EXT:
            _raw(src, tmp, size)
        elif item["ext"] in formats.THUMB_EXT:
            im = formats.thumbnail(src, item["ext"], size)
            if im is None:
                return None
            _save(_flat(im), tmp, size)
        else:
            _image(src, tmp, size)
        os.replace(tmp, out)
        return out
    except Exception as e:
        _failed(out, f"{type(e).__name__}: {e}")
        return None
