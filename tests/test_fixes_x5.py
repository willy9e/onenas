"""Fixes to search, albums, copies and people: what is counted and what is found. Each test here failed before its fix."""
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
        if n.startswith(("X5", "Users", "_to_delete")):
            shutil.rmtree(os.path.join(config.DATA_ROOT, n), ignore_errors=True)


@pytest.fixture()
def cl():
    reset_db()
    _sweep()
    yield client(addons=())
    _sweep()


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _file(rel, body=b"x", **cols):
    from onenas import db
    os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
    open(_full(rel), "wb").write(body)
    keys = ["path", "name", "ext", "status", "size", *cols]
    vals = [rel, os.path.basename(rel), os.path.splitext(rel)[1].lower(), "done", len(body), *cols.values()]
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(keys)}) VALUES ({', '.join(['%s'] * len(keys))}) "
                         "ON CONFLICT (path) DO UPDATE SET status='done' RETURNING id", vals).fetchone()["id"]


def _folder(rel):
    os.makedirs(_full(rel), exist_ok=True)


def _signin(name):
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


# ---------------------------------------------------------------- Browse: what's inside a locked folder
def test_browse_names_nothing_inside_a_locked_folder_until_its_opened(cl):
    """The owner's browser was told the folders inside a locked folder by an address typed by hand, without
    the password that opening it takes."""
    _folder("X5/Vault/Taxes 2025/Receipts")
    _folder("X5/Vault/Medical")
    _file("X5/Open/a.txt")
    os.symlink(_full("X5/Vault"), _full("X5/Open/way in"))               # a link on the NAS that leads into it
    assert cl.post("/api/locked", json={"path": "X5/Vault"}).status_code == 200
    shut = lambda p: cl.get("/api/browse", params={"path": p}).json()
    for inside in ("X5/Vault", "X5/Vault/Taxes 2025", "X5/Open/way in", "X5/Open/way in/Taxes 2025"):
        assert shut(inside) == {"path": inside, "folders": [], "files": [], "locked": True}, inside          # empty, not gone: the iPhone app then looks whether it's locked
    assert [(f["name"], f["locked"]) for f in shut("X5")["folders"]] == [("Open", False), ("Vault", True)]      # from above it's there, with its lock
    assert [f["name"] for f in shut("X5/Open")["files"]] == ["a.txt"]

    # with the password it's open in this browser for ten minutes, and the names are there as they were
    assert cl.post("/api/locked/open", json={"password": TEST_PASSWORD}).status_code == 200
    assert [(f["name"], f["locked"]) for f in shut("X5/Vault")["folders"]] == [("Medical", True), ("Taxes 2025", True)]
    assert [f["name"] for f in shut("X5/Vault/Taxes 2025")["folders"]] == ["Receipts"]
    # in another browser of the owner's it's still shut, and here again once it's closed
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    other = TestClient(api.app)
    assert other.post("/api/login", json={"password": TEST_PASSWORD}).status_code == 200
    assert other.get("/api/browse", params={"path": "X5/Vault"}).json() == {"path": "X5/Vault", "folders": [], "files": [], "locked": True}
    assert cl.post("/api/locked/close").status_code == 200
    assert shut("X5/Vault") == {"path": "X5/Vault", "folders": [], "files": [], "locked": True}


# ---------------------------------------------------------------- "Smart only": how many it says, and how far it looks
def _meant(monkeypatch):
    """Search by meaning is on, and whatever is asked means the same: the first of the numbers a file is known by."""
    from onenas import config, reading
    monkeypatch.setattr(reading, "embed", lambda text, kind="document": [1.0] + [0.0] * (config.EMBED_DIM - 1))
    monkeypatch.setattr(reading, "can_embed", lambda: True)


def _read_files(folder, n, word=""):
    """n files in a folder that were read for their meaning: f1 is the nearest to what _meant asks for, each next one
    a little further. With a word, it's in their names too."""
    from onenas import config, db
    with db.connect() as c:
        c.execute("""INSERT INTO items (path, name, ext, status, size, embedding)
                     SELECT %s || '/' || %s || 'f' || g || '.txt', %s || 'f' || g || '.txt', '.txt', 'done', 1,
                            ('[1,' || (g * 0.01)::text || repeat(',0', %s) || ']')::vector
                     FROM generate_series(1, %s) g""", (folder, word, word, config.EMBED_DIM - 2, n))


def test_smart_only_says_how_many_it_lists(cl, monkeypatch):
    """The number over a "Smart only" search was the number of files with the words in them, or of those loaded so far,
    whichever was more: "90 files" over a list that ended at 70, or "30 files" and no Load more with 40 still to come."""
    from onenas import db
    from onenas.routes import search
    _meant(monkeypatch)
    _read_files("X5/Read", 70)
    with db.connect() as c:             # and 90 that only have the word, which nothing was read of
        c.execute("INSERT INTO items (path, name, ext, status, size) "
                  "SELECT 'X5/Words/power ' || g || '.txt', 'power ' || g || '.txt', '.txt', 'done', 1 FROM generate_series(1, 90) g")
    smart = lambda **more: cl.get("/api/search", params={"q": "power", "mode": "semantic", "exact": "1", "limit": 30, **more}).json()
    pages = [smart(offset=o) for o in (0, 30, 60)]
    assert [p["total"] for p in pages] == [70, 70, 70]                  # it was 90 each time
    names = [r["name"] for p in pages for r in p["results"]]
    assert names == [f"f{g}.txt" for g in range(1, 71)]                 # each once, the nearest first, and that's the end
    assert smart(offset=70) == {"results": [], "total": 70, "note": None}
    few = cl.get("/api/search", params={"q": "f7.txt", "mode": "semantic", "exact": "1", "limit": 30}).json()
    assert few["total"] == 70 and len(few["results"]) == 30             # one file has those words: it said "30 files", and Load more never came
    # the list has an end where nearness has none: the closest so many
    monkeypatch.setattr(search, "CLOSEST", 50)
    pages = [smart(offset=o) for o in (0, 30, 60)]
    assert [(p["total"], len(p["results"])) for p in pages] == [(50, 30), (50, 20), (50, 0)]
    # by words, and by both, the count is what it was
    assert smart(mode="keyword")["total"] == 90
    both = smart(mode="hybrid")
    assert both["total"] == 90 and len(both["results"]) == 30


