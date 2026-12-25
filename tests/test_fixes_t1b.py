"""Where what OneNAS keeps about the files in the Trash (test_fixes_t1.py) meets the newer rules for what may go
there, and for where a thing goes when it comes back: each test here needs both."""
import errno
import json
import os
import stat
import threading
import time
from contextlib import contextmanager

import pytest
from test_fixes_t1 import cl, _after_a_wait, _at, _full, _in_the_middle, _kept, _known, _knows, _renamed, _restore, _rows, _run, _scan, _settled, _trash, _write  # noqa: F401 (cl is the fixture)

OTHER = "Another-Strong-Pass-88"


def _signin(cl, name, new=True):
    """Another account, one that may change files, signed in: a `new` one, or one that's there already."""
    from fastapi.testclient import TestClient
    from onenas import api, auth
    if new:
        assert cl.post("/api/accounts", json={"name": name, "password": OTHER, "role": "editor"}).status_code == 200
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


def test_one_file_out_of_a_folder_in_the_trash_goes_back_where_it_was_as_it_was(cl):
    """The folder has another name in the Trash than it had: "Box (2)", because there was a Box in there already. One
    file taken out of it belongs into Box, not into a new folder called "Box (2)" (files._was_in). It's the file OneNAS
    knew, with its mark, tags and albums (organize.follow, put_back), and the folders made for it are whose the one
    around them is (organize.make_dirs)."""
    _known("T1/Box/old.jpg")
    _trash(cl, folders=["T1/Box"])
    a, b = _known("T1/Box/a.jpg"), _known("T1/Box/Deep/b.jpg")
    before = {i: _knows(i) for i in (a, b)}
    _trash(cl, folders=["T1/Box"])
    assert sorted(os.listdir(_full("_to_delete/T1"))) == ["Box", "Box (2)"] and not os.path.exists(_full("T1/Box"))
    os.chmod(_full("T1"), 0o770)

    assert _restore(cl, "_to_delete/T1/Box (2)/Deep/b.jpg") == ["T1/Box/Deep/b.jpg"]
    assert _at("T1/Box/Deep/b.jpg") == b and _knows(b) == before[b]
    assert _kept() == ["_to_delete/T1/Box (2)/a.jpg", "_to_delete/T1/Box/old.jpg"]
    assert [stat.S_IMODE(os.stat(_full(f)).st_mode) for f in ("T1/Box", "T1/Box/Deep")] == [0o770, 0o770]
    # the rest of the folder comes beside it, since its name is taken by now, and is known as well
    assert _restore(cl, "_to_delete/T1/Box (2)") == ["T1/Box (2)"]
    assert _at("T1/Box (2)/a.jpg") == a and _knows(a) == before[a] and _kept() == ["_to_delete/T1/Box/old.jpg"]


def test_what_was_in_the_trash_when_its_account_got_another_name_comes_back_known(cl):
    """A file and a folder of a home folder are in the Trash when the account gets another name. Put back, the file and
    one file out of the folder go into the home folder as it's called now (files._was_in, by the moves that
    accounts._home_renamed has rewritten), not into one of the old name that is nobody's. And they are known there as
    they were (organize.follow, put_back)."""
    ann = cl.post("/api/accounts", json={"name": "Ann", "password": OTHER, "role": "editor"}).json()["id"]
    a, b, c = _known("Users/Ann/a.jpg"), _known("Users/Ann/Box/b.jpg"), _known("Users/Ann/Box/c.jpg")
    before = {i: _renamed(_knows(i), "Ann", "Bea") for i in (a, b, c)}
    _trash(cl, a, folders=["Users/Ann/Box"])
    assert cl.put(f"/api/accounts/{ann}", json={"name": "Bea"}).status_code == 200
    assert _kept() == ["_to_delete/Users/Ann/Box/b.jpg", "_to_delete/Users/Ann/Box/c.jpg", "_to_delete/Users/Ann/a.jpg"]
    assert _restore(cl, "_to_delete/Users/Ann/a.jpg", "_to_delete/Users/Ann/Box/b.jpg") == ["Users/Bea/a.jpg", "Users/Bea/Box/b.jpg"]
    assert (_at("Users/Bea/a.jpg"), _at("Users/Bea/Box/b.jpg")) == (a, b) and {i: _knows(i) for i in (a, b)} == {i: before[i] for i in (a, b)}
    assert _kept() == ["_to_delete/Users/Ann/Box/c.jpg"] and not os.path.exists(_full("Users/Ann"))
    # the rest of the folder comes beside what's there by now, and is known too
    assert _restore(cl, "_to_delete/Users/Ann/Box") == ["Users/Bea/Box (2)"]
    assert _at("Users/Bea/Box (2)/c.jpg") == c and _knows(c) == before[c] and _kept() == []


def test_what_waited_for_its_turn_goes_where_it_was_itself(cl, monkeypatch):
    """Two things can have the same place in the Trash, one after the other, and have come from different folders. While
    one is being put back, the same is asked for once more, and waits for its turn. By then the first is out, and the
    other one lies there: it goes back where that one was (the place is asked for in its turn, files.restore), and is
    known as that one."""
    from onenas import organize
    _known("T1/Box/k.jpg")
    _trash(cl, folders=["T1/Box"])                          # Box is one thing in there, and nothing more goes into it
    a, c = _known("T1/Box/a.jpg"), _known("T1/Box (2)/a.jpg")
    before = {i: _knows(i) for i in (a, c)}
    _trash(cl, a)
    assert _kept() == ["_to_delete/T1/Box (2)/a.jpg", "_to_delete/T1/Box/k.jpg"]         # beside it, then
    turn, went = organize.on_its_way, []

    @contextmanager
    def later(rel, to=None, folder=False):
        if not went:                                        # as if it had waited for these two, which went first
            went.append(1)
            assert _restore(cl, "_to_delete/T1/Box (2)/a.jpg") == ["T1/Box/a.jpg"]
            _trash(cl, c)                                   # from the folder that's really called Box (2)
            assert _kept() == ["_to_delete/T1/Box (2)/a.jpg", "_to_delete/T1/Box/k.jpg"]
        with turn(rel, to, folder) as place:
            yield place
    monkeypatch.setattr(organize, "on_its_way", later)
    assert _restore(cl, "_to_delete/T1/Box (2)/a.jpg") == ["T1/Box (2)/a.jpg"]
    assert _at("T1/Box/a.jpg") == a and _at("T1/Box (2)/a.jpg") == c and {i: _knows(i) for i in (a, c)} == before
    assert _kept() == ["_to_delete/T1/Box/k.jpg"]


