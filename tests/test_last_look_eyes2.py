"""The last look before 0.27.0 goes to the NAS at home: what's locked or private and still got out, and what a scan forgot
that it should have kept. Each test here failed before its fix."""
import errno
import json
import os
import threading

import pytest

from conftest import TEST_PASSWORD, client, reset_db

SECRET = "Another-Strong-Pass-88"


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    """Signed in as the owner, with a NAS folder of its own."""
    from onenas import config, memo
    reset_db()
    t = client(addons=())
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "TRASH_DAYS", 30)
    memo.forget()
    yield t
    memo.forget()


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _write(rel, body=b"x"):
    os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
    with open(_full(rel), "wb") as f:
        f.write(body)


def _file(rel, body=b"x"):
    """A file on the disk that OneNAS knows, as after a scan a minute ago. Its number."""
    from onenas import db, scanner
    _write(rel, body)
    with db.connect() as c:
        i = scanner.index_one(c, rel)
        c.execute("UPDATE items SET status = 'done', seen_at = now() - interval '1 minute' WHERE id = %s", (i,))
    return i


def _rows(sql, *a):
    from onenas import db
    with db.connect() as c:
        return c.execute(sql, a).fetchall()


def _scan(sub=None):
    from onenas import db, scanner
    with db.connect() as c:
        return scanner.scan(c, sub)


def _listed():
    return sorted(r["path"] for r in _rows("SELECT path FROM items"))


def _account(cl, name, level="editor"):
    """Another account, signed in."""
    from fastapi.testclient import TestClient
    from onenas import api, auth
    assert cl.post("/api/accounts", json={"name": name, "password": SECRET, "level": level, "everything": True}).status_code == 200
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": SECRET}).status_code == 200
    return t


# ---------------------------------------------------------------- locked folders
def test_a_folder_locked_while_another_gets_its_new_place_stays_locked(cl, monkeypatch):
    """After a restore, a folder with a locked one in it is said to have another name here. The lock went along, but the list was
    written back as it had been read a moment before: a folder that was locked right then, on the phone, was open to
    everybody again, and the next scan read it in."""
    from onenas import accounts, db, locked
    for rel in ("Old/IDs/passport.txt", "Letters/a.txt", "Docs/b.txt"):
        _file(rel)
    assert cl.post("/api/locked", json={"path": "Old/IDs"}).status_code == 200
    with db.connect() as c:
        db.set_state(c, "move_waiting", "1")
    os.rename(_full("Old"), _full("Papers"))
    read, moved, said = locked.folders, accounts.folder_moved, []
    phone = threading.Thread(target=lambda: said.append(cl.post("/api/locked", json={"path": "Letters"}).status_code))

    def read_and_then(conn):
        lst = read(conn)
        monkeypatch.setattr(locked, "folders", read)
        phone.start(), phone.join(2)                # (where the list is held already, that one waits until this is through)
        return lst

    def folder_moved(*a, **k):
        monkeypatch.setattr(locked, "folders", read_and_then)
        return moved(*a, **k)
    monkeypatch.setattr(accounts, "folder_moved", folder_moved)
    assert cl.post("/api/move/folder", json={"from": "Old", "to": "Papers"}).status_code == 200
    phone.join()
    assert said == [200] and cl.get("/api/locked").json()["folders"] == ["Letters", "Papers/IDs"]
    assert cl.post("/api/move/ready").status_code == 200
    _scan()
    assert _listed() == ["Docs/b.txt"]


