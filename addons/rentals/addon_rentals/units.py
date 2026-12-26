"""Leases and the rent roll: each property's units, who rents them, for how much and until when.

"Find leases" reads the leases in the property's folders and suggests units (with the AI when
it's set up, otherwise from the date and amount OneNAS already read off each lease); nothing is
saved until you add it. The rent roll is the year's rent received, month by month and unit by
unit, from the documents sorted under Schedule E line 3. Leases ending within 60 days show in
Coming up and send an alert."""
import json
import re
from datetime import date

from fastapi import APIRouter, Body, HTTPException, Query, Request

from onenas import accounts, activity, config, db, reading
from onenas.addon_kit import money, without_unseen
from . import properties

router = APIRouter()
FIELDS = ("name", "tenant", "rent", "deposit", "lease_start", "lease_end", "lease_item_id", "notes")
LEASE = re.compile(r"\blease\b|rental agreement|tenancy", re.I)
NOTICE_DAYS = 60


def _clean(body, new):
    out = {}
    for k in FIELDS:
        if k not in body and not (new and k == "name"):
            continue
        v = body.get(k)
        if k == "name":
            v = str(v or "").strip()[:80]
            if not v:
                raise HTTPException(400, "Give the unit a name (Unit A, Upstairs, the address…)")
        elif k in ("tenant", "notes"):
            v = str(v or "").strip()[:500]
        elif k in ("rent", "deposit"):
            v = money(v, k)
        elif k in ("lease_start", "lease_end"):
            v = date.fromisoformat(str(v)) if v else None
        elif k == "lease_item_id":
            v = int(v) if v else None
        out[k] = v
    return out


def _lease(c, v: dict, had: int | None = None) -> None:
    """A lease is named by somebody who may see that file, and it has to be there. The one a unit has already stays,
    whoever saves the unit."""
    if v.get("lease_item_id") and v["lease_item_id"] != had and not accounts.seen(c, [v["lease_item_id"]]):
        raise HTTPException(404, "No such lease")


def _prop(c, pid):
    p = c.execute("SELECT * FROM properties WHERE id = %s", (pid,)).fetchone()
    if not p:
        raise HTTPException(404, "no such property")
    return p


def _matcher(u):
    """A pattern that ties a rent document to a unit: its whole name ("Unit B"), or a tenant's name."""
    alts = []
    if (u["name"] or "").strip():
        alts.append(r"\s+".join(map(re.escape, u["name"].split())))
    for w in re.findall(r"[A-Za-z]{3,}", u["tenant"] or ""):
        if w.lower() not in ("the", "and", "llc", "inc", "mr", "mrs", "ms"):
            alts.append(re.escape(w))
    return re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(alts) + r")(?![A-Za-z0-9])", re.I) if alts else None


def rent_roll(c, p, year, units):
    rep = properties.report_rows(c, p, year)
    rent = next((L for L in rep["lines"] if L["line"] == "3"), None)
    months = {u["id"]: [0.0] * 12 for u in units}
    other = [0.0] * 12
    pats = {u["id"]: _matcher(u) for u in units}
    for r in (rent["items"] if rent else []):
        d = r["doc_date"]
        if not d:
            continue
        hay = " ".join(str(r.get(k) or "") for k in ("title", "name", "correspondent")).replace("_", " ").replace("-", " ")
        hits = [uid for uid, rx in pats.items() if rx and rx.search(hay)]
        target = months[hits[0]] if len(hits) == 1 else other
        target[d.month - 1] += float(r["amount"])
    return {"year": year, "units": {str(k): [round(x, 2) for x in v] for k, v in months.items()}, "other": [round(x, 2) for x in other],
            "total": round(sum(map(sum, months.values())) + sum(other), 2)}


@router.get("/api/properties/{pid}/units")
def list_units(pid: int, year: int = Query(None, ge=1990, le=2200)):
    year = year or date.today().year
    with db.connect() as c:
        p = _prop(c, pid)
        units = without_unseen(c, c.execute("SELECT * FROM units WHERE property_id = %s ORDER BY lower(name)", (pid,)).fetchall(), "lease_item_id")
        roll = rent_roll(c, p, year, units)
    today = date.today()
    for u in units:
        u["days_left"] = (u["lease_end"] - today).days if u["lease_end"] else None
        u["ending"] = u["days_left"] is not None and 0 <= u["days_left"] <= NOTICE_DAYS
    return {"units": units, "rent_roll": roll, "monthly_rent": round(sum(float(u["rent"] or 0) for u in units), 2)}


@router.post("/api/properties/{pid}/units")
def add_unit(pid: int, request: Request, body: dict = Body(...)):
    v = _clean(body, True)
    with db.connect() as c:
        _prop(c, pid)
        _lease(c, v)
        if c.execute("SELECT count(*) AS n FROM units WHERE property_id = %s", (pid,)).fetchone()["n"] >= 200:
            raise HTTPException(400, "That's the most units a property can have here (200)")
        cols = ", ".join(v)
        r = c.execute(f"INSERT INTO units (property_id, {cols}) VALUES (%s, {', '.join(['%s'] * len(v))}) RETURNING *", (pid, *v.values())).fetchone()
    activity.log("settings", f"Added {r['name']} to a property", request)
    return r


