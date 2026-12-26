"""What an account is: its level, switches, folders and end date, and what an older OneNAS makes of them."""
from datetime import date, timedelta

import pytest
from conftest import client, reset_db

PW = "Probe-Horse-77-Long"
ALL = ["add", "organize", "delete", "share", "ask", "addons"]


@pytest.mark.parametrize("level, on, folders, ends, off, want", [
    ("editor", ALL, [], None, False, ("editor", False)),
    ("admin", ALL, [], None, False, ("editor", False)),
    ("editor", ["add", "organize", "share", "ask", "addons"], [], None, False, ("viewer", False)),
    ("viewer", ["ask", "addons"], [], None, False, ("viewer", False)),
    ("viewer", ["ask"], [], None, False, ("viewer", True)),                  # there it would open add-on pages
    ("viewer", ["addons"], [], None, False, ("viewer", True)),               # and there it would have Ask
    ("contributor", ["add", "ask"], [], None, False, ("viewer", True)),
    ("viewer", ["ask"], ["Shared"], None, False, ("viewer", False)),         # limited to folders it only looks, there
    ("viewer", [], ["Shared"], None, False, ("viewer", False)),
    ("editor", ALL, [], date(2099, 1, 1), False, ("editor", True)),          # nothing would end it there
    ("editor", ALL, [], None, True, ("editor", True)),
])
def test_what_an_older_onenas_sees(level, on, folders, ends, off, want):
    from onenas import rights
    assert rights.legacy(level, on, folders, ends, off) == want


@pytest.fixture
def cl():
    reset_db()
    return client(())


def _make(name, role="viewer", folders=(), **more):
    """An account as the version before this made it, or with this one's columns too."""
    from onenas import auth, db
    cols = {"name": name, "role": role, "folders": list(folders), "pw_hash": auth.hash_password(PW), **more}
    with db.connect() as c:
        return c.execute(f"INSERT INTO users ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id", list(cols.values())).fetchone()["id"]


def _row(uid):
    from onenas import db
    with db.connect() as c:
        return c.execute("SELECT * FROM users WHERE id = %s", (uid,)).fetchone()


def _set(uid, **cols):
    from onenas import db
    with db.connect() as c:
        c.execute(f"UPDATE users SET {', '.join(k + ' = %s' for k in cols)} WHERE id = %s", (*cols.values(), uid))


def _reconcile():
    from onenas import accounts, db
    with db.connect() as c:
        accounts.reconcile(c)


def test_accounts_from_before_keep_what_they_could_do(cl):
    ed, vi, lim, lied = _make("Ed", "editor"), _make("Vi"), _make("Lim", "viewer", ["Shared"]), _make("Lied", "editor", ["Shared"])
    off = _make("Off", "editor", disabled=True)
    _reconcile()
    got = {u: (_row(u)["level"], sorted(_row(u)["rights"]), _row(u)["role"], _row(u)["disabled"], _row(u)["turned_off"]) for u in (ed, vi, lim, lied, off)}
    assert got == {ed: ("editor", sorted(ALL), "editor", False, False), vi: ("viewer", ["addons", "ask"], "viewer", False, False),
                   lim: ("viewer", [], "viewer", False, False), lied: ("viewer", [], "viewer", False, False),
                   off: ("editor", sorted(ALL), "editor", True, True)}
    before = [_row(u) for u in got]
    _reconcile()
    assert [_row(u) for u in got] == before


