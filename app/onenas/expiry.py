"""Expiry and warranty reminders: passports, licenses, vehicle registrations, insurance policies,
warranties, leases, memberships. Each kind gets its own warning time (a passport needs months:
many countries want 6 months left on it; a bill needs days), and an alert at that point and again
a week before.

The AI already reads an "expires" date off documents. For documents it read before that existed,
or without the AI, a pattern pass looks for "Expires 03/14/2029", "EXP 03/2029", "Valid thru…",
"Warranty until…" in the text. Home inventory warranties and lease ends join the same list."""
import calendar
import re
from datetime import date, timedelta

from . import config, db

# (key, label, words, warn this many days ahead)
KINDS = [
    ("passport", "Passport expires", r"passport", 180),
    ("license", "License expires", r"driver'?s? licen[cs]e|\bdl\b|state id|identification card|real id|concealed carry|permit", 60),
    ("vehicle", "Registration or inspection due", r"registration|inspection|tag renewal|title|dmv|vehicle", 30),
    ("insurance", "Policy renews", r"insurance|policy|declarations?|premium|coverage", 30),
    ("warranty", "Warranty ends", r"warrant|guarantee|protection plan|applecare", 30),
    ("lease", "Lease ends", r"\blease\b|rental agreement", 60),
    ("membership", "Renews", r"membership|subscription|renewal|annual plan|domain", 14),
    ("card", "Card expires", r"credit card|debit card|card ending", 30),
    ("bill", "Due", r"bill|invoice|statement|payment due|amount due", None),
]
_RX = [(k, lbl, re.compile(p, re.I), lead) for k, lbl, p, lead in KINDS]


def kind_of(r):
    hay = " ".join(str(r.get(k) or "") for k in ("doc_type", "title", "name", "correspondent", "category"))
    for k, lbl, rx, lead in _RX:
        if rx.search(hay):
            return k, lbl, lead if lead is not None else config.NOTIFY_DUE_DAYS
    return "other", "Due", config.NOTIFY_DUE_DAYS


# ---------------------------------------------------------------- finding dates in text
MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m} | {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m}
CUE = r"(?:expir(?:es|ation|y)(?:\s+date)?|exp\.?(?:\s+date)?|valid\s+(?:until|thru|through|to)|good\s+(?:thru|through)|" \
      r"warranty\s+(?:ends|expires|until|through|period ends)|coverage\s+(?:ends|through)|renew(?:al)?\s+(?:date|by|on)|policy\s+period\s+(?:ends|to))"
DATE = r"(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{4}|[A-Za-z]{3,9}\.?\s+\d{1,2},?\s+\d{4}|\d{1,2}\s+[A-Za-z]{3,9}\.?\s+\d{4}|[A-Za-z]{3,9}\.?\s+\d{4})"
FIND = re.compile(CUE + r"[\s:\-–]*(?:on\s+|date[:\s]*)?" + DATE, re.I)


def parse_date(s):
    s = s.strip().rstrip(".,")
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            return date.fromisoformat(s)
        m = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})", s)
        if m:
            mo, d, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            y += 2000 if y < 100 else 0
            return date(y, mo, d)
        m = re.fullmatch(r"(\d{1,2})[/-](\d{4})", s)              # MM/YYYY: the end of that month
        if m:
            mo, y = int(m.group(1)), int(m.group(2))
            return date(y, mo, calendar.monthrange(y, mo)[1])
        m = re.fullmatch(r"([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})", s)
        if m and m.group(1).lower() in MONTHS:
            return date(int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2)))
        m = re.fullmatch(r"(\d{1,2})\s+([A-Za-z]{3,9})\.?\s+(\d{4})", s)
        if m and m.group(2).lower() in MONTHS:
            return date(int(m.group(3)), MONTHS[m.group(2).lower()], int(m.group(1)))
        m = re.fullmatch(r"([A-Za-z]{3,9})\.?\s+(\d{4})", s)
        if m and m.group(1).lower() in MONTHS:
            y, mo = int(m.group(2)), MONTHS[m.group(1).lower()]
            return date(y, mo, calendar.monthrange(y, mo)[1])
    except ValueError:
        return None
    return None


