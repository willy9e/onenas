"""A move that meets something else (organize.py): another move, a database connection that's gone, a drive or the whole main folder
that isn't there, a power cut, a program that writes into a file while it's copied. Each file is there once, the index says where, and
what was known about it is with it."""
import contextlib
import errno
import json
import os
import shutil
import subprocess
import sys
import threading
import time

import pytest
from test_fixes_t1 import _at, _full, _kept, _known, _knows, _renamed, _rows, _run, _scan, _trash, _write, cl  # noqa: F401 (cl is a fixture)
from test_fixes_x4 import _anon, _link, _phone
from test_fixes_y12 import EXPLICIT, _all_jobs, _file, _found, _not_mounted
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
                while not self.on.wait(0.1):
                    assert getattr(where, name) is held, "the test is over"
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


def _cut():
    """All connections to the database are gone, and what they had locked isn't any more."""
    from onenas import db
    with db._open() as c:
        c.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = current_database() AND pid <> pg_backend_pid()")


def _cut_as(m, name, meanwhile, cuts=True):
    """They're cut as it comes to `name` first, and somebody else does something right then. Whether it did."""
    from onenas import organize
    real, cut = getattr(organize, name), []

    def held(*a, **k):
        if not cut:
            cut.append(1)
            if cuts:
                _cut()
            meanwhile()
        return real(*a, **k)
    m.setattr(organize, name, held)
    return cut


@pytest.mark.parametrize("act", ["a file", "a folder", "trashed", "a folder trashed", "put back", "undone"])
def test_the_others_go_on_with_it_before_the_database_is_back(nas, other, monkeypatch, act):
    """The connection is cut when it has just moved. The other container has something to do at that place: it takes the move for one that
    was cut short, records it, and goes on, so that the file is somewhere else again. Who had moved it had a connection again a second later,
    and wrote down where it had put it. No file was there, and what was known about it was forgotten."""
    i = _known("C/Box/x.jpg")
    known = _about(i)
    os.makedirs(_full("C/To"))
    if act == "put back":
        _trash(nas, folders=["C/Box"])
    if act == "undone":
        assert nas.post("/api/fs/move", json={"item_ids": [i], "to": "C/To"}).json()["moved"] == 1
    named = lambda path: f"cl.post('/api/fs/rename', json={{'path': '{path}', 'name': 'Case'}})"
    back = lambda path: f"cl.post('/api/trash/restore', json={{'paths': ['_to_delete/{path}']}})"
    url, body, then, now = {
        "a file": ("/api/fs/move", {"item_ids": [i], "to": "C/To"}, named("C/To"), "C/Case/x.jpg"),
        "a folder": ("/api/fs/move", {"folders": ["C/Box"], "to": "C/To"}, named("C/To/Box"), "C/To/Case/x.jpg"),
        "trashed": ("/api/fs/trash", {"item_ids": [i]}, back("C/Box/x.jpg"), "C/Box/x.jpg"),
        "a folder trashed": ("/api/fs/trash", {"folders": ["C/Box"]}, back("C/Box"), "C/Box/x.jpg"),
        "put back": ("/api/trash/restore", {"paths": ["_to_delete/C/Box"]}, named("C/Box"), "C/Case/x.jpg"),
        "undone": (f"/api/moves/{_move_id()}/undo", {}, named("C/Box"), "C/Case/x.jpg")}[act]
    with monkeypatch.context() as m:
        cut = _cut_as(m, "_record", lambda: elsewhere(other, nas, then))
        with contextlib.suppress(Exception):        # the page may say that something went wrong
            nas.post(url, json=body)
    assert cut
    _settle(monkeypatch)
    assert _places()[0][b"what C/Box/x.jpg holds"] == [now] and _at(now) == i and _about(i) == known
    assert _kept() == [] and _rows("SELECT * FROM moving") == []


@pytest.mark.parametrize("act", ["trashed", "a folder trashed", "put back", "a folder put back", "undone", "moved"])
def test_two_do_the_same_at_the_same_moment(nas, other, monkeypatch, act):
    """The other process came and went right after this one had looked at the places, and before it wrote its note. What was kept about
    the file since then was taken for something about an earlier one of that name, and was gone."""
    i = _known("C/Box/x.jpg")
    known = _about(i)
    os.makedirs(_full("C/To"))
    file, folder = {"item_ids": [i]}, {"folders": ["C/Box"]}
    if "back" in act or act == "undone":
        assert nas.post("/api/fs/trash", json=folder if "folder" in act else file).json()["errors"] == []
    gone, not_there = "source no longer exists", "not in the Trash any more"
    url, body, says = {
        "trashed": ("fs/trash", file, gone), "a folder trashed": ("fs/trash", folder, '"trashed":0'), "moved": ("fs/move", {**file, "to": "C/To"}, gone),
        "put back": ("trash/restore", {"paths": ["_to_delete/C/Box/x.jpg"]}, not_there),
        "a folder put back": ("trash/restore", {"paths": ["_to_delete/C/Box"]}, not_there), "undone": (f"moves/{_move_id()}/undo", {}, gone)}[act]
    moves = len(_rows("SELECT * FROM moves"))
    with monkeypatch.context() as m:
        came = _cut_as(m, "_begin", lambda: elsewhere(other, nas, f"cl.post('/api/{url}', json={body!r})"), False)
        r = nas.post(f"/api/{url}", json=body)
    assert came and says in r.text, r.text
    _settle(monkeypatch)
    assert len(_rows("SELECT * FROM moves")) == moves + (act != "undone")       # (what's undone has its own row)
    now = "C/To/x.jpg" if act == "moved" else "C/Box/x.jpg"
    if act.endswith("trashed"):
        assert _places()[0][b"what C/Box/x.jpg holds"] == [f"_to_delete/{now}"]
        assert nas.post("/api/trash/restore", json={"paths": ["_to_delete/C/Box" if "folder" in act else f"_to_delete/{now}"]}).json()["errors"] == []
    assert _places()[0][b"what C/Box/x.jpg holds"] == [now] and _at(now) == i and _about(i) == known and _kept() == []


@pytest.mark.parametrize("act", ["trashed", "moved", "renamed", "approved"])
def test_the_next_scan_comes_while_somebody_waits_for_the_one_before(nas, monkeypatch, act):
    """scan.jpg is just being filed, and somebody who still sees it where it was wants something with it. By the time that has its turn the
    scanner has made the next scan.jpg: that one went, and what's known about the first was said of it, or was gone."""
    from onenas import db, organize
    i = _known("C/In/scan.jpg")
    os.makedirs(_full("C/To"))
    os.makedirs(_full("C/Else"))
    s = _rows("INSERT INTO suggestions (item_id, from_path, to_path) VALUES (%s, 'C/In/scan.jpg', 'C/Else/scan.jpg') RETURNING id", i)[0]["id"]
    known = _about(i)
    hold, begin = Hold(monkeypatch, organize, "_record", lambda *a, **k: True), organize._begin

    def files_it():
        with db.connect() as c:
            organize.move(c, "C/In/scan.jpg", "C/To/scan.jpg", item_id=i)
    one = threading.Thread(target=files_it)

    def begins(*a, **k):
        if threading.current_thread() is not one:
            hold.on.set()
        return begin(*a, **k)
    monkeypatch.setattr(organize, "_begin", begins)
    one.start()
    assert hold.came.wait(20)
    _write("C/In/scan.jpg", b"the next one, and longer")
    url, body = {"trashed": ("fs/trash", {"item_ids": [i]}), "moved": ("fs/move", {"item_ids": [i], "to": "C/Else"}),
                 "renamed": ("fs/rename", {"item_id": i, "name": "z.jpg"}), "approved": (f"suggestions/{s}/approve", {})}[act]
    r = nas.post(f"/api/{url}", json=body)
    one.join(20)
    assert ("That file isn't there any more" if act == "renamed" else "source no longer exists") in r.text, r.text
    _settle(monkeypatch)
    now = _about(i)
    known[1].pop("suggestions"), now[1].pop("suggestions")
    assert _places()[0][b"what C/In/scan.jpg holds"] == ["C/To/scan.jpg"] and _at("C/To/scan.jpg") == i and now == known
    assert _places()[0][b"the next one, and longer"] == ["C/In/scan.jpg"] and _at("C/In/scan.jpg") not in (None, i)


