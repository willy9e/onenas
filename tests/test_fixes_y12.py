"""What a scan forgets and what it reads again: folders that can't be listed, a main folder that comes up empty,
a folder locked while a scan runs, a picture saved over, the recycle bins of other NASes, a locked drive's other
road, and a folder of one's own that has one of OneNAS's names."""
import errno
import json
import os
import shutil
import time

import pytest

from conftest import client, reset_db
from test_round18 import _fake_faces, _vec


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    reset_db()
    t = client(addons=())
    from onenas import config, memo
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    memo.forget()
    yield t
    memo.forget()


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _write(rel, body=b"x"):
    os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
    with open(_full(rel), "wb") as f:
        f.write(body)


def _file(rel, body=b"x", **cols):
    """A file on disk and in the index, read already, with whatever else is known about it. Its id."""
    from onenas import db, scanner
    _write(rel, body)
    with db.connect() as c:
        i = scanner.index_one(c, rel)
        c.execute("UPDATE items SET status = 'done', seen_at = now() - interval '1 minute' WHERE id = %s", (i,))
        for k, v in cols.items():
            c.execute(f"UPDATE items SET {k} = %s WHERE id = %s", (v, i))
    return i


def _rows(sql, *a):
    from onenas import db
    with db.connect() as c:
        return c.execute(sql, a).fetchall()


def _scan(sub=None):
    from onenas import db, scanner
    with db.connect() as c:
        return scanner.scan(c, sub)


def _known():
    """What the index holds: each path with its number and tags."""
    return {r["path"]: (r["id"], r["tags"]) for r in _rows("SELECT id, path, tags FROM items")}


def _gone():
    """What "What changed" was told is gone."""
    return sorted(r["path"] for r in _rows("SELECT path FROM file_events WHERE kind = 'deleted'"))


def _not_read(cl):
    """What Status names as not read at the last scan."""
    return {e["path"]: e["error"] for e in cl.get("/api/stats").json()["errors"]}


# ---------------------------------------------------------------- a folder that can't be listed
def _refusing(monkeypatch, rel, error):
    """Listing this folder fails with `error`, as a disk or a share that doesn't answer does it."""
    real, bad = os.scandir, _full(rel)

    def scandir(path="."):
        if path == bad:
            raise OSError(error, os.strerror(error), bad)
        return real(path)
    monkeypatch.setattr(os, "scandir", scandir)


def test_a_folder_that_cant_be_listed_for_one_scan_keeps_what_is_known_of_it(cl, monkeypatch):
    """The scan passed over it without a word and took every file in it for deleted: tags, albums and people went,
    and the files came back bare at the next scan."""
    a = _file("Docs/Private/a.txt", tags=["keep"])
    deep = _file("Docs/Private/2024/b.txt", tags=["deep"])
    c = _file("Docs/c.txt")
    lost = _file("Docs/Old/really-deleted.txt")
    _scan()                                                     # What changed starts counting after a first scan
    before = _known()
    os.remove(_full("Docs/Old/really-deleted.txt"))             # the test's own file: this one is gone, and that's still noticed
    with monkeypatch.context() as m:
        _refusing(m, "Docs/Private", errno.EIO)
        assert _scan() == 1
    assert _known() == {p: v for p, v in before.items() if p != "Docs/Old/really-deleted.txt"}
    assert _gone() == ["Docs/Old/really-deleted.txt"]
    # Status says which folder it was, and that nothing was forgotten for it
    said = _not_read(cl)
    assert list(said) == ["Docs/Private"] and "Input/output error" in said["Docs/Private"] and "kept" in said["Docs/Private"]
    assert _scan() == 3 and _known()["Docs/Private/a.txt"] == (a, ["keep"]) and _known()["Docs/Private/2024/b.txt"] == (deep, ["deep"])
    assert _known()["Docs/c.txt"][0] == c and lost not in [v[0] for v in _known().values()]
    assert _not_read(cl) == {} and _gone() == ["Docs/Old/really-deleted.txt"]


def test_a_folder_shut_by_its_rights_keeps_what_is_known_of_it(cl):
    a = _file("Docs/Private/a.txt", tags=["keep"])
    b = _file("Docs/b.txt")
    _scan()
    os.chmod(_full("Docs/Private"), 0)
    try:
        if os.access(_full("Docs/Private"), os.R_OK):
            pytest.skip("running as a user no folder is shut to")
        assert _scan() == 1
        said = _not_read(cl)
    finally:
        os.chmod(_full("Docs/Private"), 0o755)
    assert _known() == {"Docs/Private/a.txt": (a, ["keep"]), "Docs/b.txt": (b, [])} and _gone() == []
    assert "Permission denied" in said["Docs/Private"]
    assert _scan() == 2 and _known()["Docs/Private/a.txt"] == (a, ["keep"]) and _not_read(cl) == {}


def test_a_folder_deleted_while_the_scan_walks_is_gone_as_ever(cl, monkeypatch):
    """It isn't there any more: that's no folder that couldn't be read."""
    _file("Docs/Gone/a.txt")
    b = _file("Docs/b.txt")
    _scan()
    real, going = os.scandir, _full("Docs/Gone")

    def scandir(path="."):
        if path == going:
            shutil.rmtree(going)                                # the test's own folder, deleted just as the walk comes to it
        return real(path)
    monkeypatch.setattr(os, "scandir", scandir)
    assert _scan() == 1
    assert _known() == {"Docs/b.txt": (b, [])} and _gone() == ["Docs/Gone/a.txt"] and _not_read(cl) == {}


def test_a_look_at_one_folder_keeps_what_it_couldnt_read_too(cl, monkeypatch):
    a = _file("Scans/2024/a.pdf", tags=["keep"])
    _file("Scans/old.pdf")
    other = _file("Docs/Shut/c.txt")
    _scan()
    os.remove(_full("Scans/old.pdf"))
    with monkeypatch.context() as m:
        _refusing(m, "Scans/2024", errno.ESTALE)
        assert _scan("Scans") == 0
    assert _known() == {"Scans/2024/a.pdf": (a, ["keep"]), "Docs/Shut/c.txt": (other, [])} and _gone() == ["Scans/old.pdf"]
    assert list(_not_read(cl)) == ["Scans/2024"]
    # the next full scan can't read another folder, and that one is named then
    _refusing(monkeypatch, "Docs/Shut", errno.EIO)
    assert _scan() == 1 and list(_not_read(cl)) == ["Docs/Shut"] and len(_known()) == 2


def test_a_file_that_cant_be_looked_at_is_kept(cl, monkeypatch):
    """Not only folders: a file the disk gives an error for used to be passed over like one that isn't there."""
    from onenas import scanner
    a = _file("Docs/a.txt", tags=["keep"])
    b = _file("Docs/b.txt")
    _scan()
    real, bad = os.stat, _full("Docs/a.txt")

    def stat(path, *args, **kw):
        if path == bad:
            raise OSError(errno.EIO, os.strerror(errno.EIO), bad)
        return real(path, *args, **kw)
    monkeypatch.setattr(scanner.os, "stat", stat)
    assert _scan() == 1 and _known() == {"Docs/a.txt": (a, ["keep"]), "Docs/b.txt": (b, [])} and _gone() == []
    assert list(_not_read(cl)) == ["Docs/a.txt"]


class _Entry:
    """A folder's entry that can't say whether it's a folder: what a disk without that in its listings gives when it's asked and fails."""
    def __init__(self, entry, bad):
        self.entry, self.bad, self.name, self.path = entry, bad, entry.name, entry.path

    def is_dir(self, **kw):
        if self.bad:
            raise OSError(errno.EIO, os.strerror(errno.EIO), self.path)
        return self.entry.is_dir(**kw)

    def is_symlink(self):
        return self.entry.is_symlink()


class _Listing:
    def __init__(self, listing, bad):
        self.listing, self.bad = listing, bad

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.listing.close()

    def __iter__(self):
        return self

    def __next__(self):
        e = next(self.listing)
        return _Entry(e, e.path == self.bad)


def test_a_folder_the_walk_took_for_a_file_is_kept(cl, monkeypatch):
    a = _file("Docs/Odd/a.txt", tags=["keep"])
    b = _file("Docs/b.txt")
    _scan()
    real = os.scandir
    monkeypatch.setattr(os, "scandir", lambda path=".": _Listing(real(path), _full("Docs/Odd")))
    assert _scan() == 1 and _known() == {"Docs/Odd/a.txt": (a, ["keep"]), "Docs/b.txt": (b, [])} and _gone() == []
    assert list(_not_read(cl)) == ["Docs/Odd"]


def test_status_says_how_many_couldnt_be_read_at_the_last_scan(cl):
    """Twenty are named and the others counted. When the same twenty were named again, the number of the others stayed what it
    was before: "480 more" of a disk that did better since."""
    from onenas import db, scanner

    def more(n, sub=None):
        with db.connect() as c:
            scanner.note_unread(c, {f"Docs/{i:03d}": "Input/output error" for i in range(n)}, sub)
        return list(_not_read(cl))[20:]
    assert more(500) == ["480 more folders or files"] and more(25) == ["5 more folders or files"]
    assert more(0, "Scans") == ["5 more folders or files"]          # a look at the inbox says nothing about those
    assert more(20) == [] and more(0) == [] and _not_read(cl) == {}


def test_a_folder_whose_name_isnt_text_doesnt_take_status_down(cl):
    """On a NAS a name can be any bytes: a folder an old computer called "café" is one that isn't valid UTF-8. Shut to
    OneNAS, it was written down as it is, and Status and the numbers in the menu didn't come any more."""
    from onenas import db, scanner
    _file("Docs/a.txt")
    with db.connect() as c:
        scanner.note_unread(c, {"Docs/caf\udce9": "Permission denied"})
        assert c.execute(f"SELECT path FROM items WHERE true{scanner.reachable_sql(c)}").fetchall() == [{"path": "Docs/a.txt"}]
    assert "Permission denied" in _not_read(cl)["Docs/caf?"]


