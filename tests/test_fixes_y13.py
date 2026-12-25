"""The Trash: what's in it and since when, putting things back, and emptying it."""
import os
import time
from datetime import datetime
from types import SimpleNamespace

import pytest
from conftest import client, reset_db

DAY = 86400


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    """Signed in as the owner, with a NAS folder of its own: its Trash is nobody else's. The hourly look has been there before."""
    from onenas import config, files, memo
    reset_db()
    t = client(addons=())
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "TRASH_DAYS", 30)
    memo.forget()
    os.makedirs(tmp_path / "_to_delete")
    assert files.empty_old() == 0
    yield t
    memo.forget()


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _rows(sql, *a):
    from onenas import db
    with db.connect() as c:
        return c.execute(sql, a).fetchall()


def _run(sql, *a):
    from onenas import db
    with db.connect() as c:
        c.execute(sql, a)


def _file(rel, body=b"x"):
    """A file on the disk and in the index, last written long ago. Its number."""
    from onenas import db, scanner
    os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
    with open(_full(rel), "wb") as f:
        f.write(body)
    os.utime(_full(rel), (1.6e9,) * 2)
    with db.connect() as c:
        return scanner.index_one(c, rel)


def _trash(cl, *ids, folders=()):
    r = cl.post("/api/fs/trash", json={"item_ids": list(ids), "folders": list(folders)}).json()
    assert r == {"trashed": len(ids) + len(folders), "errors": []}, r


def _listed(cl):
    """What the Trash page lists: where each thing is, where it was, and whether it's a folder that went in whole."""
    return sorted((e["path"], e["from"], e["folder"]) for e in cl.get("/api/trash").json()["items"])


def _here(rel):
    return os.path.lexists(_full(rel))


def _by_hand(rel, to=None):
    """Somebody moves something over the network, without OneNAS: into the Trash's folder, or to where it's said."""
    to = _full(to or "_to_delete/" + rel)
    os.makedirs(os.path.dirname(to), exist_ok=True)
    os.rename(_full(rel), to)


# ---------------------------------------------------------------- since when something is in there
class Days:
    """Days go by. A disk's own dates can't be set, so what happened on one of these days is told by when it really did: every
    date from the disk, and every move there's a row of, counts from the day it was made on."""

    def __init__(self, monkeypatch):
        from onenas import files
        self.began, self.real, self.rows = [(0.0, 0)], files._when, 0
        monkeypatch.setattr(files, "_when", lambda full: self.when(self.real(full)))
        monkeypatch.setattr(files, "time", SimpleNamespace(time=self.now, monotonic=time.monotonic, sleep=time.sleep))

    def when(self, t):
        return t + DAY * next(day for since, day in reversed(self.began) if since <= t)

    def now(self):
        return self.when(time.time())

    def moves(self):
        """The rows of what was moved today get today's date."""
        day = self.began[-1][1]
        _run("UPDATE moves SET moved_at = moved_at + %s * interval '1 day', undone_at = undone_at + %s * interval '1 day' WHERE id > %s", day, day, self.rows)
        self.rows = _rows("SELECT coalesce(max(id), 0) AS n FROM moves")[0]["n"]

    def on(self, day):
        self.moves()
        time.sleep(0.03)                # a disk doesn't tell what's closer together
        self.began.append((time.time(), day))
        time.sleep(0.03)

    def look(self, day):
        """The hourly look, on that day. How many things it deleted for good."""
        from onenas import files
        self.on(day)
        return files.empty_old()


@pytest.fixture()
def days(cl, monkeypatch):
    return Days(monkeypatch)


def _no_change_dates(monkeypatch):
    """A disk with FAT or exFAT, which writes down when a file was last written and not when it was moved: once the NAS has been
    started again that's all there is to see. Folders have the date of all the others here too."""
    from onenas import files
    monkeypatch.setattr(files, "_when", lambda full: 1.6e9)


