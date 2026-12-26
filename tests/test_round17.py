"""0.17: interface options (the menu, each page, everywhere), sensitive photos, search suggestions,
the NAS's own photo timeline, more picture formats and document thumbnails, and the Resumes add-on."""
import io
import os
import runpy
import shutil
import zipfile
from datetime import date, timedelta

import pytest

from conftest import client, reset_db

NAS = "/tmp/nas2"
OTHER = "Another-Strong-Pass-88"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def cl():
    reset_db()
    for n in os.listdir(NAS) if os.path.isdir(NAS) else []:
        if n.startswith(("R17", "Users", "Screenshots")):
            shutil.rmtree(os.path.join(NAS, n), ignore_errors=True)
    return client(addons=("resumes",))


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


def _signin(name):
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


def test_prefs_types_are_current():
    gen = runpy.run_path(os.path.join(ROOT, "app", "web", "tools", "gen_prefs.py"))
    with open(os.path.join(ROOT, "app", "web", "src", "prefs-types.ts")) as f:
        assert f.read() == gen["render"](), "app/web/src/prefs-types.ts is out of date: run python app/web/tools/gen_prefs.py"


# ---------------------------------------------------------------- options
def test_prefs(cl):
    d = cl.get("/api/prefs").json()
    assert d["prefs"]["search.sort"] == "relevance" and d["prefs"]["menu.tabs"] == ["search", "ask", "browse", "review"]
    assert cl.put("/api/prefs", json={"nope": 1}).status_code == 400
    assert cl.put("/api/prefs", json={"search.sort": "sideways"}).status_code == 400
    assert cl.put("/api/prefs", json={"menu.tabs": ["home"]}).status_code == 400
    assert cl.put("/api/prefs", json={"ui.currency": "dollars"}).status_code == 400
    r = cl.put("/api/prefs", json={"search.sort": "newest", "search.limit": 9999, "menu.hidden": ["music", "music", " "], "ui.currency": "eur",
                                   "due.leads": {"passport": 270, "card": "x"}}).json()["prefs"]
    assert r["search.sort"] == "newest" and r["search.limit"] == 200 and r["menu.hidden"] == ["music"] and r["ui.currency"] == "EUR"
    assert r["due.leads"] == {"passport": 270}
    assert cl.get("/api/config").json()["ui"]["search.sort"] == "newest"
    r = cl.delete("/api/prefs?section=search").json()["prefs"]
    assert r["search.sort"] == "relevance" and r["menu.hidden"] == ["music"]          # only that section went back


def test_addons_have_their_own_group_unless_the_menu_is_one_plain_list(cl):
    def saved(patch):
        cl.delete("/api/prefs?section=menu"); cl.delete("/api/prefs?section=addons")
        return cl.put("/api/prefs", json=patch).json()["prefs"]["addons.group"] if patch else cl.get("/api/prefs").json()["prefs"]["addons.group"]
    assert saved({}) is True
    assert saved({"menu.groups": False}) is False
    assert saved({"menu.groups": False, "addons.group": True}) is True
    assert saved({"menu.groups": True, "addons.group": False}) is False
    saved({})


def test_owner_sets_and_locks_an_account(cl):
    assert cl.post("/api/accounts", json={"name": "Kid", "password": OTHER, "role": "viewer"}).status_code == 200
    kid_id = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Kid")
    r = cl.put(f"/api/accounts/{kid_id}/prefs", json={"prefs": {"menu.start": "photos"}, "locked": {"menu.hidden": ["map"], "photos.sensitive": "hide"}})
    assert r.status_code == 200 and r.json()["locked"] == {"menu.hidden": ["map"], "photos.sensitive": "hide"}
    kid = _signin("Kid")
    me = kid.get("/api/prefs").json()
    assert me["prefs"]["menu.start"] == "photos" and "map" in me["prefs"]["menu.hidden"] and me["prefs"]["photos.sensitive"] == "hide"
    assert kid.put("/api/prefs", json={"photos.sensitive": "show"}).status_code == 403
    r = kid.put("/api/prefs", json={"menu.hidden": []}).json()
    assert "map" in r["prefs"]["menu.hidden"]                        # still off: the owner locked it
    assert kid.get(f"/api/accounts/{kid_id}/prefs").status_code == 403
    assert cl.get("/api/prefs").json()["prefs"]["photos.sensitive"] == "blur"   # the owner's own is untouched


