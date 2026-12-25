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
    real, calls, second = organize._transfer, [], {}

    def slow_move(src, dst, tmp):
        calls.append(os.path.relpath(src, _root()))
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
        return real(src, dst, tmp)

    monkeypatch.setattr(organize, "_transfer", slow_move)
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


def test_a_group_approved_from_an_old_page_leaves_out_what_a_rule_sent_elsewhere():
    c = _setup()
    cl = client()
    c.execute("UPDATE items SET correspondent='Duke Energy', text_content='Duke Energy statement' WHERE name IN ('a.pdf', 'b.pdf', 'c.pdf')")
    page, shown = _waiting(cl), cl.get("/api/suggestions/groups?by=to").json()
    a = page["S2a/Downloads/a.pdf"]["id"]
    assert cl.post(f"/api/suggestions/{a}/rule", json={"folder": "S2a/Bills/Utilities"}).json()["retargeted"] == 3
    # the page read before that presses the button of the group the files were in, then "Approve all"
    for group in ({"by": "to", "key": "S2a/Bills/Duke"}, {"all": True}):
        assert cl.post("/api/suggestions/bulk", json={"action": "approve", "group": {**group, "upto": shown["newest"]}}).status_code == 200
    # b and c go on waiting, now with the place the rule gave them, which that page never showed
    now = _waiting(cl)
    assert {f: s["to_path"] for f, s in now.items()} == {f"S2a/Downloads/{n}.pdf": f"S2a/Bills/Utilities/{n}.pdf" for n in "bc"}
    assert sorted(os.listdir(f"{_root()}/S2a/Downloads")) == ["b.pdf", "c.pdf"]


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
    from onenas import organize

    def copy(src, dst):
        data = open(src, "rb").read()
        with open(dst, "wb") as f:
            f.write(data[:len(data) // 2])
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), os.fspath(dst))
    monkeypatch.setattr(organize, "_copy_data", copy)


def _keep_original(rel):
    """The original of a scan goes out of the way, and its searchable copy is put beside its place (organize.set_aside)."""
    from onenas import db, organize
    stem, ext = os.path.splitext(rel)
    with db.connect() as c, organize.set_aside(c, rel, f"_originals/{rel}", f"{stem} searchable{ext}") as aside:
        open(f"{_root()}/{aside['target']}", "wb").write(b"%PDF")
    return aside["to_path"]


def _carry(src, dst):
    """A move by itself, without a word about it anywhere (organize._transfer)."""
    from onenas import organize
    organize._transfer(f"{_root()}/{src}", f"{_root()}/{dst}", os.path.join(_root(), os.path.dirname(dst), organize.TMP + "0"))


def test_a_move_to_another_drive_that_stops_half_way_leaves_no_cut_off_file(monkeypatch):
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
        # a folder moved whole: nothing of it is left there either
        r = cl.post("/api/fs/move", json={"folders": ["S2a/Here/Box"], "to": "S2a/Other"}).json()
        assert r["moved"] == 0 and r["errors"]
        assert _names("S2a/Other") == []
        assert _names("S2a/Here/Box") == ["Sub", "Sub/b.txt", "a.txt"]
        # the original of a scan that's kept on the main drive
        _file("S2a/Other/scan.pdf", body)
        try:
            _keep_original("S2a/Other/scan.pdf")
            assert False, "the copy failed, so this must say so"
        except OSError as e:
            assert e.errno == errno.ENOSPC
        assert _names("_originals/S2a/Other") == [] and os.path.getsize(f"{_root()}/S2a/Other/scan.pdf") == len(body)
    # with room again a second try brings the whole file, under its own name and not as "report (2).pdf"
    assert cl.post("/api/fs/move", json={"item_ids": [i], "to": "S2a/Other"}).json() == {"moved": 1, "errors": []}
    assert open(f"{_root()}/S2a/Other/report.pdf", "rb").read() == body and not os.path.exists(f"{_root()}/S2a/Here/report.pdf")
    assert not [n for n in _names("S2a/Other") if "(2)" in n or ".onenas-" in n]
    assert cl.get(f"/api/items/{i}").json()["path"] == "S2a/Other/report.pdf"
    assert _keep_original("S2a/Other/scan.pdf") == "_originals/S2a/Other/scan.pdf"
    assert _names("_originals/S2a/Other") == ["scan.pdf"] and not os.path.exists(f"{_root()}/S2a/Other/scan.pdf")
    # on one drive it's the very same file, with its owner and all, and no copy of it
    _file("S2a/Here/scan.pdf", body); same = os.stat(f"{_root()}/S2a/Here/scan.pdf").st_ino
    assert _keep_original("S2a/Here/scan.pdf") == "_originals/S2a/Here/scan.pdf"
    assert os.stat(f"{_root()}/_originals/S2a/Here/scan.pdf").st_ino == same


