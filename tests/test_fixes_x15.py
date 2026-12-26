"""Fixes to the off-site copies (the newest backup's, and the folders you choose) and to copies on hold: a drive that isn't
there, what a copy leaves out, what the storage won't do, how long it may take, a link, and a hold that comes meanwhile.
Nothing here reaches a network: a stand-in does rclone's work, with a folder for the storage."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
from contextlib import suppress
from datetime import date, datetime
from types import SimpleNamespace

import pytest

from conftest import client, reset_db

NAS = "/tmp/nas2"
DUMP = "onenas-2026-12-20_0300.dump"


class Rclone:
    """Stands in for rclone (offsite._rclone), with a folder for the storage. It does what the copies ask of it, by the rules
    in rclone's manual: a pattern counts at any depth, and only at the top of what's copied when it starts with a slash; what
    a pattern leaves out stays there as it is; links aren't followed; a file that's replaced or gone moves to --backup-dir; with
    --update one that's newer there stays; and after an error it begins again, --retries times in all (three, unless OneNAS asks for
    something else)."""

    def __init__(self, top):
        self.top, self.asked, self.real, self.meanwhile = str(top), [], None, lambda args: None

    def path(self, remote):
        name, _, rest = remote.partition(":")
        rest = "/".join("(a dot)" if x == "." else x for x in rest.split("/"))       # it encrypts names one by one, a dot like any other
        return os.path.join(self.top, *{"safe": [], "files": ["files"]}[name], rest)

    def has(self, remote="files:current"):
        """The files in a folder there."""
        top = self.path(remote)
        return sorted(os.path.relpath(os.path.join(d, n), top) for d, _, names in os.walk(top) for n in names)

    def __call__(self, args, timeout=3600):
        self.asked.append((args, timeout))
        for left in reversed(range(int(args[args.index("--retries") + 1]) if "--retries" in args else 3)):
            try:
                self.meanwhile(args)
                return self._does(*args)
            except RuntimeError:
                if not left:
                    raise

    def _does(self, what, *rest):
        rest = list(rest)
        plain, opts = [], {"--exclude": []}
        while rest:
            a = rest.pop(0)
            if a == "--exclude":
                opts[a].append(self._rule(rest.pop(0)))
            elif a in ("--backup-dir", "--files-from", "--retries"):
                opts[a] = rest.pop(0)
            elif a == "--format=sp":             # how big each is, too: a folder is as big as nothing
                opts["sizes"] = True
            elif a == "--update":
                opts[a] = True
            elif not a.startswith("--"):
                plain.append(a)
        return getattr(self, f"_{what}")(plain, opts) or ""

    @staticmethod
    def _rule(pattern):
        means = {"**": ".*", "*": "[^/]*", "?": "[^/]"}
        words = re.findall(r"\\.|\*\*|\*|\?|\[[^]]+\]|\{[^}]+\}|.", pattern.lstrip("/"))
        one = lambda w: (means.get(w) or re.escape(w[1:] if w[0] == "\\" else w)) if len(w) < 3 else w if w[0] == "[" else "(" + "|".join(map(re.escape, w[1:-1].split(","))) + ")"
        return re.compile(("^" if pattern.startswith("/") else "(^|/)") + "".join(map(one, words)) + "$")

    def _not_there(self):
        from onenas import offsite
        return offsite.NotThere("directory not found")

    def _sync(self, plain, opts, clears=True):
        src, dst, old = plain[0], self.path(plain[1]), self.path(opts["--backup-dir"])
        if not os.path.isdir(src):
            raise self._not_there()
        here = {os.path.relpath(os.path.join(d, n), src) for d, _, names in os.walk(src) for n in names if not os.path.islink(os.path.join(d, n))}
        wanted = lambda rel: not any(r.search(rel) for r in opts["--exclude"])
        read = lambda p: open(p, "rb").read()
        if "--update" in opts:
            here -= {rel for rel in here if os.path.isfile(os.path.join(dst, rel)) and os.path.getmtime(os.path.join(dst, rel)) > os.path.getmtime(os.path.join(src, rel)) + 1}
        for rel in filter(wanted, self.has(plain[1])):
            if read(os.path.join(src, rel)) != read(os.path.join(dst, rel)) if rel in here else clears:
                os.makedirs(os.path.dirname(os.path.join(old, rel)), exist_ok=True)
                os.replace(os.path.join(dst, rel), os.path.join(old, rel))
        for rel in filter(wanted, here):
            os.makedirs(os.path.dirname(os.path.join(dst, rel)), exist_ok=True)
            shutil.copyfile(os.path.join(src, rel), os.path.join(dst, rel))
            with suppress(OSError):              # it knows there when the file was saved (unless a test kept it from coming)
                os.utime(os.path.join(dst, rel), ns=(0, os.stat(os.path.join(src, rel)).st_mtime_ns))

    def _copy(self, plain, opts):
        if "--backup-dir" in opts:               # one of your folders
            return self._sync(plain, opts, clears=False)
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
        return self._lines(p, [n + ("/" if os.path.isdir(os.path.join(p, n)) else "") for n in sorted(os.listdir(p))], opts)

    @staticmethod
    def _lines(top, names, opts):
        size = lambda n: -1 if n.endswith("/") else os.path.getsize(os.path.join(top, n))
        return "".join((f"{size(n)};" if "sizes" in opts else "") + n + "\n" for n in names)

    def _lsjson(self, plain, opts):
        """One file, with the time it was saved as rclone writes it: to the billionth of a second, and with the place's time zone."""
        if not os.path.isfile(p := self.path(plain[0])):
            raise self._not_there()
        s, ns = divmod(os.stat(p).st_mtime_ns, 10 ** 9)
        at = datetime.fromtimestamp(s).astimezone().isoformat()
        return json.dumps([{"Path": os.path.basename(p), "Name": os.path.basename(p), "Size": os.path.getsize(p), "ModTime": f"{at[:19]}.{ns:09}{at[19:]}", "IsDir": False}])

    def _purge(self, plain, opts):
        shutil.rmtree(self.path(plain[0]))

    def _deletefile(self, plain, opts):
        if not os.path.isfile(p := self.path(plain[0])):
            raise self._not_there()
        os.unlink(p)