def test_search_by_meaning_looks_past_the_forty_nearest(cl, monkeypatch):
    """On a big library Postgres finds the nearest files with its index, and that hands over 40 and stops (pgvector's
    way before its version 1.0). So "Smart only" ended at 40 files however many were asked for, and a filter was laid
    over those 40 alone. Here the database is told to go by the index, as it does by itself with many files."""
    from contextlib import contextmanager
    import psycopg
    from onenas import db
    from onenas.routes import search
    _meant(monkeypatch)
    _read_files("X5/Many", 300)

    @contextmanager
    def by_index():
        c = db._open()
        try:
            c.execute("SET enable_seqscan = off")
            c.execute("SET enable_sort = off")
            try:
                c.execute("SET hnsw.iterative_scan = off")              # where there is such a thing, it's what an older one does
            except psycopg.Error:
                pass
            yield c
        finally:
            c.close()
    monkeypatch.setattr(search, "conn", by_index)
    monkeypatch.setattr(search, "_reads_on", lambda c: None)           # and a pgvector that can't be told to read on (before 0.8)
    smart = lambda **more: cl.get("/api/search", params={"q": "power", "mode": "semantic", "exact": "1", "limit": 100, **more}).json()
    r = smart()
    assert [x["name"] for x in r["results"]] == [f"f{g}.txt" for g in range(1, 101)]          # it was f1 to f40
    assert r["total"] == 200
    assert [x["name"] for x in smart(offset=100)["results"]] == [f"f{g}.txt" for g in range(101, 201)]
    # with a filter that leaves out the nearest ones: what's left is found too
    late = smart(date_from="2026-06-01")
    assert late["results"] == [] and late["total"] == 0
    with db.connect() as c:
        c.execute("UPDATE items SET mtime = '2026-07-01T12:00:00+00:00' WHERE path LIKE 'X5/Many/%%' AND name = ANY(%s)",
                  ([f"f{g}.txt" for g in range(150, 300, 10)],))
    late = smart(date_from="2026-06-01")
    assert [x["name"] for x in late["results"]] == [f"f{g}.txt" for g in range(150, 300, 10)] and late["total"] == 15
    both = smart(mode="hybrid", limit=60)                               # "Smart + keyword": nothing has the word, so these are by meaning
    assert [x["name"] for x in both["results"]] == [f"f{g}.txt" for g in range(1, 61)]


def test_search_by_meaning_reads_on_past_what_is_nearer_elsewhere(cl, monkeypatch):
    """Told to look through 400 files, the index still handed over the 400 nearest and stopped, and the filters were
    laid over those: a search by meaning inside one folder found nothing of it when 400 files elsewhere were nearer,
    and said nothing there had been read. So did the search of an account whose own files lay behind 400 of somebody
    else's. Where pgvector can read on (from its version 0.8) it's told to."""
    from contextlib import contextmanager
    import psycopg
    from onenas import config, db
    from onenas.routes import search
    homes = config.HOMES_FOLDER
    _meant(monkeypatch)
    _accounts(cl, "Mom", "Dad")
    _read_files(f"{homes}/Dad/Read", 600)
    with db.connect() as c:             # 15 in a folder of their own, each of them further from what's asked than all of Dad's
        c.execute("""INSERT INTO items (path, name, ext, status, size, embedding)
                     SELECT 'X5/Far/g' || g || '.txt', 'g' || g || '.txt', '.txt', 'done', 1,
                            ('[1,' || (10 + g * 0.01)::text || repeat(',0', %s) || ']')::vector
                     FROM generate_series(1, 15) g""", (config.EMBED_DIM - 2,))

    @contextmanager
    def by_index():
        c = db._open()
        try:
            for way in ("seqscan", "sort", "bitmapscan"):
                c.execute(f"SET enable_{way} = off")
            try:
                c.execute("SET hnsw.iterative_scan = off")              # as pgvector is by itself before its version 1.0
            except psycopg.Error:
                pytest.skip("this pgvector can't read on")
            yield c
        finally:
            c.close()
    monkeypatch.setattr(search, "conn", by_index)
    far = [f"g{g}.txt" for g in range(1, 16)]
    look = lambda who, **how: who.get("/api/search", params={"q": "power", "exact": "1", "limit": 100, **how}).json()
    for mode in ("semantic", "hybrid"):
        got = look(cl, mode=mode, folder="X5/Far")
        # it was nothing, under "Nothing here has been read for its meaning yet, so these are matches by words."
        assert ([r["name"] for r in got["results"]], got["total"], got["note"]) == (far, 15, None), mode
    got = look(_signin("Mom"), mode="semantic")                         # all she may see, and none of it was found
    assert ([r["name"] for r in got["results"]], got["total"], got["note"]) == (far, 15, None)
    assert look(cl, mode="semantic")["total"] == 200                    # the owner's list is the closest 200, as it was


