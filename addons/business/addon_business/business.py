"""Small business: clients, the invoices you send and whether they're paid, business miles, and
expenses gathered from the folders (or the tag) you keep for the business. The year adds up by
Schedule C line, with a spreadsheet for your accountant.

Expenses are documents with an amount in those folders or with that tag, sorted to a Schedule C
line by what they are and who sent them (a gas station's receipt is car expenses, an insurer's
bill is insurance). It's a starting point to check, not tax advice. Mileage uses the rate per mile
you set; look up the IRS standard rate for the year.
"""
import csv
import io
import json
import re
from datetime import date
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.responses import Response

from onenas import accounts, activity, db, prefs, shipping
from onenas.addon_kit import day, money, number, text

router = APIRouter()
# Schedule C lines, and words that put a document on one (first match wins; anything else is "Other expenses")
LINES = [
    ("8", "Advertising", r"advertis|marketing|facebook ads|google ads|promo|flyer|business card"),
    ("9", "Car and truck expenses", r"\bgas\b|fuel|shell|exxon|chevron|parking|toll|car wash|oil change|auto repair|tire"),
    ("11", "Contract labor", r"contractor|freelanc|upwork|fiverr|subcontract"),
    ("15", "Insurance (other than health)", r"insurance|liability|policy"),
    ("17", "Legal and professional services", r"attorney|lawyer|legal|accountant|cpa|bookkeep|consult"),
    ("18", "Office expense", r"office|staples|office depot|postage|usps|ups store|fedex|printer|ink|paper"),
    ("20b", "Rent (other business property)", r"\brent\b|lease|cowork|wework|storage unit"),
    ("21", "Repairs and maintenance", r"repair|maintenance|service call|fix"),
    ("22", "Supplies", r"supplies|supply|home depot|lowe'?s|hardware|amazon|materials"),
    ("23", "Taxes and licenses", r"license|permit|registration fee|business tax|franchise tax"),
    ("24a", "Travel", r"airline|flight|delta|united|american airlines|southwest|hotel|marriott|hilton|airbnb|uber|lyft|train|amtrak"),
    ("24b", "Meals", r"restaurant|cafe|coffee|starbucks|lunch|dinner|grill|pizza|diner|doordash|grubhub"),
    ("25", "Utilities", r"electric|energy|water|internet|comcast|xfinity|spectrum|verizon|at&t|t-mobile|phone"),
    ("27a", "Other expenses", r"."),
]
EXPENSE_TYPES = ("receipt", "invoice", "bill", "statement")


def settings(c) -> dict[str, Any]:
    try:
        s = json.loads(db.get_state(c, "business") or "{}")
    except ValueError:
        s = {}
    return {"folders": s.get("folders", []), "tag": s.get("tag", "business"), "rate": float(s.get("rate", 0.70)), "name": s.get("name", "")}


@router.put("/api/business/settings")
def save_settings(body: dict = Body(...)):
    from onenas import organize
    with db.connect() as c:
        kept = settings(c)["folders"]
        folders = [f for f in (organize.picked(str(x), kept) for x in (body.get("folders") or [])[:20]) if f]
        s = {"folders": folders, "tag": text(body.get("tag"), 40).lower() or "business", "rate": number(body.get("rate"), "rate", 0, 10, whole=False) or 0,
             "name": text(body.get("name"), 80)}
        db.set_state(c, "business", json.dumps(s))
    return s


def line_of(doc: dict) -> tuple[str, str]:
    hay = " ".join(str(doc.get(k) or "") for k in ("correspondent", "title", "name", "doc_type")).lower()
    for n, label, rx in LINES:
        if re.search(rx, hay):
            return n, label
    return LINES[-1][0], LINES[-1][1]


