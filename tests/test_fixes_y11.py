"""Locked folders: what still took one along, went by another name for it, or told what's in it. And what a refusal gives
away. Each test here failed before its fix."""
import json
import os
import threading
import time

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


def _disks(state, places):
    """What the health service notes of the NAS: which disk is mounted where ({place: the disk's UUID}), besides the main folder's."""
    lines, parts = ["30 22 8:1 / /volume1 rw - ext4 /dev/sda1 rw"], []
    for n, (place, uuid) in enumerate(places.items()):
        dev, number = f"sd{'bcd'[n]}1", f"8:{17 + 16 * n}"
        lines.append(f"{45 + n} 22 {number} / {place} rw - ext4 /dev/{dev} rw")
        parts.append({"name": dev, "kname": dev, "path": f"/dev/{dev}", "type": "part", "size": 63999000000, "fstype": "ext4", "maj:min": number, **({"uuid": uuid} if uuid else {})})
    (state / "storage").mkdir(exist_ok=True)
    for name, text in (("checked", "2026-12-24T09:00:00Z"), ("mountinfo", "\n".join(lines) + "\n"), ("lsblk.json", json.dumps({"blockdevices": parts}))):
        (state / "storage" / name).write_text(text)


@pytest.mark.parametrize("known", [True, False], ids=["by its UUID", "by its place"])
def test_whats_locked_on_a_volume_stays_locked_when_the_volumes_folder_gets_another_name(cl, tmp_path_factory, monkeypatch, known):
    """Drives & folders gives the folder of a volume another name. The lock stayed with the old one, and when OneNAS had started
    again it read in what was locked, for every account to find."""
    from onenas import db, storage
    state, ed = tmp_path_factory.mktemp("state"), _account(cl, "Ed")
    monkeypatch.setattr(storage, "STATE_DIR", str(state)), monkeypatch.setenv("NAS_ROOT", "/volume1/data")
    monkeypatch.setattr(storage, "_is_mounted", lambda full: os.path.isdir(full) and bool(os.listdir(full)))
    one, two, three = ("AAAA", "BBBB", "CCCC") if known else (None, None, None)

    def index(**names):
        r = cl.post("/api/storage/drives", json={"drives": [{"path": p.replace("_", "/"), "name": n} for p, n in names.items()]})
        assert r.status_code == 200, r.text

    def started_again(**names):
        """The updater has started OneNAS with the new list: the disk is at its new name, and nothing at the old one."""
        for was, now in names.items():
            os.rmdir(_full(now)), os.rename(_full(was), _full(now)), os.makedirs(_full(was))
        with db.connect() as c:
            storage.tidy_removed(c)
        _scan()
    _disks(state, {"/volume2": one, "/mnt/sdb": two})
    index(_volume2="Media", _mnt_sdb="T7")
    for rel in ("Media/Vault/secret.txt", "Media/Vault/Taxes/secret 2025.txt", "Media/Vaults/a.txt", "T7/IDs/secret.txt", "T7/b.txt", "In/Vault/c.txt"):
        _write(rel)
    _lock(cl, "Media/Vault", "T7/IDs")
    _scan()
    assert _listed() == ["In/Vault/c.txt", "Media/Vaults/a.txt", "T7/b.txt"]

    # one gets another name, and so does the stick, which the NAS mounts at another place since it was plugged in again
    _disks(state, {"/volume2": one, "/mnt/sdc": two} if known else {"/volume2": one, "/mnt/sdb": two})
    index(_volume2="Films", **{"_mnt_sdc" if known else "_mnt_sdb": "Holiday"})
    for path in ("Media/Vault", "T7/IDs"):          # they're still there until OneNAS starts again
        assert cl.get("/api/browse", params={"path": path}).json() == {"path": path, "folders": [], "files": [], "locked": True}
    started_again(Media="Films", T7="Holiday")
    assert _listed() == ["Films/Vaults/a.txt", "Holiday/b.txt", "In/Vault/c.txt"]
    for path in ("Films/Vault", "Films/Vault/Taxes", "Holiday/IDs"):
        assert cl.get("/api/browse", params={"path": path}).json() == {"path": path, "folders": [], "files": [], "locked": True}
        assert ed.get("/api/browse", params={"path": path}).json()["missing"] is True, path
    assert ed.get("/api/search", params={"q": "secret"}).json()["results"] == []
    # one that's taken off the list and comes back later has the name that the page proposes, unless somebody types its old one
    stick = {"_mnt_sdc" if known else "_mnt_sdb": "Holiday"}
    index(**stick), index(_volume2="Volume2", **stick), started_again(Films="Volume2")
    assert _listed() == ["Holiday/b.txt", "In/Vault/c.txt", "Volume2/Vaults/a.txt"]
    assert ed.get("/api/browse", params={"path": "Volume2/Vault"}).json()["missing"] is True
    if not known:
        return
    # another disk in its place is another one, with folders of its own. The lock waits for the one it was put on
    _disks(state, {"/volume2": one, "/mnt/sdc": three})
    index(_volume2="Volume2", _mnt_sdc="Work")
    shut = cl.get("/api/locked").json()["folders"]
    assert "Holiday/IDs" in shut and "Work/IDs" not in shut
    _disks(state, {"/volume2": one, "/mnt/sdc": three, "/mnt/sdd": two})
    index(_volume2="Volume2", _mnt_sdc="Work", _mnt_sdd="T8")
    assert {*cl.get("/api/locked").json()["folders"]} == {*shut, "T8/IDs"}


# ---------------------------------------------------------------- the same folder by another name
def _nobody_gets_at_the_vault(cl, ed, *ways_in):
    """Vault is locked, and stays so after a scan: nothing of it is listed or found, and no way leads into it."""
    for _ in range(2):
        assert cl.get("/api/locked").json()["folders"] == ["Vault"] and _listed() == ["In/note.txt"]
        for who in (cl, ed):
            assert who.get("/api/search", params={"q": "plans"}).json()["results"] == []
            for path in ("Vault", *ways_in):
                r = who.post("/api/fs/upload", params={"path": path, "name": "new.txt"}, content=b"x")
                assert (r.status_code, r.json()["detail"]) == (400, "That's in a locked folder"), path
        assert ed.get("/api/browse", params={"path": "Vault"}).json()["missing"] is True
        _scan()


