"""Two-step sign-in, signed-in browsers, the activity log, and music round two
(playlists, recently added, resume)."""
import json
import os
import time

import pytest
from conftest import reset_db

GOOD = "Correct-Horse-42-Battery"


@pytest.fixture()
def fresh():
    reset_db()
    from onenas import auth, config, db
    db.init()
    auth.reset_limits()
    config.AUTH.update({"hash": None, "totp": None, "recovery": []})
    config.SETUP_DONE = False
    config.invalidate()
    with db.connect() as c:
        config.refresh(c, max_age=0)
    yield
    auth.reset_limits()
    config.AUTH.update({"totp": None, "recovery": []})


def _tc(**kw):
    from fastapi.testclient import TestClient
    from onenas import api
    return TestClient(api.app, **kw)


def _now_code(secret, ahead=0):
    from onenas import twofa
    return twofa.code_at(secret, int(time.time()) // twofa.STEP + ahead)


def test_totp_matches_the_rfc():
    from onenas import twofa
    import base64
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert twofa.code_at(secret, 59 // 30) == "287082"            # RFC 6238, T = 59 s, last 6 digits


def test_two_step_sign_in(fresh):
    from onenas import auth
    cl = _tc()
    cl.post("/api/setup/password", json={"password": GOOD})
    assert cl.get("/api/security").json()["twofa"] is False
    # turning it on needs the password, then a code from the app
    assert cl.post("/api/security/2fa/start", json={"password": "wrong"}).status_code in (400, 401, 403)
    st = cl.post("/api/security/2fa/start", json={"password": GOOD}).json()
    assert st["uri"].startswith("otpauth://totp/") and "<svg" in st["qr"]
    assert cl.post("/api/security/2fa/confirm", json={"code": "000000" if _now_code(st["secret"]) != "000000" else "111111"}).status_code == 400
    r = cl.post("/api/security/2fa/confirm", json={"code": _now_code(st["secret"])}).json()
    codes = r["recovery_codes"]
    assert len(codes) == 10 and cl.get("/api/security").json()["twofa"] is True

    # signing in: the password alone asks for the code
    auth.reset_limits()
    new = _tc()
    r = new.post("/api/login", json={"password": GOOD})
    assert r.status_code == 401 and r.json()["needs_code"] is True
    assert new.post("/api/login", json={"password": GOOD, "code": "12345"}).status_code == 401
    assert new.post("/api/login", json={"password": "nope", "code": _now_code(st["secret"], 1)}).status_code == 401
    code = _now_code(st["secret"], 1)
    assert new.post("/api/login", json={"password": GOOD, "code": code}).status_code == 200
    # a code can't be used twice (that same one: worked out again, it's a new and good one when the 30 seconds are just over)
    auth.reset_limits()
    assert _tc().post("/api/login", json={"password": GOOD, "code": code}).status_code == 401
    # a recovery code works once
    auth.reset_limits()
    assert _tc().post("/api/login", json={"password": GOOD, "code": codes[0].upper()}).status_code == 200
    auth.reset_limits()
    assert _tc().post("/api/login", json={"password": GOOD, "code": codes[0]}).status_code == 401
    assert cl.get("/api/security").json()["recovery_left"] == 9

    # nothing secret in the settings the app reads
    cfg = json.dumps(cl.get("/api/config").json()) + json.dumps(cl.get("/api/settings").json())
    assert st["secret"] not in cfg and codes[1] not in cfg

    # turning it off needs the password
    assert cl.post("/api/security/2fa/disable", json={"password": "nope"}).status_code in (400, 401, 403)
    assert cl.post("/api/security/2fa/disable", json={"password": GOOD}).status_code == 200
    auth.reset_limits()
    assert _tc().post("/api/login", json={"password": GOOD}).status_code == 200


def test_signed_in_browsers_and_activity(fresh):
    from onenas import auth
    cl = _tc(headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Version/17.0 Safari/605.1.15"})
    cl.post("/api/setup/password", json={"password": GOOD})
    phone = _tc(headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Version/17.0 Mobile/15E148 Safari/604.1"})
    assert phone.post("/api/login", json={"password": "wrong-one"}).status_code == 401
    assert phone.post("/api/login", json={"password": GOOD}).status_code == 200
    ss = cl.get("/api/security").json()["sessions"]
    assert len(ss) == 2 and sum(s["current"] for s in ss) == 1
    assert {s["agent"] for s in ss} == {"Safari on Mac", "Safari on iPhone"}
    # sign the phone out from the computer
    other = next(s for s in ss if not s["current"])
    assert cl.post(f"/api/security/sessions/{other['id']}/end").status_code == 200
    assert phone.get("/api/stats").status_code == 401
    assert cl.get("/api/stats").status_code == 200                 # this browser stays signed in

    a = cl.get("/api/activity").json()
    kinds = [r["kind"] for r in a["rows"]]
    assert "signin_failed" in kinds and "signin" in kinds and a["failed_7d"] == 1
    failed = cl.get("/api/activity?kind=signin_failed").json()
    assert failed["total"] == 1 and failed["rows"][0]["agent"] == "Safari on iPhone"
    assert cl.get("/api/activity?q=iphone").json()["total"] >= 2
    assert cl.get("/api/activity?kind=bogus").status_code in (200, 400)
    # changing settings is logged, and the log itself needs sign-in
    cl.put("/api/settings", json={"music_menu": False})
    assert any(r["kind"] == "settings" for r in cl.get("/api/activity").json()["rows"])
    assert _tc().get("/api/activity").status_code == 401


def test_downloads_and_moves_are_logged(fresh, tmp_path):
    from onenas import config, db
    cl = _tc()
    cl.post("/api/setup/password", json={"password": GOOD})
    root = config.DATA_ROOT
    os.makedirs(f"{root}/ActLog", exist_ok=True)
    open(f"{root}/ActLog/lease.pdf", "wb").write(b"%PDF-1.4 x")
    with db.connect() as c:
        iid = c.execute("INSERT INTO items (path, name, ext, status) VALUES ('ActLog/lease.pdf', 'lease.pdf', '.pdf', 'done') RETURNING id").fetchone()["id"]
    assert cl.get(f"/api/file/{iid}").status_code == 200
    assert cl.get(f"/api/file/{iid}").status_code == 200                       # once per 10 minutes is enough
    assert cl.get(f"/api/file/{iid}", headers={"Range": "bytes=5-"}).status_code in (200, 206)
    rows = cl.get("/api/activity?kind=download").json()["rows"]
    assert len(rows) == 1 and "ActLog/lease.pdf" in rows[0]["detail"]


def _songs():
    from onenas import db
    c = db.connect()
    ids = []
    for n, (name, meta) in enumerate([("a.mp3", {"Artist": "A", "Album": "One", "Title": "Song A"}),
                                      ("b.mp3", {"Artist": "A", "Album": "One", "Title": "Song B"}),
                                      ("book.m4b", {"Artist": "Narrator", "Album": "Big Book", "Genre": "Audiobook"}),
                                      ("c.mp3", {"Artist": "B", "Album": "Two", "Title": "Song C"})]):
        ids.append(c.execute("INSERT INTO items (path, name, ext, status, meta) VALUES (%s, %s, %s, 'done', %s) RETURNING id",
                             (f"Music/{name}", name, os.path.splitext(name)[1], json.dumps(meta))).fetchone()["id"])
    doc = c.execute("INSERT INTO items (path, name, ext, status) VALUES ('Docs/x.pdf', 'x.pdf', '.pdf', 'done') RETURNING id").fetchone()["id"]
    return ids, doc


def test_playlists_recent_and_resume(fresh):
    cl = _tc()
    cl.post("/api/setup/password", json={"password": GOOD})
    ids, doc = _songs()
    assert [r["album"] for r in cl.get("/api/music/recent").json()][:2] == ["Two", "Big Book"]

    assert cl.post("/api/music/playlists", json={"name": "  "}).status_code == 400
    p = cl.post("/api/music/playlists", json={"name": "Road trip", "ids": [ids[0], ids[3]]}).json()
    assert cl.post(f"/api/music/playlists/{p['id']}/add", json={"ids": [ids[1], ids[0], doc]}).json()["added"] == 1   # no dupes, no PDFs
    assert cl.post(f"/api/music/playlists/{p['id']}/add", json={"ids": "1; DROP TABLE items"}).status_code == 400
    pl = cl.get(f"/api/music/playlists/{p['id']}").json()
    assert [t["id"] for t in pl["tracks"]] == [ids[0], ids[3], ids[1]]
    pl = cl.put(f"/api/music/playlists/{p['id']}", json={"name": "Drive", "ids": [ids[1], ids[0]]}).json()
    assert pl["name"] == "Drive" and [t["id"] for t in pl["tracks"]] == [ids[1], ids[0]]
    assert cl.get("/api/music/playlists").json()[0]["n"] == 2
    assert cl.delete(f"/api/music/playlists/{p['id']}").status_code == 200
    assert cl.get(f"/api/music/playlists/{p['id']}").status_code == 404
    assert cl.get(f"/api/file/{ids[0]}").status_code != 500                      # songs untouched (file may not exist)

    book = ids[2]
    assert cl.get(f"/api/music/position/{book}").json()["position"] == 0
    cl.put(f"/api/music/position/{book}", json={"position": 1834.5, "duration": 36000})
    assert cl.get(f"/api/music/position/{book}").json()["position"] == 1834.5
    cont = cl.get("/api/music/continue").json()
    assert cont[0]["id"] == book and cont[0]["genre"] == "Audiobook"
    cl.put(f"/api/music/position/{book}", json={"position": 35990, "duration": 36000})     # finished
    assert cl.get("/api/music/continue").json() == []
    assert cl.put(f"/api/music/position/{book}", json={"position": "abc"}).status_code == 400
