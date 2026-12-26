"""The last look before 0.27: who may see and do what. Accounts, locked folders, links, what's shared, signing in, and
every page that names files. Each test here failed before its fix."""
import json
import os
import re

import pytest

from conftest import ROOT, TEST_PASSWORD, client, reset_db
from test_fixes_y11 import _disks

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


def _scan():
    from onenas import db, scanner
    with db.connect() as c:
        return scanner.scan(c)


def _listed():
    return sorted(r["path"] for r in _rows("SELECT path FROM items"))


def _account(cl, name, role="editor", **more):
    """Another account, signed in."""
    from fastapi.testclient import TestClient
    from onenas import api, auth
    assert cl.post("/api/accounts", json={"name": name, "password": SECRET, "role": role, **more}).status_code == 200
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": SECRET}).status_code == 200
    return t


# ---------------------------------------------------------------- locked folders
def test_a_folder_thats_locked_inside_another_keeps_its_own_lock(cl):
    """Locking the one around it took it off the list. When that one wasn't to be locked any more, the passports in the
    folder that had been locked long before were read in with all the rest, for every account's search."""
    from onenas import db, locked
    ed = _account(cl, "Ed")
    _file("Papers/IDs/passport.txt"), _file("Papers/may.txt")
    assert cl.post("/api/locked", json={"path": "Papers/IDs"}).json() == {"folders": ["Papers/IDs"], "forgot": 1}
    assert cl.post("/api/locked", json={"path": "Papers"}).json() == {"folders": ["Papers", "Papers/IDs"], "forgot": 1}
    _scan()
    assert _listed() == [] and [f["name"] for f in ed.get("/api/browse").json()["folders"]] == ["Users"]
    # what comes back from a copy is locked as what it was copied from is, both of them
    os.makedirs(_full("Back/IDs"))
    with db.connect() as c:
        assert sorted(locked.as_there(c, "Papers", "Back")) == ["Back", "Back/IDs"]
        locked._change(c, lambda now: {f for f in now if not f.startswith("Back")})
    assert cl.post("/api/locked/remove", json={"path": "Papers", "password": TEST_PASSWORD}).json() == {"folders": ["Papers/IDs"]}
    _scan()
    assert _listed() == ["Papers/may.txt"]
    shown = lambda who: [(f["name"], f["locked"]) for f in who.get("/api/browse", params={"path": "Papers"}).json()["folders"]]
    assert shown(cl) == [("IDs", True)] and shown(ed) == []
    # until that one isn't to be locked either
    assert cl.post("/api/locked/remove", json={"path": "Papers/IDs", "password": TEST_PASSWORD}).json() == {"folders": []}
    _scan()
    assert _listed() == ["Papers/IDs/passport.txt", "Papers/may.txt"]


# ---------------------------------------------------------------- accounts
def test_a_phones_key_ends_where_its_accounts_own_right_does(cl):
    """An account that may look only, or is kept to some folders, puts files into its own folder and nowhere else, and can't
    make a key for another. One it had made before, as an editor, went on filling that other folder."""
    from onenas import api
    from fastapi.testclient import TestClient
    os.makedirs(_full("Letters"))
    ann = _account(cl, "Ann")
    uid = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Ann")
    keys = {f: ann.post("/api/phone", json={"name": "Ann's phone", "folder": f}).json()["key"] for f in ("Letters", "Users/Ann")}
    phone = TestClient(api.app)
    sent = iter(range(100))

    def send(folder):
        r = phone.post("/api/send", params={"name": f"{next(sent)}.txt"}, content=os.urandom(8), headers={"Authorization": f"Bearer {keys[folder]}"})
        return r.status_code
    assert (send("Letters"), send("Users/Ann")) == (200, 200)
    for less in ({"role": "viewer", "folders": []}, {"role": "editor", "folders": ["Letters"]}, {"role": "viewer", "folders": ["Letters"]}):
        assert cl.put(f"/api/accounts/{uid}", json=less).status_code == 200
        was = os.listdir(_full("Letters"))
        assert (send("Letters"), send("Users/Ann")) == (403, 200) and os.listdir(_full("Letters")) == was, less
    # and it's good again when the account may put files there again
    assert cl.put(f"/api/accounts/{uid}", json={"role": "editor", "folders": []}).status_code == 200
    assert (send("Letters"), send("Users/Ann")) == (200, 200)


