"""Fixes to the off-site copy of the folders you choose: a volume's folder name that another disk gets, what a copy leaves out,
a folder that can't be copied, files that change meanwhile, links, a hold, folders put back, and what's said of it all.
Nothing here reaches a network: test_fixes_x15's stand-in does rclone's work, with a folder for the storage."""
import json
import os
import shutil
import sys
import threading
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from test_fixes_x15 import NAS, Rclone, Volume, _choose, _file, _night, _until, cl  # noqa: F401  (cl is a fixture)


class Storage(Rclone):
    """The stand-in for rclone, which here also knows --delete-excluded by rclone's manual: what a pattern leaves out goes from
    the copy then like anything else that's gone from the folder, to --backup-dir."""

    def _does(self, what, *rest):
        self.clears_left_out, self.all_the_way_down = "--delete-excluded" in rest, "--recursive" in rest
        return super()._does(what, *rest)

    def _lsf(self, plain, opts):
        listed = super()._lsf(plain, opts)
        return self._lines(self.path(plain[0]), self.has(plain[0]), opts) if self.all_the_way_down else listed          # only ever asked with --files-only

    buckets = False                 # storage by buckets (S3), which knows no folders: it says nothing of what isn't there, and that's no error

    def _hashsum(self, plain, opts):
        return "" if self.buckets and not os.path.isfile(self.path(plain[1])) else super()._hashsum(plain, opts)

    def _sync(self, plain, opts, clears=True):
        if clears and self.clears_left_out:
            dst, old = self.path(plain[1]), self.path(opts["--backup-dir"])
            for rel in self.has(plain[1]):
                if any(r.search(rel) for r in opts["--exclude"]):
                    os.makedirs(os.path.dirname(os.path.join(old, rel)), exist_ok=True)
                    os.replace(os.path.join(dst, rel), os.path.join(old, rel))
        return super()._sync(plain, opts, clears)


@pytest.fixture()
def there(tmp_path, monkeypatch):
    """Where copies go to: a folder, with the stand-in for rclone in front of it (as test_fixes_x15's, which cl asks for by this name)."""
    from onenas import offsite
    (tmp_path / "there").mkdir()
    stands_in = Storage(tmp_path / "there")
    stands_in.real = offsite._rclone
    monkeypatch.setattr(offsite, "_rclone", stands_in)
    return stands_in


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


def _its_the_new_one(cl, tmp_path):
    """"It's the new “X15Disk”" is pressed in Drives & folders, for the disk that's at /volume2 now, and OneNAS has started again."""
    assert cl.post("/api/storage/drives", json={"drives": [{"path": "/volume2", "name": "X15Disk", "other": True}]}).status_code == 200
    state = tmp_path / "state"
    (state / "drives-applied").write_text(json.loads((state / "drives.json").read_text())["digest"])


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
        ". What's in X15Disk may be another disk's now: when OneNAS looked, not all of what was copied of it before was in it, or only as an older "
        "version. So nothing is cleared out of its copy. What's there now is added to it, and files that this replaces are kept as earlier versions, "
        "until you press “The old files may go” in the web app (Settings → Backups)")
    assert _history(cl, "Off-site:") == [
        "Off-site: not all of what was copied of X15Disk is in it now, or only as an older version, so nothing is cleared out of its copy"]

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
    assert _history(cl, "Off-site: what")[0] == "Off-site: what isn't in X15Disk any more may go from the copy there"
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
    there.asked.clear()                              # (on its first night it's looked once whether something of a folder is there already)
    _goes_to(cl, tmp_path, "/volume3", started=False)
    os.unlink(f"{NAS}/X15Disk/Film/a.mkv")
    went, page = _night(cl)                          # only added to meanwhile, and the storage isn't asked what it has
    assert went and _of_the_disk(there) == old and there.has("files:versions") == [] and page["other_disk"] == []
    assert not [a for a, _ in there.asked if a[0] == "lsf" and a[-1].startswith("files:current/")]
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
    there.asked.clear()
    _goes_to(cl, tmp_path, "/volume3")
    os.unlink(f"{NAS}/X15Disk/Photos/00.jpg")
    _file("X15Disk/Photos/new.jpg")
    for _ in range(2):
        went, page = _night(cl)
        assert went and page["other_disk"] == [] and page["status"]["message"].endswith(" s")
        assert _of_the_disk(there) == sorted([*old[:1], *old[2:], "Photos/new.jpg"])
        assert [f.split("/", 2)[2] for f in there.has("files:versions")] == ["Photos/00.jpg"]
    # asked once: the storage isn't asked what it has of the volume every night
    assert len([a for a, _ in there.asked if a[0] == "lsf" and a[-1].startswith("files:current/X15Disk")]) == 3


def test_a_stick_with_its_files_deep_down_is_told_to_be_the_same(cl, there, monkeypatch, tmp_path):
    """Years of photos, a folder for each day: the storage isn't asked for each of those by itself, only for each year."""
    _nas_with_volumes(monkeypatch, tmp_path)
    for year in range(2019, 2027):
        for month in range(1, 13):
            for day in (3, 17):
                _file(f"X15Disk/Photos/{year}/{month:02}/{day:02}/a.jpg")
                _file(f"X15Disk/Photos/{year}/{month:02}/{day:02}/b.jpg")
    _choose(cl, "X15Disk/Photos")
    assert _night(cl)[0]
    there.asked.clear()
    _goes_to(cl, tmp_path, "/volume3")
    os.unlink(f"{NAS}/X15Disk/Photos/2019/01/03/a.jpg")
    went, page = _night(cl)
    asked = [a[-1] for a, _ in there.asked if a[0] == "lsf" and a[-1].startswith("files:current/")]
    assert went and page["other_disk"] == [] and len(asked) == 9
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
        assert (o := offsite_files._others(c))["asked"] == {} == o["kept"]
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


@pytest.mark.parametrize("couldnt_be_read", ["a small folder", "a few files here and there"])
def test_a_new_disk_with_nearly_all_of_the_old_ones_files_keeps_the_rest_there_too(cl, there, monkeypatch, tmp_path, couldnt_be_read):
    """The old disk was failing, and all that could still be read of it was saved to the new one: 390 of 400 files or so. The few that
    couldn't be are the very ones that are off-site and nowhere else, and they went for being so few."""
    disk = _nas_with_volumes(monkeypatch, tmp_path)
    files = [f"Photos/{year}/{i:02}.jpg" for year in range(2010, 2023) for i in range(30)] + [f"Papers/Taxes/{i:02}.pdf" for i in range(10)]
    for rel in files:
        _file(f"X15Disk/{rel}")
    _choose(cl, "X15Disk")
    assert _night(cl)[0]
    old = _of_the_disk(there)
    _goes_to(cl, tmp_path, "/volume3")
    lost = files[-10:] if couldnt_be_read == "a small folder" else files[7:390:50]
    for rel in lost:
        os.unlink(f"{disk.top}/{rel}")
    if couldnt_be_read == "a small folder":
        shutil.rmtree(f"{disk.top}/Papers")
    went, page = _night(cl)
    assert there.has("files:versions") == [], f"the {len(lost)} files that are nowhere else left the copy, for that night's deleted files"
    assert went and page["other_disk"] == ["X15Disk"] and _of_the_disk(there) == old


def test_what_tells_a_disk_isnt_what_comes_and_goes_on_every_disk(cl, there, monkeypatch, tmp_path):
    """The same stick at another place: what an older OneNAS sent there of the NAS's own (a snapshot that's gone by now), caches in hidden
    folders, and names that rclone can only write its own way aren't looked for."""
    _nas_with_volumes(monkeypatch, tmp_path)
    for i in range(40):
        _file(f"X15Disk/Photos/{i:02}.jpg")
        _file(f"X15Disk/me/.cache/thumbnails/{i:02}.png")
    _file("X15Disk/@home/kim/letter.txt")
    _choose(cl, "X15Disk")
    assert _night(cl)[0]
    not_here = [f"#snapshot/GMT-2026.12.01-03.00.01/Photos/{i:02}.jpg" for i in range(20)] + [f"@anything of the NAS's/{i}.bin" for i in range(20)]
    not_here += [f"Photos/@eaDir/{i:02}.jpg/SYNOFILE_THUMB_M.jpg" for i in range(20)] + [f"Photos/gro‛DF {i}.jpg" for i in range(20)] + ["Photos/Icon", "Photos/.DS_Store", "Photos/._00.jpg"]
    for rel in not_here:
        p = there.path(f"files:current/X15Disk/{rel}")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write("sent there once")
    _goes_to(cl, tmp_path, "/volume3")
    shutil.rmtree(f"{NAS}/X15Disk/me/.cache")
    went, page = _night(cl)
    assert went and page["other_disk"] == []
    # the home folders are yours, and count
    for i in range(8):
        _file(f"X15Disk/@home/kim/{i}.txt")
    assert _night(cl)[0]
    _goes_to(cl, tmp_path, "/volume2")
    shutil.rmtree(f"{NAS}/X15Disk/@home")
    assert _night(cl)[1]["other_disk"] == ["X15Disk"]


