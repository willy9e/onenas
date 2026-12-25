"""Fixes to Review and to a file's own page: what an account may see and change by a number."""
import json
import os
import shutil

import pytest

from conftest import TEST_PASSWORD, client, reset_db

OTHER = "Another-Strong-Pass-88"


def _sweep():
    """What these tests put under the data folder (and the home folders and Trash other tests left there)."""
    from onenas import config
    for n in os.listdir(config.DATA_ROOT) if os.path.isdir(config.DATA_ROOT) else []:
        if n.startswith(("S3b", "Users", "_to_delete", "_originals", "@Recycle")):
            shutil.rmtree(os.path.join(config.DATA_ROOT, n), ignore_errors=True)
    shutil.rmtree(os.path.join(config.DATA_ROOT, ".onenas-versions", "S3b"), ignore_errors=True)


@pytest.fixture()
def cl():
    reset_db()
    _sweep()
    yield client(addons=())
    _sweep()


def _file(rel, body=b"x", **cols):
    from onenas import config, db
    full = os.path.join(config.DATA_ROOT, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    open(full, "wb").write(body)
    keys = ["path", "name", "ext", "status", "size", *cols]
    vals = [rel, os.path.basename(rel), os.path.splitext(rel)[1].lower(), "done", len(body), *cols.values()]
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(keys)}) VALUES ({', '.join(['%s'] * len(keys))}) "
                         "ON CONFLICT (path) DO UPDATE SET status='done' RETURNING id", vals).fetchone()["id"]


def _root():
    from onenas import config
    return config.DATA_ROOT


def _there(rel):
    return os.path.exists(os.path.join(_root(), rel))


def _account(cl, name, role="editor", **more):
    assert cl.post("/api/accounts", json={"name": name, "password": OTHER, "role": role, **more}).status_code == 200
    return next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == name)


def _signin(name):
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


def _suggest(item_id, to, frm=None, confidence=0.9, reason="test", **cols):
    """A suggestion that waits in Review (or, with a status, one that was decided)."""
    from onenas import db
    with db.connect() as c:
        frm = frm or c.execute("SELECT path FROM items WHERE id = %s", (item_id,)).fetchone()["path"]
        keys = ["item_id", "from_path", "to_path", "confidence", "reason", *cols]
        return c.execute(f"INSERT INTO suggestions ({', '.join(keys)}) VALUES ({', '.join(['%s'] * len(keys))}) RETURNING id",
                         (item_id, frm, to, confidence, reason, *cols.values())).fetchone()["id"]


def _rows(sql, *args):
    from onenas import db
    with db.connect() as c:
        return [dict(r) for r in c.execute(sql, args)]


# ---------------------------------------------------------------- a file's details, changed by its number
def _details(item_id):
    return _rows("SELECT title, category, tags, summary, locked, updated_at FROM items WHERE id = %s", item_id)[0]


def test_an_editor_cant_change_the_details_of_a_file_in_someone_elses_home(cl):
    _account(cl, "Mom"); _account(cl, "Dad")
    his = _file("Users/Dad/tax.pdf", category="Insurance", tags=["2026"])
    hers = _file("Users/Mom/list.txt")
    everyones = _file("S3b/plan.txt", tags=["old"])
    mom = _signin("Mom")
    was = _details(his)
    assert mom.patch(f"/api/items/{his}", json={"title": "mine now", "tags": ["x"], "category": "Work"}).status_code == 404
    assert _details(his) == was                                      # it said "not found", and had saved all of it
    # many at once: hers and everybody's are changed, his isn't, and the number says so
    r = mom.post("/api/items/bulk", json={"ids": [his, hers, everyones, 987654321], "add_tags": ["y"], "remove_tags": ["old"]})
    assert r.status_code == 200 and r.json() == {"updated": 2}, r.text
    assert _details(his) == was
    assert _details(hers)["tags"] == ["y"] and _details(everyones)["tags"] == ["y"]
    r = mom.post("/api/items/bulk", json={"ids": [his], "category": "Work"})
    assert r.status_code == 200 and r.json() == {"updated": 0}
    assert _details(his) == was
    # what she may see she changes as before, and the owner changes every file
    assert mom.patch(f"/api/items/{hers}", json={"title": "Shopping"}).json()["title"] == "Shopping"
    assert cl.patch(f"/api/items/{his}", json={"title": "Tax return"}).json()["title"] == "Tax return"
    assert cl.post("/api/items/bulk", json={"ids": [his, hers], "add_tags": ["z"], "category": "Insurance"}).json() == {"updated": 2}
    assert _details(his)["tags"] == ["2026", "z"] and _details(hers)["category"] == "Insurance"
    assert cl.patch("/api/items/987654321", json={"title": "x"}).status_code == 404