# ---------------------------------------------------------------- a main folder that comes up empty
MANY = 24               # more than a main folder may hold for OneNAS to take its emptiness as somebody's doing


def _library(n=MANY, folder="Docs"):
    """A main folder with this many files that OneNAS knows, tagged by hand."""
    for i in range(n):
        _file(f"{folder}/f{i:02d}.txt", f"file {i}".encode(), tags=["tax", "2025"])
    _scan()
    return _known()


def _hold():
    from onenas import changes, db
    with db.connect() as c:
        return changes.held(c)


def _not_mounted(m, tmp_path, there=True):
    """What a share that isn't unlocked yet, or a drive that isn't mounted, looks like from inside: an empty folder
    where the main folder was (or none at all)."""
    from onenas import config
    empty = str(tmp_path.parent / (tmp_path.name + "-not-mounted"))
    if there:
        os.makedirs(empty, exist_ok=True)
    m.setattr(config, "DATA_ROOT", empty)
    return empty


@pytest.mark.parametrize("there", (True, False))
def test_a_main_folder_that_comes_up_empty_costs_nothing(cl, tmp_path, monkeypatch, there):
    """One scan in that state forgot every file OneNAS knew, with tags, albums, people and earlier versions; the hold for
    "a lot changed at once" came after the forgetting."""
    before = _library()
    with monkeypatch.context() as m:
        _not_mounted(m, tmp_path, there)
        for _ in range(2):                                  # not at the next scan, and not at the one after it
            assert _scan() == 0 and _known() == before and _gone() == []
        # the owner is told, where a hold is told: on Home and on What changed, with the way on
        h = _hold()
        assert h and h["by"] == "main" and "came up empty" in h["text"] and f"{MANY} files" in h["text"] and "forgotten" in h["text"]
        assert cl.get("/api/config").json()["hold"] is True and cl.get("/api/changes").json()["hold"]["text"] == h["text"]
        from onenas import changes
        assert "main folder came up empty" in changes.waits(h)
    # it's unlocked: everything is as it was, and nobody had to say anything
    assert _scan() == MANY and _known() == before and _gone() == [] and _hold() is None
    assert cl.get("/api/config").json()["hold"] is False


def test_an_emptied_main_folder_is_forgotten_once_the_owner_has_said_so(cl, monkeypatch):
    """It may really have been emptied: then the owner carries on from the hold, and the next scan takes it as it is."""
    before = _library()
    shutil.rmtree(_full("Docs"))                            # the test's own files
    assert _scan() == 0 and _known() == before and _hold()["by"] == "main"
    assert cl.post("/api/changes/hold", json={"on": False}).json() == {"hold": None}
    assert _scan() == 0 and _known() == {} and _gone() == sorted(before)
    # What changed lists them, and the owner isn't asked a second time whether a lot that disappeared was their doing
    from onenas import changes, config, db
    monkeypatch.setattr(config, "MASS_CHANGE", 5)
    with db.connect() as c:
        assert changes.watch(c) is None
    assert cl.get("/api/changes", params={"kind": "deleted"}).json()["total"] == MANY
    assert _scan() == 0 and _hold() is None                 # and nothing more is asked


def test_another_hold_taken_off_says_nothing_about_an_empty_main_folder(cl, tmp_path, monkeypatch):
    """The owner's word is the one given to this question: a hold that was there for something else, and is taken off
    while the main folder is away, isn't it."""
    before = _library()
    assert cl.post("/api/changes/hold", json={"on": True}).json()["hold"]["by"] == "owner"
    with monkeypatch.context() as m:
        _not_mounted(m, tmp_path)
        assert _scan() == 0 and _known() == before and _hold()["by"] == "owner"
        assert cl.post("/api/changes/hold", json={"on": False}).json() == {"hold": None}
        assert _scan() == 0 and _known() == before and _hold()["by"] == "main"         # asked now
        assert cl.post("/api/changes/hold", json={"on": False}).json() == {"hold": None}
        assert _scan() == 0 and _known() == {}


def test_an_added_drive_is_read_as_ever_while_the_main_folder_is_away(cl, tmp_path, monkeypatch):
    from onenas import storage
    monkeypatch.setattr(storage, "configured", lambda conn: [{"name": "Usb", "path": "/mnt/Usb"}])
    monkeypatch.setattr(storage, "offline", lambda conn: [])
    x, y = _file("Usb/x.txt", tags=["keep"]), _file("Usb/y.txt")
    before = _library()
    with monkeypatch.context() as m:
        empty = _not_mounted(m, tmp_path)
        os.makedirs(os.path.join(empty, "Usb"))             # the drive is there, where it always is
        with open(os.path.join(empty, "Usb/x.txt"), "wb") as f:
            f.write(b"x")
        os.makedirs(os.path.join(empty, "Scans"))           # and the inbox, which OneNAS makes anew wherever it's missing
        assert _scan() == 1
        assert _known() == {p: v for p, v in before.items() if p != "Usb/y.txt"} and _gone() == ["Usb/y.txt"]
        assert _known()["Usb/x.txt"] == (x, ["keep"]) and y and _hold()["by"] == "main"


def test_a_main_folder_with_little_in_it_may_be_emptied_by_hand(cl):
    """A new NAS with nothing on it asks nothing, and neither does one whose inbox was cleared out over the network."""
    assert _scan() == 0 and _hold() is None
    before = _library(5, "Scans")
    shutil.rmtree(_full("Scans"))                           # the test's own files
    assert _scan() == 0 and _known() == {} and _gone() == sorted(before) and _hold() is None


def test_a_look_at_one_folder_forgets_nothing_while_the_main_folder_is_away(cl, tmp_path, monkeypatch):
    """The inbox is looked at by itself whenever something arrives in it. What arrives while the main folder is away
    lands in the empty folder underneath, and all that was known of the inbox looked deleted beside it."""
    for i in range(3):
        _file(f"Scans/old{i}.pdf", tags=["keep"])
    before = _library()
    with monkeypatch.context() as m:
        empty = _not_mounted(m, tmp_path)
        assert _scan() == 0 and _known() == before
        os.makedirs(os.path.join(empty, "Scans"))
        with open(os.path.join(empty, "Scans/new.pdf"), "wb") as f:
            f.write(b"a scan that arrived meanwhile")
        assert _scan("Scans") == 1
        assert {p: v for p, v in _known().items() if p != "Scans/new.pdf"} == before and _gone() == []


def test_what_arrives_while_the_main_folder_is_away_doesnt_make_it_be_there(cl, tmp_path, monkeypatch):
    """A phone's photos, a scan or a mail's attachment land in the empty folder underneath. With one file met, the
    next scan took the main folder for there again, and forgot all that was known of it."""
    before = _library()
    with monkeypatch.context() as m:
        empty = _not_mounted(m, tmp_path)
        assert _scan() == 0 and _hold()["by"] == "main"
        os.makedirs(os.path.join(empty, "Phone"))
        with open(os.path.join(empty, "Phone/IMG_1.jpg"), "wb") as f:
            f.write(b"a photo sent meanwhile")
        for _ in range(2):
            assert _scan() == 1 and {p: v for p, v in _known().items() if p != "Phone/IMG_1.jpg"} == before
            assert _gone() == [] and _hold()["by"] == "main"
    # back: the files from before are met again, and that's what lifts it
    assert _scan() == MANY and {p: v for p, v in _known().items()} == before and _hold() is None
    assert _gone() == ["Phone/IMG_1.jpg"]                   # it's under the main folder now, where OneNAS can't see it


def _lands(empty, rel, body=b"x"):
    """Something arrives while the main folder is away: in the empty folder underneath."""
    os.makedirs(os.path.dirname(os.path.join(empty, rel)), exist_ok=True)
    with open(os.path.join(empty, rel), "wb") as f:
        f.write(body)


def _long_known():
    """OneNAS has known these files since yesterday."""
    _rows("UPDATE items SET added_at = now() - interval '1 day' RETURNING id")


def _but(rel):
    return {p: v for p, v in _known().items() if p != rel}


def test_whats_left_underneath_doesnt_make_the_main_folder_be_there_the_next_time(cl, tmp_path, monkeypatch):
    """What was sent to the empty folder underneath stays in it, out of sight, when the main folder is back. After the next
    restart without the share unlocked those few files were met, OneNAS took the main folder for there, and forgot all
    that it knows of it."""
    before = _library(200)
    with monkeypatch.context() as m:
        empty = _not_mounted(m, tmp_path)
        assert _scan() == 0 and _hold()["by"] == "main"
        _lands(empty, "Phone/IMG_1.jpg")
        assert _scan() == 1
    assert _scan() == 200 and _known() == before and _hold() is None
    with monkeypatch.context() as m:
        _not_mounted(m, tmp_path)
        for _ in range(2):
            assert _scan() == 1 and _but("Phone/IMG_1.jpg") == before
        h = _hold()
        assert h["by"] == "main" and "nearly empty" in h["text"] and "was 1 file in it, and 200 that OneNAS knows weren't there" in h["text"]
    assert _scan() == 200 and _known() == before and _hold() is None


