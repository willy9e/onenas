"""Fixes to the off-site copies and the settings file: what's said when the storage doesn't answer, when a
copy can't start, was cut short or found nothing to copy, and how putting a folder back went. Nothing here
reaches a network, and only one test runs rclone (with a folder for its storage): a stand-in answers in its place."""
import json
import os
import shutil
import subprocess
import threading
import time
from types import SimpleNamespace

import psycopg
import pytest

from conftest import TEST_PASSWORD, client, reset_db

NAS = "/tmp/nas2"
DUMP = "onenas-2026-12-20_0300.dump"


@pytest.fixture()
def cl(monkeypatch, tmp_path):
    """The owner, signed in, on a NAS with a place to send copies to (made up), one backup (DUMP) and a folder
    chosen to be copied there too (V4/Docs, with one file)."""
    from onenas import config, offsite
    reset_db()
    for k in ("OFFSITE_KIND", "OFFSITE_BUCKET", "OFFSITE_KEY_ID", "OFFSITE_SECRET", "OFFSITE_PASSPHRASE", "FILES_OFFSITE"):
        monkeypatch.setattr(config, k, getattr(config, k))       # put back after the test
    backups = tmp_path / "backups"
    backups.mkdir()
    (backups / DUMP).write_bytes(b"PGDMP all of it")
    monkeypatch.setattr(offsite, "BACKUP_DIR", str(backups))
    mine = [f"{NAS}/{d}" for d in ("V4", "V4Disk", "_restored")]
    for d in mine:
        shutil.rmtree(d, ignore_errors=True)
    os.makedirs(f"{NAS}/V4/Docs")
    with open(f"{NAS}/V4/Docs/a.txt", "w") as f:
        f.write("a")
    c = client(addons=())
    assert c.put("/api/settings", json={"offsite_kind": "s3", "offsite_bucket": "b", "offsite_key_id": "a made-up key", "offsite_secret": "a made-up secret",
                                        "offsite_passphrase": "a long passphrase", "files_offsite": "V4/Docs"}).status_code == 200
    yield c
    for d in mine:
        shutil.rmtree(d, ignore_errors=True)


# ---------------------------------------------------------------- a storage that doesn't answer
def test_a_storage_that_doesnt_answer_is_said_to_be_silent(cl, monkeypatch):
    from onenas import db, offsite, offsite_files

    def silent(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=kw["timeout"])
    monkeypatch.setattr(offsite, "_env", dict)          # rclone writes the passwords its own way for it: nothing to do with the storage
    # Popen too: your folders are copied by an rclone that a hold can end, which run doesn't start
    monkeypatch.setattr(offsite, "subprocess", SimpleNamespace(run=silent, Popen=lambda cmd, **kw: silent(cmd, timeout=0), PIPE=subprocess.PIPE, TimeoutExpired=subprocess.TimeoutExpired))
    r = cl.post("/api/offsite/test")
    assert r.status_code == 400 and r.json()["detail"] == "The storage didn't answer in 2 minutes, so OneNAS stopped waiting"
    r = cl.get("/api/offsite/files/versions")            # not "no earlier nights are kept": nobody knows
    assert r.status_code == 400 and "didn't answer in 10 minutes" in r.json()["detail"]
    row = cl.post("/api/selfcheck/offsite").json()
    assert row["state"] == "fail" and row["said"].startswith("Couldn't use it: The storage didn't answer in 2 minutes")
    # the same on the page after a copy that went on too long, in place of Python's words and rclone's command
    with db.connect() as c:
        assert offsite.send(c) is False and offsite_files.run(c, force=True) is False
        said = [offsite.status(c)["message"], offsite_files.status(c)["message"]]
        # (your folders: silent already when it's looked whether something of them is there; and then during the copy itself)
        assert said == ["It took longer than 24 hours, so OneNAS stopped it", "The storage didn't answer in 10 minutes, so OneNAS stopped waiting"]
        monkeypatch.setattr(offsite_files, "_tell_apart", lambda conn, fs: None)
        assert offsite_files.run(c, force=True) is False and offsite_files.status(c)["message"] == said[0]


