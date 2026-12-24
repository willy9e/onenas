"""Faults found by reading and using it, each with the test that shows it: PDF tools, music, alerts
from watched searches, automations and filing rules."""
import json
import os
import re
import shutil

import pytest

from conftest import client, reset_db
from test_round18 import _fake_faces, _jpeg, _vec
from test_round20 import NAS, _one, _pdf, _put, _texts
from test_round21 import ANSWERS, _form

OTHER = "Another-Strong-Pass-88"
WEB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "web", "src")


@pytest.fixture()
def cl():
    reset_db()
    for d in ("S5b", "Users"):
        shutil.rmtree(f"{NAS}/{d}", ignore_errors=True)
    os.makedirs(f"{NAS}/S5b", exist_ok=True)
    return client(addons=())


def _file(rel, body=b"x", **cols):
    """A file on the NAS and its row in the index, without waiting for a scan."""
    from onenas import db
    os.makedirs(os.path.dirname(f"{NAS}/{rel}"), exist_ok=True)
    with open(f"{NAS}/{rel}", "wb") as f:
        f.write(body)
    keys = ["path", "name", "ext", "status", "size", *cols]
    vals = [rel, os.path.basename(rel), os.path.splitext(rel)[1].lower(), "done", len(body), *cols.values()]
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(keys)}) VALUES ({', '.join(['%s'] * len(keys))}) RETURNING id", vals).fetchone()["id"]


def _signin(name):
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


def _rewrite(rel, data):
    """Somebody else saves the file meanwhile: other bytes and a later time, whatever the disk's clock step is."""
    full = f"{NAS}/{rel}"
    was = os.stat(full)
    with open(full, "wb") as f:
        f.write(data)
    os.utime(full, ns=(was.st_atime_ns, was.st_mtime_ns + 2_000_000_000))


# ---------------------------------------------------------------- PDF tools
def test_a_pdf_too_long_to_show_says_so_and_keeps_its_last_pages(cl, monkeypatch):
    """Only the first 3,000 pages are listed. Saved over the original, the rest were gone from it."""
    from onenas import pdf_tools
    monkeypatch.setattr(pdf_tools, "MAX_PAGES", 3)
    a = _put("S5b/long.pdf", _pdf("one", "two", "three", "four", "five"))
    d = cl.get(f"/api/pdf/{a}").json()
    assert len(d["pages"]) == 3 and d["total"] == 5
    shown = [{"item": a, "page": n} for n in range(3)]
    r = cl.post("/api/pdf/save", json={"replace": a, "pages": shown})
    assert r.status_code == 400 and "5 pages" in r.json()["detail"], r.text
    assert _texts("S5b/long.pdf") == ["one", "two", "three", "four", "five"]
    assert cl.get(f"/api/items/{a}/versions").json() == []
    # too many pages for one PDF is said in its own words, not as "Keep at least one page"
    r = cl.post("/api/pdf/save", json={"name": "four", "pages": [*shown, {"item": a, "page": 3}]})
    assert r.status_code == 400 and "3 pages at most" in r.json()["detail"], r.text
    assert cl.post("/api/pdf/save", json={"name": "none", "pages": []}).json()["detail"] == "Keep at least one page"
    assert not os.path.exists(f"{NAS}/S5b/four.pdf") and not os.path.exists(f"{NAS}/S5b/none.pdf")
    # the pages that are shown still make a new file, and a PDF that is all there can still be replaced
    assert cl.post("/api/pdf/save", json={"name": "start", "pages": shown}).json()["path"] == "S5b/start.pdf"
    b = _put("S5b/short.pdf", _pdf("one", "two", "three"))
    assert cl.get(f"/api/pdf/{b}").json()["total"] == 3
    assert cl.post("/api/pdf/save", json={"replace": b, "pages": [{"item": b, "page": 2}, {"item": b, "page": 0}]}).status_code == 200
    assert _texts("S5b/short.pdf") == ["three", "one"] and len(cl.get(f"/api/items/{b}/versions").json()) == 1
    # a split with a part that long is refused before any part is written
    r = cl.post("/api/pdf/split", json={"item": a, "every": 4})
    assert r.status_code == 400 and "3 pages at most" in r.json()["detail"], r.text
    r = cl.post("/api/pdf/split", json={"item": a, "parts": [[0], [1, 2, 3, 4]]})
    assert r.status_code == 400 and "3 pages at most" in r.json()["detail"], r.text
    assert sorted(os.listdir(f"{NAS}/S5b")) == ["long.pdf", "short.pdf", "start.pdf"]
    assert [_texts(x["path"]) for x in cl.post("/api/pdf/split", json={"item": a, "every": 3}).json()["made"]] == [["one", "two", "three"], ["four", "five"]]


