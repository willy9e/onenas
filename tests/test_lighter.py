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
    monkeypatch.setattr(ollama, "alive", lambda: True)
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
    monkeypatch.setattr(accounts, "is_owner", lambda: False)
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
        old = _add(c, "Docs/old.docx", text, status="done", read_by="rules")                 # read by rules while the AI was away
        stale = _add(c, "Docs/blank.docx", "", status="done", read_by="rules")
        assert cl.get("/api/ai").json()["waiting"] == 3
        assert reading.process_batch(c, []) == 35
        assert sorted(asked) == ["Docs/bill.pdf", "Docs/old.docx", "Docs/scan.pdf", "eyes:scan.pdf"]
        by = {r["path"]: r["read_by"] for r in c.execute("SELECT path, read_by FROM items WHERE status = 'done'")}
        assert len(by) == 36 and by["Docs/bill.pdf"] == by["Docs/scan.pdf"] == by["Docs/old.docx"] == "ai"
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
        before = c.execute("SELECT pg_table_size('items') AS b").fetchone()["b"]
        compact.run(c)
        after = c.execute("SELECT pg_table_size('items') AS b").fetchone()["b"]
        assert after < before / 5 and c.execute("SELECT count(*) AS n FROM items").fetchone()["n"] == 1
    d = cl.get("/api/database").json()
    assert d["running"] is False and d["last"]["after"] < d["last"]["before"] and d["free"] == 0
    monkeypatch.setattr(compact, "look", lambda conn: {"size": 5_300_000_000, "tables": [], "free": 4_100_000_000, "worth": True, "running": False, "last": None})
    r = cl.post("/api/selfcheck/database").json()
    assert r["state"] == "warn" and "4.1 GB" in r["said"] and r["link"] == "act:dbCompact"
    assert selfcheck.database()["link"] == "act:dbCompact"
    js = open(os.path.join(ROOT, "app", "web", "src", "check.ts")).read()
    assert 'dbCompact: "Compact"' in js and "/api/database/compact" in js
    w = open(os.path.join(ROOT, "app", "onenas", "worker.py")).read()
    assert "compact.run(conn)" in w and 'if ai_ok is None and db.get_state(conn, "ai_ok") == "0":' in w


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
