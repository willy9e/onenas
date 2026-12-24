"""The AI on the NAS itself, quicker: what's reused between files, which pictures it looks at, how many threads it gets."""
import json
import os

import pytest
from conftest import ROOT, client, reset_db
from test_lighter import _add

pytestmark = pytest.mark.skipif(not os.environ.get("ONENAS_TESTS"), reason="needs the test database")


def test_what_is_the_same_for_every_file_comes_first():
    client(addons=("ai",))
    from addon_ai import ollama
    folders = [f"Docs/{i}" for i in range(200)]
    a, b = (ollama.build_prompt({"path": f"In/{n}.pdf", "name": f"{n}.pdf", "size": 5, "meta": {}, "text_content": n * 50}, folders) for n in ("one", "two"))
    same = len(os.path.commonprefix([a, b]))
    assert same > a.index("Docs/199") and a.index("In/one.pdf") > same - 5
    assert a.index("Return JSON") > a.index("In/one.pdf")                    # what to answer stays last


def test_snapshots_are_not_looked_at_by_the_ai(monkeypatch):
    reset_db()
    client(addons=("ai",))
    from addon_ai import ollama
    from onenas import config, db, meaning, photo_tags, pictures, reading
    monkeypatch.setattr(meaning, "ready", lambda: False)
    monkeypatch.setattr(ollama, "can_embed", lambda: False)
    monkeypatch.setattr(ollama, "before_reading", lambda conn: None)
    monkeypatch.setattr(pictures, "ready", lambda: True)
    monkeypatch.setattr(config, "PICTURE_SEARCH", True)
    # numbers: the first says "like a paper", the second "like a thing"
    monkeypatch.setattr(pictures, "text_vector", lambda p: [1.0, 0.0] + [0.0] * 510 if p in photo_tags.PAPERS else [0.0, 1.0] + [0.0] * 510)
    photo_tags._papers.cache_clear()
    looked = []
    monkeypatch.setattr(ollama, "vision_read", lambda path, ext: looked.append(os.path.basename(path)) or "Total due 12.00 " * 10)
    monkeypatch.setattr(ollama, "classify", lambda item, folders, model=None: {**ollama.parse_result("{}"), "summary": "x"})
    pics = {"receipt.jpg": (0.30, 0.20), "unsure.jpg": (0.25, 0.26), "beach.jpg": (0.18, 0.30), "asked.jpg": (0.18, 0.30)}
    with db.connect() as c:
        for n, (p, t) in pics.items():
            _add(c, f"Pictures of mine/{n}", "")
            c.execute("INSERT INTO image_vectors (item_id, embedding) SELECT id, %s::vector FROM items WHERE name = %s", (str([p, t] + [0.0] * 510), n))
        _add(c, "Pictures of mine/new.jpg", "")                                # photo search hasn't seen it: as before
        c.execute("UPDATE items SET vision_requested = true WHERE name = 'asked.jpg'")
        assert photo_tags.papers(c) == 4 and photo_tags.papers(c) == 0
        w, args = reading.waiting_sql()
        assert c.execute(f"SELECT count(*) AS n FROM items WHERE {w}", args).fetchone()["n"] == 4
        reading.process_batch(c, [], 10)
        assert sorted(looked) == ["asked.jpg", "new.jpg", "receipt.jpg", "unsure.jpg"]
        assert c.execute("SELECT status, read_by FROM items WHERE name = 'beach.jpg'").fetchone() == {"status": "done", "read_by": "rules"}
        assert c.execute(f"SELECT count(*) AS n FROM items WHERE {w}", args).fetchone()["n"] == 0       # and it isn't asked again
        # Tesseract found words in it after all: the AI gets those, without looking
        c.execute("UPDATE items SET text_content = 'Lost dog, call the number on this poster, reward' WHERE name = 'beach.jpg'")
        looked.clear()
        assert reading.process_batch(c, [], 10) == 1 and looked == []
        assert c.execute("SELECT read_by FROM items WHERE name = 'beach.jpg'").fetchone()["read_by"] == "ai"
    photo_tags._papers.cache_clear()
    w = open(os.path.join(ROOT, "app", "onenas", "worker.py")).read()
    assert w.index("photo_tags.papers, conn") < w.index("reading.process_plain, conn")


