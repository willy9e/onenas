"""Faults noted in passing by the ones who fixed the others: in importing a Google or Apple export (importer.py) and
in asking for a drive's self-test (health.py, health.sh). Each test failed before its fix."""
import json
import os
import shutil
import signal
import subprocess
import threading
import time
import zipfile
from datetime import datetime, timedelta, timezone

import pytest

from conftest import client, reset_db
from test_drive_details import drives  # noqa: F401  (a fixture: a NAS with two drives, and the folder health.sh and OneNAS share)

NAS = "/tmp/nas2"


# ---------------------------------------------------------------- import
@pytest.fixture()
def imp():
    reset_db()
    for n in os.listdir(NAS) if os.path.isdir(NAS) else []:
        if n.startswith(("X13", "Photos", "Imports")):
            shutil.rmtree(os.path.join(NAS, n), ignore_errors=True)
    os.makedirs(os.path.join(NAS, "X13"), exist_ok=True)
    return client(addons=())


def _offered(c):
    """What Import offers of this file's own folder: other test files leave exports of theirs in the data folder."""
    return [x for x in c.get("/api/import").json()["candidates"] if x["path"].startswith("X13/")]


def _run(c, paths):
    r = c.post("/api/import", json={"paths": paths})
    assert r.status_code == 200, r.text
    for _ in range(300):
        st = c.get("/api/import").json()["status"]
        if st and st["state"] != "running":
            return st
        time.sleep(0.1)
    raise AssertionError("import didn't finish")


def _tree(*top):
    return sorted(os.path.relpath(os.path.join(dp, n), NAS) for t in top for dp, _, names in os.walk(os.path.join(NAS, t)) for n in names)


def _bytes(body):
    return body.encode() if isinstance(body, str) else body


def _pack(name, files):
    """An export as it comes: an archive in X13/."""
    with zipfile.ZipFile(os.path.join(NAS, "X13", name), "w") as zf:
        for path, body in files.items():
            zf.writestr(path, body)
    return f"X13/{name}"


