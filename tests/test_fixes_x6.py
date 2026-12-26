"""Fixes to what leaves the NAS to somebody who shouldn't have it: files a browser would run as a page,
the folders the AI is told of, mail subjects, what a browser keeps after signing out, marked pictures."""
import io
import os
import shutil
import zipfile
from datetime import datetime, timezone

import pytest

from conftest import ROOT, TEST_PASSWORD, client, reset_db

OTHER = "Another-Strong-Pass-88"


def _sweep():
    """What these tests put under the data folder (and the home folders other tests left there)."""
    from onenas import config
    for n in os.listdir(config.DATA_ROOT) if os.path.isdir(config.DATA_ROOT) else []:
        if n.startswith(("X6", "Users", "_to_delete", ".onenas-versions")):
            shutil.rmtree(os.path.join(config.DATA_ROOT, n), ignore_errors=True)


@pytest.fixture()
def cl():
    reset_db()
    _sweep()
    yield client(addons=())
    _sweep()


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _file(rel, body=b"x", **cols):
    """A file on the NAS and in the index, as a scan and the reader would leave it."""
    from onenas import db, extract
    full = _full(rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(body)
    st = os.stat(full)
    cols = {"path": rel, "name": os.path.basename(rel), "ext": os.path.splitext(rel)[1].lower() or None, "size": st.st_size, "status": "done",
            "mtime": datetime.fromtimestamp(st.st_mtime, timezone.utc), "hash": extract.file_hash(full, st.st_size), **cols}
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id", list(cols.values())).fetchone()["id"]


# ---------------------------------------------------------------- files a browser would run as a page
PAGE = b"<script xmlns='http://www.w3.org/1999/xhtml'>alert(document.domain)</script>"


def test_a_file_a_browser_would_run_is_only_ever_saved(cl):
    """The rule went by the end of the name, and what the browser is told by all of it: page.html.gz went out as a
    web page to be shown, and the scripts in it would have run as whoever opened it."""
    from onenas import db, versions
    saved = {"page.html.gz": "text/html", "page.HTML.bz2": "text/html", "drawing.svgz": "image/svg+xml", "logo.svg.gz": "image/svg+xml",
             "sheet.xsl": "application/", "graph.rdf": "application/", "code.mjs": "text/javascript", "a.html": "text/html", "b.svg": "image/svg+xml"}
    shown = {"lease.pdf": "application/pdf", "notes.txt": "text/plain", "table.csv.gz": "text/csv", "photo.jpg": "image/jpeg", "clip.mp4": "video/mp4"}
    odd = {"aa:page.html?x.txt": ""}                # what this one is told to be depends on the Python: a page, or text
    ids = {n: _file(f"X6/Shared/{n}", PAGE) for n in (*saved, *shown, *odd)}
    aid = cl.post("/api/albums", json={"name": "Trip", "items": list(ids.values())}).json()["id"]
    link = cl.post("/api/shares", json={"path": "X6/Shared", "days": 1}).json()["url"].split("/s/")[1]
    with db.connect() as c:
        for i in ids.values():
            assert versions.save_current(c, c.execute("SELECT * FROM items WHERE id = %s", (i,)).fetchone())
    kept = {n: cl.get(f"/api/items/{i}/versions").json()[0]["id"] for n, i in ids.items()}

    def ask(name, url, as_it_is=True, **params):
        r = cl.get(url, params=params)
        assert r.status_code == 200 and r.content == PAGE and r.headers["x-content-type-options"] == "nosniff", (url, r.headers)
        how, told = r.headers["content-disposition"].split(";")[0], r.headers["content-type"]
        if as_it_is:
            assert told.startswith({**saved, **shown, **odd}[name]), (url, name, told)
        if name in odd:
            assert how == ("attachment" if told.startswith("text/html") else "inline"), (url, name, told, how)
        else:
            assert how == ("attachment" if name in saved else "inline"), (url, name, told, how)
    for name, i in ids.items():
        ask(name, f"/api/file/{i}")
        ask(name, f"/api/albums/{aid}/file/{i}")
        ask(name, f"/s/{link}/f/{i}")
        if name not in odd:
            ask(name, f"/api/items/{i}/versions/{kept[name]}/file", as_it_is=False)        # sent as the ending it was kept under
    # and in a locked folder
    assert cl.post("/api/locked", json={"path": "X6/Shared"}).status_code == 200
    assert cl.post("/api/locked/open", json={"password": TEST_PASSWORD}).status_code == 200
    for name in (*saved, *shown):
        ask(name, "/api/locked/file", path=f"X6/Shared/{name}")


def test_a_comics_page_is_a_picture_whatever_its_name_says(cl):
    """The same in the reader: the end of its name makes a file in a comic a page of it, and it was sent as what the whole name says."""
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("1.jpg", b"one")
        z.writestr("aa:page.svg?2.jpg", b"<svg xmlns='http://www.w3.org/2000/svg' onload='alert(1)'/>")
        z.writestr("3.PNG", b"three")
    i = _file("X6/comic.cbz", b.getvalue())
    told = [cl.get(f"/api/library/comic/{i}/{n}").headers["content-type"] for n in range(3)]
    assert sorted(told) == ["image/jpeg", "image/jpeg", "image/png"], told


# ---------------------------------------------------------------- the Document editor's save
@pytest.fixture()
def ed(cl, monkeypatch, tmp_path):
    monkeypatch.setenv("STATE_DIR", str(tmp_path))
    return client(addons=("docedit",))


def _editor_saves(ed, monkeypatch, item_id, data):
    """What the editor's server does when a document it has open is saved: it says so, and OneNAS fetches it there."""
    from addon_docedit import docedit
    cfg = ed.get(f"/api/docedit/config/{item_id}").json()["config"]
    monkeypatch.setattr(docedit, "_fetch_edited", lambda url: data)
    said = {"key": cfg["document"]["key"], "status": 6, "url": "http://x/office/cache/files/out.txt", "users": ["owner"]}
    return ed.post(cfg["editorConfig"]["callbackUrl"].replace(docedit.SELF, ""), json={**said, "token": docedit.jwt_sign(said)})


def _kept(cl, item_id):
    return sorted(cl.get(f"/api/items/{item_id}/versions/{v['id']}/file").content for v in cl.get(f"/api/items/{item_id}/versions").json())


def test_the_document_editor_keeps_a_file_onenas_hasnt_read_again_yet(ed, monkeypatch):
    from onenas import db, scanner, versions
    doc = _file("X6/Docs/plan.txt", b"first draft")
    with db.connect() as c:
        assert versions.run_batch(c) == 1
        open(_full("X6/Docs/plan.txt"), "wb").write(b"second draft, written over the share")
        scanner.scan(c, sub="X6/Docs")                  # seen to have changed, and not read again yet: no checksum
        assert c.execute("SELECT hash, status FROM items WHERE id = %s", (doc,)).fetchone() == {"hash": None, "status": "new"}
    assert _editor_saves(ed, monkeypatch, doc, b"third draft, from the editor").json() == {"error": 0}
    assert open(_full("X6/Docs/plan.txt"), "rb").read() == b"third draft, from the editor"
    assert _kept(ed, doc) == [b"first draft", b"second draft, written over the share"]


def test_the_document_editor_doesnt_write_over_a_file_it_couldnt_keep(ed, monkeypatch):
    from onenas import versions
    doc = _file("X6/Docs/plan.txt", b"an afternoon's work")
    now = lambda: (open(_full("X6/Docs/plan.txt"), "rb").read(), os.listdir(_full("X6/Docs")))

    def full_disk(*a):
        raise OSError(28, "No space left on device")
    for cant in (full_disk, lambda *a: False):          # False: it's being written at this very moment
        monkeypatch.setattr(versions, "_save_object", cant)
        assert _editor_saves(ed, monkeypatch, doc, b"edited").json() == {"error": 1}        # the editor says it couldn't save
        assert now() == (b"an afternoon's work", ["plan.txt"])
        monkeypatch.undo()
    # and when it can again, it does
    assert _editor_saves(ed, monkeypatch, doc, b"edited").json() == {"error": 0}
    assert now() == (b"edited", ["plan.txt"]) and _kept(ed, doc) == [b"an afternoon's work"]


def test_a_save_of_the_document_editor_that_fails_leaves_nothing_behind(ed, monkeypatch):
    """What was written of it stayed beside the document under a hidden name, which scans skip: nobody would ever
    have seen it, or cleared it."""
    from addon_docedit import docedit
    from onenas import db
    doc = _file("X6/Docs/plan.txt", b"as it was")
    real = os.replace

    def replace(src, dst, **k):
        if os.path.basename(src).startswith(".onenas-edit-"):
            raise OSError(28, "No space left on device")
        return real(src, dst, **k)
    monkeypatch.setattr(os, "replace", replace)
    with db.connect() as c, pytest.raises(OSError):
        docedit.save_bytes(c, doc, b"edited")
    assert os.listdir(_full("X6/Docs")) == ["plan.txt"] and open(_full("X6/Docs/plan.txt"), "rb").read() == b"as it was"
    assert _editor_saves(ed, monkeypatch, doc, b"edited").json() == {"error": 1}
    said = [a["detail"] for a in ed.get("/api/activity").json()["rows"] if a["kind"] == "edit"]
    assert said[0] == "Couldn't save X6/Docs/plan.txt from the document editor: No space left on device. The file is as it was"


# ---------------------------------------------------------------- where files are suggested to go
BILL = "Piedmont Power. Your electric bill for March 2026. Energy charge 1,012 kWh. Total amount due $131.60 by April 3, 2026."


def _folder(rel):
    os.makedirs(_full(rel), exist_ok=True)


def _account(cl, name, role="editor", **more):
    assert cl.post("/api/accounts", json={"name": name, "password": OTHER, "role": role, **more}).status_code == 200
    return next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == name)


