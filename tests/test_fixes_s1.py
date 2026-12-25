"""Moving, renaming, uploading and trashing files (files.py): what a scan must not forget, and the Trash."""
import contextlib
import errno
import io
import os
import shutil
import stat
import time
from datetime import datetime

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


def _doc(rel, body):
    """A document as a scan and the reader leave it: in the index with its checksum. Its id."""
    from onenas import db, extract, scanner
    full = _write(rel, body)
    with db.connect() as c:
        i = scanner.index_one(c, rel)
        c.execute("UPDATE items SET status = 'done', hash = %s WHERE id = %s", (extract.file_hash(full, os.path.getsize(full)), i))
    return i


def _mode(rel):
    return stat.S_IMODE(os.stat(os.path.join(_root(), rel)).st_mode)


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

    # a scan is made searchable without the OCR
    monkeypatch.setattr(intake, "_image_to_png", lambda src, tmp: src)
    monkeypatch.setattr(intake, "_ocrmypdf", lambda src, dst, image=False: _write(os.path.relpath(dst, _root()), b"%PDF"))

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


# ---------------------------------------------------------------- the top of the NAS
def _pdf(pages=2):
    import io
    import pikepdf
    pdf = pikepdf.new()
    for _ in range(pages):
        pdf.add_blank_page(page_size=(612, 792))
    b = io.BytesIO()
    pdf.save(b)
    return b.getvalue()


def test_the_top_of_the_nas_takes_folders_uploads_and_pdfs(cl):
    """Nothing could be written at the top: New folder, Upload, and saving or splitting a PDF that sits there
    all answered "That isn't a place inside OneNAS", though the web offers every one of them."""
    from onenas import db
    assert cl.post("/api/fs/folder", json={"path": "", "name": "Top"}).json() == {"path": "Top"}
    assert cl.post("/api/fs/folder", json={"path": "/", "name": "Also"}).json() == {"path": "Also"}
    assert os.path.isdir(os.path.join(_root(), "Top")) and os.path.isdir(os.path.join(_root(), "Also"))
    up = cl.post("/api/fs/upload?path=&name=a.txt", content=b"x")
    assert up.status_code == 200 and up.json()["path"] == "a.txt" and os.path.isfile(os.path.join(_root(), "a.txt"))
    assert cl.get(f"/api/items/{up.json()['id']}").json()["path"] == "a.txt"
    doc = _file("top.pdf", _pdf())
    made = cl.post("/api/pdf/split", json={"item": doc, "every": 1})
    assert made.status_code == 200 and [x["path"] for x in made.json()["made"]] == ["top - part 1.pdf", "top - part 2.pdf"]
    saved = cl.post("/api/pdf/save", json={"name": "one page", "pages": [{"item": doc, "page": 0}]})
    assert saved.status_code == 200 and saved.json()["path"] == "one page.pdf"
    assert cl.post("/api/pdf/save", json={"name": "there", "folder": "", "pages": [{"item": _file("Top/in.pdf", _pdf()), "page": 0}]}).json()["path"] == "there.pdf"

    # not what's outside, and not when the request doesn't say where at all
    assert cl.post("/api/fs/folder", json={"path": "../..", "name": "x"}).status_code == 400
    assert cl.post("/api/fs/folder", json={"name": "Nowhere"}).status_code == 400
    assert not os.path.exists(os.path.join(_root(), "Nowhere"))

    # OneNAS's own names there stay its own. A folder called _to_delete at the top would be the Trash from
    # then on (and what's in the Trash is emptied by its date); a file of that name would be in the Trash's way.
    assert not os.path.exists(os.path.join(_root(), "_to_delete"))
    for own in ("_to_delete", "_originals"):
        no = cl.post("/api/fs/folder", json={"path": "", "name": own})
        assert no.status_code == 400 and no.json()["detail"] == "OneNAS keeps that name for itself"
        assert cl.post("/api/fs/upload", params={"path": "", "name": own}, content=b"x").status_code == 400
        assert cl.post("/api/fs/rename", json={"path": "Top", "name": own}).status_code == 400
        assert cl.post("/api/fs/rename", json={"item_id": up.json()["id"], "name": own}).status_code == 400
        assert not os.path.lexists(os.path.join(_root(), own))
    assert os.path.isdir(os.path.join(_root(), "Top")) and os.path.isfile(os.path.join(_root(), "a.txt"))
    assert cl.post("/api/fs/folder", json={"path": "Top", "name": "_to_delete"}).status_code == 200      # only the top is the Trash's

    # an editor may, like everywhere else; somebody who can only look may not
    from onenas import auth
    from fastapi.testclient import TestClient
    from onenas import api
    for name, role in (("Ed", "editor"), ("Vi", "viewer")):
        cl.post("/api/accounts", json={"name": name, "password": PW, "role": role})
    auth.reset_limits()
    ed, vi = TestClient(api.app), TestClient(api.app)
    assert ed.post("/api/login", json={"name": "Ed", "password": PW}).status_code == 200
    assert vi.post("/api/login", json={"name": "Vi", "password": PW}).status_code == 200
    assert ed.post("/api/fs/folder", json={"path": "", "name": "Eds"}).status_code == 200
    assert vi.post("/api/fs/folder", json={"path": "", "name": "Vis"}).status_code == 403
    with db.connect() as c:
        assert c.execute("SELECT count(*) AS n FROM activity WHERE detail = 'Made the folder Top'").fetchone()["n"] == 1


