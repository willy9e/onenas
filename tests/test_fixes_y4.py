"""Faults found by reading and using it, each with the test that shows it: what a settings file carries and what it says
when it can't be loaded, Settings' addresses and folders, settings after a restore, alerts that no place took, the
test of the places for alerts, automations beside Review, watched searches, and emails that can't be imported."""
import email
import errno
import imaplib
import json
import os
import random
import shutil
import string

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


def test_replace_can_switch_a_bell_on_and_never_off(cl):
    """With Replace a search that's here too stays the one it is and takes on what the file says of it, and a bell that's on
    in the file comes on. One that's on here stays on, whatever the file says, or doesn't say, being from before the bell was
    in it: the alerts somebody had set up since the file was made would stop without a word."""
    _, quiet = _saved(cl, "Bills", bell=True, q="bill"), _saved(cl, "Quiet", q="quiet")
    old = _file("Y4/old.pdf", text_content="a bill, quiet")
    assert _look() == [("1 new in “Bills”", "old.pdf")]
    before = _rows("SELECT * FROM saved_searches ORDER BY id")
    silent = _made(saved_searches=[{"name": "Bills", "params": {"q": "bill"}}, {"name": "Quiet", "params": {"q": "quiet"}}, {"name": "New", "params": {"q": "new"}}])
    _load(cl, silent, replace=True)
    assert _rows("SELECT * FROM saved_searches ORDER BY id")[:2] == before and _bells(cl) == {"Bills": True, "Quiet": False, "New": False}
    # the NAS's own file from a moment ago changes nothing either: the bell that's on goes on counting from where it was
    _load(cl, _export(cl), replace=True)
    assert _rows("SELECT * FROM saved_searches ORDER BY id")[:2] == before
    # a file that says it: one that is switched on by it counts from the newest file here, and the one that was on from where it was
    says = _made(saved_searches=[{"name": "Bills", "params": {"q": "bill"}, "watch": False}, {"name": "Quiet", "params": {"q": "quiet"}, "watch": True},
                                 {"name": "Odd", "params": {"q": "odd"}, "watch": "yes"}])
    _load(cl, says, replace=True)
    now = {r["name"]: r for r in _rows("SELECT * FROM saved_searches")}
    assert _bells(cl) == {"Bills": True, "Quiet": True, "Odd": False}
    assert now["Bills"] == before[0] and (now["Quiet"]["id"], now["Quiet"]["watch_last_id"]) == (quiet, old)
    assert _look() == []
    _file("Y4/new.pdf", title="News", text_content="a quiet bill")
    assert _look() == [("1 new in “Bills”", "News"), ("1 new in “Quiet”", "News")]


PROPERTY = {"name": "12 Main St", "address": "12 Main St", "folders": ["Rentals/Main St"], "keywords": []}


def test_a_file_with_properties_says_that_they_need_the_rentals_addon(cl):
    """Properties are the Rentals add-on's. On a OneNAS without it the table of what will change said "1 new" for the
    file's, loading took none of them, and the page said "Settings loaded" as if all of it had gone in."""
    f = _made(properties=[PROPERTY, {"address": "one without a name isn't counted"}], rules=[{"name": "Taxes", "pattern": "1099"}])
    # "add" stays what it was: the iPhone app knows nothing of "needs" yet, and with 0 it says that they're "already here"
    assert _preview(cl, f)["properties"] == {"in_file": 1, "add": 1, "needs": "Rentals"}
    assert _preview(cl, f, replace=True)["properties"] == {"in_file": 1, "add": 1, "needs": "Rentals", "here": 0}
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


def _quiet(cl):
    """The same session, where a mistake of OneNAS's own comes back as the "Internal Server Error" a browser would get."""
    from fastapi.testclient import TestClient
    from onenas import api
    q = TestClient(api.app, raise_server_exceptions=False)
    q.cookies.update(cl.cookies)
    return q


RULES = [{"name": "Bills", "pattern": "bill"}]


@pytest.mark.parametrize("parts", [5, True, 0, "rules", [5], [["rules"]], {"rules": True}], ids=repr)
def test_parts_that_arent_a_list_of_names_get_a_sentence(cl, parts):
    """Only a request made by hand: with a number or true for the parts to load, it ended in a bare "Internal Server Error".
    Some of the others loaded everything, or nothing without a word."""
    r = _quiet(cl).post("/api/config-backup/restore", json={"file": _made(rules=RULES), "password": TEST_PASSWORD, "parts": parts})
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == ('"parts" should be a list of the parts to load, of these: settings, rules, saved_searches, review_views, '
                                  'properties, playlists, play_positions, browser. Leave it out to load all of them.')
    assert _rows("SELECT name FROM rules") == []                       # and nothing is loaded


def test_parts_that_are_left_out_still_mean_all_of_them(cl):
    f = _made(rules=RULES, saved_searches=[{"name": "Bills", "params": {"q": "bill"}}], browser={"onenas.theme": "dark"})
    assert _load(cl, f, parts=["saved_searches", "widgets"]) == {"done": {"saved_searches": 1}, "not_loaded": {}, "browser": None}
    assert _rows("SELECT name FROM rules") == []                       # only the part that was asked for; one this OneNAS doesn't know is passed over
    assert _load(cl, f, parts=["browser"]) == {"done": {}, "not_loaded": {}, "browser": {"onenas.theme": "dark"}}
    for parts in ({}, {"parts": None}, {"parts": []}):                 # as the web app and the iPhone app send it: without any
        _rows("DELETE FROM rules RETURNING id")
        r = _load(cl, f, **parts)
        assert r["done"]["rules"] == 1 and r["browser"] == {"onenas.theme": "dark"}, parts


CUT = "\ud83d"             # half a character: the first half of an emoji, as text cut off in the middle of one ends
ODD = [
    ("a zero byte in its filing rules", {"rules": [{"name": "a\x00b", "pattern": "x"}]}, "restore"),
    ("a zero byte in its filing rules", {"rules": [{"name": "a", "pattern": "x", "add_tags": ["t\x00"]}]}, "restore"),
    ("a zero byte in its settings", {"settings": {"exclude_patterns": ["a\x00b"]}}, "restore"),
    ("a zero byte in its saved searches", {"saved_searches": [{"name": "s", "params": {"q": "a\x00"}}]}, "restore"),
    ("a zero byte in its saved searches", {"saved_searches": [{"name": "s", "params": {"q\x00": "a"}}]}, "restore"),
    ("a zero byte in its playlists", {"playlists": [{"name": "p", "songs": ["Music/a\x00.mp3"]}]}, "preview"),
    ("a zero byte in its places in long audio", {"play_positions": [{"path": "Books/a\x00.m4b", "position": 5}]}, "preview"),
    ("half a character in its filing rules (an emoji cut in two, say)", {"rules": [{"name": "Bills " + CUT, "pattern": "x"}]}, "restore"),
    ("half a character in its playlists (an emoji cut in two, say)", {"playlists": [{"name": "p", "songs": ["Music/" + CUT + ".mp3"]}]}, "preview"),
]


@pytest.mark.parametrize("what, part, asked", ODD, ids=[f"{w.split(' (')[0]} {n}" for n, (w, _, _) in enumerate(ODD)])
def test_a_file_with_a_character_that_cant_be_kept_gets_a_sentence(cl, what, part, asked):
    """Only a file written by hand or by a script: a zero byte, or half a character, in one of its texts ended in a bare
    "Internal Server Error", some of them already while the page asked what the file would change."""
    f, q = _made(rules=RULES, **part) if "rules" not in part else _made(**part), _quiet(cl)
    said = f"That file can't be loaded: there is {what}, and OneNAS can't keep one."
    for path in sorted(("preview", "restore"), key=lambda p: p != asked):         # first where it was a server error
        r = q.post(f"/api/config-backup/{path}", json={"file": json.dumps(f), "password": TEST_PASSWORD})
        assert r.status_code == 400 and r.json()["detail"] == said, (path, r.status_code, r.text[:200])
    assert _rows("SELECT name FROM rules") == [] and _rows("SELECT name FROM playlists") == []      # none of the file is loaded