@pytest.mark.parametrize("name", ["_record", "_home_done"])
def test_a_private_folder_gets_its_name_once(nas, other, monkeypatch, name):
    """As above. Done twice, what others may see of it was taken for something about an earlier folder of that name."""
    uid, eva = _account(nas, "Dora"), _account(nas, "Eva")
    i = _known("Users/Dora/Letters/a.jpg")
    _run("INSERT INTO folder_shares (path, user_id, from_who) VALUES ('Users/Dora/Letters', %s, %s)", eva, f"user:{uid}")
    with monkeypatch.context() as m:
        cut = _cut_as(m, name, lambda: elsewhere(other, nas, "organize.recover(c)"), name == "_record")
        with contextlib.suppress(Exception):
            nas.put(f"/api/accounts/{uid}", json={"name": "Dorian"})
    assert cut
    _settle(monkeypatch)
    assert _at("Users/Dorian/Letters/a.jpg") == i and _rows("SELECT path FROM folder_shares WHERE user_id = %s", eva) == [{"path": "Users/Dorian/Letters"}]


def test_what_waits_for_a_folders_files_is_there_when_its_recorded_twice(nas, other, monkeypatch):
    """A folder is only just back from the Trash and goes on to another drive. The connection is cut as its originals go, and the other
    container records what there's to see of it. So what's known about its files was at the new place already, and was taken for something
    long gone there."""
    from onenas import files, organize
    ids = [_known(f"C/Box/{n}.jpg") for n in "xy"]
    known = {i: _about(i) for i in ids}
    _trash(nas, folders=["C/Box"])
    with monkeypatch.context() as m:
        m.setattr(organize, "put_back", lambda *a, **k: 0)
        assert nas.post("/api/trash/restore", json={"paths": ["_to_delete/C/Box"]}).json()["restored"] == 1
        cut = _cut_as(m, "_take_away", lambda: elsewhere(other, nas, "organize.put_back = lambda *a, **k: 0; organize.recover(c)"))
        with contextlib.suppress(Exception):
            nas.post("/api/fs/move", json={"folders": ["C/Box"], "to": DISK})
    assert cut and sorted(_kept()) == [f"{DISK}/Box/x.jpg", f"{DISK}/Box/y.jpg"]
    files._finish()
    _settle(monkeypatch)
    assert [_at(f"{DISK}/Box/{n}.jpg") for n in "xy"] == ids and {i: _about(i) for i in ids} == known and _kept() == []


def test_it_goes_right_after_somebody_saw_that_it_hadnt(nas, monkeypatch):
    """The connection was cut before it moved, so another one looks what became of it: nothing yet. It goes then, and is recorded, and that
    other one calls it off. What was known about a file in the Trash was taken to its old place with that, where there was none."""
    from onenas import db, organize
    i = _known("C/Box/x.jpg")
    known = _about(i)
    hold = Hold(monkeypatch, organize, "_transfer", lambda *a: True)
    one = threading.Thread(target=_trash, args=(nas, i))
    one.start()
    assert hold.came.wait(30)
    real = organize._call_off

    def off(*a):
        hold.on.set()
        one.join(60)
        real(*a)
    with db.connect() as c, monkeypatch.context() as m:
        [note] = _rows("SELECT * FROM moving")
        m.setattr(organize, "_call_off", off)
        organize._settle(c, dict(note, cut=True), set(), False)
    _settle(monkeypatch)
    assert _kept() == ["_to_delete/C/Box/x.jpg"] and _places()[0][b"what C/Box/x.jpg holds"] == _kept()
    assert nas.post("/api/trash/restore", json={"paths": _kept()}).json()["restored"] == 1 and _at("C/Box/x.jpg") == i and _about(i) == known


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
NOW = {"trash": "_to_delete/C/Box", "rename": "C/Case", "move": "C/To/Box", "undo": "_to_delete/C/Box"}


def _undoable(cl):
    """"Put back" is there to be undone: the folder goes into the Trash again with that."""
    _trash(cl, folders=["C/Box"])
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/C/Box"]}).json()["restored"] == 1
    return f"cl.post('/api/moves/{_move_id()}/undo')"


def _all_there(cl, act, files):
    """`files`: what each of them holds, what's known about it, and where it is by now. The folder comes back from the Trash first."""
    from onenas import files as f
    if NOW[act].startswith("_to_delete/"):
        [e] = cl.get("/api/trash").json()["items"]
        inside = [there for _, _, there in files.values() if there.startswith(NOW[act])]
        assert (e["path"], e["folder"], e["files"]) == (NOW[act], True, len(inside)) and _kept() == sorted(inside)
        assert cl.post("/api/trash/restore", json={"paths": [e["path"]]}).json()["errors"] == []
        f._finish()
    _scan()
    for i, (holds, known, there) in files.items():
        there = there.replace("_to_delete/C/Box", "C/Box")
        assert _places()[0][holds] == [there] and _at(there) == i and _about(i) == known, there


@pytest.mark.parametrize("file", ["filed into it", "renamed in it", "taken out of it", "put into the Trash"])
@pytest.mark.parametrize("act", FOLDER)
def test_a_file_has_its_turn_when_the_folder_is_through(nas, monkeypatch, act, file):
    """Its folder is just going elsewhere as somebody files, renames or deletes it. What it's filed into was gone the next moment, with the
    file, or its name was another one than what had just been put aside for the Trash: it was a file that nobody knew, in the end."""
    from onenas import organize
    a, x, y = _known("C/Box/a.jpg"), _known("C/Box/x.jpg"), _known("C/In/y.jpg")
    os.makedirs(_full("C/To"))
    do = _undoable(nas) if act == "undo" else FOLDER[act]
    there = {a: f"{NOW[act]}/a.jpg", x: f"{NOW[act]}/x.jpg", y: "C/In/y.jpg"}
    if file == "filed into it":
        there[y] = "C/Box/y.jpg"                    # which is a new one then, with nothing else in it
    all_of_it = {i: (f"what {p} holds".encode(), _about(i), there[i]) for i, p in ((a, "C/Box/a.jpg"), (x, "C/Box/x.jpg"), (y, "C/In/y.jpg"))}
    its = {"filed into it": f"cl.post('/api/fs/move', json={{'item_ids': [{y}], 'to': 'C/Box'}})",
           "renamed in it": f"cl.post('/api/fs/rename', json={{'item_id': {x}, 'name': 'z.jpg'}})",
           "taken out of it": f"cl.post('/api/fs/move', json={{'item_ids': [{x}], 'to': 'C/To'}})",
           "put into the Trash": f"cl.post('/api/fs/trash', json={{'item_ids': [{x}]}})"}[file]
    with monkeypatch.context() as m:
        folder = Hold(m, organize, "_go", lambda c, mv, *x: mv["from_path"] == "C/Box")
        one, two = (threading.Thread(target=carry_out, args=(d, nas)) for d in (do, its))
        one.start()
        assert folder.came.wait(30)
        two.start()
        two.join(0.5)
        assert two.is_alive() and _places()[0][b"what C/Box/x.jpg holds"] == ["C/Box/x.jpg"] and _places()[0][b"what C/In/y.jpg holds"] == ["C/In/y.jpg"]
        folder.on.set()
        for t in (one, two):
            t.join(60)
    _settle(monkeypatch, False)
    if file == "filed into it" and act in ("trash", "undo"):        # something is at its old place by now: it's put back beside that
        assert nas.post("/api/fs/rename", json={"path": "C/Box", "name": "Newer"}).status_code == 200
        all_of_it[y] = (*all_of_it[y][:2], "C/Newer/y.jpg")
    _all_there(nas, act, all_of_it)


def test_nobody_waits_long_for_what_takes_hours(nas, monkeypatch):
    """A folder is copied to another drive since five minutes, and a hundred files for it are approved. If each of them waited its half
    minute, the page would have its answer after an hour."""
    from onenas import organize
    x = _known("C/Box/x.jpg")
    with monkeypatch.context() as m:
        folder = Hold(m, organize, "_go", lambda c, mv, *x: mv["from_path"] == "C/Box")
        one = threading.Thread(target=carry_out, args=(FOLDER["rename"], nas))
        one.start()
        assert folder.came.wait(30)
        _run("UPDATE moving SET started_at = now() - interval '5 minutes'")
        began = time.monotonic()
        r = nas.post("/api/fs/rename", json={"item_id": x, "name": "z.jpg"})
        assert (r.status_code, r.json()["detail"]) == (409, organize.BUSY) and time.monotonic() - began < 5
        folder.on.set()
        one.join(60)
    assert _at("C/Case/x.jpg") == x