def test_a_book_that_long_can_be_read_to_its_end(cl, monkeypatch):
    """The reader took the pages that are listed for all there are: page 3,000 was the last, and the book was finished there."""
    from onenas import pdf_tools
    monkeypatch.setattr(pdf_tools, "MAX_PAGES", 3)
    a = _put("S5b/long.pdf", _pdf("one", "two", "three", "four", "five"))
    n = cl.get(f"/api/pdf/{a}").json()["total"]
    assert [cl.get(f"/api/pdf/{a}/page/{k}?w=60").status_code for k in (n - 1, n)] == [200, 404]
    with open(os.path.join(WEB, "reader.ts"), encoding="utf-8") as f:
        assert "api<PdfInfo>(`/api/pdf/${id}`)).total" in f.read()


def test_a_pdf_that_changed_since_it_was_opened_is_not_saved_over(cl):
    """Pages are picked by their numbers. In a file that got a page meanwhile, those are other pages."""
    a = _put("S5b/a.pdf", _pdf("one", "two", "three"))
    seen = {str(a): cl.get(f"/api/pdf/{a}").json()["state"]}
    assert cl.get(f"/api/pdf/{a}").json()["state"] == seen[str(a)]                 # the same word while the file is the same
    _rewrite("S5b/a.pdf", _pdf("zero", "one", "two", "three"))
    keep = [{"item": a, "page": 0}, {"item": a, "page": 1}]
    r = cl.post("/api/pdf/save", json={"replace": a, "pages": keep, "seen": seen})
    assert r.status_code == 409 and "changed" in r.json()["detail"], r.text
    assert _texts("S5b/a.pdf") == ["zero", "one", "two", "three"] and cl.get(f"/api/items/{a}/versions").json() == []
    # a new file of those numbers would be made of other pages as well
    assert cl.post("/api/pdf/save", json={"name": "start", "pages": keep, "seen": seen}).status_code == 409
    assert sorted(os.listdir(f"{NAS}/S5b")) == ["a.pdf"]
    # opened again it saves, and a client that doesn't say what it opened is served as before
    seen = {str(a): cl.get(f"/api/pdf/{a}").json()["state"]}
    assert cl.post("/api/pdf/save", json={"replace": a, "pages": keep, "seen": seen}).status_code == 200
    assert _texts("S5b/a.pdf") == ["zero", "one"] and len(cl.get(f"/api/items/{a}/versions").json()) == 1
    assert cl.post("/api/pdf/save", json={"replace": a, "pages": [{"item": a, "page": 1}]}).status_code == 200
    assert _texts("S5b/a.pdf") == ["one"]
    # the PDF that is replaced is looked at too when none of the pages come from it
    b = _put("S5b/b.pdf", _pdf("mine"))
    seen = {str(i): cl.get(f"/api/pdf/{i}").json()["state"] for i in (a, b)}
    _rewrite("S5b/b.pdf", _pdf("mine", "theirs"))
    r = cl.post("/api/pdf/save", json={"replace": b, "pages": [{"item": a, "page": 0}], "seen": seen})
    assert r.status_code == 409 and r.json()["detail"].startswith("b.pdf has changed"), r.text
    assert _texts("S5b/b.pdf") == ["mine", "theirs"] and cl.get(f"/api/items/{b}/versions").json() == []


