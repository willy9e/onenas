"""Subscriptions: what charges you again and again, found in two places:
- receipts, bills and invoices OneNAS read, grouped by sender (the same company, a similar amount,
  at a steady interval);
- bank transactions, if the Rentals add-on reads your bank exports (the same payee, the same way).

A group counts when it has charged at least three times about a week, a month or three months
apart (two times about a year apart for yearly ones), with amounts within a third of each other.
The next charge is the last one plus the usual interval. A price rise is the newest amount being
more than 2% above the one before. You can rename one, mark it to cancel, say it's cancelled, or
that it isn't a subscription at all.

Free trials come from documents that mention a trial ending, with the date OneNAS read off them.
"""
import re
import statistics
from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Body, HTTPException

from onenas import accounts, db
from onenas.addon_kit import day, text

router = APIRouter()
CADENCE = [("weekly", 6, 8, 7, 52), ("monthly", 26, 35, 30.4, 12), ("quarterly", 85, 97, 91, 4), ("yearly", 350, 380, 365, 1)]
TRIAL = re.compile(r"(free )?trial (period )?(ends|expires|will end)|your trial|trial ending", re.I)
STATUSES = ("", "keep", "cancel", "cancelled", "not")


def key_of(s: str) -> str:
    s = re.sub(r"\d{2}/\d{2}|#\s*\d+|\b\d{4,}\b|\*\S+", " ", str(s or "").lower())
    s = re.sub(r"\b(pos|ach|debit|credit|purchase|recurring|payment|pmt|web|online|autopay|inc|llc|com|www)\b", " ", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return " ".join(s.split()[:3])


def _table(conn, name: str) -> bool:
    return conn.execute("SELECT to_regclass(%s) AS t", (name,)).fetchone()["t"] is not None


def charges(conn) -> list[dict[str, Any]]:
    """Every dated charge: (key, name, day, amount, source, item_id)."""
    out = []
    sc, sp = accounts.scope_sql()
    for r in conn.execute(f"""SELECT id, correspondent, amount, coalesce(doc_date, mtime::date) AS d FROM items
                              WHERE correspondent IS NOT NULL AND amount > 0 AND doc_type IN ('receipt', 'bill', 'invoice', 'statement')
                                AND path NOT LIKE '\\_to\\_delete/%%'{sc}""", sp):
        out.append({"key": key_of(r["correspondent"]), "name": r["correspondent"], "day": r["d"], "amount": float(r["amount"]),
                    "source": "documents", "item_id": r["id"]})
    if accounts.is_owner() and _table(conn, "bank_txns"):          # bank data is the owner's
        for r in conn.execute("SELECT payee, amount, posted FROM bank_txns WHERE amount < 0 AND coalesce(line, '') <> 'transfer'"):
            out.append({"key": key_of(r["payee"]), "name": r["payee"], "day": r["posted"], "amount": -float(r["amount"]),
                        "source": "bank", "item_id": None})
    return [c for c in out if c["key"] and c["day"]]


def _cadence(gaps: list[int]):
    if not gaps:
        return None
    g = statistics.median(gaps)
    for name, lo, hi, days, per_year in CADENCE:
        if lo <= g <= hi and sum(lo * 0.7 <= x <= hi * 1.3 for x in gaps) >= max(1, round(len(gaps) * 0.7)):
            return name, days, per_year
    return None


def find(conn) -> list[dict[str, Any]]:
    groups: dict[tuple, list[dict]] = {}
    for c in charges(conn):
        groups.setdefault((c["key"], c["source"]), []).append(c)
    marks = {m["key"]: m for m in conn.execute("SELECT * FROM subscription_marks")}
    found: dict[str, dict] = {}
    for (key, source), cs in groups.items():
        by_day: dict[date, dict] = {}
        for c in sorted(cs, key=lambda c: c["day"]):
            by_day.setdefault(c["day"], c)                  # the same bill saved twice counts once
        cs = list(by_day.values())
        gaps = [(b["day"] - a["day"]).days for a, b in zip(cs, cs[1:])]
        cad = _cadence(gaps)
        if not cad or len(cs) < (2 if cad[0] == "yearly" else 3):
            continue
        amounts = [c["amount"] for c in cs]
        med = statistics.median(amounts)
        if not all(abs(a - med) <= med / 3 for a in amounts[-4:]):
            continue
        name, days, per_year = cad
        last, prev = cs[-1], cs[-2]
        rise = last["amount"] > prev["amount"] * 1.02
        m = marks.get(key, {})
        item = {"key": key, "name": m.get("name") or last["name"], "found_as": last["name"], "cadence": name, "amount": last["amount"],
                "per_month": round(last["amount"] * per_year / 12, 2), "per_year": round(last["amount"] * per_year, 2),
                "last": last["day"], "next": last["day"] + timedelta(days=round(days)), "times": len(cs), "since": cs[0]["day"],
                "source": source, "item_id": last["item_id"], "price_rise": {"from": prev["amount"], "to": last["amount"], "on": last["day"]} if rise else None,
                "status": m.get("status", ""), "note": m.get("note", ""), "trial_ends": m.get("trial_ends")}
        # active: charged within two intervals, unless you said it's cancelled
        item["active"] = (date.today() - last["day"]).days <= days * 2 + 7 and item["status"] != "cancelled"
        if key not in found or source == "bank":            # the bank's record wins over the receipts'
            found[key] = item
    return sorted(found.values(), key=lambda s: (-s["active"], -s["per_year"]))


def trials(conn) -> list[dict[str, Any]]:
    sc, sp = accounts.scope_sql()
    rows = conn.execute(f"""SELECT id, path, name, title, correspondent, expires, left(text_content, 20000) AS t FROM items
                            WHERE expires >= current_date - 7 AND expires <= current_date + 120{sc}""", sp).fetchall()
    out = [{"item_id": r["id"], "name": r["correspondent"] or r["title"] or r["name"], "ends": r["expires"], "path": r["path"]}
           for r in rows if TRIAL.search(r["t"] or "") or TRIAL.search(r["title"] or "")]
    for m in conn.execute("SELECT * FROM subscription_marks WHERE trial_ends >= current_date - 7"):
        out.append({"item_id": None, "name": m["name"] or m["key"], "ends": m["trial_ends"], "path": ""})
    return sorted(out, key=lambda t: t["ends"])


@router.get("/api/subscriptions")
def list_subs():
    with db.connect() as c:
        subs = find(c)
        tr = trials(c)
    on = [s for s in subs if s["active"] and s["status"] != "not"]
    return {"subscriptions": [s for s in subs if s["status"] != "not"], "ignored": [s for s in subs if s["status"] == "not"],
            "per_month": round(sum(s["per_month"] for s in on), 2), "per_year": round(sum(s["per_year"] for s in on), 2),
            "to_cancel": round(sum(s["per_year"] for s in on if s["status"] == "cancel"), 2),
            "price_rises": [s for s in on if s["price_rise"]], "trials": tr}


@router.put("/api/subscriptions/{key}")
def mark(key: str, body: dict = Body(...)):
    """{name, status, trial_ends, note}: what's sent is changed, and the rest stays."""
    v: dict[str, Any] = {"key": text(key, 200)}
    if "status" in body:
        v["status"] = str(body["status"] or "")
        if v["status"] not in STATUSES:
            raise HTTPException(400, "unknown status")
    if "trial_ends" in body:
        v["trial_ends"] = day(body["trial_ends"], "trial end")
    for k, n in (("name", 80), ("note", 500)):
        if k in body:
            v[k] = text(body[k], n)
    with db.connect() as c:
        c.execute(f"""INSERT INTO subscription_marks ({', '.join(v)}) VALUES ({', '.join(['%s'] * len(v))})
                      ON CONFLICT (key) DO UPDATE SET {''.join(f'{k} = EXCLUDED.{k}, ' for k in v if k != 'key')}updated_at = now()""", tuple(v.values()))
    return {"ok": True}


def coming_up(conn, days, past):
    """Free trials ending, and yearly renewals."""
    out = []
    for t in trials(conn):
        if -past <= (t["ends"] - date.today()).days <= days:
            out.append({"id": t["item_id"], "title": f"{t['name']}: free trial ends", "name": t["name"], "expires": t["ends"], "source": "subscription",
                        "what": "trial", "label": "Trial ends", "warn_days": 7, "path": t["path"], "link": "#/subscriptions", "icon": "repeat"})
    for s in find(conn):
        if s["cadence"] == "yearly" and s["active"] and s["status"] not in ("not", "cancelled") and -past <= (s["next"] - date.today()).days <= days:
            out.append({"id": None, "title": f"{s['name']} renews", "name": s["name"], "expires": s["next"], "source": "subscription", "what": "renewal",
                        "label": "Renews", "warn_days": 30, "path": "", "amount": s["amount"], "link": "#/subscriptions", "icon": "repeat"})
    return out
