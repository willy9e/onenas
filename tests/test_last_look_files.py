"""The last look before a release at files and what OneNAS knows of them: moves, the Trash, putting back, undo."""
import os

import pytest
from conftest import client, reset_db


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    """Signed in as the owner, with a NAS folder of its own. What's put back is known again by the time the answer comes."""
    from onenas import config, files, memo
    reset_db()
    t = client(addons=())
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "TRASH_DAYS", 30)
    monkeypatch.setattr(files, "_finish_soon", files._finish)
    memo.forget()
    yield t
    memo.forget()


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _rows(sql, *a):
    from onenas import db
    with db.connect() as c:
        return c.execute(sql, a).fetchall()


def _read(rel):
    with open(_full(rel)) as f:
        return f.read()


def _new(rel, body):
    """A file that has just come, with a tag that says which one it is. Its number."""
    from onenas import db, scanner
    os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
    with open(_full(rel), "w") as f:
        f.write(body)
    with db.connect() as c:
        scanner.scan(c)
        return c.execute("UPDATE items SET tags = ARRAY[%s] WHERE path = %s RETURNING id", (body, rel)).fetchone()["id"]


def _known():
    return {r["id"]: (r["path"], r["tags"]) for r in _rows("SELECT id, path, tags FROM items")}


def _file_it(cl, i, to="Bills"):
    """Move a file, as from Browse. The number of its row in History."""
    r = cl.post("/api/fs/move", json={"item_ids": [i], "to": to})
    assert r.status_code == 200 and r.json()["moved"] == 1, r.text
    return _rows("SELECT max(id) AS id FROM moves")[0]["id"]


# A scanner calls every scan the same, so another file soon has the name that one had for a while
@pytest.mark.parametrize("gone", ["renamed", "in the Trash"])
def test_undo_leaves_the_next_file_of_that_name_alone(cl, gone):
    os.makedirs(_full("Bills"))
    first = _new("Inbox/scan.txt", "the first")
    old = _file_it(cl, first)
    if gone == "renamed":
        r = cl.post("/api/fs/rename", json={"item_id": first, "name": "Duke.txt"})
    else:
        r = cl.post("/api/fs/trash", json={"item_ids": [first]})
    assert r.status_code == 200, r.text
    second = _new("Inbox/scan.txt", "the second")
    new = _file_it(cl, second)
    before = _known()
    assert before[second] == ("Bills/scan.txt", ["the second"])

    r = cl.post(f"/api/moves/{old}/undo")                       # the row of the first
    assert r.status_code == 409 and "another one has its name" in r.json()["detail"], r.text
    assert _read("Bills/scan.txt") == "the second" and not os.path.exists(_full("Inbox/scan.txt")) and _known() == before
    assert [m["undone_at"] for m in _rows("SELECT undone_at FROM moves WHERE id = %s", old)] == [None]

    assert cl.post(f"/api/moves/{new}/undo").status_code == 200         # its own goes back, and then the way is free for the first
    assert _known()[second] == ("Inbox/scan.txt", ["the second"])
    assert _file_it(cl, second, "")
    last = next(m["id"] for m in cl.get("/api/moves").json() if not m["undone_at"] and (m["to_path"] == "Bills/Duke.txt" or m["to_path"].startswith("_to_delete/")))
    for row in (last, old):
        assert cl.post(f"/api/moves/{row}/undo").status_code == 200, row
    assert _known() == {first: ("Inbox/scan.txt", ["the first"]), second: ("scan.txt", ["the second"])} and _read("Inbox/scan.txt") == "the first"


