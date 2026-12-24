"""Faults found by reading and using it, each with the test that shows it: PDF tools, music, alerts
from watched searches, automations and filing rules."""
import os
import shutil

import pytest

from conftest import client, reset_db
from test_round20 import NAS, _pdf, _put, _texts
from test_round21 import ANSWERS, _form

OTHER = "Another-Strong-Pass-88"


@pytest.fixture()
def cl():
    reset_db()
    for d in ("S5b", "Users"):
        shutil.rmtree(f"{NAS}/{d}", ignore_errors=True)
    os.makedirs(f"{NAS}/S5b", exist_ok=True)
    return client(addons=())


def _rewrite(rel, data):
    """Somebody else saves the file meanwhile: other bytes and a later time, whatever the disk's clock step is."""
    full = f"{NAS}/{rel}"
    was = os.stat(full)
    with open(full, "wb") as f:
        f.write(data)
    os.utime(full, ns=(was.st_atime_ns, was.st_mtime_ns + 2_000_000_000))


# ---------------------------------------------------------------- PDF tools
def test_a_pdf_too_long_to_show_says_so_and_keeps_its_last_pages(cl, monkeypatch):
    """Only the first 3,000 pages are listed. Saved over the original, the rest were gone from it."""
    from onenas import pdf_tools
    monkeypatch.setattr(pdf_tools, "MAX_PAGES", 3)
    a = _put("S5b/long.pdf", _pdf("one", "two", "three", "four", "five"))
    d = cl.get(f"/api/pdf/{a}").json()
    assert len(d["pages"]) == 3 and d["total"] == 5
    shown = [{"item": a, "page": n} for n in range(3)]
    r = cl.post("/api/pdf/save", json={"replace": a, "pages": shown})
    assert r.status_code == 400 and "5 pages" in r.json()["detail"], r.text
    assert _texts("S5b/long.pdf") == ["one", "two", "three", "four", "five"]
    assert cl.get(f"/api/items/{a}/versions").json() == []
    # too many pages for one PDF is said in its own words, not as "Keep at least one page"
    r = cl.post("/api/pdf/save", json={"name": "four", "pages": [*shown, {"item": a, "page": 3}]})
    assert r.status_code == 400 and "3 pages at most" in r.json()["detail"], r.text
    assert cl.post("/api/pdf/save", json={"name": "none", "pages": []}).json()["detail"] == "Keep at least one page"
    assert not os.path.exists(f"{NAS}/S5b/four.pdf") and not os.path.exists(f"{NAS}/S5b/none.pdf")
    # the pages that are shown still make a new file, and a PDF that is all there can still be replaced
    assert cl.post("/api/pdf/save", json={"name": "start", "pages": shown}).json()["path"] == "S5b/start.pdf"
    b = _put("S5b/short.pdf", _pdf("one", "two", "three"))
    assert cl.get(f"/api/pdf/{b}").json()["total"] == 3
    assert cl.post("/api/pdf/save", json={"replace": b, "pages": [{"item": b, "page": 2}, {"item": b, "page": 0}]}).status_code == 200
    assert _texts("S5b/short.pdf") == ["three", "one"] and len(cl.get(f"/api/items/{b}/versions").json()) == 1
    # a split with a part that long is refused before any part is written
    r = cl.post("/api/pdf/split", json={"item": a, "every": 4})
    assert r.status_code == 400 and "3 pages at most" in r.json()["detail"], r.text
    r = cl.post("/api/pdf/split", json={"item": a, "parts": [[0], [1, 2, 3, 4]]})
    assert r.status_code == 400 and "3 pages at most" in r.json()["detail"], r.text
    assert sorted(os.listdir(f"{NAS}/S5b")) == ["long.pdf", "short.pdf", "start.pdf"]
    assert [_texts(x["path"]) for x in cl.post("/api/pdf/split", json={"item": a, "every": 3}).json()["made"]] == [["one", "two", "three"], ["four", "five"]]


def test_a_pdf_that_changed_since_it_was_opened_is_not_saved_over(cl):
    """Pages are picked by their numbers. In a file that got a page meanwhile, those are other pages."""
    a = _put("S5b/a.pdf", _pdf("one", "two", "three"))
    seen = {str(a): cl.get(f"/api/pdf/{a}").json()["state"]}
    assert cl.get(f"/api/pdf/{a}").json()["state"] == seen[str(a)]                 # the same word while the file is the same
    _rewrite("S5b/a.pdf", _pdf("zero", "one", "two", "three"))
    keep = [{"item": a, "page": 0}, {"item": a, "page": 1}]
    r = cl.post("/api/pdf/save", json={"replace": a, "pages": keep, "seen": seen})
    assert r.status_code == 409 and "changed" in r.json()["detail"], r.text
    assert _texts("S5b/a.pdf") == ["zero", "one", "two", "three"] and cl.get(f"/api/items/{a}/versions").json() == []
    # a new file of those numbers would be made of other pages as well
    assert cl.post("/api/pdf/save", json={"name": "start", "pages": keep, "seen": seen}).status_code == 409
    assert sorted(os.listdir(f"{NAS}/S5b")) == ["a.pdf"]
    # opened again it saves, and a client that doesn't say what it opened is served as before
    seen = {str(a): cl.get(f"/api/pdf/{a}").json()["state"]}
    assert cl.post("/api/pdf/save", json={"replace": a, "pages": keep, "seen": seen}).status_code == 200
    assert _texts("S5b/a.pdf") == ["zero", "one"] and len(cl.get(f"/api/items/{a}/versions").json()) == 1
    assert cl.post("/api/pdf/save", json={"replace": a, "pages": [{"item": a, "page": 1}]}).status_code == 200
    assert _texts("S5b/a.pdf") == ["one"]


