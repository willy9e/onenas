"""Fixes to what leaves the NAS to somebody who shouldn't have it: files a browser would run as a page,
the folders the AI is told of, mail subjects, what a browser keeps after signing out, marked pictures."""
import io
import os
import shutil
import zipfile
from datetime import datetime, timezone

import pytest

from conftest import TEST_PASSWORD, client, reset_db

OTHER = "Another-Strong-Pass-88"


def _sweep():
    """What these tests put under the data folder (and the home folders other tests left there)."""
    from onenas import config
    for n in os.listdir(config.DATA_ROOT) if os.path.isdir(config.DATA_ROOT) else []:
        if n.startswith(("X6", "Users", "_to_delete", ".onenas-versions")):
            shutil.rmtree(os.path.join(config.DATA_ROOT, n), ignore_errors=True)


@pytest.fixture()
def cl():
    reset_db()
    _sweep()
    yield client(addons=())
    _sweep()


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _file(rel, body=b"x", **cols):
    """A file on the NAS and in the index, as a scan and the reader would leave it."""
    from onenas import db, extract
    full = _full(rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(body)
    st = os.stat(full)
    cols = {"path": rel, "name": os.path.basename(rel), "ext": os.path.splitext(rel)[1].lower() or None, "size": st.st_size, "status": "done",
            "mtime": datetime.fromtimestamp(st.st_mtime, timezone.utc), "hash": extract.file_hash(full, st.st_size), **cols}
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id", list(cols.values())).fetchone()["id"]


# ---------------------------------------------------------------- files a browser would run as a page
PAGE = b"<script xmlns='http://www.w3.org/1999/xhtml'>alert(document.domain)</script>"


def test_a_file_a_browser_would_run_is_only_ever_saved(cl):
    """The rule went by the end of the name, and what the browser is told by all of it: page.html.gz went out as a
    web page to be shown, and the scripts in it would have run as whoever opened it."""
    from onenas import db, versions
    saved = {"page.html.gz": "text/html", "page.HTML.bz2": "text/html", "drawing.svgz": "image/svg+xml", "logo.svg.gz": "image/svg+xml",
             "sheet.xsl": "application/", "graph.rdf": "application/", "code.mjs": "text/javascript", "a.html": "text/html", "b.svg": "image/svg+xml"}
    shown = {"lease.pdf": "application/pdf", "notes.txt": "text/plain", "table.csv.gz": "text/csv", "photo.jpg": "image/jpeg", "clip.mp4": "video/mp4"}
    odd = {"aa:page.html?x.txt": ""}                # what this one is told to be depends on the Python: a page, or text
    ids = {n: _file(f"X6/Shared/{n}", PAGE) for n in (*saved, *shown, *odd)}
    aid = cl.post("/api/albums", json={"name": "Trip", "items": list(ids.values())}).json()["id"]
    link = cl.post("/api/shares", json={"path": "X6/Shared", "days": 1}).json()["url"].split("/s/")[1]
    with db.connect() as c:
        for i in ids.values():
            assert versions.save_current(c, c.execute("SELECT * FROM items WHERE id = %s", (i,)).fetchone())
    kept = {n: cl.get(f"/api/items/{i}/versions").json()[0]["id"] for n, i in ids.items()}

    def ask(name, url, as_it_is=True, **params):
        r = cl.get(url, params=params)
        assert r.status_code == 200 and r.content == PAGE and r.headers["x-content-type-options"] == "nosniff", (url, r.headers)
        how, told = r.headers["content-disposition"].split(";")[0], r.headers["content-type"]
        if as_it_is:
            assert told.startswith({**saved, **shown, **odd}[name]), (url, name, told)
        if name in odd:
            assert how == ("attachment" if told.startswith("text/html") else "inline"), (url, name, told, how)
        else:
            assert how == ("attachment" if name in saved else "inline"), (url, name, told, how)
    for name, i in ids.items():
        ask(name, f"/api/file/{i}")
        ask(name, f"/api/albums/{aid}/file/{i}")
        ask(name, f"/s/{link}/f/{i}")
        if name not in odd:
            ask(name, f"/api/items/{i}/versions/{kept[name]}/file", as_it_is=False)        # sent as the ending it was kept under
    # and in a locked folder
    assert cl.post("/api/locked", json={"path": "X6/Shared"}).status_code == 200
    assert cl.post("/api/locked/open", json={"password": TEST_PASSWORD}).status_code == 200
    for name in (*saved, *shown):
        ask(name, "/api/locked/file", path=f"X6/Shared/{name}")


def test_a_comics_page_is_a_picture_whatever_its_name_says(cl):
    """The same in the reader: the end of its name makes a file in a comic a page of it, and it was sent as what the whole name says."""
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("1.jpg", b"one")
        z.writestr("aa:page.svg?2.jpg", b"<svg xmlns='http://www.w3.org/2000/svg' onload='alert(1)'/>")
        z.writestr("3.PNG", b"three")
    i = _file("X6/comic.cbz", b.getvalue())
    told = [cl.get(f"/api/library/comic/{i}/{n}").headers["content-type"] for n in range(3)]
    assert sorted(told) == ["image/jpeg", "image/jpeg", "image/png"], told


# ---------------------------------------------------------------- the Document editor's save
@pytest.fixture()
def ed(cl, monkeypatch, tmp_path):
    monkeypatch.setenv("STATE_DIR", str(tmp_path))
    return client(addons=("docedit",))


def _editor_saves(ed, monkeypatch, item_id, data):
    """What the editor's server does when a document it has open is saved: it says so, and OneNAS fetches it there."""
    from addon_docedit import docedit
    cfg = ed.get(f"/api/docedit/config/{item_id}").json()["config"]
    monkeypatch.setattr(docedit, "_fetch_edited", lambda url: data)
    said = {"key": cfg["document"]["key"], "status": 6, "url": "http://x/office/cache/files/out.txt", "users": ["owner"]}
    return ed.post(cfg["editorConfig"]["callbackUrl"].replace(docedit.SELF, ""), json={**said, "token": docedit.jwt_sign(said)})


def _kept(cl, item_id):
    return sorted(cl.get(f"/api/items/{item_id}/versions/{v['id']}/file").content for v in cl.get(f"/api/items/{item_id}/versions").json())


def test_the_document_editor_keeps_a_file_onenas_hasnt_read_again_yet(ed, monkeypatch):
    from onenas import db, scanner, versions
    doc = _file("X6/Docs/plan.txt", b"first draft")
    with db.connect() as c:
        assert versions.run_batch(c) == 1
        open(_full("X6/Docs/plan.txt"), "wb").write(b"second draft, written over the share")
        scanner.scan(c, sub="X6/Docs")                  # seen to have changed, and not read again yet: no checksum
        assert c.execute("SELECT hash, status FROM items WHERE id = %s", (doc,)).fetchone() == {"hash": None, "status": "new"}
    assert _editor_saves(ed, monkeypatch, doc, b"third draft, from the editor").json() == {"error": 0}
    assert open(_full("X6/Docs/plan.txt"), "rb").read() == b"third draft, from the editor"
    assert _kept(ed, doc) == [b"first draft", b"second draft, written over the share"]


def test_the_document_editor_doesnt_write_over_a_file_it_couldnt_keep(ed, monkeypatch):
    from onenas import versions
    doc = _file("X6/Docs/plan.txt", b"an afternoon's work")
    now = lambda: (open(_full("X6/Docs/plan.txt"), "rb").read(), os.listdir(_full("X6/Docs")))

    def full_disk(*a):
        raise OSError(28, "No space left on device")
    for cant in (full_disk, lambda *a: False):          # False: it's being written at this very moment
        monkeypatch.setattr(versions, "_save_object", cant)
        assert _editor_saves(ed, monkeypatch, doc, b"edited").json() == {"error": 1}        # the editor says it couldn't save
        assert now() == (b"an afternoon's work", ["plan.txt"])
        monkeypatch.undo()
    # and when it can again, it does
    assert _editor_saves(ed, monkeypatch, doc, b"edited").json() == {"error": 0}
    assert now() == (b"edited", ["plan.txt"]) and _kept(ed, doc) == [b"an afternoon's work"]


def test_a_save_of_the_document_editor_that_fails_leaves_nothing_behind(ed, monkeypatch):
    """What was written of it stayed beside the document under a hidden name, which scans skip: nobody would ever
    have seen it, or cleared it."""
    from addon_docedit import docedit
    from onenas import db
    doc = _file("X6/Docs/plan.txt", b"as it was")
    real = os.replace

    def replace(src, dst, **k):
        if os.path.basename(src).startswith(".onenas-edit-"):
            raise OSError(28, "No space left on device")
        return real(src, dst, **k)
    monkeypatch.setattr(os, "replace", replace)
    with db.connect() as c, pytest.raises(OSError):
        docedit.save_bytes(c, doc, b"edited")
    assert os.listdir(_full("X6/Docs")) == ["plan.txt"] and open(_full("X6/Docs/plan.txt"), "rb").read() == b"as it was"
    assert _editor_saves(ed, monkeypatch, doc, b"edited").json() == {"error": 1}
    said = [a["detail"] for a in ed.get("/api/activity").json()["rows"] if a["kind"] == "edit"]
    assert said[0] == "Couldn't save X6/Docs/plan.txt from the document editor: No space left on device. The file is as it was"