def test_a_nas_too_busy_to_begin_says_so(cl, monkeypatch):
    """Before the storage is asked, rclone writes the passwords its own way, with a time limit of its own: that one still came out
    as "Internal Server Error"."""
    from onenas import offsite

    def busy(cmd, **kw):
        assert cmd[:2] == ["rclone", "obscure"]
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=kw["timeout"])
    monkeypatch.setattr(offsite, "subprocess", SimpleNamespace(run=busy, TimeoutExpired=subprocess.TimeoutExpired))
    for r in (cl.post("/api/offsite/test"), cl.get("/api/offsite/files/versions")):
        assert r.status_code == 400 and r.json()["detail"] == "The NAS is too busy to begin with it. Try again in a few minutes"
    assert "The NAS is too busy" in cl.post("/api/selfcheck/offsite").json()["said"]


# ---------------------------------------------------------------- on hold
def test_a_copy_on_hold_has_the_shape_the_apps_are_told(cl):
    """conftest compares every reply with schemas.py: "held" was a word the declared shape didn't have."""
    from onenas import changes, db, offsite_files
    with db.connect() as c:
        changes.hold(c, "60 files changed or disappeared in the last hour")
        assert offsite_files.run(c, force=True) is None
    st = cl.get("/api/offsite/files").json()["status"]
    assert st["state"] == "held" and st["message"].startswith("On hold") and st["folders"] == ["V4/Docs"]


# ---------------------------------------------------------------- pressed when nothing can start
def _until(is_so, seconds=5):
    """Waits for what a thread of OneNAS's does. Gives back the last answer, so a test can assert it."""
    for _ in range(seconds * 50):
        if got := is_so():
            return got
        time.sleep(0.02)
    return is_so()


def _history(cl, *starts):
    return [a["detail"] for a in cl.get("/api/activity").json()["rows"] if a["detail"].startswith(starts)]


def test_send_now_and_copy_now_say_when_they_cant_start(cl, monkeypatch):
    from onenas import changes, db, offsite, offsite_files
    ran = []
    monkeypatch.setattr(offsite, "send", lambda c, force=False: ran.append(("backup", force)))
    monkeypatch.setattr(offsite_files, "run", lambda c, force=False: ran.append(("files", force)))
    send, copy = "/api/offsite/send", "/api/offsite/files/run"
    # after a restore, until you've said your files are here
    with db.connect() as c:
        changes.hold(c, "Waiting for you to say your files are here, after a restore.", by="move")
    r = cl.post(send)
    assert r.status_code == 409 and "Finish the move" in r.json()["detail"]
    r = cl.post(copy)
    assert r.status_code == 409 and r.json()["detail"].startswith("On hold")
    assert cl.get("/api/offsite/files").json()["status"]["message"] == r.json()["detail"]      # and the page says it too, as it did
    assert cl.get("/api/offsite").json()["status"] is None
    with db.connect() as c:
        changes.release(c)
    # one is on its way
    for url, lock in ((send, offsite._lock), (copy, offsite_files._lock)):
        with lock:
            r = cl.post(url)
        assert r.status_code == 409 and "already" in r.json()["detail"], url
    assert not ran and not _history(cl, "Started")            # nor does History say that something began
    assert cl.post(send).json() == cl.post(copy).json() == {"ok": True}
    assert _until(lambda: len(ran) == 2) and sorted(ran) == [("backup", True), ("files", True)]
    assert len(_history(cl, "Started")) == 2
    # files that changed all at once hold back the copy of the files, not OneNAS's own backups
    with db.connect() as c:
        changes.hold(c, "60 files changed or disappeared in the last hour")
    assert cl.post(copy).status_code == 409 and cl.post(send).json() == {"ok": True}
    assert _until(lambda: len(ran) == 3) and ran[-1] == ("backup", True)


