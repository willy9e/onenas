"""A move that meets something else (organize.py): another move, a database connection that's gone, a drive or the whole main folder
that isn't there, a power cut, a program that writes into a file while it's copied. Each file is there once, the index says where, and
what was known about it is with it."""
import errno
import json
import os
import shutil
import threading

import pytest
from test_fixes_t1 import _at, _full, _kept, _known, _knows, _renamed, _rows, _run, _scan, _trash, _write, cl  # noqa: F401 (cl is a fixture)
from test_moves_cut_short import DISK, KINDS, _box, _move_id, _places, _settle, _settled, carry_out, elsewhere, nas, other, stops  # noqa: F401 (two are fixtures)


def _about(i):
    """What's known about a file, wherever it is (tsv has its name in it)."""
    row, more = _knows(i)
    return row and {k: v for k, v in row.items() if k != "tsv"}, more


class Hold:
    """Holds whoever comes to `name` first, when `who` says that it's the one, until on is set."""
    def __init__(self, m, where, name, who):
        self.came, self.on = threading.Event(), threading.Event()
        real = getattr(where, name)

        def held(*a, **k):
            if not self.came.is_set() and who(*a, **k):
                self.came.set()
                assert self.on.wait(60)
            return real(*a, **k)
        m.setattr(where, name, held)


# ---------------------------------------------------------------- another one settles it, and it goes on
@pytest.mark.parametrize("kind", ["filed", "folder_moved", "trashed", "folder_trashed", "put_back", "folder_put_back", "undone", "trash_undone",
                                  "folder_trash_undone", "put_back_undone", "folder_put_back_undone"])
def test_the_database_goes_away_before_it_has_moved(nas, other, monkeypatch, kind):
    """With its connection the lock is gone that tells the others to leave this move alone. One of them sees that nothing has moved,
    and calls it off: what was kept about a file in the Trash goes back to its place in there. And then the file comes out."""
    from onenas import db, organize
    way = KINDS[kind][0](nas, "K0", "")
    known = getattr(way, "known", None) or {i: way.knows(i) for i in way.files}
    real, cut = organize._transfer, []

    def transfer(*a):
        if not cut:
            cut.append(1)
            with db._open() as c:
                c.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = current_database() AND pid <> pg_backend_pid()")
            assert elsewhere(other, nas, "organize.recover(c)") == 0 and _rows("SELECT * FROM moving") == []
        real(*a)
    with monkeypatch.context() as m:
        m.setattr(organize, "_transfer", transfer)
        try:
            carry_out(way.do, nas)
        except Exception:                           # the page may say that something went wrong
            pass
    assert cut
    _settle(monkeypatch, kind.startswith("folder"))
    _settled(nas, way, known, "", False)


@pytest.mark.parametrize("kind", ["put_back", "folder_put_back", "folder_trash_undone"])
def test_what_is_kept_couldnt_go_ahead(nas, monkeypatch, kind):
    """The database had something else to do there, and says no to that alone. The file has come out of the Trash all the same."""
    from onenas import organize
    way = KINDS[kind][0](nas, "K0", "")
    follow, no = organize.follow, []
    with monkeypatch.context() as m:
        m.setattr(organize, "follow", lambda *a: follow(*a) if no else no.append(a) or 0)
        carry_out(way.do, nas)
    assert no
    _settle(monkeypatch, kind.startswith("folder"))
    _settled(nas, way, way.known, "", False)


@pytest.mark.parametrize("kind", ["filed", "undone", "put_back_undone"])
def test_the_next_one_of_that_name_has_come_since(nas, other, monkeypatch, kind):
    """A scanner calls everything it makes scan.jpg, and goes on while OneNAS is being updated. So what's there by that name isn't what
    was just on its way when OneNAS was stopped: it would get all that's known about that one, and that one nothing."""
    from onenas import files, organize
    way = KINDS[kind][0](nas, "K0", "")
    [(i, (old, new))] = way.files.items()
    known = _about(i)
    known[1].pop("suggestions", None)
    stops(other, nas, "_record", way.do)
    _write(old, b"the next one, and not as long")
    _settle(monkeypatch)
    if organize._trashed(new):
        assert _kept() == [new] and nas.post("/api/trash/restore", json={"paths": [new]}).json()["errors"] == []
        files._finish()
        _scan()
        new = old.replace(".jpg", " (2).jpg")
    now = _about(i)
    now[1].pop("suggestions", None)
    assert _at(new) == i and now == known and _places()[0][way.holds[i]] == [new]
    assert _rows("SELECT sensitive, title FROM items WHERE path = %s", old) == [{"sensitive": None, "title": None}]


