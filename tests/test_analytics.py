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


def test_recycle_page_lists_largest_and_oldest_for_the_owner(monkeypatch):
    shutil.rmtree(V, ignore_errors=True)
    home = f"{V}/@home/alex"
    _file(f"{home}/Docs/lease.pdf", 1000)
    _file(f"{home}/#recycle/Films/big.mkv", 3 * MB, age_days=5)
    _file(f"{home}/#recycle/Docs/old.txt", 5000, age_days=4000)
    _file(f"{home}/#recycle/Private/passport.pdf", 2 * MB, age_days=5000)      # from a folder that's locked
    _file(f"{home}/#recycle/desktop.ini", 100, age_days=6000)                  # counted, not listed
    for i in range(20):
        _file(f"{V}/Shared/#recycle/n{i:02}.bin", 10_000 * (i + 1), age_days=100 + i)
    os.makedirs(f"{V}/Empty/#recycle")

    reset_db()
    from onenas import accounts, analytics, config, db
    monkeypatch.setattr(config, "DATA_ROOT", home)
    monkeypatch.setattr(analytics, "VOLUME", V)
    monkeypatch.setattr(analytics, "VOLUME_HOST", "/volume1")
    cl = client()
    assert cl.get("/api/analytics/recycle").json() == {"bin": None, "running": False}

    def tree():
        return sorted((p, f, os.stat(os.path.join(p, f)).st_mtime) for p, _, fs in os.walk(V) for f in fs)
    before = tree()
    with db.connect() as c:
        db.set_state(c, "locked_folders", '["Private"]')
        total = analytics.scan_volume(c)["recycle"]
        assert "passport" not in db.get_state(c, "analytics_recycle")          # not even stored
    assert tree() == before                                                    # looking changes nothing

    b = cl.get("/api/analytics/recycle").json()["bin"]
    assert b["root"] == "/volume1" and b["count"] == 2 and b["files"] == 24 and b["bytes"] == total
    mine, shared = b["folders"]                                                # largest first; the empty one left out
    assert mine["path"] == "/volume1/@home/alex/#recycle" and mine["files"] == 4 and mine["bytes"] > 5 * MB
    assert [f["path"] for f in mine["largest"]] == ["Films/big.mkv", "Docs/old.txt"]
    assert [f["path"] for f in mine["oldest"]] == ["Docs/old.txt", "Films/big.mkv"]
    assert [f["path"] for f in shared["largest"]] == [f"n{i:02}.bin" for i in range(19, 4, -1)]
    assert [f["path"] for f in shared["oldest"]] == [f"n{i:02}.bin" for i in range(19, 4, -1)]
    assert sum(x["bytes"] for x in b["folders"]) == total

    with db.connect() as c:                                                    # locked after it was measured
        db.set_state(c, "locked_folders", '["Films"]')
    assert [f["path"] for f in cl.get("/api/analytics/recycle").json()["bin"]["folders"][0]["largest"]] == ["Docs/old.txt"]

    assert "folders" in cl.get("/api/analytics").json()["volume"] and "big.mkv" not in cl.get("/api/analytics").text
    monkeypatch.setattr(accounts, "runs_it", lambda *a: False)
    assert cl.get("/api/analytics/recycle").status_code == 403


def test_recycle_names_that_are_not_text_and_locked_drives():
    from onenas import analytics
    k = analytics.BinFiles("/v/#recycle")
    k.add(os.fsdecode(b"/v/#recycle/caf\xe9.txt"), 5, 100.0)
    assert k.lists()["largest"][0]["path"].encode() == "caf\ufffd.txt".encode()
    hide = analytics.from_locked
    assert hide("/volume2/Shared/#recycle", "IDs/a.pdf", ["Volume2/Shared/IDs"])         # a drive's name isn't its path on the NAS
    assert hide("/volume1/@home/#recycle", "alex/Docs/IDs/a.pdf", ["Docs/IDs"])
    assert not hide("/volume1/@home/alex/#recycle", "Docs/IDs2/a.pdf", ["Docs/IDs"])


