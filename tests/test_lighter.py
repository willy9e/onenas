"""0.23.5: a scan that only writes what changed, big removals in batches, the AI looked for every minute
while it's away, ceilings and a size for the database and the document reader, and Download diagnostics."""
import json
import logging
import os
import subprocess
import time

import pytest

from conftest import ROOT, client, reset_db


@pytest.fixture()
def cl():
    reset_db()
    return client(addons=())


def _events(c):
    return {r["kind"]: r["n"] for r in c.execute("SELECT kind, count(*) AS n FROM file_events GROUP BY 1")}


def test_a_scan_writes_only_what_changed(cl, tmp_path, monkeypatch):
    from onenas import config, db, scanner
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    for i in range(30):
        (tmp_path / "Docs").mkdir(exist_ok=True)
        (tmp_path / "Docs" / f"f{i:02d}.txt").write_text("x")
    with db.connect() as c:
        assert scanner.scan(c) == 30
        c.execute("UPDATE items SET status = 'done', updated_at = now() - interval '3 days', seen_at = now() - interval '3 days'")
        before = {r["path"]: (r["updated_at"], r["xmin"]) for r in c.execute("SELECT path, updated_at, xmin::text AS xmin FROM items")}
        assert scanner.scan(c) == 30
        after = {r["path"]: (r["updated_at"], r["xmin"]) for r in c.execute("SELECT path, updated_at, xmin::text AS xmin FROM items")}
        assert after == before                                    # nothing happened: not one row was rewritten
        assert _events(c) == {}

        os.utime(tmp_path / "Docs" / "f00.txt", (1, 1700000000))           # changed
        (tmp_path / "Docs" / "f01.txt").write_text("longer")               # changed
        (tmp_path / "Docs" / "f02.txt").unlink()                           # gone
        (tmp_path / "Docs" / "new.txt").write_text("n")                    # added
        assert scanner.scan(c) == 30
        got = {r["path"]: (r["status"], r["xmin"]) for r in c.execute("SELECT path, status, xmin::text AS xmin FROM items")}
        assert _events(c) == {"changed": 2, "deleted": 1, "added": 1}
        assert got["Docs/f00.txt"][0] == got["Docs/f01.txt"][0] == got["Docs/new.txt"][0] == "new" and "Docs/f02.txt" not in got
        assert all(got[p] == ("done", before[p][1]) for p in before if p[-7:] not in ("f00.txt", "f01.txt", "f02.txt"))

        # one folder looked at by itself: what's gone from it goes, the rest of the index stays
        (tmp_path / "Other").mkdir()
        (tmp_path / "Other" / "o.txt").write_text("o")
        scanner.scan(c)
        (tmp_path / "Docs" / "f03.txt").unlink()
        (tmp_path / "Other" / "o.txt").unlink()
        scanner.scan(c, "Docs")
        paths = {r["path"] for r in c.execute("SELECT path FROM items")}
        assert "Docs/f03.txt" not in paths and "Other/o.txt" in paths
        stats = json.loads(db.get_state(c, "scan_stats"))
        assert stats[-1]["files"] == 31 and len(stats) == 4 and "seconds" in stats[-1]          # full scans only


def test_failed_files_are_still_tried_again_after_scans(cl, tmp_path, monkeypatch):
    """Every scan used to reset the clock the retry goes by, so a file that failed twice never got its third try."""
    from onenas import config, db, extract, scanner
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    (tmp_path / "a.pdf").write_text("x")
    with db.connect() as c:
        scanner.scan(c)
        c.execute("UPDATE items SET status = 'error', error = 'extract: timed out', tries = 1, updated_at = now() - interval '7 hours'")
        scanner.scan(c)
        assert extract.retry_failed(c) == 1


def test_big_removals_go_in_batches(cl):
    from onenas import db
    with db.connect() as c:
        with c.cursor() as cur:
            cur.executemany("INSERT INTO items (path, name, size) VALUES (%s, %s, 1)", [(f"V/@docker/x{i}", f"x{i}") for i in range(2300)] + [("V/keep.txt", "keep.txt")])
        seen = []
        real = c.execute

        class Spy:
            def __getattr__(self, k):
                return getattr(c, k)

            def execute(self, q, p=None):
                if str(q).startswith("DELETE"):
                    seen.append(len(p[0]))
                return real(q, p)
        assert db.delete_many(Spy(), "items", "path LIKE %s", ("V/@docker/%",), size=1000) == 2300
        assert seen == [1000, 1000, 300]
        assert [r["path"] for r in c.execute("SELECT path FROM items")] == ["V/keep.txt"]
        with pytest.raises(AssertionError):
            db.delete_many(c, "settings", "true")


def test_the_ai_is_looked_for_every_minute_and_on_request(monkeypatch):
    reset_db()
    cl = client(addons=("ai",))
    from addon_ai import ollama
    from onenas import config, db
    monkeypatch.setattr(config, "OLLAMA_URL", "http://127.0.0.1:9")            # nothing listens there
    t = time.time()
    assert ollama.alive() is False and time.time() - t < 6
    with db.connect() as c:
        db.set_state(c, "ai_ok", "0")
    r = cl.post("/api/ai/check").json()
    assert r["ok"] is False and "awake" in r["message"]
    with db.connect() as c:
        assert db.get_state(c, "ai_check") != "1"
    monkeypatch.setattr(ollama, "there", lambda: True)
    monkeypatch.setattr(ollama, "answers", lambda timeout=60: True)
    assert cl.post("/api/ai/check").json()["ok"] is True
    with db.connect() as c:
        assert db.get_state(c, "ai_check") == "1"                               # the worker picks reading up at its next look
    src = open(os.path.join(ROOT, "app", "onenas", "worker.py")).read()
    assert "ai_retry_at = time.time() + 60" in src and "a.alive()" in src and '"ai_check"' in src


def _env(tmp_path, text):
    (tmp_path / "tika").mkdir(exist_ok=True)
    for f in os.listdir(os.path.join(ROOT, "tika")):
        (tmp_path / "tika" / f).write_text(open(os.path.join(ROOT, "tika", f)).read())
    (tmp_path / ".env").write_text(text)
    subprocess.run(["sh", os.path.join(ROOT, "scripts", "upgrade-env.sh"), str(tmp_path)], check=True)
    return dict(ln.split("=", 1) for ln in (tmp_path / ".env").read_text().splitlines() if "=" in ln and not ln.startswith("#"))


