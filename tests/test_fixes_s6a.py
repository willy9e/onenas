"""Faults found by reading and using OneNAS, in importing, first set-up and the other apps on the NAS
(importer.py, setup.py, apps.py, and a name accounts.py let through): tests that failed before each fix."""
import json
import os
import shutil
import threading
import time
import zipfile
from datetime import datetime

import pytest

from conftest import TEST_PASSWORD, client, reset_db

GOOD = "Correct-Horse-42-Battery"
OTHER = "Another-Good-Pass-77"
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


def _signin(name, pw=OTHER):
    from onenas import auth
    auth.reset_limits()
    cl = _tc()
    r = cl.post("/api/login", json={"name": name, "password": pw})
    assert r.status_code == 200, r.text
    return cl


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


def test_signing_the_others_out_counts_the_ones_on_the_list(fresh):
    """A sign-in that has run out stays in the database until somebody signs in again. It isn't on the list
    of signed-in browsers, but it was counted: "Signed out 3" with one other browser there."""
    from onenas import auth, db
    cl = _tc()
    cl.post("/api/setup/password", json={"password": GOOD})
    auth.reset_limits()
    other = _tc()
    assert other.post("/api/login", json={"password": GOOD}).status_code == 200
    with db.connect() as c:
        for n in range(2):
            c.execute("INSERT INTO sessions (token_hash, expires_at) VALUES (%s, now() - interval '1 day')", (str(n) * 64,))
    assert [s["current"] for s in cl.get("/api/security").json()["sessions"]].count(False) == 1
    assert cl.post("/api/security/sessions/others/end").json() == {"ended": 1}
    assert other.get("/api/stats").status_code == 401 and cl.get("/api/stats").status_code == 200
    assert any(a["kind"] == "security" and a["detail"] == "Signed out 1 other browser" for a in cl.get("/api/activity").json()["rows"])
    with db.connect() as c:
        assert c.execute("SELECT count(*) AS n FROM sessions").fetchone()["n"] == 1        # the ones that had run out went with it


def test_the_list_of_signed_in_browsers_says_whose_each_is(fresh):
    """The owner's list holds every account's browsers and phones, and nothing said whose each one is:
    a family member's phone couldn't be told from a stranger's."""
    owner = _tc()
    owner.post("/api/setup/password", json={"password": GOOD})
    assert owner.post("/api/accounts", json={"name": "Mom", "password": OTHER}).status_code == 200
    mom = _signin("Mom")
    rows = owner.get("/api/security").json()["sessions"]
    assert sorted((s["who"], s["current"]) for s in rows) == [("", True), ("Mom", False)]      # "" is the owner, as in the activity log
    assert all(set(s) == {"id", "created", "last_seen", "ip", "agent", "current", "who"} for s in rows)    # what the apps read is all still there
    # hers can be signed out by itself, and the owner's own stays
    assert owner.post(f"/api/security/sessions/{next(s['id'] for s in rows if s['who'] == 'Mom')}/end").json() == {"ended": 1}
    assert mom.get("/api/me").status_code == 401
    assert [(s["who"], s["current"]) for s in owner.get("/api/security").json()["sessions"]] == [("", True)]


# ---------------------------------------------------------------- accounts
def test_an_account_cant_be_named_owner(fresh):
    """Signing in with the name "owner" always means the NAS's owner. An account called Owner could be
    made, and then never sign in: each try was counted as a wrong password for the owner."""
    owner = _tc()
    owner.post("/api/setup/password", json={"password": GOOD})
    for name in ("Owner", "OWNER", " owner "):
        r = owner.post("/api/accounts", json={"name": name, "password": OTHER})
        assert r.status_code == 400, (name, r.text)
        assert r.json()["detail"] == "Owner means the NAS's owner when signing in, so an account can't have that name. Pick another."
    assert owner.get("/api/accounts").json() == []
    sam = owner.post("/api/accounts", json={"name": "Sam", "password": OTHER}).json()
    assert owner.put(f"/api/accounts/{sam['id']}", json={"name": "owner", "role": "editor"}).status_code == 400
    assert [(a["name"], a["role"]) for a in owner.get("/api/accounts").json()] == [("Sam", "viewer")]
    # only that one word: a name with it in can be had, and can sign in
    assert owner.post("/api/accounts", json={"name": "Owner2", "password": OTHER}).status_code == 200
    assert _signin("Owner2").get("/api/me").json()["name"] == "Owner2"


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


def _jpeg(color=(200, 10, 10), **save):
    from io import BytesIO
    from PIL import Image
    b = BytesIO()
    Image.new("RGB", (8, 8), color).save(b, "JPEG", **save)
    return b.getvalue()


