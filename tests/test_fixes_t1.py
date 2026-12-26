"""What OneNAS knows about a file waits with it in the Trash, and comes back with it: its marks and details, its
places in albums and playlists, its reminders, the people named in it, its earlier versions."""
import logging
import os
import shutil
import threading
import time
from datetime import datetime, timezone

import pytest
from conftest import client, look_at_trash, reset_db


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    """Signed in as the owner, with a NAS folder of its own. In the one the test files share, others leave files of
    theirs, and a scan here would list those too."""
    from onenas import config, memo
    reset_db()
    t = client(addons=())
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "TRASH_DAYS", 30)
    memo.forget()
    os.makedirs(_full("T1"))
    yield t
    memo.forget()


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _rows(sql, *a):
    from onenas import db
    with db.connect() as c:
        return c.execute(sql, a).fetchall()


def _run(sql, *a):
    from onenas import db
    with db.connect() as c:
        c.execute(sql, a)


def _scan():
    from onenas import db, scanner
    with db.connect() as c:
        scanner.scan(c)


def _write(rel, body=b"x"):
    os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
    with open(_full(rel), "wb") as f:
        f.write(body)


def _hanging():
    """Every table whose rows go when their file's row does."""
    return [r["t"] for r in _rows("""SELECT conrelid::regclass::text AS t FROM pg_constraint
                                     WHERE contype = 'f' AND confrelid = 'items'::regclass AND confdeltype = 'c' ORDER BY 1""")]


def _known(rel):
    """A file on the disk with all that OneNAS can know about one. Its number."""
    from onenas import db, extract, versions
    _write(rel, f"what {rel} holds".encode())
    st = os.stat(_full(rel))
    vec = lambda n: "[" + ",".join(["0.25"] * n) + "]"
    with db.connect() as c:
        it = c.execute("""INSERT INTO items (path, name, ext, size, mtime, hash, status, sensitive, sensitive_by, tags, category, title, correspondent,
                                             doc_type, amount, doc_date, expires, locked, text_content, summary, meta, phash, sharp, faces_checked, embedding, added_at)
                          VALUES (%s, %s, '.jpg', %s, %s, %s, 'done', true, 'you', '{beach,"two words"}', 'Home', 'By the "sea"', 'Ana', 'letter', 12.5,
                                  '2026-03-01', '2027-03-01', true, %s, 'A day out.', '{"geo:lat": 35.05, "nested": {"a": null}}', -5, 0.1, true, %s, '2024-02-03 04:05:06.789+00')
                          RETURNING id, path, ext, hash, size, mtime""",
                       (rel, os.path.basename(rel), st.st_size, datetime.fromtimestamp(st.st_mtime, timezone.utc),
                        extract.file_hash(_full(rel), st.st_size), "sand and sun\n" * 50, vec(768))).fetchone()
        i = it["id"]
        assert versions.save_current(c, it)
        new = lambda sql, *a: c.execute(sql + " RETURNING id", a).fetchone()["id"]
        album = new("INSERT INTO albums (name, owner, cover) VALUES ('Summer', 'owner', %s)", i)
        tune = new("INSERT INTO playlists (name) VALUES ('Evenings')")
        ana = new("INSERT INTO people (name) VALUES ('Ana')")
        rule = new("INSERT INTO automations (name, match, actions) VALUES ('Letters', '{}', '{}')")
        watch = new("INSERT INTO saved_searches (name, params, watch) VALUES ('From Ana', '{}', true)")
        for sql, *a in (("INSERT INTO album_items (album_id, item_id, added_at) VALUES (%s, %s, '2025-01-02')", album, i),
                        ("INSERT INTO playlist_items (playlist_id, item_id, pos) VALUES (%s, %s, 7)", tune, i),
                        ("INSERT INTO play_positions (item_id, position) VALUES (%s, 12.25)", i),
                        ("INSERT INTO reminders (item_id, text, on_date) VALUES (%s, 'write back', '2027-01-05'), (%s, '', NULL)", i, i),
                        ("INSERT INTO faces (item_id, box, embedding, person_id, manual) VALUES (%s, '{0.1,0.2,0.3,0.4}', %s, %s, true), (%s, '{0,0,1,1}', %s, NULL, false)",
                         i, vec(128), ana, i, vec(128)),
                        ("INSERT INTO image_vectors (item_id, embedding, tagged) VALUES (%s, %s, true)", i, vec(512)),
                        ("INSERT INTO integrity_issues (item_id, path, expected, found, resolved) VALUES (%s, %s, 'a', 'b', 'accepted')", i, rel),
                        ("INSERT INTO suggestions (item_id, from_path, to_path, status) VALUES (%s, %s, 'Elsewhere/x.jpg', 'rejected')", i, rel),
                        ("INSERT INTO automation_runs (automation_id, item_id, matched, said) VALUES (%s, %s, true, 'an alert')", rule, i),
                        ("INSERT INTO library (item_id, kind, path, title, grp, genres) VALUES (%s, 'book', %s, 'A book', 'g', '{Sea,Sun}')", i, rel),
                        ("INSERT INTO library_progress (who, item_id, position) VALUES ('owner', %s, 0.5)", i),
                        ("INSERT INTO listen_progress (who, item_id, position, duration) VALUES ('owner', %s, 31.5, 600)", i),
                        ("INSERT INTO watch_told (item_id, search_id) VALUES (%s, %s)", i, watch)):
            c.execute(sql, a)
    return i


def _knows(i):
    """All the database has on a file: its row (but for where it is and when it was last looked at) and every row that hangs on it."""
    row = _rows("SELECT to_jsonb(i) - '{path,name,seen_at,updated_at}'::text[] AS r FROM items i WHERE id = %s", i)
    return row and row[0]["r"], {t: [r["r"] for r in _rows(f"SELECT to_jsonb(x) AS r FROM {t} x WHERE item_id = %s ORDER BY to_jsonb(x)::text", i)]
                                 for t in _hanging()}


def _renamed(known, old, new):
    """What's known about a file (_knows), when its home folder has got another name since: what was suggested for it says so too."""
    row, more = known
    return row, {**more, "suggestions": [{**s, **{c: s[c].replace(f"Users/{old}/", f"Users/{new}/") for c in ("from_path", "to_path")}} for s in more["suggestions"]]}


def _at(rel):
    r = _rows("SELECT id FROM items WHERE path = %s", rel)
    return r[0]["id"] if r else None


def _kept():
    return sorted(r["path"] for r in _rows("SELECT path FROM trash_kept"))


def _trash(cl, *ids, folders=()):
    r = cl.post("/api/fs/trash", json={"item_ids": list(ids), "folders": list(folders)}).json()
    assert r == {"trashed": len(ids) + len(folders), "errors": []}, r


def _restore(cl, *paths):
    r = cl.post("/api/trash/restore", json={"paths": list(paths)})
    assert r.status_code == 200, r.text
    assert r.json()["errors"] == []
    return r.json()["paths"]


def _collect():
    from onenas import db, versions
    with db.connect() as c:
        return versions.collect(c)


# ---------------------------------------------------------------- there and back
def test_a_file_put_back_is_as_onenas_knew_it(cl):
    """It came back bare: a picture marked sensitive wasn't marked any more, and its tags, album, reminders, people
    and earlier versions were gone, however short its stay in the Trash."""
    i = _known("T1/Family/pic.jpg")
    before = _knows(i)
    assert before[0]["sensitive"] and all(before[1].values()), "a table that hangs on files has no row here: add one to _known"
    version = cl.get(f"/api/items/{i}/versions").json()[0]["id"]

    _trash(cl, i)
    assert _at("T1/Family/pic.jpg") is None and os.path.isfile(_full("_to_delete/T1/Family/pic.jpg"))
    assert cl.get(f"/api/items/{i}").status_code == 404                    # it's nowhere to be seen while it's in there
    _collect()                                                            # the daily tidying of earlier versions

    assert _restore(cl, "_to_delete/T1/Family/pic.jpg") == ["T1/Family/pic.jpg"]
    assert _at("T1/Family/pic.jpg") == i                                  # at once, with the number it had
    assert _knows(i) == before
    seen = cl.get(f"/api/items/{i}").json()
    assert seen["sensitive"] and seen["tags"] == ["beach", "two words"] and seen["title"] == 'By the "sea"'
    album = _rows("SELECT id FROM albums")[0]["id"]
    assert [x["id"] for x in cl.get(f"/api/albums/{album}").json()["items"]] == [i]
    assert cl.get(f"/api/items/{i}/versions/{version}/file").content == b"what T1/Family/pic.jpg holds"
    assert _kept() == []                                                  # nothing is kept twice

    # the next scan finds nothing new or changed in it
    _run("INSERT INTO state (key, value) VALUES ('changes_since', '2026-01-01') ON CONFLICT (key) DO NOTHING")
    _scan()
    assert _at("T1/Family/pic.jpg") == i and _knows(i) == before
    assert _rows("SELECT kind, path FROM file_events") == []


