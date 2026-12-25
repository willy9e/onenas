"""Accounts kept apart: places where one page knew the rule and the one beside it didn't. Each test here failed before its fix."""
import io
import os
import shutil

import pytest

from conftest import client, reset_db

OTHER = "Another-Strong-Pass-88"


def _root():
    from onenas import config
    return config.DATA_ROOT


def _sweep():
    for n in os.listdir(_root()) if os.path.isdir(_root()) else []:
        if n.startswith(("Apart", "Users", "_to_delete")):
            shutil.rmtree(os.path.join(_root(), n), ignore_errors=True)


@pytest.fixture()
def cl():
    reset_db()
    _sweep()
    yield client(addons=("household",))
    _sweep()                # nothing of these tests is left for another file's scan to find


def _file(rel, body=b"x", **cols):
    from onenas import db
    full = os.path.join(_root(), rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(body)
    keys = ["path", "name", "ext", "status", "size", *cols]
    vals = [rel, os.path.basename(rel), os.path.splitext(rel)[1].lower(), "done", len(body), *cols.values()]
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(keys)}) VALUES ({', '.join(['%s'] * len(keys))}) RETURNING id", vals).fetchone()["id"]


def _photo(rel, color="red", **cols):
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (64, 48), color).save(b, "JPEG")
    return _file(rel, b.getvalue(), **cols)


def _account(cl, name, role="editor", **more):
    r = cl.post("/api/accounts", json={"name": name, "password": OTHER, "role": role, **more})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _signin(name):
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


# ---------------------------------------------------------------- albums
def test_an_albums_card_is_of_the_files_its_page_shows(cl):
    """A file leaves an album when whoever put it in may no longer see it, and one that was only shared with them isn't
    passed on. The album's page did so; its card went on counting the file and kept it on the front, a broken picture."""
    _account(cl, "Ann")
    bob, vic = _account(cl, "Bob"), _account(cl, "Vic", "viewer")
    beach, boat = _photo("Apart/beach.jpg"), _photo("Users/Ann/Trip/boat.jpg", "blue")
    ann, bobs, vics = _signin("Ann"), _signin("Bob"), _signin("Vic")
    assert ann.post("/api/shared/folders", json={"path": "Users/Ann/Trip", "users": [bob]}).status_code == 200
    aid = bobs.post("/api/albums", json={"name": "Summer", "items": [beach]}).json()["id"]
    assert bobs.put(f"/api/albums/{aid}", json={"add": [boat], "others_add": True}).json()["added"] == 1       # the newest in it
    assert bobs.put(f"/api/albums/{aid}/share", json={"users": [vic]}).json()["users"] == [vic]

    def card(who, album):
        a = next(a for a in who.get("/api/albums").json() if a["id"] == album)
        page = who.get(f"/api/albums/{album}").json()
        assert a["smart"] or a["files"] == page["total"] == len(page["items"])
        assert page["album"]["cover"] in (None, a["cover"])
        if a["cover"]:
            assert who.get(f"/api/albums/{album}/thumb/{a['cover']}").status_code == 200
        return a["files"], a["cover"], page["album"]["cover"]
    assert card(bobs, aid) == (2, boat, None) and card(vics, aid) == (1, beach, None)
    assert [(a["files"], a["cover"]) for a in vics.get("/api/shared").json()["albums"]] == [(1, beach)]
    # chosen for the front, it's there for those who see it
    assert vics.put(f"/api/albums/{aid}", json={"cover": boat}).status_code == 400
    assert bobs.put(f"/api/albums/{aid}", json={"cover": boat}).status_code == 200
    assert card(bobs, aid) == (2, boat, boat) and card(vics, aid) == (1, beach, None)
    # Ann takes her folder back
    for s in ann.get("/api/shared").json()["mine"]:
        assert ann.delete(f"/api/shared/folders/{s['id']}").status_code == 200
    assert card(bobs, aid) == card(vics, aid) == (1, beach, None)
    # a smart album finds what whoever looks may see, and has only such a file on its front
    smart = ann.post("/api/albums", json={"name": "Blue", "smart": {"kind": "image"}}).json()["id"]
    assert ann.put(f"/api/albums/{smart}", json={"cover": boat}).status_code == 200
    assert ann.put(f"/api/albums/{smart}/share", json={"users": [bob]}).status_code == 200
    assert card(ann, smart) == (0, boat, boat) and card(bobs, smart) == (0, None, None)
