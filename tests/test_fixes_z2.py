"""Fixes to the off-site copy of the folders you choose: whose copy it is when the disk under it isn't the one that was copied
(an older backup on a new disk, the first night after an update, sticks without a number of their own, a NAS that was set up anew), names that are
no text, and what's in a locked folder: neither told, nor put back into the open.
Nothing here reaches a network: test_fixes_y10's stand-in does rclone's work, with a folder for the storage."""
import json
import os
import shutil
import time
from types import SimpleNamespace

import pytest

from test_fixes_x15 import NAS, _choose, _file, _night, _until, cl  # noqa: F401  (cl is a fixture)
from test_fixes_y10 import _at_its_place, _goes_to, _history, _its_the_new_one, _nas_with_volumes, _of_the_disk, there  # noqa: F401  (there too)

DAY = 24 * 3600
OLD, NEW = "as it was in November", "with all of December's work"


def _saved(rel, says, days_ago=0.0):
    """A file that was saved so many days ago."""
    _file(rel, says)
    os.utime(f"{NAS}/{rel}", (time.time() - days_ago * DAY,) * 2)


def _scan():
    from onenas import scanner
    from onenas import db
    with db.connect() as c:
        scanner.scan(c)


def _books(n, says, days_ago=0.0):
    for i in range(n):
        _saved(f"X15Disk/Books/{i:03}.odt", says, days_ago)


def _there_says(there, words, n):
    """In how many of the books in the copy these words are."""
    return sum(words in open(there.path(f"files:current/X15Disk/Books/{i:03}.odt")).read() for i in range(n))


def _looked(there):
    """The files there that were asked about one by one: when each was saved."""
    return [a[-1] for a, _ in there.asked if a[0] == "lsjson"]


# ---------------------------------------------------------------- a new disk with an older backup on it
@pytest.mark.parametrize("dates", ["with their dates", "without"])
@pytest.mark.parametrize("n", [30, 300])
@pytest.mark.parametrize("told", [True, False])
def test_an_older_backup_on_the_new_disk_isnt_the_disk_that_was_copied(cl, there, monkeypatch, tmp_path, n, told, dates):
    """The disk broke, and the new one got everything back from a backup of a month ago: all the names, and the older contents. The look
    went by names, so that passed for the disk that was copied, and the night's copy put a month of work into that night's earlier
    versions: gone after the days set, and it was nowhere else. told: Drives & folders was told that it's the new one."""
    from onenas import changes, db
    disk = _nas_with_volumes(monkeypatch, tmp_path)
    _goes_to(cl, tmp_path, "/volume2")
    _books(n, OLD, 40)
    _file("X15Disk/Books/never changed since.txt")
    _choose(cl, "X15Disk")
    _at_its_place(monkeypatch, tmp_path, "the UUID of disk 1" if told else None, 1)
    _scan()
    _books(n, NEW, 3)
    _scan()
    with db.connect() as c:                                  # (a month's work here takes a second: that's no alarm)
        c.execute("DELETE FROM file_events")
        db.set_state(c, "safety_hold", None)
    assert _night(cl)[0] and _there_says(there, NEW, n) == n
    # the new disk, filled from the backup
    shutil.rmtree(disk.top)
    _books(n, OLD, 40 if dates == "with their dates" else 0)
    _file("X15Disk/Books/never changed since.txt")
    _at_its_place(monkeypatch, tmp_path, "the UUID of disk 2" if told else None, 2)
    if told:
        _its_the_new_one(cl, tmp_path)
    _scan()
    with db.connect() as c:
        if changes.held(c):                                  # the alarm took it for a lot at once, and the owner said that it's fine
            db.set_state(c, "safety_hold", None)
            c.execute("DELETE FROM file_events")
    went, page = _night(cl)
    assert went and page["other_disk"] == ["X15Disk"], "it passed for the disk that was copied: the newer files go for good after the days set"
    assert "or only as an older version" in page["status"]["message"] and "are kept as earlier versions" in page["status"]["message"]
    # what the old ones took the place of is in that night's versions, and those are kept until the owner lets go of them
    nights = os.listdir(there.path("files:versions"))
    assert len(nights) == 1 and len(there.has("files:versions")) == n and len(_looked(there)) <= 60, "the storage is asked about a few files, not about each"
    monkeypatch.setattr("onenas.config.FILES_OFFSITE_DAYS", 1)
    os.rename(there.path(f"files:versions/{nights[0]}"), there.path("files:versions/2020-01-01"))
    with db.connect() as c:
        from onenas import offsite_files
        o = offsite_files._others(c)
        db.set_state(c, "files_offsite_other", json.dumps({**o, "kept": {"X15Disk": "2020-01-01"}}))        # as if it had been then
    assert _night(cl)[0] and len(there.has("files:versions/2020-01-01")) == n


def test_a_few_files_older_than_their_copies_among_many_count(cl, there, monkeypatch, tmp_path):
    """Forty of a thousand files are what was worked on since the backup. Of those a few are asked about, and that's enough to tell."""
    disk = _nas_with_volumes(monkeypatch, tmp_path)
    for i in range(600):
        _saved(f"X15Disk/Archive/{i % 20:02}/{i:04}.jpg", f"photo {i}", 400)
    _books(40, NEW, 3)
    _choose(cl, "X15Disk")
    assert _night(cl)[0]
    _goes_to(cl, tmp_path, "/volume3")
    shutil.rmtree(f"{disk.top}/Books")
    _books(40, OLD, 40)
    went, page = _night(cl)
    assert went and page["other_disk"] == ["X15Disk"]
    assert 0 < len(_looked(there)) <= 60


def test_the_same_disk_with_a_days_work_on_it_is_copied_as_ever(cl, there, monkeypatch, tmp_path):
    """It came to another place on the NAS. What was saved since the last copy is the newer one here, and nothing is wrong with that: nor
    with the odd file that was put back as it had been, or deleted."""
    _nas_with_volumes(monkeypatch, tmp_path)
    for i in range(200):
        _saved(f"X15Disk/Photos/{i:03}.jpg", f"photo {i}", 100)
    _books(60, OLD, 5)
    _choose(cl, "X15Disk")
    assert _night(cl)[0]
    _goes_to(cl, tmp_path, "/volume3")
    _books(60, NEW)
    _saved("X15Disk/Photos/000.jpg", "as it had been, a year ago", 365)
    os.unlink(f"{NAS}/X15Disk/Photos/001.jpg")
    went, page = _night(cl)
    assert went and page["other_disk"] == [] and _there_says(there, NEW, 60) == 60 and "Photos/001.jpg" not in _of_the_disk(there)


def test_a_stick_that_was_off_by_its_time_zone_is_the_same(cl, there, monkeypatch, tmp_path):
    """exFAT keeps the time of day, and not where that is: after the NAS was told its time zone, all dates on the stick are half a day off."""
    _nas_with_volumes(monkeypatch, tmp_path)
    for i in range(50):
        _saved(f"X15Disk/Photos/{i:03}.jpg", f"photo {i}", 100)
    _choose(cl, "X15Disk")
    assert _night(cl)[0]
    _goes_to(cl, tmp_path, "/volume3")
    for i in range(50):
        _saved(f"X15Disk/Photos/{i:03}.jpg", f"photo {i}", 100.5)
    went, page = _night(cl)
    assert went and page["other_disk"] == []


def test_another_stick_from_the_same_camera_isnt_the_one_that_was_copied(cl, there, monkeypatch, tmp_path):
    """A camera begins at IMG_0001 on each card: all the names were there, and the photos of the card before made room for this one's."""
    disk = _nas_with_volumes(monkeypatch, tmp_path)
    for i in range(20):
        _saved(f"X15Disk/DCIM/IMG_{i:04}.jpg", "a photo of last summer " + "x" * i, 200)
    _choose(cl, "X15Disk/DCIM")
    assert _night(cl)[0]
    _goes_to(cl, tmp_path, "/volume3")
    shutil.rmtree(disk.top)
    for i in range(20):
        _saved(f"X15Disk/DCIM/IMG_{i:04}.jpg", "a photo of this week, and a bigger one " + "x" * i, 1)
    went, page = _night(cl)
    assert went and page["other_disk"] == ["X15Disk"]


def test_when_the_storage_doesnt_know_when_a_file_was_saved(cl, there, monkeypatch, tmp_path):
    """A time that isn't there, or that nobody can read, says nothing: the names and sizes still do."""
    _nas_with_volumes(monkeypatch, tmp_path)
    _books(20, OLD, 5)
    _choose(cl, "X15Disk")
    assert _night(cl)[0]
    for says in ("[]", "not json", '[{"ModTime": "yesterday"}]', '[{}]'):
        monkeypatch.setattr(there, "_lsjson", lambda plain, opts, says=says: says)
        _goes_to(cl, tmp_path, "/volume3")
        _goes_to(cl, tmp_path, "/volume2")
        went, page = _night(cl)
        assert went and page["other_disk"] == [], says


