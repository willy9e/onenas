"""The last look before 0.27: who may see and do what. Accounts, locked folders, links, what's shared, signing in, and
every page that names files. Each test here failed before its fix."""
import os
import re

import pytest

from conftest import ROOT, TEST_PASSWORD, client, reset_db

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
