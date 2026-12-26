"""Shared test setup: environment, fake Tika/Ollama/Immich servers, clean database."""
import json, os, sys, threading, zlib
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("DATABASE_URL", "postgresql://onenas:onenas@localhost:5432/onenas")
os.environ.update(
    DATA_ROOT="/tmp/nas2", TIKA_URL="http://127.0.0.1:9998", CACHE_DIR="/tmp/onenas-cache",
    OLLAMA_URL="http://127.0.0.1:11434", SUGGEST_MIN_CONFIDENCE="0.7",
    IMMICH_URL="http://127.0.0.1:2283", IMMICH_API_KEY="k",
    ONENAS_CHECK_RESPONSES="1",     # check every API reply against app/onenas/schemas.py
    NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost",
    GITHUB_API="http://127.0.0.1:8777", STATE_DIR="/tmp/onenas-state", UPDATE_REPO="willy9e/onenas",
    ADDONS_DIR="/tmp/onenas-addons", ONENAS_ADDONS_SRC=os.path.join(ROOT, "addons"),   # add-ons from this checkout
)
sys.path.insert(0, os.path.join(ROOT, "app"))


def pytest_addoption(parser):
    parser.addoption("--part", metavar="N/ALL", help="only the test files of one part: 2/4 is the second of four. CI runs them side by side")


def pytest_ignore_collect(collection_path, config):
    """--part: a file's name alone says which part it's in. So none is left out, and a new one doesn't move the others."""
    part, name = config.getoption("--part"), collection_path.stem
    if part and name.startswith("test_") and collection_path.suffix == ".py":
        n, of = map(int, part.split("/"))
        return zlib.crc32(name.removeprefix("test_").encode()) % of != n - 1 or None


def pytest_configure(config):
    """The tests wipe every table in DATABASE_URL. Refuse to run unless that's clearly a test
    database: its name has "test" in it, or ONENAS_TESTS=1 says you meant it."""
    from urllib.parse import urlsplit
    name = urlsplit(os.environ["DATABASE_URL"]).path.lstrip("/")
    if "test" not in name.lower() and os.environ.get("ONENAS_TESTS") != "1":
        pytest.exit(f"The tests delete everything in the database '{name}' at {os.environ['DATABASE_URL']}. "
                    "Point DATABASE_URL at a throwaway database and set ONENAS_TESTS=1 to confirm.", returncode=2)

HOOKS = []          # requests the fake servers received (notifications, transcripts)
PIC = "aaaaaaaa-0000-4000-8000-000000000001"
VID = "bbbbbbbb-0000-4000-8000-000000000002"
LIVE = "cccccccc-0000-4000-8000-000000000003"   # a Live Photo's hidden video half
SEARCHES = []       # bodies sent to the fake Immich metadata search
IMMICH_OLD = False  # True: act like an Immich that refuses the "visibility" field
SOON = (date.today() + timedelta(days=12)).isoformat()
GH_ADDONS = {"tag": True, "tamper": "", "index_version": ""}   # the fake GitHub: whether v<version> is tagged; a file to corrupt