def test_a_folder_moved_to_another_drive_arrives_whole_or_not_at_all(monkeypatch):
    from onenas import organize
    cl = _fresh()
    inside = ["Sub/c.txt", "a.txt", "b.txt"]
    ids = [_file(f"S2a/Here/Box/{n}", b"x" * 4000) for n in inside]
    os.makedirs(f"{_root()}/S2a/Other")
    _other_drive(monkeypatch)
    real, tried = organize._copy_data, []

    def room_for_one(src, dst):
        tried.append(src)
        if len(tried) > 1:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), os.fspath(dst))
        return real(src, dst)
    with monkeypatch.context() as full:
        full.setattr(organize, "_copy_data", room_for_one)
        r = cl.post("/api/fs/move", json={"folders": ["S2a/Here/Box"], "to": "S2a/Other"}).json()
    # said in a few words, not with a line for every file that didn't fit
    assert r["moved"] == 0 and len(r["errors"]) == 1 and r["errors"][0].startswith("S2a/Here/Box: [Errno 28] No space left on device")
    assert r["errors"][0].count("No space left") == 1
    # the file that did fit isn't left there in a "Box" of its own, which a scan would list as more files; and as
    # nothing of it stays, the rest isn't tried after the one that didn't
    assert len(tried) == 2 and _names("S2a/Other") == []
    assert _names("S2a/Here/Box") == ["Sub", *inside]
    _scan()
    assert _indexed("S2a/%") == [f"S2a/Here/Box/{n}" for n in inside]
    # nor when a drive just stops giving in the middle of a file, without a word
    with monkeypatch.context() as m:
        m.setattr(organize, "_copy_data", lambda src, dst: open(dst, "wb").write(open(src, "rb").read()[:10]))
        for what in ({"folders": ["S2a/Here/Box"]}, {"item_ids": ids[:1]}):
            r = cl.post("/api/fs/move", json={**what, "to": "S2a/Other"}).json()
            assert r["moved"] == 0 and len(r["errors"]) == 1 and _names("S2a/Other") == []
    # nor without the links in it, which an exFAT drive can't have
    os.symlink("a.txt", f"{_root()}/S2a/Here/Box/link")
    with monkeypatch.context() as m:
        m.setattr(os, "symlink", lambda *a, **kw: (_ for _ in ()).throw(OSError(errno.EPERM, os.strerror(errno.EPERM))))
        r = cl.post("/api/fs/move", json={"folders": ["S2a/Here/Box"], "to": "S2a/Other"}).json()
        assert r == {"moved": 0, "errors": ["S2a/Here/Box: [Errno 1] Operation not permitted"]} and _names("S2a/Other") == []
    os.remove(f"{_root()}/S2a/Here/Box/link")
    # nor with one file written over another: "A.txt" and "a.txt" are two files here, and one name on any USB stick
    listdir = os.listdir
    with monkeypatch.context() as m:
        m.setattr(os, "listdir", lambda path: [n for n in listdir(path) for _ in range(1 + (n == "a.txt"))])        # stands for the two
        r = cl.post("/api/fs/move", json={"folders": ["S2a/Here/Box"], "to": "S2a/Other"}).json()
        assert r["moved"] == 0 and "a.txt and another name beside it are the same on that drive" in r["errors"][0] and _names("S2a/Other") == []
    assert _names("S2a/Here/Box") == ["Sub", *inside]
    # with room again a second try brings the folder under its own name (not as "Box (2)"), with what's known of its files
    assert cl.post("/api/fs/move", json={"folders": ["S2a/Here/Box"], "to": "S2a/Other"}).json() == {"moved": 1, "errors": []}
    assert _names("S2a/Other") == ["Box", "Box/Sub", *(f"Box/{n}" for n in inside)] and _names("S2a/Here") == []
    assert [cl.get(f"/api/items/{i}").json()["path"] for i in ids] == [f"S2a/Other/Box/{n}" for n in inside]
    # What the disk itself refuses isn't tried with a copy, which wouldn't get further: a name it doesn't take, a full
    # disk, one that can only be read, no rights. A drive that can't move things in one step at all does get a copy.
    for code, copied in ((errno.ENAMETOOLONG, False), (errno.ENOSPC, False), (errno.EROFS, False), (errno.EACCES, False), (errno.ENOSYS, True)):
        with monkeypatch.context() as m:
            m.setattr(os, "rename", lambda src, dst, **kw: (_ for _ in ()).throw(OSError(code, os.strerror(code), src)))
            try:
                _carry("S2a/Other/Box/a.txt", "S2a/Here/a.txt")
                assert copied, "the disk said no, so this must say so"
            except (OSError, organize.MoveError) as e:              # (that it has no rights to a file is said in words)
                assert (e.__cause__ or e).errno == code and not copied
        assert _names("S2a/Here") == ["a.txt"] * copied and ("Box/a.txt" in _names("S2a/Other")) == (not copied)
    # a folder that has the other drive inside it isn't copied into itself, over and over
    try:
        _carry("S2a", "S2a/Other/S2a")
        assert False, "there's no end to that, so this must say so"
    except OSError as e:
        assert str(e) == "can't move a folder into itself"
    assert os.listdir(f"{_root()}/S2a/Other") == ["Box"]