@pytest.fixture()
def there(tmp_path, monkeypatch):
    """Where copies go to: a folder, with a stand-in for rclone in front of it."""
    from onenas import offsite
    (tmp_path / "there").mkdir()
    stands_in = Rclone(tmp_path / "there")
    stands_in.real = offsite._rclone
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

    def clear():
        for d in mine:
            os.unlink(d) if os.path.islink(d) else shutil.rmtree(d, ignore_errors=True)
    clear()
    _file("X15/Docs/a.txt")
    c = client(addons=())
    assert c.put("/api/settings", json={"offsite_kind": "s3", "offsite_bucket": "b", "offsite_key_id": "a made-up key", "offsite_secret": "a made-up secret",
                                        "offsite_passphrase": "a long passphrase", "files_offsite": ["X15/Docs"]}).status_code == 200
    yield c
    clear()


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
class Volume:
    """X15Disk: a volume that's on the list (added in Drives & folders), with one film on it."""

    def __init__(self, monkeypatch, path="/volume2"):
        from onenas import config, db
        self.top, self.mounted, real = os.path.join(config.DATA_ROOT, "X15Disk"), True, os.path.ismount
        monkeypatch.setattr(os.path, "ismount", lambda p: self.mounted if str(p) == self.top else real(p))
        with db.connect() as c:
            db.set_state(c, "drives", json.dumps([{"path": path, "name": "X15Disk"}]))
        self.comes()

    def comes(self):
        shutil.rmtree(self.top, ignore_errors=True)
        _file("X15Disk/Film/a.mkv")
        _file("X15Disk/Photos/b.jpg")
        self.mounted = True

    def goes(self, *left):
        """It's unplugged. What's left is the main folder's own folder it was mounted on, and whatever is in that."""
        shutil.rmtree(self.top)
        os.makedirs(self.top)
        for rel in left:
            _file(f"X15Disk/{rel}", "put there meanwhile")
        self.mounted = False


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


def test_an_added_drive_that_isnt_there_keeps_its_copy_whatever_its_folder_holds(cl, there, monkeypatch):
    """Only a folder with nothing in it was taken for a drive that isn't there. A .DS_Store is enough to make it another, or a file
    sent to it meanwhile: the copy of everything on the drive then went to that night's deleted files, which go after 30 days."""
    from onenas import db
    disk = Volume(monkeypatch)
    _choose(cl, "X15/Docs", "X15Disk", "X15Disk/Photos")
    went, page = _night(cl)
    all_of_it = ["X15/Docs/a.txt", "X15Disk/Film/a.mkv", "X15Disk/Photos/b.jpg"]
    assert went and page["missing"] == [] and there.has() == all_of_it
    disk.goes(".DS_Store", "Photos/sent from a phone.jpg")
    went, page = _night(cl)
    assert there.has() == all_of_it and there.has("files:versions") == []
    assert went and page["missing"] == ["X15Disk", "X15Disk/Photos"] and page["status"]["message"].startswith("Copied 1 of 3 folders in ")
    # it's back: copied as before, and what was deleted on it goes with the night's deleted files
    disk.comes()
    os.unlink(f"{NAS}/X15Disk/Film/a.mkv")
    went, page = _night(cl)
    assert went and page["missing"] == [] and there.has() == [all_of_it[0], all_of_it[2]]
    assert [f.split("/", 1)[1] for f in there.has("files:versions")] == ["X15Disk/Film/a.mkv"]
    # taken off the list while it's still chosen here: until OneNAS has tidied up after it, its folder is there with nothing in it
    disk.goes()
    with db.connect() as c:
        db.set_state(c, "drives", "[]")
        db.set_state(c, "drives_removed", json.dumps(["X15Disk"]))
    went, page = _night(cl)
    assert went and page["missing"] == ["X15Disk", "X15Disk/Photos"] and there.has() == [all_of_it[0], all_of_it[2]]