def test_a_folder_renamed_over_the_network_is_no_empty_main_folder(cl):
    """Every file has another path then, but as many as are missing are there, and nobody is asked anything. Not either when
    OneNAS starts just then, and its first look finds none of the files it knows."""
    from onenas import db, scanner
    before = _library(200)
    _long_known()
    os.rename(_full("Docs"), _full("Papers"))
    with db.connect() as c:
        scanner.look_first(c)
    assert _hold()["by"] == "main"                          # an off-site copy that's due doesn't wait for the scan to end
    assert _scan() == 200 and set(_known()) == {p.replace("Docs", "Papers") for p in before} and _hold() is None
    with db.connect() as c:
        assert scanner.main_away(c) is None


def test_a_small_folder_cleared_out_but_for_a_file_asks_nothing(cl):
    _library()
    for i in range(1, MANY):
        os.unlink(_full(f"Docs/f{i:02d}.txt"))              # the test's own files
    assert _scan() == 1 and list(_known()) == ["Docs/f00.txt"] and _hold() is None


def test_a_look_at_the_inbox_before_the_first_scan_forgets_nothing_either(cl, tmp_path, monkeypatch):
    """Right after a restart, while the first scan is still busy with a big drive, nothing has said yet that the main folder
    isn't there."""
    for i in range(3):
        _file(f"Scans/old{i}.pdf", tags=["keep"])
    before = _library()
    _long_known()
    with monkeypatch.context() as m:
        _lands(_not_mounted(m, tmp_path), "Scans/new.pdf")
        assert _scan("Scans") == 1 and _but("Scans/new.pdf") == before and _gone() == []
    # it's there: what was taken out of the inbox by hand is forgotten with a look at the inbox, as ever
    os.unlink(_full("Scans/old0.pdf"))
    assert _scan("Scans") == 2 and "Scans/old0.pdf" not in _known()


def test_the_alert_about_the_main_folder_comes_once_and_from_a_scan(cl, tmp_path, monkeypatch):
    """The look at the start only puts things on hold: it may be wrong, and nobody is to be woken for that."""
    from onenas import config, db, notify, scanner
    sent = []
    monkeypatch.setattr(notify, "enabled", lambda: True)
    monkeypatch.setattr(notify, "send", lambda title, *a: sent.append(title))
    monkeypatch.setattr(config, "NOTIFY_EVENTS", ["disk"])
    before = _library()
    _long_known()
    with monkeypatch.context() as m:
        _not_mounted(m, tmp_path)
        with db.connect() as c:
            scanner.look_first(c)
        assert sent == [] and _hold()["by"] == "main"
        for _ in range(2):
            assert _scan() == 0 and _known() == before and sent == ["The main folder looks empty"]
    assert _scan() == MANY and _hold() is None


def _all_jobs(monkeypatch):
    """Every job that opens files and writes down what it found, with something for each to find: an explicit picture with
    Anna in it and words on it, a recording, a film with its own description beside it. Tells how many files each did."""
    import inspect

    from onenas import config, db, extract, faces, library, media_text, photo_text, pictures, sensitive, similar, worker
    assert inspect.getsource(worker.main).index("scanner.look_first(conn)") < inspect.getsource(worker.main).index("threading.Thread(")
    _judging(monkeypatch)
    _looking(monkeypatch)
    _fake_faces(monkeypatch, {"p.jpg": [_vec(1)]})
    monkeypatch.setattr(faces, "_open", lambda p: os.path.basename(p) if os.path.exists(p) else None)
    monkeypatch.setattr(photo_text, "read", lambda p: "a sign that says beach")
    monkeypatch.setattr(similar, "fingerprint", lambda p: (5, 1.0, 100) if os.path.exists(p) else None)
    monkeypatch.setattr(config, "PICTURE_SEARCH", True)
    for name, does in (("ready", lambda: True), ("chip_setup", lambda c: None), ("image_vectors", lambda ims: [[1.0] + [0.0] * 511 for _ in ims]),
                       ("_picture", lambda r: "a picture" if os.path.exists(_full(r["path"])) else None)):
        monkeypatch.setattr(pictures, name, does)
    jobs = {"read": extract.process_batch, "sensitive": sensitive.next_batch, "faces": faces.next_batch, "photo text": photo_text.next_batch,
            "transcripts": media_text.transcribe_next, "similar": similar.compute_batch, "pictures": pictures.next_batch, "library": library.next_batch}

    def go():
        with db.connect() as c:
            return {k: n for k, job in jobs.items() if (n := job(c))}
    return go


def _found():
    """What the jobs have written down of the picture, the recording and the film."""
    return {r.pop("name"): r for r in _rows("""
        SELECT i.name, i.sensitive, i.photo_text_checked AS words, i.transcript_state AS said, i.phash, v.item_id IS NOT NULL AS vector, l.overview,
               (SELECT count(*) FROM faces f WHERE f.item_id = i.id) AS faces, i.faces_checked
        FROM items i LEFT JOIN image_vectors v ON v.item_id = i.id LEFT JOIN library l ON l.item_id = i.id
        WHERE i.name IN ('p.jpg', 'memo.m4a', 'Up (2009).mkv')""")}


@pytest.mark.parametrize("why", ["main folder", "main folder, right after a start", "drive", "shut folder"])
def test_whats_out_of_reach_is_looked_at_when_its_back(cl, tmp_path, monkeypatch, why):
    """OneNAS kept what it knows of these files, but its jobs went through them all the same, and what isn't there has nothing
    in it: a new file was taken for deleted and forgotten with its tags, an explicit picture for harmless, a photo for one
    with nobody in it and no words. None is looked at twice, so that stayed when the files were back."""
    from onenas import db, scanner, storage
    at = {"drive": "Usb", "shut folder": "Shut"}.get(why, "Home")
    monkeypatch.setattr(storage, "configured", lambda conn: [{"name": "Usb", "path": "/mnt/Usb"}])
    monkeypatch.setattr(storage, "offline", lambda conn: [])
    go = _all_jobs(monkeypatch)
    _library()
    while go():
        pass
    _file(f"{at}/Photos/p.jpg", EXPLICIT)
    _file(f"{at}/Notes/memo.m4a", b"call the plumber")
    _file(f"{at}/Movies/Up (2009).nfo", b"<movie><title>Up</title><plot>A house with balloons</plot></movie>")
    _file(f"{at}/Movies/Up (2009).mkv")
    _file(f"{at}/new.txt", tags=["keep"], status="new")
    _long_known()
    nothing, before = _found(), _known()
    with monkeypatch.context() as m:
        aside = tmp_path.parent / (tmp_path.name + "-aside")
        if why.startswith("main"):
            _not_mounted(m, tmp_path)
        elif why == "drive":
            os.rename(_full(at), aside)
            m.setattr(storage, "offline", lambda conn: ["Usb"])
        else:
            os.chmod(_full(at), 0)
        try:
            if why == "shut folder" and os.access(_full(at), os.R_OK):
                pytest.skip("running as a user no folder is shut to")
            if why.endswith("start"):                       # the first scan isn't done, and may take an hour
                with db.connect() as c:
                    scanner.look_first(c)
                assert _hold()["by"] == "main" and "Nothing was forgotten" in _hold()["text"]
            else:
                _scan()
            assert go() == {} and _found() == nothing and _known() == before
        finally:
            if why == "drive":
                os.rename(aside, _full(at))
            elif why == "shut folder":
                os.chmod(_full(at), 0o755)
    _scan()
    with db.connect() as c:
        assert scanner.reachable_sql(c) == ""
    while go():
        pass
    found = _found()
    assert found["p.jpg"] | {"said": None} == {"sensitive": True, "words": True, "said": None, "phash": 5, "vector": True, "overview": None, "faces": 1,
                                                 "faces_checked": True}
    assert found["memo.m4a"]["said"] == "done" and found["Up (2009).mkv"]["overview"] == "A house with balloons"
    assert _known() == before and _rows("SELECT status FROM items WHERE name = 'new.txt'")[0]["status"] != "new"


def test_what_arrives_while_the_main_folder_is_away_is_looked_at_as_ever(cl, tmp_path, monkeypatch):
    go = _all_jobs(monkeypatch)
    _library()
    _file("Home/p.jpg", PICTURE)
    _long_known()
    with monkeypatch.context() as m:
        empty = _not_mounted(m, tmp_path)
        _scan()
        _lands(empty, "Phone/new.jpg", EXPLICIT)
        assert _scan() == 1
        while go():
            pass
        assert _rows("SELECT name FROM items WHERE sensitive ORDER BY 1") == [{"name": "new.jpg"}]
        assert _rows("SELECT sensitive FROM items WHERE name = 'p.jpg'") == [{"sensitive": None}]


# ---------------------------------------------------------------- the recycle bins of other NASes
BINS = (".recycle", ".Recycle.Bin")         # Samba's own name for it (OpenMediaVault, TrueNAS), and Unraid's


def test_the_recycle_bins_of_other_nases_are_left_out(cl):
    """What somebody deleted over the network from a private folder lay in the share's recycle bin, and was indexed
    there like any other file: every account's search found it."""
    from onenas import scanner
    for rel in ("Shared/.recycle/ann/Private/letter.txt", ".recycle/bob/Taxes/2024.txt", "Media/.Recycle.Bin/Media/Holiday/a.txt",
                "Shared/kept.txt", "Media/Holiday/b.txt"):
        _write(rel)
    assert _scan() == 2 and sorted(_known()) == ["Media/Holiday/b.txt", "Shared/kept.txt"]
    # nor are they shown, or offered to file into: Browse and the folders agree with the scan, as for @Recycle and #recycle
    for path, shown in (("", {"Media", "Shared"}), ("Shared", set()), ("Media", {"Holiday"})):
        got = cl.get("/api/browse", params={"path": path, "hidden": 1}).json()
        assert {f["name"] for f in got["folders"]} == shown, (path, got["folders"])
    assert not any(b in f.split("/") for f in scanner.list_folders(depth=3) for b in BINS)
    # and nothing new is put into one by hand: it would be nobody's at the next scan
    r = cl.post("/api/fs/upload", params={"path": "Shared/.recycle/ann", "name": "x.txt"}, content=b"x")
    assert (r.status_code, r.json()) == (400, {"detail": "The NAS keeps that folder for itself"}) and sorted(_known()) == ["Media/Holiday/b.txt", "Shared/kept.txt"]