def test_a_folder_put_back_is_as_onenas_knew_it(cl):
    ids = {rel: _known(rel) for rel in ("T1/My_trip/a.jpg", "T1/My_trip/Day 2/b.jpg", "T1/Myxtrip/other.jpg")}
    before = {rel: _knows(i) for rel, i in ids.items()}
    _write("T1/My_trip/not indexed yet.txt")
    _trash(cl, folders=["T1/My_trip"])
    assert _at("T1/My_trip/a.jpg") is None and _at("T1/Myxtrip/other.jpg") == ids["T1/Myxtrip/other.jpg"]
    _collect()
    assert _restore(cl, "_to_delete/T1/My_trip") == ["T1/My_trip"]
    for rel, i in ids.items():
        assert _at(rel) == i and _knows(i) == before[rel], rel
    assert _kept() == [] and _at("T1/My_trip/not indexed yet.txt") is None
    _scan()
    assert _at("T1/My_trip/not indexed yet.txt")

    # its name was taken meanwhile: everything in it is where the folder is now
    _trash(cl, folders=["T1/My_trip"])
    _write("T1/My_trip/a.jpg", b"another one")
    _scan()
    other = _at("T1/My_trip/a.jpg")
    assert _restore(cl, "_to_delete/T1/My_trip") == ["T1/My_trip (2)"]
    assert _at("T1/My_trip/a.jpg") == other and _at("T1/My_trip (2)/a.jpg") == ids["T1/My_trip/a.jpg"]
    assert _at("T1/My_trip (2)/Day 2/b.jpg") == ids["T1/My_trip/Day 2/b.jpg"]
    assert _knows(ids["T1/My_trip/a.jpg"]) == before["T1/My_trip/a.jpg"]

    # one file out of a folder that went in whole
    _trash(cl, folders=["T1/My_trip (2)"])
    assert _restore(cl, "_to_delete/T1/My_trip (2)/Day 2/b.jpg") == ["T1/My_trip (2)/Day 2/b.jpg"]
    assert _knows(_at("T1/My_trip (2)/Day 2/b.jpg")) == before["T1/My_trip/Day 2/b.jpg"]
    assert _kept() == ["_to_delete/T1/My_trip (2)/a.jpg", "_to_delete/T1/My_trip (2)/not indexed yet.txt"]     # the others still wait


def test_undo_in_history_brings_it_back_too_and_can_itself_be_undone(cl):
    i = _known("T1/pic.jpg")
    before = _knows(i)
    last = lambda: _rows("SELECT id FROM moves ORDER BY id DESC LIMIT 1")[0]["id"]
    _trash(cl, i)
    went = last()
    assert cl.post(f"/api/moves/{went}/undo").json() == {"path": "T1/pic.jpg"}
    assert _at("T1/pic.jpg") == i and _knows(i) == before and _kept() == []

    # put back from the Trash page, and that undone: it's in the Trash again, with all that's known about it
    _trash(cl, i)
    _restore(cl, "_to_delete/T1/pic.jpg")
    assert cl.post(f"/api/moves/{last()}/undo").json() == {"path": "_to_delete/T1/pic.jpg"}
    assert _rows("SELECT path FROM items") == []
    _scan()
    _collect()
    _restore(cl, "_to_delete/T1/pic.jpg")
    assert _at("T1/pic.jpg") == i and _knows(i) == before


def test_a_decision_in_review_can_still_be_undone_after_the_trash(cl):
    from onenas import db, organize
    i = _known("T1/In/scan.jpg")
    os.makedirs(_full("T1/Letters"))
    _run("UPDATE suggestions SET status = 'pending', to_path = 'T1/Letters/scan.jpg'")
    sid = _rows("SELECT id FROM suggestions")[0]["id"]
    with db.connect() as c:
        assert organize.approve(c, sid) == "T1/Letters/scan.jpg"
    _trash(cl, i)
    _restore(cl, "_to_delete/T1/Letters/scan.jpg")
    assert [(r["id"], r["status"], r["can_undo"]) for r in cl.get("/api/suggestions/history").json()["rows"]] == [(sid, "approved", True)]
    r = cl.post(f"/api/suggestions/{sid}/undo")
    assert r.status_code == 200, r.text
    assert _at("T1/In/scan.jpg") == i and os.path.isfile(_full("T1/In/scan.jpg"))


# ---------------------------------------------------------------- gone for good
def test_what_is_kept_goes_when_the_file_is_deleted_for_good(cl, monkeypatch):
    from onenas import changes, config, db, files
    a, b, c_, d, e = (_known(f"T1/{n}.jpg") for n in "abcde")
    f = _known("T1/F_x/f.jpg")
    _known("T1/Fxx/g.jpg")
    copies = lambda: sum(len(fs) for _, _, fs in os.walk(_full(".onenas-versions")))
    assert copies() == 7
    _trash(cl, a, b, c_, d, folders=["T1/F_x", "T1/Fxx"])
    assert len(_kept()) == 6 and _collect() == 0

    # by hand, a file and a folder (and not the folder whose name is nearly the same)
    r = cl.post("/api/trash/delete", json={"paths": ["_to_delete/T1/a.jpg", "_to_delete/T1/F_x"]}).json()
    assert r["deleted"] == 2 and _kept() == ["_to_delete/T1/Fxx/g.jpg"] + [f"_to_delete/T1/{n}.jpg" for n in "bcd"]
    assert _collect() == 2 and copies() == 5                              # nothing needs those copies any more

    # by its date
    real = files._when
    monkeypatch.setattr(files, "_when", lambda full: real(full) - (40 * 86400 if full.endswith("/b.jpg") else 0))
    _run("UPDATE moves SET moved_at = moved_at - interval '40 days' WHERE to_path = '_to_delete/T1/b.jpg'")
    assert files.empty_old() == 1
    assert _kept() == ["_to_delete/T1/Fxx/g.jpg", "_to_delete/T1/c.jpg", "_to_delete/T1/d.jpg"]

    # over the NAS's own file sharing: OneNAS hears of that by looking, twice, since one being put back is missing for a moment too
    os.unlink(_full("_to_delete/T1/c.jpg"))
    monkeypatch.setattr(config, "TRASH_DAYS", 0)                          # also when it never empties by itself
    with db.connect() as c:
        changes.hold(c, "a lot changed")
        files.empty_old(c), files.empty_old(c)
        assert "_to_delete/T1/c.jpg" in _kept()                           # nothing is cleared out while on hold
        changes.release(c)
        assert files.empty_old(c) == 0 and "_to_delete/T1/c.jpg" in _kept()
        assert files.empty_old(c) == 0
    assert _kept() == ["_to_delete/T1/Fxx/g.jpg", "_to_delete/T1/d.jpg"]
    os.rename(_full("_to_delete"), _full("T1/not the Trash"))             # no Trash at all: not a sign that it was emptied
    files.empty_old(), files.empty_old()
    assert len(_kept()) == 2
    os.rename(_full("T1/not the Trash"), _full("_to_delete"))

    # everything
    assert cl.post("/api/trash/delete", json={"all": True}).json()["deleted"] == 2
    assert _kept() == [] and _at("T1/e.jpg") == e


def test_another_thing_at_the_same_place_in_the_trash_isnt_taken_for_the_first(cl):
    _known("T1/Box/a.jpg"), _known("T1/Box/b.jpg")
    _trash(cl, folders=["T1/Box"])
    shutil.rmtree(_full("_to_delete/T1/Box"))                             # emptied over the share
    a = _known("T1/Box/a.jpg")
    _write("T1/Box/b.jpg", b"new, and not looked at yet")
    _trash(cl, folders=["T1/Box"])
    assert _kept() == ["_to_delete/T1/Box/a.jpg"]
    _restore(cl, "_to_delete/T1/Box")
    assert _at("T1/Box/a.jpg") == a and _at("T1/Box/b.jpg") is None       # the scan reads that one


# ---------------------------------------------------------------- what changed while it was in there
def test_what_is_gone_meanwhile_stays_gone(cl):
    i = _known("T1/pic.jpg")
    row, linked = _knows(i)
    _trash(cl, i)
    for t in ("albums", "playlists", "people", "automations", "saved_searches"):
        _run(f"DELETE FROM {t}")
    _restore(cl, "_to_delete/T1/pic.jpg")
    for f in linked["faces"]:
        f["person_id"] = None                                             # still a face, of nobody
    for t in ("album_items", "playlist_items", "automation_runs", "watch_told"):
        linked[t] = []
    by = lambda rows: sorted(rows, key=lambda r: r["id"])
    now = _knows(i)
    assert by(now[1].pop("faces")) == by(linked.pop("faces"))
    assert now == (row, linked)


def test_a_table_that_changed_meanwhile_takes_what_was_kept(cl):
    """An update of OneNAS or of an add-on between the two: columns came and went."""
    i = _known("T1/pic.jpg")
    _trash(cl, i)
    for t in ("items", "reminders"):
        _run(f"ALTER TABLE {t} ADD COLUMN t1_new INT NOT NULL DEFAULT 7")
    _run("ALTER TABLE items DROP COLUMN summary CASCADE")
    _run("ALTER TABLE play_positions DROP COLUMN duration")
    _run("DROP TABLE library_progress")
    _restore(cl, "_to_delete/T1/pic.jpg")
    assert _at("T1/pic.jpg") == i
    row, linked = _knows(i)
    assert row["t1_new"] == 7 and row["sensitive"] and row["title"] == 'By the "sea"'
    assert [r["t1_new"] for r in linked["reminders"]] == [7, 7] and linked["play_positions"][0]["position"] == 12.25
    assert len(linked["faces"]) == 2


def test_a_folder_locked_or_left_out_meanwhile_stays_unknown(cl, monkeypatch):
    from onenas import config
    ids = [_known(f"T1/{d}/a.jpg") for d in ("Papers", "Paperwork", "Old")]
    _trash(cl, *ids)
    os.makedirs(_full("T1/Papers"), exist_ok=True)
    assert cl.post("/api/locked", json={"path": "T1/Papers"}).status_code == 200
    assert _kept() == ["_to_delete/T1/Old/a.jpg", "_to_delete/T1/Paperwork/a.jpg"]      # locked: OneNAS keeps nothing of it, anywhere
    monkeypatch.setattr(config, "EXCLUDE_FOLDERS", ["T1/Old"])
    assert len(_restore(cl, *[f"_to_delete/T1/{d}/a.jpg" for d in ("Papers", "Paperwork", "Old")])) == 3
    assert [r["path"] for r in _rows("SELECT path FROM items")] == ["T1/Paperwork/a.jpg"] and _kept() == []


def test_a_row_is_put_back_only_for_a_file_that_is_there(cl):
    a, b = _known("T1/Box/a.jpg"), _known("T1/Box/b.jpg")
    _trash(cl, folders=["T1/Box"])
    os.unlink(_full("_to_delete/T1/Box/a.jpg"))
    os.makedirs(_full("_to_delete/T1/Box/a.jpg"))                         # not a file any more
    _restore(cl, "_to_delete/T1/Box")
    assert [r["id"] for r in _rows("SELECT id FROM items")] == [b] and _kept() == []
    assert a != b