def test_a_folder_locked_by_the_address_of_a_link_to_it_is_locked(cl):
    """The answer said "Locked", and what was locked was the link's name. The folder it leads to stayed in everybody's
    search, and open to whoever could open it before. (Browse lists no links: it takes an address typed by hand.)"""
    ed = _account(cl, "Ed")
    plans = _file("Vault/plans.txt")
    _file("Vault/Taxes/2025 plans.txt"), _file("In/note.txt")
    os.symlink("../Vault", _full("In/Short"))
    assert ed.get(f"/api/file/{plans}").status_code == 200
    assert cl.post("/api/locked", json={"path": "In/Short"}).json() == {"folders": ["Vault"], "forgot": 2}
    assert ed.get(f"/api/file/{plans}").status_code == 404
    _nobody_gets_at_the_vault(cl, ed, "In/Short", "In/Short/Taxes")
    # what's in it already is, by that address too, and the same address ends it again. That one, and no other
    assert cl.post("/api/locked", json={"path": "In/Short/Taxes"}).json() == {"folders": ["Vault"]}
    os.makedirs(_full("Letters"))
    _lock(cl, "Letters")
    for path, left in (("In/Nothing", ["Letters", "Vault"]), ("In/Short", ["Letters"]), ("Letters", [])):
        assert cl.post("/api/locked/remove", json={"path": path, "password": TEST_PASSWORD}).json() == {"folders": left}, path
    # a folder further down on such a way
    assert _lock(cl, "In/Short/Taxes")["folders"] == ["Vault/Taxes"]
    # and what isn't a folder in the NAS is none by the address of a link either
    os.symlink("..", _full("In/Top")), os.symlink("/", _full("In/Out")), os.symlink("nowhere", _full("In/Dead"))
    for path in ("In/Top", "In/Out", "In/Dead", "In/note.txt"):
        r = cl.post("/api/locked", json={"path": path})
        assert (r.status_code, r.json()["detail"]) == (400, "Pick a folder inside OneNAS"), path


def test_browse_shows_a_locked_folder_the_same_by_the_address_of_a_link_to_the_one_around_it(cl):
    """By such an address it had no lock for the owner, and any other account was told its name. So were they the names of
    everybody's private folders, and what's in the Trash."""
    ed = _account(cl, "Ed")
    _account(cl, "Dad")
    _write("Papers/IDs/passport.txt"), _write("Papers/Bills/may.txt"), _write("_to_delete/Users/Dad/Diary/a.txt"), _write("_to_delete/Old/b.txt")
    os.makedirs(_full("In"))
    for name, to in (("Short", "Papers"), ("All", "Users"), ("Trash", "_to_delete")):
        os.symlink(f"../{to}", _full(f"In/{name}"))
    assert _lock(cl, "In/Short/IDs")["folders"] == ["Papers/IDs"]

    def shows(who, path):
        return [(f["name"], f["locked"]) for f in who.get("/api/browse", params={"path": path}).json()["folders"]]
    for path in ("Papers", "In/Short"):
        assert shows(cl, path) == [("Bills", False), ("IDs", True)] and shows(ed, path) == [("Bills", False)], path
    for path in ("Users", "In/All"):
        assert shows(cl, path) == [("Dad", False), ("Ed", False)] and shows(ed, path) == [("Ed", False)], path
    assert shows(ed, "In/Trash") == shows(ed, "In/Trash/Users") == shows(ed, "In/Trash/Old") == []


def test_a_locked_folder_thats_moved_elsewhere_with_a_link_left_in_its_place_stays_locked(cl):
    """As people do when a disk is full, in the NAS's own file manager. Scans don't follow links: the lock was on the link's
    name, and everything in the folder was in everybody's search."""
    ed = _account(cl, "Ed")
    _file("Vault/plans.txt"), _file("In/note.txt"), os.makedirs(_full("Big disk"))
    _lock(cl, "Vault")
    os.rename(_full("Vault"), _full("Big disk/Vault"))
    os.symlink("Big disk/Vault", _full("Vault"))
    for _ in range(2):
        _scan()
        assert _listed() == ["In/note.txt"] and cl.get("/api/locked").json()["folders"] == ["Big disk/Vault"]
        assert ed.get("/api/search", params={"q": "plans"}).json()["results"] == []
    # one whose disk isn't there keeps its lock as it is
    os.rename(_full("Big disk"), _full("Away"))
    _scan()
    assert cl.get("/api/locked").json()["folders"] == ["Big disk/Vault"]


def test_a_lock_doesnt_go_over_to_some_other_folder_that_a_link_in_its_place_leads_to(cl):
    """What was in the locked folder was put with other files, and a link left that leads there. At the next scan the lock was
    on that folder, which nobody had locked: all that was known about its files was forgotten, with their tags and albums,
    and the other accounts didn't find it any more."""
    from onenas import db
    known = {rel: _file(rel) for rel in ("Documents/letter.txt", "Box/note.txt")}
    with db.connect() as c:
        c.execute("UPDATE items SET tags = ARRAY['mine']")
    _write("Box/Vault/plans.txt"), os.makedirs(_full("Big disk"))
    _lock(cl, "Box/Vault")
    os.rename(_full("Box/Vault/plans.txt"), _full("Documents/plans.txt")), os.rmdir(_full("Box/Vault"))
    for there in ("../Documents", "../Box"):                    # the second is the one it was in
        os.symlink(there, _full("Box/Vault"))
        _scan()
        assert {r["path"]: r["id"] for r in _rows("SELECT id, path FROM items WHERE tags = ARRAY['mine']")} == known, there
        assert cl.get("/api/locked").json()["folders"] == ["Box/Vault"]
        os.unlink(_full("Box/Vault"))
    # moved elsewhere it's the same one still: by its name, though a scan had come by before the link was there, and also by
    # another name, when nothing is known of what's in there
    _write("Big disk/Vault/plans.txt"), _scan()
    assert "Big disk/Vault/plans.txt" in _listed()
    os.symlink("../Big disk/Vault", _full("Box/Vault"))
    _scan()
    assert _listed() == ["Box/note.txt", "Documents/letter.txt", "Documents/plans.txt"] and cl.get("/api/locked").json()["folders"] == ["Big disk/Vault"]
    os.rename(_full("Big disk/Vault"), _full("Big disk/Private things")), os.symlink("Private things", _full("Big disk/Vault"))
    _scan()
    assert len(_listed()) == 3 and cl.get("/api/locked").json()["folders"] == ["Big disk/Private things"]


