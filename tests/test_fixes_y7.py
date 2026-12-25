"""What is read out of files, and when: the bit-rot check, scans made searchable, auto-filing, Immich's photos, a
video's date, the Library, music and the PDF tools (integrity.py, intake.py, media_text.py, formats.py, library.py,
music.py, pdf_forms.py, versions.py)."""
import errno
import os

import pytest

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


def _drive_gone(monkeypatch, folder):
    """A drive that was pulled out while OneNAS runs: its folders and files still look as if they were there, and
    nothing on it can be read."""
    from onenas import extract, integrity
    real, opened = extract.file_hash, open

    def file_hash(path, size):
        if f"/{folder}/" in str(path):
            raise OSError(errno.EIO, "Input/output error")
        return real(path, size)

    def no_open(path, *a, **k):
        if f"/{folder}/" in str(path):
            raise OSError(errno.EIO, "Input/output error")
        return opened(path, *a, **k)
    monkeypatch.setattr(extract, "file_hash", file_hash)
    monkeypatch.setattr(integrity, "open", no_open, raising=False)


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
    assert _item(will)["verified_at"] is not None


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


def test_a_file_onenas_may_not_read_any_more_is_no_sign_of_a_failing_disk(cl, monkeypatch):
    from onenas import extract
    will = _file("Docs/will.txt", b"my last will", days=60)
    _file("Docs/list.txt", b"a shopping list", days=50)
    real = extract.file_hash

    def shut(path, size):
        if str(path).endswith("Docs/will.txt"):
            raise PermissionError(errno.EACCES, "Permission denied")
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
