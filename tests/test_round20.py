"""0.20: picture search, upload links, sending from a phone, holding after a mass change, task controls,
automations and reminders, PDF tools, moving to a new NAS, and the Library with its player."""
import io
import json
import os
import shutil
import subprocess
import time
import zipfile

import pytest

from conftest import ROOT, client, reset_db

NAS = "/tmp/nas2"
FF = shutil.which("ffmpeg")


@pytest.fixture()
def cl():
    from onenas import tasks
    reset_db()
    tasks._control = dict(tasks.CONTROL)
    for d in ("R20", "Movies", "TV Shows", "Books", "Audiobooks", "_to_delete/R20"):
        shutil.rmtree(f"{NAS}/{d}", ignore_errors=True)
    os.makedirs(f"{NAS}/R20", exist_ok=True)
    os.makedirs("/tmp/onenas-state", exist_ok=True)
    yield client(addons=())
    tasks._control = dict(tasks.CONTROL)


def _put(rel, data=b"x", **cols):
    from onenas import db, scanner
    os.makedirs(os.path.dirname(f"{NAS}/{rel}"), exist_ok=True)
    with open(f"{NAS}/{rel}", "wb") as f:
        f.write(data)
    with db.connect() as c:
        i = scanner.index_one(c, rel)
        cols = {"status": "done", **cols}
        c.execute(f"UPDATE items SET {', '.join(k + ' = %s' for k in cols)} WHERE id = %s", [*cols.values(), i])
    return i


def _one(sql, *a):
    from onenas import db
    with db.connect() as c:
        return c.execute(sql, a).fetchone()


def _anon():
    from fastapi.testclient import TestClient
    from onenas.api import app
    return TestClient(app)


# ---------------------------------------------------------------- picture search
def test_words_become_the_numbers_clip_expects():
    from onenas import pictures
    assert pictures.tokens("a photo of a cat") == [49406, 320, 1125, 539, 320, 2368, 49407]
    assert pictures.tokens("Hello  World!") == [49406, 3306, 1002, 256, 49407]
    assert len(pictures.tokens("word " * 200)) == 77


def test_photos_are_found_by_whats_in_them(cl, monkeypatch):
    from PIL import Image
    from onenas import config, db, pictures
    monkeypatch.setattr(config, "PICTURE_SEARCH", True)
    monkeypatch.setattr(pictures, "ready", lambda: True)
    axis = {"red": 0, "green": 1, "blue": 2}

    def vec(k):
        v = [0.0] * 512
        v[k] = 1.0
        return v
    monkeypatch.setattr(pictures, "image_vectors", lambda ims: [vec(max(range(3), key=im.resize((1, 1)).getpixel((0, 0)).__getitem__)) for im in ims])
    monkeypatch.setattr(pictures, "text_vector", lambda q: vec(axis.get(q, 9)))
    ids = {}
    for name in axis:
        b = io.BytesIO(); Image.new("RGB", (300, 200), name).save(b, "JPEG")
        ids[name] = _put(f"R20/{name}.jpg", b.getvalue())
    bad = _put("R20/broken.jpg", b"not a photo")
    with db.connect() as c:
        assert pictures.next_batch(c) == 4 and pictures.next_batch(c) == 0
    assert _one("SELECT embedding FROM image_vectors WHERE item_id = %s", bad)["embedding"] is None
    r = cl.get("/api/pictures/search?q=green").json()
    assert [x["id"] for x in r["items"]] == [ids["green"]]
    assert cl.get("/api/pictures/search?q=nothing").json()["items"] == []        # not about any of them
    with db.connect() as c:
        c.execute("UPDATE items SET mtime = now() WHERE id = %s", (ids["red"],))   # changed: done again
        assert pictures.state(c)["left"] == 1


def test_picture_model_must_match_its_checksum(monkeypatch, tmp_path):
    from onenas import pictures

    class R:
        def raise_for_status(self): pass
        def iter_content(self, n): yield b"tampered"
        def __enter__(self): return self
        def __exit__(self, *a): pass
    monkeypatch.setenv("CLIP_MODELS", str(tmp_path))
    monkeypatch.setattr(pictures.requests, "get", lambda *a, **k: R())
    with pytest.raises(RuntimeError, match="checksum"):
        pictures.download()
    assert not pictures.ready() and not list(tmp_path.iterdir())


