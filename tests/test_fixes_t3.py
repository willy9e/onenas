"""Names taken to the letter: a folder or file whose name ends with a space (or holds a backslash) is the one
that's opened, renamed, moved, trashed, shared or locked, and never its neighbour with the tidier name. What a
person types is still tidied (organize.safe_rel and what calls it).
And numbers that aren't handed out twice when a backup is put back, or a restore undone (backup/backup.sh)."""
import io
import json
import os
import shutil
import subprocess
import time
from urllib.parse import urlsplit

import pytest

from conftest import ROOT, TEST_PASSWORD, client, reset_db

OTHER = "Another-Strong-Pass-88"


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    """Signed in as the owner, with a NAS folder of its own: its top and its Trash are nobody else's."""
    reset_db()
    t = client(addons=())
    from onenas import config
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    return t


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _file(rel, body=None, **cols):
    """A file on disk and in the index, read already, with its own path in it unless told otherwise. Its id."""
    from onenas import db, extract, scanner
    body = rel.encode() if body is None else body
    os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
    with open(_full(rel), "wb") as f:
        f.write(body)
    with db.connect() as c:
        i = scanner.index_one(c, rel)
        cols = {"status": "done", "hash": extract.file_hash(_full(rel), len(body)), **cols}
        c.execute(f"UPDATE items SET {', '.join(k + ' = %s' for k in cols)} WHERE id = %s", [*cols.values(), i])
    return i


def _said(rel):
    """What the file at this path says: where it was made, whatever it's called now."""
    with open(_full(rel), "rb") as f:
        return f.read().decode()


def _path(i):
    from onenas import db
    with db.connect() as c:
        return c.execute("SELECT path FROM items WHERE id = %s", (i,)).fetchone()["path"]


def _names(cl, folder):
    """A folder as Browse opens it: its path, its folders and its files."""
    r = cl.get("/api/browse", params={"path": folder})
    assert r.status_code == 200, (folder, r.text)
    d = r.json()
    return d["path"], [f["name"] for f in d["folders"]], [f["name"] for f in d["files"]]


def _ok(r):
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- Browse and the Trash
# the space bar's; the one that doesn't break, which a Mac types with the Option key held; and the full-width one
@pytest.mark.parametrize("end", [" ", "\u00a0", "\u3000"], ids=["space", "no-break", "full-width"])
def test_a_name_that_ends_with_a_space_isnt_its_neighbours(cl, end):
    old, note = f"T3/Old{end}", f"T3/note{end}"
    a, b = _file(f"{old}/a.txt"), _file("T3/Old/b.txt")
    mine, neighbour = _file(note), _file("T3/note")
    assert _names(cl, old) == (old, [], ["a.txt"]) and _names(cl, "T3/Old") == ("T3/Old", [], ["b.txt"])

    # the Trash takes the folder that was meant, and gives it back under the name it had
    assert _ok(cl.post("/api/fs/trash", json={"folders": [old]})) == {"trashed": 1, "errors": []}
    assert os.path.isfile(_full("T3/Old/b.txt")) and _path(b) == "T3/Old/b.txt" and not os.path.exists(_full(old))
    assert [(e["path"], e["from"]) for e in _ok(cl.get("/api/trash"))["items"]] == [(f"_to_delete/{old}", old)]
    assert _ok(cl.post("/api/trash/restore", json={"paths": [f"_to_delete/{old}"]}))["paths"] == [old]
    assert _said(f"{old}/a.txt") == f"{old}/a.txt" and os.listdir(_full("T3/Old")) == ["b.txt"]
    a = _file(f"{old}/a.txt")                       # as the next scan finds it

    # a file: renamed, trashed, put back, deleted for good, while the neighbour stays as it is
    assert _ok(cl.post("/api/fs/rename", json={"item_id": mine, "name": "note2"})) == {"path": "T3/note2"}
    assert _said("T3/note2") == note and _path(mine) == "T3/note2"
    assert _said("T3/note") == "T3/note" and _path(neighbour) == "T3/note" and not os.path.exists(_full(note))
    mine = _file(note)
    assert _ok(cl.post("/api/fs/trash", json={"item_ids": [mine, neighbour]})) == {"trashed": 2, "errors": []}
    assert _ok(cl.post("/api/trash/restore", json={"paths": [f"_to_delete/{note}"]}))["paths"] == [note]
    assert _said(note) == note and _said("_to_delete/T3/note") == "T3/note" and not os.path.exists(_full("T3/note"))
    os.rename(_full(note), _full(f"_to_delete/{note}"))
    assert _ok(cl.post("/api/trash/delete", json={"paths": [f"_to_delete/{note}"]}))["deleted"] == 1
    assert os.listdir(_full("_to_delete/T3")) == ["note"]

    # files and folders go into it and out of it, and are made in it
    assert _ok(cl.post("/api/fs/move", json={"item_ids": [b], "to": old})) == {"moved": 1, "errors": []}
    assert _path(b) == f"{old}/b.txt" and _said(f"{old}/b.txt") == "T3/Old/b.txt"
    assert _ok(cl.post("/api/fs/folder", json={"path": old, "name": "New"})) == {"path": f"{old}/New"}
    assert _ok(cl.post("/api/fs/upload", params={"path": old, "name": "c.txt"}, content=b"sent"))["path"] == f"{old}/c.txt"
    assert _names(cl, old) == (old, ["New"], ["a.txt", "b.txt", "c.txt"]) and os.listdir(_full("T3/Old")) == []
    os.makedirs(_full("T3/Else"))
    assert _ok(cl.post("/api/fs/move", json={"folders": [old], "to": "T3/Else"})) == {"moved": 1, "errors": []}
    assert _path(a) == f"T3/Else/Old{end}/a.txt" and os.path.isdir(_full("T3/Old"))

    # and it can be given a name without the space, once nothing else has that
    r = cl.post("/api/fs/rename", json={"path": f"T3/Else/Old{end}", "name": "Old"})
    assert _ok(r) == {"path": "T3/Else/Old"} and _path(a) == "T3/Else/Old/a.txt"