def _signin(name):
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


def _suggest(item_id, to, confidence=0.95, reason="It looks like it belongs there"):
    from onenas import db
    with db.connect() as c:
        return c.execute("INSERT INTO suggestions (item_id, from_path, to_path, reason, confidence) SELECT id, path, %s, %s, %s FROM items WHERE id = %s RETURNING id",
                         (to, reason, confidence, item_id)).fetchone()["id"]


def _waiting():
    """What waits in Review: each file, and where it would go."""
    from onenas import db
    with db.connect() as c:
        return {r["from_path"]: r["to_path"] for r in c.execute("SELECT from_path, to_path FROM suggestions WHERE status = 'pending' ORDER BY id")}


def test_the_ai_hears_of_no_locked_or_private_folder_and_none_is_suggested(cl, monkeypatch):
    from onenas import config, db, meaning, reading, scanner
    cl = client(addons=("ai",))
    from addon_ai import ollama
    for rel in ("X6/Bills", "X6Vault/Inner", "Users/Dad/Bills", "Users/Mom/Bills"):
        _folder(rel)
    folders = scanner.list_folders(limit=10 ** 6)       # the worker's list, from its last scan (other tests leave folders too)
    assert {"X6/Bills", "X6Vault", "X6Vault/Inner", "Users", "Users/Dad", "Users/Mom"} <= set(folders)
    told, says = {}, {}

    def classify(item, places):
        told[item["path"]] = list(places)
        return {"summary": "A power bill.", "title": "Power bill", "doc_type": "bill", "correspondent": "Piedmont Power", "amount": None, "doc_date": None, "expires": None,
                "category": None, "tags": [], "suggested_folder": says[item["path"]], "suggested_name": "", "confidence": 0.95, "reason": "It's a bill"}
    monkeypatch.setattr(ollama, "classify", classify)
    monkeypatch.setattr(ollama, "embed", lambda t, kind="document": [0.1] * config.EMBED_DIM)
    monkeypatch.setattr(meaning, "ready", lambda: False)

    def read(**answers):
        """Files that came in, and the folder the AI says for each."""
        for where, (rel, folder) in answers.items():
            says[rel] = folder
            _file(rel, status="extracted", text_content=BILL)
        with db.connect() as c:
            assert reading.process_batch(c, folders, 9) == len(answers)
        return {where: _waiting().get(rel) for where, (rel, folder) in answers.items()}

    # nobody but the owner has an account: Users is a folder like the others
    assert read(there=("X6/Post/power january.pdf", "Users/Dad/Bills")) == {"there": "Users/Dad/Bills/power january.pdf"}
    assert told["X6/Post/power january.pdf"] == folders

    for name in ("Dad", "Mom"):
        _account(cl, name)
    assert cl.post("/api/locked", json={"path": "X6Vault"}).status_code == 200         # after that scan: it's on the list still
    got = read(locked=("X6/Post/power february.pdf", "X6Vault/Inner"), private=("X6/Post/power march.pdf", "Users/Dad/Bills"), top=("X6/Post/power april.pdf", "Users"),
               shared=("X6/Post/power may.pdf", "X6/Bills"),
               out=("Users/Dad/Post/power june.pdf", "X6/Bills"), hers=("Users/Dad/Post/power july.pdf", "Users/Mom/Bills"), own=("Users/Dad/Post/power august.pdf", "Users/Dad/Bills"))
    assert got == {"locked": None, "private": None, "top": None, "shared": "X6/Bills/power may.pdf",
                   "out": None, "hers": None, "own": "Users/Dad/Bills/power august.pdf"}
    rest = [f for f in folders if not f.startswith(("X6Vault", "Users"))]
    assert "X6/Bills" in rest and told["X6/Post/power may.pdf"] == rest
    # of a private file it's told of the folders in that private one, which it's never filed out of
    assert told["Users/Dad/Post/power june.pdf"] == ["Users/Dad", "Users/Dad/Bills", "Users/Dad/Post"]