def test_a_move_that_cant_take_the_original_away_leaves_one_copy_not_two(monkeypatch):
    """A drive that can only be read, or a network drive whose account may not delete: copying from it works."""
    from onenas import organize
    cl = _fresh()
    i = _file("S2a/Other/report.pdf", b"report"); _file("S2a/Other/Box/a.txt"); _file("S2a/Other/Box/Sub/b.txt")
    os.makedirs(f"{_root()}/S2a/Here")
    before = _names("S2a")
    _other_drive(monkeypatch)

    def tries():
        return [cl.post("/api/fs/move", json={**what, "to": "S2a/Here"}).json() for what in ({"item_ids": [i]}, {"folders": ["S2a/Other/Box"]})]
    other, access, unlink, copyfile, copied = os.path.realpath(f"{_root()}/S2a/Other"), os.access, os.unlink, organize._copy_data, []

    def no_unlink(path, *, dir_fd=None):
        # a folder is emptied by names that are looked up from the open folder
        where = os.stat(os.path.dirname(path) if dir_fd is None else dir_fd)
        if any(os.path.samestat(where, os.stat(d)) for d, _, _ in os.walk(other)):
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), path)
        return unlink(path, dir_fd=dir_fd)

    def noted(src, dst):
        copied.append(src)
        return copyfile(src, dst)
    monkeypatch.setattr(os, "unlink", no_unlink)
    monkeypatch.setattr(organize, "_copy_data", noted)
    for _ in range(2):                          # asked a second time it's no different
        for r in tries():
            assert r["moved"] == 0 and "Permission denied" in r["errors"][0]
        assert _names("S2a") == before          # nothing of it is in S2a/Here, and nothing has left S2a/Other
    assert copied
    # where it's plain beforehand that nothing can be taken away, nothing is copied for it either: from a drive
    # that can only be read (the file and the folder), or from a folder that's like that by itself (only the folder)
    for only_read, refused in ((other, 2), (f"{other}/Box", 1)):
        copied.clear()
        monkeypatch.setattr(os, "access", lambda path, mode, **kw: access(path, mode, **kw)
                            and not (mode & os.W_OK and (os.path.realpath(path) + os.sep).startswith(only_read + os.sep)))
        for r in tries()[-refused:]:
            assert r["moved"] == 0 and "it's on a drive or in a folder that OneNAS may only read" in r["errors"][0]
        assert [os.path.basename(f) for f in copied] == ["report.pdf"] * (2 - refused) and _names("S2a") == before