def test_the_reader_and_database_get_a_size_and_a_ceiling(tmp_path):
    base = json.load(open(os.path.join(ROOT, "tika", "tika-config.json")))
    assert base["pipes"]["numClients"] == 2
    for n in (1, 3, 4):                                         # the same settings, but for how many read at once
        d = json.load(open(os.path.join(ROOT, "tika", f"tika-config-{n}.json")))
        assert d["pipes"].pop("numClients") == n and d["pipes"] == {k: v for k, v in base["pipes"].items() if k != "numClients"}
        assert {k: v for k, v in d.items() if k != "pipes"} == {k: v for k, v in base.items() if k != "pipes"}
    e = _env(tmp_path, "APPDATA=/a\nDB_USER=o\nDB_NAME=o\nREADER_CLIENTS=3\n")
    assert e["READER_CONFIG"] == "tika-config-3.json" and e["READER_LIMIT"] == f"{3 * (1024 + 700) + 1000}m" and e["DB_LIMIT"] == "4096m"
    e = _env(tmp_path, "APPDATA=/a\nDB_USER=o\nDB_NAME=o\nREADER_CLIENTS=2\nTIKA_MEMORY=2g\nDB_MEMORY=2GB\nREADER_CONFIG=old.json\n")
    assert e["READER_CONFIG"] == "tika-config.json" and e["READER_LIMIT"] == f"{2 * (2048 + 700) + 1000}m" and e["DB_LIMIT"] == "6144m"
    e = _env(tmp_path, "APPDATA=/a\nDB_USER=o\nDB_NAME=o\nREADER_MEMORY=9g\nDB_MEMORY_MAX=3g\n")              # your own ceilings win
    assert e["READER_LIMIT"] == "9g" and e["DB_LIMIT"] == "3g" and e["READER_CONFIG"] in ("tika-config.json", "tika-config-1.json", "tika-config-3.json", "tika-config-4.json")
    first = (tmp_path / ".env").read_text()
    subprocess.run(["sh", os.path.join(ROOT, "scripts", "upgrade-env.sh"), str(tmp_path)], check=True)
    assert (tmp_path / ".env").read_text() == first
    y = open(os.path.join(ROOT, "docker-compose.yml")).read()
    db_part, tika_part = y.split("\n  tika:")[0], y.split("\n  tika:")[1].split("\n  worker:")[0]
    assert "mem_limit: ${DB_LIMIT:-4g}" in db_part and "mem_limit: ${READER_LIMIT:-4g}" in tika_part
    assert "tika/${READER_CONFIG:-tika-config.json}:/tika-config.json:ro" in tika_part


def test_warnings_are_kept_for_diagnostics_and_a_flood_is_capped(cl):
    from onenas import db, keeplog
    keeplog._proc = "worker"
    h = keeplog._Keep(level=logging.WARNING)
    lg = logging.getLogger("onenas.test")
    lg.addHandler(h)
    try:
        for i in range(400):
            lg.warning("couldn't read U/file-%d.pdf: took too long", i)
        keeplog.flush()
        with db.connect() as c:
            assert "250 more lines" in keeplog.recent(c, 500)["worker"][0]        # 150 kept of the 400, and it says so
        for i in range(120):
            lg.warning("second lot %d", i)
        keeplog.flush()
        keeplog.KEEP, kept = 200, keeplog.KEEP
        lg.error("password=hunter2 for http://me:pw@host/x")
        keeplog.flush()
        keeplog.KEEP = kept
    finally:
        lg.removeHandler(h)
        keeplog._proc = ""
    with db.connect() as c:
        n = c.execute("SELECT count(*) AS n FROM log_lines WHERE proc = 'worker'").fetchone()["n"]
        lines = keeplog.recent(c, 500)["worker"]
    assert n == 200 and "ERROR" in lines[-1]


def test_download_diagnostics(cl, tmp_path, monkeypatch):
    from onenas import config, db, diagnostics, scanner
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    (tmp_path / "Docs").mkdir()
    (tmp_path / "Docs" / "a.txt").write_text("the contents of the file")
    with db.connect() as c:
        scanner.scan(c)
        c.execute("INSERT INTO items (path, name, size, status, error) VALUES ('Docs/big 1.pdf', 'big 1.pdf', 1, 'error', 'extract: 408 from http://tika:9998/rmeta for /data/Docs/big 1.pdf'), "
                  "('Docs/big 2.pdf', 'big 2.pdf', 1, 'error', 'extract: 408 from http://tika:9998/rmeta for /data/Docs/big 2.pdf')")
        c.execute("INSERT INTO log_lines (proc, level, name, text) VALUES ('worker', 'WARNING', 'onenas.ai', 'no answer; token=abc123 Authorization: Bearer_xyz sent to someone@example.com')")
    r = cl.get("/api/diagnostics")
    t = r.text
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"] and "onenas-diagnostics-" in r.headers["content-disposition"]
    for part in ("== this NAS", "== containers", "== add-ons", "== AI", "== last full scans", "== what's indexed", "== database", "== drives and volumes", "== last warnings: worker"):
        assert part in t, part
    assert "couldn't be read:" not in t, [x for x in t.splitlines() if "couldn't be read:" in x]
    assert "2 x extract: N from <address> for <path>" in t and "1 files in" in t
    assert "abc123" not in t and "Bearer_xyz" not in t and "someone@" not in t and "***@example.com" in t
    assert "the contents of the file" not in t
    with db.connect() as c:
        for r0 in c.execute("SELECT value FROM settings WHERE key IN ('password_hash', 'secret_key', 'calendar_token', 'ha_token')"):
            assert str(r0["value"]).strip('"') not in t
    assert diagnostics.scrub("api_key: sk-123 and passwd=x") == "api_key: *** and passwd=***"
    from onenas import accounts
    monkeypatch.setattr(accounts, "runs_it", lambda *a: False)
    assert cl.get("/api/diagnostics").status_code == 403


def test_the_drive_list_is_read_while_its_folder_is_being_swapped(tmp_path, monkeypatch):
    from onenas import storage
    monkeypatch.setattr(storage, "STATE_DIR", str(tmp_path))
    (tmp_path / "storage.old").mkdir()
    (tmp_path / "storage.old" / "checked").write_text("before")
    assert storage._file("checked") == "before"
    (tmp_path / "storage").mkdir()
    (tmp_path / "storage" / "checked").write_text("now")
    assert storage._file("checked") == "now" and storage._file("nothing") is None


# ---------------------------------------------------------------- 0.23.6

def _add(c, path, text, status="extracted", **more):
    cols = {"path": path, "name": path.rsplit("/", 1)[-1], "ext": "." + path.rsplit(".", 1)[-1], "size": 100, "text_content": text, "status": status, **more}
    return c.execute(f"INSERT INTO items ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id", list(cols.values())).fetchone()["id"]


