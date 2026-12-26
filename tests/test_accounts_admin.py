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
    nas.api.put("/api/settings", json={"files_offsite": ["Zvault", "Shared"], "exclude_folders": ["Zvault/tmp"]})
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
