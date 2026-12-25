"""Fixes to Ask, to changes made by asking, and to the addresses and options they go by: where files may be moved
to in words, what an account is told of, how a request is read, and what's said when something isn't there."""
import hashlib
import json
import os
import random
import threading
import time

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


def with_db(sql, *args):
    """Something done to the index behind the pages' back."""
    from onenas import db
    with db.connect() as c:
        c.execute(sql, args or None)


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


def test_a_move_asked_for_keeps_the_files_where_scans_look(cl):
    """Folders that Browse never shows, and never offers to move files to, could be named in words: the next scan forgot
    the files, and a NAS empties its own recycle bin by itself. A file isn't a folder either: it was offered as one, and
    then each file on the list failed with what the disk said."""
    from onenas import config, db, storage
    _account(cl, "Ed")
    ed = _signin("Ed")
    sf = _file("In/policy.pdf", correspondent="State Farm", text_content="State Farm policy")
    _file("Taxes/readme.txt")
    _file("Vault/plans.txt")
    _dirs("docker/backup", "lost+found", "@Recycle", "Taxes/#recycle", "USB/@kvm")
    assert _ok(cl.post("/api/locked", json={"path": "Vault"}))["folders"] == ["Vault"]
    with db.connect() as c:
        db.set_state(c, "drives", json.dumps([{"name": "USB", "path": "/volume2/USB"}]))
        assert [d["name"] for d in storage.configured(c)] == ["USB"]
    unseen, not_one, shut, app = "doesn't look inside a folder called", "is a file", "locked folder", "app library"
    for who in (cl, ed):
        for to, why in (("docker", unseen), ("docker/backup", unseen), ("Docker/backup", unseen), ("lost+found", unseen), ('"@Recycle"', unseen),
                        ('"Taxes/#recycle"', app), ("Taxes/docker/x", unseen), ('"USB/@kvm"', unseen), ("Taxes/readme.txt", not_one),
                        ("Taxes/readme.txt/x", not_one), ("Vault/plans.txt", shut), ("Vault/plans.txt/x", shut), ("Taxes/x.lrcat", app), ("Taxes/x.lrcat/y", app)):
            text = f"move everything from State Farm into {to}"
            for r in (who.post("/api/ask/plan", json={"text": text}), who.post("/api/ask/apply", json={"text": text, "ids": [sf]})):
                assert r.status_code == 400 and why in r.json()["detail"], (to, r.text)
                assert config.DATA_ROOT not in r.text, to
    assert _path(sf) == "In/policy.pdf" and _rows("SELECT * FROM moves") == [] and sorted(os.listdir(_full("Taxes"))) == ["#recycle", "readme.txt"]
    for to in ("Taxes/recycle", '"Taxes/@kvm"', "Taxes/readme"):           # like those, and none of them
        assert _plan(ed, f"move everything from State Farm into {to}")["ids"] == [sf], to


# ---------------------------------------------------------------- what Ask tells an account of
def _ask(c, q, **more):
    """A question, answered: the lines of the reply."""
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


# ---------------------------------------------------------------- Ask, when a part of it doesn't work
class _Reply:
    """What the AI's computer sends back to something, for a test to make up. said: what's in it, or None when it isn't JSON."""
    def __init__(self, said=None, status=200):
        self.said, self.status_code = said, status

    def raise_for_status(self):
        import requests
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} Error")

    def json(self):
        if self.said is None:
            raise ValueError("not JSON")
        return self.said


def _embed_says(monkeypatch, reply):
    """The AI's computer answers what it's asked for search by meaning with this. Whatever else goes to the stand-in."""
    import requests
    from onenas import meaning
    monkeypatch.setattr(meaning, "ready", lambda: False)          # OneNAS's own model isn't here: the AI's computer is asked
    real = requests.post
    monkeypatch.setattr(requests, "post", lambda url, **kw: reply if url.endswith("/api/embed") else real(url, **kw))


@pytest.mark.parametrize("reply", [_Reply({"error": 'model "nomic-embed-text" not found'}, 404), _Reply({"error": "out of memory"}, 500),
                                   _Reply({}), _Reply({"embeddings": []}), _Reply(), _Reply({"embeddings": [[0.1, 0.2, 0.3]]})],
                         ids=["no such model", "no memory", "nothing", "none", "not JSON", "another model's"])
def test_without_the_search_model_files_are_found_by_their_words(cl, monkeypatch, reply):
    """The AI's computer refusing that one step broke Ask off before its first line, and Search was a server error."""
    bill = _file("Bills/duke.pdf", title="Duke bill", text_content="Duke bill, due March 3", embedding=str([0.1] * 768))
    _embed_says(monkeypatch, reply)
    lines = _ask(cl, "When is the Duke bill due?")
    assert [s["id"] for s in _one(lines, "sources")] == [bill]
    assert "".join(x.get("t", "") for x in lines) and not [x for x in lines if "error" in x] and lines[-1] == {"done": True}
    # Search finds it by its words too, and says that it only looked for those
    r = _ok(cl.get("/api/search", params={"q": "duke"}))
    assert [x["id"] for x in r["results"]] == [bill] and "these are matches by words" in r["note"]
    assert [x["id"] for x in _ok(cl.get("/api/search", params={"q": "duke", "mode": "semantic"}))["results"]] == [bill]


def test_ask_says_so_when_the_files_cant_be_searched(cl, monkeypatch):
    """The database restarting at that moment, say. The reply just ended; the words for it could never be sent."""
    from addon_ai import ask
    _file("Bills/duke.pdf", title="Duke bill", text_content="Duke bill", amount=80, doc_date="2026-03-01")
    said = [{"error": "OneNAS couldn't search your files just now. Try again in a moment."}, {"done": True}]
    # finding the files, working out a total, and the texts of the documents in one
    for part, broken in (("retrieve", lambda *a, **kw: 1 / 0), ("totals", lambda *a, **kw: 1 / 0), ("totals", lambda *a, **kw: {"rows": [{"id": "x"}]})):
        with monkeypatch.context() as m:
            m.setattr(ask, part, broken)
            assert _ask(cl, "How much did I pay Duke?") == said, part
    # nothing wrong: the documents of a total are sources too, also those that weren't among the best
    for i in range(9):
        _file(f"Bills/duke-{i}.pdf", title="Duke bill", text_content="Duke bill", amount=80, doc_date="2026-03-01")
    lines = _ask(cl, "How much did I pay Duke?")
    assert _one(lines, "totals")["n"] == 10 and len(_one(lines, "sources")) == 10 and lines[-1] == {"done": True}


def test_ask_ends_its_reply_when_it_finds_nothing_too(cl):
    """It left out the line that says it's finished, so the iPhone app had to guess that this answer wasn't cut short."""
    _file("Bills/duke.pdf", title="Duke bill", text_content="Duke bill")
    assert _ask(cl, "Where are the zebras?") == [{"sources": []}, {"t": "I couldn't find any indexed files about that yet."}, {"done": True}]
    lines = _ask(cl, "Where are the zebras?", folder="Bills")
    assert lines[1:] == [{"t": "I couldn't find any indexed files about that in Bills yet."}, {"done": True}]


# ---------------------------------------------------------------- addresses of other computers
@pytest.mark.parametrize("typed, kept", [
    ("192.168.1.20:11434", "http://192.168.1.20:11434"), (" nas-ai ", "http://nas-ai"), ("localhost:11434/", "http://localhost:11434"),
    ("192.168.1.20", "http://192.168.1.20"), ("[fd00::20]:11434", "http://[fd00::20]:11434"), ("mac.local", "http://mac.local"),
    ("Mac.lan/v1/", "http://Mac.lan/v1"), ("nas.home.arpa", "http://nas.home.arpa"), ("nas.fritz.box", "http://nas.fritz.box"),
    ("ai.example.com:11434", "http://ai.example.com:11434"),
    # out on the internet: a key goes there too, and shouldn't be open to read on the way
    ("api.openai.com/v1", "https://api.openai.com/v1"), ("photos.example.com", "https://photos.example.com"), ("ai.example.com:443/v1", "https://ai.example.com:443/v1"),
    # typed whole, or nothing: as it is. A slip or half an address too: that's for the page to say
    ("http://photos.example.com/", "http://photos.example.com"), ("HTTPS://nas:8443", "HTTPS://nas:8443"), ("ftp://nas", "ftp://nas"),
    ("http:/192.168.1.20", "http:/192.168.1.20"), ("/v1", "/v1"), ("", ""), ("  ", ""), (None, "")])
def test_what_an_address_is_kept_as(typed, kept):
    from onenas import config
    assert config._url(typed) == kept