def test_the_main_folder_inside_a_volume_is_not_indexed_twice(cl, tmp_path, monkeypatch):
    """A UGREEN's /home is a part of /volume2: add Volume 2 and the main folder is there again, as Volume2/@home/me."""
    from onenas import config, db, scanner, storage
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    for p in ("Docs/a.txt", "Volume2/@home/me/Docs/a.txt", "Volume2/@home/other/c.txt", "Volume2/Shared/b.txt"):
        (tmp_path / p).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / p).write_text("x")
    monkeypatch.setattr(storage, "configured", lambda conn: [{"name": "Volume2", "path": "/volume2"}])
    monkeypatch.setattr(storage, "offline", lambda conn: [])
    real, again = os.stat, str(tmp_path / "Volume2" / "@home" / "me")
    monkeypatch.setattr(scanner.os, "stat", lambda p, *a, **k: real(str(tmp_path) if str(p) == again else p, *a, **k))     # the same folder by another road
    with db.connect() as c:
        _add(c, "Volume2/@home/me/Docs/a.txt", "x", status="done")              # what an older version had indexed there
        c.execute("INSERT INTO file_events (kind, path, size) VALUES ('added', 'Volume2/@home/me/Docs/a.txt', 1)")
        assert scanner.scan(c) == 3
        assert {r["path"] for r in c.execute("SELECT path FROM items")} == {"Docs/a.txt", "Volume2/@home/other/c.txt", "Volume2/Shared/b.txt"}
        assert _events(c).get("deleted") is None and not c.execute("SELECT 1 FROM file_events WHERE path LIKE 'Volume2/@home/me/%%'").fetchone()
        assert scanner.main_twice(c) == {"Volume2/@home/me"}
        assert scanner.scan(c, "Volume2") == 2 and scanner.main_twice(c) == {"Volume2/@home/me"}
    names = [f["name"] for f in cl.get("/api/browse", params={"path": "Volume2/@home"}).json()["folders"]]
    assert names == ["other"]


def test_the_main_folder_named_by_the_mount_list_is_left_out_too(cl, tmp_path, monkeypatch):
    from onenas import config, db, scanner, storage
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    for p in ("Docs/a.txt", "Volume2/@home/me/Docs/a.txt", "Volume2/Shared/b.txt"):
        (tmp_path / p).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / p).write_text("x")
    monkeypatch.setattr(storage, "configured", lambda conn: [{"name": "Volume2", "path": "/volume2"}])
    monkeypatch.setattr(storage, "offline", lambda conn: [])
    monkeypatch.setattr(storage, "overview", lambda conn: {"volumes": [{"name": "Volume2", "main_inside": "@home/me", "indexed": "added"}, {"name": "V3", "main_inside": "", "indexed": "added"}]})
    with db.connect() as c:
        assert scanner.scan(c) == 2 and {r["path"] for r in c.execute("SELECT path FROM items")} == {"Docs/a.txt", "Volume2/Shared/b.txt"}


def test_files_with_nothing_for_the_ai_get_the_rules(monkeypatch):
    reset_db()
    cl = client(addons=("ai",))
    from addon_ai import ollama
    from onenas import config, db, meaning, reading
    monkeypatch.setattr(meaning, "ready", lambda: False)
    monkeypatch.setattr(ollama, "embed", lambda t, kind="document": [0.1] * config.EMBED_DIM)
    asked = []
    said = {"summary": "A bill.", "title": "Bill", "doc_type": "bill", "correspondent": "", "amount": None, "doc_date": None, "expires": None, "category": "Home",
            "tags": [], "suggested_folder": "", "suggested_name": "", "confidence": 0.1, "reason": ""}
    monkeypatch.setattr(ollama, "classify", lambda item, folders: asked.append(item["path"]) or dict(said))
    monkeypatch.setattr(ollama, "vision_read", lambda full, ext: asked.append("eyes:" + os.path.basename(full)) or "Seen: a receipt for forty dollars from the hardware store, paid by card.")
    monkeypatch.setattr(config, "VISION_MODE", "scans")
    text = "Statement for March 2026 from Piedmont Power and Light. Total amount due $131.60, payment due by April 3."
    with db.connect() as c:
        for i in range(30):
            _add(c, f"Backup/Library/Caches/blob-{i}.plist", text if i % 2 else None)       # of no kind OneNAS knows, text or not
        _add(c, "Backup/empty.docx", None)
        _add(c, "Backup/photo.xmp", "<x:xmpmeta>" + "k" * 80)
        _add(c, "Docs/bill.pdf", text)
        _add(c, "Docs/scan.pdf", "")                                                          # a scan: nothing read, so the AI looks at it
        _add(c, "Backup/site/logo.svg", "")                                                   # drawn, not scanned: never for the AI's eyes
        _add(c, "Backup/site/favicon.ico", None)
        old = _add(c, "Docs/old.docx", text, status="done", read_by="rules")                 # read by rules while the AI was away
        stale = _add(c, "Docs/blank.docx", "", status="done", read_by="rules")
        assert cl.get("/api/ai").json()["waiting"] == 3
        assert reading.process_batch(c, []) == 37
        assert sorted(asked) == ["Docs/bill.pdf", "Docs/old.docx", "Docs/scan.pdf", "eyes:scan.pdf"]
        by = {r["path"]: r["read_by"] for r in c.execute("SELECT path, read_by FROM items WHERE status = 'done'")}
        assert by["Backup/site/logo.svg"] == by["Backup/site/favicon.ico"] == "rules"
        assert len(by) == 38 and by["Docs/bill.pdf"] == by["Docs/scan.pdf"] == by["Docs/old.docx"] == "ai"
        assert by["Backup/empty.docx"] == by["Backup/photo.xmp"] == by["Backup/Library/Caches/blob-1.plist"] == "rules"
        assert reading.process_batch(c, []) == 0 and len(asked) == 4                          # and they aren't asked for again, ever
        assert c.execute("SELECT read_by FROM items WHERE id = %s", (stale,)).fetchone()["read_by"] == "rules" and old
        assert cl.get("/api/ai").json()["waiting"] == 0

        # the AI's computer asleep: what needs no AI is still finished
        def down(item, folders):
            raise reading.AIDown("asleep")
        monkeypatch.setattr(ollama, "classify", down)
        _add(c, "Backup/more.plist", None)
        _add(c, "Docs/next.pdf", text)
        with pytest.raises(reading.AIDown):
            reading.process_batch(c, [])
        assert {r["path"]: r["status"] for r in c.execute("SELECT path, status FROM items WHERE path IN ('Backup/more.plist', 'Docs/next.pdf')")} == {"Backup/more.plist": "done", "Docs/next.pdf": "extracted"}


