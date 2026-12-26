"""Fixes to the add-ons' own server code: whose a booking or a recipe is once its document is gone, amounts typed with a
decimal comma, what the emergency binder writes into its folder, the numbers of files an account may not see, and
what is said of a download. Each test here failed before its fix."""
import glob
import html
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
from datetime import date

import pytest

from conftest import ROOT, TEST_PASSWORD
from test_fixes_y5 import BINDER, COPIES, _entry, _file, _full, _nas, _ok, _read, _rows, _saved, _tree, _write

PAGE = f"{BINDER}/{BINDER}.html"


@pytest.fixture()
def bd(tmp_path, monkeypatch):
    return _nas(tmp_path, monkeypatch, "binder")


@pytest.fixture()
def ad(tmp_path, monkeypatch):
    monkeypatch.setenv("CACHE_DIR", str(tmp_path / "cache"))
    return _nas(tmp_path, monkeypatch, "travel", "recipes", "rentals", "vehicles", "household", "business", "taxes")


def _account(cl, name, role="editor"):
    """An account of that name, signed in: a browser of its own."""
    from fastapi.testclient import TestClient
    from onenas import api, auth
    if name not in [a["name"] for a in _ok(cl.get("/api/accounts"))]:
        _ok(cl.post("/api/accounts", json={"name": name, "role": role, "folders": [], "password": TEST_PASSWORD}))
    auth.reset_limits()
    who = TestClient(api.app, raise_server_exceptions=False)
    _ok(who.post("/api/login", json={"name": name, "password": TEST_PASSWORD}))
    return who


def _do(sql, *args):
    from onenas import db
    with db.connect() as c:
        return c.execute(sql, args)


# ---------------------------------------------------------------- whose a booking or a recipe is, once its document is gone
def _made_of(who, folder):
    """A trip's booking and a recipe that were made of two files in this folder. The files, and their trip."""
    doc = _file(f"{folder}/Clinic Berlin admission.pdf", title="Admission to the Berlin clinic")
    rec = _file(f"{folder}/Diet for ulcers.txt", title="Diet for ulcers")
    trip = _ok(who.post("/api/trips", json={"name": "Berlin", "destination": "Berlin"}))["id"]
    _ok(who.post(f"/api/trips/{trip}/bookings", json={"item_id": doc, "kind": "other", "confirmation": "ABC123", "notes": "bring the X-rays"}))
    _do("INSERT INTO recipes (item_id, title, ingredients, steps) VALUES (%s, 'Diet for ulcers', ARRAY['oats'], 'As the doctor said')", rec)
    _do("INSERT INTO meal_plan (day, slot, recipe_id) SELECT current_date, 'dinner', id FROM recipes")
    return doc, rec, trip


def _shown(who, trip):
    """What this account gets of the two, wherever they're named."""
    page, plan = _ok(who.get(f"/api/trips/{trip}")), _ok(who.get(f"/api/meal-plan?start={date.today()}"))
    booked = [b["title"] for g in page["groups"] for b in g["bookings"]]
    known = [r["title"] for r in _ok(who.get("/api/recipes"))["recipes"]]
    planned = [m["title"] for d in plan["days"] for m in d["meals"].values() if m]
    rid = _rows("SELECT id FROM recipes")[0]["id"]
    assert [t["bookings"] for t in _ok(who.get("/api/trips"))] == [len(booked)] and planned == known
    assert (who.get(f"/api/recipes/{rid}").status_code == 200) == bool(known)
    return booked + known


ALL = ["Admission to the Berlin clinic", "Diet for ulcers"]


