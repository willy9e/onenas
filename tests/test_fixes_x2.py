"""Accounts, what each of them may see, and what follows a folder when its name changes. Each test here failed before its fix,
but for those that say what had cured it already."""
import json
import os

import pytest

from conftest import client, reset_db
from test_fixes_x4 import JPEG, _link, _page, _pdf, _phone, _ways_in

OTHER = "Another-Strong-Pass-88"


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    reset_db()
    t = client(addons=())
    from onenas import config, memo
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "HOMES_FOLDER", config.HOMES_FOLDER)        # some here move it, and the next test finds it where it was
    memo.forget()
    yield t
    memo.forget()


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _folder(rel):
    os.makedirs(_full(rel), exist_ok=True)


def _write(rel, body=b"x"):
    _folder(os.path.dirname(rel))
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


def _known():
    """What the index holds: each path with its number and tags."""
    return {r["path"]: (r["id"], r["tags"]) for r in _rows("SELECT id, path, tags FROM items")}


def _scan(sub=None):
    from onenas import db, scanner
    with db.connect() as c:
        return scanner.scan(c, sub)


def _account(cl, name, role="editor", **more):
    r = cl.post("/api/accounts", json={"name": name, "password": OTHER, "role": role, **more})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _signin(name):
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


def _anyone():
    """Somebody who isn't signed in."""
    from fastapi.testclient import TestClient
    from onenas import api
    return TestClient(api.app)


def _finds(who, q=""):
    return sorted(x["path"] for x in who.get("/api/search", params={"q": q}).json()["results"])


def _one_for_both():
    """Whether this disk takes Users for users, as a TrueNAS dataset made for SMB, an exFAT or NTFS drive and a Mac's do."""
    _folder("Same")
    return os.path.isdir(_full("sAME"))


# ---------------------------------------------------------------- the links an account made
def _links(who, folder):
    """A share link and an upload link to a folder: what each of them asks for."""
    s = who.post("/api/shares", json={"path": folder}).json()["url"]
    u = who.post("/api/upload-links", json={"folder": folder, "ask_name": False}).json()["url"]
    return s[s.index("/s/"):], u[u.index("/u/"):]


def _opens(share, upload):
    """Whether the link still shows what it's of, whether the other still has its page, and whether it still takes a file."""
    out = _anyone()
    return [out.get(share).status_code == 200, out.get(upload).status_code == 200,
            out.put(f"{upload}/file", params={"name": "new.txt"}, content=b"x").status_code == 200]


def test_the_links_of_an_account_stop_with_it(cl):
    """Its upload links stopped while an account was turned off, and worked again once it was deleted; its share links went on
    all the time. v0.23.18 cured it (accounts.link_stands, and delete_account ends them)."""
    uid = _account(cl, "Ann")
    _file("Family/plan.txt")
    his, theirs = _links(cl, "Family"), _links(_signin("Ann"), "Family")
    save = lambda **v: cl.put(f"/api/accounts/{uid}", json=v).status_code == 200
    assert _opens(*theirs) == [True] * 3
    assert save(disabled=True) and _opens(*theirs) == [False] * 3
    assert save(disabled=False) and _opens(*theirs) == [True] * 3
    assert save(name="Anna") and _opens(*theirs) == [True] * 3                      # its links go by its name, and follow it
    assert save(disabled=True) and _opens(*theirs) == [False] * 3
    assert cl.delete(f"/api/accounts/{uid}").status_code == 200 and _opens(*theirs) == [False] * 3
    _account(cl, "Anna")                                                            # somebody else, by now
    assert _opens(*theirs) == [False] * 3 and _opens(*his) == [True] * 3


# ---------------------------------------------------------------- a private folder that gets another name
def _as_linux(monkeypatch):
    """Linux, on a disk that doesn't tell capitals from small letters: asked to give something the other spelling of its own
    name it says yes, and does nothing, since both are names of the same one."""
    from onenas import organize
    real = os.rename

    def rename(a, b):
        try:
            if os.path.samefile(a, b):
                return None
        except OSError:
            pass
        return real(a, b)
    monkeypatch.setattr(organize.os, "rename", rename)


def test_only_the_capitals_of_an_accounts_name_change(cl, monkeypatch):
    """kim made Kim, on such a disk: the folder went on being kim, its files were listed as Users/Kim/…, and the next scan forgot
    those with their tags and found them anew as Users/kim/…, where Kim isn't shown them."""
    uid = _account(cl, "kim")
    mine, deep = _file("Users/kim/list.txt", tags=["keep"]), _file("Users/kim/Box/deep.txt", tags=["deep"])
    _as_linux(monkeypatch)
    r = cl.put(f"/api/accounts/{uid}", json={"name": "Kim"})
    assert r.status_code == 200, r.text
    assert os.listdir(_full("Users")) == ["Kim"]
    known = {"Users/Kim/list.txt": (mine, ["keep"]), "Users/Kim/Box/deep.txt": (deep, ["deep"])}
    assert _known() == known
    assert _scan() == 2 and _known() == known
    assert _finds(_signin("Kim")) == sorted(known) and _rows("SELECT * FROM moving") == []


def test_only_the_capitals_of_a_folders_name_change(cl, monkeypatch):
    """The same in Browse, for any folder."""
    a = _file("Family/trips/a.txt", tags=["keep"])
    _as_linux(monkeypatch)
    assert cl.post("/api/fs/rename", json={"path": "Family/trips", "name": "Trips"}).json() == {"path": "Family/Trips"}
    assert os.listdir(_full("Family")) == ["Trips"]
    assert _known() == {"Family/Trips/a.txt": (a, ["keep"])}
    assert _scan() == 1 and _known() == {"Family/Trips/a.txt": (a, ["keep"])}


def test_only_the_capitals_of_a_files_name_change(cl, monkeypatch):
    """And for a file: that was refused, as if something else had the name."""
    a, b = _file("Docs/plan.txt", tags=["keep"]), _file("Docs/other.txt")
    _as_linux(monkeypatch)
    r = cl.post("/api/fs/rename", json={"item_id": a, "name": "Plan.txt"})
    assert (r.status_code, r.json()) == (200, {"path": "Docs/Plan.txt"})
    known = {"Docs/Plan.txt": (a, ["keep"]), "Docs/other.txt": (b, [])}
    assert sorted(os.listdir(_full("Docs"))) == ["Plan.txt", "other.txt"] and _known() == known
    assert _scan() == 2 and _known() == known
    # a name that something else has is still taken, by either spelling of it where that's one name
    for name in ("other.txt", *(["OTHER.txt"] if _one_for_both() else [])):
        assert cl.post("/api/fs/rename", json={"item_id": a, "name": name}).status_code == 409, name
    # and it's undone like any move
    r = cl.post(f"/api/moves/{_rows('SELECT id FROM moves')[0]['id']}/undo")
    assert r.status_code == 200 and sorted(os.listdir(_full("Docs"))) == ["other.txt", "plan.txt"], r.text
    assert _known() == {"Docs/plan.txt": (a, ["keep"]), "Docs/other.txt": (b, [])} and _scan() == 2 and _known()["Docs/plan.txt"] == (a, ["keep"])


def _refuses(monkeypatch, *n, error="Permission denied", errno=13):
    """The disk says no to a rename, each of the times that `n` says (all of them, without)."""
    from onenas import organize
    real, asked = organize._rename, []

    def rename(a, b):
        asked.append((a, b))
        if not n or len(asked) in n:
            raise OSError(errno, error, a, None, b)
        return real(a, b)
    monkeypatch.setattr(organize, "_rename", rename)
    return asked


def test_a_new_spelling_that_the_disk_refuses_changes_nothing(cl, monkeypatch):
    if not _one_for_both():
        pytest.skip("this disk tells capitals from small letters")
    uid = _account(cl, "kim")
    mine = _file("Users/kim/list.txt", tags=["keep"])
    _as_linux(monkeypatch)
    with monkeypatch.context() as m:
        asked = _refuses(m, 3)              # the first does nothing, the second takes the folder out of the way, and then it's no
        r = cl.put(f"/api/accounts/{uid}", json={"name": "Kim"})
        assert len(asked) == 4, asked
    assert r.status_code == 409, r.text
    assert os.listdir(_full("Users")) == ["kim"] and _known() == {"Users/kim/list.txt": (mine, ["keep"])}
    assert [a["name"] for a in cl.get("/api/accounts").json()] == ["kim"] and _rows("SELECT * FROM moving") == []


def test_a_folder_left_between_two_names_gets_the_new_one(cl, monkeypatch):
    """Neither the new spelling nor the old one can be had (a drive that stopped answering): it's hidden then, its files are
    kept in the index, and it gets its name as soon as that can be done."""
    from onenas import accounts, db, organize
    if not _one_for_both():
        pytest.skip("this disk tells capitals from small letters")
    uid = _account(cl, "kim")
    mine = _file("Users/kim/list.txt", tags=["keep"])
    _as_linux(monkeypatch)
    with monkeypatch.context() as m:
        _refuses(m, 3, 4, error="Input/output error", errno=5)
        r = cl.put(f"/api/accounts/{uid}", json={"name": "Kim"})
    assert r.status_code == 409 and "Input/output error" in r.json()["detail"], r.text
    assert "nothing was changed" not in r.json()["detail"]
    assert [a["name"] for a in cl.get("/api/accounts").json()] == ["Kim"]           # what's still to be done is done for this name
    for _ in range(2):
        _scan()
        assert _known() == {"Users/kim/list.txt": (mine, ["keep"])}
    accounts.ensure_homes()                                                         # OneNAS starts: the account has no folder, and gets an empty one
    with db.connect() as c:
        assert organize.recover(c) == 1
    assert os.listdir(_full("Users")) == ["Kim"] and _known() == {"Users/Kim/list.txt": (mine, ["keep"])}
    assert _scan() == 1 and _finds(_signin("Kim")) == ["Users/Kim/list.txt"] and _rows("SELECT * FROM moving") == []


def test_a_private_folder_that_an_earlier_version_left_with_its_old_spelling(cl, monkeypatch):
    """As v0.23.19 left them: the account is Kim, the folder still kim, and so are its files in the index."""
    from onenas import accounts
    if not _one_for_both():
        pytest.skip("this disk tells capitals from small letters")
    uid, bob = _account(cl, "Kim"), _account(cl, "Bob")
    os.rmdir(_full("Users/Kim"))
    mine = _file("Users/kim/Box/list.txt", tags=["keep"])
    _rows("INSERT INTO folder_shares (path, user_id, from_who) VALUES ('Users/Kim/Box', %s, %s), ('Users/kim/Box', %s, %s) RETURNING id", bob, f"user:{uid}", bob, f"user:{uid}")
    _as_linux(monkeypatch)
    accounts.ensure_homes()
    assert sorted(os.listdir(_full("Users"))) == ["Bob", "Kim"] and _known() == {"Users/Kim/Box/list.txt": (mine, ["keep"])}
    # what was shared of it under either spelling is of this very folder
    assert [r["path"] for r in _rows("SELECT path FROM folder_shares")] == ["Users/Kim/Box"]
    assert _finds(_signin("Kim")) == _finds(_signin("Bob")) == ["Users/Kim/Box/list.txt"]


