"""What is read out of files, and when: the bit-rot check, scans made searchable, auto-filing, Immich's photos, a
video's date, the Library, music and the PDF tools (integrity.py, intake.py, media_text.py, formats.py, library.py,
music.py, pdf_forms.py, versions.py)."""
import errno
import json
import os
import shutil
import subprocess
import time

import pytest
import requests

from conftest import client, reset_db


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    """Signed in as the owner, with a NAS folder of its own and nothing kept from the test before."""
    reset_db()
    t = client(addons=())
    from onenas import config, integrity, memo
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "TRASH_DAYS", 30)
    monkeypatch.setattr(config, "INTEGRITY_DAYS", 30)
    memo.forget()
    getattr(integrity, "_silent", {}).clear()              # which drives didn't answer a moment ago
    os.makedirs(tmp_path / "In")
    yield t
    memo.forget()


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _write(rel, body=b"x"):
    os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
    with open(_full(rel), "wb") as f:
        f.write(body)
    return _full(rel)


def _file(rel, body=b"x", days=0, **cols):
    """A file on disk and in the index, read already (with its checksum), first seen `days` ago. Its id."""
    from onenas import db, extract, scanner
    _write(rel, body)
    with db.connect() as c:
        i = scanner.index_one(c, rel)
        c.execute("""UPDATE items SET status = 'done', hash = %s, seen_at = now() - interval '1 minute',
                     added_at = now() - make_interval(days => %s) WHERE id = %s""", (extract.file_hash(_full(rel), len(body)), days, i))
        for k, v in cols.items():
            c.execute(f"UPDATE items SET {k} = %s WHERE id = %s", (v, i))
    return i


def _rows(sql, *a):
    from onenas import db
    with db.connect() as c:
        return [dict(r) for r in c.execute(sql, a)]


def _item(i):
    return _rows("SELECT * FROM items WHERE id = %s", i)[0]


# ---------------------------------------------------------------- the bit-rot check: a file the disk doesn't give back
def _cant_read(monkeypatch, *endings):
    """Files on a failing disk: they're there, they open, and reading all of one fails. Undone by the one it gives back."""
    from onenas import extract
    real = extract.file_hash

    def file_hash(path, size):
        if str(path).endswith(endings):
            raise OSError(errno.EIO, "Input/output error")
        return real(path, size)
    monkeypatch.setattr(extract, "file_hash", file_hash)
    return lambda: monkeypatch.setattr(extract, "file_hash", real)


def _drive_gone(monkeypatch, folder, drive=True):
    """A drive that was pulled out while OneNAS runs: its folders and files still look as if they were there, and
    nothing on it can be read. Undone by the one it gives back. With drive=False it's a folder on the NAS's own disk
    in which every file is damaged."""
    from onenas import extract, integrity
    real, opened, looks = extract.file_hash, open, os.stat

    def file_hash(path, size):
        if f"/{folder}/" in str(path):
            raise OSError(errno.EIO, "Input/output error")
        return real(path, size)

    def no_open(path, *a, **k):
        if f"/{folder}/" in str(path):
            raise OSError(errno.EIO, "Input/output error")
        return opened(path, *a, **k)

    def stat(path, *a, **k):
        st = looks(path, *a, **k)
        if drive and f"/{folder}/" in str(path):                # a disk of its own
            return os.stat_result([*st[:2], st.st_dev + 1, *st[3:]], {"st_mtime": st.st_mtime})
        return st

    def back():
        monkeypatch.setattr(extract, "file_hash", real)
        monkeypatch.setattr(integrity, "open", opened, raising=False)
    monkeypatch.setattr(extract, "file_hash", file_hash)
    monkeypatch.setattr(integrity, "open", no_open, raising=False)
    monkeypatch.setattr(os, "stat", stat)
    return back


def _check(n=1):
    from onenas import db, integrity
    with db.connect() as c:
        return [integrity.run_batch(c) for _ in range(n)]


def _a_day_later():
    from onenas import db
    with db.connect() as c:
        c.execute("UPDATE items SET verify_tried = verify_tried - interval '25 hours'")


def _alerts(title):
    from onenas import db, notify
    with db.connect() as c:
        return [m for m in notify.alerts(c) if m[0] == title]


def test_a_file_the_disk_doesnt_give_back_is_a_problem_on_status_and_in_the_alerts(cl, monkeypatch):
    """It was written to the log and tried again every half minute; Status and the alerts said nothing."""
    will, other = _file("Docs/will.txt", b"my last will", days=60), _file("Docs/list.txt", b"a shopping list", days=50)
    reads_again = _cant_read(monkeypatch, "Docs/will.txt")
    assert _check(3) == [2, 0, 0]                              # tried once, not every round: it waits a day for the next
    st = cl.get("/api/integrity").json()
    assert [(g["path"], g["item_id"], g["unreadable"], g["has_good_copy"]) for g in st["issues"]] == [("Docs/will.txt", will, True, False)]
    assert st["checked"] == 1 and st["files"] == 2 and st["due"] == 0          # it doesn't count as checked, and is tried again later
    assert _item(will)["verified_at"] is None and _item(other)["verified_at"] is not None
    assert cl.get(f"/api/items/{will}").json()["damaged"] is True
    told = _alerts("A file can't be read")
    assert len(told) == 1 and "Docs/will.txt" in told[0][1] and told[0][4] == "high"
    assert not _alerts("A file can't be read") and not _alerts("A file changed by itself")     # once, and as what it is
    # still so the next day: one problem, not one a day
    _a_day_later()
    assert cl.get("/api/integrity").json()["due"] == 1
    assert _check(2) == [1, 0] and len(cl.get("/api/integrity").json()["issues"]) == 1 and not _alerts("A file can't be read")
    # the disk gives it back again (a cable that sat loose), the same as it was: no problem any more
    reads_again()
    _a_day_later()
    assert _check() == [1]
    st = cl.get("/api/integrity").json()
    assert st["issues"] == [] and st["checked"] == 2 and cl.get(f"/api/items/{will}").json()["damaged"] is False


def test_a_file_that_reads_again_but_isnt_what_it_was_is_a_changed_one(cl, monkeypatch):
    will = _file("Docs/will.txt", b"my last will", days=60)
    reads_again = _cant_read(monkeypatch, "Docs/will.txt")
    _check()
    reads_again()
    st = os.stat(_full("Docs/will.txt"))
    with open(_full("Docs/will.txt"), "r+b") as f:             # what the disk gives back now isn't what was written: same size, same date
        f.write(b"my lost will")
    os.utime(_full("Docs/will.txt"), ns=(st.st_atime_ns, st.st_mtime_ns))
    _a_day_later()
    assert _check() == [1]
    issues = cl.get("/api/integrity").json()["issues"]
    assert [(g["path"], g["unreadable"]) for g in issues] == [("Docs/will.txt", False)]        # the one problem, as what it is now
    assert _item(will)["verified_at"] is None and _check() == [0]          # neither checked nor looked at again today


def test_a_drive_pulled_out_in_the_middle_of_a_read_is_passed_over(cl, monkeypatch):
    """Its files aren't damaged: nothing on the drive answers. And they don't keep the check from the other drives."""
    from onenas import extract
    for n in range(5):
        _file(f"USB/film{n}.mkv", b"a film %d" % n, days=90)
    mine = _file("Docs/will.txt", b"my last will", days=60)
    _drive_gone(monkeypatch, "USB")
    assert _check(2) == [6, 0]
    st = cl.get("/api/integrity").json()
    assert st["issues"] == [] and st["checked"] == 1 and _item(mine)["verified_at"] is not None
    assert not _alerts("A file can't be read")
    # the same when the file is simply gone by the time the read fails
    gone = _file("Docs/note.txt", b"a note", days=60)
    real = extract.file_hash

    def pulled(path, size):
        if str(path).endswith("Docs/note.txt"):
            os.remove(path)
            raise OSError(errno.EIO, "Input/output error")
        return real(path, size)
    monkeypatch.setattr(extract, "file_hash", pulled)
    assert _check() == [1] and cl.get("/api/integrity").json()["issues"] == [] and gone


def test_a_drive_thats_still_gone_the_next_day_is_passed_over_too(cl, monkeypatch):
    """By then each of its files has been tried, and there was no other left to tell by: every one of them became a
    file that can't be read, with an alert for each round of the check."""
    from onenas import integrity
    films = [_file(f"USB/film{n}.mkv", b"a film %d" % n, days=90) for n in range(5)]
    _file("Docs/will.txt", b"my last will", days=60)
    back = _drive_gone(monkeypatch, "USB")
    assert _check(2) == [6, 0]
    for _ in range(2):
        _a_day_later()
        integrity._silent.clear()                   # the ten minutes for which the drive's silence is remembered are long over
        assert _check(2) == [5, 0]
        assert cl.get("/api/integrity").json()["issues"] == [] and not _alerts("A file can't be read")
    # and once it's back, its files are checked like any others
    back()
    _a_day_later()
    integrity._silent.clear()
    assert _check(2) == [5, 0]
    assert cl.get("/api/integrity").json()["checked"] == 6 and all(_item(i)["verified_at"] for i in films)


def test_a_folder_in_which_every_file_is_damaged_is_reported(cl, monkeypatch):
    """There's no other file in it to tell by, but the disk it's on gives back what's in the folders beside it."""
    _file("Wills/mine.txt", b"my last will", days=60)
    _file("Wills/yours.txt", b"your last will", days=60)
    _file("Docs/list.txt", b"a shopping list", days=50)
    for n in range(31):                             # checked more lately than those, but on another drive: they tell nothing
        _file(f"USB/film{n}.mkv", b"a film %d" % n, verified_at="now")
    _drive_gone(monkeypatch, "USB")()               # it's there, and a disk of its own
    _drive_gone(monkeypatch, "Wills", drive=False)
    assert _check(2) == [3, 0]
    issues = cl.get("/api/integrity").json()["issues"]
    assert sorted((g["path"], g["unreadable"]) for g in issues) == [("Wills/mine.txt", True), ("Wills/yours.txt", True)]
    assert len(_alerts("A file can't be read")) == 1


@pytest.mark.parametrize("no", [errno.EACCES, errno.EBUSY])
def test_a_file_onenas_may_not_read_any_more_is_no_sign_of_a_failing_disk(cl, monkeypatch, no):
    """Its rights were taken away, or it's on another computer's share, where a program has it open."""
    from onenas import extract
    will = _file("Docs/will.txt", b"my last will", days=60)
    _file("Docs/list.txt", b"a shopping list", days=50)
    real = extract.file_hash

    def shut(path, size):
        if str(path).endswith("Docs/will.txt"):
            raise OSError(no, os.strerror(no))
        return real(path, size)
    monkeypatch.setattr(extract, "file_hash", shut)
    assert _check(2) == [2, 0]
    assert cl.get("/api/integrity").json()["issues"] == [] and _item(will)["verified_at"] is None