@pytest.mark.parametrize("songs", [5, True, "Music/a.mp3", {"Music/a.mp3": 1}], ids=repr)
def test_a_playlist_whose_songs_arent_a_list_gets_a_sentence(cl, songs):
    f, q = _made(rules=RULES, playlists=[{"name": "Road trip", "songs": songs}]), _quiet(cl)
    for path, more in (("preview", {}), ("restore", {"password": TEST_PASSWORD})):
        r = q.post(f"/api/config-backup/{path}", json={"file": f, **more})
        assert r.status_code == 400 and r.json()["detail"] == "That file can't be loaded: the songs of its playlist “Road trip” aren't a list.", (path, r.status_code, r.text[:200])
    assert _rows("SELECT name FROM rules") == [] and _rows("SELECT name FROM playlists") == []


def test_a_passphrase_with_half_a_character_gets_a_sentence(cl):
    """Making a file with passwords and keys: the same, for a passphrase that can't be written down as text."""
    q = _quiet(cl)
    r = q.post("/api/config-backup/export", content=b'{"passphrase": "abcdefg\\ud83d", "password": %s}' % json.dumps(TEST_PASSWORD).encode(),
               headers={"Content-Type": "application/json"})
    assert r.status_code == 400 and r.json()["detail"] == "That passphrase has half a character in it (an emoji cut in two, say). Type it again.", (r.status_code, r.text[:200])
    # and a file that isn't one at all, of brackets in brackets a hundred thousand deep
    r = q.post("/api/config-backup/preview", json={"file": "[" * 100_000 + "]" * 100_000})
    assert r.status_code == 400 and r.json()["detail"] == "That isn't a OneNAS settings file", (r.status_code, r.text[:200])


def test_lists_within_lists_without_end_arent_loaded(cl):
    """A saved search that looks for a list in a list in a list, three thousand deep, was loaded. From then on the list of
    the saved searches was an "Internal Server Error"."""
    q, deep = _quiet(cl), lambda n: '{"format": "onenas-settings", "version": 1, "saved_searches": [{"name": "s", "params": {"q": %s}}]}' % ("[" * n + "]" * n)
    for path in ("restore", "preview"):
        r = q.post(f"/api/config-backup/{path}", json={"file": deep(3000), "password": TEST_PASSWORD})
        assert r.status_code == 400 and r.json()["detail"] == (
            "That file can't be loaded: the lists within lists in its saved searches go deeper than OneNAS can keep."), (path, r.status_code, r.text[:200])
    assert q.get("/api/saved").json() == []
    # Ten times as deep as any that OneNAS writes is no trouble. What a search looks for is kept as text, as Save search keeps it:
    # the list of them, with anything else in it, is one that the iPhone app can't read
    assert q.post("/api/config-backup/restore", json={"file": deep(40), "password": TEST_PASSWORD}).json()["done"]["saved_searches"] == 1
    assert [(x["name"], x["params"]) for x in q.get("/api/saved").json()] == [("s", {"q": "[" * 40 + "]" * 40})]


def test_good_files_load_as_before(cl):
    """What OneNAS writes itself, and what a file by hand may leave out, in every alphabet and with whole emoji."""
    song = _file("Y4/Müsik/Ünïcödé 🎵.mp3")
    f = _made(rules=[{"name": "Счета 🧾", "pattern": "счёт", "add_tags": ["税金"]}], saved_searches=[{"name": "Rechnungen", "params": {"q": "größe 😀"}}],
              playlists=[{"name": "Road trip 🚗", "songs": ["Y4/Müsik/Ünïcödé 🎵.mp3", "Y4/gone.mp3", 5]}, {"name": "Empty", "songs": None}, {"name": "Bare"}],
              play_positions=[{"path": "Y4/Müsik/Ünïcödé 🎵.mp3", "position": 12.5, "duration": 300}], browser={"onenas.theme": "dark 🌙"})
    plan = _preview(cl, f)
    assert (plan["rules"], plan["playlists"], plan["files_found"]) == ({"in_file": 1, "add": 1}, {"in_file": 3, "add": 3}, {"of": 2, "found": 1})
    # as text with every character written out as its number, which is how json.dumps and a browser's JSON.stringify send an emoji
    r = cl.post("/api/config-backup/restore", content=json.dumps({"file": json.dumps(f), "password": TEST_PASSWORD}).encode(),
                headers={"Content-Type": "application/json"})
    assert r.status_code == 200 and r.json() == {"done": {"settings": 0, "rules": 1, "saved_searches": 1, "playlists": 3, "play_positions": 1},
                                                 "not_loaded": {}, "browser": {"onenas.theme": "dark 🌙"}}, r.text
    assert _rows("SELECT name, add_tags FROM rules") == [{"name": "Счета 🧾", "add_tags": ["税金"]}]
    assert _rows("SELECT params FROM saved_searches") == [{"params": {"q": "größe 😀"}}]
    assert _rows("SELECT p.name, pi.item_id FROM playlists p LEFT JOIN playlist_items pi ON pi.playlist_id = p.id ORDER BY p.id") == [
        {"name": "Road trip 🚗", "item_id": song}, {"name": "Empty", "item_id": None}, {"name": "Bare", "item_id": None}]
    # and the file OneNAS makes of it loads into itself again
    again = _export(cl, browser={"onenas.theme": "dark 🌙"})
    assert _load(cl, again, replace=True) == {"done": {"settings": 0, "rules": 1, "saved_searches": 1, "review_views": 0, "playlists": 3, "play_positions": 0},
                                              "not_loaded": {}, "browser": {"onenas.theme": "dark 🌙"}}


def test_half_a_character_in_the_look_is_left_out_by_itself(cl):
    """How OneNAS looks in a browser isn't kept on the NAS: it goes back to the page. With half a character in one of its
    choices the whole file was loaded, and then the answer couldn't be written: "Internal Server Error"."""
    f = _made(rules=RULES, browser={"onenas.theme": "dark", "onenas.view": "grid" + CUT, "onenas.sort": "a\x00b"})
    r = _quiet(cl).post("/api/config-backup/restore", json={"file": json.dumps(f), "password": TEST_PASSWORD})
    assert r.status_code == 200 and r.json() == {"done": {"settings": 0, "rules": 1, "saved_searches": 0, "playlists": 0, "play_positions": 0},
                                                 "not_loaded": {}, "browser": {"onenas.theme": "dark"}}, (r.status_code, r.text[:200])
    # nor does such a choice get into a file
    made = _quiet(cl).post("/api/config-backup/export", content=b'{"browser": {"onenas.theme": "dark", "onenas.view": "grid\\ud83d"}}',
                           headers={"Content-Type": "application/json"})
    assert made.status_code == 200 and made.json()["browser"] == {"onenas.theme": "dark"}


@pytest.mark.parametrize("much", ["NaN", "1e999", "-1e999", "[1, NaN]", '{"a": 1e999}'])
def test_a_number_that_cant_be_kept_costs_only_itself(cl, monkeypatch, much):
    """NaN, or a number beyond all bounds: reading a file takes both, and neither the database nor an answer can have one in
    it. Where a setting is a whole number it was left out already. In the place of any other setting it ended loading the
    file in a bare "Internal Server Error", and as the day the file was made even looking at it."""
    _put_back(monkeypatch, "MUSIC_FOLDER")
    q, f = _quiet(cl), '{"format": "onenas-settings", "version": 1, "made": %s, "onenas": %s, "settings": {"about": %s, "exclude_patterns": %s, "music_folder": "Tunes"}}' % ((much,) * 4)
    r = q.post("/api/config-backup/preview", json={"file": f})
    assert r.status_code == 200, r.text[:200]
    assert (r.json()["made"], r.json()["onenas"], r.json()["settings"]) == (None, None, {"in_file": 1, "change": ["music_folder"], "skipped": ["about", "exclude_patterns"]})
    r = q.post("/api/config-backup/restore", json={"file": f, "password": TEST_PASSWORD})
    assert r.status_code == 200 and r.json()["done"]["settings"] == 1, (r.status_code, r.text[:200])
    assert _rows("SELECT value FROM settings WHERE key = ANY(%s)", ["about", "exclude_patterns", "music_folder"]) == [{"value": "Tunes"}]
    # what OneNAS writes there itself is passed on as before
    plan = _preview(cl, _made(made="2026-12-20T10:00:00+00:00", onenas="0.24.0"))
    assert (plan["made"], plan["onenas"]) == ("2026-12-20T10:00:00+00:00", "0.24.0")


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