def test_a_folder_that_two_old_accounts_have_keeps_its_name(cl):
    """Ann and "ann.", both from before such a name was refused, on a disk that takes their two folders for one. At each start
    it was called after whoever came last, and the files in it were out of the other's sight."""
    from onenas import accounts
    if not _one_for_both():
        pytest.skip("this disk tells capitals from small letters")
    _account(cl, "Ann")
    _rows("UPDATE users SET name = 'ann.' WHERE id = %s RETURNING id", _account(cl, "Bob"))
    diary = _file("Users/Ann/diary.txt")
    for _ in range(2):
        accounts.ensure_homes()
        assert "Ann" in os.listdir(_full("Users")) and _known() == {"Users/Ann/diary.txt": (diary, [])}
    assert _finds(_signin("Ann")) == ["Users/Ann/diary.txt"]


def test_an_account_keeps_its_name_when_its_folder_cant_have_the_new_one(cl, monkeypatch):
    """The account had its new name and a new, empty folder, and its files stayed in the old one, where only the owner sees them.
    Nothing said so."""
    uid = _account(cl, "Ann")
    diary = _file("Users/Ann/diary.txt", tags=["keep"])
    ann = _signin("Ann")
    links = _links(ann, "Users/Ann")
    by = lambda: [_rows(f"SELECT created_by FROM {t}")[0]["created_by"] for t in ("shares", "upload_links")]
    was = cl.get("/api/accounts").json()
    with monkeypatch.context() as m:
        _refuses(m)
        r = cl.put(f"/api/accounts/{uid}", json={"name": "Bea", "role": "viewer", "folders": ["Family"], "password": "Brand-New-Pass-99", "disabled": True})
    assert r.status_code == 409
    assert r.json()["detail"] == "The folder Users/Ann couldn't be renamed on the NAS (Permission denied), so nothing was changed."
    # not the rest of what the form sent with it either: she's signed in still, with the password she had, and her links are hers
    assert cl.get("/api/accounts").json() == was and os.listdir(_full("Users")) == ["Ann"]
    assert _known() == {"Users/Ann/diary.txt": (diary, ["keep"])} and _rows("SELECT * FROM moving") == []
    assert ann.get(f"/api/items/{diary}").status_code == 200 and _finds(_signin("Ann")) == ["Users/Ann/diary.txt"]
    assert by() == ["Ann", "Ann"] and _opens(*links)[:2] == [True, True]
    # and when the disk lets it, it's done
    assert cl.put(f"/api/accounts/{uid}", json={"name": "Bea"}).status_code == 200
    assert os.listdir(_full("Users")) == ["Bea"] and _known()["Users/Bea/diary.txt"] == (diary, ["keep"])
    assert by() == ["Bea", "Bea"] and _opens(*links)[:2] == [True, True]


# ---------------------------------------------------------------- what's shared of a folder, and where that has gone
def _key(who, folder):
    r = who.post("/api/phone", json={"name": "Phone", "folder": folder})
    assert r.status_code == 200, r.text
    return r.json()["key"]


def _sends(key, name):
    return _anyone().post("/api/send", params={"name": name}, content=b"sent", headers={"Authorization": f"Bearer {key}"})


def _shows(share, name):
    r = _anyone().get(share)
    return r.status_code == 200 and name in r.text


def _all_that_goes_by_it(cl, folder, kid):
    """Everything that can point to a folder: shared with an account, two links, a phone, an account that's kept to it, and what
    looks in it or files into it. What has to hold for it, wherever it is by now."""
    assert cl.post("/api/shared/folders", json={"path": folder, "users": [kid]}).status_code == 200
    links, key = _links(cl, folder), _key(cl, f"{folder}/Phone")
    _account(cl, "Gran", "viewer", folders=[folder])
    assert cl.post("/api/saved", json={"name": "Trips", "params": {"folder": folder}}).status_code == 200
    assert cl.post("/api/albums", json={"name": "Trips", "smart": {"folder": f"{folder}/Sub"}}).status_code == 200
    assert cl.post("/api/rules", json={"name": "Tickets", "pattern": "ticket", "target_folder": f"{folder}/Tickets"}).status_code == 200
    assert cl.post("/api/rules", json={"name": "Boarding", "field": "path", "pattern": f"{folder}/New/", "category": "Travel"}).status_code == 200
    assert cl.post("/api/automations", json={"name": "Tickets", "match": {"pattern": "ticket", "folder": folder}, "actions": {"folder": f"{folder}/Tickets"}}).status_code == 200
    assert cl.put("/api/prefs", json={"scan.folder": folder, "browse.start": folder, "dupes.exclude": ["Backups", folder]}).status_code == 200
    assert cl.put("/api/review/views", json=[{"name": "All"}, {"name": "Trips", "src": folder.lower()}]).status_code == 200
    assert cl.put("/api/settings", json={"exclude_folders": ["Backups", f"{folder}/Raw"]}).status_code == 200
    return links, key


def _pointed_to(cl):
    return {"shared": [r["path"] for r in _rows("SELECT path FROM folder_shares ORDER BY path")],
            "share": [r["path"] for r in _rows("SELECT path FROM shares WHERE revoked_at IS NULL ORDER BY path")],
            "upload": [r["folder"] for r in _rows("SELECT folder FROM upload_links WHERE revoked_at IS NULL ORDER BY folder")],
            "phone": [r["folder"] for r in _rows("SELECT folder FROM device_keys ORDER BY folder")],
            "kept to": [a["folders"] for a in cl.get("/api/accounts").json() if a["name"] == "Gran"],
            "saved": [x["params"]["folder"] for x in cl.get("/api/saved").json()],
            "album": [r["folder"] for r in _rows("SELECT smart->>'folder' AS folder FROM albums ORDER BY id")],
            "rule": [r["target_folder"] or r["pattern"] for r in cl.get("/api/rules").json()],
            "automation": [(a["match"]["folder"], a["actions"]["folder"]) for a in cl.get("/api/automations").json()],
            "options": [cl.get("/api/prefs").json()["prefs"][k] for k in ("scan.folder", "browse.start", "dupes.exclude")],
            "view": [v.get("src") for v in cl.get("/api/review/views").json()], "left out": cl.get("/api/settings").json()["values"]["exclude_folders"]}


def _all_at(folder):
    return {"shared": [folder], "share": [folder], "upload": [folder], "phone": [f"{folder}/Phone"], "kept to": [[folder]], "saved": [folder], "album": [f"{folder}/Sub"],
            "rule": [f"{folder}/Tickets", f"{folder}/New/"], "automation": [(folder, f"{folder}/Tickets")], "options": [folder, folder, ["Backups", folder]],
            "view": [None, folder], "left out": ["Backups", f"{folder}/Raw"]}


@pytest.mark.parametrize("ask, body, now", [("rename", {"path": "Family/My_Trips", "name": "Travel"}, "Family/Travel"),
                                            ("move", {"folders": ["Family/My_Trips"], "to": "Archive"}, "Archive/My_Trips")])
def test_what_is_shared_of_a_folder_follows_it(cl, ask, body, now):
    """Links, the people it's shared with, phones and the rest all kept the old name: they stopped, a phone made the old folder
    again, and the next folder of that name was open to all of them."""
    old = "Family/My_Trips"
    boat, near = _file(f"{old}/boat.txt"), _file("Family/MyxTrips/near.txt")
    _folder("Archive")
    kid = _account(cl, "Kid", "viewer", folders=["Kids"])
    (share, upload), key = _all_that_goes_by_it(cl, old, kid)
    beside = _links(cl, "Family/MyxTrips")                                          # a name that's nearly that one
    r = cl.post(f"/api/fs/{ask}", json=body)
    assert r.status_code == 200 and os.path.isdir(_full(now)), r.text
    assert cl.post(f"/api/shares/{_rows('SELECT max(id) AS id FROM shares')[0]['id']}/end").status_code == 200
    _rows("UPDATE upload_links SET revoked_at = now() WHERE folder = 'Family/MyxTrips' RETURNING id")
    assert _pointed_to(cl) == _all_at(now) and not _shows(beside[0], "near")
    # and they work, without anybody doing anything about it
    kids, grans = _signin("Kid"), _signin("Gran")
    assert [w.get(f"/api/items/{boat}").status_code for w in (kids, grans)] == [200, 200] and _finds(kids) == _finds(grans) == [f"{now}/boat.txt"]
    assert _shows(share, "boat.txt") and _opens(share, upload) == [True] * 3 and os.path.isfile(_full(f"{now}/new.txt"))
    assert _sends(key, "day.txt").status_code == 200 and os.listdir(_full(f"{now}/Phone")) == ["day.txt"]
    assert not os.path.exists(_full(old))
    # a new folder of the old name is a new folder
    diary = _file(f"{old}/diary.txt")
    assert not _shows(share, "diary") and _shows(share, "boat.txt")
    # and what was left out of the index in it still is: nobody finds it all of a sudden
    _write(f"{now}/Raw/scan.txt"), _write(f"{now}/Rawer.txt")
    _scan()
    assert f"{now}/Rawer.txt" in _known() and f"{now}/Raw/scan.txt" not in _known()
    assert [w.get(f"/api/items/{diary}").status_code for w in (kids, grans)] == [404, 404]
    assert cl.get(f"/api/items/{near}").status_code == 200


def test_a_move_that_is_recorded_twice_ends_no_link(cl, monkeypatch):
    """When the database restarts right after something moved, both who moved it and who finds the note (organize.recover) record
    it. What had gone along to the new place isn't what was there before, the second time."""
    from onenas import organize
    record, done = organize._record, organize._home_done
    monkeypatch.setattr(organize, "_record", lambda *a, **more: (record(*a, **more), record(*a, **more)))
    monkeypatch.setattr(organize, "_home_done", lambda *a: (done(*a), done(*a)))
    uid = _account(cl, "Ann")
    _file("Family/Trips/boat.txt"), _file("Family/note.txt", b"the note"), _file("Users/Ann/Trips/hers.txt")
    ours, hers = _links(cl, "Family/Trips"), _links(_signin("Ann"), "Users/Ann/Trips")
    assert cl.post("/api/shared/folders", json={"path": "Users/Ann/Trips", "users": [_account(cl, "Kid")]}).status_code == 200
    assert cl.post("/api/fs/rename", json={"path": "Family/Trips", "name": "Travel"}).status_code == 200
    assert cl.put(f"/api/accounts/{uid}", json={"name": "Bea"}).status_code == 200
    assert _opens(*ours) == _opens(*hers) == [True] * 3 and _pointed_to(cl)["shared"] == ["Users/Bea/Trips"]
    assert _rows("SELECT * FROM moving") == []