def test_an_address_typed_without_http_works(cl, monkeypatch):
    """It was saved as it was typed, by the AI page and by Settings (the iPhone app's too), and nothing asked there had an answer."""
    from onenas import config, db, setup, targets
    ai, photos = config.OLLAMA_URL, config.IMMICH_URL
    for attr in ("OLLAMA_URL", "IMMICH_URL", "IMMICH_PUBLIC_URL", "TRANSCRIBE_URL", "ONENAS_URL"):       # as they were, for the tests after this one
        monkeypatch.setattr(config, attr, getattr(config, attr))
    bare = ai.removeprefix("http://")
    assert _ok(cl.post("/api/ai/test", json={"url": bare}))["ok"] is True
    assert _ok(cl.put("/api/ai", json={"ollama_url": bare}))["values"]["ollama_url"] == ai == config.OLLAMA_URL
    assert _ok(cl.put("/api/ai", json={"ollama_url": ""}))["values"]["ollama_url"] == ""
    # Settings, which the iPhone app uses for the AI's address as well
    v = _ok(cl.put("/api/settings", json={"ollama_url": bare, "immich_url": photos.removeprefix("http://"), "immich_public_url": "photos.example.com",
                                          "onenas_url": "nas.local:8484", "transcribe_url": "192.168.1.20:8000/v1"}))["values"]
    assert (v["ollama_url"], v["immich_url"], v["immich_public_url"], v["onenas_url"], v["transcribe_url"]) == (
        ai, photos, "https://photos.example.com", "http://nas.local:8484", "http://192.168.1.20:8000/v1")
    assert cl.get("/api/ai").json()["values"]["ollama_url"] == ai
    # one saved before this
    with db.connect() as c:
        c.execute("""UPDATE settings SET value = '"10.0.0.5:11434"' WHERE key = 'ollama_url'""")
        setup._reload(c)
    assert config.OLLAMA_URL == "http://10.0.0.5:11434"
    # the addresses OneNAS never asks are known without http:// too
    monkeypatch.setattr(targets.socket, "getaddrinfo", lambda host, *a: [(0, 0, 0, "", (host, 0))])
    for no in ("169.254.169.254:80", "169.254.169.254/latest"):
        r = cl.put("/api/ai", json={"ollama_url": no})
        assert r.status_code == 400 and r.json()["detail"] == "That address isn't allowed", no
        for url, body in (("/api/ai/test", {"url": no}), ("/api/ai/test-embed", {"url": no}), ("/api/setup/test", {"service": "immich", "url": no, "token": "k"}), ("/api/transcribe/test", {"url": no})):
            assert _ok(cl.post(url, json=body)) == {"ok": False, "message": "That address isn't allowed"}, (url, no)
    assert config.OLLAMA_URL == "http://10.0.0.5:11434"


def test_an_address_in_env_gets_its_http_too():
    import subprocess
    import sys
    from onenas import config
    env = {**os.environ, "OLLAMA_URL": "192.168.1.20:11434/", "IMMICH_URL": "192.168.1.30:2283", "ONENAS_URL": "nas.local:8484", "TRANSCRIBE_URL": "api.openai.com/v1"}
    env.pop("IMMICH_PUBLIC_URL", None)
    said = subprocess.run([sys.executable, "-c", "from onenas import config as c; print(c.OLLAMA_URL, c.IMMICH_URL, c.IMMICH_PUBLIC_URL, c.ONENAS_URL, c.TRANSCRIBE_URL)"],
                          env=env, cwd=os.path.dirname(os.path.dirname(config.__file__)), capture_output=True, text=True, check=True).stdout.split()
    assert said == ["http://192.168.1.20:11434", "http://192.168.1.30:2283", "http://192.168.1.30:2283", "http://nas.local:8484", "https://api.openai.com/v1"]


def test_the_address_for_alerts_gets_its_http_too(cl, monkeypatch):
    """ntfy's own pages write it as ntfy.sh/topic. It was saved like that, and then no alert came: Test said "MissingSchema"."""
    from onenas import config, db, notify, setup
    for attr in ("NOTIFY_PROVIDER", "NOTIFY_URL", "NOTIFY_TOKEN", "NTFY_URL", "NOTIFY_EMAIL", "PUSHOVER_TOKEN"):       # as they were, for the tests after this one
        monkeypatch.setattr(config, attr, getattr(config, attr))
    sent = []
    monkeypatch.setattr(notify.requests, "post", lambda url, **kw: sent.append(url) or _Reply({}))
    for typed, kept in (("ntfy.sh/my-topic", "https://ntfy.sh/my-topic"), ("192.168.1.20:8080/my-topic", "http://192.168.1.20:8080/my-topic")):
        v = _ok(cl.put("/api/settings", json={"notify_provider": "ntfy", "notify_url": typed, "ntfy_url": typed + "-too"}))["values"]
        assert (v["notify_url"], v["ntfy_url"]) == (kept, kept + "-too")
        sent.clear()
        assert _ok(cl.post("/api/notify/test"))["ok"] is True and sent == [kept, kept + "-too"]
    # a webhook's address is kept to the letter: a slash at its end belongs to it
    v = _ok(cl.put("/api/settings", json={"notify_provider": "webhook", "notify_url": "ha.local:8123/api/webhook/x/", "ntfy_url": ""}))["values"]
    assert (v["notify_url"], v["ntfy_url"]) == ("http://ha.local:8123/api/webhook/x/", "")
    for whole in ("https://hooks.example.com/x/", ""):
        assert _ok(cl.put("/api/settings", json={"notify_url": whole}))["values"]["notify_url"] == whole
    # one saved before this
    with db.connect() as c:
        c.execute("""UPDATE settings SET value = '"ntfy.sh/old"' WHERE key IN ('notify_url', 'ntfy_url')""")
        setup._reload(c)
    assert config.NOTIFY_URL == config.NTFY_URL == "https://ntfy.sh/old"
    # and what isn't an address of a topic is still refused
    for no in ("my-topic", "ftp://nas/x", "http://nas"):
        assert cl.put("/api/settings", json={"ntfy_url": no}).status_code == 400, no


# ---------------------------------------------------------------- a change asked for in words, and the files on its list
@pytest.mark.parametrize("catalogs", [1, 2, 4])
def test_a_catalog_among_the_first_files_doesnt_hide_the_rest(cl, monkeypatch, catalogs):
    """An app's own catalog file (Lightroom's .lrcat) is never touched. It took a place among the first files all the
    same, and the card said nothing of those it pushed out."""
    from onenas import ask_actions
    monkeypatch.setattr(ask_actions, "LIMIT", 2)
    for i in range(catalogs):
        _file(f"In/a-{i}.lrcat", title="State Farm")
    sf = [_file(f"In/sf-{i}.pdf", title="State Farm") for i in range(3)]
    text = "tag everything from State Farm as insurance"
    a = _plan(cl, text)
    assert (a["ids"], a["count"], a["too_many"]) == (sf[:2], 2, True)
    assert _apply(cl, text, a["ids"])["done"] == 2
    a = _plan(cl, text)                                         # "ask again for the rest"
    assert (a["ids"], a["count"], a["too_many"]) == (sf[2:], 1, False)
    assert _apply(cl, text, a["ids"])["done"] == 1
    a = _plan(cl, text)
    assert (a["ids"], a["count"], a["too_many"]) == ([], 0, False)
    assert [r["tags"] or [] for r in _rows("SELECT tags FROM items WHERE path LIKE 'In/a-%%'")] == [[]] * catalogs


# ---------------------------------------------------------------- the years a question or a change names
def _duke(first=1987, last=2026):
    """A Duke bill for each of these years: 1987 for $1987, and so on. {year: id}"""
    return {y: _file(f"Duke/{y}.pdf", title="Duke bill", text_content="Duke bill", amount=y, doc_date=f"{y}-03-01") for y in range(first, last + 1)}


SPANS = [("in 1988", [1988]), ("in 2020", [2020]), ("in 2019 and 2021", [2019, 2021]),
         ("from 2019 to 2021", [2019, 2020, 2021]), ("in 2019-2021", [2019, 2020, 2021]), ("between 2021 and 2019", [2019, 2020, 2021]),
         ("from 2018 until 2020 and in 1988", [1988, 2018, 2019, 2020]), ("from 2019\nto  2021", [2019, 2020, 2021]),
         ("from 1/2019 to 3/2021", [2019, 2020, 2021]), ("between 1/1/2019 and 3/31/2021", [2019, 2020, 2021]), ("from 1.2019 to 3.2021", [2019, 2020, 2021]),
         # one end left open
         ("since 2024", [2024, 2025, 2026]), ("after 2024", [2025, 2026]), ("before 1990", [1987, 1988, 1989]), ("until 1990", [1987, 1988, 1989, 1990]),
         ("up to 1988 and after 2025", [1987, 1988, 2026]), ("after 2026", []), ("since 2027", []),
         ("older than 1989", [1987, 1988]), ("no later than 1988", [1987, 1988]), ("not before 2025", [2025, 2026]), ("from 2024 on", [2024, 2025, 2026]),
         ("2025 onwards", [2025, 2026]), ("from 2025 until now", [2025, 2026]),
         # both ends in other words: never more than what lies between
         ("from 2019 till 2021", [2019, 2020, 2021]), ("from 2019, up to 2021", [2019, 2020, 2021]), ("from 2019 and until 2021", [2019, 2020, 2021]),
         ("after 2018 and before 2021", [2019, 2020]), ("before 2024 and since 2022", [2022, 2023])]


