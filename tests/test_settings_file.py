"""The settings file: what goes in it, what never does, locked passwords and keys, and loading it
into another install (adding what's missing, or replacing)."""
import json

import pytest
from conftest import reset_db, add_addons

GOOD = "Correct-Horse-42-Battery"


@pytest.fixture()
def cl():
    reset_db()
    from onenas import auth, config, db
    db.init(); add_addons(); auth.reset_limits()
    config.AUTH.update({"hash": None, "totp": None, "recovery": []})
    config.SETUP_DONE = False; config.invalidate()
    with db.connect() as c:
        config.refresh(c, max_age=0)
    from fastapi.testclient import TestClient
    from onenas import api
    t = TestClient(api.app)
    t.post("/api/setup/password", json={"password": GOOD})
    yield t
    auth.reset_limits()


def _fill(cl):
    from onenas import db
    with db.connect() as c:
        song = c.execute("INSERT INTO items (path, name, ext, status, meta) VALUES ('Music/a.mp3','a.mp3','.mp3','done','{\"Title\":\"A\"}') RETURNING id").fetchone()["id"]
    cl.put("/api/settings", json={"music_folder": "Tunes", "mail_password": "hunter2-secret", "music_menu": False})
    cl.post("/api/rules", json={"name": "Taxes", "pattern": "1099", "target_folder": "Taxes"})
    cl.post("/api/saved", json={"name": "Leases", "params": {"q": "lease"}})
    cl.put("/api/review/views", json=[{"name": "Sure ones", "min": 0.9}])
    cl.post("/api/properties", json={"name": "Duplex", "address": "1 Oak St", "folders": "Properties/Duplex"})
    cl.post("/api/music/playlists", json={"name": "Mix", "ids": [song]})
    cl.put(f"/api/music/position/{song}", json={"position": 120, "duration": 4000})
    return song


def _export(cl, **body):
    r = cl.post("/api/config-backup/export", json=body)
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    return r.text


def test_whats_in_the_file(cl):
    _fill(cl)
    text = _export(cl, browser={"onenas.accent": "#5b5bd6", "other": "x"})
    f = json.loads(text)
    assert f["format"] == "onenas-settings" and f["settings"]["music_folder"] == "Tunes"
    assert [r["name"] for r in f["rules"]] == ["Taxes"] and f["saved_searches"][0]["params"] == {"q": "lease"}
    assert f["review_views"][0]["name"] == "Sure ones" and f["properties"][0]["address"] == "1 Oak St"
    assert f["playlists"] == [{"name": "Mix", "songs": ["Music/a.mp3"]}] and f["play_positions"][0]["position"] == 120
    assert f["browser"] == {"onenas.accent": "#5b5bd6"}
    # no secrets unless asked, and never the sign-in password or the two-step secret
    for bad in ("hunter2-secret", "password_hash", "scrypt$", "totp", "calendar_token"):
        assert bad not in text
    assert "secrets" not in f


def test_passwords_and_keys_are_locked(cl):
    _fill(cl)
    assert cl.post("/api/config-backup/export", json={"passphrase": "short"}).status_code == 400
    assert cl.post("/api/config-backup/export", json={"passphrase": "long enough phrase", "password": "nope"}).status_code == 403
    text = _export(cl, passphrase="long enough phrase", password=GOOD)
    assert "hunter2-secret" not in text and json.loads(text)["secrets"]["cipher"] == "aes-256-gcm"
    assert cl.post("/api/config-backup/preview", json={"file": text, "passphrase": "wrong phrase!"}).status_code == 400
    p = cl.post("/api/config-backup/preview", json={"file": text, "passphrase": "long enough phrase"}).json()
    assert p["has_secrets"] and p["secrets_opened"]