@pytest.mark.parametrize("how", ["trash", "folder", "network"])
def test_what_was_made_of_a_private_document_stays_private_when_that_goes(ad, how):
    """Dad's booking, with its notes, and a recipe from his papers were shown to everybody once he had deleted them."""
    from onenas import db, scanner
    dad, kid = _account(ad, "Dad"), _account(ad, "Kid")
    doc, rec, trip = _made_of(dad, "Users/Dad/Health")
    assert (_shown(dad, trip), _shown(ad, trip), _shown(kid, trip)) == (ALL, ALL, [])
    if how == "trash":
        assert _ok(dad.post("/api/fs/trash", json={"item_ids": [doc, rec]}))["trashed"] == 2
    elif how == "folder":
        assert _ok(dad.post("/api/fs/trash", json={"folders": ["Users/Dad/Health"]}))["trashed"] == 1
    else:
        _write("Users/Dad/other.txt", b"so that the folder isn't empty all at once")
        for f in ("Clinic Berlin admission.pdf", "Diet for ulcers.txt"):
            os.unlink(_full(f"Users/Dad/Health/{f}"))
        with db.connect() as c:
            scanner.scan(c)
    assert _rows("SELECT id FROM items WHERE id = ANY(%s)", [doc, rec]) == []
    assert (_shown(dad, trip), _shown(ad, trip), _shown(kid, trip)) == (ALL, ALL, [])
    # nor can the other account change or delete what it isn't shown, by its number
    b, r = (_rows(f"SELECT id FROM {t}")[0]["id"] for t in ("travel_bookings", "recipes"))
    assert kid.put(f"/api/trip-bookings/{b}", json={"notes": "x"}).status_code == 404 == kid.put(f"/api/recipes/{r}", json={"notes": "x"}).status_code
    kid.delete(f"/api/trip-bookings/{b}"), kid.delete(f"/api/recipes/{r}")
    assert _shown(dad, trip) == ALL
    if how == "network":
        return
    # back from the Trash it's as it was, and once Dad has put the files where everybody may see them, everybody does
    _ok(dad.post("/api/trash/restore", json={"paths": [f["path"] for f in _ok(dad.get("/api/trash"))["items"]]}))
    assert (_shown(dad, trip), _shown(kid, trip)) == (ALL, [])
    os.makedirs(_full("Family"))
    assert _ok(dad.post("/api/fs/move", json={"item_ids": [doc, rec], "to": "Family"}))["moved"] == 2
    assert _shown(kid, trip) == ALL
    _ok(ad.post("/api/fs/trash", json={"item_ids": [doc, rec]}))
    assert (_shown(dad, trip), _shown(kid, trip)) == (ALL, ALL)


def test_what_was_made_of_a_marked_picture_stays_hidden_when_that_goes(ad):
    kid = _account(ad, "Kid")
    uid = next(a["id"] for a in _ok(ad.get("/api/accounts")) if a["name"] == "Kid")
    _ok(ad.put(f"/api/accounts/{uid}/prefs", json={"locked": {"photos.sensitive": "hide"}}))
    doc, rec, trip = _made_of(ad, "Shared")
    assert _shown(kid, trip) == ALL
    _do("UPDATE items SET sensitive = true")
    assert _shown(kid, trip) == []
    _ok(ad.post("/api/fs/trash", json={"item_ids": [doc, rec]}))
    assert (_shown(kid, trip), _shown(ad, trip)) == ([], ALL)


def test_what_was_made_of_a_file_thats_in_a_locked_folder_now_is_the_owners(ad):
    """OneNAS forgets the files of a folder that gets locked: to the others it isn't there. Their booking was."""
    kid = _account(ad, "Kid")
    _, _, trip = _made_of(ad, "Papers/Health")
    assert _shown(kid, trip) == ALL
    _ok(ad.post("/api/locked", json={"path": "Papers"}))
    assert (_shown(kid, trip), _shown(ad, trip)) == ([], ALL)
    _ok(ad.post("/api/locked/remove", json={"path": "Papers", "password": TEST_PASSWORD}))
    assert _shown(kid, trip) == ALL


def test_what_was_made_of_a_private_document_follows_its_folders_new_name(ad):
    dad = _account(ad, "Dad")
    doc, rec, trip = _made_of(dad, "Users/Dad")
    _ok(dad.post("/api/fs/trash", json={"item_ids": [doc, rec]}))
    uid = next(a["id"] for a in _ok(ad.get("/api/accounts")) if a["name"] == "Dad")
    _ok(ad.put(f"/api/accounts/{uid}", json={"name": "Papa"}))
    assert _shown(_account(ad, "Papa"), trip) == ALL and _shown(_account(ad, "Dad"), trip) == []


