"""Fixes to the off-site copy of the folders you choose: a volume's folder name that another disk gets, what a copy leaves out,
a folder that can't be copied, files that change meanwhile, links, a hold, folders put back, and what's said of it all.
Nothing here reaches a network: test_fixes_x15's stand-in does rclone's work, with a folder for the storage."""
import json
import os
import shutil

from test_fixes_x15 import NAS, Volume, _choose, _file, _night, cl, there  # noqa: F401  (cl and there are fixtures)


# ---------------------------------------------------------------- another disk under a volume's folder name
def _nas_with_volumes(monkeypatch, tmp_path):
    """The main folder is on /volume1, X15Disk is the volume at /volume2, and /volume3 is there to be chosen."""
    monkeypatch.setenv("NAS_ROOT", "/volume1/data")
    state = tmp_path / "state"
    (state / "storage" / "checked").write_text("2026-12-24T09:00:00Z")
    (state / "storage" / "mountinfo").write_text("22 1 179:1 / / rw - ext4 /dev/mmcblk0p1 rw\n30 22 8:1 / /volume1 rw - ext4 /dev/sda1 rw\n"
                                                 "40 22 8:17 / /volume2 rw - ext4 /dev/sdb1 rw\n41 22 8:33 / /volume3 rw - ext4 /dev/sdc1 rw\n")
    return Volume(monkeypatch)


def _goes_to(cl, tmp_path, path, started=True):
    """X15Disk's folder name is given to the volume at `path` in Drives & folders. started: the updater has started OneNAS
    again with it, so that's what is mounted there from now on."""
    assert cl.post("/api/storage/drives", json={"drives": [{"path": path, "name": "X15Disk"}]}).status_code == 200
    if started:
        state = tmp_path / "state"
        (state / "drives-applied").write_text(json.loads((state / "drives.json").read_text())["digest"])
        (state / "drives.compose.yml").write_text(json.dumps({"services": {s: {"volumes": [{"type": "bind", "source": path, "target": "/data/X15Disk"}]}
                                                                           for s in ("web", "worker", "intake")}}))


def _of_the_disk(there, where="files:current"):
    return there.has(f"{where}/X15Disk") if os.path.isdir(there.path(f"{where}/X15Disk")) else []


def _history(cl, starts):
    """What History has of it, newest first."""
    return [a["detail"] for a in cl.get("/api/activity").json()["rows"] if a["detail"].startswith(starts)]


def test_another_disk_under_a_volumes_name_keeps_the_copy_of_the_one_before(cl, there, monkeypatch, tmp_path):
    """The disk broke, and the new one got its folder name. What's gone with the old one no longer counts as deleted, so nothing
    held the copy any more: the night's copy followed the new disk, all of the old one's files off-site became that night's
    deleted files, and 30 days later they were gone. They were the only copy left."""
    from onenas import changes, config, db, scanner
    disk = _nas_with_volumes(monkeypatch, tmp_path)
    for i in range(30):
        _file(f"X15Disk/Photos/{i:02}.jpg")
    _choose(cl, "X15Disk", "X15/Docs")
    with db.connect() as c:
        scanner.scan(c)
    assert _night(cl)[0]
    old = _of_the_disk(there)
    assert len(old) == 32 and there.has("files:versions") == []

    # the updater has started OneNAS with the new disk, which has its first file
    _goes_to(cl, tmp_path, "/volume3")
    shutil.rmtree(disk.top)
    _file("X15Disk/New/the first file on the new disk.txt")
    monkeypatch.setattr(config, "MASS_CHANGE", 5)
    with db.connect() as c:
        scanner.scan(c)
        assert changes.watch(c) is None and changes.held(c) is None        # nobody deleted them: that's no alarm, as before
    went, page = _night(cl)
    now = _of_the_disk(there)
    assert went and set(old) <= set(now), f"{len(set(old) - set(now))} of the old disk's {len(old)} files left the copy, for that night's deleted files"
    assert now == sorted([*old, "New/the first file on the new disk.txt"]) and there.has("files:versions") == []
    # the page says so, in the words of the copy for the iPhone app, and names the volume for the web app's button
    assert page["other_disk"] == ["X15Disk"] and page["status"]["state"] == "done" and page["status"]["check"]["ok"]
    assert page["status"]["message"].startswith("Copied 2 folders in ") and page["status"]["message"].endswith(
        ". Much of what was copied of X15Disk before isn't on it now. That may be another disk, so nothing is cleared out of that copy, "
        "and what's there now is added to it, until you press “The old files may go” in the web app (Settings → Backups)")
    assert _history(cl, "Off-site:") == ["Off-site: much of what was copied of X15Disk isn't on it now, so nothing is cleared out of its copy"]

    # it stays that way, whatever comes onto the new disk and goes from it, until the owner says the old one's files may go
    for i in range(40):
        _file(f"X15Disk/New/{i:02}.txt")
    assert _night(cl)[0]
    os.unlink(f"{NAS}/X15Disk/New/00.txt")
    went, page = _night(cl)
    assert went and set(old) <= set(_of_the_disk(there)) and "New/00.txt" in _of_the_disk(there) and page["other_disk"] == ["X15Disk"]
    r = cl.post("/api/offsite/files/follow", json={"volumes": ["Nope"]})
    assert r.status_code == 400 and cl.get("/api/offsite/files").json()["other_disk"] == ["X15Disk"]
    assert cl.post("/api/offsite/files/follow", json={"volumes": ["X15Disk"]}).json() == {"ok": True}
    page = cl.get("/api/offsite/files").json()
    assert page["other_disk"] == [] and page["status"]["message"].startswith("Copied 2 folders in ") and page["status"]["message"].endswith(" s")
    assert _history(cl, "Off-site: what")[0] == "Off-site: what isn't on X15Disk any more may go from the copy there"
    went, page = _night(cl)
    today = f"files:versions/{os.listdir(there.path('files:versions'))[0]}"
    assert went and _of_the_disk(there) == sorted(["New/the first file on the new disk.txt", *(f"New/{i:02}.txt" for i in range(1, 40))])
    assert _of_the_disk(there, today) == sorted([*old, "New/00.txt"])              # kept for the days set, like anything deleted
    assert there.has("files:current/X15") == ["Docs/a.txt"]