def test_what_was_changed_on_an_older_onenas_counts(cl):
    from onenas import rights
    def made(name, level, on, ends=None):
        role, disabled = rights.legacy(level, on, [], ends, False)
        return _make(name, role, level=level, rights=on, ends_on=ends, disabled=disabled)
    demoted, turned_off, contributor, back_on, admin = (made("Demoted", "editor", ALL), made("Turned", "editor", ALL), made("Contributor", "contributor", ["add", "ask"]),
                                                        made("Back", "contributor", ["add", "ask"]), made("Boss", "admin", ALL))
    _set(demoted, role="viewer")
    _set(turned_off, disabled=True)
    _set(back_on, disabled=False)
    _set(admin, folders=["Shared"])
    _reconcile()
    assert (_row(demoted)["level"], sorted(_row(demoted)["rights"])) == ("viewer", ["addons", "ask"])
    assert _row(turned_off)["turned_off"] and _row(turned_off)["level"] == "editor"
    r = _row(contributor)                                    # nobody touched it: it was only turned off for the older one
    assert not r["turned_off"] and r["rights"] == ["add", "ask"] and r["disabled"]
    r = _row(back_on)                                        # on again there, and it has no more than it was given
    assert not r["turned_off"] and r["rights"] == ["add", "ask"] and r["disabled"]
    assert _row(admin)["level"] == "editor" and _row(admin)["folders"] == ["Shared"]     # kept to a folder there: no Admin any more


def _knocks(cl, uid, name):
    """What each way in says for this account: password, session, phone, link, passkey."""
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    return t.post("/api/login", json={"name": name, "password": PW}).status_code