def test_what_an_older_version_indexed_in_a_recycle_bin_goes_without_an_alarm(cl, monkeypatch):
    """Those files are all still there, and nobody deleted them now: forgotten quietly, as what was indexed of
    Docker's storage was."""
    from onenas import changes, config, db, scanner
    old = ["Shared/.recycle/ann/Private/letter.txt", "Shared/.recycle/ann/Private/scan.txt", "Media/.Recycle.Bin/Media/a.txt", "Media/.Recycle.Bin/Media/b.txt"]
    for rel in (*old, "Shared/kept.txt"):
        _write(rel)
    with monkeypatch.context() as m:                    # the version before: it didn't know these names, nor left hidden folders out
        m.setattr(scanner, "SYSTEM_DIRS", scanner.SYSTEM_DIRS - set(BINS))
        m.setattr(config, "APP_FILES", False)
        assert _scan() == 5 and sorted(_known()) == sorted([*old, "Shared/kept.txt"])
        _write("Shared/.recycle/ann/Private/newer.txt")
        assert _scan() == 6                             # and What changed heard of one of them
    assert [r["path"] for r in _rows("SELECT path FROM file_events")] == ["Shared/.recycle/ann/Private/newer.txt"]
    monkeypatch.setattr(config, "MASS_CHANGE", 3)
    assert _scan() == 1 and sorted(_known()) == ["Shared/kept.txt"]
    assert _rows("SELECT path FROM file_events") == []  # neither deleted now, nor ever added
    with db.connect() as c:
        assert changes.watch(c) is None and changes.held(c) is None
    assert _scan() == 1 and _gone() == []


def test_analytics_counts_those_recycle_bins_as_one(cl):
    """Its "Recycle bin" figure is what's deleted over the network and still takes space: on an Unraid or a QNAP it was
    counted with your files."""
    from onenas import analytics, db
    for rel in ("Media/.Recycle.Bin/Media/a.bin", "Shared/.recycle/ann/b.bin", "Shared/@Recycle/c.bin", "Shared/#recycle/d.bin"):
        _write(rel, os.urandom(40_000))
    _write("Shared/kept.bin", os.urandom(40_000))
    with db.connect() as c:
        got = analytics.scan_volume(c)
    groups = {g["name"]: g["bytes"] for g in got["groups"]}
    assert 160_000 <= got["recycle"] < 200_000 and groups["Recycle bin"] == got["recycle"], (got["recycle"], groups)
    assert 40_000 <= groups["Your files"] < 50_000


# ---------------------------------------------------------------- a picture saved over
PICTURE = b"\xff\xd8\xff\xe0 a harmless picture"
EXPLICIT = b"\xff\xd8\xff\xe0 quite another picture, saved under the same name"
LANDSCAPE = b"\xff\xd8\xff\xe0 a landscape, saved over what was there"


def _saved_over(rel, body=EXPLICIT):
    """Another picture under the same name, as a photo app or a copy over the network leaves it."""
    with open(_full(rel), "wb") as f:
        f.write(body)
    at = time.time() + 5
    os.utime(_full(rel), (at, at))


def _noticed(how, *rels):
    """The change is seen, by the next scan or where OneNAS takes a file in itself, and the reader has read the file again."""
    from onenas import db, scanner
    with db.connect() as c:
        if how == "scan":
            scanner.scan(c)
        else:
            for rel in rels:
                scanner.index_one(c, rel)
        assert {r["status"] for r in c.execute("SELECT status FROM items WHERE path = ANY(%s)", (list(rels),))} == {"new"}
        c.execute("UPDATE items SET status = 'done' WHERE path = ANY(%s)", (list(rels),))


def _marks():
    return {r["name"]: (r["sensitive"], r["sensitive_by"]) for r in _rows("SELECT name, sensitive, sensitive_by FROM items")}


def _judging(monkeypatch):
    """The check for sensitive pictures is on, with an AI that takes EXPLICIT for what it is."""
    from onenas import config, db, reading, sensitive
    monkeypatch.setattr(config, "SENSITIVE_CHECK", True)
    monkeypatch.setattr(reading, "ai", lambda: object())
    monkeypatch.setattr(sensitive, "_jpeg", lambda path, ext: open(path, "rb").read())
    monkeypatch.setattr(sensitive, "judge", lambda jpeg: jpeg == EXPLICIT)
    monkeypatch.setattr(sensitive, "immich_batch", lambda conn, limit: 0)       # the NAS's own photos are what's asked about here
    with db.connect() as c:
        db.set_state(c, "ai_ok", "1")


@pytest.mark.parametrize("how", ["scan", "taken in"])
def test_a_picture_saved_over_is_asked_about_again(cl, monkeypatch, how):
    """Another picture saved under a photo's name kept the old one's answer to "is this sensitive?": an explicit one
    over a harmless one stayed unmarked, also for the accounts that are to be spared such pictures."""
    from onenas import db, sensitive, tasks
    _judging(monkeypatch)
    _file("Photos/harmless.jpg", PICTURE, sensitive=False, sensitive_by="ai")
    _file("Photos/by-hand.jpg", PICTURE, sensitive=False, sensitive_by="you")
    _file("Photos/marked.jpg", EXPLICIT, sensitive=True, sensitive_by="ai")
    _file("Photos/as-it-was.jpg", PICTURE, sensitive=False, sensitive_by="ai")
    _saved_over("Photos/harmless.jpg")
    _saved_over("Photos/by-hand.jpg")
    _saved_over("Photos/marked.jpg", LANDSCAPE)
    _noticed(how, "Photos/harmless.jpg", "Photos/by-hand.jpg", "Photos/marked.jpg")
    got = _marks()
    assert got["harmless.jpg"] == (None, None)                  # not known any more: it's asked again
    assert got["by-hand.jpg"] == (False, "you")                 # what a person said of it stays
    assert got["marked.jpg"] == (True, "changed")               # and one that was marked stays out of sight until it has been looked at
    assert got["as-it-was.jpg"] == (False, "ai")
    with db.connect() as c:
        assert tasks._waiting(c)["sensitive"] == 2              # Status counts what the check will take
        assert sensitive.next_batch(c, limit=5) == 2 and sensitive.next_batch(c, limit=5) == 0
    assert _marks() == {"harmless.jpg": (True, "ai"), "by-hand.jpg": (False, "you"), "marked.jpg": (False, "ai"), "as-it-was.jpg": (False, "ai")}
    assert cl.get("/api/sensitive").json()["nas_checked"] == 4


def test_a_marked_picture_that_cant_be_read_after_it_changed_stays_marked(cl, monkeypatch):
    """Nothing says it's harmless now, and it mustn't be asked about for ever either."""
    from onenas import db, sensitive
    _judging(monkeypatch)
    monkeypatch.setattr(sensitive, "_jpeg", lambda path, ext: None)
    _file("Photos/marked.jpg", EXPLICIT, sensitive=True, sensitive_by="ai")
    _file("Photos/harmless.jpg", PICTURE, sensitive=False, sensitive_by="ai")
    _saved_over("Photos/marked.jpg", b"not a picture any more")
    _saved_over("Photos/harmless.jpg", b"nor is this one")
    _noticed("scan", "Photos/marked.jpg", "Photos/harmless.jpg")
    with db.connect() as c:
        assert sensitive.next_batch(c, limit=5) == 0
        assert _marks() == {"marked.jpg": (True, "unreadable"), "harmless.jpg": (False, "unreadable")}
        assert c.execute("SELECT count(*) AS n FROM items WHERE sensitive_by = 'changed' OR sensitive IS NULL").fetchone()["n"] == 0
    assert cl.get("/api/sensitive").json()["nas_checked"] == 2


def test_pictures_saved_over_before_this_version_are_asked_about_once_more(cl, monkeypatch):
    """What an older version left: the answer for a picture that isn't the one under that name any more."""
    from onenas import db, faces, sensitive
    _judging(monkeypatch)
    _fake_faces(monkeypatch, {"old.jpg": [_vec(1)], "same.jpg": [_vec(2)]})
    _file("Photos/old.jpg", EXPLICIT, sensitive=False, sensitive_by="ai", faces_checked=True, changed_at="2026-03-01T10:00:00+00:00")
    _file("Photos/hand.jpg", EXPLICIT, sensitive=False, sensitive_by="you", faces_checked=True, changed_at="2026-03-01T10:00:00+00:00")
    _file("Photos/same.jpg", EXPLICIT, sensitive=False, sensitive_by="ai", faces_checked=True)
    with db.connect() as c:
        assert sensitive.next_batch(c, limit=5) == 1 and faces.next_batch(c, n=50) == 2
        assert _marks() == {"old.jpg": (True, "ai"), "hand.jpg": (False, "you"), "same.jpg": (False, "ai")}
        assert [r["name"] for r in c.execute("SELECT i.name FROM faces f JOIN items i ON i.id = f.item_id")] == ["old.jpg"]
        c.execute("UPDATE items SET sensitive = false, faces_checked = true WHERE name = 'old.jpg'")      # only once
        assert sensitive.next_batch(c, limit=5) == 0 and faces.next_batch(c, n=50) == 0