def test_the_list_for_the_ai_is_made_without_places_that_arent_for_filing(cl, monkeypatch, tmp_path):
    """The locked folders, which can hold more folders than the list has room for, the NAS's own at the top of a volume,
    and the main folder where it turns up again inside one: its locked and private folders would be named there."""
    import inspect
    import json

    from onenas import config, db, scanner, storage, worker
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    for rel in ("X6/Bills", "X6Vault/Inner", "X6Vol/Shared", "X6Vol/@kvm", "X6Vol/Main/Taxes"):
        _folder(rel)
    monkeypatch.setattr(storage, "configured", lambda conn: [{"path": "/volume9", "name": "X6Vol"}])
    with db.connect() as c:
        db.set_state(c, "locked_folders", json.dumps(["X6Vault"]))
        db.set_state(c, "main_twice", json.dumps(["X6Vol/Main"]))
        assert scanner.filing_folders(c) == ["X6", "X6/Bills", "X6Vol", "X6Vol/Shared"]
    assert "_folders[:] = scanner.filing_folders(conn)" in inspect.getsource(worker.main)


def test_a_rule_or_an_automation_may_still_name_a_private_folder(cl):
    from onenas import automations, db, rules
    for rel in ("X6/Bills", "X6Vault/Inner", "Users/Dad/Bills"):
        _folder(rel)
    _account(cl, "Dad")
    made = lambda pattern, folder: cl.post("/api/rules", json={"name": "r", "field": "name", "match_type": "contains", "pattern": pattern, "target_folder": folder}).json()["id"]
    water = made("water", "X6Vault/Inner")              # from before the folder was locked: after, such a rule is refused (test_fixes_y1.py)
    assert cl.post("/api/locked", json={"path": "X6Vault"}).status_code == 200
    ids = {n: _file(f"X6/Post/{n}.pdf", text_content=BILL) for n in ("electric bill", "water bill", "gas bill", "phone bill")}
    rule = lambda rid: cl.post(f"/api/rules/{rid}/apply").json()["suggested"]
    assert rule(made("electric", "Users/Dad/Bills")) == 1 and rule(water) == 0      # Review can't move a file into that one
    assert _waiting() == {"X6/Post/electric bill.pdf": "Users/Dad/Bills/electric bill.pdf"}
    rules.invalidate()

    def automation(pattern, folder, item_id, **more):
        a = {"name": "a", "match": {"field": "name", "pattern": pattern}, "actions": {"folder": folder, **more}}
        aid = cl.post("/api/automations", json=a).json()["id"]
        cl.post(f"/api/automations/{aid}/existing")
        with db.connect() as c:
            assert automations.next_batch(c) == 1
            return c.execute("SELECT path FROM items WHERE id = %s", (item_id,)).fetchone()["path"], next(x["recent"][0]["said"] for x in cl.get("/api/automations").json() if x["id"] == aid)
    # one that moves files by itself goes on doing so, into a locked folder too; one that asks first can't
    assert automation("gas", "X6Vault/Inner", ids["gas bill"]) == ("X6Vault/Inner/gas bill.pdf", "moved to X6Vault/Inner")
    path, said = automation("phone", "X6Vault/Inner", ids["phone bill"], review=True)
    assert path == "X6/Post/phone bill.pdf" and "X6/Post/phone bill.pdf" not in _waiting() and "locked" in said
    assert automation("phone", "Users/Dad/Bills", ids["phone bill"], review=True) == ("X6/Post/phone bill.pdf", "a move waiting in Review")
    assert _waiting()["X6/Post/phone bill.pdf"] == "Users/Dad/Bills/phone bill.pdf"


