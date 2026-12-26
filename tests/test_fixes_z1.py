"""The last faults of importing a Google or Apple export (importer.py): links, whose export it is, the parts of one
imported one after another, and what an import leaves behind. Each test failed before its fix."""
import contextlib
import inspect
import io
import json
import os
import posixpath
import shutil
import subprocess
import tarfile
import threading
import time
import zipfile
from datetime import datetime, timedelta

import pytest

from conftest import TEST_PASSWORD
from test_fixes_y2 import (  # noqa: F401
    AT,
    NAS,
    YEAR,
    _date,
    _jpeg,
    _pack,
    _put,
    _read,
    _record,
    _run,
    _tree,
    _unpack,
    imp,
)

G, NOW = "Photos/Imported/Google", f"{datetime.now():%Y/%m}"
ONE, TWO = "takeout-20261201T000000Z-001.zip", "takeout-20261201T000000Z-002.zip"


def _dirs(*top):
    return sorted(os.path.relpath(os.path.join(dp, d), NAS) for t in top for dp, ds, _ in os.walk(os.path.join(NAS, t)) for d in ds)


def _lock(*folders):
    from onenas import db
    with db.connect() as c:
        db.set_state(c, "locked_folders", json.dumps(folders))


def _link(to, rel):
    full = os.path.join(NAS, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    os.symlink(to, full)


def _rm(*tops):
    for t in tops:
        shutil.rmtree(os.path.join(NAS, t), ignore_errors=True)


def _left():
    from onenas import db
    with db.connect() as c:
        return c.execute("SELECT export, path, taken, dest FROM import_left ORDER BY export, path").fetchall()


def _refused(c, *paths):
    r = c.post("/api/import", json={"paths": list(paths)})
    assert r.status_code == 400, r.text
    return r.json()["detail"]


# ---------------------------------------------------------------- links
def test_a_link_in_a_folder_isnt_followed_out_of_it(imp, tmp_path):
    """What a link in the folder led to was copied into Imports, where everybody reads it who may look in there: a file outside
    OneNAS's folders, one in a locked folder, one in somebody's private folder."""
    (tmp_path / "env").write_text("the key to everything")
    _put("Y2/Vault/passport.txt", "the passport's number")
    _put("Y2/Else/mine.txt", "somebody else's")
    _lock("Y2/Vault")
    src = _unpack("Mine/Takeout", {"Drive/a.txt": "mine", "Drive/Deep/b.txt": "mine too"})
    _link(str(tmp_path / "env"), f"{src}/Drive/outside.txt")
    _link(os.path.join(NAS, "Y2/Vault/passport.txt"), f"{src}/Drive/locked.txt")
    _link("../../../Else/mine.txt", f"{src}/Drive/else.txt")
    _link("Deep/b.txt", f"{src}/Drive/within.txt")                       # one that stays in there is as good as the file
    _link("nowhere.txt", f"{src}/Drive/broken.txt")
    st = _run(imp, [src])
    assert _tree("Imports") == [f"Imports/Google Drive/{n}" for n in ("Deep/b.txt", "a.txt")] and st["duplicates"] == 1, (st, _tree("Imports"))
    told = dict(x.split(": ", 1) for x in st["errors"])
    assert st["state"] == "done" and st["failed"] == 4 and set(told) == {f"Takeout/Drive/{n}.txt" for n in ("outside", "locked", "else", "broken")}, st
    assert all("a link to a file outside the folder you picked" in told[f"Takeout/Drive/{n}.txt"] for n in ("outside", "locked", "else")), told
    assert "isn't there" in told["Takeout/Drive/broken.txt"], told


def test_what_a_link_led_to_isnt_read_by_another_account(imp, tmp_path):
    from fastapi.testclient import TestClient
    from onenas import api
    (tmp_path / "env").write_text("the key to everything")
    src = _unpack("Takeout", {"Drive/a.txt": "mine"})
    _link(str(tmp_path / "env"), f"{src}/Drive/notes.txt")
    _run(imp, [src])
    assert imp.post("/api/accounts", json={"name": "Sam", "role": "viewer", "password": TEST_PASSWORD}).status_code == 200
    _read()
    sam = TestClient(api.app)
    assert sam.post("/api/login", json={"name": "Sam", "password": TEST_PASSWORD}).status_code == 200
    found = {x["path"]: x["id"] for x in sam.get("/api/search?q=&folder=Imports&limit=50").json()["results"]}
    assert list(found) == ["Imports/Google Drive/a.txt"], found


def test_a_file_thats_turned_into_a_link_meanwhile_isnt_followed_either(imp, tmp_path):
    from onenas import importer
    (tmp_path / "env").write_text("the key to everything")
    src = os.path.join(NAS, _unpack("Takeout", {"Drive/a.txt": "mine", "Drive/b.txt": "mine too"}))
    entries, close = importer._open(src)
    os.unlink(f"{src}/Drive/a.txt")
    os.symlink(tmp_path / "env", f"{src}/Drive/a.txt")
    by = {os.path.basename(e.path): e for e in entries}
    with by["b.txt"].open() as f:
        assert f.read() == b"mine too"
    with pytest.raises(OSError, match="a link to a file outside"):
        by["a.txt"].open()
    close()


def test_a_folder_that_leads_away_or_is_locked_isnt_an_export(imp, tmp_path):
    (tmp_path / "Takeout/Drive").mkdir(parents=True)
    (tmp_path / "Takeout/Drive/a.txt").write_text("not the NAS's")
    with zipfile.ZipFile(tmp_path / ONE, "w") as z:
        z.writestr("Takeout/Drive/a.txt", "not the NAS's")
    _put("Y2/Vault/Takeout/Drive/a.txt", "locked away")
    _lock("Y2/Vault")
    _link(str(tmp_path / "Takeout"), "Y2/Takeout")
    _link(str(tmp_path / ONE), f"Y2/{ONE}")
    _link("Vault/Takeout", "Y2/Takeout 2")
    for rel in ("Y2/Takeout", f"Y2/{ONE}"):
        assert "leads out of OneNAS's folders" in _refused(imp, rel)
    for rel in ("Y2/Vault/Takeout", "Y2/Takeout 2"):
        assert "is in a locked folder" in _refused(imp, rel)
    # and a locked one further down is passed over, and that's told
    st = _run(imp, ["Y2"])
    assert not [p for p in _tree("Imports") if "a.txt" in p], _tree("Imports")
    assert any("Vault" in x and "a locked folder" in x for x in st["errors"]), st


def test_a_link_to_an_export_is_that_export(imp):
    """What's in it was "already on the NAS": in the export itself, by the name the list has it under. Who deleted that afterwards had lost it."""
    src = _unpack("Real/Takeout", {"Drive/a.txt": "mine", "Drive/b.txt": "mine too"})
    _put("Y2/Real/Vault/c.txt", "locked away")
    _lock("Y2/Real/Vault")
    _read()
    _link("Real/Takeout", "Y2/Takeout")
    st = _run(imp, ["Y2/Takeout"])
    assert st["sources"] == [src] and _tree("Imports") == ["Imports/Google Drive/a.txt", "Imports/Google Drive/b.txt"], (st, _tree("Imports"))
    _link("Real", "Y2/Link")
    st = _run(imp, ["Y2/Link"])
    assert not [p for p in _tree("Imports") if p.endswith("c.txt")] and any("a locked folder" in x for x in st["errors"]), (st, _tree("Imports"))


@pytest.mark.parametrize("shut", ["Y2/All/Takeout", "Y2/All/takeout-20260101T000000Z-001"])
def test_a_locked_export_in_the_folder_that_was_picked_is_passed_over(imp, shut):
    """An export further down is imported by itself, before the folder it's in is gone through. So a locked one was too: the files
    beside its folders, and the archives in there."""
    inner = shut if shut.endswith("Takeout") else f"{shut}/Takeout"
    _put("Y2/All/note.txt", "mine")
    _put(f"{inner}/Drive/a.txt", "locked away")
    _put(f"{inner}/loose.txt", "locked away too")
    os.rename(os.path.join(NAS, _pack(TWO, {"Takeout/Drive/b.txt": "and packed"})), os.path.join(NAS, inner, TWO))
    _lock(shut)
    st = _run(imp, ["Y2/All"])
    assert _tree("Imports") == ["Imports/All/note.txt"] and st["sources"] == ["Y2/All"], (st, _tree("Imports"))
    assert [x for x in st["errors"] if x.startswith(shut[3:]) and "a locked folder" in x], st
    # in the folder an import fills there's nobody to tell it afterwards
    _put("Imports/Takeout/Drive/c.txt", "c")
    _lock("Imports/Takeout")
    assert "Imports/Takeout is in a locked folder" in _refused(imp, "Imports") and "Imports/Google Drive/c.txt" not in _tree("Imports")


def test_a_folder_thats_left_out_of_onenas_stays_out_of_imports_too(imp, monkeypatch):
    """Nobody finds what's in there, and with the folder around it, it was copied to where everybody does."""
    from onenas import config
    monkeypatch.setattr(config, "EXCLUDE_FOLDERS", ["Y2/All/Old laptop", "Y2/All/Takeout", "Y2/All/Papers/Secret"])
    src = "Y2/All"
    for rel in ("note.txt", "Old laptop/Letters/a.txt", "Papers/b.txt", "Papers/Secret/c.txt", "Papers/Secret of the sea/d.txt"):
        _put(f"{src}/{rel}", rel)
    _link("../Papers/Secret/c.txt", f"{src}/Links/c.txt")
    _put(f"{src}/Takeout/Drive/e.txt", "an export, which can well be left out so that nothing is in OneNAS twice")
    st = _run(imp, [src])
    assert _tree("Imports") == ["Imports/All/Papers/Secret of the sea/d.txt", "Imports/All/Papers/b.txt", "Imports/All/note.txt", "Imports/Google Drive/e.txt"], (st, _tree("Imports"))
    told = dict(x.split(": ", 1) for x in st["errors"])
    assert set(told) == {"All/Old laptop", "All/Papers/Secret", "All/Links/c.txt"} and all("left out of OneNAS" in told[x] for x in ("All/Old laptop", "All/Papers/Secret")), st
    # chosen itself, or something in it, it's what is wanted
    st = _run(imp, [f"{src}/Old laptop/Letters", f"{src}/Papers/Secret"])
    assert st["imported"] == 2 and not st["errors"] and {"Imports/Letters/a.txt", "Imports/Secret/c.txt"} <= set(_tree("Imports")), (st, _tree("Imports"))


def test_a_folder_thats_turned_into_a_link_meanwhile_isnt_followed_either(imp, tmp_path):
    from onenas import importer
    (tmp_path / "a.txt").write_text("the key to everything")
    src = os.path.join(NAS, _unpack("Takeout", {"Drive/Deep/a.txt": "mine", "Drive/b.txt": "mine too"}))
    shut: set[str] = set()
    entries, close = importer._open(src, shut)
    shutil.rmtree(f"{src}/Drive/Deep")
    os.symlink(tmp_path, f"{src}/Drive/Deep")
    by = {os.path.basename(e.path): e for e in entries}
    with pytest.raises(OSError, match="a link to a file outside"):
        by["a.txt"].open()
    by["b.txt"].open().close()
    shut.add("Y2/Takeout/Drive")                    # nor is what's locked by then
    with pytest.raises(OSError, match="a locked folder"):
        by["b.txt"].open()
    close()


def test_an_export_that_waits_for_its_turn_is_looked_at_again(imp, tmp_path, monkeypatch):
    """The parts of a big one take hours, and they were only looked at when they were picked."""
    from onenas import importer
    with zipfile.ZipFile(tmp_path / "x.zip", "w") as z:
        z.writestr("Takeout/Drive/secret.txt", "not the NAS's")
    (tmp_path / "Takeout/Drive").mkdir(parents=True)
    (tmp_path / "Takeout/Drive/secret as well.txt").write_text("nor is this")
    one, two = _pack(ONE, {"Takeout/Drive/a.txt": "a"}), _pack("takeout-20261202T000000Z-001.zip", {"Takeout/Drive/b.txt": "b"})
    three, four = _unpack("Mine/Takeout", {"Drive/c.txt": "c"}), _unpack("Vault/Takeout", {"Drive/d.txt": "d"})
    real = importer._open

    def turn(full, *a):
        if full.endswith(ONE):
            os.unlink(os.path.join(NAS, two))
            os.symlink(tmp_path / "x.zip", os.path.join(NAS, two))
            shutil.rmtree(os.path.join(NAS, "Y2/Mine"))
            os.symlink(tmp_path, os.path.join(NAS, "Y2/Mine"))
            _lock("Y2/Vault")
        return real(full, *a)
    monkeypatch.setattr(importer, "_open", turn)
    st = _run(imp, [one, two, three, four])
    assert _tree("Imports") == ["Imports/Google Drive/a.txt"] and (st["state"], st["imported"], st["failed"]) == ("failed", 1, 3), (st, _tree("Imports"))
    told = dict(x.split(": can't be read: ") for x in st["errors"])
    assert "a link now" in told[two] and "a link now" in told[three] and "a locked folder" in told[four], told


def test_a_link_to_what_isnt_for_everybody_isnt_an_export(imp, monkeypatch):
    """By a link in Y2 that somebody made all of the NAS was imported, or what's in a private folder or a recycle bin."""
    from onenas import config
    monkeypatch.setattr(config, "EXCLUDE_FOLDERS", ["Y2/Left out"])
    monkeypatch.setattr(config, "HOMES_FOLDER", "Y2/Users")
    for rel in ("Y2/Users/Sam/Drive/a.txt", "Y2/#recycle/Drive/a.txt", "Y2/Left out/Drive/a.txt"):
        _put(rel, "not for everybody")
    _link(NAS, "Y2/all")
    assert "leads to all of the NAS" in _refused(imp, "Y2/all")
    for n, to in enumerate(("Y2/Users/Sam", "Y2/#recycle", "Y2/Left out/Drive")):
        _link(os.path.join(NAS, to), f"Y2/link {n}")
        assert f"leads to {to}, and what's in there isn't for everybody" in _refused(imp, f"Y2/link {n}")
    assert _tree("Imports") == []
    # by its own name the owner may, who sees all of them anyway
    assert _run(imp, ["Y2/Left out"])["imported"] == 1 and _tree("Imports") == ["Imports/Left out/Drive/a.txt"]


def test_a_link_to_what_an_import_passes_over_isnt_followed(imp):
    """Into the NAS's recycle bin, say. And one to an archive of the same folder made a copy of that in Imports, though it's imported by itself."""
    _put("Y2/All/x.txt", "mine")
    _put("Y2/All/#recycle/deleted.txt", "thrown away")
    os.rename(os.path.join(NAS, _pack(ONE, {"Takeout/Drive/a.txt": "a"})), os.path.join(NAS, "Y2/All", ONE))
    for name, to in (("latest.zip", ONE), (TWO, ONE), ("b.txt", "#recycle/deleted.txt"), ("y.txt", "x.txt")):
        _link(to, f"Y2/All/{name}")
    st = _run(imp, ["Y2/All"])
    assert _tree("Imports") == ["Imports/All/x.txt", "Imports/Google Drive/a.txt"] and st["duplicates"] == 1, (st, _tree("Imports"))
    assert sorted(x.split(": ")[0] for x in st["errors"]) == sorted(f"All/{n}" for n in ("latest.zip", TWO, "b.txt")), st
    assert all("a link to a file that isn't one of this export's" in x for x in st["errors"]), st


def _tar(name, *members):
    """An archive with these in it: (path, body), or (path, where it leads, kind) for a link."""
    with tarfile.open(os.path.join(NAS, "Y2", name), "w:gz") as t:
        for path, body, *kind in members:
            i = tarfile.TarInfo(path)
            i.mtime = int(AT.timestamp())
            if kind:
                i.type, i.linkname = kind[0], body
                t.addfile(i)
            else:
                i.size = len(body)
                t.addfile(i, io.BytesIO(body))
    return f"Y2/{name}"


def test_links_in_an_archive_are_told_or_are_the_file_they_lead_to(imp):
    """They were passed over, and nothing said so."""
    soft, hard = tarfile.SYMTYPE, tarfile.LNKTYPE
    src = _tar("takeout-20261201T000000Z-001.tgz", ("Takeout/Drive/a.txt", b"a file"), ("Takeout/Drive/In/b.txt", b"another"),
               ("Takeout/Drive/second name.txt", "Takeout/Drive/a.txt", hard), ("Takeout/Drive/In/beside.txt", "../a.txt", soft),
               ("Takeout/Drive/by way of.txt", "In/beside.txt", soft), ("Takeout/Drive/outside.txt", "/etc/hosts", soft),
               ("Takeout/Drive/up.txt", "../../../../etc/hosts", soft), ("Takeout/Drive/round.txt", "about.txt", soft),
               ("Takeout/Drive/about.txt", "round.txt", soft), ("Takeout/Drive/folder", "In", soft))
    st = _run(imp, [src])
    # the same file three times over: it's there once, under the name that comes first
    assert _tree("Imports") == ["Imports/Google Drive/In/b.txt", "Imports/Google Drive/a.txt"], (st, _tree("Imports"))
    assert (st["imported"], st["duplicates"], st["failed"]) == (2, 3, 5), st
    told = dict(x.split(": ", 1) for x in st["errors"])
    assert set(told) == {f"Takeout/Drive/{n}" for n in ("outside.txt", "up.txt", "round.txt", "about.txt", "folder")}, told
    assert all("it's a link, and what it leads to isn't a file in this archive" in x for x in told.values()), told
    # a link in a zip came along as a small file with nothing in it but where it leads
    with zipfile.ZipFile(os.path.join(NAS, "Y2/takeout-20261202T000000Z-001.zip"), "w") as z:
        z.writestr("Takeout/Drive/z/real.jpg", _jpeg())
        for name, to in (("z/other.jpg", "real.jpg"), ("z/away.jpg", "/etc/hosts")):
            i = zipfile.ZipInfo(f"Takeout/Drive/{name}")
            i.create_system, i.external_attr = 3, 0o120777 << 16
            z.writestr(i, to)
    st = _run(imp, ["Y2/takeout-20261202T000000Z-001.zip"])
    assert [p for p in _tree("Imports") if "/z/" in p] == ["Imports/Google Drive/z/real.jpg"] and (st["imported"], st["duplicates"], st["failed"]) == (1, 1, 1), (st, _tree("Imports"))


# ---------------------------------------------------------------- whose export it is
def test_the_word_icloud_in_a_name_doesnt_make_a_folder_apples(imp):
    """A note called "moving to icloud.txt" did: the papers beside it lost their folders, and the pictures went by their dates."""
    files = {"notes/moving to icloud.txt": "how to", "letters/bank.txt": "a letter", "pics/a.jpg": _jpeg((1, 2, 3), AT), "old iCloud things/b.txt": "b"}
    st = _run(imp, [_unpack("Papers", files)])
    assert _tree("Imports", "Photos") == sorted([*(f"Imports/Papers/{n}" for n in files if not n.endswith(".jpg")), "Photos/Imported/Import/2019/07/a.jpg"]), st
    # once it's read, nothing of it is copied: it's on the NAS as it is
    _rm("Imports", "Photos")
    _read()
    st = _run(imp, ["Y2/Papers"])
    assert st["imported"] == 0 and _tree("Imports", "Photos") == [], st


@pytest.mark.parametrize("kind, paths", [
    ("icloud", ["iCloud Photos/Photos/IMG_1.HEIC", "iCloud Photos/Photo Details.csv"]),
    ("icloud", ["iCloud Photos Part 1 of 3/Photos/IMG_1.HEIC"]),
    ("icloud", ["iCloud-Fotos Teil 2 von 3/Fotos/IMG_1.HEIC"]),
    ("icloud", ["iCloud Drive/House/deed.pdf", "iCloud Drive/moving to icloud.txt"]),
    ("icloud", ["My export/iCloud Photos Part 1 of 2/Photos/IMG_1.HEIC", "My export/iCloud Drive/a.txt", "My export/.DS_Store"]),
    ("icloud", ["Photos/IMG_1.HEIC", "Photo Details-2.csv"]),                   # Apple's own list says so, whatever the folders are called
    ("icloud", ["iCloud Notes/Trip/Trip.txt"]),
    ("google", ["Takeout/Drive/iCloud Photos/a.txt"]),
    ("other", ["Papers/iCloud things/a.txt", "Papers/letters/b.txt"]),
    ("other", ["Papers/moving to icloud.txt", "Papers/a.jpg"]),
    ("other", ["Moving to iCloud/a.txt"]),
    ("other", ["a.txt", "b.jpg"]),
    ("other", []),
])
def test_whose_export_it_is(kind, paths):
    from onenas import importer
    assert importer.kind_of(paths) == kind


@pytest.mark.parametrize("apples", ["iCloud Photos Part 1 of 1/Photos", "Photos"])
def test_only_apples_own_folder_loses_its_name(imp, apples):
    """Somebody had packed their own folders into one .zip with Apple's: "2023.pdf" and "2023 (2).pdf" lay side by side, and nobody could tell which was which."""
    own = {"Taxes/2023.txt": "taxes", "House/2023.txt": "house", "House/plans/roof.txt": "roof", "read me.txt": "me"}
    st = _run(imp, [_pack("all of it.zip", {**own, f"{apples}/IMG_1.jpg": _jpeg(), f"{apples}/Photo Details.csv": 'imgName,originalCreationDate\nIMG_1.jpg,"Thursday July 4,2019 12:00 PM GMT"\n',
                                            f"{apples}/more/a.txt": "a"})])
    its = apples.split("/", 1)[1] + "/" if "/" in apples else ""
    assert _tree("Imports", "Photos") == sorted([*(f"Imports/iCloud/{n}" for n in own), f"Imports/iCloud/{its}Photo Details.csv", f"Imports/iCloud/{its}more/a.txt",
                                                 "Photos/Imported/iCloud/2019/07/IMG_1.jpg"]), (st, _tree("Imports", "Photos"))


def test_a_takeout_under_another_name_is_a_takeout(imp):
    """Its Drive files went to "Imports/Google Moms export/Drive". """
    inside = {"Google Photos/Photos from 2019/IMG_1.jpg": _jpeg(), "Google Photos/Photos from 2019/IMG_1.jpg.json": _record(), "Drive/Taxes/2023.txt": "taxes", "Keep/a.txt": "note"}
    want = ["Imports/Google Drive/Taxes/2023.txt", "Imports/Google Keep/a.txt", f"{G}/2019/07/IMG_1.jpg"]
    st = _run(imp, [_unpack("Moms export", inside)])
    assert _tree("Imports", "Photos") == want and not st["errors"], (st, _tree("Imports", "Photos"))
    _rm("Imports", "Photos")
    st = _run(imp, [_pack("moms export.zip", {f"Moms export/{k}": v for k, v in inside.items()})])
    assert _tree("Imports", "Photos") == want, (st, _tree("Imports", "Photos"))
    # by Google's own page too, with no photos in it
    _rm("Imports", "Photos")
    st = _run(imp, [_unpack("Dads export", {"archive_browser.html": "<html>", "Drive/a.txt": "a", "Mail/All mail.mbox": "From "})])
    assert _tree("Imports", "Photos") == ["Imports/Google Drive/a.txt", "Imports/Google Mail/All mail.mbox"], (st, _tree("Imports", "Photos"))
    # but a folder of one's own that has a Google Photos in it among other things keeps its name
    _rm("Imports", "Photos")
    st = _run(imp, [_unpack("Backup", {"Google Photos/Photos from 2019/IMG_1.jpg": _jpeg(), "Letters/bank.txt": "a letter", "Drive/b.txt": "b"})])
    assert not [p for p in _tree("Imports") if p.startswith("Imports/Google Drive")] and any(p.endswith("/Letters/bank.txt") for p in _tree("Imports")), _tree("Imports")


def test_two_peoples_exports_in_one_archive_stay_apart_under_their_names(imp):
    """They went to "Imports/Google Dad/Takeout/Drive"."""
    st = _run(imp, [_pack("two people.zip", {"Dad/Takeout/Drive/Taxes/2023.txt": "dad's", "Mom/Takeout/Drive/Taxes/2023.txt": "mom's", "Mom/Takeout/Keep/a.txt": "note",
                                             "Dad/Takeout/Google Photos/Photos from 2019/IMG_1.jpg": _jpeg(), "Dad/Takeout/Google Photos/Photos from 2019/IMG_1.jpg.json": _record()})])
    assert _tree("Imports", "Photos") == ["Imports/Google Drive (Dad)/Taxes/2023.txt", "Imports/Google Drive (Mom)/Taxes/2023.txt",
                                          "Imports/Google Keep (Mom)/a.txt", f"{G}/2019/07/IMG_1.jpg"], (st, _tree("Imports", "Photos"))
    # an old Takeout in one of them is a file of theirs, and is known when it comes again
    _run(imp, [_pack("two more.zip", {"Dad/Takeout/Drive/old/Takeout/Drive/b.txt": "old", "Mom/Takeout/Drive/c.txt": "c"})])
    _read()
    st = _run(imp, [_pack("takeout-20270101T000000Z-001.zip", {"Takeout/Drive/again.txt": "old"})])
    assert (st["imported"], st["duplicates"]) == (0, 1), st


@pytest.mark.parametrize("one, two", [("Dad/Takeout", "Mom/Takeout"), ("takeout-20261201T000000Z-001/Takeout", "takeout-20261201T000000Z-002/Takeout")])
def test_what_an_older_onenas_filed_under_those_names_isnt_brought_again(imp, one, two):
    """Its "Imports/Google Dad/Takeout/Drive" looks like an export that's unpacked there, which doesn't count: a second copy of everything came."""
    files = {f"{one}/Drive/Taxes/2023.txt": "taxes", f"{one}/Keep/a.txt": "note", f"{two}/Drive/b.txt": "b"}
    for k, v in files.items():
        _put(f"Imports/Google {k}", v)
    _read()
    st = _run(imp, [_pack("all of it.zip", files)])
    assert (st["imported"], st["duplicates"]) == (0, 3) and len(_tree("Imports")) == 3, (st, _tree("Imports"))
    # one that isn't there any more, or was changed, is; and so is one in an export that really is unpacked in there
    os.unlink(os.path.join(NAS, f"Imports/Google {one}/Keep/a.txt"))
    _put(f"Imports/Google {two}/Drive/b.txt", "B")
    os.rename(os.path.join(NAS, f"Imports/Google {one}/Drive"), os.path.join(NAS, f"Imports/Google {one}/Drive of old"))
    _read()
    st = _run(imp, ["Y2/all of it.zip"])
    assert (st["imported"], st["duplicates"]) == (3, 0), (st, _tree("Imports"))


@pytest.mark.parametrize("one, two", [("takeout-20261201T000000Z-001/Takeout", "takeout-20261201T000000Z-002/Takeout"), ("Takeout", "Takeout 2"), ("My export/Takeout", "My export/Takeout 3")])
def test_the_parts_of_one_export_in_one_archive_are_one(imp, one, two):
    """Somebody had unpacked them side by side and packed that: the photo never got its date, which was in the other part, and Drive
    went to "Imports/Google Drive (Takeout 2)"."""
    st = _run(imp, [_pack("all of it.zip", {f"{one}/Google Photos/Photos from 2019/IMG_1.jpg": _jpeg(), f"{one}/Drive/a.txt": "a", f"{one}/archive_browser.html": "x", f"{one}/Google Photos/Trip/metadata.json": "{}",
                                            f"{two}/Google Photos/Photos from 2019/IMG_1.jpg.json": _record(), f"{two}/Drive/b.txt": "b", f"{two}/archive_browser.html": "x", f"{two}/Google Photos/Trip/metadata.json": "{}"})])
    assert _tree("Imports", "Photos") == ["Imports/Google Drive/a.txt", "Imports/Google Drive/b.txt", f"{G}/2019/07/IMG_1.jpg"] and _left() == [], (st, _tree("Imports", "Photos"))
    # two people's by those names have files of one path, and stay apart: each photo by its own record
    _rm("Imports", "Photos")
    spring = datetime(2018, 3, 5, 12)
    st = _run(imp, [_pack("two people.zip", {f"{top}/{k}": v for top, those in {
        one: {f"{YEAR[8:]}/IMG_1.jpg": _jpeg((1, 2, 3)), f"{YEAR[8:]}/IMG_1.jpg.json": _record(), "Drive/a.txt": "dad's"},
        two: {f"{YEAR[8:]}/IMG_1.jpg": _jpeg((3, 2, 1)), f"{YEAR[8:]}/IMG_1.jpg.json": _record(spring), "Drive/a.txt": "mom's"}}.items() for k, v in those.items()})])
    assert _tree("Photos") == [f"{G}/2018/03/IMG_1.jpg", f"{G}/2019/07/IMG_1.jpg"] and len(_tree("Imports")) == 2, (st, _tree("Imports", "Photos"))
    if "Z-001" not in one:          # (two of those with one moment in their names are one person's in any case)
        assert _tree("Imports") == {"Takeout": ["Imports/Google Drive (Takeout 2)/a.txt", "Imports/Google Drive/a.txt"],
                                    "My export/Takeout": ["Imports/Google Drive (My export 3)/a.txt", "Imports/Google Drive (My export)/a.txt"]}[one]


def test_a_folder_google_photos_in_drive_stays_as_it_was_organized(imp):
    """Its pictures went to Photos by their months, and the papers beside them stayed."""
    files = {"Google Photos/Trip/a.jpg": _jpeg((4, 5, 6), AT), "Google Photos/Trip/a.jpg.json": _record(), "Google Photos/Trip/notes.txt": "what they show",
             "Trip/b.jpg": _jpeg((7, 5, 6), AT)}
    want = sorted(f"Imports/Google Drive/{n}" for n in files)
    st = _run(imp, [_pack(ONE, {f"Takeout/Drive/{k}": v for k, v in files.items()})])
    assert _tree("Imports", "Photos") == want, (st, _tree("Imports", "Photos"))
    _rm("Imports", "Photos")
    st = _run(imp, [_unpack("Takeout", {f"Drive/{k}": v for k, v in files.items()})])
    assert _tree("Imports", "Photos") == want, (st, _tree("Imports", "Photos"))


@pytest.mark.parametrize("folder, album", [("Google Kuvat", "Kuvat vuodelta 2019"), ("Google Nuotraukos", "Nuotraukos iš 2019")])
def test_a_part_with_photos_and_no_records_in_a_language_onenas_doesnt_know(imp, folder, album):
    """It went to "Imports/Google Kuvat" as plain files, and Google's own lists beside the albums came along."""
    st = _run(imp, [_pack(TWO, {f"Takeout/{folder}/{album}/IMG_7.jpg": _jpeg((1, 2, 3), AT), f"Takeout/{folder}/print-subscriptions.json": "{}",
                                f"Takeout/{folder}/user-generated-memory-titles.json": "{}", "Takeout/Drive/2019/scan.jpg": _jpeg((3, 2, 1), AT)})])
    assert _tree("Imports", "Photos") == ["Imports/Google Drive/2019/scan.jpg", f"{G}/2019/07/IMG_7.jpg"], (st, _tree("Imports", "Photos"))
    assert "; 2 of Google's own records" in st["message"], st


def test_the_pictures_of_a_note_stay_beside_it(imp):
    """Apple's export has a folder for each note, with its text and its pictures. Those went to Photos, all called "Image.jpeg":
    once the export is deleted, nobody can tell which note one was in."""
    files = {"iCloud Notes/Trip to Rome/Trip to Rome.txt": "see the tickets", "iCloud Notes/Trip to Rome/Image.jpeg": _jpeg((1, 1, 1)),
             "iCloud Notes/Boiler/Boiler.txt": "the number on it", "iCloud Notes/Boiler/Image.jpeg": _jpeg((2, 2, 2)), "iCloud Notes/Boiler/Image (2).jpeg": _jpeg((3, 3, 3))}
    want = sorted(f"Imports/iCloud/{n.split('/', 1)[1]}" for n in files)
    st = _run(imp, [_pack("iCloud Notes.zip", files)])
    assert _tree("Imports", "Photos") == want, (st, _tree("Imports", "Photos"))
    # and where Apple calls it otherwise: a note is a folder with its text in it, called like that
    _rm("Imports", "Photos")
    st = _run(imp, [_pack("iCloud-Notizen.zip", {k.replace("iCloud Notes", "iCloud-Notizen"): v for k, v in files.items()})])
    assert _tree("Imports", "Photos") == want, (st, _tree("Imports", "Photos"))
    # the photos in iCloud Photos go by their months as before
    st = _run(imp, [_pack("iCloud Photos.zip", {"iCloud Photos/Photos/IMG_1.jpg": _jpeg((8, 8, 8), AT), "iCloud Photos/Photos/IMG_1.txt": "edited"})])
    assert "Photos/Imported/iCloud/2019/07/IMG_1.jpg" in _tree("Photos"), (st, _tree("Photos"))


@pytest.mark.parametrize("folder, text, note", [
    ("Photos", "P.txt", False), ("Photos", "Ph.txt", False), ("Photos", "Photos from Rome.txt", False), ("Photos", ".txt", False),
    ("Boiler 2", "Boiler.txt", True), ("Boiler (3)", "Boiler.txt", True), ("The number of the man who mended the boiler", "The number of the man who mended.txt", True)])
def test_a_text_that_lies_beside_photos_doesnt_make_them_a_notes(imp, folder, text, note):
    """The first letters of the folder's name were enough: one little text among the photos, and all of them went to Imports as plain files."""
    st = _run(imp, [_pack("iCloud-Export 1 von 1.zip", {f"iCloud-Export 1 von 1/{folder}/IMG_1.jpg": _jpeg((8, 8, 8), AT), f"iCloud-Export 1 von 1/{folder}/{text}": "my text"})])
    assert _tree("Photos") == ([] if note else ["Photos/Imported/iCloud/2019/07/IMG_1.jpg"]), (st, _tree("Photos", "Imports"))


# ---------------------------------------------------------------- the parts of an export, one after another
@pytest.mark.parametrize("scanned", [True, False], ids=["read since", "before a scan"])
def test_the_part_with_the_dates_puts_right_what_came_before_it(imp, scanned):
    """Google's record of a photo can be in another part. Imported one after another the photos stayed in the month of the
    download, with that date, and nothing said so."""
    pair = {"IMG_7.HEIC": b"a photo nothing can read", "IMG_7.MOV": b"and its clip"}         # one record for both
    st = _run(imp, [_pack(ONE, {f"{YEAR}/IMG_1.jpg": _jpeg(), f"{YEAR}/IMG_2.jpg": _jpeg((2, 2, 2)), f"{YEAR}/IMG_3.jpg": _jpeg((3, 3, 3), AT),
                                **{f"{YEAR}/{k}": v for k, v in pair.items()}})])
    names = ["IMG_1.jpg", "IMG_2.jpg", "IMG_7.HEIC", "IMG_7.MOV"]
    assert _tree("Photos") == sorted([f"{G}/2019/07/IMG_3.jpg", *(f"{G}/{NOW}/{n}" for n in names)]), _tree("Photos")
    assert st["message"].endswith("4 photos went to the month of the export, since nothing says when they were taken. If that's in another part of it, "
                                  "they go to their own month once you've imported that too"), st["message"]
    if scanned:
        _read()
    st = _run(imp, [_pack(TWO, {f"{YEAR}/{n}.json": _record(AT + timedelta(days=k)) for k, n in enumerate(["IMG_1.jpg", "IMG_2.jpg", "IMG_7.HEIC"])})])
    want = sorted(f"{G}/2019/07/{n}" for n in ("IMG_3.jpg", *names))
    assert (st["state"], st["imported"], st["dated"]) == ("done", 0, 4) and _tree("Photos") == want, (st, _tree("Photos"))
    assert "4 photos that were here without the date they were taken got it" in st["message"], st
    assert [_date(f"{G}/2019/07/{n}") for n in names] == [(AT + timedelta(days=k)).timestamp() for k in (0, 1, 2, 2)]
    assert _dirs("Photos") == ["Photos/Imported", G, f"{G}/2019", f"{G}/2019/07"], "the month of the download is empty now"
    assert not [r for r in _left() if r["dest"]], _left()
    # one row in History, and it can be undone. Then they stay where somebody wants them
    moves = imp.get("/api/moves").json()
    batch = {m["batch"] for m in moves}
    assert len(moves) == 4 and len(batch) == 1, moves
    assert imp.post(f"/api/moves/batch/{min(batch)}/undo").status_code == 200
    there = _tree("Photos")
    assert there == sorted([f"{G}/2019/07/IMG_3.jpg", *(f"{G}/{NOW}/{n}" for n in names)]), there
    _read()
    for again in ([f"Y2/{TWO}"], [f"Y2/{ONE}", f"Y2/{TWO}"]):
        st = _run(imp, again)
        assert _tree("Photos") == there and (st["imported"], st["dated"]) == (0, 0), (st, _tree("Photos"))


def test_the_part_with_the_dates_can_come_first(imp):
    """Its records were read, and forgotten when that import was done."""
    st = _run(imp, [_pack(TWO, {f"{YEAR}/IMG_1.jpg.json": _record(), f"{YEAR}/IMG_9.jpg": _jpeg((9, 9, 9)), f"{YEAR}/IMG_9.jpg.json": _record(),
                                "Takeout/Google Kuvat/2019/IMG_5.jpg.json": _record()})])
    assert st["state"] == "done" and [r["path"] for r in _left()] == ["Takeout/Google Kuvat/2019/IMG_5.jpg", f"{YEAR}/IMG_1.jpg"], _left()       # not the one that was with its photo
    st = _run(imp, [_pack(ONE, {f"{YEAR}/IMG_1.jpg": _jpeg(), "Takeout/Google Kuvat/2019/IMG_5.jpg": _jpeg((5, 5, 5))})])
    assert _tree("Photos", "Imports") == [f"{G}/2019/07/IMG_{n}.jpg" for n in (1, 5, 9)] and st["dated"] == 2, (st, _tree("Photos", "Imports"))
    # in another folder it's the same export: Google writes the moment it was made into the names of its parts
    _rm("Photos")
    os.makedirs(os.path.join(NAS, "Y2/Later"))
    os.rename(os.path.join(NAS, "Y2", ONE), os.path.join(NAS, "Y2/Later", ONE))
    st = _run(imp, [f"Y2/Later/{ONE}"])
    assert _tree("Photos") == [f"{G}/2019/07/IMG_{n}.jpg" for n in (1, 5)], (st, _tree("Photos"))


def test_all_the_parts_right_afterwards_bring_nothing_twice(imp):
    """Before a scan had met them, the photos of the first import came a second time, in their own month."""
    one, two = _pack(ONE, {f"{YEAR}/IMG_1.jpg": _jpeg(), "Takeout/Drive/a.txt": "a"}), _pack(TWO, {f"{YEAR}/IMG_1.jpg.json": _record()})
    _run(imp, [one])
    st = _run(imp, [one, two])
    assert (st["imported"], st["duplicates"], st["dated"]) == (0, 2, 1) and _tree("Photos") == [f"{G}/2019/07/IMG_1.jpg"], (st, _tree("Photos"))


@pytest.mark.parametrize("together", [True, False], ids=["both parts", "one after the other"])
@pytest.mark.parametrize("scanned", [True, False], ids=["read since", "before a scan"])
def test_an_export_that_was_asked_for_anew_puts_them_right_too(imp, together, scanned):
    """Google's links end after a week. With a new export, made on another day, the photos were "already on the NAS" in the
    month of the first one, for good: they were looked for under the month of the new one."""
    pics = {f"{YEAR}/IMG_{n}.jpg": _jpeg((n, n, n)) for n in range(1, 5)}
    first, anew = datetime(2026, 3, 1, 12), datetime(2026, 5, 20, 12)
    _run(imp, [_pack("takeout-20260301T110000Z-001.zip", pics, at=first)])
    was = f"{G}/2026/03"
    assert _tree("Photos") == [f"{was}/IMG_{n}.jpg" for n in range(1, 5)]
    if scanned:
        _read()
    # somebody has moved one of them since, and given another one its date
    _put("Y2/Album/x", "")
    os.rename(os.path.join(NAS, f"{was}/IMG_2.jpg"), os.path.join(NAS, "Y2/Album/IMG_2.jpg"))
    theirs = datetime(2026, 3, 9).timestamp()
    os.utime(os.path.join(NAS, f"{was}/IMG_3.jpg"), (theirs, theirs))
    if scanned:
        _read()
    parts = [_pack("takeout-20260520T100000Z-001.zip", pics, at=anew), _pack("takeout-20260520T100000Z-002.zip", {f"{k}.json": _record() for k in pics}, at=anew)]
    for some in ([parts] if together else [[p] for p in parts]):
        st = _run(imp, some)
        assert st["state"] == "done" and not st["errors"], st
    there = set(_tree("Photos", "Y2/Album"))
    assert {f"{G}/2019/07/IMG_1.jpg", f"{G}/2019/07/IMG_4.jpg", "Y2/Album/IMG_2.jpg", f"{was}/IMG_3.jpg"} <= there and _date(f"{was}/IMG_3.jpg") == theirs, there
    assert not {f"{was}/IMG_1.jpg", f"{was}/IMG_4.jpg"} & there, f"a second copy came: {there}"
    if scanned:         # the list knows the two that somebody has put elsewhere, or dated: neither comes again
        assert len(there) == 5, there


MADE = (datetime.now().replace(day=1) - timedelta(days=45)).replace(day=15, hour=12, minute=0, second=0, microsecond=0)        # when an export was made


def _older():
    """What's here was brought by an older OneNAS, a day after its export was made: that wrote down nothing about it."""
    from onenas import db, scanner
    with db.connect() as c:
        scanner.scan(c)
        c.execute("DELETE FROM import_left")
        c.execute("UPDATE items SET added_at = %s WHERE path ~ '^Photos/'", (MADE + timedelta(days=1),))


@pytest.mark.parametrize("together", [True, False], ids=["both parts", "one after the other"])
@pytest.mark.parametrize("read", [True, False], ids=["read", "not read yet"])
def test_photos_that_an_older_onenas_brought_are_put_right_by_a_new_export_too(imp, together, read):
    """That one wrote down nothing about them. They stayed in the month of the download for good, unless the very same download was at hand still."""
    from onenas import db, scanner
    pics = {f"{YEAR}/IMG_{n}.jpg": _jpeg((n, n, n)) for n in (1, 2, 3, 4, 5, 6, 9)}
    pics |= {f"{YEAR}/IMG_7.jpg": _jpeg((7, 7, 7), MADE - timedelta(days=3)), f"{YEAR}/IMG_8.HEIC": b"a photo nothing can read", f"{YEAR}/IMG_8.MOV": b"and its clip"}
    was, other = f"{G}/{MADE:%Y/%m}", f"{G}/{MADE - timedelta(days=60):%Y/%m}"
    _run(imp, [_pack("takeout-20260301T110000Z-001.zip", pics, at=MADE)])
    assert _tree("Photos") == sorted(f"{was}/{posixpath.basename(k)}" for k in pics)
    if read:
        _read()
    _older()
    # somebody has given one another name, put one in another month, given two another date, and had OneNAS put one there
    os.rename(os.path.join(NAS, f"{was}/IMG_2.jpg"), os.path.join(NAS, f"{was}/beach.jpg"))
    os.makedirs(os.path.join(NAS, other))
    os.rename(os.path.join(NAS, f"{was}/IMG_3.jpg"), os.path.join(NAS, f"{other}/IMG_3.jpg"))
    os.utime(os.path.join(NAS, f"{was}/IMG_4.jpg"), (datetime(2020, 1, 1).timestamp(),) * 2)
    os.utime(os.path.join(NAS, f"{was}/IMG_9.jpg"), ((MADE - timedelta(days=9)).timestamp(),) * 2)
    with db.connect() as c:
        c.execute("INSERT INTO moves (from_path, to_path) VALUES ('Y2/IMG_5.jpg', %s)", (f"{was}/IMG_5.jpg",))
        scanner.scan(c)
    if read:
        _read()
    kept = {p: _date(p) for p in (f"{was}/beach.jpg", f"{other}/IMG_3.jpg", f"{was}/IMG_4.jpg", f"{was}/IMG_5.jpg", f"{was}/IMG_7.jpg", f"{was}/IMG_9.jpg")}
    records = {f"{k}.json": _record() for k in pics if not k.endswith(".MOV")}
    parts = [_pack("takeout-20260520T100000Z-001.zip", pics, at=datetime.now()), _pack("takeout-20260520T100000Z-002.zip", records, at=datetime.now())]
    for some in ([parts] if together else [[p] for p in parts]):
        st = _run(imp, some)
        assert st["state"] == "done" and not st["errors"], st
    there = _tree("Photos")
    right = [f"{G}/2019/07/{n}" for n in ("IMG_1.jpg", "IMG_6.jpg", "IMG_8.HEIC", "IMG_8.MOV")]
    assert set(right) <= set(there) and {p: _date(p) for p in kept if p in there} == kept and st["dated"] >= 4, (st, there)
    assert not [p for p in there if p.startswith(was) and p not in kept], f"left behind, or here twice: {there}"
    if read:            # the list knows the others by what's in them
        assert there == sorted([*right, *kept]), there
    # undone in History, they stay where somebody wants them
    batch, = {m["batch"] for m in imp.get("/api/moves").json() if m["batch"]}
    assert imp.post(f"/api/moves/batch/{batch}/undo").status_code == 200
    _read()
    back = _tree("Photos")
    assert f"{was}/IMG_1.jpg" in back
    st = _run(imp, parts)
    assert (st["imported"], st["dated"]) == (0, 0) and _tree("Photos") == back, (st, _tree("Photos"))


@pytest.mark.parametrize("read", [True, False], ids=["read", "not read yet"])
@pytest.mark.parametrize("older, days", [(False, 70), (False, -70), (True, 70), (True, 1)], ids=["later", "earlier", "an older OneNAS's, later", "an older OneNAS's, earlier that month"])
def test_a_photo_thats_in_two_peoples_exports_doesnt_go_to_and_fro(imp, read, older, days):
    """Each has a record of it, with a date of its own. It has gone by the first one's, and was never without."""
    from onenas import db, scanner
    dads, there = MADE - timedelta(days=100), f"{G}/{MADE - timedelta(days=100):%Y/%m}/IMG_1.jpg"
    both = [_pack(f"takeout-2026120{n}T000000Z-001.zip", {f"{YEAR}/IMG_1.jpg": _jpeg(), f"{YEAR}/IMG_1.jpg.json": _record(when)}, at=MADE)
            for n, when in enumerate((dads, dads + timedelta(days=days) if days != 1 else dads - timedelta(hours=3)))]
    for n, src in enumerate((*both, *both)):
        st = _run(imp, [src])
        assert _tree("Photos") == [there] and _date(there) == dads.timestamp() and (st["imported"], st["dated"]) == (1 - bool(n), 1 - bool(n)), (n, st, _tree("Photos"))
        with db.connect() as c:
            scanner.scan(c)
        if read:
            _read()
        if older:
            _older()


def test_what_belongs_to_the_next_export_of_that_name_isnt_taken_for_this_ones(imp):
    """A Mac unpacks everybody's export into a folder called Takeout. The next one in there can be somebody else's, with photos of the same names."""
    year, other = "Google Photos/Photos from 2019", datetime(2015, 2, 3, 12)
    _run(imp, [_unpack("Takeout", {f"{year}/IMG_1.jpg": _jpeg(), f"{year}/IMG_2.jpg.json": _record(other), f"{year}/IMG_4.jpg.json": _record(other)})])      # Ann's
    assert _tree("Photos") == [f"{G}/{NOW}/IMG_1.jpg"]
    _rm("Y2/Takeout")
    st = _run(imp, [_unpack("Takeout", {f"{year}/IMG_1.jpg": _jpeg((1, 1, 1)), f"{year}/IMG_1.jpg.json": _record(other),               # and Ben's
                                        f"{year}/IMG_2.jpg": _jpeg((2, 2, 2), AT)})])
    # Ann's photo keeps its place: the record is of Ben's. And his says itself when it was taken, which goes before a record of Ann's
    assert _tree("Photos") == sorted([f"{G}/{NOW}/IMG_1.jpg", f"{G}/2015/02/IMG_1.jpg", f"{G}/2019/07/IMG_2.jpg"]), (st, _tree("Photos"))
    # it is her own part that comes next all the same: then both are put right
    _rm("Y2/Takeout")
    st = _run(imp, [_unpack("Takeout", {f"{year}/IMG_1.jpg.json": _record(), f"{year}/IMG_4.jpg": _jpeg((4, 4, 4))})])
    assert _tree("Photos") == sorted([f"{G}/2019/07/IMG_1.jpg", f"{G}/2015/02/IMG_1.jpg", f"{G}/2015/02/IMG_4.jpg", f"{G}/2019/07/IMG_2.jpg"]), (st, _tree("Photos"))


@pytest.mark.parametrize("first", ["the photo", "its clip"])
def test_the_two_halves_of_a_live_photo_in_two_parts(imp, first):
    """They have one record, the photo's. The clip that came with it went by it, and then it counted as used: the photo, in the
    other part, stayed in the month of the download, apart from its clip."""
    photo = _pack(ONE, {f"{YEAR}/IMG_7.HEIC": b"a photo nothing can read"})
    clip = _pack(TWO, {f"{YEAR}/IMG_7.MOV": b"its clip", f"{YEAR}/IMG_7.HEIC.json": _record()})
    for part in (photo, clip) if first == "the photo" else (clip, photo):
        st = _run(imp, [part])
    assert _tree("Photos") == [f"{G}/2019/07/IMG_7.HEIC", f"{G}/2019/07/IMG_7.MOV"], (st, _tree("Photos"))
    # the record was with the photo, and the clip comes by itself: with the photo's part once more it's put right
    _rm("Photos")
    photo, clip = _pack("takeout-20261202T000000Z-001.zip", {f"{YEAR}/IMG_8.HEIC": b"another one", f"{YEAR}/IMG_8.HEIC.json": _record()}), \
        _pack("takeout-20261202T000000Z-002.zip", {f"{YEAR}/IMG_8.MOV": b"the other one's clip"})
    for part in (photo, clip, photo):
        st = _run(imp, [part])
    assert _tree("Photos") == [f"{G}/2019/07/IMG_8.HEIC", f"{G}/2019/07/IMG_8.MOV"] and st["dated"] == 1, (st, _tree("Photos"))


def test_a_photo_thats_in_an_album_too_is_put_right_by_that_ones_record(imp):
    """Google gives a photo once more for each album it's in. The next part's came as a second copy, in the right month, and the first
    stayed in the month of the download."""
    trip = "Takeout/Google Photos/Trip"
    _run(imp, [_pack(ONE, {f"{YEAR}/IMG_1.jpg": _jpeg(), f"{trip}/IMG_2.jpg": _jpeg((2, 2, 2)), f"{YEAR}/IMG_2.jpg": _jpeg((2, 2, 2))})])
    assert _tree("Photos") == [f"{G}/{NOW}/IMG_{n}.jpg" for n in (1, 2)]
    st = _run(imp, [_pack(TWO, {f"{trip}/IMG_1.jpg": _jpeg(), f"{trip}/IMG_1.jpg.json": _record(), f"{trip}/IMG_2.jpg.json": _record()})])
    assert _tree("Photos") == [f"{G}/2019/07/IMG_{n}.jpg" for n in (1, 2)] and (st["imported"], st["dated"]) == (0, 2), (st, _tree("Photos"))
    # nothing is written down about where they were: the next one of that name can get that place
    assert not [r for r in _left() if r["dest"]], _left()


def test_one_that_couldnt_go_yet_is_tried_again(imp):
    """The list still had something by the name it would get, and then it was never tried again."""
    was = _put(f"{G}/2019/07/IMG_1.jpg", _jpeg((7, 7, 7)))
    _read()
    _run(imp, [_pack(ONE, {f"{YEAR}/IMG_1.jpg": _jpeg()})])
    os.unlink(was)
    two = _pack(TWO, {f"{YEAR}/IMG_1.jpg.json": _record()})
    _run(imp, [two])
    assert _tree("Photos") == [f"{G}/{NOW}/IMG_1.jpg"], _tree("Photos")
    _read()
    st = _run(imp, [two])
    assert _tree("Photos") == [f"{G}/2019/07/IMG_1.jpg"] and st["dated"] == 1, (st, _tree("Photos"))


def test_a_name_that_isnt_text(imp):
    """From an old computer. A photo's ended the whole import, "surrogates not allowed", and a record's did since they're kept."""
    names = {f"{YEAR}/Caf\xe9 1.jpg": _jpeg(), f"{YEAR}/Caf\xe9 1.jpg.json": _record().encode(), f"{YEAR}/Caf\xe9 2.jpg.json": _record().encode(),
             "Takeout/Drive/caf\xe9/men\xfa.txt": b"soup"}
    with tarfile.open(os.path.join(NAS, "Y2", ONE.replace(".zip", ".tgz")), "w:gz", encoding="latin-1", format=tarfile.GNU_FORMAT) as t:
        for path, body in names.items():
            i = tarfile.TarInfo(path)
            i.size, i.mtime = len(body), int(AT.timestamp())
            t.addfile(i, io.BytesIO(body))
    st = _run(imp, ["Y2/" + ONE.replace(".zip", ".tgz")])
    assert (st["state"], st["imported"], st["failed"]) == ("done", 2, 0), st
    assert _tree("Imports", "Photos") == ["Imports/Google Drive/café/menú.txt", f"{G}/2019/07/Café 1.jpg"], _tree("Imports", "Photos")
    assert [r["path"] for r in _left()] == [f"{YEAR}/Café 2.jpg"]
    _read()                                                         # and the list takes them
    # in a folder, where the disk takes such a name
    drive = os.path.join(NAS, _unpack("Takeout", {"Drive/a.txt": "a"}), "Drive")
    with contextlib.suppress(OSError):
        with open(os.fsencode(drive) + b"/na\xefve.txt", "w") as f:
            f.write("b")
        st = _run(imp, ["Y2/Takeout"])
        assert st["imported"] == 2 and "Imports/Google Drive/naïve.txt" in _tree("Imports"), (st, _tree("Imports"))


def test_apples_list_in_a_later_part_puts_them_right(imp):
    details = lambda *rows: "imgName,fileChecksum,favorite,hidden,deleted,originalCreationDate,viewCount,importDate\n" + "".join(
        f'{n},x,no,no,no,"{at:%A %B %d,%Y %I:%M %p} GMT",1,"{at:%A %B %d,%Y %I:%M %p} GMT"\n' for n, at in rows)
    apples, noon = "Photos/Imported/iCloud", datetime(2019, 7, 4, 12)
    _run(imp, [_pack("iCloud Photos Part 1 of 2.zip", {f"iCloud Photos Part 1 of 2/Photos/IMG_{n}.PNG": _jpeg((n, n, n)) for n in (1, 2)})])
    assert _tree("Photos") == [f"{apples}/{NOW}/IMG_{n}.PNG" for n in (1, 2)], _tree("Photos")
    # two of a name are nobody's date: names come round again on an iPhone
    st = _run(imp, [_pack("iCloud Photos Part 2 of 2.zip", {"iCloud Photos Part 2 of 2/Photos/Photo Details.csv":
                                                            details(("IMG_1.PNG", noon), ("IMG_2.PNG", noon), ("IMG_2.PNG", datetime(2016, 1, 1, 12)))})])
    assert _tree("Photos") == [f"{apples}/2019/07/IMG_1.PNG", f"{apples}/{NOW}/IMG_2.PNG"] and st["dated"] == 1, (st, _tree("Photos"))


def test_the_records_are_kept_when_an_import_is_stopped_or_fails(imp, monkeypatch):
    from onenas import db, importer
    with db.connect() as c:
        c.execute("INSERT INTO import_left (export, path, taken, at) VALUES ('takeout-old', 'x.jpg', 1, now() - interval '13 months')")
    one, two = _pack(ONE, {f"{YEAR}/IMG_1.jpg": _jpeg()}), _pack(TWO, {f"{YEAR}/IMG_1.jpg.json": _record(), "Takeout/Drive/a.txt": "a"})
    free = shutil.disk_usage(NAS)
    monkeypatch.setattr(importer.shutil, "disk_usage", lambda p: free._replace(free=1000))
    st = _run(imp, [two])
    assert st["state"] == "failed" and "GB free" in st["message"], st
    monkeypatch.undo()
    assert [(r["export"], r["path"]) for r in _left()] == [("takeout-20261201T000000Z", f"{YEAR}/IMG_1.jpg")], "and what's older than a year is gone"
    st = _run(imp, [one])
    assert _tree("Photos") == [f"{G}/2019/07/IMG_1.jpg"], (st, _tree("Photos"))


def test_a_folder_that_gets_locked_is_forgotten_there_too(imp):
    _run(imp, [_pack(ONE, {f"{YEAR}/IMG_1.jpg": _jpeg()}), _unpack("Mine/Takeout", {"Google Photos/Photos from 2019/IMG_5.jpg.json": _record()})])
    assert {r["export"] for r in _left()} == {"takeout-20261201T000000Z", "Y2/Mine/Takeout"}
    for folder in ("Photos/Imported", "Y2/Mine"):
        assert imp.post("/api/locked", json={"path": folder, "password": TEST_PASSWORD}).status_code == 200
    assert _left() == []
    st = _run(imp, [_pack(TWO, {f"{YEAR}/IMG_1.jpg.json": _record()})])
    assert _tree("Photos") == [f"{G}/{NOW}/IMG_1.jpg"] and st["dated"] == 0, "nothing in a locked folder is moved"
    # and when it was locked in the middle of that import: what came after was written down again. Nor does one go into a locked folder
    for shut, name in (("Photos/Imported", "IMG_7"), (f"{G}/2019", "IMG_8")):
        _lock()
        _run(imp, [_pack("takeout-20261203T000000Z-001.zip", {f"{YEAR}/{name}.jpg": _jpeg((7, 7, 7)) + name.encode()})])
        _lock(shut)
        st = _run(imp, [_pack("takeout-20261203T000000Z-002.zip", {f"{YEAR}/{name}.jpg.json": _record()})])
        assert f"{G}/{NOW}/{name}.jpg" in _tree("Photos") and st["dated"] == 0, (st, _tree("Photos"))
    # also when it's the export itself that's locked
    _run(imp, [_unpack("Theirs/Takeout", {"Google Photos/Photos from 2019/IMG_6.jpg.json": _record()})])
    assert [r["export"] for r in _left() if r["export"].startswith("Y2/")] == ["Y2/Theirs/Takeout"]
    assert imp.post("/api/locked", json={"path": "Y2/Theirs/Takeout", "password": TEST_PASSWORD}).status_code == 200
    assert not [r for r in _left() if r["export"].startswith("Y2/")], _left()


# ---------------------------------------------------------------- when a video was taken
@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="no ffmpeg here")
def test_a_video_from_a_camera_that_knows_no_zone(imp, monkeypatch, tmp_path):
    """It writes the time on its clock into the video and calls that UTC. One from the last evening of the month went to the
    month before or after, hours off, while OneNAS reads the same video rightly where it lies."""
    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    try:
        ended = datetime(2024, 8, 1, 1, 30, 1)
        clip = tmp_path / "MVI_1.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=16x16:d=0.2", "-metadata", "creation_time=2024-08-01T01:30:00.000000Z", "-y", str(clip)],
                       check=True, timeout=60)
        st = _run(imp, [_pack(ONE, {f"{YEAR}/MVI_1.mp4": clip.read_bytes()}, at=ended)])
        assert _tree("Photos") == [f"{G}/2024/08/MVI_1.mp4"], (st, _tree("Photos"))
        assert datetime.fromtimestamp(_date(f"{G}/2024/08/MVI_1.mp4")) == datetime(2024, 8, 1, 1, 30)
        # a phone's is in UTC, and its file is from that moment: the evening before
        _rm("Photos")
        st = _run(imp, [_pack(TWO, {f"{YEAR}/VID_1.mp4": clip.read_bytes()}, at=datetime(2024, 7, 31, 21, 30, 1))])
        assert _tree("Photos") == [f"{G}/2024/07/VID_1.mp4"], (st, _tree("Photos"))
    finally:
        monkeypatch.undo()
        time.tzset()