def _unpack(folder, files):
    """The same, unpacked into a folder in X13/."""
    for path, body in files.items():
        full = os.path.join(NAS, "X13", folder, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as f:
            f.write(_bytes(body))
    return f"X13/{folder}"


def _jpeg(color=(200, 10, 10), **save):
    from io import BytesIO
    from PIL import Image
    b = BytesIO()
    Image.new("RGB", (8, 8), color).save(b, "JPEG", **save)
    return b.getvalue()


def _record(at):
    return json.dumps({"photoTakenTime": {"timestamp": str(int(at.timestamp()))}})


YEAR = "Takeout/Google Photos/Photos from 2019"


def test_only_the_exports_own_records_are_left_out(imp):
    """Every .json was left out, wherever it was, and nothing said so: also somebody's own in Drive, and what
    Google gives in no other form (chats, tasks, places). Who deleted the export after that had lost them."""
    own = {f"{YEAR}/IMG_0001.PNG.supplemental-metadata.json": _record(datetime(2019, 7, 4, 12)), f"{YEAR}/metadata.json": "{}", f"{YEAR}/metadata(1).json": "{ }",
           "Takeout/Google Photos/print-subscriptions.json": "[]", "Takeout/Google Photos/Drive/shared_album_comments.json": "[ ]",      # an album called Drive
           "Takeout/Google Photos/user-generated-memory-titles.json": "[  ]", "Takeout/archive_browser.html": "<html>"}
    theirs = {"Takeout/Drive/app/settings.json": '{"a": 1}', "Takeout/Drive/metadata.json": '{"b": 2}', "Takeout/Drive/archive_browser.html": "<p>",
              "Takeout/Drive/Google Photos/IMG_1.jpg.json": '{"c": 3}',                    # a folder of theirs, that's called so
              "Takeout/Drive/old/Takeout/Google Photos/x.json": '{"d": 4}',
              "Takeout/Tasks/Tasks.json": '{"e": 5}', "Takeout/Google Chat/Groups/DM 1/messages.json": '{"f": 6}'}
    brought = sorted(["Photos/Imported/Google/2019/07/IMG_0001.PNG", "Imports/Google Drive/app/settings.json", "Imports/Google Drive/metadata.json",
                      "Imports/Google Drive/archive_browser.html", "Imports/Google Drive/Google Photos/IMG_1.jpg.json",
                      "Imports/Google Drive/old/Takeout/Google Photos/x.json", "Imports/Google Tasks/Tasks.json", "Imports/Google Chat/Groups/DM 1/messages.json"])
    export = {f"{YEAR}/IMG_0001.PNG": _jpeg(), **own, **theirs}
    st = _run(imp, [_pack("takeout-20261201T000000Z-001.zip", export)])
    assert st["state"] == "done" and not st["errors"], st
    assert _tree("Photos", "Imports") == brought
    # what is left out on purpose is said, with how many
    assert st["message"] == "Imported 8 files; 0 were already on the NAS; 7 of Google's own records (of the photos, the albums and the export) were left out"
    assert st["done"] == st["total"] == 8
    # the same export, unpacked: a computer's own litter isn't a file of anybody's, and is nothing to tell of
    shutil.rmtree(os.path.join(NAS, "Photos"))
    shutil.rmtree(os.path.join(NAS, "Imports"))
    st = _run(imp, [_unpack("", {**export, "Takeout/.DS_Store": "x", "Takeout/Drive/Thumbs.db": "y"}) + "Takeout"])
    assert st["state"] == "done" and _tree("Photos", "Imports") == brought, st
    assert "7 of Google's own records" in st["message"]


def test_a_json_of_somebodys_own_comes_along_from_icloud_too(imp):
    from onenas import importer
    c, part = imp, "iCloud Drive Part 1 of 1"
    st = _run(c, [_pack(f"{part}.zip", {f"{part}/iCloud Drive/Projects/config.json": "{}", f"{part}/Shared Albums/AlbumInfo.json": "[2]"}),
                  _unpack("My things", {"notes/metadata.json": "[3]"})])                   # and from a folder that's neither
    assert st["state"] == "done" and not st["errors"], st
    assert _tree("Photos", "Imports") == ["Imports/My things/notes/metadata.json", "Imports/iCloud Drive/Projects/config.json", "Imports/iCloud/Shared Albums/AlbumInfo.json"]
    assert st["message"] == "Imported 3 files; 0 were already on the NAS"
    # an old Takeout kept in there used to make the whole export count as Google's, and was somebody's own all the same
    assert importer.target(f"{part}/iCloud Drive/old/Takeout/Google Photos/y.json", "google", None)
    assert importer.target("Downloads/Takeout 2/Google Fotos/Fotos von 2019/metadata.json", "google", None) is None
    # Apple's list goes by the photos' names, and has nothing to do with a .json that's called after one
    assert not importer._own("IMG_1.HEIC.json", "icloud", {"IMG_1.HEIC": 1.0}) and importer._own("2019/IMG_1.jpg.json", "other", {"2019/IMG_1.jpg": 1.0})


def test_a_photos_record_is_left_out_in_any_language(imp):
    """Google calls the folder by the account's language ("Google Foto", "Zdjęcia Google"), and OneNAS knows it by two
    names. A photo's record is known by what it says, too: else each of them came along, one for every photo."""
    at = datetime(2019, 7, 4, 12)
    year, taken = "Takeout/Google Foto/Foto da 2019", _record(at)
    parts = [_pack("takeout-20261201T000000Z-001.zip", {
        f"{year}/IMG_1.jpg": _jpeg(), f"{year}/IMG_1.jpg.supplemental-metadata.json": taken, f"{year}/IMG_1.jpg.supplemental-metadata(1).json": taken,
        f"{year}/IMG_2.jpg.json": taken,                                                   # its photo is in the other part
        "Takeout/Drive/old/Foto/IMG_3.jpg.json": taken, "Takeout/Tasks/Tasks.json": "{}"}),      # somebody's own, and one that's no record
        _pack("takeout-20261201T000000Z-002.zip", {f"{year}/IMG_2.jpg": _jpeg((1, 2, 3)), f"{year}/IMG_1(1).jpg": _jpeg((4, 5, 6))})]
    st = _run(imp, parts)
    assert st["state"] == "done" and not st["errors"], st
    got = _tree("Photos", "Imports")
    assert [p for p in got if p.endswith(".json")] == ["Imports/Google Drive/old/Foto/IMG_3.jpg.json", "Imports/Google Tasks/Tasks.json"]
    assert "; 3 of Google's own records" in st["message"] and st["imported"] == st["total"] == 5
    assert {os.path.basename(p): os.path.getmtime(os.path.join(NAS, p)) for p in got if p.endswith(".jpg")} == \
        dict.fromkeys(("IMG_1.jpg", "IMG_1(1).jpg", "IMG_2.jpg"), at.timestamp())            # and what they say is used


def test_one_year_of_google_photos_can_be_picked_by_itself(imp):
    """Its path doesn't say it's Google's. The record of every photo came along to Imports as a file, and what it says wasn't used."""
    c, year = imp, "Google Photos/Photos from 2019"
    _unpack("Takeout", {f"{year}/IMG_1.jpg": _jpeg((20, 19, 7)), f"{year}/IMG_1.jpg.supplemental-metadata.json": _record(datetime(2019, 7, 4, 12)),
                        f"{year}/mine.json": '{"mine": 2019}'})
    for read in (False, True):                                     # also when the worker has read them: it's a part of an export
        if read:
            _read()
        st = _run(c, [f"X13/Takeout/{year}"])
        assert st["state"] == "done" and _tree("Photos", "Imports") == ["Imports/Photos from 2019/mine.json", "Photos/Imported/Import/2019/07/IMG_1.jpg"], st
        assert st["message"] == "Imported 2 files; 0 were already on the NAS; 1 of Google's own records (of the photos, the albums and the export) were left out"
        shutil.rmtree(os.path.join(NAS, "Photos"))
        shutil.rmtree(os.path.join(NAS, "Imports"))


def test_a_hidden_folder_in_somebodys_unpacked_drive_comes_along(imp):
    """In the archive it did (its .json files aside); of the same export unpacked it was left out without a word."""
    c = imp
    st = _run(c, [_unpack("Takeout", {"Drive/vault/note.md": "a", "Drive/vault/.obsidian/app.json": "{}", "Drive/vault/.obsidian/plugins/x/main.js": "b",
                                      "Drive/vault/@eaDir/note.md/thumb.jpg": "the NAS's own", ".Trash-1000/files/old.txt": "deleted"}),
                  _unpack("iCloud Drive", {".git/config": "c", "a.txt": "d"})])
    assert st["state"] == "done" and not st["errors"], st
    assert _tree("Photos", "Imports") == ["Imports/Google Drive/vault/.obsidian/app.json", "Imports/Google Drive/vault/.obsidian/plugins/x/main.js",
                                          "Imports/Google Drive/vault/note.md", "Imports/iCloud Drive/.git/config", "Imports/iCloud Drive/a.txt"]


def _read():
    """What the worker does in the hours after files arrive: found by a scan, and known by their contents."""
    from onenas import db, extract, scanner
    with db.connect() as conn:
        scanner.scan(conn)
        for r in conn.execute("SELECT id, path, size FROM items WHERE hash IS NULL").fetchall():
            conn.execute("UPDATE items SET hash = %s, status = 'done' WHERE id = %s", (extract.file_hash(os.path.join(NAS, r["path"]), r["size"]), r["id"]))


def test_an_unpacked_export_is_imported_also_when_its_been_read(imp):
    """It's on the page once a scan has found it. When its files had been read as well, each was "already on the
    NAS": in the export itself. Nothing was imported, and who then deleted the export, as the page says, had lost it."""
    c, want = imp, ["Imports/Google Drive/a.txt", "Imports/Google Drive/b.txt", "Photos/Imported/Google/2019/07/IMG_0001.PNG"]
    export = {"Drive/a.txt": "a", "Drive/b.txt": "b", "Google Photos/Photos from 2019/IMG_0001.PNG": _jpeg(),
              "Google Photos/Photos from 2019/IMG_0001.PNG.json": _record(datetime(2019, 7, 4, 12))}
    _unpack("Takeout", export)
    _read()
    offered = [x["path"] for x in _offered(c)]
    assert offered == ["X13/Takeout"]
    st = _run(c, offered)
    assert st["state"] == "done" and (st["imported"], st["duplicates"]) == (3, 0) and _tree("Photos", "Imports") == want, st
    # again, before and after what it brought has been read: nothing is there twice
    for _ in range(2):
        st = _run(c, offered)
        assert (st["imported"], st["duplicates"]) == (0, 3) and _tree("Photos", "Imports") == want, st
        _read()
    # a file that's somewhere else on the NAS too really is on the NAS already
    _unpack("Papers", {"b as well.txt": "b"})
    shutil.rmtree(os.path.join(NAS, "Imports"))
    _read()
    st = _run(c, offered)
    assert (st["imported"], st["duplicates"]) == (1, 2) and _tree("Imports") == ["Imports/Google Drive/a.txt"], st
    assert "1 were" not in st["message"] and "2 were already on the NAS;" in st["message"], st


def test_an_export_thats_in_the_folder_imports_is_imported_too(imp):
    """The page says that Google's things go to Imports, so somebody puts the export there, and unpacks it there. What's in
    that folder counted as imported: "0 imported, 2 already on the NAS", and they were nowhere but in the export."""
    c, put = imp, lambda folder, files: _unpack(f"../Imports/{folder}", files) and f"Imports/{folder}"
    brought = lambda: [p for p in _tree("Photos", "Imports") if p.startswith(("Photos/Imported/", "Imports/Google ", "Imports/iCloud Drive/"))]
    inside = {"Drive/a.txt": "my a", "Drive/old/Takeout/Drive/b.txt": "my b"}              # with somebody's old Takeout in their Drive
    unpacked = [put("Takeout", inside), put("takeout-20261201T000000Z-002/Takeout", {"Drive/c.txt": "my c"}),    # by a Mac, and by Windows
                put("iCloud Photos Part 1 of 1", {"Photos/IMG_1.PNG": _jpeg((1, 1, 13)), "iCloud Drive/d.txt": "my d"})]
    os.rename(os.path.join(NAS, _pack("takeout-20261201T000000Z-001.zip", {f"Takeout/{k}": v for k, v in inside.items()})),
              os.path.join(NAS, "Imports/takeout-20261201T000000Z-001.zip"))
    _read()
    st = _run(c, ["Imports/takeout-20261201T000000Z-001.zip"])
    drive = ["Imports/Google Drive/a.txt", "Imports/Google Drive/old/Takeout/Drive/b.txt"]
    assert (st["imported"], st["duplicates"]) == (2, 0) and brought() == drive, st
    st = _run(c, unpacked)
    everything = sorted([*drive, "Imports/Google Drive/c.txt", "Imports/iCloud Drive/d.txt", f"Photos/Imported/iCloud/{datetime.now():%Y/%m}/IMG_1.PNG"])
    assert (st["imported"], st["duplicates"], st["errors"]) == (3, 2, []) and brought() == everything, st
    # they're on the page, and the old one in the first of them. What came of them isn't, though there's one in that too
    _unpack("../Photos/Trip", {"mine.PNG": _jpeg((7, 7, 7))})
    _read()
    offered = {x["path"]: x["folder"] for x in c.get("/api/import").json()["candidates"] if x["path"].startswith("Imports/")}
    assert offered == {"Imports/takeout-20261201T000000Z-001.zip": False, **dict.fromkeys([*unpacked, "Imports/Takeout/Drive/old/Takeout"], True)}
    for paths in (list(offered), ["Imports"], ["Photos"]):
        st = _run(c, paths)
        assert st["imported"] == 0 and brought() == everything, st
    for came in ("Imports/Google Drive", "Imports/iCloud Drive"):
        r = c.post("/api/import", json={"paths": [came]})
        assert r.status_code == 400 and "no export in it" in r.json()["detail"], r.text
    # one that has to be typed in: its name doesn't say that it's an export
    typed = put("iCloud Photos", {"Photos/IMG_2.PNG": _jpeg((2, 2, 13))})
    # and what did come of them is on the NAS: in the old Takeout that came along, and where somebody has put it since
    sorted_ = os.path.join(NAS, "Imports/iCloud Drive/sorted")
    os.makedirs(sorted_)
    os.rename(os.path.join(NAS, "Imports/iCloud Drive/d.txt"), os.path.join(sorted_, "d.txt"))
    _read()
    assert _run(c, [typed])["imported"] == 1 and len(brought()) == len(everything) + 1
    again = [_pack("takeout-20261203T000000Z-001.zip", {"Takeout/Drive/new/b.txt": "my b"}), "Imports/iCloud Drive.zip"]
    os.rename(os.path.join(NAS, _pack("iCloud Drive.zip", {"iCloud Drive/d.txt": "my d"})), os.path.join(NAS, again[1]))
    for archive in again:
        st = _run(c, [archive])
        assert (st["imported"], st["duplicates"]) == (0, 1), st


def test_what_an_unpacked_copy_has_is_still_imported_from_the_archive(imp):
    """The archive picked, and what somebody unpacked from it by hand lying beside it, or in the Trash."""
    c = imp
    _unpack("by hand/Takeout 2", {"Drive/a.txt": "a"})
    _unpack("../_to_delete/X13/Takeout", {"Drive/b.txt": "b"})
    _read()
    st = _run(c, [_pack("takeout-20261201T000000Z-001.zip", {"Takeout/Drive/a.txt": "a", "Takeout/Drive/b.txt": "b"})])
    assert (st["state"], st["imported"]) == ("done", 2) and _tree("Imports") == ["Imports/Google Drive/a.txt", "Imports/Google Drive/b.txt"], st
    # Apple's name for it can be a folder of one's own too: it's this archive's when it's beside it
    photo = {"iCloud Photos/IMG_1.PNG": _jpeg((3, 3, 13))}
    _unpack("", photo)
    _read()
    st = _run(c, [_pack("iCloud Photos.zip", photo)])
    assert (st["state"], st["imported"]) == ("done", 1) and len(_tree("Photos")) == 1, st


def test_a_folder_of_ones_own_isnt_copied_but_the_page_says_where_its_files_are(imp):
    """Not an export of Google's or Apple's, picked all the same: its files are on the NAS, in that folder."""
    c = imp
    _unpack("Papers", {"a.txt": "a", "b.txt": "b"})
    _unpack("Downloads", {"letter.txt": "c"})                      # and one with archives in it: it's picked for those
    archive = _pack("Downloads/takeout-20261201T000000Z-001.zip", {"Takeout/Drive/d.txt": "d"})
    _unpack("iCloud Photos", {"IMG_0001.PNG": _jpeg()})
    _unpack("Elsewhere", {"b.txt": "b"})
    _read()
    st = _run(c, ["X13/Papers"])
    assert (st["state"], st["imported"], st["duplicates"]) == ("done", 0, 2) and _tree("Photos", "Imports") == [], st
    assert st["message"] == "Imported 0 files; 2 were already on the NAS (1 of them only in the folder you picked: keep that)"
    st = _run(c, ["X13/Downloads"])
    assert sorted(st["sources"]) == ["X13/Downloads", archive] and _tree("Photos", "Imports") == ["Imports/Google Drive/d.txt"], st
    st = _run(c, ["X13/iCloud Photos"])                            # one that Apple's download makes
    assert st["message"] == "Imported 1 files; 0 were already on the NAS", st


def _cut(name, keep=0.5):
    """An archive of which only a part arrived."""
    full = os.path.join(NAS, "X13", name)
    with open(full, "rb") as f:
        body = f.read()
    with open(full, "wb") as f:
        f.write(body[:int(len(body) * keep)])
    return f"X13/{name}"


def test_an_archive_that_cant_be_read_doesnt_stop_the_others(imp):
    """One part of thirty that was only half downloaded ended the import with "File is not a zip file": not which
    file, and the parts after it weren't tried."""
    import io, tarfile
    c, parts = imp, [_pack(f"takeout-20261201T000000Z-00{n}.zip", {f"Takeout/Drive/{n}.txt": f"part {n}" * 50}) for n in (1, 2, 3)]
    _cut("takeout-20261201T000000Z-002.zip")
    st = _run(c, parts)
    assert _tree("Imports") == ["Imports/Google Drive/1.txt", "Imports/Google Drive/3.txt"], st
    # not "Last import", which sounds as if everything were here
    assert (st["state"], st["imported"], st["done"], st["total"]) == ("failed", 2, 2, 2), st
    why = "it's damaged, or not all of it was downloaded or copied. Get it again, and import that one"
    assert st["message"] == f"Imported 2 files; 0 were already on the NAS. Nothing in {parts[1]} was imported, because it can't be read: {why}"
    assert st["errors"] == [f"{parts[1]}: can't be read: {why}"]
    # got again: that's all it takes
    _pack("takeout-20261201T000000Z-002.zip", {"Takeout/Drive/2.txt": "part 2" * 50})
    st = _run(c, parts)
    assert (st["state"], st["imported"], st["duplicates"], st["errors"]) == ("done", 1, 2, []), st
    # whatever is wrong with them, and with several each is named
    with open(os.path.join(NAS, "X13", "takeout-20261202T000000Z-001.zip"), "w") as f:
        f.write("<html>Sign in to download this</html>")
    with tarfile.open(os.path.join(NAS, "X13", "takeout-20261202T000000Z-002.tgz"), "w:gz") as t:
        info = tarfile.TarInfo("Takeout/Drive/big.bin")
        info.size = 100_000
        t.addfile(info, io.BytesIO(os.urandom(100_000)))
    bad = ["X13/takeout-20261202T000000Z-001.zip", _cut("takeout-20261202T000000Z-002.tgz")]
    st = _run(c, [*bad, _pack("takeout-20261202T000000Z-003.zip", {"Takeout/Drive/4.txt": "4"})])
    assert (st["state"], st["imported"]) == ("failed", 1), st
    assert st["message"] == f"Imported 1 files; 0 were already on the NAS. 2 exports can't be read, so nothing in them was imported: {bad[0]}, {bad[1]}"
    assert sorted(st["errors"]) == [f"{b}: can't be read: {why}" for b in bad]


def test_an_export_that_may_not_be_read_is_named_too(imp):
    if os.geteuid() == 0:
        pytest.skip("the system's own account may read everything")
    c, export = imp, _pack("takeout-20261201T000000Z-001.zip", {"Takeout/Drive/1.txt": "1"})
    os.chmod(os.path.join(NAS, export), 0)
    st = _run(c, [export])
    assert st["state"] == "failed" and st["message"].endswith(f"Nothing in {export} was imported, because it can't be read: Permission denied"), st


def test_a_broken_link_in_an_unpacked_export_costs_only_itself(imp):
    """One link to something that isn't there ended the whole import: "[Errno 2] No such file or directory"."""
    c, top = imp, _unpack("Takeout", {"Drive/a.txt": "a", "Drive/sub/b.txt": "b", f"{YEAR[8:]}/IMG_0001.PNG": _jpeg()})
    os.symlink("gone.txt", os.path.join(NAS, top, "Drive", "sub", "link.txt"))
    os.symlink("../a.txt", os.path.join(NAS, top, "Drive", "sub", "good.txt"))     # one that leads somewhere is that file again
    st = _run(c, [top])
    assert _tree("Imports") == ["Imports/Google Drive/a.txt", "Imports/Google Drive/sub/b.txt"] and len(_tree("Photos")) == 1, st
    assert (st["state"], st["imported"], st["duplicates"], st["done"], st["total"]) == ("done", 3, 1, 5, 5), st
    assert st["errors"] == ["Takeout/Drive/sub/link.txt: it's a link to something that isn't there"]


def test_a_folder_that_cant_be_opened_is_told_not_left_out(imp):
    """In an unpacked export, one OneNAS may not look into was left out, and the result didn't say so."""
    if os.geteuid() == 0:
        pytest.skip("the system's own account may open everything")
    c, top = imp, _unpack("Takeout", {"Drive/a.txt": "a", "Drive/private/b.txt": "b", "Drive/names only/c.txt": "c"})
    shut, names_only = (os.path.join(NAS, top, "Drive", d) for d in ("private", "names only"))
    os.chmod(shut, 0)
    os.chmod(names_only, 0o400)                                    # what's in it can be listed, and nothing more
    try:
        st = _run(c, [top])
    finally:
        os.chmod(shut, 0o755)
        os.chmod(names_only, 0o755)
    assert (st["state"], st["imported"]) == ("done", 1) and _tree("Imports") == ["Imports/Google Drive/a.txt"], st
    assert sorted(st["errors"]) == ["Takeout/Drive/names only/c.txt: Permission denied", "Takeout/Drive/private: Permission denied"]
    os.chmod(os.path.join(NAS, top), 0)                            # and the export itself: not one failed file, but nothing at all
    try:
        st = _run(c, [top])
    finally:
        os.chmod(os.path.join(NAS, top), 0o755)
    assert st["state"] == "failed" and st["message"].endswith(f"Nothing in {top} was imported, because it can't be read: Permission denied"), st


def _phone(n, names, at, also=()):
    """One phone's Google export, its files in the order given: photos and videos that say whose they are, and a record
    for each. A Live Photo's clip has none of its own (also: records of photos that are in another part)."""
    files, stems = {}, [os.path.splitext(x)[0] for x in (*names, *also)]
    for name in names:
        clip = name.endswith((".MOV", ".MP4"))
        files[f"{YEAR}/{name}"] = (b"" if clip else _jpeg()) + f"{name} of phone {n}".encode()
        if not clip or stems.count(name[:-4]) == 1:
            files[f"{YEAR}/{name}.supplemental-metadata.json"] = _record(at)
    files.update({f"{YEAR}/{name}.supplemental-metadata.json": _record(at) for name in also})
    return _pack(f"takeout-2026120{n}T000000Z-001.zip", files)


def _whose(month):
    """name on the NAS → the phone it came from"""
    out = {}
    for path in _tree(month):
        with open(os.path.join(NAS, path), "rb") as f:
            out[os.path.basename(path)] = int(f.read()[-1:])
    return out


JULY, FIRST, SECOND = "Photos/Imported/Google/2019/07", datetime(2019, 7, 4, 12), datetime(2019, 7, 20, 12)


@pytest.mark.parametrize("one, two, want", [
    (["IMG_7.JPG"], ["IMG_7.JPG", "IMG_7.MOV"], {"IMG_7.JPG": 1, "IMG_7 (2).JPG": 2, "IMG_7 (2).MOV": 2}),
    (["IMG_7.JPG"], ["IMG_7.MOV", "IMG_7.JPG"], {"IMG_7.JPG": 1, "IMG_7 (2).JPG": 2, "IMG_7 (2).MOV": 2}),            # the clip comes first in the archive
    (["IMG_7.HEIC"], ["IMG_7.JPG", "IMG_7.MP4"], {"IMG_7.HEIC": 1, "IMG_7 (2).JPG": 2, "IMG_7 (2).MP4": 2}),          # only the clip would pair with both
    (["IMG_7.HEIC", "IMG_7.MOV"], ["IMG_7.JPG", "IMG_7.MP4"], {"IMG_7.HEIC": 1, "IMG_7.MOV": 1, "IMG_7 (2).JPG": 2, "IMG_7 (2).MP4": 2}),
    (["IMG_7.MOV"], ["IMG_7.JPG", "IMG_7.MOV"], {"IMG_7.MOV": 1, "IMG_7 (2).JPG": 2, "IMG_7 (2).MOV": 2}),            # the first one's is a video
    (["IMG_7.JPG"], ["IMG_7.MOV"], {"IMG_7.JPG": 1, "IMG_7 (2).MOV": 2}),                                             # the second's is: it isn't the photo's clip
    (["IMG_7.MOV"], ["IMG_7.JPG"], {"IMG_7.MOV": 1, "IMG_7 (2).JPG": 2}),
    (["IMG_7.PNG"], ["IMG_7.JPG", "IMG_7.PNG", "IMG_7.MOV"], {"IMG_7.PNG": 1, "IMG_7.JPG": 2, "IMG_7 (2).PNG": 2, "IMG_7.MOV": 2}),      # a clip has nothing to do with a .png
    (["IMG_7.JPG", "IMG_7.MOV"], ["IMG_7.JPG", "IMG_7.MOV"], {"IMG_7.JPG": 1, "IMG_7.MOV": 1, "IMG_7 (2).JPG": 2, "IMG_7 (2).MOV": 2})])
def test_a_live_photos_clip_goes_beside_its_own_photo(imp, one, two, want):
    """Two phones with a photo of one name in one month. The second one's became "IMG_7 (2).JPG", and its clip, whose
    name was free, IMG_7.MOV: beside the first phone's photo, and OneNAS played it with that."""
    c, exports = imp, [_phone(1, one, FIRST), _phone(2, two, SECOND)]
    st = _run(c, exports)
    assert (st["state"], st["imported"], st["errors"]) == ("done", len(one) + len(two), []) and _whose(JULY) == want, _whose(JULY)
    # again, before the worker has read what's there and after: nothing comes twice, and nothing moves
    for _ in range(2):
        st = _run(c, exports)
        assert (st["imported"], st["duplicates"]) == (0, len(want)) and _whose(JULY) == want, _whose(JULY)
        _read()


def test_a_live_photo_with_no_date_stays_together_too(imp):
    """No record of it and none in the photo: then only the name in the export says which photo a clip belongs to."""
    c, month = imp, f"Photos/Imported/iCloud/{datetime.now():%Y/%m}"
    exports = []
    for n, files in ((1, {"IMG_7.JPG": _jpeg() + b"1"}), (2, {"IMG_7.MOV": b"clip 2", "IMG_7.PNG": _jpeg() + b"a picture 2", "IMG_7.JPG": _jpeg() + b"2"})):
        os.makedirs(os.path.join(NAS, "X13", f"phone {n}"))
        exports.append(_pack(f"phone {n}/iCloud Photos Part 1 of 1.zip", {f"iCloud Photos Part 1 of 1/Photos/{name}": body for name, body in files.items()}))
    want = {"IMG_7.JPG": 1, "IMG_7 (2).JPG": 2, "IMG_7 (2).MOV": 2, "IMG_7.PNG": 2}
    for new in (4, 0):
        st = _run(c, exports)
        assert (st["imported"], st["errors"]) == (new, []) and _whose(month) == want, _whose(month)
    os.unlink(os.path.join(NAS, month, "IMG_7 (2).MOV"))           # stopped between the two
    assert _run(c, exports)["imported"] == 1 and _whose(month) == want, _whose(month)


def test_a_live_photos_two_halves_find_each_other_again(imp):
    """An import that stopped between the two, or parts of an export that are imported one day and the next."""
    from onenas import db
    from onenas.routes import common
    c, both = imp, ["IMG_7.JPG", "IMG_7.MOV"]
    exports, want = [_phone(1, both[:1], FIRST), _phone(2, both, SECOND)], {"IMG_7.JPG": 1, "IMG_7 (2).JPG": 2, "IMG_7 (2).MOV": 2}
    _run(c, exports)
    for lost in ("IMG_7 (2).MOV", "IMG_7 (2).JPG"):
        for read in (False, True):
            if read:
                _read()
            os.unlink(os.path.join(NAS, JULY, lost))
            with db.connect() as conn:
                conn.execute("DELETE FROM items WHERE name = %s", (lost,))
            st = _run(c, exports)
            assert st["imported"] == 1 and _whose(JULY) == want, (lost, read, _whose(JULY))
    _read()                                                        # and that's how OneNAS plays them
    with db.connect() as conn:
        rows = conn.execute("SELECT id, path, sensitive FROM items WHERE path LIKE 'Photos/%%' ORDER BY path").fetchall()
        ids = {os.path.basename(r["path"]): r["id"] for r in rows}
        assert {os.path.basename(r["path"]): r.get("live_id") for r in common._live_pairs(conn, rows)} == {
            "IMG_7.JPG": None, "IMG_7 (2).JPG": ids["IMG_7 (2).MOV"], "IMG_7 (2).MOV": None}
    # the photo in one part, and its clip with a copy of the record in the next
    st = _run(c, [_phone(3, ["IMG_7.HEIC"], datetime(2019, 7, 9, 12))])
    st = _run(c, [_phone(4, ["IMG_7.MP4"], datetime(2019, 7, 9, 12), also=["IMG_7.HEIC"])])
    assert _whose(JULY) == {**want, "IMG_7 (3).HEIC": 3, "IMG_7 (3).MP4": 4}, _whose(JULY)


def test_what_was_imported_before_a_stop_or_a_failure_is_found_at_once_too(imp, monkeypatch):
    """Only an import that ended well asked for a scan. After Stop, or on a full NAS, what had been imported was on
    the disk, and in OneNAS up to an hour later."""
    from types import SimpleNamespace
    from onenas import db, importer
    c, save = imp, importer._save

    def looks():
        """Has a scan been asked for (since the last time this was)?"""
        with db.connect() as conn:
            was = db.get_state(conn, "scan_requested")
            db.set_state(conn, "scan_requested", "0")
        return was == "1"
    looks()
    one, two = (_pack(f"takeout-2026120{n}T000000Z-001.zip", {f"Takeout/Drive/{n}-{i}.txt": f"{n} {i}" for i in range(60)}) for n in (1, 2))

    # Stop after fifty files, and before the first one
    def stop_once(some):
        def f(conn, st):
            if st["state"] == "running" and st["imported"] >= some:
                db.set_state(conn, "import_cancel", "1")
            save(conn, st)
        monkeypatch.setattr(importer, "_save", f)
    stop_once(1)
    st = _run(c, [one])
    assert (st["state"], st["imported"]) == ("cancelled", 50) and looks(), st
    st = _run(c, [one])                                            # to its end: those fifty are here, so it has imported nothing yet when it looks for a Stop
    assert (st["state"], st["imported"], st["duplicates"]) == ("done", 10, 50) and looks(), st
    stop_once(0)
    st = _run(c, [two])
    assert (st["state"], st["imported"]) == ("cancelled", 0) and not looks(), st          # nothing new to be found
    monkeypatch.setattr(importer, "_save", save)

    # no room for the second export
    three = _pack("takeout-20261203T000000Z-001.zip", {"Takeout/Drive/3.txt": "3"})
    left = [10 << 30, 0]
    monkeypatch.setattr(importer.shutil, "disk_usage", lambda p: SimpleNamespace(free=left.pop(0)))
    st = _run(c, [three, two])
    assert (st["state"], st["imported"]) == ("failed", 1) and "GB free" in st["message"] and looks(), st

    # cut short by a restart of the web app alone: the part that scans has gone on, and knows nothing of it
    with db.connect() as conn:
        save(conn, {**importer._begun([one]), "imported": 0, "done": 0, "total": 60})
    assert c.get("/api/import").json()["status"]["state"] == "failed" and looks()
    assert c.get("/api/import").json()["status"]["state"] == "failed" and not looks()      # once


def _exif(when):
    from PIL import Image
    ex = Image.Exif()
    ex.get_ifd(0x8769)[36867] = when
    return ex


def _video(tmp_path, name, clock="", moment=""):
    """A fifth of a second of red. An iPhone writes the time on its clock into its videos (and the zone), others the moment in UTC."""
    full = tmp_path / name
    said = [x for key, at in (("com.apple.quicktime.creationdate", clock), ("creation_time", moment)) if at for x in ("-metadata", f"{key}={at}")]
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=16x16:d=0.2", *(["-movflags", "use_metadata_tags"] if clock else []), *said, "-y", str(full)],
                   check=True, timeout=30)
    return full.read_bytes() + name.encode()                       # (a few bytes after its end: no two are the same file)


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="no ffmpeg here")
def test_a_video_goes_by_the_date_in_it(imp, tmp_path):
    """iCloud Photos' own download has no list of dates. A photo went by the date in it, and a video by the archive's:
    years of them landed in the month they were downloaded in."""
    c, i, now = imp, "Photos/Imported/iCloud", datetime.now().strftime("%Y/%m")
    video = lambda *a, **kw: _video(tmp_path, *a, **kw)
    st = _run(c, [_pack("iCloud Photos.zip", {f"iCloud Photos/{name}": body for name, body in {
        "IMG_0001.MOV": video("1.mov", clock="2019-07-31T23:30:00-0700", moment="2019-08-01T06:30:00Z"),       # the evening of the 31st where it was filmed
        "IMG_0002.MP4": video("2.mp4", moment="2018-05-06T12:00:00Z"),
        "IMG_0003.MP4": video("3.mp4"),                            # with none
        "IMG_0004.MP4": video("4.mp4", moment="2039-01-01T00:00:00Z"),       # and two that can't be: this, and a clock that was never set
        "IMG_0007.MP4": video("9.mp4", moment="1980-01-01T00:00:00Z"),
        # a Live Photo's clip goes by its photo, also when the photo has no date
        "IMG_0005.MOV": video("5.mov", clock="2017-03-04T10:00:00+0100"), "IMG_0005.JPG": _jpeg(exif=_exif("2016:01:02 03:04:05")),
        "IMG_0006.MOV": video("6.mov", clock="2017-03-04T10:00:00+0100"), "IMG_0006.JPG": _jpeg((1, 2, 3))}.items()})])
    assert st["state"] == "done" and not st["errors"], st
    assert _tree(i) == sorted([f"{i}/2019/07/IMG_0001.MOV", f"{i}/2018/05/IMG_0002.MP4", f"{i}/{now}/IMG_0003.MP4", f"{i}/{now}/IMG_0004.MP4", f"{i}/{now}/IMG_0007.MP4",
                               f"{i}/2016/01/IMG_0005.MOV", f"{i}/2016/01/IMG_0005.JPG", f"{i}/{now}/IMG_0006.MOV", f"{i}/{now}/IMG_0006.JPG"])
    at = lambda path: os.path.getmtime(os.path.join(NAS, i, path))
    assert at("2019/07/IMG_0001.MOV") == datetime(2019, 7, 31, 23, 30).timestamp()       # the same clock as a photo's taken then
    assert at("2018/05/IMG_0002.MP4") == datetime(2018, 5, 6, 12, tzinfo=timezone.utc).timestamp()
    # a record goes before it, and Google's exports have videos without one too
    st = _run(c, [_pack("takeout-20261201T000000Z-001.zip", {
        f"{YEAR}/a.mp4": video("7.mp4", moment="2018-05-06T12:00:00Z"), f"{YEAR}/a.mp4.supplemental-metadata.json": _record(FIRST),
        f"{YEAR}/b.mp4": video("8.mp4", moment="2018-05-06T12:00:00Z")})])
    assert st["dated"] == 2 and _tree("Photos/Imported/Google") == ["Photos/Imported/Google/2018/05/b.mp4", f"{JULY}/a.mp4"], st


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="no ffmpeg here")
def test_a_clip_finds_its_photo_in_another_part_by_the_date_in_it(imp, tmp_path):
    """The two halves of a Live Photo in two parts of an iCloud download, after another phone's photo of that name."""
    for folder in ("mine", "hers"):
        os.makedirs(os.path.join(NAS, "X13", folder))
    part = lambda n: f"iCloud Photos Part {n} of 2"
    st = _run(imp, [_pack(f"mine/{part(1)}.zip", {f"{part(1)}/IMG_7.JPG": _jpeg(exif=_exif("2019:07:10 08:00:00")) + b"phone 1"}),
                    _pack(f"hers/{part(1)}.zip", {f"{part(1)}/IMG_7.JPG": _jpeg(exif=_exif("2019:07:20 09:15:02")) + b"phone 2"}),
                    _pack(f"hers/{part(2)}.zip", {f"{part(2)}/IMG_7.MOV": _video(tmp_path, "7.mov", clock="2019-07-20T09:15:00-0700") + b"2"})])
    assert _whose("Photos/Imported/iCloud/2019/07") == {"IMG_7.JPG": 1, "IMG_7 (2).JPG": 2, "IMG_7 (2).MOV": 2}, st


