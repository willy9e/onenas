"""Bank transactions: reading exports, tagging to properties, pairing receipts, the report from the bank."""
import os
from datetime import date

from conftest import client, reset_db

OFX = b"""OFXHEADER:100
<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><BANKACCTFROM><ACCTID>000123456789<ACCTTYPE>CHECKING</BANKACCTFROM>
<FI><ORG>First Citizens</FI>
<BANKTRANLIST><DTSTART>20260101<DTEND>20260131
<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20260103<TRNAMT>1200.00<FITID>A1<NAME>ZELLE FROM J SMITH<MEMO>Rent 412 Oak St unit B</STMTTRN>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20260110<TRNAMT>-54.20<FITID>A2<NAME>THE HOME DEPOT #1234<MEMO>POS</STMTTRN>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20260115<TRNAMT>-180.00<FITID>A3<NAME>DUKE ENERGY 01/15<MEMO>web pay</STMTTRN>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20260120<TRNAMT>-12.99<FITID>A4<NAME>NETFLIX.COM<MEMO></STMTTRN>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20260125<TRNAMT>-950.00<FITID>A5<NAME>LOANCARE MORTGAGE<MEMO>pmt</STMTTRN>
</BANKTRANLIST><LEDGERBAL><BALAMT>5000.00</LEDGERBAL></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>
"""
CSV = b"""Account history
Posting Date,Description,Debit,Credit
02/03/2026,ZELLE FROM J SMITH,,1200.00
02/12/2026,THE HOME DEPOT #9876,33.10,
02/12/2026,THE HOME DEPOT #9876,33.10,
"""


def _file(rel, body=b"x", **cols):
    from onenas import config, db
    full = os.path.join(config.DATA_ROOT, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    open(full, "wb").write(body)
    keys = ["path", "name", "ext", "status", "size", "hash", *cols]
    vals = [rel, os.path.basename(rel), os.path.splitext(rel)[1], "done", len(body), f"h{len(body)}-{rel}", *cols.values()]
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(keys)}) VALUES ({', '.join(['%s'] * len(keys))}) "
                         "ON CONFLICT (path) DO UPDATE SET status='done' RETURNING id", vals).fetchone()["id"]


