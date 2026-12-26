"""The Trash: what's in it and since when, putting things back, and emptying it."""
import errno
import os
import stat
import time
from concurrent.futures import ThreadPoolExecutor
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
    """What moves had taken to the Trash before OneNAS wrote down what it finds there goes by the day of its move, when the disk
    has that day as well. What no move tells of begins when it's first found, whatever its date, and so does what has a later
    date than the move had: that's something else with its name. And what has an older one: a disk with FAT or exFAT can't
    tell, and then this can be something else too."""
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
    assert days.look(31) == 1 and not _here("_to_delete/Box") and sorted(os.listdir(_full("_to_delete/Hand"))) == ["five.txt", "four.txt", "three.txt"]
    assert days.look(49) == 0
    assert days.look(51) == 4 and os.listdir(_full("_to_delete")) == []


@pytest.mark.parametrize("disk", ["ext4", "FAT"])
def test_what_lies_where_a_move_had_taken_something_else_before_the_update(cl, days, monkeypatch, disk):
    """The row of that move is still there, long after what it took there has gone. On a disk without change dates nothing said
    that this isn't what lies there now, and that was deleted for good at the very first look."""
    if disk == "FAT":
        _no_change_dates(monkeypatch)
    _trash(cl, _file("a.txt", b"the first one"))
    days.on(5)
    os.unlink(_full("_to_delete/a.txt"))                        # over the network
    days.on(40)
    _file("a.txt", b"another one")
    _by_hand("a.txt")
    _run("DELETE FROM state WHERE key = 'trash_looked'")        # the update
    _run("DELETE FROM trash_seen")
    assert days.look(40) == days.look(69) == 0 and open(_full("_to_delete/a.txt")).read() == "another one"
    assert days.look(71) == 1


def test_one_thing_with_a_date_out_of_this_world_doesnt_keep_the_rest_in_the_trash(cl, days, monkeypatch):
    """A disk that has something wrong with it can say that a file was changed in the year 20,000."""
    from onenas import files
    _trash(cl, _file("one.txt"), _file("odd.txt"))
    real = files._when
    monkeypatch.setattr(files, "_when", lambda full: 6e11 if full.endswith("odd.txt") else real(full))
    assert days.look(0) == 0
    assert days.look(31) == 1 and os.listdir(_full("_to_delete")) == ["odd.txt"]


def test_what_came_out_while_the_database_was_away_is_out(cl, days, monkeypatch):
    """Its move is recorded as soon as the database is back, over another connection. That it isn't in the Trash any more was still
    to be written down over the old one: an error, for something that was where it belongs and recorded there."""
    from onenas import db, organize
    _trash(cl, _file("Docs/a.txt"))
    assert days.look(0) == 0 and len(_rows("SELECT 1 FROM trash_seen")) == 1
    transfer, wait = organize._transfer, time.sleep
    with db.connect() as c, monkeypatch.context() as m:
        pid = c.execute("SELECT pg_backend_pid() AS pid").fetchone()["pid"]

        def _transfer(*a):
            transfer(*a)
            _run("SELECT pg_terminate_backend(%s)", pid)
            while _rows("SELECT 1 FROM pg_stat_activity WHERE pid = %s", pid):
                wait(0.02)
        m.setattr(organize, "_transfer", _transfer)
        m.setattr(organize.time, "sleep", lambda s: None)
        assert organize.move(c, "_to_delete/Docs/a.txt", "Docs/a.txt", "restored") == "Docs/a.txt"
    assert _here("Docs/a.txt") and not _here("_to_delete/Docs") and _rows("SELECT 1 FROM trash_seen") == []


# ---------------------------------------------------------------- who may look into it over the NAS's own file sharing
def _rights(*folders):
    return [oct(stat.S_IMODE(os.stat(_full(f)).st_mode)) for f in folders]


def _shut_folders():
    """A folder for its owner alone, one for a group, one that shows nobody else its names, and one for everybody."""
    ids = [_file(f"{folder}/a.txt") for folder in ("Users/Ann", "Family", "Drop", "Open")]
    _file("Users/Ann/Box/b.txt")
    for folder, rights in (("Users/Ann", 0o700), ("Family", 0o770), ("Drop", 0o711), ("Open", 0o775)):
        os.chmod(_full(folder), rights)
    return ids


SHUT = [f"_to_delete/{f}" for f in ("Users", "Users/Ann", "Users/Ann/Box", "Family", "Drop", "Open")]


