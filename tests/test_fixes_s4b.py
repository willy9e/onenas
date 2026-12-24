"""Fixes to scans, the Map, sensitive pictures and albums: each test here failed before its fix."""
import io
import json
import os
import shutil
from datetime import date, timedelta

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

    def sweep():
        for n in os.listdir(config.DATA_ROOT) if os.path.isdir(config.DATA_ROOT) else []:
            if n.startswith(("S4b", "Users", "_to_delete")):
                shutil.rmtree(os.path.join(config.DATA_ROOT, n), ignore_errors=True)
    sweep()
    yield config.DATA_ROOT
    sweep()                 # nothing of these tests is left for another file's scan to find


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


def test_coming_up_and_an_albums_page_say_which_pictures_are_sensitive(cl, nas):
    day = (date.today() + timedelta(days=20)).isoformat()
    card = _file("S4b/Cards/passport.jpg", _jpeg(), expires=day)          # a picture with a date of its own
    shot = _file("S4b/Cards/beach.jpg", _jpeg("blue"))                    # and one with a reminder
    bill = _file("S4b/Cards/bill.pdf", b"%PDF", expires=day)
    assert cl.post(f"/api/items/{shot}/reminders", json={"on_date": day, "text": "Print it"}).status_code == 200
    aid = cl.post("/api/albums", json={"name": "Cards", "items": [card, shot, bill]}).json()["id"]

    def due(who):
        return {r["id"]: (r["label"], r["expires"], r.get("sensitive")) for r in who.get("/api/deadlines?days=60").json()}

    def in_album(who):
        return {i["id"]: i["sensitive"] for i in who.get(f"/api/albums/{aid}").json()["items"]}
    # nothing marked: the rows are as they always were, with no word about it
    was = due(cl)
    assert set(was) == {card, shot, bill} and {s for *_, s in was.values()} == {None} and was[shot][:2] == ("Print it", day)
    for i in (card, shot):
        assert cl.post(f"/api/items/{i}/sensitive", json={"on": True}).status_code == 200
    # marked, with the default option (blur until tapped): each page is told which ones to blur
    assert due(cl) == {card: (*was[card][:2], True), shot: ("Print it", day, True), bill: was[bill]}
    assert in_album(cl) == {card: True, shot: True, bill: None}
    # another account sees the same marks; one that hides them isn't told of those files at all
    vi_id = _account(cl, "Vi", role="viewer")
    assert cl.put(f"/api/albums/{aid}/share", json={"users": [vi_id]}).status_code == 200
    vi = _signin("Vi")
    assert due(vi) == due(cl) and in_album(vi) == in_album(cl)
    assert vi.put("/api/prefs", json={"photos.sensitive": "hide"}).status_code == 200
    assert due(vi) == {bill: was[bill]} and in_album(vi) == {bill: None}
    assert set(due(cl)) == {card, shot, bill}                                            # its own choice, not the owner's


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


# ---------------------------------------------------------------- albums
def _album_card(who, aid):
    return next(a for a in who.get("/api/albums").json() if a["id"] == aid)


def _album_row(aid):
    from onenas import db
    with db.connect() as c:
        return c.execute("SELECT name, smart, cover FROM albums WHERE id = %s", (aid,)).fetchone()