def test_the_recycle_bin_page_names_nothing_thats_on_a_locked_drive(cl, monkeypatch, tmp_path_factory):
    """That page shows nothing of what was in a locked folder. It looked for that folder's path in OneNAS along the path on the NAS. A drive
    has another name there, so when all of it was locked, its recycle bin was read out with the files' names, and gave them out."""
    from onenas import analytics, db, locked
    nas = tmp_path_factory.mktemp("nas")                # all of the NAS, as it's measured. The pages have the added drives by the names they're given
    drives = [{"path": "/mnt/usb1", "name": "Letters"}, {"path": "/mnt/usb10", "name": "Films"}]
    for d in drives:
        for f in ("tax/passport.pdf", "will.pdf"):
            _write(f"{d['name']}/.recycle/{f}")
            os.makedirs(nas / os.path.dirname(f"{d['path'][1:]}/.recycle/{f}"), exist_ok=True)
            (nas / f"{d['path'][1:]}/.recycle/{f}").write_text("x")
    os.makedirs(nas / "mnt/#recycle/usb1")              # what a share above it keeps, by the path it had
    (nas / "mnt/#recycle/usb1/letter.pdf").write_text("x"), (nas / "mnt/#recycle/open.pdf").write_text("x")
    monkeypatch.setattr(analytics, "VOLUME", str(nas))
    monkeypatch.setattr(analytics, "VOLUME_HOST", "/")
    with db.connect() as c:
        db.set_state(c, "drives", json.dumps(drives))
    both = ["tax/passport.pdf", "will.pdf"]

    def measured():
        with db.connect() as c:
            analytics.scan_volume(c)
            return json.loads(db.get_state(c, "analytics_recycle"))

    def told(r):
        return {b["path"]: sorted(f["path"] for f in b["largest"]) for b in r["folders"] if sorted(b["largest"], key=str) == sorted(b["oldest"], key=str)}
    page = lambda: told(cl.get("/api/analytics/recycle").json()["bin"])
    inside = lambda bin, path="": cl.get("/api/recycle/list", params={"folder": bin, "path": path})
    opened = lambda bin, path: cl.get("/api/recycle/file", params={"folder": bin, "path": path}).status_code
    every = {"/mnt/usb1/.recycle": both, "/mnt/usb10/.recycle": both, "/mnt/#recycle": ["open.pdf", "usb1/letter.pdf"]}
    assert told(measured()) == page() == every and opened("/mnt/usb1/.recycle", "will.pdf") == 200
    hidden = {"/mnt/usb1/.recycle": [], "/mnt/usb10/.recycle": both, "/mnt/#recycle": ["open.pdf"]}

    def shut():
        assert page() == hidden
        for bin, path in (("/mnt/usb1/.recycle", "will.pdf"), ("/mnt/usb1/.recycle", "tax/passport.pdf"), ("/mnt/#recycle", "usb1/letter.pdf")):
            assert opened(bin, path) == 404
        assert inside("/mnt/usb1/.recycle").status_code == inside("/mnt/usb1/.recycle", "tax").status_code == 404
        there = inside("/mnt/usb10/.recycle").json()
        assert [f["name"] for f in there["folders"] + there["files"]] == ["tax", "will.pdf"] and opened("/mnt/usb10/.recycle", "will.pdf") == 200
    assert cl.post("/api/locked", json={"path": "Letters"}).status_code == 200
    shut()                                              # locked after it was measured
    assert told(measured()) == hidden                   # and from now on it isn't even written down
    shut()
    with db.connect() as c:                             # taken off the list: it stays locked, for when it's back
        locked.volumes_chosen(c, drives, drives[1:])
        db.set_state(c, "drives", json.dumps(drives[1:]))
    assert told(measured()) == hidden
    shut()