# ---------------------------------------------------------------- the first night after an update
def _as_the_version_before(c):
    """It wrote down nothing of the disks that it copied."""
    from onenas import db
    db.set_state(c, "files_offsite_other", None)


@pytest.mark.parametrize("whole_night", [True, False])
def test_a_disk_swapped_before_the_first_night_of_this_version_is_seen(cl, there, monkeypatch, tmp_path, whole_night):
    """What tells one disk from another is written down on each night, and there was nothing to compare with on the first night after the
    update: a disk that had been swapped by then went for the one that was copied. whole_night: every folder was copied the night before;
    or one couldn't be."""
    from onenas import db
    disk = _nas_with_volumes(monkeypatch, tmp_path)
    _goes_to(cl, tmp_path, "/volume2")
    for i in range(150):
        _file(f"X15Disk/Film/{i:03}.mkv")
    _choose(cl, "X15Disk", "X15/Docs")
    _at_its_place(monkeypatch, tmp_path, None, 1)
    assert _night(cl)[0]
    old = _of_the_disk(there)
    with db.connect() as c:
        _as_the_version_before(c)
        if not whole_night:
            db.set_state(c, "files_offsite_day", None)
            db.set_state(c, "files_offsite_status", json.dumps({"state": "failed", "message": "Copied 1 of 2 folders.", "at": "2026-12-24T03:00:00+00:00"}))
    shutil.rmtree(disk.top)
    _file("X15Disk/New/a.txt")
    _at_its_place(monkeypatch, tmp_path, None, 2)
    went, page = _night(cl)
    assert went and set(old) <= set(_of_the_disk(there)) and page["other_disk"] == ["X15Disk"] and there.has("files:versions") == []


def test_the_first_night_after_an_update_takes_an_ordinary_day_for_one(cl, there, monkeypatch, tmp_path):
    """Nothing says then that it's another disk, only that nothing is known of the one before. What was tidied up that day, a dozen of
    three hundred files, and all that was saved, is no reason to ask: it goes the way it always went."""
    from onenas import db
    _nas_with_volumes(monkeypatch, tmp_path)
    for i in range(300):
        _saved(f"X15Disk/Photos/{i:03}.jpg", f"photo {i}", 50)
    _choose(cl, "X15Disk", "X15/Docs")
    assert _night(cl)[0]
    with db.connect() as c:
        _as_the_version_before(c)
    for i in range(12):
        os.unlink(f"{NAS}/X15Disk/Photos/{i:03}.jpg")
    for i in range(12, 40):
        _file(f"X15Disk/Photos/{i:03}.jpg", "with a caption now")
    os.unlink(f"{NAS}/X15/Docs/a.txt")
    _file("X15/Docs/b.txt")
    there.asked.clear()
    went, page = _night(cl)
    assert went and page["other_disk"] == [] and there.has("files:current/X15") == ["Docs/b.txt"]
    assert len(there.has("files:versions")) == 41 and "Photos/000.jpg" not in _of_the_disk(there)
    # the volume is looked at just once, and so is the main folder
    asked = lambda: [a[-1] for a, _ in there.asked if a[0] == "lsf" and a[-1].startswith("files:current/")]
    assert asked() == ["files:current/X15Disk", "files:current/X15Disk/Film", "files:current/X15Disk/Photos", "files:current/X15/Docs"]
    there.asked.clear()
    assert _night(cl)[0] and asked() == []


def _main_folder(cl, there, photos="X15Disk/Photos"):
    """Two chosen folders of the main folder's (no volume is on the list here), copied by the version before."""
    from onenas import db
    for i in range(60):
        _saved(f"{photos}/{i:03}.jpg", f"photo {i}", 100)
    for i in range(20):
        _saved(f"X15/Letters/{i:02}.odt", NEW, 3)
    _choose(cl, "X15/Letters", photos)
    assert _night(cl)[0]
    with db.connect() as c:
        _as_the_version_before(c)
    return there.has("files:current")


@pytest.mark.parametrize("what", ["a new disk, half filled", "an older backup on a new disk", "a new NAS whose copies never got through"])
def test_the_main_folder_is_looked_at_on_that_first_night_too(cl, there, what):
    """Its disk may have been swapped by then like any other: the copy followed the new one, and what only the old one had was in that
    night's deleted files. Or the older OneNAS was set up anew on a new NAS, with a key that was never right: once that was put right,
    the first copy that worked cleared out what the old NAS had sent."""
    from onenas import db
    old = _main_folder(cl, there)
    if what == "an older backup on a new disk":
        for i in range(20):
            _saved(f"X15/Letters/{i:02}.odt", OLD, 40)
    else:
        for i in range(30):
            os.unlink(f"{NAS}/X15Disk/Photos/{i:03}.jpg")
    if what == "a new NAS whose copies never got through":
        with db.connect() as c:
            db.set_state(c, "files_offsite_day", None)
            db.set_state(c, "files_offsite_status", json.dumps({"state": "failed", "message": "The key ID or secret isn't right", "at": "2026-12-24T03:00:00+00:00"}))
    went, page = _night(cl)
    assert went and page["other_disk"] == ["X15", "X15Disk"] and set(old) <= set(there.has("files:current")), "it's one disk: what's known of one folder holds for all"
    assert "What's in X15, X15Disk may be other disks' now: " in page["status"]["message"]
    assert _history(cl, "Off-site:")[0].startswith("Off-site: not all of what was copied of the main folder is in it now")
    # what the older ones took the place of is kept until the owner says that it may go
    assert len(there.has("files:versions")) == (20 if what == "an older backup on a new disk" else 0)
    assert _night(cl)[1]["other_disk"] == ["X15", "X15Disk"] and set(old) <= set(there.has("files:current"))
    assert cl.post("/api/offsite/files/follow", json={"volumes": ["X15", "X15Disk"]}).status_code == 200
    there.asked.clear()
    assert _night(cl)[1]["other_disk"] == [] and not _looked(there)


@pytest.mark.parametrize("what", ["an inbox is emptied", "dumps are written anew", "a folder was renamed long ago", "one is as it had been"])
def test_an_ordinary_day_in_the_main_folder_is_no_reason_to_ask(cl, there, what):
    """It's one disk, so its folders tell together: what comes and goes in one of them is little of it all."""
    from onenas import db
    old = _main_folder(cl, there)
    folders, gone = ["X15/Letters", "X15Disk/Photos"], []
    if what == "an inbox is emptied":
        gone = [f"X15/Letters/{i:02}.odt" for i in range(8)]
    elif what == "dumps are written anew":
        for i in range(20):
            _saved(f"X15/Letters/{i:02}.odt", NEW * (i + 2))
    elif what == "a folder was renamed long ago":                       # it's on the page as one that's missing, and its copy stays as it is
        folders.append("X15/Old name")
        for i in range(30):
            p = there.path(f"files:current/X15/Old name/{i}.txt")
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "w").write("as it was")
    else:
        _saved("X15/Letters/00.odt", OLD, 300)
    for p in gone:
        os.unlink(f"{NAS}/{p}")
    _choose(cl, *folders)
    with db.connect() as c:
        _as_the_version_before(c)
    went, page = _night(cl)
    assert went and page["other_disk"] == [] and page["status"]["state"] == "done"
    assert [p for p in there.has("files:current") if "Old name" not in p] == sorted(set(old) - set(gone))
    assert len([p for p in there.has("files:current") if "Old name" in p]) == (30 if "renamed" in what else 0)


@pytest.mark.parametrize("photos", ["X15/Photos", "X15Disk/Photos"])
@pytest.mark.parametrize("known", ["nothing yet", "the disk before", "another place there"])
def test_a_folder_that_isnt_back_yet_is_looked_at_when_it_is(cl, there, monkeypatch, known, photos):
    """The new disk is still being filled: one of the folders is all there, and the other one isn't yet. That one says nothing by itself, and
    nothing is cleared out of its copy. But the night after, when a part of it had come, its copy followed it."""
    from onenas import db, storage
    real, now = storage.filesystem, ["the old disk's", None]
    monkeypatch.setattr(storage, "filesystem", lambda name: now if name == "" else real(name))
    old = _main_folder(cl, there, photos)
    if known != "nothing yet":
        assert _night(cl)[0]
        if known == "the disk before":
            now = ["the new disk's", None]
        else:
            with db.connect() as c:
                db.set_state(c, "files_offsite_other", json.dumps({**json.loads(db.get_state(c, "files_offsite_other")), "there": "another place"}))
    os.rename(f"{NAS}/{photos}", f"{NAS}/{photos} on their way")
    went, page = _night(cl)
    assert went and page["other_disk"] == [] and page["missing"] == [photos] and there.has("files:current") == old
    os.rename(f"{NAS}/{photos} on their way", f"{NAS}/{photos}")
    for i in range(30):
        os.unlink(f"{NAS}/{photos}/{i:03}.jpg")
    went, page = _night(cl)
    assert went and page["other_disk"] == [photos.split("/")[0]] and there.has("files:current") == old and there.has("files:versions") == []


