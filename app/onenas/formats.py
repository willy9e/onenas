"""Readers for file types that need more than plain text extraction.

Each reader returns a Result: searchable text, metadata, and optionally key-detail fields
(title, dates, amount, …), tags, a category, and whether the AI should still look at it.
`thumbnail()` makes a preview picture for types that have one (or can be drawn).

  3D printing   .3mf .gcode .bgcode .stl .obj .step/.stp   thumbnails, printer/filament/time, size
  Lightroom     .xmp sidecars (and XMP inside JPEG/DNG)     rating, color label, keywords -> tags
  Video         .mp4 .mov …  (ffprobe/ffmpeg)               length, resolution, camera, GPS, frame
  Audio         .mp3 .m4a .flac …  (mutagen)                artist/album/title/year, cover art
  Calendar      .ics                                        events; next one goes to Coming up
  Contacts      .vcf                                        names, companies, phones, emails
  Design        .psd .ai .afdesign .afphoto .sketch .svg   previews
  iWork/Office  .pages .numbers .key .docx .xlsx .pptx      the preview image the app saved
  E-books       .epub                                       cover, title, author (text via Tika)
  GPS tracks    .gpx .kml .kmz                              route on the map, distance, times
  Bank exports  .ofx .qfx .qbo                              bank, period, balance, transactions
  Mail archives .mbox .pst                                  (text via Tika; .mbox counted here)
"""
import io
import json
import logging
import math
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from datetime import date, datetime
from typing import Any
from xml.etree import ElementTree as ET

from . import config

log = logging.getLogger("onenas.formats")

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".wmv", ".webm", ".mts", ".m2ts", ".3gp", ".3g2", ".mpg", ".mpeg", ".mpe", ".m1v", ".m2v", ".mpv", ".flv", ".f4v", ".vob", ".ogv", ".ogm", ".mxf", ".asf", ".divx", ".xvid", ".dv", ".rm", ".rmvb", ".qt", ".mod", ".tod", ".wtv", ".insv", ".lrv", ".360", ".hevc", ".h264", ".y4m", ".avchd"}   # all ffmpeg reads; keep in step with schema.sql
AUDIO_EXT = {".mp3", ".m4a", ".m4b", ".flac", ".wav", ".aac", ".ogg", ".opus", ".wma", ".aiff", ".alac"}
# Given to ffmpeg and ffprobe before every file: the kinds they may take it for. Not playlists (HLS,
# DASH, concat) whatever the file is called: one could name someone else's private video, and be drawn or played as it.
MEDIA_ONLY = ["-format_whitelist", "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,asf,flv,live_flv,mpeg,mpegts,mpegvideo,m4v,h264,hevc,vc1,ivf,obu,mjpeg,dv,mxf,"
              "rm,wtv,ogg,nut,nsv,yuv4mpegpipe,mp3,aac,ac3,eac3,dts,dtshd,truehd,mlp,flac,wav,w64,aiff,caf,ape,wv,tta,mpc,mpc8,amr,au,dsf,iff,aa,aax,gif"]
DESIGN_EXT = {".psd", ".psb", ".ai", ".afdesign", ".afphoto", ".afpub", ".sketch", ".svg"}
IWORK_EXT = {".pages", ".numbers", ".key"}
OFFICE_EXT = {".docx", ".xlsx", ".pptx", ".docm", ".xlsm", ".pptm"}
TRACK_EXT = {".gpx", ".kml", ".kmz"}
FINANCE_EXT = {".ofx", ".qfx", ".qbo"}
MAIL_ARCHIVE_EXT = {".mbox", ".pst", ".ost"}
ZIP_MAX_UNPACKED = 1024 * 1024 * 1024   # don't read inside zips that unpack to more than 1 GB
ZIP_MAX_RATIO = 100                     # or that shrank more than 100x (likely a zip bomb)
ZIP_LIST_MAX = 2000                     # file names kept for search
ZIP_MEMBER_MAX = 64 * 1024 * 1024       # one file read out of a zip-based format (3MF, EPUB, KMZ, previews)

# Types that get a picture (in addition to normal images, RAW and PDF)
THUMB_EXT = ({".3mf", ".gcode", ".bgcode", ".stl", ".obj", ".epub"} | VIDEO_EXT | AUDIO_EXT | DESIGN_EXT
             | IWORK_EXT | OFFICE_EXT)

MAX_STL_TRIANGLES = 200_000


class Result(dict):
    """text, meta, fields, tags, category, ai (still send to the AI?), tika (also run Tika?)"""
    def __init__(self, text=None, meta=None, fields=None, tags=None, category=None, ai=False, tika=False):
        super().__init__(text=text, meta=meta or {}, fields=fields or {}, tags=tags or [],
                         category=category, ai=ai, tika=tika)


def _cat(name):
    return name if name in config.CATEGORIES else None


def _clean(s, n=300):
    return re.sub(r"\s+", " ", str(s or "")).strip()[:n]


# ================================================================ 3D printing
class ZipMemberTooBig(ValueError):
    pass


def _member(z, name, limit=ZIP_MEMBER_MAX):
    """The bytes of one file inside a zip. Refuses one that unpacks to more than `limit`, or a big one
    that shrank more than ZIP_MAX_RATIO times (a zip bomb), so a small file can't fill the memory."""
    info = z.getinfo(name)
    if info.file_size > limit or (info.file_size > 8 * 1024 * 1024 and
                                  info.file_size / max(info.compress_size, 1) > ZIP_MAX_RATIO):
        raise ZipMemberTooBig(f"{name} is too large when unpacked")
    with z.open(info) as f:
        data = f.read(limit + 1)          # the size in the header can lie, so stop reading at the limit
    if len(data) > limit:
        raise ZipMemberTooBig(f"{name} is too large when unpacked")
    return data


def _zip_read(z, *names):
    have = {n.lower(): n for n in z.namelist()}
    for n in names:
        if n.lower() in have:
            return _member(z, have[n.lower()])
    return None