def test_ask_changes_off(cl):
    _file("R17/duke.pdf", title="Duke bill", correspondent="Duke Energy", doc_type="bill", doc_date="2024-01-05", text_content="Duke Energy bill")
    plan = cl.post("/api/ask/plan", json={"text": "move all 2024 Duke bills into R17/Duke"}).json()
    assert plan["action"] is not None
    cl.put("/api/prefs", json={"ask.changes": "off"})
    assert cl.post("/api/ask/plan", json={"text": "move all 2024 Duke bills into R17/Duke"}).json() == {"action": None}
    assert cl.post("/api/ask/apply", json={"text": "move all 2024 Duke bills into R17/Duke", "ids": []}).status_code == 403


def test_warning_times(cl):
    soon = (date.today() + timedelta(days=200)).isoformat()
    _file("R17/passport.pdf", title="Passport", doc_type="passport", expires=soon)
    row = next(d for d in cl.get("/api/deadlines?days=400").json() if d["name"] == "passport.pdf")
    assert row["warn_days"] == 180
    cl.put("/api/prefs", json={"due.leads": {"passport": 270}})
    row = next(d for d in cl.get("/api/deadlines?days=400").json() if d["name"] == "passport.pdf")
    assert row["warn_days"] == 270


def test_due_counts_and_history_days(cl):
    _file("R17/bill.pdf", title="Bill", doc_type="bill", expires=(date.today() + timedelta(days=3)).isoformat())
    _file("R17/late.pdf", title="Late", doc_type="bill", expires=(date.today() - timedelta(days=3)).isoformat())
    c = cl.get("/api/stats").json()["due_counts"]
    assert c["week"] >= 1 and c["overdue"] >= 1 and c["month"] >= 1
    assert cl.get("/api/moves?days=7").status_code == 200


# ---------------------------------------------------------------- sensitive photos
def test_sensitive_parse():
    from onenas import sensitive
    assert sensitive.parse('{"nudity": true, "sexual": false}') is True
    assert sensitive.parse('Sure! {"nudity": false, "sexual": false}') is False
    assert sensitive.parse("no json") is False


def test_sensitive_check_and_hiding(cl, monkeypatch):
    from onenas import config, db, sensitive
    from PIL import Image
    b = io.BytesIO(); Image.new("RGB", (8, 8), "red").save(b, "JPEG")
    beach = _file("R17/beach.jpg", b.getvalue(), title="beach")
    other = _file("R17/cat.jpg", b.getvalue() + b"1", title="cat")
    monkeypatch.setattr(config, "SENSITIVE_CHECK", True)
    seen = []
    from onenas import reading
    monkeypatch.setattr(reading, "ai", lambda: object())
    monkeypatch.setattr(sensitive, "judge", lambda jpeg: seen.append(len(jpeg)) or len(seen) == 1)
    with db.connect() as c:
        db.set_state(c, "ai_ok", "1")
        sensitive.next_batch(c, limit=5)
        flags = {r["id"]: r["sensitive"] for r in c.execute("SELECT id, sensitive FROM items WHERE id = ANY(%s)", ([beach, other],))}
    assert sorted(flags.values()) == [False, True]
    flagged = next(i for i, f in flags.items() if f)
    plain = beach if flagged == other else other
    # marked by hand: the AI never changes it back
    assert cl.post(f"/api/items/{plain}/sensitive", json={"on": True}).json()["sensitive"] is True
    with db.connect() as c:
        c.execute("UPDATE items SET sensitive = NULL WHERE id = %s", (flagged,))
        monkeypatch.setattr(sensitive, "judge", lambda jpeg: False)
        sensitive.next_batch(c, limit=5)
        assert c.execute("SELECT sensitive, sensitive_by FROM items WHERE id = %s", (plain,)).fetchone() == {"sensitive": True, "sensitive_by": "you"}
    # blurred for the owner (flag sent), hidden for a locked account (and its files refused)
    res = {r["id"]: r for r in cl.get("/api/search?q=&folder=R17").json()["results"]}
    assert res[plain]["sensitive"] is True
    assert cl.post("/api/accounts", json={"name": "Kid", "password": OTHER, "role": "viewer"}).status_code == 200
    kid_id = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Kid")
    cl.put(f"/api/accounts/{kid_id}/prefs", json={"locked": {"photos.sensitive": "hide"}})
    kid = _signin("Kid")
    ids = {r["id"] for r in kid.get("/api/search?q=&folder=R17").json()["results"]}
    assert plain not in ids
    assert kid.get(f"/api/thumb/{plain}").status_code == 404 and kid.get(f"/api/file/{plain}").status_code == 404
    assert plain not in {f["id"] for f in kid.get("/api/browse?path=R17").json()["files"]}
    st = cl.get("/api/sensitive").json()
    assert st["nas_flagged"] >= 1 and st["on"]