def test_edit_pages_and_the_form_show_the_pages_of_the_file_as_it_was_read(cl):
    """A browser keeps a page's picture for ten minutes. Right after a save Edit pages still showed the pages from before
    it, so taking out "the first page" once more took out another page than the one on the screen."""
    from onenas import pdf_tools
    a = _put("S5b/a.pdf", _pdf("one", "two"))
    r = cl.get(f"/api/pdf/{a}/page/0?w=320&state={cl.get(f'/api/pdf/{a}').json()['state']}")
    assert r.status_code == 200 and "max-age" in r.headers["cache-control"]
    src = {}
    for name in ("pdf.ts", "form.ts"):
        with open(os.path.join(WEB, name), encoding="utf-8") as f:
            src[name] = f.read()
        pictures = re.findall(r"/api/pdf/\$\{[^}]+\}/page/[^\"`]+", src[name])
        assert pictures and all("&state=${" in p for p in pictures), (name, pictures)
    # the form is read again when the NAS says that the PDF changed, and only then: the page goes by these words
    words = re.search(r'errText\(e\)\.includes\("([^"]+)"\)', src["form.ts"])
    assert words and words.group(1) in pdf_tools.Changed("form.pdf").detail


def test_a_pdf_that_changes_while_it_is_being_saved_is_not_written_over(cl, monkeypatch):
    """Putting a long PDF together takes a while. What somebody else saved meanwhile was kept only as an earlier version."""
    from onenas import pdf_tools, versions
    a = _put("S5b/a.pdf", _pdf("one", "two", "three"))
    build = pdf_tools.build

    def build_then_another_save(*args, **kw):
        out = build(*args, **kw)
        _rewrite("S5b/a.pdf", _pdf("theirs", "one", "two", "three"))
        return out
    monkeypatch.setattr(pdf_tools, "build", build_then_another_save)
    r = cl.post("/api/pdf/save", json={"replace": a, "pages": [{"item": a, "page": 2}]})
    assert r.status_code == 409 and "changed" in r.json()["detail"], r.text
    assert _texts("S5b/a.pdf") == ["theirs", "one", "two", "three"] and cl.get(f"/api/items/{a}/versions").json() == []
    monkeypatch.setattr(pdf_tools, "build", build)

    # the other save lands later still: while the earlier version is being kept, just before the file is swapped
    keep = versions.save_current

    def keep_then_another_save(conn, it):
        ok = keep(conn, it)
        _rewrite("S5b/a.pdf", _pdf("theirs", "again"))
        return ok
    monkeypatch.setattr(versions, "save_current", keep_then_another_save)
    r = cl.post("/api/pdf/save", json={"replace": a, "pages": [{"item": a, "page": 0}]})
    assert r.status_code == 409 and _texts("S5b/a.pdf") == ["theirs", "again"]
    assert sorted(os.listdir(f"{NAS}/S5b")) == ["a.pdf"]                           # and no half-written file is left beside it


def test_a_form_that_changed_since_it_was_opened_is_not_filled_in_over(cl, monkeypatch):
    from onenas import pdf_forms
    i = _put("S5b/app.pdf", _form())
    state = cl.get(f"/api/pdf/{i}/form").json()["state"]
    assert state == cl.get(f"/api/pdf/{i}").json()["state"]
    _rewrite("S5b/app.pdf", _form(rotate=90))
    answers = {**ANSWERS, "pets": ""}
    r = cl.post("/api/pdf/fill", json={"item": i, "values": answers, "replace": True, "state": state})
    assert r.status_code == 409 and "changed" in r.json()["detail"], r.text
    assert cl.post("/api/pdf/fill", json={"item": i, "values": answers, "name": "copy", "state": state}).status_code == 409
    assert cl.get(f"/api/items/{i}/versions").json() == [] and sorted(os.listdir(f"{NAS}/S5b")) == ["app.pdf"]
    filled = lambda: {f["name"]: f["value"] for f in cl.get(f"/api/pdf/{i}/form").json()["fields"]}["applicant.name"]
    assert filled() == ""
    # read again, it is filled in; and so it is for a client that doesn't say what it opened
    state = cl.get(f"/api/pdf/{i}/form").json()["state"]
    assert cl.post("/api/pdf/fill", json={"item": i, "values": answers, "replace": True, "state": state}).status_code == 200
    assert filled() == ANSWERS["applicant.name"] and len(cl.get(f"/api/items/{i}/versions").json()) == 1
    assert cl.post("/api/pdf/fill", json={"item": i, "values": {"applicant.name": "Sam"}, "replace": True}).status_code == 200
    assert filled() == "Sam"

    # somebody else's save lands while the answers are being written in
    fill = pdf_forms.fill

    def fill_then_another_save(*args, **kw):
        fill(*args, **kw)
        _rewrite("S5b/app.pdf", _form(need=True))
    monkeypatch.setattr(pdf_forms, "fill", fill_then_another_save)
    r = cl.post("/api/pdf/fill", json={"item": i, "values": {"applicant.name": "Kim"}, "replace": True})
    assert r.status_code == 409 and "changed" in r.json()["detail"], r.text
    monkeypatch.setattr(pdf_forms, "fill", fill)
    assert filled() == "" and len(cl.get(f"/api/items/{i}/versions").json()) == 2


