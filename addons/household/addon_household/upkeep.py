"""Upkeep: the jobs around the house that come round again, how often, when each was last done,
who did it and what it cost. Each one's next time shows in Coming up. A job can belong to
something in the inventory (the furnace, the water heater) and, with several houses (rentals), to
one of them.

Starting points are offered (furnace filter, smoke alarms, gutters...) but nothing is added until
you choose it."""
from datetime import date
from typing import Any

from fastapi import APIRouter, Body, HTTPException

from onenas import accounts, db
from onenas.addon_kit import day, money, number, text

router = APIRouter()
STARTERS = [("Replace the furnace / AC filter", 3), ("Test smoke and CO alarms", 6), ("Replace smoke alarm batteries", 12),
            ("Clean the gutters", 6), ("Service the furnace or heat pump", 12), ("Flush the water heater", 12),
            ("Clean the dryer vent", 12), ("Clean the fridge coils", 12), ("Check the roof", 12), ("Sweep the chimney", 12),
            ("Termite inspection", 12), ("Pump the septic tank", 36), ("Replace the water filter", 6), ("Test the sump pump", 12)]


def next_due(last: date | None, months: int) -> date | None:
    if not last:
        return None
    m = last.month - 1 + months
    y, m = last.year + m // 12, m % 12 + 1
    import calendar
    return date(y, m, min(last.day, calendar.monthrange(y, m)[1]))


def _places(c) -> list[str]:
    """Houses to choose from: the Rentals add-on's properties, if it's there."""
    if not c.execute("SELECT to_regclass('properties') AS t").fetchone()["t"]:
        return []
    return [r["name"] for r in c.execute("SELECT name FROM properties ORDER BY lower(name)")]


def _clean(c, body: dict, new: bool) -> dict[str, Any]:
    v: dict[str, Any] = {}
    if new or "name" in body:
        v["name"] = text(body.get("name"), 200)
        if not v["name"]:
            raise HTTPException(400, "What's the job?")
    if new or "every_months" in body:
        v["every_months"] = number(body.get("every_months") or 12, "how often", 1, 240)
    if "last_done" in body:
        v["last_done"] = day(body.get("last_done"), "last done")
    if "inventory_id" in body:
        iid = body.get("inventory_id")
        if iid and not c.execute("SELECT 1 FROM inventory WHERE id = %s", (int(iid),)).fetchone():
            raise HTTPException(400, "That isn't in the inventory")
        v["inventory_id"] = int(iid) if iid else None
    for k, n in (("place", 200), ("notes", 2000)):
        if k in body:
            v[k] = text(body.get(k), n)
    return v


def _tasks(c) -> list[dict[str, Any]]:
    rows = c.execute("""SELECT t.*, i.name AS item_name, count(l.id) AS times, sum(l.cost) AS spent
                        FROM home_tasks t LEFT JOIN inventory i ON i.id = t.inventory_id LEFT JOIN home_task_log l ON l.task_id = t.id
                        GROUP BY t.id, i.name ORDER BY t.id""").fetchall()
    today = date.today()
    for r in rows:
        r["next_due"] = next_due(r["last_done"], r["every_months"])
        r["overdue"] = bool(r["next_due"] and r["next_due"] < today)
        r["spent"] = float(r["spent"]) if r["spent"] is not None else None
    rows.sort(key=lambda r: (r["next_due"] is not None, r["next_due"] or date.max))
    return rows


@router.get("/api/upkeep")
def list_tasks():
    with db.connect() as c:
        tasks = _tasks(c)
        have = {t["name"].lower() for t in tasks}
        items = c.execute("SELECT id, name FROM inventory ORDER BY lower(name)").fetchall()
        return {"tasks": tasks, "starters": [{"name": n, "every_months": m} for n, m in STARTERS if n.lower() not in have],
                "items": items, "places": _places(c),
                "spent_year": float(c.execute("SELECT coalesce(sum(cost), 0) AS s FROM home_task_log WHERE done_on > current_date - 365").fetchone()["s"])}