def test_one_that_isnt_there_any_more_isnt_swapped_for_its_neighbour(cl):
    """The same request twice (a double tap, a try again after a lost answer): the second finds nothing left to do."""
    _file("T3/Old /a.txt")
    _file("T3/Old/b.txt")
    for said in ({"trashed": 1, "errors": []}, {"trashed": 0, "missing": 1, "errors": []}):
        assert _ok(cl.post("/api/fs/trash", json={"folders": ["T3/Old "]})) == said
        assert os.path.isfile(_full("T3/Old/b.txt"))
    assert cl.post("/api/fs/rename", json={"path": "T3/Old ", "name": "Older"}).status_code == 400
    assert cl.post("/api/locked", json={"path": "T3/Old "}).status_code == 400 and _ok(cl.get("/api/locked"))["folders"] == []
    assert os.listdir(_full("T3")) == ["Old"]


def test_names_at_the_top_and_names_with_a_backslash(cl):
    # a folder at the top that begins with a space, one whose name is nothing else, one that begins with two dots
    for top in (" Lead", " ", "..Odd"):
        _file(f"{top}/a.txt")
        assert _names(cl, top) == (top, [], ["a.txt"])
    _file("Lead/b.txt")
    assert _ok(cl.post("/api/fs/trash", json={"folders": [" Lead"]}))["trashed"] == 1 and os.path.isfile(_full("Lead/b.txt"))
    assert _ok(cl.post("/api/trash/restore", json={"paths": ["_to_delete/ Lead"]}))["paths"] == [" Lead"]
    # a backslash is a letter like any other in a name on the NAS, not a step into a folder
    _file("T3/a\\b/mine.txt")
    _file("T3/a/b/other.txt")
    assert _names(cl, "T3/a\\b") == ("T3/a\\b", [], ["mine.txt"])
    assert _ok(cl.post("/api/fs/trash", json={"folders": ["T3/a\\b"]}))["trashed"] == 1
    assert os.path.isfile(_full("T3/a/b/other.txt")) and not os.path.exists(_full("T3/a\\b"))

    # the top itself is still named by nothing or by slashes, and nothing leads out of the NAS
    assert _ok(cl.post("/api/fs/folder", json={"path": "", "name": "One"})) == {"path": "One"}
    assert _ok(cl.post("/api/fs/folder", json={"path": "//", "name": "Two"})) == {"path": "Two"}
    for out in (".", "..", "/..", "../x", "Lead/../..", "Lead/../../x"):
        assert cl.get("/api/browse", params={"path": out}).status_code == 400, out
        assert cl.post("/api/fs/folder", json={"path": out, "name": "x"}).status_code == 400, out
        assert cl.post("/api/fs/rename", json={"path": out, "name": "x"}).status_code == 400, out
        assert _ok(cl.post("/api/fs/trash", json={"folders": [out]}))["trashed"] == 0, out
        assert cl.post("/api/trash/restore", json={"paths": [f"_to_delete/../{out}"]}).status_code == 400, out
        assert cl.post("/api/shares", json={"path": out}).status_code == 400, out
    assert not os.path.exists(_full("../x"))