def test_files_with_nothing_for_the_ai_dont_wait_for_it(monkeypatch):
    """0.23.9 did them 200 at a time before each handful for the AI: 58,000 of a laptop's backup took the
    AI's 18 hours. The worker's quick loop does them now, a stretch of time each turn, AI or no AI."""
    reset_db()
    cl = client(addons=("ai",))
    from addon_ai import ollama
    from onenas import config, db, meaning, reading, tasks
    monkeypatch.setattr(meaning, "ready", lambda: False)
    embedded = []
    monkeypatch.setattr(reading, "can_embed", lambda: True)
    monkeypatch.setattr(reading, "embed", lambda text, kind="document": embedded.append(text) or [0.1] * config.EMBED_DIM)
    asked = []

    def down(item, folders):
        asked.append(item["path"])
        raise reading.AIDown("asleep")
    monkeypatch.setattr(ollama, "classify", down)
    monkeypatch.setattr(tasks, "_idle", {})
    text = "Statement for March 2026 from Piedmont Power and Light. Total amount due $131.60, payment due by April 3."
    with db.connect() as c:
        with c.cursor() as cur:
            cur.executemany("INSERT INTO items (path, name, ext, size, status, mime) VALUES (%s, %s, '.plist', 10, 'extracted', 'application/octet-stream')",
                            [(f"Backup/Library/Caches/blob-{i}.plist", f"blob-{i}.plist") for i in range(650)])
        _add(c, "Docs/bill.pdf", text)
        t = time.time()
        assert tasks.run_for("ai", reading.process_plain, c, [], seconds=20) == 650          # all of them in one turn, batch after batch
        took = time.time() - t
        assert took < 15, f"650 files by the rules took {took:.1f} s"
        assert asked == [] and c.execute("SELECT count(*) AS n FROM items WHERE status = 'done' AND read_by = 'rules'").fetchone()["n"] == 650
        assert c.execute("SELECT status FROM items WHERE path = 'Docs/bill.pdf'").fetchone()["status"] == "extracted"      # the AI's, left for it
        assert reading.process_plain(c, []) == 0
        # and no model is run for the meaning of a file there's only a name of: 650 runs, and 3 kB each in the index
        assert embedded == [] and c.execute("SELECT count(*) AS n FROM items WHERE embedding IS NOT NULL").fetchone()["n"] == 0
        _add(c, "Docs/empty.docx", None)                    # a kind OneNAS knows, nothing in it: the rules, and its name's meaning
        assert reading.process_plain(c, []) == 1 and len(embedded) == 1 and "empty.docx" in embedded[0]

        # the AI's own thread, at the same files at the same moment, steps aside: nothing is read twice
        _add(c, "Backup/more.plist", None)
        assert reading._plain.acquire(blocking=False)
        try:
            assert reading.process_plain(c, []) == 0
        finally:
            reading._plain.release()
        assert reading.process_plain(c, []) == 1

        # diagnostics say which pictures wait for the AI's eyes, and where: papers, or a folder of snapshots
        for p in ("Phone/2026/receipt.jpg", "Phone/2026/whiteboard.jpg", "Scans/In/letter.png", "Backup/site/logo.svg"):
            _add(c, p, "")
        assert reading.process_plain(c, []) == 1                                             # the drawing: the rules', at once
    t = cl.get("/api/diagnostics").text
    assert "waiting for the AI: image 3, pdf 1" in t
    assert "pictures waiting for the AI, by type: .jpg 2, .png 1" in t and "pictures waiting for the AI, by folder: Phone/2026 2, Scans/In 1" in t
    w = open(os.path.join(ROOT, "app", "onenas", "worker.py")).read()
    quick = w.split("def connections_loop():")[1].split("\ndef ")[0]
    assert 'tasks.run_for("ai", reading.process_plain, conn, _folders, seconds=20)' in quick
    assert quick.index("reading.process_plain") < quick.index("wait_while_busy")            # before the jobs that wait while someone's using OneNAS


def test_compact_database(cl, monkeypatch):
    from onenas import compact, db, selfcheck
    with db.connect() as c:
        with c.cursor() as cur:
            cur.executemany("INSERT INTO items (path, name, size, text_content) VALUES (%s, %s, 1, %s)", [(f"V/x{i}", f"x{i}", ("word%d " % i) * 150) for i in range(6000)])
        c.execute("ANALYZE items")
        full = compact.look(c)
        assert full["free"] == 0 and not full["worth"] and not full["running"]          # a table full of rows has no room to give back
        db.delete_many(c, "items", "path LIKE 'V/x%%' AND path <> 'V/x1'")
        c.execute("ANALYZE items")
        room = compact.look(c)
        t = {x["name"]: x for x in room["tables"]}
        assert t["items"]["free"] > 0.7 * (t["items"]["size"] - 2_000_000) and not room["worth"]          # real, but megabytes: not worth a warning
    assert cl.post("/api/database/compact").json() == {"ok": True}
    assert cl.get("/api/database").json()["running"] is True
    r = cl.post("/api/selfcheck/database").json()
    assert r["state"] == "warn" and "being compacted" in r["said"]
    with db.connect() as c:
        before = after = c.execute("SELECT pg_table_size('items') AS b").fetchone()["b"]
        for _ in range(30):
            compact.run(c)
            after = c.execute("SELECT pg_table_size('items') AS b").fetchone()["b"]
            if after < before / 5:
                break
            time.sleep(1)       # a write that began before the removal is still open somewhere in this PostgreSQL: until it ends, the rows are kept for it
        assert after < before / 5 and c.execute("SELECT count(*) AS n FROM items").fetchone()["n"] == 1
    d = cl.get("/api/database").json()
    assert d["running"] is False and d["last"]["after"] < d["last"]["before"] and d["free"] == 0
    monkeypatch.setattr(compact, "look", lambda conn: {"size": 5_300_000_000, "tables": [], "free": 4_100_000_000, "worth": True, "running": False, "last": None})
    r = cl.post("/api/selfcheck/database").json()
    assert r["state"] == "warn" and "4.1 GB" in r["said"] and r["link"] == "act:dbCompact"
    assert selfcheck.database()["link"] == "act:dbCompact"
    # less than that isn't worth a warning, but the button is there; a few megabytes don't get one
    monkeypatch.setattr(compact, "look", lambda conn: {"size": 5_170_000_000, "tables": [], "free": 1_342_000_000, "worth": False, "running": False, "last": None})
    r = cl.post("/api/selfcheck/database").json()
    assert r["state"] == "ok" and "1.3 GB" in r["said"] and r["link"] == "act:dbCompact"
    monkeypatch.setattr(compact, "look", lambda conn: {"size": 5_170_000_000, "tables": [], "free": 20_000_000, "worth": False, "running": False, "last": None})
    r = cl.post("/api/selfcheck/database").json()
    assert r["state"] == "ok" and "empty room" not in r["said"] and not r["link"]
    js = open(os.path.join(ROOT, "app", "web", "src", "check.ts")).read()
    assert 'c.state !== "ok" || c.link.startsWith("act:")' in js
    assert 'dbCompact: "Compact"' in js and "/api/database/compact" in js
    w = open(os.path.join(ROOT, "app", "onenas", "worker.py")).read()
    assert "compact.run(conn)" in w and 'if ai_ok is None and db.get_state(conn, "ai_ok") == "0":' in w