@router.put("/api/units/{uid}")
def edit_unit(uid: int, body: dict = Body(...)):
    v = _clean(body, False)
    if not v:
        raise HTTPException(400, "nothing to change")
    with db.connect() as c:
        if had := c.execute("SELECT lease_item_id FROM units WHERE id = %s", (uid,)).fetchone():
            _lease(c, v, had["lease_item_id"])
        r = c.execute(f"UPDATE units SET {', '.join(f'{k} = %s' for k in v)}, updated_at = now() WHERE id = %s RETURNING *",
                      (*v.values(), uid)).fetchone()
        if not r:
            raise HTTPException(404, "no such unit")
        return without_unseen(c, [r], "lease_item_id")[0]


@router.delete("/api/units/{uid}")
def delete_unit(uid: int):
    with db.connect() as c:
        c.execute("DELETE FROM units WHERE id = %s", (uid,))
    return {"ok": True}


LEASE_PROMPT = """Read this residential lease and return JSON only, with these keys:
- "unit": the unit, apartment or address being rented (short), or "".
- "tenant": the tenant names, comma separated, or "".
- "rent": the monthly rent as a number, or null.
- "deposit": the security deposit as a number, or null.
- "lease_start": the start date as YYYY-MM-DD, or null.
- "lease_end": the end date as YYYY-MM-DD, or null.
Only use values that appear in the text. Never guess.

Lease:
\"\"\"
{text}
\"\"\""""


def _from_ai(ai, text):
    raw = ai._post("/api/chat", {"model": config.OLLAMA_MODEL, "stream": False, "format": "json", **ai._chat_opts(),
                                 "options": {"temperature": 0, "num_ctx": 8192},
                                 "messages": [{"role": "user", "content": LEASE_PROMPT.format(text=text[:12000])}]}, timeout=300)
    try:
        d = json.loads(raw["message"]["content"])
    except (KeyError, ValueError, TypeError):
        return {}
    return {"name": str(d.get("unit") or "")[:80], "tenant": str(d.get("tenant") or "")[:300],
            "rent": reading.as_amount(d.get("rent")), "deposit": reading.as_amount(d.get("deposit")),
            "lease_start": reading.as_date(d.get("lease_start")), "lease_end": reading.as_date(d.get("lease_end"))}


@router.post("/api/properties/{pid}/units/find")
def find_leases(pid: int):
    """Suggested units from the leases in this property's folders. Saves nothing."""
    with db.connect() as c:
        p = _prop(c, pid)
        w, params = properties.where(p)
        docs = c.execute(f"""SELECT id, path, name, title, doc_type, amount, doc_date, expires, left(text_content, 12000) AS text
                             FROM items WHERE {w} ORDER BY coalesce(doc_date, mtime::date) DESC LIMIT 400""", params).fetchall()
        have = {r["lease_item_id"] for r in c.execute("SELECT lease_item_id FROM units WHERE property_id = %s", (pid,))}
    leases = [d for d in docs if LEASE.search(" ".join(str(d.get(k) or "") for k in ("doc_type", "title", "name"))) and d["id"] not in have][:20]
    out, used_ai = [], False
    for d in leases:
        s = {"name": "", "tenant": "", "rent": None, "deposit": None, "lease_start": d["doc_date"], "lease_end": d["expires"]}
        if (ai := reading.ai()) and d["text"]:
            try:
                got = _from_ai(ai, d["text"])
                s.update({k: v for k, v in got.items() if v})
                used_ai = True
            except reading.AIDown:
                pass
        if not s["name"]:
            m = re.search(r"\b(unit|apt\.?|apartment|suite|#)\s*([A-Za-z0-9-]{1,6})\b", f"{d['title'] or ''} {d['name']}", re.I)
            s["name"] = f"Unit {m.group(2).upper()}" if m else (d["title"] or d["name"])[:80]
        out.append({**s, "lease_item_id": d["id"], "document": d["title"] or d["name"], "path": d["path"]})
    return {"suggestions": out, "used_ai": used_ai, "leases_found": len(leases)}


def ending(conn, days=NOTICE_DAYS):
    """Leases ending in the next `days` days, for Coming up and alerts."""
    return conn.execute("""SELECT u.*, p.name AS property FROM units u JOIN properties p ON p.id = u.property_id
                           WHERE u.lease_end BETWEEN current_date - 30 AND current_date + %s ORDER BY u.lease_end""", (days,)).fetchall()


def coming_up(conn, days, past):
    """Leases ending, for Coming up."""
    return [{"id": None, "unit_id": u["id"], "property_id": u["property_id"], "title": f"{u['property']} · {u['name']}" + (f" ({u['tenant']})" if u["tenant"] else ""),
             "name": u["name"], "expires": u["lease_end"], "source": "lease", "what": "lease", "label": "Lease ends", "warn_days": NOTICE_DAYS,
             "path": "", "amount": u["rent"], "file_id": u["lease_item_id"], "link": f"#/properties/{u['property_id']}", "icon": "house"}
            for u in without_unseen(conn, ending(conn, days), "lease_item_id")]
