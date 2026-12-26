"""Faults found by reading and using it, each with the test that shows it: the settings file, alerts from watched
searches, automations, where somebody stopped listening, and answers that are kept."""
import json
import os
import shutil

import pytest

from conftest import TEST_PASSWORD, client, reset_db
from test_fixes_s5b import OTHER, _file, _signin
from test_round20 import NAS

WEB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "web", "src")


@pytest.fixture()
def cl():
    reset_db()
    for d in ("X8", "Users"):
        shutil.rmtree(f"{NAS}/{d}", ignore_errors=True)
    os.makedirs(f"{NAS}/X8", exist_ok=True)
    return client(addons=())


@pytest.fixture()
def rentals():
    """With the Rentals add-on, whose properties a settings file carries too."""
    reset_db()
    return client(addons=("rentals",))


def _rows(sql, *params):
    from onenas import db
    with db.connect() as c:
        return c.execute(sql, params).fetchall()


def _src(name):
    with open(os.path.join(WEB, name), encoding="utf-8") as f:
        return f.read()


# ---------------------------------------------------------------- the settings file
SWAPPED = ("rules", "saved_searches", "properties", "playlists", "review_views")          # what Replace swaps for the file's


def _fill(cl):
    """One of each kind of thing a settings file carries, and two playlists."""
    assert cl.post("/api/rules", json={"name": "Taxes", "pattern": "1099", "target_folder": "Taxes"}).status_code == 200
    assert cl.post("/api/saved", json={"name": "Leases", "params": {"q": "lease"}}).status_code == 200
    assert cl.post("/api/properties", json={"name": "Duplex", "address": "1 Oak St"}).status_code == 200
    for name in ("Mix", "Run"):
        assert cl.post("/api/music/playlists", json={"name": name}).status_code == 200
    assert cl.put("/api/review/views", json=[{"name": "Sure ones", "min": 0.9}]).status_code == 200


def _here(cl):
    """What's here of each, by name."""
    at = {"rules": "/api/rules", "saved_searches": "/api/saved", "properties": "/api/properties", "playlists": "/api/music/playlists", "review_views": "/api/review/views"}
    return {k: sorted(x["name"] for x in cl.get(p).json()) for k, p in at.items()}