def test_nobody_gets_further_into_the_trash_than_into_the_folder_it_was_in(cl):
    """The folders in the Trash are OneNAS's own, and were open to everybody who comes to the NAS over its file sharing. A file is
    mostly open itself, and shut away by its folder: what was for its owner alone could be read by all the others in there."""
    _trash(cl, *_shut_folders(), folders=["Users/Ann/Box"])
    assert _rights(*SHUT) == ["0o755", "0o700", "0o755", "0o750", "0o711", "0o755"]         # Box went in as it is, and Ann shuts it in
    _trash(cl, _file("Users/Ann/Box/c.txt"))
    os.chmod(_full("Users/Ann/Box"), 0o750)
    _trash(cl, _file("Users/Ann/Box/Deep/d.txt"))
    assert _rights(*(f"_to_delete/Users/Ann/Box (2){f}" for f in ("", "/Deep"))) == ["0o750", "0o755"]
    # OneNAS itself still lists it all, and what's put back is as open as the folder it goes to
    assert sorted(e[1] for e in _listed(cl)) == ["Drop/a.txt", "Family/a.txt", "Open/a.txt", "Users/Ann/Box", "Users/Ann/Box/Deep/d.txt", "Users/Ann/Box/c.txt", "Users/Ann/a.txt"]
    os.rmdir(_full("Users/Ann/Box/Deep"))
    os.rmdir(_full("Users/Ann/Box"))
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/Users/Ann/Box (2)/Deep/d.txt", "_to_delete/Family/a.txt"]}).json()["restored"] == 2
    assert _rights("Users/Ann/Box/Deep", "Family") == ["0o700", "0o770"]
    assert cl.post("/api/trash/delete", json={"all": True}).json()["deleted"] == 5 and os.listdir(_full("_to_delete")) == []


def test_the_trashs_folders_from_before_are_shut_as_well(cl, monkeypatch):
    """What older ones left open is shut at the next look, and so is a folder whose own one was shut since. Not a folder that isn't
    OneNAS's: one that went in whole keeps its rights, since it comes back with them, and so does somebody else's."""
    from onenas import files
    _trash(cl, *_shut_folders(), folders=["Users/Ann/Box"])
    for folder in SHUT:
        os.chmod(_full(folder), 0o755)
    os.chmod(_full("Open"), 0o750)
    with monkeypatch.context() as m:
        m.setattr(os, "geteuid", lambda: os.stat(_full("Open")).st_uid + 1)          # as if none of them were its own
        assert files.empty_old() == 0 and set(_rights(*SHUT)) == {"0o755"}
    assert files.empty_old() == 0
    assert _rights(*SHUT) == ["0o755", "0o700", "0o755", "0o750", "0o711", "0o750"]


@pytest.mark.parametrize("may", [True, False])
def test_a_group_may_look_into_the_trash_where_it_may_look_into_the_folder(cl, monkeypatch, may):
    """A family's folder is mostly its group's. Without the right to give a folder to that group (OneNAS doesn't run as root) it's
    shut for all of them: OneNAS's own group can be everybody's."""
    others = [g for g in os.getgroups() if g != os.stat(_full("")).st_gid]
    if not others:
        pytest.skip("this user is in one group only")
    f = _file("Family/a.txt")
    os.chown(_full("Family"), -1, others[0])
    os.chmod(_full("Family"), 0o770)
    chown, asked = os.chown, []

    def refused(path, uid, gid, **k):
        asked.append((os.path.relpath(path, _full("")), uid, gid))
        if not may:
            raise PermissionError(1, "Operation not permitted")
        chown(path, uid, gid, **k)
    monkeypatch.setattr(os, "chown", refused)
    _trash(cl, f)
    assert asked == [("_to_delete/Family", -1, others[0])]
    assert _rights("_to_delete/Family") == ["0o750" if may else "0o700"]
    assert (os.stat(_full("_to_delete/Family")).st_gid == others[0]) is may


