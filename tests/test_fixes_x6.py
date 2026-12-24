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