def test_the_copy_that_cant_be_read_isnt_the_one_duplicates_keeps(cl, monkeypatch):
    """Duplicates looks whether the copy that stays opens and its first byte reads. So the file the disk doesn't give
    back could be the one that stayed, with the copy that reads in the Trash, which empties itself."""
    body = b"the wedding film " * 4000
    keep, other = _file("Photos/film.mov", body, days=60), _file("Backup/film.mov", body, days=60)
    _cant_read(monkeypatch, "Photos/film.mov")
    assert len(cl.get("/api/duplicates").json()["groups"]) == 1
    assert _check() == [2]                                      # the check has been at both by now
    assert cl.get("/api/duplicates").json()["groups"] == []     # it's no copy of anything while nobody knows what it holds
    r = cl.post("/api/duplicates/resolve", json={"keep_id": keep, "remove_ids": [other]})
    assert r.status_code == 409 and "damaged" in r.json()["detail"], r.text
    r = cl.post("/api/duplicates/resolve", json={"keep_id": other, "remove_ids": [keep]})       # nor is it cleared as one
    assert r.status_code == 200 and r.json()["moved"] == [] and "damaged" in r.json()["failed"][0]["error"], r.text
    assert os.path.isfile(_full("Backup/film.mov")) and os.path.isfile(_full("Photos/film.mov"))


def test_its_fine_doesnt_settle_a_file_that_still_cant_be_read(cl, monkeypatch):
    """Settled, it would be a good copy again for Duplicates. It's settled when it reads, or when the good copy is back."""
    from onenas import db, versions
    beach, lease = _file("Docs/beach.jpg", b"\xff\xd8 a day at the beach", days=60), _file("Docs/lease.pdf", b"%PDF-1.4 the lease", days=60)
    with db.connect() as c:
        assert versions.run_batch(c) == 1                       # OneNAS keeps a copy of the PDF, and none of the photo
    reads_again = _cant_read(monkeypatch, "Docs/beach.jpg", "Docs/lease.pdf")
    _check()
    issues = {g["path"]: g for g in cl.get("/api/integrity").json()["issues"]}
    assert issues["Docs/lease.pdf"]["has_good_copy"] and not issues["Docs/beach.jpg"]["has_good_copy"]
    was = _item(beach)["hash"]
    r = cl.post(f"/api/integrity/{issues['Docs/beach.jpg']['id']}/accept")
    assert r.status_code == 409 and "can't be read" in r.json()["detail"], r.text
    assert len(cl.get("/api/integrity").json()["issues"]) == 2 and _item(beach)["hash"] == was
    # the good copy goes back over the one the disk doesn't give back
    assert cl.post(f"/api/integrity/{issues['Docs/lease.pdf']['id']}/restore").json() == {"ok": True}
    reads_again()
    with open(_full("Docs/lease.pdf"), "rb") as f:
        assert f.read() == b"%PDF-1.4 the lease"
    assert [g["path"] for g in cl.get("/api/integrity").json()["issues"]] == ["Docs/beach.jpg"]
    # and once the other reads again, "It's fine" looks and finds it so
    assert cl.post(f"/api/integrity/{issues['Docs/beach.jpg']['id']}/accept").json() == {"ok": True}
    assert cl.get("/api/integrity").json()["issues"] == [] and _item(beach)["hash"] == was and lease


# ---------------------------------------------------------------- a scan whose searchable copy can't get its place
def _read(rel):
    """What's in it. None when it isn't there."""
    if not os.path.isfile(_full(rel)):
        return None
    with open(_full(rel), "rb") as f:
        return f.read()


def _under(rel):
    """The files in a folder and in those below it."""
    return sorted(os.path.relpath(os.path.join(d, n), _full("")) for d, _, names in os.walk(_full(rel)) for n in names)


def _ocr(monkeypatch):
    """Every PDF is a scan without text, and making one searchable takes no time."""
    from onenas import intake
    monkeypatch.setattr(intake, "pdf_needs_ocr", lambda full: True)
    monkeypatch.setattr(intake, "_ocrmypdf", lambda src, dst, image=False: _write(os.path.relpath(dst, _full("")), b"%PDF-1.7 with text"))


def _no_room(monkeypatch):
    """The disk is full at the moment the searchable copy is to get its name. Undone by the one it gives back."""
    from onenas import organize
    real = organize.place

    def place(tmp, want):
        raise OSError(errno.ENOSPC, "No space left on device", want)
    monkeypatch.setattr(organize, "place", place)
    return lambda: monkeypatch.setattr(organize, "place", real)


def test_a_scan_whose_searchable_copy_cant_get_its_place_stays_where_it_was(cl, monkeypatch):
    """The original went to _originals, and then its searchable copy couldn't take its place: the disk was full just
    then. The scan was gone from its folder, and nothing said where it was: no line to put it back by, and the index
    forgot it at the next scan."""
    from onenas import db, intake, scanner
    scan = _file("Docs/scan.pdf", b"%PDF-1.4 a scan without text")
    _ocr(monkeypatch)
    room_again = _no_room(monkeypatch)
    with db.connect() as c:
        assert intake.convert_item(c, _item(scan)) is False
    assert _read("Docs/scan.pdf") == b"%PDF-1.4 a scan without text" and _under("Docs") == ["Docs/scan.pdf"]
    assert _under("_originals") == [] and _rows("SELECT 1 FROM conversions") == []
    it = _item(scan)
    assert (it["path"], it["ocr_state"]) == ("Docs/scan.pdf", "failed") and "No space left" in it["ocr_error"] and "as it was" in it["ocr_error"]
    with db.connect() as c:
        scanner.scan(c)
    assert [r["path"] for r in _rows("SELECT path FROM items")] == ["Docs/scan.pdf"]
    # and with room again it's made searchable as ever, its original kept
    room_again()
    with db.connect() as c:
        assert intake.convert_item(c, _item(scan)) is True
    assert _read("Docs/scan.pdf") == b"%PDF-1.7 with text" and _read("_originals/Docs/scan.pdf") == b"%PDF-1.4 a scan without text"
    assert [(r["path"], r["original"]) for r in _rows("SELECT path, original FROM conversions")] == [("Docs/scan.pdf", "_originals/Docs/scan.pdf")]


def test_a_scan_in_the_inbox_stays_there_when_its_searchable_copy_cant_be_saved(cl, monkeypatch):
    """The same for a scan that has just come: it's still in the inbox, as it came, and listed."""
    from onenas import config, db, intake
    monkeypatch.setattr(config, "INBOX_FOLDER", "In")
    monkeypatch.setattr(config, "OCR_INBOX", True)
    monkeypatch.setattr(intake, "SETTLE_SECONDS", 0)
    _write("In/scan.jpg", b"\xff\xd8 a photo of a letter")
    monkeypatch.setattr(intake, "_image_to_png", lambda src, tmp: src)
    _ocr(monkeypatch)
    _no_room(monkeypatch)
    with db.connect() as c:
        assert intake.process_inbox(c) == 1
    assert _read("In/scan.jpg") == b"\xff\xd8 a photo of a letter" and _under("In") == ["In/scan.jpg"] and _under("_originals") == []
    assert [r["path"] for r in _rows("SELECT path FROM items")] == ["In/scan.jpg"] and _rows("SELECT 1 FROM conversions") == []
    assert [r["result"][:10] for r in _rows("SELECT result FROM intake_seen WHERE path = 'In/scan.jpg'")] == ["ocr failed"]


def test_a_scan_that_cant_go_back_either_is_said_to_be_in_originals(cl, monkeypatch):
    """The drive can only be read all of a sudden, as after an error: the copy can't be saved, the scan can't be put
    back, and the hidden folder the copy was made in can't be cleared away, which was all that was said then. The scan is
    kept where it is, and the reason that's shown with the file says where that is. So does the activity log. The index
    doesn't forget the file meanwhile, and once its folder can be written to again the scan goes back there (organize.recover)."""
    from onenas import db, intake, organize, scanner
    scan = _file("Docs/scan.pdf", b"%PDF-1.4 a scan without text")
    _ocr(monkeypatch)

    def place(tmp, want):
        os.chmod(_full("Docs"), 0o500)
        raise OSError(errno.EROFS, "Read-only file system", want)
    monkeypatch.setattr(organize, "place", place)
    try:
        with db.connect() as c:
            assert intake.convert_item(c, _item(scan)) is False
    finally:
        os.chmod(_full("Docs"), 0o700)
    assert _read("_originals/Docs/scan.pdf") == b"%PDF-1.4 a scan without text" and _read("Docs/scan.pdf") is None
    assert "_originals/Docs/scan.pdf" in _item(scan)["ocr_error"]
    with db.connect() as c:
        scanner.scan(c)
        assert [r["detail"] for r in _rows("SELECT detail FROM activity WHERE kind = 'system'") if "_originals/Docs/scan.pdf" in r["detail"]]
        assert _rows("SELECT id, path FROM items") == [{"id": scan, "path": "Docs/scan.pdf"}]
        assert organize.recover(c) == 1
        scanner.scan(c)
    assert _read("Docs/scan.pdf") == b"%PDF-1.4 a scan without text" and _under("_originals") == []
    assert _rows("SELECT id, path FROM items") == [{"id": scan, "path": "Docs/scan.pdf"}] and "_originals" not in _item(scan)["ocr_error"]


def test_a_scan_that_went_back_is_still_known_to_a_scan_of_the_nas_that_was_under_way(cl, monkeypatch):
    """The NAS was being looked through just when the scan was in _originals: it isn't forgotten, with its tags."""
    from onenas import config, db, intake, organize, scanner
    scan = _file("Docs/scan.pdf", b"%PDF-1.4 a scan without text", tags=["rent"])
    _file("Docs/list.txt", b"a shopping list")
    _ocr(monkeypatch)
    _no_room(monkeypatch)
    keep, walk, met = organize._transfer, scanner.walk, []

    def kept(src, dst, tmp):
        keep(src, dst, tmp)
        if dst == _full("_originals/Docs/scan.pdf"):
            met.extend(walk(config.DATA_ROOT))      # what the scan meets on its way: not this one

    def meanwhile(*a, **k):
        with db.connect() as c:
            assert intake.convert_item(c, _item(scan)) is False
        return iter(met)
    monkeypatch.setattr(organize, "_transfer", kept)
    monkeypatch.setattr(scanner, "walk", meanwhile)
    with db.connect() as c:
        assert scanner.scan(c) == 1
    assert _under("Docs") == ["Docs/list.txt", "Docs/scan.pdf"]
    assert [(r["id"], r["tags"]) for r in _rows("SELECT id, tags FROM items WHERE path = 'Docs/scan.pdf'")] == [(scan, ["rent"])]


def _the_next_scan_comes(monkeypatch):
    """Once In/scan.pdf has gone to _originals, there's another one of that name. Over when the function it gives back is called."""
    from onenas import organize
    keep = organize._transfer

    def slow(src, dst, tmp):
        keep(src, dst, tmp)
        if dst == _full("_originals/In/scan.pdf"):
            _write("In/scan.pdf", b"%PDF-1.4 the next scan")
    monkeypatch.setattr(organize, "_transfer", slow)
    return lambda: monkeypatch.setattr(organize, "_transfer", keep)


def test_a_scan_that_goes_back_doesnt_go_over_the_one_that_took_its_name(cl, monkeypatch):
    """A scanner that names every scan the same has put the next one there by the time the first can't be made
    searchable: the first goes back beside it."""
    from onenas import db, intake, organize
    _write("In/scan.pdf", b"%PDF-1.4 a scan without text")
    _ocr(monkeypatch)
    _no_room(monkeypatch)
    _the_next_scan_comes(monkeypatch)
    with db.connect() as c, pytest.raises(intake.OcrError, match=r"scan \(2\)\.pdf"):
        intake.make_searchable(c, "In/scan.pdf")
    assert _read("In/scan.pdf") == b"%PDF-1.4 the next scan" and _read("In/scan (2).pdf") == b"%PDF-1.4 a scan without text"
    assert _under("In") == ["In/scan (2).pdf", "In/scan.pdf"] and _under("_originals") == []


