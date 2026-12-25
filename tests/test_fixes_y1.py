"""Fixes to what an account is shown that isn't its own, and to where a filing rule may put files: people and their
names, the list of rules, Review's saved filters, a Live Photo's video, the add-ons' lists and zip files."""
import os
import time

import pytest

from conftest import client, reset_db

OTHER = "Another-Strong-Pass-88"


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    """Signed in as the owner, with a NAS folder of its own: its top, its Trash and its private folders are nobody else's."""
    reset_db()
    t = client(addons=())
    from onenas import config
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "TRASH_DAYS", 30)
    return t


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _folder(rel):
    os.makedirs(_full(rel), exist_ok=True)


def _file(rel, body=b"x", **cols):
    """A file on the NAS and in the index, read already. Its number."""
    from onenas import db
    _folder(os.path.dirname(rel))
    with open(_full(rel), "wb") as f:
        f.write(body)
    cols = {"path": rel, "name": os.path.basename(rel), "ext": os.path.splitext(rel)[1].lower() or None, "size": len(body), "status": "done", **cols}
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id", list(cols.values())).fetchone()["id"]


def _rows(sql, *args):
    from onenas import db
    with db.connect() as c:
        return [dict(r) for r in c.execute(sql, args)]


def _path(item_id):
    return _rows("SELECT path FROM items WHERE id = %s", item_id)[0]["path"]


def _on_disk(word):
    """Where the files with this word in their names are, on the disk itself."""
    from onenas import config
    return sorted(os.path.relpath(os.path.join(d, f), config.DATA_ROOT) for d, _, fs in os.walk(config.DATA_ROOT) for f in fs if word in f)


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


def _suggest(item_id, to, confidence=0.95, reason="It looks like it belongs there"):
    return _rows("INSERT INTO suggestions (item_id, from_path, to_path, reason, confidence) SELECT id, path, %s, %s, %s FROM items WHERE id = %s RETURNING id",
                 to, reason, confidence, item_id)[0]["id"]


def _waiting():
    """What waits in Review: each file, and where it would go."""
    return {r["from_path"]: r["to_path"] for r in _rows("SELECT from_path, to_path FROM suggestions WHERE status = 'pending' ORDER BY id")}


# ---------------------------------------------------------------- where a filing rule may put files
def _rule(folder, word="flyer"):
    return {"name": "Flyers", "field": "name", "match_type": "contains", "pattern": word, "target_folder": folder}


def _a_trash(cl):
    """Something was deleted once, and a scan was made searchable: the Trash and _originals are there, at the top."""
    old = _file("Notes/old.txt", b"an old note")
    assert cl.post("/api/fs/trash", json={"item_ids": [old]}).json()["trashed"] == 1
    _folder("_originals")
    assert os.path.isdir(_full("_to_delete"))


OWN = ("_to_delete", "_to_delete/flyers", "_originals", "_originals/flyers", "Bills/.onenas-work")


def test_a_rule_cant_file_into_the_trash_or_another_folder_of_onenas_own(cl):
    """It took typing the name. With filing by itself on, what came into the inbox then went into the Trash without
    anybody deleting it, and was emptied with it a month later."""
    _a_trash(cl)
    _folder("Bills")
    for folder in OWN:
        r = cl.post("/api/rules", json=_rule(folder))
        assert (r.status_code, r.json().get("detail")) == (400, "OneNAS keeps that folder for itself"), (folder, r.text)
    assert cl.get("/api/rules").json() == []
    # nor can a rule that's there be changed to one of them
    rule = cl.post("/api/rules", json=_rule("Bills")).json()
    for folder in OWN:
        assert cl.put(f"/api/rules/{rule['id']}", json={**rule, "target_folder": folder}).status_code == 400, folder
    assert cl.get("/api/rules").json() == [rule]
    # and Review's "Always file files like this" makes none, for a folder typed there or the card's own
    a, b = _file("In/Town hall/flyer 1.pdf"), _file("In/Town hall/flyer 2.pdf")
    sa, sb = _suggest(a, "Bills/flyer 1.pdf"), _suggest(b, "_originals/flyers/flyer 2.pdf")
    for sid, folder in ((sa, "_to_delete/flyers"), (sa, "_originals/flyers"), (sb, None)):
        asked = {} if folder is None else {"folder": folder}
        seen, made = cl.get(f"/api/suggestions/{sid}/rule", params=asked), cl.post(f"/api/suggestions/{sid}/rule", json=asked)
        assert seen.status_code == made.status_code == 400 and seen.json() == made.json() == {"detail": "OneNAS keeps that folder for itself"}, (folder, seen.text, made.text)
    assert cl.get("/api/rules").json() == [rule] and _waiting() == {"In/Town hall/flyer 1.pdf": "Bills/flyer 1.pdf", "In/Town hall/flyer 2.pdf": "_originals/flyers/flyer 2.pdf"}


