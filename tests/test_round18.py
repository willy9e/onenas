"""0.18: speed (compression, versioned files) and the 0.18 features."""
import re

import pytest

from conftest import client, reset_db


@pytest.fixture()
def cl():
    reset_db()
    return client(addons=())


def test_page_names_files_by_hash_and_compresses(cl):
    r = cl.get("/login")
    m = re.search(r'/static/app\.css\?v=([0-9a-f]{12})', r.text)       # (the .js files are built, not in git)
    assert m, r.text[:500]
    js = cl.get(f"/static/app.css?v={m[1]}", headers={"Accept-Encoding": "gzip"})
    assert js.status_code == 200
    assert "immutable" in js.headers["cache-control"]
    assert js.headers.get("content-encoding") == "gzip"
    plain = cl.get("/static/app.css", headers={"Accept-Encoding": "identity"})
    assert plain.headers.get("content-encoding") is None and plain.headers["cache-control"] == "no-cache"
    assert len(plain.content) > 1000


def test_pictures_and_ranges_left_alone(cl):
    r = cl.get("/static/brand/icon-192.png", headers={"Accept-Encoding": "gzip"})
    assert r.headers.get("content-encoding") is None
    assert "max-age=604800" in r.headers["cache-control"]
    css = cl.get("/static/app.css", headers={"Accept-Encoding": "gzip", "Range": "bytes=0-99"})
    assert css.status_code == 206 and css.headers.get("content-encoding") is None


# ---------------------------------------------------------------- helpers
import io
import json
import os
import shutil
import time
from datetime import date, timedelta

OTHER = "Another-Strong-Pass-88"


@pytest.fixture()
def nas():
    from onenas import config
    for n in os.listdir(config.DATA_ROOT) if os.path.isdir(config.DATA_ROOT) else []:
        if n.startswith(("R18", "Users", "_to_delete")):
            shutil.rmtree(os.path.join(config.DATA_ROOT, n), ignore_errors=True)
    return config.DATA_ROOT


def _file(rel, body=b"x", **cols):
    from onenas import config, db
    full = os.path.join(config.DATA_ROOT, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    open(full, "wb").write(body)
    keys = ["path", "name", "ext", "status", "size", *cols]
    vals = [rel, os.path.basename(rel), os.path.splitext(rel)[1].lower(), "done", len(body), *cols.values()]
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(keys)}) VALUES ({', '.join(['%s'] * len(keys))}) "
                         "ON CONFLICT (path) DO UPDATE SET status='done' RETURNING id", vals).fetchone()["id"]


def _jpeg(color="red", size=(64, 48)):
    from PIL import Image
    b = io.BytesIO(); Image.new("RGB", size, color).save(b, "JPEG"); return b.getvalue()


def _signin(name):
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


# ---------------------------------------------------------------- speed: the same answers, faster
def test_counts_folders_and_filters_stay_right(cl, nas):
    a = _file("R18/A/one.pdf", b"1" * 10, category="Bills")
    _file("R18/A/two.pdf", b"2" * 20, category="Bills")
    _file("R18/B/three.txt", b"3" * 30)
    st = cl.get("/api/stats").json()
    assert st["totals"]["n"] == 3 and int(st["totals"]["bytes"]) == 60
    assert {c["category"]: c["n"] for c in st["categories"]} == {"Bills": 2, "(untagged)": 1}
    top = cl.get("/api/browse?path=R18").json()
    assert {f["name"]: f["files"] for f in top["folders"]} == {"A": 2, "B": 1}
    # a change shows straight away (the kept folder totals notice it)
    _file("R18/B/four.txt", b"4")
    assert {f["name"]: f["files"] for f in cl.get("/api/browse?path=R18").json()["folders"]}["B"] == 2
    files = cl.get("/api/browse?path=R18/A").json()["files"]
    assert sorted(f["name"] for f in files) == ["one.pdf", "two.pdf"]
    f = cl.get("/api/facets").json()
    assert {x["v"]: x["n"] for x in f["category"]}["Bills"] == 2 and sum(x["n"] for x in f["kind"]) == 4
    assert cl.get("/api/facets?q=one").json()["kind"] == [{"v": "pdf", "n": 1}]
    assert cl.get("/api/search?sort=newest").json()["total"] == 4
    assert a


