"""0.23: reading files without an AI (rules, filing like files already filed, search by meaning, photo
tags), and the AI as an add-on: on this NAS or another computer, with the rules filling its blanks."""
import json
import os
import sys
import time

import pytest

from conftest import ROOT, client, reset_db

sys.path.insert(0, os.path.join(ROOT, "tests", "ai"))
import docs  # noqa: E402


def _marks(part):
    from onenas import facts
    right = asked = wrong = 0
    for d in part:
        r = {k: v for k, v in facts.read(d).items() if k != "suggested_folder"}
        a, n, bad = docs.score(d, r)
        right, asked, wrong = right + a, asked + n, wrong + sum(not b.endswith("None") for b in bad)
    return right, asked, wrong


def test_rules_read_common_papers_and_dont_guess():
    right, asked, wrong = _marks(docs.D[:docs.UNSEEN])
    assert right >= asked - 1 and wrong == 0, (right, asked, wrong)
    right, asked, wrong = _marks(docs.D[docs.UNSEEN:])         # written after the rules: mostly blanks, never a wrong amount
    assert wrong <= 1 and right >= asked * 0.5, (right, asked, wrong)
    from onenas import facts
    for d in docs.D:
        a = facts.read(d)["amount"]
        assert a is None or a == d["want"].get("amount"), d["name"]
    r = facts.read(docs.D[0])
    assert r["summary"] == "Bill from Piedmont Power & Light, March 4, 2026, for $141.60. Due March 27, 2026." and r["category"] == "Home"
    assert facts.read({"name": "x.py", "kind": "code", "text_content": "total due 5.00 " * 9})["doc_type"] is None


@pytest.fixture()
def nas0(monkeypatch, tmp_path):
    """A NAS without any AI, with a stand-in for the meaning model (one number per word it knows)."""
    from onenas import config, meaning, reading
    reset_db()
    monkeypatch.setattr(config, "OLLAMA_URL", "")
    monkeypatch.setitem(config.SETTINGS, "ollama_url", ("OLLAMA_URL", lambda v: "", False))
    c = client(addons=())
    words = ["power", "kwh", "electric", "lease", "tenant", "roof", "insurance", "policy", "recipe", "school"]

    def vec(text, kind="document"):
        t = text.lower()
        v = [float(t.count(w) > 0) for w in words] + [0.05] + [0.0] * (config.EMBED_DIM - 11)
        n = sum(x * x for x in v) ** 0.5
        return [x / n for x in v]
    monkeypatch.setattr(meaning, "ready", lambda: True)
    monkeypatch.setattr(meaning, "vector", vec)
    reading._known = (0.0, [])
    return c


def _add(c, path, text, status="extracted", **more):
    cols = {"path": path, "name": path.rsplit("/", 1)[-1], "ext": "." + path.rsplit(".", 1)[-1], "size": 100, "text_content": text, "status": status, **more}
    return c.execute(f"INSERT INTO items ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id", list(cols.values())).fetchone()["id"]


BILL = "PIEDMONT POWER & LIGHT\nStatement date March {m}, 2026\nEnergy charge 1,012 kWh\nelectric service\nTotal amount due $1{m}1.60\nPayment due by April {m}, 2026"


def test_files_are_read_and_filed_without_an_ai(nas0):
    from onenas import db, reading
    from onenas import config
    os.makedirs(os.path.join(config.DATA_ROOT, "Documents"), exist_ok=True)      # a move only goes into a folder that's there
    with db.connect() as c:
        for m in range(1, 5):
            _add(c, f"Documents/Utilities/bill{m}.pdf", BILL.format(m=m))
        _add(c, "Rentals/lease.pdf", "RESIDENTIAL LEASE AGREEMENT between Oak LLC (Landlord) and Dana (Tenant). The term ends August 31, 2026.")
        assert reading.process_batch(c, []) == 5
        new = _add(c, "Inbox/scan0009.pdf", BILL.format(m=9))
        assert reading.process_batch(c, []) == 1 and reading.process_batch(c, []) == 0
        r = c.execute("SELECT * FROM items WHERE id = %s", (new,)).fetchone()
        assert (r["doc_type"], r["correspondent"], float(r["amount"]), str(r["expires"]), r["read_by"], r["status"]) == ("bill", "Piedmont Power & Light", 191.6, "2026-04-09", "rules", "done")
        s = c.execute("SELECT * FROM suggestions WHERE item_id = %s", (new,)).fetchone()
        assert s["to_path"].startswith("Documents/Utilities/") and "4 files like this one" in s["reason"]
        assert not c.execute("SELECT 1 FROM suggestions WHERE item_id <> %s AND to_path LIKE 'Documents/%%' AND from_path LIKE 'Documents/%%' AND reason LIKE '%%like this%%'", (new,)).fetchone()   # filed ones stay put
    hits = nas0.get("/api/search?q=electric&mode=semantic").json()["results"]
    assert hits and hits[0]["path"].endswith(".pdf")
    cfg = nas0.get("/api/config").json()
    assert "ai" not in [a["id"] for a in cfg["addons"]] and nas0.post("/api/ask", json={"messages": [{"role": "user", "content": "x"}]}).status_code == 404
    assert "ai" not in [x["key"] for x in nas0.get("/api/selfcheck").json()["checks"]]


