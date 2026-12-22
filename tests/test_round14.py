"""0.14: your files off-site, the clean-up plan, tidy names, doing things by asking, what changed,
home folders for each account, and the words in photos."""
import os
import shutil
import time
from datetime import date

import pytest

from conftest import client, reset_db

OTHER = "Another-Strong-Pass-88"
NAS = "/tmp/nas2"


@pytest.fixture()
def cl():
    reset_db()
    from onenas import config
    for n in os.listdir(NAS) if os.path.isdir(NAS) else []:
        if n.startswith(("R14", "Users", "_restored", "_to_delete")):
            shutil.rmtree(os.path.join(NAS, n), ignore_errors=True)
    c = client()
    config.invalidate()
    return c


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


# ---------------------------------------------------------------- 1. your files off-site
@pytest.mark.skipif(not shutil.which("rclone"), reason="rclone not installed")
def test_files_off_site(cl, tmp_path, monkeypatch):
    from onenas import config, db, offsite_files
    remote = tmp_path / "remote"
    remote.mkdir()
    for k in ("OFFSITE_KIND", "OFFSITE_BUCKET", "OFFSITE_KEY_ID", "OFFSITE_SECRET", "OFFSITE_PASSPHRASE", "FILES_OFFSITE", "FILES_OFFSITE_DAYS"):
        monkeypatch.setattr(config, k, getattr(config, k))       # put back after this test
    monkeypatch.setenv("OFFSITE_TEST_DIR", str(remote))
    _file("R14/Docs/2026 tax return.pdf", b"%PDF tax return v1")
    _file("R14/Docs/notes.txt", b"hello")
    assert cl.get("/api/offsite/files").json()["configured"] is False
    assert cl.put("/api/settings", json={"offsite_kind": "s3", "offsite_bucket": "b", "offsite_key_id": "K", "offsite_secret": "S",
                                         "offsite_passphrase": "a long passphrase", "files_offsite": "R14/Docs, R14/Nope, ../etc",
                                         "files_offsite_days": 30}).status_code == 200
    v = cl.get("/api/offsite/files").json()
    assert v["configured"] and v["folders"] == ["R14/Docs", "R14/Nope"] and v["missing"] == ["R14/Nope"]
    with db.connect() as c:
        assert offsite_files.run(c, force=True) is True
        st = offsite_files.status(c)
    assert st["state"] == "done" and st["check"]["ok"] and st["check"]["checked"] == 2
    # names are encrypted there: nothing readable
    stored = " ".join(str(p) for p in remote.rglob("*"))
    assert "tax" not in stored and "notes" not in stored and "R14" not in stored
    # a changed file: the old one is kept as that night's version
    open(os.path.join(NAS, "R14/Docs/2026 tax return.pdf"), "wb").write(b"%PDF tax return v2")
    os.unlink(os.path.join(NAS, "R14/Docs/notes.txt"))
    with db.connect() as c:
        assert offsite_files.run(c, force=True) is True
    assert offsite_files.versions() == [date.today().isoformat()]
    assert cl.get("/api/offsite/files/versions").json()["nights"] == [date.today().isoformat()]
    # put back last night's versions: into _restored, nothing overwritten
    r = cl.post("/api/offsite/files/restore", json={"folder": "R14/Docs", "night": date.today().isoformat()}).json()
    dest = os.path.join(NAS, r["to"])
    for _ in range(50):
        if os.path.exists(os.path.join(dest, "notes.txt")):
            break
        time.sleep(0.2)
    assert open(os.path.join(dest, "notes.txt"), "rb").read() == b"hello"
    assert open(os.path.join(dest, "2026 tax return.pdf"), "rb").read() == b"%PDF tax return v1"
    assert open(os.path.join(NAS, "R14/Docs/2026 tax return.pdf"), "rb").read() == b"%PDF tax return v2"
    assert cl.post("/api/offsite/files/restore", json={"folder": "Elsewhere"}).status_code == 400
    # keep fewer days: old nights go
    monkeypatch.setattr(config, "FILES_OFFSITE_DAYS", 1)
    monkeypatch.setattr(offsite_files, "date", type("D", (), {"today": staticmethod(lambda: date(2099, 1, 1))}))
    assert offsite_files.prune() == 1


