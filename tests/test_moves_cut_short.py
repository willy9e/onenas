"""OneNAS stops dead in the middle of a move, at every step of every kind of one (organize.py). Whatever comes next, a scan, the
hourly emptying of the Trash, somebody who asks for the same once more: when it's settled (organize.recover) each file is there
once, the app says where, and what was known about it is known again."""
import contextlib
import errno
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone

import pytest
from test_fixes_t1 import _at, _full, _kept, _known, _knows, _renamed, _rows, _run, _scan, _trash, _write, cl  # noqa: F401 (cl is a fixture)

DISK = "Disk2"          # stands for another drive: renaming in or out of it is refused, as the system does

# A process of its own, so that it can really stop dead: nothing is cleaned up, and its lock in the database goes with it.
# It splits in two for each act, which takes a moment where beginning anew would take seconds.
OTHER = """
import json, os, sys, traceback
sys.path.insert(0, sys.argv[1])
import test_moves_cut_short as t
t.warm()
for line in sys.stdin:
    pid = os.fork()
    if not pid:
        try:
            t.act(**json.loads(line))
        except BaseException:
            traceback.print_exc()
            os._exit(1)
        os._exit(0)
    print(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), flush=True)
"""


def warm():
    from onenas import api, files, intake, organize, scanner  # noqa: F401


def act(root, cookies, at, do):
    """In that other process: what `do` says, until it's at the step `at`."""
    from fastapi.testclient import TestClient
    from onenas import api, config, db, intake, organize
    os.environ["PGAPPNAME"] = "elsewhere"
    db._pool_wanted, config.DATA_ROOT, config.TRASH_DAYS = False, root, 30
    two_drives(lambda k, v: setattr(organize, k, v))
    reader(lambda k, v: setattr(intake, k, v))
    if at:
        stop_at(at)
    carry_out(do, TestClient(api.app, cookies=cookies))


def carry_out(do, cl):
    from onenas import db, files, intake, organize
    with db.connect() as c:
        exec(do, {"cl": cl, "c": c, "files": files, "intake": intake, "organize": organize})


def _read(src, out, image=False):
    with open(src, "rb") as a, open(out, "wb") as b:
        b.write(b"searchable: " + a.read())


def reader(put):
    """What makes a scan searchable, without the tools for it."""
    put("_ocrmypdf", _read)
    put("_image_to_png", lambda full, tmp: full)
    put("pdf_needs_ocr", lambda full: True)


def two_drives(put):
    from onenas import organize
    real, top = organize._rename, _full(DISK) + os.sep

    def rename(src, dst):
        if src.startswith(top) != dst.startswith(top):
            raise OSError(errno.EXDEV, os.strerror(errno.EXDEV), src, None, dst)
        return real(src, dst)
    put("_rename", rename)


def stop_at(step):
    """"_record 2": when that function is called for the second time. "_begin+": right after it."""
    from onenas import organize
    name, _, n = step.partition(" ")
    name, after = name.rstrip("+"), name.endswith("+")
    where, left = os if name in ("unlink", "rmdir") else organize, [int(n or 1)]
    real = getattr(where, name)

    def dead(*a, **k):
        if where is os and (k or "/.onenas-" in a[0]):          # not what's cleared away of its own
            return real(*a, **k)
        left[0] -= 1
        if left[0]:
            return real(*a, **k)
        if after:
            real(*a, **k)
        os._exit(9)
    setattr(where, name, dead)


