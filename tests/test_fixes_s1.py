"""Moving, renaming, uploading and trashing files (files.py): what a scan must not forget, and the Trash."""
import os
import shutil

import pytest

from conftest import client, reset_db

PW = "Another-Good-Pass-77"


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    """Signed in as the owner, with a NAS folder of its own: its top and its Trash are nobody else's."""
    reset_db()
    t = client(addons=())
    from onenas import config
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "TRASH_DAYS", 30)
    return t


def _root():
    from onenas import config
    return config.DATA_ROOT


def _write(rel, body=b"x"):
    full = os.path.join(_root(), rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(body)
    return full


def _file(rel, body=b"x", **cols):
    """A file on disk and in the index, read already. Its id."""
    from onenas import db, scanner
    _write(rel, body)
    with db.connect() as c:
        i = scanner.index_one(c, rel)
        cols = {"status": "done", **cols}
        c.execute(f"UPDATE items SET {', '.join(k + ' = %s' for k in cols)} WHERE id = %s", [*cols.values(), i])
    return i


def _ids(c):
    return {r["path"]: r["id"] for r in c.execute("SELECT id, path FROM items")}


def _events(c):
    return {r["kind"]: r["n"] for r in c.execute("SELECT kind, count(*) AS n FROM file_events GROUP BY 1")}


def _meanwhile(monkeypatch, *things):
    """The next scans' walk looks at every file, and before the scan is over `things` happen."""
    from onenas import scanner
    real = scanner.walk

    def walk(*a, **k):
        yield from real(*a, **k)
        for do in things:
            do()
    monkeypatch.setattr(scanner, "walk", walk)
    return lambda: monkeypatch.setattr(scanner, "walk", real)


# ---------------------------------------------------------------- a scan and what changes while it runs
def test_a_scan_keeps_what_was_renamed_moved_or_added_while_it_ran(cl, monkeypatch):
    """A scan forgot every file that wasn't where its walk had looked: one renamed or moved after the walk had
    passed its folder, or added there. It came back at the next scan as a new file, without what was linked to it."""
    from onenas import db, intake, scanner
    for rel in ("A/early.txt", "A/scan.jpg", "B/late.txt", "C/inside.txt", "Users/Ann/hers.txt"):
        _write(rel)
    ann = cl.post("/api/accounts", json={"name": "Ann", "password": PW, "role": "editor"}).json()["id"]

    def searchable(rel):                # what intake.make_searchable does to a scan, without the OCR
        os.makedirs(os.path.join(_root(), "_originals", os.path.dirname(rel)))
        shutil.move(os.path.join(_root(), rel), os.path.join(_root(), "_originals", rel))
        _write("A/scan.pdf", b"%PDF")
        return "A/scan.pdf", "_originals/" + rel
    monkeypatch.setattr(intake, "make_searchable", searchable)

    with db.connect() as c:
        scanner.scan(c)
        was = _ids(c)
        c.execute("UPDATE items SET status = 'done', seen_at = now() - interval '1 day'")
        added = []

        def in_browse():                # a person, the inbox and an upload, all while the scan is under way
            assert cl.post("/api/fs/rename", json={"item_id": was["A/early.txt"], "name": "renamed.txt"}).status_code == 200
            assert cl.post("/api/fs/move", json={"item_ids": [was["B/late.txt"]], "to": "A"}).json()["moved"] == 1
            assert cl.post("/api/fs/rename", json={"path": "C", "name": "C2"}).status_code == 200
            assert cl.put(f"/api/accounts/{ann}", json={"name": "Bea"}).status_code == 200
            _write("A/added.txt")
            with db.connect() as c2:
                added.append(scanner.index_one(c2, "A/added.txt"))
                assert intake.convert_item(c2, {"id": was["A/scan.jpg"], "path": "A/scan.jpg"})
        plain = _meanwhile(monkeypatch, in_browse)
        scanner.scan(c)
        now = _ids(c)
        for old, new in (("A/early.txt", "A/renamed.txt"), ("B/late.txt", "A/late.txt"), ("C/inside.txt", "C2/inside.txt"),
                         ("Users/Ann/hers.txt", "Users/Bea/hers.txt"), ("A/scan.jpg", "A/scan.pdf")):
            assert now.get(new) == was[old], f"{old} was forgotten when it became {new}"
        assert now.get("A/added.txt") == added[0]
        assert "deleted" not in _events(c)                         # nothing is told to What changed as gone

        # the next scan agrees, and what the first left behind at the old places is gone
        plain()
        scanner.scan(c)
        after = _ids(c)
        assert after == {p: i for p, i in now.items() if p in ("A/renamed.txt", "A/late.txt", "A/added.txt", "C2/inside.txt", "Users/Bea/hers.txt", "A/scan.pdf")}

        # a scan of one folder (the inbox's own), while the original is put back and something is sent to it
        conv = c.execute("SELECT id FROM conversions WHERE item_id = %s", (was["A/scan.jpg"],)).fetchone()["id"]
        c.execute("UPDATE items SET seen_at = now() - interval '1 day'")

        def in_the_inbox():
            _write("A/sent.txt")
            with db.connect() as c2:
                added.append(scanner.index_one(c2, "A/sent.txt"))
                assert intake.restore(c2, conv) == "A/scan.jpg"
        _meanwhile(monkeypatch, in_the_inbox)
        scanner.scan(c, "A")
        last = _ids(c)
        assert last.get("A/scan.jpg") == was["A/scan.jpg"] and last.get("A/sent.txt") == added[1]
        assert last["C2/inside.txt"] == was["C/inside.txt"]

        # what is really gone still goes
        os.unlink(os.path.join(_root(), "A/late.txt"))
        plain()
        scanner.scan(c)
        assert "A/late.txt" not in _ids(c)


# ---------------------------------------------------------------- uploads
def test_an_upload_is_in_its_folder_at_once_and_says_which_file_it_became(cl, monkeypatch):
    """An upload only asked for a scan of the whole NAS: until that was over the file wasn't in its folder,
    and the answer didn't say which file it had become, so an app couldn't rename, move, share or delete it."""
    from onenas import config, db, scanner
    _file("Up/seed.txt")
    with db.connect() as c:
        scanner.scan(c)                                             # What changed starts counting after a first scan
        db.set_state(c, "scan_requested", "0")
    up = cl.post("/api/fs/upload?path=Up&name=new.txt", content=b"hello").json()
    assert up["path"] == "Up/new.txt" and up["bytes"] == 5 and isinstance(up["id"], int)
    assert cl.get(f"/api/items/{up['id']}").json()["path"] == "Up/new.txt"
    assert [f["name"] for f in cl.get("/api/browse?path=Up").json()["files"]] == ["new.txt", "seed.txt"]     # and no scan has run
    with db.connect() as c:
        assert db.get_state(c, "scan_requested") != "1"             # nor is one asked for: nothing is left for it to find
    added = [e for e in cl.get("/api/changes").json()["events"] if e["kind"] == "added"]
    assert [(e["path"], e["size"]) for e in added] == [("Up/new.txt", 5)]                # What changed still hears of it
    assert cl.post("/api/fs/rename", json={"item_id": up["id"], "name": "renamed.txt"}).json()["path"] == "Up/renamed.txt"
    twin = cl.post("/api/fs/upload?path=Up&name=seed.txt", content=b"another").json()    # a taken name: the file it really became
    assert twin["path"] == "Up/seed (2).txt" and cl.get(f"/api/items/{twin['id']}").json()["name"] == "seed (2).txt"

    # What scans leave out, by its name or its folder, isn't put in the index: the next scan would drop it
    # again and the id would be no file's. The file is kept all the same.
    os.makedirs(os.path.join(_root(), "Up/docker"))
    os.makedirs(os.path.join(_root(), "Up/Out"))
    monkeypatch.setattr(config, "EXCLUDE_FOLDERS", ["Up/Out"])
    for path, name in (("Up", ".DS_Store"), ("Up", "._new.txt"), ("Up/docker", "a.txt"), ("Up/Out", "b.txt")):
        r = cl.post("/api/fs/upload", params={"path": path, "name": name}, content=b"x")
        assert r.status_code == 200 and r.json() == {"path": f"{path}/{name}", "bytes": 1, "id": None}
        assert os.path.isfile(os.path.join(_root(), path, name))
    with db.connect() as c:
        before = _ids(c)
        scanner.scan(c)
        assert _ids(c) == before and before["Up/renamed.txt"] == up["id"] and len(before) == 3
