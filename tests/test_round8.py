"""0.8: accounts, share links, passkeys, scanning, the rental report, sign-in alerts, watched
searches and off-site backup."""
import io
import json
import os

import pytest
from conftest import reset_db, add_addons

GOOD = "Correct-Horse-42-Battery"
OTHER = "Another-Good-Pass-77"


@pytest.fixture()
def owner():
    reset_db()
    from onenas import auth, config, db
    db.init(); add_addons(); auth.reset_limits()
    config.AUTH.update({"hash": None, "totp": None, "recovery": []})
    config.SETUP_DONE = False; config.invalidate()
    with db.connect() as c:
        config.refresh(c, max_age=0)
    cl = _tc()
    cl.post("/api/setup/password", json={"password": GOOD})
    yield cl
    auth.reset_limits()


def _tc(**kw):
    from fastapi.testclient import TestClient
    from onenas import api
    return TestClient(api.app, **kw)


def _file(rel, body=b"x", **cols):
    from onenas import config, db
    full = os.path.join(config.DATA_ROOT, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    open(full, "wb").write(body)
    keys = ["path", "name", "ext", "status", *cols]
    vals = [rel, os.path.basename(rel), os.path.splitext(rel)[1], "done", *cols.values()]
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(keys)}) VALUES ({', '.join(['%s'] * len(keys))}) "
                         "ON CONFLICT (path) DO UPDATE SET status='done' RETURNING id", vals).fetchone()["id"]


def _signin(name, pw=OTHER):
    from onenas import auth
    auth.reset_limits()
    cl = _tc()
    r = cl.post("/api/login", json={"name": name, "password": pw})
    assert r.status_code == 200, r.text
    return cl


# ---------------------------------------------------------------- accounts
def test_accounts_and_what_each_can_do(owner):
    fam = _file("R8/Family/beach.txt", b"beach day", text_content="beach day")
    tax = _file("R8/Taxes/1099.txt", b"secret income", text_content="secret income")
    assert owner.post("/api/accounts", json={"name": "Mom", "password": "short"}).status_code == 400
    assert owner.post("/api/accounts", json={"name": "Bad/Name", "password": OTHER}).status_code == 400
    assert owner.post("/api/accounts", json={"name": "Mom", "password": OTHER, "role": "viewer"}).status_code == 200
    assert owner.post("/api/accounts", json={"name": "mom", "password": OTHER}).status_code == 409
    assert owner.post("/api/accounts", json={"name": "Sam", "password": OTHER, "role": "editor"}).status_code == 200
    assert owner.post("/api/accounts", json={"name": "Kid", "password": OTHER, "folders": "R8/Family"}).status_code == 200
    assert owner.post("/api/accounts", json={"name": "Evil", "password": OTHER, "folders": ["../etc"]}).status_code == 400

    from onenas import auth
    auth.reset_limits()
    assert _tc().post("/api/login", json={"name": "Mom", "password": GOOD}).status_code == 401      # the owner's password isn't hers
    assert _tc().post("/api/login", json={"name": "Nobody", "password": OTHER}).status_code == 401
    mom = _signin("MOM")                                                                              # any case
    me = mom.get("/api/me").json()
    assert {k: me[k] for k in ("name", "role", "folders", "owner", "home", "admin")} == {"name": "Mom", "role": "viewer", "folders": [], "owner": False, "home": "Users/Mom", "admin": False}
    assert mom.get(f"/api/file/{tax}").status_code == 200 and mom.get("/api/search?q=income").json()["total"] == 1
    # a viewer changes nothing, and never reaches the owner's pages
    for method, path in [("post", "/api/suggestions/1/approve"), ("put", "/api/settings"), ("post", "/api/accounts"),
                         ("post", "/api/rules"), ("post", "/api/updates/apply"), ("post", "/api/shares")]:
        assert getattr(mom, method)(path, json={}).status_code == 403, path
    for path in ("/api/settings", "/api/security", "/api/activity", "/api/accounts", "/api/connections", "/api/backups", "/api/offsite"):
        assert mom.get(path).status_code == 403, path
    # an editor files things but doesn't touch settings
    sam = _signin("Sam")
    assert sam.post("/api/music/playlists", json={"name": "Sam's"}).status_code == 200
    assert sam.put("/api/settings", json={"music_menu": False}).status_code == 403
    assert sam.post("/api/shares", json={"item_id": fam}).status_code == 200
    # limited to a folder: sees only that, everywhere
    kid = _signin("kid")
    assert kid.get("/api/search?q=income").json()["total"] == 0
    assert kid.get("/api/search?q=beach").json()["total"] == 1
    assert kid.get(f"/api/file/{tax}").status_code == 404 and kid.get(f"/api/items/{tax}").status_code == 404
    assert kid.get(f"/api/thumb/{tax}").status_code in (403, 404)
    assert kid.get(f"/api/file/{fam}").status_code == 200
    root = kid.get("/api/browse").json()
    assert [f["name"] for f in root["folders"]] == ["R8", "Users"] and root["files"] == []
    assert [f["name"] for f in kid.get("/api/browse?path=R8").json()["folders"]] == ["Family"]
    assert kid.get("/api/browse?path=R8/Taxes").status_code == 404
    assert kid.get("/api/browse?path=R8/Family").json()["files"][0]["id"] == fam
    for path in ("/api/photos", "/api/stats", "/api/music/albums", "/api/properties", "/api/duplicates"):
        assert kid.get(path).status_code == 403, path
    # the owner sees who did what, and turning an account off signs it out
    acts = owner.get("/api/activity?q=Sam").json()["rows"]
    assert any(a["who"] == "Sam" and a["kind"] == "signin" for a in acts)
    sid = next(a["id"] for a in owner.get("/api/accounts").json() if a["name"] == "Mom")
    assert owner.put(f"/api/accounts/{sid}", json={"disabled": True}).status_code == 200
    assert mom.get("/api/me").status_code == 401
    auth.reset_limits()
    assert _tc().post("/api/login", json={"name": "Mom", "password": OTHER}).status_code == 401
    # their own password
    assert kid.post("/api/me/password", json={"current_password": "nope", "password": "Brand-New-Pass-99"}).status_code == 403
    assert kid.post("/api/me/password", json={"current_password": OTHER, "password": "Brand-New-Pass-99"}).status_code == 200
    _signin("Kid", "Brand-New-Pass-99")
    # the owner still signs in without a name
    auth.reset_limits()
    assert _tc().post("/api/login", json={"password": GOOD}).status_code == 200
    assert _tc().get("/api/auth/state").json()["accounts"] is True