# ---------------------------------------------------------------- the folders it fills
def test_no_empty_month_is_left_for_what_is_here_already(imp):
    pic = _jpeg((9, 9, 9), AT)
    _put("Y2/Pictures/a.jpg", pic)
    _read()
    one = _pack(ONE, {f"{YEAR}/a.jpg": pic, f"{YEAR}/a.jpg.json": _record()})
    st = _run(imp, [one])
    assert st["duplicates"] == 1 and not os.path.exists(os.path.join(NAS, "Photos")), _dirs("Photos")
    # one that was there stays, and so does what has something in it
    os.makedirs(os.path.join(NAS, f"{G}/2019/07"))
    st = _run(imp, [one, _pack(TWO, {f"{YEAR}/b.jpg": _jpeg(), f"{YEAR}/b.jpg.json": _record(datetime(2018, 1, 2)), "Takeout/Drive/Empty/a copy.jpg": pic})])
    assert _dirs("Photos") == ["Photos/Imported", G, f"{G}/2018", f"{G}/2018/01", f"{G}/2019", f"{G}/2019/07"] and _dirs("Imports") == [], (st, _dirs("Photos", "Imports"))


def test_the_folders_an_import_fills_arent_an_export(imp):
    """Picked before they were read, all that's in them came once more, in Imports/Imports."""
    _run(imp, [_pack(ONE, {"Takeout/Drive/a.txt": "mine", f"{YEAR}/a.jpg": _jpeg(), "Takeout/Drive/old/Takeout/Drive/b.txt": "old"})])
    before = _tree("Imports", "Photos")
    for rel in ("Imports", "Photos/Imported", "Imports/Google Drive", G):
        assert "there's no export in it" in _refused(imp, rel) and _tree("Imports", "Photos") == before
    st = _run(imp, ["Photos"])                              # nor with the folder they're in
    assert _tree("Imports", "Photos") == before, st
    # an export that somebody has put in there is one: whether it's packed, or unpacked
    _put("Imports/Takeout/Drive/c.txt", "c")
    _put("Imports/iCloud Drive Part 1 of 1/iCloud Drive/d.txt", "d")
    os.rename(os.path.join(NAS, _pack(TWO, {"Takeout/Drive/e.txt": "e"})), os.path.join(NAS, "Imports", TWO))
    st = _run(imp, ["Imports"])
    assert set(_tree("Imports", "Photos")) - set(before) == {"Imports/Takeout/Drive/c.txt", "Imports/iCloud Drive Part 1 of 1/iCloud Drive/d.txt", f"Imports/{TWO}",
                                                            "Imports/Google Drive/c.txt", "Imports/iCloud Drive/d.txt", "Imports/Google Drive/e.txt"}, (st, _tree("Imports"))
    # and an old Takeout that came along with somebody's Drive, when it's that one that's asked for
    st = _run(imp, ["Imports/Google Drive/old/Takeout"])
    assert (st["imported"], st["duplicates"]) in ((1, 0), (0, 1)) and st["state"] == "done", st