def test_the_main_folders_own_recycle_bin_is_shown_though_the_drive_around_it_is_locked(cl, monkeypatch, tmp_path_factory):
    """The main folder can lie on a drive that's added too. With that drive locked as a whole the main folder is open all the same, but its own recycle
    bin was taken for the drive's: nothing in it was named, and it was said not to be there when it was opened. So was that of another drive on it."""
    from onenas import analytics, config, db
    nas = tmp_path_factory.mktemp("nas")
    monkeypatch.setattr(analytics, "VOLUME", str(nas)), monkeypatch.setattr(analytics, "VOLUME_HOST", "/")
    monkeypatch.setattr(config, "DATA_ROOT", str(nas / "volume2/nas"))
    main, films, drive, above = (f"/volume2/{d}" for d in ("nas/.recycle", "films/.recycle", ".recycle", "#recycle"))
    for f in (f"{main}/mine.pdf", f"{main}/Tax/bill.pdf", f"{films}/film.mkv", f"{drive}/theirs.pdf", f"{above}/films/old.mkv"):
        os.makedirs(os.path.dirname(f"{nas}{f}"), exist_ok=True)
        with open(f"{nas}{f}", "w") as out:
            out.write("x")
    for d in ("Volume2", "Films", "Tax"):
        os.makedirs(_full(d))
    with db.connect() as c:
        db.set_state(c, "drives", json.dumps([{"path": "/volume2", "name": "Volume2"}, {"path": "/volume2/films/", "name": "Films"}]))

    def named(lock):
        if lock:
            assert cl.post("/api/locked", json={"path": lock}).status_code == 200
        told = []
        for measured in (False, True):                      # locked after it was measured, and before
            if measured or not lock:
                with db.connect() as c:
                    analytics.scan_volume(c)
            told.append({b["path"]: sorted(f["path"] for f in b["largest"]) for b in cl.get("/api/analytics/recycle").json()["bin"]["folders"]})
        assert told[0] == told[1]
        return told[1]
    every = {main: ["Tax/bill.pdf", "mine.pdf"], films: ["film.mkv"], drive: ["theirs.pdf"], above: ["films/old.mkv"]}
    opened = lambda bin, path: cl.get("/api/recycle/file", params={"folder": bin, "path": path}).status_code
    for root in ("/volume2/nas", "/home/me"):               # the second: the NAS has another path for it, and the measurement met it where it is
        monkeypatch.setenv("NAS_ROOT", root)
        assert named("") == every
        assert named("Volume2") == {**every, drive: [], above: []}
        if root == "/volume2/nas":
            assert opened(main, "mine.pdf") == 200 and cl.get("/api/recycle/list", params={"folder": main}).status_code == 200
        assert opened(drive, "theirs.pdf") == 404 and cl.get("/api/recycle/list", params={"folder": drive}).status_code == 404
        assert named("Tax") == {**every, main: ["mine.pdf"], drive: [], above: []}
        assert named("Films") == {main: ["mine.pdf"], films: [], drive: [], above: []} and opened(main, "Tax/bill.pdf") == 404
        for f in ("Volume2", "Tax", "Films"):
            assert cl.post("/api/locked/remove", json={"path": f, "password": TEST_PASSWORD}).status_code == 200
    # Another folder is the main one since it was measured: the one before is a folder on the locked drive like any other
    monkeypatch.setenv("NAS_ROOT", "/volume1/new")
    assert cl.post("/api/locked", json={"path": "Volume2"}).status_code == 200
    assert not any(b["largest"] or b["oldest"] for b in cl.get("/api/analytics/recycle").json()["bin"]["folders"] if b["path"] != films)
    assert opened(main, "mine.pdf") == 404 and set(cl.get("/api/analytics").json()["volume"]).isdisjoint({"main", "home", "host", "tops"})


def test_what_the_last_scan_left_out_or_couldnt_read_in_a_folder_isnt_named_once_its_locked(cl):
    """Settings lists the folders that the last scan left out as programs' files, and Status those it couldn't read. Of a folder that was locked since,
    the ones in there were named without the password until the next full scan, an hour later, to an Admin as well."""
    from onenas import db, scanner
    for f in ("Mac/.npm/a", "Private/.notes/b", *(f"Private/Old laptop/Library/{d}/c" for d in ("Application Support", "Caches", "Preferences")), "Private/d.txt"):
        _write(f)
    _scan()
    with db.connect() as c:
        scanner.note_unread(c, {"Mac/Old": "Input/output error", "Private": "Permission denied", "Private/Disk": "Input/output error"})
    admin = _account(cl, "Kim", "admin")

    def named(who):
        a = who.get("/api/storage").json()["app_files"]
        assert a["count"] == len(a["folders"])
        return sorted(f["path"] for f in a["folders"]), sorted(e["path"] for e in who.get("/api/stats").json()["errors"])
    every = ["Mac/.npm", "Private/.notes", "Private/Old laptop/Library"], ["Mac/Old", "Private", "Private/Disk"]
    assert named(cl) == named(admin) == every
    assert cl.post("/api/locked", json={"path": "Private"}).status_code == 200
    assert named(cl) == (["Mac/.npm"], ["Mac/Old", "Private"]) and named(admin) == (["Mac/.npm"], ["Mac/Old"])     # that it's there, the owner knows
    assert cl.post("/api/locked/open", json={"password": TEST_PASSWORD}).status_code == 200
    assert named(cl) == every and named(admin) == (["Mac/.npm"], ["Mac/Old"])
    assert cl.post("/api/locked/close").status_code == 200
    assert named(cl) == (["Mac/.npm"], ["Mac/Old", "Private"])