def _listed(at, *names):
    """Apple's list of when photos were taken: in GMT, and to the minute."""
    at = at.astimezone(timezone.utc)
    return "imgName,fileChecksum,favorite,hidden,deleted,originalCreationDate,viewCount,importDate\n" + "".join(
        f'{name},abc,no,no,no,"{at:%A %B} {at.day},{at:%Y %I:%M %p} GMT",1,\n' for name in names)


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="no ffmpeg here")
@pytest.mark.parametrize("hours", [0, 6])
def test_a_live_photo_in_two_parts_stays_together_whatever_each_half_goes_by(imp, tmp_path, hours):
    """Its photo in one part of an iCloud export and its clip in the next: only one of them goes by the list that's in
    that part. The other goes by the phone's clock, which is up to a minute later than what the list says, and hours
    away from it on a journey. The two were taken for strangers, and the clip became "IMG_1 (2).MOV"."""
    c, exports = imp, []
    # listed: the first photo beside it, the second beside its clip, the third in a third part. And one that has no date
    # itself: at home the list is enough for that
    listed = {1: (1, 4) if not hours else (1,), 2: (2,), 3: (3,)}
    photos = sorted(k for ks in listed.values() for k in ks)
    for phone, day in ((1, 10), (2, 20)):                          # and a second phone, with photos of the same names in that month
        at, part = datetime(2019, 7, day, 9, 15, 42), lambda n: f"iCloud Photos Part {n} of 3"
        clip = _video(tmp_path, f"{phone}.mov", clock=f"{at - timedelta(seconds=1):%Y-%m-%dT%H:%M:%S}-0500")
        inside = lambda k: {"exif": _exif(f"{at:%Y:%m:%d %H:%M:%S}")} if k != 4 else {}
        os.makedirs(os.path.join(NAS, "X13", f"phone {phone}"))
        for n, files in ((1, {f"IMG_{k}.JPG": _jpeg(**inside(k)) + b"%d%d" % (k, phone) for k in photos}),
                         (2, {f"IMG_{k}.MOV": clip + b"%d%d" % (k, phone) for k in photos}), (3, {})):
            files["Photo Details.csv"] = _listed(at - timedelta(hours=hours), *(f"IMG_{k}.JPG" for k in listed[n]))
            exports.append(_pack(f"phone {phone}/{part(n)}.zip", {f"{part(n)}/Photos/{name}": body for name, body in files.items()}))
    st = _run(c, exports)
    assert (st["state"], st["errors"]) == ("done", []) and _whose("Photos/Imported/iCloud/2019/07") == {
        f"IMG_{k}{more}{ext}": phone for k in photos for phone, more in ((1, ""), (2, " (2)")) for ext in (".JPG", ".MOV")}, st
    before = _tree("Photos")
    assert _run(c, exports)["imported"] == 0 and _tree("Photos") == before


