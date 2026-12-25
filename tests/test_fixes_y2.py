"""Faults noted in passing by the ones who fixed the others, in importing a Google or Apple export (importer.py).
Each test failed before its fix."""
import io
import json
import os
import shutil
import tarfile
import time
import zipfile
from datetime import datetime, timezone

import pytest

from conftest import client, reset_db

NAS = "/tmp/nas2"
AT = datetime(2019, 7, 4, 12)
YEAR = "Takeout/Google Photos/Photos from 2019"


@pytest.fixture()
def imp():
    reset_db()
    for n in os.listdir(NAS) if os.path.isdir(NAS) else []:
        if n.startswith(("Y2", "Photos", "Imports")):
            shutil.rmtree(os.path.join(NAS, n), ignore_errors=True)
    os.makedirs(os.path.join(NAS, "Y2"), exist_ok=True)
    return client(addons=())


def _run(c, paths, wait=600):
    r = c.post("/api/import", json={"paths": paths})
    assert r.status_code == 200, r.text
    for _ in range(wait):
        st = c.get("/api/import").json()["status"]
        if st and st["state"] != "running":
            return st
        time.sleep(0.1)
    raise AssertionError("import didn't finish")


def _tree(*top):
    return sorted(os.path.relpath(os.path.join(dp, n), NAS) for t in top for dp, _, names in os.walk(os.path.join(NAS, t)) for n in names)


