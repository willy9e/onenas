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