@pytest.mark.parametrize("one, two, want", [
    (["IMG_12.MP4"], ["IMG_12.JPG"], {"IMG_12.MP4": 1, "IMG_12 (2).JPG": 2}),
    (["IMG_12.JPG"], ["IMG_12.MP4"], {"IMG_12.JPG": 1, "IMG_12 (2).MP4": 2}),
    (["IMG_12.MOV"], ["IMG_12.MOV", "IMG_12.JPG"], {"IMG_12.MOV": 1, "IMG_12 (2).JPG": 2, "IMG_12 (2).MOV": 2})])
def test_what_has_no_date_isnt_put_beside_somebody_elses(imp, one, two, want):
    """What was saved from a message has no date in it, and all of that goes in the month of the download, from every phone.
    One's picture came beside the other's video of that name, and OneNAS showed the two as one Live Photo: the video was gone."""
    c, month, exports = imp, f"Photos/Imported/iCloud/{datetime.now():%Y/%m}", []
    for phone, names in ((1, one), (2, two)):
        os.makedirs(os.path.join(NAS, "X13", f"phone {phone}"))
        exports.append(_pack(f"phone {phone}/iCloud Photos.zip", {f"iCloud Photos/{n}": (_jpeg() if n.endswith("JPG") else b"") + f"{n} of {phone}".encode() for n in names}))
    st = _run(c, exports)
    assert (st["state"], st["imported"], st["errors"]) == ("done", len(want), []) and _whose(month) == want, _whose(month)
    # again, before the worker has read what's there and after, and when the last file of it is missing: each has its own place
    for read in (False, True):
        if read:
            _read()
        assert _run(c, exports)["imported"] == 0 and _whose(month) == want, _whose(month)
        os.unlink(os.path.join(NAS, month, list(want)[-1]))
        if read:
            from onenas import db
            with db.connect() as conn:
                conn.execute("DELETE FROM items WHERE name = %s", (list(want)[-1],))
        assert _run(c, exports)["imported"] == 1 and _whose(month) == want, (read, _whose(month))