# ---------------------------------------------------------------- a file, and the folder it goes into
FOLDER = {"trash": "cl.post('/api/fs/trash', json={'folders': ['C/Box']})", "rename": "cl.post('/api/fs/rename', json={'path': 'C/Box', 'name': 'Case'})",
          "move": "cl.post('/api/fs/move', json={'folders': ['C/Box'], 'to': 'C/To'})", "undo": ""}


@pytest.mark.parametrize("last", ["the file", "the folder", "the file, by recover"])
@pytest.mark.parametrize("was", ["C/In/y.jpg", "C/Box/x.jpg"], ids=["filed into it", "renamed in it"])
@pytest.mark.parametrize("act", FOLDER)
def test_a_file_that_came_into_a_folder_as_that_went(nas, other, monkeypatch, act, was, last):
    """The folder is written down, and before it goes a file gets a place in it. Then it goes, with the file, before that one is
    recorded: its row would get a place where nothing is, and what's known about it be forgotten at the next scan."""
    from onenas import files, organize
    a = _known("C/Box/a.jpg")
    os.makedirs(_full("C/To"))
    do = FOLDER[act]
    if act == "undo":                               # "Put back" is undone: it goes into the Trash again
        _trash(nas, folders=["C/Box"])
        assert nas.post("/api/trash/restore", json={"paths": ["_to_delete/C/Box"]}).json()["restored"] == 1
        do = f"cl.post('/api/moves/{_move_id()}/undo')"
    y = _known(was)
    known = {i: _about(i) for i in (a, y)}
    file_in = (f"cl.post('/api/fs/move', json={{'item_ids': [{y}], 'to': 'C/Box'}})" if was == "C/In/y.jpg" else
               f"cl.post('/api/fs/rename', json={{'item_id': {y}, 'name': 'y.jpg'}})")
    with monkeypatch.context() as m:
        folder = Hold(m, organize, "_go", lambda c, mv, *x: mv["from_path"] == "C/Box")
        its_record = Hold(m, organize, "_record", lambda c, mv, *x, **k: mv["from_path"] == "C/Box")
        file = Hold(m, organize, "_record", lambda c, mv, *x, **k: mv["from_path"] == was)
        one, two = (threading.Thread(target=carry_out, args=(d, nas)) for d in (do, file_in))
        one.start()
        assert folder.came.wait(30)
        if last == "the file, by recover":          # in the other process, which stops dead
            stops(other, nas, "_record", file_in)
        else:
            two.start()
            assert file.came.wait(30)
        folder.on.set()
        assert its_record.came.wait(30)
        for h, t in ((its_record, one), (file, two))[::-1 if last == "the folder" else 1]:
            h.on.set()
            if t.ident:
                t.join(60)
    _settle(monkeypatch, True)
    [there] = _places()[0][f"what {was} holds".encode()]
    assert there == {"trash": "_to_delete/C/Box/y.jpg", "rename": "C/Case/y.jpg", "move": "C/To/Box/y.jpg", "undo": "_to_delete/C/Box/y.jpg"}[act]
    if organize._trashed(there):
        [e] = nas.get("/api/trash").json()["items"]
        assert (e["path"], e["folder"], e["files"]) == ("_to_delete/C/Box", True, 2) and _kept() == ["_to_delete/C/Box/a.jpg", "_to_delete/C/Box/y.jpg"]
        assert nas.post("/api/trash/restore", json={"paths": [e["path"]]}).json()["errors"] == []
        files._finish()
        there = "C/Box/y.jpg"
    _scan()
    assert (_at(os.path.dirname(there) + "/a.jpg"), _at(there)) == (a, y) and {i: _about(i) for i in (a, y)} == known