# ---------------------------------------------------------------- private folders
def test_a_private_folder_stays_where_it_is_by_way_of_a_link_too(cl):
    """Somebody's private folder keeps its name and its place in Browse. Asked for by way of a link on the NAS it didn't: called
    otherwise it was nobody's any more, and in another folder everybody read what's in there."""
    ann, admin = _account(cl, "Ann"), _account(cl, "Kim", "admin")
    diary = _file("Users/Ann/Diary/may.txt")
    _file("Users/For all/x.txt"), _file("Shared/y.txt")
    _account(cl, "Bo")
    os.rmdir(_full("Users/Bo")), _write("Disk 2/bo/z.txt")
    os.symlink("../Disk 2/bo", _full("Users/Bo"))               # his is on another drive, with a link where it was
    os.symlink("Users", _full("link")), os.symlink("../link", _full("Shared/way")), os.symlink("..", _full("Shared/top"))
    said = "That's {}'s private folder, called after the account, so it stays where it is. Give the account another name (Settings → Accounts) and the folder gets it too"
    for who in (cl, admin):
        for path in ("Users/Ann", "link/Ann", "Shared/way/Ann", "Shared/top/Users/Ann", "link/Bo"):
            why = said.format(path[-3:].strip("/"))
            r = who.post("/api/fs/rename", json={"path": path, "name": "Anna"})
            assert (r.status_code, r.json()) == (400, {"detail": why}), path
            assert who.post("/api/fs/move", json={"folders": [path], "to": "Shared"}).json() == {"moved": 0, "errors": [f"{path}: {why}"]}
    assert sorted(os.listdir(_full("Users"))) == ["Ann", "Bo", "For all", "Kim"] and sorted(os.listdir(_full("Shared"))) == ["top", "way", "y.txt"]
    # What's in it goes on by that road, and so does a folder in there that's no account's, and a link to one: only the link goes
    assert cl.post("/api/fs/rename", json={"path": "link/Ann/Diary", "name": "Letters"}).json() == {"path": "link/Ann/Letters"}
    assert cl.post("/api/fs/rename", json={"path": "link/For all", "name": "Everybody's"}).json() == {"path": "link/Everybody's"}
    assert cl.post("/api/fs/move", json={"folders": ["link/Everybody's"], "to": "Shared"}).json() == {"moved": 1, "errors": []}
    os.symlink("Users/Ann", _full("Hers"))
    assert cl.post("/api/fs/rename", json={"path": "Hers", "name": "Ann's"}).json() == {"path": "Ann's"}
    assert cl.post("/api/fs/move", json={"folders": ["Ann's", "link"], "to": "Shared"}).json() == {"moved": 2, "errors": []}
    assert os.readlink(_full("Shared/Ann's")) == "Users/Ann" and os.readlink(_full("Shared/link")) == "Users"
    assert ann.get(f"/api/items/{diary}").json()["path"] == "Users/Ann/Letters/may.txt"
    assert _listed() == ["Shared/Everybody's/x.txt", "Shared/y.txt", "Users/Ann/Letters/may.txt"]
    # and into the Trash, where she has it in her own list and gets it back
    os.symlink("Users", _full("link"))
    assert cl.post("/api/fs/trash", json={"folders": ["link/Ann"]}).json() == {"trashed": 1, "errors": []}
    [gone] = ann.get("/api/trash").json()["items"]
    assert gone["from"] == "Users/Ann" and ann.post("/api/trash/restore", json={"paths": [gone["path"]]}).json()["paths"] == ["Users/Ann"]