def test_unpacked_icloud_exports_are_offered_too(imp):
    """Google's were on the page and Apple's weren't: their folders had to be typed in. And when they were, the parts
    didn't share their list of dates, as the archives do."""
    c, i, part = imp, "Photos/Imported/iCloud", lambda n: f"iCloud Photos Part {n} of 3"
    listed = lambda *names: "imgName,fileChecksum,favorite,hidden,deleted,originalCreationDate,viewCount,importDate\n" + "".join(
        f'{name},abc,no,no,no,"Thursday July 4,2019 9:15 AM GMT",1,\n' for name in names)
    _unpack(part(1), {"Photos/IMG_1.PNG": _jpeg() + b"1"})                                 # as a Mac unpacks one
    _unpack(f"{part(2)}/{part(2)}", {"Photos/IMG_2.PNG": _jpeg() + b"2", "Photos/Photo Details.csv": listed("IMG_1.PNG", "IMG_2.PNG", "IMG_3.PNG")})       # and Windows
    third = _pack(f"{part(3)}.zip", {f"{part(3)}/Photos/IMG_3.PNG": _jpeg() + b"3"})       # still as it came
    _unpack("old/iCloud-Fotos Teil 1 von 1", {"Fotos/IMG_4.PNG": _jpeg() + b"4"})
    _unpack("old/iCloud Photos", {"Photos/Photo Details.csv": listed("IMG_5.PNG"), "Photos/IMG_5.PNG": _jpeg() + b"5"})     # no number: known by its list
    # what may be a folder that's kept in step with iCloud, and one of somebody's own: everything on the page comes ticked
    _unpack("PC/iCloud Photos", {"Photos/IMG_6.PNG": _jpeg() + b"6"})
    _unpack("PC/iCloud Drive", {"letter.txt": "c"})
    _unpack("iCloud backup 12 March 2024", {"b.txt": "b"})
    _read()
    offered = _offered(c)
    assert {x["path"]: x["folder"] for x in offered} == {third: False, f"X13/{part(1)}": True, f"X13/{part(2)}/{part(2)}": True,
                                                         "X13/old/iCloud Photos": True, "X13/old/iCloud-Fotos Teil 1 von 1": True}
    st = _run(c, [x["path"] for x in offered])
    assert (st["state"], st["imported"], st["errors"]) == ("done", 7, []), st
    now = datetime.now().strftime("%Y/%m")
    assert _tree(i) == sorted([*(f"{i}/2019/07/IMG_{n}.PNG" for n in (1, 2, 3, 5)), f"{i}/{now}/IMG_4.PNG"])       # that one has no date anywhere
    assert _run(c, [x["path"] for x in offered])["imported"] == 0
    # what's been imported isn't an export, though the lists of dates are there
    _read()
    assert _offered(c) == offered
    # and an archive is imported when all that's here of it is what somebody unpacked by hand
    _unpack("elsewhere/iCloud Drive Part 1 of 1", {"iCloud Drive/mine.txt": "mine"})
    _read()
    st = _run(c, [_pack("iCloud Drive Part 1 of 1.zip", {"iCloud Drive Part 1 of 1/iCloud Drive/mine.txt": "mine"})])
    assert (st["imported"], st["duplicates"]) == (1, 0) and os.path.exists(os.path.join(NAS, "Imports/iCloud Drive/mine.txt")), st


