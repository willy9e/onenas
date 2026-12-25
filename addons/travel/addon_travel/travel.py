"""Travel: each trip's bookings in one place, and whether everyone's passport is good for it.

Bookings are found among what's already on the NAS: documents and saved emails that look like a
booking (a confirmation, itinerary, ticket, boarding pass, reservation) and either mention the
destination or are dated around the trip. Nothing is moved.

The passport check, for a trip abroad: many countries want a passport valid for six months after
you leave, so each traveler's passport should end at least 6 months after the trip's last day. The
end date comes from Family & pets (a passport in the person's IDs) if that add-on is here, otherwise
from a passport document on the NAS that mentions the traveler. Coming up shows each trip's start,
and a passport that isn't good enough as soon as the trip is added."""
import re
from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Body, HTTPException

from onenas import accounts, db
from onenas.addon_kit import day, mentioning, text, words

router = APIRouter()
KINDS = [("flight", "Flights", r"flight|airline|boarding pass|e-?ticket|itinerary receipt|\b(delta|united|american airlines|southwest|jetblue|lufthansa|british airways|air france|klm|ryanair|easyjet|emirates)\b"),
         ("stay", "Stays", r"hotel|airbnb|vrbo|booking\.com|reservation|check-?in|resort|inn\b|hostel|lodging"),
         ("car", "Cars", r"car rental|rental car|hertz|avis|enterprise|budget|sixt|national car|alamo|turo"),
         ("train", "Trains and buses", r"train|rail|amtrak|eurostar|greyhound|flixbus|bus ticket"),
         ("activity", "Tickets and tours", r"tour|ticket|admission|museum|excursion|cruise|viator|getyourguide"),
         ("insurance", "Travel insurance", r"travel insurance|trip insurance|allianz travel|travel guard"),
         ("other", "Other", r".")]
LABEL = {k: lbl for k, lbl, _ in KINDS}
BOOKING = r"(confirm|itinerar|booking|reservation|e-?ticket|boarding pass|receipt|your trip|check-?in|flight|hotel|car rental)"
PASSPORT_MONTHS = 6


def kind_of(doc: dict) -> str:
    hay = " ".join(str(doc.get(k) or "") for k in ("title", "name", "doc_type", "correspondent")).lower()
    for k, _, rx in KINDS:
        if re.search(rx, hay):
            return k
    return "other"


def _has(c, table: str) -> bool:
    return bool(c.execute("SELECT to_regclass(%s) AS t", (table,)).fetchone()["t"])


def _trip(c, tid: int) -> dict[str, Any]:
    t = c.execute("SELECT * FROM travel_trips WHERE id = %s", (tid,)).fetchone()
    if not t:
        raise HTTPException(404, "No such trip")
    return t


def _clean(body: dict, new: bool) -> dict[str, Any]:
    v: dict[str, Any] = {}
    if new or "name" in body:
        v["name"] = text(body.get("name") or body.get("destination"), 120)
        if not v["name"]:
            raise HTTPException(400, "Where to?")
    for k, n in (("destination", 200), ("notes", 4000)):
        if k in body:
            v[k] = text(body.get(k), n)
    for k in ("starts", "ends"):
        if k in body:
            v[k] = day(body.get(k), k)
    if "travelers" in body:
        v["travelers"] = words(body.get("travelers"), 20)
    if "abroad" in body:
        v["abroad"] = bool(body.get("abroad"))
    if v.get("starts") and v.get("ends") and v["ends"] < v["starts"]:
        raise HTTPException(400, "The trip ends before it starts")
    return v


def passports(c, trip: dict[str, Any]) -> list[dict[str, Any]]:
    """For each traveler: their passport's end date, where it came from, and whether it's good enough."""
    if not trip["abroad"]:
        return []
    need = None
    if trip["ends"] or trip["starts"]:
        last = trip["ends"] or trip["starts"]
        m = last.month - 1 + PASSPORT_MONTHS
        import calendar
        y, m = last.year + m // 12, m % 12 + 1
        need = date(y, m, min(last.day, calendar.monthrange(y, m)[1]))
    fam = _has(c, "family_records")
    out = []
    for name in trip["travelers"]:
        ends, source, link = None, None, None
        if fam:
            r = c.execute("""SELECT r.expires, p.id FROM family_records r JOIN family_people p ON p.id = r.person_id
                             WHERE r.title ~* 'passport' AND r.expires IS NOT NULL
                             AND (lower(p.name) = lower(%s) OR lower(%s) = ANY(SELECT lower(k) FROM unnest(p.keywords) k)
                                  OR split_part(lower(p.name), ' ', 1) = lower(%s))
                             ORDER BY r.expires DESC LIMIT 1""", (name, name, name)).fetchone()
            if r:
                ends, source, link = r["expires"], "Family & pets", f"#/family/{r['id']}"
        if ends is None:
            docs = [d for d in mentioning(c, [name], limit=50) if re.search(r"passport", f"{d['title'] or ''} {d['name']} {d['doc_type'] or ''}", re.I) and d["expires"]]
            if docs:
                best = max(docs, key=lambda d: d["expires"])
                ends, source, link = best["expires"], best["title"] or best["name"], None
        state = "unknown" if ends is None else "expired" if ends < date.today() else "short" if need and ends < need else "ok"
        out.append({"traveler": name, "expires": ends, "source": source, "link": link, "state": state, "needed_until": need})
    return out