@pytest.mark.parametrize("left", [(".DS_Store",), ()])
def test_a_drive_thats_taken_off_the_list_keeps_its_copy(cl, there, monkeypatch, left):
    """It broke, say. Once OneNAS has started again without it, the folder it was mounted on goes, if it's empty: with a .DS_Store in it,
    it stays, and a phone that goes on sending its photos there makes it again. It's a folder like any other then, and the next copy
    cleared out all of the drive's for what's in there. 30 days later nothing was left of it."""
    from onenas import db, storage
    disk = Volume(monkeypatch)
    _file("X15Disk/Photos/c.jpg")
    os.symlink("../X15Disk/Photos", f"{NAS}/X15/Pictures")
    chosen = ["X15/Docs", "X15Disk", "X15/Pictures"]
    _choose(cl, *chosen)
    assert _night(cl)[0]
    all_of_it = there.has()
    assert len(all_of_it) == 6 and there.has("files:versions") == []

    def starts_again():
        with db.connect() as c:
            storage.tidy_removed(c)
            assert storage.removed(c) == []
    disk.goes(*left)
    assert cl.post("/api/storage/drives", json={"drives": []}).status_code == 200
    starts_again()
    assert os.path.isdir(disk.top) == bool(left)
    went, page = _night(cl)
    assert went and page["missing"] == (chosen[2:] if left else chosen[1:]) and set(all_of_it) <= set(there.has()) and there.has("files:versions") == []
    # what comes into a folder of that name goes there too, and what it takes the place of there is kept, as ever
    starts_again()
    new = ["X15/Pictures/sent from a phone.jpg", "X15Disk/Photos/sent from a phone.jpg"]
    for rel in ("b.jpg", "sent from a phone.jpg"):
        _file(f"X15Disk/Photos/{rel}", "another one")
    for _ in range(2):
        went, page = _night(cl)
        assert went and page["missing"] == [] and page["status"]["message"].startswith("Copied 3 folders in ") and page["status"]["check"]["ok"], page
        assert there.has() == sorted([*all_of_it, *new, *(f"X15Disk/{n}" for n in left)])
        assert [f.split("/", 1)[1] for f in there.has("files:versions")] == ["X15/Pictures/b.jpg", "X15Disk/Photos/b.jpg"]
    # the same with a link by that name, to where its files were moved
    os.rename(disk.top, f"{NAS}/X15/Docs/from the drive")
    os.symlink("X15/Docs/from the drive", disk.top)
    _choose(cl, "X15Disk")
    os.unlink(f"{NAS}/X15Disk/Photos/b.jpg")
    before = there.has()
    assert _night(cl)[0] and there.has() == before
    # the drive is mended, and on the list again: its copy is as the drive is
    _choose(cl, *chosen)
    shutil.rmtree(f"{NAS}/X15/Docs/from the drive")
    os.unlink(disk.top)
    disk.comes()
    _file("X15Disk/Photos/c.jpg")
    with db.connect() as c:
        db.set_state(c, "drives", json.dumps([{"path": "/volume2", "name": "X15Disk"}]))
    starts_again()
    # (once the owner says that what isn't on it may go: a phone sent something to its folder meanwhile, and that's nowhere else)
    assert _night(cl)[1]["other_disk"] == ["X15Disk"] and set(all_of_it) | set(new) <= set(there.has())
    assert cl.post("/api/offsite/files/follow", json={"volumes": ["X15Disk"]}).status_code == 200
    assert _night(cl)[0] and there.has() == all_of_it


@pytest.mark.parametrize("system, own", [("179:1 / /", "/volume2"),                                   # most NASes: the system on a disk of its own
                                         ("8:1 / /", "/volume2"),                                     # everything on one disk, the main folder too
                                         ("179:1 /@ /", "/@/volume2"),                                # a system on a part of a btrfs disk
                                         ("179:1 / /\n23 22 0:77 / /mnt/disks", "/stick")])           # Unraid has something of its own under its sticks