# ---------------------------------------------------------------- cut short by a restart
def test_a_copy_cut_short_by_a_restart_isnt_shown_as_under_way(cl, monkeypatch):
    from onenas import changes, db, offsite, offsite_files
    monkeypatch.setattr(offsite, "threading", SimpleNamespace(Thread=lambda **kw: SimpleNamespace(start=lambda: None)))    # start() without its loop
    pages = lambda: [cl.get(u).json()["status"] for u in ("/api/offsite", "/api/offsite/files")]

    def restarted(backup="running", files="running"):
        """What the last run of OneNAS wrote down, and then OneNAS starts."""
        with db.connect() as c:
            offsite._status(c, state=backup, message=f"Sending {DUMP}", file=DUMP)
            offsite_files._status(c, state=files, message="Copying V4/Docs (1 of 1)", folders=["V4/Docs"])
        was = pages()
        offsite.start()
        return was, pages()

    _, (backup, files) = restarted()
    assert backup["state"] == files["state"] == "failed" and backup["file"] == DUMP and files["folders"] == ["V4/Docs"]
    cut = [f"Sending {DUMP} was cut short when OneNAS restarted.", "The copy was cut short when OneNAS restarted."]
    assert backup["message"] == cut[0] + " OneNAS tries again within minutes."
    assert files["message"] == cut[1] + " It goes on at night, or when you press Copy now."
    # one that had gone before and was sent again by hand isn't sent again by itself
    with db.connect() as c:
        db.set_state(c, "offsite_last", DUMP)
    assert restarted()[1][0]["message"] == cut[0]
    # nor does anything go by itself after a restore, whose database may say "running" from the old NAS
    with db.connect() as c:
        db.set_state(c, "offsite_last", None)
        changes.hold(c, "Waiting for you to say your files are here, after a restore.", by="move")
    assert [s["message"] for s in restarted()[1]] == cut
    # what isn't under way stays as it was, time included; and so does one that really is
    was, now = restarted("done", "held")
    assert now == was
    with offsite._lock, offsite_files._lock:
        was, now = restarted()
        assert now == was and now[0]["state"] == "running"


def test_a_copy_whose_database_went_away_isnt_shown_as_under_way(cl, monkeypatch):
    """Its last word is lost with the connection, and by day nothing starts anew: the loop's next look says it's over."""
    from onenas import db, offsite, offsite_files

    class Enough(Exception):
        pass
    loops, naps = [], []

    def sleep(seconds):                         # the loop's first nap ends at once, and its second ends the loop
        naps.append(seconds)
        if len(naps) > 1:
            raise Enough
    monkeypatch.setattr(offsite, "threading", SimpleNamespace(Thread=lambda target, **kw: SimpleNamespace(start=lambda: loops.append(target))))
    offsite.start()
    with db.connect() as mine, db.connect() as other:
        monkeypatch.setattr(offsite, "_rclone", lambda *a, **kw: other.execute("SELECT pg_terminate_backend(%s)", (mine.info.backend_pid,)))
        with pytest.raises(psycopg.OperationalError):
            offsite_files.run(mine, force=True)
    assert cl.get("/api/offsite/files").json()["status"]["state"] == "running" and not offsite_files._lock.locked()
    monkeypatch.setattr(offsite, "time", SimpleNamespace(sleep=sleep))
    monkeypatch.setattr(offsite, "send", lambda c: None)
    monkeypatch.setattr(offsite_files, "run", lambda c: None)
    with pytest.raises(Enough):
        loops[0]()
    assert cl.get("/api/offsite/files").json()["status"]["state"] == "failed"


# ---------------------------------------------------------------- putting a folder back
class Storage:
    """Stands in for rclone. Copying a folder back puts a file there, waits for end(), and then works or fails with
    what end() was given. Everything else is done at once."""
    def __init__(self):
        self.let_go, self.error, self.copies = threading.Event(), "", 0

    def __call__(self, args, timeout=0):
        if args[0] == "copy":
            os.makedirs(args[2], exist_ok=True)
            with open(os.path.join(args[2], "a.txt"), "w") as f:
                f.write("a")
            self.copies += 1                    # not before the file is there: a test may look for it as soon as this says so
            assert self.let_go.wait(20), "nobody ended it"
            if self.error:
                raise RuntimeError(self.error)
        return ""

    def end(self, error=""):
        """The copy ends, and so does the thread that was waiting for it. All of them, when there are several: it's taken
        back only then, or one that had just begun would miss it."""
        self.error = error
        self.let_go.set()
        assert _until(lambda: not any(t.name.endswith("(go)") for t in threading.enumerate()))
        self.let_go.clear()