# ---------------------------------------------------------------- upload links and phones
def test_upload_link_adds_files_and_nothing_else(cl):
    os.makedirs(f"{NAS}/R20/Tenant", exist_ok=True)
    _put("R20/Tenant/lease.pdf", b"mine")
    r = cl.post("/api/upload-links", json={"folder": "R20/Tenant", "title": "Move-in photos", "max_mb": 1, "ask_name": True}).json()
    path = r["url"][r["url"].index("/u/"):]
    a = _anon()
    page = a.get(path)
    assert page.status_code == 200 and "Move-in photos" in page.text and "lease.pdf" not in page.text and "script-src 'self'" in page.headers["content-security-policy"]
    assert a.put(path + "/file?name=lease.pdf&who=Pat%20Lee", content=b"theirs").json()["ok"]
    assert open(f"{NAS}/R20/Tenant/Pat Lee/lease.pdf", "rb").read() == b"theirs" and open(f"{NAS}/R20/Tenant/lease.pdf", "rb").read() == b"mine"
    a.put(path + "/file?name=lease.pdf&who=Pat%20Lee", content=b"again")
    assert open(f"{NAS}/R20/Tenant/Pat Lee/lease (2).pdf", "rb").read() == b"again"
    assert a.put(path + "/file?name=..%2F..%2Fx.txt&who=Pat", content=b"x").status_code == 400
    a.put(path + "/file?name=y.txt&who=..%2F..", content=b"x")
    assert not os.path.exists(f"{NAS}/y.txt") and not os.path.exists(f"{NAS}/R20/y.txt")
    assert a.put(path + "/file?name=big.bin&who=Pat", content=b"0" * (1 << 20)).status_code == 413
    assert not [n for n in os.listdir(f"{NAS}/R20/Tenant/Pat Lee") if n.startswith(".onenas")]
    assert a.get("/api/items/1").status_code == 401
    lk = cl.get("/api/upload-links").json()[0]
    assert lk["files"] == 3 and lk["live"]
    cl.post(f"/api/upload-links/{lk['id']}/end")
    assert a.get(path).status_code == 404 and a.put(path + "/file?name=z.txt", content=b"x").status_code == 404
    assert cl.post("/api/upload-links", json={"folder": "../etc"}).status_code == 400


def test_phone_key_sends_into_one_folder(cl):
    d = cl.post("/api/phone", json={"name": "Tyler's iPhone", "folder": "R20/Phone"}).json()
    a, h = _anon(), {"Authorization": "Bearer " + d["key"]}
    r = a.post("/api/send?name=IMG_1", content=b"\xff\xd8\xffpic", headers={**h, "Content-Type": "image/jpeg"})
    assert r.status_code == 200 and os.path.exists(f"{NAS}/R20/Phone/IMG_1.jpg")
    assert a.post("/api/send", content=b"hi", headers={**h, "Content-Type": "text/plain"}).json()["name"].startswith("Note ")
    r = a.post("/api/send", files={"file": ("Oak St kitchen.HEIC", b"heic bytes", "image/heic")}, headers=h).json()     # what the Shortcut sends
    assert r["name"] == "Oak St kitchen.HEIC" and open(f"{NAS}/R20/Phone/Oak St kitchen.HEIC", "rb").read() == b"heic bytes"
    assert a.post("/api/send?name=x.txt", content=b"", headers=h).status_code == 400
    assert a.post("/api/send?name=x.txt", content=b"x", headers={"Authorization": "Bearer on_wrong"}).status_code == 401
    assert a.get("/api/items/1", headers=h).status_code == 401                      # the key does only this
    assert d["key"] not in json.dumps(cl.get("/api/phone").json())
    cl.delete(f"/api/phone/{d['id']}")
    assert a.post("/api/send?name=x.txt", content=b"x", headers=h).status_code == 401


def test_accounts_have_their_own_limits(cl):
    cl.post("/api/accounts", json={"name": "Sam", "role": "viewer", "password": "Another-Strong-Pass-88", "folders": []})
    s = _anon()
    assert s.post("/api/login", json={"name": "Sam", "password": "Another-Strong-Pass-88"}).status_code == 200
    for u in ("/api/automations", "/api/move", "/api/tasks"):
        assert s.get(u).status_code == 403, u
    assert s.post("/api/upload-links", json={"folder": "R20"}).status_code == 403 and s.post("/api/fs/folder", json={"path": "R20", "name": "x"}).status_code == 403
    assert s.post("/api/changes/hold", json={"on": False}).status_code == 403 and s.post("/api/pictures/setup").status_code == 403
    assert s.get("/api/library").status_code == 200 and s.get("/api/phone").json()["folder"] == "Users/Sam"
    assert s.post("/api/phone", json={"name": "p", "folder": "R20"}).status_code == 403
    assert s.post("/api/phone", json={"name": "p"}).json()["folder"] == "Users/Sam"


# ---------------------------------------------------------------- lots changed at once
def test_a_mass_change_holds_the_offsite_copy_until_you_say(cl, monkeypatch):
    from onenas import changes, config, db, files, offsite, offsite_files, versions
    ran = []
    monkeypatch.setattr(offsite_files, "configured", lambda: True)
    monkeypatch.setattr(offsite_files, "folders", lambda: ["R20"])
    monkeypatch.setattr(offsite, "_rclone", lambda a, **k: ran.append(a) or "")
    monkeypatch.setattr(offsite_files, "restore_check", lambda fs: {"ok": True, "checked": 0, "bad": []})
    monkeypatch.setattr(config, "MASS_CHANGE", 50)
    with db.connect() as c:
        c.execute("DELETE FROM file_events")
        c.execute("INSERT INTO file_events (kind, path) SELECT 'changed', 'R20/' || g FROM generate_series(1, 60) g")
        assert changes.watch(c) and changes.held(c)
        assert offsite_files.run(c, force=True) is None and not ran and offsite_files.status(c)["state"] == "held"
        assert versions.prune(c) == 0 and files.empty_old(c) == 0
    d = cl.get("/api/changes").json()
    assert "60 files" in d["hold"]["text"]
    assert {t["key"]: t for t in cl.get("/api/tasks").json()["tasks"]}["offsite"]["state"] in ("off", "paused")
    assert cl.post("/api/changes/hold", json={"on": False}).json()["hold"] is None
    with db.connect() as c:
        assert changes.watch(c) is None                    # the same changes don't set it off again
        assert offsite_files.run(c, force=True) is True and ran