# ---------------------------------------------------------------- when it can't be done
def test_a_file_goes_to_the_trash_and_comes_back_also_when_nothing_can_be_kept(cl, caplog):
    i = _known("T1/pic.jpg")
    j = _known("T1/Box/a.jpg")
    _run("ALTER TABLE trash_kept RENAME TO not_now")
    with caplog.at_level(logging.WARNING):
        _trash(cl, i, folders=["T1/Box"])
        assert _rows("SELECT id FROM items") == [] and os.path.isfile(_full("_to_delete/T1/Box/a.jpg"))
        assert "T1/pic.jpg" in caplog.text and "T1/Box" in caplog.text    # said in the log, not to the person
        assert _restore(cl, "_to_delete/T1/pic.jpg", "_to_delete/T1/Box") == ["T1/pic.jpg", "T1/Box"]
    assert cl.post("/api/trash/delete", json={"all": True}).status_code == 200
    _run("ALTER TABLE not_now RENAME TO trash_kept")
    _scan()
    assert _at("T1/pic.jpg") not in (None, i) and _at("T1/Box/a.jpg") not in (None, j)      # as it was before OneNAS kept anything


def test_one_that_cant_be_put_back_as_it_was_doesnt_hold_up_the_others(cl, caplog):
    a, b, c = (_known(f"T1/Box/{n}.jpg") for n in "abc")
    before = _knows(b)
    _trash(cl, folders=["T1/Box"])
    _run("""UPDATE trash_kept SET item = item || '{"size": "a lot"}' WHERE item_id = %s""", a)
    _run("""UPDATE trash_kept SET linked = jsonb_set(linked, '{reminders,0,on_date}', '"some day"') WHERE item_id = %s""", c)
    with caplog.at_level(logging.WARNING):
        assert _restore(cl, "_to_delete/T1/Box") == ["T1/Box"]
    assert "T1/Box/a.jpg" in caplog.text and "reminders" in caplog.text
    assert _at("T1/Box/a.jpg") is None and _knows(b) == before
    row, linked = _knows(c)
    assert row["sensitive"] and linked["reminders"] == [] and linked["album_items"] and linked["file_versions"]
    _scan()
    assert _at("T1/Box/a.jpg") not in (None, a)                           # found by the scan, as a new file
    assert _kept() == []


def test_what_was_in_the_trash_before_comes_back_as_it_always_did(cl):
    _write("_to_delete/T1/Old/letter.txt", b"from before OneNAS kept anything")
    _run("INSERT INTO moves (item_id, from_path, to_path) VALUES (5, 'T1/Old/letter.txt', '_to_delete/T1/Old/letter.txt')")
    assert _restore(cl, "_to_delete/T1/Old/letter.txt") == ["T1/Old/letter.txt"]
    assert _at("T1/Old/letter.txt") is None
    _scan()
    assert _at("T1/Old/letter.txt")


# ---------------------------------------------------------------- beside a scan, and with add-ons
def test_a_scan_that_meets_the_file_first_doesnt_get_in_the_way(cl, monkeypatch):
    """The scan can pass a place when the file is back there and its row isn't yet. A new file has no mark that says it's
    sensitive, so one that's put back is left alone, from the Trash page and with Undo in History."""
    from onenas import organize
    i, j = _known("T1/Box/a.jpg"), _known("T1/pic.jpg")
    before = _knows(i), _knows(j)
    _trash(cl, j, folders=["T1/Box"])
    real = organize._transfer

    def then_a_scan(rel):
        def move(*a):
            r = real(*a)
            _scan()
            assert os.path.isfile(_full(rel)) and _at(rel) is None
            return r
        return move
    monkeypatch.setattr(organize, "_transfer", then_a_scan("T1/Box/a.jpg"))
    _restore(cl, "_to_delete/T1/Box")
    monkeypatch.setattr(organize, "_transfer", then_a_scan("T1/pic.jpg"))
    m = _rows("SELECT id FROM moves WHERE to_path = '_to_delete/T1/pic.jpg'")[0]["id"]
    assert cl.post(f"/api/moves/{m}/undo").status_code == 200
    assert {r["id"] for r in _rows("SELECT id FROM items")} == {i, j} and (_knows(i), _knows(j)) == before


def test_a_scan_adding_it_at_that_very_moment_gives_way(cl, monkeypatch):
    from onenas import organize
    i = _known("T1/pic.jpg")
    before = _knows(i)
    _trash(cl, i)
    real, met = organize._insert, []

    def insert(conn, table, *a):
        if table == "items" and not met:
            met.append(1)
            _run("INSERT INTO items (path, name) VALUES ('T1/pic.jpg', 'pic.jpg')")        # the scan's, on its own connection
        return real(conn, table, *a)
    monkeypatch.setattr(organize, "_insert", insert)
    _restore(cl, "_to_delete/T1/pic.jpg")
    assert met and _at("T1/pic.jpg") == i and _knows(i) == before


def test_the_reader_that_missed_it_leaves_it_alone_once_its_back(cl, monkeypatch):
    """Files wait in a list to be read, by their number. One whose turn came while it was in the Trash was taken off the
    index by that number, which it has again when it's back; and so was one that had just been moved."""
    from onenas import db, extract
    i, j, gone = (_known(f"T1/{n}.jpg") for n in ("pic", "moved", "gone"))
    os.makedirs(_full("T1/Album"))
    _run("UPDATE items SET status = 'new', locked = true")
    before = _knows(i), _knows(j)
    real, lock = extract._work, threading.Lock()

    def work(row):
        with lock:                                                        # one after the other
            if row["id"] == i:
                _trash(cl, i)
            elif row["id"] == j:
                assert cl.post("/api/fs/move", json={"item_ids": [j], "to": "T1/Album"}).json()["moved"] == 1
            else:
                os.unlink(_full("T1/gone.jpg"))
            try:
                return real(row)
            finally:
                if row["id"] == i:
                    _restore(cl, "_to_delete/T1/pic.jpg")
    monkeypatch.setattr(extract, "_work", work)
    with db.connect() as c:
        extract.process_batch(c)
        assert _at("T1/pic.jpg") == i and _at("T1/Album/moved.jpg") == j and (_knows(i), _knows(j)) == before
        assert _knows(gone)[0] == [] and _at("T1/gone.jpg") is None       # really gone: forgotten, as always
        monkeypatch.setattr(extract, "_work", real)
        extract.process_batch(c)                                          # and these two are read where they are
    assert _rows("SELECT id FROM items WHERE status = 'new'") == [] and len(_rows("SELECT id FROM items")) == 2


def test_a_number_that_is_another_files_by_now_is_left_to_it(cl, caplog):
    """After an older backup was restored by hand, numbers are given out again (README): never the same one to two files."""
    a, b = _known("T1/a.jpg"), _known("T1/b.jpg")
    _trash(cl, a, b)
    _run("DELETE FROM moves")
    # the restored index knew neither of the two, and has given the first one's number to a new file since
    _run("INSERT INTO items (id, path, name) VALUES (%s, 'T1/new.txt', 'new.txt')", a)
    _run("SELECT setval('items_id_seq', %s)", a)
    _write("T1/new.txt")
    with caplog.at_level(logging.WARNING):
        assert _restore(cl, "_to_delete/T1/a.jpg", "_to_delete/T1/b.jpg") == ["T1/a.jpg", "T1/b.jpg"]
    assert "T1/a.jpg" in caplog.text
    _scan()
    ids = {r["path"]: r["id"] for r in _rows("SELECT path, id FROM items")}
    assert len(ids) == 3 and ids["T1/new.txt"] == a and {ids["T1/a.jpg"], ids["T1/b.jpg"]} == {a + 1, a + 2}


def test_add_ons_tables_come_along(cl):
    from conftest import add_addons
    add_addons(("rentals",))
    i = _known("T1/export.jpg")
    _run("INSERT INTO bank_files (item_id, hash, account, txns) VALUES (%s, 'h', 'Checking 1234', 42)", i)
    before = _knows(i)
    assert before[1]["bank_files"][0]["txns"] == 42
    _trash(cl, i)
    _restore(cl, "_to_delete/T1/export.jpg")
    assert _knows(i) == before


def test_a_receipt_put_back_belongs_to_its_payment_again(cl):
    """In the Rentals add-on a payment points to its receipt, and to the bank's file it came from. The database empties
    that when the file's row goes, so a receipt somebody had picked by hand had to be found and picked again."""
    from conftest import add_addons
    add_addons(("rentals",))
    receipt, bank, new = _known("T1/Receipts/paint.jpg"), _known("T1/bank.jpg"), _known("T1/new.jpg")
    a, b, c = (_rows("""INSERT INTO bank_txns (item_id, account, fitid, posted, amount, receipt_id, receipt_by)
                        VALUES (%s, 'Checking 1234', %s, '2026-01-10', -54.2, %s, 'you') RETURNING id""", bank, n, receipt)[0]["id"] for n in "123")

    def payments():
        return {r["id"]: (r["receipt_id"], r["receipt_by"], r["file_id"]) for r in cl.get("/api/bank").json()["rows"]}
    assert payments() == dict.fromkeys((a, b, c), (receipt, "you", bank))
    _trash(cl, bank, folders=["T1/Receipts"])
    _run("UPDATE bank_txns SET receipt_id = %s WHERE id = %s", new, b)    # another one was picked for this meanwhile
    _run("DELETE FROM bank_txns WHERE id = %s", c)
    assert payments() == {a: (None, "you", None), b: (new, "you", None)}
    _restore(cl, "_to_delete/T1/Receipts", "_to_delete/T1/bank.jpg")
    assert payments() == {a: (receipt, "you", bank), b: (new, "you", bank)}


