"""Fixes to search, its filters, Browse and the folder list behind "Move to…"."""
import json
import os
import shutil

import pytest

from conftest import TEST_PASSWORD, client, reset_db

OTHER = "Another-Strong-Pass-88"


def _sweep():
    """What these tests put under the data folder (and the home folders other tests left there)."""
    from onenas import config
    for n in os.listdir(config.DATA_ROOT) if os.path.isdir(config.DATA_ROOT) else []:
        if n.startswith(("S3a", "Users")):
            shutil.rmtree(os.path.join(config.DATA_ROOT, n), ignore_errors=True)


@pytest.fixture()
def cl():
    reset_db()
    _sweep()
    yield client(addons=())
    _sweep()


def _file(rel, body=b"x", **cols):
    from onenas import config, db
    full = os.path.join(config.DATA_ROOT, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    open(full, "wb").write(body)
    keys = ["path", "name", "ext", "status", "size", *cols]
    vals = [rel, os.path.basename(rel), os.path.splitext(rel)[1].lower(), "done", len(body), *cols.values()]
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(keys)}) VALUES ({', '.join(['%s'] * len(keys))}) "
                         "ON CONFLICT (path) DO UPDATE SET status='done' RETURNING id", vals).fetchone()["id"]


def _folder(rel):
    from onenas import config
    os.makedirs(os.path.join(config.DATA_ROOT, rel), exist_ok=True)


def _signin(name):
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


# ---------------------------------------------------------------- the folder list ("Move to…", the folder boxes)
def test_folder_list_leaves_out_other_homes_and_locked_folders(cl):
    from onenas import config
    assert cl.post("/api/accounts", json={"name": "Mom", "password": OTHER, "role": "editor"}).status_code == 200
    assert cl.post("/api/accounts", json={"name": "Dad", "password": OTHER, "role": "viewer"}).status_code == 200
    dad_id = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Dad")
    homes = config.HOMES_FOLDER
    _file(f"{homes}/Mom/Recipes/pie.txt")
    _file(f"{homes}/Mom/Diary/2026/day.txt")
    _file("S3a/Docs/a.txt")
    _file("S3a/Vault/Inner/x.txt")
    _file("S3a/Open/y.txt")
    everything = cl.get("/api/folders?depth=4").json()
    assert {f"{homes}/Mom", f"{homes}/Mom/Diary", f"{homes}/Mom/Diary/2026", f"{homes}/Dad", "S3a/Vault/Inner"} <= set(everything)   # the owner sees every folder

    # somebody else's home folder: not its name, nor anything in it
    mom, dad = _signin("Mom"), _signin("Dad")
    got = dad.get("/api/folders?depth=4").json()
    assert {"S3a", "S3a/Docs", homes, f"{homes}/Dad"} <= set(got)
    assert not [p for p in got if p.startswith(f"{homes}/Mom")], got
    assert f"{homes}/Mom/Diary" in mom.get("/api/folders?depth=4").json()          # her own
    # …but a folder she shared with him is one he can pick, and only that one
    assert mom.post("/api/shared/folders", json={"path": f"{homes}/Mom/Recipes", "users": [dad_id]}).status_code == 200
    got = _signin("Dad").get("/api/folders?depth=4").json()
    assert [p for p in got if p.startswith(f"{homes}/Mom")] == [f"{homes}/Mom/Recipes"], got

    # a locked folder: nobody's list names it or what's inside, the owner's neither (it takes the password)
    assert cl.post("/api/locked", json={"path": "S3a/Vault"}).status_code == 200
    for who in (cl, mom, _signin("Dad")):
        got = who.get("/api/folders?depth=4").json()
        assert "S3a/Open" in got and not [p for p in got if p.startswith("S3a/Vault")], got
    assert [f["name"] for f in cl.get("/api/browse?path=S3a").json()["folders"] if f["locked"]] == ["Vault"]    # Browse still shows the owner its lock


def test_folder_list_agrees_with_browse_about_the_nas_own_places(cl, monkeypatch):
    """What Browse never shows isn't offered either: the NAS's own folders at the top of a drive, and the
    main folder where it turns up again inside one (its locked and private folders would be named there)."""
    import json
    from onenas import db, storage
    for rel in ("S3aVol/Shared/Docs", "S3aVol/@kvm/vm1", "S3aVol/@home/me/Private"):
        _folder(rel)
    monkeypatch.setattr(storage, "configured", lambda conn: [{"path": "/volume9", "name": "S3aVol"}])
    with db.connect() as c:
        db.set_state(c, "main_twice", json.dumps(["S3aVol/@home/me"]))
    got = [p for p in cl.get("/api/folders?depth=4").json() if p.startswith("S3aVol")]
    assert got == ["S3aVol", "S3aVol/@home", "S3aVol/Shared", "S3aVol/Shared/Docs"], got
    assert {f["name"] for f in cl.get("/api/browse?path=S3aVol&hidden=1").json()["folders"]} == {"@home", "Shared"}