# ---------------------------------------------------------------- pause, night, CPU
def test_pause_night_and_single_jobs(cl):
    from onenas import db, tasks
    did = []
    job = lambda: did.append(1) or 1

    def load():
        with db.connect() as c:
            tasks.load_control(c)
    assert tasks.run("faces", job) == 1
    cl.put("/api/tasks/control", json={"pause": 60}); load()
    assert tasks.run("faces", job) == 0 and tasks.run("scan", job) == 1 and cl.get("/api/tasks").json()["control"]["paused"]
    cl.put("/api/tasks/control", json={"pause": 0, "jobs": {"faces": "off"}}); load()
    assert tasks.run("faces", job) == 0 and tasks.run("thumbs", job) == 1
    cl.put("/api/tasks/control", json={"night_all": True, "jobs": {"thumbs": "auto"}}); load()
    c = tasks._control
    assert tasks.is_night(c, 23) and tasks.is_night(c, 3) and not tasks.is_night(c, 12) and tasks.why_not("thumbs") == ""
    assert bool(tasks.why_not("similar")) != tasks.is_night(c)
    assert cl.put("/api/tasks/control", json={"cpu": 33}).status_code == 400
    assert cl.put("/api/tasks/control", json={"jobs": {"backup": "off"}}).status_code == 400


def test_cpu_limit_reaches_every_thread_and_its_helpers():
    code = ("import os,threading,time,subprocess,sys\nsys.path.insert(0, sys.argv[1])\nfrom onenas import tasks\nout={}\n"
            "def f():\n time.sleep(.6); out['t']=len(os.sched_getaffinity(0)); out['p']=int(subprocess.check_output([sys.executable,'-c','import os;print(len(os.sched_getaffinity(0)))']))\n"
            "t=threading.Thread(target=f); t.start(); w=tasks.limit_cpu(50); t.join(); print(w, out['t'], out['p'])")
    if (os.cpu_count() or 1) < 2:
        pytest.skip("one core")
    import sys
    w, t, p = map(int, subprocess.check_output([sys.executable, "-c", code, os.path.join(ROOT, "app")]).split())
    assert w == t == p == max(1, round(os.cpu_count() / 2))


# ---------------------------------------------------------------- automations and reminders
def test_automation_files_tags_and_reminds(cl):
    from onenas import automations, db, expiry
    before = _put("R20/old lease.pdf", text_content="Residential lease agreement")
    body = {"name": "Leases", "match": {"field": "text", "match_type": "contains", "pattern": "lease agreement"},
            "actions": {"folder": "R20/Leases/{year}", "category": "Home", "add_tags": ["Lease"], "remind_before": 60, "note": "Send the renewal letter"}}
    assert cl.post("/api/automations/test", json=body).json()["matched"] == 1
    aid = cl.post("/api/automations", json=body).json()["id"]
    from datetime import date, timedelta
    end = date.today() + timedelta(days=70)
    new = _put("R20/scan1.pdf", text_content="LEASE AGREEMENT for 12 Oak", expires=end, doc_date=date(2026, 3, 1))
    other = _put("R20/scan2.pdf", text_content="A water bill")
    with db.connect() as c:
        assert automations.next_batch(c) == 1 and automations.next_batch(c) == 0
        assert not automations.alerts(c)
        up = [x for x in expiry.upcoming(c, 120, 0) if x["what"] == "reminder"]
    r = _one("SELECT * FROM items WHERE id = %s", new)
    assert r["path"] == "R20/Leases/2026/scan1.pdf" and os.path.exists(f"{NAS}/{r['path']}") and r["category"] == "Home" and "lease" in r["tags"]
    assert _one("SELECT path FROM items WHERE id = %s", before)["path"] == "R20/old lease.pdf"       # only what arrives later
    assert _one("SELECT path FROM items WHERE id = %s", other)["path"] == "R20/scan2.pdf"
    assert up[0]["label"] == "Send the renewal letter" and up[0]["days_left"] == 10
    assert any(x["what"] == "reminder" for x in cl.get("/api/deadlines").json())
    with db.connect() as c:
        c.execute("UPDATE items SET expires = current_date + 60 WHERE id = %s", (new,))
        got = automations.alerts(c)
        assert got[0][0] == "Send the renewal letter" and automations.alerts(c) == []
        # the AI comes later and disagrees: what the automation did stays
        res = automations.after_ai(c, new, {"category": "Finance", "tags": ["x"], "confidence": 0.9})
        assert res["category"] == "Home" and res["tags"][0] == "lease" and res["confidence"] == 0
        assert _one("SELECT count(*) AS n FROM moves")["n"] == 1
    a = cl.get("/api/automations").json()[0]
    assert a["times"] == 1 and "moved to R20/Leases/2026" in a["recent"][0]["said"]
    cl.post(f"/api/automations/{aid}/existing")
    with db.connect() as c:
        assert automations.next_batch(c) == 1
    assert _one("SELECT path FROM items WHERE id = %s", before)["path"].startswith("R20/Leases/")


def test_automation_needs_something_to_match_and_do(cl):
    bad = [{"match": {}, "actions": {"notify": True}}, {"match": {"pattern": "x"}, "actions": {}}, {"match": {"pattern": "(a+)+", "match_type": "regex"}, "actions": {"notify": True}},
           {"match": {"pattern": "x"}, "actions": {"folder": "../../etc"}}, {"match": {"category": "Nope"}, "actions": {"notify": True}}]
    assert [cl.post("/api/automations", json=b).status_code for b in bad] == [400] * 5