def _faces_of(name):
    """The faces known in a photo: for each its number, whose it is, and whether somebody said so by hand."""
    return _rows("""SELECT f.id, p.name AS who, f.manual, f.rejected, f.box FROM faces f JOIN items i ON i.id = f.item_id
                    LEFT JOIN people p ON p.id = f.person_id WHERE i.name = %s ORDER BY f.id""", name)


@pytest.mark.parametrize("how", ["scan", "taken in"])
def test_a_picture_saved_over_is_looked_at_for_faces_again(cl, monkeypatch, how):
    """Faces were looked for once in each photo. With another picture under its name the photo stayed with the old
    one's people, and nobody in the new one was ever found."""
    from onenas import db, faces
    plan = {"p.jpg": [_vec(1), _vec(2), _vec(5)], "a2.jpg": [_vec(1, 0.1)], "a3.jpg": [_vec(1, 0.12)], "c2.jpg": [_vec(3, 0.1)]}
    _fake_faces(monkeypatch, plan)
    for n in plan:
        _file(f"Photos/{n}", PICTURE)
    with db.connect() as c:
        assert faces.next_batch(c, n=50) == 4
    anna, other, statue = _faces_of("p.jpg")
    assert cl.post(f"/api/faces/{other['id']}", json={"name": "Ben"}).json()["ok"]                # said by hand
    assert cl.post(f"/api/faces/{statue['id']}", json={"rejected": True}).json()["ok"]            # and this one isn't a face at all
    # another picture under the name: Ben is in it again (a little different, and elsewhere), with somebody new. Anna and the statue aren't
    plan["p.jpg"] = [_vec(3), _vec(2, 0.1)]
    real = faces.detect
    monkeypatch.setattr(faces, "detect", lambda img: [{**f, "box": [0.6, 0.5, 0.2, 0.2]} for f in real(img)])
    _saved_over("Photos/p.jpg")
    _noticed(how, "Photos/p.jpg")
    with db.connect() as c:
        assert faces.next_batch(c, n=50) == 1 and faces.next_batch(c, n=50) == 0
    now = _faces_of("p.jpg")
    # Ben once, as he was named, where he is now; the one who's new; nobody who isn't in the picture any more
    assert [(f["id"], f["who"], f["manual"]) for f in now if f["who"]] == [(other["id"], "Ben", True)], now
    assert len(now) == 2 and [round(x, 1) for x in now[0]["box"]] == [0.6, 0.5, 0.2, 0.2] and not any(f["rejected"] for f in now)
    assert anna["id"] not in [f["id"] for f in now]


def test_faces_named_by_hand_stay_while_the_picture_cant_be_looked_at(cl, monkeypatch):
    from onenas import db, faces
    plan = {"p.jpg": [_vec(1)]}
    _fake_faces(monkeypatch, plan)
    _file("Photos/p.jpg", PICTURE)
    with db.connect() as c:
        assert faces.next_batch(c, n=50) == 1
    face, = _faces_of("p.jpg")
    assert cl.post(f"/api/faces/{face['id']}", json={"name": "Anna"}).json()["ok"]
    monkeypatch.setattr(faces, "_open", lambda p: None)         # half written, or its drive is slow to answer
    _saved_over("Photos/p.jpg")
    _noticed("scan", "Photos/p.jpg")
    with db.connect() as c:
        assert faces.next_batch(c, n=50) == 1
    assert [(f["id"], f["who"], f["manual"]) for f in _faces_of("p.jpg")] == [(face["id"], "Anna", True)]


def _look_for_faces(n):
    from onenas import db, faces
    with db.connect() as c:
        assert faces.next_batch(c, n=50) == n


def _rated(rel):
    """Its rating is written into the photo itself: another size and date, and the same picture."""
    _saved_over(rel, PICTURE)
    _noticed("scan", rel)


def test_a_photo_thats_given_a_rating_keeps_who_is_in_it(cl, monkeypatch):
    """The faces OneNAS had found by itself were thrown away and found anew. Somebody who is in just one photo by now
    lost their name with it, and the picture that was picked to show somebody by wasn't that any more."""
    plan = {"a.jpg": [_vec(1)], "b.jpg": [_vec(1, 0.1)], "c.jpg": [_vec(1, 0.12)]}
    _fake_faces(monkeypatch, plan)
    for n in plan:
        _file(f"Photos/{n}", PICTURE)
    _look_for_faces(3)
    people = lambda: [(p["name"], p["photos"], p["cover"]) for p in cl.get("/api/people", params={"all": 1}).json()["people"]]
    who = cl.get("/api/people", params={"all": 1}).json()["people"][0]["id"]
    for n in plan:
        face, = _faces_of(n)
        assert cl.put(f"/api/people/{who}", json={"name": "Anna", "cover": face["id"]}).status_code == 200
        _rated(f"Photos/{n}")
        _look_for_faces(1)
        assert people() == [("Anna", 3, face["id"])], n
    for n in ("b.jpg", "c.jpg"):
        os.remove(_full(f"Photos/{n}"))
    _scan()
    _rated("Photos/a.jpg")
    _look_for_faces(1)
    assert people() == [("Anna", 1, _faces_of("a.jpg")[0]["id"])]


@pytest.mark.parametrize("by_hand", (0, 1))
def test_two_who_look_alike_dont_change_places(cl, monkeypatch, by_hand):
    """Two sisters in one photo, one of them named by hand. When it's looked at again each stays who she is: the first
    that was found took the name for herself, as the two are alike enough to be one."""
    from onenas import faces
    _fake_faces(monkeypatch, {"two.jpg": [_vec(1), _vec(1, 0.6)], "a.jpg": [_vec(1, 0.05)], "b.jpg": [_vec(1, 0.61)]})
    real = faces.detect
    monkeypatch.setattr(faces, "detect", lambda img: [{**f, "box": [0.1 + 0.4 * i, 0.2, 0.3, 0.3]} for i, f in enumerate(real(img))])
    for n in ("two.jpg", "a.jpg", "b.jpg"):
        _file(f"Photos/{n}", PICTURE)
    _look_for_faces(3)
    both = _faces_of("two.jpg")
    assert cl.post(f"/api/faces/{both[1 - by_hand]['id']}", json={"name": "Bea"}).json()["ok"]          # all of them are called that then,
    assert cl.post(f"/api/faces/{both[by_hand]['id']}", json={"name": "Anna"}).json()["ok"]             # and this one isn't her
    was = _faces_of("two.jpg")
    assert [f["who"] for f in was] == (["Anna", "Bea"] if by_hand == 0 else ["Bea", "Anna"])
    _rated("Photos/two.jpg")
    _look_for_faces(1)
    assert _faces_of("two.jpg") == was


def test_who_is_in_a_photo_stays_while_it_cant_be_looked_at(cl, monkeypatch):
    """Half written, or its drive is slow to answer: nothing says that somebody else is in it now."""
    from onenas import faces
    _fake_faces(monkeypatch, {"a.jpg": [_vec(1)], "b.jpg": [_vec(1, 0.1)]})
    for n in ("a.jpg", "b.jpg"):
        _file(f"Photos/{n}", PICTURE)
    _look_for_faces(2)
    assert cl.post(f"/api/faces/{_faces_of('a.jpg')[0]['id']}", json={"name": "Anna"}).json()["ok"]         # the two of them, not this one by hand
    was = _faces_of("a.jpg")
    monkeypatch.setattr(faces, "_open", lambda p: None)
    _rated("Photos/a.jpg")
    _look_for_faces(1)
    assert _faces_of("a.jpg") == was and [(f["who"], f["manual"]) for f in was] == [("Anna", False)]


def _looking(monkeypatch, handed=None):
    """Does all there is to do with new files: they're read, and then it's looked for what isn't found right away: the words in
    photos, what's said in recordings, what the AI sees in a scan, the date something expires. Here a file says what's in it.
    Tells what's known of each file by then: its date, or else its words. `handed`: a list for what the AI is given to look
    at, and the server that puts recordings into words."""
    from types import SimpleNamespace

    from onenas import config, db, expiry, extract, facts, media_text, photo_text, reading

    def inside(path, *_):
        return open(path, encoding="utf-8").read()

    def given(path, *_):
        if handed is not None:
            handed.append(os.path.relpath(path, config.DATA_ROOT))
        return inside(path)
    monkeypatch.setattr(extract, "tika", lambda path, ocr=True: (inside(path) if path.endswith("card.pdf") else None, {}, None))
    monkeypatch.setattr(photo_text, "read", inside)
    monkeypatch.setattr(media_text, "transcribe_file", given)
    monkeypatch.setattr(config, "TRANSCRIBE_URL", "http://127.0.0.1:9/v1")          # never asked: see the line above
    eyes = SimpleNamespace(vision_read=given, classify=lambda item, folders: facts.read(item, {}), can_embed=lambda: False)
    monkeypatch.setattr(reading, "ai", lambda: eyes)

    def go():
        with db.connect() as c:
            while (extract.process_batch(c) or reading.process_batch(c, []) or photo_text.next_batch(c)
                   or media_text.transcribe_next(c) or expiry.backfill(c)):
                pass
            return {r["name"]: str(r["expires"] or r["text_content"] or "").strip() for r in c.execute("SELECT name, expires, text_content FROM items")}
    return go


CARD = "Member of the garden club in town, with the whole family. Expires 03/14/2029"