def test_files_and_folders_can_be_moved_to_the_top(cl):
    """The folder chooser's first choice, "Top of the NAS", always failed."""
    a = _file("In/a.txt")
    inner = _file("In/Sub/inner.txt")
    r = cl.post("/api/fs/move", json={"item_ids": [a], "folders": ["In/Sub"], "to": ""})
    assert r.status_code == 200 and r.json() == {"moved": 2, "errors": []}
    assert os.path.isfile(os.path.join(_root(), "a.txt")) and os.path.isfile(os.path.join(_root(), "Sub/inner.txt"))
    assert cl.get(f"/api/items/{a}").json()["path"] == "a.txt" and cl.get(f"/api/items/{inner}").json()["path"] == "Sub/inner.txt"
    assert not os.path.exists(os.path.join(_root(), "In/a.txt")) and not os.path.exists(os.path.join(_root(), "In/Sub"))
    os.makedirs(os.path.join(_root(), "In/Other"))
    assert cl.post("/api/fs/move", json={"folders": ["In/Other"], "to": "/"}).json()["moved"] == 1      # "/" is the top too

    # a move that doesn't say where to is still refused, and moves nothing
    b = _file("In/b.txt")
    assert cl.post("/api/fs/move", json={"item_ids": [b]}).status_code == 400
    assert cl.get(f"/api/items/{b}").json()["path"] == "In/b.txt"
    # the top itself is no folder to move, rename or put in the Trash
    assert cl.post("/api/fs/move", json={"folders": ["", "/"], "to": "In"}).json() == {"moved": 0, "errors": []}
    assert cl.post("/api/fs/trash", json={"folders": ["", "/"]}).json() == {"trashed": 0, "errors": []}
    assert cl.post("/api/fs/rename", json={"path": "", "name": "Mine"}).status_code == 400
    assert sorted(os.listdir(_root())) == ["In", "Other", "Sub", "a.txt"]

    # a thing keeps its name when it moves, so OneNAS's own names are looked for where it would land
    own = _file("In/_originals")                                 # a file that happens to be called that
    for d in ("In/_to_delete", "In/.onenas-versions/objects"):
        os.makedirs(os.path.join(_root(), d))
    r = cl.post("/api/fs/move", json={"item_ids": [own], "folders": ["In/_to_delete", "In/.onenas-versions"], "to": ""}).json()
    assert r["moved"] == 0 and len(r["errors"]) == 3 and all("OneNAS keeps that name for itself" in e for e in r["errors"])
    assert sorted(os.listdir(os.path.join(_root(), "In"))) == [".onenas-versions", "_originals", "_to_delete", "b.txt"]
    assert not os.path.exists(os.path.join(_root(), "_to_delete")) and not os.path.exists(os.path.join(_root(), "_originals"))
    # and what OneNAS names its own working files can't be carried anywhere else either
    os.makedirs(os.path.join(_root(), "Else"))
    assert cl.post("/api/fs/move", json={"folders": ["In/.onenas-versions"], "to": "Else"}).json()["errors"]


# ---------------------------------------------------------------- whose a new file is
def test_uploads_and_versions_put_back_get_the_rights_of_where_they_are(cl, monkeypatch):
    """Both were left as their temporary file was made: for the user OneNAS runs as and nobody else, so the
    NAS's own file sharing and other apps could be refused them."""
    from onenas import db, intake, versions
    for folder, rights, want in (("Private", 0o750, 0o640), ("Shared", 0o775, 0o664), ("Usual", 0o755, 0o644)):
        os.makedirs(os.path.join(_root(), folder))
        os.chmod(os.path.join(_root(), folder), rights)
        assert cl.post(f"/api/fs/upload?path={folder}&name=a.txt", content=b"x").status_code == 200
        assert _mode(f"{folder}/a.txt") == want, f"an upload into a folder with {rights:o} came out as {_mode(f'{folder}/a.txt'):o}"

    # an earlier version that is put back keeps the rights the file had
    for body in (b"%PDF version one", b"%PDF version two, a longer one"):
        doc = _doc("Usual/lease.pdf", body)
        with db.connect() as c:
            assert versions.run_batch(c) == 1
    os.chmod(os.path.join(_root(), "Usual/lease.pdf"), 0o664)
    old = [v["id"] for v in cl.get(f"/api/items/{doc}/versions").json() if not v["current"]]
    assert cl.post(f"/api/items/{doc}/versions/{old[0]}/restore").json()["ok"]
    with open(os.path.join(_root(), "Usual/lease.pdf"), "rb") as f:
        assert f.read() == b"%PDF version one"
    assert _mode("Usual/lease.pdf") == 0o664

    # Where OneNAS doesn't run as root it can't hand a file to the folder's owner. The rights are set all the same.
    def not_root(*a, **k):
        raise PermissionError(errno.EPERM, "Operation not permitted")
    monkeypatch.setattr(os, "chown", not_root)
    mine = _write("Private/b.txt")
    os.chmod(mine, 0o600)
    intake.match_owner(mine, os.path.join(_root(), "Private"))
    assert _mode("Private/b.txt") == 0o640
    assert cl.post("/api/fs/upload?path=Private&name=c.txt", content=b"x").status_code == 200 and _mode("Private/c.txt") == 0o640


# ---------------------------------------------------------------- the Trash
def _trash(cl, *ids, folders=()):
    r = cl.post("/api/fs/trash", json={"item_ids": list(ids), "folders": list(folders)}).json()
    assert r == {"trashed": len(ids) + len(folders), "errors": []}, r


def test_putting_several_back_goes_on_past_one_that_cant_be(cl):
    """Put back stopped at the first one that was gone from the Trash: those before it were back without a word,
    the rest stayed in the Trash, and the only answer was "It's not in the Trash any more"."""
    from onenas import db
    ids = [_file(f"R/{n}.txt") for n in "abcd"]
    _trash(cl, *ids)
    os.unlink(os.path.join(_root(), "_to_delete/R/b.txt"))             # deleted for good meanwhile, on another screen
    _write("R/c.txt/now a folder.txt")                                    # where c.txt was, a folder is now: it gets (2)
    with db.connect() as c:
        db.set_state(c, "scan_requested", "")
    asked = [f"_to_delete/R/{n}.txt" for n in "abcd"]
    r = cl.post("/api/trash/restore", json={"paths": asked})
    assert r.status_code == 200, r.text
    r = r.json()
    assert r["restored"] == 3 and r["paths"] == ["R/a.txt", "R/c (2).txt", "R/d.txt"]
    assert r["errors"] == ["_to_delete/R/b.txt: It's not in the Trash any more"]
    assert all(os.path.isfile(os.path.join(_root(), p)) for p in r["paths"])
    assert os.listdir(os.path.join(_root(), "_to_delete")) == []          # nothing is left in it
    with db.connect() as c:
        assert db.get_state(c, "scan_requested") == "1"                   # the ones put back are read again
    said = [a["detail"] for a in cl.get("/api/activity").json()["rows"]]
    assert "Put back 3 items from the Trash" in said

    # one whose old place can't be made again is told too, and stays in the Trash
    e, f = _file("S/sub/e.txt"), _file("S/f.txt")
    _trash(cl, e, f)
    os.rmdir(os.path.join(_root(), "S/sub"))
    _write("S/sub")                                                       # a file where the folder was
    r = cl.post("/api/trash/restore", json={"paths": ["_to_delete/S/sub/e.txt", "../../etc/passwd", "_to_delete/S/f.txt"]}).json()
    assert r["restored"] == 1 and r["paths"] == ["S/f.txt"] and len(r["errors"]) == 2
    assert r["errors"][0].startswith("_to_delete/S/sub/e.txt: ") and r["errors"][1] == "../../etc/passwd: That isn't in the Trash"
    assert os.path.isfile(os.path.join(_root(), "_to_delete/S/sub/e.txt"))

    # when nothing at all could be put back the answer is the one it always was
    with db.connect() as c:
        db.set_state(c, "scan_requested", "")
    gone = cl.post("/api/trash/restore", json={"paths": ["_to_delete/R/b.txt"]})
    assert gone.status_code == 404 and gone.json()["detail"] == "It's not in the Trash any more"
    assert cl.post("/api/trash/restore", json={"paths": ["../../etc/passwd", "_to_delete/R/b.txt"]}).status_code == 400
    assert cl.post("/api/trash/restore", json={"paths": []}).json() == {"restored": 0, "paths": [], "errors": []}
    with db.connect() as c:
        assert db.get_state(c, "scan_requested") != "1"
    said = [a["detail"] for a in cl.get("/api/activity").json()["rows"] if a["detail"].startswith("Put back")]
    assert sorted(said) == ["Put back 1 item from the Trash", "Put back 3 items from the Trash"]       # nothing about none


