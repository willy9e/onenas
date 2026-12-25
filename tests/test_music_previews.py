"""Music from audio tags (albums, artists, songs, where files belong) and previews for documents."""
import json, os, shutil
from datetime import datetime, timezone
from conftest import reset_db, client

NAS = "/tmp/nas2"


def _setup():
    reset_db()
    from onenas import config, db
    db.init(); config.invalidate()
    shutil.rmtree(f"{NAS}/Mu", ignore_errors=True); os.makedirs(f"{NAS}/Mu/Downloads"); os.makedirs(f"{NAS}/Music/Old", exist_ok=True)
    c = db.connect()
    rows = [("Mu/Downloads/track1.mp3", {"Artist": "Khruangbin", "Album": "Mordechai", "Title": "Time (You and I)", "Track": "3/10", "Year": "2020", "Length": "6:23"}),
            ("Mu/Downloads/track2.flac", {"Artist": "Khruangbin", "Album": "Mordechai", "Title": "First Class", "Track": "1"}),
            ("Mu/Downloads/so-what.m4a", {"Artist": "Miles Davis", "Album artist": "Miles Davis", "Title": "So What"}),
            ("Mu/Downloads/New Recording 12.m4a", {"Length": "1:02"}),
            ("Music/Old/kept.mp3", {"Artist": "X", "Album": "Y", "Title": "Z"}),
            ("Mu/iTunes/iTunes Media/Music/A/B/c.mp3", {"Artist": "A", "Album": "B", "Title": "c"})]
    ids = {}
    for path, meta in rows:
        os.makedirs(os.path.dirname(f"{NAS}/{path}"), exist_ok=True); open(f"{NAS}/{path}", "w").write("x")
        ids[path] = c.execute("INSERT INTO items (path, name, ext, status, meta, mtime) VALUES (%s, %s, %s, 'done', %s, %s) RETURNING id",
                              (path, path.split("/")[-1], os.path.splitext(path)[1], json.dumps(meta),
                               datetime(2025, 7, 4, tzinfo=timezone.utc))).fetchone()["id"]
    return c, ids


def test_music_library_and_filing():
    c, ids = _setup()
    cl = client()
    a = cl.get("/api/music/albums").json()
    got = {(x["artist"], x["album"]): x["n"] for x in a["albums"]}
    assert got[("Khruangbin", "Mordechai")] == 2 and got[("Miles Davis", "Singles")] == 1 and got[("Unknown artist", "Recordings")] == 1
    assert a["tracks"] == 6
    t = cl.get("/api/music/tracks?artist=Khruangbin&album=Mordechai").json()
    assert [x["title"] for x in t] == ["First Class", "Time (You and I)"]          # by track number
    assert [x["artist"] for x in cl.get("/api/music/artists?q=miles").json()] == ["Miles Davis"]
    assert cl.get("/api/music/tracks?q=first").json()[0]["title"] == "First Class"
    # where they belong: tags make the path; recordings go by year; the music folder and iTunes are left alone
    r = cl.post("/api/music/organize").json()
    assert r["suggested"] == 4
    s = {x["from_path"]: x for x in cl.get("/api/suggestions").json()}
    assert s["Mu/Downloads/track1.mp3"]["to_path"] == "Music/Khruangbin/Mordechai/03 Time (You and I).mp3"
    assert s["Mu/Downloads/track1.mp3"]["confidence"] > 0.9 and "tags" in s["Mu/Downloads/track1.mp3"]["reason"]
    assert s["Mu/Downloads/so-what.m4a"]["to_path"] == "Music/Miles Davis/Singles/So What.m4a"
    assert s["Mu/Downloads/New Recording 12.m4a"]["to_path"] == "Audio/Recordings/2025/New Recording 12.m4a"
    assert "Music/Old/kept.mp3" not in s and not any("iTunes" in p for p in s)
    assert cl.post("/api/music/organize").json()["suggested"] == 0                  # not twice
    # turning it off
    assert cl.put("/api/settings", json={"music_organize": False, "music_menu": False}).status_code == 200
    from onenas import config; config.invalidate()
    assert cl.post("/api/music/organize").status_code == 409 and cl.get("/api/config").json()["music_menu"] is False


def test_document_previews(tmp_path, monkeypatch):
    reset_db()
    from onenas import config, db, thumbs
    db.init(); config.invalidate()
    monkeypatch.setattr(thumbs, "CACHE_DIR", str(tmp_path))
    os.makedirs(f"{NAS}/Pv", exist_ok=True)
    open(f"{NAS}/Pv/setup.sh", "w").write("#!/bin/sh\nset -eu\necho hello\n")
    open(f"{NAS}/Pv/notes.docx", "wb").write(b"PK\x03\x04 not a real docx")
    open(f"{NAS}/Pv/broken.pdf", "wb").write(b"not a pdf at all")
    from reportlab.pdfgen import canvas
    cv = canvas.Canvas(f"{NAS}/Pv/receipt.pdf"); cv.drawString(72, 720, "Driveway repair receipt"); cv.save()
    c = db.connect()
    ids = {}
    for name, ext, text in [("setup.sh", ".sh", None), ("notes.docx", ".docx", "Meeting notes\nItem one"), ("broken.pdf", ".pdf", None), ("receipt.pdf", ".pdf", None)]:
        ids[name] = c.execute("INSERT INTO items (path, name, ext, status, text_content) VALUES (%s, %s, %s, 'done', %s) RETURNING id",
                              (f"Pv/{name}", name, ext, text)).fetchone()["id"]
    cl = client()
    for n in ("setup.sh", "notes.docx", "receipt.pdf"):
        r = cl.get(f"/api/thumb/{ids[n]}")
        assert r.status_code == 200 and r.headers["content-type"] == "image/webp", n
    r = cl.get(f"/api/thumb/{ids['broken.pdf']}?why=1")
    assert r.status_code == 404 and r.json()["type_supported"] and "pdfium" in r.json()["why"]
    assert {".sh", ".docx", ".md", ".pdf"} <= set(cl.get("/api/config").json()["thumb_exts"])
