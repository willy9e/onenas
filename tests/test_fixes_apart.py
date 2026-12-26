"""Accounts kept apart: places where one page knew the rule and the one beside it didn't. Each test here failed before its fix."""
import io
import os
import shutil

import pytest

from conftest import client, reset_db

OTHER = "Another-Strong-Pass-88"


def _root():
    from onenas import config
    return config.DATA_ROOT


def _sweep():
    for n in os.listdir(_root()) if os.path.isdir(_root()) else []:
        if n.startswith(("Apart", "Users", "_to_delete")):
            shutil.rmtree(os.path.join(_root(), n), ignore_errors=True)


@pytest.fixture()
def cl():
    reset_db()
    _sweep()
    yield client(addons=("household",))
    _sweep()                # nothing of these tests is left for another file's scan to find


def _file(rel, body=b"x", **cols):
    from onenas import db
    full = os.path.join(_root(), rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(body)
    keys = ["path", "name", "ext", "status", "size", *cols]
    vals = [rel, os.path.basename(rel), os.path.splitext(rel)[1].lower(), "done", len(body), *cols.values()]
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(keys)}) VALUES ({', '.join(['%s'] * len(keys))}) RETURNING id", vals).fetchone()["id"]


def _photo(rel, color="red", **cols):
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (64, 48), color).save(b, "JPEG")
    return _file(rel, b.getvalue(), **cols)


def _account(cl, name, role="editor", **more):
    r = cl.post("/api/accounts", json={"name": name, "password": OTHER, "role": role, **more})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _signin(name):
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


# ---------------------------------------------------------------- albums
def test_an_albums_card_is_of_the_files_its_page_shows(cl):
    """A file leaves an album when whoever put it in may no longer see it, and one that was only shared with them isn't
    passed on. The album's page did so; its card went on counting the file and kept it on the front, a broken picture."""
    _account(cl, "Ann")
    bob, vic = _account(cl, "Bob"), _account(cl, "Vic", "viewer")
    beach, boat = _photo("Apart/beach.jpg"), _photo("Users/Ann/Trip/boat.jpg", "blue")
    ann, bobs, vics = _signin("Ann"), _signin("Bob"), _signin("Vic")
    assert ann.post("/api/shared/folders", json={"path": "Users/Ann/Trip", "users": [bob]}).status_code == 200
    aid = bobs.post("/api/albums", json={"name": "Summer", "items": [beach]}).json()["id"]
    assert bobs.put(f"/api/albums/{aid}", json={"add": [boat], "others_add": True}).json()["added"] == 1       # the newest in it
    assert bobs.put(f"/api/albums/{aid}/share", json={"users": [vic]}).json()["users"] == [vic]

    def card(who, album):
        a = next(a for a in who.get("/api/albums").json() if a["id"] == album)
        page = who.get(f"/api/albums/{album}").json()
        assert a["smart"] or a["files"] == page["total"] == len(page["items"])
        assert page["album"]["cover"] in (None, a["cover"])
        if a["cover"]:
            assert who.get(f"/api/albums/{album}/thumb/{a['cover']}").status_code == 200
        return a["files"], a["cover"], page["album"]["cover"]
    assert card(bobs, aid) == (2, boat, None) and card(vics, aid) == (1, beach, None)
    assert [(a["files"], a["cover"]) for a in vics.get("/api/shared").json()["albums"]] == [(1, beach)]
    # chosen for the front, it's there for those who see it
    assert vics.put(f"/api/albums/{aid}", json={"cover": boat}).status_code == 400
    assert bobs.put(f"/api/albums/{aid}", json={"cover": boat}).status_code == 200
    assert card(bobs, aid) == (2, boat, boat) and card(vics, aid) == (1, beach, None)
    # Ann takes her folder back
    for s in ann.get("/api/shared").json()["mine"]:
        assert ann.delete(f"/api/shared/folders/{s['id']}").status_code == 200
    assert card(bobs, aid) == card(vics, aid) == (1, beach, None)
    # a smart album finds what whoever looks may see, and has only such a file on its front
    smart = ann.post("/api/albums", json={"name": "Blue", "smart": {"kind": "image"}}).json()["id"]
    assert ann.put(f"/api/albums/{smart}", json={"cover": boat}).status_code == 200
    assert ann.put(f"/api/albums/{smart}/share", json={"users": [bob]}).status_code == 200
    assert card(ann, smart) == (0, boat, boat) and card(bobs, smart) == (0, None, None)


# ---------------------------------------------------------------- an account with another name
def _get(link):
    """A page of a link, for somebody who isn't signed in."""
    from fastapi.testclient import TestClient
    from onenas import api
    return TestClient(api.app).get("/s/" + link["url"].rsplit("/", 1)[1])