def test_an_old_one_thats_just_looked_at_isnt_taken_for_a_long_one(nas, monkeypatch):
    """A file was on its way out of the folder to a drive when the power went, and the drive isn't connected. What's noted about that is
    looked at again every hour, for a moment: who wants something with the folder right then isn't told to come back later."""
    from onenas import db, organize, storage
    a = _known("C/Box/a.jpg")
    monkeypatch.setattr(storage, "offline", lambda c: [DISK])
    [n] = _rows("""INSERT INTO moving (what, from_path, to_path, started_at) VALUES ('file', 'C/Box/x.jpg', %s, now() - interval '3 days') RETURNING id""", f"{DISK}/x.jpg")
    with db.connect() as c:
        assert organize._hold(c, n["id"])
        t = threading.Timer(0.4, lambda: organize._release(c, n["id"]))
        t.start()
        r = nas.post("/api/fs/rename", json={"path": "C/Box", "name": "Case"})
        t.join()
    assert r.status_code == 200 and _at("C/Case/a.jpg") == a, r.text


@pytest.mark.parametrize("why", ["the folder is on its way", "the drive isn't there"])
def test_what_files_by_itself_has_its_turn_again(nas, monkeypatch, why):
    """An automation, automatic filing and a yes in Review, for a folder that's just being copied somewhere else, or one on a drive that
    isn't connected. For an automation that was once and never again: "Didn't work". And what somebody had approved was gone from Review."""
    from onenas import automations, config, db, intake, organize, storage
    to = "C/Box" if why == "the folder is on its way" else DISK
    d, f = _known("C/In/duke.jpg"), _known("C/In/f.jpg")
    _known("C/Box/a.jpg")
    _run("DELETE FROM suggestions")
    _run("DELETE FROM automations")
    _run("UPDATE items SET tags = '{}'")
    assert nas.post("/api/automations", json={"name": "Duke", "match": {"field": "name", "pattern": "duke"}, "actions": {"folder": to, "add_tags": ["bill"]}}).status_code == 200
    _run("UPDATE automations SET since = '2000-01-01'")
    s = _rows("INSERT INTO suggestions (item_id, from_path, to_path, confidence) VALUES (%s, 'C/In/f.jpg', %s, 1) RETURNING id", f, f"{to}/f.jpg")[0]["id"]
    monkeypatch.setattr(config, "AUTO_FILE", True)
    monkeypatch.setattr(intake, "inbox_rel", lambda: "C/In")

    def by_itself():
        with db.connect() as c:
            return automations.next_batch(c), intake.auto_file(c)
    with monkeypatch.context() as m:
        if to == DISK:
            m.setattr(storage, "away", lambda c, rel: rel.split("/")[0] == DISK)
            m.setattr(automations, "matches", lambda *a: pytest.fail("the files are read, with all their text, every ten seconds until it's back"))
        else:
            folder = Hold(m, organize, "_go", lambda c, mv, *x: mv["from_path"] == "C/Box")
            one = threading.Thread(target=carry_out, args=(FOLDER["rename"], nas))
            one.start()
            assert folder.came.wait(30)
            m.setattr(organize, "TURN", 0)
        assert by_itself() == (0, 0) and _rows("SELECT * FROM automation_runs WHERE matched") == []
        r = nas.post(f"/api/suggestions/{s}/approve", json={})
        assert r.status_code == 409 and r.json()["detail"] == ("The drive it goes to isn't connected right now" if to == DISK else organize.BUSY)
        assert _rows("SELECT status FROM suggestions") == [{"status": "pending"}] and _rows("SELECT tags FROM items WHERE id = %s", d) == [{"tags": []}]
        if to != DISK:
            folder.on.set()
            one.join(60)
    assert by_itself() == (1, 1)
    now = to if to == DISK else "C/Case"            # both go along with their folder (accounts.folder_moved)
    assert (_at(f"{now}/duke.jpg"), _at(f"{now}/f.jpg")) == (d, f) and _rows("SELECT tags FROM items WHERE id = %s", d) == [{"tags": ["bill"]}]


@contextlib.contextmanager
def _on_its_way(src, to, what="folder"):
    """The folder is just going there, for somebody else, and stays where it was in the end. (What's a file is on its way as if for the
    other container: only the note says so.)"""
    from onenas import db, organize
    came, on = threading.Event(), threading.Event()

    def goes():
        with db.connect() as c, organize._noted(c, what, src, to) as m:
            came.set()
            on.wait(60)
            organize._call_off(c, m)
    t = threading.Thread(target=goes)
    t.start()
    try:
        assert came.wait(30)
        yield
    finally:
        on.set()
        t.join(60)


@pytest.mark.parametrize("when", ["before its turn", "as it's read"])
@pytest.mark.parametrize("how", ["asked for", "in the inbox"])
def test_a_scan_in_a_folder_thats_on_its_way_is_made_searchable_later(nas, monkeypatch, how, when):
    """It takes longer than half a minute, to another drive. The scan was one that couldn't be made searchable, then, and stayed one."""
    from onenas import config, db, intake, organize
    x = _known("C/Box/scan.jpg")
    if how == "asked for":
        _run("UPDATE items SET ocr_state = 'queued' WHERE id = %s", x)
    monkeypatch.setattr(config, "OCR_INBOX", True)
    monkeypatch.setattr(intake, "inbox_rel", lambda: "C/Box")
    monkeypatch.setattr(intake, "SETTLE_SECONDS", -1)
    monkeypatch.setattr(organize, "TURN", 0)
    does, read, real, going = (intake.process_queue if how == "asked for" else intake.process_inbox), [], intake._ocrmypdf, []

    def reads(*a, **k):
        if when == "as it's read" and not read:
            going.append(_on_its_way("C/Box", "C/Case"))
            going[0].__enter__()
        read.append(a)
        real(*a, **k)
    monkeypatch.setattr(intake, "_ocrmypdf", reads)
    with db.connect() as c:
        with _on_its_way("C/Box", "C/Case") if when == "before its turn" else contextlib.nullcontext():
            does(c)
            assert len(read) == (when == "as it's read") and _at("C/Box/scan.jpg") == x and does(c) == 0 and len(read) < 2
        if going:
            going[0].__exit__(None, None, None)
        assert _rows("SELECT ocr_state FROM items WHERE id = %s", x) == [{"ocr_state": "queued" if how == "asked for" else None}]
        assert does(c) == 1
    assert _at("C/Box/scan.pdf") == x and os.path.isfile(_full("_originals/C/Box/scan.jpg")) and _rows("SELECT * FROM moving") == []


@pytest.mark.parametrize("way", ["into it", "out of it"])
@pytest.mark.parametrize("act", FOLDER)
def test_a_folder_goes_elsewhere_while_a_file_of_it_has_to_wait(nas, other, monkeypatch, act, way):
    """OneNAS was stopped right after a file had got into a folder, or out of it to another drive, and what's noted about that can't be
    settled yet: the drive isn't connected, or a backup was restored and nobody has said that the files are here. The folder goes
    elsewhere meanwhile, with what's in it."""
    from onenas import db, files, storage
    a, x = _known("C/Box/a.jpg"), _known("C/In/x.jpg" if way == "into it" else "C/Box/x.jpg")
    os.makedirs(_full("C/To"))
    do = _undoable(nas) if act == "undo" else FOLDER[act]
    holds = {i: (f"what {_rows('SELECT path FROM items WHERE id = %s', i)[0]['path']} holds".encode(), _about(i)) for i in (a, x)}
    stops(other, nas, "_record", f"cl.post('/api/fs/move', json={{'item_ids': [{x}], 'to': '{'C/Box' if way == 'into it' else DISK}'}})")
    with monkeypatch.context() as m, db.connect() as c:
        if way == "into it":
            db.set_state(c, "move_waiting", "1")
        else:
            m.setattr(storage, "offline", lambda c: [DISK])
        carry_out(do, nas)
        files._settle_moves()
        assert len(_rows("SELECT * FROM moving")) == 1
        db.set_state(c, "move_waiting", "")
    _settle(monkeypatch)
    _all_there(nas, act, {a: (*holds[a], f"{NOW[act]}/a.jpg"), x: (*holds[x], f"{NOW[act]}/x.jpg" if way == "into it" else f"{DISK}/x.jpg")})


