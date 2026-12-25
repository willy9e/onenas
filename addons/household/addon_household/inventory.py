"""Home inventory: what you own that you'd claim on insurance (the car, electronics, appliances,
tools, jewelry), each with its receipt, photos, manual and serial number. Warranty end dates join
Coming up. The claim export is a zip of a spreadsheet and every linked file, ready to send an
insurer after a theft, fire or flood.

"Add from this receipt" on a document fills in the name, price, date and seller from what OneNAS
already read off it."""
import csv
import io
import os
import re
import tempfile
import zipfile
from datetime import date
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import FileResponse, Response
from starlette.background import BackgroundTask

from onenas import accounts, activity, config, db, sensitive

router = APIRouter()
TEXT = ("name", "category", "room", "brand", "model", "serial", "notes")
CATEGORIES = ["Electronics", "Appliances", "Furniture", "Jewelry & watches", "Tools", "Vehicles", "Sports & outdoors",
              "Art & collectibles", "Clothing", "Kitchen", "Other"]
MAX_ITEMS = 5000



def _remove(path):
    """Delete a temporary file once it has been sent."""
    if os.path.exists(path):
        os.unlink(path)

def _clean(body, new):
    out: dict[str, Any] = {}
    for k in TEXT:
        if k in body or (new and k == "name"):
            v = str(body.get(k) or "").strip()[:2000 if k == "notes" else 200]
            if k == "name" and not v:
                raise HTTPException(400, "Give it a name")
            out[k] = v
    for k in ("purchased", "warranty_until"):
        if k in body:
            try:
                out[k] = date.fromisoformat(str(body[k])) if body[k] else None
            except ValueError:
                raise HTTPException(400, f"{k.replace('_', ' ')} isn't a date")
    if "price" in body:
        try:
            out["price"] = round(float(str(body["price"]).replace("$", "").replace(",", "")), 2) if body["price"] not in (None, "") else None
        except ValueError:
            raise HTTPException(400, "price isn't a number")
    if "files" in body:
        f = body["files"]
        if not isinstance(f, list) or len(f) > 50 or not all(isinstance(i, int) for i in f):
            raise HTTPException(400, "files: up to 50 file ids")
        out["files"] = list(dict.fromkeys(f))
    return out


def _with_files(c, rows):
    """Each thing with its files, those this account may see. A file is there by its number alone: one in somebody's
    private folder, or a picture this account hides, was in the list by its folder and name all the same, and in the
    claim pack as itself. The owner has every one. How many are kept back is said: a thing whose receipt this account
    isn't shown counted as one without a receipt, and the claim pack went without it and said nothing. One that isn't on
    the NAS any more is no receipt."""
    ids = sorted({i for r in rows for i in (r["files"] or [])})
    found = {r["id"]: r for r in accounts.visible(c.execute(
        f"SELECT id, path, name, title, ext, kind, sensitive FROM items WHERE id = ANY(%s){sensitive.sql()}", (ids,)).fetchall())} if ids else {}
    there = {r["id"] for r in c.execute("SELECT id FROM items WHERE id = ANY(%s)", (ids,)).fetchall()} if len(found) < len(ids) else set(found)
    for r in rows:
        r["file_rows"] = [found[i] for i in (r["files"] or []) if i in found]
        r["hidden_files"] = sum(1 for i in (r["files"] or []) if i in there and i not in found)
    return rows


def _may_link(c, files, had=()):
    """A file is linked by somebody who may see it. The ones a thing has already stay, whoever saves it: the page
    sends them back as it got them."""
    new = [i for i in files if i not in had]
    if len(accounts.seen(c, new)) < len(new):
        raise HTTPException(404, "no such file")


@router.get("/api/inventory")
def list_items():
    with db.connect() as c:
        rows = _with_files(c, c.execute("SELECT * FROM inventory ORDER BY lower(category), lower(name)").fetchall())
    total = sum(float(r["price"] or 0) for r in rows)
    return {"items": rows, "total": round(total, 2), "categories": CATEGORIES,
            "missing_receipts": sum(1 for r in rows if not r["file_rows"] and not r["hidden_files"])}


@router.post("/api/inventory")
def add(request: Request, body: dict = Body(...)):
    v = _clean(body, True)
    with db.connect() as c:
        if c.execute("SELECT count(*) AS n FROM inventory").fetchone()["n"] >= MAX_ITEMS:
            raise HTTPException(400, f"That's the most the inventory keeps ({MAX_ITEMS})")
        _may_link(c, v.get("files") or [])
        r = c.execute(f"INSERT INTO inventory ({', '.join(v)}) VALUES ({', '.join(['%s'] * len(v))}) RETURNING *", tuple(v.values())).fetchone()
    activity.log("settings", f"Added {r['name']} to the home inventory", request)
    return r


