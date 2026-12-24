"""Upkeep, and what's beside the files: a volume that takes another one's place, the updater while it's busy, after it was
away and when Docker refuses it, loops whose database is away for a moment, cloud drives, letters like ö in passwords and
folders, and PDFs of thousands of pages."""
import json
import os
import shutil

from conftest import client, reset_db  # noqa: F401
from test_fixes_v3 import T7, _choose, _indexed, _mounted, _on_the_list, _state, drive, nas, updater  # noqa: F401  (three of them fixtures)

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