def test_reminder_on_one_file(cl):
    i = _put("R20/passport.jpg")
    assert cl.post(f"/api/items/{i}/reminders", json={"before_days": 30}).status_code == 400       # it has no end date
    r = cl.post(f"/api/items/{i}/reminders", json={"on_date": "2020-01-01", "text": "Renew"}).json()
    from onenas import automations, db
    with db.connect() as c:
        assert automations.alerts(c)[0][0] == "Renew"
    cl.delete(f"/api/reminders/{r[0]['id']}")
    assert cl.get(f"/api/items/{i}/reminders").json() == []


# ---------------------------------------------------------------- PDF tools
def _pdf(*words, rotate=0, size=(612, 792)):
    import pikepdf
    pdf = pikepdf.new()
    for w in words:
        pdf.add_blank_page(page_size=size)
        p = pdf.pages[-1]
        p.obj.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F=pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica)))
        p.obj.Contents = pdf.make_stream(f"BT /F 24 Tf 72 700 Td ({w}) Tj ET".encode())
        if rotate:
            p.obj.Rotate = rotate
    pdf.docinfo["/Author"] = "Secret Author"
    b = io.BytesIO(); pdf.save(b)
    return b.getvalue()


def _texts(rel):
    import pypdfium2 as pdfium
    d = pdfium.PdfDocument(f"{NAS}/{rel}")
    out = [p.get_textpage().get_text_range().strip() for p in d]
    d.close()
    return out


def _png(color, size=(60, 30)):
    import base64
    from PIL import Image
    b = io.BytesIO(); Image.new("RGBA", size, color).save(b, "PNG")
    return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()


def test_pdf_merge_reorder_turn_and_split(cl):
    from PIL import Image
    a, b = _put("R20/a.pdf", _pdf("one", "two", "three")), _put("R20/b.pdf", _pdf("four"))
    j = io.BytesIO(); Image.new("RGB", (800, 400), "white").save(j, "JPEG")
    pic = _put("R20/pic.jpg", j.getvalue())
    r = cl.post("/api/pdf/save", json={"name": "both", "pages": [{"item": a, "page": 2}, {"item": b, "page": 0, "turn": 90}, {"item": a, "page": 0}, {"item": pic, "page": 0}]}).json()
    assert r["path"] == "R20/both.pdf" and _texts("R20/both.pdf") == ["three", "four", "one", ""]
    pages = cl.get(f"/api/pdf/{r['id']}").json()["pages"]
    assert pages[1] == [792, 612] and pages[3][0] > pages[3][1]
    assert cl.get(f"/api/pdf/{r['id']}/page/1?w=200").headers["content-type"] == "image/jpeg"
    s = cl.post("/api/pdf/split", json={"item": a, "every": 2}).json()["made"]
    assert [_texts(x["path"]) for x in s] == [["one", "two"], ["three"]]
    assert cl.post("/api/pdf/save", json={"pages": [{"item": a, "page": 9}]}).status_code == 400
    assert _texts("R20/a.pdf") == ["one", "two", "three"]


def test_pdf_blackout_really_removes_whats_under_it(cl):
    a = _put("R20/ssn.pdf", _pdf("123-45-6789", "keep me"))
    r = cl.post("/api/pdf/save", json={"name": "clean", "pages": [{"item": a, "page": 0, "marks": [{"kind": "black", "x": 0.05, "y": 0.05, "w": 0.6, "h": 0.1}]}, {"item": a, "page": 1}]}).json()
    raw = open(f"{NAS}/{r['path']}", "rb").read()
    import pikepdf
    with pikepdf.open(io.BytesIO(raw)) as p:
        for o in p.objects:
            if isinstance(o, pikepdf.Stream) and o.get("/Subtype") != "/Image":
                assert b"6789" not in o.read_bytes()
        assert "/Author" not in p.docinfo
    assert _texts(r["path"]) == ["", "keep me"]
    from onenas import pdf_tools
    im = pdf_tools._page_image(raw, 0, 612)
    assert im.getpixel((120, 90)) == (0, 0, 0) and im.getpixel((120, 400)) == (255, 255, 255)


def test_pdf_blackout_leaves_no_way_back_to_the_page(cl):
    """Another page's link, or a form field shared between pages, still pointed at the page as it was."""
    import pikepdf
    from pikepdf import Array, Dictionary, Name
    pdf = pikepdf.open(io.BytesIO(_pdf("SSN 123-45-6789", "second")))
    p1, p2 = pdf.pages[0].obj, pdf.pages[1].obj
    parent = pdf.make_indirect(Dictionary(T="person", Kids=Array([])))
    f1 = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, T="ssn", V="987-65-4321", Parent=parent, P=p1, Rect=[72, 600, 200, 620], DA="/F 12 Tf 0 g"))
    f2 = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, T="name", V="Pat", Parent=parent, P=p2, Rect=[72, 600, 200, 620], DA="/F 12 Tf 0 g"))
    parent.Kids = Array([f1, f2])
    link = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Link, Rect=[0, 0, 50, 50], Dest=Array([p1, Name.Fit])))
    p1.Annots, p2.Annots = Array([f1]), Array([f2, link])
    pdf.Root.AcroForm = Dictionary(Fields=Array([parent]), DR=Dictionary(Font=Dictionary(F=p1.Resources.Font.F)))
    b = io.BytesIO(); pdf.save(b)
    a = _put("R20/form.pdf", b.getvalue())
    r = cl.post("/api/pdf/save", json={"name": "clean form", "pages": [{"item": a, "page": 0, "marks": [{"kind": "black", "x": 0, "y": 0, "w": 1, "h": 0.4}]}, {"item": a, "page": 1}]}).json()
    with pikepdf.open(f"{NAS}/{r['path']}") as p:
        for o in p.objects:
            t = o.read_bytes() if isinstance(o, pikepdf.Stream) and o.get("/Subtype") != "/Image" else b""
            assert b"6789" not in t and b"4321" not in t and b"6789" not in repr(o).encode() and b"4321" not in repr(o).encode()
    assert "second" in _texts(r["path"])[1]