def test_a_copy_with_nothing_but_hidden_files_is_kept_too(cl, there, monkeypatch, tmp_path):
    """Hidden files were passed over in the look at whose copy it is, and with nothing else in it that went for a copy that's all on
    the new disk."""
    disk = _nas_with_volumes(monkeypatch, tmp_path)
    shutil.rmtree(disk.top)
    _file("X15Disk/me/.ssh/id_ed25519", "the only one")
    _file("X15Disk/me/.config/app/settings.json")
    _choose(cl, "X15Disk/me")
    assert _night(cl)[0]
    old = _of_the_disk(there)
    _goes_to(cl, tmp_path, "/volume3")
    shutil.rmtree(disk.top)
    _file("X15Disk/me/new.txt")
    went, page = _night(cl)
    assert went and page["other_disk"] == ["X15Disk"] and _of_the_disk(there) == sorted([*old, "me/new.txt"]) and there.has("files:versions") == []


def test_a_file_of_the_old_disk_that_the_new_ones_took_the_place_of_is_kept_as_well(cl, there, monkeypatch, tmp_path):
    """A camera begins at IMG_0001 again, and a letter comes back from an older backup: the old disk's own go to that night's earlier
    versions then. Those were gone after the days set, while the page said that nothing is cleared out of the copy."""
    from onenas import config, offsite_files
    monkeypatch.setattr(config, "FILES_OFFSITE_DAYS", 30)
    later = [0]

    class Day(date):
        @classmethod
        def today(cls):
            return date.today() + timedelta(days=later[0])
    monkeypatch.setattr(offsite_files, "date", Day)
    nights = lambda: sorted(os.listdir(there.path("files:versions")))
    disk = _nas_with_volumes(monkeypatch, tmp_path)
    for i in range(20):
        _file(f"X15Disk/DCIM/IMG_{i:04}.jpg", f"the old disk's photo {i}")
    _choose(cl, "X15Disk", "X15/Docs")
    assert _night(cl)[0]
    os.makedirs(there.path("files:versions/2020-01-01/X15/Docs"))                 # a night from long before
    _goes_to(cl, tmp_path, "/volume3")
    shutil.rmtree(disk.top)
    _file("X15Disk/DCIM/IMG_0001.jpg", "a photo of today")
    went, page = _night(cl)
    that_night = date.today().isoformat()
    old_one = there.path(f"files:versions/{that_night}/X15Disk/DCIM/IMG_0001.jpg")
    assert went and page["other_disk"] == ["X15Disk"] and nights() == [that_night]            # the one from long before went, as ever
    assert open(old_one).read() == "the old disk's photo 1" and page["status"]["versions_removed"] == 1
    later[0] = 45
    assert _night(cl)[0] and os.path.exists(old_one), "45 days later it was gone, and it was nowhere else"
    assert cl.post("/api/offsite/files/follow", json={"volumes": ["X15Disk"]}).status_code == 200
    went, page = _night(cl)
    now = Day.today().isoformat()
    assert went and page["status"]["versions_removed"] == 1 and nights() == [now]                # the owner said so: that night goes, and tonight's has the rest
    assert len(there.has(f"files:versions/{now}/X15Disk")) == 21


def test_while_it_looks_whose_copy_it_is_the_page_says_so(cl, there, monkeypatch, tmp_path):
    """The look takes a while with a big volume, and all that time the page had the last night's word: whoever pressed Copy now saw
    nothing begin, and the page didn't go on asking."""
    _nas_with_volumes(monkeypatch, tmp_path)
    _choose(cl, "X15Disk")
    assert _night(cl)[0]
    _goes_to(cl, tmp_path, "/volume3")
    said = []

    def looks(args):
        if args[0] == "lsf" and args[-1].startswith("files:current/X15Disk"):
            st = cl.get("/api/offsite/files").json()["status"]
            said.append((st["state"], st["message"], st["folders"]))
    there.meanwhile = looks
    assert _night(cl)[0] and set(map(str, said)) == {str(("running", "Looking whether what's in X15Disk is still what was copied", ["X15Disk"]))}


def test_a_copy_that_cant_be_looked_at_is_only_added_to_and_the_others_are_copied(cl, there, monkeypatch, tmp_path):
    """The storage answers, but not for this one volume: the round ended there, and no folder was copied that night."""
    from onenas import db, offsite_files
    disk = _nas_with_volumes(monkeypatch, tmp_path)
    _choose(cl, "X15Disk", "X15/Docs")
    assert _night(cl)[0]
    old = _of_the_disk(there)
    _goes_to(cl, tmp_path, "/volume3")
    shutil.rmtree(disk.top)
    _file("X15Disk/New/a.txt")
    _file("X15/Docs/new.txt")

    def cant(args):
        if args[0] == "lsf" and args[-1].startswith("files:current/X15Disk/"):
            raise RuntimeError("error listing: unexpected EOF")
    there.meanwhile = cant
    went, page = _night(cl)
    assert went and there.has("files:current/X15") == ["Docs/a.txt", "Docs/new.txt"], page["status"]
    assert _of_the_disk(there) == sorted([*old, "New/a.txt"]) and there.has("files:versions") == [] and page["other_disk"] == []
    with db.connect() as c:
        assert list(offsite_files._others(c)["asked"]) == ["X15Disk"]                   # it's looked at again the next night
    there.meanwhile = lambda args: None
    assert _night(cl)[1]["other_disk"] == ["X15Disk"] and _of_the_disk(there) == sorted([*old, "New/a.txt"])


def _at_its_place(monkeypatch, tmp_path, uuid, number=0, source="/dev/sdb1", fstype="ext4", majmin="8:17"):
    """X15Disk as OneNAS's own container has it mounted, from the device `source`, and what the NAS says of its devices (health.sh):
    the filesystem on that one has this UUID. None: the NAS doesn't say. number: the one that the kernel has for that filesystem."""
    from onenas import config, storage
    top, real = f"{os.path.realpath(config.DATA_ROOT)}/X15Disk", os.statvfs
    (tmp_path / "mounts").write_text("650 600 0:52 / / rw - overlay overlay rw\n" + (f"701 650 {majmin} / {top} rw,relatime - {fstype} {source} rw\n" if source else ""))
    monkeypatch.setattr(storage, "MOUNTS", str(tmp_path / "mounts"))

    def statvfs(p):
        st = real(p)
        return SimpleNamespace(**{k: getattr(st, k) for k in dir(st) if k.startswith("f_")} | {"f_fsid": number}) if os.path.realpath(p) == top else st
    monkeypatch.setattr(os, "statvfs", statvfs)
    one = lambda name, kname, mm, **more: {"name": name, "kname": kname, "path": f"/dev/{kname}", "type": "disk", "size": 4_000_000_000_000, "maj:min": mm, **more}
    (tmp_path / "state" / "storage" / "lsblk.json").write_text(json.dumps({"blockdevices": [
        one("sda", "sda", "8:0", children=[one("sda1", "sda1", "8:1", uuid="the main folder's")]),
        one("sdb", "sdb", "8:16", children=[one("sdb1", "sdb1", "8:17", uuid=uuid), one("vg2-volume_2", "dm-2", "253:2", uuid=uuid)])]}))


