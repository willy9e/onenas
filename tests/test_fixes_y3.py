"""Fixes to drives and volumes, the cloud drives, the backups and putting one back: which disk a volume is, who owns what OneNAS
brings onto the NAS, and what the backup service says of itself. Each test failed before its fix."""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from conftest import ROOT, TEST_PASSWORD, add_addons
from test_fixes_x4 import _file as _indexed, _full, _mode, _whose, _write, cl as own  # noqa: F401  (own is a fixture: the owner, on a NAS folder of its own)
from test_backups import SCRIPT as BACKUP, _env as _backup_env
from test_drive_details import drives  # noqa: F401  (a fixture: a hard drive and an SSD in the latest check, and the owner)
from test_fixes_s6b import _index, _restored
from test_fixes_t3 import nas  # noqa: F401  (a fixture: a small database of its own, and the backup script working on it)
from test_fixes_x1 import _cut_short
from test_fixes_x15 import NAS, Rclone, Volume, _choose, _file, _night, cl, there  # noqa: F401  (cl and there are fixtures)

USB = "/volumeUSB1/usbshare"


# ---------------------------------------------------------------- which disk a volume is
def _plugged_in(state, uuid, label="HOLIDAYS", share=False):
    """What the health service notes of the NAS's devices and mounts (health/health.sh, storage()): a stick in the USB socket,
    or a share on another computer that the NAS has mounted there."""
    (state / "storage" / "checked").write_text("2026-12-24T09:00:00Z")
    there = f"45 22 0:55 / {USB} rw - nfs4 192.168.1.5:/export/films rw\n" if share else f"45 22 8:33 / {USB} rw - exfat /dev/sdc1 rw\n"
    (state / "storage" / "mountinfo").write_text("22 1 179:1 / / rw - ext4 /dev/mmcblk0p1 rw\n30 22 8:1 / /volume1 rw - ext4 /dev/sda1 rw\n" + there)
    part = {"name": "sdc1", "kname": "sdc1", "path": "/dev/sdc1", "type": "part", "size": 63999000000, "fstype": "exfat", "label": label, "maj:min": "8:33", "rm": True}
    (state / "storage" / "lsblk.json").write_text(json.dumps({"blockdevices": [] if share else [
        {"name": "sdc", "kname": "sdc", "path": "/dev/sdc", "type": "disk", "size": 64000000000, "tran": "usb", "rm": True, "maj:min": "8:32",
         "children": [{**part, **({"uuid": uuid} if uuid else {})}]}]}))


def _started(state):
    """The updater has started OneNAS with the list as it is."""
    from onenas import db, storage
    with db.connect() as c:
        (state / "drives-applied").write_text(storage._digest(storage.configured(c)))


class Stick(Volume):
    """X15Disk: a stick in the NAS's USB socket, added in Drives & folders as the owner does it, with a film and a photo on it."""

    def __init__(self, cl, monkeypatch):
        from onenas import config
        self.top, self.mounted, real = os.path.join(config.DATA_ROOT, "X15Disk"), True, os.path.ismount
        monkeypatch.setattr(os.path, "ismount", lambda p: self.mounted if str(p) == self.top else real(p))
        r = cl.post("/api/storage/drives", json={"drives": [{"path": USB, "name": "X15Disk"}]})
        assert r.status_code == 200, r.text
        self.comes()


def _stick(cl, monkeypatch, tmp_path, uuid="AAAA-1111"):
    """The stick, which OneNAS has started with and read in, and knows something about."""
    from onenas import db, scanner
    monkeypatch.setenv("NAS_ROOT", "/volume1/data")
    _plugged_in(tmp_path / "state", uuid)
    disk = Stick(cl, monkeypatch)
    _started(tmp_path / "state")
    with db.connect() as c:
        scanner.scan(c)
        c.execute("UPDATE items SET tags = '{holiday}', status = 'done' WHERE path LIKE 'X15Disk/%%'")
    return disk


def _known():
    from onenas import db
    with db.connect() as c:
        return {r["path"]: r["tags"] for r in c.execute("SELECT path, tags FROM items WHERE path LIKE 'X15Disk/%%' ORDER BY path")}


def _deleted():
    from onenas import db
    with db.connect() as c:
        return [r["path"] for r in c.execute("SELECT path FROM file_events WHERE kind = 'deleted' ORDER BY path")]


def _another_stick(disk, tmp_path):
    """The first stick is pulled out and another one is plugged into the same socket: the NAS mounts it at the same place, and
    it's what OneNAS finds there when it next starts."""
    _plugged_in(tmp_path / "state", "BBBB-2222", "WORK")
    shutil.rmtree(disk.top)
    _file("X15Disk/Work/report.docx", "the other stick's")


FIRST = {"X15Disk/Film/a.mkv": ["holiday"], "X15Disk/Photos/b.jpg": ["holiday"]}


def test_another_stick_in_a_drives_socket_isnt_taken_for_it(cl, there, monkeypatch, tmp_path):
    """A drive was known by the place the NAS mounts it at alone, and for USB that's the socket's (/volumeUSB1/usbshare,
    /mnt/@usb/sdc1). Another stick in there at the next start was taken for the first one: the first one's files counted as
    deleted, what OneNAS knew of them was gone when it came back, and its copy off-site went to that night's deleted files."""
    from onenas import changes, db, scanner, storage
    disk = _stick(cl, monkeypatch, tmp_path)
    _choose(cl, "X15/Docs", "X15Disk")
    off_site = ["X15/Docs/a.txt", *sorted(FIRST)]
    assert _known() == FIRST and _night(cl)[0] and there.has() == off_site

    _another_stick(disk, tmp_path)
    with db.connect() as c:
        assert storage.offline(c) == ["X15Disk"]
        scanner.scan(c)
        assert changes.watch(c) is None
    assert _known() == FIRST and _deleted() == []
    went, page = _night(cl)
    assert went and there.has() == off_site and there.has("files:versions") == [] and page["missing"] == ["X15Disk"]
    # Drives & folders says what it is, and goes on sending the list as it was
    page = cl.get("/api/storage").json()
    shown = next(v for v in page["volumes"] if v["path"] == USB)
    assert shown["indexed"] == "added" and shown["other"] is True and "another disk" in shown["how"] and "“X15Disk”" in shown["how"]
    assert page["offline"] == ["X15Disk"] and page["pending"] is False and page["drives"] == [{"path": USB, "name": "X15Disk"}]
    assert cl.post("/api/storage/drives", json={"drives": page["drives"]}).status_code == 200
    with db.connect() as c:
        assert storage.offline(c) == ["X15Disk"]

    # the first stick is back
    _plugged_in(tmp_path / "state", "AAAA-1111")
    disk.comes()
    with db.connect() as c:
        assert storage.offline(c) == []
        scanner.scan(c)
    assert _known() == FIRST and _deleted() == []
    assert "other" not in next(v for v in cl.get("/api/storage").json()["volumes"] if v["path"] == USB)


def test_a_drive_added_before_this_is_known_by_its_disk_once_a_scan_has_read_it(cl, monkeypatch, tmp_path):
    """One that's on the list from an earlier version has no disk written down for it. The first full scan that reads it notes
    the one that's there, and from then on another one in its place isn't taken for it."""
    from onenas import db, scanner, storage
    monkeypatch.setenv("NAS_ROOT", "/volume1/data")
    _plugged_in(tmp_path / "state", "AAAA-1111")
    disk = Volume(monkeypatch, USB)                         # on the list by its place and its name, as before
    with db.connect() as c:
        assert storage.configured(c) == [{"path": USB, "name": "X15Disk"}]
        scanner.scan(c, "X15Disk/Film")                     # a look at one folder says nothing about the whole of it
        assert storage.configured(c) == [{"path": USB, "name": "X15Disk"}]
        scanner.scan(c)
        assert storage.configured(c) == [{"path": USB, "name": "X15Disk", "uuid": "AAAA-1111"}]
        c.execute("UPDATE items SET tags = '{holiday}', status = 'done' WHERE path LIKE 'X15Disk/%%'")
    _another_stick(disk, tmp_path)
    with db.connect() as c:
        scanner.scan(c)
        assert storage.configured(c)[0]["uuid"] == "AAAA-1111"
    assert _known() == FIRST and _deleted() == []


def test_the_other_disk_can_be_taken_for_the_new_one(cl, monkeypatch, tmp_path):
    """The stick was replaced, or formatted anew: the owner says that the disk that's there now is the one to go on with. What
    isn't on it leaves the index, and nobody deleted it: it sets off no alarm."""
    from onenas import changes, config, db, scanner, storage
    disk = _stick(cl, monkeypatch, tmp_path)
    _another_stick(disk, tmp_path)
    _file("X15Disk/Photos/b.jpg", "copied onto the new one")
    said = {"drives": [{"path": USB, "name": "X15Disk", "other": True}]}
    assert cl.post("/api/storage/drives", json=said).status_code == 200
    _started(tmp_path / "state")
    assert json.loads((tmp_path / "state" / "drives.json").read_text())["drives"] == [{"path": USB, "name": "X15Disk"}]
    monkeypatch.setattr(config, "MASS_CHANGE", 1)
    with db.connect() as c:
        assert storage.configured(c) == [{"path": USB, "name": "X15Disk", "uuid": "BBBB-2222"}] and storage.offline(c) == []
        scanner.scan(c)
        assert changes.watch(c) is None
    assert _known() == {"X15Disk/Photos/b.jpg": ["holiday"], "X15Disk/Work/report.docx": []} and _deleted() == []
    page = cl.get("/api/storage").json()
    assert page["offline"] == [] and "other" not in next(v for v in page["volumes"] if v["path"] == USB)
    # said once more with the first one back in, it's that one which is another disk now: nothing is taken for the new one unasked
    _plugged_in(tmp_path / "state", "AAAA-1111")
    assert cl.post("/api/storage/drives", json={"drives": [{"path": USB, "name": "X15Disk"}]}).status_code == 200
    with db.connect() as c:
        assert storage.configured(c)[0]["uuid"] == "BBBB-2222" and storage.offline(c) == ["X15Disk"]


def test_a_backup_doesnt_say_which_disks_the_new_nas_has(cl, monkeypatch, tmp_path):
    """The list of volumes comes along in a backup, with the disks of the NAS it was made on. On the next NAS each of them is
    another disk: a volume whose files had all been brought over was passed by after "They're here", until somebody said in
    Drives & folders that it's the new one."""
    from onenas import db, scanner, storage
    disk = _stick(cl, monkeypatch, tmp_path)

    def they_are_here(**more):
        with db.connect() as c:
            db.set_state(c, "move_waiting", "1")                # as backup.sh leaves a backup that it has put in place
        r = cl.post("/api/move/ready", json=more)
        assert r.status_code == 200, r.text
        with db.connect() as c:
            assert storage.offline(c) == (["X15Disk"] if more else [])
            scanner.scan(c)
            return storage.configured(c), storage.offline(c)
    # the same files, on the new NAS's own disk, and one that was made there
    _plugged_in(tmp_path / "state", "CCCC-3333", "NEW")
    _file("X15Disk/Film/new.mkv", "made on the new NAS")
    assert they_are_here() == ([{"path": USB, "name": "X15Disk", "uuid": "CCCC-3333"}], [])
    assert _known() == {**FIRST, "X15Disk/Film/new.mkv": []} and _deleted() == []
    # Where they aren't on the disk that's there now, it's another one as ever: what OneNAS knows of them stays
    _another_stick(disk, tmp_path)
    assert they_are_here(anyway=True) == ([{"path": USB, "name": "X15Disk", "uuid": "CCCC-3333"}], ["X15Disk"])
    assert _known() == {**FIRST, "X15Disk/Film/new.mkv": []} and _deleted() == []


def test_a_look_from_before_onenas_started_says_nothing_about_its_disks(cl, monkeypatch, tmp_path):
    """OneNAS's containers keep what was mounted when they started, and the health service looks every five minutes: a stick
    that was changed just before a restart, or while the NAS was off, is still the first one by the list from before. Until the
    service has looked again the drive counts as not there yet, and a scan waits a moment for that."""
    from onenas import db, scanner, storage
    disk = _stick(cl, monkeypatch, tmp_path)
    request = tmp_path / "state" / "storage-request"
    shutil.rmtree(disk.top)
    _file("X15Disk/Work/report.docx", "the other stick's")              # it's what OneNAS was started with
    monkeypatch.setattr(storage, "_BORN", time.time() + 5)              # and the list is from before that
    monkeypatch.setattr(storage, "_asked", 0.0)
    with db.connect() as c:
        assert storage.offline(c) == ["X15Disk"] and request.exists()   # it has asked for a look
    page = cl.get("/api/storage").json()
    assert page["pending"] is True and page["offline"] == [] and page["error"] is None
    # the scan waits for the look, which says that it's another one
    slept = []

    def looks(seconds):
        slept.append(seconds)
        monkeypatch.setattr(storage, "_BORN", time.time() - 5)
        _plugged_in(tmp_path / "state", "BBBB-2222", "WORK")
    monkeypatch.setattr(storage.time, "sleep", looks)
    with db.connect() as c:
        scanner.scan(c)
        assert slept and storage.offline(c) == ["X15Disk"]
    assert _known() == FIRST and _deleted() == []
    page = cl.get("/api/storage").json()
    assert page["pending"] is False and page["offline"] == ["X15Disk"]


def test_without_the_health_service_a_drive_goes_by_its_place_as_before(cl, monkeypatch, tmp_path):
    """It's stopped, or was never added: no look comes however long OneNAS waits. A drive must not stay "not connected" for that."""
    from onenas import db, storage
    _stick(cl, monkeypatch, tmp_path)
    monkeypatch.setattr(storage, "_BORN", time.time() + 5)
    monkeypatch.setattr(storage, "_asked", 0.0)
    monkeypatch.setattr(storage.time, "sleep", lambda seconds: None)
    with db.connect() as c:
        storage.wait_for_look(c)
        assert storage.offline(c) == ["X15Disk"]                        # a scan that waited in vain reads the rest, and leaves it
        monkeypatch.setattr(storage, "_asked", time.monotonic() - storage.LOOK_WAIT - 1)
        assert storage.offline(c) == []
    page = cl.get("/api/storage").json()
    assert page["pending"] is False and page["offline"] == []


def test_a_health_service_thats_busy_isnt_one_that_isnt_there(cl, monkeypatch, tmp_path):
    """Every hour it reads the drives' SMART data, which takes minutes when they have to wake up, and looks at what's mounted
    where after that. When it hadn't looked within three minutes, a drive went by its place again, whatever disk was in it."""
    from onenas import db, storage
    _stick(cl, monkeypatch, tmp_path)
    alive = tmp_path / "state" / "health-alive"
    alive.write_text(str(int(time.time())))
    monkeypatch.setattr(storage, "_BORN", time.time() + 5)

    def away(asked, said):
        """The drives that aren't there, for a OneNAS that asked for a look that long ago, when the service last said that it's there this long ago."""
        monkeypatch.setattr(storage, "_asked", time.monotonic() - asked)
        os.utime(alive, (time.time() - said,) * 2)
        with db.connect() as c:
            return storage.offline(c)
    assert away(storage.LOOK_WAIT + 1, 240) == ["X15Disk"]
    assert away(storage.LOOK_WAIT + 1, storage.LOOK_MOST + 1) == []         # it's stopped
    assert away(storage.LOOK_MOST + 1, 5) == []                             # it never manages to look: not for good
    # and the inbox's container can't see any of this, so it has nothing to wait for
    monkeypatch.setattr(storage, "STATE_DIR", str(tmp_path / "none"))
    assert away(1, 5) == []