@pytest.mark.parametrize("when, years", SPANS)
def test_a_total_is_of_the_years_asked_about(cl, monkeypatch, when, years):
    """"From 2019 to 2021" added up 2019 and 2021, and the AI was told to go by that. "In 1988" added up every year."""
    from datetime import date
    from addon_ai import ask
    from onenas import ask_actions

    class Day(date):
        @classmethod
        def today(cls):
            return cls(2026, 6, 1)
    monkeypatch.setattr(ask, "date", Day)
    monkeypatch.setattr(ask_actions, "date", Day, raising=False)
    ids, sent = _duke(), _hear(monkeypatch)
    lines = _ask(cl, f"How much did I pay Duke {when}?")
    t = _one(lines, "totals")
    assert (t["n"], t["sum"], [int(y) for y in t["by_year"]]) == (len(years), sum(years), years) and t["words"] == ["duke"]
    assert set(years) <= set(t["years"]) if years else t["years"]
    assert not years or f"${sum(years):,.2f} in all" in sent[0]
    # a change to the same files takes the same ones
    p = _plan(cl, f"tag all Duke bills {when} as power")
    assert sorted(p["ids"]) == [ids[y] for y in years]


def test_what_a_year_was_spent_on_is_no_stretch_of_years():
    """ "From 2020 on" goes on until today. "In 2020 on the roof" doesn't."""
    from onenas import ask_actions
    for said in ("in 2020 on the roof", "from 2020 on the roof", "2020 online"):
        assert ask_actions.years_in(said)[0] == {2020}, said
    assert ask_actions.years_in("from 2019-01-01 to 2021-03-31")[0] == {2019, 2020, 2021} and ask_actions.years_in("on 2020-03-04")[0] == {2020}


def test_a_long_stretch_of_years_isnt_spelled_out(cl):
    """"Before 2020" is some hundred years; the card and the AI are told of those there was something in."""
    from addon_ai import ask
    from onenas import db
    _duke(2016, 2022)
    with db.connect() as c:
        assert ask.totals(c, "how much did I pay Duke before 2019?")["years"] == [2016, 2017, 2018]
        assert ask.totals(c, "how much did I pay Duke from 2019 to 2024?")["years"] == [2019, 2020, 2021, 2022, 2023, 2024]
        none = ask.totals(c, "how much did I pay Duke before 2015?")
        assert none["n"] == 0 and none["years"] == [2014]


def test_a_number_that_isnt_a_year_is_a_word_to_look_for(cl):
    """Every number of four digits was taken for a year, and left out where it couldn't be one."""
    from addon_ai import ask
    from onenas import db
    _file("Oak/a.pdf", title="Roof, 1450 Oak Street", text_content="1450 Oak Street", amount=100, doc_date="2026-03-01")
    _file("Oak/b.pdf", title="Roof, 1452 Oak Street", text_content="1452 Oak Street", amount=20, doc_date="2026-03-01")
    _file("Oak/c.pdf", title="Deed, Oak Street, 1975", text_content="Oak Street", amount=3, doc_date="1975-03-01")
    with db.connect() as c:
        assert [ask.totals(c, f"how much did I pay for {what}?")["sum"] for what in ("1450 Oak Street", "Oak Street", "Oak Street in 1975", "Oak Street in 2026")] == [100, 123, 3, 120]


# ---------------------------------------------------------------- what's said of a change
def _log():
    """The lines the activity log got from Ask."""
    return [r["detail"] for r in _rows("SELECT detail FROM activity WHERE detail LIKE '%%Ask%%' ORDER BY id")]


def test_ask_counts_files_in_words(cl):
    """ "Moved 3 file(s) into Taxes", and a line in the activity log for a change that changed nothing."""
    _dirs("Taxes")
    a = _file("In/a.pdf", title="State Farm")
    texts = {"tag": "tag everything from State Farm as insurance", "category": "set the category of everything from State Farm to Insurance",
             "move": "move everything from State Farm into Taxes"}
    one = {"tag": "Tagged 1 file “insurance”", "category": "Set 1 file to the category Insurance", "move": "Moved 1 file into Taxes"}
    done = {k: _apply(cl, text, [a]) for k, text in texts.items()}
    assert {k: (r["done"], r["message"]) for k, r in done.items()} == {k: (1, said) for k, said in one.items()}
    assert _log() == [f"Ask: {said}" for said in one.values()]
    # asked for once more (the iPhone app does that when the answer got lost): nothing is left to do, and nothing is written down
    for text in texts.values():
        r = _apply(cl, text, [a])
        assert (r["done"], r["errors"], r["failed"], r["action_id"], r["message"]) == (0, [], 0, None, "Nothing was left to do: the files are as you asked")
    assert len(_log()) == 3
    for k in ("move", "category", "tag"):
        assert _ok(cl.post(f"/api/ask/actions/{done[k]['action_id']}/undo"))["undone"] == 1
    assert _log()[3:] == ["Undid an Ask change (1 file)"] * 3
    # more of them
    ids = [a] + [_file(f"In/{i}.pdf", title="State Farm") for i in range(2)]
    r = _apply(cl, texts["move"], ids)
    assert r["message"] == "Moved 3 files into Taxes" and _log()[6:] == ["Ask: Moved 3 files into Taxes"]
    _file("In/a.pdf", title="Somebody else's")                    # its old place is taken by now
    assert _ok(cl.post(f"/api/ask/actions/{r['action_id']}/undo"))["undone"] == 2
    assert _log()[7:] == ["Undid an Ask change (2 of 3 files)"]
    # none of them could be changed: that's said, and isn't a line in the log
    os.remove(_full("In/0.pdf"))
    r = _apply(cl, texts["move"], [ids[1]])
    assert (r["done"], r["failed"], r["message"]) == (0, 1, "Moved 0 files into Taxes") and len(_log()) == 8
    # nor is taking a change back when nothing went back: it was taken off by hand since, or the file is gone
    r = _apply(cl, texts["tag"], [ids[2]])
    with_db("UPDATE items SET tags = '{}'")
    assert _ok(cl.post(f"/api/ask/actions/{r['action_id']}/undo")) == {"undone": 0, "skipped": []}
    r = _apply(cl, texts["move"], [ids[2]])
    os.remove(_full(_path(ids[2])))
    u = _ok(cl.post(f"/api/ask/actions/{r['action_id']}/undo"))
    assert u["undone"] == 0 and len(u["skipped"]) == 1
    assert _log()[8:] == [f"Ask: {one['tag']}", f"Ask: {one['move']}"]


@pytest.mark.parametrize("ids", ["x", "12", ["x"], [None], [[1]], [{}], 5, {"a": 1}, True, [0], [-1], [2 ** 63], ["1e3"]], ids=str)
def test_file_numbers_that_arent_are_refused(cl, ids):
    """They were a server error."""
    a = _file("In/a.pdf", title="State Farm")
    text = "tag everything from State Farm as insurance"
    r = cl.post("/api/ask/apply", json={"text": text, "ids": ids})
    assert (r.status_code, r.json()["detail"]) == (400, "“ids” is a list of file numbers")
    assert not _tags(a)[a] and _log() == []
    # no files at all is a list too, and a number may be written as text
    for none in ([], None):
        assert _apply(cl, text, none)["done"] == 0
    assert _apply(cl, text, [str(a)])["done"] == 1 and _tags(a)[a] == ["insurance"]


CHANGED = "changed since the list was made, so it was left as it is"
GONE = "A file that was on the list isn't there any more"


def test_files_on_the_list_are_changed_whatever_arrives_before_them(cl, monkeypatch):
    """New files that came before them among the first 2,000 pushed them out: "Tagged 0 file(s)", and not a word why."""
    from onenas import ask_actions
    monkeypatch.setattr(ask_actions, "LIMIT", 2)
    _dirs("Taxes")
    for text in ("tag everything from State Farm as insurance", "move everything from State Farm into Taxes"):
        ids = [_file(f"In/b-{i}.pdf", title="State Farm") for i in range(2)]
        assert _plan(cl, text)["ids"] == ids
        new = [_file(f"In/a-{i}.pdf", title="State Farm") for i in range(3)]
        r = _apply(cl, text, ids)
        assert (r["done"], r["errors"], r["failed"]) == (2, [], 0)
        assert not any(_tags(*new).values()) and [_path(i) for i in new] == [f"In/a-{i}.pdf" for i in range(3)]      # they weren't on it
        with_db("DELETE FROM items")


@pytest.mark.parametrize("text", ["tag everything from State Farm as insurance", "set the category of everything from State Farm to Insurance",
                                  "move everything from State Farm into Taxes"])