def test_folder_list_keeps_the_folders_nearest_the_top(cl):
    """More folders than the list holds: it used to stop partway through the alphabet, and whole top
    folders were missing. Now the deepest are the ones left out."""
    from onenas import config
    for i in range(30):
        for j in range(40):
            _folder(f"S3a-A/sub{i:02d}/deep{j:02d}")
    _folder("S3a-Z/Taxes/2026")
    got = cl.get("/api/folders?depth=4").json()
    assert len(got) == 1000                                   # what a picker takes as "there are more"
    mine = [p for p in got if p.startswith("S3a-")]
    assert {"S3a-A", "S3a-Z", "S3a-Z/Taxes"} | {f"S3a-A/sub{i:02d}" for i in range(30)} <= set(mine), [p for p in mine if p.count("/") < 2]
    assert len([p for p in mine if p.count("/") == 2]) < 1201                     # the third level is where it ran out
    assert got == sorted(got, key=lambda p: p.split("/"))    # in the order it always had: a folder, then what's in it
    # with room for all of them nothing is left out, and the order is the same
    shutil.rmtree(os.path.join(config.DATA_ROOT, "S3a-A"))
    _folder("S3a-A/one/two")
    from onenas import scanner
    everything = cl.get("/api/folders?depth=4").json()
    assert everything == scanner.list_folders(depth=4, limit=1000)                # what the owner got before, folder for folder
    got = [p for p in everything if p.startswith("S3a-")]
    assert got == ["S3a-A", "S3a-A/one", "S3a-A/one/two", "S3a-Z", "S3a-Z/Taxes", "S3a-Z/Taxes/2026"]
    assert [p for p in cl.get("/api/folders?depth=2").json() if p.startswith("S3a-")] == ["S3a-A", "S3a-A/one", "S3a-Z", "S3a-Z/Taxes"]
    assert [p for p in cl.get("/api/folders?depth=1").json() if p.startswith("S3a-")] == ["S3a-A", "S3a-Z"]


def test_folder_list_isnt_used_up_by_a_folder_with_hundreds_in_it(cl):
    """A folder for every movie and every artist filled the list by themselves, and Photos/2026 wasn't in it."""
    for i in range(600):
        _folder(f"S3a-Movies/M{i:03d}")
    for i in range(800):
        _folder(f"S3a-Music/A{i:03d}")
    for p in ("S3a-Docs/Taxes", "S3a-Photos/2026", "S3a-Photos/Trip", "S3a-Work/Plans/Old"):
        _folder(p)
    assert cl.post("/api/accounts", json={"name": "Mom", "password": OTHER, "role": "editor"}).status_code == 200
    for who in (cl, _signin("Mom")):
        got = who.get("/api/folders?depth=4").json()
        assert len(got) == 1000 and got == sorted(got, key=lambda p: p.split("/"))
        assert {"S3a-Docs/Taxes", "S3a-Photos/2026", "S3a-Photos/Trip", "S3a-Work/Plans"} <= set(got)
        movies, artists = ([p for p in got if p.startswith(d)] for d in ("S3a-Movies/", "S3a-Music/"))
        assert abs(len(movies) - len(artists)) <= 1 and len(movies) > 450      # what's left is shared by the two that are too long for it
        assert movies == [f"S3a-Movies/M{i:03d}" for i in range(len(movies))]  # the first ones of each