def test_a_file_that_was_taken_out_of_a_folder_as_that_went(nas, monkeypatch):
    """The other way round: it's out of there, and not recorded yet, as its folder is put into the Trash. It's no part of that."""
    from onenas import organize
    a, y = _known("C/Box/a.jpg"), _known("C/Box/y.jpg")
    known = _about(y)
    os.makedirs(_full("C/To"))
    with monkeypatch.context() as m:
        folder = Hold(m, organize, "_go", lambda c, mv, *x: mv["from_path"] == "C/Box")
        file = Hold(m, organize, "_record", lambda c, mv, *x, **k: mv["from_path"] == "C/Box/y.jpg")
        one, two = (threading.Thread(target=carry_out, args=(d, nas)) for d in (FOLDER["trash"], f"cl.post('/api/fs/move', json={{'item_ids': [{y}], 'to': 'C/To'}})"))
        one.start()
        assert folder.came.wait(30)
        two.start()
        assert file.came.wait(30)
        folder.on.set()
        one.join(60)
        assert _kept() == ["_to_delete/C/Box/a.jpg"]
        file.on.set()
        two.join(60)
    _settle(monkeypatch, True)
    assert _at("C/To/y.jpg") == y and _about(y) == known and _at("C/Box/a.jpg") is None and a


def test_what_was_kept_for_a_move_that_came_too_late(nas, monkeypatch):
    """A file is filed at the very moment somebody puts it into the Trash. What was copied for the Trash by then is of no use: the next
    file of that name, a scanner's, was given all of it, with the number of the first and the mark that it's sensitive."""
    from onenas import files, organize
    x = _known("C/In/scan.jpg")
    known = _about(x)
    os.makedirs(_full("C/To"))
    with monkeypatch.context() as m:
        late = Hold(m, organize, "_go", lambda c, mv, *a: mv["what"] == "trash")
        one = threading.Thread(target=carry_out, args=(f"cl.post('/api/fs/trash', json={{'item_ids': [{x}]}})", nas))
        one.start()
        assert late.came.wait(30)
        assert nas.post("/api/fs/move", json={"item_ids": [x], "to": "C/To"}).json() == {"moved": 1, "errors": []}
        late.on.set()
        one.join(60)
    assert _at("C/To/scan.jpg") == x and _about(x) == known and _kept() == []
    _trash(nas, x)
    assert nas.post("/api/trash/delete", json={"paths": ["_to_delete/C/To/scan.jpg"]}).json()["deleted"] == 1
    _write("C/In/scan.jpg", b"the next one")
    _scan()
    files._settle_moves()
    now = _at("C/In/scan.jpg")
    assert now not in (None, x) and _rows("SELECT sensitive, title FROM items WHERE id = %s", now) == [{"sensitive": None, "title": None}]


# ---------------------------------------------------------------- what isn't there right now
@pytest.mark.parametrize("many", [True, False], ids=["a big library", "a small one"])
@pytest.mark.parametrize("kind", ["filed", "folder_renamed", "folder_trashed", "folder_put_back"])
def test_the_main_folder_isnt_there_yet_after_a_power_cut(nas, other, monkeypatch, kind, many):
    """It's encrypted, and opened with a password that somebody has to type: until then the NAS has an empty folder in its place. The
    file that was on its way is neither here nor there then, and what's written down about that has to wait."""
    from onenas import config, db, files, organize
    for n in range(25 if many else 0):
        _write(f"Old/{n}.txt")
    way = KINDS[kind][0](nas, "K0", "")
    known = getattr(way, "known", None) or {i: way.knows(i) for i in way.files}
    _scan()
    _run("UPDATE items SET added_at = now() - interval '1 year' WHERE path LIKE 'Old/%%'")
    stops(other, nas, "_record", way.do)
    root = config.DATA_ROOT
    os.rename(root, root + "-shut")
    os.makedirs(root)
    if many:
        _write("Inbox/sent meanwhile.txt")
    for _ in range(3):
        with db.connect() as c:
            assert organize.recover(c) == 0
        files._settle_moves()
        assert files.empty_old() == 0
    shutil.rmtree(root)
    os.rename(root + "-shut", root)
    _settle(monkeypatch, kind.startswith("folder"))
    _settled(nas, way, known, "", False)