def test_the_next_scan_in_the_inbox_has_its_turn_when_the_one_before_it_couldnt_be_saved(cl, monkeypatch):
    """It has the name of the one that was tried, and was taken for that one: looked at already, and left without text."""
    from onenas import config, db, intake
    monkeypatch.setattr(config, "INBOX_FOLDER", "In")
    monkeypatch.setattr(config, "OCR_INBOX", True)
    monkeypatch.setattr(intake, "SETTLE_SECONDS", 0)
    _write("In/scan.pdf", b"%PDF-1.4 a scan without text")
    _ocr(monkeypatch)
    room_again, no_more = _no_room(monkeypatch), _the_next_scan_comes(monkeypatch)
    with db.connect() as c:
        assert intake.process_inbox(c) == 1
        no_more()
        room_again()
        assert intake.process_inbox(c) == 2 and intake.process_inbox(c) == 0
    assert _read("In/scan.pdf") == _read("In/scan (2).pdf") == b"%PDF-1.7 with text"
    assert _read("_originals/In/scan.pdf") == b"%PDF-1.4 the next scan" and _read("_originals/In/scan (2).pdf") == b"%PDF-1.4 a scan without text"


# ---------------------------------------------------------------- the original of a scan from before the update, put back
JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00 a small picture"
NEXT = b"%PDF-1.7 the next scan: another page of somebody's"


def _searchable_before_the_update(rel, original, days=30):
    """A scan that OneNAS made searchable `days` ago, when it didn't write down how big the copy was: the copy at
    `rel`, its original kept. The file's id and the conversion's."""
    from onenas import db
    i = _file(rel, b"%PDF-1.7 with text", days=days)
    made = time.time() - days * 86400
    os.utime(_full(rel), (made - 3, made - 3))                  # written, and then given its place and its line
    _write(f"_originals/{original}", JPEG)
    with db.connect() as c:
        c.execute("UPDATE items SET mtime = to_timestamp(%s) WHERE id = %s", (made - 3, i))
        return i, c.execute("INSERT INTO conversions (item_id, path, original, at) VALUES (%s, %s, %s, to_timestamp(%s)) RETURNING id",
                            (i, rel, f"_originals/{original}", made)).fetchone()["id"]


def test_the_next_scan_isnt_thrown_out_for_the_original_of_a_copy_from_before_the_update(cl):
    """The copy was taken out of the inbox over the network, and the scanner saved the next scan under its name before
    OneNAS looked again: for the index that's the same file. For a copy made since the update its size tells them
    apart. For one from before, "Put the original back" sent the new scan to the Trash."""
    from onenas import db, scanner
    doc, conv = _searchable_before_the_update("Inbox/scan.pdf", "Inbox/scan.jpg")
    os.rename(_full("Inbox/scan.pdf"), _full("In/Lease.pdf"))
    _write("Inbox/scan.pdf", NEXT)
    with db.connect() as c:
        scanner.scan(c)
        assert c.execute("SELECT id FROM items WHERE path = 'Inbox/scan.pdf'").fetchone()["id"] == doc
    assert cl.post(f"/api/conversions/{conv}/restore").json() == {"ok": True, "path": "Inbox/scan.jpg"}
    assert _read("Inbox/scan.pdf") == NEXT and _read("Inbox/scan.jpg") == JPEG and not os.path.exists(_full("_to_delete"))
    assert _item(doc)["path"] == "Inbox/scan.pdf" and cl.get(f"/api/items/{doc}").json()["conversion"] is None
    assert [r["path"] for r in _rows("SELECT path FROM items ORDER BY path")] == ["In/Lease.pdf", "Inbox/scan.jpg", "Inbox/scan.pdf"]


def test_a_copy_from_before_the_update_still_goes_for_its_original(cl):
    """One that still is the copy goes to the Trash, and the original takes its place: also where it was filed since."""
    doc, conv = _searchable_before_the_update("Inbox/scan.pdf", "Inbox/scan.jpg")
    os.makedirs(_full("Receipts"))
    assert cl.post("/api/fs/move", json={"item_ids": [doc], "to": "Receipts"}).json()["moved"] == 1
    assert cl.post(f"/api/conversions/{conv}/restore").json() == {"ok": True, "path": "Receipts/scan.jpg"}
    assert _under("Receipts") == ["Receipts/scan.jpg"] and _read("_to_delete/Receipts/scan.pdf") == b"%PDF-1.7 with text"
    assert _item(doc)["path"] == "Receipts/scan.jpg"
    # one that was made a moment ago, as the update found it
    doc, conv = _searchable_before_the_update("Inbox/bill.pdf", "Inbox/bill.jpg", days=0)
    assert cl.post(f"/api/conversions/{conv}/restore").json() == {"ok": True, "path": "Inbox/bill.jpg"}
    assert _under("Inbox") == ["Inbox/bill.jpg"] and _read("_to_delete/Inbox/bill.pdf") == b"%PDF-1.7 with text"


def test_a_file_older_than_the_copy_isnt_taken_for_it_either(cl):
    """Nor a paper from last year that was put where the copy was, with the date it has: a copy is written when it's made."""
    from onenas import db, scanner
    doc, conv = _searchable_before_the_update("Inbox/scan.pdf", "Inbox/scan.jpg")
    os.rename(_full("Inbox/scan.pdf"), _full("In/Lease.pdf"))
    _write("Inbox/scan.pdf", b"%PDF-1.4 last year's tax return")
    os.utime(_full("Inbox/scan.pdf"), (time.time() - 400 * 86400,) * 2)
    with db.connect() as c:
        scanner.scan(c)
    assert cl.post(f"/api/conversions/{conv}/restore").json() == {"ok": True, "path": "Inbox/scan.jpg"}
    assert _read("Inbox/scan.pdf") == b"%PDF-1.4 last year's tax return" and not os.path.exists(_full("_to_delete"))


# ---------------------------------------------------------------- the bit-rot check, while a drive is unplugged
def _films(folder, n=205):
    """A folder of `n` files, in the index and read, there since before every other file."""
    from onenas import db, extract, scanner
    for k in range(n):
        _write(f"{folder}/film{k:03}.mkv", b"a film")
    with db.connect() as c:
        scanner.scan(c, sub=folder)
        c.execute("UPDATE items SET status = 'done', hash = %s, added_at = now() - interval '90 days' WHERE path LIKE %s",
                  (extract.file_hash(_full(f"{folder}/film000.mkv"), 6), folder + "/%"))


def _waiting_in_tasks():
    from onenas import db, tasks
    with db.connect() as c:
        return tasks._waiting(c)["verify"]


def test_an_unplugged_drive_doesnt_hold_up_the_bitrot_check(cl, monkeypatch, tmp_path_factory):
    """A drive's files stay in the index while it's unplugged. To the check each of them was gone, and it didn't note
    that it had looked: they stayed first in line, 200 a round, and no file on another drive got its turn."""
    from onenas import db, scanner, storage
    _films("USB")
    will = _file("Docs/will.txt", b"my last will", days=60)
    monkeypatch.setattr(storage, "configured", lambda conn: [{"path": "/volume9", "name": "USB"}])
    monkeypatch.setattr(storage, "offline", lambda conn: ["USB"])
    away = str(tmp_path_factory.mktemp("unplugged") / "USB")
    os.rename(_full("USB"), away)
    os.makedirs(_full("USB"))                                   # what an unplugged drive leaves on the NAS: its empty folder
    with db.connect() as c:
        scanner.scan(c)
    assert _rows("SELECT count(*) AS n FROM items WHERE path LIKE 'USB/%%'")[0]["n"] == 205      # kept, rightly
    assert _check(3) == [1, 0, 0] and _item(will)["verified_at"]
    st = cl.get("/api/integrity").json()
    assert (st["checked"], st["files"], st["due"], st["issues"]) == (1, 206, 0, []) and _waiting_in_tasks() == 0
    # and once it's back its files have their turn, at once
    os.rmdir(_full("USB"))
    os.rename(away, _full("USB"))
    monkeypatch.setattr(storage, "offline", lambda conn: [])
    assert cl.get("/api/integrity").json()["due"] == 205 and _waiting_in_tasks() == 205
    assert _check(3) == [200, 5, 0] and cl.get("/api/integrity").json()["checked"] == 206


def test_files_that_cant_be_checked_go_to_the_back_of_the_line(cl, tmp_path_factory):
    """The same for files that were deleted since the last scan, or on a drive OneNAS doesn't know to be away: looked
    at once, they wait a day, and the others have their turn. So does one that was saved since the index last saw it."""
    from onenas import db, scanner
    _films("Old")
    will, notes = _file("Docs/will.txt", b"my last will", days=60), _file("Docs/notes.txt", b"notes", days=60)
    _write("Docs/notes.txt", b"notes, and a line more")
    os.rename(_full("Old"), str(tmp_path_factory.mktemp("deleted") / "Old"))
    assert _check(3) == [200, 7, 0]
    assert _item(will)["verified_at"] and not _item(notes)["verified_at"] and _waiting_in_tasks() == 0
    st = cl.get("/api/integrity").json()
    assert (st["checked"], st["files"], st["due"], st["issues"]) == (1, 207, 0, [])
    _a_day_later()
    assert _check(2) == [200, 6]                                # tried again a day later, and it was no check
    for n in range(25):                                         # (a main folder that's nearly empty all at once is asked about first)
        _write(f"New/{n}.txt", b"there")
    with db.connect() as c:                                     # the scan forgets what's gone, and reads what was saved
        scanner.scan(c)
    assert [r["path"] for r in _rows("SELECT path FROM items WHERE path NOT LIKE 'New/%%' ORDER BY path")] == ["Docs/notes.txt", "Docs/will.txt"]


# ---------------------------------------------------------------- auto-filing, and an automation that asks first
def _suggested(i, folder, reason, confidence=0.95):
    """A suggestion in Review for a file, from a rule or from the AI. Its id."""
    from onenas import db, organize
    with db.connect() as c:
        return organize.propose(c, _item(i), {"confidence": confidence, "suggested_folder": folder, "suggested_name": "", "tags": [],
                                              "reason": reason, "named": reason.startswith("Rule: ")})