def test_what_was_being_unpacked_when_onenas_restarted_goes_without_another_import(imp):
    """It stayed under its hidden name, as big as the film it was going to be, until somebody started another import."""
    from onenas import db, importer
    left = [_put(f"{G}/2018/03/.onenas-import", b"x" * 5000), _put("Imports/Google Drive/Films/.onenas-import", b"x" * 5000)]
    mine = _put("Y2/Drafts/.onenas-import", "not in a folder that an import fills")
    with db.connect() as c:
        db.set_state(c, "import_status", json.dumps({**importer._begun(["Y2/x.zip"]), "total": 9}))
    assert imp.get("/api/import").json()["status"]["state"] == "failed"
    end = time.time() + 20
    while any(map(os.path.exists, left)) and time.time() < end:
        time.sleep(0.05)
    assert not any(map(os.path.exists, left)) and os.path.exists(mine)
    assert importer._lock.acquire(timeout=5)
    importer._lock.release()


def test_a_full_disk_doesnt_keep_onenas_from_starting(imp, monkeypatch):
    """An import can have filled it, and then nothing can be written down about it either. What it was unpacking goes all the
    same: that may be what makes room again."""
    from onenas import api, db, importer
    left = _put(f"{G}/2018/03/.onenas-import", b"x" * 5000)
    with db.connect() as c:
        db.set_state(c, "import_status", json.dumps(importer._begun(["Y2/x.zip"])))

    def full(*a):
        raise OSError("could not extend file: No space left on device")
    with monkeypatch.context() as m:
        m.setattr(db, "set_state", full)
        importer.at_start()
        end = time.time() + 20
        while os.path.exists(left) and time.time() < end:
            time.sleep(0.05)
    assert not os.path.exists(left) and "importer.at_start()" in inspect.getsource(api.lifespan)
    assert importer._lock.acquire(timeout=5)
    importer._lock.release()
    # and the page says so as soon as there's room
    assert imp.get("/api/import").json()["status"]["state"] == "failed"


