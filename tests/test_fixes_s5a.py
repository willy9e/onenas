"""Fixes to the status page's numbers and to what a phone's key sends: what the lists on Home and
Analytics name to an account that isn't the owner."""
import os
import shutil

import pytest

from conftest import client, reset_db

NAS = "/tmp/nas2"
OTHER = "Another-Strong-Pass-88"


@pytest.fixture()
def cl():
    reset_db()
    for n in os.listdir(NAS) if os.path.isdir(NAS) else []:
        if n.startswith(("S5a", "Users")):
            shutil.rmtree(os.path.join(NAS, n), ignore_errors=True)
    os.makedirs(f"{NAS}/S5a", exist_ok=True)
    return client(addons=())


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


def _signin(name):
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


def _people(cl):
    """Ann, who may file things, and Bob, who may only look: each with a home folder of their own."""
    assert cl.post("/api/accounts", json={"name": "Ann", "password": OTHER, "role": "editor"}).status_code == 200
    assert cl.post("/api/accounts", json={"name": "Bob", "password": OTHER, "role": "viewer"}).status_code == 200
    return _signin("Ann"), _signin("Bob")


# ---------------------------------------------------------------- what Home and Analytics name
def test_files_that_couldnt_be_read_are_named_only_to_who_may_see_them(cl):
    from onenas import db
    ann, bob = _people(cl)
    ids = [_file("Users/Bob/broken.pdf"), _file("S5a/Shared/broken.pdf"), _file("S5a/Shared/nude.jpg", sensitive=True)]
    with db.connect() as c:
        c.execute("UPDATE items SET status = 'error', error = 'could not be read' WHERE id = ANY(%s)", (ids,))
    named = lambda who: sorted(e["path"] for e in who.get("/api/stats").json()["errors"])
    assert named(ann) == ["S5a/Shared/broken.pdf", "S5a/Shared/nude.jpg"]          # not the one in Bob's own folder
    assert named(bob) == ["S5a/Shared/broken.pdf", "S5a/Shared/nude.jpg", "Users/Bob/broken.pdf"]
    assert named(cl) == ["S5a/Shared/broken.pdf", "S5a/Shared/nude.jpg", "Users/Bob/broken.pdf"]     # the owner sees everything
    # an account the owner keeps sensitive photos from isn't told their names here either
    bid = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Bob")
    assert cl.put(f"/api/accounts/{bid}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    assert named(bob) == ["S5a/Shared/broken.pdf", "Users/Bob/broken.pdf"]
    assert bob.get("/api/stats").json()["errors"][0].keys() == {"path", "error"}
