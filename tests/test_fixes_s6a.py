"""Faults found by reading and using OneNAS, in importing, first set-up and the other apps on the NAS
(importer.py, setup.py, apps.py): one test for each, which failed before its fix."""
import json
import os
import shutil
import threading
import time
import zipfile

import pytest

from conftest import TEST_PASSWORD, client, reset_db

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


def _jpeg(color=(200, 10, 10), **save):
    from io import BytesIO
    from PIL import Image
    b = BytesIO()
    Image.new("RGB", (8, 8), color).save(b, "JPEG", **save)
    return b.getvalue()


def _tree(top):
    return sorted(os.path.relpath(os.path.join(dp, n), NAS) for t in top for dp, _, names in os.walk(os.path.join(NAS, t)) for n in names)


def test_an_import_cut_short_by_a_restart_says_so_and_can_go_again(imp):
    """The import is a thread of the web app and writes "running" in the database. After a restart in the
    middle nothing ever changed that: the page said Importing for ever, Stop did nothing, the exports stayed hidden."""
    from onenas import db, importer
    c = imp
    with zipfile.ZipFile(os.path.join(NAS, "S6a", "takeout-20261201T000000Z-001.zip"), "w") as zf:
        zf.writestr("Takeout/Google Photos/Album A/IMG_0001.jpg", _jpeg())
        zf.writestr("Takeout/Google Photos/Album B/IMG_0001.jpg", _jpeg((10, 200, 10)))     # another photo of the same name
        zf.writestr("Takeout/Drive/Taxes/2025 return.pdf", b"%PDF-1.4 tax")
    st = _run(c, ["S6a/takeout-20261201T000000Z-001.zip"])
    assert st["state"] == "done" and st["imported"] == 3, st
    there = _tree(["Photos", "Imports"])
    assert len(there) == 3 and any(p.endswith("IMG_0001 (2).jpg") for p in there)
    # as a restart leaves it: "running" written down, and no import alive to change it
    stuck = {**st, "state": "running", "done": 2, "imported": 2, "message": "Importing S6a/takeout-20261201T000000Z-001.zip"}
    with db.connect() as conn:
        db.set_state(conn, "import_status", json.dumps(stuck))
    assert importer._lock.acquire(blocking=False)                  # while one really is running, that's the truth
    try:
        assert c.get("/api/import").json()["status"] == stuck
    finally:
        importer._lock.release()
    now = c.get("/api/import").json()["status"]
    assert now["state"] == "failed" and "restarted" in now["message"], now
    same = lambda d: {k: v for k, v in d.items() if k not in ("state", "message", "at")}
    assert same(now) == same(stuck)
    assert c.get("/api/import").json()["status"] == now            # written down, not only said
    # "Import again to go on: what's already here is skipped", also what the worker hasn't read yet
    # (nothing here has been scanned): the same file at the same place isn't brought a second time
    st = _run(c, ["S6a/takeout-20261201T000000Z-001.zip"])
    assert st["state"] == "done" and (st["imported"], st["duplicates"]) == (0, 3), st
    assert _tree(["Photos", "Imports"]) == there


# ---------------------------------------------------------------- Apps
@pytest.fixture()
def apps_dir(tmp_path, monkeypatch):
    reset_db()
    from onenas import apps
    monkeypatch.setattr(apps, "STATE_DIR", str(tmp_path))
    (tmp_path / "apps").mkdir()
    (tmp_path / "updater-alive").write_text(str(int(time.time())))
    cs = [{"name": name, "image": f"example/{name}:latest", "image_id": "sha256:aaa", "state": "running", "health": None,
           "started": "2026-12-20T10:00:00Z", "restarts": 0, "exit_code": 0, "project": "", "service": "", "ports": {}}
          for name in ("immich_server", "tailscale")]
    (tmp_path / "apps" / "containers.jsonl").write_text("\n".join(json.dumps(x) for x in cs))
    return client(addons=()), tmp_path


