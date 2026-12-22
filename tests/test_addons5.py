"""0.15 add-ons: Vehicles, Subscriptions, Small business, Family records and Recipes."""
import os
import shutil
from datetime import date, timedelta

import pytest

from conftest import client, reset_db

NAS = "/tmp/nas2"
FIVE = ("vehicles", "subscriptions", "business", "family", "recipes")


@pytest.fixture()
def cl():
    reset_db()
    for n in os.listdir(NAS) if os.path.isdir(NAS) else []:
        if n.startswith("A5"):
            shutil.rmtree(os.path.join(NAS, n), ignore_errors=True)
    return client(extras=("rentals", *FIVE))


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


def test_all_five_are_listed(cl):
    ids = {x["id"] for x in cl.get("/api/extras").json()["extras"]}
    assert set(FIVE) <= ids
    assert {x["id"] for x in cl.get("/api/config").json()["extras"]} >= set(FIVE)


# ---------------------------------------------------------------- 8. vehicles
def test_vehicles(cl):
    today = date.today()
    v = cl.post("/api/vehicles", json={"name": "", "year": 2022, "make": "BMW", "model": "X5", "plate": "ABC1234", "mileage": "20,000",
                                       "reg_expires": (today + timedelta(days=20)).isoformat()}).json()
    assert v["name"] == "2022 BMW X5" and v["mileage"] == 20000 and v["mileage_on"] == today.isoformat()
    assert cl.post("/api/vehicles", json={}).status_code == 400
    page = cl.get(f"/api/vehicles/{v['id']}").json()
    assert [r["what"] for r in page["reminders"]] == ["Oil change", "Tire rotation", "Brake check"]
    # an oil change 7 months ago at 15,000 mi: due by time (6 months) and by miles (20,000)
    cl.post(f"/api/vehicles/{v['id']}/service", json={"done_on": (today - timedelta(days=210)).isoformat(), "what": "Oil change", "mileage": 15000, "cost": "89.99", "shop": "Jiffy"})
    page = cl.get(f"/api/vehicles/{v['id']}").json()
    oil = page["reminders"][0]
    assert oil["last_miles"] == 15000 and oil["due_miles"] == 20000 and oil["overdue"] and page["pace"] > 20
    lst = cl.get("/api/vehicles").json()[0]
    assert lst["overdue"] >= 1 and lst["miles_now"] >= 20000
    # receipts that mention the car, filled in for the log
    r = _file("A5/Car/receipt.pdf", b"r", title="Brake pads ABC1234", correspondent="Midas", doc_type="receipt", amount=320, doc_date=(today - timedelta(days=30)).isoformat())
    found = cl.get(f"/api/vehicles/{v['id']}/find").json()
    assert [f["item_id"] for f in found] == [r] and found[0]["shop"] == "Midas" and found[0]["cost"] == 320.0
    cl.post(f"/api/vehicles/{v['id']}/service", json={**{k: found[0][k] for k in ("done_on", "what", "cost", "shop", "item_id")}})
    assert cl.get(f"/api/vehicles/{v['id']}/find").json() == []
    assert any(d["what"] == "reg_expires" and d["link"] == f"#/vehicles/{v['id']}" for d in _due(cl, "vehicle"))
    assert cl.post(f"/api/vehicles/{v['id']}/reminders", json={"what": "Wipers"}).status_code == 400
    assert cl.delete(f"/api/vehicles/{v['id']}").status_code == 200 and cl.get("/api/vehicles").json() == []