def test_a_drive_that_wasnt_there_when_onenas_started_keeps_its_copy(cl, there, monkeypatch, tmp_path, system, own):
    """Docker mounts what's at the drive's path when OneNAS starts: with the drive out, the NAS's own folder there. That one is a mount
    as well, and with a photo that a phone sent to it meanwhile it went for the drive: all of its copy was cleared out for that photo,
    and the next scan forgot the drive's files."""
    from onenas import config, db, scanner, storage
    path, one_disk = "/mnt/disks/stick" if own == "/stick" else "/volume2", system.startswith("8:1 ")
    disk, state = Volume(monkeypatch, path), tmp_path / "state" / "storage"
    (state / "checked").write_text("2026-12-24T09:00:00Z")
    monkeypatch.setattr(storage, "MOUNTS", str(tmp_path / "mountinfo"))
    _choose(cl, "X15/Docs", "X15Disk", "X15Disk/Photos")

    def mounted(on_the_nas, here):
        """What's mounted on the NAS, as the health service notes it every five minutes, and in OneNAS's container since it started."""
        (state / "mountinfo").write_text(f"22 1 {system} rw - ext4 /dev/mmcblk0p1 rw\n30 22 8:1 / /volume1 rw - ext4 /dev/sda1 rw\n" + (f"40 22 8:17 / {path} rw - ext4 /dev/sdb1 rw\n" if on_the_nas else ""))
        (tmp_path / "mountinfo").write_text(f"600 500 0:50 / / rw - overlay overlay rw\n700 600 8:1 /nas {os.path.realpath(config.DATA_ROOT)} rw - ext4 /dev/sda1 rw\n"
                                            f"701 700 {here} {os.path.realpath(config.DATA_ROOT)}/X15Disk rw - ext4 /dev/x rw\n")
    all_of_it = ["X15/Docs/a.txt", "X15Disk/Film/a.mkv", "X15Disk/Photos/b.jpg"]

    def stays(missing):
        """The night's copy and a scan: what's off-site and what OneNAS knows of is all of it, whether the drive is there or not."""
        went, page = _night(cl)
        assert there.has() == all_of_it and there.has("files:versions") == [] and went and page["missing"] == missing, page
        with db.connect() as c:
            scanner.scan(c)
            assert storage.offline(c) == missing[:1]
            assert [r["path"] for r in c.execute("SELECT path FROM items WHERE path LIKE 'X15%%' ORDER BY path")] == all_of_it
    mounted(True, "8:17 /")
    stays([])
    disk.goes("Photos/sent from a phone.jpg")
    disk.mounted = not one_disk                  # what os.path.ismount() says of it: it goes by whether it's another disk than the main folder's
    mounted(False, f"179:1 {own}")
    stays(["X15Disk", "X15Disk/Photos"])
    mounted(True, f"179:1 {own}")                # plugged in again: OneNAS still has the NAS's own folder, until it's started again
    stays(["X15Disk", "X15Disk/Photos"])
    disk.comes()
    mounted(True, "8:17 /")
    stays([])


def test_a_volume_that_goes_by_its_own_paths_name_is_there(cl, monkeypatch, tmp_path):
    """/home is often a part of a btrfs disk that's called "home": what's mounted is /home of that disk then, and the NAS's own folder
    would be /home as well. It's the volume when the NAS says that this is what it has there."""
    from onenas import config, db, storage
    Volume(monkeypatch, "/home")
    monkeypatch.setattr(storage, "MOUNTS", str(tmp_path / "mountinfo"))
    (tmp_path / "mountinfo").write_text(f"701 700 0:35 /home {os.path.realpath(config.DATA_ROOT)}/X15Disk rw - btrfs /dev/sda3 rw\n")
    with db.connect() as c:
        for system in ("179:1 / / rw - ext4 /dev/mmcblk0p1", "0:35 /root / rw - btrfs /dev/sda3"):        # on a disk of its own, or on another part of that one
            for home, away in (("40 22 0:35 /home /home rw - btrfs /dev/sda3 rw\n", []), ("", ["X15Disk"] if system.startswith("179") else [])):
                (tmp_path / "state" / "storage" / "mountinfo").write_text(f"22 1 {system} rw\n{home}30 22 8:1 / /volume1 rw - ext4 /dev/sdb1 rw\n")
                assert storage.offline(c) == away, (system, home)


def test_a_stick_that_goes_while_its_copied_keeps_its_copy(cl, there, monkeypatch):
    """rclone deletes nothing there after an error, but then it began again by itself. A stick formatted as FAT that's pulled out reads
    as an empty folder, without an error: the second try cleared out its copy, and the page said that it was copied."""
    disk, tries = Volume(monkeypatch), []
    _choose(cl, "X15Disk", "X15/Docs")
    assert _night(cl)[0]
    all_of_it = there.has()

    def pulled_out(args):
        if args[0] == "sync" and args[2] == "files:current/X15Disk":
            tries.append(args)
            if len(tries) == 1:
                disk.goes()
                raise RuntimeError("read /data/X15Disk/Film/a.mkv: input/output error")
    there.meanwhile = pulled_out
    _file("X15/Docs/new.txt")
    went, page = _night(cl)
    assert there.has() == sorted([*all_of_it, "X15/Docs/new.txt"]) and there.has("files:versions") == []
    assert went and page["missing"] == ["X15Disk"] and page["status"]["message"].startswith("Copied 1 of 2 folders in ")
    # something that couldn't be read for a moment is still tried again, three times in all
    disk.comes()
    fails = [2]

    def for_a_moment(args):
        if args[0] == "sync" and fails[0]:
            fails[0] -= 1
            raise RuntimeError("can't copy - source file is being updated")
    there.meanwhile = for_a_moment
    assert _night(cl)[0] and fails == [0]
    fails[0] = 3
    went, page = _night(cl)
    assert went is False and fails == [0] and page["status"]["message"] == "Copied 1 of 2 folders. X15Disk wasn't copied: can't copy - source file is being updated"