@pytest.mark.parametrize("disk", ["ext4", "FAT"])
@pytest.mark.parametrize("left", ["emptied", "deleted for good", "deleted over the network", "put back"])
@pytest.mark.parametrize("what", ["G/sub.txt", "G/sub/a.txt"])
def test_nothing_new_in_the_trash_goes_by_the_date_of_what_was_at_its_place(cl, days, monkeypatch, what, left, disk):
    """A file or a folder that OneNAS had put into the Trash has gone from there, and a new one was made under its name. Later
    on the folder it's in is moved into the Trash by hand: what's in there was taken for the first one still, whose days
    were over, and deleted for good at the next look."""
    if disk == "FAT":
        _no_change_dates(monkeypatch)
    i, whole = _file(what, b"the first one"), what == "G/sub/a.txt"
    _trash(cl, *([] if whole else [i]), folders=["G/sub"] if whole else [])
    _file(what, b"a new one")                                   # within the hour
    sub = "_to_delete/G/sub" + ("" if whole else ".txt")
    assert _listed(cl) == [(sub, sub[len("_to_delete/"):], whole)]
    assert days.look(0) == days.look(29) == 0
    if left == "emptied":
        assert days.look(31) == 1
    elif left == "deleted for good":
        assert cl.post("/api/trash/delete", json={"paths": [sub]}).json()["deleted"] == 1
    elif left == "put back":
        assert cl.post("/api/trash/restore", json={"paths": [sub]}).json()["restored"] == 1
    else:
        _by_hand("_to_delete/G", "elsewhere")
        assert days.look(31) == 0
    assert not _here("_to_delete/G")
    days.on(40)
    _by_hand("G")
    assert days.look(40) == 0 and _here(f"_to_delete/{what}")           # it has only just come
    assert days.look(69) == 0 and _here(f"_to_delete/{what}")
    assert days.look(71) >= 1 and not _here("_to_delete/G")             # and goes when its own days are over


def test_what_was_out_of_the_trash_for_a_while_begins_its_days_again(cl, days):
    """Somebody takes a folder with a file that was in the Trash out of there, and moves it in again weeks later. Nothing about
    the file tells of that: it's the folder it's in that was moved."""
    _trash(cl, _file("G/sub.txt"))
    assert days.look(0) == 0
    _by_hand("_to_delete/G", "G")
    assert days.look(1) == 0
    days.on(40)
    _by_hand("G")
    assert days.look(40) == days.look(69) == 0 and _here("_to_delete/G/sub.txt")
    assert days.look(71) == 1 and not _here("_to_delete/G")


@pytest.mark.parametrize("why", ["on hold", "Trash days 0"])
def test_what_leaves_the_trash_while_nothing_is_deleted_there_is_known_too(cl, days, monkeypatch, why):
    """The same when OneNAS was on hold just then, or kept everything in the Trash: it deletes nothing, but it still looks."""
    from onenas import changes, config, db
    _trash(cl, _file("G/sub.txt"))
    assert days.look(0) == 0
    with db.connect() as c:
        changes.hold(c, "a lot of files changed at once") if why == "on hold" else monkeypatch.setattr(config, "TRASH_DAYS", 0)
        assert days.look(35) == 0 and _here("_to_delete/G/sub.txt")
        _by_hand("_to_delete/G", "G")
        assert days.look(36) == 0
        days.on(40)
        _by_hand("G")
        changes.release(c) if why == "on hold" else monkeypatch.setattr(config, "TRASH_DAYS", 30)
    assert days.look(40) == days.look(69) == 0 and _here("_to_delete/G/sub.txt")
    assert days.look(71) == 1 and not _here("_to_delete/G")


def test_what_comes_in_by_hand_while_the_trash_is_being_emptied_stays(cl, days, monkeypatch):
    """Deleting a big folder for good takes a while. By the time the next thing's turn has come, somebody may have put something
    else at its place over the network."""
    from onenas import files
    _trash(cl, _file("one.txt", b"the first one"), _file("two.txt", b"the first one"))
    assert days.look(0) == 0
    delete, first = files._delete, []

    def and_meanwhile(*a):
        delete(*a)
        if not first:                   # whichever that was: the other one makes way for a new one
            first.append("two.txt" if a[-1].endswith("one.txt") else "one.txt")
            os.unlink(_full("_to_delete/" + first[0]))
            _file(first[0], b"a new one")
            _by_hand(first[0])
    monkeypatch.setattr(files, "_delete", and_meanwhile)
    assert days.look(31) == 1 and os.listdir(_full("_to_delete")) == first
    assert days.look(32) == days.look(61) == 0 and open(_full("_to_delete/" + first[0])).read() == "a new one"
    assert days.look(63) == 1


