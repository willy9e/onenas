"""0.23.1: failed files tried again, a file that stops the worker given up on, the document reader's rest,
quiet loops, models unloaded, and the Household add-on under its own id."""
import json
import os
import time

import pytest

from conftest import ROOT, add_addons, client, reset_db


@pytest.fixture()
def cl():
    reset_db()
    return client(addons=())


def _add(c, name, **cols):
    cols = {"path": f"U/{name}", "name": name, "ext": "." + name.rsplit(".", 1)[1], "size": 10, **cols}
    return c.execute(f"INSERT INTO items ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id", list(cols.values())).fetchone()["id"]


def test_failed_files_get_three_more_tries(cl):
    from onenas import db, extract
    with db.connect() as c:
        a = _add(c, "a.pdf", status="error", error="extract: timed out")
        b = _add(c, "b.pdf", status="error", error="ai: bad answer")
        g = _add(c, "g.pdf", status="error", error=extract.GAVE_UP)
        assert extract.retry_failed(c) == 0                                  # not within the hour
        c.execute("UPDATE items SET updated_at = now() - interval '2 hours'")
        assert extract.retry_failed(c) == 2
        got = {r["id"]: (r["status"], r["tries"], r["error"]) for r in c.execute("SELECT id, status, tries, error FROM items")}
        assert got[a] == ("new", 1, None) and got[b] == ("extracted", 1, None) and got[g][0] == "error"
        c.execute("UPDATE items SET status = 'error', error = 'extract: again', updated_at = now() - interval '2 hours' WHERE id = %s", (a,))
        assert extract.retry_failed(c) == 0                                  # the second wait is six hours
        c.execute("UPDATE items SET updated_at = now() - interval '7 hours', tries = 3 WHERE id = %s", (a,))
        assert extract.retry_failed(c) == 0                                  # three were enough


def test_a_file_that_stops_the_worker_twice_is_given_up_on(cl, monkeypatch):
    from onenas import db, extract
    with db.connect() as c:
        ids = [_add(c, f"{n}.pdf", status="new") for n in "abc"]
        db.set_state(c, "reading_now", json.dumps(ids))                      # it stopped while reading these three
        extract.after_a_stop(c)
        assert extract._suspects == ids and db.get_state(c, "reading_now") == "[]"
        seen = []
        monkeypatch.setattr(extract, "_batch", lambda conn, rows, w: seen.append([r["id"] for r in rows]) or
                            conn.execute("UPDATE items SET status = 'extracted' WHERE id = ANY(%s)", ([r["id"] for r in rows],)).rowcount)
        assert extract.process_batch(c) == 1 and seen == [[ids[0]]]          # one at a time now
        db.set_state(c, "reading_now", json.dumps([ids[1]]))                 # …and it stopped again on the second
        extract.after_a_stop(c)
        r = c.execute("SELECT status, error FROM items WHERE id = %s", (ids[1],)).fetchone()
        assert r["status"] == "error" and r["error"].startswith("gave up:") and extract._suspects == [ids[0], ids[2]]
        extract.process_batch(c); extract.process_batch(c); extract.process_batch(c)
        assert extract._suspects == [] and db.get_state(c, "reading_suspects") == "[]"
        assert c.execute("SELECT status FROM items WHERE id = %s", (ids[2],)).fetchone()["status"] == "extracted"
        assert extract.retry_failed(c) == 0
    extract._suspects.clear()


def test_the_document_reader_rests_and_wakes(cl, tmp_path, monkeypatch):
    from onenas import config, db, reader
    monkeypatch.setenv("STATE_DIR", str(tmp_path))
    monkeypatch.setattr(config, "READER_RESTS", True)
    ask = tmp_path / "reader-request"
    with db.connect() as c:
        monkeypatch.setattr(reader, "_began", time.time())
        assert reader.mind(c, True) is None                                   # just started
        monkeypatch.setattr(reader, "_began", time.time() - 3600)
        db.set_state(c, "reader_used", str(int(time.time()) - 60))
        assert reader.mind(c, True) is None                                   # used a minute ago
        db.set_state(c, "reader_used", str(int(time.time()) - 1300))
        assert reader.mind(c, False) is None and not ask.exists()             # no updater: never stopped
        assert reader.mind(c, True) == "stop" and ask.read_text() == "stop" and reader.resting(c)
        ask.unlink()
        assert reader.mind(c, True) is None                                   # resting, nothing wanted
        reader._said.clear(); reader.want()
        db.set_state(c, "reader_wanted", str(int(time.time()) + 2))
        assert reader.mind(c, True) == "start" and ask.read_text() == "start" and not reader.resting(c)
        assert reader.mind(c, True) is None                                   # and not stopped again straight away
        db.set_state(c, "reader_resting", "1"); db.set_state(c, "reader_rested", str(int(time.time()) + 50))
        monkeypatch.setattr(config, "READER_RESTS", False)
        assert reader.mind(c, True) == "start"                                # turned off while it rested
    assert "tika" in open(os.path.join(ROOT, "updater", "updater.sh")).read().split("reader_apply() {")[1].split("}")[0]


