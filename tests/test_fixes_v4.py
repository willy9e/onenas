"""Fixes to the off-site copies and the settings file: what's said when the storage doesn't answer, when a
copy can't start, was cut short or found nothing to copy, and how putting a folder back went. Nothing here
runs rclone or reaches a network: a stand-in answers in its place."""
import os
import shutil
import subprocess
import time
from types import SimpleNamespace

import psycopg
import pytest

from conftest import client, reset_db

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
    mine = [f"{NAS}/{d}" for d in ("V4", "_restored")]
    for d in mine:
        shutil.rmtree(d, ignore_errors=True)
    os.makedirs(f"{NAS}/V4/Docs")
    with open(f"{NAS}/V4/Docs/a.txt", "w") as f:
        f.write("a")
    c = client(addons=())
    assert c.put("/api/settings", json={"offsite_kind": "s3", "offsite_bucket": "b", "offsite_key_id": "K", "offsite_secret": "S",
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
    monkeypatch.setattr(offsite, "subprocess", SimpleNamespace(run=silent, TimeoutExpired=subprocess.TimeoutExpired))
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
    assert said == ["It took longer than 6 hours, so OneNAS stopped it", "It took longer than 24 hours, so OneNAS stopped it"]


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