@pytest.mark.parametrize("told_by", ["its UUID", "the kernel's number"])
def test_another_disk_at_the_very_same_place_is_told_by_its_filesystem(cl, there, monkeypatch, tmp_path, told_by):
    """The disk broke, and the NAS calls the one that was put in for it /volume2 again: so there was nothing to choose in Drives &
    folders. And it had fewer files than the alarm takes for a lot at once: nobody was asked anything, and the night's copy followed the
    new disk. (Where the NAS tells which disk it is, the new one is left alone until the owner says that it's the one to go on with.)"""
    from onenas import changes, db, scanner
    is_now = lambda n: _at_its_place(monkeypatch, tmp_path, *((f"the UUID of disk {n}", 0) if told_by == "its UUID" else (None, n)))
    disk = _nas_with_volumes(monkeypatch, tmp_path)
    _goes_to(cl, tmp_path, "/volume2")                       # where it is already
    for i in range(150):
        _file(f"X15Disk/Film/{i:03}.mkv")
    _choose(cl, "X15Disk")
    is_now(1)
    with db.connect() as c:
        scanner.scan(c)
    assert _night(cl)[0]
    old = _of_the_disk(there)
    shutil.rmtree(disk.top)
    _file("X15Disk/New/a.txt")
    is_now(2)
    if told_by == "its UUID":
        with db.connect() as c:
            scanner.scan(c)
        went, page = _night(cl)
        assert not went and "is a drive missing?" in page["status"]["message"] and _of_the_disk(there) == old
        _its_the_new_one(cl, tmp_path)
    with db.connect() as c:
        scanner.scan(c)
        assert changes.watch(c) is None and changes.held(c) is None
    for _ in range(2):
        went, page = _night(cl)
        now = _of_the_disk(there)
        assert went and set(old) <= set(now), f"{len(set(old) - set(now))} of the old disk's {len(old)} files left the copy, for that night's deleted files"
        assert now == sorted([*old, "New/a.txt"]) and there.has("files:versions") == [] and page["other_disk"] == ["X15Disk"]
    assert "What's in X15Disk may be another disk's now: when OneNAS looked, " in page["status"]["message"]
    # and as with one that came to another place, the owner can say that they may go: then it's looked at no more
    assert cl.post("/api/offsite/files/follow", json={"volumes": ["X15Disk"]}).status_code == 200
    there.asked.clear()
    went, page = _night(cl)
    assert went and _of_the_disk(there) == ["New/a.txt"] and page["other_disk"] == []
    assert not [a for a, _ in there.asked if a[0] == "lsf" and a[-1].startswith("files:current/")]
    # nor does it matter for this that Docker refused another volume on the list, for as long as it does: then its copy is only added to
    (tmp_path / "state" / "drives-applied").unlink()
    (tmp_path / "state" / "drives-error").write_text("invalid mount config for type bind: bind source path does not exist: /volume3")
    shutil.rmtree(disk.top)
    _file("X15Disk/Newer/b.txt")
    is_now(3)
    if told_by == "its UUID":
        (tmp_path / "state" / "drives-error").unlink()
        _its_the_new_one(cl, tmp_path)
        (tmp_path / "state" / "drives-applied").unlink()
        (tmp_path / "state" / "drives-error").write_text("invalid mount config for type bind: bind source path does not exist: /volume3")
    went, page = _night(cl)
    assert went and _of_the_disk(there) == ["New/a.txt", "Newer/b.txt"] and page["other_disk"] == []


def test_a_disk_said_to_be_the_new_one_is_asked_about_whatever_the_nas_said_last_night(cl, there, monkeypatch, tmp_path):
    """On the night of the last copy the NAS didn't say which disk was there, and the stick that was put in for it has the kernel's
    number of the old one. The owner pressed "It's the new one", so it is another disk: the copy followed it all the same."""
    from onenas import db, scanner
    disk = _nas_with_volumes(monkeypatch, tmp_path)
    _goes_to(cl, tmp_path, "/volume2")
    for i in range(30):
        _file(f"X15Disk/Photos/{i:02}.jpg")
    _choose(cl, "X15Disk")
    _at_its_place(monkeypatch, tmp_path, "the UUID of disk 1", 7)
    with db.connect() as c:
        scanner.scan(c)
    _at_its_place(monkeypatch, tmp_path, None, 7)
    assert _night(cl)[0]
    old = _of_the_disk(there)
    shutil.rmtree(disk.top)
    _file("X15Disk/New/a.txt")
    _at_its_place(monkeypatch, tmp_path, "the UUID of disk 2", 7)
    _its_the_new_one(cl, tmp_path)
    with db.connect() as c:
        scanner.scan(c)
    went, page = _night(cl)
    assert went and _of_the_disk(there) == sorted([*old, "New/a.txt"]) and there.has("files:versions") == []
    assert page["other_disk"] == ["X15Disk"]


def test_the_same_disk_at_its_place_is_copied_as_ever(cl, there, monkeypatch, tmp_path):
    """Whatever goes from it goes from its copy. A night on which the NAS doesn't say what's there is no other disk either, nor is a stick
    that came up as another device, for which the kernel has another number then."""
    disk = _nas_with_volumes(monkeypatch, tmp_path)
    _goes_to(cl, tmp_path, "/volume2")
    for i in range(12):
        _file(f"X15Disk/Photos/{i:02}.jpg")
    _choose(cl, "X15Disk")
    for i, says in enumerate((("its own", 7), (None, 7), ("its own", 7), ("its own", 8))):
        _at_its_place(monkeypatch, tmp_path, *says)
        for n in range(3):
            if i:
                os.unlink(f"{NAS}/X15Disk/Photos/{i * 3 + n:02}.jpg")
        went, page = _night(cl)
        assert went and page["other_disk"] == [] and _of_the_disk(there) == sorted(
            os.path.relpath(os.path.join(d, f), disk.top) for d, _, fs in os.walk(disk.top) for f in fs)
        if not i:
            there.asked.clear()
    assert not [a for a, _ in there.asked if a[0] == "lsf" and a[-1].startswith("files:current/")]          # never looked at, night after night
    # formatted anew, with everything put back: another filesystem, so it's looked at, once; it's all there
    _at_its_place(monkeypatch, tmp_path, "a new one")
    for _ in range(2):
        went, page = _night(cl)
        assert went and page["other_disk"] == []
    assert len([a for a, _ in there.asked if a[0] == "lsf" and a[-1] == "files:current/X15Disk"]) == 1
    os.unlink(f"{NAS}/X15Disk/Film/a.mkv")
    assert _night(cl)[0] and "Film/a.mkv" not in _of_the_disk(there)


def test_a_disk_thats_asked_about_already_keeps_the_day_it_came(cl, there, monkeypatch, tmp_path):
    """The nights since then are kept with its copy. That it's another filesystem too, seen on a later night, doesn't make it a later day."""
    from onenas import db
    disk = _nas_with_volumes(monkeypatch, tmp_path)
    _goes_to(cl, tmp_path, "/volume2")
    _choose(cl, "X15Disk")
    _at_its_place(monkeypatch, tmp_path, "the old one's")
    assert _night(cl)[0]
    old, state = _of_the_disk(there), lambda c: json.loads(db.get_state(c, "files_offsite_other"))
    _goes_to(cl, tmp_path, "/volume3")
    came = (date.today() - timedelta(days=60)).isoformat()                  # two months ago, and it wasn't connected again until now
    with db.connect() as c:
        db.set_state(c, "files_offsite_other", json.dumps({**state(c), "asked": {"X15Disk": f"{came}T12:00:00+00:00"}}))
    shutil.rmtree(disk.top)
    _file("X15Disk/New/a.txt")
    _at_its_place(monkeypatch, tmp_path, "the new one's")
    night = f"files:versions/{(date.today() - timedelta(days=45)).isoformat()}"
    os.makedirs(there.path(night))
    went, page = _night(cl)
    assert went and page["other_disk"] == ["X15Disk"] and _of_the_disk(there) == sorted([*old, "New/a.txt"]) and os.path.isdir(there.path(night))
    with db.connect() as c:
        now = state(c)
    assert (now["asked"], now["kept"], now["disks"]["X15Disk"][:2]) == ({}, {"X15Disk": came}, ["the new one's", None])


def test_which_filesystem_a_volume_is(cl, monkeypatch, tmp_path):
    """By what it has of its own. (What else is told of it is in test_fixes_z2.)"""
    from onenas import storage
    _file("X15Disk/Film/a.mkv")
    is_now = lambda *a, **k: _at_its_place(monkeypatch, tmp_path, *a, **k) or storage.filesystem("X15Disk")[:2]
    assert is_now("0c1d", 7) == ["0c1d", "7"]
    assert is_now("0c1d", source="/dev/root") == ["0c1d", None]                     # by the device's number, where that goes by another name
    assert is_now("0c1d", source="/dev/mapper/vg2-volume_2", majmin="0:45", fstype="btrfs") == ["0c1d", None]          # and by its name
    # a volume on LVM that lsblk has no more than the name of, and a ZFS pool, which is on no device of its own
    assert is_now(None, 7, source="/dev/mapper/vg2-volume_2", majmin="0:45", fstype="btrfs") == [None, "7"]
    assert is_now("0c1d", 7, source="tank/films", majmin="0:60", fstype="zfs") == [None, "7"]
    assert is_now("0c1d", source=None) == [None, None]                              # nothing is mounted there
    os.unlink(tmp_path / "state" / "storage" / "lsblk.json")                        # drive health was never on, or is older than this
    shutil.rmtree(f"{NAS}/X15Disk")
    assert storage.filesystem("X15Disk") == [None, None]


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
        assert list(offsite_files._others(c)["kept"]) == ["X15Disk"]