def test_compact_waits_for_a_backup_without_holding_up_the_pages(cl):
    """A backup keeps every table open until it's done. Compact, pressed meanwhile, stood in line for the table to itself,
    and every page that needed it stood behind Compact, for as long as the backup took."""
    import threading
    import psycopg
    from onenas import compact, db
    assert cl.post("/api/database/compact").json() == {"ok": True}
    with db.connect() as c:
        db.set_state(c, "compacted", None)
    with db.connect() as dump, db.connect() as page:
        with dump.transaction():                                # as pg_dump does
            dump.execute("SELECT count(*) FROM items").fetchone()

            def work():
                with db.connect() as w:
                    compact.run(w)
            t = threading.Thread(target=work)
            t.start()
            page.execute("SET statement_timeout = '3s'")
            try:
                for _ in range(10):
                    page.execute("SELECT count(*) FROM items").fetchone()
                    time.sleep(0.1)
            except psycopg.errors.QueryCanceled:
                pytest.fail("a page waited for the backup to end")
            finally:
                page.execute("RESET statement_timeout")
            t.join(30)
            assert not t.is_alive()
            assert cl.get("/api/database").json()["running"] is True and cl.get("/api/database").json()["last"] is None          # still to do
    with db.connect() as c:
        compact.run(c)                                          # the worker's next round, once the backup is done
    d = cl.get("/api/database").json()
    assert d["running"] is False and d["last"]


def test_empty_room_counts_the_indexes_and_not_long_texts(cl):
    from onenas import compact, db
    def items(c):
        return compact.look(c)["tables"][0]
    with db.connect() as c:
        # long texts are kept apart from their rows, and pg_stats' widths leave them out: they aren't empty room
        c.execute("""INSERT INTO items (path, name, size, text_content) SELECT 'D/' || i, i::text, 1,
                     (SELECT string_agg(md5((i * 1000 + g)::text), ' ') FROM generate_series(1, 300) g) FROM generate_series(1, 1500) i""")
        c.execute("VACUUM ANALYZE items")
        r = c.execute(compact.ROWS, ("items",)).fetchone()
        assert r["pieces"] > 0 and r["long"] > 10 * r["heap"]
        assert items(c)["free"] == 0
        # files that came and went: the rows at the end of the table give their room back by themselves, the indexes don't
        c.execute("TRUNCATE items CASCADE")
        c.execute("INSERT INTO items (path, name, size, hash) SELECT 'V/' || md5(i::text), md5(i::text), i, md5(i::text) FROM generate_series(1, 30000) i")
        c.execute("DELETE FROM items WHERE size > 300")
        c.execute("VACUUM ANALYZE items")
        r, full = c.execute(compact.ROWS, ("items",)).fetchone(), items(c)
        assert r["heap"] < 1_000_000 and full["free"] > 5_000_000
        compact.run(c)
        now = items(c)
        assert now["free"] == 0 and full["free"] <= full["size"] - now["size"]             # never promises more than it wins back


def test_diagnostics_says_what_is_waiting_and_the_add_ons_real_version(monkeypatch):
    reset_db()
    cl = client(addons=("ai",))
    from onenas import __version__, changes, db
    with db.connect() as c:
        _add(c, "Docs/bill.pdf", "Statement for March 2026. Total amount due $131.60, payment due by April 3.")
        _add(c, "Backup/a.plist", None)
        c.execute("UPDATE addons SET version = '0.1.0' WHERE id = 'ai'") if c.execute("SELECT to_regclass('addons') AS t").fetchone()["t"] else None
        changes.hold(c, "1,200 files were removed at once")
        db.set_state(c, "main_twice", '["Volume2/@home/me"]')
    t = cl.get("/api/diagnostics").text
    assert "couldn't be read:" not in t, [x for x in t.splitlines() if "couldn't be read:" in x]
    assert f"ai: {__version__} (first added as" in t
    assert "waiting for the AI: pdf 1" in t and "waiting for the rules (nothing in them for the AI): other 1" in t
    assert "1,200 files were removed at once" in t and "['Volume2/@home/me']" in t and "empty room that compacting would give back" in t


# ---------------------------------------------------------------- 0.23.7

def test_quick_jobs_get_a_stretch_of_time_not_one_batch(monkeypatch):
    from onenas import tasks
    left = [30]

    def batch():
        time.sleep(0.02)
        n = min(8, left[0])
        left[0] -= n
        return n
    monkeypatch.setattr(tasks, "_idle", {})
    assert tasks.run_for("pictures", batch, seconds=0.05) in (16, 24) and left[0] > 0          # as many batches as fit, then the next job's turn
    rest = left[0]
    assert tasks.run_for("pictures", batch, seconds=5) == rest and left[0] == 0                 # the rest, and it stops when there's no more
    assert tasks.run_for("pictures", batch, seconds=5) == 0                                     # not asked again for a minute
    assert tasks._idle[("pictures", batch.__qualname__)] > time.time() + 50
    w = open(os.path.join(ROOT, "app", "onenas", "worker.py")).read()
    main_loop = w.split("def main():")[1]
    assert 'tasks.run_for("pictures", pictures.next_batch, conn)' in w and "target=long_loop" in w and "target=ai_loop" in w
    assert "reading.process_batch" not in main_loop and "_ai_more.set()" in main_loop          # the AI no longer holds up reading files from disk
    long = w.split("def long_loop():")[1].split("\ndef ")[0]
    assert "transcribe_next" in long and "captions_next" in long and "sensitive.next_batch" in long and "transcribe_next" not in w.split("def connections_loop():")[1].split("\ndef ")[0]


