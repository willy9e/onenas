"""Admins run OneNAS along with the owner. Kept from them: what somebody could take over the owner's account with, by every
road to it, and that there are locked folders."""
import os
import re
import time

import pytest
from conftest import TEST_PASSWORD, client, reset_db

PW, OWN = "Probe-Horse-77-Long", TEST_PASSWORD
ALL = ["add", "organize", "delete", "share", "ask", "addons"]


@pytest.fixture
def nas(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from onenas import api, auth, config, db, rights
    from test_accounts_apart import ADDONS
    reset_db()
    owner = client((*ADDONS, "docedit"))
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    pw = auth.hash_password(PW)

    class Nas:
        api, root = owner, tmp_path

        def account(self, name, level="editor", on=ALL):
            role, disabled = rights.legacy(level, on, [], None, False)
            with db.connect() as c:
                uid = c.execute("INSERT INTO users (name, pw_hash, level, rights, role, disabled) VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                                (name, pw, level, list(on), role, disabled)).fetchone()["id"]
            (tmp_path / "Users" / name).mkdir(parents=True, exist_ok=True)
            return uid

        def signin(self, name, **more):
            auth.reset_limits()
            t = TestClient(api.app)
            r = t.post("/api/login", json={"name": name, "password": PW, **more})
            return t if r.status_code == 200 else r

        def file(self, path):
            (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / path).write_text("x")
            with db.connect() as c:
                return c.execute("INSERT INTO items (path, name, ext, size, status) VALUES (%s, %s, '.txt', 1, 'done') RETURNING id", (path, os.path.basename(path))).fetchone()["id"]
    n = Nas()
    n.boss, n.kim = n.account("Boss", "admin"), n.account("Kim")
    n.admin = n.signin("Boss")
    yield n
    with db.connect() as c:                 # what these tests set mustn't stay for the next file's
        c.execute("DELETE FROM settings WHERE key NOT IN ('password_hash', 'secret_key', 'setup_done')")
        config.invalidate()
        config.refresh(c, max_age=0)


OWNERS = [("GET", "/api/move"), ("POST", "/api/move/ticket"), ("POST", "/api/move/ready"), ("POST", "/api/move/restore"), ("PUT", "/api/move/upload"),
          ("POST", "/api/config-backup/preview"), ("POST", "/api/config-backup/restore"), ("GET", "/api/reset/setup"), ("POST", "/api/reset/email"),
          ("POST", "/api/reset/email/confirm"), ("POST", "/api/reset/email/remove"), ("GET", "/api/security"), ("POST", "/api/security/sessions/others/end"),
          ("POST", "/api/security/2fa/start"), ("POST", "/api/security/2fa/disable"), ("POST", "/api/settings/password"), ("GET", "/api/locked"), ("POST", "/api/locked"),
          ("POST", "/api/locked/open"), ("GET", "/api/locked/list?path=Vault"), ("POST", "/api/locked/remove"), ("POST", "/api/offsite/test"),
          ("POST", "/api/offsite/files/restore"), ("POST", "/api/offsite/files/follow")]


@pytest.mark.parametrize("method, url", OWNERS)
def test_the_owners_alone(nas, method, url):
    r = nas.admin.request(method, url, json={"password": PW, "path": "Vault"})
    assert r.status_code == 403, r.text


def test_an_admin_runs_onenas(nas):
    a = nas.admin
    for url in ("/api/settings", "/api/activity", "/api/backups", "/api/accounts", "/api/automations", "/api/rules", "/api/tasks", "/api/tasks/now", "/api/selfcheck", "/api/diagnostics",
                "/api/database", "/api/sensitive", "/api/analytics/recycle", "/api/addons", "/api/bank", "/api/storage", "/api/offsite", "/api/updates", "/api/import", "/api/versions",
                "/api/meaning", "/api/pictures/chip", "/api/cleanup", "/api/drives", "/api/stats", "/api/changes", "/api/apps"):
        r = a.get(url)
        assert r.status_code == 200, (url, r.status_code, r.text[:200])
    assert a.put("/api/settings", json={"about": "hello"}).json()["values"]["about"] == "hello"
    assert a.post("/api/changes/hold", json={"on": True}).json()["hold"]["text"] == "Boss put it on hold."
    assert a.post("/api/changes/hold", json={"on": False}).status_code == 200
    assert a.post("/api/config-backup/export", json={}).status_code == 200


def test_an_admin_sees_private_folders_and_everybodys_albums(nas):
    i = nas.file("Users/Kim/letter.txt")
    kim = nas.signin("Kim")
    aid = kim.post("/api/albums", json={"name": "Mine", "items": [i]}).json()["id"]
    a = nas.admin
    assert a.get(f"/api/items/{i}").status_code == 200
    assert [f["name"] for f in a.get("/api/browse", params={"path": "Users/Kim"}).json()["files"]] == ["letter.txt"]
    assert a.get(f"/api/albums/{aid}").status_code == 200 and a.put(f"/api/albums/{aid}", json={"name": "New"}).status_code == 200
    assert a.patch(f"/api/items/{i}", json={"title": "x"}).status_code == 200
    s = kim.post("/api/shares", json={"item_id": i, "days": 1}).json()["id"]
    assert [x["id"] for x in a.get("/api/shares").json()] == [s] and a.post(f"/api/shares/{s}/end").json()["ok"]
    assert a.get("/api/shares").json()[0]["live"] is False
    assert a.post("/api/fs/trash", json={"item_ids": [i]}).json()["trashed"] == 1
    [gone] = a.get("/api/trash").json()["items"]
    assert a.post("/api/trash/delete", json={"paths": [gone["path"]]}).status_code == 200 and not a.get("/api/trash").json()["items"]


# ---------------------------------------------------------------- settings
@pytest.mark.parametrize("key, value", [("mail_host", "mail.evil.example"), ("mail_password", "x"), ("mail_user", "me"), ("smtp_host", "mail.evil.example"), ("smtp_password", "x"),
                                        ("smtp_from", "me@evil.example"), ("offsite_kind", "sftp"), ("offsite_host", "evil.example"), ("offsite_passphrase", "x"), ("offsite_secret", "__clear__")])
def test_settings_that_stay_the_owners(nas, key, value):
    before = nas.api.get("/api/settings").json()["values"]
    r = nas.admin.put("/api/settings", json={"about": "changed", key: value})
    assert r.status_code == 403, r.text
    assert nas.api.get("/api/settings").json()["values"] == before


def test_a_page_may_send_them_along_as_they_are(nas):
    v = nas.admin.get("/api/settings").json()["values"]
    r = nas.admin.put("/api/settings", json={"about": "hi", "mail_host": v["mail_host"], "mail_port": v["mail_port"], "mail_password": "", "smtp_port": str(v["smtp_port"])})
    assert r.status_code == 200 and r.json()["values"]["about"] == "hi"


def test_every_setting_about_mail_and_off_site_is_the_owners():
    from onenas import config, setup
    assert {k for k in config.SETTINGS if k.startswith(("mail_", "smtp_", "offsite_"))} == setup.OWNER_KEYS


def test_no_trying_out_of_mail_and_no_passwords_in_a_file(nas):
    assert nas.admin.post("/api/setup/test", json={"service": "mail", "host": "mail.example", "user": "x", "token": "x"}).status_code == 403
    assert nas.admin.post("/api/config-backup/export", json={"passphrase": "long enough", "password": PW}).status_code == 403
    assert nas.api.post("/api/config-backup/export", json={"passphrase": "long enough", "password": OWN}).status_code == 200


# ---------------------------------------------------------------- accounts
def test_only_the_owner_makes_changes_or_deletes_an_admin(nas):
    a, two = nas.admin, nas.account("Two", "admin")
    new = {"name": "New", "password": PW, "folders": [], "everything": True}
    assert a.post("/api/accounts", json={**new, "level": "admin"}).status_code == 403
    assert a.post("/api/accounts", json={**new, "level": "editor"}).status_code == 200
    assert a.put(f"/api/accounts/{nas.kim}", json={"level": "admin"}).status_code == 403
    for uid in (two, nas.boss):
        for change in ({"name": "X"}, {"password": PW + "1"}, {"level": "viewer"}, {"disabled": True}, {"display": "X"}, {"ends_on": "2020-01-01"}, {"folders": ["Shared"]}, {"twofa": False}, {"role": "editor"}):
            assert a.put(f"/api/accounts/{uid}", json=change).status_code == 403, change
        assert a.delete(f"/api/accounts/{uid}").status_code == 403
        assert a.put(f"/api/accounts/{uid}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 403
    assert a.put(f"/api/accounts/{nas.kim}", json={"level": "viewer"}).json()["level"] == "viewer"
    assert a.put(f"/api/accounts/{nas.kim}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    assert a.delete(f"/api/accounts/{nas.kim}").status_code == 200
    assert nas.api.put(f"/api/accounts/{two}", json={"level": "editor"}).status_code == 200
    assert nas.api.delete(f"/api/accounts/{nas.boss}").status_code == 200
    assert a.get("/api/settings").status_code == 401


def test_an_admin_doesnt_end_the_owners_passkeys(nas):
    from onenas import db
    with db.connect() as c:
        pk = c.execute("INSERT INTO passkeys (user_id, cred_id, public_key, sign_count, rp_id, name) VALUES (NULL, 'a', 'b', 0, 'x', 'Mine') RETURNING id").fetchone()["id"]
    nas.admin.delete(f"/api/passkeys/{pk}")
    with db.connect() as c:
        assert c.execute("SELECT 1 FROM passkeys WHERE id = %s", (pk,)).fetchone()


# ---------------------------------------------------------------- locked folders
def test_no_page_tells_an_admin_of_a_locked_folder(nas):
    from onenas import activity, config, db, rights
    i = nas.file("Zvault/deed.txt")
    nas.file("Shared/a.txt")
    nas.api.post("/api/fs/rename", json={"item_id": i, "name": "will.txt"})
    nas.api.get(f"/api/file/{i}?download=1")
    with db.connect() as c:
        c.execute("INSERT INTO shares (token, path, is_dir, created_by) VALUES ('tok', 'Zvault', true, '')")
    nas.api.put("/api/settings", json={"files_offsite": ["Zvault", "Shared"], "exclude_folders": ["Zvault/tmp"], "about": "Deeds and wills are in Zvault."})
    assert nas.api.post("/api/locked", json={"path": "Zvault"}).status_code == 200
    activity.log("security", "Stopped locking Zvault; OneNAS will index it again")
    activity.log("download", "Opened Zvault/deed.txt (locked)")
    assert "Zvault" in nas.api.get("/api/settings").text and "Zvault" in nas.api.get("/api/browse").text        # the owner is told
    told, asked = {}, 0
    for path, ops in nas.api.app.openapi()["paths"].items():
        need = rights.need_for("GET", path)
        if "get" not in ops or "{" in path or need is None or need.kind == "owner":
            continue
        q = {p["name"]: {"q": "zvault", "path": "", "tab": "movies"}.get(p["name"], "1") for p in ops["get"].get("parameters", []) if p["required"]}
        r = nas.admin.get(path, params=q)
        asked += r.status_code == 200
        if re.search(r"zvault|will\.txt|deed\.txt|locked folder", r.text, re.I):
            told[path] = re.search(r".{60}(zvault|will\.txt|deed\.txt|locked folder).{40}|zvault", r.text, re.I | re.S)[0]
    assert not told
    assert asked > 60
    for q in ("zvault", "locked"):
        assert not nas.admin.get("/api/activity", params={"q": q}).json()["total"]
    for path in ("Zvault", "Zvault/deed.txt"):
        assert "Zvault" not in str(nas.admin.get("/api/browse", params={"path": path}).json()["folders"])
        assert nas.admin.post("/api/fs/rename", json={"path": path, "name": "x"}).status_code in (400, 404)
    assert nas.admin.post("/api/shared/folders", json={"path": "Zvault", "users": [nas.kim]}).status_code in (400, 403, 404)
    # what an Admin isn't shown of a list it saves stays in it
    v = nas.admin.get("/api/settings").json()["values"]
    assert v["files_offsite"] == ["Shared"]
    nas.admin.put("/api/settings", json={"files_offsite": ["Shared", "Other"], "exclude_folders": v["exclude_folders"]})
    assert set(config.FILES_OFFSITE) == {"Zvault", "Shared", "Other"} and config.EXCLUDE_FOLDERS == ["Zvault/tmp"]


# ---------------------------------------------------------------- settings with a locked folder's name in them
# The settings that are a text or a list and in which nobody names a folder: a choice, a model, an address, a login. A new one goes in here, or with
# the others (setup.USUAL)
NO_FOLDER = {"ollama_url", "ollama_model", "embed_model", "vision_model", "filing_model", "vision_mode", "immich_url", "immich_public_url", "update_check", "ocr_lang", "weekly_email_to",
             "smtp_host", "smtp_user", "mail_host", "mail_user", "mail_after", "offsite_kind", "offsite_endpoint", "offsite_region", "offsite_key_id", "offsite_host", "offsite_user",
             "notify_email", "ntfy_url", "media_tabs", "onenas_url", "notify_provider", "notify_url", "notify_user", "notify_events", "transcribe_url", "transcribe_model", "transcribe_scope"}
THE_OWNERS = {"about": "Bills, photos, and what Grandma wrote down in Recipes.", "vision_mode": "off", "transcribe_scope": "audio+video", "trash_days": 14, "music_folder": "Recipes/Songs",
              "mail_from": ["bills@power.example", "Recipes", "Jones, Ann"], "exclude_patterns": ["Recipes", "docker", "Jones, Ann", "Recipes"],
              "exclude_folders": ["Backups/Old", "Recipes/tmp", "Shared/Raw"], "files_offsite": ["Shared", "Recipes", "Photos/Trips"], "movie_folders": ["Films", "Recipes/Films", "Smith, John"]}


def _lock(*folders):
    import json

    from onenas import db
    with db.connect() as c:
        db.set_state(c, "locked_folders", json.dumps(folders))


def _settings(who):
    r = who.get("/api/settings")
    assert r.status_code == 200, r.text
    return r.json()["values"]


def _page(values):
    """The settings as the web's pages send all of theirs with every Save: some lists on one line, and nothing for a key that's kept."""
    lines = ("exclude_patterns", "photo_folders", "movie_folders", "tv_folders", "book_folders", "audiobook_folders", "mail_from")
    return {k: "" if isinstance(v, dict) else ", ".join(v) if k in lines else v for k, v in values.items()}


@pytest.fixture
def boss(nas):
    """The Admin, to whom an error of the server's own is an answer like another."""
    from fastapi.testclient import TestClient
    quiet = TestClient(nas.api.app, raise_server_exceptions=False)
    quiet.cookies.update(nas.admin.cookies)
    return quiet


@pytest.mark.parametrize("folder", ["Scans", "Music", "Audio", "Inbox", "Users", "OneNAS", "Backup", "Categories", "Set"])
def test_a_locked_folder_called_like_a_word_of_onenas_own(nas, boss, folder):
    """The usual settings are full of them: a choice ("scans"), a folder's usual name, one of the alerts, and what a setting itself is called. That says
    nothing of a folder here, and an Admin gets it as it is."""
    owners = _settings(nas.api)
    _lock(folder)
    assert _settings(boss) == owners
    r = boss.put("/api/settings", json=_page(owners))
    assert r.status_code == 200, r.text
    assert r.json()["values"] == _settings(nas.api) == owners


@pytest.mark.parametrize("folder, instead", [
    ("Recipes", {"about": "", "music_folder": "Music", "mail_from": ["bills@power.example", "Jones, Ann"], "exclude_patterns": ["docker", "Jones, Ann"], "exclude_folders": ["Backups/Old", "Shared/Raw"],
                 "files_offsite": ["Shared", "Photos/Trips"], "movie_folders": ["Films", "Smith, John"]}),
    ("Smith, John", {"movie_folders": ["Films", "Recipes/Films"]}),
    ("Pictures", {"photo_folders": ["Photos", "Immich", "DCIM", "Camera Roll", "iCloud Photos"]})])
def test_a_page_an_admin_saves_as_they_got_it_changes_nothing(nas, boss, folder, instead):
    """A setting that names a locked folder is told without it. The page sends all it has with every Save, and what the owner wrote there isn't to go for that."""
    assert nas.api.put("/api/settings", json=THE_OWNERS).status_code == 200
    owners = _settings(nas.api)
    _lock(folder)
    told = _settings(boss)
    assert told == {**owners, **instead}
    r = boss.put("/api/settings", json=_page(told))
    assert r.status_code == 200, r.text
    assert r.json()["values"] == told and _settings(nas.api) == owners


def test_what_an_admin_changes_is_saved_beside_what_they_werent_told(nas, boss):
    (nas.root / "Smith, Jane").mkdir()
    nas.api.put("/api/settings", json=THE_OWNERS)
    owners = _settings(nas.api)
    _lock("Recipes")
    changes = {"trash_days": 31, "vision_mode": "scans", "exclude_patterns": "docker, tmp", "exclude_folders": [], "files_offsite": ["Photos/Trips", "Other", "Shared"],
               "movie_folders": "Smith, John, Smith, Jane"}
    r = boss.put("/api/settings", json={**_page(_settings(boss)), **changes})
    assert r.status_code == 200, r.text
    owners |= {"trash_days": 31, "vision_mode": "scans", "exclude_patterns": ["Recipes", "docker", "tmp", "Recipes"], "exclude_folders": ["Recipes/tmp"],
               "files_offsite": ["Photos/Trips", "Recipes", "Other", "Shared"], "movie_folders": ["Smith, John", "Recipes/Films", "Smith, Jane"]}
    assert _settings(nas.api) == owners
    assert boss.put("/api/settings", json={"about": "All of ours", "music_folder": "Songs"}).status_code == 200          # their own words, in the place of the owner's
    assert _settings(nas.api) == {**owners, "about": "All of ours", "music_folder": "Songs"}
    assert boss.put("/api/settings", json={"mail_from": "", "trash_days": 5}).status_code == 403                         # and what's the owner's alone stays that
    assert _settings(nas.api) == {**owners, "about": "All of ours", "music_folder": "Songs"}


def test_an_admin_can_put_right_what_came_with_the_installation(nas, boss, monkeypatch):
    """What's in .env isn't checked: an address that OneNAS wouldn't take in Settings can be there."""
    from onenas import config
    monkeypatch.setattr(config, "NOTIFY_EMAIL", "ann")
    assert _settings(boss)["notify_email"] == "ann"
    r = boss.put("/api/settings", json={"notify_email": "ann@home.example"})
    assert r.status_code == 200 and _settings(nas.api)["notify_email"] == "ann@home.example", r.text


def test_no_setting_names_a_locked_folder_to_an_admin(nas, boss):
    from onenas import config
    can = {k: config.current(k) for k, (_, _, secret) in config.SETTINGS.items() if not secret and k not in NO_FOLDER and isinstance(config.current(k), (str, list))}
    names = {k: ["Recipes/Old"] if isinstance(v, list) else "Recipes/Old" for k, v in can.items()} | {"offsite_bucket": "old-Recipes", "smtp_from": "Recipes <nas@home.example>"}
    r = nas.api.put("/api/settings", json=names)
    assert r.status_code == 200 and {k: r.json()["values"][k] for k in can} == names, r.text
    nas.file("Recipes/Old/Kim/letter.txt")
    _lock("Recipes")
    told = _settings(boss)
    assert {k: told[k] for k in can} == {**{k: [] for k in can}, "about": "", "inbox_folder": "Inbox", "music_folder": "Music", "recordings_folder": "Audio/Recordings", "homes_folder": "Users",
                                         "mail_folder": "INBOX", "mail_move_to": "OneNAS", "offsite_path": "onenas", "offsite_bucket": "", "smtp_from": ""}
    assert boss.put("/api/settings", json=_page(told)).status_code == 200            # the last five are the owner's alone, and the page sends them too
    assert _settings(nas.api) == r.json()["values"]
    r = boss.put("/api/settings", json={"homes_folder": "People"})                   # where the private folders are isn't said either when they can't be elsewhere
    assert r.status_code == 409 and "Kim has files" in r.text and "Recipes" not in r.text


# ---------------------------------------------------------------- the other pages that leave out what names a locked folder
def test_an_admins_settings_file_leaves_out_what_names_a_locked_folder_and_empties_nothing(nas, boss):
    """Only the owner can load one. What isn't told in it stays as it is then: a text that was emptied, or a list that was cut, would take its place."""
    nas.api.put("/api/settings", json={**THE_OWNERS, "exclude_patterns": "docker, Recipes, @eaDir, Recipes", "transcribe_url": "audio.home.example"})
    for name, pattern in (("Bills", "invoice"), ("Grandma", "Recipes")):
        assert nas.api.post("/api/rules", json={"name": name, "field": "text", "match_type": "contains", "pattern": pattern, "add_tags": ["x"]}).status_code == 200
    for name, params in (("Roof", {"q": "roof"}), ("Pies", {"q": "pie", "folder": "Recipes/2024"})):
        assert nas.api.post("/api/saved", json={"name": name, "params": params}).status_code == 200
    owners, look = _settings(nas.api), {"onenas.theme": "dark"}
    _lock("Recipes", "Audio", "Text", "Settings", "Rules", "Dark", time.strftime("%Y"))
    f = boss.post("/api/config-backup/export", json={"browser": look}).json()
    assert "Recipes" not in str(f)
    assert f["format"] == "onenas-settings" and f["made"] and f["browser"] == look
    assert f["settings"] == {"vision_mode": "off", "transcribe_scope": "audio+video", "trash_days": 14, "mail_from": ["bills@power.example", "Jones, Ann"], "exclude_folders": ["Backups/Old", "Shared/Raw"],
                             "files_offsite": ["Shared", "Photos/Trips"], "movie_folders": ["Films", "Smith, John"], "exclude_patterns": ["docker", "@eaDir"],
                             "transcribe_url": "https://audio.home.example"}
    assert [r["name"] for r in f["rules"]] == ["Bills"] and [(x["name"], x["params"]) for x in f["saved_searches"]] == [("Roof", {"q": "roof"})]
    load = lambda file: nas.api.post("/api/config-backup/restore", json={"file": file, "password": OWN}).status_code
    assert nas.api.post("/api/config-backup/preview", json={"file": f}).json()["settings"]["change"] == []
    assert load(f) == 200 and _settings(nas.api) == owners
    nas.api.put("/api/settings", json={"exclude_folders": ["Recipes/tmp", "New"], "files_offsite": ["Other"], "trash_days": 5})
    assert load(f) == 200 and _settings(nas.api) == {**owners, "exclude_folders": ["Recipes/tmp", "Backups/Old", "Shared/Raw"], "files_offsite": ["Shared", "Photos/Trips"]}
    mine = nas.api.post("/api/config-backup/export", json={}).json()                    # the owner's own is taken at its word
    nas.api.put("/api/settings", json={"files_offsite": ["Shared", "Recipes"]})
    assert load(mine) == 200 and _settings(nas.api)["files_offsite"] == ["Shared", "Photos/Trips"]


def test_an_admins_settings_file_says_no_more_than_the_page(nas, boss):
    """Some settings are in force up to a length, and kept as they were typed. What's behind that isn't on the page, and could name a folder in the file."""
    from onenas import config
    nas.api.put("/api/settings", json={"about": "Bills. " * 100 + "Recipes", "files_offsite": [*(f"F{n}" for n in range(50)), "Recipes"], "exclude_patterns": "docker, @eaDir", "trash_days": 14})
    _lock("Recipes")
    f, told = boss.post("/api/config-backup/export", json={}).json(), _settings(boss)
    assert set(f["settings"]) == {"about", "files_offsite", "exclude_patterns", "trash_days"} and len(told["about"]) == 600
    assert {k: config.SETTINGS[k][1](v) for k, v in f["settings"].items()} == {k: told[k] for k in f["settings"]} and "Recipes" not in str(f)


def test_an_admin_is_shown_the_automations_that_say_nothing_of_a_locked_folder(nas, boss):
    for name, match in (("Bills", {"field": "text", "match_type": "contains", "pattern": "invoice"}), ("Pies", {"folder": "Recipes"}), ("Cakes", {"field": "name", "pattern": "recipes"})):
        assert nas.api.post("/api/automations", json={"name": name, "match": match, "actions": {"add_tags": ["x"]}}).status_code == 200
    _lock("Recipes", "Text", "Contains", "Pattern")
    assert [a["name"] for a in boss.get("/api/automations").json()] == ["Bills"]


def test_an_admin_is_told_what_a_scan_couldnt_read_but_not_of_a_locked_folder_or_drive(nas, boss):
    import json

    from onenas import db
    nas.file("Media/usb/passport.txt")
    with db.connect() as c:
        db.set_state(c, "scan_unread", json.dumps({"n": 6, "some": {p: "Input/output error" for p in ("", "Copies/Recipes", "Recipes/Old", "Shared/Broken")}}))
        db.set_state(c, "locked_roads", json.dumps(["Media/usb"]))           # another way to a drive that's locked
    _lock("Recipes", "Scan", "Drives", "Input", "Main", "Files")
    told = lambda who: [e["path"] for e in who.get("/api/stats").json()["errors"]]
    assert told(boss) == ["The main folder", "Shared/Broken", "2 more folders or files"]
    assert told(nas.api) == ["The main folder", "Copies/Recipes", "Shared/Broken", "2 more folders or files", "Media/usb"]


def test_an_admin_is_told_how_the_copy_off_site_went(nas, boss):
    import json

    from onenas import db
    nas.api.put("/api/settings", json={"files_offsite": ["Shared", "Recipes"]})
    went = {"state": "done", "message": "Copied 1 folder", "at": "2026-12-26T03:00:00+00:00", "folders": ["Shared"]}
    ended = [{"folder": f, "night": "current", "to": f"_restored/2026-12-26/{f}", "at": "2026-12-26T03:00:00+00:00", "ok": True} for f in ("Shared", "Recipes")]
    with db.connect() as c:
        db.set_state(c, "files_offsite_status", json.dumps(went))
        db.set_state(c, "files_offsite_put_backs", json.dumps({"going": [], "last": ended[0], "ended": ended}))
    _lock("Recipes", "Done", "Current", "Missing", "Status")
    told = boss.get("/api/offsite/files").json()
    assert told["status"] == {**went, "restored": ended[0]} and told["put_back"] == ended[:1]
    assert told["folders"] == told["missing"] == ["Shared"]
    for status, back, restored in ((went, ended[::-1], {"restored": ended[0]}), (went, ended[1:], {}), (None, ended[1:], None)):        # Recipes last, or alone
        with db.connect() as c:
            db.set_state(c, "files_offsite_status", json.dumps(status))
            db.set_state(c, "files_offsite_put_backs", json.dumps({"going": [], "last": back[0], "ended": back}))
        told = boss.get("/api/offsite/files").json()
        assert told["status"] == (None if restored is None else {**went, **restored}) and told["put_back"] == [b for b in back if b["folder"] == "Shared"]
        assert nas.api.get("/api/offsite/files").json()["status"]["restored"] == back[0]


def test_the_top_of_the_diagnostics_is_the_same_whether_something_is_locked_or_not(nas, boss):
    """It says that locked folders aren't named in it. An Admin's had that line for as long as there were none."""
    top = lambda who: [line.split(", ")[0] for line in who.get("/api/diagnostics").text.split("\n")[:2]]
    as_it_was = top(boss)
    _lock("Recipes", "OneNAS", "Keys")
    assert top(boss) == as_it_was == top(nas.api) and as_it_was[1].startswith("No file contents")


# ---------------------------------------------------------------- two-step sign-in
def _code(secret, ahead=0):
    from onenas import twofa
    return twofa.code_at(secret, int(time.time() // twofa.STEP) + ahead)


def _wrong_code(secret):
    """A 6-digit code that is not valid in the current window (a fixed one like "000000" is the
    real code about 3 times in a million, which flaked CI); the first number that isn't live."""
    from onenas import twofa
    t = int(time.time() // twofa.STEP)
    live = {twofa.code_at(secret, t + d) for d in range(-twofa.WINDOW, twofa.WINDOW + 1)}
    return next(f"{n:06d}" for n in range(len(live) + 1) if f"{n:06d}" not in live)


def _on(nas):
    assert nas.admin.post("/api/me/2fa/start", json={"password": OWN}).status_code == 403
    secret = nas.admin.post("/api/me/2fa/start", json={"password": PW}).json()["secret"]
    assert nas.admin.post("/api/me/2fa/confirm", json={"code": _wrong_code(secret)}).status_code == 400
    assert nas.signin("Boss").get("/api/me").status_code == 200              # not before it's confirmed
    r = nas.admin.post("/api/me/2fa/confirm", json={"code": _code(secret, -1)})
    assert r.status_code == 200, r.text
    return secret, r.json()["recovery_codes"]


def test_two_steps_for_an_admin(nas):
    from onenas import config, db
    secret, codes = _on(nas)
    assert not config.AUTH["totp"]                       # the owner's is another
    asks = nas.signin("Boss")
    assert asks.status_code == 401 and asks.json()["needs_code"]
    assert nas.signin("Boss", code="123").status_code == 401
    code = _code(secret)                                                     # the same one twice, also when its 30 seconds are over
    assert nas.signin("Boss", code=code).get("/api/me").status_code == 200
    assert nas.signin("Boss", code=code).status_code == 401                  # once
    assert nas.signin("Boss", code=codes[0]).get("/api/me").status_code == 200
    assert nas.signin("Boss", code=codes[0]).status_code == 401
    assert nas.signin("Kim").get("/api/me").status_code == 200
    with db.connect() as c:                              # an account's code says nothing about the owner's
        assert not db.get_state(c, "totp_last_step")
    assert nas.api.put(f"/api/accounts/{nas.boss}", json={"level": "editor"}).status_code == 200
    assert nas.signin("Boss").status_code == 401         # still asked for
    assert nas.api.put(f"/api/accounts/{nas.boss}", json={"twofa": False}).json()["twofa"] is False
    assert nas.signin("Boss").get("/api/me").status_code == 200
    assert secret not in nas.api.get("/api/accounts").text


def test_new_codes_and_off_again(nas):
    secret, codes = _on(nas)
    assert nas.admin.post("/api/me/2fa/recovery", json={"password": "wrong"}).status_code == 403
    new = nas.admin.post("/api/me/2fa/recovery", json={"password": PW}).json()["recovery_codes"]
    assert nas.signin("Boss", code=codes[0]).status_code == 401 and nas.signin("Boss", code=new[0]).get("/api/me").status_code == 200
    assert nas.admin.post("/api/me/2fa/disable", json={"password": "wrong"}).status_code == 403
    assert nas.admin.post("/api/me/2fa/disable", json={"password": PW}).status_code == 200
    assert nas.signin("Boss").get("/api/me").status_code == 200


def test_the_owner_has_the_same_two_steps_by_either_address(nas):
    from onenas import config
    secret = nas.api.post("/api/me/2fa/start", json={"password": OWN}).json()["secret"]
    assert nas.api.post("/api/me/2fa/confirm", json={"code": _code(secret)}).status_code == 200
    assert config.AUTH["totp"] == secret and nas.api.get("/api/security").json()["twofa"]
    assert nas.api.post("/api/me/2fa/disable", json={"password": OWN}).status_code == 200 and not config.AUTH["totp"]


def test_only_admins_turn_it_on(nas):
    assert nas.signin("Kim").post("/api/me/2fa/start", json={"password": PW}).status_code == 403