def test_recycle_folders_can_be_looked_through_and_opened_but_nothing_else(monkeypatch):
    shutil.rmtree(V, ignore_errors=True)
    data = f"{V}/data"                                      # what the web container has: the main folder, and a drive inside it
    _file(f"{data}/secret.txt", 50)
    _file(f"{data}/#recycle/Docs/note.txt", 700)
    _file(f"{data}/#recycle/Docs/page.html", 900)
    _file(f"{data}/#recycle/Private/passport.pdf", 800)
    _file(f"{data}/Big/#recycle/film.mkv", 5000)
    os.symlink(f"{data}/secret.txt", f"{data}/#recycle/link.txt")
    os.symlink(data, f"{data}/#recycle/out")
    host = "/volume1"

    reset_db()
    import json
    from onenas import accounts, config, db
    monkeypatch.setattr(config, "DATA_ROOT", data)
    monkeypatch.setenv("NAS_ROOT", f"{host}/homes/alex")
    cl = client()
    main, big, far = f"{host}/homes/alex/#recycle", f"{host}/Films/#recycle", f"{host}/Elsewhere/#recycle"
    with db.connect() as c:
        db.set_state(c, "drives", json.dumps([{"path": f"{host}/Films", "name": "Big"}]))
        db.set_state(c, "locked_folders", '["Private"]')
        db.set_state(c, "analytics_recycle", json.dumps({"at": "2026-12-25T00:00:00+00:00", "root": host, "truncated": False, "bytes": 3, "files": 3, "count": 3,
            "folders": [{"path": p, "bytes": 1, "files": 1, "largest": [], "oldest": []} for p in (main, big, far)]}))
    assert [f["opens"] for f in cl.get("/api/analytics/recycle").json()["bin"]["folders"]] == [True, True, False]

    ls = lambda f, p="": cl.get("/api/recycle/list", params={"folder": f, "path": p})
    get = lambda f, p, **k: cl.get("/api/recycle/file", params={"folder": f, "path": p, **k})
    top = ls(main).json()
    assert [f["name"] for f in top["folders"]] == ["Docs"] and top["files"] == []          # no links, nothing from a locked folder
    assert [(f["path"], f["bytes"]) for f in ls(main, "Docs").json()["files"]] == [("Docs/page.html", 900), ("Docs/note.txt", 700)]
    r = get(main, "Docs/note.txt")
    assert r.status_code == 200 and len(r.content) == 700 and r.headers["content-disposition"].startswith("inline")
    assert r.headers["cache-control"] == "private, no-store" and r.headers["x-content-type-options"] == "nosniff"
    assert get(main, "Docs/page.html").headers["content-disposition"].startswith("attachment")   # a web page could run as OneNAS
    assert get(main, "Docs/note.txt", download=True).headers["content-disposition"].startswith("attachment")
    assert len(get(big, "film.mkv").content) == 5000

    for f, p in ((main, "../secret.txt"), (main, "Docs/../../secret.txt"), (main, "/etc/hosts"), (main, "link.txt"), (main, "out/secret.txt"), (main, "Docs//note.txt"),
                 (main, "a\0b"), (main, "Private/passport.pdf"), (main, "gone.txt"), (main, "Docs"), (far, "x"), (f"{host}/homes/alex", "secret.txt"), ("", "secret.txt")):
        assert get(f, p).status_code == 404, (f, p)
    for p in ("..", "out", "Private", "Docs/note.txt"):
        assert ls(main, p).status_code == 404, p
    assert cl.post("/api/recycle/file", params={"folder": main, "path": "Docs/note.txt"}).status_code in (404, 405)
    assert cl.delete("/api/recycle/file", params={"folder": main, "path": "Docs/note.txt"}).status_code in (404, 405)

    monkeypatch.setattr(accounts, "runs_it", lambda *a: False)
    assert ls(main).status_code == 403 and get(main, "Docs/note.txt").status_code == 403
    assert not accounts.allowed({"role": "editor", "folders": []}, "GET", "/api/recycle/list")
    assert not accounts.allowed({"role": "viewer", "folders": []}, "GET", "/api/recycle/file")
