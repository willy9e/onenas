"""What an account may do depends on the file: anything in its own private folder, what its switches say elsewhere, and
nothing in what somebody shared from theirs. Every address that changes files is tried in each."""
import io
import os

import pytest
from conftest import client, reset_db

PW = "Probe-Horse-77-Long"
ALL = ("add", "organize", "delete", "share", "ask", "addons")
PLACES = ("Users/Bob", "Shared", "Users/Ann", "Users/Ann/Trip")          # the last one Ann shared with Bob


def _pdf(pages=2):
    import pikepdf
    pdf, out = pikepdf.new(), io.BytesIO()
    for _ in range(pages):
        pdf.add_blank_page()
    pdf.save(out)
    return out.getvalue()


@pytest.fixture
def nas(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from onenas import accounts, api, auth, config, db, files, organize
    reset_db()
    owner = client(("ai", "docedit"))
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))

    class Nas:
        root, ids = tmp_path, {}
        api = owner

        def account(self, name, on=(), folders=(), level="viewer", **more):
            from onenas import rights
            role, disabled = rights.legacy(level, on, folders, None, False)
            v = {"name": name, "pw_hash": auth.hash_password(PW), "level": level, "rights": list(on), "folders": list(folders), "role": role, "disabled": disabled, **more}
            with db.connect() as c:
                uid = c.execute(f"INSERT INTO users ({', '.join(v)}) VALUES ({', '.join(['%s'] * len(v))}) RETURNING id", list(v.values())).fetchone()["id"]
            (tmp_path / "Users" / name).mkdir(parents=True, exist_ok=True)
            return uid

        def give(self, uid, *on):
            with db.connect() as c:
                c.execute("UPDATE users SET rights = %s WHERE id = %s", (list(on), uid))

        def file(self, path, data=b"x", **k):
            full = tmp_path / path
            full.parent.mkdir(parents=True, exist_ok=True)
            full.write_bytes(data)
            ext = os.path.splitext(path)[1]
            from datetime import datetime, timezone
            st = full.stat()
            k = {"path": path, "name": full.name, "ext": ext, "size": st.st_size,
                 "mtime": datetime.fromtimestamp(st.st_mtime, timezone.utc), "status": "done", **k}
            with db.connect() as c:
                return c.execute(f"INSERT INTO items ({', '.join(k)}) VALUES ({', '.join(['%s'] * len(k))}) RETURNING id", list(k.values())).fetchone()["id"]

        def signin(self, name):
            auth.reset_limits()
            t = TestClient(api.app)
            assert t.post("/api/login", json={"name": name, "password": PW}).status_code == 200
            return t

        def state(self):
            with db.connect() as c:
                rows = [c.execute(f"SELECT * FROM {t} ORDER BY id").fetchall() for t in ("moves", "reminders", "shares", "folder_shares", "device_keys", "upload_links")]
                rows.append(c.execute("SELECT id, path, title, tags, category, locked, sensitive, pdf_lock FROM items ORDER BY id").fetchall())
            return rows, {os.path.join(d, f): open(os.path.join(d, f), "rb").read() for d, _, fs in os.walk(tmp_path) for f in fs}, sorted(d for d, _, _ in os.walk(tmp_path))
    n = Nas()
    n.ann, n.bob = n.account("Ann", ALL, level="editor"), n.account("Bob")
    for p in PLACES:
        n.ids[p] = n.file(f"{p}/a.pdf", _pdf(), title="A", pdf_lock=None)
    (tmp_path / "Inbox").mkdir()
    with db.connect() as c:
        c.execute("INSERT INTO folder_shares (path, user_id, from_who) VALUES ('Users/Ann/Trip', %s, %s)", (n.bob, f"user:{n.ann}"))
    return n


def _undoable(nas, place, trash=False):
    from onenas import accounts, db, organize
    i = nas.file(f"{place}/m.txt")
    with db.connect() as c:
        if trash:
            organize.quarantine(c, i)
        else:
            organize.move(c, f"{place}/m.txt", f"{place}/moved.txt", item_id=i, batch="b-" + place.replace("/", "-"))
        return c.execute("SELECT id, to_path, batch FROM moves ORDER BY id DESC LIMIT 1").fetchone()


def _reminder(nas, place):
    from onenas import db
    with db.connect() as c:
        return c.execute("INSERT INTO reminders (item_id, text, on_date) VALUES (%s, 'x', '2099-01-01') RETURNING id", (nas.ids[place],)).fetchone()["id"]