def test_what_was_made_of_a_private_document_stays_private_when_folders_changed_names_in_a_restore(ad):
    """On the new NAS B is C and A is B. B's files leave for a stand-in place first, and those that C has too are forgotten there."""
    from onenas import db, scanner
    dad, kid = _account(ad, "Dad"), _account(ad, "Kid")
    doc, rec, trip = _made_of(dad, "Users/Dad/B")
    for r in _rows("SELECT name FROM items WHERE id = ANY(%s)", [doc, rec]):
        _file(f"Users/Dad/C/{r['name']}", b"the one that's in C already")
    _file("Users/Dad/A/else.txt")
    with db.connect() as c:
        scanner.scan(c)
        shutil.rmtree(_full("Users/Dad/B"))
        os.rename(_full("Users/Dad/A"), _full("Users/Dad/B"))
        db.set_state(c, "move_waiting", "1")
    _ok(ad.post("/api/move/folder", json={"pairs": [{"from": "Users/Dad/A", "to": "Users/Dad/B"}, {"from": "Users/Dad/B", "to": "Users/Dad/C"}]}))
    assert _rows("SELECT id FROM items WHERE id = ANY(%s)", [doc, rec]) == []
    assert {r["path"] for r in _rows("SELECT path FROM gone_files")} == {"Users/Dad/B/Clinic Berlin admission.pdf", "Users/Dad/B/Diet for ulcers.txt"}
    assert (_shown(dad, trip), _shown(ad, trip), _shown(kid, trip)) == (ALL, ALL, [])


def test_what_was_made_of_files_in_a_locked_folder_stays_the_owners_when_that_is_elsewhere_after_a_restore(ad):
    """It goes by where the files were and by what's locked now: the two have to go on naming the same folder."""
    from onenas import db
    kid = _account(ad, "Kid")
    doc, rec, trip = _made_of(ad, "Family/Secret")
    _file("Family/else.txt")
    _ok(ad.post("/api/locked", json={"path": "Family/Secret"}))
    assert (_shown(ad, trip), _shown(kid, trip)) == (ALL, [])
    os.rename(_full("Family"), _full("Household"))
    with db.connect() as c:
        db.set_state(c, "move_waiting", "1")
    _ok(ad.post("/api/move/folder", json={"from": "Family", "to": "Household"}))
    assert (_shown(ad, trip), _shown(kid, trip)) == (ALL, [])


def test_documents_that_went_before_the_update_are_known_as_far_as_the_trash_knows_them(ad):
    """What's in the Trash says where it was, and so does the line in History of what went through it."""
    from onenas import addons, db
    kid = _account(ad, "Kid")
    doc, rec, trip = _made_of(ad, "Users/Dad")
    with db.connect() as c:             # an older OneNAS, that kept nothing about them
        for t in ("recipes", "travel_bookings"):
            c.execute(f"DROP TRIGGER {t}_gone_trg ON items")
    _ok(ad.post("/api/fs/trash", json={"item_ids": [doc, rec]}))
    _do("DELETE FROM trash_kept WHERE item_id = %s", rec)       # and the Trash was emptied of this one
    assert _rows("SELECT * FROM gone_files") == []
    for _ in range(2):                  # each start
        for x in ("recipes", "travel"):
            addons.make_tables(addons.LOADED[x])
    assert (_shown(kid, trip), _shown(ad, trip)) == ([], ALL)
    assert {r["path"] for r in _rows("SELECT path FROM gone_files")} == {"Users/Dad/Clinic Berlin admission.pdf", "Users/Dad/Diet for ulcers.txt"}


def test_files_can_go_when_an_addon_was_removed_with_its_data(ad):
    doc = _file("Papers/a.pdf")
    _ok(ad.request("DELETE", "/api/addons/recipes", json={"delete_data": True}))
    assert _rows("SELECT to_regclass('recipes') AS t")[0]["t"] is None
    assert _ok(ad.post("/api/fs/trash", json={"item_ids": [doc]}))["trashed"] == 1 and _rows("SELECT id FROM items") == []