def test_everybodys_private_folders_dont_go_to_the_trash_after_a_wait_either(cl, monkeypatch):
    """Only the owner may delete the folder all private ones are in, also when it's asked for through a link
    (files._whole). That's looked at before the folder waits for its turn, at the moment the path is followed to the
    folder that will go. Looked at after the wait, a link that led somewhere harmless by then let Users go."""
    from onenas import organize
    ed = _signin(cl, "Ed")
    _write("Users/Ann/Diary/may.txt"), _write("T1/Stuff/x.txt")
    os.symlink("../Users", _full("T1/People"))
    turn = organize.on_its_way

    @contextmanager
    def later(rel, to=None, folder=False):                  # as if it had waited for its turn, and the link was changed meanwhile
        os.unlink(_full("T1/People"))
        os.symlink("Stuff", _full("T1/People"))
        with turn(rel, to, folder) as place:
            yield place
    monkeypatch.setattr(organize, "on_its_way", later)
    said = ed.post("/api/fs/trash", json={"folders": ["T1/People"]}).json()
    assert said == {"trashed": 0, "errors": ["T1/People: Everybody's private folders are in Users, so only the owner can do that"]}
    assert os.path.isfile(_full("Users/Ann/Diary/may.txt")) and os.path.isfile(_full("T1/Stuff/x.txt"))
    assert not os.path.exists(_full("_to_delete"))


def test_what_became_a_drive_while_it_waited_for_its_turn_doesnt_go_to_the_trash(cl, monkeypatch):
    """And what a folder is, and who may delete it, is asked once more after the wait (files.to_trash), for what the
    owner changed in Settings meanwhile: a folder that is a drive of its own by then stays where it is."""
    from onenas import db, organize
    _write("Stick/x.txt")
    turn = organize.on_its_way

    @contextmanager
    def later(rel, to=None, folder=False):                  # as if it had waited for its turn
        with db.connect() as c:
            db.set_state(c, "drives", json.dumps([{"path": "/mnt/usb", "name": "Stick"}]))
        with turn(rel, to, folder) as place:
            yield place
    monkeypatch.setattr(organize, "on_its_way", later)
    said = cl.post("/api/fs/trash", json={"folders": ["Stick"]}).json()
    assert said == {"trashed": 0, "errors": ["Stick: That's a drive of its own. The owner can change or remove it in Settings → Drives & folders"]}
    assert os.path.isfile(_full("Stick/x.txt")) and not os.path.exists(_full("_to_delete"))


def test_what_people_do_while_a_big_folder_is_put_aside_counts_too(cl, monkeypatch):
    """What's known about a folder's files is put aside before the folder goes to the Trash, which takes seconds for
    thousands of them. A title or a reminder given in those seconds to a file that was done already wasn't in what came
    back with the folder: it was put aside once more only when the move itself had taken that long (organize.move)."""
    from onenas import organize
    a, b, c = _known("T1/Box/a.jpg"), _known("T1/Box/b.jpg"), _known("T1/pic.jpg")
    before = {b: _knows(b)}
    real, asked = organize.keep, []

    def slowly(*args, **more):
        real(*args, **more)
        if not asked:                                       # the first time: all of it is put aside, and that took a while
            _run("UPDATE items SET title = 'Later', tags = '{later}' WHERE id = %s", a)
            _run("INSERT INTO reminders (item_id, text, on_date) VALUES (%s, 'and call', '2027-02-05')", a)
            before[a] = _knows(a)
            time.sleep(1.1)
        asked.append(more.get("again", False))
    with monkeypatch.context() as m:
        m.setattr(organize, "keep", slowly)
        _trash(cl, folders=["T1/Box"])
    _restore(cl, "_to_delete/T1/Box")
    assert len(before) == 2 and {i: _knows(i) for i in before} == before

    # a single file's way to the Trash takes no longer for this: what's known about it is put aside once
    again = []
    monkeypatch.setattr(organize, "keep", lambda *args, **more: (again.append(more.get("again", False)), real(*args, **more))[1])
    began = time.monotonic()
    _trash(cl, c)
    assert again == [False, False] or time.monotonic() - began > 1


def test_a_home_folder_renamed_with_a_file_only_just_back_knows_all_its_files(cl, monkeypatch):
    """A file of a home folder is out of the Trash, and what's known about it isn't in the index again yet, when its
    account gets another name. It's put back then (accounts.edit_account), but only once the index has the new name: a
    scan can have listed such a file as a new one before it went, and that row is on its way there. Put back before,
    the two met at one place, and nothing in the home folder was known under its new name."""
    from onenas import files, organize
    ann = cl.post("/api/accounts", json={"name": "Ann", "password": OTHER, "role": "editor"}).json()["id"]
    a, b = _known("Users/Ann/a.jpg"), _known("Users/Ann/b.jpg")
    before = _renamed(_knows(a), "Ann", "Bea")
    _trash(cl, a)
    _run("INSERT INTO items (path, name, ext, size, mtime) VALUES ('Users/Ann/a.jpg', 'a.jpg', '.jpg', 1, now())")     # the scan's
    with monkeypatch.context() as m:                        # the 20 seconds were over, or OneNAS was stopped
        m.setattr(organize, "put_back", lambda *a: 0)
        _restore(cl, "_to_delete/Users/Ann/a.jpg")
        time.sleep(0.2)
    assert _kept() == ["Users/Ann/a.jpg"]
    monkeypatch.setattr(files, "_finish_soon", files._finish)       # as quick as it can be
    assert cl.put(f"/api/accounts/{ann}", json={"name": "Bea"}).status_code == 200
    assert (_at("Users/Bea/a.jpg"), _at("Users/Bea/b.jpg")) == (a, b) and _knows(a) == before and _kept() == []