def test_memo_keeps_until_files_change(cl, nas, monkeypatch):
    from onenas import db, memo
    monkeypatch.setenv("ONENAS_MEMO", "1")
    calls = []
    with db.connect() as c:
        make = lambda: calls.append(1) or len(calls)
        assert memo.get(c, "t", make) == 1 and memo.get(c, "t", make) == 1
        _file("R18/memo.txt")
        assert memo.get(c, "t", make) == 2          # the file table changed


def test_service_worker_is_served_from_the_top(cl):
    r = cl.get("/sw.js")
    assert r.status_code == 200 and r.headers["service-worker-allowed"] == "/" and "onenas-offline" in r.text


# ---------------------------------------------------------------- people
def _fake_faces(monkeypatch, plan):
    """faces.detect returns, for each photo's name, the faces in `plan` (vectors given as lists)."""
    from onenas import faces
    import math
    def unit(v):
        n = math.sqrt(sum(x * x for x in v)); return [x / n for x in v]
    monkeypatch.setattr(faces, "available", lambda: True)
    monkeypatch.setattr(faces, "_open", lambda p: os.path.basename(p))
    monkeypatch.setattr(faces, "detect", lambda img: [{"box": [0.2, 0.2, 0.3, 0.3], "score": 0.95, "vec": unit(v)} for v in plan.get(img, [])])


def _vec(seed, noise=0.0):
    import random
    r = random.Random(seed); base = [r.uniform(-1, 1) for _ in range(128)]
    if noise:
        n = random.Random(seed * 31 + int(noise * 1000))
        base = [x + n.uniform(-noise, noise) for x in base]
    return base


def test_people(cl, nas, monkeypatch):
    from onenas import db, faces
    anna, ben = _vec(1), _vec(2)
    plan = {"a1.jpg": [anna], "a2.jpg": [_vec(1, 0.15)], "a3.jpg": [_vec(1, 0.2), ben], "b1.jpg": [_vec(2, 0.1)], "b2.jpg": [_vec(2, 0.15)]}
    ids = {n: _file(f"R18/Photos/{n}", _jpeg()) for n in plan}
    _fake_faces(monkeypatch, plan)
    with db.connect() as c:
        assert faces.next_batch(c, n=50) >= 5
        assert faces.next_batch(c, n=50) == 0                       # each photo is looked at once
    d = cl.get("/api/people").json()
    assert d["faces"] == 6 and d["available"]
    assert sorted(p["photos"] for p in d["people"]) == [3, 3]       # Anna in a1-a3, Ben in a3, b1, b2
    pa = next(p for p in d["people"] if any(ph["id"] == ids["a1.jpg"] for ph in cl.get(f"/api/people/{p['id']}").json()["photos"]))
    assert cl.put(f"/api/people/{pa['id']}", json={"name": "Anna"}).status_code == 200
    # search by person, and the name in suggestions
    s = cl.get(f"/api/search?person={pa['id']}").json()
    assert {r["id"] for r in s["results"]} == {ids["a1.jpg"], ids["a2.jpg"], ids["a3.jpg"]}
    assert cl.get("/api/suggest?q=ann").json()["people"] == [{"id": pa["id"], "name": "Anna"}]
    # faces in one photo, and correcting one
    inphoto = cl.get(f"/api/items/{ids['a3.jpg']}/faces").json()
    assert len(inphoto) == 2 and {f["name"] for f in inphoto} == {"Anna", None}
    ben_face = next(f for f in inphoto if f["name"] is None)
    assert cl.post(f"/api/faces/{ben_face['id']}", json={"name": "Ben"}).json()["ok"]
    names = {p["name"] for p in cl.get("/api/people?all=1").json()["people"]}
    assert {"Anna", "Ben"} <= names
    # merge, and a name that's taken
    pb = next(p for p in cl.get("/api/people?all=1").json()["people"] if p["name"] == "Ben")
    assert cl.put(f"/api/people/{pb['id']}", json={"name": "Anna"}).status_code == 409
    assert cl.post(f"/api/people/{pb['id']}/merge", json={"into": pa["id"]}).json()["id"] == pa["id"]
    assert cl.get(f"/api/people/{pa['id']}").json()["total"] == 5
    # the face picture is cut from the photo
    r = cl.get(f"/api/faces/{inphoto[0]['id']}/thumb")
    assert r.status_code == 200 and r.headers["content-type"] == "image/webp"


