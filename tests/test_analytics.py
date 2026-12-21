"""Analytics — whole-volume breakdown, backups found (Time Machine & co.), index stats."""
import os, plistlib, shutil, time
from datetime import datetime, timedelta
from conftest import reset_db, client

V = "/tmp/vol"
MB = 1024 * 1024


def _file(path, size, age_days=0):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(os.urandom(size))
    if age_days:
        t = time.time() - age_days * 86400
        os.utime(path, (t, t))


def test_volume_breakdown_backups_and_stats(monkeypatch):
    shutil.rmtree(V, ignore_errors=True)
    home = f"{V}/@home/alex"
    _file(f"{home}/Docs/lease.pdf", MB)
    _file(f"{home}/Downloads/setup.dmg", 2 * MB, age_days=2200)
    tm = f"{home}/TimeMachine/MacBook Pro.sparsebundle"
    for i in range(4):
        _file(f"{tm}/bands/{i:x}", MB, age_days=1)
    _file(f"{tm}/Info.plist", 100)
    snaps = [{"com.apple.backupd.SnapshotCompletionDate": datetime.now() - timedelta(days=d)} for d in (30, 10, 1)]
    with open(f"{tm}/com.apple.TimeMachine.SnapshotHistory.plist", "wb") as f:
        plistlib.dump({"Snapshots": snaps}, f)
    _file(f"{home}/Samsung T9 Backup/Master Picture Folder/a.jpg", 2 * MB, age_days=40)
    _file(f"{V}/Shares/FileHistory/Alex/DESKTOP-1/Data/c.txt", MB, age_days=30)
    _file(f"{V}/docker/immich/library/upload/p.jpg", 3 * MB)
    _file(f"{V}/docker/onenas/postgres/base", MB)
    _file(f"{V}/@docker/overlay2/layer", MB)
    _file(f"{V}/#recycle/old.zip", MB)
    _file(f"{home}/Docs/@eaDir/lease.pdf/SYNOPHOTO_THUMB.jpg", 50_000)
    _file(f"{V}/.snapshots/1/copy.bin", 5 * MB)                 # snapshots are never counted

    reset_db()
    from onenas import analytics, api, config, db, scanner
    from fastapi.testclient import TestClient
    monkeypatch.setattr(config, "DATA_ROOT", home)
    monkeypatch.setattr(analytics, "VOLUME", V)
    monkeypatch.setattr(analytics, "VOLUME_HOST", "/volume1")
    monkeypatch.setenv("APPDATA", "/volume1/docker")
    db.init(); config.invalidate()
    c = db.connect()
    scanner.scan(c)
    r = analytics.scan_volume(c)

    g = {x["name"]: x["bytes"] for x in r["groups"]}
    assert r["whole_volume"] and not r["truncated"]
    assert 3 * MB <= g["Photo library"] < 3.2 * MB
    assert 2 * MB <= g["Apps (Docker)"] < 2.2 * MB                       # docker/onenas + @docker
    assert MB <= g["Recycle bin"] < 1.1 * MB and r["recycle"] == g["Recycle bin"]
    assert 3 * MB <= g["Your files"] < 3.3 * MB                          # Docs + Downloads (+ thumb cache)
    assert 7 * MB <= g["Backups"] < 7.5 * MB
    assert r["thumb_cache"] > 0 and sum(g.values()) < 18 * MB          # .snapshots skipped

    b = {x["name"]: x for x in r["backups"]}
    assert set(b) == {"MacBook Pro", "Samsung T9 Backup", "FileHistory"}
    assert b["MacBook Pro"]["kind"] == "Time Machine" and b["MacBook Pro"]["snapshots"] == 3
    assert b["MacBook Pro"]["path"] == "/volume1/@home/alex/TimeMachine/MacBook Pro.sparsebundle"
    assert abs(b["MacBook Pro"]["last"] - (time.time() - 86400)) < 2 * 86400
    assert b["FileHistory"]["kind"] == "Windows File History"
    assert b["Samsung T9 Backup"]["kind"] == "Folder backup"
    assert analytics.backup_status(b["MacBook Pro"]) == "good"
    assert analytics.backup_status(dict(b["FileHistory"])) == "serious"          # 30 days old
    assert analytics.backup_status(b["Samsung T9 Backup"]) is None              # plain folder: no schedule
    assert any(f["path"] == "docker/immich" for f in r["folders"])

    cl = client()
    a = cl.get("/api/analytics").json()
    assert a["volume"]["disk"]["total"] > 0 and a["index"]["history"][0]["used"] > 0
    assert {x["name"]: x["status"] for x in a["volume"]["backups"]}["MacBook Pro"] == "good"
    ix = a["index"]
    assert ix["cleanup"]["installers"]["files"] == 1 and ix["cleanup"]["old"]["files"] == 1
    assert {k["kind"] for k in ix["kinds"]} >= {"pdf", "image"}
    assert ix["largest"][0]["size"] >= 2 * MB
    assert cl.post("/api/analytics/scan").json() == {"ok": True}
    assert cl.get("/api/analytics").json()["running"] is True
    c.close()


def test_falls_back_to_indexed_folder_without_volume(monkeypatch):
    reset_db()
    from onenas import analytics, db
    monkeypatch.setattr(analytics, "VOLUME", "/tmp/does-not-exist")
    db.init(); c = db.connect()
    r = analytics.scan_volume(c)
    assert r["whole_volume"] is False and r["disk"]["total"] > 0
    c.close()