def test_a_home_folder_gets_another_name_in_its_turn(cl, monkeypatch):
    """An account gets another name while something of its home folder is being put back from the Trash, or right before
    that. Its folder was renamed at once: what came back then went into a new one of the old name, which was nobody's, or
    whose who got that name next. Or it stayed in the Trash, as the folder it was to go into had just gone, and what was
    known about it had gone along with that folder: put back later, it was a file OneNAS had never seen."""
    from onenas import accounts, organize
    ann = cl.post("/api/accounts", json={"name": "Ann", "password": OTHER, "role": "editor"}).json()["id"]
    a, b, c = _known("Users/Ann/Box/a.jpg"), _known("Users/Ann/b.jpg"), _known("Users/Ann/c.jpg")
    before = {i: _knows(i) for i in (a, b, c)}
    known = lambda was, now: {i: _knows(i) for i in (a, b, c)} == {i: _renamed(before[i], was, now) for i in (a, b, c)}
    name = lambda new: cl.put(f"/api/accounts/{ann}", json={"name": new})
    _trash(cl, b, folders=["Users/Ann/Box"])
    done = _in_the_middle(monkeypatch, organize, "_transfer", lambda: name("Bea"))                  # it's on its way back when the name changes
    _restore(cl, "_to_delete/Users/Ann/Box")
    done(), _settled()
    assert sorted(os.listdir(_full("Users"))) == ["Bea"] and sorted(os.listdir(_full("Users/Bea"))) == ["Box", "c.jpg"]
    assert _at("Users/Bea/Box/a.jpg") == a and _kept() == ["_to_delete/Users/Ann/b.jpg"]

    done = _in_the_middle(monkeypatch, accounts, "_home_renamed", lambda: _restore(cl, "_to_delete/Users/Ann/b.jpg"))      # and the other way round
    assert name("Cleo").status_code == 200
    done(), _settled()
    assert sorted(os.listdir(_full("Users"))) == ["Cleo"] and sorted(os.listdir(_full("Users/Cleo"))) == ["Box", "b.jpg", "c.jpg"]
    assert [_at(f"Users/Cleo/{f}") for f in ("Box/a.jpg", "b.jpg", "c.jpg")] == [a, b, c] and known("Ann", "Cleo") and _kept() == []

    # nobody waits for hours: a big folder that's copied back from another drive. Then nothing is changed
    monkeypatch.setattr(organize, "TURN", 0)
    with organize.on_its_way("_to_delete/Users/Cleo/Big", "Users/Cleo/Big", folder=True):
        r = name("Dora")
    assert r.status_code == 409 and "still busy" in r.json()["detail"]
    assert [u["name"] for u in cl.get("/api/accounts").json()] == ["Cleo"] == os.listdir(_full("Users")) and known("Ann", "Cleo")
    assert name("Dora").status_code == 200 and os.listdir(_full("Users")) == ["Dora"] and known("Ann", "Dora")


def _faces(i):
    """Whose the faces in a photo are, by the people's names: (name, set by hand)."""
    return [(r["name"], r["manual"]) for r in _rows("""SELECT p.name, f.manual FROM faces f LEFT JOIN people p ON p.id = f.person_id
                                                         WHERE f.item_id = %s ORDER BY f.id""", i)]


def test_a_face_in_the_trash_goes_with_its_person_into_another(cl):
    """Two people on the People page turn out to be one, and are merged, while a photo of the one who goes is in the
    Trash. Put back, that face had no name: the person it was kept with wasn't there any more. It's the other one's
    from the merge on, as every face of that person in the photos that weren't in the Trash."""
    i, j, k = _known("T1/Family/pic.jpg"), _known("T1/Family/at home.jpg"), _known("T1/Family/party.jpg")
    ana, ann, anna = (r["id"] for r in _rows("SELECT id FROM people ORDER BY id"))      # one each, all called Ana so far
    _run("UPDATE people SET name = NULL WHERE id = %s", ann)                             # the one that stays has no name yet
    _run("UPDATE people SET name = 'Zoe' WHERE id = %s", anna)                           # and somebody else, who isn't merged
    assert _faces(i) == [("Ana", True), (None, False)] and _faces(j) == [(None, True), (None, False)]
    before = _knows(i)
    _trash(cl, i, k)
    assert cl.post(f"/api/people/{ana}/merge", json={"into": ann}).json() == {"ok": True, "id": ann}
    assert _faces(j) == [("Ana", True), (None, False)]       # the name went along, as before

    assert _restore(cl, "_to_delete/T1/Family/pic.jpg", "_to_delete/T1/Family/party.jpg") == ["T1/Family/pic.jpg", "T1/Family/party.jpg"]
    assert _faces(i) == [("Ana", True), (None, False)]       # the one with no person still has none
    assert _rows("SELECT DISTINCT person_id FROM faces WHERE item_id = %s AND person_id IS NOT NULL", i) == [{"person_id": ann}]
    assert _faces(k) == [("Zoe", True), (None, False)] and _kept() == []
    for f in before[1]["faces"]:                            # and nothing else about the photo is another way than it was
        f["person_id"] = f["person_id"] and ann
    assert _knows(i) == before

    # a name that's taken off on purpose doesn't come back this way, nor a person who went for good
    _trash(cl, i, j)
    assert cl.put(f"/api/people/{ann}", json={"name": ""}).status_code == 200
    assert _restore(cl, "_to_delete/T1/Family/pic.jpg") == ["T1/Family/pic.jpg"]
    assert _faces(i) == [(None, True), (None, False)]
    _run("DELETE FROM people WHERE id = %s", ann)
    assert _restore(cl, "_to_delete/T1/Family/at home.jpg") == ["T1/Family/at home.jpg"]
    assert _faces(j) == [(None, True), (None, False)] and _rows("SELECT 1 FROM faces WHERE item_id = %s AND person_id IS NOT NULL", j) == []


def _old_files(monkeypatch):
    """The dates as the disk has them in the Trash: a file in there was last touched years ago, a folder just now."""
    from onenas import files
    monkeypatch.setattr(files, "_when", lambda full: time.time() - (1000 * 86400 if os.path.isfile(full) else 0))


def _listed(cl):
    """The Trash page: (its place there, where it was, whether it's a folder that went in whole)."""
    return sorted((e["path"], e["from"], e["folder"]) for e in cl.get("/api/trash").json()["items"])


def test_what_is_deleted_for_good_by_hand_is_what_was_in_the_trash_when_it_was_asked(cl, monkeypatch):
    """"Empty Trash" takes one thing after the other, each in its turn, which can take minutes. A file on its list is put
    back meanwhile, and its folder goes to the Trash whole, to the place the file had: the file was deleted for good out
    of that folder, which nobody had asked for. The same when one is picked, and that has to wait for its turn."""
    _trash(cl, _known("T1/pic.jpg"))
    for box, gone in (("T1/Box", 1), ("T1/Case", 0)):
        a, place = _known(f"{box}/a.jpg"), f"_to_delete/{box}/a.jpg"
        before = _knows(a)
        _trash(cl, a)
        asked = {"all": True} if gone else {"paths": [place]}   # all is that picture too, which goes
        with monkeypatch.context() as m:
            began = _after_a_wait(m, place, lambda: _restore(cl, place), lambda: _trash(cl, folders=[box]))
            assert cl.post("/api/trash/delete", json=asked).json()["deleted"] == gone and began
        assert _listed(cl) == [(f"_to_delete/{box}", box, True)] and _kept() == [place]
        assert _restore(cl, f"_to_delete/{box}") == [box] and _at(f"{box}/a.jpg") == a and _knows(a) == before
    # what was there when it was asked goes, also when something has come into the Trash beside it
    b, c = _known("T1/b.jpg"), _known("T1/c.jpg")
    _trash(cl, b)
    with monkeypatch.context() as m:
        began = _after_a_wait(m, "_to_delete/T1/b.jpg", lambda: _trash(cl, c))
        assert cl.post("/api/trash/delete", json={"all": True}).json()["deleted"] == 1 and began
    assert _listed(cl) == [("_to_delete/T1/c.jpg", "T1/c.jpg", False)]


