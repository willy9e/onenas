"""0.10: Trash, managing files, tax pack, leases, expiry reminders, home inventory, locked folders,
Ask about one folder, the weekly email, similar photos."""
import io
import json
import os
import time
import zipfile
from datetime import date, timedelta

import pytest
from conftest import reset_db, add_addons

GOOD = "Correct-Horse-42-Battery"


@pytest.fixture()
def cl():
    reset_db()
    from onenas import auth, config, db
    db.init(); add_addons(); auth.reset_limits()
    config.AUTH.update({"hash": None, "totp": None, "recovery": []})
    config.SETUP_DONE = False; config.invalidate()
    with db.connect() as c:
        config.refresh(c, max_age=0)
    import shutil
    for base in (config.DATA_ROOT, os.path.join(config.DATA_ROOT, "_to_delete")):
        for n in (os.listdir(base) if os.path.isdir(base) else []):
            if n.startswith("T10"):
                shutil.rmtree(os.path.join(base, n), ignore_errors=True)
    t = _tc()
    t.post("/api/setup/password", json={"password": GOOD})
    yield t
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
    keys = ["path", "name", "ext", "status", "size", *cols]
    vals = [rel, os.path.basename(rel), os.path.splitext(rel)[1], "done", len(body), *cols.values()]
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(keys)}) VALUES ({', '.join(['%s'] * len(keys))}) "
                         "ON CONFLICT (path) DO UPDATE SET status='done' RETURNING id", vals).fetchone()["id"]


def _root():
    from onenas import config
    return config.DATA_ROOT


# ---------------------------------------------------------------- 1-2 files and Trash
def test_manage_files_and_trash(cl):
    from onenas import config, db, files
    a = _file("T10/Docs/a.txt", b"aaa")
    b = _file("T10/Docs/b.txt", b"bbb")
    assert cl.post("/api/fs/folder", json={"path": "T10", "name": "New"}).json()["path"] == "T10/New"
    assert cl.post("/api/fs/folder", json={"path": "T10", "name": "New"}).status_code == 409
    for bad in ("", "..", "a/b", "x:y"):
        assert cl.post("/api/fs/folder", json={"path": "T10", "name": bad}).status_code == 400
    assert cl.post("/api/fs/folder", json={"path": "../..", "name": "x"}).status_code == 400
    assert "New" in [f["name"] for f in cl.get("/api/browse?path=T10").json()["folders"]]      # empty folders show
    # rename a file and a folder; ids stay
    assert cl.post("/api/fs/rename", json={"item_id": a, "name": "renamed.txt"}).json()["path"] == "T10/Docs/renamed.txt"
    assert cl.post("/api/fs/rename", json={"path": "T10/Docs", "name": "Papers"}).json()["path"] == "T10/Papers"
    assert cl.get(f"/api/items/{a}").json()["path"] == "T10/Papers/renamed.txt"
    # move
    r = cl.post("/api/fs/move", json={"item_ids": [b], "to": "T10/New"}).json()
    assert r["moved"] == 1 and os.path.exists(os.path.join(_root(), "T10/New/b.txt"))
    assert cl.post("/api/fs/move", json={"folders": ["T10/New"], "to": "T10/New"}).json()["errors"]
    # upload never overwrites
    up = cl.post("/api/fs/upload?path=T10/New&name=b.txt", content=b"uploaded")
    assert up.json()["path"] == "T10/New/b (2).txt" and open(os.path.join(_root(), "T10/New/b (2).txt"), "rb").read() == b"uploaded"
    assert cl.post("/api/fs/upload?path=T10&name=../evil.txt", content=b"x").status_code == 400
    # to the Trash and back
    assert cl.post("/api/fs/trash", json={"item_ids": [a]}).json()["trashed"] == 1
    assert cl.post("/api/fs/trash", json={"folders": ["T10/New"]}).json()["trashed"] == 1
    t = cl.get("/api/trash").json()
    paths = {e["path"]: e for e in t["items"]}
    assert "_to_delete/T10/Papers/renamed.txt" in paths and paths["_to_delete/T10/New"]["folder"] and paths["_to_delete/T10/New"]["files"] == 2
    assert paths["_to_delete/T10/Papers/renamed.txt"]["from"] == "T10/Papers/renamed.txt"
    back = cl.post("/api/trash/restore", json={"paths": ["_to_delete/T10/New"]}).json()
    assert back["paths"] == ["T10/New"] and os.path.exists(os.path.join(_root(), "T10/New/b (2).txt"))
    assert cl.post("/api/trash/restore", json={"paths": ["../../etc/passwd"]}).status_code == 400
    assert cl.post("/api/fs/rename", json={"path": "_to_delete/T10", "name": "x"}).status_code == 400
    # delete for good, and the old things empty by themselves
    assert cl.post("/api/trash/delete", json={"paths": ["_to_delete/T10/Papers/renamed.txt"]}).json()["deleted"] == 1
    assert not os.path.exists(os.path.join(_root(), "_to_delete/T10/Papers/renamed.txt"))
    _file("T10/old.txt"); old = os.path.join(_root(), "T10/old.txt")
    with db.connect() as c:
        oid = c.execute("SELECT id FROM items WHERE path = 'T10/old.txt'").fetchone()["id"]
    cl.post("/api/fs/trash", json={"item_ids": [oid]})
    config.TRASH_DAYS = 30
    tp = os.path.join(_root(), "_to_delete/T10/old.txt")
    os.utime(tp, (time.time() - 40 * 86400,) * 2)
    import unittest.mock as m
    ago = time.time() - 40 * 86400
    with db.connect() as c:
        c.execute("UPDATE moves SET moved_at = now() - interval '40 days' WHERE to_path = '_to_delete/T10/old.txt'")
    with m.patch.object(files, "_when", lambda full: ago if full.endswith("old.txt") else time.time()):
        assert files.empty_old() == 1
    assert not os.path.exists(tp)