def test_what_was_shared_of_a_private_folder_is_still_of_that_folder_under_another_name(cl):
    """A private folder has its account's name, and follows when that changes. What was shared or linked of it, locked in
    it or filed into it stayed behind under the old name: lost to that account, and open to the same people again as soon
    as another account got the old name and made a folder called the same."""
    from fastapi.testclient import TestClient
    from onenas import api
    uid, bob = _account(cl, "Ann_B"), _account(cl, "Bob")
    ann, bobs = _signin("Ann_B"), _signin("Bob")
    boat, letter = _photo("Users/Ann_B/Trip/boat.jpg"), _file("Users/Ann_B/Post/letter.txt")
    _file("Users/Ann_B/Safe/will.txt")
    _account(cl, "Ann-B")                                       # a name that is nearly that one
    near = _signin("Ann-B")
    _file("Users/Ann-B/Trip/hers.txt")
    for who, path in ((ann, "Users/Ann_B/Trip"), (near, "Users/Ann-B/Trip"), (cl, "Users/Ann_B/Post")):
        assert who.post("/api/shared/folders", json={"path": path, "users": [bob]}).status_code == 200
    links = [who.post("/api/shares", json={"path": "Users/Ann_B/Post"}).json() for who in (ann, cl)]
    key = ann.post("/api/phone", json={"name": "Phone", "folder": "Users/Ann_B/Sent"}).json()["key"]
    assert cl.post("/api/locked", json={"path": "Users/Ann_B/Safe"}).status_code == 200
    assert cl.post("/api/rules", json={"name": "Slips", "pattern": "payslip", "target_folder": "Users/Ann_B/Slips"}).status_code == 200
    assert cl.post("/api/automations", json={"name": "Slips", "match": {"pattern": "payslip", "folder": "Users/Ann_B/Sent"},
                                             "actions": {"folder": "Users/Ann_B/Slips"}}).status_code == 200

    assert cl.put(f"/api/accounts/{uid}", json={"name": "Ann"}).status_code == 200              # she stays signed in
    _account(cl, "Ann_B")                                                                         # the next one of that name
    other, scan, slip = _file("Users/Ann_B/Trip/other.jpg"), _file("Users/Ann_B/Post/scan.txt"), _file("Users/Ann_B/Slips/x.txt")
    assert sorted(f["path"] for f in bobs.get("/api/shared").json()["folders"]) == ["Users/Ann-B/Trip", "Users/Ann/Post", "Users/Ann/Trip"]
    assert [bobs.get(f"/api/items/{i}").status_code for i in (boat, letter, other, scan, slip)] == [200, 200, 404, 404, 404]
    assert [f["path"] for f in ann.get("/api/shared").json()["mine"]] == ["Users/Ann/Trip"]
    assert _signin("Ann_B").get("/api/shared").json()["mine"] == []
    for page in map(_get, links):
        assert page.status_code == 200 and "letter.txt" in page.text and "scan.txt" not in page.text
    sent = TestClient(api.app).post("/api/send?name=day.txt", content=b"x", headers={"Authorization": f"Bearer {key}"})
    assert sent.status_code == 200 and os.listdir(os.path.join(_root(), "Users/Ann/Sent")) == ["day.txt"]
    # what's locked is locked, and what's filed goes to her
    assert cl.get("/api/locked").json()["folders"] == ["Users/Ann/Safe"]
    assert "Safe" not in ann.get("/api/browse", params={"path": "Users/Ann"}).text
    assert [r["target_folder"] for r in cl.get("/api/rules").json()] == ["Users/Ann/Slips"]
    assert [(a["match"]["folder"], a["actions"]["folder"]) for a in cl.get("/api/automations").json()] == [("Users/Ann/Sent", "Users/Ann/Slips")]


def test_a_deleted_accounts_folder_isnt_open_to_anybody_any_more(cl):
    """The links an account made end with it. What it shared with other accounts went on, also when somebody new got
    the name and the folder, who wasn't told and couldn't end it."""
    uid, bob = _account(cl, "Ann"), _account(cl, "Bob")
    boat, plan = _photo("Users/Ann/Trip/boat.jpg"), _file("Apart/plan.txt")
    bobs = _signin("Bob")
    assert _signin("Ann").post("/api/shared/folders", json={"path": "Users/Ann/Trip", "users": [bob]}).status_code == 200
    vic = _account(cl, "Vic", folders=["Apart/Vic"])
    assert cl.post("/api/shared/folders", json={"path": "Apart", "users": [bob, vic]}).status_code == 200
    assert bobs.get(f"/api/items/{boat}").status_code == 200 == _signin("Vic").get(f"/api/items/{plan}").status_code
    assert cl.delete(f"/api/accounts/{uid}").status_code == 200
    _account(cl, "Ann")
    assert [f["path"] for f in bobs.get("/api/shared").json()["folders"]] == ["Apart"]               # what the owner shared stays
    assert bobs.get(f"/api/items/{boat}").status_code == 404 and _signin("Vic").get(f"/api/items/{plan}").status_code == 200


# ---------------------------------------------------------------- pictures an account hides
def _in_zip(r):
    import zipfile
    assert r.status_code == 200, r.text
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        return sorted(os.path.basename(n) for n in z.namelist() if n.endswith(".jpg"))