def test_until_onenas_has_started_with_the_other_place_nothing_is_decided(cl, there, monkeypatch, tmp_path):
    """The updater starts OneNAS with the new choice a moment later, or not at all when Docker refuses it. Until then the disk
    from before is what's there: looked at now, its files would all be found, and the next night's copy would follow the new one."""
    disk = _nas_with_volumes(monkeypatch, tmp_path)
    _choose(cl, "X15Disk")
    assert _night(cl)[0]
    old = _of_the_disk(there)
    _goes_to(cl, tmp_path, "/volume3", started=False)
    os.unlink(f"{NAS}/X15Disk/Film/a.mkv")
    went, page = _night(cl)                          # only added to meanwhile, and the storage isn't asked what it has
    assert went and _of_the_disk(there) == old and there.has("files:versions") == [] and page["other_disk"] == []
    assert not [a for a, _ in there.asked if a[0] == "lsf" and a[1].startswith("files:current/")]
    _goes_to(cl, tmp_path, "/volume3")
    shutil.rmtree(disk.top)
    _file("X15Disk/New/a.txt")
    went, page = _night(cl)
    assert went and _of_the_disk(there) == sorted([*old, "New/a.txt"]) and there.has("files:versions") == [] and page["other_disk"] == ["X15Disk"]


def test_the_same_stick_at_another_place_is_copied_as_ever(cl, there, monkeypatch, tmp_path):
    """A stick that comes up somewhere else after it was plugged in again goes on under its name: its files are all there, so
    its copy is as the stick is, without what was deleted from it."""
    _nas_with_volumes(monkeypatch, tmp_path)
    for i in range(30):
        _file(f"X15Disk/Photos/{i:02}.jpg")
    _choose(cl, "X15Disk")
    assert _night(cl)[0]
    old = _of_the_disk(there)
    _goes_to(cl, tmp_path, "/volume3")
    os.unlink(f"{NAS}/X15Disk/Photos/00.jpg")
    _file("X15Disk/Photos/new.jpg")
    for _ in range(2):
        went, page = _night(cl)
        assert went and page["other_disk"] == [] and page["status"]["message"].endswith(" s")
        assert _of_the_disk(there) == sorted([*old[:1], *old[2:], "Photos/new.jpg"])
        assert [f.split("/", 2)[2] for f in there.has("files:versions")] == ["Photos/00.jpg"]
    # asked once: the storage isn't asked what it has of the volume every night
    assert len([a for a, _ in there.asked if a[0] == "lsf" and a[1].startswith("files:current/X15Disk")]) == 3