def test_what_the_owner_shared_stays_the_owners_when_somebody_shares_the_same(cl):
    """The later one to share a folder with somebody took it over: it was off the owner's list of what's shared, and ended for
    everybody it was for when the other account was deleted."""
    ed, vera = _account(cl, "Ed"), _account(cl, "Vera", role="viewer", folders=["Shared"])
    num = {a["name"]: a["id"] for a in cl.get("/api/accounts").json()}
    _file("Letters/a.txt"), _file("Plans/b.txt"), _file("Shared/c.txt")
    mine = lambda who: [(s["path"], s["user_name"]) for s in who.get("/api/shared").json()["mine"]]
    share = lambda who, path: who.post("/api/shared/folders", json={"path": path, "users": [num["Vera"]]}).json()
    # whoever of the two was first
    assert share(cl, "Letters") == share(ed, "Letters") == share(ed, "Plans") == share(cl, "Plans") == {"ok": True, "shared_with": [num["Vera"]]}
    assert mine(cl) == [("Letters", "Vera"), ("Plans", "Vera")] and mine(ed) == []
    assert cl.delete(f"/api/accounts/{num['Ed']}").status_code == 200
    seen = [f["name"] for f in vera.get("/api/browse").json()["folders"]]
    assert "Letters" in seen and "Plans" in seen and len(mine(cl)) == 2


# ---------------------------------------------------------------- private folders
def test_private_files_dont_become_everybodys_when_another_folder_is_picked_for_them(cl, monkeypatch):
    """The owner wrote Homes in Settings for the folder with everybody's private ones. The files stayed in Users, which was a
    folder like the others from then on: Bob found Ann's diary, and could open it."""
    from onenas import config
    monkeypatch.setattr(config, "HOMES_FOLDER", config.HOMES_FOLDER)        # the next test finds it where it was
    ann, bob = _account(cl, "Ann"), _account(cl, "Bob", "viewer")
    diary, old = _file("Users/Ann/diary.txt"), _file("Users/Ann/old.txt")
    finds = lambda who: [f["path"] for f in who.get("/api/search", params={"sort": "newest"}).json()["results"]]
    past = lambda who: ("old.txt" in who.get("/api/trash").text, "old.txt" in who.get("/api/moves").text)
    pick = lambda name: cl.put("/api/settings", json={"homes_folder": name})
    r = pick("Homes")
    assert finds(bob) == [] and bob.get(f"/api/file/{diary}").status_code == 404
    assert r.status_code == 409 and r.json()["detail"].startswith("Ann has files in Users,") and "in Browse instead" in r.json()["detail"]
    assert cl.get("/api/settings").json()["values"]["homes_folder"] == "Users" and not os.path.exists(_full("Homes"))
    assert pick("Users").status_code == 200                                 # the page sends it with every Save
    # also when they're on a drive that's away just now, or no scan has met them yet
    os.rename(_full("Users/Ann"), _full("Away"))
    assert pick("Homes").status_code == 409
    os.rename(_full("Away"), _full("Users/Ann"))
    _rows("DELETE FROM items WHERE id = %s RETURNING id", diary)
    os.remove(_full("Users/Ann/old.txt")), _write("Users/Ann/old.txt")
    assert pick("Homes").status_code == 409
    diary, old = _file("Users/Ann/diary.txt"), _file("Users/Ann/old.txt")
    # what it says to do takes everything along
    assert cl.post("/api/fs/rename", json={"path": "Users", "name": "Homes"}).status_code == 200
    assert finds(bob) == [] and sorted(finds(ann)) == ["Homes/Ann/diary.txt", "Homes/Ann/old.txt"]
    # with nothing in anybody's it can be another one, and what was in there stays theirs
    assert ann.post("/api/fs/trash", json={"item_ids": [diary, old]}).json()["trashed"] == 2 and past(ann) == (True, True)
    assert pick("Family/Own").status_code == 200 and past(ann) == (True, True) and past(bob) == (False, False)
    assert os.path.isdir(_full("Family/Own/Ann")) and ann.get("/api/me").json()["home"] == "Family/Own/Ann"