def test_a_folder_that_went_although_the_disk_said_no_is_one_thing_in_the_trash(cl, monkeypatch):
    """A network drive can move a folder and lose its answer on the way: the server takes that for a no. What's known
    about the folder's files stays with it in the Trash then (organize.move). But the row that says it went in
    whole was taken back, as after every no, and without that the next hourly look emptied the folder
    file by file, by dates from long before."""
    from onenas import files, organize
    a, b = _known("T1/Box/a.jpg"), _known("T1/Box/Deep/b.jpg")
    before = {i: _knows(i) for i in (a, b)}
    real = organize._transfer

    def loses_the_answer(*a):
        real(*a)
        raise OSError(errno.EIO, os.strerror(errno.EIO))
    with monkeypatch.context() as m:
        m.setattr(organize, "_transfer", loses_the_answer)
        _trash(cl, folders=["T1/Box"])                          # it's in there, and that's the answer
    _old_files(monkeypatch)
    assert files.empty_old() == 0 and _listed(cl) == [("_to_delete/T1/Box", "T1/Box", True)]
    assert _rows("SELECT path FROM items") == [] and _kept() == ["_to_delete/T1/Box/Deep/b.jpg", "_to_delete/T1/Box/a.jpg"]
    assert _restore(cl, "_to_delete/T1/Box") == ["T1/Box"]
    assert _at("T1/Box/a.jpg") == a and _at("T1/Box/Deep/b.jpg") == b and {i: _knows(i) for i in (a, b)} == before and _kept() == []
    # and when it said no and meant it, there's no row, and nothing in the Trash
    with monkeypatch.context() as m:
        m.setattr(organize, "_transfer", lambda *a: (_ for _ in ()).throw(OSError(errno.EIO, os.strerror(errno.EIO))))
        assert cl.post("/api/fs/trash", json={"folders": ["T1/Box"]}).json()["trashed"] == 0
    assert _listed(cl) == [] and _rows("SELECT from_path FROM moves ORDER BY id DESC LIMIT 1") == [{"from_path": "_to_delete/T1/Box"}]
    assert {i: _knows(i) for i in (a, b)} == before and _kept() == []


def test_what_is_in_the_trash_was_where_the_last_move_took_it_from(cl):
    """T1/Box was in the Trash whole once, so a file of it went beside it, into "Box (2)" (organize.trash_place), and was
    put back. Then a folder that's really called Box (2) goes there. Its files were in that one: one of them put back by
    itself went into Box, by the older row of the other file (files._was_in). And Undo in History of the other file's
    way to the Trash took out what's there now, and put it into Box as well."""
    _known("T1/Box/k.jpg")
    _trash(cl, folders=["T1/Box"])
    x = _known("T1/Box/x.jpg")
    _trash(cl, x)
    place = "_to_delete/T1/Box (2)/x.jpg"
    went = _rows("SELECT id FROM moves WHERE to_path = %s", place)[0]["id"]
    assert _restore(cl, place) == ["T1/Box/x.jpg"]
    os.rename(_full("T1/Box/x.jpg"), _full("T1/Box/kept.jpg"))          # so that nothing is in the way of Undo
    y, z = _known("T1/Box (2)/x.jpg"), _known("T1/Box (2)/z.jpg")
    before = {i: _knows(i) for i in (y, z)}
    _trash(cl, folders=["T1/Box (2)"])
    r = cl.post(f"/api/moves/{went}/undo")
    assert (r.status_code, r.json()) == (409, {"detail": "it isn't in the Trash any more"})
    assert _restore(cl, place) == ["T1/Box (2)/x.jpg"]
    assert os.listdir(_full("T1/Box")) == ["kept.jpg"] and os.listdir(_full("T1/Box (2)")) == ["x.jpg"]
    # the same for a single file, and for the folder: Undo of the last move to there still takes it back
    _trash(cl, y)
    assert cl.post(f"/api/moves/{went}/undo").status_code == 409
    last = {r["to_path"]: r["id"] for r in _rows("SELECT id, to_path FROM moves ORDER BY id")}
    for at in ("_to_delete/T1/Box (2) (2)/x.jpg", "_to_delete/T1/Box (2)"):
        assert cl.post(f"/api/moves/{last[at]}/undo").status_code == (200 if at.endswith("x.jpg") else 409)     # its folder is there again
    os.rename(_full("T1/Box (2)"), _full("T1/aside"))
    assert cl.post(f"/api/moves/{last['_to_delete/T1/Box (2)']}/undo").json() == {"path": "T1/Box (2)"}
    assert _at("T1/Box (2)/z.jpg") == z and _knows(z) == before[z]


def test_a_place_in_the_trash_that_was_somebody_elses_before(cl):
    """Ann had a file in the Trash and put it back, and is called Bea now. The next account called Ann deletes a file, or
    a folder, of the same name in its own private folder, and that goes to the very place in the Trash. Going by the
    older row there, Bea could have it put into her private folder, from the Trash or with Undo in History, and Ann
    was told that it isn't there."""
    first = cl.post("/api/accounts", json={"name": "Ann", "password": OTHER, "role": "editor"}).json()["id"]
    hers = _known("Users/Ann/Box/a.jpg")
    _trash(cl, hers)
    place = "_to_delete/Users/Ann/Box/a.jpg"
    went = _rows("SELECT id FROM moves WHERE to_path = %s", place)[0]["id"]
    assert _restore(cl, place) == ["Users/Ann/Box/a.jpg"]
    assert cl.put(f"/api/accounts/{first}", json={"name": "Bea"}).status_code == 200
    bea, ann = _signin(cl, "Bea", new=False), _signin(cl, "Ann")
    assert bea.post("/api/fs/rename", json={"item_id": hers, "name": "mine.jpg"}).status_code == 200
    a = _known("Users/Ann/Box/a.jpg")
    before = _knows(a)
    for what in ({"folders": ["Users/Ann/Box"]}, {"item_ids": [a]}):
        assert ann.post("/api/fs/trash", json=what).json() == {"trashed": 1, "errors": []}
        at = _listed(ann)[0][0]
        assert _listed(bea) == [] and at == ("_to_delete/Users/Ann/Box" if "folders" in what else "_to_delete/Users/Ann/Box (2)/a.jpg")
        assert bea.post("/api/trash/restore", json={"paths": [place]}).status_code == 404
        r = bea.post(f"/api/moves/{went}/undo")
        assert r.status_code == 409 and "Ann" not in r.text
        assert os.listdir(_full("Users/Bea/Box")) == ["mine.jpg"]
        assert ann.post("/api/trash/restore", json={"paths": [place if "folders" in what else at]}).json()["paths"] == ["Users/Ann/Box/a.jpg"]
        assert _at("Users/Ann/Box/a.jpg") == a and _knows(a) == before