def test_a_stick_with_its_files_deep_down_is_told_to_be_the_same(cl, there, monkeypatch, tmp_path):
    """Years of photos, a folder for each day: gone through from the top, the folders the storage is asked for were used up
    before the first file was met."""
    from onenas import offsite_files
    _nas_with_volumes(monkeypatch, tmp_path)
    for year in range(2019, 2027):
        for month in range(1, 13):
            for day in (3, 17):
                _file(f"X15Disk/Photos/{year}/{month:02}/{day:02}/a.jpg")
                _file(f"X15Disk/Photos/{year}/{month:02}/{day:02}/b.jpg")
    _choose(cl, "X15Disk/Photos")
    assert _night(cl)[0]
    _goes_to(cl, tmp_path, "/volume3")
    os.unlink(f"{NAS}/X15Disk/Photos/2019/01/03/a.jpg")
    went, page = _night(cl)
    asked = [a[1] for a, _ in there.asked if a[0] == "lsf" and a[1].startswith("files:current/")]
    assert went and page["other_disk"] == [] and 0 < len(asked) <= offsite_files.LOOKS and len(set(asked)) == len(asked)
    assert [f.split("/", 2)[2] for f in there.has("files:versions")] == ["Photos/2019/01/03/a.jpg"]


def test_a_volume_thats_new_on_the_list_is_copied_as_ever(cl, there, monkeypatch, tmp_path):
    """Nothing of it is off-site yet, so there's nothing to keep: its copy is as the volume is from the first night on."""
    from onenas import db, offsite_files
    disk = _nas_with_volumes(monkeypatch, tmp_path)
    shutil.rmtree(disk.top)
    with db.connect() as c:
        db.set_state(c, "drives", "[]")
    _goes_to(cl, tmp_path, "/volume2")              # as Drives & folders adds it
    disk.comes()
    _choose(cl, "X15Disk")
    with db.connect() as c:
        assert list(offsite_files._others(c)["asked"]) == ["X15Disk"]
    for _ in range(2):
        went, page = _night(cl)
        assert went and page["other_disk"] == [] and _of_the_disk(there) == ["Film/a.mkv", "Photos/b.jpg"]
    with db.connect() as c:
        assert offsite_files._others(c) == {"asked": {}, "kept": []}
    os.unlink(f"{NAS}/X15Disk/Film/a.mkv")
    assert _night(cl)[0] and _of_the_disk(there) == ["Photos/b.jpg"]
    assert [f.split("/", 2)[2] for f in there.has("files:versions")] == ["Film/a.mkv"]


def test_a_new_disk_with_a_part_of_the_old_ones_files_keeps_the_rest_there_too(cl, there, monkeypatch, tmp_path):
    """Three in four of the old disk's files could be saved to the new one. That's most of them, and no proof that it's the same
    disk: the ones that couldn't be saved are off-site and nowhere else."""
    disk = _nas_with_volumes(monkeypatch, tmp_path)
    for i in range(40):
        _file(f"X15Disk/Photos/{i:02}.jpg")
    _choose(cl, "X15Disk/Photos")
    assert _night(cl)[0]
    _goes_to(cl, tmp_path, "/volume3")
    shutil.rmtree(disk.top)
    for i in range(30):
        _file(f"X15Disk/Photos/{i:02}.jpg")
    went, page = _night(cl)
    assert went and page["other_disk"] == ["X15Disk"] and len(_of_the_disk(there)) == 41 and there.has("files:versions") == []


def test_another_account_cant_say_that_the_old_disks_files_may_go(cl, there, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from onenas import api, auth, db, offsite_files
    disk = _nas_with_volumes(monkeypatch, tmp_path)
    _choose(cl, "X15Disk")
    assert _night(cl)[0]
    _goes_to(cl, tmp_path, "/volume3")
    shutil.rmtree(disk.top)
    _file("X15Disk/New/a.txt")
    assert _night(cl)[0] and cl.get("/api/offsite/files").json()["other_disk"] == ["X15Disk"]
    assert cl.post("/api/accounts", json={"name": "Kim", "password": "Another-Strong-Pass-88", "role": "editor"}).status_code == 200
    auth.reset_limits()
    kim = TestClient(api.app)
    assert kim.post("/api/login", json={"name": "Kim", "password": "Another-Strong-Pass-88"}).status_code == 200
    assert kim.post("/api/offsite/files/follow", json={"volumes": ["X15Disk"]}).status_code == 403
    with db.connect() as c:
        assert offsite_files._others(c)["kept"] == ["X15Disk"]