@pytest.mark.parametrize("when", ["still waits", "is put back in the middle"])
@pytest.mark.parametrize("act", ["rename", "move", "undo"])
def test_a_file_thats_only_just_back_takes_along_what_waits_for_it(nas, monkeypatch, act, when):
    """What's known about a folder of thousands is back in the index a minute after the folder is. A scan that had read it before it went to the
    Trash has its files on the list by then, as new ones, and somebody goes on with one of those: it's the one that all of that is about."""
    from onenas import files, organize
    x = _known("C/Box/x.jpg")
    os.makedirs(_full("C/To"))
    if act == "undo":
        assert nas.post("/api/fs/move", json={"item_ids": [x], "to": "C/To"}).json()["moved"] == 1
        done, was = _move_id(), "C/To/x.jpg"
    else:
        done, was = 0, "C/Box/x.jpg"
    known = _about(x)
    _trash(nas, folders=[os.path.dirname(was)])
    real, go = organize.put_back, organize._go
    with monkeypatch.context() as m:
        m.setattr(organize, "put_back", lambda *a, **k: 0)
        assert nas.post("/api/trash/restore", json={"paths": ["_to_delete/" + os.path.dirname(was)]}).json()["restored"] == 1
        [new] = _rows("INSERT INTO items (path, name, ext, size, mtime) VALUES (%s, 'x.jpg', '.jpg', 1, now()) RETURNING id", was)
        if when == "is put back in the middle":
            m.setattr(organize, "_go", lambda c, *a: (real(c), go(c, *a))[1])
        r = nas.post(*{"rename": ("/api/fs/rename", ), "move": ("/api/fs/move", ), "undo": (f"/api/moves/{done}/undo", )}[act],
                     json={"rename": {"item_id": new["id"], "name": "z.jpg"}, "move": {"item_ids": [new["id"]], "to": "C/To"}, "undo": {}}[act])
        assert r.status_code == 200, r.text
    files._finish()
    _scan()
    now = {"rename": "C/Box/z.jpg", "move": "C/To/x.jpg", "undo": "C/Box/x.jpg"}[act]
    assert _at(now) == x and _about(x) == known and _kept() == [] and _places()[0][b"what C/Box/x.jpg holds"] == [now]
    assert act == "undo" or _rows("SELECT item_id FROM moves ORDER BY id DESC LIMIT 1") == [{"item_id": x if when != "still waits" else new["id"]}]


def test_one_that_goes_again_right_then_takes_nothing_from_the_others(nas, monkeypatch):
    """Files that somebody had approved in Review come back from the Trash, and one of them goes there again at that very moment. With that
    History knew of none of them any more that it was Review that had moved it."""
    from onenas import db, files, locked, organize
    ids, said = [_known(f"C/In/{n}.jpg") for n in "xy"], []
    for i, n in zip(ids, "xy"):
        said.append(_rows("INSERT INTO suggestions (item_id, from_path, to_path) VALUES (%s, %s, %s) RETURNING id", i, f"C/In/{n}.jpg", f"C/To/{n}.jpg")[0]["id"])
        assert nas.post(f"/api/suggestions/{said[-1]}/approve", json={}).status_code == 200
    _trash(nas, *ids)
    with monkeypatch.context() as m:
        m.setattr(organize, "put_back", lambda *a, **k: 0)
        assert nas.post("/api/trash/restore", json={"paths": ["_to_delete/C/To/x.jpg", "_to_delete/C/To/y.jpg"]}).json()["restored"] == 2
    real, going = locked.folders, []

    def goes(c):
        if not going and _at("C/To/y.jpg"):                 # both are in the index again, and the links are next
            second = db._open()
            going.extend([second, second.transaction()])
            going[1].__enter__()
            second.execute("DELETE FROM items WHERE id = %s", (ids[1],))
            going.append(threading.Timer(0.5, lambda: going[1].__exit__(None, None, None)))
            going[2].start()
        return real(c)
    monkeypatch.setattr(locked, "folders", goes)
    files._finish()
    going[2].join()
    going[0].close()
    assert _rows("SELECT suggestion_id FROM moves WHERE item_id = %s AND to_path = 'C/To/x.jpg'", ids[0]) == [{"suggestion_id": said[0]}]


# ---------------------------------------------------------------- the jobs that read what's there
def _read_new():
    from onenas import db, extract
    with db.connect() as c:
        return extract.process_batch(c)


@pytest.mark.parametrize("cut", [False, True], ids=["right then", "cut short"])
@pytest.mark.parametrize("act", ["renamed", "a folder renamed", "moved"])
def test_what_has_just_gone_elsewhere_isnt_taken_for_deleted(nas, other, monkeypatch, act, cut):
    """A document was saved again, and waits to be read. It has its new place, and that's not in the index yet: it was forgotten, with its
    tags, its albums and all. After a power cut that can take a while: its drive may have to be there first."""
    i = _known("C/Box/x.jpg")
    _run("UPDATE items SET status = 'new' WHERE id = %s", i)
    known = _knows(i)[1]
    os.makedirs(_full("C/To"))
    url, body, now = {"renamed": ("rename", {"item_id": i, "name": "y.jpg"}, "C/Box/y.jpg"), "a folder renamed": ("rename", {"path": "C/Box", "name": "Case"}, "C/Case/x.jpg"),
                      "moved": ("move", {"item_ids": [i], "to": "C/To"}, "C/To/x.jpg")}[act]
    if cut:
        stops(other, nas, "_record", f"cl.post('/api/fs/{url}', json={body!r})")
        _read_new()
        assert _read_new() == 0                 # what's left to do isn't tried over and over
    else:
        with monkeypatch.context() as m:
            came = _cut_as(m, "_record", _read_new, False)
            assert nas.post(f"/api/fs/{url}", json=body).status_code == 200 and came
    _settle(monkeypatch)
    assert _at(now) == i and _knows(i)[1] == known


@pytest.mark.parametrize("when", ["moved", "on its way", "the next one is there"])
def test_its_moved_as_a_job_gets_to_it(nas, monkeypatch, when):
    """The jobs that look into files take up some at a time. One that was filed before it had its turn isn't there any more: for good it was
    a photo with nobody in it, without words, with nothing to hide, and a scan or a recording that can't be read. Or the next one of its
    name was there by then, and what's in that was said of this one."""
    from onenas import db, extract, organize, reading, tasks
    go = _all_jobs(monkeypatch)
    holds = {"p.jpg": EXPLICIT, "memo.m4a": b"call the plumber", "letter.pdf": b"The party is on Saturday"}
    ids = {n: _file(f"In/{n}", b, status="new") for n, b in holds.items()}
    times, note, work, one = [], tasks.note, extract._work, threading.Lock()

    def moved(path, job):
        name = os.path.basename(path)
        if name in ids and path == _rows("SELECT path FROM items WHERE id = %s", ids[name])[0]["path"] and times.count((name, job)) < 2 and not _rows(
                "SELECT 1 FROM moving WHERE item_id = %s", ids[name]):
            times.append((name, job))
            with one, db.connect() as c, monkeypatch.context() as m:
                if when == "on its way":
                    m.setattr(organize, "_record_surely", lambda *a: False)
                organize.move(c, path, f"To/{len(times)}/{name}", item_id=ids[name])
            if when == "the next one is there":
                _write(path, b"something else")
    monkeypatch.setattr(tasks, "note", lambda path, *a, **k: (moved(path, sys._getframe(1).f_globals["__name__"].split(".")[-1]), note(path, *a, **k))[1])
    monkeypatch.setattr(extract, "_work", lambda row: (moved(row["path"], "work"), work(row))[1])
    monkeypatch.setattr(reading, "_needs_vision", lambda item: item["ext"] == ".pdf")
    for _ in range(90):
        with db.connect() as c:
            did = reading.process_batch(c, [])
        did = go() or did
        with db.connect() as c:
            if not organize.recover(c) and not did:
                break
    assert not did and {j for n, j in times} >= {"work", "extract", "reading", "sensitive", "faces", "photo_text", "similar", "pictures", "media_text"}
    text = {r["name"]: (r["text_content"].strip(), r["status"], r["path"][:3]) for r in _rows("SELECT name, text_content, status, path FROM items WHERE id = ANY(%s)", list(ids.values()))}
    assert text == {"p.jpg": ("a sign that says beach", "done", "To/"), "memo.m4a": ("Transcript:\ncall the plumber", "done", "To/"),
                    "letter.pdf": ("The party is on Saturday", "done", "To/")}
    assert _found()["p.jpg"] == {"sensitive": True, "words": True, "said": None, "phash": 5, "vector": True, "overview": None, "faces": 1, "faces_checked": True}