def _seen() -> tuple[str, list[Any]]:
    """SQL (over travel_bookings b) for the bookings there are for this account: not one of a document that is in
    somebody else's private folder."""
    sc, sp = accounts.scope_sql("i.path")
    return (f" AND NOT EXISTS (SELECT 1 FROM items i WHERE i.id = b.item_id AND NOT (true{sc}))", sp) if sc else ("", [])


@router.get("/api/trips")
def trips():
    sc, sp = _seen()
    with db.connect() as c:
        rows = c.execute(f"""SELECT t.*, count(b.id) AS bookings FROM travel_trips t LEFT JOIN travel_bookings b ON b.trip_id = t.id{sc}
                             GROUP BY t.id ORDER BY (t.ends IS NOT NULL AND t.ends < current_date), t.starts NULLS LAST, t.id""", sp).fetchall()
        for t in rows:
            t["passport_problems"] = sum(1 for p in passports(c, t) if p["state"] in ("expired", "short"))
            t["past"] = bool(t["ends"] and t["ends"] < date.today())
        return rows


@router.post("/api/trips")
def add_trip(body: dict = Body(...)):
    v = _clean(body, True)
    with db.connect() as c:
        return c.execute(f"INSERT INTO travel_trips ({', '.join(v)}) VALUES ({', '.join(['%s'] * len(v))}) RETURNING *", tuple(v.values())).fetchone()


@router.put("/api/trips/{tid}")
def edit_trip(tid: int, body: dict = Body(...)):
    v = _clean(body, False)
    with db.connect() as c:
        t = _trip(c, tid)
        if not v:
            return t
        merged = {**t, **v}
        if merged["starts"] and merged["ends"] and merged["ends"] < merged["starts"]:
            raise HTTPException(400, "The trip ends before it starts")
        return c.execute(f"UPDATE travel_trips SET {', '.join(f'{k} = %s' for k in v)} WHERE id = %s RETURNING *", (*v.values(), tid)).fetchone()


@router.delete("/api/trips/{tid}")
def delete_trip(tid: int):
    with db.connect() as c:
        c.execute("DELETE FROM travel_trips WHERE id = %s", (tid,))
    return {"ok": True}


@router.get("/api/trips/{tid}")
def trip_page(tid: int):
    sc, sp = _seen()
    with db.connect() as c:
        t = _trip(c, tid)
        rows = c.execute(f"""SELECT b.*, d.path, d.name AS file_name FROM travel_bookings b LEFT JOIN items d ON d.id = b.item_id
                             WHERE b.trip_id = %s{sc} ORDER BY b.on_date NULLS LAST, b.id""", (tid, *sp)).fetchall()
        groups = [{"kind": k, "label": lbl, "bookings": [r for r in rows if r["kind"] == k]} for k, lbl, _ in KINDS]
        return {"trip": t, "groups": [g for g in groups if g["bookings"]], "kinds": [{"kind": k, "label": lbl} for k, lbl, _ in KINDS],
                "passports": passports(c, t), "family": _has(c, "family_people")}