def test_threads_are_timed_once_and_kept_only_if_clearly_quicker(monkeypatch):
    import requests
    reset_db()
    client(addons=("ai",))
    from addon_ai import local, ollama
    from onenas import config, db
    monkeypatch.setattr(config, "OLLAMA_URL", local.URL)
    monkeypatch.setattr(config, "OLLAMA_MODEL", "gemma4:e2b")
    monkeypatch.setattr(local, "_cores", lambda: 12)
    speed, tried = {None: 40, 4: 25, 6: 18, 8: 16, 10: 22}, []

    def post(url, json=None, timeout=None):
        n = json["options"].get("num_thread")
        tried.append(n)
        if isinstance(speed[n], Exception):
            raise speed[n]
        per = speed[n] * 1e9 / sum(local.FILE)
        return type("R", (), {"raise_for_status": lambda s: None, "json": lambda s: {"prompt_eval_count": 400, "prompt_eval_duration": 400 * per, "eval_count": 40, "eval_duration": 40 * per}})()
    monkeypatch.setattr(local.requests, "post", post)

    def again():
        with db.connect() as c:
            db.set_state(c, "ai_threads", None)
            tried.clear()
            ollama.before_reading(c)
            return json.loads(db.get_state(c, "ai_threads") or "null")
    r = again()
    assert r["use"] == 8 and r["seconds"] == {"own": 40.0, "4": 25.0, "6": 18.0, "8": 16.0, "10": 22.0} and tried == [None, None, 4, 6, 8, 10]
    assert ollama._threads() == {"num_thread": 8}
    with db.connect() as c:
        ollama.before_reading(c)
    assert len(tried) == 6                                                     # once
    sent = []
    monkeypatch.setattr(ollama, "_post", lambda path, payload, timeout=600: sent.append(payload["options"]) or {"message": {"content": "{}"}})
    item = {"name": "a.pdf", "path": "a.pdf", "text_content": "x", "size": 1, "meta": {}}
    ollama.classify(item, [])
    monkeypatch.setattr(config, "OLLAMA_URL", "http://192.0.2.7:11434")         # another computer chooses for itself
    ollama.classify(item, [])
    assert sent[0]["num_thread"] == 8 and "num_thread" not in sent[1]
    monkeypatch.setattr(config, "OLLAMA_URL", local.URL)
    speed.update({4: 38, 6: 37, 8: 39, 10: 60})
    assert again()["use"] is None and ollama._threads() == {}                  # not clearly quicker: Ollama's own choice
    speed[None] = requests.ConnectionError("starting")
    assert again() is None                                                     # it's asked again next time
    speed[None] = KeyError("prompt_eval_count")
    assert again()["use"] is None
    monkeypatch.setattr(local, "_cores", lambda: 4)
    assert again()["seconds"] == {} and tried == []                            # nothing to choose between
    local._threads.update(at=0.0, n=None)


def test_a_model_that_never_stops_costs_one_file_not_the_queue(monkeypatch):
    import requests
    reset_db()
    cl = client(addons=("ai",))
    from addon_ai import ollama
    from onenas import config, db, meaning, reading
    monkeypatch.setattr(meaning, "ready", lambda: False)
    monkeypatch.setattr(ollama, "can_embed", lambda: False)
    monkeypatch.setattr(config, "OLLAMA_URL", "http://192.0.2.7:11434")
    monkeypatch.setattr(reading, "page_images", lambda path, ext, pages=3: [b"x"])
    asked, well = [], [True]

    class R:
        ok = True

        def __init__(self, d): self.d = d
        def raise_for_status(self): pass
        def json(self): return self.d

    def post(url, json=None, timeout=None, **k):
        text = json["messages"][-1]["content"]
        asked.append((text[:12], json["options"]["num_predict"]))
        if text.startswith("Reply with"):
            if not well[0]:
                raise requests.ReadTimeout("slow")
            return R({"message": {"content": "ready"}})
        if "stuck.pdf" in text:
            raise requests.ReadTimeout("slow")
        if text.startswith("Transcribe"):
            return R({"done_reason": "length", "message": {"content": "ACME HARDWARE\nTotal due 41.20\n" + "0 0 0 1\n" * 900}})
        return R({"message": {"content": '{"summary": "x"}'}})
    monkeypatch.setattr(ollama.requests, "post", post)
    long = "Statement for March 2026 from the power company, total amount due soon."
    with db.connect() as c:
        _add(c, "Docs/stuck.pdf", long)
        _add(c, "Docs/fine.pdf", long)
        _add(c, "Docs/loop.jpg", "")
        assert reading.process_batch(c, [], 5) == 3                              # no AIDown: the rest are read
        got = {r["name"]: r for r in c.execute("SELECT name, status, error, read_by, text_content FROM items")}
        assert got["stuck.pdf"]["status"] == "error" and "didn't finish" in got["stuck.pdf"]["error"]
        assert got["fine.pdf"]["read_by"] == got["loop.jpg"]["read_by"] == "ai"
        assert got["loop.jpg"]["text_content"].startswith("ACME HARDWARE\nTotal due 41.20") and len(got["loop.jpg"]["text_content"]) < 60
        assert all(n and n <= ollama.MOST_PAGE for _, n in asked)                # nothing is asked without a longest length
        # when it doesn't answer a simple question either, it's the AI: the file isn't blamed
        well[0] = False
        c.execute("UPDATE items SET status = 'extracted', error = NULL WHERE name = 'stuck.pdf'")
        with pytest.raises(reading.AIDown):
            reading.process_batch(c, [], 5)
        assert c.execute("SELECT status FROM items WHERE name = 'stuck.pdf'").fetchone()["status"] == "extracted"
        db.set_state(c, "ai_ok", "0")
    monkeypatch.setattr(ollama, "alive", lambda: True)
    r = cl.post("/api/ai/check").json()
    assert r["ok"] is False and "didn't answer a question" in r["message"]
    well[0] = True
    r = cl.post("/api/ai/check").json()
    assert r["ok"] is True, (r, asked[-2:])
    assert ollama.unrepeated("a long page. " + "Line one, line two, no loop here.") .endswith("no loop here.")