def test_what_is_shared_follows_a_folder_whose_move_was_called_off_and_went_all_the_same(cl, monkeypatch):
    """The database restarted right before the folder got its new name. Its note was found, and nothing had moved yet (organize.recover):
    that ended it, and what hangs on the folder stayed with the old name, for the next folder that gets it."""
    from onenas import organize
    go = organize._go
    monkeypatch.setattr(organize, "_go", lambda conn, m, *a: organize._call_off(conn, m) or go(conn, m, *a))
    uid = _account(cl, "Kid")
    _file("Family/Trips/boat.txt")
    links = _links(cl, "Family/Trips")
    assert cl.post("/api/shared/folders", json={"path": "Family/Trips", "users": [uid]}).status_code == 200
    assert cl.post("/api/fs/rename", json={"path": "Family/Trips", "name": "Travel"}).status_code == 200
    assert list(_known()) == ["Family/Travel/boat.txt"] and _pointed_to(cl)["shared"] == ["Family/Travel"] and _opens(*links) == [True] * 3


def test_a_link_to_an_earlier_folder_is_none_to_the_next_of_its_name(cl):
    """One that was deleted over the network, say, with its link still on. Another folder gets the name."""
    _file("Family/Travel/old.txt")
    kid = _account(cl, "Kid", "viewer", folders=["Kids"])
    share, upload = _links(cl, "Family/Travel")
    assert cl.post("/api/shared/folders", json={"path": "Family/Travel/Sub", "users": [kid]}).status_code == 200
    os.rename(_full("Family/Travel"), _full("elsewhere"))
    _scan()
    boat = _file("Family/Trips/Sub/boat.txt")
    mine = _links(cl, "Family/Trips")
    assert cl.post("/api/fs/rename", json={"path": "Family/Trips", "name": "Travel"}).status_code == 200
    assert _opens(share, upload) == [False] * 3 and _shows(mine[0], "Sub")
    assert _signin("Kid").get(f"/api/items/{boat}").status_code == 404
    assert [x["live"] for x in sorted(cl.get("/api/shares").json(), key=lambda x: x["id"])] == [False, True]


def test_what_goes_into_a_private_folder_is_private(cl):
    """An editor takes a folder into their own: the links and shares that others made of it end, theirs go along. A phone goes on
    sending where it did, and so do rules: nobody else's files start to go into somebody's private folder."""
    boat, note = _file("Family/Trips/boat.txt"), _file("Family/note.txt")
    _account(cl, "Ann")
    kid = _account(cl, "Kid", "viewer", folders=["Kids"])
    ann = _signin("Ann")
    theirs, key = _all_that_goes_by_it(cl, "Family/Trips", kid)
    hers = _links(ann, "Family/Trips")
    gran = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Gran")
    assert ann.post("/api/shared/folders", json={"path": "Family/Trips", "users": [gran]}).status_code == 200
    ones = [who.post("/api/shares", json={"item_id": note}).json()["url"] for who in (cl, ann)]
    ones = [u[u.index("/s/"):] for u in ones]
    assert ann.post("/api/fs/move", json={"folders": ["Family/Trips"], "item_ids": [note], "to": "Users/Ann"}).json() == {"moved": 2, "errors": []}
    now = "Users/Ann/Trips"
    at = _pointed_to(cl)
    assert at["shared"] == at["upload"] == [now] and at["share"] == ["Users/Ann/note.txt", now] and at["kept to"] == [[now]]
    assert at["phone"] == ["Family/Trips/Phone"] and at["rule"] == ["Family/Trips/Tickets", "Family/Trips/New/"] and at["automation"] == [("Family/Trips", "Family/Trips/Tickets")]
    assert _opens(*theirs) == [False] * 3 and _shows(hers[0], "boat.txt") and _opens(*hers) == [True] * 3
    assert [_shows(u, "note.txt") for u in ones] == [False, True]
    assert _signin("Kid").get(f"/api/items/{boat}").status_code == 404
    assert _signin("Gran").get(f"/api/items/{boat}").status_code == 200                      # with whom she shares it herself
    assert _sends(key, "day.txt").status_code == 200 and os.listdir(_full("Family/Trips/Phone")) == ["day.txt"]
    # and out of it again: hers go along
    _folder("Archive")
    assert ann.post("/api/fs/move", json={"folders": [now], "to": "Archive"}).json()["moved"] == 1
    at = _pointed_to(cl)
    assert at["shared"] == at["upload"] == ["Archive/Trips"] and _opens(*hers) == [True] * 3 and _opens(*theirs) == [False] * 3
    assert "Ended 3 shares as Family/Trips became Users/Ann/Trips" in [r["detail"] for r in _rows("SELECT detail FROM activity")]


def test_a_folder_goes_out_of_sight_of_who_shared_it(cl):
    """What an account passed on of a folder ends with its own sight of it, and its phone doesn't get to send where it may not
    itself. What it had made when it could, and can't see any more, is as it was."""
    from onenas import db
    trip, song = _file("Family/Trips/boat.txt"), _file("Attic/Songs/song.txt")
    _folder("Archive"), _file("Users/Vic/Camera/a.jpg")
    kid = _account(cl, "Kid", "viewer", folders=["Kids"])
    vid = _account(cl, "Vic", "viewer", folders=["Family", "Attic"])
    assert cl.put(f"/api/accounts/{vid}", json={"level": "viewer", "rights": ["share"]}).status_code == 200
    vic, kids = _signin("Vic"), _signin("Kid")
    for f in ("Family/Trips", "Attic/Songs"):
        assert vic.post("/api/shared/folders", json={"path": f, "users": [kid]}).status_code == 200
    key = _key(vic, "Users/Vic/Camera")
    assert cl.put(f"/api/accounts/{vid}", json={"folders": ["Family"]}).status_code == 200
    sees = lambda: [kids.get(f"/api/items/{i}").status_code for i in (trip, song)]
    assert sees() == [200, 200]
    assert cl.post("/api/fs/move", json={"folders": ["Family/Trips", "Users/Vic/Camera"], "to": "Archive"}).json()["moved"] == 2
    assert cl.post("/api/fs/rename", json={"path": "Attic", "name": "Loft"}).status_code == 200
    assert sees() == [404, 200]
    assert _sends(key, "b.jpg").status_code == 200 and os.listdir(_full("Users/Vic/Camera")) == ["b.jpg"] and os.listdir(_full("Archive/Camera")) == ["a.jpg"]
    with db.connect() as c:
        assert [r["path"] for r in c.execute("SELECT path FROM folder_shares")] == ["Loft/Songs"]


def test_a_link_to_a_folder_in_the_trash_waits_for_it(cl):
    _file("Family/Trips/boat.txt")
    share, upload = _links(cl, "Family/Trips")
    assert cl.post("/api/fs/trash", json={"folders": ["Family/Trips"]}).json()["trashed"] == 1
    assert not _shows(share, "boat.txt") and _opens(share, upload)[2] is False and not os.path.exists(_full("Family/Trips"))
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/Family/Trips"]}).json()["errors"] == []
    assert _shows(share, "boat.txt") and _opens(share, upload) == [True] * 3


def test_a_new_folder_isnt_shared_because_an_earlier_one_was(cl):
    """The next folder of that name, made after the first went to the Trash: the link showed what was put into it, and so did the
    share. (The link for putting files there may be why it's made again: that one goes on.)"""
    _file("Family/Trips/boat.txt"), _file("Family/Trips/Deep/map.txt"), _folder("Family/TripsToo")
    kid = _account(cl, "Kid", "viewer", folders=["Kids"])
    share, upload = _links(cl, "Family/Trips")
    deep, near = _links(cl, "Family/Trips/Deep")[0], _links(cl, "Family/TripsToo")[0]
    for f in ("Family/Trips", "Family/TripsToo"):
        assert cl.post("/api/shared/folders", json={"path": f, "users": [kid]}).status_code == 200
    assert cl.post("/api/fs/trash", json={"folders": ["Family/Trips"]}).json()["trashed"] == 1
    assert cl.post("/api/fs/folder", json={"path": "Family/Trips", "name": "Deep"}).json() == {"path": "Family/Trips/Deep"}       # with the one above it
    diary, lost = _file("Family/Trips/diary.txt"), _file("Family/Trips/Deep/lost.txt")
    kids = _signin("Kid")
    assert [kids.get(f"/api/items/{i}").status_code for i in (diary, lost)] == [404, 404] and _finds(kids) == []
    assert not _shows(share, "diary") and not _shows(deep, "lost") and _opens(share, upload) == [False, True, True]
    assert _pointed_to(cl)["shared"] == ["Family/TripsToo"] and _opens(near, upload)[0]
    assert "Ended 3 shares of an earlier folder called Family/Trips" in [r["detail"] for r in _rows("SELECT detail FROM activity")]
    # and one that's shared from here on is
    mine = _links(cl, "Family/Trips")[0]
    assert cl.post("/api/fs/folder", json={"path": "Family/Trips", "name": "More"}).status_code == 200 and _shows(mine, "diary")


def test_what_waits_in_review_follows_a_folder(cl):
    """A suggestion for a file in it couldn't be approved any more, and one that files into it made the old folder again."""
    inside, coming = _file("Family/Trips/ticket.pdf"), _file("Scans/boat.pdf")
    _folder("Archive"), _account(cl, "Ann")
    out, into = _waiting(inside, "Archive/ticket.pdf"), _waiting(coming, "Family/Trips/Boats/boat.pdf")
    assert cl.post("/api/fs/rename", json={"path": "Family/Trips", "name": "Travel"}).status_code == 200
    assert cl.post("/api/fs/move", json={"folders": ["Family/Travel"], "to": "Archive"}).json()["moved"] == 1
    assert {x["id"]: (x["from_path"], x["to_path"]) for x in cl.get("/api/suggestions").json()} == {
        out: ("Archive/Travel/ticket.pdf", "Archive/ticket.pdf"), into: ("Scans/boat.pdf", "Archive/Travel/Boats/boat.pdf")}
    # Ann takes it into her own: what's filed for everybody doesn't go in there, nor what she has in there out of it
    assert _signin("Ann").post("/api/fs/move", json={"folders": ["Archive/Travel"], "to": "Users/Ann"}).json()["moved"] == 1
    assert cl.post(f"/api/suggestions/{out}/approve").status_code == 409
    assert cl.post(f"/api/suggestions/{into}/approve").json() == {"to_path": "Archive/Travel/Boats/boat.pdf"}
    assert sorted(_known()) == ["Archive/Travel/Boats/boat.pdf", "Users/Ann/Travel/ticket.pdf"] and not os.path.exists(_full("Family/Trips"))