# ---------------------------------------------------------------- the other pages that take a path from a list
def test_links_locks_and_shared_folders_are_for_the_folder_that_was_meant(cl):
    from fastapi.testclient import TestClient
    from onenas import api, auth
    mine, b = _file("T3/Old /a.txt"), _file("T3/Old/b.txt")
    _file("T3/Old /In /deep.txt")
    _file("T3/Old /In/near.txt")
    anyone = TestClient(api.app)

    # a link for people without an account shows what's in this folder, and in the folder in it that they open
    link = _ok(cl.post("/api/shares", json={"path": "T3/Old "}))
    assert link["path"] == "T3/Old "
    page = lambda **q: anyone.get("/s/" + link["url"].rsplit("/", 1)[1], params=q).text
    assert "a.txt" in page() and "b.txt" not in page()
    assert "deep.txt" in page(p="In ") and "near.txt" not in page(p="In ")
    assert "near.txt" in page(p="In") and "deep.txt" not in page(p="In")

    # what's sent through an upload link lands in it
    up = _ok(cl.post("/api/upload-links", json={"folder": "T3/Old ", "ask_name": False}))
    assert up["folder"] == "T3/Old "
    _ok(anyone.put(f"/u/{up['url'].rsplit('/', 1)[1]}/file", params={"name": "sent.txt"}, content=b"sent"))
    assert _said("T3/Old /sent.txt") == "sent" and os.listdir(_full("T3/Old")) == ["b.txt"]

    # another account is shown this one, and an account kept to it sees nothing beside it
    ann = _ok(cl.post("/api/accounts", json={"name": "Ann", "password": OTHER}))["id"]
    _ok(cl.post("/api/shared/folders", json={"path": "T3/Old ", "users": [ann]}))
    assert [f["path"] for f in _ok(cl.get("/api/shared"))["mine"]] == ["T3/Old "]
    ben = _ok(cl.post("/api/accounts", json={"name": "Ben", "password": OTHER, "folders": ["T3/Old "]}))
    assert ben["folders"] == ["T3/Old "]
    auth.reset_limits()
    kept = TestClient(api.app)
    _ok(kept.post("/api/login", json={"name": "Ben", "password": OTHER}))
    assert _names(kept, "T3") == ("T3", ["Old "], []) and _names(kept, "T3/Old ")[2] == ["a.txt", "sent.txt"]
    assert kept.get("/api/browse", params={"path": "T3/Old"}).status_code == 404
    assert kept.get(f"/api/file/{mine}").status_code == 200 and kept.get(f"/api/file/{b}").status_code == 404

    # locking: this folder is locked and forgotten, and the neighbour stays open
    r = _ok(cl.post("/api/locked", json={"path": "T3/Old "}))
    assert r == {"folders": ["T3/Old "], "forgot": 4}
    assert cl.get(f"/api/items/{mine}").status_code == 404 and cl.get(f"/api/items/{b}").status_code == 200
    assert cl.get("/api/locked/list", params={"path": "T3/Old "}).status_code == 423
    _ok(cl.post("/api/locked/open", json={"password": TEST_PASSWORD}))
    d = _ok(cl.get("/api/locked/list", params={"path": "T3/Old "}))
    assert d["path"] == "T3/Old " and [f["path"] for f in d["files"]] == ["T3/Old /a.txt", "T3/Old /sent.txt"]
    assert [f["name"] for f in _ok(cl.get("/api/locked/list", params={"path": "T3/Old /In "}))["files"]] == ["deep.txt"]
    assert cl.get("/api/locked/file", params={"path": "T3/Old /In /deep.txt"}).content == b"T3/Old /In /deep.txt"
    assert cl.get("/api/locked/list", params={"path": "T3/Old"}).status_code == 404         # that one isn't locked


def test_copies_are_set_aside_in_the_folder_that_was_meant(cl):
    for folder in ("T3/Keep", "T3/Old ", "T3/Old"):
        _file(f"{folder}/photo.jpg", b"the same photo")
    pair = {"keep": "T3/Keep", "remove": "T3/Old "}
    assert ("T3/Keep", "T3/Old ") in [(p["a"], p["b"]) for p in _ok(cl.get("/api/duplicates/folders"))["pairs"]]
    assert _ok(cl.post("/api/duplicates/folders/resolve", json=pair)) == {"moved": ["_to_delete/T3/Old /photo.jpg"], "failed": []}
    assert os.path.isfile(_full("T3/Old/photo.jpg")) and os.path.isfile(_full("T3/Keep/photo.jpg"))


