"""A real Nasby with made-up files, for working on and testing the iPhone app.

    DATABASE_URL=postgresql://nasby:nasby@localhost:5432/nasby_test python ios/dev/test_server.py

It wipes that database (whose name must have "test" in it) and /tmp/nasby-ios, makes sample documents,
photos, music and video there, indexes them, and serves Nasby on port 8484. A stand-in Immich and a
stand-in document reader run beside it. Sign in with the password below. Nothing here ships in the app.

A second one runs beside it with a database of its own and PORT, WORK, TIKA_PORT and IMMICH_PORT set.
With NO_PASSWORD=1 it's a Nasby nobody has set up yet: it asks for its owner and a password first. Without
it, it has the password below and an owner without a name, who's asked for one once.
With PEOPLE=1 the owner is Sam (sam), and there are four more accounts, all with the second password below: Alex
(alex), an Admin; Kim (kim), an Editor who can't open add-on pages; Mira (mira), a Contributor who's kept to Photos
and House; and Tax helper (tax), a Viewer who's kept to Documents until January 31 of next year. There's also something that others
may not learn of (HIDDEN): a locked folder in Documents, a folder in Alex's private one, and a sensitive photo for whoever hides those.

With KEEP=1 it wipes, makes and indexes nothing and serves what's in that database and WORK already: for a NAS that's updated, or goes back a version,
under an app that stays. CODE names the checkout whose server is run, where that isn't this one.
"""
import io
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import uuid
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from work_folder import may_wipe

ROOT = os.environ.get("CODE") or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = os.environ.get("WORK", "/tmp/nasby-ios")
NAS = f"{WORK}/nas"
PASSWORD = "Correct-Horse-42-Battery"
PEOPLES_PASSWORD = "Paper-Lantern-58-Harbor"
# Names that no other file, page or message has, so that one of them in the wrong place can't be anything else (tests/browser/ looks for
# them). "keepsake" is in all the files' names, to search by
HIDDEN = {
    "locked": ["Documents/Zebrafinch Vault", "Quartzfern keepsake.pdf"],        # only the owner may know of it
    "private": ["Users/alex/Umbrafox Letters", "Velvetcrag keepsake.txt"],      # Alex, and whoever runs Nasby
    "sensitive": ["Photos/2026", "Ochrewhale keepsake.jpg"],                    # whoever doesn't hide such photos
}
PORT = int(os.environ.get("PORT", "8484"))
LISTEN = os.environ.get("LISTEN", "127.0.0.1")
IMMICH = os.environ.get("NO_IMMICH") != "1"
IS_NEW = os.environ.get("NO_PASSWORD") == "1"
PEOPLE = os.environ.get("PEOPLE") == "1" and not IS_NEW
KEEP = os.environ.get("KEEP") == "1"
# Where the stand-ins for Tika and Immich listen. Not their usual 9998 and 2283: the server's own tests
# (tests/conftest.py) put theirs there, and the two can then run side by side.
TIKA_PORT, IMMICH_PORT = int(os.environ.get("TIKA_PORT", "19998")), int(os.environ.get("IMMICH_PORT", "12283"))

