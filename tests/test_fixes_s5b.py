"""Faults found by reading and using it, each with the test that shows it: PDF tools, music, alerts
from watched searches, automations and filing rules."""
import os
import shutil

import pytest

from conftest import client, reset_db
from test_round20 import NAS, _pdf, _put, _texts

OTHER = "Another-Strong-Pass-88"


@pytest.fixture()
def cl():
    reset_db()
    for d in ("S5b", "Users"):
        shutil.rmtree(f"{NAS}/{d}", ignore_errors=True)
    os.makedirs(f"{NAS}/S5b", exist_ok=True)
    return client(addons=())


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
