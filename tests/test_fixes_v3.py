"""The volumes OneNAS indexes besides its main folder (storage.py, the updater's part of it) and the cloud
drives it copies onto the NAS (cloud.py)."""
import json
import os
import threading
import time

import pytest

from conftest import ROOT, client, reset_db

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


@pytest.fixture()
def updater(nas, tmp_path):
    """updater.sh, run once over this NAS's state folder with a pretend Docker (and a socket, so it thinks it has
    one). `says`: what Docker complains about when it's to start OneNAS again; nothing, and it does. `about`: only with
    this among the volumes. Gives the names of what was in the state folder at that moment."""
    import socket
    import subprocess
    (tmp_path / "bin").mkdir()
    (tmp_path / "app").mkdir()
    docker = tmp_path / "bin" / "docker"
    docker.write_text("""#!/bin/sh
case "$*" in *" up "*)
  ls "$ST" > "$HOME/meanwhile"; tr -d "\\n" < "$ST/drives.compose.yml" >> "$HOME/started"; echo >> "$HOME/started"
  if [ -n "$SAYS" ] && grep -q "$ABOUT" "$ST/drives.compose.yml"; then printf "%s\\n" "$SAYS" >&2; exit 1; fi ;;
esac
""")
    docker.chmod(0o755)
    s = socket.socket(socket.AF_UNIX)
    s.bind(str(tmp_path / "sock"))

    def run(says="", about=""):
        subprocess.run(["sh", os.path.join(ROOT, "updater", "updater.sh")], check=True, timeout=60,
                       env={**os.environ, "PATH": f"{tmp_path}/bin:{os.environ['PATH']}", "APP": str(tmp_path / "app"), "ST": _state(""), "HOME": str(tmp_path),
                            "ONCE": "1", "DOCKER_SOCK": str(tmp_path / "sock"), "REFRESH_HOUR": "none", "SAYS": says, "ABOUT": about})
        return (tmp_path / "meanwhile").read_text().split()
    yield run
    s.close()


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
    dead, real = {os.path.join(config.DATA_ROOT, n) for n in ("T7", "New")}, os.makedirs

    def makedirs(path, *a, **k):
        if path in dead:
            raise FileExistsError(17, "File exists", path)       # there, but it can't be looked at: not a folder, says makedirs
        return real(path, *a, **k)
    monkeypatch.setattr(os, "makedirs", makedirs)
    assert _choose(nas, (T7, "T7"), ("/mnt/@usb/sde1", "Films")).status_code == 200
    assert _on_the_list(nas) == [(T7, "T7"), ("/mnt/@usb/sde1", "Films")]
    # plugged in again, the NAS has it back, and OneNAS only once it has restarted: any new choice makes it do that
    _mounted(T7, "/mnt/@usb/sde1", "/mnt/@usb/sdf1")
    assert _choose(nas, (T7, "T7"), ("/mnt/@usb/sde1", "Films"), ("/mnt/@usb/sdf1", "Music")).status_code == 200
    assert _on_the_list(nas) == [(T7, "T7"), ("/mnt/@usb/sde1", "Films"), ("/mnt/@usb/sdf1", "Music")]
    # another drive can have its place too, but one that's new to the list needs a folder that's there
    assert _choose(nas, ("/mnt/@usb/sde1", "T7")).status_code == 200
    with pytest.raises(FileExistsError):
        _choose(nas, ("/mnt/@usb/sde1", "T7"), ("/mnt/@usb/sdf1", "New"))
    assert _on_the_list(nas) == [("/mnt/@usb/sde1", "T7")]