# ---------------------------------------------------------------- amounts
READ_AS = {"12,50": "12.50", "0,99": "0.99", "1.234,50": "1234.50", "1.234.567,89": "1234567.89", "12,5": "12.5", "-12,50": "-12.50", "\u22123,20": "-3.20",
           "12,50 €": "12.50", "0,125": "0.125", "1.234.567": "1234567", "1 234,50": "1234.50", "1\u202f234,50": "1234.50", "1'234.50": "1234.50", "CHF": None,
           "1 234,567": "1234.567", "1'234'567": "1234567", "-12,50 €": "-12.50", "€ -12,50": "-12.50", "- 45": "-45",
           # twelve and a half to those who write it so, and never 1250
           "12€50": None, "12'50": None, "12\u201950": None, "12$50": None, "12 50": None, "1 23": None,
           # as before
           "$1,234.50": "1234.50", "1,234": "1234", "1,234,567": "1234567", "12.50": "12.50", "1.234": "1.234", "12": "12", ".5": "0.5", "12.": "12", "12,": "12",
           "$ 1,00,000.00": "100000.00", "+5": "5", "(12.50)": None, "abc": None, "$": None, "1.2.3": None, "12,50,": None, "1,2345,6": None, "12.50.": None, "nan": None, "1e5": None}


@pytest.mark.parametrize("typed, meant", READ_AS.items())
def test_a_number_is_read_as_it_was_typed(typed, meant):
    from onenas import addon_kit, reading
    if meant is None:
        with pytest.raises(ValueError):
            addon_kit.typed_number(typed)
        assert reading.as_amount(typed) is None
    else:
        assert addon_kit.typed_number(typed) == meant and reading.as_amount(typed) == round(float(meant), 2)


def test_the_add_ons_kit_can_be_the_first_thing_that_is_loaded():
    """Reading takes it for its amounts, and it takes reading along: which of the two came first decided whether an add-on loaded."""
    r = subprocess.run([sys.executable, "-c", "from onenas.addon_kit import money; print(money('12,50'))"], cwd=f"{ROOT}/app", capture_output=True, text=True, timeout=120)
    assert (r.stdout.strip(), r.returncode) == ("12.50", 0), r.stderr


def test_numbers_that_arent_typed_stay_what_they_are():
    from onenas import addon_kit, reading
    assert [reading.as_amount(v) for v in (12.5, 1234, 0, 1e-05, 1234.567, float("nan"), 1e12, None, "", True)] == [12.5, 1234.0, 0.0, 0.0, 1234.57, None, None, None, None, None]
    assert [addon_kit.number(v, whole=False) for v in (12.5, 7, "12,5", "1,234")] == [12.5, 7, 12.5, 1234] and addon_kit.number("45,000") == 45000


def test_an_amount_with_a_decimal_comma_isnt_a_hundred_times_as_much(ad):
    """On many phones the comma is the only mark on the number keys. "12,50" was saved as 1250, everywhere, without a word."""
    doc = _file("Docs/bill.pdf")
    assert _ok(ad.patch(f"/api/items/{doc}", json={"amount": "12,50"}))["amount"] == 12.5
    assert _ok(ad.patch(f"/api/items/{doc}", json={"amount": "1.234,50"}))["amount"] == 1234.5
    assert ad.patch(f"/api/items/{doc}", json={"amount": "12,50,"}).status_code == 400 and _rows("SELECT amount FROM items")[0]["amount"] == 1234.5
    assert float(_ok(ad.post("/api/business/invoices", json={"amount": "12,50"}))["amount"]) == 12.5
    assert _ok(ad.post("/api/business/mileage", json={"miles": "12,5"}))["miles"] == 12.5
    pid = _ok(ad.post("/api/properties", json={"name": "House", "address": "1 Main St"}))["id"]
    unit = _ok(ad.post(f"/api/properties/{pid}/units", json={"name": "A", "rent": "950,00", "deposit": "1.900,00"}))
    assert (float(unit["rent"]), float(unit["deposit"])) == (950, 1900)
    r = ad.put(f"/api/units/{unit['id']}", json={"rent": "a lot"})
    assert (r.status_code, r.json()["detail"]) == (400, "rent isn't an amount")
    car = _ok(ad.post("/api/vehicles", json={"name": "Car"}))["id"]
    assert float(_ok(ad.post(f"/api/vehicles/{car}/service", json={"what": "Oil", "cost": "89,90"}))["cost"]) == 89.9
    _ok(ad.post("/api/inventory", json={"name": "Camera", "price": "1.299,00"}))
    assert _ok(ad.get("/api/inventory"))["total"] == 1299


