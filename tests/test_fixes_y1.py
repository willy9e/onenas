"""Fixes to what an account is shown that isn't its own, and to where a filing rule may put files: people and their
names, the list of rules, Review's saved filters, a Live Photo's video, the add-ons' lists and zip files."""
import os
import time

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
    assert _marks(photo, clip, plain, film) == [(True, "you"), (True, "you"), (None, None), (None, None)]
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
    assert _marks(photo, clip) == [(True, "you"), (True, "you")]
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
    # marking the photo takes the video in, and then they are one again
    assert cl.post(f"/api/items/{photo}/sensitive", json={"on": True}).status_code == 200
    assert _marks(photo, clip) == [(True, "you"), (True, "you")] and cl.get(f"/api/items/{photo}").json()["live_id"] == clip
    assert cl.post(f"/api/items/{photo}/sensitive", json={"on": False}).status_code == 200
    assert _marks(photo, clip) == [(False, "you"), (False, "you")]
    # and what's said of the video is said of it alone
    assert cl.post(f"/api/items/{clip}/sensitive", json={"on": True}).status_code == 200
    assert _marks(photo, clip) == [(False, "you"), (True, "you")]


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
    assert check(photo, clip) == [(True, "ai"), (True, "ai")]              # the video is looked at first: it has the higher number
    late, early = _file("Y1/Trip/IMG_0070.MOV", b"the three seconds of video with sound", meta=Jsonb({"Length": "0:03"})), _file("Y1/Trip/IMG_0070.HEIC", b"the still")
    assert check(early, late) == [(True, "ai"), (True, "ai")]              # the photo first
    # a video that somebody said isn't sensitive stays as they said
    assert cl.post(f"/api/items/{clip}/sensitive", json={"on": False}).status_code == 200
    assert check(photo) == [(True, "ai")] and _marks(clip) == [(False, "you")]
    # a film beside its poster is judged by itself
    poster, film = _file("Y1/Trip/Wedding.HEIC", b"the still"), _file("Y1/Trip/Wedding.mp4", b"the film", meta=Jsonb({"Length": "1:12:00"}))
    assert check(poster, film) == [(True, "ai"), (False, "ai")]


def test_live_photos_marked_before_get_their_video_marked_once(cl):
    from onenas import db
    by_hand, by_ai, said_no, not_marked = (_live(f"IMG_007{n}") for n in range(4))
    poster, film = _file("Y1/Trip/Wedding.jpg", b"its poster"), _file("Y1/Trip/Wedding.mp4", b"the film", meta=Jsonb({"Length": "1:12:00"}))
    with db.connect() as c:
        c.execute("UPDATE items SET sensitive = true, sensitive_by = 'you' WHERE id = ANY(%s)", ([by_hand[0], said_no[0], poster],))
        c.execute("UPDATE items SET sensitive = true, sensitive_by = 'ai' WHERE id = %s", (by_ai[0],))
        c.execute("UPDATE items SET sensitive = false, sensitive_by = 'ai' WHERE id = ANY(%s)", ([by_ai[1], not_marked[0], not_marked[1]],))
        c.execute("UPDATE items SET sensitive = false, sensitive_by = 'you' WHERE id = %s", (said_no[1],))
        c.execute("DELETE FROM state WHERE key = 'migrated_live_sensitive'")           # as a NAS from before the update starts
    db.init()
    assert _marks(by_hand[1], by_ai[1], said_no[1], not_marked[1], film) == [(True, "you"), (True, "ai"), (False, "you"), (False, "ai"), (None, None)]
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
    names = lambda who: sorted(r["name"] for r in who.get("/api/rules").json())
    plain = ["Acme", "Letters", "PDFs", "Receipts"]
    dads, moms = ["Clinic", "Dad's", "Dad's, small", "Users/Dad/Clinic letters → Bills"], ["Mom's own", "Mom's own, small"]
    mom, dad = _signin("Mom"), _signin("Dad")
    for disk in ("this one", "one that tells capitals apart"):
        assert names(mom) == sorted([*plain, *moms]), disk
        assert names(dad) == sorted([*plain, *dads]), disk
        assert names(cl) == sorted([*plain, *dads, *moms, "Locked papers", "Locked, small"]), disk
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
    # the list holds thirty in all, as before: the ones he isn't given count
    more = [{"name": f"View {n}"} for n in range(40)]
    assert bob.put("/api/review/views", json=[unsure, bobs, *more]).json() == [unsure, bobs, *more[:25]]
    assert len(views(cl)) == 30 and [v for v in views(cl) if v in (anns, locked, small)] == [anns, locked, small]
    # the settings file carries all of them
    assert cl.post("/api/config-backup/export", json={}).json()["review_views"] == views(cl)
    # and the owner changes all of them
    assert cl.put("/api/review/views", json=[scans]).json() == [scans]
    assert views(cl) == [scans] and views(bob) == [scans] and views(ann) == [scans]
