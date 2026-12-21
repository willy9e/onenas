"""Camera RAW files (Sony ARW, Canon CR3/CR2, Nikon NEF, Fujifilm RAF, DNG, …).

RAW files are photos, not documents: they're never sent to the AI. OneNAS reads two things:
  - a preview picture: the full-size JPEG most cameras embed in the RAW file (fast, no decoding);
    if there isn't one, LibRaw decodes the RAW at half size
  - camera details: make, model, lens, exposure, date taken and GPS (so geotagged RAWs show on
    the map), from the file's EXIF
"""
import io
import logging
from datetime import datetime

log = logging.getLogger("onenas.raw")

try:
    import rawpy
except Exception:  # library missing: RAW files are still indexed, just without previews
    rawpy = None  # type: ignore[assignment]
try:
    import exifread
except Exception:
    exifread = None  # type: ignore[assignment]

# Brand for each RAW extension, for display ("Sony RAW")
BRANDS = {
    ".arw": "Sony", ".srf": "Sony", ".sr2": "Sony",
    ".cr3": "Canon", ".cr2": "Canon", ".crw": "Canon",
    ".nef": "Nikon", ".nrw": "Nikon",
    ".raf": "Fujifilm",
    ".orf": "OM System / Olympus", ".ori": "OM System / Olympus",
    ".rw2": "Panasonic", ".raw": "Panasonic / Leica",
    ".pef": "Pentax", ".ptx": "Pentax",
    ".rwl": "Leica", ".dng": "DNG",
    ".srw": "Samsung",
    ".3fr": "Hasselblad", ".fff": "Hasselblad",
    ".iiq": "Phase One", ".mos": "Leaf", ".mef": "Mamiya",
    ".x3f": "Sigma",
    ".dcr": "Kodak", ".kdc": "Kodak", ".dcs": "Kodak",
    ".mrw": "Minolta", ".erf": "Epson",
    ".gpr": "GoPro",
}


# ---------------------------------------------------------------- preview picture
def _rotate_for_flip(im, flip):
    # LibRaw's flip: 3 = 180°, 5 = 90° counter-clockwise, 6 = 90° clockwise
    return {3: lambda i: i.rotate(180), 5: lambda i: i.rotate(90, expand=True),
            6: lambda i: i.rotate(-90, expand=True)}.get(flip, lambda i: i)(im)


def preview(path):
    """A PIL image of the photo, the right way up. Raises if it can't be read."""
    from PIL import Image, ImageOps
    if rawpy is None:
        raise RuntimeError("RAW support (rawpy) isn't installed")
    with rawpy.imread(path) as raw:
        flip = getattr(raw.sizes, "flip", 0)
        try:
            th = raw.extract_thumb()
        except (rawpy.LibRawNoThumbnailError, rawpy.LibRawUnsupportedThumbnailError):
            th = None
        if th is not None and th.format == rawpy.ThumbFormat.JPEG:
            im = Image.open(io.BytesIO(th.data))
            im.load()
            if im.getexif().get(0x0112, 1) != 1:     # the JPEG knows its own orientation
                return ImageOps.exif_transpose(im)
            return _rotate_for_flip(im, flip)
        if th is not None and th.format == rawpy.ThumbFormat.BITMAP:
            return _rotate_for_flip(Image.fromarray(th.data), flip)  # type: ignore[arg-type]  # a BITMAP thumbnail is an array
        # No embedded preview: decode the RAW itself (slower; half size is plenty for a preview)
        rgb = raw.postprocess(half_size=True, use_camera_wb=True, no_auto_bright=False, output_bps=8)
        return Image.fromarray(rgb)          # postprocess already applies the rotation


# ---------------------------------------------------------------- camera details
def _num(v):
    try:
        return float(v.num) / float(v.den) if hasattr(v, "num") else float(v)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _gps(tags):
    def coord(key, ref_key):
        t = tags.get(key)
        if not t or not getattr(t, "values", None) or len(t.values) < 3:
            return None
        d, m, s = (_num(x) for x in t.values[:3])
        if None in (d, m, s):
            return None
        val = d + m / 60 + s / 3600
        ref = str(tags.get(ref_key) or "").strip().upper()
        return -val if ref in ("S", "W") else val
    lat, lon = coord("GPS GPSLatitude", "GPS GPSLatitudeRef"), coord("GPS GPSLongitude", "GPS GPSLongitudeRef")
    if lat is None or lon is None or (lat == 0 and lon == 0) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return round(lat, 6), round(lon, 6)


