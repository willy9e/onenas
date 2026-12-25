"""Locked folders: what still took one along, went by another name for it, or told what's in it. And what a refusal gives
away. Each test here failed before its fix."""
import os
import threading

import pytest

from conftest import TEST_PASSWORD, client, reset_db

OTHER = "Another-Strong-Pass-88"
NOT_FROM_HERE = "That folder can't be renamed, moved or deleted from your account"


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    """Signed in as the owner, with a NAS folder of its own: the scans here list nothing of what other tests left."""
    from onenas import config, memo
    reset_db()
    t = client(addons=())
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "TRASH_DAYS", 30)
    memo.forget()
    yield t
    memo.forget()


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _write(rel, body=b"x"):
    os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
    with open(_full(rel), "wb") as f:
        f.write(body)


def _file(rel, body=b"x"):
    """A file on the disk that OneNAS knows, as after a scan a minute ago. Its number."""
    from onenas import db, scanner
    _write(rel, body)
    with db.connect() as c:
        i = scanner.index_one(c, rel)
        c.execute("UPDATE items SET status = 'done', seen_at = now() - interval '1 minute' WHERE id = %s", (i,))
    return i


def _rows(sql, *a):
    from onenas import db
    with db.connect() as c:
        return c.execute(sql, a).fetchall()


def _scan():
    from onenas import db, scanner
    with db.connect() as c:
        return scanner.scan(c)


def _listed():
    return sorted(r["path"] for r in _rows("SELECT path FROM items"))


def _tree():
    """Every folder and file on the NAS."""
    from onenas import config
    return sorted(os.path.relpath(os.path.join(d, n), config.DATA_ROOT) for d, folders, files in os.walk(config.DATA_ROOT) for n in folders + files)


def _account(cl, name, role="editor", **more):
    """Another account, signed in."""
    from fastapi.testclient import TestClient
    from onenas import api, auth
    assert cl.post("/api/accounts", json={"name": name, "password": OTHER, "role": role, **more}).status_code == 200
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


def _lock(cl, *paths):
    for p in paths:
        r = cl.post("/api/locked", json={"path": p})
        assert r.status_code == 200, r.text
    return r.json()


def _said(r):
    """Why something wasn't done: the refusal, or the one line in "errors" (without the path that was asked for)."""
    if r.status_code != 200:
        return r.json()["detail"]
    why, = r.json()["errors"]
    assert not (r.json().get("moved") or r.json().get("trashed")), r.text
    return why.split(": ", 1)[1]


def _whole_ways(who, path, to="Else"):
    """The three things Browse does to a folder with all that's in it. What each answers."""
    return {"trash": who.post("/api/fs/trash", json={"folders": [path]}),
            "rename": who.post("/api/fs/rename", json={"path": path, "name": "New name"}),
            "move": who.post("/api/fs/move", json={"folders": [path], "to": to})}


# ---------------------------------------------------------------- a folder that holds a locked one
def test_a_folder_that_holds_a_locked_one_stays_and_the_owner_is_told_which(cl):
    """It would be deleted with it for good after the Trash's days, or be open in its new place. The owner was told that
    there is one, and to look for it in Settings → Security, where it isn't. Another account was told as much, though to
    it a locked folder isn't there (Browse shows the one around it as empty)."""
    ed = _account(cl, "Ed")
    os.makedirs(_full("Else"))
    _write("Box/Papers/IDs/passport.txt"), _write("Box/Papers/note.txt")
    os.symlink("../Box", _full("Else/Short"))
    _lock(cl, "Box/Papers/IDs")
    was = _tree()
    for path in ("Box/Papers", "Box", "Else/Short", "Else/Short/Papers"):
        for way, r in _whole_ways(cl, path).items():
            assert _said(r) == "There's a locked folder inside: Box/Papers/IDs. Choose \"Stop locking\" in its menu first", (way, path)
        for way, r in _whole_ways(ed, path).items():
            assert _said(r) == NOT_FROM_HERE, (way, path)
    # with more of them it's the first few, by name
    for n in range(1, 5):
        os.makedirs(_full(f"Box/{n}"))
        _lock(cl, f"Box/{n}")
    said = {_said(r) for r in _whole_ways(cl, "Box").values()}
    assert said == {'There are locked folders inside: Box/1, Box/2, Box/3 and 2 more. Choose "Stop locking" in their menus first'}
    assert _tree() == sorted([*was, "Box/1", "Box/2", "Box/3", "Box/4"])
    # one that isn't there any more (deleted over the network, say) has no menu to stop locking it in, and holds nothing back
    for n in range(1, 5):
        os.rmdir(_full(f"Box/{n}"))
    os.rename(_full("Box/Papers/IDs"), _full("IDs"))
    assert cl.post("/api/fs/rename", json={"path": "Box/Papers", "name": "Letters"}).json() == {"path": "Box/Letters"}