def _put(rel, body):
    full = os.path.join(NAS, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(body.encode() if isinstance(body, str) else body)
    return full


def _pack(name, files, at=None):
    """An export as it comes: an archive in Y2/. (at: the date that's in it for its files, or now)"""
    with zipfile.ZipFile(os.path.join(NAS, "Y2", name), "w") as zf:
        for path, body in files.items():
            zf.writestr(zipfile.ZipInfo(path, at.timetuple()[:6]) if at else path, body)
    return f"Y2/{name}"


def _unpack(folder, files):
    """The same, unpacked into a folder in Y2/."""
    for path, body in files.items():
        _put(f"Y2/{folder}/{path}", body)
    return f"Y2/{folder}"


def _jpeg(color=(200, 10, 10), taken=None):
    from io import BytesIO
    from PIL import Image
    b, exif = BytesIO(), Image.Exif()
    if taken:                                       # it says itself when that was
        exif[306] = f"{taken:%Y:%m:%d %H:%M:%S}"
    Image.new("RGB", (8, 8), color).save(b, "JPEG", exif=exif)
    return b.getvalue()


def _record(at=AT):
    return json.dumps({"photoTakenTime": {"timestamp": str(int(at.timestamp()))}})


def _read():
    """What the worker does in the hours after files arrive: found by a scan, and known by their contents."""
    from onenas import db, extract, scanner
    with db.connect() as conn:
        scanner.scan(conn)
        for r in conn.execute("SELECT id, path, size FROM items WHERE hash IS NULL").fetchall():
            conn.execute("UPDATE items SET hash = %s, status = 'done' WHERE id = %s", (extract.file_hash(os.path.join(NAS, r["path"]), r["size"]), r["id"]))


# ---------------------------------------------------------------- a big file that only looks like one that's here
def test_another_big_file_of_the_same_size_is_imported(imp):
    """Over 64 MB a file is known by its size and three pieces of it. Another one with those in common (an image of the
    same memory card, a year later) was "already on the NAS", and who deleted the export after that had lost it."""
    from onenas import extract
    c, size = imp, extract.FULL_HASH_LIMIT + (1 << 20)      # 65 MB
    block = os.urandom(1 << 20)
    one = os.path.join(NAS, "Y2/Disks/card-2023.img")
    os.makedirs(os.path.dirname(one))
    with open(one, "wb") as f:
        for _ in range(size >> 20):
            f.write(block)
    _read()
    # the one in the export: as big, and the same at its start, middle and end
    two = os.path.join(NAS, "Y2/card-2024.img")
    shutil.copyfile(one, two)
    with open(two, "r+b") as f:
        f.seek(10 << 20)
        f.write(b"another year's pictures " * 40000)
    assert extract.file_hash(one, size) == extract.file_hash(two, size)
    with zipfile.ZipFile(os.path.join(NAS, "Y2/takeout-20261201T000000Z-001.zip"), "w", zipfile.ZIP_STORED) as z:
        z.write(two, "Takeout/Drive/Disks/card-2024.img")
        z.write(one, "Takeout/Drive/Disks/card-2023.img")           # and the one that is here
    st = _run(c, ["Y2/takeout-20261201T000000Z-001.zip"], wait=1200)
    assert st["state"] == "done" and not st["errors"], st
    assert (st["imported"], st["duplicates"]) == (1, 1), f"a different file was taken for one that's here: {st['message']!r}"
    assert _tree("Imports") == ["Imports/Google Drive/Disks/card-2024.img"]
    with open(os.path.join(NAS, "Imports/Google Drive/Disks/card-2024.img"), "rb") as a, open(two, "rb") as b:
        assert a.read() == b.read()


def test_big_files_that_only_look_alike_are_each_imported_once(imp, monkeypatch):
    """The same with the limit lowered, to try more of it: several in one export, the same name on the NAS, and again."""
    from onenas import extract
    monkeypatch.setattr(extract, "FULL_HASH_LIMIT", 1 << 20)
    monkeypatch.setattr(extract, "CHUNK", 1 << 16)
    c, base = imp, os.urandom(2 << 20)

    def other(n):                                   # different in a place that the checksum doesn't look at
        return base[:300_000] + f"another one, number {n}".encode().ljust(64) + base[300_064:]
    assert len({extract.file_hash(_put(f"Y2/tmp/{n}", other(n)), len(base)) for n in range(3)}) == 1 and len(other(1)) == len(base)
    shutil.rmtree(os.path.join(NAS, "Y2/tmp"))
    _put("Y2/Disks/here.img", base)
    _read()
    disks = {"Takeout/Drive/a/one.img": other(1), "Takeout/Drive/b/two.img": other(2), "Takeout/Drive/c/one again.img": other(1), "Takeout/Drive/d/here.img": base}
    want = ["Imports/Google Drive/a/one.img", "Imports/Google Drive/b/two.img"]
    export = _pack("takeout-20261201T000000Z-001.zip", disks)
    st = _run(c, [export])
    assert (st["state"], st["imported"], st["duplicates"], st["errors"]) == ("done", 2, 2, []) and _tree("Imports") == want, (st, _tree("Imports"))
    # again, before the worker has read what that brought and after: nothing comes twice
    for _ in range(2):
        st = _run(c, [export])
        assert (st["imported"], st["duplicates"]) == (0, 4) and _tree("Imports") == want, (st, _tree("Imports"))
        _read()
    # one of the same name that isn't the same file gets a name of its own, and what's there stays as it is
    st = _run(c, [_pack("takeout-20261202T000000Z-001.zip", {"Takeout/Drive/a/one.img": other(3)})])
    assert (st["imported"], st["duplicates"]) == (1, 0) and _tree("Imports") == ["Imports/Google Drive/a/one (2).img", *want], (st, _tree("Imports"))
    for name, body in (("one", other(1)), ("one (2)", other(3))):
        with open(os.path.join(NAS, f"Imports/Google Drive/a/{name}.img"), "rb") as f:
            assert f.read() == body


# ---------------------------------------------------------------- a file that the bit-rot check found damaged
def _damage(rel):
    """The disk loses a piece of a file: the same size and date, other contents. And the bit-rot check finds it."""
    from onenas import db, integrity
    full = os.path.join(NAS, rel)
    was = os.stat(full)
    with open(full, "r+b") as f:
        f.seek(4096)
        f.write(b"\0" * 4096)
    os.utime(full, ns=(was.st_atime_ns, was.st_mtime_ns))
    with db.connect() as conn:
        row = conn.execute("SELECT id, path, size, mtime, hash FROM items WHERE path = %s", (rel,)).fetchone()
        assert integrity.check_one(conn, row) == "bad"
    with open(full, "rb") as f:
        return f.read()


def test_the_good_copy_of_a_file_the_bit_rot_check_found_damaged_is_imported(imp):
    """A damaged file still counted as "already on the NAS", by the checksum it had when it was whole. So the good copy
    of it in an export was left there: Status says to put such a file right from a copy of your own, and the Import
    page to delete the exports."""
    c, good, month = imp, _jpeg() + b"the rest of a holiday picture " * 2000, "Photos/Imported/Google/2019/07"
    export = _pack("takeout-20261201T000000Z-001.zip", {f"{YEAR}/IMG_1.jpg": good, f"{YEAR}/IMG_1.jpg.supplemental-metadata.json": _record()})
    _put("Y2/Pictures/IMG_1.jpg", good)
    _read()
    _damage("Y2/Pictures/IMG_1.jpg")
    assert [i["path"] for i in c.get("/api/integrity").json()["issues"]] == ["Y2/Pictures/IMG_1.jpg"]      # Status says so
    st = _run(c, [export])
    assert st["state"] == "done" and (st["imported"], st["duplicates"]) == (1, 0), f"the export's good one wasn't imported: {st['message']!r}"
    with open(os.path.join(NAS, month, "IMG_1.jpg"), "rb") as f:
        assert f.read() == good
    # again, before the worker has read it and after: what's here and sound is skipped
    for _ in range(2):
        st = _run(c, [export])
        assert (st["imported"], st["duplicates"]) == (0, 1) and _tree("Photos") == [f"{month}/IMG_1.jpg"], st
        _read()
    # the one an import brought is damaged too: the good one gets a name of its own, and the damaged one isn't written over
    bad = _damage(f"{month}/IMG_1.jpg")
    st = _run(c, [export])
    assert (st["imported"], st["duplicates"]) == (1, 0) and _tree("Photos") == [f"{month}/IMG_1 (2).jpg", f"{month}/IMG_1.jpg"], st
    with open(os.path.join(NAS, month, "IMG_1.jpg"), "rb") as was, open(os.path.join(NAS, month, "IMG_1 (2).jpg"), "rb") as new:
        assert (was.read(), new.read()) == (bad, good)


# ---------------------------------------------------------------- the folder a Takeout was unpacked into
def test_the_folder_around_takeout_can_be_picked(imp):
    """Windows unpacks an archive into a folder called after it, with Takeout inside. Who picked that folder got
    Drive's files in "Imports/Google takeout-…-001/Takeout/Drive"."""
    c, year = imp, "Google Photos/Photos from 2019"
    one = _unpack("takeout-20261201T000000Z-001/Takeout", {"Drive/Taxes/2023.txt": "t", f"{year}/IMG_1.jpg": _jpeg(), f"{year}/IMG_1.jpg.supplemental-metadata.json": _record(),
                                                           f"{year}/IMG_2.jpg.supplemental-metadata.json": _record(), "Drive/vault/.obsidian/app.json": "{}"})[:-8]
    st = _run(c, [one])
    assert st["state"] == "done" and not st["errors"], st
    want = ["Imports/Google Drive/Taxes/2023.txt", "Imports/Google Drive/vault/.obsidian/app.json", "Photos/Imported/Google/2019/07/IMG_1.jpg"]
    assert _tree("Photos", "Imports") == want, f"they went to {_tree('Photos', 'Imports')}"
    assert st["message"] == "Imported 3 files; 0 were already on the NAS; 2 of Google's own records (of the photos, the albums and the export) were left out"
    # with the next part, unpacked the same way: a photo's date can be in the other one
    two = _unpack("takeout-20261201T000000Z-002/Takeout", {f"{year}/IMG_2.jpg": _jpeg((1, 2, 3)), "Drive/Taxes/2024.txt": "u"})[:-8]
    st = _run(c, [one, two])
    assert (st["state"], st["imported"], st["duplicates"], st["errors"]) == ("done", 2, 3, []), st
    assert _tree("Photos", "Imports") == sorted([*want, "Imports/Google Drive/Taxes/2024.txt", "Photos/Imported/Google/2019/07/IMG_2.jpg"])
    assert os.path.getmtime(os.path.join(NAS, "Photos/Imported/Google/2019/07/IMG_2.jpg")) == AT.timestamp()


def test_a_folder_somebody_made_for_what_they_unpacked_can_be_picked(imp):
    """The same for a folder of one's own with the parts in it as a Mac unpacks them, Takeout and "Takeout 2"."""
    c, year = imp, "Google Photos/Photos from 2019"
    _unpack("From Google", {f"Takeout/{year}/IMG_1.jpg": _jpeg(), f"Takeout 2/{year}/IMG_1.jpg.supplemental-metadata.json": _record(),
                            "Takeout 2/Drive/a.txt": "a", "Takeout/Keep/note.html": "n", "notes/Takeout": "a file of that name, further in"})
    st = _run(c, ["Y2/From Google"])
    assert st["state"] == "done" and not st["errors"], st
    got = _tree("Photos", "Imports")
    assert [p for p in got if "/notes/" not in p] == ["Imports/Google Drive/a.txt", "Imports/Google Keep/note.html", "Photos/Imported/Google/2019/07/IMG_1.jpg"], got
    assert [p for p in got if p.endswith("/notes/Takeout")] and st["imported"] == 4, got      # what's beside them comes along as well
    # a file that's called Takeout is a file
    st = _run(c, [_unpack("Loose", {"Takeout": "no folder", "b.txt": "b"})])
    assert st["state"] == "done" and _tree("Imports/Loose") == ["Imports/Loose/Takeout", "Imports/Loose/b.txt"], (st, _tree("Imports"))


@pytest.mark.parametrize("read", [False, True])
def test_the_folder_with_the_folders_windows_made_can_be_picked(imp, read):
    """Every part of an export unpacked on Windows into one folder, and that folder picked: Takeout is two folders down. Its
    photos and files all went to other places, and once the worker had read them nothing of it was imported."""
    c, year = imp, "Google Photos/Photos from 2019"
    _unpack("Google export/takeout-20261201T000000Z-001/Takeout", {"Drive/Taxes/2023.txt": "t", f"{year}/IMG_1.jpg": _jpeg(), f"{year}/metadata.json": "{}",
                                                                   f"{year}/IMG_2.jpg.supplemental-metadata.json": _record()})
    _unpack("Google export/takeout-20261201T000000Z-002/Takeout", {"Drive/House/roof.jpg": _jpeg((4, 5, 6)), f"{year}/IMG_2.jpg": _jpeg((1, 2, 3)),
                                                                   f"{year}/IMG_1.jpg.supplemental-metadata.json": _record()})
    if read:
        _read()
    st = _run(c, ["Y2/Google export"])
    assert st["state"] == "done" and not st["errors"], st
    want = ["Imports/Google Drive/House/roof.jpg", "Imports/Google Drive/Taxes/2023.txt", "Photos/Imported/Google/2019/07/IMG_1.jpg", "Photos/Imported/Google/2019/07/IMG_2.jpg"]
    assert _tree("Photos", "Imports") == want, (st["message"], _tree("Photos", "Imports"))
    assert st["message"] == "Imported 4 files; 0 were already on the NAS; 3 of Google's own records (of the photos, the albums and the export) were left out"
    # and with the next part in it as it was downloaded
    _pack("Google export/takeout-20261201T000000Z-003.zip", {"Takeout/Drive/Taxes/2024.txt": "u"})
    st = _run(c, ["Y2/Google export"])
    assert (st["state"], st["imported"], st["duplicates"], st["errors"]) == ("done", 1, 4, []) and _tree("Photos", "Imports") == sorted([*want, "Imports/Google Drive/Taxes/2024.txt"]), st


def test_two_peoples_takeouts_in_one_folder_each_keep_their_own_dates(imp):
    """A Mac unpacks a second person's export beside the first one's as "Takeout 2". Both have an IMG_1.jpg among their
    Photos from 2019, and with the folder they're in picked, one got the date of the other's."""
    year, march = "Google Photos/Photos from 2019", datetime(2019, 3, 5, 12)
    _unpack("Family", {f"Takeout/{year}/IMG_1.jpg": _jpeg(), f"Takeout/{year}/IMG_1.jpg.json": _record(),
                       f"Takeout 2/{year}/IMG_1.jpg": _jpeg((1, 2, 3)), f"Takeout 2/{year}/IMG_1.jpg.json": _record(march)})
    st = _run(imp, ["Y2/Family"])
    assert st["state"] == "done" and _tree("Photos", "Imports") == ["Photos/Imported/Google/2019/03/IMG_1.jpg", "Photos/Imported/Google/2019/07/IMG_1.jpg"], (st, _tree("Photos"))
    for month, whose in (("03", _jpeg((1, 2, 3))), ("07", _jpeg())):
        with open(os.path.join(NAS, f"Photos/Imported/Google/2019/{month}/IMG_1.jpg"), "rb") as f:
            assert f.read() == whose, month


def test_a_folder_thats_only_called_takeout_isnt_an_export(imp):
    """An album called Takeout, and the page of My Activity about Google's Takeout: with the folder around either picked, what's in
    it was taken for an export of its own."""
    c, album = imp, _unpack("Takeout/Google Photos", {"Takeout/IMG_1.jpg": _jpeg(), "Takeout/IMG_1.jpg.json": _record(), "Takeout/@eaDir/IMG_1.jpg/thumb.jpg": "the NAS's own"})
    st = _run(c, [album])
    assert st["state"] == "done" and _tree("Photos", "Imports") == ["Photos/Imported/Google/2019/07/IMG_1.jpg"], (st, _tree("Photos", "Imports"))
    st = _run(c, [_unpack("Takeout/My Activity", {"Takeout/MyActivity.html": "a", "Drive/MyActivity.html": "b"})])
    assert st["state"] == "done" and _tree("Imports") == ["Imports/My Activity/Drive/MyActivity.html", "Imports/My Activity/Takeout/MyActivity.html"], (st, _tree("Imports"))


# ---------------------------------------------------------------- whose export it is
@pytest.mark.parametrize("name, before", [("takeout-mine.zip", "takeout-20261201T000000Z-001/Takeout"), ("Google export.zip", "Google export/Takeout"),
                                          ("Takeout 2.zip", "Takeout 2"), ("takeout-mine.tgz", "./Takeout")])
def test_an_export_that_somebody_packed_again_is_googles_too(imp, name, before):
    """Unpacked to have a look and packed again, by a Mac, by Windows or with tar, it has more before its paths than Google
    puts there. Its photos went to Photos/Imported/Import, and Drive's pictures were sorted in with them, by date."""
    files = {"Drive/Taxes/2023.txt": "t", "Drive/House/roof.jpg": _jpeg((4, 5, 6)), "Google Photos/Photos from 2019/IMG_1.jpg": _jpeg(),
             "Google Photos/Photos from 2019/metadata.json": "{}", "Google Photos/Photos from 2019/IMG_1.jpg.json": _record()}
    files = {f"{before}/{k}": v for k, v in files.items()}
    if name.endswith(".tgz"):
        with tarfile.open(os.path.join(NAS, "Y2", name), "w:gz") as t:
            for path, body in files.items():
                info = tarfile.TarInfo(path)
                info.size = len(body)
                t.addfile(info, io.BytesIO(body.encode() if isinstance(body, str) else body))
    else:
        _pack(name, {**files, f"__MACOSX/{before}/Drive/Taxes/._2023.txt": "a Mac's own"})
    st = _run(imp, [f"Y2/{name}"])
    assert st["state"] == "done" and not st["errors"], st
    assert _tree("Photos", "Imports") == ["Imports/Google Drive/House/roof.jpg", "Imports/Google Drive/Taxes/2023.txt",
                                          "Photos/Imported/Google/2019/07/IMG_1.jpg"], (st["message"], _tree("Photos", "Imports"))
    assert (st["imported"], st["total"]) == (3, 3) and "; 2 of Google's own records" in st["message"], st


@pytest.mark.parametrize("read", [False, True])
def test_a_takeout_that_somebody_gave_another_name_is_googles_too(imp, read):
    src = _unpack("From Google in 2026", {"Google Photos/Photos from 2019/IMG_1.jpg": _jpeg(), "Google Photos/Photos from 2019/IMG_1.jpg.json": _record(),
                                          "Google Photos/Photos from 2019/metadata.json": "{}", "Keep/note.html": "n"})
    if read:
        _read()
    st = _run(imp, [src])
    assert st["state"] == "done" and st["imported"] == 2 and "Photos/Imported/Google/2019/07/IMG_1.jpg" in _tree("Photos"), (st["message"], _tree("Photos", "Imports"))
    assert [os.path.basename(p) for p in _tree("Imports")] == ["note.html"], _tree("Imports")          # Google's own records stay out


@pytest.mark.parametrize("unpacked", [False, True])
def test_an_old_takeout_in_icloud_drive_doesnt_make_the_export_googles(imp, unpacked):
    """A folder called Takeout or Google Photos, however deep, made an export Google's. Apple's, with an old Takeout
    that somebody keeps in their iCloud Drive, went to "Imports/Google iCloud Drive"."""
    files = {"iCloud Drive/Taxes/2023.txt": "t", "iCloud Drive/Old backups/Takeout/Keep/note.txt": "n", "iCloud Drive/Old backups/Google Photos/list.txt": "l"}
    src = _unpack("iCloud Drive Part 1 of 2", files) if unpacked else _pack("iCloud Drive Part 1 of 2.zip", files)
    st = _run(imp, [src])
    assert st["state"] == "done" and not st["errors"], st
    got = _tree("Photos", "Imports")
    assert got == ["Imports/iCloud Drive/Old backups/Google Photos/list.txt", "Imports/iCloud Drive/Old backups/Takeout/Keep/note.txt",
                   "Imports/iCloud Drive/Taxes/2023.txt"], f"they went to {got}"


@pytest.mark.parametrize("folder, into", [("iCloud Drive", "Imports/iCloud Drive"), ("iCloud Drive Part 1 of 2", "Imports/iCloud")])
def test_a_takeout_at_the_top_of_somebodys_drive_is_a_folder_of_theirs(imp, folder, into):
    """Google saves an export to Drive, if asked to, in a folder called Takeout: right inside the one that's picked here."""
    st = _run(imp, [_unpack(folder, {"Takeout/Keep/note.txt": "n", "Taxes/2023.txt": "t"})])
    assert st["state"] == "done" and not st["errors"], st
    got = _tree("Photos", "Imports")
    assert got == [f"{into}/Takeout/Keep/note.txt", f"{into}/Taxes/2023.txt"], f"they went to {got}"


def test_a_folder_of_ones_own_with_an_old_takeout_deep_inside_isnt_googles_either(imp):
    """It was copied to "Imports/Google Backups", all of it. It's a folder like any other: what's in it is on the NAS."""
    c = imp
    _unpack("Backups", {"2019/Takeout/Keep/note.txt": "n", "letters/a.txt": "a"})
    _read()
    st = _run(c, ["Y2/Backups"])
    assert st["state"] == "done" and _tree("Photos", "Imports") == [], (st, _tree("Photos", "Imports"))
    assert st["message"] == "Imported 0 files; 2 were already on the NAS (2 of them only in the folder you picked: keep that)"


# ---------------------------------------------------------------- pictures in somebody's iCloud Drive
def test_a_picture_in_icloud_drive_stays_as_it_was_organized(imp):
    """They were taken out of their folders and put into Photos/Imported/iCloud by year and month, like the photos of
    iCloud Photos: a scanned receipt apart from the papers it lay with, and two of one name from two folders side
    by side, as "receipt.jpg" and "receipt (2).jpg"."""
    c, part = imp, "iCloud Photos Part 1 of 1"
    files = {"iCloud Drive/House/Boiler/receipt.jpg": _jpeg(), "iCloud Drive/House/Boiler/manual.txt": "m", "iCloud Drive/House/Roof/receipt.jpg": _jpeg((1, 2, 3)),
             "iCloud Drive/House/Roof/clip.mov": b"a video", "iCloud Drive/Scans/IMG_7.JPG": _jpeg((4, 5, 6)),     # called like a photo in Apple's list
             "Photos/IMG_7.JPG": _jpeg((7, 8, 9)), "Photos/IMG_7.MOV": b"its clip",
             "Photos/Photo Details.csv": 'imgName,originalCreationDate\nIMG_7.JPG,"Saturday March 2,2024 9:15 AM GMT"\n'}
    st = _run(c, [_pack(f"{part}.zip", {f"{part}/{k}": v for k, v in files.items()})])
    assert st["state"] == "done" and not st["errors"], st
    got = _tree("Photos", "Imports")
    assert got == ["Imports/iCloud Drive/House/Boiler/manual.txt", "Imports/iCloud Drive/House/Boiler/receipt.jpg", "Imports/iCloud Drive/House/Roof/clip.mov",
                   "Imports/iCloud Drive/House/Roof/receipt.jpg", "Imports/iCloud Drive/Scans/IMG_7.JPG", "Imports/iCloud/Photos/Photo Details.csv",
                   "Photos/Imported/iCloud/2024/03/IMG_7.JPG", "Photos/Imported/iCloud/2024/03/IMG_7.MOV"], f"they went to {got}"      # iCloud Photos' own still go by date
    # Apple's list is of the photos: the picture in Drive isn't given the date of the photo it's called like
    assert st["dated"] == 2 and abs(os.path.getmtime(os.path.join(NAS, "Imports/iCloud Drive/Scans/IMG_7.JPG")) - time.time()) < 3600, st
    # the same from the folder itself, as a computer that keeps up with iCloud has it
    shutil.rmtree(os.path.join(NAS, "Imports"))
    st = _run(c, [_unpack("iCloud Drive", {"House/Boiler/receipt.jpg": _jpeg(), "House/Roof/receipt.jpg": _jpeg((1, 2, 3))})])
    assert st["state"] == "done" and _tree("Imports") == ["Imports/iCloud Drive/House/Boiler/receipt.jpg", "Imports/iCloud Drive/House/Roof/receipt.jpg"], (st, _tree("Imports"))


def test_googles_drive_keeps_its_pictures_in_place_as_before(imp):
    st = _run(imp, [_pack("takeout-20261201T000000Z-001.zip", {"Takeout/Drive/House/Boiler/receipt.jpg": _jpeg()})])
    assert st["state"] == "done" and _tree("Photos", "Imports") == ["Imports/Google Drive/House/Boiler/receipt.jpg"], st


# ---------------------------------------------------------------- Google Photos in another language
@pytest.mark.parametrize("folder, album", [("Google Foto", "Foto da 2019"), ("Zdjęcia Google", "Zdjęcia z 2019"), ("Google Kuvat", "Kuvat vuodelta 2019"),
                                           ("Google Nuotraukos", "Nuotraukos iš 2019")])
def test_google_photos_under_its_name_in_another_language(imp, folder, album):
    """Google names the folder of Google Photos in the account's language, and OneNAS knew it as Google Photos and
    Google Fotos. From an export in any other the photos went to "Imports/Google Foto" as files, not to
    Photos/Imported by year and month."""
    c, year = imp, f"Takeout/{folder}/{album}"
    files = {f"{year}/IMG_1.jpg": _jpeg(), f"{year}/IMG_1.jpg.supplemental-metadata.json": _record(), f"{year}/metadati.json": "{}",
             f"Takeout/{folder}/shared_album_comments.json": "[]", "Takeout/Keep/sketch.png": _jpeg((4, 5, 6)),
             # Drive's stay as they were organized: also an album of an old export that somebody keeps there, records and all
             "Takeout/Drive/Trip/IMG_3.jpg": _jpeg((1, 2, 3)), "Takeout/Drive/Trip/IMG_3.jpg.json": _record()}
    st = _run(c, [_pack("takeout-20261201T000000Z-001.zip", files)])
    assert st["state"] == "done" and not st["errors"], st
    # and the records in that folder are Google's own, the albums' too: also by a name that OneNAS doesn't know
    got = _tree("Photos", "Imports")
    assert got == ["Imports/Google Drive/Trip/IMG_3.jpg", "Imports/Google Drive/Trip/IMG_3.jpg.json", "Imports/Google Keep/sketch.png",
                   "Photos/Imported/Google/2019/07/IMG_1.jpg"], f"{folder}: they went to {got}"
    assert st["message"] == ("Imported 4 files; 0 were already on the NAS; 3 of Google's own records "
                             "(of the photos, the albums and the export) were left out")


def test_a_part_with_no_records_in_it_knows_that_folder_by_the_other_parts(imp):
    c, year, now = imp, "Takeout/Google Kuvat/Kuvat vuodelta 2019", f"Photos/Imported/Google/{datetime.now():%Y/%m}"
    parts = [_pack("takeout-20261201T000000Z-001.zip", {f"{year}/IMG_1.jpg": _jpeg(), f"{year}/IMG_1.jpg.supplemental-metadata.json": _record(),
                                                        f"{year}/IMG_2.jpg.supplemental-metadata.json": _record()}),
             _pack("takeout-20261201T000000Z-002.zip", {f"{year}/IMG_2.jpg": _jpeg((1, 2, 3)), f"{year}/IMG_8.jpg": _jpeg((7, 7, 7)), f"{year}/metatiedot.json": "{}"})]
    st = _run(c, parts)
    assert st["state"] == "done" and not st["errors"], st
    assert _tree("Photos", "Imports") == sorted(["Photos/Imported/Google/2019/07/IMG_1.jpg", "Photos/Imported/Google/2019/07/IMG_2.jpg", f"{now}/IMG_8.jpg"]), _tree("Photos", "Imports")
    # in a language whose name for it OneNAS knows, also when there's no record at all; and when that folder is picked by itself
    st = _run(c, [_pack("takeout-20261202T000000Z-001.zip", {"Takeout/Google Foto/Foto da 2019/IMG_9.jpg": _jpeg((9, 9, 9))}),
                  _unpack("Takeout/Google Снимки", {"2019/IMG_10.jpg": _jpeg((10, 10, 10)), "2019/метаданни.json": "{}"})])
    assert (st["state"], st["imported"], st["errors"]) == ("done", 2, []) and _tree("Imports") == [], (st, _tree("Imports"))
    assert {f"{now}/IMG_9.jpg", f"{now}/IMG_10.jpg"} < set(_tree("Photos")), _tree("Photos")


@pytest.mark.parametrize("photos", ["Google Фото", "Google Kuvat"])
def test_drive_under_another_name_isnt_taken_for_google_photos(imp, photos):
    """Drive has another name in some languages too. With one album of an old export kept in it, records and all, it was
    taken for the folder of Google Photos: every picture in it was sorted by date, and every .json left out as Google's
    own. Who deleted the export after that had lost those."""
    files = {f"Takeout/{photos}/2019/IMG_1.jpg": _jpeg(), f"Takeout/{photos}/2019/IMG_1.jpg.supplemental-metadata.json": _record(),
             "Takeout/Диск/Отпуск/IMG_3.jpg": _jpeg((1, 2, 3)), "Takeout/Диск/Отпуск/IMG_3.jpg.json": _record(),
             "Takeout/Диск/Проекты/config.json": "{}", "Takeout/Диск/Документы/scan.jpg": _jpeg((4, 5, 6)), "Takeout/Диск/notes.json": "[]"}
    for parts in ([_pack("takeout-20261201T000000Z-001.zip", files)],
                  [_pack(f"takeout-20261202T000000Z-00{n}.zip", dict(list(files.items())[n::2])) for n in range(2)]):       # and in two parts
        st = _run(imp, parts)
        assert st["state"] == "done" and not st["errors"], st
        got = _tree("Photos", "Imports")
        assert got == ["Imports/Google Диск/notes.json", "Imports/Google Диск/Документы/scan.jpg", "Imports/Google Диск/Отпуск/IMG_3.jpg",
                       "Imports/Google Диск/Отпуск/IMG_3.jpg.json", "Imports/Google Диск/Проекты/config.json", "Photos/Imported/Google/2019/07/IMG_1.jpg"], f"they went to {got}"
        assert "; 1 of Google's own records" in st["message"], st             # the one in Google Photos: that in Drive is theirs
        shutil.rmtree(os.path.join(NAS, "Photos"))
        shutil.rmtree(os.path.join(NAS, "Imports"))


# ---------------------------------------------------------------- what a Mac leaves beside each file on a share
def test_a_macs_dot_underscore_files_stay_out(imp):
    """A Mac writes "._name" beside every file it touches on a share. Scans leave those out. An import of an unpacked
    export brought them along: copied into Photos/Imported and Imports, where nobody sees them, and counted as imported."""
    year, mac = "Google Photos/Photos from 2019", b"\x00\x05\x16\x07\x00\x02\x00\x00Mac OS X        "
    files = {f"{year}/IMG_1.jpg": _jpeg(), f"{year}/IMG_1.jpg.supplemental-metadata.json": _record(), "Drive/a.txt": "a",
             "Drive/vault/.obsidian/app.json": "{}"}                   # somebody's own hidden folder still comes along
    src = _unpack("Takeout", {**files, **{f"{os.path.dirname(k)}/._{os.path.basename(k)}": mac + k.encode() for k in files}, "._Drive": mac})
    st = _run(imp, [src])
    assert st["state"] == "done" and not st["errors"], st
    got = _tree("Photos", "Imports")
    assert (st["imported"], st["total"]) == (3, 3) and got == ["Imports/Google Drive/a.txt", "Imports/Google Drive/vault/.obsidian/app.json",
                                                             "Photos/Imported/Google/2019/07/IMG_1.jpg"], f"{st['imported']} imported: {got}"
    # nor are they counted with Google's own records
    assert st["message"] == "Imported 3 files; 0 were already on the NAS; 1 of Google's own records (of the photos, the albums and the export) were left out"


# ---------------------------------------------------------------- what an import that was cut off left behind
def test_the_unfinished_file_of_an_import_that_was_cut_off_is_cleared_away(imp):
    """An import unpacks each file under the name .onenas-import in the folder it's bound for. When the power went in
    the middle that one stayed: scans leave the name out, so it was on no list, and only an import that happened to
    unpack into the very same folder took it away."""
    left = [_put("Photos/Imported/Google/2018/03/.onenas-import", b"half a video " * 1000),       # the power went in March 2018's folder
            _put("Photos/Imported/iCloud/.onenas-import", b"a photo with no date yet"), _put("Imports/Google Drive/Taxes/.onenas-import", b"half a scan")]
    # never anything of another name, nor one of that name anywhere else
    kept = [_put("Imports/Google Drive/Taxes/.onenas-import.txt", "mine"), _put("Imports/Google Drive/Taxes/.onenas-imports", "mine"),
            _put("Imports/Google Drive/.onenas-import/notes.txt", "a folder of that name"), _put("Imports/Google Drive/Taxes/2023.txt", "t"),
            _put("Y2/Backup/.onenas-import", "not in a folder that an import fills"), _put("Photos/2018/.onenas-import", "nor is this")]
    st = _run(imp, [_pack("takeout-20261201T000000Z-001.zip", {f"{YEAR}/IMG_1.jpg": _jpeg(), f"{YEAR}/IMG_1.jpg.supplemental-metadata.json": _record()})])
    assert st["state"] == "done" and st["imported"] == 1, st
    _read()
    still = [os.path.relpath(p, NAS) for p in left if os.path.lexists(p)]
    assert not still, f"still there after the next import and a scan, and on no list: {still}"
    assert all(os.path.isfile(p) for p in kept), [os.path.relpath(p, NAS) for p in kept if not os.path.isfile(p)]
    assert _tree("Photos/Imported") == ["Photos/Imported/Google/2019/07/IMG_1.jpg"]


# ---------------------------------------------------------------- a link to a folder in an unpacked export
def test_a_link_to_a_folder_in_an_unpacked_export_is_told(imp):
    """A link to a folder isn't followed: it can lead out of the export, or round in a circle. But nothing said so, and
    who deleted the export afterwards took what's in that folder to be on the NAS with the rest."""
    src = _unpack("Takeout", {"Drive/a.txt": "a", "Drive/sub/c.txt": "c", "Keep/.cache/x.txt": "x"})
    _put("Y2/elsewhere/b.txt", "b")
    os.symlink(os.path.join(NAS, "Y2/elsewhere"), os.path.join(NAS, "Y2/Takeout/Drive/more"))
    os.symlink("..", os.path.join(NAS, "Y2/Takeout/Drive/sub/round"))                 # round in a circle
    os.symlink(os.path.join(NAS, "Y2/elsewhere"), os.path.join(NAS, "Y2/Takeout/Keep/.cache/more"))       # in a folder that's left out anyway
    st = _run(imp, [src])
    why = "it's a link to a folder, which an import doesn't follow: what's in that folder wasn't imported"
    assert st["state"] == "done" and sorted(st["errors"]) == [f"Takeout/Drive/more: {why}", f"Takeout/Drive/sub/round: {why}"], (st["message"], st["errors"])
    # still unfollowed, and the files are counted as they were
    assert _tree("Imports") == ["Imports/Google Drive/a.txt", "Imports/Google Drive/sub/c.txt"], _tree("Imports")
    assert (st["imported"], st["failed"], st["done"], st["total"]) == (2, 2, 4, 4), st
    assert st["message"] == "Imported 2 files; 0 were already on the NAS"


# ---------------------------------------------------------------- a photo whose record was in a part that couldn't be read
def _cut(rel):
    """Leaves half of an archive, as a download that broke off does. Gives back all of it, to make it whole again."""
    with open(os.path.join(NAS, rel), "rb") as f:
        whole = f.read()
    _put(rel, whole[:len(whole) // 2])
    return whole


def _date(rel):
    return os.path.getmtime(os.path.join(NAS, rel))


def test_a_photo_whose_record_was_in_a_part_that_couldnt_be_read_goes_to_its_month_when_that_part_is_imported(imp):
    """A photo that says nothing itself goes by Google's record of it, which can be in another part of the export. When
    that part couldn't be read (half downloaded, say), the photo went to the month of the download, with that date.
    Importing the part later, with the others, didn't put it right: the photo was "already on the NAS", and stayed."""
    c, g = imp, "Photos/Imported/Google"
    now, y2018, spring = f"{g}/{datetime.now():%Y/%m}", "Takeout/Google Photos/Photos from 2018", datetime(2018, 3, 5, 12)
    lately = datetime.now().replace(day=1, hour=12, minute=0, second=0, microsecond=0)          # IMG_6 was taken in the month of the download
    photos = {f"{YEAR}/IMG_{n}.jpg": _jpeg((n, n, n)) for n in range(1, 7)}
    photos[f"{y2018}/IMG_1.jpg"] = _jpeg((50, 60, 70))               # another photo of that name: it became "IMG_1 (2).jpg"
    when = lambda k: spring if k.startswith(y2018) else lately if k.endswith("IMG_6.jpg") else AT
    parts = [_pack("takeout-20261201T000000Z-001.zip", {**photos, "Takeout/Drive/Trip/IMG_9.jpg": _jpeg((9, 9, 9))}),
             _pack("takeout-20261201T000000Z-002.zip", {**{f"{k}.supplemental-metadata.json": _record(when(k)) for k in photos}, "Takeout/Drive/Trip/IMG_9.jpg.json": _record()})]
    whole = _cut(parts[1])
    st = _run(c, parts)
    assert st["state"] == "failed" and (st["imported"], st["dated"]) == (8, 0), st
    assert _tree("Photos") == sorted([f"{now}/IMG_1 (2).jpg", *(f"{now}/IMG_{n}.jpg" for n in range(1, 7))]), _tree("Photos")
    _read()
    # meanwhile somebody has given one another name, moved one out of the import's folders and given one another date
    os.rename(os.path.join(NAS, f"{now}/IMG_2.jpg"), os.path.join(NAS, f"{now}/beach.jpg"))
    os.makedirs(os.path.join(NAS, "Photos/2026"))
    os.rename(os.path.join(NAS, f"{now}/IMG_3.jpg"), os.path.join(NAS, "Photos/2026/IMG_3.jpg"))
    os.utime(os.path.join(NAS, f"{now}/IMG_4.jpg"), (datetime(2020, 1, 1, 12).timestamp(),) * 2)
    _read()
    before = {p: _date(p) for p in (f"{now}/beach.jpg", "Photos/2026/IMG_3.jpg", f"{now}/IMG_4.jpg", "Imports/Google Drive/Trip/IMG_9.jpg")}

    _put(parts[1], whole)                    # downloaded again, and imported with the others, as the page ticks them
    st = _run(c, parts)
    assert st["state"] == "done" and not st["errors"], st
    got = _tree("Photos")
    assert got == sorted([f"{g}/2018/03/IMG_1.jpg", f"{g}/2019/07/IMG_1.jpg", f"{g}/2019/07/IMG_5.jpg", f"{now}/IMG_6.jpg",
                          f"{now}/beach.jpg", "Photos/2026/IMG_3.jpg", f"{now}/IMG_4.jpg"]), f"{st['message']}: {got}"
    assert [_date(f"{g}/2018/03/IMG_1.jpg"), _date(f"{g}/2019/07/IMG_1.jpg"), _date(f"{g}/2019/07/IMG_5.jpg")] == [spring.timestamp(), AT.timestamp(), AT.timestamp()]
    assert _date(f"{now}/IMG_6.jpg") == lately.timestamp()                 # in its month already: only its date was wrong
    # the ones that somebody has touched since are as they were, and so is the picture in Drive, which the record of its name is not for
    assert {p: _date(p) for p in before} == before
    assert (st["imported"], st["duplicates"], st["dated"]) == (1, 8, 4), st          # the .json in Drive is somebody's own, and new
    assert st["message"] == ("Imported 1 files; 8 were already on the NAS; 3 photos that were here without the date they were taken got it and went to that month's "
                             "folder (History shows each move); 7 of Google's own records (of the photos, the albums and the export) were left out")
    assert "Photos/Imported" in st["folders"]
    # the list knows where they are, and History shows the moves, as one that can be undone
    from onenas import db
    with db.connect() as conn:
        listed = sorted(r["path"] for r in conn.execute("SELECT path FROM items WHERE path ~ '^Photos/Imported/Google/201'"))
    assert listed == [f"{g}/2018/03/IMG_1.jpg", f"{g}/2019/07/IMG_1.jpg", f"{g}/2019/07/IMG_5.jpg"]
    moves = c.get("/api/moves").json()
    assert sorted((m["from_path"], m["to_path"]) for m in moves) == sorted([(f"{now}/IMG_1 (2).jpg", f"{g}/2018/03/IMG_1.jpg"), (f"{now}/IMG_1.jpg", f"{g}/2019/07/IMG_1.jpg"),
                                                                            (f"{now}/IMG_5.jpg", f"{g}/2019/07/IMG_5.jpg")])
    batch = {m["batch"] for m in moves}
    assert len(batch) == 1 and all(m["item_id"] for m in moves) and str(min(batch)).startswith("import-"), moves
    _read()
    # undone in History, they stay where somebody wants them: the next import doesn't move them again
    r = c.post(f"/api/moves/batch/{min(batch)}/undo")
    assert r.status_code == 200 and r.json() == {"done": 3, "skipped": []}, r.text
    back = sorted([f"{now}/IMG_1 (2).jpg", f"{now}/IMG_1.jpg", f"{now}/IMG_5.jpg", f"{now}/IMG_6.jpg", f"{now}/beach.jpg", "Photos/2026/IMG_3.jpg", f"{now}/IMG_4.jpg"])
    assert _tree("Photos") == back
    st = _run(c, parts)
    assert (st["state"], st["imported"], st["dated"]) == ("done", 0, 0) and "History" not in st["message"] and _tree("Photos") == back, (st, _tree("Photos"))


def test_a_photo_that_goes_by_the_list_in_another_part_of_icloud_photos_is_put_right_too(imp):
    c, i, part = imp, "Photos/Imported/iCloud", "iCloud Photos Part {} of 2"
    parts = [_pack(f"{part.format(1)}.zip", {f"{part.format(1)}/Photos/IMG_0005.PNG": _jpeg((5, 5, 5))}),
             _pack(f"{part.format(2)}.zip", {f"{part.format(2)}/Photos/Photo Details.csv": 'imgName,originalCreationDate\nIMG_0005.PNG,"Thursday July 4,2019 12:00 PM GMT"\n'})]
    whole = _cut(parts[1])
    st = _run(c, parts)
    assert st["state"] == "failed" and _tree("Photos") == [f"{i}/{datetime.now():%Y/%m}/IMG_0005.PNG"], (st, _tree("Photos"))
    _read()
    _put(parts[1], whole)
    st = _run(c, parts)
    assert st["state"] == "done" and st["dated"] == 1 and _tree("Photos") == [f"{i}/2019/07/IMG_0005.PNG"], (st["message"], _tree("Photos"))
    assert datetime.fromtimestamp(_date(f"{i}/2019/07/IMG_0005.PNG"), timezone.utc) == datetime(2019, 7, 4, 12, tzinfo=timezone.utc)


LIST = "imgName,originalCreationDate\n"                 # Apple's: the photos' names and dates, and nothing about which photo of that name


def test_a_photo_that_says_itself_when_it_was_taken_isnt_moved_by_the_list_in_another_part_of_icloud(imp):
    """An iPhone's names come round again. The list in the other part was of another IMG_0005, and moved this one, which had
    gone by its own date, to that one's month when the export was imported a second time."""
    c, part, there = imp, "iCloud Photos Part {} of 2", ["Photos/Imported/iCloud/2019/07/IMG_0005.JPG"]
    parts = [_pack(f"{part.format(1)}.zip", {f"{part.format(1)}/Photos/IMG_0005.JPG": _jpeg(taken=AT)}, AT),
             _pack(f"{part.format(2)}.zip", {f"{part.format(2)}/Photos/Photo Details.csv": LIST + 'IMG_0005.JPG,"Tuesday March 2,2021 9:15 AM GMT"\n'})]
    for _ in range(2):
        st = _run(c, parts)
        assert st["state"] == "done" and _tree("Photos") == there and _date(there[0]) == AT.timestamp(), (st["message"], _tree("Photos"))
        _read()
    assert (st["imported"], st["dated"]) == (0, 0) and c.get("/api/moves").json() == [], st


def test_both_halves_of_a_live_photo_go_to_the_month_that_another_part_of_icloud_says(imp):
    """The list has the photo's name only. The photo went to its month, and its clip stayed behind in the month of the
    download: OneNAS plays the two together when they're in one folder."""
    c, i, part = imp, "Photos/Imported/iCloud", "iCloud Photos Part {} of 2"
    parts = [_pack(f"{part.format(1)}.zip", {f"{part.format(1)}/Photos/IMG_0007.MOV": b"its clip", f"{part.format(1)}/Photos/IMG_0007.JPG": _jpeg()}),
             _pack(f"{part.format(2)}.zip", {f"{part.format(2)}/Photos/Photo Details.csv": LIST + 'IMG_0007.JPG,"Thursday July 4,2019 12:00 PM GMT"\n'})]
    whole, now = _cut(parts[1]), f"{i}/{datetime.now():%Y/%m}"
    assert _run(c, parts)["state"] == "failed" and _tree("Photos") == [f"{now}/IMG_0007.JPG", f"{now}/IMG_0007.MOV"], _tree("Photos")
    _read()
    _put(parts[1], whole)
    st = _run(c, parts)
    assert st["state"] == "done" and _tree("Photos") == [f"{i}/2019/07/IMG_0007.JPG", f"{i}/2019/07/IMG_0007.MOV"], (st["message"], _tree("Photos"))
    assert st["dated"] == 2 and _date(f"{i}/2019/07/IMG_0007.JPG") == _date(f"{i}/2019/07/IMG_0007.MOV"), st


def test_the_part_can_be_got_again_and_imported_before_the_worker_has_read_the_photos(imp):
    """After a big import that takes it hours. Until then the photos were imported a second time, into their own months, and
    the ones in the month of the download stayed there."""
    from onenas import db, scanner
    c, g = imp, "Photos/Imported/Google"
    now, album = f"{g}/{datetime.now():%Y/%m}", "Takeout/Google Photos/Trip"
    parts = [_pack("takeout-20261201T000000Z-001.zip", {f"{YEAR}/IMG_1.jpg": _jpeg(), f"{album}/IMG_1.jpg": _jpeg((1, 2, 3)), f"{album}/IMG_2.jpg": _jpeg((4, 5, 6))}),
             _pack("takeout-20261201T000000Z-002.zip", {f"{YEAR}/IMG_1.jpg.json": _record(), f"{album}/IMG_1.jpg.json": _record(datetime(2018, 3, 5, 12))})]
    whole = _cut(parts[1])
    assert _run(c, parts)["state"] == "failed" and _tree("Photos") == [f"{now}/IMG_1 (2).jpg", f"{now}/IMG_1.jpg", f"{now}/IMG_2.jpg"], _tree("Photos")
    with db.connect() as conn:
        scanner.scan(conn)                          # on the list, and not read yet
        assert [r["hash"] for r in conn.execute("SELECT hash FROM items WHERE path ~ '^Photos/'")] == [None] * 3
    _put(parts[1], whole)
    st = _run(c, parts)
    want = [f"{g}/2018/03/IMG_1.jpg", f"{g}/2019/07/IMG_1.jpg", f"{now}/IMG_2.jpg"]
    assert st["state"] == "done" and _tree("Photos") == want, (st["message"], _tree("Photos"))
    assert (st["imported"], st["duplicates"], st["dated"]) == (0, 3, 2), st
    with db.connect() as conn:
        assert sorted(r["path"] for r in conn.execute("SELECT path FROM items WHERE path ~ '^Photos/'")) == want


def test_the_part_that_couldnt_be_read_brings_their_dates_to_the_photos_of_the_others(imp):
    """"Get it again, and import that one" was all that was said. By itself it put nothing right: the photos are in the others."""
    photos = {f"{YEAR}/IMG_{n}.jpg": _jpeg((n, n, n)) for n in range(1, 4)}
    parts = [_pack("takeout-20261201T000000Z-001.zip", {**photos, f"{YEAR}/IMG_1.jpg.json": _record()}),
             _pack("takeout-20261201T000000Z-002.zip", {f"{k}.json": _record() for k in photos}),
             _pack("takeout-20261220T000000Z-001.zip", {"Takeout/Google Photos/Trip/IMG_9.jpg": _jpeg((9, 9, 9))})]       # another export: it's not in there
    whole = _cut(parts[1])
    st = _run(imp, parts)
    assert st["state"] == "failed" and st["message"].endswith(
        "Get it again, and import that one. 2 photos went to the month of the export, since nothing says when they were taken: that can be in what couldn't "
        "be read. Once you have it again, import it, and they go to their own month. 1 photos went to the month of the export, since nothing says when they "
        "were taken. If that's in another part of it, they go to their own month once you've imported that too"), st["message"]
    _put(parts[1], whole)
    st = _run(imp, [parts[1]])
    assert st["state"] == "done" and st["dated"] == 2 and "couldn't be read" not in st["message"], st
    g = "Photos/Imported/Google"
    assert _tree("Photos") == [*(f"{g}/2019/07/IMG_{n}.jpg" for n in (1, 2, 3)), f"{g}/{datetime.now():%Y/%m}/IMG_9.jpg"]


def test_a_photo_that_was_damaged_since_is_left_where_it_is_and_the_good_one_imported(imp):
    c, g = imp, "Photos/Imported/Google"
    now, good = f"{g}/{datetime.now():%Y/%m}", _jpeg() + b"the rest of a holiday picture " * 2000
    parts = [_pack("takeout-20261201T000000Z-001.zip", {f"{YEAR}/IMG_1.jpg": good}), _pack("takeout-20261201T000000Z-002.zip", {f"{YEAR}/IMG_1.jpg.json": _record()})]
    whole = _cut(parts[1])
    _run(c, parts)
    _read()
    bad = _damage(f"{now}/IMG_1.jpg")
    _put(parts[1], whole)
    st = _run(c, parts)
    assert (st["state"], st["imported"], st["duplicates"]) == ("done", 1, 0) and _tree("Photos") == [f"{g}/2019/07/IMG_1.jpg", f"{now}/IMG_1.jpg"], (st, _tree("Photos"))
    with open(os.path.join(NAS, f"{g}/2019/07/IMG_1.jpg"), "rb") as new, open(os.path.join(NAS, f"{now}/IMG_1.jpg"), "rb") as was:
        assert (new.read(), was.read()) == (good, bad)


def test_a_photo_that_went_to_its_month_isnt_read_all_over_again(imp):
    """The list kept the date it had in the month of the download. So the next scan took it for a file that had changed, and
    the worker had all of them to read, and the AI to describe, a second time."""
    from onenas import db, scanner
    c, g, lately = imp, "Photos/Imported/Google", datetime.now().replace(day=1, hour=12, minute=0, second=0, microsecond=0)
    parts = [_pack("takeout-20261201T000000Z-001.zip", {f"{YEAR}/IMG_1.jpg": _jpeg(), f"{YEAR}/IMG_2.jpg": _jpeg((1, 2, 3))}),
             _pack("takeout-20261201T000000Z-002.zip", {f"{YEAR}/IMG_1.jpg.json": _record(), f"{YEAR}/IMG_2.jpg.json": _record(lately)})]      # and one of this month
    whole = _cut(parts[1])
    _run(c, parts)
    _read()
    _put(parts[1], whole)
    st = _run(c, parts)
    where = [f"{g}/2019/07/IMG_1.jpg", f"{g}/{lately:%Y/%m}/IMG_2.jpg"]
    assert st["state"] == "done" and st["dated"] == 2 and _tree("Photos") == where, (st, _tree("Photos"))
    with db.connect() as conn:
        scanner.scan(conn)
        rows = conn.execute("SELECT path, mtime, status, hash FROM items WHERE path ~ '^Photos/' ORDER BY path").fetchall()
    assert [(r["path"], r["mtime"].timestamp(), r["status"], bool(r["hash"])) for r in rows] == [(where[0], AT.timestamp(), "done", True), (where[1], lately.timestamp(), "done", True)]


def test_a_photo_that_cant_be_put_in_its_month_stays_as_it_was_and_goes_there_next_time(imp, monkeypatch):
    from onenas import organize
    c, g, real = imp, "Photos/Imported/Google", organize._transfer
    now = f"{g}/{datetime.now():%Y/%m}"
    parts = [_pack("takeout-20261201T000000Z-001.zip", {f"{YEAR}/IMG_1.jpg": _jpeg()}), _pack("takeout-20261201T000000Z-002.zip", {f"{YEAR}/IMG_1.jpg.json": _record()})]
    whole = _cut(parts[1])
    _run(c, parts)
    _read()
    _put(parts[1], whole)
    before = _date(f"{now}/IMG_1.jpg")

    def full(*_):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(organize, "_transfer", full)
    st = _run(c, parts)
    assert (st["state"], st["dated"], st["errors"]) == ("done", 0, []) and _tree("Photos") == [f"{now}/IMG_1.jpg"] and _date(f"{now}/IMG_1.jpg") == before, st
    monkeypatch.setattr(organize, "_transfer", real)
    st = _run(c, parts)
    assert st["dated"] == 1 and _tree("Photos") == [f"{g}/2019/07/IMG_1.jpg"], (st, _tree("Photos"))


def test_a_file_that_has_gone_since_the_last_scan_is_imported_again(imp):
    """Who took away what an import had brought, to start over, was told that it was all "already on the NAS": the list was as
    old as the last scan. And the page says to delete the exports then."""
    import shutil
    c, drive, only = imp, "Imports/Google Drive", "the only one " * 1000
    src = _pack("takeout-20261201T000000Z-001.zip", {f"{YEAR}/IMG_1.jpg": _jpeg(), f"{YEAR}/IMG_1.jpg.json": _record(), "Takeout/Google Photos/Trip/IMG_1.jpg": _jpeg(),
                                                     "Takeout/Drive/gone.txt": only, "Takeout/Drive/changed.txt": "as it was in 2019", "Takeout/Drive/saved.txt": "s"}, AT)
    there = [f"{drive}/changed.txt", f"{drive}/gone.txt", f"{drive}/saved.txt", "Photos/Imported/Google/2019/07/IMG_1.jpg"]
    _run(c, [src])
    _put("Papers/copy.txt", only)
    _read()
    _damage("Papers/copy.txt")              # so that one is no copy to count on
    assert _tree("Imports", "Photos") == there, _tree("Imports", "Photos")
    shutil.rmtree(os.path.join(NAS, "Photos/Imported"))
    os.unlink(os.path.join(NAS, f"{drive}/gone.txt"))
    _put(f"{drive}/changed.txt", "as it is today ..")                       # just as long, and another date
    os.utime(os.path.join(NAS, f"{drive}/saved.txt"))                        # and one with only another date is still the same file
    st = _run(c, [src])
    assert st["state"] == "done" and _tree("Imports", "Photos") == sorted([*there, f"{drive}/changed (2).txt"]), (st["message"], _tree("Imports", "Photos"))
    assert (st["imported"], st["duplicates"]) == (3, 2) and _date(there[3]) == AT.timestamp(), st      # the album's copy of the photo is here by then
    for name, text in {"gone": only, "changed": "as it is today ..", "changed (2)": "as it was in 2019"}.items():
        with open(os.path.join(NAS, f"{drive}/{name}.txt")) as f:
            assert f.read() == text, name
    st = _run(c, [src])                     # and nothing twice
    assert (st["imported"], st["duplicates"]) == (0, 5), st