# ---------------------------------------------------------------- 9. subscriptions
def test_subscriptions(cl):
    from onenas import db
    today = date.today()
    # monthly from receipts, with a price rise
    for i, amt in enumerate([15.49, 15.49, 15.49, 17.99]):
        _file(f"A5/Bills/netflix{i}.pdf", f"n{i}".encode(), correspondent="Netflix", doc_type="receipt", amount=amt,
              doc_date=(today - timedelta(days=30 * (3 - i) + 5)).isoformat())
    # a one-off: not a subscription
    _file("A5/Bills/tv.pdf", b"tv", correspondent="Best Buy", doc_type="receipt", amount=499, doc_date=today.isoformat())
    # yearly from the bank (Rentals reads bank exports)
    with db.connect() as c:
        for y in (2, 1):
            c.execute("INSERT INTO bank_txns (account, fitid, posted, amount, payee) VALUES ('Chk', %s, %s, -99.00, 'AMAZON PRIME*2K3 AMZN.COM/BILL')",
                      (f"p{y}", today - timedelta(days=365 * y - 20)))
    s = cl.get("/api/subscriptions").json()
    names = {x["name"]: x for x in s["subscriptions"]}
    assert set(names) == {"Netflix", "AMAZON PRIME*2K3 AMZN.COM/BILL"}
    n = names["Netflix"]
    assert n["cadence"] == "monthly" and n["amount"] == 17.99 and n["per_year"] == round(17.99 * 12, 2) and n["price_rise"]["from"] == 15.49
    assert names["AMAZON PRIME*2K3 AMZN.COM/BILL"]["cadence"] == "yearly" and names["AMAZON PRIME*2K3 AMZN.COM/BILL"]["source"] == "bank"
    assert s["per_year"] == round(17.99 * 12 + 99, 2) and [x["name"] for x in s["price_rises"]] == ["Netflix"]
    assert any(d["what"] == "renewal" for d in _due(cl, "subscription"))
    # mark one to cancel, rename one, ignore one
    cl.put(f"/api/subscriptions/{n['key']}", json={"status": "cancel", "name": "Netflix (family)"})
    s = cl.get("/api/subscriptions").json()
    assert s["to_cancel"] == round(17.99 * 12, 2) and any(x["name"] == "Netflix (family)" for x in s["subscriptions"])
    cl.put(f"/api/subscriptions/{n['key']}", json={"status": "not"})
    assert [x["key"] for x in cl.get("/api/subscriptions").json()["ignored"]] == [n["key"]]
    assert cl.put("/api/subscriptions/x", json={"status": "weird"}).status_code == 400
    # a free trial: typed in, and found in a document
    _file("A5/Mail/trial.pdf", b"t", title="Welcome to Spotify", text_content="Your free trial ends on the date below.",
          expires=(today + timedelta(days=5)).isoformat())
    cl.put("/api/subscriptions/trial gym", json={"name": "Gym", "trial_ends": (today + timedelta(days=9)).isoformat()})
    tr = cl.get("/api/subscriptions").json()["trials"]
    assert [t["name"] for t in tr] == ["Welcome to Spotify", "Gym"]
    assert len([d for d in _due(cl, "subscription") if d["what"] == "trial"]) == 2