def test_system_check_waits_for_a_reader_that_is_starting(cl, tmp_path, monkeypatch):
    import requests

    from onenas import db, extract, selfcheck
    monkeypatch.setenv("STATE_DIR", str(tmp_path))
    ask, slept, up = tmp_path / "reader-request", [], [False]

    def away(*a, **k):
        raise requests.ConnectionError("away")
    monkeypatch.setattr(selfcheck.requests, "put", away)
    monkeypatch.setattr(selfcheck.time, "sleep", slept.append)
    monkeypatch.setattr(extract, "tika_up", lambda: up[0])

    def state(resting, woken, rested):
        slept.clear(); ask.unlink(missing_ok=True)
        with db.connect() as c:
            for k, v in (("reader_resting", resting), ("reader_woken", str(int(time.time()) - woken)), ("reader_rested", str(int(time.time()) - rested))):
                db.set_state(c, k, v)

    state("1", 9999, -1)                                                       # stopped this very second: started again all the same
    r = selfcheck.reading()
    assert ask.read_text() == "start" and r["state"] == "warn" and "still starting" in r["said"] and len(slept) == 24
    slept.clear(); ask.unlink()                                                # Again, while it starts: not "Doesn't work", and not asked for twice
    r = selfcheck.reading()
    assert r["state"] == "warn" and len(slept) == 24 and not ask.exists()
    up[0] = True
    assert selfcheck.reading()["state"] == "ok"
    up[0] = False
    state("0", 9999, 9999)                                                     # it should be there, and isn't
    r = selfcheck.reading()
    assert r["state"] == "fail" and "isn't answering" in r["said"] and len(slept) == 6
    with db.connect() as c:
        c.execute("DELETE FROM state WHERE key LIKE 'reader_%'")


def test_loops_go_quiet_and_wake(cl, monkeypatch):
    from onenas import db, tasks
    slept = []
    monkeypatch.setattr(tasks.time, "sleep", lambda s: slept.append(s))
    with db.connect() as c:
        tasks.idle_wait(c, 20, 1)
        assert slept == [20]
        slept.clear()
        tasks.idle_wait(c, 20, 9, most=0.0005) if False else None
        n = {"i": 0}

        def nap(s):
            slept.append(s); n["i"] += 1
            if n["i"] == 3:
                db.set_state(c, "scan_requested", "1")
        monkeypatch.setattr(tasks.time, "sleep", nap)
        tasks.idle_wait(c, 20, 9)
        assert slept == [10, 10, 10]                                          # a scan was asked for: back to work
        db.set_state(c, "scan_requested", "0")
    tasks._woke = 0.0
    r = cl.put("/api/settings", json={"about": "x"})
    with db.connect() as c:
        assert r.status_code == 200 and abs(int(db.get_state(c, "wake")) - time.time()) < 5
        db.set_state(c, "wake", "1"); tasks._woke = 0.0
        cl.get("/api/stats"); cl.put("/api/prefs", json={"values": {}})
        assert db.get_state(c, "wake") == "1"                                 # looking around wakes nothing


def test_models_give_memory_back(monkeypatch):
    from onenas import faces, pictures
    pictures._sessions["text"] = object(); pictures._used = time.time()
    faces._models = (1, 2); faces._used = time.time()
    pictures.rest(); faces.rest()
    assert pictures._sessions and faces._models
    pictures._used = faces._used = time.time() - 700
    pictures.rest(); faces.rest()
    assert not pictures._sessions and faces._models is None