@pytest.mark.parametrize("what", ["the drive", "the main folder"])
def test_a_job_comes_by_before_a_scan_says_that_its_gone(nas, tmp_path, monkeypatch, what):
    """A drive is pulled out, or the main folder isn't there any more. Scans look for that, once an hour: until then what waited to be read
    was forgotten, with its tags, and a photo had nobody in it and nothing to hide."""
    from onenas import changes, db, scanner, storage
    monkeypatch.setattr(storage, "_is_mounted", lambda full: os.path.exists(os.path.join(full, "here.txt")))
    go = _all_jobs(monkeypatch)
    for n in range(25):
        _file(f"C/Old/{n}.txt", b"old")
    while go():
        pass
    at = DISK if what == "the drive" else "C"
    ids = _file(f"{at}/p.jpg", EXPLICIT), _file(f"{at}/new.txt", tags=["keep"], status="new")
    _run("UPDATE items SET added_at = now() - interval '1 day'")
    known, away = {i: _knows(i) for i in ids}, _pull_out()
    if what == "the drive":
        go()
        assert go() == {} and {i: _knows(i) for i in ids} == known              # nor is it tried over and over
        _back(away)
    else:
        _back(away)
        with monkeypatch.context() as m:
            _not_mounted(m, tmp_path)
            go()
            assert go() == {} and {i: _knows(i) for i in ids} == known
        with db.connect() as c:
            assert changes.held(c) is None and db.get_state(c, "scan_requested") == "1"        # nobody is asked anything: a scan looks at once
    _scan()
    while go():
        pass
    with db.connect() as c:
        assert changes.held(c) is None and scanner.main_away(c) is None
    assert _rows("SELECT status, tags FROM items WHERE id = %s", ids[1]) == [{"status": "extracted", "tags": ["keep"]}]
    assert _found()["p.jpg"] == {"sensitive": True, "words": True, "said": None, "phash": 5, "vector": True, "overview": None, "faces": 1, "faces_checked": True}


def test_who_misses_a_file_doesnt_say_that_a_drive_is_back(nas):
    """The last scan found another disk in a drive's place, and the jobs leave what's known there alone. The inbox's container can't see that.
    When it missed a file anywhere else, the drive was off that list, and the other disk's photos were taken for this one's."""
    from onenas import db, intake, scanner
    i = _known("C/x.pdf")
    _run("UPDATE items SET ocr_state = 'queued' WHERE id = %s", i)
    os.unlink(_full("C/x.pdf"))
    with db.connect() as c:
        scanner.note_away(c, [DISK])
        intake.process_queue(c)
        assert _rows("SELECT ocr_state FROM items WHERE id = %s", i) == [{"ocr_state": "failed"}] and scanner._noted(c, "volumes_away") == {DISK}


# ---------------------------------------------------------------- another way to the same place
@pytest.mark.parametrize("act", ["a file moved in", "a folder moved in", "approved", "a folder in it renamed", "a folder in it moved", "a folder in it trashed"])
@pytest.mark.parametrize("way", ["a link", "another spelling"])
def test_what_goes_there_another_way_is_known_there(nas, act, way):
    """Through a link to one of the NAS's folders, or with other capitals on a disk that doesn't tell them apart (a USB drive). A scan
    finds what's in there by the folder's own name only: what was moved under another wasn't found, and all that was known about it was
    gone."""
    x, b, i = _known("C/x.jpg"), _known("C/Box/b.jpg"), _known("Real/In/Sub/s.jpg")
    os.makedirs(_full("C/To"))
    if way == "a link":
        to = "C/Link"
        os.symlink(_full("Real/In"), _full(to))
    elif os.path.exists(_full(to := "real/in")):
        pass
    else:
        pytest.skip("this disk tells them apart")
    s = _rows("INSERT INTO suggestions (item_id, from_path, to_path) VALUES (%s, 'C/x.jpg', %s) RETURNING id", x, f"{to}/New/x.jpg")[0]["id"]
    known = {n: _about(n) for n in (x, b, i)}
    url, body, now = {
        "a file moved in": ("fs/move", {"item_ids": [x], "to": to}, "Real/In/x.jpg"), "a folder moved in": ("fs/move", {"folders": ["C/Box"], "to": to}, "Real/In/Box/b.jpg"),
        "approved": (f"suggestions/{s}/approve", {}, "Real/In/New/x.jpg"), "a folder in it renamed": ("fs/rename", {"path": f"{to}/Sub", "name": "Case"}, "Real/In/Case/s.jpg"),
        "a folder in it moved": ("fs/move", {"folders": [f"{to}/Sub"], "to": "C/To"}, "C/To/Sub/s.jpg"),
        "a folder in it trashed": ("fs/trash", {"folders": [f"{to}/Sub"]}, "Real/In/Sub/s.jpg")}[act]
    r = nas.post(f"/api/{url}", json=body)
    assert r.status_code == 200 and not r.json().get("errors"), r.text
    _scan()
    if act.endswith("trashed"):
        assert _at(now) is None
        r = nas.post("/api/trash/restore", json={"paths": [_rows("SELECT to_path FROM moves ORDER BY id DESC")[0]["to_path"]]})
        assert r.json() == {"restored": 1, "paths": ["Real/In/Sub"], "errors": []}
        _scan()
    if act == "approved":
        known[x][1]["suggestions"] = _about(x)[1]["suggestions"]
        assert known[x][1]["suggestions"][-1]["to_path"] == now
    assert _at(now) == (x if "x.jpg" in now else b if "b.jpg" in now else i) and {n: _about(n) for n in known} == known


def test_what_is_in_a_folder_already_stays_when_its_moved_there_through_a_link(nas):
    x, _ = _known("Real/In/x.jpg"), _known("Real/In/Sub/s.jpg")
    os.symlink(_full("Real/In"), _full("Real/Link"))
    assert nas.post("/api/fs/move", json={"item_ids": [x], "folders": ["Real/In/Sub"], "to": "Real/Link"}).json() == {"moved": 0, "errors": []}
    assert sorted(os.listdir(_full("Real/In"))) == ["Sub", "x.jpg"]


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


def test_its_pulled_out_right_before_a_file_goes_to_it(nas, monkeypatch):
    """OneNAS had just seen that it's there. The file was copied into the folder underneath then, and the original went."""
    from onenas import organize, storage
    monkeypatch.setattr(storage, "_is_mounted", lambda full: os.path.exists(os.path.join(full, "here.txt")))
    x, box = _known("C/x.jpg"), _known("C/Box/a.jpg")
    known = {i: _about(i) for i in (x, box)}
    go, away = organize._go, []
    for body in ({"item_ids": [x], "to": f"{DISK}/Deep/er"}, {"folders": ["C/Box"], "to": f"{DISK}/Deep/er"}):
        os.makedirs(_full(f"{DISK}/Deep/er"), exist_ok=True)
        with monkeypatch.context() as m:
            m.setattr(organize, "_go", lambda *a: (away.append(_pull_out()), go(*a))[1])
            r = nas.post("/api/fs/move", json=body).json()
        assert r["moved"] == 0 and "The drive it goes to isn't connected right now" in r["errors"][0], r
        assert _back(away.pop()) == []
    _settle(monkeypatch)
    assert (_at("C/x.jpg"), _at("C/Box/a.jpg")) == (x, box) and {i: _about(i) for i in known} == known