def test_editors_but_not_viewers_manage_files(cl):
    from onenas import auth
    cl.post("/api/accounts", json={"name": "Ed", "password": "Another-Good-Pass-77", "role": "editor"})
    cl.post("/api/accounts", json={"name": "Vi", "password": "Another-Good-Pass-77", "role": "viewer"})
    auth.reset_limits()
    ed, vi = _tc(), _tc()
    ed.post("/api/login", json={"name": "Ed", "password": "Another-Good-Pass-77"})
    vi.post("/api/login", json={"name": "Vi", "password": "Another-Good-Pass-77"})
    _file("T10e/x.txt")
    assert ed.post("/api/fs/folder", json={"path": "T10e", "name": "Ok"}).status_code == 200
    assert vi.post("/api/fs/folder", json={"path": "T10e", "name": "No"}).status_code == 403
    assert ed.post("/api/trash/delete", json={"all": True}).status_code in (403,)
    assert ed.get("/api/locked").status_code == 403 and vi.get("/api/trash").status_code == 200


# ---------------------------------------------------------------- 3 tax pack
def test_tax_pack(cl):
    _file("T10t/2025/W2 Acme.pdf", b"%PDF w2", title="W-2 Acme Corp", doc_type="tax form", correspondent="Acme Corp", doc_date="2026-01-28")
    _file("T10t/2025/1099-INT Ally.pdf", b"%PDF int", title="1099-INT 2025", doc_type="tax form", correspondent="Ally Bank", doc_date="2026-01-30")
    _file("T10t/2024/1099-INT Ally.pdf", b"%PDF int24", title="1099-INT 2024", doc_type="tax form", correspondent="Ally Bank", doc_date="2025-01-30")
    _file("T10t/2024/1099-DIV Vanguard.pdf", b"%PDF div24", title="1099-DIV", doc_type="tax form", correspondent="Vanguard", doc_date="2025-02-10")
    _file("T10t/Gifts/goodwill.pdf", b"%PDF gw", title="Goodwill donation receipt", doc_type="receipt", correspondent="Goodwill", doc_date="2025-06-01", amount=80)
    _file("T10t/Other/lunch.pdf", b"%PDF l", title="Lunch receipt", doc_type="receipt", doc_date="2025-06-01", amount=12)
    r = cl.get("/api/taxes/2025").json()
    labels = {g["kind"]: [d["title"] for d in g["docs"]] for g in r["groups"]}
    assert labels["w2"] == ["W-2 Acme Corp"] and labels["1099"] == ["1099-INT 2025"] and labels["donations"] == ["Goodwill donation receipt"]
    assert all("Lunch" not in t for v in labels.values() for t in v)
    assert [m["from"] for m in r["missing"]] == ["Vanguard"]                     # came in 2024, not yet in 2025
    z = cl.get("/api/taxes/2025/zip")
    assert z.headers["content-type"] == "application/zip"
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert "README.txt" in names and any(n.endswith("W2 Acme.pdf") for n in names)
    readme = zipfile.ZipFile(io.BytesIO(z.content)).read("README.txt").decode()
    assert "Vanguard" in readme and "check" in readme.lower()