def test_loading_into_a_fresh_install(cl):
    _fill(cl)
    text = _export(cl, passphrase="long enough phrase", password=GOOD)
    # a new install: empty, different password
    reset_db()
    from onenas import auth, config, db
    db.init(); add_addons(); auth.reset_limits(); config.AUTH.update({"hash": None}); config.invalidate()
    with db.connect() as c:
        config.refresh(c, max_age=0)
    from fastapi.testclient import TestClient
    from onenas import api
    new = TestClient(api.app)
    new.post("/api/setup/password", json={"password": "Another-Good-Pass-77"})
    with db.connect() as c:
        c.execute("INSERT INTO items (path, name, ext, status) VALUES ('Music/a.mp3','a.mp3','.mp3','done')")
    p = new.post("/api/config-backup/preview", json={"file": text}).json()
    assert p["rules"] == {"in_file": 1, "add": 1} and "music_folder" in p["settings"]["change"] and p["has_secrets"]
    assert p["files_found"] == {"of": 1, "found": 1}
    assert new.post("/api/config-backup/restore", json={"file": text, "password": GOOD}).status_code == 403   # this install's password
    r = new.post("/api/config-backup/restore", json={"file": text, "password": "Another-Good-Pass-77", "passphrase": "long enough phrase"}).json()
    assert r["done"]["rules"] == 1 and r["done"]["playlists"] == 1
    config.invalidate()
    vals = new.get("/api/settings").json()["values"]
    assert vals["music_folder"] == "Tunes" and config.MAIL_PASSWORD == "hunter2-secret"
    assert new.get("/api/music/playlists").json()[0]["n"] == 1
    assert new.get("/api/review/views").json()[0]["name"] == "Sure ones"
    # the old install's sign-in password didn't come along
    auth.reset_limits()
    assert TestClient(api.app).post("/api/login", json={"password": GOOD}).status_code == 401
    # loading again adds nothing twice
    again = new.post("/api/config-backup/restore", json={"file": text, "password": "Another-Good-Pass-77"}).json()["done"]
    assert again["rules"] == 0 and again["saved_searches"] == 0 and again["properties"] == 0 and again["playlists"] == 0


def test_replace_and_bad_files(cl):
    _fill(cl)
    text = _export(cl)
    cl.post("/api/rules", json={"name": "Addon", "pattern": "zzz"})
    r = cl.post("/api/config-backup/restore", json={"file": text, "password": GOOD, "replace": True}).json()
    assert [x["name"] for x in cl.get("/api/rules").json()] == ["Taxes"]
    for bad in ("not json", json.dumps({"format": "other"}), json.dumps({"format": "onenas-settings", "version": 99}), "[]"):
        assert cl.post("/api/config-backup/preview", json={"file": bad}).status_code == 400
    # unknown or bad settings are skipped, not saved
    f = json.loads(text); f["settings"].update({"evil_key": "x", "scan_interval_min": "lots", "password_hash": "x"})
    p = cl.post("/api/config-backup/preview", json={"file": json.dumps(f)}).json()
    assert "evil_key" in p["settings"]["skipped"] and "password_hash" not in json.dumps(p)
    cl.post("/api/config-backup/restore", json={"file": json.dumps(f), "password": GOOD})
    from onenas import db
    with db.connect() as c:
        assert not c.execute("SELECT 1 FROM settings WHERE key='evil_key'").fetchone()
    assert any(a["detail"].startswith("Loaded a settings file") for a in cl.get("/api/activity").json()["rows"])
    assert cl.post("/api/login", json={"password": GOOD}).status_code == 200


def test_snapshot_for_backups(cl, tmp_path, monkeypatch):
    from onenas import configbackup
    _fill(cl)
    monkeypatch.setattr(configbackup, "SNAPSHOT", str(tmp_path / "onenas-settings.json"))
    configbackup.write_snapshot()
    f = json.loads((tmp_path / "onenas-settings.json").read_text())
    assert f["rules"][0]["name"] == "Taxes" and "secrets" not in f and "hunter2" not in json.dumps(f)
