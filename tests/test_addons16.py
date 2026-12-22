"""0.16 add-ons: Household upkeep, pets in Family & pets, the Emergency binder and Travel."""
import os
import shutil
from datetime import date, timedelta

import pytest

from conftest import client, reset_db

NAS = "/tmp/nas2"


@pytest.fixture()
def cl():
    reset_db()
    for n in os.listdir(NAS) if os.path.isdir(NAS) else []:
        if n.startswith(("A16", "Emergency binder")):
            shutil.rmtree(os.path.join(NAS, n), ignore_errors=True)
    return client(extras=("rentals", "inventory", "family", "binder", "travel"))


def _file(rel, body=b"x", **cols):
    from onenas import config, db
    full = os.path.join(config.DATA_ROOT, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    open(full, "wb").write(body)
    keys = ["path", "name", "ext", "status", "size", *cols]
    vals = [rel, os.path.basename(rel), os.path.splitext(rel)[1].lower(), "done", len(body), *cols.values()]
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(keys)}) VALUES ({', '.join(['%s'] * len(keys))}) "
                         "ON CONFLICT (path) DO UPDATE SET status='done' RETURNING id", vals).fetchone()["id"]


def _due(cl, source):
    return [d for d in cl.get("/api/deadlines?days=400&past=60").json() if d["source"] == source]


def test_listed_with_new_names(cl):
    xs = {x["id"]: x for x in cl.get("/api/extras").json()["extras"]}
    assert xs["inventory"]["name"] == "Household" and xs["family"]["name"] == "Family & pets"
    assert xs["binder"]["name"] == "Emergency binder" and xs["travel"]["name"] == "Travel"


# ---------------------------------------------------------------- Home → Upkeep
def test_upkeep(cl):
    furnace = cl.post("/api/inventory", json={"name": "Furnace", "category": "Appliances"}).json()
    d = cl.get("/api/upkeep").json()
    assert any(s["name"] == "Clean the gutters" for s in d["starters"])
    assert cl.post("/api/upkeep", json={"name": ""}).status_code == 400
    assert cl.post("/api/upkeep", json={"name": "X", "inventory_id": 999999}).status_code == 400
    last = date.today() - timedelta(days=100)
    t = cl.post("/api/upkeep", json={"name": "Replace the furnace / AC filter", "every_months": 3, "last_done": last.isoformat(),
                                     "inventory_id": furnace["id"]}).json()
    d = cl.get("/api/upkeep").json()
    row = next(x for x in d["tasks"] if x["id"] == t["id"])
    assert row["overdue"] and row["item_name"] == "Furnace"
    assert not any(s["name"] == "Replace the furnace / AC filter" for s in d["starters"])
    assert [x["title"] for x in _due(cl, "upkeep")] == ["Replace the furnace / AC filter"]
    receipt = _file("A16/filter receipt.pdf")
    r = cl.post(f"/api/upkeep/{t['id']}/done", json={"who": "Me", "cost": "$24.99", "item_id": receipt})
    assert r.status_code == 200 and float(r.json()["cost"]) == 24.99
    row = next(x for x in cl.get("/api/upkeep").json()["tasks"] if x["id"] == t["id"])
    assert row["last_done"] == date.today().isoformat() and not row["overdue"] and row["times"] == 1 and row["spent"] == 24.99
    log = cl.get(f"/api/upkeep/{t['id']}/log").json()
    assert log[0]["file_name"] == "filter receipt.pdf"
    cl.delete(f"/api/upkeep-log/{log[0]['id']}")
    row = next(x for x in cl.get("/api/upkeep").json()["tasks"] if x["id"] == t["id"])
    assert row["last_done"] is None                      # back to never: the history decides


def test_upkeep_next_due_month_ends():
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "plugins", "inventory"))
    from extra_inventory.upkeep import next_due
    assert next_due(date(2026, 8, 31), 6) == date(2027, 2, 28)
    assert next_due(date(2026, 1, 15), 12) == date(2027, 1, 15)
    assert next_due(None, 3) is None