# ---------------------------------------------------------------- names a disk can't take
def test_a_name_too_long_for_the_disk_is_refused_with_words(cl, monkeypatch):
    """Names were measured in characters, 200 at most. A disk measures in bytes, 255 at most, and a letter
    outside the Latin alphabet is 2 to 4 of them: such a name passed the check and then failed as a server
    error, an upload only after all of it had been sent."""
    from onenas import files, organize, rename
    emoji, cjk, fits = "\U0001F600" * 200, "\u9577" * 100, "\u9577" * 80           # 800 bytes, 300 and 240
    doc = _file("L/a.txt")
    os.makedirs(os.path.join(_root(), "L/Sub"))

    def refused(r):
        return r.status_code == 400 and r.json()["detail"] == "That name is too long. Use a shorter one."

    def never(*a, **k):
        raise AssertionError("the upload was taken, though its name can't be written")
    for long in (emoji, cjk, "a" * 201):
        assert refused(cl.post("/api/fs/folder", json={"path": "L", "name": long}))
        assert refused(cl.post("/api/fs/rename", json={"item_id": doc, "name": long}))
        assert refused(cl.post("/api/fs/rename", json={"path": "L/Sub", "name": long}))
    with monkeypatch.context() as m:
        m.setattr(files.tempfile, "mkstemp", never)                # refused before any of it is written
        for long in (emoji, cjk):
            assert refused(cl.post("/api/fs/upload", params={"path": "L", "name": long}, content=b"x"))
    assert sorted(os.listdir(os.path.join(_root(), "L"))) == ["Sub", "a.txt"]
    # 240 bytes leave room for " (2)" and for the endings of files being written
    assert cl.post("/api/fs/folder", json={"path": "L", "name": fits}).status_code == 200
    assert cl.post("/api/fs/upload", params={"path": "L", "name": fits[:78] + ".txt"}, content=b"x").status_code == 200
    assert cl.post("/api/fs/rename", json={"item_id": doc, "name": fits[:78] + ".md"}).json()["path"] == f"L/{fits[:78]}.md"
    assert cl.post("/api/fs/rename", json={"item_id": doc, "name": "a.txt"}).status_code == 200

    # Some disks take fewer (an encrypted shared folder: 143 bytes). An upload hears that before it's sent,
    # and the disk's own no is an answer with words as well.
    def no(*a, **k):
        raise OSError(errno.ENAMETOOLONG, "File name too long")
    with monkeypatch.context() as m:
        m.setattr(os, "pathconf", lambda path, name: 143)
        m.setattr(files.tempfile, "mkstemp", never)
        assert refused(cl.post("/api/fs/upload", params={"path": "L", "name": "\u9577" * 48 + ".txt"}, content=b"x"))
    for name, routes in (("mkdir", [("/api/fs/folder", {"path": "L", "name": "New"})]),
                         ("rename", [("/api/fs/rename", {"item_id": doc, "name": "b.txt"}), ("/api/fs/rename", {"path": "L/Sub", "name": "Sub2"})])):
        with monkeypatch.context() as m:
            m.setattr(os, name, no)
            m.setattr(shutil, "move", no)
            for route, body in routes:
                assert refused(cl.post(route, json=body)), (route, body)
    with monkeypatch.context() as m:
        for name in ("link", "rename"):                             # how an upload gets its name (organize.place)
            m.setattr(os, name, no)
        assert refused(cl.post("/api/fs/upload", params={"path": "L", "name": "c.txt"}, content=b"x"))
    assert set(os.listdir(os.path.join(_root(), "L"))) == {"Sub", "a.txt", fits, fits[:78] + ".txt"}    # and nothing half written
    assert cl.get(f"/api/items/{doc}").json()["path"] == "L/a.txt"

    # A name OneNAS makes up is cut to fit, between two characters, and keeps its ending
    made = rename.render("{title}", {"name": "a.pdf", "path": "L/a.pdf", "title": "\u9577" * 200}, 1)
    assert made == "\u9577" * 66                                    # 198 bytes: with its ending and a (2) it fits
    assert rename.render("{title}", {"name": "a.pdf", "path": "L/a.pdf", "title": "x" * 300}, 1) == "x" * 180
    to = organize.build_target({"name": "a.pdf"}, {"suggested_folder": "L", "suggested_name": "\u9577" * 200})
    assert to == "L/" + "\u9577" * 78 + ".pdf" and len(os.path.basename(to).encode()) <= 240
    assert organize.build_target({"name": "a.pdf"}, {"suggested_folder": "L", "suggested_name": "Lease 2026"}) == "L/Lease 2026.pdf"


# ---------------------------------------------------------------- what else a disk refuses
AWAY = "That folder isn't there any more. It may have been moved or renamed just now."


def _no(code):
    """Something the disk is asked, refused for this reason."""
    def no(*a, **k):
        raise OSError(code, os.strerror(code))
    return no


def _said(r):
    return r.status_code, r.json()["detail"]


