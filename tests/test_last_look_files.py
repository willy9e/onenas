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
