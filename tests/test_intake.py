"""Inbox folder, searchable PDFs, restore, auto-filing, email import."""
import os, shutil, subprocess, time
from email.message import EmailMessage

import pytest
from conftest import reset_db, client

ROOT = "/tmp/nas2"
HAS_OCR = shutil.which("ocrmypdf") and shutil.which("tesseract") and shutil.which("gs")


def _scan_image(path, text):
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", (1700, 2200), "white")
    f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 56)
    ImageDraw.Draw(im).text((150, 250), text, font=f, fill="black")
    if path.endswith(".pdf"):
        im.save(path, resolution=200)
    else:
        im.save(path, dpi=(200, 200))


def _text_pdf(path, text):
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(path); c.drawString(72, 720, text); c.save()


def _age(path, seconds=120):
    t = time.time() - seconds
    os.utime(path, (t, t))


def _pdftext(path):
    return subprocess.run(["pdftotext", path, "-"], capture_output=True, text=True).stdout


@pytest.fixture
def nas():
    shutil.rmtree(ROOT, ignore_errors=True)
    os.makedirs(f"{ROOT}/Inbox"); os.makedirs(f"{ROOT}/Rentals")
    reset_db()
    from onenas import config, db
    db.init()
    config.invalidate()
    config.INBOX_FOLDER, config.OCR_INBOX, config.AUTO_FILE, config.AUTO_FILE_MIN = "Inbox", True, False, 0.9
    config.MAIL_ENABLED, config.MAIL_PASSWORD, config.MAIL_FROM, config.MAIL_FOLDER = False, "", [], "INBOX"
    c = db.connect()
    yield c
    c.close()


@pytest.mark.skipif(not HAS_OCR, reason="OCRmyPDF/Tesseract/Ghostscript not installed")
def test_inbox_makes_scans_searchable_and_restores(nas):
    from onenas import intake
    _scan_image(f"{ROOT}/Inbox/bill.pdf", "DUKE ENERGY INVOICE 142.17")
    _scan_image(f"{ROOT}/Inbox/receipt.jpg", "HOME DEPOT RECEIPT 54.20")
    _text_pdf(f"{ROOT}/Inbox/letter.pdf", "This letter already has a text layer with plenty of words.")
    open(f"{ROOT}/Inbox/notes.txt", "w").write("plain text")
    open(f"{ROOT}/Inbox/copying.pdf", "wb").write(b"%PDF-1.4 still copying")   # too new: left alone
    for f in ("bill.pdf", "receipt.jpg", "letter.pdf", "notes.txt"):
        _age(f"{ROOT}/Inbox/{f}")

    assert intake.process_inbox(nas) == 4
    assert "DUKE ENERGY" in _pdftext(f"{ROOT}/Inbox/bill.pdf")
    assert "HOME DEPOT" in _pdftext(f"{ROOT}/Inbox/receipt.pdf")
    assert not os.path.exists(f"{ROOT}/Inbox/receipt.jpg")
    assert os.path.isfile(f"{ROOT}/_originals/Inbox/bill.pdf") and os.path.isfile(f"{ROOT}/_originals/Inbox/receipt.jpg")
    assert not os.path.exists(f"{ROOT}/_originals/Inbox/letter.pdf")      # already had text
    assert not [d for d in os.listdir(f"{ROOT}/Inbox") if d.startswith(".onenas-")]
    # indexed right away, without waiting for the hourly scan; originals and new files ignored
    paths = {r["path"]: r for r in nas.execute("SELECT path, ocr_state FROM items")}
    assert set(paths) == {"Inbox/bill.pdf", "Inbox/receipt.pdf", "Inbox/letter.pdf", "Inbox/notes.txt", "Inbox/copying.pdf"}
    assert paths["Inbox/bill.pdf"]["ocr_state"] == "done"
    assert nas.execute("SELECT count(*) AS n FROM conversions WHERE item_id IS NOT NULL").fetchone()["n"] == 2
    assert intake.process_inbox(nas) == 0                                   # nothing new
    _age(f"{ROOT}/Inbox/copying.pdf")
    assert intake.process_inbox(nas) == 1                                   # now it's settled (fails OCR, kept)
    assert os.path.isfile(f"{ROOT}/Inbox/copying.pdf")
    assert intake.process_inbox(nas) == 0                                   # failure not retried forever

    # restore the original photo; the PDF version goes to _to_delete, never deleted
    cid = nas.execute("SELECT id FROM conversions WHERE path='Inbox/receipt.pdf'").fetchone()["id"]
    assert intake.restore(nas, cid) == "Inbox/receipt.jpg"
    assert os.path.isfile(f"{ROOT}/Inbox/receipt.jpg") and os.path.isfile(f"{ROOT}/_to_delete/Inbox/receipt.pdf")
    assert nas.execute("SELECT ext, status FROM items WHERE path='Inbox/receipt.jpg'").fetchone() == {"ext": ".jpg", "status": "new"}