def test_upkeep_places_from_rentals(cl):
    r = cl.post("/api/properties", json={"name": "Elm St duplex", "address": "12 Elm St"})
    assert r.status_code == 200, r.text
    assert "Elm St duplex" in cl.get("/api/upkeep").json()["places"]


# ---------------------------------------------------------------- pets
def test_pets(cl):
    rex = cl.post("/api/family", json={"name": "Rex", "kind": "pet", "species": "Dog", "chip": "985112003456789", "vet": "Oak Vet 555-0100"}).json()
    assert rex["kind"] == "pet" and rex["species"] == "Dog"
    page = cl.get(f"/api/family/{rex['id']}").json()
    assert [k["kind"] for k in page["kinds"]] == ["id", "vaccine", "vet", "medicine", "insurance", "other"]
    doc = _file("A16/Rex rabies certificate.pdf", title="Rex rabies vaccination certificate")
    found = cl.get(f"/api/family/{rex['id']}/find").json()
    assert found and found[0]["kind"] == "vaccine"
    due = (date.today() + timedelta(days=40)).isoformat()
    cl.post(f"/api/family/{rex['id']}/records", json={"item_id": doc, "kind": "vaccine", "expires": due})
    cl.post(f"/api/family/{rex['id']}/records", json={"title": "Heartworm pill", "kind": "medicine", "expires": due})
    items = _due(cl, "family")
    assert {(d["title"], d["label"]) for d in items} == {("Rex: Rex rabies vaccination certificate", "Due"), ("Rex: Heartworm pill", "Due")}
    # people still get their own kinds, and come first
    cl.post("/api/family", json={"name": "Ana"})
    lst = cl.get("/api/family").json()
    assert [p["name"] for p in lst] == ["Ana", "Rex"]
    ana = lst[0]
    assert cl.get(f"/api/family/{ana['id']}").json()["kinds"][0]["label"] == "IDs and certificates"


# ---------------------------------------------------------------- Emergency binder
def test_binder(cl):
    assert cl.post("/api/binder", json={"section": "accounts", "title": "Chase", "body": "password: hunter22"}).status_code == 400
    assert cl.post("/api/binder", json={"section": "accounts", "title": "Chase", "body": "PIN 4821"}).status_code == 400
    assert cl.post("/api/binder", json={"section": "nope", "title": "x"}).status_code == 400
    ok = cl.post("/api/binder", json={"section": "accounts", "title": "Chase checking", "body": "The password is in 1Password, under Family."})
    assert ok.status_code == 200
    will = _file("A16/Last will and testament.pdf", b"%PDF will", title="Last will and testament")
    _file("A16/Home insurance policy.pdf", b"%PDF policy", title="Home insurance policy")
    d = cl.get("/api/binder").json()
    assert {s["title"] for s in d["suggested"]} >= {"Last will and testament", "Home insurance policy"}
    cl.post("/api/binder", json={"section": "wishes", "title": "The will", "body": "The original is with our lawyer.", "item_id": will})
    cl.post("/api/binder", json={"section": "contacts", "title": "Lawyer: Jane <Smith>", "body": "555-0199"})
    # pulled in from Family & pets and Home
    cl.post("/api/family", json={"name": "Ana", "birthday": "2015-04-02", "notes": "Allergic to peanuts"})
    cl.post("/api/inventory", json={"name": "TV", "price": "1200", "room": "Living room"})
    d = cl.get("/api/binder").json()
    assert d["family"][0]["name"] == "Ana" and d["home"]["items"] == 1 and d["home"]["total"] == 1200.0
    assert "Last will and testament" not in {s["title"] for s in d["suggested"]}          # already in it
    r = cl.post("/api/binder/save").json()
    assert r["documents"] == 1
    page = open(os.path.join(NAS, "Emergency binder", "Emergency binder.html"), encoding="utf-8").read()
    assert "Jane &lt;Smith&gt;" in page and "Allergic to peanuts" in page and "Documents/Wishes - Last will and testament.pdf" in page
    assert open(os.path.join(NAS, "Emergency binder", "Documents", "Wishes - Last will and testament.pdf"), "rb").read() == b"%PDF will"
    assert cl.get("/api/binder").json()["saved"] == date.today().isoformat()
    html = cl.get("/api/binder/print").text
    assert "Chase checking" in html and "<script" not in html