# ---------------------------------------------------------------- the NAS's own folders in what's chosen
OWN = ["@docker/overlay2/3f9a/diff/usr/bin/busybox", "@appstore/Plex/lib/libav.so", "#recycle/Photos/deleted last year.jpg",
       "#snapshot/GMT-2026.12.20-03.00.01/Film/a.mkv", ".snapshots/12/snapshot/Film/a.mkv", "Film/@eaDir/a.mkv/SYNOVIDEO_VIDEO_SCREENSHOT.jpg",
       "lost+found/#131073", "$RECYCLE.BIN/S-1-5-21/$R1A2B3.docx", "System Volume Information/IndexerVolumeGuid", "@anything of the NAS's/x.bin"]
# yours, though they look alike: the home folders at a volume's top, an "@…" folder further down, a folder called like the Trash
MINE = ["@home/kim/letter.txt", "Film/@work in progress/cut.mkv", "Film/_to_delete/old cut.mkv", "Photos/lost and found/c.jpg"]


def _args(there, what=("sync", "copy")):
    return [a for a, _ in there.asked if a[0] in what]


def test_the_nas_own_folders_in_a_chosen_volume_arent_copied_off_site(cl, there, monkeypatch):
    """A whole added volume was chosen: Docker's storage with its million files, the recycle bins, the snapshots and Synology's
    thumbnails in every folder went off-site with it, to be paid for there. Scans have always left them out."""
    from onenas import db, offsite_files, scanner
    monkeypatch.setattr(offsite_files, "CHECK_FILES", 50)
    Volume(monkeypatch)                                     # X15Disk, with Film/a.mkv and Photos/b.jpg
    for rel in OWN:
        _file(f"X15Disk/{rel}", "the NAS's own")
    for rel in MINE:
        _file(f"X15Disk/{rel}")
    yours = sorted(["Film/a.mkv", "Photos/b.jpg", *MINE])
    _choose(cl, "X15Disk")
    with db.connect() as c:
        scanner.scan(c)
        indexed = sorted(r["path"][len("X15Disk/"):] for r in c.execute("SELECT path FROM items WHERE path LIKE 'X15Disk/%%'"))
    assert indexed == yours                                 # what scans take for yours
    # what an older OneNAS sent there of the NAS's own
    for rel in OWN[:3]:
        os.makedirs(os.path.dirname(there.path(f"files:current/X15Disk/{rel}")), exist_ok=True)
        shutil.copyfile(f"{NAS}/X15Disk/{rel}", there.path(f"files:current/X15Disk/{rel}"))
    went, page = _night(cl)
    assert there.has("files:current/X15Disk") == yours, f"the NAS's own went off-site too: {sorted(set(there.has('files:current/X15Disk')) - set(yours))}"
    # nor is one of them read back, to be told that it isn't there
    assert went and page["status"]["state"] == "done" and page["status"]["check"] == {"ok": True, "checked": len(yours), "bad": []}
    # and what was there of them goes like anything deleted: kept for the days set
    assert there.has(f"files:versions/{date.today().isoformat()}/X15Disk") == sorted(OWN[:3])
    assert _night(cl)[0] and there.has("files:current/X15Disk") == yours


def test_an_at_folder_counts_as_the_nas_own_only_at_the_top_of_a_volume(cl, there, monkeypatch):
    """Scans go by the name alone only for the folders in scanner.SYSTEM_DIRS. Any other "@…" folder is the NAS's at the top
    of a volume, and yours anywhere else: at the top of a folder inside the volume, or of one in the main folder."""
    Volume(monkeypatch)
    for top in ("X15Disk/Film", "X15/Docs"):
        _file(f"{top}/@mine/x.txt")
        _file(f"{top}/@eaDir/x.txt/SYNOFILE_THUMB_M.jpg")
        _file(f"{top}/sub/#recycle/gone.txt")
    _choose(cl, "X15Disk/Film", "X15/Docs")
    assert _night(cl)[0]
    assert there.has() == ["X15/Docs/@mine/x.txt", "X15/Docs/a.txt", "X15Disk/Film/@mine/x.txt", "X15Disk/Film/a.mkv"]


def test_what_a_copy_leaves_out_is_only_cleared_out_there_when_nothing_else_is_kept_by_it(cl, there, monkeypatch):
    """A chosen folder that's inside another by a link is left out of that one's copy so that its own copy stays there, and the copy
    of a volume that's off the list is only added to: neither may be told to clear out what it leaves out."""
    from onenas import db
    _file("X15Disk/Trips/b.jpg")
    os.symlink("../X15Disk/Trips", f"{NAS}/X15/2019")
    _choose(cl, "X15", "X15/2019")
    assert _night(cl)[0]
    by_folder = {a[2]: a for a in _args(there)}
    assert "--delete-excluded" not in by_folder["files:current/X15"] and "--delete-excluded" in by_folder["files:current/X15/2019"]
    assert there.has() == ["X15/2019/b.jpg", "X15/Docs/a.txt"]
    with db.connect() as c:
        db.set_state(c, "drives_former", json.dumps(["X15"]))
    there.asked.clear()
    _choose(cl, "X15/Docs")
    assert _night(cl)[0] and [(a[0], "--delete-excluded" in a) for a in _args(there)] == [("copy", False)]


def test_a_chosen_folder_in_one_of_the_nas_own_keeps_its_copy(cl, there, monkeypatch):
    """An app's data can be chosen by itself, in the NAS's @appdata: that's meant. The copy of the volume it's on leaves @appdata
    out, and cleared out there what it leaves out, the app's copy with it: each night all of it went to the deleted files and
    was sent anew, and with an error in between there was no copy of it at all."""
    Volume(monkeypatch)
    _file("X15Disk/@appdata/cloud/the only one.db", "the app's data")
    _file("X15Disk/@anything of the NAS's/mine/letter.txt")
    _file("X15Disk/@docker/overlay2/3f9a/busybox", "the NAS's own")
    _choose(cl, "X15Disk", "X15Disk/@appdata/cloud", "X15Disk/@anything of the NAS's/mine")
    for _ in range(3):
        assert _night(cl)[0]
        assert there.has("files:current/X15Disk") == ["@anything of the NAS's/mine/letter.txt", "@appdata/cloud/the only one.db", "Film/a.mkv", "Photos/b.jpg"]
        assert there.has("files:versions") == [], "a night took the copy of a chosen folder away"
    by_folder = {a[2]: "--delete-excluded" in a for a in _args(there)}
    assert by_folder == {"files:current/X15Disk": False, "files:current/X15Disk/@appdata/cloud": True, "files:current/X15Disk/@anything of the NAS's/mine": True}
    # one that isn't in what's left out is no reason to keep what an older OneNAS sent there of the NAS's own
    _choose(cl, "X15Disk", "X15Disk/Film")
    there.asked.clear()
    assert _night(cl)[0] and {a[2]: "--delete-excluded" in a for a in _args(there)} == {"files:current/X15Disk": True, "files:current/X15Disk/Film": True}


# ---------------------------------------------------------------- a folder that can't be copied
CANT_READ = "Failed to sync: failed to open source object: open /data/X15/A first/locked.db: permission denied"


def _three_folders(cl, there, monkeypatch):
    """Three chosen folders, a night kept there that's older than the days set, and the alerts that go out."""
    from onenas import offsite_files
    alerts: list[str] = []
    monkeypatch.setattr(offsite_files, "_alert", lambda conn, text: alerts.append(text))
    for d in ("A first", "B second", "C third"):
        _file(f"X15/{d}/kept.txt", f"all of {d}")
    _choose(cl, "X15/A first", "X15/B second", "X15/C third")
    os.makedirs(there.path("files:versions/2020-01-01/X15/B second"))
    return alerts


def _fails(there, why):
    """rclone ends with an error for these folders, as it does when a single file in one can't be read. why: {folder: what it says}."""
    def cant(args):
        if args[0] in ("sync", "copy") and args[2][len("files:current/"):] in why:
            raise RuntimeError(why[args[2][len("files:current/"):]])
    there.meanwhile = cant


def _day():
    from onenas import db
    with db.connect() as c:
        return db.get_state(c, "files_offsite_day")