# ---------------------------------------------------------------- 4 leases
def test_units_and_rent_roll(cl):
    pid = cl.post("/api/properties", json={"name": "Duplex", "folders": "T10p/Duplex"}).json()["id"]
    lease = _file("T10p/Duplex/Lease Unit B Smith.pdf", b"%PDF lease", title="Lease - Unit B - J. Smith", doc_type="lease",
                  doc_date="2026-01-01", expires=(date.today() + timedelta(days=45)).isoformat())
    _file("T10p/Duplex/rent-b-march.pdf", b"%PDF r", title="Rent receipt Unit B March", doc_type="rent receipt", doc_date=f"{date.today().year}-03-02", amount=1200)
    _file("T10p/Duplex/rent-a-march.pdf", b"%PDF r2", title="Rent receipt Unit A March", doc_type="rent receipt", doc_date=f"{date.today().year}-03-03", amount=1100)
    f = cl.post(f"/api/properties/{pid}/units/find").json()
    s = f["suggestions"][0]
    assert f["leases_found"] == 1 and s["name"] == "Unit B" and s["lease_item_id"] == lease and s["lease_end"]
    assert cl.post(f"/api/properties/{pid}/units", json={"name": ""}).status_code == 400
    b = cl.post(f"/api/properties/{pid}/units", json={**{k: s[k] for k in ("name", "lease_start", "lease_end", "lease_item_id")}, "tenant": "J. Smith", "rent": "$1,200"}).json()
    a = cl.post(f"/api/properties/{pid}/units", json={"name": "Unit A", "rent": 1100}).json()
    assert float(b["rent"]) == 1200.0
    u = cl.get(f"/api/properties/{pid}/units").json()
    roll = u["rent_roll"]
    assert roll["units"][str(b["id"])][2] == 1200.0 and roll["units"][str(a["id"])][2] == 1100.0 and u["monthly_rent"] == 2300.0
    ending = [x for x in u["units"] if x["ending"]]
    assert [x["name"] for x in ending] == ["Unit B"]
    assert cl.post(f"/api/properties/{pid}/units/find").json()["leases_found"] == 0      # already added
    dl = cl.get("/api/deadlines").json()
    assert any(x["source"] == "lease" and "Unit B" in x["title"] for x in dl)


# ---------------------------------------------------------------- 5 expiry
def test_expiry_dates_and_kinds():
    from onenas import expiry
    assert expiry.find_expiry("Passport No 123 Date of Expiration: 14 Mar 2031", date(2021, 3, 15)) == date(2031, 3, 14)
    assert expiry.find_expiry("EXP 03/2029") == date(2029, 3, 31)
    assert expiry.find_expiry("Valid thru 2028-06-30") == date(2028, 6, 30)
    assert expiry.find_expiry("Limited warranty ends on January 5, 2027") == date(2027, 1, 5)
    assert expiry.find_expiry("Issued 01/02/2020", date(2020, 1, 2)) is None
    assert expiry.kind_of({"title": "US Passport"})[0:2] == ("passport", "Passport expires") and expiry.kind_of({"title": "US Passport"})[2] == 180
    assert expiry.kind_of({"title": "Geico auto policy declarations"})[0] == "insurance"


def test_expiry_backfill_and_alerts(cl):
    from onenas import db, expiry
    soon = date.today() + timedelta(days=150)
    pid = _file("T10x/passport.pdf", b"%PDF p", title="Passport", text_content=f"PASSPORT  Date of expiry {soon:%m/%d/%Y}", doc_date="2021-01-01")
    with db.connect() as c:
        assert expiry.backfill(c) >= 1
        assert c.execute("SELECT expires FROM items WHERE id = %s", (pid,)).fetchone()["expires"] == soon
        msgs = expiry.alerts(c)
        assert any("Passport expires in 150 days" in m[0] for m in msgs)
        assert expiry.alerts(c) == []                                               # once per stage


