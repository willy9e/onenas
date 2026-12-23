"""Properties: documents for a rental gathered by folder or by words in them, sorted by kind,
totalled by year, and exported as a zip for taxes."""
import io, os, shutil, zipfile
from datetime import date
from conftest import reset_db, client

NAS = "/tmp/nas2"


def _setup():
    reset_db()
    from onenas import config, db
    db.init(); config.invalidate()
    shutil.rmtree(f"{NAS}/Pr", ignore_errors=True)
    os.makedirs(f"{NAS}/Pr/Gastonia"); os.makedirs(f"{NAS}/Pr/Inbox")
    c = db.connect()
    docs = [("Pr/Gastonia/lease-unit-b.pdf", "lease", None, "2026-03-01", None, "Unit B lease"),
            ("Pr/Gastonia/roof-invoice.pdf", "invoice", 1250.0, "2026-05-10", None, "Roof repair"),
            ("Pr/Gastonia/policy.pdf", "insurance policy", 980.5, "2025-11-02", str(date.today().replace(year=date.today().year + 1)), "Landlord policy"),
            ("Pr/Inbox/scan1.pdf", "receipt", 75.0, "2026-06-01", None, "Plumber at 412 Oak St"),
            ("Pr/Inbox/other.pdf", "statement", 50.0, "2026-06-01", None, "Unrelated")]
    for path, dt, amt, dd, exp, title in docs:
        open(f"{NAS}/{path}", "w").write(path)
        c.execute("""INSERT INTO items (path, name, ext, status, doc_type, amount, doc_date, expires, title, size)
                     VALUES (%s, %s, '.pdf', 'done', %s, %s, %s, %s, %s, 10)""",
                  (path, path.split("/")[-1], dt, amt, dd, exp, title))
    return c


def test_properties():
    _setup()
    cl = client()
    assert cl.post("/api/properties", json={"name": ""}).status_code == 400
    assert cl.post("/api/properties", json={"name": "X"}).status_code == 400                     # nothing to match on
    assert cl.post("/api/properties", json={"name": "X", "folders": ["../etc"]}).status_code == 400
    p = cl.post("/api/properties", json={"name": "Gastonia duplex", "address": "412 Oak St, Gastonia, NC",
                                         "folders": "Pr/Gastonia"}).json()
    assert p["folders"] == ["Pr/Gastonia"] and p["keywords"] == ["412 Oak St"]                  # street from the address
    lst = cl.get("/api/properties").json()
    assert lst[0]["n"] == 4 and lst[0]["next_date"]
    d = cl.get(f"/api/properties/{p['id']}").json()
    assert d["total"] == 4
    assert {b["key"]: b["n"] for b in d["buckets"]} == {"lease": 1, "repairs": 2, "insurance": 1}   # plumber receipt is upkeep
    y = {x["year"]: x for x in d["years"]}
    assert y[2026]["total"] == 1325.0 and y[2025]["total"] == 980.5 and y[2026]["by"]["repairs"] == 1325.0
    d26 = cl.get(f"/api/properties/{p['id']}?year=2026").json()
    assert sum(b["n"] for b in d26["buckets"]) == 3 and len(d["upcoming"]) == 1
    # the tax export: the year's files by kind, plus a summary
    r = cl.get(f"/api/properties/{p['id']}/export?year=2026")
    assert r.status_code == 200 and "Gastonia%20duplex%202026.zip" in r.headers["content-disposition"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = set(z.namelist())
    assert "Gastonia duplex 2026/Repairs & upkeep/roof-invoice.pdf" in names and "Gastonia duplex 2026/Leases & tenants/lease-unit-b.pdf" in names
    assert "Gastonia duplex 2026/summary.csv" in names and not any("policy" in n for n in names)
    assert "1250.00" in z.read("Gastonia duplex 2026/summary.csv").decode("utf-8-sig")
    assert cl.get(f"/api/properties/{p['id']}/export?year=1999").status_code == 404
    # edit and delete; the files don't move
    assert cl.put(f"/api/properties/{p['id']}", json={"name": "Duplex", "keywords": ["Oak St"]}).json()["folders"] == []
    assert cl.delete(f"/api/properties/{p['id']}").json()["ok"] and os.path.exists(f"{NAS}/Pr/Gastonia/policy.pdf")


def test_ask_totals():
    reset_db()
    from addon_ai import ask
    from onenas import config, db
    db.init(); config.invalidate()
    c = db.connect()
    for name, amt, d in [("HVAC repair invoice", 300, "2026-04-01"), ("HVAC filter receipt", 50, "2025-02-01"),
                         ("Plumbing invoice", 100, "2026-05-01"), ("HVAC manual", None, "2026-01-01")]:
        c.execute("INSERT INTO items (path, name, ext, status, amount, doc_date, title) VALUES (%s, %s, '.pdf', 'done', %s, %s, %s)",
                  (f"T/{name}.pdf", f"{name}.pdf", amt, d, name))
    t = ask.totals(c, "How much did I spend on HVAC in 2026?")
    assert (t["n"], t["sum"], t["years"], t["words"]) == (1, 300.0, [2026], ["hvac"])
    t = ask.totals(c, "what's the total for hvac")
    assert t["n"] == 2 and t["sum"] == 350.0 and t["by_year"] == {"2025": 50.0, "2026": 300.0}
    assert ask.totals(c, "When does the lease end?") is None                      # not a "how much" question
    assert ask.totals(c, "how much in 2026") is None                               # nothing to match on
    assert ask.totals(c, "how much for roofing")["n"] == 0
    assert ask.totals(c, "how much ); drop table items; --")["n"] == 0             # words only, safely quoted