# ---------------------------------------------------------------- Browse: more files than it lists, and a folder that isn't there
def test_browse_says_when_it_lists_only_some_and_when_the_folder_is_gone(cl):
    from onenas import db
    with db.connect() as c:
        c.execute("INSERT INTO items (path, name, ext, status, size) "
                  "SELECT 'S3a/Big/f' || g || '.txt', 'f' || g || '.txt', '.txt', 'done', 1 FROM generate_series(1, 3001) g")
    big = cl.get("/api/browse?path=S3a/Big").json()
    assert len(big["files"]) == 3000 and big["more"] is True          # 3,000 as before (the iPhone app counts on that), and now the word
    assert "missing" not in big                                        # not on disk any more, but OneNAS still lists its files
    with db.connect() as c:
        c.execute("DELETE FROM items WHERE path = 'S3a/Big/f3001.txt'")
    full = cl.get("/api/browse?path=S3a/Big").json()
    assert len(full["files"]) == 3000 and "more" not in full          # exactly as many as fit: nothing more to say

    _file("S3a/Two/a.txt"); _file("S3a/Two/b.txt")
    _folder("S3a/Empty")
    assert set(cl.get("/api/browse?path=S3a/Two").json()) == {"path", "folders", "files"}
    assert set(cl.get("/api/browse?path=S3a/Empty").json()) == {"path", "folders", "files"}    # a new folder is empty, not gone
    assert set(cl.get("/api/browse").json()) == {"path", "folders", "files"}
    assert "missing" not in cl.get("/api/browse?path=S3a").json()      # nothing right in it, but it has folders
    # mistyped, renamed or deleted: still a 200 (the iPhone's photo backup lists a month's folder before making it), with the word
    gone = cl.get("/api/browse?path=S3a/Nope")
    assert gone.status_code == 200 and gone.json() == {"path": "S3a/Nope", "folders": [], "files": [], "missing": True}
    assert cl.get("/api/browse?path=S3a/Two/a.txt").json()["missing"] is True       # a file isn't a folder


def test_browse_doesnt_tell_other_accounts_that_a_locked_folder_is_there(cl):
    """To an account that isn't the owner a locked folder answered like one that doesn't exist, and still has to."""
    _file("S3a/Vault/Inner/x.txt")
    _folder("S3a/Open")
    assert cl.post("/api/locked", json={"path": "S3a/Vault"}).status_code == 200
    assert cl.post("/api/accounts", json={"name": "Ed", "password": OTHER, "role": "editor"}).status_code == 200
    ed = _signin("Ed")
    for inside in ("S3a/Vault", "S3a/Vault/Inner"):
        locked, never = ed.get(f"/api/browse?path={inside}").json(), ed.get(f"/api/browse?path={inside}x").json()
        assert locked == {"path": inside, "folders": [], "files": [], "missing": True}
        assert never == {**locked, "path": inside + "x"}
    assert "missing" not in ed.get("/api/browse?path=S3a/Open").json()
    mine = cl.get("/api/browse?path=S3a/Vault").json()                 # the owner is shown it's there, and what's in it once it's opened with the password
    assert "missing" not in mine and mine["folders"] == []
    assert cl.post("/api/locked/open", json={"password": TEST_PASSWORD}).status_code == 200
    assert [f["name"] for f in cl.get("/api/browse?path=S3a/Vault").json()["folders"]] == ["Inner"]


# ---------------------------------------------------------------- the numbers beside the search filters
def _person(name, item_ids):
    """Somebody on the People page who is in these photos."""
    from onenas import db
    with db.connect() as c:
        pid = c.execute("INSERT INTO people (name) VALUES (%s) RETURNING id", (name,)).fetchone()["id"]
        for i in item_ids:
            c.execute("INSERT INTO faces (item_id, box, score, embedding, person_id) VALUES (%s, %s, 0.9, %s::vector, %s)",
                      (i, [0.2, 0.2, 0.3, 0.3], str([0.1] * 128), pid))
    return pid


def _counts(rows):
    return {r["v"]: r["n"] for r in rows}


def test_filter_counts_are_for_the_one_person_searched(cl):
    hers = [_file(f"S3a/Photos/{n}.jpg", tags=["trip"]) for n in ("beach one", "beach two", "garden")]
    _file("S3a/Photos/beach three.jpg", tags=["trip"])
    _file("S3a/Docs/beach house lease.pdf", category="Home")
    anna = _person("Anna", hers)
    assert cl.get(f"/api/search?person={anna}").json()["total"] == 3
    f = cl.get(f"/api/facets?person={anna}").json()
    assert _counts(f["kind"]) == {"image": 3}                          # it was every file: 4 pictures and a PDF
    assert _counts(f["tag"]) == {"trip": 3} and f["category"] == [{"v": "__none__", "n": 3}]
    # with words as well, where the counts are taken from the matches
    assert cl.get(f"/api/search?person={anna}&q=beach&exact=1&mode=keyword").json()["total"] == 2
    f = cl.get(f"/api/facets?person={anna}&q=beach&exact=1").json()
    assert _counts(f["kind"]) == {"image": 2} and _counts(f["tag"]) == {"trip": 2}
    assert _counts(cl.get("/api/facets?q=beach&exact=1").json()["kind"]) == {"image": 3, "pdf": 1}     # nobody picked: as it was


