"""Fixes to what an account is shown that isn't its own, and to where a filing rule may put files: people and their
names, the list of rules, Review's saved filters, a Live Photo's video, the add-ons' lists and zip files."""
import io
import json
import os
import time
import zipfile
from datetime import date

import pytest
from psycopg.types.json import Jsonb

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
    assert cl.post("/api/rules/test", json=_rule("_to_delete/flyers")).json() == {"matched": 0, "sample": []}          # what its form asks as it opens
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


NAS_OWN = ("@Recycle", "#recycle/flyers", "Bills/@eaDir", "Bin/flyers")               # Bin is a link to #recycle


def _nas_folders():
    """What a NAS has beside the files: its recycle bins, which it empties by itself, and a link into one of them."""
    for f in ("Bills/@eaDir", "@Recycle", "#recycle"):
        _folder(f)
    os.symlink(_full("#recycle"), _full("Bin"))


def test_nor_into_the_nass_own_recycle_bin_or_an_apps_library(cl):
    """The NAS empties its recycle bin by itself, as OneNAS does the Trash, and no scan looks inside: what a rule or an
    automation put there was gone from every list, and later from the disk. A phone's photos, uploads and scans were
    refused such a folder already."""
    _nas_folders()
    _folder("Shots.lrdata")
    said = lambda r: (r.status_code, r.json().get("detail"))
    no, library = (400, "The NAS keeps that folder for itself"), (400, "That's part of an app library (like a Lightroom catalog); changing it would break the app")
    auto = lambda folder: {"name": "A", "match": {"field": "name", "pattern": "flyer"}, "actions": {"folder": folder}}
    rule, robot = cl.post("/api/rules", json=_rule("Bills")).json(), cl.post("/api/automations", json=auto("Bills")).json()["id"]
    sid = _suggest(_file("In/Town hall/flyer 1.pdf"), "Bills/flyer 1.pdf")
    for folder, answer in [*((f, no) for f in NAS_OWN), ("Shots.lrdata/flyers", library), ("Shots.lrdata", library)]:
        assert said(cl.post("/api/rules", json=_rule(folder))) == answer, folder
        assert said(cl.put(f"/api/rules/{rule['id']}", json=_rule(folder))) == answer, folder
        assert said(cl.get(f"/api/suggestions/{sid}/rule", params={"folder": folder})) == answer, folder
        assert said(cl.post(f"/api/suggestions/{sid}/rule", json={"folder": folder})) == answer, folder
        assert said(cl.post("/api/automations", json=auto(folder))) == answer, folder
        assert said(cl.put(f"/api/automations/{robot}", json=auto(folder))) == answer, folder
        # nor by hand, in the box on the card
        assert said(cl.post(f"/api/suggestions/{sid}/approve", json={"to_path": folder + "/"})) == answer, folder
    assert cl.get("/api/rules").json() == [rule] and _waiting() == {"In/Town hall/flyer 1.pdf": "Bills/flyer 1.pdf"}
    assert [a["actions"]["folder"] for a in cl.get("/api/automations").json()] == ["Bills"]


@pytest.mark.parametrize("folder", NAS_OWN)
def test_a_rule_and_an_automation_saved_before_put_nothing_into_the_nass_own_folders(cl, monkeypatch, folder):
    from onenas import automations, config, db, intake, scanner
    monkeypatch.setattr(config, "AUTO_FILE", True)
    monkeypatch.setattr(config, "INBOX_FOLDER", "In")
    _nas_folders()
    rid = _old_rule(folder)
    _file("In/flyer from the school.pdf", b"%PDF-1.7 the only copy")
    card = _suggest(_file("In/flyer from the club.pdf", b"%PDF-1.7 another"), f"{folder}/flyer from the club.pdf", 1.0, "Rule: Flyers")        # made before the update
    here = ["In/flyer from the club.pdf", "In/flyer from the school.pdf"]
    assert cl.post(f"/api/rules/{rid}/apply").json() == {"matched": 2, "updated": 2, "suggested": 0}
    with db.connect() as c:
        assert intake.auto_file(c) == 0
    assert _on_disk("flyer") == here and cl.post(f"/api/suggestions/{card}/approve", json={}).status_code == 400
    # an automation, which moves files by itself, says why it didn't
    aid = cl.post("/api/automations", json={"name": "A", "match": {"field": "name", "pattern": "flyer"}, "actions": {"folder": "Bills"}}).json()["id"]
    _rows("UPDATE automations SET since = '2000-01-01', actions = jsonb_set(actions, '{folder}', to_jsonb(%s::text)) WHERE id = %s RETURNING id", folder, aid)
    with db.connect() as c:
        while automations.next_batch(c):
            pass
        scanner.scan(c)
    assert _on_disk("flyer") == here and sorted(r["path"] for r in _rows("SELECT path FROM items")) == here
    robot = cl.get("/api/automations").json()[0]
    assert {r["said"] for r in robot["recent"]} == {"no move: The NAS keeps that folder for itself"}
    # both are still listed, and can be switched off and given another folder
    rule = cl.get("/api/rules").json()[0]
    assert rule["target_folder"] == robot["actions"]["folder"] == folder
    assert cl.put(f"/api/rules/{rid}", json={**rule, "enabled": False}).json() == {**rule, "enabled": False}
    assert cl.put(f"/api/automations/{aid}", json={**robot, "enabled": False}).status_code == 200
    assert cl.put(f"/api/rules/{rid}", json={**rule, "target_folder": "Bills"}).json()["target_folder"] == "Bills"


def test_a_rule_cant_be_made_to_file_into_a_locked_folder(cl):
    """It was saved, and "Apply" found the files and suggested nothing, without a word why: Review can't put anything in
    a locked folder. Made from Review's "Always file files like this", it sent the waiting cards there as well, where
    Approve refuses each of them."""
    _folder("Vault/Inner")
    _folder("Bills")
    assert cl.post("/api/locked", json={"path": "Vault"}).status_code == 200
    said = lambda r: (r.status_code, r.json().get("detail"))
    no = (400, "That's in a locked folder")             # as Approve says it
    # in Rules: made, tried while it's typed, and changed
    assert said(cl.post("/api/rules", json=_rule("Vault/Inner", "water"))) == no
    assert said(cl.post("/api/rules/test", json=_rule("Vault/Inner", "water"))) == no
    assert said(cl.post("/api/rules", json=_rule("Vault", "water"))) == no
    rid = cl.post("/api/rules", json=_rule("Bills", "water")).json()["id"]
    assert said(cl.put(f"/api/rules/{rid}", json=_rule("Vault/Inner", "water"))) == no
    assert [r["target_folder"] for r in _rows("SELECT target_folder FROM rules")] == ["Bills"]
    # from Review: asked what the rule would be, and made
    a, b = _file("In/Water works/water 1.pdf"), _file("In/Water works/water 2.pdf")
    sa, sb = _suggest(a, "Bills/water 1.pdf"), _suggest(b, "Bills/water 2.pdf")
    assert said(cl.get(f"/api/suggestions/{sa}/rule", params={"folder": "Vault/Inner"})) == no
    assert said(cl.post(f"/api/suggestions/{sa}/rule", json={"folder": "Vault/Inner"})) == no
    assert _waiting() == {"In/Water works/water 1.pdf": "Bills/water 1.pdf", "In/Water works/water 2.pdf": "Bills/water 2.pdf"}
    assert len(_rows("SELECT 1 FROM rules")) == 1 and sb
    # nor by a link that leads into one, as Approve sees it
    os.symlink(_full("Vault/Inner"), _full("Shortcut"))
    assert said(cl.post("/api/rules", json=_rule("Shortcut/2026", "water"))) == no
    assert said(cl.post(f"/api/suggestions/{sa}/rule", json={"folder": "Shortcut"})) == no
    # a folder that isn't locked is taken as before
    assert cl.post(f"/api/suggestions/{sa}/rule", json={"folder": "Bills"}).status_code == 200