def _only_read(m, state):
    """What the worker can do with this folder (docker-compose.yml): look."""
    import errno
    from onenas import storage

    def opens(file, mode="r", *more, **opts):
        if mode != "r" and str(file).startswith(str(state)):
            raise OSError(errno.EROFS, os.strerror(errno.EROFS), str(file))
        return open(file, mode, *more, **opts)
    m.setattr(storage, "open", opens, raising=False)


def test_a_scan_has_the_web_app_ask_for_the_look(cl, monkeypatch, tmp_path):
    """Scans are the worker's, and it can only read the folder where a look is asked for. So none came, but for the health
    service's own every five minutes: the first scan after a start waited for it, and passed the drives by till the next hour's."""
    import inspect
    from onenas import api, db, scanner, storage
    state = tmp_path / "state"
    pass_on = getattr(storage, "pass_on", lambda: None)
    _stick(cl, monkeypatch, tmp_path)
    _file("X15Disk/Photos/new.jpg", "put on it while the NAS was off")
    monkeypatch.setattr(storage, "_BORN", time.time() + 5)
    monkeypatch.setattr(storage, "_asked", 0.0)
    slept = []

    def meanwhile(seconds):
        slept.append(seconds)
        monkeypatch.setattr(storage, "open", open, raising=False)           # the web app's turn: it can write there
        pass_on()
        if (state / "storage-request").exists():                            # and the health service's
            (state / "storage-request").unlink()
            monkeypatch.setattr(storage, "_BORN", time.time() - 5)
            _plugged_in(state, "AAAA-1111")
        _only_read(monkeypatch, state)
    _only_read(monkeypatch, state)
    monkeypatch.setattr(storage.time, "sleep", meanwhile)
    with db.connect() as c:
        scanner.scan(c)
        assert db.get_state(c, "scan_requested") != "1"
    assert slept == [2] and _known() == {**FIRST, "X15Disk/Photos/new.jpg": []}
    # it's asked for once, by whoever wanted it
    monkeypatch.setattr(storage, "open", open, raising=False)
    pass_on()
    assert not (state / "storage-request").exists()
    assert "tasks.OFTEN.append(storage.pass_on)" in inspect.getsource(api.lifespan)         # what it does every few seconds


def test_a_scan_comes_again_for_the_drives_it_passed_by(cl, monkeypatch, tmp_path):
    """When the look takes longer than a scan waits for it: the drives are left alone, and read as soon as it's there."""
    from onenas import db, scanner, storage
    _stick(cl, monkeypatch, tmp_path)
    _file("X15Disk/Photos/new.jpg", "put on it while the NAS was off")
    monkeypatch.setattr(storage, "_BORN", time.time() + 5)
    monkeypatch.setattr(storage, "_asked", 0.0)
    monkeypatch.setattr(storage.time, "sleep", lambda seconds: None)
    asked = lambda c: db.get_state(c, "scan_requested")
    with db.connect() as c:
        db.set_state(c, "scan_requested", "0")
        scanner.scan(c)
        assert _known() == FIRST and asked(c) == "1"
        db.set_state(c, "scan_requested", "0")                  # the worker starts it, and by now it's known
        monkeypatch.setattr(storage, "_BORN", time.time() - 5)
        _plugged_in(tmp_path / "state", "AAAA-1111")
        scanner.scan(c)
        assert _known() == {**FIRST, "X15Disk/Photos/new.jpg": []} and asked(c) == "0"


def _has_mounted(monkeypatch, tmp_path, number):
    """What OneNAS's own container was started with, by its list of mounts."""
    from onenas import config, storage
    (tmp_path / "mountinfo").write_text(f"650 600 0:52 / / rw - overlay overlay rw\n700 650 8:1 /data {os.path.realpath(config.DATA_ROOT)} rw - ext4 /dev/sda1 rw\n"
                                        f"701 700 {number} / {os.path.realpath(config.DATA_ROOT)}/X15Disk rw - exfat /dev/sdc1 rw\n")
    monkeypatch.setattr(storage, "MOUNTS", str(tmp_path / "mountinfo"))


def test_a_stick_that_was_put_back_isnt_there_until_onenas_starts_again(cl, monkeypatch, tmp_path):
    """OneNAS keeps what was mounted when it was started. With another stick in the socket then, and the first one back in it
    since, the NAS says that all is as it was, and what OneNAS has there is still the other one: a scan read that, and took
    every file of the first one for deleted."""
    from onenas import db, scanner, storage
    state = tmp_path / "state"
    disk = _stick(cl, monkeypatch, tmp_path)
    _another_stick(disk, tmp_path)
    _has_mounted(monkeypatch, tmp_path, "8:33")
    away = lambda: cl.get("/api/storage").json()["offline"]
    assert away() == ["X15Disk"]

    def back(number, device):
        """The first stick is in the socket, and the NAS has it as this device now."""
        _plugged_in(state, "AAAA-1111")
        for name in ("mountinfo", "lsblk.json"):
            f = state / "storage" / name
            f.write_text(f.read_text().replace("8:33", number).replace("sdc", device))
    back("8:49", "sdd")                             # as long as OneNAS has the other one mounted, its number isn't given to another
    with db.connect() as c:
        scanner.scan(c)
        assert storage.offline(c) == ["X15Disk"]
    assert _known() == FIRST and _deleted() == [] and away() == ["X15Disk"]
    v = _volume(cl, USB)
    assert "other" not in v and v["how"] == ("Indexed as the folder “X15Disk”. It was connected after OneNAS had started, and OneNAS sees it when it's started again: "
                                             "Settings → Updates → Restart OneNAS")
    # one that has no disk written down yet doesn't get this one's either: it isn't the one that was read
    with db.connect() as c:
        was = db.get_state(c, "drives")
        db.set_state(c, "drives", json.dumps([{"path": USB, "name": "X15Disk"}]))
        storage.read_in(c, [])
        assert storage.configured(c) == [{"path": USB, "name": "X15Disk"}]
        db.set_state(c, "drives", was)
    # it has started again
    _has_mounted(monkeypatch, tmp_path, "8:49")
    disk.comes()
    with db.connect() as c:
        scanner.scan(c)
    assert away() == [] and _known() == FIRST and _deleted() == [] and _volume(cl, USB)["how"] == "Indexed as the folder “X15Disk”"
    # a NAS that lets go of a drive nobody uses, till somebody asks for it: OneNAS has it all the same
    f = state / "storage" / "mountinfo"
    f.write_text(f.read_text().replace(f"8:49 / {USB} rw - exfat /dev/sdd1 rw", f"0:60 / {USB} rw - autofs systemd-1 rw"))
    assert "autofs" in f.read_text() and away() == []


def test_the_new_disk_is_mounted_when_its_said_to_be_the_one(cl, monkeypatch, tmp_path):
    """The stick was changed for another one while OneNAS was running. "It's the new one" left the list as it was, so Docker had
    nothing to do: the page said "Drives are ready" at once, and the drive stayed "not connected"."""
    from test_fixes_x12 import _Box
    state, box = tmp_path / "state", _Box(tmp_path / "box")
    pending = lambda: cl.get("/api/storage").json()["pending"]

    def updater():
        """The updater's turn: how it has Docker start OneNAS."""
        box.turn(ST=str(state))
        did = [x for x in (state / "docker.log").read_text().splitlines() if x.startswith("compose up ")]
        (state / "docker.log").unlink()
        return did
    try:
        disk = _stick(cl, monkeypatch, tmp_path)
        assert updater() == ["compose up -d --no-deps web worker intake"] and not pending()
        _another_stick(disk, tmp_path)
        assert cl.post("/api/storage/drives", json={"drives": [{"path": USB, "name": "X15Disk", "other": True}]}).status_code == 200
        assert pending()
        assert updater() == ["compose up -d --no-deps --force-recreate web worker intake"] and not pending()
        # the same list once more, with nothing new about it
        assert cl.post("/api/storage/drives", json={"drives": [{"path": USB, "name": "X15Disk"}]}).status_code == 200 and not pending()
        assert updater() == ["compose up -d --no-deps web worker intake"] and not pending()
    finally:
        box.sock.close()


def test_a_stick_plugged_in_later_is_read_on_a_nas_without_an_lsblk(tmp_path):
    """Synology has none, and the health service's own goes by its container's /dev, which has the devices there were when that
    was started: which filesystem is on a stick that was plugged in since was never known, so the drive went by its place."""
    st, bin_, sys_, dev = (tmp_path / d for d in ("st", "bin", "sys", "dev"))
    for d in (st, bin_, dev):
        d.mkdir()
    for name, number in (("sda", "8:0"), ("sdb1", "8:17"), ("sdc1", "65:33")):
        (sys_ / "class" / "block" / name).mkdir(parents=True)
        (sys_ / "class" / "block" / name / "dev").write_text(number + "\n")
    (dev / "sda").write_text("8:0")                              # there since the start, as is what sdb1 was then: another device
    (dev / "sdb1").write_text("8:21")
    for name, does in (("nsenter", f"[ -f {st}/its-own ] && echo '{{\"blockdevices\": [{{\"name\": \"sda\"}}]}}'"),
                       ("lsblk", "echo '{\"blockdevices\": [{\"name\": \"sda\"}]}'"), ("smartctl", "exit 0"),
                       ("mknod", f'[ "$2" = b ] && printf "%x:%x" "$3" "$4" > "$1"; echo "$*" >> {st}/made'),
                       ("stat", f'[ "$1 $2" = "-c %t:%T" ] && [ -f "$3" ] && cat "$3"')):
        (bin_ / name).write_text(f"#!/bin/sh\n{does}\n")
        (bin_ / name).chmod(0o755)

    def looks():
        (st / "storage-request").write_text("")
        subprocess.run(["sh", os.path.join(ROOT, "health", "health.sh")], check=True, timeout=30, capture_output=True,
                       env={**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "ST": str(st), "SYS": str(sys_), "DEV": str(dev), "ONCE": "1"})
        made = (st / "made").read_text().splitlines() if (st / "made").exists() else []
        (st / "made").unlink(missing_ok=True)
        return (st / "storage" / "lsblk-from").read_text().strip(), made
    (st / "its-own").write_text("")
    assert looks() == ("nas", [])                                # a NAS that has its own says it all by itself
    (st / "its-own").unlink()
    assert looks() == ("outside", [f"{dev}/sdb1 b 8 17", f"{dev}/sdc1 b 65 33"])
    assert looks() == ("outside", [])                            # and they're there from then on
    assert [(dev / n).read_text() for n in ("sda", "sdb1", "sdc1")] == ["8:0", "8:11", "41:21"]


@pytest.mark.parametrize("share", [True, False])
def test_a_drive_without_a_uuid_goes_by_its_place_too(cl, monkeypatch, tmp_path, share):
    """A share on another computer has none, and the health service can't always read a disk's."""
    from onenas import db, scanner, storage
    monkeypatch.setenv("NAS_ROOT", "/volume1/data")
    _plugged_in(tmp_path / "state", "", share=share)
    if share:           # it's on no list of devices, so it isn't offered: it's on the list from before
        Volume(monkeypatch, USB)
        _started(tmp_path / "state")
    else:
        _stick(cl, monkeypatch, tmp_path, uuid="")
    with db.connect() as c:
        scanner.scan(c)
        assert storage.configured(c) == [{"path": USB, "name": "X15Disk"}] and storage.offline(c) == []
    page = cl.get("/api/storage").json()
    assert page["pending"] is False and page["offline"] == [] and not any(v.get("other") for v in page["volumes"])


def test_the_health_service_looks_at_the_drives_as_soon_as_its_asked(tmp_path):
    """It slept for half a minute between two looks whatever was asked of it meanwhile, and read every drive's SMART data
    before it looked at what's mounted where: that takes minutes when the NAS comes on with sleeping drives."""
    import signal
    import subprocess
    from conftest import ROOT
    st, bin_ = tmp_path / "st", tmp_path / "bin"
    (st / "storage").mkdir(parents=True)
    bin_.mkdir()
    (st / "storage" / "at").write_text(str(int(time.time())))          # the storage has just been read; the drives' health is due
    for name, does in (("smartctl", f'[ -f {st}/storage/checked ] || echo early >> {st}/order; exit 0'), ("lsblk", "echo '{\"blockdevices\": [{\"name\": \"sda\"}]}'"),
                       ("nsenter", "exit 1"), ("sleep", f'touch {st}/asleep; exec /bin/sleep $(awk "BEGIN {{ print $1 / 2 }}")')):       # twice as fast
        (bin_ / name).write_text(f"#!/bin/sh\n{does}\n")
        (bin_ / name).chmod(0o755)

    def looked():
        try:
            return (st / "storage" / "checked").stat().st_mtime_ns
        except OSError:
            return None                  # the folder is being swapped for the new one
    (st / "storage-request").write_text("")
    p = subprocess.Popen(["sh", os.path.join(ROOT, "health", "health.sh")], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         env={**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "ST": str(st)})
    try:
        _wait(lambda: (st / "asleep").exists(), "the health service never got through its first turn")
        assert not (st / "order").exists(), "the drives' SMART data was read before the look at what's mounted where"
        first = looked()
        assert first
        (st / "storage-request").write_text("")
        _wait(lambda: looked() not in (None, first), "a look that was asked for hadn't come after 10 seconds, of the 15 it sleeps here", 10)
    finally:
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()


def _wait(done, why, seconds=20.0):
    until = time.time() + seconds
    while not done():
        assert time.time() < until, why
        time.sleep(0.05)


# ---------------------------------------------------------------- a disk that's inside the main folder too
def _mounts(state, *more):
    """The NAS's own list of what's mounted where: its system, /volume1 with the main folder on it, and these besides."""
    (state / "storage" / "checked").write_text("2026-12-24T09:00:00Z")
    (state / "storage" / "mountinfo").write_text("22 1 179:1 / / rw - ext4 /dev/mmcblk0p1 rw\n30 22 8:1 / /volume1 rw - ext4 /dev/sda1 rw\n" + "".join(f"{m}\n" for m in more))


def _volume(cl, path):
    return next(v for v in cl.get("/api/storage").json()["volumes"] if v["path"] == path)