def test_more_volumes_than_onenas_takes_are_refused_not_cut_off(nas):
    many = [f"/mnt/more/v{n:02}" for n in range(18)]
    _mounted(*many)
    had = [(p, p[-3:]) for p in many[1:17]]                             # v01 to v16: as many as it takes
    assert _choose(nas, *had).status_code == 200
    _index("v16/a.jpg", tags=["holiday"])
    # one more, which comes first in the list: the last one used to drop off the end, and its files with it
    r = _choose(nas, (many[0], "v00"), *had)
    assert r.status_code == 400
    assert r.json()["detail"] == "OneNAS indexes up to 16 volumes besides the main folder. Untick 1 volume."
    assert _choose(nas, *[(p, p[-3:]) for p in many]).json()["detail"].endswith("Untick 2 volumes.")
    from onenas import config
    assert _on_the_list(nas) == had and _indexed() == {"v16/a.jpg": ["holiday"]}
    assert not os.path.exists(os.path.join(config.DATA_ROOT, "v00"))


def test_a_list_that_isnt_one_changes_nothing(nas):
    _mounted(T7)
    assert _choose(nas, (T7, "T7")).status_code == 200
    _index("T7/a.jpg")
    for body in ({}, {"drives": None}, {"drives": T7}, {"drives": {"path": T7, "name": "T7"}}, {"drives": [T7]}, {"drives": [None]}):
        r = nas.post("/api/storage/drives", json=body)
        assert r.status_code == 400, (body, r.status_code, r.text)
    assert _on_the_list(nas) == [(T7, "T7")] and list(_indexed()) == ["T7/a.jpg"]
    assert nas.post("/api/storage/drives", json={"drives": []}).status_code == 200          # an empty one is a choice
    assert _on_the_list(nas) == []


def _mounts():
    """What the updater has Docker mount in OneNAS's containers."""
    with open(_state("drives.compose.yml")) as f:
        return [v["source"] for v in json.load(f)["services"]["web"]["volumes"]]


def test_a_volume_the_updater_wont_mount_is_refused_with_the_reason(nas, updater):
    from onenas import db, storage
    odd, plain = "/mnt/usb/Photos (2024)", "/mnt/usb/My films"
    _mounted(odd, plain)
    assert {odd, plain} <= {v["path"] for v in nas.get("/api/storage").json()["volumes"]}
    r = _choose(nas, (odd, "Photos 2024"))
    assert r.status_code == 400 and r.json()["detail"].startswith(f"OneNAS can't mount {odd}: its path has characters other than"), r.text
    assert _on_the_list(nas) == [] and not os.path.exists(_state("drives.json"))
    assert _choose(nas, (plain, "Films")).status_code == 200                                # a space is nothing special
    updater()
    assert _mounts() == [plain]
    # one that's on the list from before OneNAS refused them: the updater leaves it out, and the page says why it isn't there
    both = [{"path": odd, "name": "Photos 2024"}, {"path": plain, "name": "Films"}]
    with db.connect() as c:
        db.set_state(c, "drives", json.dumps(both))
    storage.request_apply(both)
    updater()
    assert _mounts() == [plain]
    st = nas.get("/api/storage").json()
    how = {v["path"]: v["how"] for v in st["volumes"]}
    assert st["pending"] is False and "OneNAS can't mount it: its path has characters other than" in how[odd]
    assert how[plain] == "Indexed as the folder “Films”"
    # unplugged as well, it can't be kept on the list, but it can be taken off
    _mounted(plain)
    assert _choose(nas, (odd, "Photos 2024"), (plain, "Films")).json()["detail"].startswith(f"OneNAS can't mount {odd}: ")
    assert _choose(nas, (plain, "Films")).status_code == 200


def test_the_nas_and_the_updater_agree_on_what_can_be_mounted(nas, updater):
    from onenas import storage
    paths = [f"/mnt/a{chr(c)}b" for c in range(32, 127)] + ["/mnt/é", "/mnt/Müller", "/mnt/写真", "/mnt/a\u00a0b", "/mnt/a\tb", "/a", "/", "mnt/a"]
    storage.request_apply([{"path": p, "name": f"n{i}"} for i, p in enumerate(paths)])
    updater()
    assert _mounts() == [p for p in paths if storage.MOUNTABLE.fullmatch(p)]
    assert "/mnt/a b" in _mounts() and "/mnt/a(b" not in _mounts() and "/mnt/a$b" not in _mounts()