# ---------------------------------------------------------------- music
def test_music_keeps_other_peoples_private_folders_to_themselves(cl):
    """Every list in Music named the songs and voice memos in Users/<somebody else>."""
    for name, role in (("Ann", "editor"), ("Bob", "viewer")):
        assert cl.post("/api/accounts", json={"name": name, "password": OTHER, "role": role}).status_code == 200
    one = _file("S5b/Music/one.mp3", meta=json.dumps({"Artist": "Band", "Album": "LP", "Title": "One", "Track": "1"}))
    memo = _file("Users/Bob/memo.m4a", meta=json.dumps({"Artist": "Bob", "Album": "Private", "Title": "Note to self"}))
    two = _file("S5b/Music/two.mp3", meta=json.dumps({"Artist": "Band", "Album": "LP", "Title": "Two", "Track": "2"}))
    ann, bob = _signin("Ann"), _signin("Bob")
    ids = lambda who, path: [t["id"] for t in who.get(path).json()]

    d = ann.get("/api/music/albums").json()
    assert [a["album"] for a in d["albums"]] == ["LP"] and (d["tracks"], d["artists"]) == (2, 1)
    assert [a["artist"] for a in ann.get("/api/music/artists").json()] == ["Band"]
    assert ids(ann, "/api/music/tracks") == [one, two] and ids(ann, "/api/music/tracks?q=memo") == [] and ids(ann, "/api/music/tracks?artist=Bob") == []
    assert [a["album"] for a in ann.get("/api/music/recent").json()] == ["LP"]
    # Bob has his own, and the owner has everything, as before
    assert ids(bob, "/api/music/tracks") == [one, two, memo] and ids(cl, "/api/music/tracks") == [one, two, memo]
    d = cl.get("/api/music/albums").json()
    assert [a["album"] for a in d["albums"]] == ["LP", "Private"] and (d["tracks"], d["artists"]) == (3, 2)
    assert [a["album"] for a in cl.get("/api/music/recent").json()] == ["LP", "Private"]

    # a playlist is everybody's: Ann sees the songs on it that she may see
    pid = cl.post("/api/music/playlists", json={"name": "Mix", "ids": [one, memo, two]}).json()["id"]
    tracks = lambda who: [t["id"] for t in who.get(f"/api/music/playlists/{pid}").json()["tracks"]]
    assert tracks(ann) == [one, two] and tracks(bob) == [one, memo, two]
    assert [(p["n"], p["cover"]) for p in ann.get("/api/music/playlists").json()] == [(2, one)]
    assert [(p["n"], p["cover"]) for p in cl.get("/api/music/playlists").json()] == [(3, one)]
    # she puts her two the other way round: the song she can't see stays on it, in its place
    r = ann.put(f"/api/music/playlists/{pid}", json={"ids": [two, one]})
    assert [t["id"] for t in r.json()["tracks"]] == [two, one] and tracks(cl) == [two, memo, one]
    assert ann.put(f"/api/music/playlists/{pid}", json={"ids": [one]}).status_code == 200 and tracks(cl) == [memo, one]
    # and she can't put a song on a playlist by guessing its number
    assert ann.post(f"/api/music/playlists/{pid}/add", json={"ids": [memo, two]}).json() == {"added": 1}
    assert tracks(cl) == [memo, one, two]
    mine = ann.post("/api/music/playlists", json={"name": "Ann's", "ids": [memo]}).json()["id"]
    assert cl.get(f"/api/music/playlists/{mine}").json()["tracks"] == []
    assert ann.put(f"/api/music/playlists/{pid}", json={"ids": [memo, two, one, two]}).status_code == 200 and tracks(cl) == [memo, one, two]      # nor move it
    assert ann.put(f"/api/music/playlists/{pid}", json={"ids": []}).json()["tracks"] == [] and tracks(cl) == [memo]
    # the owner arranges all of it, as before: a song left out comes off, and one that isn't on it isn't put on
    assert cl.post(f"/api/music/playlists/{pid}/add", json={"ids": [one]}).json() == {"added": 1} and tracks(cl) == [memo, one]
    assert [t["id"] for t in cl.put(f"/api/music/playlists/{pid}", json={"ids": [two, one, memo]}).json()["tracks"]] == [one, memo] and tracks(ann) == [one]
    assert cl.put(f"/api/music/playlists/{pid}", json={"ids": [memo]}).status_code == 200 and tracks(cl) == [memo] and tracks(ann) == []
    assert [(q["name"], q["n"], q["cover"]) for q in ann.get("/api/music/playlists").json()] == [("Ann's", 0, None), ("Mix", 0, None)]

    # where somebody stopped listening
    assert bob.put(f"/api/music/position/{memo}", json={"position": 100, "duration": 4000}).status_code == 200
    assert ann.get("/api/music/continue").json() == [] and ids(cl, "/api/music/continue") == [] and ids(bob, "/api/music/continue") == [memo]      # his own
    assert ann.get(f"/api/music/position/{memo}").json() == {"position": 0, "duration": None}
    assert ann.put(f"/api/music/position/{memo}", json={"position": 3990, "duration": 4000}).status_code == 200       # "finished": not hers to say
    assert ann.put(f"/api/music/position/{memo}", json={"position": 500, "duration": 4000}).status_code == 200        # nor how far he got
    assert bob.get(f"/api/music/position/{memo}").json() == {"position": 100, "duration": 4000}


