"""Accounts, what each of them may see, and what follows a folder when its name changes. Each test here failed before its fix,
but for those that say what had cured it already."""
import json
import os

import pytest

from conftest import client, reset_db

OTHER = "Another-Strong-Pass-88"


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
