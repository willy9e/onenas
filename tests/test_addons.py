"""Add-ons: the core works without them; adding one (from GitHub, checked file by file) turns on
its pages, permissions and Coming up dates; removing keeps or deletes its data; a NAS that
already has rentals or inventory data gets those add-ons when it updates."""
import json
import os
import shutil
from datetime import date, timedelta

import pytest

from conftest import GH_ADDONS, client, reset_db


@pytest.fixture()
def bare():
    reset_db()
    from onenas import config
    shutil.rmtree(config.env("ADDONS_DIR"), ignore_errors=True)
    return client(addons=())


def test_core_without_addons(bare):
    cl = bare
    assert cl.get("/api/config").json()["addons"] == []
    for path in ("/api/properties", "/api/taxes/2025", "/api/inventory", "/api/bank"):
        r = cl.get(path)
        assert r.status_code == 404, path
    assert cl.get("/addons/rentals/web.js").status_code == 404
    assert cl.get("/api/deadlines").status_code == 200           # Coming up is the core's
    x = cl.get("/api/addons").json()
    assert {"rentals", "taxes", "household", "vehicles", "recipes"} <= {e["id"] for e in x["addons"]} and not any(e["installed"] for e in x["addons"])
    assert x["error"] == "" and x["pending"] == []
    # the settings file still works with no properties table
    from onenas import configbackup, db
    with db.connect() as c:
        assert configbackup.gather(c)[0]["properties"] == []


def test_add_use_remove(bare, monkeypatch):
    cl = bare
    monkeypatch.delenv("ONENAS_ADDONS_SRC")                  # from the (fake) GitHub, like a NAS
    GH_ADDONS.update(tag=True, tamper="")
    from onenas import config, addons
    addons._catalog = (0.0, [], "")
    x = cl.post("/api/addons/household").json()
    inv = next(e for e in x["addons"] if e["id"] == "household")
    assert inv["installed"] and inv["running"] and inv["problem"] == ""
    assert [e["id"] for e in cl.get("/api/config").json()["addons"]] == ["household"]
    js = cl.get("/addons/household/web.js")
    assert js.status_code == 200 and "javascript" in js.headers["content-type"] and "OneNAS" in js.text
    # its pages and its dates in Coming up
    soon = (date.today() + timedelta(days=20)).isoformat()
    it = cl.post("/api/inventory", json={"name": "Dishwasher", "warranty_until": soon}).json()
    due = [d for d in cl.get("/api/deadlines").json() if d.get("inventory_id") == it["id"]]
    assert due and due[0]["link"] == "#/inventory" and due[0]["icon"] == "box" and due[0]["source"] == "inventory"
    # removed: pages off, data kept; added back: there again
    cl.request("DELETE", "/api/addons/household", json={})
    assert cl.get("/api/inventory").status_code == 404 and not os.path.exists(os.path.join(config.env("ADDONS_DIR"), "household"))
    assert not [d for d in cl.get("/api/deadlines").json() if d.get("inventory_id")]
    cl.post("/api/addons/household")
    assert [i["name"] for i in cl.get("/api/inventory").json()["items"]] == ["Dishwasher"]
    # removed with its data: the table goes
    cl.request("DELETE", "/api/addons/household", json={"delete_data": True})
    from onenas import db
    with db.connect() as c:
        assert c.execute("SELECT to_regclass('inventory') AS t").fetchone()["t"] is None
    assert cl.post("/api/addons/nope").status_code == 404
    assert cl.post("/api/addons/BAD..").status_code in (400, 404)


def test_downloads_are_checked(bare, monkeypatch):
    cl = bare
    monkeypatch.delenv("ONENAS_ADDONS_SRC")
    from onenas import config, addons
    # a file that doesn't match its checksum: nothing is added
    GH_ADDONS.update(tag=True, tamper="web.js")
    r = cl.post("/api/addons/taxes")
    assert r.status_code == 502 and "checksum" in r.json()["detail"]
    assert "taxes" not in addons.installed(max_age=0) and not os.path.exists(os.path.join(config.env("ADDONS_DIR"), "taxes"))
    # no tag for this version yet: the branch's newest commit, when it's still this version
    GH_ADDONS.update(tag=False, tamper="")
    assert cl.post("/api/addons/taxes").status_code == 200
    cl.request("DELETE", "/api/addons/taxes", json={})
    # GitHub has moved on to a newer OneNAS: update first
    GH_ADDONS.update(index_version="9.9.9")
    r = cl.post("/api/addons/taxes")
    assert r.status_code == 409 and "Update OneNAS" in r.json()["detail"]
    addons._catalog = (0.0, [], "")
    lst = cl.get("/api/addons?fresh=1").json()
    assert "Update OneNAS" in lst["error"]
    GH_ADDONS.update(tag=True, tamper="", index_version="")


def test_update_fetches_matching_files_and_old_ones_dont_load(bare):
    cl = bare
    from onenas import config, db, addons
    cl.post("/api/addons/taxes")
    man = os.path.join(config.env("ADDONS_DIR"), "taxes", "addon.json")
    m = json.load(open(man)); m["version"] = "0.0.1"; json.dump(m, open(man, "w"))
    with db.connect() as c:
        addons.sync(c)                     # what the web container does when it starts after an update
    assert json.load(open(man))["version"] == addons.__version__
    assert cl.get("/api/taxes/2025").status_code == 200


def test_existing_data_brings_its_addons(bare):
    cl = bare
    from onenas import db, addons
    with db.connect() as c:
        # a NAS from before add-ons: the tables are there with data
        c.execute("CREATE TABLE IF NOT EXISTS properties (id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL, address TEXT NOT NULL DEFAULT '', "
                  "folders TEXT[] NOT NULL DEFAULT '{}', keywords TEXT[] NOT NULL DEFAULT '{}', created_at TIMESTAMPTZ NOT NULL DEFAULT now())")
        c.execute("INSERT INTO properties (name) VALUES ('Duplex')")
        c.execute("INSERT INTO items (path, name, ext, status) VALUES ('a.pdf','a.pdf','.pdf','done')")
        addons.adopt(c)
        assert set(addons.installed(c, max_age=0)) == {"rentals", "taxes"}
        assert db.get_state(c, "addons_adopted") == "1"
        db.set_state(c, "addons", "{}")
        addons.adopt(c)                    # once only: removing them later sticks
        assert addons.installed(c, max_age=0) == {}
    assert cl.get("/api/properties").status_code == 404


def test_viewers_see_addons_owner_adds(bare):
    from onenas import accounts
    viewer = {"id": 1, "name": "v", "role": "viewer", "rights": frozenset(["addons"]), "folders": []}
    assert not accounts.allowed(viewer, "POST", "/api/addons/rentals")
    assert accounts.allowed(viewer, "GET", "/api/addons")
    bare.post("/api/addons/rentals")
    assert accounts.allowed(viewer, "GET", "/api/properties/3")
    assert not accounts.allowed({**viewer, "rights": frozenset(["ask"])}, "GET", "/api/properties/3")          # without the switch
    assert not accounts.allowed(viewer, "GET", "/api/bank")          # the bank stays the owner's
