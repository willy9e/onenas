"""PDFs that need a password (pdf_password.py): said, asked for, skipped; the password is never kept."""
import logging
import os

import pytest
from conftest import client, reset_db

PW = "Zebra-crossing-é-77"
WORDS = "Form 1040 for the tax year 2024. Total refund 1,234.00 dollars, sent by the Department of the Treasury."


def _pdf(path, text, pw=None, owner_only=False):
    import io

    import pikepdf
    from fpdf import FPDF
    p = FPDF()
    p.add_page()
    p.set_font("Helvetica", size=12)
    if text:
        p.multi_cell(0, 8, text)
    enc = pikepdf.Encryption(user="" if owner_only else pw, owner="other") if pw else False
    with pikepdf.open(io.BytesIO(bytes(p.output()))) as f:
        f.save(path, encryption=enc)


def _extract(c, monkeypatch, name):
    """As the worker reads a new file, with a document reader that can't open it."""
    from onenas import extract
    monkeypatch.setattr(extract, "tika", lambda full, ocr=True: (None, {}, "application/pdf"))
    row = c.execute("SELECT id, path, size, ext FROM items WHERE name = %s", (name,)).fetchone()
    extract._save(c, row, extract._work(row))
    c.commit()
    return c.execute("SELECT * FROM items WHERE id = %s", (row["id"],)).fetchone()


def test_password_asked_used_and_skipped(monkeypatch, tmp_path, caplog):
    pytest.importorskip("fpdf")
    caplog.set_level(logging.DEBUG)
    reset_db()
    api = client()
    from onenas import config, db, meaning, pdf_password, reading
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(meaning, "ready", lambda: False)
    os.makedirs(tmp_path / "Docs")
    for n, text, kw in (("return.pdf", WORDS, {"pw": PW}), ("scan.pdf", "", {"pw": PW}), ("no.pdf", WORDS, {"pw": PW}),
                        ("open.pdf", "", {}), ("noprint.pdf", "", {"pw": PW, "owner_only": True})):
        _pdf(tmp_path / "Docs" / n, text, **kw)
    (tmp_path / "Docs" / "copy.pdf").write_bytes((tmp_path / "Docs" / "return.pdf").read_bytes())
    with db.connect() as c:
        for n in os.listdir(tmp_path / "Docs"):
            c.execute("INSERT INTO items (path, name, ext, size, status) VALUES (%s, %s, '.pdf', %s, 'new')",
                      (f"Docs/{n}", n, os.path.getsize(tmp_path / "Docs" / n)))
        ids = {}
        for n in sorted(os.listdir(tmp_path / "Docs")):
            r = _extract(c, monkeypatch, n)
            ids[n] = r["id"]
            assert r["pdf_lock"] == (None if n in ("open.pdf", "noprint.pdf") else "ask"), n
        reading.process_batch(c, [], 20)
        c.commit()
        r = c.execute("SELECT * FROM items WHERE name = 'return.pdf'").fetchone()
        assert r["status"] == "done" and "password" in r["summary"]
    assert sorted(f["name"] for f in api.get("/api/locked-pdfs").json()["files"]) == ["copy.pdf", "no.pdf", "return.pdf", "scan.pdf"]
    assert api.get(f"/api/items/{ids['return.pdf']}").json()["pdf_lock"] == "ask"
    assert api.post(f"/api/items/{ids['return.pdf']}/vision").status_code == 409
    url = "/api/items/{}/pdf-password"
    assert api.post(url.format(ids["open.pdf"]), json={"password": PW}).status_code == 400
    for bad in ({"password": "wrong"}, {"password": ""}, {"password": 5}, {}):
        assert api.post(url.format(ids["return.pdf"]), json=bad).status_code == 400
    got = api.post(url.format(ids["return.pdf"]), json={"password": PW})
    assert got.status_code == 200 and got.json()["words"] > 10 and got.json()["copies"] == 1, got.text
    monkeypatch.setattr(pdf_password, "_ocr", lambda png: "Scanned words from the page" if png.startswith(b"\x89PNG") else "")
    assert api.post(url.format(ids["scan.pdf"]), json={"password": PW}).json()["words"] == 5
    assert api.post(url.format(ids["no.pdf"]), json={"skip": True}).status_code == 200
    assert api.get("/api/locked-pdfs").json()["files"] == []
    with db.connect() as c:
        reading.process_batch(c, [], 20)
        c.commit()
        state = {r["name"]: r for r in c.execute("SELECT * FROM items").fetchall()}
        assert "Total refund" in state["return.pdf"]["text_content"] and "Total refund" in state["copy.pdf"]["text_content"]
        assert state["return.pdf"]["status"] == "done" and "password" not in (state["return.pdf"]["summary"] or "")
        assert state["no.pdf"]["pdf_lock"] == "skip" and not state["no.pdf"]["text_content"]
        # read again by a scan: your answers and the words stay
        for n, lock in (("return.pdf", "open"), ("no.pdf", "skip")):
            r = _extract(c, monkeypatch, n)
            assert r["pdf_lock"] == lock and ("Total refund" in (r["text_content"] or "")) == (lock == "open")
        # changed since: asked again, and the old words are gone
        _pdf(tmp_path / "Docs" / "return.pdf", WORDS + " Amended.", pw="another")
        r = _extract(c, monkeypatch, "return.pdf")
        assert r["pdf_lock"] == "ask" and not r["text_content"]
        # its password was taken off
        _pdf(tmp_path / "Docs" / "return.pdf", WORDS)
        assert _extract(c, monkeypatch, "return.pdf")["pdf_lock"] is None
        # the password is nowhere: not in any table, nor in a log
        for t in c.execute("SELECT tablename AS t FROM pg_tables WHERE schemaname = 'public'").fetchall():
            assert c.execute(f'SELECT count(*) AS n FROM "{t["t"]}" x WHERE strpos(x::text, %s) > 0', (PW,)).fetchone()["n"] == 0, t["t"]
        c.execute("UPDATE items SET pdf_lock = 'ask' WHERE name = 'copy.pdf'")
    assert PW not in caplog.text
    assert api.post("/api/locked-pdfs/skip").json() == {"skipped": 1}


