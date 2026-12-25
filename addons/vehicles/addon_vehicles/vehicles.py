"""Vehicles: each car, truck or motorcycle with its registration, insurance and inspection dates,
a service log (by hand, or from receipts OneNAS finds that mention the car), mileage, what was
spent by year, and reminders by miles or months ("Oil change every 5,000 miles or 6 months").

A reminder is due by whichever comes first. The last time it was done is the newest service in the
log whose description has the reminder's words in it; miles are estimated from the readings you
enter (the newest one, and how fast it has been going up)."""
from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request

from onenas import accounts, activity, db
from onenas.addon_kit import day, mentioning, money, number, text, without_unseen, words

router = APIRouter()
FIELDS = ("name", "year", "make", "model", "vin", "plate", "mileage", "mileage_on", "reg_expires", "insurance_expires",
          "inspection_expires", "keywords", "notes")
DATES = {"reg_expires": "Registration ends", "insurance_expires": "Insurance ends", "inspection_expires": "Inspection due"}
STARTER = [("Oil change", 5000, 6), ("Tire rotation", 7500, None), ("Brake check", 15000, 12)]


def _clean(body: dict, new: bool) -> dict[str, Any]:
    v: dict[str, Any] = {}
    for k in FIELDS:
        if k not in body and not (new and k == "name"):
            continue
        x = body.get(k)
        if k == "name":
            v[k] = text(x, 80) or " ".join(p for p in (str(body.get("year") or ""), text(body.get("make")), text(body.get("model"))) if p)
            if not v[k]:
                raise HTTPException(400, "Give it a name, or a make and model")
        elif k == "year":
            v[k] = number(x, "year", 1900, 2100)
        elif k == "mileage":
            v[k] = number(x, "mileage", 0, 5_000_000)
        elif k in ("mileage_on", *DATES):
            v[k] = day(x, k.replace("_", " "))
        elif k == "keywords":
            v[k] = words(x)
        elif k == "vin":
            v[k] = text(x, 17).upper()
        else:
            v[k] = text(x, 2000 if k == "notes" else 80)
    if "mileage" in v and v["mileage"] is not None and not v.get("mileage_on"):
        v["mileage_on"] = date.today()
    return v


def _get(c, vid: int) -> dict[str, Any]:
    v = c.execute("SELECT * FROM vehicles WHERE id = %s", (vid,)).fetchone()
    if not v:
        raise HTTPException(404, "No such vehicle")
    return v


def terms(v: dict) -> list[str]:
    t = [*v["keywords"], v["vin"], v["plate"]]
    if v["make"] and v["model"]:
        t.append(f"{v['make']} {v['model']}")
    return [x for x in t if x and len(x) >= 3]


def miles_per_day(c, v) -> float | None:
    """How fast the miles go up, from the first and newest readings (vehicle and service log)."""
    pts = [(r["done_on"], r["mileage"]) for r in c.execute(
        "SELECT done_on, mileage FROM vehicle_service WHERE vehicle_id = %s AND mileage IS NOT NULL", (v["id"],))]
    if v["mileage"] is not None and v["mileage_on"]:
        pts.append((v["mileage_on"], v["mileage"]))
    pts.sort()
    if len(pts) < 2 or (pts[-1][0] - pts[0][0]).days < 30 or pts[-1][1] <= pts[0][1]:
        return None
    return (pts[-1][1] - pts[0][1]) / (pts[-1][0] - pts[0][0]).days


def now_miles(c, v) -> int | None:
    """Today's miles: the newest reading, plus the usual pace since."""
    best = c.execute("""SELECT done_on, mileage FROM vehicle_service WHERE vehicle_id = %s AND mileage IS NOT NULL
                        ORDER BY done_on DESC LIMIT 1""", (v["id"],)).fetchone()
    reads = [(r["done_on"], r["mileage"]) for r in [best] if r]
    if v["mileage"] is not None and v["mileage_on"]:
        reads.append((v["mileage_on"], v["mileage"]))
    if not reads:
        return None
    on, m = max(reads)
    pace = miles_per_day(c, v)
    return int(m + (pace or 0) * max(0, (date.today() - on).days))