def test_a_folder_with_another_name_after_a_restore_is_the_one_that_was_picked(cl):
    """The page for moving to another NAS lists the folders the backup knew and the ones that are here."""
    from onenas import db
    with db.connect() as c:
        for p, tag in (("Fotos /a.jpg", "mine"), ("Fotos/b.jpg", "other")):
            c.execute("INSERT INTO items (path, name, tags, status) VALUES (%s, %s, %s, 'done')", (p, os.path.basename(p), [tag]))
        db.set_state(c, "move_waiting", "1")
    for d in ("Photos ", "Photos"):
        os.makedirs(_full(d))
    assert _ok(cl.get("/api/move"))["here"] == ["Photos", "Photos "]
    r = _ok(cl.post("/api/move/folder", json={"from": "Fotos ", "to": "Photos "}))
    assert sorted(f["folder"] for f in r["folders"]) == ["Fotos", "Photos "]
    with db.connect() as c:
        assert {r["path"]: r["tags"] for r in c.execute("SELECT path, tags FROM items")} == {"Photos /a.jpg": ["mine"], "Fotos/b.jpg": ["other"]}


# ---------------------------------------------------------------- a folder that's picked from a list or typed
def test_a_folder_to_look_in_is_the_one_picked_or_else_as_typed(cl):
    a, b, c = _file("T3/Old /receipt a.txt"), _file("T3/Old/receipt b.txt"), _file("T3/Docs/receipt c.txt")
    found = lambda folder: sorted(r["id"] for r in _ok(cl.get("/api/search", params={"folder": folder}))["results"])
    plan = lambda folder: _ok(cl.post("/api/ask/plan", json={"text": "tag all receipts as paid", "folder": folder}))["action"]

    def auto(folder):
        aid = _ok(cl.post("/api/automations", json={"name": "x", "match": {"folder": folder}, "actions": {"add_tags": ["seen"]}}))["id"]
        return next(x["match"]["folder"] for x in _ok(cl.get("/api/automations")) if x["id"] == aid)

    def kept(folder):
        n = len(_ok(cl.get("/api/accounts")))
        return _ok(cl.post("/api/accounts", json={"name": f"Acc{n}", "password": OTHER, "folders": folder}))["folders"]

    # picked: Search here, "Ask about one folder", an automation's and an account's folder in the iPhone app's lists
    assert found("T3/Old ") == [a] and found("T3/Old") == [b]
    assert (plan("T3/Old ")["ids"], plan("T3/Old ")["folder"]) == ([a], "T3/Old ") and plan("T3/Old")["ids"] == [b]
    assert auto("T3/Old ") == "T3/Old " and auto("T3/Old") == "T3/Old"
    assert kept(["T3/Old "]) == ["T3/Old "] and kept("T3/Old \nT3/Docs") == ["T3/Old ", "T3/Docs"]
    # typed, with a space too many or the way Windows writes a path: there's no folder of that very name, so it's tidied
    for typed in ("T3/Docs ", " T3/Docs", "/T3/Docs/ ", "T3/Docs /", "T3\\Docs", "\\T3\\Docs\\"):
        assert found(typed) == [c], typed
        assert (plan(typed)["ids"], plan(typed)["folder"]) == ([c], "T3/Docs"), typed
        assert auto(typed) == "T3/Docs" and kept([typed]) == ["T3/Docs"], typed
    # nothing but spaces is still nowhere in particular
    assert found(" ") == sorted([a, b, c]) and plan(" ")["folder"] is None and len(plan(" ")["ids"]) == 3


def test_saved_again_while_its_folder_is_away_it_stays_that_folders(cl):
    """The forms send an account's and an automation's folder with every Save, also when only a name or the switch
    changed. With the folder away (its drive unplugged), that mustn't hand the neighbour's files to either."""
    _file("T3/Old /a.txt")
    _file("T3/Old/b.txt")
    kid = _ok(cl.post("/api/accounts", json={"name": "Kid", "password": OTHER, "folders": ["T3/Old "]}))
    aid = _ok(cl.post("/api/automations", json={"name": "x", "match": {"folder": "T3/Old "}, "actions": {"add_tags": ["seen"]}}))["id"]
    os.rename(_full("T3/Old "), _full("Away"))
    # as the iPhone app sends it, and as the web page does
    for n, folders in enumerate((kid["folders"], "T3/Old ", "T3/Docs\nT3/Old ")):
        r = _ok(cl.put(f"/api/accounts/{kid['id']}", json={"name": f"Kid{n}", "role": "viewer", "folders": folders}))
        assert r["name"] == f"Kid{n}" and r["folders"][-1] == "T3/Old ", folders
    now = lambda: next(x for x in _ok(cl.get("/api/automations")) if x["id"] == aid)
    _ok(cl.put(f"/api/automations/{aid}", json={**now(), "enabled": False}))
    assert (now()["enabled"], now()["match"]["folder"]) == (False, "T3/Old ")
    # one that never had it is given what was typed
    assert _ok(cl.post("/api/accounts", json={"name": "New", "password": OTHER, "folders": ["T3/Old "]}))["folders"] == ["T3/Old"]