def test_a_disk_thats_inside_the_main_folder_too_isnt_offered_a_second_time(cl, monkeypatch, tmp_path):
    """A disk the NAS has mounted twice, on its own and somewhere inside the main folder, was offered as "Not indexed". Ticked,
    every file on it was in OneNAS twice: under the main folder's place for it, and under the volume's name."""
    from onenas import config, db, storage
    monkeypatch.setenv("NAS_ROOT", "/volume1/data")
    state = tmp_path / "state"
    _mounts(state, "40 22 8:17 / /volume2 rw - ext4 /dev/sdb1 rw", "41 30 8:17 / /volume1/data/media rw - ext4 /dev/sdb1 rw",
            # one that shows more of its disk in the main folder than on its own: it's in there all the same
            "50 22 8:33 /@a/b /volume4 rw - btrfs /dev/sdc1 rw", "51 30 8:33 /@a /volume1/data/all rw - btrfs /dev/sdc1 rw",
            # and one with only a part of it in the main folder: the rest of it is nowhere else
            "60 22 8:49 / /volume5 rw - ext4 /dev/sdd1 rw", "61 30 8:49 /films /volume1/data/films rw - ext4 /dev/sdd1 rw")
    v = _volume(cl, "/volume2")
    assert (v["indexed"], v["rel"], v["also"]) == ("inside", "media", ["/volume1/data/media"]), v
    assert v["how"] == "Inside the main folder already, as media" and not v["system"]
    assert (_volume(cl, "/volume4")["indexed"], _volume(cl, "/volume4")["rel"]) == ("inside", "all/b")
    assert (_volume(cl, "/volume5")["indexed"], _volume(cl, "/volume5")["how"]) == ("no", "Not indexed")
    # and a page that asks for it all the same is told why not
    r = cl.post("/api/storage/drives", json={"drives": [{"path": "/volume2", "name": "Y3Vol"}]})
    assert r.status_code == 400 and r.json()["detail"] == ("/volume2 is inside the main folder already, as media, so its files are indexed there. "
                                                           "Adding it would put each of them in OneNAS twice"), r.text
    with db.connect() as c:
        assert storage.configured(c) == [] and not (state / "drives-request").exists()
    try:
        assert cl.post("/api/storage/drives", json={"drives": [{"path": "/volume5", "name": "Y3Part"}]}).status_code == 200
        # One that was added before this: it stays on the list, or nothing on it could be changed any more (the pages send the
        # list whole). Where OneNAS sees the two as one folder, the page says what's up, and how to have the files once.
        with db.connect() as c:
            db.set_state(c, "drives", json.dumps([{"path": "/volume2", "name": "Y3Vol"}]))
        os.makedirs(f"{NAS}/Y3Vol")
        v = _volume(cl, "/volume2")
        assert (v["indexed"], v["rel"], v["how"]) == ("added", "Y3Vol", "Indexed as the folder “Y3Vol”"), v      # no folder media that OneNAS can see
        os.makedirs(f"{NAS}/media")
        assert _volume(cl, "/volume2")["how"] == "Indexed as the folder “Y3Vol”"                                # and one that's another folder
        os.rmdir(f"{NAS}/media")
        os.symlink(f"{NAS}/Y3Vol", f"{NAS}/media")              # the same folder by two names, as a disk mounted twice is
        v = _volume(cl, "/volume2")
        assert v["indexed"] == "added" and v["how"] == ("Indexed as the folder “Y3Vol”. It's inside the main folder too, as media, so every file on it is in OneNAS "
                                                        "twice. To have them once, untick it here, or leave media out"), v
        monkeypatch.setattr(config, "EXCLUDE_FOLDERS", ["media"])
        assert _volume(cl, "/volume2")["how"] == "Indexed as the folder “Y3Vol”"
        assert cl.post("/api/storage/drives", json={"drives": [{"path": "/volume2", "name": "Y3Vol"}]}).status_code == 200
        assert cl.post("/api/storage/drives", json={"drives": []}).status_code == 200
        assert _volume(cl, "/volume2")["indexed"] == "no"       # media is still left out, so it's indexed nowhere now
        monkeypatch.setattr(config, "EXCLUDE_FOLDERS", [])
        assert _volume(cl, "/volume2")["indexed"] == "inside"
    finally:
        for d in ("media", "Y3Vol", "Y3Part"):
            os.unlink(f"{NAS}/{d}") if os.path.islink(f"{NAS}/{d}") else shutil.rmtree(f"{NAS}/{d}", ignore_errors=True)


@pytest.mark.parametrize("place, left_out", [("media", ["media"]), ("Disks/two", ["Disks"]), ("@disks/two", []), ("Disks/#recycle", [])])
def test_a_disk_thats_in_the_main_folder_where_onenas_doesnt_look_can_be_added(cl, monkeypatch, tmp_path, place, left_out):
    """Its place in the main folder is left out in Settings, which is how the page says to have the files once, or it's one that
    scans never go into. It was refused all the same, as "its files are indexed there": then they were indexed nowhere."""
    from onenas import config
    monkeypatch.setenv("NAS_ROOT", "/volume1/data")
    _mounts(tmp_path / "state", "40 22 8:17 / /volume2 rw - ext4 /dev/sdb1 rw", f"41 30 8:17 / /volume1/data/{place} rw - ext4 /dev/sdb1 rw")
    monkeypatch.setattr(config, "EXCLUDE_FOLDERS", left_out)
    v = _volume(cl, "/volume2")
    assert (v["indexed"], v["rel"], v["name"]) == ("no", None, "Volume2"), v
    assert v["how"] == f"Not indexed. It's inside the main folder too, as {place}, where OneNAS doesn't look"
    try:
        assert cl.post("/api/storage/drives", json={"drives": [{"path": "/volume2", "name": "Y3Vol"}]}).status_code == 200
        assert _volume(cl, "/volume2")["how"] == "Indexed as the folder “Y3Vol”"
        monkeypatch.setattr(config, "EXCLUDE_FOLDERS", ["other", f"{place}/films"])          # and only a part of it left out doesn't count
        assert _volume(cl, "/volume2")["indexed"] == "added" and cl.post("/api/storage/drives", json={"drives": []}).status_code == 200
        assert _volume(cl, "/volume2")["indexed"] == ("inside" if left_out else "no")
    finally:
        shutil.rmtree(f"{NAS}/Y3Vol", ignore_errors=True)


def test_the_main_folder_inside_a_volume_is_still_that(cl, monkeypatch, tmp_path):
    """The other way round is as it was: on a UGREEN /home is a part of /volume2, which can be added, without that part."""
    monkeypatch.setenv("NAS_ROOT", "/home/me")
    (tmp_path / "state" / "storage" / "checked").write_text("2026-12-24T09:00:00Z")
    (tmp_path / "state" / "storage" / "mountinfo").write_text("22 1 179:1 / / rw - ext4 /dev/mmcblk0p1 rw\n40 22 0:40 / /volume2 rw - btrfs /dev/sdb1 rw\n"
                                                              "41 22 0:41 /@home /home rw - btrfs /dev/sdb1 rw\n")
    v = _volume(cl, "/volume2")
    assert (v["indexed"], v["main_inside"], v["rel"]) == ("no", "@home/me", None), v
    assert v["how"] == "Not indexed. The main folder is inside it (@home/me); that part isn't indexed twice"


# ---------------------------------------------------------------- a choice of volumes that was cut short
def _starts():
    """OneNAS's web app starts: what it does about the volumes beside that (storage.start), to the end."""
    import threading
    from onenas import storage
    storage.start()
    for t in threading.enumerate():
        if t.name == "volumes":
            t.join(10)


@pytest.mark.parametrize("waiting", [False, True])
def test_a_choice_of_volumes_cut_short_by_a_restart_is_applied_after_it(cl, monkeypatch, tmp_path, waiting):
    """An update, say, stopped OneNAS in the minutes it takes to forget a big volume's files. The new list was saved, and nobody
    asked the updater for it: the page said that it was being applied, until the button was pressed again. (waiting: that restart
    was for the choice before, which had been made a moment ago.)"""
    from onenas import storage
    state = tmp_path / "state"
    asked, page = (state / "drives-request").exists, lambda: cl.get("/api/storage").json()
    _stick(cl, monkeypatch, tmp_path)
    if not waiting:
        os.unlink(state / "drives-request")                 # the updater has done that one

    def stopped(*a):
        raise ConnectionAbortedError("OneNAS is stopped")
    with monkeypatch.context() as m:                        # in the middle of it, so what comes after doesn't happen either
        m.setattr(storage, "forget", stopped)
        m.setattr(storage, "request_apply", lambda drives: None)
        with pytest.raises(ConnectionAbortedError):
            cl.post("/api/storage/drives", json={"drives": []})
    assert page()["drives"] == [] and page()["pending"] is True and asked() is waiting
    _starts()
    assert asked() and json.loads((state / "drives.json").read_text())["drives"] == []
    os.unlink(state / "drives-request")                     # the updater is at it: it starts OneNAS with the new list, and writes that down
    _starts()
    assert not asked()
    _started(state)
    _starts()
    assert not asked() and page()["pending"] is False


def test_the_new_disk_is_mounted_also_when_a_restart_cut_the_choice_short(cl, monkeypatch, tmp_path):
    """"It's the new one", with another volume taken off in the same go: the places are the ones OneNAS was started with, so once
    it was asked for after all, Docker left the containers as they are, and a scan went on reading the disk from before."""
    from onenas import db, storage
    state = tmp_path / "state"
    disk = _stick(cl, monkeypatch, tmp_path)
    with db.connect() as c:
        db.set_state(c, "drives", json.dumps([*storage.configured(c), {"path": "/volume9", "name": "Vol9"}]))
    os.unlink(state / "drives-request")
    _started(state)
    _another_stick(disk, tmp_path)

    def stopped(*a):                                        # what's on the disk by then is what the next start finds
        shutil.copytree(state, tmp_path / "then")
        raise ConnectionAbortedError("OneNAS is stopped")
    with monkeypatch.context() as m:
        m.setattr(storage, "forget", stopped)
        with pytest.raises(ConnectionAbortedError):
            cl.post("/api/storage/drives", json={"drives": [{"path": USB, "name": "X15Disk", "other": True}]})
    shutil.rmtree(state)
    shutil.copytree(tmp_path / "then", state)
    assert cl.get("/api/storage").json()["pending"] is True
    _starts()
    assert [d["name"] for d in json.loads((state / "drives.json").read_text())["drives"]] == ["X15Disk"] and (state / "drives-request").exists()
    assert not (state / "drives-applied").exists()          # by which the updater makes the containers anew (updater.sh, drives_apply)


def test_a_start_asks_for_no_volumes_that_nobody_chose_or_docker_refused(cl, monkeypatch, tmp_path):
    from onenas import db
    state = tmp_path / "state"
    asked, page = (state / "drives-request").exists, lambda: cl.get("/api/storage").json()
    _starts()
    assert not asked() and not (state / "drives.json").exists()
    # Docker refuses a choice, and OneNAS is started again with what it had: the same list would be refused over and over
    monkeypatch.setenv("NAS_ROOT", "/volume1/data")
    _plugged_in(state, "AAAA-1111")
    Stick(cl, monkeypatch)
    os.unlink(state / "drives-request")
    refused = f"Error response from daemon: error while creating mount source path '{USB}'"
    (state / "drives-error").write_text(refused)
    _starts()
    assert not asked() and (page()["pending"], page()["error"]) == (True, refused)
    # A backup that was put back has the list of its day. Without a volume that's mounted, and read in as a folder like any
    # other since, a restart would take that folder away, and its files would count as deleted: that's for somebody to choose
    os.unlink(state / "drives-error")
    _started(state)
    with db.connect() as c:
        db.set_state(c, "drives", "[]")
    _starts()
    assert not asked()


# ---------------------------------------------------------------- which drive is testing itself
def _testing(cl):
    """Whether the page of each drive says that its self-test is running: the hard drive's, the SSD's."""
    return tuple(cl.get(f"/api/drives/{key}").json()["test_running"] for key in ("Z5ABC167T", "AD1103"))


def test_another_drives_self_test_isnt_said_of_this_one(drives):  # noqa: F811
    """One "a self-test is running" stood for all drives: for the three minutes one of them tested itself, every other
    drive's page said "Testing…" too, with its button off."""
    cl, st = drives
    assert _testing(cl) == (False, False)
    assert cl.post("/api/drives/Z5ABC167T/test").json() == {"ok": True}
    assert _testing(cl) == (True, False)                    # its request is waiting
    # the health service takes it, starts the test and says which drive it's on (health.sh)
    now = int(time.time())
    (st / "health-test").unlink()
    (st / "smart" / "test-until").write_text(f"{now + 180}\n")
    (st / "smart" / "test-on").write_text(f"{now + 180} /dev/sda sat\n")
    assert _testing(cl) == (True, False)
    # so the other drive's can be asked for meanwhile, and each is "testing" until its own is done
    assert cl.post("/api/drives/AD1103/test").json() == {"ok": True}
    assert _testing(cl) == (True, True)
    (st / "health-test").unlink()
    (st / "smart" / "test-until").write_text(f"{now + 240}\n")
    (st / "smart" / "test-on").write_text(f"{now + 180} /dev/sda sat\n{now + 240} /dev/nvme0 nvme\n")
    assert _testing(cl) == (True, True)
    (st / "smart" / "test-on").write_text(f"{now - 1} /dev/sda sat\n{now + 240} /dev/nvme0 nvme\nnot a line of it\n\n")
    assert _testing(cl) == (False, True)
    (st / "smart" / "test-until").unlink()                  # all done: the health service clears both away
    (st / "smart" / "test-on").unlink()
    assert _testing(cl) == (False, False)


def test_with_an_older_health_service_a_drive_goes_by_what_onenas_asked_for(drives, monkeypatch):  # noqa: F811
    """One that writes down the time only, and not which drive: OneNAS knows what it asked for itself since it started."""
    from onenas import health
    cl, st = drives
    monkeypatch.setattr(health, "_asked", {}, raising=False)
    (st / "smart" / "test-until").write_text(str(int(time.time()) + 180))      # asked for before OneNAS was started
    assert _testing(cl) == (True, True)                     # whose it is can't be told: both, as it was
    (st / "smart" / "test-until").write_text(str(int(time.time()) - 1))
    assert _testing(cl) == (False, False)
    assert cl.post("/api/drives/Z5ABC167T/test").json() == {"ok": True}
    (st / "health-test").unlink()
    (st / "smart" / "test-until").write_text(str(int(time.time()) + 180))
    assert _testing(cl) == (True, False)