def test_an_albums_cover_is_a_file_that_is_in_it(cl, nas):
    from onenas import db
    kid_id = _account(cl, "Kid", folders="S4b/Kid")
    os.makedirs(os.path.join(nas, "S4b/Kid"), exist_ok=True)
    beach = _file("S4b/Trips/beach.jpg", _jpeg("blue"))
    hike = _file("S4b/Trips/hike.jpg", _jpeg("green"))
    other = _file("S4b/Private/secret.jpg", _jpeg())            # a picture that isn't in the album
    aid = cl.post("/api/albums", json={"name": "Summer", "items": [beach, hike]}).json()["id"]
    put = lambda who, body, album=aid: who.put(f"/api/albums/{album}", json=body)   # noqa: E731
    usual = _album_card(cl, aid)["cover"]                       # until one is chosen: the file added last
    assert usual in (beach, hike)
    # only null or the number of a file in the album, and nothing else in the request is done when it's refused
    for bad in (other, 987654321, 10 ** 30, "x", str(hike), True, 1.5, [hike], {"id": hike}):
        r = put(cl, {"name": "Renamed", "cover": bad, "others_add": True})
        assert r.status_code == 400 and "cover" in r.json()["detail"], (bad, r.text)
    assert _album_row(aid)["cover"] is None and _album_card(cl, aid)["name"] == "Summer" and not _album_card(cl, aid)["others_add"]
    assert put(cl, {"cover": hike}).json() == {"ok": True, "added": 0}
    assert _album_card(cl, aid)["cover"] == hike and cl.get(f"/api/albums/{aid}").json()["album"]["cover"] == hike
    # a file no picture can be made of can be in an album, and not on its front
    packed = _file("S4b/Trips/all.zip", b"PK")
    assert put(cl, {"add": [packed]}).json()["added"] == 1
    r = put(cl, {"cover": packed})
    assert r.status_code == 400 and "picture" in r.json()["detail"] and _album_row(aid)["cover"] == hike
    assert put(cl, {"remove": [packed]}).status_code == 200 and _album_row(aid)["cover"] == hike
    # taking the cover's file out takes it off the front: the album shows its usual cover again
    assert put(cl, {"remove": [hike]}).json()["ok"]
    assert _album_row(aid)["cover"] is None and cl.get(f"/api/albums/{aid}").json()["album"]["cover"] is None
    assert _album_card(cl, aid)["cover"] == beach
    assert put(cl, {"add": [hike]}).json()["added"] == 1 and _album_row(aid)["cover"] is None      # and it stays off when the file comes back
    # a number saved before this was checked, or of a file that has gone since, isn't shown as the cover
    with db.connect() as c:
        c.execute("UPDATE albums SET cover = %s WHERE id = %s", (other, aid))
    assert _album_card(cl, aid)["cover"] in (beach, hike) and cl.get(f"/api/albums/{aid}").json()["album"]["cover"] is None
    assert put(cl, {"cover": beach}).status_code == 200 and _album_card(cl, aid)["cover"] == beach
    assert put(cl, {"cover": None}).status_code == 200 and _album_row(aid)["cover"] is None
    # someone it's shared with who may add to it can choose the cover too, as the iPhone app offers
    assert cl.put(f"/api/albums/{aid}/share", json={"users": [kid_id]}).json()["users"] == [kid_id]
    kid = _signin("Kid")
    assert put(kid, {"cover": beach}).status_code == 403        # not until they may add
    assert put(cl, {"others_add": True}).status_code == 200
    assert put(kid, {"cover": beach}).json() == {"ok": True, "added": 0} and _album_card(kid, aid)["cover"] == beach
    assert put(kid, {"cover": other}).status_code == 400
    assert put(kid, {"remove": [beach], "cover": None}).json()["ok"]        # the app's "take out", when the cover is among them
    assert _album_row(aid)["cover"] is None and _album_card(cl, aid)["cover"] == hike
    # a smart album holds what its search finds: its cover is a file the account can see
    smart = cl.post("/api/albums", json={"name": "Trips", "smart": {"folder": "S4b/Trips"}}).json()["id"]
    assert _album_card(cl, smart)["cover"] is None
    assert put(cl, {"cover": 987654321}, smart).status_code == 400
    assert put(cl, {"cover": beach}, smart).status_code == 200 and _album_card(cl, smart)["cover"] == beach
    assert put(cl, {"remove": [beach]}, smart).status_code == 200 and _album_row(smart)["cover"] == beach     # nothing is taken out of a search
    assert cl.put(f"/api/albums/{smart}/share", json={"users": [kid_id]}).status_code == 200 and put(cl, {"others_add": True}, smart).status_code == 200
    mine = _file("S4b/Kid/drawing.jpg", _jpeg("green"))
    assert put(kid, {"cover": hike}, smart).status_code == 400              # outside the folders the account has
    assert _album_row(smart)["cover"] == beach
    assert put(kid, {"cover": mine}, smart).status_code == 200 and _album_row(smart)["cover"] == mine
    with db.connect() as c:
        c.execute("DELETE FROM items WHERE id = %s", (mine,))                # the index has forgotten the file
    assert _album_card(cl, smart)["cover"] is None and cl.get(f"/api/albums/{smart}").json()["album"]["cover"] is None