def _version(nas, place):
    from onenas import db, versions
    with db.connect() as c:
        it = c.execute("SELECT id, path, ext, hash, size, mtime FROM items WHERE id = %s", (nas.ids[place],)).fetchone()
        assert versions._keep_now(c, it)
        nas.pages = getattr(nas, "pages", 2) + 1            # another one each time
        (nas.root / place / "a.pdf").write_bytes(_pdf(nas.pages))
        return c.execute("SELECT max(id) AS id FROM file_versions").fetchone()["id"]


def _locked_pdf(nas, place):
    from onenas import db
    with db.connect() as c:
        c.execute("UPDATE items SET pdf_lock = 'ask' WHERE id = %s", (nas.ids[place],))
    return nas.ids[place]


def _page(nas, t):
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (300, 400), "white").save(out, "JPEG")
    r = t.post("/api/capture/page", content=out.getvalue()).json()
    return {"pages": [{"id": r["id"], "corners": r.get("corners") or [[0, 0], [299, 0], [299, 399], [0, 399]]}], "name": "Scan"}


# The switch it needs, and how to ask for it in a place. (method, address, body) or a function that asks
CHANGES = {
    "new folder": ("add", lambda n, t, p: t.post("/api/fs/folder", json={"path": p, "name": "New"})),
    "upload": ("add", lambda n, t, p: t.post("/api/fs/upload", params={"path": p, "name": "u.txt"}, content=b"hello")),
    "scan": ("add", lambda n, t, p: t.post("/api/capture/save", json={**_page(n, t), "folder": p})),
    "pdf save": ("add", lambda n, t, p: t.post("/api/pdf/save", json={"pages": [{"item": n.ids[p], "page": 0}], "folder": p, "name": "New"})),
    "pdf split": ("add", lambda n, t, p: t.post("/api/pdf/split", json={"item": n.ids[p], "every": 1})),
    "rename": ("organize", lambda n, t, p: t.post("/api/fs/rename", json={"item_id": n.ids[p], "name": "b.pdf"})),
    "rename folder": ("organize", lambda n, t, p: ((n.root / p / "Sub").mkdir(), t.post("/api/fs/rename", json={"path": p + "/Sub", "name": "Other"}))[1]),
    "move": ("organize", lambda n, t, p: ((n.root / p / "Sub").mkdir(), t.post("/api/fs/move", json={"item_ids": [n.ids[p]], "to": p + "/Sub"}))[1]),
    "edit": ("organize", lambda n, t, p: t.patch(f"/api/items/{n.ids[p]}", json={"title": "B"})),
    "tag": ("organize", lambda n, t, p: t.post("/api/items/bulk", json={"ids": [n.ids[p]], "add_tags": ["x"]})),
    "sensitive": ("organize", lambda n, t, p: t.post(f"/api/items/{n.ids[p]}/sensitive", json={"on": True})),
    "remind": ("organize", lambda n, t, p: t.post(f"/api/items/{n.ids[p]}/reminders", json={"text": "x", "on_date": "2099-01-01"})),
    "unremind": ("organize", lambda n, t, p: t.delete(f"/api/reminders/{n.made}")),
    "pdf password": ("organize", lambda n, t, p: t.post(f"/api/items/{n.made}/pdf-password", json={"skip": True})),
    "version": ("organize", lambda n, t, p: t.post(f"/api/items/{n.ids[p]}/versions/{n.made}/restore")),
    "pdf replace": ("organize", lambda n, t, p: t.post("/api/pdf/save", json={"pages": [{"item": n.ids[p], "page": 0}], "replace": n.ids[p]})),
    "tidy names": ("organize", lambda n, t, p: t.post("/api/rename/apply", json={"ids": [n.ids[p]], "pattern": "Doc {n}"})),
    "undo a move": ("organize", lambda n, t, p: t.post(f"/api/moves/{n.made['id']}/undo")),
    "undo a batch": ("organize", lambda n, t, p: t.post(f"/api/moves/batch/{n.made['batch']}/undo")),
    "trash": ("delete", lambda n, t, p: t.post("/api/fs/trash", json={"item_ids": [n.ids[p]]})),
    "put back": ("delete", lambda n, t, p: t.post("/api/trash/restore", json={"paths": [n.made["to_path"]]})),
    "undo a trash": ("delete", lambda n, t, p: t.post(f"/api/moves/{n.made['id']}/undo")),
}
BEFORE = {"unremind": _reminder, "pdf password": _locked_pdf, "version": _version, "undo a move": _undoable, "undo a batch": _undoable,
          "put back": lambda n, p: _undoable(n, p, True), "undo a trash": lambda n, p: _undoable(n, p, True)}