# ---------------------------------------------------------------- 2. clean-up plan
def test_cleanup_plan(cl):
    from onenas import db
    a = _file("R14/Clean/song.mp3", b"same bytes", hash="h1")
    b = _file("R14/Clean/copy/song.mp3", b"same bytes", hash="h1")
    inst = _file("R14/Clean/setup.exe", b"MZ installer", mtime="2024-01-01")
    junk = _file("R14/Clean/Thumbs.db", b"junk")
    p = cl.get("/api/cleanup").json()
    g = {x["key"]: x for x in p["groups"]}
    assert [i["id"] for i in g["duplicates"]["items"]] == [b] and a not in [i["id"] for i in g["duplicates"]["items"]]
    assert [i["id"] for i in g["installers"]["items"]] == [inst] and [i["id"] for i in g["junk"]["items"]] == [junk]
    assert p["bytes"] == sum(x["bytes"] for x in p["groups"])
    r = cl.post("/api/cleanup/trash", json={"ids": [b, junk]}).json()
    assert r["trashed"] == 2 and r["bytes"] == len(b"same bytes") + len(b"junk")
    assert os.path.exists(os.path.join(NAS, "_to_delete/R14/Clean/copy/song.mp3"))
    with db.connect() as c:
        assert c.execute("SELECT count(*) AS n FROM items WHERE id = ANY(%s)", ([b, junk],)).fetchone()["n"] == 0
    assert "duplicates" not in {x["key"] for x in cl.get("/api/cleanup").json()["groups"]}


# ---------------------------------------------------------------- 3. tidy names
def test_tidy_names(cl):
    from onenas import db, tidy
    for junk in ("scan0001.pdf", "IMG_2231.jpg", "document (3).pdf", "Untitled.docx", "8f3a9c21-77aa.pdf", "download.pdf", "1234.pdf"):
        assert tidy.is_junk(junk), junk
    for ok in ("Duke Energy March.pdf", "Lease - 412 Oak.pdf", "resume.pdf", "Taxes 2025.pdf"):
        assert not tidy.is_junk(ok), ok
    assert tidy.tidy_name({"name": "scan0001.pdf", "doc_date": "2026-03-04", "correspondent": "Duke Energy", "doc_type": "bill"}) == "2026-03 Duke Energy bill.pdf"
    assert tidy.tidy_name({"name": "scan.pdf", "doc_date": None, "correspondent": None, "doc_type": None, "title": None}) is None
    os.makedirs(os.path.join(NAS, "R14/Scans"), exist_ok=True)
    i = _file("R14/Scans/scan0001.pdf", b"%PDF", doc_date="2026-03-04", correspondent="Duke Energy", doc_type="bill")
    keep = _file("R14/Scans/Electric bill March.pdf", b"%PDF2", doc_date="2026-03-04", correspondent="Duke Energy", doc_type="bill")
    with db.connect() as c:
        tidy.backfill(c)
        rows = c.execute("SELECT item_id, to_path, reason FROM suggestions").fetchall()
    assert [(r["item_id"], r["to_path"]) for r in rows] == [(i, "R14/Scans/2026-03 Duke Energy bill.pdf")]
    assert keep not in [r["item_id"] for r in rows] and "tidier name" in rows[0]["reason"]
    sid = cl.get("/api/suggestions").json()[0]["id"]
    assert cl.post(f"/api/suggestions/{sid}/approve").status_code == 200
    assert os.path.exists(os.path.join(NAS, "R14/Scans/2026-03 Duke Energy bill.pdf"))
    with db.connect() as c:                                          # checked once: not suggested again
        assert tidy.backfill(c) == 0
    cl.put("/api/settings", json={"tidy_names": False})
    assert not tidy.wanted({"name": "scan9.pdf", "kind": "pdf", "path": "a/scan9.pdf"})


