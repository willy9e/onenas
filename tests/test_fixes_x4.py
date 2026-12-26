"""Files on their way in, and whose they are on the disk: uploads, phones, upload links, scans, imports, mail
and the PDF tools (uploads.py, phone.py, capture.py, intake.py, importer.py, pdf_tools.py, files.py's upload)."""
import contextlib
import errno
import io
import os
import re
import shutil
import stat
import threading
import time
import zipfile

import pytest

from conftest import add_addons, client, reset_db

JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00 a small picture"


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    """Signed in as the owner, with a NAS folder of its own: its top and its Trash are nobody else's."""
    reset_db()
    t = client(addons=())
    from onenas import config
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "TRASH_DAYS", 30)
    os.makedirs(tmp_path / "In")
    return t


def _root():
    from onenas import config
    return config.DATA_ROOT


def _full(rel):
    return os.path.join(_root(), rel)


def _write(rel, body=b"x"):
    os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
    with open(_full(rel), "wb") as f:
        f.write(body)
    return _full(rel)


def _read(rel):
    with open(_full(rel), "rb") as f:
        return f.read()


def _file(rel, body=b"x"):
    """A file on disk and in the index, read already. Its id."""
    from onenas import db, scanner
    _write(rel, body)
    with db.connect() as c:
        i = scanner.index_one(c, rel)
        c.execute("UPDATE items SET status = 'done' WHERE id = %s", (i,))
    return i


def _names(rel):
    return sorted(os.listdir(_full(rel)))


def _anon():
    """Somebody who isn't signed in."""
    from fastapi.testclient import TestClient
    from onenas.api import app
    return TestClient(app)


def _link(cl, folder="In", **more):
    """Where an upload link into this folder takes files."""
    r = cl.post("/api/upload-links", json={"folder": folder, "ask_name": False, **more})
    assert r.status_code == 200, r.text
    return r.json()["url"][r.json()["url"].index("/u/"):] + "/file"


def _phone(cl, folder="In"):
    """The header of a key that sends into this folder."""
    r = cl.post("/api/phone", json={"name": "Sam's iPhone", "folder": folder})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["key"]}


def _pdf(*words):
    """A PDF with a page for each of these."""
    from reportlab.pdfgen import canvas
    b = io.BytesIO()
    c = canvas.Canvas(b)
    for w in words:
        c.drawString(72, 720, w)
        c.showPage()
    c.save()
    return b.getvalue()


def _no(code):
    """Something the disk is asked, refused for this reason."""
    def no(*a, **k):
        raise OSError(code, os.strerror(code))
    return no


