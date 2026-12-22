"""Extras: the core works without them; adding one (from GitHub, checked file by file) turns on
its pages, permissions and Coming up dates; removing keeps or deletes its data; a NAS that
already has rentals or inventory data gets those extras when it updates."""
import json
import os
import shutil
from datetime import date, timedelta

import pytest

from conftest import GH_EXTRAS, client, reset_db


@pytest.fixture()
def bare():
    reset_db()
    from onenas import config
    shutil.rmtree(config.env("EXTRAS_DIR"), ignore_errors=True)
    return client(extras=())


def test_core_without_extras(bare):
    cl = bare
    assert cl.get("/api/config").json()["extras"] == []
    for path in ("/api/properties", "/api/taxes/2025", "/api/inventory", "/api/bank"):
        r = cl.get(path)
        assert r.status_code == 404, path
    assert cl.get("/extras/rentals/web.js").status_code == 404
    assert cl.get("/api/deadlines").status_code == 200           # Coming up is the core's
    x = cl.get("/api/extras").json()
    assert {"rentals", "taxes", "inventory", "vehicles", "recipes"} <= {e["id"] for e in x["extras"]} and not any(e["installed"] for e in x["extras"])
    assert x["error"] == "" and x["pending"] == []
    # the settings file still works with no properties table
    from onenas import configbackup, db
    with db.connect() as c:
        assert configbackup.gather(c)[0]["properties"] == []


def test_add_use_remove(bare, monkeypatch):
    cl = bare
    monkeypatch.delenv("ONENAS_EXTRAS_SRC")                  # from the (fake) GitHub, like a NAS
    GH_EXTRAS.update(tag=True, tamper="")
    from onenas import config, extras
    extras._catalog = (0.0, [], "")
    x = cl.post("/api/extras/inventory").json()
    inv = next(e for e in x["extras"] if e["id"] == "inventory")
    assert inv["installed"] and inv["running"] and inv["problem"] == ""
    assert [e["id"] for e in cl.get("/api/config").json()["extras"]] == ["inventory"]
    js = cl.get("/extras/inventory/web.js")
    assert js.status_code == 200 and "javascript" in js.headers["content-type"] and "OneNAS" in js.text
    # its pages and its dates in Coming up
    soon = (date.today() + timedelta(days=20)).isoformat()
    it = cl.post("/api/inventory", json={"name": "Dishwasher", "warranty_until": soon}).json()
    due = [d for d in cl.get("/api/deadlines").json() if d.get("inventory_id") == it["id"]]
    assert due and due[0]["link"] == "#/inventory" and due[0]["icon"] == "box" and due[0]["source"] == "inventory"
    # removed: pages off, data kept; added back: there again
    cl.request("DELETE", "/api/extras/inventory", json={})
    assert cl.get("/api/inventory").status_code == 404 and not os.path.exists(os.path.join(config.env("EXTRAS_DIR"), "inventory"))
    assert not [d for d in cl.get("/api/deadlines").json() if d.get("inventory_id")]
    cl.post("/api/extras/inventory")
    assert [i["name"] for i in cl.get("/api/inventory").json()["items"]] == ["Dishwasher"]
    # removed with its data: the table goes
    cl.request("DELETE", "/api/extras/inventory", json={"delete_data": True})
    from onenas import db
    with db.connect() as c:
        assert c.execute("SELECT to_regclass('inventory') AS t").fetchone()["t"] is None
    assert cl.post("/api/extras/nope").status_code == 404
    assert cl.post("/api/extras/BAD..").status_code in (400, 404)


def test_downloads_are_checked(bare, monkeypatch):
    cl = bare
    monkeypatch.delenv("ONENAS_EXTRAS_SRC")
    from onenas import config, extras
    # a file that doesn't match its checksum: nothing is added
    GH_EXTRAS.update(tag=True, tamper="web.js")
    r = cl.post("/api/extras/taxes")
    assert r.status_code == 502 and "checksum" in r.json()["detail"]
    assert "taxes" not in extras.installed(max_age=0) and not os.path.exists(os.path.join(config.env("EXTRAS_DIR"), "taxes"))
    # no tag for this version yet: the branch's newest commit, when it's still this version
    GH_EXTRAS.update(tag=False, tamper="")
    assert cl.post("/api/extras/taxes").status_code == 200
    cl.request("DELETE", "/api/extras/taxes", json={})
    # GitHub has moved on to a newer OneNAS: update first
    GH_EXTRAS.update(index_version="9.9.9")
    r = cl.post("/api/extras/taxes")
    assert r.status_code == 409 and "Update OneNAS" in r.json()["detail"]
    extras._catalog = (0.0, [], "")
    lst = cl.get("/api/extras?fresh=1").json()
    assert "Update OneNAS" in lst["error"]
    GH_EXTRAS.update(tag=True, tamper="", index_version="")


def test_update_fetches_matching_files_and_old_ones_dont_load(bare):
    cl = bare
    from onenas import config, db, extras
    cl.post("/api/extras/taxes")
    man = os.path.join(config.env("EXTRAS_DIR"), "taxes", "extra.json")
    m = json.load(open(man)); m["version"] = "0.0.1"; json.dump(m, open(man, "w"))
    with db.connect() as c:
        extras.sync(c)                     # what the web container does when it starts after an update
    assert json.load(open(man))["version"] == extras.__version__
    assert cl.get("/api/taxes/2025").status_code == 200


def test_existing_data_brings_its_extras(bare):
    cl = bare
    from onenas import db, extras
    with db.connect() as c:
        # a NAS from before extras: the tables are there with data
        c.execute("CREATE TABLE IF NOT EXISTS properties (id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL, address TEXT NOT NULL DEFAULT '', "
                  "folders TEXT[] NOT NULL DEFAULT '{}', keywords TEXT[] NOT NULL DEFAULT '{}', created_at TIMESTAMPTZ NOT NULL DEFAULT now())")
        c.execute("INSERT INTO properties (name) VALUES ('Duplex')")
        c.execute("INSERT INTO items (path, name, ext, status) VALUES ('a.pdf','a.pdf','.pdf','done')")
        extras.adopt(c)
        assert set(extras.installed(c, max_age=0)) == {"rentals", "taxes"}
        assert db.get_state(c, "extras_adopted") == "1"
        db.set_state(c, "extras", "{}")
        extras.adopt(c)                    # once only: removing them later sticks
        assert extras.installed(c, max_age=0) == {}
    assert cl.get("/api/properties").status_code == 404


def test_viewers_see_extras_owner_adds(bare):
    from onenas import accounts
    viewer = {"id": 1, "name": "v", "role": "viewer", "folders": []}
    assert not accounts.allowed(viewer, "POST", "/api/extras/rentals")
    assert accounts.allowed(viewer, "GET", "/api/extras")
    bare.post("/api/extras/rentals")
    assert accounts.allowed(viewer, "GET", "/api/properties/3")
    assert not accounts.allowed(viewer, "GET", "/api/bank")          # the bank stays the owner's