@pytest.mark.skipif(not HAS_OCR, reason="OCRmyPDF/Tesseract/Ghostscript not installed")
def test_queue_from_web_and_api(nas):
    from fastapi.testclient import TestClient
    from onenas import api, intake, scanner
    os.makedirs(f"{ROOT}/Taxes")
    _scan_image(f"{ROOT}/Taxes/w2.pdf", "FORM W-2 WAGE AND TAX STATEMENT")
    _text_pdf(f"{ROOT}/Taxes/1099.pdf", "Form 1099 with a real text layer, lots of letters here.")
    open(f"{ROOT}/Taxes/sheet.xlsx", "wb").write(b"x")
    scanner.scan(nas)
    cl = client()
    ids = {r["path"]: r["id"] for r in nas.execute("SELECT id, path FROM items")}
    assert cl.post(f"/api/items/{ids['Taxes/sheet.xlsx']}/searchable").status_code == 400
    assert cl.post(f"/api/items/{ids['Taxes/w2.pdf']}/searchable").json() == {"ok": True}
    assert cl.post("/api/searchable/all").json() == {"queued": 1}            # 1099; w2 already queued
    assert cl.get("/api/intake").json()["ocr"] == {"queued": 2}
    while intake.process_queue(nas):
        pass
    st = {r["path"]: r["ocr_state"] for r in nas.execute("SELECT path, ocr_state FROM items WHERE ext='.pdf'")}
    assert st == {"Taxes/w2.pdf": "done", "Taxes/1099.pdf": "skipped"}
    assert "W-2" in _pdftext(f"{ROOT}/Taxes/w2.pdf")
    it = cl.get(f"/api/items/{ids['Taxes/w2.pdf']}").json()
    assert it["ocr_state"] == "done" and it["conversion"]["original"] == "_originals/Taxes/w2.pdf"
    assert cl.post(f"/api/conversions/{it['conversion']['id']}/restore").json()["path"] == "Taxes/w2.pdf"
    assert "W-2" not in _pdftext(f"{ROOT}/Taxes/w2.pdf")
    assert cl.post(f"/api/conversions/{it['conversion']['id']}/restore").status_code == 409


def test_auto_file_only_when_sure(nas):
    from onenas import config, intake, scanner
    for n in ("a.txt", "b.txt"):
        open(f"{ROOT}/Inbox/{n}", "w").write(n)
    scanner.scan(nas)
    ids = {r["path"]: r["id"] for r in nas.execute("SELECT id, path FROM items")}
    for p, conf in (("Inbox/a.txt", 0.95), ("Inbox/b.txt", 0.8)):
        nas.execute("INSERT INTO suggestions (item_id, from_path, to_path, confidence) VALUES (%s,%s,%s,%s)",
                    (ids[p], p, "Rentals/" + p.split("/")[1], conf))
    assert intake.auto_file(nas) == 0                                       # off by default
    config.AUTO_FILE = True
    assert intake.auto_file(nas) == 1
    assert os.path.isfile(f"{ROOT}/Rentals/a.txt") and os.path.isfile(f"{ROOT}/Inbox/b.txt")
    assert nas.execute("SELECT count(*) AS n FROM moves").fetchone()["n"] == 1   # undoable from History


