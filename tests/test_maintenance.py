"""0.21.1: add-ons under their new name, fewer disk writes when idle, and the request layer."""
import json
import os
import time

import pytest

from conftest import client, reset_db
from test_round20 import NAS, _put, cl  # noqa: F401  (cl is a fixture)


def test_addons_from_0_21_are_carried_over(tmp_path, monkeypatch):
    """Up to 0.21.0 the code called them extras: the list was in the state key "extras", the files in state/extras."""
    reset_db()
    client(addons=())
    from onenas import addons, config, db
    was = json.dumps({"taxes": {"version": "0.21.0", "at": "2026-12-22T00:00:00+00:00"}})
    with db.connect() as c:
        c.execute("DELETE FROM state WHERE key LIKE 'addons%' OR key LIKE 'extras%'")
        c.execute("INSERT INTO state (key, value) VALUES ('extras', %s), ('extras_adopted', '1')", (was,))
    db.init()                                            # what an updated OneNAS does when it starts
    old = tmp_path / "extras"
    old.mkdir()
    monkeypatch.setenv("STATE_DIR", str(tmp_path))
    with db.connect() as c:
        assert "taxes" in addons.installed(c, max_age=0) and db.get_state(c, "addons_adopted") == "1"
        addons.sync(c)
        assert os.path.exists(os.path.join(config.env("ADDONS_DIR"), "taxes", "addon.json")) and old.is_dir()       # going back still works
        os.utime(old, (time.time() - 8 * 86400,) * 2)
        addons.sync(c)
        assert not old.exists()
        assert db.get_state(c, "extras") == was
        addons.remove(c, "taxes")
    db.init()
    with db.connect() as c:
        assert addons.installed(c, max_age=0) == {}      # one you took off doesn't come back from the old list


def test_state_is_written_only_when_it_changes(cl):
    from onenas import db
    with db.connect() as c:
        db.set_state(c, "t", "1")
        a = c.execute("SELECT xmin::text || '/' || xmax::text AS x FROM state WHERE key = 't'").fetchone()["x"]
        db.set_state(c, "t", 1)
        assert c.execute("SELECT xmin::text || '/' || xmax::text AS x FROM state WHERE key = 't'").fetchone()["x"] == a
        db.set_state(c, "t", None)
        assert db.get_state(c, "t", "?") is None
        db.set_state(c, "t", "2")
        assert db.get_state(c, "t") == "2"


def test_a_job_with_nothing_to_do_rests(monkeypatch):
    from onenas import tasks
    calls, left = [], [3, 0, 5]

    def job():
        calls.append(1)
        return left.pop(0)
    tasks._idle.clear()
    assert [tasks.run_rested("small", job) for _ in range(4)] == [3, 0, 0, 0] and len(calls) == 2
    now = time.time()
    monkeypatch.setattr(tasks.time, "time", lambda: now + 61)
    assert tasks.run_rested("small", job) == 5


def test_expiry_dates_are_saved_in_one_go(cl):
    from onenas import db, expiry
    a, b = _put("R20/w.txt", b"x"), _put("R20/n.txt", b"y")
    with db.connect() as c:
        c.execute("UPDATE items SET expires = NULL, expiry_checked = false, doc_date = '2026-01-01', text_content = 'Warranty until March 3, 2031' WHERE id = %s", (a,))
        c.execute("UPDATE items SET expires = NULL, expiry_checked = false, text_content = 'nothing here' WHERE id = %s", (b,))
        assert expiry.backfill(c) == 1 and expiry.backfill(c) == 0
        r = {x["id"]: x for x in c.execute("SELECT id, expires, expiry_checked FROM items WHERE id = ANY(%s)", ([a, b],))}
    assert str(r[a]["expires"]) == "2031-03-03" and r[b]["expires"] is None and r[a]["expiry_checked"] and r[b]["expiry_checked"]


def test_every_reply_has_the_security_headers(cl):
    i = _put("R20/f.pdf", b"%PDF-1.4 hello")
    for path, frame in (("/", "DENY"), ("/api/config", "DENY"), ("/static/app.css", "DENY"), (f"/api/file/{i}", "SAMEORIGIN"), ("/api/nope", "DENY")):
        r = cl.get(path)
        assert r.headers["x-frame-options"] == frame and r.headers["x-content-type-options"] == "nosniff" and "frame-ancestors" in r.headers["content-security-policy"], path
    from fastapi.testclient import TestClient
    from onenas import api
    out = TestClient(api.app)
    r = out.get("/api/config")
    assert r.status_code == 401 and r.headers["x-frame-options"] == "DENY"
    assert out.get("/", follow_redirects=False).headers["location"] == "/login"
    assert cl.post("/api/scan", headers={"sec-fetch-site": "cross-site"}).status_code == 403


