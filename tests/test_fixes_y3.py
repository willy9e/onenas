"""Fixes to drives and volumes, the cloud drives, the backups and putting one back: which disk a volume is, who owns what OneNAS
brings onto the NAS, and what the backup service says of itself. Each test failed before its fix."""
import json
import os
import shutil
import time

import pytest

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
        monkeypatch.setattr(storage, "_asked", time.time() - storage.LOOK_WAIT - 1)
        assert storage.offline(c) == []
    page = cl.get("/api/storage").json()
    assert page["pending"] is False and page["offline"] == []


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
