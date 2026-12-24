"""Search by meaning and photo search, the bookkeeping around them: watching how far they've got isn't
using OneNAS, what's to go is counted only while it's being done, and Tasks says of each job what the
worker really does with it."""
import os
import re
import time

import pytest

from conftest import ROOT, client, reset_db


@pytest.fixture()
def cl():
    from onenas import memo, tasks
    reset_db()
    tasks._now.clear(); tasks._did.clear(); tasks._counts.clear(); tasks._last_detail.clear()
    memo.forget()
    yield client(addons=())
    memo.forget()                    # what this counted isn't the next test's


def _add(path, **cols):
    """A file in the index, read already. Its id."""
    from onenas import db
    cols = {"path": path, "name": os.path.basename(path), "ext": os.path.splitext(path)[1], "size": 10, "status": "done", **cols}
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id", list(cols.values())).fetchone()["id"]


def _tasks(cl):
    """Tasks' rows by job, counted now (what's waiting is kept for a few seconds between two looks)."""
    from onenas import memo
    memo.forget()
    return {t["key"]: t for t in cl.get("/api/tasks").json()["tasks"]}


# ---------------------------------------------------------------- how far they've got
def test_watching_how_far_it_got_isnt_using_onenas(cl, monkeypatch):
    """Settings asks every second or two while a model downloads, and the iPhone app while there's something
    to go. Each time counted as somebody using OneNAS, and the work they were watching held off for that."""
    from onenas import background, db

    def held_off_by(path):
        monkeypatch.setattr(background, "_last_seen", 0.0)
        with db.connect() as c:
            db.set_state(c, "ui_seen", "0")
        assert cl.get(path).status_code == 200, path
        with db.connect() as c:
            return background.busy(c)                      # what the worker looks at before the heavy jobs
    assert [p for p in ("/api/meaning", "/api/pictures", "/api/pictures/chip") if held_off_by(p)] == []
    assert held_off_by("/api/pictures/search?q=dog") and held_off_by("/api/browse")        # somebody searching or looking around is using it


BILL = "Statement for March 2026. Total amount due $131.60."


def test_whats_to_go_is_counted_only_while_its_being_done(cl, monkeypatch):
    """Search by meaning was counted after it was turned off too, photo search without its model too. Neither job works then."""
    from onenas import config, meaning, pictures
    _add("Docs/bill.pdf", text_content=BILL)
    _add("Photos/dog.jpg")
    for part, switch, path in ((meaning, "MEANING_SEARCH", "/api/meaning"), (pictures, "PICTURE_SEARCH", "/api/pictures")):
        left = {}
        for on, here in ((True, True), (True, False), (False, True), (False, False)):
            monkeypatch.setattr(config, switch, on)
            monkeypatch.setattr(part, "ready", lambda here=here: here)
            d = cl.get(path).json()
            assert (d["on"], d["ready"]) == (on, here)
            left[on, here] = d["left"]
        assert left == {(True, True): 1, (True, False): None, (False, True): None, (False, False): None}, path


# ---------------------------------------------------------------- Tasks
def test_tasks_says_which_jobs_wait_while_onenas_is_in_use(cl, monkeypatch):
    """Sorting the library and learning what's in photos wait for a quiet moment as thumbnails do, but Tasks said "Next in line"."""
    from onenas import config, db, pictures, tasks
    monkeypatch.setattr(config, "PICTURE_SEARCH", True)
    monkeypatch.setattr(pictures, "ready", lambda: True)
    _add("Photos/dog.jpg")
    _add("Movies/Harbor Story (2021).mkv")
    for seen, why in ((time.time(), "Waits while someone is using OneNAS"), (0, "Next in line")):
        with db.connect() as c:
            db.set_state(c, "ui_seen", str(int(seen)))
        t = _tasks(cl)
        assert {k: (t[k]["state"], t[k]["why"]) for k in ("thumbs", "library", "pictures")} == dict.fromkeys(("thumbs", "library", "pictures"), ("waiting", why))
    # the jobs that come after the wait in the worker's two loops, and no others. "small" is many jobs, most of them before it
    w = open(os.path.join(ROOT, "app", "onenas", "worker.py")).read()
    held = set()
    for loop in ("connections_loop", "long_loop"):
        after = w.split(f"def {loop}():")[1].split("\ndef ")[0].split("background.wait_while_busy(conn)")[1]
        held |= set(re.findall(r'tasks\.run\w*\("(\w+)"', after))
    assert held > {"thumbs", "transcribe"} and set(tasks.HEAVY) == held - {"small"}