@pytest.mark.parametrize("many", [1, 3])
def test_no_second_question_when_there_is_nothing_to_ask_about(monkeypatch, tmp_path, many):
    import shutil

    from PIL import Image
    if not shutil.which("pdftoppm"):
        pytest.skip("needs pdftoppm")
    pikepdf = pytest.importorskip("pikepdf")
    reset_db()
    client(addons=("ai",))
    from addon_ai import ollama
    from onenas import config, db, meaning, reading
    monkeypatch.setattr(meaning, "ready", lambda: False)
    monkeypatch.setattr(ollama, "can_embed", lambda: False)
    monkeypatch.setattr(ollama, "before_reading", lambda conn: None)
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "AI_PARALLEL", many)
    (tmp_path / "Docs").mkdir()
    for n in ("tree.jpg", "note.jpg", "asked.jpg"):
        Image.new("RGB", (60, 40), "green").save(tmp_path / "Docs" / n)
    pdf = pikepdf.new()
    pdf.add_blank_page()
    pdf.save(tmp_path / "Docs" / "2025 Tax Organizer.pdf", encryption=pikepdf.Encryption(user="x", owner="y"))
    (tmp_path / "Docs" / "broken.pdf").write_bytes(b"%PDF-1.4 nothing here")
    seen, classified = [], []

    def post(path, payload, timeout=600):
        seen.append(1)
        return {"message": {"content": words.pop(0)}}
    monkeypatch.setattr(ollama, "_post", post)
    monkeypatch.setattr(ollama, "classify", lambda item, folders, model=None: classified.append(item["name"]) or {**ollama.parse_result("{}"), "summary": "x"})
    with db.connect() as c:
        def one(name, said):
            words[:] = [said]
            _add(c, f"Docs/{name}", "")
            if name == "asked.jpg":
                c.execute("UPDATE items SET vision_requested = true WHERE name = %s", (name,))
            if many > 1:                                    # a second file, so they're asked together
                _add(c, f"Docs/with {name}.txt", "Minutes of the garden club, read by the AI as always, every month.")
            reading.process_batch(c, [], 5)
            return c.execute("SELECT status, read_by, summary, error, ocr_source FROM items WHERE name = %s", (name,)).fetchone()
        words: list = []
        r = one("tree.jpg", "")
        assert (r["status"], r["read_by"], r["ocr_source"]) == ("done", "rules", "vision") and "tree.jpg" not in classified
        r = one("note.jpg", "Call the plumber about the kitchen tap on Monday morning")
        assert r["read_by"] == "ai" and "note.jpg" in classified
        r = one("asked.jpg", "")
        assert r["read_by"] == "ai" and "asked.jpg" in classified
        n = len(seen)
        r = one("2025 Tax Organizer.pdf", "")
        assert r["status"] == "done" and r["error"] is None and "password" in r["summary"] and len(seen) == n and "2025 Tax Organizer.pdf" not in classified
        assert c.execute("SELECT pdf_lock FROM items WHERE name = '2025 Tax Organizer.pdf'").fetchone()["pdf_lock"] == "ask"
        r = one("broken.pdf", "")
        assert r["status"] == "error" and "pages can't be shown" in r["error"]
        w, args = reading.waiting_sql()
        assert c.execute(f"SELECT count(*) AS n FROM items WHERE {w}", args).fetchone()["n"] == 0       # none comes round again
        # the ones an older version gave up on are done again
        c.execute("UPDATE items SET error = 'ai: Command ''[''pdftoppm'', ''-jpeg'']'' returned non-zero exit status 1.', tries = 3 WHERE name = 'broken.pdf'")
        c.execute(next(x for x in open(os.path.join(ROOT, "app", "onenas", "schema.sql")).read().split("\n") if x.startswith("UPDATE items SET status = 'extracted', error = NULL, tries = 0")))
        assert c.execute("SELECT status FROM items WHERE name = 'broken.pdf'").fetchone()["status"] == "extracted"