@pytest.mark.parametrize("act", ["the folder trashed", "moved", "renamed", "a file trashed", "a file moved", "a file renamed"])
def test_whats_under_a_drive_isnt_taken_for_whats_on_it(nas, monkeypatch, act):
    """While it isn't connected a phone goes on sending pictures: they're in a folder of the same name, on the NAS itself. Whoever moved that
    folder then, or put it into the Trash, took along what's known about all the files on the drive, and when that was back they were new ones."""
    ids = {n: _known(f"{DISK}/Phone/{n}.jpg") for n in "ab"}
    known = {i: _about(i) for i in ids.values()}
    os.makedirs(_full("C/To"))
    away = _pull_out(["Phone/a.jpg", "Phone/new.jpg"])
    folder, a = f"{DISK}/Phone", ids["a"]
    url, body = {"the folder trashed": ("trash", {"folders": [folder]}), "moved": ("move", {"folders": [folder], "to": "C/To"}),
                 "renamed": ("rename", {"path": folder, "name": "Pictures"}), "a file trashed": ("trash", {"item_ids": [a]}),
                 "a file moved": ("move", {"item_ids": [a], "to": "C/To"}), "a file renamed": ("rename", {"item_id": a, "name": "z.jpg"})}[act]
    r = nas.post(f"/api/fs/{url}", json=body)
    assert "The drive it's on isn't connected right now" in r.text, r.text
    _settle(monkeypatch)
    assert sorted(_back(away)) == ["Phone/a.jpg", "Phone/new.jpg"]
    _settle(monkeypatch)
    assert {n: _at(f"{folder}/{n}.jpg") for n in "ab"} == ids and {i: _about(i) for i in known} == known and _kept() == []


def test_its_pulled_out_right_before_a_folder_goes_from_it(nas, monkeypatch):
    """As above, but OneNAS had just seen that it's there. What goes is what's underneath, and what's known about the files on the drive stays."""
    from onenas import organize, storage
    monkeypatch.setattr(storage, "_is_mounted", lambda full: os.path.exists(os.path.join(full, "here.txt")))
    ids = {n: _known(f"{DISK}/Phone/{n}.jpg") for n in "ab"}
    known = {i: _about(i) for i in ids.values()}
    os.makedirs(_full("C"))
    go = organize._go
    for url, body in (("move", {"folders": [f"{DISK}/Phone"], "to": "C"}), ("trash", {"folders": [f"{DISK}/Phone"]})):
        away = []
        with monkeypatch.context() as m:
            m.setattr(organize, "_go", lambda *a: (away.append(_pull_out(["Phone/new.jpg"])), go(*a))[1])
            nas.post(f"/api/fs/{url}", json=body)
        _settle(monkeypatch)
        assert _back(away[0]) == []
        _settle(monkeypatch)
        assert {n: _at(f"{DISK}/Phone/{n}.jpg") for n in "ab"} == ids and {i: _about(i) for i in known} == known and _kept() == []


def test_its_pulled_out_as_a_scan_on_it_is_made_searchable(nas, monkeypatch):
    """The original is in _originals already, on the NAS, and the searchable copy can't be saved. It went back to where it was then: to the folder
    underneath, where nobody sees it once the drive is back. It waits for the drive."""
    from onenas import db, intake, organize, storage
    monkeypatch.setattr(storage, "_is_mounted", lambda full: os.path.exists(os.path.join(full, "here.txt")))
    i = _known(f"{DISK}/Scans/scan.pdf")
    known, holds = _about(i), open(_full(f"{DISK}/Scans/scan.pdf"), "rb").read()
    away = []

    def pulled(*a):
        away.append(_pull_out())
        raise OSError(errno.EIO, os.strerror(errno.EIO))
    with monkeypatch.context() as m, db.connect() as c:
        m.setattr(organize, "place", pulled)
        assert intake.convert_item(c, {"id": i, "path": f"{DISK}/Scans/scan.pdf"}) is False
        organize.recover(c)
    assert _places()[0][holds] == [f"_originals/{DISK}/Scans/scan.pdf"] and _back(away[0]) == []
    _settle(monkeypatch)
    assert _places()[0][holds] == [f"{DISK}/Scans/scan.pdf"] and _at(f"{DISK}/Scans/scan.pdf") == i and _about(i)[1] == known[1]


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


def _pull_out(underneath=()):
    """The other drive isn't connected any more, and OneNAS knows that. Where it was there's the empty folder that it leaves, or these
    files are in it, which came there since. Gives where the drive is now."""
    from onenas import db
    away = _full(DISK) + "-away"
    os.rename(_full(DISK), away)
    os.makedirs(_full(DISK))
    for rel in underneath:
        _write(f"{DISK}/{rel}", b"new")
    with db.connect() as c:
        db.set_state(c, "drives", json.dumps([{"path": "/volume2", "name": DISK}]))
    return away


def _back(away):
    """Connected again. What was put into the folder underneath meanwhile, which nobody sees now."""
    under = [os.path.relpath(os.path.join(d, n), _full(DISK)) for d, _, names in os.walk(_full(DISK)) for n in names]
    shutil.rmtree(_full(DISK))
    os.rename(away, _full(DISK))
    return under


@pytest.mark.parametrize("says", ["EIO", "ENOENT"])
def test_the_drive_is_pulled_out_as_a_folder_is_copied_to_it(nas, monkeypatch, says):
    """The files are where they were. What was copied by then is on that drive, hidden, and in the way of nobody but whoever wonders
    what the drive is full of: it goes when the drive is back. Not what a move that's still going on is copying there. (When the disk said
    that the folder it was copying to isn't there, OneNAS made it once more, underneath, and copied all of it there.)"""
    from onenas import db, files, organize
    ids = _box("C/Box")
    known = {i: _about(i) for i in ids}
    os.makedirs(_full(f"{DISK}/To"))
    data, n, away = organize._copy_data, [], _full(DISK) + "-away"

    def pulled_out(src, dst):
        n.append(1)
        if len(n) == 2:
            os.rename(_full(DISK), away)
            os.makedirs(_full(DISK))
            if says == "EIO":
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
    monkeypatch.setattr(files, "UNFINISHED_DAYS", 0)
    with db.connect() as c:                     # the scan says where it is, and the web container puts it into the Trash
        files.clear_unfinished(c)
    assert _places()[1] == [f"{organize.TMP}{note}"] and left != f"{organize.TMP}{note}"
    _settle(monkeypatch)
    assert _places()[1] == [] and [_at(f"C/Box/{f}.jpg") for f in ("a", "Deep/b", "c")] == ids and {i: _about(i) for i in ids} == known


@pytest.mark.parametrize("act", ["a file moved", "a folder moved", "a folder put back"])
def test_its_pulled_out_right_before_it_all_goes_there_in_one_step(nas, monkeypatch, act):
    """Once the drive is gone its folder is one of the NAS's own disk: nothing is copied any more, and what goes there is in it at once."""
    from onenas import organize, storage
    monkeypatch.setattr(storage, "_is_mounted", lambda full: os.path.exists(os.path.join(full, "here.txt")))
    back = act == "a folder put back"
    at = f"{DISK}/Box/x.jpg" if back else "C/Box/x.jpg"
    i = _known(at)
    known = _about(i)
    _known(f"{DISK}/other.jpg")
    os.makedirs(_full(f"{DISK}/To"))
    from onenas import db
    with db.connect() as c:
        db.set_state(c, "drives", json.dumps([{"path": "/volume2", "name": DISK}]))
    if back:
        _trash(nas, folders=[f"{DISK}/Box"])
    url, body = {"a file moved": ("fs/move", {"item_ids": [i], "to": f"{DISK}/To"}), "a folder moved": ("fs/move", {"folders": ["C/Box"], "to": f"{DISK}/To"}),
                 "a folder put back": ("trash/restore", {"paths": [f"_to_delete/{DISK}/Box"]})}[act]
    go, away = organize._go, []
    with monkeypatch.context() as m:
        m.setattr(organize, "_go", lambda *a: (away.append(_pull_out()), m.setattr(organize, "_rename", os.rename), go(*a)))
        r = nas.post(f"/api/{url}", json=body)
    assert "The drive it goes to isn't connected right now" in r.text, r.text
    assert _back(away.pop()) == []
    _settle(monkeypatch)
    if back:
        assert nas.post(f"/api/{url}", json=body).json()["errors"] == []
    _scan()
    assert _places()[0][f"what {at} holds".encode()] == [at] and _at(at) == i and _about(i) == known