# ---------------------------------------------------------------- 10. small business
def test_small_business(cl):
    y = date.today().year
    cl.put("/api/business/settings", json={"name": "Fuentes Consulting", "folders": ["A5/Biz"], "tag": "business", "rate": "0.70"})
    _file("A5/Biz/staples.pdf", b"s", correspondent="Staples", title="Printer paper", doc_type="receipt", amount=42.10, doc_date=f"{y}-02-01")
    _file("A5/Biz/shell.pdf", b"g", correspondent="Shell", title="Fuel", doc_type="receipt", amount=60, doc_date=f"{y}-02-02")
    _file("A5/Personal/groceries.pdf", b"x", correspondent="Kroger", doc_type="receipt", amount=80, doc_date=f"{y}-02-03")
    _file("A5/Other/adobe.pdf", b"a", correspondent="Adobe", doc_type="invoice", amount=54.99, doc_date=f"{y}-03-01", tags=["business"])
    c1 = cl.post("/api/business/clients", json={"name": "Acme"}).json()
    sent = _file("A5/Biz/Invoice INV-7.pdf", b"i", title="Invoice INV-7", correspondent="Acme", doc_type="invoice", amount=1500, doc_date=f"{y}-03-05")
    pre = cl.get(f"/api/business/invoices/from/{sent}").json()
    assert pre["number"] == "INV-7" and pre["amount"] == 1500.0 and pre["client"] == "Acme"
    i1 = cl.post("/api/business/invoices", json={"client_id": c1["id"], "amount": "1,500", "issued": f"{y}-03-05", "item_id": sent, "number": "INV-7"}).json()
    i2 = cl.post("/api/business/invoices", json={"client_id": c1["id"], "amount": 800, "issued": f"{y}-01-05",
                                                "due": (date.today() - timedelta(days=3)).isoformat()}).json()
    assert i2["number"].startswith(f"{y}-")
    cl.put(f"/api/business/invoices/{i1['id']}", json={"paid_on": f"{y}-03-20"})
    cl.post("/api/business/mileage", json={"miles": 100, "purpose": "Client visit"})
    b = cl.get("/api/business").json()
    lines = {L["line"]: L["total"] for L in b["lines"]}
    assert lines == {"18": 42.10, "9": 60.0, "27a": 54.99}
    assert b["income"] == 1500.0 and b["mileage_deduction"] == 70.0 and b["car_receipts_not_counted"] == 60.0
    assert b["expenses"] == round(42.10 + 54.99 + 70.0, 2) and b["net"] == round(1500 - b["expenses"], 2)
    assert b["owed"] == 800.0 and b["overdue"] == 800.0 and b["clients"][0]["owed"] == 800.0
    assert [d["name"] for d in _due(cl, "business")] == [i2["number"]]
    csv = cl.get(f"/api/business/report.csv?year={y}")
    assert "Gross receipts" in csv.text and "1500.00" in csv.text and "not counted" in csv.text and "Client visit" in csv.text
    assert cl.post("/api/business/invoices", json={"amount": 0}).status_code == 400


# ---------------------------------------------------------------- 11. family records
def test_family_records(cl):
    today = date.today()
    p = cl.post("/api/family", json={"name": "Maya Fuentes", "birthday": "2016-04-02", "keywords": "Maya F", "notes": "Allergic to penicillin"}).json()
    pas = _file("A5/IDs/passport.pdf", b"p", title="Passport - Maya Fuentes", doc_type="id", expires=(today + timedelta(days=150)).isoformat())
    vac = _file("A5/Health/shots.pdf", b"v", title="Immunization record", text_content="Patient: Maya Fuentes. MMR, Tdap.")
    rc = _file("A5/School/rc.pdf", b"r", title="Report card Q2", text_content="Student: Maya F")
    _file("A5/Other/x.pdf", b"o", title="Someone else", text_content="Leo Fuentes")
    sug = {s["item_id"]: s["kind"] for s in cl.get(f"/api/family/{p['id']}/find").json()}
    assert sug == {pas: "id", vac: "vaccine", rc: "school"}
    for item, kind in sug.items():
        assert cl.post(f"/api/family/{p['id']}/records", json={"item_id": item, "kind": kind}).status_code == 200
    page = cl.get(f"/api/family/{p['id']}").json()
    assert [g["kind"] for g in page["groups"]] == ["id", "vaccine", "school"] and page["age"] >= 8
    assert page["groups"][0]["records"][0]["expires"] == (today + timedelta(days=150)).isoformat()
    assert cl.get(f"/api/family/{p['id']}/find").json() == []
    due = _due(cl, "family")
    assert len(due) == 1 and due[0]["warn_days"] == 180 and due[0]["link"] == f"#/family/{p['id']}"
    rid = page["groups"][2]["records"][0]["id"]
    cl.put(f"/api/family-records/{rid}", json={"kind": "other"})
    assert [g["kind"] for g in cl.get(f"/api/family/{p['id']}").json()["groups"]][-1] == "other"
    assert cl.post(f"/api/family/{p['id']}/records", json={"title": "Flu shot", "kind": "vaccine", "on_date": today.isoformat()}).status_code == 200
    assert cl.post(f"/api/family/{p['id']}/records", json={"kind": "nope"}).status_code == 400
    assert cl.get("/api/family").json()[0]["records"] == 4