def test_a_cloud_drive_goes_on_in_its_folder(cl, monkeypatch):
    """Its next copy made the old folder again, with everything that's on the drive once more."""
    from onenas import cloud, db
    _file("Cloud/Drive/a.txt"), _folder("Family")
    drives = [{"name": n, "type": "drive", "token": {"access_token": n}, "folder": "", "dest": f"Cloud/{n}", "id": n} for n in ("Drive", "Work")]
    into = []
    monkeypatch.setattr(cloud, "_rclone", lambda args, conf, timeout: into.append(args[2]) or cloud.subprocess.CompletedProcess(args, 0, "", ""))
    with db.connect() as c:
        cloud.save_remotes(c, drives)
        assert cl.post("/api/fs/rename", json={"path": "Cloud/Drive", "name": "Ours"}).status_code == 200
        assert cl.post("/api/fs/move", json={"folders": ["Cloud/Ours"], "to": "Family"}).json()["moved"] == 1
        assert cloud.remotes(c) == [{**drives[0], "dest": "Family/Ours"}, drives[1]]
        assert cloud.sync_all(c) == 2 and into == [_full("Family/Ours"), _full("Cloud/Work")]
    assert os.listdir(_full("Cloud")) == ["Work"]


def test_a_link_to_one_file_follows_it(cl):
    """Renamed, moved, filed by Review, renamed by Tidy names, moved by asking, and back again. And a link to a file that was
    there before is none to the next one of its name."""
    a, b = _file("Family/boat.txt", b"the boat", title="Boat"), _file("Family/plan.txt", b"the plan")
    _folder("Archive")
    link = cl.post("/api/shares", json={"item_id": a}).json()["url"]
    gone = cl.post("/api/shares", json={"item_id": b}).json()["url"]
    link, gone = (u[u.index("/s/"):] for u in (link, gone))
    at = lambda: _rows("SELECT path FROM items WHERE id = %s", a)[0]["path"]
    page = lambda u: _anyone().get(u).text

    def followed(rel):
        assert at() == rel and _rows("SELECT path FROM shares ORDER BY id")[0]["path"] == rel
        return os.path.basename(rel) in page(link)
    assert cl.post("/api/fs/rename", json={"item_id": a, "name": "ship.txt"}).status_code == 200 and followed("Family/ship.txt")
    new = _file("Family/boat.txt", b"another boat")
    assert "ship.txt" in page(link) and "boat.txt" not in page(link) and new
    assert cl.post("/api/fs/move", json={"item_ids": [a], "to": "Archive"}).json()["moved"] == 1 and followed("Archive/ship.txt")
    undo = _rows("SELECT max(id) AS id FROM moves")[0]["id"]
    assert cl.post(f"/api/moves/{undo}/undo").status_code == 200 and followed("Family/ship.txt")
    batch = cl.post("/api/rename/apply", json={"ids": [a], "pattern": "{title} trip"}).json()["batch"]
    assert followed("Family/Boat trip.txt")
    assert cl.post(f"/api/moves/batch/{batch}/undo").json()["done"] == 1 and followed("Family/ship.txt")
    sid = _rows("INSERT INTO suggestions (item_id, from_path, to_path, confidence) VALUES (%s, 'Family/ship.txt', 'Archive/Ships/ship.txt', 0.9) RETURNING id", a)[0]["id"]
    assert cl.post(f"/api/suggestions/{sid}/approve").status_code == 200 and followed("Archive/Ships/ship.txt")
    # the plan is deleted over the network, and the ship gets its name
    os.remove(_full("Family/plan.txt"))
    _scan()
    assert cl.post("/api/fs/move", json={"item_ids": [a], "to": "Family"}).json()["moved"] == 1
    assert cl.post("/api/fs/rename", json={"item_id": a, "name": "plan.txt"}).status_code == 200 and followed("Family/plan.txt")
    assert _anyone().get(gone).status_code == 404
    # in the Trash it stops, and it works when it's put back
    assert cl.post("/api/fs/trash", json={"item_ids": [a]}).json()["trashed"] == 1 and "the ship" not in page(link)
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/Family/plan.txt"]}).json()["errors"] == [] and "plan.txt" in page(link)


def test_what_is_locked_and_shared_goes_along_to_a_new_nas(cl):
    """After a restore on another NAS, folders are told to be somewhere else there. Their files went along, but what was locked in
    one was open to every account with the next scan, and the links to it were links to the other."""
    from onenas import db
    for rel in ("P1/one.txt", "P1/Safe/will.txt", "P2/two.txt", "Docs/three.txt"):
        _file(rel)
    kid = _account(cl, "Kid", "viewer", folders=["P1"])
    one, two = (_links(cl, d)[0] for d in ("P1", "P2"))
    for d in ("P1", "P2", "Docs"):
        assert cl.post("/api/shared/folders", json={"path": d, "users": [kid]}).status_code == 200
    assert cl.post("/api/locked", json={"path": "P1/Safe"}).status_code == 200
    with db.connect() as c:
        db.set_state(c, "move_waiting", "1")
    os.rename(_full("P1"), _full("tmp")), os.rename(_full("P2"), _full("P1")), os.rename(_full("tmp"), _full("P2")), os.rename(_full("Docs"), _full("Papers"))
    pairs = [{"from": "P1", "to": "P2"}, {"from": "P2", "to": "P1"}, {"from": "Docs", "to": "Papers"}]
    assert cl.post("/api/move/folder", json={"pairs": pairs}).status_code == 200
    assert cl.get("/api/locked").json()["folders"] == ["P2/Safe"]
    assert _shows(one, "one.txt") and _shows(two, "two.txt") and not _shows(one, "Safe")
    assert [a["folders"] for a in cl.get("/api/accounts").json()] == [["P2"]] and _pointed_to(cl)["shared"] == ["P1", "P2", "Papers"]
    assert cl.post("/api/move/ready").status_code == 200
    _scan()
    assert sorted(_known()) == ["P1/two.txt", "P2/one.txt", "Papers/three.txt"] and _finds(_signin("Kid")) == ["P1/two.txt", "P2/one.txt", "Papers/three.txt"]


def test_what_was_private_on_the_old_nas_is_private_on_the_new_one(cl):
    """Users is People there, and what was People is Old people. What had been moved or deleted in Users went on to Old people
    with the rest: History and the Trash showed everybody the names of Ann's private files."""
    from onenas import config, db
    _account(cl, "Ann"), _account(cl, "Bob")
    ann, bob = _signin("Ann"), _signin("Bob")
    diary, old = _file("Users/Ann/diary.txt"), _file("Users/Ann/old.txt")
    theirs = _file("People/list.txt")
    for who, i, name in ((ann, diary, "may.txt"), (bob, theirs, "names.txt")):
        assert who.post("/api/fs/rename", json={"item_id": i, "name": name}).status_code == 200
    assert ann.post("/api/fs/trash", json={"item_ids": [old]}).json()["trashed"] == 1
    _waiting(_file("Scans/letter.pdf"), "Users/Ann/Letters/letter.pdf")
    with db.connect() as c:
        db.set_state(c, "move_waiting", "1")
    os.rename(_full("People"), _full("Old people")), os.rename(_full("Users"), _full("People"))
    assert cl.post("/api/move/folder", json={"pairs": [{"from": "Users", "to": "People"}, {"from": "People", "to": "Old people"}]}).status_code == 200
    assert config.HOMES_FOLDER == "People"
    past = lambda who: ([m["to_path"] for m in who.get("/api/moves").json() if not m["to_path"].startswith("_to_delete/")], "old.txt" in who.get("/api/trash").text)
    assert past(bob) == (["Old people/names.txt"], False) and past(ann) == (["Old people/names.txt", "People/Ann/may.txt"], True)
    assert ann.post("/api/trash/restore", json={"paths": ["_to_delete/Users/Ann/old.txt"]}).json()["errors"] == []
    assert sorted(os.listdir(_full("People/Ann"))) == ["may.txt", "old.txt"]
    # nor does what waits in Review for hers go to the others' folder
    assert [(x["from_path"], x["to_path"]) for x in cl.get("/api/suggestions").json()] == [("Scans/letter.pdf", "People/Ann/Letters/letter.pdf")]


def test_what_goes_by_a_private_folder_follows_its_accounts_new_name(cl):
    """What test_fixes_apart.py doesn't look at: who's kept to a folder in it, what looks in it, and a link of the owner's to an
    earlier folder of the new name."""
    uid = _account(cl, "Ann")
    _file("Users/Ann/Trips/boat.txt")
    kid = _account(cl, "Kid", "viewer", folders=["Kids"])
    _folder("Users/Bea/Trips")
    stale = _links(cl, "Users/Bea/Trips")
    os.removedirs(_full("Users/Bea/Trips"))
    _all_that_goes_by_it(cl, "Users/Ann/Trips", kid)
    assert cl.put(f"/api/accounts/{uid}", json={"name": "Bea"}).status_code == 200
    assert _pointed_to(cl) == {**_all_at("Users/Bea/Trips"), "view": [None, "Users/Bea/trips"]} and _opens(*stale) == [False] * 3


def test_private_folders_stay_private_when_the_folder_they_are_in_gets_another_name(cl, monkeypatch):
    """Users is a folder like any other to the owner, who called it People in Browse. The setting that says where the private
    folders are kept the old name: all accounts found everything in all of them."""
    from onenas import accounts, config
    _account(cl, "Ann"), _account(cl, "Bob"), _account(cl, "Vic", "viewer")
    diary, old = _file("Users/Ann/Diary/may.txt"), _file("Users/Ann/Diary/april.txt")
    ann, bob = _signin("Ann"), _signin("Bob")
    share, upload = _links(ann, "Users/Ann/Diary")
    keys = [_key(ann, "Users/Ann/Camera"), _key(_signin("Vic"), "Users/Vic/Camera")]           # hers may send anywhere, Vic's only there
    _folder("Family")
    assert ann.post("/api/fs/trash", json={"item_ids": [old]}).json()["trashed"] == 1
    past = lambda who: ("april.txt" in who.get("/api/trash").text, "april.txt" in who.get("/api/moves").text)

    def private(top):
        assert config.HOMES_FOLDER == top == cl.get("/api/settings").json()["values"]["homes_folder"]
        assert bob.get(f"/api/items/{diary}").status_code == 404 and _finds(bob) == [] and past(bob) == (False, False)
        assert bob.get("/api/browse", params={"path": f"{top}/Ann"}).status_code == 404
        assert ann.get(f"/api/items/{diary}").status_code == 200 and f"{top}/Ann/Diary/may.txt" in _finds(ann) and past(ann) == (True, True)
        assert [_sends(k, "day.jpg").json()["message"] for k in keys] == [f"Saved to {top}/Ann/Camera", f"Saved to {top}/Vic/Camera"]
        return _opens(share, upload) == [True] * 3
    assert private("Users")
    assert cl.post("/api/fs/rename", json={"path": "Users", "name": "People"}).status_code == 200 and private("People")
    assert cl.post("/api/fs/move", json={"folders": ["People"], "to": "Family"}).json()["moved"] == 1 and private("Family/People")
    kin = "Kin of 1950..2026, " + "and all who came with them, " * 3 + "in one place"         # a long name, and with dots in it
    assert cl.post("/api/fs/rename", json={"path": "Family", "name": kin}).status_code == 200 and private(f"{kin}/People")
    _account(cl, "Cleo")
    monkeypatch.setattr(config, "HOMES_FOLDER", "Users")            # OneNAS starts again, and hasn't read its settings yet
    accounts.ensure_homes()
    assert os.path.isdir(_full(f"{kin}/People/Cleo")) and not os.path.exists(_full("Users"))


