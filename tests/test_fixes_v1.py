"""Faults found by reading and using OneNAS, in the codes typed at the door and in a phone's key
(reset.py, twofa.py, phone.py): tests that failed before each fix."""
import errno
import os
import re
import shutil
import time

import pytest

from conftest import client, reset_db

GOOD = "Correct-Horse-42-Battery"
NEW = "Lantern-Orchard-Velvet-58"
OTHER = "Another-Strong-Pass-88"
NAS = "/tmp/nas2"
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


def test_a_recovery_codes_dashes_may_be_any_that_was_typed(env):
    """A dash has many look-alikes, and which one a wide "-" is differs from keyboard to keyboard. A code copied out of
    a document can bring marks along that nobody sees. With anything but the "-" it was given out with, a right code was
    called wrong."""
    cl, _ = env
    _, _, recovery = _two_step(cl)
    enter = lambda typed: _tc().post("/api/login", json={"password": GOOD, "code": typed}).status_code
    wide = "".join(chr(ord(ch) + 0xFEE0) for ch in recovery[0]).replace("\uff0d", "\u2212")     # with a minus sign for its dashes
    assert enter(wide) == 200, wide
    between = ("\u2212", "\u30fc", "\u2013", "\u2011", ".", "\n", "-\u200f")     # a minus, a long vowel's mark, a longer dash, one that doesn't break...
    for code, dash in zip(recovery[1:], between):
        first, *rest = code.split("-")
        assert enter(dash.join(["g" + first[1:], *rest])) == 401, ascii(dash)            # what isn't in any code doesn't make a wrong one right
        assert enter(dash.join([first, *rest])) == 200, ascii(dash)
    assert cl.get("/api/security").json()["recovery_left"] == 10 - 1 - len(between)


# ---------------------------------------------------------------- a phone's key: the folder it sends into
@pytest.fixture()
def cl():
    """The owner, signed in, with a folder V1 on the NAS."""
    reset_db()
    for n in os.listdir(NAS) if os.path.isdir(NAS) else []:
        if n.startswith(("V1", "..V1", "Users")) or not n.strip():
            shutil.rmtree(os.path.join(NAS, n), ignore_errors=True)
    os.makedirs(f"{NAS}/V1", exist_ok=True)
    return client(addons=())


def _keys(who):
    return [(d["name"], d["folder"]) for d in who.get("/api/phone").json()["devices"]]


def _signin(name):
    from onenas import auth
    auth.reset_limits()
    t = _tc()
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


def test_no_key_is_made_for_another_folder_than_the_one_asked_for(cl):
    """A folder the NAS can't take got a key for the Inbox, or for the account's own folder, with no word of it."""
    os.makedirs(f"{NAS}/..V1old")                       # on the disk, and still not to be had: a path can't begin with two dots
    assert cl.post("/api/accounts", json={"name": "Sam", "password": OTHER, "role": "viewer"}).status_code == 200
    sam = _signin("Sam")
    for who in (cl, sam):
        for bad in ("../etc", "..V1old", "V1/../..", ".", "/", "//", "/ /", "\\"):
            r = who.post("/api/phone", json={"name": "p", "folder": bad})
            assert r.status_code == 400, (bad, r.text)
            assert r.json() == {"detail": "Files can't go into that folder. Pick another one inside OneNAS."}
        assert _keys(who) == []
    # nothing asked for is still the usual folder: the iPhone app's own key is made that way
    for body in ({}, {"folder": None}, {"folder": ""}, {"folder": "  "}):
        assert cl.post("/api/phone", json={"name": "p", **body}).json()["folder"] == cl.get("/api/phone").json()["folder"] == "Inbox"
        assert sam.post("/api/phone", json={"name": "p", **body}).json()["folder"] == "Users/Sam"
    # and an account that may only use its own folder hears that, as before
    assert sam.post("/api/phone", json={"name": "p", "folder": "V1"}).status_code == 403
    assert sam.post("/api/phone", json={"name": "p", "folder": "Users/Sam/Phone "}).json()["folder"] == "Users/Sam/Phone"