def test_filter_counts_leave_out_what_the_search_leaves_out(cl):
    """Search's options "Never show these kinds" and "Never show these categories" (and sensitive pictures only)."""
    _file("S3a/F/a.pdf", category="Work")
    _file("S3a/F/b.jpg", category="Personal")
    never_pictures = cl.get("/api/facets?folder=S3a/F&not_kind=image").json()
    assert _counts(never_pictures["category"]) == {"Work": 1}          # it promised Personal 1, and the search then showed none
    # picking a kind lifts "never show these kinds" (both apps drop it then), so the kinds are all still offered,
    # each with the number of files a click on it gives
    assert _counts(never_pictures["kind"]) == {"pdf": 1, "image": 1}
    assert [r["name"] for r in cl.get("/api/search?folder=S3a/F&not_kind=image").json()["results"]] == ["a.pdf"]
    assert [r["name"] for r in cl.get("/api/search?folder=S3a/F&kind=image").json()["results"]] == ["b.jpg"]
    never_work = cl.get("/api/facets?folder=S3a/F&not_category=Work").json()
    assert _counts(never_work["kind"]) == {"image": 1} and _counts(never_work["category"]) == {"Work": 1, "Personal": 1}
    both = cl.get("/api/facets?folder=S3a/F&not_category=Work&not_kind=image").json()
    assert both["doc_type"] == [] and both["tag"] == [] and both["year"] == []
    assert _counts(both["kind"]) == {"image": 1} and _counts(both["category"]) == {"Work": 1}
    _file("S3a/F/c.jpg", sensitive=True, category="Personal")
    only = cl.get("/api/facets?folder=S3a/F&sensitive=only").json()
    assert _counts(only["kind"]) == {"image": 1} and _counts(only["category"]) == {"Personal": 1}
    assert cl.get("/api/search?folder=S3a/F&sensitive=only").json()["total"] == 1


# ---------------------------------------------------------------- "Smart only" when there's nothing to find by meaning
def test_smart_only_shows_matches_by_words_when_meaning_cant_be_searched(cl, monkeypatch):
    from onenas import config, reading
    _file("S3a/S/electric bill.txt")

    def down(text, kind="document"):
        raise reading.AIDown("down")
    monkeypatch.setattr(reading, "embed", down)
    smart = lambda **more: cl.get("/api/search", params={"q": "electric", "mode": "semantic", "exact": "1", **more}).json()
    # an AI is set up but isn't answering: it said "N files" over an empty list, under a note about matches by words
    monkeypatch.setattr(reading, "can_embed", lambda: True)
    r = smart()
    assert [x["name"] for x in r["results"]] == ["electric bill.txt"] and r["total"] == 1
    assert r["note"] == "Search by meaning isn't answering right now, so these are matches by words."
    # search by meaning isn't turned on at all: the same files, and a note, where there was neither
    monkeypatch.setattr(reading, "can_embed", lambda: False)
    r = smart()
    assert [x["name"] for x in r["results"]] == ["electric bill.txt"] and r["total"] == 1
    assert r["note"] == "Search by meaning isn't turned on, so these are matches by words."
    assert smart(folder="S3a/Elsewhere")["results"] == [] and smart(folder="S3a/Elsewhere")["total"] == 0
    # "Smart + keyword" was right already, and says nothing when meaning is simply off
    r = cl.get("/api/search?q=electric&mode=hybrid&exact=1").json()
    assert [x["name"] for x in r["results"]] == ["electric bill.txt"] and r["total"] == 1 and r["note"] is None

    # it answers, but no file here has been read for its meaning yet
    monkeypatch.setattr(reading, "embed", lambda text, kind="document": [0.01] * config.EMBED_DIM)
    monkeypatch.setattr(reading, "can_embed", lambda: True)
    r = smart()
    assert [x["name"] for x in r["results"]] == ["electric bill.txt"] and r["total"] == 1
    assert r["note"] == "Nothing here has been read for its meaning yet, so these are matches by words."
    # and once some have, "Smart only" is by meaning alone, as it was: the file that only has the word isn't in it
    near = _file("S3a/S/power company.txt", embedding=str([0.01] * config.EMBED_DIM))
    r = smart()
    assert [x["id"] for x in r["results"]] == [near] and r["note"] is None
    assert smart(offset=60)["results"] == []                           # past its end: nothing, not the matches by words


