"""0.16: drives & folders, RAID pools, importing a Google Takeout or iCloud export, and Apps."""
import json
import os
import shutil
import time
import zipfile
from datetime import datetime, timezone

import pytest

from conftest import client, reset_db

NAS = "/tmp/nas2"

LSBLK = {"blockdevices": [
    {"name": "sda", "kname": "sda", "path": "/dev/sda", "type": "disk", "size": 4000787030016, "model": "WDC WD40EFPX", "serial": "WD-AAA1",
     "rota": True, "tran": "sata", "maj:min": "8:0", "rm": False, "children": [
         {"name": "sda1", "kname": "sda1", "path": "/dev/sda1", "type": "part", "size": 4000000000000, "maj:min": "8:1", "rm": False,
          "children": [{"name": "md0", "kname": "md0", "path": "/dev/md0", "type": "raid1", "size": 3999000000000, "maj:min": "9:0", "rm": False,
                        "children": [{"name": "vg1-volume_1", "kname": "dm-0", "path": "/dev/mapper/vg1-volume_1", "type": "lvm", "fstype": "btrfs",
                                      "size": 3990000000000, "maj:min": "253:0", "rm": False}]}]}]},
    {"name": "sdb", "kname": "sdb", "path": "/dev/sdb", "type": "disk", "size": 4000787030016, "model": "WDC WD40EFPX", "serial": "WD-BBB2",
     "rota": True, "tran": "sata", "maj:min": "8:16", "rm": False, "children": [
         {"name": "sdb1", "kname": "sdb1", "path": "/dev/sdb1", "type": "part", "size": 4000000000000, "maj:min": "8:17", "rm": False,
          "children": [{"name": "md0", "kname": "md0", "path": "/dev/md0", "type": "raid1", "size": 3999000000000, "maj:min": "9:0", "rm": False,
                        "children": [{"name": "vg1-volume_1", "kname": "dm-0", "path": "/dev/mapper/vg1-volume_1", "type": "lvm", "fstype": "btrfs",
                                      "size": 3990000000000, "maj:min": "253:0", "rm": False}]}]}]},
    {"name": "sdc", "kname": "sdc", "path": "/dev/sdc", "type": "disk", "size": 2000398934016, "model": "Samsung T7", "serial": "S7X",
     "rota": False, "tran": "usb", "maj:min": "8:32", "rm": True, "children": [
         {"name": "sdc1", "kname": "sdc1", "path": "/dev/sdc1", "type": "part", "size": 2000000000000, "fstype": "exfat", "label": "T7",
          "maj:min": "8:33", "rm": True}]},
    {"name": "mmcblk0", "kname": "mmcblk0", "path": "/dev/mmcblk0", "type": "disk", "size": 31000000000, "model": "", "rota": False,
     "maj:min": "179:0", "rm": False, "children": [
         {"name": "mmcblk0p1", "kname": "mmcblk0p1", "path": "/dev/mmcblk0p1", "type": "part", "fstype": "ext4", "size": 31000000000, "maj:min": "179:1"}]},
    {"name": "loop0", "kname": "loop0", "path": "/dev/loop0", "type": "loop", "size": 100}]}

MOUNTINFO = """\
22 1 179:1 / / rw,relatime - ext4 /dev/mmcblk0p1 rw
40 22 0:37 / /volume1 rw,relatime - btrfs /dev/mapper/vg1-volume_1 rw
41 22 0:37 /@docker /volume1/@docker rw,relatime - btrfs /dev/mapper/vg1-volume_1 rw
42 22 0:37 /homes /home rw,relatime - btrfs /dev/mapper/vg1-volume_1 rw
43 22 8:33 / /mnt/@usb/sdc1 rw,relatime - exfat /dev/sdc1 rw
44 22 0:5 / /proc rw - proc proc rw
45 22 0:21 / /run rw - tmpfs tmpfs rw
"""

MDSTAT = """\
Personalities : [raid1] [raid6] [raid5] [raid4]
md0 : active raid1 sdb1[1] sda1[0]
      3906886464 blocks super 1.2 [2/2] [UU]
      bitmap: 0/30 pages [0KB], 65536KB chunk

md1 : active raid5 sdf1[3] sde1[1] sdd1[0](F)
      7813772288 blocks super 1.2 level 5, 512k chunk, algorithm 2 [3/2] [_UU]
      [====>................]  recovery = 22.6% (884003840/3906886144) finish=310.5min speed=162231K/sec

unused devices: <none>
"""