def test_one_try_at_a_time_is_what_rclone_is_asked_for(cl, there, monkeypatch):
    """The test above goes by --retries: so it has to be in the command that's run, once, and three tries stay the rule for all else."""
    from onenas import offsite
    ran = []
    monkeypatch.setattr(offsite, "_env", dict)
    monkeypatch.setattr(offsite, "subprocess", SimpleNamespace(TimeoutExpired=subprocess.TimeoutExpired, run=lambda cmd, **kw: ran.append(cmd) or SimpleNamespace(returncode=0, stdout="", stderr="")))
    assert _night(cl)[0]
    for args, timeout in there.asked:
        there.real(args, timeout)
    tries = {cmd[1]: [cmd[i + 1] for i, a in enumerate(cmd) if a == "--retries"] for cmd in ran}
    assert tries == {"sync": ["1"], "lsf": ["3"], "hashsum": ["3"]}


# ---------------------------------------------------------------- what's left out
def test_a_folder_of_ones_own_with_the_trashs_name_is_copied_too(cl, there, monkeypatch):
    """The Trash is _to_delete at the top, and no chosen folder has that one inside it. What was left out was every folder called
    that, at any depth, without a word; and the files that are read back after the copy could be from one, and it "failed" then."""
    from onenas import offsite_files
    monkeypatch.setattr(offsite_files, "CHECK_FILES", 20)            # all of them, so it doesn't hang on which are picked
    _file("X15/Docs/_to_delete/b.txt")
    _file("X15/Docs/2019/_to_delete/more/c.txt")
    went, page = _night(cl)
    assert there.has() == ["X15/Docs/2019/_to_delete/more/c.txt", "X15/Docs/_to_delete/b.txt", "X15/Docs/a.txt"]
    assert went and page["status"]["check"] == {"ok": True, "checked": 3, "bad": []}
    # OneNAS's own working folders still stay here, and so does a link: rclone doesn't follow it, so there's nothing to read back
    _file("X15/Docs/.onenas-versions/d.txt")
    os.symlink(f"{NAS}/X15/Docs/a.txt", f"{NAS}/X15/Docs/link.txt")
    went, page = _night(cl)
    assert len(there.has()) == 3 and went and page["status"]["check"] == {"ok": True, "checked": 3, "bad": []}


# ---------------------------------------------------------------- the nights kept there
def test_an_old_night_the_storage_wont_delete_doesnt_make_the_copy_fail(cl, there):
    """With a key that isn't allowed to delete, a copy that went well "failed", and wasn't marked as done: it was made again every
    quarter of an hour until seven in the morning, every night. Old backups it won't delete were passed over already."""
    from onenas import db, offsite

    def done():
        with db.connect() as c:
            return db.get_state(c, "files_offsite_day") == date.today().isoformat()
    for night in ("2020-01-01", "2020-01-02", "2020-01-03"):
        os.makedirs(there.path(f"files:versions/{night}/X15"))
    refused = []

    def refuses(args):
        if args == ["purge", "files:versions/2020-01-02"]:
            refused.append(args)
            raise RuntimeError("Failed to purge: AccessDenied: this key can't delete")
    there.meanwhile = refuses
    went, page = _night(cl)
    assert refused and went and page["status"]["state"] == "done" and page["status"]["versions_removed"] == 2 and done()
    assert os.listdir(there.path("files:versions")) == ["2020-01-02"]
    # one that isn't heard of again isn't one that said no
    with db.connect() as c:
        db.set_state(c, "files_offsite_day", None)

    def silent(args):
        if args[0] == "purge":
            raise offsite.Slow("It took longer than 1 hour, so OneNAS stopped it")
    there.meanwhile = silent
    went, page = _night(cl)
    assert went is False and page["status"]["message"] == "It took longer than 1 hour, so OneNAS stopped it" and not done()


# ---------------------------------------------------------------- how long it may take
def test_a_backup_gets_a_day_to_be_sent(cl, there, monkeypatch):
    """One that takes more than six hours on a slow line (at 1 Mbit/s that's 2.7 GB) was stopped then, and a quarter of an hour later
    sent again from its first byte: it never got there. A day is what each of your folders gets. What only asks something of the
    storage, or deletes one file there, keeps its minutes."""
    from onenas import config, db, offsite
    monkeypatch.setattr(config, "OFFSITE_KEEP", 1)
    with open(there.path("safe:onenas-2026-12-18_0300.dump"), "w") as f:
        f.write("PGDMP of two days before")
    with db.connect() as c:
        assert offsite.send(c) is True
    assert os.listdir(there.path("safe:")) == [DUMP]
    assert {args[0]: timeout for args, timeout in there.asked} == {"copy": 24 * 3600, "lsf": 600, "deletefile": 300}


