"""Fixes to search, its filters, Browse and the folder list behind "Move to…"."""
import os
import shutil

import pytest

from conftest import client, reset_db

OTHER = "Another-Strong-Pass-88"


def _sweep():
    """What these tests put under the data folder (and the home folders other tests left there)."""
    from onenas import config
    for n in os.listdir(config.DATA_ROOT) if os.path.isdir(config.DATA_ROOT) else []:
        if n.startswith(("S3a", "Users")):
            shutil.rmtree(os.path.join(config.DATA_ROOT, n), ignore_errors=True)


@pytest.fixture()
def cl():
    reset_db()
    _sweep()
    yield client(addons=())
    _sweep()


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


def _folder(rel):
    from onenas import config
    os.makedirs(os.path.join(config.DATA_ROOT, rel), exist_ok=True)


def _signin(name):
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


# ---------------------------------------------------------------- the folder list ("Move to…", the folder boxes)
def test_folder_list_leaves_out_other_homes_and_locked_folders(cl):
    from onenas import config
    assert cl.post("/api/accounts", json={"name": "Mom", "password": OTHER, "role": "editor"}).status_code == 200
    assert cl.post("/api/accounts", json={"name": "Dad", "password": OTHER, "role": "viewer"}).status_code == 200
    dad_id = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Dad")
    homes = config.HOMES_FOLDER
    _file(f"{homes}/Mom/Recipes/pie.txt")
    _file(f"{homes}/Mom/Diary/2026/day.txt")
    _file("S3a/Docs/a.txt")
    _file("S3a/Vault/Inner/x.txt")
    _file("S3a/Open/y.txt")
    everything = cl.get("/api/folders?depth=4").json()
    assert {f"{homes}/Mom", f"{homes}/Mom/Diary", f"{homes}/Mom/Diary/2026", f"{homes}/Dad", "S3a/Vault/Inner"} <= set(everything)   # the owner sees every folder

    # somebody else's home folder: not its name, nor anything in it
    mom, dad = _signin("Mom"), _signin("Dad")
    got = dad.get("/api/folders?depth=4").json()
    assert {"S3a", "S3a/Docs", homes, f"{homes}/Dad"} <= set(got)
    assert not [p for p in got if p.startswith(f"{homes}/Mom")], got
    assert f"{homes}/Mom/Diary" in mom.get("/api/folders?depth=4").json()          # her own
    # …but a folder she shared with him is one he can pick, and only that one
    assert mom.post("/api/shared/folders", json={"path": f"{homes}/Mom/Recipes", "users": [dad_id]}).status_code == 200
    got = _signin("Dad").get("/api/folders?depth=4").json()
    assert [p for p in got if p.startswith(f"{homes}/Mom")] == [f"{homes}/Mom/Recipes"], got

    # a locked folder: nobody's list names it or what's inside, the owner's neither (it takes the password)
    assert cl.post("/api/locked", json={"path": "S3a/Vault"}).status_code == 200
    for who in (cl, mom, _signin("Dad")):
        got = who.get("/api/folders?depth=4").json()
        assert "S3a/Open" in got and not [p for p in got if p.startswith("S3a/Vault")], got
    assert [f["name"] for f in cl.get("/api/browse?path=S3a").json()["folders"] if f["locked"]] == ["Vault"]    # Browse still shows the owner its lock


def test_folder_list_agrees_with_browse_about_the_nas_own_places(cl, monkeypatch):
    """What Browse never shows isn't offered either: the NAS's own folders at the top of a drive, and the
    main folder where it turns up again inside one (its locked and private folders would be named there)."""
    import json
    from onenas import db, storage
    for rel in ("S3aVol/Shared/Docs", "S3aVol/@kvm/vm1", "S3aVol/@home/me/Private"):
        _folder(rel)
    monkeypatch.setattr(storage, "configured", lambda conn: [{"path": "/volume9", "name": "S3aVol"}])
    with db.connect() as c:
        db.set_state(c, "main_twice", json.dumps(["S3aVol/@home/me"]))
    got = [p for p in cl.get("/api/folders?depth=4").json() if p.startswith("S3aVol")]
    assert got == ["S3aVol", "S3aVol/@home", "S3aVol/Shared", "S3aVol/Shared/Docs"], got
    assert {f["name"] for f in cl.get("/api/browse?path=S3aVol&hidden=1").json()["folders"]} == {"@home", "Shared"}


