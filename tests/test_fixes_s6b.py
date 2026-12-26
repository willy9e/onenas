"""Fixes to moving to a new NAS, accounts and the backup script: two accounts never get one private folder,
two backup files sent at once don't mix, a restore that was cut short says so, "They're here" works at
the 95% the page shows, folders that changed names among themselves keep their tags, saving an account signs
it out only when its rights changed, and the backup service says it's there all through a long job."""
import asyncio
import calendar
import json
import os
import shutil
import signal
import subprocess
import time

import pytest

from conftest import ROOT, TEST_PASSWORD, client, reset_db

OTHER = "Another-Strong-Pass-88"
NAS = "/tmp/nas2"
SCRIPT = os.path.join(ROOT, "backup", "backup.sh")


@pytest.fixture()
def cl():
    reset_db()
    for d in ("S6b", "Users"):
        shutil.rmtree(f"{NAS}/{d}", ignore_errors=True)
    os.makedirs(f"{NAS}/S6b", exist_ok=True)
    return client(addons=())


def _file(rel, body=b"x", **cols):
    from onenas import db
    os.makedirs(os.path.dirname(f"{NAS}/{rel}"), exist_ok=True)
    with open(f"{NAS}/{rel}", "wb") as f:
        f.write(body)
    cols = {"path": rel, "name": os.path.basename(rel), "status": "done", **cols}
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id", list(cols.values())).fetchone()["id"]


def _accounts(cl):
    return {a["name"]: a for a in cl.get("/api/accounts").json()}


def _signin(name, pw=OTHER):
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    r = t.post("/api/login", json={"name": name, "password": pw})
    assert r.status_code == 200, r.text
    return t


# ---------------------------------------------------------------- accounts
def test_two_accounts_never_get_one_private_folder(cl):
    from onenas import auth, db
    add = lambda name: cl.post("/api/accounts", json={"name": name, "password": OTHER})
    assert add("Ann").status_code == 200
    # a dot or a space at either end isn't part of the folder's name, so these would all be Users/Ann too
    for twin in ("Ann.", ".Ann", "Ann .", ". Ann", "ANN."):
        r = add(twin)
        assert r.status_code == 409 and "Users/Ann" in r.json()["detail"] and "Pick another name" in r.json()["detail"], (twin, r.text)
    assert add("J.R").status_code == 200 and add("J.R.").status_code == 409
    assert add("...").status_code == 200 and add("user").status_code == 409        # nothing but dots is Users/user
    assert add("Sam").status_code == 200 and add("Annie").status_code == 200        # a name that only begins alike is fine
    ids = {n: a["id"] for n, a in _accounts(cl).items()}
    assert set(ids) == {"Ann", "J.R", "...", "Sam", "Annie"}
    # a new name for an account is looked at the same way, and a refusal changes nothing
    r = cl.put(f"/api/accounts/{ids['Sam']}", json={"name": ".Ann", "role": "editor"})
    assert r.status_code == 409 and "Users/Ann" in r.json()["detail"]
    assert _accounts(cl)["Sam"]["role"] == "viewer" and os.path.isdir(f"{NAS}/Users/Sam")
    # the form sends the name along with every change: an account isn't in its own way
    assert cl.put(f"/api/accounts/{ids['Ann']}", json={"name": "Ann", "role": "editor", "folders": ""}).status_code == 200
    assert cl.put(f"/api/accounts/{ids['Sam']}", json={"name": "Sam."}).status_code == 200
    assert os.path.isdir(f"{NAS}/Users/Sam") and _accounts(cl)["Sam."]["id"] == ids["Sam"]

    # two that already share a folder, from before this was looked at: either can still be changed, and
    # giving one of them a name of its own leaves the folder, and what's in it, with the other
    with db.connect() as c:
        for name in ("Bo", "Bo."):
            c.execute("INSERT INTO users (name, pw_hash) VALUES (%s, %s)", (name, auth.hash_password(OTHER)))
    kept = _file("Users/Bo/diary.txt", b"bo's diary")
    ids = {n: a["id"] for n, a in _accounts(cl).items()}
    assert cl.put(f"/api/accounts/{ids['Bo.']}", json={"name": "Bo.", "role": "editor", "folders": ""}).status_code == 200
    assert cl.put(f"/api/accounts/{ids['Bo.']}", json={"name": ".Bo"}).status_code == 409
    assert cl.put(f"/api/accounts/{ids['Bo.']}", json={"name": "Zed"}).status_code == 200
    assert open(f"{NAS}/Users/Bo/diary.txt", "rb").read() == b"bo's diary" and os.listdir(f"{NAS}/Users/Zed") == []
    with db.connect() as c:
        assert c.execute("SELECT path FROM items WHERE id = %s", (kept,)).fetchone()["path"] == "Users/Bo/diary.txt"


