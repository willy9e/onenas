"""Upkeep, and what's beside the files: a volume that takes another one's place, the updater while it's busy, after it was
away and when Docker refuses it, loops whose database is away for a moment, cloud drives, letters like ö in passwords and
folders, and PDFs of thousands of pages."""
import base64
import io
import json
import os
import shlex
import shutil
import signal
import socket
import socketserver
import subprocess
import threading
import time

import pytest

from conftest import HOOKS, ROOT, client, reset_db
from test_fixes_s6a import apps_dir  # noqa: F401  (a fixture)
from test_fixes_s6b import _until
from test_fixes_v3 import T7, _add, _choose, _copy, _indexed, _mounted, _on_the_list, _program, _state, _tokens, drive, nas, rclone, updater  # noqa: F401  (the last four too)
from test_intake import _mail
from test_round20 import NAS, _pdf, _put, _texts
from test_round21 import _form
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


@pytest.mark.parametrize("why", ["the updater hasn't come to it", "Docker refuses the new one"])
def test_the_old_disk_is_watched_for_as_long_as_its_the_one_thats_there(nas, updater, drive, monkeypatch, why):
    """Another disk was chosen, and OneNAS still runs with the one before: what's deleted from that is news as ever. It can
    stay that way for weeks, when nobody looks at Drives & folders again."""
    from onenas import changes, db
    updater()
    _mounted(T7, SDD)
    assert _choose(nas, (SDD, "T7")).status_code == 200
    if why.startswith("Docker"):
        updater("Error response from daemon: invalid argument", SDD)
        assert nas.get("/api/storage").json()["error"].endswith("invalid argument")
    drive.scan()
    for name in ("a.txt", "b.txt"):
        os.unlink(os.path.join(drive.top, name))
    drive.scan()
    assert drive.told() == [("deleted", "T7/a.txt"), ("deleted", "T7/b.txt")]
    said, held = _alarm(monkeypatch)
    assert said.startswith("2 files changed or disappeared") and held
    # and once the new one is there, after all, what isn't on it was deleted by nobody
    with db.connect() as c:
        changes.release(c)
    assert _choose(nas, (SDD, "T7")).status_code == 200
    updater()
    _holds(drive, {"new.txt": "x"})
    drive.scan()
    assert drive.known() == ["T7/new.txt", "keep.txt"] and ("deleted", "T7/more/c.txt") not in drive.told() and _alarm(monkeypatch, 1)[0] is None


def test_a_volume_docker_refuses_doesnt_keep_the_watch_off_another_new_one(nas, updater, drive):
    """T7 is another disk, and before a scan had read it OneNAS was started without Films, which had been pulled out."""
    updater()
    _mounted(T7, SDD, FILMS)
    assert _choose(nas, (SDD, "T7"), (FILMS, "Films")).status_code == 200
    updater()
    with open(_state("drives.compose.yml")) as f:
        had = json.load(f)
    for service in had["services"].values():
        service["volumes"].pop()
    with open(_state("drives.compose.yml"), "w") as f:
        json.dump(had, f)
    os.unlink(_state("drives-applied"))
    with open(_state("drives-error"), "w") as f:
        f.write(REFUSED)
    _holds(drive, {"new.txt": "x", "other.txt": "x"})
    drive.scan()
    assert {kind for kind, _ in drive.told()} == {"added"}
    os.unlink(os.path.join(drive.top, "new.txt"))
    drive.scan()
    assert drive.told()[-1] == ("deleted", "T7/new.txt")


@pytest.mark.parametrize("sub", [None, "T7"])
def test_a_drive_pulled_out_during_a_scan_keeps_its_files(nas, updater, drive, monkeypatch, sub):
    """The scan had met some of them by then. The others left the index with their tags, and counted as deleted."""
    from onenas import db, scanner
    updater()
    with db.connect() as c:
        c.execute("UPDATE items SET tags = '{holiday}' WHERE path LIKE 'T7/%'")
    before, real = _indexed(), scanner.walk

    def walk(*a, **k):
        for full, st in real(*a, **k):
            yield full, st
            if full.startswith(drive.top) and drive.mounted:
                drive.mounted = False
                os.rename(drive.top, drive.top + ".tmp")
                os.mkdir(drive.top)
    monkeypatch.setattr(scanner, "walk", walk)
    drive.scan(sub)
    assert not drive.mounted and _indexed() == before and drive.told() == [] and _alarm(monkeypatch, 1) == (None, None)
    # it's plugged in again, and what was deleted from it in the meantime is news
    os.rmdir(drive.top)
    os.rename(drive.top + ".tmp", drive.top)
    drive.mounted = True
    os.unlink(os.path.join(drive.top, "a.txt"))
    monkeypatch.setattr(scanner, "walk", real)
    drive.scan(sub)
    assert drive.told() == [("deleted", "T7/a.txt")]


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