def test_every_route_is_listed_for_other_accounts():
    """A route nobody listed is closed to other accounts (owner-only) rather than open by accident."""
    from onenas import accounts, api, rights
    viewer = {"id": 1, "name": "v", "role": "viewer", "rights": frozenset(), "folders": []}
    limited = {**viewer, "folders": ["A"]}
    paths = api.app.openapi()["paths"]              # app.routes has only the app's own: a router's are nested in it
    assert len(paths) > 200
    for path, methods in paths.items():
        if not path.startswith("/api/") or path in api.OPEN_EXACT:
            continue
        p = path.replace("{item_id}", "1").replace("{sid}", "1").replace("{pid}", "1").replace("{mid}", "1").replace("{rid}", "1")
        for m in (m.upper() for m in methods):
            if p.startswith(("/api/settings", "/api/accounts", "/api/security", "/api/updates", "/api/backups", "/api/config-backup",
                             "/api/activity", "/api/connections", "/api/offsite", "/api/setup", "/api/cloud", "/api/drives")):
                assert not accounts.allowed(viewer, m, p), (m, p)
            own = ("/api/logout", "/api/me", "/api/shares/1/end", "/api/capture/page", "/api/passkeys", "/api/prefs", "/api/phone", "/api/albums", "/api/shared/folders", "/api/library/progress",
                   "/api/library/seen", "/api/play/")             # their own sign-in, options, albums and place in a film
            need = rights.need_for(m, p)
            if need and need.kind == "file":
                continue                # asked again for the files it's about, where they're known: tests/test_accounts_files.py
            if m != "GET" and not p.startswith(own):
                assert not accounts.allowed(limited, m, p), (m, p)


