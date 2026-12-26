"""Side roads: a link, a rule, a file of settings, a folder moved with all that's in it. Each asks what the straight road asks."""
import json
import os

import pytest
from test_accounts_admin import nas  # noqa: F401


@pytest.fixture
def home(nas, monkeypatch):  # noqa: F811
    """A NAS where the folder that's organized has OneNAS's own folder in it, and its backups in another place."""
    root = nas.root
    for d in ("docker/onenas/state", "docker/onenas/postgres", "Copies/onenas", "Documents", "Shared"):
        (root / d).mkdir(parents=True)
    (root / "docker/onenas/.env").write_text("DB_PASSWORD=x")
    (root / "Copies/onenas/onenas-1.dump").write_text("everybody's sign-in details")
    monkeypatch.setenv("STATE_DIR", str(root / "docker/onenas/state"))
    monkeypatch.setenv("BACKUPS_MOUNT", str(root / "Copies/onenas"))
    for k, v in (("NAS_ROOT", "/vol"), ("APPDATA", "/vol/docker"), ("BACKUP_DIR", "/vol/Copies/onenas")):
        monkeypatch.setenv(k, v)
    return nas


OWN = ["docker/onenas", "docker/onenas/state", "docker/onenas/postgres", "docker/onenas/new", "Copies/onenas"]


def _tree(nas):  # noqa: F811
    return sorted(os.path.relpath(os.path.join(d, f), nas.root) for d, _, fs in os.walk(nas.root) for f in fs)


@pytest.mark.parametrize("who", ["Kim", "Boss", "owner"])
def test_nothing_goes_into_onenas_own_folder(home, who):
    t = home.api if who == "owner" else home.signin(who)
    i = home.file("Documents/docker-compose.override.yml")
    was = _tree(home)
    for at in OWN:
        said = [t.post("/api/fs/upload", params={"path": at, "name": "docker-compose.override.yml"}, content=b"services: {}"),
                t.post("/api/fs/folder", json={"path": at, "name": "x"}), t.post("/api/upload-links", json={"folder": at}), t.post("/api/phone", json={"name": "p", "folder": at})]
        assert all(r.status_code in (400, 403, 404) for r in said), (at, [r.text for r in said])
        r = t.post("/api/fs/move", json={"item_ids": [i], "to": at})
        assert r.status_code in (400, 403, 404) or r.json()["moved"] == 0
    assert _tree(home) == was


@pytest.mark.parametrize("who", ["Kim", "Boss", "owner"])
@pytest.mark.parametrize("folder", ["docker/onenas", "docker/onenas/state", "Copies/onenas", "docker", "Copies"])
def test_nor_does_it_go_anywhere(home, who, folder):
    """Also not along with the folder it's in: another could be made in its place."""
    t, was = home.api if who == "owner" else home.signin(who), _tree(home)
    for url, body in (("move", {"folders": [folder], "to": "Documents"}), ("trash", {"folders": [folder]}), ("rename", {"path": folder, "name": "Other"})):
        r = t.post(f"/api/fs/{url}", json=body)
        assert r.status_code in (400, 403, 404) or not (r.json().get("moved") or r.json().get("trashed")), (url, r.text)
    assert _tree(home) == was


def test_no_rule_or_link_from_before_puts_a_file_there(home):
    from onenas import db, organize
    i = home.file("Documents/docker-compose.override.yml")
    with db.connect() as c, pytest.raises(organize.MoveError):
        organize.move(c, "Documents/docker-compose.override.yml", "docker/onenas/docker-compose.override.yml", item_id=i)
    with pytest.raises(OSError):
        organize.make_dirs(str(home.root / "docker/onenas/inbox"))
    with pytest.raises(OSError):                  # an inbox that's there already
        organize.make_dirs(str(home.root / "docker/onenas/state"))
    assert os.path.exists(home.root / "Documents/docker-compose.override.yml")


def test_a_backup_isnt_for_reading(home):
    """Whatever is left out in Settings, which an Admin may change: nothing of OneNAS's own is listed or opened."""
    from onenas import config, db, scanner
    was = list(config.EXCLUDE)
    config.EXCLUDE[:] = [p for p in was if p != "docker"]
    try:
        home.file("Documents/a.txt")
        with db.connect() as c:
            scanner.scan(c)
            assert [r["path"] for r in c.execute("SELECT path FROM items ORDER BY path")] == ["Documents/a.txt"]
        for t in (home.admin, home.signin("Kim")):
            for at in ("docker/onenas", "Copies/onenas"):
                r = t.get("/api/browse", params={"path": at})
                assert r.status_code == 404 or not (r.json()["files"] or r.json()["folders"]), r.text
                assert t.post("/api/shares", json={"path": at}).status_code in (400, 403, 404)
    finally:
        config.EXCLUDE[:] = was


