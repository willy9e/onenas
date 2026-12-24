"""Faults found by reading and using OneNAS, in importing, first set-up and the other apps on the NAS
(importer.py, setup.py, apps.py): one test for each, which failed before its fix."""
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


# ---------------------------------------------------------------- signed-in browsers
def test_sign_out_everywhere_else(fresh):
    """It was taken for "sign out the browser called others", and refused as a bad session."""
    from onenas import auth
    cl = _tc()
    cl.post("/api/setup/password", json={"password": GOOD})
    others = []
    for _ in range(2):
        auth.reset_limits()
        o = _tc()
        assert o.post("/api/login", json={"password": GOOD}).status_code == 200
        others.append(o)
    r = cl.post("/api/security/sessions/others/end")
    assert r.status_code == 200, r.text
    assert r.json() == {"ended": 2}
    assert [o.get("/api/stats").status_code for o in others] == [401, 401]
    assert cl.get("/api/stats").status_code == 200                 # this browser stays signed in
    assert any(a["kind"] == "security" and a["detail"] == "Signed out 2 other browsers" for a in cl.get("/api/activity").json()["rows"])
    assert cl.post("/api/security/sessions/others/end").json() == {"ended": 0}
    # one browser by its id still goes the same way
    auth.reset_limits()
    phone = _tc()
    assert phone.post("/api/login", json={"password": GOOD}).status_code == 200
    sid = next(s["id"] for s in cl.get("/api/security").json()["sessions"] if not s["current"])
    assert cl.post(f"/api/security/sessions/{sid}/end").json() == {"ended": 1}
    assert phone.get("/api/stats").status_code == 401
    assert cl.post("/api/security/sessions/nope/end").status_code == 400