def test_that_first_look_is_made_later_when_the_storage_doesnt_answer(cl, there, monkeypatch, tmp_path):
    """Until then the volume's copy is only added to, and nobody is asked anything."""
    from onenas import db
    disk = _nas_with_volumes(monkeypatch, tmp_path)
    for i in range(30):
        _file(f"X15Disk/Film/{i:03}.mkv")
    _choose(cl, "X15Disk")
    assert _night(cl)[0]
    old = _of_the_disk(there)
    with db.connect() as c:
        _as_the_version_before(c)
    shutil.rmtree(disk.top)
    _file("X15Disk/New/a.txt")

    def cant(args):
        if args[0] == "lsf" and args[-1].startswith("files:current/X15Disk/"):
            raise RuntimeError("error listing: unexpected EOF")
    there.meanwhile = cant
    for _ in range(2):
        went, page = _night(cl)
        assert went and _of_the_disk(there) == sorted([*old, "New/a.txt"]) and page["other_disk"] == [] and there.has("files:versions") == []
    there.meanwhile = lambda args: None
    went, page = _night(cl)
    assert went and page["other_disk"] == ["X15Disk"] and _of_the_disk(there) == sorted([*old, "New/a.txt"])


# ---------------------------------------------------------------- a copy that nobody has looked at yet
def _an_older_backup(monkeypatch, there, days=30):
    """X15Disk's files as they were 40 days ago, but for one that was written since then. (And a month on, nothing is left of a night.)"""
    from onenas import config
    for i in range(20):
        _saved(f"X15Disk/Letters/{i:02}.odt", OLD, 40)
    _saved("X15Disk/Letters/20.odt", OLD + " and what I wrote yesterday", 1)
    monkeypatch.setattr(config, "FILES_OFFSITE_DAYS", 0)


def _is(there, i):
    return open(there.path(f"files:current/X15Disk/Letters/{i:02}.odt")).read()


@pytest.mark.parametrize("why", ["the storage failed at its lists", "it failed at one file", "OneNAS hasn't started with the list yet"])
def test_an_older_file_doesnt_take_a_newer_ones_place_before_its_been_looked_at(cl, there, monkeypatch, tmp_path, why):
    """The night that the new disk was there, the storage failed for a moment when it was looked at. The copying went on, and had put the
    older ones there by the next night: then the two were alike, nobody was asked anything, and the newer ones were gone after the days
    set. So it was where the disk waits to be looked at because Docker refuses another volume on the list, for as long as it does."""
    _nas_with_volumes(monkeypatch, tmp_path)
    for i in range(300):
        _saved(f"X15Disk/Letters/{i:02}.odt", NEW, 3)
    _choose(cl, "X15Disk")
    assert _night(cl)[0]
    waits = why.startswith("OneNAS")
    _goes_to(cl, tmp_path, "/volume3", started=not waits)
    _an_older_backup(monkeypatch, there)

    def cant(args):
        if args[0] == ("lsf" if "lists" in why else "lsjson") and args[-1].startswith("files:current/X15Disk/") and not waits:
            raise RuntimeError("error listing: unexpected EOF")
    there.meanwhile = cant
    for _ in range(2):
        went, page = _night(cl)
        assert went and page["other_disk"] == [] and page["status"]["check"]["ok"], page["status"]
        assert [_is(there, i) for i in range(20)] == [NEW] * 20 and _is(there, 20) == OLD + " and what I wrote yesterday"
    there.meanwhile = lambda args: None
    if waits:
        _goes_to(cl, tmp_path, "/volume3")
    went, page = _night(cl)
    assert went and page["other_disk"] == ["X15Disk"]
    # from then on what's here is copied, and the newer ones stay among the earlier versions until the owner says that they may go
    assert _is(there, 0) == OLD and len([p for p in there.has("files:versions") if p.endswith(".odt")]) >= 20


def test_an_older_backup_in_the_folder_of_a_volume_thats_off_the_list(cl, there, monkeypatch, tmp_path):
    """The disk broke and was taken off the list, and its files came back from an older backup, into a folder of its name on the main one.
    Nobody looks at that: its copy stays as it is, and what comes into the folder is added. But the older ones took the newer ones' place."""
    from onenas import db, offsite_files
    _nas_with_volumes(monkeypatch, tmp_path)
    for i in range(300):
        _saved(f"X15Disk/Letters/{i:02}.odt", NEW, 3)
    _choose(cl, "X15Disk")
    assert _night(cl)[0]
    old = _of_the_disk(there)
    with db.connect() as c:
        db.set_state(c, "drives", "[]")
        db.set_state(c, "drives_former", '["X15Disk"]')
    _an_older_backup(monkeypatch, there)
    _file("X15Disk/Letters/new.txt", "new")
    # (one of those is read back first: it isn't what's there, and nothing is wrong with that)
    first = "/Letters/00.odt"
    monkeypatch.setattr("random.shuffle", lambda some: some.sort(key=lambda p: not p[0].endswith(first)))
    for _ in range(3):
        went, page = _night(cl)
        assert went and page["other_disk"] == [] and page["status"]["check"] == {"ok": True, "checked": 3, "bad": []}, page["status"]
        assert [_is(there, i) for i in range(20)] == [NEW] * 20 and _is(there, 20) == OLD + " and what I wrote yesterday"
        assert _of_the_disk(there) == sorted([*old, "Letters/new.txt"])
    # but one that was spoiled there is told, as ever
    first, spoiled = "/Letters/20.odt", there.path("files:current/X15Disk/Letters/20.odt")
    with open(spoiled, "r+") as f:
        f.write("X")
    os.utime(spoiled, (0, os.stat(f"{NAS}/X15Disk/Letters/20.odt").st_mtime))
    assert offsite_files.restore_check(["X15Disk"])["bad"] == ["X15Disk/Letters/20.odt"]


# ---------------------------------------------------------------- a stick that has no number of its own
def _stick(monkeypatch, tmp_path, device="8:17", uuid=None, label=None, serial=None, size=4_000, number=None, fstype="exfat", source="/dev/sdb1"):
    """The stick at X15Disk's place: which device it is, and what the NAS says of it. number: the kernel's for its filesystem; the
    device's unless said otherwise, as with exFAT."""
    from onenas import config, storage
    major, minor = map(int, device.split(":"))
    number = major << 8 | minor & 0xff | (minor & ~0xff) << 12 if number is None else number
    _at_its_place(monkeypatch, tmp_path, uuid, number, source=source, fstype=fstype, majmin=device)
    top, before = f"{os.path.realpath(config.DATA_ROOT)}/X15Disk", os.statvfs

    def statvfs(p):
        st = before(p)
        return SimpleNamespace(**{**vars(st), "f_blocks": size, "f_frsize": 1_000_000}) if os.path.realpath(p) == top else st
    monkeypatch.setattr(os, "statvfs", statvfs)
    f = tmp_path / "state" / "storage" / "lsblk.json"
    devices = json.loads(f.read_text())
    for d in devices["blockdevices"]:
        if d["name"] == "sdb":
            d["serial"] = serial
            for part in d["children"]:
                part.update({"label": label, "maj:min": device} if part["kname"] == "sdb1" else {})
    f.write_text(json.dumps(devices))
    return storage.filesystem("X15Disk")


FIRST = {"label": "PHOTOS", "serial": "4C53", "size": 64_000}


@pytest.mark.parametrize("other", [{"size": 128_000}, {"label": "FILMS"}, {"serial": "07A1"}])
def test_another_exfat_stick_in_the_same_socket_isnt_the_one_that_was_copied(cl, there, monkeypatch, tmp_path, other):
    """The kernel's number for exFAT, FAT, NTFS and XFS is the device's: the same one for every stick that's put into that socket. So where
    the NAS doesn't tell the UUID, the next stick went for the one that was copied, and the copy followed it."""
    disk = _nas_with_volumes(monkeypatch, tmp_path)
    _goes_to(cl, tmp_path, "/volume2")
    for i in range(20):
        _file(f"X15Disk/Film/{i:03}.mkv")
    _choose(cl, "X15Disk")
    _stick(monkeypatch, tmp_path, **FIRST)
    assert _night(cl)[0]
    old = _of_the_disk(there)
    shutil.rmtree(disk.top)
    _file("X15Disk/New/a.txt")
    _stick(monkeypatch, tmp_path, **{**FIRST, **other})
    went, page = _night(cl)
    assert went and page["other_disk"] == ["X15Disk"] and _of_the_disk(there) == sorted([*old, "New/a.txt"])