def test_recently_added_leaves_out_recordings_when_asked(cl):
    """An account that keeps recordings and voice memos out of Music still got them under Recently added."""
    _file("S5b/Music/song.mp3", meta=json.dumps({"Artist": "Band", "Album": "LP", "Title": "Song"}))
    _file("S5b/memo.m4a", meta="{}")
    albums = lambda: [a["album"] for a in cl.get("/api/music/recent").json()]
    assert albums() == ["Recordings", "LP"]             # the newest first, and recordings count until the account says otherwise
    assert cl.put("/api/prefs", json={"music.recordings": False}).status_code == 200
    assert albums() == ["LP"]


def test_the_songs_and_artists_line_counts_what_is_listed(cl):
    """Music's "N songs · M artists" counted every audio file, whatever was searched for or kept out."""
    _file("S5b/Music/song.mp3", meta=json.dumps({"Artist": "Band", "Album": "LP", "Title": "Song"}))
    _file("S5b/Music/other.mp3", meta=json.dumps({"Artist": "Duo", "Album": "EP", "Title": "Other"}))
    _file("S5b/memo.m4a", meta="{}")
    count = lambda q="": [(len(d["albums"]), d["tracks"], d["artists"]) for d in [cl.get("/api/music/albums" + q).json()]][0]
    assert count() == (3, 3, 3)                         # LP, EP, and the memo: "Recordings" by "Unknown artist"
    assert count("?q=song") == (1, 1, 1) and count("?artist=Duo") == (1, 1, 1) and count("?q=nothing+like+it") == (0, 0, 0)
    assert cl.put("/api/prefs", json={"music.recordings": False}).status_code == 200
    assert count() == (2, 2, 2) and count("?q=memo") == (0, 0, 0)