# ---------------------------------------------------------------- 6 inventory
def test_home_inventory(cl):
    rec = _file("T10i/tv-receipt.pdf", b"%PDF tv", title="Receipt - LG OLED TV", correspondent="Best Buy", amount=1499.99, doc_date="2025-11-28",
                text_content="LG OLED65C4 Serial Number: 412ABC9876 Model: OLED65C4PUA")
    pre = cl.get(f"/api/inventory/from/{rec}").json()
    assert pre["name"] == "LG OLED TV" and pre["brand"] == "Best Buy" and float(pre["price"]) == 1499.99 and pre["serial"] == "412ABC9876" and pre["files"] == [rec]
    assert cl.post("/api/inventory", json={"name": ""}).status_code == 400
    it = cl.post("/api/inventory", json={**pre, "category": "Electronics", "room": "Living room",
                                         "warranty_until": (date.today() + timedelta(days=20)).isoformat()}).json()
    cl.post("/api/inventory", json={"name": "Drill", "price": "199", "category": "Tools"})
    lst = cl.get("/api/inventory").json()
    assert lst["total"] == 1698.99 and lst["missing_receipts"] == 1 and lst["items"][0]["file_rows"][0]["id"] == rec
    assert "412ABC9876" in cl.get("/api/inventory/export.csv").text
    z = zipfile.ZipFile(io.BytesIO(cl.get("/api/inventory/claim.zip").content))
    assert "Home inventory.csv" in z.namelist() and any(n.endswith("tv-receipt.pdf") for n in z.namelist())
    assert any(x["source"] == "inventory" for x in cl.get("/api/deadlines").json())
    assert cl.put(f"/api/inventory/{it['id']}", json={"files": ["x"]}).status_code == 400


# ---------------------------------------------------------------- 7 locked folders
def test_locked_folders(cl):
    from onenas import db, scanner
    sec = _file("T10l/Vault/passport-scan.pdf", b"%PDF secret", text_content="passport number 99887766")
    _file("T10l/Open/note.txt", b"hello", text_content="hello passport")
    assert cl.get("/api/search?q=99887766").json()["total"] == 1
    sh = cl.post("/api/shares", json={"item_id": sec}).json()
    r = cl.post("/api/locked", json={"path": "T10l/Vault"}).json()
    assert r["folders"] == ["T10l/Vault"] and r["forgot"] == 1
    assert cl.get("/api/search?q=99887766").json()["total"] == 0                    # gone from the index
    assert cl.get(sh["url"].split("testserver")[-1]).status_code == 404               # its share link ended
    with db.connect() as c:
        scanner.scan(c, "T10l")
        assert not c.execute("SELECT 1 FROM items WHERE path LIKE 'T10l/Vault/%'").fetchone()   # and stays out
    fold = {f["name"]: f for f in cl.get("/api/browse?path=T10l").json()["folders"]}
    assert fold["Vault"]["locked"] is True and fold["Open"]["locked"] is False
    assert cl.get("/api/locked/list?path=T10l/Vault").status_code == 423              # needs the password
    assert cl.post("/api/locked/open", json={"password": "wrong"}).status_code == 403
    assert cl.post("/api/locked/open", json={"password": GOOD}).status_code == 200
    lst = cl.get("/api/locked/list?path=T10l/Vault").json()
    assert [f["name"] for f in lst["files"]] == ["passport-scan.pdf"]
    assert cl.get("/api/locked/file?path=T10l/Vault/passport-scan.pdf").content == b"%PDF secret"
    assert cl.get("/api/locked/file?path=T10l/Open/note.txt").status_code == 404     # only inside locked folders
    assert cl.get("/api/locked/list?path=T10l/Vault/../../..").status_code == 404
    assert cl.post("/api/fs/trash", json={"folders": ["T10l/Vault"]}).json()["errors"]
    assert cl.post("/api/shares", json={"path": "T10l/Vault"}).status_code == 400
    cl.post("/api/locked/close")
    assert cl.get("/api/locked/list?path=T10l/Vault").status_code == 423
    # other accounts never see it
    from onenas import auth
    cl.post("/api/accounts", json={"name": "Ed", "password": "Another-Good-Pass-77", "role": "editor"})
    auth.reset_limits()
    ed = _tc(); ed.post("/api/login", json={"name": "Ed", "password": "Another-Good-Pass-77"})
    assert "Vault" not in [f["name"] for f in ed.get("/api/browse?path=T10l").json()["folders"]]
    assert ed.get("/api/locked/list?path=T10l/Vault").status_code == 403
    assert cl.post("/api/locked/remove", json={"path": "T10l/Vault", "password": GOOD}).json()["folders"] == []