def test_an_export_to_import_is_the_one_picked_or_else_as_typed(cl):
    def imported(path):
        _ok(cl.post("/api/import", json={"paths": [path]}))
        for _ in range(200):
            st = _ok(cl.get("/api/import"))["status"]
            if st and st["state"] != "running":
                assert st["state"] == "done", st
                return st["sources"], sorted(n for _, _, names in os.walk(_full("Imports")) for n in names)
            time.sleep(0.05)
        raise AssertionError("the import didn't finish")
    _file("Exports/Old /a.txt")
    _file("Exports/Old/b.txt")
    from onenas import db
    with db.connect() as c:
        c.execute("DELETE FROM items")                  # not read yet: what's on the NAS already isn't brought again
    assert imported("Exports/Old ") == (["Exports/Old "], ["a.txt"])
    assert imported(" Exports\\Old/") == (["Exports/Old"], ["a.txt", "b.txt"])


# ---------------------------------------------------------------- where files go: a folder that's picked from a list or typed
TYPED = ("T3/Docs ", " T3/Docs", "/T3/Docs/ ", "T3/Docs /", "T3\\Docs")


def _suggest(i, frm, to):
    from onenas import db
    with db.connect() as c:
        return c.execute("INSERT INTO suggestions (item_id, from_path, to_path, confidence) VALUES (%s, %s, %s, 0.9) RETURNING id", (i, frm, to)).fetchone()["id"]


def _rule(folder, word="invoice"):
    return {"name": "R", "field": "name", "match_type": "contains", "pattern": word, "target_folder": folder}


def _auto(folder, word="letter"):
    return {"name": "A", "match": {"field": "name", "pattern": word}, "actions": {"folder": folder}}


def test_a_rule_and_an_automation_file_into_the_folder_picked_or_else_as_typed(cl):
    from onenas import automations, db
    for d in ("T3/Old ", "T3/Old", "T3/Docs", " Lead", "..two"):
        os.makedirs(_full(d))
    bill = _file("In/invoice.txt")
    made = lambda folder: _ok(cl.post("/api/rules", json=_rule(folder, "nothing at all")))["target_folder"]
    # picked in the form's list: the file goes into that folder, not into its neighbour
    r = _ok(cl.post("/api/rules", json=_rule("T3/Old ")))
    assert r["target_folder"] == "T3/Old "
    _ok(cl.post(f"/api/rules/{r['id']}/apply"))
    s = next(x for x in _ok(cl.get("/api/suggestions")) if x["item_id"] == bill)
    assert s["to_path"] == "T3/Old /invoice.txt"
    assert _ok(cl.post(f"/api/suggestions/{s['id']}/approve", json={"to_path": s["to_path"]})) == {"to_path": "T3/Old /invoice.txt"}
    _ok(cl.post("/api/automations", json=_auto("T3/Old ")))
    note = _file("In/letter.txt")                   # it's for the files that come after it
    with db.connect() as c:
        while automations.next_batch(c):
            pass
    assert sorted(os.listdir(_full("T3/Old "))) == ["invoice.txt", "letter.txt"] and os.listdir(_full("T3/Old")) == []
    assert (_path(bill), _path(note)) == ("T3/Old /invoice.txt", "T3/Old /letter.txt")
    # a folder in one that's picked, which isn't there yet
    assert made(" Lead/New ") == " Lead/New" and made("T3/Old /{year}/") == "T3/Old /{year}" and made("..two") == "..two"
    # typed: there's no folder of that very name, so it's tidied
    for typed in TYPED:
        assert made(typed) == "T3/Docs", typed
        aid = _ok(cl.post("/api/automations", json=_auto(typed, "nothing at all")))["id"]
        assert next(x["actions"]["folder"] for x in _ok(cl.get("/api/automations")) if x["id"] == aid) == "T3/Docs", typed
    # nothing is nowhere, and what leads out of the NAS is no folder: a rule says so too, where it was saved without one
    assert made(" / ") is None
    assert cl.post("/api/rules", json=_rule("../T3", "nothing at all")).status_code == 400
    assert cl.post("/api/automations", json=_auto("../T3")).status_code == 400


