"""Moving files (organize.py): to another drive, with something in the way, and cut short at any point."""
import errno
import os
import shutil
import subprocess
import sys

import pytest
from conftest import ROOT as REPO, client, reset_db

DRIVE = "Drive2"               # stands for another disk: renaming in or out of it is refused, as the system does

# Run on its own, so that it can really stop dead: no cleaning up, and its database lock goes with it
CHILD = """
import os, sys
sys.path[:0] = [sys.argv[1], sys.argv[2]]
import conftest, test_moves
from onenas import config, db, intake, organize
at, do = sys.argv[3], sys.argv[4]
c = db.connect()
test_moves.other_drive(lambda k, v: setattr(organize, k, v))
def dead(*a, **k): os._exit(9)
if at == "before":                      # written down, nothing moved
    organize._transfer = dead
elif at == "copying":
    real = organize._digest
    organize._digest = dead
elif at == "both":                      # in place at the other end, the original not removed yet
    organize._sync_dir = dead
elif at == "moved":                     # done, not recorded
    organize._record = dead
elif at == "halfway":                   # a folder: some of the originals are gone
    real, n = os.unlink, []
    def unlink(p, *a, **k):
        n.append(p)
        dead() if len(n) == 2 else real(p, *a, **k)
    os.unlink = unlink
exec(do)
os._exit(0)
"""


def other_drive(put):
    from onenas import config, organize
    real, top = organize._rename, os.path.join(config.DATA_ROOT, DRIVE) + os.sep

    def rename(src, dst):
        if src.startswith(top) != dst.startswith(top):
            raise OSError(errno.EXDEV, os.strerror(errno.EXDEV), src, None, dst)
        return real(src, dst)
    put("_rename", rename)


