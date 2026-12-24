"""Fixes to doing things by asking, to Ask's answers when the AI gives none, and to the owner's
locks on another account's options."""
import os
import shutil

import pytest

from conftest import client, reset_db

OTHER = "Another-Strong-Pass-88"
NAS = "/tmp/nas2"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def cl():
    reset_db()
    from onenas import config
    for n in os.listdir(NAS) if os.path.isdir(NAS) else []:
        if n.startswith(("W1", "Users")):
            shutil.rmtree(os.path.join(NAS, n), ignore_errors=True)
    c = client(addons=("ai",))
    config.invalidate()
    return c


def _signin(name):
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


def _web(name):
    with open(os.path.join(ROOT, "app", "web", "src", name)) as f:
        return f.read()


# ---------------------------------------------------------------- the owner's locks on an account
def test_a_lock_changed_alone_leaves_the_others(cl):
    """A page opened earlier (another tab, the phone) names the lock it changes: the ones set since stay."""
    assert cl.post("/api/accounts", json={"name": "Kid", "password": OTHER, "role": "viewer"}).status_code == 200
    kid_id = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Kid")
    url = f"/api/accounts/{kid_id}/prefs"
    r = cl.put(url, json={"locked": {"menu.hidden": ["map"], "photos.sensitive": "hide"}})
    assert r.status_code == 200 and r.json()["locked"] == {"menu.hidden": ["map"], "photos.sensitive": "hide"}
    r = cl.put(url, json={"locked": {"menu.hidden": ["map", "music"]}})
    assert r.status_code == 200 and r.json()["locked"] == {"menu.hidden": ["map", "music"], "photos.sensitive": "hide"}
    kid = _signin("Kid")
    me = kid.get("/api/prefs").json()
    assert me["prefs"]["photos.sensitive"] == "hide" and {"map", "music"} <= set(me["prefs"]["menu.hidden"])
    assert kid.put("/api/prefs", json={"photos.sensitive": "show"}).status_code == 403          # still the owner's to say
    # naming none changes none, and options saved without a word about locks leave them too
    assert cl.put(url, json={"locked": {}}).json()["locked"] == {"menu.hidden": ["map", "music"], "photos.sensitive": "hide"}
    assert cl.put(url, json={"prefs": {"menu.start": "photos"}}).json()["locked"] == {"menu.hidden": ["map", "music"], "photos.sensitive": "hide"}
    # one let go of (null, "" or an empty list) goes alone
    assert cl.put(url, json={"locked": {"photos.sensitive": None}}).json()["locked"] == {"menu.hidden": ["map", "music"]}
    assert kid.get("/api/prefs").json()["prefs"]["photos.sensitive"] == "blur"
    assert cl.put(url, json={"locked": {"photos.sensitive": "blur", "menu.hidden": []}}).json()["locked"] == {"photos.sensitive": "blur"}
    assert "map" not in kid.get("/api/prefs").json()["prefs"]["menu.hidden"]
    assert cl.put(url, json={"locked": {"menu.hidden": ["map"]}}).json()["locked"] == {"menu.hidden": ["map"], "photos.sensitive": "blur"}
    assert cl.put(url, json={"locked": {"photos.sensitive": ""}}).json()["locked"] == {"menu.hidden": ["map"]}
    # a lock that can't be is refused, and costs the others nothing
    assert cl.put(url, json={"locked": {"photos.sensitive": "sideways"}}).status_code == 400
    assert cl.get(url).json()["locked"] == {"menu.hidden": ["map"]}
    # all of them sent at once, as the iPhone app does after reading them, holds as before
    assert cl.put(url, json={"locked": {"menu.hidden": [], "photos.sensitive": "hide"}}).json()["locked"] == {"photos.sensitive": "hide"}


def test_the_web_names_only_the_lock_it_changes():
    """Settings → Menu sent every lock as it had read them when the page opened, undoing the ones set since."""
    s = _web("menu-settings.ts")
    assert "...t.locked" not in s
    assert 'body: { locked: { "menu.hidden": [...lk] } }' in s and "body: { locked: { [k]: v } }" in s