def test_what_was_shut_in_the_trash_isnt_opened_for_another_folder_of_that_name(cl):
    """What's in there came from the folder that had the name then. With a new one, which lets more of them in, the next look (or the
    next file from there) let them into what had been for its owner alone."""
    from onenas import files
    f = _file("Docs/mine.txt")
    os.chmod(_full("Docs"), 0o700)
    _trash(cl, f)
    os.rename(_full("Docs"), _full("My own"))
    f = _file("Docs/ours.txt")
    os.chmod(_full("Docs"), 0o750)
    assert files.empty_old() == 0 and _rights("_to_delete/Docs") == ["0o700"]
    _trash(cl, f)
    assert _rights("_to_delete/Docs") == ["0o700"]
    # one that gets shut further goes along with it
    f = _file("Work/a.txt")
    os.chmod(_full("Work"), 0o755)
    _trash(cl, f)
    for own, then in ((0o755, 0o755), (0o750, 0o750), (0o711, 0o710), (0o750, 0o710), (0o755, 0o710), (0o700, 0o700), (0o777, 0o700)):
        os.chmod(_full("Work"), own)
        assert files.empty_old() == 0 and _rights("_to_delete/Work") == [oct(then)]


def test_what_one_group_may_look_into_in_the_trash_isnt_given_to_another(cl):
    from onenas import files
    groups = [g for g in os.getgroups() if g != os.stat(_full("")).st_gid]
    if len(groups) < 2:
        pytest.skip("this user isn't in two groups")
    f = _file("Family/a.txt")
    os.chown(_full("Family"), -1, groups[0])
    os.chmod(_full("Family"), 0o770)
    _trash(cl, f)
    assert files.empty_old() == 0 and _rights("_to_delete/Family") == ["0o750"] and os.stat(_full("_to_delete/Family")).st_gid == groups[0]
    os.rename(_full("Family"), _full("The family's"))
    _file("Family/b.txt")
    os.chown(_full("Family"), -1, groups[1])
    os.chmod(_full("Family"), 0o770)
    # neither the one, which has nothing to look for in the new folder any more, nor the other, which had nothing in the old one
    assert files.empty_old() == files.empty_old() == 0
    assert _rights("_to_delete/Family") == ["0o700"] and os.stat(_full("_to_delete/Family")).st_gid == groups[0]


def test_the_original_of_a_searchable_copy_is_no_more_open_than_it_was(cl):
    """The same with the originals that OneNAS keeps when it makes a scan searchable: their folders were as open as the main one."""
    from onenas import db, organize
    os.chmod(_full(""), 0o775)
    _shut_folders()
    _file("Users/Ann/scan.pdf")
    with db.connect() as c, organize.set_aside(c, "Users/Ann/scan.pdf", "_originals/Users/Ann/scan.pdf", "Users/Ann/scan.pdf"):
        with open(_full("Users/Ann/scan.pdf"), "wb") as f:
            f.write(b"its searchable copy")
    assert _here("_originals/Users/Ann/scan.pdf")
    assert _rights("_originals", "_originals/Users", "_originals/Users/Ann") == ["0o775", *_rights("Users"), "0o700"]


# ---------------------------------------------------------------- deleting for good
def _stuck(monkeypatch, *names):
    """The disk says no when one of these is to be deleted."""
    from onenas import files
    delete = files._delete

    def _delete(*a, **k):
        if os.path.basename(a[-1]) in names:
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), a[-1])
        delete(*a, **k)
    monkeypatch.setattr(files, "_delete", _delete)


def _said(what="Deleted"):
    return [r["detail"] for r in _rows("SELECT detail FROM activity WHERE kind = 'delete' AND detail LIKE %s ORDER BY id", what + "%")]


def test_one_thing_that_cant_be_deleted_doesnt_keep_the_rest_in_the_trash(cl, monkeypatch):
    """Empty Trash stopped there with a server error: what had gone before it was in no list of what was done, the rest stayed,
    and every new try stopped at the same thing."""
    _trash(cl, _file("Docs/a.txt", b"12345"))
    _trash(cl, _file("stuck.txt"))
    _trash(cl, _file("b.txt", b"123"))
    _stuck(monkeypatch, "stuck.txt")
    r = cl.post("/api/trash/delete", json={"all": True})
    assert (r.status_code, r.json()) == (200, {"deleted": 2, "bytes": 8, "errors": ["_to_delete/stuck.txt: Permission denied"]})
    assert os.listdir(_full("_to_delete")) == ["stuck.txt"] and _said() == ["Deleted 2 items from the Trash for good (0.0 MB)"]
    # when nothing could be deleted, that's the answer: "0 deleted" would be taken for an empty Trash
    for body in ({"all": True}, {"paths": ["_to_delete/stuck.txt", "_to_delete/b.txt"]}):
        r = cl.post("/api/trash/delete", json=body)
        assert (r.status_code, r.json()) == (500, {"detail": "The NAS couldn't delete that (Permission denied)."})
    assert len(_said()) == 1 and [e[1] for e in _listed(cl)] == ["stuck.txt"]
    # and what isn't there any more is no trouble
    assert cl.post("/api/trash/delete", json={"paths": ["_to_delete/b.txt"]}).json() == {"deleted": 0, "bytes": 0, "errors": []}