def _path_of(iid):
    from onenas import db
    with db.connect() as c:
        return c.execute("SELECT path FROM items WHERE id = %s", (iid,)).fetchone()["path"]


def test_a_folder_that_only_looks_shared_goes_along_with_a_new_name(cl):
    from onenas import auth, db
    with db.connect() as c:                            # from before names were looked at
        for name in ("Ann.", "ann"):
            c.execute("INSERT INTO users (name, pw_hash) VALUES (%s, %s)", (name, auth.hash_password(OTHER)))
    for d in ("Ann", "ann"):
        os.makedirs(f"{NAS}/Users/{d}", exist_ok=True)
    hers = _file("Users/ann/diary.txt", b"ann's diary")
    # two folders on most NASes, so hers goes along; one on a disk that doesn't tell Ann from ann, and then it stays with the other
    now = "Users/ann" if os.path.samefile(f"{NAS}/Users/Ann", f"{NAS}/Users/ann") else "Users/Zoe"
    assert cl.put(f"/api/accounts/{_accounts(cl)['ann']['id']}", json={"name": "Zoe"}).status_code == 200
    assert open(f"{NAS}/{now}/diary.txt", "rb").read() == b"ann's diary" and _path_of(hers) == f"{now}/diary.txt"
    assert os.path.isdir(f"{NAS}/Users/Ann") and os.path.isdir(f"{NAS}/Users/Zoe")


def test_a_name_spelled_another_way_keeps_its_files(cl):
    # on a disk that doesn't tell kim from Kim, the folder with the new spelling "is there already": it's hers
    assert cl.post("/api/accounts", json={"name": "kim", "password": OTHER}).status_code == 200
    hers = _file("Users/kim/list.txt", b"milk")
    assert cl.put(f"/api/accounts/{_accounts(cl)['kim']['id']}", json={"name": "Kim"}).status_code == 200
    assert os.listdir(f"{NAS}/Users") == ["Kim"] and _path_of(hers) == "Users/Kim/list.txt"
    kim = _signin("Kim")
    assert kim.get("/api/me").json()["home"] == "Users/Kim" and kim.get(f"/api/items/{hers}").status_code == 200
    # and a name that is written otherwise but would have the same folder is told so, not that it's taken
    assert cl.post("/api/accounts", json={"name": "Strauß", "password": OTHER}).status_code == 200
    r = cl.post("/api/accounts", json={"name": "Strauss", "password": OTHER})
    assert r.status_code == 409 and "Users/Strauß" in r.json()["detail"], r.text


def test_saving_an_account_signs_it_out_only_when_its_rights_changed(cl):
    assert cl.post("/api/accounts", json={"name": "Mom", "password": OTHER, "role": "viewer"}).status_code == 200
    mid = _accounts(cl)["Mom"]["id"]
    save = lambda **body: cl.put(f"/api/accounts/{mid}", json=body).status_code
    mom = _signin("Mom")
    # the form sends the name, what they can do and the folders with every Save, changed or not
    assert save(name="Mom", role="viewer", folders="") == 200 and mom.get("/api/me").status_code == 200
    assert save(name="Mom", role="viewer", folders=[], disabled=False) == 200 and mom.get("/api/me").status_code == 200
    assert save(name="Mum", role="viewer", folders="") == 200
    assert mom.get("/api/me").json().items() >= {"name": "Mum", "role": "viewer", "folders": [], "owner": False, "home": "Users/Mum"}.items()    # hers at once
    # what they can do, the folders, the password, or being turned off: each of those still signs them out
    assert save(name="Mum", role="editor", folders="") == 200 and mom.get("/api/me").status_code == 401
    mom = _signin("Mum")
    assert save(folders="S6b/Family\nS6b/Trips") == 200 and mom.get("/api/me").status_code == 401
    mom = _signin("Mum")
    assert save(name="Mum", role="editor", folders=["S6b/Trips", "S6b/Family"]) == 200          # the same two, the other way round
    assert mom.get("/api/me").json()["folders"] == ["S6b/Trips", "S6b/Family"]
    assert save(folders="S6b/Family") == 200 and mom.get("/api/me").status_code == 401
    mom = _signin("Mum")
    assert save(password="Brand-New-Pass-99") == 200 and mom.get("/api/me").status_code == 401
    mom = _signin("Mum", "Brand-New-Pass-99")
    assert save(name="Mum", role="editor", folders="S6b/Family", disabled=True) == 200 and mom.get("/api/me").status_code == 401
    assert save(disabled=False) == 200 and mom.get("/api/me").status_code == 401                # turned on again: a new sign-in, not the old one
    assert _signin("Mum", "Brand-New-Pass-99").get("/api/me").status_code == 200


