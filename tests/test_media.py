"""Separate photo/video tabs, video playback, thumbnail fallback, map points."""
import json, os
import conftest
from conftest import LIVE, PIC, VID, reset_db, client


def test_media_tabs_video_and_map():
    reset_db()
    from fastapi.testclient import TestClient
    from onenas import api, config, db, scanner
    db.init(); config.invalidate(); config.MEDIA_TABS = "separate"
    os.makedirs("/tmp/nas2/Jobs", exist_ok=True); os.makedirs("/tmp/nas2/Photos", exist_ok=True)
    for p in ("Jobs/roof.jpg", "Photos/beach.jpg", "Jobs/notes.txt"):
        open(f"/tmp/nas2/{p}", "w").write("x")
    c = db.connect(); scanner.scan(c)
    geo = {"Jobs/roof.jpg": {"geo:lat": "35.2271", "geo:long": "-80.8431"},
           "Photos/beach.jpg": {"geo:lat": "34.2", "geo:long": "-77.8"},          # in Immich's folder: skipped
           "Jobs/notes.txt": {"geo:lat": "not a number", "geo:long": "1"}}
    for p, m in geo.items():
        c.execute("UPDATE items SET meta=%s WHERE path=%s", (json.dumps(m), p))
    cl = client()

    assert cl.get("/api/config").json()["media_tabs"] == "separate"
    from onenas.connectors.immich import _duration
    assert [_duration(x) for x in (65120, 3723000, "0:01:05.120000", "1:02:03.5", 0, None, "junk", 400, True)] == \
        ["1:05", "1:02:03", "1:05", "1:02:03", None, None, None, None, None]
    both = cl.get("/api/photos/timeline").json()["items"]
    assert [i["type"] for i in both] == ["IMAGE", "VIDEO"] and both[1]["duration"] == "1:05"
    assert [i["type"] for i in cl.get("/api/photos/timeline", params={"kind": "videos"}).json()["items"]] == ["VIDEO"]
    assert [i["type"] for i in cl.get("/api/photos/timeline", params={"kind": "photos"}).json()["items"]] == ["IMAGE"]

    # Live Photos: the photo carries its clip; the clip itself (hidden in Immich, no thumbnail) isn't listed
    assert both[0]["live"] == LIVE and both[1]["live"] is None
    # the hover card's details, and what was asked of Immich
    d = both[0]
    assert (d["place"], d["camera"], d["settings"], d["dims"], d["bytes"], d["people"]) == (
        "Fayetteville, North Carolina, USA", "Apple iPhone 16 Pro", "f/1.78 · 1/120 · ISO 80 · 6.86mm", "4032×3024", 2400000, ["Tyler"])
    assert d["checksum"] == "abc=" and "place" not in both[1]
    assert conftest.SEARCHES[-1].get("withExif") is True
    vids = cl.get("/api/photos/timeline", params={"kind": "videos"}).json()["items"]
    assert [v["id"] for v in vids] == [VID]
    assert conftest.SEARCHES[-1].get("visibility") == "timeline"
    conftest.IMMICH_OLD = True   # an Immich from before "visibility": asks again without it
    try:
        assert [v["id"] for v in cl.get("/api/photos/timeline", params={"kind": "videos"}).json()["items"]] == [VID]
        assert "visibility" not in conftest.SEARCHES[-1]
    finally:
        conftest.IMMICH_OLD = False
    assert cl.get(f"/api/immich/video/{LIVE}").status_code == 200
    # opened from the map, the lightbox asks for the photo's details to learn it's Live
    assert cl.get(f"/api/immich/asset/{PIC}").json()["live"] == LIVE
    assert cl.get("/api/immich/asset/..%2Fadmin").status_code == 404


    # video thumbnail not made yet in Immich -> falls back to the preview; bad ids refused
    assert cl.get(f"/api/immich/thumb/{VID}").status_code == 200
    assert cl.get("/api/immich/thumb/..%2F..%2Fadmin").status_code == 404

    # video playback with seeking
    r = cl.get(f"/api/immich/video/{VID}", headers={"Range": "bytes=10-19"})
    assert r.status_code == 206 and r.content == bytes(range(10, 20)) and r.headers["content-range"] == "bytes 10-19/10240"
    r = cl.get(f"/api/immich/video/{VID}")
    assert r.status_code == 200 and len(r.content) == 10240 and r.headers["accept-ranges"] == "bytes"

    # map: Immich markers (bad ones dropped) + geotagged NAS files outside photo folders
    m = cl.get("/api/map/points").json()
    assert m["immich"] == [{"id": PIC, "lat": 35.0527, "lon": -78.8784, "place": "Springfield, Illinois, USA"}]
    assert [(f["name"], f["lat"], f["lon"], f["folder"]) for f in m["files"]] == [("roof.jpg", 35.2271, -80.8431, "Jobs")]

    cl.put("/api/settings", json={"media_tabs": "together"}); config.invalidate()
    assert cl.get("/api/config").json()["media_tabs"] == "together"
    cl.put("/api/settings", json={"media_tabs": "nonsense"}); config.invalidate()
    assert cl.get("/api/config").json()["media_tabs"] == "separate"
    c.close()