def test_which_disk_it_is_by_whatever_is_known_of_it(cl, monkeypatch, tmp_path):
    from onenas import storage
    _nas_with_volumes(monkeypatch, tmp_path)
    is_now = lambda **k: _stick(monkeypatch, tmp_path, **k)
    big = str(64_000 * 1_000_000)
    first = is_now(**FIRST)
    assert first == [None, None, "2065", big, "PHOTOS", "4C53"]                       # 8:17 is device number 2065, and says nothing of its own
    assert is_now(**FIRST, uuid="0C1D-22")[0] == "0C1D-22"
    assert is_now(**FIRST, device="259:300")[2] == str(259 << 8 | 300 & 0xff | (300 & ~0xff) << 12)                 # as the kernel puts a high number together
    # an ext4 disk has a number of its own, and the device's isn't told beside it
    ext4 = is_now(**FIRST, number=99, fstype="ext4")
    assert ext4 == [None, "99", None, big, "PHOTOS", "4C53"]
    # a pool, or a share on another computer: its size is another one each night
    assert is_now(**FIRST, number=7, fstype="zfs", source="tank/films") == [None, "7"]

    apart = storage.apart
    assert not apart(first, first) and not apart(first, [None] * 6) and not apart([None, None], first)
    assert apart(first, is_now(**{**FIRST, "size": 32_000})) and apart(first, is_now(**{**FIRST, "label": "FILMS"})) and apart(first, is_now(**{**FIRST, "serial": "07A1"}))
    # the UUID decides where it's known of both, and then the number of its own, whatever else is another one: a partition that was
    # made bigger, or got another name
    assert not apart(is_now(**FIRST, uuid="A"), is_now(**{**FIRST, "size": 1, "label": "x"}, uuid="A"))
    assert apart(is_now(**FIRST, uuid="A"), is_now(**FIRST, uuid="B"))
    assert not apart(ext4, is_now(**{**FIRST, "size": 1}, number=99, fstype="ext4")) and apart(ext4, is_now(**FIRST, number=98, fstype="ext4"))
    assert apart(first, ext4) and apart(ext4, first)                                  # exFAT it was, and ext4 it is
    # as a OneNAS from before this wrote it down, with the device's number for its own
    assert not apart([None, "99"], ext4) and apart(["A", "2065"], is_now(**FIRST, uuid="B")) and not apart(["A", "2065"], is_now(**FIRST, uuid="A"))


def test_a_stick_that_comes_up_as_another_device_is_looked_at_and_told_to_be_the_same(cl, there, monkeypatch, tmp_path):
    _nas_with_volumes(monkeypatch, tmp_path)
    _goes_to(cl, tmp_path, "/volume2")
    for i in range(20):
        _file(f"X15Disk/Film/{i:03}.mkv")
    _choose(cl, "X15Disk")
    _stick(monkeypatch, tmp_path, **FIRST)
    assert _night(cl)[0]
    os.unlink(f"{NAS}/X15Disk/Film/000.mkv")
    _stick(monkeypatch, tmp_path, **FIRST, device="8:33", source="/dev/sdc1")
    went, page = _night(cl)
    assert went and page["other_disk"] == [] and "Film/000.mkv" not in _of_the_disk(there)


def test_what_is_known_of_a_disk_stays_known_when_the_nas_doesnt_say_it_one_night(cl, there, monkeypatch, tmp_path):
    """The NAS said nothing of its devices on the night before the stick was swapped: what it had said the night before that was forgotten."""
    from onenas import db, offsite_files
    disk = _nas_with_volumes(monkeypatch, tmp_path)
    _goes_to(cl, tmp_path, "/volume2")
    for i in range(20):
        _file(f"X15Disk/Film/{i:03}.mkv")
    _choose(cl, "X15Disk")
    _stick(monkeypatch, tmp_path, **FIRST)
    assert _night(cl)[0]
    _stick(monkeypatch, tmp_path, size=64_000)                                         # no label, no serial number tonight
    assert _night(cl)[0]
    with db.connect() as c:
        assert offsite_files._others(c)["disks"]["X15Disk"][4:] == ["PHOTOS", "4C53"]
    shutil.rmtree(disk.top)
    _file("X15Disk/New/a.txt")
    _stick(monkeypatch, tmp_path, **{**FIRST, "serial": "07A1"})
    assert _night(cl)[1]["other_disk"] == ["X15Disk"]


# ---------------------------------------------------------------- a NAS that was set up anew, and the main folder on another disk
def _set_up_anew(cl):
    """The NAS broke. On the new one OneNAS was set up from the start, with the same storage and passphrase, and the same folders chosen."""
    from onenas import db
    with db.connect() as c:
        c.execute("DELETE FROM state WHERE key LIKE 'files_offsite%'")


def test_a_nas_set_up_anew_adds_to_the_copy_thats_there(cl, there):
    """The only thing left of the old NAS was its off-site copy. With the same storage set up on the new one and the same folders chosen,
    whose files weren't back yet, the first night's copy cleared out all of it: into that night's deleted files, and 30 days later
    they were gone. (The page to put a folder back asks for the same settings first.)"""
    for i in range(40):
        _file(f"X15/Photos/{i:02}.jpg", f"photo {i}")
    _choose(cl, "X15/Docs", "X15/Photos")
    assert _night(cl)[0]
    old = there.has("files:current")
    _set_up_anew(cl)
    shutil.rmtree(f"{NAS}/X15")
    _file("X15/Docs/the first letter on the new NAS.txt")
    os.makedirs(f"{NAS}/X15/Photos")
    went, page = _night(cl)
    assert went and there.has("files:versions") == [], "the old NAS's only copy went into that night's deleted files"
    assert there.has("files:current") == sorted([*old, "X15/Docs/the first letter on the new NAS.txt"])
    assert page["other_disk"] == ["X15"] and "What's in X15 may be another disk's now: " in page["status"]["message"]
    assert _history(cl, "Off-site:")[0].startswith("Off-site: not all of what was copied of X15 is in it now")
    # it stays that way until the owner says that the rest may go
    assert _night(cl)[1]["other_disk"] == ["X15"] and set(old) <= set(there.has("files:current"))
    assert cl.post("/api/offsite/files/follow", json={"volumes": ["X15"]}).status_code == 200
    _file("X15/Photos/the first photo.jpg")             # with nothing in it, its copy would stay all the same (test_last_look_offsite.py)
    went, page = _night(cl)
    assert went and page["other_disk"] == [] and there.has("files:current") == ["X15/Docs/the first letter on the new NAS.txt", "X15/Photos/the first photo.jpg"]


def test_a_new_nas_with_everything_back_goes_on_with_the_copy(cl, there):
    """All that's there is here again: then the copy is as the folder is, from the first night on, and nobody is asked."""
    for i in range(40):
        _saved(f"X15/Photos/{i:02}.jpg", f"photo {i}", 100)
    _choose(cl, "X15/Docs", "X15/Photos")
    assert _night(cl)[0]
    _set_up_anew(cl)
    _file("X15/Photos/new.jpg")
    os.unlink(f"{NAS}/X15/Photos/00.jpg")
    went, page = _night(cl)
    assert went and page["other_disk"] == [] and "X15/Photos/new.jpg" in there.has("files:current") and "X15/Photos/00.jpg" not in there.has("files:current")


def test_a_folder_chosen_for_the_first_time_is_copied_as_it_is(cl, there):
    """Nothing of it is there yet, so nothing is asked, also of storage by buckets that knows no folders."""
    went, page = _night(cl)
    assert went and page["other_disk"] == [] and there.has("files:current") == ["X15/Docs/a.txt"]
    _file("X15/More/b.txt")
    _choose(cl, "X15/Docs", "X15/More")
    there.meanwhile = lambda args: None
    went, page = _night(cl)
    assert went and page["other_disk"] == []
    os.unlink(f"{NAS}/X15/More/b.txt")
    _file("X15/More/c.txt")
    assert _night(cl)[0] and there.has("files:current") == ["X15/Docs/a.txt", "X15/More/c.txt"]