def test_several_files_are_given_to_the_ai_at_once_and_a_model_just_for_filing(monkeypatch):
    import threading
    reset_db()
    cl = client(addons=("ai",))
    from addon_ai import ollama
    from onenas import config, db, meaning, reading
    monkeypatch.setattr(meaning, "ready", lambda: False)
    monkeypatch.setattr(ollama, "embed", lambda t, kind="document": [0.1] * config.EMBED_DIM)
    said = {"summary": "A bill.", "title": "Bill", "doc_type": "bill", "correspondent": "", "amount": None, "doc_date": None, "expires": None, "category": "Home",
            "tags": [], "suggested_folder": "", "suggested_name": "", "confidence": 0.1, "reason": ""}
    now, most, lock = [0], [0], threading.Lock()

    def classify(item, folders, model=None):
        with lock:
            now[0] += 1
            most[0] = max(most[0], now[0])
        time.sleep(0.15)
        with lock:
            now[0] -= 1
        if item["name"] == "down.pdf":
            raise reading.AIDown("asleep")
        if item["name"] == "bad.pdf":
            raise ValueError("no JSON in the answer")
        return dict(said)
    monkeypatch.setattr(ollama, "classify", classify)
    text = "Statement for March 2026 from Piedmont Power and Light. Total amount due $131.60, payment due by April 3."
    with db.connect() as c:
        for i in range(4):
            _add(c, f"Docs/b{i}.pdf", text)
        monkeypatch.setattr(config, "AI_PARALLEL", 1)
        assert reading.process_batch(c, [], 2) == 2 and most[0] == 1
        monkeypatch.setattr(config, "AI_PARALLEL", 3)
        _add(c, "Docs/bad.pdf", text)
        assert reading.process_batch(c, [], 5) == 3 and most[0] == 3                          # three asked together
        st = {r["path"]: (r["status"], r["read_by"]) for r in c.execute("SELECT path, status, read_by FROM items")}
        assert st["Docs/bad.pdf"][0] == "error" and sum(1 for v in st.values() if v == ("done", "ai")) == 4
        _add(c, "Docs/down.pdf", text)
        _add(c, "Docs/c1.pdf", text)
        with pytest.raises(reading.AIDown):
            reading.process_batch(c, [], 5)
        st = {r["path"]: r["status"] for r in c.execute("SELECT path, status FROM items")}
        assert st["Docs/c1.pdf"] == "done" and st["Docs/down.pdf"] == "extracted"             # what was answered is kept; the rest waits

    # a model only for filing, and the speed test
    sent = []
    monkeypatch.undo()
    monkeypatch.setattr(ollama, "_post", lambda path, payload, timeout=600: sent.append(payload["model"]) or {"message": {"content": "{}"}})
    monkeypatch.setattr(config, "OLLAMA_MODEL", "big:26b")
    monkeypatch.setattr(config, "FILING_MODEL", "")
    ollama.classify({"name": "a.pdf", "path": "a.pdf", "text_content": "x", "kind": "pdf", "ext": ".pdf", "size": 1, "meta": {}}, [])
    r = cl.put("/api/ai", json={"filing_model": "small:4b", "ai_parallel": 9}).json()
    assert r["values"]["filing_model"] == "small:4b" and r["values"]["ai_parallel"] == 4
    ollama.classify({"name": "a.pdf", "path": "a.pdf", "text_content": "x", "kind": "pdf", "ext": ".pdf", "size": 1, "meta": {}}, [])
    assert sent == ["big:26b", "small:4b"]
    assert cl.post("/api/ai/speed", json={"parallel": 2}).status_code == 400                   # nothing long enough to measure with
    with db.connect() as c:
        for i in range(4):
            _add(c, f"Docs/long{i}.pdf", text * 6, status="done", read_by="ai")
        before = c.execute("SELECT md5(string_agg(id || coalesce(summary, '') || status, ',' ORDER BY id)) AS h FROM items").fetchone()["h"]
    sent.clear()
    r = cl.post("/api/ai/speed", json={"model": "other:1b", "parallel": 2}).json()
    assert r["model"] == "other:1b" and r["parallel"] == 2 and r["files"] == 4 and r["failed"] == 0 and r["per_minute"] > 0 and sent == ["other:1b"] * 5
    assert cl.post("/api/ai/speed", json={}).json()["model"] == "small:4b"
    with db.connect() as c:
        assert c.execute("SELECT md5(string_agg(id || coalesce(summary, '') || status, ',' ORDER BY id)) AS h FROM items").fetchone()["h"] == before
    cl.put("/api/ai", json={"filing_model": "", "ai_parallel": 1})


def test_diagnostics_shows_each_jobs_backlog_pace_and_memory(cl, monkeypatch):
    from onenas import db, tasks
    monkeypatch.setattr(tasks, "_mem_by", {})
    monkeypatch.setattr(tasks, "_mem_bytes", iter([100 * 1048576, 420 * 1048576, 420 * 1048576, 430 * 1048576]).__next__)
    with tasks.running("pictures"):
        pass
    with tasks.running("pictures"):
        pass
    snap = tasks.snapshot()
    assert snap["mem_by"]["pictures"] == {"peak": 430 * 1048576, "grew": 320 * 1048576}
    monkeypatch.setattr(tasks, "_waiting", lambda conn: {"pictures": 12000, "faces": 0, "thumbs": 300})
    with db.connect() as c:
        c.execute("INSERT INTO task_counts (key, slot, n) VALUES ('pictures', now() - interval '20 minutes', 4000), ('pictures', now() - interval '5 hours', 9000), ('thumbs', now() - interval '3 days', 50)")
        db.set_state(c, "tasks:worker", json.dumps({**snap, "at": time.time()}))
    t = cl.get("/api/diagnostics").text
    assert "couldn't be read:" not in t, [x for x in t.splitlines() if "couldn't be read:" in x]
    assert "pictures: 12,000 waiting, 4,000 done in the last hour, 13,000 in the last day, about 3.0 h to go at that pace" in t
    assert "thumbs: 300 waiting, 0 done in the last hour, 0 in the last day, and none done in the last day" in t
    assert "worker / pictures: 430 MB in use when it last finished, grew by up to 320 MB during one run" in t


class _FakeRuntime:
    """onnxruntime, as far as the chip test uses it: a chip that's there or not, faster or not, right or not."""
    __version__ = "9.9"

    def __init__(self, there=True, chip_seconds=0.001, wrong=False, built=True):
        self.there, self.chip_seconds, self.wrong, self.built = there, chip_seconds, wrong, built

    def get_available_providers(self):
        return ["OpenVINOExecutionProvider", "CPUExecutionProvider"] if self.built else ["CPUExecutionProvider"]

    def SessionOptions(self):
        return type("O", (), {})()

    def InferenceSession(self, path, options, providers):
        rt, chip = self, providers[0] != "CPUExecutionProvider" and self.there
        io = type("IO", (), {"name": "pixel_values", "shape": ["batch_size", "num_channels", "height", "width"]})   # as the real one: names, not sizes

        class S:
            def get_providers(self):
                return ["OpenVINOExecutionProvider", "CPUExecutionProvider"] if chip else ["CPUExecutionProvider"]

            def get_inputs(self):
                return [io]

            def get_outputs(self):
                return [type("IO", (), {"name": "image_embeds"})]

            def run(self, names, feed):
                import numpy as np
                time.sleep(rt.chip_seconds if chip else 0.02)
                assert feed["pixel_values"].shape == (8, 3, 224, 224), feed["pixel_values"].shape   # 3 colors, not 224 of them
                x = feed["pixel_values"].reshape(8, -1)[:, :64]
                return [(-x if chip and rt.wrong else x) + (0.001 if chip else 0)]
        return S()