def test_the_folders_after_one_that_cant_be_copied_are_copied_all_the_same(cl, there, monkeypatch):
    """One file in the first folder that nobody may read: the round ended there, the same every night, and the folders after
    it in the list were never copied. All that the page said was rclone's word about that one file."""
    alerts = _three_folders(cl, there, monkeypatch)
    _fails(there, {"X15/A first": CANT_READ})
    for night in range(2):
        there.asked.clear()
        alerts.clear()
        went, page = _night(cl)
        asked = [a[2][len("files:current/"):] for a in _args(there)]
        assert there.has() == ["X15/B second/kept.txt", "X15/C third/kept.txt"], f"rclone was only asked for {asked}, and the page says {page['status']['message']!r}"
        # still a night that failed, and it says which folder and why; that one was tried three times, the others once
        assert went is False and page["status"]["state"] == "failed" and page["status"]["message"] == f"Copied 2 of 3 folders. X15/A first wasn't copied: {CANT_READ}"
        assert asked == ["X15/A first"] * 3 + ["X15/B second", "X15/C third"] and page["status"]["folders"] == ["X15/A first", "X15/B second", "X15/C third"]
        assert alerts == [f"Off-site copy of your files failed: Copied 2 of 3 folders. X15/A first wasn't copied: {CANT_READ}"]
        # not a night that's done: it's tried again, no old night is cleared out, and nothing is read back as if it were
        assert _day() is None and os.path.isdir(there.path("files:versions/2020-01-01")) and "check" not in page["status"]
        assert not [a for a in _args(there, ("purge", "hashsum"))]
    # two that can't be copied, for one reason and for two
    _fails(there, {"X15/A first": CANT_READ, "X15/C third": CANT_READ})
    assert _night(cl)[1]["status"]["message"] == f"Copied 1 of 3 folders. X15/A first, X15/C third weren't copied: {CANT_READ}"
    _fails(there, {"X15/A first": CANT_READ, "X15/C third": "can't copy - source file is being updated"})
    assert _night(cl)[1]["status"]["message"] == f"Copied 1 of 3 folders. Not copied: X15/A first ({CANT_READ}); X15/C third (can't copy - source file is being updated)"
    _fails(there, dict.fromkeys(("X15/A first", "X15/B second", "X15/C third"), CANT_READ))
    assert _night(cl)[1]["status"]["message"] == f"X15/A first, X15/B second, X15/C third weren't copied: {CANT_READ}"
    # the file can be read again: a night like any other
    there.meanwhile = lambda args: None
    alerts.clear()
    went, page = _night(cl)
    assert went and page["status"]["message"].startswith("Copied 3 folders in ") and not alerts
    assert there.has() == ["X15/A first/kept.txt", "X15/B second/kept.txt", "X15/C third/kept.txt"]
    assert _day() == date.today().isoformat() and not os.path.isdir(there.path("files:versions/2020-01-01"))


def test_a_storage_that_has_gone_away_ends_the_round_at_the_first_folder(cl, there, monkeypatch):
    """Each folder after it would only wait for the storage in its turn, three times over: with fifty folders that's the night."""
    alerts = _three_folders(cl, there, monkeypatch)

    away: list[bool] = []

    def gone(args):
        if args[0] == "sync":               # it was there still when OneNAS looked whether something of these folders is in it already
            away.append(True)
        if away:
            raise RuntimeError("Couldn't reach the storage (dial tcp: lookup b: no such host)")
    there.meanwhile = gone
    went, page = _night(cl)
    assert went is False and page["status"]["message"] == "Couldn't reach the storage (dial tcp: lookup b: no such host)"
    assert [a[2] for a in _args(there)] == ["files:current/X15/A first"] * 3 and len(alerts) == 1
    # when it was away already at that look, which would wait for it in the same way, that's the end of the round too
    there.asked.clear()
    from onenas import db
    with db.connect() as c:
        db.set_state(c, "files_offsite_other", None)
        db.set_state(c, "files_offsite_status", None)
    went, page = _night(cl)
    assert went is False and page["status"]["message"] == "Couldn't reach the storage (dial tcp: lookup b: no such host)" and len(alerts) == 2
    assert {a[-1] for a, _ in there.asked if a[0] == "lsf" and a[-1].startswith("files:current/")} == {"files:current/X15/A first"} and not _args(there)


def test_a_hold_still_ends_the_round_after_a_folder_that_couldnt_be_copied(cl, there, monkeypatch):
    from onenas import changes, db
    alerts = _three_folders(cl, there, monkeypatch)

    def cant_and_then_a_hold(args):
        if args[0] == "sync" and args[2] == "files:current/X15/B second":
            with db.connect() as c:
                changes.hold(c, "300 files changed or disappeared in the last hour (0 gone).")
        if args[0] == "sync" and args[2] == "files:current/X15/A first":
            raise RuntimeError(CANT_READ)
    there.meanwhile = cant_and_then_a_hold
    went, page = _night(cl)
    assert went is None and page["status"]["state"] == "held" and not alerts and _day() is None
    assert [a[2] for a in _args(there)] == ["files:current/X15/A first"] * 3 + ["files:current/X15/B second"]
    assert os.path.isdir(there.path("files:versions/2020-01-01"))


def test_a_folder_whose_drive_went_away_isnt_one_that_couldnt_be_copied(cl, there, monkeypatch):
    disk = Volume(monkeypatch)
    alerts = _three_folders(cl, there, monkeypatch)
    _choose(cl, "X15/A first", "X15Disk", "X15/C third")
    assert _night(cl)[0]
    disk.goes()
    _fails(there, {"X15/A first": CANT_READ})
    went, page = _night(cl)
    assert went is False and page["missing"] == ["X15Disk"]
    assert page["status"]["message"] == f"Copied 1 of 3 folders. X15/A first wasn't copied: {CANT_READ}" and len(alerts) == 1
    assert there.has("files:current/X15Disk") == ["Film/a.mkv", "Photos/b.jpg"]


# ---------------------------------------------------------------- reading a few files back
def _read_back(cl, there, monkeypatch, meanwhile, files=("a.txt", "b.txt", "c.txt", "d.txt")):
    """The night's copy of X15/Docs with these files in it. meanwhile(what): what happens on the NAS or there once the folder is
    copied ("copied": before anything is read back) and each time a file is read back (its name)."""
    from onenas import offsite_files
    alerts: list[str] = []
    monkeypatch.setattr(offsite_files, "_alert", lambda conn, text: alerts.append(text))
    for n in files:
        _file(f"X15/Docs/{n}", f"{n} as it was when the copy began")

    listed: list[int] = []

    def then(args):
        if args[:2] == ["lsf", "files:versions"] and not listed:                 # the nights kept there are listed between the copy and the reading back
            listed.append(1)
            meanwhile("copied")
        elif args[0] == "hashsum":
            meanwhile(os.path.basename(args[-1]))
    there.meanwhile = then
    went, page = _night(cl)
    return went, page["status"], alerts


def _saved_again(name, says="with the paragraph that was added at half past one"):
    _file(f"X15/Docs/{name}", says)


@pytest.mark.parametrize("when", ["before it's read back", "while it's read back"])
def test_a_file_saved_again_after_it_was_copied_isnt_one_that_reads_back_differently(cl, there, monkeypatch, when):
    """The copy takes hours, and somebody goes on working: the file on the NAS differs from its copy then, as it should. The night
    was called failed for it, and the alert that the copy didn't read back the same went out."""
    from onenas import offsite_files
    monkeypatch.setattr(offsite_files, "CHECK_FILES", 4)               # all of them: whichever comes first, that one is asked for
    again: list[str] = []

    def meanwhile(what):
        if not again and (what == "copied") == (when == "before it's read back"):
            again.append("a.txt" if what == "copied" else what)             # or the first one that's read back, whichever it is
            _saved_again(again[0])
    went, st, alerts = _read_back(cl, there, monkeypatch, meanwhile)
    assert again and (went, st["state"], alerts) == (True, "done", []), st["message"]
    assert st["check"] == {"ok": True, "checked": 3, "bad": []} and st["message"].startswith("Copied 1 folder in ")      # the three others were read back instead


def test_a_file_that_came_or_went_after_the_copy_isnt_read_back_either(cl, there, monkeypatch):
    def meanwhile(what):
        if what == "copied":
            os.unlink(f"{NAS}/X15/Docs/a.txt")
            os.rename(f"{NAS}/X15/Docs/b.txt", f"{NAS}/X15/Docs/renamed since.txt")
            _file("X15/Docs/new since.txt")
    went, st, alerts = _read_back(cl, there, monkeypatch, meanwhile)
    assert (went, st["state"], alerts) == (True, "done", []) and st["check"] == {"ok": True, "checked": 2, "bad": []}, st


@pytest.mark.parametrize("buckets", [False, True])
def test_files_in_a_folder_thats_renamed_after_it_was_copied_arent_called_out(cl, there, monkeypatch, buckets):
    """Nothing about the files in it changes with that, their dates neither: they're just not there under the folder's new name
    yet. The night failed over the first one that was asked for, with "directory not found" for the reason."""
    there.buckets = buckets

    def meanwhile(what):
        if what == "copied":
            os.rename(f"{NAS}/X15/Docs/Trips", f"{NAS}/X15/Docs/Trips, sorted")
    went, st, alerts = _read_back(cl, there, monkeypatch, meanwhile, ("Trips/2025/a.txt", "Trips/2025/b.txt", "Trips/c.txt", "d.txt"))
    assert (went, st["state"], alerts) == (True, "done", []), st["message"]
    assert st["check"] == {"ok": True, "checked": 2, "bad": []}                     # d.txt, and the a.txt that's in Docs already