def test_private_folders_that_come_into_a_shared_folder_are_private_there(cl):
    """The owner takes Users into Family, which Ed shares with Kid: until OneNAS started the next time, Kid had everybody's
    private files."""
    _account(cl, "Ann")
    kid, _ = _account(cl, "Kid", "viewer", folders=["Kids"]), _account(cl, "Ed")
    diary, plan = _file("Users/Ann/diary.txt"), _file("Family/plan.txt")
    ed, kids = _signin("Ed"), _signin("Kid")
    assert ed.post("/api/shared/folders", json={"path": "Family", "users": [kid]}).status_code == 200
    share = _links(ed, "Family")[0]
    assert _finds(kids) == ["Family/plan.txt"]
    assert cl.post("/api/fs/move", json={"folders": ["Users"], "to": "Family"}).json()["moved"] == 1
    assert kids.get(f"/api/items/{diary}").status_code == 404 and _finds(kids) == [] and _finds(ed) == ["Family/plan.txt"]
    assert not _shows(share, "plan") and _signin("Ann").get(f"/api/items/{diary}").status_code == 200 and ed.get(f"/api/items/{plan}").status_code == 200
    assert "Ended 2 shares of the folder everybody's private folders are in" in [r["detail"] for r in _rows("SELECT detail FROM activity")]


def test_another_folder_for_the_private_ones_is_private_at_once(cl):
    """The same when the owner picks a folder for them in Settings that's in one which an account shares. And it had nobody's folder
    in it until OneNAS started the next time."""
    kid, _, _ = _account(cl, "Kid", "viewer", folders=["Kids"]), _account(cl, "Ed"), _account(cl, "Ann")
    _file("Family/plan.txt")
    ed, kids = _signin("Ed"), _signin("Kid")
    assert ed.post("/api/shared/folders", json={"path": "Family", "users": [kid]}).status_code == 200
    share = _links(ed, "Family")[0]
    assert _finds(kids) == ["Family/plan.txt"] and _shows(share, "plan")
    r = cl.put("/api/settings", json={"homes_folder": "Family/Private"})
    assert r.status_code == 200 and r.json()["values"]["homes_folder"] == "Family/Private"
    made = [n for n in ("Ann", "Ed", "Kid") if os.path.isdir(_full(f"Family/Private/{n}"))]
    diary = _file("Family/Private/Ann/diary.txt")
    assert kids.get(f"/api/items/{diary}").status_code == 404 and _finds(kids) == [] and not _shows(share, "plan")
    assert _signin("Ann").get(f"/api/items/{diary}").status_code == 200 and made == ["Ann", "Ed", "Kid"]


def test_without_accounts_users_is_a_folder_like_the_others(cl):
    """On a NAS with nobody else on it, Users can be from an old computer. What went into a folder in there lost its links, and
    phones and rules made the old one again. Renamed to Old laptop, Users was the folder for the private ones: the first account
    got its own in there, and saw nothing of what else is in it."""
    from onenas import config
    _file("Users/Dad/letter.txt"), _file("Family/Trips/boat.txt")
    links, key, waits = _links(cl, "Family/Trips"), _key(cl, "Family/Trips/Phone"), _waiting(_file("Scans/ticket.pdf"), "Family/Trips/Tickets/ticket.pdf")
    assert cl.post("/api/rules", json={"name": "Tickets", "pattern": "ticket", "target_folder": "Family/Trips/Tickets"}).status_code == 200
    assert cl.post("/api/fs/move", json={"folders": ["Family/Trips"], "to": "Users/Dad"}).json()["moved"] == 1
    now = "Users/Dad/Trips"
    assert _opens(*links) == [True] * 3 and _sends(key, "day.txt").status_code == 200 and os.listdir(_full(f"{now}/Phone")) == ["day.txt"]
    assert [r["target_folder"] for r in cl.get("/api/rules").json()] == [f"{now}/Tickets"]
    assert cl.post(f"/api/suggestions/{waits}/approve").json() == {"to_path": f"{now}/Tickets/ticket.pdf"} and not os.path.exists(_full("Family/Trips"))
    assert cl.post("/api/fs/rename", json={"path": "Users", "name": "Old laptop"}).status_code == 200 and config.HOMES_FOLDER == "Users"
    _account(cl, "Ann")
    assert os.listdir(_full("Old laptop")) == ["Dad"] and os.listdir(_full("Users")) == ["Ann"]
    assert "Old laptop/Dad/letter.txt" in _finds(_signin("Ann")) and _shows(links[0], "boat.txt")


def test_the_folder_for_the_private_ones_is_in_one_that_gets_another_name(cl):
    """Chosen in Settings before there's any account: with the first one, the folder it was in was there again."""
    from onenas import config
    assert cl.put("/api/settings", json={"homes_folder": "Family/Private"}).status_code == 200
    _file("Family/plan.txt")
    assert cl.post("/api/fs/rename", json={"path": "Family", "name": "Home"}).status_code == 200
    _account(cl, "Ann")
    assert config.HOMES_FOLDER == "Home/Private" and os.listdir(_full("")) == ["Home"] and os.listdir(_full("Home/Private")) == ["Ann"]


# ---------------------------------------------------------------- what an account is told of folders that aren't there for it
def test_a_saved_search_names_no_folder_that_isnt_there_for_the_account(cl):
    """Saved searches are the household's, and every account got the whole list, with the one that looks in Ann's private folder
    and the one in the locked folder. They're named after those, mostly, and could be switched and deleted by their number."""
    _account(cl, "Ann"), _account(cl, "Bob"), _account(cl, "Vic", "viewer")
    _file("Users/Ann/Divorce/a.txt"), _file("Vault/a.txt"), _file("Family/a.txt")
    asks = {"Family": {"folder": "Family", "q": "x"}, "Ann's": {"folder": "Users/Ann/Divorce"}, "typed": {"folder": "/users/ann/Divorce/"},
            "Vault": {"folder": "Vault", "q": "x"}, "all": {"q": "x"}, "Bob's": {"folder": "Users/Bob/Notes"}}
    made = {name: cl.post("/api/saved", json={"name": name, "params": params}).json()["id"] for name, params in asks.items()}
    assert cl.post("/api/locked", json={"path": "Vault"}).status_code == 200
    ann, bob, vic = _signin("Ann"), _signin("Bob"), _signin("Vic")
    told = lambda who: {s["name"] for s in who.get("/api/saved").json()}
    assert told(cl) == set(made) and told(ann) == {"all", "Family", "Ann's", "typed"}
    assert told(bob) == {"all", "Family", "Bob's"} and told(vic) == {"all", "Family"}
    # nor is there one by its number
    never = bob.put("/api/saved/987654/watch", json={"on": True})
    for n in ("Ann's", "typed", "Vault"):
        r = bob.put(f"/api/saved/{made[n]}/watch", json={"on": True})
        assert (r.status_code, r.text) == (never.status_code, never.text) == (404, '{"detail":"Not Found"}'), n
        assert bob.delete(f"/api/saved/{made[n]}").json() == {"ok": True}
    assert told(cl) == set(made) and not any(r["watch"] for r in _rows("SELECT watch FROM saved_searches"))
    # the others are the household's as before
    assert bob.put(f"/api/saved/{made['Family']}/watch", json={"on": True}).json()["watch"] is True
    assert bob.delete(f"/api/saved/{made['Family']}").json() == {"ok": True} and cl.delete(f"/api/saved/{made['Vault']}").json() == {"ok": True}
    assert told(cl) == {"all", "Ann's", "typed", "Bob's"}


def test_a_shared_smart_album_names_no_folder_that_isnt_there_for_the_account(cl):
    """It's a saved search, too, and says what it looks for to whoever it's shared with."""
    bid = _account(cl, "Bob")
    _account(cl, "Ann")
    _file("Users/Ann/Divorce/a.txt"), _file("Family/a.txt")
    ann, bob = _signin("Ann"), _signin("Bob")
    asks = lambda who, aid: who.get(f"/api/albums/{aid}").json()["album"]["smart"]
    for folder, for_bob in (("Users/Ann/Divorce", {"q": "a"}), ("Family", {"q": "a", "folder": "Family"})):
        aid = ann.post("/api/albums", json={"name": "Papers", "smart": {"q": "a", "folder": folder}}).json()["id"]
        assert ann.put(f"/api/albums/{aid}/share", json={"users": [bid]}).status_code == 200
        assert asks(ann, aid) == asks(cl, aid) == {"q": "a", "folder": folder} and asks(bob, aid) == for_bob


# ---------------------------------------------------------------- the main folder met again inside a volume
@pytest.fixture()
def road(cl, monkeypatch):
    """Another path to all that's in the main folder, by way of a volume that was added and has it inside (a UGREEN's /home is
    a part of /volume2). A link stands in for that, and nothing says that it is one: of a mount the system doesn't tell either."""
    from onenas import storage
    monkeypatch.setattr(storage, "configured", lambda conn: [{"name": n, "path": f"/{n.lower()}"} for n in ("Volume2", "Volume3")])
    monkeypatch.setattr(storage, "offline", lambda conn: [])
    _folder("Volume2/@home"), _folder("Volume2/Films"), _folder("Volume3")
    at, real = _full("Volume2/@home/me"), os.path.realpath
    os.symlink(os.path.dirname(_full("Volume2")), at)
    monkeypatch.setattr(os.path, "realpath", lambda p, **k: os.path.normpath(p) if str(p).startswith(at) else real(p, **k))
    return "Volume2/@home/me"


def _all_there():
    """Every folder and file on the NAS, each once."""
    top = _full("")
    return sorted(os.path.relpath(os.path.join(d, n), top) for d, folders, files in os.walk(top) for n in folders + files)


def _waiting(item, to):
    """A suggestion for this file that waits in Review. Its number."""
    return _rows("INSERT INTO suggestions (item_id, from_path, to_path, confidence, reason) SELECT id, path, %s, 0.9, 'test' FROM items WHERE id = %s "
                 "RETURNING id", to, item)[0]["id"]