def test_a_folder_locked_by_another_spelling_of_its_name_is_locked(cl):
    """Some disks take vault for Vault (a TrueNAS dataset made for SMB, an exFAT or NTFS drive, a Mac's). Locked by the
    other name nothing of it was forgotten, and scans, which go by its own, read on in there."""
    ed = _account(cl, "Ed")
    _file("Vault/plans.txt"), _file("Vault/Taxes/2025 plans.txt"), _file("In/note.txt")
    one = os.path.isdir(_full("vault"))
    if not one:                                             # a disk that tells them apart: a link stands in for one that doesn't
        os.symlink("Vault", _full("vault"))
    assert cl.post("/api/locked", json={"path": "vault"}).json() == {"folders": ["Vault"], "forgot": 2}
    _nobody_gets_at_the_vault(cl, ed, "vault", "vault/Taxes")
    if one:
        # it gets other capitals in the NAS's own file manager: it's the same folder still, and stays out
        os.rename(_full("Vault"), _full("VAULT"))
        for _ in range(2):
            _scan()
            assert _listed() == ["In/note.txt"] and cl.get("/api/locked").json()["folders"] == ["VAULT"]
        os.rename(_full("VAULT"), _full("Vault"))
    assert cl.post("/api/locked/remove", json={"path": "vault", "password": TEST_PASSWORD}).json() == {"folders": []}


def test_a_lock_from_before_that_has_another_spelling_can_be_ended_and_made_again(cl):
    """Such a folder has its lock in Browse, and the one thing in its menu, to stop locking it, did nothing."""
    from onenas import db

    def before():
        with db.connect() as c:
            db.set_state(c, "locked_folders", '["vault"]')
    _file("Vault/plans.txt")
    if not os.path.isdir(_full("vault")):                   # as above: it was locked by the link's address then
        os.symlink("Vault", _full("vault"))
    for path in ("Vault", "vault"):
        before()
        assert cl.post("/api/locked/remove", json={"path": path, "password": TEST_PASSWORD}).json() == {"folders": []}, path
    before()
    r = cl.post("/api/locked", json={"path": "Vault"}).json()
    assert "Vault" in r["folders"] and r["forgot"] == 1 and _listed() == []
    assert cl.post("/api/locked/remove", json={"path": "Vault", "password": TEST_PASSWORD}).json() == {"folders": []}


# ---------------------------------------------------------------- what a refusal tells
def test_no_answer_says_what_is_in_a_folder_that_onenas_or_the_nas_keeps_for_itself(cl):
    """Of a folder in there Rename, Move and Trash said "not found" when it exists, and something else, or nothing, when it
    doesn't. So another account could try names: whose scans have their originals kept, which files have earlier versions."""
    ed = _account(cl, "Ed")
    _account(cl, "Dad")
    doc = _file("In/a.txt")
    for rel in ("_originals/Shared/Taxes/a.pdf", "_originals/Users/Dad/Scans/a.pdf", "_to_delete/Users/Dad/Diary/a.txt", ".onenas-versions/12/a.pdf",
                "@docker/app/x", "#recycle/Dad/Diary/x", "Docs/@eaDir/a.jpg/x"):
        _write(rel)
    os.symlink("../_originals", _full("In/Kept")), os.symlink("../.onenas-versions", _full("In/Old"))
    ways = {"rename": lambda f: ed.post("/api/fs/rename", json={"path": f, "name": "New"}),
            "move": lambda f: ed.post("/api/fs/move", json={"folders": [f], "to": "In"}),
            "trash": lambda f: ed.post("/api/fs/trash", json={"folders": [f]}),
            "move there": lambda f: ed.post("/api/fs/move", json={"item_ids": [doc], "to": f}),
            "move nothing there": lambda f: ed.post("/api/fs/move", json={"to": f}),
            "upload": lambda f: ed.post("/api/fs/upload", params={"path": f, "name": "b.txt"}, content=b"b"),
            "new folder": lambda f: ed.post("/api/fs/folder", json={"path": f, "name": "New"}),
            "browse": lambda f: ed.get("/api/browse", params={"path": f})}
    was = _tree()
    for real, made_up in (("_originals/Shared", "_originals/Nothing"), ("_originals/Shared/Taxes", "_originals/Shared/Nothing"), ("_originals/Users/Dad", "_originals/Users/Nobody"),
                          (".onenas-versions", ".onenas-nothing"), (".onenas-versions/12", ".onenas-versions/13"), ("_to_delete/Users/Dad", "_to_delete/Users/Nobody"),
                          ("@docker", "@nothing"), ("@docker/app", "@docker/nothing"), ("#recycle", "In/#recycle"), ("#recycle/Dad/Diary", "#recycle/Dad/Nothing"),
                          ("Docs/@eaDir", "In/@eaDir"), ("In/Kept/Shared", "In/Kept/Nothing"), ("In/Old/12", "In/Old/13")):
        for way, ask in ways.items():
            there, not_there = ask(real), ask(made_up)
            assert (there.status_code, there.text.replace(real, "")) == (not_there.status_code, not_there.text.replace(made_up, "")), (way, real)
            assert there.status_code in (400, 404) or not there.json().get("moved") and not there.json().get("trashed") and not there.json().get("folders"), (way, real, there.text)
    assert _tree() == was
    # a folder one may know of is still said not to be there, or counted as missing when it went meanwhile
    r = ways["rename"]("In/Nothing")
    assert (r.status_code, r.json()["detail"]) == (400, "Pick a folder")
    assert ways["move"]("In/Nothing").json() == {"moved": 0, "errors": [], "missing": 1}
    assert ways["trash"]("In/Nothing").json() == {"trashed": 0, "errors": [], "missing": 1}
    r = ways["move there"]("In/Nothing")
    assert (r.status_code, r.json()["detail"]) == (400, "Move into an existing folder")
    # and one that's only left out of the lists (docker, with an app in it that takes what comes) takes a file as before
    os.makedirs(_full("docker/paperless/consume"))
    assert ways["move there"]("docker/paperless/consume").json() == {"moved": 1, "errors": []}
    assert os.listdir(_full("docker/paperless/consume")) == ["a.txt"]


def test_sharing_by_the_address_of_a_link_tells_and_gives_no_more_than_by_the_folders_own(cl):
    """Share asked whose folder it is, and whether it's locked, of the path it was given alone. Through a link on the NAS it
    said of a folder in a locked one, in somebody's private one or among the kept originals whether it's there, and made a
    link to it, or let another account into it."""
    ed, kept = _account(cl, "Ed"), _account(cl, "Kim", level="contributor", rights=["share"], folders=["In"])
    _account(cl, "Dad")
    inside = {"Short": "Taxes", "Dads": "Private", "Kept": "Shared", "Open": "Trip"}
    for name, to in (("Short", "Vault"), ("Dads", "Users/Dad"), ("Kept", "_originals"), ("Open", "Docs")):
        _write(f"{to}/{inside[name]}/a.txt"), os.makedirs(_full("In/Mine"), exist_ok=True)
        os.symlink(f"../{to}", _full(f"In/{name}"))
    _lock(cl, "Vault")
    dad = _rows("SELECT id FROM users WHERE name = 'Dad'")[0]["id"]
    ways = {"by a link": lambda who, f: who.post("/api/shares", json={"path": f}),
            "with an account": lambda who, f: who.post("/api/shared/folders", json={"path": f, "users": [dad]})}
    locked, none = (400, "Locked folders can't be shared"), (404, "not found")
    asked = [(way, *no) for way in ways for no in ((cl, "Short", locked), (ed, "Short", locked), (ed, "Dads", none), (ed, "Kept", none))]
    for way, who, name, no in [*asked, *(("with an account", kept, name, none) for name in inside)]:        # one kept to some folders makes no links
        for path in (f"In/{name}", f"In/{name}/{inside[name]}", f"In/{name}/Nothing"):
            r = ways[way](who, path)
            assert (r.status_code, r.json().get("detail")) == no, (way, path)
    assert _rows("SELECT path FROM shares") == _rows("SELECT path FROM folder_shares") == []
    # what one may share is shared as before
    for way, who, path in (("by a link", ed, "In/Open/Trip"), ("by a link", cl, "In/Dads"), ("with an account", ed, "In/Open"), ("with an account", kept, "In/Mine")):
        assert ways[way](who, path).status_code == 200, (way, path)