def test_why_a_choice_of_drives_couldnt_be_applied_is_told(nas, updater):
    def now():
        st = nas.get("/api/storage").json()
        return st["pending"], st["error"]
    _mounted(T7)
    assert _choose(nas, (T7, "T7")).status_code == 200
    assert now() == (True, None)                                        # asked for, and not tried yet
    refused = "Error response from daemon: error while creating mount source path '/mnt/@usb/sdc1': mkdir /mnt/@usb: read-only file system"
    updater(says=refused)
    assert now() == (True, refused)
    # tried again: the reason is the last try's, so it's not shown for this one, before or while the updater is at it
    assert _choose(nas, (T7, "T7")).status_code == 200
    assert now() == (True, None)
    assert "drives-error" not in updater()
    assert now() == (False, None)
    # one that fails while another choice waits its turn has nothing to say about that one
    assert _choose(nas).status_code == 200
    with open(_state("drives-error"), "w") as f:
        f.write(refused)
    assert now() == (True, None)
    updater(says="Something else")
    assert now() == (True, "Something else")                            # and not the words of the time before, still in its log


def test_onenas_goes_back_to_the_volumes_it_had_when_docker_refuses_a_choice(nas, updater, tmp_path):
    """Its old containers are gone by the time Docker tries to start the new ones: there'd be no page to say why."""
    films = "/mnt/@usb/sde1"
    refused = f"Error response from daemon: error while creating mount source path '{films}': mkdir {films}: file exists"

    def started():
        """The volumes Docker was to start OneNAS with, each time since the last look."""
        tries = [json.loads(x)["services"] for x in (tmp_path / "started").read_text().splitlines()]
        (tmp_path / "started").unlink()
        return [[v["source"] for v in t["web"]["volumes"]] if t else [] for t in tries]

    def now():
        st = nas.get("/api/storage").json()
        return st["pending"], st["error"]
    _mounted(T7, films)
    assert _choose(nas, (T7, "T7")).status_code == 200
    updater(refused, about=T7)
    assert started() == [[T7], []] and now() == (True, refused)         # it had none yet
    assert _choose(nas, (T7, "T7")).status_code == 200
    updater()
    assert started() == [[T7]] and now() == (False, None)
    assert _choose(nas, (T7, "T7"), (films, "Films")).status_code == 200
    updater(refused, about=films)
    assert started() == [[T7, films], [T7]] and now() == (True, refused)
    # one that it had is refused as well, pulled out say: then without any, and they all stay on the list
    assert _choose(nas, (T7, "T7"), (films, "Films")).status_code == 200
    updater(refused, about="@usb")
    assert started() == [[T7, films], [T7], [T7], []] and now() == (True, refused)       # (this Docker names the same one each time)
    assert _on_the_list(nas) == [(T7, "T7"), (films, "Films")]
    # and the list from before is something to apply again, not what OneNAS is running with
    assert _choose(nas, (T7, "T7")).status_code == 200
    assert now() == (True, None)
    updater()
    assert started() == [[T7]] and now() == (False, None)


def test_a_long_reason_is_cut_to_its_end(nas):
    from onenas import storage
    _mounted(T7)
    assert _choose(nas, (T7, "T7")).status_code == 200
    os.remove(_state("drives-request"))                                 # the updater took it
    with open(_state("drives-error"), "wb") as f:
        f.write(b"x" * 50000 + b"\xff\nthe reason\n")
    error = nas.get("/api/storage").json()["error"]
    assert error.endswith("\nthe reason") and len(error) <= 2000
    # Docker can fail without a word: that it did still shows
    for said, told in ((" \n", None), ("2026-12-24T09:00:00Z applying drives\n", "2026-12-24T09:00:00Z applying drives")):
        with open(_state("drives-error"), "w") as f:
            f.write(said)
        assert storage.why_not() == told


def test_an_updater_that_stopped_isnt_taken_for_one_thats_there(nas):
    """Without it a choice of drives waits for ever, and the page has to say so."""
    def there():
        return nas.get("/api/storage").json()["updater"]
    assert there() is False                                             # it never ran
    # it says it's alive every half minute, but not while it builds or downloads something
    for ago, runs in ((10, True), (20 * 60, True), (3 * 3600, False), (30 * 86400, False)):
        said = int(time.time()) - ago
        with open(_state("updater-alive"), "w") as f:
            f.write(f"{said}\n")
        os.utime(_state("updater-alive"), (said, said))
        assert there() is runs, ago