def test_the_graphics_chip_is_used_only_if_it_measures_faster_and_the_same(cl, tmp_path, monkeypatch):
    import sys
    from onenas import db, pictures, updates
    models = tmp_path / "models"
    models.mkdir()
    monkeypatch.setattr(pictures, "folder", lambda: models)
    monkeypatch.setenv("CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setitem(sys.modules, "onnxruntime", _FakeRuntime())
    monkeypatch.setattr(pictures, "CHIP_MODEL", ("vision_model.onnx", 5, pictures.CHIP_MODEL[2]))
    (models / "vision_model.onnx").write_bytes(b"whole")            # the chip's own model, already downloaded
    models.chmod(0o555)                         # as in the worker: the models' folder can only be read (0.23.7 wrote there, and failed)
    try:
        opened = []
        real = sys.modules["onnxruntime"].InferenceSession
        monkeypatch.setattr(sys.modules["onnxruntime"], "InferenceSession", lambda path, o, providers: (opened.append((os.path.basename(path), providers[0] != "CPUExecutionProvider")), real(path, o, providers))[1])
        r = pictures.chip_test()
        assert r["use"] is True and r["chip_ms"] < 0.8 * r["cpu_ms"] and r["same"] >= 0.98 and "error" not in r
        # the chip never gets the 8-bit model (0.23.8: "the graph is not acyclic"); its answers are checked against its own model's
        assert opened == [("vision_model_quantized.onnx", False), ("vision_model.onnx", True), ("vision_model.onnx", False)]
        assert (tmp_path / "cache" / "chip").is_dir() and not (models / "chip").exists()
        assert pictures._chip_providers()[0][1] == {"device_type": "GPU", "cache_dir": str(tmp_path / "cache" / "chip")}
        monkeypatch.setenv("CHIP_CACHE", "/proc/nowhere/chip")           # nowhere to keep it: it still runs, without
        assert pictures._chip_providers()[0][1] == {"device_type": "GPU"} and pictures.chip_test()["use"] is True
        monkeypatch.delenv("CHIP_CACHE")
    finally:
        models.chmod(0o755)
    monkeypatch.setitem(sys.modules, "onnxruntime", _FakeRuntime(chip_seconds=0.03))
    assert pictures.chip_test()["use"] is False and "about as fast" in pictures.chip_test()["why"]
    monkeypatch.setitem(sys.modules, "onnxruntime", _FakeRuntime(wrong=True))
    assert pictures.chip_test()["use"] is False and "differ" in pictures.chip_test()["why"]
    monkeypatch.setitem(sys.modules, "onnxruntime", _FakeRuntime(there=False))
    assert pictures.chip_test() | {"at": 0} == {"at": 0, "use": False, "cpu_ms": None, "chip_ms": None, "same": None, "why": "No Intel graphics chip that OneNAS can use was found."}
    monkeypatch.setitem(sys.modules, "onnxruntime", _FakeRuntime(built=False))
    assert "wasn't built" in pictures.chip_test()["why"]

    # the worker: tested once per build, remembered, and never when it wasn't asked for
    monkeypatch.setitem(sys.modules, "onnxruntime", _FakeRuntime())
    monkeypatch.setattr(pictures, "_chip", {"use": False, "checked": ""})
    monkeypatch.delenv("PHOTO_CHIP", raising=False)
    with db.connect() as c:
        pictures.chip_setup(c)
        assert pictures._chip["use"] is False and db.get_state(c, "chip_test") is None
        monkeypatch.setenv("PHOTO_CHIP", "openvino")
        pictures.chip_setup(c)
        first = json.loads(db.get_state(c, "chip_test"))
        assert pictures._chip["use"] is True and first["use"] and first["sig"].startswith("9.9:")
        monkeypatch.setitem(sys.modules, "onnxruntime", _FakeRuntime(there=False))
        pictures._chip["checked"] = ""
        pictures.chip_setup(c)                                  # the same build: what was measured stands
        assert json.loads(db.get_state(c, "chip_test"))["at"] == first["at"] and pictures._chip["use"] is True
        # until the chip's model is downloaded nothing is measured or remembered, and the processor does the work
        (models / "vision_model.onnx").rename(models / "away")
        pictures._chip.update(use=True, checked="")
        pictures.chip_setup(c)
        assert pictures._chip == {"use": False, "checked": ""} and json.loads(db.get_state(c, "chip_test"))["at"] == first["at"]
        (models / "away").rename(models / "vision_model.onnx")
        # a try that went wrong isn't a measurement: it's made again at the next start (and 0.23.7's is, whatever it says)
        monkeypatch.setitem(sys.modules, "onnxruntime", _FakeRuntime())
        for stale in ({**first, "use": False, "error": True, "why": "The chip couldn't be tried: x"}, {**first, "use": False, "sig": first["sig"][:-2]}):
            db.set_state(c, "chip_test", json.dumps(stale))
            pictures._chip.update(use=False, checked="")
            pictures.chip_setup(c)
            assert pictures._chip["use"] is True and json.loads(db.get_state(c, "chip_test"))["sig"].endswith(":3")
        first = json.loads(db.get_state(c, "chip_test"))

    # asking for it from Settings
    monkeypatch.setattr(pictures, "STATE_DIR", str(tmp_path))
    monkeypatch.setattr(pictures, "_chip_there", lambda: True)
    assert cl.get("/api/pictures/chip").json() == {"there": True, "on": True, "building": False, "failed": False, "test": first}
    live = {"updater_online": False, "status": {"state": "done"}, "system": {"state": "idle"}}
    monkeypatch.setattr(updates, "info", lambda conn: live)
    assert cl.post("/api/pictures/chip", json={"on": True}).status_code == 409             # no updater to do it
    live = {"updater_online": True, "status": {"state": "done"}, "system": {"state": "idle"}}
    monkeypatch.setattr(updates, "info", lambda conn: live)
    assert cl.post("/api/pictures/chip", json={"on": True}).json() == {"ok": True} and (tmp_path / "chip-request").read_text() == "openvino"
    assert (models / "vision_model.onnx").exists()                                          # here already: nothing to download
    assert cl.get("/api/pictures/chip").json()["building"] is True
    (tmp_path / "chip-request").unlink()
    (tmp_path / "chip-status").write_text("failed")
    assert cl.get("/api/pictures/chip").json() | {"test": 0} == {"there": True, "on": True, "building": False, "failed": True, "test": 0}
    assert cl.post("/api/pictures/chip", json={"on": False}).json() == {"ok": True} and (tmp_path / "chip-request").read_text() == "off"
    assert not (models / "vision_model.onnx").exists()                                      # turned off: its 350 MB go
    (tmp_path / "chip-request").unlink()
    (tmp_path / "chip-status").write_text("off")
    assert cl.get("/api/pictures/chip").json() == {"there": True, "on": False, "building": False, "failed": False, "test": None}
    monkeypatch.setattr(pictures, "_chip_there", lambda: False)
    assert cl.post("/api/pictures/chip", json={"on": True}).status_code == 400

    y = open(os.path.join(ROOT, "docker-compose.yml")).read()
    worker = y.split("\n  worker:")[1].split("\n  web:")[0]
    assert 'PHOTO_CHIP: "${PHOTO_CHIP:-}"' in worker and "- /dev/dri:/dev/dri" in worker and 'device_cgroup_rules: ["c 226:* rw"]' in worker
    assert "PHOTO_CHIP" not in y.split("\n  web:")[1]                                       # only the worker is built with it
    d = open(os.path.join(ROOT, "app", "Dockerfile")).read()
    assert "ARG PHOTO_CHIP=" in d and "onnxruntime-openvino -c constraints.txt" in d and "get_chip.py /tmp/chip" in d
    u = open(os.path.join(ROOT, "updater", "updater.sh")).read()
    assert '[ -f "$ST/chip-request" ] && chip_apply' in u and 'echo failed > "$ST/chip-status"' in u


def test_the_chip_driver_download_is_pinned_and_checked():
    import importlib.util
    spec = importlib.util.spec_from_file_location("get_chip", os.path.join(ROOT, "app", "get_chip.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    assert len(m.FILES) == 4 and all(u.startswith("https://github.com/intel/") and u.endswith("_amd64.deb") and len(h) == 64 for u, h in m.FILES)
    assert [u.rsplit("/", 1)[1].split("_")[0] for u, _ in m.FILES] == ["intel-igc-core-2", "intel-igc-opencl-2", "libigdgmm12", "intel-opencl-icd"]       # each before what needs it


def test_save_only_sends_what_can_hold_a_value():
    """Save turned Search by meaning and Photo search off: their Turn off buttons carried data-k."""
    import re
    for f in ("settings.ts", "security.ts", "connections.ts"):
        p = os.path.join(ROOT, "app", "web", "src", f)
        if os.path.exists(p):
            src = open(p).read()
            assert not re.search(r'<(button|a)\b[^>]*data-k=', src), f
    s = open(os.path.join(ROOT, "app", "web", "src", "settings.ts")).read()
    assert 'if (!el.matches("input, select, textarea, [data-list]")) return;' in s and 'data-act="smartOff" data-key=' in s


def test_a_refresh_stops_going_back_to_set_up_once_onenas_is_in_use(cl):
    from onenas import config, db, setup
    with db.connect() as c:
        c.execute("DELETE FROM settings WHERE key = 'setup_done'")
        setup._reload(c)
        config.SETUP_DONE = False
    assert cl.get("/api/config").json()["setup_done"] is False            # a new install: the steps are offered
    with db.connect() as c:
        _add(c, "Docs/a.pdf", "x", status="done")
    assert cl.get("/api/config").json()["setup_done"] is False            # files, but set up today: still offered
    with db.connect() as c:
        c.execute("UPDATE settings SET updated_at = now() - interval '3 days'")
    assert cl.get("/api/config").json()["setup_done"] is True             # in use for days: never again
    with db.connect() as c:
        assert c.execute("SELECT value FROM settings WHERE key = 'setup_done'").fetchone()["value"] is True
    s = open(os.path.join(ROOT, "app", "web", "src", "settings.ts")).read()
    assert 'data-act="wzLater"' in s


def test_the_chips_model_is_downloaded_by_the_pages_when_the_chip_is_on(cl, tmp_path, monkeypatch):
    """The worker can only read the models' folder, so the pages fetch the chip's model: when it's asked
    for, and for a NAS that had the chip on before it had a model of its own (0.23.8)."""
    from onenas import db, pictures
    models = tmp_path / "models"
    models.mkdir()
    monkeypatch.setattr(pictures, "folder", lambda: models)
    monkeypatch.setattr(pictures, "ready", lambda: True)
    monkeypatch.setattr(pictures, "STATE_DIR", str(tmp_path))
    monkeypatch.setattr(pictures, "_chip_there", lambda: True)
    monkeypatch.setattr(pictures, "CHIP_MODEL", ("vision_model.onnx", 5, "x"))
    monkeypatch.setattr(pictures, "_chip_get", {"running": False, "done": 0, "error": None, "at": 0.0})
    calls = []

    def fetch(name, size, want, progress, before=0):
        calls.append(name)
        if len(calls) == 1:
            raise RuntimeError("no internet")
        (models / name).write_bytes(b"whole")
    monkeypatch.setattr(pictures, "_fetch", fetch)

    def settled():
        for _ in range(200):
            if not pictures._chip_get["running"]:
                return
            time.sleep(0.01)
    pictures.chip_model()                                   # the chip isn't on: nothing is fetched
    assert calls == []
    (tmp_path / "chip-status").write_text("openvino")
    with db.connect() as c:
        db.set_state(c, "chip_test", json.dumps({"use": False, "error": True, "why": "The chip couldn't be tried: the graph is not acyclic."}))
    r = cl.get("/api/pictures/chip").json()                 # opening Settings starts it, and says so
    assert r["on"] and r["test"]["use"] is False and (r["test"]["waiting"] or "Couldn't download" in r["test"]["why"])
    settled()
    r = cl.get("/api/pictures/chip").json()["test"]         # it failed: said, and not tried again at once
    assert calls == ["vision_model.onnx"] and "no internet" in r["why"] and r["waiting"] is False
    pictures.chip_model()
    assert len(calls) == 1
    pictures._chip_get["at"] -= 301                         # five minutes on, the pages' loop tries again
    pictures.chip_model()
    settled()
    assert len(calls) == 2 and pictures.chip_ready()
    with db.connect() as c:
        assert db.get_state(c, "chip_test") is None         # the old failure is forgotten: the worker measures now
    assert cl.get("/api/pictures/chip").json()["test"] is None
    pictures.chip_model()
    assert len(calls) == 2                                  # it's here: nothing more to fetch

