"""Resetting a forgotten password with a code emailed to a confirmed recovery address."""
import base64
import json
import re
import time

import pytest
from conftest import reset_db

GOOD = "Correct-Horse-42-Battery"
NEW = "Lantern-Orchard-Velvet-58"


@pytest.fixture()
def env(monkeypatch):
    reset_db()
    from onenas import auth, config, db, mailer
    db.init(); auth.reset_limits()
    config.AUTH.update({"hash": None, "totp": None, "recovery": []})
    config.SETUP_DONE = False; config.invalidate()
    with db.connect() as c:
        config.refresh(c, max_age=0)
    sent = []
    monkeypatch.setattr(mailer, "send", lambda to, subject, body: sent.append({"to": to, "subject": subject, "body": body}))
    cl = _tc()
    cl.post("/api/setup/password", json={"password": GOOD})
    cl.put("/api/settings", json={"smtp_host": "smtp.example.com", "smtp_user": "nas@example.com", "smtp_password": "app-pass"})
    config.invalidate()
    with db.connect() as c:
        config.refresh(c, max_age=0)
    yield cl, sent
    auth.reset_limits()
    config.AUTH.update({"totp": None, "recovery": []})


def _tc(**kw):
    from fastapi.testclient import TestClient
    from onenas import api
    return TestClient(api.app, **kw)


def _code(mail):
    return re.search(r"(\d{4}) (\d{4})", mail["body"]).group(0).replace(" ", "")


def _confirm(cl, sent, addr="me@example.org"):
    assert cl.post("/api/reset/email", json={"email": addr, "password": GOOD}).status_code == 200
    assert cl.post("/api/reset/email/confirm", json={"code": _code(sent[-1])}).json()["email"] == addr


def test_reset_by_email(env):
    from onenas import auth, db
    cl, sent = env
    anon = _tc()
    # not set up: says the same as when it is, and sends nothing
    assert anon.post("/api/reset/request").json()["ok"] and sent == []
    # setting the address needs the password, and a code from that inbox
    assert cl.post("/api/reset/email", json={"email": "me@example.org", "password": "nope"}).status_code == 403
    assert cl.post("/api/reset/email", json={"email": "not an email", "password": GOOD}).status_code == 400
    auth.reset_limits()
    cl.post("/api/reset/email", json={"email": "me@example.org", "password": GOOD})
    assert sent[-1]["to"] == "me@example.org"
    assert cl.post("/api/reset/email/confirm", json={"code": "00000000"}).status_code == 400
    assert cl.post("/api/reset/email/confirm", json={"code": _code(sent[-1])}).status_code == 200
    assert cl.get("/api/reset/setup").json()["email"] == "me@example.org"
    assert _tc().get("/api/reset/setup").status_code == 401                   # signed out can't see it

    # forgot it
    r = anon.post("/api/reset/request").json()
    assert r["sent_to"] == "m•••@e•••.org" and sent[-1]["to"] == "me@example.org"
    code = _code(sent[-1])
    assert anon.post("/api/reset/request").status_code == 429                 # once a minute
    with db.connect() as c:
        stored = db.get_state(c, "reset_code")
    assert code not in stored                                                 # only a hash is kept
    assert anon.post("/api/reset/finish", json={"code": code, "password": "weak"}).status_code == 400
    assert anon.post("/api/reset/finish", json={"code": "12345678", "password": NEW}).status_code == 400
    old = _tc(cookies={"onenas_session": cl.cookies.get("onenas_session")})
    auth.reset_limits()
    r = anon.post("/api/reset/finish", json={"code": code[:4] + " " + code[4:], "password": NEW, "confirm": NEW})
    assert r.status_code == 200, r.text
    assert anon.get("/api/stats").status_code == 200   # signed in
    assert old.get("/api/stats").status_code == 401                            # everyone else signed out
    assert sent[-1]["subject"] == "Your OneNAS password was reset"
    auth.reset_limits()
    assert anon.post("/api/reset/finish", json={"code": code, "password": "Another-New-One-2028"}).status_code == 400   # used up
    assert _tc().post("/api/login", json={"password": GOOD}).status_code == 401
    auth.reset_limits()
    assert _tc().post("/api/login", json={"password": NEW}).status_code == 200
    acts = [a["detail"] for a in anon.get("/api/activity").json()["rows"]]
    assert any(a.startswith("Reset the password with an emailed code") for a in acts)