def test_an_import_doesnt_wait_for_that(imp, monkeypatch):
    """Looking through everything that was ever imported takes a while. Who starts the import again meanwhile isn't told that one is running."""
    from onenas import db, importer
    walks, real = [], os.walk

    def slow(top, *a, **k):
        walks.append(top)
        for n in range(200):                     # as if there were two hundred folders of a tenth of a second
            time.sleep(0.1)
            yield top, [], []
    with db.connect() as c:
        db.set_state(c, "import_status", json.dumps(importer._begun(["Y2/x.zip"])))
    monkeypatch.setattr(importer.os, "walk", slow)
    assert imp.get("/api/import").json()["status"]["state"] == "failed"
    end = time.time() + 5
    while not walks and time.time() < end:
        time.sleep(0.02)
    assert walks, "it isn't looked for"
    threading.Timer(0.5, lambda: monkeypatch.setattr(importer.os, "walk", real)).start()
    st = _run(imp, [_pack(ONE, {"Takeout/Drive/a.txt": "a"})])
    assert st["state"] == "done" and st["imported"] == 1, st


# ---------------------------------------------------------------- what's on the NAS already
@pytest.mark.parametrize("known", [True, False], ids=["read", "not read yet"])
def test_a_file_that_was_moved_over_the_network_isnt_brought_again(imp, known):
    """In the Finder, since the last scan. The list had it at its old place, where it wasn't any more."""
    from onenas import db, scanner
    files = {"Takeout/Drive/Taxes/2023.txt": "taxes 2023", "Takeout/Drive/a.txt": "stays", f"{YEAR}/IMG_1.jpg": _jpeg(taken=AT), f"{YEAR}/IMG_2.jpg": _jpeg((2, 2, 2))}
    one = _pack(ONE, files)
    _run(imp, [one])
    if known:
        _read()
    else:
        with db.connect() as c:
            scanner.scan(c)
            assert c.execute("SELECT count(*) AS n FROM items WHERE hash IS NULL AND path ~ '^(Imports|Photos)/'").fetchone()["n"] == 4
    os.makedirs(os.path.join(NAS, "Y2/Papers"))
    for was, now in (("Imports/Google Drive/Taxes/2023.txt", "Y2/Papers/taxes of 2023.txt"), (f"{G}/2019/07/IMG_1.jpg", "Y2/Papers/beach.jpg"), (f"{G}/{NOW}/IMG_2.jpg", "Y2/Papers/sea.jpg")):
        os.rename(os.path.join(NAS, was), os.path.join(NAS, now))
    there = _tree("Imports", "Photos", "Y2/Papers")
    st = _run(imp, [one])
    assert (st["imported"], st["duplicates"]) == (0, 4) and _tree("Imports", "Photos", "Y2/Papers") == there, (st, _tree("Imports", "Photos", "Y2/Papers"))