def reminders(c, v) -> list[dict[str, Any]]:
    out = []
    miles, pace = now_miles(c, v), miles_per_day(c, v)
    for r in c.execute("SELECT * FROM vehicle_reminders WHERE vehicle_id = %s ORDER BY id", (v["id"],)).fetchall():
        last = c.execute("""SELECT done_on, mileage FROM vehicle_service WHERE vehicle_id = %s AND what ILIKE %s
                            ORDER BY done_on DESC LIMIT 1""", (v["id"], f"%{r['what']}%")).fetchone()
        due_on, due_miles = None, None
        if last and r["every_months"]:
            m = last["done_on"].month - 1 + r["every_months"]
            due_on = date(last["done_on"].year + m // 12, m % 12 + 1, min(last["done_on"].day, 28))
        if last and last["mileage"] is not None and r["every_miles"]:
            due_miles = last["mileage"] + r["every_miles"]
            if pace and miles is not None:
                by_miles = date.today() + timedelta(days=max(0, int((due_miles - miles) / pace)))
                due_on = min(due_on, by_miles) if due_on else by_miles
        out.append({**r, "last_on": last["done_on"] if last else None, "last_miles": last["mileage"] if last else None,
                    "due_on": due_on, "due_miles": due_miles, "miles_left": (due_miles - miles) if due_miles is not None and miles is not None else None,
                    "overdue": bool((due_on and due_on < date.today()) or (due_miles is not None and miles is not None and miles >= due_miles))})
    return out


def _summary(c, v) -> dict[str, Any]:
    rem = reminders(c, v)
    nxt = min((r for r in rem if r["due_on"]), key=lambda r: r["due_on"], default=None)
    spent = c.execute("SELECT coalesce(sum(cost), 0)::float AS s FROM vehicle_service WHERE vehicle_id = %s AND extract(year FROM done_on) = %s",
                      (v["id"], date.today().year)).fetchone()["s"]
    return {**v, "miles_now": now_miles(c, v), "next": {"what": nxt["what"], "due_on": nxt["due_on"]} if nxt else None,
            "overdue": sum(1 for r in rem if r["overdue"]), "spent_this_year": spent}


@router.get("/api/vehicles")
def list_vehicles():
    with db.connect() as c:
        return [_summary(c, v) for v in c.execute("SELECT * FROM vehicles ORDER BY lower(name)").fetchall()]


@router.post("/api/vehicles")
def add_vehicle(request: Request, body: dict = Body(...)):
    v = _clean(body, True)
    with db.connect() as c:
        row = c.execute(f"INSERT INTO vehicles ({', '.join(v)}) VALUES ({', '.join(['%s'] * len(v))}) RETURNING *", tuple(v.values())).fetchone()
        if body.get("starter", True):
            for what, mi, mo in STARTER:
                c.execute("INSERT INTO vehicle_reminders (vehicle_id, what, every_miles, every_months) VALUES (%s, %s, %s, %s)", (row["id"], what, mi, mo))
    activity.log("settings", f"Added the vehicle {row['name']}", request)
    return row


@router.put("/api/vehicles/{vid}")
def edit_vehicle(vid: int, body: dict = Body(...)):
    v = _clean(body, False)
    if not v:
        raise HTTPException(400, "nothing to change")
    with db.connect() as c:
        _get(c, vid)
        return c.execute(f"UPDATE vehicles SET {', '.join(f'{k} = %s' for k in v)} WHERE id = %s RETURNING *", (*v.values(), vid)).fetchone()


@router.delete("/api/vehicles/{vid}")
def delete_vehicle(vid: int, request: Request):
    with db.connect() as c:
        v = _get(c, vid)
        c.execute("DELETE FROM vehicles WHERE id = %s", (vid,))
    activity.log("settings", f"Deleted the vehicle {v['name']}", request)
    return {"ok": True}


@router.get("/api/vehicles/{vid}")
def vehicle_page(vid: int):
    with db.connect() as c:
        v = _get(c, vid)
        log = c.execute("""SELECT s.*, i.path AS receipt_path FROM vehicle_service s LEFT JOIN items i ON i.id = s.item_id
                           WHERE s.vehicle_id = %s ORDER BY s.done_on DESC, s.id DESC""", (vid,)).fetchall()
        # The receipt is there by its number. One this account may not see, somebody's private paper or a picture it
        # hides, isn't named to it: the entry stands without. (The number of one in the Trash stays: it gets it back.)
        seen = accounts.seen(c, [s["item_id"] for s in log if s["item_id"]])
        for s in log:
            if s["receipt_path"] and s["item_id"] not in seen:
                s.update(item_id=None, receipt_path=None)
        by_year = c.execute("""SELECT extract(year FROM done_on)::int AS year, coalesce(sum(cost), 0)::float AS total, count(*) AS n
                               FROM vehicle_service WHERE vehicle_id = %s GROUP BY 1 ORDER BY 1 DESC""", (vid,)).fetchall()
        docs = mentioning(c, terms(v), limit=100)
        return {"vehicle": _summary(c, v), "service": log, "reminders": reminders(c, v), "by_year": by_year, "documents": docs,
                "pace": miles_per_day(c, v)}


def _service(body: dict, new: bool) -> dict[str, Any]:
    s: dict[str, Any] = {}
    if new or "done_on" in body:
        s["done_on"] = day(body.get("done_on"), "the date") or date.today()
    if new or "what" in body:
        s["what"] = text(body.get("what"), 200)
        if not s["what"]:
            raise HTTPException(400, "Say what was done")
    for k, f in (("mileage", lambda x: number(x, "mileage", 0, 5_000_000)), ("cost", lambda x: money(x, "cost")),
                 ("shop", lambda x: text(x, 120)), ("notes", lambda x: text(x, 2000)), ("item_id", lambda x: number(x, "receipt", 1, 1e15))):
        if k in body:
            s[k] = f(body.get(k))
    return s


def _receipt(c, s: dict, had: int | None = None) -> None:
    """A receipt is named by somebody who may see it: by its number alone, the vehicle's page told where any file on
    the NAS is and what it's called. The one an entry has already stays, whoever changes the entry."""
    if s.get("item_id") and s["item_id"] != had and not accounts.seen(c, [s["item_id"]]):
        raise HTTPException(404, "No such receipt")


@router.post("/api/vehicles/{vid}/service")
def add_service(vid: int, body: dict = Body(...)):
    s = _service(body, True)
    with db.connect() as c:
        _get(c, vid)
        _receipt(c, s)
        return c.execute(f"INSERT INTO vehicle_service (vehicle_id, {', '.join(s)}) VALUES (%s, {', '.join(['%s'] * len(s))}) RETURNING *",
                         (vid, *s.values())).fetchone()


@router.put("/api/vehicle-service/{sid}")
def edit_service(sid: int, body: dict = Body(...)):
    s = _service(body, False)
    with db.connect() as c:
        had = c.execute("SELECT item_id FROM vehicle_service WHERE id = %s", (sid,)).fetchone()
        if had:
            _receipt(c, s, had["item_id"])
        r = c.execute(f"UPDATE vehicle_service SET {', '.join(f'{k} = %s' for k in s)} WHERE id = %s RETURNING *", (*s.values(), sid)).fetchone() if s else None
        if not r:
            raise HTTPException(404, "No such service")
        return without_unseen(c, [r])[0]


@router.delete("/api/vehicle-service/{sid}")
def delete_service(sid: int):
    with db.connect() as c:
        c.execute("DELETE FROM vehicle_service WHERE id = %s", (sid,))
    return {"ok": True}


@router.post("/api/vehicles/{vid}/reminders")
def add_reminder(vid: int, body: dict = Body(...)):
    what = text(body.get("what"), 80)
    mi, mo = number(body.get("every_miles"), "miles", 100, 1_000_000), number(body.get("every_months"), "months", 1, 240)
    if not what or not (mi or mo):
        raise HTTPException(400, "Say what, and every how many miles or months")
    with db.connect() as c:
        _get(c, vid)
        return c.execute("INSERT INTO vehicle_reminders (vehicle_id, what, every_miles, every_months) VALUES (%s, %s, %s, %s) RETURNING *",
                         (vid, what, mi, mo)).fetchone()


@router.delete("/api/vehicle-reminders/{rid}")
def delete_reminder(rid: int):
    with db.connect() as c:
        c.execute("DELETE FROM vehicle_reminders WHERE id = %s", (rid,))
    return {"ok": True}


@router.get("/api/vehicles/{vid}/find")
def find_receipts(vid: int):
    """Receipts and invoices that mention this vehicle and aren't in its log yet, filled in from what
    OneNAS read off them."""
    with db.connect() as c:
        v = _get(c, vid)
        used = {r["item_id"] for r in c.execute("SELECT item_id FROM vehicle_service WHERE item_id IS NOT NULL")}
        docs = mentioning(c, terms(v), limit=200, extra=" AND amount IS NOT NULL")
    out = []
    for d in docs:
        if d["id"] in used or (d["doc_type"] or "") not in ("receipt", "invoice", "bill", "vehicle", ""):
            continue
        out.append({"item_id": d["id"], "done_on": d["doc_date"] or d["mtime"].date(), "what": d["title"] or d["name"],
                    "cost": float(d["amount"]), "shop": d["correspondent"] or "", "path": d["path"]})
    return out[:50]


def coming_up(conn, days, past):
    """Registration, insurance and inspection dates, and reminders due by date."""
    out = []
    for v in conn.execute("SELECT * FROM vehicles").fetchall():
        for k, label in DATES.items():
            d = v[k]
            if d and -past <= (d - date.today()).days <= days:
                out.append({"id": None, "title": f"{v['name']}: {label.lower()}", "name": v["name"], "expires": d,
                            "source": "vehicle", "what": k, "label": label, "warn_days": 30, "path": "", "link": f"#/vehicles/{v['id']}", "icon": "car"})
        for r in reminders(conn, v):
            if r["due_on"] and -past <= (r["due_on"] - date.today()).days <= days:
                out.append({"id": None, "title": f"{v['name']}: {r['what']}", "name": v["name"], "expires": r["due_on"],
                            "source": "vehicle", "what": "service", "label": "Service due", "warn_days": 14, "path": "",
                            "link": f"#/vehicles/{v['id']}", "icon": "car"})
    return out
