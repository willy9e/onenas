"""Asking for photos (addon_ai/ask.py), together with what the rest of OneNAS holds about them: whose they are, which are
sensitive, which are Live Photos, when they were taken, and that there can be very many of them."""
import contextlib
import json
import os

import pytest
from conftest import client, reset_db
from psycopg.types.json import Jsonb
from test_ask_photos import _ask
from test_fixes_x5 import _accounts, _signin
from test_lighter import _add

pytestmark = pytest.mark.skipif(not os.environ.get("ONENAS_TESTS"), reason="needs the test database")


@pytest.fixture()
def cl(monkeypatch):
    """The owner, with picture search on: a stand-in for its model tells "a dog" from anything else."""
    reset_db()
    cl = client(addons=("ai",))
    from addon_ai import ask
    from onenas import config, pictures
    monkeypatch.setattr(ask.requests, "post", lambda *a, **k: pytest.fail("the AI isn't needed for this"))
    monkeypatch.setattr(config, "refresh", lambda c: None)
    monkeypatch.setattr(config, "PICTURE_SEARCH", True)
    monkeypatch.setattr(pictures, "ready", lambda: True)
    monkeypatch.setattr(pictures, "text_vector", lambda q: [1.0 if "dog" in q else 0.0, 0.0 if "dog" in q else 1.0] + [0.0] * 510)
    return cl


def _person(c, name):
    return c.execute("INSERT INTO people (name) VALUES (%s) RETURNING id", (name,)).fetchone()["id"]


def _photo(c, path, dog=None, who=(), **cols):
    """A photo that looks like a dog this much (None: not looked at yet), with these people in it."""
    i = _add(c, path, "", ext=os.path.splitext(path)[1].lower(), **cols)
    if dog is not None:
        c.execute("INSERT INTO image_vectors (item_id, embedding, mtime) SELECT id, %s::vector, mtime FROM items WHERE id = %s",
                  (str([dog, 0.0, (1 - dog * dog) ** 0.5] + [0.0] * 509), i))
    for p in who:
        c.execute("INSERT INTO faces (item_id, box, embedding, person_id) VALUES (%s, '{0,0,1,1}', %s::vector, %s)", (i, str([1.0] + [0.0] * 127), p))
    return i


def _photos(cl, q):
    r = cl.post("/api/ask", json={"messages": [{"role": "user", "content": q}]})
    return [p for line in r.text.strip().split("\n") for p in json.loads(line).get("photos", [])]


def test_photos_are_found_behind_many_nearer_ones_that_are_not_asked_about(cl, monkeypatch):
    """The index hands over the 400 nearest pictures and stops. Asked about one folder or one month, or by an account
    that can't see whose those are, Ask found nothing when 400 other dogs were nearer, and said that none look like one.
    Search is told to read on past them (routes/search._reads_on), and so is this."""
    import psycopg
    from onenas import config, db
    homes = config.HOMES_FOLDER
    _accounts(cl, "Mom", "Dad")
    with db.connect() as c:
        c.execute("""INSERT INTO items (path, name, ext, status, size, mtime)
                     SELECT %s || g || '.jpg', g || '.jpg', '.jpg', 'done', 1, '2026-01-05' FROM generate_series(1, 450) g""", (f"{homes}/Dad/Dogs/",))
        c.execute("""INSERT INTO image_vectors (item_id, embedding, mtime)
                     SELECT id, ('[' || v || ',0,' || sqrt(1 - v * v) || repeat(',0', 509) || ']')::vector, mtime
                     FROM (SELECT id, mtime, 0.32 + 0.0001 * row_number() OVER (ORDER BY id) AS v FROM items WHERE path LIKE %s) n""", (f"{homes}/Dad/%",))
        for n, dog in (("a", 0.31), ("b", 0.30), ("c", 0.29)):
            _photo(c, f"Trip/{n}.jpg", dog, mtime="2024-06-05")
    monkeypatch.setattr(config, "PICTURE_SEARCH", True)
    old = db._open()
    try:
        old.execute("SET hnsw.iterative_scan = off")
    except psycopg.Error:
        pytest.skip("this pgvector can't read on")
    finally:
        old.close()

    @contextlib.contextmanager
    def by_index():
        """The database going by its index, as it does by itself with many photos, and stopping where an older pgvector does."""
        c = db._open()
        try:
            for way in ("seqscan", "sort", "bitmapscan"):
                c.execute(f"SET enable_{way} = off")
            c.execute("SET hnsw.iterative_scan = off")
            yield c
        finally:
            c.close()
    mom = _signin("Mom")
    monkeypatch.setattr(db, "connect", by_index)
    three = ["a.jpg", "b.jpg", "c.jpg"]
    assert _ask(cl, "photos of a dog", folder="Trip")[0] == three
    assert _ask(cl, "photos of a dog from June 2024")[0] == three
    names, said = _ask(mom, "photos of a dog")
    assert names == three and said.startswith("3 photos that look like “a dog”")