def test_a_rule_from_before_its_folder_was_locked_is_still_listed_and_can_be_changed(cl):
    _folder("Vault/Inner")
    _folder("Bills")
    old = cl.post("/api/rules", json=_rule("Vault/Inner", "water")).json()
    assert cl.post("/api/locked", json={"path": "Vault"}).status_code == 200
    assert [r["target_folder"] for r in cl.get("/api/rules").json()] == ["Vault/Inner"]
    # switched off and on, as the list's switch does it: the whole rule goes back
    for on in (False, True):
        r = cl.put(f"/api/rules/{old['id']}", json={**old, "enabled": on})
        assert r.status_code == 200 and (r.json()["enabled"], r.json()["target_folder"]) == (on, "Vault/Inner")
    assert cl.put(f"/api/rules/{old['id']}", json={**old, "pattern": "water bill"}).status_code == 200
    _file("In/water bill.pdf")
    # its form says how many files it matches, as soon as it opens and while it's changed: what's sent is all of the
    # rule, without its number
    form = {**{k: v for k, v in old.items() if k not in ("id", "created_at")}, "priority": "100"}
    assert cl.post("/api/rules/test", json={**form, "pattern": "water"}).json()["matched"] == 1
    r = cl.post("/api/rules/test", json={**form, "target_folder": "Vault"})
    assert (r.status_code, r.json()) == (400, {"detail": "That's in a locked folder"})                  # another locked one is still refused
    # it files nothing there, as before, and can be given a folder that isn't locked
    assert cl.post(f"/api/rules/{old['id']}/apply").json() == {"matched": 1, "updated": 1, "suggested": 0}
    assert cl.put(f"/api/rules/{old['id']}", json={**old, "target_folder": "Bills"}).json()["target_folder"] == "Bills"
    assert cl.post(f"/api/rules/{old['id']}/apply").json()["suggested"] == 1
    # and not the locked one again
    assert cl.put(f"/api/rules/{old['id']}", json={**old, "target_folder": "Vault/Inner"}).status_code == 400


def test_a_rule_whose_folder_leads_out_of_the_nas_isnt_saved_without_one(cl):
    """".." for its folder, or "../Bills": nothing is left of that once it's tidied, and the rule was saved with no
    folder and not a word. It then only tagged, and filed nothing."""
    _folder("Bills")
    said = lambda r: (r.status_code, r.json().get("detail"))
    no = (400, "The folder must be inside OneNAS")          # as an automation says it
    for typed in ("..", "../Bills", "../..", " ../ ", "."):
        assert said(cl.post("/api/rules", json=_rule(typed))) == no, typed
        assert said(cl.post("/api/rules/test", json=_rule(typed))) == no, typed
    assert _rows("SELECT 1 FROM rules") == []
    # an empty box still means a rule that files nowhere, and only tags
    for empty in ("", " ", "/", " / ", None):
        r = cl.post("/api/rules", json={**_rule(empty), "name": f"Tags only {empty!r}", "add_tags": ["flyer"]})
        assert r.status_code == 200 and r.json()["target_folder"] is None, empty
    # a rule that has a folder isn't left without one that way either
    rid = cl.post("/api/rules", json=_rule("Bills")).json()["id"]
    assert said(cl.put(f"/api/rules/{rid}", json=_rule(".."))) == no
    assert _rows("SELECT target_folder FROM rules WHERE id = %s", rid) == [{"target_folder": "Bills"}]
    assert cl.put(f"/api/rules/{rid}", json=_rule("")).json()["target_folder"] is None       # emptied on purpose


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


# ---------------------------------------------------------------- a Live Photo's video
def _live(name="IMG_0068", length="0:03", video=".MOV"):
    """A photo with its video of the same name beside it, as a phone leaves a Live Photo. Their numbers."""
    return _file(f"Y1/Trip/{name}.HEIC", b"the still"), _file(f"Y1/Trip/{name}{video}", b"the three seconds of video with sound", meta=Jsonb({"Length": length}))


def _marks(*ids):
    got = {r["id"]: (r["sensitive"], r["sensitive_by"]) for r in _rows("SELECT id, sensitive, sensitive_by FROM items WHERE id = ANY(%s)", list(ids))}
    return [got[i] for i in ids]