def read_3mf(full):
    meta: dict[str, Any] = {"Format": "3MF project"}
    text: list[str] = []
    with zipfile.ZipFile(full) as z:
        model = _zip_read(z, "3D/3dmodel.model")
        if model:
            for m in re.finditer(rb'<metadata name="([^"]+)"[^>]*>([^<]*)</metadata>', model[:200_000]):
                k, v = m.group(1).decode(errors="ignore"), _clean(m.group(2).decode(errors="ignore"))
                if v and k in ("Title", "Designer", "Description", "Application", "Copyright", "License", "DesignerUserId",
                               "CreationDate", "ModificationDate", "Origin"):
                    meta[k] = v
                    if k in ("Title", "Designer", "Description"):
                        text.append(f"{k}: {v}")
            meta["Objects"] = len(re.findall(rb"<object ", model))
        sl = _zip_read(z, "Metadata/slice_info.config")
        if sl:
            try:
                root = ET.fromstring(sl)
                plates = root.findall("plate")
                secs = grams = 0.0
                fil = []
                for p in plates:
                    md = {m.get("key"): m.get("value") for m in p.findall("metadata")}
                    secs += float(md.get("prediction") or 0)
                    grams += float(md.get("weight") or 0)
                    meta.setdefault("Printer", md.get("printer_model_id") or "")
                    for f in p.findall("filament"):
                        fil.append(f"{f.get('type') or ''} {f.get('color') or ''}".strip())
                if plates:
                    meta["Plates"] = len(plates)
                if secs:
                    meta["Print time"] = _hms(secs)
                if grams:
                    meta["Filament"] = f"{grams:.0f} g"
                if fil:
                    meta["Filament types"] = ", ".join(dict.fromkeys(fil))
            except (ET.ParseError, ValueError):
                pass
        ps = _zip_read(z, "Metadata/project_settings.config")
        if ps:
            try:
                j = json.loads(ps)
                for k, name in (("printer_model", "Printer"), ("filament_type", "Filament types"),
                                ("layer_height", "Layer height")):
                    v = j.get(k)
                    if isinstance(v, list):
                        v = ", ".join(dict.fromkeys(str(x) for x in v))
                    if v and not meta.get(name):
                        meta[name] = str(v)
            except ValueError:
                pass
    meta = {k: v for k, v in meta.items() if v not in ("", None)}
    text += [f"{k}: {v}" for k, v in meta.items() if k in ("Printer", "Filament types", "Print time")]
    return Result("\n".join(text) or None, meta, fields={"title": meta.get("Title")},
                  category=_cat("Projects & Code"), tags=["3d print"])


