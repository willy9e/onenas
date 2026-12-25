"""Faults found by reading and using it, each with the test that shows it: what a settings file carries and what it says
when it can't be loaded, Settings' addresses and folders, settings after a restore, alerts that no place took, the
test of the places for alerts, automations beside Review, watched searches, and emails that can't be imported."""
import json
import os
import shutil

import pytest

from conftest import HOOKS, ROOT, TEST_PASSWORD, client, reset_db

NAS = "/tmp/nas2"


@pytest.fixture()
def cl():
    reset_db()
    shutil.rmtree(f"{NAS}/Y4", ignore_errors=True)
    os.makedirs(f"{NAS}/Y4", exist_ok=True)
    return client(addons=())


def _src(name):
    with open(os.path.join(ROOT, "app", "web", "src", name), encoding="utf-8") as f:
        return f.read()


def _rows(sql, *params):
    from onenas import db
    with db.connect() as c:
        return c.execute(sql, params).fetchall()


def _file(rel, **cols):
    """A file's row in the index, without waiting for a scan."""
    cols = {"path": rel, "name": os.path.basename(rel), "ext": os.path.splitext(rel)[1].lower(), "status": "done", "size": 1, **cols}
    return _rows(f"INSERT INTO items ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id", *cols.values())[0]["id"]


def _put_back(monkeypatch, *names):
    """Settings the test is going to save: they stay in this process, so they're set as they were when it's over."""
    from onenas import config
    for name in names:
        monkeypatch.setattr(config, name, getattr(config, name))


# ---------------------------------------------------------------- the settings file
def _made(**parts):
    """A settings file with these parts only, as if written by hand."""
    return {"format": "onenas-settings", "version": 1, **parts}


