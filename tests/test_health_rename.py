"""Drive health from smartctl reports, the backup restore check, and bulk rename with undo."""
import json, os, shutil, subprocess
from datetime import date, datetime, timezone
from conftest import reset_db, client

NAS = "/tmp/nas2"


def test_drive_health(tmp_path, monkeypatch):
    from onenas import health
    monkeypatch.setattr(health, "STATE_DIR", str(tmp_path))
    assert "isn't running" in health.info()["note"]
    smart = tmp_path / "smart"; smart.mkdir()
    (tmp_path / "health-alive").write_text(str(int(datetime.now().timestamp())))
    reports = [
        {"device": {"name": "/dev/sda", "protocol": "ATA"}, "model_name": "WDC WD40EFRX", "serial_number": "WD-ABC1234",
         "smart_status": {"passed": True}, "temperature": {"current": 34}, "power_on_time": {"hours": 24000},
         "ata_smart_attributes": {"table": [{"id": 5, "raw": {"value": 0}}, {"id": 197, "raw": {"value": 0}}]}},
        {"device": {"name": "/dev/sdb", "protocol": "ATA"}, "model_name": "ST4000VN008", "smart_status": {"passed": True},
         "ata_smart_attributes": {"table": [{"id": 5, "raw": {"value": 16}}]}},
        {"device": {"name": "/dev/nvme0", "protocol": "NVMe"}, "model_name": "Samsung 980", "smart_status": {"passed": True},
         "nvme_smart_health_information_log": {"critical_warning": 0, "percentage_used": 93, "media_errors": 0,
                                               "available_spare": 100, "available_spare_threshold": 10}},
        {"device": {"name": "/dev/sdc", "protocol": "ATA"}, "model_name": "Old disk", "smart_status": {"passed": False}},
        {"device": {"name": "/dev/sdd", "type": "sat"}, "model_name": "Portable SSD T9",
         "smartctl": {"messages": [{"string": "Read Device Identity failed", "severity": "error"}]}},
    ]
    for i, r in enumerate(reports, 1):
        (smart / f"{i}.json").write_text(json.dumps(r))
    (smart / "scan.json").write_text("{}")                      # not a drive report
    d = health.info()["drives"]
    assert [x["status"] for x in d] == ["ok", "warn", "warn", "fail", "unknown"]
    assert d[0]["serial"] == "1234" and d[0]["hours"] == 24000
    assert "16 reallocated sectors" in d[1]["notes"] and d[2]["wear"] == 93
    assert "health data" in d[4]["notes"][0] or "failed" in d[4]["notes"][0]
    reset_db()
    r = client().get("/api/drives")       # the same, through the API (its shape is checked against schemas.py)
    assert r.status_code == 200 and len(r.json()["drives"]) == 5
    (smart / "off").write_text("off")
    assert health.info()["drives"] == [] and "off" in health.info()["note"]


def test_backup_restore_check(tmp_path):
    """backup.sh's verify(): restore the newest dump into a scratch database and count its files."""
    import pytest, re as _re
    if not shutil.which("pg_restore"):
        pytest.skip("no Postgres client tools")
    reset_db()
    from onenas import db
    db.init()
    c = db.connect()
    c.execute("INSERT INTO items (path, name, status) VALUES ('a', 'a', 'new'), ('b', 'b', 'new')")
    out, st = tmp_path / "out", tmp_path / "st"
    out.mkdir(); st.mkdir()
    from urllib.parse import urlparse
    u = urlparse(os.environ["DATABASE_URL"])
    env = {**os.environ, "OUT": str(out), "ST": str(st), "ONCE": "1", "PGHOST": u.hostname, "PGPORT": str(u.port or 5432),
           "PGUSER": u.username, "PGPASSWORD": u.password or "", "PGDATABASE": u.path.lstrip("/"), "BACKUP_HOUR": "99", "ENVF": "/nonexistent"}
    # On the NAS the backup runs in the database's own image, so its tools always match the server.
    # Here they must match too: a newer pg_dump writes settings an older server can't restore.
    server = c.execute("SHOW server_version_num").fetchone()["server_version_num"][:2]
    tools = _re.search(r"(\d+)", subprocess.run(["pg_restore", "--version"], capture_output=True, text=True).stdout).group(1)
    if tools != server:
        pytest.skip(f"Postgres tools {tools} don't match the server ({server})")
    subprocess.run(["pg_dump", "-Fc", "-f", str(out / "onenas-2026-12-21_0300.dump")], env=env, check=True)
    (st / "verify-request").write_text("1")
    subprocess.run(["sh", "backup/backup.sh"], env=env, check=True, timeout=120)
    v = json.loads((st / "backup-verify.json").read_text())
    assert v["ok"] is True and v["items"] == 2 and v["file"] == "onenas-2026-12-21_0300.dump", v
    # a broken dump is reported, not trusted
    (out / "onenas-2026-12-22_0300.dump").write_text("not a dump")
    (st / "verify-request").write_text("1")
    subprocess.run(["sh", "backup/backup.sh"], env=env, check=True, timeout=120)
    v = json.loads((st / "backup-verify.json").read_text())
    assert v["ok"] is False and "didn't restore" in v["message"]


