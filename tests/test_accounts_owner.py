"""The owner's own name, sign-in name and email; what an account is told of itself; and where it's signed in."""
import time

import pytest
from conftest import TEST_PASSWORD as OWN
from conftest import client, reset_db

PW = "Probe-Horse-77-Long"
MAY = ["add", "organize", "delete", "share", "ask", "addons"]


def _browser():
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    return TestClient(api.app)


@pytest.fixture
def new():
    """OneNAS before anybody has made a password. The settings have to be read again, or it goes by the last test's."""
    from onenas import config, db
    reset_db()
    db.init()
    with db.connect() as c:
        c.execute("DELETE FROM settings WHERE key IN ('password_hash', 'setup_done')")
        config.invalidate()
        config.refresh(c, max_age=0)
    t = _browser()
    t.base_url = "http://localhost"
    return t


@pytest.fixture
def owner():
    from onenas import config, db
    reset_db()
    db.init()
    with db.connect() as c:
        config.invalidate()
        config.refresh(c, max_age=0)
    return client()


def make(owner, name="Ann", level="editor", **more):
    r = owner.post("/api/accounts", json={"name": name, "password": PW, "level": level, "everything": True, **more})
    assert r.status_code == 200, r.text
    return r.json()


def signin(name="", pw=PW, **more):
    t = _browser()
    r = t.post("/api/login", json={"name": name, "password": pw, **more})
    return t if r.status_code == 200 else r


# ---------------------------------------------------------------- the first page of a new install
def test_name_and_password_are_made_together(new):
    r = new.post("/api/setup/password", json={"password": OWN, "confirm": OWN, "name": " Maria  Silva ", "login": "maria", "email": "maria@example.com"})
    assert r.status_code == 200, r.text
    me = new.get("/api/me").json()
    assert (me["name"], me["login"], me["email"], me["needs_profile"]) == ("Maria Silva", "maria", "maria@example.com", False)
    assert (me["role"], me["level"], me["owner"], me["admin"]) == ("owner", "owner", True, True) and sorted(me["rights"]) == sorted(MAY)
    assert new.get("/api/config").json()["me"] == me


@pytest.mark.parametrize("wrong", [{"name": ""}, {"login": ""}, {"login": "a/b"}, {"login": "x" * 41}, {"name": "x" * 61}, {"email": "maria"}, {"password": "short", "confirm": "short"}])
def test_or_neither_is(new, wrong):
    from onenas import auth, db
    r = new.post("/api/setup/password", json={"password": OWN, "confirm": OWN, "name": "Maria", "login": "maria", "email": "", **wrong})
    assert r.status_code == 400 and not auth.has_password()
    with db.connect() as c:
        assert not c.execute("SELECT 1 FROM state WHERE key LIKE 'owner!_%' ESCAPE '!' AND value <> ''").fetchone()


def test_an_older_app_makes_the_password_alone(new):
    assert new.post("/api/setup/password", json={"password": OWN, "confirm": OWN}).status_code == 200
    me = new.get("/api/me").json()
    assert me["needs_profile"] is True and me["name"] == "Owner" and me["login"] == ""
    assert new.put("/api/me", json={"name": "Maria", "login": "maria"}).json()["needs_profile"] is False