def _hms(secs):
    secs = int(secs)
    h, m = divmod(secs // 60, 60)
    return f"{h}h {m:02d}m" if h else f"{m}m"


GCODE_KEYS = {"printer_model": "Printer", "filament_type": "Filament types", "layer_height": "Layer height",
              "total filament used [g]": "Filament", "filament used [g]": "Filament", "estimated printing time (normal mode)":
              "Print time", "model printing time": "Print time", "total estimated time": "Print time",
              "nozzle_diameter": "Nozzle", "printer_settings_id": "Printer"}


def _gcode_head_tail(full, head=768 * 1024, tail=128 * 1024):
    with open(full, "rb") as f:
        a = f.read(head)
        f.seek(0, 2)
        size = f.tell()
        b = b""
        if size > head:
            f.seek(max(head, size - tail))
            b = f.read()
    return a.decode("utf-8", "ignore"), b.decode("utf-8", "ignore")


def read_gcode(full, ext):
    meta = {"Format": "Binary G-code" if ext == ".bgcode" else "G-code (sliced print)"}
    if ext == ".bgcode":
        return Result(None, meta, category=_cat("Projects & Code"), tags=["3d print"])
    head, tail = _gcode_head_tail(full)
    for line in (head + "\n" + tail).splitlines():
        if not line.startswith(";"):
            continue
        m = re.match(r";\s*([^=:]+?)\s*[=:]\s*(.+)$", line)
        if m and m.group(1).strip().lower() in GCODE_KEYS:
            name = GCODE_KEYS[m.group(1).strip().lower()]
            v = _clean(m.group(2), 80)
            if name == "Filament" and re.match(r"^[\d.]+$", v):
                v = f"{float(v):.0f} g"
            meta.setdefault(name, v)
        if line.startswith("; generated by") or line.startswith(";Generated with") or line.startswith("; HEADER_BLOCK_START"):
            meta.setdefault("Slicer", _clean(line.lstrip("; "), 60))
    text = "\n".join(f"{k}: {v}" for k, v in meta.items())
    return Result(text, meta, category=_cat("Projects & Code"), tags=["3d print"])


def gcode_thumbnail(full):
    """Slicers (Bambu, Orca, Prusa, Cura plugins) embed base64 PNG/JPG previews at the top."""
    import base64

    from PIL import Image
    head, _ = _gcode_head_tail(full, head=2 * 1024 * 1024, tail=0)
    best = None
    for m in re.finditer(r"; thumbnail(?:_JPG|_PNG)? begin (\d+)x(\d+) \d+\n(.*?); thumbnail(?:_JPG|_PNG)? end", head, re.S):
        w = int(m.group(1))
        if best is None or w > best[0]:
            best = (w, m.group(3))
    if not best:
        return None
    data = base64.b64decode("".join(l.lstrip("; ").strip() for l in best[1].splitlines()))
    im = Image.open(io.BytesIO(data))
    im.load()
    return im


def threemf_thumbnail(full):
    from PIL import Image
    with zipfile.ZipFile(full) as z:
        names = z.namelist()
        pick = [n for n in names if re.match(r"(?i)metadata/(plate_1|thumbnail|top_1|plate_1_small)\.png$", n)]
        pick += [n for n in names if n.lower().endswith((".png", ".jpg")) and "thumbnail" in n.lower()]
        pick += [n for n in names if re.match(r"(?i)metadata/plate_\d+\.png$", n)]
        for n in pick:
            try:
                im = Image.open(io.BytesIO(_member(z, n)))
                im.load()
                return im
            except Exception:
                continue
    return None


def _stl_triangles(full):
    import numpy as np
    size = os.path.getsize(full)
    with open(full, "rb") as f:
        head = f.read(84)
    if len(head) == 84:
        n = int.from_bytes(head[80:84], "little")
        if 84 + n * 50 == size and n:
            dt = np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
            arr = np.memmap(full, dtype=dt, mode="r", offset=84, shape=(n,))
            idx = np.linspace(0, n - 1, min(n, MAX_STL_TRIANGLES)).astype(int)
            return np.array(arr["v"][idx], dtype=np.float32), n
    if size > 60 * 1024 * 1024:
        return None, 0
    with open(full, "r", errors="ignore") as f:
        nums = re.findall(r"vertex\s+([-\d.eE+]+)\s+([-\d.eE+]+)\s+([-\d.eE+]+)", f.read())
    import numpy as np
    v = np.array(nums, dtype=np.float32).reshape(-1, 3, 3) if nums else None
    if v is None:
        return None, 0
    n = len(v)
    if n > MAX_STL_TRIANGLES:
        v = v[np.linspace(0, n - 1, MAX_STL_TRIANGLES).astype(int)]
    return v, n


def _obj_triangles(full):
    import numpy as np
    if os.path.getsize(full) > 80 * 1024 * 1024:
        return None, 0
    verts, faces = [], []
    with open(full, "r", errors="ignore") as f:
        for line in f:
            if line.startswith("v "):
                p = line.split()
                verts.append([float(p[1]), float(p[2]), float(p[3])])
            elif line.startswith("f "):
                ids = [int(t.split("/")[0]) for t in line.split()[1:] if t.split("/")[0].lstrip("-").isdigit()]
                ids = [i - 1 if i > 0 else len(verts) + i for i in ids]
                for k in range(1, len(ids) - 1):
                    faces.append((ids[0], ids[k], ids[k + 1]))
    if not verts or not faces:
        return None, 0
    v = np.array(verts, dtype=np.float32)
    tris = np.array(faces, dtype=np.int64)
    tris = tris[(tris >= 0).all(1) & (tris < len(v)).all(1)]
    tri = v[tris]
    n = len(tri)
    if n > MAX_STL_TRIANGLES:
        tri = tri[np.linspace(0, n - 1, MAX_STL_TRIANGLES).astype(int)]
    return tri, n


def read_mesh(full, ext):
    tri, n = (_stl_triangles if ext == ".stl" else _obj_triangles)(full)
    meta = {"Format": "STL mesh" if ext == ".stl" else "OBJ mesh"}
    if tri is not None and n:
        lo, hi = tri.reshape(-1, 3).min(0), tri.reshape(-1, 3).max(0)
        d = hi - lo
        meta["Triangles"] = f"{n:,}"
        meta["Size"] = f"{d[0]:.1f} × {d[1]:.1f} × {d[2]:.1f}"
    return Result("\n".join(f"{k}: {v}" for k, v in meta.items()), meta, category=_cat("Projects & Code"), tags=["3d model"])


def render_mesh(full, ext, size=512):
    """A shaded isometric drawing of an STL/OBJ (flat shading, painter's order)."""
    import numpy as np
    from PIL import Image, ImageDraw
    tri, n = (_stl_triangles if ext == ".stl" else _obj_triangles)(full)
    if tri is None or not n:
        return None
    pts = tri.reshape(-1, 3)
    pts = pts - (pts.min(0) + pts.max(0)) / 2
    # isometric-ish view: rotate around Z by -45°, then tilt around X by 55°
    a, b = math.radians(-45), math.radians(-55)
    rz = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]], dtype=np.float32)
    rx = np.array([[1, 0, 0], [0, math.cos(b), -math.sin(b)], [0, math.sin(b), math.cos(b)]], dtype=np.float32)
    p = pts @ rz.T @ rx.T
    t = p.reshape(-1, 3, 3)
    nrm = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    ln = np.linalg.norm(nrm, axis=1)
    ok = ln > 0
    t, nrm = t[ok], nrm[ok] / ln[ok][:, None]
    light = np.array([0.35, -0.45, 0.82], dtype=np.float32)
    light /= np.linalg.norm(light)
    shade = np.abs(nrm @ light)
    order = np.argsort(t[:, :, 2].mean(1))           # far to near
    xy = t[:, :, :2]
    span = max(float(xy[..., 0].max() - xy[..., 0].min()), float(xy[..., 1].max() - xy[..., 1].min()), 1e-6)
    scale = size * 0.86 / span
    cx = (xy[..., 0].max() + xy[..., 0].min()) / 2
    cy = (xy[..., 1].max() + xy[..., 1].min()) / 2
    S = size * 2
    im = Image.new("RGB", (S, S), (236, 238, 241))
    dr = ImageDraw.Draw(im)
    base = np.array([74, 128, 191], dtype=np.float32)
    for i in order:
        c = tuple(int(x) for x in np.clip(base * (0.35 + 0.75 * shade[i]), 0, 255))
        poly = [((x - cx) * scale * 2 + S / 2, (cy - y) * scale * 2 + S / 2) for x, y in xy[i]]
        dr.polygon(poly, fill=c)
    return im.resize((size, size), Image.Resampling.LANCZOS)


def read_step(full):
    with open(full, "r", errors="ignore") as f:
        head = f.read(20000)
    meta = {"Format": "STEP CAD model"}
    m = re.search(r"FILE_NAME\s*\(\s*'([^']*)'\s*,\s*'([^']*)'\s*,\s*\(([^)]*)\)\s*,\s*\(([^)]*)\)\s*,\s*'([^']*)'\s*,\s*'([^']*)'", head)
    if m:
        name, stamp, author, org, pre, system = m.groups()
        for k, v in (("Name", name), ("Created", stamp[:19]), ("Author", author.strip("' ")), ("Organization", org.strip("' ")),
                     ("Made with", system or pre)):
            if _clean(v):
                meta[k] = _clean(v, 120)
    d = re.search(r"FILE_DESCRIPTION\s*\(\s*\(\s*'([^']*)'", head)
    if d and _clean(d.group(1)):
        meta["Description"] = _clean(d.group(1))
    parts = re.findall(r"PRODUCT\s*\(\s*'([^']*)'", head)
    if parts:
        meta["Parts"] = ", ".join(dict.fromkeys(p for p in parts if p))[:300]
    return Result("\n".join(f"{k}: {v}" for k, v in meta.items()), meta, category=_cat("Projects & Code"), tags=["cad"])


# ================================================================ Lightroom / XMP
XMP_NS = {"x": "adobe:ns:meta/", "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#", "xmp": "http://ns.adobe.com/xap/1.0/",
          "dc": "http://purl.org/dc/elements/1.1/", "lr": "http://ns.adobe.com/lightroom/1.0/",
          "photoshop": "http://ns.adobe.com/photoshop/1.0/", "exif": "http://ns.adobe.com/exif/1.0/"}