def test_rules_take_over_when_the_ai_add_on_cant_be_fetched(cl, monkeypatch):
    from onenas import addons, config, db, reading
    monkeypatch.setattr(addons, "load_installed", lambda conn: None)
    with db.connect() as c:
        c.execute("DELETE FROM state WHERE key = 'ai_adopted'")
        _add(c, "bill.txt", status="extracted", text_content="PIEDMONT POWER & LIGHT\nStatement date March 4, 2026\nTotal amount due $141.60\nPayment due by March 27, 2026")
        assert config.OLLAMA_URL
        monkeypatch.setattr(reading, "_waited", 0.0)
        with pytest.raises(reading.AIDown):
            reading.process_batch(c, [])
        monkeypatch.setattr(reading, "_waited", time.time() - 2000)           # half an hour on
        assert reading.process_batch(c, []) == 1
        assert c.execute("SELECT read_by FROM items WHERE name = 'bill.txt'").fetchone()["read_by"] == "rules"


def test_household_moves_to_its_own_id(cl, tmp_path, monkeypatch):
    from onenas import addons, db
    with db.connect() as c:
        d = addons.addons_dir() / "inventory"
        d.mkdir(parents=True, exist_ok=True); (d / "old.txt").write_text("x")
        addons._save_installed(c, {"inventory": {"version": "0.23.0", "at": "2026-12-01"}, "taxes": {"version": "0.23.0", "at": "x"}})
        assert addons.load("inventory", c) is None
        addons.rename_old(c)
        have = addons.installed(c, max_age=0)
        assert set(have) == {"household", "taxes"} and have["household"]["at"] == "2026-12-01" and not d.exists()
        addons.rename_old(c)                                                  # nothing more to do
        addons._save_installed(c, {})
    add_addons(("household",))
    assert cl.get("/api/inventory").status_code == 200 and cl.get("/api/upkeep").status_code == 200
    assert next(a for a in cl.get("/api/addons").json()["addons"] if a["id"] == "household")["name"] == "Household"
    assert not os.path.exists(os.path.join(ROOT, "addons", "inventory"))