def test_the_page_counts_every_file_that_failed(imp):
    """Fifty of them are listed, and the line above the list counted those: "50 files couldn't be imported", right under
    a message that said sixty."""
    from onenas import db, importer
    c = imp
    st = _run(c, [_pack("takeout-20261201T000000Z-001.zip", {f"Takeout/Drive/../no {n}.txt": str(n) for n in range(60)})])
    assert (st["failed"], len(st["errors"])) == (60, 50) and "60 couldn't be imported (the first 50 are listed)" in st["message"], st
    _pack("takeout-20261202T000000Z-001.zip", {"Takeout/Drive/a.txt": "a" * 1000})
    st = _run(c, [_cut("takeout-20261202T000000Z-001.zip")])       # an export that can't be read is one of them
    assert (st["failed"], len(st["errors"])) == (1, 1), st
    # an import that an older OneNAS did has no such number: then it's the ones that are listed, as before
    with db.connect() as conn:
        importer._save(conn, {k: v for k, v in st.items() if k != "failed"})
    assert "failed" not in c.get("/api/import").json()["status"]
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "web", "src", "import.ts"), encoding="utf-8") as f:
        js = f.read()
    assert "st?.failed ?? st?.errors.length" in js and "st.errors.length === 1" not in js


# ---------------------------------------------------------------- a drive's self-test
def test_a_second_drives_self_test_waits_for_the_first_to_be_taken(drives, monkeypatch):  # noqa: F811
    """The health container takes one request file now and then, an older one every thirty seconds. A test asked for on
    a second drive before that replaced the first: it was never started, though both were answered as started."""
    from onenas import health
    c, tmp = drives
    req, ask = tmp / "health-test", lambda key: c.post(f"/api/drives/{key}/test")
    monkeypatch.setattr(health, "WAIT", 0.3, raising=False)
    assert ask("Z5ABC167T").json() == {"ok": True}
    r = ask("AD1103")                                              # nobody has taken it yet
    assert r.status_code == 409 and "hasn't started yet" in r.json()["detail"], r.text
    assert req.read_text() == "/dev/sda sat\n"
    assert ask("Z5ABC167T").json() == {"ok": True}                 # the same drive's again is the one that's waiting
    # taken while the second one waits: both are done, one after the other
    monkeypatch.setattr(health, "WAIT", 5.0, raising=False)
    taken = []
    def take():
        taken.append(req.read_text())
        req.unlink()
    t = threading.Timer(0.4, take)
    t.start()
    try:
        assert ask("AD1103").json() == {"ok": True}
    finally:
        t.join()
    assert taken == ["/dev/sda sat\n"] and req.read_text() == "/dev/nvme0 nvme\n"
    assert [p.name for p in tmp.glob("health-test*")] == ["health-test"]
    # and two that are asked for at the same moment: while one is being written the other waits its turn
    req.unlink()
    monkeypatch.setattr(health, "WAIT", 0.3, raising=False)
    with health._asking:
        assert ask("AD1103").status_code == 409
    assert not req.exists() and ask("AD1103").json() == {"ok": True}