@pytest.mark.parametrize("rel,first,later,found", [
    ("Photos/receipt.jpg", "ladder 89.00", "ladder 89.00, paint 12.00", "ladder 89.00, paint 12.00"),
    ("Notes/memo.m4a", "call the plumber", "call the plumber back", "Transcript:\ncall the plumber back"),
    ("Scans/letter.pdf", "The party is on Saturday", "The party is on Sunday", "The party is on Sunday"),
    ("Docs/card.pdf", CARD, CARD + " (paid)", "2029-03-14"),
], ids=["photo", "recording", "scan", "card"])
def test_what_was_found_in_a_file_later_is_looked_for_again_when_it_changed(cl, monkeypatch, rel, first, later, found):
    """It was looked for once, and went when the file was read again: a photo that was cropped or tagged lost its words, a
    recording its transcript, a scan what the AI had read in it, and a card the date it expires, with its reminder."""
    go, name = _looking(monkeypatch), rel.split("/")[-1]
    _write(rel, first.encode())
    _scan()
    before = go()[name]
    _saved_over(rel, later.encode())
    _scan()
    assert (before, go()[name]) == (found.replace(later, first), found)


def test_a_date_taken_away_by_hand_stays_away_when_the_file_changed(cl, monkeypatch):
    """The words are still in there ("Expires 03/14/2029"), and with every change of the file the date was found again, and
    reminded of."""
    go = _looking(monkeypatch)
    _write("Docs/card.pdf", CARD.encode())
    _scan()
    assert go()["card.pdf"] == "2029-03-14"
    assert cl.patch(f"/api/items/{_known()['Docs/card.pdf'][0]}", json={"expires": None}).status_code == 200
    _saved_over("Docs/card.pdf", (CARD + " (paid)").encode())
    _scan()
    assert go()["card.pdf"] == CARD + " (paid)"         # read again, and no date


def test_a_photo_thats_given_a_rating_keeps_its_words(cl, monkeypatch):
    """A rating or keywords in a file beside the photo have the photo read again as well."""
    go = _looking(monkeypatch)
    _write("Photos/receipt.jpg", b"ladder 89.00")
    _scan()
    before = go()["receipt.jpg"]
    _write("Photos/receipt.xmp", b"<x:xmpmeta xmlns:x='adobe:ns:meta/'/>")
    _scan()
    assert (before, go()["receipt.jpg"]) == ("ladder 89.00", "ladder 89.00")


def test_songs_with_new_tags_dont_hold_up_a_recording(cl, monkeypatch):
    """Songs aren't put into words. They were passed over twenty at a time, with a minute's rest or two after each lot, and now
    that a changed file comes by again, so does a whole library when its tags are put in order."""
    from onenas import db, media_text
    _looking(monkeypatch)
    _file("Notes/memo.m4a", b"call the plumber", mtime="2026-02-01T10:00:00+00:00")
    for i in range(45):
        _file(f"Music/{i:02d}.mp3", meta='{"Artist": "Band", "Album": "LP"}')
    with db.connect() as c:
        assert (media_text.transcribe_next(c), media_text.transcribe_next(c)) == (1, 0)
    assert _rows("SELECT transcript_state AS s, count(*) AS n FROM items GROUP BY 1 ORDER BY 1") == [{"s": "done", "n": 1}, {"s": "skipped", "n": 45}]


def test_what_an_older_version_lost_is_looked_for_once_more(cl, monkeypatch):
    go, then = _looking(monkeypatch), "2026-03-01T10:00:00+00:00"
    _file("Photos/changed.jpg", b"ladder 89.00", photo_text_checked=True, changed_at=then)
    _file("Photos/same.jpg", b"paint 12.00", photo_text_checked=True)
    _file("Notes/changed.m4a", b"call the plumber", transcript_state="done", changed_at=then)
    _file("Notes/written down.m4a", b"call the plumber", transcript_state="done", changed_at=then, text_content="Transcript:\nas it was")
    _file("Scans/changed.pdf", b"The party is on Sunday", ocr_source="vision", read_by="ai", changed_at=then)
    _file("Scans/waiting.pdf", b"The party is on Monday", ocr_source="vision", read_by="ai", changed_at=then, status="extracted")
    _file("Scans/same.pdf", b"The party is on Sunday", ocr_source="vision", read_by="ai")
    _file("Docs/card.pdf", read_by="ai", expiry_checked=True, changed_at=then, text_content=CARD)
    _file("Docs/date taken away by hand.pdf", read_by="ai", expiry_checked=True, changed_at=then, text_content=CARD, locked=True)
    lost = {"changed.jpg": "ladder 89.00", "changed.m4a": "Transcript:\ncall the plumber", "changed.pdf": "The party is on Sunday",
            "waiting.pdf": "The party is on Monday", "card.pdf": "2029-03-14"}
    kept = {"same.jpg": "", "written down.m4a": "Transcript:\nas it was", "same.pdf": "", "date taken away by hand.pdf": CARD}
    assert go() == lost | kept
    _rows("UPDATE items SET text_content = NULL, expires = NULL RETURNING id")
    assert set(go().values()) == {""}           # only once


# ---------------------------------------------------------------- a folder locked while a scan runs
def _vault(n=1):
    for i in range(n):
        _file(f"Vault/plans{i}.txt", b"the plans")
    _file("Vault/Deep/more.txt", b"more of them")
    _file("Docs/a.txt")
    _scan()


def _nothing_of_the_vault(cl, lock, forgot):
    assert lock.status_code == 200 and lock.json()["forgot"] == forgot, lock.text
    assert sorted(_known()) == ["Docs/a.txt"], "what was locked away is in the index again"
    assert cl.get("/api/search", params={"q": "plans"}).json()["results"] == [] and _gone() == []
    assert _scan() == 1 and sorted(_known()) == ["Docs/a.txt"] and _gone() == []


def test_a_folder_locked_while_a_scan_runs_stays_out_of_the_index(cl, monkeypatch):
    """A scan read the list of locked folders once, when it began. Locking forgot the folder's files, and the scan,
    which had met them already, wrote them back: other accounts found them by name until the next scan."""
    from onenas import scanner
    _vault()
    real, said = scanner.walk, {}

    def walk(*a, **k):
        yield from real(*a, **k)
        said["lock"] = cl.post("/api/locked", json={"path": "Vault"})      # the walk has met everything, and nothing is written down yet
    monkeypatch.setattr(scanner, "walk", walk)
    _scan()
    monkeypatch.setattr(scanner, "walk", real)
    _nothing_of_the_vault(cl, said["lock"], 2)


def test_a_folder_locked_in_the_moment_its_files_are_written_stays_out_too(cl, monkeypatch):
    """Between the look at the locked folders and the writing: the lock forgot what was there, and this came after."""
    from onenas import scanner
    _vault()
    for rel in ("Vault/plans0.txt", "Vault/new.txt"):               # one that changed and one that's new, so there's something to write
        _write(rel, b"other plans")
    real, said = scanner._write, {}

    def write(cur, start, batch):
        if not said:
            said["lock"] = cl.post("/api/locked", json={"path": "Vault"})
        real(cur, start, batch)
    monkeypatch.setattr(scanner, "_write", write)
    _scan()
    monkeypatch.setattr(scanner, "_write", real)
    _nothing_of_the_vault(cl, said["lock"], 2)


def test_a_folder_locked_between_two_lots_of_a_scan_stays_out(cl, monkeypatch):
    """A big scan writes what it meets a lot at a time. What it wrote of the folder before the lock is forgotten by
    the lock; what it meets of it afterwards isn't written, and the walk doesn't go on into it."""
    from onenas import scanner
    _vault(5)
    for i in range(5):
        _write(f"Vault/Later/{i}/new.txt")                          # new files, deep in it
    monkeypatch.setattr(scanner, "BATCH", 2)
    real, said, met = scanner.walk, {}, []

    def walk(*a, **k):
        for full, st in real(*a, **k):
            met.append(full)
            yield full, st
            if len(met) == 3:                                       # one lot is written, the next is on its way
                said["lock"] = cl.post("/api/locked", json={"path": "Vault"})
    monkeypatch.setattr(scanner, "walk", walk)
    _scan()
    monkeypatch.setattr(scanner, "walk", real)
    assert said["lock"].status_code == 200 and len(met) >= 3 and sorted(_known()) == ["Docs/a.txt"]
    assert cl.get("/api/search", params={"q": "plans"}).json()["results"] == [] and _gone() == []
    assert _scan() == 1 and sorted(_known()) == ["Docs/a.txt"]


def test_a_lock_thats_still_at_work_when_the_scan_ends_is_no_news_of_deleted_files(cl, monkeypatch):
    """Locking a folder of a hundred thousand photos takes a while: their thumbnails go first. The scan leaves the folder
    out from the moment it's locked, and what it didn't meet for that isn't deleted: What changed would name every file,
    and so many at once are the alarm for ransomware."""
    from onenas import changes, config, db, scanner
    _vault(5)
    real = scanner.walk

    def walk(*a, **k):
        yield from real(*a, **k)
        with db.connect() as c:                                     # it's on the list, and that's as far as the lock has got
            db.set_state(c, "locked_folders", json.dumps(["Vault"]))
    monkeypatch.setattr(scanner, "walk", walk)
    monkeypatch.setattr(config, "MASS_CHANGE", 3)
    _scan()
    assert sorted(_known()) == ["Docs/a.txt"] and _gone() == []
    with db.connect() as c:
        assert changes.watch(c) is None