def test_an_add_on_that_came_or_went_a_moment_ago_counts(cl, monkeypatch):
    """Which tables hang on files is looked up once for many files. That mustn't outlast an add-on that was removed with
    its data, or miss one that's new."""
    from onenas import files
    monkeypatch.setenv("ONENAS_MEMO", "1")                                # answers are kept, as on a NAS
    _run("INSERT INTO trash_kept (path, item_id, item) VALUES ('T1/never there.jpg', 99, '{}')")
    for name in ("came", "went"):
        i = _known(f"T1/{name}.jpg")
        files._finish()                                                   # looks them up, and nothing in the index changes after it
        if name == "came":
            _run("CREATE TABLE t1_notes (id BIGSERIAL PRIMARY KEY, item_id BIGINT NOT NULL REFERENCES items(id) ON DELETE CASCADE, note TEXT)")
            _run("INSERT INTO t1_notes (item_id, note) VALUES (%s, 'mine')", i)
        else:
            _run("DROP TABLE t1_notes")
        before = _knows(i)
        assert ("t1_notes" in before[1]) == (name == "came")
        _trash(cl, i)
        _restore(cl, f"_to_delete/T1/{name}.jpg")
        assert _at(f"T1/{name}.jpg") == i and _knows(i) == before, name


def test_a_big_folder_goes_and_comes_in_reasonable_time(cl, monkeypatch):
    from onenas import files
    monkeypatch.setattr(files, "WAIT", 0.05, raising=False)
    n = 1200                                                              # more than are kept in one go, or put back before the answer
    os.makedirs(_full("T1/Many"))
    for k in range(n):
        _write(f"T1/Many/{k:04}.txt")
    _scan()
    _run("UPDATE items SET tags = '{many}', status = 'done', text_content = repeat('some words ', 200)")
    ids = {r["path"]: r["id"] for r in _rows("SELECT id, path FROM items")}
    assert len(ids) == n
    began = time.time()
    _trash(cl, folders=["T1/Many"])
    assert len(_kept()) == n and _rows("SELECT 1 FROM items") == []
    _restore(cl, "_to_delete/T1/Many")
    assert _kept()                                                        # the answer didn't wait for all of it
    while _kept() and time.time() - began < 120:                          # a few seconds, unless the machine is very busy
        time.sleep(0.1)
    assert {r["path"]: r["id"] for r in _rows("SELECT id, path FROM items WHERE tags = '{many}'")} == ids
    assert _kept() == []


# ---------------------------------------------------------------- before all of a folder is in the index again
@pytest.fixture()
def halfway(cl, monkeypatch):
    """T1/Box, with a.jpg and b.jpg, comes back from the Trash, and halfway(do) does something when only a.jpg is in the
    index again. Gives their numbers, and what was known about them: what it should still be in the end."""
    from onenas import organize
    ids = [_known("T1/Box/a.jpg"), _known("T1/Box/b.jpg")]
    before = {i: _knows(i) for i in ids}
    _trash(cl, folders=["T1/Box"])

    def run(do):
        real, met, wrong = organize._put_back, [], []

        def one(conn, path, *a):
            if path.endswith("b.jpg") and not met:
                met.append(1)
                try:
                    assert _at("T1/Box/a.jpg") == ids[0] and _at("T1/Box/b.jpg") is None
                    do()
                except Exception as e:                                    # put_back would log it, and go on
                    wrong.append(e)
            return real(conn, path, *a)
        monkeypatch.setattr(organize, "_put_back", one)
        _restore(cl, "_to_delete/T1/Box")
        assert met
        for e in wrong:
            raise e
        return ids, before
    return run


def _settled():
    """What comes back after the answer is back."""
    end = time.time() + 20
    while any(not p.startswith("_to_delete/") for p in _kept()) and time.time() < end:
        time.sleep(0.05)


def test_one_that_is_trashed_again_meanwhile_is_still_known(cl, halfway):
    (a, b), before = halfway(lambda: _trash(cl, _at("T1/Box/a.jpg")))
    # (beside the place the folder had in there, where nothing goes after it: organize.trash_place)
    assert _at("T1/Box/a.jpg") is None and _knows(b) == before[b] and _kept() == ["_to_delete/T1/Box (2)/a.jpg"]
    assert _restore(cl, "_to_delete/T1/Box (2)/a.jpg") == ["T1/Box/a.jpg"]
    assert _at("T1/Box/a.jpg") == a and _knows(a) == before[a]


def test_the_folder_trashed_again_meanwhile_takes_everything_along(cl, halfway):
    def do():                                                             # and doesn't have to wait until all of it is back
        t = threading.Thread(target=lambda: _trash(cl, folders=["T1/Box"]), daemon=True)
        t.start(), t.join(20)
        assert not t.is_alive()
    (a, b), before = halfway(do)
    assert _rows("SELECT id FROM items") == [] and _kept() == ["_to_delete/T1/Box/a.jpg", "_to_delete/T1/Box/b.jpg"]
    _restore(cl, "_to_delete/T1/Box")
    assert _at("T1/Box/b.jpg") == b and {i: _knows(i) for i in (a, b)} == before and _kept() == []


def test_the_folder_renamed_and_moved_meanwhile_takes_everything_along(cl, halfway):
    os.makedirs(_full("T1/Elsewhere"))

    def do():
        assert cl.post("/api/fs/rename", json={"path": "T1/Box", "name": "Crate"}).status_code == 200
        assert cl.post("/api/fs/move", json={"folders": ["T1/Crate"], "to": "T1/Elsewhere"}).json()["moved"] == 1
    (a, b), before = halfway(do)
    _settled()
    assert _at("T1/Elsewhere/Crate/a.jpg") == a and _at("T1/Elsewhere/Crate/b.jpg") == b
    assert {i: _knows(i) for i in (a, b)} == before and _kept() == []


def test_the_folder_moved_at_the_moment_a_file_of_it_is_put_back_takes_that_one_along_too(cl, monkeypatch):
    """Whether the file is there, and whether it is a file, is one look at the disk. Between two, a folder that Browse
    moves just then took the file away: it passed for something that's no file, and what was known about it was dropped."""
    from onenas import organize
    a, b = _known("T1/Box/a.jpg"), _known("T1/Box/b.jpg")
    before = {i: _knows(i) for i in (a, b)}
    os.makedirs(_full("T1/Elsewhere"))
    _trash(cl, folders=["T1/Box"])
    back, look, mv = organize._put_back, os.lstat, organize._transfer
    at, moved, went, said, wrong = [], threading.Event(), [], [], []

    def one(conn, path, *more):
        at.append(path)
        try:
            return back(conn, path, *more)
        finally:
            at.pop()

    def carry(src, dst, tmp):
        mv(src, dst, tmp)
        if src == _full("T1/Box"):
            moved.set()

    def lstat(path, *more, **kw):
        seen = look(path, *more, **kw)
        if at and path == _full("T1/Box/b.jpg") and not went:                 # b.jpg is looked at, and right then the folder goes
            ask = lambda: said.append(cl.post("/api/fs/move", json={"folders": ["T1/Box"], "to": "T1/Elsewhere"}).json())
            went.append(threading.Thread(target=ask, daemon=True))
            went[0].start()
            if not moved.wait(20):                                            # (put_back would log an error here, and go on)
                wrong.append("the folder wasn't moved")
        return seen
    monkeypatch.setattr(organize, "_put_back", one)
    monkeypatch.setattr(organize, "_transfer", carry)
    monkeypatch.setattr(os, "lstat", lstat)
    _restore(cl, "_to_delete/T1/Box")
    assert went and not wrong, wrong
    went[0].join(20)
    assert said == [{"moved": 1, "errors": []}]
    _settled()
    assert _at("T1/Elsewhere/Box/a.jpg") == a and _at("T1/Elsewhere/Box/b.jpg") == b
    assert {i: _knows(i) for i in (a, b)} == before and _kept() == []


def test_a_home_folder_with_its_accounts_new_name_takes_everything_along(cl, monkeypatch):
    from onenas import organize
    ann = cl.post("/api/accounts", json={"name": "Ann", "password": "Another-Strong-Pass-88", "role": "editor"}).json()["id"]
    i = _known("Users/Ann/a.jpg")
    before = _renamed(_knows(i), "Ann", "Bea")
    _trash(cl, i)
    with monkeypatch.context() as m:
        m.setattr(organize, "put_back", lambda *a: 0)
        _restore(cl, "_to_delete/Users/Ann/a.jpg")
        time.sleep(0.2)
    assert cl.put(f"/api/accounts/{ann}", json={"name": "Bea"}).status_code == 200
    _settled()                                                            # by itself, and not only at the next hour's look at the Trash
    _scan()
    assert _at("Users/Bea/a.jpg") == i and _knows(i) == before and _kept() == []


def test_a_folder_renamed_at_once_doesnt_wait_for_the_next_hour(cl, monkeypatch):
    """OneNAS has just begun with what it knows about the files, and all of them are somewhere else."""
    from onenas import files, organize
    a, b = _known("T1/Box/a.jpg"), _known("T1/Box/b.jpg")
    before = {i: _knows(i) for i in (a, b)}
    _trash(cl, folders=["T1/Box"])
    monkeypatch.setattr(files, "WAIT", 0, raising=False)                  # none of it before the answer
    done = _in_the_middle(monkeypatch, organize, "_put_back", lambda: cl.post("/api/fs/rename", json={"path": "T1/Box", "name": "Crate"}), waits=False)
    _restore(cl, "_to_delete/T1/Box")
    _settled()
    done()
    assert _at("T1/Crate/a.jpg") == a and _at("T1/Crate/b.jpg") == b and {i: _knows(i) for i in (a, b)} == before and _kept() == []


def test_hours_can_pass_meanwhile(cl, halfway):
    """A hundred thousand photos take that long on a small NAS: scans come by, and the hourly look at the Trash."""
    from onenas import files

    def do():
        for _ in range(3):
            _scan()
            assert _at("T1/Box/b.jpg") is None                            # not as a new file, without its mark
            files.empty_old()
    (a, b), before = halfway(do)
    assert _at("T1/Box/b.jpg") == b and {i: _knows(i) for i in (a, b)} == before