# ---------------------------------------------------------------- signing in
def test_every_way_the_owner_signs_in(owner):
    from onenas import config, twofa
    assert owner.put("/api/me", json={"name": "Maria", "login": "Maria", "email": ""}).status_code == 200
    for name in ("Maria", "maria", " MARIA ", "owner", "Owner", ""):
        assert signin(name, OWN).get("/api/me").json()["owner"], name
    assert signin("maria", PW).status_code == 401 and signin("mario", OWN).status_code == 401
    assert signin("maria", PW).json()["detail"] == signin("mario", OWN).json()["detail"]       # it doesn't tell which names there are
    secret = owner.post("/api/security/2fa/start", json={"password": OWN}).json()["secret"]
    code = lambda ahead: twofa.code_at(secret, int(time.time() // twofa.STEP) + ahead)
    assert owner.post("/api/security/2fa/confirm", json={"code": code(-1)}).status_code == 200
    asks = signin("maria", OWN)
    assert asks.status_code == 401 and asks.json()["needs_code"]
    assert signin("maria", OWN, code=code(0)).get("/api/me").json()["owner"] and config.AUTH["totp"]


def test_one_name_is_one_persons(owner):
    ann = make(owner, "Ann")
    r = owner.put("/api/me", json={"name": "Maria", "login": "ann"})
    assert r.status_code == 409 and owner.get("/api/me").json()["needs_profile"]
    owner.put("/api/me", json={"name": "Maria", "login": "maria"})
    for sent in (lambda: owner.post("/api/accounts", json={"name": "MARIA", "password": PW, "level": "viewer", "everything": True}),
                 lambda: owner.put(f"/api/accounts/{ann['id']}", json={"name": "Maria"})):
        assert sent().status_code == 409
    assert owner.put("/api/me", json={"name": "Maria S", "login": "maria"}).status_code == 200


def test_a_clash_from_a_backup_leaves_both_a_way_in(owner):
    from onenas import db
    make(owner, "Ann")
    with db.connect() as c:
        db.set_state(c, "owner_name", "Anna")
        db.set_state(c, "owner_login", "ann")
    assert signin("ann", PW).get("/api/me").json()["owner"] is False
    assert signin("ann", OWN).status_code == 401
    assert signin("", OWN).get("/api/me").json()["owner"] and signin("owner", OWN).get("/api/me").json()["owner"]


# ---------------------------------------------------------------- one's own details
def test_saving_them_leaves_everything_else(owner):
    from onenas import config, db, reset
    other = signin("", OWN)
    with db.connect() as c:
        c.execute("INSERT INTO passkeys (user_id, cred_id, public_key, sign_count, rp_id, name) VALUES (NULL, 'a', 'b', 0, 'x', 'Mine')")
        db.set_state(c, "reset_email", "old@example.com")
        was = dict(config.AUTH)
    assert owner.put("/api/me", json={"name": "Maria", "login": "maria", "email": "new@example.com"}).status_code == 200
    assert other.get("/api/me").json()["name"] == "Maria" and dict(config.AUTH) == was
    with db.connect() as c:
        assert c.execute("SELECT count(*) AS n FROM passkeys").fetchone()["n"] == 1
        assert reset.recovery_email(c) == "old@example.com"             # not until it's confirmed there


def test_a_change_of_one_thing_keeps_the_others(owner):
    owner.put("/api/me", json={"name": "Maria", "login": "maria", "email": "m@example.com"})
    me = owner.put("/api/me", json={"name": "Mia"}).json()
    assert (me["name"], me["login"], me["email"]) == ("Mia", "maria", "m@example.com")
    assert owner.put("/api/me", json={"login": ""}).status_code == 400 and owner.put("/api/me", json={"email": ""}).json()["email"] == ""


def test_others_change_the_name_thats_shown(owner):
    ann = make(owner, "Ann", "viewer")
    t = signin("Ann")
    me = t.get("/api/me").json()
    assert (me["name"], me["login"], me["level"], me["rights"], me["admin"], me["needs_profile"], me["email"]) == ("Ann", "Ann", "viewer", ["ask"], False, False, "")
    assert t.put("/api/me", json={"name": "Ann Lee"}).json()["name"] == "Ann Lee"
    assert t.put("/api/me", json={"login": "Boss"}).status_code == 403
    [row] = owner.get("/api/accounts").json()
    assert (row["id"], row["name"], row["display"]) == (ann["id"], "Ann", "Ann Lee")
    assert signin("Ann").get("/api/me").json()["login"] == "Ann"


def test_an_admin_is_one_older_apps_know(owner):
    make(owner, "Boss", "admin")
    me = signin("Boss").get("/api/me").json()
    assert (me["role"], me["owner"], me["admin"], me["level"], me["twofa"]) == ("editor", False, True, "admin", False)


# ---------------------------------------------------------------- where one is signed in
def test_your_own_sign_ins(owner):
    make(owner, "Ann")
    a, b, c_ = signin("Ann"), signin("Ann"), signin("Ann")
    mine = a.get("/api/me/sessions").json()
    assert len(mine) == 3 and sum(s["current"] for s in mine) == 1
    theirs = owner.get("/api/me/sessions").json()
    assert not {s["id"] for s in mine} & {s["id"] for s in theirs}
    here = next(s["id"] for s in mine if s["current"])
    assert a.post(f"/api/me/sessions/{theirs[0]['id']}/end").json()["ended"] == 0 and owner.get("/api/me").status_code == 200
    assert a.post(f"/api/me/sessions/{here}/end").json()["ended"] == 0
    other = next(s["id"] for s in b.get("/api/me/sessions").json() if s["current"])
    assert a.post(f"/api/me/sessions/{other}/end").json()["ended"] == 1 and b.get("/api/me").status_code == 401
    assert a.post("/api/me/sessions/others/end").json()["ended"] == 1 and c_.get("/api/me").status_code == 401
    assert a.get("/api/me").status_code == owner.get("/api/me").status_code == 200


def test_signing_somebody_out(owner):
    ann, boss = make(owner, "Ann"), make(owner, "Boss", "admin")
    t, b = signin("Ann"), signin("Boss")
    assert len(b.get(f"/api/accounts/{ann['id']}/sessions").json()) == 1
    assert b.get(f"/api/accounts/{boss['id']}/sessions").status_code == b.post(f"/api/accounts/{boss['id']}/signout").status_code == 403
    assert b.post(f"/api/accounts/{ann['id']}/signout").json()["ended"] == 1 and t.get("/api/me").status_code == 401
    assert signin("Ann").get("/api/me").status_code == 200
    assert owner.post(f"/api/accounts/{boss['id']}/signout").json()["ended"] == 1 and b.get("/api/me").status_code == 401
    assert owner.get("/api/accounts/999/sessions").status_code == 404


# ---------------------------------------------------------------- accounts, from this version's page and an older app
def test_what_a_new_account_may_see_has_to_be_said(owner):
    new = {"name": "Ann", "password": PW, "level": "viewer"}
    assert owner.post("/api/accounts", json=new).status_code == 400
    assert owner.post("/api/accounts", json={**new, "everything": True}).json()["folders"] == []


def test_an_older_apps_form(owner):
    r = owner.post("/api/accounts", json={"name": "Old", "password": PW, "role": "editor", "folders": []}).json()
    assert (r["level"], sorted(r["rights"])) == ("editor", sorted(MAY))
    r = owner.put(f"/api/accounts/{r['id']}", json={"level": "contributor", "rights": ["add"]}).json()
    again = owner.put(f"/api/accounts/{r['id']}", json={"name": "Old", "role": r["role"], "folders": []}).json()
    assert (again["level"], again["rights"]) == ("contributor", ["add"])
    # its viewers have what they had there
    seer = owner.post("/api/accounts", json={"name": "Seer", "password": PW, "role": "viewer", "folders": []}).json()
    assert (seer["level"], sorted(seer["rights"])) == ("viewer", ["addons", "ask"])
    # it says of one that's kept to some folders that it can only look
    lim = owner.post("/api/accounts", json={"name": "Lim", "password": PW, "role": "editor", "folders": ["Docs"]}).json()
    assert (lim["level"], lim["rights"]) == ("viewer", [])
    kept = owner.put(f"/api/accounts/{r['id']}", json={"name": "Old", "role": again["role"], "folders": ["Docs"]}).json()
    assert (kept["level"], kept["rights"]) == ("viewer", [])
    # but one that was given more here keeps it, whatever else is changed there
    owner.put(f"/api/accounts/{lim['id']}", json={"level": "contributor", "rights": ["add"]})
    named = owner.put(f"/api/accounts/{lim['id']}", json={"name": "Limo", "role": "viewer", "folders": ["Docs", "Bills"]}).json()
    assert (named["level"], named["rights"]) == ("contributor", ["add"])
    boss = owner.post("/api/accounts", json={"name": "Boss", "password": PW, "level": "admin", "everything": True}).json()
    assert owner.put(f"/api/accounts/{boss['id']}", json={"name": "Boss", "role": boss["role"], "folders": ["Docs"]}).status_code == 400
    assert next(a["level"] for a in owner.get("/api/accounts").json() if a["name"] == "Boss") == "admin"


def test_what_was_shared_and_by_whom_has_the_persons_name(owner, monkeypatch, tmp_path):
    from onenas import config
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    (tmp_path / "Trip").mkdir()
    owner.put("/api/me", json={"name": "Maria", "login": "maria"})
    ann = make(owner, "Ann", display="Ann Lee", folders=["Other"])
    assert owner.post("/api/shared/folders", json={"path": "Trip", "users": [ann["id"]]}).status_code == 200
    assert signin("Ann").get("/api/shared").json()["folders"][0]["shared_by"] == "Maria"
    assert owner.get("/api/shared").json()["mine"][0]["user_name"] == "Ann Lee"


def test_your_account_is_a_round_button_at_the_top_and_home_greets_by_name():
    import re

    from conftest import ROOT
    src = lambda n: open(f"{ROOT}/app/web/src/{n}", encoding="utf-8").read()
    page = open(f"{ROOT}/app/onenas/static/index.html", encoding="utf-8").read()
    bar = page[page.index('class="top-actions"'):page.index('id="mergetabs"')]
    assert re.findall(r'id="(\w+)"', bar) == ["updPill", "themeBtn", "meBtn"]
    router, own = src("router.ts"), src("accounts-page.ts")
    menu = own[own.index("function meMenu()"):own.index("/** A box with a form in it.")]     # the one way to Settings, and to signing out on a phone
    assert 'runsIt() ? to("#/settings"' in menu and '"#/settings/accounts" : "#/me"' in menu and 'data-act="signOut"' in menu
    assert "footNameHTML" not in router + own and "sfme" not in own             # nor at the foot of the side menu as well
    foot = router[router.index("export async function renderSideFoot"):router.index("/** Where a menu item goes")]
    assert "S.cfg.me" not in foot
    hello = router[router.index("function renderHello"):router.index("/** Each page's")]
    assert "esc(" in hello and "needs_profile" in hello                         # a name is typed by people, and an owner may not have one yet