# ---------------------------------------------------------------- share links
def test_share_links(owner):
    from onenas import db
    one = _file("R8s/Docs/lease.txt", b"the lease")
    two = _file("R8s/Docs/Sub/notes.txt", b"notes")
    out = _file("R8s/Private/key.txt", b"private")
    r = owner.post("/api/shares", json={"item_id": one, "days": 7, "note": "<b>hi</b>"}).json()
    anon = _tc()
    token_url = r["url"].split("testserver")[-1]
    page = anon.get(token_url)
    assert page.status_code == 200 and "lease.txt" in page.text and "&lt;b&gt;hi&lt;/b&gt;" in page.text and "<script" not in page.text
    assert anon.get(f"{token_url}/f/{one}").text == "the lease"
    assert anon.get(f"{token_url}/f/{out}").status_code == 404                     # nothing else through it
    # a folder: what's inside, never beside it
    f = owner.post("/api/shares", json={"path": "R8s/Docs", "days": 1, "download": False}).json()
    fu = f["url"].split("testserver")[-1]
    pg = anon.get(fu).text
    assert "lease.txt" in pg and "Sub" in pg and "key.txt" not in pg
    assert "notes.txt" in anon.get(fu + "?p=Sub").text
    assert anon.get(fu + "?p=../Private").status_code == 404
    assert anon.get(f"{fu}/f/{two}").status_code == 200 and anon.get(f"{fu}/f/{out}").status_code == 404
    assert anon.get(f"{fu}/f/{two}?download=1").status_code == 403                 # view only
    assert "Download" not in anon.get(f"{fu}?i={one}").text
    assert owner.post("/api/shares", json={"path": "../../etc"}).status_code == 400
    assert owner.post("/api/shares", json={"item_id": one, "days": 999}).status_code == 400
    # turning off and running out
    owner.post(f"/api/shares/{r['id']}/end")
    assert anon.get(token_url).status_code == 404 and anon.get(f"{token_url}/f/{one}").status_code == 404
    with db.connect() as c:
        c.execute("UPDATE shares SET expires_at = now() - interval '1 minute' WHERE id = %s", (f["id"],))
    assert "ended" in anon.get(fu).text
    assert anon.get("/s/not-a-real-token-at-all-xxxxxxxx").status_code == 404
    lst = owner.get("/api/shares").json()
    assert {x["live"] for x in lst} == {False} and all(x["url"] is None for x in lst)
    assert any("Opened R8s/Docs/lease.txt through a share link" in a["detail"] for a in owner.get("/api/activity?kind=download").json()["rows"])


# ---------------------------------------------------------------- passkeys
def test_passkeys_only_on_https(owner):
    r = owner.post("/api/passkeys/register/start", json={"password": GOOD})
    assert r.status_code == 400 and "https" in r.json()["detail"]
    assert owner.get("/api/passkeys").json()["usable"] is False
    sec = _tc(base_url="https://onenas.tail1234.ts.net", cookies={"onenas_session": owner.cookies.get("onenas_session")})
    assert sec.post("/api/passkeys/register/start", json={"password": "wrong"}).status_code == 403
    st = sec.post("/api/passkeys/register/start", json={"password": GOOD}).json()
    assert st["options"]["rp"]["id"] == "onenas.tail1234.ts.net" and st["options"]["authenticatorSelection"]["residentKey"] == "required"
    bad = sec.post("/api/passkeys/register/finish", json={"handle": st["handle"], "credential": {"id": "x"}})
    assert bad.status_code == 400
    assert sec.post("/api/passkeys/register/finish", json={"handle": st["handle"], "credential": {}}).status_code == 400   # used up
    anon = _tc(base_url="https://onenas.tail1234.ts.net")
    ls = anon.post("/api/passkeys/login/start").json()
    r = anon.post("/api/passkeys/login/finish", json={"handle": ls["handle"], "credential": {"id": "unknown"}})
    assert r.status_code == 401
    assert _tc(base_url="https://100.81.1.2").post("/api/passkeys/login/start").status_code == 400     # not on an IP