def test_face_models_load_if_present(monkeypatch):
    """The real models (when this machine has them): they load and find nothing in a blank picture."""
    from onenas import faces
    d = os.environ.get("FACE_MODELS_TEST", "/tmp/fm")
    if not os.path.isfile(os.path.join(d, faces.DETECT)):
        pytest.skip("face models not downloaded here")
    monkeypatch.setattr(faces, "MODELS", d)
    monkeypatch.setattr(faces, "_models", None)
    import numpy as np
    assert faces.detect(np.full((480, 640, 3), 200, dtype=np.uint8)) == []


# ---------------------------------------------------------------- albums and sharing
def test_albums_and_sharing(cl, nas):
    assert cl.post("/api/accounts", json={"name": "Kid", "password": OTHER, "folders": "R18/Kid"}).status_code == 200
    kid_id = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Kid")
    os.makedirs(os.path.join(nas, "R18/Kid"), exist_ok=True)
    beach = _file("R18/Trips/beach.jpg", _jpeg("blue"))
    hike = _file("R18/Trips/hike.jpg", _jpeg("green"))
    r = cl.post("/api/albums", json={"name": "Summer", "items": [beach, hike]}).json()
    aid = r["id"]
    lst = cl.get("/api/albums").json()
    assert lst[0]["name"] == "Summer" and lst[0]["files"] == 2 and lst[0]["mine"]
    smart = cl.post("/api/albums", json={"name": "Trips", "smart": {"folder": "R18/Trips"}}).json()["id"]
    assert cl.get(f"/api/albums/{smart}").json()["total"] == 2
    assert cl.post("/api/albums", json={"name": "Empty smart", "smart": {}}).status_code == 400
    # the kid can't see the photos (outside their folder) until the album is shared
    kid = _signin("Kid")
    assert kid.get(f"/api/thumb/{beach}").status_code == 404
    assert kid.get(f"/api/albums/{aid}").status_code == 404
    assert cl.put(f"/api/albums/{aid}/share", json={"users": [kid_id]}).json()["users"] == [kid_id]
    page = kid.get(f"/api/albums/{aid}").json()
    assert page["total"] == 2 and page["album"]["shared_by"] == "the owner" and not page["album"]["mine"]
    assert kid.get(f"/api/albums/{aid}/thumb/{beach}").status_code == 200
    assert kid.get(f"/api/albums/{aid}/file/{beach}").status_code == 200
    assert kid.get(f"/api/thumb/{beach}").status_code == 404           # still not through the normal way
    other = _file("R18/Private/secret.jpg", _jpeg())
    assert kid.get(f"/api/albums/{aid}/thumb/{other}").status_code == 404   # only what's in the album
    assert kid.put(f"/api/albums/{aid}", json={"name": "Mine now"}).status_code == 403
    assert kid.get("/api/shared").json()["albums"][0]["id"] == aid
    # the kid's own album, and taking things out
    k_aid = kid.post("/api/albums", json={"name": "Kid's"}).json()["id"]
    assert kid.get("/api/albums").status_code == 200 and {a["id"] for a in kid.get("/api/albums").json()} == {aid, k_aid}
    assert cl.put(f"/api/albums/{aid}", json={"remove": [hike]}).json()["ok"]
    assert cl.get(f"/api/albums/{aid}").json()["total"] == 1
    assert cl.delete(f"/api/albums/{aid}").json()["ok"] and kid.get(f"/api/albums/{aid}").status_code == 404


def test_shared_folders(cl, nas):
    from onenas import config
    assert cl.post("/api/accounts", json={"name": "Mom", "password": OTHER, "role": "editor"}).status_code == 200
    assert cl.post("/api/accounts", json={"name": "Dad", "password": OTHER, "role": "viewer"}).status_code == 200
    dad_id = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Dad")
    home = f"{config.HOMES_FOLDER}/Mom"
    recipe = _file(f"{home}/Recipes/pie.txt", b"apple pie")
    mom, dad = _signin("Mom"), _signin("Dad")
    assert dad.get(f"/api/items/{recipe}").status_code == 404          # Mom's home is hers
    assert mom.post("/api/shared/folders", json={"path": f"{home}/Recipes", "users": [dad_id]}).json()["shared_with"] == [dad_id]
    dad = _signin("Dad")
    assert dad.get(f"/api/items/{recipe}").status_code == 200
    assert recipe in {r["id"] for r in dad.get("/api/search?q=pie").json()["results"]}
    assert dad.get(f"/api/browse?path={home}/Recipes").json()["files"][0]["id"] == recipe
    sh = dad.get("/api/shared").json()
    assert sh["folders"][0]["path"] == f"{home}/Recipes" and sh["folders"][0]["shared_by"] == "Mom"
    other = _file(f"{home}/Diary/day.txt", b"private")
    assert dad.get(f"/api/items/{other}").status_code == 404          # only the shared folder
    sid = mom.get("/api/shared").json()["mine"][0]["id"]
    assert mom.delete(f"/api/shared/folders/{sid}").json()["ok"]
    assert _signin("Dad").get(f"/api/items/{recipe}").status_code == 404