def test_a_folder_with_a_comma_in_its_name_stays_one(cl):
    for d in ("Smith, John", "John", "Trips"):
        os.makedirs(f"{NAS}/S6b/{d}")
    # as the iPhone app makes it, and then saved on the web with nothing changed: the form sends one folder on each line
    assert cl.post("/api/accounts", json={"name": "Jo", "password": OTHER, "role": "viewer", "folders": ["S6b/Smith, John"]}).status_code == 200
    jid, jo = _accounts(cl)["Jo"]["id"], _signin("Jo")
    save = lambda folders: cl.put(f"/api/accounts/{jid}", json={"name": "Jo", "role": "viewer", "folders": folders}).json()["folders"]
    assert save("S6b/Smith, John") == ["S6b/Smith, John"]
    assert jo.get("/api/me").json()["folders"] == ["S6b/Smith, John"]                  # still signed in, and not let into John
    assert save("S6b/Trips\n S6b/Smith, John/ \n") == ["S6b/Trips", "S6b/Smith, John"]
    # a comma between two folders goes as it always did
    assert save("S6b/Trips, S6b/John") == ["S6b/Trips", "S6b/John"] and save("") == []


# ---------------------------------------------------------------- moving to a new NAS
class _Sent:
    """Stands in for the request of PUT /api/move/upload: the file comes in pieces, and after the first
    one the sender can be kept waiting (the test client hands a whole body over at once)."""

    def __init__(self, *pieces, wait=None):
        self.pieces, self.wait = pieces, wait

    async def stream(self):
        for i, piece in enumerate(self.pieces):
            if i and self.wait:
                await self.wait.wait()
            yield piece


def _refused(e):
    return e.value.status_code, e.value.detail


def test_two_backup_files_at_once_dont_mix(cl, monkeypatch, tmp_path):
    from fastapi import HTTPException
    from onenas import backups, movein
    monkeypatch.setattr(backups, "STATE_DIR", str(tmp_path))
    kept = tmp_path / "restore" / "upload.dump"
    parts = lambda: [p.name for p in (tmp_path / "restore").iterdir() if p.name != "upload.dump"]

    async def side_by_side():
        go = asyncio.Event()
        first = asyncio.create_task(movein.upload(_Sent(b"PGDMP aaaa", b"-tail", wait=go)))
        await asyncio.sleep(0.1)                       # its first piece is written, and it waits for the rest
        for body in (b"PGDMP bbbb", b"hello"):         # the same file picked again, or another device; and one that would be refused anyway
            with pytest.raises(HTTPException) as e:
                await movein.upload(_Sent(body))
            assert _refused(e) == (409, "A backup file is already being sent to this NAS. Wait for it to finish."), body
        assert not kept.exists() and len(parts()) == 1
        go.set()
        return await first
    assert asyncio.run(side_by_side()) == {"ok": True, "bytes": 15}
    assert kept.read_bytes() == b"PGDMP aaaa-tail" and parts() == []
    # one after the other goes as before, whether the one before it was taken or not
    assert cl.put("/api/move/upload", content=b"hello").status_code == 400
    assert cl.put("/api/move/upload", content=b"PGDMP cccc").json() == {"ok": True, "bytes": 10}
    assert kept.read_bytes() == b"PGDMP cccc" and parts() == []