# ---------------------------------------------------------------- what the owner sees of a locked folder
def test_browse_says_to_the_owner_that_a_folder_is_locked(cl):
    """A page that was open before the folder was locked (on the phone, say), or that a link leads into it, showed it as
    empty: "Nothing here yet", of a folder full of files."""
    ed = _account(cl, "Ed")
    _write("Vault/Taxes/2025.pdf"), _write("Vault/plans.txt"), os.makedirs(_full("In"))
    os.symlink("../Vault", _full("In/Short"))
    _lock(cl, "Vault")

    def shows(who, path):
        return who.get("/api/browse", params={"path": path}).json()

    def inside(path):
        r = cl.get("/api/locked/list", params={"path": path})
        return r.status_code if r.status_code != 200 else [x["name"] for x in r.json()["folders"] + r.json()["files"]]
    for path in ("Vault", "Vault/Taxes", "In/Short", "In/Short/Taxes", "Vault/Nothing", "In/Short/Nothing"):
        assert shows(cl, path) == {"path": path, "folders": [], "files": [], "locked": True} and inside(path) == 423, path
        assert shows(ed, path) == {"path": path, "folders": [], "files": [], "missing": True}, path
        assert ed.get("/api/locked/list", params={"path": path}).status_code == 403
    # with the password the page for it lists what's in there, by either address
    assert cl.post("/api/locked/open", json={"password": TEST_PASSWORD}).status_code == 200
    for path in ("Vault", "In/Short"):
        assert shows(cl, path)["locked"] is True and inside(path) == ["Taxes", "plans.txt"], path
        assert cl.get("/api/locked/file", params={"path": f"{path}/plans.txt"}).content == b"x"
        assert inside(f"{path}/Nothing") == 404
    # any other folder is none
    for path in ("", "In"):
        assert "locked" not in shows(cl, path) and (not path or inside(path) == 404)


def test_a_locked_folders_page_goes_by_what_the_nas_says_now_and_takes_no_files():
    """A tab kept a list of the locked folders from when it was opened. For one that wasn't locked any more since, or that
    isn't there, it asked for the password again each time it was given. And a file dropped on a locked folder's page went into
    the folder seen before that one, without a word, where everybody finds it. (Tried in a browser.)"""
    web = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "web", "src")
    src = {}
    for name in os.listdir(web):
        if name.endswith(".ts"):
            with open(os.path.join(web, name), encoding="utf-8") as f:
                src[name] = f.read()
    assert [name for name, text in src.items() if "S.locked" in text] == [] and "if (d.locked) return viewLocked(path);" in src["browse.ts"]
    page = src["browse.ts"].partition("export async function viewLocked(")[2].partition("\n}\n")[0]
    at = [page.index(x) for x in ("dropUpload(view(), () => path);", '/api/locked/list?path=', '"/api/locked")', "if (open) {", "${GONE}", 'class="lockgate"', '"/api/locked/open"')]
    assert at == sorted(at)


def _browser(cl):
    """Another browser of the owner's, signed in."""
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"password": TEST_PASSWORD}).status_code == 200
    return t


def test_the_owners_lists_name_nothing_of_a_locked_folder_while_its_closed(cl):
    """What changed and History go back to before the folder was locked. The files that were in it, went in or came out were
    there by name, and it was one of the busiest folders, on every screen the owner had left open."""
    from onenas import db
    ids = {name: _file(name) for name in ("Docs/Vault/out.txt", "Docs/Vault/rename.txt", "Docs/Vault/filed.txt", "Docs/Vault/gone.txt", "In/into.txt", "In/other.txt", "In/again.txt")}
    os.makedirs(_full("Bills"))
    _scan()
    _write("Docs/Vault/secret.txt"), _write("In/plain.txt")
    _scan()
    move = lambda name, to: cl.post("/api/fs/move", json={"item_ids": [ids[name]], "to": to}).json()["moved"]
    assert move("Docs/Vault/out.txt", "Bills") == move("In/into.txt", "Docs/Vault") == move("In/other.txt", "Bills") == 1
    assert cl.post("/api/fs/rename", json={"item_id": ids["Docs/Vault/rename.txt"], "name": "renamed.txt"}).status_code == 200
    assert cl.post("/api/fs/trash", json={"item_ids": [ids["Docs/Vault/gone.txt"]]}).json()["trashed"] == 1
    # renamed in one go, one of them in there; and filed from Review, one out of there
    assert cl.post("/api/rename/apply", json={"ids": [ids["In/again.txt"], ids["In/into.txt"]], "pattern": "n {n}"}).json()["done"] == 2
    with db.connect() as c:
        for name in ("Docs/Vault/filed.txt", "In/again.txt"):
            now = c.execute("SELECT path FROM items WHERE id = %s", (ids[name],)).fetchone()["path"]
            c.execute("INSERT INTO suggestions (item_id, from_path, to_path, status) VALUES (%s, %s, %s, 'pending')", (ids[name], now, "Bills/" + os.path.basename(now)))
    assert len(cl.post("/api/suggestions/bulk", json={"action": "approve", "ids": [r["id"] for r in _rows("SELECT id FROM suggestions")]}).json()["done"]) == 2

    def lists(who):
        """Each list, by what it names; and what it counts."""
        d, h = who.get("/api/changes").json(), who.get("/api/suggestions/history").json()
        named = {"changed": [(e["path"], e["to_path"]) for e in d["events"]], "decided": [(r["from_path"], r["to_path"]) for r in h["rows"]]}
        for whole in ("", "?whole=1"):
            named["moved" + whole] = [(m["from_path"], m["to_path"]) for m in who.get("/api/moves" + whole).json()]
        busy = {f["folder"]: sum(v for v in f.values() if isinstance(v, int)) for f in d["folders"]}
        assert d["total"] == sum(busy.values()) == sum(v for day in d["days"] for k, v in day.items() if k != "day") == len(named["changed"])
        assert h["total"] == h["counts"].get("approved", 0) == len(named["decided"])
        return named, busy
    inside = lambda row: any((p or "").startswith("Docs/Vault/") for p in row)
    was, busy = lists(cl)
    assert ("Docs/Vault/secret.txt", None) in was["changed"] and busy["Docs/Vault"] == 6 and {name: sum(map(inside, rows)) for name, rows in was.items()} == {
        "changed": 7, "decided": 1, "moved": 6, "moved?whole=1": 6}
    _lock(cl, "Docs/Vault")
    now, busy = lists(cl)
    assert now == {name: [row for row in rows if not inside(row)] for name, rows in was.items()} and all(now.values()) and "Docs/Vault" not in busy
    # in the browser it was opened in they're there as before, for as long as it's open, and only in that one
    other = _browser(cl)
    assert other.post("/api/locked/open", json={"password": TEST_PASSWORD}).status_code == 200
    assert lists(other)[0] == was and lists(cl)[0] == now
    assert other.post("/api/locked/close").status_code == 200 and lists(other)[0] == now
    # and nothing of it is lost
    assert cl.post("/api/locked/remove", json={"path": "Docs/Vault", "password": TEST_PASSWORD}).json() == {"folders": []}
    assert {k: v for k, v in lists(cl)[0].items() if k != "decided"} == {k: v for k, v in was.items() if k != "decided"}