def _tree(top):
    return sorted(os.path.relpath(os.path.join(dp, n), NAS) for t in top for dp, _, names in os.walk(os.path.join(NAS, t)) for n in names)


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
        assert not os.path.exists(outside)
        assert _tree(["Photos", "Imports", "S6a"]) == ["Imports/Google Drive/ok.txt", "S6a/takeout-evil.zip"]
        assert st["imported"] == 1 and st["done"] == st["total"] == 5
        assert len(st["errors"]) == 4 and all(e.endswith("leads out of the folders an import fills") for e in st["errors"]), st["errors"]
    finally:
        shutil.rmtree(outside, ignore_errors=True)
    # and the place a file would go is checked as well, whatever its name was
    from onenas import importer
    assert importer._stays("Takeout/Drive/a.txt", "Imports/Google Drive/a.txt")
    assert importer._stays("Takeout/Google Photos/a.jpg", "Photos/Imported/Google/2019/07/a.jpg")
    assert not importer._stays("Takeout/Drive/a.txt", "Users/Mom/a.txt")
    assert not importer._stays("Takeout/Drive/a.txt", "Imports/Google Drive/../../a.txt")
    assert not importer._stays("Takeout/Drive/a.txt", "")


def test_a_file_with_a_very_long_name_is_imported(imp):
    """A disk takes names of up to 255 letters. A file was unpacked under its own name with 15 more before
    it, so one of 241 or more couldn't be imported at all: "File name too long"."""
    names = [f"{n}{'x' * (n - 7)}.txt" for n in (240, 241, 242, 255)]
    assert [len(n) for n in names] == [240, 241, 242, 255]
    st = _run(imp, [_pack("takeout-20261201T000000Z-001.zip", {f"Takeout/Drive/{n}": n.encode() for n in names})])
    assert st["state"] == "done" and not st["errors"], st["errors"]
    assert _tree(["Photos", "Imports"]) == sorted(f"Imports/Google Drive/{n}" for n in names)      # and nothing half-unpacked beside them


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


def test_an_import_that_ends_while_its_state_is_read_stays_done(imp, monkeypatch):
    """The state was read first and looked at after. An import that ended between the two had written
    "done", and "Stopped when OneNAS restarted" was written over it for good."""
    from onenas import importer
    c = imp
    with zipfile.ZipFile(os.path.join(NAS, "S6a", "takeout-20261201T000000Z-001.zip"), "w") as zf:
        zf.writestr("Takeout/Drive/a.txt", b"a")
    st = _run(c, ["S6a/takeout-20261201T000000Z-001.zip"])
    assert st["state"] == "done", st
    real, looks = importer.status, []

    def status(conn):
        looks.append(1)
        now = real(conn)
        return {**now, "state": "running", "message": "Importing"} if len(looks) == 1 else now      # the first look: a moment before it ended
    monkeypatch.setattr(importer, "status", status)
    assert c.get("/api/import").json()["status"] == st
    monkeypatch.setattr(importer, "status", real)
    assert c.get("/api/import").json()["status"] == st
    # one that starts just as the state is being looked at isn't told that another is running...
    assert importer._lock.acquire(blocking=False)
    threading.Timer(0.2, importer._lock.release).start()
    assert _run(c, ["S6a/takeout-20261201T000000Z-001.zip"])["state"] == "done"
    # ...and while another really is, it still is told so
    with importer._lock:
        r = c.post("/api/import", json={"paths": ["S6a/takeout-20261201T000000Z-001.zip"]})
        assert r.status_code == 409 and r.json()["detail"] == "An import is already running", r.text


def test_an_import_is_on_the_page_once_its_started_and_can_be_stopped_at_once(imp, monkeypatch):
    """The page asks how it's going as soon as the start is answered. "Running" was written by the job
    itself, some time after that; until then the page was told how the last import had ended, showed that
    and didn't look again. And a Stop pressed before the job had got going was forgotten."""
    from onenas import importer
    c, real, go = imp, importer.run, threading.Event()
    assert _run(c, [_pack("takeout-1.zip", {"Takeout/Drive/1.txt": b"1"})])["state"] == "done"

    def when_told(conn, sources):
        assert go.wait(20)
        return real(conn, sources)
    monkeypatch.setattr(importer, "run", when_told)
    second = _pack("takeout-2.zip", {"Takeout/Drive/2.txt": b"2"})
    try:
        assert c.post("/api/import", json={"paths": [second]}).status_code == 200
        st = c.get("/api/import").json()["status"]
        assert (st["state"], st["sources"], st["imported"]) == ("running", [second], 0), st
        assert c.post("/api/import/cancel").status_code == 200
    finally:
        go.set()
    for _ in range(300):
        st = c.get("/api/import").json()["status"]
        if st["state"] != "running":
            break
        time.sleep(0.1)
    assert st["state"] == "cancelled" and _tree(["Imports"]) == ["Imports/Google Drive/1.txt"], st
    monkeypatch.setattr(importer, "run", real)
    assert _run(c, [second])["state"] == "done" and _tree(["Imports"]) == ["Imports/Google Drive/1.txt", "Imports/Google Drive/2.txt"]      # that Stop was for the last one


def _exif(when):
    from PIL import Image
    ex = Image.Exif()
    ex[306] = when
    return ex