def test_a_sender_that_went_away_doesnt_hold_the_place(cl, monkeypatch, tmp_path):
    from fastapi import HTTPException
    from onenas import backups, movein
    monkeypatch.setattr(backups, "STATE_DIR", str(tmp_path))
    os.makedirs(tmp_path / "restore")
    for left in (".upload.part", ".upload-dead1.part"):       # from a send that never ended, before a restart
        (tmp_path / "restore" / left).write_bytes(b"PGDMP half of")
    kept = tmp_path / "restore" / "upload.dump"
    parts = lambda: [p.name for p in (tmp_path / "restore").iterdir() if p.name != "upload.dump"]

    async def one_goes_quiet():
        go = asyncio.Event()
        first = asyncio.create_task(movein.upload(_Sent(b"PGDMP aaaa", b"-tail", wait=go)))
        await asyncio.sleep(0.1)
        assert len(parts()) == 1                       # what the dead ones left is cleared away
        movein._arriving["at"] -= movein.QUIET + 1     # a phone that left the network: nothing for half a minute
        assert await movein.upload(_Sent(b"PGDMP bbbb")) == {"ok": True, "bytes": 10}
        go.set()                                       # and then it comes back with the rest
        with pytest.raises(HTTPException) as e:
            await first
        assert e.value.status_code == 409 and "send it again" in e.value.detail
    asyncio.run(one_goes_quiet())
    assert kept.read_bytes() == b"PGDMP bbbb" and parts() == []
    assert cl.put("/api/move/upload", content=b"PGDMP cccc").json() == {"ok": True, "bytes": 10}


def test_at_a_shown_95_percent_the_files_are_here(cl, monkeypatch):
    from onenas import db, movein
    with db.connect() as c:
        db.set_state(c, "move_waiting", "1")
    # 94.7% of the files are found: the page is told 95, shows "They're here: start scanning", and that has to work
    monkeypatch.setattr(movein, "_folders", lambda conn: [{"folder": "A", "files": 947, "found": 100}, {"folder": "B", "files": 53, "found": 0}])
    assert cl.get("/api/move").json()["found"] == 95
    assert cl.post("/api/move/ready", json={"anyway": False}).json() == {"ok": True}
    with db.connect() as c:
        assert not movein.waiting(c) and db.get_state(c, "scan_requested") == "1"
        db.set_state(c, "move_waiting", "1")
    # a little less shows as 94, and is turned down with that same figure until it's told "anyway"
    monkeypatch.setattr(movein, "_folders", lambda conn: [{"folder": "A", "files": 943, "found": 100}, {"folder": "B", "files": 57, "found": 0}])
    assert cl.get("/api/move").json()["found"] == 94
    r = cl.post("/api/move/ready", json={})
    assert r.status_code == 409 and r.json()["detail"].startswith("Only about 94% of the files are here so far.")
    with db.connect() as c:
        assert movein.waiting(c)
    assert cl.post("/api/move/ready", json={"anyway": True}).json() == {"ok": True}
    # an index with no files in it has nothing to forget
    with db.connect() as c:
        db.set_state(c, "move_waiting", "1")
    monkeypatch.setattr(movein, "_folders", lambda conn: [])
    assert cl.get("/api/move").json()["found"] == 0 and cl.post("/api/move/ready", json={}).json() == {"ok": True}


def _restored(*rows):
    """The index as a backup brought it (path and one tag each), waiting to hear that the files are here."""
    from onenas import db
    with db.connect() as c:
        c.execute("DELETE FROM items")
        for path, tag in rows:
            c.execute("INSERT INTO items (path, name, tags, status) VALUES (%s, %s, %s, 'done')", (path, path.rsplit("/", 1)[1], [tag]))
        db.set_state(c, "move_waiting", "1")
        return {r["path"]: r["id"] for r in c.execute("SELECT id, path FROM items").fetchall()}


def _on_disk(*rels):
    for rel in rels:
        os.makedirs(os.path.dirname(f"{NAS}/{rel}"), exist_ok=True)
        with open(f"{NAS}/{rel}", "wb") as f:
            f.write(b"x")


def _index():
    from onenas import db
    with db.connect() as c:
        return {r["path"]: (r["id"], r["tags"]) for r in c.execute("SELECT id, path, tags FROM items").fetchall()}