def test_a_folder_whose_name_would_be_tidied_gets_no_key_for_a_twin(cl):
    """The key for a folder really called "Odd " was made for "Odd", which the first file sent then made beside it."""
    odd = ("Files can't go into a folder whose name begins or ends with a space, or has a \\ in it. "
           "Pick another, or rename it in your NAS's own file manager first.")          # Browse can't rename such a folder
    for name in ("Odd ", "Wide\u3000", "a\\b"):
        os.makedirs(f"{NAS}/V1/{name}")
        for _ in ("without the other one", "with it beside"):
            r = cl.post("/api/phone", json={"name": "p", "folder": f"V1/{name}"})
            assert (r.status_code, r.json()) == (400, {"detail": odd}), name
            os.makedirs(f"{NAS}/V1/" + name.strip().replace("\\", "/"), exist_ok=True)
    os.makedirs(f"{NAS}/  ")                            # one called nothing but spaces isn't "no folder"
    try:
        assert cl.post("/api/phone", json={"name": "p", "folder": "  "}).json() == {"detail": odd}
    finally:
        os.rmdir(f"{NAS}/  ")
    assert _keys(cl) == []
    # the tidy one can be had, and so can one inside: only the ends of the whole path are tidied
    for folder in ("V1/Odd", "V1/Odd /Phone", "V1/a/b"):
        assert cl.post("/api/phone", json={"name": "p", "folder": folder}).json()["folder"] == folder
    # a path somebody typed is tidied as it always was: whether the folder is there, or the first file is to make it
    for typed, folder in ((" /V1/Phone/ ", "V1/Phone"), ("V1//Odd/", "V1/Odd"), ("./V1/Odd/.", "V1/Odd"), ("V1\\Odd", "V1/Odd"),
                          ("\\V1\\New one\\", "V1/New one"), ("V1/x/../Odd", "V1/Odd"), ("V1 ", "V1")):
        r = cl.post("/api/phone", json={"name": "p", "folder": typed})
        assert r.status_code == 200 and r.json()["folder"] == folder, (typed, r.text)
    assert not os.path.exists(f"{NAS}/V1/Phone") and not os.path.exists(f"{NAS}/V1/New one")


def test_looking_for_a_folder_of_the_odd_name_never_leaves_the_nas(cl, tmp_path):
    """A path with .. in it is tidied before it's looked for: through a link it would lead out of the NAS's folder."""
    (tmp_path / "outside" / "V1").mkdir(parents=True)
    os.symlink(tmp_path / "outside" / "V1", f"{NAS}/V1/link")
    (tmp_path / "outside" / "Phone").mkdir()
    r = cl.post("/api/phone", json={"name": "p", "folder": "V1/link/../Phone"})          # on the disk: outside/Phone
    assert r.status_code == 200 and r.json()["folder"] == "V1/Phone", r.text


# ---------------------------------------------------------------- words that hold wherever they're shown
def test_without_an_email_account_the_refusal_says_what_is_missing_and_where_it_goes(env):
    """It said "the server, user name and password above", which is where the web's page has them."""
    cl, sent = env
    assert cl.put("/api/settings", json={"smtp_host": "", "smtp_user": "", "smtp_password": "__clear__"}).status_code == 200
    assert cl.get("/api/reset/setup").json()["can_send"] is False
    r = cl.post("/api/reset/email", json={"email": "me@example.org", "password": GOOD})
    said = r.json()["detail"]
    assert r.status_code == 400 and sent == [] and cl.get("/api/reset/setup").json()["pending"] is None
    assert said.startswith("Set up sending email first")        # iPhone apps that are out there know the refusal by these words
    assert "above" not in said and "(Settings → Security → Password reset by email)" in said, said


# ---------------------------------------------------------------- what a phone's key sends
def test_a_file_sent_under_a_name_the_nas_doesnt_take_arrives(cl):
    """A page is called what its title is. One with a question mark or a colon in it was refused, and nobody at the
    phone hears that or is asked for another name: the Shortcut just goes on. Only a / was put right."""
    pdf, there = b"%PDF-1.7 a page of the news", lambda: sorted(os.listdir(f"{NAS}/V1/Phone"))
    header = lambda name: {"Authorization": "Bearer " + cl.post("/api/phone", json={"name": name, "folder": "V1/Phone"}).json()["key"]}
    a, h = _tc(), header("iPhone")
    # as a form's file, the way the Shortcut sends
    form = lambda: a.post("/api/send", files={"file": ("What is this? News: 5 > 4 | Today.pdf", pdf, "application/pdf")}, headers=h)
    r = form()
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "message": "Saved to V1/Phone", "name": "What is this- News- 5 - 4 - Today.pdf"}
    assert open(f"{NAS}/V1/Phone/What is this- News- 5 - 4 - Today.pdf", "rb").read() == pdf
    assert form().json()["name"] == r.json()["name"] and there() == [r.json()["name"]]          # sent again, it's still known
    # as the body, with the name beside it; every character a name can't have, and an ending where there was none
    body = lambda name, key=h: a.post("/api/send", params={"name": name}, content=pdf + name.encode(), headers={**key, "Content-Type": "application/pdf"})
    r = body('\\ / : * ? " < > |')
    assert r.status_code == 200 and r.json()["name"] == "- - - - - - - - -.pdf", r.text
    # what comes without a name is called after the phone, which may be called anything
    r = body("", header('Kit: "old" phone?'))
    assert r.status_code == 200 and re.fullmatch(r"From Kit- -old- phone- [\d. -]+\.pdf", r.json()["name"]), r.text
    # a name with nothing wrong is kept to the letter, and what can't be put right is refused as before
    assert body("Übersicht (2) & more, 100% #1.pdf").json()["name"] == "Übersicht (2) & more, 100% #1.pdf"
    assert body(".onenas-upload-x.pdf").status_code == 400
    assert len(there()) == 4