# ---------------------------------------------------------------- scanning
def _photo():
    """A white page with text, tilted, on a dark table."""
    import cv2
    import numpy as np
    img = np.full((1200, 900, 3), 40, np.uint8)
    page = np.full((700, 520, 3), 245, np.uint8)
    for y in range(80, 640, 40):
        cv2.putText(page, "Driveway repair 3150.00", (40, y), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (20, 20, 20), 2)
    src = np.float32([[0, 0], [520, 0], [520, 700], [0, 700]])
    dst = np.float32([[180, 230], [700, 190], [760, 960], [130, 1000]])
    warped = cv2.warpPerspective(page, cv2.getPerspectiveTransform(src, dst), (900, 1200))
    mask = cv2.warpPerspective(np.full((700, 520), 255, np.uint8), cv2.getPerspectiveTransform(src, dst), (900, 1200))
    img[mask > 0] = warped[mask > 0]
    ok, buf = cv2.imencode(".jpg", img)
    return buf.tobytes(), dst / [900, 1200]


def test_scan_finds_the_page_and_saves_a_pdf(owner, tmp_path, monkeypatch):
    monkeypatch.setenv("CACHE_DIR", str(tmp_path))
    from onenas import config
    body, want = _photo()
    r = owner.post("/api/capture/page", content=body, headers={"Content-Type": "image/jpeg"}).json()
    assert r["found"] is True
    for got, exp in zip(r["corners"], want.tolist()):
        assert abs(got[0] - exp[0]) < 0.03 and abs(got[1] - exp[1]) < 0.03, (got, exp)
    r2 = owner.post("/api/capture/page", content=body, headers={"Content-Type": "image/jpeg"}).json()
    assert owner.post("/api/capture/page", content=b"not a photo").status_code == 400
    assert owner.get(f"/api/capture/page/{r['id']}").headers["content-type"] == "image/jpeg"
    assert owner.get("/api/capture/page/..%2F..%2Fetc").status_code in (400, 404)
    s = owner.post("/api/capture/save", json={"pages": [{"id": r["id"], "corners": r["corners"]}, {"id": r2["id"], "corners": r2["corners"], "rotate": 90}],
                                             "name": "Driveway receipt"}).json()
    assert s["pages"] == 2 and s["path"] == f"{config.INBOX_FOLDER}/Driveway receipt.pdf"
    pdf = open(os.path.join(config.DATA_ROOT, s["path"]), "rb").read()
    assert pdf.startswith(b"%PDF") and pdf.count(b"/Type /Page\n") + pdf.count(b"/Type /Page ") + pdf.count(b"/Type /Page/") >= 1
    import pypdfium2
    assert len(pypdfium2.PdfDocument(os.path.join(config.DATA_ROOT, s["path"]))) == 2
    assert owner.post("/api/capture/save", json={"pages": [{"id": r["id"], "corners": r["corners"]}]}).status_code == 404     # used up
    assert owner.post("/api/capture/save", json={"pages": [{"id": "../x", "corners": []}]}).status_code == 400
    os.unlink(os.path.join(config.DATA_ROOT, s["path"]))


# ---------------------------------------------------------------- rental report
def test_rental_report(owner):
    from onenas import db
    rows = [("rent receipt", "Unit B rent March", 1200), ("receipt", "Gravel driveway repair", 3150), ("insurance", "Landlord policy", 980.5),
            ("tax bill", "Gaston County property tax", 2140.33), ("bill", "Duke Energy common area", 84.2), ("letter", "Hello", None),
            ("invoice", "Plumbing repair", None), ("statement", "Mortgage statement Dec", 1100)]
    for i, (dt, title, amt) in enumerate(rows):
        _file(f"R8p/House/doc{i}.pdf", b"%PDF", doc_type=dt, title=title, amount=amt, doc_date="2026-03-01")
    pid = owner.post("/api/properties", json={"name": "Duplex", "folders": "R8p/House"}).json()["id"]
    r = owner.get(f"/api/properties/{pid}/report?year=2026").json()
    lines = {L["line"]: L["total"] for L in r["lines"]}
    assert lines == {"3": 1200.0, "12": 1100.0, "9": 980.5, "16": 2140.33, "17": 84.2, "14": 3150.0}
    assert r["income"] == 1200.0 and r["expenses"] == round(1100 + 980.5 + 2140.33 + 84.2 + 3150, 2) and r["net"] == round(1200 - r["expenses"], 2)
    assert [x["title"] for x in r["no_amount"]] == ["Plumbing repair"]
    csv = owner.get(f"/api/properties/{pid}/report?year=2026&format=csv")
    assert "attachment" in csv.headers["content-disposition"] and "Rents received" in csv.text and "3150.00" in csv.text


