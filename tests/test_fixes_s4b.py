"""Fixes to scans, the Map, sensitive pictures and albums: each test here failed before its fix."""
import io
import json
import os
import shutil

import pytest

from conftest import PIC, TEST_PASSWORD, client, reset_db

OTHER = "Another-Strong-Pass-88"


@pytest.fixture()
def cl():
    reset_db()
    return client(addons=())


@pytest.fixture()
def nas():
    from onenas import config
    for n in os.listdir(config.DATA_ROOT) if os.path.isdir(config.DATA_ROOT) else []:
        if n.startswith(("S4b", "Users", "_to_delete")):
            shutil.rmtree(os.path.join(config.DATA_ROOT, n), ignore_errors=True)
    return config.DATA_ROOT


def _file(rel, body=b"x", **cols):
    from onenas import config, db
    full = os.path.join(config.DATA_ROOT, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    open(full, "wb").write(body)
    keys = ["path", "name", "ext", "status", "size", *cols]
    vals = [rel, os.path.basename(rel), os.path.splitext(rel)[1].lower(), "done", len(body), *cols.values()]
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(keys)}) VALUES ({', '.join(['%s'] * len(keys))}) "
                         "ON CONFLICT (path) DO UPDATE SET status='done' RETURNING id", vals).fetchone()["id"]


def _jpeg(color="red", size=(64, 48)):
    from PIL import Image
    b = io.BytesIO(); Image.new("RGB", size, color).save(b, "JPEG"); return b.getvalue()


def _account(cl, name, **more):
    r = cl.post("/api/accounts", json={"name": name, "password": OTHER, **more})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _signin(name):
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


# ---------------------------------------------------------------- scans
def _page(who):
    """A photographed page waiting in the cache, as a save names it: all of the photo is the page."""
    r = who.post("/api/capture/page", content=_jpeg("white", (300, 400)), headers={"Content-Type": "image/jpeg"})
    assert r.status_code == 200, r.text
    return {"id": r.json()["id"], "corners": [[0, 0], [1, 0], [1, 1], [0, 1]]}


def test_a_scan_is_refused_where_an_upload_is(cl, nas, tmp_path, monkeypatch):
    monkeypatch.setenv("CACHE_DIR", str(tmp_path / "cache"))
    from onenas import config
    os.makedirs(os.path.join(nas, "S4b/Vault"))
    assert cl.post("/api/locked", json={"path": "S4b/Vault"}).status_code == 200
    outside = tmp_path / "outside"; outside.mkdir()
    os.symlink(outside, os.path.join(nas, "S4b/Elsewhere"))            # a link that leads out of the NAS
    _account(cl, "Ed", role="editor")
    refused = [("S4b/Vault", "locked folder"), ("S4b/Vault/Deeper", "locked folder"), ("S4b/Trip.photoslibrary/originals", "app library"),
               ("_to_delete/S4b", "Trash"), ("S4b/Elsewhere/In", "isn't a place inside OneNAS")]
    for who in (cl, _signin("Ed")):
        page = _page(who)
        for folder, why in refused:
            r = who.post("/api/capture/save", json={"pages": [page], "name": "Passport", "folder": folder})
            assert r.status_code == 400 and why in r.json()["detail"], (folder, r.text)
        # nothing was written or made, and the page is still there for a folder that takes it
        assert os.listdir(os.path.join(nas, "S4b/Vault")) == [] and os.listdir(outside) == []
        assert not os.path.exists(os.path.join(nas, "S4b/Trip.photoslibrary")) and not os.path.exists(os.path.join(nas, "_to_delete/S4b"))
        # a folder that isn't there yet is still made, at the top too (the iPhone app's scans count on it)
        s = who.post("/api/capture/save", json={"pages": [page], "name": "Passport", "folder": "S4bnew/Scans"})
        assert s.status_code == 200 and s.json()["path"] in ("S4bnew/Scans/Passport.pdf", "S4bnew/Scans/Passport (2).pdf"), s.text
        assert os.path.isfile(os.path.join(nas, s.json()["path"]))
    # the folder OneNAS picks itself is held to the same: a locked inbox takes no scan either
    os.makedirs(os.path.join(nas, config.INBOX_FOLDER), exist_ok=True)
    before = sorted(os.listdir(os.path.join(nas, config.INBOX_FOLDER)))
    page = _page(cl)
    assert cl.post("/api/locked", json={"path": config.INBOX_FOLDER}).status_code == 200
    r = cl.post("/api/capture/save", json={"pages": [page], "name": "S4b passport"})
    assert r.status_code == 400 and "locked folder" in r.json()["detail"], r.text
    assert sorted(os.listdir(os.path.join(nas, config.INBOX_FOLDER))) == before
    # and without the lock it goes into the inbox, as it always did
    assert cl.post("/api/locked/remove", json={"path": config.INBOX_FOLDER, "password": TEST_PASSWORD}).status_code == 200
    s = cl.post("/api/capture/save", json={"pages": [page], "name": "S4b passport"}).json()
    assert s["inbox"] is True and os.path.dirname(s["path"]) == config.INBOX_FOLDER
    os.unlink(os.path.join(nas, s["path"]))