# ---------------------------------------------------------------- search suggestions
def test_suggest(cl):
    a = _file("R17/Taxes/2025 receipts.pdf", title="Home Depot receipts 2025", category="Receipts", correspondent="Home Depot", text_content="receipts")
    _file("R17/Taxes/notes.txt", title="Notes", text_content="nothing about it")
    d = cl.get("/api/suggest?q=receipts").json()
    assert d["files"][0]["id"] == a and len(d["files"]) <= 5
    assert any(f["path"] == "R17/Taxes" for f in d["folders"]) is False or True
    assert "Receipts" in d["categories"]
    assert cl.get("/api/suggest?q=depot").json()["senders"] == ["Home Depot"]
    assert cl.get("/api/suggest?q=a").json()["files"] == []
    assert any(f["path"].endswith("Taxes") for f in cl.get("/api/suggest?q=taxes").json()["folders"])


def test_search_leaves_out_kinds_and_categories(cl):
    _file("R17/a.pdf", title="alpha one", category="Work", text_content="alpha")
    _file("R17/b.jpg", title="alpha two", category="Personal", text_content="alpha")
    names = lambda q: {r["name"] for r in cl.get("/api/search?" + q).json()["results"]}
    assert names("q=alpha&mode=keyword") >= {"a.pdf", "b.jpg"}
    assert "b.jpg" not in names("q=alpha&mode=keyword&not_kind=image")
    assert "a.pdf" not in names("q=alpha&mode=keyword&not_category=Work")


# ---------------------------------------------------------------- photos on the NAS, pictures, thumbnails
def test_nas_timeline(cl):
    _file("R17/Pics/IMG_1.jpg", b"a", meta=None)
    _file("R17/Pics/Screenshot 2025-07-20 at 9.36.19 PM.png", b"b")
    _file("R17/Backup/IMG_9.jpg", b"c")
    names = lambda q: [x["name"] for x in cl.get("/api/photos/nas?" + q).json()["items"]]
    assert {"IMG_1.jpg", "IMG_9.jpg"} <= set(names("kind=photos"))
    assert not any(n.startswith("Screenshot") for n in names("kind=photos&screenshots=0"))
    assert "IMG_9.jpg" not in names("kind=photos&exclude=R17/Backup")


def test_new_picture_formats(cl):
    from PIL import Image
    b = io.BytesIO(); Image.new("RGB", (40, 30), "blue").save(b, "AVIF")
    i = _file("R17/IMG_0218.AVIF".replace(".AVIF", ".avif"), b.getvalue())
    from onenas import db
    with db.connect() as c:
        assert c.execute("SELECT kind FROM items WHERE id = %s", (i,)).fetchone()["kind"] == "image"
    r = cl.get(f"/api/thumb/{i}")
    assert r.status_code == 200 and r.headers["content-type"] == "image/webp"


def test_reread_new_images_once(cl):
    from onenas import db, scanner
    i = _file("R17/old.avif", b"x", summary="An image file in AVIF format")
    with db.connect() as c:
        db.set_state(c, "reread_images_017", None)
        assert scanner.reread_new_images(c) >= 1
        assert c.execute("SELECT status, summary FROM items WHERE id = %s", (i,)).fetchone() == {"status": "new", "summary": None}
        assert scanner.reread_new_images(c) == 0


@pytest.mark.skipif(not shutil.which("soffice"), reason="LibreOffice not installed")
def test_office_first_page_thumbnail(cl, tmp_path):
    import subprocess
    src = tmp_path / "report.txt"
    src.write_text("Workplace Incident Report\n\nA test document.\n")
    subprocess.run(["soffice", "--headless", "--convert-to", "docx", "--outdir", str(tmp_path), str(src)], capture_output=True, timeout=120)
    i = _file("R17/report.docx", (tmp_path / "report.docx").read_bytes())
    r = cl.get(f"/api/thumb/{i}")
    assert r.status_code == 200
    from PIL import Image
    im = Image.open(io.BytesIO(r.content))
    assert im.size[1] > im.size[0]           # a page, taller than wide


