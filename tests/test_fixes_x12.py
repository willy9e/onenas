"""Upkeep, and what's beside the files: a volume that takes another one's place, the updater while it's busy, after it was
away and when Docker refuses it, loops whose database is away for a moment, cloud drives, letters like ö in passwords and
folders, and PDFs of thousands of pages."""
import json
import os
import shutil
import signal
import socket
import subprocess
import time

import pytest

from conftest import ROOT, reset_db
from test_fixes_s6a import apps_dir  # noqa: F401  (a fixture, like the last three below)
from test_fixes_s6b import _until
from test_fixes_v3 import T7, _choose, _indexed, _mounted, _on_the_list, drive, nas, updater  # noqa: F401
from test_updates import _run

SDD = "/mnt/@usb/sdd1"


# ---------------------------------------------------------------- volumes that change places
def _holds(drive, files):
    """OneNAS has started again, and this is what's on the volume that's mounted as T7 now."""
    shutil.rmtree(drive.top)
    for rel, text in files.items():
        full = os.path.join(drive.top, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write(text)


def _alarm(monkeypatch, files=2):
    """What the alarm for a lot of changes at once says after a scan, and whether the copies are on hold then."""
    from onenas import changes, config, db
    monkeypatch.setattr(config, "MASS_CHANGE", files)
    with db.connect() as c:
        return changes.watch(c), changes.held(c)


def test_another_disk_under_a_volumes_name_sets_off_no_alarm(nas, updater, drive, monkeypatch):
    """T7 is another disk from now on. Nobody deleted what was on the old one, or changed it: a few hundred of those are
    the alarm for ransomware, which stops the off-site copies."""
    updater()
    _mounted(T7, SDD)
    assert _choose(nas, (SDD, "T7")).status_code == 200
    drive.scan()                                                        # the old one is what's there until OneNAS has started again
    updater()
    drive.mounted = False                                               # and the new one can take a while to be there
    drive.scan()
    assert drive.known() == ["T7/a.txt", "T7/b.txt", "T7/more/c.txt", "keep.txt"]
    drive.mounted = True
    _holds(drive, {"a.txt": "not the a.txt from before", "new.txt": "x"})
    drive.scan("T7")                                                    # a look at that folder alone says no more about it than a full one
    assert drive.scan() == 3 and drive.known() == ["T7/a.txt", "T7/new.txt", "keep.txt"]
    assert drive.told() == [("added", "T7/new.txt")] and _alarm(monkeypatch) == (None, None)
    # what happens to its files after that is news, as on any other volume
    _holds(drive, {"a.txt": "saved by somebody"})
    drive.scan()
    assert drive.told()[1:] == [("changed", "T7/a.txt"), ("deleted", "T7/new.txt")]
    said, held = _alarm(monkeypatch)
    assert said.startswith("2 files changed or disappeared") and held


def test_two_volumes_that_trade_names_set_off_no_alarm(nas, updater, drive, monkeypatch):
    from onenas import config, db
    mounted, real = [drive.top, os.path.join(config.DATA_ROOT, "Films")], os.path.ismount
    monkeypatch.setattr(os.path, "ismount", lambda p: str(p) in mounted or real(p))
    _mounted(T7, SDD)
    assert _choose(nas, (T7, "T7"), (SDD, "Films")).status_code == 200
    updater()
    with open(os.path.join(mounted[1], "film.mkv"), "w") as f:
        f.write("x")
    drive.scan()
    assert _choose(nas, (T7, "Films"), (SDD, "T7")).status_code == 200
    updater()
    for a, b in ((0, 2), (1, 0), (2, 1)):
        os.rename((*mounted, f"{drive.top}.tmp")[a], (*mounted, f"{drive.top}.tmp")[b])
    drive.scan()
    assert drive.known() == ["Films/a.txt", "Films/b.txt", "Films/more/c.txt", "T7/film.mkv", "keep.txt"]
    with db.connect() as c:
        assert {r["kind"] for r in c.execute("SELECT kind FROM file_events")} == {"added"}
    assert _alarm(monkeypatch) == (None, None)


def test_the_same_stick_mounted_somewhere_else_keeps_what_onenas_knows(nas, updater, drive):
    from onenas import db
    with db.connect() as c:
        c.execute("UPDATE items SET tags = '{holiday}' WHERE path = 'T7/a.txt'")
    _mounted(SDD)
    assert _choose(nas, (SDD, "T7")).status_code == 200
    updater()
    drive.scan()
    assert _indexed()["T7/a.txt"] == ["holiday"] and drive.known() == ["T7/a.txt", "T7/b.txt", "T7/more/c.txt", "keep.txt"]


def test_a_volume_thats_just_been_taken_off_can_go_back_on(nas, updater, drive):
    """Unticked by mistake, and ticked again: until OneNAS had started again, "The main folder already has a folder called T7"."""
    updater()
    assert _choose(nas).status_code == 200
    r = _choose(nas, (T7, "T7"))
    assert r.status_code == 200, r.text
    assert _on_the_list(nas) == [(T7, "T7")]
    updater()
    assert drive.scan() == 4 and drive.known() == ["T7/a.txt", "T7/b.txt", "T7/more/c.txt", "keep.txt"]
    # taken off before it was ever mounted, all there is of it is an empty folder: nobody else's
    _mounted(T7, SDD)
    assert _choose(nas, (T7, "T7"), (SDD, "Films")).status_code == 200 and _choose(nas, (T7, "T7")).status_code == 200
    assert _choose(nas, (T7, "T7"), (SDD, "Films")).status_code == 200
    # a folder that somebody has put something in is a folder like any other: a volume there would hide what's in it
    assert _choose(nas, (T7, "T7")).status_code == 200
    with open(os.path.join(os.path.dirname(drive.top), "Films", "mine.txt"), "w") as f:
        f.write("x")
    r = _choose(nas, (T7, "T7"), (SDD, "Films"))
    assert r.status_code == 400 and r.json()["detail"].startswith("The main folder already has a folder called “Films”"), r.text


def test_a_dead_volume_thats_just_been_taken_off_can_go_back_on(nas, updater, drive, monkeypatch):
    """The drive was pulled out: until OneNAS has started again, its mount there gives nothing but errors."""
    updater()
    assert _choose(nas).status_code == 200
    listdir, makedirs = os.listdir, os.makedirs

    def dead(real, error):
        def call(path, *a, **k):
            if str(path) == drive.top:
                raise error
            return real(path, *a, **k)
        return call
    monkeypatch.setattr(os, "listdir", dead(listdir, OSError(5, "Input/output error")))
    monkeypatch.setattr(os, "makedirs", dead(makedirs, FileExistsError(17, "File exists")))
    drive.mounted = False
    assert _choose(nas, (T7, "T7")).status_code == 200 and _on_the_list(nas) == [(T7, "T7")]


def test_another_volume_can_have_the_name_of_one_thats_just_been_taken_off(nas, updater, drive, monkeypatch):
    updater()
    _mounted(T7, SDD)
    assert _choose(nas).status_code == 200 and _choose(nas, (SDD, "T7")).status_code == 200
    drive.scan()                                                        # reads the old one in again: it's what is there until OneNAS has started again
    updater()
    _holds(drive, {"new.txt": "x"})
    drive.scan()
    assert drive.known() == ["T7/new.txt", "keep.txt"] and {kind for kind, _ in drive.told()} == {"added"} and _alarm(monkeypatch) == (None, None)


# ---------------------------------------------------------------- the updater
class _Box:
    """A NAS with the updater on it: OneNAS's folder and its state folder, GitHub (a folder too), and a pretend Docker that
    writes down what it's asked and does what the test says. What's in OneNAS's folder when Docker is asked is in $PWD."""

    def __init__(self, at):
        self.at, self.st, self.app, self.work = at, at / "state", at / "app", at / "work"
        for d in ("state", "work", "bin", "gh/willy9e"):
            (at / d).mkdir(parents=True)
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.bind(str(at / "sock"))
        self.docker("")
        self.on_github("v1")
        _run(f"git clone -q --bare {self.work} {at}/gh/willy9e/onenas.git && git clone -q {at}/gh/willy9e/onenas.git {self.app}")
        (self.app / ".env").write_text("ONENAS_PORT=8484\n")

    def on_github(self, version, builds=True):
        """Its number, for a request to install it."""
        g = "git -c user.name=t -c user.email=t@t"
        first = not (self.work / ".git").exists()
        (self.work / "VERSION").write_text(version)
        (self.work / "BUILDS").write_text("yes" if builds else "no")
        _run(f"{'git init -q -b main && ' if first else ''}{g} add . && {g} commit -qm {version}"
             + ("" if first else f" && git push -q {self.at}/gh/willy9e/onenas.git main"), cwd=self.work)
        return _run("git rev-parse HEAD", cwd=self.work)

    def update_to(self, version, builds=True):
        self.leave("update-request.json", {"tag": version, "sha": self.on_github(version, builds), "repo": "willy9e/onenas", "branch": "main"})

    def leave(self, name, what=""):
        (self.st / name).write_text(what if isinstance(what, str) else json.dumps(what))

    def docker(self, does):
        d = self.at / "bin" / "docker"
        d.write_text(f'#!/bin/sh\necho "$*" >> "$ST/docker.log"\n{does}\n')
        d.chmod(0o755)

    def asked(self):
        """What Docker was asked since the last look."""
        log = self.st / "docker.log"
        said = log.read_text().splitlines() if log.exists() else []
        log.unlink(missing_ok=True)
        return said

    def _env(self, more):
        return {**os.environ, "PATH": f"{self.at}/bin:{os.environ['PATH']}", "APP": str(self.app), "ST": str(self.st), "HOME": str(self.at), "GIT_BASE": str(self.at / "gh"),
                "DOCKER_SOCK": str(self.at / "sock"), "REFRESH_HOUR": "none", "ONCE": "1", **more}

    def turn(self, **more):
        """The updater starts, and does what's been left for it."""
        subprocess.run(["sh", os.path.join(ROOT, "updater", "updater.sh")], env=self._env(more), check=True, timeout=60)

    def runs(self, **more):
        """The updater as it runs on a NAS: it goes on until it's stopped."""
        return subprocess.Popen(["sh", os.path.join(ROOT, "updater", "updater.sh")], env=self._env({"ONCE": "", **more}), start_new_session=True)

    def status(self):
        try:
            return json.loads((self.st / "update-status.json").read_text())
        except FileNotFoundError:
            return {"state": None, "message": ""}

    def log(self):
        return (self.st / "update.log").read_text()


@pytest.fixture()
def box(tmp_path):
    b = _Box(tmp_path / "box")
    yield b
    b.sock.close()


FILMS = T7 + "2"
# OneNAS is running while $HOME/onenas is there: with the version it was started with, and the volumes it has mounted.
# $DEAD is in the line of a drive that was pulled out: Docker says $SAYS, and by then it has stopped what was running.
ONENAS = """
start() {
  rm -f "$HOME/onenas"
  if [ -n "$DEAD" ] && grep -q "$DEAD" "$ST/drives.compose.yml"; then echo "$SAYS" >&2; exit 1; fi
  { cat VERSION; echo; jq -r '.services.web.volumes[]?.source' "$ST/drives.compose.yml"; } > "$HOME/onenas"
}
case "$*" in
  *--build*|"compose build "*) [ "$(cat BUILDS)" = yes ] || { echo "ERROR: failed to solve: exit code 1" >&2; exit 1; } ;;
esac
case "$*" in
  "compose up "*w*|"compose restart "*|"restart c1"|"restart onenas-web-1") cd "$APP"; start ;;
  "compose run "*) [ -z "$DEAD" ] || ! grep -q "$DEAD" "$ST/drives.compose.yml" || { echo "$SAYS" >&2; exit 1; } ;;
  "compose exec "*) [ ! -f "$HOME/tools-broken" ] || { rm "$HOME/tools-broken"; exit 1; }; [ -f "$HOME/onenas" ] ;;
  "compose ps -q --status running "*) [ ! -f "$HOME/onenas" ] || printf 'c1\\nc2\\nc3\\n' ;;
  "compose ps -q "*) echo c1 ;;
  "ps -a --format "*Names*) echo onenas-web-1 ;;
  "compose config "*) echo '{"name": "onenas"}' ;;
  "ps -q --filter health=unhealthy "*) [ ! -f "$HOME/hangs" ] || { rm "$HOME/hangs"; echo c1; } ;;
  "inspect --format "*compose.project*compose.service*) echo onenas/web ;;
  "inspect --format "*compose.service*) echo web ;;
  "inspect -f "*) echo onenas-web ;;
esac
"""


@pytest.fixture()
def volumes(box, nas, monkeypatch):
    """That NAS with two volumes on the list, both mounted in OneNAS: T7 and Films, two USB drives."""
    from onenas import storage
    (box.st / "storage").mkdir()
    monkeypatch.setattr(storage, "STATE_DIR", str(box.st))
    box.docker(ONENAS)
    _mounted(T7, FILMS)
    assert _choose(nas, (T7, "T7"), (FILMS, "Films")).status_code == 200
    box.turn()
    assert _runs(box) == ["v1", T7, FILMS] and _drives_page(nas) == (False, None)
    return box


def _runs(box):
    """The version of OneNAS that's running, and the volumes it has; None when it's down."""
    f = box.at / "onenas"
    return f.read_text().split("\n")[:-1] if f.exists() else None


def _drives_page(cl):
    st = cl.get("/api/storage").json()
    assert [d["name"] for d in st["drives"]] == ["T7", "Films"]         # whatever Docker says, they stay on the list, and their files with them
    return st["pending"], st["error"]


REFUSED = f"Error response from daemon: error while creating mount source path '{T7}': mkdir {T7}: file exists"


@pytest.mark.parametrize("does", ["an update", "an update that doesn't build", "the refresh", "a refresh that goes back", "a restart", "a restart on the Apps page", "a restart because it hangs", "the graphics chip"])
def test_a_drive_that_docker_refuses_doesnt_keep_onenas_down(volumes, nas, does):
    """T7 was pulled out, or is a network share that went away: its mount is still there and dead. Docker refuses to start
    a container with it, and by then has stopped the one that was running. OneNAS stayed down, with nothing to say why."""
    version = "v1"
    if does.startswith("an update"):
        volumes.update_to("v2", builds=does == "an update")
        version = "v2" if does == "an update" else "v1"
    elif "refresh" in does:
        volumes.leave("system-refresh-now")
        if "back" in does:
            (volumes.at / "tools-broken").write_text("")
    elif does == "a restart":
        volumes.leave("restart-request", str(int(time.time())))
    elif "Apps" in does:
        volumes.leave("apps-request.json", {"action": "restart", "name": "onenas-web-1", "at": time.time()})
    elif "hangs" in does:
        (volumes.at / "hangs").write_text("")
    else:
        volumes.leave("chip-request", "openvino")
    volumes.turn(DEAD=f'"{T7}"', SAYS=REFUSED, WEB_TRIES="1")
    assert _runs(volumes) == [version, FILMS], volumes.log()
    pending, error = _drives_page(nas)
    assert pending and T7 in error and FILMS not in error and error.endswith(REFUSED)
    ended = {"an update": ("update-status.json", "done"), "an update that doesn't build": ("update-status.json", "failed"),
             "the refresh": ("system-refresh.json", "done"), "a refresh that goes back": ("system-refresh.json", "failed")}
    if does in ended:
        name, state = ended[does]
        assert json.loads((volumes.st / name).read_text())["state"] == state
    if does == "the graphics chip":
        assert (volumes.st / "chip-status").read_text().strip() == "openvino"
    # plugged in again: the button on the page asks once more, and it's back
    assert _choose(nas, (T7, "T7"), (FILMS, "Films")).status_code == 200
    volumes.turn()
    assert _runs(volumes) == [version, T7, FILMS] and _drives_page(nas) == (False, None)


def test_only_the_volume_that_docker_names_is_left_out(volumes, nas):
    volumes.leave("restart-request", str(int(time.time())))
    volumes.turn(DEAD=f'"{FILMS}"', SAYS=REFUSED.replace(T7, FILMS))
    assert _runs(volumes) == ["v1", T7]                                 # whose path is the beginning of the other one's
    # and both, when Docker complains about one after the other
    volumes.leave("restart-request", str(int(time.time())))
    volumes.turn(DEAD=f'"{T7}"', SAYS=REFUSED)
    pending, error = _drives_page(nas)
    assert _runs(volumes) == ["v1"] and pending and error == REFUSED


def test_onenas_starts_without_volumes_when_nothing_else_helps(volumes, nas):
    """Docker doesn't say which one it is."""
    volumes.update_to("v2")
    volumes.turn(DEAD="@usb", SAYS="Error response from daemon: invalid argument")
    assert _runs(volumes) == ["v1"] and volumes.status()["state"] == "failed"
    pending, error = _drives_page(nas)
    assert pending and error.endswith("Error response from daemon: invalid argument")


def test_what_goes_wrong_for_another_reason_leaves_the_volumes_alone(volumes, nas):
    volumes.update_to("v2", builds=False)
    volumes.turn()
    assert volumes.status()["state"] == "failed" and _runs(volumes) == ["v1", T7, FILMS] and _drives_page(nas) == (False, None)
    volumes.leave("system-refresh-now")
    (volumes.at / "tools-broken").write_text("")
    volumes.turn(WEB_TRIES="1")
    assert json.loads((volumes.st / "system-refresh.json").read_text())["state"] == "failed"
    assert _runs(volumes) == ["v1", T7, FILMS] and _drives_page(nas) == (False, None)


def test_the_updater_says_its_there_all_through_an_update(box):
    """It said so once in each turn of its loop, and an update is one turn: the pages took it for gone after two minutes."""
    def said():
        while True:
            try:
                return int((box.st / "updater-alive").read_text())
            except (ValueError, FileNotFoundError):                     # caught just as it's written
                time.sleep(0.05)
    box.docker('case "$*" in *--build*) exec sleep 60 ;; esac')
    box.update_to("v2")
    p = box.runs(ALIVE_EVERY="1")
    try:
        _until(lambda: box.status()["message"].startswith("Rebuilding"))
        began = said()
        _until(lambda: said() > began, 6)
        assert box.status()["state"] == "running" and p.poll() is None
        os.kill(p.pid, signal.SIGKILL)                                  # and once it's gone, nothing goes on saying that it's there
        p.wait()
        time.sleep(2.5)
        last = said()
        time.sleep(2.5)
        assert said() == last
    finally:
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()


def test_an_update_cut_short_says_so_and_can_be_started_again(box, nas, monkeypatch):
    """The NAS was turned off in the middle of it. "Running" stayed for good then, on a page without its Update button."""
    from onenas import db, updates
    monkeypatch.setattr(updates, "STATE_DIR", str(box.st))
    box.leave("update-status.json", {"state": "running", "tag": "v2", "message": "Rebuilding OneNAS v2 (a few minutes)", "at": "2026-12-01T03:00:00Z"})
    with db.connect() as c:
        db.set_state(c, "update_latest", "v99.0.0")
        db.set_state(c, "update_sha", "a" * 40)
    box.turn()
    now = nas.get("/api/updates").json()["status"]
    assert now["state"] == "failed" and now["tag"] == "v2" and "interrupted" in now["message"] and "again" in now["message"], now
    assert nas.post("/api/updates/apply").json() == {"ok": True, "tag": "v99.0.0"}
    # one that's waiting for the updater isn't cut short, and one that ended is left as it is
    box.update_to("v2")
    box.leave("update-status.json", {"state": "queued", "tag": "v2", "message": "Waiting"})
    box.turn()
    was = box.status()
    assert was["state"] == "done" and was["message"] == "Updated to v2"
    box.turn()
    assert box.status() == was


def test_while_onenas_is_updated_no_app_is_restarted(apps_dir, monkeypatch):
    """It would be, once the update is through: many minutes after somebody pressed Restart."""
    from onenas import updates
    c, tmp = apps_dir
    monkeypatch.setattr(updates, "STATE_DIR", str(tmp))
    ask = lambda what: c.post(f"/api/apps/tailscale/{what}")
    for state in ("queued", "running"):
        (tmp / "update-status.json").write_text(json.dumps({"state": state, "tag": "v2", "message": "x"}))
        for what in ("restart", "logs"):
            r = ask(what)
            assert r.status_code == 409 and r.json()["detail"] == "The updater is busy with an update of OneNAS. Try again when it's done.", r.text
    (tmp / "update-status.json").write_text(json.dumps({"state": "done", "tag": "v2", "message": "x"}))
    (tmp / "system-refresh.json").write_text(json.dumps({"state": "running", "message": "x", "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}))
    r = ask("restart")
    assert r.status_code == 409 and "busy with the refresh of the system tools" in r.json()["detail"], r.text
    assert not (tmp / "apps-request.json").exists() and c.get("/api/apps").json()["online"] is True
    (tmp / "system-refresh.json").write_text(json.dumps({"state": "done", "message": "x"}))
    assert ask("restart").status_code == 200


# ---------------------------------------------------------------- loops whose database is away for a moment
class _Enough(BaseException):
    """Ends a loop that goes on for ever, as it should."""


@pytest.fixture()
def restarting(monkeypatch):
    """The database is started again (a restart, or a backup that's put in its place): called with nothing, it cuts off
    whoever is asking it something, and can't be reached the next three times. Nothing here waits for real."""
    from types import SimpleNamespace
    import psycopg
    from onenas import db, integrity, intake, tasks, worker
    reset_db()
    db.init()
    away = [0]

    def connect():
        if away[0]:
            away[0] -= 1
            raise psycopg.OperationalError("connection failed: FATAL: the database system is starting up")
        return db._open()                                               # the worker and the inbox have no pool, as the pages do

    def cut_off(*a, **k):
        away[0] = 3
        raise psycopg.OperationalError("terminating connection due to administrator command")
    monkeypatch.setattr(db, "connect", connect)
    for mod in (db, integrity, intake, tasks, worker):
        monkeypatch.setattr(mod, "time", SimpleNamespace(**{**vars(time), "sleep": lambda s: None}))
    monkeypatch.setattr(worker, "_scanned", SimpleNamespace(wait=lambda s=0: True, is_set=lambda: False))
    monkeypatch.setattr(worker, "_ai_more", SimpleNamespace(wait=lambda s=0: True, clear=lambda: None))
    return cut_off


LOOPS = ("worker.analytics_loop", "worker.connections_loop", "worker.long_loop", "worker.ai_loop", "worker.main", "integrity.loop", "intake.cloud_loop", "intake.main")


@pytest.mark.parametrize("loop", LOOPS)
def test_a_database_thats_away_for_a_moment_ends_no_loop(restarting, monkeypatch, loop):
    """These run in threads of OneNAS's worker and inbox, and nothing starts one again that has ended: no notifications, no
    transcripts, no copies of the cloud drives until OneNAS itself was restarted."""
    import importlib
    from onenas import background, config, tasks
    mod, name = loop.split(".")
    began = []

    def next_round(conn, *a, **k):                                      # what each of them begins a round with
        began.append(conn)
        if len(began) == 1:
            restarting()
        assert conn.execute("SELECT 1 AS n").fetchone()["n"] == 1       # with a connection that works
        raise _Enough
    monkeypatch.setattr(*((background, "wait_while_busy") if name == "long_loop" else (config, "refresh")), next_round)
    for started in ("threading.Thread.start", "onenas.tasks.start", "onenas.keeplog.start", "onenas.background.lower_priority"):
        monkeypatch.setattr(started, lambda *a: None)                   # (the two mains start the others)
    with pytest.raises(_Enough):
        getattr(importlib.import_module(f"onenas.{mod}"), name)()
    assert len(began) == 2 and began[0].closed


@pytest.mark.parametrize("name", ["connections_loop", "long_loop", "ai_loop"])
def test_nor_one_that_has_nothing_to_do(restarting, monkeypatch, name):
    """As they are most of the day: then they ask the database every ten seconds whether there's something new."""
    from onenas import addons, background, db, health, notify, reading, tasks, worker
    for mod, what in ((addons, "load_installed"), (background, "wait_while_busy"), (health, "record"), (notify, "run"), (notify, "weekly"), (reading, "ai")):
        monkeypatch.setattr(mod, what, lambda *a: None)
    for run in ("run", "run_for", "run_rested"):
        monkeypatch.setattr(tasks, run, lambda *a, **k: 0)
    asked, real = [], db.get_state

    def get_state(conn, key, default=None):
        if key == "wake":
            asked.append(conn)
            if len(asked) == 1:
                restarting()
            raise _Enough
        return real(conn, key, default)
    monkeypatch.setattr(db, "get_state", get_state)
    with pytest.raises(_Enough):
        getattr(worker, name)()
    assert len(asked) == 2 and asked[0].closed and not asked[1].closed
