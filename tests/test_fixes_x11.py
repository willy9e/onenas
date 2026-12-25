"""Names: those the AI suggests, those people type, and those that are looked up with a pattern. And what Browse is
answered when there was nothing to do. Each test here failed before its fix."""
import os

import pytest

from conftest import client, reset_db


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    """Signed in as the owner, with a NAS folder of its own: its top and its Trash are nobody else's."""
    reset_db()
    t = client(addons=())
    from onenas import config, memo
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    memo.forget()
    yield t
    memo.forget()


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _folder(rel):
    os.makedirs(_full(rel), exist_ok=True)


def _here(rel=""):
    return sorted(os.listdir(_full(rel)))


def _file(rel, body=b"x", **cols):
    """A file on the disk and in the index, read already. Its id."""
    from onenas import db, scanner
    os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
    with open(_full(rel), "wb") as f:
        f.write(body)
    with db.connect() as c:
        i = scanner.index_one(c, rel)
        cols = {"status": "done", **cols}
        c.execute(f"UPDATE items SET {', '.join(k + ' = %s' for k in cols)} WHERE id = %s", [*cols.values(), i])
    return i


def _rows(sql, *args):
    from onenas import db
    with db.connect() as c:
        return c.execute(sql, args).fetchall()


# ---------------------------------------------------------------- names the AI suggests
def test_a_suggested_name_with_a_dot_in_it_isnt_cut_short(cl):
    """Some of the AI's names come without the file's ending. They were cut at their last dot, as if that's where an
    ending began: "Dr. Smith referral" was proposed as "Dr.pdf"."""
    from onenas import organize
    _folder("L")

    def to(name, file="a.pdf"):
        return organize.build_target({"name": file}, {"suggested_folder": "L", "suggested_name": name})
    for name in ("Dr. Smith referral", "2024.01 bill", "Invoice no. 123", "Statement 2024.01", "Receipt from Amazon.com", "Letter to J.Smith", "Lease 2026"):
        assert to(name) == f"L/{name}.pdf"
    # Another file's ending still makes way for the file's own, which is kept as it's written
    assert to("bill.docx") == to("bill.txt") == to("bill.jpeg") == "L/bill.pdf" and to("bill.PDF") == "L/bill.PDF"
    assert to("bill.pdf", "scan0001.JPG") == "L/bill.JPG" and to("St. Mary bill.pdf", "scan0001.jpg") == "L/St. Mary bill.jpg"
    # and what's too long for the disk is cut before the ending, wherever its dots are
    assert to("Dr. " + "x" * 300) == "L/Dr. " + "x" * 232 + ".pdf"


def test_a_scan_gets_the_name_the_ai_gave_it_though_theres_a_dot_in_it(cl, monkeypatch):
    """The same on its way from the AI to the disk. For a scan whose own name says nothing there's one look more at the
    AI's name, whether that says anything: it was asked of "Dr" and of "2024", and the name was dropped."""
    from onenas import config, db, meaning, reading, tidy
    cl = client(addons=("ai",))
    from addon_ai import ollama
    names = {"scan0001.pdf": "Dr. Smith referral", "scan0002.pdf": "2024.01 bill", "referral.pdf": "Dr. Jones referral", "scan0003.pdf": "Scan 3"}
    monkeypatch.setattr(ollama, "embed", lambda t, kind="document": [0.1] * config.EMBED_DIM)
    monkeypatch.setattr(meaning, "ready", lambda: False)
    monkeypatch.setattr(ollama, "classify", lambda item, folders: {
        "summary": "A letter.", "title": None, "doc_type": None, "correspondent": None, "amount": None, "doc_date": None, "expires": None, "category": None,
        "tags": [], "suggested_folder": "Papers", "suggested_name": names[item["name"]], "confidence": 0.95, "reason": "It's a letter"})
    _folder("Papers")
    text = "all is well with you and yours, and there is nothing more to be done about it until you hear from us again"
    ids = {name: _file(f"In/{name}", status="extracted", text_content=text) for name in names}
    with db.connect() as c:
        assert reading.process_batch(c, ["Papers"], 9) == len(names)
    waiting = {r["item_id"]: r for r in _rows("SELECT id, item_id, to_path FROM suggestions WHERE status = 'pending'")}
    assert {name: waiting[i]["to_path"] for name, i in ids.items()} == {
        "scan0001.pdf": "Papers/Dr. Smith referral.pdf", "scan0002.pdf": "Papers/2024.01 bill.pdf", "referral.pdf": "Papers/Dr. Jones referral.pdf",
        "scan0003.pdf": "Papers/scan0003.pdf"}                          # that name says no more than its own
    assert cl.post(f"/api/suggestions/{waiting[ids['scan0001.pdf']]['id']}/approve", json={}).status_code == 200
    assert _here("Papers") == ["Dr. Smith referral.pdf"]

    # And the names OneNAS makes up itself, from who wrote it and what it is
    paper = {"name": "scan0001.pdf", "doc_date": None, "correspondent": "St. Mary Hospital", "doc_type": "bill", "title": None}
    assert tidy.tidy_name(paper) == "St. Mary Hospital bill.pdf"
    assert tidy.tidy_name({**paper, "correspondent": None, "doc_type": None, "title": "Dr. Smith referral"}) == "Dr. Smith referral.pdf"
    assert tidy.tidy_name({**paper, "correspondent": None, "doc_type": None, "title": "Scan 3"}) is None