def test_a_settings_file_doesnt_bring_one_in_either(cl, monkeypatch):
    """One made where such an address had been saved took it along, and it went over the good one here without a word."""
    from onenas import config, db, setup
    _put_back(monkeypatch, *ADDRESSES)
    good, bad = "http://192.168.1.20:11434", "http://192.168.1..20:11434"
    assert cl.put("/api/settings", json={"ollama_url": good}).status_code == 200
    f = _made(settings={"ollama_url": bad, "immich_url": "http://192.168.1.30:2283", "onenas_url": "http://nas:84b4"})
    assert _preview(cl, f)["settings"] == {"in_file": 1, "change": ["immich_url"], "skipped": ["ollama_url", "onenas_url"]}         # "1 will change, 2 not used here"
    assert _load(cl, f)["done"]["settings"] == 1 and (config.OLLAMA_URL, config.IMMICH_URL, config.ONENAS_URL) == (good, "http://192.168.1.30:2283", "")
    # where it's what is here already, nothing would change
    with db.connect() as c:
        setup._save(c, "ollama_url", bad)
        setup._reload(c)
    assert _preview(cl, _made(settings={"ollama_url": bad}))["settings"] == {"in_file": 1, "change": [], "skipped": []}


# ---------------------------------------------------------------- Settings: the folders on one line
FOLDER_LINES = ("PHOTO_FOLDERS", "MOVIE_FOLDERS", "TV_FOLDERS", "BOOK_FOLDERS", "AUDIOBOOK_FOLDERS")


def _line(cl, **lines):
    """What Settings makes of the one line the web's form sends for each of these lists of folders."""
    r = cl.put("/api/settings", json=lines)
    assert r.status_code == 200, r.text
    got = [r.json()["values"][key] for key in lines]
    return got[0] if len(got) == 1 else got


@pytest.mark.parametrize("key", ["movie_folders", "tv_folders", "book_folders", "audiobook_folders"])
def test_a_folder_with_a_comma_in_its_name_stays_one_on_the_librarys_line(cl, monkeypatch, key):
    """The web's form has one line for each of the Library's lists, with commas between the folders, and "Smith, John/Films"
    on it was saved as two: "Smith" and "John/Films". The folder that was meant wasn't looked in."""
    _put_back(monkeypatch, *FOLDER_LINES)
    os.makedirs(f"{NAS}/Y4/Smith, John/Films")
    assert _line(cl, **{key: "Y4/Smith, John/Films"}) == ["Y4/Smith, John/Films"]
    # with others on the line, each of which is still its own, there or not
    assert _line(cl, **{key: "Y4/Films, Y4/Smith, John/Films,Y4/Not there yet"}) == ["Y4/Films", "Y4/Smith, John/Films", "Y4/Not there yet"]
    # no folder of that very name: two, as it was
    assert _line(cl, **{key: "Y4/Jones, Mary/Films"}) == ["Y4/Jones", "Mary/Films"]
    assert _line(cl, **{key: "Y4/Smith,John/Films"}) == ["Y4/Smith", "John/Films"]
    assert _line(cl, **{key: " Movies ,Films,, "}) == ["Movies", "Films"] and _line(cl, **{key: ""}) == []


def test_a_photo_folders_name_with_a_comma_stays_one(cl, monkeypatch):
    """A photo folder is a name, which counts wherever a folder is called that. Split in two, the photos in "Smith, John" were
    read as documents after all, and those in any folder called "John" no longer were."""
    from onenas import extract
    _put_back(monkeypatch, *FOLDER_LINES)
    _file("Y4/Family/Smith, John/2019/beach.jpg")                    # known from a file in it
    os.makedirs(f"{NAS}/Y4/Trips, 2019")
    try:
        os.makedirs(f"{NAS}/Y4 scans, old")                          # at the top of the main folder, and empty
        assert _line(cl, photo_folders="Photos, smith, john, DCIM, Y4 scans, old, Y4/Trips, 2019, Mary, Jones") == [
            "Photos", "smith, john", "DCIM", "Y4 scans, old", "Y4/Trips, 2019", "Mary", "Jones"]
        assert extract.in_photo_folder("Y4/Family/Smith, John/2019/beach.jpg") and not extract.in_photo_folder("Y4/John/2019/bill.jpg")
    finally:
        shutil.rmtree(f"{NAS}/Y4 scans, old", ignore_errors=True)


def test_a_list_that_is_saved_whole_stays_whole_when_the_page_sends_its_line(cl, monkeypatch):
    """The iPhone app sends a list, and that was kept as it is. Then the web's page sent its one line, as it does with every
    Save, and the list was split after all. It stays, also while the folder is away (its drive unplugged) and where it's
    a name with a star in it, which no folder is called."""
    from onenas import setup
    _put_back(monkeypatch, *FOLDER_LINES)
    whole = {"movie_folders": ["Y4/Away, for now/Films", "Y4/Films"], "photo_folders": ["Trips, 20*", "Pictures"]}
    assert _line(cl, **whole) == list(whole.values())
    assert _line(cl, movie_folders="Y4/Away, for now/Films, Y4/Films", photo_folders="Trips, 20*, Pictures") == list(whole.values())
    # nothing is looked for again with every Save: the line says what's saved
    monkeypatch.setattr(setup, "_there", lambda *a, **k: pytest.fail("looked for a folder again"))
    assert _line(cl, movie_folders="Y4/Away, for now/Films, Y4/Films", photo_folders="Trips, 20*, Pictures") == list(whole.values())
    monkeypatch.undo()
    _put_back(monkeypatch, *FOLDER_LINES)
    # and with one more typed behind them
    assert _line(cl, movie_folders="Y4/Away, for now/Films, Y4/Films, Y4/More") == ["Y4/Away, for now/Films", "Y4/Films", "Y4/More"]
    assert _rows("SELECT value FROM settings WHERE key = 'movie_folders'") == [{"value": ["Y4/Away, for now/Films", "Y4/Films", "Y4/More"]}]


def test_a_line_that_was_split_before_is_put_right_at_the_next_save(cl, monkeypatch):
    """What an older OneNAS saved is the line itself, and the page still shows it as it was typed: saving the page is enough."""
    from onenas import config, db, setup
    _put_back(monkeypatch, *FOLDER_LINES)
    os.makedirs(f"{NAS}/Y4/Smith, John/Films")
    with db.connect() as c:
        setup._save(c, "movie_folders", "Y4/Smith, John/Films, Y4/Films")
        setup._reload(c)
    assert config.MOVIE_FOLDERS == ["Y4/Smith", "John/Films", "Y4/Films"]
    assert _line(cl, movie_folders=", ".join(config.MOVIE_FOLDERS)) == ["Y4/Smith, John/Films", "Y4/Films"]


def test_the_known_files_arent_asked_about_names_that_were_saved_before(cl, monkeypatch):
    """Every NAS has the usual photo folders on that line, and their page sends it with every Save: that stays as quick as
    it was. A line an older OneNAS saved is looked at once, on the disk only."""
    from onenas import config, db, setup
    _put_back(monkeypatch, *FOLDER_LINES)
    usual, asked, there = list(config.PHOTO_FOLDERS), [], setup._there
    monkeypatch.setattr(setup, "_there", lambda conn, key, name, anywhere: asked.append(anywhere) or there(conn, key, name, anywhere))
    assert len(usual) > 2 and _line(cl, photo_folders=", ".join(usual)) == usual and asked == []
    with db.connect() as c:
        setup._save(c, "photo_folders", ", ".join(usual))
    assert _line(cl, photo_folders=", ".join(usual)) == usual and asked and not any(asked)
    asked.clear()
    assert _line(cl, photo_folders=", ".join(usual)) == usual and asked == []
    # with a name typed behind them, the files are asked about what ends with that name, and nothing else
    assert _line(cl, photo_folders=", ".join([*usual, "Scans"])) == [*usual, "Scans"] and sum(asked) == len(usual) < len(asked)


# ---------------------------------------------------------------- Settings: the test of the email account
@pytest.mark.parametrize("n, said", [(1, "1 message"), (0, "0 messages"), (2, "2 messages"), (1234, "1,234 messages")])
def test_the_email_test_calls_one_message_one_message(cl, monkeypatch, n, said):
    """With one email in the inbox it said "Connected: 1 messages in INBOX"."""
    from onenas import mail
    monkeypatch.setattr(mail, "test", lambda *a, **k: n)
    r = cl.post("/api/setup/test", json={"service": "mail", "host": "127.0.0.1", "user": "me@example.com", "token": "x"})
    assert r.status_code == 200 and r.json() == {"ok": True, "message": f"Connected: {said} in INBOX"}