# ---------------------------------------------------------------- 4. doing things by asking
def test_ask_to_move_tag_and_undo(cl):
    from onenas import ask_actions, db
    assert ask_actions.parse("move all 2024 Duke bills into Bills/Duke") == {"kind": "move", "what": "2024 Duke bills", "target": "Bills/Duke"}
    assert ask_actions.parse("Tag everything from State Farm as insurance") == {"kind": "tag", "what": "everything from State Farm", "target": "insurance"}
    assert ask_actions.parse("set the category of the Home Depot receipts to Home")["kind"] == "category"
    assert ask_actions.parse("when does my car insurance renew?") is None
    assert ask_actions.parse("what did I spend on Duke in 2024") is None
    a = _file("R14/In/duke-jan.pdf", b"a", correspondent="Duke Energy", doc_type="bill", doc_date="2024-01-05", text_content="Duke Energy bill")
    b = _file("R14/In/duke-feb.pdf", b"b", correspondent="Duke Energy", doc_type="bill", doc_date="2024-02-05", text_content="Duke Energy bill")
    old = _file("R14/In/duke-2023.pdf", b"c", correspondent="Duke Energy", doc_type="bill", doc_date="2023-12-05", text_content="Duke Energy bill")
    sf = _file("R14/In/policy.pdf", b"d", correspondent="State Farm", doc_type="insurance", text_content="State Farm policy")
    os.makedirs(os.path.join(NAS, "R14/Bills"), exist_ok=True)
    text = "move all 2024 Duke bills into R14/Bills/Duke"
    p = cl.post("/api/ask/plan", json={"text": text}).json()["action"]
    assert p["kind"] == "move" and sorted(p["ids"]) == sorted([a, b]) and old not in p["ids"]
    assert cl.post("/api/ask/plan", json={"text": "how much did I spend on power?"}).json() == {"action": None}
    assert cl.post("/api/ask/plan", json={"text": "move duke bills into Nowhere/Here"}).status_code == 400
    r = cl.post("/api/ask/apply", json={"text": text, "ids": p["ids"]}).json()
    assert r["done"] == 2 and r["batch"] and os.path.exists(os.path.join(NAS, "R14/Bills/Duke/duke-jan.pdf"))
    assert cl.post(f"/api/ask/actions/{r['action_id']}/undo").json()["undone"] == 2
    assert os.path.exists(os.path.join(NAS, "R14/In/duke-jan.pdf"))
    # tags: added, then undone back to what each had
    t = "tag everything from State Farm as insurance"
    p = cl.post("/api/ask/plan", json={"text": t}).json()["action"]
    assert p["ids"] == [sf]
    r = cl.post("/api/ask/apply", json={"text": t, "ids": p["ids"]}).json()
    with db.connect() as c:
        assert c.execute("SELECT tags, locked FROM items WHERE id = %s", (sf,)).fetchone() == {"tags": ["insurance"], "locked": True}
    cl.post(f"/api/ask/actions/{r['action_id']}/undo")
    with db.connect() as c:
        assert c.execute("SELECT tags, locked FROM items WHERE id = %s", (sf,)).fetchone() == {"tags": [], "locked": False}
    assert cl.post(f"/api/ask/actions/{r['action_id']}/undo").status_code == 404
    assert cl.post("/api/ask/plan", json={"text": "set the category of State Farm to Nonsense"}).status_code == 400


# ---------------------------------------------------------------- 5. what changed
def test_what_changed_and_the_alert(cl, monkeypatch):
    from onenas import changes, config, db, notify, scanner
    base = os.path.join(NAS, "R14/Watch")
    os.makedirs(base, exist_ok=True)
    open(os.path.join(base, "a.txt"), "w").write("a")
    open(os.path.join(base, "b.txt"), "w").write("b")
    with db.connect() as c:
        scanner.scan(c, "R14/Watch")              # the first scan: everything is "added", so none of it is news
        open(os.path.join(base, "c.txt"), "w").write("c")
        open(os.path.join(base, "a.txt"), "w").write("a changed, longer")
        os.unlink(os.path.join(base, "b.txt"))
        scanner.scan(c, "R14/Watch")
    d = cl.get("/api/changes?days=1").json()
    kinds = sorted((e["kind"], e["path"]) for e in d["events"] if e["path"].startswith("R14/Watch"))
    assert ("added", "R14/Watch/c.txt") in kinds and ("changed", "R14/Watch/a.txt") in kinds and ("deleted", "R14/Watch/b.txt") in kinds
    assert d["days"][0]["added"] >= 1 and any(f["folder"] == "R14/Watch" for f in d["folders"])
    assert all(e["kind"] == "deleted" for e in cl.get("/api/changes?kind=deleted").json()["events"])
    # lots changed at once: an alert, once
    sent = []
    monkeypatch.setattr(notify, "enabled", lambda: True)
    monkeypatch.setattr(notify, "send", lambda *a, **k: sent.append(a))
    monkeypatch.setattr(config, "MASS_CHANGE", 2)
    with db.connect() as c:
        assert "changed or disappeared" in changes.watch(c)
        changes.watch(c)
    assert len(sent) == 1 and cl.get("/api/changes").json()["alert"]
    # ransomware-style names: said even below the count
    monkeypatch.setattr(config, "MASS_CHANGE", 100000)
    for i in range(6):
        open(os.path.join(base, f"file{i}.docx.locked"), "w").write("x")
    with db.connect() as c:
        scanner.scan(c, "R14/Watch")
        assert "ransomware" in changes.watch(c)


