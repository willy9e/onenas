"""Fixes to scans, the Map, sensitive pictures and albums: each test here failed before its fix."""
import io
import json
import os
import shutil

import pytest

from conftest import TEST_PASSWORD, client, reset_db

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