def test_a_banks_export_with_decimal_commas_is_read_right(ad):
    from addon_rentals import bank
    assert [str(bank._amount(v)) for v in ("-12,50", "1.234,56", "(45,00)", "$1,234.50", "(45.00)", "", "n/a")] == ["-12.50", "1234.56", "-45.00", "1234.50", "-45.00", "None", "None"]
    # money out, as a spreadsheet writes it: a line whose amount can't be read is left out, without a word
    assert [str(bank._amount(v)) for v in ("$(45.00)", "$ (1,234.50)", "($45.00)", "\u20ac(45,00)", "( 45.00 )", "-$1 234.50")] == ["-45.00", "-1234.50", "-45.00", "-45.00", "-45.00", "-1234.50"]


# ---------------------------------------------------------------- the numbers of files an account may not see
def test_a_units_lease_is_a_file_the_account_may_see(ad):
    """Mom could save the number of Dad's private paper as a unit's lease, or of a file there isn't."""
    mom = _account(ad, "Mom")
    dads, shared = _file("Users/Dad/lease.pdf"), _file("House/lease.pdf")
    pid = _ok(ad.post("/api/properties", json={"name": "House", "address": "1 Main St"}))["id"]
    units = f"/api/properties/{pid}/units"
    for n in (dads, 987654321):
        r = mom.post(units, json={"name": "A", "lease_item_id": n})
        assert (r.status_code, r.json()["detail"]) == (404, "No such lease")
    uid = _ok(mom.post(units, json={"name": "A", "lease_item_id": shared}))["id"]
    assert mom.put(f"/api/units/{uid}", json={"lease_item_id": dads}).status_code == 404
    # the lease that Dad's own account, or the owner, gave the unit isn't named to her, and it stays when she saves the unit
    _ok(ad.put(f"/api/units/{uid}", json={"lease_item_id": dads, "lease_end": str(date.today())}))
    r = _ok(mom.put(f"/api/units/{uid}", json={"rent": "900", "lease_item_id": dads}))
    assert (r["lease_item_id"], float(r["rent"])) == (None, 900) and _ok(mom.put(f"/api/units/{uid}", json={"rent": "950"}))["lease_item_id"] is None
    assert _ok(mom.get(units))["units"][0]["lease_item_id"] is None and _ok(ad.get(units))["units"][0]["lease_item_id"] == dads
    ends = [d for d in _ok(mom.get("/api/deadlines")) if d["source"] == "lease"]
    assert len(ends) == 1 and not ends[0].get("file_id")


def test_changing_a_service_doesnt_give_away_the_number_of_a_hidden_receipt(ad):
    mom, bill = _account(ad, "Mom"), _file("Users/Dad/garage bill.pdf")
    car = _ok(ad.post("/api/vehicles", json={"name": "Car"}))["id"]
    sid = _ok(ad.post(f"/api/vehicles/{car}/service", json={"what": "Oil", "item_id": bill}))["id"]
    r = _ok(mom.put(f"/api/vehicle-service/{sid}", json={"what": "Oil and filter"}))
    assert (r["what"], r["item_id"]) == ("Oil and filter", None)
    assert _ok(ad.put(f"/api/vehicle-service/{sid}", json={"shop": "Joe's"}))["item_id"] == bill