def test_an_upload_whose_folder_is_renamed_meanwhile_is_told_so(cl, monkeypatch):
    """The folder got another name while a file was on its way into it: a server error without a word, and what had
    arrived, up to 20 GB, stayed in the renamed folder as a hidden file nobody would ever find."""
    from onenas import db, files
    keep = _file("U/keep.txt")

    def renamed(then):
        def first(*a, **k):
            os.rename(os.path.join(_root(), "U"), os.path.join(_root(), "U2"))
            return then(*a, **k)
        return first
    # before the first of it was written, before the last, and when all of it had come
    for where, name in ((files, "_fits"), (files.organize, "_unique"), (os, "link")):
        with monkeypatch.context() as m:
            m.setattr(where, name, renamed(getattr(where, name)))
            assert _said(cl.post("/api/fs/upload", params={"path": "U", "name": "a.txt"}, content=b"x" * 5000)) == (409, AWAY), name
        assert os.listdir(os.path.join(_root(), "U2")) == ["keep.txt"] and not _here("U"), name
        os.rename(os.path.join(_root(), "U2"), os.path.join(_root(), "U"))
    # another folder took the name: that one's left alone too
    with monkeypatch.context() as m:
        def swapped(*a, _real=os.link, **k):
            os.rename(os.path.join(_root(), "U"), os.path.join(_root(), "U2"))
            _write("U/other.txt")
            return _real(*a, **k)
        m.setattr(os, "link", swapped)
        assert _said(cl.post("/api/fs/upload", params={"path": "U", "name": "a.txt"}, content=b"x")) == (409, AWAY)
    assert os.listdir(os.path.join(_root(), "U2")) == ["keep.txt"] and os.listdir(os.path.join(_root(), "U")) == ["other.txt"]
    # and with nothing in the way it's as it was
    assert cl.post("/api/fs/upload", params={"path": "U", "name": "a.txt"}, content=b"x").json()["path"] == "U/a.txt"
    assert cl.post("/api/fs/upload", params={"path": "Nowhere", "name": "a.txt"}, content=b"x").status_code == 400
    with db.connect() as c:
        assert _ids(c)["U/keep.txt"] == keep and "U/a.txt" in _ids(c)


def test_what_the_disk_refuses_is_said_in_words(cl, monkeypatch):
    """A full disk, a drive that can only be read, a folder that OneNAS may not write to: each was a server error
    without a word. None of them is a 403: the phone's photo backup takes that to mean that this account may
    not add files, and stops."""
    from onenas import db, files, organize
    doc = _file("W/a.txt")
    os.makedirs(os.path.join(_root(), "W/Sub"))

    class Full(io.FileIO):              # a file on a disk with no room left
        write = _no(errno.ENOSPC)
    for code, status, words in (
            (errno.ENOSPC, 507, "The NAS is full"), (errno.EDQUOT, 507, "The NAS is full"),
            (errno.EFBIG, 413, "That file is bigger than this drive can take"),
            (errno.EEXIST, 409, "There's already something with that name here"),
            (errno.ENOTDIR, 409, AWAY),
            (errno.EACCES, 500, "The NAS couldn't write there (Permission denied)."),
            (errno.EROFS, 500, "The NAS couldn't write there (Read-only file system).")):
        with monkeypatch.context() as m:
            m.setattr(os, "link", _no(code))
            m.setattr(os, "rename", _no(code))
            assert _said(cl.post("/api/fs/upload", params={"path": "W", "name": "b.txt"}, content=b"x")) == (status, words)
        with monkeypatch.context() as m:
            m.setattr(files.tempfile, "mkstemp", _no(code))
            assert _said(cl.post("/api/fs/upload", params={"path": "W", "name": "b.txt"}, content=b"x")) == (status, words)
        with monkeypatch.context() as m:
            m.setattr(os, "mkdir", _no(code))
            assert _said(cl.post("/api/fs/folder", json={"path": "W", "name": "New"})) == (status, words)
        with monkeypatch.context() as m:
            m.setattr(os, "rename", _no(code))
            m.setattr(shutil, "move", _no(code))
            assert _said(cl.post("/api/fs/rename", json={"item_id": doc, "name": "b.txt"})) == (status, words)
            assert _said(cl.post("/api/fs/rename", json={"path": "W/Sub", "name": "Sub2"})) == (status, words)
    with monkeypatch.context() as m:    # there's no room for all of it
        m.setattr(os, "fdopen", lambda fd, mode: Full(fd, mode))
        assert _said(cl.post("/api/fs/upload", params={"path": "W", "name": "b.txt"}, content=b"x" * 5000)) == (507, "The NAS is full")
    assert sorted(os.listdir(os.path.join(_root(), "W"))) == ["Sub", "a.txt"]           # and nothing half written

    # put back, when none of it can be: the same words. A reason without a number is said as it is
    _trash(cl, _file("W/c.txt"))
    for why, status, words in ((OSError(errno.ENOSPC, "No space left on device"), 507, "The NAS is full"),
                               (OSError("c.txt changed while it was being copied"), 500, "The NAS couldn't write there (c.txt changed while it was being copied)."),
                               (shutil.Error([("/nas/W", "/nas/X", "why")]), 500, "The NAS couldn't write there.")):
        def fails(*a, _why=why):
            raise _why
        with monkeypatch.context() as m:
            m.setattr(organize, "_transfer", fails)
            assert _said(cl.post("/api/trash/restore", json={"paths": ["_to_delete/W/c.txt"]})) == (status, words)
    assert _said(cl.post("/api/trash/restore", json={"paths": ["_to_delete/W/none.txt"]})) == (404, "It's not in the Trash any more")

    # a file that has gone from the disk since the last scan. It's the scan that forgets it, not this
    os.unlink(os.path.join(_root(), "W/a.txt"))
    assert _said(cl.post("/api/fs/rename", json={"item_id": doc, "name": "b.txt"})) == (404, "That file isn't there any more")
    with db.connect() as c:
        assert _ids(c)["W/a.txt"] == doc