def test_a_second_request_waits_for_the_first_to_be_taken(apps_dir, monkeypatch):
    """The updater takes one request file in each turn of its loop. A restart, then another restart or a log
    asked for before that, replaced the first: it was never done, though the page had said Restarting."""
    from onenas import apps
    c, tmp = apps_dir
    req = tmp / "apps-request.json"
    asked = lambda: {k: v for k, v in json.loads(req.read_text()).items() if k != "at"}
    monkeypatch.setattr(apps, "WAIT", 0.3)
    assert c.post("/api/apps/tailscale/restart").status_code == 200
    # the updater hasn't taken it: the next one is told so, and the first is still there to be done
    r = c.post("/api/apps/immich_server/logs")
    assert r.status_code == 409 and "still busy" in r.json()["detail"], r.text
    assert c.post("/api/apps/immich_server/restart").status_code == 409
    assert asked() == {"action": "restart", "name": "tailscale"}
    said = [a["detail"] for a in c.get("/api/activity").json()["rows"] if a["detail"].startswith("Restarted the app")]
    assert said == ["Restarted the app tailscale"]                 # nothing is said of a restart that wasn't asked for
    # the updater takes the first while the second waits: both are done, one after the other
    monkeypatch.setattr(apps, "WAIT", 5.0)
    taken = []
    def take():
        taken.append(asked())
        req.unlink()
    t = threading.Timer(0.4, take)
    t.start()
    try:
        assert c.post("/api/apps/immich_server/logs").status_code == 200
    finally:
        t.join()
    assert taken == [{"action": "restart", "name": "tailscale"}] and asked() == {"action": "logs", "name": "immich_server"}
    # two asked for at the same moment, both waiting for that one to go: one is written, and the other
    # waits for it in turn (here nobody takes it, so it's told the updater is busy) rather than write over it
    monkeypatch.setattr(apps, "WAIT", 1.5)
    codes = {}
    def post(name, browser):
        codes[name] = browser.post(f"/api/apps/{name}/restart").status_code
    both = []
    for name in ("tailscale", "immich_server"):
        browser = _tc()                                            # a browser each, as two people would have
        assert browser.post("/api/login", json={"password": TEST_PASSWORD}).status_code == 200
        both.append(threading.Thread(target=post, args=(name, browser)))
    t = threading.Timer(0.5, req.unlink)
    for x in (t, *both):
        x.start()
    for x in (t, *both):
        x.join()
    assert sorted(codes.values()) == [200, 409], codes
    assert asked() == {"action": "restart", "name": next(n for n, code in codes.items() if code == 200)}
    # (what keeps them apart: while one request is being written, another waits its turn)
    req.unlink()
    monkeypatch.setattr(apps, "WAIT", 0.3)
    with apps._asking:
        assert c.post("/api/apps/tailscale/restart").status_code == 409
    assert not req.exists()
    assert c.post("/api/apps/tailscale/restart").status_code == 200


# ---------------------------------------------------------------- settings
@pytest.fixture()
def cl():
    reset_db()
    return client(addons=())


def test_a_refused_settings_page_saves_nothing(cl, monkeypatch):
    """A page's fields go in one request, in the page's order. One wrong field was answered with an error,
    but the fields above it were saved already and the ones below it weren't."""
    from onenas import config
    for attr in ("ABOUT", "TRASH_DAYS", "BACKUP_WARN_DAYS", "SMTP_PASSWORD"):       # as they were, for the tests after this one
        monkeypatch.setattr(config, attr, getattr(config, attr))
    before = cl.get("/api/settings").json()["values"]
    assert before["about"] != "changed" and before["trash_days"] != 7
    r = cl.put("/api/settings", json={"about": "changed", "notify_email": "not an address", "trash_days": 7})
    assert r.status_code == 400 and r.json()["detail"] == "bad value for notify_email"
    assert cl.get("/api/settings").json()["values"] == before
    r = cl.put("/api/settings", json={"about": "changed", "trash_days": 7, "nope": 1})
    assert r.status_code == 400 and r.json()["detail"] == "unknown setting nope"
    assert cl.get("/api/settings").json()["values"] == before
    assert not [a for a in cl.get("/api/activity").json()["rows"] if a["kind"] == "settings"]
    # a page that's right all through is saved whole and written down once; an empty password box keeps the password
    assert cl.put("/api/settings", json={"smtp_password": "hunter2"}).status_code == 200
    r = cl.put("/api/settings", json={"about": "changed", "smtp_password": "", "trash_days": 7, "backup_warn_days": 9})
    assert r.status_code == 200, r.text
    v = r.json()["values"]
    assert (v["about"], v["trash_days"], v["backup_warn_days"], v["smtp_password"]) == ("changed", 7, 9, {"set": True})
    assert config.SMTP_PASSWORD == "hunter2"
    said = [a["detail"] for a in cl.get("/api/activity").json()["rows"] if a["kind"] == "settings"]
    assert said == ["Changed about, backup_warn_days, smtp_password, trash_days", "Changed smtp_password"]
    assert cl.put("/api/settings", json={"smtp_password": "__clear__"}).json()["values"]["smtp_password"] == {"set": False}