@router.put("/api/inventory/{iid}")
def edit(iid: int, body: dict = Body(...)):
    v = _clean(body, False)
    if not v:
        raise HTTPException(400, "nothing to change")
    with db.connect() as c:
        had = c.execute("SELECT files FROM inventory WHERE id = %s", (iid,)).fetchone()
        if had:
            _may_link(c, v.get("files") or [], had["files"] or ())
        r = c.execute(f"UPDATE inventory SET {', '.join(f'{k} = %s' for k in v)}, updated_at = now() WHERE id = %s RETURNING *",
                      (*v.values(), iid)).fetchone()
    if not r:
        raise HTTPException(404, "not in the inventory")
    return r


@router.delete("/api/inventory/{iid}")
def remove(iid: int):
    with db.connect() as c:
        c.execute("DELETE FROM inventory WHERE id = %s", (iid,))
    return {"ok": True}


@router.get("/api/inventory/from/{item_id}")
def from_receipt(item_id: int):
    """A filled-in inventory entry from a receipt or invoice (not saved)."""
    with db.connect() as c:
        # of a file this account may see, as it has it open: any number was read out, somebody's private paper too
        r = c.execute("SELECT id, name, title, correspondent, amount, doc_date, expires, text_content FROM items WHERE id = ANY(%s)",
                      (accounts.seen(c, [item_id]),)).fetchone()
    if not r:
        raise HTTPException(404, "no such file")
    title = r["title"] or os.path.splitext(r["name"])[0]
    name = re.sub(r"^(receipt|invoice|order|purchase)( for| -|:)?\s*", "", title, flags=re.I).strip() or title
    text = r["text_content"] or ""
    serial = re.search(r"(?:serial(?: number| no\.?)?|s/n)[:#\s]+([A-Z0-9-]{5,30})", text, re.I)
    model = re.search(r"(?:model(?: number| no\.?)?)[:#\s]+([A-Z0-9-]{3,30})", text, re.I)
    from onenas import expiry
    warranty = r["expires"] if r["expires"] and expiry.kind_of({"title": title, "name": r["name"]})[0] == "warranty" else None
    return {"name": name[:200], "brand": (r["correspondent"] or "")[:200], "price": r["amount"], "purchased": r["doc_date"],
            "serial": serial.group(1) if serial else "", "model": model.group(1) if model else "", "warranty_until": warranty, "files": [r["id"]]}


def _csv(rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Item", "Category", "Room", "Brand", "Model", "Serial number", "Purchased", "Price", "Warranty until", "Notes", "Files"])
    for r in rows:
        w.writerow([r["name"], r["category"], r["room"], r["brand"], r["model"], r["serial"], r["purchased"] or "",
                    f"{float(r['price']):.2f}" if r["price"] is not None else "", r["warranty_until"] or "", r["notes"],
                    "; ".join([f["name"] for f in r["file_rows"]]
                              + ([f"({r['hidden_files']} more not included: hidden from the account that made this list)"] if r["hidden_files"] else []))])
    w.writerow([])
    w.writerow(["Total", "", "", "", "", "", "", f"{sum(float(r['price'] or 0) for r in rows):.2f}"])
    return "\ufeff" + buf.getvalue()


@router.get("/api/inventory/export.csv")
def export_csv():
    with db.connect() as c:
        rows = _with_files(c, c.execute("SELECT * FROM inventory ORDER BY lower(category), lower(name)").fetchall())
    return Response(_csv(rows), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="Home inventory {date.today()}.csv"'})


@router.get("/api/inventory/claim.zip")
def claim_zip():
    """The spreadsheet plus every receipt, photo and manual, one folder per item."""
    with db.connect() as c:
        rows = _with_files(c, c.execute("SELECT * FROM inventory ORDER BY lower(category), lower(name)").fetchall())
    root = os.path.realpath(config.DATA_ROOT)
    cache = os.path.join(os.environ.get("CACHE_DIR", "/cache"), "inventory")
    os.makedirs(cache, exist_ok=True)
    fd, tmp = tempfile.mkstemp(suffix=".zip", dir=cache)
    os.close(fd)
    safe = lambda s: re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "-", str(s)).strip(" .")[:100] or "item"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("Home inventory.csv", _csv(rows))
        for r in rows:
            for f in r["file_rows"]:
                full = os.path.realpath(os.path.join(root, f["path"]))
                if full.startswith(root + os.sep) and os.path.isfile(full):
                    z.write(full, f"{safe(r['name'])} ({r['id']})/{safe(f['name'])}")
    return FileResponse(tmp, media_type="application/zip", filename=f"Home inventory {date.today()}.zip",
                        background=BackgroundTask(_remove, tmp))


def coming_up(conn, days, past):
    """Warranties ending, for Coming up."""
    out = []
    for r in conn.execute("""SELECT id, name, brand, model, warranty_until, files FROM inventory
                             WHERE warranty_until BETWEEN current_date - %s::int AND current_date + %s::int""", (past, days)):
        out.append({"id": None, "inventory_id": r["id"], "title": f"{r['name']}" + (f" ({r['brand']} {r['model']})".replace(" )", ")") if r["brand"] or r["model"] else ""),
                    "name": r["name"], "expires": r["warranty_until"], "source": "inventory", "what": "warranty", "label": "Warranty ends",
                    "warn_days": 30, "path": "", "file_id": (r["files"] or [None])[0], "link": "#/inventory", "icon": "box"})
    return out