def test_a_pdf_that_changes_while_it_is_being_saved_is_not_written_over(cl, monkeypatch):
    """Putting a long PDF together takes a while. What somebody else saved meanwhile was kept only as an earlier version."""
    from onenas import pdf_tools, versions
    a = _put("S5b/a.pdf", _pdf("one", "two", "three"))
    build = pdf_tools.build

    def build_then_another_save(*args, **kw):
        out = build(*args, **kw)
        _rewrite("S5b/a.pdf", _pdf("theirs", "one", "two", "three"))
        return out
    monkeypatch.setattr(pdf_tools, "build", build_then_another_save)
    r = cl.post("/api/pdf/save", json={"replace": a, "pages": [{"item": a, "page": 2}]})
    assert r.status_code == 409 and "changed" in r.json()["detail"], r.text
    assert _texts("S5b/a.pdf") == ["theirs", "one", "two", "three"] and cl.get(f"/api/items/{a}/versions").json() == []
    monkeypatch.setattr(pdf_tools, "build", build)

    # the other save lands later still: while the earlier version is being kept, just before the file is swapped
    keep = versions.save_current

    def keep_then_another_save(conn, it):
        ok = keep(conn, it)
        _rewrite("S5b/a.pdf", _pdf("theirs", "again"))
        return ok
    monkeypatch.setattr(versions, "save_current", keep_then_another_save)
    r = cl.post("/api/pdf/save", json={"replace": a, "pages": [{"item": a, "page": 0}]})
    assert r.status_code == 409 and _texts("S5b/a.pdf") == ["theirs", "again"]
    assert sorted(os.listdir(f"{NAS}/S5b")) == ["a.pdf"]                           # and no half-written file is left beside it


def test_a_form_that_changed_since_it_was_opened_is_not_filled_in_over(cl, monkeypatch):
    from onenas import pdf_forms
    i = _put("S5b/app.pdf", _form())
    state = cl.get(f"/api/pdf/{i}/form").json()["state"]
    assert state == cl.get(f"/api/pdf/{i}").json()["state"]
    _rewrite("S5b/app.pdf", _form(rotate=90))
    answers = {**ANSWERS, "pets": ""}
    r = cl.post("/api/pdf/fill", json={"item": i, "values": answers, "replace": True, "state": state})
    assert r.status_code == 409 and "changed" in r.json()["detail"], r.text
    assert cl.post("/api/pdf/fill", json={"item": i, "values": answers, "name": "copy", "state": state}).status_code == 409
    assert cl.get(f"/api/items/{i}/versions").json() == [] and sorted(os.listdir(f"{NAS}/S5b")) == ["app.pdf"]
    filled = lambda: {f["name"]: f["value"] for f in cl.get(f"/api/pdf/{i}/form").json()["fields"]}["applicant.name"]
    assert filled() == ""
    # read again, it is filled in; and so it is for a client that doesn't say what it opened
    state = cl.get(f"/api/pdf/{i}/form").json()["state"]
    assert cl.post("/api/pdf/fill", json={"item": i, "values": answers, "replace": True, "state": state}).status_code == 200
    assert filled() == ANSWERS["applicant.name"] and len(cl.get(f"/api/items/{i}/versions").json()) == 1
    assert cl.post("/api/pdf/fill", json={"item": i, "values": {"applicant.name": "Sam"}, "replace": True}).status_code == 200
    assert filled() == "Sam"

    # somebody else's save lands while the answers are being written in
    fill = pdf_forms.fill

    def fill_then_another_save(*args, **kw):
        fill(*args, **kw)
        _rewrite("S5b/app.pdf", _form(need=True))
    monkeypatch.setattr(pdf_forms, "fill", fill_then_another_save)
    r = cl.post("/api/pdf/fill", json={"item": i, "values": {"applicant.name": "Kim"}, "replace": True})
    assert r.status_code == 409 and "changed" in r.json()["detail"], r.text
    monkeypatch.setattr(pdf_forms, "fill", fill)
    assert filled() == "" and len(cl.get(f"/api/items/{i}/versions").json()) == 2