def test_undo_of_a_put_back_doesnt_make_a_folder_somebody_elses(cl, monkeypatch):
    """A folder that History takes into the Trash again gets the place it had there, and the last move to a place says
    where a thing was. Another folder can have been at that place since: one that's called Box (2), or the one of the
    next account of the same name. By that one's move the folder was listed as that one, and was put back into its
    place: Bea's folder was in the new Ann's Trash, and not in her own. It gets a move of its own now, one that says
    where it was (organize._did_undo)."""
    from onenas import organize
    last = lambda place: _rows("SELECT id FROM moves WHERE from_path = %s ORDER BY id DESC LIMIT 1", place)[0]["id"]
    _known("T1/Box/k.jpg")
    _trash(cl, folders=["T1/Box"])
    a, place = _known("T1/Box/a.jpg"), "_to_delete/T1/Box (2)"
    before = _knows(a)
    _trash(cl, folders=["T1/Box"])
    assert _restore(cl, place) == ["T1/Box"]
    back = last(place)
    _known("T1/Box (2)/b.jpg")
    _trash(cl, folders=["T1/Box (2)"])
    assert _restore(cl, place) == ["T1/Box (2)"]
    # when the disk says no it stays where it is, and no move is left that says it's in the Trash
    with monkeypatch.context() as m:
        m.setattr(organize, "_transfer", lambda *a: (_ for _ in ()).throw(OSError(errno.EIO, os.strerror(errno.EIO))))
        n = _rows("SELECT count(*) AS n FROM moves")
        assert cl.post(f"/api/moves/{back}/undo").status_code == 409 and _rows("SELECT count(*) AS n FROM moves") == n
    assert cl.post(f"/api/moves/{back}/undo").json() == {"path": place}
    assert _listed(cl) == [("_to_delete/T1/Box", "T1/Box", True), (place, "T1/Box", True)]
    assert _restore(cl, place) == ["T1/Box"] and _at("T1/Box/a.jpg") == a and _knows(a) == before

    first = cl.post("/api/accounts", json={"name": "Ann", "password": OTHER, "role": "editor"}).json()["id"]
    _known("Users/Ann/Box/a.jpg")
    _trash(cl, folders=["Users/Ann/Box"])
    place = "_to_delete/Users/Ann/Box"
    assert _restore(cl, place) == ["Users/Ann/Box"]
    back = last(place)
    assert cl.put(f"/api/accounts/{first}", json={"name": "Bea"}).status_code == 200
    bea, ann = _signin(cl, "Bea", new=False), _signin(cl, "Ann")
    _known("Users/Ann/Box/a.jpg")
    assert ann.post("/api/fs/trash", json={"folders": ["Users/Ann/Box"]}).json() == {"trashed": 1, "errors": []}
    assert _restore(ann, place) == ["Users/Ann/Box"]
    assert bea.post(f"/api/moves/{back}/undo").json() == {"path": place}
    shared = ("_to_delete/T1/Box", "T1/Box", True)
    assert _listed(ann) == [shared] and _listed(bea) == [shared, (place, "Users/Bea/Box", True)]
    assert ann.post("/api/trash/restore", json={"paths": [place]}).status_code == 404 and _restore(bea, place) == ["Users/Bea/Box"]


def test_undo_of_a_put_back_where_the_folder_around_it_has_been_since(cl):
    """A folder of Box was in the Trash and put back, and after that all of Box was. Undo of the first in History puts it
    into the Trash again. It was listed there as Box, whole, and came back as a second Box beside the real one."""
    a, b = _known("T1/Box/Sub/a.jpg"), _known("T1/Box/b.jpg")
    before = {i: _knows(i) for i in (a, b)}
    for folder in ("T1/Box/Sub", "T1/Box"):
        _trash(cl, folders=[folder])
        assert _restore(cl, f"_to_delete/{folder}") == [folder]
    back = _rows("SELECT id FROM moves WHERE from_path = '_to_delete/T1/Box/Sub'")[0]["id"]
    assert cl.post(f"/api/moves/{back}/undo").json() == {"path": "_to_delete/T1/Box/Sub"}
    assert _listed(cl) == [("_to_delete/T1/Box/Sub", "T1/Box/Sub", True)]
    assert _restore(cl, "_to_delete/T1/Box/Sub") == ["T1/Box/Sub"] and os.listdir(_full("T1")) == ["Box"]
    assert _at("T1/Box/Sub/a.jpg") == a and {i: _knows(i) for i in (a, b)} == before


@pytest.mark.parametrize("shut, way, body", [
    ("Papers", "trash", {"folders": ["T1/Papers"]}),
    ("Papers", "rename", {"path": "T1/Papers", "name": "Letters"}),
    ("Papers", "move", {"folders": ["T1/Papers"], "to": "T1/Safe"}),
    ("Safe", "move", {"folders": ["T1/Papers"], "to": "T1/Safe"}),
])
def test_a_folder_that_was_locked_while_it_waited_for_its_turn_stays_where_it_is(cl, monkeypatch, shut, way, body):
    """Nothing in a locked folder is moved by OneNAS, and nothing goes into one (files._guard). A folder that has to wait
    for its turn can be locked meanwhile, or the one it's to go into: that's asked once more when its turn has come,
    as it is whether the folder is there still."""
    _known("T1/Papers/a.jpg"), _write("T1/Safe/x.txt")
    began = _after_a_wait(monkeypatch, "T1/Papers", lambda: cl.post("/api/locked", json={"path": f"T1/{shut}"}))
    r = cl.post(f"/api/fs/{way}", json=body)
    assert began and "That's in a locked folder" in r.text and (r.status_code == 400 or not (r.json().get("moved") or r.json().get("trashed"))), r.text
    assert sorted(os.listdir(_full("T1"))) == ["Papers", "Safe"] and os.listdir(_full("T1/Papers")) == ["a.jpg"] and os.listdir(_full("T1/Safe")) == ["x.txt"]
    assert _kept() == [] and _listed(cl) == [] and _rows("SELECT 1 FROM moves") == []


def test_locking_a_folder_forgets_what_went_to_the_trash_before_its_account_got_another_name(cl):
    """Locking a folder has OneNAS forget all it knows of the files in it, also of those that went from there to the Trash
    (locked.forget goes by where they were). When their account had another name then, that was in Users/Ann, and the
    folder that's locked is in Users/Bea: what those files say, who is in them and what they show stayed in the database."""
    ann = cl.post("/api/accounts", json={"name": "Ann", "password": OTHER, "role": "editor"}).json()["id"]
    a, b, c = _known("Users/Ann/Secret/a.jpg"), _known("Users/Ann/Secret/Old/b.jpg"), _known("Users/Ann/c.jpg")
    other = _known("Users/Ann_/Secret/d.jpg")                           # a name that only begins like hers
    before = _renamed(_knows(c), "Ann", "Bea")
    _trash(cl, a, c, other, folders=["Users/Ann/Secret/Old"])
    assert cl.put(f"/api/accounts/{ann}", json={"name": "Bea"}).status_code == 200
    assert cl.post("/api/locked", json={"path": "Users/Bea/Secret"}).status_code == 200
    assert _kept() == ["_to_delete/Users/Ann/c.jpg", "_to_delete/Users/Ann_/Secret/d.jpg"]
    # what wasn't in it is still known, and what was comes back as it does for a locked folder: OneNAS knows nothing of it
    assert _restore(cl, "_to_delete/Users/Ann/c.jpg", "_to_delete/Users/Ann/Secret/a.jpg") == ["Users/Bea/c.jpg", "Users/Bea/Secret/a.jpg"]
    assert _at("Users/Bea/c.jpg") == c and _knows(c) == before and _at("Users/Bea/Secret/a.jpg") is None