def test_what_was_on_a_drive_doesnt_wait_for_the_main_folder(nas, monkeypatch):
    """Somebody has all the files on an added drive, and nothing in the main folder. A file that was cut short there, and that they have
    deleted from another computer since, isn't on its way for ever: a scan would keep it on the list."""
    from onenas import db, organize, storage
    monkeypatch.setattr(storage, "_is_mounted", lambda full: True)
    shutil.rmtree(_full("T1"))
    _rows("INSERT INTO moving (what, from_path, to_path) VALUES ('file', %s, %s) RETURNING id", f"{DISK}/a.jpg", f"{DISK}/b.jpg")
    with db.connect() as c:
        db.set_state(c, "drives", json.dumps([{"path": "/volume2", "name": DISK}]))
        assert os.listdir(_full("")) == [DISK] and organize.recover(c) == 1
    assert _rows("SELECT * FROM moving") == []


def test_the_biggest_folder_of_all_had_just_got_another_name(nas, other, monkeypatch):
    """None of the files that OneNAS has known longest is where it was, then. The main folder is there all the same."""
    from onenas import changes, db, organize, scanner
    ids = [_known(f"Everything/{n}.jpg") for n in range(25)]
    _write("Else/x.txt")
    stops(other, nas, "_record", "cl.post('/api/fs/rename', json={'path': 'Everything', 'name': 'All of it'})")
    with db.connect() as c:
        scanner.look_first(c)
        assert not changes.held(c) and organize.recover(c) == 1
    assert [_at(f"All of it/{n}.jpg") for n in range(25)] == ids


def test_nothing_is_moved_onto_a_drive_that_isnt_there(nas, monkeypatch):
    """The folder it leaves on the NAS is empty, and there: what's put into it is out of sight as soon as the drive is back."""
    from onenas import config, db, intake, organize, storage
    monkeypatch.setattr(storage, "_is_mounted", lambda full: True)              # Docker has mounted that empty folder
    ids = {n: _known(f"{DISK}/{n}.jpg") for n in ("trashed", "moved", "filed")}
    _trash(nas, ids["trashed"])
    os.makedirs(_full("C/To"))
    assert nas.post("/api/fs/move", json={"item_ids": [ids["moved"]], "to": "C/To"}).json()["errors"] == []
    moved = _move_id()
    x, box = _known("C/x.jpg"), _known("C/Box/a.jpg")
    s = _rows("INSERT INTO suggestions (item_id, from_path, to_path) VALUES (%s, 'C/x.jpg', %s) RETURNING id", x, f"{DISK}/x.jpg")[0]["id"]
    away = _full(DISK) + "-away"
    os.rename(_full(DISK), away)
    os.makedirs(_full(DISK))
    with db.connect() as c:
        db.set_state(c, "drives", json.dumps([{"path": "/volume2", "name": DISK}]))
    why = "The drive it goes to isn't connected right now"
    r = nas.post("/api/trash/restore", json={"paths": [f"_to_delete/{DISK}/trashed.jpg"]})
    assert r.status_code == 409 and r.json()["detail"] == why
    r = nas.post(f"/api/moves/{moved}/undo")
    assert r.status_code == 409 and r.json()["detail"] == why
    assert nas.post("/api/fs/move", json={"item_ids": [x], "folders": ["C/Box"], "to": DISK}).json() == {"moved": 0, "errors": [f"C/x.jpg: {why}", f"C/Box: {why}"]}
    r = nas.post(f"/api/suggestions/{s}/approve", json={})
    assert r.status_code == 409 and r.json()["detail"] == why and _rows("SELECT status FROM suggestions WHERE id = %s", s) == [{"status": "pending"}]
    # What OneNAS files by itself isn't even tried: fifty of those would be tried again and again, and nothing after them ever filed
    second = _rows("INSERT INTO suggestions (item_id, from_path, to_path) VALUES (%s, 'C/Box/a.jpg', 'C/To/a.jpg') RETURNING id", box)[0]["id"]
    _run("UPDATE suggestions SET confidence = 1 WHERE status = 'pending'")
    tried = []
    with monkeypatch.context() as m, db.connect() as c:
        m.setattr(config, "AUTO_FILE", True)
        m.setattr(intake, "inbox_rel", lambda: "C")
        m.setattr(organize, "approve", lambda c, sid: tried.append(sid))
        intake.auto_file(c)
    assert tried == [second]
    assert os.listdir(_full(DISK)) == [] and _rows("SELECT * FROM moving") == []
    # and once it's back, all of that can be done
    os.rmdir(_full(DISK))
    os.rename(away, _full(DISK))
    assert nas.post("/api/trash/restore", json={"paths": [f"_to_delete/{DISK}/trashed.jpg"]}).json()["errors"] == []
    assert nas.post(f"/api/moves/{moved}/undo").status_code == 200 and nas.post(f"/api/suggestions/{s}/approve", json={}).status_code == 200
    assert nas.post("/api/fs/move", json={"folders": ["C/Box"], "to": DISK}).json() == {"moved": 1, "errors": []}
    assert [_at(f"{DISK}/{p}.jpg") for p in ("trashed", "moved", "x", "Box/a")] == [ids["trashed"], ids["moved"], x, box]