def test_smart_only_in_another_order_says_these_are_matches_by_words(cl, monkeypatch):
    """By meaning there is one order, the closest first. "Smart only" in any other (an account's usual order is sent
    with every search) listed the files with the words in them, and didn't say so."""
    from onenas import reading
    _meant(monkeypatch)
    _read_files("X5/Read", 5)
    _file("X5/Words/power bill.txt", mtime="2026-03-10T12:00:00+00:00")
    _file("X5/Words/power cut.txt", mtime="2026-04-10T12:00:00+00:00")
    look = lambda **how: cl.get("/api/search", params={"q": "power", "exact": "1", **how}).json()
    by_words = "Search by meaning can only show the best match first, so in this order these are matches by words."
    for order in ("newest", "oldest", "added", "largest", "smallest", "name"):
        got = look(mode="semantic", sort=order)
        assert got["total"] == 2 and sorted(r["name"] for r in got["results"]) == ["power bill.txt", "power cut.txt"], order
        assert got["note"] == by_words, order                           # it was None
    assert [r["name"] for r in look(mode="semantic", sort="newest")["results"]] == ["power cut.txt", "power bill.txt"]
    # Best match is by meaning, with nothing to say
    for best in ({}, {"sort": "relevance"}, {"sort": ""}):
        got = look(mode="semantic", **best)
        assert (got["total"], got["note"]) == (5, None), best
    # where nobody asked for meaning alone there's nothing to say either
    assert look(mode="keyword", sort="newest")["note"] is None and look(mode="hybrid", sort="newest")["note"] is None and look(sort="name")["note"] is None
    # switched off, that is the reason, in any order
    monkeypatch.setattr(reading, "can_embed", lambda: False)
    monkeypatch.setattr(reading, "embed", lambda text, kind="document": (_ for _ in ()).throw(reading.AIDown("off")))
    off = "Search by meaning isn't turned on, so these are matches by words."
    assert look(mode="semantic", sort="newest")["note"] == off and look(mode="semantic")["note"] == off


# ---------------------------------------------------------------- Similar photos and Duplicates, for an account that isn't the owner
def _photo(rel, look, sharp=10.0, size=1000, **cols):
    """A photo as the index has it once its fingerprint was taken. `look` is what it looks like: photos with the same
    number are alike, and each look was taken on a day of its own, so no two looks are a burst."""
    from onenas import db
    cols = {"path": rel, "name": os.path.basename(rel), "ext": ".jpg", "status": "done", "size": size, "phash": look,
            "sharp": sharp, "px": 12_000_000, "hash": "h-" + rel, "mtime": f"2026-05-{look % 28 + 1:02d}T10:00:00+00:00", **cols}
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id", list(cols.values())).fetchone()["id"]


def _accounts(cl, *names):
    for n in names:
        assert cl.post("/api/accounts", json={"name": n, "password": OTHER, "role": "editor"}).status_code == 200


def test_similar_photos_are_another_accounts_own_groups(cl):
    """The list was cut to its length over everybody's photos before another account's were picked out of it: with
    enough big bursts in somebody's private folder it came out empty, under "5 groups". And a group whose best photo
    is in a private folder was gone altogether, though the rest of it was this account's to see."""
    from onenas import config
    homes = config.HOMES_FOLDER
    _accounts(cl, "Mom", "Dad")
    for g in range(1, 4):               # Dad's own: three bursts of big photos, which come first in the list
        for n in "ab":
            _photo(f"{homes}/Dad/Trip/burst{g}{n}.jpg", look=10 + g, size=9_000_000)
    hers = [_photo(f"X5/Pics/garden {n}.jpg", look=7, sharp=s, size=2000) for n, s in (("one", 5.0), ("two", 9.0))]
    # the same shot three times: twice where everybody sees it, and the sharpest of them in Dad's folder
    shared = [_photo(f"X5/Pics/cake {n}.jpg", look=8, sharp=s, size=3000) for n, s in (("one", 20.0), ("two", 4.0))]
    his = _photo(f"{homes}/Dad/cake best.jpg", look=8, sharp=99.0, size=5000)

    everything = cl.get("/api/similar?limit=3").json()
    assert everything["total"] == 5 and len(everything["groups"]) == 3                       # the owner: as it was
    assert {p["id"] for g in cl.get("/api/similar").json()["groups"] for p in g["photos"]} >= {his, *hers, *shared}
    mom = _signin("Mom")
    for limit in (3, 60):
        got = mom.get(f"/api/similar?limit={limit}").json()
        assert got["total"] == 2, got["total"]                                                # it said 5
        groups = {g["best"]: g for g in got["groups"]}
        assert set(groups) == {hers[1], shared[0]}, (limit, got["groups"])                    # with limit=3 there was none
        assert [p["id"] for p in groups[shared[0]]["photos"]] == shared and groups[shared[0]]["bytes_saved"] == 3000
        assert [p["id"] for p in groups[hers[1]]["photos"]] == hers[::-1] and groups[hers[1]]["bytes_saved"] == 2000
    one = mom.get("/api/similar?limit=1").json()
    assert one["total"] == 2 and [g["best"] for g in one["groups"]] == [shared[0]]          # the one that frees most, of hers
    dad = _signin("Dad").get("/api/similar").json()
    assert dad["total"] == 5 and {his} < {p["id"] for g in dad["groups"] for p in g["photos"]}