def test_photos_go_in_the_month_they_were_taken(imp):
    """A photo's year and month folder was chosen from the records in its own archive, or else from the
    archive's date. A big Takeout comes in parts and a photo's record is often in another one; and
    the date inside the photo was read only after the folder had been chosen."""
    c = imp
    taken = datetime(2019, 7, 4, 15, 30).timestamp()
    record = lambda name, at=taken: json.dumps({"title": name, "photoTakenTime": {"timestamp": str(int(at))}})
    long = "A photo with a name so long that Google cuts its record short 0001.jpg"
    photos = "Takeout/Google Photos/Photos from 2019"
    # one export in two parts: photos in the first, the records of their dates in the second
    with zipfile.ZipFile(os.path.join(NAS, "S6a", "takeout-20261201T000000Z-001.zip"), "w") as zf:
        zf.writestr(f"{photos}/IMG_0001.jpg", _jpeg())
        zf.writestr(f"{photos}/{long}", _jpeg((1, 2, 3)))
        zf.writestr(f"{photos}/IMG_0002.jpg", _jpeg((10, 200, 10), exif=_exif("2018:05:06 07:08:09")))     # no record: the date is in the photo
        zf.writestr(f"{photos}/IMG_0003.jpg", _jpeg((10, 10, 200)))                                       # no record, and no date in it
        zf.writestr(f"{photos}/IMG_0005.jpg", _jpeg((50, 50, 50)))                                        # its record is beside it
        zf.writestr(f"{photos}/IMG_0005.jpg.supplemental-metadata.json", record("IMG_0005.jpg"))
    with zipfile.ZipFile(os.path.join(NAS, "S6a", "takeout-20261201T000000Z-002.zip"), "w") as zf:
        zf.writestr(f"{photos}/IMG_0001.jpg.supplemental-metadata.json", record("IMG_0001.jpg"))
        zf.writestr(f"{photos}/{long[:46]}.json", record(long))
        zf.writestr(f"{photos}/IMG_0005.jpg.supplemental-metadata.json", record("IMG_0005.jpg", datetime(2001, 1, 1).timestamp()))   # the one beside it counts
        zf.writestr("Takeout/Drive/notes.txt", b"notes")
    # another export picked along with it, with a photo of the same name: the first one's records aren't about it
    with zipfile.ZipFile(os.path.join(NAS, "S6a", "takeout-20261215T000000Z-001.zip"), "w") as zf:
        zf.writestr(f"{photos}/IMG_0001.jpg", _jpeg((7, 7, 7)))
    st = _run(c, ["S6a/takeout-20261201T000000Z-001.zip", "S6a/takeout-20261201T000000Z-002.zip", "S6a/takeout-20261215T000000Z-001.zip"])
    assert st["state"] == "done" and not st["errors"], st
    now = datetime.now().strftime("%Y/%m")                         # the archives' own date: they were made just now
    g = "Photos/Imported/Google"
    assert _tree(["Photos", "Imports"]) == sorted([f"{g}/2019/07/IMG_0001.jpg", f"{g}/2019/07/{long}", f"{g}/2018/05/IMG_0002.jpg", f"{g}/2019/07/IMG_0005.jpg",
                                                   f"{g}/{now}/IMG_0003.jpg", f"{g}/{now}/IMG_0001.jpg", "Imports/Google Drive/notes.txt"])
    when = lambda rel: os.path.getmtime(os.path.join(NAS, rel))
    assert abs(when(f"{g}/2019/07/IMG_0001.jpg") - taken) < 2 and abs(when(f"{g}/2019/07/{long}") - taken) < 2
    assert abs(when(f"{g}/2018/05/IMG_0002.jpg") - datetime(2018, 5, 6, 7, 8, 9).timestamp()) < 2
    assert (st["imported"], st["duplicates"], st["dated"]) == (7, 0, 4)
    # the same again in the other order (the records' part first) brings nothing twice
    st = _run(c, ["S6a/takeout-20261201T000000Z-002.zip", "S6a/takeout-20261215T000000Z-001.zip", "S6a/takeout-20261201T000000Z-001.zip"])
    assert (st["imported"], st["duplicates"]) == (0, 7), st
    assert len(_tree(["Photos", "Imports"])) == 7                  # and nothing half-unpacked is left lying about


def test_dates_for_tar_exports_and_unpacked_folders_too(imp):
    """The same two roads to a photo's date, for the other shapes an export comes in."""
    import io, tarfile
    c = imp
    taken = datetime(2019, 7, 4, 15, 30).timestamp()
    photos = "Takeout/Google Photos/Photos from 2019"

    def tgz(name, files):
        with tarfile.open(os.path.join(NAS, "S6a", name), "w:gz") as t:
            for path, body in files.items():
                info = tarfile.TarInfo(path)
                info.size, info.mtime = len(body), int(time.time())
                t.addfile(info, io.BytesIO(body))
    tgz("takeout-20270101T000000Z-001.tgz", {f"{photos}/IMG_0001.jpg": _jpeg(), "Takeout/Drive/a.txt": b"a"})
    tgz("takeout-20270101T000000Z-002.tgz", {f"{photos}/IMG_0001.jpg.supplemental-metadata.json":
                                             json.dumps({"photoTakenTime": {"timestamp": str(int(taken))}}).encode()})
    folder = os.path.join(NAS, "S6a", "unpacked", "Takeout", "Google Photos", "Photos from 2018")
    os.makedirs(folder)
    open(os.path.join(folder, "IMG_0002.jpg"), "wb").write(_jpeg((10, 200, 10), exif=_exif("2018:05:06 07:08:09")))
    st = _run(c, ["S6a/takeout-20270101T000000Z-001.tgz", "S6a/takeout-20270101T000000Z-002.tgz", "S6a/unpacked/Takeout"])
    assert st["state"] == "done" and not st["errors"], st
    g = "Photos/Imported/Google"
    assert _tree(["Photos", "Imports"]) == ["Imports/Google Drive/a.txt", f"{g}/2018/05/IMG_0002.jpg", f"{g}/2019/07/IMG_0001.jpg"]
    assert abs(os.path.getmtime(os.path.join(NAS, f"{g}/2019/07/IMG_0001.jpg")) - taken) < 2
    assert (st["imported"], st["dated"]) == (3, 2)