def parse_xmp(data):
    """Rating, color label, keywords, title, caption from an XMP packet (sidecar or embedded)."""
    m = re.search(rb"<x:xmpmeta.*?</x:xmpmeta>", data, re.S)
    if not m:
        return {}
    try:
        root = ET.fromstring(m.group(0))
    except ET.ParseError:
        return {}
    out: dict[str, Any] = {}
    for d in root.iter("{%s}Description" % XMP_NS["rdf"]):
        for attr, name in (("{%s}Rating" % XMP_NS["xmp"], "Rating"), ("{%s}Label" % XMP_NS["xmp"], "Label")):
            if d.get(attr):
                out[name] = d.get(attr)
        for tag, name in (("{%s}Rating" % XMP_NS["xmp"], "Rating"), ("{%s}Label" % XMP_NS["xmp"], "Label")):
            el = d.find(tag)
            if el is not None and (el.text or "").strip():
                out[name] = (el.text or "").strip()
        for tag, name in (("{%s}subject" % XMP_NS["dc"], "Keywords"), ("{%s}hierarchicalSubject" % XMP_NS["lr"], "Keyword paths"),
                          ("{%s}title" % XMP_NS["dc"], "Title"), ("{%s}description" % XMP_NS["dc"], "Caption")):
            el = d.find(tag)
            if el is not None:
                vals = [(li.text or "").strip() for li in el.iter("{%s}li" % XMP_NS["rdf"]) if (li.text or "").strip()]
                if vals:
                    out[name] = vals if name in ("Keywords", "Keyword paths") else vals[0]
    try:
        r = int(float(out.get("Rating", 0)))
        out["Rating"] = r if -1 <= r <= 5 else 0
    except ValueError:
        out.pop("Rating", None)
    return out


def sidecar_xmp(full):
    """XMP for a photo: its .xmp sidecar (Lightroom, Capture One, darktable) or one embedded in it."""
    base = os.path.splitext(full)[0]
    for cand in (base + ".xmp", base + ".XMP", full + ".xmp"):
        if os.path.isfile(cand):
            try:
                with open(cand, "rb") as f:
                    return parse_xmp(f.read(2 * 1024 * 1024))
            except OSError:
                pass
    try:
        with open(full, "rb") as f:
            return parse_xmp(f.read(512 * 1024))
    except OSError:
        return {}


def xmp_merge(res, x):
    """Fold XMP into a Result: meta, keywords as tags, and a searchable line."""
    if not x:
        return res
    stars = x.get("Rating") or 0
    if stars > 0:
        res["meta"]["Rating"] = stars
    elif stars == -1:
        res["meta"]["Rating"] = "Rejected"
    for k in ("Label", "Title", "Caption"):
        if x.get(k):
            res["meta"][k] = x[k]
    kws = x.get("Keywords") or []
    if kws:
        res["meta"]["Keywords"] = ", ".join(kws)
        res["tags"] = list(dict.fromkeys((res.get("tags") or []) + [k.lower()[:40] for k in kws][:30]))
    bits = []
    if stars > 0:
        bits.append(f"{stars} star{'s' if stars > 1 else ''} rated {stars}/5")
    if stars == -1:
        bits.append("rejected")
    if x.get("Label"):
        bits.append(f"{x['Label']} label")
    if kws:
        bits.append("keywords: " + ", ".join(kws))
    for k in ("Title", "Caption"):
        if x.get(k):
            bits.append(x[k])
    if bits:
        res["text"] = ((res.get("text") or "") + "\n" + ". ".join(bits)).strip()
    if x.get("Title") and not res["fields"].get("title"):
        res["fields"]["title"] = x["Title"][:160]
    return res


# ================================================================ video & audio
def _iso6709(s):
    m = re.match(r"^([+-]\d+(?:\.\d+)?)([+-]\d+(?:\.\d+)?)", s or "")
    if not m:
        return None
    lat, lon = float(m.group(1)), float(m.group(2))
    return (lat, lon) if -90 <= lat <= 90 and -180 <= lon <= 180 and (lat or lon) else None


def _clock(moment, full, length):
    """A video's creation_time as the time on this NAS's clock (importer.video_date asks here too). Phones other than an
    iPhone write the moment there, in UTC ("…Z"), and so do some cameras. Kept by its digits, a video from the evening
    of the 4th stood under the morning of the 5th, or the other way round east of London. Other cameras know of no
    zone: they write the time on their clock and call that UTC all the same. The file's date tells, as a file is saved
    when the recording ends: if it goes with the digits and not with the moment, the digits are the time on the clock.
    One that names no zone is that already, and what isn't a time at all stays as it's written."""
    try:
        at = datetime.fromisoformat(moment)
        if not at.tzinfo:
            return moment
        saved = os.path.getmtime(full)
        here, digits = at.astimezone().replace(tzinfo=None), at.replace(tzinfo=None)
        fits = [-120 <= saved - t.timestamp() <= length + 120 for t in (here, digits)]
        return (digits if fits == [False, True] else here).isoformat(timespec="seconds")
    except (ValueError, OverflowError, OSError):
        return moment


def read_video(full):
    meta: dict[str, Any] = {}
    if not shutil.which("ffprobe"):
        return Result(None, meta, category=_cat("Media"))
    try:
        r = subprocess.run(["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", *MEDIA_ONLY, full],
                           capture_output=True, text=True, timeout=60)
        j = json.loads(r.stdout or "{}")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return Result(None, meta, category=_cat("Media"))
    fmt = j.get("format") or {}
    tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
    v = next((s for s in j.get("streams", []) if s.get("codec_type") == "video"), None)
    a = next((s for s in j.get("streams", []) if s.get("codec_type") == "audio"), None)
    if fmt.get("duration"):
        meta["Length"] = _hms_s(float(fmt["duration"]))
    if v:
        w, h = v.get("width"), v.get("height")
        rot = str((v.get("tags") or {}).get("rotate") or "")
        for sd in v.get("side_data_list") or []:
            if "rotation" in sd:
                rot = str(sd["rotation"])
        if rot.lstrip("-") in ("90", "270") and w and h:
            w, h = h, w
        if w and h:
            meta["Resolution"] = f"{w}×{h}" + (" (4K)" if max(w, h) >= 3840 else " (HD)" if max(w, h) >= 1280 else "")
        if v.get("codec_name"):
            meta["Video codec"] = v["codec_name"].upper()
        fr = v.get("avg_frame_rate") or ""
        if "/" in fr:
            n_, d_ = fr.split("/")
            if float(d_ or 0):
                meta["Frame rate"] = f"{float(n_) / float(d_):.0f} fps"
    if a and a.get("codec_name"):
        meta["Audio codec"] = a["codec_name"].upper()
    make = tags.get("com.apple.quicktime.make") or tags.get("make")
    model = tags.get("com.apple.quicktime.model") or tags.get("model")
    if make:
        meta["Make"] = make
    if model:
        meta["Model"] = model
    # an iPhone writes the time on its own clock beside the moment, and that's taken as it is, like a photo's
    when = tags.get("com.apple.quicktime.creationdate") or _clock(tags.get("creation_time") or "", full, float(fmt.get("duration") or 0))
    if when:
        meta["DateTimeOriginal"] = when[:19]
    loc = _iso6709(tags.get("com.apple.quicktime.location.iso6709") or tags.get("location") or tags.get("location-eng") or "")
    if loc:
        meta["geo:lat"], meta["geo:long"] = str(round(loc[0], 6)), str(round(loc[1], 6))
    if tags.get("title"):
        meta["Title"] = _clean(tags["title"], 160)
    text = " · ".join(str(meta[k]) for k in ("Title", "Make", "Model", "Resolution", "Length") if meta.get(k)) or None
    return Result(text, meta, category=_cat("Media"))