def test_add_ons_hand_out_no_picture_the_account_hides(cl):
    """Sensitive pictures aren't there for an account that hides them. The lists of three add-ons still named them, and
    the zips they make (an insurance claim, a property's year, the tax papers) had the pictures themselves inside."""
    client(addons=("household", "rentals", "taxes"))
    lamp, safe = _photo("Apart/Lamp/lamp.jpg"), _photo("Apart/Lamp/safe.jpg", sensitive=True)
    roof, bath = (_photo(f"Apart/Elm/{n}.jpg", doc_date="2025-05-01", sensitive=n == "bath") for n in ("roof", "bath"))
    slip, check = (_photo(f"Apart/Tax/{n}.jpg", doc_date="2025-02-01", title="Donation receipt", sensitive=n == "check") for n in ("slip", "check"))
    assert cl.post("/api/inventory", json={"name": "Lamp", "files": [lamp, safe]}).status_code == 200
    elm = cl.post("/api/properties", json={"name": "Elm St", "folders": ["Apart/Elm"]}).json()["id"]
    teen = _account(cl, "Teen", "viewer")
    assert cl.put(f"/api/accounts/{teen}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200

    def told(who):
        thing = who.get("/api/inventory").json()["items"][0]
        page, papers = who.get(f"/api/properties/{elm}").json(), who.get("/api/taxes/2025").json()
        return ([f["id"] for f in thing["file_rows"]], sorted(f["id"] for b in page["buckets"] for f in b["items"]),
                sorted(f["id"] for g in papers["groups"] for f in g["docs"]))
    zips = ("/api/inventory/claim.zip", f"/api/properties/{elm}/export?year=2025", "/api/taxes/2025/zip")
    assert told(cl) == ([lamp, safe], [roof, bath], [slip, check])                   # to who only blurs them they're there
    assert [_in_zip(cl.get(z)) for z in zips] == [["lamp.jpg", "safe.jpg"], ["bath.jpg", "roof.jpg"], ["check.jpg", "slip.jpg"]]
    hers = _signin("Teen")
    assert told(hers) == ([lamp], [roof], [slip])
    assert [_in_zip(hers.get(z)) for z in zips] == [["lamp.jpg"], ["roof.jpg"], ["slip.jpg"]]
    assert "safe.jpg" not in hers.get("/api/inventory/export.csv").text
    # the thing keeps its files, whoever changes something else about it
    assert cl.get("/api/inventory").json()["items"][0]["files"] == [lamp, safe]


def test_add_ons_name_no_picture_the_account_hides(cl):
    """A picture that's a receipt, a ticket or a recipe was still named by the add-ons that point to it: in a car's log and
    beside it, a job's history, a trip and its finds, the recipes and the week's meals. And a new belonging was filled in
    from one by its number, with what it cost."""
    client(addons=("household", "vehicles", "travel", "recipes"))
    words = {"doc_type": "receipt", "amount": 90, "doc_date": "2026-05-01", "sensitive": True}
    tyres = _photo("Apart/tyres.jpg", title="Hidden tyres", text_content="for the car ZZ 1234", **words)
    boiler = _photo("Apart/boiler.jpg", title="Hidden boiler", **words)
    ticket, hotel = (_photo(f"Apart/{n}.jpg", title=f"Hidden {n} booking", text_content="a flight to Lisbon", **words) for n in ("ticket", "hotel"))
    soup = _photo("Apart/soup.jpg", title="Hidden soup", text_content="Ingredients\n2 cups of peas\n1 onion\n3 cups of water\nInstructions\nBoil it all for half an hour", **words)
    car = cl.post("/api/vehicles", json={"name": "Car", "plate": "ZZ 1234", "starter": False}).json()["id"]
    job = cl.post("/api/upkeep", json={"name": "Boiler", "every_months": 12}).json()["id"]
    trip = cl.post("/api/trips", json={"name": "Lisbon", "destination": "Lisbon", "starts": "2026-05-03"}).json()["id"]
    sid = cl.post(f"/api/vehicles/{car}/service", json={"what": "Tyres", "done_on": "2026-05-01", "item_id": boiler}).json()["id"]
    assert cl.post(f"/api/upkeep/{job}/done", json={"item_id": boiler}).status_code == 200
    booked = cl.post(f"/api/trips/{trip}/bookings", json={"item_id": ticket}).json()["id"]
    assert cl.post("/api/recipes/scan").status_code == 200
    dish = cl.get("/api/recipes").json()["recipes"][0]["id"]
    assert cl.put("/api/meal-plan", json={"day": "2026-05-04", "slot": "dinner", "recipe_id": dish}).status_code == 200
    teen = _account(cl, "Teen")
    assert cl.put(f"/api/accounts/{teen}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200

    def told(who):
        page, log = who.get(f"/api/vehicles/{car}").json(), who.get(f"/api/upkeep/{job}/log").json()
        meals = who.get("/api/meal-plan?start=2026-05-04").json()["days"][0]["meals"]
        return {"log": [s["item_id"] for s in page["service"]], "car": [d["id"] for d in page["documents"]], "finds": [f["item_id"] for f in who.get(f"/api/vehicles/{car}/find").json()],
                "job": [(r["item_id"], r["file_name"]) for r in log], "trip": [b["item_id"] for g in who.get(f"/api/trips/{trip}").json()["groups"] for b in g["bookings"]],
                "trips": who.get("/api/trips").json()[0]["bookings"], "more": sorted(f["item_id"] for f in who.get(f"/api/trips/{trip}/find").json()),
                "recipes": [r["title"] for r in who.get("/api/recipes").json()["recipes"]], "tags": len(who.get("/api/recipes").json()["tags"]) > 0,
                "meal": bool(meals["dinner"]), "new": who.get(f"/api/inventory/from/{tyres}").json().get("price")}
    assert told(cl) == {"log": [boiler], "car": [tyres], "finds": [tyres], "job": [(boiler, "boiler.jpg")], "trip": [ticket], "trips": 1, "more": [tyres, boiler, hotel, soup],
                        "recipes": ["Hidden soup"], "tags": True, "meal": True, "new": 90}
    hers = _signin("Teen")
    assert told(hers) == {"log": [None], "car": [], "finds": [], "job": [(None, None)], "trip": [], "trips": 0, "more": [], "recipes": [], "tags": False, "meal": False, "new": None}
    # nor by a number, to look at it, change it or point to it
    never = [hers.get("/api/recipes/987654"), hers.get("/api/inventory/from/987654"), hers.put("/api/trip-bookings/987654", json={"notes": "x"}),
             hers.post(f"/api/vehicles/{car}/service", json={"what": "x", "item_id": 987654}), hers.put(f"/api/vehicle-service/{sid}", json={"item_id": 987654}),
             hers.post(f"/api/upkeep/{job}/done", json={"item_id": 987654}), hers.post(f"/api/trips/{trip}/bookings", json={"item_id": 987654})]
    now = [hers.get(f"/api/recipes/{dish}"), hers.get(f"/api/inventory/from/{tyres}"), hers.put(f"/api/trip-bookings/{booked}", json={"notes": "x"}),
           hers.post(f"/api/vehicles/{car}/service", json={"what": "x", "item_id": tyres}), hers.put(f"/api/vehicle-service/{sid}", json={"item_id": tyres}),
           hers.post(f"/api/upkeep/{job}/done", json={"item_id": tyres}), hers.post(f"/api/trips/{trip}/bookings", json={"item_id": hotel})]
    assert [(r.status_code, r.text) for r in now] == [(r.status_code, r.text) for r in never] and {r.status_code for r in now} == {404}
    # what's written down stays as it is, also when something else about it is changed
    assert hers.put(f"/api/vehicle-service/{sid}", json={"shop": "Main Street"}).status_code == 200
    assert told(cl)["log"] == [boiler] and told(cl)["trip"] == [ticket]


# ---------------------------------------------------------------- by its number
def test_a_trips_booking_of_a_private_document_is_its_owners_only(cl):
    """The trip's page leaves it out for everybody else. The list of trips counted it all the same, and by its number
    another account could change it, was told what it's called as it did, or take it off."""
    client(addons=("travel",))
    _account(cl, "Ann"), _account(cl, "Bob")
    ann, bob = _signin("Ann"), _signin("Bob")
    ticket = _file("Users/Ann/ticket.pdf", title="Surprise for Bob")
    tid = ann.post("/api/trips", json={"name": "Lisbon"}).json()["id"]
    hers = ann.post(f"/api/trips/{tid}/bookings", json={"kind": "flight", "item_id": ticket}).json()["id"]
    both = bob.post(f"/api/trips/{tid}/bookings", json={"title": "Hotel"}).json()["id"]

    def booked(who):
        page = who.get(f"/api/trips/{tid}").json()
        return who.get("/api/trips").json()[0]["bookings"], sorted(b["title"] for g in page["groups"] for b in g["bookings"])
    assert booked(cl) == booked(ann) == (2, ["Hotel", "Surprise for Bob"]) and booked(bob) == (1, ["Hotel"])
    never = bob.put("/api/trip-bookings/987654", json={"notes": "x"})
    r = bob.put(f"/api/trip-bookings/{hers}", json={"notes": "x"})
    assert (r.status_code, r.text) == (never.status_code, never.text) == (404, never.text)
    assert bob.delete(f"/api/trip-bookings/{hers}").json() == bob.delete("/api/trip-bookings/987654").json()
    assert booked(ann) == (2, ["Hotel", "Surprise for Bob"])
    assert bob.put(f"/api/trip-bookings/{both}", json={"title": "Pension"}).json()["title"] == "Pension"
    assert ann.put(f"/api/trip-bookings/{hers}", json={"title": "Flight"}).json()["title"] == "Flight"
    assert ann.delete(f"/api/trip-bookings/{hers}").status_code == bob.delete(f"/api/trip-bookings/{both}").status_code == 200
    assert booked(cl) == (0, [])


def test_nobody_is_told_who_is_in_somebody_elses_private_photos(cl):
    """People lists who is in a photo the account may see. Search's suggestions offered everybody who has a name, and a
    person's own page, by its number, said it."""
    from onenas import db
    _account(cl, "Ann"), _account(cl, "Bob")
    party, clinic = _photo("Apart/party.jpg"), _photo("Users/Ann/clinic.jpg", "blue")
    with db.connect() as c:
        pals, doc = (c.execute("INSERT INTO people (name) VALUES (%s) RETURNING id", (n,)).fetchone()["id"] for n in ("Dora Pal", "Dora Doctor"))
        for i, p in ((party, pals), (clinic, doc), (clinic, pals)):
            c.execute("INSERT INTO faces (item_id, box, score, embedding, person_id) VALUES (%s, %s, 0.95, %s::vector, %s)",
                      (i, [0.2, 0.2, 0.3, 0.3], str([0.1] * 128), p))

    def known(who):
        r = who.get(f"/api/people/{doc}", params={"limit": 1})
        return (sorted(p["name"] for p in who.get("/api/people?all=1").json()["people"]),
                sorted(p["name"] for p in who.get("/api/suggest", params={"q": "dora"}).json()["people"]), r.json().get("person", {}).get("name"))
    assert known(cl) == known(_signin("Ann")) == (["Dora Doctor", "Dora Pal"],) * 2 + ("Dora Doctor",)
    bob = _signin("Bob")
    assert known(bob) == (["Dora Pal"], ["Dora Pal"], None)
    never = bob.get("/api/people/987654")
    r = bob.get(f"/api/people/{doc}")
    assert (r.status_code, r.text) == (never.status_code, never.text) and never.status_code == 404
    assert bob.get(f"/api/people/{pals}").json()["total"] == 1


def test_somebody_in_private_photos_alone_isnt_changed_by_their_number(cl):
    """Whoever may change files could rename, hide or merge anybody by their number, also a person who's only in somebody's
    private photos. Merged into a nameless group, or put on a photo of one's own, that person's name was told."""
    from onenas import db
    _account(cl, "Ann"), _account(cl, "Bob")
    party, clinic = _photo("Apart/party.jpg"), _photo("Users/Ann/clinic.jpg", "blue")
    with db.connect() as c:
        doc, group = (c.execute("INSERT INTO people (name) VALUES (%s) RETURNING id", (n,)).fetchone()["id"] for n in ("Dora Doctor", None))
        hers, his = (c.execute("INSERT INTO faces (item_id, box, score, embedding, person_id) VALUES (%s, %s, 0.95, %s::vector, %s) RETURNING id",
                               (i, [0.2, 0.2, 0.3, 0.3], str([0.1] * 128), p)).fetchone()["id"] for i, p in ((clinic, doc), (party, group)))

    def people():
        with db.connect() as c:
            return ([tuple(r.values()) for r in c.execute("SELECT id, name, hidden, cover_face FROM people ORDER BY id")],
                    {r["id"]: r["person_id"] for r in c.execute("SELECT id, person_id FROM faces")})

    def tried(n):
        done = [bob.put(f"/api/people/{n}", json=b) for b in ({"name": "Zed"}, {"hidden": True}, {"cover": hers})]
        done += [bob.post(f"/api/people/{n}/merge", json={"into": group}), bob.post(f"/api/people/{group}/merge", json={"into": n}),
                 bob.post(f"/api/faces/{his}", json={"person": n})]
        return [(r.status_code, r.text) for r in done]
    was, bob, ann = people(), _signin("Bob"), _signin("Ann")
    assert tried(doc) == tried(987654) and {s for s, _ in tried(doc)} == {404}
    assert people() == was == ([(doc, "Dora Doctor", False, None), (group, None, False, None)], {hers: doc, his: group})
    # who has the photo changes them as before. Bob isn't told that somebody he doesn't know goes by the name he gives: they stay two
    assert ann.put(f"/api/people/{doc}", json={"name": "Dora D"}).status_code == cl.put(f"/api/people/{doc}", json={"name": "Dora"}).status_code == 200
    assert bob.put(f"/api/people/{group}", json={"name": "dora", "merge": True}).json() == {"ok": True}
    assert people() == ([(doc, "Dora", False, None), (group, "dora", False, None)], {hers: doc, his: group})
    # until somebody who sees both says that they're one
    assert cl.put(f"/api/people/{group}", json={"name": "Dora"}).status_code == 409
    assert cl.put(f"/api/people/{group}", json={"name": "Dora", "merge": True}).json() == {"ok": True, "id": doc}
    assert people() == ([(doc, "Dora", False, None)], {hers: doc, his: doc})
    assert [who.get(f"/api/people/{doc}").json()["total"] for who in (bob, ann, cl)] == [1, 2, 2]
    assert bob.put(f"/api/people/{doc}", json={"hidden": True}).status_code == 200           # in a photo of his now


def test_browse_counts_what_the_account_may_see(cl):
    """The folder all private folders are in said how many files are in them and how big they are, everybody's, and above
    the folder an account is kept to, the same of all that is beside it."""
    _account(cl, "Ann"), _account(cl, "Bob"), _account(cl, "Kit", "viewer", folders=["Apart/Kit"])
    _file("Users/Ann/diary.txt", b"x" * 1000), _file("Users/Ann/More/list.txt", b"x" * 100), _file("Users/Bob/own.txt", b"x" * 10)
    _file("Apart/tax.txt", b"x" * 2000), _file("Apart/Kit/song.txt", b"x")

    def told(who, path=""):
        return {f["name"]: (f["files"], f["bytes"]) for f in who.get("/api/browse", params={"path": path}).json()["folders"] if f["name"] in ("Apart", "Kit", "Users", "Ann", "Bob")}
    ann, bob, kit = _signin("Ann"), _signin("Bob"), _signin("Kit")
    assert told(cl) == {"Apart": (2, 2001), "Users": (3, 1110)}
    assert told(ann) == {"Apart": (2, 2001), "Users": (2, 1100)} and told(bob) == {"Apart": (2, 2001), "Users": (1, 10)}
    assert told(ann, "Users") == {"Ann": (2, 1100)} and told(bob, "Users") == {"Bob": (1, 10)}
    assert told(kit)["Apart"] == (1, 1) and told(kit, "Apart") == {"Kit": (1, 1)}


# ---------------------------------------------------------------- History and the Trash
def test_a_decision_on_a_file_that_is_private_by_now_isnt_undone_by_others(cl):
    """Review said no to moving a file, and later somebody took it into their own folder. To the others it's gone from then
    on, but Undo in History, for one or for all at once, still put the suggestion for it back in Review."""
    from onenas import db
    _account(cl, "Ann"), _account(cl, "Bob")
    ann, bob = _signin("Ann"), _signin("Bob")
    _file("Users/Ann/diary.txt")
    files = [(_file(f"Apart/{n}.txt"), n, s) for n, s in (("letter", "rejected"), ("bill", "failed"), ("note", "rejected"))]
    with db.connect() as c:
        letter, bill, note = (c.execute("""INSERT INTO suggestions (item_id, from_path, to_path, confidence, status, decided_at)
                                           VALUES (%s, %s, %s, 0.9, %s, now()) RETURNING id""", (i, f"Apart/{n}.txt", f"Apart/Papers/{n}.txt", s)).fetchone()["id"]
                              for i, n, s in files)

    def undoable(who):
        return {r["id"]: r["can_undo"] for r in who.get("/api/suggestions/history").json()["rows"]}

    def waiting():
        return sorted(r["id"] for r in cl.get("/api/suggestions").json())
    assert undoable(bob) == {letter: True, bill: True, note: True}
    assert ann.post("/api/fs/move", json={"item_ids": [files[0][0], files[1][0]], "to": "Users/Ann"}).json()["moved"] == 2
    assert undoable(bob) == {letter: False, bill: False, note: True} and undoable(ann) == {letter: True, bill: True, note: True}
    assert [bob.post(f"/api/suggestions/{s}/undo").status_code for s in (letter, bill)] == [409, 409]
    for body in ({"ids": [letter, bill]}, {"filter": {"q": "letter"}}, {"filter": {"status": "failed"}}):
        assert bob.post("/api/suggestions/undo", json=body).json()["done"] == 0
    assert waiting() == []
    assert bob.post("/api/suggestions/undo", json={"filter": {}}).json()["done"] == 1 and waiting() == [note]
    assert ann.post(f"/api/suggestions/{letter}/undo").status_code == ann.post("/api/suggestions/undo", json={"ids": [bill]}).status_code == 200
    assert waiting() == [letter, bill, note]


def test_undo_in_history_takes_no_folder_along_that_browse_wouldnt(cl):
    """A folder that was put back from the Trash goes in again with Undo in History, with whatever is in it by then: a
    folder that was locked since, or, where the owner had put back the folder of everybody's private ones, all of those."""
    _account(cl, "Ann"), _account(cl, "Bob")
    ann, bob = _signin("Ann"), _signin("Bob")
    kept = ("Users/Ann/diary.txt", "Users/Bob/own.txt", "Apart/Papers/bill.txt", "Apart/Papers/IDs/passport.txt")
    for f in (*kept[:3], "Apart/Trip/map.txt"):
        _file(f)

    def there_and_back(path):
        """The numbers of a folder's way into the Trash and of the one out of it again."""
        assert cl.post("/api/fs/trash", json={"folders": [path]}).json()["trashed"] == 1
        assert cl.post("/api/trash/restore", json={"paths": [cl.get("/api/moves").json()[0]["to_path"]]}).json()["paths"] == [path]
        return [m["id"] for m in cl.get("/api/moves").json()[1::-1]]

    def undo(who, m):
        return who.post(f"/api/moves/{m}/undo").status_code

    def there(*rels):
        return all(os.path.exists(os.path.join(_root(), r)) for r in rels)
    (_, papers), (gone, homes), (hers_gone, hers), (_, trip) = (there_and_back(p) for p in ("Apart/Papers", "Users", "Users/Ann", "Apart/Trip"))
    _file(kept[3])
    assert cl.post("/api/locked", json={"path": "Apart/Papers/IDs"}).status_code == 200
    assert [undo(who, m) for who, m in ((bob, papers), (cl, papers), (ann, homes), (bob, homes), (bob, hers), (ann, hers))] == [409, 409, 403, 403, 409, 409] and there(*kept)
    assert undo(bob, trip) == 200 and there("_to_delete/Apart/Trip/map.txt")            # that one may go
    # and out of the Trash: everybody's by the owner alone, somebody's own by themselves too
    assert undo(cl, homes) == 200 and not there("Users")
    assert undo(bob, gone) == 403 and undo(cl, gone) == 200 and there(*kept)
    assert undo(cl, hers) == 200 and undo(bob, hers_gone) == 409 and undo(ann, hers_gone) == 200 and there(*kept)


def test_a_folder_guessed_at_in_the_trash_gives_out_nothing_from_out_of_sight(cl):
    """What was deleted file by file lies in the Trash in folders like the ones it came from. Those aren't in the list, but
    asked for by its path one was put back as a whole, and what had been deleted from a folder that's locked with it."""
    _account(cl, "Bob")
    bob = _signin("Bob")
    ids = [_file("Apart/Papers/bill.txt"), _file("Apart/Papers/IDs/passport.txt")]
    _file("Apart/Old/IDs/visa.txt"), _file("Apart/Trip/map.txt")
    assert cl.post("/api/fs/trash", json={"item_ids": ids, "folders": ["Apart/Old", "Apart/Trip"]}).json()["trashed"] == 4
    for f in ("Apart/Papers/IDs", "Apart/Old/IDs"):
        os.makedirs(os.path.join(_root(), f), exist_ok=True)
        assert cl.post("/api/locked", json={"path": f}).status_code == 200

    def back(who, path):
        r = who.post("/api/trash/restore", json={"paths": [f"_to_delete/{path}"]})
        return r.json()["paths"] if r.status_code == 200 else r.status_code
    assert [back(bob, p) for p in ("Apart/Papers", "Apart/Papers/IDs", "Apart/Papers/IDs/passport.txt", "Apart")] == [404] * 4
    assert back(bob, "Apart/Old") == 400                                    # one that went in whole, before that was locked
    assert sorted(os.listdir(os.path.join(_root(), "Apart"))) == ["Old", "Papers"]
    # what the account may see where it was goes back as before, and the owner puts back everything
    assert back(bob, "Apart/Papers/bill.txt") == ["Apart/Papers/bill.txt"] and back(bob, "Apart/Trip") == ["Apart/Trip"]
    assert back(cl, "Apart/Papers/IDs/passport.txt") == ["Apart/Papers/IDs/passport.txt"]


# ---------------------------------------------------------------- told without being shown
def test_a_show_says_nothing_of_episodes_in_somebody_elses_private_folder(cl):
    """An episode in somebody's private folder isn't among those a show has for the others. But its page took the show's
    genres from that one, when it had more of them, and what the show is about from the folder it is in."""
    from onenas import db
    _account(cl, "Ann"), _account(cl, "Bob")
    hers, here = _file("Users/Ann/Tides/one.mkv"), _file("Apart/Tides/two.mkv")
    _file("Users/Ann/Tides/tvshow.nfo", b"<tvshow><plot>Filmed by us</plot></tvshow>")
    with db.connect() as c:
        for n, item_id, genres in ((1, hers, ["Drama", "Family"]), (2, here, ["Drama"])):
            c.execute("""INSERT INTO library (item_id, kind, path, title, series, season, episode, grp, genres)
                         SELECT id, 'episode', path, name, 'Tides', 1, %s, 'tides', %s FROM items WHERE id = %s""", (n, genres, item_id))

    def page(who):
        d = who.get("/api/library/shows/one", params={"id": here}).json()
        return [f["id"] for f in d["files"]], d["genres"], d["overview"]
    assert page(_signin("Bob")) == ([here], ["Drama"], None)
    assert page(_signin("Ann")) == page(cl) == ([hers, here], ["Drama", "Family"], "Filmed by us")


def test_no_spelling_is_offered_that_only_somebody_elses_files_have(cl):
    """When nothing is found, Search looks for the nearest word it knows, and says so. That word could be one that is
    in somebody's private files alone, or in the name of a picture the account hides."""
    from onenas import db, spell
    _account(cl, "Ann"), _account(cl, "Bob")
    teen = _account(cl, "Teen")
    assert cl.put(f"/api/accounts/{teen}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    _file("Users/Ann/diary.txt", text_content="the chrysanthemum festival"), _file("Apart/manual.txt", text_content="a thermostat for the hall")
    _photo("Apart/harbourside.jpg", sensitive=True)
    with db.connect() as c:
        while spell.index_words(c):
            pass
        c.execute("INSERT INTO search_words (word, ndoc) VALUES ('harbourside', 1) ON CONFLICT DO NOTHING")

    def offered(who):
        return [who.get("/api/search", params={"q": q}).json().get("corrected") for q in ("chrysanthemun", "thermostaat", "harbourslde")]
    assert offered(cl) == offered(_signin("Ann")) == ["chrysanthemum", "thermostat", "harbourside"]
    assert offered(_signin("Bob")) == [None, "thermostat", "harbourside"] and offered(_signin("Teen")) == [None, "thermostat", None]


def test_a_file_beside_the_private_folders_isnt_listed_for_those_who_cant_open_it(cl):
    """Users is where everybody's private folder is, and a file the owner puts there, beside them, can't be opened by the
    others. But Search and Browse listed it for them, with the words in it."""
    _account(cl, "Bob")
    bob = _signin("Bob")
    note, own = _file("Users/who gets what.txt", text_content="the silver goes to Ann"), _file("Users/Bob/polish.txt", text_content="for the silver")

    def listed(who):
        found = who.get("/api/search", params={"q": "silver"}).json()
        facets = who.get("/api/facets", params={"q": "silver"}).json()["category"]
        return sorted(r["id"] for r in found["results"]), found["total"], [x["n"] for x in facets], [f["id"] for f in who.get("/api/browse", params={"path": "Users"}).json()["files"]]
    assert bob.get(f"/api/items/{note}").status_code == 404 and bob.get(f"/api/items/{own}").status_code == 200
    assert listed(bob) == ([own], 1, [1], []) and listed(cl) == ([note, own], 2, [2], [note])


def test_whats_left_to_look_through_is_counted_of_what_the_account_may_see(cl, monkeypatch):
    """Status, People, Similar photos, the search in pictures and Recipes say how much there is still to look through, or
    how much was found. That was of everybody's files, for an account that can't see those too."""
    from onenas import config, db, pictures
    client(addons=("household", "recipes"))
    monkeypatch.setattr(config, "PICTURE_SEARCH", True), monkeypatch.setattr(pictures, "ready", lambda: True)
    _account(cl, "Ann"), _account(cl, "Bob")
    for who, n in (("Users/Ann", 1), ("Apart", 2)):
        for i in range(n):
            pic = _photo(f"{who}/{i}.jpg")
            _file(f"{who}/{i}.pdf"), _file(f"{who}/scan {i}.pdf", ocr_state="queued")
            with db.connect() as c:
                c.execute("INSERT INTO faces (item_id, box, embedding) VALUES (%s, '{0,0,1,1}', %s::vector)", (pic, str([0.1] * 128)))

    def told(who):
        st, faces = who.get("/api/intake").json(), who.get("/api/people").json()
        return {"queued": st["ocr"]["queued"], "unchecked": st["pdf_unchecked"], "faces": faces["faces"], "left": faces["left"],
                "similar": who.get("/api/similar").json()["still_checking"], "pictures": who.get("/api/pictures").json()["left"],
                "recipes": who.get("/api/recipes").json()["still_looking"]}
    everybodys = {"queued": 3, "unchecked": 3, "faces": 3, "left": 3, "similar": 3, "pictures": 3, "recipes": 9}
    assert told(cl) == told(_signin("Ann")) == everybodys
    assert told(_signin("Bob")) == {**dict.fromkeys(everybodys, 2), "recipes": 6}


def test_the_list_of_rules_names_no_private_folder_that_one_goes_by(cl):
    """The rules may be read by every account. One that files into a folder that isn't there for the account was left out,
    but not one for what is in such a folder, which has the folder's path for its pattern. (With a slash in it, a rule for
    "any" field means a folder too: no name of a file has one.)"""
    _account(cl, "Ann"), _account(cl, "Bob", "viewer")
    _file("Apart/IDs/passport.txt")
    by = [("path", "Users/Ann/Bills/"), ("path", "Apart/IDs/"), ("path", "Apart/Bills/"), ("path", "/Bills/"), ("any", "Users/Ann")]
    for field, pattern in by:
        assert cl.post("/api/rules", json={"name": "r", "field": field, "pattern": pattern, "add_tags": ["apart"]}).status_code == 200
    assert cl.post("/api/locked", json={"path": "Apart/IDs"}).status_code == 200

    def told(who):
        return [(r["field"], r["pattern"]) for r in who.get("/api/rules").json()]
    assert told(cl) == by and told(_signin("Ann")) == [by[0], *by[2:]] and told(_signin("Bob")) == by[2:4]


# ---------------------------------------------------------------- what stays apart
def test_nothing_is_filed_out_of_the_private_folder_of_an_account_thats_turned_off(cl):
    """Filing never takes a file out of somebody's private folder. With every account turned off for a while, Users counted
    as a folder like the others, and what was private lay where all could see it when they were turned on again."""
    from onenas import db, organize, reading
    ann = _account(cl, "Ann")
    for rel in ("Users/Ann/In/power.pdf", "Apart/In/power.pdf"):
        _file(rel, text_content="A power bill")
    rid = cl.post("/api/rules", json={"name": "r", "field": "name", "pattern": "power", "target_folder": "Apart/Bills"}).json()["id"]
    assert cl.put(f"/api/accounts/{ann}", json={"disabled": True}).status_code == 200
    assert cl.post(f"/api/rules/{rid}/apply").json()["suggested"] == 1
    assert [s["from_path"] for s in cl.get("/api/suggestions").json()] == ["Apart/In/power.pdf"]
    with db.connect() as c:
        told = reading._places(c, ["Apart/Bills", "Users", "Users/Ann/In"])
        assert told({"path": "Apart/In/power.pdf"}) == ["Apart/Bills"] and told({"path": "Users/Ann/In/power.pdf"}) == ["Users/Ann", "Users/Ann/In"]
        assert organize.allowed(c, "Users/Ann/In/power.pdf", "Users/Ann/Bills/power.pdf")
    # with no account at all it is a folder like the others
    assert cl.delete(f"/api/accounts/{ann}").status_code == 200
    with db.connect() as c:
        assert organize.allowed(c, "Users/Ann/In/power.pdf", "Apart/Bills/power.pdf")


def test_what_isnt_there_for_an_account_isnt_put_in_an_album_or_shared_by_it(cl):
    """An album took a picture that its maker hides, by its number, and showed it to whoever the album is shared with.
    And a locked folder, which no link can be made to, was shared with other accounts, who then saw it named."""
    bob, teen = _account(cl, "Bob"), _account(cl, "Teen")
    assert cl.put(f"/api/accounts/{teen}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    lake, party = _photo("Apart/lake.jpg"), _photo("Apart/party.jpg", sensitive=True)
    bobs, teens = _signin("Bob"), _signin("Teen")
    aid = teens.post("/api/albums", json={"name": "Summer", "items": [lake, party]}).json()["id"]
    assert teens.put(f"/api/albums/{aid}", json={"add": [party]}).json()["added"] == 0
    assert teens.put(f"/api/albums/{aid}/share", json={"users": [bob]}).status_code == 200
    assert [i["id"] for i in bobs.get(f"/api/albums/{aid}").json()["items"]] == [lake]
    _file("Apart/IDs/passport.txt")
    assert cl.post("/api/locked", json={"path": "Apart/IDs"}).status_code == 200
    for who in (cl, teens):
        r = who.post("/api/shared/folders", json={"path": "Apart/IDs", "users": [bob]})
        assert (r.status_code, r.json()["detail"]) == (400, "Locked folders can't be shared")
    assert bobs.get("/api/shared").json()["folders"] == [] and cl.post("/api/shared/folders", json={"path": "Apart", "users": [bob]}).status_code == 200


def test_a_picture_the_account_hides_isnt_the_one_thats_kept_for_one_it_sees(cl):
    """Similar photos puts the others in the Trash as long as the one that stays is there. Asked by its number, it took a
    picture the owner hides from the account for that one, so the last one the account could see was gone, and the answer
    said that there is such a picture. Duplicates looked, this didn't."""
    teen = _account(cl, "Teen")
    assert cl.put(f"/api/accounts/{teen}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    beach, party = _photo("Apart/beach.jpg"), _photo("Apart/party.jpg", "blue", sensitive=True)
    teens = _signin("Teen")
    r, never = (teens.post("/api/similar/keep", json={"keep": k, "remove": [beach]}) for k in (party, 987654321))
    assert (r.status_code, r.json()) == (never.status_code, never.json()) == (404, {"detail": "The photo to keep isn't there any more"})
    assert os.path.isfile(os.path.join(_root(), "Apart/beach.jpg"))
    assert cl.post("/api/similar/keep", json={"keep": party, "remove": [beach]}).json() == {"trashed": 1, "failed": []}
