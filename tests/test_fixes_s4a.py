"""Fixes to earlier versions, Similar photos, Duplicates and the clean-up: what they send to the
Trash or write over a file, and what they show to an account that hides sensitive pictures."""
import errno
import os
import shutil
import time
from datetime import datetime, timezone

import pytest

from conftest import client, reset_db

OTHER = "Another-Strong-Pass-88"


def _tidy():
    from onenas import config
    for base in (config.DATA_ROOT, os.path.join(config.DATA_ROOT, "_to_delete")):
        for n in os.listdir(base) if os.path.isdir(base) else []:
            if n.startswith(("S4a", "Users")):
                shutil.rmtree(os.path.join(base, n), ignore_errors=True)
    shutil.rmtree(os.path.join(config.DATA_ROOT, ".onenas-versions"), ignore_errors=True)


@pytest.fixture()
def cl():
    reset_db()
    _tidy()
    yield client(addons=())
    _tidy()                 # another file's test may scan everything that's on the disk, and count the photos


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _real_file(rel, body, days_old=0):
    """A file on disk and in the index as the scanner and reader would leave it."""
    from onenas import db, extract
    full = _full(rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(body)
    st = os.stat(full)
    if days_old:
        os.utime(full, (st.st_atime, st.st_mtime - days_old * 86400))
        st = os.stat(full)
    mtime = datetime.fromtimestamp(st.st_mtime, timezone.utc)
    with db.connect() as c:
        return c.execute("""INSERT INTO items (path, name, ext, size, mtime, hash, status) VALUES (%s, %s, %s, %s, %s, %s, 'done')
                            ON CONFLICT (path) DO UPDATE SET size = EXCLUDED.size, mtime = EXCLUDED.mtime, hash = EXCLUDED.hash, status = 'done'
                            RETURNING id""",
                         (rel, os.path.basename(rel), os.path.splitext(rel)[1].lower(), st.st_size, mtime, extract.file_hash(full, st.st_size))).fetchone()["id"]


# ---------------------------------------------------------------- earlier versions
def test_an_earlier_version_never_opens_as_a_page(cl):
    from onenas import db, versions
    page = b"<script>alert(1)</script>"
    doc = _real_file("S4a/notes.txt", page)
    lease = _real_file("S4a/lease.pdf", b"%PDF one")
    with db.connect() as c:
        assert versions.run_batch(c) == 2
    # Rename may give it an ending a browser runs; its versions come along
    assert cl.post("/api/fs/rename", json={"item_id": doc, "name": "notes.html"}).status_code == 200
    vid = cl.get(f"/api/items/{doc}/versions").json()[0]["id"]
    r = cl.get(f"/api/items/{doc}/versions/{vid}/file")
    assert r.status_code == 200 and r.content == page
    assert r.headers["content-type"].startswith("text/plain")               # what it was when it was kept, not what it's called now
    assert r.headers["content-disposition"].startswith("attachment") and "notes%20%28version%20from" in r.headers["content-disposition"]
    assert r.headers["x-content-type-options"] == "nosniff"
    # a PDF's earlier version still opens in the tab
    vid = cl.get(f"/api/items/{lease}/versions").json()[0]["id"]
    r = cl.get(f"/api/items/{lease}/versions/{vid}/file")
    assert r.headers["content-type"] == "application/pdf" and r.headers["content-disposition"].startswith("inline")
    # and whatever a file is called now, a version is sent as the kind of file it was kept as
    assert cl.post("/api/fs/rename", json={"item_id": lease, "name": "lease.svg"}).status_code == 200
    r = cl.get(f"/api/items/{lease}/versions/{vid}/file")
    assert r.headers["content-type"] == "application/pdf" and r.headers["content-disposition"].startswith("attachment")


def _rot(rel, body):
    """Change a file's contents but keep its size and date, the way corruption does."""
    st = os.stat(_full(rel))
    assert len(body) == st.st_size
    with open(_full(rel), "r+b") as f:
        f.write(body)
    os.utime(_full(rel), ns=(st.st_atime_ns, st.st_mtime_ns))


def test_putting_a_version_back_keeps_what_the_file_holds_now(cl, monkeypatch):
    from onenas import db, integrity, versions
    doc = _real_file("S4a/plan.txt", b"first draft")
    with db.connect() as c:
        assert versions.run_batch(c) == 1
    first = cl.get(f"/api/items/{doc}/versions").json()[0]["id"]
    put_back = lambda: cl.post(f"/api/items/{doc}/versions/{first}/restore")
    now = lambda: open(_full("S4a/plan.txt"), "rb").read()
    kept = lambda: sorted(cl.get(f"/api/items/{doc}/versions/{v['id']}/file").content for v in cl.get(f"/api/items/{doc}/versions").json())
    # written over the share since OneNAS last read it: the index still has the first draft's checksum
    open(_full("S4a/plan.txt"), "wb").write(b"second draft, an afternoon's work")
    assert put_back().json()["ok"] and now() == b"first draft"
    assert kept() == [b"first draft", b"second draft, an afternoon's work"]
    # written again, and the scanner has seen it (the reader hasn't yet, so there's no checksum at all)
    open(_full("S4a/plan.txt"), "wb").write(b"third draft")
    with db.connect() as c:
        c.execute("UPDATE items SET hash = NULL, status = 'new' WHERE id = %s", (doc,))
    assert put_back().json()["ok"] and now() == b"first draft"
    assert kept() == [b"first draft", b"second draft, an afternoon's work", b"third draft"]

    # it can't be kept (it changed while it was copied, the disk is full, it can't be read): then it stays as it is
    open(_full("S4a/plan.txt"), "wb").write(b"fourth draft")

    def full_disk(*a):
        raise OSError(28, "No space left on device")
    for cant in (lambda *a: False, full_disk):
        monkeypatch.setattr(versions, "_save_object", cant)
        r = put_back()
        assert r.status_code == 409 and "wasn't changed" in r.json()["detail"] and now() == b"fourth draft"
    monkeypatch.undo()
    os.chmod(_full("S4a/plan.txt"), 0)
    try:
        assert put_back().status_code == 409
    finally:
        os.chmod(_full("S4a/plan.txt"), 0o644)
    assert now() == b"fourth draft" and len(kept()) == 3

    # nor does the disk's not answering at all count as the file being gone
    real_stat = os.stat

    def no_answer(path, *a, **k):
        if path == _full("S4a/plan.txt"):
            raise OSError(5, "Input/output error")
        return real_stat(path, *a, **k)
    monkeypatch.setattr(os, "stat", no_answer)
    assert put_back().status_code == 409
    monkeypatch.undo()
    assert now() == b"fourth draft" and len(kept()) == 3

    # a file that's gone has nothing to keep: the version comes back in its place
    os.unlink(_full("S4a/plan.txt"))
    assert put_back().json()["ok"] and now() == b"first draft" and len(kept()) == 3
    # and what the bit-rot check found damaged isn't kept: it would only push a good version out
    _rot("S4a/plan.txt", b"first draFT")
    with db.connect() as c:
        c.execute("UPDATE items SET status = 'done' WHERE id = %s", (doc,))
        assert integrity.check_one(c, c.execute("SELECT * FROM items WHERE id = %s", (doc,)).fetchone()) == "bad"
    issue = cl.get("/api/integrity").json()["issues"][0]["id"]
    assert cl.post(f"/api/integrity/{issue}/restore").json()["ok"] and now() == b"first draft"
    assert kept() == [b"first draft", b"second draft, an afternoon's work", b"third draft"]


def test_the_good_copy_goes_over_a_damaged_file_the_disk_cant_read_any_more(cl, monkeypatch):
    from onenas import db, extract, integrity, versions
    full = _full("S4a/tax.txt")
    doc = _real_file("S4a/tax.txt", b"tax return 2025")
    with db.connect() as c:
        assert versions.run_batch(c) == 1
        _rot("S4a/tax.txt", b"tax reXXXn 2025")
        assert integrity.check_one(c, c.execute("SELECT * FROM items WHERE id = %s", (doc,)).fetchone()) == "bad"
    issue = cl.get("/api/integrity").json()["issues"][0]
    assert issue["item_id"] == doc and issue["has_good_copy"]
    st, real = os.stat(full), extract.file_hash

    def failing_disk(path, size):
        if path == full:
            raise OSError(5, "Input/output error")
        return real(path, size)
    restore = lambda: cl.post(f"/api/integrity/{issue['id']}/restore")
    # saved again since the check found it damaged, and that can't be read: it may be somebody's work, so it stays
    monkeypatch.setattr(extract, "file_hash", failing_disk)
    os.utime(full, (st.st_atime, st.st_mtime + 60))
    r = restore()
    assert r.status_code == 409 and "wasn't changed" in r.json()["detail"] and open(full, "rb").read() == b"tax reXXXn 2025"
    # the damaged file itself: there's nothing in it to keep, and the good copy is what the page offers
    os.utime(full, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert restore().json() == {"ok": True} and open(full, "rb").read() == b"tax return 2025"
    monkeypatch.undo()
    assert cl.get("/api/integrity").json()["issues"] == [] and len(cl.get(f"/api/items/{doc}/versions").json()) == 1


def test_the_document_editor_keeps_what_was_written_since_too(cl, monkeypatch, tmp_path):
    monkeypatch.setenv("STATE_DIR", str(tmp_path))
    ed = client(addons=("docedit",))
    from addon_docedit import docedit
    from onenas import db, versions
    doc = _real_file("S4a/Docs/plan.txt", b"first draft")
    with db.connect() as c:
        assert versions.run_batch(c) == 1
        # open in the editor here, and written over the share since OneNAS last read it: the index has the first draft
        open(_full("S4a/Docs/plan.txt"), "wb").write(b"second draft, written over the share")
        docedit.save_bytes(c, doc, b"third draft, from the editor")
    assert open(_full("S4a/Docs/plan.txt"), "rb").read() == b"third draft, from the editor"
    kept = sorted(ed.get(f"/api/items/{doc}/versions/{v['id']}/file").content for v in ed.get(f"/api/items/{doc}/versions").json())
    assert kept == [b"first draft", b"second draft, written over the share"]


def test_a_file_put_back_or_uploaded_keeps_the_rights_of_what_is_around_it(cl, monkeypatch, tmp_path):
    import stat
    from onenas import db, intake, versions
    mode = lambda rel: stat.S_IMODE(os.stat(_full(rel)).st_mode)
    doc = _real_file("S4a/Shared/minutes.txt", b"first draft")
    with db.connect() as c:
        assert versions.run_batch(c) == 1
    first = cl.get(f"/api/items/{doc}/versions").json()[0]["id"]
    put_back = lambda: cl.post(f"/api/items/{doc}/versions/{first}/restore").json()["ok"]
    # the family's share lets the group write; what's put back is still theirs to open and change
    open(_full("S4a/Shared/minutes.txt"), "wb").write(b"second draft")
    os.chmod(_full("S4a/Shared/minutes.txt"), 0o664)
    assert put_back() and mode("S4a/Shared/minutes.txt") == 0o664           # not the 0600 a temporary file is made with
    # a file that's gone comes back with its folder's rights (but not the ones only a folder has)
    os.unlink(_full("S4a/Shared/minutes.txt"))
    os.chmod(_full("S4a/Shared"), 0o750)
    try:
        assert put_back() and mode("S4a/Shared/minutes.txt") == 0o640
        # and so does an upload
        os.chmod(_full("S4a/Shared"), 0o775)
        r = cl.post("/api/fs/upload?path=S4a/Shared&name=scan.txt", content=b"a page")
        assert r.status_code == 200 and mode(r.json()["path"]) == 0o664
    finally:
        os.chmod(_full("S4a/Shared"), 0o755)

    # OneNAS not running as root can't give a file to somebody else: it still gets the rights
    def refused(*a, **k):
        raise PermissionError(1, "Operation not permitted")
    monkeypatch.setattr(intake.os, "chown", refused)
    new = tmp_path / "new.txt"
    new.write_bytes(b"x")
    os.chmod(new, 0o600)
    os.chmod(tmp_path, 0o770)
    intake.match_owner(str(new), str(tmp_path))
    assert stat.S_IMODE(os.stat(new).st_mode) == 0o660


def test_a_version_that_cant_be_put_back_says_why_and_the_file_is_as_it_was(cl, monkeypatch):
    from onenas import db, versions
    doc = _real_file("S4a/Papers/lease.txt", b"the first lease")
    with db.connect() as c:
        assert versions.run_batch(c) == 1
    first = cl.get(f"/api/items/{doc}/versions").json()[0]["id"]
    put_back = lambda: cl.post(f"/api/items/{doc}/versions/{first}/restore")
    with db.connect() as c:
        store = os.path.dirname(versions.obj_path(c.execute("SELECT hash FROM file_versions WHERE id = %s", (first,)).fetchone()["hash"], ".txt"))
    open(_full("S4a/Papers/lease.txt"), "wb").write(b"the lease as it is now")
    real_replace, real_copy = os.replace, shutil.copyfileobj

    def no_room(*a, **k):
        raise OSError(28, "No space left on device")

    def replace(src, dst, **k):         # the copy that's moved over the file, not the version that's kept first
        return no_room() if os.path.basename(src).startswith(".onenas-restore-") else real_replace(src, dst, **k)

    def copy(src, out, *a):             # the disk fills up half way through writing that copy
        if ".onenas-versions" in src.name:
            out.write(src.read(5))
            no_room()
        return real_copy(src, out, *a)
    for name, stand_in in (("replace", replace), ("copyfileobj", copy)):
        monkeypatch.setattr(os, "replace", stand_in) if name == "replace" else monkeypatch.setattr(shutil, "copyfileobj", stand_in)
        r = put_back()
        # an answer in words for both apps to show, not a bare server error
        assert r.status_code == 500 and r.json()["detail"] == "Couldn't put that version back: No space left on device. The file is as it was."
        assert open(_full("S4a/Papers/lease.txt"), "rb").read() == b"the lease as it is now"
        monkeypatch.undo()
        # what was written of the copy isn't left in the folder, under a hidden name nobody would ever see
        assert os.listdir(_full("S4a/Papers")) == ["lease.txt"]
    # it's with the store's own unfinished copies, which the daily tidy-up clears when they're an hour old
    unfinished = lambda: sorted(n for n in os.listdir(store) if n.startswith(".tmp-"))
    left = unfinished()
    with db.connect() as c:
        assert len(left) == 2 and versions.collect(c) == 0 and unfinished() == left
        for n in left:
            os.utime(os.path.join(store, n), (time.time() - 7200, time.time() - 7200))
        assert versions.collect(c) == 2 and unfinished() == []
    # a file on another drive than the store: the answer is the same, and what was written beside it is removed again
    real_rename = os.rename

    def rename(src, dst, **k):
        if os.path.basename(src).startswith(".onenas-restore-"):
            raise OSError(18, "Invalid cross-device link")
        return real_rename(src, dst, **k)
    monkeypatch.setattr(os, "replace", replace)
    monkeypatch.setattr(os, "rename", rename)
    r = put_back()
    monkeypatch.undo()
    assert r.status_code == 500 and r.json()["detail"].endswith("No space left on device. The file is as it was.")
    assert open(_full("S4a/Papers/lease.txt"), "rb").read() == b"the lease as it is now" and os.listdir(_full("S4a/Papers")) == ["lease.txt"]
    # with room again it goes back, and what the file held is kept as a version
    assert put_back().json()["ok"] and open(_full("S4a/Papers/lease.txt"), "rb").read() == b"the first lease"
    assert len(cl.get(f"/api/items/{doc}/versions").json()) == 2


# ---------------------------------------------------------------- similar photos
def _signin(name):
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


def _photo(rel, seed, blur=0, shift=0):
    """A made-up scene (the same one for the same seed), sharp, blurred or a little to one side."""
    import cv2
    import numpy as np
    rng = np.random.default_rng(seed)
    img = np.zeros((600, 800, 3), np.uint8)
    for _ in range(25):
        x, y = rng.integers(0, 800), rng.integers(0, 600)
        cv2.circle(img, (int(x) + shift, int(y)), int(rng.integers(20, 120)), tuple(int(v) for v in rng.integers(0, 255, 3)), -1)
    if blur:
        img = cv2.GaussianBlur(img, (0, 0), blur)
    ok, buf = cv2.imencode(".jpg", img)
    return _real_file(rel, buf.tobytes())


def _burst(folder):
    """Three shots of one scene, fingerprinted: the group Similar photos shows, and its photos' ids."""
    from onenas import db, similar
    ids = [_photo(f"{folder}/burst-1.jpg", 1), _photo(f"{folder}/burst-2.jpg", 1, blur=4), _photo(f"{folder}/burst-3.jpg", 1, shift=3)]
    with db.connect() as c:
        similar.compute_batch(c)
        g = [x for x in similar.groups(c)[0] if x["best"] in ids]
    assert len(g) == 1 and {p["id"] for p in g[0]["photos"]} == set(ids)
    return g[0]


def _trashed(folder):
    d = _full(f"_to_delete/{folder}")
    return sorted(os.listdir(d)) if os.path.isdir(d) else []


def test_similar_photos_keeps_only_a_photo_that_is_there(cl):
    grp = _burst("S4a/Trip")
    best = next(p for p in grp["photos"] if p["id"] == grp["best"])
    others = [p for p in grp["photos"] if p["id"] != grp["best"]]
    ask = lambda keep: cl.post("/api/similar/keep", json={**keep, "remove": [p["id"] for p in others]})
    # deleted from the share since OneNAS last looked: the others are all there is, so they stay
    body = open(_full(best["path"]), "rb").read()
    st = os.stat(_full(best["path"]))
    os.unlink(_full(best["path"]))
    r = ask({"keep": best["id"]})
    assert r.status_code == 409 and "nothing was moved" in r.json()["detail"]
    # a photo OneNAS doesn't know, or none named at all
    assert ask({"keep": 987654}).status_code == 404 and ask({"keep": 987654}).json()["detail"]
    assert ask({}).status_code == 404
    # written over since, by something half its size, or by something as big a minute later
    open(_full(best["path"]), "wb").write(body[:len(body) // 2])
    assert ask({"keep": best["id"]}).status_code == 409
    open(_full(best["path"]), "wb").write(body)
    os.utime(_full(best["path"]), (st.st_atime, st.st_mtime + 60))
    assert ask({"keep": best["id"]}).status_code == 409
    assert _trashed("S4a/Trip") == [] and all(os.path.isfile(_full(p["path"])) for p in others)
    # as it was: now they go
    os.utime(_full(best["path"]), ns=(st.st_atime_ns, st.st_mtime_ns))
    assert cl.post("/api/similar/keep", json={"keep": best["id"], "remove": [best["id"]]}).status_code == 400
    assert ask({"keep": best["id"]}).json()["trashed"] == 2
    assert _trashed("S4a/Trip") == sorted(p["name"] for p in others) and os.path.isfile(_full(best["path"]))


def test_a_tick_on_a_page_reaches_its_action():
    """The page's click handler passes over inputs, which act when they change, but for the ticks it names. One with
    an action of its own that isn't named does nothing: in Similar photos another photo could be picked, and the
    first one was kept all the same, with the picked one in the Trash."""
    import glob
    import re
    src = {os.path.basename(f): open(f, encoding="utf-8").read()
           for f in glob.glob(os.path.join(os.path.dirname(__file__), "..", "app", "web", "src", "*.ts"))}
    named = re.search(r"const TICKS = \[(.*?)\];", src["events.ts"])
    ticks = {a for s in src.values() for a in re.findall(r'<input type="(?:checkbox|radio)"[^>]* data-act="(\w+)"', s)}
    acting = {a for a in ticks if any(re.search(rf"^  {a}: ", s, re.M) for s in src.values())}
    assert "simPick" in acting and named and acting == set(re.findall(r"\w+", named.group(1)))


def test_similar_photos_keeper_has_to_be_one_the_account_sees(cl):
    from onenas import config
    grp = _burst(f"{config.HOMES_FOLDER}/Dad/Trip")
    others = [p["id"] for p in grp["photos"] if p["id"] != grp["best"]]
    for name in ("Mom", "Dad"):
        assert cl.post("/api/accounts", json={"name": name, "password": OTHER, "role": "editor"}).status_code == 200
    # Mom can't find out through this whether a photo in Dad's own folder is there
    assert _signin("Mom").post("/api/similar/keep", json={"keep": grp["best"], "remove": []}).status_code == 404
    assert _signin("Dad").post("/api/similar/keep", json={"keep": grp["best"], "remove": others}).json()["trashed"] == 2


def _stuck(monkeypatch, rel, why):
    """The move to the Trash fails for this one file, as on a full disk or without the rights to it."""
    from onenas import organize
    real = organize._transfer

    def move(src, dst, tmp):
        if src == _full(rel):
            raise why
        return real(src, dst, tmp)
    monkeypatch.setattr(organize, "_transfer", move)


def test_one_file_that_cant_be_moved_doesnt_stop_the_rest(cl, monkeypatch):
    grp = _burst("S4a/Burst")
    first, second = [p for p in grp["photos"] if p["id"] != grp["best"]]
    _stuck(monkeypatch, first["path"], PermissionError(13, "Permission denied", _full(first["path"])))
    r = cl.post("/api/similar/keep", json={"keep": grp["best"], "remove": [first["id"], second["id"]]})
    # the one after it still goes, and the answer says which one stayed and why
    assert r.status_code == 200 and r.json() == {"trashed": 1, "failed": [{"id": first["id"], "error": "Permission denied"}]}
    assert os.path.isfile(_full(first["path"])) and _trashed("S4a/Burst") == [second["name"]]
    assert cl.get("/api/activity").json()["rows"][0]["detail"] == "Moved 1 similar photo to the Trash"
    # the same in the clean-up
    ids = [_real_file(f"S4a/Junk/{n}", n.encode() * 40) for n in ("._a.t", "._b.t", "._c.t")]         # leftovers of a Mac
    _stuck(monkeypatch, "S4a/Junk/._b.t", OSError(28, "No space left on device"))
    r = cl.post("/api/cleanup/trash", json={"ids": ids})
    assert r.status_code == 200 and r.json() == {"trashed": 2, "bytes": 400, "errors": ["S4a/Junk/._b.t: No space left on device"]}
    assert os.path.isfile(_full("S4a/Junk/._b.t")) and _trashed("S4a/Junk") == ["._a.t", "._c.t"]
    # nothing in the way: nothing is said to have stayed
    monkeypatch.undo()
    assert cl.post("/api/similar/keep", json={"keep": grp["best"], "remove": [first["id"]]}).json() == {"trashed": 1, "failed": []}


def test_a_file_that_cant_leave_its_folder_leaves_no_copy_in_the_trash(cl, monkeypatch):
    """What can't be renamed was copied to the Trash first and then couldn't be taken away. With the rest
    tried as well, clearing a folder OneNAS may only read copied all of it, each time, and freed nothing."""
    films = ["._a.mkv", "._b.mkv", "._c.mkv"]                   # what a Mac leaves beside its files, which the clean-up lists
    ids = [_real_file(f"S4a/Old films/{n}", n[2].encode() * 4000) for n in films]
    ask = lambda: cl.post("/api/cleanup/trash", json={"ids": ids}).json()
    left = lambda: (sorted(os.listdir(_full("S4a/Old films"))), _trashed("S4a/Old films"))
    os.chmod(_full("S4a/Old films"), 0o555)
    try:
        assert ask() == {"trashed": 0, "bytes": 0, "errors": [f"S4a/Old films/{n}: Permission denied" for n in films]}
        assert left() == (films, [])

        def other_drive(src, dst, **kw):            # files are copied from one drive to another, not renamed
            raise OSError(errno.EXDEV, os.strerror(errno.EXDEV), src)
        monkeypatch.setattr(os, "rename", other_drive)
        r = ask()
        assert r["trashed"] == 0 and [e.split(": ")[1] for e in r["errors"]] == ["it's on a drive or in a folder that OneNAS may only read"] * 3
        assert left() == (films, [])
    finally:
        os.chmod(_full("S4a/Old films"), 0o755)
    # a drive that isn't read only: they are copied, and gone from there
    assert ask() == {"trashed": 3, "bytes": 12000, "errors": []} and left() == ([], films)


# ---------------------------------------------------------------- duplicates and the clean-up
def test_copies_are_set_aside_only_while_the_one_kept_is_on_the_disk(cl):
    a = _real_file("S4a/Docs/will.pdf", b"%PDF the will")
    b = _real_file("S4a/Old disk/will.pdf", b"%PDF the will")
    ask = lambda: cl.post("/api/duplicates/resolve", json={"keep_id": a, "remove_ids": [b]})
    # the one to keep was deleted over the share since the last scan (or its drive is unplugged): its row is still there
    st = os.stat(_full("S4a/Docs/will.pdf"))
    os.unlink(_full("S4a/Docs/will.pdf"))
    r = ask()
    assert r.status_code == 409 and "nothing was moved" in r.json()["detail"]
    # or it was written over with something else
    open(_full("S4a/Docs/will.pdf"), "wb").write(b"%PDF another will, a longer one")
    assert ask().status_code == 409
    assert os.path.isfile(_full("S4a/Old disk/will.pdf")) and _trashed("S4a/Old disk") == []
    # as OneNAS last saw it: the copy goes
    open(_full("S4a/Docs/will.pdf"), "wb").write(b"%PDF the will")
    os.utime(_full("S4a/Docs/will.pdf"), ns=(st.st_atime_ns, st.st_mtime_ns))
    assert ask().json() == {"moved": ["_to_delete/S4a/Old disk/will.pdf"], "failed": []}

    # two folders with the same files: a file goes only while its copy in the folder that stays is there
    phone = {n: _real_file(f"S4a/Phone/{n}.jpg", n.encode() * 50) for n in "abc"}
    backup = {n: _real_file(f"S4a/Backup/Phone/{n}.jpg", n.encode() * 50) for n in "abc"}
    os.unlink(_full("S4a/Phone/a.jpg"))
    r = cl.post("/api/duplicates/folders/resolve", json={"keep": "S4a/Phone", "remove": "S4a/Backup/Phone"}).json()
    assert sorted(r["moved"]) == ["_to_delete/S4a/Backup/Phone/b.jpg", "_to_delete/S4a/Backup/Phone/c.jpg"]
    assert [f["id"] for f in r["failed"]] == [backup["a"]] and "isn't on the disk" in r["failed"][0]["error"]
    assert os.path.isfile(_full("S4a/Backup/Phone/a.jpg")) and phone


def test_cleanup_moves_a_copy_only_while_what_stays_is_on_the_disk(cl):
    a = _real_file("S4a/Clean/song.mp3", b"same bytes")
    b = _real_file("S4a/Clean/copy/song.mp3", b"same bytes")
    inst = _real_file("S4a/Clean/setup.exe", b"MZ installer", days_old=200)
    trash = lambda *ids: cl.post("/api/cleanup/trash", json={"ids": list(ids)}).json()
    # the copy the plan keeps was deleted over the share since the last scan: the other one is all there is
    os.unlink(_full("S4a/Clean/song.mp3"))
    r = trash(b, inst)
    assert r["trashed"] == 1 and len(r["errors"]) == 1 and r["errors"][0].startswith("S4a/Clean/copy/song.mp3: ")
    assert os.path.isfile(_full("S4a/Clean/copy/song.mp3")) and _trashed("S4a/Clean") == ["setup.exe"]
    # both ticked: one of them stays (old files go as asked: test_fixes_t2.py)
    a = _real_file("S4a/Clean/song.mp3", b"same bytes")
    assert trash(a, b)["trashed"] == 1 and os.path.isfile(_full("S4a/Clean/song.mp3"))

    # photos that are alike: the others go only while one that stays is there
    grp = _burst("S4a/Trip")
    best = next(p for p in grp["photos"] if p["id"] == grp["best"])
    others = [p for p in grp["photos"] if p["id"] != grp["best"]]
    os.unlink(_full(best["path"]))
    r = trash(*[p["id"] for p in others])
    assert r["trashed"] == 0 and len(r["errors"]) == 2 and all(os.path.isfile(_full(p["path"])) for p in others)
    # with one of them left unticked, that one stays and the other can go
    assert trash(others[0]["id"])["trashed"] == 1 and os.path.isfile(_full(others[1]["path"]))


def test_cleanup_a_photo_like_it_doesnt_make_up_for_the_copy_that_stays(cl):
    from onenas import db, similar
    kept, like = _photo("S4a/Shoot/a.jpg", 1), _photo("S4a/Shoot/b.jpg", 1, shift=3)
    body, st = open(_full("S4a/Shoot/a.jpg"), "rb").read(), os.stat(_full("S4a/Shoot/a.jpg"))
    copy = _real_file("S4a/Shoot/copies/a.jpg", body)
    with db.connect() as c:
        similar.compute_batch(c)
        assert [{p["id"] for p in g["photos"]} for g in similar.groups(c)[0]] == [{kept, like, copy}]
    trash = lambda *ids: cl.post("/api/cleanup/trash", json={"ids": list(ids)}).json()
    # Extra copies: "one copy of each is kept". That one was deleted over the share; the next shot of the burst wasn't
    plan = {g["key"]: [i["id"] for i in g["items"]] for g in cl.get("/api/cleanup").json()["groups"]}
    assert plan["duplicates"] == [copy]
    os.unlink(_full("S4a/Shoot/a.jpg"))
    r = trash(copy)
    assert r["trashed"] == 0 and [e.split(":")[0] for e in r["errors"]] == ["S4a/Shoot/copies/a.jpg"]
    assert open(_full("S4a/Shoot/copies/a.jpg"), "rb").read() == body and _trashed("S4a/Shoot/copies") == []
    # every copy of it ticked, as Similar photos does with all but the best: they go while the photo like them that stays is there
    open(_full("S4a/Shoot/a.jpg"), "wb").write(body)
    os.utime(_full("S4a/Shoot/a.jpg"), ns=(st.st_atime_ns, st.st_mtime_ns))
    os.rename(_full("S4a/Shoot/b.jpg"), _full("S4a/Shoot/moved over the share.jpg"))
    assert trash(kept, copy)["trashed"] == 0
    os.rename(_full("S4a/Shoot/moved over the share.jpg"), _full("S4a/Shoot/b.jpg"))
    assert trash(kept, copy)["trashed"] == 2 and os.path.isfile(_full("S4a/Shoot/b.jpg"))


def test_two_folders_with_the_same_files_leave_each_others_empty_files_alone(cl):
    # a phone's photos, imported twice. Each folder has an empty file of its own, and every empty file has the one checksum
    for folder in ("S4a/Phone", "S4a/Backup/Phone"):
        for n in ("a.jpg", "b.jpg"):
            _real_file(f"{folder}/{n}", f"photo {n}".encode() * 9)
    _real_file("S4a/Phone/.nomedia", b"")
    _real_file("S4a/Backup/Phone/done.txt", b"")
    pairs = cl.get("/api/duplicates/folders").json()["pairs"]
    assert [(p["a"], p["b"], p["files"]) for p in pairs] == [("S4a/Backup/Phone", "S4a/Phone", 2)]       # as the list counts them
    r = cl.post("/api/duplicates/folders/resolve", json={"keep": "S4a/Phone", "remove": "S4a/Backup/Phone"}).json()
    assert sorted(r["moved"]) == ["_to_delete/S4a/Backup/Phone/a.jpg", "_to_delete/S4a/Backup/Phone/b.jpg"] and r["failed"] == []
    assert os.path.isfile(_full("S4a/Backup/Phone/done.txt")) and _trashed("S4a/Backup/Phone") == ["a.jpg", "b.jpg"]


# ---------------------------------------------------------------- sensitive pictures
def _hiding(cl, name):
    """An account the owner has set to hide sensitive pictures: its number, and signed in."""
    assert cl.post("/api/accounts", json={"name": name, "password": OTHER, "role": "editor"}).status_code == 200
    uid = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == name)
    assert cl.put(f"/api/accounts/{uid}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    return uid, _signin(name)


def test_an_account_that_hides_sensitive_pictures_isnt_told_of_them(cl, monkeypatch):
    from onenas import db, memo
    party = [_real_file(f"S4a/{d}/party.jpg", b"\xff\xd8 the party, twice") for d in ("Pics", "Pics copy")]
    beach = [_real_file(f"S4a/{d}/beach.jpg", b"\xff\xd8 the beach, three times") for d in ("Pics", "Pics copy", "Marked")]
    clip = _real_file("S4a/Pics/clip.mp4", b"a film")
    marked = [*party, beach[2], clip]                  # the third beach picture was marked by hand
    with db.connect() as c:
        c.execute("UPDATE items SET sensitive = true WHERE id = ANY(%s)", (marked,))
        c.execute("UPDATE items SET size = 600 * 1024 * 1024, mtime = now() - interval '3 years' WHERE id = %s", (clip,))
    kid_id, kid = _hiding(cl, "Kid")

    # Duplicates: the owner blurs them (the usual option) and is shown all; the account that hides them isn't
    sets = lambda who: sorted((sorted(f["id"] for f in g["files"]), g["copies"], g["wasted"] // g["size"])
                              for g in who.get("/api/duplicates").json()["groups"])
    assert sets(cl) == sorted([(sorted(party), 2, 1), (sorted(beach), 3, 2)])
    assert sets(kid) == [(sorted(beach[:2]), 2, 1)]
    pairs = lambda who: sorted((p["a"], p["b"], p["files"], p["a_files"], p["b_files"]) for p in who.get("/api/duplicates/folders").json()["pairs"])
    assert pairs(cl) == [("S4a/Marked", "S4a/Pics", 1, 1, 3), ("S4a/Marked", "S4a/Pics copy", 1, 1, 2), ("S4a/Pics", "S4a/Pics copy", 2, 3, 2)]
    assert pairs(kid) == [("S4a/Pics", "S4a/Pics copy", 1, 1, 1)]

    # an album: what's hidden isn't counted and isn't the cover, chosen or not
    aid = cl.post("/api/albums", json={"name": "Summer", "items": [beach[0]]}).json()["id"]
    assert cl.put(f"/api/albums/{aid}", json={"add": [party[0]]}).json()["added"] == 1
    assert cl.put(f"/api/albums/{aid}/share", json={"users": [kid_id]}).status_code == 200
    card = lambda who: [(a["files"], a["cover"]) for a in who.get("/api/albums").json() if a["id"] == aid]
    assert card(cl) == [(2, party[0])] and card(kid) == [(1, beach[0])]
    assert cl.put(f"/api/albums/{aid}", json={"cover": party[0]}).status_code == 200
    assert card(cl) == [(2, party[0])] and card(kid) == [(1, beach[0])]
    assert [(a["files"], a["cover"]) for a in kid.get("/api/shared").json()["albums"]] == [(1, beach[0])]

    # setting a folder's copies aside leaves the ones it isn't shown where they are, and doesn't name them
    r = kid.post("/api/duplicates/folders/resolve", json={"keep": "S4a/Pics", "remove": "S4a/Pics copy"}).json()
    assert r == {"moved": ["_to_delete/S4a/Pics copy/beach.jpg"], "failed": []} and os.path.isfile(_full("S4a/Pics copy/party.jpg"))

    # the owner's clean-up plan, when the owner hides them too: also a plan worked out before
    monkeypatch.setenv("ONENAS_MEMO", "1")
    memo.forget()
    listed = lambda: {i["id"] for g in cl.get("/api/cleanup").json()["groups"] for i in g["items"]}
    try:
        assert listed() == {party[1], beach[2], clip}
        assert cl.put("/api/prefs", json={"photos.sensitive": "hide"}).status_code == 200
        assert listed() == set()
    finally:
        memo.forget()


def test_a_hidden_picture_isnt_the_copy_of_one_the_account_is_shown(cl):
    from onenas import db
    for folder in ("S4a/Pics", "S4a/Pics copy"):
        _real_file(f"{folder}/beach.jpg", b"\xff\xd8 the beach, twice")
    marked = _real_file("S4a/Pics/party.jpg", b"\xff\xd8 the party, twice")             # marked by hand, and only this one
    party = _real_file("S4a/Pics copy/party.jpg", b"\xff\xd8 the party, twice")
    with db.connect() as c:
        c.execute("UPDATE items SET sensitive = true WHERE id = %s", (marked,))
    _, kid = _hiding(cl, "Kid")
    # the page of the one it's shown doesn't give the other's name and folder away
    copies = lambda who: [i["path"] for i in who.get(f"/api/items/{party}").json()["copies"]]
    assert copies(kid) == [] and copies(cl) == ["S4a/Pics/party.jpg"]
    # it's told the folders have one file in common: that one goes. The party is nowhere else that it can see, so it stays
    pairs = lambda who: [(p["a"], p["b"], p["files"]) for p in who.get("/api/duplicates/folders").json()["pairs"]]
    assert pairs(kid) == [("S4a/Pics", "S4a/Pics copy", 1)] and pairs(cl) == [("S4a/Pics", "S4a/Pics copy", 2)]
    aside = lambda who, keep, remove: who.post("/api/duplicates/folders/resolve", json={"keep": keep, "remove": remove}).json()
    assert aside(kid, "S4a/Pics", "S4a/Pics copy") == {"moved": ["_to_delete/S4a/Pics copy/beach.jpg"], "failed": []}
    # the other way round, the hidden one isn't the account's to set aside, or to be told the name of
    assert aside(kid, "S4a/Pics copy", "S4a/Pics") == {"moved": [], "failed": []}
    assert aside(cl, "S4a/Pics", "S4a/Pics copy") == {"moved": ["_to_delete/S4a/Pics copy/party.jpg"], "failed": []}      # the owner is shown both


def test_similar_photos_and_album_covers_say_which_are_marked(cl):
    from onenas import db
    grp = _burst("S4a/Trip")
    plain, nude = grp["best"], next(p["id"] for p in grp["photos"] if p["id"] != grp["best"])
    with db.connect() as c:
        c.execute("UPDATE items SET sensitive = true WHERE id = %s", (nude,))
    # so that a page can blur them for an account that blurs sensitive pictures (the usual option)
    told = {p["id"]: p["sensitive"] for g in cl.get("/api/similar").json()["groups"] for p in g["photos"]}
    assert told == {p["id"]: p["id"] == nude for p in grp["photos"]}
    # an album's cover: its newest file, or the one chosen
    aid = cl.post("/api/albums", json={"name": "Trip", "items": [plain]}).json()["id"]
    card = lambda: [(a["cover"], a["cover_sensitive"]) for a in cl.get("/api/albums").json() if a["id"] == aid]
    assert card() == [(plain, False)]
    assert cl.put(f"/api/albums/{aid}", json={"add": [nude]}).json()["added"] == 1
    assert card() == [(nude, True)]
    assert cl.put(f"/api/albums/{aid}", json={"cover": plain}).status_code == 200
    assert card() == [(plain, False)]
    empty = cl.post("/api/albums", json={"name": "Nothing yet"}).json()["id"]
    assert [a["cover_sensitive"] for a in cl.get("/api/albums").json() if a["id"] == empty] == [False]
