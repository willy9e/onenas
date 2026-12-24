"""Faults found by reading and using OneNAS, in the codes typed at the door and in a phone's key
(reset.py, twofa.py, phone.py): tests that failed before each fix."""
import re
import time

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


def _two_step(cl):
    """Turns two-step sign-in on. Answers the code for now (typed with the digits that begin at `zero`), one that's
    wrong whenever it's tried, and the recovery codes."""
    from onenas import twofa
    secret = cl.post("/api/security/2fa/start", json={"password": GOOD}).json()["secret"]
    step = lambda: int(time.time()) // twofa.STEP

    def code(zero="0"):
        _state("totp_last_step", "0")                   # each code works once: this one may again
        return _typed(twofa.code_at(secret, step()), zero)
    near = [twofa.code_at(secret, step() + n) for n in range(-2, 9)]
    wrong = next(x for x in ("000000", "111111", "222222", "333333") if x not in near)
    r = cl.post("/api/security/2fa/confirm", json={"code": code()})
    assert r.status_code == 200, r.text
    return code, wrong, r.json()["recovery_codes"]


def test_a_two_step_code_typed_with_other_digits_is_the_code_it_is(env):
    """The authenticator app's code typed with those digits passed for six digits, and comparing it then failed: a
    server error, for the right code and for a wrong one."""
    from onenas import auth
    cl, sent = env
    code, wrong, _ = _two_step(cl)
    pictures = "\u2776\u2777\u2778\u2779\u277a\u277b"      # 1 to 6 in black circles: they count as digits, and no keyboard's
    # signing in
    for zero in (WIDE, ARABIC, PERSIAN, HINDI):
        now = code(zero)
        r = _tc().post("/api/login", json={"password": GOOD, "code": now[:3] + " " + now[3:]})
        assert r.status_code == 200, (zero, r.text)
        assert _tc().post("/api/login", json={"password": GOOD, "code": now}).status_code == 401      # once, whatever it's typed with
        auth.reset_limits()
    for no in (_typed(wrong, WIDE), pictures, "\u00b2" * 6):
        r = _tc().post("/api/login", json={"password": GOOD, "code": no})
        assert r.status_code == 401 and r.json()["needs_code"] is True and r.json()["detail"].startswith("That code isn't right."), (no, r.text)
    for _ in range(auth.FAIL_LIMIT - 3):                # and each was a wrong try
        _tc().post("/api/login", json={"password": GOOD, "code": _typed(wrong, ARABIC)})
    assert _tc().post("/api/login", json={"password": GOOD, "code": code()}).status_code == 429
    auth.reset_limits()
    # the second step of a password reset
    cl.post("/api/reset/email", json={"email": "me@example.org", "password": GOOD})
    cl.post("/api/reset/email/confirm", json={"code": _emailed(sent)})
    anon = _tc()
    assert anon.post("/api/reset/request").json()["needs_twofa"] is True
    body = {"code": _emailed(sent), "password": NEW, "confirm": NEW}
    r = anon.post("/api/reset/finish", json={**body, "second": _typed(wrong, WIDE)})
    assert r.status_code == 401 and r.json() == {"detail": "That authenticator or recovery code isn't right", "needs_twofa": True}
    r = anon.post("/api/reset/finish", json={**body, "second": code(PERSIAN)})
    assert r.status_code == 200, r.text


def test_two_step_sign_in_is_turned_on_with_a_code_typed_with_other_digits(env):
    from onenas import twofa
    cl, _ = env
    secret = cl.post("/api/security/2fa/start", json={"password": GOOD}).json()["secret"]
    now = lambda: twofa.code_at(secret, int(time.time()) // twofa.STEP)
    r = cl.post("/api/security/2fa/confirm", json={"code": _typed(str((int(now()) + 1) % 10 ** 6).zfill(6), WIDE)})
    assert r.status_code == 400 and r.json()["detail"].startswith("That code isn't right."), r.text
    r = cl.post("/api/security/2fa/confirm", json={"code": _typed(now(), WIDE)})
    assert r.status_code == 200 and len(r.json()["recovery_codes"]) == 10, r.text
    assert cl.get("/api/security").json()["twofa"] is True


def test_a_recovery_code_typed_on_another_keyboard_is_the_code_it_is(env):
    """It goes into the same box, and was called wrong the same way: a wrong try, though it was right."""
    from onenas import auth
    cl, _ = env
    _, _, recovery = _two_step(cl)
    enter = lambda typed: _tc().post("/api/login", json={"password": GOOD, "code": typed})
    wide = "".join(chr(ord(ch) + 0xFEE0) for ch in recovery[0].upper())                  # all of it, its dashes too
    assert enter(wide).status_code == 200, wide
    assert enter(recovery[1].translate({ord("0") + i: ord(PERSIAN) + i for i in range(10)})).status_code == 200        # the digits alone
    assert enter(recovery[2]).status_code == 200                                       # as it was given out
    assert cl.get("/api/security").json()["recovery_left"] == 7
    auth.reset_limits()
    assert [enter(typed).status_code for typed in (recovery[0], wide, recovery[1], "\uff13\uff46\uff19\uff41")] == [401] * 4       # each works once