def test_a_rule_saved_again_while_its_folder_is_away_still_files_there(cl):
    """The switch in the list sends all of it again. With the drive unplugged, that mustn't turn to the neighbour."""
    for d in ("T3/Old ", "T3/Old"):
        os.makedirs(_full(d))
    r = _ok(cl.post("/api/rules", json=_rule("T3/Old ")))
    aid = _ok(cl.post("/api/automations", json={**_auto("T3/Old "), "match": {"folder": "T3/Old "}}))["id"]
    os.rename(_full("T3/Old "), _full("Away"))
    assert _ok(cl.put(f"/api/rules/{r['id']}", json={**r, "enabled": False})) == {**r, "enabled": False}
    now = lambda: next(x for x in _ok(cl.get("/api/automations")) if x["id"] == aid)
    _ok(cl.put(f"/api/automations/{aid}", json={**now(), "enabled": False}))
    assert (now()["enabled"], now()["match"]["folder"], now()["actions"]["folder"]) == (False, "T3/Old ", "T3/Old ")
    # changed to another one meanwhile, it's what was typed
    assert _ok(cl.put(f"/api/rules/{r['id']}", json=_rule("T3/New ")))["target_folder"] == "T3/New"


def test_a_scan_is_saved_in_the_folder_picked_or_else_as_typed(cl, tmp_path, monkeypatch):
    from PIL import Image
    monkeypatch.setenv("CACHE_DIR", str(tmp_path / ".cache"))
    for d in ("T3/Old ", "T3/Old", "T3/Docs"):
        os.makedirs(_full(d))
    photo = io.BytesIO()
    Image.new("RGB", (300, 400), "white").save(photo, "JPEG")

    def scan(folder):
        page = _ok(cl.post("/api/capture/page", content=photo.getvalue(), headers={"Content-Type": "image/jpeg"}))["id"]
        return _ok(cl.post("/api/capture/save", json={"pages": [{"id": page, "corners": [[0, 0], [1, 0], [1, 1], [0, 1]]}], "name": "Paper", "folder": folder}))["path"]

    assert scan("T3/Old ") == "T3/Old /Paper.pdf" and os.listdir(_full("T3/Old")) == []
    assert scan(TYPED[0]) == "T3/Docs/Paper.pdf" and scan(TYPED[3]) == "T3/Docs/Paper (2).pdf"
    # Scan's own option names one too, and so do Ask's and Browse's
    for key in ("scan.folder", "ask.scope", "browse.start"):
        opt = lambda v: _ok(cl.put("/api/prefs", json={key: v}))["prefs"][key]
        assert opt("T3/Old ") == "T3/Old " and [opt(t) for t in TYPED] == ["T3/Docs"] * len(TYPED), key
        assert (opt("../T3 "), opt(" ")) == ("../T3", ""), key         # no folder at all: as it was typed, and refused where it's used


def test_review_puts_a_file_where_its_card_says(cl):
    """The place on the card comes back with each yes, changed or not. A folder at the top whose name begins with a
    space (that sorts it first) isn't one to make anew without it."""
    a, b, c = _file(" Lead/scan0001.txt"), _file("In/b.txt"), _file("In/c.txt")
    os.makedirs(_full("T3/Old "))
    os.makedirs(_full("T3/Old"))
    yes = lambda i, frm, to, sent: _ok(cl.post(f"/api/suggestions/{_suggest(i, frm, to)}/approve", json={"to_path": sent}))["to_path"]
    assert yes(a, " Lead/scan0001.txt", " Lead/2026-03 bill.txt", " Lead/2026-03 bill.txt") == " Lead/2026-03 bill.txt"
    # another folder picked for it on the card
    assert yes(b, "In/b.txt", "In/Else/b.txt", " Lead/b.txt") == " Lead/b.txt" and _path(b) == " Lead/b.txt"
    assert sorted(os.listdir(_full(""))) == [" Lead", "In", "T3"]
    # "Always do this" makes a rule for the folder shown, or the one picked instead
    s = _suggest(c, "In/c.txt", "T3/Old /c.txt")
    assert _ok(cl.get(f"/api/suggestions/{s}/rule"))["folder"] == "T3/Old "
    assert _ok(cl.get(f"/api/suggestions/{s}/rule", params={"folder": " Lead"}))["folder"] == " Lead"
    r = _ok(cl.post(f"/api/suggestions/{s}/rule", json={"folder": "T3/Old "}))
    assert [x["target_folder"] for x in _ok(cl.get("/api/rules")) if x["id"] == r["id"]] == ["T3/Old "]


