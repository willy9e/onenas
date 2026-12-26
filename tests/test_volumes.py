"""Drives & folders on real NAS layouts (tests/nas): every volume that holds files is listed under the name
the NAS gives it, the NAS's own system volumes are set apart, and the main folder is never offered twice."""
import json
import os

import pytest

from conftest import client, reset_db

HERE = os.path.join(os.path.dirname(__file__), "nas")
G = 1024 ** 3


def _nas(tmp_path, monkeypatch, name, main, usage, lsblk=None):
    from onenas import config, storage
    st = tmp_path / "storage"
    st.mkdir(parents=True, exist_ok=True)
    (st / "mountinfo").write_text(open(os.path.join(HERE, f"{name}.mountinfo")).read())
    (st / "lsblk.json").write_text(json.dumps(lsblk) if lsblk else open(os.path.join(HERE, f"{name}.lsblk.json")).read())
    (st / "usage").write_text("".join(f"{mp}\t4096 {int(total * G / 4096)} {int(free * G / 4096)}\n" for mp, (total, free) in usage.items()))
    (st / "checked").write_text("2026-12-22T22:47:00Z")
    monkeypatch.setattr(storage, "STATE_DIR", str(tmp_path))
    monkeypatch.setenv("NAS_ROOT", main)
    monkeypatch.setattr(config, "EXCLUDE_FOLDERS", [])


UGREEN = {"/volume1": (923, 600), "/volume2": (9297, 6400), "/volume3": (901, 890), "/volume4": (454, 300), "/home": (9297, 6400), "/mnt/@usb/sdd1": (3726, 3583),
          "/mnt/@usb/sde1": (931.5, 931.4), "/mnt/@usb/sdf2": (3726, 3726), "/mnt/factory": (0.0085, 0.0078), "/rootfs": (1.9, 0.4), "/ugreen": (3.9, 1.1),
          "/rootfs/base": (0.756, 0), "/rootfs/kernel": (0.086, 0), "/rootfs/apt": (0.161, 0), "/rootfs/fw": (0.367, 0), "/rootfs/oem": (0.001, 0)}


@pytest.fixture()
def ugreen(tmp_path, monkeypatch):
    reset_db()
    _nas(tmp_path, monkeypatch, "ugreen-dxp8800", "/home/willy9e", UGREEN)
    return client(addons=()), tmp_path


def test_ugreen_lists_every_volume_and_sets_the_system_apart(ugreen):
    cl, _ = ugreen
    d = cl.get("/api/storage").json()
    v = {x["path"]: x for x in d["volumes"]}
    files = sorted(p for p, x in v.items() if not x["system"])
    assert files == ["/mnt/@usb/sdd1", "/mnt/@usb/sde1", "/mnt/@usb/sdf2", "/volume1", "/volume2", "/volume3", "/volume4"], files
    assert sorted(p for p, x in v.items() if x["system"]) == ["/mnt/factory", "/rootfs", "/rootfs/apt", "/rootfs/base", "/rootfs/fw", "/rootfs/kernel", "/rootfs/oem", "/ugreen"]
    assert "/home" not in v and "/boot" not in v and "/overlay" not in v
    # which drives each is on, through LVM and RAID
    assert (v["/volume1"]["disks"], v["/volume2"]["disks"], v["/volume3"]["disks"], v["/volume4"]["disks"]) == (["sdb"], ["sdc"], ["sda"], ["nvme1n1"])
    assert v["/volume4"]["fstype"] == "ext4" and v["/mnt/@usb/sdd1"]["removable"] and not v["/volume1"]["removable"] and d["unknown"] == []
    # the main folder is /home/willy9e, which is /volume2/@home/willy9e: the volume can be added, minus that part
    v2 = v["/volume2"]
    assert v2["also"] == ["/home"] and v2["main_inside"] == "@home/willy9e" and v2["indexed"] == "no" and "isn't indexed twice" in v2["how"]
    assert all(x["indexed"] == "no" and not x["main_inside"] for p, x in v.items() if p != "/volume2")
    nv = next(x for x in d["disks"] if x["name"] == "nvme1n1")
    assert nv["kind"] == "NVMe SSD" and nv["volumes"] == ["/volume4"]