def _shown(who, folder):
    """What Browse says of a folder. It names it as it was asked for, and not where that leads."""
    r = who.get("/api/browse", params={"path": folder})
    said = r.json()
    assert said.pop("path", folder) == folder, r.text
    return r.status_code, said


def test_the_main_folder_in_a_volume_is_no_way_into_private_and_locked_folders(cl, road, monkeypatch, tmp_path_factory):
    """Volume2/@home/me/Users/Ann was judged as a folder on Volume2, which anybody may write to: an editor could put things into
    Ann's private folder, and into a locked one, in every way there is."""
    _account(cl, "Ed"), _account(cl, "Ann")
    ed, ann = _signin("Ed"), _signin("Ann")
    _write("Users/Ann/Diary/may.txt"), _write("Vault/Taxes/2025.pdf"), _folder("In/Drop")
    page, doc, pdf = _page(ed, monkeypatch, tmp_path_factory), _file("In/a.txt"), _file("In/a.pdf", _pdf("one"))
    link, key = _link(ed, f"{road}/In/Drop"), _phone(ed, f"{road}/In/Drop")
    assert cl.post("/api/locked", json={"path": "Vault"}).status_code == 200
    was, sid = _all_there(), _waiting(doc, "In/Drop/a.txt")
    private, shut = (404, {"detail": "not found"}), (400, {"detail": "That's in a locked folder"})
    for folder, no in (("Users/Ann", private), ("Users/Ann/Diary", private), ("Vault/Taxes", shut)):
        at = f"{road}/{folder}"
        for way, r in _ways_in(ed, at, page, doc, pdf).items():
            assert (r.status_code, r.json()) == no, (way, at)
        r = ed.post(f"/api/suggestions/{sid}/approve", json={"to_path": f"{at}/a.txt"})
        assert (r.status_code, r.json()) == no, at
        r = ed.post("/api/suggestions/bulk", json={"action": "approve", "ids": [sid], "places": {str(doc): f"{at}/a.txt"}}).json()
        assert r["done"] == [] and [f["error"] for f in r["failed"]] == [no[1]["detail"]], at
        # a link and a phone that send there from before
        _rows("UPDATE upload_links SET folder = %s RETURNING id", at), _rows("UPDATE device_keys SET folder = %s RETURNING id", at)
        for r in (_anyone().put(link, params={"name": "c.txt"}, content=b"c"), _anyone().post("/api/send", params={"name": "IMG_1.jpg"}, content=JPEG, headers=key)):
            assert r.status_code in (400, 404, 409), (at, r.text)
        # nor does what's in there get another name or place
        assert ed.post("/api/fs/rename", json={"path": at, "name": "Open"}).status_code == no[0]
        assert ed.post("/api/fs/move", json={"folders": [at], "to": "In"}).json()["moved"] == 0
        assert ed.post("/api/fs/trash", json={"folders": [at]}).json()["trashed"] == 0
    # nor right in the folder of the private folders, nor where OneNAS keeps its own
    for folder in ("Users", "_to_delete", "_originals", "_originals/Users"):
        assert all(r.status_code in (400, 403, 404) or r.json().get("moved") == 0 for r in _ways_in(ed, f"{road}/{folder}", page, doc, pdf).values()), folder
    assert _all_there() == was
    # nor does Browse say what's in there, though no scan has met that place yet: not to an account that's kept to the volume either
    _account(cl, "Kid", folders=["Volume2"])
    kid = _signin("Kid")
    for who in (ed, kid):
        for folder in ("Users/Ann", "Vault"):
            assert _shown(who, f"{road}/{folder}") == _shown(who, folder) and not _shown(who, folder)[1].get("folders")
    assert _shown(ed, f"{road}/Vault") == _shown(ed, f"{road}/Nowhere") == (200, {"folders": [], "files": [], "missing": True})
    assert _shown(kid, f"{road}/In")[0] == 404 and _shown(kid, road) == _shown(kid, "")
    # for Ann it's her folder by that path too
    assert ann.post("/api/fs/upload", params={"path": f"{road}/Users/Ann", "name": "mine.txt"}, content=b"m").json()["path"] == "Users/Ann/mine.txt"
    assert ed.get("/api/search", params={"q": "mine"}).json()["results"] == []


def test_the_other_path_to_a_locked_drive_doesnt_say_what_drive_it_is(cl, road, monkeypatch, tmp_path_factory):
    """A volume can have another one inside it too. When that one is locked, Browse gave its name to accounts that aren't to
    know there is such a drive, by whatever other path they came. And there is no way in by it, for the owner either."""
    at, real = "Volume2/more", os.path.realpath
    os.symlink(_full("Volume3"), _full(at))
    monkeypatch.setattr(os.path, "realpath", lambda p, **k: os.path.normpath(p) if str(p).startswith(_full(at)) else real(p, **k))
    _account(cl, "Ed"), _account(cl, "Kid", folders=["Volume2"])
    ed, kid = _signin("Ed"), _signin("Kid")
    page, doc, pdf = _page(cl, monkeypatch, tmp_path_factory), _file("In/a.txt"), _file("In/a.pdf", _pdf("one"))
    _write("Volume3/Taxes/2025.pdf")
    key = _phone(ed, f"{at}/Taxes")
    assert cl.post("/api/locked", json={"path": "Volume3"}).status_code == 200
    was, shut, gone = _all_there(), (400, {"detail": "That's in a locked folder"}), (404, {"detail": "not found"})
    nothing = {"folders": [], "files": []}
    for scanned, no in ((False, shut), (True, gone)):
        for folder in (at, f"{at}/Taxes"):
            # no scan has met it: like a folder that never was. Then it isn't there, as before
            assert _shown(ed, folder) == (gone if scanned else (200, {**nothing, "missing": True}))
            assert _shown(kid, folder) == gone and _shown(cl, folder)[0] == 200 and nothing.items() <= _shown(cl, folder)[1].items()
            for who, answer in ((ed, no), (cl, shut)):
                for way, r in _ways_in(who, folder, page, doc, pdf).items():
                    assert (r.status_code, r.json()) == answer, (scanned, way, folder)
            assert ed.post("/api/phone", json={"name": "Phone", "folder": folder}).json() == no[1]
        assert _anyone().post("/api/send", params={"name": "IMG_1.jpg"}, content=JPEG, headers=key).status_code in (400, 404, 409)
        assert _all_there() == was and not any(p.startswith("Volume") for p in _known())
        _scan()


def test_what_comes_in_by_that_path_is_indexed_where_it_is(cl, road, monkeypatch, tmp_path_factory):
    """Where the place is allowed all of it goes on, as a phone's backup that was set up by that path once: the file is known by
    the folder's own path from the start. By the other one the next scan forgot it again, with its tags."""
    from onenas import db, organize
    _account(cl, "Ed")
    ed = _signin("Ed")
    _folder("In/Drop"), _folder("In/Old/Deep")
    page, doc, pdf = _page(ed, monkeypatch, tmp_path_factory), _file("In/a.txt", tags=["kept"]), _file("In/a.pdf", _pdf("one"))
    two, three, four = _file("In/two.txt", tags=["two"]), _file("In/three.txt", tags=["three"]), _file("In/four.txt", tags=["four"])
    at = f"{road}/In/Drop"
    said = {way: r.json() for way, r in _ways_in(ed, at, page, doc, pdf).items()}
    assert (said["upload"]["path"], said["new folder"]["path"], said["scan"]["path"], said["PDF"]["path"]) == (
        "In/Drop/b.txt", "In/Drop/New", "In/Drop/Lease.pdf", "In/Drop/Out.pdf")
    assert said["move"] == {"moved": 1, "errors": []}
    assert _anyone().put(_link(ed, at), params={"name": "c.txt"}, content=b"c").status_code == 200
    assert _anyone().post("/api/send", params={"name": "IMG_1.jpg"}, content=JPEG, headers=_phone(ed, at)).status_code == 200
    # a place typed in Review, and a rule's
    assert ed.post(f"/api/suggestions/{_waiting(two, 'In/two.txt')}/approve", json={"to_path": f"{at}/2.txt"}).json() == {"to_path": "In/Drop/2.txt"}
    with db.connect() as c:
        it = c.execute("SELECT * FROM items WHERE id = %s", (three,)).fetchone()
        sid = organize.propose(c, it, {"confidence": 1.0, "suggested_folder": at, "suggested_name": "", "tags": [], "reason": "Rule: x", "by_rule": True})
        assert organize.approve(c, sid) == "In/Drop/three.txt"
    assert ed.post("/api/fs/rename", json={"path": f"{road}/In/Old", "name": "New"}).json() == {"path": "In/New"}
    assert ed.post("/api/fs/move", json={"folders": [f"{road}/In/New/Deep"], "item_ids": [four], "to": f"{road}/In"}).json() == {"moved": 1, "errors": []}
    # the iPhone app looks at what's in the folder first, before it sends a photo there
    look = lambda: [[f["name"] for f in ed.get("/api/browse", params={"path": p}).json()["files"]] for p in ("In/Drop", at)]
    assert look()[0] == look()[1] == ["2.txt", "a.txt", "b.txt", "c.txt", "IMG_1.jpg", "Out.pdf", "three.txt"]
    known = _known()
    assert not any(p.startswith("Volume2") for p in known), sorted(known)
    assert {p: known[p] for p in ("In/Drop/a.txt", "In/Drop/2.txt", "In/Drop/three.txt", "In/four.txt")} == {
        "In/Drop/a.txt": (doc, ["kept"]), "In/Drop/2.txt": (two, ["two"]), "In/Drop/three.txt": (three, ["three"]), "In/four.txt": (four, ["four"])}
    _scan()
    after = _known()
    assert {**after, "In/Drop/Lease.pdf": 0} == {**known, "In/Drop/Lease.pdf": 0} and os.path.isdir(_full("In/Deep"))
    assert look()[0] == look()[1] and "Lease.pdf" in look()[1]
    # the rest of the volume is a place of its own, as before
    assert ed.post("/api/fs/upload", params={"path": "Volume2/Films", "name": "f.txt"}, content=b"f").json()["path"] == "Volume2/Films/f.txt"


