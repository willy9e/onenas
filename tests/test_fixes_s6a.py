"""Faults found by reading and using OneNAS, in importing, first set-up and the other apps on the NAS
(importer.py, setup.py, apps.py): one test for each, which failed before its fix."""
import os
import shutil
import time
import zipfile

import pytest

from conftest import client, reset_db

GOOD = "Correct-Horse-42-Battery"
NAS = "/tmp/nas2"


@pytest.fixture()
def fresh():
    reset_db()
    from onenas import auth, config, db
    db.init()
    auth.reset_limits()
    config.AUTH.update({"hash": None, "totp": None, "recovery": []})
    config.SETUP_DONE = False
    config.invalidate()
    with db.connect() as c:
        config.refresh(c, max_age=0)
    yield
    auth.reset_limits()
    config.AUTH.update({"totp": None, "recovery": []})


def _tc(**kw):
    from fastapi.testclient import TestClient
    from onenas import api
    return TestClient(api.app, **kw)


# ---------------------------------------------------------------- signed-in browsers
def test_sign_out_everywhere_else(fresh):
    """It was taken for "sign out the browser called others", and refused as a bad session."""
    from onenas import auth
    cl = _tc()
    cl.post("/api/setup/password", json={"password": GOOD})
    others = []
    for _ in range(2):
        auth.reset_limits()
        o = _tc()
        assert o.post("/api/login", json={"password": GOOD}).status_code == 200
        others.append(o)
    r = cl.post("/api/security/sessions/others/end")
    assert r.status_code == 200, r.text
    assert r.json() == {"ended": 2}
    assert [o.get("/api/stats").status_code for o in others] == [401, 401]
    assert cl.get("/api/stats").status_code == 200                 # this browser stays signed in
    assert any(a["kind"] == "security" and a["detail"] == "Signed out 2 other browsers" for a in cl.get("/api/activity").json()["rows"])
    assert cl.post("/api/security/sessions/others/end").json() == {"ended": 0}
    # one browser by its id still goes the same way
    auth.reset_limits()
    phone = _tc()
    assert phone.post("/api/login", json={"password": GOOD}).status_code == 200
    sid = next(s["id"] for s in cl.get("/api/security").json()["sessions"] if not s["current"])
    assert cl.post(f"/api/security/sessions/{sid}/end").json() == {"ended": 1}
    assert phone.get("/api/stats").status_code == 401
    assert cl.post("/api/security/sessions/nope/end").status_code == 400


# ---------------------------------------------------------------- import
@pytest.fixture()
def imp():
    reset_db()
    for n in os.listdir(NAS) if os.path.isdir(NAS) else []:
        if n.startswith(("S6a", "Photos", "Imports")):
            shutil.rmtree(os.path.join(NAS, n), ignore_errors=True)
    os.makedirs(os.path.join(NAS, "S6a"), exist_ok=True)
    return client(addons=())


def _run(c, paths):
    r = c.post("/api/import", json={"paths": paths})
    assert r.status_code == 200, r.text
    for _ in range(300):
        st = c.get("/api/import").json()["status"]
        if st and st["state"] != "running":
            return st
        time.sleep(0.1)
    raise AssertionError("import didn't finish")


def test_import_never_writes_outside_its_folders(imp):
    """An export's own file names decide where each file goes, and "../" in one led anywhere OneNAS can write."""
    c = imp
    outside = os.path.join(os.path.dirname(NAS), "S6a-outside")        # beside the NAS's folder, not in it
    shutil.rmtree(outside, ignore_errors=True)
    with zipfile.ZipFile(os.path.join(NAS, "S6a", "takeout-evil.zip"), "w") as zf:
        zf.writestr("Takeout/Drive/ok.txt", b"a real file")
        zf.writestr("Takeout/Drive/../../../S6a-outside/evil.txt", b"out of the NAS")
        zf.writestr("Takeout/Drive/../../S6a/planted.txt", b"in the NAS, out of the import's folders")
        zf.writestr("Takeout\\Drive\\..\\..\\..\\S6a-outside\\evil2.txt", b"out of the NAS, as Windows writes it")
        zf.writestr("Takeout/Google Photos/../../../S6a-outside/photo.jpg", b"not really a photo")
    try:
        st = _run(c, ["S6a/takeout-evil.zip"])
        assert st["state"] == "done", st
        assert os.path.isfile(os.path.join(NAS, "Imports/Google Drive/ok.txt"))
        assert not os.path.exists(outside)
        assert not os.path.exists(os.path.join(NAS, "S6a/planted.txt"))
        assert st["imported"] == 1 and st["done"] == st["total"] == 5
        assert len(st["errors"]) == 4 and all(e.endswith("leads out of the folders an import fills") for e in st["errors"]), st["errors"]
        found = [os.path.join(dp, n) for dp, _, names in os.walk(NAS) for n in names if n in ("evil.txt", "evil2.txt", "planted.txt", "photo.jpg")]
        assert found == []
    finally:
        shutil.rmtree(outside, ignore_errors=True)
    # and the place a file would go is checked as well, whatever its name was
    from onenas import importer
    assert importer._stays("Takeout/Drive/a.txt", "Imports/Google Drive/a.txt")
    assert importer._stays("Takeout/Google Photos/a.jpg", "Photos/Imported/Google/2019/07/a.jpg")
    assert not importer._stays("Takeout/Drive/a.txt", "Users/Mom/a.txt")
    assert not importer._stays("Takeout/Drive/a.txt", "Imports/Google Drive/../../a.txt")
    assert not importer._stays("Takeout/Drive/a.txt", "")


def test_import_takes_every_export_ticked(imp):
    """A big Takeout comes in dozens of parts, the page ticks them all, and only the first 50 were imported:
    nothing said so, and "delete the exports when you're happy" was the next thing it read."""
    c = imp
    paths = []
    for n in range(1, 52):
        paths.append(f"S6a/takeout-20261201T000000Z-{n:03d}.zip")
        with zipfile.ZipFile(os.path.join(NAS, paths[-1]), "w") as zf:
            zf.writestr(f"Takeout/Drive/f{n:02d}.txt", f"what part {n} holds".encode())      # each its own: the same twice is a duplicate
    st = _run(c, paths + paths[:3])                                    # one named twice is imported once
    assert st["state"] == "done", st
    assert st["sources"] == paths
    assert st["imported"] == 51 and os.path.isfile(os.path.join(NAS, "Imports/Google Drive/f51.txt"))
    started = lambda: next(a["detail"] for a in c.get("/api/activity").json()["rows"] if a["detail"].startswith("Started importing"))
    assert started() == "Started importing S6a/takeout-20261201T000000Z-001.zip and 50 more"
    _run(c, paths[:2])                                                 # a few are still named in full
    assert started() == f"Started importing {paths[0]}, {paths[1]}"
    # what isn't a list of exports is told so, not answered with a crash
    for bad in (5, {"a": 1}, "S6a/takeout-20261201T000000Z-001.zip", None):
        r = c.post("/api/import", json={"paths": bad})
        assert r.status_code == 400 and r.json()["detail"] == "Choose an export", r.text