def test_an_automation_that_asks_first_isnt_carried_out_by_auto_filing(cl, monkeypatch):
    """"Ask me first, in Review" on an automation, and "File inbox items without asking" on in Settings: what the
    automation left in Review is as sure as can be (1.0), so auto-filing carried it out, without asking."""
    from onenas import automations, config, db, intake
    monkeypatch.setattr(config, "INBOX_FOLDER", "In")
    monkeypatch.setattr(config, "AUTO_FILE", True)
    invoice = _file("In/invoice-acme.pdf", b"%PDF-1.4 an invoice")
    os.makedirs(_full("Bills"))
    aid = cl.post("/api/automations", json={"name": "Acme", "match": {"field": "name", "pattern": "acme"},
                                            "actions": {"folder": "Bills/Acme", "review": True}}).json()["id"]
    assert cl.post(f"/api/automations/{aid}/existing").json() == {"ok": True}
    with db.connect() as c:
        assert automations.next_batch(c) == 1
        assert [r["said"] for r in c.execute("SELECT said FROM automation_runs")] == ["a move waiting in Review"]
        assert intake.auto_file(c) == 0
    assert _item(invoice)["path"] == "In/invoice-acme.pdf" and os.path.isfile(_full("In/invoice-acme.pdf"))
    assert [(s["status"], s["to_path"], s["reason"]) for s in _rows("SELECT * FROM suggestions")] == [("pending", "Bills/Acme/invoice-acme.pdf", "Automation: Acme")]
    # a yes in Review is what moves it
    sid = _rows("SELECT id FROM suggestions")[0]["id"]
    assert cl.post(f"/api/suggestions/{sid}/approve").status_code == 200 and _item(invoice)["path"] == "Bills/Acme/invoice-acme.pdf"


def test_auto_filing_still_files_what_a_rule_or_the_ai_is_sure_of(cl, monkeypatch):
    from onenas import config, db, intake
    monkeypatch.setattr(config, "INBOX_FOLDER", "In")
    monkeypatch.setattr(config, "AUTO_FILE", True)
    for folder in ("Bills", "Letters", "Taxes"):
        os.makedirs(_full(folder))
    bill, letter, unsure = _file("In/bill.pdf", b"a bill"), _file("In/letter.pdf", b"a letter"), _file("In/return.pdf", b"a tax return")
    assert _suggested(bill, "Bills", "Rule: Bills") and _suggested(letter, "Letters", "It reads like a letter") and _suggested(unsure, "Taxes", "Maybe", 0.8)
    with db.connect() as c:
        assert intake.auto_file(c) == 2
    assert [_item(i)["path"] for i in (bill, letter, unsure)] == ["Bills/bill.pdf", "Letters/letter.pdf", "In/return.pdf"]


# ---------------------------------------------------------------- describing Immich's photos, when one can't be described
@pytest.fixture()
def ai(tmp_path, monkeypatch):
    """Signed in as the owner, with the AI add-on."""
    reset_db()
    t = client(addons=("ai",))
    from onenas import config
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    return t


def _http(status):
    """What requests raises for an answer that says no."""
    resp = requests.Response()
    resp.status_code = status
    return requests.HTTPError(f"{status} Client Error", response=resp)


class Photos:
    """An Immich with these photos, the newest first, three to a page (as tests/test_fixes_x7.py has it).
    `no_picture`: Immich has no preview of these (404). `no_words`: the AI answers with nothing for these, and at those
    it `stops` at it gives an error (500). `away`: who doesn't answer at all, "immich" (asked for a preview) or "ai".
    `trouble`: what Immich answers to all that's asked of one photo, and the AI (`no_model`) to all it's asked."""
    def __init__(self, monkeypatch, names, per=3, no_picture=(), no_words=(), stops=()):
        from addon_ai import ollama
        from onenas import config, db, media_text
        from onenas.connectors import immich
        self.names, self.per, self.no_picture, self.no_words, self.stops = list(names), per, set(no_picture), set(no_words), set(stops)
        self.asked: list[str] = []
        self.away, self.trouble, self.no_model = "", 0, 0
        monkeypatch.setattr(media_text, "_saw", 0.0, raising=False)
        monkeypatch.setattr(config, "PHOTO_CAPTIONS", True)
        monkeypatch.setattr(immich, "enabled", lambda: True)
        monkeypatch.setattr(immich, "timeline", self.timeline)
        monkeypatch.setattr(immich, "thumbnail_sized", self.preview)
        monkeypatch.setattr(immich, "asset", self.asset)
        monkeypatch.setattr(ollama, "caption", self.caption)
        with db.connect() as c:
            c.execute("DELETE FROM state WHERE key IN ('ui_seen', 'ai_ok')")       # nobody's looking, and the AI is there

    def timeline(self, page, size, kind):
        end = page * self.per
        return {"items": [{"id": n} for n in self.names[end - self.per:end]], "next": page + 1 if self.names[end:] else None}

    def preview(self, asset_id, size):
        if self.away == "immich":
            raise requests.ConnectionError("no answer")
        if self.trouble:
            raise _http(self.trouble)
        if asset_id in self.no_picture or asset_id not in self.names:
            raise _http(404)
        return asset_id.encode(), "image/jpeg"

    def asset(self, asset_id):
        if self.trouble:
            raise _http(self.trouble)
        if asset_id not in self.names:
            raise _http(400)                    # "Not found or no asset.read access"
        return {"id": asset_id}

    def caption(self, data):
        if self.away == "ai":
            raise requests.ConnectionError("no answer")
        if self.no_model:
            raise _http(self.no_model)
        if data.startswith(b"\xff\xd8"):         # none of Immich's: the plain picture it's asked about after an error
            return "a plain picture"
        name = data.decode()
        self.asked.append(name)
        if name in self.stops:
            raise _http(500)
        return "" if name in self.no_words else f"a photo of {name}"

    def left(self):
        have = {r["asset_id"] for r in _rows("SELECT asset_id FROM photo_captions")}
        return [n for n in self.names if n not in have]


def _turns(n=1, batch=4):
    from onenas import db, media_text
    with db.connect() as c:
        return [media_text.captions_next(c, batch=batch) for _ in range(n)]


def _photos_later(minutes):
    from onenas import db
    with db.connect() as c:
        c.execute("UPDATE photo_captions_aside SET at = at - make_interval(mins => %(m)s), tried = tried - make_interval(mins => %(m)s)", {"m": minutes})


def _captions_task(cl):
    t = next(t for t in cl.get("/api/tasks").json()["tasks"] if t["key"] == "captions")
    return t["state"], t["left"], t["why"]


def test_a_photo_immich_has_no_picture_of_doesnt_hold_up_the_others(ai, monkeypatch):
    """At a photo that Immich has no preview of, the turn ended, and so did every turn after it: no photo that came
    after it was ever described."""
    photos = Photos(monkeypatch, [f"p{i}" for i in range(9)], no_picture={"p1"})
    done = _turns(8)
    assert photos.left() == ["p1"] and sum(done) == 8, done
    assert "p1" not in photos.asked and _captions_task(ai) == ("waiting", 1, "Next in line. 1 couldn't be described yet and is tried again later")
    # by then Immich has made its preview
    photos.no_picture.clear()
    assert _turns() == [0] and photos.left() == ["p1"]             # not on every turn
    _photos_later(11)
    assert _turns() == [1] and photos.left() == [] and _captions_task(ai) == ("idle", 0, "")
    assert _rows("SELECT 1 FROM photo_captions_aside") == []


def test_a_photo_the_ai_has_no_words_for_is_asked_about_once_a_day_in_the_end(ai, monkeypatch):
    """The AI was asked about the same photo on every turn, and the page it's on was never finished: no older photo
    had its turn."""
    photos = Photos(monkeypatch, [f"p{i}" for i in range(9)], no_words={"p1"})
    _turns(60)
    assert photos.left() == ["p1"] and photos.asked.count("p1") == 1
    asked = []
    for hours in (1, 5, 18, 24, 24, 24, 24):
        for _ in range(hours * 4):
            _photos_later(15)
            _turns()
        asked.append(photos.asked.count("p1"))
    assert asked[0] <= 4 and asked[2] <= 8 and asked[-1] - asked[-4] == 3, asked       # less and less often: every day a time
    assert photos.left() == ["p1"] and _captions_task(ai)[:2] == ("waiting", 1)


def test_a_photo_the_ai_stops_at_doesnt_hold_up_the_others(ai, monkeypatch):
    """The model stops at some photos, a very long one say, and answers with an error. That ended the turn, and every
    turn after it, like a photo without a preview."""
    photos = Photos(monkeypatch, [f"p{i}" for i in range(9)], stops={"p1", "p4"})
    _turns(60)
    assert photos.left() == ["p1", "p4"] and photos.asked.count("p1") == 1 and _captions_task(ai)[:2] == ("waiting", 2)


def test_an_ai_that_describes_nothing_sets_no_photo_aside(ai, monkeypatch):
    """An error for every photo (the model isn't there, or has no memory to run in) says nothing of the photo."""
    photos = Photos(monkeypatch, [f"p{i}" for i in range(5)])
    photos.no_model = 404
    assert _turns(3) == [0, 0, 0] and _rows("SELECT 1 FROM photo_captions_aside") == []
    photos.no_model = 0
    assert sum(_turns(4)) == 5 and photos.left() == [] and _captions_task(ai) == ("idle", 0, "")


def test_a_photo_that_has_just_come_doesnt_wait_for_all_the_older_ones(ai, monkeypatch):
    """Immich lists a photo at once, and makes its preview after that. Set aside at that moment, it was tried again a
    day later at the soonest, and only when every other photo had been described: with a big library, weeks."""
    photos = Photos(monkeypatch, [f"p{i}" for i in range(80)], per=100)
    _turns(3)
    photos.names.insert(0, "new")
    photos.no_picture.add("new")
    _turns()
    photos.no_picture.clear()
    _turns(2)
    assert photos.left()[0] == "new"
    _photos_later(11)
    _turns()
    assert "new" not in photos.left() and len(photos.left()) > 50


def test_a_server_that_doesnt_answer_sets_no_photo_aside(ai, monkeypatch):
    """Only a no for the photo itself: with Immich or the AI away the turn ends, as it did, and the same photo is next."""
    photos = Photos(monkeypatch, [f"p{i}" for i in range(5)])
    for who in ("immich", "ai"):
        photos.away = who
        assert _turns(3) == [0, 0, 0] and _rows("SELECT 1 FROM photo_captions_aside") == [] and photos.asked == []
    photos.away = ""
    assert sum(_turns(4)) == 5 and photos.left() == [] and _captions_task(ai) == ("idle", 0, "")


def test_a_photo_thats_gone_from_immich_isnt_waited_for(ai, monkeypatch):
    photos = Photos(monkeypatch, [f"p{i}" for i in range(4)], no_words={"p2"})
    _turns(4)
    assert photos.left() == ["p2"] and _captions_task(ai)[:2] == ("waiting", 1)
    # while it's being restarted, say, Immich answers with errors: that's no word of the photo
    photos.trouble = 502
    _photos_later(25 * 60)
    _turns()
    assert _captions_task(ai)[:2] == ("waiting", 1)
    photos.trouble = 0
    photos.names.remove("p2")                                       # deleted in Immich
    _photos_later(25 * 60)
    _turns()
    assert _rows("SELECT 1 FROM photo_captions_aside") == [] and _captions_task(ai) == ("idle", 0, "")