@pytest.mark.parametrize("n, said", [(1, "1 message"), (0, "0 messages"), (1234, "1,234 messages")])
def test_so_does_the_system_check(monkeypatch, n, said):
    """Its line for the inbox had the same words: "Signed in to your email: 1 messages in INBOX."."""
    from onenas import config, mail, selfcheck
    monkeypatch.setattr(mail, "test", lambda *a, **k: n)
    monkeypatch.setattr(config, "MAIL_ENABLED", True)
    monkeypatch.setattr(config, "MAIL_FOLDER", "INBOX")
    assert selfcheck.email_in()["said"] == f"Signed in to your email: {said} in INBOX."


# ---------------------------------------------------------------- settings that are gone from the table
def test_a_setting_the_restored_backup_doesnt_have_isnt_used_any_more(cl, monkeypatch, tmp_path):
    """A place for alerts and an inbox that were set up on this NAS went on being used after a backup from before them was
    restored, and Settings went on showing them, until OneNAS was next started: what's in the table was read again, and
    what was gone from it stayed as it was. Then it was gone without a word."""
    from onenas import backups, config, db, movein
    _put_back(monkeypatch, "NTFY_URL", "MAIL_HOST", "OLLAMA_URL")
    monkeypatch.setattr(backups, "STATE_DIR", str(tmp_path))
    start = [config.NTFY_URL, config.MAIL_HOST, config.OLLAMA_URL]                 # what .env says, or nothing
    here = {"ntfy_url": "http://127.0.0.1:9/set-up-on-this-nas", "mail_host": "mail.set-up-on-this-nas.lan"}
    assert cl.put("/api/settings", json=here).status_code == 200 and [config.NTFY_URL, config.MAIL_HOST] == list(here.values())
    with db.connect() as c:                                 # the restored database takes this one's place: it has neither
        c.execute("DELETE FROM settings WHERE key = ANY(%s)", (list(here),))
    movein._say({"state": "swapped", "message": "Restored", "items": 0})
    movein._finish()
    assert movein.status()["state"] == "done"
    shown = cl.get("/api/settings").json()["values"]
    assert [config.NTFY_URL, config.MAIL_HOST, config.OLLAMA_URL] == start == [shown["ntfy_url"], shown["mail_host"], shown["ollama_url"]]
    assert start[2]                                         # the AI's address is in .env here, never saved: it stays


def test_the_look_every_few_seconds_drops_what_is_gone_too(cl, monkeypatch):
    """The other container knows nothing of a restore: it reads the settings every few seconds, and went on sending alerts
    to the place that was set up here. The password and the setup state go the same way. What a test or a tool has set
    straight in memory is nobody's row, and is left alone."""
    from onenas import config, db
    _put_back(monkeypatch, "NTFY_URL", "NOTIFY_EVENTS", "MEDIA_TABS", "TRASH_DAYS", "SETUP_DONE")
    monkeypatch.setitem(config.AUTH, "hash", config.AUTH["hash"])
    start = (config.NTFY_URL, list(config.NOTIFY_EVENTS), config.TRASH_DAYS)

    def look(*gone):
        with db.connect() as c:
            c.execute("DELETE FROM settings WHERE key = ANY(%s)", (list(gone),))
            config.invalidate()
            config.refresh(c)

    for n in range(2):                                      # twice: what it goes back to is the same each time
        r = cl.put("/api/settings", json={"ntfy_url": "http://127.0.0.1:9/set-up-on-this-nas", "notify_events": ["storage"], "trash_days": 7})
        assert r.status_code == 200 and (config.NTFY_URL, config.NOTIFY_EVENTS, config.TRASH_DAYS) == ("http://127.0.0.1:9/set-up-on-this-nas", ["storage"], 7)
        look("ntfy_url", "notify_events", "trash_days")
        assert (config.NTFY_URL, config.NOTIFY_EVENTS, config.TRASH_DAYS) == start
        config.NOTIFY_EVENTS.append("changed in place")
    # set straight in memory: not from the table, so not put back; nor is one that was changed there since it was read
    monkeypatch.setattr(config, "MEDIA_TABS", "separate" if config.MEDIA_TABS != "separate" else "together")
    assert cl.put("/api/settings", json={"trash_days": 7}).status_code == 200
    monkeypatch.setattr(config, "TRASH_DAYS", 3)
    was = config.MEDIA_TABS
    look("trash_days")
    assert (config.MEDIA_TABS, config.TRASH_DAYS) == (was, 3)
    # the password and the setup state
    assert config.AUTH["hash"] and cl.post("/api/setup/complete").status_code == 200 and config.SETUP_DONE is True
    look("password_hash", "setup_done")
    assert config.AUTH["hash"] is None and config.SETUP_DONE is False


# ---------------------------------------------------------------- alerts that no place took
ALERTS = ("NOTIFY_PROVIDER", "NOTIFY_URL", "NOTIFY_TOKEN", "NTFY_URL", "NOTIFY_EMAIL", "ONENAS_URL", "NOTIFY_DIGEST_HOUR", "NOTIFY_EVENTS")
BACK, AWAY = "http://127.0.0.1:8777/hook", "http://127.0.0.1:9/hook"


def _place(cl, url, **more):
    """The one place for alerts: a webhook at this address."""
    assert cl.put("/api/settings", json={"notify_provider": "webhook", "notify_url": url, **more}).status_code == 200


def _round(when):
    """One round of the alerts, as the worker makes one every few minutes: how many went out, and what arrived."""
    from onenas import db, notify
    HOOKS.clear()
    with db.connect() as c:
        n = notify.run(c, now=when)
    return n, [(m["title"], m["message"]) for m in (json.loads(h[2]) for h in HOOKS)]


def _three_things(cl, when):
    """A place for alerts that works, and three things worth one: the NAS is 95% full, a lease ends in 3 days, and a
    reminder somebody set is for today."""
    from datetime import date, timedelta
    from onenas import db
    _place(cl, BACK, notify_digest_hour=(when.hour + 12) % 24)
    assert cl.post("/api/notify/test").json()["ok"] is True
    assert _round(when) == (0, [])                          # the first round only notes where the sign-ins begin
    with db.connect() as c:
        db.set_state(c, "analytics_volume", json.dumps({"disk": {"total": 100, "used": 95, "free": 5}, "backups": []}))
    lease = _file("Y4/lease.pdf", title="Lease ends: 41 Main St", expires=date.today() + timedelta(days=3))
    _rows("INSERT INTO reminders (item_id, text, on_date) VALUES (%s, 'Call the landlord', current_date) RETURNING id", lease)


def test_an_alert_that_no_place_took_comes_when_one_can_be_reached_again(cl, monkeypatch):
    """It was written down as told while it was made. When the alert service or the internet was away at that minute, "NAS
    almost full" came a day late, and a reminder somebody set, or "Lease ends in 3 days", never came at all."""
    from datetime import datetime, timedelta
    from onenas import db, notify
    _put_back(monkeypatch, *ALERTS)
    at = datetime(2026, 12, 21, 15, 0)
    _three_things(cl, at)
    asked, one = [], notify._send_one
    monkeypatch.setattr(notify, "_send_one", lambda ch, title, *a: asked.append(title) or one(ch, title, *a))
    _place(cl, AWAY)                                        # the alert service can't be reached just now
    assert _round(at + timedelta(minutes=5)) == (0, [])
    tried, said = list(asked), cl.get("/api/connections").json()["notify_error"]
    _place(cl, BACK)                                        # five minutes later it can
    n, came = _round(at + timedelta(minutes=10))
    assert n == 3 and sorted(t for t, _ in came) == ["Call the landlord", "Lease ends in 3 days", "NAS almost full"], came
    # said with each: when it's from, since "in 3 days" and "95% used" were true then
    assert all(m.endswith("\n(From Dec 21, 15:05: it couldn't be sent then.)") for _, m in came), came
    with db.connect() as c:
        assert cl.get("/api/connections").json()["notify_error"] == "" and db.get_state(c, "notify_unsent") == "[]"
    assert _round(at + timedelta(minutes=15)) == (0, [])    # each once
    # While it was away the place was asked once in the round, not once for each alert, and Settings said that they're kept
    assert len(tried) == 1 and said == "webhook: Couldn't reach the notification service (ConnectionError). 3 alerts are kept, and will be sent when it works again."