@pytest.mark.parametrize("rotate", [0, 90, 180, 270])
def test_pdf_signature_lands_where_it_was_put(cl, rotate):
    from onenas import pdf_tools
    a = _put("R20/form.pdf", _pdf("Sign here", rotate=rotate))
    r = cl.post("/api/pdf/save", json={"replace": a, "pages": [{"item": a, "page": 0, "marks": [{"kind": "stamp", "image": _png((255, 0, 0, 255)), "x": 0.6, "y": 0.8, "w": 0.2, "h": 0.05}]}]})
    assert r.status_code == 200, r.text
    assert r.json()["path"] == "R20/form.pdf"
    im = pdf_tools._page_image(open(f"{NAS}/R20/form.pdf", "rb").read(), 0, 1000)
    at = lambda x, y: im.getpixel((int(x * im.width), int(y * im.height)))
    assert at(0.7, 0.825)[0] > 240 and at(0.7, 0.825)[1] < 20, at(0.7, 0.825)
    assert at(0.55, 0.825) == (255, 255, 255) and at(0.7, 0.75) == (255, 255, 255) and at(0.7, 0.9) == (255, 255, 255)
    v = cl.get(f"/api/items/{a}/versions").json()
    assert len(v) == 1                                          # the one before is kept
    assert _texts("R20/form.pdf") == ["Sign here"]


def test_pdf_with_a_password_says_so(cl):
    import pikepdf
    b = io.BytesIO()
    pikepdf.open(io.BytesIO(_pdf("x"))).save(b, encryption=pikepdf.Encryption(owner="o", user="u"))
    assert cl.get(f"/api/pdf/{_put('R20/locked.pdf', b.getvalue())}").status_code == 409


# ---------------------------------------------------------------- moving to a new NAS
PG = next((p for p in ("/usr/lib/postgresql/17/bin", "/usr/lib/postgresql/16/bin", "/usr/bin", os.path.dirname(shutil.which("pg_dump") or "")) if p and os.path.exists(p + "/pg_dump")), None)


def _pg_env(tmp_path, db):
    from urllib.parse import urlsplit
    u = urlsplit(os.environ["DATABASE_URL"])
    return dict(os.environ, PATH=f"{PG}:{os.environ['PATH']}", PGHOST=u.hostname, PGPORT=str(u.port or 5432), PGUSER=u.username, PGPASSWORD=u.password or "",
                PGDATABASE=db, OUT=str(tmp_path / "out"), ST=str(tmp_path / "st"), ENVF="/nonexistent", ONCE="1", BACKUP_HOUR="0", BACKUP_VERIFY_DAYS="0")


@pytest.mark.skipif(not PG, reason="no PostgreSQL tools here")
def test_restore_swaps_the_database_and_can_be_undone(cl, tmp_path):
    env = _pg_env(tmp_path, "onenas_test_move")
    sql = lambda q, d="onenas_test_move": subprocess.run(["psql", "-d", d, "-qAtc", q], env=env, capture_output=True, text=True, timeout=30)
    if sql("SELECT 1", "postgres").returncode:
        pytest.skip("can't reach the server with psql")
    for d in ("onenas_test_move", "onenas_test_move_before_restore", "onenas_test_move_restoring"):
        sql(f'DROP DATABASE IF EXISTS "{d}" WITH (FORCE)', "postgres")
    if sql("CREATE DATABASE onenas_test_move", "postgres").returncode:
        pytest.skip("may not make databases here")
    try:
        sql("CREATE TABLE items (id int); INSERT INTO items VALUES (1), (2), (3); CREATE TABLE state (key text primary key, value text)")
        run = lambda: subprocess.run(["sh", os.path.join(ROOT, "backup", "backup.sh")], env=env, check=True, timeout=60)
        run()
        dump = next((tmp_path / "out").glob("onenas-*.dump")).name
        assert open(tmp_path / "out" / dump, "rb").read(5) == b"PGDMP"
        sql("DELETE FROM items")                                              # the "new NAS": nothing in it
        held = subprocess.Popen(["psql", "-d", "onenas_test_move", "-qAtc", "SELECT pg_sleep(20)"], env=env, stderr=subprocess.DEVNULL)
        time.sleep(0.5)
        (tmp_path / "st" / "restore-request").write_text(dump); run()
        st = json.load(open(tmp_path / "st" / "restore-status.json"))
        assert st["state"] == "swapped" and st["items"] == 3, st
        held.wait(10)
        assert sql("SELECT count(*) FROM items").stdout.strip() == "3" and sql("SELECT value FROM state WHERE key='move_waiting'").stdout.strip() == "1"
        assert json.loads(sql("SELECT value FROM state WHERE key='safety_hold'").stdout)["by"] == "move"
        (tmp_path / "st" / "restore-request").write_text("undo"); run()
        assert json.load(open(tmp_path / "st" / "restore-status.json"))["state"] == "swapped" and sql("SELECT count(*) FROM items").stdout.strip() == "0"
        # a file that isn't a good backup changes nothing
        os.makedirs(tmp_path / "st" / "restore", exist_ok=True); (tmp_path / "st" / "restore" / "upload.dump").write_bytes(b"PGDMP nonsense")
        (tmp_path / "st" / "restore-request").write_text("upload"); run()
        assert json.load(open(tmp_path / "st" / "restore-status.json"))["state"] == "failed" and sql("SELECT count(*) FROM items").stdout.strip() == "0"
        (tmp_path / "st" / "restore-request").write_text("../../etc/passwd"); run()
        assert json.load(open(tmp_path / "st" / "restore-status.json"))["state"] == "failed"
    finally:
        for d in ("onenas_test_move", "onenas_test_move_before_restore", "onenas_test_move_restoring"):
            sql(f'DROP DATABASE IF EXISTS "{d}" WITH (FORCE)', "postgres")