@pytest.mark.parametrize("level", ["viewer", "contributor"])
def test_a_link_in_ones_own_folder_gives_no_rights_where_it_leads(cl, level):
    """In its own private folder an account needs no switch. With a link in there to a folder that's everybody's, one that may only look could make,
    rename, move and delete folders in that, put files in, and share it with others. By that folder's own path all of it is refused."""
    kim, guest = _account(cl, "Kim", level), _account(cl, "Guest", "viewer")
    ids = {a["name"]: a["id"] for a in cl.get("/api/accounts").json()}
    for f in ("Shared/Taxes/a.txt", "Shared/Trip/b.txt", "Users/Ann/Photos/c.jpg"):
        _file(f)
    os.makedirs(_full("Users/Kim/Mine/Sub"))
    os.symlink("../../Shared", _full("Users/Kim/Family"))

    def tried(road):
        return [kim.post(f"/api/{to}", **{"json": body} if isinstance(body, dict) else {"params": {"path": road, "name": "up.txt"}, "content": body}).status_code for to, body in (
            ("fs/rename", {"path": f"{road}/Taxes", "name": "Tax"}), ("fs/trash", {"folders": [f"{road}/Taxes"]}), ("fs/move", {"folders": [f"{road}/Trip"], "to": "Users/Kim"}),
            ("fs/move", {"folders": ["Users/Kim/Mine/Sub"], "to": road}), ("shared/folders", {"path": road, "users": [ids["Guest"]]}),
            ("fs/folder", {"path": road, "name": f"By {level}"}), ("fs/upload", b"x"), ("phone", {"folder": road}))]
    adds = [403] * 3 if level == "viewer" else [200] * 3
    assert tried("Users/Kim/Family") == [403] * 5 + adds
    if level == "viewer":
        assert tried("Shared") == [403] * 8 and _listed() == ["Shared/Taxes/a.txt", "Shared/Trip/b.txt", "Users/Ann/Photos/c.jpg"]
    assert set(os.listdir(_full("Shared"))) >= {"Taxes", "Trip"} and guest.get("/api/shared").json()["folders"] == []
    # The link is its own, and so is what's in its folder, by a link in there too
    os.symlink("Mine", _full("Users/Kim/way"))
    assert kim.post("/api/fs/rename", json={"path": "Users/Kim/way/Sub", "name": "Deeper"}).status_code == 200
    assert kim.post("/api/fs/rename", json={"path": "Users/Kim/Family", "name": "All"}).json() == {"path": "Users/Kim/All"}
    assert kim.post("/api/fs/trash", json={"folders": ["Users/Kim/All"]}).json() == {"trashed": 1, "errors": []}
    assert os.path.isfile(_full("Shared/Taxes/a.txt")) and os.path.isdir(_full("Users/Kim/Mine/Deeper"))
    # So is all of it on another drive, with a link where it was
    os.makedirs(_full("Disk 2")), os.rename(_full("Users/Kim"), _full("Disk 2/kim")), os.symlink("../Disk 2/kim", _full("Users/Kim"))
    assert kim.post("/api/fs/folder", json={"path": "Users/Kim", "name": "New"}).json() == {"path": "Users/Kim/New"}
    assert kim.post("/api/fs/rename", json={"path": "Users/Kim/Mine/Deeper", "name": "Sub"}).json() == {"path": "Users/Kim/Mine/Sub"}