def test_adding_the_volume_the_main_folder_is_in(ugreen, monkeypatch):
    cl, tmp = ugreen
    from onenas import config, storage
    monkeypatch.setattr(storage, "request_apply", lambda want: None)
    r = cl.post("/api/storage/drives", json={"drives": [{"path": "/volume2", "name": "Volume2"}, {"path": "/volume4", "name": "NVMe"}]})
    assert r.status_code == 200, r.text
    assert config.EXCLUDE_FOLDERS == ["Volume2/@home/willy9e"]                      # not indexed a second time
    v = {x["path"]: x for x in cl.get("/api/storage").json()["volumes"]}
    assert v["/volume2"]["indexed"] == "added" and v["/volume4"]["name"] == "NVMe"
    assert cl.post("/api/storage/drives", json={"drives": [{"path": "/home", "name": "Home"}]}).status_code == 400
    for n in ("Volume2", "NVMe"):
        os.rmdir(os.path.join(config.DATA_ROOT, n))


def test_volumes_show_even_when_their_devices_arent_known(tmp_path, monkeypatch):
    """What 0.23.0 saw on this NAS: the health container's lsblk without anything on LVM."""
    reset_db()
    full = json.load(open(os.path.join(HERE, "ugreen-dxp8800.lsblk.json")))

    def cut(n):
        n = dict(n)
        n["children"] = [cut(c) for c in n.get("children", []) if c.get("type") not in ("lvm", "raid1")]
        return n
    _nas(tmp_path, monkeypatch, "ugreen-dxp8800", "/home/willy9e", UGREEN, {"blockdevices": [cut(b) for b in full["blockdevices"]]})
    cl = client(addons=())
    d = cl.get("/api/storage").json()
    paths = [x["path"] for x in d["volumes"] if not x["system"]]
    assert {"/volume1", "/volume2", "/volume3", "/volume4"} <= set(paths)
    assert d["unknown"] == ["/volume1", "/volume2", "/volume3", "/volume4"]          # and System check says so
    from onenas import health, selfcheck
    monkeypatch.setattr(health, "info", lambda: {"drives": [{"name": "sda", "status": "ok"}]})
    r = selfcheck.drives()
    assert r["state"] == "warn" and "/volume1" in r["said"] and "Copy details" in r["fix"]
    t = cl.get("/api/storage/details").json()["text"]
    assert "/dev/mapper/ug_ADD62F_1794616577_pool1-volume1" in t and "/volume3 ext4 no disks=?" in t and "SSDA" not in t and "/proc" not in t.split("== devices")[0].replace("/proc/1", "")


@pytest.mark.parametrize("mp,fs,src,label,total,removable,system", [
    ("/volume1", "btrfs", "/dev/mapper/cachedev_0", "", 3600, False, False),            # Synology
    ("/volumeUSB1/usbshare", "exfat", "/dev/sdq1", "T7", 1800, True, False),
    ("/share/CACHEDEV1_DATA", "ext4", "/dev/mapper/cachedev1", "DataVol1", 7200, False, False),   # QNAP
    ("/mnt/HDA_ROOT", "ext3", "/dev/md9", "", 0.5, False, True),
    ("/mnt/ext", "ext4", "/dev/md13", "", 0.4, False, True),
    ("/volume0", "ext4", "/dev/md0", "", 2, False, True),                               # Asustor's system volume
    ("/mnt/tank", "zfs", "tank", "", 14000, False, False),                              # TrueNAS
    ("/mnt/tank/.system", "zfs", "tank/.system", "", 14000, False, True),
    ("/var/db/system", "zfs", "boot-pool/.system", "", 200, False, True),
    ("/mnt/.ix-apps", "zfs", "tank/ix-apps", "", 14000, False, True),
    ("/mnt/disk1", "xfs", "/dev/md1p1", "", 8000, False, False),                        # Unraid
    ("/mnt/cache", "btrfs", "/dev/nvme0n1p1", "", 900, False, False),
    ("/srv/dev-disk-by-uuid-1f0c", "ext4", "/dev/sdb1", "data", 3700, False, False),    # OpenMediaVault
    ("/boot/efi", "vfat", "/dev/sda1", "EFI", 0.5, False, True),
    ("/DATA", "ext4", "/dev/sda3", "", 900, False, False),                              # CasaOS / ZimaOS
    ("/mnt2/ROOT", "btrfs", "/dev/sda3", "ROOT", 110, False, True),                     # Rockstor
    ("/mnt/stick", "vfat", "/dev/sdx1", "KINGSTON", 8, True, False),                    # a small stick you plugged in is yours
    ("/media/usb0", "exfat", "/dev/sdy1", "PHOTOS", 8, True, False),
    ("/mnt/recoverypart", "ext4", "/dev/sda4", "recovery", 20, False, True),
    ("/mnt/small", "ext4", "/dev/sdz1", "", 6, False, True),                            # too small to be for files
])
def test_other_systems_volumes(mp, fs, src, label, total, removable, system):
    """From how these systems lay out their disks (not yet from a real one of each: tests/nas is for those)."""
    from onenas import storage
    why = storage.system_volume({"path": mp, "fstype": fs, "device": src, "label": label, "total": int(total * G), "removable": removable})
    assert bool(why) == system, (mp, why)