def test_other_storage_with_an_old_copy_in_it_is_looked_at_too(cl, there, tmp_path, monkeypatch):
    """The bucket of last year is chosen again: what's in it is older than what's here, or from folders that are long gone. It's added to,
    and the owner is asked. The same storage under another password is the same storage."""
    from onenas import config
    assert _night(cl)[0]
    new, there.top = there.top, str(tmp_path / "last year's")
    for i in range(20):
        p = there.path(f"files:current/X15/Docs/letters/{i:02}.txt")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").write("only here")
    assert cl.put("/api/settings", json={"offsite_bucket": "last-years"}).status_code == 200
    went, page = _night(cl)
    assert went and page["other_disk"] == ["X15"] and len(there.has("files:current")) == 21 and there.has("files:versions") == []
    # and back again: that's all here
    there.top = new
    assert cl.put("/api/settings", json={"offsite_bucket": "b"}).status_code == 200
    assert cl.post("/api/offsite/files/follow", json={"volumes": ["X15"]}).status_code == 200
    there.asked.clear()
    assert _night(cl)[1]["other_disk"] == [] and [a for a, _ in there.asked if a[0] == "lsf" and a[-1] == "files:current/X15/Docs"]
    monkeypatch.setattr(config, "OFFSITE_SECRET", "another made-up secret")
    there.asked.clear()
    assert _night(cl)[0] and not [a for a, _ in there.asked if a[0] == "lsf" and a[-1].startswith("files:current/")]


def test_the_main_folder_on_another_disk_is_asked_about_as_a_volume_is(cl, there, monkeypatch):
    """OneNAS was moved with all it knows, or the disk with the main folder on it was changed for another: that's told by its filesystem."""
    from onenas import storage
    real, now = storage.filesystem, ["the old disk's", None]
    monkeypatch.setattr(storage, "filesystem", lambda name: now if name == "" else real(name))
    for i in range(20):
        _file(f"X15/Photos/{i:02}.jpg")
    _choose(cl, "X15/Docs", "X15/Photos")
    assert _night(cl)[0]
    old = there.has("files:current")
    shutil.rmtree(f"{NAS}/X15/Photos")
    _file("X15/Photos/new.jpg")
    now = ["the new disk's", None]
    went, page = _night(cl)
    assert went and page["other_disk"] == ["X15"] and there.has("files:current") == sorted([*old, "X15/Photos/new.jpg"])


# ---------------------------------------------------------------- a backup of OneNAS that was restored
def _restored(cl, there, monkeypatch, where):
    """A backup of OneNAS's own was put in place, and it waits to be told that the files are here (backup/backup.sh). where: on a NAS that
    says which disk the main folder is on (the same one still), on one that doesn't, or the backup is from the version before."""
    from onenas import changes, db, storage
    real = storage.filesystem
    monkeypatch.setattr(storage, "filesystem", lambda name: ([None, None] if where == "nobody says" else ["the same", None]) if name == "" else real(name))
    for i in range(300):
        _saved(f"X15/Photos/{i:03}.jpg", f"photo {i}", 100)
    for i in range(20):
        _saved(f"X15/Letters/{i:02}.odt", NEW, 3)
    _choose(cl, "X15/Photos", "X15/Letters")
    assert _night(cl)[0] and _night(cl)[1]["other_disk"] == []
    with db.connect() as c:
        if where == "the version before":
            _as_the_version_before(c)
        changes.hold(c, "Waiting for you to say your files are here, after a restore.", by="move")
        db.set_state(c, "move_waiting", "1")
    assert not _night(cl)[0]
    return there.has("files:current")


WHERE = ["the same disk", "nobody says", "the version before"]


@pytest.mark.parametrize("where", WHERE)
@pytest.mark.parametrize("what", ["older letters", "the last photos are missing"])
def test_after_a_restore_the_files_are_looked_at_before_anything_is_copied(cl, there, monkeypatch, what, where):
    """The NAS broke, and on the new one the files came from a backup of a month ago. OneNAS was told that they're here, as they were, and
    with that no alarm goes off for what differs. The copy of that night put the older letters in place of the newer ones, and cleared
    out the photos that were taken since then: 30 days later both were gone, and they were nowhere else."""
    from onenas import db
    old = _restored(cl, there, monkeypatch, where)
    if what == "older letters":
        for i in range(20):
            _saved(f"X15/Letters/{i:02}.odt", OLD, 40)
    else:                                                # eight of three hundred: no more than an ordinary day's tidying
        for i in range(292, 300):
            os.unlink(f"{NAS}/X15/Photos/{i}.jpg")
    assert cl.post("/api/move/ready", json={"anyway": True}).status_code == 200
    went, page = _night(cl)
    assert went and page["other_disk"] == ["X15"] and there.has("files:current") == old
    monkeypatch.setattr("onenas.config.FILES_OFFSITE_DAYS", 1)
    for d in os.listdir(there.path("files:versions")) if what == "older letters" else ():
        os.rename(there.path(f"files:versions/{d}"), there.path("files:versions/2020-01-01"))
    with db.connect() as c:                              # a month on: as if it had been then
        o = json.loads(db.get_state(c, "files_offsite_other"))
        db.set_state(c, "files_offsite_other", json.dumps({**o, "kept": {"X15": "2020-01-01"}}))
    went, page = _night(cl)
    assert went and page["other_disk"] == ["X15"] and there.has("files:current") == old
    assert len(there.has("files:versions")) == (20 if what == "older letters" else 0)


def test_the_hold_of_a_restore_ends_when_the_files_are_said_to_be_here_and_not_before(cl, there, monkeypatch):
    """A page that was open since before the restore still had the button for the hold of that time, "These changes were mine: carry on".
    That let go of this one, and what hadn't been put back yet went from the copy the same night."""
    from onenas import changes, db
    old, waits = _restored(cl, there, monkeypatch, "nobody says"), "On hold until you've said your files are here, after the restore: press Finish the move on Home."
    for i in range(292, 300):
        os.rename(f"{NAS}/X15/Photos/{i}.jpg", f"{NAS}/X15/{i}.jpg on its way")
    r = cl.post("/api/changes/hold", json={"on": False})
    assert r.status_code == 409 and r.json()["detail"] == waits
    went, page = _night(cl)
    assert not went and page["status"]["message"] == waits and there.has("files:current") == old and there.has("files:versions") == []
    for i in range(292, 300):
        os.rename(f"{NAS}/X15/{i}.jpg on its way", f"{NAS}/X15/Photos/{i}.jpg")
    assert cl.post("/api/move/ready", json={"anyway": True}).status_code == 200
    assert _night(cl)[0] and there.has("files:current") == old
    # any other hold is the owner's to take off, as ever; and so is this one if it's still there when nothing waits any more
    for by in ("owner", "changes", "main", "move"):
        with db.connect() as c:
            changes.hold(c, "something", by=by)
        assert cl.post("/api/changes/hold", json={"on": False}).json() == {"hold": None}


def test_after_a_restore_its_written_down_before_the_copies_can_go_on(cl, there, monkeypatch):
    """The hold is what they wait for, and one can begin the moment it's lifted. And what the backup knew of a copy that's kept stays, whatever
    folders were chosen on the new NAS before the restore."""
    from onenas import changes, config, db
    _restored(cl, there, monkeypatch, "the same disk")
    with db.connect() as c:
        o = json.loads(db.get_state(c, "files_offsite_other"))
        db.set_state(c, "files_offsite_other", json.dumps({**o, "kept": {"X15": "2026-12-01"}}))
    chosen, seen, real = config.FILES_OFFSITE, [], changes.release

    def release(c):
        seen.append(json.loads(db.get_state(c, "files_offsite_other")))
        real(c)
    monkeypatch.setattr(changes, "release", release)
    monkeypatch.setattr(config, "refresh", lambda *a, **k: None)
    monkeypatch.setattr(config, "FILES_OFFSITE", [])
    assert cl.post("/api/move/ready", json={"anyway": True}).status_code == 200
    assert [(o["there"], o["kept"]) for o in seen] == [("", {"X15": "2026-12-01"})]
    monkeypatch.setattr(config, "FILES_OFFSITE", chosen)
    assert _night(cl)[1]["other_disk"] == ["X15"]


@pytest.mark.parametrize("where", WHERE)
def test_after_a_restore_with_everything_here_nobody_is_asked(cl, there, monkeypatch, where):
    """It's looked at once, and from then on the copy is as the folders are. So is what was saved meanwhile, or the odd file that was deleted."""
    old = _restored(cl, there, monkeypatch, where)
    for i in range(6):
        _saved(f"X15/Letters/{i:02}.odt", NEW + ", and January's")
    os.unlink(f"{NAS}/X15/Photos/000.jpg")
    assert cl.post("/api/move/ready", json={"anyway": True}).status_code == 200
    went, page = _night(cl)
    assert went and page["other_disk"] == [] and there.has("files:current") == [p for p in old if p != "X15/Photos/000.jpg"]
    there.asked.clear()
    assert _night(cl)[0] and not [a for a, _ in there.asked if a[0] in ("lsf", "lsjson") and a[-1].startswith("files:current/")]