# ---------------------------------------------------------------- when the NAS will be full
def test_forecast(cl):
    from onenas import analytics, db
    today = date(2026, 12, 1)
    with db.connect() as c:
        c.execute("DELETE FROM storage_history")
        assert analytics.forecast(c)["days_left"] is None
        for i in range(30):
            d = date.today() - timedelta(days=29 - i)
            c.execute("INSERT INTO storage_history (day, used, total, files) VALUES (%s, %s, %s, 1)",
                      (d, 500_000_000_000 + i * 2_000_000_000, 600_000_000_000))
        f = analytics.forecast(c, today=today)
    assert abs(f["per_day"] - 2_000_000_000) < 1000 and 20 <= f["days_left"] <= 22
    assert f["full_on"] == (today + timedelta(days=f["days_left"])).isoformat()
    assert cl.get("/api/storage/forecast").json()["days"] == 30
    assert "forecast" in cl.get("/api/analytics").json()


# ---------------------------------------------------------------- alerts to more than one place
def test_alerts_go_to_every_channel(cl, monkeypatch):
    from onenas import config, mailer, notify
    sent = []
    class R:
        status_code = 200; text = "ok"
    monkeypatch.setattr(notify.requests, "post", lambda url, **k: sent.append(url) or R())
    monkeypatch.setattr(mailer, "ready", lambda: True)
    monkeypatch.setattr(mailer, "send", lambda to, subj, body: sent.append(f"mailto:{to}"))
    for k, v in {"NOTIFY_PROVIDER": "ntfy", "NOTIFY_URL": "https://ntfy.sh/one", "NOTIFY_TOKEN": "", "NTFY_URL": "https://ntfy.sh/two",
                 "PUSHOVER_TOKEN": "t", "PUSHOVER_USER": "u", "NOTIFY_EMAIL": "me@example.com"}.items():
        monkeypatch.setattr(config, k, v)
    notify.send("Test", "Hello")
    assert sent == ["https://ntfy.sh/one", "https://ntfy.sh/two", "https://api.pushover.net/1/messages.json", "mailto:me@example.com"]
    # one failing doesn't stop the others, and isn't an error while another works
    def flaky(url, **k):
        if "two" in url:
            raise notify.requests.ConnectionError("down")
        sent.append(url); return R()
    sent.clear(); monkeypatch.setattr(notify.requests, "post", flaky)
    notify.send("Test", "Hello")
    assert "https://ntfy.sh/one" in sent and "mailto:me@example.com" in sent
    assert cl.put("/api/settings", json={"notify_email": "not an address"}).status_code == 400
    assert cl.put("/api/settings", json={"ntfy_url": "ftp://x"}).status_code == 400


# ---------------------------------------------------------------- folders holding the same files
def test_folder_pairs(cl, nas):
    from onenas import config
    for name in ("a", "b", "c"):
        _file(f"R18/Phone/{name}.jpg", name.encode() * 50, hash=f"h-{name}")
        _file(f"R18/Backup/Phone/{name}.jpg", name.encode() * 50, hash=f"h-{name}")
    _file("R18/Backup/Phone/only-here.jpg", b"z" * 50, hash="h-z")
    d = cl.get("/api/duplicates/folders").json()["pairs"]
    p = next(x for x in d if {x["a"], x["b"]} == {"R18/Phone", "R18/Backup/Phone"})
    assert p["files"] == 3 and p["bytes"] == 150
    inside_phone = p["a_inside_b"] if p["a"] == "R18/Phone" else p["b_inside_a"]
    assert inside_phone
    r = cl.post("/api/duplicates/folders/resolve", json={"keep": "R18/Phone", "remove": "R18/Backup/Phone"}).json()
    assert len(r["moved"]) == 3 and not r["failed"]
    assert os.path.exists(os.path.join(config.DATA_ROOT, "R18/Backup/Phone/only-here.jpg"))
    assert cl.post("/api/duplicates/folders/resolve", json={"keep": "R18/Phone", "remove": "R18/Phone"}).status_code == 400