def test_what_is_saved_into_a_folder_while_its_being_copied_isnt_lost(monkeypatch):
    from onenas import organize
    cl = _fresh()
    ids = [_file(f"S2a/Here/Camera/{n}.jpg", n.encode() * 100) for n in "abc"]
    os.makedirs(f"{_root()}/S2a/Here/Camera/Empty"); os.symlink("a.jpg", f"{_root()}/S2a/Here/Camera/link")
    os.makedirs(f"{_root()}/S2a/Other")
    _other_drive(monkeypatch)
    real, camera, copied = organize._copy_data, f"{_root()}/S2a/Here/Camera", []

    def meanwhile(src, dst):
        copied.append(os.path.basename(src))
        if len(copied) == 3:                    # with the last one to go a phone sends two photos, and the first is edited
            open(f"{camera}/new.jpg", "wb").write(b"new")
            open(f"{camera}/Empty/new.jpg", "wb").write(b"half of i")
            open(f"{camera}/{copied[0]}", "wb").write(b"edited")
        return real(src, dst)
    listdir = os.listdir
    with monkeypatch.context() as m:
        m.setattr(organize, "_copy_data", meanwhile)
        m.setattr(os, "listdir", lambda path: sorted(listdir(path), reverse=True))      # "Empty" comes last
        r = cl.post("/api/fs/move", json={"folders": ["S2a/Here/Camera"], "to": "S2a/Other"}).json()
    assert r == {"moved": 1, "errors": []}
    assert _names("S2a/Other/Camera") == ["Empty", "a.jpg", "b.jpg", "c.jpg", "link"]
    assert [cl.get(f"/api/items/{i}").json()["path"] for i in ids] == [f"S2a/Other/Camera/{n}.jpg" for n in "abc"]
    # what isn't in the copy stays where it was saved, and only that; and what wasn't there yet isn't in the copy
    assert _names("S2a/Here/Camera") == ["Empty", "Empty/new.jpg", copied[0], "new.jpg"] and open(f"{camera}/{copied[0]}").read() == "edited"

    # one file by itself isn't moved as it was before the change
    i = _file("S2a/Here/letter.txt", b"dear mum")

    def edited(src, dst):
        done = real(src, dst)
        open(src, "wb").write(b"dear dad"); os.utime(src, (1, 1))
        return done
    with monkeypatch.context() as m:
        m.setattr(organize, "_copy_data", edited)
        r = cl.post("/api/fs/move", json={"item_ids": [i], "to": "S2a/Other"}).json()
    assert r["moved"] == 0 and "letter.txt changed while it was being copied" in r["errors"][0]
    assert open(f"{_root()}/S2a/Here/letter.txt").read() == "dear dad" and "letter.txt" not in _names("S2a/Other")
    # A file that's deleted while its folder is being copied, as programs do with those they need for a moment, stops
    # nothing. When it's still there, something else is missing: the drive that's being copied to.
    for n in ("one.tmp", "two.tmp"):
        _file(f"S2a/Here/Busy/{n}")
    busy, gone, first = f"{_root()}/S2a/Here/Busy", [], []

    def drive_gone(src, dst):
        if first:
            raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), dst)
        first.append(src)
        return real(src, dst)

    def deleted(src, dst):
        if not gone:
            gone.append({"one.tmp": "two.tmp", "two.tmp": "one.tmp"}[os.path.basename(src)])
            os.remove(f"{busy}/{gone[0]}")
        return real(src, dst)
    for copyfile, moved, there in ((drive_gone, 0, 2), (deleted, 1, 0)):
        with monkeypatch.context() as m:
            m.setattr(organize, "_copy_data", copyfile)
            assert cl.post("/api/fs/move", json={"folders": ["S2a/Here/Busy"], "to": "S2a/Other"}).json()["moved"] == moved
        assert len(_names("S2a/Here/Busy")) == there and len(_names("S2a/Other/Busy")) == moved
    # One that's away just when its folder is read (a program saves by swapping files) isn't in the copy. It's back by
    # the time the others are taken away, looking as before, and has to stay.
    for n in ("a.txt", "b.txt"):
        _file(f"S2a/Here/Swap/{n}", n.encode())
    with monkeypatch.context() as m:
        m.setattr(os, "listdir", lambda path: [n for n in listdir(path) if n != "b.txt"])
        assert cl.post("/api/fs/move", json={"folders": ["S2a/Here/Swap"], "to": "S2a/Other"}).json() == {"moved": 1, "errors": []}
    assert _names("S2a/Other/Swap") == ["a.txt"] and open(f"{_root()}/S2a/Here/Swap/b.txt").read() == "b.txt"
    # and a folder with nothing in it is moved like any other
    os.makedirs(f"{_root()}/S2a/Here/Nothing/In it")
    assert cl.post("/api/fs/move", json={"folders": ["S2a/Here/Nothing"], "to": "S2a/Other"}).json() == {"moved": 1, "errors": []}
    assert _names("S2a/Other/Nothing") == ["In it"] and not os.path.exists(f"{_root()}/S2a/Here/Nothing")
    # and a link as the link it is, not as one more name for the file it leads to
    os.symlink(f"{_root()}/S2a/Here/letter.txt", f"{_root()}/S2a/Here/shortcut")
    _carry("S2a/Here/shortcut", "S2a/Other/shortcut")
    assert os.path.islink(f"{_root()}/S2a/Other/shortcut") and not os.path.lexists(f"{_root()}/S2a/Here/shortcut")