def test_an_iphone_photo_goes_by_the_date_inside_it(imp):
    """The same for HEIC, an iPhone's kind of photo, in an iCloud export with no record of it."""
    from io import BytesIO
    from PIL import Image
    try:
        import pillow_heif
        im = Image.new("RGB", (64, 64), (10, 200, 10))
        im.info["exif"] = _exif("2017:03:04 05:06:07").tobytes()
        b = BytesIO()
        pillow_heif.from_pillow(im).save(b)
    except Exception as e:
        pytest.skip(f"can't make a HEIC photo here: {e}")
    c = imp
    with zipfile.ZipFile(os.path.join(NAS, "S6a", "iCloud Photos Part 1 of 1.zip"), "w") as zf:
        zf.writestr("iCloud Photos Part 1 of 1/Photos/IMG_0004.HEIC", b.getvalue())
    st = _run(c, ["S6a/iCloud Photos Part 1 of 1.zip"])
    assert st["state"] == "done" and not st["errors"], st
    assert _tree(["Photos", "Imports"]) == ["Photos/Imported/iCloud/2017/03/IMG_0004.HEIC"] and st["dated"] == 1
    assert abs(os.path.getmtime(os.path.join(NAS, "Photos/Imported/iCloud/2017/03/IMG_0004.HEIC")) - datetime(2017, 3, 4, 5, 6, 7).timestamp()) < 2


def _pack(name, files):
    with zipfile.ZipFile(os.path.join(NAS, "S6a", name), "w") as zf:
        for path, body in files.items():
            zf.writestr(path, body)
    return f"S6a/{name}"


def _record(at):
    return json.dumps({"photoTakenTime": {"timestamp": str(int(at.timestamp()))}})


def _record_name(photo, nth=0):
    """What Google calls a photo's record: the photo's name and ".supplemental-metadata", cut to 46
    characters, and a number when it's the second photo of that name."""
    return f"{photo}.supplemental-metadata"[:46] + (f"({nth})" if nth else "") + ".json"


def test_a_photos_record_is_found_wherever_google_cut_its_name(imp):
    """A photo whose name has 25 characters or more has a record like "….png.supplemental-me.json" or
    "….jpeg..json". Not all of those were known, so screenshots, WhatsApp's photos and many of a Pixel's
    landed in the export's month, with the record of their date beside them."""
    folder, files, want = "Takeout/Google Photos/Photos from 2019", {}, []
    for n in range(12, 60):                                        # a name of every length, each with a month of its own
        name, at = f"{n}_{'x' * (n - 7)}.jpg", datetime(1980 + n % 40, 1 + n % 12, 15, 12)
        assert len(name) == n
        files[f"{folder}/{name[:-4]}.mp4"] = b"clip %d" % n         # a Live Photo's clip, which has no record of its own
        files[f"{folder}/{name}"] = _jpeg() + b"%d" % n
        files[f"{folder}/{_record_name(name)}"] = _record(at)
        want += [f"Photos/Imported/Google/{at:%Y/%m}/{name}", f"Photos/Imported/Google/{at:%Y/%m}/{name[:-4]}.mp4"]
    files[f"{folder}/20190704"] = b""                              # one that came to Google without an extension: its record has none either
    files[f"{folder}/20190704.jpg"] = _jpeg() + b"no extension"
    files[f"{folder}/20190704.supplemental-metadata.json"] = _record(datetime(2019, 7, 4, 12))
    files[f"{folder}/2019070412.jpg"] = _jpeg(exif=_exif("2018:05:06 07:08:09"))     # begins with that one's name, but it isn't its record
    want += ["Photos/Imported/Google/2019/07/20190704.jpg", "Photos/Imported/Google/2018/05/2019070412.jpg"]
    st = _run(imp, [_pack("takeout-20261201T000000Z-001.zip", files)])
    assert st["state"] == "done" and not st["errors"], st
    assert _tree(["Photos"]) == sorted(want)
    assert st["dated"] == len(want)