def _storage_files(tmp_path):
    st = tmp_path / "storage"
    st.mkdir(parents=True, exist_ok=True)
    (st / "lsblk.json").write_text(json.dumps(LSBLK))
    (st / "mountinfo").write_text(MOUNTINFO)
    (st / "mdstat").write_text(MDSTAT)
    (st / "usage").write_text("/volume1\t4096 974121093 487060546\n/mnt/@usb/sdc1\t32768 61000000 30000000\n")
    (st / "btrfs").write_text("aaaa-bbbb\tvolume1\tsingle \tdm-0 \t0\t0\n")
    (st / "zfs").write_text("tank\tDEGRADED\n")
    (st / "checked").write_text("2026-12-21T22:00:00Z")


@pytest.fixture()
def stor(tmp_path, monkeypatch):
    reset_db()
    from onenas import config, storage
    monkeypatch.setattr(storage, "STATE_DIR", str(tmp_path))
    monkeypatch.setenv("NAS_ROOT", "/volume1/homes/me")
    monkeypatch.setattr(config, "EXCLUDE_FOLDERS", [])
    _storage_files(tmp_path)
    for n in os.listdir(NAS) if os.path.isdir(NAS) else []:
        if n.startswith(("R16", "T7", "Photos", "Imports", "Users", "Big drive")):
            shutil.rmtree(os.path.join(NAS, n), ignore_errors=True)
    c = client()
    return c, tmp_path


def test_mdstat_parsing():
    from onenas import storage
    a = storage.parse_mdstat(MDSTAT)
    assert [x["name"] for x in a] == ["md0", "md1"]
    assert a[0]["level"] == "raid1" and a[0]["map"] == "UU" and a[0]["action"] is None
    assert a[1]["level"] == "raid5" and (a[1]["want"], a[1]["have"]) == (3, 2) and a[1]["action"] == "recovery"
    assert a[1]["progress"] == 22.6 and a[1]["finish"] == 310.5
    assert {m["device"]: m["state"] for m in a[1]["members"]}["sdd1"] == "failed"


def test_overview(stor):
    c, _ = stor
    d = c.get("/api/storage").json()
    assert d["available"] and d["main"] == "/volume1/homes/me"
    # volumes: system mounts, docker's subvolume and bind mounts left out
    paths = [v["path"] for v in d["volumes"]]
    assert paths == ["/mnt/@usb/sdc1", "/volume1"]
    v1 = next(v for v in d["volumes"] if v["path"] == "/volume1")
    assert v1["indexed"] == "main" and v1["total"] == 4096 * 974121093 and set(v1["disks"]) == {"sda", "sdb"}
    usb = next(v for v in d["volumes"] if v["path"] == "/mnt/@usb/sdc1")
    assert usb["indexed"] == "no" and usb["removable"] and usb["name"] == "T7"
    # drives: no loop devices; the eMMC is listed as such
    disks = {x["name"]: x for x in d["disks"]}
    assert set(disks) == {"sda", "sdb", "sdc", "mmcblk0"}
    assert disks["sdc"]["usb"] and disks["sdc"]["kind"] == "SSD" and disks["mmcblk0"]["kind"] == "eMMC"
    assert disks["sda"]["pools"] == ["md0"] and disks["sda"]["volumes"] == ["/volume1"]
    # pools: md0 healthy mirror holding volume1; md1 rebuilding; single-drive btrfs isn't a pool; zfs degraded
    pools = {p["name"]: p for p in d["pools"]}
    assert set(pools) == {"md0", "md1", "tank"}
    assert pools["md0"]["state"] == "healthy" and pools["md0"]["level"].startswith("RAID 1") and pools["md0"]["volumes"] == ["/volume1"]
    assert pools["md1"]["state"] == "rebuilding" and pools["md1"]["progress"] == 22.6
    assert pools["tank"]["state"] == "degraded"


def test_pool_alerts(stor, monkeypatch):
    from onenas import config, db, notify
    monkeypatch.setattr(config, "NOTIFY_EVENTS", ["disk"])
    with db.connect() as conn:
        out = notify.alerts(conn)
        titles = [o[0] for o in out]
        assert "Storage pool md1 is rebuilding" in titles and "Storage pool tank is degraded" in titles
        assert not any("md0" in t for t in titles)
        assert not [o for o in notify.alerts(conn) if "Storage pool" in o[0]]      # once a day