def test_opening_a_file_is_logged_once_and_ranges_work(cl):
    from onenas import db
    i = _put("R20/clip.bin", bytes(range(256)) * 9000)                  # over two of the 1 MB pieces
    assert cl.get(f"/api/file/{i}").content == bytes(range(256)) * 9000
    r = cl.get(f"/api/file/{i}", headers={"Range": "bytes=1048570-1048585"})
    assert r.status_code == 206 and r.content == (bytes(range(256)) * 9000)[1048570:1048586]
    with db.connect() as c:
        assert c.execute("SELECT count(*) AS n FROM activity WHERE detail LIKE '%%R20/clip.bin%%' AND kind = 'download'").fetchone()["n"] == 1


def test_sensitive_thumbnails_stay_hidden(cl, monkeypatch):
    from onenas import db, sensitive
    from test_round20 import _png
    import base64
    i = _put("R20/s.png", base64.b64decode(_png((200, 30, 30, 255)).split(",")[-1]))
    assert cl.get(f"/api/thumb/{i}").status_code == 200
    with db.connect() as c:
        c.execute("UPDATE items SET sensitive = true WHERE id = %s", (i,))
    monkeypatch.setattr(sensitive, "hiding", lambda: True)
    assert cl.get(f"/api/thumb/{i}").status_code == 404 and cl.get(f"/api/file/{i}").status_code == 404


def test_versions_are_pinned():
    """Every package OneNAS asks for has its exact version in constraints.txt (what the image gets)."""
    import re
    app = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app")
    norm = lambda s: re.sub(r"[-_.]+", "-", s).lower()
    pins = dict(l.strip().split("==") for l in open(f"{app}/constraints.txt") if "==" in l)
    pins = {norm(k): v for k, v in pins.items()}
    for line in open(f"{app}/requirements.txt"):
        m = re.match(r"([A-Za-z0-9._-]+)(?:\[\w+\])?(==)?([\d.]*)", line)
        if m and m.group(1):
            assert norm(m.group(1)) in pins, line
            assert not m.group(2) or pins[norm(m.group(1))] == m.group(3), line


@pytest.mark.parametrize("wanted_ago, looks", [(20, True), (None, False), (400, False)])
def test_containers_are_read_often_only_while_someone_looks(tmp_path, wanted_ago, looks):
    """updater.sh's own test of whether to look again after a minute."""
    import re
    import subprocess
    sh = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "updater", "updater.sh")).read()
    fn = re.search(r"^wanted\(\) \{.*$", sh, re.M).group(0)
    if wanted_ago is not None:
        (tmp_path / "apps-wanted").write_text(str(int(time.time()) - wanted_ago))
    r = subprocess.run(["sh", "-c", f'ST={tmp_path}; now=$(date -u +%s); {fn}\nwanted'])
    assert (r.returncode == 0) is looks
    assert os.path.isdir(NAS)


# ---------------------------------------------------------------- the monthly refresh of the system tools
DOCKER = """#!/bin/sh
echo "$*" >> {d}/calls
case "$*" in
  "compose ps -q"*) echo "c-$4" ;;
  "inspect -f {{{{.Config.Image}}}}"*) echo "onenas-${{4#c-}}" ;;
  "compose build"*) [ ! -f {d}/nobuild ] ;;
  "compose run"*imagecheck) [ ! -f {d}/badimage ] ;;
  "compose exec"*) if [ -f {d}/nostart ] && [ ! -f {d}/back ]; then exit 1; fi ;;
  "tag "*:before-refresh" "*) touch {d}/back ;;
esac
"""


@pytest.fixture()
def nas(tmp_path):
    """updater.sh with a pretend Docker (and a socket, so it thinks it has one)."""
    import socket
    import subprocess
    (tmp_path / "bin").mkdir(); (tmp_path / "app").mkdir(); (tmp_path / "st").mkdir()
    d = tmp_path / "bin" / "docker"
    d.write_text(DOCKER.format(d=tmp_path)); d.chmod(0o755)
    env = tmp_path / "app" / ".env"
    env.write_text("DB_PASSWORD=x\nSYSTEM_DATE=2026-11-01T0400\nTZ=UTC\n")
    s = socket.socket(socket.AF_UNIX); s.bind(str(tmp_path / "sock"))
    now = int(time.time())
    for f in ("apps", "images"):
        (tmp_path / "st" / f"{f}-x").write_text("")

    def run(**kw):
        (tmp_path / "calls").write_text("")
        (tmp_path / "back").unlink(missing_ok=True)
        subprocess.run(["sh", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "updater", "updater.sh")], check=True, timeout=60,
                       env={**os.environ, "PATH": f"{tmp_path}/bin:{os.environ['PATH']}", "APP": str(tmp_path / "app"), "ST": str(tmp_path / "st"), "HOME": str(tmp_path),
                            "ONCE": "1", "DOCKER_SOCK": str(tmp_path / "sock"), "WEB_TRIES": "1", "TZ": "UTC", "REFRESH_HOUR": time.strftime("%H", time.gmtime()), **kw})
        p = tmp_path / "st" / "system-refresh.json"
        return (json.loads(p.read_text())["state"] if p.exists() else None), (tmp_path / "calls").read_text(), env.read_text()
    run.st, run.now, run.d, run.env = tmp_path / "st", now, tmp_path, env
    yield run
    s.close()