@pytest.fixture()
def storage(cl, monkeypatch):
    from onenas import offsite, offsite_files
    s = Storage()
    monkeypatch.setattr(offsite, "_rclone", s)
    monkeypatch.setattr(offsite_files, "restore_check", lambda fs: {"ok": True, "checked": 0, "bad": []})
    yield s
    s.end()                                     # one that a failed test left waiting


def _status(cl):
    return cl.get("/api/offsite/files").json()["status"]


def _put_back(cl, night="current"):
    r = cl.post("/api/offsite/files/restore", json={"folder": "V4/Docs", "night": night})
    assert r.status_code == 200, r.text
    return r.json()["to"]


def _iphone(status, before, to):
    """How putting V4/Docs back into `to` went, or None while it hasn't ended, as the iPhone app tells it from the status:
    `before` is the one from right before it asked (ios/OneNAS/Screens/OffsiteFilesView.swift, PutBack.outcome). The app
    people have goes on doing it this way."""
    def known(st):
        r = (st or {}).get("restored")
        return r and {k: r.get(k) for k in ("folder", "night", "ok", "to", "error")}
    r = known(status)
    if not r or r["folder"] != "V4/Docs" or r["night"] != "current" or (r == known(before) and status["at"] == (before or {}).get("at")):
        return None
    return r if r["ok"] is not True or r["to"] == to else None


def _copy_now():
    from onenas import db, offsite_files
    with db.connect() as c:
        assert offsite_files.run(c, force=True) is True


def test_how_a_put_back_went_outlives_the_next_copy(cl, storage):
    _copy_now()
    before = _status(cl)
    time.sleep(1.1)                             # times are written to the second
    to = _put_back(cl)
    assert _iphone(_status(cl), before, to) is None
    storage.end()
    st = _status(cl)
    assert _iphone(st, before, to) == {"folder": "V4/Docs", "night": "current", "ok": True, "to": to, "error": None}
    _copy_now()                                 # the night's copy says how it went in words of its own
    later = _status(cl)
    assert later.get("restored") == st["restored"] and later["at"] > before["at"]
    # nor does putting a folder back touch the word of the copy, its time included
    assert {k: v for k, v in st.items() if k != "restored"} == before and st["restored"]["at"] > st["at"]
    assert _history(cl, "Put") == [f"Put back V4/Docs into {to}"]


def test_a_put_back_before_anything_was_copied(cl, storage):
    """A rebuilt NAS that fetches its files back: the page has no copy to speak of, and none is said to be under way."""
    to = _put_back(cl)
    storage.end()
    st = _status(cl)
    assert _iphone(st, None, to) and sorted(st) == ["at", "restored"] and st["at"] == st["restored"]["at"]


def test_a_second_try_is_told_from_the_first(cl, storage):
    """Both fail the same way, and a copy ends while the second one is under way."""
    tries = []
    for _ in range(2):
        before = _status(cl)
        time.sleep(1.1)
        to = _put_back(cl)
        _copy_now()
        assert _iphone(_status(cl), before, to) is None
        storage.end("Couldn't reach the storage")
        tries.append(_iphone(_status(cl), before, to))
        assert tries[-1] and tries[-1]["to"] == to and tries[-1]["ok"] is False
        # it looks like the whole folder, and isn't
        assert tries[-1]["error"] == f"Couldn't reach the storage. What had come by then is in {to}: put it back again to get all of it."
    assert tries[0]["to"] != tries[1]["to"] and len(_history(cl, "Putting back V4/Docs failed: Couldn't reach the storage")) == 2


