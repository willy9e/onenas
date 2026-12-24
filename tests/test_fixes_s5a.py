"""Fixes to the status page's numbers and to what a phone's key sends: what the lists on Home and
Analytics name to an account that isn't the owner."""
import os
import shutil

import pytest

from conftest import client, reset_db

NAS = "/tmp/nas2"
OTHER = "Another-Strong-Pass-88"


@pytest.fixture()
def cl(monkeypatch):
    from onenas import memo
    from onenas.routes import status
    reset_db()
    memo.forget()           # totals kept from another test's library (Analytics keeps its own for two minutes)
    monkeypatch.setattr(status, "_COUNTS", status._COUNTS)      # and Home's counts kept here are put back as they were
    for n in os.listdir(NAS) if os.path.isdir(NAS) else []:
        if n.startswith(("S5a", "Users")):
            shutil.rmtree(os.path.join(NAS, n), ignore_errors=True)
    os.makedirs(f"{NAS}/S5a", exist_ok=True)
    yield client(addons=())
    memo.forget()           # nor do this test's totals reach the next one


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


def test_largest_files_and_biggest_folders_leave_out_other_peoples_folders(cl, monkeypatch):
    monkeypatch.setenv("ONENAS_MEMO", "1")          # answers are kept, as on a NAS: one account's must not reach another
    ann, bob = _people(cl)
    huge = _file("Users/Bob/Tapes/huge.bin", b"x" * 5000)
    ours = _file("S5a/Shared/big.bin", b"x" * 3000)
    mine = _file("Users/Ann/Notes/mine.bin", b"x" * 2000)
    nude = _file("S5a/Shared/nude.mp4", b"x" * 4000, sensitive=True)
    index = lambda who: who.get("/api/analytics").json()["index"]
    largest = lambda who: [f["id"] for f in index(who)["largest"]]
    folders = lambda who: {f["path"] for f in index(who)["subfolders"]}
    assert largest(cl) == [huge, nude, ours, mine] and folders(cl) == {"Users/Bob", "S5a/Shared", "Users/Ann"}
    assert largest(ann) == [nude, ours, mine] and folders(ann) == {"S5a/Shared", "Users/Ann"}
    assert largest(bob) == [huge, nude, ours] and folders(bob) == {"Users/Bob", "S5a/Shared"}
    assert largest(cl) == [huge, nude, ours, mine] and folders(cl) == {"Users/Bob", "S5a/Shared", "Users/Ann"}    # the owner's list is still whole
    assert index(ann)["totals"]["files"] == 4                   # the numbers are the whole NAS's, as before
    bid = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Bob")
    assert cl.put(f"/api/accounts/{bid}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    assert largest(bob) == [huge, ours] and largest(ann) == [nude, ours, mine]