def test_health_sh_starts_both_drives_self_tests(drives, tmp_path, monkeypatch):  # noqa: F811
    """health.sh itself, ten times as fast, with a smartctl that only writes down what it's asked. It looked for a request
    every thirty seconds, three times as long as OneNAS lets the second drive wait for its turn."""
    from onenas import health
    c, tmp = drives
    asked, bin_, now = tmp / "asked", tmp / "bin", str(int(time.time()))
    bin_.mkdir()
    for name, does in (("smartctl", f'echo "$*" >> {asked}'), ("sleep", f'touch {tmp}/asleep; exec /bin/sleep $(awk "BEGIN {{ print $1 / 10 }}")')):
        (bin_ / name).write_text(f"#!/bin/sh\n{does}\n")
        (bin_ / name).chmod(0o755)
    (tmp / "storage").mkdir()
    for at in ("smart/checked-at", "storage/at"):                  # the drives and the storage have just been read
        (tmp / at).write_text(now)

    def until(n):
        for _ in range(400):
            if asked.exists() and len(asked.read_text().splitlines()) >= n or not n and (tmp / "asleep").exists():
                return asked.read_text().splitlines() if n else []
            time.sleep(0.05)
        raise AssertionError(asked.read_text() if asked.exists() else "nothing was asked of smartctl")
    monkeypatch.setattr(health, "WAIT", 2.5, raising=False)
    p = subprocess.Popen(["sh", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "health", "health.sh")], start_new_session=True,
                         env={**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "ST": str(tmp)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        until(0)                                                   # it has looked, and found nothing
        for key in ("Z5ABC167T", "AD1103"):
            r = c.post(f"/api/drives/{key}/test")
            assert r.json() == {"ok": True}, (key, r.text)
        want = ["-t short -d sat /dev/sda", "-t short -d nvme /dev/nvme0"]
        assert until(2) == want
        (tmp / "health-test").write_text("/dev/sda sat\n")         # an older OneNAS asks in the same words
        assert until(3) == [*want, want[0]]
    finally:
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()