def test_the_warning_that_lots_changed_names_no_file_of_a_locked_folder_while_its_closed(cl):
    """It gives a file as an example, on What changed and on Home, and stays there for days."""
    from onenas import changes, config, db
    os.makedirs(_full("Docs/Vault"))
    for folder in ("Docs/Vault", "Docs"):
        with db.connect() as c:
            c.execute("DELETE FROM file_events")
            changes.release(c)
            db.set_state(c, "locked_folders", None)
            for n in range(5, 0, -1):
                c.execute("INSERT INTO file_events (kind, path, at) VALUES ('added', %s, now() + interval '1 second')", (f"{folder}/tax {n} (old).encrypted",))
            assert config.HOLD_ON_CHANGE and f"(like {folder}/tax 1 (old).encrypted)." in changes.watch(c)

        def said(who):
            d = who.get("/api/changes").json()
            assert who.post("/api/changes/hold", json={"on": True}).json()["hold"] == d["hold"]       # it's on already
            assert d["alert"].startswith("5 files got names ransomware uses in the last hour") and d["alert"].endswith("don't let your backups overwrite the good copies.")
            return [f"(like {folder}/tax 1 (old).encrypted)" in text for text in (d["alert"], d["hold"]["text"])]
        assert said(cl) == [True, True]
        _lock(cl, "Docs/Vault")
        hidden = folder == "Docs/Vault"
        assert said(cl) == [not hidden] * 2, folder
        other = _browser(cl)
        assert other.post("/api/locked/open", json={"password": TEST_PASSWORD}).status_code == 200 and said(other) == [True, True]


def test_links_and_shared_folders_from_before_the_lock_arent_named_while_its_closed(cl):
    """Locking a folder ends the links into it, and Settings went on listing those under "ended", each by its file. Shared
    listed the folders in there that others had been let into, to them as well, and Phone those that people could send files
    into."""
    ann, ed = _account(cl, "Ann"), _account(cl, "Ed")
    os.makedirs(_full("Docs/Vault/Taxes")), os.makedirs(_full("Docs/Vaults"))
    ids = [_file(name) for name in ("Docs/Vault/secret.txt", "Docs/open.txt")]
    folders, one = ["Docs/Vault", "Docs/Vault/Taxes", "Docs/Vaults"], _rows("SELECT id FROM users WHERE name = 'Ann'")[0]["id"]
    for who in (cl, ed):
        for what in (*({"item_id": i} for i in ids), *({"path": f} for f in folders)):
            assert who.post("/api/shares", json=what).status_code == 200
        for f in folders:
            assert who.post("/api/upload-links", json={"folder": f}).status_code == 200
    for f in folders:
        assert cl.post("/api/shared/folders", json={"path": f, "users": [one]}).json()["shared_with"] == [one]

    def lists(who):
        d = who.get("/api/shared").json()
        return {"links": sorted(r["path"] for r in who.get("/api/shares").json()), "one": [r["path"] for r in who.get("/api/shares", params={"path": "Docs/Vault/secret.txt"}).json()],
                "upload": sorted(r["folder"] for r in who.get("/api/upload-links").json()), "with me": sorted(r["path"] for r in d["folders"]), "with others": sorted(r["path"] for r in d["mine"])}
    was = {who: lists(who) for who in (cl, ed, ann)}
    assert was[cl] == {"links": sorted(2 * ["Docs/Vault/secret.txt", "Docs/open.txt", *folders]), "one": 2 * ["Docs/Vault/secret.txt"], "upload": sorted(2 * folders), "with me": [], "with others": folders}
    assert was[ed] == {"links": sorted(["Docs/Vault/secret.txt", "Docs/open.txt", *folders]), "one": ["Docs/Vault/secret.txt"], "upload": folders, "with me": [], "with others": []}
    assert was[ann]["with me"] == folders
    _lock(cl, "Docs/Vault")
    # the owner knows of the folder itself, as Settings and Browse show it; for the others it isn't there
    now = {"links": sorted(2 * ["Docs/Vault", "Docs/Vaults", "Docs/open.txt"]), "one": [], "upload": sorted(2 * ["Docs/Vault", "Docs/Vaults"]), "with me": [], "with others": ["Docs/Vault", "Docs/Vaults"]}
    assert lists(cl) == now
    assert lists(ed) == {"links": ["Docs/Vaults", "Docs/open.txt"], "one": [], "upload": ["Docs/Vaults"], "with me": [], "with others": []}
    assert lists(ann)["with me"] == ["Docs/Vaults"]
    # opened, they're there for the owner in that browser; and for all of them when it isn't locked any more
    other = _browser(cl)
    assert other.post("/api/locked/open", json={"password": TEST_PASSWORD}).status_code == 200
    assert lists(other) == was[cl] and lists(cl) == now and lists(ed)["links"] == ["Docs/Vaults", "Docs/open.txt"]
    assert cl.post("/api/locked/remove", json={"path": "Docs/Vault", "password": TEST_PASSWORD}).json() == {"folders": []}
    assert {who: lists(who) for who in (cl, ed, ann)} == was