# ---------------------------------------------------------------- sensitive pictures on the Map and a person's page
PLACE = json.dumps({"geo:lat": "35.2271", "geo:long": "-80.8431"})


def _points(who):
    """The Map's pins by their ids: Immich's, and the NAS's own files."""
    m = who.get("/api/map/points").json()
    return {p["id"]: p for p in m["immich"]}, {f["id"]: f for f in m["files"]}


def _person(name, photos):
    """Somebody whose face was found in each of these photos."""
    from onenas import db
    with db.connect() as c:
        pid = c.execute("INSERT INTO people (name) VALUES (%s) RETURNING id", (name,)).fetchone()["id"]
        for i in photos:
            c.execute("INSERT INTO faces (item_id, box, score, embedding, person_id) VALUES (%s, %s, 0.95, %s::vector, %s)",
                      (i, [0.2, 0.2, 0.3, 0.3], str([0.1] * 128), pid))
    return pid


def test_the_map_and_a_persons_page_say_which_pictures_are_sensitive(cl, nas, monkeypatch):
    monkeypatch.setenv("ONENAS_TESTS", "1"); monkeypatch.delenv("ONENAS_MEMO", raising=False)    # no kept lists: those have their own test
    roof = _file("S4b/Map/roof.jpg", _jpeg(), meta=PLACE)
    yard = _file("S4b/Map/yard.jpg", _jpeg("green"), meta=PLACE)
    anna = _person("Anna", [roof, yard])
    # nothing marked: the pins are as they always were, with no word about it
    im, fs = _points(cl)
    assert im[PIC] == {"id": PIC, "lat": 35.0527, "lon": -78.8784, "place": "Springfield, Illinois, USA"}
    assert fs[roof] == {"id": roof, "lat": 35.2271, "lon": -80.8431, "name": "roof.jpg", "kind": "image", "folder": "S4b/Map"}
    # marked, with the default option (blur until tapped): the pages have to be told which ones to blur
    assert cl.get("/api/prefs").json()["prefs"]["photos.sensitive"] == "blur"
    assert cl.post(f"/api/immich/asset/{PIC}/sensitive", json={"on": True}).json()["sensitive"] is True
    assert cl.post(f"/api/items/{roof}/sensitive", json={"on": True}).json()["sensitive"] is True
    im, fs = _points(cl)
    assert im[PIC] == {"id": PIC, "lat": 35.0527, "lon": -78.8784, "place": "Springfield, Illinois, USA", "sensitive": True}
    assert fs[roof]["sensitive"] is True and "sensitive" not in fs[yard]
    assert cl.get(f"/api/immich/asset/{PIC}").json()["sensitive"] is True
    marks = {ph["id"]: ph["sensitive"] for ph in cl.get(f"/api/people/{anna}").json()["photos"]}
    assert marks == {roof: True, yard: None}
    # another account sees the same marks
    _account(cl, "Vi", role="viewer")
    vi = _signin("Vi")
    im, fs = _points(vi)
    assert im[PIC]["sensitive"] is True and fs[roof]["sensitive"] is True and "sensitive" not in fs[yard]
    # taken back: Immich's pins, written out once and kept, don't go on saying it
    assert cl.post(f"/api/immich/asset/{PIC}/sensitive", json={"on": False}).json()["sensitive"] is False
    assert "sensitive" not in _points(cl)[0][PIC] and cl.get(f"/api/immich/asset/{PIC}").json()["sensitive"] is False
    assert cl.post(f"/api/immich/asset/{PIC}/sensitive", json={"on": True}).status_code == 200
    assert _points(cl)[0][PIC]["sensitive"] is True
    # an account that hides them gets neither pin nor photo, as before
    assert cl.put("/api/prefs", json={"photos.sensitive": "hide"}).status_code == 200
    im, fs = _points(cl)
    assert PIC not in im and roof not in fs and yard in fs
    assert [ph["id"] for ph in cl.get(f"/api/people/{anna}").json()["photos"]] == [yard]
    assert cl.get(f"/api/immich/asset/{PIC}").status_code == 404


