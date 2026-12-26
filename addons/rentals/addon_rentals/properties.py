"""Properties: a rental, a house or a vacation place, with its documents gathered in one page.

A property holds the folders its documents live in and words that appear in them (a street address,
a unit name). Its page sorts those documents into leases, rent, repairs, insurance and so on, adds up
the amounts found on them by year, lists the dates coming up, and exports a year's documents as a
zip for an accountant.
"""
import csv
import io
import os
import re
import tempfile
import zipfile
from datetime import date
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from onenas import accounts, config, db, organize, sensitive

router = APIRouter()

# What each kind of document looks like, checked in order on its type, category, title and name
BUCKETS = [
    ("lease", "Leases & tenants", r"lease|tenan|rental (agreement|application)|move.?(in|out)|evict|renter"),
    ("rent", "Rent & income", r"\brent\b|rent (roll|ledger|receipt|payment)|security deposit|income statement|owner statement"),
    ("repairs", "Repairs & upkeep", r"repair|maint|plumb|hvac|roof|electric(al|ian)|contractor|work order|handyman|landscap|pest|appliance|invoice|estimate|quote"),
    ("insurance", "Insurance", r"insur|policy|declaration|claim|premium"),
    ("taxes", "Taxes", r"\btax|1099|1098|assessment|appraisal|depreciation"),
    ("mortgage", "Mortgage & purchase", r"mortgage|loan|escrow|closing|deed|title|hud|settlement statement|note\b|refinanc|purchase agreement"),
    ("utilities", "Utilities", r"utilit|electric|water|sewer|gas bill|natural gas|trash|internet|duke energy|piedmont"),
    ("hoa", "HOA & permits", r"\bhoa\b|homeowners assoc|permit|inspection|code enforcement|zoning"),
]
OTHER = ("other", "Other")
MAX_EXPORT_FILES = 5000
MAX_EXPORT_BYTES = 4 * 1024 ** 3


def bucket_of(r):
    hay = " ".join(str(r.get(k) or "") for k in ("doc_type", "category", "title", "name")).lower()
    for key, _, pat in BUCKETS:
        if re.search(pat, hay):
            return key
    return OTHER[0]


LABELS = {k: l for k, l, _ in BUCKETS} | {OTHER[0]: OTHER[1]}