def test_the_trash_lists_the_newest_and_counts_everything(cl, monkeypatch):
    """The Trash page listed some 5,000 things, not the newest ones, and didn't say that more were there: its
    count and size were of what it listed, while Empty Trash asked about that number and deleted everything."""
    from onenas import files
    for i in range(12):
        _write(f"_to_delete/T/d{i % 4}/f{i:02d}.txt", b"x" * (i + 1))             # twelve things in four folders, 78 bytes
    _trash(cl, folders=[os.path.dirname(os.path.dirname(os.path.relpath(_write("W/in/a.txt", b"12345"), _root())))])
    day = time.time() - 86400

    def when(full):                     # f00 came in first, f11 last, and the folder W after them all
        name = os.path.basename(full)
        return day + (int(name[1:3]) if name.startswith("f") else 50)
    monkeypatch.setattr(files, "_when", when)
    monkeypatch.setattr(files, "SHOWN", 5, raising=False)
    t = cl.get("/api/trash").json()
    assert [e["path"] for e in t["items"]] == ["_to_delete/W"] + [f"_to_delete/T/d{i % 4}/f{i:02d}.txt" for i in (11, 10, 9, 8)]
    assert t["items"][0]["folder"] and t["items"][0]["files"] == 1 and t["items"][0]["from"] == "W" and not t["items"][1]["folder"]
    assert t["items"][1]["from"] == "T/d3/f11.txt" and t["items"][1]["bytes"] == 12
    assert t["items"][0]["at"] > t["items"][1]["at"] and t["items"][0]["empties"] > t["items"][0]["at"]
    assert (t["total"], t["more"], t["bytes"], t["days"]) == (13, 8, 83, 30)
    assert cl.get("/api/cleanup").json()["trash"] == {"files": 13, "bytes": 83}
    # everything is listed when there's room for it, and "all" is all
    monkeypatch.setattr(files, "SHOWN", 5000)
    t = cl.get("/api/trash").json()
    assert len(t["items"]) == 13 and (t["total"], t["more"], t["bytes"]) == (13, 0, 83)
    assert [e["path"] for e in files.trash_entries()] == [e["path"] for e in t["items"]]
    assert cl.post("/api/trash/delete", json={"all": True}).json() == {"deleted": 13, "bytes": 83}
    assert cl.get("/api/trash").json() == {"items": [], "bytes": 0, "days": 30, "total": 0, "more": 0}


def _listed(cl):
    """What the Trash page lists: where each thing was, and for a folder that went in whole how many files it holds."""
    return sorted((e["from"], e.get("files")) for e in cl.get("/api/trash").json()["items"])


def _here(rel):
    return os.path.exists(os.path.join(_root(), rel))


def _in_the_trash(monkeypatch, days):
    """When things came into the Trash, in days ago: the disk's own dates can't be set. What isn't named is a file
    last touched three years ago, or a folder that has just changed."""
    from onenas import files

    def when(full):
        rel = os.path.relpath(full, _root())
        return time.time() - 86400 * days.get(rel, 1000 if os.path.isfile(full) else 0)
    monkeypatch.setattr(files, "_when", when)
    return days


@pytest.mark.parametrize("left", ["put back", "deleted for good", "emptied", "not at all"])
def test_a_file_from_a_folder_that_was_in_the_trash_before_is_there_as_itself(cl, monkeypatch, left):
    """Once a folder had been in the Trash whole, what was deleted later from a folder of its name was listed as that
    folder, put back inside a new "Folder (2)", and emptied by the folder's date instead of its own."""
    from onenas import files
    for f in ("H/F/a.txt", "H/F/sub/deep.txt"):
        _file(f)
    _trash(cl, folders=["H/F"])
    assert _listed(cl) == [("H/F", 2)]
    if left == "put back":
        assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/H/F"]}).json()["paths"] == ["H/F"]
    elif left == "deleted for good":
        assert cl.post("/api/trash/delete", json={"paths": ["_to_delete/H/F"]}).json()["deleted"] == 1
    elif left == "emptied":
        with monkeypatch.context() as m:
            _in_the_trash(m, {"_to_delete/H/F": 31})
            assert files.empty_old() == 1
    still = [("H/F", 2)] if left == "not at all" else []
    assert _listed(cl) == still

    # two files and a folder from a folder of that name, each as itself
    _trash(cl, _file("H/F/b.txt"), _file("H/F/sub/c.txt"))
    _file("H/F/more/m.txt")
    _trash(cl, folders=["H/F/more"])
    singles = [("H/F/b.txt", None), ("H/F/more", 1), ("H/F/sub/c.txt", None)]
    assert _listed(cl) == still + singles

    # each by its own date: the folder's says nothing about them, nor theirs about the folder
    at = {e["from"]: e["path"] for e in cl.get("/api/trash").json()["items"]}
    assert os.path.dirname(at["H/F/b.txt"]) not in at.values()
    days = _in_the_trash(monkeypatch, {at["H/F/b.txt"]: 1, at["H/F/sub/c.txt"]: 31, at["H/F/more"]: 1})
    if left == "not at all":
        days[at["H/F"]] = 31
    assert files.empty_old() == 1 + len(still)
    assert _listed(cl) == [("H/F/b.txt", None), ("H/F/more", 1)]

    # and back where it was
    r = cl.post("/api/trash/restore", json={"paths": [at["H/F/b.txt"], at["H/F/more"]]}).json()
    assert r["paths"] == ["H/F/b.txt", "H/F/more"] and not r["errors"]
    assert not _here("H/F (2)") and _here("H/F/b.txt") and _here("H/F/more/m.txt") and _listed(cl) == []