def test_a_put_back_doesnt_bring_an_older_word_of_the_copy_back(cl, storage, monkeypatch):
    """It read the copy's word and wrote it back with its own beside it: a copy that ended in between was under way again, for good."""
    from onenas import db, offsite_files
    with db.connect() as c:
        offsite_files._status(c, state="running", message="Copying V4/Docs (1 of 1)", folders=["V4/Docs"])
    _put_back(cl)
    read, ended = offsite_files.status, []

    def and_then_it_ends(conn):
        was = read(conn)
        ended.append(offsite_files._status(conn, state="done", message="Copied 1 folder in 9 s", folders=["V4/Docs"]))
        return was
    with monkeypatch.context() as m:
        m.setattr(offsite_files, "status", and_then_it_ends)
        storage.end()
        if not ended:                           # it never looked at the copy's word, which is as good
            with db.connect() as c:
                and_then_it_ends(c)
    st = _status(cl)
    assert st["state"] == "done" and st["restored"]["ok"]


def test_a_put_back_cut_short_by_a_restart_is_said_to_be(cl, storage, monkeypatch):
    from onenas import offsite, offsite_files
    monkeypatch.setattr(offsite, "threading", SimpleNamespace(Thread=lambda **kw: SimpleNamespace(start=lambda: None)))
    to = _put_back(cl)
    assert _until(lambda: storage.copies == 1)
    offsite.start()                                     # one that's under way is left alone
    assert _status(cl) is None
    monkeypatch.setattr(offsite_files, "_at_it", set(), raising=False)      # OneNAS restarts: nobody is at it any more
    offsite.start()
    went = _iphone(_status(cl), None, to)
    assert went and went["ok"] is False
    assert went["error"] == f"it was cut short when OneNAS restarted. What had come by then is in {to}: put it back again to get all of it."
    assert _history(cl, "Putting back V4/Docs failed: it was cut short")
    _put_back(cl)                                       # and that starts anew
    assert _until(lambda: storage.copies == 2)


def test_a_put_back_under_way_is_on_the_page_and_keeps_no_connection(cl, storage):
    from onenas import db
    to = _put_back(cl)
    assert _until(lambda: storage.copies == 1)
    # it can go on for hours, and the pages need the connections to the database
    assert _until(lambda: (s := db._pool.get_stats())["pool_available"] == s["pool_size"])
    assert _put_back(cl) == to and storage.copies == 1 and len(_history(cl, "Started putting back")) == 1      # pressed twice
    o = cl.get("/api/offsite/files").json()
    assert [(p["folder"], p["night"], p["to"]) for p in o["putting_back"]] == [("V4/Docs", "current", to)] and o["status"] is None
    storage.end()
    o = cl.get("/api/offsite/files").json()
    assert o["putting_back"] == [] and o["status"]["restored"]["to"] == to


def test_what_an_older_onenas_wrote_of_a_put_back_is_still_shown(cl, storage):
    """It kept it inside the copy's status, with the status's time as its own, and said of one that failed only why."""
    from onenas import db
    old = {"folder": "V4/Docs", "night": "current", "ok": False, "error": "Couldn't reach the storage"}
    for copy in ({}, {"state": "done", "message": "Copied 1 folder in 9 s", "folders": ["V4/Docs"]}):
        with db.connect() as c:
            db.set_state(c, "files_offsite_status", json.dumps({**copy, "restored": old, "at": "2026-12-20T03:00:00+00:00"}))
        assert _status(cl) == {**copy, "restored": {**old, "at": "2026-12-20T03:00:00+00:00"}, "at": "2026-12-20T03:00:00+00:00"}
    before = _status(cl)
    to = _put_back(cl)                                  # the same one again: what the first came to is no word of this one
    assert "restored" not in _status(cl) and _iphone(_status(cl), before, to) is None
    storage.end()
    assert _iphone(_status(cl), before, to)["to"] == to