class FakeIMAP:
    def __init__(self, msgs, move_ok=True):
        self.msgs = {str(i + 1).encode(): m for i, m in enumerate(msgs)}
        self.flags = {u: set() for u in self.msgs}
        self.moved, self.created, self.move_ok = [], [], move_ok

    def select(self, folder, readonly=False):
        return ("OK", [str(len(self.msgs)).encode()]) if folder == '"INBOX"' else ("NO", [b"no such folder"])

    def create(self, folder):
        self.created.append(folder); return ("OK", [])

    def logout(self):
        return ("BYE", [])

    def uid(self, cmd, *args):
        if cmd == "SEARCH":
            unseen = [u for u in self.msgs if "\\Seen" not in self.flags[u] and u not in self.moved]
            return "OK", [b" ".join(unseen if "UNSEEN" in args else list(self.msgs))]
        uid = args[0]
        if cmd == "FETCH":
            return "OK", [(b"1 (UID 1 BODY[] {n}", self.msgs[uid].as_bytes()), b")"]
        if cmd == "STORE":
            self.flags[uid].add("\\Seen"); return "OK", []
        if cmd == "MOVE":
            if not self.move_ok:
                return "NO", [b"MOVE not supported"]
            self.moved.append(uid); return "OK", []


def _mail(frm, subject, attach=(), mid=None, auth=None):
    m = EmailMessage()
    if auth:                         # what the receiving provider adds at the top
        m["Authentication-Results"] = auth
    m["From"], m["To"], m["Subject"] = frm, "will@example.com", subject
    m["Date"] = "Tue, 15 Dec 2026 09:30:00 -0500"
    m["Message-ID"] = mid or f"<{abs(hash(subject))}@example.com>"
    m.set_content("See attached.")
    for name, data, ctype in attach:
        maintype, subtype = ctype.split("/")
        m.add_attachment(data, maintype=maintype, subtype=subtype, filename=name)
    return m


def _mail_config(**kw):
    from onenas import config
    config.MAIL_ENABLED, config.MAIL_HOST, config.MAIL_USER, config.MAIL_PASSWORD = True, "imap.test", "u", "p"
    config.MAIL_FOLDER, config.MAIL_ONLY_UNREAD, config.MAIL_FROM, config.MAIL_AFTER = "INBOX", True, [], "read"
    for k, v in kw.items():
        setattr(config, k, v)


def test_email_import(nas):
    from onenas import db, mail
    _mail_config()
    pdf = b"%PDF-1.4 bill " + b"x" * 500
    logo = b"\x89PNG" + b"0" * 2000
    photo = b"\xff\xd8" + b"1" * 50_000
    msgs = [
        _mail('"Duke Energy" <billing@duke-energy.com>', "Your bill", [("bill.pdf", pdf, "application/pdf"),
                                                                        ("logo.png", logo, "image/png")]),
        _mail("receipts@homedepot.com", "Receipt", [("../../etc/receipt photo.jpg", photo, "image/jpeg"),
                                                    ("tracker.exe", b"MZ", "application/octet-stream")]),
        _mail("friend@example.com", "Hi", []),
    ]
    imap = FakeIMAP(msgs)
    assert mail.run(nas, client=imap) == 2
    files = sorted(os.listdir(f"{ROOT}/Inbox"))
    assert files == ["2026-12-15 Duke Energy - bill.pdf", "2026-12-15 Homedepot - etc receipt photo.jpg"]
    assert open(f"{ROOT}/Inbox/2026-12-15 Duke Energy - bill.pdf", "rb").read() == pdf
    assert imap.flags[b"1"] == {"\\Seen"} and imap.flags[b"3"] == set()     # no attachments: left unread
    assert mail.run(nas, client=FakeIMAP(msgs)) == 0                        # same emails: not imported twice
    assert db.get_state(nas, "mail_error") == ""

    # sender filter + move after import (falls back to "mark read" without MOVE support)
    _mail_config(MAIL_FROM=["duke-energy"], MAIL_AFTER="move", MAIL_MOVE_TO="OneNAS")
    new = [_mail('"Duke Energy" <billing@duke-energy.com>', "January bill", [("jan.pdf", pdf, "application/pdf")], auth="mx.google.com; dkim=pass header.i=@duke-energy.com; spf=pass smtp.mailfrom=bounce.duke-energy.com; dmarc=pass header.from=duke-energy.com"),
           _mail("spam@shop.com", "Deal", [("deal.pdf", pdf, "application/pdf")])]
    imap = FakeIMAP(new)
    assert mail.run(nas, client=imap) == 1 and imap.moved == [b"1"] and imap.created == ['"OneNAS"']
    assert imap.flags[b"2"] == set()
    imap = FakeIMAP([_mail("billing@duke-energy.com", "Feb", [("feb.pdf", pdf, "application/pdf")], auth="mx.google.com; dkim=pass header.i=@duke-energy.com; spf=pass smtp.mailfrom=bounce.duke-energy.com; dmarc=pass header.from=duke-energy.com")], move_ok=False)
    assert mail.run(nas, client=imap) == 1 and imap.flags[b"1"] == {"\\Seen"}

    _mail_config(MAIL_FOLDER="Bills")
    assert mail.run(nas, client=FakeIMAP([])) == 0
    assert "no mail folder" in db.get_state(nas, "mail_error")