def test_a_file_sent_under_a_name_longer_than_a_name_can_be_arrives(cl):
    """A shop's page has a title of two hundred letters, and ninety in Japanese or Hindi are more than a disk takes. It was
    refused like one with a question mark, and nobody at the phone heard of that either."""
    a, h = _tc(), {"Authorization": "Bearer " + cl.post("/api/phone", json={"name": "iPhone", "folder": "V1/Phone"}).json()["key"]}
    n = iter(range(99))

    def sent(name, kind="application/pdf", body=None, beside=False):
        data = body or f"%PDF-1.7 page {next(n)}".encode()
        r = a.post("/api/send", params={"name": name}, content=data, headers={**h, "Content-Type": kind}) if beside else \
            a.post("/api/send", files={"file": (name, data, kind)}, headers=h)
        assert r.status_code == 200, (name, r.text)
        assert open(f"{NAS}/V1/Phone/{r.json()['name']}", "rb").read() == data
        return r.json()["name"]
    shop = "Shop.com: Laptop, 12 cores: " + "Silver, 24 GB, 512 GB " * 9 + ": Electronics"
    assert len(shop) > 200 and sent(shop + ".pdf") == shop[:180].replace(":", "-").rstrip(" .") + ".pdf"        # cut before its ending
    assert sent(shop + ": Desk") == shop[:180].replace(":", "-").rstrip(" .") + " (2).pdf"         # one that came without gets it all the same
    japanese, hindi = "\u9577\u3044" * 60, "\u0928\u093e\u092e " * 30
    assert sent(japanese + ".pdf") == japanese[:73] + ".pdf" and sent(hindi + ".pdf") == hindi[:88].rstrip() + ".pdf"        # 220 bytes, between two letters
    assert sent(shop + ".webarchive", "application/x-webarchive") == shop[:180].replace(":", "-").rstrip(" .") + ".webarchive"        # a long ending as well
    for name in ("y" * 196 + ".pdf", "\u00e9" * 118 + ".pdf", "y" * 200):           # as long as a name can be: kept to the letter
        assert sent(name, "binary/octet-stream") == name
    # what it is may only be known once it's here, and it still gets its ending
    assert sent("z" * 300, "application/octet-stream") == "z" * 180 + ".pdf" and sent("z" * 300, "application/octet-stream", b"words") == "z" * 180
    # the same with the name beside the body
    assert sent("w" * 296 + ".pdf", beside=True) == "w" * 180 + ".pdf" and sent(japanese, beside=True) == japanese[:73] + " (2).pdf"
    # sent again, a cut one is known; another page whose title begins the same is another file
    one = sent("v" * 250 + " one.pdf", body=b"%PDF-1.7 one")
    assert sent("v" * 250 + " one.pdf", body=b"%PDF-1.7 one") == one == "v" * 180 + ".pdf" and sent("v" * 250 + " two.pdf") == "v" * 180 + " (2).pdf"
    assert not [x for x in os.listdir(f"{NAS}/V1/Phone") if x.startswith(".onenas")]


def test_a_file_sent_into_a_folder_that_takes_only_short_names_arrives(cl, monkeypatch):
    """An encrypted shared folder takes 143 bytes for a name, and fifty Japanese letters are more. All of the file was sent,
    and then it was a server error: nobody had asked the disk before the file was to get its name."""
    a, h = _tc(), {"Authorization": "Bearer " + cl.post("/api/phone", json={"name": "iPhone", "folder": "V1/Phone"}).json()["key"]}

    def short(real):
        def give(src, dst, **kw):
            if len(os.fsencode(os.path.basename(dst))) > 143:
                raise OSError(errno.ENAMETOOLONG, "File name too long")
            return real(src, dst, **kw)
        return give
    for f in ("link", "rename"):                    # how a file that has all come gets its name
        monkeypatch.setattr(os, f, short(getattr(os, f)))
    monkeypatch.setattr(os, "pathconf", lambda path, name: 143)
    n = iter(range(99))

    def sent(name, kind="application/pdf"):
        r = a.post("/api/send", files={"file": (name, f"%PDF-1.7 page {next(n)}".encode(), kind)}, headers=h)
        assert r.status_code == 200, (name, r.text)
        return r.json()["name"]
    title = "\u9577\u3044\u984c\u540d" * 15
    assert sent(title + ".pdf") == title[:36] + ".pdf" and sent(title + ".pdf") == title[:36] + " (2).pdf"
    assert sent("x" * 300 + ".pdf") == "x" * 108 + ".pdf" and sent("y" * 141, "application/octet-stream") == "y" * 108 + ".pdf"
    assert [sent("z" * 124 + ".pdf"), sent("z" * 124 + ".pdf")] == ["z" * 124 + ".pdf", "z" * 124 + " (2).pdf"]         # one that fits stays as it is
    assert not [x for x in os.listdir(f"{NAS}/V1/Phone") if x.startswith(".onenas")]