def test_a_file_on_its_way_into_a_folder_thats_locked_meanwhile_isnt_listed(cl, monkeypatch):
    """A film can take an hour to arrive. Its folder may be locked by then, and the lock has forgotten what was there
    before it came."""
    from onenas import db, locked, organize
    _vault()
    real = organize.place

    def place(tmp, dest):
        with db.connect() as c:
            if not locked.folders(c):
                db.set_state(c, "locked_folders", json.dumps(["Vault"]))
                locked.forget(c, "Vault")
        return real(tmp, dest)
    monkeypatch.setattr(organize, "place", place)
    r = cl.post("/api/fs/upload", params={"path": "Vault/Deep", "name": "film.mkv"}, content=b"a film")
    assert r.status_code == 200 and r.json() == {"path": "Vault/Deep/film.mkv", "bytes": 6, "id": None}, r.text
    assert os.path.exists(_full("Vault/Deep/film.mkv"))             # it's where it was sent
    assert sorted(_known()) == ["Docs/a.txt"] and _rows("SELECT path FROM file_events") == []


def test_the_locked_folders_are_asked_for_with_each_lot_not_with_each_file(cl, monkeypatch):
    """A scan of 200,000 files mustn't ask the database 200,000 times."""
    from onenas import locked
    for i in range(40):
        _write(f"Docs/f{i:02}.txt")
    asked, real = [], locked.folders
    monkeypatch.setattr(locked, "folders", lambda conn: asked.append(1) or real(conn))
    assert _scan() == 40 and len(asked) <= 6, len(asked)


# ---------------------------------------------------------------- a locked drive's other road
SECRET = "Another-Strong-Pass-88"


def _two_roads(monkeypatch, volumes=("Volume1", "Usb"), road="Volume1/usb"):
    """Drives added beside the main folder, where `road` is the drive Usb reached in another way: the NAS shows it inside
    a volume too, or it was added twice. A file on it is written at both. What comes back says whether they're one folder."""
    from onenas import storage
    monkeypatch.setattr(storage, "configured", lambda conn: [{"name": n, "path": f"/mnt/{n}"} for n in volumes])
    monkeypatch.setattr(storage, "offline", lambda conn: [])
    for f in (road, "Usb"):
        os.makedirs(_full(f), exist_ok=True)
    real, at, drive, now = os.stat, _full(road), _full("Usb"), {"one": True}
    monkeypatch.setattr(os, "stat", lambda p, *a, **k: real(drive if now["one"] and str(p) == at else p, *a, **k))
    return now


def _kid(cl, name="Kid", **more):
    """Another account, one that may see every folder there is if nothing else is said, signed in. With its number."""
    from fastapi.testclient import TestClient
    from onenas import api, auth
    assert cl.post("/api/accounts", json={"name": name, "password": SECRET, "role": "editor", **more}).status_code == 200
    auth.reset_limits()
    kid = TestClient(api.app)
    assert kid.post("/api/login", json={"name": name, "password": SECRET}).status_code == 200
    return kid, next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == name)


def _finds(who, q="passport"):
    return [r["path"] for r in who.get("/api/search", params={"q": q}).json()["results"]]


def _lock_usb(cl):
    r = cl.post("/api/locked", json={"path": "Usb"})
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("volumes, road", ((("Volume1", "Usb"), "Volume1/usb"), (("Backup", "Volume1", "Usb"), "Backup")))
def test_a_drive_locked_before_this_version_is_shut_by_its_other_road_too(cl, monkeypatch, volumes, road):
    """Every version before this one listed a drive with two roads by both. Locking it forgot the one, and by the other all
    that's on it stayed open to every account, papers put there after the lock as well."""
    from onenas import config, db, locked, scanner
    _two_roads(monkeypatch, volumes, road)
    old, b = _file(f"{road}/passport.txt", b"passport", tags=["papers"]), _file("Volume1/b.txt")
    _file("Usb/passport.txt", b"passport")
    kid, uid = _kid(cl)
    guest, _ = _kid(cl, "Guest", role="viewer", folders=[road])             # one that sees nothing but that
    assert cl.post("/api/shared/folders", json={"path": road, "users": [uid]}).status_code == 200
    assert sorted(_finds(kid)) == sorted([f"{road}/passport.txt", "Usb/passport.txt"]) and _finds(guest) == [f"{road}/passport.txt"]
    with db.connect() as c:                         # as those versions locked it: by the name it was given
        db.set_state(c, "locked_folders", json.dumps(["Usb"]))
        locked.forget(c, "Usb")
    for at in (road, "Usb"):
        _write(f"{at}/tax-return.txt", b"secret")
    for _ in range(2):
        # nothing is taken in by that road any more. What was known there is the owner's to keep, or to have forgotten
        assert _scan() == 1
        assert _known() == {"Volume1/b.txt": (b, []), f"{road}/passport.txt": (old, ["papers"])} and _gone() == []
    assert _scan(road) == 0 and len(_known()) == 2
    # to the others it isn't there, as nothing is that's in a locked folder, nor to those it was shared with
    assert _finds(kid) == [] and _finds(guest) == [] and _finds(cl) == [f"{road}/passport.txt"]
    assert [kid.get(f"/api/{what}/{old}").status_code for what in ("items", "file", "thumb")] == [404] * 3
    shown = lambda who, at="": [f["name"] for f in who.get("/api/browse", params={"path": at}).json()["folders"]]
    assert shown(kid) == ["Users", "Volume1"] and shown(cl) == ["Usb", "Users", "Volume1"] and shown(kid, "Volume1") == shown(cl, "Volume1") == []
    assert kid.get("/api/browse", params={"path": road}).status_code == 404 and _not_read(kid) == {}
    # and the owner is told of it, with the way to have it forgotten
    said = _not_read(cl)
    assert list(said) == [road] and "locked" in said[road] and "Settings → Drives & folders" in said[road], said
    monkeypatch.setattr(config, "EXCLUDE_FOLDERS", [road])
    assert _scan() == 1 and list(_known()) == ["Volume1/b.txt"] and _gone() == [] and _not_read(cl) == {}
    with db.connect() as c:
        assert scanner.main_twice(c) == {road}


def test_no_link_and_no_album_shows_whats_on_a_locked_drive(cl, monkeypatch):
    """Both show files without asking which folders somebody may see: the link and the album are the permission."""
    from fastapi.testclient import TestClient
    from onenas import api
    _two_roads(monkeypatch)
    old, b = _file("Volume1/usb/passport.txt", b"passport"), _file("Volume1/b.txt")
    kid, uid = _kid(cl)
    links = [cl.post("/api/shares", json=what).json()["url"] for what in ({"item_id": old}, {"path": "Volume1/usb"}, {"path": "Volume1"})]
    links = [u[u.index("/s/"):] for u in links]
    aid = cl.post("/api/albums", json={"name": "Trip", "items": [old, b]}).json()["id"]
    assert cl.put(f"/api/albums/{aid}/share", json={"users": [uid]}).status_code == 200
    assert cl.put(f"/api/albums/{aid}", json={"cover": old}).status_code == 200
    anyone = TestClient(api.app)

    def seen():
        page = kid.get(f"/api/albums/{aid}").json()
        lst = next(a for a in kid.get("/api/albums").json() if a["id"] == aid)
        return (["passport" in anyone.get(u).text or "usb</span>" in anyone.get(u).text for u in links], [anyone.get(f"{u}/f/{old}").status_code for u in links],
                [f["id"] for f in page["items"]], page["total"], page["album"]["cover"], lst["files"], lst["cover"],
                [kid.get(f"/api/albums/{aid}/{what}/{old}").status_code for what in ("file", "thumb")])
    assert seen() == ([True] * 3, [200] * 3, [b, old], 2, old, 2, old, [200, 200])
    _lock_usb(cl)
    _scan()
    assert seen() == ([False] * 3, [404] * 3, [b], 1, None, 1, b, [404, 404])
    assert anyone.get(links[2]).status_code == 200 and "b.txt" in anyone.get(links[2]).text        # the rest of what was shared is there
    assert [f["id"] for f in cl.get(f"/api/albums/{aid}").json()["items"]] == [b, old]              # and to the owner nothing changed


@pytest.mark.parametrize("away", (["Usb"], ["Volume1"], ["Usb", "Volume1"]))
def test_whats_on_a_locked_drive_stays_shut_while_it_isnt_connected(cl, monkeypatch, away):
    """After a restart the scan can come before the drives do. Two folders can't be compared when one isn't there."""
    from onenas import storage
    one = _two_roads(monkeypatch)
    old = _file("Volume1/usb/passport.txt", b"passport")
    kid, _ = _kid(cl)
    _lock_usb(cl)
    _scan()
    for v in {"Usb": ("Usb", "Volume1/usb"), "Volume1": ("Volume1",)}[away[0]]:         # what an unplugged drive leaves: an empty folder
        shutil.rmtree(_full(v))
        os.makedirs(_full(v))
    one["one"] = False
    monkeypatch.setattr(storage, "offline", lambda conn: away)
    for _ in range(2):
        _scan()
        assert _known() == {"Volume1/usb/passport.txt": (old, [])} and _gone() == [] and _finds(kid) == []
    monkeypatch.setattr(storage, "offline", lambda conn: [])
    for at in ("Usb", "Volume1/usb"):
        _write(f"{at}/passport.txt", b"passport")
    one["one"] = True
    _scan()
    assert _known() == {"Volume1/usb/passport.txt": (old, [])} and _gone() == [] and _finds(kid) == []


def test_a_drive_that_isnt_locked_any_more_is_listed_as_itself(cl, monkeypatch):
    from conftest import TEST_PASSWORD
    _two_roads(monkeypatch)
    _file("Volume1/usb/passport.txt", b"passport")
    _write("Usb/passport.txt", b"passport")
    kid, _ = _kid(cl)
    _lock_usb(cl)
    _scan()
    assert _finds(kid) == []
    assert cl.post("/api/locked/remove", json={"path": "Usb", "password": TEST_PASSWORD}).status_code == 200
    assert _scan() == 1 and list(_known()) == ["Usb/passport.txt"] and _gone() == [] and _not_read(cl) == {}
    assert _finds(kid) == ["Usb/passport.txt"]


