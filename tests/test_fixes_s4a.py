"""Fixes to earlier versions, Similar photos, Duplicates and the clean-up: what they send to the
Trash or write over a file, and what they show to an account that hides sensitive pictures."""
import os
import shutil
from datetime import datetime, timezone

import pytest

from conftest import client, reset_db

OTHER = "Another-Strong-Pass-88"


@pytest.fixture()
def cl():
    reset_db()
    from onenas import config
    for base in (config.DATA_ROOT, os.path.join(config.DATA_ROOT, "_to_delete")):
        for n in os.listdir(base) if os.path.isdir(base) else []:
            if n.startswith(("S4a", "Users")):
                shutil.rmtree(os.path.join(base, n), ignore_errors=True)
    shutil.rmtree(os.path.join(config.DATA_ROOT, ".onenas-versions"), ignore_errors=True)
    return client(addons=())


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _real_file(rel, body):
    """A file on disk and in the index as the scanner and reader would leave it."""
    from onenas import db, extract
    full = _full(rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(body)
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


def test_similar_photos_keeper_has_to_be_one_the_account_sees(cl):
    from onenas import config
    grp = _burst(f"{config.HOMES_FOLDER}/Dad/Trip")
    others = [p["id"] for p in grp["photos"] if p["id"] != grp["best"]]
    for name in ("Mom", "Dad"):
        assert cl.post("/api/accounts", json={"name": name, "password": OTHER, "role": "editor"}).status_code == 200
    # Mom can't find out through this whether a photo in Dad's own folder is there
    assert _signin("Mom").post("/api/similar/keep", json={"keep": grp["best"], "remove": []}).status_code == 404
    assert _signin("Dad").post("/api/similar/keep", json={"keep": grp["best"], "remove": others}).json()["trashed"] == 2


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
    inst = _real_file("S4a/Clean/setup.exe", b"MZ installer")
    trash = lambda *ids: cl.post("/api/cleanup/trash", json={"ids": list(ids)}).json()
    # the copy the plan keeps was deleted over the share since the last scan: the other one is all there is
    os.unlink(_full("S4a/Clean/song.mp3"))
    r = trash(b, inst)
    assert r["trashed"] == 1 and len(r["errors"]) == 1 and r["errors"][0].startswith("S4a/Clean/copy/song.mp3: ")
    assert os.path.isfile(_full("S4a/Clean/copy/song.mp3")) and _trashed("S4a/Clean") == ["setup.exe"]
    # both ticked (as old files, say): they go as asked
    a = _real_file("S4a/Clean/song.mp3", b"same bytes")
    assert trash(a, b)["trashed"] == 2

    # photos that are alike: the others go only while one that stays is there
    grp = _burst("S4a/Trip")
    best = next(p for p in grp["photos"] if p["id"] == grp["best"])
    others = [p for p in grp["photos"] if p["id"] != grp["best"]]
    os.unlink(_full(best["path"]))
    r = trash(*[p["id"] for p in others])
    assert r["trashed"] == 0 and len(r["errors"]) == 2 and all(os.path.isfile(_full(p["path"])) for p in others)
    # with one of them left unticked, that one stays and the other can go
    assert trash(others[0]["id"])["trashed"] == 1 and os.path.isfile(_full(others[1]["path"]))