def test_what_else_goes_to_the_trash_has_a_place_of_its_own(cl):
    """The searchable copy of a scan that is made the original again went inside such a folder too. And while a file
    called like a folder was in the Trash, nothing from that folder could go there at all: "File exists"."""
    from onenas import db, intake
    i = _file("P/F/scan.pdf", b"%PDF searchable")
    _write("_originals/P/F/scan.jpg")
    with db.connect() as c:
        conv = c.execute("INSERT INTO conversions (item_id, path, original) VALUES (%s, 'P/F/scan.pdf', '_originals/P/F/scan.jpg') RETURNING id",
                         (i,)).fetchone()["id"]
        c.execute("INSERT INTO moves (from_path, to_path) VALUES ('P/F', '_to_delete/P/F')")             # that folder was in the Trash once
        assert intake.restore(c, conv) == "P/F/scan.jpg"
    assert _listed(cl) == [("P/F/scan.pdf", None)]
    path = cl.get("/api/trash").json()["items"][0]["path"]
    assert cl.post("/api/trash/restore", json={"paths": [path]}).json()["paths"] == ["P/F/scan.pdf"]

    _trash(cl, _file("P/notes"))                        # a file without an ending
    _trash(cl, _file("P/notes/x.txt"))                  # now a folder has that name
    assert _listed(cl) == [("P/notes", None), ("P/notes/x.txt", None)]

    # and what goes in again because its Put back was undone in History
    b = _file("Q/F/b.txt")
    _trash(cl, b)
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/Q/F/b.txt"]}).json()["paths"] == ["Q/F/b.txt"]
    back = cl.get("/api/moves").json()[0]
    assert (back["from_path"], back["to_path"]) == ("_to_delete/Q/F/b.txt", "Q/F/b.txt")
    _trash(cl, folders=["Q/F"])
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/Q/F"]}).json()["paths"] == ["Q/F"]
    path = cl.post(f"/api/moves/{back['id']}/undo").json()["path"]
    assert ("Q/F/b.txt", None) in _listed(cl) and _here(path)
    now = cl.get("/api/moves").json()[0]                # its row says which file it is: only a folder's has no number
    assert (now["from_path"], now["to_path"], now["item_id"]) == ("Q/F/b.txt", path, b)
    assert cl.post("/api/trash/restore", json={"paths": [path]}).json()["paths"] == ["Q/F/b.txt"]

    long = "n" * 250                                    # a folder made somewhere else may have as long a name as the disk takes
    _trash(cl, folders=[os.path.dirname(os.path.relpath(_write(f"P/{long}/a.txt"), _root()))])
    _trash(cl, _file(f"P/{long}/b.txt"))
    assert (f"P/{long}/b.txt", None) in _listed(cl)


def test_the_hourly_emptying_never_takes_a_folder_for_its_files(cl, monkeypatch):
    """A folder that goes into the Trash whole has the day it went in; the files in it keep dates of long before.
    Taken for single files they'd be deleted for good at the next hour, not after Trash days."""
    from onenas import files, organize
    days = _in_the_trash(monkeypatch, {})

    def goes(name="F"):                 # a folder with old files in it, to the Trash whole. Where it is there
        before = {e["path"] for e in cl.get("/api/trash").json()["items"]}
        for f in ("old.txt", "sub/older.txt"):
            _file(f"E/{name}/{f}")
        _trash(cl, folders=[f"E/{name}"])
        (new,) = {e["path"] for e in cl.get("/api/trash").json()["items"]} - before
        return new

    def safe(*places):                  # each is one thing on the list, and the emptying leaves it as it is
        assert _listed(cl) == [("E/F", 2)] * len(places)
        assert files.empty_old() == 0
        assert all(_here(f"{p}/old.txt") and _here(f"{p}/sub/older.txt") for p in places)
    first = goes()
    days[first] = 29                    # its days aren't over
    safe(first)
    second = goes()                     # another one of that name, beside it
    days[second] = 10
    safe(first, second)
    assert cl.post("/api/trash/restore", json={"paths": [first]}).json()["paths"] == ["E/F"]       # and one of them is put back
    safe(second)
    third = goes()                      # it goes in once more, to where it was
    assert third == first
    safe(second, third)

    # a put-back that fails half way: to another drive a folder is copied, and then the one in the Trash goes file by file
    def half(src, dst, tmp):
        shutil.copytree(src, dst)
        os.unlink(os.path.join(src, "old.txt"))
        raise OSError(errno.EIO, "Input/output error")
    with monkeypatch.context() as m, contextlib.suppress(OSError):
        m.setattr(organize, "_transfer", half)
        cl.post("/api/trash/restore", json={"paths": [third]})
    assert _listed(cl) == [("E/F", 1), ("E/F", 2)]
    assert files.empty_old() == 0 and _here(f"{third}/sub/older.txt")

    # when its own days are over it goes, whole, and nothing else does
    days[third] = 31
    assert files.empty_old() == 1 and not _here(third)
    safe(second)


def test_a_folder_is_safe_from_the_first_moment_it_is_in_the_trash(cl, monkeypatch):
    """The emptying read the moves first and then looked at the disk, and a folder's move was written down after it
    was done: one that went in during the emptying, or that the server stopped at, was single files with old
    dates to it, and deleted for good within the hour."""
    from onenas import db, files, organize
    _trash(cl, _file("E/early.txt"))
    _in_the_trash(monkeypatch, {"_to_delete/E/early.txt": 1})
    real, did = os.walk, []

    def walk(top, *a, **k):             # while the list is being made, a folder goes in further on
        for step in real(top, *a, **k):
            yield step
            if not did and str(top).endswith("_to_delete"):
                did.append(_file("E/F/old.txt"))
                _trash(cl, folders=["E/F"])
    with monkeypatch.context() as m:
        m.setattr(os, "walk", walk)
        assert files.empty_old() == 0 and did
    assert _here("_to_delete/E/F/old.txt") and _listed(cl) == [("E/F", 1), ("E/early.txt", None)]

    move = organize._transfer
    _file("E/G/old.txt")
    # one of its files was in the Trash by itself once, and is there no more: that says nothing about the folder
    _trash(cl, _file("E/G/again.txt"))
    cl.post("/api/trash/restore", json={"paths": ["_to_delete/E/G/again.txt"]})

    def gone(*a):
        raise RuntimeError("the server stopped here")
    with monkeypatch.context() as m:
        m.setattr(organize, "_transfer", lambda *a: (move(*a), gone()))
        m.setattr(organize, "_record_surely", gone)             # nothing that comes after the move is done
        with pytest.raises(RuntimeError):
            cl.post("/api/fs/trash", json={"folders": ["E/G"]})
    assert _listed(cl) == [("E/F", 1), ("E/G", 2), ("E/early.txt", None)]
    assert files.empty_old() == 0 and _here("_to_delete/E/G/old.txt") and _here("_to_delete/E/G/again.txt")

    # one that couldn't be moved leaves no word of a move that wasn't made
    _file("E/H/old.txt")

    def cant(src, dst, tmp):
        raise PermissionError(errno.EACCES, "Permission denied")
    with monkeypatch.context() as m:
        m.setattr(organize, "_transfer", cant)
        r = cl.post("/api/fs/trash", json={"folders": ["E/H"]}).json()
    assert r["trashed"] == 0 and len(r["errors"]) == 1 and _here("E/H/old.txt")
    with db.connect() as c:
        assert not c.execute("SELECT 1 FROM moves WHERE from_path = 'E/H'").fetchone()

    # one no move tells of: somebody moved it into _to_delete over the network
    _write("J/in/old.txt")
    os.rename(os.path.join(_root(), "J"), os.path.join(_root(), "_to_delete/J"))
    assert files.empty_old() == 0 and _here("_to_delete/J/in/old.txt")