def test_add_a_drive(stor):
    c, tmp = stor
    r = c.post("/api/storage/drives", json={"drives": [{"path": "/volume1", "name": "V"}]})
    assert r.status_code == 400                                     # the main folder's volume can't be added again
    r = c.post("/api/storage/drives", json={"drives": [{"path": "/mnt/@usb/sdc1", "name": "../x"}]})
    assert r.status_code == 400
    r = c.post("/api/storage/drives", json={"drives": [{"path": "/mnt/@usb/sdc1", "name": "T7"}]})
    assert r.status_code == 200, r.text
    assert os.path.isdir(os.path.join(NAS, "T7"))                   # the folder it's mounted on
    req = json.loads((tmp / "drives.json").read_text())
    assert req["drives"] == [{"path": "/mnt/@usb/sdc1", "name": "T7"}] and (tmp / "drives-request").exists()
    d = c.get("/api/storage").json()
    assert d["pending"] and d["drives"] == req["drives"]
    assert next(v for v in d["volumes"] if v["path"] == "/mnt/@usb/sdc1")["indexed"] == "added"
    (tmp / "drives-applied").write_text(req["digest"])             # the updater did it
    d = c.get("/api/storage").json()
    assert not d["pending"] and d["offline"] == ["T7"]              # an empty folder, not a mounted drive: offline


def test_scanner_keeps_an_unplugged_drive_and_leaves_out_folders(stor):
    from onenas import config, db, scanner, storage
    c, _ = stor
    for rel in ("R16/keep.txt", "R16/skip/a.txt", "T7/photo.jpg"):
        os.makedirs(os.path.dirname(os.path.join(NAS, rel)), exist_ok=True)
        open(os.path.join(NAS, rel), "w").write("x")
    with db.connect() as conn:
        db.set_state(conn, "drives", json.dumps([{"path": "/mnt/@usb/sdc1", "name": "T7"}]))
        scanner.scan(conn)
        assert conn.execute("SELECT 1 FROM items WHERE path='T7/photo.jpg'").fetchone() is None   # offline: not walked
        conn.execute("INSERT INTO items (path, name, size, status) VALUES ('T7/old.jpg', 'old.jpg', 1, 'done')")
        os.unlink(os.path.join(NAS, "T7/photo.jpg"))
        scanner.scan(conn)
        assert conn.execute("SELECT 1 FROM items WHERE path='T7/old.jpg'").fetchone()           # kept while unplugged
        assert conn.execute("SELECT 1 FROM items WHERE path='R16/skip/a.txt'").fetchone()
        config.EXCLUDE_FOLDERS = ["R16/skip"]
        scanner.scan(conn)
        assert conn.execute("SELECT 1 FROM items WHERE path='R16/skip/a.txt'").fetchone() is None
        assert conn.execute("SELECT 1 FROM items WHERE path='R16/keep.txt'").fetchone()
        assert not storage.offline(conn) == []
    config.EXCLUDE_FOLDERS = []


def test_exclude_folders_setting(stor):
    c, _ = stor
    r = c.put("/api/settings", json={"exclude_folders": ["/Downloads/", "Backups/Old laptop", "../etc", "Downloads"]})
    assert r.status_code == 200
    assert r.json()["values"]["exclude_folders"] == ["Downloads", "Backups/Old laptop"]
    from onenas import config
    config.EXCLUDE_FOLDERS = []


def test_removing_a_drive_forgets_its_files(stor):
    c, _ = stor
    from onenas import db
    assert c.post("/api/storage/drives", json={"drives": [{"path": "/mnt/@usb/sdc1", "name": "T7"}]}).status_code == 200
    with db.connect() as conn:
        conn.execute("INSERT INTO items (path, name, size, status) VALUES ('T7/a.jpg', 'a.jpg', 1, 'done')")
    assert c.post("/api/storage/drives", json={"drives": []}).status_code == 200
    with db.connect() as conn:
        assert conn.execute("SELECT 1 FROM items WHERE path LIKE 'T7/%'").fetchone() is None
        from onenas import storage
        storage.tidy_removed(conn)
    assert not os.path.exists(os.path.join(NAS, "T7"))


# ---------------------------------------------------------------- import
def _jpeg(color=(200, 10, 10)):
    from io import BytesIO
    from PIL import Image
    b = BytesIO()
    Image.new("RGB", (8, 8), color).save(b, "JPEG")
    return b.getvalue()


@pytest.fixture()
def imp(stor):
    c, _ = stor
    os.makedirs(os.path.join(NAS, "R16"), exist_ok=True)
    return c


def _run(c, paths):
    r = c.post("/api/import", json={"paths": paths})
    assert r.status_code == 200, r.text
    for _ in range(100):
        st = c.get("/api/import").json()["status"]
        if st and st["state"] != "running":
            return st
        time.sleep(0.1)
    raise AssertionError("import didn't finish")