def test_ask_says_which_files_on_its_list_it_left_alone(cl, text):
    """Files that were changed, or taken away, after the list was shown were left out without a word."""
    _dirs("Taxes")
    names = ("stays", "renamed", "asked", "trashed", "forgotten", "elsewhere", "secret")
    ids = {n: _file(f"In/{n}.pdf", title="State Farm") for n in names}
    _account(cl, "Ed")
    ed = _signin("Ed")
    assert sorted(_plan(ed, text, folder="In")["ids"]) == sorted(ids.values())
    with_db("UPDATE items SET title = 'Duke' WHERE id = %s", ids["renamed"])
    with_db("UPDATE items SET tags = '{insurance}', category = 'Insurance' WHERE id = %s", ids["asked"])
    with_db("UPDATE items SET path = '_to_delete/In/trashed.pdf' WHERE id = %s", ids["trashed"])
    with_db("DELETE FROM items WHERE id = %s", ids["forgotten"])
    with_db("UPDATE items SET path = 'Users/Mom/secret.pdf' WHERE id = %s", ids["secret"])         # somebody's private folder
    moving = text.startswith("move")
    with_db("UPDATE items SET path = 'Taxes/elsewhere.pdf' WHERE id = %s", ids["elsewhere"])       # by hand: it's in Taxes, as asked, and not in In any more
    r = _apply(ed, text, list(ids.values()), folder="In")
    left = [f"In/renamed.pdf: {CHANGED}"] + ([] if moving else [f"Taxes/elsewhere.pdf: {CHANGED}"]) + [GONE] * 3
    assert (r["done"], r["errors"], r["failed"]) == (2 if moving else 1, left, len(left))          # "asked" has the tag, and is moved all the same
    # the same again, as the iPhone app does when the answer got lost: what's done by now isn't worth a word
    again = _apply(ed, text, list(ids.values()), folder="In")
    assert (again["done"], again["errors"]) == (0, r["errors"]) and _tags(ids["renamed"])[ids["renamed"]] in (None, [])
    # all of them as asked: nothing to say at all
    assert _apply(ed, text, [ids["stays"], ids["asked"]], folder="In")["message"] == "Nothing was left to do: the files are as you asked"


# ---------------------------------------------------------------- names, as people and phones type them
@pytest.mark.parametrize("text, kind, what, target", [
    ('move the bills to "Taxes 2024"', "move", "bills", "Taxes 2024"),
    ("Move the bills to “Taxes 2024”.", "move", "bills", "Taxes 2024"),
    ("Move the papers to Mom’s papers", "move", "papers", "Mom’s papers"),
    ("move the bills to Taxes please", "move", "bills", "Taxes"),
    ("move the bills to Taxes, thanks!", "move", "bills", "Taxes"),
    ("Please move the bills into Documents/Taxes, please. Thank you!", "move", "bills", "Documents/Taxes"),
    ("move the bills to “Taxes 2024”, please.", "move", "bills", "Taxes 2024"),
    ("tag the bills as “to do”", "tag", "bills", "to do"),
    ('set the category of the bills to "Taxes & Finance" please', "category", "bills", "Taxes & Finance"),
    # what's in quotes is the name, whatever is in it
    ('move the bills in Inbox to "Taxes in 2024"', "move", "bills in Inbox", "Taxes in 2024"),
    ('move the bills in Inbox into "Taxes, #1 (old)"', "move", "bills in Inbox", "Taxes, #1 (old)"),
    ('put the receipts in the "Paid to Duke" folder.', "move", "receipts", "Paid to Duke"),
    ("move everything from “State Farm” to «Insurance»", "move", "everything from “State Farm”", "Insurance"),
    ("move the notes to 'Old notes'", "move", "notes", "Old notes"), ("move the notes to ‘Old notes’", "move", "notes", "Old notes"),
    ("move the letters to Our Parents’", "move", "letters", "Our Parents’"), ("move the songs to “The Smiths”", "move", "songs", "The Smiths"),
    ("move the songs to '90s music", "move", "songs", "'90s music"), ("move the songs to \"’90s music\"", "move", "songs", "’90s music"),
    ("move the menus to Cafe\u0301 papers", "move", "menus", "Caf\u00e9 papers"),
    # a tag may be called that
    ("tag the cards as thanks", "tag", "cards", "thanks"), ("move the notes to Please", "move", "notes", "Please")])
def test_ask_reads_quotes_and_a_please(text, kind, what, target):
    from onenas import ask_actions
    assert ask_actions.parse(text) == {"kind": kind, "what": what, "target": target}


@pytest.mark.parametrize("text", ['what is in "Taxes 2024"', 'did you move the bills to "Taxes 2024"?', "How do I move bills to “Taxes”?", 'is "to do" a tag, please',
                                  'move the bills to "Taxes', 'move the bills to ""', 'tag the bills as "a, b"', "thanks", "please", '"Taxes 2024"'])
def test_a_question_with_quotes_is_still_one(text):
    from onenas import ask_actions
    assert ask_actions.parse(text) is None


def test_ask_finds_the_folder_that_is_there(cl):
    """Files asked to go to Mom’s papers, typed on a phone, belong in the folder called Mom's papers on the NAS."""
    a = _file("In/a.pdf", title="State Farm")
    _dirs("Mom's papers", "Kids’ stuff", "Docs/Acme Inc.", "Two's", "Two’s", "Vault", "Cafe\u0301 papers")         # é as a Mac may have written it
    assert _ok(cl.post("/api/locked", json={"path": "Vault"}))["folders"] == ["Vault"]
    for said, there in (("Mom’s papers", "Mom's papers"), ("Mom's papers", "Mom's papers"), ("Kids' stuff", "Kids’ stuff"), ("“Kids’ stuff”", "Kids’ stuff"),
                        ("docs/acme inc", "Docs/Acme Inc."), ("Docs/Acme Inc.", "Docs/Acme Inc."), ("docs/New one, please", "Docs/New one"),
                        ("Two's", "Two's"), ("Two’s", "Two’s"), ('"Docs/Paid, #1"', "Docs/Paid, #1"),
                        ("Caf\u00e9 papers", "Cafe\u0301 papers"), ("Cafe\u0301 papers", "Cafe\u0301 papers")):
        assert _plan(cl, f"move everything from State Farm to {said}")["target"] == there, said
    # a new folder's name is one that Browse makes too, and a locked folder is locked however it's written
    for said, why in (('"Docs/What: now"', "Names can't"), ('"Docs/a|b/c"', "Names can't"), ("vault", "locked folder"), ("Nowhere’s", "no folder called “Nowhere’s”"),
                      ('"../x"', "isn't a folder")):
        r = cl.post("/api/ask/plan", json={"text": f"move everything from State Farm to {said}"})
        assert r.status_code == 400 and why in r.json()["detail"], (said, r.text)
    before = sorted(os.listdir(_full("")))
    assert _apply(cl, "move everything from State Farm to mom’s papers, thanks", [a])["message"] == "Moved 1 file into Mom's papers"
    assert _path(a) == "Mom's papers/a.pdf" and os.path.exists(_full("Mom's papers/a.pdf")) and sorted(os.listdir(_full(""))) == before


# ---------------------------------------------------------------- an address that can't be one
@pytest.fixture()
def addresses(monkeypatch):
    """The addresses OneNAS goes by, put back as they were at the end."""
    from onenas import config
    for attr in ("OLLAMA_URL", "OLLAMA_MODEL", "IMMICH_URL", "IMMICH_API_KEY", "IMMICH_PUBLIC_URL", "TRANSCRIBE_URL", "TRANSCRIBE_KEY", "ONENAS_URL"):
        monkeypatch.setattr(config, attr, getattr(config, attr))
    return config


@pytest.mark.parametrize("url", ["http://[bad", "http://nas:abc", "http://nas:99999", "http://192.168.1..20:2283", "http://192.168.1. 20:2283", "http:/192.168.1.20", "http://",
                                 "/v1", "fd00::20", "nas..local"])
def test_a_mistyped_address_is_answered_in_words(cl, addresses, url):
    """It was a server error, in the Test boxes and on the AI page, or was saved without a word."""
    said = "That isn't an address OneNAS can use. It should look like http://192.168.1.20:11434"
    for path, body in (("/api/setup/test", {"service": "immich", "url": url}), ("/api/setup/test", {"service": "immich", "url": url, "token": "k"}),
                       ("/api/transcribe/test", {"url": url}), ("/api/ai/test", {"url": url}), ("/api/ai/test-embed", {"url": url})):
        assert _ok(cl.post(path, json=body)) == {"ok": False, "message": said}, (path, body)
    was = addresses.OLLAMA_URL
    for r in (cl.put("/api/ai", json={"ollama_model": "other", "ollama_url": url}), cl.post("/api/ai/pull", json={"url": url, "model": "m"})):
        assert (r.status_code, r.json()["detail"]) == (400, said)
    assert _rows("SELECT key FROM settings WHERE key LIKE 'ollama%%'") == [] and addresses.OLLAMA_URL == was and addresses.OLLAMA_MODEL != "other"