# ---------------------------------------------------------------- a volume that's taken off the list
class _Drive:
    """T7, on the list and mounted in OneNAS's containers, with three files on it that OneNAS has read in. A volume that's
    taken off the list stays mounted until the updater has started OneNAS again."""

    def __init__(self, cl, monkeypatch):
        from onenas import config
        self.cl, self.top = cl, os.path.join(config.DATA_ROOT, "T7")
        self.mounted, real = True, os.path.ismount
        monkeypatch.setattr(os.path, "ismount", lambda p: self.mounted if str(p) == self.top else real(p))
        _mounted(T7)
        assert _choose(cl, (T7, "T7")).status_code == 200
        os.makedirs(os.path.join(self.top, "more"))
        for rel in ("keep.txt", "T7/a.txt", "T7/b.txt", "T7/more/c.txt"):
            with open(os.path.join(config.DATA_ROOT, rel), "w") as f:
                f.write("x")
        assert self.scan() == 4 and self.known() == ["T7/a.txt", "T7/b.txt", "T7/more/c.txt", "keep.txt"]

    def scan(self, sub=None):
        from onenas import db, scanner
        with db.connect() as c:
            return scanner.scan(c, sub)

    def known(self):
        return sorted(_indexed(), key=lambda p: (p == "keep.txt", p))

    def unmounted(self):
        """OneNAS has started again without it: the empty folder it was mounted on is what's left."""
        import shutil
        shutil.rmtree(self.top)
        os.mkdir(self.top)
        self.mounted = False

    def web_starts(self):
        from onenas import db, storage
        with db.connect() as c:
            storage.tidy_removed(c)

    def told(self):
        """What's in What changed about it: a few hundred deletions there are the alarm for ransomware."""
        from onenas import db
        with db.connect() as c:
            return [(r["kind"], r["path"]) for r in c.execute("SELECT kind, path FROM file_events WHERE path LIKE 'T7%' ORDER BY id")]


@pytest.fixture()
def drive(nas, monkeypatch):
    return _Drive(nas, monkeypatch)


def test_a_volume_taken_off_the_list_isnt_read_in_again_while_its_still_mounted(nas, drive):
    assert _choose(nas).status_code == 200
    assert drive.scan() == 1 and drive.known() == ["keep.txt"]          # for as long as the updater takes, or isn't there
    assert drive.scan("T7/more") == 0 and drive.known() == ["keep.txt"]
    drive.web_starts()                                                  # a restart that left it mounted changes nothing
    assert drive.scan() == 1 and drive.known() == ["keep.txt"]
    drive.unmounted()
    drive.web_starts()
    assert drive.scan() == 1 and drive.known() == ["keep.txt"] and drive.told() == []
    assert not os.path.exists(drive.top)
    # and it can come back
    drive.mounted = True
    assert _choose(nas, (T7, "T7")).status_code == 200
    with open(os.path.join(drive.top, "a.txt"), "w") as f:
        f.write("x")
    assert drive.scan() == 2 and drive.known() == ["T7/a.txt", "keep.txt"]


def test_a_choice_made_while_a_volumes_files_are_leaving_waits_for_that(nas, drive, monkeypatch):
    """They can take minutes to leave the index, longer than an app waits for its answer: Save is pressed again, perhaps
    with another volume ticked. OneNAS is started again when they're all out, and with the last choice."""
    from onenas import storage
    films = "/mnt/@usb/sde1"
    _mounted(T7, films)
    left, answers, again = [], [], []
    forget, request_apply = storage.forget, storage.request_apply

    def slowly(c, name):
        if not again:
            again.append(threading.Thread(target=lambda: answers.append(_choose(nas, (films, "Films")).status_code)))
            again[0].start()
            again[0].join(1)
        forget(c, name)

    def restart(drives):
        left.append(drive.known())                                      # what a restart at this moment would find in the index
        request_apply(drives)
    monkeypatch.setattr(storage, "forget", slowly)
    monkeypatch.setattr(storage, "request_apply", restart)
    assert _choose(nas).status_code == 200
    again[0].join()
    assert answers == [200] and left == [["keep.txt"], ["keep.txt"]]
    assert _on_the_list(nas) == [(films, "Films")] and json.load(open(_state("drives.json")))["drives"] == [{"path": films, "name": "Films"}]