def test_a_drive_that_doesnt_take_a_files_rights_still_gets_the_file(monkeypatch):
    """An exFAT drive has no rights and a share can have rules of its own, so setting them there can be refused. Each
    try left one more whole copy there then, and the original where it was."""
    cl = _fresh()
    i = _file("S2a/Here/report.pdf", b"x" * 500)
    _file("S2a/Here/Box/Sub/a.txt", b"y" * 300)
    os.makedirs(f"{_root()}/S2a/Other")
    long_ago, files = 86400 * 365, ("report.pdf", "Box/Sub/a.txt")
    for f in files:
        os.utime(f"{_root()}/S2a/Here/{f}", (long_ago, long_ago))
    before = _names("S2a")
    _other_drive(monkeypatch)
    real, other = {"chmod": os.chmod, "utime": os.utime}, os.path.realpath(f"{_root()}/S2a/Other") + os.sep

    def move(name, code):
        def refused(path, *a, **kw):
            if isinstance(path, str) and os.path.realpath(path).startswith(other):
                raise OSError(code, os.strerror(code), path)
            return real[name](path, *a, **kw)
        with monkeypatch.context() as m:
            m.setattr(os, name, refused)
            return cl.post("/api/fs/move", json={"item_ids": [i], "folders": ["S2a/Here/Box"], "to": "S2a/Other"}).json()
    # a date is another matter, it may be all that tells when a photo was taken; and so is a disk that's failing
    for name, code in (("utime", errno.EPERM), ("chmod", errno.EIO)):
        r = move(name, code)
        assert r["moved"] == 0 and len(r["errors"]) == 2 and _names("S2a") == before
    assert move("chmod", errno.EPERM) == {"moved": 2, "errors": []}
    assert _names("S2a/Here") == [] and _names("S2a/Other") == ["Box", "Box/Sub", "Box/Sub/a.txt", "report.pdf"]
    assert [os.stat(f"{_root()}/S2a/Other/{f}").st_mtime for f in files] == [long_ago] * 2


def test_a_file_copied_to_another_drive_never_lands_on_one_that_took_its_name(monkeypatch):
    from onenas import organize
    _fresh()
    _file("S2a/Here/a.txt", b"mine")
    os.makedirs(f"{_root()}/S2a/Other")
    _other_drive(monkeypatch)
    real = organize._copy_data

    def slow_copy(src, dst):
        # while it's being copied, something else is saved under the name it was going to have
        open(f"{_root()}/S2a/Other/a.txt", "w").write("theirs")
        return real(src, dst)
    for can_link in (True, False):
        with monkeypatch.context() as m:
            m.setattr(organize, "_copy_data", slow_copy)
            if not can_link:                    # a drive where a file can't have a second name (exFAT)
                m.setattr(os, "link", lambda *a, **kw: (_ for _ in ()).throw(OSError(errno.EPERM, os.strerror(errno.EPERM))))
            try:
                _carry("S2a/Here/a.txt", "S2a/Other/a.txt")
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
            _carry("S2a/Here/a.txt", "S2a/Other/a.txt")
        assert _names("S2a/Other") == ["a.txt"] and _names("S2a/Here") == []
        _carry("S2a/Other/a.txt", "S2a/Here/a.txt")                                         # back, for the other way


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


# ---------------------------------------------------------------- Undo in History, into and out of the Trash
def _in_trash(cl):
    return {e["path"]: e for e in cl.get("/api/trash").json()["items"] if e["path"].startswith("_to_delete/S2a/")}


def _indexed(like):
    from onenas import db
    with db.connect() as c:
        return sorted(r["path"] for r in c.execute("SELECT path FROM items WHERE path LIKE %s", (like,)))


def _scan():
    """What the worker does when a scan was asked for."""
    from onenas import db, scanner
    with db.connect() as c:
        scanner.scan(c, "S2a")


def _move_from(cl, path):
    """The newest move in History from a place that hasn't been undone."""
    return next(m for m in cl.get("/api/moves").json() if m["from_path"] == path and not m["undone_at"])


