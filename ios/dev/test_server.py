"""A real OneNAS with made-up files, for working on and testing the iPhone app.

    DATABASE_URL=postgresql://onenas:onenas@localhost:5432/onenas_test python ios/dev/test_server.py

It wipes that database (whose name must have "test" in it) and /tmp/onenas-ios, makes sample documents,
photos, music and video there, indexes them, and serves OneNAS on port 8484. A stand-in Immich and a
stand-in document reader run beside it. Sign in with the password below. Nothing here ships in the app.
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
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = "/tmp/onenas-ios"
NAS = f"{WORK}/nas"
PASSWORD = "Correct-Horse-42-Battery"
PORT = int(os.environ.get("PORT", "8484"))
IMMICH = os.environ.get("NO_IMMICH") != "1"

os.environ.setdefault("DATABASE_URL", "postgresql://onenas:onenas@localhost:5432/onenas_test")
os.environ.update(DATA_ROOT=NAS, CACHE_DIR=f"{WORK}/cache", STATE_DIR=f"{WORK}/state", ADDONS_DIR=f"{WORK}/addons",
                  TIKA_URL="http://127.0.0.1:9998", UPDATE_CHECK="off", OLLAMA_URL="",
                  IMMICH_URL="http://127.0.0.1:2283" if IMMICH else "", IMMICH_API_KEY="k" if IMMICH else "",
                  NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
sys.path.insert(0, os.path.join(ROOT, "app"))

if "test" not in urlsplit(os.environ["DATABASE_URL"]).path.lower():
    sys.exit("This wipes the database. Point DATABASE_URL at one with 'test' in its name.")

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
    shutil.rmtree(WORK, ignore_errors=True)
    for d in ("Documents/Home", "Documents/Taxes/2025", "Bills/Utilities", "Inbox", "Photos/2026", "Music", "Movies", "Books", "Recipes", "Empty folder"):
        os.makedirs(f"{NAS}/{d}")
    os.makedirs(f"{WORK}/cache")
    os.makedirs(f"{WORK}/state")
    pdf(f"{NAS}/Bills/Utilities/Northwind Electric March 2026.pdf", "Northwind Electric", ["Account 1234", "Amount due $128.40", "Due March 28, 2026"])
    pdf(f"{NAS}/Bills/Utilities/City Water April 2026.pdf", "City Water", ["Usage 4,200 gallons", "Amount due $46.10"])
    pdf(f"{NAS}/Documents/Home/Home insurance policy.pdf", "Home insurance policy", ["Policy 55-1020", "Coverage begins January 15, 2026", "Renews each year"])
    pdf(f"{NAS}/Documents/Taxes/2025/W-2 2025.pdf", "Form W-2", ["Tax year 2025", "Wages, tips, other compensation"])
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
    ff(*vf, f"{NAS}/Movies/The Long Road (2019).mkv")               # needs the NAS to repackage it


class Fake(BaseHTTPRequestHandler):
    """Tika (port 9998) and Immich (port 2283), just enough of each."""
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
        self.send([] if p == "/api/map/markers" else {})

    def do_POST(self):
        raw = self.body()
        if self.path.startswith("/rmeta"):
            return self.read_doc(raw)
        b = json.loads(raw or b"{}")
        items = [a["json"] for a in ASSETS.values() if b.get("type") in (None, a["json"]["type"])]
        if self.path == "/api/search/metadata":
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
            "exifInfo": {"city": "Asheville", "state": "North Carolina", "country": "USA", "make": "Apple", "model": "iPhone 17 Pro", "fNumber": 1.78,
                         "exposureTime": "1/120", "iso": 80, "focalLength": 6.8, "exifImageWidth": 4032, "exifImageHeight": 3024, "fileSizeInByte": 2400000}}}


def index():
    import psycopg
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as pc:
        names = [r[0] for r in pc.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")]
        if names:
            pc.execute("DROP TABLE IF EXISTS " + ", ".join(f'"{n}"' for n in names) + " CASCADE")
    from psycopg.types.json import Jsonb

    from onenas import auth, config, db, extract, library, scanner
    db.init()
    c = db.connect()
    c.execute("INSERT INTO settings (key, value, updated_at) VALUES ('password_hash', %s, now()), ('setup_done', 'true', now()) ON CONFLICT (key) DO NOTHING", (Jsonb(auth.hash_password(PASSWORD)),))
    config.refresh(c, max_age=0)
    scanner.scan(c)
    while extract.process_batch(c):
        pass
    while library.next_batch(c):
        pass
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
    print("indexed", c.execute("SELECT count(*) AS n FROM items").fetchone()["n"], "files;", datetime.now(timezone.utc).isoformat())

    def keep_up():                              # the worker's part: new files show up soon after they're sent
        import time
        w = db.connect()
        while True:
            time.sleep(2)
            if db.get_state(w, "scan_requested") == "1":
                db.set_state(w, "scan_requested", "0")
                scanner.scan(w)
            extract.process_batch(w)
    threading.Thread(target=keep_up, daemon=True).start()


if __name__ == "__main__":
    make_files()
    make_immich()
    for port in (9998, 2283):
        threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", port), Fake).serve_forever, daemon=True).start()
    index()
    import uvicorn
    uvicorn.run("onenas.api:app", host="0.0.0.0", port=PORT, log_level="warning")
