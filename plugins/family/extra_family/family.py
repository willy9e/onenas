"""Family & pets: for each person, their documents in five kinds (IDs, medical, vaccines, school,
insurance), suggested from documents that mention them, with dates; IDs that end show in Coming up;
and a one-page summary to print for a new doctor, a school or a trip. Pets have a page too, with
their vaccines (each one's next due date in Coming up), vet visits, medicines, microchip and
registration, and insurance; the summary is for a sitter, a kennel or a new vet.

Kinds are guessed from what each document is (a passport is an ID, an immunization record is a
vaccine) and can be changed. Nothing is moved: records point at documents where they are.
"""
import re
from datetime import date
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request

from onenas import accounts, activity, db
from onenas.addon_kit import day, mentioning, text, words

router = APIRouter()
PET_KINDS = [
    ("id", "Microchip and registration", r"microchip|registration|license tag|dog licen[cs]e|adoption|pedigree|akc|rabies tag"),
    ("vaccine", "Vaccines", r"vaccin|rabies|distemper|dhpp|parvo|bordetella|lepto|fvrcp|felv|booster"),
    ("vet", "Vet visits", r"\bvet\b|veterinar|animal hospital|exam|spay|neuter|dental|surgery|invoice"),
    ("medicine", "Medicines", r"heartworm|flea|tick|medication|prescription|\brx\b|apoquel|nexgard|simparica|bravecto|heartgard"),
    ("insurance", "Insurance", r"insurance|policy|trupanion|lemonade|healthy paws|nationwide|embrace"),
    ("other", "Other", r"."),
]
KINDS = [
    ("id", "IDs and certificates", r"passport|driver'?s licen[cs]e|\bid card\b|identification|birth certificate|social security|green card|visa|state id|real id"),
    ("vaccine", "Vaccines", r"vaccin|immuni[sz]|shot record|booster|tdap|mmr|covid|flu shot"),
    ("medical", "Medical", r"medical|doctor|clinic|hospital|lab result|prescription|pediatric|dental|dentist|optometr|eye exam|visit summary|diagnos|allerg"),
    ("school", "School", r"school|report card|transcript|grade|diploma|enroll|teacher|iep|university|college|tuition|class"),
    ("insurance", "Insurance", r"insurance|member id|policy|coverage|benefits|eob"),
    ("other", "Other", r"."),
]
LABEL = {k: lbl for k, lbl, _ in KINDS + PET_KINDS}


def kinds_for(p: dict) -> list[tuple[str, str, str]]:
    return PET_KINDS if p.get("kind") == "pet" else KINDS


def kind_of(doc: dict, pet: bool = False) -> str:
    hay = " ".join(str(doc.get(k) or "") for k in ("title", "name", "doc_type", "correspondent")).lower()
    for k, _, rx in (PET_KINDS if pet else KINDS):
        if re.search(rx, hay):
            return k
    return "other"


def _person(c, pid: int) -> dict[str, Any]:
    p = c.execute("SELECT * FROM family_people WHERE id = %s", (pid,)).fetchone()
    if not p:
        raise HTTPException(404, "No such person")
    return p


def _names(p: dict) -> list[str]:
    return [p["name"], *p["keywords"]]


def _clean(body: dict, new: bool) -> dict[str, Any]:
    v: dict[str, Any] = {}
    if new or "name" in body:
        v["name"] = text(body.get("name"), 80)
        if not v["name"]:
            raise HTTPException(400, "A name, please")
    if "birthday" in body:
        v["birthday"] = day(body.get("birthday"), "birthday")
    if "keywords" in body:
        v["keywords"] = words(body.get("keywords"))
    if "notes" in body:
        v["notes"] = text(body.get("notes"), 4000)
    if new or "kind" in body:
        v["kind"] = "pet" if body.get("kind") == "pet" else "person"
    for k, n in (("species", 60), ("chip", 40), ("vet", 300)):
        if k in body:
            v[k] = text(body.get(k), n)
    return v


@router.get("/api/family")
def people():
    with db.connect() as c:
        return c.execute("""SELECT p.*, count(r.id) AS records, min(r.expires) FILTER (WHERE r.expires >= current_date) AS next_expiry
                            FROM family_people p LEFT JOIN family_records r ON r.person_id = p.id GROUP BY p.id
                            ORDER BY p.kind = 'pet', p.birthday NULLS LAST, lower(p.name)""").fetchall()


@router.post("/api/family")
def add_person(request: Request, body: dict = Body(...)):
    v = _clean(body, True)
    with db.connect() as c:
        r = c.execute(f"INSERT INTO family_people ({', '.join(v)}) VALUES ({', '.join(['%s'] * len(v))}) RETURNING *", tuple(v.values())).fetchone()
    activity.log("settings", f"Added {r['name']} to Family records", request)
    return r


@router.put("/api/family/{pid}")
def edit_person(pid: int, body: dict = Body(...)):
    v = _clean(body, False)
    if not v:
        raise HTTPException(400, "nothing to change")
    with db.connect() as c:
        _person(c, pid)
        return c.execute(f"UPDATE family_people SET {', '.join(f'{k} = %s' for k in v)} WHERE id = %s RETURNING *", (*v.values(), pid)).fetchone()


@router.delete("/api/family/{pid}")
def delete_person(pid: int, request: Request):
    with db.connect() as c:
        p = _person(c, pid)
        c.execute("DELETE FROM family_people WHERE id = %s", (pid,))
    activity.log("settings", f"Removed {p['name']} from Family records", request)
    return {"ok": True}