def test_an_account_stops_after_its_last_day(cl, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from onenas import accounts, api, auth, config, db
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    (tmp_path / "Users/Guest").mkdir(parents=True)
    (tmp_path / "a.txt").write_text("hello")
    today = date.today()
    uid = _make("Guest", "editor", level="editor", rights=ALL, ends_on=today, disabled=True)
    guest = TestClient(api.app)
    assert guest.post("/api/login", json={"name": "Guest", "password": PW}).status_code == 200          # its last day counts
    with db.connect() as c:
        c.execute("INSERT INTO items (path, name, ext, size, status) VALUES ('a.txt', 'a.txt', '.txt', 5, 'done')")
        c.execute("INSERT INTO shares (token, path, is_dir, created_by, expires_at) VALUES (%s, 'a.txt', false, 'Guest', now() + interval '9 days')", ("t" * 32,))
        c.execute("INSERT INTO passkeys (user_id, cred_id, public_key, rp_id) VALUES (%s, 'abc', 'abc', 'localhost')", (uid,))
        assert accounts.by_key(c, f"user:{uid}") and accounts.has_accounts(c)
    key = guest.post("/api/phone", json={"name": "Phone", "folder": "Users/Guest"}).json()
    token = next(v for k, v in key.items() if k in ("token", "key"))
    phone = lambda: TestClient(api.app).post("/api/send", params={"name": "x.txt"}, headers={"Authorization": f"Bearer {token}"}, content=b"x").status_code
    assert guest.get("/api/me").status_code == 200 and TestClient(api.app).get("/s/" + "t" * 32).status_code == 200 and phone() == 200
    _set(uid, ends_on=today - timedelta(days=1))
    assert guest.get("/api/me").status_code == 401
    assert TestClient(api.app).get("/s/" + "t" * 32).status_code == 404
    assert phone() in (401, 403)
    assert _knocks(cl, uid, "Guest") == 401
    with db.connect() as c:
        assert accounts.by_key(c, f"user:{uid}") is None and not accounts.has_accounts(c)
        assert not [u for u in cl.get("/api/shared").json()["users"] if u["name"] == "Guest"]
        assert c.execute(f"SELECT count(*) AS n FROM users WHERE {accounts.live_sql()}").fetchone()["n"] == 0


def test_the_signed_in_account_says_what_it_may(cl):
    from onenas import accounts, db
    uid = _make("Con", "viewer", level="contributor", rights=["add", "ask"], disabled=True)
    old = _make("Old", "editor")                             # not looked at yet since the update
    boss = _make("Boss", "editor", level="admin", rights=ALL)
    with db.connect() as c:
        con, ed, ad = (accounts.by_key(c, f"user:{i}") for i in (uid, old, boss))
    assert (con["role"], con["level"], con["rights"]) == ("viewer", "contributor", frozenset({"add", "ask"}))
    assert (ed["role"], ed["level"], ed["rights"]) == ("editor", "editor", frozenset(ALL))
    assert (ad["role"], ad["level"], ad["rights"]) == ("admin", "admin", frozenset(ALL))
    assert accounts.OWNER["rights"] == frozenset(ALL)


# ---------------------------------------------------------------- making and changing them
def _new(cl, name="Kim", **body):
    return cl.post("/api/accounts", json={"name": name, "password": PW, **body})


def test_making_an_account_with_a_level(cl):
    r = _new(cl, level="contributor", everything=True, display="Kim Lee").json()
    assert (r["level"], r["rights"], r["display"], r["disabled"], r["role"], r["folders"]) == ("contributor", ["add", "ask"], "Kim Lee", False, "viewer", [])
    assert _row(r["id"])["disabled"] is True                 # for an older OneNAS
    assert cl.get("/api/accounts").json()[0]["disabled"] is False
    r = _new(cl, "Lou", level="viewer", rights=["share", "ask"], everything=True, ends_on="2099-01-31").json()
    assert (r["rights"], r["ends_on"], r["ended"]) == (["share", "ask"], "2099-01-31", False)


def test_what_it_may_see_has_to_be_said(cl):
    assert _new(cl, level="viewer").status_code == 400
    assert _new(cl, level="viewer", folders=[]).status_code == 400


@pytest.mark.parametrize("body", [{"level": "boss"}, {"rights": ["fly"]}, {"rights": "add"}, {"ends_on": "soon"}, {"display": "x" * 100}, {"level": "admin", "folders": ["Shared"]}])
def test_what_makes_no_sense_is_refused(cl, body):
    uid = _new(cl, level="viewer", everything=True).json()["id"]
    before = _row(uid)
    assert cl.put(f"/api/accounts/{uid}", json=body).status_code == 400
    assert _row(uid) == before


def test_an_older_app_still_works(cl):
    from fastapi.testclient import TestClient
    from onenas import api
    r = _new(cl, role="editor", folders=[]).json()
    assert (r["level"], r["rights"]) == ("editor", ALL)
    uid = _new(cl, "Con", level="contributor", everything=True).json()["id"]
    con = TestClient(api.app)
    assert con.post("/api/login", json={"name": "Con", "password": PW}).status_code == 200
    r = cl.put(f"/api/accounts/{uid}", json={"name": "Connie", "role": "viewer", "folders": []}).json()       # the role it was given
    assert (r["name"], r["level"], r["rights"]) == ("Connie", "contributor", ["add", "ask"])
    assert con.get("/api/me").status_code == 200              # and it's still signed in
    r = cl.put(f"/api/accounts/{uid}", json={"name": "Connie", "role": "editor", "folders": []}).json()
    assert (r["level"], r["rights"]) == ("editor", ALL)
    assert con.get("/api/me").status_code == 401


def test_changing_one(cl):
    uid = _new(cl, level="editor", everything=True).json()["id"]
    r = cl.put(f"/api/accounts/{uid}", json={"rights": ["ask", "add", "organize"]}).json()
    assert (r["level"], r["rights"], r["role"]) == ("editor", ["add", "organize", "ask"], "viewer")
    r = cl.put(f"/api/accounts/{uid}", json={"level": "viewer"}).json()
    assert (r["level"], r["rights"]) == ("viewer", ["ask"])
    r = cl.put(f"/api/accounts/{uid}", json={"level": "admin"}).json()
    assert (r["level"], r["rights"], r["role"]) == ("admin", ALL, "editor")
    assert cl.put(f"/api/accounts/{uid}", json={"role": "viewer"}).status_code == 400         # an older app takes it for an editor
    r = cl.put(f"/api/accounts/{uid}", json={"disabled": True}).json()
    assert r["disabled"] is True and _row(uid)["disabled"] is True
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    r = cl.put(f"/api/accounts/{uid}", json={"disabled": False, "ends_on": yesterday}).json()
    assert (r["disabled"], r["ended"]) == (False, True)
    r = cl.put(f"/api/accounts/{uid}", json={"ends_on": None}).json()
    assert (r["ends_on"], r["ended"], _row(uid)["disabled"]) == (None, False, False)