# ---------------------------------------------------------------- nothing there to copy
def test_none_of_the_folders_there_is_no_finished_copy(cl, storage, monkeypatch):
    """They were renamed, or a drive isn't there: "Copied 0 folders in 1 s" was a night that went well."""
    from onenas import db, offsite_files
    pruned = []
    monkeypatch.setattr(offsite_files, "prune", lambda: pruned.append(1) or 0)
    os.rename(f"{NAS}/V4/Docs", f"{NAS}/V4/Papers")
    with db.connect() as c:
        assert offsite_files.run(c, force=True) is False
        assert db.get_state(c, "files_offsite_day") is None and not pruned      # it's tried again this night, and the nights kept there stay
    st, why = _status(cl), "None of the folders to copy is on the NAS (V4/Docs). Were they renamed or moved, or is a drive missing?"
    assert (st["state"], st["message"]) == ("failed", why) and not _history(cl, "Copied")
    r = cl.post("/api/offsite/files/run")
    assert r.status_code == 409 and r.json()["detail"] == why and not _history(cl, "Started copying")


def test_an_added_drive_that_isnt_there_keeps_its_copy(cl, monkeypatch):
    """Its folder is, with nothing in it: copying that cleared the drive out of the copy there, as if everything on it had
    been deleted, and the page said "Copied 2 folders"."""
    from onenas import config, db, offsite, offsite_files
    disk, sent, goes_during, mounted, real = f"{NAS}/V4Disk", [], None, False, os.path.ismount
    monkeypatch.setattr(os.path, "ismount", lambda p: mounted if str(p) == disk else real(p))

    def plugged_in(yes):
        nonlocal mounted
        mounted = yes
        shutil.rmtree(disk, ignore_errors=True)
        os.makedirs(f"{disk}/Film" if yes else disk)

    def rclone(args, timeout=0):
        if args[0] in ("sync", "copy"):
            sent.append(os.path.relpath(args[1], config.DATA_ROOT))
            if sent[-1] == goes_during:
                plugged_in(False)
        return ""

    def night(*chosen):
        """What was sent, what came of it, and the page after it."""
        config.FILES_OFFSITE = list(chosen)
        sent.clear()
        with db.connect() as c:
            went = offsite_files.run(c, force=True)
        return list(sent), went, cl.get("/api/offsite/files").json()
    monkeypatch.setattr(offsite, "_rclone", rclone)
    monkeypatch.setattr(offsite_files, "restore_check", lambda fs: {"ok": True, "checked": 0, "bad": []})
    with db.connect() as c:
        db.set_state(c, "drives", json.dumps([{"path": "/volume2", "name": "V4Disk"}]))
    plugged_in(True)
    did, went, page = night("V4/Docs", "V4Disk")
    assert did == ["V4/Docs", "V4Disk"] and went and page["missing"] == [] and page["status"]["message"].startswith("Copied 2 folders in ")
    plugged_in(False)
    did, went, page = night("V4/Docs", "V4Disk")
    assert did == ["V4/Docs"] and went and page["missing"] == ["V4Disk"] and page["status"]["message"].startswith("Copied 1 of 2 folders in ")
    # the only one chosen: nothing was copied, and Copy now says so
    did, went, page = night("V4Disk")
    assert did == [] and went is False and page["status"]["state"] == "failed" and page["status"]["message"].startswith("None of the folders to copy is on the NAS (V4Disk)")
    assert cl.post("/api/offsite/files/run").status_code == 409
    # it goes while the folder before it is being copied, which can take hours
    plugged_in(True)
    goes_during = "V4/Docs"
    did, went, page = night("V4/Docs", "V4Disk")
    assert did == ["V4/Docs"] and went and page["missing"] == ["V4Disk"] and page["status"]["message"].startswith("Copied 1 of 2 folders in ")
    # a folder of your own that's empty is copied like any other (and nothing is cleared out of its copy: test_last_look_offsite.py)
    os.makedirs(f"{NAS}/V4/Empty")
    assert night("V4/Empty")[:2] == (["V4/Empty"], True)


def test_a_copy_that_cant_look_for_its_folders_isnt_the_last_one(cl, monkeypatch):
    """It looks after taking the lock, and kept that for good when it went wrong there: no copy started again until a restart."""
    from onenas import db, offsite_files

    def cant():
        raise OSError("the database is starting up")
    with db.connect() as c, monkeypatch.context() as m:
        m.setattr(offsite_files, "folders", cant)
        assert offsite_files.run(c, force=True) is False
    st = _status(cl)
    assert (st["state"], st["message"]) == ("failed", "the database is starting up") and not offsite_files._lock.locked()