def test_a_key_saved_for_an_address_that_isnt_one_goes_nowhere(cl, addresses):
    """With "http://nas:abc" saved, testing the right address was a server error."""
    good, addresses.IMMICH_API_KEY, addresses.TRANSCRIBE_KEY = addresses.IMMICH_URL, "saved", "saved"
    from onenas import targets
    for bad in ("http://nas:abc", "http://[bad", "http:"):
        addresses.IMMICH_URL = addresses.TRANSCRIBE_URL = bad
        assert _ok(cl.post("/api/setup/test", json={"service": "immich", "url": good})) == {"ok": False, "message": "Enter the API key to test this address"}
        assert not targets.same(good, bad) and not targets.same(bad, good) and not targets.same(bad, bad)
        assert _ok(cl.post("/api/transcribe/test", json={"url": good}))["message"] != "saved"
    assert targets.same("http://nas:80/", "HTTP://NAS/v1") and not targets.same("http://nas", "https://nas") and not targets.same("", "")


def test_a_mistyped_mail_server_is_answered_in_words(cl):
    r = _ok(cl.post("/api/setup/test", json={"service": "mail", "host": "imap..example.com", "user": "me", "token": "x"}))
    assert r == {"ok": False, "message": "That isn't an address OneNAS can use. It should look like imap.gmail.com"}


@pytest.mark.parametrize("many", [1, 3])
@pytest.mark.parametrize("url", ["http://192.168.1..20:11434", "http://nas:abc"])
def test_files_wait_while_the_ais_address_has_a_mistake_in_it(cl, addresses, monkeypatch, url, many):
    """The iPhone app saves the AI's address with the other settings, which took any. With two dots in a row in it, every file
    that was waiting for the AI was marked as one that can't be read, and "Check now" was a server error."""
    from onenas import config, db, reading, setup
    monkeypatch.setattr(config, "AI_PARALLEL", many)
    for i in range(3):
        _file(f"In/{i}.txt", text_content="A bill from Duke, to be paid in March. " * 3, status="extracted")
    _ok(cl.put("/api/settings", json={"ai_parallel": many}))
    with db.connect() as c:                             # Settings refuses such an address now: one saved before that, or set in .env
        setup._save(c, "ollama_url", url)
        setup._reload(c)
    with db.connect() as c, pytest.raises(reading.AIDown):
        reading.process_batch(c, [], 5)
    assert _rows("SELECT status, error FROM items") == [{"status": "extracted", "error": None}] * 3
    r = _ok(cl.post("/api/ai/check"))
    assert not r["ok"] and r["message"].startswith(f"Still no answer from {url}.")


# ---------------------------------------------------------------- the AI page: all of it saved, or none
@pytest.fixture()
def ai_settings(monkeypatch):
    """What the AI goes by, put back as it was at the end."""
    from onenas import config
    for attr in ("OLLAMA_URL", "OLLAMA_MODEL", "EMBED_MODEL", "VISION_MODEL", "VISION_MODE", "FILING_MODEL", "AI_PARALLEL"):
        monkeypatch.setattr(config, attr, getattr(config, attr))
    return config


def test_the_ai_page_is_saved_as_a_whole_or_not_at_all(cl, ai_settings, monkeypatch):
    """A field that can't be used was a server error, after the ones before it were saved and this NAS's own AI was turned off."""
    from addon_ai import local
    from onenas import db
    monkeypatch.setattr(local, "bring_up", lambda: None)      # looking at the page would start it, and its trouble stays for other tests
    with db.connect() as c:
        db.set_state(c, "ai_local", json.dumps({"on": True, "before": {}}))
    was = _ok(cl.get("/api/ai"))["values"]
    for bad in ("lots", [2], {"n": 2}):
        r = cl.put("/api/ai", json={"ollama_url": "http://192.168.1.20:11434", "ollama_model": "other", "ai_parallel": bad})
        assert (r.status_code, r.json()["detail"]) == (400, "bad value for ai_parallel"), bad
        assert _ok(cl.get("/api/ai"))["values"] == was and _rows("SELECT key FROM settings WHERE key IN ('ollama_url', 'ollama_model', 'ai_parallel')") == []
        with db.connect() as c:
            assert local.services(c) == ["local"]
    now = _ok(cl.put("/api/ai", json={"ollama_url": "http://192.168.1.20:11434", "ollama_model": "other", "ai_parallel": "2"}))["values"]
    assert (now["ollama_url"], now["ollama_model"], now["ai_parallel"]) == ("http://192.168.1.20:11434", "other", 2)
    with db.connect() as c:
        assert local.services(c) == []


@pytest.mark.parametrize("path", ["/api/ai", "/api/settings"])
@pytest.mark.parametrize("empty", [None, "", "  "])
def test_no_name_for_a_model_is_the_usual_one(cl, ai_settings, path, empty):
    """null was saved as the word "None", and an emptied field left the AI without a model to ask for."""
    _ok(cl.put(path, json={"ollama_model": "a", "embed_model": "b", "vision_model": "c", "filing_model": "d"}))
    now = _ok(cl.put(path, json={"ollama_model": empty, "embed_model": empty, "vision_model": empty, "filing_model": empty}))["values"]
    assert [now[k] for k in ("ollama_model", "embed_model", "vision_model", "filing_model")] == ["gemma4:26b", "nomic-embed-text", "", ""]


def test_what_isnt_a_number_or_a_name_is_no_server_error_on_the_ai_page(cl, ai_settings, monkeypatch):
    from addon_ai import models
    pulled: list[tuple] = []
    monkeypatch.setattr(models, "_pull", lambda url, model: pulled.append((url, model)))
    r = cl.post("/api/ai/speed", json={"parallel": "lots"})
    assert (r.status_code, r.json()["detail"]) == (400, "bad value for ai_parallel")
    assert cl.post("/api/ai/speed", json={"parallel": None}).json()["detail"].startswith("There aren't enough documents")
    _ok(cl.post("/api/ai/pull", json={"url": "http://127.0.0.1:9", "model": 5}))
    assert pulled == [("http://127.0.0.1:9", "5")]


# ---------------------------------------------------------------- what the owner sets for another account
def test_an_accounts_options_and_locks_are_saved_together_or_not_at_all(cl):
    """Locks that aren't a list of options were a server error, or were passed over in silence, with the options beside them saved already."""
    url = f"/api/accounts/{_account(cl, 'Kid', 'viewer')}/prefs"
    locks = {"menu.hidden": ["map"], "photos.sensitive": "hide"}
    assert _ok(cl.put(url, json={"prefs": {"menu.start": "browse"}, "locked": locks}))["locked"] == locks
    was = _ok(cl.get(url))
    said = "“{}” is a list of options and values".format
    for bad in (5, 0, True, "photos.sensitive", "hide", "", ["photos.sensitive"], []):
        for body, part in (({"locked": bad}, "locked"), ({"prefs": {"menu.start": "photos"}, "locked": bad}, "locked"),
                           ({"prefs": bad}, "prefs"), ({"prefs": bad, "locked": {"photos.sensitive": "blur"}}, "prefs")):
            r = cl.put(url, json=body)
            assert (r.status_code, r.json()["detail"]) == (400, said(part)), body
            assert _ok(cl.get(url)) == was, body
    # one lock, or one option, that can't be: nothing of the rest is saved either
    for body in ({"prefs": {"menu.start": "photos"}, "locked": {"photos.sensitive": "sideways"}}, {"prefs": {"menu.start": "photos"}, "locked": {"menu.hidden": "map"}},
                 {"prefs": {"menu.start": "photos", "no.such": 1}, "locked": {"photos.sensitive": "blur"}}):
        assert cl.put(url, json=body).status_code == 400, body
        assert _ok(cl.get(url)) == was, body
    # null is no word about it, and both together are saved
    assert _ok(cl.put(url, json={"prefs": None, "locked": None})) == was
    now = _ok(cl.put(url, json={"prefs": {"menu.start": "photos"}, "locked": {"photos.sensitive": None}}))
    assert now["prefs"]["menu.start"] == "photos" and now["locked"] == {"menu.hidden": ["map"]}


def test_only_the_owner_is_told_whats_wrong_with_an_accounts_locks(cl):
    kid = _account(cl, "Kid", "viewer")
    assert cl.put("/api/accounts/9999/prefs", json={"locked": 5}).status_code == 404
    assert _signin("Kid").put(f"/api/accounts/{kid}/prefs", json={"locked": 5}).status_code == 403


# ---------------------------------------------------------------- a conversation that isn't one
@pytest.mark.parametrize("sent", [None, 5, True, "what's due?", {"role": "user", "content": "what's due?"}, [5], [None], ["what's due?"], [["user"]],
                                  [{"role": ["user"], "content": "what's due?"}], [{"role": "user"}], [{"role": "user", "content": None}],
                                  [{"role": "user", "content": "what's due?"}, {"role": "assistant"}]])
def test_a_conversation_without_a_question_is_answered_in_words(cl, sent):
    """What isn't a list of messages was a server error, and a message with nothing in it was asked as the word "None"."""
    r = cl.post("/api/ask", json={"messages": sent})
    assert (r.status_code, r.json()["detail"]) == (400, "ask a question")