def _old_rule(folder):
    """A rule as one could be saved before: it names one of OneNAS's own folders."""
    from onenas import rules
    rid = _rows("INSERT INTO rules (name, field, match_type, pattern, target_folder) VALUES ('Flyers', 'name', 'contains', 'flyer', %s) RETURNING id", folder)[0]["id"]
    rules.invalidate()
    return rid


@pytest.mark.parametrize("folder", ["_to_delete/flyers", "_originals/flyers"])
def test_a_rule_saved_before_files_nothing_into_the_trash_any_more(cl, monkeypatch, folder):
    from onenas import config, db, files, intake, scanner
    monkeypatch.setattr(config, "AUTO_FILE", True)
    monkeypatch.setattr(config, "INBOX_FOLDER", "In")
    _a_trash(cl)
    rid = _old_rule(folder)
    new, waited = _file("In/flyer from the school.pdf", b"%PDF-1.7 the only copy"), _file("In/flyer from the club.pdf", b"%PDF-1.7 another")
    card = _suggest(waited, f"{folder}/flyer from the club.pdf", 1.0, "Rule: Flyers")               # made before the update
    assert cl.post(f"/api/rules/{rid}/apply").json() == {"matched": 2, "updated": 2, "suggested": 0}
    with db.connect() as c:
        assert intake.auto_file(c) == 0
    here = ["In/flyer from the club.pdf", "In/flyer from the school.pdf"]
    assert _on_disk("flyer") == here and _waiting() == {"In/flyer from the club.pdf": f"{folder}/flyer from the club.pdf"}
    # the card from before isn't carried out by hand either, alone or with all the others, and it says why
    r = cl.post(f"/api/suggestions/{card}/approve", json={})
    assert r.status_code == 400 and r.json()["detail"] in ("OneNAS keeps that folder for itself", "Use the Trash page for things in the Trash"), r.text
    r = cl.post("/api/suggestions/bulk", json={"action": "approve", "ids": [card]})
    assert r.json()["done"] == [] and r.json()["failed"][0]["error"] in ("OneNAS keeps that folder for itself", "Use the Trash page for things in the Trash")
    # a month and a day on, the Trash is emptied by its days, and a scan has been round
    monkeypatch.setattr(files, "_when", lambda full: time.time() - 31 * 86400)
    with db.connect() as c:
        c.execute("UPDATE moves SET moved_at = now() - interval '31 days'")
        assert files.empty_old(c) == 1                      # the old note
        scanner.scan(c)
    assert _on_disk("flyer") == here and sorted((_path(new), _path(waited))) == here
    assert sorted(x["path"] for x in cl.get("/api/search", params={"q": "flyer"}).json()["results"]) == here
    # the card can still be given another place, or be turned down
    _folder("Bills")
    assert cl.post(f"/api/suggestions/{card}/approve", json={"to_path": "Bills/"}).json() == {"to_path": "Bills/flyer from the club.pdf"}


def test_a_rule_saved_before_with_such_a_folder_is_still_listed_and_can_be_changed(cl):
    """The switch in the list sends all of the rule again, its folder too: that has to go on working, or the rule
    could only be deleted."""
    _a_trash(cl)
    _folder("Bills")
    rid = _old_rule("_to_delete/flyers")
    rule = next(r for r in cl.get("/api/rules").json() if r["id"] == rid)
    assert rule["target_folder"] == "_to_delete/flyers"
    off = cl.put(f"/api/rules/{rid}", json={**rule, "enabled": False})
    assert off.status_code == 200 and off.json() == {**rule, "enabled": False}
    assert cl.put(f"/api/rules/{rid}", json={**rule, "target_folder": "_originals/flyers"}).status_code == 400       # not to another one of them
    assert cl.put(f"/api/rules/{rid}", json={**rule, "target_folder": "Bills"}).json()["target_folder"] == "Bills"
    assert cl.put(f"/api/rules/{rid}", json={**rule, "target_folder": "_to_delete/flyers"}).status_code == 400       # and not back