def test_undo_brings_back_a_folder_that_was_moved_to_the_trash():
    from onenas import db
    cl = _fresh()
    _file("S2a/Box/a.txt"); _file("S2a/Box/Sub/b.txt"); _file("S2a/Boxes/c.txt")
    assert cl.post("/api/fs/trash", json={"folders": ["S2a/Box"]}).json() == {"trashed": 1, "errors": []}
    assert _indexed("S2a/%") == ["S2a/Boxes/c.txt"]
    with db.connect() as c:
        db.set_state(c, "scan_requested", "0")
    move = _move_from(cl, "S2a/Box")
    r = cl.post(f"/api/moves/{move['id']}/undo")
    assert r.status_code == 200 and r.json() == {"path": "S2a/Box"}                 # was: 409 "source no longer exists"
    assert _names("S2a/Box") == ["Sub", "Sub/b.txt", "a.txt"]
    assert _in_trash(cl) == {} and not os.path.exists(f"{_root()}/_to_delete/S2a")   # no empty folder left behind either
    assert next(m for m in cl.get("/api/moves").json() if m["id"] == move["id"])["undone_at"]
    with db.connect() as c:
        assert db.get_state(c, "scan_requested") == "1"                             # a scan lists its files again
    _scan()
    assert _indexed("S2a/%") == ["S2a/Box/Sub/b.txt", "S2a/Box/a.txt", "S2a/Boxes/c.txt"]
    r = cl.post(f"/api/moves/{move['id']}/undo")                                    # once
    assert r.status_code == 409 and r.json()["detail"] == "move not found or already undone"
    # a folder that isn't in the Trash any more (put back from the Trash page, emptied) is still said to be gone
    assert cl.post("/api/fs/trash", json={"folders": ["S2a/Boxes"]}).json()["trashed"] == 1
    shutil.move(f"{_root()}/_to_delete/S2a/Boxes", f"{_root()}/S2a/Elsewhere")
    r = cl.post(f"/api/moves/{_move_from(cl, 'S2a/Boxes')['id']}/undo")
    assert r.status_code == 409 and r.json()["detail"] == "source no longer exists: _to_delete/S2a/Boxes"
    # and nothing is put over a folder that took its place meanwhile
    assert cl.post("/api/fs/trash", json={"folders": ["S2a/Box"]}).json()["trashed"] == 1
    os.makedirs(f"{_root()}/S2a/Box")
    r = cl.post(f"/api/moves/{_move_from(cl, 'S2a/Box')['id']}/undo")
    assert r.status_code == 409 and r.json()["detail"] == "something already exists at the original location"
    assert _names("S2a/Box") == [] and _names("_to_delete/S2a/Box") == ["Sub", "Sub/b.txt", "a.txt"]


def test_undo_puts_a_folder_that_was_put_back_into_the_trash_again(monkeypatch):
    import json, time
    from onenas import config, db, files
    cl = _fresh()
    _file("S2a/B_x/a.txt"); _file("S2a/B_x/Sub/b.txt")
    _file("S2a/B_xes/c.txt"); _file("S2a/Box/d.txt")                                 # neighbours with names much like it
    assert cl.post("/api/fs/trash", json={"folders": ["S2a/B_x"]}).json()["trashed"] == 1
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/S2a/B_x"]}).json()["paths"] == ["S2a/B_x"]
    _scan()                                                                         # the scan the put-back asks for
    assert _indexed("S2a/%") == ["S2a/B_x/Sub/b.txt", "S2a/B_x/a.txt", "S2a/B_xes/c.txt", "S2a/Box/d.txt"]
    r = cl.post(f"/api/moves/{_move_from(cl, '_to_delete/S2a/B_x')['id']}/undo")
    assert r.status_code == 200 and r.json() == {"path": "_to_delete/S2a/B_x"}       # was: 409 "source no longer exists"
    # it's in the Trash as the one folder it was, and nothing of it is listed: not where it was, not inside the Trash
    assert not os.path.exists(f"{_root()}/S2a/B_x") and _names("_to_delete/S2a/B_x") == ["Sub", "Sub/b.txt", "a.txt"]
    assert [(e["from"], e["folder"], e["files"]) for e in _in_trash(cl).values()] == [("S2a/B_x", True, 2)]
    assert _indexed("%S2a/B\\_x/%") == [] and _indexed("S2a/%") == ["S2a/B_xes/c.txt", "S2a/Box/d.txt"]
    # it's emptied by the day it went in, not by the old days of the files in it
    assert config.TRASH_DAYS
    with monkeypatch.context() as m:
        m.setattr(files, "_when", lambda full: time.time() - (0 if full.endswith("B_x") else 400 * 86400))
        files.empty_old()
    assert _names("_to_delete/S2a/B_x") == ["Sub", "Sub/b.txt", "a.txt"]
    # and it can still be put back from there
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/S2a/B_x"]}).json()["paths"] == ["S2a/B_x"]
    assert _names("S2a/B_x") == ["Sub", "Sub/b.txt", "a.txt"]
    # locked since, it stays: OneNAS moves nothing in a locked folder, by this as little as from Browse
    with db.connect() as c:
        db.set_state(c, "locked_folders", json.dumps(["S2a/B_x"]))
    r = cl.post(f"/api/moves/{_move_from(cl, '_to_delete/S2a/B_x')['id']}/undo")
    assert r.status_code == 409 and r.json()["detail"] == "That's in a locked folder"
    assert _names("S2a/B_x") == ["Sub", "Sub/b.txt", "a.txt"] and _in_trash(cl) == {}