# ---------------------------------------------------------------- the nights kept there
def test_a_storage_that_cant_be_asked_isnt_one_with_no_nights(cl, monkeypatch):
    from onenas import offsite, offsite_files
    answer = SimpleNamespace(returncode=1, stdout="", stderr="")

    def says(code, why):
        answer.returncode, answer.stderr = code, f"2026/12/24 15:12:06 ERROR : : error listing: {why}\n2026/12/24 15:12:07 Failed to lsf: {why}\n"
        return cl.get("/api/offsite/files/versions")
    monkeypatch.setattr(offsite, "_env", dict)
    monkeypatch.setattr(offsite, "subprocess", SimpleNamespace(run=lambda cmd, **kw: answer, TimeoutExpired=subprocess.TimeoutExpired))
    r = says(1, "InvalidAccessKeyId: The key you gave isn't one of ours")
    assert r.status_code == 400 and r.json()["detail"].startswith("The key ID or secret isn't right")
    r = says(1, "the storage is having a day off")
    assert r.status_code == 400 and r.json()["detail"] == "Failed to lsf: the storage is having a day off"
    assert offsite_files.prune() == 0               # a night's copy that went well isn't a failed one for that: old nights go another time
    r = says(3, "directory not found")              # nothing has changed since the first copy
    assert r.status_code == 200 and r.json() == {"nights": []}


@pytest.mark.skipif(not shutil.which("rclone"), reason="rclone not installed")
def test_no_nights_yet_in_rclones_own_words(cl, monkeypatch, tmp_path):
    from onenas import db, offsite_files
    monkeypatch.setenv("OFFSITE_TEST_DIR", str(tmp_path / "remote"))
    (tmp_path / "remote").mkdir()
    for copied in (False, True):                    # nothing was ever copied; and then nothing has changed since
        r = cl.get("/api/offsite/files/versions")
        assert r.status_code == 200 and r.json() == {"nights": []}, (copied, r.text)
        to = _put_back(cl, "2026-12-20")
        went = _until(lambda: (r := (_status(cl) or {}).get("restored")) and r["to"] == to and r, 20)
        assert went and went["error"].startswith("nothing of it was changed or deleted that night"), went
        with db.connect() as c:
            assert offsite_files.run(c, force=True) is True
        time.sleep(1.1)                             # the next put-back has a place of its own


def test_a_folder_with_nothing_kept_of_it_isnt_put_back_nor_an_error(cl, monkeypatch):
    """The nights are those of all the folders together, so the one that's picked may have nothing of this one. Some storage says
    that such a folder isn't there; storage by buckets knows no folders, and says that all of it was copied."""
    from onenas import offsite

    def not_there(args, timeout=0):
        raise offsite.NotThere("Failed to copy: directory not found")
    for rclone in (not_there, lambda args, timeout=0: ""):
        monkeypatch.setattr(offsite, "_rclone", rclone)
        for night, why in (("2026-12-20", "nothing of it was changed or deleted that night, so there's nothing to put back"),
                           ("current", "there's nothing of it in the off-site copy")):
            to = _put_back(cl, night)
            went = _until(lambda: (r := (_status(cl) or {}).get("restored")) and r["to"] == to and r)
            assert went and (went["ok"], went.get("error")) == (False, why)
        time.sleep(1.1)                             # the next ones have places of their own


