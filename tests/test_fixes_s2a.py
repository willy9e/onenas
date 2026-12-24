"""Filing and organizing (organize.py): approving, rejecting and undoing when two things happen at
once, when a copy to another drive stops half way, and when what moved was a folder."""
import errno
import os
import shutil

from conftest import reset_db, client


def _root():
    from onenas import config
    return config.DATA_ROOT


def _fresh():
    """A signed-in client on an empty database, with no S2a folder (nor one in the Trash or among the originals)."""
    reset_db()
    from onenas import config, db
    db.init(); config.invalidate()
    for base in ("", "_to_delete", "_originals"):
        shutil.rmtree(os.path.join(_root(), base, "S2a"), ignore_errors=True)
    return client()


def _file(rel, body=b"x"):
    """A file on the disk and in the index. Returns its id."""
    from onenas import db
    full = os.path.join(_root(), rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    open(full, "wb").write(body)
    with db.connect() as c:
        return c.execute("INSERT INTO items (path, name, ext, status, size) VALUES (%s, %s, %s, 'done', %s) RETURNING id",
                         (rel, os.path.basename(rel), os.path.splitext(rel)[1], len(body))).fetchone()["id"]


def _names(rel):
    """Every file and folder under a folder, by its path from there."""
    top = os.path.join(_root(), rel)
    return sorted(os.path.relpath(os.path.join(d, n), top) for d, ds, fs in os.walk(top) for n in ds + fs)


def _setup():
    """Five files in S2a/Downloads, each with a suggestion waiting (as tests/test_review.py has them)."""
    reset_db()
    from onenas import config, db
    db.init(); config.invalidate()
    shutil.rmtree(f"{_root()}/S2a", ignore_errors=True); os.makedirs(f"{_root()}/S2a/Downloads")
    c = db.connect()
    rows = [("a.pdf", "S2a/Bills/Duke", 0.95, "Bills"), ("b.pdf", "S2a/Bills/Duke", 0.92, "Bills"),
            ("c.pdf", "S2a/Bills/Duke", 0.6, "Bills"), ("d.pdf", "S2a/Taxes/2025", 0.9, "Taxes"),
            ("e.pdf", "S2a/Taxes/2025", 0.5, None)]
    for name, folder, conf, cat in rows:
        open(f"{_root()}/S2a/Downloads/{name}", "w").write(name)
        iid = c.execute("INSERT INTO items (path, name, ext, status, category) VALUES (%s, %s, '.pdf', 'done', %s) RETURNING id",
                        (f"S2a/Downloads/{name}", name, cat)).fetchone()["id"]
        c.execute("INSERT INTO suggestions (item_id, from_path, to_path, confidence, reason) VALUES (%s, %s, %s, %s, 'x')",
                  (iid, f"S2a/Downloads/{name}", f"{folder}/{name}", conf))
    return c


def _waiting(cl):
    return {s["from_path"]: s for s in cl.get("/api/suggestions").json()}


# ---------------------------------------------------------------- one decision at a time
def test_approve_twice_at_once_moves_the_file_once(monkeypatch):
    from onenas import db, organize
    _setup()
    cl = client()
    a = _waiting(cl)["S2a/Downloads/a.pdf"]["id"]
    real, calls, second = organize._move, [], {}

    def slow_move(src, dst):
        calls.append(src)
        if len(calls) == 1:
            # the file is still being copied to another drive when Approve arrives again (a double
            # tap, a retry after a slow answer), and then a Reject
            with db.connect() as c2:
                for what in (organize.approve, organize.reject):
                    try:
                        what(c2, a)
                        second[what.__name__] = "went through"
                    except organize.MoveError as e:
                        second[what.__name__] = str(e)
        return real(src, dst)

    monkeypatch.setattr(organize, "_move", slow_move)
    r = cl.post(f"/api/suggestions/{a}/approve")
    assert second == {"approve": "suggestion not pending", "reject": "suggestion not pending"}
    assert r.status_code == 200 and r.json() == {"to_path": "S2a/Bills/Duke/a.pdf"}
    assert calls == ["S2a/Downloads/a.pdf"]                                       # moved once
    assert os.listdir(f"{_root()}/S2a/Bills/Duke") == ["a.pdf"] and not os.path.exists(f"{_root()}/S2a/Downloads/a.pdf")
    assert [(x["id"], x["status"]) for x in cl.get("/api/suggestions/history").json()["rows"]] == [(a, "approved")]
    assert len(cl.get("/api/moves").json()) == 1


def test_a_decision_that_fails_leaves_the_suggestion_free():
    """The lock goes with the decision, also when nothing came of it: the next one isn't turned away."""
    from onenas import db, organize
    import pytest
    _setup()
    cl = client()
    b = _waiting(cl)["S2a/Downloads/b.pdf"]["id"]
    with db.connect() as c1, db.connect() as c2:
        with pytest.raises(organize.MoveError, match="invalid target path"):
            organize.approve(c1, b, "../outside.pdf")
        assert organize.approve(c2, b) == "S2a/Bills/Duke/b.pdf"                   # on another connection
    # a Reject while another connection holds the suggestion is told so, as an Approve is
    d = _waiting(cl)["S2a/Downloads/d.pdf"]["id"]
    with db.connect() as c1:
        with organize._deciding(c1, d):
            r = cl.post(f"/api/suggestions/{d}/reject")
            assert r.status_code == 409 and r.json()["detail"] == "suggestion not pending"
            r = cl.post("/api/suggestions/bulk", json={"action": "reject", "ids": [d]}).json()
            assert r["done"] == [] and r["failed"] == [{"id": d, "error": "suggestion not pending"}]
    assert cl.post(f"/api/suggestions/{d}/reject").json() == {"ok": True}
    assert "S2a/Downloads/d.pdf" not in _waiting(cl)


# ---------------------------------------------------------------- a rule made while a page is open
def test_a_page_read_before_a_rule_cant_send_files_where_the_rule_points():
    from onenas import db, organize
    c = _setup()
    cl = client()
    page = _waiting(cl)                                     # what a Review page shows, read before the rule
    a, b, old_c, d, e = (page[f"S2a/Downloads/{n}.pdf"]["id"] for n in "abcde")
    c.execute("UPDATE items SET correspondent='Duke Energy', text_content='Duke Energy statement' WHERE name IN ('a.pdf', 'c.pdf')")
    r = cl.post(f"/api/suggestions/{a}/rule", json={"folder": "S2a/Bills/Utilities"}).json()
    assert r["name"] == "Duke Energy → S2a/Bills/Utilities" and r["retargeted"] == 2
    # the page still has c.pdf going to Bills/Duke, under its old number: ticking it and approving moves nothing
    r = cl.post("/api/suggestions/bulk", json={"action": "approve", "ids": [old_c]}).json()
    assert r["done"] == [] and r["failed"] == [{"id": old_c, "error": "suggestion not pending"}]
    r = cl.post(f"/api/suggestions/{old_c}/approve", json={"to_path": page["S2a/Downloads/c.pdf"]["to_path"]})
    assert r.status_code == 409 and r.json()["detail"] == "suggestion not pending"
    assert os.path.exists(f"{_root()}/S2a/Downloads/c.pdf") and not os.path.exists(f"{_root()}/S2a/Bills")
    # read again, c.pdf waits with the rule's folder under a new number, in the place it had in the list
    now = _waiting(cl)
    new_c = now["S2a/Downloads/c.pdf"]
    assert new_c["id"] not in (s["id"] for s in page.values()) and new_c["to_path"] == "S2a/Bills/Utilities/c.pdf"
    assert new_c["reason"].startswith("Rule: ") and new_c["confidence"] == 1.0
    assert new_c["created_at"] == page["S2a/Downloads/c.pdf"]["created_at"]
    # the one the rule was made from keeps its number (its card is where the folder was chosen), and so
    # does one the rule isn't about
    assert (now["S2a/Downloads/a.pdf"]["id"], now["S2a/Downloads/a.pdf"]["to_path"]) == (a, "S2a/Bills/Utilities/a.pdf")
    assert (now["S2a/Downloads/b.pdf"]["id"], now["S2a/Downloads/b.pdf"]["to_path"]) == (b, "S2a/Bills/Duke/b.pdf")
    assert len(now) == 5
    r = cl.post("/api/suggestions/bulk", json={"action": "approve", "ids": [new_c["id"]]}).json()
    assert r["done"] == [new_c["id"]] and os.path.exists(f"{_root()}/S2a/Bills/Utilities/c.pdf")

    # one that's being approved somewhere else at this very moment is left to that
    c.execute("UPDATE items SET correspondent='Tax Office', text_content='Tax Office letter' WHERE name IN ('d.pdf', 'e.pdf')")
    with db.connect() as busy, organize._deciding(busy, e):
        r = cl.post(f"/api/suggestions/{d}/rule", json={"folder": "S2a/Taxes/Letters"}).json()
    assert r["retargeted"] == 1
    now = _waiting(cl)
    assert (now["S2a/Downloads/d.pdf"]["id"], now["S2a/Downloads/d.pdf"]["to_path"]) == (d, "S2a/Taxes/Letters/d.pdf")
    assert [now["S2a/Downloads/e.pdf"][k] for k in ("id", "to_path", "reason")] == [e, "S2a/Taxes/2025/e.pdf", "x"]
    # the same rule asked for again (the answer got lost): the suggestion it was made from is still there
    r = cl.post(f"/api/suggestions/{d}/rule", json={"folder": "S2a/Taxes/Letters"})
    assert r.status_code == 200 and r.json()["retargeted"] == 2
    new_e = _waiting(cl)["S2a/Downloads/e.pdf"]
    assert new_e["id"] not in (d, e) and new_e["to_path"] == "S2a/Taxes/Letters/e.pdf"
    # and once more: what goes there already keeps its number, whoever asks
    assert cl.post(f"/api/suggestions/{d}/rule", json={"folder": "S2a/Taxes/Letters"}).json()["retargeted"] == 2
    assert {s["id"] for s in _waiting(cl).values()} == {a, b, d, new_e["id"]}


# ---------------------------------------------------------------- a copy to another drive that stops half way
def _other_drive(monkeypatch):
    """S2a/Other is another drive: a rename into it or out of it is refused, as a disk refuses it."""
    real, other = os.rename, os.path.realpath(os.path.join(_root(), "S2a/Other")) + os.sep

    def rename(src, dst, **kw):
        if len({os.path.realpath(os.fspath(p)).startswith(other) for p in (src, dst)}) == 2:
            raise OSError(errno.EXDEV, os.strerror(errno.EXDEV), os.fspath(src))
        return real(src, dst, **kw)
    monkeypatch.setattr(os, "rename", rename)


def _fills_up(monkeypatch):
    """The disk a file is copied to fills up when half of it is there."""
    def copyfile(src, dst, *, follow_symlinks=True):
        data = open(src, "rb").read()
        with open(dst, "wb") as f:
            f.write(data[:len(data) // 2])
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), os.fspath(dst))
    monkeypatch.setattr(shutil, "copyfile", copyfile)


def test_a_move_to_another_drive_that_stops_half_way_leaves_no_cut_off_file(monkeypatch):
    from onenas import intake
    cl = _fresh()
    body = b"0123456789" * 1000
    i = _file("S2a/Here/report.pdf", body)
    _file("S2a/Here/Box/a.txt", b"a" * 4000); _file("S2a/Here/Box/Sub/b.txt", b"b" * 4000)
    os.makedirs(f"{_root()}/S2a/Other")
    _other_drive(monkeypatch)
    with monkeypatch.context() as full:
        _fills_up(full)
        r = cl.post("/api/fs/move", json={"item_ids": [i], "to": "S2a/Other"}).json()
        assert r["moved"] == 0 and "No space left" in r["errors"][0]
        # nothing under the file's name where it was going, and nothing hidden left behind; the original is whole
        assert _names("S2a/Other") == []
        assert open(f"{_root()}/S2a/Here/report.pdf", "rb").read() == body
        assert cl.get(f"/api/items/{i}").json()["path"] == "S2a/Here/report.pdf"
        # a folder moved whole: no file of it is left cut off either
        r = cl.post("/api/fs/move", json={"folders": ["S2a/Here/Box"], "to": "S2a/Other"}).json()
        assert r["moved"] == 0 and r["errors"]
        assert not [n for n in _names("S2a/Other") if n.endswith(".txt") or ".onenas-" in n]
        assert _names("S2a/Here/Box") == ["Sub", "Sub/b.txt", "a.txt"]
        # the original of a scan that's kept on the main drive
        _file("S2a/Other/scan.pdf", body)
        try:
            intake._keep_original("S2a/Other/scan.pdf")
            assert False, "the copy failed, so this must say so"
        except OSError as e:
            assert e.errno == errno.ENOSPC
        assert _names("_originals/S2a/Other") == [] and os.path.getsize(f"{_root()}/S2a/Other/scan.pdf") == len(body)
    # with room again a second try brings the whole file, under its own name and not as "report (2).pdf"
    assert cl.post("/api/fs/move", json={"item_ids": [i], "to": "S2a/Other"}).json() == {"moved": 1, "errors": []}
    assert open(f"{_root()}/S2a/Other/report.pdf", "rb").read() == body and not os.path.exists(f"{_root()}/S2a/Here/report.pdf")
    assert not [n for n in _names("S2a/Other") if "(2)" in n or ".onenas-" in n]
    assert cl.get(f"/api/items/{i}").json()["path"] == "S2a/Other/report.pdf"
    assert intake._keep_original("S2a/Other/scan.pdf") == "_originals/S2a/Other/scan.pdf"
    assert _names("_originals/S2a/Other") == ["scan.pdf"] and not os.path.exists(f"{_root()}/S2a/Other/scan.pdf")


def test_a_file_copied_to_another_drive_never_lands_on_one_that_took_its_name(monkeypatch):
    from onenas import organize
    _fresh()
    _file("S2a/Here/a.txt", b"mine")
    os.makedirs(f"{_root()}/S2a/Other")
    _other_drive(monkeypatch)
    real = shutil.copyfile

    def slow_copy(src, dst, **kw):
        # while it's being copied, something else is saved under the name it was going to have
        open(f"{_root()}/S2a/Other/a.txt", "w").write("theirs")
        return real(src, dst, **kw)
    for can_link in (True, False):
        with monkeypatch.context() as m:
            m.setattr(shutil, "copyfile", slow_copy)
            if not can_link:                    # a drive where a file can't have a second name (exFAT)
                m.setattr(os, "link", lambda *a, **kw: (_ for _ in ()).throw(OSError(errno.EPERM, os.strerror(errno.EPERM))))
            try:
                organize._move("S2a/Here/a.txt", "S2a/Other/a.txt")
                assert False, "the name was taken meanwhile, so this must say so"
            except FileExistsError:
                pass
        assert open(f"{_root()}/S2a/Other/a.txt").read() == "theirs" and open(f"{_root()}/S2a/Here/a.txt").read() == "mine"
        assert _names("S2a/Other") == ["a.txt"]
        os.remove(f"{_root()}/S2a/Other/a.txt")
        # and with nothing in the way it arrives, whichever way the drive names files
        with monkeypatch.context() as m:
            if not can_link:
                m.setattr(os, "link", lambda *a, **kw: (_ for _ in ()).throw(OSError(errno.EPERM, os.strerror(errno.EPERM))))
            assert organize._move("S2a/Here/a.txt", "S2a/Other/a.txt") == "S2a/Other/a.txt"
        assert _names("S2a/Other") == ["a.txt"] and _names("S2a/Here") == []
        assert organize._move("S2a/Other/a.txt", "S2a/Here/a.txt") == "S2a/Here/a.txt"      # back, for the other way


# ---------------------------------------------------------------- a Reject that rejects nothing
def test_reject_says_so_when_there_was_nothing_to_reject():
    _setup()
    cl = client()
    page = _waiting(cl)
    a, b, c, d, e = (page[f"S2a/Downloads/{n}.pdf"]["id"] for n in "abcde")
    assert cl.post(f"/api/suggestions/{a}/approve").status_code == 200
    os.remove(f"{_root()}/S2a/Downloads/c.pdf")
    assert cl.post(f"/api/suggestions/{c}/approve").status_code == 409            # nothing to move: it failed

    def decided():
        return sorted((x["id"], x["status"]) for x in cl.get("/api/suggestions/history").json()["rows"])
    assert decided() == [(a, "approved"), (c, "failed")]
    # a page read before that still shows them: "Rejected" would be untrue, the file moved (or couldn't be)
    for gone in (a, c, 999999):
        r = cl.post(f"/api/suggestions/{gone}/reject")
        assert r.status_code == 409 and r.json()["detail"] == "suggestion not pending"
    assert decided() == [(a, "approved"), (c, "failed")]
    # rejected a second time (a double tap, a go again after a lost answer) is still what was asked for
    for _ in range(2):
        r = cl.post(f"/api/suggestions/{d}/reject")
        assert r.status_code == 200 and r.json() == {"ok": True}
    assert decided() == [(a, "approved"), (c, "failed"), (d, "rejected")]
    # many at once: the ones nothing came of are told apart
    r = cl.post("/api/suggestions/bulk", json={"action": "reject", "ids": [a, e, d, 999999]}).json()
    assert r["done"] == [e, d]
    assert r["failed"] == [{"id": a, "error": "suggestion not pending"}, {"id": 999999, "error": "suggestion not pending"}]
    assert set(_waiting(cl)) == {"S2a/Downloads/b.pdf"}


# ---------------------------------------------------------------- approved to the place the file is in
def test_approving_to_the_place_the_file_is_in_renames_nothing():
    c = _setup()
    cl = client()
    page = _waiting(cl)
    a, b, d = (page[f"S2a/Downloads/{n}.pdf"]["id"] for n in "abd")
    # the folder typed back to the one the file is in (the web sends what's in the box)
    for there in ("S2a/Downloads/a.pdf", "/S2a/Downloads/./a.pdf"):
        r = cl.post(f"/api/suggestions/{a}/approve", json={"to_path": there})
        assert r.status_code == 409 and r.json()["detail"] == "the file is already there"
    assert sorted(os.listdir(f"{_root()}/S2a/Downloads")) == [f"{n}.pdf" for n in "abcde"]       # no "a (2).pdf"
    assert cl.get("/api/moves").json() == []
    # it still waits, as it was, and can go where it was meant to
    assert [_waiting(cl)["S2a/Downloads/a.pdf"][k] for k in ("id", "to_path")] == [a, "S2a/Bills/Duke/a.pdf"]
    # the place it would go to is another name the disk has for this very file
    os.makedirs(f"{_root()}/S2a/Bills/Duke"); os.link(f"{_root()}/S2a/Downloads/b.pdf", f"{_root()}/S2a/Bills/Duke/b.pdf")
    r = cl.post("/api/suggestions/bulk", json={"action": "approve", "ids": [b, a]}).json()
    assert r == {"done": [a], "failed": [{"id": b, "error": "the file is already there"}]}
    assert sorted(os.listdir(f"{_root()}/S2a/Bills/Duke")) == ["a.pdf", "b.pdf"] and "S2a/Downloads/b.pdf" in _waiting(cl)

    # A rule for the folder its files are in already: none of them is left waiting to be "moved" there.
    # One of the same sender in another folder does go there.
    c.execute("UPDATE items SET correspondent='Tax Office', text_content='Tax Office letter' WHERE name IN ('d.pdf', 'e.pdf')")
    os.makedirs(f"{_root()}/S2a/Post"); open(f"{_root()}/S2a/Post/f.pdf", "w").write("f")
    f = c.execute("""INSERT INTO items (path, name, ext, status, correspondent, text_content)
                     VALUES ('S2a/Post/f.pdf', 'f.pdf', '.pdf', 'done', 'Tax Office', 'Tax Office letter') RETURNING id""").fetchone()["id"]
    c.execute("INSERT INTO suggestions (item_id, from_path, to_path, confidence, reason) VALUES (%s, 'S2a/Post/f.pdf', 'S2a/Taxes/2025/f.pdf', 0.7, 'x')", (f,))
    r = cl.post(f"/api/suggestions/{d}/rule", json={"folder": "S2a/Downloads"}).json()
    assert r["name"] == "Tax Office → S2a/Downloads" and r["retargeted"] == 1
    now = _waiting(cl)
    assert set(now) == {"S2a/Downloads/b.pdf", "S2a/Downloads/c.pdf", "S2a/Post/f.pdf"}
    assert now["S2a/Post/f.pdf"]["to_path"] == "S2a/Downloads/f.pdf" and not [s for s in now.values() if s["to_path"] == s["from_path"]]
    # they weren't decided, so History has nothing of them
    assert [x["id"] for x in cl.get("/api/suggestions/history").json()["rows"]] == [a]