# ---------------------------------------------------------------- alerts
def test_a_watched_search_for_one_person_alerts_only_about_their_photos(cl, monkeypatch):
    """The bell on a search for one person's photos rang for every new file on the NAS."""
    from onenas import db, faces, notify
    _fake_faces(monkeypatch, {"a1.jpg": [_vec(1)], "a2.jpg": [_vec(1, 0.1)], "a3.jpg": [_vec(1, 0.15)], "a4.jpg": [_vec(1, 0.12)]})
    for n in ("a1.jpg", "a2.jpg", "a3.jpg"):
        _file(f"S5b/Photos/{n}", _jpeg())
    with db.connect() as c:
        assert faces.next_batch(c, n=50) == 3
    pid, = [p["id"] for p in cl.get("/api/people?all=1").json()["people"]]
    s = cl.post("/api/saved", json={"name": "Anna", "params": {"person": str(pid)}}).json()
    assert cl.put(f"/api/saved/{s['id']}/watch", json={"on": True}).json()["watch"] is True
    _file("S5b/notes.txt", text_content="nothing of hers")
    with db.connect() as c:
        assert notify.watch_alerts(c) == []
    _file("S5b/Photos/a4.jpg", _jpeg())
    with db.connect() as c:
        assert faces.next_batch(c, n=50) == 1
        out = notify.watch_alerts(c)
        assert [m[:3] for m in out] == [("1 new in “Anna”", "a4.jpg", f"#/search?person={pid}")]       # and its link opens her photos
        assert notify.watch_alerts(c) == []

    # what a search leaves out, its watch leaves out too
    t = cl.post("/api/saved", json={"name": "Papers", "params": {"q": "lease", "not_category": "Drafts"}}).json()
    assert cl.put(f"/api/saved/{t['id']}/watch", json={"on": True}).status_code == 200
    _file("S5b/draft.txt", text_content="a lease, not signed yet", category="Drafts")
    _file("S5b/lease.txt", text_content="the lease", category="Home")
    with db.connect() as c:
        out = notify.watch_alerts(c)
    assert [m[:2] for m in out] == [("1 new in “Papers”", "lease.txt")] and "not_category=Drafts" in out[0][2]


def test_a_watch_for_a_persons_photos_waits_until_faces_are_looked_for(cl, monkeypatch):
    """The bell looks every five minutes and faces are looked for after that, at night if the owner says so. A photo
    it had passed before its faces were known never rang it."""
    from onenas import config, db, faces, notify
    _fake_faces(monkeypatch, {"a1.jpg": [_vec(1)], "a2.jpg": [_vec(1, 0.1)], "a3.jpg": [_vec(1, 0.15)], "a4.jpg": [_vec(1, 0.12)], "a5.jpg": [_vec(1, 0.11)]})
    for n in ("a1.jpg", "a2.jpg", "a3.jpg"):
        _file(f"S5b/Photos/{n}", _jpeg())
    with db.connect() as c:
        assert faces.next_batch(c, n=50) == 3
    pid, = [p["id"] for p in cl.get("/api/people?all=1").json()["people"]]
    ids = {}
    for name, params in (("Anna", {"person": str(pid)}), ("Papers", {"q": "lease"})):
        ids[name] = cl.post("/api/saved", json={"name": name, "params": params}).json()["id"]
        assert cl.put(f"/api/saved/{ids[name]}/watch", json={"on": True}).status_code == 200
    _file("S5b/Photos/a4.jpg", _jpeg())
    _file("S5b/lease.txt", text_content="the lease")
    with db.connect() as c:
        assert [m[:2] for m in notify.watch_alerts(c)] == [("1 new in “Papers”", "lease.txt")]       # the others don't wait for faces
        _file("S5b/Photos/a5.jpg", _jpeg())
        assert faces.next_batch(c, n=1) == 1                        # the newest first: a4 still has to be looked at
        assert notify.watch_alerts(c) == []
        assert faces.next_batch(c, n=50) == 1
        assert [m[:2] for m in notify.watch_alerts(c)] == [("2 new in “Anna”", "a5.jpg, a4.jpg")]
        assert notify.watch_alerts(c) == []                         # and only once
    # with Find faces off no photo is ever looked at, so there is nothing to wait for
    monkeypatch.setattr(config, "FACES", False)
    last = _file("S5b/Photos/a6.jpg", _jpeg())
    with db.connect() as c:
        assert notify.watch_alerts(c) == []
    assert _one("SELECT watch_last_id FROM saved_searches WHERE id = %s", ids["Anna"])["watch_last_id"] == last