def test_the_list_of_rules_names_no_folder_that_isnt_there_for_the_account(cl):
    """Every account that isn't kept to some folders may read the rules, a look-only one too. By the folders they file
    into it learned what the locked ones are called, and the ones in everybody's private folder."""
    folders = ("X6/Bills", "X6Vault/Inner", "Users/Dad/Bills", "Users/Mom/Taxes")
    for rel in folders:
        _folder(rel)
    _account(cl, "Dad", "viewer"); _account(cl, "Mom")
    for n, folder in enumerate((*folders, "")):
        assert cl.post("/api/rules", json={"name": f"rule {n}", "pattern": f"number {n}", "add_tags": ["x6"], "target_folder": folder}).status_code == 200
    assert cl.post("/api/locked", json={"path": "X6Vault"}).status_code == 200
    told = lambda who: [r["target_folder"] or "" for r in who.get("/api/rules").json()]
    assert told(cl) == [*folders, ""]
    assert told(_signin("Dad")) == ["X6/Bills", "Users/Dad/Bills", ""] and told(_signin("Mom")) == ["X6/Bills", "Users/Mom/Taxes", ""]
    assert not any(word in _signin("Dad").get("/api/rules").text for word in ("X6Vault", "Inner", "Taxes"))


def test_nothing_is_filed_by_itself_into_a_folder_since_locked(cl, monkeypatch):
    from onenas import config, db, intake, organize
    monkeypatch.setattr(config, "AUTO_FILE", True)
    monkeypatch.setattr(config, "INBOX_FOLDER", "X6/Inbox")
    for rel in ("X6/Bills", "X6Vault/Inner", "Users/Dad/Bills"):
        _folder(rel)
    _account(cl, "Dad")
    ids = [_file(f"X6/Inbox/{n}") for n in ("a.pdf", "b.pdf", "c.pdf", "d.pdf", "e.pdf")]
    here = lambda: sorted(os.listdir(_full("X6/Inbox")))

    # suggestions into a folder go when it's locked, but not one that's being carried out at that very moment
    _suggest(ids[0], "X6Vault/Inner/a.pdf"); busy = _suggest(ids[1], "X6Vault/b.pdf"); _suggest(ids[2], "X6/Bills/c.pdf")
    with db.connect() as c, organize._deciding(c, busy):
        assert cl.post("/api/locked", json={"path": "X6Vault"}).status_code == 200
    assert _waiting() == {"X6/Inbox/b.pdf": "X6Vault/b.pdf", "X6/Inbox/c.pdf": "X6/Bills/c.pdf"}

    # those from before the update wait for a person, also the AI's into somebody's private folder; a rule's go
    _suggest(ids[3], "Users/Dad/Bills/d.pdf"); _suggest(ids[4], "Users/Dad/Bills/e.pdf", 1.0, "Rule: Dad's bills")
    with db.connect() as c:
        assert intake.auto_file(c) == 2
    assert here() == ["a.pdf", "b.pdf", "d.pdf"] and os.listdir(_full("X6Vault")) == ["Inner"] and os.listdir(_full("Users/Dad/Bills")) == ["e.pdf"]
    assert _waiting() == {"X6/Inbox/b.pdf": "X6Vault/b.pdf", "X6/Inbox/d.pdf": "Users/Dad/Bills/d.pdf"}