@pytest.mark.parametrize("buckets", [False, True])
def test_a_file_that_isnt_there_at_all_is_still_called_out(cl, there, monkeypatch, buckets):
    from onenas import offsite_files
    monkeypatch.setattr(offsite_files, "CHECK_FILES", 20)              # all of them are read back
    there.buckets = buckets

    def meanwhile(what):
        if what == "copied":
            os.unlink(there.path("files:current/X15/Docs/Trips/2025/b.txt"))
            _file("X15/Docs/another.txt")                             # something new in the chosen folder itself is no reason
    went, st, alerts = _read_back(cl, there, monkeypatch, meanwhile, ("Trips/2025/a.txt", "Trips/2025/b.txt", "Trips/c.txt"))
    assert (went, st["state"]) == (False, "failed") and st["check"] == {"ok": False, "checked": 4, "bad": ["X15/Docs/Trips/2025/b.txt"]}
    assert alerts == ["Off-site copy of your files didn't read back the same"]


def test_a_file_that_didnt_change_here_and_reads_back_differently_is_still_called_out(cl, there, monkeypatch):
    def meanwhile(what):
        if what == "copied":
            with open(there.path("files:current/X15/Docs/b.txt"), "w") as f:
                f.write("what the storage gives back tonight")
            _saved_again("a.txt")
    went, st, alerts = _read_back(cl, there, monkeypatch, meanwhile)
    assert (went, st["state"]) == (False, "failed") and st["check"] == {"ok": False, "checked": 3, "bad": ["X15/Docs/b.txt"]}
    assert st["message"].startswith("Copied 1 folder in ") and st["message"].endswith(", but 1 file read back differently: X15/Docs/b.txt")
    assert alerts == ["Off-site copy of your files didn't read back the same"]


def test_files_that_change_all_the_time_dont_have_the_storage_read_all_night(cl, there, monkeypatch):
    """Every file is saved again while it's read back: a few are tried, and then it's left at that."""
    from onenas import offsite_files
    names = [f"{i:02}.log" for i in range(40)]
    went, st, alerts = _read_back(cl, there, monkeypatch, lambda what: what != "copied" and _saved_again(what, f"more of {what}"), names)
    assert (went, st["state"], alerts) == (True, "done", []) and st["check"] == {"ok": True, "checked": 0, "bad": []}
    assert len(_args(there, ("hashsum",))) == offsite_files.CHECK_FILES * 3


# ---------------------------------------------------------------- links in a chosen folder
def test_a_link_to_what_isnt_copied_is_said_on_the_page(cl, there):
    """rclone passes over a link, and so it should: it may lead into a folder that's locked, or somebody else's. But the page said
    "Copied 1 folder" and that the files read back matched, as if all that's in the folder were there now."""
    _file("X15/Archive/Taxes/2025.pdf", "the tax return")
    _file("X15/Archive/will.pdf", "the will")
    os.symlink("../Archive/Taxes", f"{NAS}/X15/Docs/Taxes")            # a folder kept somewhere else, reached from Docs
    os.symlink("../Archive/will.pdf", f"{NAS}/X15/Docs/will.pdf")
    os.symlink("a.txt", f"{NAS}/X15/Docs/the same again.txt")          # what it leads to is copied: nothing is missing there
    os.symlink("nowhere", f"{NAS}/X15/Docs/leads nowhere")
    _file("X15/Docs/@eaDir/thumb.jpg")                                  # the NAS's own, which isn't copied anyway
    os.symlink("../../Archive/will.pdf", f"{NAS}/X15/Docs/@eaDir/will.pdf")
    went, page = _night(cl)
    st = page["status"]
    assert went and st["state"] == "done" and there.has() == ["X15/Docs/a.txt"]           # not followed, as before
    assert st["message"].startswith("Copied 1 folder in ") and st["message"].endswith(
        " s. 2 links in it lead to what isn't in a chosen folder, and that isn't copied: X15/Docs/Taxes, X15/Docs/will.pdf"), st["message"]
    # the folder they lead into is chosen too: it's all there now
    _choose(cl, "X15/Docs", "X15/Archive")
    went, page = _night(cl)
    assert went and page["status"]["message"].startswith("Copied 2 folders in ") and page["status"]["message"].endswith(" s")
    assert there.has() == ["X15/Archive/Taxes/2025.pdf", "X15/Archive/will.pdf", "X15/Docs/a.txt"]
    # a link that's chosen itself has a copy of its own (as before): the one beside it is still said
    _choose(cl, "X15/Docs", "X15/Docs/Taxes")
    went, page = _night(cl)
    assert went and "X15/Docs/Taxes/2025.pdf" in there.has()
    assert page["status"]["message"].endswith(" s. 1 link in them leads to what isn't in a chosen folder, and that isn't copied: X15/Docs/will.pdf")
    # many of them: the first few by name
    for i in range(5):
        os.symlink("../Archive/will.pdf", f"{NAS}/X15/Docs/copy {i}.pdf")
    _choose(cl, "X15/Docs")
    assert _night(cl)[1]["status"]["message"].endswith(" s. 7 links in it lead to what isn't in a chosen folder, and that isn't copied: "
                                                       "X15/Docs/Taxes, X15/Docs/copy 0.pdf, X15/Docs/copy 1.pdf and 4 more")


def _said_of_links(page):
    """What the page says of the links: the last sentence, without where they are; and where."""
    says, _, where = page["status"]["message"].partition(" isn't copied: ")
    return says.partition(" s. ")[2].partition(" lead")[0], where


def test_a_link_with_the_whole_path_that_the_nas_has_is_said_too(cl, there, monkeypatch, tmp_path):
    """Made on the NAS itself, over SSH, a link mostly says /volume1/…, which is nothing in OneNAS's container: it went for a link
    that leads nowhere, and the page still said "Copied 1 folder" and no more."""
    _nas_with_volumes(monkeypatch, tmp_path)                            # /volume1/data is the main folder, /volume2 is X15Disk
    _file("X15/Archive/Taxes/2025.pdf", "the tax return")
    for name, to in {"Taxes": "/volume1/data/X15/Archive/Taxes", "films": "/volume2/Film", "on a volume that OneNAS doesn't have": "/volume3/Pictures",
                     "the same again.txt": "/volume1/data/X15/Docs/a.txt", "was removed": "/volume1/data/X15/Archive/2019"}.items():
        os.symlink(to, f"{NAS}/X15/Docs/{name}")
    went, page = _night(cl)
    assert went and there.has() == ["X15/Docs/a.txt"], page["status"]
    assert _said_of_links(page) == ("3 links in it", "X15/Docs/Taxes, X15/Docs/films, X15/Docs/on a volume that OneNAS doesn't have"), page["status"]["message"]
    _choose(cl, "X15/Docs", "X15/Archive", "X15Disk")
    assert _said_of_links(_night(cl)[1]) == ("1 link in them", "X15/Docs/on a volume that OneNAS doesn't have")
    # one into a folder of the volume that's the NAS's own, which its copy leaves out
    _file("X15Disk/@appdata/cloud/kept.db")
    os.symlink("/volume2/@appdata/cloud", f"{NAS}/X15/Docs/cloud")
    assert _said_of_links(_night(cl)[1]) == ("2 links in them", "X15/Docs/cloud, X15/Docs/on a volume that OneNAS doesn't have")


def test_a_link_in_a_folder_thats_chosen_twice_is_counted_once(cl, there):
    _file("X15/Archive/will.pdf", "the will")
    _file("X15Disk/c.jpg")
    os.symlink("../../X15Disk/c.jpg", f"{NAS}/X15/Docs/c.jpg")
    _choose(cl, "X15", "X15/Docs")
    assert _said_of_links(_night(cl)[1]) == ("1 link in them", "X15/Docs/c.jpg")


def test_a_link_in_a_locked_folder_is_told_by_the_folder_alone(cl, there):
    """What's in a locked folder is shown for the password only, and OneNAS writes nothing of it down: a name in it wasn't to be on
    this page, nor in the database (and with that in every backup of it)."""
    from onenas import db
    _file("X15/Archive/will.pdf", "the will")
    for link in ("Private/the divorce.pdf", "Private/more/the other will.pdf", "will.pdf"):
        os.makedirs(os.path.dirname(f"{NAS}/X15/Docs/{link}"), exist_ok=True)
        os.symlink(f"{NAS}/X15/Archive/will.pdf", f"{NAS}/X15/Docs/{link}")
    assert cl.post("/api/locked", json={"path": "X15/Docs/Private"}).status_code == 200
    went, page = _night(cl)
    assert went and _said_of_links(page) == ("3 links in it", "X15/Docs/Private, X15/Docs/will.pdf"), page["status"]["message"]
    with db.connect() as c:
        assert not c.execute("SELECT key FROM state WHERE value LIKE '%%divorce%%' OR value LIKE '%%other will%%'").fetchall()