# answered with what couldn't be done, one by one
ONE_BY_ONE = {"tidy names": "skipped", "undo a batch": "skipped"}


def _try(nas, what, place, t):
    nas.made = BEFORE[what](nas, place) if what in BEFORE else None
    if what in ("rename folder", "move"):               # the folder it makes for itself isn't what's looked at
        (nas.root / place / "Sub").mkdir()
        (nas.root / place / "Sub").rmdir()
    before = nas.state()
    r = CHANGES[what][1](nas, t, place)
    if (sub := nas.root / place / "Sub").is_dir() and not any(sub.iterdir()):
        sub.rmdir()
    now = nas.state()
    return r, now != before


@pytest.mark.parametrize("what", CHANGES)
def test_an_own_folder_needs_no_switch_and_others_do(nas, what):
    bob = nas.signin("Bob")
    for place in PLACES[1:]:
        r, changed = _try(nas, what, place, bob)
        assert not changed, (place, r.status_code, r.text)
        assert place == "Users/Ann" or r.status_code in (403, 404) or r.json().get(ONE_BY_ONE.get(what, "")) or r.json().get("done") == 0, (place, r.text)
    r, changed = _try(nas, what, "Users/Bob", bob)
    assert r.status_code == 200 and changed, r.text


@pytest.mark.parametrize("what", CHANGES)
def test_the_switch_and_no_other_opens_it(nas, what):
    right = CHANGES[what][0]
    nas.give(nas.bob, *(set(ALL) - {right}))
    r, changed = _try(nas, what, "Shared", nas.signin("Bob"))
    assert not changed, r.text
    nas.give(nas.bob, *ALL)
    bob = nas.signin("Bob")
    for place in ("Users/Ann", "Users/Ann/Trip"):       # and none does, for what's private to somebody else
        r, changed = _try(nas, what, place, bob)
        assert not changed, (place, r.text)
    nas.give(nas.bob, right)
    r, changed = _again(nas, what, bob)
    assert r.status_code == 200 and changed, r.text


def _again(nas, what, t):
    """Once more in Shared, where a try that was refused has left what it's about."""
    if what in ("undo a move", "undo a batch", "put back", "undo a trash"):
        from onenas import db
        for f in ("m.txt", "moved.txt"):
            (nas.root / "Shared" / f).unlink(missing_ok=True)
        with db.connect() as c:
            c.execute("DELETE FROM items WHERE path LIKE 'Shared/m%%'")
            c.execute("DELETE FROM moves")
    return _try(nas, what, "Shared", t)


def test_moving_needs_both_ends(nas):
    nas.give(nas.bob, "organize")
    bob = nas.signin("Bob")
    (nas.root / "Shared/In").mkdir()
    for item, to in ((nas.ids["Shared"], "Users/Ann/Trip"), (nas.ids["Users/Ann/Trip"], "Shared/In"), (nas.ids["Users/Ann/Trip"], "Users/Bob")):
        before = nas.state()
        assert bob.post("/api/fs/move", json={"item_ids": [item], "to": to}).status_code in (403, 404), to
        assert nas.state() == before
    assert bob.post("/api/fs/move", json={"item_ids": [nas.ids["Users/Bob"]], "to": "Shared/In"}).json()["moved"] == 1
    nas.give(nas.bob)
    bob = nas.signin("Bob")
    assert bob.post("/api/fs/move", json={"item_ids": [nas.ids["Shared"]], "to": "Users/Bob"}).status_code == 403


def test_a_mixed_choice_does_what_it_may(nas):
    bob = nas.signin("Bob")
    ids = [nas.ids["Users/Bob"], nas.ids["Shared"]]
    assert bob.post("/api/items/bulk", json={"ids": ids, "add_tags": ["x"]}).json()["updated"] == 1
    r = bob.post("/api/fs/trash", json={"item_ids": ids}).json()
    assert r["trashed"] == 1 and len(r["errors"]) == 1 and (nas.root / "Shared/a.pdf").exists()