# ---------------------------------------------------------------- the Document editor add-on
@pytest.fixture()
def de(tmp_path, monkeypatch, nas):
    reset_db()
    monkeypatch.setenv("STATE_DIR", str(tmp_path))
    c = client(addons=("docedit",))
    return c


def test_docedit_signs_and_saves(de, tmp_path, monkeypatch):
    import base64
    import hashlib
    import hmac
    from addon_docedit import docedit
    from onenas import db
    assert (tmp_path / "docedit.env").read_text().startswith("JWT_SECRET=")       # made when added
    req = json.loads((tmp_path / "addons-services.json").read_text())
    assert req["ids"] == ["docedit"] and (tmp_path / "addons-request").exists()  # the updater is asked to start it
    doc = _file("R18/Docs/plan.docx", b"PK old version", hash="old")
    cfg = de.get(f"/api/docedit/config/{doc}").json()
    c = cfg["config"]
    assert c["documentType"] == "word" and c["editorConfig"]["mode"] == "edit" and cfg["editable"]
    head, body, sig = c["token"].split(".")
    secret = docedit.secret()
    want = base64.urlsafe_b64encode(hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()).rstrip(b"=").decode()
    assert sig == want
    # the server fetches the file with the signed link; a changed signature is refused
    url = c["document"]["url"].replace(docedit.SELF, "")
    assert de.get(url).content == b"PK old version"
    assert de.get(url.replace("&s=", "&s=0")).status_code == 403
    # the server reports the edited file: it's fetched, written, and the old one kept as a version
    monkeypatch.setattr(docedit, "_fetch_edited", lambda u: b"PK new version")
    from onenas import versions
    kept = []
    monkeypatch.setattr(versions, "_keep_now", lambda conn, it: kept.append(it["path"]) or True)
    cb = c["editorConfig"]["callbackUrl"].replace(docedit.SELF, "")
    payload = {"key": c["document"]["key"], "status": 2, "url": "http://x/office/cache/files/out.docx", "users": ["owner"]}
    bad = de.post(cb, json={**payload, "token": docedit.jwt_sign(payload)[:-3] + "abc"})
    assert bad.status_code == 403
    assert de.post(cb, json={**payload, "token": docedit.jwt_sign(payload)}).json() == {"error": 0}
    from onenas import config
    assert open(os.path.join(config.DATA_ROOT, "R18/Docs/plan.docx"), "rb").read() == b"PK new version"
    assert kept == ["R18/Docs/plan.docx"]
    with db.connect() as cc:
        assert cc.execute("SELECT status FROM items WHERE id = %s", (doc,)).fetchone()["status"] == "new"
    # still open: status 1 changes nothing
    p1 = {"key": c["document"]["key"], "status": 1}
    assert de.post(cb, json={**p1, "token": docedit.jwt_sign(p1)}).json() == {"error": 0}
    # old formats open read-only, with a converted copy offered
    old = _file("R18/Docs/old.doc", b"\xd0\xcf old")
    o = de.get(f"/api/docedit/config/{old}").json()
    assert not o["editable"] and o["convert_to"] == "docx"
    assert de.get(f"/api/docedit/config/{_file('R18/Docs/song.mp3')}").status_code == 400
    # the editor's own pages are behind sign-in; with no server running, a clear 503
    assert de.get("/office/web-apps/apps/api/documents/api.js").status_code == 503
    from fastapi.testclient import TestClient
    from onenas import api
    assert TestClient(api.app).get("/office/web-apps/apps/api/documents/api.js", follow_redirects=False).status_code in (302, 307)


def test_docedit_viewer_only_views(de, nas):
    doc = _file("R18/Docs/view.xlsx", b"PK")
    assert de.post("/api/accounts", json={"name": "Viewer", "password": OTHER, "role": "viewer"}).status_code == 200
    v = _signin("Viewer")
    o = v.get(f"/api/docedit/config/{doc}").json()
    assert o["config"]["editorConfig"]["mode"] == "view" and not o["config"]["document"]["permissions"]["edit"]
    assert v.post(f"/api/docedit/convert/{doc}").status_code == 403