def test_after_a_restore_it_waits_for_the_files(cl, monkeypatch, tmp_path):
    from conftest import client as _c  # noqa: F401
    from onenas import backups, changes, db, movein
    monkeypatch.setattr(backups, "STATE_DIR", str(tmp_path))
    monkeypatch.setattr(backups, "BACKUP_DIR", str(tmp_path / "b")); os.makedirs(tmp_path / "b")
    (tmp_path / "b" / "onenas-2026-12-01_0300.dump").write_bytes(b"PGDMP all of it")
    (tmp_path / "backup-alive").write_text(str(int(time.time())))
    pw = __import__("conftest").__dict__.get("PASSWORD") or "Correct-Horse-42-Battery"
    assert cl.post("/api/move/ticket", json={"password": "wrong-one-here"}).status_code == 403
    t = cl.post("/api/move/ticket", json={"password": pw})
    if t.status_code == 200:
        u = t.json()["url"]
        assert cl.get(u).content == b"PGDMP all of it" and cl.get(u).status_code == 404         # once
    assert cl.put("/api/move/upload", content=b"hello").status_code == 400
    assert cl.put("/api/move/upload", content=b"PGDMP x").json()["ok"] and cl.get("/api/move").json()["uploaded"]
    if t.status_code == 200:
        assert cl.post("/api/move/restore", json={"file": "upload", "password": pw}).json()["ok"] and (tmp_path / "restore-request").read_text() == "upload"
        assert cl.post("/api/move/restore", json={"file": "nope.dump", "password": pw}).status_code == 404
    # as the backup service leaves it
    _put("R20/New/a.txt"); _put("R20/keep.txt")
    with db.connect() as c:
        c.execute("DELETE FROM items")
        for p in ("Old/a.txt", "R20/keep.txt"):
            c.execute("INSERT INTO items (path, name, tags, status) VALUES (%s, %s, '{mine}', 'done')", (p, p.rsplit("/", 1)[1]))
        db.set_state(c, "move_waiting", "1"); changes.hold(c, "restored", by="move")
    (tmp_path / "restore-status.json").write_text('{"state": "swapped", "message": "Restored", "items": 2}')
    movein._finish()
    d = cl.get("/api/move").json()
    assert d["status"]["state"] == "done" and d["waiting"] and {f["folder"]: f["found"] for f in d["folders"]} == {"Old": 0, "R20": 100}
    assert cl.post("/api/move/ready", json={}).status_code == 409
    assert cl.post("/api/move/folder", json={"from": "Old", "to": "Nowhere"}).status_code == 400
    assert {f["folder"]: f["found"] for f in cl.post("/api/move/folder", json={"from": "Old", "to": "R20/New"}).json()["folders"]} == {"R20": 100}
    assert _one("SELECT tags FROM items WHERE path = 'R20/New/a.txt'")["tags"] == ["mine"]
    assert cl.post("/api/move/ready", json={}).json()["ok"]
    with db.connect() as c:
        assert not movein.waiting(c) and changes.held(c) is None and db.get_state(c, "scan_requested") == "1"


# ---------------------------------------------------------------- the Library
@pytest.mark.parametrize("path,want", [
    ("Movies/The.Matrix.1999.1080p.BluRay.x264-GRP.mkv", ("The Matrix", 1999)),
    ("Movies/Blade Runner 2049 (2017)/Blade Runner 2049 (2017) [2160p].mkv", ("Blade Runner 2049", 2017)),
    ("Movies/Up (2009)/movie.mp4", ("Up", 2009)),
    ("Movies/1917.2019.mkv", ("1917", 2019)),
    ("Movies/Home Alone.mp4", ("Home Alone", None)),
])
def test_movie_names(path, want):
    from onenas import library
    d = library.parse_video(path, "movie")
    assert (d["title"], d["year"]) == want