def test_a_smart_album_needs_more_than_an_order(cl, nas):
    _file("S4b/Trips/beach.jpg", _jpeg("blue")); _file("S4b/Trips/hike.jpg", _jpeg("green")); _file("S4b/Other/else.jpg", _jpeg())
    nothing = "A smart album needs something to look for"
    # an order alone, or with parts that say nothing, would hold every file the account can see
    for rule in ({"sort": "newest"}, {"sort": "newest", "q": "", "tag": None}, {"sort": "oldest", "q": "   "}, {"q": " "}):
        r = cl.post("/api/albums", json={"name": "All", "smart": rule})
        assert r.status_code == 400 and r.json()["detail"] == nothing, (rule, r.text)
    assert cl.get("/api/albums").json() == []
    trips = cl.post("/api/albums", json={"name": "Trips", "smart": {"folder": "S4b/Trips"}}).json()["id"]
    r = cl.put(f"/api/albums/{trips}", json={"name": "Everything", "smart": {"sort": "oldest"}})
    assert r.status_code == 400 and r.json()["detail"] == nothing
    assert _album_row(trips)["name"] == "Trips" and _album_row(trips)["smart"] == {"folder": "S4b/Trips"}       # refused whole: not renamed either
    assert cl.get(f"/api/albums/{trips}").json()["total"] == 2
    # a rename that sends an empty rule along is still a rename, and the album goes by what it did
    assert cl.put(f"/api/albums/{trips}", json={"name": "Trips 2", "smart": {}}).status_code == 200
    assert _album_row(trips)["name"] == "Trips 2" and _album_row(trips)["smart"] == {"folder": "S4b/Trips"}
    # an order with something to look for is a rule
    assert cl.put(f"/api/albums/{trips}", json={"smart": {"folder": "S4b/Trips", "sort": "oldest"}}).status_code == 200
    assert _album_row(trips)["smart"] == {"folder": "S4b/Trips", "sort": "oldest"} and cl.get(f"/api/albums/{trips}").json()["total"] == 2
    assert cl.post("/api/albums", json={"name": "Old first", "smart": {"kind": "image", "sort": "oldest"}}).status_code == 200


def test_a_smart_album_whose_search_comes_down_to_nothing_is_refused(cl, nas):
    _file("S4b/Trips/beach.jpg", _jpeg("blue"), tags=["sea"]); _file("S4b/Trips/a, b.txt"); _file("S4b/Other/else.jpg", _jpeg())
    nothing = "A smart album needs something to look for"
    trips = cl.post("/api/albums", json={"name": "Trips", "smart": {"folder": "S4b/Trips"}}).json()["id"]
    # tags with no tag among them, the top folder, and a folder that is no place on the NAS: every file, all the same
    for rule in ({"tag": ","}, {"tag": " ,\t, "}, {"folder": "/"}, {"folder": "."}, {"folder": ".."}, {"folder": "../x"}, {"folder": " \\ "},
                 {"folder": "/", "tag": ",", "sort": "newest"}, {"kind": ","}, {"date_to": ","}):
        r = cl.post("/api/albums", json={"name": "All", "smart": rule})
        assert r.status_code == 400 and r.json()["detail"] == nothing, (rule, r.text)
        r = cl.put(f"/api/albums/{trips}", json={"name": "Everything", "smart": rule})
        assert r.status_code == 400 and r.json()["detail"] == nothing, (rule, r.text)
    assert [a["name"] for a in cl.get("/api/albums").json()] == ["Trips"] and _album_row(trips)["smart"] == {"folder": "S4b/Trips"}
    # beside something to look for they do no harm, and a comma is something: names have them
    for rule, n in (({"folder": "/", "tag": "sea"}, 1), ({"folder": "S4b/Trips", "tag": ","}, 2), ({"q": ","}, 1)):
        aid = cl.post("/api/albums", json={"name": "Some", "smart": rule}).json()["id"]
        assert cl.get(f"/api/albums/{aid}").json()["total"] == n, rule


def test_a_part_of_a_smart_albums_rule_that_is_too_long_is_refused_not_cut(cl, nas):
    tags = ",".join(f"tag{i:03d}" for i in range(30))          # 209 characters: cut at 200, the list ended in the middle of a tag
    assert len(tags) == 209
    r = cl.post("/api/albums", json={"name": "Tagged", "smart": {"tag": tags}})
    assert r.status_code == 400 and "tags" in r.json()["detail"] and "200" in r.json()["detail"], r.text
    assert cl.get("/api/albums").json() == []
    just = ",".join(f"tag{i:03d}" for i in range(28)) + ",tag2" # exactly 200: kept whole
    assert len(just) == 200
    aid = cl.post("/api/albums", json={"name": "Tagged", "smart": {"tag": just, "nonsense": "y" * 500}}).json()["id"]
    assert cl.get(f"/api/albums/{aid}").json()["album"]["smart"] == {"tag": just}
    # changing one: refused whole, the album keeps its name and what it went by
    r = cl.put(f"/api/albums/{aid}", json={"name": "Renamed", "smart": {"q": "beach", "tag": tags}})
    assert r.status_code == 400 and "tags" in r.json()["detail"], r.text
    assert _album_row(aid)["name"] == "Tagged" and _album_row(aid)["smart"] == {"tag": just}
    # each part is named in plain words, and counted in letters, as the iPhone app counts them
    for key, word in (("q", "words"), ("correspondent", "senders"), ("folder", "folder"), ("category", "categories")):
        r = cl.post("/api/albums", json={"name": "Long", "smart": {key: "y" * 201}})
        assert r.status_code == 400 and word in r.json()["detail"], (key, r.text)
    assert cl.post("/api/albums", json={"name": "Umlauts", "smart": {"q": "ä" * 200}}).status_code == 200