def test_a_folder_that_was_emptied_file_by_file_leaves_no_date_behind(cl, days, monkeypatch):
    """The last file is put back out of a folder in the Trash, and the empty folder goes from there. One of that name that somebody
    moves in by hand within the hour isn't it, though a disk without change dates has nothing that tells them apart."""
    _no_change_dates(monkeypatch)
    _file("G/a.txt")
    _trash(cl, folders=["G"])
    assert days.look(0) == days.look(29) == 0
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/G/a.txt"]}).json()["paths"] == ["G/a.txt"] and not _here("_to_delete/G")
    _by_hand("G")
    assert days.look(31) == days.look(58) == 0 and _here("_to_delete/G/a.txt")
    assert days.look(62) == 1 and not _here("_to_delete/G")


def test_what_somebody_puts_into_a_folder_in_the_trash_waits_out_its_own_days(cl, days):
    """A folder that went in whole is one thing there, and was emptied by the day it went in, with what somebody had moved
    into a folder in it over the network only a moment ago: the folder of the same name, say, that they had deleted by hand."""
    _file("G/sub/old.txt")
    _trash(cl, folders=["G"])
    assert days.look(0) == days.look(29) == 0
    _file("G/sub/new.txt")
    _by_hand("G/sub/new.txt")
    assert days.look(31) == 0 and _here("_to_delete/G/sub/new.txt")
    assert days.look(58) == 0 and _here("_to_delete/G/sub/new.txt")
    assert days.look(62) == 1 and not _here("_to_delete/G")


def test_a_disk_that_keeps_no_change_date_doesnt_empty_the_trash_at_once(cl, days, monkeypatch):
    """FAT and exFAT write down when a file was last written, not when it was moved. Once the NAS has been started again that's
    all there is, and everything in the Trash looked as old as its last edit: a file of three years ago went for good within
    the hour, on the day after it was deleted."""
    _trash(cl, _file("one.txt"))
    _file("Box/two.txt")
    _trash(cl, folders=["Box"])
    _file("Hand/three.txt")
    _by_hand("Hand")
    assert days.look(0) == 0
    _no_change_dates(monkeypatch)
    assert days.look(1) == 0
    there = {e["from"]: e for e in cl.get("/api/trash").json()["items"]}
    assert sorted(there) == ["Box", "Hand/three.txt", "one.txt"]
    assert {round((datetime.fromisoformat(e["empties"]).timestamp() - days.now()) / DAY) for e in there.values()} == {30}       # and the page says so
    assert days.look(30) == 0
    assert days.look(32) == 3 and os.listdir(_full("_to_delete")) == []


def test_what_onenas_didnt_put_into_the_trash_goes_when_its_days_are_over(cl, days):
    """A file in a folder that somebody moved into the Trash by hand counted from the last time anything went into that folder or
    out of it. While that went on, it was never deleted."""
    _file("Box/old.txt")
    _by_hand("Box")
    assert days.look(0) == 0
    for day in range(6, 30, 6):             # something else comes into that folder every few days
        days.on(day)
        _file(f"Box/{day}.txt")
        _by_hand(f"Box/{day}.txt")
        assert days.look(day) == 0
    assert days.look(29) == 0 and _here("_to_delete/Box/old.txt")
    assert days.look(31) == 1 and sorted(os.listdir(_full("_to_delete/Box"))) == ["12.txt", "18.txt", "24.txt", "6.txt"]
    assert days.look(43) == 2 and sorted(os.listdir(_full("_to_delete/Box"))) == ["18.txt", "24.txt"]                 # each by its own day
    assert days.look(60) == 2 and not _here("_to_delete/Box")