def _copy(rel, same, size=1000, **cols):
    """A file as the index has it: every file with the same `same` holds the same, to the last byte."""
    from onenas import db
    cols = {"path": rel, "name": os.path.basename(rel), "ext": os.path.splitext(rel)[1].lower(), "status": "done", "size": size, "hash": same,
            "mtime": "2026-05-01T10:00:00+00:00", **cols}
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id", list(cols.values())).fetchone()["id"]


def test_duplicates_are_another_accounts_own_sets(cl):
    """The page was cut out of everybody's sets, and the copies in other people's private folders taken out after: an
    account's own sets came after pages with nothing on them, under a number of sets and of bytes that were everybody's."""
    from onenas import config, db
    homes = config.HOMES_FOLDER
    _accounts(cl, "Mom", "Dad")
    for g in range(1, 4):               # Dad's own, and big: they come first
        for n in "ab":
            _copy(f"{homes}/Dad/Films/film{g}{n}.mkv", f"film{g}", size=9_000_000)
    hers = [_copy(f"X5/Docs/{n}.pdf", "lease", size=5000) for n in ("lease", "lease (1)", "lease copy")]
    _copy("X5/Docs/tax.pdf", "tax", size=7000)
    _copy(f"{homes}/Dad/tax.pdf", "tax", size=7000)                    # the only other copy is where she can't see it: no set of hers
    notes = [_copy(f"X5/Docs/notes{n}.txt", "notes", size=10) for n in "12"]

    everything = cl.get("/api/duplicates?limit=2").json()
    assert everything["total_groups"] == 6 and everything["total_wasted"] == 3 * 9_000_000 + 7000 + 2 * 5000 + 10      # the owner: as it was
    assert [g["hash"] for g in everything["groups"]] == ["film1", "film2"]
    mom = _signin("Mom")
    got = mom.get("/api/duplicates?limit=2").json()
    assert [g["hash"] for g in got["groups"]] == ["lease", "notes"], got["groups"]           # it was an empty page
    assert (got["total_groups"], got["total_wasted"]) == (2, 2 * 5000 + 10)                  # not 6 sets and 27 MB
    assert [(g["copies"], g["wasted"], sorted(f["id"] for f in g["files"])) for g in got["groups"]] == [(3, 10000, hers), (2, 10, notes)]
    # page by page, as the iPhone app reads it: every set once, and the end where the number says
    pages = [mom.get(f"/api/duplicates?limit=1&offset={o}").json() for o in range(3)]
    assert [[g["hash"] for g in p["groups"]] for p in pages] == [["lease"], ["notes"], []]
    assert {p["total_groups"] for p in pages} == {2}
    dad = _signin("Dad").get("/api/duplicates").json()
    assert dad["total_groups"] == 6 and len(dad["groups"]) == 6

    # the same for whoever isn't shown a file for another reason: the bit-rot check found it damaged
    with db.connect() as c:
        c.execute("INSERT INTO integrity_issues (item_id, path, expected, found) VALUES (%s, 'X5/Docs/notes1.txt', 'a', 'b')", (notes[0],))
    for who in (cl, mom):
        got = who.get("/api/duplicates?limit=500").json()
        assert "notes" not in [g["hash"] for g in got["groups"]]
        assert got["total_groups"] == len(got["groups"]) and got["total_wasted"] == sum(g["wasted"] for g in got["groups"]), who is cl


# ---------------------------------------------------------------- Search: a % or a _ in what's typed
def test_a_percent_sign_typed_into_search_is_looked_for_as_it_stands(cl):
    """A % or a _ in the words to look for stood for "anything" where the files' names are looked through: a search
    for % found every file there is, and so did a smart album made of it."""
    names = ["100% done.txt", "100 things.txt", "plain.txt", "a_b.txt", "axb.txt", "notes\\old.txt"]
    for n in names:
        _file("X5/P/" + n)

    def found(q, **more):
        got = cl.get("/api/search", params={"q": q, **more}).json()
        assert got["total"] == len(got["results"]), (q, got["total"])
        return sorted(r["name"] for r in got["results"])
    for how in ({}, {"mode": "keyword"}, {"mode": "keyword", "exact": "1"}, {"sort": "name"}):
        assert found("%", **how) == ["100% done.txt"], how              # it was all six
        assert found("_", **how) == ["a_b.txt"], how
        assert found("a_b", **how) == ["a_b.txt"], how                  # and axb.txt
        assert found("\\", **how) == ["notes\\old.txt"], how            # nothing: it made the sign after it one to take as it stands
        assert found("%%", **how) == [] and found("x_", **how) == [], how
    assert found("100%") == ["100 things.txt", "100% done.txt"]         # the number is a word of its own, and both have it
    assert found("PLAIN") == ["plain.txt"]                              # capitals still don't matter

    # the filters beside the results count the same files
    assert cl.get("/api/facets", params={"q": "%"}).json()["kind"] == [{"v": "document", "n": 1}]
    assert cl.get("/api/facets", params={"q": "_"}).json()["kind"] == [{"v": "document", "n": 1}]
    # and a smart album is the files with the sign in their name
    aid = cl.post("/api/albums", json={"name": "Percent", "smart": {"q": "%"}}).json()["id"]
    got = cl.get(f"/api/albums/{aid}").json()
    assert ([i["name"] for i in got["items"]], got["total"]) == (["100% done.txt"], 1)

    # what the search box offers while typing: it left the % out and looked for a space where a _ was typed
    from onenas import db
    with db.connect() as c:
        c.execute("INSERT INTO people (name) VALUES ('Ann'), ('A_n'), ('Bob')")
    offered = lambda q: cl.get("/api/suggest", params={"q": q}).json()
    assert [f["name"] for f in offered("a_b")["files"]] == ["a_b.txt"]             # none at all
    assert [f["name"] for f in offered("100%")["files"]][0] == "100% done.txt"
    assert offered("%%") == {"files": [], "folders": [], "categories": [], "senders": [], "people": []}        # every file, folder and person
    assert [p["name"] for p in offered("A_")["people"]] == ["A_n"]                 # Ann as well
    assert offered("__")["people"] == []                                           # everybody
    _file("X5/Tax_2025/a.txt")
    _file("X5/Tax 2025/b.txt")
    assert [f["path"] for f in offered("tax_2025")["folders"]] == ["X5/Tax_2025"]  # the other one alone