def test_undo_in_review_leaves_the_next_file_of_that_name_alone(cl):
    from onenas import db, organize
    os.makedirs(_full("Bills"))
    first, asked = _new("Inbox/scan.txt", "the first"), []
    for n in range(2):
        i = first if not n else _new("Inbox/scan.txt", "the second")
        with db.connect() as c:
            asked.append(c.execute("INSERT INTO suggestions (item_id, from_path, to_path, confidence, reason) VALUES (%s, 'Inbox/scan.txt', 'Bills/scan.txt', 0.9, 'x') RETURNING id", (i,)).fetchone()["id"])
            assert organize.approve(c, asked[n]) == "Bills/scan.txt"
        if not n:
            assert cl.post("/api/fs/rename", json={"item_id": i, "name": "Duke.txt"}).status_code == 200
    before = _known()
    r = cl.post(f"/api/suggestions/{asked[0]}/undo")
    assert r.status_code == 409 and "another one has its name" in r.json()["detail"], r.text
    r = cl.post("/api/suggestions/undo", json={"ids": [asked[0]]}).json()
    assert (r["done"], r["skipped"]) == (0, 1) and "another one has its name" in r["why"][0]["reason"]
    assert _known() == before and _read("Bills/scan.txt") == "the second"
    r = cl.post("/api/suggestions/undo", json={"filter": {"status": "approved"}}).json()          # the second's is the newer one: it goes back, the first stays
    assert (r["done"], r["moved_back"], r["skipped"]) == (1, 1, 1)
    assert _known() == {first: ("Bills/Duke.txt", ["the first"]), i: ("Inbox/scan.txt", ["the second"])}


def test_a_folder_in_the_trash_is_the_same_whatever_its_capitals(cl):
    """On a disk that takes "One" for "one" (a shared folder made for Windows) the Trash has one folder for both."""
    a, b = _new("Docs/one/a.txt", "a"), _new("Docs/one/b.txt", "b")
    if not os.path.exists(_full("docs")):
        pytest.skip("this disk tells capitals from small letters")
    bin_it = lambda **what: cl.post("/api/fs/trash", json=what)
    listed = lambda: {e["path"]: e["from"] for e in cl.get("/api/trash").json()["items"]}
    assert bin_it(item_ids=[a]).json()["trashed"] == 1
    assert cl.post("/api/fs/rename", json={"path": "Docs/one", "name": "One"}).status_code == 200
    assert bin_it(item_ids=[b]).json()["trashed"] == 1
    assert listed() == {"_to_delete/Docs/one/a.txt": "Docs/one/a.txt", "_to_delete/Docs/one/b.txt": "Docs/One/b.txt"}
    assert cl.post("/api/trash/restore", json={"paths": list(listed())}).json()["restored"] == 2
    assert _known() == {a: ("Docs/One/a.txt", ["a"]), b: ("Docs/One/b.txt", ["b"])} and not _rows("SELECT path FROM trash_kept")

    # A folder that went in whole is one thing: nothing of the next one with its name is put inside it, where no list shows it
    assert bin_it(folders=["Docs/One"]).json()["trashed"] == 1
    c = _new("Docs/one/c.txt", "c")
    assert bin_it(item_ids=[c]).json()["trashed"] == 1
    assert listed() == {"_to_delete/Docs/One": "Docs/One", "_to_delete/Docs/one (2)/c.txt": "Docs/one/c.txt"}


@pytest.mark.parametrize("what", ["its folder", "its name", "both", "its folder, and it was put back", "a folder that was put back"])
def test_undo_takes_what_got_other_capitals_since(cl, what):
    """On such a disk it's still there by the name that's in History, and OneNAS knows it by the new one."""
    i, ask = _new("Inbox/scan.txt", "the first"), lambda url, **body: cl.post(url, json=body)
    if not os.path.exists(_full("inbox")):
        pytest.skip("this disk tells capitals from small letters")
    if "put back" in what:
        folder = what.startswith("a folder")
        assert ask("/api/fs/trash", **({"folders": ["Inbox"]} if folder else {"item_ids": [i]})).json()["trashed"] == 1
        place = "_to_delete/Inbox" if folder else "_to_delete/Inbox/scan.txt"
        assert ask("/api/trash/restore", paths=[place]).json()["restored"] == 1
        row = _rows("SELECT max(id) AS id FROM moves")[0]["id"]
        assert ask("/api/fs/rename", path="Inbox", name="INBOX").status_code == 200
    elif what == "both":            # and it's the file's own new capitals that are undone
        assert ask("/api/fs/rename", item_id=i, name="Scan.txt").status_code == 200
        row = _rows("SELECT max(id) AS id FROM moves WHERE to_path = 'Inbox/Scan.txt'")[0]["id"]
        assert ask("/api/fs/rename", path="Inbox", name="INBOX").status_code == 200
    else:
        os.makedirs(_full("Bills"))
        row = _file_it(cl, i)
        if what == "its name":
            assert ask("/api/fs/rename", item_id=i, name="Scan.txt").status_code == 200
        else:
            assert ask("/api/fs/rename", path="Bills", name="BILLS").status_code == 200
    assert (r := ask(f"/api/moves/{row}/undo")).status_code == 200, r.text
    if "put back" in what:
        assert not _known() and not os.path.exists(_full("Inbox/scan.txt"))
        there = [e["path"] for e in cl.get("/api/trash").json()["items"]]
        assert ask("/api/trash/restore", paths=there).json()["restored"] == 1
    assert [(k, path.lower(), tags) for k, (path, tags) in _known().items()] == [(i, "inbox/scan.txt", ["the first"])]
    assert os.path.basename(_known()[i][0]) in os.listdir(_full("Inbox")) and _read("Inbox/scan.txt") == "the first"