def test_activity_doesnt_say_what_is_in_a_locked_folder_while_its_closed(cl):
    """It goes back a year. The lines are all there, with who did it and when: it's where the owner looks after a break-in. But
    what they're about isn't told, and can't be found out by searching either."""
    i, j = _file("Docs/Vault/secret.txt"), _file("Docs/open.txt")
    for n, name in ((i, "zebra 100%.txt"), (j, "zebra too.txt")):
        assert cl.post("/api/fs/rename", json={"item_id": n, "name": name}).status_code == 200
    assert cl.post("/api/shares", json={"item_id": i}).status_code == cl.post("/api/fs/folder", json={"path": "Docs/Vault", "name": "Zebras"}).status_code == 200
    assert cl.post("/api/fs/move", json={"item_ids": [j], "to": "Docs/Vault"}).json()["moved"] == 1
    _lock(cl, "Docs/Vault")
    other = _browser(cl)
    assert other.post("/api/locked/open", json={"password": TEST_PASSWORD}).status_code == 200
    assert other.get("/api/locked/file", params={"path": "Docs/Vault/zebra 100%.txt"}).status_code == 200

    def lines(who, **by):
        d = who.get("/api/activity", params=by).json()
        assert d["total"] == len(d["rows"])
        return [(r["id"], r["kind"], r["detail"]) for r in d["rows"]]
    all_, hidden = lines(other), "Something in a locked folder (open the folder to see what)"
    named = [r for r in all_ if "Docs/Vault/" in r[2]]
    assert sorted(r[2] for r in named) == ["Made the folder Docs/Vault/Zebras", "Opened Docs/Vault/zebra 100%.txt (locked)", "Renamed Docs/Vault/secret.txt to zebra 100%.txt",
                                           "Shared Docs/Vault/zebra 100%.txt for 7 days"]
    assert lines(cl) == [(n, kind, hidden if (n, kind, text) in named else text) for n, kind, text in all_]
    assert lines(cl, kind="move") == [r for r in lines(cl) if r[1] == "move"] and len(lines(cl, kind="move")) == 4
    said = lambda who, q: [r[2] for r in lines(who, q=q)]
    assert said(cl, "zebra") == ["Renamed Docs/open.txt to zebra too.txt"] and len(said(other, "zebra")) == 5 and said(cl, "Docs/Vault/") == []
    assert said(cl, "in a locked") == [hidden] * 4 and said(cl, "Moved 1 item to Docs/Vault") == ["Moved 1 item to Docs/Vault"]
    # with the page of a hundred lines and "Show older"
    assert [r["detail"] for r in cl.get("/api/activity", params={"limit": 2, "offset": 1}).json()["rows"]] == [r[2] for r in lines(cl)[1:3]]
    assert cl.post("/api/locked/remove", json={"path": "Docs/Vault", "password": TEST_PASSWORD}).json() == {"folders": []}
    assert lines(cl)[1:] == all_


# ---------------------------------------------------------------- Undo, out of a locked folder and into one
def _undo(who, was, now):
    """Undo in History, for the last move from one place to the other. What it answers."""
    n = _rows("SELECT max(id) AS id FROM moves WHERE from_path = %s AND to_path = %s", was, now)[0]["id"]
    r = who.post(f"/api/moves/{n}/undo")
    return r.status_code, r.json().get("detail") or r.json()["path"]


def _moves_before_the_lock(cl):
    """Files that went into Docs/Vault, out of it, and to another name or to the Trash and back in it, all before it's
    locked. Where each was, and where it is."""
    ids = {name: _file(name, name.encode()) for name in ("In/tax.txt", "In/bill.txt", "Docs/Vault/letter.txt", "Docs/Vault/old.txt", "Docs/Vault/back.txt", "Docs/Vault/gone.txt")}
    os.makedirs(_full("Bills")), os.symlink("../Docs/Vault", _full("In/Short"))
    for name, to in (("In/tax.txt", "Docs/Vault"), ("In/bill.txt", "In/Short"), ("Docs/Vault/letter.txt", "Bills")):
        assert cl.post("/api/fs/move", json={"item_ids": [ids[name]], "to": to}).json() == {"moved": 1, "errors": []}
    assert cl.post("/api/fs/rename", json={"item_id": ids["Docs/Vault/old.txt"], "name": "new.txt"}).status_code == 200
    assert cl.post("/api/fs/trash", json={"item_ids": [ids["Docs/Vault/back.txt"], ids["Docs/Vault/gone.txt"]]}).json()["trashed"] == 2
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/Docs/Vault/back.txt"]}).status_code == 200
    # one that went there by way of a link is recorded where that leads to by now. An older OneNAS wrote down the way
    from onenas import db
    with db.connect() as c:
        assert c.execute("UPDATE moves SET to_path = 'In/Short/bill.txt' WHERE to_path = 'Docs/Vault/bill.txt'").rowcount == 1
    return [("In/tax.txt", "Docs/Vault/tax.txt"), ("In/bill.txt", "In/Short/bill.txt"), ("Docs/Vault/letter.txt", "Bills/letter.txt"),
            ("Docs/Vault/old.txt", "Docs/Vault/new.txt"), ("_to_delete/Docs/Vault/back.txt", "Docs/Vault/back.txt")]


def test_undo_takes_nothing_out_of_a_folder_locked_since_and_puts_nothing_into_it(cl):
    """OneNAS moves nothing in a locked folder. But a file that it had taken there before that was locked came out again with
    Undo in History, without the password, and the next scan listed it for everybody. Another one went in that way."""
    moves = _moves_before_the_lock(cl)
    _lock(cl, "Docs/Vault")
    was = _tree()
    assert {_undo(cl, *m) for m in moves} == {(409, "That's in a locked folder")} and _tree() == was
    # nor with the password, as in Browse: it opens the folder to look into it
    assert cl.post("/api/locked/open", json={"password": TEST_PASSWORD}).status_code == 200
    assert {_undo(cl, *m) for m in moves} == {(409, "That's in a locked folder")} and _tree() == was
    # what's there now, or isn't any more, isn't told either
    _write("Docs/Vault/letter.txt"), os.unlink(_full("Docs/Vault/tax.txt")), os.unlink(_full("Docs/Vault/back.txt"))
    assert {_undo(cl, *moves[n]) for n in (0, 2, 4)} == {(409, "That's in a locked folder")}
    os.unlink(_full("Docs/Vault/letter.txt"))
    _scan()
    assert _listed() == ["Bills/letter.txt"]
    # one that was deleted goes back to where it was, as it does from the Trash page
    assert _undo(cl, "Docs/Vault/gone.txt", "_to_delete/Docs/Vault/gone.txt") == (200, "Docs/Vault/gone.txt")
    assert _listed() == ["Bills/letter.txt"] and os.path.isfile(_full("Docs/Vault/gone.txt"))
    # and it's all as before once the folder isn't locked any more
    assert cl.post("/api/locked/remove", json={"path": "Docs/Vault", "password": TEST_PASSWORD}).json() == {"folders": []}
    assert [_undo(cl, *moves[n]) for n in (1, 2, 3)] == [(200, moves[n][0]) for n in (1, 2, 3)]