def test_a_place_that_is_typed_is_still_tidied(cl):
    from onenas import organize
    _file("T3/Docs/there.txt")
    x = _file("T3/In/x.txt")
    sid = _suggest(x, "T3/In/x.txt", "T3/Else/x.txt")
    assert _ok(cl.post(f"/api/suggestions/{sid}/approve", json={"to_path": "T3/Docs/x.txt "})) == {"to_path": "T3/Docs/x.txt"}
    assert sorted(os.listdir(_full("T3/Docs"))) == ["there.txt", "x.txt"] and _path(x) == "T3/Docs/x.txt"
    # a new name is too: no page can make a name that ends in a space
    assert _ok(cl.post("/api/fs/folder", json={"path": "T3", "name": " New "})) == {"path": "T3/New"}
    assert _ok(cl.post("/api/fs/rename", json={"item_id": x, "name": "y.txt "})) == {"path": "T3/Docs/y.txt"}
    assert organize.safe_rel(" T3\\Docs/ ") == "T3/Docs" and organize.safe_rel("T3/Docs\u00a0/") == "T3/Docs"
    assert organize.safe_rel("..T3") is None and organize.safe_rel("  ") is None


def test_the_web_keeps_a_name_from_a_list_whole():
    """A choice in a list has no name but what it says, and a browser reads that without the spaces at its ends."""
    web = lambda f: open(os.path.join(ROOT, "app", "web", "src", f), encoding="utf-8").read()
    assert '<option value="${esc(h)}">${esc(h)}</option>' in web("movein.ts")
    # the folder picker's typed path is tidied there: the NAS takes what it's sent to the letter
    assert 'replace(/\\\\/g, "/")' in web("browse.ts")


# ---------------------------------------------------------------- the backup script: numbers aren't handed out twice
class Nas:
    """A small OneNAS database of its own, and the backup script working on it as it does on the NAS."""
    def __init__(self, folder):
        u = urlsplit(os.environ["DATABASE_URL"])
        self.db, self.out, self.st = f"onenas_fix_{os.getpid()}", folder / "out", folder / "st"
        self.names = (self.db, f"{self.db}_before_restore", f"{self.db}_restoring")
        self.env = {**os.environ, "PGHOST": u.hostname, "PGPORT": str(u.port or 5432), "PGUSER": u.username, "PGPASSWORD": u.password or "", "PGDATABASE": self.db,
                    "OUT": str(self.out), "ST": str(self.st), "ENVF": "/nonexistent", "ONCE": "1", "BACKUP_HOUR": "0", "BACKUP_VERIFY_DAYS": "0"}

    def sql(self, q, db=None):         # the time is for a busy disk: a database only goes once Postgres has written everything down
        r = subprocess.run(["psql", "-d", db or self.db, "-v", "ON_ERROR_STOP=1", "-qAtc", q], env=self.env, capture_output=True, text=True, timeout=180)
        assert r.returncode == 0, (q, r.stderr)
        return r.stdout.strip()

    def add(self, *paths):
        """New files. The numbers they're given."""
        return [int(self.sql(f"INSERT INTO items (path) VALUES ('{p}') RETURNING id")) for p in paths]

    def script(self, ask=None):
        """One turn of the script, with a restore asked for or none. What it says of the restore, and what it logged."""
        if ask:
            (self.st / "restore-request").write_text(ask)
        r = subprocess.run(["sh", os.path.join(ROOT, "backup", "backup.sh")], env=self.env, capture_output=True, text=True, timeout=300)
        assert r.returncode == 0, r.stderr
        f = self.st / "restore-status.json"
        return (json.loads(f.read_text()) if f.exists() else None), r.stderr

    def drop(self):
        for d in self.names:
            self.sql(f'DROP DATABASE IF EXISTS "{d}" WITH (FORCE)', "postgres")


