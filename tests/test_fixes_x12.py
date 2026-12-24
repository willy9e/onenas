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

from conftest import ROOT
from test_fixes_s6a import apps_dir  # noqa: F401  (a fixture, like the last three below)
from test_fixes_s6b import _until
from test_fixes_v3 import T7, _choose, _indexed, _mounted, drive, nas, updater  # noqa: F401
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


# ---------------------------------------------------------------- the updater
class _Box:
    """A NAS with the updater on it: OneNAS's folder and its state folder, GitHub (a folder too), and a pretend Docker that
    writes down what it's asked and does what the test says. What's in OneNAS's folder when Docker is asked is in $PWD."""

    def __init__(self, at):
        self.at, self.st, self.app, self.work = at, at / "state", at / "app", at / "work"
        for d in ("state", "app", "work", "bin", "gh/willy9e"):
            (at / d).mkdir(parents=True)
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.bind(str(at / "sock"))
        self.docker("")
        self.on_github("v1")
        _run(f"git clone -q --bare {self.work} {at}/gh/willy9e/onenas.git")

    def on_github(self, version):
        """Its number, for a request to install it."""
        g = "git -c user.name=t -c user.email=t@t"
        first = not (self.work / ".git").exists()
        (self.work / "VERSION").write_text(version)
        _run(f"{'git init -q -b main && ' if first else ''}{g} add . && {g} commit -qm {version}"
             + ("" if first else f" && git push -q {self.at}/gh/willy9e/onenas.git main"), cwd=self.work)
        return _run("git rev-parse HEAD", cwd=self.work)

    def update_to(self, version):
        self.leave("update-request.json", {"tag": version, "sha": self.on_github(version), "repo": "willy9e/onenas", "branch": "main"})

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