def _export(cl, **body):
    r = cl.post("/api/config-backup/export", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _preview(cl, f, **more):
    r = cl.post("/api/config-backup/preview", json={"file": json.dumps(f), **more})
    assert r.status_code == 200, r.text
    return r.json()


def _load(cl, f, **more):
    r = cl.post("/api/config-backup/restore", json={"file": json.dumps(f), "password": TEST_PASSWORD, **more})
    assert r.status_code == 200, r.text
    return r.json()


def _saved(cl, name, bell=False, **params):
    sid = cl.post("/api/saved", json={"name": name, "params": params}).json()["id"]
    if bell:
        assert cl.put(f"/api/saved/{sid}/watch", json={"on": True}).json()["watch"] is True
    return sid


def _bells(cl):
    return {x["name"]: x["watch"] for x in cl.get("/api/saved").json()}


def _look():
    """One look, as the worker takes every five minutes: what the watched searches tell, by title and names."""
    from onenas import db, notify
    with db.connect() as c:
        return [m[:2] for m in notify.watch_alerts(c)]


def test_a_settings_file_carries_the_bells_of_the_saved_searches(cl):
    """The file had a saved search's name and what it looks for, and not whether its bell was on. Loaded on a new OneNAS,
    every search arrived with its bell off, and the alerts somebody had set up stopped without a word."""
    _saved(cl, "Bills", bell=True, q="bill")
    _saved(cl, "Quiet", q="quiet")
    f = _export(cl)
    assert f["saved_searches"] == [{"name": "Bills", "params": {"q": "bill"}, "watch": True}, {"name": "Quiet", "params": {"q": "quiet"}, "watch": False}]
    _rows("DELETE FROM saved_searches RETURNING id")                   # a new OneNAS: none saved yet, and the files copied over
    _file("Y4/old bill.pdf", title="An old bill", text_content="a bill from last year")
    assert _load(cl, f)["done"]["saved_searches"] == 2
    assert _bells(cl) == {"Bills": True, "Quiet": False}
    assert _look() == []                                               # what was here before the file was loaded isn't news
    _file("Y4/new bill.pdf", title="A new bill", text_content="a bill from this month")
    assert _look() == [("1 new in “Bills”", "A new bill")]
    # loaded once more, to add what's missing: the ones here stay as they are, and nothing is told again
    assert _load(cl, f)["done"]["saved_searches"] == 0 and _bells(cl) == {"Bills": True, "Quiet": False} and _look() == []


def test_replace_takes_a_bell_from_the_file_only_when_the_file_says_it(cl):
    """With Replace a search that's here too stays the one it is and takes on what the file says of it. A file from before
    the bell was in it says nothing of the bell: the one here stays as it is."""
    bills, quiet = _saved(cl, "Bills", bell=True, q="bill"), _saved(cl, "Quiet", q="quiet")
    old = _file("Y4/old.pdf", text_content="a bill, quiet")
    before = _rows("SELECT * FROM saved_searches ORDER BY id")
    silent = _made(saved_searches=[{"name": "Bills", "params": {"q": "bill"}}, {"name": "Quiet", "params": {"q": "quiet"}}, {"name": "New", "params": {"q": "new"}}])
    _load(cl, silent, replace=True)
    assert _rows("SELECT * FROM saved_searches ORDER BY id")[:2] == before and _bells(cl) == {"Bills": True, "Quiet": False, "New": False}
    # the NAS's own file from a moment ago changes nothing either: the bell that's on goes on counting from where it was
    _load(cl, _export(cl), replace=True)
    assert _rows("SELECT * FROM saved_searches ORDER BY id")[:2] == before
    # a file that says it: the bell here is the file's, and one that is switched on counts from the newest file here
    says = _made(saved_searches=[{"name": "Bills", "params": {"q": "bill"}, "watch": False}, {"name": "Quiet", "params": {"q": "quiet"}, "watch": True},
                                 {"name": "Odd", "params": {"q": "odd"}, "watch": "yes"}])
    _load(cl, says, replace=True)
    now = {r["name"]: r for r in _rows("SELECT * FROM saved_searches")}
    assert _bells(cl) == {"Bills": False, "Quiet": True, "Odd": False}
    assert (now["Bills"]["id"], now["Quiet"]["id"], now["Quiet"]["watch_last_id"]) == (bills, quiet, old)
    assert _look() == []
    _file("Y4/new.pdf", title="News", text_content="a quiet bill")
    assert _look() == [("1 new in “Quiet”", "News")]


PROPERTY = {"name": "12 Main St", "address": "12 Main St", "folders": ["Rentals/Main St"], "keywords": []}


def test_a_file_with_properties_says_that_they_need_the_rentals_addon(cl):
    """Properties are the Rentals add-on's. On a OneNAS without it the table of what will change said "1 new" for the
    file's, loading took none of them, and the page said "Settings loaded" as if all of it had gone in."""
    f = _made(properties=[PROPERTY, {"address": "one without a name isn't counted"}], rules=[{"name": "Taxes", "pattern": "1099"}])
    assert _preview(cl, f)["properties"] == {"in_file": 1, "add": 0, "needs": "Rentals"}
    assert _preview(cl, f, replace=True)["properties"] == {"in_file": 1, "add": 0, "needs": "Rentals", "here": 0}
    r = _load(cl, f)
    assert r["done"] == {"settings": 0, "rules": 1, "saved_searches": 0, "playlists": 0, "play_positions": 0} and r["not_loaded"] == {"properties": "Rentals"}
    assert _rows("SELECT detail FROM activity WHERE kind = 'settings' ORDER BY id DESC LIMIT 1")[0]["detail"].endswith(
        "; its properties need the Rentals add-on and weren't loaded")
    # nothing is said of a kind the file has none of, or that wasn't asked for
    assert "needs" not in _preview(cl, _made(properties=[]))["properties"] and _load(cl, _made(rules=[]))["not_loaded"] == {}
    assert _load(cl, f, parts=["rules"])["not_loaded"] == {}
    # the page has those words in the table, and says after loading what stayed out, before it loads itself anew
    page = _src("security.ts")
    assert ': v.needs ? `needs the ${esc(v.needs)} add-on: not loaded`' in page.split("export async function cfgPreview()", 1)[1].split("\n}\n", 1)[0]
    after = page.split("  cfgLoad: () => ", 1)[1].split("\n  }),", 1)[0]
    assert "weren't loaded: they need the ${addon} add-on" in after and "if (left.length) { alert(" in after


def test_with_the_rentals_addon_a_files_properties_load_as_before():
    reset_db()
    cl = client(addons=("rentals",))
    f = _made(properties=[PROPERTY])
    assert _preview(cl, f)["properties"] == {"in_file": 1, "add": 1}
    r = _load(cl, f)
    assert r["done"]["properties"] == 1 and r["not_loaded"] == {} and [p["name"] for p in cl.get("/api/properties").json()] == ["12 Main St"]
    assert _rows("SELECT detail FROM activity WHERE kind = 'settings' ORDER BY id DESC LIMIT 1")[0]["detail"].endswith("0 places in long audio)")


# ---------------------------------------------------------------- Settings: addresses
ADDRESSES = ("OLLAMA_URL", "OLLAMA_MODEL", "IMMICH_URL", "IMMICH_PUBLIC_URL", "TRANSCRIBE_URL", "ONENAS_URL", "NOTIFY_PROVIDER", "NOTIFY_URL", "NTFY_URL")


@pytest.mark.parametrize("key, typed, said", [
    ("ollama_url", "http://192.168.1..20:11434", "The AI's address isn't one OneNAS can use. It should look like http://192.168.1.20:11434"),
    ("immich_url", "192.168.1.20:228e", "Immich's address isn't one OneNAS can use. It should look like http://192.168.1.20:2283"),
    ("immich_public_url", "http://[192.168.1.20:2283", "The address you open Immich at isn't one OneNAS can use. It should look like http://192.168.1.20:2283"),
    ("transcribe_url", "htp://192.168.1.20:8000/v1", "The speech-to-text server's address isn't one OneNAS can use. It should look like http://192.168.1.20:8000/v1"),
    ("onenas_url", "http://my nas:8484", "The address you open OneNAS at isn't one OneNAS can use. It should look like http://192.168.1.10:8484"),
    ("notify_url", "http:/ntfy.sh/my-nas", "The topic or webhook address for alerts isn't one OneNAS can use. It should look like https://ntfy.sh/my-nas-8f3k2"),
    ("ntfy_url", "https://ntfy..sh/my-nas", "The ntfy topic's address isn't one OneNAS can use. It should look like https://ntfy.sh/my-nas-8f3k2")],
    ids=lambda v: v if v.endswith("_url") else "")
def test_settings_refuses_a_new_address_that_cant_be_one(cl, monkeypatch, key, typed, said):
    """An address with a slip of the finger in it, two dots in a row say, was saved without a word when it came through
    Settings, which is how the iPhone app sends the AI's too (the AI page refuses it). What's asked there only failed
    later. The other fields sent with it aren't saved either, as with any field that's refused."""
    from onenas import config
    _put_back(monkeypatch, *ADDRESSES)
    was = (config.current(key), config.OLLAMA_MODEL)
    r = cl.put("/api/settings", json={"ollama_model": "other", key: typed})
    assert r.status_code == 400, f"saved without a word: {key} is now {r.json()['values'][key]!r}"
    assert r.json()["detail"] == said
    assert (config.current(key), config.OLLAMA_MODEL) == was and _rows("SELECT key FROM settings WHERE key = ANY(%s)", [key, "ollama_model"]) == []


def test_settings_takes_the_addresses_it_took_before(cl, monkeypatch):
    """None at all, one typed without http://, a webhook with a name and password in it, and a name that only this network knows."""
    from onenas import config, db, setup
    _put_back(monkeypatch, *ADDRESSES)
    r = cl.put("/api/settings", json={"ollama_url": "", "immich_url": "192.168.1.30:2283/", "immich_public_url": "photos.example.com", "onenas_url": "nas.local:8484",
                                      "transcribe_url": " mac-mini:8000/v1 ", "notify_provider": "webhook", "notify_url": "https://me:secret@hooks.example.com/alerts?to=my phone",
                                      "ntfy_url": "ntfy.sh/my-nas-8f3k2"})
    assert r.status_code == 200, r.text
    v = r.json()["values"]
    assert [v[k] for k in ("ollama_url", "immich_url", "immich_public_url", "onenas_url", "transcribe_url", "notify_url", "ntfy_url")] == [
        "", "http://192.168.1.30:2283", "https://photos.example.com", "http://nas.local:8484", "http://mac-mini:8000/v1",
        "https://me:secret@hooks.example.com/alerts?to=my phone", "https://ntfy.sh/my-nas-8f3k2"]
    # One that can't be one and is here already, saved before or set in .env: its page sends it along with every Save,
    # and the rest of the page is saved all the same
    with db.connect() as c:
        setup._save(c, "notify_url", "http://192.168.1..5/alerts")
        setup._reload(c)
    r = cl.put("/api/settings", json={"notify_url": "http://192.168.1..5/alerts", "notify_digest_hour": 7, "onenas_url": "http://nas.local:8484"})
    assert r.status_code == 200 and r.json()["values"]["notify_digest_hour"] == 7, r.text
    monkeypatch.setattr(config, "NOTIFY_DIGEST_HOUR", 8)
    # and another one that can't be one is refused there too
    assert cl.put("/api/settings", json={"notify_url": "http://192.168.1..6/alerts"}).status_code == 400