def test_folders_that_changed_places_keep_their_tags(cl):
    from onenas import db, scanner
    # the backup knew P1 and P2; on this NAS each is where the other was, and both hold a file of the same name
    ids = _restored(("S6b/P1/a.txt", "one"), ("S6b/P1/same.txt", "one"), ("S6b/P2/b.txt", "two"), ("S6b/P2/same.txt", "two"))
    _on_disk("S6b/P2/a.txt", "S6b/P2/same.txt", "S6b/P1/b.txt", "S6b/P1/same.txt")
    swap = [{"from": "S6b/P1", "to": "S6b/P2"}, {"from": "S6b/P2", "to": "S6b/P1"}]
    r = cl.post("/api/move/folder", json={"pairs": swap})
    assert r.status_code == 200 and r.json() == {"folders": [{"folder": "S6b", "files": 4, "found": 100}]}, r.text
    want = {"S6b/P2/a.txt": (ids["S6b/P1/a.txt"], ["one"]), "S6b/P2/same.txt": (ids["S6b/P1/same.txt"], ["one"]),
            "S6b/P1/b.txt": (ids["S6b/P2/b.txt"], ["two"]), "S6b/P1/same.txt": (ids["S6b/P2/same.txt"], ["two"])}
    assert _index() == want
    with db.connect() as c:                            # and the scan that follows forgets none of them
        scanner.scan(c, "S6b")
    assert _index() == want
    assert sorted(a["detail"] for a in cl.get("/api/activity?q=After a restore").json()["rows"]) == [
        "After a restore: S6b/P1 is now S6b/P2", "After a restore: S6b/P2 is now S6b/P1"]


def test_a_chain_of_new_names_is_right_in_any_order(cl):
    # Photos is now Pictures, and what was Pictures is now Old pictures
    files = (("S6b/Photos/a.jpg", "mine"), ("S6b/Photos/both.jpg", "mine"), ("S6b/Pictures/b.jpg", "theirs"), ("S6b/Pictures/both.jpg", "theirs"))
    chain = [{"from": "S6b/Photos", "to": "S6b/Pictures"}, {"from": "S6b/Pictures", "to": "S6b/Old pictures"}]
    _on_disk("S6b/Pictures/a.jpg", "S6b/Pictures/both.jpg", "S6b/Old pictures/b.jpg", "S6b/Old pictures/both.jpg")
    for order in (chain, chain[::-1]):
        ids = _restored(*files)
        assert cl.post("/api/move/folder", json={"pairs": order}).status_code == 200
        assert _index() == {"S6b/Pictures/a.jpg": (ids["S6b/Photos/a.jpg"], ["mine"]), "S6b/Pictures/both.jpg": (ids["S6b/Photos/both.jpg"], ["mine"]),
                            "S6b/Old pictures/b.jpg": (ids["S6b/Pictures/b.jpg"], ["theirs"]), "S6b/Old pictures/both.jpg": (ids["S6b/Pictures/both.jpg"], ["theirs"])}
    # a list that can't be meant changes nothing, however much of it is right
    ids = _restored(*files)
    before = _index()
    for bad, why in (([chain[0], {"from": "S6b/Photos", "to": "S6b/Old pictures"}], "two places"),
                     ([chain[0], {"from": "S6b/Photos/2020", "to": "S6b/Old pictures"}], "inside"),
                     ([chain[0], {"from": "S6b/Pictures", "to": "S6b/Nowhere"}], "no folder S6b/Nowhere"),
                     ([chain[0], {"from": "S6b/Pictures", "to": "S6b/Pictures"}], "where it is now"),
                     ([chain[0], "S6b/Pictures"], "where it is now"), ([], "where it is now"), ("S6b/Photos", "where it is now")):
        r = cl.post("/api/move/folder", json={"pairs": bad})
        assert r.status_code == 400 and why in r.json()["detail"], (bad, r.text)
        assert _index() == before
    # one folder told by itself, as the iPhone app tells them, goes as it always did: what's already at the new place stays
    r = cl.post("/api/move/folder", json={"from": "S6b/Photos", "to": "S6b/Pictures"})
    assert r.status_code == 200 and _index() == {"S6b/Pictures/a.jpg": (ids["S6b/Photos/a.jpg"], ["mine"]), "S6b/Pictures/b.jpg": (ids["S6b/Pictures/b.jpg"], ["theirs"]),
                                                  "S6b/Pictures/both.jpg": (ids["S6b/Pictures/both.jpg"], ["theirs"])}


SWAP = ((("S6b/P1/a.txt", "one"), ("S6b/P1/same.txt", "one"), ("S6b/P2/b.txt", "two"), ("S6b/P2/same.txt", "two")),
        ("S6b/P2/a.txt", "S6b/P2/same.txt", "S6b/P1/b.txt", "S6b/P1/same.txt"),
        [{"from": "S6b/P1", "to": "S6b/P2"}, {"from": "S6b/P2", "to": "S6b/P1"}])