# ---------------------------------------------------------------- a sender or tag with a comma in its name
def test_a_sender_or_tag_with_a_comma_can_be_a_filter(cl):
    _file("S3a/C/c1.pdf", correspondent="Acme, Inc.", tags=["smith, john", "2026"])
    _file("S3a/C/c2.pdf", correspondent="Duke Energy", tags=["2026"])
    _file("S3a/C/c3.jpg")
    found = lambda **p: sorted(r["name"] for r in cl.get("/api/search", params={"folder": "S3a/C", **p}).json()["results"])
    assert found(correspondent="Acme, Inc.") == ["c1.pdf"]             # it was looked up as "Acme" and " Inc.", and found nothing
    assert found(correspondent="Acme, Inc.,Duke Energy") == ["c1.pdf", "c2.pdf"]      # a bare comma still parts two
    assert found(correspondent="Duke Energy,Acme, Inc.") == ["c1.pdf", "c2.pdf"]
    assert found(tag="smith, john") == ["c1.pdf"]
    assert found(tag="2026,smith, john") == ["c1.pdf"] and found(tag="2026") == ["c1.pdf", "c2.pdf"]   # a file has to carry every tag
    assert found(kind="pdf, image") == ["c1.pdf", "c2.pdf", "c3.jpg"]                  # and a space after a comma is no part of a kind
    # every value the filters offer finds as many files as its number says
    lists = cl.get("/api/facets", params={"folder": "S3a/C"}).json()
    assert {"Acme, Inc.", "Duke Energy"} == {r["v"] for r in lists["correspondent"]} and "smith, john" in {r["v"] for r in lists["tag"]}
    for key in ("correspondent", "tag"):
        for row in lists[key]:
            assert len(found(**{key: row["v"]})) == row["n"], row
    assert cl.get("/api/facets", params={"folder": "S3a/C", "correspondent": "Acme, Inc."}).json()["kind"] == [{"v": "pdf", "n": 1}]


def test_a_long_sender_or_tag_that_was_cut_can_be_a_filter(cl):
    """A long sender is kept up to its 160th letter and a tag up to its 40th, so what's kept can end in a space or a comma."""
    irs, law = "internal revenue service, department of the treasury", "the law offices of smith, jones & brown, llp"
    sender = "Trustees of the " + "Very " * 28 + "Old Fund of Ohio"
    one, two = _file("S3a/C/c1.pdf"), _file("S3a/C/c2.pdf", tags=["2026"])
    got = cl.patch(f"/api/items/{one}", json={"tags": [irs, law, "2026"], "correspondent": sender}).json()
    irs, law, who = irs[:40], law[:40], got["correspondent"]
    assert irs.endswith("of ") and law.endswith("brown,") and who.endswith("Old ") and {irs, law, "2026"} == set(got["tags"])
    ids = lambda **p: sorted(r["id"] for r in cl.get("/api/search", params={"folder": "S3a/C", **p}).json()["results"])
    lists = cl.get("/api/facets", params={"folder": "S3a/C"}).json()
    assert {irs: 1, law: 1, "2026": 2} == {r["v"]: r["n"] for r in lists["tag"]} and lists["correspondent"] == [{"v": who, "n": 1}]    # what's offered
    assert ids(tag=irs) == [one] and ids(tag=law) == [one] and ids(correspondent=who) == [one]
    for tags in ((irs, law), (law, irs), ("2026", irs, law), (law, "2026"), (irs, "2026")):          # and beside others, in any order
        assert ids(tag=",".join(tags)) == [one], tags
    assert ids(tag="2026") == [one, two] and ids(correspondent=f"{who},Duke Energy") == [one] == ids(correspondent=f"Duke Energy,{who}")
    for nothing in (",", ",,", " , ", ", ,"):          # a list with no name in it asks for nothing, as it always did
        assert ids(tag=nothing) == [one, two] and ids(tag=nothing + ",2026") == [one, two], repr(nothing)