def test_what_was_left_when_onenas_was_stopped_comes_back_too(cl, monkeypatch):
    from onenas import files, organize, storage
    a, b, c = _known("T1/Box/a.jpg"), _known("T1/Box/b.jpg"), _known("T1/Papers/c.jpg")
    before = {i: _knows(i) for i in (a, b)}
    _trash(cl, c, folders=["T1/Box"])
    os.makedirs(_full("T1/Papers"), exist_ok=True)
    with monkeypatch.context() as m:                                      # stopped right after the files were moved
        m.setattr(organize, "put_back", lambda *a: 0)
        _restore(cl, "_to_delete/T1/Box", "_to_delete/T1/Papers/c.jpg")
        time.sleep(0.2)
    assert _rows("SELECT id FROM items") == [] and _kept() == ["T1/Box/a.jpg", "T1/Box/b.jpg", "T1/Papers/c.jpg"]
    files.empty_old(), files.empty_old()
    with monkeypatch.context() as m:                                      # or it was a drive that's unplugged now
        m.setattr(storage, "offline", lambda conn: ["T1"])
        os.rename(_full("T1"), _full("T1-unplugged"))
        files.empty_old(), files.empty_old()
        os.rename(_full("T1-unplugged"), _full("T1"))
    assert len(_kept()) == 3
    assert cl.post("/api/locked", json={"path": "T1/Papers"}).status_code == 200
    assert _kept() == ["T1/Box/a.jpg", "T1/Box/b.jpg"]                    # OneNAS keeps nothing about a locked folder
    _run("UPDATE state SET value = '0' WHERE key = 'scan_requested'")
    files._finish()                                                       # as it does when it starts
    assert _at("T1/Box/a.jpg") == a and _at("T1/Box/b.jpg") == b and {i: _knows(i) for i in (a, b)} == before and _kept() == []
    assert _rows("SELECT value FROM state WHERE key = 'scan_requested'")[0]["value"] == "1"      # for what it didn't know in there
    _run("UPDATE state SET value = '0' WHERE key = 'scan_requested'")
    files._finish()                                                       # nothing to do: nothing is asked for
    assert _rows("SELECT value FROM state WHERE key = 'scan_requested'")[0]["value"] == "0"


def test_onenas_stopped_while_a_folder_was_copied_back(cl, monkeypatch):
    """To another drive a folder goes back file by file, and leaves the Trash when all of it has arrived. When OneNAS is
    stopped before that, it's still in the Trash, and still known in there, whenever somebody tries again."""
    from onenas import files, organize
    a, b = _known("T1/Box/a.jpg"), _known("T1/Box/b.jpg")
    before = {i: _knows(i) for i in (a, b)}
    _trash(cl, folders=["T1/Box"])

    def half(src, dst, tmp):
        os.makedirs(dst)
        shutil.copy2(os.path.join(src, "a.jpg"), dst)
        for t in ("trash_kept", "moving"):
            _run(f"CREATE TABLE t1_{t} AS SELECT * FROM {t}")
        raise OSError(5, "Stopped")
    with monkeypatch.context() as m:
        m.setattr(organize, "_transfer", half)
        r = cl.post("/api/trash/restore", json={"paths": ["_to_delete/T1/Box"]})
        assert r.status_code == 500 and "Stopped" in r.json()["detail"], r.text        # what the disk said, in words (files._disk)
    for t in ("trash_kept", "moving"):                                    # what it did after that, it didn't when it was stopped
        _run(f"DELETE FROM {t}")
        _run(f"INSERT INTO {t} SELECT * FROM t1_{t}")
        _run(f"DROP TABLE t1_{t}")
    files._settle_moves()                                                 # as it does when it starts
    files.empty_old(), files.empty_old()
    _scan()
    assert _at("T1/Box/a.jpg") == a and _kept() == ["_to_delete/T1/Box/b.jpg"]
    assert _restore(cl, "_to_delete/T1/Box") == ["T1/Box (2)"]
    assert _at("T1/Box (2)/b.jpg") == b and {i: _knows(i) for i in (a, b)} == before


def test_while_the_database_cant_write_it_waits(cl, monkeypatch):
    from psycopg import errors

    from onenas import files, organize
    a, b = _known("T1/Box/a.jpg"), _known("T1/Box/b.jpg")
    before = {i: _knows(i) for i in (a, b)}
    _trash(cl, folders=["T1/Box"])

    real = organize._insert

    def full(conn, table, *a):
        if table == "faces":
            raise errors.DiskFull("could not extend file: No space left on device")
        real(conn, table, *a)
    with monkeypatch.context() as m:
        m.setattr(organize, "_insert", full)
        _restore(cl, "_to_delete/T1/Box")
        time.sleep(0.2)
    assert os.path.isfile(_full("T1/Box/a.jpg")) and _kept() == ["T1/Box/a.jpg", "T1/Box/b.jpg"]
    files._finish()
    assert {i: _knows(i) for i in (a, b)} == before and _kept() == []


# ---------------------------------------------------------------- on the way into the Trash, and out of it
def test_a_scan_that_finds_it_gone_doesnt_cost_what_was_known(cl, monkeypatch):
    """What's known about thousands of files takes a while to be put aside. A scan that ended meanwhile, and hadn't met the
    folder any more, took its files off the index before that, and said in What changed that they had disappeared."""
    from onenas import organize
    i, j = _known("T1/Box/a.jpg"), _known("T1/pic.jpg")
    before = _knows(i), _knows(j)
    _run("INSERT INTO state (key, value) VALUES ('changes_since', '2026-01-01') ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value")

    def with_scans(real):
        def do(*a, **k):
            _scan()
            r = real(*a, **k)
            _scan()
            return r
        return do
    with monkeypatch.context() as m:
        for name in ("keep", "_transfer"):
            m.setattr(organize, name, with_scans(getattr(organize, name)))
        _trash(cl, j, folders=["T1/Box"])
    assert _rows("SELECT kind, path FROM file_events") == []
    _restore(cl, "_to_delete/T1/Box", "_to_delete/T1/pic.jpg")
    assert _at("T1/Box/a.jpg") == i and _at("T1/pic.jpg") == j and (_knows(i), _knows(j)) == before
    os.unlink(_full("T1/pic.jpg"))
    _scan()
    assert _rows("SELECT kind, path FROM file_events") == [{"kind": "deleted", "path": "T1/pic.jpg"}]     # this one did


def test_a_folder_that_cant_go_to_the_trash_stays_as_it_was(cl, monkeypatch):
    from onenas import files, organize
    a, b = _known("T1/Box/a.jpg"), _known("T1/Box/b.jpg")
    before = {}
    with monkeypatch.context() as m:                                      # b.jpg is only just back from there, as above
        m.setattr(organize, "put_back", lambda *a: 0)
        before[b] = _knows(b)
        _trash(cl, b)
        _restore(cl, "_to_delete/T1/Box/b.jpg")
        time.sleep(0.2)
    assert _kept() == ["T1/Box/b.jpg"]

    def full(src, dst, tmp):                                              # on another drive, for longer than an hour, and then this
        files.empty_old(), files.empty_old()
        assert len(_kept()) == 2
        _run("UPDATE items SET title = 'Later' WHERE id = %s", a)
        before[a] = _knows(a)
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(organize, "_transfer", full)
    r = cl.post("/api/fs/trash", json={"folders": ["T1/Box"]}).json()
    assert r["trashed"] == 0 and "No space left" in r["errors"][0]
    assert _at("T1/Box/a.jpg") == a and _at("T1/Box/b.jpg") == b and {i: _knows(i) for i in (a, b)} == before and _kept() == []


def test_one_that_cant_come_back_is_still_known_in_the_trash(cl, monkeypatch):
    from onenas import organize
    i, j = _known("T1/Box/a.jpg"), _known("T1/pic.jpg")
    before = _knows(i)
    _trash(cl, j, folders=["T1/Box"])
    real = organize._transfer

    def full(src, *a):
        if src.endswith("Box"):
            raise OSError(28, "No space left on device")
        real(src, *a)
    with monkeypatch.context() as m:
        m.setattr(organize, "_transfer", full)
        r = cl.post("/api/trash/restore", json={"paths": ["_to_delete/T1/Box", "_to_delete/T1/pic.jpg"]}).json()
    assert r["paths"] == ["T1/pic.jpg"] and "No space left" in r["errors"][0] and _kept() == ["_to_delete/T1/Box/a.jpg"]
    _restore(cl, "_to_delete/T1/Box")
    assert _at("T1/Box/a.jpg") == i and _knows(i) == before


def test_what_people_do_while_it_is_copied_to_another_drive_counts_too(cl, monkeypatch):
    from onenas import organize
    a, b = _known("T1/Box/a.jpg"), _known("T1/Box/b.jpg")
    before = {b: _knows(b)}
    real = organize._transfer

    def slowly(*a_move):
        c = _known("T1/Box/c.jpg")
        _run("UPDATE items SET title = 'Later' WHERE id = %s", a)
        _run("INSERT INTO reminders (item_id, text, on_date) VALUES (%s, 'and call', '2027-02-05')", a)
        before.update({a: _knows(a), c: _knows(c)})
        time.sleep(1.1)
        real(*a_move)
    with monkeypatch.context() as m:
        m.setattr(organize, "_transfer", slowly)
        _trash(cl, folders=["T1/Box"])
    _restore(cl, "_to_delete/T1/Box")
    assert len(before) == 3 and {i: _knows(i) for i in before} == before


def _in_the_middle(monkeypatch, where, name, *what, after=False, waits=True):
    """The next call of where.name starts each of `what`, before its own work or after it, and sees that they wait for
    their turn, or that they needn't. Gives a function that waits for them to be done."""
    real, threads = getattr(where, name), [threading.Thread(target=w, daemon=True) for w in what]

    def do(*a, **k):
        monkeypatch.setattr(where, name, real)
        r = real(*a, **k) if after else None
        for t in threads:
            t.start()
        for t in threads:
            t.join(0.3 if waits else 20)
            assert t.is_alive() == waits
        return r if after else real(*a, **k)
    monkeypatch.setattr(where, name, do)

    def done():
        for t in threads:
            t.join(20)
            assert not t.is_alive()
    return done


