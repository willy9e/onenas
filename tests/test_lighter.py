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