def test_the_volume_the_main_folder_is_a_part_of_can_go_back_on_too(tmp_path, monkeypatch):
    """Unticked by mistake, the volume that the main folder is a part of couldn't go back on under its name until OneNAS had
    started again. os.path.ismount goes by the filesystem's number, which is the same for both, so its folder with your
    files in it looked like a folder of somebody's. The container's own list of mounts tells them apart."""
    from onenas import config, storage
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    full = str(tmp_path / "Pool")
    os.makedirs(full)
    with open(os.path.join(full, "a.txt"), "w") as f:
        f.write("x")
    monkeypatch.setattr(storage, "_mount_on", lambda at: None)
    assert storage._still_its_folder("Pool") is False           # a folder like any other, with something of somebody's in it
    monkeypatch.setattr(storage, "_mount_on", lambda at: {"mp": at, "root": "/"} if at == full else None)
    assert storage._still_its_folder("Pool") is True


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
# $HOME/stopped is there once it's down: with what Docker said, or empty when somebody stopped it.
ONENAS = """
start() {
  rm -f "$HOME/onenas" "$HOME/stopped"
  if [ -n "$DEAD" ] && grep -q "$DEAD" "$ST/drives.compose.yml"; then echo "$SAYS" >&2; echo "$SAYS" > "$HOME/stopped"; exit 1; fi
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
  "ps -aq --filter status=exited --filter status=created "*) [ ! -f "$HOME/stopped" ] || echo c1 ;;
  "inspect --format "*State.Error*) echo "web $(cat "$HOME/stopped")" ;;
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


def test_a_dead_volume_doesnt_keep_the_others_out_of_a_new_choice(volumes, nas):
    """Docker refused the new list over T7, and then the one from before as well: OneNAS was started without any volume, and
    again at each try, until T7 was taken off the list and its files forgotten."""
    _mounted(T7, FILMS, SDD)
    assert _choose(nas, (T7, "T7"), (FILMS, "Films"), (SDD, "Music")).status_code == 200
    volumes.turn(DEAD=f'"{T7}"', SAYS=REFUSED)
    st = nas.get("/api/storage").json()
    assert _runs(volumes) == ["v1", FILMS, SDD] and (st["pending"], st["error"]) == (True, REFUSED)
    assert [d["name"] for d in st["drives"]] == ["T7", "Films", "Music"]
    assert _choose(nas, (T7, "T7"), (FILMS, "Films"), (SDD, "Music")).status_code == 200
    volumes.turn()
    st = nas.get("/api/storage").json()
    assert _runs(volumes) == ["v1", T7, FILMS, SDD] and (st["pending"], st["error"]) == (False, None)


def test_when_the_nas_comes_on_onenas_starts_too(volumes, nas):
    """Docker tries that once. When it refused a volume then, OneNAS stayed down until somebody started it by hand."""
    def comes_on(said=REFUSED):
        (volumes.at / "onenas").unlink()
        (volumes.at / "stopped").write_text(said)
    comes_on()
    volumes.turn()                                                      # the drive was only late
    assert _runs(volumes) == ["v1", T7, FILMS] and _drives_page(nas) == (False, None)
    comes_on()
    volumes.turn(DEAD=f'"{T7}"', SAYS=REFUSED)                          # it still may be
    assert _runs(volumes) is None and _drives_page(nas) == (False, None)
    volumes.turn(DEAD=f'"{T7}"', SAYS=REFUSED, LATE="0")                # after five minutes it isn't waited for
    pending, error = _drives_page(nas)
    assert _runs(volumes) == ["v1", FILMS] and pending and error == REFUSED
    comes_on(said="")                                                   # and what somebody stopped stays that way
    volumes.turn(LATE="0")
    assert _runs(volumes) is None


def test_what_goes_wrong_for_another_reason_leaves_the_volumes_alone(volumes, nas):
    volumes.update_to("v2", builds=False)
    volumes.turn()
    assert volumes.status()["state"] == "failed" and _runs(volumes) == ["v1", T7, FILMS] and _drives_page(nas) == (False, None)
    volumes.leave("system-refresh-now")
    (volumes.at / "tools-broken").write_text("")
    volumes.turn(WEB_TRIES="1")
    assert json.loads((volumes.st / "system-refresh.json").read_text())["state"] == "failed"
    assert _runs(volumes) == ["v1", T7, FILMS] and _drives_page(nas) == (False, None)


@pytest.mark.parametrize("dead", ["", T7])
def test_when_another_app_has_the_port_what_does_start_keeps_its_volumes(volumes, nas, dead):
    """Docker started the scanner and the inbox, and refused the pages: their port was taken. It names no volume then, so OneNAS
    was tried without any. That was refused as well, and the two that were running were left without their volumes, which
    then counted as unplugged, while the list still had them and nothing said why."""
    volumes.docker(ONENAS.replace("start() {\n", """start() {
  { [ -n "$DEAD" ] && grep -q "$DEAD" "$ST/drives.compose.yml"; } || [ -z "$TAKEN" ] || {
    rm -f "$HOME/onenas"; jq -r '.services.worker.volumes[]?.source' "$ST/drives.compose.yml" > "$HOME/worker"
    echo "$TAKEN" >&2; echo "$TAKEN" > "$HOME/stopped"; exit 1; }
""", 1))
    before = (volumes.st / "drives.compose.yml").read_text()
    volumes.leave("restart-request", str(int(time.time())))
    volumes.turn(TAKEN="Error response from daemon: Bind for 0.0.0.0:8484 failed: port is already allocated", DEAD=dead and f'"{dead}"', SAYS=REFUSED)
    assert _runs(volumes) is None and (volumes.at / "worker").read_text().split() == [v for v in (T7, FILMS) if v != dead], volumes.log()
    assert json.loads((volumes.st / "drives.compose.yml").read_text()) == json.loads(before) and _drives_page(nas) == (False, None)
    volumes.turn(LATE="0")                                              # the port is free again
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


def test_so_does_a_build_for_the_graphics_chip_and_an_add_ons_download(box, nas, monkeypatch):
    """"Rebuilding the worker" stayed for good as well, without the button to try it again."""
    from onenas import addon_services, pictures
    monkeypatch.setattr(pictures, "STATE_DIR", str(box.st))
    monkeypatch.setenv("STATE_DIR", str(box.st))
    (box.app / ".env").write_text("ONENAS_PORT=8484\nPHOTO_CHIP=openvino\n")
    box.leave("chip-status", "building\n")
    box.leave("addons-pulling", "docedit\n")
    assert nas.get("/api/pictures/chip").json()["building"] is True and addon_services.status("docedit")["pulling"] is True
    box.turn()
    now = nas.get("/api/pictures/chip").json()
    assert (now["building"], now["failed"], now["on"]) == (False, True, False) and "interrupted" in box.log()
    assert (box.app / ".env").read_text() == "ONENAS_PORT=8484\n" and addon_services.status("docedit")["pulling"] is False
    # one that ended is left as it is
    box.leave("chip-status", "openvino\n")
    box.turn()
    assert nas.get("/api/pictures/chip").json()["on"] is True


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


@pytest.mark.parametrize("name, what", [("chip-status", "building"), ("addons-pulling", "docedit")])
def test_nor_while_the_updater_builds_or_downloads_something(apps_dir, monkeypatch, name, what):
    from onenas import updates
    c, tmp = apps_dir
    monkeypatch.setattr(updates, "STATE_DIR", str(tmp))
    (tmp / name).write_text(what + "\n")
    ask = ("/api/apps/tailscale/restart", "/api/apps/tailscale/logs", "/api/updates/restart")
    for path in ask:
        r = c.post(path)
        assert r.status_code == 409 and r.json()["detail"].startswith("The updater is busy with "), r.text
    assert not (tmp / "apps-request.json").exists() and not (tmp / "restart-request").exists()
    (tmp / name).unlink()
    assert c.post(ask[0]).status_code == 200 and c.post(ask[2]).status_code == 200


def test_the_daily_look_for_newer_images_doesnt_hold_up_a_restart(box):
    """It can take minutes when a registry doesn't answer."""
    now = json.dumps({"action": "restart", "name": "sonarr", "at": time.time()})
    box.docker(f"""case "$*" in
  "ps -a --format "*Image*) printf 'a:1\\nb:1\\nc:1\\n' ;;
  "ps -a --format "*Names*) echo sonarr ;;
  "buildx imagetools inspect a:1 "*) echo '{now}' > "$ST/apps-request.json" ;;
esac""")
    box.turn()
    did = [x for x in box.asked() if x.startswith(("buildx", "restart"))]
    assert [x.split()[-1 if x.startswith("restart") else 3] for x in did] == ["a:1", "sonarr", "b:1", "c:1"]


def test_a_restart_asked_for_long_ago_isnt_carried_out(box):
    """Asked for a moment before the updater stopped. When it came back, days later, the app restarted out of the blue."""
    box.docker('case "$*" in "ps -a --format "*Names*) echo sonarr ;; esac')
    requests = [box.st / "apps-request.json", box.st / "restart-request"]

    def asked_for(ago):
        box.leave("apps-request.json", {"action": "restart", "name": "sonarr", "at": time.time() - ago})
        box.leave("restart-request", str(int(time.time() - ago)))
    restarts = ["restart sonarr", "compose restart web worker intake"]
    asked_for(3600)
    box.turn()
    assert not [x for x in box.asked() if "restart" in x.split()] and not any(r.exists() for r in requests)
    assert "sonarr" in box.log() and "Restart OneNAS" in box.log()
    # what was asked for while it was away for a moment, for its own update say, still is; and so is an update, however old
    asked_for(60)
    box.update_to("v2")
    box.turn()
    assert [x for x in box.asked() if "restart" in x.split()] == restarts and not any(r.exists() for r in requests)
    assert box.status()["state"] == "done"


def test_an_add_ons_error_is_what_docker_said_this_time(box, monkeypatch):
    """Docker says one line; the four above it in the log were about something else that had gone wrong before."""
    from onenas import addon_services
    monkeypatch.setenv("STATE_DIR", str(box.st))
    said = "Error response from daemon: Get https://registry-1.docker.io/v2/: net/http: request canceled"
    (box.app / "addons" / "docedit").mkdir(parents=True, exist_ok=True)
    (box.app / "addons" / "docedit" / "compose.json").write_text('{"services": {"onlyoffice": {"image": "onlyoffice/documentserver"}}}')
    box.docker(f'case "$*" in "compose pull "*) echo "{said}" >&2; exit 1 ;; esac')
    box.leave("update.log", "".join(f"ERROR: failed to solve: step {n}\n" for n in range(9)))
    box.leave("addons-services.json", {"ids": ["docedit"]})
    box.leave("addons-request", "1")
    box.turn()
    assert addon_services.status("docedit")["error"] == said


def test_a_volume_with_a_space_in_its_path_says_how_full_it_is(nas, tmp_path):
    """The kernel writes the space as \\040, and the path was left out for the backslash."""
    paths = ["/mnt/USB Disk", "/mnt/plain", "/mnt/back\\slash", "/mnt/two  spaces "]
    _mounted(*paths)
    here = os.environ["PATH"]
    shutil.copy(_state("storage/mountinfo"), tmp_path / "mountinfo")
    real = shutil.which("cat")
    _program(tmp_path / "bin", "cat", f'[ "$1" = /proc/1/mountinfo ] && exec {real} "$HOME/mountinfo"; exec {real} "$@"\n')
    _program(tmp_path / "bin", "stat", """for mp; do :; done; mp=${mp#/proc/1/root}; echo "4096 1000 ${#mp}"\n""")        # as much room as its path has letters
    for name in ("lsblk", "nsenter"):
        _program(tmp_path / "bin", name, "exit 1\n")
    subprocess.run(["sh", os.path.join(ROOT, "health", "health.sh")], check=True, timeout=60,
                   env={**os.environ, "PATH": f"{tmp_path}/bin:{here}", "HOME": str(tmp_path), "ST": _state(""), "ONCE": "1", "DRIVE_HEALTH": "off"})
    room = {v["path"]: (v["total"], v["free"]) for v in nas.get("/api/storage").json()["volumes"]}
    assert {p: room[p] for p in paths} == {p: (4096 * 1000, 4096 * len(p)) for p in paths}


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


def _cut_everybody_off():
    from onenas import db
    with db._open() as c:
        c.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE pid <> pg_backend_pid() AND datname = current_database()")


def _until_the_second_wait(monkeypatch, mod, seconds):
    waits = []

    def sleep(s):
        waits.append(s)
        if waits.count(seconds) == 2:
            raise _Enough
    monkeypatch.setattr(mod.time, "sleep", sleep)


def test_a_cloud_copy_the_database_cut_short_isnt_shown_as_running(restarting, nas, monkeypatch):
    """A first copy takes hours, and OneNAS's database can be restarted in the middle of it. The page said "Copying…" until
    the next copy was through, with Copy now dimmed all that time."""
    from onenas import cloud, intake
    _add(nas, "Photos", "p")
    shown = lambda: nas.get("/api/connections").json()["cloud_running"]

    def rclone(args, conf, timeout):
        assert shown() is True
        _cut_everybody_off()
        return subprocess.CompletedProcess(args, 0, "", "")
    monkeypatch.setattr(cloud, "_rclone", rclone)
    _until_the_second_wait(monkeypatch, intake, 60)
    with pytest.raises(_Enough):
        intake.cloud_loop()
    assert shown() is False


def test_nor_a_measurement_of_the_whole_volume(restarting, nas, monkeypatch):
    """One that was asked for on the Analytics page: the next one by itself can be a day away."""
    from onenas import analytics, config, db, worker
    shown = lambda: nas.get("/api/analytics").json()["running"]

    def walk(self, in_home):
        assert shown() is True
        _cut_everybody_off()
    monkeypatch.setattr(config, "VOLUME_SCAN", False)
    monkeypatch.setattr(analytics.Walk, "walk", walk)
    with db._open() as c:
        db.set_state(c, "analytics_requested", "1")
    _until_the_second_wait(monkeypatch, worker, 30)
    with pytest.raises(_Enough):
        worker.analytics_loop()
    assert shown() is False


def test_a_backup_in_its_place_doesnt_say_the_ai_is_away(restarting, nas, monkeypatch):
    """One that was made at night, while the AI's computer slept. Put back by day, the pages said that the AI doesn't answer
    and photos waited for their captions until OneNAS was restarted: the loop had written down that it does, before."""
    from types import SimpleNamespace
    from onenas import db, reading, tasks, worker
    shown = lambda: nas.get("/api/sidebar").json()["ai_ok"]
    rounds = []

    def run(name, job, conn, *a):
        rounds.append(shown())
        if len(rounds) == 2:
            with db._open() as c:
                db.set_state(c, "ai_ok", "0")
            assert shown() is False
            _cut_everybody_off()
            conn.execute("SELECT 1")
        if len(rounds) == 4:
            raise _Enough
        return 0
    monkeypatch.setattr(reading, "ai", lambda: SimpleNamespace(alive=lambda: True))
    monkeypatch.setattr(tasks, "run", run)
    with pytest.raises(_Enough):
        worker.ai_loop()
    assert rounds == [True] * 4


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


# ---------------------------------------------------------------- email with a letter like ö
def _served(handler, **about):
    """A server on a port of its own that answers with this handler, which finds the rest in self.server."""
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    srv.daemon_threads = True
    for k, v in about.items():
        setattr(srv, k, v)
    threading.Thread(target=srv.serve_forever, args=(0.05,), daemon=True).start()
    return srv


class _Mailbox(socketserver.StreamRequestHandler):
    """A mail server by the book: what it's asked is plain ASCII, folders come in IMAP's own UTF-7, and a password with
    another letter in it by AUTHENTICATE PLAIN, if it offers that."""
    def handle(self):
        srv, here = self.server, ""

        def say(x):
            self.wfile.write(x.encode() + b"\r\n")
        say("* OK ready")
        for line in self.rfile:
            tag, cmd, *args = shlex.split(line.decode("ascii"))
            ok, how = True, args[0] if args else ""
            if cmd == "CAPABILITY":
                say("* CAPABILITY IMAP4rev1 " + srv.offers)
            elif cmd == "LOGIN":
                ok = args == [srv.user, srv.password]
            elif cmd == "AUTHENTICATE":
                say("+ ")
                ok = base64.b64decode(self.rfile.readline()) == f"\0{srv.user}\0{srv.password}".encode()
            elif cmd in ("SELECT", "EXAMINE"):
                ok, here = how in srv.folders, how
                say(f"* {len(srv.folders.get(here, []))} EXISTS")
            elif cmd == "CREATE":
                srv.folders.setdefault(how, [])
            elif how == "SEARCH":
                say("* SEARCH " + " ".join(str(n + 1) for n in range(len(srv.folders[here]))))
            elif how == "FETCH":
                mail = srv.folders[here][int(args[1]) - 1]
                self.wfile.write(b"* 1 FETCH (UID 1 BODY[] {%d}\r\n%s)\r\n" % (len(mail), mail))
            elif how == "MOVE":
                ok = args[2] in srv.folders
                if ok:
                    srv.folders[args[2]].append(srv.folders[here].pop(int(args[1]) - 1))
            say(f"{tag} {'OK' if ok else 'NO'} that's it")


def _put_back(monkeypatch, *names):
    """Settings the test is going to save: they stay in this process, so they're set as they were when it's over."""
    from onenas import config
    for name in names:
        monkeypatch.setattr(config, name, getattr(config, name))


@pytest.fixture()
def mailbox(monkeypatch):
    """jörg@example.com's, with a bill in the folder Belege/Büro."""
    from onenas import mail
    _put_back(monkeypatch, "INBOX_FOLDER", "MAIL_ENABLED", "MAIL_HOST", "MAIL_USER", "MAIL_PASSWORD", "MAIL_FOLDER", "MAIL_AFTER", "MAIL_MOVE_TO")
    srv = _served(_Mailbox, user="jörg@example.com", password="Käse & Brot", offers="AUTH=PLAIN",
                  folders={"Belege/B&APw-ro": [_mail("strom@example.com", "Rechnung", [("Rechnung.pdf", b"%PDF-1.4 x", "application/pdf")]).as_bytes()]})
    plain = mail.imaplib.IMAP4
    monkeypatch.setattr(mail.imaplib, "IMAP4_SSL", lambda host, port, **k: plain(host, srv.server_address[1], timeout=10))
    yield srv
    srv.shutdown()
    srv.server_close()


def _checked(cl, **settings):
    """One check for new mail with these settings saved: how many files it brought, and what the Status page says of it."""
    from onenas import config, db, mail
    r = cl.put("/api/settings", json={"inbox_folder": "Inbox", "mail_enabled": True, "mail_host": "127.0.0.1", **settings})
    assert r.status_code == 200, r.text
    with db.connect() as c:
        config.refresh(c, max_age=0)
        n = mail.run(c)
    return n, cl.get("/api/intake").json()["mail_error"]


def _login(srv, **other):
    """What Settings → Test sends."""
    return {"service": "mail", "host": "127.0.0.1", "port": 993, "user": srv.user, "token": srv.password, "folder": "Belege/Büro", **other}


def test_email_comes_in_with_an_umlaut_in_the_password_and_in_the_folder(nas, mailbox):
    """The test was an Internal Server Error, and once it was saved every check failed without a word on the Status page."""
    r = nas.post("/api/setup/test", json=_login(mailbox))
    assert r.json() == {"ok": True, "message": "Connected: 1 message in Belege/Büro"}
    r = nas.post("/api/setup/test", json=_login(mailbox, folder="Belege/März")).json()
    assert r == {"ok": False, "message": 'Logged in, but there is no folder called "Belege/März"'}
    r = nas.post("/api/setup/test", json=_login(mailbox, token="Käse & Bier")).json()
    assert r["ok"] is False and r["message"].startswith("The mail server refused the login.")
    saved = {"mail_user": mailbox.user, "mail_password": mailbox.password, "mail_folder": "Belege/Büro", "mail_after": "move", "mail_move_to": "Erledigt & März"}
    assert _checked(nas, **saved) == (1, "")
    assert {k: len(v) for k, v in mailbox.folders.items()} == {"Belege/B&APw-ro": 0, "Erledigt &- M&AOQ-rz": 1}


def test_a_mail_server_that_cant_take_such_a_password_is_said_in_plain_words(nas, mailbox):
    mailbox.offers = "AUTH=CRAM-MD5"
    r = nas.post("/api/setup/test", json=_login(mailbox)).json()
    assert r["ok"] is False and "a letter like ö" in r["message"], r
    n, said = _checked(nas, mail_user=mailbox.user, mail_password=mailbox.password)
    assert n == 0 and said == r["message"]
    # nor is an address that can't be one an Internal Server Error
    r = nas.post("/api/setup/test", json=_login(mailbox, host="imap..example.com")).json()
    assert r["ok"] is False and r["message"] == "That isn't an address OneNAS can use. It should look like imap.gmail.com", r


def test_an_app_password_copied_with_its_spaces_is_taken(nas, mailbox):
    """The spaces between its groups of letters are no-break ones on some pages, and those aren't in ASCII either."""
    mailbox.user, mailbox.password, mailbox.offers = "me@example.com", "abcd efgh ijkl mnop", ""
    r = nas.post("/api/setup/test", json=_login(mailbox, token="abcd\u00a0efgh\u00a0ijkl\u00a0mnop")).json()
    assert r["ok"] is True, r


def test_an_address_that_cant_be_one_doesnt_end_the_look_for_new_mail(nas, mailbox):
    """Saving one isn't refused: only the Test box looks at it first."""
    n, said = _checked(nas, mail_host="imap..example.com", mail_user=mailbox.user, mail_password=mailbox.password)
    assert n == 0 and said.startswith("Couldn't reach imap..example.com:993")


@pytest.mark.parametrize("typed, sent", [
    ("INBOX", "INBOX"), ("[Gmail]/All Mail", "[Gmail]/All Mail"), ("Bills & Receipts", "Bills &- Receipts"), ("R&DEV-2024", "R&-DEV-2024"),
    ("~peter/mail/台北/日本語", "~peter/mail/&U,BTFw-/&ZeVnLIqe-"),                 # the standard's own example (RFC 3501, 5.1.3)
    ("Fotos 📷", "Fotos &2D3c9w-"), ('Die "Neuen"\\ä', r'Die \"Neuen\"\\&AOQ-'),
    ("Belege/B&APw-ro", "Belege/B&APw-ro"), ("Bills &- Receipts", "Bills &- Receipts"),     # typed as the server has it, which was the only way
])
def test_a_mail_folders_name_is_sent_the_way_imap_writes_it(typed, sent):
    from onenas import mail
    assert mail._q(typed) == f'"{sent}"'


class _Outbox(socketserver.StreamRequestHandler):
    """The other way round: it takes mail to send. What it's asked is plain ASCII, unless it says that it takes more."""
    def handle(self):
        srv = self.server

        def say(x):
            self.wfile.write(x.encode() + b"\r\n")
        say("220 ready")
        for line in self.rfile:
            cmd, *args = line.decode("utf-8" if srv.utf8 else "ascii").split()
            if cmd.upper() == "EHLO":
                say("250-here")
                if srv.utf8:
                    say("250-SMTPUTF8")
                say("250 AUTH " + srv.offers)
            elif cmd.upper() == "AUTH":
                ok = args[0] == "PLAIN" and base64.b64decode(args[1]) == f"\0{srv.user}\0{srv.password}".encode()
                say("235 welcome" if ok else "535 no")
            elif cmd.upper() == "DATA":
                say("354 go on")
                srv.taken.append(b"".join(iter(self.rfile.readline, b".\r\n")).decode())
                say("250 ok")
            else:
                say("221 bye" if cmd.upper() == "QUIT" else "250 ok")


@pytest.fixture()
def outbox(monkeypatch):
    """Left blank, the account for sending is the one for email import, with the same password."""
    from onenas import config, mailer
    srv = _served(_Outbox, user="jörg@example.com", password="Käse & Brot", offers="LOGIN PLAIN", utf8=False, taken=[])
    for k, v in {"SMTP_HOST": "smtp.example.com", "SMTP_PORT": 465, "SMTP_USER": "", "SMTP_PASSWORD": "", "SMTP_FROM": "joerg@example.com", "MAIL_USER": srv.user, "MAIL_PASSWORD": srv.password}.items():
        monkeypatch.setattr(config, k, v)
    plain = mailer.smtplib.SMTP
    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", lambda host, port, **k: plain("127.0.0.1", srv.server_address[1], local_hostname="here", timeout=10))
    yield srv
    srv.shutdown()
    srv.server_close()


def test_email_goes_out_with_an_umlaut_in_the_password(outbox):
    from onenas import mailer
    mailer.sign_in()
    mailer.send("me@example.com", "Dein Code für OneNAS", "1234")
    assert len(outbox.taken) == 1 and "From: OneNAS <joerg@example.com>" in outbox.taken[0]
    outbox.offers = "CRAM-MD5"
    with pytest.raises(mailer.SendError, match="a letter like ö"):
        mailer.sign_in()
    outbox.offers, outbox.password = "PLAIN", "Käse & Bier"
    with pytest.raises(mailer.SendError, match="didn't accept the user name or password"):
        mailer.sign_in()


def test_and_from_an_address_with_an_umlaut(outbox, monkeypatch):
    """The user name is what it's sent from, unless there's another address under Send as. The sign-in worked, and sending
    was an Internal Server Error."""
    from onenas import config, mailer
    monkeypatch.setattr(config, "SMTP_FROM", "")
    outbox.utf8 = True
    mailer.sign_in()
    mailer.send("änna@example.com", "Code", "1234")
    assert "From: OneNAS <jörg@example.com>" in outbox.taken[0] and "To: änna@example.com" in outbox.taken[0]
    # and a server that has never heard of such addresses is named in plain words
    outbox.utf8 = False
    for what in (mailer.sign_in, lambda: mailer.send("me@example.com", "Code", "1234")):
        with pytest.raises(mailer.SendError, match="a letter like ö in it, like jörg@example.com. .* Send as"):
            what()
    monkeypatch.setattr(config, "SMTP_FROM", "joerg@example.com")
    with pytest.raises(mailer.SendError, match="like änna@example.com. Use another one.$"):
        mailer.send("änna@example.com", "Code", "1234")
    assert len(outbox.taken) == 1


# ---------------------------------------------------------------- PDF forms and tools
@pytest.fixture()
def pdfs():
    """A NAS with a folder for the PDFs of these tests."""
    reset_db()
    shutil.rmtree(f"{NAS}/X12", ignore_errors=True)
    os.makedirs(f"{NAS}/X12")
    return client(addons=())


def _then(*pdfs):
    """The pages of these PDFs in one, with the form of the last."""
    import pikepdf
    out = pikepdf.open(io.BytesIO(pdfs[-1]))
    for data in reversed(pdfs[:-1]):
        with pikepdf.open(io.BytesIO(data)) as p:
            for page in reversed(p.pages):
                out.pages.insert(0, page)
    b = io.BytesIO()
    out.save(b)
    return b.getvalue()


def test_a_form_that_long_has_a_page_for_each_of_its_boxes(pdfs, monkeypatch):
    """Only the first 3,000 pages were listed: the boxes on the others could be filled in from the list, but not seen."""
    from onenas import pdf_tools
    monkeypatch.setattr(pdf_tools, "MAX_PAGES", 1)
    i = _put("X12/long.pdf", _then(_pdf("one", "two"), _form()))
    d = pdfs.get(f"/api/pdf/{i}/form").json()
    assert len(d["pages"]) == 4 and {b["page"] for f in d["fields"] for b in f["boxes"]} == {2}
    assert len(pdfs.get(f"/api/pdf/{i}").json()["pages"]) == 1          # Edit pages keeps to what it can save


def test_a_form_with_more_boxes_than_are_listed_says_so(pdfs, monkeypatch):
    from onenas import pdf_forms
    i = _put("X12/form.pdf", _form())
    assert pdfs.get(f"/api/pdf/{i}/form").json()["more"] is False       # as many as there are
    monkeypatch.setattr(pdf_forms, "MAX_FIELDS", 6)
    assert pdfs.get(f"/api/pdf/{i}/form").json()["more"] is False
    monkeypatch.setattr(pdf_forms, "MAX_FIELDS", 5)
    d = pdfs.get(f"/api/pdf/{i}/form").json()
    assert d["more"] is True and len(d["fields"]) == 5
    # what is listed is filled in all the same
    r = pdfs.post("/api/pdf/fill", json={"item": i, "values": {"applicant.name": "Ada"}, "name": "done"})
    assert r.status_code == 200, r.text
    assert {f["name"]: f["value"] for f in pdfs.get(f"/api/pdf/{r.json()['id']}/form").json()["fields"]}["applicant.name"] == "Ada"


def test_a_pdf_request_that_makes_no_sense_is_refused_and_changes_nothing(pdfs):
    """True is 1 in Python, so "replace: true" was file number 1. A number where a list or a picture belongs was a server
    error, and so was one that's too big to be one."""
    from onenas import db
    first = _put("X12/first.pdf", _pdf("the", "first"))
    with db.connect() as c:                                             # the file true would stand for
        c.execute("UPDATE items SET id = 1 WHERE id = %s", (first,))
    a = _put("X12/a.pdf", _pdf("one", "two", "three"))
    page, mark = {"item": a, "page": 0}, {"page": 0, "kind": "stamp", "x": .1, "y": .1, "w": .2, "h": .2, "image": 5}
    for url, body, code in [
            ("save", {"pages": [page], "replace": True}, 404), ("save", {"pages": [{**page, "item": True}], "name": "x"}, 400),
            ("split", {"item": True, "every": 1}, 404), ("fill", {"item": True, "values": {}, "name": "x"}, 404),
            ("split", {"item": a, "parts": 5}, 400), ("split", {"item": a, "parts": True}, 400), ("split", {"item": a, "parts": "ab"}, 400),
            ("save", {"pages": 5, "name": "x"}, 400), ("save", {"pages": True, "replace": a}, 400),
            ("save", {"pages": [{**page, "marks": 5}], "name": "x"}, 400), ("fill", {"item": a, "values": {}, "marks": 5, "name": "x"}, 400),
            ("save", {"pages": [{**page, "marks": [mark]}], "name": "x"}, 400), ("fill", {"item": a, "values": {}, "marks": [mark], "name": "x"}, 400),
            ("save", {"pages": [{**page, "page": 1e999}], "name": "x"}, 400), ("split", {"item": a, "every": 1e999}, 400),
            ("fill", {"item": a, "values": {}, "marks": [{**mark, "page": 1e999}], "name": "x"}, 400)]:
        r = pdfs.post(f"/api/pdf/{url}", content=json.dumps(body), headers={"Content-Type": "application/json"})
        assert r.status_code == code and isinstance(r.json()["detail"], str), (url, body, r.text)
    assert sorted(os.listdir(f"{NAS}/X12")) == ["a.pdf", "first.pdf"]
    assert _texts("X12/first.pdf") == ["the", "first"] and _texts("X12/a.pdf") == ["one", "two", "three"]
    # and what does make sense still works
    assert pdfs.post("/api/pdf/split", json={"item": a, "parts": [[0], [1, 2]]}).status_code == 200
    assert pdfs.post("/api/pdf/save", json={"pages": [page], "replace": str(a)}).status_code == 200 and _texts("X12/a.pdf") == ["one"]


# ---------------------------------------------------------------- links, keys and tests in Connections
@pytest.mark.parametrize("path", ["/calendar/{}.ics", "/api/ha/{}", "/docedit/file/1?k=a&u=99999999999&s={}"])
def test_a_wrong_link_with_an_odd_letter_in_it_is_refused_like_any_other(path, tmp_path, monkeypatch):
    monkeypatch.setenv("STATE_DIR", str(tmp_path))
    reset_db()
    cl = client(addons=("docedit",))
    cl.cookies.clear()                                                  # calendar apps, Home Assistant and ONLYOFFICE don't sign in
    plain = cl.get(path.format("wrong"))
    assert plain.status_code in (403, 404)
    odd = cl.get(path.format("w%C3%B6rong"))
    assert (odd.status_code, odd.json()) == (plain.status_code, plain.json())


# ---------------------------------------------------------------- cloud drives that can't be copied
def _last(cl):
    """What the page says of each cloud drive's last copy."""
    d = cl.get("/api/connections").json()
    assert d["cloud_running"] is False
    return {x["name"]: x["status"] and (x["status"]["ok"], x["status"]["error"]) for x in d["cloud"]}


def test_a_copy_without_rclone_says_so_for_each_drive(nas, tmp_path, monkeypatch):
    """The copy ended at the first of them, with a line in the log: the page went on showing the copies from before."""
    _add(nas, "Photos", "p")
    _add(nas, "Work", "w")
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    _copy()
    said = _last(nas)
    assert list(said) == ["Photos", "Work"] and all(ok is False and why.startswith("rclone isn't in this OneNAS yet") for ok, why in said.values()), said


def test_a_cloud_drive_whose_folder_cant_be_made_doesnt_stop_the_others(nas, rclone):
    from onenas import config
    _add(nas, "Photos", "p")
    _add(nas, "Work", "w")
    os.makedirs(os.path.join(config.DATA_ROOT, "Cloud"))
    with open(os.path.join(config.DATA_ROOT, "Cloud", "Photos"), "w") as f:
        f.write("a file with that name")
    _copy()
    assert rclone.asked == [("copy", "Work", "w")]
    said = _last(nas)
    assert said["Work"] == (True, None) and said["Photos"][0] is False and "Cloud/Photos" in said["Photos"][1], said


def test_nor_does_one_with_an_odd_sign_in(nas, tmp_path, monkeypatch):
    """With a % in a drive's token, the file that hands it to rclone couldn't be written: the copy ended there for all of
    them, at every try, and Test was an Internal Server Error."""
    _add(nas, "Photos", "p%3d")
    _add(nas, "Work", "w")
    _program(tmp_path / "bin", "rclone", f"""cat "$2" >> '{tmp_path}/seen'; sed -i.bak 's/"w"/"w%25"/' "$2"; echo 'INFO  : a.txt: Copied (new)' >&2\n""")
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    _copy()
    assert _last(nas) == {"Photos": (True, None), "Work": (True, None)}
    assert '"access_token": "p%3d"' in (tmp_path / "seen").read_text() and _tokens() == {"Photos": "p%3d", "Work": "w%25"}       # a refreshed one too
    assert nas.post("/api/cloud/Photos/test").json()["ok"] is True


# what rclone says, from its own source: the first without internet, the second when the sign-in has run out
NO_NET = '''Failed to create file system for "r_Photos:": couldn't fetch token: Post "https://oauth2.googleapis.com/token": dial tcp: lookup oauth2.googleapis.com on 127.0.0.11:53: no such host'''
RUN_OUT = '''Failed to create file system for "r_Photos:": couldn't fetch token: invalid_grant: maybe token expired? - refresh with "rclone config reconnect r_Photos:"'''


@pytest.mark.parametrize("says, advice, never", [
    (NO_NET, "internet", "Remove it"), ("", "internet", "Remove it"), (None, "Install the newest version", "Remove it"), (RUN_OUT, "Remove it and connect it again", "internet")],
    ids=["no internet", "no answer", "no rclone", "run out"])
def test_the_system_check_tells_why_a_cloud_drive_doesnt_answer(nas, tmp_path, monkeypatch, says, advice, never):
    """It said to remove the drive and connect it again whatever was the matter: with the internet gone that can't even be done."""
    from onenas import cloud
    _add(nas, "Photos", "p")
    here, real = os.environ["PATH"], cloud._rclone
    monkeypatch.setattr(cloud, "_rclone", lambda args, conf, timeout: real(args, conf, 1))
    if says is None:
        monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    else:
        _program(tmp_path / "bin", "rclone", f"echo 'x' >&2\ncat >&2 <<'E'\n{says}\nE\nexit 1\n" if says else "exec sleep 30\n")
        monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{here}")
    r = nas.post("/api/selfcheck/cloud").json()
    assert r["state"] == "fail" and advice in r["fix"] and never not in r["fix"], r


ODD_KEYS = ["abc…", "a\u200bbc", " abc"]                               # cut short with dots, an invisible one that was copied along, a space before it


@pytest.mark.parametrize("key", ODD_KEYS)
def test_a_key_that_cant_be_one_is_said_in_plain_words(nas, key):
    """It goes in a header, which takes plain letters only: an Internal Server Error."""
    r = nas.post("/api/setup/test", json={"service": "immich", "url": "http://127.0.0.1:9", "token": key})
    assert r.status_code == 200 and r.json()["ok"] is False and "a character in it that can't be in a key" in r.json()["message"], r.text


@pytest.mark.parametrize("key", ODD_KEYS)
def test_the_system_check_says_the_same_of_a_saved_one(monkeypatch, key):
    from onenas import config, selfcheck
    monkeypatch.setattr(config, "IMMICH_URL", "http://127.0.0.1:9")
    monkeypatch.setattr(config, "IMMICH_API_KEY", key)
    r = selfcheck.immich()
    assert r["state"] == "fail" and "a character in it that can't be in a key" in r["said"], r


@pytest.mark.parametrize("dots", ["…", "\\u2026"])                              # the second as some programs write it
@pytest.mark.parametrize("typ", ["onedrive", "drive"])
def test_a_cloud_drives_token_that_was_cut_short_is_said_in_plain_words(nas, typ, dots):
    """OneDrive is asked with it right away, an Internal Server Error; the others were added, and every copy failed."""
    r = nas.post("/api/cloud", json={"name": "One", "type": typ, "token": f'{{"access_token": "EwB4A{dots}", "refresh_token": "r"}}'})
    assert r.status_code == 400 and "a character in it that can't be in a token" in r.json()["detail"], r.text
    assert nas.get("/api/connections").json()["cloud"] == []


def test_a_bad_token_for_one_place_doesnt_keep_an_alert_from_the_others(nas, monkeypatch):
    """The round ended there: the places after it got nothing, and the test was an Internal Server Error."""
    _put_back(monkeypatch, "NOTIFY_PROVIDER", "NOTIFY_URL", "NOTIFY_TOKEN", "NTFY_URL")
    nas.put("/api/settings", json={"notify_provider": "ntfy", "notify_url": "http://127.0.0.1:9/alerts", "notify_token": "tk_abc…"})
    r = nas.post("/api/notify/test").json()
    assert r["ok"] is False and "a character in it that can't be in a token" in r["message"], r
    HOOKS.clear()
    nas.put("/api/settings", json={"ntfy_url": "http://127.0.0.1:8777/ntfy/alerts"})
    assert nas.post("/api/notify/test").json()["ok"] is True and len(HOOKS) == 1


@pytest.mark.parametrize("bad", [{"notify_url": "http://192.168.1..5/alerts"}, {"notify_url": "http://127.0.0.1:9/alerts", "onenas_url": "http://nas\u200b.local"}],
                         ids=["two dots", "OneNAS's own address"])
def test_nor_does_a_mistake_in_an_address(nas, monkeypatch, bad):
    """Two dots in a row ended the round as well. So did something invisible in the address that OneNAS is opened at: it goes
    along with an alert as its link, in a header like the token."""
    from onenas import db, setup
    _put_back(monkeypatch, "NOTIFY_PROVIDER", "NOTIFY_URL", "NOTIFY_TOKEN", "NTFY_URL", "ONENAS_URL")
    HOOKS.clear()
    nas.put("/api/settings", json={"notify_provider": "ntfy", "notify_token": "", "ntfy_url": "http://127.0.0.1:8777/ntfy/alerts"})
    with db.connect() as c:                             # Settings refuses two dots in a row now: one saved before that, or set in .env
        for key, value in bad.items():
            setup._save(c, key, value)
        setup._reload(c)
    assert nas.post("/api/notify/test").json()["ok"] is True and len(HOOKS) == 1


@pytest.mark.parametrize("url", ["http://192.168.1..5:2283", "http://192.168.1.5:228e", "http://[192.168.1.5:2283"])
def test_a_mistake_in_an_address_is_said_in_plain_words(nas, monkeypatch, url):
    """The same tests were an Internal Server Error over an address that can't be one."""
    from onenas import config, targets
    for r in (nas.post("/api/setup/test", json={"service": "immich", "url": url, "token": "abc"}), nas.post("/api/transcribe/test", json={"url": url})):
        assert r.status_code == 200 and r.json()["ok"] is False and "isn't an address OneNAS can use" in r.json()["message"], r.text
    monkeypatch.setattr(targets, "check", lambda *a: None)                    # the transcripts themselves have no such check
    assert "couldn't reach the speech-to-text server" in nas.post("/api/transcribe/test", json={"url": url}).json()["message"]
    monkeypatch.setattr(config, "IMMICH_URL", url)                            # one that's saved doesn't keep the right one from being tested
    monkeypatch.setattr(config, "IMMICH_API_KEY", "abc")
    r = nas.post("/api/setup/test", json={"service": "immich", "url": "http://192.168.1.5:2283"})
    assert r.status_code == 200 and r.json() == {"ok": False, "message": "Enter the API key to test this address"}


def test_a_bad_github_token_is_said_in_plain_words(nas, monkeypatch):
    _put_back(monkeypatch, "GITHUB_TOKEN")
    nas.put("/api/settings", json={"github_token": "ghp_abc…"})
    d = nas.post("/api/updates/check").json()
    assert d["check"]["ok"] is False and "a character in it that can't be in a token" in d["check"]["message"], d
    assert nas.get("/api/updates").json()["error"] == d["check"]["message"]


def test_a_speech_server_that_never_answers_is_said_after_a_minute(nas, monkeypatch):
    """The test had the transcripts' own limit, an hour, and kept you waiting as long."""
    from onenas import media_text
    arrived, over = threading.Event(), threading.Event()

    class Silent(socketserver.BaseRequestHandler):
        def handle(self):
            self.request.recv(1000)
            arrived.set()
            over.wait(20)
    srv = _served(Silent)
    waited, post = [], media_text.requests.post
    monkeypatch.setattr(media_text.requests, "post", lambda *a, timeout, **k: waited.append(timeout) or post(*a, timeout=0.5, **k))
    try:
        r = nas.post("/api/transcribe/test", json={"url": f"http://127.0.0.1:{srv.server_address[1]}/v1"})
    finally:
        over.set()
        srv.shutdown()
        srv.server_close()
    assert arrived.is_set() and waited == [60]
    assert r.json()["ok"] is False and "hasn't answered within a minute" in r.json()["message"], r.text


def test_a_bad_movie_key_doesnt_hold_up_the_jobs_after_it(nas, monkeypatch):
    """Faces and photo search have their turn after it in the same loop, whose round ended there each time."""
    from onenas import config, db, library, scanner
    os.makedirs(os.path.join(config.DATA_ROOT, "Movies"))
    with open(os.path.join(config.DATA_ROOT, "Movies", "Up (2009).mp4"), "w") as f:
        f.write("x")
    monkeypatch.setattr(library, "API", "http://127.0.0.1:9")
    monkeypatch.setattr(library, "_wait_until", 0.0)
    monkeypatch.setattr(config, "TMDB_KEY", "eyJhbGciOi" * 5 + "…")          # the long kind of key goes in a header
    with db.connect() as c:
        c.execute("UPDATE items SET status = 'done' WHERE id = %s", (scanner.index_one(c, "Movies/Up (2009).mp4"),))
        assert library.next_batch(c) == 1                                     # sorted
        assert library.next_batch(c) == 0 and library._wait_until > time.time()
        assert c.execute("SELECT looked_up FROM library").fetchone()["looked_up"] is None


def test_adding_an_add_on_says_that_the_github_token_is_bad(nas, monkeypatch):
    from onenas import addons, config
    monkeypatch.delenv("ONENAS_ADDONS_SRC")                                   # from the (fake) GitHub, like a NAS
    monkeypatch.setattr(config, "GITHUB_TOKEN", "ghp_abc…")
    # as on a NAS that never had it and hasn't listed the add-ons yet: a test file before this one may have done both
    monkeypatch.setattr(addons, "LOADED", {k: v for k, v in addons.LOADED.items() if k != "household"})
    monkeypatch.setattr(addons, "_catalog", (0.0, [], ""))
    r = nas.post("/api/addons/household")
    assert r.status_code == 502 and "a character in it that can't be in a token" in r.json()["detail"], r.text
    assert "a character in it that can't be in a token" in nas.get("/api/addons").json()["error"]