def test_without_an_ai_private_folders_are_left_out_too(cl, monkeypatch):
    """Files are filed the way the ones most like them are, and music by its tags: neither into a private folder nor
    out of one. Dad's voice memos would have been for everybody to hear after one "Approve all"."""
    from onenas import config, db, meaning, music, reading
    monkeypatch.setattr(config, "OLLAMA_URL", "")
    monkeypatch.setattr(config, "INBOX_FOLDER", "X6/Inbox")
    monkeypatch.setattr(meaning, "ready", lambda: True)
    monkeypatch.setattr(meaning, "vector", lambda text, kind="document": [0.1] * config.EMBED_DIM)
    _account(cl, "Dad")
    vec = str([0.1] * config.EMBED_DIM)
    for n in range(4):
        _file(f"Users/Dad/Bills/power {n} of his.pdf", doc_type="bill", correspondent="Piedmont Power", embedding=vec)

    def comes_in(name):
        rel = f"X6/Inbox/{name}.pdf"
        _file(rel, status="extracted", text_content=BILL)
        with db.connect() as c:
            assert reading.process_batch(c, []) == 1
        return _waiting().get(rel)
    assert comes_in("power for march") is None
    for n in range(3):
        _file(f"X6/Bills/power {n} of ours.pdf", doc_type="bill", correspondent="Piedmont Power", embedding=vec)
    assert comes_in("power for april") == "X6/Bills/power for april.pdf"

    memo, song = _file("Users/Dad/Memos/doctor.m4a"), _file("X6/Downloads/song.mp3")
    tags = {"Artist": "The Band", "Album": "First", "Title": "Song", "Track": "1"}
    with db.connect() as c:
        row = lambda i: c.execute("SELECT id, path, name, mtime FROM items WHERE id = %s", (i,)).fetchone()
        assert music.suggest(c, row(memo), {}) is None and music.suggest(c, row(memo), tags) is None
        assert music.suggest(c, row(song), tags) and _waiting()["X6/Downloads/song.mp3"] == "Music/The Band/First/01 Song.mp3"