def test_what_is_busy_in_the_trash_is_said_to_be(cl, monkeypatch):
    """Something in the Trash that's just being put back, to another drive say, isn't deleted meanwhile. Nothing told of that."""
    from onenas import organize
    monkeypatch.setattr(organize, "TURN", 0.2)
    _trash(cl, _file("busy.txt"), _file("a.txt"))
    with organize.on_its_way("_to_delete/busy.txt", "busy.txt"):
        with ThreadPoolExecutor(1) as other:
            r = other.submit(cl.post, "/api/trash/delete", json={"all": True}).result()
    assert r.json() == {"deleted": 1, "bytes": 1, "errors": ["_to_delete/busy.txt: OneNAS is still busy with something there. Try again in a while"]}


def test_a_folder_with_a_link_that_leads_nowhere_is_deleted_like_any_other(cl):
    """A link to something beside its folder leads nowhere as soon as that folder is in the Trash. Its size was asked of what it
    points to, so such a folder could never be deleted there, nor anything after it."""
    _file("Work/Site/page.txt", b"123")
    _file("Work/logo.txt")
    os.symlink("../logo.txt", _full("Work/Site/logo.txt"))
    _trash(cl, _file("a.txt"), folders=["Work/Site"])
    size = 4 + os.lstat(_full("_to_delete/Work/Site/logo.txt")).st_size
    assert cl.get("/api/trash").json()["bytes"] == size
    assert cl.post("/api/trash/delete", json={"all": True}).json() == {"deleted": 2, "bytes": size, "errors": []}
    assert os.listdir(_full("_to_delete")) == [] and _here("Work/logo.txt")


def test_a_link_in_the_trash_is_a_thing_of_its_own(cl):
    """Of a folder that somebody moved in by hand each file is listed by itself. "Delete for good" for a link in there deleted the
    file it points to, which nobody had asked for; and one to a folder, or one that leads nowhere, wasn't listed at all, so it
    stayed for good."""
    _file("Hand/a.txt")
    os.symlink("a.txt", _full("Hand/link.txt"))
    os.symlink("nowhere.txt", _full("Hand/gone.txt"))
    _by_hand("Hand")
    assert [e[1] for e in _listed(cl)] == ["Hand/a.txt", "Hand/gone.txt", "Hand/link.txt"]
    assert cl.post("/api/trash/delete", json={"paths": ["_to_delete/Hand/link.txt"]}).json()["deleted"] == 1
    assert sorted(os.listdir(_full("_to_delete/Hand"))) == ["a.txt", "gone.txt"]
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/Hand/gone.txt"]}).json()["paths"] == ["Hand/gone.txt"]
    assert os.readlink(_full("Hand/gone.txt")) == "nowhere.txt"
    # one to a folder is no way out of the Trash: what it leads to isn't in there
    os.symlink(_full("Hand"), _full("_to_delete/Hand/out"))
    for sent in ("_to_delete/Hand/out/gone.txt", "_to_delete/Hand/..", "_to_delete/..", "_to_delete/../Hand", "_to_delete/Hand/../../Hand"):
        assert cl.post("/api/trash/delete", json={"paths": [sent]}).json()["deleted"] == 0, sent
    assert _listed(cl) == [("_to_delete/Hand/a.txt", "Hand/a.txt", False), ("_to_delete/Hand/out", "Hand/out", False)]
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/Hand/out"]}).json()["paths"] == ["Hand/out"]
    os.rename(_full("Hand/out"), _full("_to_delete/Hand/out"))
    assert cl.post("/api/trash/delete", json={"all": True}).json()["deleted"] == 2 and os.listdir(_full("_to_delete")) == []
    assert os.path.islink(_full("Hand/gone.txt"))


