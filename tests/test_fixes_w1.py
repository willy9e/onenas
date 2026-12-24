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


# ---------------------------------------------------------------- doing things by asking
def test_ask_moves_to_a_folder_as_its_own_tip_says(cl):
    """"move all 2024 bills to Taxes" was answered as a question: only into, in and under were known."""
    import re
    from onenas import ask_actions
    assert ask_actions.parse("move all 2024 bills to Taxes") == {"kind": "move", "what": "2024 bills", "target": "Taxes"}
    assert ask_actions.parse("Please move my tax returns to the Documents/Taxes folder.") == {"kind": "move", "what": "tax returns", "target": "Documents/Taxes"}
    # the folder is what comes after the last "to": the files can have one of their own
    assert ask_actions.parse("move the letters to grandma to Family/Letters") == {"kind": "move", "what": "letters to grandma", "target": "Family/Letters"}
    assert ask_actions.parse("move everything to do with taxes to Archive") == {"kind": "move", "what": "everything to do with taxes", "target": "Archive"}
    # what was understood before is read as before
    assert ask_actions.parse("move letters to mom into Family") == {"kind": "move", "what": "letters to mom", "target": "Family"}
    assert ask_actions.parse("move everything to do with taxes into Archive") == {"kind": "move", "what": "everything to do with taxes", "target": "Archive"}
    assert ask_actions.parse("move the bills in Inbox to Taxes") == {"kind": "move", "what": "bills", "target": "Inbox to Taxes"}
    assert ask_actions.parse("tag the letters to grandma as family") == {"kind": "tag", "what": "letters to grandma", "target": "family"}
    assert ask_actions.parse("how do I move bills to Taxes?") is None
    # every example the pages give is one Ask understands
    said = re.findall(r"“([Mm]ove [^”]+)”", _web("tips.ts") + _web("prefs.ts")) + re.findall(r'"(Move [^"]+)"', _web("ask.ts"))
    assert len(said) >= 3
    for s in said:
        assert (ask_actions.parse(s) or {}).get("kind") == "move", s
    bill = _file("W1/In/bill.pdf", doc_type="bill", doc_date="2024-03-01", text_content="electric bill")
    _file("W1/In/older.pdf", doc_type="bill", doc_date="2023-03-01", text_content="electric bill")
    p = cl.post("/api/ask/plan", json={"text": "move all 2024 bills to W1/Taxes"}).json()["action"]
    assert p and p["kind"] == "move" and p["target"] == "W1/Taxes" and p["ids"] == [bill]
    assert p["items"] == [{"id": bill, "path": "W1/In/bill.pdf", "to": "W1/Taxes/bill.pdf"}]