def test_undo_of_many_leaves_out_those_in_a_locked_folder_and_says_why(cl):
    """A bulk rename, a rename of Ask's, and what was filed from Review: the rest goes back."""
    from onenas import db
    ids = [_file(name) for name in ("In/a.txt", "Docs/Vault/b.txt", "Docs/Vault/filed.txt", "In/filed too.txt")]
    os.makedirs(_full("Bills"))
    batch = cl.post("/api/rename/apply", json={"ids": ids[:2], "pattern": "n {n}"}).json()["batch"]
    with db.connect() as c:
        for i in ids[2:]:
            now = c.execute("SELECT path FROM items WHERE id = %s", (i,)).fetchone()["path"]
            c.execute("INSERT INTO suggestions (item_id, from_path, to_path, status) VALUES (%s, %s, %s, 'pending')", (i, now, "Bills/" + os.path.basename(now)))
    filed, too = (r["id"] for r in _rows("SELECT id FROM suggestions ORDER BY id"))
    assert len(cl.post("/api/suggestions/bulk", json={"action": "approve", "ids": [filed, too]}).json()["done"]) == 2
    _lock(cl, "Docs/Vault")
    r = cl.post(f"/api/moves/batch/{batch}/undo").json()
    assert r["done"] == 1 and [s["reason"] for s in r["skipped"]] == ["That's in a locked folder"]
    r = cl.post(f"/api/suggestions/{filed}/undo")
    assert (r.status_code, r.json()["detail"]) == (409, "That's in a locked folder")
    r = cl.post("/api/suggestions/undo", json={"ids": [filed, too]}).json()
    assert (r["done"], r["moved_back"], r["skipped"], r["why"]) == (1, 1, 1, [{"id": filed, "reason": "That's in a locked folder"}])
    assert [n for n in _tree() if n.endswith(".txt")] == ["Bills/filed.txt", "Docs/Vault/n 2.txt", "In/a.txt", "In/filed too.txt"]
    assert [r["status"] for r in _rows("SELECT status FROM suggestions ORDER BY id")] == ["approved", "pending"]


def test_a_decision_to_file_into_a_folder_locked_since_doesnt_wait_in_review_again(cl):
    """Undo of one that was rejected, or had failed, moves nothing: it put it back in Review. There it named what was to go into
    the locked folder, without the password, for a move that can't be made. The next scan dropped it, and then it was gone
    from the decisions too."""
    from onenas import db
    os.makedirs(_full("Docs/Vault"))
    status = ("rejected", "failed", "approved")                 # the last one's move was undone in History
    with db.connect() as c:
        ids = [c.execute("INSERT INTO suggestions (item_id, from_path, to_path, status, confidence, decided_at) VALUES (%s, %s, %s, %s, 0.9, now()) RETURNING id",
                         (_file(f"In/{st}.txt", st.encode()), f"In/{st}.txt", f"Docs/Vault/{st} secret.txt", st)).fetchone()["id"] for st in status]
    _lock(cl, "Docs/Vault")
    for opened in (False, True):                                # as for a file: the password is for looking into it
        for n in ids:
            r = cl.post(f"/api/suggestions/{n}/undo")
            assert (r.status_code, r.json().get("detail")) == (409, "That's in a locked folder"), n
        assert cl.post("/api/suggestions/undo", json={"ids": ids}).json()["done"] == 0 and cl.get("/api/suggestions").json() == []
        _scan()
        assert [r["status"] for r in _rows("SELECT status FROM suggestions ORDER BY id")] == list(status)
        assert cl.post("/api/locked/open", json={"password": TEST_PASSWORD}).status_code == 200
    assert cl.post("/api/locked/remove", json={"path": "Docs/Vault", "password": TEST_PASSWORD}).json() == {"folders": []}
    assert cl.post("/api/suggestions/undo", json={"ids": ids}).json()["done"] == 3 and len(cl.get("/api/suggestions").json()) == 3


@pytest.mark.parametrize("which", [0, 2, 4])
def test_undo_leaves_a_file_where_it_is_when_the_folder_was_locked_while_it_waited(cl, monkeypatch, which):
    from onenas import organize
    (was, now), real, began = _moves_before_the_lock(cl)[which], organize.on_its_way, []
    tree = _tree()

    def waits(rel, *a, **k):
        if rel == now and not began:                        # as if it had waited for others, and the lock was meanwhile
            began.append(1)
            _lock(cl, "Docs/Vault")
        return real(rel, *a, **k)
    monkeypatch.setattr(organize, "on_its_way", waits)
    assert _undo(cl, was, now) == (409, "That's in a locked folder") and began and _tree() == tree


def test_an_original_isnt_put_back_into_a_folder_locked_since(cl):
    """"Put the original back" on a page that was open before the lock. The searchable copy isn't known any more, so it stayed,
    and the scan's original went into the locked folder beside it."""
    _write("_originals/Docs/Vault/scan.jpg", b"the scan")
    i = _file("Docs/Vault/scan.pdf", b"%PDF-1.7 the copy")
    conv = _rows("INSERT INTO conversions (item_id, path, original, size) VALUES (%s, 'Docs/Vault/scan.pdf', '_originals/Docs/Vault/scan.jpg', 17) RETURNING id", i)[0]["id"]
    _lock(cl, "Docs/Vault")
    was, r = _tree(), cl.post(f"/api/conversions/{conv}/restore")
    assert (r.status_code, r.json().get("detail")) == (409, "That's in a locked folder") and _tree() == was


# ---------------------------------------------------------------- Analytics
def _measured(monkeypatch, *files, walked=None):
    """The daily look at what takes the room on the volume, after these files were put there: of the whole volume, or of
    OneNAS's own folder when that's all there is to be seen."""
    from onenas import analytics, db
    monkeypatch.setattr(analytics, "VOLUME", walked or "/tmp/does-not-exist"), monkeypatch.setattr(analytics, "VOLUME_HOST", "/volume1")
    for path in files:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(b"x")
    with db.connect() as c:
        analytics.scan_volume(c)