def test_undo_leaves_a_folder_alone_that_took_the_place_of_a_file():
    """What moved was a file. It was deleted outside OneNAS since, and somebody made a folder of that name."""
    cl = _fresh()
    i, j = _file("S2a/Docs/plan"), _file("S2a/Docs/notes")
    os.makedirs(f"{_root()}/S2a/Other")
    assert cl.post("/api/fs/move", json={"item_ids": [i], "to": "S2a/Other"}).json()["moved"] == 1
    assert cl.post("/api/fs/trash", json={"item_ids": [j]}).json()["trashed"] == 1
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/S2a/Docs/notes"]}).json()["paths"] == ["S2a/Docs/notes"]
    for was, now in (("S2a/Docs/plan", "S2a/Other/plan"), ("_to_delete/S2a/Docs/notes", "S2a/Docs/notes")):
        os.remove(f"{_root()}/{now}")
        _file(f"{now}/mine.txt")
        move = _move_from(cl, was)["id"]
        r = cl.post(f"/api/moves/{move}/undo")
        assert r.status_code == 409 and r.json()["detail"] == f"source no longer exists: {now}"
        assert _names(now) == ["mine.txt"] and _indexed(f"{now}/%") == [f"{now}/mine.txt"]
        assert not os.path.exists(f"{_root()}/{was}")
    # Nor when that folder has been in the Trash itself and was put back: only the move that put it back is its own
    assert cl.post("/api/fs/trash", json={"folders": ["S2a/Docs/notes"]}).json()["trashed"] == 1
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/S2a/Docs/notes"]}).json()["paths"] == ["S2a/Docs/notes"]
    r = cl.post(f"/api/moves/{move}/undo")
    assert r.status_code == 409 and r.json()["detail"] == "source no longer exists: S2a/Docs/notes"
    assert _names("S2a/Docs/notes") == ["mine.txt"]
    assert cl.post(f"/api/moves/{_move_from(cl, '_to_delete/S2a/Docs/notes')['id']}/undo").json() == {"path": "_to_delete/S2a/Docs/notes"}
    # and in the Trash, where the file had been too, the folder isn't taken for the file either
    trashed = next(m["id"] for m in cl.get("/api/moves").json() if m["item_id"] == j)
    r = cl.post(f"/api/moves/{trashed}/undo")
    assert r.status_code == 409 and r.json()["detail"] == "source no longer exists: _to_delete/S2a/Docs/notes"
    assert _names("_to_delete/S2a/Docs/notes") == ["mine.txt"] and not os.path.exists(f"{_root()}/S2a/Docs/notes")


def test_undo_moves_a_folder_between_drives_too(monkeypatch):
    """A folder on another drive is copied to the Trash and back, and a copy that stops half way loses nothing."""
    from onenas import storage
    cl = _fresh()
    body = b"0123456789" * 1000
    _file("S2a/Other/Box/a.bin", body); _file("S2a/Other/Box/Sub/b.bin", body)
    _other_drive(monkeypatch)
    assert cl.post("/api/fs/trash", json={"folders": ["S2a/Other/Box"]}).json() == {"trashed": 1, "errors": []}
    move = _move_from(cl, "S2a/Other/Box")["id"]
    # while that drive is unplugged the folder stays in the Trash, and isn't put where the drive will hide it
    with monkeypatch.context() as away:
        away.setattr(storage, "configured", lambda conn: [{"path": "/mnt/usb", "name": "S2a/Other"}])
        r = cl.post(f"/api/moves/{move}/undo")
        assert r.status_code == 409 and r.json()["detail"] == "The drive it was on isn't connected right now"
    assert _names("S2a/Other") == [] and _names("_to_delete/S2a/Other/Box") == ["Sub", "Sub/b.bin", "a.bin"]
    with monkeypatch.context() as full:
        _fills_up(full)
        r = cl.post(f"/api/moves/{move}/undo")
        assert r.status_code == 409 and "No space left" in r.json()["detail"]
    # all of it is still in the Trash, nothing is where it was going, and the move can still be undone
    assert _names("_to_delete/S2a/Other/Box") == ["Sub", "Sub/b.bin", "a.bin"]
    assert _names("S2a/Other") == []
    assert _move_from(cl, "S2a/Other/Box")["id"] == move
    assert cl.post(f"/api/moves/{move}/undo").json() == {"path": "S2a/Other/Box"}
    assert _names("S2a/Other/Box") == ["Sub", "Sub/b.bin", "a.bin"] and _in_trash(cl) == {}
    assert open(f"{_root()}/S2a/Other/Box/Sub/b.bin", "rb").read() == body