@router.get("/api/trips/{tid}/find")
def find(tid: int):
    """Booking documents and emails that mention the destination or are dated around the trip."""
    with db.connect() as c:
        t = _trip(c, tid)
        have = {r["item_id"] for r in c.execute("SELECT item_id FROM travel_bookings WHERE trip_id = %s AND item_id IS NOT NULL", (tid,))}
        places = [p.strip() for p in re.split(r"[,;/]| and ", t["destination"] or t["name"]) if len(p.strip()) >= 3]
        seen: dict[int, dict[str, Any]] = {}
        for d in mentioning(c, places, limit=150):
            seen[d["id"]] = d
        if t["starts"]:
            lo, hi = t["starts"] - timedelta(days=120), (t["ends"] or t["starts"]) + timedelta(days=3)
            sc, sp = accounts.scope_sql()
            from onenas.addon_kit import DOC_COLS
            for d in c.execute(f"""SELECT {DOC_COLS} FROM items WHERE (coalesce(title, '') || ' ' || name || ' ' || coalesce(doc_type, '')) ~* %s
                                   AND coalesce(doc_date, mtime::date) BETWEEN %s AND %s AND path NOT LIKE '\\_to\\_delete/%%'{sc}
                                   ORDER BY coalesce(doc_date, mtime::date) LIMIT 150""", (BOOKING, lo, hi, *sp)):
                seen.setdefault(d["id"], d)
        out = []
        for d in seen.values():
            if d["id"] in have:
                continue
            hay = f"{d['title'] or ''} {d['name']} {d['doc_type'] or ''}"
            if not re.search(BOOKING, hay, re.I) and not re.search(r"\.(eml|msg)$", d["name"], re.I):
                continue
            out.append({"item_id": d["id"], "title": d["title"] or d["name"], "path": d["path"], "kind": kind_of(d), "on_date": d["doc_date"]})
        out.sort(key=lambda x: (x["on_date"] is None, x["on_date"] or date.max))
        return out[:80]


@router.post("/api/trips/{tid}/bookings")
def add_booking(tid: int, body: dict = Body(...)):
    kind = str(body.get("kind") or "other")
    if kind not in LABEL:
        raise HTTPException(400, "unknown kind")
    with db.connect() as c:
        _trip(c, tid)
        doc = None
        if body.get("item_id"):
            doc = c.execute("SELECT id, path, title, name, doc_date FROM items WHERE id = %s", (int(body["item_id"]),)).fetchone()
            if not doc:
                raise HTTPException(404, "No such document")
            accounts.check_path(doc["path"])
        title = text(body.get("title"), 200) or (doc and (doc["title"] or doc["name"])) or ""
        if not title:
            raise HTTPException(400, "A title, or a document")
        on = day(body.get("on_date"), "date") if "on_date" in body else (doc["doc_date"] if doc else None)
        return c.execute("""INSERT INTO travel_bookings (trip_id, kind, title, on_date, confirmation, item_id, notes) VALUES (%s, %s, %s, %s, %s, %s, %s)
                            ON CONFLICT (trip_id, item_id) DO UPDATE SET kind = EXCLUDED.kind RETURNING *""",
                         (tid, kind, title, on, text(body.get("confirmation"), 60), doc["id"] if doc else None, text(body.get("notes"), 2000))).fetchone()


@router.put("/api/trip-bookings/{bid}")
def edit_booking(bid: int, body: dict = Body(...)):
    v: dict[str, Any] = {}
    if "kind" in body:
        if body["kind"] not in LABEL:
            raise HTTPException(400, "unknown kind")
        v["kind"] = body["kind"]
    if "on_date" in body:
        v["on_date"] = day(body.get("on_date"), "date")
    for k, n in (("title", 200), ("confirmation", 60), ("notes", 2000)):
        if k in body:
            v[k] = text(body.get(k), n)
    sc, sp = _seen()
    with db.connect() as c:
        r = c.execute(f"UPDATE travel_bookings b SET {', '.join(f'{k} = %s' for k in v)} WHERE id = %s{sc} RETURNING *", (*v.values(), bid, *sp)).fetchone() if v else None
    if not r:
        raise HTTPException(404, "No such booking")
    return r


@router.delete("/api/trip-bookings/{bid}")
def delete_booking(bid: int):
    sc, sp = _seen()
    with db.connect() as c:
        c.execute(f"DELETE FROM travel_bookings b WHERE id = %s{sc}", (bid, *sp))
    return {"ok": True}


def coming_up(conn, days, past):
    """Trips starting, and a passport that won't do for one."""
    out = []
    for t in conn.execute("""SELECT * FROM travel_trips WHERE starts BETWEEN current_date - %s::int AND current_date + %s::int""", (past, days)):
        out.append({"id": None, "title": f"Trip: {t['name']}", "name": t["name"], "expires": t["starts"], "source": "travel", "what": "trip",
                    "label": "Leaves", "warn_days": 14, "path": "", "link": f"#/trips/{t['id']}", "icon": "plane"})
    for t in conn.execute("SELECT * FROM travel_trips WHERE abroad AND coalesce(ends, starts) >= current_date"):
        for p in passports(conn, t):
            if p["state"] in ("expired", "short") and t["starts"]:
                out.append({"id": None, "title": f"{p['traveler']}'s passport for {t['name']}", "name": p["traveler"],
                            "expires": min(t["starts"], max(date.today(), t["starts"] - timedelta(days=60))), "source": "travel",
                            "what": "passport", "label": "Expired" if p["state"] == "expired" else "Renew before the trip",
                            "warn_days": 120, "path": "", "link": f"#/trips/{t['id']}", "icon": "plane"})
    return out