# ---------------------------------------------------------------- alerts
def test_signin_alerts_and_watched_searches(owner):
    from onenas import auth, db, notify
    with db.connect() as c:
        assert notify.signin_alerts(c) == []                    # first look starts from now
    auth.reset_limits()
    phone = _tc(headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Version/17.0 Mobile/15E148 Safari/604.1"})
    for _ in range(3):
        phone.post("/api/login", json={"password": "wrong-guess"})
    auth.reset_limits()
    phone.post("/api/login", json={"password": GOOD})
    with db.connect() as c:
        msgs = notify.signin_alerts(c)
    titles = [m[0] for m in msgs]
    assert any("Safari on iPhone" in t for t in titles) and any("3 wrong sign-in attempts" == t for t in titles)
    auth.reset_limits()
    phone.post("/api/logout"); phone.post("/api/login", json={"password": GOOD})
    with db.connect() as c:
        assert notify.signin_alerts(c) == []                    # a browser it knows: quiet

    s = owner.post("/api/saved", json={"name": "Leases", "params": {"q": "lease"}}).json()
    assert owner.put(f"/api/saved/{s['id']}/watch", json={"on": True}).json()["watch"] is True
    _file("R8w/old-lease.txt", text_content="old lease")         # added after watching
    with db.connect() as c:
        c.execute("UPDATE saved_searches SET watch_last_id = watch_last_id - 1 WHERE id = %s", (s["id"],))
        notify.watch_alerts(c)                                  # catches up
    _file("R8w/new-lease.txt", text_content="new lease for unit B")
    _file("R8w/receipt.txt", text_content="a receipt")
    with db.connect() as c:
        out = notify.watch_alerts(c)
        assert [m[0] for m in out] == ["1 new in “Leases”"] and "new-lease.txt" in out[0][1]
        assert notify.watch_alerts(c) == []                     # not twice


# ---------------------------------------------------------------- off-site
def test_offsite_send_and_keep(owner, tmp_path, monkeypatch):
    from onenas import config, db, offsite
    calls = []
    monkeypatch.setattr(offsite, "BACKUP_DIR", str(tmp_path))
    for d in ("2026-12-19_0300", "2026-12-20_0300"):
        (tmp_path / f"onenas-{d}.dump").write_bytes(b"x" * 10)
        (tmp_path / f"onenas-{d}.env").write_text("x")
    assert offsite.configured() is False
    owner.put("/api/settings", json={"offsite_kind": "s3", "offsite_bucket": "b", "offsite_key_id": "K", "offsite_secret": "S3CRET",
                                     "offsite_passphrase": "short", "offsite_endpoint": "https://s3.example.com/"})
    config.invalidate()
    with db.connect() as c:
        config.refresh(c, max_age=0)
    assert config.OFFSITE_ENDPOINT == "s3.example.com" and offsite.configured() is False        # passphrase too short
    owner.put("/api/settings", json={"offsite_passphrase": "a long passphrase"})
    config.invalidate()
    with db.connect() as c:
        config.refresh(c, max_age=0)
    assert offsite.configured() is True
    assert owner.put("/api/settings", json={"offsite_bucket": "bad bucket/../"}).status_code == 400
    there = ["onenas-2026-12-10_0300.dump.bin", "onenas-2026-12-10_0300.env.bin", "onenas-2026-12-20_0300.dump.bin"]

    def fake(args, timeout=0):
        calls.append(args)
        return "\n".join(there) if args[0] == "lsf" else ""
    monkeypatch.setattr(offsite, "_rclone", fake)
    monkeypatch.setattr(config, "OFFSITE_KEEP", 1)
    with db.connect() as c:
        assert offsite.send(c) is True and offsite.send(c) is None            # once per backup
        st = offsite.status(c)
    assert st["state"] == "done" and st["file"] == "onenas-2026-12-20_0300.dump"
    assert calls[0][:3] == ["copy", str(tmp_path), "safe:"]
    assert ["deletefile", "safe:onenas-2026-12-10_0300.dump"] in calls
    assert offsite._plain("ERROR : SignatureDoesNotMatch S3CRET K") .count("S3CRET") == 0
    view = owner.get("/api/offsite").json()
    assert view["configured"] and view["last"] == "onenas-2026-12-20_0300.dump"
    assert "S3CRET" not in json.dumps(owner.get("/api/settings").json())