def test_google_takeout(imp):
    c = imp
    taken = datetime(2019, 7, 4, 15, 30).timestamp()
    pic, pic2 = _jpeg(), _jpeg((10, 200, 10))
    z = os.path.join(NAS, "R16", "takeout-20261201T000000Z-001.zip")
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("Takeout/Google Photos/Photos from 2019/IMG_0001.jpg", pic)
        zf.writestr("Takeout/Google Photos/Photos from 2019/IMG_0001.jpg.supplemental-metadata.json",
                    json.dumps({"title": "IMG_0001.jpg", "photoTakenTime": {"timestamp": str(int(taken))}}))
        zf.writestr("Takeout/Google Photos/Trip to Maine/IMG_0001.jpg", pic)            # the same photo in an album
        zf.writestr("Takeout/Google Photos/Trip to Maine/IMG_0002.jpg", pic2)
        zf.writestr("Takeout/Google Photos/Trip to Maine/metadata.json", "{}")
        zf.writestr("Takeout/Drive/Taxes/2025 return.pdf", b"%PDF-1.4 tax")
        zf.writestr("Takeout/Keep/Groceries.html", b"<p>eggs</p>")
        zf.writestr("Takeout/archive_browser.html", b"<html>")
    from onenas import db
    with db.connect() as conn:
        conn.execute("INSERT INTO items (path, name, size, status) VALUES (%s, %s, 1, 'done')",
                     ("R16/takeout-20261201T000000Z-001.zip", "takeout-20261201T000000Z-001.zip"))
    cands = c.get("/api/import").json()["candidates"]
    assert any(x["path"] == "R16/takeout-20261201T000000Z-001.zip" for x in cands)
    st = _run(c, ["R16/takeout-20261201T000000Z-001.zip"])
    assert st["state"] == "done", st
    p = os.path.join(NAS, "Photos/Imported/Google/2019/07/IMG_0001.jpg")
    assert os.path.isfile(p) and abs(os.path.getmtime(p) - taken) < 2
    assert st["imported"] == 4 and st["duplicates"] == 1 and st["dated"] >= 1
    assert os.path.isfile(os.path.join(NAS, "Imports/Google Drive/Taxes/2025 return.pdf"))
    assert os.path.isfile(os.path.join(NAS, "Imports/Google Keep/Groceries.html"))
    assert not os.path.exists(os.path.join(NAS, "Imports/Google/archive_browser.html"))
    # a second import of the same export adds nothing
    with db.connect() as conn:
        from onenas import scanner
        scanner.scan(conn)
        conn.execute("UPDATE items SET hash = %s WHERE path LIKE 'Photos/Imported/%%' OR path LIKE 'Imports/%%'", ("x",))
    from onenas import extract
    with db.connect() as conn:
        for r in conn.execute("SELECT id, path, size FROM items WHERE path LIKE 'Photos/Imported/%%' OR path LIKE 'Imports/%%'").fetchall():
            conn.execute("UPDATE items SET hash = %s WHERE id = %s", (extract.file_hash(os.path.join(NAS, r["path"]), r["size"]), r["id"]))
    st = _run(c, ["R16/takeout-20261201T000000Z-001.zip"])
    assert st["imported"] == 0 and st["duplicates"] == 5


def test_icloud_export(imp):
    c = imp
    z = os.path.join(NAS, "R16", "iCloud Photos Part 1 of 1.zip")
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("iCloud Photos Part 1 of 1/Photos/IMG_4410.JPG", _jpeg((1, 2, 3)))
        zf.writestr("iCloud Photos Part 1 of 1/Photos/Photo Details.csv",
                    "imgName,fileChecksum,favorite,hidden,deleted,originalCreationDate,viewCount,importDate\n"
                    "IMG_4410.JPG,abc,no,no,no,\"Saturday March 2,2024 9:15 AM GMT\",1,\n")
        zf.writestr("iCloud Photos Part 1 of 1/iCloud Drive/Notes/plan.txt", b"plan")
    st = _run(c, ["R16/iCloud Photos Part 1 of 1.zip"])
    assert st["state"] == "done", st
    p = os.path.join(NAS, "Photos/Imported/iCloud/2024/03/IMG_4410.JPG")
    assert os.path.isfile(p)
    assert datetime.fromtimestamp(os.path.getmtime(p), timezone.utc).strftime("%Y-%m-%d %H:%M") == "2024-03-02 09:15"
    assert os.path.isfile(os.path.join(NAS, "Imports/iCloud Drive/Notes/plan.txt"))


def test_import_refuses_other_things(imp):
    c = imp
    open(os.path.join(NAS, "R16", "notes.txt"), "w").write("x")
    assert c.post("/api/import", json={"paths": ["R16/notes.txt"]}).status_code == 400
    assert c.post("/api/import", json={"paths": ["../etc"]}).status_code == 400
    assert c.post("/api/import", json={"paths": []}).status_code == 400