def test_a_settings_file_doesnt_open_private_files_to_everybody(cl, monkeypatch):
    """The same by loading a settings file from when the private folders were somewhere else."""
    from onenas import config
    monkeypatch.setattr(config, "HOMES_FOLDER", config.HOMES_FOLDER)
    _account(cl, "Ann")
    bob, diary = _account(cl, "Bob", "viewer"), _file("Users/Ann/diary.txt")
    load = lambda **settings: cl.post("/api/config-backup/restore", json={"password": TEST_PASSWORD, "parts": ["settings"],
                                      "file": {"format": "onenas-settings", "version": 1, "settings": settings}})
    r = load(homes_folder="Homes", about="Our NAS")
    assert bob.get(f"/api/file/{diary}").status_code == 404 and config.HOMES_FOLDER == "Users"
    assert r.status_code == 200 and cl.get("/api/settings").json()["values"]["about"] == "Our NAS"      # and the rest of it is loaded


@pytest.mark.parametrize("first", ["the pages start first", "a scan is first"])
@pytest.mark.parametrize("way", ["another name", "names traded", "taken off for a while"])
def test_private_folders_on_a_volume_stay_private_when_its_folder_gets_another_name(cl, tmp_path_factory, monkeypatch, way, first):
    """The owner had put the folder with everybody's private ones on a second volume. When that volume's folder had got another
    name in Drives & folders, they were folders like any other: Bob found Ann's diary, and could open it."""
    from onenas import accounts, config, db, storage
    state, disks = tmp_path_factory.mktemp("state"), tmp_path_factory.mktemp("disks")
    monkeypatch.setattr(config, "HOMES_FOLDER", "Users"), monkeypatch.setenv("NAS_ROOT", "/volume1/data")
    monkeypatch.setattr(storage, "STATE_DIR", str(state))
    on: dict[str, str] = {}                                 # the volumes, each under its folder's name, as OneNAS was started last
    monkeypatch.setattr(storage, "_is_mounted", lambda full: full in map(_full, on.values()))
    _disks(state, {"/volume2": "AAAA", "/mnt/sdb": "BBBB"})
    for rel in ("volume2/two.txt", "sdb/stick.txt", "sdb/Users/Old/list.txt"):         # (a folder called Users on the other one, too)
        (disks / rel).parent.mkdir(parents=True, exist_ok=True), (disks / rel).write_bytes(b"x")
    ann, bob = _account(cl, "Ann"), _account(cl, "Bob", "viewer")
    finds = lambda who: [f["path"] for f in who.get("/api/search", params={"sort": "newest"}).json()["results"]]

    def choose(**names):
        """A choice in Drives & folders, and OneNAS started again with it."""
        place = {"volume2": "/volume2", "sdb": "/mnt/sdb"}
        r = cl.post("/api/storage/drives", json={"drives": [{"path": place[d], "name": n} for d, n in names.items()]})
        assert r.status_code == 200, r.text
        _scan(), its_anns()                                 # until then all is where it was
        for d, name in on.items():
            os.rename(_full(name), disks / d), os.makedirs(_full(name))
        on.clear(), on.update(names)
        for d, name in on.items():
            os.rmdir(_full(name)), os.rename(disks / d, _full(name))
        (state / "drives.compose.yml").write_text(json.dumps({"services": {"worker": {"volumes": [{"source": place[d], "target": f"/data/{n}"} for d, n in names.items()]}}}))
        for step in sorted((accounts.ensure_homes, _scan), key=lambda f: (f is _scan) == (first == "the pages start first")):
            step(), its_anns()
        with db.connect() as c:
            storage.tidy_removed(c)
        _scan(), its_anns()

    def its_anns():
        assert not [p for p in finds(bob) if "diary" in p]
        for path in (f"{name}/Users{below}" for name in {"Media", *on.values()} for below in ("", "/Ann")):
            assert "diary" not in bob.get("/api/browse", params={"path": path}).text, path
        assert '"Ann"' not in bob.get("/api/browse", params={"path": config.HOMES_FOLDER}).text
    choose(volume2="Media", sdb="Work")
    _file("Users/Ann/diary.txt"), _file("Users/Ann/Party/plan.txt")
    assert cl.post("/api/fs/move", json={"folders": ["Users"], "to": "Media"}).json() == {"moved": 1, "errors": []}
    uid = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Bob")
    assert ann.post("/api/shared/folders", json={"path": "Media/Users/Ann/Party", "users": [uid]}).status_code == 200
    assert sorted(finds(bob)) == ["Media/Users/Ann/Party/plan.txt", "Media/two.txt", "Work/Users/Old/list.txt", "Work/stick.txt"]
    its_anns()

    if way == "taken off for a while":
        choose(sdb="Work")
        assert sorted(finds(ann)) == ["Work/Users/Old/list.txt", "Work/stick.txt"]
        _file("Media/Users/Ann/diary 2.txt")                # in the private folder that she has now
        r = cl.post("/api/storage/drives", json={"drives": [{"path": "/volume2", "name": "Films"}, {"path": "/mnt/sdb", "name": "Work"}]})
        assert r.status_code == 409 and "Move what's in Media/Users somewhere else first" in r.json()["detail"]
        its_anns()
        os.rename(_full("Media/Users/Ann/diary 2.txt"), _full("Work/two.txt")), _scan()
    now = "Work" if way == "names traded" else "Films"
    choose(volume2=now, sdb="Media" if way == "names traded" else "Work")
    assert ann.get("/api/me").json()["home"] == f"{now}/Users/Ann" and cl.get("/api/settings").json()["values"]["homes_folder"] == f"{now}/Users"
    assert {f"{now}/Users/Ann/diary.txt", f"{now}/Users/Ann/Party/plan.txt"} < set(finds(ann)) and f"{now}/Users/Ann/Party/plan.txt" in finds(bob)
    # and the same once more, as from the start
    choose(volume2="Drive 2", sdb="Work")
    assert "Drive 2/Users/Ann/diary.txt" in finds(ann) and config.HOMES_FOLDER == "Drive 2/Users"