# ---------------------------------------------------------------- two files, one name, one moment
def _at_once(*sends):
    """Each of these in a thread of its own, let go together. What each gave back, in their order."""
    out, gate = [None] * len(sends), threading.Barrier(len(sends))

    def go(n):
        gate.wait()
        try:
            out[n] = sends[n]()
        except Exception as e:          # a server error comes out here, not as an answer
            out[n] = e
    threads = [threading.Thread(target=go, args=(n,)) for n in range(len(sends))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return out


def _both_look_first(monkeypatch):
    """Whoever looks for a free name waits for the other one to have looked too, before either of them takes it."""
    from onenas import organize
    real, both = organize._unique, threading.Barrier(2)

    def unique(*a, **k):
        free = real(*a, **k)
        with contextlib.suppress(threading.BrokenBarrierError):         # there's no other one any more
            both.wait(.5)
        return free
    monkeypatch.setattr(organize, "_unique", unique)


@pytest.mark.parametrize("links", [True, False])
@pytest.mark.parametrize("other", ["a second link", "a phone", "Browse"])
def test_files_of_one_name_that_arrive_at_the_same_moment_are_both_kept(cl, monkeypatch, other, links):
    """Two people send their IMG_0001.jpg through an upload link at the same instant, or one does and a phone has one
    too. Both were told that the name is free, the second was put over the first, and both had read "saved"."""
    from onenas import db
    first, second, phone = _link(cl), _link(cl), _phone(cl)
    name = {"name": "IMG_0001.jpg"}
    send = {"a second link": lambda: _anon().put(second, params=name, content=JPEG + b" of the other"),
            "a phone": lambda: _anon().post("/api/send", params=name, content=JPEG + b" of the other", headers={**phone, "Content-Type": "image/jpeg"}),
            "Browse": lambda: cl.post("/api/fs/upload", params={**name, "path": "In"}, content=JPEG + b" of the other")}[other]
    if not links:                       # a drive where a file can't have a second name: exFAT, some network drives
        monkeypatch.setattr(os, "link", _no(errno.EPERM))
    with monkeypatch.context() as m:
        _both_look_first(m)
        got = _at_once(lambda: _anon().put(first, params=name, content=JPEG + b" of one"), send)
    assert [getattr(r, "status_code", r) for r in got] == [200, 200]
    assert _names("In") == ["IMG_0001 (2).jpg", "IMG_0001.jpg"]         # and nothing half made is left
    assert {_read(f"In/{n}") for n in _names("In")} == {JPEG + b" of one", JPEG + b" of the other"}
    with db.connect() as c:             # each is listed, as the file it is
        assert {r["path"]: r["size"] for r in c.execute("SELECT path, size FROM items")} == {f"In/{n}": os.path.getsize(_full(f"In/{n}")) for n in _names("In")}


def _taken_meanwhile(monkeypatch, rel, look=1):
    """Right after OneNAS has seen (for the `look`th time) that nothing is called this, somebody saves a file of that
    name from their computer."""
    folder, name = os.path.split(_full(rel))
    looks = []

    def and_then(real):
        def there(path, *a, **k):
            found = real(path, *a, **k)
            if not found and isinstance(path, str) and os.path.basename(path) == name and os.path.realpath(os.path.dirname(path)) == os.path.realpath(folder):
                looks.append(path)
                if len(looks) == look:
                    _write(rel, b"somebody else's")
            return found
        return there
    for f in ("exists", "lexists"):
        monkeypatch.setattr(os.path, f, and_then(getattr(os.path, f)))


def _saved_pdf(cl):
    doc = _file("Docs/a.pdf", _pdf("one", "two"))
    return cl.post("/api/pdf/save", json={"pages": [{"item": doc, "page": 0}], "name": "new", "folder": "In"}).json()["path"]


def _split_pdf(cl):
    return cl.post("/api/pdf/split", json={"item": _file("In/a.pdf", _pdf("one", "two")), "every": 1}).json()["made"][0]["path"]


def _moved(cl):
    doc = _file("Docs/a.txt", b"mine")
    assert cl.post("/api/fs/move", json={"item_ids": [doc], "to": "In"}).json() == {"moved": 1, "errors": []}
    return cl.get(f"/api/items/{doc}").json()["path"]


def _imported(cl):
    from onenas import db, importer
    with zipfile.ZipFile(_full("takeout-1.zip"), "w") as z:
        z.writestr("Takeout/Drive/a.txt", b"mine")
    with db.connect() as c:
        assert importer.run(c, ["takeout-1.zip"])["imported"] == 1
    return next(f"Imports/Google Drive/{n}" for n in _names("Imports/Google Drive") if _read(f"Imports/Google Drive/{n}") == b"mine")


def _mailed(cl):
    from email.message import EmailMessage
    from onenas import mail
    m = EmailMessage()
    m["From"], m["Date"] = "Pat <pat@example.com>", "Tue, 15 Dec 2026 09:30:00 -0500"
    return mail.save(m, [("a.pdf", b"mine")])[0]


def _made_searchable(cl):
    from onenas import db, intake
    from PIL import Image
    os.makedirs(_full("In"), exist_ok=True)
    Image.new("RGB", (40, 40), "white").save(_full("In/scan.png"))
    with db.connect() as c:
        return intake.make_searchable(c, "In/scan.png")[0]


# how a file comes to its place, the name it's to have there, and how often that is looked for before it's taken
WAYS = {"a link": (lambda cl: _anon().put(_link(cl), params={"name": "a.txt"}, content=b"mine") and "In/a (2).txt", "In/a.txt", 1),
        "Browse": (lambda cl: cl.post("/api/fs/upload", params={"path": "In", "name": "a.txt"}, content=b"mine").json()["path"], "In/a.txt", 1),
        "a phone": (lambda cl: "In/" + _anon().post("/api/send", params={"name": "a.txt"}, content=b"mine", headers=_phone(cl)).json()["name"], "In/a.txt", 2),
        "the PDF tools": (_saved_pdf, "In/new.pdf", 1), "a split PDF": (_split_pdf, "In/a - part 1.pdf", 1), "a move": (_moved, "In/a.txt", 1),
        "an import": (_imported, "Imports/Google Drive/a.txt", 2), "mail": (_mailed, "Inbox/2026-12-15 Pat - a.pdf", 1), "a scan": (_made_searchable, "In/scan.pdf", 1)}


@pytest.mark.parametrize("links", [True, False])
@pytest.mark.parametrize("way", WAYS)
def test_a_name_that_is_taken_while_a_file_is_on_its_way_isnt_taken_from_it(cl, monkeypatch, way, links):
    """Between OneNAS's look for a free name and the moment it takes it, somebody saves a file of that name from their
    computer, or the other half of OneNAS (mail, the inbox) does. It was replaced, without a word anywhere."""
    from onenas import config, intake
    monkeypatch.setattr(config, "INBOX_FOLDER", "Inbox")
    monkeypatch.setattr(intake, "_ocrmypdf", lambda src, dst, image=False: _write(os.path.relpath(dst, _root()), b"%PDF-1.7 with text"))
    bring, rel, looks = WAYS[way]
    if not links:
        monkeypatch.setattr(os, "link", _no(errno.EPERM))
    with monkeypatch.context() as m:
        _taken_meanwhile(m, rel, looks)
        got = bring(cl)
    stem, ext = os.path.splitext(rel)
    assert _read(rel) == b"somebody else's" and got == f"{stem} (2){ext}"
    assert _read(got) == b"mine" or _read(got).startswith(b"%PDF-")
    assert not [n for n in _names(os.path.dirname(rel)) if n.startswith(".onenas")]


def test_a_new_scan_isnt_replaced_by_the_searchable_copy_of_the_one_before(cl, monkeypatch):
    """The original of a scan goes to _originals, which can take minutes when that's another drive, and then its searchable
    copy takes its place. A scanner that names every scan the same has put the next one there by then."""
    from onenas import db, intake, organize
    _write("In/scan.pdf", _pdf("a page"))
    monkeypatch.setattr(intake, "pdf_needs_ocr", lambda full: True)
    monkeypatch.setattr(intake, "_ocrmypdf", lambda src, dst, image=False: _write(os.path.relpath(dst, _root()), b"%PDF-1.7 with text"))
    keep = organize._transfer

    def slow(src, dst, tmp):
        keep(src, dst, tmp)
        assert (src, dst) == (_full("In/scan.pdf"), _full("_originals/In/scan.pdf"))
        _write("In/scan.pdf", b"%PDF-1.7 the next scan")
    monkeypatch.setattr(organize, "_transfer", slow)
    with db.connect() as c:
        assert intake.make_searchable(c, "In/scan.pdf") == ("In/scan (2).pdf", "_originals/In/scan.pdf")
    assert _read("In/scan.pdf") == b"%PDF-1.7 the next scan" and _read("In/scan (2).pdf") == b"%PDF-1.7 with text"


def test_a_copy_in_a_newer_format_doesnt_go_over_a_file_that_has_just_come(cl, monkeypatch, tmp_path_factory):
    """The Document editor's "save a copy as .docx": the name was looked for, and then written to whatever was there."""
    from types import SimpleNamespace
    monkeypatch.setenv("STATE_DIR", str(tmp_path_factory.mktemp("state")))
    add_addons(("docedit",))
    from addon_docedit import docedit
    old = _file("In/letter.doc", b"old")
    monkeypatch.setattr(docedit.requests, "post", lambda *a, **k: SimpleNamespace(json=lambda: {"fileUrl": "http://x/office/out.docx"}))
    monkeypatch.setattr(docedit, "_fetch_edited", lambda url: b"mine")
    with monkeypatch.context() as m:
        _taken_meanwhile(m, "In/letter.docx")
        r = cl.post(f"/api/docedit/convert/{old}")
    assert r.status_code == 200 and r.json()["path"] == "In/letter (2).docx"
    assert _read("In/letter.docx") == b"somebody else's" and _read("In/letter (2).docx") == b"mine"
    assert cl.get(f"/api/items/{r.json()['id']}").json()["path"] == "In/letter (2).docx" and len(_names("In")) == 3


@pytest.mark.parametrize("links", [True, False])
def test_what_comes_out_of_the_trash_doesnt_land_on_a_file_that_has_just_come(cl, monkeypatch, links):
    """Put back from the Trash just as a file of that name arrives: the new one was replaced by the old one."""
    doc = _file("In/a.txt", b"mine")
    assert cl.post("/api/fs/trash", json={"item_ids": [doc]}).json()["trashed"] == 1
    if not links:
        monkeypatch.setattr(os, "link", _no(errno.EPERM))
    with monkeypatch.context() as m:
        _taken_meanwhile(m, "In/a.txt")
        r = cl.post("/api/trash/restore", json={"paths": ["_to_delete/In/a.txt"]})
    # it's told that the name is taken now, and a second try puts it beside the other one
    assert (r.status_code, r.json()) == (409, {"detail": "There's already something with that name here"})
    assert _read("In/a.txt") == b"somebody else's" and _read("_to_delete/In/a.txt") == b"mine"
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/In/a.txt"]}).json()["paths"] == ["In/a (2).txt"]
    assert _read("In/a.txt") == b"somebody else's" and _read("In/a (2).txt") == b"mine"


def test_a_link_that_leads_nowhere_keeps_its_name(cl):
    """A link whose file is away (its drive unplugged) is still somebody's: a file of that name replaced it."""
    os.symlink(_full("Drive/a.txt"), _full("In/a.txt"))
    assert cl.post("/api/fs/upload", params={"path": "In", "name": "a.txt"}, content=b"mine").json()["path"] == "In/a (2).txt"
    r = _anon().post("/api/send", params={"name": "a.txt"}, content=b"from the phone", headers=_phone(cl))
    assert r.json()["name"] == "a (3).txt"
    assert os.path.islink(_full("In/a.txt")) and _read("In/a (2).txt") == b"mine" and _read("In/a (3).txt") == b"from the phone"


# ---------------------------------------------------------------- a scan's original, put back
def _searchable(rel, original, body=b"%PDF-1.7 with text"):
    """A scan that OneNAS made searchable: the copy at `rel`, its original kept. The file's id and the conversion's."""
    from onenas import db
    i = _file(rel, body)
    _write(f"_originals/{original}", JPEG)
    with db.connect() as c:
        return i, c.execute("INSERT INTO conversions (item_id, path, original) VALUES (%s, %s, %s) RETURNING id", (i, rel, f"_originals/{original}")).fetchone()["id"]


def _moved_rows():
    from onenas import db
    with db.connect() as c:
        return [(r["from_path"], r["to_path"]) for r in c.execute("SELECT from_path, to_path FROM moves ORDER BY id")]


def test_the_original_of_a_scan_goes_where_its_searchable_copy_is_now(cl):
    """A scan was made searchable in the inbox and filed, and the next one has its old name by now. "Put the original
    back" put it into the inbox, sent the next scan to the Trash, and left the copy it was pressed on where it was."""
    doc, conv = _searchable("Inbox/scan.pdf", "Inbox/scan.jpg")
    os.makedirs(_full("Receipts"))
    assert cl.post("/api/fs/move", json={"item_ids": [doc], "to": "Receipts"}).json()["moved"] == 1
    another = _file("Inbox/scan.pdf", b"%PDF-1.7 the next scan")
    assert cl.get(f"/api/items/{doc}").json()["conversion"]["id"] == conv           # where the page has its button
    assert cl.post(f"/api/conversions/{conv}/restore").json() == {"ok": True, "path": "Receipts/scan.jpg"}
    assert _read("Inbox/scan.pdf") == b"%PDF-1.7 the next scan" and cl.get(f"/api/items/{another}").json()["path"] == "Inbox/scan.pdf"
    assert _names("Receipts") == ["scan.jpg"] and _read("Receipts/scan.jpg") == JPEG and _read("_to_delete/Receipts/scan.pdf") == b"%PDF-1.7 with text"
    it = cl.get(f"/api/items/{doc}").json()
    assert (it["path"], it["ext"], it["conversion"]) == ("Receipts/scan.jpg", ".jpg", None)
    assert _moved_rows()[1:] == [("Receipts/scan.pdf", "_to_delete/Receipts/scan.pdf")]         # the copy can be had back from History


def test_the_original_of_a_scan_that_was_renamed_gets_its_name(cl):
    """Filed under a better name, as Review does it: the original takes the copy's place under that, with its own ending."""
    doc, conv = _searchable("Inbox/scan0001.pdf", "Inbox/scan0001.jpg")
    assert cl.post("/api/fs/rename", json={"item_id": doc, "name": "Home Depot v1.2.pdf"}).status_code == 200
    assert cl.post(f"/api/conversions/{conv}/restore").json()["path"] == "Inbox/Home Depot v1.2.jpg"
    assert _names("Inbox") == ["Home Depot v1.2.jpg"] and _names("_to_delete/Inbox") == ["Home Depot v1.2.pdf"]
    # one that is where it was is put back as it was, under the name the original has
    doc, conv = _searchable("Inbox/bill (2).pdf", "Inbox/bill.jpg")
    assert cl.post(f"/api/conversions/{conv}/restore").json()["path"] == "Inbox/bill.jpg"
    assert cl.get(f"/api/items/{doc}").json()["path"] == "Inbox/bill.jpg" and _names("_to_delete/Inbox") == ["Home Depot v1.2.pdf", "bill (2).pdf"]


def test_the_original_of_a_scan_whose_copy_is_gone_sends_nobody_elses_file_to_the_trash(cl, monkeypatch):
    from onenas import db, storage
    # the copy went to the Trash, and the next scan has its name
    doc, conv = _searchable("Inbox/scan.pdf", "Inbox/scan.pdf")
    assert cl.post("/api/fs/trash", json={"item_ids": [doc]}).json()["trashed"] == 1
    _file("Inbox/scan.pdf", b"%PDF-1.7 the next scan")
    assert cl.post(f"/api/conversions/{conv}/restore").json()["path"] == "Inbox/scan (2).pdf"
    assert _read("Inbox/scan.pdf") == b"%PDF-1.7 the next scan" and _read("Inbox/scan (2).pdf") == JPEG
    assert _names("_to_delete/Inbox") == ["scan.pdf"] and len(_moved_rows()) == 1
    # filed on a drive that isn't there now: what's put into its empty folder is out of sight as soon as it's back
    doc, conv = _searchable("Inbox/lease.pdf", "Inbox/lease.jpg")
    with db.connect() as c:
        c.execute("UPDATE items SET path = 'USB/Papers/lease.pdf' WHERE id = %s", (doc,))
    os.makedirs(_full("USB"))
    monkeypatch.setattr(storage, "configured", lambda conn: [{"path": "/mnt/usb", "name": "USB"}])
    r = cl.post(f"/api/conversions/{conv}/restore")
    assert (r.status_code, r.json()["detail"]) == (409, "The drive it's on isn't connected right now")
    assert _names("USB") == [] and _read("_originals/Inbox/lease.jpg") == JPEG and _read("Inbox/lease.pdf") == b"%PDF-1.7 with text"


def _scanner(monkeypatch):
    """A scanner that saves into the inbox, and OneNAS as it makes what comes in there searchable. What saves a scan."""
    from onenas import config, intake
    monkeypatch.setattr(config, "INBOX_FOLDER", "Inbox")
    monkeypatch.setattr(config, "OCR_INBOX", True)
    monkeypatch.setattr(intake, "pdf_needs_ocr", lambda full: b"with text" not in open(full, "rb").read())
    monkeypatch.setattr(intake, "_ocrmypdf", lambda src, dst, image=False: _write(os.path.relpath(dst, _root()), b"%PDF-1.7 with text of " + os.path.basename(src).encode()
                                                                                  + (b"" if image else open(src, "rb").read())))

    def scanned(rel, body):
        _write(rel, body)
        os.utime(_full(rel), (time.time() - 120,) * 2)          # it's all there: nothing has come for a while
    return scanned


def test_an_original_thats_put_back_in_the_inbox_stays_as_it_is(cl, monkeypatch):
    """In the inbox the intake took it for the next scan, and made it searchable again a few seconds after it was put back."""
    from PIL import Image
    from onenas import db, intake
    scanned, photo = _scanner(monkeypatch), io.BytesIO()
    Image.new("RGB", (40, 40), "white").save(photo, "PNG")
    scanned("Inbox/lease.pdf", b"%PDF-1.7 a picture of a page")
    scanned("Inbox/photo.png", photo.getvalue())
    with db.connect() as c:
        assert intake.process_inbox(c) == 2 and _names("Inbox") == ["lease.pdf", "photo.pdf"]
        ids = {r["path"]: r["id"] for r in c.execute("SELECT id, path FROM items")}
        for name, was in (("lease.pdf", "lease.pdf"), ("photo.pdf", "photo.png")):
            conv = cl.get(f"/api/items/{ids['Inbox/' + name]}").json()["conversion"]["id"]
            assert cl.post(f"/api/conversions/{conv}/restore").json() == {"ok": True, "path": f"Inbox/{was}"}
        assert intake.process_inbox(c) == 0
        assert _names("Inbox") == ["lease.pdf", "photo.png"] and _read("Inbox/lease.pdf") == b"%PDF-1.7 a picture of a page"
        # one that's saved there after it, under the same name, is a scan like every other
        scanned("Inbox/lease.pdf", b"%PDF-1.7 a picture of the next page")
        assert intake.process_inbox(c) == 1 and _read("Inbox/lease.pdf").startswith(b"%PDF-1.7 with text")


def test_the_next_scan_of_the_same_name_isnt_taken_for_the_copy(cl, monkeypatch):
    """The copy was taken out of the inbox over the network, and the scanner had saved the next scan under its name before
    OneNAS looked again: for the index that's the same file. "Put the original back" sent the new scan to the Trash."""
    from onenas import db, intake, scanner
    scanned = _scanner(monkeypatch)
    scanned("Inbox/scan.pdf", b"%PDF-1.7 page one")
    with db.connect() as c:
        assert intake.process_inbox(c) == 1
        doc = c.execute("SELECT id FROM items WHERE path = 'Inbox/scan.pdf'").fetchone()["id"]
        os.rename(_full("Inbox/scan.pdf"), _full("In/Lease.pdf"))
        scanned("Inbox/scan.pdf", b"%PDF-1.7 page two, with text of the scanner's own")
        intake.process_inbox(c)
        scanner.scan(c)
        assert c.execute("SELECT id FROM items WHERE path = 'Inbox/scan.pdf'").fetchone()["id"] == doc
        conv = cl.get(f"/api/items/{doc}").json()["conversion"]["id"]
        assert cl.post(f"/api/conversions/{conv}/restore").json()["path"] == "Inbox/scan (2).pdf"
        assert _read("Inbox/scan.pdf") == b"%PDF-1.7 page two, with text of the scanner's own" and _read("Inbox/scan (2).pdf") == b"%PDF-1.7 page one"
        assert not os.path.exists(_full("_to_delete")) and cl.get(f"/api/items/{doc}").json()["path"] == "Inbox/scan.pdf"
        assert c.execute("SELECT ocr_state FROM items WHERE path = 'Inbox/scan (2).pdf'").fetchone()["ocr_state"] == "skipped"
        assert intake.process_inbox(c) == 0

        # two that were both made searchable under that name: the page has the last one's original, and no other after it
        scanned("Inbox/scan.pdf", b"%PDF-1.7 page three")
        assert intake.process_inbox(c) == 1
        os.rename(_full("Inbox/scan.pdf"), _full("In/Three.pdf"))
        scanned("Inbox/scan.pdf", b"%PDF-1.7 page four")
        assert intake.process_inbox(c) == 1
        conv = cl.get(f"/api/items/{doc}").json()["conversion"]["id"]
        assert cl.post(f"/api/conversions/{conv}/restore").json()["path"] == "Inbox/scan.pdf" and _read("Inbox/scan.pdf") == b"%PDF-1.7 page four"
        assert cl.get(f"/api/items/{doc}").json()["conversion"] is None


# ---------------------------------------------------------------- scans
def _page(who, monkeypatch, tmp_path_factory):
    """A photographed page waiting in the cache, as a save names it: all of the photo is the page."""
    from PIL import Image
    monkeypatch.setenv("CACHE_DIR", str(tmp_path_factory.getbasetemp() / "x4-cache"))
    b = io.BytesIO()
    Image.new("RGB", (300, 400), "white").save(b, "JPEG")
    r = who.post("/api/capture/page", content=b.getvalue(), headers={"Content-Type": "image/jpeg"})
    assert r.status_code == 200, r.text
    return {"id": r.json()["id"], "corners": [[0, 0], [1, 0], [1, 1], [0, 1]]}


def test_two_scans_saved_at_once_under_one_name_are_both_kept(cl, monkeypatch, tmp_path_factory):
    """Without a name a scan is called after the minute it's saved in. Two people who saved one at the same time wrote
    over each other's file while it was being made, and were both told that theirs is saved."""
    import pikepdf
    from PIL import Image
    one, two, three = (_page(cl, monkeypatch, tmp_path_factory) for _ in range(3))
    save = lambda *pages: cl.post("/api/capture/save", json={"pages": list(pages), "name": "Paper", "folder": "In"})
    real, both = Image.Image.save, threading.Barrier(2)

    def slow(im, *a, **k):              # each has looked for its name and made its file ready before either is put in place
        with contextlib.suppress(threading.BrokenBarrierError):
            both.wait(5)
        real(im, *a, **k)
        with contextlib.suppress(threading.BrokenBarrierError):
            both.wait(5)
    with monkeypatch.context() as m:
        m.setattr(Image.Image, "save", slow)
        got = _at_once(lambda: save(one), lambda: save(two, three))
    assert [getattr(r, "status_code", r) for r in got] == [200, 200]
    assert _names("In") == ["Paper (2).pdf", "Paper.pdf"] == sorted(os.path.basename(r.json()["path"]) for r in got)
    for r, pages in zip(got, (1, 2)):
        with pikepdf.open(_full(r.json()["path"])) as pdf:
            assert len(pdf.pages) == pages

    # nor does one go over a file that somebody saved there meanwhile, or leave a half of itself when the disk is full
    page = _page(cl, monkeypatch, tmp_path_factory)
    with monkeypatch.context() as m:
        _taken_meanwhile(m, "In/Lease.pdf")
        r = cl.post("/api/capture/save", json={"pages": [page], "name": "Lease", "folder": "In"})
    assert r.json()["path"] == "In/Lease (2).pdf" and _read("In/Lease.pdf") == b"somebody else's"
    page = _page(cl, monkeypatch, tmp_path_factory)
    with monkeypatch.context() as m:
        m.setattr(Image.Image, "save", _no(errno.ENOSPC))
        with contextlib.suppress(OSError):
            assert save(page).status_code != 200
    assert _names("In") == ["Lease (2).pdf", "Lease.pdf", "Paper (2).pdf", "Paper.pdf"]
    assert save(page).json()["path"] == "In/Paper (3).pdf"              # and the page is still there for another try


# ---------------------------------------------------------------- the folder that files come into
OURS = ("_to_delete", "_to_delete/Phone", "_originals", "_originals/Phone", ".onenas-versions", ".onenas-versions/ab", "In/.onenas-work/Phone")


def _set(sql, *args):
    from onenas import db
    with db.connect() as c:
        c.execute(sql, args)


def _moved_there(folder):
    """What was made for a folder is for this one now, as one from before OneNAS refused it. Each way to send to it."""
    for table in ("device_keys", "upload_links"):
        _set(f"UPDATE {table} SET folder = %s", folder)


def test_a_phones_files_dont_go_into_the_trash_nor_where_onenas_keeps_its_own(cl):
    """Add a phone took a folder in the Trash: what it sent was deleted for good with the Trash, days later. In
    _originals or .onenas-versions it stayed, but no list in OneNAS ever showed it."""
    for bad in OURS:
        r = cl.post("/api/phone", json={"name": "p", "folder": bad})
        assert (r.status_code, r.json()) == (400, {"detail": "OneNAS keeps that folder for itself"}), bad
    assert cl.get("/api/phone").json()["devices"] == [] and _names("") == ["In"]
    # and the key somebody has for one already says so, instead of taking the file
    h = _phone(cl)
    for bad in OURS:
        _moved_there(bad)
        r = _anon().post("/api/send", params={"name": "IMG_1.jpg"}, content=JPEG, headers=h)
        assert (r.status_code, r.json()) == (400, {"detail": "OneNAS keeps that folder for itself"}), bad
    assert _names("") == ["In"]
    # a folder of one's own, whatever it's called further down, takes them
    for good in ("In/Trash", "New/_to_delete"):
        _moved_there(good)
        assert _anon().post("/api/send", params={"name": "IMG_1.jpg"}, content=JPEG, headers=h).status_code == 200
        assert _names(good) == ["IMG_1.jpg"]


def test_a_file_is_no_folder_for_a_phone(cl):
    """Add a phone took a file's path for a folder: each file sent with that key was a server error."""
    _write("In/Lease.pdf")
    for bad in ("In/Lease.pdf", "In/Lease.pdf/Phone"):
        r = cl.post("/api/phone", json={"name": "p", "folder": bad})
        assert (r.status_code, r.json()) == (400, {"detail": "In/Lease.pdf is a file, and files can only go into a folder"}), bad
    h = _phone(cl, "In/Phone")
    _write("In/Phone")                              # the folder went meanwhile, and a file has its name
    r = _anon().post("/api/send", params={"name": "IMG_1.jpg"}, content=JPEG, headers=h)
    assert (r.status_code, r.json()) == (400, {"detail": "In/Phone is a file, and files can only go into a folder"})
    assert _names("In") == ["Lease.pdf", "Phone"] and _read("In/Phone") == b"x"


def test_neither_an_upload_link_nor_a_scan_nor_browse_puts_anything_there(cl, monkeypatch, tmp_path_factory):
    """The same folders were taken by everything else that's told where files are to go."""
    said = {"detail": "OneNAS keeps that folder for itself"}
    link, doc, pdf, page = _link(cl), _file("In/a.txt"), _file("In/a.pdf", _pdf("one")), _page(cl, monkeypatch, tmp_path_factory)
    for bad in OURS:
        os.makedirs(_full(bad), exist_ok=True)
    inside = {bad: _names(bad) for bad in OURS}
    for bad in OURS:
        scan = lambda: cl.post("/api/capture/save", json={"pages": [page], "name": "Lease", "folder": bad})
        for r in (scan(), cl.post("/api/upload-links", json={"folder": bad}), cl.post("/api/fs/upload", params={"path": bad, "name": "b.txt"}, content=b"b"),
                  cl.post("/api/fs/folder", json={"path": bad, "name": "New"}), cl.post("/api/pdf/save", json={"pages": [{"item": pdf, "page": 0}], "name": "Out", "folder": bad}),
                  cl.post("/api/fs/move", json={"item_ids": [doc], "to": bad})):
            assert (r.status_code, r.json()) == (400, {"detail": "Use the Trash page for things in the Trash"} if bad.startswith("_to_delete") else said), bad
        _moved_there(bad)
        r = _anon().put(link, params={"name": "sent.txt"}, content=b"sent")
        assert (r.status_code, r.json()) == (400, said), bad
    assert {bad: _names(bad) for bad in OURS} == inside and cl.get(f"/api/items/{doc}").json()["path"] == "In/a.txt"


def test_nor_into_a_folder_of_the_nas_itself(cl, monkeypatch, tmp_path_factory):
    """A NAS's own recycle bin, which it empties by itself, or lost+found was taken as well: what came was on every list
    until the next scan, and then on none."""
    from onenas import config, db, scanner
    said = (400, {"detail": "The NAS keeps that folder for itself"})
    _set("INSERT INTO state (key, value) VALUES ('drives', %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", '[{"name": "USB", "path": "/volume2/USB"}]')
    link, phone, page = _link(cl), _phone(cl), _page(cl, monkeypatch, tmp_path_factory)
    for bad in ("@Recycle", "#recycle", "In/$RECYCLE.BIN/Phone", "lost+found", "@appdata/x", "USB/@kvm", "Way/lost+found"):
        os.makedirs(_full(bad), exist_ok=True)
        if bad == "Way/lost+found":
            os.symlink(_full(bad), _full("In/Way"))
            bad = "In/Way"
        for r in (cl.post("/api/phone", json={"name": "p", "folder": bad}), cl.post("/api/upload-links", json={"folder": bad}),
                  cl.post("/api/capture/save", json={"pages": [page], "name": "Lease", "folder": bad})):
            assert (r.status_code, r.json()) == said, bad
        _moved_there(bad)
        for r in (_anon().post("/api/send", params={"name": "a.jpg"}, content=JPEG, headers=phone), _anon().put(link, params={"name": "a.jpg"}, content=JPEG)):
            assert (r.status_code, r.json()) == said, bad
        assert _names(bad) == []
    # Folders that are only left out (docker, with an app in it that takes what comes; one named in Settings) do take
    # files. They're on no list, neither now nor after a scan. One like the NAS's own, but not at the top, is anybody's.
    monkeypatch.setattr(config, "EXCLUDE_FOLDERS", ["Backups"])
    for good, listed in (("docker/paperless/consume", []), ("Backups/Phone", []), ("In/@kvm", ["In/@kvm/a.jpg", "In/@kvm/b.jpg"])):
        os.makedirs(_full(good))
        assert _anon().post("/api/send", params={"name": "a.jpg"}, content=JPEG, headers=_phone(cl, good)).status_code == 200
        assert _anon().put(_link(cl, good), params={"name": "b.jpg"}, content=JPEG + b"b").status_code == 200
        assert _names(good) == ["a.jpg", "b.jpg"]
        for _ in range(2):
            with db.connect() as c:
                assert [r["path"] for r in c.execute("SELECT path FROM items WHERE path LIKE %s ORDER BY path", (good + "/%",))] == listed, good
                scanner.scan(c)


def test_somebody_called_what_a_file_there_is_called_can_still_send(cl):
    """An upload link that asks for a name puts each person's files into a folder of that name. A file called Ann in the
    link's folder made every file Ann sent a server error."""
    link = _link(cl, ask_name=True)
    _write("In/Ann", b"a file")
    for name in ("one.txt", "two.txt"):
        assert _anon().put(link, params={"name": name, "who": "Ann"}, content=b"sent").json() == {"ok": True, "bytes": 4}
    assert _names("In") == ["Ann", "Ann (2)"] and _names("In/Ann (2)") == ["one.txt", "two.txt"] and _read("In/Ann") == b"a file"
    assert _anon().put(link, params={"name": "three.txt", "who": "Bea"}, content=b"sent").status_code == 200 and _names("In/Bea") == ["three.txt"]


def test_a_scan_isnt_saved_where_a_file_has_the_folders_name(cl, monkeypatch, tmp_path_factory):
    """Saving a scan into a folder whose name a file has, or that's to be made inside a file, was a server error."""
    from onenas import config
    page = _page(cl, monkeypatch, tmp_path_factory)
    save = lambda **where: cl.post("/api/capture/save", json={"pages": [page], "name": "Lease", **where})
    _write("In/Papers", b"a file")
    for folder in ("In/Papers", "In/Papers/2026"):
        r = save(folder=folder)
        assert (r.status_code, r.json()) == (400, {"detail": "In/Papers is a file, and files can only go into a folder"}), folder
    # the folder OneNAS picks itself is no other
    monkeypatch.setattr(config, "INBOX_FOLDER", "In/Papers")
    assert (save().status_code, save().json()) == (400, {"detail": "In/Papers is a file, and files can only go into a folder"})
    assert _names("In") == ["Papers"] and _read("In/Papers") == b"a file"
    assert save(folder="In/Papers 2").json()["path"] == "In/Papers 2/Lease.pdf"             # the page is still there for another try


# ---------------------------------------------------------------- links on the NAS, and where they lead
OTHER = "Pa55-word-of-hers"


def _account(cl, name, role="editor", **more):
    """Somebody else with an account, signed in."""
    from onenas import auth
    assert cl.post("/api/accounts", json={"name": name, "password": OTHER, "role": role, **more}).status_code == 200
    auth.reset_limits()
    t = _anon()
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


def _ways_in(who, folder, page, doc, pdf):
    """Everything that puts something into a folder, tried with this one. What each answers."""
    return {"upload": who.post("/api/fs/upload", params={"path": folder, "name": "b.txt"}, content=b"b"),
            "new folder": who.post("/api/fs/folder", json={"path": folder, "name": "New"}),
            "scan": who.post("/api/capture/save", json={"pages": [page], "name": "Lease", "folder": folder}),
            "upload link": who.post("/api/upload-links", json={"folder": folder}),
            "phone": who.post("/api/phone", json={"name": "p", "folder": folder}),
            "move": who.post("/api/fs/move", json={"item_ids": [doc], "to": folder}),
            "PDF": who.post("/api/pdf/save", json={"pages": [{"item": pdf, "page": 0}], "name": "Out", "folder": folder})}


def _all_there():
    """Every folder and file on the NAS."""
    return sorted(os.path.relpath(os.path.join(d, n), _root()) for d, folders, files in os.walk(_root()) for n in folders + files)


def test_a_link_into_a_locked_folder_is_no_way_into_it(cl, monkeypatch, tmp_path_factory):
    """A folder was judged by the path it was asked for by, not by where that leads: through a link on the NAS files
    came into a locked folder (and into search from there), and its folders could be taken out of it."""
    page, doc, pdf = _page(cl, monkeypatch, tmp_path_factory), _file("In/a.txt"), _file("In/a.pdf", _pdf("one"))
    _write("Vault/Taxes/2025.pdf")
    os.makedirs(_full("In/Drop"))
    link, asks, h = _link(cl, "In/Drop"), _link(cl, ask_name=True), _phone(cl, "In/Drop")
    os.rmdir(_full("In/Drop"))
    os.symlink("../Vault", _full("In/Drop")); os.symlink("../Vault", _full("In/Short"))
    assert cl.post("/api/locked", json={"path": "Vault"}).status_code == 200
    was, shut = _all_there(), (400, {"detail": "That's in a locked folder"})
    for folder in ("In/Short", "In/Short/Taxes"):
        for way, r in _ways_in(cl, folder, page, doc, pdf).items():
            assert (r.status_code, r.json()) == shut, (way, folder)
    # a key and a link from before the folder became one, and somebody who gives the link's name for theirs
    for r in (_anon().post("/api/send", params={"name": "IMG_1.jpg"}, content=JPEG, headers=h), _anon().put(link, params={"name": "c.txt"}, content=b"c"),
              _anon().put(asks, params={"name": "c.txt", "who": "Short"}, content=b"c")):
        assert (r.status_code, r.json()) == shut
    # nor does anything in there get another name, another place, or go to the Trash
    r = cl.post("/api/fs/rename", json={"path": "In/Short/Taxes", "name": "Open"})
    assert (r.status_code, r.json()) == shut
    said = ["In/Short/Taxes: That's in a locked folder"]
    assert cl.post("/api/fs/move", json={"folders": ["In/Short/Taxes"], "to": "In"}).json() == {"moved": 0, "errors": said}
    assert cl.post("/api/fs/trash", json={"folders": ["In/Short/Taxes"]}).json() == {"trashed": 0, "errors": said}
    assert _all_there() == was


def test_a_link_into_a_private_folder_is_no_way_into_it_for_others(cl, monkeypatch, tmp_path_factory):
    """The same for somebody's private folder: another account could put things into it through a link, take a folder
    out of it to where everybody reads it, and see in Browse what folders are in there."""
    ed, ann = _account(cl, "Ed"), _account(cl, "Ann")
    page, doc, pdf = _page(ed, monkeypatch, tmp_path_factory), _file("In/a.txt"), _file("In/a.pdf", _pdf("one"))
    _file("Users/Ann/Diary/may.txt")
    os.symlink("../Users/Ann", _full("In/Ann"))
    was = _all_there()
    for folder in ("In/Ann", "In/Ann/Diary"):
        for way, r in _ways_in(ed, folder, page, doc, pdf).items():
            assert (r.status_code, r.json()) == (404, {"detail": "not found"}), (way, folder)
    assert ed.post("/api/fs/rename", json={"path": "In/Ann/Diary", "name": "Open"}).status_code == 404
    assert ed.post("/api/fs/move", json={"folders": ["In/Ann/Diary"], "to": "In"}).json() == {"moved": 0, "errors": ["In/Ann/Diary: not found"]}
    assert ed.post("/api/fs/trash", json={"folders": ["In/Ann/Diary"]}).json() == {"trashed": 0, "errors": ["In/Ann/Diary: not found"]}
    assert _all_there() == was
    gone = lambda path: {"path": path, "folders": [], "files": [], "missing": True}
    assert ed.get("/api/browse?path=In/Nothing").json() == gone("In/Nothing") and ed.get("/api/browse?path=In/Ann").json() == gone("In/Ann")
    # for her, for whom she shared it with, and for the owner the link leads there as it did
    for who, name in ((ann, "hers.txt"), (cl, "mine.txt")):
        assert who.post("/api/fs/upload", params={"path": "In/Ann", "name": name}, content=b"x").json()["path"] == f"Users/Ann/{name}"
        assert [f["name"] for f in who.get("/api/browse?path=In/Ann").json()["folders"]] == ["Diary"]
    me = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Ed")
    assert ann.post("/api/shared/folders", json={"path": "Users/Ann/Diary", "users": [me]}).json()["shared_with"] == [me]
    # now the link leads him there too, and by it as in its own place it's only for looking at
    was = _all_there()
    assert [f["name"] for f in ed.get("/api/browse?path=Users/Ann/Diary").json()["files"]] == ["may.txt"]
    for folder in ("In/Ann/Diary", "Users/Ann/Diary"):
        assert not ed.get(f"/api/browse?path={folder}").json().get("missing"), folder
        r = ed.post("/api/fs/upload", params={"path": folder, "name": "ed.txt"}, content=b"x")
        assert (r.status_code, r.json()) == (403, {"detail": "That's in somebody's private folder. It was shared with you to look at"}), folder
    assert _all_there() == was


def test_a_link_leads_where_it_leads(cl, monkeypatch, tmp_path_factory):
    """To the Trash, to OneNAS's own folders and into an app's library nothing goes through a link either. To any
    other folder it's a way like every other, as it was."""
    page, doc, pdf = _page(cl, monkeypatch, tmp_path_factory), _file("In/a.txt"), _file("In/a.pdf", _pdf("one"))
    for name, to in (("Bin", "_to_delete/In"), ("Kept", "_originals"), ("Catalog", "Photos/2025.lrdata/1"), ("Pics", "Photos")):
        os.makedirs(_full(to), exist_ok=True)
        os.symlink(f"../{to}", _full(f"In/{name}"))
    was = _all_there()
    for name in ("Bin", "Kept", "Catalog"):
        for way, r in _ways_in(cl, f"In/{name}", page, doc, pdf).items():
            assert r.status_code == 400 or r.json().get("moved") == 0, (way, name, r.text)
    assert _all_there() == was
    for way, r in _ways_in(cl, "In/Pics", page, doc, pdf).items():
        assert r.status_code == 200, (way, r.text)
    assert _names("Photos") == ["2025.lrdata", "Lease.pdf", "New", "Out.pdf", "a.txt", "b.txt"]


def test_a_link_is_no_way_out_of_the_folders_an_account_is_kept_to(cl):
    """Somebody who may see some folders only could have a phone send into any other one, through a link in one of theirs."""
    os.makedirs(_full("Kids")); os.makedirs(_full("Papers/Tax"))
    bo = _account(cl, "Bo", "viewer", folders=["Kids"])
    os.symlink("../../Papers", _full("Users/Bo/Out"))
    asked = lambda folder: bo.post("/api/phone", json={"name": "p", "folder": folder})
    send = lambda h: _anon().post("/api/send", params={"name": "IMG_1.jpg"}, content=JPEG, headers=h)
    h = _phone(bo, "Users/Bo")
    _moved_there("Users/Bo/Out")                    # and a key from before the folder became a link
    for r in (asked("Users/Bo/Out"), asked("Users/Bo/Out/Tax"), send(h)):
        assert (r.status_code, r.json()) == (404, {"detail": "not found"})
    assert _names("Papers") == ["Tax"] and bo.get("/api/browse?path=Users/Bo/Out").json()["missing"] is True
    # whoever runs the NAS has put his own folder on another drive, with a link where it was: that's still his
    shutil.move(_full("Users/Bo"), _full("Disk 2"))
    os.symlink("../Disk 2", _full("Users/Bo"))
    _moved_there("Users/Bo")
    assert send(h).status_code == 200 and _names("Disk 2") == ["IMG_1.jpg", "Out"]
    assert asked("Users/Bo/Phone").status_code == 200 and asked("Users/Bo/Out").status_code == 404
    os.makedirs(_full("Disk 2/Trip"))
    assert [f["name"] for f in bo.get("/api/browse?path=Users/Bo").json()["folders"]] == ["Trip"]


def test_everybodys_private_folders_dont_go_along_with_a_link(cl):
    """Only the owner may rename, move or delete the folder all private ones are in. Asked for through a link it went, and
    in its new place everybody read what was in there."""
    ed, _ = _account(cl, "Ed"), _account(cl, "Ann")
    _write("Users/Ann/Diary/may.txt")
    os.symlink("../Users", _full("In/People")); os.symlink("..", _full("In/Top"))
    was, said = _all_there(), "Everybody's private folders are in Users, so only the owner can do that"
    for path in ("In/People", "In/Top/Users"):
        r = ed.post("/api/fs/rename", json={"path": path, "name": "Open"})
        assert (r.status_code, r.json()) == (400, {"detail": said}), path
        assert ed.post("/api/fs/move", json={"folders": [path], "to": "In"}).json() == {"moved": 0, "errors": [f"{path}: {said}"]}
        assert ed.post("/api/fs/trash", json={"folders": [path]}).json() == {"trashed": 0, "errors": [f"{path}: {said}"]}
    assert _all_there() == was


def test_another_spelling_is_no_way_in_either(cl, monkeypatch, tmp_path_factory):
    """On a disk that doesn't tell capitals from small letters (a share made for Windows, a USB drive) users/ann is
    Ann's private folder and vault the locked one. Asked for like that, they were folders like all the others."""
    from onenas import organize
    monkeypatch.setattr(organize, "_same_file", lambda a, b: a.casefold() == b.casefold())      # whatever disk this runs on
    ed, _ = _account(cl, "Ed"), _account(cl, "Ann")
    page, doc, pdf = _page(ed, monkeypatch, tmp_path_factory), _file("In/a.txt"), _file("In/a.pdf", _pdf("one"))
    _write("Users/Ann/Diary/may.txt")
    _write("Vault/Taxes/2025.pdf")
    os.makedirs(_full("_to_delete/In")); os.makedirs(_full("_originals"))
    assert cl.post("/api/locked", json={"path": "Vault"}).status_code == 200
    was = _all_there()
    for folder, said in (("users/ann", (404, {"detail": "not found"})), ("Users/ANN/diary", (404, {"detail": "not found"})),
                         ("vault", (400, {"detail": "That's in a locked folder"})), ("VAULT/taxes", (400, {"detail": "That's in a locked folder"}))):
        for way, r in _ways_in(ed, folder, page, doc, pdf).items():
            assert (r.status_code, r.json()) == said, (way, folder)
        assert ed.post("/api/fs/move", json={"folders": [folder], "to": "In"}).json() == {"moved": 0, "errors": [f"{folder}: {said[1]['detail']}"]}
        r = ed.get("/api/browse", params={"path": folder})
        assert r.status_code == 404 or r.json() == {"path": folder, "folders": [], "files": [], "missing": True}, folder
    for folder in ("_TO_DELETE/in", "_Originals"):
        for way, r in _ways_in(cl, folder, page, doc, pdf).items():
            assert r.status_code == 400 or r.json().get("moved") == 0, (way, folder, r.text)
    why, = ed.post("/api/fs/trash", json={"folders": ["users"]}).json()["errors"]
    assert why.casefold() == "users: everybody's private folders are in users, so only the owner can do that"
    assert _all_there() == was


# ---------------------------------------------------------------- what an answer gives away
def test_no_answer_says_which_folders_are_in_a_private_or_a_locked_one(cl):
    """Making an upload link for a folder in somebody else's private folder was answered "not found" when that folder
    exists and "pick a folder" when it doesn't, so an account could find out which are there. It was the same with a
    share link, and in a locked folder with everything that asks for a folder that has to be there."""
    ed, _ = _account(cl, "Ed"), _account(cl, "Ann")
    _write("Users/Ann/Diary/may.txt")
    _write("Vault/Taxes/2025.pdf")
    assert cl.post("/api/locked", json={"path": "Vault"}).status_code == 200
    doc = _file("In/a.txt")
    for real, made_up in (("Users/Ann/Diary", "Users/Ann/Nothing"), ("Users/Ann", "Users/Nobody"), ("Vault/Taxes", "Vault/Nothing"), ("Vault/Taxes/2025.pdf", "Vault/Taxes/2026.pdf")):
        for way, ask in {"upload link": lambda f: ed.post("/api/upload-links", json={"folder": f}),
                         "share link": lambda f: ed.post("/api/shares", json={"path": f}),
                         "phone": lambda f: ed.post("/api/phone", json={"name": "p", "folder": f}),
                         "upload": lambda f: ed.post("/api/fs/upload", params={"path": f, "name": "b.txt"}, content=b"b"),
                         "new folder": lambda f: ed.post("/api/fs/folder", json={"path": f, "name": "New"}),
                         "rename": lambda f: ed.post("/api/fs/rename", json={"path": f, "name": "New"}),
                         "move there": lambda f: ed.post("/api/fs/move", json={"item_ids": [doc], "to": f}),
                         "PDF": lambda f: ed.post("/api/pdf/save", json={"pages": [], "name": "Out", "folder": f})}.items():
            a, b = ask(real), ask(made_up)
            assert a.status_code in (400, 404) and (a.status_code, a.json()) == (b.status_code, b.json()), (way, real, a.text, b.text)
    # a folder one may know of is still said not to be there
    for r in (ed.post("/api/upload-links", json={"folder": "In/Nothing"}), ed.post("/api/shares", json={"path": "In/Nothing"})):
        assert (r.status_code, r.json()) == (400, {"detail": "Pick a folder inside OneNAS"})


def test_an_upload_link_reaches_no_further_than_who_made_it(cl):
    """An account could make an upload link for Users, the folder all private ones are in, and with a name typed on the
    link's page put files into anybody's."""
    ed, ann = _account(cl, "Ed"), _account(cl, "Ann")
    os.makedirs(_full("Users/Ann/Trip"))
    r = ed.post("/api/upload-links", json={"folder": "Users"})
    assert (r.status_code, r.json()) == (404, {"detail": "not found"})
    send = lambda link, name, who="": _anon().put(link, params={"name": name, "who": who}, content=b"x")
    gone = (409, {"detail": "The folder this link points to isn't there any more"})
    link = _link(ed, ask_name=True)                 # one from before it was refused
    _moved_there("Users")
    assert (send(link, "a.txt", "Ann").status_code, send(link, "a.txt", "Ann").json()) == gone and _names("Users/Ann") == ["Trip"]
    assert send(link, "a.txt", "Ed").status_code == 200 and _names("Users/Ed") == ["a.txt"]
    # a folder Ann shared with Ed is his to look at: no link of his takes files there, one from before that rule neither
    me = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Ed")
    assert ann.post("/api/shared/folders", json={"path": "Users/Ann/Trip", "users": [me]}).status_code == 200
    assert ed.post("/api/upload-links", json={"folder": "Users/Ann/Trip"}).status_code == 403
    trip = _link(ed)
    _moved_there("Users/Ann/Trip")
    assert (send(trip, "c.txt").status_code, send(trip, "c.txt").json()) == gone and _names("Users/Ann/Trip") == []
    # the owner's goes wherever the owner says
    assert send(_link(cl, "Users/Ann/Trip"), "d.txt").status_code == 200 and _names("Users/Ann/Trip") == ["d.txt"]


def test_an_upload_link_is_still_its_makers_when_the_account_gets_another_name(cl):
    """A link knows who made it by the name: by that it's known what the account may do, which private folder
    is its own, and whether it was turned off. Under the old name the link would stop, or go on when it shouldn't."""
    ed = _account(cl, "Ed")
    os.makedirs(_full("Trip"))
    os.makedirs(_full("Users/Ed/Post"))
    me = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Ed")
    trip, post = _link(ed, "Trip"), _link(ed, "Users/Ed/Post")
    send = lambda name: [_anon().put(link, params={"name": name}, content=b"x").status_code for link in (trip, post)]
    assert send("a.txt") == [200, 200]
    for n, name in enumerate(("Eddie", "eddie")):         # a disk that doesn't tell these two apart has one folder for both
        assert cl.put(f"/api/accounts/{me}", json={"name": name}).status_code == 200
        assert send(f"{n}.txt") == [200, 200]
        assert sorted(r["folder"] for r in ed.get("/api/upload-links").json()) == ["Trip", f"Users/{name}/Post"]    # his to end
    assert _names("Trip") == _names("Users/eddie/Post") == ["0.txt", "1.txt", "a.txt"]
    assert cl.put(f"/api/accounts/{me}", json={"disabled": True}).status_code == 200
    assert send("late.txt") == [404, 404] and _names("Trip") == ["0.txt", "1.txt", "a.txt"]


# ---------------------------------------------------------------- whose it is
def _mode(rel):
    return stat.S_IMODE(os.stat(_full(rel)).st_mode)


def _whose(monkeypatch, refused=False):
    """What OneNAS gives to somebody: {path: their uid and gid}. As root it may; as another user it's told no."""
    given = {}

    def chown(path, uid, gid, **k):
        folder, name = os.path.split(path)
        given[os.path.relpath(os.path.join(os.path.realpath(folder), name), os.path.realpath(_root()))] = (uid, gid)
        if refused:
            raise PermissionError(errno.EPERM, os.strerror(errno.EPERM))
    monkeypatch.setattr(os, "chown", chown)
    return given


def _scanned(cl, folder, monkeypatch, tmp_path_factory):
    page = _page(cl, monkeypatch, tmp_path_factory)
    return cl.post("/api/capture/save", json={"pages": [page], "name": "Lease", "folder": folder}).json()["path"]


def _filed(cl, rel):
    """A file that Review files there."""
    from onenas import db
    doc = _file("Docs/bill.pdf", _pdf("one"))
    with db.connect() as c:
        s = c.execute("INSERT INTO suggestions (item_id, from_path, to_path, reason, confidence) VALUES (%s, 'Docs/bill.pdf', %s, 'x', 1) RETURNING id", (doc, rel)).fetchone()["id"]
    assert cl.post(f"/api/suggestions/{s}/approve").json() == {"to_path": rel}


@pytest.mark.parametrize("root", [True, False])
def test_a_folder_onenas_makes_belongs_to_who_the_folder_around_it_does(cl, monkeypatch, tmp_path_factory, root):
    """A folder OneNAS made was its own user's, root's on most, and only for that one to change: over the NAS's own file
    sharing nobody could put anything into it, rename it or delete it."""
    from onenas import config, intake
    monkeypatch.setattr(config, "INBOX_FOLDER", "In/Inbox/New")
    _write("In/Gone/was.txt")
    gone = _file("In/Gone/was.txt")
    assert cl.post("/api/fs/trash", json={"item_ids": [gone]}).json()["trashed"] == 1
    os.rmdir(_full("In/Gone"))
    for made in ("Users", "Photos", "Imports"):
        os.makedirs(_full(made))
        os.chmod(_full(made), 0o775)
    os.chmod(_full("In"), 0o775)
    was, me = set(_all_there()), (os.getuid(), os.getgid())
    given = _whose(monkeypatch, refused=not root)
    assert cl.post("/api/fs/folder", json={"path": "In", "name": "New"}).json() == {"path": "In/New"}
    _filed(cl, "In/Taxes/2026/bill.pdf")
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/In/Gone/was.txt"]}).json()["paths"] == ["In/Gone/was.txt"]
    assert _anon().put(_link(cl, ask_name=True), params={"name": "a.txt", "who": "Kit"}, content=b"x").status_code == 200
    assert _anon().post("/api/send", params={"name": "a.txt"}, content=b"x", headers=_phone(cl, "In/Phones/Kit's")).status_code == 200
    assert _scanned(cl, "In/Scans/Paper", monkeypatch, tmp_path_factory) == "In/Scans/Paper/Lease.pdf"
    assert cl.post("/api/accounts", json={"name": "Kit", "password": OTHER, "role": "editor"}).status_code == 200
    _imported(cl)
    from onenas import db
    with db.connect() as c:
        intake.process_inbox(c)
    made = [p for p in _all_there() if p not in was and os.path.isdir(_full(p)) and p != "Docs"]
    assert made == ["Imports/Google Drive", "In/Gone", "In/Inbox", "In/Inbox/New", "In/Kit", "In/New", "In/Phones", "In/Phones/Kit's", "In/Scans", "In/Scans/Paper",
                    "In/Taxes", "In/Taxes/2026", "Users/Kit"]
    assert {p: oct(_mode(p)) for p in made} == dict.fromkeys(made, oct(0o775))
    whose = {p: (os.stat(_full(os.path.dirname(p))).st_uid, os.stat(_full(os.path.dirname(p))).st_gid) for p in made}
    assert {p: given.get(p) for p in made} == whose and whose["In/New"][0] == me[0]
    # nothing that was there is given to anybody, and the Trash stays OneNAS's own
    assert not set(given) & (was | {"In", ".", "_to_delete"})
    given.clear()
    assert cl.post("/api/fs/trash", json={"item_ids": [_file("In/New/b.txt")]}).json()["trashed"] == 1
    assert given == {} and _mode("_to_delete/In/New") == 0o755
    # a name that's taken is still refused, and a folder that's there is still no trouble
    r = cl.post("/api/fs/folder", json={"path": "In", "name": "New"})
    assert (r.status_code, r.json()) == (409, {"detail": "There's already something with that name here"})
    assert _scanned(cl, "In/Scans/Paper", monkeypatch, tmp_path_factory) == "In/Scans/Paper/Lease (2).pdf"


@pytest.mark.parametrize("root", [True, False])
def test_a_file_that_comes_in_belongs_to_who_its_folder_does(cl, monkeypatch, tmp_path_factory, root):
    """What came from a phone, through an upload link, from a scan or out of an export was OneNAS's own user's, and could
    be read by everybody on the NAS and changed by nobody."""
    os.makedirs(_full("Imports/Google Drive"))
    for folder, rights in (("In", 0o770), ("Imports/Google Drive", 0o750)):
        os.chmod(_full(folder), rights)
    given = _whose(monkeypatch, refused=not root)
    assert _anon().put(_link(cl), params={"name": "link.txt"}, content=b"x").status_code == 200
    assert _anon().post("/api/send", params={"name": "phone.txt"}, content=b"x", headers=_phone(cl)).status_code == 200
    scan, imported = _scanned(cl, "In", monkeypatch, tmp_path_factory), _imported(cl)
    assert [(p, oct(_mode(p))) for p in ("In/link.txt", "In/phone.txt", scan, imported)] == \
        [("In/link.txt", "0o660"), ("In/phone.txt", "0o660"), ("In/Lease.pdf", "0o660"), ("Imports/Google Drive/a.txt", "0o640")]
    # it's given away while it still has its hidden name, so nobody meets it as somebody else's
    whose = [(os.stat(_full(f)).st_uid, os.stat(_full(f)).st_gid) for f in ("In", "In", "In", "Imports/Google Drive")]
    assert [(os.path.dirname(p), w) for p, w in given.items()] == list(zip(("In", "In", "In", "Imports/Google Drive"), whose))
    assert all(os.path.basename(p).startswith(".onenas-") for p in given)


def test_what_is_moved_to_another_drive_stays_whose_it_was(cl, monkeypatch):
    """There it's copied, and the copy was OneNAS's own user's: a file or folder that was moved to an added drive, or
    deleted from one and put back, could no longer be changed by whoever it belonged to."""
    doc = _file("In/a.txt")
    _write("In/Box/Sub/b.txt")
    os.symlink("Sub/b.txt", _full("In/Box/link"))
    os.makedirs(_full("Drive"))
    real, drive = os.rename, os.path.realpath(_full("Drive")) + os.sep

    def rename(src, dst, **k):
        if os.path.realpath(src).startswith(drive) != os.path.realpath(dst).startswith(drive):
            raise OSError(errno.EXDEV, os.strerror(errno.EXDEV))
        return real(src, dst, **k)
    monkeypatch.setattr(os, "rename", rename)
    given = _whose(monkeypatch)
    assert cl.post("/api/fs/move", json={"item_ids": [doc], "folders": ["In/Box"], "to": "Drive"}).json() == {"moved": 2, "errors": []}
    st = os.stat(_full("Drive/a.txt"))
    # the link in it as well: it's copied as the link it is
    assert {p.split("/", 2)[2]: w for p, w in given.items()} == dict.fromkeys(("a.txt", "Box", "Box/Sub", "Box/Sub/b.txt", "Box/link"), (st.st_uid, st.st_gid))
    assert _names("In") == [] and _names("Drive/Box") == ["Sub", "link"] and os.readlink(_full("Drive/Box/link")) == "Sub/b.txt"
    # refused, as it is for any user but root: they're moved all the same
    _whose(monkeypatch, refused=True)
    assert cl.post("/api/fs/move", json={"item_ids": [doc], "folders": ["Drive/Box"], "to": "In"}).json() == {"moved": 2, "errors": []}
    assert _names("In") == ["Box", "a.txt"] and _read("In/Box/Sub/b.txt") == b"x"


@pytest.mark.parametrize("root", [True, False])
def test_a_pdf_changed_in_place_stays_whose_it_was(cl, monkeypatch, root):
    """Pages turned or taken out, something blacked out, a signature, a form: the PDF that came back was OneNAS's own
    user's. Whoever it belonged to couldn't save over it from their computer, and what only they could read all could."""
    doc = _file("In/lease.pdf", _pdf("one", "two"))
    os.chmod(_full("In/lease.pdf"), 0o640)
    os.chmod(_full("In"), 0o775)
    st = os.stat(_full("In/lease.pdf"))
    given = _whose(monkeypatch, refused=not root)
    r = cl.post("/api/pdf/save", json={"replace": doc, "pages": [{"item": doc, "page": 1}]})
    assert r.status_code == 200 and r.json()["path"] == "In/lease.pdf" and _pages("In/lease.pdf") == 1
    assert oct(_mode("In/lease.pdf")) == "0o640"
    (tmp, whose), = given.items()               # before it takes the old one's place, so it's never anybody else's under that name
    assert os.path.dirname(tmp) == "In" and os.path.basename(tmp).startswith(".onenas-") and whose == (st.st_uid, st.st_gid)
    # a new one is its folder's, as an upload is
    new = [cl.post("/api/pdf/save", json={"pages": [{"item": doc, "page": 0}], "name": "copy", "folder": "In"}).json()["path"],
           *(m["path"] for m in cl.post("/api/pdf/split", json={"item": _file("In/two.pdf", _pdf("one", "two")), "every": 1}).json()["made"])]
    assert new == ["In/copy.pdf", "In/two - part 1.pdf", "In/two - part 2.pdf"] and {oct(_mode(p)) for p in new} == {"0o664"} and len(given) == 4


def _pages(rel):
    import pikepdf
    with pikepdf.open(_full(rel)) as pdf:
        return len(pdf.pages)


@pytest.mark.parametrize("root", [True, False])
def test_a_document_edited_in_the_browser_stays_whose_it_was(cl, monkeypatch, tmp_path_factory, root):
    """The Document editor add-on writes the file anew with every save: its rights stayed, its owner didn't. And what it
    was writing when the disk was full stayed in the folder."""
    from onenas import db
    monkeypatch.setenv("STATE_DIR", str(tmp_path_factory.mktemp("state")))
    add_addons(("docedit",))
    from addon_docedit import docedit
    doc = _file("In/letter.docx", b"first")
    os.chmod(_full("In/letter.docx"), 0o640)
    st = os.stat(_full("In/letter.docx"))
    given = _whose(monkeypatch, refused=not root)
    with db.connect() as c:
        docedit.save_bytes(c, doc, b"second")
    assert _read("In/letter.docx") == b"second" and oct(_mode("In/letter.docx")) == "0o640" and list(given.values()) == [(st.st_uid, st.st_gid)]
    # the disk fills up while the next one is written: the file is as it was, and nothing half written is left
    real = os.fdopen

    def full_disk(fd, *a, **k):
        f = real(fd, *a, **k)
        f.write(b"th")
        f.close()
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
    with monkeypatch.context() as m, db.connect() as c:
        m.setattr(docedit.os, "fdopen", full_disk)
        with pytest.raises(OSError):
            docedit.save_bytes(c, doc, b"third")
    assert _names("In") == ["letter.docx"] and _read("In/letter.docx") == b"second"


# ---------------------------------------------------------------- a slow disk, and everybody else
def test_a_slow_disk_holds_up_the_upload_and_nobody_else(cl, monkeypatch):
    """What's sent in Browse was written by the one loop that answers everybody. Each time the disk couldn't keep up,
    every page, every photo and the film somebody was watching waited along."""
    import asyncio
    import httpx2 as httpx              # what the test client itself is made of
    from onenas import api
    stuck, answered, waited = threading.Event(), threading.Event(), []

    class Slow(io.FileIO):              # a disk that takes its time: until somebody else has got their page
        def write(self, b):
            stuck.set()
            waited.append(answered.wait(20))    # it's set in a moment, however busy the machine is; never, if this is the loop
            return super().write(b)
    monkeypatch.setattr(os, "fdopen", lambda fd, mode: Slow(fd, mode))

    async def both():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://testserver", cookies=cl.cookies) as c:
            sent = asyncio.create_task(c.post("/api/fs/upload", params={"path": "In", "name": "film.mp4"}, content=b"x" * 3000))
            while not stuck.is_set():
                await asyncio.sleep(.01)
            page = await c.get("/api/stats")
            answered.set()
            return page, await sent
    page, sent = asyncio.run(both())
    assert waited and all(waited) and page.status_code == 200
    assert sent.json()["path"] == "In/film.mp4" and sent.json()["bytes"] == os.path.getsize(_full("In/film.mp4")) == 3000


def _on_the_loop():
    """Whether it's the loop that answers everybody that gets here, or a thread beside it."""
    import asyncio
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


def _stops_half_way(method, path, query, **headers):
    """A file whose sender goes away in the middle of it: the page is closed, the phone is out of range."""
    import asyncio
    from starlette.requests import ClientDisconnect
    from onenas import api
    said = [{"type": "http.request", "body": b"half of it", "more_body": True}, {"type": "http.disconnect"}]

    async def receive():
        return said.pop(0)

    async def send(msg):
        pass                            # nobody is there to hear it
    with pytest.raises(ClientDisconnect):
        asyncio.run(api.app({"type": "http", "method": method, "path": path, "query_string": query, "client": ("testclient", 1), "server": ("testserver", 80),
                             "scheme": "http", "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()]}, receive, send))


@pytest.mark.parametrize("way", ["Browse", "an upload link", "a phone", "a scan"])
def test_nothing_of_what_comes_in_is_done_by_the_loop_itself(cl, monkeypatch, tmp_path_factory, way):
    """Nor may the loop do the rest that waits for the disk or the database (the temporary file, the name, the index, the
    activity log), or look for the corners of a page in a photo, which takes the NAS a while."""
    from onenas import activity, auth, capture, db, files, organize, scanner
    link, key = _link(cl), _phone(cl)
    send = {"Browse": lambda: cl.post("/api/fs/upload", params={"path": "In", "name": "a.txt"}, content=b"mine"),
            "an upload link": lambda: _anon().put(link, params={"name": "a.txt"}, content=b"mine"),
            "a phone": lambda: _anon().post("/api/send", params={"name": "a.txt"}, content=b"mine", headers=key),
            "a scan": lambda: _page(cl, monkeypatch, tmp_path_factory)}[way]
    steps = [(capture, "find_page")] if way == "a scan" else [
        (files, "_into" if way != "Browse" else "_fits"), (files.tempfile, "mkstemp"), (organize, "match_owner"), (organize, "place"),
        (scanner, "index_one"), (activity, "log"), (db, "connect")]
    seen = {}

    def noted(where, name):
        real = getattr(where, name)

        def call(*a, **k):
            seen[name] = seen.get(name, False) or _on_the_loop()
            return real(*a, **k)
        monkeypatch.setattr(where, name, call)
    for step in steps:
        noted(*step)
    opened = os.fdopen

    class Stored(io.FileIO):            # to a network drive, closing a file sends what's still on its way there, and waits
        def close(self):
            if not self.closed:
                seen["close"] = seen.get("close", False) or _on_the_loop()
            super().close()
    monkeypatch.setattr(os, "fdopen", lambda fd, mode="r", *a, **k: Stored(fd, mode) if mode == "wb" else opened(fd, mode, *a, **k))
    r = send()
    assert way == "a scan" or r.status_code == 200, r.text
    assert seen == {name: False for name in [name for _, name in steps] + ["close"] * (way != "a scan")}
    if way == "a scan":
        return
    assert _names("In") == ["a.txt"] and _read("In/a.txt") == b"mine"
    # what stops half way goes again, off the loop too: a big one can take the disk a while
    noted(os, "unlink")
    _stops_half_way(*{"Browse": ("POST", "/api/fs/upload", b"path=In&name=b.txt"), "an upload link": ("PUT", link, b"name=b.txt"),
                      "a phone": ("POST", "/api/send", b"name=b.txt")}[way], Cookie=f"{auth.COOKIE}={cl.cookies[auth.COOKIE]}", **key)
    assert seen["unlink"] is seen["close"] is False and _names("In") == ["a.txt"]


# ---------------------------------------------------------------- names
TOO_LONG = {"detail": "That name is too long. Use a shorter one."}


def test_a_name_thats_too_long_is_refused_in_words(cl, monkeypatch):
    """A name of more than 200 letters was turned down before OneNAS's own check, with a list where the pages expect a
    sentence: "couldn't upload 1 (….pdf: [object Object])", and no more than that on an upload link's page."""
    os.makedirs(_full("Drop"))
    link, named = _link(cl), _link(cl, "Drop", ask_name=True)
    for name in ("a" * 197 + ".pdf", "a" * 1500 + ".pdf"):
        for r in (cl.post("/api/fs/upload", params={"path": "In", "name": name}, content=b"x"),
                  _anon().put(link, params={"name": name}, content=b"x"),
                  _anon().put(named, params={"name": name, "who": "Kit"}, content=b"x")):
            assert (r.status_code, r.json()) == (400, TOO_LONG), len(name)
    # and one the link's disk can't take, though others do (an encrypted shared folder: 143 bytes), before all of it is sent
    with monkeypatch.context() as m:
        m.setattr(os, "pathconf", lambda path, what: 143)
        r = _anon().put(link, params={"name": "a" * 150 + ".pdf"}, content=b"x")
        assert (r.status_code, r.json()) == (400, TOO_LONG)
    assert _names("In") == [] and _names("Drop") == []          # no folder for who was turned down either
    longest = "a" * 196 + ".pdf"
    assert cl.post("/api/fs/upload", params={"path": "In", "name": longest}, content=b"x").json()["path"] == f"In/{longest}"
    assert _anon().put(named, params={"name": longest, "who": "Kit"}, content=b"x").status_code == 200 and _names("Drop/Kit") == [longest]


def test_a_number_at_the_end_of_a_name_isnt_taken_for_an_ending(cl):
    """"Scan 10.30.05" sent from a phone, as a photo or as a PDF, was stored like that: ".05" passed for its ending. It was
    of no kind that is shown or read."""
    from onenas import db
    key = _phone(cl)

    def sent(name, kind="image/jpeg", body=JPEG):
        r = _anon().post("/api/send", params={"name": name}, content=body, headers={**key, "Content-Type": kind})
        assert r.status_code == 200 and _read(f"In/{r.json()['name']}") == body, r.text
        return r.json()["name"]
    assert sent("Scan 10.30.05") == "Scan 10.30.05.jpg" and sent("Scan 10.30.06", "application/pdf", b"%PDF-1.7") == "Scan 10.30.06.pdf"
    assert sent("Scan 10.30.07", "application/octet-stream") == "Scan 10.30.07.jpg"        # known by its first bytes
    assert sent("Report v1.2", "application/pdf", b"%PDF-1.7 two") == "Report v1.2.pdf"
    with db.connect() as c:
        kinds = {r["name"]: (r["ext"], r["kind"]) for r in c.execute("SELECT name, ext, kind FROM items").fetchall()}
    assert kinds["Scan 10.30.05.jpg"] == (".jpg", "image") and kinds["Scan 10.30.06.pdf"][0] == ".pdf"
    # an ending stays one: with a letter in it, or a number after one, as the parts of a big file have
    for name, kind in (("IMG_1.JPG", "image/jpeg"), ("a song 2.0.mp3", "image/jpeg"), ("clip.3gp", "image/jpeg"), ("big.pdf.001", "application/pdf"),
                       ("Scan 10.30.05", "binary/octet-stream")):          # the last is how the iPhone app says "as it is"
        assert sent(name, kind) == name
    assert sent("Notes 1.2", "application/octet-stream", b"of no kind that's known") == "Notes 1.2"
    # nor is it one after a letter, when what's sent is said to be a photo or a PDF. Without a word on that, it may be a part
    assert sent("Invoice No.5", "application/pdf", b"%PDF-1.7 no. 5") == "Invoice No.5.pdf" and sent("Apt.12") == "Apt.12.jpg"
    assert sent("Rechnung.Nr.7", "application/pdf", b"%PDF-1.7 no. 7") == "Rechnung.Nr.7.pdf"
    film = b"\0\0\0\x20ftypisom" + b"\0" * 20
    assert sent("film.001", "application/octet-stream", film) == "film.001" and sent("notes.final", "application/pdf", b"%PDF-1.7 f") == "notes.final"


# ---------------------------------------------------------------- filing by itself
def test_a_file_that_cant_be_moved_doesnt_hold_up_the_other_sure_ones(cl, monkeypatch):
    """With auto-filing on, one file in the inbox that the disk had no room for elsewhere ended the round there: the other
    sure ones waited, and so did mail and the inbox itself, until the intake container had rested for half a minute."""
    from onenas import config, db, intake
    monkeypatch.setattr(config, "AUTO_FILE", True)
    monkeypatch.setattr(config, "INBOX_FOLDER", "In")
    with db.connect() as c:
        for name in ("a.txt", "b.txt", "c.txt"):
            c.execute("INSERT INTO suggestions (item_id, from_path, to_path, confidence) VALUES (%s, %s, %s, 0.95)", (_file(f"In/{name}"), f"In/{name}", f"Rentals/{name}"))
        real = os.rename

        def rename(src, dst, **k):
            if os.path.basename(src) == "a.txt":
                raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
            return real(src, dst, **k)
        monkeypatch.setattr(os, "rename", rename)
        assert intake.auto_file(c) == 2
        assert _names("Rentals") == ["b.txt", "c.txt"] and _names("In") == ["a.txt"]
        # the one that stayed says why, in Review's history, and isn't tried again by itself
        said = {r["from_path"]: (r["status"], r["error"]) for r in c.execute("SELECT from_path, status, error FROM suggestions").fetchall()}
        assert said == {"In/a.txt": ("failed", "[Errno 28] No space left on device"), "In/b.txt": ("approved", None), "In/c.txt": ("approved", None)}
        assert intake.auto_file(c) == 0


def test_a_scan_that_cant_be_opened_doesnt_hold_up_the_inbox(cl, monkeypatch):
    """A drawing scanned in one piece, with more dots than the imaging library opens, ended the intake's round each time,
    for good: nothing else in the inbox was looked at, and no mail came in."""
    from PIL import Image
    from onenas import db, intake
    scanned, drawing = _scanner(monkeypatch), io.BytesIO()
    Image.new("1", (400, 400)).save(drawing, "TIFF", compression="group4")
    scanned("Inbox/a drawing.tif", drawing.getvalue())
    scanned("Inbox/b.pdf", b"%PDF-1.7 a picture of a page")
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)
    with db.connect() as c:
        assert intake.process_inbox(c) == 2 and _read("Inbox/a drawing.tif") == drawing.getvalue()
        assert _read("Inbox/b.pdf").startswith(b"%PDF-1.7 with text") and _names("Inbox") == ["a drawing.tif", "b.pdf"]
        assert c.execute("SELECT result FROM intake_seen WHERE path = 'Inbox/a drawing.tif'").fetchone()["result"].startswith("ocr failed: Image size")
        assert intake.process_inbox(c) == 0
        # the same for one that's asked for on its page
        doc = c.execute("SELECT id, path FROM items WHERE path = 'Inbox/a drawing.tif'").fetchone()
        assert intake.convert_item(c, doc) is False
        assert c.execute("SELECT ocr_state FROM items WHERE id = %s", (doc["id"],)).fetchone()["ocr_state"] == "failed"


def test_an_email_that_cant_be_saved_doesnt_hold_up_the_ones_after_it(cl, monkeypatch, caplog):
    """An attachment with a long name in Cyrillic or Japanese letters got one the disk doesn't take, and each check of the
    mailbox ended at that email: nothing that came after it was imported any more. One of more than 120 letters lost its ending."""
    from onenas import config, db, intake, mail, organize
    from test_intake import FakeIMAP, _mail
    for k, v in {"INBOX_FOLDER": "Inbox", "MAIL_ENABLED": True, "MAIL_HOST": "imap.test", "MAIL_USER": "u", "MAIL_PASSWORD": "p", "MAIL_FOLDER": "INBOX",
                 "MAIL_ONLY_UNREAD": True, "MAIL_FROM": [], "MAIL_AFTER": "read"}.items():
        monkeypatch.setattr(config, k, v)
    sent = lambda who, subject, name: _mail(f'"{who}" <pat@example.com>', subject, [(name, b"%PDF-1.7 " + subject.encode(), "application/pdf")])
    long, link = "\u0434\u043e\u0433\u043e\u0432\u043e\u0440 " * 14, os.link

    def linux(src, dst, **k):               # where a name has 255 bytes at most. Here it may be 255 letters
        if len(os.fsencode(os.path.basename(dst))) > 255:
            raise OSError(errno.ENAMETOOLONG, os.strerror(errno.ENAMETOOLONG), dst)
        return link(src, dst, **k)
    monkeypatch.setattr(os, "link", linux)
    monkeypatch.setattr(os, "rename", linux)
    with db.connect() as c:
        assert mail.run(c, client=FakeIMAP([sent("\u041f\u0435\u0442\u0440", "one", f"{long}.pdf"), sent("Pat", "two", "b.pdf")])) == 2
        assert db.get_state(c, "mail_error") == ""
    one, two = sorted(_names("Inbox"), key=len, reverse=True)
    assert two == "2026-12-15 Pat - b.pdf" and one.startswith("2026-12-15 \u041f\u0435\u0442\u0440 - \u0434\u043e\u0433\u043e\u0432\u043e\u0440 ") and one.endswith("\u0440.pdf")
    assert len(one.encode()) <= 240 and _read(f"Inbox/{one}") == b"%PDF-1.7 one"
    # One there's no room for says so on the Status page, and comes in with a later check. All of it: the attachment that
    # did fit was stored again each time
    owner, tries = organize.match_owner, []
    box = [_mail("Pat <pat@example.com>", "Lease", [("plan.pdf", b"%PDF-1.7 a plan", "application/pdf"), ("lease.pdf", b"%PDF-1.7 Lease", "application/pdf")]),
           sent("Pat", "Bill", "bill.pdf")]

    def full(path, ref):
        if _read(os.path.relpath(path, _root())) == b"%PDF-1.7 Lease":
            tries.append(path)
            _no(errno.ENOSPC)()
        owner(path, ref)
    with monkeypatch.context() as m, db.connect() as c:
        m.setattr(intake, "match_owner", full)
        for _ in range(2):
            mail.run(c, client=FakeIMAP(box))
            assert sorted(set(_names("Inbox")) - {one, two}) == ["2026-12-15 Pat - bill.pdf"]
            assert db.get_state(c, "mail_error") == "An email couldn't be imported: No space left on device"
        assert len(tries) == 2
        m.undo()
        assert mail.run(c, client=FakeIMAP(box)) == 2 and db.get_state(c, "mail_error") == ""
    assert sorted(set(_names("Inbox")) - {one, two}) == [f"2026-12-15 Pat - {n}.pdf" for n in ("bill", "lease", "plan")]
    # and one that can't even be read: Python's reader of senders gives up on some that aren't written as they should be
    box, wanted = [sent("Odd", "odd", "odd.pdf"), sent("Pat", "Last", "last.pdf")], mail.wanted
    monkeypatch.setattr(mail, "wanted", lambda msg: [][0] if msg["Subject"] == "odd" else wanted(msg))
    with db.connect() as c:
        mail.run(c, client=FakeIMAP(box))
        assert "couldn't import the email \u201codd\u201d" in caplog.text            # which one it was is only in the log
        assert "2026-12-15 Pat - last.pdf" in _names("Inbox") and db.get_state(c, "mail_error") == "An email couldn't be imported: list index out of range"


# ---------------------------------------------------------------- the copy off-site
def _left_out(rel, patterns):
    """Whether rclone's --exclude leaves this file out, as its manual has it: ** is anything, * is anything up to a slash,
    and a pattern that doesn't begin with a slash may begin after any slash of the path."""
    return any(re.search(("^" if p.startswith("/") else "(^|/)") + re.escape(p.lstrip("/")).replace(r"\*\*", ".*").replace(r"\*", "[^/]*") + "$", rel)
               for p in patterns)


@pytest.mark.parametrize("real", [False, pytest.param(True, marks=pytest.mark.skipif(not shutil.which("rclone"), reason="rclone not installed"))])
def test_a_file_thats_still_on_its_way_in_isnt_copied_off_site(cl, monkeypatch, tmp_path_factory, real):
    """What OneNAS is still writing has a hidden name of its own, in the folder it's for. The nightly copy left out OneNAS's
    folders of such names, but not its files: half a film went off-site, and stayed there as a deleted file for weeks."""
    from onenas import config, db, offsite, offsite_files
    for k in ("OFFSITE_KIND", "OFFSITE_BUCKET", "OFFSITE_KEY_ID", "OFFSITE_SECRET", "OFFSITE_PASSPHRASE", "FILES_OFFSITE"):
        monkeypatch.setattr(config, k, getattr(config, k))      # put back after the test
    monkeypatch.setenv("OFFSITE_TEST_DIR", str(tmp_path_factory.mktemp("remote")))
    assert cl.put("/api/settings", json={"offsite_kind": "s3", "offsite_bucket": "b", "offsite_key_id": "a made-up key", "offsite_secret": "a made-up secret",
                                         "offsite_passphrase": "a long passphrase", "files_offsite": "In"}).status_code == 200
    # a folder called _to_delete inside a chosen folder is yours and goes along: the Trash is the one at the top of the NAS
    own = ["a.txt", "Sub/b.txt", "Sub/.hidden", "my.onenas-notes.txt", "_to_delete/d.txt"]
    for rel in (*own, ".onenas-upload-k3j", "Sub/.onenas-import", "Sub/.onenas-move-1/Box/c.txt"):
        _write(f"In/{rel}")
    copied = []

    def rclone(args, timeout=0):
        if args[0] == "sync":
            leave = [args[n + 1] for n, a in enumerate(args) if a == "--exclude"]
            for d, _, names in os.walk(args[1]):
                copied.extend(r for n in names if not _left_out(r := os.path.relpath(os.path.join(d, n), args[1]), leave))
        return ""
    with monkeypatch.context() as m, db.connect() as c:
        if not real:
            m.setattr(offsite, "_rclone", rclone)
            m.setattr(offsite_files, "restore_check", lambda fs: {"ok": True, "checked": 0, "bad": []})
        assert offsite_files.run(c, force=True) is True
        if real:
            copied = offsite._rclone(["lsf", "files:current/In", "-R", "--files-only"]).splitlines()
    assert sorted(copied) == sorted(own)