def test_what_was_shared_to_look_at_is_that_by_way_of_a_link_too(cl):
    """What somebody shares from their private folder is for looking at, whatever an account may do elsewhere. By a link to it an Editor
    could rename and delete in there, and share it further."""
    ann, kim, _ = _account(cl, "Ann"), _account(cl, "Kim"), _account(cl, "Bo")
    ids = {a["name"]: a["id"] for a in cl.get("/api/accounts").json()}
    _file("Users/Ann/Photos/Trip/a.jpg"), _file("Shared/b.txt")
    assert ann.post("/api/shared/folders", json={"path": "Users/Ann/Photos", "users": [ids["Kim"]]}).status_code == 200
    os.symlink("../Ann/Photos", _full("Users/Kim/hers")), os.symlink("../Users/Ann/Photos", _full("Shared/hers"))
    for road in ("Users/Ann/Photos", "Users/Kim/hers", "Shared/hers"):
        for to, body in (("fs/rename", {"path": f"{road}/Trip", "name": "Tour"}), ("fs/trash", {"folders": [f"{road}/Trip"]}), ("fs/folder", {"path": road, "name": "New"}),
                         ("shared/folders", {"path": road, "users": [ids["Bo"]]})):
            assert kim.post(f"/api/{to}", json=body).status_code == 403, (to, road)
    assert os.listdir(_full("Users/Ann/Photos")) == ["Trip"] and kim.post("/api/fs/folder", json={"path": "Shared", "name": "New"}).status_code == 200


@pytest.mark.parametrize("top", ["top", "Shared/top"])
def test_what_goes_by_a_link_to_the_top_of_the_nas_stays_known(cl, top):
    """What was renamed or moved by way of a link that leads to the top of the main folder was written down with that link in its path, where no
    scan finds anything: the next one forgot it, and read it in anew without its tags. With the folder that all private ones are in, the setting
    had such a path too, and everybody could look into them."""
    ann, kim = _account(cl, "Ann"), _account(cl, "Kim")
    diary, bill, plan, note = (_file(f) for f in ("Users/Ann/Diary/may.txt", "Docs/in/bill.txt", "Shared/plan.txt", "Shared/Trip/note.txt"))
    _rows("UPDATE items SET tags = '{tax}' RETURNING id")
    os.symlink(".." if "/" in top else ".", _full(top))
    assert cl.post("/api/fs/rename", json={"path": f"{top}/Docs", "name": "Papers"}).json() == {"path": f"{top}/Papers"}
    assert cl.post("/api/fs/move", json={"item_ids": [plan], "folders": ["Shared/Trip"], "to": top}).json() == {"moved": 2, "errors": []}
    assert cl.post("/api/fs/rename", json={"path": f"{top}/Users", "name": "Homes"}).status_code == 200
    known = {"Homes/Ann/Diary/may.txt": diary, "Papers/in/bill.txt": bill, "Trip/note.txt": note, "plan.txt": plan}
    for _ in range(2):
        assert {r["path"]: r["id"] for r in _rows("SELECT path, id FROM items WHERE tags = '{tax}'")} == known
        _scan()
    assert cl.get("/api/settings").json()["values"]["homes_folder"] == "Homes"
    assert ann.get(f"/api/items/{diary}").status_code == 200 and kim.get(f"/api/items/{diary}").status_code == 404
    assert kim.get("/api/browse", params={"path": "Homes/Ann"}).status_code == 404 and "Diary" not in kim.get("/api/browse", params={"path": f"{top}/Homes/Ann"}).text
    [m] = _rows("SELECT id, to_path FROM moves WHERE from_path = 'Shared/plan.txt'")
    assert m["to_path"] == "plan.txt" and cl.post(f"/api/moves/{m['id']}/undo").status_code == 200 and "Shared/plan.txt" in _listed()