@router.post("/api/upkeep")
def add_task(body: dict = Body(...)):
    with db.connect() as c:
        v = _clean(c, body, True)
        return c.execute(f"INSERT INTO home_tasks ({', '.join(v)}) VALUES ({', '.join(['%s'] * len(v))}) RETURNING *", tuple(v.values())).fetchone()


@router.put("/api/upkeep/{tid}")
def edit_task(tid: int, body: dict = Body(...)):
    with db.connect() as c:
        v = _clean(c, body, False)
        r = c.execute(f"UPDATE home_tasks SET {', '.join(f'{k} = %s' for k in v)} WHERE id = %s RETURNING *", (*v.values(), tid)).fetchone() if v else None
    if not r:
        raise HTTPException(404, "No such job")
    return r


@router.delete("/api/upkeep/{tid}")
def delete_task(tid: int):
    with db.connect() as c:
        c.execute("DELETE FROM home_tasks WHERE id = %s", (tid,))
    return {"ok": True}


@router.post("/api/upkeep/{tid}/done")
def done(tid: int, body: dict = Body(...)):
    """It was done (today, or the day given): adds it to the history and moves the next time on."""
    with db.connect() as c:
        if not c.execute("SELECT 1 FROM home_tasks WHERE id = %s", (tid,)).fetchone():
            raise HTTPException(404, "No such job")
        on = day(body.get("done_on"), "date") or date.today()
        item = body.get("item_id")
        if item and not accounts.seen(c, [int(item)]):
            raise HTTPException(404, "No such document")
        log = c.execute("""INSERT INTO home_task_log (task_id, done_on, who, cost, notes, item_id) VALUES (%s, %s, %s, %s, %s, %s) RETURNING *""",
                        (tid, on, text(body.get("who"), 200), money(body.get("cost"), "cost"), text(body.get("notes"), 2000), int(item) if item else None)).fetchone()
        c.execute("UPDATE home_tasks SET last_done = (SELECT max(done_on) FROM home_task_log WHERE task_id = %s) WHERE id = %s", (tid, tid))
    return log


@router.get("/api/upkeep/{tid}/log")
def history(tid: int):
    with db.connect() as c:
        rows = c.execute("""SELECT l.*, i.path, i.name AS file_name FROM home_task_log l LEFT JOIN items i ON i.id = l.item_id
                            WHERE l.task_id = %s ORDER BY l.done_on DESC, l.id DESC""", (tid,)).fetchall()
        # The invoice is there by its number. One this account may not see, somebody's private paper or a picture it
        # hides, isn't named to it: the entry stands without. (The number of one in the Trash stays: it gets it back.)
        seen = accounts.seen(c, [r["item_id"] for r in rows if r["item_id"]])
        for r in rows:
            if r["path"] and r["item_id"] not in seen:
                r.update(item_id=None, path=None, file_name=None)
        return rows


@router.delete("/api/upkeep-log/{lid}")
def delete_log(lid: int):
    with db.connect() as c:
        r = c.execute("DELETE FROM home_task_log WHERE id = %s RETURNING task_id", (lid,)).fetchone()
        if r:
            c.execute("UPDATE home_tasks SET last_done = (SELECT max(done_on) FROM home_task_log WHERE task_id = %s) WHERE id = %s",
                      (r["task_id"], r["task_id"]))
    return {"ok": True}


def coming_up(conn, days, past):
    out = []
    today = date.today()
    for t in _tasks(conn):
        due = t["next_due"]
        if due and (due - today).days <= days and (today - due).days <= max(past, 365):
            out.append({"id": None, "title": t["name"] + (f" ({t['place']})" if t["place"] else ""), "name": t["name"], "expires": due,
                        "source": "upkeep", "what": "upkeep", "label": "Due", "warn_days": 14, "path": "", "link": "#/upkeep", "icon": "house"})
    return out