# ---------------------------------------------------------------- Smart albums: a search's size limit
def _sized(rel, mb):
    """A file as the index has it, of so many megabytes."""
    return _copy(rel, "s-" + rel, size=int(mb * 1024 * 1024))


def test_a_smart_album_keeps_the_size_limit_of_its_search(cl):
    """A search with a size limit, kept as a smart album, lost the limit without a word: "Large videos" from the
    Analytics page, saved as an album, held every video there is."""
    for rel, mb in (("X5/V/film.mkv", 2000), ("X5/V/talk.mov", 1500), ("X5/V/clip.mp4", 3), ("X5/V/notes.txt", 1), ("X5/V/huge.iso", 4000)):
        _sized(rel, mb)
    large = {"kind": "video", "size_min": "1024", "sort": "largest"}             # the link on Analytics: #/search?kind=video&size_min=1024&sort=largest
    aid = cl.post("/api/albums", json={"name": "Large videos", "smart": large}).json()["id"]
    got = cl.get(f"/api/albums/{aid}").json()
    assert got["album"]["smart"] == large
    assert ([i["name"] for i in got["items"]], got["total"]) == (["film.mkv", "talk.mov"], 2)          # clip.mp4 was in it too
    # the other end, and both
    small = cl.post("/api/albums", json={"name": "Small", "smart": {"size_max": "5", "sort": "name"}}).json()["id"]
    assert [i["name"] for i in cl.get(f"/api/albums/{small}").json()["items"]] == ["clip.mp4", "notes.txt"]
    assert cl.put(f"/api/albums/{aid}", json={"smart": {"size_min": "1.5", "size_max": "1800", "sort": "name"}}).status_code == 200
    assert [i["name"] for i in cl.get(f"/api/albums/{aid}").json()["items"]] == ["clip.mp4", "talk.mov"]

    # a size that can't be read isn't kept: the album would answer that at every opening
    for bad in ("big", "1,5", "nan", "1e999"):
        r = cl.post("/api/albums", json={"name": "Odd", "smart": {"kind": "video", "size_min": bad}})
        assert r.status_code == 400 and r.json()["detail"].startswith("size_min isn't a number"), (bad, r.text)
        r = cl.put(f"/api/albums/{aid}", json={"name": "Renamed", "smart": {"kind": "video", "size_max": bad}})
        assert r.status_code == 400 and r.json()["detail"].startswith("size_max isn't a number"), (bad, r.text)
    # nor is "at least nothing" something to look for: that's every file
    for nothing in ({"size_min": "0"}, {"size_min": "0.0000001", "sort": "largest"}, {"size_min": "-3"}):
        r = cl.post("/api/albums", json={"name": "All", "smart": nothing})
        assert (r.status_code, r.json()["detail"]) == (400, "A smart album needs something to look for"), nothing
    assert cl.post("/api/albums", json={"name": "Empty files", "smart": {"size_max": "0"}}).status_code == 200      # that does say something
    assert sorted(a["name"] for a in cl.get("/api/albums").json()) == ["Empty files", "Large videos", "Small"]
    assert cl.get(f"/api/albums/{aid}").json()["album"]["smart"] == {"size_min": "1.5", "size_max": "1800", "sort": "name"}


# ---------------------------------------------------------------- People: two that turn out to be one
def _person(name, *photos):
    """Somebody with a face in each of these photos. Gives their number."""
    from onenas import db
    with db.connect() as c:
        pid = c.execute("INSERT INTO people (name) VALUES (%s) RETURNING id", (name,)).fetchone()["id"]
        for item in photos:
            c.execute("INSERT INTO faces (item_id, box, score, embedding, person_id) VALUES (%s, '{0.1,0.1,0.2,0.2}', 0.9, %s, %s)",
                      (item, "[" + ",".join(["0.1"] * 128) + "]", pid))
    return pid