@pytest.mark.parametrize("sub", [None, "T7"])                           # on a big volume there's nothing else in most batches
@pytest.mark.parametrize("tidied", [False, True])
def test_a_volume_taken_off_the_list_during_a_scan_isnt_put_back(nas, drive, monkeypatch, tidied, sub):
    """Save on the page asks for a scan and takes the volume off in one go: a scan is under way then as a rule."""
    from onenas import db, scanner
    real = scanner.walk

    def walk(*a, **k):
        for n, found in enumerate(real(*a, **k)):
            if n == 1:
                assert _choose(nas).status_code == 200
                if tidied:                                              # the pages are up again before the old worker is stopped
                    with db.connect() as c:
                        db.set_state(c, "drives_removed", "[]")
            yield found
    monkeypatch.setattr(scanner, "walk", walk)
    drive.scan(sub)
    assert drive.known() == ["keep.txt"] and drive.told() == []


@pytest.mark.parametrize("first", ["the pages", "the worker"])
def test_what_a_stopped_scan_put_back_isnt_counted_as_deleted(nas, drive, first):
    assert _choose(nas).status_code == 200
    _index("T7/a.txt", "T7/more/c.txt")                                 # by the scan that was under way when the updater stopped it
    drive.unmounted()
    if first == "the pages":
        drive.web_starts()
        assert drive.known() == ["keep.txt"]
    drive.scan()
    drive.web_starts()
    drive.scan()
    assert drive.known() == ["keep.txt"] and drive.told() == [] and not os.path.exists(drive.top)


def test_files_put_where_a_volume_was_are_files_like_any_other(nas, drive):
    assert _choose(nas).status_code == 200
    drive.unmounted()
    with open(os.path.join(drive.top, "mine.txt"), "w") as f:
        f.write("x")
    drive.scan()
    drive.web_starts()
    drive.scan()
    assert drive.known() == ["T7/mine.txt", "keep.txt"] and os.path.exists(os.path.join(drive.top, "mine.txt"))


def test_a_folder_that_isnt_quite_empty_sets_off_no_alarm(nas, drive):
    """A Mac that has looked into the folder the volume was mounted on leaves a .DS_Store there."""
    assert _choose(nas).status_code == 200
    _index("T7/a.txt", "T7/more/c.txt")                                 # by the scan that was under way
    drive.unmounted()
    for name in (".DS_Store", "mine.txt"):
        with open(os.path.join(drive.top, name), "w") as f:
            f.write("x")
    drive.web_starts()
    drive.scan()
    assert drive.known() == ["T7/mine.txt", "keep.txt"] and "deleted" not in dict(drive.told())
    assert sorted(os.listdir(drive.top)) == [".DS_Store", "mine.txt"]


def test_onenas_starts_while_files_are_still_to_be_forgotten(nas, drive, monkeypatch):
    """When that was cut short, by a database that restarted say. With a big volume the pages would be away for minutes."""
    from onenas import storage
    forget, go_on = storage.forget, threading.Event()

    def cut_short(c, name):
        raise ConnectionError("the database is gone")
    monkeypatch.setattr(storage, "forget", cut_short)
    with pytest.raises(ConnectionError):
        _choose(nas)
    assert _on_the_list(nas) == [] and json.load(open(_state("drives.json")))["drives"] == [] and os.path.exists(_state("drives-request"))
    drive.unmounted()                                                   # it's off the list, so the updater was asked all the same
    storage.start()
    _tidied()                                                           # it fails once more, and stands in nobody's way
    monkeypatch.setattr(storage, "forget", lambda c, name: go_on.wait(10) and forget(c, name))
    storage.start()
    assert len(drive.known()) == 4                                      # OneNAS is there, and at it
    go_on.set()
    _tidied()
    drive.scan()
    assert drive.known() == ["keep.txt"] and drive.told() == [] and not os.path.exists(drive.top)


