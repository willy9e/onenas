"""Copies: Duplicates, two folders with the same files, Similar photos and the clean-up plan never set
aside the only good file there is."""
import os
import shutil
import time
from datetime import datetime, timezone

import pytest

from conftest import client, reset_db


@pytest.fixture()
def cl():
    reset_db()
    from onenas import config
    for base in (config.DATA_ROOT, os.path.join(config.DATA_ROOT, "_to_delete")):
        for n in os.listdir(base) if os.path.isdir(base) else []:
            if n.startswith("T2"):
                shutil.rmtree(os.path.join(base, n), ignore_errors=True)
    return client(addons=())


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _real_file(rel, body, days_old=0.0):
    """A file on disk and in the index as the scanner and reader would leave it."""
    from onenas import db, extract
    full = _full(rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(body)
    if days_old:
        then = time.time() - days_old * 86400
        os.utime(full, (then, then))
    st = os.stat(full)
    mtime = datetime.fromtimestamp(st.st_mtime, timezone.utc)
    with db.connect() as c:
        return c.execute("""INSERT INTO items (path, name, ext, size, mtime, hash, status) VALUES (%s, %s, %s, %s, %s, %s, 'done')
                            ON CONFLICT (path) DO UPDATE SET size = EXCLUDED.size, mtime = EXCLUDED.mtime, hash = EXCLUDED.hash, status = 'done'
                            RETURNING id""",
                         (rel, os.path.basename(rel), os.path.splitext(rel)[1].lower(), st.st_size, mtime, extract.file_hash(full, st.st_size))).fetchone()["id"]


def _read(rel):
    with open(_full(rel), "rb") as f:
        return f.read()


def _there(*rels):
    """Which of these files are at their place."""
    return [r for r in rels if os.path.isfile(_full(r))]


def _trashed(folder="T2"):
    """What's in the Trash from a folder, by the place it had."""
    top = _full("_to_delete")
    return sorted(os.path.relpath(os.path.join(d, n), top) for d, _, names in os.walk(os.path.join(top, folder)) for n in names)


def _row(rel):
    from onenas import db
    with db.connect() as c:
        return c.execute("SELECT * FROM items WHERE path = %s", (rel,)).fetchone()


# The four places where a file is set aside because another one like it stays
ROADS = ("duplicates", "folders", "cleanup", "similar")


def _aside(cl, road, keep, goes):
    """Asks for the file `goes` to be set aside while `keep` stays, as one of those places does. How many were
    moved, and what is said about the ones that weren't."""
    a, b = (r["id"] if (r := _row(rel)) else 0 for rel in (keep, goes))
    url, body = {"duplicates": ("/api/duplicates/resolve", {"keep_id": a, "remove_ids": [b]}),
                 "folders": ("/api/duplicates/folders/resolve", {"keep": os.path.dirname(keep), "remove": os.path.dirname(goes)}),
                 "cleanup": ("/api/cleanup/trash", {"ids": [b]}),
                 "similar": ("/api/similar/keep", {"keep": a, "remove": [b]})}[road]
    r = cl.post(url, json=body)
    d = r.json()
    if r.status_code != 200:
        return 0, d["detail"]
    return (len(d["moved"]) if "moved" in d else d["trashed"],
            "; ".join(f["error"] for f in d["failed"]) if "failed" in d else "; ".join(d["errors"]))


def _scene(seed, blur=0, shift=0):
    """A made-up picture (the same one for the same seed), sharp, blurred or a little to one side: its JPEG."""
    import cv2
    import numpy as np
    rng = np.random.default_rng(seed)
    img = np.zeros((600, 800, 3), np.uint8)
    for _ in range(25):
        x, y = rng.integers(0, 800), rng.integers(0, 600)
        cv2.circle(img, (int(x) + shift, int(y)), int(rng.integers(20, 120)), tuple(int(v) for v in rng.integers(0, 255, 3)), -1)
    if blur:
        img = cv2.GaussianBlur(img, (0, 0), blur)
    return cv2.imencode(".jpg", img)[1].tobytes()


def _listed(cl):
    """The clean-up plan: for each section, the places of the files in it."""
    return {g["key"]: sorted(i["path"] for i in g["items"]) for g in cl.get("/api/cleanup").json()["groups"]}


PHOTO = b"\xff\xd8 the beach, the same bytes in two places"
KEEP, GOES = "T2/Album/beach.jpg", "T2/Desktop/beach.jpg"


# ---------------------------------------------------------------- edited since the last scan
@pytest.mark.parametrize("road", ROADS)
def test_a_copy_edited_since_the_last_scan_stays(cl, road):
    _real_file(KEEP, PHOTO), _real_file(GOES, PHOTO)
    before = os.stat(_full(GOES))
    # retouched over the share: until the next scan the index has the two down as the same
    with open(_full(GOES), "ab") as f:
        f.write(b", retouched for an hour")
    n, said = _aside(cl, road, KEEP, GOES)
    assert _there(KEEP, GOES) == [KEEP, GOES] and _read(GOES) == PHOTO + b", retouched for an hour"
    assert n == 0 and "changed since OneNAS last looked at it" in said and _trashed() == []
    # as big as it was, saved a minute later
    with open(_full(GOES), "wb") as f:
        f.write(PHOTO[::-1])
    os.utime(_full(GOES), (before.st_atime, before.st_mtime + 60))
    n, said = _aside(cl, road, KEEP, GOES)
    assert n == 0 and "changed since" in said and _there(KEEP, GOES) == [KEEP, GOES]
    # deleted since: that's another thing, and is called one
    os.unlink(_full(GOES))
    n, said = _aside(cl, road, KEEP, GOES)
    assert n == 0 and "no longer exists" in said and "changed" not in said
    # as OneNAS last saw it, it's a copy, and goes
    with open(_full(GOES), "wb") as f:
        f.write(PHOTO)
    os.utime(_full(GOES), ns=(before.st_atime_ns, before.st_mtime_ns))
    assert _aside(cl, road, KEEP, GOES) == (1, "") and _trashed() == [GOES] and _there(KEEP, GOES) == [KEEP]


@pytest.mark.parametrize("road", ROADS)
def test_nothing_goes_for_a_copy_that_was_edited_since(cl, road):
    _real_file(KEEP, PHOTO), _real_file(GOES, PHOTO)
    before = os.stat(_full(KEEP))
    # the other way round: the one that would stay is another picture by now, and the "extra copy" the last one as it was
    for edited, later in ((PHOTO + b", retouched for an hour", 0), (PHOTO[::-1], 60)):
        with open(_full(KEEP), "wb") as f:
            f.write(edited)
        os.utime(_full(KEEP), (before.st_atime, before.st_mtime + later))
        n, said = _aside(cl, road, KEEP, GOES)
        assert _there(KEEP, GOES) == [KEEP, GOES] and _read(GOES) == PHOTO and _trashed() == []
        assert n == 0 and "isn't on the disk as OneNAS last saw it" in said


def test_the_clean_up_leaves_a_file_that_was_used_again_since_it_was_listed(cl):
    # an installer nobody has touched in 90 days, one of a kind. It's put on the list for its age...
    old = _real_file("T2/Downloads/setup.exe", b"MZ an old installer", days_old=200)
    other = _real_file("T2/Downloads/tool.exe", b"MZ another one", days_old=200)
    listed = [i["id"] for g in cl.get("/api/cleanup").json()["groups"] for i in g["items"]]
    assert sorted(listed) == sorted([old, other])
    # ...and saved again before the next scan: it isn't the file that was listed any more
    with open(_full("T2/Downloads/setup.exe"), "wb") as f:
        f.write(b"MZ this week's version of it")
    r = cl.post("/api/cleanup/trash", json={"ids": [old, other]}).json()
    assert r["trashed"] == 1 and _trashed() == ["T2/Downloads/tool.exe"] and _there("T2/Downloads/setup.exe")
    assert len(r["errors"]) == 1 and r["errors"][0].startswith("T2/Downloads/setup.exe: it changed since OneNAS last looked at it")


def test_a_photo_saved_over_with_another_picture_isnt_alike_any_more(cl):
    from onenas import db, scanner, similar
    one, two = "T2/Trip/beach-1.jpg", "T2/Trip/beach-2.jpg"
    _real_file(one, _scene(1)), _real_file(two, _scene(1, blur=4))
    with db.connect() as c:
        similar.compute_batch(c)
        assert _listed(cl)["similar"] == [two]
        # another picture is saved under that name, and a scan has seen it
        with open(_full(two), "wb") as f:
            f.write(_scene(99))
        scanner.scan(c)
        # what it looked like before says nothing now: it isn't the lesser one of two, it's one of a kind
        assert "similar" not in _listed(cl) and cl.get("/api/similar").json()["groups"] == []
        assert _row(two)["phash"] is None and cl.get("/api/similar").json()["still_checking"] > 0      # it's looked at again, and then too
        similar.compute_batch(c)
        # (the scan has also found what other tests left on the disk: their pictures may well be alike)
        assert _row(two)["phash"] and not [p for p in _listed(cl).get("similar", []) if p.startswith("T2/")]
        # the same for one file that's brought up to date by itself, outside a scan; one that didn't change is left as it is
        looks = _row(one)["phash"]
        scanner.index_one(c, one)
        assert _row(one)["phash"] == looks
        with open(_full(one), "wb") as f:
            f.write(_scene(98))
        scanner.index_one(c, one)
        assert _row(one)["phash"] is None


def test_photos_changed_before_this_are_looked_at_again_once(cl):
    from onenas import db, similar
    edited, never = "T2/Trip/edited.jpg", "T2/Trip/never.jpg"
    _real_file(edited, _scene(1)), _real_file(never, _scene(2))
    with db.connect() as c:
        c.execute("DELETE FROM state WHERE key = 'similar_follows_edits'")
        c.execute("UPDATE items SET phash = 12345, sharp = 1, px = 1")
        c.execute("UPDATE items SET changed_at = now() - interval '1 month' WHERE path = %s", (edited,))
        assert similar.compute_batch(c) == 1                # the one that changed since it was first seen, not every photo
        assert _row(edited)["phash"] != 12345 and _row(never)["phash"] == 12345
        c.execute("UPDATE items SET phash = 12345")
        assert similar.compute_batch(c) == 0 and _row(edited)["phash"] == 12345       # once


# ---------------------------------------------------------------- the clean-up: one of each always stays
def _shot(rel, body, minute, look, sharp):
    """A photo taken in one minute of an afternoon ten days ago, already looked at: what it looks like (64 bits), how sharp it is."""
    from onenas import db
    i = _real_file(rel, body, days_old=10 - minute / 1440)
    with db.connect() as c:
        c.execute("UPDATE items SET phash = %s, sharp = %s, px = 12000000 WHERE id = %s", (look, sharp, i))
    return i


BACKUP, SHOT, RETAKE = "T2/Phone backup/IMG_1.jpg", "T2/P/IMG_1.jpg", "T2/P/IMG_2.jpg"


def _retaken(sharp):
    """A photo that's there twice, and the retake a minute later, this much as sharp: their numbers by their places."""
    return {BACKUP: _shot(BACKUP, b"\xff\xd8 the first shot", 0, 0b1111, 100), SHOT: _shot(SHOT, b"\xff\xd8 the first shot", 1, 0b1111, 100),
            RETAKE: _shot(RETAKE, b"\xff\xd8 the second shot, a retake", 2, 0b1100, 100 * sharp)}


def _clear(cl, *ids):
    r = cl.post("/api/cleanup/trash", json={"ids": list(ids)})
    assert r.status_code == 200
    return r.json()


def test_the_clean_up_never_lists_every_copy_of_a_photo(cl):
    ids = _retaken(sharp=0.5)
    # the first shot is the better one, and there twice: "Extra copies" names one of the two, so "Similar photos" can't name the other
    assert _listed(cl) == {"duplicates": [BACKUP], "similar": [RETAKE]}
    r = _clear(cl, *[i["id"] for g in cl.get("/api/cleanup").json()["groups"] for i in g["items"]])         # everything that's listed
    assert r["trashed"] == 2 and r["errors"] == [] and _there(*ids) == [SHOT]


def test_the_clean_up_leaves_one_when_all_that_are_alike_are_ticked(cl):
    # an old list, or one another program put together: both copies of the better shot, and the other one
    ids = _retaken(sharp=0.5)
    r = _clear(cl, ids[BACKUP], ids[SHOT], ids[RETAKE])
    assert _there(*ids) == [SHOT] and r["trashed"] == 2                      # the one the plan would keep
    assert len(r["errors"]) == 1 and r["errors"][0].startswith(SHOT + ": ") and "it stays" in r["errors"][0]
    # the same for files that are no photos: of three copies one stays, however they're sent
    songs = [_real_file(f"T2/{d}song.mp3", b"the same song") for d in ("Music/Road mix/", "Music/", "Old phone/")]
    r = _clear(cl, *songs)
    assert r["trashed"] == 2 and _there("T2/Music/Road mix/song.mp3", "T2/Music/song.mp3", "T2/Old phone/song.mp3") == ["T2/Music/song.mp3"]
    assert [e.split(": ")[0] for e in r["errors"]] == ["T2/Music/song.mp3"]
    # one that can't be the one that stays (deleted since the last scan) isn't: the next one is
    songs = [_real_file(f"T2/{d}tune.mp3", b"the same tune") for d in ("Music/Road mix/", "Music/", "Old phone/")]
    os.unlink(_full("T2/Music/tune.mp3"))
    r = _clear(cl, *songs)
    assert r["trashed"] == 1 and _there("T2/Music/Road mix/tune.mp3", "T2/Old phone/tune.mp3") == ["T2/Old phone/tune.mp3"]
    assert [e.split(": ")[0] for e in r["errors"]] == ["T2/Music/tune.mp3", "T2/Old phone/tune.mp3"]


def test_both_sections_of_the_clean_up_ticked_leave_the_best_photo(cl):
    # the retake is the sharpest: the first shot goes, its copy too, as each section says
    ids = _retaken(sharp=3)
    assert _listed(cl) == {"duplicates": [BACKUP], "similar": [SHOT]}
    r = _clear(cl, ids[SHOT], ids[BACKUP])
    assert r["trashed"] == 2 and r["errors"] == [] and _there(*ids) == [RETAKE]


def test_of_photos_that_were_all_ticked_the_best_one_stays(cl):
    ids = _retaken(sharp=3)                                 # that's the retake, though the first shot was there first
    r = _clear(cl, *ids.values())
    assert r["trashed"] == 2 and _there(*ids) == [RETAKE] and [e.split(": ")[0] for e in r["errors"]] == [RETAKE]


def test_an_extra_copy_goes_only_for_one_with_the_same_bytes(cl):
    ids = _retaken(sharp=3)
    # the copy that was to stay is deleted over the share. The retake is a better photo, but it's another one:
    # "Extra copies" promises that one of the very same stays
    os.unlink(_full(SHOT))
    r = _clear(cl, ids[BACKUP])
    assert r["trashed"] == 0 and _there(*ids) == [BACKUP, RETAKE] and "isn't on the disk" in r["errors"][0]


def test_the_clean_up_leaves_what_isnt_on_the_list_any_more(cl):
    from onenas import db, scanner
    a, b = _real_file("T2/Docs/deed.pdf", b"%PDF the deed"), _real_file("T2/Docs/copy/deed.pdf", b"%PDF the deed")
    assert _listed(cl) == {"duplicates": ["T2/Docs/copy/deed.pdf"]}
    # the page stays open. Meanwhile the other one is deleted over the share, and a scan has seen that: this is the only deed now
    os.unlink(_full("T2/Docs/deed.pdf"))
    with db.connect() as c:
        scanner.scan(c)
        assert not c.execute("SELECT 1 FROM items WHERE id = %s", (a,)).fetchone()
    r = _clear(cl, b)
    assert r["trashed"] == 0 and _there("T2/Docs/copy/deed.pdf") and r["errors"][0].startswith("T2/Docs/copy/deed.pdf: it isn't on this list any more")
    # or this one was edited, and the scan has seen it: no checksum yet, so nothing says it's a copy
    a, b = _real_file("T2/Docs/will.pdf", b"%PDF the will"), _real_file("T2/Docs/copy/will.pdf", b"%PDF the will")
    with open(_full("T2/Docs/copy/will.pdf"), "ab") as f:
        f.write(b" and a page more")
    with db.connect() as c:
        scanner.scan(c)
    r = _clear(cl, b)
    assert r["trashed"] == 0 and _there("T2/Docs/copy/will.pdf") and "isn't on this list any more" in r["errors"][0]


def test_old_files_go_from_the_clean_up_as_asked(cl):
    # two copies of an old installer, both ticked as old installers: that's what was asked for, and none stays
    old = [_real_file(f"T2/{d}setup.exe", b"MZ an old installer", days_old=200) for d in ("Downloads/", "Desktop/Old/")]
    listed = _listed(cl)
    assert listed["installers"] == ["T2/Desktop/Old/setup.exe", "T2/Downloads/setup.exe"] and listed["duplicates"] == ["T2/Desktop/Old/setup.exe"]
    r = _clear(cl, *old)
    assert r["trashed"] == 2 and r["errors"] == [] and _there("T2/Downloads/setup.exe", "T2/Desktop/Old/setup.exe") == []
    # an old one and a copy made this week, which is listed only as a copy: the old one goes, and the copy is all there is then
    old, new = _real_file("T2/Downloads/tool.exe", b"MZ a tool", days_old=200), _real_file("T2/Desktop/Tools/tool.exe", b"MZ a tool")
    r = _clear(cl, new, old)
    assert r["trashed"] == 1 and _there("T2/Downloads/tool.exe", "T2/Desktop/Tools/tool.exe") == ["T2/Desktop/Tools/tool.exe"]
    assert [e.split(": ")[0] for e in r["errors"]] == ["T2/Desktop/Tools/tool.exe"]


# ---------------------------------------------------------------- damaged, as the bit-rot check found
def _rot(rel):
    """Change what a file holds but neither its size nor its date, as a failing disk does, and let the bit-rot check
    find that. The number of the problem it reports."""
    from onenas import db, integrity
    st = os.stat(_full(rel))
    with open(_full(rel), "r+b") as f:
        f.write(b"\0" * (st.st_size // 2))
    os.utime(_full(rel), ns=(st.st_atime_ns, st.st_mtime_ns))
    with db.connect() as c:
        assert integrity.check_one(c, _row(rel)) == "bad"
        return c.execute("SELECT id FROM integrity_issues WHERE path = %s AND resolved IS NULL", (rel,)).fetchone()["id"]


@pytest.mark.parametrize("road", ROADS)
def test_a_damaged_file_isnt_the_copy_that_stays(cl, road):
    _real_file(KEEP, PHOTO), _real_file(GOES, PHOTO)
    problem = _rot(KEEP)
    n, said = _aside(cl, road, KEEP, GOES)
    assert _there(KEEP, GOES) == [KEEP, GOES] and _read(GOES) == PHOTO and n == 0         # the only good one is still there
    assert "bit-rot check" in said and "Status" in said                                 # and it's said why, and where to settle it
    # nor does it go as a copy of the good one: it may as well be an edit that kept its date
    n, said = _aside(cl, road, GOES, KEEP)
    assert n == 0 and "bit-rot check" in said and _there(KEEP, GOES) == [KEEP, GOES] and _trashed() == []
    # settled ("It's fine"), and the good copy put in its place: two good ones, and one can go
    assert cl.post(f"/api/integrity/{problem}/accept").json()["ok"]
    _real_file(KEEP, PHOTO)
    assert _aside(cl, road, KEEP, GOES) == (1, "") and _there(KEEP, GOES) == [KEEP]


def test_a_damaged_file_is_in_none_of_the_lists_until_its_settled(cl, monkeypatch):
    from onenas import db, memo, similar
    memo.forget()
    monkeypatch.setenv("ONENAS_MEMO", "1")              # as it runs for real: the lists are kept until something changes
    one, two, three = "T2/Safe/a.bin", "T2/Safe/deep/a.bin", "T2/Safe/deeper/down/a.bin"
    for rel in (one, two, three):
        _real_file(rel, b"three times the same")
    sets = lambda: [(sorted(f["path"] for f in g["files"]), g["copies"], g["wasted"] // g["size"]) for g in cl.get("/api/duplicates").json()["groups"]]
    pairs = lambda: [(p["a"], p["b"], p["files"]) for p in cl.get("/api/duplicates/folders").json()["pairs"]]
    assert sets() == [([one, two, three], 3, 2)] and len(pairs()) == 3 and _listed(cl) == {"duplicates": [two, three]}
    # the one with the shortest path, which the clean-up would keep, is found damaged: the others are two copies of each other
    problem = _rot(one)
    assert sets() == [([two, three], 2, 1)] and pairs() == [("T2/Safe/deep", "T2/Safe/deeper/down", 1)] and _listed(cl) == {"duplicates": [three]}
    # another one too: what's left is one of a kind
    other = _rot(two)
    assert sets() == [] and pairs() == [] and _listed(cl) == {}
    # settled: they're what they hold now, and in the lists by that
    for p in (problem, other):
        assert cl.post(f"/api/integrity/{p}/accept").json()["ok"]
    assert sets() == [([one, two], 2, 1)] and _listed(cl) == {"duplicates": [two]}

    # photos that are alike: a damaged one isn't the best of them, however sharp it was
    best, good = "T2/Trip/burst-1.jpg", "T2/Trip/burst-2.jpg"
    _real_file(best, _scene(1)), _real_file(good, _scene(1, blur=2)), _real_file("T2/Trip/burst-3.jpg", _scene(1, blur=5))
    with db.connect() as c:
        similar.compute_batch(c)
    assert _listed(cl)["similar"] == [good, "T2/Trip/burst-3.jpg"]
    _rot(best)
    assert _listed(cl)["similar"] == ["T2/Trip/burst-3.jpg"]
    assert [sorted(p["path"] for p in g["photos"]) for g in cl.get("/api/similar").json()["groups"]] == [[good, "T2/Trip/burst-3.jpg"]]


def test_of_copies_that_were_all_ticked_the_one_that_stays_is_a_good_one(cl):
    rels = ["T2/a.mp3", "T2/Music/a.mp3", "T2/Music/Mix/a.mp3"]
    ids = [_real_file(r, b"a song, three times") for r in rels]
    _rot(rels[0])
    r = _clear(cl, *ids)
    assert r["trashed"] == 1 and _there(*rels) == rels[:2]
    assert [e.split(": ")[0] for e in r["errors"]] == rels[:2] and "bit-rot check" in r["errors"][0]


def test_an_extra_copy_stays_when_the_other_is_found_damaged_after_it_was_listed(cl):
    ids = _retaken(sharp=3)
    assert _listed(cl) == {"duplicates": [BACKUP], "similar": [SHOT]}
    _rot(SHOT)                                              # while the page is open
    # it's the only good one of that shot now. The retake is a better photo, but it's another one
    r = _clear(cl, ids[BACKUP])
    assert r["trashed"] == 0 and _there(*ids) == [BACKUP, SHOT, RETAKE] and "bit-rot check" in r["errors"][0]


# ---------------------------------------------------------------- big files, whose checksum is of three places in them
@pytest.fixture()
def small_is_big(monkeypatch):
    """Over 64 MB a checksum is of the start, the middle and the end. Here that's from 1 KB up, in pieces of 64 bytes."""
    from onenas import extract
    monkeypatch.setattr(extract, "FULL_HASH_LIMIT", 1024)
    monkeypatch.setattr(extract, "CHUNK", 64)


CARD = bytes(range(256)) * 16                                                       # the image of a memory card, 4 KB of it
LATER = CARD[:600] + b"the pictures of another week" + CARD[628:]                   # and one of the same card, made a week later


@pytest.mark.parametrize("road", ROADS)
def test_big_files_that_differ_between_the_samples_are_no_copies(cl, small_is_big, road):
    _real_file(KEEP, CARD), _real_file(GOES, LATER)
    assert len(CARD) == len(LATER) and _row(KEEP)["hash"] == _row(GOES)["hash"]       # all that OneNAS knows of them is the same
    n, said = _aside(cl, road, KEEP, GOES)
    assert _there(KEEP, GOES) == [KEEP, GOES] and _read(GOES) == LATER
    assert n == 0 and "isn't the same all the way through" in said
    # two that are the same from start to end: one goes
    _real_file(GOES, CARD)
    assert _aside(cl, road, KEEP, GOES) == (1, "") and _there(KEEP, GOES) == [KEEP] and _trashed() == [GOES]


def test_each_big_copy_is_read_once_and_looked_at_again_after(cl, small_is_big, monkeypatch):
    from onenas.routes import duplicates
    rels = [f"T2/Films/{n}/film.mkv" for n in "abcd"]
    ids = [_real_file(r, CARD) for r in rels]
    read, real = [], duplicates.hashlib.file_digest

    def digest(f, how):
        read.append(os.path.relpath(f.name, _full("")))
        return real(f, how)
    monkeypatch.setattr(duplicates.hashlib, "file_digest", digest)
    r = cl.post("/api/duplicates/resolve", json={"keep_id": ids[0], "remove_ids": ids[1:]}).json()
    assert len(r["moved"]) == 3 and r["failed"] == [] and sorted(read) == rels          # not the kept one again for each

    # reading a big file takes minutes: one that was saved again meanwhile isn't moved, nor is anything for one that was
    for changes in ("b", "a"):
        ids = [_real_file(f"T2/Films/{n}/film.mkv", CARD) for n in "ab"]

        def meanwhile(f, how):
            out = real(f, how)
            if f.name == _full(f"T2/Films/{changes}/film.mkv"):
                with open(f.name, "ab") as g:
                    g.write(b"the end, cut again")
            return out
        monkeypatch.setattr(duplicates.hashlib, "file_digest", meanwhile)
        r = cl.post("/api/duplicates/resolve", json={"keep_id": ids[0], "remove_ids": [ids[1]]}).json()
        assert r["moved"] == [] and len(r["failed"]) == 1 and _there("T2/Films/a/film.mkv", "T2/Films/b/film.mkv") == ["T2/Films/a/film.mkv", "T2/Films/b/film.mkv"]


# ---------------------------------------------------------------- one file, reached in two ways
POOL, DISK = "T2/pool/beach.jpg", "T2/disk1/beach.jpg"


def _twice(*names, body=PHOTO):
    """T2/disk1 is the folder T2/pool, reached in another way: a link here, on a NAS a drive that's in twice. Each file
    in it has two rows and is there once. Their ids."""
    os.makedirs(_full("T2/pool"))
    os.symlink(_full("T2/pool"), _full("T2/disk1"))
    return {r: _real_file(r, body + n.encode()) for n in names or ("beach.jpg",) for r in (f"T2/pool/{n}", f"T2/disk1/{n}")}


def _pooled(monkeypatch):
    """As on Unraid and with mergerfs: a file in the pool and the same one on its own drive have different numbers."""
    from onenas.routes import duplicates
    real = os.stat

    class OnItsDrive:
        st_dev = -1

        def __init__(self, st):
            self._st = st

        def __getattr__(self, name):
            return getattr(self._st, name)
    monkeypatch.setattr(duplicates.os, "stat", lambda p, *a, **k: OnItsDrive(real(p, *a, **k)) if "/T2/disk1/" in str(p) else real(p, *a, **k))


def _written_down():
    from onenas import db
    with db.connect() as c:
        return [(r["from_path"], r["to_path"]) for r in c.execute("SELECT from_path, to_path FROM moves ORDER BY id")]


def _spied(monkeypatch):
    """Every move that's made, there and back."""
    from onenas import organize
    made, real = [], organize._transfer
    monkeypatch.setattr(organize, "_transfer", lambda src, *a: made.append(os.path.relpath(src, _full(""))) or real(src, *a))
    return made


@pytest.mark.parametrize("pooled", (False, True))
@pytest.mark.parametrize("road", ROADS)
def test_the_same_file_reached_in_another_way_is_no_copy(cl, monkeypatch, road, pooled):
    ids, made = _twice(), _spied(monkeypatch)
    if pooled:
        _pooled(monkeypatch)
    for keep, goes in ((POOL, DISK), (DISK, POOL)):
        n, said = _aside(cl, road, keep, goes)
        assert _there(POOL, DISK) == [POOL, DISK] and _trashed() == [], "the only one there is went to the Trash"
        assert n == 0 and "the very same file as the one that would stay" in said
    # it never left its place, nothing says it did, and nothing was left beside it
    assert made == [] and _written_down() == [] and {r: _row(r)["id"] for r in ids} == ids
    assert os.listdir(_full("T2/pool")) == ["beach.jpg"]


@pytest.mark.parametrize("road", ROADS)
def test_a_real_copy_on_another_drive_still_goes(cl, monkeypatch, road):
    _real_file(POOL, PHOTO), _real_file(DISK, PHOTO)
    _pooled(monkeypatch)
    assert _aside(cl, road, POOL, DISK) == (1, "") and _there(POOL, DISK) == [POOL] and _trashed() == [DISK]
    assert os.listdir(_full("T2/disk1")) == [] and os.listdir(_full("T2/pool")) == ["beach.jpg"]


@pytest.mark.parametrize("road", ROADS)
def test_when_the_one_that_stays_went_too_the_file_is_put_straight_back(cl, monkeypatch, road):
    from onenas.routes import duplicates
    ids, made = _twice(), _spied(monkeypatch)
    _pooled(monkeypatch)

    def full(*a, **k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(duplicates.tempfile, "NamedTemporaryFile", full)        # nothing tells beforehand that the two are one
    n, said = _aside(cl, road, POOL, DISK)
    assert _there(POOL, DISK) == [POOL, DISK] and _read(POOL) == PHOTO + b"beach.jpg"
    assert n == 0 and "put straight back" in said and made == [DISK, f"_to_delete/{DISK}"]
    assert _trashed() == [] and _written_down() == [] and {r: _row(r)["id"] for r in ids} == ids     # with its tags, albums and people


def test_after_one_such_file_the_rest_of_the_request_stays(cl, monkeypatch):
    from onenas.routes import duplicates
    names = ("a.jpg", "b.jpg", "c.jpg")
    ids, made = _twice(*names), _spied(monkeypatch)
    _pooled(monkeypatch)
    monkeypatch.setattr(duplicates, "_one_file", lambda r, kept: False)
    r = cl.post("/api/duplicates/folders/resolve", json={"keep": "T2/pool", "remove": "T2/disk1"}).json()
    assert r["moved"] == [] and [f["id"] for f in r["failed"]] == [ids[f"T2/disk1/{n}"] for n in names]
    assert len(made) == 2                                                       # there and back, for the first one alone
    assert "put straight back" in r["failed"][0]["error"] and all("left as it is" in f["error"] for f in r["failed"][1:])
    made.clear()
    r = cl.post("/api/cleanup/trash", json={"ids": [ids[f"T2/disk1/{n}"] for n in names]}).json()
    assert r["trashed"] == 0 and len(r["errors"]) == 3 and len(made) == 2
    assert _there(*ids) == list(ids) and _written_down() == []


def test_one_that_cant_be_put_back_waits_in_the_trash(cl, monkeypatch):
    from onenas import organize
    from onenas.routes import duplicates
    _twice()
    _pooled(monkeypatch)
    monkeypatch.setattr(duplicates, "_one_file", lambda r, kept: False)
    real = organize._transfer

    def one_way(src, *a):
        if src.startswith(_full("_to_delete/")):
            raise OSError(28, "No space left on device")
        return real(src, *a)
    monkeypatch.setattr(organize, "_transfer", one_way)
    r = cl.post("/api/duplicates/resolve", json={"keep_id": _row(POOL)["id"], "remove_ids": [_row(DISK)["id"]]}).json()
    assert r["moved"] == [] and "No space left on device" in r["failed"][0]["error"] and "in the Trash" in r["failed"][0]["error"]
    # it's written down like every move, so it can be put back by hand
    assert _written_down() == [(DISK, f"_to_delete/{DISK}")] and _trashed() == [DISK]
    monkeypatch.undo()
    assert cl.post("/api/trash/restore", json={"paths": [f"_to_delete/{DISK}"]}).json()["restored"] == 1
    assert _read(POOL) == PHOTO + b"beach.jpg"


@pytest.mark.parametrize("road", ROADS)
def test_why_a_copy_couldnt_be_moved_is_said_in_words(cl, monkeypatch, road):
    from onenas import organize
    _real_file(KEEP, PHOTO), _real_file(GOES, PHOTO)

    def full(src, dst, tmp):
        raise OSError(28, "No space left on device", src, None, dst)
    monkeypatch.setattr(organize, "_transfer", full)
    n, said = _aside(cl, road, KEEP, GOES)
    # the page shows this: not the number of the error, nor where the folders are inside OneNAS's container
    assert n == 0 and said.removeprefix(GOES + ": ") == "No space left on device" and _there(KEEP, GOES) == [KEEP, GOES]


def test_a_second_name_for_a_file_is_no_copy_of_it(cl):
    a, b = "T2/Downloads/film.mkv", "T2/Films/The film.mkv"
    one = _real_file(a, b"a film, there once")
    os.makedirs(_full("T2/Films"))
    os.link(_full(a), _full(b))                             # a hard link: clearing one frees nothing
    two = _real_file(b, b"a film, there once")
    r = cl.post("/api/duplicates/resolve", json={"keep_id": two, "remove_ids": [one]}).json()
    assert r["moved"] == [] and "the very same file" in r["failed"][0]["error"] and _there(a, b) == [a, b]
    assert cl.post("/api/cleanup/trash", json={"ids": [one, two]}).json()["trashed"] == 0


# ---------------------------------------------------------------- a folder that's indexed already, met again in a volume
def _nas_with(monkeypatch, tmp_path, volumes, same, *files):
    """A main folder with these volumes added to it, where the folder same[0] is the folder same[1] reached in another way."""
    from onenas import config, scanner, storage
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(storage, "configured", lambda conn: [{"name": n, "path": f"/mnt/{n}"} for n in volumes])
    monkeypatch.setattr(storage, "offline", lambda conn: [])
    for f in files:
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text("x")
    real, again, first = os.stat, str(tmp_path / same[0]), str(tmp_path / same[1])
    monkeypatch.setattr(scanner.os, "stat", lambda p, *a, **k: real(first if str(p) == again else p, *a, **k))


def _indexed(c):
    return {r["path"] for r in c.execute("SELECT path FROM items")}


def _was_indexed(c, *rels):
    for r in rels:
        c.execute("INSERT INTO items (path, name, size, mtime, hash, status) VALUES (%s, %s, 1, now(), 'x', 'done')", (r, os.path.basename(r)))
        c.execute("INSERT INTO file_events (kind, path, size) VALUES ('added', %s, 1)", (r,))


def test_a_volume_inside_another_is_indexed_once(cl, monkeypatch, tmp_path):
    from onenas import config, db, scanner, storage
    _nas_with(monkeypatch, tmp_path, ("Volume1", "Usb"), ("Volume1/usb", "Usb"), "Docs/a.txt", "Volume1/Shared/b.txt", "Volume1/usb/x.txt", "Usb/x.txt")
    once = {"Docs/a.txt", "Volume1/Shared/b.txt", "Usb/x.txt"}
    with db.connect() as c:
        _was_indexed(c, "Volume1/usb/x.txt", "Usb/x.txt")                       # as every version before this one did
        assert scanner.scan(c) == 3 and _indexed(c) == once
        # it isn't gone, so nothing says it was deleted: thousands of those would set off the alarm for it
        assert not c.execute("SELECT 1 FROM file_events WHERE kind = 'deleted' OR path LIKE 'Volume1/usb/%%'").fetchone()
        assert scanner.main_twice(c) == {"Volume1/usb"}
        assert scanner.scan(c, "Volume1") == 1 and scanner.scan(c, "Volume1/usb") == 0 and _indexed(c) == once
    assert [f["name"] for f in cl.get("/api/browse", params={"path": "Volume1"}).json()["folders"]] == ["Shared"]
    with db.connect() as c:
        # while the drive's own folder isn't indexed, the way through the other volume is the only one, and stays
        for off in ({"left out": ["Usb"]}, {"away": ["Usb"]}):
            monkeypatch.setattr(config, "EXCLUDE_FOLDERS", off.get("left out", []))
            monkeypatch.setattr(storage, "offline", lambda conn: off.get("away", []))
            assert scanner.scan(c) == 3 and "Volume1/usb/x.txt" in _indexed(c) and scanner.main_twice(c) == set()


def test_a_volume_thats_in_twice_is_indexed_under_its_first_name(cl, monkeypatch, tmp_path):
    from onenas import db, scanner
    _nas_with(monkeypatch, tmp_path, ("Usb", "Backup"), ("Backup", "Usb"), "Docs/a.txt", "Usb/Trip/x.txt", "Backup/Trip/x.txt")
    with db.connect() as c:
        _was_indexed(c, "Usb/Trip/x.txt", "Backup/Trip/x.txt")
        assert scanner.scan(c) == 2 and _indexed(c) == {"Docs/a.txt", "Usb/Trip/x.txt"}
        assert not c.execute("SELECT 1 FROM file_events WHERE kind = 'deleted'").fetchone()
        # a look at just a part of it (the inbox) doesn't bring it back
        assert scanner.scan(c, "Backup/Trip") == 0 and scanner.scan(c, "Backup") == 0 and _indexed(c) == {"Docs/a.txt", "Usb/Trip/x.txt"}
    assert [f["name"] for f in cl.get("/api/browse").json()["folders"]] == ["Docs", "Usb"]


def test_folders_of_a_drive_without_numbers_all_stay(cl, monkeypatch, tmp_path):
    """Some drivers give every folder on a drive the same number: that says nothing, least of all that a volume is inside itself."""
    from onenas import db, scanner
    _nas_with(monkeypatch, tmp_path, ("Usb",), ("Usb/Trip", "Usb"), "Usb/Trip/x.txt", "Usb/y.txt")
    with db.connect() as c:
        assert scanner.scan(c) == 2 and _indexed(c) == {"Usb/Trip/x.txt", "Usb/y.txt"} and scanner.main_twice(c) == set()


# ---------------------------------------------------------------- the clean-up goes by Duplicates' options
def _options(cl, **o):
    assert cl.put("/api/prefs", json={"dupes." + k: v for k, v in o.items()}).status_code == 200


@pytest.fixture()
def kept(monkeypatch):
    """The lists are kept until a file changes, as they are for real. An option that's changed is no file."""
    from onenas import memo
    memo.forget()
    monkeypatch.setenv("ONENAS_MEMO", "1")


ODD = ("Backups", "50% off", "100%s sure", "a_b", "Dad's", "back\\slash")


@pytest.mark.parametrize("folder", ODD)
def test_folders_that_never_count_are_left_out_of_the_clean_up(cl, kept, folder):
    backup, papers, desk = f"T2/{folder}/deed.pdf", "T2/Docs/Family papers/deed.pdf", "T2/Docs/Family papers/Old desk/deed.pdf"
    ids = {r: _real_file(r, b"%PDF the deed") for r in (backup, papers)}
    pairs = lambda: [{p["a"], p["b"]} for p in cl.get("/api/duplicates/folders").json()["pairs"]]
    assert _listed(cl) == {"duplicates": [papers]}                  # the copy with the shortest path stays, and that's the backup's
    assert pairs() == [{os.path.dirname(backup), os.path.dirname(papers)}]
    # marked as never counting, the backup is no copy to clear, and not the one for whose sake the deed goes: there's one deed
    _options(cl, exclude=[f"/T2/{folder}/"])
    assert _listed(cl) == {}
    assert pairs() == [], "Duplicates still offers to clear one of the two folders for the other"
    r = _clear(cl, *ids.values())                                   # ticked on a page that was opened before
    assert r["trashed"] == 0 and _there(*ids) == list(ids)
    assert len(r["errors"]) == 2 and all("isn't on this list any more" in e for e in r["errors"])
    # with one more beside it there's an extra copy: that one, and it goes
    ids[desk] = _real_file(desk, b"%PDF the deed")
    assert _listed(cl) == {"duplicates": [desk]} and pairs() == [{os.path.dirname(papers), os.path.dirname(desk)}]
    r = _clear(cl, ids[desk])
    assert r["trashed"] == 1 and r["errors"] == [] and _there(*ids) == [backup, papers]
    # a folder that's only called something like it does count
    near = folder.translate(str.maketrans("%_'\\", "xxxx"))
    if near != folder:
        _real_file(f"T2/{near}/deed.pdf", b"%PDF the deed")
        assert _listed(cl) == {"duplicates": [papers]}


@pytest.mark.parametrize("folder", ODD)
def test_folders_that_never_count_are_left_out_of_similar_photos(cl, kept, folder):
    # the same folders, however they're called, on Similar photos and in the clean-up's part of those
    _shot(f"T2/{folder}/1.jpg", b"\xff\xd8 one", 0, 0b1111, 300), _shot("T2/P/1.jpg", b"\xff\xd8 two", 1, 0b1110, 100)
    shown = lambda: [sorted(p["path"] for p in g["photos"]) for g in cl.get("/api/similar").json()["groups"]]
    assert shown() == [sorted([f"T2/{folder}/1.jpg", "T2/P/1.jpg"])] and _listed(cl) == {"similar": ["T2/P/1.jpg"]}
    _options(cl, exclude=[f"T2/{folder}"])
    assert shown() == [] and _listed(cl) == {}


def test_similar_photos_in_the_clean_up_are_as_strict_as_you_chose(cl, kept):
    assert cl.get("/api/cleanup").json()["by_options"] is True      # said to the iPhone app, which holds back where the plan goes by the usual ones
    look = 1 << 60
    first = _shot("T2/P/1.jpg", b"\xff\xd8 one", 0, look, 300)
    eight = _shot("T2/P/2.jpg", b"\xff\xd8 two", 1, look | 0xFF, 200)                     # 8 of the 64 bits are different
    twelve = _shot("T2/P/3.jpg", b"\xff\xd8 three", 2, look | 0xFFF << 20, 100)           # 12 are
    alike = lambda: _listed(cl).get("similar", [])
    page = lambda: sorted(p["path"] for g in cl.get("/api/similar").json()["groups"] for p in g["photos"] if p["id"] != g["best"])
    for strict, listed in (("normal", ["T2/P/2.jpg"]), ("strict", []), ("loose", ["T2/P/2.jpg", "T2/P/3.jpg"]), ("normal", ["T2/P/2.jpg"])):
        _options(cl, strict=strict)
        assert alike() == page() == listed, strict                              # the same as Similar photos shows
    # and what's ticked goes by it too
    r = _clear(cl, twelve)
    assert r["trashed"] == 0 and "isn't on this list any more" in r["errors"][0]
    _options(cl, strict="loose")
    assert _clear(cl, twelve)["trashed"] == 1
    # the best one is in a folder that never counts: then the other is one of a kind
    best = _shot("T2/Backups/2.jpg", b"\xff\xd8 two, not made smaller", 1, look | 0xFF, 900)
    assert alike() == ["T2/P/1.jpg", "T2/P/2.jpg"]
    _options(cl, exclude=["T2/Backups", "T2/P"])
    assert alike() == page() == []
    _options(cl, exclude=["T2/Backups"])
    assert alike() == page() == ["T2/P/2.jpg"]
    r = _clear(cl, first, eight, best)
    assert r["trashed"] == 1 and _there("T2/P/1.jpg", "T2/P/2.jpg", "T2/Backups/2.jpg") == ["T2/P/1.jpg", "T2/Backups/2.jpg"]


def test_what_isnt_there_for_being_a_copy_is_listed_from_those_folders_too(cl, kept):
    # they never count as copies: an old installer in one is an old installer all the same
    old = _real_file("T2/Backups/setup.exe", b"MZ an old installer", days_old=200)
    _options(cl, exclude=["T2/Backups"])
    assert _listed(cl) == {"installers": ["T2/Backups/setup.exe"]}
    assert _clear(cl, old)["trashed"] == 1 and _trashed() == ["T2/Backups/setup.exe"]


# ---------------------------------------------------------------- the clean-up: what's listed for what it is goes as asked
OLD, LIKE_IT = "T2/Downloads/setup.iso", "T2/Downloads/Old ones/setup.iso"


@pytest.mark.parametrize("like_it", ("gone since", "damaged", "there, and the old one is damaged", "a second name for it", "big, and different in the middle"))
def test_an_old_installer_goes_whatever_the_one_like_it_is(cl, small_is_big, monkeypatch, like_it):
    from onenas.routes import duplicates
    old = _real_file(OLD, CARD, days_old=200)
    if like_it == "a second name for it":
        os.makedirs(os.path.dirname(_full(LIKE_IT)))
        os.link(_full(OLD), _full(LIKE_IT))
    _real_file(LIKE_IT, LATER if like_it.startswith("big") else CARD, days_old=200)
    if like_it == "gone since":
        os.unlink(_full(LIKE_IT))
    elif "damaged" in like_it:
        _rot(LIKE_IT if like_it == "damaged" else OLD)
    # it's on the list for its age alone: the other one is the extra copy, if either is
    assert OLD in _listed(cl)["installers"] and OLD not in _listed(cl).get("duplicates", [])
    read, real = [], duplicates.hashlib.file_digest
    monkeypatch.setattr(duplicates.hashlib, "file_digest", lambda f, how: read.append(f.name) or real(f, how))
    r = _clear(cl, old)
    assert r == {"trashed": 1, "bytes": len(CARD), "errors": []} and _trashed() == [OLD] and not _there(OLD)
    assert read == []                                       # nor is a film of 5 GB read from start to end for that
    assert _there(LIKE_IT) or like_it == "gone since"


@pytest.mark.parametrize("like_it", ("gone since", "edited since", "big, and different in the middle"))
def test_an_old_file_thats_an_extra_copy_too_goes_only_for_a_good_one(cl, small_is_big, like_it):
    copy = _real_file(LIKE_IT, CARD, days_old=200)
    _real_file(OLD, LATER if like_it.startswith("big") else CARD)
    # it's listed twice, for its age and as a copy, and nothing tells which of the two it was ticked for: the careful one counts
    assert _listed(cl) == {"installers": [LIKE_IT], "duplicates": [LIKE_IT]}
    if like_it == "gone since":
        os.unlink(_full(OLD))
    elif like_it == "edited since":
        with open(_full(OLD), "ab") as f:
            f.write(b"another one")
    r = _clear(cl, copy)
    assert r["trashed"] == 0 and _there(LIKE_IT) and _trashed() == [] and len(r["errors"]) == 1 and "the one that would stay" in r["errors"][0]


def test_leftover_files_go_as_asked_though_most_are_the_same(cl, monkeypatch):
    from onenas.routes import duplicates
    # a Mac leaves one in every folder it looks into: each is a leftover file, and all but one are extra copies as well
    rels = [f"T2/{d}.DS_Store" for d in ("", "Photos/", "Photos/Trip/", "Photos/Trip/Day 1/")]
    ids = [_real_file(r, b"\0\0\0\1Bud1") for r in rels]
    assert _listed(cl) == {"junk": sorted(rels), "duplicates": rels[1:]}
    os.unlink(_full(rels[0]))                               # the one that isn't ticked is gone since
    looked = []
    monkeypatch.setattr(duplicates, "_opens", lambda k: looked.append(k["path"]) or True)
    r = _clear(cl, *ids[1:])
    assert r["trashed"] == 3 and r["errors"] == [] and _trashed() == sorted(rels[1:])
    assert looked == []                                     # there can be tens of thousands: not each is held against all the others


@pytest.mark.parametrize("told_by", ("its numbers", "a file beside it", "the look after the move"))
def test_an_old_file_reached_in_two_ways_goes_when_both_are_ticked(cl, monkeypatch, told_by):
    from onenas.routes import duplicates
    pool, disk = "T2/pool/setup.iso", "T2/disk1/setup.iso"
    ids = _twice("setup.iso")
    for r in ids:
        _real_file(r, b"an old disk image, there once", days_old=200)
    if told_by != "its numbers":
        _pooled(monkeypatch)
    if told_by == "the look after the move":
        monkeypatch.setattr(duplicates, "_one_file", lambda r, kept: False)
    # two old files on the list, and one is ticked. It would be gone from the other place as well, and nobody asked for that
    assert _listed(cl) == {"installers": sorted([pool, disk]), "duplicates": [disk]}
    for never in ([], ["T2/disk1"], ["T2/pool"]):           # nor when one of the two is in a folder that never counts
        _options(cl, exclude=never)
        for one in (pool, disk):
            r = _clear(cl, ids[one])
            assert _there(pool, disk) == [pool, disk] and _trashed() == [], "the only one there is went to the Trash"
            assert r["trashed"] == 0 and "one file" in r["errors"][0] if told_by == "the look after the move" else "the very same file" in r["errors"][0]
    # both are: then it's what was asked for
    r = _clear(cl, *ids.values())
    assert r["trashed"] == 1 and _there(pool, disk) == [] and len(_trashed()) == 1 and "no longer exists" in r["errors"][0]


# ---------------------------------------------------------------- a damaged file that was put right, and then settled
@pytest.mark.parametrize("date", ("kept", "new", "new, and not scanned yet"))
def test_a_file_put_right_and_then_settled_isnt_taken_for_the_damaged_one(cl, date):
    from onenas import db, extract, scanner
    backup = "T2/Every night/beach.jpg"
    _real_file(KEEP, PHOTO)
    before, right = os.stat(_full(KEEP)), _row(KEEP)["hash"]
    problem = _rot(KEEP)
    _real_file(backup, _read(KEEP))                         # last night's backup has the damaged one, and is indexed as what it is
    # OneNAS kept no good copy, so its owner puts one back from a backup of his own, as Status tells him to
    with open(_full(KEEP), "wb") as f:
        f.write(PHOTO)
    os.utime(_full(KEEP), ns=(before.st_atime_ns, before.st_mtime_ns + (0 if date == "kept" else 60 * 10**9)))
    with db.connect() as c:
        if date != "new, and not scanned yet":
            scanner.scan(c)
        if _row(KEEP)["status"] == "new":                   # saved anew: the worker reads it again
            c.execute("UPDATE items SET hash = %s, status = 'done' WHERE path = %s", (extract.file_hash(_full(KEEP), len(PHOTO)), KEEP))
    # and then says there that it's fine. What it holds now counts, not what the check once found in it
    assert cl.post(f"/api/integrity/{problem}/accept").json()["ok"] and cl.get("/api/integrity").json()["issues"] == []
    listed = [f["path"] for g in cl.get("/api/duplicates").json()["groups"] for f in g["files"]]
    n, said = _aside(cl, "duplicates", backup, KEEP)
    assert _there(KEEP) and _read(KEEP) == PHOTO, "the only good one went to the Trash as a copy of the damaged one"
    assert n == 0 and "not a copy" in said and listed == [] and _row(KEEP)["hash"] == right


@pytest.mark.parametrize("how", ("accept", "restore"))
def test_the_lists_notice_at_once_that_a_file_was_settled(cl, monkeypatch, how):
    from onenas import db, memo, versions
    memo.forget()
    monkeypatch.setenv("ONENAS_MEMO", "1")                  # as it runs for real: the lists are kept until a file's row changes
    one, two = "T2/Papers/deed.pdf", "T2/Papers/copy/deed.pdf"
    _real_file(one, PHOTO), _real_file(two, PHOTO)
    before = os.stat(_full(one))
    with db.connect() as c:
        assert versions.save_current(c, _row(one))          # an earlier version, for "Put back the good copy"
    problem = _rot(one)
    assert _listed(cl) == {}
    if how == "accept":                                     # put right by hand: it holds what its row says, and that's no change
        with open(_full(one), "wb") as f:
            f.write(PHOTO)
        os.utime(_full(one), ns=(before.st_atime_ns, before.st_mtime_ns))
    else:                                                   # the page is looked at just when the file is back and the rest isn't done
        real = versions.restore_version
        monkeypatch.setattr(versions, "restore_version", lambda *a: [real(*a), _listed(cl)][0])
    assert cl.post(f"/api/integrity/{problem}/{how}").json()["ok"] and _read(one) == PHOTO
    assert _listed(cl) == {"duplicates": [two]}


def test_a_photo_thats_settled_doesnt_count_by_what_it_used_to_look_like(cl):
    from onenas import db, similar
    best, other = "T2/Trip/burst-1.jpg", "T2/Trip/burst-2.jpg"
    _real_file(best, _scene(1)), _real_file(other, _scene(1, blur=2))
    with db.connect() as c:
        similar.compute_batch(c)
        assert _listed(cl)["similar"] == [other]
        problem = _rot(best)                                # half of it is gone: it was the sharpest of the two, and isn't any more
        assert cl.post(f"/api/integrity/{problem}/accept").json()["ok"]
        assert _listed(cl) == {}, "the good photo is on the list, for the sake of the damaged one"
        similar.compute_batch(c)
        assert _listed(cl) == {} and _row(other)["phash"]


def test_a_file_that_cant_be_read_when_its_settled_goes_by_what_was_found(cl, monkeypatch):
    from onenas import db, integrity
    _real_file(KEEP, PHOTO)
    problem = _rot(KEEP)
    with db.connect() as c:
        found = c.execute("SELECT found FROM integrity_issues WHERE id = %s", (problem,)).fetchone()["found"]
    monkeypatch.setattr(integrity.extract, "file_hash", lambda *a: (_ for _ in ()).throw(OSError(5, "Input/output error")))
    assert cl.post(f"/api/integrity/{problem}/accept").json()["ok"] and _row(KEEP)["hash"] == found


# ---------------------------------------------------------------- a volume that's locked, or away, and a folder met again
def test_a_volume_thats_away_keeps_its_files_where_folders_have_no_numbers(cl, monkeypatch, tmp_path):
    """The main folder on a drive whose driver gives every folder one number: the empty folder an unplugged volume leaves
    there looks like the main folder itself. Its files are to wait in the index until it's back."""
    from onenas import db, scanner, storage
    _nas_with(monkeypatch, tmp_path, ("Usb",), ("Usb", ""), "Docs/a.txt")
    (tmp_path / "Usb").mkdir()
    monkeypatch.setattr(storage, "offline", lambda conn: ["Usb"])
    with db.connect() as c:
        _was_indexed(c, "Usb/Trip/x.txt")
        assert scanner.scan(c) == 1 and _indexed(c) == {"Docs/a.txt", "Usb/Trip/x.txt"}, "its files are forgotten, with their tags and albums"
        assert scanner.main_twice(c) == set()
    assert [f["name"] for f in cl.get("/api/browse").json()["folders"]] == ["Docs", "Usb"]


@pytest.mark.parametrize("again", ("Volume1/usb", "Backup"))
def test_a_locked_volume_is_locked_in_its_place_and_by_its_other_road(cl, monkeypatch, tmp_path, again):
    from conftest import TEST_PASSWORD
    from onenas import db, scanner
    _nas_with(monkeypatch, tmp_path, ("Volume1", "Usb", "Backup"), (again, "Usb"), "Volume1/b.txt", "Usb/Taxes/x.txt", f"{again}/Taxes/x.txt")
    shown = lambda: {f["name"]: f["locked"] for f in cl.get("/api/browse").json()["folders"] if f["name"] == "Usb" or f["name"] == again}
    with db.connect() as c:
        assert scanner.scan(c) == 2 and _indexed(c) == {"Volume1/b.txt", "Usb/Taxes/x.txt"} and scanner.main_twice(c) == {again}
        assert shown() == {"Usb": False}
        assert cl.post("/api/locked", json={"path": "Usb"}).json()["forgot"] == 1
        for _ in range(2):                                  # not at the next scan, and not at the one after it
            assert scanner.scan(c) == 1 and _indexed(c) == {"Volume1/b.txt"}, "what was locked away is in the index again"
            assert shown() == {"Usb": True} and scanner.main_twice(c) == {again}
        assert scanner.scan(c, again) == 0 and scanner.scan(c, f"{again}/Taxes") == 0 and _indexed(c) == {"Volume1/b.txt"}
        # not locked any more: all as it was
        assert cl.post("/api/locked/remove", json={"path": "Usb", "password": TEST_PASSWORD}).status_code == 200
        assert scanner.scan(c) == 2 and _indexed(c) == {"Volume1/b.txt", "Usb/Taxes/x.txt"} and scanner.main_twice(c) == {again}


def test_what_was_indexed_by_the_other_road_to_a_locked_volume_isnt_forgotten(cl, monkeypatch, tmp_path):
    from onenas import db, scanner
    _nas_with(monkeypatch, tmp_path, ("Volume1", "Usb"), ("Volume1/usb", "Usb"), "Usb/x.txt", "Volume1/usb/x.txt")
    with db.connect() as c:
        # locked before OneNAS noticed that the two are one: what it knows of the files (tags, albums) hangs on this road alone.
        # The road is shut now, so the scan meets no file, and what's known stays for the owner (test_fixes_y12.py)
        _was_indexed(c, "Volume1/usb/x.txt")
        assert cl.post("/api/locked", json={"path": "Usb"}).status_code == 200
        before = _row("Volume1/usb/x.txt")["id"]
        assert scanner.scan(c) == 0 and _indexed(c) == {"Volume1/usb/x.txt"} and _row("Volume1/usb/x.txt")["id"] == before