def _export(cl, **body):
    r = cl.post("/api/config-backup/export", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _preview(cl, f, **more):
    r = cl.post("/api/config-backup/preview", json={"file": json.dumps(f), **more})
    assert r.status_code == 200, r.text
    return r.json()


def _load(cl, f, **more):
    r = cl.post("/api/config-backup/restore", json={"file": json.dumps(f), "password": TEST_PASSWORD, **more})
    assert r.status_code == 200, r.text
    return r.json()


def test_replace_says_what_goes_also_where_the_file_has_nothing(rentals):
    """A file from before there were any playlists, loaded with Replace, takes yours away. The table that says what will
    change had no line for them."""
    cl = rentals
    before = _export(cl)
    assert [before[k] for k in SWAPPED] == [[]] * 5
    _fill(cl)
    all_here = _here(cl)
    p = _preview(cl, before, replace=True)
    assert [(p[k]["in_file"], p[k].get("here")) for k in SWAPPED] == [(0, 1), (0, 1), (0, 1), (0, 2), (0, 1)], p
    assert "here" not in p["play_positions"] and "here" not in p["settings"]          # those are never removed
    # added to what's here, nothing goes, and nothing more is said
    p = _preview(cl, before)
    assert [p[k] for k in SWAPPED] == [{"in_file": 0, "add": 0}] * 4 + [{"in_file": 0}]
    _load(cl, before)
    assert _here(cl) == all_here
    # and it is as the page said
    now = _export(cl)
    _load(cl, before, replace=True)
    assert _here(cl) == dict.fromkeys(SWAPPED, [])
    p = _preview(cl, now, replace=True)
    assert [(p[k]["in_file"], p[k]["here"]) for k in SWAPPED] == [(1, 0), (1, 0), (1, 0), (2, 0), (1, 0)]
    _load(cl, now, replace=True)
    assert _here(cl) == all_here


def test_replace_leaves_alone_what_the_file_says_nothing_about(rentals):
    """Without its playlists (taken out by hand, or from a NAS that doesn't have the Rentals add-on and so knows of no
    properties), a file says nothing about them. That was taken for: there are none."""
    from onenas import db
    cl = rentals
    _fill(cl)
    whole, all_here = _export(cl), _here(cl)
    for k in SWAPPED:
        f = {x: v for x, v in whole.items() if x != k}
        p = _preview(cl, f, replace=True)
        assert p[k]["in_file"] == 0 and "here" not in p[k], (k, p[k])
        _load(cl, f, replace=True)
        assert _here(cl) == all_here, k
    _load(cl, {k: whole[k] for k in ("format", "version")}, replace=True)
    assert _here(cl) == all_here

    # a NAS without the add-on: its file leaves the properties of the one it's loaded into alone
    with db.connect() as c:
        c.execute("ALTER TABLE properties RENAME TO away")
    f = _export(cl)
    with db.connect() as c:
        c.execute("ALTER TABLE away RENAME TO properties")
    assert "properties" not in f and [x["name"] for x in f["rules"]] == ["Taxes"]
    _load(cl, f, replace=True)
    assert _here(cl) == all_here


def test_replace_keeps_what_hangs_on_a_property_or_a_saved_search(rentals):
    """Loading a file with Replace took every property away and made it anew, also with the NAS's own file from a minute
    ago. Its units, tenants and rents went with it, and what you had said of its bank entries; the page said nothing of
    that. Every saved search lost its bell the same way."""
    cl = rentals
    duplex, cabin = (cl.post("/api/properties", json={"name": n, "address": a}).json()["id"] for n, a in (("Duplex", "1 Oak St"), ("Cabin", "2 Lake Rd")))
    for pid in (duplex, cabin):
        assert cl.post(f"/api/properties/{pid}/units", json={"name": "Unit A", "tenant": "Ann", "rent": 1200, "lease_end": "2027-01-31"}).status_code == 200
        _rows("INSERT INTO bank_accounts (account, property_id) VALUES (%s, %s) RETURNING account", f"Bank {pid}", pid)
        _rows("INSERT INTO bank_payees (payee_key, property_id, line) VALUES (%s, %s, '14') RETURNING payee_key", f"plumber {pid}", pid)
        _rows("INSERT INTO bank_txns (account, fitid, posted, amount, property_id, line, tagged_by) VALUES (%s, '1', '2026-02-03', -80, %s, '14', 'you') RETURNING id", f"Bank {pid}", pid)
    leases, bills = _watch(cl, "Leases", q="lease"), _watch(cl, "Bills", category="Bills")
    everything = lambda: [_rows(f"SELECT * FROM {t} ORDER BY 1") for t in ("properties", "units", "bank_accounts", "bank_payees", "bank_txns", "saved_searches")]
    f, before = _export(cl), everything()
    assert _load(cl, f, replace=True)["done"] == {"settings": 0, "rules": 0, "saved_searches": 2, "review_views": 0, "properties": 2, "playlists": 0, "play_positions": 0}
    assert everything() == before
    # what the file says of one is taken on, by the same property and the same search
    f["properties"] = [{**f["properties"][0], "name": "DUPLEX", "address": "1 Oak Street", "folders": ["Homes/Oak"], "keywords": ["Oak"]}, {"name": "Barn"}]
    f["saved_searches"] = [{"name": "Leases", "params": {"q": "lease", "kind": "pdf"}}, {"name": "Cars", "params": {"q": "car"}}]
    file = _file("X8/lease.pdf", text_content="a lease")
    _load(cl, f, replace=True)
    assert [(p["id"] == duplex, p["name"], p["address"], p["folders"], p["keywords"]) for p in _rows("SELECT * FROM properties ORDER BY id")] == \
        [(True, "DUPLEX", "1 Oak Street", ["Homes/Oak"], ["Oak"]), (False, "Barn", "", [], [])]
    assert [(u["property_id"], u["tenant"]) for u in _rows("SELECT * FROM units")] == [(duplex, "Ann")]                   # the cabin isn't in the file: it goes, and all of it
    assert [t["property_id"] for t in _rows("SELECT property_id FROM bank_txns ORDER BY id")] == [duplex, None]
    assert [(x["name"], x["watch"], x["id"] == leases) for x in _rows("SELECT * FROM saved_searches ORDER BY id")] == [("Leases", True, True), ("Cars", False, False)]
    assert _rows("SELECT watch_last_id FROM saved_searches WHERE id = %s", leases)[0]["watch_last_id"] == file and _look() == []          # it looks for something else: from now on
    asks = _src("security.ts").split("  cfgLoad: () => ", 1)[1].split("askPassword", 1)[0]
    assert 'c.plan?.properties.here ? " A property that isn\'t in the file is removed, with its units and tenants." : ""' in asks


def test_two_of_one_name_both_come_out_of_a_settings_file(rentals):
    """Two people can each have a playlist called "Favorites". The page counted both, and the second one was left out,
    songs and all: on a fresh NAS, and with Replace also where it had been all along."""
    cl = rentals
    songs = [_file(f"X8/Music/{n}.mp3") for n in "ab"]
    for s in songs:
        assert cl.post("/api/music/playlists", json={"name": "Favorites", "ids": [s]}).status_code == 200
    for a in ("1 Oak St", "2 Lake Rd"):
        assert cl.post("/api/properties", json={"name": "House", "address": a}).status_code == 200
        assert cl.post("/api/saved", json={"name": "House", "params": {"q": a}}).status_code == 200
    for field in ("name", "text"):
        assert cl.post("/api/rules", json={"name": "Tax", "pattern": "1099", "field": field, "add_tags": [field]}).status_code == 200
    state = lambda: [[r["song"] for r in _rows("SELECT item_id AS song FROM playlist_items ORDER BY playlist_id")], [p["address"] for p in _rows("SELECT * FROM properties ORDER BY id")],
                     [x["params"] for x in _rows("SELECT * FROM saved_searches ORDER BY id")], [r["add_tags"] for r in cl.get("/api/rules").json()]]
    f, before = _export(cl), state()
    assert before == [songs, ["1 Oak St", "2 Lake Rd"], [{"q": "1 Oak St"}, {"q": "2 Lake Rd"}], [["name"], ["text"]]]
    p = _preview(cl, f, replace=True)
    _load(cl, f, replace=True)
    assert state() == before and [p[k]["add"] for k in ("playlists", "properties", "saved_searches", "rules")] == [2] * 4
    for t in ("playlists", "properties", "saved_searches", "rules"):
        _rows(f"DELETE FROM {t} RETURNING id")
    _load(cl, f)                                        # on a fresh NAS
    assert state() == before
    _load(cl, f)                                        # a second time adds nothing
    assert state() == before


def test_the_page_has_a_line_for_what_a_settings_file_removes():
    """The table left out every kind the file has none of, also when loading the file removes the ones here."""
    page = _src("security.ts").split("export async function cfgPreview()", 1)[1].split("\n}\n", 1)[0]
    assert 'v && (v.in_file || v.here || k === "settings") ?' in page
    assert '`${theHere(v.here)} ${v.here === 1 ? "is" : "are"} removed`' in page


def _made(**parts):
    """A settings file with these parts only, as if written by hand."""
    return {"format": "onenas-settings", "version": 1, **parts}


def test_one_review_view_that_cant_be_used_doesnt_empty_the_list(cl):
    """One view in the file that OneNAS refuses (no name, or a grouping from a newer version) removed every Review view,
    the ones already here too, also with "Add to the ones here"."""
    from onenas import db
    mine = [{"name": "Sure ones", "min": 0.9}, {"name": "By folder", "by": "to"}]
    good = {"name": "From the file", "max": 0.5}
    views = lambda: cl.get("/api/review/views").json()
    for bad in ({"name": " "}, {"by": "to"}, {"name": "Newer", "by": "moon phase"}, {"name": "Odd", "kind": "nothing"}, {"name": "Broken", "min": "lots"}, "text"):
        f = _made(review_views=[bad, good, {"name": "sure ones", "min": 0.1}])
        assert cl.put("/api/review/views", json=mine).json() == mine
        assert _load(cl, f)["done"]["review_views"] == 3 and views() == [*mine, good], bad
        assert _preview(cl, f)["review_views"] == {"in_file": 2}, bad                   # the page counts what can be used of it
        _load(cl, f, replace=True)
        assert views() == [good, {"name": "sure ones", "min": 0.1}], bad
    # nothing in it that can be used: added, nothing changes; with Replace the page says that the ones here go
    f = _made(review_views=[{"name": "Newer", "by": "moon phase"}])
    assert cl.put("/api/review/views", json=mine).json() == mine
    _load(cl, f)
    assert views() == mine and _preview(cl, f, replace=True)["review_views"] == {"in_file": 0, "here": 2}
    # one that's here already is left as it is, whatever this version would say of it
    old = [{"name": "From before", "by": "gone"}]
    with db.connect() as c:
        db.set_state(c, "review_views", json.dumps(old))
    _load(cl, _made(review_views=[good]))
    assert views() == [*old, good]
    # and there are never more than the thirty that Review shows
    assert cl.put("/api/review/views", json=[{"name": f"View {i}"} for i in range(29)]).status_code == 200
    _load(cl, _made(review_views=[good, {"name": "One too many"}]))
    assert len(views()) == 30 and views()[-1] == good


def test_a_settings_file_keeps_each_rules_place_in_the_order(cl):
    """Below 0 it came back as 0, and above 100,000 as 100,000, though the rules page takes both."""
    places = {"first": -5, "last": 250000, "lowest": -2 ** 31, "highest": 2 ** 31 - 1, "usual": 100}
    here = lambda: {r["name"]: r["priority"] for r in cl.get("/api/rules").json()}
    for name, p in places.items():
        assert cl.post("/api/rules", json={"name": name, "pattern": name, "priority": p}).status_code == 200
    f = _export(cl)
    for r in cl.get("/api/rules").json():
        assert cl.delete(f"/api/rules/{r['id']}").status_code == 200
    _load(cl, f)
    assert here() == places
    # one that no rule can have, from a file written by hand, is as near as it gets; one that isn't a number is the usual one
    _load(cl, _made(rules=[{"name": n, "pattern": n, "priority": p} for n, p in (("far", 10 ** 12), ("under", -10 ** 12), ("word", "soon"), ("none", None))]))
    assert [here()[n] for n in ("far", "under", "word", "none")] == [2 ** 31 - 1, -2 ** 31, 100, 100]


def test_a_number_beyond_all_bounds_in_a_settings_file_costs_only_itself(cl):
    """Only a file written by hand has one. Looking at it or loading it ended in a bare "Internal Server Error", and as a
    place in a recording it was kept, after which "Continue listening" ended in one every time."""
    book, more = _file("X8/book.m4b"), _file("X8/more.m4b")
    settings = lambda: {k: cl.get("/api/settings").json()["values"][k] for k in ("scan_interval_min", "music_folder")}
    every = settings()["scan_interval_min"]
    for much in (float("inf"), float("-inf"), float("nan"), 10 ** 400):
        odd = {"scan_interval_min": much} if isinstance(much, float) else {}
        f = _made(settings={**odd, "music_folder": "Tunes"}, rules=[{"name": "a", "pattern": "b", "priority": much}],
                  review_views=[{"name": "Odd", "min": much}, {"name": "Good", "min": 0.5}],
                  play_positions=[{"path": "X8/book.m4b", "position": much}, {"path": "X8/book.m4b", "position": 60, "duration": much}, {"path": "X8/more.m4b", "position": 70}])
        assert _preview(cl, f)["settings"]["skipped"] == list(odd), much
        assert _load(cl, f, replace=True)["done"]["play_positions"] == 1, much
        assert settings() == {"scan_interval_min": every, "music_folder": "Tunes"}, much
        assert {"name": "Good", "min": 0.5} in cl.get("/api/review/views").json() and len(cl.get("/api/rules").json()) == 1, much
        assert _going(cl) == [(more, 70)] and _place(cl, book) == 0, much
        assert cl.put("/api/settings", json={"music_folder": "Music"}).status_code == 200
        _rows("DELETE FROM listen_progress RETURNING who")


def test_a_settings_file_carries_how_a_browser_looks_and_nothing_of_a_person(cl):
    """It took along the recent searches, and the saved signature cut off at 2,000 characters: loaded, that broken one
    went over the good one."""
    from onenas import configbackup
    sign = "data:image/png;base64," + "iVBORw0KGgo" * 500
    kept = {"onenas.accent": "#5b5bd6", "onenas.layout": "list"}
    theirs = {"onenas.sign": sign, "onenas.recentSearches": '["divorce lawyer"]', "onenas.renamePattern": "Smith {date}"}
    f = _export(cl, browser={**theirs, "onenas.accentCss": "x" * 3000, **kept, "other": "x"})
    assert f["browser"] == kept                         # and what's too long is left out, not cut
    # one that an older version made doesn't bring them back either
    old = {**f, "browser": {**theirs, "onenas.sign": sign[:2000], **kept}}
    assert _preview(cl, old)["browser"] is True and _load(cl, old)["browser"] == kept
    old["browser"] = {**theirs, "onenas.sign": sign[:2000]}
    assert _preview(cl, old)["browser"] is False and not _load(cl, old)["browser"]
    assert not _load(cl, {k: v for k, v in f.items() if k != "browser"})["browser"]
    # the same three that a browser forgets when somebody signs out there
    three = _src("signed-out.ts").split("const THEIRS = ", 1)[1].split(";", 1)[0]
    assert {f"onenas.{k}" for k in json.loads(three)} == configbackup.THEIRS == set(theirs)


def test_a_passphrase_that_isnt_text_doesnt_open_the_file(cl):
    """A number in its place, which only somebody's own script can send, was answered with a bare "Internal Server Error"."""
    f = _export(cl, passphrase="12345678", password=TEST_PASSWORD)
    said = "That passphrase doesn't open the passwords and keys in this file"
    for wrong in ("87654321", 12345678, 1.5, True, ["12345678"], {"a": 1}):
        for at in ("preview", "restore"):
            r = cl.post(f"/api/config-backup/{at}", json={"file": json.dumps(f), "password": TEST_PASSWORD, "passphrase": wrong})
            assert (r.status_code, r.json()["detail"]) == (400, said), (at, wrong)
    assert _preview(cl, f, passphrase="12345678")["secrets_opened"] and _load(cl, f, passphrase="12345678")["done"]
    # without passwords in the file there's nothing to open, whatever is sent along
    assert _load(cl, _export(cl), passphrase=12345678)["done"]


# ---------------------------------------------------------------- music
def _listeners(cl):
    """The owner, Ann and Bob, and a long recording all three may hear."""
    for name in ("Ann", "Bob"):
        assert cl.post("/api/accounts", json={"name": name, "password": OTHER, "role": "viewer"}).status_code == 200
    book = _file("X8/Books/book.m4b", meta=json.dumps({"Artist": "A. Writer", "Album": "Book", "Title": "Book"}))
    return cl, _signin("Ann"), _signin("Bob"), book


def _stop(who, item, seconds):
    r = who.put(f"/api/music/position/{item}", json={"position": seconds, "duration": 4000})
    assert r.status_code == 200, r.text


def _place(who, item):
    return who.get(f"/api/music/position/{item}").json()["position"]


def _going(who):
    return [(t["id"], t["position"]) for t in who.get("/api/music/continue").json()]


def test_each_account_has_its_own_place_in_a_recording(cl):
    """Where somebody stopped was kept once for the whole household: the next one to listen began there and wrote over
    it, "Continue listening" was everybody's, and whoever finished took the others' place away."""
    cl, ann, bob, book = _listeners(cl)
    _stop(ann, book, 1200)
    assert _place(ann, book) == 1200 and _going(ann) == [(book, 1200)]
    for other in (bob, cl):
        assert other.get(f"/api/music/position/{book}").json() == {"position": 0, "duration": None} and _going(other) == []
    _stop(bob, book, 300)
    _stop(cl, book, 60)
    assert [_place(w, book) for w in (ann, bob, cl)] == [1200, 300, 60]
    assert [_going(w) for w in (ann, bob, cl)] == [[(book, 1200)], [(book, 300)], [(book, 60)]]
    _stop(bob, book, 3990)                              # he has finished it: the others haven't
    assert [_place(w, book) for w in (ann, bob, cl)] == [1200, 0, 60]
    assert [_going(w) for w in (ann, bob, cl)] == [[(book, 1200)], [], [(book, 60)]]


def test_the_places_of_the_whole_household_go_to_everybody_once(cl):
    """Those from before are nobody's in particular. Everybody gets them, so that nobody loses theirs."""
    from onenas import db
    cl, ann, bob, book = _listeners(cl)
    with db.connect() as c:                             # as the version before leaves it
        c.execute("DROP TABLE IF EXISTS listen_progress")
        c.execute("DELETE FROM state WHERE key LIKE 'migrated_listen%'")
        c.execute("INSERT INTO play_positions (item_id, position, duration, updated_at) VALUES (%s, 700, 4000, '2026-12-01')", (book,))
    db.init()
    assert [_going(w) for w in (cl, ann, bob)] == [[(book, 700)]] * 3
    # and only once: what somebody finished, or went on with, isn't put back at the next start
    _stop(ann, book, 3990)
    _stop(bob, book, 900)
    db.init()
    assert [_place(w, book) for w in (cl, ann, bob)] == [700, 0, 900]


def test_a_settings_file_carries_the_owners_places(cl):
    """Accounts aren't in the file, and so their places aren't either: loaded, it gives the owner back their own."""
    cl, ann, bob, book = _listeners(cl)
    _stop(ann, book, 1200)
    assert _export(cl)["play_positions"] == []
    _stop(cl, book, 60)
    f = _export(cl)
    assert f["play_positions"] == [{"path": "X8/Books/book.m4b", "position": 60, "duration": 4000}]
    _stop(cl, book, 3990)
    assert _load(cl, f)["done"]["play_positions"] == 1
    assert [_place(w, book) for w in (cl, ann, bob)] == [60, 1200, 0]
    _stop(cl, book, 90)                                 # further on by now: the file doesn't take that away
    assert _load(cl, f, replace=True)["done"]["play_positions"] == 0 and _place(cl, book) == 90


# ---------------------------------------------------------------- alerts from watched searches
def _watch(cl, name, **params):
    sid = cl.post("/api/saved", json={"name": name, "params": params}).json()["id"]
    assert cl.put(f"/api/saved/{sid}/watch", json={"on": True}).json()["watch"] is True
    return sid


def _set(item, **cols):
    """What the reader, the AI or a person fills in later."""
    from onenas import db
    with db.connect() as c:
        c.execute(f"UPDATE items SET {', '.join(f'{k} = %s' for k in cols)} WHERE id = %s", [*cols.values(), item])


def _look():
    """One look, as the worker takes every five minutes: what it tells, by title and names."""
    from onenas import db, notify
    with db.connect() as c:
        return [m[:2] for m in notify.watch_alerts(c)]


def test_a_watched_search_tells_of_a_file_that_only_matches_later(cl):
    """Each look went on from the newest file there was. One whose text wasn't read by then, or that only got its
    category, tags and sender from the AI after it, never rang the bell."""
    old = _file("X8/old.pdf")
    for name, params in (("Bills", {"category": "Bills"}), ("Leases", {"q": " lease "}), ("Taxes", {"tag": "taxes"}), ("Acme", {"correspondent": "Acme, Inc."})):
        _watch(cl, name, **params)
    scan = _file("X8/scan.pdf")
    assert _look() == []
    _set(scan, text_content="the lease")
    assert _look() == [("1 new in “Leases”", "scan.pdf")]
    _set(scan, category="Bills", tags=["taxes"], correspondent="Acme, Inc.", title="Acme bill")
    assert sorted(_look()) == [("1 new in “Acme”", "Acme bill"), ("1 new in “Bills”", "Acme bill"), ("1 new in “Taxes”", "Acme bill")]
    assert _look() == []
    # never twice, not even when it stops matching for a while; and one that comes in meanwhile is told of by itself
    _set(scan, category="Home")
    assert _look() == []
    _set(scan, category="Bills")
    _file("X8/next.pdf", category="Bills")
    assert _look() == [("1 new in “Bills”", "next.pdf")] and _look() == []
    # what was there before the bell isn't new, whatever is filled in about it now
    _set(old, category="Bills", tags=["taxes"], text_content="an old lease")
    assert _look() == []


def test_a_watched_search_gives_a_file_thirty_days_to_match(cl):
    """Tagging the papers of last spring today isn't news. What was told of is only remembered for as long, too."""
    from onenas import db
    sid = _watch(cl, "Bills", category="Bills")
    told = lambda: [r["item_id"] for r in _rows("SELECT item_id FROM watch_told WHERE search_id = %s ORDER BY 1", sid)]
    mark = lambda: _rows("SELECT watch_last_id AS m FROM saved_searches WHERE id = %s", sid)[0]["m"]
    a, b, d = (_file(f"X8/{n}.pdf") for n in "abd")
    age = lambda item, days: _rows("UPDATE items SET added_at = now() - make_interval(days => %s) WHERE id = %s RETURNING id", days, item)
    age(a, 31), age(b, 29)
    for i in (a, b, d):
        _set(i, category="Bills")
    assert _look() == [("2 new in “Bills”", "d.pdf, b.pdf")]
    assert (mark(), told()) == (a, [b, d])
    age(b, 31)
    assert _look() == [] and (mark(), told()) == (b, [d])
    with db.connect() as c:
        c.execute("DELETE FROM items WHERE id = %s", (d,))          # a file that goes takes its line with it
    assert _look() == [] and told() == []


def test_the_bell_starts_afresh_when_its_switched_on_again(cl):
    sid = _watch(cl, "Bills", category="Bills")
    first = _file("X8/first.pdf", category="Bills")
    assert _look() == [("1 new in “Bills”", "first.pdf")]
    assert cl.put(f"/api/saved/{sid}/watch", json={"on": False}).json()["watch"] is False
    away = _file("X8/away.pdf", category="Bills")
    assert _look() == []
    assert cl.put(f"/api/saved/{sid}/watch", json={"on": True}).status_code == 200
    assert _look() == [] and _rows("SELECT * FROM watch_told") == []          # not what came while it was off
    _set(away, category="Home")
    _set(away, category="Bills")
    _set(first, title="First")
    assert _look() == []
    _rows("UPDATE saved_searches SET watch_last_id = NULL WHERE id = %s RETURNING id", sid)          # one that doesn't know since when
    assert _look() == []
    # a big copy is counted in full
    _rows("""INSERT INTO items (path, name, ext, status, category) SELECT 'X8/Big/' || n || '.pdf', n || '.pdf', '.pdf', 'done', 'Bills'
             FROM generate_series(1, 400) n RETURNING id""")
    assert _look() == [("400 new in “Bills”", "400.pdf, 399.pdf, 398.pdf and 397 more")] and _look() == []
    assert cl.delete(f"/api/saved/{sid}").status_code == 200 and _rows("SELECT * FROM watch_told") == []


# ---------------------------------------------------------------- automations
def _batch():
    from onenas import automations, db
    with db.connect() as c:
        return automations.next_batch(c)


def _tags(item):
    return _rows("SELECT tags FROM items WHERE id = %s", item)[0]["tags"]


def _leases(**more):
    return {"name": "Leases", "match": {"field": "text", "match_type": "contains", "pattern": "lease agreement"}, "actions": {"add_tags": ["lease"]}, **more}


def test_an_automation_thats_off_isnt_started_on_the_files_here(cl):
    """ "Run on files already here" said "Started" and did nothing: only the ones that are on are looked at, and switching
    it on afterwards starts with the files that arrive from then."""
    old = _file("X8/old.txt", text_content="a lease agreement")
    aid = cl.post("/api/automations", json=_leases(enabled=False)).json()["id"]
    _rows("INSERT INTO automation_runs (automation_id, item_id, matched) VALUES (%s, %s, false) RETURNING item_id", aid, old)
    state = lambda: [_rows(f"SELECT * FROM {t} ORDER BY 1") for t in ("automations", "automation_runs", "activity")]
    before = state()
    r = cl.post(f"/api/automations/{aid}/existing")
    assert r.status_code == 409 and r.json()["detail"] == "“Leases” is switched off. Turn it on first, then run it on the files already here."
    assert state() == before                            # and it isn't in the log as started
    assert cl.put(f"/api/automations/{aid}", json=_leases(enabled=True)).status_code == 200
    assert cl.post(f"/api/automations/{aid}/existing").json() == {"ok": True}
    assert _batch() == 1 and _tags(old) == ["lease"]
    assert cl.post("/api/automations/999/existing").status_code == 404
    assert """data-act="auRun" data-i="${i}" ${a.enabled ? "" : 'disabled title=""" in _src("automations.ts")          # greyed out there, as on the phone


def test_an_automation_for_a_folder_outside_the_nas_is_refused(cl):
    """ "..", typed as the folder to look in, was kept as no folder at all: the automation was for every file on the NAS."""
    kept = lambda: _rows("SELECT match->>'folder' AS f FROM automations ORDER BY id")
    looks = lambda folder: _leases(match={"field": "text", "match_type": "contains", "pattern": "lease agreement", "folder": folder})
    aid = cl.post("/api/automations", json=looks("X8/Papers")).json()["id"]
    for bad in ("..", "../Photos", "X8/../..", " .. ", "/..", "..\\Photos"):
        for r in (cl.post("/api/automations", json=looks(bad)), cl.put(f"/api/automations/{aid}", json=looks(bad)), cl.post("/api/automations/test", json=looks(bad))):
            assert r.status_code == 400 and r.json()["detail"] == "The folder must be inside OneNAS", (bad, r.text)
        assert kept() == [{"f": "X8/Papers"}], bad
    # no folder, and the top of the NAS however it's written, is still all of it
    for top in ("", None, "/", ".", "./", " ", "X8/.."):
        assert cl.put(f"/api/automations/{aid}", json=looks(top)).status_code == 200 and kept() == [{"f": ""}], top


def test_run_on_files_already_here_takes_the_oldest_too(cl):
    """Files from before OneNAS wrote down when each one came in have no such day. The page counted them in ("Do this for
    the 2 matching files already here?"), and the run passed them by."""
    old = _file("X8/old.txt", text_content="a lease agreement", added_at=None, mtime="2019-03-04T12:00:00Z")
    new = _file("X8/new.txt", text_content="a lease agreement", doc_date="2024-05-06")
    does = _leases(actions={"add_tags": ["lease"], "folder": "X8/Filed/{year}"})
    assert cl.post("/api/automations/test", json=does).json()["matched"] == 2
    aid = cl.post("/api/automations", json=does).json()["id"]
    assert _batch() == 0                                # by itself it's for what arrives from now on
    assert cl.post(f"/api/automations/{aid}/existing").json() == {"ok": True}
    assert _batch() == 2 and _tags(old) == _tags(new) == ["lease"]
    paths = [r["path"] for r in _rows("SELECT path FROM items ORDER BY id")]
    assert paths == ["X8/Filed/2019/old.txt", "X8/Filed/2024/new.txt"]           # not under this year, as if it came today
    # a change to it is again for new files only: these two stay as they are, whatever it says by then
    other = _file("X8/other.txt", text_content="a water bill", added_at=None)
    does["match"]["pattern"], does["actions"] = "water bill", {"add_tags": ["water"]}
    assert cl.put(f"/api/automations/{aid}", json=does).status_code == 200
    assert _batch() == 0 and _tags(other) == []


def test_the_form_counts_the_files_of_its_own_folder_while_thats_away(cl):
    """An automation for the folder "Old " (with a space at the end), whose drive is unplugged: the form, and the question
    of "Run on files already here", gave the number of its neighbour "Old", though saving it leaves its folder as it is."""
    for name in ("Old /a.txt", "Old /b.txt", "Old/c.txt"):
        _file(f"X8/{name}")
    looks = lambda folder: {"name": "A", "match": {"field": "any", "match_type": "contains", "pattern": "", "folder": folder, "category": ""}, "actions": {"add_tags": ["seen"]}}
    aid = cl.post("/api/automations", json=looks("X8/Old ")).json()["id"]
    found = lambda body: sorted(x["path"] for x in cl.post("/api/automations/test", json=body).json()["sample"])
    assert found(looks("X8/Old ")) == ["X8/Old /a.txt", "X8/Old /b.txt"]
    os.rename(f"{NAS}/X8/Old ", f"{NAS}/X8/Away")
    saved = next(a for a in cl.get("/api/automations").json() if a["id"] == aid)
    assert saved["match"]["folder"] == "X8/Old "
    assert found(looks("X8/Old ")) == ["X8/Old /a.txt", "X8/Old /b.txt"]            # as the forms send it: without saying which one it is
    assert found(saved) == ["X8/Old /a.txt", "X8/Old /b.txt"]                       # as the list's button does
    # what no automation has is still what was typed
    assert found(looks("X8/Old  ")) == found(looks(" X8/Old/")) == ["X8/Old/c.txt"]


# ---------------------------------------------------------------- answers that are kept (memo.py)
def test_a_count_made_while_a_change_lands_isnt_kept(cl, monkeypatch):
    """The counter moves with a change to the files, and the change is there for others a moment later, when it's all
    in. A count made in between was kept under the new number: Duplicates, the clean-up plan and the folders' sizes went
    on showing it until something else changed."""
    from onenas import db, memo
    monkeypatch.setenv("ONENAS_MEMO", "1")
    memo.forget()
    made = []
    new = lambda n: f"INSERT INTO items (path, name, ext, status) VALUES ('X8/{n}.txt', '{n}.txt', '.txt', 'done')"
    with db.connect() as c, db.connect() as other:
        count = lambda: made.append(1) or c.execute("SELECT count(*) AS n FROM items").fetchone()["n"]
        kept = lambda **how: (memo.get(c, "x8", count, **how), len(made))
        with other.transaction():
            other.execute(new("one"))
            assert kept() == (0, 1)                     # not there yet for anybody else
        assert kept() == (1, 2)
        assert kept() == (1, 2)                         # and with nobody changing anything it's counted once
        with other.transaction():
            other.execute("SELECT count(*) FROM items")          # somebody who only reads
            memo.forget()
            assert kept() == (1, 3) and kept() == (1, 3)
        # a page that may be a little old still is, instead of counting again at every visit
        with other.transaction():
            other.execute(new("two"))
            assert kept(stale=60) == (1, 3)
            memo.forget()
            assert kept(stale=60) == (1, 4) and kept(stale=60) == (1, 4)
        assert kept(stale=60) == (1, 4) and kept() == (2, 5)


def test_tasks_counts_down_the_jobs_that_keep_their_place_elsewhere(cl, monkeypatch):
    """Making thumbnails, learning what's in photos and sorting the library don't note in a file's own row that it's done,
    and Tasks kept its count until such a row changed: it went on saying "57 waiting" after the last one was done, up to
    the next scan, an hour on a quiet NAS."""
    from onenas import background, db, library, memo, pictures, tasks
    monkeypatch.setenv("ONENAS_MEMO", "1")
    memo.forget()
    tasks._counts.clear()           # what another test finished and nobody wrote down yet
    monkeypatch.setattr(background, "_make", lambda rows: 0)
    monkeypatch.setattr(background, "BATCH", 3)
    monkeypatch.setattr(background.os, "access", lambda *a: True)
    for name, does in (("ready", lambda: True), ("chip_setup", lambda c: None), ("_picture", lambda r: None)):
        monkeypatch.setattr(pictures, name, does)
    for n in range(5):
        _file(f"X8/p{n}.jpg")
    for n in range(2):
        _file(f"X8/Movies/Film {n} (2010).mp4", meta="{}")
    assert cl.put("/api/settings", json={"picture_search": True}).status_code == 200
    counted, count = [], tasks._waiting
    monkeypatch.setattr(tasks, "_waiting", lambda c: counted.append(1) or count(c))

    def left():
        t = {x["key"]: x for x in cl.get("/api/tasks").json()["tasks"]}
        return [t[k]["left"] for k in ("thumbs", "pictures", "library")]

    def work(key, fn, *args):
        """One batch, as the worker does it, and a few seconds later what it has done is written down."""
        with db.connect() as c:
            n = tasks.run(key, fn, c, *args)
            tasks.flush(c)
        return n

    assert left() == [7, 7, 2]
    assert work("thumbs", background.thumbs_ahead) == 3 and left() == [4, 7, 2]
    assert work("pictures", pictures.next_batch, 5) == 5 and left() == [4, 2, 2]
    while work("thumbs", background.thumbs_ahead) + work("pictures", pictures.next_batch, 5) + work("library", library.next_batch):
        pass
    assert left() == [0, 0, 0]
    assert len(counted) == 1                            # taken off, not counted again: with a million files that takes seconds
    # what comes in is counted, and what was done before that isn't taken off it
    _file("X8/p9.jpg")
    with db.connect() as c:
        now = tasks._left(c, stale=0)
    assert [now[k] for k in ("thumbs", "pictures", "library")] == [1, 1, 0] and len(counted) == 2