def test_the_music_folder_in_settings_may_be_a_private_one(cl, monkeypatch):
    """The owner named it, as a rule names its folder: everybody's music may go there, but no one else's private music."""
    from onenas import config, db, music
    _account(cl, "Dad"); _account(cl, "Mom")
    _folder("Users/Dad/Music")
    monkeypatch.setattr(config, "MUSIC_FOLDER", "Users/Dad/Music")
    ids = [_file(rel) for rel in ("X6/Downloads/a.mp3", "Users/Dad/New/b.mp3", "Users/Mom/New/c.mp3")]

    def suggest():
        with db.connect() as c:
            c.execute("DELETE FROM suggestions")
            for r in c.execute("SELECT id, path, name, mtime FROM items WHERE id = ANY(%s) ORDER BY id", (ids,)).fetchall():
                music.suggest(c, r, {"Artist": "The Band", "Album": "First", "Title": r["name"][0].upper(), "Track": "1"})
        return _waiting()
    assert suggest() == {"X6/Downloads/a.mp3": "Users/Dad/Music/The Band/First/01 A.mp3", "Users/Dad/New/b.mp3": "Users/Dad/Music/The Band/First/01 B.mp3"}
    assert cl.post("/api/locked", json={"path": "Users/Dad/Music"}).status_code == 200
    assert suggest() == {}


# ---------------------------------------------------------------- imported emails
def test_only_the_owner_is_told_who_sent_the_imported_emails(cl):
    import json

    from onenas import db
    with db.connect() as c:
        c.execute("INSERT INTO mail_imports (message_id, sender, subject, files) VALUES ('m1', 'Dr. Weiss <weiss@example.org>', 'Your test results', %s)",
                  (json.dumps(["Inbox/results.pdf", "Inbox/letter.pdf"]),))
    mail = lambda who: {k: v for k, v in who.get("/api/intake").json().items() if k in ("mail_recent", "mail_emails", "mail_files")}
    for name, role in (("Dad", "viewer"), ("Mom", "editor")):
        _account(cl, name, role)
        assert mail(_signin(name)) == {"mail_recent": [], "mail_emails": 1, "mail_files": 2}       # its Status page shows the numbers
    r = _signin("Dad").get("/api/intake")
    assert "weiss" not in r.text.lower() and "results" not in r.text
    assert [(m["sender"], m["subject"], m["files"]) for m in mail(cl)["mail_recent"]] == [("Dr. Weiss <weiss@example.org>", "Your test results", ["Inbox/results.pdf", "Inbox/letter.pdf"])]


# ---------------------------------------------------------------- what a browser keeps
def test_a_browser_keeps_small_pictures_for_the_sign_in_they_were_fetched_with(cl):
    """It may keep them for a week, and after signing out the address of one still showed it, without the NAS being
    asked. Kept for the cookie they were fetched with, they're asked for again when that's gone, or another's."""
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (60, 40), "navy").save(buf, "JPEG")
    pic, book = _file("X6/a.jpg", buf.getvalue()), io.BytesIO()
    with zipfile.ZipFile(book, "w") as z:
        z.writestr("1.jpg", buf.getvalue())
    comic = _file("X6/Books/one.cbz", book.getvalue())
    aid = cl.post("/api/albums", json={"name": "Trip", "items": [pic]}).json()["id"]
    vary = lambda url: (lambda r: (r.status_code, "max-age" in r.headers.get("cache-control", ""), [v.strip().lower() for v in r.headers.get("vary", "").split(",") if v.strip()]))(cl.get(url))
    for url in (f"/api/thumb/{pic}", f"/api/thumb/{pic}?size=large", f"/api/albums/{aid}/thumb/{pic}", f"/api/library/comic/{comic}/0"):
        assert vary(url) == (200, True, ["cookie"]), url
    # the app's own pictures are everybody's
    assert vary("/static/brand/icon-192.png") == (200, True, [])


def test_a_file_that_was_opened_isnt_there_again_after_signing_out(cl):
    """The browser asks about a file each time, only not when somebody goes Back to it or opens a closed tab again: then it
    showed the one it had, after signing out too."""
    pic, pdf = _picture("X6/a.jpg"), _file("X6/letter.pdf", b"%PDF-1.4 a letter")
    aid = cl.post("/api/albums", json={"name": "Trip", "items": [pic]}).json()["id"]
    told = lambda r: (r.status_code, r.headers["cache-control"], "cookie" in r.headers.get("vary", "").lower())
    for url in (f"/api/file/{pic}", f"/api/file/{pdf}", f"/api/albums/{aid}/file/{pic}"):
        r = cl.get(url)
        assert told(r) == (200, "private, no-cache", True), url
        assert told(cl.get(url, headers={"If-None-Match": r.headers["etag"]})) == (304, "private, no-cache", True), url      # still not sent twice
    # On a page of its own a browser keeps the page itself, whatever it was told about the file: not at all, then.
    # A PDF is also shown in the preview's frame, and isn't to be sent again each time for that.
    page = {"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8"}
    assert told(cl.get(f"/api/file/{pic}", headers=page))[:2] == told(cl.get(f"/api/albums/{aid}/file/{pic}", headers=page))[:2] == (200, "private, no-store")
    assert told(cl.get(f"/api/file/{pdf}", headers=page)) == (200, "private, no-cache", True)


