"""A NAS that ran 0.26.0, or something older, for a year and is updated to this version: what that one left behind, in the
database and on the disk, is taken up as it was meant."""
import os

import pytest

from conftest import client, reset_db


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    """Signed in as the owner, with a NAS folder of its own."""
    reset_db()
    t = client(addons=())
    from onenas import config
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    return t


def _write(rel, body=b"x"):
    from onenas import config
    full = os.path.join(config.DATA_ROOT, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(body)
    return full


def _rows(sql, *args):
    from onenas import db
    with db.connect() as c:
        cur = c.execute(sql, args)
        return cur.fetchall() if cur.description else []


# ---------------------------------------------------------------- moves that 0.26.0 was stopped in the middle of
def test_an_original_that_was_going_back_as_0_26_0_was_stopped_keeps_its_tags(cl):
    """The update came just as the photo of a letter had gone back in place of its searchable copy. 0.26.0's note of that
    names no row of the index: whose it is, only the copy's own record says. Without it the photo was listed as a new
    file, and the tags went with the copy."""
    from onenas import db, organize, scanner
    _write("Docs/Letter.pdf", b"the searchable copy")
    with db.connect() as c:
        iid = scanner.index_one(c, "Docs/Letter.pdf")
        c.execute("UPDATE items SET tags = ARRAY['mine'], status = 'done' WHERE id = %s", (iid,))
        conv = c.execute("INSERT INTO conversions (item_id, path, original) VALUES (%s, 'Docs/Letter.pdf', '_originals/Docs/Letter.jpg') RETURNING id", (iid,)).fetchone()["id"]
    # the copy is in the Trash and the original in its place already: only that wasn't recorded yet
    os.renames(os.path.join(cl_root(), "Docs/Letter.pdf"), os.path.join(cl_root(), "_to_delete/Docs/Letter.pdf"))
    _write("Docs/Letter.jpg", b"the photo of the letter")
    _rows("INSERT INTO moving (what, from_path, to_path, ref) VALUES ('unconvert', '_originals/Docs/Letter.jpg', 'Docs/Letter.jpg', %s)", conv)
    with db.connect() as c:
        assert organize.recover(c) == 1
        scanner.scan(c)
    assert [(r["id"], r["path"], r["tags"]) for r in _rows("SELECT id, path, tags FROM items")] == [(iid, "Docs/Letter.jpg", ["mine"])]
    assert _rows("SELECT 1 FROM conversions WHERE id = %s AND restored_at IS NOT NULL", conv) and not _rows("SELECT 1 FROM moving")


def cl_root():
    from onenas import config
    return config.DATA_ROOT


# ---------------------------------------------------------------- pages that were quick
def test_a_search_that_finds_nothing_does_not_read_every_file_for_an_account_kept_to_folders(cl, monkeypatch):
    """Before it offers another spelling, Search asks whether any file the account may see has the word as typed. For an
    account kept to some folders the database took that for a reason to read every file there is, with all its words."""
    import psycopg
    from fastapi.testclient import TestClient

    from onenas import api
    _rows("""INSERT INTO items (path, name, ext, size, status, text_content)
             SELECT (ARRAY['Documents/', 'Photos/2019/', 'Music/'])[1 + g %% 3] || 'File ' || g || '.pdf', 'File ' || g || '.pdf', '.pdf', 1000, 'done',
                    (SELECT string_agg('w' || (g * k) %% 4999, ' ') FROM generate_series(1, 90) k) FROM generate_series(1, 20000) g""")
    _rows("ANALYZE items")
    pw = "Another-Horse-77-Battery"
    assert cl.post("/api/accounts", json={"name": "Lim", "password": pw, "role": "viewer", "folders": ["Documents"]}).status_code == 200
    lim = TestClient(api.app)
    assert lim.post("/api/login", json={"name": "Lim", "password": pw}).status_code == 200
    asked, real = [], psycopg.Cursor.execute
    with monkeypatch.context() as m:
        m.setattr(psycopg.Cursor, "execute", lambda self, q, p=None, **k: (asked.append((q, p)), real(self, q, p, **k))[1])
        r = lim.get("/api/search?q=zzzxqj")
    assert r.status_code == 200 and r.json()["results"] == []
    (q, p), = [x for x in asked if "AS hit" in str(x[0])]
    plan = "\n".join(x["QUERY PLAN"] for x in _rows("EXPLAIN " + q, *p))
    assert "Seq Scan on items" not in plan, plan


def test_a_file_that_goes_does_not_have_every_decision_and_every_move_read_for_it(cl):
    """What OneNAS knows of a file goes with it into the Trash and comes back with it, and Review's history shows the move of
    each decision. After a year there are tens of thousands of both: they were read from end to end for each single file."""
    whole = _rows("""SELECT c.conrelid::regclass::text AS tab FROM pg_constraint c
                     WHERE c.contype = 'f' AND c.confrelid IN ('items'::regclass, 'suggestions'::regclass)
                       AND NOT EXISTS (SELECT 1 FROM pg_index i WHERE i.indrelid = c.conrelid AND i.indkey[0] = c.conkey[1])""")
    assert {r["tab"] for r in whole} <= {"playlist_items", "library_progress"}          # these two never have many rows