def test_the_health_service_says_which_drive_a_self_test_is_on(tmp_path):
    from conftest import ROOT
    st, bin_ = tmp_path / "st", tmp_path / "bin"
    (st / "storage").mkdir(parents=True)
    (st / "smart").mkdir()
    bin_.mkdir()
    (bin_ / "smartctl").write_text(f'#!/bin/sh\necho "$*" >> {st}/asked\n')
    (bin_ / "smartctl").chmod(0o755)

    def turn(ask=None):
        """One turn of health.sh, the drives and the storage just read. What it has noted of the self-tests then."""
        for at in ("smart/checked-at", "storage/at"):
            (st / at).write_text(str(int(time.time())))
        (st / "health-request").unlink(missing_ok=True)
        if ask:
            (st / "health-test").write_text(ask)
        subprocess.run(["sh", os.path.join(ROOT, "health", "health.sh")], env={**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "ST": str(st), "ONCE": "1"},
                       check=True, timeout=30, capture_output=True)
        read = lambda name: (st / "smart" / name).read_text().split() if (st / "smart" / name).exists() else None
        return read("test-until"), read("test-on")
    until, on = turn("/dev/sda sat\n")
    assert len(until) == 1 and on == [until[0], "/dev/sda", "sat"] and time.time() + 170 < int(until[0]) <= time.time() + 181
    time.sleep(1.1)
    later, on = turn("/dev/nvme0 nvme\n")                    # a second drive's, while the first one's runs
    assert int(later[0]) > int(until[0]) and on == [until[0], "/dev/sda", "sat", later[0], "/dev/nvme0", "nvme"]
    again, on = turn("/dev/sda sat\n")                       # asked again: still one line for it, with its new time
    assert on == [later[0], "/dev/nvme0", "nvme", again[0], "/dev/sda", "sat"]
    assert (st / "asked").read_text().splitlines() == ["-t short -d sat /dev/sda", "-t short -d nvme /dev/nvme0", "-t short -d sat /dev/sda"]
    # when the last of them is done both notes go, and the drives are read again for the results
    (st / "smart" / "test-until").write_text(str(int(time.time()) - 1))
    assert turn() == (None, None) and (st / "health-request").exists()


def test_a_self_test_is_said_of_one_drive_behind_a_controller_too(drives):  # noqa: F811
    """Drives on a RAID controller are all reached by one device, and only their type tells them apart: while one of them
    tested itself, each of them was said to."""
    from conftest import ROOT
    cl, st = drives
    for n in (8, 9):
        (st / "smart" / f"{n}.json").write_text(json.dumps({
            "device": {"name": "/dev/bus/0", "type": f"megaraid,{n}", "protocol": "SCSI"}, "model_name": "SEAGATE ST4000NM0023",
            "serial_number": f"SAS{n}", "smart_status": {"passed": True}, "temperature": {"current": 31}}))
    (st / "bin").mkdir()
    (st / "bin" / "smartctl").write_text(f'#!/bin/sh\necho "$*" >> {st}/asked\n')
    (st / "bin" / "smartctl").chmod(0o755)
    (st / "storage").mkdir()

    def said():
        return tuple(cl.get(f"/api/drives/SAS{n}").json()["test_running"] for n in (8, 9))

    def taken():
        for name in ("smart/checked-at", "storage/at"):       # the drives and the storage have just been read
            (st / name).write_text(str(int(time.time())))
        subprocess.run(["sh", os.path.join(ROOT, "health", "health.sh")], env={**os.environ, "PATH": f"{st}/bin:{os.environ['PATH']}", "ST": str(st), "ONCE": "1"},
                       check=True, timeout=30, capture_output=True)
    assert cl.post("/api/drives/SAS8/test").json() == {"ok": True}
    assert said() == (True, False)                            # while it waits
    taken()
    assert said() == (True, False)                            # and while it runs
    assert cl.post("/api/drives/SAS9/test").json() == {"ok": True}
    taken()
    assert said() == (True, True)
    assert (st / "asked").read_text().splitlines() == ["-t short -d megaraid,8 /dev/bus/0", "-t short -d megaraid,9 /dev/bus/0"]


# ---------------------------------------------------------------- whose it is, what another program brings onto the NAS
TOKEN = json.dumps({"access_token": "a made-up token", "refresh_token": "r"})


def _copied(monkeypatch, brings):
    """A copy of the cloud drives, with a stand-in for rclone: `brings` is given the folder it copies into, and makes there what
    the copy brings. Like rclone it makes it as the user OneNAS runs as, with that user's rights."""
    from onenas import cloud, db

    def rclone(args, conf, timeout):
        brings(args[2])
        return subprocess.CompletedProcess(args, 0, "", "")
    monkeypatch.setattr(cloud, "_rclone", rclone)
    with db.connect() as c:
        cloud.sync_all(c)


def _put(folder, rel, body=b"x"):
    os.makedirs(os.path.dirname(os.path.join(folder, rel)), exist_ok=True)
    with open(os.path.join(folder, rel), "wb") as f:
        f.write(body)


def _rights(*rels):
    return [oct(_mode(rel)) for rel in rels]


@pytest.mark.parametrize("root", [True, False])
def test_what_a_cloud_drive_brings_belongs_to_who_its_folder_does(own, monkeypatch, root):
    """rclone makes folders and files as the user OneNAS runs as, root on most, and for that one alone to change. What came from
    a cloud drive could be opened over the NAS's own file sharing, and not changed, renamed or deleted; the drive's folder was
    made that way too."""
    os.makedirs(_full("Shared"))
    os.chmod(_full("Shared"), 0o770)                          # the family's share: its members may change what's in it
    assert own.post("/api/cloud", json={"name": "GDrive", "type": "drive", "token": TOKEN, "dest": "Shared/GDrive"}).status_code == 200
    given, share = _whose(monkeypatch, refused=not root), os.stat(_full("Shared"))
    theirs = (share.st_uid, share.st_gid)
    _copied(monkeypatch, lambda dest: [_put(dest, f"Trip/{name}") for name in ("a.jpg", "b.jpg")])
    made = ["Shared/GDrive", "Shared/GDrive/Trip", "Shared/GDrive/Trip/a.jpg", "Shared/GDrive/Trip/b.jpg"]
    assert given == dict.fromkeys(made, theirs) and _rights(*made) == ["0o770", "0o770", "0o660", "0o660"]

    # the next copy: what was there before it stays whose it is, and as it has been set since
    os.chmod(_full("Shared/GDrive/Trip"), 0o750)
    os.chmod(_full("Shared/GDrive/Trip/b.jpg"), 0o600)
    _write("Shared/GDrive/Trip/mine.txt")                     # somebody's own, put there from their computer
    given.clear()

    def changed(dest):
        _put(dest, "Trip/a.jpg.partial", b"changed in the cloud")                # as rclone writes one that has changed: anew, then under its name
        os.replace(os.path.join(dest, "Trip/a.jpg.partial"), os.path.join(dest, "Trip/a.jpg"))
        with open(os.path.join(dest, "Trip/b.jpg"), "r+b") as f:                 # and as older ones did: into the file that's there
            f.write(b"changed too")
        _put(dest, "Trip/c.jpg")
        _put(dest, "New/d.jpg")
    _copied(monkeypatch, changed)
    new = ["Shared/GDrive/New", "Shared/GDrive/New/d.jpg", "Shared/GDrive/Trip/a.jpg", "Shared/GDrive/Trip/c.jpg"]
    assert given == dict.fromkeys(new, theirs) and _rights(*new) == ["0o770", "0o660", "0o640", "0o640"]
    assert _rights("Shared/GDrive/Trip", "Shared/GDrive/Trip/b.jpg", "Shared/GDrive/Trip/mine.txt") == ["0o750", "0o600", "0o644"]

    # what had come when the copy was stopped after its six hours is the folder's too
    given.clear()

    def stopped(dest):
        _put(dest, "Late/e.jpg")
        raise subprocess.TimeoutExpired("rclone", 6 * 3600)
    _copied(monkeypatch, stopped)
    assert sorted(given) == ["Shared/GDrive/Late", "Shared/GDrive/Late/e.jpg"]

    # and what isn't OneNAS's own user's is left alone: somebody has put it there while the copy ran
    given.clear()
    with monkeypatch.context() as m:
        m.setattr(os, "geteuid", lambda: share.st_uid + 1)
        _copied(m, lambda dest: _put(dest, "Theirs/f.jpg"))
    assert given == {} and _rights("Shared/GDrive/Theirs", "Shared/GDrive/Theirs/f.jpg") == ["0o755", "0o644"]


def _put_back(cl, folder):
    """Puts a folder back from the off-site copy. Where to, and how it went."""
    r = cl.post("/api/offsite/files/restore", json={"folder": folder, "night": "current"})
    assert r.status_code == 200, r.text
    _wait(lambda: not cl.get("/api/offsite/files").json()["putting_back"], "the folder was never put back")
    return r.json()["to"], cl.get("/api/offsite/files").json()["status"]["restored"]


@pytest.mark.parametrize("root", [True, False])
def test_what_is_put_back_from_off_site_belongs_to_who_the_main_folder_does(cl, there, monkeypatch, root):
    """A folder put back from the off-site copy is made by rclone too, _restored and the folder for that time with it: it
    could be looked at from a computer, and the files not moved back to where they belong."""
    _file("X15/Docs/2026/will.pdf")
    assert _night(cl)[0]
    given, top = _whose(monkeypatch, refused=not root), os.stat(NAS)

    def came(to):
        time_of_it = os.path.dirname(os.path.dirname(to))           # _restored/2026-12-24 101500 current
        return [time_of_it, f"{time_of_it}/X15", to, f"{to}/2026", f"{to}/2026/will.pdf", f"{to}/a.txt"]
    to, went = _put_back(cl, "X15/Docs")
    assert went["ok"] and given == dict.fromkeys(["_restored", *came(to)], (top.st_uid, top.st_gid))
    # _restored is there from then on, and stays whose it is: here it's the family's since
    os.chmod(f"{NAS}/_restored", 0o770)
    given.clear()
    time.sleep(1.1)                                                 # each try has a folder of its own, named to the second
    again, went = _put_back(cl, "X15/Docs")
    assert went["ok"] and again != to and given == dict.fromkeys(came(again), (top.st_uid, top.st_gid))
    assert _rights(*came(again)) == ["0o770", "0o770", "0o770", "0o770", "0o660", "0o660"]
    # nothing of a folder there: those made for it don't stay behind, empty, however deep it is
    os.makedirs(f"{NAS}/X15/Later/2026/Papers")
    _choose(cl, "X15/Docs", "X15/Later", "X15/Later/2026/Papers")
    was = sorted(os.listdir(f"{NAS}/_restored"))
    for folder in ("X15/Later", "X15/Later/2026/Papers"):
        time.sleep(1.1)
        _, went = _put_back(cl, folder)
        assert not went["ok"] and "nothing of it" in went["error"] and sorted(os.listdir(f"{NAS}/_restored")) == was, folder


def test_what_a_cloud_drive_had_brought_when_onenas_was_restarted_belongs_to_who_its_folder_does(own, tmp_path, monkeypatch):
    """An update in the middle of a drive's first copy, which can take days, ends it then and there. What had come by then stayed
    OneNAS's own for good: the next copy took it for something that was there before."""
    from onenas import config, intake
    _write("Shared/GDrive/Trip/mine.txt")                    # somebody's own, which was there before the copy
    os.chmod(_full("Shared/GDrive"), 0o770)
    os.chmod(_full("Shared/GDrive/Trip"), 0o770)
    assert _add(own, dest="Shared/GDrive").status_code == 200
    _rclone_program(tmp_path, monkeypatch, f"""echo x > "$5/Trip/a.jpg"; mkdir "$5/New"; echo x > "$5/New/b.jpg"; touch '{tmp_path}/half'
n=0; while [ $n -lt 300 ] && [ ! -f '{tmp_path}/enough' ]; do n=$((n + 1)); sleep 0.1; done""")
    time.sleep(1.1)
    copies = subprocess.Popen([sys.executable, "-c", "from onenas import cloud, db\nwith db.connect() as c: cloud.sync_all(c)"],
                              env={**os.environ, "DATA_ROOT": config.DATA_ROOT, "PYTHONPATH": os.path.join(ROOT, "app")})
    try:
        _wait((tmp_path / "half").exists, "the copy never began")
    finally:
        copies.kill()
        copies.wait()
        (tmp_path / "enough").touch()
    given, share = _whose(monkeypatch), os.stat(_full("Shared/GDrive"))

    class Enough(Exception):
        pass

    def starts():
        """The process that copies starts, and is stopped again before it copies anything."""
        def sleep(seconds):
            raise Enough
        monkeypatch.setattr(intake, "time", SimpleNamespace(sleep=sleep, time=time.time))
        with pytest.raises(Enough):
            intake.cloud_loop()
    starts()
    came = ["Shared/GDrive/New", "Shared/GDrive/New/b.jpg", "Shared/GDrive/Trip/a.jpg"]
    assert given == dict.fromkeys(came, (share.st_uid, share.st_gid)) and _rights(*came) == ["0o770", "0o660", "0o660"]
    given.clear()                                             # settled with that: the next start leaves them as they've been set since
    starts()
    assert given == {}


def test_what_had_been_put_back_when_onenas_was_restarted_belongs_to_who_the_main_folder_does(cl, there, monkeypatch):
    from onenas import db, offsite, offsite_files
    _file("X15/Docs/2026/will.pdf")
    assert _night(cl)[0]
    here, enough, real = threading.Event(), threading.Event(), offsite._rclone

    def rclone(args, **kw):
        out = real(args, **kw)
        here.set()                                            # all of it has come, and rclone is still at it
        enough.wait(20)
        return out
    monkeypatch.setattr(offsite, "_rclone", rclone)
    to = cl.post("/api/offsite/files/restore", json={"folder": "X15/Docs", "night": "current"}).json()["to"]
    try:
        assert here.wait(10)
        given, top = _whose(monkeypatch), os.stat(NAS)
        monkeypatch.setattr(offsite_files, "_at_it", set())       # OneNAS restarts: nobody is at it any more
        with db.connect() as c:
            offsite_files.settle(c)
        came = [to, f"{to}/2026", f"{to}/2026/will.pdf", f"{to}/a.txt"]
        _wait(lambda: len(given) >= len(came), "it's still OneNAS's own", 5)
        assert given == dict.fromkeys(came, (top.st_uid, top.st_gid))
    finally:
        enough.set()


@pytest.mark.parametrize("root", [True, False])
def test_the_emergency_binder_belongs_to_who_the_main_folder_does(own, monkeypatch, root):
    """Its folder, the copies of the documents in it and the page itself were OneNAS's own user's: the folder is made to be
    shared, and nobody could rename it, tidy it or put a newer copy into it from a computer."""
    add_addons(("binder",))
    will = _indexed("In/Last will.pdf", b"%PDF will")
    assert own.post("/api/binder", json={"section": "wishes", "title": "The will", "item_id": will}).status_code == 200
    os.chmod(_full(""), 0o770)                                # the main folder is the family's share
    given, top = _whose(monkeypatch, refused=not root), os.stat(_full(""))
    assert own.post("/api/binder/save").json()["documents"] == 1
    b = "Emergency binder"
    there_now = [b, f"{b}/Documents", f"{b}/Documents/Wishes - Last will.pdf", f"{b}/{b}.html"]
    # the page is given away under its hidden name, before it takes its place: nobody meets it as somebody else's
    assert given == dict.fromkeys([*there_now[:3], f"{b}/.{b}.html.tmp"], (top.st_uid, top.st_gid))
    assert _rights(*there_now) == ["0o770", "0o770", "0o660", "0o660"]
    # saved again: the folder and the page stay whose they are, and as they've been set since
    os.chmod(_full(b), 0o750)
    os.chmod(_full(f"{b}/{b}.html"), 0o600)
    given.clear()
    assert own.post("/api/binder/save").json()["documents"] == 1
    assert sorted(given) == [f"{b}/.{b}.html.tmp", *there_now[1:3]] and _rights(*there_now) == ["0o750", "0o750", "0o640", "0o600"]