@pytest.mark.parametrize("path,want", [
    ("TV Shows/The Office/Season 2/The.Office.S02E05.Halloween.720p.mkv", ("The Office", 2, 5, "Halloween")),
    ("TV/Lost.S01E01-E02.Pilot.mkv", ("Lost", 1, 1, "Pilot")),
    ("TV Shows/Planet Earth (2006)/Season 01/03 - Fresh Water.mkv", ("Planet Earth", 1, 3, "Fresh Water")),
    ("TV Shows/Friends/4x12 The Embryos.avi", ("Friends", 4, 12, "The Embryos")),
    ("TV Shows/Sherlock/Specials/The Abominable Bride.mkv", ("Sherlock", 0, None, "The Abominable Bride")),
])
def test_episode_names(path, want):
    from onenas import library
    d = library.parse_video(path, "episode")
    assert (d["series"], d["season"], d["episode"], d["title"]) == want


def _epub(title="Emma", author="Jane Austen"):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("META-INF/container.xml", '<container><rootfiles><rootfile full-path="OPS/book.opf"/></rootfiles></container>')
        z.writestr("OPS/book.opf", f'<package><metadata><dc:title>{title}</dc:title><dc:creator>{author}</dc:creator></metadata><manifest>'
                   '<item id="n" href="nav.xhtml" properties="nav"/><item id="a" href="ch%201.xhtml"/><item id="b" href="ch2.xhtml"/></manifest><spine><itemref idref="a"/><itemref idref="b"/></spine></package>')
        z.writestr("OPS/nav.xhtml", '<nav epub:type="toc"><ol><li><a href="ch%201.xhtml">Chapter <b>One</b></a></li><li><a href="ch2.xhtml#x">Chapter Two</a></li></ol></nav>')
        z.writestr("OPS/ch 1.xhtml", '<?xml version="1.0"?><!DOCTYPE html><html><head><title/><script>alert(1)</script></head><body onload="x()"><p>It was a day.</p></body></html>')
        z.writestr("OPS/ch2.xhtml", "<html><head></head><body><p>The end.</p></body></html>")
    return b.getvalue()


def _sort():
    from onenas import db, library
    library._swept = 0
    with db.connect() as c:
        while library.next_batch(c):
            pass


def test_library_sorts_shows_and_remembers(cl):
    ids = {n: _put(f"TV Shows/The Office/Season {s}/The Office S0{s}E0{e}.mkv", meta='{"Length": "22:00"}')
           for n, s, e in (("a", 1, 1), ("b", 1, 2), ("c", 2, 1))}
    _put("TV Shows/The Office/Season 1/The Office S01E01 sample.mkv")
    _put("Home videos/birthday.mp4")
    with open(f"{NAS}/TV Shows/The Office/tvshow.nfo", "w") as f:
        f.write("<tvshow><title>The Office (US)</title><plot>A paper company &amp; its people.</plot><genre>Comedy</genre></tvshow>")
    _put("Movies/Up (2009)/Up.mp4", meta='{"Length": "1:36:00"}')
    book = _put("Books/emma.epub", _epub(), meta='{"Title": "Emma", "Author": "Jane Austen"}')
    ab = [_put(f"Audiobooks/Frank Herbert - Dune/{i:02d}.mp3", meta='{"Length": "30:00"}') for i in (1, 2)]
    waiting = _put("Movies/New (2020).mkv", status="new")
    _sort()
    d = cl.get("/api/library").json()
    assert d["counts"] == {"movies": 1, "shows": 1, "books": 1, "audiobooks": 1} and d["going"] == []
    show = cl.get("/api/library/shows/list?genre=Comedy").json()["items"][0]
    assert show["title"] == "The Office (US)" and show["n"] == 3
    one = cl.get(f"/api/library/shows/one?id={show['id']}").json()
    assert [f["id"] for f in one["files"]] == [ids["a"], ids["b"], ids["c"]] and one["next"] == ids["a"] and one["overview"] == "A paper company & its people."
    r = cl.put(f"/api/library/progress/{ids['a']}", json={"position": 1290, "duration": 1320}).json()
    assert r["done"] and r["next"]["id"] == ids["b"]
    assert cl.get("/api/library").json()["going"][0]["id"] == ids["b"]                    # next one up
    cl.put(f"/api/library/progress/{ids['b']}", json={"position": 300, "duration": 1320})
    c0 = cl.get("/api/library").json()["going"][0]
    assert c0["id"] == ids["b"] and c0["position"] == 300
    dune = cl.get("/api/library/audiobooks/list").json()["items"][0]
    assert dune["title"] == "Dune" and dune["author"] == "Frank Herbert" and dune["n"] == 2 and dune["duration"] == 3600
    assert cl.get(f"/api/library/audiobooks/one?id={ab[0]}").json()["next"] == ab[0]
    cl.put(f"/api/library/progress/{book}", json={"position": 0.4, "place": "1:0.2"})
    b = cl.get(f"/api/library/books/one?id={book}").json()
    assert b["author"] == "Jane Austen" and b["files"][0]["place"] == "1:0.2"
    assert cl.get("/api/library/movies/list?q=pixar").json()["items"] == [] and cl.get("/api/library/movies/list?q=up").json()["items"][0]["year"] == 2009
    assert _one("SELECT 1 AS x FROM library WHERE item_id = %s", waiting) is None               # not read yet
    # another account has its own place
    cl.post("/api/accounts", json={"name": "Sam", "role": "viewer", "password": "Another-Strong-Pass-88", "folders": []})
    s = _anon(); s.post("/api/login", json={"name": "Sam", "password": "Another-Strong-Pass-88"})
    assert s.get("/api/library").json()["going"] == [] and s.get("/api/library").json()["counts"]["shows"] == 1