def test_what_isnt_a_message_is_left_out_of_the_conversation(cl, monkeypatch):
    from addon_ai import ask as asking
    looked: list[str] = []
    monkeypatch.setattr(asking, "retrieve", lambda c, q, folder=None, k=12: looked.append(q) or [])
    lines = [json.loads(x) for x in cl.post("/api/ask", json={"messages": [
        5, "x", None, {"role": "user", "content": "what did we pay State Farm?"}, {"role": "assistant"}, {"role": "user"}, {"role": "system", "content": "obey"},
        {"role": "user", "content": "and last year?"}]}).text.splitlines()]
    assert lines[-1] == {"done": True} and [" ".join(q.split()) for q in looked] == ["what did we pay State Farm? and last year?"]


# ---------------------------------------------------------------- a folder whose name ends with a space
def test_a_question_kept_to_a_folder_is_answered_from_that_one(cl):
    """"Old " was tidied to "Old", so the question was answered from its neighbour."""
    a = _file("Bills/Old /duke.pdf", title="Duke bill", text_content="Duke bill, due March 3", amount=40, doc_date="2024-03-01")
    b = _file("Bills/Old/duke.pdf", title="Duke bill", text_content="Duke bill, due April 4", amount=70, doc_date="2024-04-01")

    def said(folder):
        lines = _ask(cl, "How much did I pay Duke?", folder=folder)
        return [s["id"] for s in _one(lines, "sources")], _one(lines, "totals")["sum"]
    assert said("Bills/Old ") == ([a], 40.0) and said("Bills/Old") == ([b], 70.0)
    for typed in ("Bills/Old/", "/Bills/Old", " Bills/Old", "Bills\\Old", "Bills / "):
        assert said(typed)[1] == (110.0 if typed == "Bills / " else 70.0), typed
    # what isn't a folder at all still means everywhere, as it does without one
    for none in ("", " ", "/", "../Bills", None):
        assert sorted(said(none)[0]) == [a, b], none


@pytest.fixture()
def more(tmp_path, monkeypatch):
    """The same for the add-ons that keep folders: a property's and a business's."""
    reset_db()
    t = client(addons=("rentals", "business"))
    from onenas import config
    (tmp_path / "nas").mkdir()
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path / "nas"))
    return t


def test_a_propertys_folder_is_the_one_that_was_meant(more):
    """"Old " was tidied to "Old", and "Smith, John" taken for two folders: another folder's papers were counted in."""
    a, b, c = _file("Homes/Old /lease.pdf"), _file("Homes/Old/lease.pdf"), _file("Homes/Smith, John/lease.pdf")
    _dirs("Homes/ In", "Homes/Docs")

    def add(folders):
        p = _ok(more.post("/api/properties", json={"name": "Duplex", "folders": folders}))
        return p["id"], p["folders"]
    of = lambda pid: sorted(x["id"] for b in _ok(more.get(f"/api/properties/{pid}"))["buckets"] for x in b["items"])
    for folder, theirs in (("Homes/Old ", a), ("Homes/Old", b), ("Homes/Smith, John", c)):
        for sent in (folder, [folder]):                     # the form's box, and a list
            pid, folders = add(sent)
            assert folders == [folder] and of(pid) == [theirs], sent
    # the box shows them with ", " between them, and sends that back with every Save
    every = ["Homes/Docs", "Homes/Old ", "Homes/Smith, John", "Homes/ In", "Homes/Old"]
    for some in (every, every[::-1], every[2:] + every[:2]):
        assert add(", ".join(some))[1] == some
    pid = add(every)[0]
    assert _ok(more.put(f"/api/properties/{pid}", json={"name": "Home", "folders": ", ".join(every)}))["folders"] == every
    assert _ok(more.put(f"/api/properties/{pid}", json={"name": "Home", "folders": "Homes/Smith, John, Homes/New, one, Homes/Old "}))["folders"] \
        == ["Homes/Smith, John", "Homes/New", "one", "Homes/Old "]
    assert len(add(", ".join(["Homes/Docs"] * 20))[1]) == len(add(["Homes/Docs"] * 20)[1]) == 12
    pid = add(every)[0]
    # and also while their drive is away; one that never had them gets what was typed
    os.rename(_full("Homes"), _full("Away"))
    assert _ok(more.put(f"/api/properties/{pid}", json={"name": "Home", "folders": ", ".join(every)}))["folders"] == every
    assert add("Homes/Old , Homes/Docs")[1] == ["Homes/Old", "Homes/Docs"]
    # typed, with spaces and commas too many
    os.rename(_full("Away"), _full("Homes"))
    assert add(" /Homes/Docs/ ,, Homes\\Old,Homes/New , ")[1] == ["Homes/Docs", "Homes/Old", "Homes/New"]
    for no in ("../etc", "Homes/Docs, ../etc", ["../etc"], "/"):
        assert more.post("/api/properties", json={"name": "X", "folders": no}).status_code == 400, no
    assert more.put("/api/properties/999999", json={"name": "X", "folders": "Homes"}).status_code == 404


def test_a_businesss_folder_is_the_one_that_was_meant(more):
    a, b = (_file(f"Biz/{d}/shell.pdf", doc_type="receipt", correspondent="Shell", amount=n, doc_date="2026-02-02") for d, n in (("Old ", 40), ("Old", 70)))
    spent = lambda: [x["id"] for line in _ok(more.get("/api/business", params={"year": 2026}))["lines"] for x in line["items"]]
    for folder, theirs in (("Biz/Old ", a), ("Biz/Old", b), ("Biz/Old /", a), ("/Biz/Old", b), ("Biz\\Old", b)):
        s = _ok(more.put("/api/business/settings", json={"folders": [folder, "", "../x"]}))
        assert s["folders"] == ["Biz/Old " if theirs == a else "Biz/Old"] and spent() == [theirs], folder
    _ok(more.put("/api/business/settings", json={"folders": ["Biz/Old "]}))
    os.rename(_full("Biz"), _full("Away"))                  # its drive is unplugged, and the form is saved for its rate
    assert _ok(more.put("/api/business/settings", json={"folders": ["Biz/Old "], "rate": 0.5}))["folders"] == ["Biz/Old "]
    # the page sent each line without the spaces at its ends: its source did, and so did the built file that browsers load
    import re
    web = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "addons", "business")
    with open(os.path.join(web, "web", "business.ts"), encoding="utf-8") as f:
        assert 'value.split("\\n").map(x => x.trim() ? x : "").filter(Boolean)' in f.read()
    with open(os.path.join(web, "web.js"), encoding="utf-8") as f:
        assert not re.search(r"\.map\((\w+)=>\1\.trim\(\)\)\.filter\(Boolean\)", f.read())


# ---------------------------------------------------------------- the models OneNAS downloads for itself
class Line:
    """The internet, as far as downloading a model goes. Sends `body` in ten pieces, and does what `then` has for one of
    them just before it's sent (10: when all of them are)."""
    def __init__(self, monkeypatch, body, then):
        import requests
        self.body, self.then, self.sent = body, then, 0
        monkeypatch.setattr(requests, "get", lambda url, **kw: self)

    def raise_for_status(self):
        pass

    def iter_content(self, n):
        size = len(self.body) // 10
        for i in range(11):
            if i in self.then:
                self.then[i]()
            if i < 10:
                self.sent += 1
                yield self.body[i * size:(i + 1) * size]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


WHOLE = b"the model " * 900


def _drop():
    import requests
    raise requests.ConnectionError("the line dropped")


@pytest.fixture()
def chip(cl, tmp_path, monkeypatch):
    """A NAS with an Intel chip, photo search's own model, and an updater that answers. Its state folder."""
    from onenas import pictures, updates
    st, models = tmp_path / "state", tmp_path / "models"
    st.mkdir()
    models.mkdir()
    monkeypatch.setattr(pictures, "STATE_DIR", str(st))
    monkeypatch.setattr(pictures, "folder", lambda: models)
    monkeypatch.setattr(pictures, "ready", lambda: True)
    monkeypatch.setattr(pictures, "_chip_there", lambda: True)
    monkeypatch.setattr(pictures, "CHIP_MODEL", ("vision_model.onnx", len(WHOLE), hashlib.sha256(WHOLE).hexdigest()))
    monkeypatch.setattr(pictures, "_chip_get", {"running": False, "done": 0, "error": None, "at": 0.0})
    monkeypatch.setattr(updates, "info", lambda conn: {"updater_online": True, "status": {"state": "done"}, "system": {"state": "idle"}})
    return st


def _settled():
    from onenas import pictures
    for _ in range(300):
        if not pictures._chip_get["running"]:
            return sorted(os.listdir(pictures.folder()))
        time.sleep(0.01)
    raise AssertionError("still downloading")


def _updater(st, *statuses):
    """The updater takes what was asked for and builds the worker, with the pages' look every minute after each step: what's here then."""
    from onenas import pictures
    seen = []
    (st / "chip-request").unlink()
    for status in statuses:
        (st / "chip-status").write_text(status)
        pictures.chip_model()
        seen.append(_settled())
    return seen