# ---------------------------------------------------------------- the emergency binder
def _opened(page):
    """What a browser opens for each document's link in the saved page. None: nothing."""
    out = []
    for href in re.findall(r'<a href="([^"]+)"', page):
        u = urllib.parse.urlsplit(urllib.parse.urljoin("file:///nas/Emergency%20binder/Emergency%20binder.html", html.unescape(href)))
        rel = urllib.parse.unquote(u.path).removeprefix("/nas/")
        out.append(_read(rel) if os.path.isfile(_full(rel)) else None)
    return out


@pytest.mark.parametrize("name", ["Policy #4821 100%.pdf", "Deed%20of%20house.pdf", "50%25 off.pdf", "Mom & Dad's.pdf", "Führerschein – Kopie.pdf", "plain.pdf"])
def test_the_binders_page_opens_a_document_whatever_its_name(bd, name):
    """A "#" ends an address, and "%20" is a blank in one: such a document was in the folder, and its link opened nothing."""
    _entry(bd, "insurance", "The policy", _file(f"Papers/{name}", b"%PDF the policy"))
    n, page = _saved(bd)
    assert n == 1 and _opened(page) == [b"%PDF the policy"] and _tree(COPIES) == [f"Insurance - {name}"]


def test_a_document_with_a_very_long_name_keeps_its_ending_in_the_binder(bd):
    long = "Homeowners insurance policy renewal declaration page with all the endorsements and the schedule of personal property for 2025 and 2026"
    ids = [_file(f"Papers/{n}", b"%PDF " + n.encode()) for n in (f"{long}.pdf", f"Another {long}. And some more, no ending", "\u4fdd\u967a\u8a3c\u5238" * 20 + ".pdf")]
    for i in ids:
        _entry(bd, "insurance", "The policy", i)
    assert _saved(bd)[0] == 3 and _opened(_read(PAGE).decode()) == [_read(r["path"]) for r in _rows("SELECT path FROM items ORDER BY id")]
    made = _tree(COPIES)
    assert sum(n.endswith(".pdf") for n in made) == 2 and all(len(n.removeprefix("Insurance - ")) <= 120 and len(n.encode()) <= 255 for n in made)
    # the copy that an earlier OneNAS made of it, without the ending, is the binder's own: it goes to the Trash
    cut = f"Insurance - {long[:120]}"
    _write(f"{COPIES}/{cut}", b"%PDF as it was cut")
    st = os.stat(_full(f"{COPIES}/{cut}"))
    was = json.loads(_rows("SELECT value FROM state WHERE key = 'binder_copies'")[0]["value"])
    _do("UPDATE state SET value = %s WHERE key = 'binder_copies'", json.dumps({**was, cut: [ids[0], st.st_size, st.st_mtime]}))
    _saved(bd)
    assert _tree(COPIES) == made and [r["from_path"] for r in _rows("SELECT from_path FROM moves")] == [f"{COPIES}/{cut}"]


def test_the_copies_from_before_there_was_a_list_are_found_by_either_kind_of_link(bd):
    """The first save after an update goes by the links of the page: those are written into it as addresses since."""
    for old in (True, False):
        doc = _file(f"Papers/Policy #{old}.pdf", b"%PDF the policy")
        eid = _entry(bd, "insurance", "The policy", doc)
        _, page = _saved(bd)
        if old:                         # the page as it was written before, the names as they are
            _write(PAGE, re.sub(r'href="([^"]+)"', lambda m: f'href="{urllib.parse.unquote(m[1])}"', page).encode())
        _do("DELETE FROM state WHERE key LIKE 'binder%%'")
        _write(f"Papers/Policy #{old}.pdf", b"%PDF another policy by now")
        _do("UPDATE items SET name = 'Policy, new.pdf', path = 'Papers/Policy, new.pdf' WHERE id = %s", doc)
        os.rename(_full(f"Papers/Policy #{old}.pdf"), _full("Papers/Policy, new.pdf"))
        _saved(bd)
        assert _tree(COPIES) == ["Insurance - Policy, new.pdf"], old
        _ok(bd.delete(f"/api/binder/{eid}")), _do("DELETE FROM items"), os.unlink(_full("Papers/Policy, new.pdf"))