def test_the_second_photo_of_a_name_has_a_record_of_its_own(imp):
    """"IMG_0001.jpg.supplemental-metadata(1).json" is the record of "IMG_0001(1).jpg". It was taken for
    IMG_0001.jpg's as well, and whichever of the two was read last dated that one."""
    files, g = {}, "Photos/Imported/Google"
    for year, order in ((2019, 1), (2020, -1)):                    # whichever comes first in the archive
        folder = f"Takeout/Google Photos/Photos from {year}"
        records = [(_record_name("IMG_0001.jpg", nth), datetime(year, month, 4, 12)) for nth, month in ((0, 7), (1, 11))]
        files.update({f"{folder}/{name}": _record(at) for name, at in records[::order]})
        files[f"{folder}/IMG_0001.jpg"] = _jpeg() + b"%d, the first" % year
        files[f"{folder}/IMG_0001(1).jpg"] = _jpeg() + b"%d, the second" % year
    # the first one's record is missing: the second's isn't about it, and the date is in the photo
    files["Takeout/Google Photos/Photos from 2020/IMG_0002.jpg"] = _jpeg(exif=_exif("2018:05:06 07:08:09"))
    files["Takeout/Google Photos/Photos from 2020/" + _record_name("IMG_0002.jpg", 1)] = _record(datetime(2020, 9, 9, 12))
    # and one that makes no sense isn't used, and doesn't stop the import
    files["Takeout/Google Photos/Photos from 2020/IMG_0003.jpg"] = _jpeg((1, 2, 3), exif=_exif("2018:05:06 07:08:09"))
    files["Takeout/Google Photos/Photos from 2020/" + _record_name("IMG_0003.jpg")] = json.dumps({"photoTakenTime": {"timestamp": "yesterday"}})
    st = _run(imp, [_pack("takeout-20261201T000000Z-001.zip", files)])
    assert st["state"] == "done" and not st["errors"], st
    assert _tree(["Photos"]) == [f"{g}/2018/05/IMG_0002.jpg", f"{g}/2018/05/IMG_0003.jpg", f"{g}/2019/07/IMG_0001.jpg", f"{g}/2019/11/IMG_0001(1).jpg",
                                 f"{g}/2020/07/IMG_0001.jpg", f"{g}/2020/11/IMG_0001(1).jpg"]


def test_a_live_photo_and_its_clip_stay_together(imp):
    """A Live Photo is a photo and a short clip of the same name, and OneNAS plays it when the two are in
    one folder. Only the photo has a record, or a date in it: it went to the month it was taken, and the
    clip to the export's month, where it was a video of its own."""
    from onenas import db, extract
    c, year = imp, "Takeout/Google Photos/Photos from 2019"
    july, november = datetime(2019, 7, 4, 12), datetime(2019, 11, 20, 12)
    google = [
        _pack("takeout-20261201T000000Z-001.zip", {
            f"{year}/IMG_0001.MP4": b"clip 1", f"{year}/IMG_0001.HEIC": _jpeg() + b"1", f"{year}/{_record_name('IMG_0001.HEIC')}": _record(july),
            f"{year}/IMG_0001(1).MP4": b"clip 2", f"{year}/IMG_0001(1).HEIC": _jpeg() + b"2", f"{year}/{_record_name('IMG_0001.HEIC', 1)}": _record(november),
            f"{year}/IMG_0002.MP4": b"clip 3",                     # the photo and its record are in the other part
            f"{year}/IMG_0009.MP4": b"a video of its own"}),
        _pack("takeout-20261201T000000Z-002.zip", {f"{year}/IMG_0002.HEIC": _jpeg() + b"3", f"{year}/{_record_name('IMG_0002.HEIC')}": _record(november)})]
    icloud = _pack("iCloud Photos Part 1 of 1.zip", {              # no record of either, and the clip comes first
        "iCloud Photos Part 1 of 1/Photos/IMG_0004.MOV": b"clip 4", "iCloud Photos Part 1 of 1/Photos/IMG_0004.JPG": _jpeg(exif=_exif("2018:05:06 07:08:09")),
        "iCloud Photos Part 1 of 1/Photos/IMG_0004.PNG": _jpeg((9, 9, 9), exif=_exif("2015:01:02 03:04:05"))})      # another picture, that isn't the clip's
    st = _run(c, [*google, icloud])
    assert st["state"] == "done" and not st["errors"], st
    now, g, i = datetime.now().strftime("%Y/%m"), "Photos/Imported/Google", "Photos/Imported/iCloud"
    want = sorted([f"{g}/2019/07/IMG_0001.HEIC", f"{g}/2019/07/IMG_0001.MP4", f"{g}/2019/11/IMG_0001(1).HEIC", f"{g}/2019/11/IMG_0001(1).MP4",
                   f"{g}/2019/11/IMG_0002.HEIC", f"{g}/2019/11/IMG_0002.MP4", f"{g}/{now}/IMG_0009.MP4", f"{i}/2018/05/IMG_0004.JPG", f"{i}/2018/05/IMG_0004.MOV",
                   f"{i}/2015/01/IMG_0004.PNG"])
    assert _tree(["Photos"]) == want
    assert os.path.getmtime(os.path.join(NAS, i, "2018/05/IMG_0004.MOV")) == os.path.getmtime(os.path.join(NAS, i, "2018/05/IMG_0004.JPG"))
    # an import that stopped between the two: the photo is on the NAS and in the index, and the clip still goes beside it
    os.unlink(os.path.join(NAS, i, "2018/05/IMG_0004.MOV"))
    jpg = os.path.join(NAS, i, "2018/05/IMG_0004.JPG")
    with db.connect() as conn:
        conn.execute("INSERT INTO items (path, name, size, status, hash) VALUES (%s, 'IMG_0004.JPG', %s, 'done', %s)",
                     (f"{i}/2018/05/IMG_0004.JPG", os.path.getsize(jpg), extract.file_hash(jpg, os.path.getsize(jpg))))
    st = _run(c, [icloud])
    assert (st["imported"], st["duplicates"]) == (1, 2) and _tree(["Photos"]) == want