def _like(s):
    return "%" + s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def where(p):
    """SQL (and parameters) for the items that belong to property p: inside one of its folders, or
    naming one of its words in the title, sender, name or the start of the text. Of those this account
    may see: a property's words are found wherever a file is, in somebody's private folder too, and its
    page, its year as a zip, its report and its leases are for every account."""
    parts, params = [], []
    for f in p["folders"] or []:
        parts.append("(path LIKE %s)")
        params.append(f.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%")
    for k in p["keywords"] or []:
        parts.append("(coalesce(title, '') ILIKE %s OR coalesce(correspondent, '') ILIKE %s OR name ILIKE %s "
                     "OR left(coalesce(text_content, ''), 50000) ILIKE %s)")
        params += [_like(k)] * 4
    if not parts:
        return "false", params
    sc, sp = accounts.scope_sql()
    return "(" + " OR ".join(parts) + ")" + sc + sensitive.sql(), params + sp


def _in_box(box, kept):
    """The folders in the form's box, which has ", " between them. A name can have a comma of its own ("Smith, John")
    or a space at its end, so as much of the box as names a folder that's there is taken for that one."""
    out: list[str] = []
    bits = re.split(r"(, ?)", box)                 # a name, what's between it and the next, a name...
    while bits and len(out) < 12:
        for n in (9, 7, 5, 3, 1):                  # the most first: a name with four commas in it
            name = "".join(bits[:n])
            rel = organize.picked(name, kept)
            if rel and (rel in kept or os.path.isdir(os.path.join(config.DATA_ROOT, rel))):
                break
        if name.strip():
            out.append(name)
        bits = bits[n + 1:]
    return out


def _clean(body, kept=()):        # kept: the folders the property has already
    name = str(body.get("name") or "").strip()[:80]
    if not name:
        raise HTTPException(400, "give the property a name")
    address = str(body.get("address") or "").strip()[:200]

    def lst(v, n=12, size=200):
        if isinstance(v, str):
            v = v.split(",")
        return [str(x).strip()[:size] for x in (v or []) if str(x).strip()][:n]
    folders, sent = [], body.get("folders") or []
    for f in _in_box(sent, kept) if isinstance(sent, str) else [str(x) for x in sent if str(x).strip()][:12]:
        rel = organize.picked(f, kept)
        if not rel:
            raise HTTPException(400, f"not a folder inside the share: {f}")
        folders.append(rel)
    keywords = [k for k in lst(body.get("keywords")) if len(k) >= 3]
    if not keywords and address:          # the street part of the address is the best first guess
        street = address.split(",")[0].strip()
        if len(street) >= 3:
            keywords = [street]
    if not folders and not keywords:
        raise HTTPException(400, "add a folder or a word that appears in its documents, like the street address")
    return {"name": name, "address": address, "folders": folders, "keywords": keywords}


def _told(c, p):
    """The property as this account is given it. Its page says where its documents come from, folder by folder: one
    that isn't there for the account, in a locked folder or in somebody else's private one, isn't named to it. To be
    asked after where(), which goes by all of them."""
    sees = accounts.sight(c)
    p["folders"] = [f for f in p["folders"] or [] if sees(f)]
    return p


@router.get("/api/properties")
def list_properties():
    with db.connect() as c:
        props = c.execute("SELECT * FROM properties ORDER BY name").fetchall()
        y = date.today().year
        for p in props:
            w, params = where(p)
            s = c.execute(f"""SELECT count(*) AS n,
                                     coalesce(sum(amount) FILTER (WHERE extract(year FROM coalesce(doc_date, mtime::date)) = %s), 0)::float AS year_total,
                                     min(expires) FILTER (WHERE expires >= current_date) AS next_date
                              FROM items WHERE {w}""", (y, *params)).fetchone()
            _told(c, p).update(s, year=y)
    return props


@router.post("/api/properties")
def add_property(body: dict = Body(...)):
    p = _clean(body)
    with db.connect() as c:
        if c.execute("SELECT count(*) AS n FROM properties").fetchone()["n"] >= 50:
            raise HTTPException(400, "that's the most properties OneNAS keeps (50)")
        return c.execute("INSERT INTO properties (name, address, folders, keywords) VALUES (%(name)s, %(address)s, "
                         "%(folders)s, %(keywords)s) RETURNING *", p).fetchone()


@router.put("/api/properties/{pid}")
def edit_property(pid: int, body: dict = Body(...)):
    with db.connect() as c:
        p = _clean(body, _get(c, pid)["folders"] or ())
        r = c.execute("UPDATE properties SET name=%(name)s, address=%(address)s, folders=%(folders)s, keywords=%(keywords)s "
                      "WHERE id=%(id)s RETURNING *", {**p, "id": pid}).fetchone()
    if not r:
        raise HTTPException(404, "no such property")
    return r


@router.delete("/api/properties/{pid}")
def delete_property(pid: int):
    """Forgets the property. Its documents stay exactly where they are."""
    with db.connect() as c:
        c.execute("DELETE FROM properties WHERE id=%s", (pid,))
    return {"ok": True}


def _get(c, pid):
    p = c.execute("SELECT * FROM properties WHERE id=%s", (pid,)).fetchone()
    if not p:
        raise HTTPException(404, "no such property")
    return p


COLS = "id, path, name, title, ext, kind, sensitive, doc_type, correspondent, category, amount, doc_date, expires, mtime, size"


@router.get("/api/properties/{pid}")
def property_page(pid: int, year: int | None = Query(None, ge=1900, le=2200)):
    with db.connect() as c:
        p = _get(c, pid)
        w, params = where(p)
        rows = c.execute(f"SELECT {COLS} FROM items WHERE {w} ORDER BY coalesce(doc_date, mtime::date) DESC LIMIT 5000",
                         params).fetchall()
        _told(c, p)
    years: dict[int, dict[str, Any]] = {}
    buckets: dict[str, dict[str, Any]] = {}
    for r in rows:
        r["bucket"] = bucket_of(r)
        d = r["doc_date"] or (r["mtime"].date() if r["mtime"] else None)
        r["year"] = d.year if d else None
        if r["year"]:
            y = years.setdefault(r["year"], {"year": r["year"], "n": 0, "total": 0.0, "by": {}})
            y["n"] += 1
            if r["amount"] is not None:
                y["total"] += float(r["amount"])
                y["by"][r["bucket"]] = y["by"].get(r["bucket"], 0.0) + float(r["amount"])
    yr = year or (max(years) if years else date.today().year)
    for r in rows:
        if year is None or r["year"] == yr:
            b = buckets.setdefault(r["bucket"], {"key": r["bucket"], "label": LABELS[r["bucket"]], "n": 0, "total": 0.0, "items": []})
            b["n"] += 1
            b["total"] += float(r["amount"] or 0)
            if len(b["items"]) < 60:
                b["items"].append(r)
    order = [k for k, _, _ in BUCKETS] + [OTHER[0]]
    today = date.today()
    upcoming = sorted((r for r in rows if r["expires"] and r["expires"] >= today), key=lambda r: r["expires"])[:10]
    for r in rows:
        r.pop("mtime", None)
    return {"property": p, "year": yr if year else None, "years": sorted(years.values(), key=lambda y: -y["year"]),
            "buckets": sorted(buckets.values(), key=lambda b: order.index(b["key"])), "upcoming": upcoming,
            "total": len(rows), "labels": LABELS}


@router.get("/api/properties/{pid}/export")
def export_year(pid: int, year: int = Query(..., ge=1900, le=2200)):
    """A zip of the year's documents, in a folder per kind, with a summary.csv of dates and amounts."""
    with db.connect() as c:
        p = _get(c, pid)
        w, params = where(p)
        rows = c.execute(f"""SELECT {COLS} FROM items WHERE {w}
                               AND extract(year FROM coalesce(doc_date, mtime::date)) = %s
                             ORDER BY coalesce(doc_date, mtime::date) LIMIT %s""",
                         (*params, year, MAX_EXPORT_FILES + 1)).fetchall()
    if not rows:
        raise HTTPException(404, f"no documents for {p['name']} in {year}")
    if len(rows) > MAX_EXPORT_FILES or sum(r["size"] or 0 for r in rows) > MAX_EXPORT_BYTES:
        raise HTTPException(413, "that's too much for one zip; narrow the property's folders or words")
    safe = re.sub(r'[\\/:*?"<>|]+', "-", p["name"]).strip(" .") or "Property"
    top = f"{safe} {year}"
    cache = os.environ.get("CACHE_DIR", "/cache")
    os.makedirs(cache, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".onenas-export-", suffix=".zip", dir=cache)
    os.close(fd)
    summary = io.StringIO()
    out = csv.writer(summary)
    out.writerow(["Date", "Kind", "Title", "From", "Amount", "File in zip", "Path on the NAS"])
    used = set()
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
            for r in rows:
                full = os.path.join(config.DATA_ROOT, r["path"])
                if not os.path.isfile(full):
                    continue
                label = LABELS[bucket_of(r)]
                arc = f"{top}/{label}/{r['name']}"
                n = 2
                while arc.lower() in used:
                    stem, ext = os.path.splitext(r["name"])
                    arc = f"{top}/{label}/{stem} ({n}){ext}"
                    n += 1
                used.add(arc.lower())
                z.write(full, arc, compress_type=zipfile.ZIP_STORED if r["kind"] in ("image", "video", "pdf") else zipfile.ZIP_DEFLATED)
                d = r["doc_date"] or (r["mtime"].date() if r["mtime"] else "")
                out.writerow([d, label, r["title"] or r["name"], r["correspondent"] or "",
                              "" if r["amount"] is None else f"{float(r['amount']):.2f}", arc[len(top) + 1:], r["path"]])
            z.writestr(f"{top}/summary.csv", "\ufeff" + summary.getvalue())
    except Exception:
        os.unlink(tmp)
        raise
    return FileResponse(tmp, media_type="application/zip", filename=f"{top}.zip",
                        background=BackgroundTask(os.unlink, tmp))


# ---------------------------------------------------------------- yearly expense report
# Lines of IRS Schedule E (Supplemental Income and Loss), Part I. Each document's type, title,
# sender and name are checked in order; the first match wins. A starting point for an accountant,
# not a tax return: every line lists its documents so each one can be checked.
SCHED_E = [
    ("3", "Rents received", "income", r"\brent\b(?! ?(al)? ?agreement)|rent (roll|ledger|receipt|payment)|tenant payment|owner statement|income statement|security deposit"),
    ("12", "Mortgage interest", "expense", r"mortgage|1098\b|loan statement|escrow"),
    ("9", "Insurance", "expense", r"insur|policy|premium|declaration"),
    ("16", "Taxes", "expense", r"property tax|tax bill|county tax|\btax\b|assessment"),
    ("17", "Utilities", "expense", r"utilit|electric(?!ian)|water|sewer|gas bill|natural gas|trash|internet|duke energy|piedmont|spectrum"),
    ("11", "Management fees", "expense", r"management fee|property manag"),
    ("8", "Commissions", "expense", r"commission|leasing fee|finder"),
    ("10", "Legal and professional fees", "expense", r"attorney|legal|lawyer|\bcpa\b|accountant|bookkeep|evict"),
    ("5", "Advertising", "expense", r"advertis|zillow|listing fee|apartments\.com|marketing"),
    ("7", "Cleaning and maintenance", "expense", r"clean|maint|landscap|lawn|pest|janitor|snow|pool service|hvac service|gutter"),
    ("14", "Repairs", "expense", r"repair|plumb|roof|electrician|contractor|work order|handyman|fix|replace|install|appliance|driveway|gravel"),
    ("15", "Supplies", "expense", r"supplies|home depot|lowe'?s|hardware|menards"),
    ("6", "Auto and travel", "expense", r"mileage|travel|gas station|fuel"),
    ("19", "Other", "expense", r"hoa|homeowners assoc|permit|inspection|license|fee|invoice|receipt|bill"),
]
LINE_LABEL = {k: l for k, l, _, _ in SCHED_E}


def sched_line(r):
    hay = " ".join(str(r.get(k) or "") for k in ("doc_type", "title", "correspondent", "name", "category")).lower()
    for line, _, kind, pat in SCHED_E:
        if re.search(pat, hay):
            return line, kind
    return None, None


def report_rows(c, p, year):
    w, params = where(p)
    rows = c.execute(f"""SELECT {COLS} FROM items WHERE {w}
                           AND extract(year FROM coalesce(doc_date, mtime::date)) = %s
                         ORDER BY coalesce(doc_date, mtime::date)""", (*params, year)).fetchall()
    lines: dict[str, dict[str, Any]] = {}
    missing: list[Any] = []
    unsorted: list[Any] = []
    for r in rows:
        line, kind = sched_line(r)
        if r["amount"] is None:
            if line:
                missing.append(r)
            continue
        if not line:
            unsorted.append(r)
            continue
        L = lines.setdefault(line, {"line": line, "label": LINE_LABEL[line], "kind": kind, "total": 0.0, "items": []})
        L["total"] += float(r["amount"])
        L["items"].append(r)
    order = [k for k, _, _, _ in SCHED_E]
    out = sorted(lines.values(), key=lambda L: order.index(L["line"]))
    income = sum(L["total"] for L in out if L["kind"] == "income")
    expenses = sum(L["total"] for L in out if L["kind"] == "expense")
    for r in rows:
        r.pop("mtime", None)
    return {"property": p, "year": year, "lines": out, "income": round(income, 2), "expenses": round(expenses, 2),
            "net": round(income - expenses, 2), "no_amount": missing[:200], "unsorted": unsorted[:200], "documents": len(rows)}


@router.get("/api/properties/{pid}/report")
def report(pid: int, year: int = Query(..., ge=1900, le=2200), format: str = "json"):
    """The year's income and expenses by Schedule E line. format=csv gives a spreadsheet."""
    with db.connect() as c:
        p = _get(c, pid)
        rep = report_rows(c, p, year)
        _told(c, p)
    if format != "csv":
        return rep
    buf = io.StringIO()
    out = csv.writer(buf)
    out.writerow([f"{p['name']}: income and expenses for {year}"])
    if p.get("address"):
        out.writerow([p["address"]])
    out.writerow(["Made by OneNAS from the amounts read off each document. Check each line before using it."])
    out.writerow([])
    out.writerow(["Schedule E line", "Category", "Total"])
    for L in rep["lines"]:
        out.writerow([L["line"], L["label"], f"{L['total']:.2f}"])
    out.writerow(["", "Total income", f"{rep['income']:.2f}"])
    out.writerow(["", "Total expenses", f"{rep['expenses']:.2f}"])
    out.writerow(["", "Net", f"{rep['net']:.2f}"])
    out.writerow([])
    out.writerow(["Line", "Category", "Date", "From", "Title", "Amount", "File on the NAS"])
    for L in rep["lines"]:
        for r in L["items"]:
            out.writerow([L["line"], L["label"], r["doc_date"] or "", r["correspondent"] or "", r["title"] or r["name"],
                          f"{float(r['amount']):.2f}", r["path"]])
    for r in rep["unsorted"]:
        out.writerow(["?", "Not sorted", r["doc_date"] or "", r["correspondent"] or "", r["title"] or r["name"],
                      f"{float(r['amount']):.2f}", r["path"]])
    safe = re.sub(r'[\\/:*?"<>|]+', "-", p["name"]).strip(" .") or "Property"
    from fastapi.responses import Response
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{safe} {year} income and expenses.csv"'})


def tax_rentals(c, year):
    """The tax pack's rental section: each property with income or costs that year."""
    out = []
    for p in c.execute("SELECT * FROM properties ORDER BY lower(name)").fetchall():
        rep = report_rows(c, p, year)
        if rep["lines"]:
            out.append({"id": p["id"], "name": p["name"], "income": rep["income"], "expenses": rep["expenses"], "net": rep["net"]})
    return out


def tax_zip(c, year):
    """Files for the tax pack's zip: each property's income and expenses, as a spreadsheet."""
    out = []
    for r in tax_rentals(c, year):
        body = report(r["id"], year=year, format="csv").body
        safe = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "-", str(r["name"])).strip(" .")[:120] or "file"
        out.append((f"Rental property/{safe} {year} income and expenses.csv", bytes(body),
                    f"Rental: {r['name']}: income ${r['income']:,.2f}, expenses ${r['expenses']:,.2f}, net ${r['net']:,.2f}"))
    return out