def test_refresh_switches_only_to_an_image_that_works(nas):
    inode = nas.env.stat().st_ino
    state, calls, env = nas()
    assert state == "done" and "compose build --pull web worker intake health" in calls and "compose up -d --no-deps web worker intake health" in calls
    assert calls.index("imagecheck") < calls.index("up -d") and "image rm onenas-web:before-refresh" in calls and "tag onenas-web:before-refresh onenas-web" not in calls
    assert "SYSTEM_DATE=2026-11-01" not in env and env.count("SYSTEM_DATE=") == 1 and "DB_PASSWORD=x\n" in env and nas.env.stat().st_ino == inode
    state, calls, _ = nas()                              # not again until a month has passed
    assert "compose build" not in calls
    for f in ("nobuild", "badimage"):
        (nas.d / f).write_text(""); (nas.st / "system-refresh-now").write_text("")
        before = nas.env.read_text()
        state, calls, env = nas()
        assert state == "failed" and "up -d" not in calls and "tag onenas-web:before-refresh onenas-web" in calls and env == before, f
        (nas.d / f).unlink()


def test_refresh_goes_back_when_onenas_doesnt_start(nas):
    (nas.d / "nostart").write_text("")
    state, calls, env = nas()
    assert state == "failed" and calls.count("up -d --no-deps web worker intake health") == 2 and "SYSTEM_DATE=2026-11-01T0400" in env
    put_back, again = calls.index("tag onenas-web:before-refresh onenas-web"), calls.rindex("up -d")
    assert put_back < again
    assert not (nas.st / "system-refreshed").exists()


@pytest.mark.parametrize("why", ["off", "daytime", "recent", "tried"])
def test_refresh_waits(nas, why):
    kw = {}
    if why == "off":
        (nas.st / "system-refresh-off").write_text("")
    if why == "daytime":
        kw = {"REFRESH_HOUR": "99"}
    if why == "recent":
        (nas.st / "system-refreshed").write_text(str(nas.now - 20 * 86400))
    if why == "tried":
        (nas.st / "system-refresh-tried").write_text(str(nas.now - 3 * 86400))
    assert "compose build" not in nas(**kw)[1]
    (nas.st / "system-refresh-now").write_text("")       # asked for: always
    assert "compose build" in nas(**kw)[1]


def test_refresh_settings(cl, tmp_path, monkeypatch):
    from onenas import selfcheck, updates
    monkeypatch.setattr(updates, "STATE_DIR", str(tmp_path))
    y = cl.get("/api/updates").json()["system"]
    assert y["auto"] and y["done"] is None and y["state"] is None and "tonight" in selfcheck.system()["said"]
    assert cl.post("/api/updates/system", json={"now": True}).status_code == 409                # no updater here
    (tmp_path / "updater-alive").write_text(str(int(time.time())))
    assert cl.post("/api/updates/system", json={"now": True}).json()["state"] == "queued" and (tmp_path / "system-refresh-now").exists()
    assert cl.post("/api/updates/system", json={"now": True}).status_code == 409                # already asked
    (tmp_path / "system-refresh-now").unlink()
    assert cl.post("/api/updates/system", json={"auto": False}).json()["auto"] is False and selfcheck.system()["state"] == "off"
    assert cl.post("/api/updates/system", json={"auto": True}).json()["auto"] is True
    (tmp_path / "system-refreshed").write_text(str(int(time.time()) - 3 * 86400))
    assert selfcheck.system()["state"] == "ok" and "3 days ago" in selfcheck.system()["said"]
    (tmp_path / "system-refresh.json").write_text(json.dumps({"state": "running", "message": "x", "at": "2026-01-01T00:00:00Z"}))
    assert updates.system_info()["state"] == "failed" and selfcheck.system()["state"] == "warn"


def test_env_stays_the_same_file_when_its_brought_up_to_date(tmp_path):
    import subprocess
    env = tmp_path / ".env"
    env.write_text("HUB_PORT=8484\nDB_USER=onenas\nAPPDATA=/a\nCOMPOSE_FILE=docker-compose.yml\nLAST=1")
    inode = env.stat().st_ino
    script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "upgrade-env.sh")
    subprocess.run(["sh", script, str(tmp_path)], check=True)
    first = env.read_text()
    assert env.stat().st_ino == inode and "ONENAS_PORT=8484" in first and "HUB_" not in first and "\nLAST=1\n" in first and "state/addons.compose.yml\n" in first
    subprocess.run(["sh", script, str(tmp_path)], check=True)
    assert env.read_text() == first