os.environ.setdefault("DATABASE_URL", "postgresql://nasby:nasby@localhost:5432/nasby_test")
os.environ.update(DATA_ROOT=NAS, CACHE_DIR=f"{WORK}/cache", STATE_DIR=f"{WORK}/state", ADDONS_DIR=f"{WORK}/addons",
                  TIKA_URL=f"http://127.0.0.1:{TIKA_PORT}", UPDATE_CHECK="off", OLLAMA_URL="",
                  IMMICH_URL=f"http://127.0.0.1:{IMMICH_PORT}" if IMMICH else "", IMMICH_API_KEY="k" if IMMICH else "",
                  NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
sys.path.insert(0, os.path.join(ROOT, "app"))

if "test" not in urlsplit(os.environ["DATABASE_URL"]).path.lower():
    sys.exit("This wipes the database. Point DATABASE_URL at one with 'test' in its name.")
if not may_wipe(WORK):
    sys.exit("This wipes WORK. Point it at a folder directly in /tmp whose name starts with 'nasby-'.")

from PIL import Image, ImageDraw, ImageFilter          # noqa: E402

rnd = random.Random(7)


# ---------------------------------------------------------------- sample files
def scene(n: int, w=1200, h=900) -> Image.Image:
    """A little landscape: sky, sun and hills, different for each number."""
    r = random.Random(n)
    skies = [((250, 214, 165), (241, 143, 112)), ((173, 216, 240), (232, 244, 250)), ((40, 48, 92), (196, 120, 140)),
             ((120, 180, 220), (250, 230, 200)), ((205, 225, 215), (245, 240, 220))]
    top, low = r.choice(skies)
    im = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(im)
    for y in range(h):
        t = y / h
        d.line([(0, y), (w, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, low)))
    x, y, s = r.randint(w // 6, w * 5 // 6), r.randint(h // 6, h // 2), r.randint(h // 14, h // 8)
    d.ellipse([x - s, y - s, x + s, y + s], fill=(255, 244, 214))
    base = r.choice([(46, 92, 80), (70, 88, 60), (60, 70, 110), (120, 84, 70)])
    for k in range(4):
        a, p, q = r.uniform(.03, .1) * h, r.uniform(0, 6), r.uniform(1.5, 4)
        lvl = h * (.5 + k * .13)
        c = tuple(int(v * (1.35 - k * .24)) for v in base)
        d.polygon([(0, h)] + [(i, lvl + a * math.sin(p + i / w * q * math.pi) + a / 3 * math.sin(p * 2 + i / w * 19)) for i in range(0, w + 9, 8)] + [(w, h)], fill=c)
    return im.filter(ImageFilter.GaussianBlur(.6))


def pdf(path, title, lines):
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(path, pagesize=letter, pageCompression=0)
    for page in range(2):
        c.setFont("Helvetica-Bold", 20)
        c.drawString(72, 700, title if page == 0 else "Details")
        c.setFont("Helvetica", 12)
        for i, line in enumerate(lines):
            c.drawString(72, 660 - i * 20, line)
        c.showPage()
    c.save()


def ff(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-nostdin", *args], check=True, timeout=180)


def make_files():
    if not may_wipe(WORK):          # asked again right before, whoever calls this
        raise SystemExit(f"Not wiping {WORK}")
    shutil.rmtree(WORK, ignore_errors=True)
    for d in ("Documents/Home", "Documents/Taxes/2025", "Bills/Utilities", "Inbox", "Photos/2026", "Music", "Movies", "Books", "Recipes", "Empty folder"):
        os.makedirs(f"{NAS}/{d}")
    os.makedirs(f"{WORK}/cache")
    os.makedirs(f"{WORK}/state")
    pdf(f"{NAS}/Bills/Utilities/Northwind Electric March 2026.pdf", "Northwind Electric", ["Account 1234", "Amount due $128.40", "Due March 28, 2026"])
    pdf(f"{NAS}/Bills/Utilities/City Water April 2026.pdf", "City Water", ["Usage 4,200 gallons", "Amount due $46.10"])
    pdf(f"{NAS}/Documents/Home/Home insurance policy.pdf", "Home insurance policy", ["Policy 55-1020", "Coverage begins January 15, 2026", "Renews each year"])
    pdf(f"{NAS}/Documents/Taxes/2025/W-2 2025.pdf", "Form W-2", ["Tax year 2025", "Wages, tips, other compensation"])
    if PEOPLE:
        os.makedirs(f"{NAS}/House")
        pdf(f"{NAS}/House/Boiler manual.pdf", "Boiler manual", ["Model HB-20", "Bleed the radiators each fall", "Service every two years"])
    pdf(f"{NAS}/Inbox/scan0042.pdf", "Lakeside Dental", ["Invoice 881", "Cleaning and exam", "Paid"])
    with open(f"{NAS}/Recipes/Sourdough.md", "w") as f:
        f.write("# Sourdough\n\nMix 500 g flour, 350 g water, 100 g starter and 10 g salt.\n\nRest overnight. Bake at 450 F for 45 minutes.\n")
    with open(f"{NAS}/Documents/Home/Paint colors.txt", "w") as f:
        f.write("Kitchen: Swiss Coffee\nHallway: Pale Oak\nOffice: Hale Navy\n")
    with open(f"{NAS}/Documents/Home/Measurements & notes #1.csv", "w") as f:
        f.write("room,width,length\nkitchen,12,14\noffice,10,11\n")
    for i in range(24):
        ex = Image.Exif()
        day = datetime(2026, 6, 20, 9) - timedelta(days=i * 5, hours=i)
        ex.get_ifd(0x8769)[0x9003] = day.strftime("%Y:%m:%d %H:%M:%S")
        ex[0x0110] = "iPhone 17 Pro"
        scene(i).save(f"{NAS}/Photos/2026/IMG_{1000 + i}.jpg", quality=86, exif=ex)
        os.utime(f"{NAS}/Photos/2026/IMG_{1000 + i}.jpg", (day.timestamp(), day.timestamp()))
    # music: two albums with covers
    for a, (artist, album, hue) in enumerate((("The Paper Lanterns", "Night Ferry", 220), ("Mira Vale", "Small Hours", 20))):
        d = f"{NAS}/Music/{artist}/{album}"
        os.makedirs(d)
        cover = scene(200 + a, 600, 600)
        cover.save(f"{WORK}/cover{a}.jpg")
        for t, title in enumerate(("Harbor Lights", "Slow Tide", "Morning Train", "Far Shore"), 1):
            ff("-f", "lavfi", "-i", f"sine=frequency={hue + t * 55}:duration=45", "-i", f"{WORK}/cover{a}.jpg", "-map", "0:a", "-map", "1:v", "-c:a", "aac", "-b:a", "96k",
               "-c:v", "copy", "-disposition:v", "attached_pic", "-metadata", f"title={title}", "-metadata", f"artist={artist}", "-metadata", f"album={album}",
               "-metadata", f"track={t}", "-metadata", "date=2024", f"{d}/{t:02d} {title}.m4a")
    vf = ["-f", "lavfi", "-i", "testsrc2=s=1280x720:r=24:d=40", "-f", "lavfi", "-i", "sine=frequency=330:duration=40", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac"]
    ff(*vf, "-movflags", "+faststart", f"{NAS}/Movies/Harbor Story (2021).mp4")
    # Subtitles both ways: a file beside the one film, a track inside the other
    srt = "".join(f"{i + 1}\n00:00:{i * 4:02d},500 --> 00:00:{i * 4 + 3:02d},500\nLine {i + 1} of the subtitles\n\n" for i in range(10))
    with open(f"{NAS}/Movies/Harbor Story (2021).en.srt", "w") as f:
        f.write(srt)
    with open(f"{WORK}/lines.srt", "w") as f:
        f.write(srt)
    ff(*vf[:8], "-i", f"{WORK}/lines.srt", *vf[8:], "-c:s", "srt", "-metadata:s:s:0", "language=eng",
       f"{NAS}/Movies/The Long Road (2019).mkv")                    # needs the NAS to repackage it
    # long enough for the player's film strip, with chapters, and a key frame every two seconds for its pictures
    with open(f"{WORK}/chapters-film.txt", "w") as f:
        f.write(";FFMETADATA1\n")
        for i, name in enumerate(("Leaving", "Open water", "The far shore")):
            f.write(f"[CHAPTER]\nTIMEBASE=1/1000\nSTART={i * 60000}\nEND={(i + 1) * 60000}\ntitle={name}\n")
    ff("-f", "lavfi", "-i", "testsrc=s=640x360:r=24:d=180", "-f", "lavfi", "-i", "sine=frequency=220:duration=180", "-i", f"{WORK}/chapters-film.txt",
       "-map", "0:v", "-map", "1:a", "-map_metadata", "2", "-map_chapters", "2", "-c:v", "libx264", "-preset", "ultrafast", "-g", "48", "-pix_fmt", "yuv420p",
       "-c:a", "aac", "-movflags", "+faststart", f"{NAS}/Movies/Night Ferry (2020).mp4")
    make_library()


# ---------------------------------------------------------------- the Library's shelves
def epub(path, title, author, chapters, cover: Image.Image):
    """A small e-book: a cover, a contents page and a file for each chapter."""
    import zipfile
    pic = io.BytesIO()
    cover.save(pic, "JPEG", quality=85)
    items = "".join(f'<item id="c{i}" href="c{i}.xhtml" media-type="application/xhtml+xml"/>' for i in range(len(chapters)))
    spine = "".join(f'<itemref idref="c{i}"/>' for i in range(len(chapters)))
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                   '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        z.writestr("OEBPS/content.opf", f'<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
                   f'<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">urn:uuid:{uuid.UUID(int=rnd.getrandbits(128))}</dc:identifier>'
                   f'<dc:title>{title}</dc:title><dc:creator>{author}</dc:creator><dc:language>en</dc:language><dc:date>2023-04-02</dc:date><meta name="cover" content="cover"/></metadata>'
                   f'<manifest><item id="cover" href="cover.jpg" media-type="image/jpeg" properties="cover-image"/>'
                   f'<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>{items}</manifest><spine>{spine}</spine></package>')
        z.writestr("OEBPS/cover.jpg", pic.getvalue())
        z.writestr("OEBPS/nav.xhtml", '<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><head><title>Contents</title></head>'
                   '<body><nav epub:type="toc"><ol>' + "".join(f'<li><a href="c{i}.xhtml">{name}</a></li>' for i, (name, _) in enumerate(chapters)) + "</ol></nav></body></html>")
        for i, (name, text) in enumerate(chapters):
            z.writestr(f"OEBPS/c{i}.xhtml", f'<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>{name}</title></head><body><h1>{name}</h1>'
                       + "".join(f"<p>{line}</p>" for line in text) + "</body></html>")


def comic(path, n: int, pages: int):
    """A comic: a zip of pages, three panels each."""
    import zipfile
    with zipfile.ZipFile(path, "w") as z:
        for p in range(pages):
            sheet = Image.new("RGB", (900, 1350), "#f7f3e8")
            d = ImageDraw.Draw(sheet)
            for k in range(3):
                top = 30 + k * 440
                sheet.paste(scene(n * 40 + p * 3 + k, 840, 410), (30, top))
                d.rectangle((30, top, 870, top + 410), outline="#1c1c1e", width=6)
            d.text((440, 1325), str(p + 1), fill="#1c1c1e")
            raw = io.BytesIO()
            sheet.save(raw, "JPEG", quality=80)
            z.writestr(f"page{p + 1:03d}.jpg", raw.getvalue())


def make_library():
    """A show, books and audiobooks for the Library, beside the two movies, and what Kodi or Jellyfin
    would have written next to them: without it the NAS knows only what the names say."""
    def nfo(path, kind, **tags):
        with open(path, "w") as f:
            f.write(f"<{kind}>" + "".join(f"<{k}>{x}</{k}>" for k, v in tags.items() for x in (v if isinstance(v, list) else [v])) + f"</{kind}>\n")

    nfo(f"{NAS}/Movies/Harbor Story (2021).nfo", "movie", title="Harbor Story", year=2021, genre=["Drama", "Family"], rating=7.4,
        plot="A boat builder's daughter has one summer to finish the skiff her father left half made, and a town full of people with opinions about how.")
    show = f"{NAS}/TV Shows/Tidewater"
    for season in (1, 2):
        os.makedirs(f"{show}/Season {season}")
    scene(300, 600, 900).save(f"{show}/poster.jpg", quality=86)
    nfo(f"{show}/tvshow.nfo", "tvshow", title="Tidewater", year=2022, genre=["Drama", "Mystery"], rating=8.1,
        plot="A ferry pilot comes back to the island she left twenty years ago, and finds that the tide keeps more than boats.")
    episodes = {(1, 1): ("The Ferry", "Nora takes the last crossing of the season and doesn't take the first one back."),
                (1, 2): ("Low Water", "With the harbor drained for repairs, something that was meant to stay under comes into view."),
                (1, 3): ("The Lighthouse Keeper", "The keeper's logbook has an entry for a night nobody on the island will talk about."),
                (2, 1): ("Return", "A year on, the ferry runs again, with a new name painted on its side."),
                (2, 2): ("Night Crossing", "Fog, a full boat, and a passenger who isn't on the list.")}
    for (season, n), (title, plot) in episodes.items():
        stem = f"{show}/Season {season}/Tidewater S{season:02d}E{n:02d} {title}"
        ff("-f", "lavfi", "-i", f"testsrc2=s=640x360:r=24:d=20,hue=h={(season * 3 + n) * 47}", "-f", "lavfi", "-i", f"sine=frequency={200 + n * 60}:duration=20",
           "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart", f"{stem}.mp4")
        nfo(f"{stem}.nfo", "episodedetails", title=title, season=season, episode=n, plot=plot)

    os.makedirs(f"{NAS}/Books/Comics/Lantern Boy")
    epub(f"{NAS}/Books/Ada Marsh - The Quiet Shore.epub", "The Quiet Shore", "Ada Marsh", [
        ("One. The Harbor", ["The harbor was the first thing anyone saw of the town, and for most people the last.",
                             "Boats came in on the morning tide and left on the evening one, and in between the gulls ran the place."]),
        ("Two. The Storm", ["It came in from the south-west, the way the old charts said it would.", "By midnight the breakwater light was the only thing still standing its ground."]),
        ("Three. The Morning After", ["The sea gave back most of what it had borrowed.", "What it kept, people learned not to ask about."])], scene(310, 600, 900))
    pdf(f"{NAS}/Books/Field Guide to Tides.pdf", "Field Guide to Tides", ["Spring tides and neap tides", "Reading a tide table", "Slack water, and why it never is"])
    for n in (1, 2):
        comic(f"{NAS}/Books/Comics/Lantern Boy/Lantern Boy {n:02d}.cbz", n, 6)

    # an audiobook in parts, each a file, and one in a single file with chapters
    book = f"{NAS}/Audiobooks/Ada Marsh/The Quiet Shore"
    os.makedirs(book)
    scene(310, 600, 600).save(f"{book}/cover.jpg", quality=86)
    for t, title in enumerate(("The Harbor", "The Storm", "The Morning After"), 1):
        ff("-f", "lavfi", "-i", f"sine=frequency={180 + t * 40}:duration=90", "-c:a", "libmp3lame", "-b:a", "64k", "-metadata", f"title={title}", "-metadata", "artist=Ada Marsh",
           "-metadata", "album=The Quiet Shore", "-metadata", f"track={t}", "-metadata", "date=2023", f"{book}/{t:02d} - {title}.mp3")
    scene(320, 600, 600).save(f"{WORK}/cover-book.jpg")
    with open(f"{WORK}/chapters.txt", "w") as f:
        f.write(";FFMETADATA1\ntitle=Small Hours at Sea\nartist=Jonah Reyes\nalbum=Small Hours at Sea\ndate=2021\n")
        for i, name in enumerate(("Casting Off", "The Middle Watch", "Landfall")):
            f.write(f"[CHAPTER]\nTIMEBASE=1/1000\nSTART={i * 60000}\nEND={(i + 1) * 60000}\ntitle={name}\n")
    ff("-f", "lavfi", "-i", "sine=frequency=260:duration=180", "-i", f"{WORK}/chapters.txt", "-i", f"{WORK}/cover-book.jpg", "-map", "0:a", "-map", "2:v", "-map_metadata", "1",
       "-map_chapters", "1", "-c:a", "aac", "-b:a", "64k", "-c:v", "copy", "-disposition:v", "attached_pic", "-f", "ipod", f"{NAS}/Audiobooks/Small Hours at Sea.m4b")


class Fake(BaseHTTPRequestHandler):
    """Tika (TIKA_PORT) and Immich (IMMICH_PORT), just enough of each."""
    protocol_version = "HTTP/1.1"

    def log_message(self, *a): pass

    def send(self, b, ctype="application/json", code=200, **h):
        b = b if isinstance(b, bytes) else json.dumps(b).encode()
        self.send_response(code)
        for k, v in {"Content-Type": ctype, "Content-Length": str(len(b)), **{k.replace("_", "-"): v for k, v in h.items()}}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def body(self):
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def read_doc(self, raw):
        if b"%PDF" in raw[:1500]:
            text = "\n".join(t.decode() for t in re.findall(rb"\(([^()]*)\) Tj", raw))       # our PDFs aren't compressed
        else:
            text = "" if raw[:2] in (b"\xff\xd8", b"PK") else raw.decode(errors="ignore")
        self.send([{"Content-Type": "text/plain", "tk:content": text[:5000]}])

    def do_PUT(self): self.read_doc(self.body())

    def do_GET(self):
        p = urlsplit(self.path).path
        m = re.match(r"/api/assets/([\w-]+)(/.*)?$", p)
        if m and m.group(1) in ASSETS:
            a, rest = ASSETS[m.group(1)], m.group(2) or ""
            if rest.startswith("/thumbnail"):
                big = "preview" in self.path
                im = scene(a["n"], *((1440, 1080) if big else (320, 240)))
                f = io.BytesIO(); im.save(f, "JPEG", quality=84)
                return self.send(f.getvalue(), "image/jpeg")
            if rest == "/video/playback":
                data = open(f"{NAS}/Movies/Harbor Story (2021).mp4", "rb").read()
                r = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range") or "")
                if r:
                    s, e = int(r.group(1)), int(r.group(2) or len(data) - 1)
                    return self.send(data[s:e + 1], "video/mp4", 206, Content_Range=f"bytes {s}-{min(e, len(data) - 1)}/{len(data)}", Accept_Ranges="bytes")
                return self.send(data, "video/mp4", Accept_Ranges="bytes")
            return self.send(a["json"])
        if p == "/api/timeline/buckets":
            months = Counter(a["json"]["localDateTime"][:7] for a in ASSETS.values())
            return self.send([{"timeBucket": f"{m}-01", "count": n} for m, n in sorted(months.items(), reverse=True)])
        if p == "/api/map/markers":
            return self.send([{"id": i, "lat": 49.28 + a["n"] / 1000, "lon": -123.12, "city": "Vancouver", "state": "British Columbia", "country": "Canada"}
                              for i, a in list(ASSETS.items())[:12]])
        self.send({})

    def do_POST(self):
        raw = self.body()
        if self.path.startswith("/rmeta"):
            return self.read_doc(raw)
        b = json.loads(raw or b"{}")
        items = [a["json"] for a in ASSETS.values() if b.get("type") in (None, a["json"]["type"])]
        if self.path == "/api/search/metadata":
            items = [a for a in items if b.get("takenAfter", "")[:19] <= a["localDateTime"][:19] < b.get("takenBefore", "9999")[:19]]
            page, size = int(b.get("page", 1)), int(b.get("size", 120))
            part = items[(page - 1) * size:page * size]
            return self.send({"assets": {"items": part, "nextPage": str(page + 1) if len(items) > page * size else None}})
        if self.path == "/api/search/smart":
            return self.send({"assets": {"items": items[3:12]}})
        self.send({})


ASSETS = {}


def make_immich():
    at = datetime(2026, 12, 20, 16, 30)
    for i in range(200):
        aid = str(uuid.UUID(int=0xabc0000 + i, version=4))
        at -= timedelta(hours=rnd.choice([1, 2, 5, 30, 70]))
        video = i % 13 == 4
        ASSETS[aid] = {"n": i, "json": {
            "id": aid, "originalFileName": f"IMG_{4000 - i}.{'MOV' if video else 'HEIC'}", "type": "VIDEO" if video else "IMAGE", "localDateTime": at.isoformat(),
            "duration": 40000 if video else None, "visibility": "timeline", "checksum": f"c{i}=",
            "exifInfo": {"city": "Vancouver", "state": "British Columbia", "country": "Canada", "make": "Apple", "model": "iPhone 17 Pro", "fNumber": 1.78,
                         "exposureTime": "1/120", "iso": 80, "focalLength": 6.8, "exifImageWidth": 4032, "exifImageHeight": 3024, "fileSizeInByte": 2400000}}}


def add_people(c):
    """By the server's own functions: their private folders are made, and what an older app is told of them is as it would be."""
    from nasby import accounts, rights
    accounts.save_profile(c, accounts.clean_profile({"name": "Sam", "login": "sam", "email": "sam@example.com"}, accounts.owner_profile(c)))
    for name, who in {
        "alex": dict(display="Alex", level="admin", everything=True),
        "kim": dict(display="Kim", level="editor", rights=[r for r in rights.RIGHTS if r != "addons"], everything=True),
        "mira": dict(display="Mira", level="contributor", folders=["Photos", "House"]),
        "tax": dict(display="Tax helper", level="viewer", folders=["Documents"], ends_on=date(date.today().year + 1, 1, 31).isoformat()),
    }.items():
        accounts.add_account(None, {"name": name, "password": PEOPLES_PASSWORD, **who})


def make_hidden():
    """The files of HIDDEN. Once the accounts are there: Alex's private folder is made with Alex."""
    place = {what: f"{NAS}/{folder}" for what, (folder, _) in HIDDEN.items()}
    for folder in place.values():
        os.makedirs(folder, exist_ok=True)
    pdf(f"{place['locked']}/{HIDDEN['locked'][1]}", "Keepsake", ["Kept in the locked folder"])
    with open(f"{place['private']}/{HIDDEN['private'][1]}", "w") as f:
        f.write("A keepsake, and nobody else's business.\n")
    scene(77).save(f"{place['sensitive']}/{HIDDEN['sensitive'][1]}", quality=86)


def hide(c):
    """Locks the folder and marks the photo: what the owner would press, after all was indexed."""
    from nasby import locked, sensitive
    locked.lock(None, {"path": HIDDEN["locked"][0]})
    sensitive.mark(c.execute("SELECT id FROM items WHERE path = %s", ("/".join(HIDDEN["sensitive"]),)).fetchone()["id"], None, {"on": True})


def index():
    import psycopg
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as pc:
        names = [r[0] for r in pc.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")]
        if names:
            pc.execute("DROP TABLE IF EXISTS " + ", ".join(f'"{n}"' for n in names) + " CASCADE")
    from psycopg.types.json import Jsonb

    from nasby import auth, config, db, extract, library, scanner
    db.init()
    c = db.connect()
    if not IS_NEW:
        c.execute("INSERT INTO settings (key, value, updated_at) VALUES ('password_hash', %s, now()), ('setup_done', 'true', now()) ON CONFLICT (key) DO NOTHING", (Jsonb(auth.hash_password(PASSWORD)),))
    config.refresh(c, max_age=0)
    if PEOPLE:
        add_people(c)
        make_hidden()
    scanner.scan(c)
    while extract.process_batch(c):
        pass
    while library.next_batch(c):
        pass
    if PEOPLE:
        hide(c)
    soon = date.today()
    for name, sets in {
        "Northwind Electric March 2026.pdf": dict(title="Northwind Electric bill", doc_type="bill", correspondent="Northwind Electric", amount=128.40, summary="Electric bill for March, $128.40.", category="Home", tags=["bill", "electric"], expires=soon + timedelta(days=4)),
        "City Water April 2026.pdf": dict(title="City Water bill", doc_type="bill", correspondent="City Water", amount=46.10, summary="Water bill for April, $46.10.", category="Home", tags=["bill", "water"], expires=soon + timedelta(days=19)),
        "Home insurance policy.pdf": dict(title="Home insurance policy", doc_type="insurance", summary="Home insurance, policy 55-1020.", category="Home", tags=["insurance"], expires=soon + timedelta(days=41)),
    }.items():
        if sets.get("doc_type") not in config.DOC_TYPES:
            sets.pop("doc_type", None)
        c.execute(f"UPDATE items SET {', '.join(k + ' = %s' for k in sets)}, status = 'done' WHERE name = %s", [*sets.values(), name])
    s = c.execute("SELECT id, path FROM items WHERE name = 'scan0042.pdf'").fetchone()
    c.execute("INSERT INTO suggestions (item_id, from_path, to_path, reason, confidence) VALUES (%s, %s, %s, %s, 0.93)",
              (s["id"], s["path"], "Documents/Health/Lakeside Dental invoice.pdf", "An invoice from a dentist"))
    db.set_state(c, "analytics_volume", json.dumps({"disk": {"used": 7_400_000_000_000, "total": 16_000_000_000_000}}))
    if PEOPLE:                                  # really measured, so that Analytics opens, with a drive of that size
        from nasby import analytics
        disk = json.loads(db.get_state(c, "analytics_volume"))["disk"]
        analytics.scan_volume(c)
        db.set_state(c, "analytics_volume", json.dumps({**json.loads(db.get_state(c, "analytics_volume")), "disk": {**disk, "free": disk["total"] - disk["used"]}}))
    # albums: two made by hand and one that fills itself from a search
    photos = [r["id"] for r in c.execute("SELECT id FROM items WHERE path LIKE 'Photos/%%' AND kind = 'image' ORDER BY path LIMIT 9")]
    for name, ids, smart in (("Summer hikes", photos[:6], None), ("Sunsets", photos[6:9], None), ("Home paperwork", [], {"category": "Home", "kind": "pdf"})):
        aid = c.execute("INSERT INTO albums (name, owner, smart) VALUES (%s, 'owner', %s) RETURNING id", (name, Jsonb(smart) if smart else None)).fetchone()["id"]
        for i in ids:
            c.execute("INSERT INTO album_items (album_id, item_id) VALUES (%s, %s) ON CONFLICT DO NOTHING", (aid, i))
    print("indexed", c.execute("SELECT count(*) AS n FROM items").fetchone()["n"], "files;", datetime.now(timezone.utc).isoformat())
    start_worker()


def start_worker():
    from nasby import db, extract, library, scanner
    def keep_up():                              # the worker's part: new files show up soon after they're sent
        import time
        w = db.connect()
        while True:
            time.sleep(2)
            if db.get_state(w, "scan_requested") == "1":
                db.set_state(w, "scan_requested", "0")
                scanner.scan(w)
            extract.process_batch(w)
            library.next_batch(w)               # and a film or a book that was sent takes its place in the Library
    threading.Thread(target=keep_up, daemon=True).start()


if __name__ == "__main__":
    if not KEEP:
        make_files()
    make_immich()
    for port in (TIKA_PORT, IMMICH_PORT):
        threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", port), Fake).serve_forever, daemon=True).start()
    if KEEP:
        from nasby import db
        db.init()
        start_worker()
    else:
        index()
    import uvicorn
    uvicorn.run("nasby.api:app", host=LISTEN, port=PORT, log_level="warning")