def test_the_number_of_photos_left_counts_those_set_aside(ai, monkeypatch):
    """By ones and by the dozen, with some that can't be described among them, and Immich or the AI away at times: a
    number that Tasks has is the number of photos without a description. (The same each time it's run.)"""
    import random
    from onenas import db, media_text
    said = {"none": 0, "some": 0}
    with db.connect() as c:
        for seed in range(12):
            r = random.Random(seed)
            for t in ("photo_captions", "photo_captions_aside"):
                c.execute(f"DELETE FROM {t}")
            c.execute("DELETE FROM state WHERE key LIKE 'captions%%'")
            names = [f"p{i}" for i in range(r.randint(0, 40))]
            cant = set(r.sample(names, min(len(names), r.randint(0, 4))))
            photos, came, turn = Photos(monkeypatch, names, per=r.choice([3, 6, 9]), no_picture={n for n in cant if r.random() < 0.5}), 0, 0
            photos.stops = {n for n in cant - photos.no_picture if r.random() < 0.3}
            photos.no_words = cant - photos.no_picture - photos.stops
            while turn < 60 or set(photos.left()) != cant or media_text.captions_left(c) != len(cant):
                if turn < 60 and r.random() < 0.2:
                    many = r.choice([1, 1, 2, 3, 5, 12])
                    new = [f"n{came + i}" for i in range(many)]
                    photos.names[:0] = new
                    came += many
                    if r.random() < 0.3:
                        cant.add(new[0])
                        photos.no_words.add(new[0])
                photos.away = r.choice(["", "", "", "", "", "", "", "", "ai", "immich"]) if turn < 60 else ""
                if r.random() < 0.1:
                    c.execute("UPDATE photo_captions_aside SET tried = tried - interval '25 hours'")
                media_text.captions_next(c, batch=r.choice([1, 2, 4]))
                n = media_text.captions_left(c)
                if n is not None:
                    assert n == len(photos.left()), (seed, turn)
                    said["some" if n else "none"] += 1
                turn += 1
                assert turn < 300, (seed, photos.left(), cant)
    assert said["some"] > 100 and said["none"] > 10, said


# ---------------------------------------------------------------- when a video was taken
@pytest.fixture()
def new_york(monkeypatch):
    """The NAS is in New York: four hours behind UTC in July, five in January."""
    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.fixture()
def probed(monkeypatch, tmp_path):
    """What OneNAS reads out of a video whose own words on itself are these (as ffprobe gives them), and whose file has
    this date (long after it was taken, if none is given): a time on the clock in New York."""
    from datetime import datetime
    from types import SimpleNamespace
    from onenas import formats
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"a video")

    def read(saved="2025-03-01T12:00:00", length=2.0, **tags):
        at = datetime.fromisoformat(saved).timestamp()
        os.utime(clip, (at, at))
        monkeypatch.setattr(formats.subprocess, "run", lambda *a, **k: SimpleNamespace(
            stdout=json.dumps({"format": {"duration": str(length), "tags": tags}, "streams": []})))
        return formats.read_video(str(clip))["meta"].get("DateTimeOriginal")
    monkeypatch.setattr(formats.shutil, "which", lambda name: "/usr/bin/" + name)
    return read


def test_a_videos_moment_in_utc_is_kept_as_the_time_on_the_nas_clock(new_york, probed):
    """An Android phone, say, writes the moment a video was taken, in UTC. Its digits were kept as the time on the
    clock: one taken at 9:30 in the evening of the 4th of July stood in Photos under 1:30 the next morning."""
    assert probed(creation_time="2024-07-05T01:30:00.000000Z") == "2024-07-04T21:30:00"
    assert probed(creation_time="2024-01-05T01:30:00Z") == "2024-01-04T20:30:00"             # winter time
    assert probed(creation_time="2024-07-05T03:30:00+02:00") == "2024-07-04T21:30:00"        # a zone of its own
    # an iPhone writes the time on its own clock beside it, and that's taken as it is, wherever it was
    assert probed(**{"creation_time": "2024-07-05T04:30:00.000000Z", "com.apple.quicktime.creationdate": "2024-07-04T21:30:00-0700"}) == "2024-07-04T21:30:00"
    # one that names no zone is a time on a clock already, and what can't be read as a time stays as it was written
    assert probed(creation_time="2024-07-04T21:30:00") == "2024-07-04T21:30:00"
    assert probed(creation_time="2024-07-04 21:30:00") == "2024-07-04 21:30:00"
    assert probed(creation_time="July 4th, in the evening") == "July 4th, in the ev"
    assert probed(title="no date at all") is None


def test_a_camera_that_calls_the_time_on_its_clock_utc_keeps_its_evening(new_york, probed):
    """Many cameras know of no time zone, and write what their clock says where the moment in UTC belongs. Such a video
    was right, beside the camera's photos, as long as the digits were kept. The date of its file tells the two apart."""
    camera, phone = "2024-07-04T21:30:00.000000Z", "2024-07-05T01:30:00.000000Z"
    for saved in ("2024-07-04T21:30:00", "2024-07-04T21:40:03"):                             # ten minutes of fireworks
        assert probed(saved, 600, creation_time=camera) == probed(saved, 600, creation_time=phone) == "2024-07-04T21:30:00"
    # a file that was saved at some other time says nothing: it's taken at its word
    for saved in ("2024-07-04T23:30:00", "2024-07-04T20:30:00", "2025-03-01T12:00:00"):
        assert probed(saved, 600, creation_time=phone) == "2024-07-04T21:30:00" and probed(saved, 600, creation_time=camera) == "2024-07-04T17:30:00"
    # nor does one that goes with both: an hour from London, a long one from a phone
    os.environ["TZ"] = "Atlantic/Azores"
    time.tzset()
    assert probed("2024-01-05T01:40:00", 6000, creation_time="2024-01-05T01:30:00Z") == "2024-01-05T00:30:00"


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="no ffmpeg here")
def test_a_video_from_a_camera_stands_under_its_evening_in_photos(cl, new_york):
    """The same with a real video, read as the worker reads it, where Photos and Import have it."""
    from datetime import datetime
    from onenas import db, extract, importer, scanner
    rel = "Clips/VID_20240704_213000.mp4"           # as such a phone names it, by its clock
    os.makedirs(_full("Clips"))
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=16x16:d=0.2",
                    "-metadata", "creation_time=2024-07-05T01:30:00.000000Z", "-y", _full(rel)], check=True, timeout=30)
    with db.connect() as c:
        i = scanner.index_one(c, rel)
        extract.process_batch(c)
    assert _item(i)["meta"]["DateTimeOriginal"] == "2024-07-04T21:30:00"
    assert [p["taken"] for p in cl.get("/api/photos/nas").json()["items"] if p["id"] == i] == ["2024-07-04T21:30:00"]
    assert datetime.fromtimestamp(importer.video_date(_full(rel))).isoformat() == "2024-07-04T21:30:00"     # as Import has it


# ---------------------------------------------------------------- the bit-rot check: a damaged file that was put right
def _rot(rel, body):
    """Change what a file holds and keep its size and date, the way damage does (and a backup that puts it right)."""
    st = os.stat(_full(rel))
    assert len(body) == st.st_size
    with open(_full(rel), "r+b") as f:
        f.write(body)
    os.utime(_full(rel), ns=(st.st_atime_ns, st.st_mtime_ns))


def _log(word):
    return [r["detail"] for r in _rows("SELECT detail FROM activity WHERE detail LIKE %s ORDER BY id", f"%{word}%")]


def _a_month_later():
    from onenas import db
    with db.connect() as c:
        c.execute("UPDATE items SET verified_at = verified_at - interval '31 days', verify_tried = verify_tried - interval '31 days'")


def test_a_damaged_file_thats_put_right_is_no_problem_any_more(cl):
    """Put right from your own backup, with its date kept, the file matched again at the next check. The problem
    stayed on Status all the same, and the file out of Duplicates, until somebody pressed "It's fine"."""
    body = b"my last will " * 3000
    will, copy = _file("Docs/will.txt", body, days=60), _file("Backup/will.txt", body, days=60)
    lease = _file("Docs/lease.txt", b"the lease", days=60)
    _rot("Docs/will.txt", b"my lost will " * 3000)
    _rot("Docs/lease.txt", b"the leash")
    assert _check(2) == [3, 0]
    assert sorted(g["path"] for g in cl.get("/api/integrity").json()["issues"]) == ["Docs/lease.txt", "Docs/will.txt"]
    assert cl.get("/api/duplicates").json()["groups"] == [] and len(_alerts("A file changed by itself")) == 1
    _rot("Docs/will.txt", body)                                 # from a backup
    _a_month_later()
    assert _check(2) == [3, 0]
    st = cl.get("/api/integrity").json()
    assert [g["path"] for g in st["issues"]] == ["Docs/lease.txt"] and st["resolved"] == 1          # the other is still true
    assert cl.get(f"/api/items/{will}").json()["damaged"] is False and cl.get(f"/api/items/{lease}").json()["damaged"] is True
    assert _item(will)["verified_at"] and st["checked"] == 2 and copy
    assert [g["copies"] for g in cl.get("/api/duplicates").json()["groups"]] == [2]                # a copy like any other again
    assert _log("Docs/will.txt") == ["The bit-rot check found Docs/will.txt as it should be again"]
    assert _alerts("A file changed by itself") == []            # and nothing is told twice of the one that's left


def test_a_file_with_a_problem_is_looked_at_again_the_next_day(cl):
    """Not in a month, when everything has its turn again: the problem would stay that long after the file was put right."""
    will = _file("Docs/will.txt", b"my last will", days=60)
    _rot("Docs/will.txt", b"my lost will")
    assert _check(2) == [1, 0]
    _rot("Docs/will.txt", b"my last will")
    assert _check() == [0] and len(cl.get("/api/integrity").json()["issues"]) == 1
    _a_day_later()
    assert _check(2) == [1, 0] and cl.get("/api/integrity").json()["issues"] == [] and _item(will)["verified_at"]


def test_a_damaged_file_thats_only_saved_again_stays_a_problem(cl):
    """Opened and saved as it is now, or its date set anew by some tool: the index reads it again and the check finds
    what the index has. That isn't the file as it was, and whether it's fine is for a person to say."""
    from onenas import db, extract, scanner
    will = _file("Docs/will.txt", b"my last will", days=60)
    _rot("Docs/will.txt", b"my lost will")
    assert _check() == [1]
    os.utime(_full("Docs/will.txt"))
    with db.connect() as c:
        scanner.scan(c)
        extract.process_batch(c)
        c.execute("UPDATE items SET status = 'done' WHERE id = %s", (will,))
    assert _item(will)["hash"] == extract.file_hash(_full("Docs/will.txt"), 12)
    _a_month_later()
    assert _check() == [1] and [g["path"] for g in cl.get("/api/integrity").json()["issues"]] == ["Docs/will.txt"]
    assert cl.post(f"/api/integrity/{cl.get('/api/integrity').json()['issues'][0]['id']}/accept").json() == {"ok": True}
    assert cl.get("/api/integrity").json()["issues"] == []


# ---------------------------------------------------------------- the Library: where a book was left off
def _book(rel):
    """A book in the Library. Its id."""
    from onenas import db
    book = _file(rel, b"a book")
    with db.connect() as c:
        c.execute("INSERT INTO library (item_id, kind, path, title, grp) SELECT id, 'book', path, 'Long', path FROM items WHERE id = %s", (book,))
    return book


def _progress(cl, book, **said):
    r = cl.put(f"/api/library/progress/{book}", json=said)
    assert r.status_code == 200, r.text
    kept = _rows("SELECT position, place, done FROM library_progress WHERE item_id = %s", book)[0]
    return r.json()["done"], kept["done"], kept["place"], round(kept["position"], 4)