def test_folder_list_keeps_the_folders_nearest_the_top(cl):
    """More folders than the list holds: it used to stop partway through the alphabet, and whole top
    folders were missing. Now the deepest are the ones left out."""
    from onenas import config
    for i in range(30):
        for j in range(40):
            _folder(f"S3a-A/sub{i:02d}/deep{j:02d}")
    _folder("S3a-Z/Taxes/2026")
    got = cl.get("/api/folders?depth=4").json()
    assert len(got) == 1000                                   # what a picker takes as "there are more"
    mine = [p for p in got if p.startswith("S3a-")]
    assert {"S3a-A", "S3a-Z", "S3a-Z/Taxes"} | {f"S3a-A/sub{i:02d}" for i in range(30)} <= set(mine), [p for p in mine if p.count("/") < 2]
    assert len([p for p in mine if p.count("/") == 2]) < 1201                     # the third level is where it ran out
    assert got == sorted(got, key=lambda p: p.split("/"))    # in the order it always had: a folder, then what's in it
    # with room for all of them nothing is left out, and the order is the same
    shutil.rmtree(os.path.join(config.DATA_ROOT, "S3a-A"))
    _folder("S3a-A/one/two")
    from onenas import scanner
    everything = cl.get("/api/folders?depth=4").json()
    assert everything == scanner.list_folders(depth=4, limit=1000)                # what the owner got before, folder for folder
    got = [p for p in everything if p.startswith("S3a-")]
    assert got == ["S3a-A", "S3a-A/one", "S3a-A/one/two", "S3a-Z", "S3a-Z/Taxes", "S3a-Z/Taxes/2026"]
    assert [p for p in cl.get("/api/folders?depth=2").json() if p.startswith("S3a-")] == ["S3a-A", "S3a-A/one", "S3a-Z", "S3a-Z/Taxes"]
    assert [p for p in cl.get("/api/folders?depth=1").json() if p.startswith("S3a-")] == ["S3a-A", "S3a-Z"]


# ---------------------------------------------------------------- Browse: more files than it lists, and a folder that isn't there
def test_browse_says_when_it_lists_only_some_and_when_the_folder_is_gone(cl):
    from onenas import db
    with db.connect() as c:
        c.execute("INSERT INTO items (path, name, ext, status, size) "
                  "SELECT 'S3a/Big/f' || g || '.txt', 'f' || g || '.txt', '.txt', 'done', 1 FROM generate_series(1, 3001) g")
    big = cl.get("/api/browse?path=S3a/Big").json()
    assert len(big["files"]) == 3000 and big["more"] is True          # 3,000 as before (the iPhone app counts on that), and now the word
    assert "missing" not in big                                        # not on disk any more, but OneNAS still lists its files
    with db.connect() as c:
        c.execute("DELETE FROM items WHERE path = 'S3a/Big/f3001.txt'")
    full = cl.get("/api/browse?path=S3a/Big").json()
    assert len(full["files"]) == 3000 and "more" not in full          # exactly as many as fit: nothing more to say

    _file("S3a/Two/a.txt"); _file("S3a/Two/b.txt")
    _folder("S3a/Empty")
    assert set(cl.get("/api/browse?path=S3a/Two").json()) == {"path", "folders", "files"}
    assert set(cl.get("/api/browse?path=S3a/Empty").json()) == {"path", "folders", "files"}    # a new folder is empty, not gone
    assert set(cl.get("/api/browse").json()) == {"path", "folders", "files"}
    assert "missing" not in cl.get("/api/browse?path=S3a").json()      # nothing right in it, but it has folders
    # mistyped, renamed or deleted: still a 200 (the iPhone's photo backup lists a month's folder before making it), with the word
    gone = cl.get("/api/browse?path=S3a/Nope")
    assert gone.status_code == 200 and gone.json() == {"path": "S3a/Nope", "folders": [], "files": [], "missing": True}
    assert cl.get("/api/browse?path=S3a/Two/a.txt").json()["missing"] is True       # a file isn't a folder


def test_browse_doesnt_tell_other_accounts_that_a_locked_folder_is_there(cl):
    """To an account that isn't the owner a locked folder answered like one that doesn't exist, and still has to."""
    _file("S3a/Vault/Inner/x.txt")
    _folder("S3a/Open")
    assert cl.post("/api/locked", json={"path": "S3a/Vault"}).status_code == 200
    assert cl.post("/api/accounts", json={"name": "Ed", "password": OTHER, "role": "editor"}).status_code == 200
    ed = _signin("Ed")
    for inside in ("S3a/Vault", "S3a/Vault/Inner"):
        locked, never = ed.get(f"/api/browse?path={inside}").json(), ed.get(f"/api/browse?path={inside}x").json()
        assert locked == {"path": inside, "folders": [], "files": [], "missing": True}
        assert never == {**locked, "path": inside + "x"}
    assert "missing" not in ed.get("/api/browse?path=S3a/Open").json()
    mine = cl.get("/api/browse?path=S3a/Vault").json()                 # the owner is shown it's there (and opens it with the password)
    assert "missing" not in mine and [f["name"] for f in mine["folders"]] == ["Inner"]
