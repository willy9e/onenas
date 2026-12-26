"""A NAS that ran 0.26.0, or something older, for a year and is updated to this version: what that one left behind, in the
database and on the disk, is taken up as it was meant."""
import json
import os

import pytest

from conftest import client, reset_db
from test_fixes_z10 import ALL, _account, _made_of, _ok, _shown, ad  # noqa: F401  (ad is a fixture: a NAS with the add-ons)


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


# ---------------------------------------------------------------- settings that 0.26.0 read its own way
@pytest.mark.parametrize("said", ["Shared drives/The whole family/What each of us keeps for himself alone/Everybody's private folders",
                                  "Shared drives/The whole family/What is only for the one whose name is on it and nobody else"])
def test_private_folders_under_a_long_path_stay_private_after_the_update(cl, said):
    """0.26.0 went by the first 80 letters of where the private folders are to be, whatever was typed, and that's where they are.
    This version read all of it: what each had in there was in a folder like any other from the update on, open to every account."""
    from onenas import accounts, config, db, scanner, setup
    was = said[:80]                                                                 # the second one with a space at its end
    ann, vic = _account(cl, "Ann"), _account(cl, "Vic", "viewer")
    with db.connect() as c:
        setup._save(c, "homes_folder", said)
        c.execute("DELETE FROM state WHERE key = 'migrated_homes_folder'")          # as 0.26.0 leaves it
        _write(f"{was}/Ann/diary.txt")
        db.init()                                                                   # the first start of this version
        config.refresh(c, max_age=0)
        accounts.ensure_homes()
        scanner.scan(c)
        iid = c.execute("SELECT id FROM items WHERE path = %s", (f"{was}/Ann/diary.txt",)).fetchone()["id"]
    assert [x.get(f"/api/items/{iid}").status_code for x in (ann, vic)] == [200, 404]
    assert config.HOMES_FOLDER == was and sorted(os.listdir(os.path.join(cl_root(), was))) == ["Ann", "Vic"]
    with db.connect() as c:                                     # one that's as long and was saved in this version is read whole, at each start
        setup._save(c, "homes_folder", said)
        db.init()
        config.refresh(c, max_age=0)
    assert config.HOMES_FOLDER == said


# ---------------------------------------------------------------- a backup that 0.26.0 made, put back into this version
def test_what_was_made_of_a_private_paper_stays_private_after_a_backup_from_before_the_update(ad, tmp_path, monkeypatch):  # noqa: F811
    """What this version keeps in the database for its add-ons is made when they're loaded, as OneNAS starts. A backup from before the
    update takes the database's place while OneNAS runs: until its next start, everybody was shown the recipe of a private paper that
    went into the Trash."""
    from onenas import backups, movein
    kid = _account(ad, "Kid")
    doc, rec, trip = _made_of(ad, "Users/Dad")
    for t in ("recipes", "travel_bookings"):                    # as 0.26.0 had them
        _rows(f"DROP TRIGGER {t}_gone_trg ON items")
    monkeypatch.setattr(backups, "STATE_DIR", str(tmp_path / "said"))
    os.mkdir(tmp_path / "said")
    with open(tmp_path / "said" / "restore-status.json", "w") as f:             # as backup.sh says it once the backup is in place
        json.dump({"state": "swapped", "message": "Restored", "items": 2, "at": "2026-12-25T03:00:00Z"}, f)
    movein._finish()
    assert movein.status()["state"] == "done"
    _ok(ad.post("/api/fs/trash", json={"item_ids": [doc, rec]}))
    assert (_shown(kid, trip), _shown(ad, trip)) == ([], ALL)


def test_a_volume_whose_files_are_in_a_plain_folder_on_the_new_nas_is_a_folder_there(cl):
    """The old NAS had a second volume, added as Films. The new one is a single big one, and the files were copied into the same folders
    as before, as the page says. Films counted as a volume that isn't connected all the same, for good: what was put in there from then
    on was never found, and the way out of that, taking the volume off the list, forgot its files with their tags."""
    from onenas import db, scanner, storage
    for n in range(3):
        _write(f"Films/{n}.mkv")
    _write("Letters/a.txt")
    with db.connect() as c:
        scanner.scan(c)
        c.execute("UPDATE items SET tags = ARRAY['mine'] WHERE path LIKE 'Films/%'")
        db.set_state(c, "drives", json.dumps([{"path": "/volume2", "name": "Films", "uuid": "AAAA-1111"}, {"path": "/volume3", "name": "Stick"}, {"path": "/volume4", "name": "Music"}]))
        c.execute("INSERT INTO items (path, name, ext, size, status) VALUES ('Music/song.mp3', 'song.mp3', '.mp3', 9, 'done')")
        db.set_state(c, "move_waiting", "1")                    # as backup.sh leaves a backup that it has put in place
    _write("Films/made on the new NAS.mkv")
    assert cl.post("/api/move/ready", json={"anyway": True}).status_code == 200
    with db.connect() as c:                                     # one that nothing is known of, or whose files aren't here, is waited for as ever
        assert [d["name"] for d in storage.configured(c)] == ["Stick", "Music"]
        scanner.scan(c)
    assert {r["path"]: r["tags"] for r in _rows("SELECT path, tags FROM items")} == {
        **{f"Films/{n}.mkv": ["mine"] for n in range(3)}, "Films/made on the new NAS.mkv": [], "Letters/a.txt": [], "Music/song.mp3": []}
