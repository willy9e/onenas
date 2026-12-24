"""Fixes to the off-site copies (the newest backup's, and the folders you choose) and to copies on hold: a drive that isn't
there, what a copy leaves out, what the storage won't do, how long it may take, a link, and a hold that comes meanwhile.
Nothing here reaches a network: a stand-in does rclone's work, with a folder for the storage."""
import hashlib
import json
import os
import re
import shutil

import pytest

from conftest import client, reset_db

NAS = "/tmp/nas2"
DUMP = "onenas-2026-12-20_0300.dump"


class Rclone:
    """Stands in for rclone (offsite._rclone), with a folder for the storage. It does what the copies ask of it, by the rules
    in rclone's manual: a pattern counts at any depth, and only at the top of what's copied when it starts with a slash; what
    a pattern leaves out stays there as it is; links aren't followed; a file that's replaced or gone moves to --backup-dir."""

    def __init__(self, top):
        self.top, self.asked, self.meanwhile = str(top), [], lambda args: None

    def path(self, remote):
        name, _, rest = remote.partition(":")
        return os.path.join(self.top, *{"safe": [], "files": ["files"]}[name], rest)

    def has(self, remote="files:current"):
        """The files in a folder there."""
        top = self.path(remote)
        return sorted(os.path.relpath(os.path.join(d, n), top) for d, _, names in os.walk(top) for n in names)

    def __call__(self, args, timeout=3600):
        self.asked.append((args, timeout))
        self.meanwhile(args)
        what, *rest = args
        plain, opts = [], {"--exclude": []}
        while rest:
            a = rest.pop(0)
            if a == "--exclude":
                opts[a].append(self._rule(rest.pop(0)))
            elif a in ("--backup-dir", "--files-from"):
                opts[a] = rest.pop(0)
            elif not a.startswith("--"):
                plain.append(a)
        return getattr(self, f"_{what}")(plain, opts) or ""

    @staticmethod
    def _rule(pattern):
        words = re.split(r"(\*\*|\*)", pattern.lstrip("/"))
        return re.compile(("^" if pattern.startswith("/") else "(^|/)") + "".join({"**": ".*", "*": "[^/]*"}.get(w, re.escape(w)) for w in words) + "$")

    def _not_there(self):
        from onenas import offsite
        return offsite.NotThere("directory not found")

    def _sync(self, plain, opts):
        src, dst, old = plain[0], self.path(plain[1]), self.path(opts["--backup-dir"])
        if not os.path.isdir(src):
            raise self._not_there()
        here = {os.path.relpath(os.path.join(d, n), src) for d, _, names in os.walk(src) for n in names if not os.path.islink(os.path.join(d, n))}
        wanted = lambda rel: not any(r.search(rel) for r in opts["--exclude"])
        read = lambda p: open(p, "rb").read()
        for rel in filter(wanted, self.has(plain[1])):
            if rel not in here or read(os.path.join(src, rel)) != read(os.path.join(dst, rel)):
                os.makedirs(os.path.dirname(os.path.join(old, rel)), exist_ok=True)
                os.replace(os.path.join(dst, rel), os.path.join(old, rel))
        for rel in filter(wanted, here):
            os.makedirs(os.path.dirname(os.path.join(dst, rel)), exist_ok=True)
            shutil.copyfile(os.path.join(src, rel), os.path.join(dst, rel))

    def _copy(self, plain, opts):
        src, dst = (p if os.path.isabs(p) else self.path(p) for p in plain)
        if not os.path.isdir(src):
            raise self._not_there()
        os.makedirs(dst, exist_ok=True)
        if "--files-from" in opts:
            for n in open(opts["--files-from"]).read().split():
                shutil.copyfile(os.path.join(src, n), os.path.join(dst, n))
        else:
            shutil.copytree(src, dst, dirs_exist_ok=True)

    def _hashsum(self, plain, opts):
        p = self.path(plain[1])
        if not os.path.isfile(p):
            raise self._not_there()
        return f"{hashlib.sha256(open(p, 'rb').read()).hexdigest()}  {os.path.basename(p)}\n"

    def _lsf(self, plain, opts):
        if not os.path.isdir(p := self.path(plain[0])):
            raise self._not_there()
        return "".join(n + ("/" if os.path.isdir(os.path.join(p, n)) else "") + "\n" for n in sorted(os.listdir(p)))

    def _purge(self, plain, opts):
        shutil.rmtree(self.path(plain[0]))

    def _deletefile(self, plain, opts):
        os.unlink(self.path(plain[0]))


@pytest.fixture()
def there(tmp_path, monkeypatch):
    """Where copies go to: a folder, with a stand-in for rclone in front of it."""
    from onenas import offsite
    (tmp_path / "there").mkdir()
    stands_in = Rclone(tmp_path / "there")
    monkeypatch.setattr(offsite, "_rclone", stands_in)
    return stands_in


