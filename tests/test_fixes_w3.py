"""Faults found by reading and using the web app's pages: Analytics, Review, Duplicates, moving in,
importing, automations, a file's details, Music, the Map and the PDF tools. Where the fault is in the
page itself (app/web/src, which has no tests of its own) the test reads the page's source."""
import os
import re
import shutil

import pytest

from conftest import ROOT, client, reset_db


@pytest.fixture()
def cl():
    from onenas import config
    reset_db()
    for d in ("W3", "_to_delete/W3"):
        shutil.rmtree(os.path.join(config.DATA_ROOT, d), ignore_errors=True)
    os.makedirs(os.path.join(config.DATA_ROOT, "W3"))
    return client(addons=())


def _page(name):
    """A page of the web app, as it is written."""
    with open(os.path.join(ROOT, "app", "web", "src", name), encoding="utf-8") as f:
        return f.read()


def _one(sql, *a):
    from onenas import db
    with db.connect() as c:
        return c.execute(sql, a).fetchone()


# ---------------------------------------------------------------- after a restore: folders that moved in a chain
def _restored(index, disk):
    """As a restore leaves it: the index knows `index` (path -> tag), this NAS has the files in `disk`."""
    from onenas import changes, config, db
    for rel in disk:
        full = os.path.join(config.DATA_ROOT, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        open(full, "w").write("x")
    with db.connect() as c:
        c.execute("DELETE FROM items")
        for p, tag in index.items():
            c.execute("INSERT INTO items (path, name, tags, status) VALUES (%s, %s, %s, 'done')", (p, p.rsplit("/", 1)[1], [tag]))
        db.set_state(c, "move_waiting", "1"); changes.hold(c, "restored", by="move")


def test_the_one_that_made_room_is_told_first(cl):
    """Photos is Pictures now, and Pictures is Old pictures. Told Pictures first, each file keeps its
    own tags. This is how the iPhone app tells them, one at a time; the web page tells them all at once."""
    _restored({"W3/Photos/a.jpg": "mine", "W3/Pictures/b.jpg": "theirs"}, ["W3/Pictures/a.jpg", "W3/Old pictures/b.jpg"])
    for old, new in (("W3/Pictures", "W3/Old pictures"), ("W3/Photos", "W3/Pictures")):
        assert cl.post("/api/move/folder", json={"from": old, "to": new}).status_code == 200
    assert _one("SELECT tags FROM items WHERE path = 'W3/Pictures/a.jpg'")["tags"] == ["mine"]
    assert _one("SELECT tags FROM items WHERE path = 'W3/Old pictures/b.jpg'")["tags"] == ["theirs"]
    assert _one("SELECT count(*) AS n FROM items")["n"] == 2


def test_move_page_tells_a_folder_once():
    js = _page("movein.ts")
    ready = js[js.index("mvReady:"):js.index("} satisfies Actions")]
    # all in one request, by the names the backup had, so the order the page lists them in doesn't matter
    assert ready.count('"/api/move/folder"') == 1 and "pairs: told.map(" in ready
    # Pressed twice it goes once, and whatever happens the page is drawn again from what the NAS has now: a
    # folder told a second time takes along what has since come to its name
    assert "if (telling) return;" in ready
    assert re.search(r"finally \{[^}]*await redraw\(\)", ready)