# ---------------------------------------------------------------- automations
def test_changing_an_automation_leaves_the_files_already_here_alone(cl):
    """After "Run on files already here", saving a change sent the automation over every file on the NAS again."""
    from onenas import automations, db
    path = lambda i: _one("SELECT path FROM items WHERE id = %s", i)["path"]
    old = _put("S5b/old water bill.pdf", text_content="A water bill")
    body = {"name": "Papers", "match": {"field": "text", "match_type": "contains", "pattern": "lease agreement"}, "actions": {"folder": "S5b/Filed"}}
    aid = cl.post("/api/automations", json=body).json()["id"]
    assert cl.post(f"/api/automations/{aid}/existing").json() == {"ok": True}
    with db.connect() as c:
        assert automations.next_batch(c) == 0                       # looked at: not a lease
    body["match"]["pattern"] = "water bill"
    assert cl.put(f"/api/automations/{aid}", json=body).status_code == 200
    with db.connect() as c:
        assert automations.next_batch(c) == 0
    assert path(old) == "S5b/old water bill.pdf"                    # "They stay as they are; this is for ones that arrive from now on"
    new = _put("S5b/new water bill.pdf", text_content="A water bill")
    with db.connect() as c:
        assert automations.next_batch(c) == 1 and automations.next_batch(c) == 0
    assert path(new) == "S5b/Filed/new water bill.pdf" and path(old) == "S5b/old water bill.pdf"
    # only the button reaches the older one
    assert cl.post(f"/api/automations/{aid}/existing").json() == {"ok": True}
    with db.connect() as c:
        assert automations.next_batch(c) == 1
    assert path(old) == "S5b/Filed/old water bill.pdf"

    # One that never went over the files already here: a change still gives what arrived since it was made a second look
    notes = {"name": "Notes", "match": {"field": "text", "match_type": "contains", "pattern": "meeting notes"}, "actions": {"add_tags": ["notes"]}}
    nid = cl.post("/api/automations", json=notes).json()["id"]
    memo = _put("S5b/memo.txt", text_content="minutes of the meeting")
    with db.connect() as c:
        assert automations.next_batch(c) == 0
    notes["match"]["pattern"] = "minutes"
    assert cl.put(f"/api/automations/{nid}", json=notes).status_code == 200
    with db.connect() as c:
        assert automations.next_batch(c) == 1
    assert _one("SELECT tags FROM items WHERE id = %s", memo)["tags"] == ["notes"]


# ---------------------------------------------------------------- filing rules
def test_a_rule_keeps_priority_zero(cl):
    """Priority 0 (before all the others) was saved as 100, and one that isn't a number was a crash, not an answer."""
    base = {"name": "first", "field": "name", "match_type": "contains", "pattern": "x"}
    made = lambda **more: cl.post("/api/rules", json=dict(base, **more))
    r = made(priority=0).json()
    assert r["priority"] == 0
    assert cl.put(f"/api/rules/{r['id']}", json={**r, "enabled": False}).json()["priority"] == 0       # what the web's on/off switch sends
    # the form and the iPhone app send it as text; none at all is still 100
    assert [made(priority=p).json()["priority"] for p in ("0", "7", " 12 ", -3, "-3", 5.0, 2 ** 31 - 1)] == [0, 7, 12, -3, -3, 5, 2 ** 31 - 1]
    assert [made(**p).json()["priority"] for p in ({}, {"priority": ""}, {"priority": None}, {"priority": " "})] == [100] * 4
    for bad in ("soon", "1.5", 1.5, [1], {"a": 1}, True, "1e3", 10 ** 12, "9" * 30, -(2 ** 31) - 1):
        got = made(priority=bad)
        assert got.status_code == 400 and "riority" in got.json()["detail"], (bad, got.status_code)
    assert cl.post("/api/rules/test", json=dict(base, priority="soon")).status_code == 400            # the form's "how many match" too
    assert [x["priority"] for x in cl.get("/api/rules").json()][:4] == [-3, 0, 0, 5]                    # lower runs first (-3 came twice, and is one rule)
