"""Small JPEG thumbnails for images and PDFs, cached on disk."""
import os
import subprocess
import tempfile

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
    Image = None


def _cache_path(item, size=SIZE):
    stamp = int(item["mtime"].timestamp()) if item.get("mtime") else 0
    os.makedirs(CACHE_DIR, exist_ok=True)
    return os.path.join(CACHE_DIR, f"{item['id']}-{stamp}{'' if size == SIZE else f'-{size}'}.jpg")


def can_thumb(item):
    ext = item.get("ext") or ""
    return (ext in PIL_EXT or ext == ".pdf" or ext in config.RAW_EXT
                                            or ext in formats.THUMB_EXT)


def thumb_exts():
    return sorted(PIL_EXT | {".pdf"} | config.RAW_EXT | formats.THUMB_EXT)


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
    with tempfile.TemporaryDirectory() as td:
        prefix = os.path.join(td, "p")
        subprocess.run(["pdftoppm", "-jpeg", "-f", "1", "-l", "1", "-scale-to", str(size),
                        "-singlefile", src, prefix], check=True, timeout=60,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.replace(prefix + ".jpg", out)


def get(item, size=SIZE):
    """Path to a cached thumbnail, generating it if needed; None if not possible."""
    if not can_thumb(item):
        return None
    out = _cache_path(item, size)
    if os.path.exists(out):
        return out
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
        elif item["ext"] in config.RAW_EXT:
            _raw(src, tmp, size)
        elif item["ext"] in formats.THUMB_EXT:
            im = formats.thumbnail(src, item["ext"], size)
            if im is None:
                return None
            if im.mode in ("RGBA", "LA", "P"):
                im = im.convert("RGBA")
                bg = Image.new("RGB", im.size, (255, 255, 255))
                bg.paste(im, mask=im.split()[-1])
                im = bg
            _save(im, tmp, size)
        else:
            _image(src, tmp, size)
        os.replace(tmp, out)
        return out
    except Exception:
        return None
