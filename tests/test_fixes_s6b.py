"""Fixes to moving to a new NAS, accounts and the backup script: two accounts never get one private folder."""
import os
import shutil

import pytest

from conftest import client, reset_db

OTHER = "Another-Strong-Pass-88"
NAS = "/tmp/nas2"


@pytest.fixture()
def cl():
    reset_db()
    for d in ("S6b", "Users"):
        shutil.rmtree(f"{NAS}/{d}", ignore_errors=True)
    os.makedirs(f"{NAS}/S6b", exist_ok=True)
    return client(addons=())


def _file(rel, body=b"x", **cols):
    from onenas import db
    os.makedirs(os.path.dirname(f"{NAS}/{rel}"), exist_ok=True)
    with open(f"{NAS}/{rel}", "wb") as f:
        f.write(body)
    cols = {"path": rel, "name": os.path.basename(rel), "status": "done", **cols}
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id", list(cols.values())).fetchone()["id"]


def _accounts(cl):
    return {a["name"]: a for a in cl.get("/api/accounts").json()}


# ---------------------------------------------------------------- accounts
def test_two_accounts_never_get_one_private_folder(cl):
    from onenas import auth, db
    add = lambda name: cl.post("/api/accounts", json={"name": name, "password": OTHER})
    assert add("Ann").status_code == 200
    # a dot or a space at either end isn't part of the folder's name, so these would all be Users/Ann too
    for twin in ("Ann.", ".Ann", "Ann .", ". Ann", "ANN."):
        r = add(twin)
        assert r.status_code == 409 and "Users/Ann" in r.json()["detail"] and "Pick another name" in r.json()["detail"], (twin, r.text)
    assert add("J.R").status_code == 200 and add("J.R.").status_code == 409
    assert add("...").status_code == 200 and add("user").status_code == 409        # nothing but dots is Users/user
    assert add("Sam").status_code == 200 and add("Annie").status_code == 200        # a name that only begins alike is fine
    ids = {n: a["id"] for n, a in _accounts(cl).items()}
    assert set(ids) == {"Ann", "J.R", "...", "Sam", "Annie"}
    # a new name for an account is looked at the same way, and a refusal changes nothing
    r = cl.put(f"/api/accounts/{ids['Sam']}", json={"name": ".Ann", "role": "editor"})
    assert r.status_code == 409 and "Users/Ann" in r.json()["detail"]
    assert _accounts(cl)["Sam"]["role"] == "viewer" and os.path.isdir(f"{NAS}/Users/Sam")
    # the form sends the name along with every change: an account isn't in its own way
    assert cl.put(f"/api/accounts/{ids['Ann']}", json={"name": "Ann", "role": "editor", "folders": ""}).status_code == 200
    assert cl.put(f"/api/accounts/{ids['Sam']}", json={"name": "Sam."}).status_code == 200
    assert os.path.isdir(f"{NAS}/Users/Sam") and _accounts(cl)["Sam."]["id"] == ids["Sam"]

    # two that already share a folder, from before this was looked at: either can still be changed, and
    # giving one of them a name of its own leaves the folder, and what's in it, with the other
    with db.connect() as c:
        for name in ("Bo", "Bo."):
            c.execute("INSERT INTO users (name, pw_hash) VALUES (%s, %s)", (name, auth.hash_password(OTHER)))
    kept = _file("Users/Bo/diary.txt", b"bo's diary")
    ids = {n: a["id"] for n, a in _accounts(cl).items()}
    assert cl.put(f"/api/accounts/{ids['Bo.']}", json={"name": "Bo.", "role": "editor", "folders": ""}).status_code == 200
    assert cl.put(f"/api/accounts/{ids['Bo.']}", json={"name": ".Bo"}).status_code == 409
    assert cl.put(f"/api/accounts/{ids['Bo.']}", json={"name": "Zed"}).status_code == 200
    assert open(f"{NAS}/Users/Bo/diary.txt", "rb").read() == b"bo's diary" and os.listdir(f"{NAS}/Users/Zed") == []
    with db.connect() as c:
        assert c.execute("SELECT path FROM items WHERE id = %s", (kept,)).fetchone()["path"] == "Users/Bo/diary.txt"