def _hms_s(s):
    s = int(round(s))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def _video_seconds(full, headers=None, timeout=30):
    try:
        r = subprocess.run(["ffprobe", "-v", "quiet", *(["-headers", headers] if headers else []),
                            "-show_entries", "format=duration", "-of", "csv=p=0", *MEDIA_ONLY, full],
                           capture_output=True, text=True, timeout=timeout)
        return float(r.stdout.strip() or 0)
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0.0


def _too_dark(im):
    """A fade-in, a black title card or a lens cap: almost every pixel is near black."""
    h = im.convert("L").resize((32, 32)).histogram()        # 256 counts, one per brightness
    n = sum(h)
    mean = sum(i * c for i, c in enumerate(h)) / n
    return mean < 18 or sum(h[41:]) < n * 0.05


def video_frame(full, size=512, headers=None, timeout=90):
    """A frame that shows what the video is: about a tenth of the way in (skipping the black
    frames many videos start with), falling back to earlier frames for very short clips.
    full can be a file or a URL (headers: "Name: value\r\n" for it); ffmpeg seeks, so a URL
    that supports ranges is read only around the frame, not downloaded whole."""
    from PIL import Image
    if not shutil.which("ffmpeg"):
        return None
    dur = _video_seconds(full, headers, min(timeout, 30)) if shutil.which("ffprobe") else 0.0
    if dur > 3:
        times = [max(1.0, min(dur * 0.1, 30.0)), dur * 0.25, dur * 0.5, 1.0, 0.0]
    elif dur > 0:
        times = [1.0, 0.0]
    else:                               # length unknown (some formats, read over the network)
        times = [3.0, 10.0, 1.0, 0.0]
    fallback = None
    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, "f.jpg")
        for ss in dict.fromkeys(round(t, 2) for t in times if dur == 0 or t < dur):
            if os.path.exists(out):
                os.remove(out)
            hdr = [*MEDIA_ONLY, *(["-headers", headers] if headers else [])]
            # Jump to the time (fast). A server that can't serve ranges breaks the jump, so for a
            # URL also try reading up to that point instead.
            tries = [[*hdr, "-ss", str(ss), "-i", full], *([[*hdr, "-i", full, "-ss", str(ss)]] if "://" in full else [])]
            for args in tries:
                try:
                    subprocess.run(["ffmpeg", "-v", "quiet", *args, "-frames:v", "1",
                                    "-vf", f"scale='min({size * 2},iw)':-2", "-y", out], timeout=timeout,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                except subprocess.TimeoutExpired:
                    pass
                if os.path.exists(out) and os.path.getsize(out):
                    break
            if os.path.exists(out) and os.path.getsize(out):
                im = Image.open(out)
                im.load()
                if not _too_dark(im):
                    return im
                fallback = fallback or im
    return fallback


def read_audio(full):
    try:
        import mutagen
        f = mutagen.File(full, easy=True)
    except Exception:
        f = None
    meta: dict[str, Any] = {}
    if f is not None:
        tags = f.tags or {}
        for k, name in (("title", "Title"), ("artist", "Artist"), ("albumartist", "Album artist"), ("album", "Album"),
                        ("date", "Year"), ("genre", "Genre"), ("tracknumber", "Track")):
            v = tags.get(k) if hasattr(tags, "get") else None
            if v:
                meta[name] = _clean(v[0] if isinstance(v, list) else v, 160)
        if "Year" in meta:
            meta["Year"] = meta["Year"][:4]
        info = getattr(f, "info", None)
        if info is not None and getattr(info, "length", None):
            meta["Length"] = _hms_s(info.length)
        if info is not None and getattr(info, "bitrate", None):
            meta["Bitrate"] = f"{int(info.bitrate / 1000)} kbps"
    text = " · ".join(meta[k] for k in ("Artist", "Title", "Album", "Year", "Genre") if meta.get(k)) or None
    title = " - ".join(meta[k] for k in ("Artist", "Title") if meta.get(k)) or None
    return Result(text, meta, fields={"title": title}, category=_cat("Media"))


def audio_cover(full):
    import mutagen
    from PIL import Image
    f = mutagen.File(full)
    if f is None:
        return None
    data = None
    pics = getattr(f, "pictures", None)                       # FLAC
    if pics:
        data = pics[0].data
    tags = getattr(f, "tags", None)
    if data is None and tags is not None:
        if hasattr(tags, "getall"):                            # ID3 (mp3, aiff, wav)
            ap = tags.getall("APIC")
            data = ap[0].data if ap else None
        elif "covr" in tags:                                  # MP4 / m4a
            data = bytes(tags["covr"][0])
        elif "metadata_block_picture" in tags:               # Ogg / Opus
            import base64

            from mutagen.flac import Picture
            data = Picture(base64.b64decode(tags["metadata_block_picture"][0])).data
    if not data:
        return None
    im = Image.open(io.BytesIO(data))
    im.load()
    return im


# ================================================================ calendar & contacts
def _unfold(text):
    return re.sub(r"\r?\n[ \t]", "", text).splitlines()


def _ics_unescape(v):
    return v.replace("\\n", " ").replace("\\N", " ").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")


def _ics_date(v):
    v = v.strip()
    try:
        if len(v) >= 8:
            return datetime.strptime(v[:8], "%Y%m%d").date()
    except ValueError:
        return None
    return None


def read_ics(full):
    with open(full, "r", errors="ignore") as f:
        lines = _unfold(f.read(5 * 1024 * 1024))
    events: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for line in lines:
        if line == "BEGIN:VEVENT":
            cur = {}
        elif line == "END:VEVENT" and cur is not None:
            events.append(cur)
            cur = None
        elif cur is not None and ":" in line:
            key, val = line.split(":", 1)
            key = key.split(";")[0].upper()
            if key in ("SUMMARY", "LOCATION", "DESCRIPTION", "DTSTART", "DTEND"):
                cur[key] = _ics_unescape(val)
    today = date.today()
    for e in events:
        e["start"] = _ics_date(e.get("DTSTART", ""))
    dated = sorted((e for e in events if e["start"]), key=lambda e: e["start"])
    upcoming = [e for e in dated if e["start"] >= today]
    nxt = upcoming[0] if upcoming else None
    text = "\n".join(f"{e['start'] or ''} {e.get('SUMMARY', '')} {('@ ' + e['LOCATION']) if e.get('LOCATION') else ''} "
                     f"{_clean(e.get('DESCRIPTION', ''), 200)}".strip() for e in (dated or events)[:2000]) or None
    meta = {"Events": len(events)}
    if dated:
        meta["First event"] = dated[0]["start"].isoformat()
        meta["Last event"] = dated[-1]["start"].isoformat()
    fields = {"title": (f"{_clean(nxt.get('SUMMARY', 'Event'), 120)}" if nxt and len(events) == 1
                        else f"Calendar: {len(events)} events" + (f" (next: {_clean(nxt.get('SUMMARY', ''), 60)})" if nxt else ""))}
    if nxt:
        fields["expires"] = nxt["start"]
    if dated:
        fields["doc_date"] = dated[0]["start"]
    return Result(text, meta, fields=fields, category=_cat("Personal"), tags=["calendar"])


def read_vcf(full):
    with open(full, "r", errors="ignore") as f:
        lines = _unfold(f.read(5 * 1024 * 1024))
    cards: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for line in lines:
        u = line.upper()
        if u == "BEGIN:VCARD":
            cur = {}
        elif u == "END:VCARD" and cur is not None:
            cards.append(cur)
            cur = None
        elif cur is not None and ":" in line:
            key, val = line.split(":", 1)
            key = key.split(";")[0].upper().split(".")[-1]
            val = _ics_unescape(val).replace(";", " ").strip()
            if key in ("FN", "ORG", "TITLE", "NOTE") and val:
                cur.setdefault(key, val)
            elif key in ("TEL", "EMAIL", "ADR") and val:
                cur.setdefault(key, []).append(_clean(val, 120))
    text = "\n".join(" · ".join(filter(None, [c.get("FN"), c.get("ORG"), c.get("TITLE"), ", ".join(c.get("TEL", [])),
                                              ", ".join(c.get("EMAIL", [])), ", ".join(c.get("ADR", [])), c.get("NOTE")]))
                     for c in cards[:5000]) or None
    one = cards[0] if len(cards) == 1 else None
    fields = {"title": (one.get("FN") or one.get("ORG")) if one else f"Contacts: {len(cards)} people"}
    if one and one.get("ORG"):
        fields["correspondent"] = one["ORG"][:160]
    return Result(text, {"Contacts": len(cards)}, fields=fields, category=_cat("Personal"), tags=["contacts"])


# ================================================================ design, iWork, Office, e-books
def design_preview(full, ext, size=512):
    from PIL import Image
    if ext in (".psd", ".psb"):
        im = Image.open(full)          # Pillow reads the flattened composite PSDs save by default
        im.load()
        return im
    if ext == ".ai":
        # Illustrator files saved with "PDF compatible" (the default) render like a PDF
        with tempfile.TemporaryDirectory() as td:
            prefix = os.path.join(td, "p")
            subprocess.run(["pdftoppm", "-png", "-f", "1", "-l", "1", "-scale-to", str(size * 2), "-singlefile", full, prefix],
                           timeout=60, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if os.path.exists(prefix + ".png"):
                im = Image.open(prefix + ".png")
                im.load()
                return im
        return None
    if ext == ".svg":
        if not shutil.which("rsvg-convert"):
            return None
        # Handed over, not opened by name: then the drawing can't pull in pictures from the folders under it
        with open(full, "rb") as f:
            r = subprocess.run(["rsvg-convert", "-w", str(size * 2), "-a", "-b", "white"], stdin=f, capture_output=True, timeout=30)
        if r.returncode or not r.stdout:
            return None
        return Image.open(io.BytesIO(r.stdout))
    if ext == ".sketch":
        with zipfile.ZipFile(full) as z:
            d = _zip_read(z, "previews/preview.png")
        return Image.open(io.BytesIO(d)) if d else None
    if ext in (".afdesign", ".afphoto", ".afpub"):
        return _largest_embedded_png(full)
    return None


def _largest_embedded_png(full, limit=64 * 1024 * 1024):
    """Affinity files carry a PNG preview inside; take the largest PNG found."""
    from PIL import Image
    with open(full, "rb") as f:
        data = f.read(limit)
    best = None
    for m in re.finditer(rb"\x89PNG\r\n\x1a\n", data):
        end = data.find(b"IEND\xaeB`\x82", m.start())
        if end < 0:
            continue
        chunk = data[m.start():end + 8]
        if best is None or len(chunk) > len(best):
            best = chunk
    if not best:
        return None
    im = Image.open(io.BytesIO(best))
    im.load()
    return im


def package_preview(full, ext):
    """iWork (.pages/.numbers/.key) and Office files often store the preview the app made."""
    from PIL import Image
    if not zipfile.is_zipfile(full):
        return None
    with zipfile.ZipFile(full) as z:
        names = {n.lower(): n for n in z.namelist()}
        for cand in ("preview.jpg", "quicklook/thumbnail.jpg", "quicklook/preview.jpg", "preview-web.jpg",
                     "docprops/thumbnail.jpeg", "docprops/thumbnail.jpg", "docprops/thumbnail.png", "thumbnails/thumbnail.png",
                     "docprops/thumbnail.emf", "docprops/thumbnail.wmf"):
            if cand.endswith((".emf", ".wmf")):
                continue
            if cand in names:
                im = Image.open(io.BytesIO(_member(z, names[cand])))
                im.load()
                return im
    return None


def epub_info(full):
    """(meta, cover bytes) from an EPUB's package file."""
    with zipfile.ZipFile(full) as z:
        cont = _zip_read(z, "META-INF/container.xml")
        opf_path = re.search(rb'full-path="([^"]+)"', cont or b"")
        if not opf_path:
            return {}, None
        opf_name = opf_path.group(1).decode()
        opf = _member(z, opf_name).decode("utf-8", "ignore")
        meta: dict[str, Any] = {}
        for tag, name in (("title", "Title"), ("creator", "Author"), ("publisher", "Publisher"), ("date", "Published"),
                          ("language", "Language")):
            m = re.search(rf"<dc:{tag}[^>]*>([^<]+)</dc:{tag}>", opf)
            if m:
                meta[name] = _clean(m.group(1), 160)
        cover_id = re.search(r'<meta[^>]+name="cover"[^>]+content="([^"]+)"', opf) or \
            re.search(r'<meta[^>]+content="([^"]+)"[^>]+name="cover"', opf)
        href = None
        for item in re.finditer(r"<item\b[^>]*>", opf):
            tagtxt = item.group(0)
            iid = re.search(r'id="([^"]+)"', tagtxt)
            h = re.search(r'href="([^"]+)"', tagtxt)
            if not h:
                continue
            if "cover-image" in tagtxt or (cover_id and iid and iid.group(1) == cover_id.group(1)):
                href = h.group(1)
                break
        data = None
        if href:
            base = os.path.dirname(opf_name)
            p = os.path.normpath(os.path.join(base, href)).replace("\\", "/")
            try:
                data = _member(z, p)
            except KeyError:
                data = None
        return meta, data


def read_epub(full):
    meta, _ = epub_info(full)
    title = " by ".join(filter(None, [meta.get("Title"), meta.get("Author")])) or None
    return Result(None, meta, fields={"title": title[:160] if title else None}, tika=True, ai=True)


# ================================================================ GPS tracks
def _haversine(a, b):
    r = 6371.0
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def read_track(full, ext):
    if ext == ".kmz":
        with zipfile.ZipFile(full) as z:
            kml = next((n for n in z.namelist() if n.lower().endswith(".kml")), None)
            data = _member(z, kml, 50 * 1024 * 1024) if kml else b""
        ext = ".kml"
    else:
        with open(full, "rb") as f:
            data = f.read(50 * 1024 * 1024)
    pts, times, names = [], [], []
    if ext == ".gpx":
        for m in re.finditer(rb'<(trkpt|rtept|wpt)\b[^>]*?lat="([-\d.]+)"[^>]*?lon="([-\d.]+)"[^>]*?(/>|>(.*?)</\1>)', data, re.S):
            pts.append((float(m.group(2)), float(m.group(3))))
            t = re.search(rb"<time>([^<]+)</time>", m.group(5) or b"")
            if t:
                times.append(t.group(1).decode()[:19])
        for m in re.finditer(rb'<(trkpt|rtept|wpt)\b[^>]*?lon="([-\d.]+)"[^>]*?lat="([-\d.]+)"', data):
            pts.append((float(m.group(3)), float(m.group(2))))
        names = [n.decode("utf-8", "ignore") for n in re.findall(rb"<name>([^<]{1,200})</name>", data)[:20]]
    else:
        for m in re.finditer(rb"<coordinates>(.*?)</coordinates>", data, re.S):
            for c in m.group(1).split():
                p = c.split(b",")
                if len(p) >= 2:
                    try:
                        pts.append((float(p[1]), float(p[0])))
                    except ValueError:
                        pass
        times = [t.decode()[:19] for t in re.findall(rb"<when>([^<]+)</when>", data)]
        names = [n.decode("utf-8", "ignore") for n in re.findall(rb"<name>([^<]{1,200})</name>", data)[:20]]
    pts = [p for p in pts if -90 <= p[0] <= 90 and -180 <= p[1] <= 180]
    meta = {"Format": "GPS track", "Points": len(pts)}
    if pts:
        dist = sum(_haversine(pts[i], pts[i + 1]) for i in range(len(pts) - 1))
        meta["Distance"] = f"{dist:.1f} km ({dist * 0.621371:.1f} mi)"
        meta["geo:lat"], meta["geo:long"] = str(round(pts[0][0], 6)), str(round(pts[0][1], 6))
        step = max(1, len(pts) // 600)
        meta["track"] = [[round(a, 5), round(b, 5)] for a, b in pts[::step]] + ([[round(pts[-1][0], 5), round(pts[-1][1], 5)]] if step > 1 else [])
    if times:
        meta["Start"], meta["End"] = min(times), max(times)
    clean_names = [_clean(n, 120) for n in names if _clean(n)]
    text = "\n".join(clean_names) or None
    fields = {"title": clean_names[0][:160] if clean_names else None}
    if times:
        try:
            fields["doc_date"] = datetime.fromisoformat(min(times).replace("Z", "")).date()
        except ValueError:
            pass
    return Result(text, meta, fields=fields, category=_cat("Personal"), tags=["gps track"])


# ================================================================ bank exports
def _ofx_val(data, tag):
    m = re.search(rf"<{tag}>([^<\r\n]+)", data, re.I)
    return m.group(1).strip() if m else None


def _ofx_date(v):
    try:
        return datetime.strptime(v[:8], "%Y%m%d").date() if v else None
    except ValueError:
        return None


def read_ofx(full):
    with open(full, "r", errors="ignore") as f:
        data = f.read(20 * 1024 * 1024)
    org = _ofx_val(data, "ORG") or _ofx_val(data, "FID") or ""
    acct = _ofx_val(data, "ACCTID") or ""
    last4 = re.sub(r"\D", "", acct)[-4:]
    acctype = (_ofx_val(data, "ACCTTYPE") or ("CREDIT CARD" if "<CCSTMTRS>" in data.upper() else "")).title()
    start, end = _ofx_date(_ofx_val(data, "DTSTART")), _ofx_date(_ofx_val(data, "DTEND"))
    bal = None
    m = re.search(r"<LEDGERBAL>.*?<BALAMT>([-\d.]+)", data, re.S | re.I)
    if m:
        try:
            bal = round(float(m.group(1)), 2)
        except ValueError:
            pass
    txns = []
    for t in re.finditer(r"<STMTTRN>(.*?)(?:</STMTTRN>|(?=<STMTTRN>)|</BANKTRANLIST>)", data, re.S | re.I):
        b = t.group(1)
        d = _ofx_date(_ofx_val(b, "DTPOSTED"))
        amt = _ofx_val(b, "TRNAMT")
        name = _ofx_val(b, "NAME") or ""
        memo = _ofx_val(b, "MEMO") or ""
        txns.append(f"{d or ''} {amt or ''} {name} {memo}".strip())
    meta = {"Format": "Bank export (OFX)", "Institution": org, "Account": f"{acctype} ending {last4}".strip() if last4 else acctype,
            "Transactions": len(txns)}
    if start and end:
        meta["Period"] = f"{start.isoformat()} to {end.isoformat()}"
    if bal is not None:
        meta["Ending balance"] = f"{bal:,.2f}"
    meta = {k: v for k, v in meta.items() if v not in ("", None)}
    title = " · ".join(filter(None, [f"{org} statement" if org else "Bank statement",
                                     f"ending {last4}" if last4 else "", end.strftime("%b %Y") if end else ""]))
    text = "\n".join([f"{org} {meta.get('Account', '')} {meta.get('Period', '')}".strip()] + txns[:5000])
    fields = {"title": title[:160], "correspondent": org[:160] or None, "doc_date": end or start,
              "doc_type": "statement" if "statement" in config.DOC_TYPES else None}
    if bal is not None:
        fields["amount"] = bal
    return Result(text, meta, fields=fields, category=_cat("Taxes & Finance"), tags=["bank statement"])


# ================================================================ zip
def _human(n):
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:,.0f} {unit}" if unit == "bytes" else f"{n:,.1f} {unit}"
        n /= 1024


def read_zip(full):
    """The list of files inside a zip, and (via Tika) the text of the documents in it."""
    with zipfile.ZipFile(full) as z:
        infos = [i for i in z.infolist() if not i.is_dir()]
    junk = lambda n: n.startswith("__MACOSX/") or os.path.basename(n).startswith("._") or os.path.basename(n) == ".DS_Store"
    infos = [i for i in infos if not junk(i.filename)]
    unpacked = sum(i.file_size for i in infos)
    packed = sum(i.compress_size for i in infos)
    locked = any(i.flag_bits & 0x1 for i in infos)
    meta = {"Format": "Zip archive", "Files inside": len(infos), "Unpacked size": _human(unpacked)}
    if locked:
        meta["Password protected"] = "yes"
    read_inside = not locked and unpacked <= ZIP_MAX_UNPACKED and (packed == 0 or unpacked / max(packed, 1) <= ZIP_MAX_RATIO)
    if not read_inside:
        meta["Contents"] = ("not read (password protected)" if locked else
                            "not read (too large when unpacked)" if unpacked > ZIP_MAX_UNPACKED else
                            "not read (unusually high compression)")
    names = [i.filename for i in infos[:ZIP_LIST_MAX]]
    more = f"\n…and {len(infos) - ZIP_LIST_MAX:,} more" if len(infos) > ZIP_LIST_MAX else ""
    text = ("Files in this zip:\n" + "\n".join(names) + more) if names else "This zip is empty."
    return Result(text, meta, tika=read_inside and bool(infos), ai=bool(infos))


# ================================================================ dispatch
def count_messages(full):
    """How many messages an .mbox holds: each starts with a "From " line after an empty one. Counted in
    pieces, since these can be gigabytes."""
    n, marks = 0, {b"\n\nFrom ": b"", b"\n\r\nFrom ": b""}
    with open(full, "rb") as f:
        n += f.read(5) == b"From "
        f.seek(0)
        while chunk := f.read(8 * 1024 * 1024):
            for mark, tail in marks.items():
                n += (tail + chunk).count(mark)
                marks[mark] = (tail + chunk)[-(len(mark) - 1):]      # one that starts here and ends in the next piece
    return n


def read(full, ext):
    """A Result for formats handled here, or None to fall through to the normal text reader."""
    ext = (ext or "").lower()
    try:
        if ext == ".3mf":
            return read_3mf(full)
        if ext in (".gcode", ".bgcode"):
            return read_gcode(full, ext)
        if ext in (".stl", ".obj"):
            return read_mesh(full, ext)
        if ext in (".step", ".stp"):
            return read_step(full)
        if ext == ".xmp":
            return Result(None, parse_xmp(open(full, "rb").read(2 * 1024 * 1024)) or {"Format": "XMP sidecar"},
                          category=None)
        if ext in VIDEO_EXT:
            return read_video(full)
        if ext in AUDIO_EXT:
            return read_audio(full)
        if ext == ".ics":
            return read_ics(full)
        if ext == ".vcf":
            return read_vcf(full)
        if ext in TRACK_EXT:
            return read_track(full, ext)
        if ext in FINANCE_EXT:
            return read_ofx(full)
        if ext == ".epub":
            return read_epub(full)
        if ext == ".zip":
            return read_zip(full)
        if ext in MAIL_ARCHIVE_EXT:
            n = count_messages(full) if ext == ".mbox" else 0
            return Result(None, {"Format": "Mail archive"} | ({"Messages": n} if n else {}), tika=True, ai=True, tags=["email archive"])
        if ext in (".psd", ".psb", ".afdesign", ".afphoto", ".afpub", ".sketch"):
            return Result(None, {"Format": {".psd": "Photoshop", ".psb": "Photoshop (large)", ".sketch": "Sketch"}.get(ext, "Affinity")},
                          category=_cat("Media"))
    except (OSError, zipfile.BadZipFile, ValueError, KeyError, ET.ParseError) as e:
        log.info("couldn't read %s: %s", full, e)
        return Result(None, {"Read error": str(e)[:200]})
    return None


def thumbnail(full, ext, size=512):
    """A PIL image for the types listed in THUMB_EXT, or None."""
    ext = (ext or "").lower()
    if ext == ".3mf":
        return threemf_thumbnail(full)
    if ext == ".gcode":
        return gcode_thumbnail(full)
    if ext in (".stl", ".obj"):
        return render_mesh(full, ext, size)
    if ext in VIDEO_EXT:
        return video_frame(full, size)
    if ext in AUDIO_EXT:
        return audio_cover(full)
    if ext in DESIGN_EXT:
        return design_preview(full, ext, size)
    if ext in IWORK_EXT or ext in OFFICE_EXT:
        return package_preview(full, ext)
    if ext == ".epub":
        from PIL import Image
        _, data = epub_info(full)
        if data:
            im = Image.open(io.BytesIO(data))
            im.load()
            return im
    return None