# ---------------------------------------------------------------- names that are no text
LATIN = "caf\udce9.txt"            # how Python has a name that an old computer wrote as b"caf\xe9.txt" (a Mac's disk takes none, so it's played here)


def _an_old_name(monkeypatch):
    """X15/Docs/plain.txt is on the disk under a name that isn't UTF-8. rclone keeps it as "caf‛E9.txt" (its manual: 'the name
    gro\\xdf will be transferred as gro‛DF'), here and there."""
    from onenas import offsite_files
    shutil.rmtree(f"{NAS}/X15/Docs")
    _file("X15/Docs/plain.txt")
    real_walk, real_as, real_sha = os.walk, offsite_files._as_it_is, offsite_files._sha
    here = lambda p: p.replace(LATIN, "plain.txt")

    def walk(top, *a, **k):
        for d, dirs, names in real_walk(top, *a, **k):
            yield d, dirs, [LATIN if n == "plain.txt" else n for n in names]
    monkeypatch.setattr(offsite_files, "os", SimpleNamespace(**{**vars(os), "walk": walk}))            # and not for the stand-in, which reads the disk as it is
    monkeypatch.setattr(offsite_files, "_as_it_is", lambda p: real_as(here(p)))
    monkeypatch.setattr(offsite_files, "_sha", lambda p: real_sha(here(p)))


def test_a_file_whose_name_is_no_text_doesnt_count_as_one_that_reads_back_differently(cl, there, monkeypatch):
    """rclone writes such a name its own way, so under the one it has here there's nothing in the copy: a copy that went well was said to
    have a file that reads back differently, by mail as well. And neither the page nor Tasks could be sent with that name in them."""
    _an_old_name(monkeypatch)
    went, page = _night(cl)
    assert went and page["status"]["check"] == {"ok": True, "checked": 0, "bad": []} and page["status"]["message"].endswith(" s")
    assert [cl.get(u).status_code for u in ("/api/offsite", "/api/tasks")] == [200, 200]


def test_what_an_older_onenas_wrote_down_with_such_a_name_can_be_read(cl, there):
    """It's there still after the update, until the next copy."""
    from onenas import db
    said = f"Copied 1 folder in 1 s, but 1 file read back differently: X15/Docs/{LATIN}"
    with db.connect() as c:
        db.set_state(c, "files_offsite_status", json.dumps({"state": "done", "message": said, "folders": ["X15/Docs"], "at": "2026-12-24T03:00:00+00:00",
                                                            "check": {"ok": False, "checked": 1, "bad": [f"X15/Docs/{LATIN}"]}}))
    st = cl.get("/api/offsite/files").json()["status"]
    assert st["check"]["bad"] == ["X15/Docs/caf?.txt"] and st["message"].endswith(": X15/Docs/caf?.txt")
    assert [cl.get(u).status_code for u in ("/api/offsite", "/api/tasks")] == [200, 200]


def test_what_rclone_says_is_read_whatever_letters_it_has(monkeypatch, tmp_path):
    """Its own words have such a name in them as it is on the disk, and there reading them was an error that no one could read."""
    from onenas import config, offsite
    fake = tmp_path / "bin" / "rclone"
    fake.parent.mkdir()
    fake.write_bytes(b"#!/bin/sh\ncase \"$*\" in *lsf*) printf 'caf\\351.txt\\n';; *) echo x;; esac\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}:{os.environ['PATH']}")
    for k, v in (("OFFSITE_KIND", "s3"), ("OFFSITE_BUCKET", "b"), ("OFFSITE_KEY_ID", "k"), ("OFFSITE_SECRET", "s"), ("OFFSITE_PASSPHRASE", "a long passphrase")):
        monkeypatch.setattr(config, k, v)
    assert offsite._rclone(["lsf", "files:"]) == "caf\ufffd.txt\n"
    with offsite.stopped_when(lambda: False):
        assert offsite._rclone(["lsf", "files:"]) == "caf\ufffd.txt\n"


# ---------------------------------------------------------------- what's in a locked folder
def _lock(*folders):
    from onenas import db
    with db.connect() as c:
        db.set_state(c, "locked_folders", json.dumps(list(folders)))


SECRET = "divorce papers.txt"


@pytest.fixture()
def told(monkeypatch):
    """What the owner is told by mail or on the phone."""
    from onenas import notify
    out = []
    monkeypatch.setattr(notify, "enabled", lambda *a: True)
    monkeypatch.setattr(notify, "tell", lambda *a, **k: out.append(a[:2]))
    return out


def test_a_file_in_a_locked_folder_that_reads_back_differently_is_told_by_its_folder(cl, there, monkeypatch, told):
    """Its name was on the page, in Tasks and in a mail, though what a locked folder holds is told nowhere else."""
    shutil.rmtree(f"{NAS}/X15/Docs")
    _file(f"X15/Docs/Vault/{SECRET}")
    _lock("X15/Docs/Vault")
    monkeypatch.setattr(there, "_hashsum", lambda plain, opts: "0" * 64 + "  x\n")
    went, page = _night(cl)
    said = json.dumps([page["status"], told, cl.get("/api/tasks").json()])
    assert SECRET not in said and page["status"]["check"]["bad"] == ["X15/Docs/Vault"]
    assert page["status"]["message"].endswith("but 1 file read back differently: X15/Docs/Vault")


WORDS = [
    "Failed to copy: failed to open source object: open {root}/X15/Docs/Vault/{secret}: permission denied",
    "2026/12/25 03:10:01 ERROR : Vault/{secret}: Failed to copy: failed to open source object: open {root}/X15/Docs/Vault/{secret}: permission denied",
    "Vault/{secret}: corrupted on transfer: sizes differ 12 vs 10",
    "failed to read directory entry: failed to read directory \"Vault/{secret}\": input/output error",
]


@pytest.mark.parametrize("words", WORDS)
@pytest.mark.parametrize("chosen", ["X15/Docs", "X15/Docs/Vault", "X15/Docs/Vault/Papers"])
def test_rclones_words_on_a_locked_folder_dont_name_whats_in_it(cl, there, told, words, chosen):
    """It names the file that it couldn't copy. chosen: a folder with a locked one in it, that one itself, or a folder in it."""
    from onenas import config, db
    _file(f"X15/Docs/Vault/{SECRET}")
    _file(f"X15/Docs/Vault/Papers/{SECRET}")
    _file("X15/More/a.txt")
    _lock("X15/Docs/Vault")
    _choose(cl, chosen, "X15/More")

    def meanwhile(args):
        if args[0] in ("sync", "copy") and args[2].endswith(chosen):
            raise RuntimeError(words.format(root=config.DATA_ROOT, secret=SECRET))
    there.meanwhile = meanwhile
    went, page = _night(cl)
    with db.connect() as c:
        kept = db.get_state(c, "files_offsite_status")
    said = json.dumps([page, told, cl.get("/api/tasks").json(), kept, _history(cl, "")])
    assert went is False and "divorce" not in said and "in X15/Docs/Vault, which is locked" in page["status"]["message"]
    if "denied" in words:
        assert page["status"]["message"].endswith("which is locked: permission denied")


def test_rclones_words_on_anything_else_stay_as_they_are(cl, there):
    """A locked folder beside it changes nothing in them, nor does one with a name that's a part of the file's."""
    from onenas import config, offsite_files
    _lock("X15/Docs/Vault", "X15/Other", "Vaul")
    for words in (f"open {config.DATA_ROOT}/X15/Docs/Vaults/a.txt: permission denied", "In the Old_Vault/a.txt: corrupted on transfer", "the storage is full: quota exceeded",
                  f"open {config.DATA_ROOT}/X15/Docs/Vault: permission denied"):
        assert offsite_files._words(words, "X15/Docs") == words


@pytest.mark.parametrize("for_good", [True, False])
@pytest.mark.parametrize("why, left", [
    ("connection refused", "Couldn't reach the storage"),
    ("no route to host", "Failed to create file system for something in X15Disk/Docs/Vault, which is locked: no route to host")])