# ---------------------------------------------------------------- the database, while a copy goes on for hours
def _until(is_so, seconds=5):
    """Waits for what a thread of OneNAS's does. Gives back the last answer, so a test can assert it."""
    for _ in range(seconds * 50):
        if got := is_so():
            return got
        time.sleep(0.02)
    return is_so()


def _kept():
    """How many of the pages' database connections somebody has borrowed and doesn't give back within a second."""
    from onenas import db

    def out():
        s = db._pool.get_stats()
        return s["pool_size"] - s["pool_available"]
    return 0 if _until(lambda: not out(), seconds=1) else out()


def _states(cl):
    return [(cl.get(u).json()["status"] or {}).get("state") for u in ("/api/offsite", "/api/offsite/files")]


def test_a_copy_doesnt_keep_a_database_connection(cl, there, monkeypatch):
    """There are 16 for all the pages together, and a copy takes hours: the one of the backup and the one of the folders each kept one."""
    from onenas import config, db, notify, offsite, offsite_files
    kept = {}
    there.meanwhile = lambda args: kept.setdefault(args[0], []).append(_kept())
    assert cl.post("/api/offsite/send").json() == cl.post("/api/offsite/files/run").json() == {"ok": True}
    assert _until(lambda: _states(cl) == ["done", "done"])
    assert {what: set(n) for what, n in kept.items()} == {"copy": {0}, "sync": {0}, "lsf": {0}, "hashsum": {0}}
    # the nightly one, in the loop that looks for something to send
    loops, naps = [], []

    class Night(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz).replace(hour=3)

    def sleep(seconds):                         # the loop's first nap ends at once, and its second ends the loop
        naps.append(seconds)
        if len(naps) > 1:
            raise SystemExit
    kept.clear()
    with db.connect() as c:
        db.set_state(c, "offsite_last", None)
        db.set_state(c, "files_offsite_day", None)
    monkeypatch.setattr(offsite, "threading", SimpleNamespace(Thread=lambda target, **kw: SimpleNamespace(start=lambda: loops.append(target))))
    monkeypatch.setattr(offsite, "time", SimpleNamespace(sleep=sleep, time=time.time))
    monkeypatch.setattr(offsite_files, "datetime", Night)
    offsite.start()
    with pytest.raises(SystemExit):
        loops[0]()
    assert _states(cl) == ["done", "done"] and {what: set(n) for what, n in kept.items()} == {"copy": {0}, "sync": {0}, "lsf": {0}, "hashsum": {0}}
    # nor does the alert about one that failed, which can take a minute to go out
    told = []
    monkeypatch.setattr(config, "NOTIFY_EVENTS", ["backup"])
    monkeypatch.setattr(notify, "enabled", lambda: True)
    monkeypatch.setattr(notify, "send", lambda title, *a: told.append((title, _kept())))

    def fails(args):
        raise RuntimeError("the storage is full")
    there.meanwhile = fails
    assert offsite.send(None, force=True) is False and offsite_files.run(None, force=True) is False
    assert told == [("Off-site backup failed", 0), ("Off-site copy problem", 0)]
    assert offsite.send(None, force=True) is False and offsite_files.run(None, force=True) is False and len(told) == 2      # once a day


def test_a_copy_outlives_a_restart_of_the_database(cl, there):
    """The connection it had kept was gone by the end, and its last word with it: a copy that went well was then "cut short when
    OneNAS restarted", and a backup that had arrived was sent again."""
    import psycopg
    from onenas import config, db
    answered, cut = threading.Event(), []

    def restarts(args):
        if args[0] in ("copy", "sync"):
            answered.wait(5)                     # nobody else is asking anything of it: that isn't what this is about
            with psycopg.connect(config.DATABASE_URL, autocommit=True) as c:
                cut.append(c.execute("""SELECT count(pg_terminate_backend(pid, 5000)) FROM pg_stat_activity
                                        WHERE datname = current_database() AND pid <> pg_backend_pid()""").fetchone()[0])
    there.meanwhile = restarts
    for n, url in enumerate(("/api/offsite/send", "/api/offsite/files/run")):
        answered.clear()
        assert cl.post(url).json() == {"ok": True}
        answered.set()
        assert _until(lambda: len(cut) > n) and cut[n] and _until(lambda: _states(cl)[n] == "done"), _states(cl)
    with db.connect() as c:
        assert db.get_state(c, "offsite_last") == DUMP and db.get_state(c, "files_offsite_day") == date.today().isoformat()