CHAIN = ((("S6b/Photos/a.jpg", "mine"), ("S6b/Photos/both.jpg", "mine"), ("S6b/Pictures/b.jpg", "theirs"), ("S6b/Pictures/both.jpg", "theirs")),
         ("S6b/Pictures/a.jpg", "S6b/Pictures/both.jpg", "S6b/Old pictures/b.jpg", "S6b/Old pictures/both.jpg"),
         [{"from": "S6b/Photos", "to": "S6b/Pictures"}, {"from": "S6b/Pictures", "to": "S6b/Old pictures"}])

COPYING = (tuple((f"S6b/{d}/{d}-{n}.txt", tag) for d, tag in (("P1", "one"), ("P2", "two")) for n in range(10)),      # a third of it is here so far
           tuple(f"S6b/{at}/{d}-{n}.txt" for d, at in (("P1", "P2"), ("P2", "P1")) for n in range(3)), SWAP[2])


@pytest.mark.parametrize("files, here, pairs", [SWAP, CHAIN, COPYING], ids=["changed places", "a chain", "still copying"])
def test_folders_told_again_are_not_moved_again(cl, files, here, pairs):
    _restored(*files)
    _on_disk(*here)
    tell = lambda **body: cl.post("/api/move/folder", json=body)
    assert tell(pairs=pairs).status_code == 200
    right = _index()
    # the answer got lost on the way, or the list is still open on another device: the same is told a second time
    r = tell(pairs=pairs)
    assert r.status_code == 409 and "nothing was changed" in r.json()["detail"] and "S6b/P" in r.json()["detail"], r.text
    assert _index() == right
    if here is not COPYING[1]:                         # one of them by itself, as the iPhone app tells them
        assert tell(**pairs[-1]).status_code == 409 and _index() == right
    if pairs is CHAIN[2]:                              # and one that nothing came in the place of: there's nothing to move any more
        assert tell(**pairs[0]).status_code == 200 and _index() == right


def test_folders_told_twice_at_once_are_moved_once(cl, monkeypatch):
    import threading
    from fastapi.testclient import TestClient
    from onenas import api, organize
    moving = organize.move_rows
    monkeypatch.setattr(organize, "move_rows", lambda *a: (moving(*a), time.sleep(0.2))[0])      # a big index takes its time
    for rows, here, pairs in (SWAP, CHAIN):
        shutil.rmtree(f"{NAS}/S6b")
        ids = _restored(*rows)
        _on_disk(*here)
        start, said = threading.Barrier(2), []

        def press():                                   # "They're here", pressed twice
            t = TestClient(api.app, cookies=dict(cl.cookies))
            start.wait()
            said.append(t.post("/api/move/folder", json={"pairs": pairs}).status_code)
        both = [threading.Thread(target=press) for _ in range(2)]
        for t in both:
            t.start()
        for t in both:
            t.join()
        assert sorted(said) == [200, 409]
        to = {p["from"]: p["to"] for p in pairs}
        assert _index() == {f"{to[os.path.dirname(path)]}/{os.path.basename(path)}": (ids[path], [tag]) for path, tag in rows}


def test_a_folder_can_be_told_until_its_files_are_there(cl):
    # some of what the backup had in Photos is in Photos here, and more of it is in Pictures: that's where it is now
    files = [(f"S6b/Photos/{n}.jpg", "mine") for n in range(10)]
    _restored(*files)
    _on_disk("S6b/Pictures/x.jpg", *(f"S6b/Photos/{n}.jpg" for n in range(6)), *(f"S6b/Pictures/{n}.jpg" for n in range(8)))
    assert cl.post("/api/move/folder", json={"from": "S6b/Photos", "to": "S6b/Pictures"}).status_code == 200
    assert set(_index()) == {f"S6b/Pictures/{n}.jpg" for n in range(10)}
    # one whose files haven't been copied yet, neither here nor there: what the person says goes, and can be put right
    _restored(*files)
    shutil.rmtree(f"{NAS}/S6b")
    os.makedirs(f"{NAS}/S6b/Pictures"); os.makedirs(f"{NAS}/S6b/Fotos")
    assert cl.post("/api/move/folder", json={"from": "S6b/Photos", "to": "S6b/Pictures"}).status_code == 200
    assert cl.post("/api/move/folder", json={"from": "S6b/Pictures", "to": "S6b/Fotos"}).status_code == 200
    assert set(_index()) == {f"S6b/Fotos/{n}.jpg" for n in range(10)}


