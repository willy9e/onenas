"""Sign-in: a password is required, the rules for a good one, sessions, sign-in limits, and
attempts to get around it (SQL in the password, a faked Host header, requests from other sites)."""
import hashlib

import pytest
from conftest import TEST_PASSWORD, reset_db

GOOD = "Correct-Horse-42-Battery"
INJECTIONS = [
    "'; DROP TABLE settings; --Aa1",
    "' OR '1'='1' --  Xy9!",
    "\" OR 1=1; DELETE FROM sessions; --Q7",
    "$(rm -rf /data)`id`;|Zz9",
    "%s %s %(x)s {0} \\x00ok-Aa1",
    "Robert'); DROP TABLE items;--9",
]


@pytest.fixture()
def fresh():
    reset_db()
    from onenas import auth, config, db
    db.init()
    auth.reset_limits()
    config.AUTH["hash"] = None
    config.SETUP_DONE = False
    config.invalidate()
    with db.connect() as c:
        config.refresh(c, max_age=0)
    yield
    auth.reset_limits()


def _tc(**kw):
    from fastapi.testclient import TestClient
    from onenas import api
    return TestClient(api.app, **kw)


def _tables():
    from onenas import db
    with db.connect() as c:
        return {r["tablename"] for r in c.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'")}


def test_new_install_is_locked_until_a_password_is_created(fresh):
    cl = _tc()
    assert cl.get("/api/auth/state").json()["needs_password"] is True
    for path in ("/api/stats", "/api/settings", "/api/search", "/api/updates", "/api/config"):
        r = cl.get(path)
        assert r.status_code == 401 and r.json()["needs_password"] is True, path
    assert cl.put("/api/settings", json={"update_repo": "evil/repo"}).status_code == 401
    assert cl.post("/api/setup/complete").status_code == 401
    assert cl.get("/", follow_redirects=False).headers["location"] == "/login"
    assert cl.get("/login").status_code == 200
    assert cl.get("/static/app.css").status_code == 200

    r = cl.post("/api/setup/password", json={"password": GOOD, "confirm": GOOD})
    assert r.status_code == 200
    ck = r.headers["set-cookie"].lower()
    assert "httponly" in ck and "samesite=strict" in ck and "path=/" in ck
    assert cl.get("/api/stats").status_code == 200                 # signed in right away
    assert cl.get("/api/auth/state").json() == {"needs_password": False, "signed_in": True, "min_length": 12, "accounts": False, "passkeys": False, "named": False}

    # The first password wins: nobody can set another one through setup
    other = _tc()
    assert other.post("/api/setup/password", json={"password": "Someone-Elses-99-Pass"}).status_code == 401
    assert cl.post("/api/setup/password", json={"password": "Someone-Elses-99-Pass"}).status_code == 409
    assert other.post("/api/login", json={"password": GOOD}).status_code == 200


@pytest.mark.parametrize("pw,why", [
    ("", "12"), ("short1A!", "12"), ("x" * 129, "128"),
    ("Password12345!", "common"), ("Sunshine2024!!", "common"), ("MyOneNAS-2024!", "common"),
    ("aaaaaaaaaaaaaa", "different"), ("abcdefghijklmn", "run"), ("12345678901234", "run"),
    ("lowercaseonly1", "Mix"), ("Tab\there-Pass99", "control"),
])
def test_weak_passwords_are_refused(fresh, pw, why):
    r = _tc().post("/api/setup/password", json={"password": pw})
    assert r.status_code == 400 and why.lower() in r.json()["detail"].lower(), (pw, r.json())


@pytest.mark.parametrize("pw", ["correct horse battery staple", "Tr0ub4dor&3xample", "Blue-Kettle-Rain-7"])
def test_good_passwords_are_accepted(fresh, pw):
    from onenas import auth
    auth.check_strength(pw)


def test_mismatched_confirm_and_non_text_passwords(fresh):
    cl = _tc()
    assert cl.post("/api/setup/password", json={"password": GOOD, "confirm": GOOD + "x"}).status_code == 400
    for bad in (None, 123456789012345, ["a"] * 20, {"$ne": ""}):
        assert cl.post("/api/setup/password", json={"password": bad}).status_code == 400
    assert _tc().get("/api/auth/state").json()["needs_password"] is True


@pytest.mark.parametrize("pw", INJECTIONS)
def test_sql_and_shell_in_passwords_are_just_text(fresh, pw):
    """Odd characters only ever reach scrypt: they work as a password and change nothing else."""
    before = _tables()
    cl = _tc()
    assert cl.post("/api/setup/password", json={"password": pw}).status_code == 200
    assert _tables() == before
    from onenas import config, db
    stored = config.AUTH["hash"]
    assert stored.startswith("scrypt$") and pw not in stored
    with db.connect() as c:
        raw = str(c.execute("SELECT value FROM settings WHERE key='password_hash'").fetchone()["value"])
        assert pw not in raw
        for t in c.execute("SELECT token_hash FROM sessions").fetchall():
            assert len(t["token_hash"]) == 64        # only hashes of session tokens are kept
    anon = _tc()
    for guess in INJECTIONS + ["' OR ''='", "admin'--", "%", "*"]:
        if guess != pw:
            assert anon.post("/api/login", json={"password": guess}).status_code in (401, 429)
    from onenas import auth
    auth.reset_limits()
    assert anon.post("/api/login", json={"password": pw}).status_code == 200
    assert _tables() == before


def test_wrong_passwords_lock_out_for_a_while(fresh):
    from onenas import auth
    _tc().post("/api/setup/password", json={"password": GOOD})
    cl = _tc()
    for _ in range(auth.FAIL_LIMIT):
        assert cl.post("/api/login", json={"password": "nope"}).status_code == 401
    r = cl.post("/api/login", json={"password": GOOD})            # even the right one, for now
    assert r.status_code == 429 and "Try again" in r.json()["detail"]
    auth.reset_limits()
    assert cl.post("/api/login", json={"password": GOOD}).status_code == 200


def test_sign_out_ends_the_session_on_the_server(fresh):
    cl = _tc()
    cl.post("/api/setup/password", json={"password": GOOD})
    token = cl.cookies.get("onenas_session")
    assert cl.post("/api/logout").status_code == 200
    replay = _tc(cookies={"onenas_session": token})
    assert replay.get("/api/stats").status_code == 401              # a copied cookie is useless now
    assert _tc(cookies={"onenas_session": "forged"}).get("/api/stats").status_code == 401
    assert _tc(cookies={"onenas_session": "x" * 5000}).get("/api/stats").status_code == 401


def test_expired_sessions_dont_work(fresh):
    from onenas import db
    cl = _tc()
    cl.post("/api/setup/password", json={"password": GOOD})
    with db.connect() as c:
        c.execute("UPDATE sessions SET expires_at = now() - interval '1 minute'")
    assert cl.get("/api/stats").status_code == 401


def test_changing_the_password_needs_the_current_one(fresh):
    cl = _tc()
    cl.post("/api/setup/password", json={"password": GOOD})
    other = _tc()
    other.post("/api/login", json={"password": GOOD})
    assert cl.post("/api/settings/password", json={"password": "Brand-New-Pass-55"}).status_code == 403
    assert cl.post("/api/settings/password", json={"current_password": "wrong", "password": "Brand-New-Pass-55"}).status_code == 403
    assert cl.post("/api/settings/password", json={"remove": True}).status_code == 403
    assert cl.post("/api/settings/password", json={"current_password": GOOD, "password": "weak"}).status_code == 400
    r = cl.post("/api/settings/password", json={"current_password": GOOD, "password": "Brand-New-Pass-55"})
    assert r.status_code == 200 and cl.get("/api/stats").status_code == 200
    assert other.get("/api/stats").status_code == 401               # every other browser is signed out
    assert _tc().post("/api/login", json={"password": GOOD}).status_code == 401


def test_faked_host_header_cant_skip_sign_in(fresh):
    """Starlette rebuilds request.url from the Host header; sign-in must look at the real path."""
    _tc().post("/api/setup/password", json={"password": GOOD})
    anon = _tc()
    for host in ("testserver/static", "testserver/static/", "x/login", "x/api/health", "x/calendar/", "x/api/ha/"):
        r = anon.get("/api/settings", headers={"host": host})
        assert r.status_code == 401, host


def test_requests_from_other_websites_are_blocked(fresh):
    cl = _tc()
    cl.post("/api/setup/password", json={"password": GOOD})
    evil = {"origin": "http://evil.example", "sec-fetch-site": "cross-site"}
    assert cl.post("/api/scan", headers=evil).status_code == 403
    assert cl.post("/api/scan", headers={"sec-fetch-site": "same-site"}).status_code == 403   # another app on the NAS
    assert cl.post("/api/scan", headers={"origin": "null"}).status_code == 403
    assert cl.post("/api/scan", headers={"origin": "http://192.168.1.99:3000"}).status_code == 403
    assert cl.post("/api/login", headers=evil, json={"password": GOOD}).status_code == 403
    assert cl.post("/api/scan", headers={"origin": "http://testserver", "sec-fetch-site": "same-origin"}).status_code == 200
    assert cl.post("/api/scan").status_code == 200                  # scripts and tests send no Origin
    assert cl.get("/api/stats", headers=evil).status_code == 200    # reading isn't a change (and isn't readable cross-site)


def test_first_password_only_at_a_local_address(fresh):
    """A web page can't create the password through a DNS trick (rebinding) before you do."""
    for host in ("attacker.example.com", "nas.evil.io:8484"):
        r = _tc().post("/api/setup/password", headers={"host": host}, json={"password": GOOD})
        assert r.status_code == 403, host
    from onenas import setup
    for host in ("192.168.1.10:8484", "[fe80::1]:8484", "nas", "nas.local:8484", "box.tail1234.ts.net", "localhost"):
        assert setup.local_host(host), host
    assert _tc().post("/api/setup/password", headers={"host": "192.168.1.10:8484"}, json={"password": GOOD}).status_code == 200


def test_security_headers_on_every_page(fresh):
    cl = _tc()
    for path in ("/login", "/api/health", "/api/stats"):
        h = cl.get(path).headers
        assert h["x-frame-options"] == "DENY" and "frame-ancestors 'none'" in h["content-security-policy"]
        assert h["x-content-type-options"] == "nosniff"

    # files may be framed by OneNAS's own preview drawer, and by nothing else
    from onenas import config, db
    cl.post("/api/setup/password", json={"password": GOOD})
    import os
    os.makedirs(f"{config.DATA_ROOT}/Frame", exist_ok=True)
    open(f"{config.DATA_ROOT}/Frame/a.pdf", "wb").write(b"%PDF-1.4 x")
    with db.connect() as c:
        iid = c.execute("INSERT INTO items (path, name, ext, status) VALUES ('Frame/a.pdf','a.pdf','.pdf','done') RETURNING id").fetchone()["id"]
    h = cl.get(f"/api/file/{iid}").headers
    assert h["x-frame-options"] == "SAMEORIGIN" and h["content-security-policy"] == "frame-ancestors 'self'"
    assert h["content-disposition"].startswith("inline")
    assert cl.get("/api/stats").headers["x-frame-options"] == "DENY"


def test_old_password_hashes_still_work():
    from onenas import auth
    salt = bytes(16)
    old = "scrypt$" + salt.hex() + "$" + hashlib.scrypt(b"Old-Style-Pass-1", salt=salt, n=2 ** 14, r=8, p=1).hex()
    assert auth.check_password("Old-Style-Pass-1", old) and not auth.check_password("wrong", old)
    assert not auth.check_password("x", "garbage") and not auth.check_password(None, old)
    assert not auth.check_password("a" * 5000, old)
    new = auth.hash_password(TEST_PASSWORD)
    assert new.startswith("scrypt$32768$") and auth.check_password(TEST_PASSWORD, new)