def test_an_alert_the_service_refuses_isnt_in_the_way_of_the_others(cl, monkeypatch):
    """One that no place takes is tried again for a week, at the end of the line: the others don't wait behind it."""
    from datetime import datetime, timedelta
    from onenas import db, notify
    _put_back(monkeypatch, *ALERTS)
    at = datetime(2026, 12, 21, 15, 0)
    _three_things(cl, at)
    one = notify._send_one

    def picky(ch, title, *a):
        if title == "NAS almost full":
            raise notify.NotifyError("The notification service said no (400): too full")
        return one(ch, title, *a)
    monkeypatch.setattr(notify, "_send_one", picky)
    assert _round(at + timedelta(minutes=5)) == (0, [])                  # it's the first in the line: the rest wait for the next round
    n, came = _round(at + timedelta(minutes=10))
    assert n == 2 and [t for t, _ in came] == ["Lease ends in 3 days", "Call the landlord"]
    assert cl.get("/api/connections").json()["notify_error"] == (
        "webhook: The notification service said no (400): too full. 1 alert is kept, and will be sent when it works again.")
    # a new alert isn't kept waiting by it either
    lease = _rows("SELECT id FROM items WHERE path = 'Y4/lease.pdf'")[0]["id"]
    _rows("INSERT INTO reminders (item_id, text, on_date) VALUES (%s, 'Pay the deposit', current_date) RETURNING id", lease)
    assert _round(at + timedelta(minutes=15)) == (1, [("Pay the deposit", "Lease ends: 41 Main St.")])
    # a week on it is given up, and Settings no longer says that one is kept
    assert _round(at + timedelta(days=7, minutes=6)) == (0, [])
    with db.connect() as c:
        assert db.get_state(c, "notify_unsent") == "[]"
    assert cl.get("/api/connections").json()["notify_error"] == "webhook: The notification service said no (400): too full"


def test_a_daily_summary_that_still_waits_makes_way_for_the_next_days(cl, monkeypatch):
    from datetime import datetime, timedelta
    _put_back(monkeypatch, *ALERTS)
    at = datetime(2026, 12, 21, 15, 0)
    _three_things(cl, at)
    _place(cl, AWAY, notify_digest_hour=8)
    assert _round(at.replace(hour=8) + timedelta(days=1)) == (0, [])     # the summary of the 22nd, and the three, wait
    _place(cl, BACK)
    n, came = _round(at.replace(hour=8) + timedelta(days=2))
    assert n == 4 and [t for t, _ in came].count("OneNAS daily summary") == 1
    assert [m for t, m in came if t == "OneNAS daily summary" and "couldn't be sent" in m] == []


@pytest.mark.parametrize("url, at_once, later", [(AWAY, 0, 6), (BACK, 6, 0)])
def test_nor_is_one_lost_that_goes_out_between_two_rounds(cl, monkeypatch, tmp_path, url, at_once, later):
    """Some go out the moment something happens: lots of files changed at once, an off-site backup or copy that failed, a
    password reset, files through an upload link, and an automation's. They were written down as told and lost the same way,
    the off-site ones above all: the internet that's away is why the backup failed."""
    from datetime import datetime, timedelta
    from types import SimpleNamespace
    from onenas import changes, config, db, offsite, offsite_files, reset, uploads
    _put_back(monkeypatch, *ALERTS)
    at = datetime.now()
    _place(cl, BACK, notify_digest_hour=(at.hour + 12) % 24, notify_events=["backup", "disk"])
    assert _round(at) == (0, [])
    _place(cl, url)

    def no_internet(args, timeout=0):
        raise RuntimeError("Couldn't reach the storage")
    (tmp_path / "onenas-2026-12-21_0300.dump").write_bytes(b"x")
    os.makedirs(f"{NAS}/Y4/Docs")
    for what, name, value in [(offsite, "configured", lambda: True), (offsite, "BACKUP_DIR", str(tmp_path)), (offsite, "_rclone", no_internet),
                              (config, "FILES_OFFSITE", ["Y4/Docs"]),
                              (uploads, "threading", SimpleNamespace(Thread=lambda target, args=(), **kw: SimpleNamespace(start=lambda: target(*args))))]:
        monkeypatch.setattr(what, name, value)
    _duke(cl, notify=True)
    with db.connect() as c:
        c.execute("INSERT INTO file_events (kind, path) SELECT 'changed', 'Y4/' || g || '.docx.locked' FROM generate_series(1, 5) g")
        assert "ransomware" in changes.watch(c)
        changes.release(c)
        uploads._tell(c, {"id": 1, "title": "Move-in photos", "folder": "Y4/In"}, "Anna")
    assert offsite.send(None) is False and offsite_files.run(None, force=True) is False
    reset._tell("", "192.168.1.9", "Firefox on Windows")
    assert _batch() == 1
    six = ["Duke", "Files arrived", "Lots of files changed at once", "Off-site backup failed", "Off-site copy problem", "OneNAS password reset"]
    assert sorted(json.loads(h[2])["title"] for h in HOOKS) == six[:at_once]
    # five minutes later the place can be reached: those that waited come, each once and saying when it's from
    _place(cl, BACK)
    n, came = _round(at + timedelta(minutes=5))
    assert (n, sorted(t for t, _ in came)) == (later, six[:later])
    assert all(m.endswith(": it couldn't be sent then.)") for _, m in came), came
    assert _round(at + timedelta(minutes=10)) == (0, [])
    # what the automation did, as History has it
    assert _rows("SELECT detail FROM activity WHERE detail LIKE 'Automation%%'") == [{"detail": "Automation “Duke” on Y4/In/duke.pdf: " + (
        "an alert" if at_once else "the alert didn't go out yet (webhook: Couldn't reach the notification service (ConnectionError))")}]


def test_one_that_fails_while_a_round_is_at_it_isnt_lost_either(cl, monkeypatch):
    """The web page's container and the other one both send alerts. A round writes down at its end what it has left."""
    from datetime import datetime, timedelta
    from onenas import notify
    _put_back(monkeypatch, *ALERTS)
    at = datetime.now()
    _three_things(cl, at)
    one = notify._send_one

    def away(ch, title, *a):
        if title == "NAS almost full":                      # the round has begun, and just now something else happens
            notify.tell("Off-site backup failed", "Couldn't reach the storage", "#/settings/backups", "backup", "high")
        raise notify.NotifyError("Couldn't reach the notification service")
    monkeypatch.setattr(notify, "_send_one", away)
    assert _round(at + timedelta(minutes=5)) == (0, [])
    monkeypatch.setattr(notify, "_send_one", one)
    n, came = _round(at + timedelta(minutes=10))
    assert n == 4 and sorted(t for t, _ in came) == ["Call the landlord", "Lease ends in 3 days", "NAS almost full", "Off-site backup failed"]
    assert _round(at + timedelta(minutes=15)) == (0, [])