WANTED = {
    "Image Make": "Make", "Image Model": "Model", "EXIF LensModel": "Lens",
    "EXIF DateTimeOriginal": "DateTimeOriginal", "EXIF ISOSpeedRatings": "ISO",
    "EXIF ExposureTime": "ExposureTime", "EXIF FNumber": "FNumber", "EXIF FocalLength": "FocalLength",
}


def _from_exifread(path):
    if exifread is None:
        return {}
    with open(path, "rb") as f:
        return exifread.process_file(f, details=False, extract_thumbnail=False) or {}


def _from_embedded_jpeg(path):
    """Fallback for formats exifread can't parse (e.g. Canon CR3): the EXIF of the embedded JPEG."""
    if rawpy is None:
        return {}
    from PIL import Image
    from PIL.ExifTags import GPS, IFD
    with rawpy.imread(path) as raw:
        th = raw.extract_thumb()
    if th.format != rawpy.ThumbFormat.JPEG:
        return {}
    ex = Image.open(io.BytesIO(th.data)).getexif()
    out = {}
    names = {271: "Make", 272: "Model"}
    for tag, name in names.items():
        if ex.get(tag):
            out[name] = str(ex[tag]).strip()
    sub = ex.get_ifd(IFD.Exif)
    for tag, name in ((0xA434, "Lens"), (0x9003, "DateTimeOriginal"), (0x8827, "ISO"),
                      (0x829A, "ExposureTime"), (0x829D, "FNumber"), (0x920A, "FocalLength")):
        if sub.get(tag) is not None:
            out[name] = str(sub[tag]).strip()
    g = ex.get_ifd(IFD.GPSInfo)
    try:
        lat = sum(float(x) / d for x, d in zip(g[GPS.GPSLatitude], (1, 60, 3600)))
        lon = sum(float(x) / d for x, d in zip(g[GPS.GPSLongitude], (1, 60, 3600)))
        lat = -lat if str(g.get(GPS.GPSLatitudeRef, "N")).upper() == "S" else lat
        lon = -lon if str(g.get(GPS.GPSLongitudeRef, "E")).upper() == "W" else lon
        if (lat or lon) and -90 <= lat <= 90 and -180 <= lon <= 180:
            out["geo:lat"], out["geo:long"] = str(round(lat, 6)), str(round(lon, 6))
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        pass
    return out


def metadata(path, ext):
    """Camera details as a flat dict. GPS uses the same keys as other files (geo:lat / geo:long)
    so geotagged RAW photos appear on the map."""
    out = {"RAW format": f"{BRANDS.get(ext.lower(), 'Camera')} RAW ({ext.lstrip('.').upper()})"}
    try:
        tags = _from_exifread(path)
    except Exception as e:
        log.debug("exifread failed on %s: %s", path, e)
        tags = {}
    if tags:
        for k, name in WANTED.items():
            if k in tags and str(tags[k]).strip():
                out[name] = str(tags[k]).strip()
        g = _gps(tags)
        if g:
            out["geo:lat"], out["geo:long"] = str(g[0]), str(g[1])
    if "Model" not in out or "geo:lat" not in out:
        try:
            for k, v in _from_embedded_jpeg(path).items():
                out.setdefault(k, v)
        except Exception as e:
            log.debug("no embedded EXIF in %s: %s", path, e)
    for key, fmt in (("FNumber", "f/{:.1f}"), ("FocalLength", "{:.0f} mm")):
        v = out.get(key, "")
        try:
            if v:
                a, _, b = v.partition("/")
                out[key] = fmt.format(float(a) / float(b or 1))
        except (ValueError, ZeroDivisionError):
            pass
    if "DateTimeOriginal" in out:
        try:
            out["DateTimeOriginal"] = datetime.strptime(out["DateTimeOriginal"][:19], "%Y:%m:%d %H:%M:%S").isoformat()
        except ValueError:
            pass
    return out
