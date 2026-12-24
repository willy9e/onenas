"""Names taken to the letter: a folder or file whose name ends with a space (or holds a backslash) is the one
that's opened, renamed, moved, trashed, shared or locked, and never its neighbour with the tidier name. What a
person types is still tidied (organize.safe_rel and what calls it)."""
import os
import time

import pytest

from conftest import TEST_PASSWORD, client, reset_db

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
    for trashed in (1, 0):
        assert _ok(cl.post("/api/fs/trash", json={"folders": ["T3/Old "]})) == {"trashed": trashed, "errors": []}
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
    for typed in ("T3/Docs ", " T3/Docs", "/T3/Docs/ ", "T3\\Docs", "\\T3\\Docs\\"):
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


# ---------------------------------------------------------------- where something is to go, as it's typed
def test_a_place_that_is_typed_is_still_tidied(cl):
    from onenas import db, organize
    _file("T3/Docs/there.txt")
    x = _file("T3/In/x.txt")
    with db.connect() as c:
        sid = c.execute("INSERT INTO suggestions (item_id, from_path, to_path, confidence) VALUES (%s, 'T3/In/x.txt', 'T3/Else/x.txt', 0.9) RETURNING id",
                        (x,)).fetchone()["id"]
    assert _ok(cl.post(f"/api/suggestions/{sid}/approve", json={"to_path": "T3/Docs/x.txt "})) == {"to_path": "T3/Docs/x.txt"}
    assert sorted(os.listdir(_full("T3/Docs"))) == ["there.txt", "x.txt"] and _path(x) == "T3/Docs/x.txt"
    # a new name is too: no page can make a name that ends in a space
    assert _ok(cl.post("/api/fs/folder", json={"path": "T3", "name": " New "})) == {"path": "T3/New"}
    assert _ok(cl.post("/api/fs/rename", json={"item_id": x, "name": "y.txt "})) == {"path": "T3/Docs/y.txt"}
    assert organize.safe_rel(" T3\\Docs/ ") == "T3/Docs" and organize.safe_rel("..T3") is None and organize.safe_rel("  ") is None


def test_the_web_keeps_a_name_from_a_list_whole():
    """A choice in a list has no name but what it says, and a browser reads that without the spaces at its ends."""
    from conftest import ROOT
    web = lambda f: open(os.path.join(ROOT, "app", "web", "src", f), encoding="utf-8").read()
    assert '<option value="${esc(h)}">${esc(h)}</option>' in web("movein.ts")
    # the folder picker's typed path is tidied there: the NAS takes what it's sent to the letter
    assert 'replace(/\\\\/g, "/")' in web("browse.ts")
