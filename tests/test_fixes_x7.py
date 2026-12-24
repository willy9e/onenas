"""Fixes to Ask, to changes made by asking, and to the addresses and options they go by: where files may be moved
to in words, what an account is told of, how a request is read, and what's said when something isn't there."""
import json
import os

import pytest

from conftest import client, reset_db

OTHER = "Another-Strong-Pass-88"


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    """Signed in as the owner, with the AI add-on and a NAS folder of its own: its top and its Trash are nobody else's."""
    reset_db()
    t = client(addons=("ai",))
    from onenas import config
    (tmp_path / "nas").mkdir()
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path / "nas"))
    return t


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _dirs(*rels):
    for rel in rels:
        os.makedirs(_full(rel), exist_ok=True)


def _file(rel, body=b"x", **cols):
    """A file on disk and in the index, read already. Its id."""
    from onenas import db
    os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
    with open(_full(rel), "wb") as f:
        f.write(body)
    cols = {"path": rel, "name": os.path.basename(rel), "ext": os.path.splitext(rel)[1].lower(), "status": "done", "size": len(body), **cols}
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id", list(cols.values())).fetchone()["id"]


def _rows(sql, *args):
    from onenas import db
    with db.connect() as c:
        return [dict(r) for r in c.execute(sql, args)]


def _path(i):
    return _rows("SELECT path FROM items WHERE id = %s", i)[0]["path"]


def _tags(*ids):
    return {r["id"]: r["tags"] for r in _rows("SELECT id, tags FROM items WHERE id = ANY(%s)", list(ids))}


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


def _ok(r):
    assert r.status_code == 200, r.text
    return r.json()


def _plan(c, text, **more):
    return _ok(c.post("/api/ask/plan", json={"text": text, **more}))["action"]


def _apply(c, text, ids, **more):
    return _ok(c.post("/api/ask/apply", json={"text": text, "ids": ids, **more}))


# ---------------------------------------------------------------- where files may be moved to by asking
def test_a_move_asked_for_goes_only_where_a_move_by_hand_does(cl, tmp_path):
    """An editor could have shared files put into a locked folder they aren't even shown, and the next scan forgot
    them for everybody. The same for the Trash (which empties itself), an app's library and OneNAS's own folders."""
    _account(cl, "Ed")
    ed = _signin("Ed")
    sf = _file("In/policy.pdf", correspondent="State Farm", text_content="State Farm policy")
    _dirs("Taxes", "Vault/2024", "Cat.lrdata/previews", "_to_delete", "_originals")
    assert _ok(cl.post("/api/locked", json={"path": "Vault"}))["folders"] == ["Vault"]
    (tmp_path / "elsewhere").mkdir()
    os.symlink(tmp_path / "elsewhere", _full("Taxes/link"))
    trash, app, ours, shut, out = "Use the Trash page", "app library", "keeps that name for itself", "locked folder", "isn't a place inside OneNAS"
    for who in (cl, ed):
        for to, why in (("Vault", shut), ("Vault/2024", shut), ("Vault/New", shut), ("_to_delete", trash), ("_to_delete/x", trash),
                        ("_originals", ours), ("_originals/x", ours), ("Taxes/.onenas-x", ours), ("Taxes/.onenas-x/y", ours),
                        ("Cat.lrdata", app), ("Cat.lrdata/previews", app), ("Taxes/link", out), ("Taxes/link/x", out)):
            text = f"move everything from State Farm into {to}"
            for r in (who.post("/api/ask/plan", json={"text": text}), who.post("/api/ask/apply", json={"text": text, "ids": [sf]})):
                assert r.status_code == 400 and why in r.json()["detail"], (to, r.text)
            assert _path(sf) == "In/policy.pdf" and os.path.exists(_full("In/policy.pdf")), to
    assert _rows("SELECT * FROM moves") == [] and not os.path.exists(_full("Vault/New")) and os.listdir(tmp_path / "elsewhere") == []
    # what was said before still is, before any of that
    for to, code, why in (("Nowhere/x", 400, "no folder called “Nowhere”"), ("Users/Mom", 403, "can't put files there")):
        r = ed.post("/api/ask/plan", json={"text": f"move everything from State Farm into {to}"})
        assert r.status_code == code and why in r.json()["detail"], r.text
    # a tag or a category may be called whatever it likes
    assert _plan(cl, "tag everything from State Farm as vault")["ids"] == [sf]
    # and into a folder that isn't any of those, or a new one in it, it goes
    text = "move everything from State Farm into Taxes/2024"
    assert _plan(ed, text)["ids"] == [sf]
    assert _apply(ed, text, [sf])["done"] == 1 and _path(sf) == "Taxes/2024/policy.pdf"
