"""The tax pack: one year's tax documents gathered into a zip for an accountant, with each rental
property's income and expenses (Schedule E lines), and a checklist of what came last year but
hasn't turned up yet ("1099-INT from Ally Bank").

Forms for a tax year usually arrive early the next year, so a W-2 or 1099 counts for a year when
its date is in that year or January to April of the next, or the year is in its title or name.
Receipts, bills and donations count by their own date. It's a starting point, not tax advice:
the page and the zip both say to check it."""
import os
import re
import tempfile
import zipfile
from datetime import date
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from . import config, db, properties

router = APIRouter()
MAX_ZIP = 4 * 1024 ** 3

# (key, label, pattern over doc type/title/sender/name, is it a form that arrives the next year)
KINDS = [
    ("w2", "W-2 wages", r"\bw-?2\b", True),
    ("1099", "1099 income (interest, dividends, brokerage, contract work)", r"\b1099(-?[a-z]{1,5})?\b", True),
    ("1098", "1098 mortgage interest or tuition", r"\b1098(-?[a-z])?\b", True),
    ("k1", "K-1 partnership or trust income", r"\bk-?1\b|schedule k-1", True),
    ("health", "Health coverage and HSA (1095, 5498-SA, 1099-SA)", r"\b1095(-?[abc])?\b|\b5498(-?sa)?\b|\bhsa\b", True),
    ("ssa", "Social Security and retirement (SSA-1099, 1099-R, 5498)", r"ssa-?1099|1099-?r\b|\b5498\b", True),
    ("property_tax", "Property tax bills", r"property tax|real estate tax|county tax|tax bill|ad valorem", False),
    ("donations", "Charitable donations", r"donation|charit|tax[- ]deductible|contribution receipt|goodwill|salvation army", False),
    ("childcare", "Childcare and dependent care", r"daycare|day care|child ?care|after[- ]school|preschool", False),
    ("estimated", "Estimated tax payments", r"estimated tax|1040-?es\b|eftps|irs direct pay", False),
    ("returns", "Last year's return", r"\b1040\b|tax return", True),
]
KIND = {k: (lbl, re.compile(p, re.I), nxt) for k, lbl, p, nxt in KINDS}



def _remove(path):
    """Delete a temporary file once it has been sent."""
    if os.path.exists(path):
        os.unlink(path)

def _hay(r):
    return " ".join(str(r.get(k) or "") for k in ("doc_type", "title", "correspondent", "name")).lower()


def kind_of(r):
    hay = _hay(r)
    for k, (_, rx, _) in KIND.items():
        if rx.search(hay):
            return k
    return None


def _in_year(r, k, year):
    d = r.get("doc_date") or (r["mtime"].date() if r.get("mtime") else None)
    if KIND[k][2]:                                   # a form: named for a year, or it arrived early the next year
        named = {int(y) for y in re.findall(r"\b(19\d\d|20\d\d)\b", f"{r.get('title') or ''} {r.get('name') or ''}")}
        if named:
            return year in named
        return d is not None and (d.year - 1 if d.month <= 4 else d.year) == year
    return d is not None and d.year == year


def _sender(r):
    s = (r.get("correspondent") or "").strip().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def gather(c, year):
    rows = c.execute("""SELECT id, path, name, title, doc_type, correspondent, amount, doc_date, mtime, ext FROM items
                        WHERE coalesce(doc_date, mtime::date) BETWEEN %s AND %s AND path NOT LIKE '\\_to\\_delete/%%'""",
                     (date(year - 1, 1, 1), date(year + 1, 12, 31))).fetchall()
    found: dict[str, list[Any]] = {k: [] for k in KIND}
    for r in rows:
        k = kind_of(r)
        if k and _in_year(r, k, year):
            found[k].append(r)
    return found