@pytest.mark.parametrize("name", ["Long.pdf", "Long.cbz"])
@pytest.mark.parametrize("page, of", [(2986, 3000), (399, 400), (200, 201)])
def test_a_book_read_by_pages_isnt_finished_before_its_last_page(cl, name, page, of):
    """A book counted as read at 99.5 % of it. A PDF or a comic of more than 200 pages was so marked a page or more
    before its last (the reader sends page - 1 over the pages as the place): closed there, it left "Continue reading"
    and opened at its first page the next time."""
    book = _book(f"Books/{name}")
    assert _progress(cl, book, position=(page - 1) / of, place=str(page - 1)) == (False, False, str(page - 1), round((page - 1) / of, 4))
    # on its last page it is, which the reader says with a 1
    assert _progress(cl, book, position=1, place=str(of - 1)) == (True, True, str(of - 1), 0.0)


def test_a_book_of_text_is_finished_near_its_end_and_marking_by_hand_is_as_it_was(cl):
    """An EPUB's place is a share of its text, and its last screen is seldom the very end of it: 99.5 % stays."""
    book = _book("Books/Novel.epub")
    assert _progress(cl, book, position=0.99, place="11:0.4") == (False, False, "11:0.4", 0.99)
    assert _progress(cl, book, position=0.996, place="11:0.9") == (True, True, "11:0.9", 0.0)
    comic = _book("Books/Long.cbz")
    assert _progress(cl, comic, done=True)[:2] == (True, True) and _progress(cl, comic, done=False)[:2] == (False, False)


# ---------------------------------------------------------------- a place that isn't a number
NO_PLACES = ['{"position": 1e999}', '{"position": 40, "duration": 1e999}', '{"position": -1e999}', '{"position": NaN}', '{"position": 40, "duration": NaN}',
             '{"position": Infinity, "duration": 4200}', '{"position": 1%s}' % ("0" * 400), '{"position": 1e39}', '{"position": 40, "duration": 1e300}']


@pytest.mark.parametrize("body", NO_PLACES)
def test_a_place_in_a_recording_that_isnt_a_number_is_refused(cl, body):
    """1e999 is a number to whoever sends it and none to keep: it was kept, and from then on that account's "Continue
    listening" was a bare server error, until the place was saved again."""
    talk = _file("Talks/lecture.mp3", b"ID3 a lecture")
    r = cl.put(f"/api/music/position/{talk}", content=body, headers={"Content-Type": "application/json"})
    assert (r.status_code, r.json()) == (400, {"detail": "bad position"}) and _rows("SELECT 1 FROM listen_progress") == []
    assert cl.get("/api/music/continue").json() == []
    # a place that is one is kept as ever, also the very first of the recording
    assert cl.put(f"/api/music/position/{talk}", json={"position": 1e-300, "duration": 4200}).json() == {"ok": True} and cl.get("/api/music/continue").json() == []
    assert cl.put(f"/api/music/position/{talk}", json={"position": 65.5, "duration": 4200}).json() == {"ok": True}
    assert [(t["id"], t["position"], t["duration"]) for t in cl.get("/api/music/continue").json()] == [(talk, 65.5, 4200)]


@pytest.mark.parametrize("body", NO_PLACES)
def test_a_place_in_a_film_that_isnt_a_number_is_refused(cl, body):
    """The Library's "Continue watching" takes its places the same way."""
    from onenas import db
    film = _file("Films/Heat (1995).mkv", b"a film")
    with db.connect() as c:
        c.execute("INSERT INTO library (item_id, kind, path, title, grp) SELECT id, 'movie', path, 'Heat', path FROM items WHERE id = %s", (film,))
    r = cl.put(f"/api/library/progress/{film}", content=body, headers={"Content-Type": "application/json"})
    assert (r.status_code, r.json()) == (400, {"detail": "bad position"}) and _rows("SELECT 1 FROM library_progress") == []
    assert cl.put(f"/api/library/progress/{film}", json={"position": 65.5, "duration": 4200}).json() == {"done": False, "next": None}
    assert [(p["position"], p["duration"]) for p in _rows("SELECT position, duration FROM library_progress")] == [(65.5, 4200)]


# ---------------------------------------------------------------- the Library: a themoviedb.org key that isn't taken
GOOD_KEY, BAD_KEY = "a1" * 16, "b2" * 16


@pytest.fixture()
def tmdb(cl, monkeypatch, tmp_path):
    """A themoviedb.org of this test's own, on this computer: it knows GOOD_KEY, and can be told to answer badly. What it
    was asked is in its list. Nothing here asks the real one."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from urllib.parse import parse_qs, urlparse
    from onenas import config, library
    asked: list[str] = []
    mood = {"status": 0, "poster": None}

    class Fake(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            u = urlparse(self.path)
            asked.append(u.path)
            status, said = 200, {"genres": [{"id": 1, "name": "Animation"}]}
            if mood["status"]:
                status, said = mood["status"], {"success": False}
            elif u.path.startswith("/img/"):
                status, said = 404 if "gone" in u.path else 503, {}
            elif parse_qs(u.query).get("api_key") != [GOOD_KEY]:
                status, said = 401, {"status_code": 7, "status_message": "Invalid API key: You must be granted a valid key.", "success": False}
            elif "search" in u.path:
                said = {"results": [{"id": 7, "title": "Up", "release_date": "2009-05-28", "overview": "Balloons.", "genre_ids": [1], "poster_path": mood["poster"]}]}
            body = json.dumps(said).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(library, "API", f"http://127.0.0.1:{srv.server_address[1]}")
    monkeypatch.setattr(library, "IMG", f"http://127.0.0.1:{srv.server_address[1]}/img")
    monkeypatch.setattr(library, "CACHE", str(tmp_path / "posters"))
    monkeypatch.setattr(library, "_wait_until", 0.0)
    monkeypatch.setattr(library, "_genres", {})
    monkeypatch.setattr(config, "TMDB_KEY", "")
    yield type("Tmdb", (), {"asked": asked, "mood": mood})
    srv.shutdown()
    srv.server_close()


def _film(rel="Movies/Up (2009).mp4"):
    """A film the Library has sorted and themoviedb.org hasn't been asked about. Its id."""
    from onenas import db, library
    i = _file(rel)
    with db.connect() as c:
        library._swept = 0
        assert library.next_batch(c) == 1
    return i


def _looked_up():
    """One turn of the Library's job, as the worker gives it. How many films it got from themoviedb.org."""
    from onenas import db, library
    with db.connect() as c:
        return library.next_batch(c)


def _said(cl):
    return cl.get("/api/library").json().get("tmdb_said")


def test_the_library_says_that_themoviedb_didnt_accept_the_key(cl, tmdb, monkeypatch):
    """A key that themoviedb.org refuses was said in the log and nowhere else: posters and descriptions never came, and
    the Library gave no reason."""
    from onenas import config, library
    film = _film()
    assert _said(cl) is None and _looked_up() == 0 and tmdb.asked == []         # without a key nobody is asked, and nothing is said
    monkeypatch.setattr(config, "TMDB_KEY", BAD_KEY)
    assert _said(cl) is None                                                     # nor before it has been tried
    assert _looked_up() == 0 and library._wait_until > time.time()
    assert _said(cl) == "themoviedb.org didn't accept the key in Settings → Photos & media → Movies & books, so no posters or descriptions come from it."
    assert cl.get("/api/library").json()["tmdb"] is True
    # the other accounts can't change the key: they aren't told about it
    assert cl.post("/api/accounts", json={"name": "Kid", "password": "Another-Horse-43-Battery", "role": "viewer"}).status_code == 200
    from fastapi.testclient import TestClient
    from onenas import api
    kid = TestClient(api.app)
    assert kid.post("/api/login", json={"name": "Kid", "password": "Another-Horse-43-Battery"}).status_code == 200
    assert "tmdb_said" not in kid.get("/api/library").json() and _said(cl)
    # the right key is tried at once, not half an hour later, and nothing is said of the one before it
    monkeypatch.setattr(config, "TMDB_KEY", GOOD_KEY)
    assert _said(cl) is None
    assert _looked_up() == 1 and _said(cl) is None
    assert cl.get(f"/api/library/movies/one?id={film}").json()["overview"] == "Balloons."


def test_the_library_says_that_themoviedb_didnt_answer(cl, tmdb, monkeypatch):
    from onenas import config, library
    _film()
    monkeypatch.setattr(config, "TMDB_KEY", GOOD_KEY)
    tmdb.mood["status"] = 503
    assert _looked_up() == 0
    assert _said(cl) == "themoviedb.org didn't answer as expected, so posters and descriptions wait. It's asked again within half an hour."
    asked = len(tmdb.asked)
    assert _looked_up() == 0 and len(tmdb.asked) == asked       # the same key isn't tried again before that
    tmdb.mood["status"] = 0
    monkeypatch.setattr(library, "_wait_until", 0.0)            # half an hour later
    assert _looked_up() == 1 and _said(cl) is None
    # nobody answers at all
    _film("Movies/Heat (1995).mkv")
    monkeypatch.setattr(library, "API", "http://127.0.0.1:9")
    assert _looked_up() == 0
    assert _said(cl) == "themoviedb.org couldn't be reached, so posters and descriptions wait. It's asked again within half an hour."
    assert _rows("SELECT value FROM state WHERE value LIKE %s", f"%{GOOD_KEY}%") == []         # the key itself is kept in Settings only


def test_a_poster_that_isnt_there_any_more_doesnt_hold_up_the_other_films(cl, tmdb, monkeypatch):
    """themoviedb.org can name a poster it no longer has. The newest film is asked about first, so with one of those the
    same film was asked about every half hour, that was the end of it each time, and no other film ever had its turn."""
    from onenas import config, library
    _film("Movies/Heat (1995).mkv")
    up = _film()
    monkeypatch.setattr(config, "TMDB_KEY", GOOD_KEY)
    tmdb.mood["poster"] = "/busy.jpg"                           # one that can't be had right now is waited for, as before
    assert _looked_up() == 0 and _said(cl).startswith("themoviedb.org didn't answer as expected")
    assert [r["title"] for r in _rows("SELECT title FROM library WHERE looked_up IS NULL ORDER BY title")] == ["Heat", "Up"]
    monkeypatch.setattr(library, "_wait_until", 0.0)
    tmdb.mood["poster"] = "/gone.jpg"
    assert _looked_up() == 2 and _said(cl) is None and "/img/gone.jpg" in tmdb.asked
    assert cl.get(f"/api/library/movies/one?id={up}").json()["overview"] == "Balloons."          # the rest is there all the same
    assert _rows("SELECT title FROM library WHERE looked_up IS NULL OR cover IS NOT NULL") == []


def test_nothing_is_said_of_themoviedb_when_nothing_waits_for_it(cl, tmdb, monkeypatch):
    """The film it couldn't be asked about is gone since: there's nothing to ask, so nothing would ever take the
    sentence away again."""
    from onenas import config, db, library
    film = _film()
    monkeypatch.setattr(config, "TMDB_KEY", BAD_KEY)
    assert _looked_up() == 0 and _said(cl)
    with db.connect() as c:
        c.execute("DELETE FROM items WHERE id = %s", (film,))
    assert _rows("SELECT 1 FROM library") == [] and _said(cl)   # until its turn comes again
    monkeypatch.setattr(library, "_wait_until", 0.0)
    assert _looked_up() == 0 and _said(cl) is None


# ---------------------------------------------------------------- PDF forms: locking one whose boxes aren't all shown
def _boxes(cl, item):
    return {f["name"]: f["value"] for f in cl.get(f"/api/pdf/{item}/form").json()["fields"]}