# ---------------------------------------------------------------- marking a file as sensitive
def _mark_of(item_id):
    from onenas import db
    with db.connect() as c:
        r = c.execute("SELECT sensitive, sensitive_by FROM items WHERE id = %s", (item_id,)).fetchone()
    return r["sensitive"], r["sensitive_by"]


def test_marking_a_file_the_account_may_not_see_changes_nothing(cl, nas):
    from onenas import config, db
    _account(cl, "Ed", role="editor"); _account(cl, "Ann")
    hers = _file(f"{config.HOMES_FOLDER}/Ann/private.jpg", _jpeg("blue"))
    shot = _file("S4b/Shots/beach.jpg", _jpeg())
    ed = _signin("Ed")
    assert ed.get(f"/api/items/{hers}").status_code == 404                  # Ann's home folder is hers
    assert ed.post(f"/api/items/{hers}/sensitive", json={"on": True}).status_code == 404
    assert _mark_of(hers) == (None, None)                                   # refused, and nothing was changed
    with db.connect() as c:
        c.execute("UPDATE items SET sensitive = true, sensitive_by = 'ai' WHERE id = %s", (hers,))
    assert ed.post(f"/api/items/{hers}/sensitive", json={"on": False}).status_code == 404
    assert _mark_of(hers) == (True, "ai")
    # what the account may see is marked as before, and a number that is no file says so
    assert ed.post(f"/api/items/{shot}/sensitive", json={"on": True}).json() == {"ok": True, "sensitive": True}
    assert _mark_of(shot) == (True, "you")
    r = ed.post("/api/items/987654321/sensitive", json={"on": True})
    assert r.status_code == 404 and r.json()["detail"] == "No such file"
    assert cl.post(f"/api/items/{hers}/sensitive", json={"on": False}).json() == {"ok": True, "sensitive": False}     # the owner sees everything
    assert _mark_of(hers) == (False, "you")


def test_an_account_made_to_hide_sensitive_pictures_cannot_unmark_them(cl, nas):
    kid_id = _account(cl, "Kid", role="editor")
    assert cl.put(f"/api/accounts/{kid_id}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    night = _file("S4b/Shots/night.jpg", _jpeg(), sensitive=True, sensitive_by="ai")
    day = _file("S4b/Shots/day.jpg", _jpeg("blue"))
    assert cl.post(f"/api/immich/asset/{PIC}/sensitive", json={"on": True}).status_code == 200
    kid = _signin("Kid")
    assert kid.get(f"/api/thumb/{night}").status_code == 404
    # saying "not sensitive" by the file's number would bring it back for the account: refused, like the file itself
    assert kid.post(f"/api/items/{night}/sensitive", json={"on": False}).status_code == 404
    assert _mark_of(night) == (True, "ai") and kid.get(f"/api/thumb/{night}").status_code == 404
    assert kid.post(f"/api/immich/asset/{PIC}/sensitive", json={"on": False}).status_code == 404
    assert cl.get(f"/api/immich/asset/{PIC}").json()["sensitive"] is True
    # marking is still theirs to do
    assert kid.post(f"/api/items/{day}/sensitive", json={"on": True}).json() == {"ok": True, "sensitive": True}
    assert kid.post(f"/api/immich/asset/{PIC}/sensitive", json={"on": True}).json() == {"ok": True, "sensitive": True}
    # an account that hides them by its own choice can take a mark back: it could as well change its option
    assert cl.put("/api/prefs", json={"photos.sensitive": "hide"}).status_code == 200
    assert cl.post(f"/api/items/{night}/sensitive", json={"on": False}).json() == {"ok": True, "sensitive": False}
    assert cl.post(f"/api/immich/asset/{PIC}/sensitive", json={"on": False}).json() == {"ok": True, "sensitive": False}