def classify_reply(prompt):
    base = {"summary": "A document.", "category": "Home", "tags": ["lease"],
            "suggested_folder": "Rentals/Main St", "suggested_name": "", "confidence": 0.9, "reason": "r"}
    if "Duke Energy Progress" in prompt:
        base.update(title="Duke Energy bill - March 2026", doc_type="bill", correspondent="Duke Energy",
                    amount="$1,234.50", doc_date="2026-03-01", expires=SOON)
    elif "Lease agreement" in prompt:
        base.update(title="Lease - 123 Main St", doc_type="lease", correspondent="Tenant", amount=None,
                    doc_date="2025-03-01", expires="not a date")
    elif "Home Depot receipt total" in prompt:
        base.update(title="Home Depot receipt", doc_type="receipt", correspondent="Home Depot", amount=54.2)
    return base


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _send(self, obj, ctype="application/json", code=200):
        b = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_POST_tika(self):       # Tika 4 with settings for one file: a form with "config" and "file"
        from email.parser import BytesParser
        form = BytesParser().parsebytes(b"Content-Type: " + self.headers["Content-Type"].encode() + b"\r\n\r\n" + self.rfile.read(int(self.headers["Content-Length"])))
        parts = {p.get_param("name", header="content-disposition"): p.get_payload(decode=True) for p in form.get_payload()}
        assert json.loads(parts["config"])["tesseract-ocr-parser"]["skipOcr"] is True
        self.do_PUT(parts["file"])

    def do_PUT(self, raw=None):
        if raw is None:
            raw = self.rfile.read(int(self.headers["Content-Length"]))
        if raw[:2] == b"PK":   # like real Tika: the container, then one entry per file inside
            import io, zipfile
            try:
                with zipfile.ZipFile(io.BytesIO(raw)) as z:
                    docs = [{"Content-Type": "application/zip", "tk:content": ""}] + [
                        {"Content-Type": "text/plain", "tk:content": z.read(i).decode(errors="ignore")[:2000]}
                        for i in z.infolist() if not i.is_dir()]
                return self._send(docs)
            except zipfile.BadZipFile:
                pass
        body = "" if raw[:2] == b"\xff\xd8" else raw.decode(errors="ignore")   # JPEGs have no text
        self._send([{"Content-Type": "text/plain", "tk:content": body[:2000]}])

    def do_GET(self):
        if self.path.startswith("/repos/willy9e/onenas/contents/addons/"):     # add-ons, as GitHub serves them
            from urllib.parse import parse_qs, urlsplit
            u = urlsplit(self.path)
            ref = parse_qs(u.query).get("ref", [""])[0]
            sys.path.insert(0, os.path.join(ROOT, "app"))
            from onenas import __version__
            ok = ref == "a" * 40 or (GH_ADDONS["tag"] and ref == f"v{__version__}")
            rel = u.path.split("/contents/addons/", 1)[1]
            full = os.path.realpath(os.path.join(ROOT, "addons", rel))
            if not ok or not full.startswith(os.path.join(ROOT, "addons") + os.sep) or not os.path.isfile(full):
                return self._send({"message": "Not Found"}, code=404)
            body = open(full, "rb").read()
            if GH_ADDONS["index_version"] and rel == "index.json":
                body = json.dumps({**json.loads(body), "version": GH_ADDONS["index_version"]}).encode()
            if GH_ADDONS["tamper"] and rel.endswith(GH_ADDONS["tamper"]):
                body += b"\n// changed"
            return self._send(body, "application/octet-stream")
        if self.path.startswith("/repos/willy9e/onenas/git/ref/tags/"):         # is that version published yet?
            return self._send({"ref": "refs/tags/x"}) if GH_ADDONS.get("published", True) else self._send({"message": "Not Found"}, code=404)
        if self.path.startswith("/repos/willy9e/onenas/commits/main"):
            return self._send({"sha": "a" * 40})
        if self.path.startswith("/repos/willy9e/onenas/contents/app/onenas/__init__.py"):
            return self._send(b'__version__ = "9.9.9"\n', "text/plain")
        if self.path.startswith("/repos/willy9e/onenas/contents/CHANGELOG.md"):
            return self._send(b"# Changelog\n\n## Unreleased\n\n## 9.9.9 - 2027-01-01\n- **Big** new thing\n\n## 0.1.0 - 2026-12-20\n- old\n", "text/plain")
        if self.path == f"/api/assets/{PIC}":
            return self._send({"id": PIC, "originalFileName": "x.jpg", "type": "IMAGE", "livePhotoVideoId": LIVE})
        if self.path == "/api/version":
            return self._send({"version": "0.12.3"})
        if self.path == "/api/tags":
            return self._send({"models": [{"name": "gemma4:26b"}, {"name": "nomic-embed-text:latest"}]})
        if "/thumbnail" in self.path and "dead-" in self.path:
            self.send_response(404); self.end_headers(); return            # Immich couldn't make one at all
        if "/thumbnail" in self.path and VID in self.path and "size=thumbnail" in self.path:
            self.send_response(404); self.end_headers(); return            # video thumbnail not made yet
        if "/thumbnail" in self.path or "/thumb/" in self.path:
            return self._send(b"\xff\xd8fakejpeg", "image/jpeg")
        if self.path.startswith("/api/map/markers"):
            return self._send([{"id": PIC, "lat": 35.0527, "lon": -78.8784, "city": "Springfield", "state": "Illinois", "country": "USA"},
                               {"id": VID, "lat": 0, "lon": 0}, {"id": "bad", "lat": None, "lon": 1}])
        if self.path.endswith("/video/playback") and VID in self.path:
            data = bytes(range(256)) * 40
            rng = self.headers.get("Range")
            if rng:
                a, b = rng.split("=")[1].split("-"); a = int(a); b = int(b or len(data) - 1)
                part = data[a:b + 1]
                self.send_response(206); self.send_header("Content-Range", f"bytes {a}-{b}/{len(data)}")
            else:
                part = data; self.send_response(200)
            self.send_header("Content-Type", "video/mp4"); self.send_header("Content-Length", str(len(part)))
            self.send_header("Accept-Ranges", "bytes"); self.end_headers(); self.wfile.write(part); return
        self._send({})

    def do_POST(self):
        if self.path.startswith("/rmeta/"):
            return self.do_POST_tika()
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            body = {}
        if self.path.startswith("/hook") or self.path.startswith("/ntfy/"):
            HOOKS.append((self.path, dict(self.headers), raw))
            return self._send({})
        if self.path.startswith("/v1/audio/transcriptions"):
            HOOKS.append((self.path, dict(self.headers), raw[:200]))
            return self._send({"text": "Hello from the fake whisper. The tenant called about a leak."})
        if self.path == "/api/embed":
            return self._send({"embeddings": [[0.01 * (i % 7) for i in range(768)]]})
        if self.path == "/api/pull":
            lines = [{"status": "pulling", "total": 100, "completed": 50}, {"status": "success"}]
            return self._send(("\n".join(json.dumps(l) for l in lines) + "\n").encode(), "application/x-ndjson")
        if self.path == "/api/search/metadata":
            SEARCHES.append(body)
            if body.get("visibility") and IMMICH_OLD:
                return self._send({"message": ["property visibility should not exist"]}, code=400)
            items = [{"id": PIC, "originalFileName": "x.jpg", "type": "IMAGE", "localDateTime": "2025-06-01T10:00:00",
                      "livePhotoVideoId": LIVE, "checksum": "abc=",
                      "exifInfo": {"city": "Fayetteville", "state": "North Carolina", "country": "USA", "make": "Apple",
                                   "model": "iPhone 16 Pro", "fNumber": 1.78, "exposureTime": "1/120", "iso": 80,
                                   "focalLength": 6.86, "exifImageWidth": 4032, "exifImageHeight": 3024,
                                   "fileSizeInByte": 2400000},
                      "people": [{"name": "Tyler"}, {"name": ""}]},
                     {"id": VID, "originalFileName": "clip.mov", "type": "VIDEO", "duration": 65120,
                      "localDateTime": "2025-05-01T10:00:00"},
                     # The motion half of a Live Photo: hidden from Immich's timeline, no thumbnail.
                     {"id": LIVE, "originalFileName": "IMG_0068_HEVC.MOV", "type": "VIDEO", "duration": 2000,
                      "visibility": "hidden", "isVisible": False, "localDateTime": "2025-06-01T10:00:00"}]
            return self._send({"assets": {"items": [i for i in items if body.get("type") in (None, i["type"])], "nextPage": None}})
        if self.path == "/api/search/smart":
            return self._send({"assets": {"items": []}})
        msgs = body.get("messages") or []
        if any(m.get("images") for m in msgs):
            return self._send({"message": {"content": "Home Depot receipt total 54.20 for plumbing parts"}})
        if body.get("stream"):
            lines = [{"message": {"content": "Your Duke Energy bill "}, "done": False},
                     {"message": {"content": "was $1,234.50 [1]."}, "done": False}, {"done": True}]
            return self._send(("\n".join(json.dumps(l) for l in lines) + "\n").encode(), "application/x-ndjson")
        prompt = " ".join(str(m.get("content")) for m in msgs)
        self._send({"message": {"content": json.dumps(classify_reply(prompt))}})