def test_a_file_brought_back_from_the_trash_by_undo_is_listed_at_once(monkeypatch):
    import json
    from onenas import config, db
    cl = _fresh()
    i = _file("S2a/Docs/letter.txt", b"dear")
    assert cl.post("/api/fs/trash", json={"item_ids": [i]}).json() == {"trashed": 1, "errors": []}
    assert _indexed("%letter.txt") == []
    assert cl.post(f"/api/moves/{_move_from(cl, 'S2a/Docs/letter.txt')['id']}/undo").json() == {"path": "S2a/Docs/letter.txt"}
    # no scan has run, and it's listed all the same
    assert _indexed("%letter.txt") == ["S2a/Docs/letter.txt"]
    assert not os.path.exists(f"{_root()}/_to_delete/S2a")                           # no empty folder left in the Trash
    with db.connect() as c:
        row = c.execute("SELECT id, name, ext, size FROM items WHERE path = 'S2a/Docs/letter.txt'").fetchone()
    assert (row["name"], row["ext"], row["size"]) == ("letter.txt", ".txt", 4)
    assert cl.get(f"/api/items/{row['id']}").json()["path"] == "S2a/Docs/letter.txt"

    # A file that goes back into a folder locked meanwhile isn't listed: OneNAS keeps nothing of what's in one.
    # Nor is one where scans don't look any more (a folder or a kind of name left out in Settings since).
    left_out = ["S2a/Private/id.txt", "S2a/Left/old.txt", "S2a/Docs/letter.draft"]
    ids = [_file(rel) for rel in left_out]
    assert cl.post("/api/fs/trash", json={"item_ids": ids}).json()["trashed"] == 3
    moves = [_move_from(cl, rel)["id"] for rel in left_out]                         # History doesn't name what was in a locked folder
    with db.connect() as c:
        db.set_state(c, "locked_folders", json.dumps(["S2a/Private"]))
    monkeypatch.setattr(config, "EXCLUDE_FOLDERS", ["S2a/Left"])
    monkeypatch.setattr(config, "EXCLUDE", [*config.EXCLUDE, "*.draft"])
    for rel, move in zip(left_out, moves):
        assert cl.post(f"/api/moves/{move}/undo").json() == {"path": rel}
        assert os.path.exists(f"{_root()}/{rel}") and _indexed(rel) == []

    # An ordinary move undone keeps the file's row, as before
    k = _file("S2a/Docs/note.txt")
    os.makedirs(f"{_root()}/S2a/Kept")
    assert cl.post("/api/fs/move", json={"item_ids": [k], "to": "S2a/Kept"}).json()["moved"] == 1
    assert cl.post(f"/api/moves/{_move_from(cl, 'S2a/Docs/note.txt')['id']}/undo").json() == {"path": "S2a/Docs/note.txt"}
    assert cl.get(f"/api/items/{k}").json()["path"] == "S2a/Docs/note.txt" and _indexed("%note.txt") == ["S2a/Docs/note.txt"]


def test_a_put_back_undone_doesnt_leave_the_file_listed_inside_the_trash():
    cl = _fresh()
    i = _file("S2a/Docs/letter.txt", b"dear")
    assert cl.post("/api/fs/trash", json={"item_ids": [i]}).json()["trashed"] == 1
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/S2a/Docs/letter.txt"]}).json()["paths"] == ["S2a/Docs/letter.txt"]
    _scan()                                                                         # the scan the put-back asks for
    assert _indexed("%letter.txt") == ["S2a/Docs/letter.txt"]
    r = cl.post(f"/api/moves/{_move_from(cl, '_to_delete/S2a/Docs/letter.txt')['id']}/undo")
    assert r.status_code == 200 and r.json() == {"path": "_to_delete/S2a/Docs/letter.txt"}
    assert _indexed("%letter.txt") == []                                            # was: _to_delete/S2a/Docs/letter.txt
    assert list(_in_trash(cl)) == ["_to_delete/S2a/Docs/letter.txt"]