def test_an_automation_moves_nothing_into_the_trash_either(cl):
    """One that moves files by itself goes where it's told, also into a locked folder. Not into the Trash: what it
    put there was emptied with it."""
    from onenas import automations, db
    _a_trash(cl)
    _folder("Bills")
    auto = lambda folder, **more: {"name": "A", "match": {"field": "name", "pattern": "flyer"}, "actions": {"folder": folder}, **more}
    for folder in OWN:
        r = cl.post("/api/automations", json=auto(folder))
        assert (r.status_code, r.json().get("detail")) == (400, "OneNAS keeps that folder for itself"), (folder, r.text)
    # one from before: it's listed, it can be switched off, and it moves nothing
    aid = cl.post("/api/automations", json=auto("Bills")).json()["id"]
    _rows("UPDATE automations SET actions = jsonb_set(actions, '{folder}', '\"_to_delete/flyers\"') WHERE id = %s RETURNING id", aid)
    flyer = _file("In/flyer from the school.pdf", b"%PDF-1.7 the only copy")
    with db.connect() as c:
        while automations.next_batch(c):
            pass
    assert _on_disk("flyer") == ["In/flyer from the school.pdf"] and _path(flyer) == "In/flyer from the school.pdf" and _waiting() == {}
    now = next(a for a in cl.get("/api/automations").json() if a["id"] == aid)
    assert now["actions"]["folder"] == "_to_delete/flyers"
    assert cl.put(f"/api/automations/{aid}", json={**now, "enabled": False}).status_code == 200
    assert cl.put(f"/api/automations/{aid}", json={**now, "actions": {"folder": "_originals/flyers"}}).status_code == 400


# ---------------------------------------------------------------- people
def _person(name, *photos):
    """Somebody the faces in these photos belong to. Their number, and the faces'."""
    pid = _rows("INSERT INTO people (name) VALUES (%s) RETURNING id", name)[0]["id"]
    return pid, [_face(i, pid) for i in photos]


def _face(item_id, pid=None):
    return _rows("INSERT INTO faces (item_id, box, score, embedding, person_id) VALUES (%s, %s, 0.9, %s::vector, %s) RETURNING id",
                 item_id, [0.2, 0.2, 0.3, 0.3], str([0.1] * 128), pid)[0]["id"]