# ---------------------------------------------------------------- a folder that's chosen by a link to it
def test_a_folder_chosen_by_a_link_is_there_by_that_name(cl, there):
    """It was copied under the name of the folder that the link points to: so the page said that it's not on the NAS, and there was
    nothing of it to put back. The same went for a name typed another way than the NAS writes it."""
    from onenas import config
    _file("X15/2026/Taxes/return.pdf")
    os.symlink("2026/Taxes", f"{NAS}/X15/Taxes this year")
    os.symlink("/etc", f"{NAS}/X15/elsewhere")
    chosen = ["X15/Taxes this year", "./X15//Docs", "X15/elsewhere"]
    _choose(cl, *chosen)
    went, page = _night(cl)
    assert there.has() == ["X15/Docs/a.txt", "X15/Taxes this year/return.pdf"]
    # what rclone is given to copy is the folder itself, as it was: whether it would follow a link there needn't matter
    assert [os.path.relpath(args[1], config.DATA_ROOT) for args, _ in there.asked if args[0] == "sync"] == ["X15/2026/Taxes", "X15/Docs"]
    assert page["folders"] == chosen and page["missing"] == ["X15/elsewhere"]          # that one leads out of your folders: never copied
    st = page["status"]
    assert went and st["message"].startswith("Copied 2 of 3 folders in ") and st["folders"] == chosen[:2] and st["check"] == {"ok": True, "checked": 2, "bad": []}

    def put_back(folder, night="current"):
        r = cl.post("/api/offsite/files/restore", json={"folder": folder, "night": night})
        assert r.status_code == 200, r.text
        assert _until(lambda: not cl.get("/api/offsite/files").json()["putting_back"])
        went = cl.get("/api/offsite/files").json()["status"]["restored"]
        assert went["ok"] and (went["folder"], went["to"]) == (folder, r.json()["to"]), went
        return sorted(os.listdir(f"{NAS}/{went['to']}"))
    assert put_back(chosen[0]) == ["return.pdf"] and put_back(chosen[1]) == ["a.txt"]
    # and the night it was deleted on: what's in the folder is what counts, by whichever name
    os.unlink(f"{NAS}/X15/2026/Taxes/return.pdf")
    _file("X15/2026/Taxes/letter.pdf")
    assert _night(cl)[0] and there.has("files:current/X15/Taxes this year") == ["letter.pdf"]
    assert put_back(chosen[0], date.today().isoformat()) == ["return.pdf"]


@pytest.mark.parametrize("name", ["2019", "2019 [old] {a,b}*"])
def test_a_link_in_a_chosen_folder_that_is_chosen_too_keeps_its_copy(cl, there, name):
    """rclone skips links, so somebody chooses the one in Photos as well: both copies go to the same place there then. Photos' own
    would have cleared the other out every night, for it to be sent all over again, or not at all."""
    _file("X15Disk/Trips/b.jpg")
    os.symlink("../X15Disk/Trips", f"{NAS}/X15/{name}")
    all_of_it = [f"X15/{name}/b.jpg", "X15/Docs/a.txt"]
    kept = f"files:versions/{date.today().isoformat()}"
    for chosen in (["X15", f"X15/{name}"], [f"X15/{name}", "X15"]):
        _choose(cl, *chosen)
        for _ in range(2):
            went, page = _night(cl)
            assert went and page["missing"] == [] and page["status"]["message"].startswith("Copied 2 folders in "), page
            assert there.has() == sorted(all_of_it) and there.has(kept) == []
    # what it leads to isn't there, a drive that's out: its copy stays
    os.rename(f"{NAS}/X15Disk", f"{NAS}/X15/Docs/out")
    went, page = _night(cl)
    assert went and page["missing"] == [f"X15/{name}"] and there.has() == sorted([*all_of_it, "X15/Docs/out/Trips/b.jpg"]) and there.has(kept) == []
    # the link was taken away: that's a change to the folder it was in, like any other
    os.unlink(f"{NAS}/X15/{name}")
    assert _night(cl)[0] and there.has() == ["X15/Docs/a.txt", "X15/Docs/out/Trips/b.jpg"] and there.has(kept) == [f"X15/{name}/b.jpg"]