def test_an_entry_the_disk_cant_tell_about_doesnt_fail_a_night_that_went_well(cl, monkeypatch):
    """Everything was copied and read back by then. And a name from an old computer, in letters that are no text today, is one the
    page can show: sent as it is, it kept the whole page from opening."""
    from onenas import offsite_files
    real, at = os.scandir, os.path.realpath(f"{NAS}/X15/Docs")

    def unknown():
        raise OSError(5, "Input/output error")

    class Listed(list):
        __enter__, __exit__ = lambda self: self, lambda self, *_: None
    entry = lambda name, is_symlink: SimpleNamespace(name=name, path=f"{at}/{name}", is_symlink=is_symlink)
    monkeypatch.setattr(offsite_files, "_leads", lambda link, places: None)
    monkeypatch.setattr(os, "scandir", lambda d: Listed([entry("M\udcfcnchen", lambda: True), entry("broken", unknown)]) if d == at else real(d))
    said = offsite_files._links(["X15/Docs"])
    assert said == ["X15/Docs/M\ufffdnchen"] and json.dumps(said, ensure_ascii=False).encode()


# ---------------------------------------------------------------- the Off-site row on Tasks
def test_a_backup_that_failed_is_on_tasks_while_your_folders_are_on_hold(cl):
    """A hold is for what could clear out good copies: your folders wait, and the newest backup still goes there. One that failed
    stood behind "on hold" on Tasks for as long as the hold lasted, which can be days."""
    from onenas import changes, db, offsite, offsite_files
    row = lambda: next((t["state"], t["why"]) for t in cl.get("/api/tasks").json()["tasks"] if t["key"] == "offsite")
    a_lot = "On hold: a lot of files changed at once. Say it's fine on What changed, and it carries on."

    def on_hold(backup, text="300 files changed or disappeared in the last hour (0 gone).", by="changes"):
        with db.connect() as c:
            changes.release(c)
            offsite._status(c, state=backup, message="The storage is full" if backup == "failed" else "Sent it in 5 s")
            offsite_files._status(c, state="done", message="Copied 1 folder in 2 s", folders=["X15/Docs"])
            changes.hold(c, text, by)
            assert offsite_files._held(c)
        return row()
    assert on_hold("failed") == ("failed", f"The storage is full · {a_lot}")
    assert on_hold("failed", "You put it on hold.", "owner") == ("failed", "The storage is full · On hold: you put it on hold yourself. Say it's fine on What changed, and it carries on.")
    assert on_hold("done") == ("paused", a_lot)                                 # as before
    # after a restore nothing is sent, the backup neither: how the last one went before it isn't the news then
    assert on_hold("failed", "Waiting for you to say your files are here, after a restore.", "move") == (
        "paused", "On hold until you've said your files are here, after the restore: press Finish the move on Home.")
    with db.connect() as c:
        changes.release(c)
    assert row() == ("failed", "The storage is full")


# ---------------------------------------------------------------- folders put back
def test_two_folders_put_back_are_both_on_the_page_once_they_ended(cl, there):
    """Each is fetched by itself and takes as long as it takes. The page had room for how one of them went, the last that ended:
    that another had failed before it was only in History."""
    _file("X15/Pics/b.jpg")
    os.makedirs(f"{NAS}/X15/Empty")                                 # chosen, with nothing in it: so there's nothing of it there
    _choose(cl, "X15/Docs", "X15/Pics", "X15/Empty")
    assert _night(cl)[0]
    ends = {name: threading.Event() for name in ("Docs", "Pics", "Empty")}

    def takes_its_time(args):
        if args[0] == "copy" and args[1].startswith("files:current/"):
            assert ends[args[1].rsplit("/", 1)[1]].wait(20), "nobody ended it"
    there.meanwhile = takes_its_time
    page = lambda: cl.get("/api/offsite/files").json()
    going = lambda: sorted(p["folder"] for p in page()["putting_back"])

    def put_back(name):
        r = cl.post("/api/offsite/files/restore", json={"folder": f"X15/{name}", "night": "current"})
        assert r.status_code == 200, r.text
        return r.json()["to"]

    def ended(name):
        ends[name].set()
        assert _until(lambda: f"X15/{name}" not in going())
    nothing, docs = put_back("Empty"), put_back("Docs")
    assert going() == ["X15/Docs", "X15/Empty"]
    ended("Empty")
    ended("Docs")
    o = page()
    last = o["status"]["restored"]
    assert (last["folder"], last["ok"], last["to"]) == ("X15/Docs", True, docs)            # as the iPhone app reads it
    said = [(p["folder"], p["ok"], p["to"], p.get("error")) for p in o.get("put_back", [])]
    assert said == [("X15/Docs", True, docs, None), ("X15/Empty", False, nothing, "there's nothing of it in the off-site copy")], (
        f"the page says how one of the two went, and no more: {last}")
    assert o["put_back"][0] == last
    # one of them once more: what its last try came to is no word of this one, here as under "restored"; and the other's stays
    ends["Empty"].clear()
    put_back("Empty")
    put_back("Pics")
    o = page()
    assert going() == ["X15/Empty", "X15/Pics"] and [p["folder"] for p in o["put_back"]] == ["X15/Docs"] and o["status"]["restored"] == last
    ended("Pics")
    assert [p["folder"] for p in page()["put_back"]] == ["X15/Pics", "X15/Docs"]
    ended("Empty")
    o = page()
    assert [(p["folder"], p["ok"]) for p in o["put_back"]] == [("X15/Empty", False), ("X15/Pics", True), ("X15/Docs", True)]         # each once
    assert o["status"]["restored"] == o["put_back"][0] and sorted(os.listdir(f"{NAS}/{o['put_back'][1]['to']}")) == ["b.jpg"]


def test_the_page_tells_of_the_last_few_folders_put_back_and_of_none_from_long_ago(cl, there, monkeypatch):
    """What ended long before the next one was asked for was on the page then, for as long as anybody cared to look."""
    from onenas import db, offsite_files
    at = lambda day, hour: f"2026-12-{day:02d}T{hour:02d}:00:00+00:00"

    def put_back(folder, began, ended, error=""):
        monkeypatch.setattr(offsite_files, "_now", lambda: ended)
        with db.connect() as c:
            offsite_files._ended(c, {"folder": folder, "night": "current", "to": f"_restored/{folder}", "at": began}, error)
    listed = lambda: [p["folder"] for p in cl.get("/api/offsite/files").json()["put_back"]]
    put_back("A", at(1, 10), at(1, 11), "the copy stopped")
    put_back("B", at(2, 9), at(2, 12))                               # asked for within a day of A's end
    assert listed() == ["B", "A"]
    put_back("C", at(3, 11), at(3, 23))                              # A had ended more than a day before, B hadn't
    assert listed() == ["C", "B"]
    put_back("B", at(3, 12), at(4, 22))                              # two days it took, and C ended meanwhile
    assert listed() == ["B", "C"]
    for i in range(7):
        put_back(f"D{i}", at(4, 23), at(5, i + 1))
    assert listed() == ["D6", "D5", "D4", "D3", "D2"]
    assert cl.get("/api/offsite/files").json()["status"]["restored"]["folder"] == "D6"


def test_what_an_older_onenas_wrote_down_of_a_folder_put_back_is_listed_too(cl, there):
    """It kept the last one alone, and one before that inside the copy's status, with the status's time as its own."""
    from onenas import db
    one = {"folder": "X15/Docs", "night": "current", "to": "_restored/2026-12-20 101500 current/X15/Docs", "at": "2026-12-20T10:20:00+00:00", "ok": True}
    with db.connect() as c:
        db.set_state(c, "files_offsite_put_backs", json.dumps({"going": [], "last": one}))
    o = cl.get("/api/offsite/files").json()
    assert o["put_back"] == [one] and o["status"] == {"at": one["at"], "restored": one}
    older = {"folder": "X15/Docs", "night": "current", "ok": False, "error": "Couldn't reach the storage"}
    with db.connect() as c:
        db.set_state(c, "files_offsite_put_backs", None)
        db.set_state(c, "files_offsite_status", json.dumps({"restored": older, "at": "2026-12-19T03:00:00+00:00"}))
    o = cl.get("/api/offsite/files").json()
    assert o["put_back"] == [{**older, "at": "2026-12-19T03:00:00+00:00"}] == [o["status"]["restored"]]