def test_locked_share_refused(cl):
    _file("T10m/Vault/a.pdf")
    cl.post("/api/locked", json={"path": "T10m/Vault"})
    assert cl.post("/api/shares", json={"path": "T10m/Vault"}).status_code == 400


# ---------------------------------------------------------------- 8 ask one folder
def test_ask_one_folder(cl):
    from addon_ai import ask
    from onenas import db
    _file("T10a/Gastonia/roof.pdf", b"%PDF r", title="Roof repair invoice", text_content="roof repair invoice", amount=4200, doc_date="2026-05-01")
    _file("T10a/Home/roof.pdf", b"%PDF h", title="Roof repair invoice", text_content="roof repair invoice", amount=9000, doc_date="2026-05-01")
    with db.connect() as c:
        t_all = ask.totals(c, "how much did I spend on the roof")
        t_one = ask.totals(c, "how much did I spend on the Gastonia roof", "T10a/Gastonia")
        t_any = ask.totals(c, "how much did I spend", "T10a/Gastonia")
    assert t_all["sum"] == 13200.0 and t_one["sum"] == 4200.0 and t_any["sum"] == 4200.0


# ---------------------------------------------------------------- 9 weekly email
def test_weekly_email(cl, monkeypatch):
    from datetime import datetime
    from onenas import config, db, mailer, notify
    sent = []
    monkeypatch.setattr(mailer, "send", lambda to, subj, body: sent.append((to, subj, body)))
    monkeypatch.setattr(mailer, "ready", lambda: True)
    _file("T10w/new.pdf", b"%PDF n", title="New bill", expires=(date.today() + timedelta(days=5)).isoformat(), amount=42)
    monday = datetime(2026, 12, 21, 8, 0)
    with db.connect() as c:
        assert notify.weekly(c, now=monday) is False                                    # off by default
        monkeypatch.setattr(config, "WEEKLY_EMAIL", True)
        monkeypatch.setattr(config, "WEEKLY_EMAIL_TO", "me@example.org")
        assert notify.weekly(c, now=datetime(2026, 12, 22, 8)) is False                 # not Monday
        assert notify.weekly(c, now=monday) is True and notify.weekly(c, now=monday) is False   # once a week
    to, subj, body = sent[0]
    assert to == "me@example.org" and "New this week: 1 file" in body and "New bill" in body and "Space:" in body
    assert cl.post("/api/weekly/send").status_code == 200 and len(sent) == 2
    assert "Coming up" in cl.get("/api/weekly/preview").json()["text"]


# ---------------------------------------------------------------- 10 similar photos
def _photo(rel, seed, blur=0, size=(800, 600), shift=0):
    import cv2
    import numpy as np
    rng = np.random.default_rng(seed)
    img = np.zeros((size[1], size[0], 3), np.uint8)
    for _ in range(25):
        x, y = rng.integers(0, size[0]), rng.integers(0, size[1])
        cv2.circle(img, (int(x) + shift, int(y)), int(rng.integers(20, 120)), tuple(int(v) for v in rng.integers(0, 255, 3)), -1)
    if blur:
        img = cv2.GaussianBlur(img, (0, 0), blur)
    ok, buf = cv2.imencode(".jpg", img)
    return _file(rel, buf.tobytes(), hash=f"h-{rel}")


def test_similar_photos(cl):
    from onenas import db, similar
    sharp = _photo("T10s/burst-1.jpg", 1)
    blurry = _photo("T10s/burst-2.jpg", 1, blur=4)
    shifted = _photo("T10s/burst-3.jpg", 1, shift=3)
    other = _photo("T10s/other.jpg", 99)
    with db.connect() as c:
        assert similar.compute_batch(c) >= 4
    g = cl.get("/api/similar").json()
    assert g["total"] == 1
    grp = g["groups"][0]
    assert {p["id"] for p in grp["photos"]} == {sharp, blurry, shifted} and grp["best"] != blurry
    assert other not in {p["id"] for p in grp["photos"]}
    assert cl.post("/api/similar/keep", json={"keep": grp["best"], "remove": [grp["best"]]}).status_code == 400
    r = cl.post("/api/similar/keep", json={"keep": grp["best"], "remove": [p["id"] for p in grp["photos"] if p["id"] != grp["best"]]}).json()
    assert r["trashed"] == 2 and cl.get("/api/similar").json()["total"] == 0