def _suggest(i, was, to, status="pending"):
    return _rows("INSERT INTO suggestions (item_id, from_path, to_path, confidence, status) VALUES (%s, %s, %s, 0.9, %s) RETURNING id", i, was, to, status)[0]["id"]


def test_what_waits_in_review_for_a_file_in_the_trash_follows_its_accounts_new_name(cl):
    """What was suggested for a file comes back to Review with it, and says where the file was and would go
    (organize.put_back). When its account gets another name meanwhile, that's in its home folder as it's called now, as
    for the files that aren't in the Trash (accounts._home_renamed). Left as it was, the account didn't see it any more,
    nobody could say yes to it, and whoever got the old name next saw in History what the file was called."""
    ann = _signin(cl, "Ann")
    uid = next(u["id"] for u in cl.get("/api/accounts").json() if u["name"] == "Ann")
    a, b, c, out = (_known(p) for p in ("Users/Ann/Box/a.jpg", "Users/Ann/Old/b.jpg", "Users/Ann/c.jpg", "T1/out.jpg"))
    _run("DELETE FROM suggestions")
    said = [_suggest(a, "Users/Ann/Box/a.jpg", "Users/Ann/Filed/a.jpg"), _suggest(b, "Users/Ann/Old/b.jpg", "Users/Ann/Filed/b.jpg", "rejected"),
            _suggest(c, "Users/Ann/c.jpg", "Users/Ann/Filed/c.jpg"), _suggest(out, "T1/out.jpg", "Users/Ann/out.jpg")]       # by a rule of the owner's
    _trash(cl, a, out, folders=["Users/Ann/Old"]), _trash(cl, c)
    assert _rows("SELECT 1 FROM suggestions") == []
    assert cl.put(f"/api/accounts/{uid}", json={"name": "Bea"}).status_code == 200
    assert _restore(cl, "_to_delete/Users/Ann/Box/a.jpg", "_to_delete/Users/Ann/c.jpg", "_to_delete/T1/out.jpg", "_to_delete/Users/Ann/Old")
    assert _rows("SELECT id, from_path, to_path FROM suggestions ORDER BY id") == [
        {"id": s, "from_path": was, "to_path": to} for s, was, to in zip(said, (
            "Users/Bea/Box/a.jpg", "Users/Bea/Old/b.jpg", "Users/Bea/c.jpg", "T1/out.jpg"), (
            "Users/Bea/Filed/a.jpg", "Users/Bea/Filed/b.jpg", "Users/Bea/Filed/c.jpg", "Users/Bea/out.jpg"))]

    bea, new = ann, _signin(cl, "Ann")                          # who gets the old name next
    waits = lambda who: sorted(s["id"] for s in who.get("/api/suggestions").json())
    decided = lambda who: [s["id"] for s in who.get("/api/suggestions/history").json()["rows"]]
    assert (waits(bea), decided(bea)) == ([said[0], said[2], said[3]], [said[1]])
    assert (waits(new), decided(new)) == ([], [])
    assert bea.post(f"/api/suggestions/{said[0]}/approve", json={}).json() == {"to_path": "Users/Bea/Filed/a.jpg"} and _at("Users/Bea/Filed/a.jpg") == a


def test_what_was_suggested_follows_the_new_name_also_when_its_file_is_put_back_right_then(cl, monkeypatch):
    """The file is only just back, and what's known about it is put into the index again at the very moment the new name is
    written down (accounts._home_renamed): what's kept comes first there, so that it's among the others by then."""
    from onenas import accounts, files, organize
    uid = cl.post("/api/accounts", json={"name": "Ann", "password": OTHER, "role": "editor"}).json()["id"]
    a = _known("Users/Ann/a.jpg")
    before = _knows(a)
    _trash(cl, a)
    with monkeypatch.context() as m:
        m.setattr(organize, "put_back", lambda *a: 0)
        _restore(cl, "_to_delete/Users/Ann/a.jpg")
        time.sleep(0.2)
    real, met = accounts._home_renamed, []

    class Meanwhile:
        def __init__(self, conn):
            self.conn = conn

        def execute(self, sql, *args):
            if "UPDATE trash_kept" in sql and not met:
                files._finish()
                met.append(_at("Users/Bea/a.jpg"))
            return self.conn.execute(sql, *args)
    monkeypatch.setattr(accounts, "_home_renamed", lambda conn, *a: real(Meanwhile(conn), *a))
    assert cl.put(f"/api/accounts/{uid}", json={"name": "Bea"}).status_code == 200
    assert met == [a] and _kept() == [] and _knows(a) == _renamed(before, "Ann", "Bea")


def test_nothing_waits_in_review_to_go_into_a_folder_that_was_locked_meanwhile(cl):
    """Locking a folder takes away what waits in Review to go in there: nobody could say yes to it, and it names the
    folder (locked.forget). What was suggested for a file in the Trash is kept with it, and came back all the same."""
    a, b, c = _known("T1/a.jpg"), _known("T1/Box/b.jpg"), _known("T1/Box/c.jpg")
    os.makedirs(_full("T1/Papers/Old"))
    _run("DELETE FROM suggestions")
    _suggest(a, "T1/a.jpg", "T1/Papers/a.jpg"), _suggest(b, "T1/Box/b.jpg", "T1/Papers/Old/b.jpg")
    stays = [_suggest(c, "T1/Box/c.jpg", "T1/Papers too/c.jpg"), _suggest(a, "T1/a.jpg", "T1/Papers/scan.jpg", "rejected")]
    _trash(cl, a, folders=["T1/Box"])
    assert cl.post("/api/locked", json={"path": "T1/Papers"}).status_code == 200
    assert _restore(cl, "_to_delete/T1/a.jpg", "_to_delete/T1/Box") == ["T1/a.jpg", "T1/Box"]
    assert (_at("T1/a.jpg"), _at("T1/Box/b.jpg"), _at("T1/Box/c.jpg")) == (a, b, c)
    assert [r["id"] for r in _rows("SELECT id FROM suggestions ORDER BY id")] == stays