def test_labels_come_from_whichever_list_has_them(tmp_path, monkeypatch):
    """The NAS's devices seen from outside carry no labels; the health container's own list fills them in."""
    reset_db()
    full = json.load(open(os.path.join(HERE, "ugreen-dxp8800.lsblk.json")))

    def bare(n):
        return {**{k: v for k, v in n.items() if k not in ("label", "fstype", "children")}, "children": [bare(c) for c in n.get("children", [])]}

    def cut(n):
        n = dict(n)
        n["children"] = [cut(c) for c in n.get("children", []) if c.get("type") not in ("lvm", "raid1")]
        return n
    _nas(tmp_path, monkeypatch, "ugreen-dxp8800", "/home/willy9e", UGREEN, {"blockdevices": [bare(b) for b in full["blockdevices"]]})
    (tmp_path / "storage" / "lsblk-here.json").write_text(json.dumps({"blockdevices": [cut(b) for b in full["blockdevices"]]}))
    v = {x["path"]: x for x in client(addons=()).get("/api/storage").json()["volumes"]}
    assert v["/mnt/@usb/sdd1"]["label"] == "4TB" and v["/mnt/@usb/sdd1"]["name"] == "4TB" and v["/volume1"]["disks"] == ["sdb"] and v["/ugreen"]["system"]
    assert v["/volume1"]["name"] == "Volume1"                                # a volume by its place, not "Pool1"


def test_a_volume_twice_or_inside_another_is_refused(ugreen, monkeypatch):
    """Both would show the same files under two names, each of them a "copy" of the other."""
    cl, _ = ugreen
    from onenas import config, storage
    asked = []
    monkeypatch.setattr(storage, "request_apply", asked.append)

    def add(*drives):
        return cl.post("/api/storage/drives", json={"drives": [{"path": p, "name": n} for p, n in drives]})
    r = add(("/volume1", "Films"), ("/volume3", "More"), ("/volume1", "Films too"))
    assert r.status_code == 400 and "/volume1 is in the list twice" in r.json()["detail"]
    for pair in ([("/rootfs", "Root"), ("/rootfs/base", "Base")], [("/rootfs/base", "Base"), ("/rootfs", "Root")]):
        r = add(*pair)
        assert r.status_code == 400 and "/rootfs/base is inside /rootfs" in r.json()["detail"], r.text
    assert asked == [] and cl.get("/api/storage").json()["drives"] == [] and not {"Films", "Root", "Base"} & set(os.listdir(config.DATA_ROOT))
    # each by itself, and two that are beside each other
    assert add(("/rootfs/base", "Base")).status_code == 200 and add(("/volume1", "Films"), ("/volume3", "More")).status_code == 200
    for n in ("Base", "Films", "More"):
        os.rmdir(os.path.join(config.DATA_ROOT, n))


def test_a_volume_and_one_inside_it_that_are_on_the_list_already_can_stay(ugreen, monkeypatch):
    """Such a pair could be added once. The pages send the whole list for every change: refusing the pair would refuse
    each of those, until one of the two is unticked, and that forgets its files."""
    cl, _ = ugreen
    from onenas import config, db, storage
    asked = []
    monkeypatch.setattr(storage, "request_apply", asked.append)
    root, base, films = ({"path": p, "name": n} for p, n in (("/rootfs", "Root"), ("/rootfs/base", "Base"), ("/volume1", "Films")))
    with db.connect() as c:
        db.set_state(c, "drives", json.dumps([root, base]))
        c.execute("INSERT INTO items (path, name, size, status) VALUES ('Base/notes.txt', 'notes.txt', 5, 'done')")
        r = cl.post("/api/storage/drives", json={"drives": [root, base, films]})
        assert r.status_code == 200 and asked == [[root, base, films]], r.text
        assert c.execute("SELECT 1 FROM items WHERE path = 'Base/notes.txt'").fetchone()
        # one of them a second time is refused as ever, and so is the pair once one of the two was taken off
        r = cl.post("/api/storage/drives", json={"drives": [root, base, {"path": "/rootfs", "name": "Root too"}]})
        assert r.status_code == 400 and "/rootfs is in the list twice" in r.json()["detail"]
        assert cl.post("/api/storage/drives", json={"drives": [root, films]}).status_code == 200
        r = cl.post("/api/storage/drives", json={"drives": [root, base, films]})
        assert r.status_code == 400 and "/rootfs/base is inside /rootfs" in r.json()["detail"] and len(asked) == 2
    for n in ("Root", "Base", "Films"):
        os.rmdir(os.path.join(config.DATA_ROOT, n))