def test_bank_transactions():
    reset_db()
    cl = client()
    from onenas import db
    from addon_rentals import bank
    pid = cl.post("/api/properties", json={"name": "Gastonia", "address": "412 Oak St, Gastonia, NC", "keywords": ""}).json()["id"]
    receipt = _file("Bank/receipts/home-depot.pdf", b"%PDF hd", title="Home Depot receipt", correspondent="Home Depot",
                    amount=54.20, doc_date=date(2026, 1, 9), doc_type="receipt")
    _file("Bank/statements/jan.ofx", OFX)
    _file("Bank/statements/feb-export.csv", CSV)
    _file("Bank/statements/not-a-bank.csv", b"name,colour\nann,blue\n")
    with db.connect() as c:
        bank.backfill(c)
        assert bank.backfill(c) == 0                       # nothing left to read
    d = cl.get("/api/bank").json()
    assert d["total"] == 8 and d["files"] == 2
    by = {(r["posted"], r["payee"]): r for r in d["rows"]}
    rent = by[("2026-01-03", "ZELLE FROM J SMITH")]
    assert rent["property_id"] == pid and rent["line"] == "3" and rent["tagged_by"] == "auto"    # the street address in the memo
    hd = by[("2026-01-10", "THE HOME DEPOT #1234")]
    assert hd["receipt_id"] == receipt and hd["receipt_by"] == "auto"                             # same amount, a day before
    assert hd["property_id"] is None and hd["line"] == "15"                                       # supplies, but whose?
    # the same row twice in a CSV is two transactions; reading it again adds none
    assert len([r for r in d["rows"] if r["payee"] == "THE HOME DEPOT #9876"]) == 2
    accounts = {a["account"] for a in d["accounts"]}
    assert "First Citizens checking ending 6789" in accounts and "feb export (CSV)" in accounts
    with db.connect() as c:
        c.execute("UPDATE bank_files SET hash = NULL")
        bank.backfill(c)
    assert cl.get("/api/bank").json()["total"] == 8

    # tagging a payee once tags its other transactions, and the next ones
    r = cl.post(f"/api/bank/{hd['id']}", json={"property_id": pid, "line": "15"}).json()
    assert r["txn"]["tagged_by"] == "you" and r["also"] == 2                                      # both February Home Depot rows
    netflix = by[("2026-01-20", "NETFLIX.COM")]
    cl.post(f"/api/bank/{netflix['id']}", json={"property_id": None, "line": "personal"})
    duke = by[("2026-01-15", "DUKE ENERGY 01/15")]
    assert duke["line"] == "17"
    cl.post(f"/api/bank/{duke['id']}", json={"property_id": pid, "line": "17"})
    mort = by[("2026-01-25", "LOANCARE MORTGAGE")]
    cl.post(f"/api/bank/{mort['id']}", json={"property_id": pid, "line": "12"})

    # money out for the property with no receipt (the mortgage doesn't need one)
    need = cl.get(f"/api/bank?show=receipt&property_id={pid}").json()["rows"]
    assert {r["payee"] for r in need} == {"DUKE ENERGY 01/15", "THE HOME DEPOT #9876"}
    assert all(r["needs_receipt"] for r in need)
    cl.post(f"/api/bank/{duke['id']}", json={"no_receipt": True})
    assert cl.get(f"/api/bank/{hd['id']}/receipts").json()[0]["id"] == receipt
    assert "DUKE ENERGY 01/15" not in {r["payee"] for r in cl.get("/api/bank?show=receipt").json()["rows"]}

    # an account that's all one property's
    acct = "feb export (CSV)"
    assert cl.put("/api/bank/accounts", json={"account": acct, "property_id": pid}).status_code == 200
    feb = [r for r in cl.get(f"/api/bank?account={acct}").json()["rows"]]
    assert all(r["property_id"] == pid for r in feb)
    assert cl.put("/api/bank/accounts", json={"account": "nope", "property_id": pid}).status_code == 404

    # the year from the bank
    rep = cl.get(f"/api/bank/report?property_id={pid}&year=2026").json()
    lines = {L["line"]: L["total"] for L in rep["lines"]}
    assert lines == {"3": 2400.0, "17": 180.0, "12": 950.0, "15": 54.2 + 33.1 + 33.1}
    assert rep["income"] == 2400.0 and rep["net"] == round(2400 - 180 - 950 - 120.4, 2)
    assert {t["payee"] for t in rep["missing_receipts"]} == {"THE HOME DEPOT #9876"}
    csv_text = cl.get(f"/api/bank/report?property_id={pid}&year=2026&format=csv").text
    assert "Rents received,2400.00" in csv_text and "not needed" in csv_text

    # bad input
    assert cl.post(f"/api/bank/{hd['id']}", json={"line": "99"}).status_code == 400
    assert cl.post(f"/api/bank/{hd['id']}", json={"property_id": 999}).status_code == 400
    assert cl.post("/api/bank/999999", json={"line": "15"}).status_code == 404
    assert bank.payee_key("THE HOME DEPOT #1234 03/02") == bank.payee_key("The Home Depot #9876")


def test_csv_shapes():
    from addon_rentals import bank
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "x.csv")
        open(p, "w").write("Date,Description,Amount\n2026-03-01,Coffee,($4.50)\n2026-03-02,Refund,\"1,200.00\"\nbad,row,\n")
        acct, rows = bank.read_csv(p, "Chase 2026-03.csv")
        assert acct == "Chase (CSV)" and [float(r["amount"]) for r in rows] == [-4.5, 1200.0]
        open(p, "w").write("a,b\n1,2\n")
        assert bank.read_csv(p, "x.csv") is None