def test_a_second_thought_while_a_big_folder_is_on_its_way_loses_nothing(cl, monkeypatch):
    """The wrong folder went to the Trash and is put back at once, while OneNAS is still busy with its files. And the
    other way round."""
    from onenas import organize
    i = _known("T1/Box/a.jpg")
    before = _knows(i)
    done = _in_the_middle(monkeypatch, organize, "_transfer", lambda: _restore(cl, "_to_delete/T1/Box"), after=True)
    _trash(cl, folders=["T1/Box"])
    done()
    assert os.path.isfile(_full("T1/Box/a.jpg")) and _at("T1/Box/a.jpg") == i and _knows(i) == before and _kept() == []

    _trash(cl, folders=["T1/Box"])
    done = _in_the_middle(monkeypatch, organize, "_transfer", lambda: _trash(cl, folders=["T1/Box"]), after=True)
    _restore(cl, "_to_delete/T1/Box")
    done()
    assert _kept() == ["_to_delete/T1/Box/a.jpg"] and _at("T1/Box/a.jpg") is None
    _restore(cl, "_to_delete/T1/Box")
    assert _knows(i) == before


def test_a_folder_on_its_way_to_the_trash_isnt_renamed_or_moved(cl, monkeypatch):
    from onenas import organize
    i = _known("T1/Box/a.jpg")
    before = _knows(i)
    os.makedirs(_full("T1/Elsewhere"))
    said = {}
    done = _in_the_middle(monkeypatch, organize, "keep",
                          lambda: said.update(rename=cl.post("/api/fs/rename", json={"path": "T1/Box", "name": "Crate"})),
                          lambda: said.update(move=cl.post("/api/fs/move", json={"folders": ["T1/Box"], "to": "T1/Elsewhere"})))
    _trash(cl, folders=["T1/Box"])
    done()
    assert said["rename"].status_code == 400 and said["rename"].json()["detail"] == "Pick a folder"
    assert said["move"].json() == {"moved": 0, "missing": 1, "errors": []} and _kept() == ["_to_delete/T1/Box/a.jpg"]
    _restore(cl, "_to_delete/T1/Box")
    assert _at("T1/Box/a.jpg") == i and _knows(i) == before


def test_nobody_waits_for_hours(cl, monkeypatch):
    """From another drive a folder is copied to the Trash, which can take hours. Whoever wants something with it meanwhile
    is told so in words: each one that went on waiting would keep a connection to the database, and OneNAS has only a few."""
    from onenas import organize
    i, j = _known("T1/Box/a.jpg"), _known("T1/pic.jpg")
    before = _knows(i)
    os.makedirs(_full("T1/Elsewhere"))
    monkeypatch.setattr(organize, "TURN", 0.3, raising=False)
    said = {}

    def ask(what, url, **body):
        return lambda: said.update({what: cl.post(url, json=body)})

    # (Box has its place in there only when all of it has arrived, organize._transfer: what's there meanwhile is the folder it goes into)
    done = _in_the_middle(monkeypatch, organize, "_transfer", ask("back", "/api/trash/restore", paths=["_to_delete/T1"]),
                          ask("trash", "/api/fs/trash", item_ids=[i], folders=["T1/Box", "T1"]),
                          ask("rename", "/api/fs/rename", path="T1/Box", name="Crate"),
                          ask("move", "/api/fs/move", folders=["T1/Box"], to="T1/Elsewhere"),
                          ask("other", "/api/fs/trash", item_ids=[j]), waits=False)
    _trash(cl, folders=["T1/Box"])
    done()
    busy = "OneNAS is still busy with something there. Try again in a while"
    assert {k: (said[k].status_code, said[k].json()["detail"]) for k in ("back", "rename")} == {"back": (409, busy), "rename": (409, busy)}
    assert said["trash"].json() == {"trashed": 0, "errors": [f"T1/Box/a.jpg: {busy}", f"T1/Box: {busy}", f"T1: {busy}"]}
    assert said["move"].json() == {"moved": 0, "errors": [f"T1/Box: {busy}"]}
    assert said["other"].json() == {"trashed": 1, "errors": []}
    assert _kept() == ["_to_delete/T1/Box/a.jpg", "_to_delete/T1/pic.jpg"]
    _restore(cl, "_to_delete/T1/Box")
    assert _at("T1/Box/a.jpg") == i and _knows(i) == before


def test_what_is_being_put_back_isnt_deleted_for_good(cl, monkeypatch):
    """A folder is put back on the last of its Trash days. To another drive it's copied, and meanwhile the Trash is emptied,
    by its date or by hand: whatever hadn't been copied yet was gone."""
    from onenas import files, organize
    a, b, j = _known("T1/Box/a.jpg"), _known("T1/Box/b.jpg"), _known("T1/pic.jpg")
    before = {i: _knows(i) for i in (a, b)}
    _trash(cl, j, folders=["T1/Box"])
    said, ago = [], time.time() - 31 * 86400
    _run("UPDATE moves SET moved_at = moved_at - interval '31 days'")

    def deleted(**body):
        said.append(cl.post("/api/trash/delete", json=body).json()["deleted"])
    with monkeypatch.context() as m:
        m.setattr(organize, "TURN", 0.3, raising=False)
        m.setattr(files, "_when", lambda full: ago)
        done = _in_the_middle(m, organize, "_transfer", lambda: (said.append(files.empty_old()), deleted(paths=["_to_delete/T1/Box/b.jpg", "_to_delete/T1/Box"]),
                                                        deleted(all=True)), waits=False)
        _restore(cl, "_to_delete/T1/Box")
        done()
    assert said == [1, 0, 0] and not os.path.exists(_full("_to_delete/T1/pic.jpg"))       # the other one went by its date
    assert os.path.isfile(_full("T1/Box/a.jpg")) and os.path.isfile(_full("T1/Box/b.jpg"))
    assert {i: _knows(i) for i in (a, b)} == before and _kept() == []

    # and one that's being deleted for good isn't put back with what's left of it
    _trash(cl, folders=["T1/Box"])
    back = []
    done = _in_the_middle(monkeypatch, files, "_delete", lambda: back.append(cl.post("/api/trash/restore", json={"paths": ["_to_delete/T1/Box"]}).status_code))
    deleted(paths=["_to_delete/T1/Box"])
    done()
    assert said[3:] == [1] and back == [404] and not os.path.exists(_full("T1/Box")) and _kept() == []


def test_what_meets_in_the_trash_isnt_mixed_up(cl, monkeypatch):
    """There's a Box in the Trash already, so the next one becomes Box (2) in there. And at that very moment another folder
    goes there, or a file from it, that's really called that."""
    from onenas import db, organize
    a, b, c, d = (_known(f"T1/{n}.jpg") for n in ("Box/a", "Box/b", "Box (2)/c", "Box (2)/d"))
    before = {i: _knows(i) for i in (a, b, c, d)}

    def all_back():
        _restore(cl, *("_to_delete/T1/" + n for n in sorted(os.listdir(_full("_to_delete/T1")))))
        assert {i: _knows(i) for i in before} == before and _kept() == []
        for r in _rows("SELECT id, path FROM items"):
            assert os.path.isfile(_full(r["path"])) and os.path.basename(r["path"]) == {a: "a.jpg", b: "b.jpg", c: "c.jpg", d: "d.jpg"}[r["id"]]
    os.makedirs(_full("_to_delete/T1/Box"))
    done = _in_the_middle(monkeypatch, organize, "keep", lambda: _trash(cl, folders=["T1/Box (2)"]), waits=False)      # it gets another name
    _trash(cl, folders=["T1/Box"])
    done()
    assert sorted(os.listdir(_full("_to_delete/T1"))) == ["Box", "Box (2)", "Box (2) (2)"]
    all_back()

    # and the other way round: what's in there comes out, when a file goes to that place
    for f in os.listdir(_full("T1")):
        shutil.rmtree(_full(f"T1/{f}"))
    _run("DELETE FROM items"), _run("DELETE FROM moves")
    a, b, c, d = (_known(f"T1/{n}.jpg") for n in ("Box/a", "Box/b", "Box (2)/c", "Box (2)/d"))
    before = {i: _knows(i) for i in (a, b, c, d)}
    os.makedirs(_full("_to_delete/T1/Box"))
    _trash(cl, folders=["T1/Box"])
    # Box, which is in there whole as Box (2), takes nothing more: a file from a folder really called Box (2) goes
    # beside it, into Box (2) (2) (organize.trash_place). That one is put back while the next file is on its way into it.
    _trash(cl, d)
    assert sorted(os.listdir(_full("_to_delete/T1"))) == ["Box", "Box (2)", "Box (2) (2)"]
    # (Not by "Put back", which takes no folder that didn't go in whole.)
    def out():
        with db.connect() as conn:
            organize.move(conn, "_to_delete/T1/Box (2) (2)", "T1/Box (2) (2)", "restored")
            organize.put_back(conn, "T1/Box (2) (2)")
    done = _in_the_middle(monkeypatch, organize, "_transfer", out)
    _trash(cl, c)
    done()
    assert _at("T1/Box (2) (2)/c.jpg") == c and _at("T1/Box (2) (2)/d.jpg") == d      # both came out with it
    all_back()


# ---------------------------------------------------------------- where this meets what else changed in the Trash
def _last_move():
    return _rows("SELECT id FROM moves ORDER BY id DESC LIMIT 1")[0]["id"]