def checklist(c, year):
    this, last = gather(c, year), gather(c, year - 1)
    missing = []
    for k, docs in last.items():
        if k == "returns":
            continue
        senders = {_sender(r) for r in this[k]}
        for r in docs:
            s = _sender(r)
            if s and s not in senders and not any(s in x or x in s for x in senders if x):
                missing.append({"kind": k, "label": KIND[k][0], "from": r["correspondent"], "last_year": r["id"],
                                "title": r["title"] or r["name"]})
                senders.add(s)
            elif not s and not this[k]:
                missing.append({"kind": k, "label": KIND[k][0], "from": "", "last_year": r["id"], "title": r["title"] or r["name"]})
                break
    return this, missing


@router.get("/api/taxes/{year}")
def tax_year(year: int):
    if not 1990 <= year <= 2200:
        raise HTTPException(400, "bad year")
    with db.connect() as c:
        found, missing = checklist(c, year)
        props = c.execute("SELECT * FROM properties ORDER BY lower(name)").fetchall()
        rentals = []
        for p in props:
            rep = properties.report_rows(c, p, year)
            if rep["lines"]:
                rentals.append({"id": p["id"], "name": p["name"], "income": rep["income"], "expenses": rep["expenses"], "net": rep["net"]})
    groups = [{"kind": k, "label": KIND[k][0], "docs": [{x: r[x] for x in ("id", "path", "name", "title", "correspondent", "amount", "doc_date")}
                                                       for r in docs]} for k, docs in found.items() if docs]
    return {"year": year, "groups": groups, "missing": missing, "rentals": rentals,
            "count": sum(len(g["docs"]) for g in groups)}


def _safe(s):
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "-", str(s)).strip(" .")[:120] or "file"


@router.get("/api/taxes/{year}/zip")
def tax_zip(year: int):
    data = tax_year(year)
    root = os.path.realpath(config.DATA_ROOT)
    cache = os.path.join(os.environ.get("CACHE_DIR", "/cache"), "taxpack")
    os.makedirs(cache, exist_ok=True)
    fd, tmp = tempfile.mkstemp(suffix=".zip", dir=cache)
    os.close(fd)
    total = 0
    lines = [f"Tax documents for {year}, gathered by OneNAS on {date.today():%B %-d, %Y}.",
             "A starting point: check that everything is here and belongs, before using it.", ""]
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z, db.connect() as c:
        for g in data["groups"]:
            lines.append(f"{g['label']}: {len(g['docs'])}")
            used = set()
            for d in g["docs"]:
                full = os.path.realpath(os.path.join(root, d["path"]))
                if not full.startswith(root + os.sep) or not os.path.isfile(full):
                    continue
                total += os.path.getsize(full)
                if total > MAX_ZIP:
                    os.unlink(tmp)
                    raise HTTPException(413, "That's more than 4 GB of documents: download them from the page instead")
                arc = f"{_safe(g['label'].split(' (')[0])}/{_safe(d['name'])}"
                n = 2
                while arc in used:
                    base, ext = os.path.splitext(arc)
                    arc, n = f"{base} ({n}){ext}", n + 1
                used.add(arc)
                z.write(full, arc)
        for p in data["rentals"]:
            prop = c.execute("SELECT * FROM properties WHERE id = %s", (p["id"],)).fetchone()
            resp = properties.report(p["id"], year=year, format="csv")
            z.writestr(f"Rental property/{_safe(prop['name'])} {year} income and expenses.csv", resp.body)
            lines.append(f"Rental: {prop['name']}: income ${p['income']:,.2f}, expenses ${p['expenses']:,.2f}, net ${p['net']:,.2f}")
        if data["missing"]:
            lines += ["", "Came last year but not found for this year yet:"]
            lines += [f"- {m['label']}" + (f" from {m['from']}" if m["from"] else "") for m in data["missing"]]
        z.writestr("README.txt", "\n".join(lines) + "\n")
    return FileResponse(tmp, media_type="application/zip", filename=f"Taxes {year} (OneNAS).zip",
                        background=BackgroundTask(_remove, tmp))