def test_one_thats_gone_or_was_changed_since_is_brought_again(imp):
    """Another file of its size and date isn't that file, and a copy in a locked folder, or in the export itself, doesn't count either."""
    one = _pack(ONE, {"Takeout/Drive/a.txt": "the first one", "Takeout/Drive/b.txt": "number two", "Takeout/Drive/c.txt": "the third"})
    _run(imp, [one])
    _read()
    drive = os.path.join(NAS, "Imports/Google Drive")
    at = os.path.getmtime(f"{drive}/a.txt")
    os.unlink(f"{drive}/a.txt")
    other = _put("Y2/Papers/a.txt", "the other one")                       # as long, and of the same moment
    os.utime(other, (at, at))
    os.makedirs(os.path.join(NAS, "Y2/Vault"))
    os.rename(f"{drive}/b.txt", os.path.join(NAS, "Y2/Vault/b.txt"))
    _lock("Y2/Vault")
    os.makedirs(os.path.join(NAS, "Y2/Takeout/Drive"))
    os.rename(f"{drive}/c.txt", os.path.join(NAS, "Y2/Takeout/Drive/c.txt"))
    st = _run(imp, [one])
    assert st["imported"] == 3 and _tree("Imports") == [f"Imports/Google Drive/{n}.txt" for n in "abc"], (st, _tree("Imports"))


def test_pictures_of_one_size_arent_all_compared(imp, monkeypatch):
    """A camera's raw pictures can all be of one size. While the worker hasn't read them yet, each in an export would be compared with every one of them."""
    from onenas import db, importer, scanner
    many, looked, real = 40, [], importer._alike
    raw = lambda n: f"{n:04}".encode() * 500
    for n in range(many):
        os.utime(_put(f"Y2/Raw/DSC_{n:04}.ARW", raw(n)), ((AT + timedelta(minutes=n)).timestamp(),) * 2)
    with db.connect() as c:
        scanner.scan(c)
    monkeypatch.setattr(importer, "_alike", lambda a, b: looked.append(b) or real(a, b))
    st = _run(imp, [_pack(ONE, {f"Takeout/Drive/DSC_{n:04}.ARW": raw(n) for n in range(many)}, at=datetime(2026, 1, 1))])
    assert (st["imported"], st["duplicates"]) == (0, many) and len(looked) <= many * 2, (st, len(looked))