def test_a_folder_of_that_name_elsewhere_is_like_any_other(home):
    (home.root / "Work/onenas/state").mkdir(parents=True)
    assert home.admin.post("/api/fs/upload", params={"path": "Work/onenas", "name": "a.txt"}, content=b"x").status_code == 200
    assert home.admin.post("/api/fs/upload", params={"path": "docker", "name": "a.txt"}, content=b"x").status_code == 200
    assert home.admin.post("/api/fs/move", json={"folders": ["Work/onenas"], "to": "Documents"}).json()["moved"] == 1


# ---------------------------------------------------------------- upload links
def _link(t, folder):
    r = t.post("/api/upload-links", json={"folder": folder, "ask_name": False})
    return r.status_code, r.json().get("url", "").rsplit("/", 1)[-1]


def _send(nas, token):  # noqa: F811
    from fastapi.testclient import TestClient
    return TestClient(nas.api.app).put(f"/u/{token}/file", params={"name": "in.txt"}, content=b"hello").status_code


def test_an_upload_link_goes_only_where_its_maker_may_add(nas):  # noqa: F811
    for d in ("Shared", "Users/Ann/Trip"):
        (nas.root / d).mkdir(parents=True, exist_ok=True)
    nas.account("Ann"), nas.account("Vic", "viewer", ["ask", "share"])
    ann, kim, vic = (nas.signin(n) for n in ("Ann", "Kim", "Vic"))
    assert ann.post("/api/shared/folders", json={"path": "Users/Ann/Trip", "users": [nas.kim]}).status_code == 200
    assert _link(kim, "Users/Ann/Trip")[0] == 403 and _link(vic, "Shared")[0] == 403          # to look at, and no "Add files"
    assert not os.listdir(nas.root / "Shared") and not os.listdir(nas.root / "Users/Ann/Trip")
    made, token = _link(kim, "Shared")
    assert made == 200 and _send(nas, token) == 200
    # and for no longer than that
    assert nas.api.put(f"/api/accounts/{nas.kim}", json={"rights": ["share"]}).status_code == 200
    assert _send(nas, token) in (404, 409) and os.listdir(nas.root / "Shared") == ["in.txt"]
    [row] = nas.api.get("/api/upload-links").json()
    assert "stopped" in row and row["url"] is None
    assert nas.api.put(f"/api/accounts/{nas.kim}", json={"rights": ["share", "add"]}).status_code == 200
    assert _send(nas, token) == 200


# ---------------------------------------------------------------- locked folders, and an Admin
def test_no_file_or_list_tells_an_admin_of_a_locked_folder(nas):  # noqa: F811
    nas.file("Zvault/deed.txt"), nas.file("Shared/a.txt")
    nas.api.put("/api/settings", json={"files_offsite": ["Zvault", "Shared"], "exclude_folders": ["Zvault/tmp"]})
    for f in ("Zvault", "Shared"):
        assert nas.api.post("/api/automations", json={"name": f"In {f[0]}", "enabled": True, "match": {"folder": f}, "actions": {"notify": True}}).status_code == 200
        assert nas.api.post("/api/rules", json={"name": f"To {f[0]}", "field": "name", "match_type": "contains", "pattern": "deed", "target_folder": f}).status_code == 200
        nas.api.post("/api/saved", json={"name": f"For {f[0]}", "params": {"q": "x", "folder": f}})
    assert nas.api.post("/api/locked", json={"path": "Zvault"}).status_code == 200
    for t, there in ((nas.api, True), (nas.admin, False)):
        r = t.post("/api/config-backup/export", json={})
        assert r.status_code == 200 and ("Zvault" in r.text) == there and "Shared" in r.text and r.json()["format"]
        autos = t.get("/api/automations").json()
        assert [a["name"] for a in autos] == (["In Z", "In S"] if there else ["In S"])      # none with a hole in it, that would do more when it's saved
    for at in ("/api/rules", "/api/saved", "/api/phone", "/api/upload-links"):
        assert "Zvault" not in nas.admin.get(at).text, at


def test_whatever_a_locked_folder_is_called(nas):  # noqa: F811
    for name in ("Taxes (old)", "(IDs)", "Plain"):
        nas.file(f"{name}/deed.txt")
        assert nas.api.post("/api/shares", json={"path": name, "days": 7}).status_code == 200
        assert nas.api.post("/api/upload-links", json={"folder": name}).status_code == 200
        assert nas.api.post("/api/locked", json={"path": name}).status_code == 200
    seen = json.dumps(nas.admin.get("/api/activity").json())
    assert not [n for n in ("Taxes", "IDs", "Plain") if n in seen]


# ---------------------------------------------------------------- back and forth between versions
def test_a_role_given_on_an_older_version_leaves_a_limit_what_it_was(nas):  # noqa: F811
    from onenas import accounts, db
    with db.connect() as c:
        uid = c.execute("INSERT INTO users (name, pw_hash, role, folders) VALUES ('Lim', 'x', 'viewer', '{Shared}') RETURNING id").fetchone()["id"]
        accounts.reconcile(c)
        c.execute("UPDATE users SET role = 'editor' WHERE id = %s", (uid,))          # there it could only look all the same
        accounts.reconcile(c)
        assert c.execute("SELECT level, rights FROM users WHERE id = %s", (uid,)).fetchone() == {"level": "viewer", "rights": []}