# ---------------------------------------------------------------- putting a backup back, and moving in
def _service(tmp_path, monkeypatch):
    """The backup service is there. The folder in which it and the pages say things to each other."""
    from onenas import backups
    st = tmp_path / "said"
    st.mkdir()
    monkeypatch.setattr(backups, "STATE_DIR", str(st))
    (st / "backup-alive").write_text(str(int(time.time())))
    return st


def test_a_backup_that_cant_be_brought_up_to_date_says_why_and_lets_you_go_back(own, tmp_path, monkeypatch):
    """One from a newer OneNAS, say: bringing it up to this version failed every four seconds, with a line in the log and
    nothing else. The pages showed "Restored…" with the spinner for ever, every button off and no "Go back to it"."""
    from onenas import db, movein
    st = _service(tmp_path, monkeypatch)
    said = st / "restore-status.json"
    in_place = {"state": "swapped", "message": "Restored", "items": 2, "at": "2026-12-24T03:00:00Z"}
    said.write_text(json.dumps(in_place))
    shown = lambda: own.get("/api/move").json()["status"]

    def tried(times=1):
        for _ in range(times):                              # what movein.start() does every four seconds
            with pytest.raises(Exception):
                movein._finish()
    real = db.init
    monkeypatch.setattr(db, "init", lambda: (_ for _ in ()).throw(RuntimeError('column "kept" of relation "items" already exists\nand more of it')))
    # the database can be a moment in coming back after the two have changed places: that isn't the backup's fault yet
    tried(2)
    assert shown() == in_place
    tried()
    now = shown()
    assert now["state"] == "failed" and now["message"].startswith("Restored, but this version of OneNAS can't bring it up to date: column \"kept\" of relation \"items\" already exists. ")
    assert "newer OneNAS" in now["message"] and "go back" in now["message"] and (now["items"], now["at"]) == (2, in_place["at"])
    # it's still in place, and tried again: once this OneNAS can, it's done, and nothing of the trouble is left
    assert json.loads(said.read_text())["state"] == "swapped"
    monkeypatch.setattr(db, "init", real)
    movein._finish()
    assert shown() == {**in_place, "state": "done"} and json.loads(said.read_text()) == {**in_place, "state": "done"}
    # and while it can't, going back is taken
    monkeypatch.setattr(db, "init", lambda: 1 / 0)
    said.write_text(json.dumps(in_place))
    tried(5)
    assert shown()["state"] == "failed"
    assert own.post("/api/move/restore", json={"file": "undo", "password": TEST_PASSWORD}).json() == {"ok": True}
    assert shown()["state"] == "running" and (st / "restore-request").read_text() == "undo"
    # where the status can't be written (the pages run as another user, on a folder that's the service's): as before
    said.write_text(json.dumps(in_place))
    monkeypatch.setattr(movein, "_say", lambda st: (_ for _ in ()).throw(PermissionError(13, "Permission denied")))
    with pytest.raises(ZeroDivisionError):
        movein._finish()


def test_a_backup_that_cant_be_brought_up_to_date_doesnt_keep_onenas_from_starting(own, tmp_path, monkeypatch):
    """The NAS is restarted in that state, or OneNAS is, as the page says to update it: it didn't come up again at all, and with
    it went the way back."""
    from fastapi.testclient import TestClient
    from onenas import api, db
    st = _service(tmp_path, monkeypatch)
    in_place = {"state": "swapped", "message": "Restored", "items": 2, "at": "2026-12-24T03:00:00Z", "tries": 9, "error": "it's a newer one's"}
    (st / "restore-status.json").write_text(json.dumps(in_place))
    monkeypatch.setattr(db, "init", lambda: (_ for _ in ()).throw(RuntimeError("it's a newer one's")))
    with TestClient(api.app):                                 # OneNAS starts
        d = own.get("/api/move").json()
        assert d["status"]["state"] == "failed" and "it's a newer one's" in d["status"]["message"]
        assert own.post("/api/move/restore", json={"file": "undo", "password": TEST_PASSWORD}).json() == {"ok": True}
    assert (st / "restore-request").read_text() == "undo"
    # and what has nothing to do with a restore still says at the start that something's wrong
    (st / "restore-status.json").write_text(json.dumps({**in_place, "state": "done"}))
    with pytest.raises(RuntimeError, match="newer one's"), TestClient(api.app):
        pass


def test_the_request_for_a_restore_is_never_there_half_written(own, tmp_path, monkeypatch):
    """It was written straight into the file the backup service looks for every five seconds. Found in the instant between
    the file being made and the name going into it, the request was empty: the service took it away, and the page said that
    this isn't a OneNAS backup."""
    import builtins
    from onenas import movein
    st = _service(tmp_path, monkeypatch)
    said, asked, found = st / "restore-status.json", st / "restore-request", []

    def looks():                        # what the service would find just now: [ -f restore-request ], then head -c 200
        if asked.exists():
            found.append((asked.read_text(), json.loads(said.read_text())["state"]))

    def opened(path, *a, **k):
        f = builtins.open(path, *a, **k)
        looks()
        return f

    def replaced(src, dst, real=os.replace):
        looks()
        real(src, dst)
        looks()
    monkeypatch.setattr(movein, "open", opened, raising=False)
    monkeypatch.setattr(os, "replace", replaced)
    assert own.post("/api/move/restore", json={"file": "undo", "password": TEST_PASSWORD}).json() == {"ok": True}
    # all of it whenever it's there, and after the status says that one is on its way
    assert found and set(found) == {("undo", "running")} and asked.read_text() == "undo"
    # nothing of the writing stays beside it, and it's new: the service drops a request that's a quarter of an hour old
    assert sorted(f.name for f in st.iterdir()) == ["backup-alive", "restore-request", "restore-status.json"]
    assert time.time() - asked.stat().st_mtime < 60


def test_a_backup_file_coming_in_keeps_nobody_waiting_for_the_disk(own, tmp_path, monkeypatch):
    """The pieces were written aside already. But the folder was made and listed, half-sent files cleared, the temporary file
    made and the finished one put in place on the one loop that answers everybody: on a disk that has to wake up first, every
    page waited for that."""
    import asyncio
    import tempfile
    st = _service(tmp_path, monkeypatch)
    (st / "restore").mkdir()
    (st / "restore" / ".upload-dead1.part").write_bytes(b"PGDMP half of one that never ended")
    on_the_loop = []

    def watched(mod, name):
        real = getattr(mod, name)

        def does(*a, **k):
            if str(k.get("dir") or (a and a[0]) or "").startswith(str(st)):       # the folder the file comes into: nothing else's business
                try:
                    asyncio.get_running_loop()
                    on_the_loop.append(name)
                except RuntimeError:        # on a thread of its own
                    pass
            return real(*a, **k)
        monkeypatch.setattr(mod, name, does)
    for mod, name in ((os, "makedirs"), (os, "listdir"), (os, "unlink"), (os, "replace"), (shutil, "disk_usage"), (tempfile, "mkstemp"), (os.path, "exists")):
        watched(mod, name)
    assert own.put("/api/move/upload", content=b"PGDMP all of it").json() == {"ok": True, "bytes": 15}
    assert (st / "restore" / "upload.dump").read_bytes() == b"PGDMP all of it" and os.listdir(st / "restore") == ["upload.dump"]
    # one that's turned down goes again as before, and takes nobody's time either
    assert own.put("/api/move/upload", content=b"not one").status_code == 400 and os.listdir(st / "restore") == ["upload.dump"]
    assert on_the_loop == []

    # given up half-way, with nothing more to wait for (the tab was closed): what had come of it still goes
    async def given_up():
        import anyio
        from onenas import movein
        from test_fixes_s6b import _Sent
        with anyio.move_on_after(0.3):
            await movein.upload(_Sent(b"PGDMP aaaa", b"-tail", wait=asyncio.Event()))
        return movein._arriving
    assert asyncio.run(given_up()) is None and os.listdir(st / "restore") == ["upload.dump"]


def test_folders_that_changed_places_told_twice_before_their_files_are_here_change_once(own):
    """Whether a telling has been done already was read from the disk alone: where the files are. While they're still being
    copied to the new NAS nothing is there to read, and told a second time (the answer was lost and the button pressed again,
    or it was said on another device too) two folders that had changed places changed back."""
    from onenas import db
    ids = _restored(("P1/a.txt", "one"), ("P1/c.txt", "one"), ("P2/b.txt", "two"))
    for d in ("P1", "P2", "P3"):                            # the folders are made, the files are yet to come
        os.makedirs(_full(d))
    swap = [{"from": "P1", "to": "P2"}, {"from": "P2", "to": "P1"}]
    tell = lambda **body: own.post("/api/move/folder", json=body)
    assert tell(pairs=swap).status_code == 200
    right = {"P2/a.txt": (ids["P1/a.txt"], ["one"]), "P2/c.txt": (ids["P1/c.txt"], ["one"]), "P1/b.txt": (ids["P2/b.txt"], ["two"])}
    assert _index() == right
    for again in (swap, swap[::-1]):                        # the same two, in whichever order they're named
        r = tell(pairs=again)
        assert r.status_code == 409 and "nothing was changed" in r.json()["detail"] and "P1 is now P2" in r.json()["detail"], r.text
        assert _index() == right
    # anything else is taken at its word as before, and so a wrong telling can be put right
    assert tell(**{"from": "P2", "to": "P3"}).status_code == 200 and set(_index()) == {"P3/a.txt", "P3/c.txt", "P1/b.txt"}
    assert tell(**{"from": "P3", "to": "P2"}).status_code == 200 and _index() == right
    # it's remembered until "They're here"
    assert tell(pairs=swap).status_code == 409 and _index() == right
    assert own.post("/api/move/ready", json={"anyway": True}).json() == {"ok": True}
    with db.connect() as c:
        assert db.get_state(c, "move_told") is None
    # and it's about the files it moved: a backup put back anew is told from the start
    _restored(("P1/a.txt", "one"), ("P1/c.txt", "one"), ("P2/b.txt", "two"))
    with db.connect() as c:
        db.set_state(c, "move_told", json.dumps([["P1", "P2", [ids["P1/a.txt"]]], ["P2", "P1", [ids["P2/b.txt"]]]]))
    assert tell(pairs=swap).status_code == 200 and set(_index()) == set(right)


def test_two_folders_said_by_mistake_to_have_changed_places_can_be_put_right(own):
    """Saying it once more is also how that's put right, and the page asks for just that: with the files here, both folders are
    "not found" where the mistake put them, and each is offered to be in the other one."""
    _restored(("P1/a.txt", "one"), ("P2/b.txt", "two"))
    for d in ("P1", "P2"):                                  # neither has gone anywhere
        os.makedirs(_full(d))
    was = _index()
    again = lambda *to: own.post("/api/move/folder", json={"pairs": [{"from": f"P{n}", "to": t} for n, t in enumerate(to or ("P2", "P1"), 1)]}).status_code
    assert again() == 200 and set(_index()) == {"P2/a.txt", "P1/b.txt"}
    assert again() == 409                                   # nothing here to tell by: it's the same thing said twice
    _write("P1/a.txt", b"one")
    assert again() == 409 and set(_index()) == {"P2/a.txt", "P1/b.txt"}        # nor by one of the two
    _write("P2/b.txt", b"two")
    assert [f["found"] for f in own.get("/api/move").json()["folders"]] == [0, 0]
    assert again() == 200 and _index() == was
    assert again() == 409 and _index() == was               # and now what's on the disk says that it's right
    # A chain of new names isn't put right by itself, so that stays the same thing said twice, also where the disk seems to
    # bear it out: what has come to P3 so far has the names of the files that are still on their way to P2
    _restored(("P1/x.txt", "one"), ("P2/x.txt", "two"))
    _write("P3/x.txt", b"two")
    assert again("P2", "P3") == 200
    was = _index()
    assert set(was) == {"P2/x.txt", "P3/x.txt"} and again("P2", "P3") == 409 and _index() == was


def test_folders_that_changed_places_told_again_among_others_change_once(own):
    """Until their files are here the page shows the two as "not found" still, as before anything was said. So they're told once
    more with another folder that isn't there either, or after that one was: that changed them back too."""
    files = ("P1/a.txt", "one"), ("P2/b.txt", "two"), ("Music/m.txt", "song"), ("Books/k.txt", "book")
    _restored(*files)
    for d in ("P1", "P2", "P3", "Audio", "Shelf"):
        os.makedirs(_full(d))

    def tell(**pairs):
        r = own.post("/api/move/folder", json={"pairs": [{"from": a, "to": b} for a, b in pairs.items()]})
        assert r.status_code == 200 or r.status_code == 409 and "You've said already that P" in r.json()["detail"], r.text
        return r.status_code
    swap = {"P1": "P2", "P2": "P1"}
    assert tell(**swap) == 200
    told = {"P2/a.txt", "P1/b.txt", "Music/m.txt", "Books/k.txt"}
    assert tell(Music="Audio", **swap) == 409 and set(_index()) == told             # nothing of it is done, so none of it is lost either
    assert tell(Music="Audio") == 200                                               # and what's new in it can be told by itself
    assert tell(**swap) == 409 and tell(**swap, Books="Shelf") == 409
    assert set(_index()) == {"P2/a.txt", "P1/b.txt", "Audio/m.txt", "Books/k.txt"}
    # a chain of new names is the same: what has come to P2 would go along to P3
    _restored(*files)
    chain = {"P1": "P2", "P2": "P3"}
    assert tell(**chain) == 200 and tell(**chain, Music="Audio") == 409 and set(_index()) == {"P2/a.txt", "P3/b.txt", "Music/m.txt", "Books/k.txt"}
    # The two that never changed places are put right by the same words, once their files are here: in company too, also of one
    # whose files are still on their way
    _restored(*files)
    assert tell(**swap) == 200
    _write("P1/a.txt", b"one"); _write("P2/b.txt", b"two")
    assert tell(Music="Audio", **swap) == 200 and set(_index()) == {"P1/a.txt", "P2/b.txt", "Audio/m.txt", "Books/k.txt"}


