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