# ---------------------------------------------------------------- a size or a date in a search that can't be read
def test_a_size_or_date_that_cant_be_read_is_named(cl):
    """Each of these was "Internal Server Error", with nothing to say which value was wrong."""
    _file("S3a/D/small.txt", b"x" * 10, mtime="2026-03-10T12:00:00+00:00")
    _file("S3a/D/large.bin", b"x" * (2 * 1024 * 1024), mtime="2026-08-20T12:00:00+00:00")
    for sent, name in (("size_min=abc", "size_min"), ("size_max=nan", "size_max"), ("size_min=inf", "size_min"),
                       ("size_max=1e308", "size_max"), ("size_min=0,5", "size_min"),
                       ("date_to=2026-13-40", "date_to"), ("date_to=soon", "date_to"),
                       ("date_from=2026-02-30", "date_from"), ("date_from=last+week", "date_from")):
        for route in ("search", "facets"):
            r = cl.get(f"/api/{route}?folder=S3a/D&{sent}")
            assert r.status_code == 400 and r.json()["detail"].startswith(name + " isn't a "), (route, sent, r.text)
    # a smart album that was saved with such a date, when it's opened. None is saved like that any more
    # (test_fixes_x5.py), so this one is as an older version left it
    from onenas import db
    with db.connect() as c:
        aid = c.execute("""INSERT INTO albums (name, owner, smart) VALUES ('S3a dates', 'owner', '{"folder": "S3a/D", "date_to": "2026-13-40"}')
                           RETURNING id""").fetchone()["id"]
    r = cl.get(f"/api/albums/{aid}")
    assert r.status_code == 400 and r.json()["detail"].startswith("date_to isn't a date")

    # what can be read finds what it found
    found = lambda q: sorted(x["name"] for x in cl.get(f"/api/search?folder=S3a/D&{q}").json()["results"])
    assert found("date_from=2026-01-01&date_to=2026-12-31&size_min=0.5&size_max=10") == ["large.bin"]
    assert found("date_from=2026-03-10&date_to=2026-03-10") == ["small.txt"]        # both days are counted in
    assert found("date_from=2026-03-11") == ["large.bin"] and found("date_to=2026-03-09") == []
    assert found("size_max=1") == ["small.txt"] and found("size_min=1e3") == [] and found("size_min=-1") == ["large.bin", "small.txt"]
    assert found("date_to=9999-12-31") == ["large.bin", "small.txt"]               # the last day there is: nothing is after it
    years = cl.get("/api/facets?folder=S3a/D&date_from=2026-01-01&date_to=2026-12-31&size_min=0.5").json()["year"]
    assert years == [{"v": 2026, "n": 1}]


# ---------------------------------------------------------------- a folder that isn't a place on the NAS
def test_a_folder_that_isnt_on_the_nas_finds_nothing(cl):
    """Such a folder was quietly left out of the search, which then found every file there is."""
    from onenas import db, notify
    _file("S3a/P/a.txt", category="Work", tags=["one"], mtime="2026-03-10T12:00:00+00:00")
    _file("S3a/Q/b.txt")
    ask = lambda route, **p: cl.get(f"/api/{route}", params=p).json()
    for nowhere in ("..", "../etc", "/../etc", "a/../../b", "..\\etc", " .. ", "..hidden", "..."):
        r = ask("search", folder=nowhere)
        assert r["total"] == 0 and r["results"] == [], (nowhere, r["total"])
        assert ask("search", folder=nowhere, q="a.txt", mode="keyword", exact="1")["total"] == 0, nowhere
        assert not any(ask("facets", folder=nowhere).values()), nowhere
        assert not any(ask("facets", folder=nowhere, q="a.txt", exact="1").values()), nowhere
    # the top of the NAS still means all of it, however it's written, and a real folder is what it was
    for top in ("/", ".", "./", "S3a/.."):
        assert ask("search", folder=top)["total"] == 2, top
        assert ask("facets", folder=top)["kind"] == ask("facets")["kind"] != [], top
    for p in ("S3a/P", "/S3a/P/", "S3a/Q/../P"):
        assert [x["name"] for x in ask("search", folder=p)["results"]] == ["a.txt"], p
    assert ask("search", folder="S3a/Nope")["total"] == 0

    # the same for what was saved with one: a smart album, and a saved search with the bell on, which told of every new file
    # (one that was saved before: an album with nothing else to look for may be refused when it's made)
    aid = cl.post("/api/albums", json={"name": "S3a nowhere", "smart": {"folder": "S3a/P"}}).json()["id"]
    assert cl.get(f"/api/albums/{aid}").json()["total"] == 1
    with db.connect() as c:
        c.execute("UPDATE albums SET smart = %s WHERE id = %s", (json.dumps({"folder": "../Photos"}), aid))
    assert cl.get(f"/api/albums/{aid}").json()["total"] == 0
    for name, folder in (("nowhere", "../Photos"), ("there", "S3a/P")):
        sid = cl.post("/api/saved", json={"name": name, "params": {"folder": folder}}).json()["id"]
        assert cl.put(f"/api/saved/{sid}/watch", json={"on": True}).status_code == 200
    _file("S3a/P/c.txt")
    with db.connect() as c:
        assert [title for title, *_ in notify.watch_alerts(c)] == ["1 new in “there”"]


# ---------------------------------------------------------------- Live Photos kept on the NAS
COPIED = "2026-12-01T09:00:00+00:00"         # the date of every file here: the day it was copied to the NAS


def _shot(rel, taken=None, length=None, **cols):
    """A photo or a video as OneNAS knows it once it has read it: when it was taken, and how long a video runs."""
    meta = {k: v for k, v in (("DateTimeOriginal", taken), ("Length", length)) if v}
    return _file(f"S3a/Live/{rel}", mtime=COPIED, meta=json.dumps(meta), **cols)