# ---------------------------------------------------------------- the test of the places for alerts
def test_the_test_says_which_place_didnt_get_it(cl, monkeypatch):
    """With a second place added, "Send a test" answered "Sent. Check your phone." also when one of the two didn't get the
    test. Which one failed was only in the log, so a place that doesn't work went unnoticed."""
    from onenas import mailer
    _put_back(monkeypatch, *ALERTS)
    HOOKS.clear()
    away = "Couldn't reach the notification service (ConnectionError)"
    _place(cl, BACK, ntfy_url="http://127.0.0.1:9/my-topic")            # the webhook works; nothing listens where the ntfy topic is
    r = cl.post("/api/notify/test").json()
    assert [h[0] for h in HOOKS] == ["/hook"]
    assert r == {"ok": True, "message": f"Sent to the webhook. Not sent to ntfy: {away}.", "failed": ["ntfy"]}
    # two of a kind: the one under "Also send the same alerts to" is the second
    assert cl.put("/api/settings", json={"notify_provider": "ntfy", "notify_url": "http://127.0.0.1:8777/ntfy/alerts"}).status_code == 200
    r = cl.post("/api/notify/test").json()
    assert r == {"ok": True, "message": f"Sent to the first ntfy topic. Not sent to the second ntfy topic: {away}.", "failed": ["the second ntfy topic"]}
    # three places, and the one in the middle is away
    monkeypatch.setattr(mailer, "ready", lambda: True)
    monkeypatch.setattr(mailer, "send", lambda to, subject, text: None)
    assert cl.put("/api/settings", json={"notify_provider": "webhook", "notify_url": BACK, "notify_email": "me@example.com"}).status_code == 200
    r = cl.post("/api/notify/test").json()
    assert r == {"ok": True, "message": f"Sent to the webhook and email. Not sent to ntfy: {away}.", "failed": ["ntfy"]}
    # all of them got it, or none: as it was
    assert cl.put("/api/settings", json={"ntfy_url": "http://127.0.0.1:8777/ntfy/too", "notify_email": ""}).status_code == 200
    assert cl.post("/api/notify/test").json() == {"ok": True, "message": "Sent. Check your phone."}
    assert cl.put("/api/settings", json={"notify_url": AWAY, "ntfy_url": "http://127.0.0.1:9/too"}).status_code == 200
    assert cl.post("/api/notify/test").json() == {"ok": False, "message": f"webhook: {away}; ntfy: {away}"}
    # the page: no tick beside "Not sent to ntfy", which is all that many would read
    says = _src("connections.ts")
    says = says[says.index("const answer = (t: TestResult, where: string)"):]
    assert "if (at) at.innerHTML = t.ok && !t.failed?.length ? `✓ ${esc(t.message)}` : `<span class=\"err\">${esc(t.message)}</span>`;" in says[:says.index("\n};\n")]


def test_nor_does_a_place_that_misses_the_alerts_themselves_go_unnoticed(cl, monkeypatch):
    """"Last error" is beside the button that sends the test. With two places set up it stayed empty while one of them took
    none of the alerts: those that went to the other one counted as sent, and only the log said the rest."""
    from datetime import datetime, timedelta
    from onenas import db, notify
    _put_back(monkeypatch, *ALERTS)
    at = datetime(2026, 12, 21, 15, 0)
    _three_things(cl, at)
    last = lambda: cl.get("/api/connections").json()["notify_error"]
    assert cl.put("/api/settings", json={"ntfy_url": "http://127.0.0.1:9/my-nas"}).status_code == 200 and last() == ""
    n, came = _round(at + timedelta(minutes=5))
    assert n == 3 and sorted(t for t, _ in came) == ["Call the landlord", "Lease ends in 3 days", "NAS almost full"]
    assert last() == "Not sent to ntfy: Couldn't reach the notification service (ConnectionError)."
    assert _round(at + timedelta(minutes=10)) == (0, []) and last()            # one place has them: they aren't sent again
    # until it takes one
    assert cl.put("/api/settings", json={"ntfy_url": "http://127.0.0.1:8777/ntfy/my-nas"}).status_code == 200
    _rows("INSERT INTO reminders (item_id, text, on_date) SELECT id, 'Pay the deposit', current_date FROM items RETURNING id")
    with db.connect() as c:
        assert notify.run(c, now=at + timedelta(minutes=15)) == 1
    assert last() == ""


def test_the_last_error_goes_when_a_test_gets_through(cl, monkeypatch):
    """What one place missed isn't sent again, so nothing but the next alert, days later maybe, would have taken "Last error"
    away. Somebody who has put the address right and seen the test arrive would find it on the page again."""
    from datetime import datetime, timedelta
    _put_back(monkeypatch, *ALERTS)
    at = datetime(2026, 12, 21, 15, 0)
    _three_things(cl, at)
    last = lambda: cl.get("/api/connections").json()["notify_error"]
    missed = "Not sent to ntfy: Couldn't reach the notification service (ConnectionError)."
    assert cl.put("/api/settings", json={"ntfy_url": "http://127.0.0.1:9/my-nas"}).status_code == 200
    assert _round(at + timedelta(minutes=5))[0] == 3 and last() == missed
    assert cl.post("/api/notify/test").json()["failed"] == ["ntfy"] and last() == missed         # still so
    assert cl.put("/api/settings", json={"ntfy_url": "http://127.0.0.1:8777/ntfy/my-nas"}).status_code == 200
    assert cl.post("/api/notify/test").json() == {"ok": True, "message": "Sent. Check your phone."} and last() == ""


# ---------------------------------------------------------------- automations beside Review
def _batch():
    """One round of the automations, as the intake container makes one: with a connection of its own."""
    from onenas import automations, db
    with db.connect() as c:
        return automations.next_batch(c)


def _duke(cl, name="duke.pdf", **does):
    """A bill in Y4/In that the AI would put with the bills (it waits in Review), and an automation for files named so."""
    for d in ("In", "Bills", "Filed"):
        os.makedirs(f"{NAS}/Y4/{d}", exist_ok=True)
    with open(f"{NAS}/Y4/In/{name}", "wb") as f:
        f.write(b"a bill")
    r = cl.post("/api/automations", json={"name": "Duke", "match": {"field": "name", "pattern": "duke"}, "actions": does})
    assert r.status_code == 200, r.text
    item = _file(f"Y4/In/{name}", title="Duke bill", size=6)
    sid = _rows("""INSERT INTO suggestions (item_id, from_path, to_path, reason, confidence)
                   VALUES (%s, %s, %s, 'AI', 0.9) RETURNING id""", item, f"Y4/In/{name}", f"Y4/Bills/{name}")[0]["id"]
    return item, sid


def _in_review():
    return {r["from_path"]: (r["to_path"], r["reason"]) for r in _rows("SELECT from_path, to_path, reason FROM suggestions WHERE status = 'pending'")}


def test_an_automation_waits_while_a_files_suggestion_is_being_approved(cl, monkeypatch):
    """Somebody approves a file's suggestion in Review, and the file is a long copy to another drive. At that moment the
    automations get to the same file and take its waiting suggestion away for their own. The approval ended in a server
    error although the file had moved, and History had no line to undo the move with."""
    from onenas import organize
    item, sid = _duke(cl, folder="Y4/Filed", review=True, add_tags=["duke"], remind_after=30)
    real, met = organize._transfer, []

    def slow(*a):
        if not met:                                   # the copy is under way, and the automations get to the same file now
            met.append(_batch())
        return real(*a)
    monkeypatch.setattr(organize, "_transfer", slow)
    r = _quiet(cl).post(f"/api/suggestions/{sid}/approve", json={})
    assert r.status_code == 200 and r.json() == {"to_path": "Y4/Bills/duke.pdf"}, (r.status_code, r.text[:200])
    assert _rows("SELECT suggestion_id, from_path, to_path FROM moves") == [{"suggestion_id": sid, "from_path": "Y4/In/duke.pdf", "to_path": "Y4/Bills/duke.pdf"}]
    assert os.path.exists(f"{NAS}/Y4/Bills/duke.pdf") and _rows("SELECT path, tags FROM items WHERE id = %s", item) == [{"path": "Y4/Bills/duke.pdf", "tags": []}]
    # The automation left the file for its next round: none of what it does was done, and nothing is written down for it
    assert met == [0] and _rows("SELECT * FROM reminders") == [] and _rows("SELECT * FROM automation_runs") == []
    # Then it has its turn, each thing once. It is still a file of that name: its own move waits in Review now
    assert _batch() == 1 and _batch() == 0
    assert _in_review() == {"Y4/Bills/duke.pdf": ("Y4/Filed/duke.pdf", "Automation: Duke")}
    assert _rows("SELECT tags FROM items WHERE id = %s", item) == [{"tags": ["duke"]}] and len(_rows("SELECT id FROM reminders")) == 1


def test_nor_does_it_take_one_away_that_is_being_rejected(cl):
    from onenas import db, organize
    item, sid = _duke(cl, folder="Y4/Filed")
    with db.connect() as person, organize._deciding(person, sid):
        assert _batch() == 0 and _rows("SELECT * FROM automation_runs") == [] and list(_in_review()) == ["Y4/In/duke.pdf"]
    # nobody is deciding any more: the automation moves the file itself, as it was told to
    assert _batch() == 1 and _in_review() == {}
    assert _rows("SELECT path FROM items WHERE id = %s", item) == [{"path": "Y4/Filed/duke.pdf"}] and os.path.exists(f"{NAS}/Y4/Filed/duke.pdf")
    assert _rows("SELECT from_path, to_path FROM moves") == [{"from_path": "Y4/In/duke.pdf", "to_path": "Y4/Filed/duke.pdf"}]