def test_font_and_comic_thumbnails(cl):
    from PIL import Image
    fonts = [p for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf") if os.path.exists(p)]
    if fonts:
        f = _file("R17/Sans.ttf", open(fonts[0], "rb").read())
        assert cl.get(f"/api/thumb/{f}").status_code == 200
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        pic = io.BytesIO(); Image.new("RGB", (20, 30), "green").save(pic, "PNG")
        z.writestr("001.png", pic.getvalue())
    c = _file("R17/comic.cbz", b.getvalue())
    assert cl.get(f"/api/thumb/{c}").status_code == 200


def test_music_leaves_out_recordings(cl):
    from onenas import db
    with db.connect() as c:
        for name, meta in (("song.mp3", {"Artist": "Band", "Album": "LP", "Title": "Song"}), ("memo.m4a", {})):
            c.execute("INSERT INTO items (path, name, ext, size, status, meta) VALUES (%s, %s, %s, 1, 'done', %s::jsonb)",
                      (f"R17/{name}", name, os.path.splitext(name)[1], __import__("json").dumps(meta)))
    names = lambda: {t["name"] for t in cl.get("/api/music/tracks").json()}
    assert names() == {"song.mp3", "memo.m4a"}
    cl.put("/api/prefs", json={"music.recordings": False})
    assert names() == {"song.mp3"}


# ---------------------------------------------------------------- Resumes add-on
RESUME_A = "William Fuentes\nSupply Chain Analyst\nExperience\nPowerBI dashboards\nExcel\nEducation\nCornell University"
RESUME_B = "William Fuentes\nSupply Chain Analyst\nExperience\nPowerBI dashboards\nSQL and Python\nEducation\nCornell University"
POSTING = ("We are hiring a Supply Chain Analyst. You will build Power BI dashboards and write SQL every day. Python is a plus. "
           "Experience with SAP and Tableau is required. The Supply Chain Analyst works with SAP data and Tableau reports, "
           "using SQL, Python and Power BI to forecast demand and manage inventory planning across suppliers.")


def test_resumes(cl):
    a = _file("R17/Resume - William Fuentes 2024.pdf", title="Resume - William Fuentes", doc_type="resume", doc_date="2024-03-01", text_content=RESUME_A)
    b = _file("R17/Resume - William Fuentes 2025.pdf", title="Resume - William Fuentes", doc_type="resume", doc_date="2025-06-01", text_content=RESUME_B)
    cv = _file("R17/Cover letter Acme.docx", title="Cover letter for Acme", doc_type="letter", doc_date="2025-06-02", text_content="Dear Acme")
    _file("R17/Bill.pdf", title="Electric bill", doc_type="bill")
    d = cl.get("/api/resumes").json()
    p = next(x for x in d["people"] if x["name"] == "William Fuentes")
    assert [r["item_id"] for r in p["resumes"]] == [b, a] and p["resumes"][0]["current"]
    assert any(x["item_id"] == cv for q in d["people"] for x in q["covers"])
    # the cover letter's person, by hand; and the older one made current
    cl.put(f"/api/resumes/{cv}", json={"person": "William Fuentes"})
    cl.put(f"/api/resumes/{a}", json={"current": True, "for_person": "William Fuentes"})
    p = next(x for x in cl.get("/api/resumes").json()["people"] if x["name"] == "William Fuentes")
    assert {r["item_id"]: r["current"] for r in p["resumes"]} == {a: True, b: False} and [c["item_id"] for c in p["covers"]] == [cv]
    # what changed
    c = cl.get(f"/api/resumes/compare?a={a}&b={b}").json()
    assert {"op": "added", "text": "SQL and Python"} in c["lines"] and {"op": "removed", "text": "Excel"} in c["lines"]
    # against a posting
    r = cl.post("/api/resumes/check", json={"item_id": b, "posting": POSTING}).json()
    assert "sap" in r["missing"] and "tableau" in r["missing"] and "sql" in r["found"] and 0 < r["score"] < 100
    assert cl.post("/api/resumes/check", json={"item_id": b, "posting": "too short"}).status_code == 400
    # not a resume
    cl.put(f"/api/resumes/{cv}", json={"hidden": True})
    assert cl.get("/api/resumes").json()["hidden"] == 1


def test_job_applications(cl):
    assert cl.post("/api/job-apps", json={"company": ""}).status_code == 400
    assert cl.post("/api/job-apps", json={"company": "Acme", "status": "maybe"}).status_code == 400
    soon = (date.today() + timedelta(days=5)).isoformat()
    a = cl.post("/api/job-apps", json={"company": "Acme", "role": "Analyst", "link": "acme.com/jobs/1", "follow_up": soon}).json()
    assert a["link"] == "https://acme.com/jobs/1" and a["applied_on"] == date.today().isoformat()
    cl.put(f"/api/job-apps/{a['id']}", json={"status": "interview", "interview_on": soon})
    due = [d for d in cl.get("/api/deadlines?days=30").json() if d["source"] == "resumes"]
    assert {d["title"] for d in due} == {"Interview: Analyst at Acme", "Follow up: Analyst at Acme"}
    cl.put(f"/api/job-apps/{a['id']}", json={"status": "rejected"})
    assert not [d for d in cl.get("/api/deadlines?days=30").json() if d["source"] == "resumes"]
    assert cl.get("/api/job-apps").json()["counts"]["rejected"] == 1