def test_back_brings_no_page_and_no_answer_from_before_the_signing_out(cl):
    """A browser keeps the pages that were left in its memory. Back showed them again as they were: the pictures of whoever
    had signed out to who had signed in since, and the sign-in page with the password in it. The page it loads anew takes
    the answers the browser still has: the sign-in page heard "nobody is signed in" from before, and had this browser
    forget what it kept offline for the person who was."""
    from fastapi.testclient import TestClient
    from onenas import api
    kept = lambda who, url: (lambda r: (r.status_code, r.headers.get("cache-control")))(who.get(url, follow_redirects=False))
    nobody = TestClient(api.app)
    assert kept(cl, "/") == kept(nobody, "/login") == (200, "no-store")
    for url in ("/api/auth/state", "/api/config", "/api/me", "/api/photos/timeline?page=1", "/api/browse?path="):
        assert kept(cl, url) == (200, "no-store"), url
    assert kept(nobody, "/api/auth/state") == (200, "no-store") and kept(nobody, "/api/config") == (401, "no-store")
    # What says itself how long it's good for still does
    pic = _picture("X6/a.jpg")
    assert kept(cl, f"/api/thumb/{pic}")[1] == "private, max-age=604800" and kept(cl, f"/api/file/{pic}")[1] == "private, no-cache"

    # Safari keeps pages all the same over plain http. (What Back does there can only be tried in a browser: this keeps
    # the lines that see to it.)
    with open(os.path.join(ROOT, "app", "web", "src", "signed-out.ts")) as f:
        out = f.read()
    # Empty when it's left and before it's drawn again, then loaded anew
    assert 'window.addEventListener("pagehide", leaveNothing); window.addEventListener("pageshow", leaveNothing);' in out
    away = out[out.index("const leaveNothing ="):out.index('window.addEventListener("pagehide"')]
    assert away.index("document.body.replaceChildren();") < away.index('if (e.type === "pageshow") location.reload();')
    # The page that signed out, every other one that was opened before (the mark has changed since), and the sign-in page
    assert 'const over = () => forgotten || lastOut() !== opened || location.pathname === "/login";' in out
    # Another tab that was open all the while went on showing what it had, once somebody else had signed in
    assert 'const lookedAt = () => { if (!document.hidden && !forgotten && lastOut() !== opened && location.pathname !== "/login") location.reload(); };' in out
    assert 'document.addEventListener("visibilitychange", lookedAt); window.addEventListener("focus", lookedAt);' in out
    a = out.index("export async function signedOut(")
    assert 'localStorage.setItem("onenas-signed-out", ' in out[a:out.index("\n}", a)] and 'getItem("onenas-signed-out")' in out
    # A settings file carries this browser's choices, by the start of their names. The mark isn't one.
    with open(os.path.join(ROOT, "app", "web", "src", "security.ts")) as f:
        assert 'if (k?.startsWith("onenas."))' in f.read()


# ---------------------------------------------------------------- pictures marked sensitive
def _picture(rel, **cols):
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (60, 40), "teal").save(b, "JPEG")
    return _file(rel, b.getvalue(), **cols)


def _mark(cl, *ids):
    for i in ids:
        assert cl.post(f"/api/items/{i}/sensitive", json={"on": True}).status_code == 200


def test_review_says_which_files_are_marked_sensitive(cl):
    """Its rows and its History's didn't, so the pages showed a marked picture sharp to an account that blurs those."""
    beach, garden = _picture("X6/Photos/beach.jpg"), _picture("X6/Photos/garden.jpg")
    _folder("X6/Best")
    a, b = _suggest(beach, "X6/Best/beach.jpg"), _suggest(garden, "X6/Best/garden.jpg", 0.9)
    _mark(cl, beach)
    said = lambda rows: [(r["item_id"], r["kind"], r.get("sensitive")) for r in rows]
    queue = lambda who, **q: said(who.get("/api/suggestions", params=q).json())
    history = lambda who: said(who.get("/api/suggestions/history").json()["rows"])
    both = [(beach, "image", True), (garden, "image", False)]
    assert cl.get("/api/prefs").json()["prefs"]["photos.sensitive"] == "blur"
    assert queue(cl) == queue(cl, by="to", key="X6/Best") == both
    # An account that hides them can still do the work: it gets the row, and no picture
    _account(cl, "Mom")
    mom = _signin("Mom")
    assert mom.put("/api/prefs", json={"photos.sensitive": "hide"}).status_code == 200
    assert queue(mom) == both and [mom.get(f"/api/thumb/{i}").status_code for i in (beach, garden)] == [404, 200]
    assert mom.post(f"/api/suggestions/{a}/approve", json={}).json() == {"to_path": "X6/Best/beach.jpg"}
    assert mom.post(f"/api/suggestions/{b}/reject").status_code == 200
    assert history(cl) == history(mom) == both[::-1]
    assert os.path.isfile(_full("X6/Best/beach.jpg"))