def test_a_folder_from_the_trash_that_held_a_locked_one_is_put_back_by_the_owner_alone(cl):
    """One that went in before the folder in it was locked. The others were told why they can't put it back, too."""
    ed = _account(cl, "Ed")
    _write("Box/IDs/passport.txt")
    assert cl.post("/api/fs/trash", json={"folders": ["Box"]}).json()["trashed"] == 1
    undo = cl.get("/api/moves").json()[0]["id"]
    os.makedirs(_full("Box/IDs"))
    _lock(cl, "Box/IDs")
    os.removedirs(_full("Box/IDs"))
    for r in (ed.post("/api/trash/restore", json={"paths": ["_to_delete/Box"]}), ed.post(f"/api/moves/{undo}/undo")):
        assert r.status_code in (400, 409) and r.json()["detail"] == "That folder can't be put back from your account"
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/Box"]}).json()["paths"] == ["Box"]


@pytest.mark.parametrize("way, body", [("trash", {"folders": ["Box"]}), ("rename", {"path": "Box", "name": "Crate"}), ("move", {"folders": ["Box"], "to": "Else"})])
def test_a_folder_stays_when_one_in_it_was_locked_while_it_waited_for_its_turn(cl, monkeypatch, way, body):
    """Whether there's a locked folder inside was asked before the wait only, for a new name and a new place. The lock kept
    its old path then, and the next scan listed what was in there for everybody."""
    from onenas import organize
    _file("Box/IDs/passport.txt"), _file("Box/note.txt")
    os.makedirs(_full("Else"))
    was, real, began = _tree(), organize.on_its_way, []

    def waits(rel, *a, **k):
        if rel == "Box" and not began:                      # as if it had waited for others, and the lock was meanwhile
            began.append(1)
            _lock(cl, "Box/IDs")
        return real(rel, *a, **k)
    monkeypatch.setattr(organize, "on_its_way", waits)
    r = cl.post(f"/api/fs/{way}", json=body)
    assert began and "There's a locked folder inside: Box/IDs" in r.text and _tree() == was
    _scan()
    assert _listed() == ["Box/note.txt"]


def test_no_folder_is_locked_where_it_was_while_its_on_its_way_to_another_place(cl, monkeypatch):
    """A folder on its way to another drive is copied, which can take an hour. One in it that was locked meanwhile was
    locked at the old place, which was gone a moment later, and in the new one everybody could open and find it."""
    from onenas import organize
    ed = _account(cl, "Ed")
    _file("Box/IDs/passport.txt")
    os.makedirs(_full("Else"))
    real, said = organize._transfer, {}

    def ask(key):
        r = cl.post("/api/locked", json={"path": "Box/IDs"})
        said[key] = r.status_code, r.json()

    def slowly(*a):
        monkeypatch.setattr(organize, "_transfer", real)
        with monkeypatch.context() as m:                    # one that has waited long enough is told so
            m.setattr(organize, "TURN", 0.1)
            ask("busy")
        said["waits"] = t = threading.Thread(target=ask, args=("then",), daemon=True)
        t.start(), t.join(0.3)
        assert t.is_alive()                                 # the other one gets its turn when the folder has arrived
        return real(*a)
    monkeypatch.setattr(organize, "_transfer", slowly)
    assert cl.post("/api/fs/move", json={"folders": ["Box"], "to": "Else"}).json() == {"moved": 1, "errors": []}
    said.pop("waits").join(20)
    assert said == {"busy": (409, {"detail": organize.BUSY}), "then": (400, {"detail": "Pick a folder inside OneNAS"})}
    assert cl.get("/api/locked").json()["folders"] == []    # nothing says that it's locked when it isn't
    assert _lock(cl, "Else/Box/IDs") == {"folders": ["Else/Box/IDs"], "forgot": 1}
    _scan()
    assert _listed() == [] and ed.get("/api/browse", params={"path": "Else/Box/IDs"}).json()["missing"] is True