# ---------------------------------------------------------------- 6. home folders
def test_home_folders(cl):
    from onenas import auth
    assert cl.post("/api/accounts", json={"name": "Ann", "password": OTHER, "role": "editor"}).status_code == 200
    assert cl.post("/api/accounts", json={"name": "Bob", "password": OTHER, "role": "viewer"}).status_code == 200
    assert os.path.isdir(os.path.join(NAS, "Users/Ann")) and os.path.isdir(os.path.join(NAS, "Users/Bob"))
    mine = _file("Users/Ann/diary.txt", b"ann's diary", text_content="secret diary entry")
    theirs = _file("Users/Bob/diary.txt", b"bob's diary", text_content="secret diary entry")
    shared = _file("R14/Shared/diary.txt", b"family", text_content="secret diary entry")

    def signin(name):
        from fastapi.testclient import TestClient
        from onenas import api
        auth.reset_limits()
        t = TestClient(api.app)
        assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
        return t
    ann = signin("Ann")
    ids = {r["id"] for r in ann.get("/api/search?q=diary").json()["results"]}
    assert mine in ids and shared in ids and theirs not in ids
    assert [f["name"] for f in ann.get("/api/browse?path=Users").json()["folders"]] == ["Ann"]
    assert ann.get("/api/browse?path=Users/Bob").status_code == 404
    assert ann.get(f"/api/items/{theirs}").status_code == 404 and ann.get(f"/api/file/{theirs}").status_code == 404
    assert ann.get("/api/me").json()["home"] == "Users/Ann"
    # the owner sees everyone's
    ids = {r["id"] for r in cl.get("/api/search?q=diary").json()["results"]}
    assert {mine, theirs, shared} <= ids
    # renaming the account moves its home folder
    aid = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Ann")
    cl.put(f"/api/accounts/{aid}", json={"name": "Annie"})
    assert os.path.isdir(os.path.join(NAS, "Users/Annie")) and not os.path.exists(os.path.join(NAS, "Users/Ann"))
    bob = signin("Bob")
    assert theirs in {r["id"] for r in bob.get("/api/search?q=diary").json()["results"]}
    assert mine not in {r["id"] for r in bob.get("/api/search?q=diary").json()["results"]}


# ---------------------------------------------------------------- 7. words in photos
@pytest.mark.skipif(not shutil.which("tesseract"), reason="tesseract not installed")
def test_words_in_photos(cl):
    from onenas import db, photo_text
    from PIL import Image, ImageDraw, ImageFont
    os.makedirs(os.path.join(NAS, "R14/Photos"), exist_ok=True)
    img = Image.new("RGB", (1400, 400), "white")
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 64)
    except OSError:
        font = ImageFont.load_default()
    d.text((40, 60), "HOME DEPOT RECEIPT", fill="black", font=font)
    d.text((40, 200), "PLUMBING PARTS TOTAL 54.20", fill="black", font=font)
    p = os.path.join(NAS, "R14/Photos/IMG_0042.jpg")
    img.save(p, quality=95)
    blank = os.path.join(NAS, "R14/Photos/IMG_0043.jpg")
    Image.new("RGB", (800, 600), (40, 120, 200)).save(blank)
    a = _file("R14/Photos/IMG_0042.jpg", open(p, "rb").read())
    b = _file("R14/Photos/IMG_0043.jpg", open(blank, "rb").read())
    with db.connect() as c:
        assert photo_text.next_batch(c, limit=10) >= 2
        got = {r["id"]: r["text_content"] for r in c.execute("SELECT id, text_content FROM items WHERE id = ANY(%s)", ([a, b],))}
    assert "DEPOT" in (got[a] or "").upper() and not got[b]
    assert a in {r["id"] for r in cl.get("/api/search?q=plumbing").json()["results"]}