def test_the_whole_trash_taken_away_for_a_while_begins_its_days_again(cl, days, monkeypatch):
    """The same when it's the Trash's own folder that somebody gives another name for some weeks. But not when nothing is there
    of what OneNAS knows: then the main folder is encrypted, and nobody has opened it yet."""
    from onenas import scanner
    monkeypatch.setattr(scanner, "MAIN_FEW", 1)
    _trash(cl, _file("one.txt"), _file("G/two.txt"))
    _file("stays.txt")
    _run("UPDATE items SET added_at = now() - interval '1 day'")
    assert days.look(0) == 0
    nas = os.path.normpath(_full(""))
    os.rename(nas, nas + " not open")
    os.mkdir(nas)
    assert days.look(10) == 0
    os.rmdir(nas)
    os.rename(nas + " not open", nas)
    assert days.look(11) == 0 and {round((datetime.fromisoformat(e["empties"]).timestamp() - days.now()) / DAY) for e in cl.get("/api/trash").json()["items"]} == {19}
    os.rename(_full("_to_delete"), _full("another name"))
    assert days.look(30) == 0
    days.on(40)
    os.rename(_full("another name"), _full("_to_delete"))
    assert days.look(40) == days.look(69) == 0 and _here("_to_delete/one.txt") and _here("_to_delete/G/two.txt")
    assert days.look(71) == 2 and os.listdir(_full("_to_delete")) == []


def test_after_a_restore_the_days_in_the_trash_begin_again(cl, days):
    """A backup that's put in place says of what's in the Trash since when it's there, as it was on the day of the backup. It may
    have been out of there since."""
    from onenas import changes, db
    _trash(cl, _file("G/sub.txt"))
    assert days.look(0) == 0
    _by_hand("_to_delete/G", "G")                               # after the backup
    days.on(20)
    _by_hand("G")
    with db.connect() as c:
        db.set_state(c, "move_waiting", "1")                    # as backup.sh leaves a backup that it has put in place
        changes.hold(c, "after a restore", by="move")
    assert cl.post("/api/move/ready", json={"anyway": True}).json() == {"ok": True}
    assert days.look(20) == days.look(49) == 0 and _here("_to_delete/G/sub.txt")
    assert days.look(51) == 1 and not _here("_to_delete/G")


def test_the_trash_as_it_was_before_the_update_keeps_its_days(cl, days, monkeypatch):
    """What moves had taken to the Trash before OneNAS wrote down what it finds there goes by the day of its move, also on a
    disk that has no other date for it. What no move tells of begins when it's first found, whatever its date, and so does
    what has a later date than the move had: that's something else with its name."""
    from onenas import files
    _trash(cl, _file("one.txt"))
    _file("Box/two.txt")
    _trash(cl, folders=["Box"])
    _file("Hand/three.txt")
    _by_hand("Hand")
    _file("Hand/four.txt")
    _by_hand("Hand/four.txt")
    _trash(cl, _file("Hand/five.txt"))
    assert cl.post("/api/trash/delete", json={"paths": ["_to_delete/Hand/five.txt"]}).json()["deleted"] == 1
    _file("Hand/five.txt")
    _by_hand("Hand/five.txt")
    real = files._when
    dates = {"one.txt": lambda full: os.lstat(full).st_mtime, "four.txt": lambda full: 0.0, "five.txt": lambda full: real(full) + 600}
    monkeypatch.setattr(files, "_when", lambda full: dates.get(os.path.basename(full), real)(full))
    days.on(20)
    _run("DELETE FROM state WHERE key = 'trash_looked'")        # the update
    _run("DELETE FROM trash_seen")
    assert days.look(20) == days.look(29) == 0
    assert days.look(31) == 2 and sorted(os.listdir(_full("_to_delete/Hand"))) == ["five.txt", "four.txt", "three.txt"]
    assert days.look(49) == 0
    assert days.look(51) == 3 and os.listdir(_full("_to_delete")) == []


def test_one_thing_with_a_date_out_of_this_world_doesnt_keep_the_rest_in_the_trash(cl, days, monkeypatch):
    """A disk that has something wrong with it can say that a file was changed in the year 20,000."""
    from onenas import files
    _trash(cl, _file("one.txt"), _file("odd.txt"))
    real = files._when
    monkeypatch.setattr(files, "_when", lambda full: 6e11 if full.endswith("odd.txt") else real(full))
    assert days.look(0) == 0
    assert days.look(31) == 1 and os.listdir(_full("_to_delete")) == ["odd.txt"]