def test_what_belongs_to_one_file_is_found_without_going_through_everybodys(cl):
    """A file's row that goes (into the Trash, or with a scan) takes its suggestions along, and each of those is looked for among all
    moves there ever were, as each line of Review's History is. A NAS where a lot was filed has tens of thousands of both."""
    found = {(r["of"], r["by"]) for r in _rows("""SELECT i.indrelid::regclass::text AS of, a.attname AS by
                                                  FROM pg_index i JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = i.indkey[0]""")}
    assert {("suggestions", "item_id"), ("moves", "suggestion_id")} <= found


def test_earlier_versions_wait_for_the_backup_that_knows_of_them(cl):
    """On a new NAS the files are there first, with what was kept of their earlier versions, then OneNAS with an empty database, and then
    the backup is put back. Copies that nothing points to were cleared in OneNAS's first minute."""
    from datetime import datetime, timedelta, timezone

    from onenas import db, versions
    kept = versions.obj_path("ab" + "12" * 19, ".txt")
    store, before = os.path.split(kept)
    os.makedirs(store)
    with open(kept, "w") as f:
        f.write("the lease as it was in spring")
    os.utime(kept, (1_780_000_000,) * 2)
    with db.connect() as c:
        assert versions.collect(c) == 0 and os.listdir(store) == [before]           # before the first scan
        i = _new("Docs/lease.txt", "the lease as it is now")
        c.execute("UPDATE items SET status = 'done', hash = %s WHERE id = %s", ("cd" + "34" * 19, i))
        assert versions.collect(c) == 0 and os.listdir(store) == [before]           # and after it, when it knows some files
        # a month on nobody has put one back: then it goes, as what nothing points to does
        db.set_state(c, "changes_since", (datetime.now(timezone.utc) - timedelta(days=31)).isoformat())
        assert versions.collect(c) == 1 and os.listdir(store) == []


def test_earlier_versions_are_left_until_the_first_scan_after_a_restore(cl):
    """A backup of last week doesn't know the versions kept since, and what was here before it can be gone back to. From "My files are
    here" to the end of the scan it asks for, the copies that nothing points to were cleared all the same."""
    from onenas import db, scanner, versions
    i = _new("Docs/lease.txt", "the lease as it is now")
    kept = versions.obj_path("ab" + "12" * 19, ".txt")
    os.makedirs(os.path.dirname(kept))
    with open(kept, "w") as f:
        f.write("the lease as it was this morning")
    os.utime(kept, (os.path.getmtime(kept) - 60,) * 2)
    with db.connect() as c:
        # as backup.sh leaves it: a database that is old, and waits
        c.execute("UPDATE items SET added_at = now() - interval '300 days' WHERE id = %s", (i,))
        db.set_state(c, "move_waiting", "1")
        assert cl.post("/api/move/ready", json={}).json() == {"ok": True}
        assert versions.collect(c) == 0 and os.path.exists(kept)
        scanner.scan(c)
        assert versions.collect(c) == 0 and os.path.exists(kept)