def _hides(cl, name, role="viewer"):
    """An account the owner made hide sensitive pictures."""
    uid = _account(cl, name, role)
    assert cl.put(f"/api/accounts/{uid}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    return _signin(name)


def test_a_live_photos_video_is_marked_and_unmarked_with_its_photo(cl):
    """Only the still was marked. Its three seconds of video, the same scene with sound, stayed in Browse and Search and
    played for an account made to hide such pictures; for one that blurs them it showed sharp."""
    photo, clip = _live()
    plain = _file("Y1/Trip/IMG_0001.jpg", b"a plain photo")
    poster, film = _file("Y1/Trip/Wedding.jpg", b"its poster"), _file("Y1/Trip/Wedding.mp4", b"the film", meta=Jsonb({"Length": "1:12:00"}))
    kid = _hides(cl, "Kid")
    _account(cl, "Mom")
    mom = _signin("Mom")
    browse = lambda who: {f["name"]: bool(f.get("sensitive")) for f in who.get("/api/browse", params={"path": "Y1/Trip"}).json()["files"]}
    found = lambda who: sorted(r["name"] for r in who.get("/api/search", params={"folder": "Y1/Trip"}).json()["results"])
    assert browse(cl)["IMG_0068.MOV"] is False and kid.get(f"/api/file/{clip}").status_code == 200

    assert cl.post(f"/api/items/{photo}/sensitive", json={"on": True}).json() == {"ok": True, "sensitive": True}
    assert _marks(photo, clip, plain, film) == [(True, "you"), (True, "photo"), (None, None), (None, None)]
    rest = ["IMG_0001.jpg", "Wedding.jpg", "Wedding.mp4"]
    assert sorted(browse(kid)) == rest and found(kid) == rest
    for i in (photo, clip):
        assert [kid.get(f"/api/{what}/{i}").status_code for what in ("file", "thumb", "items")] == [404, 404, 404]
    assert browse(mom) == {"IMG_0001.jpg": False, "IMG_0068.HEIC": True, "IMG_0068.MOV": True, "Wedding.jpg": False, "Wedding.mp4": False}
    # it's still the photo's video for who may see it
    assert next(f for f in mom.get("/api/browse", params={"path": "Y1/Trip"}).json()["files"] if f["id"] == photo)["live_id"] == clip
    # a film beside its poster is no photo's half
    assert cl.post(f"/api/items/{poster}/sensitive", json={"on": True}).status_code == 200 and _marks(film) == [(None, None)]
    # an account made to hide can't say it isn't sensitive after all, of either half
    for i in (photo, clip):
        assert kid.post(f"/api/items/{i}/sensitive", json={"on": False}).status_code in (403, 404)
    assert _marks(photo, clip) == [(True, "you"), (True, "photo")]
    # not sensitive after all: both again
    assert cl.post(f"/api/items/{photo}/sensitive", json={"on": False}).json() == {"ok": True, "sensitive": False}
    assert _marks(photo, clip) == [(False, "you"), (False, "you")] and kid.get(f"/api/file/{clip}").status_code == 200


def test_a_video_marked_on_its_own_stays_marked(cl):
    """Marked by itself beside a photo that isn't, it doesn't play from the photo, and what's said of the photo isn't said
    of it: saying the photo is fine doesn't bring the video back."""
    photo, clip = _live()
    ed = _hides(cl, "Ed", "editor")
    assert cl.post(f"/api/items/{clip}/sensitive", json={"on": True}).status_code == 200
    assert _marks(photo, clip) == [(None, None), (True, "you")]
    assert "live_id" not in cl.get(f"/api/items/{photo}").json()
    # Ed is made to hide such pictures and sees the photo, which isn't marked
    assert ed.post(f"/api/items/{photo}/sensitive", json={"on": False}).json() == {"ok": True, "sensitive": False}
    assert _marks(photo, clip) == [(False, "you"), (True, "you")] and ed.get(f"/api/file/{clip}").status_code == 404
    assert cl.post(f"/api/items/{photo}/sensitive", json={"on": False}).status_code == 200          # nor the owner's word
    assert _marks(photo, clip) == [(False, "you"), (True, "you")]
    # marked too, the photo plays it again. Then the photo is fine after all: that was said of the video by itself, and holds
    assert cl.post(f"/api/items/{photo}/sensitive", json={"on": True}).status_code == 200
    assert _marks(photo, clip) == [(True, "you"), (True, "you")] and cl.get(f"/api/items/{photo}").json()["live_id"] == clip
    assert cl.post(f"/api/items/{photo}/sensitive", json={"on": False}).status_code == 200
    assert _marks(photo, clip) == [(False, "you"), (True, "you")] and ed.get(f"/api/file/{clip}").status_code == 404
    # nor does the AI's own mark on a video go with a photo's
    late, moving = _live("IMG_0071")
    _rows("UPDATE items SET sensitive = true, sensitive_by = 'ai' WHERE id = %s RETURNING id", moving)
    for on in (True, False):
        assert cl.post(f"/api/items/{late}/sensitive", json={"on": on}).status_code == 200
        assert _marks(late, moving) == [(on, "you"), (True, "ai")]
    # said of the video itself, it's taken back
    assert cl.post(f"/api/items/{clip}/sensitive", json={"on": False}).status_code == 200
    assert _marks(photo, clip) == [(False, "you"), (False, "you")] and ed.get(f"/api/file/{clip}").status_code == 200


def test_a_video_that_two_photos_share_stays_marked_while_one_of_them_is(cl):
    """The HEIC and a JPEG made of it have one video between them. Saying that the JPEG is fine brought the video of the
    HEIC back, which was still marked."""
    heic, clip = _live()
    jpeg = _file("Y1/Trip/IMG_0068.jpg", b"the still, for a computer")
    kid = _hides(cl, "Kid")
    say = lambda i, on: cl.post(f"/api/items/{i}/sensitive", json={"on": on}).status_code
    assert say(heic, True) == say(jpeg, True) == 200 and _marks(heic, jpeg, clip) == [(True, "you"), (True, "you"), (True, "photo")]
    assert say(jpeg, False) == 200 and _marks(heic, jpeg, clip) == [(True, "you"), (False, "you"), (True, "photo")]
    assert [kid.get(f"/api/file/{i}").status_code for i in (heic, jpeg, clip)] == [404, 200, 404]
    assert say(heic, False) == 200 and _marks(heic, jpeg, clip) == [(False, "you"), (False, "you"), (False, "you")]
    assert kid.get(f"/api/file/{clip}").status_code == 200


def test_the_ai_marks_a_live_photos_video_with_its_photo(cl, monkeypatch):
    """Each half is looked at by itself, the video by one frame of it: the two answers needn't be the same."""
    from onenas import config, db, reading, sensitive
    monkeypatch.setattr(config, "SENSITIVE_CHECK", True)
    monkeypatch.setattr(reading, "ai", lambda: object())
    monkeypatch.setattr(sensitive, "_jpeg", lambda path, ext: open(path, "rb").read())
    monkeypatch.setattr(sensitive, "judge", lambda jpeg: jpeg == b"the still")

    def check(*ids):
        with db.connect() as c:
            db.set_state(c, "ai_ok", "1")
            c.execute("UPDATE items SET sensitive = NULL, sensitive_by = NULL WHERE id = ANY(%s)", (list(ids),))
            assert sensitive.next_batch(c, limit=len(ids)) == len(ids)
        return _marks(*ids)
    photo, clip = _live()
    assert check(photo, clip) == [(True, "ai"), (True, "photo")]           # the video is looked at first: it has the higher number
    late, early = _file("Y1/Trip/IMG_0070.MOV", b"the three seconds of video with sound", meta=Jsonb({"Length": "0:03"})), _file("Y1/Trip/IMG_0070.HEIC", b"the still")
    assert check(early, late) == [(True, "ai"), (True, "photo")]           # the photo first
    # and when somebody says that the photo is fine, it is for both
    assert cl.post(f"/api/items/{early}/sensitive", json={"on": False}).status_code == 200 and _marks(early, late) == [(False, "you"), (False, "you")]
    # a video that somebody said isn't sensitive stays as they said
    assert cl.post(f"/api/items/{clip}/sensitive", json={"on": False}).status_code == 200
    assert check(photo) == [(True, "ai")] and _marks(clip) == [(False, "you")]
    # a film beside its poster is judged by itself
    poster, film = _file("Y1/Trip/Wedding.HEIC", b"the still"), _file("Y1/Trip/Wedding.mp4", b"the film", meta=Jsonb({"Length": "1:12:00"}))
    assert check(poster, film) == [(True, "ai"), (False, "ai")]


def test_a_live_photo_whose_mark_goes_has_its_video_asked_about_too(cl, monkeypatch):
    """A marked photo was cropped, or another saved over it, and the AI takes its mark back. Its video was marked for the
    photo's sake alone: it stayed marked for good, out of the sight of the accounts that hide such pictures."""
    from onenas import config, db, reading, sensitive
    monkeypatch.setattr(config, "IMMICH_URL", "")
    monkeypatch.setattr(config, "SENSITIVE_CHECK", True)
    monkeypatch.setattr(reading, "ai", lambda: object())
    monkeypatch.setattr(sensitive, "_jpeg", lambda path, ext: open(path, "rb").read())
    monkeypatch.setattr(sensitive, "judge", lambda jpeg: False)

    def saved_over(photo, clip, by="photo"):          # as a scan leaves the photo (scanner.AGAIN)
        with db.connect() as c:
            db.set_state(c, "ai_ok", "1")
            db.set_state(c, "sensitive_follows_edits", "1")               # nothing else waits for a look here
            c.execute("UPDATE items SET sensitive = false, sensitive_by = 'ai' WHERE sensitive IS NULL")
            c.execute("UPDATE items SET sensitive = true, sensitive_by = CASE WHEN id = %s THEN 'changed' ELSE %s END WHERE id = ANY(%s)", (photo, by, [photo, clip]))

    def look():
        with db.connect() as c:
            return sensitive.next_batch(c, limit=1)
    photo, clip = _live()
    saved_over(photo, clip)
    assert look() == 1 and _marks(photo, clip) == [(False, "ai"), (True, "changed")]        # hidden until it has been looked at itself
    assert look() == 1 and _marks(photo, clip) == [(False, "ai"), (False, "ai")] and look() == 0
    # not while it's another photo's too, which is still marked (a HEIC with the JPEG made of it)
    jpeg = _file("Y1/Trip/IMG_0068.JPG", b"the still")
    saved_over(photo, clip)
    with db.connect() as c:
        c.execute("UPDATE items SET sensitive = true, sensitive_by = 'ai' WHERE id = %s", (jpeg,))
    assert look() == 1 and _marks(photo, clip, jpeg) == [(False, "ai"), (True, "photo"), (True, "ai")] and look() == 0
    # nor one that was marked by itself
    other, film = _live("IMG_0069")
    for by in ("ai", "you"):
        saved_over(other, film, by)
        assert look() == 1 and _marks(other, film) == [(False, "ai"), (True, by)] and look() == 0


def test_live_photos_marked_before_get_their_video_marked_once(cl):
    from onenas import db
    by_hand, by_ai, said_no, not_marked, both, said_yes = (_live(f"IMG_007{n}") for n in range(6))
    poster, film = _file("Y1/Trip/Wedding.jpg", b"its poster"), _file("Y1/Trip/Wedding.mp4", b"the film", meta=Jsonb({"Length": "1:12:00"}))
    with db.connect() as c:
        c.execute("UPDATE items SET sensitive = true, sensitive_by = 'you' WHERE id = ANY(%s)", ([by_hand[0], said_no[0], poster],))
        c.execute("UPDATE items SET sensitive = true, sensitive_by = 'ai' WHERE id = %s", (by_ai[0],))
        c.execute("UPDATE items SET sensitive = false, sensitive_by = 'ai' WHERE id = ANY(%s)", ([by_ai[1], not_marked[0], not_marked[1]],))
        c.execute("UPDATE items SET sensitive = false, sensitive_by = 'you' WHERE id = %s", (said_no[1],))
        c.execute("UPDATE items SET sensitive = true, sensitive_by = 'ai' WHERE id = ANY(%s)", ([*both, said_yes[0]],))
        c.execute("UPDATE items SET sensitive = true, sensitive_by = 'you' WHERE id = %s", (said_yes[1],))
        c.execute("DELETE FROM state WHERE key = 'migrated_live_sensitive'")           # as a NAS from before the update starts
    db.init()
    assert _marks(by_hand[1], by_ai[1], said_no[1], not_marked[1], film) == [(True, "photo"), (True, "photo"), (False, "you"), (False, "ai"), (None, None)]
    assert _marks(both[1], said_yes[1]) == [(True, "photo"), (True, "you")]
    assert _marks(by_hand[0], by_ai[0], not_marked[0]) == [(True, "you"), (True, "ai"), (False, "ai")]
    # once: what's said of a video by itself afterwards holds over the next start
    assert cl.post(f"/api/items/{by_ai[1]}/sensitive", json={"on": False}).status_code == 200
    with db.connect() as c:
        c.execute("UPDATE items SET sensitive = false, sensitive_by = 'ai' WHERE id = %s", (by_hand[1],))
    db.init()
    assert _marks(by_hand[1], by_ai[1]) == [(False, "ai"), (False, "you")]


# ---------------------------------------------------------------- the list of rules
def _a_disk_that_tells_capitals_apart(monkeypatch):
    """As a NAS's own disk does: users/dad isn't Users/Dad there. (A Mac's takes them for one.)"""
    from onenas import accounts
    monkeypatch.setattr(accounts.os.path, "samefile", lambda a, b: os.path.normpath(a) == os.path.normpath(b))


def test_the_list_of_rules_leaves_out_one_that_files_from_a_folder_the_account_cant_see(cl, monkeypatch):
    """A rule that files INTO a folder an account can't see was left out of its list. One that files what is IN such a
    folder was listed: Review's "Always file files like this" names it by that folder, "Users/Dad/Clinic letters →
    Bills", and matches on the folder's path."""
    _account(cl, "Mom")
    _account(cl, "Dad")
    _folder("Bills")
    _folder("Vault/Papers")
    assert cl.post("/api/locked", json={"path": "Vault"}).status_code == 200
    sid = _suggest(_file("Users/Dad/Clinic letters/result.pdf", b"%PDF-1.7"), "Bills/result.pdf")
    made = cl.post(f"/api/suggestions/{sid}/rule", json={})
    assert made.status_code == 200, made.text[:300]

    def rule(name, pattern, field="path", how="contains"):
        r = cl.post("/api/rules", json={"name": name, "field": field, "match_type": how, "pattern": pattern, "add_tags": ["seen"]})
        assert r.status_code == 200, r.text[:300]
    rule("Clinic", "Users/Dad/Clinic")                          # typed in Rules, without the / at its end
    rule("Dad's", "^Users/Dad/", how="regex")
    rule("Locked papers", "Vault/Papers/")
    rule("Receipts", "receipts")                                # a word that's looked for in the path
    rule("Mom's own", "Users/Mom/Scans/")
    rule("Acme", "Acme", field="any")                           # rules on words
    rule("Letters", "Users/Dad/Clinic letters", field="text")   # the words in a file, whatever they look like
    rule("PDFs", "pdf", how="ext")
    # a rule finds files whatever the capitals: typed in small letters it's the same folder
    rule("Dad's, small", "users/dad/clinic")
    rule("Locked, small", "vault/papers")
    rule("Mom's own, small", "users/mom/scans/")
    # as the form has it when nobody picks where to look, and as a regex may write it
    rule("Clinic, any", "Users/Dad/Clinic letters/", field="any")
    rule("Clinic, escaped", r"^Users\/Dad\/Clinic\ letters\/", how="regex")
    rule("Clinic, wherever", r"\bUsers/Dad/(Clinic|Bank)", field="any", how="regex")
    rule("Locked, one of two", "^(Scans|Vault/Papers)/", how="regex")
    rule("Night and day", "24/7", field="any")                  # words with a slash are words
    rule("Energy", r"\b(power|energy) (co|company)\b.*20\d\d/", field="any", how="regex")
    names = lambda who: sorted(r["name"] for r in who.get("/api/rules").json())
    plain = ["Acme", "Energy", "Letters", "Night and day", "PDFs", "Receipts"]
    dads, moms = ["Clinic", "Clinic, any", "Clinic, escaped", "Clinic, wherever", "Dad's", "Dad's, small", "Users/Dad/Clinic letters → Bills"], ["Mom's own", "Mom's own, small"]
    mom, dad = _signin("Mom"), _signin("Dad")
    for disk in ("this one", "one that tells capitals apart"):
        assert names(mom) == sorted([*plain, *moms]), disk
        assert names(dad) == sorted([*plain, *dads]), disk
        assert names(cl) == sorted([*plain, *dads, *moms, "Locked papers", "Locked, small", "Locked, one of two"]), disk
        _a_disk_that_tells_capitals_apart(monkeypatch)


# ---------------------------------------------------------------- Review's saved filters
def test_reviews_saved_filters_on_a_folder_an_account_cant_see_arent_given_to_it(cl, monkeypatch):
    """The household has one list of saved filters, and every account got all of it: also "Ann's tax papers", with the
    folder in Ann's private folder that it looks in. Saving sends the whole list back, so an account that isn't given
    one would otherwise delete it."""
    _account(cl, "Ann")
    _account(cl, "Bob")
    _account(cl, "Guest", "viewer")
    _folder("Vault/Papers")
    assert cl.post("/api/locked", json={"path": "Vault"}).status_code == 200
    unsure, anns, scans = {"name": "Unsure", "max": 0.7}, {"name": "Ann's tax papers", "by": "to", "src": "Users/Ann/Taxes 2025"}, {"name": "Scans", "src": "Scans"}
    locked, small = {"name": "Locked", "src": "Vault/Papers"}, {"name": "Ann's, small", "src": "users/ann"}       # it finds files whatever the capitals
    assert cl.put("/api/review/views", json=[unsure, anns, scans, locked, small]).json() == [unsure, anns, scans, locked, small]
    ann, bob, guest = _signin("Ann"), _signin("Bob"), _signin("Guest")
    views = lambda who: who.get("/api/review/views").json()
    for disk in ("this one", "one that tells capitals apart"):
        assert views(bob) == [unsure, scans] and views(guest) == [unsure, scans], disk
        assert views(ann) == [unsure, anns, scans, small], disk
        assert views(cl) == [unsure, anns, scans, locked, small], disk                  # the owner has all of them
        _a_disk_that_tells_capitals_apart(monkeypatch)

    # Bob saves one, as the pages do: the list he has and the new one. The ones he isn't given stay where they are
    bobs = {"name": "Bob's", "src": "Users/Bob/In"}
    assert bob.put("/api/review/views", json=[unsure, scans, bobs]).json() == [unsure, scans, bobs]
    assert views(cl) == [unsure, anns, scans, locked, small, bobs]
    assert views(ann) == [unsure, anns, scans, small] and views(guest) == [unsure, scans]
    # and deletes one
    assert bob.put("/api/review/views", json=[unsure, bobs]).json() == [unsure, bobs]
    assert views(cl) == [unsure, anns, bobs, locked, small]
    # one on a folder he can't see isn't kept for him, who would never be given it again
    assert bob.put("/api/review/views", json=[unsure, bobs, {"name": "Peek", "src": "Users/Ann/Taxes 2025"}]).json() == [unsure, bobs]
    assert views(cl) == [unsure, anns, bobs, locked, small]
    # white space around the folder is no way round that: Review finds the files without it
    spaced = [{"name": "Ann's, typed so", "src": " Users/Ann/Taxes 2025"}, {"name": "Locked, typed so", "src": "\tVault/Papers/ "}]
    assert cl.put("/api/review/views", json=[*views(cl), *spaced]).status_code == 200
    assert views(bob) == [unsure, bobs] and views(ann) == [unsure, anns, small, spaced[0]] and views(cl)[-2:] == spaced
    assert cl.put("/api/review/views", json=views(cl)[:-2]).json() == [unsure, anns, bobs, locked, small]
    # the list holds thirty in all, as before: the ones he isn't given count. One more is refused, in words
    more = [{"name": f"View {n}"} for n in range(26)]
    r = bob.put("/api/review/views", json=[unsure, bobs, *more])
    assert r.status_code == 400 and "room for 30 saved views" in r.json()["detail"] and views(bob) == [unsure, bobs]
    assert bob.put("/api/review/views", json=[unsure, bobs, *more[:25]]).json() == [unsure, bobs, *more[:25]]
    assert len(views(cl)) == 30 and [v for v in views(cl) if v in (anns, locked, small)] == [anns, locked, small]
    # the settings file carries all of them
    assert cl.post("/api/config-backup/export", json={}).json()["review_views"] == views(cl)
    # and the owner changes all of them
    assert cl.put("/api/review/views", json=[scans]).json() == [scans]
    assert views(cl) == [scans] and views(bob) == [scans] and views(ann) == [scans]


# ---------------------------------------------------------------- undoing a change made by asking
def _labels(*ids):
    return {r["id"]: (r["tags"], r["category"]) for r in _rows("SELECT id, tags, category FROM items WHERE id = ANY(%s)", list(ids))}


def _ask(who, text):
    """Asks for a change and has it made. What Ask answers: how many files, and the change's number."""
    ids = who.post("/api/ask/plan", json={"text": text}).json()["action"]["ids"]
    return who.post("/api/ask/apply", json={"text": text, "ids": ids}).json()


def test_undoing_a_change_made_by_asking_leaves_a_picture_the_account_hides_as_it_is(cl):
    """What is out of an account's sight stays as it is when it undoes a change, and can be taken back by who may see
    it. That went by the folder only: a picture marked sensitive since, which the account is made to hide, lost its
    tag or its category all the same, and was counted: "2 undone" to an account that sees one file."""
    night = _file("Shots/night.jpg", title="Duke beach night", text_content="Duke receipt")
    bill = _file("Bills/duke.pdf", title="Duke bill", text_content="Duke bill")
    kid_id = _account(cl, "Kid")
    kid = _signin("Kid")
    tagged = _ask(kid, "tag everything from Duke as power")
    filed = _ask(kid, "set the category of everything from Duke to Home")
    assert (tagged["done"], filed["done"]) == (2, 2) and _labels(night, bill) == {night: (["power"], "Home"), bill: (["power"], "Home")}
    # the owner marks the picture, and has Kid's account hide such pictures
    assert cl.post(f"/api/items/{night}/sensitive", json={"on": True}).status_code == 200
    assert cl.put(f"/api/accounts/{kid_id}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    assert kid.get(f"/api/items/{night}").status_code == 404
    undo = lambda who, did: who.post(f"/api/ask/actions/{did['action_id']}/undo").json()
    # Kid takes both changes back: the file it sees goes back, and is the one that's counted
    assert undo(kid, tagged) == {"undone": 1, "skipped": []} and undo(kid, filed) == {"undone": 1, "skipped": []}
    assert _labels(night, bill) == {night: (["power"], "Home"), bill: ([], None)}
    assert undo(kid, tagged) == {"undone": 0, "skipped": []}                    # nor at a second go
    assert _labels(night)[night] == (["power"], "Home")
    # the picture's part is still there to be taken back, by who may see it
    assert undo(cl, tagged) == {"undone": 1, "skipped": []} and undo(cl, filed) == {"undone": 1, "skipped": []}
    assert _labels(night, bill) == {night: ([], None), bill: ([], None)}
    assert cl.post(f"/api/ask/actions/{tagged['action_id']}/undo").status_code == 404      # all of it is undone now


def test_the_owner_undoes_all_of_a_change_made_by_asking_sensitive_pictures_too(cl):
    night = _file("Shots/night.jpg", title="Duke beach night", text_content="Duke receipt")
    bill = _file("Bills/duke.pdf", title="Duke bill", text_content="Duke bill")
    tagged = _ask(cl, "tag everything from Duke as power")
    assert cl.post(f"/api/items/{night}/sensitive", json={"on": True}).status_code == 200
    assert cl.post(f"/api/ask/actions/{tagged['action_id']}/undo").json() == {"undone": 2, "skipped": []}
    assert _labels(night, bill) == {night: ([], None), bill: ([], None)}
    assert cl.post(f"/api/ask/actions/{tagged['action_id']}/undo").status_code == 404
    # also while they hide such pictures by an option of their own, and so does anybody else who does: the change was theirs,
    # and the page offers its Undo once. Left out, the tag stayed on the picture, and was there when they had it shown again
    _account(cl, "Mom")
    for who in (cl, _signin("Mom")):
        assert cl.post(f"/api/items/{night}/sensitive", json={"on": False}).status_code == 200
        tagged = _ask(who, "tag everything from Duke as power")
        assert tagged["done"] == 2 and cl.post(f"/api/items/{night}/sensitive", json={"on": True}).status_code == 200
        assert who.put("/api/prefs", json={"photos.sensitive": "hide"}).status_code == 200
        assert who.get(f"/api/file/{night}").status_code == 404
        assert who.post(f"/api/ask/actions/{tagged['action_id']}/undo").json() == {"undone": 2, "skipped": []}
        assert _labels(night, bill) == {night: ([], None), bill: ([], None)}
        assert who.post(f"/api/ask/actions/{tagged['action_id']}/undo").status_code == 404


# ---------------------------------------------------------------- the add-ons' lists and zip files
MOMS = b"%PDF-1.4 MOM'S OWN PAPER, wages 81234.00, serial number: SN-MOM-12345"
YEAR = 2025


@pytest.fixture()
def ad(tmp_path, monkeypatch):
    """As `cl`, with Taxes, Rentals, Household, Vehicles and Travel added. Mom and Ed may change things, Kid may look, and
    Hid is made to hide sensitive pictures."""
    reset_db()
    t = client(addons=("rentals", "taxes", "household", "vehicles", "travel"))
    from onenas import config
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    _account(t, "Mom")
    _account(t, "Ed")
    _account(t, "Kid", "viewer")
    assert t.put(f"/api/accounts/{_account(t, 'Hid', 'viewer')}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    return t


def _doc(rel, body=b"%PDF-1.4 a paper of the household's", on=(YEAR, 6, 1), **cols):
    return _file(rel, body, title=os.path.splitext(os.path.basename(rel))[0], doc_date=date(*on), **cols)


def _zipped(r):
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/zip"), r.text[:300]
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        return {n: z.read(n) for n in z.namelist()}


def _nothing_of_moms(*replies):
    """Not her folder, a file's name, what's read off it, or the file itself, in any of these replies."""
    for r in replies:
        body = b"\n".join(_zipped(r).values()) if r.headers.get("content-type", "").startswith("application/zip") else r.content
        assert r.status_code == 200, r.text[:300]
        for told in (b"Users/Mom", b"Acme", b"81234", b"SN-MOM", b"MOM'S OWN", b"Ally", b"tenant of Mom"):
            assert told not in body, (str(r.url), told)


def test_the_tax_page_and_its_zip_hold_only_what_the_account_may_see(ad):
    """The tax page and its zip went through every file on the NAS. A look-only account got the names, senders and
    amounts of the tax papers in Mom's private folder, and in the zip the papers themselves."""
    _doc("Users/Mom/Taxes/W-2 2025 Acme.pdf", MOMS, on=(YEAR, 12, 31), doc_type="W-2", correspondent="Acme Corp", amount=81234)
    _doc("Users/Mom/Taxes/1099-INT 2024 Ally.pdf", MOMS + b" 2", on=(YEAR, 1, 20), doc_type="1099", correspondent="Ally Bank")     # for the year before
    _doc("Users/Mom/House/Rent payment 12 Oak St April.pdf", MOMS + b" 3", on=(YEAR, 4, 1), doc_type="receipt", correspondent="A tenant of Mom", amount=1500)
    _doc("Papers/W-2 2025 Globex.pdf", on=(YEAR, 12, 30), doc_type="W-2", correspondent="Globex", amount=50000)
    _doc("Papers/Rent payment 12 Oak St March.pdf", on=(YEAR, 3, 5), doc_type="receipt", amount=900)
    _doc("Papers/1098 2025 mortgage.jpg", b"a photo of it", on=(YEAR, 12, 1), doc_type="1098", sensitive=True)
    pid = ad.post("/api/properties", json={"name": "Oak", "keywords": ["12 Oak St"]}).json()["id"]
    page = lambda who: who.get(f"/api/taxes/{YEAR}").json()
    docs = lambda who: sorted(d["name"] for g in page(who)["groups"] for d in g["docs"])
    kid, hid, mom = _signin("Kid"), _signin("Hid"), _signin("Mom")

    assert docs(kid) == ["1098 2025 mortgage.jpg", "W-2 2025 Globex.pdf"] and page(kid)["count"] == 2
    assert page(kid)["missing"] == []                           # the 1099 that came last year is Mom's own
    assert page(kid)["rentals"] == [{"id": pid, "name": "Oak", "income": 900.0, "expenses": 0.0, "net": 900.0}]
    assert docs(hid) == ["W-2 2025 Globex.pdf"]                 # nor a sensitive picture, for an account that hides those
    inside = _zipped(kid.get(f"/api/taxes/{YEAR}/zip"))
    assert sorted(inside) == ["1098 mortgage interest or tuition/1098 2025 mortgage.jpg", "README.txt",
                              "Rental property/Oak 2025 income and expenses.csv", "W-2 wages/W-2 2025 Globex.pdf"]
    _nothing_of_moms(kid.get(f"/api/taxes/{YEAR}"), kid.get(f"/api/taxes/{YEAR}/zip"), hid.get(f"/api/taxes/{YEAR}"), hid.get(f"/api/taxes/{YEAR}/zip"))
    # Mom has her own with the household's, and the owner has everything
    for who in (mom, ad):
        assert docs(who) == ["1098 2025 mortgage.jpg", "W-2 2025 Acme.pdf", "W-2 2025 Globex.pdf"]
        assert [m["from"] for m in page(who)["missing"]] == ["Ally Bank"] and page(who)["rentals"][0]["income"] == 2400.0
        inside = _zipped(who.get(f"/api/taxes/{YEAR}/zip"))
        assert inside["W-2 wages/W-2 2025 Acme.pdf"] == MOMS and b"Ally Bank" in inside["README.txt"]


def test_a_propertys_page_export_report_and_leases_hold_only_what_the_account_may_see(ad):
    """A property gathers the files in its folders and the ones with its words in them, wherever they are: also in
    somebody's private folder. Its page, its year as a zip, its report and "Find leases" gave those to every account."""
    _doc("Users/Mom/House/Lease 12 Oak St.pdf", MOMS, on=(YEAR, 3, 1), doc_type="lease", correspondent="A tenant of Mom", amount=1500,
         text_content="Lease for 12 Oak St, rent 1500")
    _doc("Users/Mom/House/Rent payment 12 Oak St April.pdf", MOMS + b" 2", on=(YEAR, 4, 1), doc_type="receipt", amount=1500)
    _doc("Papers/Lease 12 Oak St Unit B.pdf", on=(YEAR, 2, 1), doc_type="lease", text_content="Lease for 12 Oak St, unit B")
    _doc("Papers/Rent payment 12 Oak St March.pdf", on=(YEAR, 3, 5), doc_type="receipt", amount=900)
    _doc("Papers/12 Oak St front.jpg", b"a photo of the house", on=(YEAR, 5, 1), sensitive=True)
    pid = ad.post("/api/properties", json={"name": "Oak", "keywords": ["12 Oak St"]}).json()["id"]
    kid, hid, ed, mom = _signin("Kid"), _signin("Hid"), _signin("Ed"), _signin("Mom")
    at = f"/api/properties/{pid}"
    year = {"year": YEAR}
    listed = lambda who: who.get("/api/properties").json()[0]["n"]
    names = lambda who: sorted(i["name"] for b in who.get(at, params=year).json()["buckets"] for i in b["items"])
    ours = ["12 Oak St front.jpg", "Lease 12 Oak St Unit B.pdf", "Rent payment 12 Oak St March.pdf"]
    moms = ["Lease 12 Oak St.pdf", "Rent payment 12 Oak St April.pdf"]

    assert (listed(kid), names(kid), kid.get(at).json()["total"]) == (3, ours, 3)
    assert (listed(hid), names(hid)) == (2, ours[1:])           # nor a sensitive picture, for an account that hides those
    report = kid.get(at + "/report", params=year).json()
    assert (report["income"], report["documents"], report["unsorted"]) == (900.0, 3, [])
    assert kid.get(at + "/units", params=year).json()["rent_roll"]["total"] == 900.0
    inside = _zipped(kid.get(at + "/export", params=year))
    assert sorted(n.rsplit("/", 1)[1] for n in inside) == sorted([*ours, "summary.csv"])
    found = ed.post(at + "/units/find").json()
    assert ([s["document"] for s in found["suggestions"]], found["leases_found"]) == (["Lease 12 Oak St Unit B"], 1)
    _nothing_of_moms(kid.get("/api/properties"), kid.get(at), kid.get(at, params=year), kid.get(at + "/report", params=year),
                     kid.get(at + "/report", params={**year, "format": "csv"}), kid.get(at + "/export", params=year),
                     kid.get(at + "/units", params=year), ed.post(at + "/units/find"))
    # Mom has her own with the household's, and the owner has everything
    for who in (mom, ad):
        assert (listed(who), names(who)) == (5, sorted(ours + moms))
        assert who.get(at + "/report", params=year).json()["income"] == 2400.0
        assert who.get(at + "/units", params=year).json()["rent_roll"]["total"] == 2400.0
        inside = _zipped(who.get(at + "/export", params=year))
        assert MOMS in inside.values() and b"Users/Mom/House/Lease 12 Oak St.pdf" in inside[f"Oak {YEAR}/summary.csv"]
    assert [s["document"] for s in ad.post(at + "/units/find").json()["suggestions"]] == ["Lease 12 Oak St", "Lease 12 Oak St Unit B"]


def test_a_propertys_folders_that_arent_there_for_an_account_arent_named_to_it(ad):
    """A property's page says where its documents come from, folder by folder, and the list and the report carry the
    same. A folder in Mom's private folder, or in a locked one, was named to every account that way."""
    folders = ["Rentals/Oak", "Users/Mom/House", "Vault/Deeds"]
    for rel in folders:
        _folder(rel)
    pid = ad.post("/api/properties", json={"name": "Oak", "folders": folders, "keywords": ["12 Oak St"]}).json()["id"]
    assert ad.post("/api/locked", json={"path": "Vault"}).status_code == 200
    at = f"/api/properties/{pid}"
    told = lambda who: [who.get("/api/properties").json()[0]["folders"], who.get(at).json()["property"]["folders"],
                        who.get(at + "/report", params={"year": YEAR}).json()["property"]["folders"]]
    assert told(_signin("Kid")) == [["Rentals/Oak"]] * 3
    assert told(_signin("Mom")) == [["Rentals/Oak", "Users/Mom/House"]] * 3
    # the owner is told all of them, and the form, which sends them back, keeps them
    assert told(ad) == [folders] * 3
    assert ad.put(at, json={"name": "Oak house", "folders": ", ".join(told(ad)[1]), "keywords": ["12 Oak St"]}).json()["folders"] == folders


def test_the_inventory_gives_and_takes_only_files_the_account_may_see(ad):
    """A thing in the inventory has its receipts and photos by their numbers. Whatever the number named was given to
    every account: the file's folder and name in the list, the file itself in the claim pack, and what's read off
    any file by "Add to inventory"."""
    receipt = _doc("Papers/Receipt TV.pdf", doc_type="receipt", correspondent="The TV shop", amount=700)
    photo = _doc("Papers/TV in the den.jpg", b"a photo of it", sensitive=True)
    moms = _doc("Users/Mom/Receipts/W-2 2025 Acme.pdf", MOMS, doc_type="W-2", correspondent="Acme Corp", amount=81234,
                text_content="Wages 81234.00 serial number: SN-MOM-12345")
    moms2 = _doc("Users/Mom/Receipts/Another of Acme.pdf", MOMS + b" 2")
    tv = ad.post("/api/inventory", json={"name": "TV", "price": 700, "files": [receipt, moms, photo]}).json()["id"]
    kid, hid, ed, mom = _signin("Kid"), _signin("Hid"), _signin("Ed"), _signin("Mom")
    files = lambda who: [f["name"] for f in who.get("/api/inventory").json()["items"][0]["file_rows"]]
    pack = lambda who: sorted(n.rsplit("/", 1)[-1] for n in _zipped(who.get("/api/inventory/claim.zip")))

    assert files(kid) == ["Receipt TV.pdf", "TV in the den.jpg"] and files(ed) == files(kid)
    assert files(hid) == ["Receipt TV.pdf"]                      # nor a sensitive picture, for an account that hides those
    assert pack(kid) == ["Home inventory.csv", "Receipt TV.pdf", "TV in the den.jpg"] and pack(hid) == ["Home inventory.csv", "Receipt TV.pdf"]
    _nothing_of_moms(kid.get("/api/inventory"), kid.get("/api/inventory/export.csv"), kid.get("/api/inventory/claim.zip"),
                     ed.get("/api/inventory"), hid.get("/api/inventory/claim.zip"))
    for who in (mom, ad):
        assert files(who) == ["Receipt TV.pdf", "W-2 2025 Acme.pdf", "TV in the den.jpg"]
        assert pack(who) == ["Home inventory.csv", "Receipt TV.pdf", "TV in the den.jpg", "W-2 2025 Acme.pdf"]
        assert b"W-2 2025 Acme.pdf" in who.get("/api/inventory/export.csv").content
    # "Add to inventory" reads a file the account has open, and no other
    assert [who.get(f"/api/inventory/from/{moms}").status_code for who in (kid, ed, hid, mom, ad)] == [404, 404, 404, 200, 200]
    assert [who.get(f"/api/inventory/from/{photo}").status_code for who in (kid, hid)] == [200, 404]
    assert mom.get(f"/api/inventory/from/{moms}").json()["serial"] == "SN-MOM-12345"
    # a file is linked by who may see it
    assert ed.post("/api/inventory", json={"name": "Thing", "files": [moms]}).status_code == 404
    assert ed.post("/api/inventory", json={"name": "Thing", "files": [receipt]}).status_code == 200
    assert mom.post("/api/inventory", json={"name": "Mom's", "files": [moms]}).status_code == 200
    assert ed.put(f"/api/inventory/{tv}", json={"files": [receipt, moms, photo, moms2]}).status_code == 404
    kept = lambda: _rows("SELECT files FROM inventory WHERE id = %s", tv)[0]["files"]
    assert kept() == [receipt, moms, photo]
    # the page sends an item's files back as it got them: the ones linked already stay, whoever saves
    assert ed.put(f"/api/inventory/{tv}", json={"notes": "In the den", "files": [receipt, moms, photo]}).status_code == 200
    assert hid.get("/api/inventory").json()["items"][-1]["files"] == [receipt, moms, photo] and kept() == [receipt, moms, photo]


def test_a_receipt_an_account_cant_see_isnt_told_by_a_service_entry_or_an_upkeep_job(ad):
    """A service entry and a done upkeep job name their receipt by its number. An editor could name any file, and the
    vehicle's page then told where it is; the upkeep job's history told the folder and the name."""
    moms = _doc("Users/Mom/Divorce/Settlement with Bob 2026.pdf", MOMS)
    moms2 = _doc("Users/Mom/Divorce/Another.pdf", MOMS + b" 2")
    ours = _doc("Papers/Brakes Honda.pdf", doc_type="receipt", amount=300, text_content="Honda Civic ABC-1234 brakes")
    photo = _doc("Papers/Honda Civic ABC-1234.jpg", b"a photo of it", sensitive=True, text_content="Honda Civic ABC-1234")
    vid = ad.post("/api/vehicles", json={"name": "Honda", "plate": "ABC-1234"}).json()["id"]
    kid, hid, ed, mom = _signin("Kid"), _signin("Hid"), _signin("Ed"), _signin("Mom")
    at = f"/api/vehicles/{vid}"
    log = lambda who: {s["what"]: (s["item_id"], s["receipt_path"]) for s in who.get(at).json()["service"]}

    # an editor names a file as a receipt: one it may see
    assert ed.post(at + "/service", json={"what": "Oil change", "item_id": moms}).status_code == 404
    assert ed.post(at + "/service", json={"what": "Oil change", "item_id": 987654321}).status_code == 404
    assert ed.post(at + "/service", json={"what": "Brakes", "item_id": ours}).status_code == 200
    sid = mom.post(at + "/service", json={"what": "Tires", "item_id": moms}).json()["id"]
    assert ad.post(at + "/service", json={"what": "Wash", "item_id": photo}).status_code == 200
    # and a receipt that isn't for the account isn't named to it
    for who in (ed, kid):
        assert log(who) == {"Brakes": (ours, "Papers/Brakes Honda.pdf"), "Tires": (None, None), "Wash": (photo, "Papers/Honda Civic ABC-1234.jpg")}
    assert log(hid)["Wash"] == (None, None) and log(hid)["Tires"] == (None, None)
    for who in (mom, ad):
        assert log(who)["Tires"] == (moms, "Users/Mom/Divorce/Settlement with Bob 2026.pdf")
    # the entry is changed by who can't see its receipt, and keeps it; another one is as for a new entry
    assert ed.put(f"/api/vehicle-service/{sid}", json={"notes": "All four", "item_id": moms}).status_code == 200
    assert ed.put(f"/api/vehicle-service/{sid}", json={"item_id": moms2}).status_code == 404
    assert log(mom)["Tires"] == (moms, "Users/Mom/Divorce/Settlement with Bob 2026.pdf")
    # the documents that mention the car: not a sensitive picture, for an account that hides those
    mention = lambda who: sorted(d["name"] for d in who.get(at).json()["documents"])
    assert mention(kid) == ["Brakes Honda.pdf", "Honda Civic ABC-1234.jpg"] and mention(hid) == ["Brakes Honda.pdf"]

    # the same for an upkeep job that was done, with its invoice
    job = ad.post("/api/upkeep", json={"name": "Service the boiler", "every_months": 12}).json()["id"]
    assert mom.post(f"/api/upkeep/{job}/done", json={"cost": 120, "item_id": moms}).status_code == 200
    assert ad.post(f"/api/upkeep/{job}/done", json={"cost": 80, "item_id": photo, "done_on": "2026-01-05"}).status_code == 200
    done = lambda who: [(float(e["cost"]), e["item_id"], e["path"], e["file_name"]) for e in who.get(f"/api/upkeep/{job}/log").json()]
    assert sorted(done(kid)) == [(80.0, photo, "Papers/Honda Civic ABC-1234.jpg", "Honda Civic ABC-1234.jpg"), (120.0, None, None, None)]
    assert sorted(done(hid), key=str) == [(120.0, None, None, None), (80.0, None, None, None)]
    assert (120.0, moms, "Users/Mom/Divorce/Settlement with Bob 2026.pdf", "Settlement with Bob 2026.pdf") in done(ad) and done(ad) == done(mom)
    _nothing_of_moms(ed.get(at), kid.get(at), kid.get(f"/api/upkeep/{job}/log"))


def test_a_trips_bookings_hold_only_what_the_account_may_see(ad):
    """Trips left out what's in somebody's private folder already, and not a sensitive picture for an account that's made
    to hide those: it was named among the bookings, and among those found by their date (by the place it wasn't)."""
    moms = _doc("Users/Mom/Hotel confirmation, with Bob.pdf", MOMS, on=(YEAR, 6, 2))
    ours = _doc("Papers/Flight confirmation.pdf")
    photo = _doc("Papers/Beach hotel confirmation.jpg", b"a photo of it", sensitive=True, on=(YEAR, 6, 3))
    tid = ad.post("/api/trips", json={"name": "Summer", "destination": "Lisbon", "starts": f"{YEAR}-07-01", "ends": f"{YEAR}-07-10"}).json()["id"]
    kid, hid, ed, mom = _signin("Kid"), _signin("Hid"), _signin("Ed"), _signin("Mom")
    at = f"/api/trips/{tid}"
    found = lambda who: sorted(d["item_id"] for d in who.get(at + "/find").json())
    booked = lambda who: sorted(b["title"] for g in who.get(at).json()["groups"] for b in g["bookings"])
    assert (found(ad), found(mom), found(kid), found(hid)) == (sorted([moms, ours, photo]),) * 2 + (sorted([ours, photo]), [ours])
    # a booking is made of a document by somebody who may see it
    assert ed.post(at + "/bookings", json={"item_id": moms}).status_code == 404
    assert ed.post(at + "/bookings", json={"item_id": 987654321}).status_code == 404
    for who, i in ((mom, moms), (ed, ours), (ed, photo)):
        assert who.post(at + "/bookings", json={"item_id": i}).json()["item_id"] == i
    assert ed.post(at + "/bookings", json={"title": "The night train", "kind": "train"}).status_code == 200        # by hand, without one
    assert booked(ad) == booked(mom) == ["Beach hotel confirmation", "Flight confirmation", "Hotel confirmation, with Bob", "The night train"]
    assert booked(kid) == booked(ed) == ["Beach hotel confirmation", "Flight confirmation", "The night train"]
    assert booked(hid) == ["Flight confirmation", "The night train"]
    _nothing_of_moms(ed.get(at), kid.get(at), kid.get(at + "/find"))


# ---------------------------------------------------------------- the Resumes page
@pytest.fixture()
def rs(tmp_path, monkeypatch):
    """The owner, with the Resumes add-on."""
    reset_db()
    t = client(addons=("resumes",))
    from onenas import config
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    return t


def _resumes(rs):
    """A resume, a newer one and a cover letter; the last two are marked sensitive. Their numbers."""
    plain = _file("Jobs/Resume - Ann Lee 2024.pdf", title="Resume - Ann Lee", doc_type="resume", doc_date=date(2024, 3, 1))
    marked = _file("Jobs/Resume - Ann Lee 2025.pdf", title="Resume - Ann Lee", doc_type="resume", doc_date=date(2025, 6, 1))
    cover = _file("Jobs/Cover letter Acme.pdf", title="Cover letter for Acme", doc_type="letter", doc_date=date(2025, 6, 2))
    for i in (marked, cover):
        assert rs.post(f"/api/items/{i}/sensitive", json={"on": True}).status_code == 200
    return plain, marked, cover


def _listed(rs):
    return [x for p in rs.get("/api/resumes").json()["people"] for x in [*p["resumes"], *p["covers"]]]


def test_the_list_of_resumes_says_which_are_marked_sensitive(rs):
    """The page draws each one's small picture, and wasn't told which files somebody marked: it drew them sharp where
    Browse blurs them until tapped."""
    plain, marked, cover = _resumes(rs)
    assert {x["item_id"]: x.get("sensitive") for x in _listed(rs)} == {plain: False, marked: True, cover: True}


def test_the_list_of_resumes_leaves_out_what_the_owner_chose_not_to_be_shown(rs):
    """Sensitive pictures hidden, in the owner's own options: Browse and Search leave such files out, and here they
    were listed with their names and folders."""
    plain, marked, cover = _resumes(rs)
    assert rs.put("/api/prefs", json={"photos.sensitive": "hide"}).status_code == 200
    assert [(x["item_id"], x["current"]) for x in _listed(rs)] == [(plain, True)]      # the newest of those listed is the current one
    # shown again, blurred: they are back as they were
    assert rs.put("/api/prefs", json={"photos.sensitive": "blur"}).status_code == 200
    assert [(x["item_id"], x["current"]) for x in _listed(rs)] == [(marked, True), (plain, False), (cover, False)]


def test_an_application_keeps_the_resume_it_was_sent_with_while_the_list_leaves_it_out(rs):
    """The form offered the resumes of the list, and sent "none" for one that isn't there. With a resume left out of
    the list for who hides such files, every Save of the application took it off, and nothing said so. The form offers the
    one that's set as well (test_fixes_z8.py), so what it sends is what was chosen, and "none" means none."""
    plain, marked, cover = _resumes(rs)
    job = rs.post("/api/job-apps", json={"company": "Acme", "resume_id": marked, "cover_id": cover}).json()
    sent = lambda r: (r.json()["resume_id"], r.json()["cover_id"])
    save = lambda **what: rs.put(f"/api/job-apps/{job['id']}", json={"company": "Acme", **what})
    assert rs.put("/api/prefs", json={"photos.sensitive": "hide"}).status_code == 200
    assert sorted(x["item_id"] for x in _listed(rs)) == [plain]
    kept = next(a for a in rs.get("/api/job-apps").json()["apps"] if a["id"] == job["id"])        # what the form fills its boxes from
    assert (kept["resume_id"], kept["cover_id"]) == (marked, cover) and kept["resume_name"] and kept["cover_name"]
    r = save(status="interview", resume_id=kept["resume_id"], cover_id=kept["cover_id"])
    assert r.json()["status"] == "interview" and sent(r) == (marked, cover)
    # another one is picked in its place, or none: also while the marked ones are hidden
    assert sent(save(resume_id=plain)) == (plain, cover)
    assert sent(save(resume_id=None, cover_id=None)) == (None, None)