def test_a_link_to_a_folder_takes_no_more_room_than_a_link(cl):
    """A link to a folder that OneNAS put into the Trash itself was listed with all that's in that folder: "Empty Trash" was to free
    room that stays taken."""
    _file("Films/long.mkv", b"x" * 5000)
    os.symlink(_full("Films"), _full("Shortcut"))
    _trash(cl, folders=["Shortcut"])
    assert _listed(cl) == [("_to_delete/Shortcut", "Shortcut", False)] and cl.get("/api/trash").json()["bytes"] < 100
    assert cl.post("/api/trash/delete", json={"all": True}).json()["bytes"] < 100 and _here("Films/long.mkv")


def _stuck_inside(monkeypatch, why=errno.EACCES):
    """A folder with twelve others in it. The disk says no to the file in every fourth of them. What it was asked to delete."""
    for k in range(12):
        _file(f"Big/{k}/{'stuck' if k % 4 == 3 else 'a'}.txt", b"123")
    unlink, asked = os.unlink, []

    def refused(path, *a, **k):
        asked.append(os.path.basename(path))
        if asked[-1] == "stuck.txt":
            raise OSError(why, os.strerror(why), path)
        unlink(path, *a, **k)
    monkeypatch.setattr(os, "unlink", refused)
    return asked


def _files_in(rel):
    return sorted(os.path.relpath(os.path.join(d, f), _full(rel)) for d, _, fs in os.walk(_full(rel)) for f in fs)


STUCK = ["11/stuck.txt", "3/stuck.txt", "7/stuck.txt"]


def test_one_thing_that_cant_be_deleted_doesnt_keep_the_rest_of_its_folder(cl, monkeypatch):
    """Single files lie in folders of OneNAS's own in there, which it can always delete from. What it can't is in a folder that went
    in whole, and all that came after it in that folder stayed as well, at every new try: a film library, for one file."""
    _stuck_inside(monkeypatch)
    _trash(cl, _file("a.txt", b"12345"), folders=["Big"])
    r = cl.post("/api/trash/delete", json={"all": True})
    (said,) = r.json().pop("errors")
    assert r.status_code == 200 and {k: v for k, v in r.json().items() if k != "errors"} == {"deleted": 1, "bytes": 5 + 9 * 3}
    assert said in [f"_to_delete/Big/{f}: Permission denied" for f in STUCK]                    # and it says which file it is
    assert _files_in("_to_delete") == [f"Big/{f}" for f in STUCK] and _said() == ["Deleted 1 item and part of 1 folder from the Trash for good (0.0 MB)"]
    assert [(e["from"], e["files"]) for e in cl.get("/api/trash").json()["items"]] == [("Big", 3)]
    # nothing more goes then, and nothing more is said to have gone
    r = cl.post("/api/trash/delete", json={"paths": ["_to_delete/Big"]})
    assert (r.status_code, r.json()) == (500, {"detail": "The NAS couldn't delete that (Permission denied)."}) and len(_said()) == 1
    # with the folder alone, it's still a no, and the list of what was done has what went
    _file("Big/b.txt")
    _by_hand("Big/b.txt")
    r = cl.post("/api/trash/delete", json={"paths": ["_to_delete/Big"]})
    assert (r.status_code, r.json()) == (500, {"detail": "The NAS couldn't delete all of that (Permission denied)."})
    assert _said()[1:] == ["Deleted part of 1 folder from the Trash for good (0.0 MB)"]
    monkeypatch.undo()


def test_the_emptying_by_days_stops_in_a_folder_where_it_did(cl, days, monkeypatch):
    """Going on is for what somebody asks to have deleted. What nobody asks for takes no more than it ever has."""
    asked = _stuck_inside(monkeypatch)
    _trash(cl, folders=["Big"])
    assert days.look(0) == days.look(29) == 0 and len(_files_in("_to_delete/Big")) == 12
    del asked[:]
    assert days.look(31) == 0 and asked.count("stuck.txt") == 1 and asked[-1] == "stuck.txt"


def test_a_disk_in_trouble_isnt_asked_for_every_file(cl, monkeypatch):
    """A network drive that has stopped answering says so after a while, to each question. That's not about one file."""
    asked = _stuck_inside(monkeypatch, errno.EIO)
    _trash(cl, folders=["Big"])
    del asked[:]
    r = cl.post("/api/trash/delete", json={"all": True})
    assert r.status_code == 500 and asked.count("stuck.txt") == 1 and asked[-1] == "stuck.txt"


