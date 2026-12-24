"""Faults found by reading and using OneNAS, in the codes typed at the door and in a phone's key
(reset.py, twofa.py, phone.py): tests that failed before each fix."""
import re

import pytest

from conftest import reset_db

GOOD = "Correct-Horse-42-Battery"
NEW = "Lantern-Orchard-Velvet-58"
WIDE, ARABIC, PERSIAN, HINDI = "\uff10", "\u0660", "\u06f0", "\u0966"        # the 0 of keyboards that write digits of their own


@pytest.fixture()
def env(monkeypatch):
    """The owner, signed in, on a NAS with an email account to send with; and the emails it sent."""
    reset_db()
    from onenas import auth, config, db, mailer
    db.init()
    auth.reset_limits()
    config.AUTH.update({"hash": None, "totp": None, "recovery": []})
    config.SETUP_DONE = False
    config.invalidate()
    with db.connect() as c:
        config.refresh(c, max_age=0)
    sent = []
    monkeypatch.setattr(mailer, "send", lambda to, subject, body: sent.append({"to": to, "subject": subject, "body": body}))
    cl = _tc()
    cl.post("/api/setup/password", json={"password": GOOD})
    cl.put("/api/settings", json={"smtp_host": "smtp.example.com", "smtp_user": "nas@example.com", "smtp_password": "app-pass"})
    yield cl, sent
    auth.reset_limits()
    config.AUTH.update({"totp": None, "recovery": []})


def _tc(**kw):
    """A browser that isn't signed in. What goes wrong on the NAS reaches it as it would a real one: as a 500."""
    from fastapi.testclient import TestClient
    from onenas import api
    return TestClient(api.app, raise_server_exceptions=False, **kw)


def _state(key, value=""):
    from onenas import db
    with db.connect() as c:
        db.set_state(c, key, value)


def _emailed(sent):
    return re.search(r"(\d{4}) (\d{4})", sent[-1]["body"]).group(0).replace(" ", "")


def _typed(code, zero):
    """The code as a keyboard with other digits writes it."""
    return code.translate({ord("0") + i: ord(zero) + i for i in range(10)})


# ---------------------------------------------------------------- codes typed with other digits
def test_an_emailed_code_typed_with_other_digits_is_the_code_it_is(env):
    """A Japanese or Chinese keyboard writes wide digits, an Arabic, Persian or Hindi one its own. A code typed
    with those was called wrong and counted as a wrong try, and five of them lock the address out."""
    from onenas import auth
    cl, sent = env
    assert cl.post("/api/reset/email", json={"email": "me@example.org", "password": GOOD}).status_code == 200
    code = _emailed(sent)
    r = cl.post("/api/reset/email/confirm", json={"code": _typed(code[:4] + "\u3000" + code[4:], WIDE)})       # its space is wide too
    assert r.status_code == 200, r.text
    assert r.json() == {"email": "me@example.org"}
    # at the door: the code for a forgotten password
    for zero in (ARABIC, PERSIAN, HINDI, WIDE):
        _state("reset_sent")                            # one goes out a minute at most
        anon = _tc()
        assert anon.post("/api/reset/request").json()["sent_to"]
        code = _emailed(sent)
        r = anon.post("/api/reset/finish", json={"code": _typed(code[:4] + " " + code[4:], zero), "password": NEW, "confirm": NEW})
        assert r.status_code == 200, (zero, r.text)
        assert anon.get("/api/stats").status_code == 200                # signed in with it
    # a code that isn't right is a wrong try all the same, whatever it's typed with
    anon = _tc()
    for _ in range(auth.FAIL_LIMIT):
        assert anon.post("/api/reset/finish", json={"code": _typed("22222222", WIDE), "password": NEW}).status_code == 400
    assert anon.post("/api/reset/finish", json={"code": "22222222", "password": NEW}).status_code == 429