# ---------------------------------------------------------------- programs' files
@pytest.mark.parametrize("way", ["renamed", "moved", "restored"])
def test_an_apps_folder_thats_indexed_anyway_is_so_in_its_new_place(cl, way):
    """Settings names the folders of apps that are to be indexed all the same. One that got another name or another place, or that's in
    one that did, was named there by its old path: the next scan took its files for a program's, and they were off the lists, with
    the reminders and the earlier versions they had."""
    from onenas import db
    files = [f"Backups/{f}" for f in ("Mac/Library/Application Support/Notes/list.txt", "Mac/Library/Caches/pic.png", "Mac/Library/Mail/letter.pdf",
                                      "Mac/Library/Preferences/a.plist", "app/config.json", "app/docker-compose.yml")]
    for f in files:
        _write(f)
    os.makedirs(_full("Attic"))
    assert cl.put("/api/settings", json={"app_files": True, "app_files_keep": ["Backups/Mac/Library", "Other/Library", "Backups/app"]}).status_code == 200
    _scan()
    assert _listed() == files
    was = {r["path"]: r["id"] for r in _rows("SELECT id, path FROM items")}
    now = "Attic/Backups" if way == "moved" else "Archive"
    if way == "renamed":
        assert cl.post("/api/fs/rename", json={"path": "Backups", "name": "Archive"}).status_code == 200
    elif way == "moved":
        assert cl.post("/api/fs/move", json={"folders": ["Backups"], "to": "Attic"}).json() == {"moved": 1, "errors": []}
    else:
        with db.connect() as c:
            db.set_state(c, "move_waiting", "1")
        os.rename(_full("Backups"), _full("Archive"))
        assert cl.post("/api/move/folder", json={"from": "Backups", "to": "Archive"}).status_code == 200
        assert cl.post("/api/move/ready").status_code == 200
    _scan()
    assert {r["path"]: r["id"] for r in _rows("SELECT id, path FROM items")} == {now + p.removeprefix("Backups"): i for p, i in was.items()}
    assert cl.get("/api/settings").json()["values"]["app_files_keep"] == [f"{now}/Mac/Library", "Other/Library", f"{now}/app"]


def test_a_scan_goes_by_the_settings_of_the_moment_it_begins(cl, monkeypatch):
    """The worker reads the settings every ten seconds. A scan that was asked for right after a folder had got its new name went by those from before."""
    from onenas import config, db, movein, scanner, worker

    class Enough(BaseException):
        pass

    def a_moment_later(conn):                       # the page, which is another program, writes them down
        with db.connect() as c:
            c.execute("INSERT INTO settings (key, value) VALUES ('app_files_keep', '[\"Archive/Mac/Library\"]')")
        return False
    met = []

    def scan(conn):
        met.append(list(config.APP_FILES_KEEP))
        raise Enough
    for started in ("threading.Thread.start", "onenas.tasks.start", "onenas.keeplog.start", "onenas.background.lower_priority"):
        monkeypatch.setattr(started, lambda *a: None)
    monkeypatch.setattr(movein, "waiting", a_moment_later)
    monkeypatch.setattr(scanner, "scan", scan)
    with pytest.raises(Enough):
        worker.main()
    assert met == [["Archive/Mac/Library"]]


# ---------------------------------------------------------------- a main folder that's away for a moment
@pytest.fixture()
def usb(cl, monkeypatch):
    """A drive beside the main folder, which the scan comes to after it."""
    from onenas import storage
    monkeypatch.setattr(storage, "configured", lambda conn: [{"name": "Usb", "path": "/mnt/Usb"}])
    monkeypatch.setattr(storage, "offline", lambda conn: [])
    _file("Usb/x.txt")


def _known():
    return {r["path"]: (r["id"], r["tags"]) for r in _rows("SELECT id, path, tags FROM items")}


def _told(cl):
    """What OneNAS is on hold for, and what it says is gone."""
    return (cl.get("/api/changes").json()["hold"] or {}).get("by"), [r["path"] for r in _rows("SELECT path FROM file_events WHERE kind = 'deleted'")]