def test_the_parts_of_an_export_share_their_dates_whatever_their_shape(imp):
    """Only archives named like Google's were taken for the parts of one export: not the folders they were
    unpacked into, and not iCloud's, whose list of dates can be in another part too."""
    c, year = imp, "Takeout/Google Photos/Photos from 2019"
    # Google's: two parts unpacked, each into a folder named after it, and one still as it came
    for part, name, body in (("001", "IMG_0001.jpg", _jpeg()), ("002", _record_name("IMG_0001.jpg"), _record(datetime(2019, 7, 4, 12)).encode()),
                             ("002", _record_name("IMG_0002.jpg"), _record(datetime(2019, 11, 20, 12)).encode())):
        folder = os.path.join(NAS, "S6a", f"takeout-20261201T000000Z-{part}", year)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, name), "wb") as f:
            f.write(body)
    st = _run(c, [_pack("takeout-20261201T000000Z-003.zip", {f"{year}/IMG_0002.jpg": _jpeg((1, 200, 3))}),
                  "S6a/takeout-20261201T000000Z-001/Takeout", "S6a/takeout-20261201T000000Z-002/Takeout"])
    assert st["state"] == "done" and not st["errors"], st
    assert _tree(["Photos"]) == ["Photos/Imported/Google/2019/07/IMG_0001.jpg", "Photos/Imported/Google/2019/11/IMG_0002.jpg"]
    # iCloud's list has the photos' names only, and an iPhone's names come round again
    row = lambda name, when: f'{name},abc,no,no,no,"{when} 9:15 AM GMT",1,\n'
    head = "imgName,fileChecksum,favorite,hidden,deleted,originalCreationDate,viewCount,importDate\n"
    part = lambda n: f"iCloud Photos Part {n} of 3/Photos"
    icloud = [
        _pack("iCloud Photos Part 1 of 3.zip", {f"{part(1)}/IMG_0005.PNG": _jpeg() + b"5", f"{part(1)}/IMG_0006.PNG": _jpeg() + b"6", f"{part(1)}/IMG_0008.MOV": b"8",
                                                f"{part(1)}/IMG_0007.JPG": _jpeg(exif=_exif("2018:05:06 07:08:09"))}),
        _pack("iCloud Photos Part 2 of 3.zip", {f"{part(2)}/Photo Details.csv": head + row("IMG_0005.PNG", "Saturday March 2,2024") + row("IMG_0006.PNG", "Saturday March 2,2024")
                                                + row("IMG_0007.JPG", "Saturday March 2,2024") + row("IMG_0008.MOV", "Saturday March 2,2024")}),
        _pack("iCloud Photos Part 3 of 3.zip", {f"{part(3)}/Photo Details.csv": head + row("IMG_0006.PNG", "Friday July 5,2019"), f"{part(3)}/IMG_0006.PNG": _jpeg() + b"another 6"})]
    st = _run(c, icloud)
    assert st["state"] == "done" and not st["errors"], st
    now, i = datetime.now().strftime("%Y/%m"), "Photos/Imported/iCloud"
    assert _tree(["Photos/Imported/iCloud"]) == sorted([
        f"{i}/2024/03/IMG_0005.PNG", f"{i}/2024/03/IMG_0008.MOV",  # by the list in another part
        f"{i}/2018/05/IMG_0007.JPG",                               # by the date in the photo: the list may mean another of that name
        f"{i}/2019/07/IMG_0006.PNG",                               # by the list beside it
        f"{i}/{now}/IMG_0006.PNG"])                                # two of that name, with two dates: neither is taken for it


def test_parts_with_two_numbers_in_their_name_are_one_export(imp):
    """Google's newer names have a number before the part's, "…Z-2-001.zip". Only the last one was taken
    off, so the first of one number and the first of the next were two exports, and didn't share their dates."""
    c, year = imp, "Takeout/Google Photos/Photos from 2019"
    st = _run(c, [_pack("takeout-20261001T081500Z-1-001.zip", {f"{year}/IMG_0001.PNG": _jpeg()}),
                  _pack("takeout-20261001T081500Z-2-001.zip", {f"{year}/{_record_name('IMG_0001.PNG')}": _record(datetime(2019, 7, 4, 12))}),
                  _pack("takeout-20261002T081500Z-1-001.zip", {f"{year}/IMG_0001.PNG": _jpeg((1, 2, 3))})])          # another export, asked for the day after
    assert st["state"] == "done" and not st["errors"], st
    now = f"Photos/Imported/Google/{datetime.now():%Y/%m}"
    assert _tree(["Photos"]) == ["Photos/Imported/Google/2019/07/IMG_0001.PNG", f"{now}/IMG_0001.PNG"]
    # two people's exports, numbered by hand: that number isn't Google's, and one's record isn't the other's photo's
    st = _run(c, [_pack("takeout-1-001.zip", {f"{year}/IMG_0002.PNG": _jpeg((4, 5, 6))}),
                  _pack("takeout-2-001.zip", {f"{year}/{_record_name('IMG_0002.PNG')}": _record(datetime(2019, 7, 4, 12))})])
    assert st["state"] == "done" and f"{now}/IMG_0002.PNG" in _tree(["Photos"]), st