# What changes something on an add-on's page: for an editor too (`can`, `canManage()`), or for the owner alone
OFFERED = [("recipes/web/recipes.ts", "can", "rcNew rcScan rcEdit rcDel mpSet"),
           ("household/web/inventory.ts", "can", "invNew invEdit"),
           ("household/web/upkeep.ts", "can", "upNew upStarter upDone upEdit upLogDel"),
           ("travel/web/travel.ts", "can", "trNew trEdit trKind trBkDel trFind trBkNew"),
           ("vehicles/web/vehicles.ts", "can", "vhNew vhEdit vhRemNew vhRemDel vhFind vhSvcNew vhSvcDel"),
           ("rentals/web/properties.ts", "can", "unitNew unitFind unitEdit"),
           ("rentals/web/properties.ts", "owner", "propNew propEdit")]


@pytest.mark.parametrize("page,who,acts", OFFERED)
def test_an_add_ons_page_offers_only_what_the_nas_lets_the_account_do(page, who, acts):
    """Viewers and editors can open these pages since 0.27. Add, Edit, Delete and Done stood there for an account that only looks
    as well, and Add a property for an editor: each took what was typed, and then said to ask the owner."""
    with open(os.path.join(ROOT, "addons", page), encoding="utf-8") as f:
        src = f.read()
    asks = re.compile(r"\b" + (r"can(Manage\(\))?" if who == "can" else r"owner\(\)") + r"( && [^?`]*)? \? `")
    for act in acts.split():
        at = src.index(f'data-act="{act}"')
        asked = [m.end() for m in asks.finditer(src, 0, at)]
        assert asked and "` : " not in src[asked[-1]:at], act


def test_what_the_nas_lets_an_account_do_on_an_add_ons_page():
    """The other side of it: what those buttons go by."""
    from onenas import accounts, rights
    reset_db()
    client(addons=("recipes", "household", "travel", "vehicles", "rentals"))
    may = lambda role, method, path: accounts.allowed({"id": 1, "name": "v", "role": role, "rights": frozenset(rights.adopt(role, ())[1]), "folders": []}, method, path)
    for path in ("/api/recipes", "/api/inventory", "/api/upkeep", "/api/trips", "/api/vehicles", "/api/properties"):
        assert may("viewer", "GET", path) and may("editor", "GET", path) and not may("viewer", "POST", path), path
        assert may("editor", "POST", path) == (path != "/api/properties"), path
    assert may("editor", "POST", "/api/properties/1/units") and not may("viewer", "POST", "/api/properties/1/units")
    # nor is Add a property among an editor's commands (Cmd+K)
    with open(os.path.join(ROOT, "addons/rentals/web/index.ts"), encoding="utf-8") as f:
        assert '() => go("properties", { add: 1 }), () => meRole() === "owner"]' in f.read()