def test_the_folder_that_has_the_main_folder_in_it_stays_where_it_is(cl, road):
    """The folder above that place wasn't looked into: an editor could take everything along with it, to another drive too,
    everybody's private folders with the rest."""
    _account(cl, "Ed"), _account(cl, "Ann")
    _file("Users/Ann/Diary/may.txt"), _file("In/a.txt")
    _scan()
    said = "Your main folder or another drive is inside that one, so it stays where it is"
    was = _all_there()
    for who in (_signin("Ed"), cl):
        r = who.post("/api/fs/rename", json={"path": "Volume2/@home", "name": "old"})
        assert (r.status_code, r.json()) == (400, {"detail": said})
        assert who.post("/api/fs/move", json={"folders": ["Volume2/@home"], "to": "Volume3"}).json() == {"moved": 0, "errors": [f"Volume2/@home: {said}"]}
        assert who.post("/api/fs/trash", json={"folders": ["Volume2/@home"]}).json() == {"trashed": 0, "errors": [f"Volume2/@home: {said}"]}
        assert _all_there() == was
    assert _signin("Ed").post("/api/fs/rename", json={"path": "Volume2/Films", "name": "Movies"}).json() == {"path": "Volume2/Movies"}


def test_something_called_as_the_main_folder_goes_beside_it(cl, road):
    """Its place in there was taken for the main folder itself: "me" became " (2)" at the top of the NAS."""
    os.symlink(_full("Volume3"), _full("Volume2/more"))                 # and another volume met there, called otherwise
    _file("me/a.txt"), _file("more/b.txt")
    was = set(os.listdir(_full("")))
    assert cl.post("/api/fs/move", json={"folders": ["me"], "to": "Volume2/@home"}).json() == {"moved": 1, "errors": []}
    assert cl.post("/api/fs/move", json={"folders": ["more"], "to": "Volume2"}).json() == {"moved": 1, "errors": []}
    assert sorted(_known()) == ["Volume2/@home/me (2)/a.txt", "Volume2/more (2)/b.txt"]
    assert set(os.listdir(_full(""))) == was - {"me", "more"} and os.listdir(_full("Volume2/more (2)")) == ["b.txt"]
    r = cl.post("/api/fs/rename", json={"path": "Volume2/@home/me (2)", "name": "me"})
    assert r.status_code == 409 and "Volume2/@home/me (2)/a.txt" in _known()


# ---------------------------------------------------------------- accounts from before a name was refused
def test_the_owner_is_told_of_two_accounts_with_one_private_folder(cl):
    """Ann and "Ann." are both Users/Ann. Such a name is refused since, but nothing said that two accounts from before have
    one private folder between them, where each opens what the other keeps."""
    ann, bob, cleo = _account(cl, "Ann"), _account(cl, "Bob"), _account(cl, "Cleo")
    _rows("UPDATE users SET name = 'Ann.' WHERE id = %s RETURNING id", bob)
    diary = _file("Users/Ann/diary.txt")
    assert _signin("Ann.").get(f"/api/items/{diary}").status_code == 200
    told = lambda: {a["name"]: a.get("same_folder") for a in cl.get("/api/accounts").json()}
    assert told() == {"Ann": ["Ann."], "Ann.": ["Ann"], "Cleo": None}
    # with another name for one of them it's over, and what's in the folder stays with the other
    assert cl.put(f"/api/accounts/{bob}", json={"name": "Bob"}).status_code == 200
    assert told() == {"Ann": None, "Bob": None, "Cleo": None}
    assert [_signin(n).get(f"/api/items/{diary}").status_code for n in ("Ann", "Bob")] == [200, 404] and os.listdir(_full("Users/Bob")) == []


def test_two_whose_folders_only_nearly_have_one_name_are_told_nothing(cl, monkeypatch):
    """Ann and "ann." have one folder on a disk that doesn't tell capitals from small letters. On most disks each has its own,
    and the owner was told of a danger that isn't there."""
    _account(cl, "Ann")
    _rows("UPDATE users SET name = 'ann.' WHERE id = %s RETURNING id", _account(cl, "Bob"))
    told = lambda: {a["name"]: a.get("same_folder") for a in cl.get("/api/accounts").json()}
    assert told() == ({"Ann": ["ann."], "ann.": ["Ann"]} if _one_for_both() else {"Ann": None, "ann.": None})
    # whatever this disk is like: each of the two is there, and the disk says that they're two
    _folder("Users/ann")
    monkeypatch.setattr(os.path, "samefile", lambda a, b: os.path.normpath(a) == os.path.normpath(b))
    assert told() == {"Ann": None, "ann.": None}


# ---------------------------------------------------------------- a disk that takes users for Users
def test_private_files_are_private_on_a_disk_that_calls_the_folder_users(cl):
    """Some disks take users for Users (a TrueNAS dataset made for SMB, an exFAT or NTFS drive, a Mac's). Where the folder was
    there as users already, scans listed what's in it by that name, and the lists only kept private what's in Users: every
    account's search had everybody's private files, with a line of their text."""
    from onenas import accounts, config
    if not _one_for_both():
        pytest.skip("this disk tells users from Users")
    _folder("users")
    _account(cl, "Ann"), _account(cl, "Bob")
    ann, bob = _signin("Ann"), _signin("Bob")
    _write("users/Ann/Diary/may.txt"), _write("users/Bob/b.txt"), _write("Family/x.txt")
    links = _links(ann, "Users/Ann/Diary")
    _scan()
    diary = _rows("SELECT id FROM items WHERE name = 'may.txt'")[0]["id"]

    def private(top):
        assert _finds(bob) == ["Family/x.txt", f"{top}/Bob/b.txt"] and _finds(ann) == ["Family/x.txt", f"{top}/Ann/Diary/may.txt"]
        assert config.HOMES_FOLDER == top and sorted(_known()) == ["Family/x.txt", f"{top}/Ann/Diary/may.txt", f"{top}/Bob/b.txt"]
        assert ann.get("/api/me").json()["home"] == f"{top}/Ann" and ann.get(f"/api/items/{diary}").status_code == 200
        for way in ("users", "Users", "USERS"):
            assert [f["name"] for f in ann.get("/api/browse", params={"path": f"{way}/Ann/Diary"}).json()["files"]] == ["may.txt"], way
            assert bob.get("/api/browse", params={"path": f"{way}/Ann/Diary"}).status_code == 404
        assert [_anyone().get(link).status_code for link in links] == [200, 200]
    private("users")
    # by any other spelling in Settings it's this folder all the same
    assert cl.put("/api/settings", json={"homes_folder": "USERS"}).status_code == 200
    private("users")
    # somebody calls it Users after all, in the NAS's own file manager: the next scan finds what it knew
    os.rename(_full("users"), _full("Users"))
    _scan()
    private("Users")
    # and at a start, on a NAS where scans have listed them by the other name since before
    os.rename(_full("Users"), _full("uSers"))
    _rows("UPDATE items SET path = 'uSers' || substr(path, 6) WHERE path LIKE 'Users/%%' RETURNING id")
    assert "uSers/Ann/Diary/may.txt" in _finds(bob)
    accounts.ensure_homes()
    private("uSers")
    # A page that has been open since before asks for it by the name it had, and what's put in there is as private
    r = ann.post("/api/fs/upload", params={"path": "Users/Ann", "name": "june.txt"}, content=b"x")
    assert r.status_code == 200 and "uSers/Ann/june.txt" in _finds(ann) and _finds(bob) == ["Family/x.txt", "uSers/Bob/b.txt"]


def test_a_file_that_was_listed_by_both_names_keeps_its_tags(cl):
    """Up to v0.23.19 what Ann put into her folder by the page was listed as Users/Ann/... there, and as users/Ann/... by the scans.
    At the first start with one name for both, the row that stayed was the page's, and what was known by the other was lost."""
    from onenas import accounts, config
    if not _one_for_both():
        pytest.skip("this disk tells users from Users")
    _folder("users")
    _account(cl, "Ann")
    _write("users/Ann/scanned.txt"), _write("users/Ann/sent.txt")
    _scan()
    _rows("DELETE FROM settings WHERE key = 'homes_folder' RETURNING key")
    config.HOMES_FOLDER = "Users"
    _rows("UPDATE items SET path = 'Users/Ann/sent.txt' WHERE path = 'users/Ann/sent.txt' RETURNING id")        # this one first by the page
    _rows("UPDATE items SET tags = '{keep}' RETURNING id")
    was = {p.split("/")[-1]: known for p, known in _known().items()}
    for there, too in (("users/Ann/scanned.txt", "Users/Ann/scanned.txt"), ("Users/Ann/sent.txt", "users/Ann/sent.txt")):
        _rows("INSERT INTO items (path, name, ext, size, mtime, seen_at) SELECT %s, name, ext, size, mtime, now() FROM items WHERE path = %s RETURNING id", too, there)
    assert len(_known()) == 4
    accounts.ensure_homes()
    assert config.HOMES_FOLDER == "users" and _known() == {f"users/Ann/{n}": known for n, known in was.items()}


def test_a_folder_thats_only_called_nearly_the_same_is_everybodys(cl):
    """(As it was before the fix above, which goes by what the disk says.) To a disk that tells them apart, a folder with nearly
    the name of the one that private folders are in is another folder, there first or beside it."""
    from onenas import accounts, config
    _write("Users./b.txt")                                  # alike as users is, and another folder on every disk but a Windows one
    accounts.ensure_homes()
    _scan()
    _account(cl, "Bob")
    assert os.path.isdir(_full("Users/Bob")) and config.HOMES_FOLDER == "Users" and _finds(_signin("Bob")) == ["Users./b.txt"]
    _write("Users/Bob/mine.txt")
    accounts.ensure_homes()
    _scan()
    assert config.HOMES_FOLDER == "Users" and _finds(_signin("Bob")) == ["Users./b.txt", "Users/Bob/mine.txt"]
    os.remove(_full("Users/Bob/mine.txt"))                   # with something in it, his folder isn't left behind for the others (test_last_look_web.py)
    _scan()
    assert cl.put("/api/settings", json={"homes_folder": "Users."}).status_code == 200 and config.HOMES_FOLDER == "Users."


