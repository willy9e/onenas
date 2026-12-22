"""Expiry and warranty reminders: passports, licenses, vehicle registrations, insurance policies,
warranties, leases, memberships. Each kind gets its own warning time (a passport needs months:
many countries want 6 months left on it; a bill needs days), and an alert at that point and again
a week before.

The AI already reads an "expires" date off documents. For documents it read before that existed,
or without the AI, a pattern pass looks for "Expires 03/14/2029", "EXP 03/2029", "Valid thru…",
"Warranty until…" in the text. Add-ons add their own dates (warranties, lease ends) to the same list."""
import calendar
import re
from datetime import date

from . import config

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
    found = [(r["id"], d) for r in rows if (d := find_expiry(r["text"], r["doc_date"]))]
    if rows:                             # one write for the batch, not one per document
        conn.execute("""UPDATE items i SET expiry_checked = true, expires = coalesce(i.expires, f.d)
                        FROM unnest(%s::bigint[]) AS a(id) LEFT JOIN unnest(%s::bigint[], %s::date[]) AS f(id, d) USING (id) WHERE i.id = a.id""",
                     ([r["id"] for r in rows], [x for x, _ in found], [d for _, d in found]))
    return len(found)


# ---------------------------------------------------------------- one list for Coming up and alerts
def upcoming(conn, days=120, past=60):
    """Dated things from documents and from add-ons (warranties, leases), soonest first."""
    today = date.today()
    out = []
    for r in conn.execute("""SELECT id, path, name, title, doc_type, correspondent, amount, doc_date, expires, category, ext, kind
                             FROM items WHERE expires IS NOT NULL AND expires BETWEEN current_date - %s::int AND current_date + %s::int
                             ORDER BY expires""", (past, days)):
        k, lbl, lead = kind_of(r)
        out.append({**r, "source": "document", "what": k, "label": lbl, "warn_days": lead})
    from . import addons
    for rows in addons.call_all("coming_up", conn, days, past):   # warranties, leases (from add-ons)
        out += rows
    from . import automations
    out += automations.coming_up(conn, days, past)
    out = [x for x in out if x["expires"] and (x["expires"] - today).days >= -past]
    from . import prefs
    leads = prefs.owner_prefs(conn)["due.leads"]          # the owner's own warning times (Coming up's options)
    for x in out:
        x["days_left"] = (x["expires"] - today).days
        if x["what"] in leads:
            x["warn_days"] = leads[x["what"]]
    out.sort(key=lambda x: x["expires"])
    return out


def alerts(conn):
    """Things reaching their warning time (and a week out). One message per thing per stage."""
    from . import notify
    msgs = []
    for x in upcoming(conn, days=200, past=0):
        left, lead = x["days_left"], x["warn_days"]
        stage = "week" if left <= 7 else "lead" if left <= lead else None
        if not stage or x["what"] in ("bill", "other", "reminder"):
            continue                         # bills and other due dates are in the daily summary
        key = f"expiry:{x['source']}:{x.get('id') or x.get('inventory_id') or x.get('unit_id')}:{x['expires']}:{stage}"
        if notify._once(conn, key, 24 * 400):
            when = "today" if left == 0 else "tomorrow" if left == 1 else f"in {left} days"
            link = x.get("link") or "#/deadlines"
            msgs.append((f"{x['label']} {when}", f"{x['title'] or x['name']}: {x['expires']:%b %-d, %Y}", link, "due", "default"))
    return msgs