# ---------------------------------------------------------------- one file, two files
def test_what_a_copy_says_has_the_number_with_the_right_word(cl, there, monkeypatch):
    """"1 file(s) read back differently" on the page, and "Copied 1 folder(s) off-site" in History: the number was known."""
    from onenas import offsite_files
    monkeypatch.setattr(offsite_files, "CHECK_FILES", 20)            # all of them are read back
    differ = ["b.txt"]

    def meanwhile(what):
        if what == "copied":
            for n in differ:
                with open(there.path(f"files:current/X15/Docs/{n}"), "w") as f:
                    f.write("what the storage gives back tonight")
    said = _read_back(cl, there, monkeypatch, meanwhile)[1]["message"]
    assert said.startswith("Copied 1 folder in ") and said.endswith(" s, but 1 file read back differently: X15/Docs/b.txt"), said
    assert _history(cl, "Copied")[0] == "Copied 1 folder off-site"
    differ.append("c.txt")
    _file("X15/Pics/p.jpg")
    _choose(cl, "X15/Docs", "X15/Pics")
    said = _read_back(cl, there, monkeypatch, meanwhile)[1]["message"]
    assert said.startswith("Copied 2 folders in ") and " s, but 2 files read back differently: X15/Docs/" in said, said
    assert _history(cl, "Copied")[0] == "Copied 2 folders off-site"


# ---------------------------------------------------------------- a hold that comes while a folder is copied
PROGRAM = '''#!%s
"""Stands in for the program rclone, for what OneNAS does with the program itself. Copying takes as long as does.json says,
unless it's told to end; everything else answers at once."""
import json, os, signal, sys, time
here, args = os.path.dirname(os.path.abspath(__file__)), sys.argv[1:]
does = json.load(open(os.path.join(here, "does.json")))
with open(os.path.join(here, "asked"), "a") as f:
    f.write(args[0] + "\\n")
if args[0] == "obscure":
    print("obscured")
    sys.exit(0)
if args[0] in ("sync", "copy"):
    def told(*_):
        open(os.path.join(here, "told to end"), "w").close()
        sys.exit(1)
    signal.signal(signal.SIGTERM, told)
    with open(os.path.join(here, "copying"), "w") as f:
        f.write(str(os.getpid()))
    until = time.time() + does["takes"]
    while time.time() < until:
        time.sleep(0.02)
sys.stdout.write(does.get("out", ""))
sys.stderr.write(does.get("err", ""))
sys.exit(does.get("code", 0))
'''


class Program:
    """The stand-in program, first on the path, and what's known of what it did."""

    def __init__(self, monkeypatch, tmp_path):
        self.at = tmp_path / "bin"
        self.at.mkdir()
        (self.at / "rclone").write_text(PROGRAM % sys.executable)
        (self.at / "rclone").chmod(0o755)
        monkeypatch.setenv("PATH", f"{self.at}{os.pathsep}{os.environ['PATH']}")
        self.does(takes=0)

    def does(self, **what):
        (self.at / "does.json").write_text(json.dumps(what))

    def asked(self):
        return (self.at / "asked").read_text().split() if (self.at / "asked").exists() else []

    def copying(self):
        """Its process number, once it has begun to copy."""
        return (self.at / "copying").exists() and int((self.at / "copying").read_text() or 0)

    def told_to_end(self):
        return (self.at / "told to end").exists()


@pytest.fixture()
def program(cl, there, monkeypatch, tmp_path):
    """OneNAS's own way of running rclone (not test_fixes_x15's stand-in for it), with a program of that name to run."""
    from onenas import offsite, offsite_files
    monkeypatch.setattr(offsite, "_rclone", there.real)
    monkeypatch.setattr(offsite, "ASKS_EVERY", 0.05, raising=False)
    monkeypatch.setattr(offsite_files, "restore_check", lambda fs: {"ok": True, "checked": 0, "bad": []})
    return Program(monkeypatch, tmp_path)


def _copy_in_the_background():
    """Tonight's copy, in a thread of its own. Gives back the thread and where its answer goes."""
    from onenas import offsite_files
    went: list = []
    t = threading.Thread(target=lambda: went.append(offsite_files.run(None, force=True)), daemon=True)
    t.start()
    return t, went


A_LOT = "300 files changed or disappeared in the last hour (0 gone)."


def _hold(on=True):
    from onenas import changes, db
    with db.connect() as c:
        changes.hold(c, A_LOT) if on else changes.release(c)


def test_a_hold_that_comes_while_a_folder_is_copied_ends_the_copying(cl, program):
    """A big folder takes hours. The hold was looked for before each folder, so the one under way went on to its end, replacing
    good copies by what had just changed all at once; only the next one waited."""
    from onenas import db
    program.does(takes=6)
    t, went = _copy_in_the_background()
    try:
        assert _until(program.copying)
        _hold()
        t.join(3)
        assert not t.is_alive(), "three seconds after the hold came, the folder is still being copied"
        assert went == [None] and program.told_to_end()             # told, not killed: rclone gives up the upload it's in the middle of
        st = cl.get("/api/offsite/files").json()["status"]
        assert (st["state"], st["message"]) == ("held", "On hold: a lot of files changed at once. Say it's fine on What changed, and it carries on.")
        assert program.asked() == ["obscure", "lsf", "obscure", "sync"]               # and nothing after it: the nights kept there stay
        with db.connect() as c:
            assert db.get_state(c, "files_offsite_day") is None
        # once it's lifted, the folder is copied from where it was, and the night ends as any other
        _hold(False)
        program.does(takes=0)
        t, went = _copy_in_the_background()
        t.join(10)
        assert went == [True] and cl.get("/api/offsite/files").json()["status"]["message"].startswith("Copied 1 folder in ")
        assert program.asked()[4:] == ["obscure", "sync", "obscure", "lsf"]
    finally:
        t.join(15)


def test_a_hold_thats_lifted_again_at_once_doesnt_leave_the_folder_half_copied(cl, program, monkeypatch):
    """rclone was ended for a hold, and by the time OneNAS looks, somebody has said that it's fine: the folder is copied after all,
    and the page doesn't go on saying that it's being copied with nobody at it."""
    from onenas import offsite_files
    held, looks = offsite_files._held, []

    def lifted_by_then(conn):
        looks.append(1)
        if program.told_to_end():
            _hold(False)
            program.does(takes=0)
        return held(conn)
    monkeypatch.setattr(offsite_files, "_held", lifted_by_then)
    program.does(takes=6)
    t, went = _copy_in_the_background()
    try:
        assert _until(program.copying)
        _hold()
        t.join(5)
        assert not t.is_alive() and went == [True] and program.asked().count("sync") == 2
        assert cl.get("/api/offsite/files").json()["status"]["state"] == "done"
    finally:
        t.join(15)


def test_over_sftp_the_folder_under_way_is_copied_to_its_end(cl, program, monkeypatch):
    """There rclone writes straight into the file: one that's cut off in the middle would stay in the copy as half of itself."""
    from onenas import config
    for k, v in (("OFFSITE_KIND", "sftp"), ("OFFSITE_HOST", "nas.example"), ("OFFSITE_USER", "me")):
        monkeypatch.setattr(config, k, v)
    program.does(takes=1.5)
    t, went = _copy_in_the_background()
    try:
        assert _until(program.copying)
        _hold()
        t.join(8)
        assert not t.is_alive() and went == [None] and not program.told_to_end()
        assert program.asked() == ["obscure", "obscure", "lsf", "obscure", "obscure", "sync"]    # the old nights stay, here too
        assert cl.get("/api/offsite/files").json()["status"]["state"] == "held"
    finally:
        t.join(15)


def test_an_rclone_that_may_be_stopped_answers_as_any_other(cl, program):
    """What it says, why it failed and that it took too long come out the same whichever way it's run."""
    from onenas import offsite
    never = lambda: False
    with offsite.stopped_when(never):
        program.does(takes=0, out="2026-12-23/\n2026-12-24/\n")
        assert offsite._rclone(["lsf", "files:versions"]) == "2026-12-23/\n2026-12-24/\n"
        program.does(takes=0, code=3, err="2026/12/25 03:00:00 ERROR : : error listing: directory not found\n")
        with pytest.raises(offsite.NotThere):
            offsite._rclone(["lsf", "files:versions"])
        program.does(takes=0.3, code=1, err="2026/12/25 03:00:00 ERROR : a.txt: Failed to copy: permission denied\n")
        with pytest.raises(RuntimeError, match="^a.txt: Failed to copy: permission denied$"):
            offsite._rclone(["sync", "/here", "files:current/X15/Docs"])
        program.does(takes=8)
        with pytest.raises(offsite.Slow, match="so OneNAS stopped waiting"):
            offsite._rclone(["sync", "/here", "files:current/X15/Docs"], timeout=1)
        with pytest.raises(ProcessLookupError):                     # and it isn't left running
            os.kill(program.copying(), 0)
    # outside of it nothing is asked, and nothing is stopped
    program.does(takes=0.3, out="done\n")
    assert offsite._rclone(["sync", "/here", "files:current/X15/Docs"]) == "done\n"