def _tidied():
    for t in threading.enumerate():
        if t.name == "volumes":
            t.join(10)


def test_a_volume_on_the_list_never_counts_as_taken_off(nas, drive):
    """Whatever else is written down about it: what OneNAS knows about its files is at stake."""
    from onenas import db
    with db.connect() as c:
        db.set_state(c, "drives_removed", '["T7"]')
    drive.scan()
    assert drive.known() == ["T7/a.txt", "T7/b.txt", "T7/more/c.txt", "keep.txt"]
    for said in ("{", "3", "null", '{"T7": 1}'):
        with db.connect() as c:
            db.set_state(c, "drives_removed", said)
        assert drive.scan() == 4
        drive.web_starts()


# ---------------------------------------------------------------- cloud drives
def _add(cl, name, token, **more):
    r = cl.post("/api/cloud", json={"name": name, "type": "drive", "token": json.dumps({"access_token": token, "refresh_token": "r"}), **more})
    assert r.status_code == 200, r.text


def _tokens():
    """The cloud drives on the list, and the token each has."""
    from onenas import cloud, db
    with db.connect() as c:
        return {r["name"]: r["token"]["access_token"] for r in cloud.remotes(c)}


def _copy():
    from onenas import cloud, db
    with db.connect() as c:
        cloud.sync_all(c)


@pytest.fixture()
def rclone(monkeypatch):
    """A stand-in rclone, which refreshes the token of the drive it's used on, as the real one does with one that's
    an hour old. Gives the list of what it was asked for and with which token, and `during`: things to do while it runs."""
    import configparser
    import subprocess
    from types import SimpleNamespace
    from onenas import cloud
    said = SimpleNamespace(asked=[], during=[])

    def run(args, conf, timeout):
        section = next(a for a in args if a.startswith("r_")).partition(":")[0]
        cp = configparser.ConfigParser()
        cp.read(conf)
        tok = json.loads(cp[section]["token"])
        said.asked.append((args[0], section[2:], tok["access_token"]))
        cp[section]["token"] = json.dumps({**tok, "access_token": tok["access_token"] + " refreshed"})
        with open(conf, "w") as f:
            cp.write(f)
        while said.during:
            said.during.pop(0)()
        return subprocess.CompletedProcess(args, 0, "[]", "INFO  : a.txt: Copied (new)\n")
    monkeypatch.setattr(cloud, "_rclone", run)
    return said


def test_a_cloud_drive_added_or_removed_during_a_copy_stays_that_way(nas, rclone):
    _add(nas, "Photos", "p")
    _add(nas, "Work", "w")
    rclone.during = [lambda: _add(nas, "Box", "b"), lambda: nas.delete("/api/cloud/Work")]       # while Photos is copied, which can take hours
    _copy()
    assert _tokens() == {"Photos": "p refreshed", "Box": "b"}
    assert rclone.asked == [("copy", "Photos", "p")]                    # Work was removed before it was its turn
    _copy()
    assert rclone.asked[1:] == [("copy", "Photos", "p refreshed"), ("copy", "Box", "b")]
    assert _tokens() == {"Photos": "p refreshed refreshed", "Box": "b refreshed"}


def test_testing_a_cloud_drive_changes_nothing_but_its_token(nas, rclone):
    _add(nas, "Photos", "p")
    _add(nas, "Work", "w")
    rclone.during = [lambda: _add(nas, "Box", "b"), lambda: nas.delete("/api/cloud/Work")]
    assert nas.post("/api/cloud/Photos/test").json()["ok"] is True
    assert _tokens() == {"Photos": "p refreshed", "Box": "b"}