# ---------------------------------------------------------------- the backup service (backup/backup.sh)
def _service(tmp_path, **kw):
    """What the backup service is started with, here: a made-up pg_dump, its folders under tmp_path, one turn."""
    bin_ = tmp_path / "bin"; bin_.mkdir(exist_ok=True)
    (bin_ / "pg_dump").write_text('#!/bin/sh\nwhile [ $# -gt 0 ]; do [ "$1" = -f ] && { echo dump > "$2"; }; shift; done\n')
    (bin_ / "pg_dump").chmod(0o755)
    (tmp_path / "st").mkdir(exist_ok=True)
    return _service_env(tmp_path, **kw)


def _service_env(tmp_path, **kw):
    return {**os.environ, "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "OUT": str(tmp_path / "out"), "ST": str(tmp_path / "st"),
            "ENVF": "/nonexistent", "ONCE": "1", "BACKUP_HOUR": "0", "BACKUP_VERIFY_DAYS": "0", **kw}


def _starts(env):
    subprocess.run(["sh", SCRIPT], env=env, check=True, timeout=30)
    try:
        return json.load(open(os.path.join(env["ST"], "restore-status.json")))
    except FileNotFoundError:
        return None


def test_a_restore_cut_short_says_so_when_the_service_starts(tmp_path):
    env, st = _service(tmp_path), tmp_path / "st" / "restore-status.json"
    assert _starts(env) is None                                    # nothing was being restored: nothing to say
    # as the page leaves it while it waits, and as the service writes it while it restores
    for left in (json.dumps({"state": "running", "message": "Waiting for the backup service", "items": 0}),
                 '{"state":"running","message":"Restoring next to what\'s here now","items":0,"at":"2026-12-01T03:00:00Z"}'):
        st.write_text(left)
        now = _starts(env)
        assert now["state"] == "failed" and "interrupted" in now["message"] and "nothing was changed" in now["message"], now
        assert now["items"] == 0 and now["at"].endswith("Z")
    # it stopped while the two were changing places: whether they did can't be told from here
    for moving in ("Changing places", "Putting back what was here before"):
        st.write_text('{"state":"running","message":"%s","items":3,"at":"2026-12-01T03:00:00Z"}' % moving)
        now = _starts(env)
        assert now["state"] == "failed" and "interrupted" in now["message"] and "nothing was changed" not in now["message"], now
        # started again when it's in place already, it would throw away what was kept from before it
        assert ("If OneNAS asks here whether your files are on this NAS, the backup is in place. If not, start it again." in now["message"]) == (moving == "Changing places")
    # one that ended is left as it is
    for ended in ("done", "failed", "swapped"):
        st.write_text('{"state":"%s","message":"Restored","items":3,"at":"2026-12-01T03:00:00Z"}' % ended)
        assert _starts(env) == {"state": ended, "message": "Restored", "items": 3, "at": "2026-12-01T03:00:00Z"}
    # asked for and not begun isn't cut short: the first turn takes it, and what it says stands
    st.write_text(json.dumps({"state": "running", "message": "Waiting for the backup service", "items": 0}))
    (tmp_path / "st" / "restore-request").write_text("onenas-2026-01-01_0300.dump")
    now = _starts(dict(env, PGDATABASE="x"))
    assert now["state"] == "failed" and now["message"] == "The backup file isn't there." and not (tmp_path / "st" / "restore-request").exists()


def test_after_a_restore_was_cut_short_it_can_be_started_again(cl, monkeypatch, tmp_path):
    from onenas import backups
    env = _service(tmp_path)
    monkeypatch.setattr(backups, "STATE_DIR", env["ST"])
    monkeypatch.setattr(backups, "BACKUP_DIR", env["OUT"])
    st = tmp_path / "st" / "restore-status.json"
    assert cl.put("/api/move/upload", content=b"PGDMP all of it").json()["ok"]
    (tmp_path / "st" / "backup-alive").write_text(str(int(time.time())))
    ask = lambda: cl.post("/api/move/restore", json={"file": "upload", "password": TEST_PASSWORD})
    assert ask().json() == {"ok": True}
    was = json.loads(st.read_text())
    assert was["state"] == "running" and abs(time.time() - calendar.timegm(time.strptime(was["at"], "%Y-%m-%dT%H:%M:%SZ"))) < 60
    (tmp_path / "st" / "restore-request").unlink()                 # the service took it, and then the NAS restarted
    assert ask().status_code == 409 and cl.get("/api/move").json()["status"]["state"] == "running"
    assert _starts(env)["state"] == "failed"
    now = cl.get("/api/move").json()
    assert now["online"] and now["status"]["state"] == "failed" and "interrupted" in now["status"]["message"]
    # what the service writes isn't the pages' to write over when they run as another user: they put a new file in its place
    st.chmod(0o444)
    assert ask().json() == {"ok": True} and (tmp_path / "st" / "restore-request").read_text() == "upload"
    assert json.loads(st.read_text())["state"] == "running" and not list((tmp_path / "st").glob("restore-status.json.*"))