def test_a_live_photo_says_so_in_an_answer_too(cl):
    """Photos, albums, people and similar photos mark a Live Photo and play it. In an answer it was a still."""
    from onenas import db
    with db.connect() as c:
        sam = _person(c, "Sam")
        _photo(c, "Trip/IMG_1.HEIC", 0.30, [sam])
        half = _photo(c, "Trip/IMG_1.MOV", 0.29)
        _photo(c, "Trip/IMG_2.jpg", 0.28, [sam])
        _photo(c, "Trip/IMG_3.HEIC", 0.27, [sam])
        _photo(c, "Trip/IMG_3.MOV", sensitive=True)             # marked sensitive by itself: it doesn't play from a photo that isn't
    for q in ("photos of a dog", "photos of Sam"):
        assert {p["name"]: p.get("live_id") for p in _photos(cl, q)} == {"IMG_1.HEIC": half, "IMG_2.jpg": None, "IMG_3.HEIC": None}, q
    assert [(p["name"], p.get("live_id")) for p in _photos(cl, "videos of a dog")] == [("IMG_1.MOV", None)]      # asked for videos, it's the match


def test_a_question_about_a_month_goes_by_when_the_photos_were_taken(cl):
    """Photos has a picture under the day the camera wrote into it. Ask went by the date of the file, which for one that
    was copied is the day of the copy: none of June's photos were from June, and "newest first" wasn't."""
    from onenas import db
    with db.connect() as c:
        sam = _person(c, "Sam")
        _photo(c, "Trip/june.jpg", 0.30, [sam], mtime="2026-12-01", meta=Jsonb({"DateTimeOriginal": "2024-06-05T10:00:00"}))
        _photo(c, "Trip/march.jpg", 0.29, [sam], mtime="2026-03-01")
        _photo(c, "Trip/odd.jpg", 0.28, [sam], mtime="2026-02-01", meta=Jsonb({"DateTimeOriginal": "0000:00:00 00:00:00"}))
    newest = ["march.jpg", "odd.jpg", "june.jpg"]
    assert [p["name"] for p in cl.get("/api/photos/nas").json()["items"]] == newest
    assert _ask(cl, "photos of Sam") == (newest, "3 photos of Sam, newest first.")
    for who in ("Sam", "a dog"):
        assert _ask(cl, f"photos of {who} from June 2024")[0] == ["june.jpg"], who
        assert _ask(cl, f"photos of {who} from December 2026")[0] == [], who
        assert _ask(cl, f"photos of {who} in 2026")[0] == ["march.jpg", "odd.jpg"], who


def test_an_account_is_shown_told_of_and_counted_only_what_it_may_see(cl):
    from onenas import config, db, scanner
    homes = config.HOMES_FOLDER
    _accounts(cl, "Mom", "Dad")
    with db.connect() as c:
        sam, quinn = _person(c, "Sam"), _person(c, "Quinn")
        _photo(c, "Shared/ours.jpg", 0.30, [sam], mtime="2026-05-05")
        _photo(c, "Shared/bath.jpg", 0.29, [sam], mtime="2026-05-04", sensitive=True)
        _photo(c, f"{homes}/Mom/hers.jpg", 0.28, [sam], mtime="2026-05-03")
        _photo(c, f"{homes}/Dad/his.jpg", 0.31, [sam, quinn], mtime="2026-05-02")
        _photo(c, f"{homes}/Dad/not looked at.jpg")
        _photo(c, "Usb/shut.jpg", 0.32, [sam, quinn], mtime="2026-05-01")
        scanner.note_locked_roads(c, {"Usb"})                   # by this road a locked drive's files are still listed
    everything = {"ours.jpg", "bath.jpg", "hers.jpg", "his.jpg", "shut.jpg"}
    mom, dad = _signin("Mom"), _signin("Dad")
    for q in ("photos of Sam", "photos of a dog"):
        assert set(_ask(cl, q)[0]) == everything, q
        for who, has in ((mom, {"ours.jpg", "bath.jpg", "hers.jpg"}), (dad, {"ours.jpg", "bath.jpg", "his.jpg"})):
            names, said = _ask(who, q)
            assert set(names) == has and said.startswith("3 photos "), (q, said)
        assert _ask(mom, q, folder=f"{homes}/Dad")[0] == [] and _ask(mom, q, folder="Usb")[0] == [], q
    # how far it has learned: of hers alone
    assert "(1 to go)" in _ask(dad, "photos of a dog")[1] and "to go" not in _ask(mom, "photos of a dog")[1]
    # somebody who's only in photos she can't see is nobody to her: the answer is the one for a name that isn't there
    assert set(_ask(cl, "photos of Quinn")[0]) == {"his.jpg", "shut.jpg"} and _ask(dad, "photos of Quinn")[0] == ["his.jpg"]
    none, said = _ask(mom, "photos of Quinn")
    assert none == [] and said == _ask(mom, "photos of Nobody")[1].replace("Nobody", "Quinn")
    # made to hide sensitive pictures: not shown, and not counted
    uid = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Mom")
    assert cl.put(f"/api/accounts/{uid}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    for q in ("photos of Sam", "photos of a dog"):
        names, said = _ask(mom, q)
        assert set(names) == {"ours.jpg", "hers.jpg"} and said.startswith("2 photos "), (q, said)
        assert "bath.jpg" in _ask(dad, q)[0], q