def _records(c, pid: int) -> list[dict[str, Any]]:
    rows = c.execute("""SELECT r.*, i.path, i.name AS file_name, i.ext, i.kind AS file_kind FROM family_records r LEFT JOIN items i ON i.id = r.item_id
                        WHERE r.person_id = %s ORDER BY r.kind, r.on_date DESC NULLS LAST, r.id DESC""", (pid,)).fetchall()
    return [r for r in rows if r["path"] is None or accounts.in_scope(r["path"])]


@router.get("/api/family/{pid}")
def person_page(pid: int):
    with db.connect() as c:
        p = _person(c, pid)
        recs = _records(c, pid)
    ks = kinds_for(p)
    groups = [{"kind": k, "label": lbl, "records": [r for r in recs if r["kind"] == k]} for k, lbl, _ in ks]
    known = {k for k, _, _ in ks}
    odd = [r for r in recs if r["kind"] not in known]          # a record kept from before it became a pet (or the other way)
    if odd:
        groups.append({"kind": "other", "label": "Other", "records": odd})
    return {"person": p, "groups": [g for g in groups if g["records"]], "kinds": [{"kind": k, "label": lbl} for k, lbl, _ in ks],
            "age": _age(p["birthday"])}


def _age(b: date | None) -> int | None:
    if not b:
        return None
    t = date.today()
    return t.year - b.year - ((t.month, t.day) < (b.month, b.day))


@router.get("/api/family/{pid}/find")
def find(pid: int):
    """Documents that mention this person and aren't in their records yet, with a guessed kind."""
    with db.connect() as c:
        p = _person(c, pid)
        have = {r["item_id"] for r in c.execute("SELECT item_id FROM family_records WHERE person_id = %s AND item_id IS NOT NULL", (pid,))}
        docs = mentioning(c, _names(p), limit=200)
    return [{"item_id": d["id"], "title": d["title"] or d["name"], "path": d["path"], "kind": kind_of(d, p["kind"] == "pet"), "on_date": d["doc_date"],
             "expires": d["expires"]} for d in docs if d["id"] not in have][:100]


@router.post("/api/family/{pid}/records")
def add_record(pid: int, body: dict = Body(...)):
    kind = str(body.get("kind") or "other")
    if kind not in LABEL:
        raise HTTPException(400, "unknown kind")
    item_id = body.get("item_id")
    with db.connect() as c:
        _person(c, pid)
        doc = None
        if item_id:
            doc = c.execute("SELECT id, path, title, name, doc_date, expires FROM items WHERE id = %s", (int(item_id),)).fetchone()
            if not doc:
                raise HTTPException(404, "No such document")
            accounts.check_path(doc["path"])
        title = text(body.get("title"), 200) or (doc and (doc["title"] or doc["name"])) or ""
        if not title:
            raise HTTPException(400, "A title, or a document")
        on = day(body.get("on_date"), "date") if "on_date" in body else (doc["doc_date"] if doc else None)
        exp = day(body.get("expires"), "end date") if "expires" in body else (doc["expires"] if doc else None)
        r = c.execute("""INSERT INTO family_records (person_id, kind, title, on_date, expires, item_id, notes) VALUES (%s, %s, %s, %s, %s, %s, %s)
                         ON CONFLICT (person_id, item_id) DO UPDATE SET kind = EXCLUDED.kind RETURNING *""",
                      (pid, kind, title, on, exp, doc["id"] if doc else None, text(body.get("notes"), 2000))).fetchone()
    return r


@router.put("/api/family-records/{rid}")
def edit_record(rid: int, body: dict = Body(...)):
    v: dict[str, Any] = {}
    if "kind" in body:
        if body["kind"] not in LABEL:
            raise HTTPException(400, "unknown kind")
        v["kind"] = body["kind"]
    for k in ("on_date", "expires"):
        if k in body:
            v[k] = day(body.get(k), k)
    for k, n in (("title", 200), ("notes", 2000)):
        if k in body:
            v[k] = text(body.get(k), n)
    with db.connect() as c:
        r = c.execute(f"UPDATE family_records SET {', '.join(f'{k} = %s' for k in v)} WHERE id = %s RETURNING *", (*v.values(), rid)).fetchone() if v else None
    if not r:
        raise HTTPException(404, "No such record")
    return r


@router.delete("/api/family-records/{rid}")
def delete_record(rid: int):
    with db.connect() as c:
        c.execute("DELETE FROM family_records WHERE id = %s", (rid,))
    return {"ok": True}


def coming_up(conn, days, past):
    """IDs, passports and anything else in someone's records that ends; a vaccine's next dose."""
    out = []
    for r in conn.execute("""SELECT r.*, p.name AS person, p.kind AS pkind, i.path FROM family_records r JOIN family_people p ON p.id = r.person_id
                             LEFT JOIN items i ON i.id = r.item_id
                             WHERE r.expires BETWEEN current_date - %s::int AND current_date + %s::int""", (past, days)):
        lead = 180 if re.search(r"passport", r["title"], re.I) else 60 if r["kind"] == "id" else 30
        out.append({"id": None, "title": f"{r['person']}: {r['title']}", "name": r["title"], "expires": r["expires"], "source": "family",
                    "what": r["kind"], "label": "Due" if r["kind"] in ("vaccine", "medicine") else "Ends", "warn_days": lead, "path": r["path"] or "", "link": f"#/family/{r['person_id']}", "icon": "people"})
    return out