def test_a_folder_put_into_the_trash_by_hand_keeps_its_days_whatever_was_there_before(cl, monkeypatch):
    """A folder that somebody moves into _to_delete over the network waits out its days from then on, old files and all.
    One of its files that had been in the Trash by itself once was taken for that one still, by the move of long
    ago, and deleted for good at the next hour. So was a folder in it that had been there whole."""
    from onenas import db, files
    names = ("back.txt", "undone.txt", "emptied.txt", "never.txt")
    ids = {n: _file(f"N/{n}") for n in names}
    _file("N/sub/deep.txt")
    _trash(cl, *(ids[n] for n in names[:3]), folders=["N/sub"])
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/N/back.txt", "_to_delete/N/sub"]}).json()["restored"] == 2
    with db.connect() as c:
        went = {r["to_path"]: r["id"] for r in c.execute("SELECT id, to_path FROM moves WHERE to_path LIKE '%%to_delete/%%'")}
        c.execute("UPDATE moves SET moved_at = now() - interval '2000 days' WHERE id = %s", (went["_to_delete/N/emptied.txt"],))
    assert cl.post(f"/api/moves/{went['_to_delete/N/undone.txt']}/undo").json() == {"path": "N/undone.txt"}
    days = _in_the_trash(monkeypatch, {"_to_delete/N/emptied.txt": 2000, "_to_delete/N": 2000})
    assert files.empty_old() == 1 and not _here("_to_delete/N")           # its days were over
    _write("N/emptied.txt", b"another one, of three years ago")

    os.rename(os.path.join(_root(), "N"), os.path.join(_root(), "_to_delete/N"))
    days.clear()
    days["_to_delete/N/sub"] = 1000                                       # when it was put back
    assert _listed(cl) == [("N/back.txt", None), ("N/emptied.txt", None), ("N/never.txt", None), ("N/sub", 1), ("N/undone.txt", None)]
    assert files.empty_old() == 0 and all(_here(f"_to_delete/N/{n}") for n in (*names, "sub/deep.txt"))
    days["_to_delete/N"] = 29
    assert files.empty_old() == 0
    days["_to_delete/N"] = 31                                             # and then all of it goes
    assert files.empty_old() == 5 and not _here("_to_delete/N")


def test_a_name_that_is_not_text_does_not_stop_the_emptying(cl, monkeypatch):
    """A file from an old system can have bytes in its name that aren't UTF-8. The database takes no such name, and
    asking it about one is an error: the rest is emptied all the same."""
    from onenas import files, organize
    _trash(cl, _file("E/a.txt"))
    _in_the_trash(monkeypatch, {"_to_delete/E/a.txt": 31, "_to_delete/E": 31})
    entries = files._entries

    def with_one():                     # not every disk can hold such a name, so the list is told of it
        yield {"path": "_to_delete/caf\udce9.txt", "from": "caf\udce9.txt", "folder": False, "bytes": 1, "at": 1.0}
        yield from entries()
    monkeypatch.setattr(files, "_entries", with_one)
    assert files.empty_old() == 1 and not _here("_to_delete/E/a.txt")


def test_what_was_put_in_such_a_folder_before_is_listed_as_itself_too(cl, monkeypatch):
    """What an older OneNAS left: files from a folder of that name, inside the place the folder had in the Trash. The
    emptying took them by the folder's date, and still never does so before it."""
    from onenas import db, files

    def as_before(rel, body=b"x"):      # to the Trash the way it was done until 0.23.13
        i, to = _file(rel, body), "_to_delete/" + rel
        os.makedirs(os.path.join(_root(), os.path.dirname(to)), exist_ok=True)
        os.rename(os.path.join(_root(), rel), os.path.join(_root(), to))
        with db.connect() as c:
            c.execute("INSERT INTO moves (item_id, from_path, to_path) VALUES (%s, %s, %s)", (i, rel, to))
            c.execute("DELETE FROM items WHERE id = %s", (i,))
        return to
    for n in ("back", "gone", "there"):
        _file(f"{n}/a.txt")
        _trash(cl, folders=[n])
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/back"]}).json()["restored"] == 1
    assert cl.post("/api/trash/delete", json={"paths": ["_to_delete/gone"]}).json()["deleted"] == 1
    for n in ("back", "gone", "there"):
        as_before(f"{n}/b.txt")
    as_before("back/sub/c.txt")
    os.makedirs(os.path.join(_root(), "_to_delete/gone/sub"))
    _file("gone/sub/d.txt")
    os.rename(os.path.join(_root(), "gone/sub"), os.path.join(_root(), "_to_delete/gone/sub"))        # and a folder of its own
    with db.connect() as c:
        c.execute("INSERT INTO moves (from_path, to_path) VALUES ('gone/sub', '_to_delete/gone/sub')")
    # the folder that is still there keeps what was put in it: it went in whole, and goes back whole
    assert _listed(cl) == [("back/b.txt", None), ("back/sub/c.txt", None), ("gone/b.txt", None), ("gone/sub", 1), ("there", 2)]

    # the later of its own date and the folder's, which is what the emptying went by
    days = _in_the_trash(monkeypatch, {"_to_delete/back/b.txt": 40, "_to_delete/back/sub/c.txt": 40, "_to_delete/back": 5,
                                       "_to_delete/gone/b.txt": 40, "_to_delete/gone/sub": 3, "_to_delete/gone": 33, "_to_delete/there": 10})
    at = {e["from"]: e for e in cl.get("/api/trash").json()["items"]}
    left = {k: round((datetime.fromisoformat(e["empties"]).timestamp() - time.time()) / 86400) for k, e in at.items()}
    assert left == {"back/b.txt": 25, "back/sub/c.txt": 25, "gone/b.txt": -3, "gone/sub": 27, "there": 20}       # and the page says so
    assert files.empty_old() == 1 and _listed(cl) == [("back/b.txt", None), ("back/sub/c.txt", None), ("gone/sub", 1), ("there", 2)]
    days["_to_delete/back"] = 31
    os.unlink(os.path.join(_root(), "back/a.txt"))
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/back/sub/c.txt"]}).json()["paths"] == ["back/sub/c.txt"]
    assert files.empty_old() == 1 and _listed(cl) == [("gone/sub", 1), ("there", 2)]
    os.rmdir(os.path.join(_root(), "there"))
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/there"]}).json()["paths"] == ["there"]
    assert _here("there/a.txt") and _here("there/b.txt")