def test_a_link_goes_on_the_day_the_page_says(cl, days):
    """One to a folder was listed with that day, and stayed: when anything had gone on in there, however deep, it wasn't the same any
    more. As ever, it's put off by what comes right into the folder it leads to, or by a change to the file. The page knows of that.
    One that leads nowhere, or to a folder and was put in by hand, has never gone by itself, and doesn't now that it's listed."""
    def empties():
        return {e["path"][len("_to_delete/to "):]: round((datetime.fromisoformat(e["empties"]).timestamp() - days.began[0][0] - time.time()) / DAY) if "empties" in e else None
                for e in cl.get("/api/trash").json()["items"]}
    _file("Films/2025/long.mkv")
    _file("Music/a.mp3")
    for name, to in (("films", "Films"), ("music", "Music"), ("a song", "Music/a.mp3"), ("nowhere", "gone"), ("a folder", "Films")):
        os.symlink(_full(to), _full("to " + name))
    _trash(cl, folders=["to films", "to music"])
    for name in ("a song", "nowhere", "a folder"):
        _by_hand("to " + name)
    never = {"nowhere": None, "a folder": None}
    assert days.look(0) == 0 and empties() == {"films": 30, "music": 30, "a song": 30, **never}
    days.on(10)
    _file("Films/2025/new.mkv")
    _file("Music/a.mp3", b"another")
    _file("Music/b.mp3")
    assert days.look(11) == 0 and empties() == {"films": 30, "music": 41, "a song": 41, **never}
    assert days.look(29) == 0 and days.look(31) == 1 and empties() == {"music": 41, "a song": 41, **never}
    assert days.look(40) == 0 and days.look(42) == 2 and days.look(99) == 0 and empties() == never
    assert cl.post("/api/trash/delete", json={"all": True}).json()["deleted"] == 2 and os.listdir(_full("_to_delete")) == []
    assert _files_in("Films") == ["2025/long.mkv", "2025/new.mkv"] and _files_in("Music") == ["a.mp3", "b.mp3"]


# ---------------------------------------------------------------- a name that isn't text
def test_a_name_that_is_not_text_does_not_keep_the_trash_from_opening(cl, monkeypatch):
    """An old computer wrote "café" in letters of its own, and a file can still be called that. It's no text, so no answer can hold
    it: with one such file in there, moved in by hand, the Trash didn't open at all."""
    from onenas import files
    _trash(cl, _file("E/a.txt"))
    entries = files._entries

    def with_two():                     # not every disk can hold such a name, so the list is told of them
        for b in ("\udce8", "\udce9"):
            yield {"path": f"_to_delete/caf{b}.txt", "from": f"caf{b}.txt", "folder": False, "bytes": 1, "at": 1.0}
        yield from entries()
    monkeypatch.setattr(files, "_entries", with_two)
    assert _listed(cl) == [("_to_delete/E/a.txt", "E/a.txt", False), (r"_to_delete/caf\xe8.txt", r"caf\xe8.txt", False), (r"_to_delete/caf\xe9.txt", r"caf\xe9.txt", False)]


def _of_an_old_computer(monkeypatch, *names):
    """Files right in the Trash whose names aren't text. Where the disk takes no such name (a Mac's doesn't), they are ordinary
    ones that are only listed like that."""
    from onenas import files
    for n in names:
        try:
            with open(os.fsencode(_full("_to_delete")) + b"/" + n, "wb") as f:
                f.write(b"x")
        except OSError:
            _file("_to_delete/" + n.decode("latin-1"))
            monkeypatch.setattr(files, "_shown", lambda rel: "".join(ch if ch.isascii() else f"\\x{ord(ch):x}" for ch in rel), raising=False)