def _by_hand():
    """Somebody writes a line into the saved page."""
    note = _read(PAGE) + b"<p>MY OWN NOTE: the combination is with aunt Anna</p>"
    _write(PAGE, note)
    return note


def _said(bd):
    return next(a["detail"] for a in _ok(bd.get("/api/activity"))["rows"] if a["detail"].startswith("Saved the emergency binder"))


def test_what_somebody_wrote_into_the_binders_page_is_kept(bd):
    """The next "Save to the NAS" wrote over it: it was in no file, no earlier version and not in the Trash."""
    from onenas import config, db, scanner
    _entry(bd, "places", "The safe")
    _saved(bd)
    with db.connect() as c:
        scanner.scan(c)
    item = _rows("SELECT id FROM items WHERE path = %s", PAGE)[0]["id"]
    note = _by_hand()
    r = _ok(bd.post("/api/binder/save"))
    assert r["changed_page"] == "is kept as an earlier version of it" and _said(bd).endswith("Somebody had changed the page since the last save: that one is kept as an earlier version of it")
    assert b"MY OWN NOTE" not in _read(PAGE) and _rows("SELECT id FROM items WHERE path = %s", PAGE) == [{"id": item}]
    kept = _ok(bd.get(f"/api/items/{item}/versions"))
    assert len(kept) == 1 and bd.get(f"/api/items/{item}/versions/{kept[0]['id']}/file").content == note
    with db.connect() as c:                         # which read the page anew
        scanner.scan(c)
    assert _ok(bd.get(f"/api/items/{item}"))["versions"] == 2       # that one and the page as it is: from two on the web app lists them
    # nobody has changed it since: it's only replaced
    for _ in range(3):
        assert "changed_page" not in _ok(bd.post("/api/binder/save"))
    assert "Somebody" not in _said(bd) and len(_ok(bd.get(f"/api/items/{item}/versions"))) == 1 and _rows("SELECT * FROM moves") == []
    assert not [f for f in _tree() if f.startswith("_to_delete")] and config.VERSIONS_KEEP > 1


def test_a_binders_page_that_no_scan_has_seen_goes_to_the_trash_when_its_changed(bd):
    _entry(bd, "places", "The safe")
    _saved(bd)
    note = _by_hand()
    assert _ok(bd.post("/api/binder/save"))["changed_page"] == "went to the Trash"
    assert [_read(f) for f in _tree() if f.startswith("_to_delete")] == [note] and b"MY OWN NOTE" not in _read(PAGE)


def test_a_changed_page_in_a_locked_folder_stays_beside_the_new_one(bd):
    _entry(bd, "places", "The safe")
    _saved(bd)
    note = _by_hand()
    _ok(bd.post("/api/locked", json={"path": BINDER}))
    said = _ok(bd.post("/api/binder/save"))["changed_page"]
    beside = [f for f in _tree(BINDER) if f != f"{BINDER}.html"]
    assert len(beside) == 1 and said == f"is beside it, as {beside[0]}" and _read(f"{BINDER}/{beside[0]}") == note and b"MY OWN NOTE" not in _read(PAGE)