def test_a_new_drive_gets_its_first_file(nas, monkeypatch):
    """There's nothing on it, and that's how one that isn't connected looks. OneNAS knows of nothing on it either."""
    from onenas import db, storage
    x, box = _known("C/x.jpg"), _known("C/Box/a.jpg")
    os.unlink(_full(f"{DISK}/here.txt"))
    _scan()
    with db.connect() as c:
        db.set_state(c, "drives", json.dumps([{"path": "/volume2", "name": DISK}]))
        assert storage.offline(c) == [DISK]
    asks = {"item_ids": [x], "folders": ["C/Box"], "to": DISK}
    assert nas.post("/api/fs/move", json=asks).json()["moved"] == 0             # not mounted: that's the NAS's own folder
    monkeypatch.setattr(storage, "_is_mounted", lambda full: True)
    assert nas.post("/api/fs/move", json=asks).json() == {"moved": 2, "errors": []}
    assert (_at(f"{DISK}/x.jpg"), _at(f"{DISK}/Box/a.jpg")) == (x, box)


def test_the_drive_is_pulled_out_as_a_folder_is_copied_to_it(nas, monkeypatch):
    """The files are where they were. What was copied by then is on that drive, hidden, and in the way of nobody but whoever wonders
    what the drive is full of: it goes when the drive is back. Not what a move that's still going on is copying there."""
    from onenas import organize
    ids = _box("C/Box")
    known = {i: _about(i) for i in ids}
    os.makedirs(_full(f"{DISK}/To"))
    data, n, away = organize._copy_data, [], _full(DISK) + "-away"

    def pulled_out(src, dst):
        n.append(1)
        if len(n) == 2:
            os.rename(_full(DISK), away)
            os.makedirs(_full(DISK))
            raise OSError(errno.EIO, os.strerror(errno.EIO), dst)
        data(src, dst)
    monkeypatch.setattr(organize, "_copy_data", pulled_out)
    r = nas.post("/api/fs/move", json={"folders": ["C/Box"], "to": f"{DISK}/To"}).json()
    assert r["moved"] == 0 and len(r["errors"]) == 1 and _rows("SELECT * FROM moving") == []
    os.rmdir(_full(DISK))
    os.rename(away, _full(DISK))
    [left] = _places()[1]
    note = _rows("INSERT INTO moving (what, from_path, to_path) VALUES ('folder', 'C/Else', %s) RETURNING id", f"{DISK}/To/Else")[0]["id"]
    os.makedirs(_full(f"{DISK}/To/{organize.TMP}{note}/Else"))
    _scan()
    assert _places()[1] == [f"{organize.TMP}{note}"] and left != f"{organize.TMP}{note}"
    _settle(monkeypatch)
    assert _places()[1] == [] and [_at(f"C/Box/{f}.jpg") for f in ("a", "Deep/b", "c")] == ids and {i: _about(i) for i in ids} == known