def test_what_named_a_merged_person_goes_by_the_one_that_stays(cl):
    """Two people merged into one left the saved searches, their bells and the smart albums that named the one who
    went (person=<the number>) as they were: they found nothing from then on."""
    from onenas import db, notify
    a1, a2, b1, c1 = (_photo(f"X5/Ph/{n}.jpg", look) for n, look in (("anna one", 1), ("anna two", 40), ("ann beach", 80), ("carl", 120)))
    anna, ann, carl = _person("Anna", a1, a2), _person(None, b1), _person("Carl", c1)
    album = lambda name, **smart: cl.post("/api/albums", json={"name": name, "smart": smart}).json()["id"]
    hers = album("Ann", person=str(ann))
    two = album("Ann and Carl", person=f"{ann},{carl}", sort="name")
    either = album("Either of her", person=f"{anna}, {ann}")
    his = album("Carl", person=str(carl), q=str(ann))                   # words that happen to be her number
    saved = cl.post("/api/saved", json={"name": "Ann's photos", "params": {"person": str(ann), "kind": "image"}}).json()["id"]
    unlike = cl.post("/api/saved", json={"name": "Others", "params": {"person": f"{ann}0,{carl}", "q": str(ann)}}).json()["id"]
    assert cl.put(f"/api/saved/{saved}/watch", json={"on": True}).status_code == 200
    page = lambda aid: cl.get(f"/api/albums/{aid}").json()
    names = lambda aid: sorted(i["name"] for i in page(aid)["items"])
    assert names(hers) == ["ann beach.jpg"]

    assert cl.post(f"/api/people/{ann}/merge", json={"into": anna}).json() == {"ok": True, "id": anna}
    assert names(hers) == ["ann beach.jpg", "anna one.jpg", "anna two.jpg"]              # it was empty from then on
    assert page(hers)["album"]["smart"] == {"person": str(anna)}
    assert names(two) == ["ann beach.jpg", "anna one.jpg", "anna two.jpg", "carl.jpg"] and page(two)["album"]["smart"] == {"person": f"{anna},{carl}", "sort": "name"}
    assert page(either)["album"]["smart"] == {"person": str(anna)}                       # named once
    assert page(his)["album"]["smart"] == {"person": str(carl), "q": str(ann)}           # nothing of his is touched
    kept = {s["id"]: s for s in cl.get("/api/saved").json()}
    assert kept[saved]["params"] == {"person": str(anna), "kind": "image"} and kept[saved]["watch"] is True
    assert kept[unlike]["params"] == {"person": f"{ann}0,{carl}", "q": str(ann)}         # a longer number that begins like hers isn't hers
    assert sorted(r["name"] for r in cl.get("/api/search", params=kept[saved]["params"]).json()["results"]) == ["ann beach.jpg", "anna one.jpg", "anna two.jpg"]

    # the bell rings for a new photo of her
    with db.connect() as c:
        assert notify.watch_alerts(c) == []
    _person(None, _photo("X5/Ph/anna three.jpg", 160))
    with db.connect() as c:
        c.execute("UPDATE faces SET person_id = %s WHERE person_id = (SELECT max(id) FROM people)", (anna,))
        assert [title for title, *_ in notify.watch_alerts(c)] == ["1 new in “Ann's photos”"]

    # by the name: calling one by the other's name merges them too (the web's "Merge them instead?")
    assert cl.put(f"/api/people/{carl}", json={"name": "anna", "merge": True}).json() == {"ok": True, "id": anna}
    assert page(two)["album"]["smart"] == {"person": str(anna), "sort": "name"} and page(his)["album"]["smart"] == {"person": str(anna), "q": str(ann)}
    assert len(names(his)) == 0 and len(names(two)) == 5


# ---------------------------------------------------------------- Smart albums: a day that doesn't exist
def test_a_smart_album_isnt_saved_with_a_day_that_doesnt_exist(cl):
    """From an address typed by hand a smart album could be saved with a day like 2026-13-40. It was taken without
    a word, and the album could never be opened: each time it answered that date_to isn't a date."""
    _file("X5/D/a.txt", mtime="2026-03-10T12:00:00+00:00")
    for part, bad in (("date_to", "2026-13-40"), ("date_from", "2026-02-30"), ("date_to", "soon"), ("date_from", "10.03.2026")):
        r = cl.post("/api/albums", json={"name": "Odd days", "smart": {"folder": "X5/D", part: bad}})
        assert r.status_code == 400 and r.json()["detail"].startswith(f"{part} isn't a date"), (part, bad, r.text)
    assert cl.get("/api/albums").json() == []                           # none was made
    march = {"folder": "X5/D", "date_from": "2026-03-01", "date_to": "2026-03-31"}
    aid = cl.post("/api/albums", json={"name": "March", "smart": march}).json()["id"]
    r = cl.put(f"/api/albums/{aid}", json={"name": "Never", "smart": {"folder": "X5/D", "date_to": "2026-13-40"}})
    assert r.status_code == 400 and r.json()["detail"].startswith("date_to isn't a date")
    got = cl.get(f"/api/albums/{aid}").json()                           # as it was, name and all, and it opens
    assert (got["album"]["name"], got["album"]["smart"], [i["name"] for i in got["items"]]) == ("March", march, ["a.txt"])