def test_kept_to_a_folder(nas):
    """A contributor adds to its folder and nowhere else; what it deletes with the switch for that, it can put back."""
    nas.account("Cat", ("add", "ask"), ["Shared"], "contributor")
    cat = nas.signin("Cat")
    up = lambda t, path: t.post("/api/fs/upload", params={"path": path, "name": "c.txt"}, content=b"x").status_code
    assert up(cat, "Shared") == 200 and up(cat, "Users/Cat") == 200
    assert {p: up(cat, p) for p in ("Inbox", "", "Users/Ann", "Users/Bob")} == {p: 404 for p in ("Inbox", "", "Users/Ann", "Users/Bob")}
    assert cat.post("/api/fs/trash", json={"item_ids": [nas.ids["Shared"]]}).status_code == 403
    nas.account("Dee", ("delete",), ["Shared"])
    dee = nas.signin("Dee")
    assert dee.post("/api/fs/trash", json={"item_ids": [nas.ids["Shared"]]}).json()["trashed"] == 1
    [gone] = dee.get("/api/trash").json()["items"]
    assert dee.post("/api/trash/restore", json={"paths": [gone["path"]]}).json()["restored"] == 1


def test_a_scan_goes_where_it_may(nas):
    """Without a folder it's for the inbox, or for the account's own folder when it adds no files elsewhere."""
    bob = nas.signin("Bob")
    assert bob.post("/api/capture/save", json=_page(nas, bob)).json()["path"].startswith("Users/Bob/")
    nas.give(nas.bob, "add")
    bob = nas.signin("Bob")
    assert not bob.post("/api/capture/save", json=_page(nas, bob)).json()["path"].startswith("Users/Bob/")


def test_a_phone_sends_where_its_account_may(nas):
    from fastapi.testclient import TestClient
    from onenas import api
    bob = nas.signin("Bob")
    assert bob.get("/api/phone").json()["folder"] == "Users/Bob"
    assert bob.post("/api/phone", json={"folder": "Shared"}).status_code == 403
    nas.give(nas.bob, "add")
    bob = nas.signin("Bob")
    key = bob.post("/api/phone", json={"folder": "Shared"}).json()["key"]
    send = lambda: TestClient(api.app).post("/api/send", params={"name": "p.txt"}, headers={"Authorization": f"Bearer {key}"}, content=b"x").status_code
    assert send() == 200
    nas.give(nas.bob)
    assert send() == 403


def test_passing_on_needs_the_switch(nas):
    from onenas import db
    bob, cat = nas.signin("Bob"), nas.account("Cat")
    share = lambda t, path: t.post("/api/shared/folders", json={"path": path, "users": [cat]}).status_code
    (nas.root / "Users/Bob/Own").mkdir()
    assert share(bob, "Users/Bob/Own") == 200
    assert share(bob, "Shared") == 403 and share(bob, "Users/Ann/Trip") == 403
    album = lambda t, *ids: t.post("/api/albums", json={"name": "A", "items": list(ids)}).json()["id"]
    give = lambda t, a: t.put(f"/api/albums/{a}/share", json={"users": [cat]}).status_code
    mine, mixed = album(bob, nas.ids["Users/Bob"]), album(bob, nas.ids["Users/Bob"], nas.ids["Shared"])
    assert give(bob, mine) == 200 and give(bob, mixed) == 403
    assert bob.put(f"/api/albums/{mine}", json={"add": [nas.ids["Shared"]]}).status_code == 403       # it's shared already
    nas.give(nas.bob, "share")
    bob = nas.signin("Bob")
    assert share(bob, "Shared") == 200 and give(bob, mixed) == 200 and share(bob, "Users/Ann/Trip") == 403
    nas.give(nas.bob)                                    # what was shared stays, and can be ended
    bob = nas.signin("Bob")
    with db.connect() as c:
        got = {r["path"]: r["id"] for r in c.execute("SELECT id, path FROM folder_shares WHERE user_id = %s", (cat,))}
    assert set(got) == {"Shared", "Users/Bob/Own"}
    assert bob.put(f"/api/albums/{mixed}", json={"name": "B"}).status_code == 200 and give(bob, mixed) == 200
    assert bob.put(f"/api/albums/{mixed}/share", json={"users": []}).status_code == 200
    assert bob.delete(f"/api/shared/folders/{got['Shared']}").status_code == 200


def test_a_link_stops_with_the_switch(nas):
    from fastapi.testclient import TestClient
    from onenas import api
    nas.give(nas.bob, "share")
    bob = nas.signin("Bob")
    url = bob.post("/api/shares", json={"item_id": nas.ids["Shared"], "days": 1}).json()["url"]
    look = lambda: TestClient(api.app).get("/s/" + url.rsplit("/s/", 1)[1]).status_code
    assert look() == 200
    nas.give(nas.bob)
    assert look() == 404
    bob = nas.signin("Bob")
    [s] = bob.get("/api/shares").json()
    assert bob.post(f"/api/shares/{s['id']}/end").status_code == 200          # to end one needs no switch


