"""Fixes to search, albums, copies and people: what is counted and what is found. Each test here failed before its fix."""
import json
import os
import shutil

import pytest

from conftest import TEST_PASSWORD, client, reset_db

OTHER = "Another-Strong-Pass-88"


def _sweep():
    """What these tests put under the data folder (and the home folders other tests left there)."""
    from onenas import config
    for n in os.listdir(config.DATA_ROOT) if os.path.isdir(config.DATA_ROOT) else []:
        if n.startswith(("X5", "Users", "_to_delete")):
            shutil.rmtree(os.path.join(config.DATA_ROOT, n), ignore_errors=True)


@pytest.fixture()
def cl():
    reset_db()
    _sweep()
    yield client(addons=())
    _sweep()


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _file(rel, body=b"x", **cols):
    from onenas import db
    os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
    open(_full(rel), "wb").write(body)
    keys = ["path", "name", "ext", "status", "size", *cols]
    vals = [rel, os.path.basename(rel), os.path.splitext(rel)[1].lower(), "done", len(body), *cols.values()]
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(keys)}) VALUES ({', '.join(['%s'] * len(keys))}) "
                         "ON CONFLICT (path) DO UPDATE SET status='done' RETURNING id", vals).fetchone()["id"]


def _folder(rel):
    os.makedirs(_full(rel), exist_ok=True)


def _signin(name):
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


# ---------------------------------------------------------------- Browse: what's inside a locked folder
def test_browse_names_nothing_inside_a_locked_folder_until_its_opened(cl):
    """The owner's browser was told the folders inside a locked folder by an address typed by hand, without
    the password that opening it takes."""
    _folder("X5/Vault/Taxes 2025/Receipts")
    _folder("X5/Vault/Medical")
    _file("X5/Open/a.txt")
    os.symlink(_full("X5/Vault"), _full("X5/Open/way in"))               # a link on the NAS that leads into it
    assert cl.post("/api/locked", json={"path": "X5/Vault"}).status_code == 200
    shut = lambda p: cl.get("/api/browse", params={"path": p}).json()
    for inside in ("X5/Vault", "X5/Vault/Taxes 2025", "X5/Open/way in", "X5/Open/way in/Taxes 2025"):
        assert shut(inside) == {"path": inside, "folders": [], "files": []}, inside          # empty, not gone: the iPhone app then looks whether it's locked
    assert [(f["name"], f["locked"]) for f in shut("X5")["folders"]] == [("Open", False), ("Vault", True)]      # from above it's there, with its lock
    assert [f["name"] for f in shut("X5/Open")["files"]] == ["a.txt"]

    # with the password it's open in this browser for ten minutes, and the names are there as they were
    assert cl.post("/api/locked/open", json={"password": TEST_PASSWORD}).status_code == 200
    assert [(f["name"], f["locked"]) for f in shut("X5/Vault")["folders"]] == [("Medical", True), ("Taxes 2025", True)]
    assert [f["name"] for f in shut("X5/Vault/Taxes 2025")["folders"]] == ["Receipts"]
    # in another browser of the owner's it's still shut, and here again once it's closed
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    other = TestClient(api.app)
    assert other.post("/api/login", json={"password": TEST_PASSWORD}).status_code == 200
    assert other.get("/api/browse", params={"path": "X5/Vault"}).json() == {"path": "X5/Vault", "folders": [], "files": []}
    assert cl.post("/api/locked/close").status_code == 200
    assert shut("X5/Vault") == {"path": "X5/Vault", "folders": [], "files": []}