def test_status_says_which_pdfs_need_a_password(monkeypatch, tmp_path):
    """Not "7 failed": which files, and that it's their password."""
    import subprocess
    reset_db()
    api = client()
    from onenas import accounts, config, db, intake
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(intake, "pdf_needs_ocr", lambda full: True)
    codes = {"locked.pdf": 8, "typed.pdf": 8, "skipped.pdf": 8, "broken.pdf": 2}
    monkeypatch.setattr(intake.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, codes[os.path.basename(cmd[-2])], "", ""))
    os.makedirs(tmp_path / "Users" / "someone")
    with db.connect() as c:
        for n in codes:
            (tmp_path / "Users" / "someone" / n).write_bytes(b"%PDF-1.4")
            c.execute("INSERT INTO items (path, name, ext, size, status, ocr_state) VALUES (%s, %s, '.pdf', 8, 'done', 'queued')", (f"Users/someone/{n}", n))
        while intake.process_queue(c):
            pass
        lock = {r["name"]: r["pdf_lock"] for r in c.execute("SELECT name, pdf_lock FROM items").fetchall()}
        assert lock == {"locked.pdf": "ask", "typed.pdf": "ask", "skipped.pdf": "ask", "broken.pdf": None}      # asked for from here on
        c.execute("UPDATE items SET pdf_lock = 'open' WHERE name = 'typed.pdf'")
        c.execute("UPDATE items SET pdf_lock = 'skip' WHERE name = 'skipped.pdf'")
    got = [(f["name"], f["lock"], f["why"]) for f in api.get("/api/intake").json()["ocr_failed"]]
    assert got == [("locked.pdf", "ask", "the PDF is password protected"), ("skipped.pdf", "skip", "the PDF is password protected"),
                   ("broken.pdf", None, "not a valid PDF")]                                                      # typed: its words are in the index
    # a file in someone's own folder isn't named to another account
    token = accounts.CURRENT.set({"id": 99, "name": "guest", "role": "viewer", "folders": []})
    try:
        from onenas.routes import items
        assert items.intake_status()["ocr_failed"] == []
    finally:
        accounts.CURRENT.reset(token)
    # failed before OneNAS asked for passwords: asked once, when it's updated, and not again after you've answered
    with db.connect() as c:
        c.execute("UPDATE items SET pdf_lock = NULL")
        c.execute("DELETE FROM state WHERE key = 'ocr_locked_asked'")
        db.init()
        assert {r["name"] for r in c.execute("SELECT name FROM items WHERE pdf_lock = 'ask'").fetchall()} == {"locked.pdf", "typed.pdf", "skipped.pdf"}
        c.execute("UPDATE items SET pdf_lock = NULL")
        db.init()
        assert c.execute("SELECT count(*) AS n FROM items WHERE pdf_lock IS NOT NULL").fetchone()["n"] == 0


def test_who_may_answer():
    from onenas import accounts
    ed, vw, lim = ({"id": 5, "name": "Eve", "role": r, "rights": frozenset(on), "folders": f} for r, on, f in (
        ("editor", ["organize"], []), ("viewer", ["ask"], []), ("editor", ["organize"], ["Docs"])))
    assert accounts.allowed(ed, "POST", "/api/locked-pdfs/skip") and not accounts.allowed(vw, "POST", "/api/locked-pdfs/skip")
    # which file it is decides the rest (tests/test_accounts_files.py asks the address itself)
    assert [accounts.may("organize", "Docs/a.pdf", u) for u in (ed, vw, lim)] == [True, False, True] and not accounts.may("organize", "Tax/a.pdf", lim)
