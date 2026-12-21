"""Camera RAW files are photos (never sent to the AI), with previews, camera details and GPS."""
import os, shutil
from conftest import reset_db, client

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def test_raw_metadata_from_exif():
    from onenas import raw
    shutil.copy(f"{FIX}/sony_exif.jpg", "/tmp/A7R00124.ARW")
    m = raw.metadata("/tmp/A7R00124.ARW", ".arw")
    assert m["RAW format"] == "Sony RAW (ARW)"
    assert m["Make"] == "SONY" and m["Model"] == "ILCE-7RM5" and m["Lens"] == "FE 24-70mm F2.8 GM II"
    assert m["FNumber"] == "f/2.8" and m["ISO"] == "400" and m["ExposureTime"] == "1/250" and m["FocalLength"] == "35 mm"
    assert m["DateTimeOriginal"] == "2026-05-23T10:15:30"
    assert (m["geo:lat"], m["geo:long"]) == ("35.0525", "-78.878333")      # S/W refs make it negative
    assert raw.BRANDS[".cr3"] == "Canon"


def test_raw_files_indexed_as_photos_with_previews():
    reset_db()
    from fastapi.testclient import TestClient
    from onenas import api, config, db, extract, scanner
    db.init(); config.invalidate()
    d = "/tmp/nas2/Master Lightroom Catalog/2026-05-23"
    shutil.rmtree("/tmp/nas2/Master Lightroom Catalog", ignore_errors=True); os.makedirs(d)
    shutil.copy(f"{FIX}/sony_exif.jpg", f"{d}/20260523-A7R00124.ARW")
    shutil.copy(f"{FIX}/sample.dng", f"{d}/IMG_0001.DNG")
    c = db.connect()
    scanner.scan(c)
    # an ARW that failed as a "document" in older versions gets retried on upgrade
    c.execute("UPDATE items SET status='error', error='ai: cannot identify image file' WHERE ext='.arw'")
    c.execute("DELETE FROM state WHERE key = 'migrated_raw_v07'")   # as if upgrading from before it
    db.init()
    assert c.execute("SELECT status FROM items WHERE ext='.arw'").fetchone()["status"] == "new"

    while extract.process_batch(c):
        pass
    rows = {r["ext"]: r for r in c.execute(
        "SELECT ext, kind, status, category, mime, meta, error FROM items WHERE path LIKE 'Master Lightroom%'")}
    for ext in (".arw", ".dng"):
        r = rows[ext]
        assert (r["kind"], r["status"], r["category"], r["mime"], r["error"]) == ("image", "done", "Media", "image/x-raw", None), r
    assert rows[".arw"]["meta"]["Model"] == "ILCE-7RM5" and rows[".dng"]["meta"]["RAW format"] == "DNG RAW (DNG)"

    cl = client()
    dng = c.execute("SELECT id FROM items WHERE ext='.dng'").fetchone()["id"]
    for size in ("", "large"):
        t = cl.get(f"/api/thumb/{dng}", params={"size": size} if size else {})
        assert t.status_code == 200 and t.headers["content-type"] == "image/jpeg" and t.content[:2] == b"\xff\xd8"
    arw = c.execute("SELECT id FROM items WHERE ext='.arw'").fetchone()["id"]
    assert cl.post(f"/api/items/{arw}/vision").status_code == 400                    # never sent to the AI
    pts = cl.get("/api/map/points").json()["files"]
    assert [p["name"] for p in pts] == ["20260523-A7R00124.ARW"]                      # geotagged RAW on the map
    assert cl.get(f"/api/items/{arw}").json()["has_thumb"] is True
    c.close()