def test_settings_and_mail_test_endpoint(nas):
    from fastapi.testclient import TestClient
    from onenas import api, config
    cl = client()
    v = cl.get("/api/settings").json()["values"]
    assert v["inbox_folder"] == "Inbox" and v["mail_password"] == {"set": False} and v["mail_after"] == "read"
    r = cl.put("/api/settings", json={"mail_from": "duke, Home Depot", "ocr_lang": "eng+deu; rm", "mail_password": "s3cret"})
    assert r.status_code == 200
    config.invalidate()
    v = cl.get("/api/settings").json()["values"]
    assert v["mail_from"] == ["duke", "Home Depot"] and v["mail_password"] == {"set": True}
    assert config.OCR_LANG == "eng"     # junk rejected
    t = cl.post("/api/setup/test", json={"service": "mail", "host": "127.0.0.1", "port": 1, "user": "u", "token": "pw"}).json()
    assert t["ok"] is False and "Couldn't reach" in t["message"]
    assert cl.get("/api/intake").json()["online"] is False
    assert cl.post("/api/mail/check").json() == {"ok": True}


def test_sender_filter_cant_be_fooled():
    """A look-alike name or a forged From line doesn't pass the sender list."""
    from onenas import mail
    _mail_config(MAIL_FROM=["duke-energy.com", "statements@", "alerts@bank.com", "homedepot"])
    ok = "mx.google.com; dkim=pass header.d=duke-energy.com; spf=pass smtp.mailfrom=duke-energy.com; dmarc=pass"
    good = lambda frm, auth=ok: mail.wanted(_mail(frm, "x", auth=auth))
    assert good('"Duke Energy" <billing@duke-energy.com>')
    assert good("billing@mail.duke-energy.com", "mx; dkim=pass header.d=duke-energy.com")       # aligned subdomain
    assert good("statements@duke-energy.com")
    assert good("orders@homedepot.com", "mx; dmarc=pass")
    assert not good('"Duke Energy" <billing@duke-energy.com.evil.io>', "mx; dmarc=pass")      # look-alike domain
    assert not good('"Duke Energy" <pay@evil.io>', "mx; dmarc=pass")                         # name only
    assert not good("billing@duke-energy.com", None)                                         # nothing verified it
    assert not good("billing@duke-energy.com", "mx; spf=fail smtp.mailfrom=evil.io; dmarc=fail")
    assert not good("billing@duke-energy.com", "mx; dkim=pass header.d=evil.io; spf=pass smtp.mailfrom=evil.io")
    assert not good("alerts@bank.com.evil.io", "mx; dmarc=pass")
    # a forged "pass" lower down doesn't count: only the provider's header at the top does
    m = _mail("billing@duke-energy.com", "x", auth="mx.google.com; dmarc=fail")
    m["Authentication-Results"] = "forged; dmarc=pass"
    assert not mail.wanted(m)
    _mail_config(MAIL_FROM=[])
    assert mail.wanted(_mail("anyone@example.com", "x"))                                    # no list: everything