def test_bulk_rename_and_undo():
    reset_db()
    from onenas import config, db, rename
    db.init(); config.invalidate()
    shutil.rmtree(f"{NAS}/Rn", ignore_errors=True); os.makedirs(f"{NAS}/Rn")
    c = db.connect()
    ids = []
    for name, who, dt, d in [("scan_0001.pdf", "Duke Energy", "statement", "2026-11-03"), ("scan_0002.pdf", "Duke Energy", "statement", "2026-12-03"),
                             ("IMG_9.pdf", None, None, None), ("taken.pdf", "X", "bill", "2026-01-01")]:
        open(f"{NAS}/Rn/{name}", "w").write(name)
        ids.append(c.execute("""INSERT INTO items (path, name, ext, status, correspondent, doc_type, doc_date, mtime)
                                VALUES (%s, %s, '.pdf', 'done', %s, %s, %s, '2026-05-05') RETURNING id""",
                             (f"Rn/{name}", name, who, dt, d)).fetchone()["id"])
    open(f"{NAS}/Rn/2026-01-01 X bill.pdf", "w").write("already here")
    cl = client()
    p = cl.post("/api/rename/preview", json={"ids": ids, "pattern": "{date} {from} {type}"}).json()
    to = [r["to"].split("/")[-1] for r in p["rows"]]
    # empty tokens don't leave stray spaces; a name that's taken gets (2)
    assert to == ["2026-11-03 Duke Energy statement.pdf", "2026-12-03 Duke Energy statement.pdf", "2026-05-05.pdf", "2026-01-01 X bill (2).pdf"]
    assert cl.post("/api/rename/preview", json={"ids": ids, "pattern": "{bogus}"}).status_code == 400
    esc = cl.post("/api/rename/preview", json={"ids": ids, "pattern": "../../{name}/x"}).json()["rows"][0]["to"]
    assert esc.startswith("Rn/") and esc.count("/") == 1                                 # never leaves its folder
    assert cl.post("/api/rename/preview", json={"ids": [], "pattern": "x"}).status_code == 400
    assert rename.render("{folder} {n:3}", {"name": "a.pdf", "path": "Rn/a.pdf"}, 7) == "Rn 007"
    assert rename.render("{from} {type}", {"name": "a.pdf", "path": "Rn/a.pdf", "correspondent": "Tenant: J. Smith", "doc_type": "lease"}, 1) == "Tenant - J. Smith lease"
    r = cl.post("/api/rename/apply", json={"ids": ids, "pattern": "{date} {from} {type}"}).json()
    assert r["done"] == 4 and r["batch"]
    assert os.path.exists(f"{NAS}/Rn/2026-11-03 Duke Energy statement.pdf") and not os.path.exists(f"{NAS}/Rn/scan_0001.pdf")
    assert c.execute("SELECT path FROM items WHERE id=%s", (ids[0],)).fetchone()["path"] == "Rn/2026-11-03 Duke Energy statement.pdf"
    u = cl.post(f"/api/moves/batch/{r['batch']}/undo").json()
    assert u["done"] == 4 and os.path.exists(f"{NAS}/Rn/scan_0001.pdf") and os.path.exists(f"{NAS}/Rn/taken.pdf")
    assert cl.post("/api/moves/batch/x;drop/undo").status_code in (400, 404)