def test_a_file_sent_to_a_locked_drive_by_its_other_road_isnt_listed(cl, monkeypatch):
    """One that was on its way when the drive was locked is kept where it was sent. After that none is taken in, as by the
    drive's own name."""
    from onenas import organize
    _two_roads(monkeypatch)
    _file("Volume1/usb/passport.txt", b"passport")
    real, send = organize.place, lambda name: cl.post("/api/fs/upload", params={"path": "Volume1/usb", "name": name}, content=b"secret")
    with monkeypatch.context() as m:
        m.setattr(organize, "place", lambda tmp, dest: _lock_usb(cl) or real(tmp, dest))
        r = send("will.txt")
    assert r.status_code == 200 and r.json()["id"] is None and os.listdir(_full("Usb")) == ["will.txt"], r.text
    for _ in range(2):
        assert list(_known()) == ["Volume1/usb/passport.txt"]
        _scan()
        r = send("deed.txt")
        assert (r.status_code, r.json()) == (400, {"detail": "That's in a locked folder"})
        assert os.listdir(_full("Usb")) == ["will.txt"] and os.listdir(_full("Volume1/usb")) == ["passport.txt"]


def test_whats_waiting_on_a_locked_drive_isnt_read(cl, monkeypatch):
    """Papers put there after the lock were listed as new by the other road: they'd still be read, and go to the AI.
    So would a photo it hasn't looked at yet, and a paper that the rules read while there was no AI."""
    from onenas import db, reading, sensitive
    _two_roads(monkeypatch)
    for at in ("Volume1/usb", "Volume1/Docs"):
        for name, cols in (("scan.pdf", {"status": "new"}), ("letter.pdf", {"status": "extracted"}), ("photo.jpg", {}), ("bill.pdf", {"read_by": "rules"})):
            _file(f"{at}/{name}", text_content="To pay by the first of the month. " * 9, **cols)
    _file("Volume1/usb/nude.jpg", sensitive=True, sensitive_by="changed")       # marked, and another picture was saved over it

    def waits():
        ai, args = reading.waiting_sql()
        with db.connect() as c:
            return sorted(r["path"] for r in c.execute(
                f"SELECT path FROM items WHERE status = 'new' OR {ai} OR kind = 'image' AND {sensitive.TODO}", args))
    assert len(waits()) == 9
    _lock_usb(cl)
    _scan()
    assert waits() == ["Volume1/Docs/bill.pdf", "Volume1/Docs/letter.pdf", "Volume1/Docs/photo.jpg", "Volume1/Docs/scan.pdf"]
    assert _rows("SELECT sensitive FROM items WHERE name = 'nude.jpg'") == [{"sensitive": True}]


def test_nothing_on_a_locked_drive_is_handed_out_by_its_other_road(cl, monkeypatch):
    """Each scan marks what waits there as done. But a recording went to the server that puts them into words all the same,
    and what had changed was looked at once more after the update, by the AI too."""
    from onenas import config, db, sensitive
    handed, then = [], "2026-03-01T10:00:00+00:00"
    _two_roads(monkeypatch)
    _judging(monkeypatch)
    go = _looking(monkeypatch, handed)
    monkeypatch.setattr(sensitive, "_jpeg", lambda path, ext: handed.append(os.path.relpath(path, config.DATA_ROOT)) or b"")
    for at in ("Volume1/usb", "Volume1/Docs"):
        _file(f"{at}/new.m4a", b"the code of the safe", status="new")
        _file(f"{at}/changed.m4a", b"the code of the safe", transcript_state="done", changed_at=then)
        _file(f"{at}/changed.pdf", b"the code of the safe", ocr_source="vision", read_by="ai", changed_at=then)
        _file(f"{at}/changed.jpg", b"the safe", sensitive=False, sensitive_by="ai", changed_at=then)
    _lock_usb(cl)
    _scan()
    go()
    with db.connect() as c:
        while sensitive.next_batch(c):
            pass
    assert sorted(handed) == ["Volume1/Docs/" + n for n in ("changed.jpg", "changed.m4a", "changed.pdf", "new.m4a")]


# ---------------------------------------------------------------- a folder of one's own that has one of OneNAS's names
THEIRS = ["Docs/Project/_to_delete/old.txt", "Photos/2019/_originals/2018/raw2.txt", "Photos/2019/_originals/raw1.txt"]
OURS = ["_originals/Docs/scan.txt", "_to_delete/Docs/gone.txt"]         # the originals of scans and the Trash, at the top as ever


@pytest.fixture()
def both(cl):
    for rel in (*THEIRS, *OURS):
        _write(rel)
    return cl


def _shown(who, at=""):
    return [f["name"] for f in who.get("/api/browse", params={"path": at}).json()["folders"]]


def test_a_folder_of_ones_own_called_originals_is_listed_like_any_other(both, monkeypatch):
    """Only the two at the top are OneNAS's own. One of that name anywhere else was passed over without a word: not found,
    not in Browse, and what was uploaded into it was never seen again."""
    from onenas import storage
    monkeypatch.setattr(storage, "configured", lambda conn: [{"name": "Usb", "path": "/mnt/Usb"}])
    monkeypatch.setattr(storage, "offline", lambda conn: [])
    more = ["Docs/_originals", "Usb/_to_delete/a.txt"]          # a file that's called that, and one on a drive: its Trash is at the top too
    for rel in more:
        _write(rel)
    _write("Docs/Empty/_to_delete/.DS_Store")                   # nothing to list in this one, but the folder is there
    for _ in range(2):
        assert _scan() == 5 and sorted(_known()) == sorted([*THEIRS, *more])
    assert _shown(both) == ["Docs", "Photos", "Usb"] and _shown(both, "Usb") == _shown(both, "Docs/Empty") == ["_to_delete"]
    assert _shown(both, "Photos/2019") == ["_originals"] and _shown(both, "Photos/2019/_originals") == ["2018"]
    offered = both.get("/api/folders", params={"depth": 4}).json()
    assert {"Docs/Project/_to_delete", "Photos/2019/_originals/2018", "Usb/_to_delete"} <= set(offered)
    assert not [f for f in offered if f.startswith("_")]
    r = both.post("/api/fs/upload", params={"path": "Photos/2019/_originals", "name": "raw3.txt"}, content=b"y")
    assert r.status_code == 200 and r.json()["id"] == _known()["Photos/2019/_originals/raw3.txt"][0], r.text
    assert _scan() == 6 and _known()["Photos/2019/_originals/raw3.txt"][0] == r.json()["id"] and _gone() == []


def test_other_accounts_have_such_a_folder_too(both):
    """For them it was put away as the Trash is: Browse refused to open it, and it couldn't be renamed or shared."""
    _scan()
    kid, _ = _kid(both)
    assert _shown(kid, "Photos/2019/_originals") == ["2018"] and _finds(kid, "raw1") == ["Photos/2019/_originals/raw1.txt"]
    r = kid.post("/api/fs/rename", json={"path": "Photos/2019/_originals", "name": "Raw"})
    assert r.status_code == 200 and "Photos/2019/Raw/raw1.txt" in _known(), r.text
    assert kid.post("/api/fs/trash", json={"folders": ["Docs/Project/_to_delete"]}).json() == {"trashed": 1, "errors": []}
    for ours in ("_originals", "_originals/Docs", "_to_delete/Docs", "_to_delete/Docs/Project/_to_delete"):
        assert kid.get("/api/browse", params={"path": ours}).status_code == 404, ours
        if ours.startswith("_originals"):
            assert kid.post("/api/fs/rename", json={"path": ours, "name": "Mine"}).status_code == 404, ours


def test_what_comes_back_into_such_a_folder_is_listed_at_once(both):
    """With an Undo in History the file was back, and in no list."""
    from onenas import db, organize
    _scan()
    old, scan = THEIRS[0], OURS[0]
    assert both.post("/api/fs/trash", json={"item_ids": [_known()[old][0]]}).json() == {"trashed": 1, "errors": []}
    with db.connect() as c:
        organize.trash(c, scan)
    assert sorted(_known()) == THEIRS[1:]
    for rel in (old, scan):
        m = _rows("SELECT id FROM moves WHERE from_path = %s", rel)[0]["id"]
        assert both.post(f"/api/moves/{m}/undo").json() == {"path": rel} and os.path.exists(_full(rel))
    assert sorted(_known()) == THEIRS                           # and an original at the top isn't, there as little as after a scan


def test_such_a_folder_can_be_picked_like_any_other(both):
    """For a move that Ask makes, and as the place where the files of another NAS are now."""
    from fastapi import HTTPException
    from onenas import ask_actions, db, movein, scanner
    theirs = ["Docs/Project/_to_delete", "Photos/2019/_originals/2018"]
    with db.connect() as c:
        for folder in theirs:
            ask_actions._open_to_moves(c, folder)
        assert movein._scanned(c, [*theirs, *("_to_delete", "_to_delete/Docs", "_originals", "_originals/Docs")]) == theirs
        for ours in ("_to_delete/Docs", "_originals/Docs"):
            with pytest.raises(HTTPException):
                ask_actions._open_to_moves(c, ours)
    assert set(theirs) <= set(scanner.list_folders(depth=4)) and not [f for f in scanner.list_folders(depth=4) if f.startswith("_")]


def test_a_file_in_the_way_of_the_trash_stays_out(cl):
    """At the top the names are OneNAS's, whatever has them."""
    for rel in ("_to_delete", "_originals", "Docs/_to_delete"):
        _write(rel)
    assert _scan() == 1 and list(_known()) == ["Docs/_to_delete"]