def test_a_file_thats_called_back_goes_back_too(nas, monkeypatch):
    """The original changed while it was copied to another drive, so the copy is taken away again. The one of a file called "back" wasn't."""
    from onenas import organize
    _write("C/back", b"back it is")
    _scan()
    monkeypatch.setattr(organize, "_take_away", lambda *a: organize.MoveError("it changed"))
    assert nas.post("/api/fs/move", json={"item_ids": [_at("C/back")], "to": DISK}).json() == {"moved": 0, "errors": ["C/back: it changed"]}
    assert _places()[0][b"back it is"] == ["C/back"] and _places()[1] == []


def test_somebody_needs_whats_left_of_a_folder_while_the_drive_is_away(nas, other, monkeypatch):
    """A folder was on its way to the other drive, all of it was there, and the first of the originals had gone when the power went. After
    that the drive isn't connected, and somebody files something into what's left: what's known about those that had gone was gone too."""
    from onenas import storage
    monkeypatch.setattr(storage, "_is_mounted", lambda full: os.path.exists(os.path.join(full, "here.txt")))
    ids, y = _box("C/Box"), _known("C/y.jpg")
    known = {i: _about(i) for i in (*ids, y)}
    os.makedirs(_full(f"{DISK}/To"))
    stops(other, nas, "unlink 2", f"cl.post('/api/fs/move', json={{'folders': ['C/Box'], 'to': '{DISK}/To'}})")
    assert not all(os.path.exists(_full(r["path"])) for r in _rows("SELECT path FROM items"))
    away = _pull_out()
    assert nas.post("/api/fs/move", json={"item_ids": [y], "to": "C/Box"}).json()["moved"] == 1
    _scan()
    assert _back(away) == []
    _settle(monkeypatch)
    assert {i: _about(i) for i in known} == known and _at("C/Box/y.jpg") == y
    assert all(os.path.isfile(_full(r["path"])) for r in _rows("SELECT path FROM items"))


def test_what_arrives_for_a_drive_that_isnt_there_waits_for_it(nas, monkeypatch):
    """A photo from a phone, a file somebody sends or uploads, an email's attachment, a copy of a cloud drive: they went to the empty folder
    that the drive leaves on the NAS, and were out of sight when it was back. The phone was told that OneNAS has the photo."""
    from email.message import EmailMessage

    from onenas import cloud, config, db, mail, storage
    monkeypatch.setattr(storage, "_is_mounted", lambda full: os.path.exists(os.path.join(full, "here.txt")))
    _known(f"{DISK}/other.jpg")
    os.makedirs(_full(f"{DISK}/In"))
    key, link = _phone(nas, f"{DISK}/In"), _link(nas, f"{DISK}/In")
    m = EmailMessage()
    m["Message-ID"], m["From"], m["Subject"] = "<1@example.invalid>", "shop@example.invalid", "Your bill"
    m.add_attachment(b"%PDF-1.7 a bill", maintype="application", subtype="pdf", filename="bill.pdf")
    monkeypatch.setattr(config, "INBOX_FOLDER", f"{DISK}/In")
    copied = []
    monkeypatch.setattr(cloud, "_rclone", lambda args, *a: copied.append(args) or subprocess.CompletedProcess(args, 0, "", ""))

    def arrives():
        sent = [_anon().post("/api/send", params={"name": "IMG_1.jpg"}, content=b"a photo", headers=key), _anon().put(link, params={"name": "c.txt"}, content=b"c"),
                nas.post("/api/fs/upload", params={"path": f"{DISK}/In", "name": "a.txt"}, content=b"a")]
        with db.connect() as c:
            try:
                mail._take(c, m.as_bytes())
                came = "came"
            except OSError as e:
                came = str(e)
            cloud.save_remotes(c, [{"name": "Mine", "type": "drive", "token": {}, "folder": "", "dest": f"{DISK}/Cloud", "id": "1"}])
            cloud.sync_all(c)
            return [(r.status_code, r.json().get("detail")) for r in sent], came, json.loads(db.get_state(c, "cloud_status"))["Mine"]
    away = _pull_out()
    os.makedirs(_full(f"{DISK}/In"))                    # (somebody has made it there since, or OneNAS had)
    told, came, how = arrives()
    why = "drive it goes to isn't connected right now"
    assert told == [(409, f"The {why}")] * 3 and why in came and not how["ok"] and why in how["error"] and not copied
    assert _back(away) == [] and os.listdir(_full(f"{DISK}/In")) == []
    told, came, how = arrives()
    assert [code for code, _ in told] == [200] * 3 and came == "came" and how["ok"] and len(copied) == 1
    assert len(os.listdir(_full(f"{DISK}/In"))) == 4


def test_nothing_goes_to_a_main_folder_that_isnt_there(nas, monkeypatch):
    """An encrypted one is an empty folder after a power cut, until somebody unlocks it the next morning. The night's photos from a phone went
    into that folder, and what was moved off another drive, or thrown away there: all of it was out of sight from then on."""
    from onenas import automations, config, db, intake, organize, scanner, storage
    monkeypatch.setattr(storage, "_is_mounted", lambda full: os.path.exists(os.path.join(full, "here.txt")))
    for n in range(25):
        _file(f"C/Old/{n}.txt", b"old")
    i, j, duke = (_known(f"{DISK}/{n}.jpg") for n in ("a", "b", "duke"))
    key = _phone(nas, "C/In")
    nas.post("/api/automations", json={"name": "Duke", "match": {"field": "name", "pattern": "duke"}, "actions": {"folder": "C/To"}})
    _run("DELETE FROM suggestions")
    _run("DELETE FROM automations WHERE name <> 'Duke'")
    _run("UPDATE automations SET since = '2000-01-01'")
    _run("UPDATE items SET added_at = now() - interval '1 day'")
    monkeypatch.setattr(config, "INBOX_FOLDER", "C/In")
    known, locked, theirs = {n: _knows(n) for n in (i, j, duke)}, config.DATA_ROOT + "-locked", [n for n in os.listdir(config.DATA_ROOT) if n != DISK]
    os.makedirs(locked)

    def restarts():
        for n in theirs:
            os.rename(_full(n), os.path.join(locked, n))
        with db.connect() as c:
            db.set_state(c, "drives", json.dumps([{"path": "/volume2", "name": DISK}]))
            scanner.look_first(c)

    def comes():
        r = [_anon().post("/api/send", params={"name": "IMG_1.jpg"}, content=b"a photo", headers=key), nas.post("/api/fs/upload", params={"path": "C", "name": "a.txt"}, content=b"a")]
        return [(x.status_code, x.json().get("detail")) for x in r]

    def moves():
        with db.connect() as c:
            intake.process_inbox(c), automations.next_batch(c)
            for go in (lambda: organize.move(c, f"{DISK}/a.jpg", "C/a.jpg", item_id=i), lambda: organize.trash(c, f"{DISK}/b.jpg", item_id=j)):
                try:
                    yield go() and "gone"
                except organize.MoveError as e:
                    yield str(e)
    restarts()
    said = comes()
    why = said[0][1]
    assert "has to be unlocked" in (why or "") and said == [(409, why)] * 2 and [*moves()] == [why] * 2
    assert os.listdir(config.DATA_ROOT) == [DISK] and {n: _knows(n) for n in known} == known
    for n in theirs:
        os.rename(os.path.join(locked, n), _full(n))
    assert [code for code, _ in comes()] == [200] * 2 and [*moves()] == ["gone"] * 2 and _at("C/a.jpg") == i and _at("C/To/duke.jpg") == duke
    _scan()
    theirs = [n for n in os.listdir(config.DATA_ROOT) if n != DISK]
    restarts()
    assert comes()[0] == (409, why)
    with db.connect() as c:
        db.set_state(c, "safety_hold", None)            # somebody has emptied it, and says so
    assert comes()[0][0] == 200


def test_a_big_folder_was_renamed_while_onenas_was_off(nas):
    """Its first look finds none of the files it has known longest then, and it's on hold until a scan has been through. That's no reason to
    take nothing in: the rest is there."""
    from onenas import changes, db, scanner
    for n in range(25):
        _file(f"C/Old/{n}.txt", b"old")
    _file("C/new.txt")                                  # (this one stands for those after the first 200)
    _run("UPDATE items SET added_at = now() - CASE WHEN starts_with(path, 'C/Old/') THEN interval '1 day' ELSE interval '30 minutes' END")
    os.rename(_full("C/Old"), _full("C/Older"))
    with db.connect() as c:
        scanner.look_first(c)
        assert changes.held(c)["by"] == "main" and not scanner.main_there(c)
    assert nas.post("/api/fs/upload", params={"path": "C", "name": "a.txt"}, content=b"a").status_code == 200
    _scan()
    with db.connect() as c:
        assert changes.held(c) is None