# ---------------------------------------------------------------- why it's on hold
def test_what_waits_says_which_hold_it_waits_for(cl):
    """Not every hold is for files that changed all at once: the owner can press it, and there's one after a restore."""
    from onenas import changes, db, offsite_files

    def said():
        """The page of the files that go off-site, and the Tasks page."""
        with db.connect() as c:
            assert offsite_files.run(c, force=True) is None
        row = next(t for t in cl.get("/api/tasks").json()["tasks"] if t["key"] == "offsite")
        assert row["state"] == "paused"
        return [_status(cl)["message"], row["why"]]
    assert cl.post("/api/changes/hold", json={"on": True}).status_code == 200
    assert said() == ["On hold: you put it on hold yourself. Say it's fine on What changed, and it carries on."] * 2
    with db.connect() as c:
        changes.release(c)
        changes.hold(c, "Waiting for you to say your files are here, after a restore.", by="move")
    assert said() == ["On hold until you've said your files are here, after the restore: press Finish the move on Home."] * 2
    with db.connect() as c:
        changes.release(c)
        changes.hold(c, "60 files changed or disappeared in the last hour")
    assert said() == ["On hold: a lot of files changed at once. Say it's fine on What changed, and it carries on."] * 2
    # that takes hundreds of them, and names like these only a few: "a lot changed" would sound like your own tidying up
    with db.connect() as c:
        changes.release(c)
        c.execute("INSERT INTO file_events (kind, path) SELECT 'changed', 'V4/' || g || '.docx.locked' FROM generate_series(1, 5) g")
        assert changes.watch(c)
    assert said() == ["On hold: files got names that ransomware uses. Say it's fine on What changed, and it carries on."] * 2


def test_a_hold_thats_lifted_isnt_on_the_page_any_more(cl):
    """What stands there was written down at the last try: it went on asking you to say it's fine until the next night, after you had."""
    from onenas import changes, db, offsite_files
    with db.connect() as c:
        changes.hold(c, "60 files changed or disappeared in the last hour")
        assert offsite_files.run(c, force=True) is None
    on_hold = _status(cl)
    assert on_hold["message"].startswith("On hold: a lot of files")
    assert cl.post("/api/changes/hold", json={"on": False}).status_code == 200
    assert _status(cl) == {**on_hold, "message": "On hold no longer: it goes on at night, or when you press Copy now."}
    assert cl.post("/api/changes/hold", json={"on": True}).status_code == 200       # another one, before it was tried again
    assert _status(cl)["message"].startswith("On hold: you put it on hold yourself")


# ---------------------------------------------------------------- once it has failed
def test_a_copy_can_start_while_the_alert_of_the_last_one_goes(cl, monkeypatch):
    """The page says that it failed, and only then does the alert go: with no internet that takes as long as it's waited for,
    and Send now was told that a backup is on its way."""
    from onenas import config, db, notify, offsite, offsite_files
    alerts = []

    def no_internet(args, timeout=0):
        raise RuntimeError("Couldn't reach the storage")
    monkeypatch.setattr(config, "NOTIFY_EVENTS", ["backup"])
    monkeypatch.setattr(notify, "enabled", lambda: True)
    monkeypatch.setattr(notify, "_once", lambda *a: True)
    monkeypatch.setattr(notify, "send", lambda title, text, *a, **kw: alerts.append((title, text, offsite._lock.locked(), offsite_files._lock.locked())))
    monkeypatch.setattr(offsite, "_rclone", no_internet)
    with db.connect() as c:
        assert offsite.send(c) is False and offsite_files.run(c, force=True) is False
        monkeypatch.setattr(offsite, "_rclone", lambda args, timeout=0: "")         # copied, and not the same when it's read back
        assert offsite_files.run(c, force=True) is False
    assert alerts == [("Off-site backup failed", "Couldn't reach the storage", False, False),
                      ("Off-site copy problem", "Off-site copy of your files failed: Couldn't reach the storage", False, False),
                      ("Off-site copy problem", "Off-site copy of your files didn't read back the same", False, False)]


# ---------------------------------------------------------------- the settings file
def test_a_passphrase_thats_too_long_is_said_to_be_too_long(cl):
    def says(phrase):
        r = cl.post("/api/config-backup/export", json={"passphrase": phrase, "password": TEST_PASSWORD})
        return r.status_code, r.json().get("detail")
    assert says("x" * 257) == (400, "Use a passphrase of at most 256 characters")
    assert says("x" * 7) == (400, "Use a passphrase of at least 8 characters")
    assert says("x" * 256) == (200, None)