def _takes_the_room(who):
    """What Analytics names of the volume: the folders, each with what it takes, and the backups."""
    vol = who.get("/api/analytics").json()["volume"]
    assert [f["bytes"] for f in vol["folders"]] == sorted((f["bytes"] for f in vol["folders"]), reverse=True)
    assert len({f["path"] for f in vol["folders"]}) == len(vol["folders"])
    return {f["path"]: (f["bytes"], f["files"]) for f in vol["folders"]}, {b["path"] for b in vol["backups"]}


def test_analytics_names_nothing_thats_in_a_locked_folder_until_its_opened(cl, monkeypatch):
    """The folders right in a locked one were listed with their sizes, for the owner without the password and for every
    other account, to which a locked folder isn't even there. So were the backups in it, by their path."""
    ed = _account(cl, "Ed")
    for rel in ("Vault/list.txt", "Vault/Medical/a.bin", "Vault/Macs/Old Mac.sparsebundle/bands/0", "Docs/Secret/Deep/a.bin", "Docs/Open/a.bin", "Vaults/a.bin",
                "Docs/Mac.sparsebundle/bands/0"):
        _write(rel, os.urandom(20_000))
    _measured(monkeypatch, *(_full(f"Vault/Taxes {n}/a.bin") for n in range(1950, 2020)))
    was, macs = _takes_the_room(cl)
    assert len(was) == 60 and sum("Taxes" in p for p in was) == 53 and macs == {"/volume1/Vault/Macs/Old Mac.sparsebundle", "/volume1/Docs/Mac.sparsebundle"}
    assert _takes_the_room(ed) == (was, macs)
    _lock(cl, "Vault", "Docs/Secret")
    # the owner sees in Browse that they're there: each is one line, with all it holds, also what was too small for the list
    now, macs = _takes_the_room(cl)
    assert now.keys() == {"Vault"} | {p for p in was if not p.startswith("Vault/")} and macs == {"/volume1/Docs/Mac.sparsebundle"}
    room = sum(os.stat(os.path.join(d, n)).st_blocks * 512 for d, _, names in os.walk(_full("Vault")) for n in names)
    assert now["Vault"] == (room, 73) and all(now[p] == was[p] for p in now if p != "Vault")
    # to the others they aren't there
    theirs, macs = _takes_the_room(ed)
    assert theirs == {p: v for p, v in was.items() if not p.startswith("Vault/") and p not in ("Vault", "Docs/Secret")} and macs == {"/volume1/Docs/Mac.sparsebundle"}
    assert "Vaults" in theirs and "Docs/Open" in theirs
    # with the password it's all there, in that browser
    other = _browser(cl)
    assert other.post("/api/locked/open", json={"password": TEST_PASSWORD}).status_code == 200
    assert _takes_the_room(other)[0] == was and len(_takes_the_room(other)[1]) == 2 and _takes_the_room(cl)[0] == now and _takes_the_room(ed)[0] == theirs


def test_a_locked_folder_is_found_wherever_onenas_is_on_the_volume(cl, tmp_path, monkeypatch):
    """The whole volume is measured, and OneNAS's own folder is one of those on it. A share that only has the name of a
    locked folder is an ordinary one, but not OneNAS's own folder that shows a second time, as on pooled drives."""
    from onenas import config, db
    top, ed = str(tmp_path / "volume"), _account(cl, "Ed")
    monkeypatch.setattr(config, "DATA_ROOT", top + "/nas")
    own = ["Vault/Macs/Old Mac.sparsebundle/0", "Vault/Taxes/a.bin", "Docs/a.bin", "Docs/IDs/Phone.sparsebundle/0"]
    _measured(monkeypatch, *(f"{top}/{at}/{rel}" for at in ("nas", "disk1/nas") for rel in own), f"{top}/Vault/Films/a.bin", f"{top}/Vault/Films.sparsebundle/0", walked=top)
    _lock(cl, "Vault", "Docs/IDs")
    everybodys, films = {"nas/Docs", "disk1/nas", "Vault/Films", "Vault/Films.sparsebundle"}, "/volume1/Vault/Films.sparsebundle"
    for who, more in ((cl, {"nas/Vault"}), (ed, set())):
        folders, macs = _takes_the_room(who)
        assert folders.keys() == everybodys | more and macs == {films}
    # what an older version had measured doesn't say where OneNAS's folder is: each of that name counts as the locked one then
    with db.connect() as c:
        kept = json.loads(db.get_state(c, "analytics_volume"))
        db.set_state(c, "analytics_volume", json.dumps({k: v for k, v in kept.items() if k not in ("home", "host", "tops")}))
    for who, more in ((cl, {"nas/Vault", "Vault"}), (ed, set())):
        folders, macs = _takes_the_room(who)
        assert folders.keys() == {"nas/Docs", "disk1/nas"} | more and macs == set()


def test_an_alert_and_home_assistant_dont_name_a_backup_in_a_locked_folder(cl, monkeypatch):
    """That a backup hasn't been made for weeks is still said, but not which: that stands on the screen of a phone."""
    from onenas import config, connections, db, notify
    monkeypatch.setattr(config, "NOTIFY_EVENTS", ["backup"])
    for rel in ("Vault/Mum's Mac.sparsebundle/0", "Docs/Old Mac.sparsebundle/0"):
        _write(rel), os.utime(_full(rel), (time.time() - 40 * 86400,) * 2)
    _measured(monkeypatch)
    _lock(cl, "Vault")
    with db.connect() as c:
        assert sorted(a[0] for a in notify.alerts(c)) == ["Backup overdue: Old Mac", "Backup overdue: one in a locked folder"]
        ha = connections.summary(c)
    assert (ha["backups_overdue"], sorted(ha["backups_overdue_names"])) == (2, ["Old Mac", "one in a locked folder"])


def test_two_locks_changed_at_the_same_moment_both_hold(cl, monkeypatch):
    """Each read the list, and wrote it down with its own change: whoever was last took the other's lock off, and the next scan
    read that folder in for everybody. So too when one is put on just as another ends."""
    from onenas import db, locked
    for rel in ("A/a.txt", "B/b.txt", "C/c.txt"):
        _write(rel)
    _lock(cl, "C")
    read, both = locked.folders, threading.Barrier(2)

    def read_together(conn):
        lst = read(conn)
        try:
            both.wait(1)                        # the other one has read it as well by now
        except threading.BrokenBarrierError:
            pass
        return lst
    said = []
    ask = lambda url, body: threading.Thread(target=lambda: said.append(cl.post(url, json=body).status_code))
    monkeypatch.setattr(locked, "folders", read_together)
    two = [ask("/api/locked", {"path": "A"}), ask("/api/locked/remove", {"path": "C", "password": TEST_PASSWORD})]
    [t.start() for t in two], [t.join() for t in two]
    monkeypatch.setattr(locked, "folders", read)
    with db.connect() as c:
        assert said == [200, 200] and locked.folders(c) == ["A"]