def test_a_folder_that_history_takes_back_is_known_too(cl):
    """Undo in History takes a whole folder out of the Trash, and one that was put back into it again, at the place it
    had there (organize._did_undo). Either way what's known about its files goes along, as from the Trash page."""
    from onenas import files
    a, b = _known("T1/Box/a.jpg"), _known("T1/Box/Deep/b.jpg")
    before = {i: _knows(i) for i in (a, b)}
    _trash(cl, folders=["T1/Box"])
    assert cl.post(f"/api/moves/{_last_move()}/undo").json() == {"path": "T1/Box"}
    assert _at("T1/Box/a.jpg") == a and _at("T1/Box/Deep/b.jpg") == b and {i: _knows(i) for i in (a, b)} == before and _kept() == []

    _trash(cl, folders=["T1/Box"])
    _restore(cl, "_to_delete/T1/Box")
    assert cl.post(f"/api/moves/{_last_move()}/undo").json() == {"path": "_to_delete/T1/Box"}
    assert _rows("SELECT path FROM items") == [] and _kept() == ["_to_delete/T1/Box/Deep/b.jpg", "_to_delete/T1/Box/a.jpg"]
    _scan()
    files.empty_old(), files.empty_old()
    _collect()
    assert [(e["path"], e["folder"]) for e in cl.get("/api/trash").json()["items"]] == [("_to_delete/T1/Box", True)]     # one thing in there, as before
    assert cl.post(f"/api/moves/{_last_move()}/undo").status_code == 409       # the put-back is undone, and isn't undone twice
    assert _restore(cl, "_to_delete/T1/Box") == ["T1/Box"]
    assert _at("T1/Box/a.jpg") == a and _at("T1/Box/Deep/b.jpg") == b and {i: _knows(i) for i in (a, b)} == before and _kept() == []


def test_one_that_is_put_straight_back_was_never_gone(cl):
    """Duplicates, Similar and Clean-up look at the file that stays once the other one is in the Trash (the `look` of
    organize.trash), and that one goes straight back when the first went with it. It's as it was then: no move is
    written down, and nothing about it waits in the Trash."""
    from onenas import db, organize
    i = _known("T1/pic.jpg")
    before = _knows(i)

    def back(final):
        assert final == "_to_delete/T1/pic.jpg" and os.path.isfile(_full(final))
        raise organize.MoveError("the other one went with it")
    with db.connect() as c, pytest.raises(organize.MoveError, match="put straight back"):
        organize.quarantine(c, i, back)
    assert os.path.isfile(_full("T1/pic.jpg")) and _rows("SELECT 1 FROM moves") == [] and _kept() == []
    _scan()
    assert _at("T1/pic.jpg") == i and _knows(i) == before

    # one that couldn't be put back stays in the Trash like any other: written down, and known in there
    with db.connect() as c:
        assert organize.quarantine(c, i, lambda final: None) == "_to_delete/T1/pic.jpg"
    assert _at("T1/pic.jpg") is None and _kept() == ["_to_delete/T1/pic.jpg"]
    assert [(m["item_id"], m["from_path"], m["to_path"]) for m in _rows("SELECT * FROM moves")] == [(i, "T1/pic.jpg", "_to_delete/T1/pic.jpg")]
    _restore(cl, "_to_delete/T1/pic.jpg")
    assert _at("T1/pic.jpg") == i and _knows(i) == before


def test_the_original_taken_back_for_its_searchable_copy_is_what_onenas_knows(cl):
    """A scan that was made searchable, and the original is wanted back: the copy goes to the Trash and the original
    takes its place, under the copy's number (intake.restore). What's known stays with that one. Nothing of it waits in
    the Trash with the copy, which comes back from there as a file OneNAS hasn't seen."""
    i = _known("T1/scan.pdf")
    before = _knows(i)
    _write("_originals/T1/scan.jpg", b"the photo itself")
    conv = _rows("INSERT INTO conversions (item_id, path, original) VALUES (%s, 'T1/scan.pdf', '_originals/T1/scan.jpg') RETURNING id", i)[0]["id"]
    _run("INSERT INTO trash_kept (path, item_id, item) VALUES ('_to_delete/T1/scan.pdf', 99, '{}')")     # of a file long gone from there
    assert cl.post(f"/api/conversions/{conv}/restore").json() == {"ok": True, "path": "T1/scan.jpg"}
    assert os.path.isfile(_full("_to_delete/T1/scan.pdf")) and _kept() == []
    now = _knows(i)
    assert _at("T1/scan.jpg") == i and now[1] == before[1]                # its albums, reminders, people, earlier versions
    assert {k: now[0][k] for k in ("sensitive", "tags", "title", "added_at")} == {k: before[0][k] for k in ("sensitive", "tags", "title", "added_at")}

    assert _restore(cl, "_to_delete/T1/scan.pdf") == ["T1/scan.pdf"]
    _scan()
    copy = _at("T1/scan.pdf")
    assert copy not in (None, i) and not _knows(copy)[0]["sensitive"] and _knows(i)[1] == before[1]


def test_a_file_asked_for_while_its_folder_goes_in_whole_stays_with_it(cl, monkeypatch):
    """A folder that went into the Trash whole is one thing in there, and nothing is put inside it or where it has been
    (organize.trash_place). So the file waits for its turn, and has gone with the folder by then."""
    from onenas import organize
    a, b = _known("T1/Box/a.jpg"), _known("T1/Box/b.jpg")
    before = {i: _knows(i) for i in (a, b)}
    said = {}
    done = _in_the_middle(monkeypatch, organize, "_transfer", lambda: said.update(cl.post("/api/fs/trash", json={"item_ids": [a]}).json()))
    _trash(cl, folders=["T1/Box"])
    done()
    assert said["trashed"] == 0 and said["errors"] in ([], ["T1/Box/a.jpg: source no longer exists: T1/Box/a.jpg"])
    assert os.listdir(_full("_to_delete/T1")) == ["Box"] and _kept() == ["_to_delete/T1/Box/a.jpg", "_to_delete/T1/Box/b.jpg"]
    _restore(cl, "_to_delete/T1/Box")
    assert _at("T1/Box/a.jpg") == a and {i: _knows(i) for i in (a, b)} == before

    # and a file from a new folder of that name goes beside the place the first one had
    _trash(cl, folders=["T1/Box"])
    c = _known("T1/Box/c.jpg")
    before[c] = _knows(c)
    _trash(cl, c)
    assert _kept() == ["_to_delete/T1/Box (2)/c.jpg", "_to_delete/T1/Box/a.jpg", "_to_delete/T1/Box/b.jpg"]
    assert _restore(cl, "_to_delete/T1/Box (2)/c.jpg", "_to_delete/T1/Box") == ["T1/Box/c.jpg", "T1/Box (2)"]
    assert _at("T1/Box/c.jpg") == c and _at("T1/Box (2)/a.jpg") == a and {i: _knows(i) for i in before} == before and _kept() == []


def test_a_file_that_waited_for_a_folder_isnt_put_into_it(cl, monkeypatch):
    """T1/Box goes into the Trash whole, as "Box (2)" because a file of it is in there already. A file from a folder that
    is really called Box (2) would have gone to that very place. It waits for its turn, and is asked again where it
    belongs then: beside the folder, which is one thing in there."""
    from onenas import organize
    x, a, c = _known("T1/Box/x.jpg"), _known("T1/Box/a.jpg"), _known("T1/Box (2)/c.jpg")
    before = {i: _knows(i) for i in (x, a, c)}
    _trash(cl, x)
    done = _in_the_middle(monkeypatch, organize, "_begin", lambda: _trash(cl, c))          # before there's a note that tells where Box goes
    _trash(cl, folders=["T1/Box"])
    done()
    assert _kept() == ["_to_delete/T1/Box (2) (2)/c.jpg", "_to_delete/T1/Box (2)/a.jpg", "_to_delete/T1/Box/x.jpg"]
    assert sorted((e["path"], e["from"], e["folder"]) for e in cl.get("/api/trash").json()["items"]) == [
        ("_to_delete/T1/Box (2)", "T1/Box", True), ("_to_delete/T1/Box (2) (2)/c.jpg", "T1/Box (2)/c.jpg", False), ("_to_delete/T1/Box/x.jpg", "T1/Box/x.jpg", False)]
    assert _restore(cl, "_to_delete/T1/Box (2)", "_to_delete/T1/Box (2) (2)/c.jpg", "_to_delete/T1/Box/x.jpg") == ["T1/Box", "T1/Box (2)/c.jpg", "T1/Box/x.jpg"]
    assert {i: _knows(i) for i in before} == before and _kept() == []


def _stops_after(monkeypatch):
    """The process is gone right after something moved: there's a note about it (organize._begin), and nothing that comes
    after the move is done."""
    from onenas import organize
    real = organize._transfer

    def gone(*a):
        raise RuntimeError("the server stopped here")
    monkeypatch.setattr(organize, "_transfer", lambda *a: (real(*a), gone()))
    monkeypatch.setattr(organize, "_record_surely", gone)


def test_onenas_stopped_right_after_a_folder_went_in_or_came_out(cl, monkeypatch):
    """The folder has moved, and nothing that comes after the move was done. What's known about its files is where they
    are: in the Trash with the folder, of which a note says from before the move that it goes there whole (organize.move),
    or waiting at the place the folder is back at."""
    from onenas import files
    a, b = _known("T1/Box/a.jpg"), _known("T1/Box/b.jpg")
    before = {i: _knows(i) for i in (a, b)}
    _run("INSERT INTO state (key, value) VALUES ('changes_since', '2026-01-01') ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value")
    with monkeypatch.context() as m:
        _stops_after(m)
        with pytest.raises(RuntimeError):
            cl.post("/api/fs/trash", json={"folders": ["T1/Box"]})
    for settled in (False, True):                                         # before OneNAS has looked at what it was in the middle of, and after
        assert _kept() == ["_to_delete/T1/Box/a.jpg", "_to_delete/T1/Box/b.jpg"]
        _scan()                                                           # their rows were still in the index: it finds the files gone,
        files.empty_old(), files.empty_old()                              # and What changed doesn't say that they disappeared
        assert _rows("SELECT kind, path FROM file_events") == []
        assert [(e["path"], e["folder"]) for e in cl.get("/api/trash").json()["items"]] == [("_to_delete/T1/Box", True)]
        if not settled:
            files._settle_moves()                                         # as it does soon after it starts
    assert _rows("SELECT path FROM items") == []

    with monkeypatch.context() as m:
        _stops_after(m)
        with pytest.raises(RuntimeError):
            cl.post("/api/trash/restore", json={"paths": ["_to_delete/T1/Box"]})
    assert _kept() == ["T1/Box/a.jpg", "T1/Box/b.jpg"]
    _scan()                                                               # leaves them to what's kept
    files.empty_old(), files.empty_old()
    assert _rows("SELECT path FROM items") == [] and _kept() == ["T1/Box/a.jpg", "T1/Box/b.jpg"]
    files._settle_moves()                                                 # as it does every hour, and soon after it starts
    assert _at("T1/Box/a.jpg") == a and _at("T1/Box/b.jpg") == b and {i: _knows(i) for i in (a, b)} == before and _kept() == []