def _household(cl):
    """Aunt Zelda is only in Dad's private photos, Bob in photos everybody sees, Carol only in pictures marked
    sensitive. Mom and Dad file things, Guest is kept to the party's folder, and Kid is made to hide sensitive
    pictures. The three people's numbers, and their faces'."""
    for name, role, more in (("Mom", "editor", {}), ("Dad", "editor", {}), ("Guest", "viewer", {"folders": ["Y1/Party"]}), ("Kid", "editor", {})):
        uid = _account(cl, name, role, **more)
    assert cl.put(f"/api/accounts/{uid}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    zelda = _person("Aunt Zelda", *(_file(f"Users/Dad/Clinic/z{n}.jpg") for n in range(3)))
    bob = _person("Bob", *(_file(f"Y1/Party/b{n}.jpg") for n in range(3)))
    carol = _person("Carol", *(_file(f"Y1/Party/c{n}.jpg", sensitive=True) for n in range(3)))
    return zelda, bob, carol


def _names(who, **params):
    return sorted(p["name"] for p in who.get("/api/people", params=params).json()["people"])


def _offered(who, typed):
    return [p["name"] for p in who.get("/api/suggest", params={"q": typed}).json()["people"]]


def test_somebody_only_in_photos_an_account_cant_see_isnt_named_to_it(cl):
    """The People page left them out already. The search box still offered their name to every account, also one
    kept to a single folder, and their page gave it to whoever asked by number: 1, 2, 3 and so on."""
    (zelda, _), (bob, _), (carol, _) = _household(cl)
    mom, dad, guest, kid = (_signin(n) for n in ("Mom", "Dad", "Guest", "Kid"))
    assert _names(cl) == _names(dad) == ["Aunt Zelda", "Bob", "Carol"]
    assert _names(mom) == ["Bob", "Carol"] and _names(guest) == ["Bob", "Carol"] and _names(kid) == ["Bob"]
    for who, sees in ((cl, "zbc"), (dad, "zbc"), (mom, "bc"), (guest, "bc"), (kid, "b")):
        for letter, typed, name, pid in (("z", "zel", "Aunt Zelda", zelda), ("b", "bo", "Bob", bob), ("c", "caro", "Carol", carol)):
            assert _offered(who, typed) == ([name] if letter in sees else []), (sees, typed)
            page = who.get(f"/api/people/{pid}")
            if letter in sees:
                assert page.status_code == 200 and page.json()["person"]["name"] == name and page.json()["total"] == 3
            else:
                assert (page.status_code, page.json()) == (404, {"detail": "not found"}), (sees, name, page.text)
    # as for somebody who isn't there at all
    assert mom.get("/api/people/999").json() == mom.get(f"/api/people/{zelda}").json()


def test_somebody_an_account_cant_see_cant_be_renamed_hidden_or_merged_by_it(cl):
    """An editor could do all of it by number. The merge put the faces in Dad's private photos under another name, for good."""
    (zelda, zfaces), (bob, bfaces), (carol, cfaces) = _household(cl)
    mom, dad, kid = _signin("Mom"), _signin("Dad"), _signin("Kid")
    people = lambda: _rows("SELECT id, name, hidden, cover_face FROM people ORDER BY id")
    whose = lambda: {r["id"]: r["person_id"] for r in _rows("SELECT id, person_id FROM faces ORDER BY id")}
    before, faces = people(), whose()
    for who, pid, face in ((mom, zelda, zfaces[1]), (kid, zelda, zfaces[1]), (kid, carol, cfaces[1])):
        for change in ({"name": "Renamed"}, {"name": ""}, {"hidden": True}, {"cover": face}, {"name": "Bob"}, {"name": "Bob", "merge": True}):
            r = who.put(f"/api/people/{pid}", json=change)
            assert (r.status_code, r.json()) == (404, {"detail": "not found"}), (pid, change, r.text)
        for a, b in ((pid, bob), (bob, pid)):
            r = who.post(f"/api/people/{a}/merge", json={"into": b})
            assert (r.status_code, r.json()) == (404, {"detail": "not found"}), (a, b, r.text)
        # nor is a face in a photo it does see given to them by their number
        r = who.post(f"/api/faces/{bfaces[0]}", json={"person": pid})
        assert (r.status_code, r.json()) == (404, {"detail": "not found"}), r.text
    assert people() == before and whose() == faces
    # who does see them, does all of it as before
    assert dad.put(f"/api/people/{zelda}", json={"name": "Zelda", "hidden": True, "cover": zfaces[1]}).json() == {"ok": True}
    assert [p for p in people() if p["id"] == zelda] == [{"id": zelda, "name": "Zelda", "hidden": True, "cover_face": zfaces[1]}]
    assert mom.post(f"/api/people/{carol}/merge", json={"into": bob}).json() == {"ok": True, "id": bob}
    assert cl.post(f"/api/people/{zelda}/merge", json={"into": bob}).json() == {"ok": True, "id": bob}
    assert set(whose().values()) == {bob}


def test_a_name_isnt_taken_for_an_account_by_somebody_it_cant_see(cl):
    """"Someone is already called Aunt Zelda. Merge them instead?" told Mom that there is such a person, and naming a
    face after her put it among the faces in Dad's private photos."""
    (zelda, zfaces), (bob, bfaces), (carol, _) = _household(cl)
    mom, dad = _signin("Mom"), _signin("Dad")
    theirs = lambda pid: sorted(r["id"] for r in _rows("SELECT id FROM faces WHERE person_id = %s", pid))
    # the name is free for Mom, with or without "merge them"
    assert mom.put(f"/api/people/{bob}", json={"name": "aunt zelda"}).json() == {"ok": True}
    assert mom.put(f"/api/people/{bob}", json={"name": "Aunt Zelda", "merge": True}).json() == {"ok": True}
    assert theirs(zelda) == zfaces and theirs(bob) == bfaces
    # a face named after her goes to the one Mom knows, and where she knows none, to somebody new
    loose = _face(_file("Y1/Party/group.jpg"))
    assert mom.post(f"/api/faces/{loose}", json={"name": "Aunt Zelda"}).json() == {"ok": True, "person": bob}
    assert mom.put(f"/api/people/{bob}", json={"name": "Bob"}).json() == {"ok": True}
    new = mom.post(f"/api/faces/{loose}", json={"name": "aunt zelda"}).json()["person"]
    assert new not in (zelda, bob, carol) and theirs(zelda) == zfaces and theirs(new) == [loose]
    assert _rows("SELECT name FROM people WHERE id = %s", new) == [{"name": "aunt zelda"}]
    # Dad and the owner see both of that name, and are asked as before
    for who in (dad, cl):
        r = who.put(f"/api/people/{bob}", json={"name": "Aunt Zelda"})
        assert r.status_code == 409 and r.json()["detail"].startswith("Someone is already called Aunt Zelda"), r.text
    assert dad.post(f"/api/faces/{bfaces[0]}", json={"name": "AUNT ZELDA"}).json() == {"ok": True, "person": zelda}
    assert dad.put(f"/api/people/{new}", json={"name": "Aunt Zelda", "merge": True}).json() == {"ok": True, "id": zelda}
    assert theirs(zelda) == sorted([*zfaces, bfaces[0], loose])