def test_the_library_says_which_of_its_pictures_are_marked_sensitive(cl):
    """A movie, an episode or a cover beside an audiobook that's marked was shown sharp too, on every page of the Library."""
    from onenas import db, library
    harbor, road = _file("X6/Movies/Harbor (2021).mp4"), _file("X6/Movies/Road (2019).mp4")
    ferry, water = (_file(f"X6/TV Shows/Tide/Season 1/Tide S01E0{n}.mp4") for n in (1, 2))
    night = _file("X6/TV Shows/Lamps/Lamps S01E01.mp4")
    shore = _file("X6/Audiobooks/Ada Marsh/The Shore/01.mp3")
    poster, cover = _picture("X6/TV Shows/Tide/poster.jpg"), _picture("X6/Audiobooks/Ada Marsh/The Shore/cover.jpg")
    with db.connect() as c:
        while library.next_batch(c):
            pass
    cards = lambda who, tab: {r["cover"]: r.get("sensitive") for r in who.get(f"/api/library/{tab}/list").json()["items"]}
    files = lambda who, tab, i: {f["id"]: f.get("sensitive") for f in who.get(f"/api/library/{tab}/one?id={i}").json()["files"]}
    assert (cards(cl, "movies"), cards(cl, "shows"), cards(cl, "audiobooks")) == ({harbor: False, road: False}, {ferry: False, night: False}, {shore: False})
    _mark(cl, harbor, ferry, night, cover)
    assert cards(cl, "movies") == {harbor: True, road: False} and cards(cl, "audiobooks") == {shore: True}
    # a show with a poster is shown with that, whichever of its episodes is marked; one without is shown with an episode
    assert cards(cl, "shows") == {ferry: False, night: True}
    assert files(cl, "movies", harbor) == {harbor: True} and files(cl, "shows", ferry) == {ferry: True, water: False}
    assert cl.get(f"/api/library/audiobooks/one?id={shore}").json()["sensitive"] is True
    # the front page: what's new, and what somebody is in the middle of
    for i in (harbor, road, ferry, shore):
        assert cl.put(f"/api/library/progress/{i}", json={"position": 60, "duration": 3000}).status_code == 200
    front = cl.get("/api/library").json()
    assert {r["cover"]: r.get("sensitive") for r in front["recent"]["movies"]} == {harbor: True, road: False}
    assert {g["id"]: g.get("sensitive") for g in front["going"]} == {harbor: True, road: False, ferry: True, shore: True}
    _mark(cl, poster)
    assert cards(cl, "shows") == {ferry: True, night: True}
    # For an account that hides them the marked files aren't there. A cover beside a file that isn't marked itself was
    # still sent, though it's a marked picture like any other
    assert cl.get(f"/api/library/cover/{shore}").status_code == 200
    _account(cl, "Mom")
    mom = _signin("Mom")
    assert mom.get(f"/api/library/cover/{shore}").status_code == 200
    assert mom.put("/api/prefs", json={"photos.sensitive": "hide"}).status_code == 200
    assert (cards(mom, "movies"), cards(mom, "audiobooks")) == ({road: False}, {shore: True})
    assert [mom.get(f"/api/library/cover/{i}").status_code for i in (shore, water, harbor)] == [404, 404, 404]


def test_the_lists_of_add_ons_say_which_files_are_marked_sensitive(cl):
    """Home inventory and a property's page draw their files' small pictures as Search does, and weren't told either."""
    client(addons=("household", "rentals"))
    lamp, bill, roof = _picture("X6/Things/lamp.jpg"), _picture("X6/Things/bill.jpg"), _picture("X6/Elm St/roof.jpg")
    _mark(cl, lamp, roof)
    assert cl.post("/api/inventory", json={"name": "Lamp", "files": [lamp, bill]}).status_code == 200
    assert [(f["id"], f.get("sensitive")) for f in cl.get("/api/inventory").json()["items"][0]["file_rows"]] == [(lamp, True), (bill, None)]
    elm = cl.post("/api/properties", json={"name": "Elm St duplex", "folders": ["X6/Elm St"]}).json()["id"]
    assert [(f["id"], f.get("sensitive")) for b in cl.get(f"/api/properties/{elm}").json()["buckets"] for f in b["items"]] == [(roof, True)]