# ---------------------------------------------------------------- A word where a request lists files by number
def test_a_word_where_file_numbers_belong_is_answered_in_a_sentence(cl):
    """The changes that take files by their numbers turned whatever came into numbers without a look: a word in
    their place was a bare "Internal Server Error". Neither app sends one; a request written by hand does."""
    from fastapi.testclient import TestClient
    from onenas import api, db
    a, b = _file("X5/N/a.txt", b"same"), _file("X5/N/b.txt", b"same")
    p1, p2 = _photo("X5/N/one.jpg", 3), _photo("X5/N/two.jpg", 3)
    with db.connect() as c:
        c.execute("UPDATE items SET hash = 'h', size = 4 WHERE id = ANY(%s)", ([a, b],))
    _accounts(cl, "Mom")
    anna, ann = _person("Anna", p1), _person(None, p2)
    album = cl.post("/api/albums", json={"name": "Kept", "items": [a]}).json()["id"]
    quiet = TestClient(api.app, raise_server_exceptions=False, cookies=cl.cookies)       # a crash comes back as the 500 it is in real use
    lists = [("POST", "/api/albums", "items", {"name": "New"}), ("PUT", f"/api/albums/{album}", "add", {"name": "Renamed"}),
             ("PUT", f"/api/albums/{album}", "remove", {"name": "Renamed"}), ("PUT", f"/api/albums/{album}/share", "users", {}),
             ("POST", "/api/shared/folders", "users", {"path": "X5/N"}), ("POST", "/api/similar/keep", "remove", {"keep": p1}),
             ("POST", "/api/duplicates/resolve", "remove_ids", {"keep_id": a}), ("POST", "/api/items/bulk", "ids", {"add_tags": ["odd"]}),
             ("POST", "/api/fs/move", "item_ids", {"to": "X5/Elsewhere"}), ("POST", "/api/fs/trash", "item_ids", {}),
             ("POST", "/api/cleanup/trash", "ids", {})]
    for how, route, part, rest in lists:
        for bad in (["x"], "abc", {"a": 1}, [a, None], [[a]], [1.5], [True], 7):
            r = quiet.request(how, route, json={**rest, part: bad})
            assert r.status_code == 400 and r.json()["detail"].startswith(f"“{part}” is a list of "), (route, part, bad, r.status_code, r.text)
    with db.connect() as c:
        face = c.execute("SELECT id FROM faces WHERE person_id = %s", (ann,)).fetchone()["id"]
    ones = [("POST", "/api/similar/keep", "keep", {"remove": [p2]}), ("POST", "/api/duplicates/resolve", "keep_id", {"remove_ids": [b]}),
            ("POST", "/api/fs/rename", "item_id", {"name": "c.txt"}), ("POST", f"/api/people/{ann}/merge", "into", {}),
            ("POST", "/api/rename/preview", "start", {"ids": [a], "pattern": "{name}"}), ("POST", "/api/rename/apply", "start", {"ids": [a], "pattern": "{name} new"}),
            ("POST", f"/api/faces/{face}", "person", {}), ("PUT", f"/api/people/{ann}", "cover", {"name": "Annie"})]
    for how, route, part, rest in ones:
        for bad in ("x", [a], {"a": 1}, 1.5, True, 2 ** 70):
            r = quiet.request(how, route, json={**rest, part: bad})
            assert r.status_code == 400 and r.json()["detail"].startswith(f"“{part}” is "), (route, part, bad, r.status_code, r.text)
    r = quiet.post(f"/api/faces/{face}", json={"person": 99999})                # the number of nobody
    assert (r.status_code, r.json()["detail"]) == (404, "not found")

    # and nothing was done: the album as it was and alone, the files where they were, nobody merged or shared with
    with db.connect() as c:
        assert sorted(r["path"] for r in c.execute("SELECT path FROM items")) == ["X5/N/a.txt", "X5/N/b.txt", "X5/N/one.jpg", "X5/N/two.jpg"]
        assert c.execute("SELECT count(*) AS n FROM items WHERE 'odd' = ANY(tags)").fetchone()["n"] == 0
        assert [(r["id"], r["name"]) for r in c.execute("SELECT id, name FROM people ORDER BY id")] == [(anna, "Anna"), (ann, None)]
        assert c.execute("SELECT person_id FROM faces WHERE id = %s", (face,)).fetchone()["person_id"] == ann
        assert c.execute("SELECT (SELECT count(*) FROM album_shares) + (SELECT count(*) FROM folder_shares) AS n").fetchone()["n"] == 0
    assert [(x["name"], x["files"]) for x in cl.get("/api/albums").json()] == [("Kept", 1)]
    assert os.path.exists(_full("X5/N/a.txt")) and os.path.exists(_full("X5/N/b.txt"))

    # numbers sent as text are read as they always were
    assert cl.put(f"/api/albums/{album}", json={"add": [str(b), f" {p1} "]}).json() == {"ok": True, "added": 2}
    assert cl.put(f"/api/albums/{album}", json={"remove": [str(p1)]}).status_code == 200
    assert cl.get(f"/api/albums/{album}").json()["total"] == 2
    assert cl.post("/api/items/bulk", json={"ids": [str(a)], "add_tags": ["fine"]}).status_code == 200
    assert cl.post(f"/api/faces/{face}", json={"person": str(anna)}).json() == {"ok": True, "person": anna}
    assert cl.put(f"/api/people/{anna}", json={"cover": str(face)}).status_code == 200
    with db.connect() as c:
        assert c.execute("SELECT cover_face FROM people WHERE id = %s", (anna,)).fetchone()["cover_face"] == face
    carl = _person("Carl", p2)
    assert cl.post(f"/api/people/{carl}/merge", json={"into": str(anna)}).json() == {"ok": True, "id": anna}
    assert cl.post("/api/duplicates/resolve", json={"keep_id": str(a), "remove_ids": [str(b)]}).json()["moved"] == ["_to_delete/X5/N/b.txt"]


# ---------------------------------------------------------------- A file's page: its identical copies
def test_an_empty_files_page_lists_no_identical_copies(cl):
    """Every empty file has the same in it: nothing. The page of one listed up to ten others, from anywhere on the
    NAS, as its identical copies. Duplicates and the clean-up never counted empty files as copies."""
    nothing = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"         # what the NAS knows every empty file by
    empties = [_copy(f"X5/E/{n}", nothing, size=0) for n in (".gitkeep", "new file.txt", "sub/__init__.py")]
    letters = [_copy(f"X5/E/{n}", "letter", size=2000) for n in ("letter.pdf", "letter (1).pdf")]
    for e in empties:
        assert cl.get(f"/api/items/{e}").json()["copies"] == []                          # the other two were listed
    assert [c["path"] for c in cl.get(f"/api/items/{letters[0]}").json()["copies"]] == ["X5/E/letter (1).pdf"]
    assert cl.get("/api/duplicates").json()["total_groups"] == 1