def test_files_read_before_meaning_was_on_follow(nas0, monkeypatch):
    from onenas import db, meaning, reading
    with db.connect() as c:
        monkeypatch.setattr(meaning, "ready", lambda: False)
        i = _add(c, "a/bill.pdf", BILL.format(m=3))
        reading.process_batch(c, [])
        assert c.execute("SELECT embedding FROM items WHERE id = %s", (i,)).fetchone()["embedding"] is None
        r = nas0.get("/api/search?q=power").json()
        assert not r["note"] and r["results"]                    # by words, without a nagging note
        monkeypatch.setattr(meaning, "ready", lambda: True)
        assert nas0.get("/api/meaning").json()["left"] == 1 and reading.embed_older(c) == 1 and reading.embed_older(c) == 0


def test_the_ai_comes_first_and_rules_fill_its_blanks(monkeypatch):
    from onenas import config, db, meaning, reading
    reset_db()
    c0 = client()
    monkeypatch.setattr(meaning, "ready", lambda: False)
    from addon_ai import ollama
    assert reading.ai() is ollama
    monkeypatch.setattr(ollama, "embed", lambda t, kind="document": [0.1] * config.EMBED_DIM)
    said = {"summary": "The March power bill.", "title": "Power bill", "doc_type": "bill", "correspondent": "Piedmont Power", "amount": 131.6, "doc_date": None, "expires": None, "category": "Home",
            "tags": ["power"], "suggested_folder": "", "suggested_name": "", "confidence": 0.1, "reason": ""}
    monkeypatch.setattr(ollama, "classify", lambda item, folders: dict(said))
    with db.connect() as c:
        i = _add(c, "Docs/b.pdf", BILL.format(m=3))
        old = _add(c, "Docs/old.pdf", BILL.format(m=4), status="done", read_by="rules")
        assert reading.process_batch(c, []) == 2                 # one read by rules before is read again
        r = c.execute("SELECT * FROM items WHERE id = %s", (i,)).fetchone()
        assert r["summary"] == "The March power bill." and str(r["doc_date"]) == "2026-03-03" and str(r["expires"]) == "2026-04-03" and float(r["amount"]) == 131.6
        assert c.execute("SELECT read_by FROM items WHERE id = %s", (old,)).fetchone()["read_by"] == "ai" and reading.process_batch(c, []) == 0

        def down(*a):
            raise reading.AIDown("asleep")
        monkeypatch.setattr(ollama, "classify", down)
        _add(c, "Docs/c.pdf", BILL.format(m=5))
        with pytest.raises(reading.AIDown):
            reading.process_batch(c, [])
    assert c0.get("/api/ai").json()["read"] == 2


def test_a_nas_that_used_ollama_gets_the_add_on(monkeypatch):
    from onenas import addons, config, db, reading
    reset_db()
    client(addons=())
    with db.connect() as c:
        _add(c, "Docs/b.pdf", BILL.format(m=3))
        assert config.OLLAMA_URL and reading.ai() is None
        with pytest.raises(reading.AIDown):                      # not read by rules meanwhile
            reading.process_batch(c, [])
        addons.adopt_ai(c)
        assert reading.ai() is not None and "ai" in addons.installed(c, max_age=0)
        addons.remove(c, "ai")
        addons.adopt_ai(c)                                       # taken off by hand stays off, and the rules take over
        assert "ai" not in addons.installed(c, max_age=0) and reading.process_batch(c, []) == 1


def test_running_the_ai_on_the_nas(monkeypatch, tmp_path):
    from onenas import config, db, meaning
    reset_db()
    import onenas.api  # noqa: F401
    monkeypatch.setenv("STATE_DIR", str(tmp_path))
    for k in ("OLLAMA_URL", "OLLAMA_MODEL", "VISION_MODEL", "SENSITIVE_CHECK"):
        monkeypatch.setattr(config, k, getattr(config, k))        # put back afterwards
    c = client()
    from addon_ai import local
    before = config.OLLAMA_URL
    monkeypatch.setattr(local, "bring_up", lambda: None)
    monkeypatch.setattr(meaning, "download", lambda: None)
    assert c.get("/api/ai").json()["local"]["on"] is False
    r = c.post("/api/ai/local", json={"on": True}).json()["local"]
    assert r["on"] and r["step"] == "fetching" and json.loads((tmp_path / "addons-services.json").read_text())["ids"] == ["ai.local"]
    assert config.OLLAMA_URL == before                            # the old one keeps working until this one's ready

    class R:
        def __init__(self, d=None, lines=()): self.d, self.lines = d, lines
        def json(self): return self.d
        def raise_for_status(self): pass
        def iter_lines(self): return [json.dumps(x).encode() for x in self.lines]
        def __enter__(self): return self
        def __exit__(self, *a): pass
    asked = []
    monkeypatch.setattr(local.requests, "get", lambda u, **k: R({"models": []}))
    monkeypatch.setattr(local.requests, "post", lambda u, **k: asked.append(k["json"]["model"]) or R(lines=[{"status": "pulling", "total": 10, "completed": 5}, {"status": "success"}]))
    local._go()
    assert asked == [local.MODEL] and config.OLLAMA_URL == local.URL and config.OLLAMA_MODEL == local.MODEL and c.get("/api/ai").json()["local"]["step"] == "ready"
    assert config.SENSITIVE_CHECK                                 # it was on with the AI before, so it stays on
    c.post("/api/ai/local", json={"on": False})
    assert config.OLLAMA_URL == before and json.loads((tmp_path / "addons-services.json").read_text())["ids"] == []
    c.put("/api/ai", json={"ollama_url": ""})
    c.post("/api/ai/local", json={"on": True})
    assert not config.SENSITIVE_CHECK                             # the first AI here: not every photo, unless asked
    c.post("/api/ai/local", json={"on": False})
    s = json.load(open(os.path.join(ROOT, "addons", "ai", "compose.local.json")))["services"]["ai-ollama"]
    assert "ports" not in s and s["cap_drop"] == ["ALL"] and not s["image"].endswith("latest")


