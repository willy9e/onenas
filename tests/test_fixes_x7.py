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


# ---------------------------------------------------------------- what Ask tells an account of
def _ask(c, q, **more):
    """A question, answered. The reply's lines, and what the stand-in for the AI was sent (None: it wasn't asked)."""
    r = c.post("/api/ask", json={"messages": [{"role": "user", "content": q}], **more})
    assert r.status_code == 200, r.text
    return [json.loads(x) for x in r.text.strip().split("\n")]


def _one(lines, key):
    """The one line of a reply that has this in it."""
    found = [x[key] for x in lines if key in x]
    assert len(found) == 1, (key, lines)
    return found[0]


def _hear(monkeypatch):
    """What the AI is sent with each question from here on."""
    from addon_ai import ask
    real, sent = ask.requests.post, []

    def post(url, **kw):
        if url.endswith("/api/chat") and kw.get("stream"):
            sent.append(json.dumps(kw["json"], ensure_ascii=False))
        return real(url, **kw)
    monkeypatch.setattr(ask.requests, "post", post)
    return sent


def test_ask_leaves_out_what_an_account_hides(cl, monkeypatch):
    """The name and summary of a picture marked sensitive were in the answer's sources, its total and the list of a change."""
    vec = str([0.01 * (i % 7) for i in range(768)])              # like every question, to the stand-in AI: near in meaning
    night = _file("Shots/night.jpg", title="Duke beach night", summary="Nobody has anything on", text_content="Duke receipt", amount=120,
                  doc_date="2026-03-01", sensitive=True, embedding=vec)
    bill = _file("Bills/duke.pdf", title="Duke bill", summary="A bill", text_content="Duke bill", amount=80, doc_date="2026-03-01", embedding=vec)
    kid_id = _account(cl, "Kid"); _account(cl, "Mom"); _account(cl, "Dad")
    assert cl.put(f"/api/accounts/{kid_id}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    kid, mom, dad = _signin("Kid"), _signin("Mom"), _signin("Dad")
    assert mom.put("/api/prefs", json={"photos.sensitive": "hide"}).status_code == 200         # by its own choice: Search leaves them out too
    sent = _hear(monkeypatch)
    text = "tag everything from Duke as power"
    for who, sees in ((kid, [bill]), (mom, [bill]), (dad, [night, bill]), (cl, [night, bill])):
        # by its words, by what it means, and for a total
        for q in ("Where is the Duke receipt?", "something with no word of it", "How much did I pay Duke?"):
            sent.clear()
            lines = _ask(who, q)
            assert sorted(s["id"] for s in _one(lines, "sources")) == sorted(sees), q
            assert ("Nobody has anything on" in sent[0], "night.jpg" in sent[0]) == (night in sees, night in sees), q
        tot = _one(lines, "totals")
        assert tot["n"] == len(sees) and tot["sum"] == (200 if night in sees else 80) and sorted(x["id"] for x in tot["items"]) == sorted(sees)
        assert sorted(_plan(who, text)["ids"]) == sorted(sees)
    # nor is one changed by its number, which is easily guessed
    assert _apply(kid, text, [night, bill])["done"] == 1
    assert _tags(night, bill) == {night: [], bill: ["power"]}
    assert _apply(dad, text, [night, bill])["done"] == 1 and _tags(night) == {night: ["power"]}