# ---------------------------------------------------------------- a private folder stays where it is
def test_a_private_folder_keeps_its_place_and_its_accounts_name(cl):
    """An account could rename its own private folder in Browse, and its files were somebody else's from then on. That was cured
    with v0.23.18; but the owner could still do it to anybody's: give it another name, or another place."""
    uid = _account(cl, "Ed")
    diary, ed = _file("Users/Ed/Notes/diary.txt"), _signin("Ed")
    _file("Users/For all/x.txt"), _folder("Family")
    said = "That's Ed's private folder, called after the account, so it stays where it is. Give the account another name (Settings → Accounts) and the folder gets it too"

    def stays(who, why, path="Users/Ed"):
        r = who.post("/api/fs/rename", json={"path": path, "name": "Mine"})
        assert (r.status_code, r.json()) == (400, {"detail": why})
        assert who.post("/api/fs/move", json={"folders": [path], "to": "Family"}).json() == {"moved": 0, "errors": [f"{path}: {why}"]}
        assert os.listdir(_full("Users/Ed/Notes")) == ["diary.txt"] and _known()["Users/Ed/Notes/diary.txt"][0] == diary
    stays(cl, said)
    if _one_for_both():
        stays(cl, said, "users/ed")
    own = "That's your own folder: it stays where it is"
    stays(ed, own)
    assert ed.post("/api/fs/trash", json={"folders": ["Users/Ed"]}).json() == {"trashed": 0, "errors": [f"Users/Ed: {own}"]}
    assert cl.put(f"/api/accounts/{uid}", json={"disabled": True}).status_code == 200
    stays(cl, said)                                         # it's turned off for a while, and keeps its own
    assert cl.put(f"/api/accounts/{uid}", json={"disabled": False}).status_code == 200
    ed = _signin("Ed")
    # From the Trash he gets it back himself, so that way stays open to the owner
    assert cl.post("/api/fs/trash", json={"folders": ["Users/Ed"]}).json() == {"trashed": 1, "errors": []}
    assert ed.post("/api/trash/restore", json={"paths": ["_to_delete/Users/Ed"]}).json()["paths"] == ["Users/Ed"]
    # What's in it goes where they like, and so does a folder in Users that's no account's
    assert ed.post("/api/fs/rename", json={"path": "Users/Ed/Notes", "name": "Diary"}).json() == {"path": "Users/Ed/Diary"}
    assert cl.post("/api/fs/rename", json={"path": "Users/Ed/Diary", "name": "Notes"}).json() == {"path": "Users/Ed/Notes"}
    assert cl.post("/api/fs/move", json={"folders": ["Users/For all"], "to": "Family"}).json() == {"moved": 1, "errors": []}
    # Another name for the account is another one for the folder. Once there's no such account it's a folder like any other
    assert cl.put(f"/api/accounts/{uid}", json={"name": "Eddie"}).status_code == 200
    assert os.listdir(_full("Users")) == ["Eddie"] and ed.get(f"/api/items/{diary}").status_code == 200
    assert cl.delete(f"/api/accounts/{uid}").status_code == 200
    assert cl.post("/api/fs/rename", json={"path": "Users/Eddie", "name": "Ed's old files"}).json() == {"path": "Users/Ed's old files"}
    assert cl.post("/api/fs/move", json={"folders": ["Users/Ed's old files"], "to": "Family"}).json() == {"moved": 1, "errors": []}


def test_a_private_folder_from_the_trash_stays_private_when_theres_a_new_one(cl):
    """Whose private folder went to the Trash gets a new one at the next start. The one from the Trash then came back beside it, as
    "Users/Ed (2)": nobody's, and Ed saw nothing of it. The one they're all in came back as "Users (2)", open to everybody."""
    from onenas import accounts, config
    _account(cl, "Ed"), _account(cl, "Bob")
    ed, bob = _signin("Ed"), _signin("Bob")
    diary = _file("Users/Ed/diary.txt")
    assert cl.patch(f"/api/items/{diary}", json={"tags": ["mine"]}).status_code == 200

    def there_and_back(who, folder):
        assert cl.post("/api/fs/trash", json={"folders": [folder]}).json() == {"trashed": 1, "errors": []}
        accounts.ensure_homes()                             # a start
        assert sorted(os.listdir(_full(config.HOMES_FOLDER))) == ["Bob", "Ed"]
        return who.post("/api/trash/restore", json={"paths": [f"_to_delete/{folder}"]}).json()
    assert there_and_back(ed, "Users/Ed") == {"restored": 1, "paths": ["Users/Ed/Ed"], "errors": []}
    assert _finds(ed) == ["Users/Ed/Ed/diary.txt"] and _finds(bob) == [] and _known()["Users/Ed/Ed/diary.txt"][1] == ["mine"]
    # All of them: only the owner sees what came back, and gives it to whose it is
    assert there_and_back(cl, "Users")["paths"] == ["Users/Users"]
    assert _finds(cl) == ["Users/Users/Ed/Ed/diary.txt"] and _finds(ed) == _finds(bob) == []
    assert cl.post("/api/fs/move", json={"folders": ["Users/Users/Ed/Ed"], "to": "Users/Ed"}).json() == {"moved": 1, "errors": []}
    assert _finds(ed) == ["Users/Ed/Ed/diary.txt"] and _known()["Users/Ed/Ed/diary.txt"][1] == ["mine"]
    # and when they're in a folder that has other things in it, too
    _file("Family/x.txt")
    assert cl.post("/api/fs/move", json={"folders": ["Users"], "to": "Family"}).json()["moved"] == 1 and config.HOMES_FOLDER == "Family/Users"
    assert there_and_back(cl, "Family")["paths"] == ["Family/Users/Family"] and _finds(ed) == _finds(bob) == []
    # Any other folder that's there again is one of its own, as before
    _file("Docs/a.txt")
    assert cl.post("/api/fs/trash", json={"folders": ["Docs"]}).json()["trashed"] == 1
    _folder("Docs")
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/Docs"]}).json()["paths"] == ["Docs (2)"]


# ---------------------------------------------------------------- the original of a scan
def test_the_note_about_an_original_follows_an_account_to_its_new_name(cl):
    """A scan that was made searchable has its original kept, and the file's page says so to who may know where the file was then.
    That went by the folder among the originals, which keeps the old name: the account itself wasn't told any more, and whoever
    had the old name next was, of a file that can be seen by all by now."""
    dad = _account(cl, "Dad")
    scan, lost = (_file(f"Users/Dad/{n}.pdf", b"%PDF searchable") for n in ("scan", "lost"))
    for i, n in ((scan, "scan"), (lost, "lost")):
        _write(f"_originals/Users/Dad/{n}.pdf", b"%PDF as it was")
        _rows("INSERT INTO conversions (item_id, path, original, size) VALUES (%s, %s, %s, 15) RETURNING id", i, f"Users/Dad/{n}.pdf", f"_originals/Users/Dad/{n}.pdf")
    told = lambda who, i=scan: (who.get(f"/api/items/{i}").json()["conversion"] or {}).get("original")
    assert told(_signin("Dad")) == told(cl) == "_originals/Users/Dad/scan.pdf"
    assert cl.put(f"/api/accounts/{dad}", json={"name": "Papa"}).status_code == 200
    _account(cl, "Dad"), _account(cl, "Bob")
    papa = _signin("Papa")
    _folder("Family")
    assert told(papa) == told(cl) == "_originals/Users/Dad/scan.pdf"
    assert papa.post("/api/fs/move", json={"item_ids": [scan], "to": "Family"}).json()["moved"] == 1
    assert told(papa) == told(cl) == "_originals/Users/Dad/scan.pdf" and told(_signin("Dad")) is None and told(_signin("Bob")) is None
    assert set(papa.get(f"/api/items/{scan}").json()["conversion"]) == {"id", "original", "at"}
    # The original goes back in place of the copy, wherever that is now. One whose copy is gone goes to where it came from:
    # that's Papa's folder, and not the one of who is called Dad now
    ids = {r["path"]: r["id"] for r in _rows("SELECT id, path FROM conversions")}
    assert sorted(ids) == ["Users/Papa/lost.pdf", "Users/Papa/scan.pdf"]
    assert cl.post(f"/api/conversions/{ids['Users/Papa/scan.pdf']}/restore").json() == {"ok": True, "path": "Family/scan.pdf"}
    os.unlink(_full("Users/Papa/lost.pdf"))
    _scan()
    assert cl.post(f"/api/conversions/{ids['Users/Papa/lost.pdf']}/restore").json() == {"ok": True, "path": "Users/Papa/lost.pdf"}
    assert open(_full("Users/Papa/lost.pdf"), "rb").read() == b"%PDF as it was" and told(papa) is None


# ---------------------------------------------------------------- cured already, and held here
def test_the_links_of_an_account_thats_kept_to_some_folders_now(cl):
    """What an account shared went on being open to anybody with the link after the owner had kept the account to other folders.
    v0.23.18 cured it (accounts.link_stands): such a link stands for as long as the account may open the folder itself."""
    uid = _account(cl, "Ed")
    passport = _file("Family/Trip/passport.txt")
    _file("Other/x.txt")
    his, theirs = _links(cl, "Family/Trip"), _links(_signin("Ed"), "Family/Trip")
    assert _opens(*theirs) == [True] * 3
    assert cl.put(f"/api/accounts/{uid}", json={"folders": ["Other"]}).status_code == 200
    assert _signin("Ed").get("/api/browse", params={"path": "Family"}).status_code == 404
    assert _opens(*theirs) == [False] * 3 and _opens(*his) == [True] * 3
    assert [_anyone().get(f"{share}/f/{passport}").status_code for share in (theirs[0], his[0])] == [404, 200]
    assert cl.put(f"/api/accounts/{uid}", json={"folders": []}).status_code == 200 and _opens(*theirs) == [True] * 3


def test_only_the_owner_puts_things_right_into_the_folder_of_the_private_ones(cl):
    """An account could put a file or a folder right into Users, beside the private folders, and lost sight of it there; a new
    folder would have been somebody's private one, some day. Cured by files._not_ours, which refuses it with a sentence."""
    _account(cl, "Ed")
    ed, plan, own = _signin("Ed"), _file("Shared/plan.txt"), _file("Users/Ed/own.txt")
    why = "Everybody's private folders are in Users, so only the owner can do that"
    r = ed.post("/api/fs/upload", params={"path": "Users", "name": "b.txt"}, content=b"b")
    assert (r.status_code, r.json()) == (400, {"detail": why})
    r = ed.post("/api/fs/folder", json={"path": "Users", "name": "New"})
    assert (r.status_code, r.json()) == (400, {"detail": why})
    assert ed.post("/api/fs/move", json={"item_ids": [plan], "to": "Users"}).json() == {"moved": 0, "errors": [f"Shared/plan.txt: {why}"]}
    assert os.listdir(_full("Users")) == ["Ed"]
    # The owner may, and Ed in his own
    assert cl.post("/api/fs/upload", params={"path": "Users", "name": "b.txt"}, content=b"b").json()["path"] == "Users/b.txt"
    assert ed.post("/api/fs/upload", params={"path": "Users/Ed", "name": "b.txt"}, content=b"b").json()["path"] == "Users/Ed/b.txt"
    assert ed.post("/api/fs/folder", json={"path": "Users/Ed", "name": "New"}).status_code == 200
    assert ed.post("/api/fs/move", json={"item_ids": [own], "to": "Users/Ed/New"}).json() == {"moved": 1, "errors": []}


def test_the_first_answer_after_a_start_knows_that_there_is_a_password(cl, monkeypatch):
    """Whoever opened the sign-in page right after a start would be asked to create a password, as on a new NAS, it was noted.
    That can't happen: the settings are read before the first page is answered (api.Guard)."""
    from onenas import config
    monkeypatch.setitem(config.AUTH, "hash", None)
    monkeypatch.setattr(config, "_refreshed", 0.0)
    assert _anyone().get("/api/auth/state").json()["needs_password"] is False