def _needs_drawing(item):
    """Whether the PDF asks whoever opens it to draw the answers (a viewer then draws those OneNAS didn't)."""
    import pikepdf
    with pikepdf.open(_full(_item(item)["path"])) as pdf:
        return bool(pdf.Root.AcroForm.get("/NeedAppearances", False))


def test_lock_is_refused_when_a_form_has_more_boxes_than_are_shown(cl, monkeypatch):
    """The page shows the first 3,000 boxes and says to fill in the others in Adobe Reader. "Lock the answers" closed
    every box all the same, those never shown too: they couldn't be filled in afterwards in that copy."""
    from onenas import pdf_forms
    from test_round21 import _form
    form = _file("Forms/application.pdf", _form())
    before = open(_full("Forms/application.pdf"), "rb").read()
    monkeypatch.setattr(pdf_forms, "MAX_FIELDS", 5)             # of its six
    d = cl.get(f"/api/pdf/{form}/form").json()
    assert d["more"] is True and [f["name"] for f in d["fields"]] == ["applicant.name", "notes", "ssn4", "pets", "term"]
    for how in ({"name": "done"}, {"replace": True}):
        r = cl.post("/api/pdf/fill", json={"item": form, "values": {"applicant.name": "Ada"}, "lock": True, **how})
        assert r.status_code == 409 and "more boxes than are shown" in r.json()["detail"] and "without locking" in r.json()["detail"], r.text
    assert os.listdir(_full("Forms")) == ["application.pdf"] and open(_full("Forms/application.pdf"), "rb").read() == before
    # without the lock it's saved as ever, and the box that wasn't shown is still one to fill in
    r = cl.post("/api/pdf/fill", json={"item": form, "values": {"applicant.name": "Ada"}, "name": "done"})
    assert r.status_code == 200, r.text
    monkeypatch.setattr(pdf_forms, "MAX_FIELDS", 3000)
    assert _boxes(cl, r.json()["id"]) == {"applicant.name": "Ada", "notes": "", "ssn4": "", "pets": "", "term": "", "state": "NC"}


def test_lock_still_closes_a_form_whose_boxes_are_all_shown(cl, monkeypatch):
    from onenas import pdf_forms
    from test_round21 import _form
    form = _file("Forms/application.pdf", _form(need=True))
    for most in (3000, 6):                                      # six is as many as it has
        monkeypatch.setattr(pdf_forms, "MAX_FIELDS", most)
        r = cl.post("/api/pdf/fill", json={"item": form, "values": {"applicant.name": "Ada"}, "lock": True, "name": f"locked {most}"})
        assert r.status_code == 200, r.text
        assert _boxes(cl, r.json()["id"]) == {} and cl.get(f"/api/pdf/{r.json()['id']}").json()["form"] == 0
    # and one that's only filled in has all its answers drawn by OneNAS: nobody is asked to draw them again
    r = cl.post("/api/pdf/fill", json={"item": form, "values": {"applicant.name": "Ada"}, "name": "filled"})
    assert r.status_code == 200 and _needs_drawing(form) and not _needs_drawing(r.json()["id"])


def test_answers_in_boxes_that_arent_shown_are_still_drawn_by_whoever_opens_the_copy(cl, monkeypatch):
    """A form can leave the drawing of its answers to the viewer. OneNAS draws those of the boxes it lists and took
    that request away: an answer already in a box past the last one listed was then drawn by nobody."""
    from onenas import pdf_forms
    from test_round21 import _form
    form = _file("Forms/application.pdf", _form(need=True))
    monkeypatch.setattr(pdf_forms, "MAX_FIELDS", 5)
    r = cl.post("/api/pdf/fill", json={"item": form, "values": {"applicant.name": "Ada"}, "name": "filled"})
    assert r.status_code == 200 and _needs_drawing(r.json()["id"])


# ---------------------------------------------------------------- Photos: the first page behind a big copy's short videos
def _live_photos(n, folder="Phone", first=1):
    """Live Photos as a phone's copy leaves them until OneNAS has read the videos: each photo is dated by its camera,
    and each one's short video by the day it was copied, which is after every photo."""
    from onenas import db
    name = "'IMG_' || lpad(n::text, 6, '0')"
    with db.connect() as c:
        c.execute(f"""INSERT INTO items (path, name, ext, size, mtime, status, meta)
                      SELECT %s || '/' || {name} || '.HEIC', {name} || '.HEIC', '.heic', 2000000, '2026-12-01T09:00:00+00:00', 'done',
                             jsonb_build_object('DateTimeOriginal', to_char(timestamp '2025-01-01' + n * interval '1 minute', 'YYYY-MM-DD"T"HH24:MI:SS'))
                      FROM generate_series(%s::int, %s::int) n""", (folder, first, first + n - 1))
        c.execute(f"""INSERT INTO items (path, name, ext, size, mtime, status)
                      SELECT %s || '/' || {name} || '.MOV', {name} || '.MOV', '.mov', 3000000, '2026-12-01T09:00:00+00:00', 'new'
                      FROM generate_series(%s::int, %s::int) n""", (folder, first, first + n - 1))


def _pages(cl, **p):
    """The NAS's own Photos read to its end the way both apps' Photos pages do, by following `next`: the pages' names."""
    pages, page = [], 1
    while page:
        r = cl.get("/api/photos/nas", params={**p, "page": page}).json()
        assert r["next"] is None or r["next"] > page, (page, r["next"])
        pages.append([x["name"] for x in r["items"]])
        page = r["next"]
    return pages


def test_the_first_page_of_photos_isnt_empty_behind_a_big_copys_short_videos(cl):
    """More than 2,400 Live Photos' videos in a row, newer than every photo: the first page came back empty with a next
    one named. Both apps' Photos ask on by themselves; the iPhone app's Home takes the first page, and showed no photos."""
    _live_photos(2600)
    r = cl.get("/api/photos/nas").json()
    assert [p["name"] for p in r["items"]][:2] == ["IMG_002600.HEIC", "IMG_002599.HEIC"] and len(r["items"]) >= 120
    assert {p["kind"] for p in r["items"]} == {"image"} and all(p.get("live_id") for p in r["items"]) and r["next"]
    # read to the end: every photo once, and no short video as a tile of its own
    pages = _pages(cl)
    names = [n for page in pages for n in page]
    assert len(names) == 2600 == len(set(names)) and not [n for n in names if n.endswith(".MOV")] and all(pages[:-1])
    # the same for a page further on, and under Videos there are none: said at once, not after a row of empty pages
    assert _pages(cl, kind="videos") == [[]]
    assert cl.get("/api/photos/nas?page=2").json()["items"][0]["name"] == "IMG_002600.HEIC"         # behind 2,480 videos still


def test_photos_reads_on_only_for_so_long_for_one_page(cl, monkeypatch):
    """A slow NAS, and more short videos in a row than it gets through in a few seconds: the page is short or empty and
    names the next, as before, and whoever asks on gets every photo once. A request that went on for as long as it takes
    would be given up by the iPhone app after half a minute, each time anew."""
    from onenas.routes import photos
    real, now = photos._live_halves, [0.0]

    def slowly(c, rows):
        now[0] += 1
        return real(c, rows)
    monkeypatch.setattr(photos, "_live_halves", slowly)
    monkeypatch.setattr(photos, "time", type("Clock", (), {"monotonic": staticmethod(lambda: now[0])}))
    monkeypatch.setattr(photos, "NAS_READS", (600, 1200))
    monkeypatch.setattr(photos, "NAS_SECONDS", 2.0)                      # it gets through 600 files in a second
    _live_photos(3000)
    r = cl.get("/api/photos/nas").json()
    assert r["items"] == [] and r["next"] == 11                 # 1,200 rows, ten pages of 120, in its two seconds
    monkeypatch.setattr(photos, "NAS_SECONDS", 0.0)             # however slow it is, each request gets some way further
    assert cl.get("/api/photos/nas").json()["next"] == 6
    names = [n for page in _pages(cl) for n in page]
    assert len(names) == 3000 == len(set(names)) and not [n for n in names if n.endswith(".MOV")]


@pytest.mark.parametrize("change", ["more files come in", "a video is read"])
def test_a_page_of_photos_read_while_files_come_in_has_each_photo_once(cl, monkeypatch, change):
    """The page is read in two goes here, and the copy is still going on: a file that came in between the two moved all the
    others along by one, so the last photos of the first go were the first of the second as well."""
    from onenas.routes import photos
    real, reads = photos._live_halves, []
    monkeypatch.setattr(photos, "NAS_READS", (600, 1200))
    _live_photos(700)
    _rows("UPDATE items SET mtime = '2026-12-01T10:00:00+00:00' WHERE ext = '.mov' AND id IN (SELECT id FROM items WHERE ext = '.mov' ORDER BY id LIMIT 550) RETURNING id")
    _rows("""INSERT INTO items (path, name, ext, size, mtime, status)
             SELECT 'Phone/today ' || n || '.jpg', 'today ' || n || '.jpg', '.jpg', 1, timestamptz '2026-12-01T09:59:00+00:00' - n * interval '1 second', 'done'
             FROM generate_series(1, 90) n RETURNING id""")       # 50 of these are in the first 600 rows, 40 in the next

    def meanwhile(c, rows):
        reads.append(len(rows))
        if len(reads) == 1:
            _rows("INSERT INTO items (path, name, ext, size, mtime, status) SELECT 'Phone/new ' || n || '.mov', 'new ' || n || '.mov', '.mov', 1, '2026-12-02T09:00:00+00:00', 'new' "
                  "FROM generate_series(1, 20) n RETURNING id" if change == "more files come in" else
                  "UPDATE items SET mtime = '2020-01-01T00:00:00+00:00' WHERE id IN (SELECT id FROM items WHERE ext = '.mov' ORDER BY id LIMIT 20) RETURNING id")
        return real(c, rows)
    monkeypatch.setattr(photos, "_live_halves", meanwhile)
    names = [p["name"] for p in cl.get("/api/photos/nas").json()["items"]]
    assert len(reads) > 1 and names[:90] == [f"today {n}.jpg" for n in range(1, 91)] and len(names) == len(set(names))


# ---------------------------------------------------------------- earlier versions: one that can't be put back
def _a_version(cl, rel="Papers/lease.txt", first=b"the first lease", now=b"the lease as it is now"):
    """A document with one earlier version kept, changed since. Its id, and a call that puts the version back."""
    from onenas import db, versions
    doc = _file(rel, first, days=60)
    with db.connect() as c:
        assert versions.run_batch(c) == 1
    vid = cl.get(f"/api/items/{doc}/versions").json()[0]["id"]
    _write(rel, now)
    return doc, lambda: cl.post(f"/api/items/{doc}/versions/{vid}/restore")


def _store_on_another_drive(monkeypatch, cant_remove=False):
    """The copy that's moved over the file finds no room, and the store of earlier versions is on another drive than the
    file, so what was written can't be moved there either."""
    real_replace, real_rename, real_unlink = os.replace, os.rename, os.unlink
    ours = lambda p: os.path.basename(str(p)).startswith(".onenas-restore-")

    def replace(src, dst, **k):
        if ours(src):
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_replace(src, dst, **k)

    def rename(src, dst, **k):
        if ours(src):
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        return real_rename(src, dst, **k)

    def unlink(p, **k):
        if cant_remove and ours(p):
            raise PermissionError(errno.EPERM, "Operation not permitted")
        return real_unlink(p, **k)
    monkeypatch.setattr(os, "replace", replace)
    monkeypatch.setattr(os, "rename", rename)
    monkeypatch.setattr(os, "unlink", unlink)