def test_a_cloud_drive_connected_again_during_a_copy_keeps_its_new_token(nas, rclone):
    _add(nas, "Photos", "p")
    rclone.during = [lambda: nas.delete("/api/cloud/Photos"), lambda: _add(nas, "Photos", "another account's")]
    _copy()
    assert _tokens() == {"Photos": "another account's"}
    # and one that's connected again before it's its turn is copied from the new account, not the old one
    _add(nas, "Work", "w")
    rclone.during = [lambda: nas.delete("/api/cloud/Work"), lambda: _add(nas, "Work", "new")]
    rclone.asked.clear()
    _copy()
    assert rclone.asked == [("copy", "Photos", "another account's"), ("copy", "Work", "new")]


def test_two_cloud_drives_with_names_alike_are_each_copied_from_their_own_account(nas, rclone):
    _add(nas, "My Drive", "mine")
    _add(nas, "My-Drive", "work's")
    _copy()
    assert rclone.asked == [("copy", "My_Drive", "mine"), ("copy", "My_Drive", "work's")]
    assert _tokens() == {"My Drive": "mine refreshed", "My-Drive": "work's refreshed"}


def test_adding_a_onedrive_leaves_the_others_as_they_are_by_then(nas, rclone, monkeypatch):
    """Microsoft is asked about the new one first, and takes its time over it."""
    from onenas import cloud
    _add(nas, "Work", "w")

    def ids(tok):
        nas.delete("/api/cloud/Work")
        _add(nas, "Photos", "p")
        return "d1", "personal"
    monkeypatch.setattr(cloud, "onedrive_ids", ids)
    _add(nas, "One", "o", type="onedrive")
    assert _tokens() == {"Photos": "p", "One": "o"}
    # and one that got the same name meanwhile is still told from it
    monkeypatch.setattr(cloud, "onedrive_ids", lambda tok: (_add(nas, "Two", "t"), ("d2", "personal"))[1])
    r = nas.post("/api/cloud", json={"name": "two", "type": "onedrive", "token": '{"access_token": "x"}'})
    assert r.status_code == 400 and r.json()["detail"] == 'There is already a cloud drive called "two"'
    assert _tokens() == {"Photos": "p", "One": "o", "Two": "t"}


def _program(folder, name, does):
    """A stand-in for a program OneNAS runs, first on the PATH."""
    folder.mkdir(exist_ok=True)
    (folder / name).write_text("#!/bin/sh\n" + does)
    (folder / name).chmod(0o755)


def test_a_cloud_drive_that_cant_be_tested_says_why(nas, tmp_path, monkeypatch):
    from onenas import cloud
    _add(nas, "Photos", "p")
    path = os.environ["PATH"]
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))                   # a OneNAS without rclone in it
    r = nas.post("/api/cloud/Photos/test")
    assert r.status_code == 200 and r.json() == {"ok": False, "message": "rclone isn't in this OneNAS yet. Update OneNAS, then test again."}
    # one that gets a new token and then hears nothing more, as on a NAS that can't reach the internet
    _program(tmp_path / "bin", "rclone", """sed -i.bak 's/"p"/"p refreshed"/' "$2"; exec sleep 30\n""")
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{path}")
    real = cloud._rclone
    waited = []
    monkeypatch.setattr(cloud, "_rclone", lambda args, conf, timeout: waited.append(timeout) or real(args, conf, 2))
    r = nas.post("/api/cloud/Photos/test")
    assert r.status_code == 200 and r.json()["ok"] is False and r.json()["message"].startswith("No answer within a minute.")
    assert waited == [60] and _tokens() == {"Photos": "p refreshed"}


def test_a_copy_cut_off_by_a_restart_isnt_shown_as_running(nas, monkeypatch):
    """The container that copies is replaced for an update or another choice of volumes, in the middle of a copy too."""
    from types import SimpleNamespace
    from onenas import db, intake

    class Waiting(Exception):
        pass

    def sleep(seconds):
        raise Waiting
    with db.connect() as c:
        db.set_state(c, "cloud_running", "1")
    assert nas.get("/api/connections").json()["cloud_running"] is True              # "Copying…", with Copy now dimmed
    monkeypatch.setattr(intake, "time", SimpleNamespace(sleep=sleep, time=time.time))
    with pytest.raises(Waiting):
        intake.cloud_loop()                                                         # up to its first wait
    assert nas.get("/api/connections").json()["cloud_running"] is False