def test_photo_tags(nas0, monkeypatch):
    from onenas import config, db, photo_tags, pictures
    monkeypatch.setattr(config, "PICTURE_SEARCH", True); monkeypatch.setattr(pictures, "ready", lambda: True)
    keys = list(photo_tags.THINGS)

    def one(i, x=1.0):
        v = [0.0] * 512; v[i] = x; return v
    monkeypatch.setattr(pictures, "text_vector", lambda p: one(list(photo_tags.THINGS.values()).index(p)))
    photo_tags._things.cache_clear()
    with db.connect() as c:
        ids = [_add(c, f"P/{n}.jpg", "", status="done", tags=t, locked=k) for n, t, k in (("a", ["mine"], False), ("b", [], False), ("c", [], True))]
        dog, beach = keys.index("dog"), keys.index("beach")
        for i, v in zip(ids, ([0.29 * a + 0.285 * b for a, b in zip(one(dog), one(beach))], one(dog, 0.2), one(dog, 0.4))):
            c.execute("INSERT INTO image_vectors (item_id, embedding) VALUES (%s, %s::vector)", (i, str(v)))
        assert photo_tags.next_batch(c) == 3 and photo_tags.next_batch(c) == 0
        got = [c.execute("SELECT tags FROM items WHERE id = %s", (i,)).fetchone()["tags"] for i in ids]
    assert got == [["mine", "dog", "beach"], [], []]              # not sure: no tag; edited by hand: left alone
    photo_tags._things.cache_clear()


def test_words_become_the_right_tokens(tmp_path, monkeypatch):
    from onenas import meaning
    vocab = ["[PAD]", "[UNK]", "[CLS]", "[SEP]", "roof", "##ing", "##er", "cafe", ",", "paid", "the"]
    (tmp_path / meaning.FILES["words"][1]).write_text("\n".join(vocab)); monkeypatch.setenv("MEANING_MODEL", str(tmp_path)); meaning._vocab.cache_clear()
    assert meaning.tokens("Paid the ROOFER, Café xyz") == [2, 9, 10, 4, 6, 8, 7, 1, 3] and len(meaning.tokens("roof " * 2000)) == meaning.LONGEST
    meaning._vocab.cache_clear()
    assert time.time() > 0


RESUME = """Jordan Avery
Denver, CO | jordan@example.com | 555-0100

PROFESSIONAL EXPERIENCE
Data Engineer, Northwind Insurance Company                    01/15/2022 - Present
- Built pipelines for claims, premium and coverage reports; cut manual work by 60%.
- Saved $120,000.00 a year.

EDUCATION
State University, B.S. Statistics, 05/2019

TECHNICAL SKILLS
Python, SQL, Spark
"""


def test_a_resume_is_a_resume():
    from onenas import config, facts
    r = facts.read({"name": "Jordan_Resume_DE.pdf", "kind": "pdf", "text_content": RESUME}, ["Northwind Insurance Company"])
    assert "resume" in config.DOC_TYPES
    assert (r["doc_type"], r["correspondent"], r["title"], r["category"]) == ("resume", "Jordan Avery", "Resume - Jordan Avery", "Work")
    assert r["amount"] is None and r["doc_date"] is None and r["expires"] is None       # those in it are the jobs'
    r = facts.read({"name": "cv.pdf", "kind": "pdf", "text_content": "RESUME\n" + RESUME})
    assert r["title"] == "Resume - Jordan Avery"
    # the word alone, or in another sense, isn't enough
    bill = "Cedar Water\nBill date: 03/01/2026\nAmount due: $42.10\nDue date: 03/20/2026\nService will resume once this is paid.\n"
    assert facts.read({"name": "water.pdf", "kind": "pdf", "text_content": bill})["doc_type"] == "bill"
    assert facts.kind("Work on the road will resume on Monday, weather permitting.")[0] is None