# ---------------------------------------------------------------- 12. recipes
RECIPE = """Grandma's Chili
Serves 6
Total time: 1 hour 15 minutes

Ingredients
- 2 lbs ground beef
- 1 onion, chopped
- 2 cans kidney beans
- 1 tsp salt

Directions
1. Brown the beef with the onion.
2. Add the beans and salt, and simmer for an hour.

Notes
Better the next day.
"""
RECIPE2 = """Beef Tacos
Ingredients:
1 lb ground beef
8 tortillas
1 onion
Instructions:
Cook the beef with the onion, fill the tortillas, and serve hot with salsa.
"""


def test_recipes(cl):
    from onenas import db, extras
    a = _file("A5/Recipes/chili.pdf", b"c", text_content=RECIPE)
    b = _file("A5/Recipes/tacos.jpg", b"\xff\xd8t", text_content=RECIPE2)
    _file("A5/Docs/letter.pdf", b"l", text_content="Dear Tyler, the ingredients of a good plan are patience and time.")
    with db.connect() as c:
        n = sum(extras.call_all("worker", c))
    assert n >= 3
    lst = cl.get("/api/recipes").json()
    by = {r["title"]: r for r in lst["recipes"]}
    assert set(by) == {"Grandma's Chili", "Beef Tacos"}
    cid = by["Grandma's Chili"]["id"]
    chili = cl.get(f"/api/recipes/{cid}").json()
    assert chili["ingredients"] == ["2 lbs ground beef", "1 onion, chopped", "2 cans kidney beans", "1 tsp salt"]
    assert chili["servings"] == 6 and chili["minutes"] == 75 and "simmer" in chili["steps"] and "next day" not in chili["steps"]
    assert "beef" in chili["tags"] and chili["item_id"] == a
    assert [r["title"] for r in cl.get("/api/recipes?q=tortillas").json()["recipes"]] == ["Beef Tacos"]
    # a week's plan, and one shopping list
    mon = date.today() - timedelta(days=date.today().weekday())
    cl.put("/api/meal-plan", json={"day": mon.isoformat(), "slot": "dinner", "recipe_id": chili["id"]})
    cl.put("/api/meal-plan", json={"day": (mon + timedelta(days=1)).isoformat(), "slot": "dinner", "recipe_id": by["Beef Tacos"]["id"]})
    plan = cl.get(f"/api/meal-plan?start={mon.isoformat()}").json()
    assert plan["days"][0]["meals"]["dinner"]["title"] == "Grandma's Chili"
    shop = {s["item"]: s for s in plan["shopping"]}
    assert set(shop["ground beef"]["recipes"]) == {"Grandma's Chili", "Beef Tacos"} and "onion" in shop
    # typed in by hand, and "not a recipe"
    r = cl.post("/api/recipes", json={"title": "Toast", "ingredients": "bread\nbutter", "steps": "Toast it."}).json()
    assert r["ingredients"] == ["bread", "butter"]
    cl.delete(f"/api/recipes/{by['Beef Tacos']['id']}")
    assert "Beef Tacos" not in {x["title"] for x in cl.get("/api/recipes").json()["recipes"]}
    with db.connect() as c:
        c.execute("UPDATE items SET recipe_checked = false WHERE id = %s", (b,))
        extras.call_all("worker", c)
    assert "Beef Tacos" not in {x["title"] for x in cl.get("/api/recipes").json()["recipes"]}     # stays gone
    assert cl.put("/api/meal-plan", json={"day": "x"}).status_code == 400