@pytest.mark.parametrize("root", [True, False])
def test_a_folder_on_a_drive_of_its_own_goes_to_the_trash_and_back_with_all_that_belongs_to_it(cl, monkeypatch, root):
    """From another drive to the Trash and back it's copied both times. It arrives whole each time, with its dates, is
    still whose it was (organize._same_owner), and OneNAS knows its files as it did (organize.move, put_back). A
    scan that comes round in between changes nothing about that. One file put back by itself goes the same way, and
    the folder that's made for it is whose the one around it is (organize.make_dirs)."""
    a, b = _known("T1/Drive/Box/a.jpg"), _known("T1/Drive/Box/Deep/b.jpg")
    os.symlink("a.jpg", _full("T1/Drive/Box/link"))
    for f in ("T1/Drive/Box/a.jpg", "T1/Drive/Box/Deep"):
        os.utime(_full(f), (1_600_000_000, 1_600_000_000))
    _run("UPDATE items SET mtime = to_timestamp(1600000000) WHERE id = %s", a)
    before = {i: _knows(i) for i in (a, b)}
    real, drive, given = os.rename, os.path.realpath(_full("T1/Drive")) + os.sep, {}

    def rename(src, dst, **k):
        if len({os.path.realpath(p).startswith(drive) for p in (src, dst)}) == 2:
            raise OSError(errno.EXDEV, os.strerror(errno.EXDEV))
        return real(src, dst, **k)

    def chown(path, uid, gid, **k):
        given[os.path.basename(path)] = (uid, gid)
        if not root:
            raise PermissionError(errno.EPERM, os.strerror(errno.EPERM))
    monkeypatch.setattr(os, "rename", rename)
    monkeypatch.setattr(os, "chown", chown)
    st = os.stat(_full("T1/Drive"))
    for back in ("T1/Drive/Box", "T1/Drive/Box/Deep/b.jpg"):
        given.clear()
        _trash(cl, folders=["T1/Drive/Box"])
        assert {given[n] for n in ("a.jpg", "Deep", "b.jpg", "link")} == {(st.st_uid, st.st_gid)}
        assert not os.path.lexists(_full("T1/Drive/Box")) and _listed(cl) == [("_to_delete/T1/Drive/Box", "T1/Drive/Box", True)]
        assert _kept() == ["_to_delete/T1/Drive/Box/Deep/b.jpg", "_to_delete/T1/Drive/Box/a.jpg"]
        _scan()
        given.clear()
        assert _restore(cl, f"_to_delete/{back}") == [back]
        assert set(given.values()) == {(st.st_uid, st.st_gid)} and "b.jpg" in given
        assert _at("T1/Drive/Box/Deep/b.jpg") == b and _knows(b) == before[b]
        _scan()
        assert _at("T1/Drive/Box/Deep/b.jpg") == b and _knows(b) == before[b]
        if back == "T1/Drive/Box":
            assert _at("T1/Drive/Box/a.jpg") == a and _knows(a) == before[a] and _kept() == []
            assert [int(os.stat(_full(f"T1/Drive/Box/{n}")).st_mtime) for n in ("a.jpg", "Deep")] == [1_600_000_000] * 2
            assert os.readlink(_full("T1/Drive/Box/link")) == "a.jpg"
    assert _kept() == ["_to_delete/T1/Drive/Box/a.jpg"] and _at("T1/Drive/Box/a.jpg") is None
    # and no copy that was only half way there is left anywhere, under the name it had until it was whole
    assert {n for _, ds, fs in os.walk(_full("")) for n in ds + fs if n.startswith(".onenas-")} <= {".onenas-versions"}


def _days(monkeypatch, days):
    """How long ago things came into the Trash, in days, as in test_fixes_s1.py. One that isn't named here is a file last
    touched years ago, or a folder that has only just changed."""
    from onenas import config, files

    def when(full):
        rel = os.path.relpath(full, os.path.realpath(config.DATA_ROOT))
        return time.time() - 86400 * days.get(rel, 1000 if os.path.isfile(full) else 0)
    monkeypatch.setattr(files, "_when", when)
    return days


def test_onenas_stopped_right_after_the_folders_row_was_written(cl, monkeypatch):
    """The note that says a folder goes to the Trash is written before the folder is moved (organize.move), and what's known
    about its files is put aside before that too. Stopped right there, the folder is where it always was: started
    again, OneNAS knows its files as before, tells nobody that they're gone, and the folder can go to the Trash, whole."""
    from onenas import files, organize
    a, b = _known("T1/Box/a.jpg"), _known("T1/Box/Deep/b.jpg")
    before = {i: _knows(i) for i in (a, b)}
    _run("INSERT INTO state (key, value) VALUES ('changes_since', '2026-01-01') ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value")

    def stopped(*a):
        for t in ("moves", "moving", "trash_kept"):
            _run(f"CREATE TABLE t1_{t} AS SELECT * FROM {t}")
        raise RuntimeError("the server stopped here")
    try:
        with monkeypatch.context() as m:
            m.setattr(organize, "_transfer", stopped)
            with pytest.raises(RuntimeError):
                cl.post("/api/fs/trash", json={"folders": ["T1/Box"]})
        for t in ("moves", "moving", "trash_kept"):             # what was done after that wasn't when it was stopped
            _run(f"DELETE FROM {t}")
            _run(f"INSERT INTO {t} SELECT * FROM t1_{t}")
    finally:
        _run("DROP TABLE IF EXISTS t1_moves, t1_moving, t1_trash_kept")
    row, = _rows("SELECT id, from_path, to_path FROM moving")
    assert (row["from_path"], row["to_path"]) == ("T1/Box", "_to_delete/T1/Box") and len(_kept()) == 2 and not organize._moving
    assert _rows("SELECT 1 FROM moves") == []

    files._settle_moves()
    days = _days(monkeypatch, {})
    assert files.empty_old() + files.empty_old() == 0           # twice: what's kept about a file that isn't there goes at the second look
    _scan()
    assert _listed(cl) == [] and _kept() == [] and _rows("SELECT 1 FROM file_events") == []
    assert _at("T1/Box/a.jpg") == a and _at("T1/Box/Deep/b.jpg") == b and {i: _knows(i) for i in (a, b)} == before
    _trash(cl, folders=["T1/Box"])
    assert _listed(cl) == [("_to_delete/T1/Box", "T1/Box", True)]
    days["_to_delete/T1/Box"] = 29
    assert files.empty_old() == 0 and _restore(cl, "_to_delete/T1/Box") == ["T1/Box"]
    assert {i: _knows(i) for i in (a, b)} == before and _kept() == []