def test_two_iphone_photos_of_one_name_each_go_by_their_own_date(imp):
    """A folder with several unpacked parts of an iCloud export has the lists of all of them, and those
    have only the photos' names, which come round again on an iPhone. The last list's date was taken for
    every photo of that name, before the date in the photo itself."""
    c, i = imp, "Photos/Imported/iCloud"
    row = lambda name, when: f'{name},abc,no,no,no,"{when} 9:15 AM GMT",1,\n'
    for part, taken, listed in (("1", "2016:03:04 09:15:00", "Friday March 4,2016"), ("2", "2021:08:09 09:15:00", "Monday August 9,2021")):
        folder = os.path.join(NAS, "S6a", "all", f"iCloud Photos Part {part} of 2", "Photos")
        os.makedirs(folder)
        for name, body in {"IMG_0001.JPG": _jpeg(exif=_exif(taken)), "IMG_0001.MOV": b"the clip of " + part.encode(), f"IMG_000{part}2.PNG": _jpeg() + part.encode(),
                           "Photo Details.csv": ("imgName,fileChecksum,favorite,hidden,deleted,originalCreationDate,viewCount,importDate\n" + row("IMG_0001.JPG", listed)
                                                 + row(f"IMG_000{part}2.PNG", "Friday July 5,2019") * 2).encode()}.items():
            with open(os.path.join(folder, name), "wb") as f:
                f.write(body)
    st = _run(c, ["S6a/all"])
    assert st["state"] == "done" and not st["errors"], st
    assert _tree([i]) == [f"{i}/2016/03/IMG_0001.JPG", f"{i}/2016/03/IMG_0001.MOV", f"{i}/2019/07/IMG_00012.PNG", f"{i}/2019/07/IMG_00022.PNG",      # one listed twice, with one date
                          f"{i}/2021/08/IMG_0001.JPG", f"{i}/2021/08/IMG_0001.MOV"]


def _unpacked(files):
    """Files of an export that was unpacked onto the NAS, and read into the index since."""
    from onenas import db
    for path, body in files.items():
        os.makedirs(os.path.dirname(os.path.join(NAS, path)), exist_ok=True)
        with open(os.path.join(NAS, path), "wb") as f:
            f.write(body)
    with db.connect() as conn:
        for path in files:
            conn.execute("INSERT INTO items (path, name, size, status) VALUES (%s, %s, 1, 'done')", (path, os.path.basename(path)))


def test_what_a_mac_unpacks_an_export_into_is_offered_and_goes_where_the_rest_does(imp):
    """A Mac unpacks every part of an export beside the last one: Takeout, "Takeout 2", "Takeout 3". Only
    the first was on the page, and the others looked imported with it."""
    c, year = imp, "Google Photos/Photos from 2019"
    _unpacked({f"S6a/Takeout/{year}/IMG_0001.PNG": _jpeg(), "S6a/Takeout/Drive/one.txt": b"one",
               f"S6a/Takeout 2/{year}/{_record_name('IMG_0001.PNG')}": _record(datetime(2019, 7, 4, 12)).encode(),
               "S6a/Takeout 12/Drive/twelve.txt": b"twelve", "S6a/Takeout 12/Drive/Takeout notes 2/x.txt": b"x"})
    offered = c.get("/api/import").json()["candidates"]
    assert [(x["path"], x["folder"]) for x in offered] == [("S6a/Takeout", True), ("S6a/Takeout 12", True), ("S6a/Takeout 2", True)]
    st = _run(c, [x["path"] for x in offered])
    assert st["state"] == "done" and not st["errors"], st
    assert _tree(["Photos", "Imports"]) == ["Imports/Google Drive/Takeout notes 2/x.txt", "Imports/Google Drive/one.txt", "Imports/Google Drive/twelve.txt",
                                            "Photos/Imported/Google/2019/07/IMG_0001.PNG"]


def test_archives_in_a_folder_called_takeout_are_imported_once(imp):
    """The folder they're kept in was taken for an unpacked export and offered beside them. Everything on
    the page is ticked at first, so a second copy of every archive went to Imports/Google Other."""
    c, archive = imp, "takeout-20261201T000000Z-001"
    os.makedirs(os.path.join(NAS, "S6a", "Takeout"))
    with open(os.path.join(NAS, _pack(f"Takeout/{archive}.zip", {"Takeout/Drive/a.txt": b"a"})), "rb") as f:
        _unpacked({f"S6a/Takeout/{archive}.zip": f.read()})
    offered = [x["path"] for x in c.get("/api/import").json()["candidates"]]
    assert offered == [f"S6a/Takeout/{archive}.zip"]
    st = _run(c, offered)
    assert (st["state"], st["imported"]) == ("done", 1) and _tree(["Photos", "Imports"]) == ["Imports/Google Drive/a.txt"], st
    # unpacked where it is: the folder it was unpacked into is offered, not the one everything is in
    _unpacked({f"S6a/Takeout/{archive}/Takeout/Drive/b.txt": b"b"})
    assert [x["path"] for x in c.get("/api/import").json()["candidates"]] == [f"S6a/Takeout/{archive}.zip", f"S6a/Takeout/{archive}/Takeout"]


