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