def test_an_automation_still_puts_its_own_suggestion_in_the_place_of_the_ais(cl, monkeypatch):
    from onenas import organize
    item, sid = _duke(cl, folder="Y4/Filed", review=True)
    assert _batch() == 1
    assert _in_review() == {"Y4/In/duke.pdf": ("Y4/Filed/duke.pdf", "Automation: Duke")} and _rows("SELECT id FROM suggestions WHERE id = %s", sid) == []
    # and one that doesn't move files has no need to wait for Review: it tags the file while its suggestion is being approved
    _rows("DELETE FROM automations RETURNING id")
    item, sid = _duke(cl, "duke in may.pdf", add_tags=["duke"])
    real, met = organize._transfer, []
    monkeypatch.setattr(organize, "_transfer", lambda *a: (met.append(_batch()), real(*a))[1])
    r = _quiet(cl).post(f"/api/suggestions/{sid}/approve", json={})
    assert r.status_code == 200 and met == [1], (r.status_code, r.text[:200], met)
    assert _rows("SELECT path, tags FROM items WHERE id = %s", item) == [{"path": "Y4/Bills/duke in may.pdf", "tags": ["duke"]}]


@pytest.mark.parametrize("review", [True, False], ids=["asks in Review", "moves it itself"])
def test_an_automation_looks_again_for_a_file_that_was_approved_meanwhile(cl, monkeypatch, review):
    """A round reads its files at the start and takes them one by one, which is a while with a slow drive or many files. When
    somebody approved the second one's suggestion while it was at the first, the automation still took it to be where it
    was: it left a move in Review that nobody could approve ("file has moved since..."), and was done with the file."""
    from onenas import organize
    does = {"folder": "Y4/Filed", "review": review}
    one, _ = _duke(cl, "duke 1.pdf", **does)
    _rows("DELETE FROM automations RETURNING id")
    _, sid = _duke(cl, "duke 2.pdf", **does)
    _rows("UPDATE items SET added_at = now() RETURNING id")                    # both came after the automation was made
    real, met = organize.propose, []

    def meanwhile(conn, it, result, **how):
        if not met:
            met.append(_quiet(cl).post(f"/api/suggestions/{sid}/approve", json={}).json())
        return real(conn, it, result, **how)
    monkeypatch.setattr(organize, "propose", meanwhile)
    assert _batch() == 1 and met == [{"to_path": "Y4/Bills/duke 2.pdf"}]
    assert "Y4/In/duke 2.pdf" not in _in_review() and _rows("SELECT item_id FROM automation_runs") == [{"item_id": one}]
    # at its next round it moves the file from where that is now
    assert _batch() == 1 and _batch() == 0
    here = [r["path"] for r in _rows("SELECT path FROM items ORDER BY id")]
    if review:
        assert here == ["Y4/In/duke 1.pdf", "Y4/Bills/duke 2.pdf"] and _in_review() == {
            here[0]: ("Y4/Filed/duke 1.pdf", "Automation: Duke"), here[1]: ("Y4/Filed/duke 2.pdf", "Automation: Duke")}
    else:
        assert here == ["Y4/Filed/duke 1.pdf", "Y4/Filed/duke 2.pdf"] and _in_review() == {}


def test_nor_does_a_scan_take_one_away_that_is_being_approved(cl, monkeypatch):
    """An audiobook stays where it is. When its folder becomes one of the Library's, the next scan takes what had been
    suggested for it, a place under Music, out of Review, also while somebody was approving that: the same server error."""
    from onenas import db, music, organize
    _put_back(monkeypatch, "AUDIOBOOK_FOLDERS")
    os.makedirs(f"{NAS}/Y4/Heard")
    sids = []
    for n in (1, 2):
        with open(f"{NAS}/Y4/Heard/part {n}.mp3", "wb") as f:
            f.write(b"a chapter")
        sids.append(_rows("INSERT INTO suggestions (item_id, from_path, to_path, reason, confidence) VALUES (%s, %s, %s, %s, 0.95) RETURNING id",
                          _file(f"Y4/Heard/part {n}.mp3"), f"Y4/Heard/part {n}.mp3", f"Y4/Music/part {n}.mp3", music.TAGS + "artist Ann Reader")[0]["id"])
    assert cl.put("/api/settings", json={"audiobook_folders": ["Y4/Heard"]}).status_code == 200
    real, met = organize._transfer, []

    def slow(*a):                                     # the copy is under way, and the scan is here now
        with db.connect() as c:
            met.append(music.leave_audiobooks(c))
        return real(*a)
    monkeypatch.setattr(organize, "_transfer", slow)
    r = _quiet(cl).post(f"/api/suggestions/{sids[0]}/approve", json={})
    assert r.status_code == 200 and r.json() == {"to_path": "Y4/Music/part 1.mp3"}, (r.status_code, r.text[:200])
    assert _rows("SELECT suggestion_id, from_path, to_path FROM moves") == [{"suggestion_id": sids[0], "from_path": "Y4/Heard/part 1.mp3", "to_path": "Y4/Music/part 1.mp3"}]
    assert met == [1] and _in_review() == {}                                   # the other one has gone from Review


# ---------------------------------------------------------------- watched searches and Search's options
def test_a_watched_search_counts_what_the_search_page_lists(cl):
    """Search's options say "Never show these kinds", or categories, and the search page leaves them out unless the search
    itself asks for a kind, an ending or a category. A saved search with its bell on counted them all the same: the alert
    said "2 new" and named a file, and the page it led to showed one."""
    assert cl.put("/api/prefs", json={"search.exclude_kinds": ["archive"], "search.exclude_categories": ["Finance"]}).status_code == 200
    for name, looks_for in (("Backups", {"q": "backup"}), ("Zips", {"ext": "zip"}), ("Archives", {"kind": "archive"}), ("Money", {"category": "Finance"}),
                            ("Paid backups", {"q": "backup", "category": "Finance"})):
        _saved(cl, name, bell=True, **looks_for)
    assert _look() == []
    _file("Y4/backup notes.pdf", text_content="backup of the laptop", title="Backup notes")
    _file("Y4/backup.zip", text_content="backup of the laptop", title="Backup archive")
    _file("Y4/backup drive.pdf", text_content="backup drive, paid", title="Backup drive receipt", category="Finance")
    # the page's own request for "backup", with the options (withDefaults in search.ts)
    page = cl.get("/api/search", params={"q": "backup", "not_kind": "archive", "not_category": "Finance"}).json()["results"]
    assert [x["name"] for x in page] == ["backup notes.pdf"]
    # and whoever asks for .zip files, for archives or for that category wants to hear of them, left out or not
    assert dict(_look()) == {"1 new in “Backups”": "Backup notes", "1 new in “Zips”": "Backup archive", "1 new in “Archives”": "Backup archive",
                             "1 new in “Money”": "Backup drive receipt", "1 new in “Paid backups”": "Backup drive receipt"}
    assert _look() == []                                               # and nothing is told twice
    # the options are the search page's of this moment: without them, what was left out is news after all
    assert cl.put("/api/prefs", json={"search.exclude_kinds": [], "search.exclude_categories": []}).status_code == 200
    assert _look() == [("2 new in “Backups”", "Backup drive receipt, Backup archive")] and _look() == []


# ---------------------------------------------------------------- emails that can't be imported
HALF = "=?utf-7?q?+2AA-?="              # half of a character: Python's reader of an email's lines trips over it
LONG = "".join(random.Random(4).choices(string.ascii_letters, k=6000))


def _email(pdf='filename="bill.pdf"', **lines):
    """An email as it comes from the mail server, odd lines and all, with a PDF attached to it (or nothing)."""
    lines = {"From": "Pat <pat@example.com>", "Subject": "Bill", "Date": "Tue, 15 Dec 2026 09:30:00 -0500", **{k.replace("_", "-"): v for k, v in lines.items()}}
    parts = ["Content-Type: text/plain\r\n\r\nSee attached."]
    if pdf:
        parts.append(f"Content-Type: application/pdf\r\nContent-Disposition: attachment; {pdf}\r\n\r\n%PDF-1.7 {lines['Subject']}")
    head = "".join(f"{k}: {v}\r\n" for k, v in lines.items()) + "MIME-Version: 1.0\r\nContent-Type: multipart/mixed; boundary=x\r\n\r\n"
    return email.message_from_bytes((head + "".join(f"--x\r\n{x}\r\n" for x in parts) + "--x--\r\n").encode())