def test_a_storage_that_goes_away_while_its_asked_about_a_locked_file_doesnt_name_it(cl, there, monkeypatch, tmp_path, told, caplog, why, left, for_good):
    """To tell an older backup from the disk that was copied, the storage is asked about a few files by their names there, and rclone
    repeats what it was asked for: the page, the alert and Tasks had it. for_good: that's the end of the night; or it answers again."""
    from onenas import db, offsite
    caplog.set_level("INFO", "onenas.offsite_files")
    _nas_with_volumes(monkeypatch, tmp_path)
    for i in range(12):
        _saved(f"X15Disk/Docs/Vault/divorce papers {i}.txt", "x" * i + "!", 30)
    _lock("X15Disk/Docs/Vault")
    _choose(cl, "X15Disk")
    assert _night(cl)[0]
    _goes_to(cl, tmp_path, "/volume3")
    asked = []

    def away(args):
        if args[0] == "lsjson" or (asked and for_good):
            asked.append(args[-1])
            raise RuntimeError(offsite._plain(f'Failed to create file system for "{args[-1]}": failed to make remote "off:x/abc" to wrap: couldn\'t connect SSH: dial tcp 192.0.2.4:22: connect: {why}'))
    there.meanwhile = away
    went, page = _night(cl)
    assert asked[0].startswith("files:current/X15Disk/Docs/Vault/divorce papers ") and went is not for_good
    with db.connect() as c:
        kept = db.get_state(c, "files_offsite_status")
    said = json.dumps([page, told, cl.get("/api/tasks").json(), kept, _history(cl, "")]) + caplog.text
    assert "divorce" not in said and left in (page["status"]["message"] if for_good else caplog.text)


@pytest.mark.parametrize("words, said", [
    ("SignatureDoesNotMatch: The request signature we calculated does not match", "The key ID or secret isn't right, or can't write to that bucket"),
    ("Failed to sync: NoSuchBucket: The specified bucket does not exist", "That bucket doesn't exist"),
    ('Failed to create file system for "files:current/X15/Docs/Vault": couldn\'t connect SSH: ssh: handshake failed: EOF', "The SFTP name or password isn't right"),
    ('Failed to create file system for "files:current/X15/Docs/Vault": couldn\'t connect SSH: dial tcp 192.0.2.4:22: i/o timeout', "Couldn't reach the storage"),
    ("Failed to sync: write tcp 192.0.2.7:5123->192.0.2.4:443: write: connection reset by peer", "Something in X15/Docs/Vault, which is locked: connection reset by peer")])
def test_whats_wrong_with_the_storage_is_said_of_a_locked_folder_too(cl, there, told, words, said):
    """All of the chosen folder is locked, so any name in rclone's words can be one that isn't told. They were left out whole: a wrong key,
    or a storage that was off, was "Something in X15/Docs/Vault, which is locked", as if the lock were in the way."""
    from onenas import offsite
    _file(f"X15/Docs/Vault/{SECRET}")
    _choose(cl, "X15/Docs/Vault")
    _lock("X15/Docs/Vault")
    assert _night(cl)[0]

    def wrong(args):
        raise RuntimeError(offsite._plain(words))
    there.meanwhile = wrong
    went, page = _night(cl)
    assert went is False and page["status"]["message"] == said and told[-1][1] == f"Off-site copy of your files failed: {said}"


def test_what_onenas_says_itself_is_said_of_a_locked_folder_too(cl, there, monkeypatch):
    """That it took too long, or that there's no room to put it back: that names nothing."""
    from onenas import offsite, organize
    _file(f"X15/Docs/Vault/{SECRET}")
    _choose(cl, "X15/Docs/Vault")
    _lock("X15/Docs/Vault")
    assert _night(cl)[0]
    _set_up_anew(cl)                                     # (so that it's looked at before it's copied)
    late = []

    def slow(args):
        late.append(args)
        raise offsite.Slow(offsite._too_long(600 if args[0] == "lsf" else 24 * 3600))
    there.meanwhile = slow
    went, page = _night(cl)
    assert went is False and late and page["status"]["message"] == "The storage didn't answer in 10 minutes, so OneNAS stopped waiting"

    def back():
        cl.post("/api/offsite/files/restore", json={"folder": "X15/Docs/Vault", "night": "current"})
        return _until(lambda: not (o := cl.get("/api/offsite/files").json())["putting_back"] and o["put_back"])[0]["error"]
    assert back() == "It took longer than 24 hours, so OneNAS stopped it"

    def full(path):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(organize, "make_dirs", full)
    assert back() == "its folder couldn't be made on the NAS (No space left on device)"


def test_what_rclone_had_listed_when_the_nas_ended_it_is_no_reason(monkeypatch, tmp_path):
    """A NAS that's short of memory ends rclone, which has no last words then. What it had put out by that moment was taken for them: the
    name of a file."""
    from onenas import offsite
    fake = tmp_path / "bin" / "rclone"
    fake.parent.mkdir()
    fake.write_text(f"#!/bin/sh\necho '12;Vault/{SECRET}'\nkill -9 $$\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}:{os.environ['PATH']}")
    monkeypatch.setattr(offsite, "_env", dict)
    with pytest.raises(RuntimeError) as e:
        offsite._rclone(["lsf", "--format=sp", "--recursive", "--files-only", "files:current/X15/Docs"])
    assert str(e.value) == "rclone failed"


@pytest.mark.parametrize("name, quoted", [('Mum\'s "own"', 'Mum\'s \\"own\\"'), ("Vault\u00a02", "Vault\\u00a02"), ("a\\b", "a\\\\b")])
def test_a_locked_folder_that_rclone_cant_put_in_quotes_as_it_is(cl, name, quoted):
    """It writes a quotation mark, a backslash, or a space that isn't one its own way there: the folder wasn't found in its words, and what's in it stayed."""
    from onenas import offsite_files
    _lock(f"X15/Docs/{name}")
    said = offsite_files._words(f'Failed to sync: error reading source directory "{quoted}/to the lawyer": failed to open directory: input/output error', "X15/Docs")
    assert said == f"Something in X15/Docs/{name}, which is locked: input/output error"


def test_a_locked_folder_thats_put_back_is_locked_where_it_lies(cl, there):
    """Put back from off-site, what was locked lay open in _restored: it could be opened without the password, was read, and turned up
    in searches."""
    from onenas import db, scanner
    _file(f"X15/Docs/Vault/{SECRET}", "nobody else's business")
    _file("X15/Docs/Vault/In it/b.txt")
    _lock("X15/Docs/Empty vault", "X15/Docs/Vault", "X15/Elsewhere")
    os.makedirs(f"{NAS}/X15/Docs/Empty vault")
    assert _night(cl)[0]
    seen = []
    there.meanwhile = lambda args: seen.append(_locked()) if args[0] == "copy" else None
    to = cl.post("/api/offsite/files/restore", json={"folder": "X15/Docs", "night": "current"}).json()["to"]
    assert _until(lambda: (cl.get("/api/offsite/files").json()["put_back"] or [{}])[0].get("ok"))
    assert f"{to}/Vault" in seen[0], "it was locked when all had come, and not before"
    assert open(f"{NAS}/{to}/Vault/{SECRET}").read() == "nobody else's business"
    assert _locked() == sorted(["X15/Docs/Empty vault", "X15/Docs/Vault", "X15/Elsewhere", f"{to}/Vault"])            # nothing came for the empty one
    with db.connect() as c:
        scanner.scan(c)
        paths = [r["path"] for r in c.execute("SELECT path FROM items WHERE starts_with(path, '_restored/')")]
    assert paths == [f"{to}/a.txt"]


def _locked():
    from onenas import db, locked
    with db.connect() as c:
        return sorted(locked.folders(c))


def test_a_folder_in_a_locked_one_is_locked_when_its_put_back(cl, there):
    _file(f"X15/Docs/Papers/{SECRET}")
    _lock("X15/Docs")
    _choose(cl, "X15/Docs/Papers")
    assert _night(cl)[0]
    to = cl.post("/api/offsite/files/restore", json={"folder": "X15/Docs/Papers", "night": "current"}).json()["to"]
    assert _until(lambda: (cl.get("/api/offsite/files").json()["put_back"] or [{}])[0].get("ok"))
    assert _locked() == sorted(["X15/Docs", to])