def test_onenas_stopped_right_after_a_folder_went_in_and_its_name_is_taken_since(cl, monkeypatch):
    """The folder is in the Trash, and OneNAS was stopped before its files were taken off the index. Started again, the
    folder is put back before a scan has come round, and gets another name, since there's a new folder of its name.
    Its files' own rows, still at the old place, were in the way of those that were kept: every file came back as one
    that OneNAS had never seen, a picture without the mark that says it's sensitive."""
    a, b = _known("T1/Box/a.jpg"), _known("T1/Box/Deep/b.jpg")
    before = {i: _knows(i) for i in (a, b)}
    with monkeypatch.context() as m:
        _stops_after(m)
        with pytest.raises(RuntimeError):
            cl.post("/api/fs/trash", json={"folders": ["T1/Box"]})
    assert _at("T1/Box/a.jpg") == a and _kept() == ["_to_delete/T1/Box/Deep/b.jpg", "_to_delete/T1/Box/a.jpg"]
    _write("T1/Box/new.txt")
    assert _restore(cl, "_to_delete/T1/Box") == ["T1/Box (2)"]
    assert _at("T1/Box (2)/a.jpg") == a and _at("T1/Box (2)/Deep/b.jpg") == b and {i: _knows(i) for i in (a, b)} == before and _kept() == []
    assert _at("T1/Box/a.jpg") is None


def test_onenas_stopped_right_after_undo_took_a_file_out_of_the_trash(cl, monkeypatch):
    """Undo in History moved a single file back first, and what's known about it went along after that (organize.undo).
    Stopped in between, the file was at its place, and what was known about it in the Trash, for a file that isn't there
    any more. The next scan listed a new file, a picture without the mark that says it's sensitive, and the rest was
    cleared an hour later. What's known goes first now, as it does from the Trash page, and back again when the move fails."""
    from onenas import files, organize
    i = _known("T1/pic.jpg")
    before = _knows(i)
    _trash(cl, i)
    went = _rows("SELECT id FROM moves")[0]["id"]
    with monkeypatch.context() as m:
        m.setattr(organize, "_transfer", lambda *a: (_ for _ in ()).throw(OSError(5, "Input/output error")))
        assert cl.post(f"/api/moves/{went}/undo").status_code == 409
    assert _kept() == ["_to_delete/T1/pic.jpg"] and os.path.isfile(_full("_to_delete/T1/pic.jpg")) and not os.path.exists(_full("T1/pic.jpg"))

    with monkeypatch.context() as m:
        _stops_after(m)
        with pytest.raises(RuntimeError):
            cl.post(f"/api/moves/{went}/undo")
    assert os.path.isfile(_full("T1/pic.jpg"))
    _scan()
    files.empty_old(), files.empty_old()
    files._settle_moves()
    assert _at("T1/pic.jpg") == i and _knows(i) == before and _kept() == []


def _after_a_wait(monkeypatch, place, *meanwhile):
    """Whoever asks for a turn at this place in the Trash next gets it after `meanwhile`: it had to wait for others."""
    from onenas import organize
    real, began = organize.on_its_way, []

    def waits(rel, *a, **k):
        if rel == place and not began:
            began.append(1)
            for do in meanwhile:
                do()
        return real(rel, *a, **k)
    monkeypatch.setattr(organize, "on_its_way", waits)
    return began


def test_what_waited_for_its_turn_is_emptied_by_the_day_it_came_in(cl, monkeypatch):
    """The hourly emptying finds a file's days over, and waits for its turn at that place (or is busy with a big folder
    before it gets there). Meanwhile the file is deleted for good by hand, and the folder it was in goes to the Trash
    whole, to that very place, with a file of the same name in it. After the wait only the file's own date was looked
    at, which is of long before: it was gone for good, out of a folder deleted a moment ago."""
    from onenas import files
    old, pic = _known("T1/Box/a.jpg"), _known("T1/pic.jpg")
    _trash(cl, old, pic)                                                  # each by itself, long ago
    _run("UPDATE moves SET moved_at = moved_at - interval '31 days'")
    a, b = _known("T1/Box/a.jpg"), _known("T1/Box/b.jpg")                 # saved again since
    before, now = {i: _knows(i) for i in (a, b)}, time.time()
    # as the disk has it: a file was last touched years ago, a folder has changed just now
    monkeypatch.setattr(files, "_when", lambda full: now - (1000 * 86400 if os.path.isfile(full) else 0))
    assert look_at_trash(monkeypatch, -31) == 0                           # when it had just come
    with monkeypatch.context() as m:
        began = _after_a_wait(m, "_to_delete/T1/Box/a.jpg",
                              lambda: cl.post("/api/trash/delete", json={"paths": ["_to_delete/T1/Box/a.jpg"]}), lambda: _trash(cl, folders=["T1/Box"]))
        assert files.empty_old() == 1 and began                           # the other one's days were over, and nothing came in its place
    assert not os.path.exists(_full("_to_delete/T1/pic.jpg")) and sorted(os.listdir(_full("_to_delete/T1/Box"))) == ["a.jpg", "b.jpg"]
    assert [(e["path"], e["folder"]) for e in cl.get("/api/trash").json()["items"]] == [("_to_delete/T1/Box", True)]
    assert files.empty_old() == 0 and _kept() == ["_to_delete/T1/Box/a.jpg", "_to_delete/T1/Box/b.jpg"]
    assert _restore(cl, "_to_delete/T1/Box") == ["T1/Box"]
    assert _at("T1/Box/a.jpg") == a and _at("T1/Box/b.jpg") == b and {i: _knows(i) for i in (a, b)} == before and _kept() == []


def test_things_in_one_folder_whose_days_are_over_go_in_one_round(cl, monkeypatch):
    """By the disk's own dates, for once. Deleting a file changes the date of the folder it was in, and says nothing about
    the others in there: of a folder that somebody moved into the Trash by hand one file would go, and the next one Trash
    days later."""
    from onenas import config, files
    monkeypatch.setattr(config, "TRASH_DAYS", 0.4 / 86400)                # a day is 0.4 s here
    for name in ("a.txt", "b.txt", "sub/c.txt"):
        _write(f"T1/Hand/{name}")
    os.makedirs(_full("_to_delete/T1"))
    os.rename(_full("T1/Hand"), _full("_to_delete/T1/Hand"))
    assert files.empty_old() == 0                                         # it's found there now
    time.sleep(0.5)
    assert files.empty_old() == 3 and not os.path.exists(_full("_to_delete/T1"))


def test_what_came_into_the_trash_lately_is_told_from_what_was_there(cl):
    """What the emptying and "Empty Trash" go by when a thing's turn has come (organize.came_since)."""
    from onenas import organize
    before = organize.arrivals()
    with organize.on_its_way("_to_delete/T1/x"), organize.on_its_way("T1/a", "T1/b"), organize.on_its_way("_to_delete/T1/y", "T1/y"):
        pass                                                              # deleted for good, moved in Browse, put back
    assert organize.arrivals() == before
    with organize.on_its_way("T1/Box", "_to_delete/T1/Box", folder=True):
        assert not organize.came_since(before, "_to_delete/T1/Box")       # not until it's done
    for rel, came in (("_to_delete/T1/Box", True), ("_to_delete/T1/Box/a.jpg", True), ("_to_delete/T1", True),
                      ("_to_delete/T1/Box (2)", False), ("_to_delete/T1/Bo", False), ("_to_delete/T2", False)):
        assert organize.came_since(before, rel) == came, rel
        assert not organize.came_since(before + 1, rel)                   # it was there already for one who looked after that
    # also when the move failed: it can be there all the same, and nothing is lost when it isn't
    with pytest.raises(organize.MoveError), organize.on_its_way("T1/c.jpg", "_to_delete/T1/c.jpg"):
        raise organize.MoveError("no")
    assert organize.came_since(before + 1, "_to_delete/T1/c.jpg")
    # and when more have come than are remembered, it can't be told, so nothing is deleted
    for i in range(1000):
        with organize.on_its_way(f"T1/{i}", f"_to_delete/T3/{i}"):
            pass
    assert organize.came_since(before + 1, "_to_delete/T2") and not organize.came_since(before + 2, "_to_delete/T2")


def test_what_is_kept_outlasts_a_start_of_onenas(cl):
    """The database is brought up to date at every start (db.init), also one of a version that kept nothing yet."""
    from onenas import db
    a, b = _known("T1/Box/a.jpg"), _known("T1/b.jpg")
    before = {i: _knows(i) for i in (a, b)}
    _trash(cl, b, folders=["T1/Box"])
    kept = _rows("SELECT * FROM trash_kept ORDER BY path")
    for _ in range(2):
        db.init()
    assert len(kept) == 2 and _rows("SELECT * FROM trash_kept ORDER BY path") == kept
    assert _restore(cl, "_to_delete/T1/Box", "_to_delete/T1/b.jpg") == ["T1/Box", "T1/b.jpg"] and {i: _knows(i) for i in (a, b)} == before
    _run("DROP TABLE trash_kept")
    _trash(cl, b)                                                         # as if it had gone there with that older version
    db.init()
    assert _kept() == [] and _restore(cl, "_to_delete/T1/b.jpg") == ["T1/b.jpg"]
    _scan()
    assert _at("T1/b.jpg") not in (None, b)                               # comes back as a new file, as it did then
    _trash(cl, _known("T1/c.jpg"))
    assert _kept() == ["_to_delete/T1/c.jpg"]