@pytest.mark.parametrize("lost", ["switch", "ended", "deleted"])
def test_an_open_document_isnt_saved_once_the_right_is_gone(nas, lost, monkeypatch):
    from datetime import date, timedelta
    from fastapi.testclient import TestClient
    from onenas import api, db
    from addon_docedit import docedit
    monkeypatch.setattr(docedit, "secret", lambda: "s" * 32)
    monkeypatch.setattr(docedit, "_fetch_edited", lambda url: b"new words")
    i = nas.file("Shared/w.docx", b"old words")
    nas.give(nas.bob, "organize")
    bob = nas.signin("Bob")
    cfg = bob.get(f"/api/docedit/config/{i}").json()
    assert cfg["editable"]
    url = cfg["config"]["editorConfig"]["callbackUrl"].replace(docedit.SELF, "")

    def save():
        said = {"key": cfg["config"]["document"]["key"], "status": 6, "url": "http://x/office/cache/f.docx", "users": [str(nas.bob)]}
        return TestClient(api.app).post(url, json={**said, "token": docedit.jwt_sign(said)}).json()["error"]
    with db.connect() as c:
        if lost == "switch":
            c.execute("UPDATE users SET rights = '{}' WHERE id = %s", (nas.bob,))
        elif lost == "ended":
            c.execute("UPDATE users SET ends_on = %s WHERE id = %s", (date.today() - timedelta(days=1), nas.bob))
        else:
            c.execute("DELETE FROM users WHERE id = %s", (nas.bob,))
    assert save() == 1 and (nas.root / "Shared/w.docx").read_bytes() == b"old words"
    if lost != "deleted":
        with db.connect() as c:
            c.execute("UPDATE users SET rights = '{organize}', ends_on = NULL WHERE id = %s", (nas.bob,))
        assert save() == 0 and (nas.root / "Shared/w.docx").read_bytes() == b"new words"


def test_somebody_who_looks_doesnt_open_it_for_changing(nas, monkeypatch):
    from addon_docedit import docedit
    monkeypatch.setattr(docedit, "secret", lambda: "s" * 32)
    ids = {p: nas.file(f"{p}/w.docx", b"words") for p in ("Users/Bob", "Shared", "Users/Ann/Trip")}
    bob = nas.signin("Bob")
    assert {p: bob.get(f"/api/docedit/config/{i}").json()["editable"] for p, i in ids.items()} == {"Users/Bob": True, "Shared": False, "Users/Ann/Trip": False}
    assert bob.post(f"/api/docedit/convert/{nas.file('Shared/old.doc')}").status_code == 403


def test_asking_for_a_change_needs_the_switch_for_it(nas):
    from onenas import db
    with db.connect() as c:
        c.execute("UPDATE items SET text_content = 'garden', title = 'garden' WHERE id = ANY(%s)", ([nas.ids["Shared"], nas.ids["Users/Bob"]],))
    nas.give(nas.bob, "ask")
    bob = nas.signin("Bob")
    ask = {"text": "tag garden as plants"}
    plan = bob.post("/api/ask/plan", json=ask)
    assert plan.status_code == 200, plan.text
    if plan.json()["action"]:
        assert plan.json()["action"]["ids"] == [nas.ids["Users/Bob"]]
    r = bob.post("/api/ask/apply", json={**ask, "ids": [nas.ids["Shared"]]})
    with db.connect() as c:
        assert not c.execute("SELECT tags FROM items WHERE id = %s", (nas.ids["Shared"],)).fetchone()["tags"], r.text


def test_every_file_address_asks(monkeypatch, nas):
    """An address that the table leaves to the files (rights.TABLE) and that never asks would be open to everybody."""
    import inspect
    from onenas import api, rights
    asks = ("accounts.need(", "accounts.may(", "accounts.why_not(")
    helpers = {"replace(": "pdf", "save_new(": "pdf", "_goes_back": "trash", "plan(c": "rename", "undo_batch(": "rename", "_yours(": "ask", "_target(": "ask"}
    silent = []
    for r in api.app.routes:
        for m in getattr(r, "methods", None) or ():
            need = rights.need_for(m, __import__("re").sub(r"\{[^}]*\}", "7", r.path))
            if need and need.kind == "file":
                src = inspect.getsource(r.endpoint)
                if not any(a in src for a in (*asks, *helpers)):
                    silent.append(f"{m} {r.path}")
    assert not silent