def _timeline(cl, **p):
    """The NAS's own Photos read to its end the way both apps do, by following `next`: the pages."""
    pages, page = [], 1
    while page:
        r = cl.get("/api/photos/nas", params={**p, "page": page}).json()
        assert r["next"] is None or r["next"] > page, (page, r["next"])          # the iPhone app takes anything else for the end
        pages.append(r["items"])
        page = r["next"]
    return pages


def test_live_photos_are_marked_in_browse_and_in_the_nas_timeline(cl):
    """IMG_0068.HEIC with IMG_0068.MOV beside it, as an iPhone exports a Live Photo. Search said so; Browse and Photos
    didn't, and Photos showed the short video as a tile of its own."""
    still = _shot("IMG_0068.HEIC", "2025-06-01T10:00:00")
    half = _shot("IMG_0068.MOV", length="0:03")                       # not dated by the camera: a long way from its photo
    plain = _shot("IMG_0070.JPG", "2025-06-02T10:00:00")
    alone = _shot("clip.MOV", "2025-06-03T10:00:00", "0:04")
    rows = {r["name"]: r for r in cl.get("/api/browse?path=S3a/Live").json()["files"]}
    assert set(rows) == {"IMG_0068.HEIC", "IMG_0068.MOV", "IMG_0070.JPG", "clip.MOV"}          # it's what's in the folder: all of it
    assert {n: r["live_id"] for n, r in rows.items() if "live_id" in r} == {"IMG_0068.HEIC": half}

    r = cl.get("/api/photos/nas").json()
    assert [p["id"] for p in r["items"]] == [alone, plain, still] and r["next"] is None
    keys = {"id", "name", "kind", "path", "size", "sensitive", "taken"}
    assert [set(p) - keys for p in r["items"]] == [set(), set(), {"live_id"}] and r["items"][2]["live_id"] == half
    assert [p["id"] for p in cl.get("/api/photos/nas?kind=videos").json()["items"]] == [alone]
    assert [p.get("live_id") for p in cl.get("/api/photos/nas?kind=photos").json()["items"]] == [None, half]
    # without its photo it's a video like any other, and is shown again
    from onenas import db
    with db.connect() as c:
        c.execute("UPDATE items SET path = '_to_delete/' || path WHERE id = %s", (still,))
    assert [p["id"] for p in cl.get("/api/photos/nas").json()["items"]] == [half, alone, plain]


def test_a_video_is_left_out_of_photos_only_when_a_photo_plays_it(cl):
    """A film beside its poster has the poster's name too: it isn't a photo's three seconds, and must not vanish from Photos."""
    from onenas import db
    names = lambda **p: {r["name"]: r.get("live_id") for r in cl.get("/api/photos/nas", params=p).json()["items"]}
    poster = _shot("party.jpg", "2025-06-01T10:00:00")
    _shot("party.mp4", "2025-06-01T10:00:00", "2:05")
    _shot("film.jpg", "2025-05-01T10:00:00")
    film = _shot("film.mp4", "2025-05-01T10:00:00")                   # not read yet, but too big to be one
    with db.connect() as c:
        c.execute("UPDATE items SET size = 60000000 WHERE id = %s", (film,))
    assert names() == {"party.jpg": None, "party.mp4": None, "film.jpg": None, "film.mp4": None}
    assert not [r for r in cl.get("/api/browse?path=S3a/Live").json()["files"] if "live_id" in r]
    assert "live_id" not in cl.get(f"/api/items/{poster}").json()     # opened, the poster said it was a Live Photo

    # the photo kept twice, in two formats: each one plays the video
    a, b = _shot("IMG_1.HEIC", "2025-04-01T10:00:00"), _shot("IMG_1.jpg", "2025-04-01T10:00:00")
    half = _shot("IMG_1.MOV", "2025-04-01T10:00:00", "0:02")
    got = names()
    assert got["IMG_1.HEIC"] == got["IMG_1.jpg"] == half and "IMG_1.MOV" not in got and a != b
    # the video kept twice: the photo plays the phone's own, and the copy, which nothing plays, keeps its tile
    _shot("IMG_1.mp4", "2025-04-01T10:00:00", "0:02")
    got = names()
    assert got["IMG_1.HEIC"] == half and "IMG_1.mp4" in got and "IMG_1.MOV" not in got
    assert set(names(kind="videos")) == {"party.mp4", "film.mp4", "IMG_1.mp4"}