def test_the_same_folder_goes_to_the_trash_again_and_again(cl, monkeypatch):
    """To the same place each time, with new rows in moves and new days, and its files are known each time it's back. A
    second one of its name that goes in beside it has its own days, and its own files."""
    from onenas import files
    a = _known("T1/Box/a.jpg")
    before, days = {a: _knows(a)}, _days(monkeypatch, {})
    for _ in range(3):
        _trash(cl, folders=["T1/Box"])
        assert _listed(cl) == [("_to_delete/T1/Box", "T1/Box", True)] and _kept() == ["_to_delete/T1/Box/a.jpg"] and files.empty_old() == 0
        assert _restore(cl, "_to_delete/T1/Box") == ["T1/Box"] and _at("T1/Box/a.jpg") == a and _knows(a) == before[a] and _kept() == []
    _trash(cl, folders=["T1/Box"])
    c = _known("T1/Box/c.jpg")
    before[c] = _knows(c)
    _trash(cl, folders=["T1/Box"])
    assert _kept() == ["_to_delete/T1/Box (2)/c.jpg", "_to_delete/T1/Box/a.jpg"]
    days.update({"_to_delete/T1/Box": 31, "_to_delete/T1/Box (2)": 2})      # the first one's days are over
    assert files.empty_old() == 1 and _listed(cl) == [("_to_delete/T1/Box (2)", "T1/Box", True)] and _kept() == ["_to_delete/T1/Box (2)/c.jpg"]
    assert _restore(cl, "_to_delete/T1/Box (2)") == ["T1/Box"] and _at("T1/Box/c.jpg") == c and _knows(c) == before[c]
    days.clear()
    _trash(cl, folders=["T1/Box"])                              # where the first one was, which is gone for good
    assert _listed(cl) == [("_to_delete/T1/Box", "T1/Box", True)] and files.empty_old() == 0
    assert _restore(cl, "_to_delete/T1/Box") == ["T1/Box"] and os.listdir(_full("T1/Box")) == ["c.jpg"] and _knows(c) == before[c]


def test_a_name_that_ends_in_a_space_or_a_dot_is_known_again_too(cl):
    """Such a name is a real one (organize.safe_rel, exact), and "Trip " is another folder than "Trip": each goes to the
    Trash and comes back as itself, from the Trash page and with Undo, with what OneNAS knew about it."""
    try:
        _write("T1/try ./x ")
    except OSError:
        pytest.skip("this disk takes no such names")
    a, b, c, d = (_known(f"T1/{n}") for n in ("Trip /a.jpg ", "Trip /Day 2./b.jpg", "Trip/c.jpg", "pic.jpg."))
    before = {i: _knows(i) for i in (a, b, c, d)}
    _trash(cl, d, folders=["T1/Trip "])
    assert _listed(cl) == [("_to_delete/T1/Trip ", "T1/Trip ", True), ("_to_delete/T1/pic.jpg.", "T1/pic.jpg.", False)] and _at("T1/Trip/c.jpg") == c
    assert _restore(cl, "_to_delete/T1/Trip /Day 2./b.jpg", "_to_delete/T1/pic.jpg.") == ["T1/Trip /Day 2./b.jpg", "T1/pic.jpg."]
    undo, = _rows("SELECT id FROM moves WHERE to_path = '_to_delete/T1/Trip '")
    os.rename(_full("T1/Trip "), _full("T1/aside"))             # the folder that was made for that one file
    assert cl.post(f"/api/moves/{undo['id']}/undo").json() == {"path": "T1/Trip "}
    os.rename(_full("T1/aside/Day 2."), _full("T1/Trip /Day 2."))
    _trash(cl, folders=["T1/Trip"])
    assert _restore(cl, "_to_delete/T1/Trip") == ["T1/Trip"]
    assert [_at(f"T1/{n}") for n in ("Trip /a.jpg ", "Trip /Day 2./b.jpg", "Trip/c.jpg", "pic.jpg.")] == [a, b, c, d]
    assert {i: _knows(i) for i in before} == before and _kept() == []


def test_the_same_things_put_back_by_several_at_the_same_moment(cl, monkeypatch):
    """Two people press "Put back", or one presses it twice. Each thing comes back once, under its own name, and is known;
    who comes second hears that it isn't in the Trash any more, or got the rest."""
    from onenas import files, organize
    a, b, i = _known("T1/Box/a.jpg"), _known("T1/Box/b.jpg"), _known("T1/pic.jpg")
    before = {x: _knows(x) for x in (a, b, i)}
    _trash(cl, i, folders=["T1/Box"])
    real, said = organize._transfer, []
    monkeypatch.setattr(organize, "_transfer", lambda *a: (time.sleep(0.3), real(*a)))
    ask = lambda: said.append(cl.post("/api/trash/restore", json={"paths": ["_to_delete/T1/Box", "_to_delete/T1/pic.jpg"]}))
    three = [threading.Thread(target=ask) for _ in range(3)]
    for t in three:
        t.start()
    for t in three:
        t.join(30)
    assert len(said) == 3 and {r.status_code for r in said} <= {200, 404}
    assert sorted(p for r in said if r.status_code == 200 for p in r.json()["paths"]) == ["T1/Box", "T1/pic.jpg"]
    time.sleep(0.2)
    files._finish()
    assert sorted(os.listdir(_full("T1"))) == ["Box", "pic.jpg"] and _kept() == []
    assert (_at("T1/Box/a.jpg"), _at("T1/Box/b.jpg"), _at("T1/pic.jpg")) == (a, b, i) and {x: _knows(x) for x in before} == before


def test_a_folder_with_a_locked_one_in_it_goes_to_the_trash_and_back(cl, monkeypatch):
    """Browse takes none along: the locked folder would be open where it lands. One that went in while it still did comes
    back, and what's in the locked folder stays unknown on the way: nothing about it is kept, and it isn't in the index
    when it's back, while the files beside it are as they were."""
    from onenas import files
    a, _ = _known("T1/Box/a.jpg"), _known("T1/Box/Private/p.jpg")
    before = _knows(a)
    assert cl.post("/api/locked", json={"path": "T1/Box/Private"}).status_code == 200
    said = "T1/Box: There's a locked folder inside: T1/Box/Private. Choose \"Stop locking\" in its menu first"
    assert cl.post("/api/fs/trash", json={"folders": ["T1/Box"]}).json() == {"trashed": 0, "errors": [said]}
    for way in ("the Trash page", "Undo"):
        with monkeypatch.context() as m:
            m.setattr(files, "_whole", lambda c, rel: None)
            _trash(cl, folders=["T1/Box"])
        _scan()
        assert _kept() == ["_to_delete/T1/Box/a.jpg"] and os.path.isfile(_full("_to_delete/T1/Box/Private/p.jpg"))
        if way == "Undo":
            last = _rows("SELECT id FROM moves ORDER BY id DESC LIMIT 1")[0]["id"]
            assert cl.post(f"/api/moves/{last}/undo").json() == {"path": "T1/Box"}
        else:
            assert _restore(cl, "_to_delete/T1/Box") == ["T1/Box"]
        _scan()
        assert _at("T1/Box/a.jpg") == a and _knows(a) == before and _kept() == []
        assert _rows("SELECT path FROM items") == [{"path": "T1/Box/a.jpg"}] and os.path.isfile(_full("T1/Box/Private/p.jpg"))