# ---------------------------------------------------------------- folders and their names
def test_a_folder_moved_to_where_it_is_keeps_its_name(cl):
    """A folder moved into the folder it's in already was renamed: "Plain" became "Plain (2)". And a folder
    that did need a number got it before its last dot, as a file does: "v1.2" became "v1 (2).2"."""
    here = os.path.join(_root(), "X")
    f, g = _file("X/v1.2/f.txt"), _file("X/Plain/g.txt")
    r = cl.post("/api/fs/move", json={"folders": ["X/v1.2", "X/Plain"], "to": "X"}).json()
    assert sorted(os.listdir(here)) == ["Plain", "v1.2"] and r == {"moved": 0, "errors": []}
    assert cl.get(f"/api/items/{f}").json()["path"] == "X/v1.2/f.txt" and cl.get(f"/api/items/{g}").json()["path"] == "X/Plain/g.txt"
    _file("Top.d/t.txt")
    assert cl.post("/api/fs/move", json={"folders": ["Top.d"], "to": ""}).json() == {"moved": 0, "errors": []}
    assert os.path.isdir(os.path.join(_root(), "Top.d"))
    # one that really meets its name: the number goes at the end, and what's inside is the same files still
    h = _file("Y/v1.2/h.txt")
    assert cl.post("/api/fs/move", json={"folders": ["Y/v1.2"], "to": "X"}).json() == {"moved": 1, "errors": []}
    assert sorted(os.listdir(here)) == ["Plain", "v1.2", "v1.2 (2)"]
    assert cl.get(f"/api/items/{h}").json()["path"] == "X/v1.2 (2)/h.txt"
    # the same in the Trash, and on the way back
    _trash(cl, folders=["X/v1.2"])
    _file("X/v1.2/again.txt")
    _trash(cl, folders=["X/v1.2"])
    assert sorted(e["path"] for e in cl.get("/api/trash").json()["items"]) == ["_to_delete/X/v1.2", "_to_delete/X/v1.2 (2)"]
    _write("X/v1.2/a third.txt")
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/X/v1.2"]}).json()["paths"] == ["X/v1.2 (3)"]
    assert os.path.isfile(os.path.join(here, "v1.2 (3)/f.txt"))
    # a file's number stays before its ending
    doc = _file("X/a.b.txt")
    _trash(cl, doc)
    _write("X/a.b.txt")
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/X/a.b.txt"]}).json()["paths"] == ["X/a.b (2).txt"]


def test_a_file_renamed_to_another_ending_becomes_that_kind_of_file(cl):
    """Rename gave a file its new path and name and left its ending in the index as it was: report.txt renamed
    to report.html stayed a document for good, in filters and previews and in what was kept of it."""
    from onenas import db, versions

    def row(i):
        with db.connect() as c:
            r = c.execute("SELECT ext, kind, status FROM items WHERE id = %s", (i,)).fetchone()
        return r["ext"], r["kind"], r["status"]

    def read(i):                        # the worker has read it
        with db.connect() as c:
            c.execute("UPDATE items SET status = 'done' WHERE id = %s", (i,))

    def last_move(i):
        with db.connect() as c:
            return c.execute("SELECT id FROM moves WHERE item_id = %s ORDER BY id DESC LIMIT 1", (i,)).fetchone()["id"]
    a = _file("K/a.txt", b"<b>x</b>")
    assert row(a) == (".txt", "document", "done")
    assert cl.post("/api/fs/rename", json={"item_id": a, "name": "a.HTML"}).json()["path"] == "K/a.HTML"
    assert row(a) == (".html", "code", "new")                   # and it's read again, as what it is now
    assert cl.get(f"/api/items/{a}").json()["kind"] == "code"
    read(a)
    assert cl.post("/api/fs/rename", json={"item_id": a, "name": "b.html"}).status_code == 200
    assert row(a) == (".html", "code", "done")                  # another name of the same kind: nothing to read again
    assert cl.post("/api/fs/rename", json={"item_id": a, "name": "notes"}).status_code == 200
    assert row(a) == (None, "other", "new")
    # Undo in History gives it back its old name, and what it was with it
    read(a)
    assert cl.post(f"/api/moves/{last_move(a)}/undo").json() == {"path": "K/b.html"}
    assert row(a) == (".html", "code", "new")

    # A suggestion approved under another name does the same. Only a file without an ending can get one that way.
    bare = _file("K/letter")
    with db.connect() as c:
        sid = c.execute("""INSERT INTO suggestions (item_id, from_path, to_path, reason, confidence)
                           VALUES (%s, 'K/letter', 'K/Filed/letter', 'test', 0.9) RETURNING id""", (bare,)).fetchone()["id"]
    assert cl.post(f"/api/suggestions/{sid}/approve", json={"to_path": "K/Filed/letter.md"}).json() == {"to_path": "K/Filed/letter.md"}
    assert row(bare) == (".md", "document", "new")
    read(bare)
    assert cl.post(f"/api/moves/{last_move(bare)}/undo").json() == {"path": "K/letter"}
    assert row(bare) == (None, "other", "new")

    # What was kept of a document before it got another ending can still be opened and put back
    doc = _doc("K/n.txt", b"version one")
    with db.connect() as c:
        assert versions.run_batch(c) == 1
    assert _doc("K/n.txt", b"version two, and longer") == doc
    with db.connect() as c:
        assert versions.run_batch(c) == 1
    assert cl.post("/api/fs/rename", json={"item_id": doc, "name": "n.md"}).status_code == 200
    kept = cl.get(f"/api/items/{doc}/versions").json()
    assert [v["current"] for v in kept] == [True, False]
    old = cl.get(f"/api/items/{doc}/versions/{kept[1]['id']}/file")
    assert old.status_code == 200 and old.content == b"version one"
    assert cl.post(f"/api/items/{doc}/versions/{kept[1]['id']}/restore").json()["ok"]
    with open(os.path.join(_root(), "K/n.md"), "rb") as f:
        assert f.read() == b"version one"
    assert [v["current"] for v in cl.get(f"/api/items/{doc}/versions").json()] == [True, False]