def test_what_has_such_a_name_can_be_deleted_for_good(cl, monkeypatch):
    """It goes by the name it's listed with, and that tells it from the one beside it. It can't be put back from here: a move is
    written down first, and that name can't be."""
    from fastapi.testclient import TestClient
    from onenas import api
    _of_an_old_computer(monkeypatch, b"caf\xe8.txt", b"caf\xe9.txt")
    assert [e[0] for e in _listed(cl)] == [r"_to_delete/caf\xe8.txt", r"_to_delete/caf\xe9.txt"]
    _trash(cl, _file("a.txt"))
    r = cl.post("/api/trash/restore", json={"paths": [r"_to_delete/caf\xe9.txt", "_to_delete/a.txt"]})
    why = "Its name has letters in it that OneNAS can't read. Take it out of _to_delete with the NAS's own file manager"
    assert (r.status_code, r.json()) == (200, {"restored": 1, "paths": ["a.txt"], "errors": [rf"_to_delete/caf\xe9.txt: {why}"]})
    who = {"name": "Ann", "password": "Another-Strong-Pass-88"}
    assert cl.post("/api/accounts", json={**who, "role": "editor"}).status_code == 200
    ann = TestClient(api.app)
    assert ann.post("/api/login", json=who).status_code == 200
    r = ann.post("/api/trash/restore", json={"paths": [r"_to_delete/caf\xe9.txt"]})
    assert (r.status_code, r.json()) == (409, {"detail": why}) and len(os.listdir(_full("_to_delete"))) == 2
    assert cl.post("/api/trash/delete", json={"paths": [r"_to_delete/caf\xe9.txt"]}).json() == {"deleted": 1, "bytes": 1, "errors": []}
    assert [e[0] for e in _listed(cl)] == [r"_to_delete/caf\xe8.txt"]
    # what can't be deleted is said with that name too
    _stuck(monkeypatch, *os.listdir(_full("_to_delete")))
    _trash(cl, _file("b.txt"))
    assert cl.post("/api/trash/delete", json={"all": True}).json() == {"deleted": 1, "bytes": 1, "errors": [r"_to_delete/caf\xe8.txt: Permission denied"]}
    # and one that isn't there any more isn't
    assert cl.post("/api/trash/delete", json={"paths": [r"_to_delete/caf\xe9.txt"]}).json()["deleted"] == 0


def test_all_such_names_are_looked_up_in_one_go(cl, monkeypatch):
    """The iPhone app empties the Trash by sending all that's listed. For each of these names all of the Trash was gone through, and
    twice: a folder of an old computer with some thousand of them was hours of work."""
    from onenas import files
    _of_an_old_computer(monkeypatch, *(f"caf\xe9 {k}.txt".encode("latin-1") for k in range(30)))
    _file(r"_to_delete/caf\xe9 7.txt", b"with that very name")
    _file("_to_delete/plain.txt")
    listed, entries, walks = [e[0] for e in _listed(cl)], files._entries, []
    assert len(listed) == 32 and listed.count(r"_to_delete/caf\xe9 7.txt") == 2 and r"_to_delete/caf\xe9 29.txt" in listed
    monkeypatch.setattr(files, "_entries", lambda: walks.append(1) or entries())
    ask = lambda what, paths: cl.post(f"/api/trash/{what}", json={"paths": paths}).json()
    r = ask("restore", [r"_to_delete/caf\xe9 1.txt", r"_to_delete/caf\xe9 2.txt", "_to_delete/plain.txt"])
    assert (r["restored"], len(r["errors"]), len(walks)) == (1, 2, 1) and r["errors"][0].startswith(r"_to_delete/caf\xe9 1.txt: Its name")
    # the one that's really called like that goes first, and the other one when it's asked for again
    assert ask("delete", listed)["deleted"] == 30 and len(walks) == 2 and len(os.listdir(_full("_to_delete"))) == 1
    assert ask("delete", listed) == {"deleted": 1, "bytes": 1, "errors": []} and os.listdir(_full("_to_delete")) == []


# ---------------------------------------------------------------- what may be asked for
def test_a_copy_on_its_way_into_the_trash_isnt_in_there_yet(cl, monkeypatch):
    """A folder from another drive is copied into the Trash, and that can take hours. The files of the half-made copy aren't
    listed. Asked for by their path they were put back or deleted for good all the same, out of a copy that then wasn't whole."""
    from onenas import organize
    rename, copy, said = organize._rename, organize._copy_data, []

    def _rename(src, dst):
        if src == _full("Drive/Box"):
            raise OSError(errno.EXDEV, os.strerror(errno.EXDEV))
        return rename(src, dst)

    def _copy_data(src, dst):
        copy(src, dst)
        at = os.path.relpath(dst, _full(""))
        assert at.startswith("_to_delete/Drive/.onenas-moving-")
        said.append((_listed(cl), cl.post("/api/trash/restore", json={"paths": [at]}).json(), cl.post("/api/trash/delete", json={"paths": [at]}).json()["deleted"], _here(at)))
    monkeypatch.setattr(organize, "_rename", _rename)
    monkeypatch.setattr(organize, "_copy_data", _copy_data)
    _file("Drive/Box/a.txt")
    _file("Drive/Box/b.txt")
    _trash(cl, folders=["Drive/Box"])
    assert said == [([], {"detail": "It's not in the Trash any more"}, 0, True)] * 2
    assert _listed(cl) == [("_to_delete/Drive/Box", "Drive/Box", True)] and sorted(os.listdir(_full("_to_delete/Drive/Box"))) == ["a.txt", "b.txt"]
    assert not _here("Drive/Box")