def _restored():
    """The NAS has just got a backup's database, as backup.sh leaves it: OneNAS waits until somebody says that the files are here too."""
    from onenas import changes, db
    _run("UPDATE items SET added_at = now() - interval '1 day'")
    with db.connect() as c:
        db.set_state(c, "move_waiting", "1")
        changes.hold(c, "Waiting for you to say your files are here, after a restore.", by="move")


def test_after_a_restore_what_isnt_here_yet_isnt_taken_for_deleted(nas):
    """A file that was new or had changed when the backup was made waits to be read. It was forgotten, with all that the backup knew of it.
    What arrives now is read."""
    from onenas import db, scanner
    i = _known("C/Box/x.jpg")
    _run("UPDATE items SET status = 'new' WHERE id = %s", i)
    _restored()
    known = _knows(i)
    os.unlink(_full("C/Box/x.jpg"))
    _write("C/new.txt", b"arrived since")
    with db.connect() as c:
        n = scanner.index_one(c, "C/new.txt")
    assert _read_new() == 1 and _knows(i) == known and _rows("SELECT status FROM items WHERE id = %s", n) != [{"status": "new"}]


def test_after_a_restore_a_look_at_the_inbox_forgets_nothing(nas, monkeypatch):
    """The inbox is looked at every few seconds, also while nothing else is scanned. When something had arrived there, all that the backup
    knew in it was gone."""
    from onenas import config, db, intake
    ids = [_known(f"C/Old/{n}.jpg") for n in range(30)]             # (this much of the main folder is there)
    i = _known("C/In/x.jpg")
    _restored()
    known = _knows(i)
    os.unlink(_full("C/In/x.jpg"))
    _write("C/In/new.txt", b"arrived since")
    monkeypatch.setattr(intake, "inbox_rel", lambda: "C/In")
    monkeypatch.setattr(intake, "SETTLE_SECONDS", -1)
    monkeypatch.setattr(config, "OCR_INBOX", False)
    with db.connect() as c:
        assert intake.process_inbox(c) == 1
    assert _at("C/In/new.txt") and _at("C/In/x.jpg") == i and _knows(i) == known and _at("C/Old/7.jpg") == ids[7]


def _files_by_itself(nas, monkeypatch):
    """A file for an automation, one that OneNAS is sure of, and a PDF that's to be made searchable. Gives their numbers, and a look by each
    of the three that see to such: what has become of the files then."""
    from onenas import automations, config, db, intake
    d, f, q = _known("C/In/duke.jpg"), _known("C/In/f.jpg"), _known("C/q.pdf")
    _run("DELETE FROM suggestions")
    _run("UPDATE items SET ocr_state = 'queued' WHERE id = %s", q)
    os.makedirs(_full("C/To"))
    one = {"name": "Duke", "match": {"field": "name", "pattern": "duke"}, "actions": {"folder": "C/To", "add_tags": ["bill"]}}
    a = nas.post("/api/automations", json=one).json()["id"]
    _run("UPDATE automations SET since = '2000-01-01'")
    for i, name, sure in ((d, "duke.jpg", 0.5), (f, "f.jpg", 1)):
        _run("INSERT INTO suggestions (item_id, from_path, to_path, confidence) VALUES (%s, %s, %s, %s)", i, f"C/In/{name}", f"C/To/{name}", sure)
    monkeypatch.setattr(config, "AUTO_FILE", True)
    monkeypatch.setattr(intake, "inbox_rel", lambda: "C/In")
    monkeypatch.setattr(intake, "convert_item", lambda c, it: None)             # (as if it had that behind it)

    def looks():
        for job in (intake.process_queue, automations.next_batch, intake.auto_file):
            with db.connect() as c:
                db.set_state(c, "main_empty", None)                             # none of them finds out for the next one
                job(c)
        return ([r["status"] for r in _rows("SELECT status FROM suggestions ORDER BY id")], len(_rows("SELECT * FROM automation_runs WHERE automation_id = %s AND item_id = %s", a, d)),
                _rows("SELECT ocr_state FROM items WHERE id = %s", q)[0]["ocr_state"])
    return d, f, looks


def test_after_a_restore_nothing_is_filed_before_its_here(nas, monkeypatch):
    """What files by itself went through the backup's list at once. The files weren't there yet, so all of it had failed, and none of it
    was tried again when they were."""
    from onenas import db
    d, f, looks = _files_by_itself(nas, monkeypatch)
    _restored()
    os.rename(_full("C"), _full("still to come"))
    assert looks() == (["pending"] * 2, 0, "queued")
    os.rename(_full("still to come"), _full("C"))
    with db.connect() as c:
        db.set_state(c, "move_waiting", None)
    assert looks() == (["approved"] * 2, 1, "queued") and (_at("C/To/f.jpg"), _at("C/To/duke.jpg")) == (f, d)


def test_nothing_is_filed_while_the_main_folder_isnt_there(nas, tmp_path, monkeypatch):
    """The same when the main folder goes away: no scan has said so yet, and what files by itself was done with all of it."""
    d, f, looks = _files_by_itself(nas, monkeypatch)
    for n in range(25):
        _file(f"C/Old/{n}.txt", b"old")
    _run("UPDATE items SET added_at = now() - interval '1 day'")
    with monkeypatch.context() as m:
        _not_mounted(m, tmp_path)
        assert looks() == (["pending"] * 2, 0, "queued")
    assert looks() == (["approved"] * 2, 1, "queued") and (_at("C/To/f.jpg"), _at("C/To/duke.jpg")) == (f, d)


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


def _account(nas, name):
    return nas.post("/api/accounts", json={"name": name, "password": "Another-Strong-Pass-88", "role": "editor"}).json()["id"]


@pytest.mark.parametrize("at", ["_noted", "_begin", "_begin+"])
def test_an_account_and_its_folder_have_the_new_name_or_neither(nas, other, monkeypatch, at):
    """OneNAS was stopped when Ben was Benno already, and it wasn't written down yet that his folder is to have that name too. He had an
    empty one from then on, and all that was his was in a folder that's nobody's."""
    uid = _account(nas, "Ben")
    i = _known("Users/Ben/Letters/a.jpg")
    known = _knows(i)
    stops(other, nas, at, f"cl.put('/api/accounts/{uid}', json={{'name': 'Benno'}})")
    _settle(monkeypatch)
    [u] = _rows("SELECT name FROM users WHERE id = %s", uid)
    assert u["name"] == ("Benno" if at == "_begin+" else "Ben") and _at(f"Users/{u['name']}/Letters/a.jpg") == i
    assert _knows(i) == (_renamed(known, "Ben", "Benno") if at == "_begin+" else known)
    assert nas.put(f"/api/accounts/{uid}", json={"name": "Bennie"}).json()["name"] == "Bennie" and _at("Users/Bennie/Letters/a.jpg") == i


def test_an_account_keeps_its_name_while_something_is_on_its_way_out_of_its_folder(nas, monkeypatch):
    """The other container files a film from there onto another drive, which takes a while. The account got its new name all the same, and
    its folder didn't."""
    from onenas import organize
    uid = _account(nas, "Cleo")
    film, i = _known("Users/Cleo/film.jpg"), _known("Users/Cleo/Letters/a.jpg")
    monkeypatch.setattr(organize, "TURN", 0)
    with _on_its_way("Users/Cleo/film.jpg", f"{DISK}/film.jpg", "file"):
        r = nas.put(f"/api/accounts/{uid}", json={"name": "Clea", "password": "A-Third-Strong-Pass-77"})
        assert (r.status_code, r.json()["detail"]) == (409, organize.BUSY)
        assert _rows("SELECT name FROM users WHERE id = %s", uid) == [{"name": "Cleo"}] and not os.path.exists(_full("Users/Clea"))
    assert nas.put(f"/api/accounts/{uid}", json={"name": "Clea"}).json()["name"] == "Clea" and not os.path.exists(_full("Users/Cleo"))
    assert (_at("Users/Clea/film.jpg"), _at("Users/Clea/Letters/a.jpg")) == (film, i)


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
