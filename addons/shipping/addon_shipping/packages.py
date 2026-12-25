"""Shipping: the packages OneNAS found (labels, and papers that mention a tracking number) and the ones you typed
in, by year; what's sent and what's received, going by your own addresses; and an address book from the labels.

Several papers about one package (its label, the order email) are one line, by tracking number. Nothing is asked
of a carrier: Track is a link to its page, opened in your browser.
"""
import csv
import io
from collections import Counter
from datetime import date
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import Response

from onenas import db, prefs, shipping
from onenas.addon_kit import day, text

router = APIRouter()
WAYS = ("sent", "received")


def everything(c) -> list[dict[str, Any]]:
    """Every package, newest first, with your notes on it."""
    own = shipping.mine(prefs.effective(c))
    marks = {m["key"]: m for m in c.execute("SELECT * FROM ship_marks").fetchall()}
    rows = shipping.packages(c, own)
    have = {r["number"] for r in rows if r["number"]}
    for a in c.execute("SELECT * FROM ship_added").fetchall():
        if a["number"] not in have:
            rows.append({**(shipping.shown({"carrier": a["carrier"], "number": a["number"], "label": False}) or {}), "key": a["number"], "item_id": None,
                         "title": "", "direction": "", "date": a["created_at"].date(), "typed": True})
    out = []
    for r in rows:
        m = marks.get(r["key"]) or {}
        if m.get("hidden"):
            continue
        out.append({**r, "direction": m.get("way") or r["direction"], "delivered_on": m.get("delivered_on"), "note": m.get("note") or ""})
    out.sort(key=lambda r: (r["date"], r["item_id"] or 0), reverse=True)
    return out


def book(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Everyone on the labels who isn't you, with how many went there and came from there."""
    people: dict[Any, dict[str, Any]] = {}
    for r in rows:                                                     # the newest first: its spelling is kept
        for side, count in (("to", "sent_to"), ("from", "from_them")):
            a = r.get(side)
            if not a or (side == "from") == (r["direction"] == "sent") and r["direction"]:
                continue
            key = shipping.place_key(a) or ("", (a.get("name") or "").lower())
            if not any(key):
                continue
            p = people.setdefault(key, {**a, "sent_to": 0, "from_them": 0, "last": r["date"], "mine": shipping.line(a)})
            p[count] += 1
    return sorted(people.values(), key=lambda p: (-(p["sent_to"] + p["from_them"]), (p.get("name") or "").lower()))


@router.get("/api/shipping")
def overview(year: int = Query(0, ge=0, le=2200)):
    year = year or date.today().year
    with db.connect() as c:
        rows = everything(c)
        own = bool(shipping.mine(prefs.effective(c)))
    this = [r for r in rows if r["date"].year == year]
    by = Counter(r["carrier_name"] for r in this)
    return {"year": year, "years": sorted({r["date"].year for r in rows} | {date.today().year}, reverse=True), "packages": this, "has_own": own,
            "sent": sum(r["direction"] == "sent" for r in this), "received": sum(r["direction"] == "received" for r in this),
            "postage": round(sum(r.get("postage") or 0 for r in this if r["direction"] != "received"), 2),
            "carriers": [{"name": k, "count": n} for k, n in by.most_common()], "book": book(rows)[:500]}


@router.get("/api/shipping/find")
def find(number: str = Query("", max_length=80)):
    """Whose tracking number this could be."""
    return {"choices": shipping.whose(number)}


@router.post("/api/shipping")
def add(body: dict = Body(...)):
    """{number, carrier}: keep a package that has no label here."""
    want = next((x for x in shipping.whose(str(body.get("number") or "")[:80]) if x["carrier"] == body.get("carrier")), None)
    if not want:
        raise HTTPException(400, "That isn't one of this carrier's tracking numbers")
    with db.connect() as c:
        c.execute("INSERT INTO ship_added (number, carrier) VALUES (%s, %s) ON CONFLICT (number) DO UPDATE SET carrier = EXCLUDED.carrier", (want["number"], want["carrier"]))
        c.execute("UPDATE ship_marks SET hidden = false WHERE key = %s", (want["number"],))
    return want


@router.put("/api/shipping/{key}")
def mark(key: str, body: dict = Body(...)):
    """{way: sent|received|"", delivered_on, note, hidden}"""
    key = text(key, 80)
    v: dict[str, Any] = {}
    if "way" in body:
        if body["way"] and body["way"] not in WAYS:
            raise HTTPException(400, "way: sent or received")
        v["way"] = body["way"] or None
    if "delivered_on" in body:
        v["delivered_on"] = day(body.get("delivered_on"), "delivered")
    if "note" in body:
        v["note"] = text(body.get("note"), 500)
    if "hidden" in body:
        v["hidden"] = bool(body["hidden"])
    if not v or not key:
        raise HTTPException(400, "nothing to change")
    with db.connect() as c:
        if not any(r["key"] == key for r in everything(c)) and not c.execute("SELECT 1 FROM ship_marks WHERE key = %s", (key,)).fetchone():
            raise HTTPException(404, "No such package")
        if v.get("hidden"):
            c.execute("DELETE FROM ship_added WHERE number = %s", (key,))
        c.execute(f"INSERT INTO ship_marks (key, {', '.join(v)}) VALUES (%s, {', '.join(['%s'] * len(v))}) "
                  f"ON CONFLICT (key) DO UPDATE SET {', '.join(f'{k} = EXCLUDED.{k}' for k in v)}", (key, *v.values()))
    return {"ok": True}


def _cell(v: Any) -> Any:
    """Words off someone else's label never become a formula in the spreadsheet."""
    return "'" + v if isinstance(v, str) and v[:1] in "=+-@\t\r" else v


@router.get("/api/shipping/report.csv")
def report(year: int = Query(0, ge=0, le=2200)):
    y = overview(year)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Date", "Sent or received", "Carrier", "Service", "Tracking number", "From", "From address", "To", "To address", "Weight", "Postage", "Delivered", "Note"])
    for r in y["packages"]:
        a, b = r.get("from") or {}, r.get("to") or {}
        w.writerow([_cell(x) for x in (r["date"], r["direction"], r["carrier_name"], r.get("service") or "", r["number"], a.get("name", ""), shipping.line(a, name=False), b.get("name", ""),
                                       shipping.line(b, name=False), r.get("weight") or "", f"{r['postage']:.2f}" if r.get("postage") else "", r["delivered_on"] or "", r["note"])])
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="Packages {y["year"]} (OneNAS).csv"'})