def test_a_folder_that_holds_single_things_isnt_put_back_as_one(cl):
    """The page lists what's in such a folder, not the folder, which is OneNAS's own. Asked for by its path it came out under the
    name it has in the Trash, with those things in it, and not each of them where it was."""
    back = lambda p: cl.post("/api/trash/restore", json={"paths": [p]})
    _file("T/Box/Sub/k.txt")
    _trash(cl, folders=["T/Box"])
    _trash(cl, _file("T/Box/a.txt"))                    # Box is one thing in there, so this goes beside it
    assert _listed(cl) == [("_to_delete/T/Box", "T/Box", True), ("_to_delete/T/Box (2)/a.txt", "T/Box/a.txt", False)]
    for folder in ("_to_delete/T/Box (2)", "_to_delete/T"):
        r = back(folder)
        assert (r.status_code, r.json()) == (409, {"detail": "That folder didn't go into the Trash as a whole. Put back what's in it one by one"})
    assert len(_listed(cl)) == 2 and os.listdir(_full("T")) == ["Box"] and os.listdir(_full("T/Box")) == []
    assert back("_to_delete/T/Box (2)/a.txt").json()["paths"] == ["T/Box/a.txt"]
    # a folder in one that did go in whole can come out of it, and so can one that somebody moved in by hand
    assert back("_to_delete/T/Box/Sub").json()["paths"] == ["T/Box/Sub"] and _here("T/Box/Sub/k.txt")
    _file("Hand/In/a.txt")
    _by_hand("Hand")
    assert back("_to_delete/Hand").json()["paths"] == ["Hand"] and _here("Hand/In/a.txt")


# ---------------------------------------------------------------- what a refused move leaves behind
def test_a_move_that_the_disk_refuses_leaves_no_empty_folders(cl, monkeypatch):
    """The folders on the way to where something goes are made before it goes. When the disk said no then, to a file in a folder
    that OneNAS may only read, they stayed: empty ones in the Trash, which only file sharing shows, among the originals, and
    where people file things."""
    from onenas import db, organize
    rename, shut, meanwhile = organize._rename, _full("Docs/Shut/"), []

    def _rename(src, dst):
        for do in meanwhile[:1]:
            meanwhile.clear()
            do()
        if src.startswith(shut):
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), src)
        return rename(src, dst)
    monkeypatch.setattr(organize, "_rename", _rename)
    i, b = _file("Docs/Shut/a.txt"), _file("Docs/Open/b.txt")
    no = {"trashed": 0, "errors": ["Docs/Shut/a.txt: Permission denied"]}
    refused = lambda: cl.post("/api/fs/trash", json={"item_ids": [i]}).json()
    folders = lambda top: sorted(os.path.relpath(d, _full("")) for d, _, _ in os.walk(_full(top)))
    os.rmdir(_full("_to_delete"))
    assert refused() == no and not _here("_to_delete")
    # the same on the way to a new folder, and among the originals
    with db.connect() as c:
        with pytest.raises(organize.MoveError, match="Permission denied"):
            organize.move(c, "Docs/Shut/a.txt", "Papers/2026/a.txt")
        with pytest.raises(organize.MoveError, match="Permission denied"), organize.set_aside(c, "Docs/Shut/a.txt", "_originals/Docs/Shut/a.txt", "Docs/Shut/a.pdf"):
            pass
    assert sorted(os.listdir(_full(""))) == ["Docs"] and _here("Docs/Shut/a.txt")
    # one that was there stays, also when it's empty, and so does one that something else has come into meanwhile
    os.makedirs(_full("_to_delete/Docs"))
    assert refused() == no and folders("_to_delete") == ["_to_delete", "_to_delete/Docs"]
    os.rmdir(_full("_to_delete/Docs"))
    meanwhile.append(lambda: _trash(cl, b))
    assert refused() == no and folders("_to_delete") == ["_to_delete", "_to_delete/Docs", "_to_delete/Docs/Open"] and _here("_to_delete/Docs/Open/b.txt")
