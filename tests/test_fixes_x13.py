"""Faults noted in passing by the ones who fixed the others: in importing a Google or Apple export (importer.py) and
in asking for a drive's self-test (health.py, health.sh). Each test failed before its fix."""
import json
import os
import shutil
import time
import zipfile
from datetime import datetime

import pytest

from conftest import client, reset_db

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
    # an old Takeout kept in there makes the whole export count as Google's, and is somebody's own all the same
    assert importer.target(f"{part}/iCloud Drive/old/Takeout/Google Photos/y.json", "google", None)
    assert importer.target("Downloads/Takeout 2/Google Fotos/Fotos von 2019/metadata.json", "google", None) is None


def test_a_hidden_folder_in_somebodys_unpacked_drive_comes_along(imp):
    """In the archive it did (its .json files aside); of the same export unpacked it was left out without a word."""
    c = imp
    st = _run(c, [_unpack("Takeout", {"Drive/vault/note.md": "a", "Drive/vault/.obsidian/app.json": "{}", "Drive/vault/.obsidian/plugins/x/main.js": "b",
                                      "Drive/vault/@eaDir/note.md/thumb.jpg": "the NAS's own", ".Trash-1000/files/old.txt": "deleted"}),
                  _unpack("iCloud Drive", {".git/config": "c", "a.txt": "d"})])
    assert st["state"] == "done" and not st["errors"], st
    assert _tree("Photos", "Imports") == ["Imports/Google Drive/vault/.obsidian/app.json", "Imports/Google Drive/vault/.obsidian/plugins/x/main.js",
                                          "Imports/Google Drive/vault/note.md", "Imports/iCloud Drive/.git/config", "Imports/iCloud Drive/a.txt"]