def test_import_target_paths():
    from onenas import importer
    assert importer.target("Takeout/Google Photos/x/IMG.jpg.json", "google", None) is None
    assert importer.target("Takeout/YouTube and YouTube Music/history/watch-history.html", "google", None) == \
        "Imports/Google YouTube and YouTube Music/history/watch-history.html"
    assert importer.target("Takeout/Drive/a.mp4", "google", None) == "Imports/Google Drive/a.mp4"     # a video in Drive stays in Drive
    assert importer.target("Takeout/Google Photos/a.mp4", "google", None) == "Photos/Imported/Google/Undated/a.mp4"


# ---------------------------------------------------------------- Apps
@pytest.fixture()
def apps_dir(tmp_path, monkeypatch):
    reset_db()
    from onenas import apps
    monkeypatch.setattr(apps, "STATE_DIR", str(tmp_path))
    d = tmp_path / "apps"
    d.mkdir()
    (tmp_path / "updater-alive").write_text(str(int(time.time())))
    cs = [{"name": "/immich_server", "image": "ghcr.io/immich-app/immich-server:release", "image_id": "sha256:aaa", "state": "running",
           "health": "healthy", "started": "2026-12-20T10:00:00.123456789Z", "restarts": 0, "exit_code": 0, "project": "immich",
           "service": "immich-server", "ports": {"2283/tcp": [{"HostIp": "0.0.0.0", "HostPort": "2283"}]}},
          {"name": "tailscale", "image": "tailscale/tailscale:latest", "image_id": "sha256:bbb", "state": "exited", "health": None,
           "started": "2026-12-19T10:00:00Z", "restarts": 3, "exit_code": 1, "project": "", "service": "", "ports": {}},
          {"name": "onenas-updater-1", "image": "onenas-updater", "image_id": "sha256:ccc", "state": "running", "health": None,
           "started": "2026-12-21T10:00:00Z", "restarts": 0, "exit_code": 0, "project": "onenas", "service": "updater", "ports": {}}]
    (d / "containers.jsonl").write_text("\n".join(json.dumps(x) for x in cs) + "\nnot json\n")
    (d / "stats.jsonl").write_text(json.dumps({"Name": "immich_server", "CPUPerc": "3.25%", "MemUsage": "512MiB / 8GiB", "MemPerc": "6.25%"}))
    (d / "images.jsonl").write_text(json.dumps({"id": "sha256:aaa", "digests": ["ghcr.io/immich-app/immich-server@sha256:old"]}))
    (d / "remote.jsonl").write_text(json.dumps({"ref": "ghcr.io/immich-app/immich-server:release", "digest": "sha256:new"}))
    (d / "checked").write_text("2026-12-21T22:00:00Z")
    return client(), tmp_path


def test_apps_listing(apps_dir):
    c, _ = apps_dir
    d = c.get("/api/apps").json()
    assert d["online"]
    by = {a["name"]: a for a in d["apps"]}
    im = by["immich_server"]
    assert im["cpu"] == 3.25 and im["mem"] == "512MiB" and im["update"] is True and im["ports"] == ["2283→2283"] and im["up_seconds"] > 0
    assert by["tailscale"]["up_seconds"] is None and d["problems"] == ["tailscale"]
    assert d["updates"] == ["immich_server"]
    assert not by["onenas-updater-1"]["can_restart"] and by["onenas-updater-1"]["built_here"]


def test_apps_restart_and_logs(apps_dir):
    c, tmp = apps_dir
    assert c.post("/api/apps/onenas-updater-1/restart").status_code == 400
    assert c.post("/api/apps/nope/restart").status_code == 404
    assert c.post("/api/apps/bad%20name/restart").status_code == 400
    assert c.post("/api/apps/tailscale/restart").status_code == 200
    assert json.loads((tmp / "apps-request.json").read_text())["action"] == "restart"
    (tmp / "apps-request.json").unlink()                           # the updater took it: the next one waits for that
    assert c.post("/api/apps/immich_server/logs").status_code == 200
    assert c.get("/api/apps/immich_server/logs").json() == {"ready": False, "text": "", "at": None}
    (tmp / "apps" / "logs").mkdir()
    (tmp / "apps" / "logs" / "immich_server.txt").write_text("started\n")
    assert c.get("/api/apps/immich_server/logs").json()["text"] == "started\n"
    (tmp / "updater-alive").write_text("1")
    assert c.post("/api/apps/tailscale/restart").status_code == 409