def test_a_private_folder_gets_its_own_name_and_no_other(nas, other, monkeypatch):
    """Ann is Anna now, and OneNAS was stopped before her folder was. As that's finished after the start, she signs in, and for who has
    no folder yet one is made: hers isn't "Anna (2)" for that, which would be nobody's. It has its turn once more."""
    from onenas import accounts, db, organize
    uid = nas.post("/api/accounts", json={"name": "Ann", "password": "Another-Strong-Pass-88", "role": "editor"}).json()["id"]
    i = _known("Users/Ann/Letters/a.jpg")
    known = _renamed(_knows(i), "Ann", "Anna")
    stops(other, nas, "_transfer", f"cl.put('/api/accounts/{uid}', json={{'name': 'Anna'}})")
    transfer = organize._transfer
    with monkeypatch.context() as m, db.connect() as c:
        m.setattr(organize, "_transfer", lambda *a: (accounts.ensure_home("Anna"), transfer(*a)))
        assert organize.recover(c) == 0
    _settle(monkeypatch)
    assert os.listdir(_full("Users")) == ["Anna"] and _at("Users/Anna/Letters/a.jpg") == i and _knows(i) == known


# ---------------------------------------------------------------- the disk has it before the database does
@pytest.mark.parametrize("kind", ["filed", "renamed", "folder_renamed", "folder_trashed", "folder_put_back", "undone"])
def test_a_move_is_on_the_disk_before_its_told(nas, monkeypatch, kind):
    """A disk writes down a new name when it gets round to it, up to half a minute later, and the database at once. After a power cut
    in between, the file was where it had been, and OneNAS looked for it at its new place, and forgot it."""
    from onenas import organize
    way = KINDS[kind][0](nas, "K0", "")
    written, open_, real = [], {}, {n: getattr(os, n) for n in ("open", "rename", "fsync")}

    def opens(path, *a, **k):
        fd = real["open"](path, *a, **k)
        open_[fd] = path
        return fd

    def renames(a, b, *x, **k):
        real["rename"](a, b, *x, **k)
        written.extend(["renamed", os.path.dirname(a), os.path.dirname(b)])

    def flushes(fd):
        written[:] = [w for w in written if w != open_.get(fd)]
        return real["fsync"](fd)
    record, left = organize._record, []
    monkeypatch.setattr(organize, "_record", lambda *a, **k: (left.append(list(written)), record(*a, **k))[1])
    for n, f in (("open", opens), ("rename", renames), ("fsync", flushes)):
        monkeypatch.setattr(os, n, f)
    carry_out(way.do, nas)
    assert left == [["renamed"]]


# ---------------------------------------------------------------- written into while it's copied
@pytest.mark.parametrize("when", ["as it's read", "before the original goes"])
@pytest.mark.parametrize("alone", [True, False], ids=["a file", "in a folder"])
def test_a_file_that_a_program_writes_into_while_its_copied(nas, monkeypatch, when, alone):
    """A container that VeraCrypt keeps files in, say: as big as ever whatever is put into it, and when it's closed it gets the date back
    that it had. A copy with half of the one and half of the other, or without what was saved last, isn't what the original goes for."""
    from onenas import organize
    image, other_one = "C/Box/image.hc", _known("C/Box/a.jpg")
    i = _known(image)
    old, new, had = b"1" * 40, b"2" * 40, _full(image)
    _write(image, old)
    _scan()
    os.makedirs(_full(f"{DISK}/To"))

    def writes():
        st = os.stat(had)
        with open(had, "r+b") as f:
            f.write(new)
        os.utime(had, ns=(st.st_atime_ns, st.st_mtime_ns))
    data, put = organize._copy_data, organize._give
    if when == "as it's read":
        monkeypatch.setattr(organize, "_copy_data", lambda src, dst: (data(src, dst), src == had and writes())[0])
    else:
        monkeypatch.setattr(organize, "_give", lambda part, dst: (put(part, dst), writes())[0])
    r = nas.post("/api/fs/move", json={**({"item_ids": [i]} if alone else {"folders": ["C/Box"]}), "to": f"{DISK}/To"}).json()
    _settle(monkeypatch)
    there = _places()[0]
    assert there[new] == [image] and (alone or when == "before the original goes" or old not in there)
    if alone or when == "as it's read":
        assert r["moved"] == 0 and r["errors"][0].endswith("image.hc changed while it was being copied") and old not in there
        assert _at(image) == i and _at("C/Box/a.jpg") == other_one