def test_a_backup_put_back_remembers_nothing_said_about_its_folders(nas):
    """The last telling is kept in the database, so a backup made while one NAS waited for its files brings it along: on the
    NAS it's put back on, nothing has been said yet."""
    nas.sql("""INSERT INTO state VALUES ('move_told', '[["P1", "P2", [1]]]'), ('theme', 'dark')""")
    (nas.st / "backup-request").write_text("")
    nas.script()
    said, _ = nas.script(sorted(f.name for f in nas.out.glob("onenas-*.dump"))[-1])
    assert said["state"] == "swapped", said
    assert nas.sql("SELECT string_agg(key, ' ' ORDER BY key) FROM state") == "move_waiting safety_hold scan_requested theme"


def _page(name):
    """A page of the web app, as it is written: it has no tests of its own."""
    with open(os.path.join(ROOT, "app", "web", "src", name), encoding="utf-8") as f:
        return f.read()


def _function(src, start):
    return src[src.index(start):].split("\n}\n")[0]


def test_a_page_opened_during_a_restore_goes_on_asking_how_it_ends():
    """Only its own buttons started that. Opened, or loaded again, while a backup was being put back, Settings → Backups showed
    "When it's done, sign in…" for good, also when the restore had long ended."""
    movein, settings = _page("movein.ts"), _page("settings.ts")
    redraw, follow = _function(movein, "async function redraw("), _function(movein, "export function followMove(")
    assert '["running", "swapped"]' in follow and "timer = setTimeout(redraw" in follow
    # each time it's drawn again it goes on, and it stops once the page isn't there any more
    assert redraw.index('if (!$maybe("#mvbox")) return;') < redraw.index("await loadMove()") < redraw.index("followMove();")
    # and the two places that show it start it, when it's on the page: Settings → Backups, and the first step of the setup
    group, welcome = _function(settings, "export async function viewSettingsGroup("), next(x for x in settings.splitlines() if "moveHTML(true)" in x)
    assert group.index("view().innerHTML =") < group.index('if (parts.includes("move")) followMove();')
    assert welcome.index("moveHTML(true)") < welcome.index(".then(followMove);")


def test_going_back_a_second_time_says_that_it_leads_to_the_backup(nas, tmp_path, monkeypatch):
    """Once somebody has gone back, the backup is what's kept, and going back again leads to it. The page asked then, as the first
    time, whether "the backup you restored makes way for what OneNAS had before it", and said "Back to how it was before the
    restore" afterwards: the opposite of what happened."""
    import psycopg
    from psycopg.rows import dict_row
    from onenas import accounts, backups, db, movein
    monkeypatch.setattr(accounts, "is_owner", lambda: True)
    monkeypatch.setattr(backups, "STATE_DIR", str(nas.st))
    monkeypatch.setattr(db, "connect", lambda: psycopg.connect(host=nas.env["PGHOST"], port=nas.env["PGPORT"], user=nas.env["PGUSER"], password=nas.env["PGPASSWORD"],
                                                               dbname=nas.db, row_factory=dict_row, autocommit=True))

    def page():
        d = movein.info()                                       # what /api/move answers, with the two databases as the script leaves them
        return d["kept"], d.get("went_back")
    here = lambda: nas.sql("SELECT string_agg(path, '' ORDER BY id) FROM items")
    status = lambda: json.loads((nas.st / "restore-status.json").read_text())
    nas.add("d")
    assert page() == (False, False)
    before, backup = ("Back to how it was before the restore", "abcd"), ("Back to the backup you restored", "abc")
    for ask, (said, files), went_back in ((nas.dump, ("Restored", "abc"), False), ("undo", before, True), ("undo", backup, False), ("undo", before, True)):
        nas.script(ask)
        assert (status()["state"], status()["message"], here(), page()) == ("swapped", said, files, (True, went_back))
        # one that came to nothing since says nothing of what's kept, and changes nothing about it
        nas.script("onenas-2001-01-01_0000.dump")
        assert (status()["state"], page()) == ("failed", (True, went_back))
        _cut_short(nas, tmp_path, "undo", 1)
        assert (status()["state"], status()["message"]) == ("running", "Putting back the backup you restored" if went_back else "Putting back what was here before")
        nas.script()
        assert (status()["state"], here(), page()) == ("failed", files, (True, went_back))
        # (stopped before it had begun with them, it leaves only that message behind)
        (nas.st / "restore-status.json").write_text(json.dumps({"state": "running", "message": "Putting back the backup you restored" if went_back else "Putting back what was here before",
                                                                "items": 0}, separators=(",", ":")))
        nas.script()
        assert status()["message"].startswith("Going back was interrupted") and (here(), page()) == (files, (True, went_back))
    # another restore: what's kept is what was here before that one
    nas.script(nas.dump)
    assert (status()["message"], here(), page()) == ("Restored", "abc", (True, False))


def test_the_page_words_going_back_by_where_it_leads(own, tmp_path, monkeypatch):
    from onenas import movein
    js = _page("movein.ts")
    asks = js[js.index("  mvUndo: "):js.index("  mvLook: ")]
    # the first time as ever
    assert 'put("undo", "Go back to what was here?", "The backup you restored makes way for what OneNAS had before it.")' in asks
    assert asks.index("mv?.went_back") < asks.index('put("undo", "Go to the restored backup again?"') < asks.index('put("undo", "Go back to what was here?"')
    link = next(x for x in js.splitlines() if 'data-act="mvUndo"' in x)
    assert '${d.went_back ? "Go to it again" : "Go back to it"}</a>' in link and link.count("d.went_back ?") == 3 and "What was here before is kept." not in link
    # and so is what's written down about it (Settings → Security)
    st = _service(tmp_path, monkeypatch)
    for kept, said in (("before", "Undid a restore"), ("backup", "Went to the restored backup again")):
        monkeypatch.setattr(movein, "_kept", lambda conn, kept=kept: kept)
        assert own.post("/api/move/restore", json={"file": "undo", "password": TEST_PASSWORD}).json() == {"ok": True}
        os.unlink(st / "restore-status.json")
        assert own.get("/api/activity").json()["rows"][0]["detail"] == said


def test_the_page_says_whose_password_opens_what_it_goes_back_to(own, tmp_path, monkeypatch):
    """While OneNAS went back to what was here before a restore, the page said to sign in with the password from the backup: the
    other one. It goes by what's said of the restore, by OneNAS first and then by the backup service."""
    import re
    from onenas import movein
    js, script = _page("movein.ts"), open(BACKUP, encoding="utf-8").read()
    older = re.search(r"const older = /(.+?)/\.test\(st\?\.message", js)
    assert older and """sign in with the password from ${older ? "before the restore" : "the backup"}.""" in js
    st = _service(tmp_path, monkeypatch)
    said = {}
    for kept in ("before", "backup"):
        monkeypatch.setattr(movein, "_kept", lambda conn, kept=kept: kept)
        assert own.post("/api/move/restore", json={"file": "undo", "password": TEST_PASSWORD}).json() == {"ok": True}
        said[kept] = json.loads((st / "restore-status.json").read_text())["message"]
        os.unlink(st / "restore-status.json")
    service = re.findall(r'rstatus (?:running|swapped) "([^"]+)"', script)
    assert len(service) == 7
    assert {m for m in [*said.values(), *service] if re.search(older[1], m)} == {said["before"], "Putting back what was here before", "Back to how it was before the restore"}