def test_restarts_and_pangolin_hint(cl, tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from onenas import selfcheck
    monkeypatch.setenv("STATE_DIR", str(tmp_path))
    assert selfcheck.restarts()["state"] == "ok"
    now = datetime.now(timezone.utc)
    (tmp_path / "restarts.log").write_text("".join(f"{(now - timedelta(days=d)):%Y-%m-%dT%H:%M:%SZ} worker\n" for d in (20, 3, 2, 1)))
    r = selfcheck.restarts()
    assert r["state"] == "warn" and "3 times" in r["said"] and "worker" in r["said"]
    add_addons(("remote",))
    from addon_remote import remote
    f = remote.folder("pangolin"); f.mkdir(parents=True, exist_ok=True)
    (f / "site.json").write_text("{}")
    assert remote._pangolin({}) == {"step": "starting"}
    os.utime(f / "site.json", (time.time() - 400, time.time() - 400))
    r = remote._pangolin({})
    assert r["step"] == "starting" and "6 minutes" in r["said"] and "secret" in r["said"]
    (f / "healthy").write_text("")
    assert remote._pangolin({"url": "https://nas.example.com"})["step"] == "on"


def test_compose_has_log_caps_health_checks_and_limits():
    import yaml
    d = yaml.safe_load(open(os.path.join(ROOT, "docker-compose.yml")))
    for name, s in d["services"].items():
        assert s["logging"]["options"] == {"max-size": "10m", "max-file": "3"}, name
    for name in ("db", "tika", "web", "worker", "intake"):
        assert d["services"][name]["healthcheck"]["test"], name
    assert all("mem_limit" in d["services"][n] for n in ("web", "worker", "intake"))
    import glob
    for f in glob.glob(os.path.join(ROOT, "addons", "*", "compose*.json")):
        for s in json.load(open(f))["services"].values():
            assert s["logging"]["options"]["max-size"] == "10m", f


def test_alive(tmp_path):
    import subprocess
    import sys
    env = {**os.environ, "ALIVE_FILE": str(tmp_path / "a"), "PYTHONPATH": os.path.join(ROOT, "app")}
    run = lambda: subprocess.run([sys.executable, "-m", "onenas.alive"], env=env, capture_output=True).returncode
    assert run() == 1
    (tmp_path / "a").write_text("")
    assert run() == 0
    os.utime(tmp_path / "a", (time.time() - 3000, time.time() - 3000))
    assert run() == 1


def test_the_map_is_ready_written(cl, monkeypatch):
    from fastapi.testclient import TestClient
    from onenas import api, config, db
    monkeypatch.setattr(config, "IMMICH_URL", "")
    with db.connect() as c:
        for n, d in (("a.jpg", "Trips"), ("b.jpg", "Private"), ("ride.gpx", "Trips")):
            c.execute("INSERT INTO items (path, name, ext, size, status, meta) VALUES (%s, %s, %s, 1, 'done', %s::jsonb)",
                      (f"{d}/{n}", n, "." + n.split(".")[1], json.dumps({"geo:lat": "35.2", "geo:long": "-80.8", "track": [[35.2, -80.8], [35.3, -80.7]], "exif:Model": "X"})))
        c.execute("INSERT INTO items (path, name, ext, size, status, meta) VALUES ('Trips/none.jpg', 'none.jpg', '.jpg', 1, 'done', '{}')")
        assert c.execute("SELECT 1 FROM pg_indexes WHERE indexname = 'items_geo_idx'").fetchone()
    d = cl.get("/api/map/points").json()
    f = {x["name"]: x for x in d["files"]}
    assert set(f) == {"a.jpg", "b.jpg", "ride.gpx"} and f["a.jpg"] == {"id": f["a.jpg"]["id"], "lat": 35.2, "lon": -80.8, "name": "a.jpg", "kind": "image", "folder": "Trips"}
    assert f["ride.gpx"]["track"] == [[35.2, -80.8], [35.3, -80.7]] and "track" not in f["b.jpg"] and d["immich"] == [] and d["immich_error"] is None
    os.makedirs(os.path.join(config.DATA_ROOT, "Trips"), exist_ok=True)
    assert cl.post("/api/accounts", json={"name": "Guest", "password": "Another-Strong-Pass-88", "folders": "Trips"}).status_code == 200
    g = TestClient(api.app)
    assert g.post("/api/login", json={"name": "Guest", "password": "Another-Strong-Pass-88"}).status_code == 200
    assert g.get("/api/map/points").status_code == 403                    # an account with its own folders has no Map


def test_an_update_isnt_offered_before_its_published_and_add_ons_catch_up(cl, monkeypatch):
    """0.23.1 was offered for the few minutes before its add-ons were published; a NAS updated then lost its AI."""
    import shutil
    from conftest import GH_ADDONS
    from onenas import addons, db
    try:
        GH_ADDONS["published"] = False
        u = cl.post("/api/updates/check").json()
        assert u["check"]["ok"] and "being published" in u["check"]["message"] and not u["available"]
        GH_ADDONS["published"] = True
        u = cl.post("/api/updates/check").json()
        assert u["available"] and u["latest"] == "v9.9.9"
    finally:
        GH_ADDONS.pop("published", None)
    add_addons(("taxes",))
    with db.connect() as c:
        man = addons.addons_dir() / "taxes" / "addon.json"
        was = man.read_text()
        man.write_text(was.replace(f'"version": "{addons.__version__}"', '"version": "0.0.1"'))      # an older version's files
        assert addons.behind(c) == ["taxes"]
        src = os.environ["ONENAS_ADDONS_SRC"]
        monkeypatch.setenv("ONENAS_ADDONS_SRC", "/nowhere")                    # can't be fetched yet
        addons._tried = 0.0
        addons.catch_up()
        assert addons.behind(c) == ["taxes"] and "taxes" in addons.FAILED
        addons.catch_up()                                                      # not again within five minutes
        monkeypatch.setenv("ONENAS_ADDONS_SRC", src)
        addons._tried = time.time() - 400
        addons.catch_up()
        assert addons.behind(c) == [] and "taxes" not in addons.FAILED


def test_the_nas_own_folders_inside_a_volume_are_left_out(cl, tmp_path, monkeypatch):
    """A UGREEN's /volume1 holds @docker: a million files of containers' systems, which were indexed and read."""
    from onenas import changes, config, db, scanner, storage
    root = config.DATA_ROOT
    made = []

    def put(rel):
        full = os.path.join(root, rel); os.makedirs(os.path.dirname(full), exist_ok=True); open(full, "w").write("x"); made.append(full)
    for rel in ("Volume1/Shared/a.txt", "Volume1/@docker/overlay2/9f/merged/sys/module/x/uevent", "Volume1/@appstore/app/readme.txt", "Volume1/@home/me/note.txt",
                "Volume1/Shared/@eaDir/thumb.jpg", "Volume1/Shared/@mine/keep.txt", "Volume1/Shared/#recycle/old.txt", "Volume1/lost+found/f", "@tmp/t.txt", "Docs/b.txt",
                "Volume1/Shared/pseudo/kmsg"):
        put(rel)
    monkeypatch.setattr(storage, "configured", lambda conn: [{"path": "/volume1", "name": "Volume1"}])
    monkeypatch.setattr(storage, "offline", lambda conn: [])
    monkeypatch.setattr(scanner, "pseudo_mounts", lambda: frozenset({os.path.join(root, "Volume1/Shared/pseudo")}))
    try:
        with db.connect() as c:
            # what 0.23.1 had indexed there, with the events it recorded for them
            for p in ("Volume1/@docker/overlay2/9f/merged/sys/module/x/uevent", "Volume1/@appstore/app/readme.txt", "Volume1/Shared/@eaDir/thumb.jpg", "@tmp/t.txt", "Volume1/@home/me/old.txt"):
                c.execute("INSERT INTO items (path, name, size, status) VALUES (%s, %s, 1, 'new')", (p, p.rsplit("/", 1)[1]))
                c.execute("INSERT INTO file_events (kind, path, size) VALUES ('added', %s, 1)", (p,))
            db.set_state(c, "changes_since", "2026-01-01T00:00:00+00:00")
            scanner.scan(c)
            got = sorted(r["path"] for r in c.execute("SELECT path FROM items WHERE path LIKE 'Volume1/%%' OR path LIKE 'Docs/%%' OR path LIKE '@%%'"))
            assert got == ["Docs/b.txt", "Volume1/@home/me/note.txt", "Volume1/Shared/@mine/keep.txt", "Volume1/Shared/a.txt"], got
            ev = {(r["kind"], r["path"]) for r in c.execute("SELECT kind, path FROM file_events")}
            assert not any("@docker" in p or "@appstore" in p or "@tmp" in p for _, p in ev)        # neither added nor deleted: no alarm
            assert ("deleted", "Volume1/@home/me/old.txt") in ev                                  # a real file that went is still news
            assert changes.held(c) is None
            assert scanner.forget_system(c) == 0                                                  # once
        os.makedirs(os.path.join(root, "Volume1/@kvm/vm1"), exist_ok=True); os.makedirs(os.path.join(root, "Volume1/.fscrypt"), exist_ok=True)
        names = {f["name"] for f in cl.get("/api/browse?path=Volume1&hidden=1").json()["folders"]}
        assert names == {"Shared", "@home"}, names                       # Browse shows what scans read: not @kvm, @docker, @appstore, lost+found
        assert "@mine" in {f["name"] for f in cl.get("/api/browse?path=Volume1/Shared").json()["folders"]}
        assert not any("@" in p.split("/")[-1] and "home" not in p for p in scanner.list_folders(volumes={"Volume1"}))
    finally:
        import shutil
        for d in ("Volume1", "@tmp", "Docs"):
            shutil.rmtree(os.path.join(root, d), ignore_errors=True)


def test_restart_from_settings(cl, tmp_path, monkeypatch):
    from onenas import updates
    monkeypatch.setattr(updates, "STATE_DIR", str(tmp_path))
    assert cl.post("/api/updates/restart").status_code == 409 and not (tmp_path / "restart-request").exists()      # no updater: says how to by hand
    (tmp_path / "updater-alive").write_text(str(int(time.time())))
    r = cl.post("/api/updates/restart")
    assert r.status_code == 200 and (tmp_path / "restart-request").read_text().isdigit()
    assert "Restarted OneNAS" in str(cl.get("/api/activity").json())
    sh = open(os.path.join(ROOT, "updater", "updater.sh")).read()
    assert "restart web worker intake" in sh.split("restart_apply() {")[1].split("}")[0] and '[ -f "$ST/restart-request" ] && restart_apply' in sh