@pytest.fixture()
def cl(there, monkeypatch, tmp_path):
    """The owner, signed in, on a NAS with one backup (DUMP), a place to send copies to and the folder X15/Docs, which has one
    file, chosen to be copied there."""
    from onenas import config, offsite, storage
    reset_db()
    for k in ("OFFSITE_KIND", "OFFSITE_BUCKET", "OFFSITE_KEY_ID", "OFFSITE_SECRET", "OFFSITE_PASSPHRASE", "FILES_OFFSITE", "EXCLUDE_FOLDERS"):
        monkeypatch.setattr(config, k, getattr(config, k))       # put back after the test
    (tmp_path / "backups").mkdir()
    (tmp_path / "backups" / DUMP).write_bytes(b"PGDMP all of it")
    monkeypatch.setattr(offsite, "BACKUP_DIR", str(tmp_path / "backups"))
    (tmp_path / "state" / "storage").mkdir(parents=True)
    monkeypatch.setattr(storage, "STATE_DIR", str(tmp_path / "state"))
    mine = [f"{NAS}/{d}" for d in ("X15", "X15Disk", "_restored")]
    for d in mine:
        shutil.rmtree(d, ignore_errors=True)
    _file("X15/Docs/a.txt")
    c = client(addons=())
    assert c.put("/api/settings", json={"offsite_kind": "s3", "offsite_bucket": "b", "offsite_key_id": "a made-up key", "offsite_secret": "a made-up secret",
                                        "offsite_passphrase": "a long passphrase", "files_offsite": ["X15/Docs"]}).status_code == 200
    yield c
    for d in mine:
        shutil.rmtree(d, ignore_errors=True)


def _file(rel, says="as it was"):
    os.makedirs(os.path.dirname(f"{NAS}/{rel}"), exist_ok=True)
    with open(f"{NAS}/{rel}", "w") as f:
        f.write(says)


def _choose(cl, *folders):
    """The folders to copy off-site, one per line of the box in Settings."""
    assert cl.put("/api/settings", json={"files_offsite": list(folders)}).status_code == 200


def _night(cl):
    """The night's copy. Gives back what came of it, and the page after it."""
    from onenas import db, offsite_files
    with db.connect() as c:
        went = offsite_files.run(c, force=True)
    return went, cl.get("/api/offsite/files").json()


# ---------------------------------------------------------------- an added volume, and whether it's there
def test_a_volume_that_the_main_folder_is_a_part_of_is_there(cl, monkeypatch, tmp_path):
    """OpenMediaVault shares a folder by mounting it once more at /export, and a NAS's /home can be a part of /volume2: with such a
    main folder, the volume it's a part of can be added too. Both are one filesystem then, and os.path.ismount() goes by the
    filesystem's number (Python's manual says it can't tell such a mount): the volume was never read in, and "not connected" for good."""
    from onenas import config, db, scanner, storage
    monkeypatch.setenv("NAS_ROOT", "/export/share")
    state = tmp_path / "state"
    disk = "- ext4 /dev/sdb1 rw"
    (state / "storage" / "checked").write_text("2026-12-24T09:00:00Z")
    (state / "storage" / "mountinfo").write_text(f"22 1 179:1 / / rw,relatime - ext4 /dev/mmcblk0p1 rw\n40 22 8:17 / /srv/disk1 rw,relatime {disk}\n"
                                                 f"41 22 8:17 /share /export/share rw,relatime {disk}\n")
    root, here = os.path.realpath(config.DATA_ROOT), tmp_path / "mountinfo"        # the mounts of OneNAS's own container
    monkeypatch.setattr(storage, "MOUNTS", str(here))

    def mounted(yes):
        here.write_text(f"650 600 0:52 / / rw - overlay overlay rw\n700 650 8:17 /share {root} rw,relatime {disk}\n"
                        + (f"701 700 8:17 / {root}/X15Disk rw,relatime {disk}\n" if yes else ""))
    indexed = lambda c: [r["path"] for r in c.execute("SELECT path FROM items WHERE path LIKE 'X15Disk/%%'")]
    page = lambda: cl.get("/api/storage").json()["offline"]

    assert cl.post("/api/storage/drives", json={"drives": [{"path": "/srv/disk1", "name": "X15Disk"}]}).status_code == 200
    (state / "drives-applied").write_text(json.loads((state / "drives.json").read_text())["digest"])        # the updater has started OneNAS with it
    mounted(True)
    assert page() == ["X15Disk"]                 # nothing on it: it isn't told from one that isn't there, as before
    _file("X15Disk/Film/a.mkv")
    assert page() == []
    with db.connect() as c:
        scanner.scan(c)
        assert indexed(c) == ["X15Disk/Film/a.mkv"]
        mounted(False)                           # a restart without the disk: what's in the folder now isn't on it
        assert storage.offline(c) == ["X15Disk"] == page()
        shutil.rmtree(f"{NAS}/X15Disk/Film")
        scanner.scan(c)
        assert indexed(c) == ["X15Disk/Film/a.mkv"]
    # taken off the list, it stays mounted until OneNAS has started again without it, and is left out for as long
    mounted(True)
    _file("X15Disk/Film/a.mkv")
    assert cl.post("/api/storage/drives", json={"drives": []}).status_code == 200
    with db.connect() as c:
        storage.tidy_removed(c)
        assert storage.removed(c) == ["X15Disk"]
        scanner.scan(c)
        assert indexed(c) == []
        mounted(False)
        storage.tidy_removed(c)
        assert storage.removed(c) == []
