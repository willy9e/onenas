"""0.19: Tasks: what's running, what's waiting and why, and the CPU and memory it uses."""
import json
import time

import pytest

from conftest import add_addons, client, reset_db

OTHER = "Another-Strong-Pass-88"


@pytest.fixture()
def cl():
    from onenas import tasks
    reset_db()
    tasks._now.clear(); tasks._did.clear(); tasks._counts.clear(); tasks._last_detail.clear()
    return client(addons=())


def _add(name, **cols):
    from onenas import db
    cols = {"path": f"R19/{name}", "name": name, "ext": "." + name.rsplit(".", 1)[1], "size": 10, **cols}
    with db.connect() as c:
        c.execute(f"INSERT INTO items ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})", list(cols.values()))


def _report(process, **over):
    from onenas import db, tasks
    with db.connect() as c:
        db.set_state(c, f"tasks:{process}", json.dumps({**tasks.snapshot(), "cpu": 50.0, "mem": 300_000_000, **over}))
        tasks.flush(c)


def test_a_job_shows_while_it_runs_and_is_counted(cl):
    from onenas import tasks
    seen = {}

    def job():
        tasks.note("R19/a.pdf")
        _report("worker")
        seen.update(cl.get("/api/tasks/now").json())
        return 3
    _add("a.pdf", status="new"); _add("b.pdf", status="new")
    assert tasks.run("read", job) == 3
    j = seen["jobs"][0]
    assert j["key"] == "read" and j["detail"] == "R19/a.pdf" and j["active"] and j["left"] == 2
    assert seen["mem"] >= 300_000_000 and seen["cpu"] is not None
    _report("worker")
    t = {x["key"]: x for x in cl.get("/api/tasks").json()["tasks"]}
    assert t["read"]["state"] == "running" and t["read"]["hour"] == 3 and t["read"]["last"]     # just finished a batch
    tasks._did["read"] = time.time() - 60
    _report("worker")
    assert {x["key"]: x for x in cl.get("/api/tasks").json()["tasks"]}["read"]["state"] == "waiting"
    # a process that stopped reporting isn't "running" anything
    _report("worker", at=time.time() - 600, jobs=[{"key": "read", "detail": "x", "active": True}])
    assert cl.get("/api/tasks/now").json()["jobs"] == [] and not cl.get("/api/tasks").json()["worker_ok"]


def test_waiting_says_why_and_how_long(cl, monkeypatch):
    from onenas import db, tasks
    for i in range(40):
        _add(f"x{i}.pdf", status="extracted")
    _add("bad.pdf", status="error")
    tasks.done("ai", 20); _report("worker"); tasks._did.clear(); _report("worker")
    d = cl.get("/api/tasks").json(); ai = next(x for x in d["tasks"] if x["key"] == "ai")
    assert ai["left"] == 40 and ai["why"] == "Next in line" and ai["eta"] == 7200 and d["errors"] == 1      # 20 an hour
    with db.connect() as c:
        db.set_state(c, "ollama_ok", "0")
    assert cl.get("/api/tasks").json()["ai_ok"]                 # no AI add-on: nothing waits for one
    add_addons(("ai",))
    d = cl.get("/api/tasks").json(); ai = next(x for x in d["tasks"] if x["key"] == "ai")
    assert not d["ai_ok"] and "isn't answering" in ai["why"] and ai["eta"] is None


def test_counts_match_what_the_jobs_pick(cl, monkeypatch):
    """Each job, run until it says there's nothing left, leaves its count at zero."""
    from onenas import background, db, faces, photo_text, similar, tasks
    monkeypatch.setattr(faces, "available", lambda: True)
    monkeypatch.setattr(background, "_make", lambda rows: 0)
    monkeypatch.setattr(background.os, "access", lambda *a: True)
    for i in range(5):
        _add(f"p{i}.jpg", status="done")
    _add("song.mp3", status="done")
    with db.connect() as c:
        left = tasks._waiting(c)
        assert [left[k] for k in ("faces", "similar", "photo_text", "thumbs")] == [5, 5, 5, 6]
        for key, fn in (("faces", faces.next_batch), ("similar", similar.compute_batch), ("photo_text", photo_text.next_batch), ("thumbs", background.thumbs_ahead)):
            for _ in range(20):
                if not fn(c):
                    break
            assert tasks._waiting(c)[key] == 0, key


def test_owner_only_and_watching_doesnt_pause_work(cl):
    from fastapi.testclient import TestClient
    from onenas import api, auth, background
    cl.post("/api/accounts", json={"name": "Kid", "password": OTHER, "role": "viewer"})
    auth.reset_limits(); kid = TestClient(api.app); kid.post("/api/login", json={"name": "Kid", "password": OTHER})
    assert kid.get("/api/tasks").status_code == 403 and kid.get("/api/tasks/now").status_code == 403
    background._last_seen = 0.0
    cl.get("/api/tasks"); cl.get("/api/tasks/now")
    assert background._last_seen == 0.0                # the page asks every few seconds; heavy work must not wait for it


def test_container_numbers(monkeypatch):
    from onenas import tasks
    files = {"/sys/fs/cgroup/cpu.stat": "usage_usec 2500000\nuser_usec 1\n", "/sys/fs/cgroup/memory.current": "1000",
             "/sys/fs/cgroup/memory.stat": "anon 5\ninactive_file 400\n"}

    def read(p):
        if p not in files:
            raise OSError(p)
        return files[p]
    monkeypatch.setattr(tasks, "_read", read)
    assert tasks._cpu_seconds() == 2.5 and tasks._mem_bytes() == 600 and tasks._mem_total() is None
    assert tasks._bytes("512.5MiB") == 537395200 and tasks._bytes("1.5GiB") == 1610612736 and tasks._bytes(None) is None
