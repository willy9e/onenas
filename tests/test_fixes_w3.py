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


# ---------------------------------------------------------------- Analytics: "Show them" shows what the card counts
MB, GB = 1024 ** 2, 1024 ** 3


def _file(rel, **cols):
    """A file on the NAS and in the index, as if it had been read. `size` is what the index says, not what's on disk."""
    from onenas import config, db
    full = os.path.join(config.DATA_ROOT, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    open(full, "wb").write(b"x")
    cols = {"path": rel, "name": os.path.basename(rel), "ext": os.path.splitext(rel)[1].lower(), "status": "done", "size": 1, **cols}
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id",
                         list(cols.values())).fetchone()["id"]


def _show_them(title):
    """The search a "Show them" link on Analytics opens, read from the page: its parameters."""
    js = _page("analytics.ts")
    link = re.search(re.escape(f'"{title}"') + r'.*"#/search\?(.*), "Show them"\]', js)[1]
    link = re.sub(r'" \+ encodeURIComponent\((\w+)\)$', lambda m: re.search(rf'const {m[1]} = "([^"]*)"', js)[1] + '"', link)   # a list with a name
    link = re.sub(r'" \+ encodeURIComponent\("([^"]*)"\)$', r'\1"', link)
    assert link.endswith('"') and "${" not in link, link
    return dict(p.split("=", 1) for p in link[:-1].split("&"))


def test_search_takes_several_endings(cl):
    for name in ("a.dmg", "b.ISO", "c.deb", "d.pdf"):
        _file(f"W3/{name}")
    found = lambda ext: sorted(r["name"] for r in cl.get("/api/search", params={"folder": "W3", "ext": ext}).json()["results"])
    assert found(".dmg,.iso, deb") == ["a.dmg", "b.ISO", "c.deb"]
    assert found("pdf") == found(".PDF") == ["d.pdf"]                   # one ending, with its dot or without, as before
    assert found("mp3,") == [] and found("nope") == []
    assert cl.get("/api/facets", params={"folder": "W3", "ext": ".dmg,.iso"}).json()["kind"] == [{"v": "archive", "n": 2}]


def test_show_them_lists_the_installers_the_card_counts(cl):
    from onenas import analytics, memo
    for i, ext in enumerate(analytics.INSTALLER_EXT):
        _file(f"W3/setup{i}{ext}", size=(i + 1) * MB)
    _file("W3/notes.pdf", size=50 * MB)
    memo.forget()                                                        # Analytics keeps its numbers for two minutes
    card = cl.get("/api/analytics").json()["index"]["cleanup"]["installers"]
    assert card["files"] == len(analytics.INSTALLER_EXT) == 8
    link = _show_them("Installers and disk images")
    r = cl.get("/api/search", params=link).json()
    assert r["total"] == card["files"], f"the card counts {card['files']}, its link shows {r['total']}: {link}"
    assert {"." + e.strip().lstrip(".") for e in link["ext"].split(",")} == set(analytics.INSTALLER_EXT)
    assert [x["name"] for x in r["results"]][:2] == ["setup7.rpm", "setup6.deb"]            # the biggest first: they're there to be cleared


def test_show_them_lists_only_the_large_videos_largest_first(cl):
    from onenas import memo
    for name, size in (("clip.mp4", 5 * MB), ("film.mkv", 3 * GB), ("long.mp4", 7 * GB), ("disk.iso", 9 * GB)):
        _file(f"W3/{name}", size=size)
    memo.forget()
    card = cl.get("/api/analytics").json()["index"]["cleanup"]["big_videos"]
    assert card["files"] == 2
    link = _show_them("Large videos (over 1 GB)")
    r = cl.get("/api/search", params=link).json()
    assert [x["name"] for x in r["results"]] == ["long.mp4", "film.mkv"], f"its link shows other files than the card counts: {link}"
    assert r["total"] == card["files"]


def test_links_to_search_ask_for_an_order_it_knows():
    """An order the search doesn't know isn't refused: it lists the newest first, which is how "sort=size" went unseen."""
    from onenas.routes.common import SORTS
    src = os.path.join(ROOT, "app", "web", "src")
    asked = {(name, m[1]) for name in sorted(os.listdir(src)) if name.endswith(".ts")
             for m in re.finditer(r'#/search\?[^"`\s]*?\bsort=(\w+)', _page(name))}
    assert ("home.ts", "newest") in asked                                # it does find them
    assert not {a for a in asked if a[1] not in (*SORTS, "relevance")}