def test_a_rule_made_from_review_is_not_cut_to_fit(cl, nas):
    from onenas import db
    os.makedirs(os.path.join(nas, "S4b/Bills"), exist_ok=True)
    it = _file("S4b/In/bill.pdf", b"%PDF")
    deep = "S4b/Scans/" + "/".join(["a-folder-with-a-long-name"] * 8)          # 217 characters
    assert len(deep) == 217
    with db.connect() as c:
        sid = c.execute("INSERT INTO suggestions (item_id, from_path, to_path, confidence, reason) VALUES (%s, %s, 'S4b/Bills/bill.pdf', 0.9, 'x') RETURNING id",
                        (it, deep + "/bill.pdf")).fetchone()["id"]

        def rules_made():
            return c.execute("SELECT count(*) AS n FROM rules").fetchone()["n"]
        # cut at 200 the pattern lost the end of the folder's path, and matched every folder that begins the same
        r = cl.get(f"/api/suggestions/{sid}/rule?folder=S4b/Bills")
        assert r.status_code == 400 and "folder" in r.json()["detail"] and "Rules" in r.json()["detail"], r.text
        assert cl.post(f"/api/suggestions/{sid}/rule", json={"folder": "S4b/Bills"}).status_code == 400 and rules_made() == 0
        # a folder that just fits is matched whole, with the slash that ends it
        fits = deep[:199]
        c.execute("UPDATE suggestions SET from_path = %s WHERE id = %s", (fits + "/bill.pdf", sid))
        assert cl.get(f"/api/suggestions/{sid}/rule?folder=S4b/Bills").json()["rule"]["pattern"] == fits + "/"
        # the same for a sender's name
        c.execute("UPDATE items SET correspondent = %s WHERE id = %s", ("S" * 201, it))
        r = cl.get(f"/api/suggestions/{sid}/rule?folder=S4b/Bills")
        assert r.status_code == 400 and "sender" in r.json()["detail"], r.text
        assert cl.post(f"/api/suggestions/{sid}/rule", json={"folder": "S4b/Bills"}).status_code == 400 and rules_made() == 0
        c.execute("UPDATE items SET correspondent = %s WHERE id = %s", ("S" * 200, it))
        assert cl.get(f"/api/suggestions/{sid}/rule?folder=S4b/Bills").json()["rule"]["pattern"] == "S" * 200
        made = cl.post(f"/api/suggestions/{sid}/rule", json={"folder": "S4b/Bills"})
        assert made.status_code == 200 and rules_made() == 1


# ---------------------------------------------------------------- the Map's kept list
@pytest.fixture()
def kept(monkeypatch):
    """What memo.py keeps is on, as on a NAS (the tests run without it), and starts empty."""
    from onenas import memo
    monkeypatch.setenv("ONENAS_MEMO", "1")
    memo.forget()
    yield
    memo.forget()


def test_the_map_drops_a_pin_as_soon_as_someone_changes_its_file(cl, nas, kept):
    from onenas import db
    os.makedirs(os.path.join(nas, "S4b/Elsewhere"), exist_ok=True)
    a, b, d, e = (_file(f"S4b/Map/{n}.jpg", _jpeg(), meta=PLACE) for n in "abde")
    pins = lambda: set(_points(cl)[1])                      # noqa: E731
    assert pins() == {a, b, d, e}                           # worked out, and kept from here on
    # trashed: off the Map at once, not up to five minutes later
    assert cl.post("/api/fs/trash", json={"item_ids": [a]}).json()["trashed"] == 1
    assert pins() == {b, d, e}
    # moved: under its new folder at once
    assert cl.post("/api/fs/move", json={"item_ids": [b], "to": "S4b/Elsewhere"}).json()["moved"] == 1
    assert _points(cl)[1][b]["folder"] == "S4b/Elsewhere"
    # marked sensitive, for an account that hides those
    assert cl.put("/api/prefs", json={"photos.sensitive": "hide"}).status_code == 200
    assert pins() == {b, d, e}
    assert cl.post(f"/api/items/{d}/sensitive", json={"on": True}).status_code == 200
    assert pins() == {b, e}
    # what changes behind the web's back, as the worker's filing does, can still wait: that keeps the Map quick to open
    with db.connect() as c:
        c.execute("UPDATE items SET meta = '{}' WHERE id = %s", (e,))
    assert pins() == {b, e}
    # what a page sends by itself, or a look that changes nothing, isn't someone changing a file
    assert cl.put("/api/prefs", json={"menu.groups": False}).status_code == 200 and cl.get("/api/albums").status_code == 200
    assert pins() == {b, e}
    # a change that was refused isn't one either
    assert cl.post("/api/fs/trash", json={}, headers={"origin": "https://elsewhere.example"}).status_code == 403
    assert pins() == {b, e}
    # the next thing anyone changes through the web has the Map look again
    assert cl.post("/api/fs/folder", json={"path": "S4b", "name": "New"}).status_code == 200
    assert pins() == {b}