def _scan_while_away(monkeypatch, *late, again=False):
    """A scan that finds the main folder empty. By the time it's at the drive all of it is back, but for what's `late`: that's back when it's through.
    `again`: it's away once more while the scan takes a second look."""
    from onenas import scanner
    walk, tops, aside = scanner.walk, set(os.listdir(_full(""))) - {"Usb"}, os.path.normpath(_full("")) + "-aside"

    def away():
        for d in tops:
            os.rename(_full(d), os.path.join(aside, d))

    def back(which):
        for d in which:
            os.rename(os.path.join(aside, d), _full(d))

    def once_more(*a, **k):
        away()
        yield from walk(*a, **k)

    def meanwhile(*a, **k):
        monkeypatch.setattr(scanner, "walk", once_more if again else walk)
        away()
        for n, f in enumerate(walk(*a, **k)):
            if not n:
                back(tops - set(late))
            yield f
    os.mkdir(aside)
    monkeypatch.setattr(scanner, "walk", meanwhile)
    assert _scan() == 1
    monkeypatch.setattr(scanner, "walk", walk)
    back(os.listdir(aside)), os.rmdir(aside)


@pytest.mark.parametrize("many", (25, 5))
def test_a_main_folder_thats_back_before_the_scan_is_through_isnt_forgotten(cl, usb, monkeypatch, many):
    """A scan found the main folder empty: its drive was slow to come up, or somebody had put its folders aside. While it went through the drive beside it,
    all was back. What a scan doesn't meet though it's on the disk was taken for what's left out in Settings: every file was forgotten, with its tags,
    reminders and earlier versions, and nobody was told. What really is left out goes on being forgotten."""
    left_out = {"Docs/.npm/a.js", "Docs/app/config.json", "Docs/app/docker-compose.yml", "Old/b.txt"}
    for f in (*left_out, *(f"Docs/{i:02d}.txt" for i in range(many)), "Private/c.txt"):
        _write(f)
    assert cl.put("/api/settings", json={"app_files": False}).status_code == 200
    _scan(), _rows("UPDATE items SET tags = '{tax}' RETURNING id")
    before = _known()
    assert len(before) == many + 6
    assert cl.put("/api/settings", json={"app_files": True, "exclude_folders": ["Old"]}).status_code == 200
    kept = {p: v for p, v in before.items() if p not in left_out}
    with monkeypatch.context() as m:
        scandir = os.scandir

        def refusing(path="."):
            if path == _full("Private"):                # and this one can't be listed once it's back
                raise OSError(errno.EIO, os.strerror(errno.EIO), path)
            return scandir(path)
        m.setattr(os, "scandir", refusing)
        _scan_while_away(m)
    assert _known() == kept and _told(cl) == ("main" if many > 20 else None, [])        # (a few files may have been cleared out by hand: that's not asked about)
    assert _scan() == many + 2 and _known() == kept and _told(cl) == (None, [])


def test_a_main_folder_thats_only_half_back_is_still_asked_about(cl, usb, monkeypatch):
    """Files with details of one's own stay whatever leaves them out. Those that were back when the scan was through counted as met then, and with so many
    there the hold for the empty main folder was taken off, and what wasn't back yet was forgotten."""
    for i in range(25):
        _file(f"Docs/{i:02d}.txt"), _file(f"Photos/{i:02d}.txt")
    _scan(), _rows("UPDATE items SET tags = '{tax}', locked = path LIKE 'Docs/%%' RETURNING id")
    before = _known()
    for _ in range(2):                                  # found like that for the first time, and again
        _scan_while_away(monkeypatch, "Photos")
        assert _known() == before and _told(cl) == ("main", [])
    assert _scan() == 51 and _known() == before and _told(cl) == (None, [])


def test_a_main_folder_that_comes_and_goes_costs_nothing(cl, usb, monkeypatch):
    """As a drive with a bad cable does it: back when the scan was through, and away again while it took its second look."""
    for i in range(25):
        _file(f"Docs/{i:02d}.txt")
    _scan()
    before = _known()
    _scan_while_away(monkeypatch, again=True)
    assert _known() == before and _told(cl) == ("main", [])
    assert _scan() == 26 and _known() == before and _told(cl) == (None, [])
