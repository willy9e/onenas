"""Typo-tolerant search and reading inside zip files."""
import os, shutil, zipfile

from conftest import reset_db, client

D = "/tmp/nas2/Zips"


def _setup():
    shutil.rmtree(D, ignore_errors=True); os.makedirs(D)
    with zipfile.ZipFile(f"{D}/paperwork.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("Car/insurance renewal.txt", "Progressive automobile insurance renewal notice, premium due March")
        z.writestr("Taxes/receipts.txt", "Charitable donation receipt for the food bank")
        z.writestr("__MACOSX/._junk", "x")
    with zipfile.ZipFile(f"{D}/empty.zip", "w"):
        pass
    # a "zip bomb": tiny on disk, huge when unpacked -> listed, not read inside
    with zipfile.ZipFile(f"{D}/bomb.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("zeros.bin", b"\0" * (20 * 1024 * 1024))
    open(f"{D}/thermostat manual.txt", "w").write("Honeywell thermostat installation guide and wiring diagram")
    reset_db()
    from onenas import config, db, extract, scanner
    db.init(); config.invalidate()
    c = db.connect(); scanner.scan(c)
    while extract.process_batch(c):
        pass
    return c


def test_zip_contents_and_typo_search():
    c = _setup()
    from fastapi.testclient import TestClient
    from onenas import api, spell
    rows = {r["name"]: r for r in c.execute("SELECT name, kind, meta, text_content, error FROM items WHERE path LIKE 'Zips/%'")}
    z = rows["paperwork.zip"]
    assert z["error"] is None and z["kind"] == "archive"
    assert z["meta"]["Files inside"] == 2 and z["meta"]["Format"] == "Zip archive"     # __MACOSX junk skipped
    assert "Car/insurance renewal.txt" in z["text_content"] and "__MACOSX" not in z["text_content"].split("Files in this zip:")[1].split("\n\n")[0]
    assert "Progressive automobile" in z["text_content"]                                 # read inside (fake Tika)
    assert rows["empty.zip"]["text_content"] == "This zip is empty."
    b = rows["bomb.zip"]
    assert b["error"] is None and b["meta"]["Contents"].startswith("not read") and "zeros.bin" in b["text_content"]

    while spell.index_words(c):
        pass
    assert c.execute("SELECT 1 FROM search_words WHERE word = 'thermostat'").fetchone()

    cl = client()
    # exact words: no correction
    r = cl.get("/api/search", params={"q": "thermostat", "mode": "keyword"}).json()
    assert r["total"] == 1 and "corrected" not in r
    # typos get fixed when nothing matches as typed
    r = cl.get("/api/search", params={"q": "thermostatt wirring", "mode": "keyword"}).json()
    assert r["corrected"] == "thermostat wiring" and r["original"] == "thermostatt wirring"
    assert [x["name"] for x in r["results"]] == ["thermostat manual.txt"]
    r = cl.get("/api/search", params={"q": "insurence", "mode": "keyword"}).json()   # stemming already copes
    assert r["results"][0]["name"] == "paperwork.zip"
    r = cl.get("/api/search", params={"q": "insurnace", "mode": "keyword"}).json()   # swapped letters
    assert r["corrected"] == "insurance" and r["results"][0]["name"] == "paperwork.zip"
    # facets follow the corrected words
    f = cl.get("/api/facets", params={"q": "insurnace"}).json()
    assert sum(k["n"] for k in f["kind"]) == 1
    # "exact" turns correction off; nonsense stays nonsense
    r = cl.get("/api/search", params={"q": "insurnace", "mode": "keyword", "exact": "1"}).json()
    assert r["total"] == 0 and "corrected" not in r
    r = cl.get("/api/search", params={"q": "qzxvbn", "mode": "keyword"}).json()
    assert r["total"] == 0 and "corrected" not in r
    # the word list only grows from new or changed files
    assert spell.index_words(c) == 0