def crash(at, do):
    r = subprocess.run([sys.executable, "-c", CHILD, os.path.join(REPO, "app"), os.path.dirname(os.path.abspath(__file__)), at, do],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 9, r.stderr


@pytest.fixture
def nas(monkeypatch):
    reset_db()
    from onenas import config, db, organize
    db.init()
    config.invalidate()
    shutil.rmtree(config.DATA_ROOT, ignore_errors=True)
    os.makedirs(os.path.join(config.DATA_ROOT, DRIVE))
    other_drive(lambda k, v: monkeypatch.setattr(organize, k, v))
    with db.connect() as c:
        yield c


def full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def put(c, rel, text="hello"):
    os.makedirs(os.path.dirname(full(rel)), exist_ok=True)
    with open(full(rel), "w") as f:
        f.write(text)
    os.utime(full(rel), (1_600_000_000, 1_600_000_000))
    return c.execute("INSERT INTO items (path, name, size, mtime) VALUES (%s, %s, %s, now()) RETURNING id",
                     (rel, os.path.basename(rel), len(text))).fetchone()["id"]


def read(rel):
    with open(full(rel)) as f:
        return f.read()


def path_of(c, i):
    r = c.execute("SELECT path FROM items WHERE id = %s", (i,)).fetchone()
    return r and r["path"]


def tidy(c):
    """Nothing half-done is left: no note, no partial copy."""
    assert not c.execute("SELECT * FROM moving").fetchall()
    from onenas import config
    left = [n for _, ds, fs in os.walk(config.DATA_ROOT) for n in ds + fs if n.startswith(".onenas-")]
    assert not left


def test_to_another_drive_and_back(nas):
    from onenas import organize
    i = put(nas, "A/x.txt")
    os.chmod(full("A/x.txt"), 0o640)
    assert organize.move(nas, "A/x.txt", f"{DRIVE}/B/x.txt", item_id=i, batch="b1") == f"{DRIVE}/B/x.txt"
    assert not os.path.exists(full("A/x.txt")) and read(f"{DRIVE}/B/x.txt") == "hello"
    st = os.stat(full(f"{DRIVE}/B/x.txt"))
    assert st.st_mtime == 1_600_000_000 and st.st_mode & 0o777 == 0o640
    m = nas.execute("SELECT * FROM moves").fetchone()
    assert m["batch"] == "b1" and m["item_id"] == i and path_of(nas, i) == f"{DRIVE}/B/x.txt"
    assert organize.undo(nas, m["id"]) == "A/x.txt"
    assert read("A/x.txt") == "hello" and path_of(nas, i) == "A/x.txt"
    assert nas.execute("SELECT undone_at FROM moves").fetchone()["undone_at"]
    tidy(nas)


def test_a_copy_that_differs_keeps_the_original(nas, monkeypatch):
    from onenas import organize
    i = put(nas, "A/x.txt")
    monkeypatch.setattr(organize, "_digest", lambda p: "something else")
    with pytest.raises(organize.MoveError, match="didn't match"):
        organize.move(nas, "A/x.txt", f"{DRIVE}/x.txt", item_id=i)
    assert read("A/x.txt") == "hello" and not os.path.exists(full(f"{DRIVE}/x.txt"))
    assert path_of(nas, i) == "A/x.txt" and not nas.execute("SELECT * FROM moves").fetchall()
    put(nas, "F/a.txt"), put(nas, "F/in/b.txt")
    with pytest.raises(organize.MoveError):
        organize.move(nas, "F", f"{DRIVE}/F", "folder")
    assert read("F/a.txt") == read("F/in/b.txt") == "hello" and not os.path.exists(full(f"{DRIVE}/F"))
    tidy(nas)


def test_a_file_that_changes_meanwhile_stays(nas, monkeypatch):
    from onenas import organize
    put(nas, "A/x.txt")
    real = organize._digest

    def digest(p):
        with open(full("A/x.txt"), "a") as f:
            f.write(" more")
        return real(p)
    monkeypatch.setattr(organize, "_digest", digest)
    with pytest.raises(organize.MoveError, match="changed"):
        organize.move(nas, "A/x.txt", f"{DRIVE}/x.txt")
    assert read("A/x.txt") == "hello more" and not os.path.exists(full(f"{DRIVE}/x.txt"))
    tidy(nas)


def test_a_full_drive_keeps_the_original(nas, monkeypatch):
    from onenas import organize
    put(nas, "A/x.txt")

    def full_up(*a):
        raise OSError(errno.ENOSPC, "No space left on device")
    monkeypatch.setattr(organize.os, "fsync", full_up)
    with pytest.raises(OSError):
        organize.move(nas, "A/x.txt", f"{DRIVE}/x.txt")
    assert read("A/x.txt") == "hello" and not os.listdir(full(DRIVE))
    tidy(nas)


def test_an_original_that_cant_be_removed_isnt_doubled(nas, monkeypatch):
    from onenas import organize
    put(nas, "A/x.txt")
    real = os.unlink

    def unlink(p, *a, **k):
        if p == full("A/x.txt"):
            raise PermissionError(errno.EACCES, "read-only")
        return real(p, *a, **k)
    monkeypatch.setattr(organize.os, "unlink", unlink)
    with pytest.raises(PermissionError):
        organize.move(nas, "A/x.txt", f"{DRIVE}/x.txt")
    assert read("A/x.txt") == "hello" and not os.listdir(full(DRIVE))
    tidy(nas)


@pytest.mark.parametrize("to", ["B/x.txt", f"{DRIVE}/x.txt"])
def test_never_over_something_else(nas, monkeypatch, to):
    from onenas import organize
    put(nas, "A/x.txt"), put(nas, to, "another")
    two = to.replace("x.txt", "x (2).txt")
    assert organize.move(nas, "A/x.txt", to) == two and read(to) == "another" and read(two) == "hello"
    # one that turns up between choosing the name and the move
    put(nas, "A/y.txt")
    real, seen = organize._unique, []

    def unique(p):
        got = real(p)
        if not seen:
            seen.append(got)
            with open(got, "w") as f:
                f.write("just arrived")
        return got
    monkeypatch.setattr(organize, "_unique", unique)
    y = to.replace("x.txt", "y.txt")
    assert organize.move(nas, "A/y.txt", y) == y.replace("y.txt", "y (2).txt") and read(y) == "just arrived"
    assert nas.execute("SELECT to_path FROM moves ORDER BY id DESC").fetchone()["to_path"].endswith("y (2).txt")
    put(nas, "A/z.txt")
    with pytest.raises(organize.MoveError, match="already"):
        organize.move(nas, "A/z.txt", y, unique=False)
    assert read("A/z.txt") == "hello" and read(y) == "just arrived"
    tidy(nas)


def test_folders_trash_and_back_through_the_pages(nas):
    cl = client()
    a, b = put(nas, "F_1/a.txt"), put(nas, "F_1/in/b.txt", "deep")
    other = put(nas, "Fx1/keep.txt")                 # "_" isn't a wildcard
    os.makedirs(full("F_1/empty"))
    os.symlink("a.txt", full("F_1/link"))
    assert cl.post("/api/fs/move", json={"folders": ["F_1"], "to": DRIVE}).json()["errors"] == []
    assert not os.path.exists(full("F_1")) and read(f"{DRIVE}/F_1/in/b.txt") == "deep"
    assert os.path.isdir(full(f"{DRIVE}/F_1/empty")) and os.readlink(full(f"{DRIVE}/F_1/link")) == "a.txt"
    assert path_of(nas, a) == f"{DRIVE}/F_1/a.txt" and path_of(nas, b) == f"{DRIVE}/F_1/in/b.txt" and path_of(nas, other) == "Fx1/keep.txt"
    assert cl.post("/api/fs/trash", json={"folders": [f"{DRIVE}/F_1"]}).json()["trashed"] == 1
    assert read(f"_to_delete/{DRIVE}/F_1/a.txt") == "hello" and not os.path.exists(full(f"{DRIVE}/F_1")) and path_of(nas, a) is None
    assert cl.post("/api/trash/restore", json={"paths": [f"_to_delete/{DRIVE}/F_1"]}).status_code == 200
    assert read(f"{DRIVE}/F_1/in/b.txt") == "deep" and not os.path.exists(full(f"_to_delete/{DRIVE}/F_1"))
    tidy(nas)


# ---------------------------------------------------------------- cut short
def test_a_crash_before_or_while_copying_changes_nothing(nas):
    from onenas import organize
    i = put(nas, "A/x.txt")
    for at in ("before", "copying"):
        crash(at, f"organize.move(c, 'A/x.txt', '{DRIVE}/x.txt', item_id={i})")
        assert len(nas.execute("SELECT * FROM moving").fetchall()) == 1
        assert organize.recover(nas) == 1 and organize.recover(nas) == 0
        assert read("A/x.txt") == "hello" and not os.listdir(full(DRIVE))
        assert path_of(nas, i) == "A/x.txt" and not nas.execute("SELECT * FROM moves").fetchall()
        tidy(nas)


def test_a_crash_after_the_move_is_recorded(nas):
    from onenas import organize, scanner
    i, u, q = put(nas, "A/x.txt"), put(nas, "A/u.txt"), put(nas, "A/q.txt")
    f = put(nas, "F/in/f.txt")
    nas.execute("UPDATE items SET summary = 'mine' WHERE id = %s", (i,))
    sid = nas.execute("INSERT INTO suggestions (item_id, from_path, to_path) VALUES (%s, 'A/x.txt', %s) RETURNING id", (i, f"{DRIVE}/x.txt")).fetchone()["id"]
    organize.move(nas, "A/u.txt", "B/u.txt", item_id=u)
    mid = nas.execute("SELECT id FROM moves").fetchone()["id"]
    crash("moved", f"organize.approve(c, {sid})")
    crash("moved", f"organize.undo(c, {mid})")
    crash("moved", f"organize.quarantine(c, {q})")
    crash("moved", f"organize.move(c, 'F', '{DRIVE}/F', 'folder')")
    scanner.scan(nas)                     # the worker may look around before it's settled
    assert path_of(nas, i) == "A/x.txt"   # its row waits, with what's known about it
    assert organize.recover(nas) == 4
    assert path_of(nas, i) == f"{DRIVE}/x.txt" and path_of(nas, u) == "A/u.txt" and path_of(nas, f) == f"{DRIVE}/F/in/f.txt"
    assert path_of(nas, q) is None and read("_to_delete/A/q.txt") == "hello"
    assert nas.execute("SELECT summary FROM items WHERE id = %s", (i,)).fetchone()["summary"] == "mine"
    assert nas.execute("SELECT count(*) AS n FROM items").fetchone()["n"] == 3
    s = nas.execute("SELECT * FROM suggestions").fetchone()
    assert s["status"] == "approved" and s["to_path"] == f"{DRIVE}/x.txt"
    assert nas.execute("SELECT undone_at FROM moves WHERE id = %s", (mid,)).fetchone()["undone_at"]
    m = nas.execute("SELECT * FROM moves WHERE suggestion_id = %s", (sid,)).fetchone()
    assert organize.undo(nas, m["id"]) == "A/x.txt" and read("A/x.txt") == "hello"
    assert nas.execute("SELECT 1 FROM moves WHERE item_id = %s", (q,)).fetchone()
    tidy(nas)


def test_when_both_or_neither_are_there_nothing_is_touched(nas):
    from onenas import organize
    i = put(nas, "A/x.txt")
    crash("both", f"organize.move(c, 'A/x.txt', '{DRIVE}/x.txt', item_id={i})")
    assert organize.recover(nas) == 1
    assert read("A/x.txt") == read(f"{DRIVE}/x.txt") == "hello" and path_of(nas, i) == "A/x.txt"
    crash("moved", f"organize.move(c, 'A/x.txt', 'B/x.txt', item_id={i})")
    os.unlink(full("B/x.txt"))
    assert organize.recover(nas) == 1 and not nas.execute("SELECT * FROM moves").fetchall()
    said = [r["detail"] for r in nas.execute("SELECT detail FROM activity WHERE kind = 'move' ORDER BY id").fetchall()]
    assert "Both are there" in said[0] and "Neither is there" in said[1]
    tidy(nas)


def test_a_folder_cut_short_while_the_originals_go(nas):
    from onenas import organize
    ids = [put(nas, f"F/{n}.txt", n) for n in "abc"]
    crash("halfway", f"organize.move(c, 'F', '{DRIVE}/F', 'folder')")
    left = [n for n in "abc" if os.path.exists(full(f"F/{n}.txt"))]
    assert len(left) == 2 and organize.recover(nas) == 1
    assert [read(f"{DRIVE}/F/{n}.txt") for n in "abc"] == list("abc")
    assert [path_of(nas, i) for i in ids] == [f"F/{n}.txt" if n in left else f"{DRIVE}/F/{n}.txt" for n in "abc"]
    tidy(nas)


def test_a_move_still_running_is_left_alone(nas, monkeypatch):
    from onenas import db, organize
    i = put(nas, "A/x.txt")
    real, seen = organize._transfer, []

    def transfer(*a):
        real(*a)
        with db.connect() as other:                # what the other container would do now
            seen.append(organize.recover(other))
    monkeypatch.setattr(organize, "_transfer", transfer)
    organize.move(nas, "A/x.txt", "B/x.txt", item_id=i)
    assert seen == [0] and len(nas.execute("SELECT * FROM moves").fetchall()) == 1
    tidy(nas)


def test_a_drive_that_isnt_there_is_waited_for(nas, monkeypatch):
    from onenas import organize, storage
    i = put(nas, "A/x.txt")
    crash("moved", f"organize.move(c, 'A/x.txt', '{DRIVE}/x.txt', item_id={i})")
    monkeypatch.setattr(storage, "offline", lambda c: [DRIVE])
    assert organize.recover(nas) == 0 and nas.execute("SELECT 1 FROM moving").fetchone()
    monkeypatch.setattr(storage, "offline", lambda c: [])
    assert organize.recover(nas) == 1 and path_of(nas, i) == f"{DRIVE}/x.txt"


# ---------------------------------------------------------------- originals of searchable PDFs
@pytest.mark.parametrize("target", ["Scans/a.pdf", "Scans/b.pdf"])
def test_an_original_goes_back_if_its_replacement_never_came(nas, target):
    from onenas import organize
    i = put(nas, "Scans/a.pdf", "scan")
    aside = f"with organize.set_aside(c, 'Scans/a.pdf', '_originals/Scans/a.pdf', '{target}'):\n    "
    with pytest.raises(OSError):
        with organize.set_aside(nas, "Scans/a.pdf", "_originals/Scans/a.pdf", target):
            raise OSError("no room")
    assert read("Scans/a.pdf") == "scan" and not os.path.exists(full("_originals/Scans/a.pdf"))
    crash("", aside + "dead()")
    assert not os.path.exists(full("Scans/a.pdf"))
    assert organize.recover(nas) == 1 and read("Scans/a.pdf") == "scan" and path_of(nas, i) == "Scans/a.pdf"
    # and when it did come, it can still be taken back
    crash("", aside + f"open(os.path.join(config.DATA_ROOT, '{target}'), 'w').write('searchable'); dead()")
    assert organize.recover(nas) == 1 and read(target) == "searchable" and read("_originals/Scans/a.pdf") == "scan"
    v = nas.execute("SELECT * FROM conversions").fetchone()
    assert v["path"] == target and v["original"] == "_originals/Scans/a.pdf"
    from onenas import intake
    assert intake.restore(nas, v["id"]) == "Scans/a.pdf" and read("Scans/a.pdf") == "scan"
    assert read(f"_to_delete/{target}") == "searchable"
    assert nas.execute("SELECT restored_at FROM conversions").fetchone()["restored_at"]
    tidy(nas)