# ---------------------------------------------------------------- the backup service
def _turn(env):
    """One turn of the backup service (backup/backup.sh). What it says of the backup, what's in the backup folder then (name:
    bytes), and the day it noted as done."""
    r = subprocess.run(["sh", BACKUP], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    said = json.load(open(os.path.join(env["ST"], "backup-status.json")))
    day = os.path.join(env["ST"], "backup-last-day")
    return said, {n: os.path.getsize(os.path.join(env["OUT"], n)) for n in sorted(os.listdir(env["OUT"]))}, open(day).read().strip() if os.path.exists(day) else None


def _stands_in(tmp_path, tool, does):
    (tmp_path / "bin" / tool).write_text(f'#!/bin/sh\nfor last; do :; done\n{does}\nexec /bin/{tool} "$@"\n')
    (tmp_path / "bin" / tool).chmod(0o755)


FULL = """: > "$last"; echo "No space left on device" >&2; exit 1"""        # a full disk: the file is made, and nothing can be written into it
NIGHT = {f"onenas-2026-01-01_0300.{part}": 5 for part in ("dump", "env", "settings.json")}


@pytest.mark.parametrize("lost, tool, does", [
    ("The backup's copy of .env (the keys and passwords)", "cp", FULL),
    ("The backup's copy of the settings", "cp", f"case $last in *.settings.json*) {FULL};; esac"),
    ("The backup's copy of .env (the keys and passwords)", "cp", """: > "$last"; exit 0"""),          # and one that says nothing of it
    ("The backup", "mv", f"case $last in *.dump) {FULL};; esac")], ids=["env", "settings", "empty", "name"])
def test_a_backup_with_a_part_missing_isnt_called_done(tmp_path, lost, tool, does):
    """Whether the dump got its name and the two files beside it were copied wasn't looked at. On a disk that filled up just
    then the night's backup was "Backed up" and the day done, with its copy of .env, every key and password, missing or empty."""
    env = _backup_env(tmp_path, BACKUP_KEEP="1")
    (tmp_path / "st").mkdir()
    (tmp_path / "st" / "onenas-settings.json").write_text('{"settings": {}}')
    (tmp_path / "out").mkdir()
    for name in NIGHT:
        (tmp_path / "out" / name).write_text("whole")
    _stands_in(tmp_path, tool, does)
    said, there, day = _turn(env)
    assert said["state"] == "failed" and said["message"].startswith(f"{lost} couldn't be written to the backup folder, so this backup wasn't kept: "), said
    assert ("No space left on device" in said["message"]) == ("exit 1" in does) and (said["file"], said["bytes"]) == ("", 0)
    assert "shorter than the file itself" in said["message"] or "exit 1" in does
    # nothing of it is left looking like a backup, the one of an earlier night is still there, and the day isn't done
    assert there == NIGHT and day is None
    os.remove(tmp_path / "bin" / tool)                  # room again: the next turn makes it, and only then the older one goes
    said, there, day = _turn(env)
    assert said["state"] == "done" and day == time.strftime("%Y-%m-%d"), said
    assert sorted(there) == [said["file"], said["file"][:-5] + ".env", said["file"][:-5] + ".settings.json"] and min(there.values()) > 0


def test_a_backup_that_fails_leaves_the_one_made_in_the_same_minute(tmp_path):
    """Backups are named to the minute. Back up now pressed again right after one, with the disk full by then, took away that
    one too: what was cleared away had the same names."""
    env = _backup_env(tmp_path)
    (tmp_path / "bin" / "date").write_text('#!/bin/sh\n[ "$*" = +%Y-%m-%d_%H%M ] && { echo 2026-12-25_0300; exit; }\nexec /bin/date "$@"\n')
    (tmp_path / "bin" / "date").chmod(0o755)
    said, whole, _ = _turn(env)
    assert said["state"] == "done" and list(whole) == ["onenas-2026-12-25_0300.dump", "onenas-2026-12-25_0300.env"]
    for tool, does in (("cp", FULL), ("mv", "exit 1")):
        _stands_in(tmp_path, tool, does)
        (tmp_path / "st" / "backup-request").write_text("now")
        said, there, _ = _turn(env)
        assert said["state"] == "failed" and there == whole, (tool, there)
        os.remove(tmp_path / "bin" / tool)


def test_a_backup_is_there_to_see_only_once_all_of_it_is(tmp_path):
    """The pages, and the copy off-site, go by the dump: met before .env was beside it, a backup went off-site without its keys
    and counted as sent."""
    env = _backup_env(tmp_path)
    (tmp_path / "st").mkdir()
    (tmp_path / "st" / "onenas-settings.json").write_text('{"settings": {}}')
    for tool in ("cp", "mv", "chown"):                        # what's there as each of these begins, as somebody would find it
        _stands_in(tmp_path, tool, f'ls "$OUT" >> {tmp_path}/seen; echo . >> {tmp_path}/seen' + ("; exit 0" if tool == "chown" else ""))
    said, there, _ = _turn({**env, "PUID": "1026"})
    assert said["state"] == "done" and len(there) == 3
    found = [names.split() for names in (tmp_path / "seen").read_text().split(".\n")]
    assert len(found) > 3 and not [names for names in found if any(n.endswith(".dump") for n in names) and len(names) < 3], found


def test_a_backup_with_no_env_and_no_settings_to_copy_is_still_one(tmp_path):
    env = {**_backup_env(tmp_path), "ENVF": str(tmp_path / "none.env")}
    said, there, day = _turn(env)
    assert said["state"] == "done" and list(there) == [said["file"]] and day == time.strftime("%Y-%m-%d"), (said, there)


def test_a_check_that_was_cut_short_leaves_no_scratch_database(tmp_path):
    """The check of a backup restores it into a scratch database as big as OneNAS's own. Cut short (the NAS restarts, an
    update rebuilds the backup service), that stayed until the next check: a month, or for good with the check switched off."""
    import signal
    env = _backup_env(tmp_path, BACKUP_VERIFY_DAYS="0", PGDATABASE="onenas", ALIVE_EVERY="1")
    bin_, dbs, st = tmp_path / "bin", tmp_path / "databases", tmp_path / "st"
    # Postgres's tools: a database is a file in a folder, which createdb makes and dropdb removes, if the database answers
    for name, does in (("createdb", f'for last; do :; done\necho "as big as the index" > "{dbs}/$last"'),
                       ("dropdb", f'for last; do :; done\necho "$last" >> "{dbs}.asked"\n[ ! -f "{st}/down" ] || exit 1\nrm -f "{dbs}/$last"'),
                       ("pg_restore", "exec /bin/sleep 60"),                 # the restore into it takes a while
                       ("psql", "cat > /dev/null 2>&1\necho 0"),
                       ("sleep", 'exec /bin/sleep $(awk "BEGIN { print $1 / 20 }")')):             # and the service's turns, a twentieth of the time
        (bin_ / name).write_text(f"#!/bin/sh\n{does}\n")
        (bin_ / name).chmod(0o755)
    for d in (dbs, tmp_path / "out", st):
        d.mkdir()
    for name in ("onenas", "onenas_before_restore"):                         # OneNAS's own, and what a restore has kept to go back to
        (dbs / name).write_text("not to be touched")
    (tmp_path / "out" / "onenas-2026-12-20_0300.dump").write_text("PGDMP")
    (st / "backup-last-day").write_text(time.strftime("%Y-%m-%d"))           # no backup is due
    (st / "verify-request").write_text("now")                                # "Check now", or the monthly one

    def service(**more):
        return subprocess.Popen(["sh", BACKUP], env={**env, **more}, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def stop(p):
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()
    there = lambda: sorted(f.name for f in dbs.iterdir())
    p = service()
    try:
        _wait(lambda: (dbs / "onenas_restore_check").exists(), "the check never began")
    finally:
        stop(p)                                                              # the NAS restarts in the middle of the check
    assert there() == ["onenas", "onenas_before_restore", "onenas_restore_check"]
    # The backup service starts again, before the database answers: it's cleared away as soon as that does, not only at a start
    (st / "down").write_text("")
    (tmp_path / "databases.asked").unlink()
    p = service(ONCE="")
    try:
        _wait(lambda: (tmp_path / "databases.asked").exists() and len((tmp_path / "databases.asked").read_text().split()) >= 2, "it didn't try again while the database was away")
        assert there() == ["onenas", "onenas_before_restore", "onenas_restore_check"]
        (st / "down").unlink()
        _wait(lambda: there() == ["onenas", "onenas_before_restore"], f"the scratch database is still there: {there()}")
        asked = (tmp_path / "databases.asked").read_text().split()
        time.sleep(4)                                                        # a turn later: it isn't asked for again and again
        assert (tmp_path / "databases.asked").read_text().split() == asked and set(asked) == {"onenas_restore_check"}
    finally:
        stop(p)


def test_a_check_that_takes_the_database_down_leaves_no_scratch_database(tmp_path):
    """There isn't room for a second one as big, say, and Postgres stops over that: it was asked to clear the scratch database
    away right then, while it was coming back, and never again. The disk stayed full until the next check."""
    import signal
    env = {**_backup_env(tmp_path, BACKUP_VERIFY_DAYS="0", PGDATABASE="onenas", ALIVE_EVERY="1"), "ONCE": ""}
    bin_, dbs, st = tmp_path / "bin", tmp_path / "databases", tmp_path / "st"
    for name, does in (("createdb", f'for last; do :; done\necho big > "{dbs}/$last"'),
                       ("dropdb", f'[ ! -f "{st}/down" ] || exit 1\nfor last; do :; done\nrm -f "{dbs}/$last"'),
                       ("pg_restore", f'touch "{st}/down"; echo "server closed the connection unexpectedly" >&2; exit 1'),
                       ("psql", "cat > /dev/null 2>&1\necho 0"),
                       ("sleep", 'exec /bin/sleep $(awk "BEGIN { print $1 / 20 }")')):
        (bin_ / name).write_text(f"#!/bin/sh\n{does}\n")
        (bin_ / name).chmod(0o755)
    for d in (dbs, tmp_path / "out", st):
        d.mkdir()
    (dbs / "onenas").write_text("not to be touched")
    (tmp_path / "out" / "onenas-2026-12-20_0300.dump").write_text("PGDMP")
    (st / "backup-last-day").write_text(time.strftime("%Y-%m-%d"))           # no backup is due
    (st / "verify-request").write_text("now")
    p = subprocess.Popen(["sh", BACKUP], env=env, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        _wait(lambda: (st / "backup-verify.json").exists(), "the check never ended")
        assert "server closed the connection" in json.loads((st / "backup-verify.json").read_text())["message"]
        assert sorted(f.name for f in dbs.iterdir()) == ["onenas", "onenas_restore_check"]
        (st / "down").unlink()                                               # Postgres is back
        _wait(lambda: [f.name for f in dbs.iterdir()] == ["onenas"], "the scratch database is still there")
    finally:
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()


def _backups_page(tmp_path, monkeypatch):
    """The owner on a OneNAS that reads what this backup service says, and the service is there."""
    from conftest import client, reset_db
    from onenas import backups, tasks
    reset_db()
    for m in (backups, tasks):
        monkeypatch.setattr(m, "STATE_DIR", str(tmp_path / "st"))
    monkeypatch.setattr(backups, "BACKUP_DIR", str(tmp_path / "out"))
    (tmp_path / "st" / "backup-alive").write_text(str(int(time.time())))
    return client(addons=())


def _backing_up(cl):
    """Whether Tasks has a backup under way."""
    return [j["detail"] for j in cl.get("/api/tasks/now").json()["jobs"] if j["key"] == "backup"]


def test_a_backup_whose_end_couldnt_be_written_down_isnt_running_for_good(tmp_path, monkeypatch):
    """With the disk full that OneNAS keeps its state on, the backup service can't write down how a backup went. The page kept
    the last word it got, "running", and "Back up now" was refused with "A backup is already running." until the service
    was started again."""
    env, st = _backup_env(tmp_path), tmp_path / "st"
    # the dump fails as on a full disk, and from then on nothing can be written where the status goes: a folder in the
    # file's way fails the same
    (tmp_path / "bin" / "pg_dump").write_text('#!/bin/sh\nmkdir "$ST/backup-status.json.tmp"\necho "pg_dump: error: could not write to file: No space left on device" >&2\nexit 1\n')
    assert subprocess.run(["sh", BACKUP], env=env, capture_output=True, timeout=30).returncode == 0
    last = json.load(open(st / "backup-status.json"))
    assert last["state"] == "running" and not (st / "backup-busy").exists(), last
    cl = _backups_page(tmp_path, monkeypatch)
    page = cl.get("/api/backups").json()["status"]
    assert page["state"] == "failed" and page["message"].startswith("The backup ended, but the backup service couldn't write down how it went."), page
    assert set(page) == {"state", "message", "file", "bytes", "at"} and not _backing_up(cl)
    assert cl.post("/api/backups/run").json() == {"ok": True}
    # with room again the service says how that one went, at its next turn, without a new backup
    (st / "backup-request").unlink()
    (st / "backup-status.json.tmp").rmdir()
    (st / "backup-last-day").write_text(time.strftime("%Y-%m-%d"))
    assert subprocess.run(["sh", BACKUP], env=env, capture_output=True, timeout=30).returncode == 0
    page = cl.get("/api/backups").json()["status"]
    assert page["state"] == "failed" and "interrupted" in page["message"], page


def test_a_backup_and_a_check_can_be_asked_for_while_that_disk_is_full(tmp_path):
    """The page says that the disk may be full, and to press Back up now: with no room for the time that's written into the
    request, that ended in "Internal Server Error". The backup service goes by the file being there, and that much there's room for."""
    import sys
    from conftest import ROOT
    st, out = tmp_path / "st", tmp_path / "out"
    for d in (st, out):
        d.mkdir()
    (st / "backup-alive").write_text(str(int(time.time())))
    (out / "onenas-2026-12-20_0300.dump").write_text("PGDMP")
    # not a byte goes into a file any more, which is what a full disk comes to
    r = subprocess.run([sys.executable, "-c", """import resource
from onenas import backups
resource.setrlimit(resource.RLIMIT_FSIZE, (0, resource.getrlimit(resource.RLIMIT_FSIZE)[1]))
print(backups.run_now(), backups.verify_now())"""], env={**os.environ, "STATE_DIR": str(st), "BACKUPS_MOUNT": str(out)}, cwd=os.path.join(ROOT, "app"),
                       capture_output=True, text=True, timeout=60)
    assert r.stdout.strip() == "{'ok': True} {'ok': True}", r.stderr[-400:]
    assert (st / "backup-request").exists() and (st / "verify-request").exists()


@pytest.mark.parametrize("restarted", [False, True])
def test_a_restore_whose_end_couldnt_be_written_down_isnt_running_for_good(tmp_path, restarted):
    """The same for a restore, which is what fills that disk: OneNAS is on it a second time then. Postgres stops over it, and how
    the restore ended couldn't be written down, nor the note by which what was restored so far is cleared away: the page went on
    saying that a restore is running, every other one was refused, and the disk stayed full."""
    import signal
    env = {**_backup_env(tmp_path, BACKUP_VERIFY_DAYS="0", PGDATABASE="onenas", ALIVE_EVERY="1"), "ONCE": ""}
    bin_, dbs, st = tmp_path / "bin", tmp_path / "databases", tmp_path / "st"
    # a folder in the file's way: nothing can be written there, as on a full disk
    full = " ".join(f'"{st}/{name}"' for name in ("restore-status.json.tmp", "restore-swap"))
    for name, does in (("createdb", f'for last; do :; done\necho big > "{dbs}/$last"'),
                       ("dropdb", f'[ ! -f "{st}/down" ] || exit 1\nfor last; do :; done\nrm -f "{dbs}/$last"'),
                       ("pg_restore", f'mkdir {full}; touch "{st}/down"; echo "could not write to file: No space left on device" >&2; exit 1'),
                       ("psql", f'cat > /dev/null 2>&1\n[ ! -f "{st}/down" ] || exit 2\necho 0'),
                       ("sleep", 'exec /bin/sleep $(awk "BEGIN { print $1 / 20 }")')):
        (bin_ / name).write_text(f"#!/bin/sh\n{does}\n")
        (bin_ / name).chmod(0o755)
    for d in (dbs, tmp_path / "out", st):
        d.mkdir()
    (dbs / "onenas").write_text("not to be touched")
    (tmp_path / "out" / "onenas-2026-12-20_0300.dump").write_text("PGDMP")
    (st / "backup-last-day").write_text(time.strftime("%Y-%m-%d"))           # no backup is due
    (st / "restore-request").write_text("onenas-2026-12-20_0300.dump")
    said = lambda: json.loads((st / "restore-status.json").read_text())
    there = lambda: sorted(f.name for f in dbs.iterdir())
    service = lambda: subprocess.Popen(["sh", BACKUP], env=env, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    p = service()
    try:
        _wait(lambda: (st / "down").exists(), "the restore was never begun")
        time.sleep(1)
        assert said()["state"] == "running" and there() == ["onenas", "onenas_restoring"]
        if restarted:                                                        # the NAS too, with the disk as full as before
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
            p = service()
            time.sleep(1)
            assert said()["state"] == "running" and there() == ["onenas", "onenas_restoring"]
        for name in ("restore-status.json.tmp", "restore-swap"):             # there's room again, and Postgres is back
            (st / name).rmdir()
        (st / "down").unlink()
        _wait(lambda: said()["state"] == "failed", "how the restore ended was never said")
        assert said()["message"] == ("The restore was interrupted when the backup service restarted, so nothing was changed. Start it again." if restarted else
                                     "The backup didn't restore, so nothing was changed: could not write to file: No space left on device"), said()
        _wait(lambda: there() == ["onenas"], "what was restored so far is still there")
    finally:
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()


def test_a_backup_that_really_is_running_is_still_that(tmp_path, monkeypatch):
    """A long one isn't shown as failed, and no second one is asked for beside it."""
    import signal
    env, st = _backup_env(tmp_path, ALIVE_EVERY="1"), tmp_path / "st"
    (tmp_path / "bin" / "pg_dump").write_text("#!/bin/sh\nexec /bin/sleep 60\n")
    p = subprocess.Popen(["sh", BACKUP], env={**env, "ONCE": ""}, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        _wait(lambda: (st / "backup-status.json").exists(), "no backup was begun")
        assert json.load(open(st / "backup-status.json")).get("busy") is True and (st / "backup-busy").exists()
        cl = _backups_page(tmp_path, monkeypatch)
        page = cl.get("/api/backups").json()["status"]
        assert page == {"state": "running", "message": "Backing up", "file": "", "bytes": 0, "at": page["at"]} and _backing_up(cl) == ["Backing up"]
        r = cl.post("/api/backups/run")
        assert r.status_code == 409 and r.json()["detail"] == "A backup is already running."
    finally:
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()
    # Cut short like that, its file is still there and so it's still "running", until the service starts again and says so
    assert cl.get("/api/backups").json()["status"]["state"] == "running"
    (st / "backup-last-day").write_text(time.strftime("%Y-%m-%d"))
    assert subprocess.run(["sh", BACKUP], env=env, capture_output=True, timeout=30).returncode == 0
    assert "interrupted" in cl.get("/api/backups").json()["status"]["message"] and not (st / "backup-busy").exists()
    # and what an older backup service says, which keeps no such file, is taken at its word as before
    (st / "backup-status.json").write_text('{"state":"running","message":"Backing up","file":"","bytes":0,"at":"2026-12-01T15:00:00Z"}')
    assert cl.get("/api/backups").json()["status"]["state"] == "running" and cl.post("/api/backups/run").status_code == 409


def test_a_check_whose_result_couldnt_be_written_down_is_said_once_it_can(tmp_path):
    """The same for the check of a backup: the page went on showing the one before it."""
    env, st = _backup_env(tmp_path, PGDATABASE="onenas"), tmp_path / "st"
    for name, does in (("createdb", f'mkdir "{st}/backup-verify.json.tmp"; echo "No space left on device" >&2; exit 1'), ("dropdb", "exit 0"),
                       ("sleep", 'exec /bin/sleep $(awk "BEGIN { print $1 / 20 }")')):             # its turns, a twentieth of the time
        (tmp_path / "bin" / name).write_text(f"#!/bin/sh\n{does}\n")
        (tmp_path / "bin" / name).chmod(0o755)
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "onenas-2026-12-20_0300.dump").write_text("PGDMP")
    st.mkdir()
    (st / "backup-last-day").write_text(time.strftime("%Y-%m-%d"))
    (st / "backup-verify.json").write_text('{"ok":true,"message":"Restored into a scratch database and read back","file":"onenas-2026-11-20_0300.dump","items":7,"at":"2026-11-20T03:00:09Z"}')
    (st / "verify-request").write_text("now")
    p = subprocess.Popen(["sh", BACKUP], env={**env, "ONCE": "", "PATH": env["PATH"]}, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        _wait(lambda: (st / "backup-verify.json.tmp").is_dir(), "the check never began")
        time.sleep(1)
        assert json.load(open(st / "backup-verify.json"))["items"] == 7      # nothing could be written
        (st / "backup-verify.json.tmp").rmdir()                                  # room again
        _wait(lambda: json.load(open(st / "backup-verify.json"))["ok"] is False, "what the check came to was never said")
        said = json.load(open(st / "backup-verify.json"))
        assert said["message"].startswith("Couldn't make a scratch database: ") and said["file"] == "onenas-2026-12-20_0300.dump", said
    finally:
        import signal
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()


# ---------------------------------------------------------------- adding a cloud drive
def _add(cl, **more):
    return cl.post("/api/cloud", json={"name": "GDrive", "type": "drive", "token": TOKEN, **more})


@pytest.mark.parametrize("dest, why", [
    ("_to_delete/Cloud", "OneNAS keeps that folder for itself"), ("_originals", "OneNAS keeps that folder for itself"), ("_originals/Drive", "OneNAS keeps that folder for itself"),
    (".onenas-versions/x", "OneNAS keeps that folder for itself"), ("Docs/.onenas-upload-1", "OneNAS keeps that folder for itself"),
    ("@eaDir/Cloud", "The NAS keeps that folder for itself"), ("Private/Cloud", "That's in a locked folder"),
    ("Docs/letter.txt", "Docs/letter.txt is a file, and files can only go into a folder"), ("Docs/letter.txt/Cloud", "Docs/letter.txt is a file, and files can only go into a folder")])
def test_a_cloud_drives_folder_cant_be_one_that_scans_pass_by(own, dest, why):
    """The folder on the NAS that a cloud drive is copied into could be typed as the Trash, the originals of scans or a hidden
    folder of OneNAS's own. Each copy then said it went well, and its files were nowhere in OneNAS: scans pass those by, and
    what's in the Trash's folder is cleared with it."""
    from onenas import cloud, db
    _write("Docs/letter.txt")
    with db.connect() as c:
        db.set_state(c, "locked_folders", json.dumps(["Private"]))
    r = _add(own, dest=dest)
    assert r.status_code == 400 and r.json()["detail"] == f"The NAS folder can't be {dest}. {why}", r.text
    with db.connect() as c:
        assert cloud.remotes(c) == []
    assert not os.path.lexists(_full(dest)) or dest == "Docs/letter.txt"       # and nothing was made for it


def test_a_cloud_drive_is_still_added_where_its_files_are_seen(own, monkeypatch):
    from onenas import cloud, db
    _write("Docs/letter.txt")
    with db.connect() as c:
        db.set_state(c, "drives", json.dumps([{"path": "/volume2", "name": "Vol2"}]))         # a drive that was added: its folders are places like any other
    for name, dest, at in (("GDrive", None, "Cloud/GDrive"), ("Second", "Docs/From the cloud", "Docs/From the cloud"), ("Third", "Vol2/Cloud", "Vol2/Cloud"),
                           ("Fourth", "/Docs//", "Docs")):
        r = _add(own, name=name, **({"dest": dest} if dest else {}))
        assert r.status_code == 200 and r.json()["dest"] == at, (name, r.text)
    # One that's on the list from before goes on as it did: it's for its owner to move
    with db.connect() as c:
        cloud.save_remotes(c, [{"name": "Old", "type": "drive", "token": json.loads(TOKEN), "folder": "", "dest": "_originals/Old", "id": "0ld"}])
    _copied(monkeypatch, lambda folder: _put(folder, "a.txt"))
    assert os.path.exists(_full("_originals/Old/a.txt"))
    assert [(d["name"], d["dest"], d["status"]["ok"]) for d in own.get("/api/connections").json()["cloud"]] == [("Old", "_originals/Old", True)]


@pytest.mark.parametrize("field, sent, why", [
    ("token", {"access_token": "a made-up token"}, "Paste the token rclone printed: it starts with { and ends with }"),
    ("token", 12345, "Paste the token rclone printed: it starts with { and ends with }"), ("token", ["x"], "Paste the token rclone printed: it starts with { and ends with }"),
    ("name", 7, "Name: letters, numbers, spaces, - and _ (up to 31)"), ("type", ["drive"], "Pick Google Drive, Dropbox or OneDrive"),
    ("dest", 7, "The NAS folder must be inside your OneNAS folder"), ("dest", ["Cloud"], "The NAS folder must be inside your OneNAS folder"),
    ("folder", {"a": 1}, "The folder in the cloud must be a path like Photos/2024, or nothing for all of it")])
def test_a_cloud_drive_with_something_that_isnt_text_is_refused_with_a_sentence(own, field, sent, why):
    """Both apps send text. A token sent as what it is, and not as the text that was pasted, was an Internal Server Error."""
    from fastapi.testclient import TestClient
    from onenas import api, cloud, db
    quiet = TestClient(api.app, raise_server_exceptions=False)
    assert quiet.post("/api/login", json={"password": TEST_PASSWORD}).status_code == 200
    r = _add(quiet, **{field: sent})
    assert r.status_code == 400 and r.json() == {"detail": why}, r.text
    with db.connect() as c:
        assert cloud.remotes(c) == []
    # and what a pasted one does is as it was, with the lines around it too
    r = _add(quiet, token=f"Paste the following into your remote machine --->\n{TOKEN}\n<---End paste", folder="/Photos/2024/")
    assert r.status_code == 200 and (r.json()["folder"], r.json()["dest"]) == ("Photos/2024", "Cloud/GDrive"), r.text


# ---------------------------------------------------------------- a cloud drive's copy that isn't through
def _rclone_program(tmp_path, monkeypatch, does):
    """A stand-in for the program itself, first on the PATH: `$4` is the drive it's asked to copy ("r_GDrive:"), `$5` the folder
    on the NAS. The real one tells what it has copied on its error output, a line for each file."""
    (tmp_path / "bin").mkdir(exist_ok=True)
    (tmp_path / "bin" / "rclone").write_text(f"#!/bin/sh\nsaid() {{ echo \"2026/12/25 03:00:00 INFO  : $*\" >&2; }}\n{does}\n")
    (tmp_path / "bin" / "rclone").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")


def _last_copies(cl):
    return {d["name"]: d["status"] for d in cl.get("/api/connections").json()["cloud"]}


def test_a_cloud_copy_that_isnt_through_in_its_six_hours_isnt_called_failed(own, tmp_path, monkeypatch):
    """The first copy of a large drive takes days, and each round is stopped after six hours, so that the other drives get their
    turn. The page said "Last copy failed: took longer than 6 hours" in red each time, and that nothing was copied."""
    from onenas import cloud, db
    for name in ("GDrive", "Huge", "Work"):
        assert _add(own, name=name).status_code == 200
    _rclone_program(tmp_path, monkeypatch, """case $4 in
r_GDrive:) echo x > "$5/a.jpg"; said "Trip/a.jpg: Copied (new)"; said "film.mkv: Multi-thread Copied (new)"; said "b.txt: Copied (replaced existing)"
           [ -f "$5/through" ] || exec sleep 30;;
r_Huge:) exec sleep 30;;
r_Work:) said "c.txt: Copied (new)";;
esac""")
    real = cloud._rclone
    monkeypatch.setattr(cloud, "_rclone", lambda args, conf, timeout: real(args, conf, 1))         # the six hours are over sooner here
    with db.connect() as c:
        cloud.sync_all(c)
    went = _last_copies(own)
    # what came is there and counted, and it isn't a failure: the next copy goes on with the rest
    assert {k: went["GDrive"].get(k) for k in ("ok", "copied", "error", "more")} == {"ok": True, "copied": 3, "error": None, "more": True}
    # Nothing at all in that time is one: a file that takes longer than that begins anew at each copy, and never gets through
    assert {k: went["Huge"].get(k) for k in ("ok", "copied", "error", "more")} == {"ok": False, "copied": 0, "error": "took longer than 6 hours", "more": None}
    assert went["Work"]["ok"] and went["Work"]["copied"] == 1 and "more" not in went["Work"]                # and the ones after it had their turn
    # the copy that gets to the end says so
    _put(_full("Cloud/GDrive"), "through")
    with db.connect() as c:
        cloud.sync_all(c)
    went = _last_copies(own)
    assert went["GDrive"]["ok"] and went["GDrive"]["copied"] == 3 and "more" not in went["GDrive"]


class _Copying:
    """A copy of the cloud drives under way, as the process does it that copies them (intake.cloud_loop)."""

    def __init__(self, tmp_path):
        import threading
        from onenas import cloud, db

        def copies():
            with db.connect() as c:
                cloud.sync_all(c)
        self.enough, self.thread = tmp_path / "enough", threading.Thread(target=copies, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def ends(self, within=6.0):
        self.thread.join(within)
        return not self.thread.is_alive()

    def __exit__(self, *exc):
        self.enough.touch()                                     # the stand-in goes on until then, if nobody ends it
        self.thread.join(20)


def _brought(folder="Cloud/GDrive"):
    return sorted(os.listdir(_full(folder))) if os.path.isdir(_full(folder)) else []


@pytest.fixture()
def many_files(own, tmp_path, monkeypatch):
    """Two cloud drives, and a stand-in for rclone that brings the first one's files one after the other for half a minute."""
    from onenas import cloud
    for name in ("GDrive", "Work"):
        assert _add(own, name=name).status_code == 200
    _rclone_program(tmp_path, monkeypatch, f"""case $4 in
r_GDrive:) sed -n 's/.*"access_token": "\\([^"]*\\)".*/\\1/p' "$2" >> '{tmp_path}/tokens'; n=0
           while [ $n -lt 300 ] && [ ! -f '{tmp_path}/enough' ]; do n=$((n + 1)); echo x > "$5/$n.jpg"; said "$n.jpg: Copied (new)"; sleep 0.1; done;;
r_Work:) echo x > "$5/c.txt"; said "c.txt: Copied (new)";;
esac""")
    monkeypatch.setattr(cloud, "LOOK_EVERY", 0.2, raising=False)
    return own


def test_a_cloud_drive_removed_during_its_copy_is_copied_no_further(many_files, tmp_path):
    """"Stop copying GDrive?" took it off the list, and its copy went on to the end, for up to six hours: its files kept coming."""
    with _Copying(tmp_path) as copy:
        _wait(lambda: "3.jpg" in _brought(), "the copy never began")
        assert many_files.delete("/api/cloud/GDrive").status_code == 200
        assert copy.ends(), f"the drive is off the list, and its files keep coming: {len(_brought())} by now"
    came = _brought()
    time.sleep(0.5)
    assert _brought() == came and {"1.jpg", "2.jpg", "3.jpg"} <= set(came) and len(came) < 300      # what had come stays, and that's all
    # the drives after it are copied as ever, and nothing is said of one that isn't there
    went = _last_copies(many_files)
    assert list(went) == ["Work"] and went["Work"]["ok"] and _brought("Cloud/Work") == ["c.txt"]


def test_a_cloud_drive_connected_again_during_its_copy_isnt_filled_from_the_old_one(many_files, tmp_path):
    """The first try was the wrong account, say: the right one is connected under the same name while the wrong one's files come."""
    from onenas import cloud, db
    with _Copying(tmp_path) as copy:
        _wait(lambda: "3.jpg" in _brought(), "the copy never began")
        many_files.delete("/api/cloud/GDrive")
        assert _add(many_files, token=json.dumps({"access_token": "the right one's"})).status_code == 200
        assert copy.ends(), "the wrong account's files keep coming"
    assert _last_copies(many_files)["GDrive"] is None                                        # it hasn't been copied yet
    (tmp_path / "enough").touch()                                                            # and the next copy is of the right one
    with db.connect() as c:
        cloud.sync_all(c)
        assert next(r for r in cloud.remotes(c) if r["name"] == "GDrive")["token"] == {"access_token": "the right one's"}
    assert (tmp_path / "tokens").read_text().splitlines() == ["a made-up token", "the right one's"]
    assert _last_copies(many_files)["GDrive"]["ok"] is True


def test_a_cloud_copy_goes_on_while_the_database_is_away(many_files, tmp_path, monkeypatch):
    """It's restarted in the middle of a copy, for an update of its own: that says nothing about the drive."""
    import psycopg
    from onenas import cloud
    real, asked = cloud._on_the_list, []

    def looked(conn, r):
        asked.append(r["name"])
        if r["name"] == "GDrive" and asked.count("GDrive") < 4:
            raise psycopg.OperationalError("the connection is closed")
        return real(conn, r)
    monkeypatch.setattr(cloud, "_on_the_list", looked)
    with _Copying(tmp_path) as copy:
        _wait(lambda: asked.count("GDrive") >= 6, "it isn't looked at whether the drive is still there")
        (tmp_path / "enough").touch()
        assert copy.ends()
    went = _last_copies(many_files)
    assert went["GDrive"]["ok"] and "more" not in went["GDrive"] and went["GDrive"]["copied"] == len(_brought())


def test_a_cloud_copy_still_has_its_six_hours_and_no_more(many_files, tmp_path, monkeypatch):
    from onenas import cloud
    monkeypatch.setattr(cloud, "COPY_FOR", 1)
    with _Copying(tmp_path) as copy:
        assert copy.ends(), "one drive holds up the others"
    came, went = _brought(), _last_copies(many_files)
    time.sleep(0.5)
    assert _brought() == came and 0 < len(came) < 300
    assert went["GDrive"]["more"] is True and went["GDrive"]["ok"] and went["GDrive"]["copied"] >= len(came) - 1 and went["Work"]["ok"]


LINUX = os.path.isdir("/proc/self/fd")          # where the system tells which files a program has open: on the NAS it does


@pytest.mark.parametrize("done", [True, False])
def test_a_cloud_copy_is_ended_between_two_files(own, tmp_path, monkeypatch, caplog, done):
    """rclone (1.60, which the image has) writes a file under its own name from the start. Ended in the middle of one, half of it
    stayed there looking like all of it, for good: with the drive off the list no other copy puts it right."""
    from onenas import cloud
    assert _add(own).status_code == 200
    _rclone_program(tmp_path, monkeypatch, f"""touch '{tmp_path}/writing'; exec 3> "$5/film.mkv"; printf 'the first half, ' >&3; touch '{tmp_path}/half'
while [ ! -f '{tmp_path}/go-on' ] && [ ! -f '{tmp_path}/enough' ]; do sleep 0.05; done
printf 'and the rest' >&3; exec 3>&-; rm '{tmp_path}/writing'; said "film.mkv: Copied (new)"
while [ ! -f '{tmp_path}/enough' ]; do sleep 0.05; done""")
    monkeypatch.setattr(cloud, "LOOK_EVERY", 0.2, raising=False)
    monkeypatch.setattr(cloud, "END_WITHIN", 10 if done else 0.5, raising=False)
    real = getattr(cloud, "_at_files", None)

    def at_files(p):
        at = real(p) if LINUX else ["Cloud/GDrive/film.mkv"] * (tmp_path / "writing").exists()
        if at and done:                                             # it's asked in the middle of the film: now the rest of it comes
            (tmp_path / "go-on").touch()
        return at
    monkeypatch.setattr(cloud, "_at_files", at_files, raising=False)
    with _Copying(tmp_path) as copy:
        _wait(lambda: (tmp_path / "half").exists(), "the copy never began")
        assert own.delete("/api/cloud/GDrive").status_code == 200
        assert copy.ends(), "the drive is off the list, and its copy goes on"
        film = open(_full("Cloud/GDrive/film.mkv")).read()
    assert film == ("the first half, and the rest" if done else "the first half, ")          # a file that takes too long is not waited for
    assert ("in the middle of Cloud/GDrive/film.mkv. Only a part" in caplog.text) is not done         # but the log says which it was


@pytest.mark.parametrize("under_way", [True, False])
def test_copy_now_that_a_restart_cut_off_begins_again_by_itself(own, monkeypatch, under_way):
    """An update, or another choice of volumes, restarts the process that copies. What was asked for with Copy now was forgotten
    then, until the next round of copies, hours later."""
    from types import SimpleNamespace
    from onenas import cloud, db, intake
    assert _add(own).status_code == 200
    with db.connect() as c:                                         # the last round was a moment ago, and Copy now has been taken up
        for key, value in (("cloud_last", str(int(time.time()))), ("cloud_requested", "0"), ("cloud_running", "1" if under_way else "0")):
            db.set_state(c, key, value)
    waits, copies = [], []

    class Enough(Exception):
        pass

    def sleep(seconds):
        waits.append(seconds)
        if waits.count(60) >= 3:
            raise Enough
    monkeypatch.setattr(intake, "time", SimpleNamespace(sleep=sleep, time=time.time))
    monkeypatch.setattr(cloud, "sync_all", lambda conn: copies.append(len(waits)))
    with pytest.raises(Enough):
        intake.cloud_loop()
    assert copies == ([1] if under_way else [])                     # once, after the first wait
    assert own.get("/api/connections").json()["cloud_running"] is False