def test_a_backup_cut_short_says_so_and_can_be_made_again(cl, monkeypatch, tmp_path):
    from onenas import backups
    env, st = _service(tmp_path), tmp_path / "st"
    monkeypatch.setattr(backups, "STATE_DIR", env["ST"])
    monkeypatch.setattr(backups, "BACKUP_DIR", env["OUT"])
    # "Back up now" was pressed in the afternoon, with last night's backup made, and the NAS restarted in the middle of it
    st.joinpath("backup-last-day").write_text(time.strftime("%Y-%m-%d"))
    st.joinpath("backup-alive").write_text(str(int(time.time())))
    st.joinpath("backup-status.json").write_text('{"state":"running","message":"Backing up","file":"","bytes":0,"at":"2026-12-01T15:00:00Z"}')
    assert cl.post("/api/backups/run").status_code == 409
    _starts(env)
    now = cl.get("/api/backups").json()["status"]
    assert now["state"] == "failed" and "interrupted" in now["message"], now
    assert cl.post("/api/backups/run").json() == {"ok": True}
    _starts(env)
    assert cl.get("/api/backups").json()["status"]["state"] == "done"
    # one that ended is left as it is
    was = st.joinpath("backup-status.json").read_text()
    _starts(env)
    assert st.joinpath("backup-status.json").read_text() == was


def test_pages_that_run_as_another_user_can_read_what_the_service_says(tmp_path):
    # with PUID set only the service runs as root, and what it made was its own alone: the page said it wasn't running
    env, st, out = _service(tmp_path), tmp_path / "st", tmp_path / "out"
    mode = lambda p: oct(os.stat(p).st_mode & 0o777)
    (st / "verify-request").write_text("")
    st.joinpath("backup-last-day").write_text(time.strftime("%Y-%m-%d"))
    _starts(env)                                       # its first turn on a new NAS, with a check asked for
    st.joinpath("backup-last-day").unlink()
    _starts(env)                                       # and one with a backup
    assert {n: mode(st / n) for n in ("backup-alive", "backup-status.json", "backup-verify.json")} == {
        "backup-alive": "0o644", "backup-status.json": "0o644", "backup-verify.json": "0o644"}
    assert list(out.iterdir()) and {mode(p) for p in out.iterdir()} == {"0o600"}        # the backups themselves stay closed: they hold every key


def _until(happened, secs=20):
    end = time.time() + secs
    while not happened():
        assert time.time() < end, "waited for it too long"
        time.sleep(0.1)


def test_the_service_says_its_there_all_through_a_long_job(tmp_path):
    st = tmp_path / "st"

    def said():
        while True:
            try:
                return int((st / "backup-alive").read_text())
            except ValueError:                                     # caught just as it's written
                pass
    running = lambda: (st / "backup-status.json").exists() and '"state":"running"' in (st / "backup-status.json").read_text()
    # one turn (as every other test runs it) says so once, and leaves nothing running behind it: that would keep these pipes open
    subprocess.run(["sh", SCRIPT], env=_service(tmp_path), check=True, timeout=10, capture_output=True)
    assert abs(time.time() - said()) < 60
    # the service as it runs on a NAS, with a backup that takes its time, as one of a big index does
    (st / "backup-last-day").unlink()
    (st / "backup-status.json").unlink()
    (tmp_path / "bin" / "pg_dump").write_text("#!/bin/sh\nexec sleep 60\n")
    p = subprocess.Popen(["sh", SCRIPT], env=_service_env(tmp_path, ALIVE_EVERY="1", ONCE=""), start_new_session=True)
    try:
        _until(running)
        began = said()
        _until(lambda: said() > began)                              # it was said when the turn began, and not again until the backup ended
        assert running() and p.poll() is None
        # and once the service is gone, nothing goes on saying that it's there
        os.kill(p.pid, signal.SIGKILL)
        p.wait()
        time.sleep(2.5)
        last = said()
        time.sleep(2.5)
        assert said() == last
    finally:
        try:
            os.killpg(p.pid, signal.SIGKILL)                        # the made-up pg_dump, and anything else it started
        except ProcessLookupError:
            pass
        p.wait()