_started = False


@pytest.fixture(scope="session", autouse=True)
def fake_servers():
    global _started
    if not _started:
        for port in (9998, 11434, 2283, 8777):
            threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", port), Fake).serve_forever, daemon=True).start()
        _started = True
    yield


def reset_db():
    import psycopg
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as pc:
        # every table, the add-ons' too (the database is a throwaway one: see pytest_configure)
        names = [r[0] for r in pc.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")]
        if names:
            pc.execute("DROP TABLE IF EXISTS " + ", ".join(f'"{n}"' for n in names) + " CASCADE")
    if "onenas.addons" in sys.modules:          # the list of added add-ons lived in the tables just dropped
        sys.modules["onenas.addons"]._cache = (0.0, {})


TEST_PASSWORD = "Correct-Horse-42-Battery"


ALL_ADDONS = ("rentals", "taxes", "household", "ai")


def add_addons(names=ALL_ADDONS):
    """Add add-ons from this checkout's addons/ (after db.init())."""
    from onenas import db, addons
    with db.connect() as c:
        for xid in names:
            addons.install(c, xid)


def client(addons=ALL_ADDONS):
    """A TestClient signed in with TEST_PASSWORD. Creates the password on a fresh database
    (OneNAS always needs one now), or signs in if it's already set. The add-ons named are added
    (from this checkout's addons/), the way an owner adds them on the Add-ons page."""
    from fastapi.testclient import TestClient
    from onenas import api, auth, config, db
    db.init()
    auth.reset_limits()
    config.AUTH["hash"] = None
    config.invalidate()
    with db.connect() as c:
        config.refresh(c, max_age=0)
    cl = TestClient(api.app)
    if not auth.has_password():
        r = cl.post("/api/setup/password", json={"password": TEST_PASSWORD})
    else:
        r = cl.post("/api/login", json={"password": TEST_PASSWORD})
    assert r.status_code == 200, r.text
    add_addons(addons)
    return cl


def look_at_trash(monkeypatch, day=0):
    """The hourly look at the Trash, that many days from now. How many things it deleted for good."""
    import time
    from types import SimpleNamespace
    from onenas import files
    with monkeypatch.context() as m:
        m.setattr(files, "time", SimpleNamespace(time=lambda: time.time() + day * 86400, monotonic=time.monotonic, sleep=time.sleep))
        return files.empty_old()


@pytest.fixture(autouse=True)
def _os_rename_can_be_stood_in_for(monkeypatch):
    """Tests put something of their own in the place of os.rename, to play a disk that's full or another drive. On Linux a
    move asks the system for a rename that never replaces anything first (organize._noreplace): not while they do."""
    from onenas import organize
    real, rename = organize._noreplace, os.rename
    monkeypatch.setattr(organize, "_noreplace", lambda src, dst: os.rename is rename and real(src, dst))


@pytest.fixture(autouse=True)
def _replies_match_schemas():
    """Fails the test that got a reply whose shape differs from app/onenas/schemas.py."""
    from onenas import responses
    before = len(responses.MISMATCHES)
    yield
    new = responses.MISMATCHES[before:]
    assert not new, "API replies that don't match schemas.py:\n" + "\n".join(new)


def pytest_sessionfinish(session):
    """Close the web app's pool of connections: its helpers would still be waiting for work when Python ends, which 3.14 reports as an error."""
    used = sys.modules.get("onenas.db")
    if used is not None and used._pool is not None:
        used._pool.close()


def pytest_terminal_summary(terminalreporter):
    """Which declared replies no test checked (worth a test; not a failure)."""
    try:
        from onenas import responses, schemas
    except Exception:
        return
    unchecked = sorted(f"{m} {p}" for m, p in schemas.ROUTES if (m, p) not in responses.CHECKED)
    if unchecked:
        terminalreporter.write_line(f"replies in schemas.py no test checked: {', '.join(unchecked)}")