def test_the_folder_the_archives_are_in_can_be_chosen_too(imp):
    """A folder can be typed in, or picked on the iPhone, and nobody types thirty archives one by one. It
    was taken for an unpacked export: the archives were copied to Imports as files, the page said
    "Imported 2 files", and nothing that's in them was."""
    c, year = imp, "Takeout/Google Photos/Photos from 2019"
    os.makedirs(os.path.join(NAS, "S6a", "exports", "takeout-old.zip"))                  # only looks like one
    archives = [_pack("exports/takeout-20261201T000000Z-001.zip", {f"{year}/IMG_0001.PNG": _jpeg()}),
                _pack("exports/takeout-20261201T000000Z-002.zip", {f"{year}/{_record_name('IMG_0001.PNG')}": _record(datetime(2019, 7, 4, 12)),
                                                                  "Takeout/Drive/old/takeout-2019.zip": b"a file kept in Drive"})]
    with open(os.path.join(NAS, "S6a", "exports", "notes.txt"), "wb") as f:
        f.write(b"beside them")
    want = ["Imports/Google Drive/old/takeout-2019.zip", "Imports/exports/notes.txt", "Photos/Imported/Google/2019/07/IMG_0001.PNG"]
    st = _run(c, ["S6a/exports"])
    assert st["state"] == "done" and not st["errors"] and sorted(st["sources"]) == ["S6a/exports", *archives], st
    assert _tree(["Photos", "Imports"]) == want
    st = _run(c, [archives[1], "S6a/exports"])                                           # one of them named as well: nothing is there twice
    assert len(st["sources"]) == 3 and st["imported"] == 0 and _tree(["Photos", "Imports"]) == want, st
    # somebody's own iCloud Drive, unpacked: an archive in it is one of their files, whatever it's called
    os.makedirs(os.path.join(NAS, "S6a", "iCloud Drive"))
    own = _pack("iCloud Drive/takeout-2019.zip", {"Takeout/Drive/a.txt": b"a"})
    st = _run(c, ["S6a/iCloud Drive"])
    assert st["sources"] == ["S6a/iCloud Drive"] and _tree(["Photos", "Imports"]) == sorted([*want, "Imports/iCloud Drive/takeout-2019.zip"]), st
    with open(os.path.join(NAS, own), "rb") as a, open(os.path.join(NAS, "Imports/iCloud Drive/takeout-2019.zip"), "rb") as b:
        assert a.read() == b.read()


def test_a_folder_with_only_archives_needs_no_room_of_its_own(imp, monkeypatch):
    """Once they're imported there's nothing left in it to import, and that fits on a full disk too."""
    from collections import namedtuple
    from onenas import importer
    c, usage, free = imp, namedtuple("usage", "total used free"), [5 << 30, 1 << 20]
    os.makedirs(os.path.join(NAS, "S6a", "exports"))
    archive = _pack("exports/takeout-20261201T000000Z-001.zip", {"Takeout/Drive/a.txt": b"a"})
    monkeypatch.setattr(importer.shutil, "disk_usage", lambda p: usage(10 << 30, 0, free.pop(0) if len(free) > 1 else free[0]))
    st = _run(c, ["S6a/exports"])
    assert (st["state"], st["imported"], st["sources"]) == ("done", 1, [archive, "S6a/exports"]), st
    st = _run(c, [_pack("takeout-20261202T000000Z-001.zip", {"Takeout/Drive/b.txt": b"b"})])          # and what does need room is still refused
    assert st["state"] == "failed" and "GB free" in st["message"], st


def test_every_unpacked_part_is_offered_and_every_failure_counted(imp):
    """What wasn't imported has to be said, in two more places. Of the parts of an export that had been
    unpacked only 20 were on the page, any 20; and with more than 50 files that failed, the page said 50 had."""
    from onenas import db
    c = imp
    folders = [*(f"S6a/takeout-20261201T000000Z-{n:03d}/Takeout" for n in range(1, 52)), "Takeout"]        # and one at the very top of the NAS
    with db.connect() as conn:
        for path in reversed(folders):
            conn.execute("INSERT INTO items (path, name, size, status) VALUES (%s, 'a.txt', 1, 'done')", (f"{path}/Drive/a.txt",))
    assert [(x["path"], x["folder"]) for x in c.get("/api/import").json()["candidates"]] == [(path, True) for path in folders]
    st = _run(c, [_pack("takeout-20261202T000000Z-001.zip", {**{f"Takeout/Drive/../no {n}.txt": b"%d" % n for n in range(60)}, "Takeout/Drive/yes.txt": b"yes"})])
    assert (st["state"], st["done"], st["total"], st["imported"]) == ("done", 61, 61, 1), st
    assert len(st["errors"]) == 50
    assert st["message"] == "Imported 1 files; 0 were already on the NAS; 60 couldn't be imported (the first 50 are listed)"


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