def test_epub_reads_without_running_anything(cl):
    i = _put("Books/emma.epub", _epub())
    d = cl.get(f"/api/library/epub/{i}").json()
    assert len(d["chapters"]) == 2 and d["toc"] == [{"label": "Chapter One", "chapter": 0}, {"label": "Chapter Two", "chapter": 1}]
    p = cl.get(d["chapters"][0])
    assert "It was a day" in p.text and "<script" not in p.text and "<title></title>" in p.text
    csp = p.headers["content-security-policy"]
    assert csp.startswith("sandbox allow-same-origin;") and "default-src 'none'" in csp and "script" not in csp
    assert cl.get(f"/api/library/epub/{i}/part/nope.xhtml").status_code == 404
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n in ("p10.jpg", "p2.jpg", "p1.jpg"):
            z.writestr(n, n)
    k = _put("Books/Saga/Saga 03.cbz", b.getvalue())
    assert cl.get(f"/api/library/comic/{k}").json()["pages"] == 3 and cl.get(f"/api/library/comic/{k}/2").content == b"p10.jpg"


def test_tmdb_is_asked_only_with_a_key(cl, monkeypatch):
    from onenas import config, library
    asked = []

    def fake(path, **q):
        asked.append((path, q))
        return {"genres": [{"id": 1, "name": "Animation"}]} if "genre" in path else {"results": [
            {"id": 5, "title": "Up Close", "release_date": "1996-01-01"}, {"id": 7, "title": "Up", "release_date": "2009-05-28", "overview": "Balloons.", "genre_ids": [1], "vote_average": 8.0, "poster_path": None}]}
    monkeypatch.setattr(library, "_tmdb", fake)
    i = _put("Movies/Up (2009).mp4")
    _sort()
    assert not asked
    monkeypatch.setattr(config, "TMDB_KEY", "k" * 32)
    _sort()
    assert asked[0] == ("/search/movie", {"query": "Up", "year": 2009})
    d = cl.get(f"/api/library/movies/one?id={i}").json()
    assert d["overview"] == "Balloons." and d["genres"] == ["Animation"] and d["rating"] == 8.0


def test_subtitles_convert_and_shift():
    from onenas import player
    v = player._vtt("1\r\n00:00:05,500 --> 00:00:07,000\r\nHi, all\r\n\r\n2\r\n01:00:00,000 --> 01:00:02,000\r\nBye\r\n")
    assert v.startswith("WEBVTT\n\n") and "00:00:05.500 --> 00:00:07.000\nHi, all" in v
    s = player._shift(v, 3590)
    assert "Hi" not in s and "00:00:10.000 --> 00:00:12.000\nBye" in s


@pytest.mark.skipif(not FF, reason="no ffmpeg here")
def test_player_makes_pieces_from_where_you_are(cl):
    os.makedirs(f"{NAS}/Movies", exist_ok=True)
    full = f"{NAS}/Movies/Clip (2020).mkv"
    with open(f"{NAS}/Movies/s.srt", "w") as f:
        f.write("1\n00:00:01,000 --> 00:00:03,000\nInside\n")
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x240:d=30:r=24", "-f", "lavfi", "-i", "sine=d=30", "-i", f"{NAS}/Movies/s.srt", "-map", "0", "-map", "1", "-map", "2",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "48", "-c:a", "ac3", "-c:s", "srt", full], check=True, timeout=60)
    with open(full, "rb") as f:
        i = _put("Movies/Clip (2020).mkv", f.read())
    with open(f"{NAS}/Movies/Clip (2020).en.srt", "w") as f:
        f.write("1\n00:00:21,000 --> 00:00:23,000\nBeside\n")
    d = cl.get(f"/api/play/{i}").json()
    assert d["video"]["codec"] == "h264" and d["copyable"] and d["audio"][0]["codec"] == "ac3" and [s["label"] for s in d["subs"]][0] == "en" and len(d["subs"]) == 2
    s = cl.post(f"/api/play/{i}/start", json={"at": 13}).json()
    assert s["how"] == "copy" and s["at"] == pytest.approx(12, abs=0.1)                    # the picture it can start on
    m3 = cl.get(s["url"]).text
    seg = [x for x in m3.splitlines() if x.endswith(".ts")][0]
    ts = cl.get(s["url"].replace("list.m3u8", seg)).content
    assert ts[0] == 0x47 and len(ts) > 1000
    assert "00:00:09.000 --> 00:00:11.000\nBeside" in cl.get(f"/api/play/{i}/subs/f0?by=12").text
    assert "Inside" in cl.get(f"/api/play/{i}/subs/{d['subs'][1]['id']}").text
    assert cl.get(s["url"].replace("list.m3u8", "log.txt")).status_code == 404
    s2 = cl.post(f"/api/play/{i}/start", json={"at": 5, "height": 480}).json()              # skipping: the first one ends
    assert s2["how"] == "convert" and cl.get(s["url"]).status_code == 404
    from onenas import player
    folder = player._sessions[s2["session"]]["dir"]
    cl.post(f"/api/play/s/{s2['session']}", json={"stop": True})
    assert not os.path.exists(folder) and not player._sessions