def test_a_changed_page_that_cant_be_kept_isnt_written_over(bd, monkeypatch):
    """Not in the versions, not in the Trash and not beside it (the disk is full): then it stays, and nothing half done with it."""
    from fastapi.testclient import TestClient
    from onenas import api, organize
    _entry(bd, "places", "The safe")
    _saved(bd)
    note = _by_hand()

    def full(*a, **k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(organize, "trash", full)
    monkeypatch.setattr(organize, "place", full)
    quiet = TestClient(api.app, raise_server_exceptions=False)
    quiet.cookies.update(bd.cookies)
    assert quiet.post("/api/binder/save").status_code == 500
    assert _read(PAGE) == note and sorted(os.listdir(_full(BINDER))) == ["Documents", f"{BINDER}.html"]


def test_a_page_from_before_this_was_noted_is_kept_once_without_a_word(bd):
    _entry(bd, "places", "The safe")
    _saved(bd)
    note = _by_hand()
    _do("DELETE FROM state WHERE key = 'binder_page'")
    assert "changed_page" not in _ok(bd.post("/api/binder/save")) and "Somebody" not in _said(bd)
    assert [_read(f) for f in _tree() if f.startswith("_to_delete")] == [note]
    _saved(bd)
    assert len([f for f in _tree() if f.startswith("_to_delete")]) == 1


# ---------------------------------------------------------------- the document editor, Activity and downloads
@pytest.mark.parametrize("how", ["gone", "an error page"])
def test_a_copy_the_editor_made_but_cant_hand_over_is_said_in_words(tmp_path, monkeypatch, how):
    import requests
    from fastapi.testclient import TestClient
    from onenas import api
    cl = _nas(tmp_path, monkeypatch, "docedit")
    from addon_docedit import docedit

    class Said:
        def json(self):
            return {"fileUrl": "http://x/office/cache/files/out.docx", "endConvert": True}

    def fetched(*a, **k):
        if how == "gone":
            raise requests.ConnectionError("the editor's server went away")
        r = requests.Response()
        r.status_code, r._content = 404, b"<h1>Not found</h1>"
        return r
    monkeypatch.setattr(docedit.requests, "post", lambda *a, **k: Said())
    monkeypatch.setattr(docedit.requests, "get", fetched)
    quiet = TestClient(api.app, raise_server_exceptions=False)
    quiet.cookies.update(cl.cookies)
    r = quiet.post(f"/api/docedit/convert/{_file('Docs/old.doc', b'an old document')}")
    assert r.status_code == 502 and r.json()["detail"].startswith("The editor couldn't convert it") and _tree("Docs") == ["old.doc"]


def test_every_kind_of_line_in_activity_can_be_asked_for():
    """What the document editor changed was written down, and none of the choices on the page found it."""
    from onenas import activity
    code = [open(f, encoding="utf-8").read() for d in ("app/onenas", "addons") for f in glob.glob(f"{ROOT}/{d}/**/*.py", recursive=True)]
    written = {k for t in code for k in re.findall(r"activity\.log\(\s*[\"'](\w+)[\"']", t)}
    page = open(f"{ROOT}/app/web/src/security.ts", encoding="utf-8").read()
    choices = {k for ks in re.findall(r'\["([\w,]*)", "', re.search(r"ACT_KINDS.*?;\n", page, re.S)[0]) for k in ks.split(",") if k}
    named = set(re.findall(r'(\w+): "', re.search(r"ACT_LABEL.*?;\n", page, re.S)[0]))
    assert "edit" in written and written <= set(activity.KINDS) == choices == named


def test_a_download_isnt_kept_by_the_browser(ad):
    """The zip for the taxes and the lists for the insurance said nothing about it: on a computer that several people use
    they stayed in the browser's store. Pictures are for days in there, as before."""
    pid = _ok(ad.post("/api/properties", json={"name": "Oak", "keywords": ["12 Oak St"]}))["id"]
    _ok(ad.post("/api/inventory", json={"name": "Camera", "price": 100}))
    bill = _file("Docs/12 Oak St bill.pdf", b"%PDF", title="Bill for 12 Oak St", doc_date="2025-02-03", amount=5, doc_type="tax", text_content="12 Oak St")
    got = {}
    for url in ("/api/taxes/2025/zip", f"/api/properties/{pid}/export?year=2025", f"/api/properties/{pid}/report?year=2025&format=csv", "/api/inventory/export.csv",
                "/api/inventory/claim.zip", "/api/business/report.csv?year=2025", "/api/recipes"):
        r = ad.get(url)
        got[url] = (r.status_code, r.headers["content-type"].split(";")[0], r.headers.get("cache-control"))
    assert {v for v in got.values()} == {(200, k, "no-store") for k in ("application/zip", "text/csv", "application/json")}, got
    assert ad.get(f"/api/file/{bill}").headers["cache-control"] == "private, no-cache"
