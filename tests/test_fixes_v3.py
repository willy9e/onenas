"""The volumes OneNAS indexes besides its main folder (storage.py, the updater's part of it) and the cloud
drives it copies onto the NAS (cloud.py)."""
import json
import os

import pytest

from conftest import client, reset_db

T7 = "/mnt/@usb/sdc1"


@pytest.fixture()
def nas(tmp_path, monkeypatch):
    """Signed in as the owner of a NAS with folders of its own. Its main folder is on /volume1."""
    reset_db()
    from onenas import config, storage
    (tmp_path / "files").mkdir()
    (tmp_path / "state" / "storage").mkdir(parents=True)
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path / "files"))
    monkeypatch.setattr(config, "EXCLUDE_FOLDERS", [])
    monkeypatch.setattr(storage, "STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("NAS_ROOT", "/volume1/homes/me")
    (tmp_path / "state" / "storage" / "checked").write_text("2026-12-24T09:00:00Z")
    _mounted()
    return client(addons=())


def _state(name):
    from onenas import storage
    return os.path.join(storage.STATE_DIR, name)


def _mounted(*paths):
    """What the NAS has mounted right now besides /volume1, as health.sh writes it down: a drive at each of these."""
    lines = ["22 1 179:1 / / rw,relatime - ext4 /dev/mmcblk0p1 rw", "40 22 0:37 / /volume1 rw,relatime - btrfs /dev/mapper/vg1-volume_1 rw"]
    for n, p in enumerate(paths):
        mp = "".join(f"\\{ord(ch):03o}" if ch in " \t\n\\" else ch for ch in p)       # the kernel writes those four as octal
        lines.append(f"{50 + n} 22 8:{33 + 16 * n} / {mp} rw,relatime - exfat /dev/disk/by-id/usb-{n} rw")
    with open(_state("storage/mountinfo"), "w") as f:
        f.write("\n".join(lines) + "\n")


def _choose(cl, *drives):
    return cl.post("/api/storage/drives", json={"drives": [{"path": p, "name": n} for p, n in drives]})


def _on_the_list(cl):
    return [(d["path"], d["name"]) for d in cl.get("/api/storage").json()["drives"]]


def _index(*paths, tags=()):
    from onenas import db
    with db.connect() as c:
        for p in paths:
            c.execute("INSERT INTO items (path, name, size, status, tags) VALUES (%s, %s, 1, 'done', %s)", (p, os.path.basename(p), list(tags)))


def _indexed():
    from onenas import db
    with db.connect() as c:
        return {r["path"]: r["tags"] for r in c.execute("SELECT path, tags FROM items ORDER BY path")}


# ---------------------------------------------------------------- the list of volumes
def test_a_drive_thats_unplugged_stays_on_the_list_when_the_others_change(nas):
    _mounted(T7)
    assert _choose(nas, (T7, "T7")).status_code == 200
    _index("T7/a.jpg", tags=["holiday"])
    # pulled out, and another one plugged in and added: T7 stays, with what OneNAS knows about its files
    _mounted("/mnt/@usb/sde1")
    r = _choose(nas, (T7, "T7"), ("/mnt/@usb/sde1", "Films"))
    assert r.status_code == 200, r.text
    assert _on_the_list(nas) == [(T7, "T7"), ("/mnt/@usb/sde1", "Films")]
    assert _indexed() == {"T7/a.jpg": ["holiday"]}
    asked = json.load(open(_state("drives.json")))
    assert asked["drives"] == [{"path": T7, "name": "T7"}, {"path": "/mnt/@usb/sde1", "name": "Films"}]      # and the updater mounts it as before
    # the other way round too: Films goes off the list, T7 stays
    assert _choose(nas, (T7, "T7")).status_code == 200
    assert _on_the_list(nas) == [(T7, "T7")] and _indexed() == {"T7/a.jpg": ["holiday"]}


def test_nothing_else_the_nas_doesnt_have_gets_on_the_list(nas):
    _mounted(T7)
    assert _choose(nas, (T7, "T7")).status_code == 200
    _index("T7/a.jpg")
    _mounted()
    # its folder can't get another name while it's away: OneNAS would forget its files and find none under the new one
    r = _choose(nas, (T7, "Photos"))
    assert r.status_code == 400 and r.json()["detail"] == f"{T7} isn't connected right now. Connect it before giving its folder another name"
    # one that was never added, and the main folder's own volume, are refused as they always were
    for path in ("/mnt/@usb/sdz1", "/volume1", ""):
        r = _choose(nas, (T7, "T7"), (path, "Other"))
        assert r.status_code == 400 and r.json()["detail"] == f"{path or 'That'} isn't a volume OneNAS can add"
    assert _on_the_list(nas) == [(T7, "T7")] and list(_indexed()) == ["T7/a.jpg"]
    # left off on purpose (the iPhone app's Stop indexing sends just that), it goes, and its files with it
    assert _choose(nas).status_code == 200
    assert _on_the_list(nas) == [] and _indexed() == {}


def test_a_drive_pulled_out_while_it_was_mounted_can_stay_too(nas, monkeypatch):
    """What's left of it in OneNAS's container is a mount that answers nothing but errors."""
    from onenas import config
    _mounted(T7)
    assert _choose(nas, (T7, "T7")).status_code == 200
    _mounted("/mnt/@usb/sde1")
    dead, real = os.path.join(config.DATA_ROOT, "T7"), os.makedirs

    def makedirs(path, *a, **k):
        if path == dead:
            raise FileExistsError(17, "File exists", path)       # there, but it can't be looked at: not a folder, says makedirs
        return real(path, *a, **k)
    monkeypatch.setattr(os, "makedirs", makedirs)
    assert _choose(nas, (T7, "T7"), ("/mnt/@usb/sde1", "Films")).status_code == 200
    assert _on_the_list(nas) == [(T7, "T7"), ("/mnt/@usb/sde1", "Films")]