def test_an_account_that_hides_sensitive_pictures_cant_change_one_by_its_number(cl):
    kid_id = _account(cl, "Kid")
    assert cl.put(f"/api/accounts/{kid_id}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    night, day = _file("S3b/Shots/night.jpg", sensitive=True, tags=["trip"]), _file("S3b/Shots/day.jpg")
    kid = _signin("Kid")
    was = _details(night)
    assert kid.patch(f"/api/items/{night}", json={"title": "Party"}).status_code == 404
    assert _details(night) == was
    assert kid.post("/api/items/bulk", json={"ids": [night, day], "add_tags": ["y"], "category": "Personal"}).json() == {"updated": 1}
    assert _details(night) == was and _details(day)["tags"] == ["y"]
    assert cl.patch(f"/api/items/{night}", json={"title": "Party"}).json()["title"] == "Party"


def test_a_category_that_isnt_one_stops_a_bulk_change_before_it_begins(cl):
    """The tags were saved already when the category was refused."""
    i = _file("S3b/a.txt", tags=["old"])
    was = _details(i)
    r = cl.post("/api/items/bulk", json={"ids": [i], "add_tags": ["new"], "category": "Nonsense"})
    assert r.status_code == 400 and r.json()["detail"] == "unknown category"
    assert _details(i) == was


def test_who_is_in_a_private_photo_cant_be_changed_by_the_faces_number(cl):
    from onenas import db
    kid_id = _account(cl, "Kid"); _account(cl, "Dad")
    assert cl.put(f"/api/accounts/{kid_id}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    faces = []
    with db.connect() as c:
        for i in (_file("Users/Dad/birthday.jpg"), _file("S3b/Shots/night.jpg", sensitive=True), _file("S3b/Shots/day.jpg")):
            faces.append(c.execute("INSERT INTO faces (item_id, box, score, embedding) VALUES (%s, %s, 0.9, %s::vector) RETURNING id",
                                   (i, [0.2, 0.2, 0.3, 0.3], str([0.1] * 128))).fetchone()["id"])
    kid = _signin("Kid")
    of = lambda f: _rows("SELECT p.name, f.rejected FROM faces f LEFT JOIN people p ON p.id = f.person_id WHERE f.id = %s", f)[0]
    for f in faces[:2]:
        assert kid.post(f"/api/faces/{f}", json={"name": "Nobody"}).status_code == 404
        assert kid.post(f"/api/faces/{f}", json={"rejected": True}).status_code == 404
        assert of(f) == {"name": None, "rejected": False}
    assert kid.post(f"/api/faces/{faces[2]}", json={"name": "Anna"}).status_code == 200
    assert cl.post(f"/api/faces/{faces[0]}", json={"name": "Anna"}).status_code == 200
    assert of(faces[0]) == of(faces[2]) == {"name": "Anna", "rejected": False}


# ---------------------------------------------------------------- approving with another destination
def _folder(rel):
    os.makedirs(os.path.join(_root(), rel), exist_ok=True)


def test_a_file_isnt_approved_into_a_place_a_move_in_browse_refuses(cl):
    _account(cl, "Ed"); _account(cl, "Flo")
    _file("Users/Flo/diary.txt"); _folder("S3b/Vault")
    assert cl.post("/api/locked", json={"path": "S3b/Vault"}).status_code == 200
    i = _file("S3b/In/bill.pdf")
    sid = _suggest(i, "S3b/Bills/bill.pdf")
    ed = _signin("Ed")
    for who, to, status, words in ((ed, "S3b/Vault/bill.pdf", 400, "That's in a locked folder"),
                                   (ed, "S3b/Vault", 400, "That's in a locked folder"),
                                   (cl, "S3b/Vault/bill.pdf", 400, "That's in a locked folder"),        # as in Browse, the owner neither
                                   (ed, "Users/Flo/bill.pdf", 404, "not found"),
                                   (ed, "Users/Flo", 404, "not found"),
                                   (ed, "Users", 404, "not found"),              # right in the folder of private folders: nobody's, and hidden from all but the owner
                                   (ed, "_to_delete/bill.pdf", 400, "Use the Trash page for things in the Trash"),
                                   (ed, "../bill.pdf", 400, "That isn't a place inside OneNAS"),
                                   (ed, "S3b/Family.photoslibrary/bill.pdf", 400, "That's part of an app library"),
                                   (ed, "S3b/Bills/.onenas-bill", 400, "Names can't be empty or use"),
                                   (ed, "S3b/Bills/what?.pdf", 400, "Names can't be empty or use"),
                                   (ed, "S3b/Bills/" + "x" * 250, 400, "That name is too long")):
        r = who.post(f"/api/suggestions/{sid}/approve", json={"to_path": to})
        assert (r.status_code, r.json().get("detail", "")[:len(words)]) == (status, words), (to, r.text)
        assert _there("S3b/In/bill.pdf") and _rows("SELECT path FROM items WHERE id = %s", i) == [{"path": "S3b/In/bill.pdf"}]
        assert _rows("SELECT status, to_path FROM suggestions") == [{"status": "pending", "to_path": "S3b/Bills/bill.pdf"}]
    assert os.listdir(os.path.join(_root(), "S3b/Vault")) == [] and os.listdir(os.path.join(_root(), "Users/Flo")) == ["diary.txt"]

    # the same when a suggestion itself points into a locked folder: one by one, as both apps send it, and many at once
    j = _file("S3b/In/passport.pdf")
    into = _suggest(j, "S3b/Vault/passport.pdf")
    for body in ({}, {"to_path": "S3b/Vault/passport.pdf"}):
        r = cl.post(f"/api/suggestions/{into}/approve", json=body)
        assert r.status_code == 400 and r.json()["detail"] == "That's in a locked folder"
    r = cl.post("/api/suggestions/bulk", json={"action": "approve", "ids": [into, sid]}).json()
    assert r == {"done": [sid], "failed": [{"id": into, "error": "That's in a locked folder"}]}
    assert _there("S3b/In/passport.pdf") and _there("S3b/Bills/bill.pdf")
    # one that was decided already says just that, whatever place is sent with it (the iPhone app goes by these words)
    for to in ("S3b/Bills/bill.pdf", "S3b/Vault/bill.pdf", None):
        r = ed.post(f"/api/suggestions/{sid}/approve", json={"to_path": to})
        assert r.status_code == 409 and r.json()["detail"] == "suggestion not pending"
    assert ed.post("/api/suggestions/987654321/approve", json={"to_path": "x"}).json()["detail"] == "suggestion not pending"


def test_a_file_approved_under_a_changed_place_keeps_its_ending(cl):
    _folder("S3b/Utilities/2026")
    for typed, final in (("S3b/Bills/January", "S3b/Bills/January.pdf"),
                         ("S3b/Bills/February.txt", "S3b/Bills/February.txt.pdf"),          # nothing typed is cut off
                         ("S3b/Bills/March.PDF", "S3b/Bills/March.PDF"),
                         ("  S3b/Bills/April.pdf ", "S3b/Bills/April.pdf"),
                         # a folder, picked from the list under the box or ended with a slash: into it, under the name suggested
                         ("S3b/Utilities", "S3b/Utilities/Duke bill.pdf"),
                         ("S3b/Utilities/2026/", "S3b/Utilities/2026/Duke bill.pdf"),
                         ("S3b/New/2027/", "S3b/New/2027/Duke bill.pdf"),
                         ("   ", "S3b/Suggested/Duke bill.pdf"),                              # emptied: where it was suggested
                         ("S3b/Suggested/Duke bill.pdf", "S3b/Suggested/Duke bill (2).pdf")):  # the name is taken by now
        i = _file("S3b/In/scan 1.pdf")
        sid = _suggest(i, "S3b/Suggested/Duke bill.pdf")
        r = cl.post(f"/api/suggestions/{sid}/approve", json={"to_path": typed})
        assert r.status_code == 200 and r.json() == {"to_path": final}, (typed, r.text)
        assert _there(final) and _rows("SELECT path, ext, kind FROM items WHERE id = %s", i) == [{"path": final, "ext": ".pdf", "kind": "pdf"}]
    # a name the suggestion itself has isn't questioned when only the folder is changed
    i = _file("S3b/In/scan 2.pdf")
    sid = _suggest(i, "S3b/Suggested/Paid? Duke.pdf")
    assert cl.post(f"/api/suggestions/{sid}/approve", json={"to_path": "S3b/Bills/Paid? Duke.pdf"}).json() == {"to_path": "S3b/Bills/Paid? Duke.pdf"}
    # nor is the one the file has now
    i = _file("S3b/In/Why? 3.pdf")
    sid = _suggest(i, "S3b/Suggested/Duke.pdf")
    assert cl.post(f"/api/suggestions/{sid}/approve", json={"to_path": "S3b/Bills/Why? 3.pdf"}).json() == {"to_path": "S3b/Bills/Why? 3.pdf"}
    # and a file without an ending gets the one it's given
    i = _file("S3b/In/letter")
    sid = _suggest(i, "S3b/Letters/letter")
    assert cl.post(f"/api/suggestions/{sid}/approve", json={"to_path": "S3b/Letters/letter.md"}).json() == {"to_path": "S3b/Letters/letter.md"}


# ---------------------------------------------------------------- Review and History, for an account that may not see everything
def _review_of_two(cl):
    """Mom and Dad, and five files that wait in Review. Mom may know of one of them: S3b/In/a.pdf."""
    _account(cl, "Mom"); _account(cl, "Dad")
    _folder("S3b/Vault")
    assert cl.post("/api/locked", json={"path": "S3b/Vault"}).status_code == 200
    sids = {}
    for name, now, frm, to, sure in (("a", "S3b/In/a.pdf", None, "S3b/Bills/a.pdf", 0.8),
                                     ("his", "Users/Dad/Inbox/lab result.pdf", None, "S3b/Bills/lab result.pdf", 0.95),
                                     ("to him", "S3b/In/b.pdf", None, "Users/Dad/Divorce/b.pdf", 0.94),
                                     ("his by now", "Users/Dad/c.pdf", "S3b/In/c.pdf", "S3b/Bills/c.pdf", 0.93),
                                     ("vault", "S3b/In/d.pdf", None, "S3b/Vault/d.pdf", 0.92)):
        i = _file(now, correspondent="Dr. Secret", text_content="a letter from Dr. Secret", summary="about " + name, category="Medical")
        sids[name] = _suggest(i, to, frm, sure)
    return sids


def _still_waiting():
    return {r["id"] for r in _rows("SELECT id FROM suggestions WHERE status = 'pending'")}


def test_review_lists_and_moves_only_what_the_account_may_see(cl):
    sids = _review_of_two(cl)
    a = sids["a"]
    hidden = [s for n, s in sids.items() if n != "a"]
    mom = _signin("Mom")
    assert [s["id"] for s in mom.get("/api/suggestions").json()] == [a]
    # the ones above it in the list, which she isn't shown, don't use up the room either
    assert [s["id"] for s in mom.get("/api/suggestions?limit=1").json()] == [a]
    assert [s["id"] for s in mom.get("/api/suggestions?limit=1&min_conf=0.5&kind=document").json()] == [a]
    for by, key in (("to", "S3b/Bills"), ("from", "S3b/In"), ("category", "Medical")):
        g = mom.get(f"/api/suggestions/groups?by={by}").json()
        assert g["total"] == g["matching"] == 1 and [(x["key"], x["n"], x["examples"]) for x in g["groups"]] == [(key, 1, ["a.pdf"])], g
    assert mom.get(f"/api/suggestions?by=to&key=Users/Dad/Divorce").json() == []

    # by number: to her those suggestions aren't there, and she's told what she'd be told of a number that never was
    for sid in hidden:
        for what in ("approve", "reject", "undo"):
            r, never = mom.post(f"/api/suggestions/{sid}/{what}"), mom.post(f"/api/suggestions/987654321/{what}")
            assert r.status_code == never.status_code == 409 and r.json() == never.json(), r.text
        r, never = mom.get(f"/api/suggestions/{sid}/rule?folder=S3b/Bills"), mom.get("/api/suggestions/987654321/rule?folder=S3b/Bills")
        assert r.status_code == never.status_code == 404 and r.json() == never.json(), r.text
    for action in ("approve", "reject"):
        r = mom.post("/api/suggestions/bulk", json={"action": action, "ids": hidden}).json()
        assert r["done"] == [] and [f["id"] for f in r["failed"]] == hidden and {f["error"] for f in r["failed"]} == {"suggestion not pending"}
    # a rule for the sender of hers would send one more file there, as far as she may know; the owner is told of all it
    # would take along: not the two in Dad's private folder, which a rule leaves in there
    assert mom.get(f"/api/suggestions/{a}/rule?folder=S3b/Bills").json()["waiting"] == 0
    assert cl.get(f"/api/suggestions/{a}/rule?folder=S3b/Bills").json()["waiting"] == 2
    assert _still_waiting() == set(sids.values())

    # "Approve all" took the files out of Dad's private folder
    assert mom.post("/api/suggestions/bulk", json={"action": "reject", "group": {"by": "to", "key": "Users/Dad/Divorce"}}).json() == {"done": [], "failed": []}
    assert mom.post("/api/suggestions/bulk", json={"action": "approve", "group": {"all": True}}).json() == {"done": [a], "failed": []}
    assert _there("Users/Dad/Inbox/lab result.pdf") and _there("Users/Dad/c.pdf") and _there("S3b/In/b.pdf") and _there("S3b/In/d.pdf")
    assert _still_waiting() == set(hidden)

    # the owner has them all, and Dad his own and what everybody has
    assert [s["id"] for s in cl.get("/api/suggestions").json()] == hidden and cl.get("/api/suggestions/groups").json()["total"] == 4
    assert [s["id"] for s in _signin("Dad").get("/api/suggestions").json()] == [s for s in hidden if s != sids["vault"]]


def test_history_shows_and_takes_back_only_what_the_account_may_see(cl):
    sids = _review_of_two(cl)
    mom = _signin("Mom")
    assert mom.post(f"/api/suggestions/{sids['a']}/approve").status_code == 200
    # the owner files the two of Dad's folder: one comes out of it, one goes in
    for name in ("his", "to him"):
        assert cl.post(f"/api/suggestions/{sids[name]}/approve").status_code == 200
    assert cl.post(f"/api/suggestions/{sids['vault']}/reject").status_code == 200
    theirs = [sids["his"], sids["to him"]]
    h = mom.get("/api/suggestions/history").json()
    assert [r["id"] for r in h["rows"]] == [sids["a"]] and h["counts"] == {"approved": 1} and h["total"] == 1, h
    assert mom.get("/api/suggestions/history?q=Divorce").json()["total"] == 0
    assert mom.get("/api/suggestions/history?status=rejected").json()["rows"] == []           # it names the locked folder
    assert cl.get("/api/suggestions/history").json()["counts"] == {"approved": 3}              # nor does it to the owner, until it's opened
    assert cl.post("/api/locked/open", json={"password": TEST_PASSWORD}).status_code == 200
    h = cl.get("/api/suggestions/history").json()
    assert h["counts"] == {"approved": 3, "rejected": 1} and h["total"] == 4 and len(h["rows"]) == 4

    everything = cl.get("/api/moves").json()
    assert len(everything) == 3
    moves = mom.get("/api/moves").json()
    assert [(m["from_path"], m["to_path"]) for m in moves] == [("S3b/In/a.pdf", "S3b/Bills/a.pdf")]
    assert mom.get("/api/moves?limit=1").json() == moves                     # newer ones she isn't shown don't use up the room

    # taking back by number, by a list of numbers or by what's shown leaves the others' files where they are
    never = mom.post("/api/moves/987654321/undo")
    for m in everything:
        if m["suggestion_id"] in theirs:
            r = mom.post(f"/api/moves/{m['id']}/undo")
            assert r.status_code == never.status_code == 409 and r.json() == never.json(), r.text
    for sid in theirs:
        assert mom.post(f"/api/suggestions/{sid}/undo").json() == mom.post("/api/suggestions/987654321/undo").json()
    r = mom.post("/api/suggestions/undo", json={"ids": [*theirs, sids["a"]]}).json()
    assert (r["done"], r["moved_back"], r["skipped"]) == (1, 1, 0) and _there("S3b/In/a.pdf")
    assert mom.post("/api/suggestions/undo", json={"filter": {"status": "", "q": ""}}).json()["done"] == 0
    assert _there("S3b/Bills/lab result.pdf") and _there("Users/Dad/Divorce/b.pdf")
    # the owner takes everything back
    assert cl.post("/api/suggestions/undo", json={"filter": {"status": "approved", "q": ""}}).json()["moved_back"] == 2
    assert _there("Users/Dad/Inbox/lab result.pdf") and _there("S3b/In/b.pdf")


def test_a_file_in_a_locked_folder_isnt_named_or_taken_out_by_history(cl):
    """Moved there first, and the folder locked after: History went on naming it to every account, and Undo took it out."""
    _account(cl, "Ed")
    i = _file("S3b/In/passport.pdf")
    sid = _suggest(i, "S3b/Private/passport.pdf")
    ed = _signin("Ed")
    assert ed.post(f"/api/suggestions/{sid}/approve").status_code == 200
    move = ed.get("/api/moves").json()[0]
    assert cl.post("/api/locked", json={"path": "S3b/Private"}).status_code == 200
    assert ed.get("/api/moves").json() == [] and ed.get("/api/suggestions/history").json()["rows"] == []
    r = ed.post(f"/api/moves/{move['id']}/undo")
    assert r.status_code == 409 and _there("S3b/Private/passport.pdf"), r.text
    assert cl.get("/api/moves").json() == [] and cl.post("/api/locked/open", json={"password": TEST_PASSWORD}).status_code == 200
    assert [m["id"] for m in cl.get("/api/moves").json()] == [move["id"]]                      # the owner is told, once it's open


def test_a_files_page_names_no_private_folder_it_might_go_to(cl):
    sids = _review_of_two(cl)
    ids = {r["id"]: r["item_id"] for r in _rows("SELECT id, item_id FROM suggestions")}
    mom = _signin("Mom")
    assert mom.get(f"/api/items/{ids[sids['a']]}").json()["suggestion"] == {"id": sids["a"], "to_path": "S3b/Bills/a.pdf"}
    for name in ("to him", "vault"):
        assert mom.get(f"/api/items/{ids[sids[name]]}").json()["suggestion"] is None
        assert cl.get(f"/api/items/{ids[sids[name]]}").json()["suggestion"]["id"] == sids[name]


def test_a_files_page_names_no_private_folder_it_came_from(cl):
    """A scan that was made searchable in Dad's folder, and filed for everybody since: its original is kept under the
    place the file had then, and the page told everybody that place."""
    _account(cl, "Mom"); _account(cl, "Dad")
    mom, dad, ids = _signin("Mom"), _signin("Dad"), []
    for was in ("Users/Dad/Divorce/scan.pdf", "S3b/In/letter.pdf"):
        ids.append(_file("S3b/Bills/" + os.path.basename(was), ocr_state="done"))
        _rows("INSERT INTO conversions (item_id, path, original) VALUES (%s, %s, %s) RETURNING id", ids[-1], was, "_originals/" + was)
    his, everyones = ids
    for r in (mom.get(f"/api/items/{his}"), mom.patch(f"/api/items/{his}", json={"title": "Results"})):
        assert r.status_code == 200 and r.json()["conversion"] is None and "Dad" not in r.text, r.text
    assert mom.get(f"/api/items/{everyones}").json()["conversion"]["original"] == "_originals/S3b/In/letter.pdf"
    for who in (dad, cl):
        assert who.get(f"/api/items/{his}").json()["conversion"]["original"] == "_originals/Users/Dad/Divorce/scan.pdf"


# ---------------------------------------------------------------- the tools that tidy up, and the folder all private folders are in
def test_tidying_up_leaves_other_peoples_private_files_alone(cl):
    _account(cl, "Mom"); _account(cl, "Dad")
    his = _file("Users/Dad/scan.pdf", b"same", hash="h1", title="His lease", correspondent="Dr. Secret")
    hers = _file("S3b/scan.pdf", b"same", hash="h1", title="Lease")
    mom = _signin("Mom")
    # Tidy names: the preview told where a file is and, with the right pattern, all that OneNAS had read in it
    r = mom.post("/api/rename/preview", json={"ids": [his, hers], "pattern": "{title} {from}"}).json()
    assert [(x["id"], x["from"], x["to"]) for x in r["rows"]] == [(hers, "S3b/scan.pdf", "S3b/Lease.pdf")] and r["changes"] == 1
    r = mom.post("/api/rename/apply", json={"ids": [his, hers], "pattern": "{title}"}).json()
    assert r["done"] == 1 and r["skipped"] == [] and _there("Users/Dad/scan.pdf") and _there("S3b/Lease.pdf")
    # the owner renames both: she can take back the one she sees
    batch = cl.post("/api/rename/apply", json={"ids": [his, hers], "pattern": "{title} 2"}).json()["batch"]
    assert _there("Users/Dad/His lease 2.pdf") and _there("S3b/Lease 2.pdf")
    assert mom.post(f"/api/moves/batch/{batch}/undo").json() == {"done": 1, "skipped": []}
    assert _there("Users/Dad/His lease 2.pdf") and _there("S3b/Lease.pdf")
    assert mom.post(f"/api/moves/batch/{batch}/undo").json() == {"done": 0, "skipped": []}
    assert cl.post(f"/api/moves/batch/{batch}/undo").json() == {"done": 1, "skipped": []} and _there("Users/Dad/scan.pdf")

    # Duplicates: the same answers as for a file that's no copy, and for one that isn't there
    r = mom.post("/api/duplicates/resolve", json={"keep_id": hers, "remove_ids": [his]})
    assert r.json() == {"moved": [], "failed": [{"id": his, "error": "not a copy of the kept file"}]} and _there("Users/Dad/scan.pdf")
    r, never = (mom.post("/api/duplicates/resolve", json={"keep_id": k, "remove_ids": [hers]}) for k in (his, 987654321))
    assert r.status_code == never.status_code == 404 and r.json() == never.json() and _there("S3b/Lease.pdf")
    # Similar photos
    pic, his_pic = _file("S3b/a.jpg", b"jpg"), _file("Users/Dad/b.jpg", b"jpg")
    assert mom.post("/api/similar/keep", json={"keep": pic, "remove": [his_pic]}).json() == {"trashed": 0, "failed": [], "gone": 1}
    assert _there("Users/Dad/b.jpg")

    # the number beside Review in the menu is of what she'll find there
    _suggest(hers, "S3b/Bills/lease.pdf"); _suggest(his, "S3b/Bills/his lease.pdf"); _suggest(pic, "Users/Dad/a.jpg")
    assert mom.get("/api/stats").json()["pending"] == len(mom.get("/api/suggestions").json()) == 1
    assert cl.get("/api/stats").json()["pending"] == 3
    # the owner goes on doing all of it
    assert cl.post("/api/duplicates/resolve", json={"keep_id": hers, "remove_ids": [his]}).json()["failed"] == []
    assert cl.post("/api/similar/keep", json={"keep": pic, "remove": [his_pic]}).json()["trashed"] == 1


def test_an_account_that_hides_sensitive_pictures_cant_tidy_them_by_their_numbers(cl):
    kid_id = _account(cl, "Kid")
    assert cl.put(f"/api/accounts/{kid_id}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    beach = _file("S3b/beach.jpg", b"same", hash="h1", sensitive=True)
    copy = _file("S3b/copy.jpg", b"same", hash="h1")
    kid = _signin("Kid")
    assert kid.post("/api/rename/preview", json={"ids": [beach], "pattern": "{name} x"}).json()["rows"] == []
    assert kid.post("/api/rename/apply", json={"ids": [beach], "pattern": "{name} x"}).json()["done"] == 0
    r = kid.post("/api/duplicates/resolve", json={"keep_id": copy, "remove_ids": [beach]}).json()
    assert r["moved"] == [] and [f["id"] for f in r["failed"]] == [beach]
    assert kid.post("/api/similar/keep", json={"keep": copy, "remove": [beach]}).json()["trashed"] == 0
    assert _there("S3b/beach.jpg")


def test_undoing_an_ask_change_leaves_other_peoples_private_files_as_they_are(cl):
    _account(cl, "Mom"); _account(cl, "Dad")
    his, hers = _file("Users/Dad/lease.pdf", title="Zebra lease"), _file("S3b/lease.pdf", title="Zebra lease")
    mom = _signin("Mom")
    tagged = cl.post("/api/ask/apply", json={"text": "tag zebra lease as paid", "ids": [his, hers]}).json()
    assert tagged["done"] == 2, tagged
    assert mom.post(f"/api/ask/actions/{tagged['action_id']}/undo").json() == {"undone": 1, "skipped": []}
    assert _details(his)["tags"] == ["paid"] and _details(hers)["tags"] == []
    # the rest of it can still be taken back, by who may see it
    assert cl.post(f"/api/ask/actions/{tagged['action_id']}/undo").json() == {"undone": 1, "skipped": []} and _details(his)["tags"] == []
    assert cl.post(f"/api/ask/actions/{tagged['action_id']}/undo").status_code == 404

    _folder("S3b/Leases")
    moved = cl.post("/api/ask/apply", json={"text": "move zebra lease to S3b/Leases", "ids": [his, hers]}).json()
    assert moved["done"] == 2, moved
    was = _rows("SELECT id, path FROM items ORDER BY id")
    r = mom.post(f"/api/ask/actions/{moved['action_id']}/undo").json()
    assert r == {"undone": 1, "skipped": []} and _there("S3b/lease.pdf") and not _there("Users/Dad/lease.pdf"), (r, was)
    assert cl.post(f"/api/ask/actions/{moved['action_id']}/undo").json() == {"undone": 1, "skipped": []} and _there("Users/Dad/lease.pdf")


def test_only_the_owner_shares_or_moves_the_folder_all_private_folders_are_in(cl):
    """Every account may open Users, to get to its own folder, and could rename, move, delete and share it with
    everybody's folders in it: renamed or moved, nothing in them was private any more."""
    mom_id = _account(cl, "Mom"); _account(cl, "Dad"); _account(cl, "Kid", "viewer")
    diary = _file("Users/Dad/diary.txt")
    _folder("S3b/In")
    mom, kid = _signin("Mom"), _signin("Kid")
    why = "Everybody's private folders are in Users, so only the owner can do that"
    r = mom.post("/api/fs/rename", json={"path": "Users", "name": "S3b people"})
    assert r.status_code == 400 and r.json()["detail"] == why, r.text
    assert mom.post("/api/fs/move", json={"folders": ["Users"], "to": "S3b/In"}).json() == {"moved": 0, "errors": [f"Users: {why}"]}
    assert mom.post("/api/fs/trash", json={"folders": ["Users/"]}).json() == {"trashed": 0, "errors": [f"Users/: {why}"]}
    assert _there("Users/Dad/diary.txt")
    # a link opens it for anybody who has the link, and even an account that may only look could share it with others
    r = mom.post("/api/shares", json={"path": "Users"})
    assert r.status_code == 400 and r.json()["detail"] == why
    r = kid.post("/api/shared/folders", json={"path": "Users", "users": [mom_id]})
    assert r.status_code == 400 and r.json()["detail"] == why
    assert mom.get(f"/api/items/{diary}").status_code == 404
    # the files right in it aren't theirs to see either
    assert mom.post("/api/duplicates/folders/resolve", json={"keep": "S3b", "remove": "Users"}).status_code == 404
    # someone else's folder stays one that isn't there, and what's in her own is hers as before
    assert mom.post("/api/shares", json={"path": "Users/Dad"}).status_code == 404
    _file("Users/Mom/Recipes/soup.txt")
    assert mom.post("/api/shares", json={"path": "Users/Mom/Recipes"}).status_code == 200
    assert mom.post("/api/shared/folders", json={"path": "Users/Mom/Recipes", "users": [mom_id]}).status_code == 200
    assert mom.post("/api/fs/rename", json={"path": "Users/Mom/Recipes", "name": "Cooking"}).json() == {"path": "Users/Mom/Cooking"}
    assert mom.post("/api/fs/trash", json={"folders": ["Users/Mom/Cooking"]}).json()["trashed"] == 1
    # the owner may
    assert cl.post("/api/shares", json={"path": "Users"}).status_code == 200
    assert cl.post("/api/shared/folders", json={"path": "Users", "users": [mom_id]}).json()["shared_with"] == [mom_id]
    assert _signin("Mom").get(f"/api/items/{diary}").status_code == 200


def test_the_private_folders_may_be_in_a_folder_of_a_folder(cl, monkeypatch):
    from onenas import config
    monkeypatch.setattr(config, "HOMES_FOLDER", "S3b/Private")
    _account(cl, "Mom"); _account(cl, "Dad")
    _file("S3b/Private/Dad/diary.txt")
    i = _file("S3b other/a.pdf")
    mom = _signin("Mom")
    for path in ("S3b/Private", "S3b"):
        r = mom.post("/api/fs/rename", json={"path": path, "name": "S3b people"})
        assert r.status_code == 400 and r.json()["detail"] == f"Everybody's private folders are in {path}, so only the owner can do that"
    assert mom.post("/api/fs/move", json={"item_ids": [i], "to": "S3b"}).json() == {"moved": 1, "errors": []}      # into it is another matter
    assert mom.post("/api/fs/rename", json={"path": "S3b other", "name": "S3b more"}).status_code == 200
    assert _there("S3b/a.pdf") and _there("S3b/Private/Dad/diary.txt")


def test_folders_no_page_shows_arent_there_for_other_accounts(cl):
    """The originals of scans are kept in _originals under the path they had, earlier versions in .onenas-versions, and
    a NAS has a recycle bin. An editor could rename these or move a folder out: with the next scan, what's from other
    people's private folders was open to everybody."""
    mom_id = _account(cl, "Mom"); _account(cl, "Dad")
    mom = _signin("Mom")
    _folder("S3b/In")
    kept = ["_originals/Users/Dad/Divorce/scan.pdf", ".onenas-versions/S3b/ab12.pdf", "@Recycle/Users/Dad/diary.txt", "_to_delete/Users/Dad/Divorce/note.txt"]
    for rel in kept:                                                    # on the disk only: scans leave them out
        _folder(os.path.dirname(rel))
        open(os.path.join(_root(), rel), "wb").close()
    for path in ("_originals", "_originals/Users/Dad/Divorce", ".onenas-versions", ".onenas-versions/S3b", "@Recycle/Users/Dad"):
        r = mom.post("/api/fs/rename", json={"path": path, "name": "S3b mine"})
        assert r.status_code == 404 and r.json()["detail"] == "not found", (path, r.text)
        assert mom.post("/api/fs/move", json={"folders": [path], "to": "S3b/In"}).json() == {"moved": 0, "errors": [f"{path}: not found"]}
        assert mom.post("/api/fs/trash", json={"folders": [path]}).json() == {"trashed": 0, "errors": [f"{path}: not found"]}
        assert mom.post("/api/shares", json={"path": path}).status_code == 404
        assert mom.post("/api/shared/folders", json={"path": path, "users": [mom_id]}).status_code == 404
    # Browse doesn't tell what the folders in them are called either, nor those in the Trash
    for path in ("_originals/Users/Dad", ".onenas-versions", "@Recycle/Users/Dad", "_to_delete/Users/Dad"):
        r = mom.get("/api/browse", params={"path": path})
        assert r.status_code == 404 and "Divorce" not in r.text, (path, r.text)
    assert all(_there(rel) for rel in kept)
    # the owner sees them as before. Nothing is renamed inside them, for the owner either: an original is found by its path
    assert [f["name"] for f in cl.get("/api/browse", params={"path": "_originals/Users/Dad"}).json()["folders"]] == ["Divorce"]
    r = cl.post("/api/fs/rename", json={"path": "_originals/Users/Dad/Divorce", "name": "Papers"})
    assert r.status_code == 400 and r.json()["detail"] == "OneNAS keeps that folder for itself", r.text
    assert all(_there(rel) for rel in kept)


def test_the_main_folder_met_again_in_a_volume_is_no_way_to_private_folders(cl, monkeypatch):
    """A volume that's added can have the main folder inside it (on a UGREEN /home is in /volume2). Browse leaves it out
    there, but by that path an editor could move everybody's private folders, and see what the folders in them are called."""
    from onenas import db, storage
    _account(cl, "Mom"); _account(cl, "Dad")
    mom, again = _signin("Mom"), "S3b Volume/@home/me"
    for rel in ("S3b/In", f"{again}/Users/Dad/Divorce", "S3b Volume/@kvm/vm1", "S3b Volume/Films"):
        _folder(rel)
    monkeypatch.setattr(storage, "configured", lambda conn: [{"path": "/volume9", "name": "S3b Volume"}])
    with db.connect() as c:
        db.set_state(c, "main_twice", json.dumps([again]))              # what the last scan found
    for path in (again, f"{again}/Users/Dad", f"{again}/Users/Dad/Divorce", "S3b Volume/@kvm/vm1"):
        assert mom.post("/api/fs/rename", json={"path": path, "name": "Mine"}).status_code == 404, path
        assert mom.post("/api/fs/move", json={"folders": [path], "to": "S3b/In"}).json() == {"moved": 0, "errors": [f"{path}: not found"]}
        assert mom.post("/api/fs/trash", json={"folders": [path]}).json() == {"trashed": 0, "errors": [f"{path}: not found"]}
        r = mom.get("/api/browse", params={"path": path})
        assert r.status_code == 404 and "Divorce" not in r.text, (path, r.text)
        assert _there(path)
    # the rest of the volume is there for her as before
    assert mom.post("/api/fs/rename", json={"path": "S3b Volume/Films", "name": "Movies"}).json() == {"path": "S3b Volume/Movies"}
    assert [f["name"] for f in mom.get("/api/browse", params={"path": "S3b Volume"}).json()["folders"]] == ["@home", "Movies"]
    # an account that's kept to the volume isn't told more than she is
    _account(cl, "Kid", folders=["S3b Volume"])
    kid = _signin("Kid")
    _folder("S3b Volume/@Recycle/Users/Dad/Old")
    for path in (again, f"{again}/Users/Dad", "S3b Volume/@kvm", "S3b Volume/@Recycle/Users/Dad"):
        r = kid.get("/api/browse", params={"path": path})
        assert r.status_code == 404, (path, r.text)
    assert [f["name"] for f in kid.get("/api/browse", params={"path": "S3b Volume"}).json()["folders"]] == ["@home", "Movies"]
    assert [f["name"] for f in kid.get("/api/browse").json()["folders"]] == ["S3b Volume", "Users"]


def test_a_private_or_locked_folder_written_with_other_capitals_is_the_same_one(cl):
    """Some disks take users/Dad for Users/Dad (a TrueNAS dataset made for SMB, an exFAT or NTFS drive, a Mac's). Every
    check went by the name as it's written, so an editor had other people's folders with a small letter."""
    from onenas import config
    _account(cl, "Mom"); _account(cl, "Dad")
    mom, links = _signin("Mom"), []
    for rel in ("S3b/In", "S3b/Vault/Deep", "Users/Dad/Divorce", "_to_delete/Users/Dad/Gone", "_originals/Users/Dad/Scans"):
        _folder(rel)
    try:
        for rel, other in (("Users", "users"), ("S3b/Vault", "S3b/vault"), ("_to_delete", "_To_Delete"), ("_originals", "_Originals")):
            a, b = (os.path.join(config.DATA_ROOT, *x.split("/")) for x in (rel, other))
            if not os.path.exists(b):                   # a disk that tells them apart: a link stands in for one that doesn't
                os.symlink(a, b)
                links.append(b)
        assert cl.post("/api/locked", json={"path": "S3b/Vault"}).status_code == 200
        for path in ("users/Dad/Divorce", "users/Dad", "users", "S3b/vault", "S3b/vault/Deep", "_To_Delete/Users/Dad/Gone", "_Originals/Users/Dad"):
            assert mom.post("/api/fs/rename", json={"path": path, "name": "Mine"}).status_code in (400, 404), path
            assert mom.post("/api/fs/move", json={"folders": [path], "to": "S3b/In"}).json()["moved"] == 0, path
            assert mom.post("/api/fs/trash", json={"folders": [path]}).json()["trashed"] == 0, path
            assert mom.post("/api/shares", json={"path": path}).status_code in (400, 404), path
            assert _there(path)
        # nor does anything get in there that way
        n = _suggest(_file("S3b/letter.txt"), "S3b/In/letter.txt")
        for path in ("users/Dad", "S3b/vault"):
            assert mom.post("/api/fs/folder", json={"path": path, "name": "New"}).status_code in (400, 404), path
            assert mom.post(f"/api/suggestions/{n}/approve", json={"to_path": f"{path}/letter.txt"}).status_code in (400, 404), path
        for path in ("users/Dad", "S3b/vault", "_To_Delete/Users/Dad", "_Originals/Users"):
            r = mom.get("/api/browse", params={"path": path})
            assert not r.json().get("folders"), (path, r.text)
        assert _there("S3b/letter.txt")
        # her own folder is hers however it's written, and the owner still gets at Dad's
        _folder("Users/Mom/Notes")
        assert mom.post("/api/fs/rename", json={"path": "users/Mom/Notes", "name": "Diary"}).status_code == 200
        assert cl.post("/api/fs/rename", json={"path": "users/Dad/Divorce", "name": "Papers"}).status_code == 200
    finally:
        for b in links:
            os.unlink(b)


def test_what_was_shared_of_everybodys_private_folders_ends_with_the_update(cl):
    from onenas import accounts, db
    mom_id = _account(cl, "Mom"); dad_id = _account(cl, "Dad"); kid_id = _account(cl, "Kid")
    diary = _file("Users/Dad/diary.txt")
    _folder("Users/Dad/Recipes")
    with db.connect() as c:                                             # as they were made before
        for path, who, by in (("Users", kid_id, f"user:{mom_id}"), ("Users/Dad/Recipes", kid_id, f"user:{dad_id}"), ("Users", mom_id, "owner")):
            c.execute("INSERT INTO folder_shares (path, user_id, from_who) VALUES (%s, %s, %s)", (path, who, by))
        for token, path, is_dir, by in (("m" * 43, "Users", True, "Mom"), ("d" * 43, "Users/Dad/Recipes", True, "Dad"), ("o" * 43, "Users", True, "")):
            c.execute("INSERT INTO shares (token, path, is_dir, created_by) VALUES (%s, %s, %s, %s)", (token, path, is_dir, by))
    assert _signin("Kid").get(f"/api/items/{diary}").status_code == 200
    accounts.ensure_homes()                                             # at every start
    assert _signin("Kid").get(f"/api/items/{diary}").status_code == 404
    assert {(r["path"], r["user_id"]) for r in _rows("SELECT path, user_id FROM folder_shares")} == {("Users/Dad/Recipes", kid_id), ("Users", mom_id)}
    assert [r["created_by"] for r in _rows("SELECT created_by FROM shares WHERE revoked_at IS NULL ORDER BY created_by")] == ["", "Dad"]
    assert cl.get("/s/" + "m" * 43).status_code == 404 and cl.get("/s/" + "o" * 43).status_code == 200


# ---------------------------------------------------------------- the Trash, and What changed
def test_the_trash_lists_and_puts_back_only_what_the_account_may_see(cl):
    _account(cl, "Mom"); _account(cl, "Dad")
    his, hers = _file("Users/Dad/note.txt", b"12345"), _file("S3b/list.txt", b"123")
    _file("Users/Dad/Divorce/letter.txt", b"1234567")
    secret = _file("S3b/Vault/passport.pdf", b"1")
    dad, mom = _signin("Dad"), _signin("Mom")
    assert dad.post("/api/fs/trash", json={"item_ids": [his], "folders": ["Users/Dad/Divorce"]}).json()["trashed"] == 2
    assert mom.post("/api/fs/trash", json={"item_ids": [hers, secret]}).json()["trashed"] == 2
    assert cl.post("/api/locked", json={"path": "S3b/Vault"}).status_code == 200               # locked after that
    everything = {e["from"]: e["path"] for e in cl.get("/api/trash").json()["items"]}
    assert set(everything) == {"Users/Dad/note.txt", "Users/Dad/Divorce", "S3b/list.txt", "S3b/Vault/passport.pdf"}
    t = mom.get("/api/trash").json()
    assert [e["from"] for e in t["items"]] == ["S3b/list.txt"] and (t["total"], t["more"], t["bytes"]) == (1, 0, 3), t
    t = dad.get("/api/trash").json()
    assert {e["from"] for e in t["items"]} == set(everything) - {"S3b/Vault/passport.pdf"} and (t["total"], t["bytes"]) == (3, 15)

    # by its path in the Trash: she's told what she'd be told of a file that never was there
    for was in ("Users/Dad/note.txt", "Users/Dad/Divorce", "S3b/Vault/passport.pdf"):
        r, never = (mom.post("/api/trash/restore", json={"paths": [p]}) for p in (everything[was], "_to_delete/S3b/never.txt"))
        assert r.status_code == never.status_code == 404 and r.json() == never.json(), r.text
        assert not _there(was)
    # one she may put back goes back, whatever it was sent with
    r = mom.post("/api/trash/restore", json={"paths": [everything["Users/Dad/note.txt"], everything["S3b/list.txt"]]}).json()
    assert (r["restored"], r["paths"], len(r["errors"])) == (1, ["S3b/list.txt"], 1) and _there("S3b/list.txt")
    assert dad.post("/api/trash/restore", json={"paths": [everything["Users/Dad/note.txt"]]}).json()["paths"] == ["Users/Dad/note.txt"]
    r = cl.post("/api/trash/restore", json={"paths": [everything["Users/Dad/Divorce"], everything["S3b/Vault/passport.pdf"]]}).json()
    assert r["restored"] == 2 and _there("Users/Dad/Divorce/letter.txt") and _there("S3b/Vault/passport.pdf")


def test_only_the_owner_puts_back_the_folder_all_private_folders_are_in(cl):
    _account(cl, "Mom"); _account(cl, "Dad")
    _file("Users/Dad/diary.txt")
    mom = _signin("Mom")
    assert cl.post("/api/fs/trash", json={"folders": ["Users"]}).json()["trashed"] == 1
    _folder("Users/Mom")                                   # made again since: what's put back gets another name, and that is private to nobody
    r = mom.post("/api/trash/restore", json={"paths": ["_to_delete/Users"]})
    assert r.status_code == 400 and r.json()["detail"] == "Everybody's private folders are in Users, so only the owner can do that", r.text
    assert mom.post("/api/trash/restore", json={"paths": ["_to_delete/Users/Dad/diary.txt"]}).status_code == 404     # nor one of the files in it
    assert _there("_to_delete/Users/Dad/diary.txt") and not _there("Users (2)")


def test_what_changed_keeps_to_what_the_account_may_see(cl):
    from onenas import db
    _account(cl, "Mom"); _account(cl, "Dad")
    mom = _signin("Mom")
    for i, (frm, to) in enumerate((("S3b/In/a.pdf", "S3b/Bills/a.pdf"), ("S3b/In/b.pdf", "Users/Dad/Divorce/b.pdf"),
                                   ("Users/Dad/c.pdf", "S3b/Bills/c.pdf"), ("S3b/In/d.pdf", "S3b/Vault/d.pdf"))):
        assert cl.post(f"/api/suggestions/{_suggest(_file(frm), to)}/approve").status_code == 200
    with db.connect() as c:
        for path in ("S3b/new.txt", "Users/Dad/new.txt", "S3b/Vault/new.txt"):
            c.execute("INSERT INTO file_events (kind, path, size) VALUES ('added', %s, 1)", (path,))
    assert cl.post("/api/locked", json={"path": "S3b/Vault"}).status_code == 200
    d = mom.get("/api/changes").json()
    assert {(e["path"], e["to_path"]) for e in d["events"]} == {("S3b/In/a.pdf", "S3b/Bills/a.pdf"), ("S3b/new.txt", None)}, d["events"]
    assert "Dad" not in str(d) and "Vault" not in str(d)
    assert mom.get("/api/changes?folder=Users/Dad").json()["events"] == []
    assert len(cl.get("/api/changes").json()["events"]) == 5
    assert cl.post("/api/locked/open", json={"password": TEST_PASSWORD}).status_code == 200
    assert len(cl.get("/api/changes").json()["events"]) == 7


def test_what_an_account_threw_away_and_moved_stays_its_own_under_another_name(cl):
    """The home folder follows a new name. So does what's written down of the files that were in it: or the account
    loses sight of its own Trash, and who gets the old name next sees it."""
    from onenas import db
    uid = _account(cl, "Ann_B")
    ann, near = _signin("Ann_B"), {}
    for name in ("Ann-B", "Ann_Bo"):                      # names that are nearly that one
        _account(cl, name)
        near[name] = _signin(name)
        assert near[name].post("/api/fs/trash", json={"item_ids": [_file(f"Users/{name}/hers.txt")]}).json()["trashed"] == 1
    _file("Users/Ann_B/Notes/early.txt")
    assert ann.post("/api/fs/trash", json={"item_ids": [_file("Users/Ann_B/diary.txt")], "folders": ["Users/Ann_B/Notes"]}).json()["trashed"] == 2
    assert cl.post("/api/fs/trash", json={"folders": ["Users/Ann_B"]}).json()["trashed"] == 1      # all of it, by mistake
    letter, bill, old = (_file(f"Users/Ann_B/{n}") for n in ("letter.txt", "bill.pdf", "old.pdf"))
    _folder("S3b/Box")
    assert ann.post("/api/fs/move", json={"item_ids": [letter], "to": "S3b/Box"}).json()["moved"] == 1
    assert ann.post("/api/fs/move", json={"item_ids": [_file("S3b/Box/note.txt")], "to": "Users/Ann_B"}).json()["moved"] == 1
    _suggest(bill, "Users/Ann_B/Bills/bill.pdf")
    assert ann.post(f"/api/suggestions/{_suggest(old, 'S3b/Box/old.pdf')}/approve").status_code == 200
    with db.connect() as c:
        c.execute("INSERT INTO file_events (kind, path, size) VALUES ('added', 'Users/Ann_B/new.txt', 1)")
    in_trash = {e["from"]: e["path"] for e in ann.get("/api/trash").json()["items"]}
    assert set(in_trash) == {"Users/Ann_B", "Users/Ann_B/Notes", "Users/Ann_B/diary.txt"}

    assert cl.put(f"/api/accounts/{uid}", json={"name": "Ann"}).status_code == 200              # she stays signed in
    _account(cl, "Ann_B")
    next_one = _signin("Ann_B")
    lists = ("/api/trash", "/api/moves", "/api/changes", "/api/suggestions", "/api/suggestions/history")
    for url in lists:
        assert "Users/Ann" not in next_one.get(url).text and "S3b/Box" not in next_one.get(url).text, url
    for p in (*in_trash.values(), in_trash["Users/Ann_B/Notes"] + "/early.txt"):         # nor what's in a folder that went in whole
        assert next_one.post("/api/trash/restore", json={"paths": [p]}).status_code == 404 and _there(p)
    # but her own things she gets, also one that was in a folder of the same name
    assert next_one.post("/api/fs/trash", json={"item_ids": [_file("Users/Ann_B/Notes/mine.txt")]}).json()["trashed"] == 1
    mine = next_one.get("/api/moves").json()[0]["to_path"]
    assert next_one.post("/api/trash/restore", json={"paths": [mine]}).json()["paths"] == ["Users/Ann_B/Notes/mine.txt"]
    for name, who in near.items():
        assert [e["from"] for e in who.get("/api/trash").json()["items"]] == [f"Users/{name}/hers.txt"]

    assert {e["from"] for e in ann.get("/api/trash").json()["items"]} == {"Users/Ann", "Users/Ann/Notes", "Users/Ann/diary.txt"}
    assert ann.post("/api/trash/restore", json={"paths": [in_trash["Users/Ann_B/diary.txt"]]}).json()["paths"] == ["Users/Ann/diary.txt"]
    assert "Users/Ann/new.txt" in {e["path"] for e in ann.get("/api/changes").json()["events"]}
    s = ann.get("/api/suggestions").json()
    assert [(x["from_path"], x["to_path"]) for x in s] == [("Users/Ann/bill.pdf", "Users/Ann/Bills/bill.pdf")]
    assert ann.post(f"/api/suggestions/{s[0]['id']}/approve").json() == {"to_path": "Users/Ann/Bills/bill.pdf"}
    moves = {(m["from_path"], m["to_path"]): m["id"] for m in ann.get("/api/moves").json()}
    for here, there in (("Users/Ann/letter.txt", "S3b/Box/letter.txt"), ("S3b/Box/note.txt", "Users/Ann/note.txt")):
        assert ann.post(f"/api/moves/{moves[here, there]}/undo").json() == {"path": here}
    h = next(x for x in ann.get("/api/suggestions/history").json()["rows"] if x["to_path"] == "S3b/Box/old.pdf")
    assert ann.post(f"/api/suggestions/{h['id']}/undo").status_code == 200 and _there("Users/Ann/old.pdf")
    assert os.listdir(os.path.join(_root(), "Users/Ann_B")) == ["Notes"]


def test_a_file_out_of_a_folder_in_the_trash_goes_back_into_that_folder(cl):
    """Asked for by its path, a single file of a folder that went in whole was put back by the folder's name in the
    Trash. After a new name for the account that was the private folder of whoever has the old name now."""
    uid = _account(cl, "Ann")
    ann = _signin("Ann")
    _file("Users/Ann/Notes/diary.txt")
    assert ann.post("/api/fs/trash", json={"folders": ["Users/Ann/Notes"]}).json()["trashed"] == 1
    assert cl.put(f"/api/accounts/{uid}", json={"name": "Anna"}).status_code == 200
    _account(cl, "Ann")
    notes = ann.get("/api/trash").json()["items"][0]
    assert notes["from"] == "Users/Anna/Notes"
    r = ann.post("/api/trash/restore", json={"paths": [notes["path"] + "/diary.txt"]})
    assert r.status_code == 200 and r.json()["paths"] == ["Users/Anna/Notes/diary.txt"], r.text
    assert os.listdir(os.path.join(_root(), "Users/Ann")) == []
    # a second folder of the same name has a number in the Trash, which the one it was never had
    for name in ("a.txt", "b.txt"):
        _file(f"S3b/Docs/{name}")
        assert cl.post("/api/fs/trash", json={"folders": ["S3b/Docs"]}).json()["trashed"] == 1
    second = next(e["path"] for e in cl.get("/api/trash").json()["items"] if _there(e["path"] + "/b.txt"))
    assert cl.post("/api/trash/restore", json={"paths": [second + "/b.txt"]}).json()["paths"] == ["S3b/Docs/b.txt"]


def test_the_warning_about_ransomware_names_a_private_file_to_the_owner_only(cl):
    from onenas import changes, db
    _account(cl, "Mom"); _account(cl, "Dad")
    with db.connect() as c:
        for n in range(6):
            c.execute("INSERT INTO file_events (kind, path, size) VALUES ('changed', %s, 1)", (f"Users/Dad/divorce ({n}).pdf.locked",))
        assert "divorce (5)" in changes.watch(c)
    d, told = _signin("Mom").get("/api/changes").json(), cl.get("/api/changes").json()
    assert "divorce (5).pdf.locked" in told["alert"] and "divorce (5).pdf.locked" in told["hold"]["text"]
    assert "divorce" not in str(d) and d["events"] == []
    for text in (d["alert"], d["hold"]["text"]):
        assert text.startswith("6 files got names ransomware uses in the last hour. Check that computer, "), text


# ---------------------------------------------------------------- what a browser may keep of a file
ASK = "private, no-cache"           # kept in this browser only, and not shown again without asking the NAS


def test_a_browser_asks_about_a_file_each_time_and_gets_it_again_only_if_it_changed(cl):
    from fastapi.testclient import TestClient
    from onenas import api
    i = _file("S3b/report.txt", b"first words")
    url = f"/api/file/{i}"
    r = cl.get(url)
    assert r.status_code == 200 and r.headers.get("cache-control") == ASK, r.headers
    tag = r.headers["etag"]
    # it has it already: it's told so, and isn't sent the file again. A tag comes alone, among others, or made weak on the way
    for has in (tag, f'"another", {tag}', f"W/{tag}"):
        r = cl.get(url, headers={"If-None-Match": has})
        assert r.status_code == 304 and r.content == b"" and r.headers["etag"] == tag and r.headers["cache-control"] == ASK, r.headers
        assert "content-length" not in r.headers and "content-type" not in r.headers
    r = cl.get(url, headers={"If-None-Match": '"another"'})
    assert r.status_code == 200 and r.content == b"first words"
    # a part of it, as a player asks for a film
    r = cl.get(url, headers={"Range": "bytes=0-4", "If-Range": tag})
    assert r.status_code == 206 and r.content == b"first" and r.headers["cache-control"] == ASK and r.headers["etag"] == tag
    assert cl.get(url, headers={"Range": "bytes=0-4", "If-None-Match": '"another"'}).status_code == 206
    assert cl.get(url, headers={"Range": "bytes=0-4", "If-None-Match": tag}).status_code == 304       # it has that part
    # signed out, what the browser has isn't confirmed
    r = TestClient(api.app).get(url, headers={"If-None-Match": tag})
    assert r.status_code == 401
    # it's changed: sent again
    _file("S3b/report.txt", b"other, longer words")
    r = cl.get(url, headers={"If-None-Match": tag})
    assert r.status_code == 200 and r.content == b"other, longer words" and r.headers["etag"] != tag
    r = cl.get(url, headers={"Range": "bytes=0-4", "If-Range": tag})
    assert r.status_code == 200 and r.content == b"other, longer words"


def test_a_file_renamed_to_another_kind_is_sent_again(cl):
    """A page is only saved, a text is shown. A browser that kept page.html and is told "not changed" when it's
    page.txt by now would show what it has as the page it was, scripts and all, on OneNAS's own site."""
    i = _file("S3b/page.html", b"<script>alert(1)</script>")
    r = cl.get(f"/api/file/{i}")
    assert r.headers["content-type"].startswith("text/html") and r.headers["content-disposition"].startswith("attachment")
    page = r.headers["etag"]
    assert cl.post("/api/fs/rename", json={"item_id": i, "name": "page.txt"}).status_code == 200
    r = cl.get(f"/api/file/{i}", headers={"If-None-Match": page})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain") and r.headers["content-disposition"].startswith("inline")
    text = r.headers["etag"]
    assert cl.get(f"/api/file/{i}?download=true", headers={"If-None-Match": text}).status_code == 200      # to save and to show are two things
    # Another name of the same kind is the same file still (the iPhone app goes by the tag while a PDF's pages are open), and the name comes with the answer
    assert cl.post("/api/fs/rename", json={"item_id": i, "name": "notes.txt"}).status_code == 200
    r = cl.get(f"/api/file/{i}", headers={"If-None-Match": text})
    assert r.status_code == 304 and 'filename="notes.txt"' in r.headers["content-disposition"]
    # shown both times, but as another kind
    assert cl.post("/api/fs/rename", json={"item_id": i, "name": "notes.csv"}).status_code == 200
    r = cl.get(f"/api/file/{i}", headers={"If-None-Match": text})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv") and r.headers["content-disposition"].startswith("inline")


def test_files_in_albums_earlier_versions_and_immichs_photos_say_who_may_keep_them(cl, monkeypatch, tmp_path):
    from conftest import PIC, VID
    from onenas import db, extract, thumbs, versions
    i = _file("S3b/a.txt", b"some words")
    aid = cl.post("/api/albums", json={"name": "Trip", "items": [i]}).json()["id"]
    full = os.path.join(_root(), "S3b/a.txt")
    with db.connect() as c:
        assert versions.save_current(c, {"id": i, "path": "S3b/a.txt", "ext": ".txt", "size": 10, "mtime": None, "hash": extract.file_hash(full, 10)})
    vid = cl.get(f"/api/items/{i}/versions").json()[0]["id"]
    for url in (f"/api/albums/{aid}/file/{i}", f"/api/items/{i}/versions/{vid}/file"):
        r = cl.get(url)
        assert r.status_code == 200 and r.content == b"some words" and r.headers.get("cache-control") == ASK, (url, r.headers)
        assert cl.get(url, headers={"If-None-Match": r.headers["etag"]}).status_code == 304
    # Immich's: small pictures may be shown for a day without asking, but are for this browser only
    frame = tmp_path / "frame.jpg"
    frame.write_bytes(b"jpg")
    assert cl.get(f"/api/immich/thumb/{PIC}").headers["cache-control"] == "private, max-age=86400"
    monkeypatch.setattr(thumbs, "immich_video_frame", lambda asset_id: str(frame))
    r = cl.get("/api/immich/thumb/bbbbdead-0000-4000-8000-000000000001?kind=video")
    assert r.content == b"jpg" and r.headers["cache-control"] == "private, max-age=86400"
    assert cl.get(f"/api/immich/video/{VID}").headers.get("cache-control") == ASK
    shutil.rmtree(os.path.join(_root(), ".onenas-versions"), ignore_errors=True)


def test_a_refused_move_doesnt_name_someone_elses_private_file(cl):
    """Moving or trashing by number: what was refused was named in the answer, with its folder."""
    from onenas import db
    _account(cl, "Mom")
    _account(cl, "Dad")
    diary = _file("Users/Dad/diary.txt")
    _folder("S3b/Box")
    mom = _signin("Mom")
    with db.connect() as c:
        nothing = c.execute("SELECT max(id) + 1000 AS n FROM items").fetchone()["n"]
    # it's skipped like a number that never was, and the others are done
    for i in (diary, nothing):
        r = mom.post("/api/fs/move", json={"item_ids": [i, _file("S3b/list.txt")], "to": "S3b/Box"})
        assert r.status_code == 200 and r.json() == {"moved": 1, "missing": 1, "errors": []}, r.text
        r = mom.post("/api/fs/trash", json={"item_ids": [i, _file("S3b/old.txt")]})
        assert r.status_code == 200 and r.json() == {"trashed": 1, "missing": 1, "errors": []}, r.text
    assert _there("Users/Dad/diary.txt")
    # what goes wrong with a file the account can see is still said with its name
    _file("S3b/away.txt")
    away = _file("S3b/away.txt")
    os.remove(os.path.join(_root(), "S3b/away.txt"))
    assert "S3b/away.txt" in mom.post("/api/fs/trash", json={"item_ids": [away]}).json()["errors"][0]
    # and Dad moves his own
    assert _signin("Dad").post("/api/fs/move", json={"item_ids": [diary], "to": "S3b/Box"}).json() == {"moved": 1, "errors": []}
    assert _there("S3b/Box/diary.txt")


# ---------------------------------------------------------------- a picture marked as sensitive, by its number
def _picture(rel, **cols):
    import io
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (60, 40), "red").save(b, "JPEG")
    return _file(rel, b.getvalue(), **cols)


def _made_to_hide(cl, name, role):
    """An account the owner has set to hide sensitive pictures, signed in."""
    uid = _account(cl, name, role)
    assert cl.put(f"/api/accounts/{uid}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    return _signin(name)


def test_a_picture_the_owner_hides_from_an_account_cant_be_read_by_its_number(cl):
    """The file itself was refused. Its name, folder and summary weren't, and the PDF tools drew the picture."""
    from onenas import db
    night = _picture("S3b/Beach/night.jpg", sensitive=True, summary="At the beach", tags=["swim"], hash="same")
    copy = _picture("S3b/Open/copy.jpg", hash="same")
    with db.connect() as c:
        c.execute("INSERT INTO reminders (item_id, text, on_date) VALUES (%s, 'About the beach', '2030-01-01')", (night,))
    doors = ("items/%d", "items/%d/versions", "items/%d/reminders", "pdf/%d", "pdf/%d/page/0")
    for name, role in (("Kid", "viewer"), ("Teen", "editor")):
        who = _made_to_hide(cl, name, role)
        for door in doors:
            r = who.get("/api/" + door % night)
            assert r.status_code == 404 and b"beach" not in r.content.lower(), (name, door, r.status_code, r.content[:200])
            assert who.get("/api/" + door % copy).status_code == 200, (name, door)
        # its copy isn't marked: that one's page doesn't name it either
        assert who.get(f"/api/items/{copy}").json()["copies"] == []
    # the owner has them blurred, as most do, and gets all of it
    for door in doors:
        assert cl.get("/api/" + door % night).status_code == 200, door
    assert [x["id"] for x in cl.get(f"/api/items/{copy}").json()["copies"]] == [night]


def test_an_editor_gets_no_link_to_a_picture_the_owner_hides_from_them_nor_a_pdf_of_it(cl):
    night, day = _picture("S3b/Beach/night.jpg", sensitive=True), _picture("S3b/Beach/day.jpg")
    _folder("S3b/Open")
    teen = _made_to_hide(cl, "Teen", "editor")
    asks = lambda i: [teen.post("/api/shares", json={"item_id": i}),
                      teen.post("/api/pdf/save", json={"pages": [{"item": i, "page": 0}], "folder": "S3b/Open", "name": f"of {i}"}),
                      teen.post(f"/api/items/{i}/reminders", json={"on_date": "2030-01-01"}),
                      teen.post("/api/fs/rename", json={"item_id": i, "name": f"{i}.jpg"})]            # it answers with the folder
    for r in asks(night):
        assert r.status_code == 404 and "Beach" not in r.text, (r.request.url, r.status_code, r.text)
    assert not _rows("SELECT 1 FROM shares") and not _rows("SELECT 1 FROM reminders") and os.listdir(os.path.join(_root(), "S3b/Open")) == []
    assert _there("S3b/Beach/night.jpg")
    for r in asks(day):
        assert r.status_code == 200, (r.request.url, r.text)


def test_a_link_to_a_folder_leaves_out_what_the_owner_hides_from_the_account_that_made_it(cl):
    """It can open its own link, and saw them there."""
    pic, other = _picture("S3b/Shots/night.jpg", sensitive=True), _picture("S3b/Shots/day.jpg")
    _picture("S3b/Shots/Party/late.jpg", sensitive=True)
    teen = _made_to_hide(cl, "Teen", "editor")
    _account(cl, "Mom")

    def link(who, **body):
        return "/s/" + who.post("/api/shares", json=body).json()["url"].rsplit("/", 1)[1]
    its_own, one = link(teen, path="S3b/Shots"), link(teen, item_id=other)
    page = teen.get(its_own)
    assert page.status_code == 200 and "day.jpg" in page.text and "night.jpg" not in page.text and "Party" not in page.text
    for at in (f"{its_own}?i={pic}", f"{its_own}/f/{pic}", f"{its_own}/t/{pic}"):
        assert teen.get(at).status_code == 404, at
    assert teen.get(f"{its_own}/f/{other}").status_code == teen.get(f"{its_own}/t/{other}").status_code == teen.get(one).status_code == 200
    assert cl.post(f"/api/items/{other}/sensitive", json={"on": True}).status_code == 200          # marked after the link was made
    assert teen.get(one).status_code == teen.get(f"{one}/f/{other}").status_code == 404
    # a link of somebody who may see them shows the folder as it is
    for theirs in (link(cl, path="S3b/Shots"), link(_signin("Mom"), path="S3b/Shots")):
        assert "night.jpg" in cl.get(theirs).text and "Party" in cl.get(theirs).text and cl.get(f"{theirs}/f/{pic}").status_code == 200


def test_the_links_an_account_made_stay_its_own_under_another_name(cl):
    """They're known by the name of the account that made them. With a new name it had none any more, whoever got the
    old one next had them all, addresses too, and what the owner hides from the first one was in its link again."""
    _picture("S3b/Shots/night.jpg", sensitive=True), _picture("S3b/Shots/day.jpg")
    teen = _made_to_hide(cl, "Teen", "editor")
    link = teen.post("/api/shares", json={"path": "S3b/Shots"}).json()
    drop = teen.post("/api/upload-links", json={"folder": "S3b/Shots"}).json()
    owners = cl.post("/api/shares", json={"path": "S3b/Shots"}).json()
    uid = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Teen")
    assert cl.put(f"/api/accounts/{uid}", json={"name": "Tina"}).status_code == 200
    _account(cl, "Teen")
    the_next = _signin("Teen")
    for links, mine in (("/api/shares", link), ("/api/upload-links", drop)):
        assert the_next.get(links).json() == [] and [x["id"] for x in teen.get(links).json()] == [mine["id"]], links
    page = cl.get("/s/" + link["url"].rsplit("/", 1)[1]).text
    assert "day.jpg" in page and "night.jpg" not in page
    assert "night.jpg" in cl.get("/s/" + owners["url"].rsplit("/", 1)[1]).text                      # the owner's is as it was
    assert teen.post(f"/api/shares/{link['id']}/end").status_code == 200 and [x["live"] for x in teen.get("/api/shares").json()] == [False]


def test_an_editor_cant_move_a_picture_the_owner_hides_from_them_nor_put_it_in_the_trash(cl):
    """Moved, it would be named in History. Out of the Trash again it would be a new file to OneNAS, without its mark."""
    pic, other = _picture("S3b/Shots/night.jpg", sensitive=True), _picture("S3b/Shots/day.jpg")
    _folder("S3b/Open")
    teen = _made_to_hide(cl, "Teen", "editor")
    never = teen.post("/api/fs/move", json={"item_ids": [987654], "to": "S3b/Open"}).json()
    assert teen.post("/api/fs/move", json={"item_ids": [pic], "to": "S3b/Open"}).json() == never == {"moved": 0, "missing": 1, "errors": []}
    assert teen.post("/api/fs/trash", json={"item_ids": [pic]}).json() == {"trashed": 0, "missing": 1, "errors": []}
    assert _there("S3b/Shots/night.jpg") and _rows("SELECT 1 FROM moves") == []
    assert teen.post("/api/fs/move", json={"item_ids": [pic, other], "to": "S3b/Open"}).json() == {"moved": 1, "missing": 1, "errors": []}
    assert _there("S3b/Shots/night.jpg") and _there("S3b/Open/day.jpg")
    # who hides them by choice has the page of one just marked still open, with these buttons on it
    _account(cl, "Mom")
    mom = _signin("Mom")
    assert mom.put("/api/prefs", json={"photos.sensitive": "hide"}).status_code == 200
    assert mom.post("/api/fs/move", json={"item_ids": [pic], "to": "S3b/Open"}).json()["moved"] == 1
    assert mom.post("/api/fs/trash", json={"item_ids": [pic]}).json()["trashed"] == 1


def test_who_hides_them_by_choice_keeps_the_page_a_picture_is_marked_on(cl):
    """The iPhone app reads a file's page again right after a picture was marked there: "not found" would have it say
    that the file isn't on the NAS any more. And that page is where the mark is taken back."""
    dad_id = _account(cl, "Dad")
    dad = _signin("Dad")
    # the owner has locked other things on it, not this
    assert cl.put(f"/api/accounts/{dad_id}/prefs", json={"locked": {"menu.hidden": ["map"]}}).status_code == 200
    i = _picture("S3b/Beach/day.jpg", summary="At the beach")
    assert dad.put("/api/prefs", json={"photos.sensitive": "hide"}).status_code == 200
    assert dad.post(f"/api/items/{i}/sensitive", json={"on": True}).status_code == 200
    r = dad.get(f"/api/items/{i}")
    assert r.status_code == 200 and r.json()["sensitive"] is True
    assert dad.patch(f"/api/items/{i}", json={"tags": ["2026"]}).json()["tags"] == ["2026"]
    assert dad.get(f"/api/items/{i}/reminders").status_code == 200
    # the picture itself isn't shown until then, whichever way it's asked for
    picture = ("file/%d", "thumb/%d", "pdf/%d/page/0")
    for door in picture:
        assert dad.get("/api/" + door % i).status_code == 404, door
    assert dad.post(f"/api/items/{i}/sensitive", json={"on": False}).status_code == 200
    for door in picture:
        assert dad.get("/api/" + door % i).status_code == 200, door


# ---------------------------------------------------------------- "Always file files like this in …"
def _from_a_sender(name, to="S3b/Bills/Duke", sender="Duke Energy"):
    """A file of this sender's in S3b/In that waits in Review, to go to `to`. Its suggestion's number."""
    return _suggest(_file(f"S3b/In/{name}", correspondent=sender, text_content=f"{sender} statement"), f"{to}/{name}")


def test_a_rule_with_no_folder_chosen_asks_for_one(cl):
    """It quietly took the folder that was suggested, not the one somebody had just emptied the box of."""
    s = _from_a_sender("a.pdf")
    for none in ("", " ", "/", " / "):
        r = cl.get(f"/api/suggestions/{s}/rule", params={"folder": none})
        assert r.status_code == 400 and r.json()["detail"] == "Pick a folder for the rule first", (none, r.text)
        r = cl.post(f"/api/suggestions/{s}/rule", json={"folder": none})
        assert r.status_code == 400 and r.json()["detail"] == "Pick a folder for the rule first", (none, r.text)
    assert cl.get("/api/rules").json() == []
    # asked without one it's the folder that was suggested, as before
    r = cl.get(f"/api/suggestions/{s}/rule")
    assert r.status_code == 200 and r.json()["folder"] == "S3b/Bills/Duke"
    for body in ({}, {"folder": None}):
        assert cl.post(f"/api/suggestions/{s}/rule", json=body).json()["name"] == "Duke Energy → S3b/Bills/Duke"
    assert cl.get(f"/api/suggestions/{s}/rule", params={"folder": "S3b/Other/"}).json()["folder"] == "S3b/Other"


def _rules():
    return _rows("SELECT id, name, enabled, priority, target_folder FROM rules ORDER BY id")


def test_the_same_rule_asked_for_again_is_the_one_thats_there(cl):
    """The first answer got lost and "Make a rule" was pressed again: the rule stood in the list twice."""
    s, other = _from_a_sender("a.pdf"), _from_a_sender("b.pdf")
    ask = lambda folder="S3b/Bills/Power", i=s: cl.post(f"/api/suggestions/{i}/rule", json={"folder": folder}).json()
    first = ask()
    assert first["retargeted"] == 2
    assert ask() == first and ask(i=max(r["id"] for r in _rows("SELECT id FROM suggestions WHERE status = 'pending'")))["id"] == first["id"]
    assert [r["id"] for r in _rules()] == [first["id"]]
    # it may have another name by now: that's the one it's told by, here and on the suggestions it changes
    assert cl.put(f"/api/rules/{first['id']}", json={"name": "Power", "pattern": "Duke Energy", "target_folder": "S3b/Bills/Power"}).status_code == 200
    late = _from_a_sender("c.pdf")
    assert ask(i=late)["name"] == "Power" and len(_rules()) == 1
    assert {r["reason"] for r in _rows("SELECT reason FROM suggestions WHERE status = 'pending'")} == {"Rule: Power"}
    # another folder is another rule, and so is another sender
    assert ask("S3b/Bills/Gas")["id"] != first["id"] and len(_rules()) == 2
    assert ask(i=_from_a_sender("w.pdf", sender="City Water"))["name"] == "City Water → S3b/Bills/Power" and len(_rules()) == 3


def test_a_rule_that_doesnt_do_the_same_isnt_taken_for_it(cl):
    """One that's switched off, or that comes after others which may take the file first, or that looks elsewhere."""
    from onenas import db
    s = _from_a_sender("a.pdf")
    by_name = {"name": "By name", "field": "name", "match_type": "contains", "pattern": "Duke Energy", "target_folder": "S3b/Bills/Power"}
    assert cl.post("/api/rules", json=by_name).status_code == 200
    ask = lambda: cl.post(f"/api/suggestions/{s}/rule", json={"folder": "S3b/Bills/Power"}).json()["id"]
    first = ask()
    with db.connect() as c:
        c.execute("UPDATE rules SET enabled = false WHERE id = %s", (first,))
    second = ask()
    assert second != first and ask() == second
    with db.connect() as c:
        c.execute("UPDATE rules SET priority = 200 WHERE id = %s", (second,))
    third = ask()
    assert third not in (first, second) and ask() == third
    with db.connect() as c:
        c.execute("UPDATE rules SET priority = 5 WHERE id = %s", (second,))       # and this one comes before: it will do
    assert ask() == second and len(_rules()) == 4


def test_two_quick_clicks_make_one_rule(cl):
    """The second request comes while the first is being saved."""
    import threading
    from onenas import db
    s = _from_a_sender("a.pdf")
    got = []
    ask = threading.Thread(target=lambda: got.append(cl.post(f"/api/suggestions/{s}/rule", json={"folder": "S3b/Bills/Power"}).json()))
    with db.connect() as c, c.transaction():
        first = c.execute("""INSERT INTO rules (name, field, match_type, pattern, target_folder)
                             VALUES ('Duke Energy → S3b/Bills/Power', 'any', 'contains', 'Duke Energy', 'S3b/Bills/Power') RETURNING id""").fetchone()["id"]
        ask.start()
        ask.join(1.5)
    ask.join(20)
    assert [g["id"] for g in got] == [first] == [r["id"] for r in _rules()]


def test_a_rule_saved_twice_on_the_rules_page_is_stored_once(cl):
    body = {"name": "Scans", "match_type": "ext", "pattern": "pdf, tif", "field": "name", "add_tags": ["b", "a"], "category": None}
    first = cl.post("/api/rules", json=body)
    again = cl.post("/api/rules", json=body)
    assert first.status_code == again.status_code == 200 and again.json() == first.json() and len(_rules()) == 1
    # one that differs in anything is another rule: somebody may keep one at hand that's switched off
    for change in ({"name": "Scans 2"}, {"enabled": False}, {"add_tags": ["a"]}, {"priority": 5}, {"target_folder": "S3b/Scans"}, {"set_category": "Personal"}):
        assert cl.post("/api/rules", json={**body, **change}).json()["id"] != first.json()["id"], change
    assert len(_rules()) == 7