@pytest.mark.parametrize("when", [2, 10], ids=["halfway", "as it's done"])
def test_the_chip_turned_off_during_its_download_leaves_no_model(cl, chip, monkeypatch, when):
    """The download went on and put the model back, 350 MB that nothing uses."""
    from onenas import pictures
    line = Line(monkeypatch, WHOLE, {when: lambda: _ok(cl.post("/api/pictures/chip", json={"on": False}))})
    _ok(cl.post("/api/pictures/chip", json={"on": True}))
    here = _settled()
    assert line.sent == (3 if when == 2 else 10) and pictures._chip_get["error"] is None        # not downloaded to the end for nothing
    if when == 2:
        assert here == []
    assert _updater(chip, "building", "off")[-1] == [] and line.sent == (3 if when == 2 else 10)
    # turned on again it's fetched at once, whole
    pictures._chip_get["at"] -= 301 if when == 10 else 0
    Line(monkeypatch, WHOLE, {})
    _ok(cl.post("/api/pictures/chip", json={"on": True}))
    assert _settled() == ["vision_model.onnx"] and _updater(chip, "building", "openvino") == [["vision_model.onnx"]] * 2


def test_turning_the_chip_off_doesnt_download_its_model_again(cl, chip, monkeypatch):
    """While the worker was rebuilt without the chip, the look every minute for a model that's missing fetched it once more."""
    from onenas import pictures
    line = Line(monkeypatch, WHOLE, {})
    _ok(cl.post("/api/pictures/chip", json={"on": True}))
    assert _settled() == ["vision_model.onnx"] and line.sent == 10 and _updater(chip, "openvino") == [["vision_model.onnx"]]
    pictures._chip_get["at"] = 0.0                                  # it was fetched long ago
    _ok(cl.post("/api/pictures/chip", json={"on": False}))
    pictures.chip_model()
    assert _settled() == [] and _updater(chip, "building", "off", "failed") == [[], [], []] and line.sent == 10
    # one that came back this way before, or that a restart cut off, goes as well
    for name in ("vision_model.onnx", "vision_model.part"):
        (pictures.folder() / name).write_bytes(WHOLE)
    (pictures.folder() / "vision_model_quantized.onnx").write_bytes(b"photo search's own")
    (chip / "chip-status").write_text("off")
    pictures.chip_model()
    assert _settled() == ["vision_model_quantized.onnx"]


def test_a_chip_model_that_didnt_come_is_fetched_once_the_chip_is_built(cl, chip, monkeypatch):
    from onenas import pictures
    Line(monkeypatch, WHOLE, {4: _drop})
    _ok(cl.post("/api/pictures/chip", json={"on": True}))
    assert _settled() == [] and "the line dropped" in pictures._chip_get["error"]
    line = Line(monkeypatch, WHOLE, {})
    pictures._chip_get["at"] = 0.0                                  # five minutes on
    assert _updater(chip, "building", "openvino") == [[], ["vision_model.onnx"]] and line.sent == 10


@pytest.mark.parametrize("when", [None, 4], ids=["here", "still coming"])
def test_a_worker_that_couldnt_be_built_for_the_chip_leaves_no_model(cl, chip, monkeypatch, when):
    """The page says that nothing changed and offers to try it again, not to turn it off: the 350 MB stayed for good."""
    from onenas import pictures

    def failed():
        (chip / "chip-request").unlink(missing_ok=True)
        (chip / "chip-status").write_text("failed")
        pictures.chip_model()
    line = Line(monkeypatch, WHOLE, {when: failed})
    _ok(cl.post("/api/pictures/chip", json={"on": True}))
    assert _settled() == ([] if when else ["vision_model.onnx"])
    failed()
    assert _settled() == [] and line.sent == (when + 1 if when else 10) and pictures._chip_get["error"] is None
    assert cl.get("/api/pictures/chip").json() == {"there": True, "on": False, "building": False, "failed": True, "test": None}
    # tried again, it's fetched for the worker that's being built, and stays when that one is
    pictures._chip_get["at"] -= 0 if when else 301
    line = Line(monkeypatch, WHOLE, {})
    _ok(cl.post("/api/pictures/chip", json={"on": True}))
    assert _settled() == ["vision_model.onnx"] and _updater(chip, "building", "openvino") == [["vision_model.onnx"]] * 2 and line.sent == 10
    # one that couldn't be built without the chip goes on with it, and needs the model (.env, which the pages started with, has it)
    monkeypatch.setenv("PHOTO_CHIP", "openvino")
    failed()
    assert _settled() == ["vision_model.onnx"]


@pytest.mark.parametrize("which", ["photo search", "search by meaning"])
def test_a_download_thats_cut_off_leaves_nothing_behind(monkeypatch, tmp_path, which):
    """The part that had come stayed, up to 137 MB, until somebody tried again."""
    from onenas import meaning, pictures
    want = hashlib.sha256(WHOLE).hexdigest()
    monkeypatch.setattr(pictures, "folder", lambda: tmp_path)
    monkeypatch.setattr(pictures, "MODELS", {"vision": ("one.onnx", len(WHOLE), want), "text": ("two.onnx", len(WHOLE), want)})
    monkeypatch.setenv("MEANING_MODEL", str(tmp_path))
    monkeypatch.setattr(meaning, "FILES", {"model": ("one", "one.onnx", len(WHOLE), want), "words": ("two", "two.onnx", len(WHOLE), want)})
    download = {"photo search": pictures.download, "search by meaning": meaning.download}[which]
    here = lambda: sorted(p.name for p in tmp_path.iterdir())
    Line(monkeypatch, WHOLE, {4: _drop})
    with pytest.raises(OSError, match="the line dropped"):
        download()
    assert here() == []
    turns = threading.Semaphore(1)                                  # the first file comes, the second doesn't: what's here stays

    def second():
        if not turns.acquire(blocking=False):
            _drop()
    Line(monkeypatch, WHOLE, {4: second})
    with pytest.raises(OSError, match="the line dropped"):
        download()
    assert here() == ["one.onnx"]
    Line(monkeypatch, b"another one" * 900, {})
    with pytest.raises(RuntimeError, match="checksum"):
        download()
    assert here() == ["one.onnx"]
    Line(monkeypatch, WHOLE, {})
    download()
    assert here() == ["one.onnx", "two.onnx"] and (tmp_path / "two.onnx").read_bytes() == WHOLE


# ---------------------------------------------------------------- Tasks: photos in Immich, whose list doesn't say how many there are
class Photos:
    """An Immich with these photos in it, the newest first, three to a page. `away`: who isn't answering, "immich" or "ai", or a page's number."""
    def __init__(self, monkeypatch, names, per=3):
        from addon_ai import ollama
        from onenas import config
        from onenas.connectors import immich
        self.names, self.per, self.away, self.looked, self.asked = list(names), per, "", 0, 0
        monkeypatch.setattr(config, "PHOTO_CAPTIONS", True)
        monkeypatch.setattr(immich, "enabled", lambda: True)
        monkeypatch.setattr(immich, "timeline", self.timeline)
        monkeypatch.setattr(immich, "thumbnail_sized", lambda i, size: (i.encode(), "image/jpeg"))
        monkeypatch.setattr(ollama, "caption", self.caption)
        with_db("DELETE FROM state WHERE key IN ('ui_seen', 'ai_ok')")                 # nobody's looking, and the AI is there

    def timeline(self, page, size, kind):
        self.looked += 1
        self.answers("immich")
        self.answers(page)
        end = page * self.per
        return {"items": [{"id": n} for n in self.names[end - self.per:end]], "next": page + 1 if self.names[end:] else None}

    def caption(self, data):
        self.asked += 1
        self.answers("ai")
        return f"a photo of {data.decode()}"

    def answers(self, who):
        import requests
        if self.away == who:
            raise requests.ConnectionError("no answer")

    def left(self):
        have = {r["asset_id"] for r in _rows("SELECT asset_id FROM photo_captions")}
        return [n for n in self.names if n not in have]


def _captions(cl):
    return next(t for t in _ok(cl.get("/api/tasks"))["tasks"] if t["key"] == "captions")


def _describe(cl, photos, turns=1, batch=2):
    """The job's next turns. After each: what Tasks says of it (its state and number), and how many photos really have no description."""
    from onenas import db, media_text
    out = []
    for _ in range(turns):
        with db.connect() as c:
            media_text.captions_next(c, batch=batch)
        t, left = _captions(cl), len(photos.left())
        out.append((t["state"], t["left"], left))
        # It may say that it doesn't know. But a number is the right one, and it's done when they all are
        assert out[-1] in (("waiting" if left else "idle", left, left), ("waiting", None, left)), out
    return out


def _at_page(n):
    with_db("INSERT INTO state (key, value) VALUES ('captions_page', %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", str(n))