def test_nothing_is_left_beside_a_file_whose_version_couldnt_be_put_back(cl, monkeypatch, caplog):
    """The copy written beside the file went to the store of earlier versions when putting it in place failed. With that
    store on another drive or share it couldn't, and stayed in the folder under a hidden name that only the log told."""
    doc, put_back = _a_version(cl)
    _write("Papers/.onenas-restore-notes.txt", b"a person's own file, whatever it's called")
    with monkeypatch.context() as m:
        _store_on_another_drive(m)
        r = put_back()
    assert r.status_code == 500 and r.json()["detail"] == "Couldn't put that version back: No space left on device. The file is as it was."
    assert sorted(os.listdir(_full("Papers"))) == [".onenas-restore-notes.txt", "lease.txt"]      # OneNAS's own unfinished copy, and nothing else
    assert _read("Papers/lease.txt") == b"the lease as it is now" and "still beside it" not in caplog.text
    # the file as it was then is kept as a version all the same, and with room again the first one goes back
    assert len(cl.get(f"/api/items/{doc}/versions").json()) == 2
    assert put_back().json()["ok"] and _read("Papers/lease.txt") == b"the first lease"


def test_a_copy_that_cant_be_removed_either_is_named_in_the_log(cl, monkeypatch, caplog):
    doc, put_back = _a_version(cl)
    with monkeypatch.context() as m, caplog.at_level("WARNING", logger="onenas.versions"):
        _store_on_another_drive(m, cant_remove=True)
        r = put_back()
    assert r.status_code == 500 and r.json()["detail"].endswith("The file is as it was.") and _read("Papers/lease.txt") == b"the lease as it is now"
    left = [n for n in os.listdir(_full("Papers")) if n != "lease.txt"]
    assert len(left) == 1 and left[0].startswith(".onenas-restore-") and f"still beside it: {left[0]}" in caplog.text and doc


def _two_versions(cl, rel="Papers/lease.txt"):
    """A document that was read, kept, changed and read and kept again. Its id, and its first version's."""
    from onenas import db, versions
    with db.connect() as c:
        _file(rel, b"the first lease", days=60)
        assert versions.run_batch(c) == 1
        doc = _file(rel, b"the lease as it was signed", days=60)
        assert versions.run_batch(c) == 1
    now, first = cl.get(f"/api/items/{doc}/versions").json()
    assert now["current"] and not first["current"]
    return doc, first["id"]


def test_a_version_goes_back_over_a_file_that_cant_be_read_and_wasnt_found_yet(cl, monkeypatch):
    """What a file holds now is kept before a version is written over it. One the disk doesn't give back can't be kept:
    the answer was that it couldn't, and no more. Only once the check for damaged files had come by, weeks later
    perhaps, did the version go back."""
    doc, first = _two_versions(cl)
    _file("Papers/list.txt", b"a shopping list", days=60)       # the rest of the drive reads
    _cant_read(monkeypatch, "Papers/lease.txt")
    r = cl.post(f"/api/items/{doc}/versions/{first}/restore")
    assert r.status_code == 200 and r.json() == {"ok": True, "path": "Papers/lease.txt"}, r.text
    assert _read("Papers/lease.txt") == b"the first lease"
    # the check looked at this one file then and there: what it found is on record, and settled by the version
    assert [(g["found"], g["resolved"]) for g in _rows("SELECT found, resolved FROM integrity_issues")] == [("", "restored")]
    st = cl.get("/api/integrity").json()
    assert st["issues"] == [] and st["resolved"] == 1 and not _alerts("A file can't be read")
    assert cl.get(f"/api/items/{doc}").json()["damaged"] is False
    vs = cl.get(f"/api/items/{doc}/versions").json()
    assert len(vs) == 2 and [v["current"] for v in vs] == [True, False] and vs[0]["id"] == first      # and the newer one is still there to put back


def test_a_file_that_may_be_somebodys_work_isnt_written_over_when_it_cant_be_kept(cl, monkeypatch):
    """Saved since OneNAS last read it, or not OneNAS's to read, or no room for the copy: the check for damaged files
    doesn't say it's damaged, so it stays, and the answer says what can be done instead."""
    from onenas import versions
    doc, first = _two_versions(cl)
    put_back = lambda: cl.post(f"/api/items/{doc}/versions/{first}/restore")
    advice = "You can still open the earlier version and save it under another name"

    def refused(why):
        r = put_back()
        assert r.status_code == 409 and why in r.json()["detail"] and "so it wasn't changed" in r.json()["detail"] and advice in r.json()["detail"], r.text
        assert _rows("SELECT 1 FROM integrity_issues") == [] and len(cl.get(f"/api/items/{doc}/versions").json()) == 2

    # no room in the store for what it holds now, which reads
    with monkeypatch.context() as m:
        m.setattr(versions, "_save_object", lambda *a: (_ for _ in ()).throw(OSError(errno.ENOSPC, "No space left on device")))
        _write("Papers/lease.txt", b"the lease with what I wrote in today")
        refused("No space left on device")
        assert _read("Papers/lease.txt") == b"the lease with what I wrote in today"
    # saved since OneNAS last read it, and the disk doesn't give it back right now
    with monkeypatch.context() as m:
        _cant_read(m, "Papers/lease.txt")
        refused("Input/output error")
        assert _read("Papers/lease.txt") == b"the lease with what I wrote in today"
    # as OneNAS last read it, but not OneNAS's to read any more
    _file("Papers/lease.txt", b"the lease with what I wrote in today", days=60)
    with monkeypatch.context() as m:
        from onenas import extract
        real = extract.file_hash
        m.setattr(extract, "file_hash", lambda p, n: (_ for _ in ()).throw(PermissionError(errno.EACCES, "Permission denied")) if str(p).endswith("lease.txt") else real(p, n))
        refused("Permission denied")
    assert _read("Papers/lease.txt") == b"the lease with what I wrote in today"
    # and one that reads is kept first, as ever, and then written over
    assert put_back().json()["ok"] and _read("Papers/lease.txt") == b"the first lease"
    assert len(cl.get(f"/api/items/{doc}/versions").json()) == 3


def test_a_version_put_back_settles_the_problem_the_file_had(cl, monkeypatch):
    """From the list of earlier versions, as from Status: the file is a version OneNAS kept, and nothing is wrong with it."""
    doc, first = _two_versions(cl)
    _rot("Papers/lease.txt", b"the lease as it was singed")
    assert _check() == [1] and len(cl.get("/api/integrity").json()["issues"]) == 1
    assert cl.post(f"/api/items/{doc}/versions/{first}/restore").json()["ok"]
    assert cl.get("/api/integrity").json()["issues"] == [] and cl.get(f"/api/items/{doc}").json()["damaged"] is False
    assert [g["resolved"] for g in _rows("SELECT resolved FROM integrity_issues")] == ["restored"]


# ---------------------------------------------------------------- the answers both apps read, checked for their shape
MEASURED = {"at": 1765432100.5, "use": True, "cpu_ms": 412.3, "chip_ms": 97.0, "same": 0.9991, "why": "", "sig": "1.19.2:0123456789ab:3"}
NOT_TRIED = {**MEASURED, "use": False, "cpu_ms": None, "chip_ms": None, "same": None, "why": "The chip couldn't be tried: no such device", "error": True}


@pytest.fixture()
def chip(cl, monkeypatch, tmp_path):
    """A NAS with an Intel graphics chip, and the folder where the updater says how the worker was built. Nothing is
    downloaded here."""
    from onenas import pictures
    (tmp_path / "state").mkdir()
    monkeypatch.setattr(pictures, "STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setattr(pictures, "_chip_there", lambda: True)
    monkeypatch.setattr(pictures, "chip_model", lambda: None)
    monkeypatch.setattr(pictures, "ready", lambda: False)
    monkeypatch.delenv("PHOTO_CHIP", raising=False)
    return tmp_path / "state"


def test_the_answers_about_search_by_meaning_and_the_chip_are_checked_like_the_others(cl, chip, monkeypatch):
    """Every answer the apps read is held against its shape in schemas.py while the tests run. These two weren't: a
    change to either could break the iPhone app's Smart features page without a test noticing."""
    from onenas import db, pictures, responses, schemas
    both = {("GET", "/api/meaning"), ("GET", "/api/pictures/chip")}
    assert both <= set(schemas.ROUTES)
    responses.CHECKED.difference_update(both)
    # what they hold is as it was
    meaning = cl.get("/api/meaning").json()
    assert meaning == {"on": meaning["on"], "ready": False, "downloading": False, "percent": None, "error": None, "left": None, "bytes": meaning["bytes"]}
    assert cl.get("/api/pictures/chip").json() == {"there": True, "on": False, "building": False, "failed": False, "test": None}
    (chip / "chip-request").write_text("openvino")
    assert cl.get("/api/pictures/chip").json() == {"there": True, "on": False, "building": True, "failed": False, "test": None}
    (chip / "chip-request").unlink()
    (chip / "chip-status").write_text("openvino")
    assert cl.get("/api/pictures/chip").json() == {"there": True, "on": True, "building": False, "failed": False, "test": None}      # not measured yet
    for said in (MEASURED, NOT_TRIED):                          # what the worker kept of its test, each way it can come out
        with db.connect() as c:
            db.set_state(c, "chip_test", json.dumps(said))
        assert cl.get("/api/pictures/chip").json() == {"there": True, "on": True, "building": False, "failed": False, "test": said}
    monkeypatch.setattr(pictures, "ready", lambda: True)        # photo search is on, and the chip's own model is still coming
    monkeypatch.setattr(pictures, "chip_ready", lambda: False)
    monkeypatch.setitem(pictures._chip_get, "done", pictures.CHIP_MODEL[1] // 4)
    monkeypatch.setitem(pictures._chip_get, "error", None)
    assert cl.get("/api/pictures/chip").json()["test"] == {"use": False, "cpu_ms": None, "chip_ms": None, "waiting": True,
                                                           "why": "Downloading the model the chip uses (350 MB): 25%"}
    monkeypatch.setitem(pictures._chip_get, "error", "Couldn't download the chip's model: the line dropped")
    assert cl.get("/api/pictures/chip").json()["test"]["waiting"] is False
    assert both <= responses.CHECKED                            # each of those was held against its shape, and fitted
    # and an answer that isn't what the apps expect is caught
    n = len(responses.MISMATCHES)
    responses.check("GET", "/api/meaning", json.dumps({k: v for k, v in meaning.items() if k != "left"}).encode())
    responses.check("GET", "/api/pictures/chip", json.dumps({"there": True, "on": True, "building": False, "failed": False, "test": {**MEASURED, "use": "yes"}}).encode())
    responses.check("GET", "/api/pictures/chip", json.dumps({"there": True, "on": True, "building": False, "failed": False, "test": None, "new": 1}).encode())
    caught = responses.MISMATCHES[n:]
    del responses.MISMATCHES[n:]
    assert len(caught) == 3 and "left" in caught[0] and "test.use" in caught[1] and "new" in caught[2], caught