def test_live_photos_on_the_nas_are_paired():
    """IMG_0068.HEIC with IMG_0068.MOV next to it (an iPhone export) is a Live Photo in search."""
    reset_db()
    from onenas import config, db, scanner
    db.init(); config.invalidate()
    import shutil
    shutil.rmtree("/tmp/nas2/LiveTest", ignore_errors=True); os.makedirs("/tmp/nas2/LiveTest")
    for n in ("IMG_0068.HEIC", "IMG_0068.MOV", "IMG_0070.JPG", "notes.txt"):
        open(f"/tmp/nas2/LiveTest/{n}", "w").write("x")
    c = db.connect(); scanner.scan(c)
    ids = {r["name"]: r["id"] for r in c.execute("SELECT id, name FROM items WHERE path LIKE 'LiveTest/%'")}
    cl = client()
    res = {r["name"]: r for r in cl.get("/api/search", params={"folder": "LiveTest"}).json()["results"]}
    assert res["IMG_0068.HEIC"]["live_id"] == ids["IMG_0068.MOV"]
    assert "live_id" not in res["IMG_0070.JPG"] and "live_id" not in res["notes.txt"]
    assert cl.get(f"/api/items/{ids['IMG_0068.HEIC']}").json()["live_id"] == ids["IMG_0068.MOV"]
    assert "live_id" not in cl.get(f"/api/items/{ids['IMG_0070.JPG']}").json()


def test_immich_videos_without_a_thumbnail_get_one(monkeypatch, tmp_path):
    """When Immich has no thumbnail for a video (a codec it couldn't read), OneNAS makes one
    from the original with ffmpeg, caches it, and doesn't retry a failure right away."""
    reset_db()
    from onenas import thumbs
    from PIL import Image
    monkeypatch.setattr(thumbs, "CACHE_DIR", str(tmp_path))
    calls = []
    def frame(url, size, headers=None, timeout=90):
        calls.append((url, headers))
        return Image.new("RGB", (64, 48), "red") if "bbbb" in url else None
    monkeypatch.setattr(thumbs.formats, "video_frame", frame)
    cl = client()
    vid = "bbbbdead-0000-4000-8000-000000000001"                           # Immich has no thumbnail for it
    r = cl.get(f"/api/immich/thumb/{vid}?kind=video")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert calls[0][0].endswith(f"/api/assets/{vid}/original") and calls[0][1].startswith("x-api-key: ")
    assert cl.get(f"/api/immich/thumb/{vid}?kind=video").status_code == 200 and len(calls) == 1   # cached
    other = "ccccdead-0000-4000-8000-00000000abcd"
    assert cl.get(f"/api/immich/thumb/{other}?kind=video").status_code == 404
    assert cl.get(f"/api/immich/thumb/{other}?kind=video").status_code == 404 and len(calls) == 2  # not retried
    assert cl.get(f"/api/immich/thumb/{other}").status_code == 404 and len(calls) == 2             # photos: no ffmpeg