# ---------------------------------------------------------------- Travel
def test_trip_and_passports(cl):
    start = date.today() + timedelta(days=50)
    end = start + timedelta(days=9)
    assert cl.post("/api/trips", json={"name": "Bad", "starts": end.isoformat(), "ends": start.isoformat()}).status_code == 400
    t = cl.post("/api/trips", json={"name": "Lisbon in May", "destination": "Lisbon, Porto", "starts": start.isoformat(), "ends": end.isoformat(),
                                    "travelers": "Ana, Ben, Cal"}).json()
    # Ana's passport in Family & pets is fine; Ben's ends 3 months after the trip; Cal has only a passport document
    ana = cl.post("/api/family", json={"name": "Ana Lopez", "keywords": "Ana"}).json()
    cl.post(f"/api/family/{ana['id']}/records", json={"title": "Passport", "kind": "id", "expires": (end + timedelta(days=900)).isoformat()})
    ben = cl.post("/api/family", json={"name": "Ben"}).json()
    cl.post(f"/api/family/{ben['id']}/records", json={"title": "US passport", "kind": "id", "expires": (end + timedelta(days=90)).isoformat()})
    _file("A16/Cal passport scan.pdf", title="Cal passport", doc_type="passport", expires=(end + timedelta(days=400)).isoformat())
    p = cl.get(f"/api/trips/{t['id']}").json()
    st = {x["traveler"]: x for x in p["passports"]}
    assert st["Ana"]["state"] == "ok" and st["Ana"]["source"] == "Family & pets"
    assert st["Ben"]["state"] == "short"
    assert st["Cal"]["state"] == "ok" and st["Cal"]["source"] == "Cal passport"
    lst = cl.get("/api/trips").json()
    assert lst[0]["passport_problems"] == 1
    due = _due(cl, "travel")
    assert {d["what"] for d in due} == {"trip", "passport"}
    assert any(d["title"] == "Ben's passport for Lisbon in May" for d in due)
    # bookings: mentions the destination, or dated around the trip and looks like a booking
    a = _file("A16/TAP confirmation.pdf", title="Flight confirmation TAP Air Portugal to Lisbon", doc_date=(start - timedelta(days=30)).isoformat())
    b = _file("A16/Hotel booking.pdf", title="Hotel reservation confirmation", doc_date=(start - timedelta(days=20)).isoformat())
    _file("A16/Electric bill.pdf", title="Electric bill", doc_date=(start - timedelta(days=20)).isoformat())
    found = {f["item_id"]: f for f in cl.get(f"/api/trips/{t['id']}/find").json()}
    assert set(found) == {a, b} and found[a]["kind"] == "flight" and found[b]["kind"] == "stay"
    cl.post(f"/api/trips/{t['id']}/bookings", json={"item_id": a, "kind": "flight"})
    cl.post(f"/api/trips/{t['id']}/bookings", json={"title": "Car from Porto", "kind": "car", "confirmation": "XK29"})
    page = cl.get(f"/api/trips/{t['id']}").json()
    assert [g["kind"] for g in page["groups"]] == ["flight", "car"]
    assert a not in {f["item_id"] for f in cl.get(f"/api/trips/{t['id']}/find").json()}
    # a trip at home needs no passports
    cl.put(f"/api/trips/{t['id']}", json={"abroad": False})
    assert cl.get(f"/api/trips/{t['id']}").json()["passports"] == []