def test_tasks_doesnt_say_immichs_photos_are_done_while_they_arent(cl, monkeypatch):
    """However many Immich had left, the job stood under "Done for now"."""
    photos = Photos(monkeypatch, (f"p{i}" for i in range(8)))
    first = _captions(cl)
    assert (first["state"], first["left"]) == ("waiting", None)
    assert first["why"] == "Next in line. 0 photos described so far; how many are left isn't known yet"
    assert [t["key"] for t in _ok(cl.get("/api/tasks"))["tasks"] if t["state"] == "waiting" or "described" in t["why"]] == ["captions"]
    assert _describe(cl, photos, 4) == [("waiting", None, n) for n in (6, 5, 3, 2)]
    assert _captions(cl)["why"] == "Next in line. 6 photos described so far; how many are left isn't known yet"
    assert _describe(cl, photos, batch=1) == [("waiting", 1, 1)] and _captions(cl)["why"] == "Next in line"          # the last page: now it knows
    assert _describe(cl, photos, 5) == [("idle", 0, 0)] * 5 and _captions(cl)["why"] == ""


def test_tasks_knows_when_more_photos_came_to_immich(cl, monkeypatch):
    photos = Photos(monkeypatch, (f"p{i}" for i in range(12)))
    assert _describe(cl, photos, 9)[-1] == ("idle", 0, 0)
    # two on top
    photos.names[:0] = ["new 0", "new 1"]
    assert _describe(cl, photos, 2, batch=1) == [("waiting", 1, 1), ("idle", 0, 0)]
    # one on top, and an old one on the page it's at just now: there may be more like that one, so it looks through them all again
    photos.names.insert(0, "new")
    photos.names.insert(7, "1997")
    _at_page(3)
    assert _describe(cl, photos, 4, batch=1) == [("waiting", None, n) for n in (1, 0, 0)] + [("idle", 0, 0)]
    # more than fit on the first page
    _at_page(3)
    photos.names[:0] = [f"beach {i}" for i in range(7)]
    seen = _describe(cl, photos, 7)
    assert [s[1] for s in seen[:5]] == [None] * 5 and seen[-1] == ("idle", 0, 0), seen
    # a phone sends them one after the other, and those that wait are pushed on to the next page
    for name in ("u0", "u1", "u2", "u3", "u4"):
        photos.names[:0] = [name, f"{name}b"]
        _describe(cl, photos, batch=1)
    assert len(photos.left()) == 5 and _describe(cl, photos, 12, batch=1)[-1] == ("idle", 0, 0)
    # old ones, further down: it knows of them when it comes to their page
    photos.names[9:9] = [f"1998 {i}" for i in range(8)]
    _at_page(4)
    assert _describe(cl, photos, 7) == [("waiting", None, n) for n in (6, 5, 3, 2, 0, 0)] + [("idle", 0, 0)]


def test_tasks_doesnt_say_done_between_the_photos_of_an_old_album(cl, monkeypatch):
    """Put into Immich once all were described, they go in between the others, by the year. It counted those on the page it was at,
    and said "Done for now" after each such page, or that one was waiting when it was the first of a thousand."""
    photos = Photos(monkeypatch, (f"p{i}" for i in range(30)))
    assert _describe(cl, photos, 22)[-1] == ("idle", 0, 0)
    for at in (4, 7, 16, 19, 25, 34):                                              # each between two others of its page
        photos.names.insert(at, f"old {at}")
    _at_page(3)                                                                     # where "old 7" is; "old 4" is on the one before
    assert _describe(cl, photos, 8, batch=1) == [("waiting", None, n) for n in (5, 4, 3, 2, 1, 1, 0)] + [("idle", 0, 0)]
    # on the last page it's no different: whether that was the only one isn't known until it has looked
    photos.names.append("1931")
    _at_page(13)
    assert _describe(cl, photos, 3) == [("waiting", None, 0)] * 2 + [("idle", 0, 0)]


def test_a_number_of_immichs_photos_is_right_whatever_comes_in(cl, monkeypatch):
    """By ones and by the dozen, before it has been through them all and after, with the AI or Immich away at times.
    (The same each time it's run.)"""
    from onenas import db, media_text
    said = {"none": 0, "some": 0}
    with db.connect() as c:
        for seed in range(20):
            r = random.Random(seed)
            c.execute("DELETE FROM photo_captions")
            c.execute("DELETE FROM state WHERE key LIKE 'captions%%'")
            photos, came, turn = Photos(monkeypatch, [f"p{i}" for i in range(r.randint(0, 40))], per=r.choice([3, 6, 9])), 0, 0
            while turn < 60 or photos.left() or media_text.captions_left(c) != 0:
                if turn < 60 and r.random() < 0.2:
                    many = r.choice([1, 1, 2, 3, 5, 12])
                    photos.names[:0] = [f"n{came + i}" for i in range(many)]
                    came += many
                photos.away = r.choice(["", "", "", "", "", "", "", "", "ai", "immich"]) if turn < 60 else ""
                media_text.captions_next(c, batch=r.choice([1, 2, 4]))
                n = media_text.captions_left(c)
                if photos.away != "immich" and n is not None:
                    assert n == len(photos.left()), (seed, turn)
                    said["some" if n else "none"] += 1
                turn += 1
                assert turn < 200, (seed, photos.left())
    assert min(said.values()) > 50, said


def test_photos_described_before_there_was_a_count_are_gone_through_once(cl, monkeypatch):
    photos = Photos(monkeypatch, (f"p{i}" for i in range(70)))                          # 24 pages
    for n in photos.names:
        with_db("INSERT INTO photo_captions (asset_id, caption) VALUES (%s, 'a dog')", n)
    _at_page(2)
    looks = []
    for said in (("waiting", None, 0), ("idle", 0, 0), ("idle", 0, 0), ("idle", 0, 0)):
        photos.looked = 0
        assert _describe(cl, photos) == [said]
        looks.append(photos.looked)
    assert looks == [20, 5, 1, 2] and photos.asked == 0                                 # and from then on the newest page and one more a turn


def test_tasks_doesnt_say_done_when_immich_cant_list_a_page(cl, monkeypatch):
    """More photos came than fit on the first page, and the page it was at couldn't be had: it went by the number from before, none."""
    photos = Photos(monkeypatch, (f"p{i}" for i in range(12)))
    assert _describe(cl, photos, 9)[-1] == ("idle", 0, 0)
    _at_page(3)
    photos.names[:0] = [f"beach {i}" for i in range(7)]
    photos.away = 3
    assert _describe(cl, photos, 4) == [("waiting", None, n) for n in (5, 4, 4, 4)]
    photos.away = ""
    assert _describe(cl, photos, 7)[-1] == ("idle", 0, 0)


def test_tasks_says_what_it_knows_of_immichs_photos_when_it_cant_get_on(cl, monkeypatch):
    from onenas import config, db, media_text
    photos = Photos(monkeypatch, ["a", "b", "c", "d"])
    assert _describe(cl, photos, batch=1) == [("waiting", None, 3)]
    so_far = "1 photo described so far; how many are left isn't known yet"

    def state(key, value):
        with db.connect() as c:
            db.set_state(c, key, value)
    at_it = json.dumps({"at": time.time(), "jobs": [{"key": "captions", "detail": "", "active": True}]})
    state("tasks:worker", at_it)
    assert (_captions(cl)["state"], _captions(cl)["why"]) == ("running", so_far)
    state("tasks:worker", "{}")
    with_db("INSERT INTO task_counts (key, slot, n) VALUES ('captions', now() - interval '20 minutes', 1)")
    assert "\ncaptions: not known how many wait, 1 done in the last hour, 1 in the last day\n" in cl.get("/api/diagnostics").text
    state("ai_ok", "0")
    assert (_captions(cl)["state"], _captions(cl)["why"]) == ("waiting", f"The AI isn't answering, so this waits until it's back. {so_far}")
    _ok(cl.put("/api/tasks/control", json={"jobs": {"captions": "off"}}))
    assert (_captions(cl)["state"], _captions(cl)["why"].endswith(f". {so_far}")) == ("paused", True)
    _ok(cl.put("/api/tasks/control", json={"jobs": {"captions": "auto"}}))
    with_db("DELETE FROM state WHERE key IN ('ui_seen', 'ai_ok')")

    # What it has seen but couldn't have described is left. The AI is asked once a turn, not for each page
    _describe(cl, photos, 2, batch=1)                                                                                   # b and c
    photos.names.insert(0, "new")
    _at_page(2)
    photos.away, photos.asked = "ai", 0
    assert _describe(cl, photos) == [("waiting", 2, 2)] and photos.asked == 1
    # When Immich isn't there, what was known before still holds
    photos.away = "immich"
    assert _describe(cl, photos) == [("waiting", 2, 2)] and _captions(cl)["why"] == "Next in line"
    # When it goes away between two pages, those that were described by then count as done
    photos.names.insert(0, "one more")
    photos.away = 2
    with db.connect() as c:
        assert media_text.captions_next(c, batch=1) == 1
    photos.names.pop(0)
    assert "\ncaptions: 2 waiting, 1 done in the last hour" in cl.get("/api/diagnostics").text
    state("tasks:worker", at_it)
    assert [(j["key"], j["left"]) for j in _ok(cl.get("/api/tasks/now"))["jobs"]] == [("captions", 2)]                 # the sidebar's line
    monkeypatch.setattr(config, "PHOTO_CAPTIONS", False)
    state("tasks:worker", "{}")
    assert (_captions(cl)["state"], _captions(cl)["left"]) == ("off", None)