def test_a_cloud_drive_starts_without_the_last_copy_of_one_that_had_its_name(nas, rclone):
    def last():
        return {d["name"]: d["status"] and d["status"]["ok"] for d in nas.get("/api/connections").json()["cloud"]}
    _add(nas, "Photos", "p")
    _add(nas, "Work", "w")
    _copy()
    assert last() == {"Photos": True, "Work": True}
    assert nas.delete("/api/cloud/Photos").status_code == 200
    _add(nas, "Photos", "another account's")
    assert last() == {"Photos": None, "Work": True}                     # it was never copied; what's known of the other stays
    nas.delete("/api/cloud/Work")
    # nor is a copy that was under way when its drive was removed the first one of the next of that name: another folder
    # of the same account, or (it was the wrong account, and its first copy takes hours) the same with another sign-in
    for sign_in, folder in (("another account's", "Plans"), ("the right one's", "Plans")):
        rclone.during = [lambda: nas.delete("/api/cloud/Photos"), lambda: _add(nas, "Photos", sign_in, folder=folder)]
        _copy()
        assert last() == {"Photos": None}, sign_in
        _copy()
        assert last() == {"Photos": True}


# ---------------------------------------------------------------- the speech-to-text test beside them
def test_a_speech_test_that_cant_make_its_sound_says_why(nas, tmp_path, monkeypatch):
    import subprocess
    from types import SimpleNamespace
    from onenas import connections
    path, real, waited = os.environ["PATH"], subprocess.run, []

    def said():
        r = nas.post("/api/transcribe/test", json={"url": "http://127.0.0.1:9/v1"})
        assert r.status_code == 200 and r.json()["ok"] is False, r.text
        return r.json()["message"]
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))                   # no ffmpeg
    assert said().startswith("ffmpeg, which makes the sound for the test, can't be started.")
    _program(tmp_path / "bin", "ffmpeg", "exec sleep 30\n")             # a NAS that's too busy to get to it
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{path}")
    monkeypatch.setattr(connections, "subprocess", SimpleNamespace(
        run=lambda *a, timeout, **k: waited.append(timeout) or real(*a, timeout=1, **k), TimeoutExpired=subprocess.TimeoutExpired))
    assert said().startswith("The NAS took more than half a minute to make the sound for the test") and waited == [30]


def test_an_odd_key_or_answer_doesnt_stop_the_speech_test_or_the_worker(nas, tmp_path, monkeypatch):
    """A key copied in the short form a page shows it in, or with a character nobody sees; a server that answers with
    something else than it should. The worker marks the file and goes on, but only when it's told so."""
    import subprocess
    import requests
    from onenas import media_text
    server, clip = "http://127.0.0.1:9/v1", str(tmp_path / "clip.wav")
    subprocess.run(["ffmpeg", "-v", "quiet", "-f", "lavfi", "-i", "sine=frequency=440:duration=2", clip], check=True, timeout=30)
    for key in ("sk-…wxyz", "sk-abc\u200bdef"):
        r = nas.post("/api/transcribe/test", json={"url": server, "key": key})
        assert r.status_code == 200 and r.json() == {"ok": False, "message": "the key has a character in it that can't be in a key. Copy it again, all of it"}
        with pytest.raises(media_text.TranscribeError):
            media_text.transcribe_file(clip, url=server, key=key)
    for said, text in (('{"text": " Hello. "}', "Hello."), ("Hello.", "Hello."), ('"Hello."', "Hello."), ('{"text": null}', ""), ("{}", ""), ("null", ""), ("[]", "")):
        answer = requests.Response()
        answer.status_code, answer._content = 200, said.encode()
        monkeypatch.setattr(requests, "post", lambda *a, **k: answer)
        assert media_text.transcribe_file(clip, url=server, key="") == text, said
        assert nas.post("/api/transcribe/test", json={"url": server}).json()["ok"] is True, said