@pytest.mark.parametrize("comes", [True, False])
def test_putting_back_that_fails_names_nothing_locked_and_keeps_the_lock_on_what_came(cl, there, comes):
    from onenas import config
    _file(f"X15/Docs/Vault/{SECRET}")
    _lock("X15/Docs/Vault")
    assert _night(cl)[0]
    real = there._copy

    def copy(plain, opts):
        if comes:
            real(plain, opts)
        to = os.path.relpath(plain[1], config.DATA_ROOT)
        raise RuntimeError(f"Failed to copy: mkstemp {config.DATA_ROOT}/{to}/Vault/{SECRET}.123.partial: no space left on device")
    there._copy = copy
    to = cl.post("/api/offsite/files/restore", json={"folder": "X15/Docs", "night": "current"}).json()["to"]
    back = _until(lambda: cl.get("/api/offsite/files").json()["put_back"])[0]
    assert not back["ok"] and "divorce" not in json.dumps([back, _history(cl, "Putting back")])
    assert back["error"].startswith("Failed to copy: mkstemp something in X15/Docs/Vault, which is locked: no space left on device")
    assert _locked() == sorted(["X15/Docs/Vault", *([f"{to}/Vault"] if comes else [])])


def test_whats_put_back_is_the_owners_alone(cl, there):
    """A person's private folder, put back from off-site, lay in _restored for every account to see."""
    from fastapi.testclient import TestClient
    from onenas import api, auth, db, scanner
    assert cl.post("/api/accounts", json={"name": "Kim", "password": "Another-Strong-Pass-88", "role": "editor"}).status_code == 200
    auth.reset_limits()
    kim = TestClient(api.app)
    assert kim.post("/api/login", json={"name": "Kim", "password": "Another-Strong-Pass-88"}).status_code == 200
    _file("X15/Docs/diary.txt", "a word only in this diary: zanzibarite")
    assert _night(cl)[0]
    to = cl.post("/api/offsite/files/restore", json={"folder": "X15/Docs", "night": "current"}).json()["to"]
    assert _until(lambda: (cl.get("/api/offsite/files").json()["put_back"] or [{}])[0].get("ok"))
    with db.connect() as c:
        scanner.scan(c)
        iid = c.execute("SELECT id FROM items WHERE path = %s", (f"{to}/diary.txt",)).fetchone()["id"]
    names = lambda who: [f["name"] for f in who.get("/api/browse", params={"path": ""}).json()["folders"]]
    assert "_restored" in names(cl) and "_restored" not in names(kim)
    assert cl.get(f"/api/items/{iid}").status_code == 200 and kim.get(f"/api/items/{iid}").status_code in (403, 404)
    assert kim.get("/api/browse", params={"path": to}).status_code in (403, 404)
    assert kim.get("/api/browse", params={"path": "X15/Docs"}).status_code == 200


@pytest.mark.parametrize("how", ["shared", "one of its folders"])
def test_what_was_put_back_for_somebody_can_be_given_to_them(cl, there, how):
    """The owner puts a folder back for whose it is, and shares it with that account, or makes it one of the account's folders. It was on
    the account's page, and couldn't be opened from there: what's put back was the owner's alone whatever the owner said."""
    from fastapi.testclient import TestClient
    from onenas import api, auth, db, scanner
    _file("X15/Docs/Letters/zanzibar.txt")
    _file("X15/Docs/Mine/zanzibar.txt")
    assert _night(cl)[0]
    to = cl.post("/api/offsite/files/restore", json={"folder": "X15/Docs", "night": "current"}).json()["to"]
    assert _until(lambda: (cl.get("/api/offsite/files").json()["put_back"] or [{}])[0].get("ok"))
    shutil.rmtree(f"{NAS}/X15/Docs")
    given = f"{to}/Letters"
    who = {"name": "Kim", "password": "Another-Strong-Pass-88", "role": "editor", **({} if how == "shared" else {"folders": ["X15", given]})}
    uid = cl.post("/api/accounts", json=who).json()["id"]
    if how == "shared":
        assert cl.post("/api/shared/folders", json={"path": given, "users": [uid]}).json()["shared_with"] == [uid]
    auth.reset_limits()
    kim = TestClient(api.app)
    assert kim.post("/api/login", json={"name": "Kim", "password": "Another-Strong-Pass-88"}).status_code == 200
    with db.connect() as c:
        scanner.scan(c)
        iid, beside = (c.execute("SELECT id FROM items WHERE path = %s", (f"{p}/zanzibar.txt",)).fetchone()["id"] for p in (given, f"{to}/Mine"))
    opens = lambda path: kim.get("/api/browse", params={"path": path}).status_code == 200
    finds = lambda who: sorted(r["path"] for r in who.get("/api/search", params={"q": "zanzibar"}).json()["results"])
    assert finds(cl) == [f"{given}/zanzibar.txt", f"{to}/Mine/zanzibar.txt"]
    assert opens(given) and kim.get(f"/api/items/{iid}").status_code == 200 and finds(kim) == [f"{given}/zanzibar.txt"]
    # and nothing else of what lies there: an account that's kept to some folders may open the way to them, on which it sees nothing beside them
    assert not opens(f"{to}/Mine") and kim.get(f"/api/items/{beside}").status_code in (403, 404)
    way = kim.get("/api/browse", params={"path": to})
    assert way.status_code == 404 if how == "shared" else ([f["name"] for f in way.json()["folders"]], way.json()["files"]) == (["Letters"], []), way.text
    if how == "shared":
        sid = kim.get("/api/shared").json()["folders"][0]["id"]
        assert cl.delete(f"/api/shared/folders/{sid}").status_code == 200
        assert not opens(given) and kim.get(f"/api/items/{iid}").status_code in (403, 404) and finds(kim) == []


def test_a_put_back_thats_cut_short_leaves_no_lock_on_what_never_came(cl, there):
    """What was locked is locked where it's going to lie before anything comes. When OneNAS was restarted by then, a folder that isn't there
    stayed among the locked ones in Settings."""
    from onenas import db, offsite_files
    to = "_restored/2026-12-25 030000 current/X15/Docs"
    _file(f"{to}/Vault/came.txt")
    _lock("X15/Docs/Vault", f"{to}/Vault", f"{to}/Never came")
    with db.connect() as c:
        db.set_state(c, "files_offsite_put_backs", json.dumps({"going": [{"folder": "X15/Docs", "night": "current", "to": to, "at": "2026-12-25T03:00:00+00:00"}], "last": None}))
        offsite_files.settle(c)
    assert _locked() == sorted(["X15/Docs/Vault", f"{to}/Vault"])


# ---------------------------------------------------------------- the line in Tasks
def test_a_backup_on_its_way_there_is_shown_as_running_while_the_folders_are_on_hold(cl, there, monkeypatch):
    """The newest backup of the database goes there also while lots of files changed at once: the line said "paused" all that time, with
    the bar of what was going."""
    from onenas import changes, tasks
    hold = {"by": "alarm", "at": "2026-12-25T03:00:00+00:00", "n": 500, "changed": 500, "deleted": 0}
    monkeypatch.setattr(changes, "held", lambda c: hold)
    line = lambda: next(t for t in cl.get("/api/tasks").json()["tasks"] if t["key"] == "offsite")
    assert line()["state"] == "paused"
    monkeypatch.setattr(tasks, "_jobs", lambda c, procs: [{"key": "offsite", "since": time.time(), "detail": "onenas-2026-12-25_0300.dump", "active": True}])
    now = line()
    assert now["state"] == "running" and "onenas-2026-12-25_0300.dump" in now["detail"] and "Your chosen folders: " in now["detail"]


# ---------------------------------------------------------------- with the real rclone, where there is one
@pytest.mark.skipif(not shutil.which("rclone"), reason="rclone isn't on this computer")
def test_what_the_look_asks_of_the_real_rclone(monkeypatch, tmp_path):
    from onenas import config, offsite, offsite_files
    top = tmp_path / "there"
    (top / "a folder").mkdir(parents=True)
    (top / "a folder" / "b;c.txt").write_text("five!")
    (top / "a.txt").write_text("abc")
    os.utime(top / "a.txt", ns=(0, 1_700_000_000_123_456_789))

    def rclone(args, timeout=0):
        import subprocess
        r = subprocess.run(["rclone", "--config", "/dev/null", *[a.replace("files:current/X", str(top)) for a in args]], capture_output=True, encoding="utf-8", errors="replace")
        if r.returncode in (3, 4):
            raise offsite.NotThere()
        assert r.returncode == 0, r.stderr
        return r.stdout
    monkeypatch.setattr(offsite, "_rclone", rclone)
    assert sorted(offsite_files._listed("files:current/X"), key=lambda x: x[1]) == [(-1, "a folder/"), (3, "a.txt")]
    assert sorted(offsite_files._listed("files:current/X", "--recursive", "--files-only"), key=lambda x: x[1]) == [(5, "a folder/b;c.txt"), (3, "a.txt")]
    assert abs(offsite_files._saved("files:current/X/a.txt") - 1_700_000_000.123456) < 0.01
    assert offsite_files._saved("files:current/X/none.txt") is None
    assert config.DATA_ROOT                                                           # (nothing of the NAS's own is touched here)