# ---------------------------------------------------------------- Search: filters that neither app sends
def test_odd_search_filters_are_answered_not_a_server_error(cl):
    """Each of these was a bare "Internal Server Error": a superscript two where a person's number belongs (a digit
    to isdigit(), no number to int()), a NUL character in the words or in a filter (no text in the database can hold
    one), and a time of day with an offset past 15:59 (more than the database takes)."""
    from fastapi.testclient import TestClient
    from onenas import api
    anna = _person("Anna", _photo("X5/O/anna.jpg", 5))
    _file("X5/O/a.txt", mtime="2026-03-10T12:00:00+00:00")
    quiet = TestClient(api.app, raise_server_exceptions=False, cookies=cl.cookies)       # a crash comes back as the 500 it is in real use
    for route in ("search", "facets"):
        ask = lambda **p: quiet.get(f"/api/{route}", params={"folder": "X5/O", **p})
        found = lambda r: [x["name"] for x in r.json()["results"]] if route == "search" else sum(k["n"] for k in r.json()["kind"])
        # somebody's number that is none: nobody, like a word there
        for nobody in ("²", "x", "²,x", "１²"):
            r = ask(person=nobody)
            assert r.status_code == 200 and found(r) in ([], 0), (route, nobody, r.status_code)
        r = ask(person=f"²,{anna}")
        assert r.status_code == 200 and found(r) in (["anna.jpg"], 1), (route, r.text)
        # a character nothing can be found by
        for part in ("q", "folder", "tag", "ext", "kind", "category", "doc_type", "correspondent", "not_kind", "not_category"):
            r = quiet.get(f"/api/{route}", params={part: "a\x00b"})
            assert r.status_code == 400 and r.json()["detail"].startswith(f"{part} has a character in it"), (route, part, r.status_code, r.text)
        # a time further from Greenwich than any place is
        for part, far in (("date_from", "2026-01-01T00:00:00+16:00"), ("date_to", "2026-12-31T00:00:00-23:59"), ("date_to", "2026-12-31T00:00:00+16:00:01")):
            r = ask(**{part: far})
            assert r.status_code == 400 and r.json()["detail"].startswith(f"{part} isn't a date"), (route, far, r.status_code, r.text)
        r = ask(date_from="2026-01-01T00:00:00+15:59", date_to="2026-12-31T00:00:00-15:59")      # as far as it goes
        assert r.status_code == 200 and found(r) in (["anna.jpg", "a.txt"], ["a.txt", "anna.jpg"], 2), (route, r.text)
    r = quiet.get("/api/suggest", params={"q": "an\x00"})                                # the search box, while typing
    assert r.status_code == 400 and r.json()["detail"].startswith("q has a character in it")

    # a smart album made of them: one could be saved, and never opened
    aid = quiet.post("/api/albums", json={"name": "Nobody", "smart": {"person": "²"}}).json()["id"]
    r = quiet.get(f"/api/albums/{aid}")
    assert r.status_code == 200 and r.json()["total"] == 0
    r = quiet.post("/api/albums", json={"name": "Far", "smart": {"folder": "X5/O", "date_from": "2026-01-01T00:00:00+16:00"}})
    assert r.status_code == 400 and r.json()["detail"].startswith("date_from isn't a date")


def test_a_day_off_greenwich_by_part_of_a_second_is_refused_too(cl):
    """A time of day can be given an offset with a part of a second in it (+05:00:00.5). Python reads that and the
    database doesn't: search and its filters still answered a bare "Internal Server Error" for it, and a smart album
    was saved with it and then answered that at every opening."""
    from fastapi.testclient import TestClient
    from onenas import api
    _file("X5/D/a.txt", mtime="2026-03-10T12:00:00+00:00")
    quiet = TestClient(api.app, raise_server_exceptions=False, cookies=cl.cookies)       # a crash comes back as the 500 it is in real use
    for part in ("date_from", "date_to"):
        for odd in ("2026-03-01T00:00:00+05:00:00.5", "2026-03-01T00:00:00-15:59:59.999999", "2026-03-01T00:00+00:00:30.000001"):
            for route in ("search", "facets"):
                r = quiet.get(f"/api/{route}", params={"folder": "X5/D", part: odd})
                assert r.status_code == 400 and r.json()["detail"].startswith(f"{part} isn't a date"), (route, part, odd, r.status_code)
            r = quiet.post("/api/albums", json={"name": "Odd", "smart": {"folder": "X5/D", part: odd}})
            assert r.status_code == 400 and r.json()["detail"].startswith(f"{part} isn't a date"), (part, odd, r.status_code, r.text)     # it was saved
    assert cl.get("/api/albums").json() == []                           # none was made
    march = {"folder": "X5/D", "date_from": "2026-03-01"}
    aid = cl.post("/api/albums", json={"name": "March", "smart": march}).json()["id"]
    r = quiet.put(f"/api/albums/{aid}", json={"smart": {"folder": "X5/D", "date_to": "2026-03-31T00:00:00+05:00:00.5"}})
    assert r.status_code == 400 and cl.get(f"/api/albums/{aid}").json()["album"]["smart"] == march         # as it was, and it opens
    # an offset of whole seconds is read by both, as it was
    got = cl.get("/api/search", params={"folder": "X5/D", "date_from": "2026-03-10T00:00:00+05:00:30", "date_to": "2026-03-10T00:00:00-15:59:59"}).json()
    assert [r["name"] for r in got["results"]] == ["a.txt"]