def _unreadable(about="Lease 2027"):
    """One that can't be read: the name of the file attached to it has half of a character in it."""
    return _email("filename*=utf-7''+2AA-.pdf", From="Odd Lots <odd@example.com>", Subject=about)


def _mailbox(monkeypatch, *emails, **settings):
    """A mailbox with these unread emails in it."""
    from onenas import config
    from test_intake import FakeIMAP
    for k, v in {"INBOX_FOLDER": "Y4/Inbox", "MAIL_ENABLED": True, "MAIL_HOST": "imap.test", "MAIL_USER": "u", "MAIL_PASSWORD": "p", "MAIL_FOLDER": "INBOX",
                 "MAIL_ONLY_UNREAD": True, "MAIL_FROM": [], "MAIL_AFTER": "read", **settings}.items():
        monkeypatch.setattr(config, k, v)
    os.makedirs(f"{NAS}/Y4/Inbox", exist_ok=True)
    return FakeIMAP(emails)


def _check(cl, box):
    """One check of the mailbox, as the intake container makes one every ten minutes: how many files it brought, and what
    the Status page says of the mailbox afterwards, to the owner."""
    from onenas import db, mail
    with db.connect() as c:
        n = mail.run(c, client=box)
    return n, cl.get("/api/intake").json()["mail_error"]


def _came():
    """What's in the inbox, without the day each name begins with."""
    return sorted(n[11:] for n in os.listdir(f"{NAS}/Y4/Inbox"))


def _told():
    return [r["detail"] for r in _rows("SELECT detail FROM activity WHERE kind = 'system' ORDER BY id")]


GIVEN_UP = "OneNAS can't read 1 email and no longer tries to: “Lease 2027” from Odd Lots. If you need what's attached, save it yourself."


def test_an_email_that_cant_be_read_is_left_alone_after_three_checks(cl, monkeypatch, caplog):
    """One that Python's reader trips over was tried again at every check, every ten minutes, for as long as it was unread
    or for thirty days. All that time the Status page said "An email couldn't be imported", and not which one."""
    from fastapi.testclient import TestClient
    box = _mailbox(monkeypatch, _unreadable(), _email())
    tried = lambda: caplog.text.count("couldn't import the email “Lease 2027”")
    for n in (1, 2):                            # as it was; the email after it comes in
        assert _check(cl, box)[1].startswith("An email couldn't be imported: ") and tried() == n and _told() == []
    assert _came() == ["Pat - bill.pdf"]
    for _ in range(5):                          # the third is the last, and the owner is told which one it is
        assert _check(cl, box) == (0, GIVEN_UP) and tried() == 3
    assert len(_told()) == 1 and _told()[0].startswith("The email “Lease 2027” from Odd Lots couldn't be read (")
    # who wrote to the owner, and what about, is the owner's alone. The page is for every account
    dad = {"name": "Dad", "password": "Another-Strong-Pass-88"}
    assert cl.post("/api/accounts", json={**dad, "role": "viewer"}).status_code == 200
    his = TestClient(cl.app)
    assert his.post("/api/login", json=dad).status_code == 200
    assert his.get("/api/intake").json()["mail_error"] == "OneNAS can't read 1 email and no longer tries to."
    # the ones that come later have their turn
    box.msgs[b"3"], box.flags[b"3"] = _email(Subject="Receipt"), set()
    assert _check(cl, box) == (1, GIVEN_UP) and _came() == ["Pat - bill (2).pdf", "Pat - bill.pdf"]
    # and once the owner has read it in the mailbox, or put it elsewhere, nothing is said of it any more
    box.flags[b"1"].add("\\Seen")
    assert _check(cl, box) == (0, "") and _check(cl, box) == (0, "")


def test_an_email_there_is_no_room_for_is_tried_until_it_fits(cl, monkeypatch):
    """That one may come in with the next check, so it's tried for as long as it's there, however often that is."""
    from onenas import mail
    box = _mailbox(monkeypatch, _email(Subject="Lease"), _unreadable(), _email())
    save, full = mail.save, [True]

    def no_room(msg, files):
        if full and msg["Subject"] == "Lease":
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        return save(msg, files)
    monkeypatch.setattr(mail, "save", no_room)
    said = [_check(cl, box)[1] for _ in range(6)]
    assert said[2:] == [f"An email couldn't be imported: No space left on device. {GIVEN_UP}"] * 4 and _came() == ["Pat - bill.pdf"]
    full.clear()
    assert _check(cl, box) == (1, GIVEN_UP) and _came() == ["Pat - bill (2).pdf", "Pat - bill.pdf"]


def test_a_check_that_is_cut_off_counts_too(cl, monkeypatch, caplog):
    """When the mail server hangs up at a later email, with every check, the one that can't be read is left alone all the same."""
    box = _mailbox(monkeypatch, _unreadable(), _email())
    uid = box.uid

    def hangs_up(cmd, *args):
        if cmd == "FETCH" and args[0] == b"2":
            raise imaplib.IMAP4.abort("socket error: EOF")
        return uid(cmd, *args)
    monkeypatch.setattr(box, "uid", hangs_up)
    said = [_check(cl, box) for _ in range(5)]
    assert said[:2] == [(0, "socket error: EOF")] * 2 and said[2:] == [(0, f"socket error: EOF. {GIVEN_UP}")] * 3
    assert caplog.text.count("couldn't import the email “Lease 2027”") == 3 and len(_told()) == 1


def test_a_sender_that_cant_be_read_isnt_one_of_those_that_are_wanted(cl, monkeypatch):
    """Where only some senders' emails are imported it can't be told whether it's from one of them: it stays out, and the
    owner is told of it. But not of one with nothing attached: nothing is missed there."""
    box = _mailbox(monkeypatch, _email("", From=f"{HALF} <news@example.com>", Subject="News"), MAIL_FROM=["duke"])
    assert [_check(cl, box) for _ in range(4)] == [(0, "")] * 4 and _told() == []
    box = _mailbox(monkeypatch, *(_email(From=f"{HALF} <duke@example.com>", Subject=x) for x in ("Lease 2027", "", "March", "April", "May")), MAIL_FROM=["duke"])
    said = [_check(cl, box) for _ in range(4)]
    assert said[2:] == [(0, "OneNAS can't read 5 emails and no longer tries to: “Lease 2027”, “(no subject)”, “March” and 2 more. "
                            "If you need what's attached, save it yourself.")] * 2 and _came() == [] and len(_told()) == 5


@pytest.mark.parametrize("line, came", [
    ({"Subject": "=?utf-8?q?Bill=00?="}, "Pat - bill.pdf"), ({"From": "=?utf-8?q?Pat=00?= <pat@example.com>"}, "Pat - bill.pdf"), ({"Message_ID": "<1\0@example.com>"}, "Pat - bill.pdf"),
    ({"Subject": HALF}, "Pat - bill.pdf"), ({"From": f"{HALF} <pat@example.com>"}, "Email - bill.pdf"), ({"Message_ID": f"<{LONG}@example.com>"}, "Pat - bill.pdf"),
    ({"Date": "Tue, 15 Dec 99999999999999999999 09:30:00 -0500"}, "Pat - bill.pdf"),
], ids=["zero byte in the subject", "zero byte in the sender", "zero byte in the id", "half a character in the subject", "half a character in the sender", "an id of 6,000 letters", "a year of 20 digits"])
def test_an_odd_line_neither_keeps_an_emails_attachment_out_nor_brings_it_in_again(cl, monkeypatch, line, came):
    """An email's own lines are only for the name of the file and for the record. With a zero byte in the subject, as some
    junk has it, the database refused the record when the attachment was saved already: every check saved it once more."""
    box = _mailbox(monkeypatch, _email(**line), MAIL_AFTER="none")              # so it's met again with every check
    assert [_check(cl, box) for _ in range(4)] == [(1, ""), (0, ""), (0, ""), (0, "")] and _came() == [came]