# ---------------------------------------------------------------- on hold
def test_a_hold_that_comes_during_the_copy_stops_it(cl, there, monkeypatch):
    """Many files changed at once, as when ransomware is at it, while the first folder was on its way: the ones after it went all the
    same, over the good copies there, and what those replaced there is only kept for 30 days."""
    from onenas import changes, db, offsite_files
    _choose(cl, "X15/Docs", "X15/Photos")
    _file("X15/Photos/b.jpg")
    assert _night(cl)[0]
    night, old = there.path("files:current/X15"), there.path("files:versions/2020-01-01")
    reads = lambda: [open(f"{night}/{rel}").read() for rel in ("Docs/a.txt", "Photos/b.jpg")]
    came = []

    def goes(wrong, says):
        """The night's copy after every file was changed, with a hold that comes while the first folder is copied."""
        for rel in ("X15/Docs/a.txt", "X15/Photos/b.jpg"):
            _file(rel, says)
        os.makedirs(old, exist_ok=True)
        came.clear()
        with db.connect() as c:
            changes.release(c)
            db.set_state(c, "files_offsite_day", None)

        def comes(args):
            if args[0] == "sync" and not came:
                came.append(args)
                with db.connect() as c:
                    changes.hold(c, "300 files changed or disappeared in the last hour (0 gone).")
                if wrong:
                    raise RuntimeError(wrong)
        there.meanwhile = comes
        went, page = _night(cl)
        return went, page["status"]

    def waits(went, st):
        """The page says so, and it's made again once the hold is lifted."""
        with db.connect() as c:
            day = db.get_state(c, "files_offsite_day")
        return came and went is None and (st["state"], st["message"]) == ("held", said) and day is None and os.path.isdir(old) and not offsite_files._lock.locked()
    said = "On hold: a lot of files changed at once. Say it's fine on What changed, and it carries on."
    went, st = goes("", "scrambled")
    assert reads() == ["scrambled", "as it was"]
    assert waits(went, st) and st["folders"] == ["X15/Docs", "X15/Photos"], st
    # a file that's being changed can't be copied: the folder isn't tried again either then
    went, st = goes("can't copy - source file is being updated", "scrambled again")
    assert reads() == ["scrambled", "as it was"] and waits(went, st), st
    # with the only folder, or the last one, copied by then, the old nights still wait
    _choose(cl, "X15/Docs")
    went, st = goes("", "scrambled once more")
    assert reads() == ["scrambled once more", "as it was"] and waits(went, st), st
    # one that's lifted as soon as it was seen: a folder was left out for it, so this isn't the night's copy either
    _choose(cl, "X15/Docs", "X15/Photos")
    held = changes.held
    with monkeypatch.context() as m:
        m.setattr(changes, "held", lambda c: (h := held(c)) and (changes.release(c), h)[1])
        went, st = goes("", "scrambled once more")
    said = "On hold no longer: it goes on at night, or when you press Copy now."
    assert reads() == ["scrambled once more", "as it was"] and waits(went, st), st
    # they were yours after all
    there.meanwhile = lambda args: None
    with db.connect() as c:
        changes.release(c)
    went, page = _night(cl)
    assert went and page["status"]["state"] == "done" and reads() == ["scrambled once more"] * 2 and not os.path.isdir(old)


# ---------------------------------------------------------------- what's said of it elsewhere
def test_tasks_and_the_weekly_mail_tell_how_the_copy_of_your_folders_went_too(cl):
    """Both went by the backup's alone: with that one there, a copy of your folders that failed every night was "done"."""
    from onenas import changes, db, notify, offsite, offsite_files
    row = lambda: next((t["state"], t["why"]) for t in cl.get("/api/tasks").json()["tasks"] if t["key"] == "offsite")
    cant, sent = "Couldn't reach the storage (no such host)", f"Sent {DUMP} in 5 s"

    def went(backup, files):
        """How the last two went. Gives back the row on Tasks, and what the mail says of them."""
        with db.connect() as c:
            offsite._status(c, state=backup, message=sent if backup == "done" else "The storage is full")
            offsite_files._status(c, state=files, message=cant if files == "failed" else "Copied 1 folder in 2 s", folders=["X15/Docs"])
            return row(), [line for line in notify.weekly_text(c).splitlines() if "ff-site" in line]
    assert went("done", "failed") == (("failed", f"Your chosen folders: {cant}"), [f"Off-site: {sent} (done).", f"Your chosen folders off-site: {cant} (failed)."])
    assert went("failed", "done") == (("failed", "The storage is full"), ["Off-site: The storage is full (failed).", "Your chosen folders off-site: Copied 1 folder in 2 s (done)."])
    assert went("failed", "failed")[0] == ("failed", f"The storage is full · Your chosen folders: {cant}")
    assert went("done", "done")[0] == ("idle", "")
    # on hold it waits, as before; and so the mail says, as long as it's so
    with db.connect() as c:
        changes.hold(c, "300 files changed or disappeared in the last hour (0 gone).")
        assert offsite_files._held(c)
        assert row()[0] == "paused" and "Your chosen folders off-site: On hold: a lot of files changed at once." in notify.weekly_text(c)
        changes.release(c)
        assert row() == ("idle", "") and "Your chosen folders off-site: On hold no longer: " in notify.weekly_text(c)
    # none are chosen any more: how the last copy went is nobody's business then
    went("done", "failed")
    _choose(cl)
    assert went("done", "failed") == (("idle", ""), [f"Off-site: {sent} (done)."])