def test_codes_run_out_and_lock_out(env):
    from onenas import auth, db, reset
    cl, sent = env
    _confirm(cl, sent)
    anon = _tc()
    anon.post("/api/reset/request")
    code = _code(sent[-1])
    for _ in range(reset.MAX_TRIES):
        auth.reset_limits()
        anon.post("/api/reset/finish", json={"code": "11111111", "password": NEW})
    auth.reset_limits()
    assert anon.post("/api/reset/finish", json={"code": code, "password": NEW}).status_code == 400   # void after 5 wrong
    # and expiry
    with db.connect() as c:
        db.set_state(c, "reset_sent", "")
    anon.post("/api/reset/request")
    code = _code(sent[-1])
    with db.connect() as c:
        rec = json.loads(db.get_state(c, "reset_code")); rec["exp"] = time.time() - 1
        db.set_state(c, "reset_code", json.dumps(rec))
    assert anon.post("/api/reset/finish", json={"code": code, "password": NEW}).status_code == 400
    # wrong codes lock the address out like wrong passwords
    auth.reset_limits()
    for _ in range(auth.FAIL_LIMIT):
        anon.post("/api/reset/finish", json={"code": "22222222", "password": NEW})
    assert anon.post("/api/reset/finish", json={"code": "22222222", "password": NEW}).status_code == 429


def test_two_step_still_needed(env):
    from onenas import auth, twofa
    cl, sent = env
    _confirm(cl, sent)
    st = cl.post("/api/security/2fa/start", json={"password": GOOD}).json()
    step = int(time.time()) // twofa.STEP
    rc = cl.post("/api/security/2fa/confirm", json={"code": twofa.code_at(st["secret"], step)}).json()["recovery_codes"]
    anon = _tc()
    assert anon.post("/api/reset/request").json()["needs_twofa"] is True
    code = _code(sent[-1])
    r = anon.post("/api/reset/finish", json={"code": code, "password": NEW})
    assert r.status_code == 401 and r.json()["needs_twofa"] is True              # email alone isn't enough
    r = anon.post("/api/reset/finish", json={"code": code, "password": NEW, "second": "000000" if twofa.code_at(st["secret"], step + 1) != "000000" else "111111"})
    assert r.status_code == 401
    auth.reset_limits()
    assert anon.post("/api/reset/finish", json={"code": code, "password": NEW, "second": rc[0]}).status_code == 200


def test_other_accounts_and_turning_off(env):
    cl, sent = env
    _confirm(cl, sent)
    cl.post("/api/accounts", json={"name": "Sam", "password": "Another-Good-Pass-77", "role": "editor"})
    from onenas import auth
    auth.reset_limits()
    sam = _tc(); sam.post("/api/login", json={"name": "Sam", "password": "Another-Good-Pass-77"})
    for path in ("/api/reset/email", "/api/reset/email/remove", "/api/reset/email/confirm"):
        assert sam.post(path, json={}).status_code == 403
    assert sam.get("/api/reset/setup").status_code == 403
    assert cl.post("/api/reset/email/remove", json={"password": GOOD}).status_code == 200
    n = len(sent)
    _tc().post("/api/reset/request")
    assert len(sent) == n                                                         # off: nothing goes out


def test_reset_on_the_nas(env, monkeypatch):
    from onenas import auth, config, reset_password
    cl, _ = env
    answers = iter(["short", "short", NEW, NEW])
    monkeypatch.setattr(reset_password.getpass, "getpass", lambda prompt="": next(answers))
    reset_password.main()
    assert cl.get("/api/stats").status_code == 401
    auth.reset_limits()
    assert _tc().post("/api/login", json={"password": NEW}).status_code == 200


def test_mailer_uses_tls_and_the_import_account(monkeypatch):
    from onenas import config, mailer
    monkeypatch.setattr(config, "SMTP_HOST", ""); monkeypatch.setattr(config, "SMTP_USER", ""); monkeypatch.setattr(config, "SMTP_PASSWORD", "")
    monkeypatch.setattr(config, "SMTP_FROM", ""); monkeypatch.setattr(config, "SMTP_PORT", 587)
    monkeypatch.setattr(config, "MAIL_HOST", "imap.gmail.com"); monkeypatch.setattr(config, "MAIL_USER", "me@gmail.com")
    monkeypatch.setattr(config, "MAIL_PASSWORD", "app-pass")
    assert mailer.account() == ("smtp.gmail.com", 587, "me@gmail.com", "app-pass", "me@gmail.com") and mailer.ready()
    seen = []

    class FakeSMTP:
        def __init__(self, host, port, timeout=0): seen.append(("connect", host, port))
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def starttls(self, context=None): seen.append("starttls")
        def login(self, u, p): seen.append(("login", u))
        def send_message(self, m): seen.append(("send", m["To"], m["Subject"]))
    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    mailer.send("x@example.org", "Hi", "body")
    assert seen == [("connect", "smtp.gmail.com", 587), "starttls", ("login", "me@gmail.com"), ("send", "x@example.org", "Hi")]