@pytest.fixture(scope="module")
def other():
    p = subprocess.Popen([sys.executable, "-c", OTHER, os.path.dirname(os.path.abspath(__file__))], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    yield p
    p.stdin.close()
    p.wait(30)


@pytest.fixture()
def nas(cl, monkeypatch):  # noqa: F811
    from onenas import files, intake, organize
    two_drives(lambda k, v: monkeypatch.setattr(organize, k, v))
    reader(lambda k, v: monkeypatch.setattr(intake, k, v))
    monkeypatch.setattr(files, "_finish_soon", files._finish)            # when this process does something, all of it is done by the answer
    _write(f"{DISK}/here.txt")
    _scan()
    return cl


def elsewhere(other, cl, do, at=""):
    """In the other process. What it ended with: 9 when it stopped dead. Its locks are gone once Postgres has seen that too, which takes
    a busy computer a moment. Until then a move of it counts as one that's still running."""
    from onenas import config
    print(json.dumps({"root": config.DATA_ROOT, "cookies": dict(cl.cookies), "at": at, "do": do}), file=other.stdin, flush=True)
    code, until = int(other.stdout.readline()), time.monotonic() + 30
    while _rows("SELECT 1 FROM pg_stat_activity WHERE datname = current_database() AND application_name = 'elsewhere'") and time.monotonic() < until:
        time.sleep(0.02)
    return code


def stops(other, cl, at, do):
    assert elsewhere(other, cl, do, at) == 9, (at, do)


def _hour(monkeypatch, folders=False):
    """The hourly emptying of the Trash, twice. What's in a folder that went in whole is as old as ever by its own date: a disk
    knows only of the folder that it has just come there."""
    from onenas import files
    real = files._when
    with monkeypatch.context() as m:
        m.setattr(files, "_when", lambda full: real(full) - (1000 * 86400 if folders and os.path.isfile(full) else 0))
        assert files.empty_old() == files.empty_old() == 0


def _places():
    """Where each file is by what's in it, hidden ones left out, and how many hidden folders of a move are left."""
    from onenas import config
    out, ours = {}, []
    for d, dirs, names in os.walk(config.DATA_ROOT):
        ours += [n for n in dirs + names if n.startswith(".onenas-moving-")]
        dirs[:] = [x for x in dirs if not x.startswith(".")]
        for n in (n for n in names if not n.startswith(".")):
            with open(os.path.join(d, n), "rb") as f:
                out.setdefault(f.read(), []).append(os.path.relpath(os.path.join(d, n), config.DATA_ROOT))
    return out, ours


class Way:
    """A move of one kind: what does it (`do`), and of each of its files where it is, where it goes, what's in it and what's known."""
    less = ()

    def __init__(self, do, to, less=(), folder=False):
        self.do, self.less, self.folder = do, less, folder
        self.files = {i: (old, new) for i, (old, new) in to.items()}
        self.holds = {i: open(_full(old), "rb").read() for i, (old, _) in self.files.items()}

    def knows(self, i):
        row, more = _knows(i)
        return row and {k: v for k, v in row.items() if k != "tsv"}, {t: r for t, r in more.items() if t not in self.less}     # (tsv has the name in it)


def _box(b):
    return [_known(f"{b}/{n}.jpg") for n in ("a", "Deep/b", "c")]


def _both(ids, old, new):
    return {i: (f"{old}/{n}.jpg", f"{new}/{n}.jpg") for i, n in zip(ids, ("a", "Deep/b", "c"))}


def _move_id():
    return _rows("SELECT max(id) AS id FROM moves")[0]["id"]


def filed(cl, b, d):
    i = _known(f"{b}/In/a.jpg")
    s = _rows("INSERT INTO suggestions (item_id, from_path, to_path) VALUES (%s, %s, %s) RETURNING id", i, f"{b}/In/a.jpg", f"{d}{b}/Filed/a.jpg")[0]["id"]
    return Way(f"organize.approve(c, {s})", {i: (f"{b}/In/a.jpg", f"{d}{b}/Filed/a.jpg")}, less=("suggestions",))


def renamed(cl, b, d):
    i = _known(f"{b}/a.jpg")
    return Way(f"cl.post('/api/fs/rename', json={{'item_id': {i}, 'name': 'z.jpg'}})", {i: (f"{b}/a.jpg", f"{b}/z.jpg")})


def moved(cl, b, d):
    ids = _box(f"{b}/In")
    os.makedirs(_full(f"{d}{b}/To"))
    return Way(f"cl.post('/api/fs/move', json={{'item_ids': {ids}, 'to': '{d}{b}/To'}})",
               {i: (f"{b}/In/{n}.jpg", f"{d}{b}/To/{n[-1]}.jpg") for i, n in zip(ids, ("a", "Deep/b", "c"))})


def folder_moved(cl, b, d):
    ids = _box(f"{b}/Box")
    os.makedirs(_full(f"{d}{b}/To"))
    return Way(f"cl.post('/api/fs/move', json={{'folders': ['{b}/Box'], 'to': '{d}{b}/To'}})", _both(ids, f"{b}/Box", f"{d}{b}/To/Box"), folder=True)


def folder_renamed(cl, b, d):
    ids = _box(f"{b}/Box")
    return Way(f"cl.post('/api/fs/rename', json={{'path': '{b}/Box', 'name': 'Case'}})", _both(ids, f"{b}/Box", f"{b}/Case"), folder=True)


def trashed(cl, b, d):
    ids = _box(d + b)
    return Way(f"cl.post('/api/fs/trash', json={{'item_ids': {ids}}})", _both(ids, d + b, f"_to_delete/{d}{b}"))


def folder_trashed(cl, b, d):
    ids = _box(f"{d}{b}/Box")
    return Way(f"cl.post('/api/fs/trash', json={{'folders': ['{d}{b}/Box']}})", _both(ids, f"{d}{b}/Box", f"_to_delete/{d}{b}/Box"), folder=True)


def _in_trash(cl, b, d, folder=False):
    ids = _box(f"{d}{b}/Box")
    known = {i: Way.knows(Way, i) for i in ids}
    _trash(cl, *(() if folder else ids[:1]), folders=[f"{d}{b}/Box"] if folder else [])
    return (ids if folder else ids[:1]), known


def _of_what_went(way, known):
    """What was known about files that are in the Trash as this begins."""
    way.known = known
    return way


def put_back(cl, b, d):
    ids, known = _in_trash(cl, b, d)
    return _of_what_went(Way(f"cl.post('/api/trash/restore', json={{'paths': ['_to_delete/{d}{b}/Box/a.jpg']}})",
                             _both(ids, f"_to_delete/{d}{b}/Box", f"{d}{b}/Box")), known)


def folder_put_back(cl, b, d):
    ids, known = _in_trash(cl, b, d, True)
    return _of_what_went(Way(f"cl.post('/api/trash/restore', json={{'paths': ['_to_delete/{d}{b}/Box']}})",
                             _both(ids, f"_to_delete/{d}{b}/Box", f"{d}{b}/Box"), folder=True), known)


def undone(cl, b, d):
    i = _known(f"{b}/a.jpg")
    os.makedirs(_full(f"{d}{b}/To"))
    assert cl.post("/api/fs/move", json={"item_ids": [i], "to": f"{d}{b}/To"}).json()["errors"] == []
    return Way(f"cl.post('/api/moves/{_move_id()}/undo')", {i: (f"{d}{b}/To/a.jpg", f"{b}/a.jpg")})


def trash_undone(cl, b, d):
    ids, known = _in_trash(cl, b, d)
    return _of_what_went(Way(f"cl.post('/api/moves/{_move_id()}/undo')", _both(ids, f"_to_delete/{d}{b}/Box", f"{d}{b}/Box")), known)


def folder_trash_undone(cl, b, d):
    ids, known = _in_trash(cl, b, d, True)
    return _of_what_went(Way(f"cl.post('/api/moves/{_move_id()}/undo')", _both(ids, f"_to_delete/{d}{b}/Box", f"{d}{b}/Box"), folder=True), known)


def put_back_undone(cl, b, d):
    ids, _ = _in_trash(cl, b, d)
    assert cl.post("/api/trash/restore", json={"paths": [f"_to_delete/{d}{b}/Box/a.jpg"]}).json()["errors"] == []
    return Way(f"cl.post('/api/moves/{_move_id()}/undo')", _both(ids, f"{d}{b}/Box", f"_to_delete/{d}{b}/Box"))


def folder_put_back_undone(cl, b, d):
    ids, _ = _in_trash(cl, b, d, True)
    assert cl.post("/api/trash/restore", json={"paths": [f"_to_delete/{d}{b}/Box"]}).json()["errors"] == []
    return Way(f"cl.post('/api/moves/{_move_id()}/undo')", _both(ids, f"{d}{b}/Box", f"_to_delete/{d}{b}/Box"), folder=True)


BEFORE = ("_begin+", "keep", "_transfer", "_digest", "_give")                       # nothing has moved yet
DONE = ("_record", "_after", "put_back", "_put_back 2", "_put_back+")
ONE_DRIVE, TWO_DRIVES = ("_begin+", "_transfer", "_record", "_after"), ("_begin+", "_digest", "_give", "_take_away", "_record", "_after")
BACK, IN = ("put_back",), ("keep",)
KINDS = {k.__name__: (k, more) for k, more in (
    (filed, ()), (renamed, ()), (moved, ()), (folder_moved, ()), (folder_renamed, ()), (trashed, IN), (folder_trashed, IN), (put_back, BACK),
    (folder_put_back, (*BACK, "_put_back 2")), (undone, ()), (trash_undone, BACK), (folder_trash_undone, (*BACK, "_put_back 2")),
    (put_back_undone, IN), (folder_put_back_undone, IN))}
ALL = [(k, d) for k in KINDS for d in ("", DISK + "/") if not (d and k in ("renamed", "folder_renamed"))]


def _settled(cl, way, known, at, again):
    """Everything is where the app says, once, and as it was known."""
    from onenas import config, organize
    places, ours = _places()
    assert not ours and _rows("SELECT * FROM moving") == [], (at, ours)
    trash, kept = cl.get("/api/trash").json()["items"], _kept()
    two = at in ("_take_away", "unlink 2")          # both the original and its copy were there, and nothing of either is deleted
    gone = []
    for i, (old, new) in way.files.items():
        there = places.get(way.holds[i], [])
        assert there and (two or len(there) == 1), (at, old, there)
        assert set(there) <= {old, new} or again, (at, there)
        if not again:
            assert at not in BEFORE or there == [old], (at, there)
            assert at not in DONE or there == [new] or not way.folder and i != min(way.files), (at, there)
        row = _rows("SELECT path FROM items WHERE id = %s", i)
        if row:
            assert row[0]["path"] in there and way.knows(i) == known[i], (at, there, row)
        else:
            [at_] = [p for p in there if p in kept]             # of two that are the same, the original
            gone.append((i, at_, old if organize._trashed(new) else new))
    for i, at_, home in gone:                       # in the Trash, listed there, and it comes back as it was
        [e] = [e for e in trash if at_ == e["path"] or at_.startswith(e["path"] + "/")]
        assert e["from"] + at_[len(e["path"]):] == home and e["folder"] == way.folder, (at, e)
        # (some of a folder's originals are still in their place: back as a whole, it would be a second folder beside that one)
        r = cl.post("/api/trash/restore", json={"paths": [at_ if two else e["path"]]})
        assert r.status_code in (200, 404), r.text              # 404: it came with the one before it
        assert _at(home) == i and way.knows(i) == known[i], (at, home)
    _scan()
    outside = sorted(p for ps in _places()[0].values() for p in ps if not organize._trashed(p) and not p.startswith("_originals/"))
    assert sorted(r["path"] for r in _rows("SELECT path FROM items")) == outside, at
    assert all(organize._trashed(p) and os.path.lexists(os.path.join(config.DATA_ROOT, p)) for p in _kept()), (at, _kept())


@pytest.mark.parametrize("kind,d", ALL, ids=[f"{k}{'-other drive' if d else ''}" for k, d in ALL])
def test_cut_short_at_any_step(nas, other, monkeypatch, kind, d):
    from onenas import db, files, organize
    make, more = KINDS[kind]
    folder = kind.startswith("folder")
    steps = [*(TWO_DRIVES if d else ONE_DRIVE), *more, *(("unlink 2", "rmdir") if d and folder else ())]
    cases = [(at, then) for n, at in enumerate(steps) for k, then in enumerate(("first", "last", "again"))
             if os.environ.get("CUT_SHORT") == "all" or (n + list(KINDS).index(kind)) % 3 == k]
    for n, (at, then) in enumerate(cases):
        way = make(nas, f"K{n}", d)
        known = getattr(way, "known", None) or {i: way.knows(i) for i in way.files}
        stops(other, nas, at, way.do)
        if then == "last":                          # a scan and the emptying come by before anything is settled
            _scan()
            _hour(monkeypatch, folder)
            _scan()
        elif then == "again":                       # and so does whoever pressed the button: they press it again
            with contextlib.suppress(organize.MoveError):
                carry_out(way.do, nas)
        with db.connect() as c:
            organize.recover(c)
        files._settle_moves()
        _hour(monkeypatch, folder)
        _scan()
        _settled(nas, way, known, at, then == "again")


def test_a_bulk_rename_that_was_cut_short_is_undone_as_one(nas, other, monkeypatch):
    """Three files at once, and OneNAS is gone when the second has its new name: History has those two, as one thing to undo."""
    ids = _box("R")
    known = {i: _knows(i) for i in ids}
    stops(other, nas, "_record 2", f"cl.post('/api/rename/apply', json={{'ids': {ids}, 'pattern': '{{name}} x'}})")
    _settle(monkeypatch)
    assert [_at(p) for p in ("R/a x.jpg", "R/Deep/b x.jpg", "R/c.jpg")] == ids
    [batch] = {r["batch"] for r in _rows("SELECT batch FROM moves")}
    assert nas.post(f"/api/moves/batch/{batch}/undo").json() == {"done": 2, "skipped": []}
    assert [_at(p) for p in ("R/a.jpg", "R/Deep/b.jpg", "R/c.jpg")] == ids and {i: _knows(i) for i in ids} == known


def _settle(monkeypatch, folder=False):
    """All that follows by itself: what intake and the web server do at their start, the hourly emptying, a scan."""
    from onenas import db, files, organize
    with db.connect() as c:
        organize.recover(c)
    files._settle_moves()
    _hour(monkeypatch, folder)
    _scan()
    assert _rows("SELECT * FROM moving") == [] and not _places()[1]


# ---------------------------------------------------------------- a scan made searchable, and its original put back
def _scanned(scan):
    """A scan, all that's known about it, and what's in it."""
    i = _known(scan)
    return i, _knows(i)[1], open(_full(scan), "rb").read()


SCANS = pytest.mark.parametrize("d,kind", [(d, k) for d in ("", DISK + "/") for k in ("jpg", "pdf")],       # a PDF and its copy have the same name
                                ids=["one drive, a photo", "one drive, a PDF", "two drives, a photo", "two drives, a PDF"])


def _where(at, i, had, holds):
    """Which of the two there are: the scan, its original, its searchable copy. Listed is only what's in its place, under the one
    number, with what's known about it."""
    places = _places()[0]
    scan, made = places.get(holds, []), places.get(b"searchable: " + holds, [])
    [row] = _rows("SELECT path FROM items WHERE path LIKE %s", os.path.dirname(at) + "/%")
    assert _at(row["path"]) == i and _knows(i)[1] == had, row
    return row["path"], scan, made


@SCANS
def test_a_scan_that_was_being_made_searchable(nas, other, monkeypatch, d, kind):
    steps = ("_begin+", *(("_digest", "_give", "_take_away") if d else ("_transfer",)), "place", "place+", "_record")
    for n, (at, again) in enumerate((at, again) for at in steps for again in (False, True)):
        was, copy = f"{d}S{n}/scan.{kind}", f"{d}S{n}/scan.pdf"
        i, had, holds = _scanned(was)
        stops(other, nas, at, f"intake.convert_item(c, {{'id': {i}, 'path': '{was}'}})")
        if again:
            _scan()
        _settle(monkeypatch)
        now, scan, made = _where(was, i, had, holds)
        if at in ("place+", "_record"):
            assert (now, scan, made) == (copy, ["_originals/" + was], [copy]), at
            assert [(v["path"], v["item_id"]) for v in _rows("SELECT * FROM conversions WHERE original = %s", scan[0])] == [(copy, i)]
        else:
            assert now == was and was in scan and made == [] and len(scan) == (2 if at == "_take_away" else 1), (at, scan)
            assert _rows("SELECT * FROM conversions WHERE path = %s", copy) == []


@SCANS
def test_an_original_that_was_being_put_back(nas, other, monkeypatch, d, kind):
    steps = ("_begin+", "_begin+ 2", "_transfer", "_record", "_after", "_transfer 2", *(("_give 2", "_take_away 2") if d else ()), "_record 2")
    for n, (at, again) in enumerate((at, again) for at in steps for again in (False, True)):
        was, copy = f"{d}S{n}/scan.{kind}", f"{d}S{n}/scan.pdf"
        i, had, holds = _scanned(was)
        carry_out(f"intake.convert_item(c, {{'id': {i}, 'path': '{was}'}})", nas)
        v = _rows("SELECT id FROM conversions WHERE item_id = %s", i)[0]["id"]
        stops(other, nas, at, f"intake.restore(c, {v})")
        if again:
            _scan()
            _hour(monkeypatch)
        _settle(monkeypatch)
        now, scan, made = _where(was, i, had, holds)
        back = bool(_rows("SELECT 1 FROM conversions WHERE id = %s AND restored_at IS NOT NULL", v))
        assert back == (at not in ("_begin+", "_begin+ 2", "_transfer")), at
        if back:
            assert now == was and was in scan and made == ["_to_delete/" + copy], (at, scan, made)
            assert len(scan) == (2 if at == "_take_away 2" else 1)
            assert [e["from"] for e in nas.get("/api/trash").json()["items"] if e["path"] == made[0]] == [copy]
        else:
            assert now == copy and made == [copy] and scan == ["_originals/" + was], (at, scan, made)
            carry_out(f"intake.restore(c, {v})", nas)
            assert _where(was, i, had, holds)[0] == was


# ---------------------------------------------------------------- the copies that Duplicates and Clean-up send away
def test_a_copy_that_was_being_set_aside_for_another(nas, other, monkeypatch):
    """It's in the Trash or where it was. And when the one that was to stay has gone with it (they were one file, reached in two
    ways, and OneNAS was stopped before it had looked), it comes back."""
    from onenas import extract
    for n, (at, d, lost) in enumerate((at, d, lost) for at in ("_begin+", "keep", "_transfer", "_record", "_after") for d in ("", DISK + "/")
                                      for lost in ((False, True) if at == "_record" else (False,))):
        stay, go = _known(f"C{n}/stays.jpg"), _known(f"{d}C{n}/goes.jpg")
        same = f"the same in both {n}".encode()
        for i, rel in ((stay, f"C{n}/stays.jpg"), (go, f"{d}C{n}/goes.jpg")):
            _write(rel, same)
            st = os.stat(_full(rel))
            _run("UPDATE items SET size = %s, mtime = %s, hash = %s WHERE id = %s",
                 st.st_size, datetime.fromtimestamp(st.st_mtime, timezone.utc), extract.file_hash(_full(rel), st.st_size), i)
        known = _knows(go)
        stops(other, nas, at, f"cl.post('/api/duplicates/resolve', json={{'keep_id': {stay}, 'remove_ids': [{go}]}})")
        if lost:
            os.unlink(_full(f"C{n}/stays.jpg"))
        _settle(monkeypatch)
        went = at in ("_record", "_after") and not lost
        assert _places()[0][same] == sorted([f"{d}C{n}/goes.jpg"] * (not went) + [f"C{n}/stays.jpg"] * (not lost) + [f"_to_delete/{d}C{n}/goes.jpg"] * went,
                                            key=_places()[0][same].index), at
        if went:
            assert nas.post("/api/trash/restore", json={"paths": [f"_to_delete/{d}C{n}/goes.jpg"]}).json()["errors"] == []
        assert _at(f"{d}C{n}/goes.jpg") == go and _knows(go) == known, (at, d, lost)


# ---------------------------------------------------------------- an account's own folder, which has its name
def test_a_private_folder_that_was_getting_its_new_name(nas, other, monkeypatch):
    steps = ("_begin+", "_transfer", "_record", "_after", "_home_done", "_home_done+")
    for n, at in enumerate(steps):
        old, new = f"Ann{n}", f"Bea{n}"
        uid = nas.post("/api/accounts", json={"name": old, "password": "Another-Strong-Pass-88", "role": "editor"}).json()["id"]
        a, b, c = (_known(f"Users/{old}/{x}.jpg") for x in ("a", "Box/b", "c"))
        known = {i: _renamed(_knows(i), old, new) for i in (a, b, c)}
        _trash(nas, c)
        stops(other, nas, at, f"cl.put('/api/accounts/{uid}', json={{'name': '{new}'}})")
        _scan()
        _settle(monkeypatch)
        assert not os.path.exists(_full(f"Users/{old}")), at
        assert nas.post("/api/trash/restore", json={"paths": [f"_to_delete/Users/{old}/c.jpg"]}).json()["paths"] == [f"Users/{new}/c.jpg"], at
        for i, x in ((a, "a"), (b, "Box/b"), (c, "c")):
            assert _at(f"Users/{new}/{x}.jpg") == i and _knows(i) == known[i], (at, x)


def test_a_folder_that_was_getting_another_spelling_of_its_name(nas, other, monkeypatch):
    """kim that is to be Kim, on Linux and on a disk that takes the two for one: it says yes to that and does nothing, so the
    folder goes there by way of a name in between (organize._respell), which is where it is when OneNAS stops half way."""
    from onenas import accounts
    _write("Same/x.txt")
    if not os.path.isdir(_full("sAME")):
        pytest.skip("this disk tells capitals from small letters")
    linux = """
import os
real = os.rename
def rename(a, b):
    try:
        if os.path.samefile(a, b):
            return
    except OSError:
        pass
    real(a, b)
os.rename = rename
"""
    for n, at in enumerate(("_begin+", "_rename+", "_rename+ 2", "_rename+ 3", "_home_done")):
        old, new = f"kim{n}", f"Kim{n}"
        uid = nas.post("/api/accounts", json={"name": old, "password": "Another-Strong-Pass-88", "role": "editor"}).json()["id"]
        a, b, c = (_known(f"Users/{old}/{x}.jpg") for x in ("a", "Box/b", "c"))
        d = _known(f"F{n}/trip/d.jpg")
        known = {i: _renamed(_knows(i), old, new) for i in (a, b, c)} | {d: _renamed(_knows(d), "trip", "Trip")}
        _trash(nas, c)
        stops(other, nas, at, linux + f"cl.put('/api/accounts/{uid}', json={{'name': '{new}'}})")
        if at != "_home_done":
            stops(other, nas, at, linux + f"cl.post('/api/fs/rename', json={{'path': 'F{n}/trip', 'name': 'Trip'}})")
        else:
            assert nas.post("/api/fs/rename", json={"path": f"F{n}/trip", "name": "Trip"}).status_code == 200
        accounts.ensure_homes()                                             # it starts again: who has no folder gets one
        _scan()
        _settle(monkeypatch)
        if at in ("_begin+", "_rename+"):                                   # a folder of nobody's own stays as it is then
            assert nas.post("/api/fs/rename", json={"path": f"F{n}/trip", "name": "Trip"}).status_code == 200, at
        assert new in os.listdir(_full("Users")) and old not in os.listdir(_full("Users")) and os.listdir(_full(f"F{n}")) == ["Trip"], at
        assert nas.post("/api/trash/restore", json={"paths": [f"_to_delete/Users/{old}/c.jpg"]}).json()["paths"] == [f"Users/{new}/c.jpg"], at
        for i, rel in ((a, f"Users/{new}/a.jpg"), (b, f"Users/{new}/Box/b.jpg"), (c, f"Users/{new}/c.jpg"), (d, f"F{n}/Trip/d.jpg")):
            assert _at(rel) == i and _knows(i) == known[i], (at, rel)


# ---------------------------------------------------------------- what's new, and gets its place when all of it is there
def test_an_upload_is_there_whole_or_not_at_all(nas, other, monkeypatch):
    for n, (at, there) in enumerate((("place", 0), ("_give", 0), ("_give+", 1), ("place+", 1))):
        _write(f"U{n}/here.txt")
        stops(other, nas, at, f"cl.post('/api/fs/upload', params={{'path': 'U{n}', 'name': 'new.txt'}}, content=b'sent {n}')")
        _settle(monkeypatch)
        assert _places()[0].get(f"sent {n}".encode(), []) == [f"U{n}/new.txt"] * there, at
        assert len(_rows("SELECT * FROM items WHERE path = %s", f"U{n}/new.txt")) == there, at


# ---------------------------------------------------------------- who settles it
def test_two_that_settle_at_once_do_each_thing_once(nas, other, monkeypatch):
    """The web server does it, and so does intake, in a container of its own. Both start at the same time."""
    from onenas import db, organize
    ids = [_known(f"T{n}/a.jpg") for n in range(8)]
    known = {i: _knows(i) for i in ids}
    for n, i in enumerate(ids):
        stops(other, nas, ("_record", "_transfer")[n % 2], f"cl.post('/api/fs/trash', json={{'item_ids': [{i}]}})")
    start = threading.Barrier(3)

    def settle():
        with db.connect() as c:
            start.wait()
            organize.recover(c)
    ways = [threading.Thread(target=settle) for _ in range(3)]
    for w in ways:
        w.start()
    assert elsewhere(other, nas, "organize.recover(c)") == 0
    for w in ways:
        w.join()
    assert _rows("SELECT * FROM moving") == []
    assert sorted(m["from_path"] for m in _rows("SELECT from_path FROM moves")) == [f"T{n}/a.jpg" for n in range(0, 8, 2)]
    assert [bool(_at(f"T{n}/a.jpg")) for n in range(8)] == [False, True] * 4
    assert nas.post("/api/trash/restore", json={"paths": [f"_to_delete/T{n}/a.jpg" for n in range(0, 8, 2)]}).json()["errors"] == []
    assert {i: _knows(i) for i in ids} == known


def test_another_disk_in_a_volumes_place_and_a_container_that_cant_tell(nas, other, monkeypatch, tmp_path_factory):
    """The inbox's container doesn't see which disks the NAS has (storage._knows): the stick that's plugged in now is for it the
    volume a file was on its way to, and the file is at neither end. It leaves that to the web app, which waits for the disk."""
    from onenas import db, organize, storage
    i, away = _known("C/a.jpg"), str(tmp_path_factory.mktemp("away") / "its disk")
    known = _knows(i)
    stops(other, nas, "_record", f"cl.post('/api/fs/move', json={{'item_ids': [{i}], 'to': '{DISK}'}})")
    os.rename(_full(DISK), away)
    _write(f"{DISK}/of another one.txt")
    with db.connect() as c:
        db.set_state(c, "drives", json.dumps([{"path": "/volumeUSB1/usbshare", "name": DISK, "uuid": "1111-AAAA"}]))
        with monkeypatch.context() as m:
            m.setattr(storage, "_is_mounted", lambda full: True)
            m.setattr(storage, "STATE_DIR", away + "/none")
            assert storage.offline(c) == [] and organize.recover(c) == 0
        _scan()
        assert len(_rows("SELECT * FROM moving")) == 1 and _at("C/a.jpg") == i
        shutil.rmtree(_full(DISK))
        os.rename(away, _full(DISK))
        monkeypatch.setattr(storage, "offline", lambda c: [])
        monkeypatch.setattr(storage, "STATE_DIR", os.path.dirname(away))          # the web app's
        assert organize.recover(c) == 1
    assert _at(f"{DISK}/a.jpg") == i and _knows(i) == known


@pytest.mark.parametrize("settled", [False, True], ids=["alone", "settled by the other"])
@pytest.mark.parametrize("kind", ["filed", "trashed", "folder_trashed", "folder_put_back", "undone", "folder_trash_undone"])
def test_the_database_goes_away_in_the_middle(nas, other, monkeypatch, kind, settled):
    """It's started again while a file is on its way, and with its connection the lock is gone that tells the others to leave
    this move alone. One of them may have settled it by the time this one can write down what it did."""
    from onenas import db, organize
    way = KINDS[kind][0](nas, "K0", "")
    known = getattr(way, "known", None) or {i: way.knows(i) for i in way.files}
    real, cut = organize._transfer, []

    def transfer(*a):
        real(*a)
        if not cut:
            cut.append(1)
            with db._open() as c:
                c.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = current_database() AND pid <> pg_backend_pid()")
            assert not settled or elsewhere(other, nas, "organize.recover(c)") == 0
    monkeypatch.setattr(organize, "_transfer", transfer)
    with contextlib.suppress(Exception):            # the page may say that something went wrong
        carry_out(way.do, nas)
    assert cut
    monkeypatch.setattr(organize, "_transfer", real)
    _settle(monkeypatch, kind.startswith("folder"))
    old, new = (os.path.dirname(p) if way.folder else p for p in way.files[min(way.files)])
    assert len(_rows("SELECT * FROM moves WHERE from_path = %s AND to_path = %s", old, new)) == ("undone" not in kind)
    _settled(nas, way, known, "", False)
