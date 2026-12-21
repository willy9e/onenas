"""Backups of OneNAS itself: the backup container's script (with a fake pg_dump) and the page's API."""
import json, os, stat, subprocess, time
from conftest import ROOT, reset_db, client

SCRIPT = os.path.join(ROOT, "backup", "backup.sh")


def _env(tmp_path, **kw):
    bin_ = tmp_path / "bin"; bin_.mkdir(exist_ok=True)
    # fake pg_dump: writes a file to -f, or fails when FAIL is set
    (bin_ / "pg_dump").write_text('#!/bin/sh\n[ -n "$FAIL" ] && { echo "connection refused" >&2; exit 1; }\n'
                                  'while [ $# -gt 0 ]; do [ "$1" = -f ] && { echo dump > "$2"; }; shift; done\n')
    (bin_ / "pg_dump").chmod(0o755)
    envf = tmp_path / "app.env"; envf.write_text("DB_PASSWORD=secret\n")
    return dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", OUT=str(tmp_path / "out"), ST=str(tmp_path / "st"),
                ENVF=str(envf), ONCE="1", BACKUP_HOUR="0", **kw)


def _run(env):
    subprocess.run(["sh", SCRIPT], env=env, check=True, timeout=30)
    return json.load(open(os.path.join(env["ST"], "backup-status.json")))


def test_backup_script_saves_keeps_and_reports(tmp_path):
    env = _env(tmp_path, BACKUP_KEEP="2")
    st = _run(env)
    assert st["state"] == "done" and st["bytes"] > 0
    out = tmp_path / "out"
    dumps = sorted(p.name for p in out.glob("onenas-*.dump"))
    assert len(dumps) == 1 and (out / dumps[0].replace(".dump", ".env")).read_text() == "DB_PASSWORD=secret\n"
    assert stat.S_IMODE(os.stat(out / dumps[0]).st_mode) == 0o600            # holds saved keys
    _run(env)                                                                  # same day: not again
    assert len(list(out.glob("onenas-*.dump"))) == 1
    # older backups beyond BACKUP_KEEP are removed, with their .env
    for d in ("2026-01-01_0300", "2026-01-02_0300", "2026-01-03_0300"):
        (out / f"onenas-{d}.dump").write_text("x"); (out / f"onenas-{d}.env").write_text("x")
    (tmp_path / "st" / "backup-request").write_text("now")                    # "Back up now"
    _run(env)
    left = sorted(p.name for p in out.glob("onenas-*.dump"))
    assert len(left) == 2 and "onenas-2026-01-01_0300.dump" not in left
    assert not (out / "onenas-2026-01-01_0300.env").exists()
    assert not (tmp_path / "st" / "backup-request").exists()


def test_backup_script_reports_failure(tmp_path):
    env = _env(tmp_path, FAIL="1")
    st = _run(env)
    assert st["state"] == "failed" and "connection refused" in st["message"]
    assert not list((tmp_path / "out").glob("*.part")) and not list((tmp_path / "out").glob("onenas-*"))


def test_backups_api(tmp_path, monkeypatch):
    reset_db()
    from onenas import backups
    monkeypatch.setattr(backups, "STATE_DIR", str(tmp_path / "st"))
    monkeypatch.setattr(backups, "BACKUP_DIR", str(tmp_path / "out"))
    cl = client()
    b = cl.get("/api/backups").json()
    assert b["online"] is False and b["files"] == []
    assert cl.post("/api/backups/run").status_code == 409                      # service not running
    (tmp_path / "st").mkdir(); (tmp_path / "out").mkdir()
    (tmp_path / "st" / "backup-alive").write_text(str(int(time.time())))
    (tmp_path / "out" / "onenas-2026-12-20_0300.dump").write_text("x" * 10)
    (tmp_path / "out" / "onenas-2026-12-20_0300.env").write_text("x")
    (tmp_path / "out" / "onenas-2026-12-20_0300.settings.json").write_text("{}")
    (tmp_path / "out" / "notes.txt").write_text("ignored")
    b = cl.get("/api/backups").json()
    assert b["online"] and b["files"] == [{"file": "onenas-2026-12-20_0300.dump", "day": "2026-12-20", "time": "03:00",
                                            "bytes": 10, "env": True, "settings": True}]
    assert cl.post("/api/backups/run").json() == {"ok": True}
    assert (tmp_path / "st" / "backup-request").exists()
    json.dump({"state": "running"}, open(tmp_path / "st" / "backup-status.json", "w"))
    assert cl.post("/api/backups/run").status_code == 409                      # one at a time


def test_sidebar_summary(tmp_path, monkeypatch):
    reset_db()
    from onenas import backups, db
    monkeypatch.setattr(backups, "STATE_DIR", str(tmp_path / "st"))
    monkeypatch.setattr(backups, "BACKUP_DIR", str(tmp_path / "out"))
    cl = client()
    s = cl.get("/api/sidebar").json()
    assert s["disk"] is None and s["backup"]["state"] == "off" and s["ai_ok"] is True and s["version"]
    with db.connect() as c:
        db.set_state(c, "analytics_volume", json.dumps({"disk": {"total": 10_000, "used": 2_800, "free": 7_200}}))
        db.set_state(c, "ollama_ok", "0")
    (tmp_path / "out").mkdir(); (tmp_path / "out" / "onenas-2026-12-20_0300.dump").write_text("x")
    s = cl.get("/api/sidebar").json()
    assert s["disk"] == {"used": 2800, "total": 10000} and s["ai_ok"] is False
    assert s["backup"] == {"state": "ok", "label": "Backed up", "day": "2026-12-20", "time": "03:00"}
    (tmp_path / "st").mkdir(); json.dump({"state": "failed"}, open(tmp_path / "st" / "backup-status.json", "w"))
    assert cl.get("/api/sidebar").json()["backup"]["state"] == "failed"