def expenses(c, year: int) -> list[dict[str, Any]]:
    s = settings(c)
    where, args = [], []
    for f in s["folders"]:
        where.append("path LIKE %s")
        args.append(f.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%")
    if s["tag"]:
        where.append("%s = ANY(tags)")
        args.append(s["tag"])
    if not where:
        return []
    sc, sp = accounts.scope_sql()
    rows = c.execute(f"""SELECT id, path, name, title, correspondent, doc_type, amount::float AS amount, coalesce(doc_date, mtime::date) AS d
                         FROM items WHERE ({' OR '.join(where)}) AND amount > 0 AND doc_type = ANY(%s)
                           AND id NOT IN (SELECT item_id FROM biz_invoices WHERE item_id IS NOT NULL)   -- invoices you sent aren't costs
                           AND extract(year FROM coalesce(doc_date, mtime::date)) = %s AND path NOT LIKE '\\_to\\_delete/%%'{sc}
                         ORDER BY d""", (*args, list(EXPENSE_TYPES), year, *sp)).fetchall()
    for r in rows:
        r["line"], r["label"] = line_of(r)
    return rows


def year_summary(c, year: int) -> dict[str, Any]:
    s = settings(c)
    inv = c.execute("""SELECT i.*, i.amount::float AS amount, cl.name AS client FROM biz_invoices i LEFT JOIN biz_clients cl ON cl.id = i.client_id
                       WHERE extract(year FROM i.issued) = %s OR (i.paid_on IS NOT NULL AND extract(year FROM i.paid_on) = %s)
                       ORDER BY i.issued DESC, i.id DESC""", (year, year)).fetchall()
    income = round(sum(i["amount"] for i in inv if i["paid_on"] and i["paid_on"].year == year), 2)
    ex = expenses(c, year)
    lines: dict[str, dict] = {}
    for e in ex:
        L = lines.setdefault(e["line"], {"line": e["line"], "label": e["label"], "total": 0.0, "items": []})
        L["total"] = round(L["total"] + e["amount"], 2)
        L["items"].append(e)
    miles = float(c.execute("SELECT coalesce(sum(miles), 0) AS m FROM biz_mileage WHERE extract(year FROM day) = %s", (year,)).fetchone()["m"])
    mileage = round(miles * s["rate"], 2)
    # With the standard mileage rate, gas and car receipts aren't deducted as well (one or the other)
    car = lines.get("9", {}).get("total", 0.0) if mileage else 0.0
    expenses_total = round(sum(L["total"] for L in lines.values()) - car + mileage, 2)
    return {"year": year, "income": income, "lines": sorted(lines.values(), key=lambda L: (len(L["line"]), L["line"])),
            "miles": miles, "mileage_deduction": mileage, "car_receipts_not_counted": car, "expenses": expenses_total, "net": round(income - expenses_total, 2), "invoices": inv}


@router.get("/api/business")
def overview(year: int = Query(0, ge=0, le=2200)):
    year = year or date.today().year
    with db.connect() as c:
        out = year_summary(c, year)
        unpaid = c.execute("""SELECT i.*, i.amount::float AS amount, cl.name AS client FROM biz_invoices i LEFT JOIN biz_clients cl ON cl.id = i.client_id
                              WHERE i.paid_on IS NULL ORDER BY i.due NULLS LAST, i.issued""").fetchall()
        clients = c.execute("""SELECT cl.*, coalesce(sum(i.amount) FILTER (WHERE i.paid_on IS NOT NULL), 0)::float AS paid,
                                      coalesce(sum(i.amount) FILTER (WHERE i.paid_on IS NULL), 0)::float AS owed, count(i.id) AS invoices
                               FROM biz_clients cl LEFT JOIN biz_invoices i ON i.client_id = cl.id GROUP BY cl.id ORDER BY lower(cl.name)""").fetchall()
        trips = c.execute("SELECT *, miles::float AS miles FROM biz_mileage WHERE extract(year FROM day) = %s ORDER BY day DESC", (year,)).fetchall()
        nxt = next_number(c)
        st = settings(c)
        sent = [p for p in shipping.packages(c, shipping.mine(prefs.effective(c))) if p["date"].year == year]
    today = date.today()
    for i in unpaid:
        i["overdue"] = bool(i["due"] and i["due"] < today)
    return {**out, "unpaid": unpaid, "owed": round(sum(i["amount"] for i in unpaid), 2), "overdue": round(sum(i["amount"] for i in unpaid if i["overdue"]), 2),
            "clients": clients, "trips": trips, "next_number": nxt, "settings": st,
            "packages": {"sent": sum(p["direction"] == "sent" for p in sent), "received": sum(p["direction"] == "received" for p in sent), "all": len(sent)}}


def next_number(c) -> str:
    y = date.today().year
    n = c.execute("SELECT count(*) AS n FROM biz_invoices WHERE number LIKE %s", (f"{y}-%",)).fetchone()["n"]
    return f"{y}-{n + 1:03d}"


# ---------------------------------------------------------------- clients
@router.post("/api/business/clients")
def add_client(body: dict = Body(...)):
    name = text(body.get("name"), 120)
    if not name:
        raise HTTPException(400, "A client needs a name")
    with db.connect() as c:
        return c.execute("INSERT INTO biz_clients (name, email, notes) VALUES (%s, %s, %s) RETURNING *",
                         (name, text(body.get("email"), 200), text(body.get("notes"), 2000))).fetchone()


@router.put("/api/business/clients/{cid}")
def edit_client(cid: int, body: dict = Body(...)):
    with db.connect() as c:
        r = c.execute("UPDATE biz_clients SET name = coalesce(nullif(%s, ''), name), email = %s, notes = %s WHERE id = %s RETURNING *",
                      (text(body.get("name"), 120), text(body.get("email"), 200), text(body.get("notes"), 2000), cid)).fetchone()
    if not r:
        raise HTTPException(404, "No such client")
    return r


@router.delete("/api/business/clients/{cid}")
def delete_client(cid: int):
    with db.connect() as c:
        c.execute("DELETE FROM biz_clients WHERE id = %s", (cid,))
    return {"ok": True}


# ---------------------------------------------------------------- invoices
def _invoice(body: dict, new: bool) -> dict[str, Any]:
    v: dict[str, Any] = {}
    if new or "number" in body:
        v["number"] = text(body.get("number"), 40)
    if new or "issued" in body:
        v["issued"] = day(body.get("issued"), "issued") or date.today()
    if new or "amount" in body:
        v["amount"] = money(body.get("amount"), "amount")
        if v["amount"] is None or v["amount"] <= 0:
            raise HTTPException(400, "An invoice needs an amount")
    for k, f in (("due", lambda x: day(x, "due")), ("paid_on", lambda x: day(x, "paid")), ("notes", lambda x: text(x, 2000)),
                 ("client_id", lambda x: number(x, "client", 1, 1e15)), ("item_id", lambda x: number(x, "document", 1, 1e15))):
        if k in body:
            v[k] = f(body.get(k))
    return v


@router.post("/api/business/invoices")
def add_invoice(request: Request, body: dict = Body(...)):
    v = _invoice(body, True)
    with db.connect() as c:
        if not v["number"]:
            v["number"] = next_number(c)
        r = c.execute(f"INSERT INTO biz_invoices ({', '.join(v)}) VALUES ({', '.join(['%s'] * len(v))}) RETURNING *", tuple(v.values())).fetchone()
    activity.log("settings", f"Added invoice {r['number']}", request)
    return r


@router.put("/api/business/invoices/{iid}")
def edit_invoice(iid: int, body: dict = Body(...)):
    v = _invoice(body, False)
    if not v:
        raise HTTPException(400, "nothing to change")
    with db.connect() as c:
        r = c.execute(f"UPDATE biz_invoices SET {', '.join(f'{k} = %s' for k in v)} WHERE id = %s RETURNING *", (*v.values(), iid)).fetchone()
    if not r:
        raise HTTPException(404, "No such invoice")
    return r


@router.delete("/api/business/invoices/{iid}")
def delete_invoice(iid: int):
    with db.connect() as c:
        c.execute("DELETE FROM biz_invoices WHERE id = %s", (iid,))
    return {"ok": True}


@router.get("/api/business/invoices/from/{item_id}")
def invoice_from(item_id: int):
    """An invoice filled in from a document you sent (its amount, date and, as client, who it's to)."""
    with db.connect() as c:
        d = c.execute("SELECT id, path, title, name, correspondent, amount, doc_date, expires FROM items WHERE id = %s", (item_id,)).fetchone()
        if not d:
            raise HTTPException(404, "No such document")
        accounts.check_path(d["path"])
        num = re.search(r"(?:invoice|inv)[\s#:no.-]*([A-Z0-9-]{2,20})", d["title"] or d["name"] or "", re.I)
    return {"item_id": d["id"], "number": num.group(1) if num else "", "issued": d["doc_date"], "due": d["expires"],
            "amount": float(d["amount"]) if d["amount"] is not None else None, "client": d["correspondent"] or ""}


# ---------------------------------------------------------------- mileage
@router.post("/api/business/mileage")
def add_trip(body: dict = Body(...)):
    miles = number(body.get("miles"), "miles", 0.1, 10000, whole=False)
    if not miles:
        raise HTTPException(400, "How many miles?")
    with db.connect() as c:
        return c.execute("INSERT INTO biz_mileage (day, miles, purpose, route) VALUES (%s, %s, %s, %s) RETURNING *, miles::float AS miles",
                         (day(body.get("day"), "date") or date.today(), miles, text(body.get("purpose"), 200), text(body.get("route"), 200))).fetchone()


@router.delete("/api/business/mileage/{tid}")
def delete_trip(tid: int):
    with db.connect() as c:
        c.execute("DELETE FROM biz_mileage WHERE id = %s", (tid,))
    return {"ok": True}


@router.get("/api/business/report.csv")
def report(year: int = Query(..., ge=1990, le=2200)):
    with db.connect() as c:
        y = year_summary(c, year)
        rate = settings(c)["rate"]
        trips = c.execute("SELECT day, miles::float AS miles, purpose, route FROM biz_mileage WHERE extract(year FROM day) = %s ORDER BY day", (year,)).fetchall()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([f"Business income and expenses for {year}"])
    w.writerow(["Made by OneNAS from your invoices, mileage log and documents. Check each line before using it."])
    w.writerow([])
    w.writerow(["", "Gross receipts (invoices paid)", f"{y['income']:.2f}"])
    w.writerow(["Schedule C line", "Category", "Total"])
    for L in y["lines"]:
        w.writerow([L["line"], L["label"] + (" (not counted: you use the mileage rate)" if L["line"] == "9" and y["mileage_deduction"] else ""), f"{L['total']:.2f}"])
    w.writerow(["9", f"Car and truck (mileage: {y['miles']:g} miles at {rate:g} per mile)", f"{y['mileage_deduction']:.2f}"])
    w.writerow(["", "Total expenses", f"{y['expenses']:.2f}"])
    w.writerow(["", "Net", f"{y['net']:.2f}"])
    w.writerow([])
    w.writerow(["Invoices", "Client", "Issued", "Paid", "Amount"])
    for i in y["invoices"]:
        w.writerow([i["number"], i["client"] or "", i["issued"], i["paid_on"] or "unpaid", f"{i['amount']:.2f}"])
    w.writerow([])
    w.writerow(["Expenses", "Line", "Date", "From", "Title", "Amount", "File on the NAS"])
    for L in y["lines"]:
        for e in L["items"]:
            w.writerow(["", L["line"], e["d"], e["correspondent"] or "", e["title"] or e["name"], f"{e['amount']:.2f}", e["path"]])
    w.writerow([])
    w.writerow(["Mileage", "Date", "Miles", "Purpose", "Route"])
    for t in trips:
        w.writerow(["", t["day"], f"{t['miles']:g}", t["purpose"], t["route"]])
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="Business {year} (OneNAS).csv"'})


def coming_up(conn, days, past):
    """Invoices due (and overdue) that haven't been paid."""
    out = []
    for i in conn.execute("""SELECT i.*, cl.name AS client FROM biz_invoices i LEFT JOIN biz_clients cl ON cl.id = i.client_id
                             WHERE i.paid_on IS NULL AND i.due BETWEEN current_date - %s::int AND current_date + %s::int""", (max(past, 90), days)):
        out.append({"id": None, "title": f"Invoice {i['number']}" + (f" ({i['client']})" if i["client"] else "") + " due", "name": i["number"],
                    "expires": i["due"], "source": "business", "what": "invoice", "label": "Invoice due", "warn_days": 7, "path": "",
                    "amount": float(i["amount"]), "link": "#/business", "icon": "briefcase"})
    return out