# ---------------------------------------------------------------- a scan's name
def test_a_scan_with_a_long_name_in_another_script_is_saved(cl, nas, tmp_path, monkeypatch):
    monkeypatch.setenv("CACHE_DIR", str(tmp_path / "cache"))
    name = "領収書" * 40                                       # 120 letters, and 360 bytes: more than a file's name can have
    for ending in (".pdf", " (2).pdf"):                         # a second scan of that name gets its number, and still fits
        s = cl.post("/api/capture/save", json={"pages": [_page(cl)], "name": name, "folder": "S4b/Scans"})
        assert s.status_code == 200, s.text
        base = os.path.basename(s.json()["path"])
        assert base.endswith(ending) and base.startswith(name[:80]) and len((base + ".part").encode()) <= 255, base
        assert os.path.isfile(os.path.join(nas, s.json()["path"]))
    # half of a pair of surrogates can't be written at all: it's left out, and the scan is saved
    body = json.dumps({"pages": [_page(cl)], "name": "Beleg \ud83d Mai", "folder": "S4b/Scans"})
    assert "\\ud83d" in body
    s = cl.post("/api/capture/save", content=body.encode(), headers={"Content-Type": "application/json"})
    assert s.status_code == 200 and s.json()["path"] == "S4b/Scans/Beleg  Mai.pdf", s.text


def test_a_scans_name_is_never_cut_inside_a_letter_or_an_emoji():
    from onenas.capture import _name
    assert _name("Passport") == "Passport" and _name("  Lohn: März 2026. ") == "Lohn  März 2026"       # names that fit are as they were
    assert _name("a" * 300) == "a" * 120 and _name("ä" * 300) == "ä" * 120                               # 120 letters at most, as before
    cjk = "書" * 78                                             # 234 bytes
    assert len(_name("書" * 120).encode()) == 240 and _name("書" * 120) == "書" * 80
    # the cut falls between a letter and its accent: the letter goes too, not left bare
    assert _name(cjk + "abcde\u0301x") == cjk + "abcd"
    assert _name("a" * 119 + "e\u0301x") == "a" * 119                                                    # the same at 120 letters
    # an accent on a letter that fits whole stays
    assert _name(cjk + "abce\u0301x") == cjk + "abce\u0301"
    # inside an emoji made of several, wherever in it the 240th byte falls: the name ends before the emoji
    family = "\U0001f468\u200d\U0001f469\u200d\U0001f467"                                               # 18 bytes
    for lead in ("書" * 76 + "a" * k for k in range(13)):
        assert _name(lead + family + "x") == lead, len(lead.encode())
    assert _name("書" * 74 + family + "x") == "書" * 74 + family                                           # one that fits whole stays
    assert _name(cjk + "ab" + "\U0001f44d\U0001f3fdx") == cjk + "ab"                                     # a thumb and its skin tone
    assert _name(cjk + "\u2764\ufe0fxx") == cjk + "\u2764\ufe0f"                                          # a heart that fits whole
    assert _name(cjk + "a" + "\u2764\ufe0fx") == cjk + "a"                                               # and one that doesn't
    # a flag is two letters: never one of them alone
    assert _name(cjk + "ab" + "\U0001f1e9\U0001f1eax") == cjk + "ab"
    assert _name("書" * 77 + "a" + "\U0001f1e9\U0001f1ea" + "\U0001f1eb\U0001f1f7") == "書" * 77 + "a" + "\U0001f1e9\U0001f1ea"
    # nothing left to call it by: the usual name
    endless = "\U0001f468" + "\u200d\U0001f469" * 40                                                     # one emoji, 284 bytes long
    assert _name("\ud83d").startswith("Scan 20") and _name(endless).startswith("Scan 20") and _name(" . ").startswith("Scan 20")