def find_expiry(text, doc_date=None):
    """The latest expiry-like date the text states (after the document's own date), or None."""
    best = None
    for m in FIND.finditer(text or ""):
        d = parse_date(m.group(1))
        if not d or not 1990 <= d.year <= 2100:
            continue
        if doc_date and d <= doc_date:
            continue
        if best is None or d > best:
            best = d
    return best


def backfill(conn, limit=300):
    """Look for expiry dates in text the AI didn't date. Worker calls this; returns how many found."""
    rows = conn.execute("""SELECT id, doc_date, left(text_content, 30000) AS text FROM items
                           WHERE expires IS NULL AND NOT expiry_checked AND text_content IS NOT NULL
                           ORDER BY id DESC LIMIT %s""", (limit,)).fetchall()
    n = 0
    for r in rows:
        d = find_expiry(r["text"], r["doc_date"])
        conn.execute("UPDATE items SET expiry_checked = true, expires = coalesce(expires, %s) WHERE id = %s", (d, r["id"]))
        n += bool(d)
    return n


# ---------------------------------------------------------------- one list for Coming up and alerts
def upcoming(conn, days=120, past=60):
    """Dated things from documents, inventory warranties and leases, soonest first."""
    today = date.today()
    out = []
    for r in conn.execute("""SELECT id, path, name, title, doc_type, correspondent, amount, doc_date, expires, category, ext, kind
                             FROM items WHERE expires IS NOT NULL AND expires BETWEEN current_date - %s::int AND current_date + %s::int
                             ORDER BY expires""", (past, days)):
        k, lbl, lead = kind_of(r)
        out.append({**r, "source": "document", "what": k, "label": lbl, "warn_days": lead})
    for r in conn.execute("""SELECT id, name, brand, model, warranty_until, files FROM inventory
                             WHERE warranty_until BETWEEN current_date - %s::int AND current_date + %s::int""", (past, days)):
        out.append({"id": None, "inventory_id": r["id"], "title": f"{r['name']}" + (f" ({r['brand']} {r['model']})".replace(" )", ")") if r["brand"] or r["model"] else ""),
                    "name": r["name"], "expires": r["warranty_until"], "source": "inventory", "what": "warranty", "label": "Warranty ends",
                    "warn_days": 30, "path": "", "file_id": (r["files"] or [None])[0]})
    from . import units
    for u in units.ending(conn, days):
        out.append({"id": None, "unit_id": u["id"], "property_id": u["property_id"], "title": f"{u['property']} · {u['name']}" + (f" ({u['tenant']})" if u["tenant"] else ""),
                    "name": u["name"], "expires": u["lease_end"], "source": "lease", "what": "lease", "label": "Lease ends", "warn_days": units.NOTICE_DAYS,
                    "path": "", "amount": u["rent"], "file_id": u["lease_item_id"]})
    out = [x for x in out if x["expires"] and (x["expires"] - today).days >= -past]
    for x in out:
        x["days_left"] = (x["expires"] - today).days
    out.sort(key=lambda x: x["expires"])
    return out


def alerts(conn):
    """Things reaching their warning time (and a week out). One message per thing per stage."""
    from . import notify
    msgs = []
    for x in upcoming(conn, days=200, past=0):
        left, lead = x["days_left"], x["warn_days"]
        stage = "week" if left <= 7 else "lead" if left <= lead else None
        if not stage or x["what"] in ("bill", "other"):
            continue                         # bills and other due dates are in the daily summary
        key = f"expiry:{x['source']}:{x.get('id') or x.get('inventory_id') or x.get('unit_id')}:{x['expires']}:{stage}"
        if notify._once(conn, key, 24 * 400):
            when = "today" if left == 0 else "tomorrow" if left == 1 else f"in {left} days"
            link = f"#/properties/{x['property_id']}" if x["source"] == "lease" else "#/inventory" if x["source"] == "inventory" else "#/deadlines"
            msgs.append((f"{x['label']} {when}", f"{x['title'] or x['name']}: {x['expires']:%b %-d, %Y}", link, "due", "default"))
    return msgs