@pytest.mark.parametrize("n", [300, 2600])
def test_the_nas_timeline_reads_on_past_the_videos_of_live_photos(cl, n):
    """A phone's photos just copied: they're dated by the camera, and their videos, not read yet, by the copying. The
    newest pages are then nothing but those videos, and what comes after them has to be reached."""
    from onenas import db
    with db.connect() as c:
        c.execute("""INSERT INTO items (path, name, ext, status, size, mtime, meta)
                     SELECT 'S3a/Live/IMG_' || g || e.up, 'IMG_' || g || e.up, lower(e.up), 'done', 3000000, %s,
                            CASE WHEN e.up = '.HEIC' THEN jsonb_build_object('DateTimeOriginal', to_char(timestamp '2024-01-01' + g * interval '1 minute', 'YYYY-MM-DD"T"HH24:MI:SS')) END
                     FROM generate_series(1, %s) g, (VALUES ('.HEIC'), ('.MOV')) e(up)""", (COPIED, n))
    films = [_shot(f"film{i}.mp4", f"2023-0{i}-01T10:00:00", "1:30") for i in (3, 2, 1)]
    pages = _timeline(cl)
    seen = [p for page in pages for p in page]
    assert [p["name"] for p in seen] == [f"IMG_{g}.HEIC" for g in range(n, 0, -1)] + ["film3.mp4", "film2.mp4", "film1.mp4"]     # each once, newest first
    assert all(p.get("live_id") for p in seen[:-3])
    if n == 300:                        # the first page is what the iPhone app's Home shows: photos, when there are any near
        assert len(pages[0]) >= 120
    videos = _timeline(cl, kind="videos")
    assert [p["id"] for page in videos for p in page] == films
    assert len(videos) <= 1 + n // 1000                               # not a request for every 120 of them


def test_a_sensitive_live_photo_is_hidden_with_its_video(cl):
    """For an account that hides sensitive pictures the photo is gone. Its video, which nobody marked, showed the same
    picture on a tile of its own. And where only the video is marked, the photo doesn't play it: it would show, sharp,
    what's blurred or hidden everywhere else."""
    marked = _shot("IMG_5.HEIC", "2025-06-01T10:00:00", sensitive=True)
    half = _shot("IMG_5.MOV", "2025-06-01T10:00:00", "0:03")
    still = _shot("IMG_6.HEIC", "2025-05-01T10:00:00")
    other = _shot("IMG_6.MOV", "2025-05-01T10:00:00", "0:03", sensitive=True)
    got = lambda who: [(p["id"], p.get("live_id")) for p in who.get("/api/photos/nas").json()["items"]]
    assert got(cl) == [(marked, half), (other, None), (still, None)]
    assert "live_id" not in cl.get(f"/api/items/{still}").json()
    assert cl.post("/api/accounts", json={"name": "Kid", "password": OTHER, "role": "viewer"}).status_code == 200
    kid = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Kid")
    assert cl.put(f"/api/accounts/{kid}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    assert got(_signin("Kid")) == [(still, None)]
    assert [(r["id"], r.get("live_id")) for r in _signin("Kid").get("/api/browse?path=S3a/Live").json()["files"]] == [(half, None), (still, None)]


def test_photo_search_by_whats_in_them_shows_a_live_photo_once(cl, monkeypatch):
    """The Photos page's search finds a Live Photo twice, since its video looks the same: one tile there too, marked."""
    from onenas import config, db, pictures
    vec = lambda dog, rest: str([dog, rest] + [0.0] * 510)
    monkeypatch.setattr(config, "PICTURE_SEARCH", True)
    monkeypatch.setattr(pictures, "ready", lambda: True)
    monkeypatch.setattr(pictures, "text_vector", lambda q: [1.0] + [0.0] * 511)
    still, half = _shot("IMG_7.HEIC"), _shot("IMG_7.MOV", length="0:03")
    alone = _shot("clip.MOV", length="0:04")
    lost, only = _shot("IMG_8.HEIC"), _shot("IMG_8.MOV", length="0:03")          # this photo isn't one of those found
    with db.connect() as c:
        for i, v in ((still, vec(1, 0)), (half, vec(1, 0.01)), (alone, vec(1, 0.02)), (lost, vec(0, 1)), (only, vec(1, 0.03))):
            c.execute("INSERT INTO image_vectors (item_id, embedding) VALUES (%s, %s::vector)", (i, v))
    got = lambda **p: [(r["id"], r.get("live_id")) for r in cl.get("/api/pictures/search", params={"q": "dog", **p}).json()["items"]]
    assert got() == [(still, half), (alone, None), (only, None)]
    assert got(kind="photos") == [(still, half)]
    assert got(kind="videos") == [(half, None), (alone, None), (only, None)]     # asked for videos, it's the match
