"""What a scan forgets and what it reads again: folders that can't be listed, a main folder that comes up empty,
a folder locked while a scan runs, a picture saved over, the recycle bins of other NASes, a locked drive's other
road, and a folder of one's own that has one of OneNAS's names."""
import errno
import os
import shutil

import pytest

from conftest import client, reset_db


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
