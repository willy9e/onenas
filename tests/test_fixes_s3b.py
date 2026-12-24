"""Fixes to Review and to a file's own page: what an account may see and change by a number."""
import os
import shutil

import pytest

from conftest import client, reset_db

OTHER = "Another-Strong-Pass-88"


def _sweep():
    """What these tests put under the data folder (and the home folders and Trash other tests left there)."""
    from onenas import config
    for n in os.listdir(config.DATA_ROOT) if os.path.isdir(config.DATA_ROOT) else []:
        if n.startswith(("S3b", "Users", "_to_delete")):
            shutil.rmtree(os.path.join(config.DATA_ROOT, n), ignore_errors=True)


@pytest.fixture()
def cl():
    reset_db()
    _sweep()
    yield client(addons=())
    _sweep()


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


def _there(rel):
    from onenas import config
    return os.path.exists(os.path.join(config.DATA_ROOT, rel))


def _account(cl, name, role="editor", **more):
    assert cl.post("/api/accounts", json={"name": name, "password": OTHER, "role": role, **more}).status_code == 200
    return next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == name)


def _signin(name):
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


def _rows(sql, *args):
    from onenas import db
    with db.connect() as c:
        return [dict(r) for r in c.execute(sql, args)]


# ---------------------------------------------------------------- a file's details, changed by its number
def _details(item_id):
    return _rows("SELECT title, category, tags, summary, locked, updated_at FROM items WHERE id = %s", item_id)[0]


def test_an_editor_cant_change_the_details_of_a_file_in_someone_elses_home(cl):
    _account(cl, "Mom"); _account(cl, "Dad")
    his = _file("Users/Dad/tax.pdf", category="Insurance", tags=["2026"])
    hers = _file("Users/Mom/list.txt")
    everyones = _file("S3b/plan.txt", tags=["old"])
    mom = _signin("Mom")
    was = _details(his)
    assert mom.patch(f"/api/items/{his}", json={"title": "mine now", "tags": ["x"], "category": "Work"}).status_code == 404
    assert _details(his) == was                                      # it said "not found", and had saved all of it
    # many at once: hers and everybody's are changed, his isn't, and the number says so
    r = mom.post("/api/items/bulk", json={"ids": [his, hers, everyones, 987654321], "add_tags": ["y"], "remove_tags": ["old"]})
    assert r.status_code == 200 and r.json() == {"updated": 2}, r.text
    assert _details(his) == was
    assert _details(hers)["tags"] == ["y"] and _details(everyones)["tags"] == ["y"]
    r = mom.post("/api/items/bulk", json={"ids": [his], "category": "Work"})
    assert r.status_code == 200 and r.json() == {"updated": 0}
    assert _details(his) == was
    # what she may see she changes as before, and the owner changes every file
    assert mom.patch(f"/api/items/{hers}", json={"title": "Shopping"}).json()["title"] == "Shopping"
    assert cl.patch(f"/api/items/{his}", json={"title": "Tax return"}).json()["title"] == "Tax return"
    assert cl.post("/api/items/bulk", json={"ids": [his, hers], "add_tags": ["z"], "category": "Insurance"}).json() == {"updated": 2}
    assert _details(his)["tags"] == ["2026", "z"] and _details(hers)["category"] == "Insurance"
    assert cl.patch("/api/items/987654321", json={"title": "x"}).status_code == 404


def test_an_account_that_hides_sensitive_pictures_cant_change_one_by_its_number(cl):
    kid_id = _account(cl, "Kid")
    assert cl.put(f"/api/accounts/{kid_id}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    night, day = _file("S3b/Shots/night.jpg", sensitive=True, tags=["trip"]), _file("S3b/Shots/day.jpg")
    kid = _signin("Kid")
    was = _details(night)
    assert kid.patch(f"/api/items/{night}", json={"title": "Party"}).status_code == 404
    assert _details(night) == was
    assert kid.post("/api/items/bulk", json={"ids": [night, day], "add_tags": ["y"], "category": "Personal"}).json() == {"updated": 1}
    assert _details(night) == was and _details(day)["tags"] == ["y"]
    assert cl.patch(f"/api/items/{night}", json={"title": "Party"}).json()["title"] == "Party"


def test_a_category_that_isnt_one_stops_a_bulk_change_before_it_begins(cl):
    """The tags were saved already when the category was refused."""
    i = _file("S3b/a.txt", tags=["old"])
    was = _details(i)
    r = cl.post("/api/items/bulk", json={"ids": [i], "add_tags": ["new"], "category": "Nonsense"})
    assert r.status_code == 400 and r.json()["detail"] == "unknown category"
    assert _details(i) == was


def test_who_is_in_a_private_photo_cant_be_changed_by_the_faces_number(cl):
    from onenas import db
    kid_id = _account(cl, "Kid"); _account(cl, "Dad")
    assert cl.put(f"/api/accounts/{kid_id}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    faces = []
    with db.connect() as c:
        for i in (_file("Users/Dad/birthday.jpg"), _file("S3b/Shots/night.jpg", sensitive=True), _file("S3b/Shots/day.jpg")):
            faces.append(c.execute("INSERT INTO faces (item_id, box, score, embedding) VALUES (%s, %s, 0.9, %s::vector) RETURNING id",
                                   (i, [0.2, 0.2, 0.3, 0.3], str([0.1] * 128))).fetchone()["id"])
    kid = _signin("Kid")
    of = lambda f: _rows("SELECT p.name, f.rejected FROM faces f LEFT JOIN people p ON p.id = f.person_id WHERE f.id = %s", f)[0]
    for f in faces[:2]:
        assert kid.post(f"/api/faces/{f}", json={"name": "Nobody"}).status_code == 404
        assert kid.post(f"/api/faces/{f}", json={"rejected": True}).status_code == 404
        assert of(f) == {"name": None, "rejected": False}
    assert kid.post(f"/api/faces/{faces[2]}", json={"name": "Anna"}).status_code == 200
    assert cl.post(f"/api/faces/{faces[0]}", json={"name": "Anna"}).status_code == 200
    assert of(faces[0]) == of(faces[2]) == {"name": "Anna", "rejected": False}