@pytest.fixture()
def nas(tmp_path):
    if not all(shutil.which(t) for t in ("psql", "pg_dump", "pg_restore", "createdb", "dropdb")):
        pytest.skip("no Postgres client tools")
    n = Nas(tmp_path)
    server = int(n.sql("SHOW server_version_num", "postgres")) // 10000
    tools = int(subprocess.run(["pg_dump", "--version"], capture_output=True, text=True).stdout.split()[2].split(".")[0])
    if tools != server:                 # on the NAS the script runs in the database's own image, so they always match
        pytest.skip(f"Postgres tools {tools} don't match the server ({server})")
    n.drop()
    n.sql(f'CREATE DATABASE "{n.db}"', "postgres")
    try:
        n.sql("""CREATE TABLE items (id bigserial PRIMARY KEY, path text);
                 CREATE TABLE state (key text PRIMARY KEY, value text);
                 CREATE SEQUENCE items_changes; SELECT nextval('items_changes')""")
        assert n.add("a", "b", "c") == [1, 2, 3]
        n.script()                      # the night's backup
        n.dump = next(n.out.glob("onenas-*.dump")).name
        yield n
    finally:
        n.drop()


def test_the_first_backup_waits_until_onenas_has_started_once(nas):
    """On a new installation the database is there a little before OneNAS has made its tables. The backup was made in between: with
    nothing in it, so its check failed, and System check and an alert said so until the next night."""
    nas.env["BACKUP_VERIFY_DAYS"] = "30"
    shutil.rmtree(nas.out)
    shutil.rmtree(nas.st)
    nas.sql("ALTER TABLE items RENAME TO not_yet")
    nas.script()
    assert not os.listdir(nas.out) and not (nas.st / "backup-status.json").exists() and not (nas.st / "backup-last-day").exists()
    nas.sql("ALTER TABLE not_yet RENAME TO items")
    nas.script()
    checked = json.loads((nas.st / "backup-verify.json").read_text())
    assert len(list(nas.out.glob("onenas-*.dump"))) == 1 and (checked["ok"], checked["items"]) == (True, 3)


def test_a_number_a_file_had_isnt_given_to_another_after_a_restore(nas):
    """A browser keeps a thumbnail for a week under the file's number, and links and offline files go by it too."""
    given = nas.add("d", "e", "f", "g", "h")
    assert given == [4, 5, 6, 7, 8]
    nas.sql("SELECT setval('items_changes', 500)")                  # what the pages remember their totals by (memo.py)
    nas.sql("CREATE TABLE albums (id bigserial PRIMARY KEY); INSERT INTO albums DEFAULT VALUES")      # newer than the backup
    said, _ = nas.script(nas.dump)
    assert (said["state"], said["items"]) == ("swapped", 3) and nas.sql("SELECT string_agg(path, '' ORDER BY id) FROM items") == "abc"
    given += nas.add("in another order", "than before")
    assert given[-2] > 8 and given[-1] == given[-2] + 1
    assert given[-2] > 8 + 10_000                   # well past them: a scan may go on adding files, 2,000 at a time, until the two change places
    assert int(nas.sql("SELECT nextval('items_changes')")) > 500
    # and going back: what came with the restore keeps its numbers to itself too
    nas.sql("SELECT setval('items_changes', 5000000)")
    assert nas.script("undo")[0]["state"] == "swapped"
    assert nas.sql("SELECT string_agg(path, '' ORDER BY id) FROM items") == "abcdefgh"
    assert nas.add("after going back")[0] > max(given)
    assert int(nas.sql("SELECT nextval('items_changes')")) > 5000000


def test_a_restore_and_its_undo_go_on_when_the_numbers_cant_be_carried_over(nas):
    """Whatever goes wrong with them is said in the log, and the two databases change places all the same."""
    off = lambda: nas.sql(f'ALTER DATABASE "{nas.db}" WITH ALLOW_CONNECTIONS false', "postgres")
    nas.add("d")
    off()                               # the one here now can't be read
    said, logged = nas.script(nas.dump)
    assert (said["state"], said["message"], said["items"]) == ("swapped", "Restored", 3) and "numbers" in logged
    assert nas.sql("SELECT string_agg(path, '' ORDER BY id) FROM items") == "abc"
    off()
    said, logged = nas.script("undo")
    assert (said["state"], said["message"]) == ("swapped", "Back to how it was before the restore") and "numbers" in logged
    assert nas.sql("SELECT string_agg(path, '' ORDER BY id) FROM items") == "abcd"


def test_one_counter_that_cant_be_raised_doesnt_hold_up_the_others(nas):
    nas.sql("CREATE SEQUENCE a_small_one MAXVALUE 50; CREATE SEQUENCE z_small_one MAXVALUE 50")
    (nas.st / "backup-request").write_text("1")
    nas.script()
    nas.add("d", "e")
    said, logged = nas.script(sorted(p.name for p in nas.out.glob("onenas-*.dump"))[-1])
    assert said["state"] == "swapped" and "a_small_one" in logged and "z_small_one" in logged
    assert nas.add("f")[0] > 5
