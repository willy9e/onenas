"""Fixes to doing things by asking, to Ask's answers when the AI gives none, and to the owner's
locks on another account's options."""
import json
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
    # (of the pages locked off, only the one that was ticked, since test_fixes_x14.py: the list is the NAS's to change)
    assert 'body: on ? { lock_pages: [page] } : { unlock_pages: [page] } }' in s and "body: { locked: { [k]: v } }" in s
    # a lock that couldn't be saved isn't left on the page as if it had been
    assert "finally { await redraw(); }" in s and 'finally { el.value = String(t.locked[k] ?? ""); }' in s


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


def test_putting_something_together_is_a_question(cl):
    """Once "to" named a folder, "put together a list of everything I paid to Duke" was a move into one called Duke."""
    from onenas import ask_actions
    for s in ("Put together a list of everything I paid to Duke", "can you put together a summary of my trip to Paris",
              "please put together a list of my bills in 2024", "put together everything in the category Home"):
        assert ask_actions.parse(s) is None, s
    assert cl.post("/api/ask/plan", json={"text": "put together a list of everything I paid to Duke"}).json() == {"action": None}
    # files can still be put somewhere, together or not
    assert ask_actions.parse("put the photos of us together into Family") == {"kind": "move", "what": "photos of us together", "target": "Family"}
    assert ask_actions.parse("move together forever to Music") == {"kind": "move", "what": "together forever", "target": "Music"}


def test_ask_takes_the_years_between_two_as_well(cl):
    """"Everything from 2019 to 2021" left 2020's files out, and looked for the word "to" in the names of the rest."""
    ids = {y: _file(f"W1/Scans/{y}.pdf", doc_date=f"{y}-03-01", text_content="electric bill") for y in range(2018, 2023)}
    letter = _file("W1/Letters/grandma/a.pdf", doc_date="2016-03-01")

    def years(what):
        found = cl.post("/api/ask/plan", json={"text": f"move {what} to W1/Archive"}).json()["action"]["ids"]
        return [y for y in ids if ids[y] in found]
    for what in ("everything from 2019 to 2021", "everything from 2019 through 2021", "the bills from 2019-2021", "all 2019 – 2021 bills",
                 "everything between 2019 and 2021", "everything from 2021 to 2019"):
        assert years(what) == [2019, 2020, 2021], what
    assert years("the bills of 2019 and 2021") == [2019, 2021]                    # these two, and no span
    assert years("everything from 2020") == [2020]
    assert years("everything from 2021 to 2022 and from 2018") == [2018, 2021, 2022]
    # tags and categories are found the same way
    p = cl.post("/api/ask/plan", json={"text": "tag everything from 2019 to 2021 as old"}).json()["action"]
    assert sorted(p["ids"]) == sorted([ids[2019], ids[2020], ids[2021]])
    # "to" isn't a word to look for in a file's folder and name
    p = cl.post("/api/ask/plan", json={"text": "move the letters to grandma to W1/Archive"}).json()["action"]
    assert p["ids"] == [letter]


def test_ask_puts_files_in_a_category_when_asked_that_way(cl):
    """"Put the Home Depot receipts in the category Home" was taken for a move into a folder called "category Home"."""
    from onenas import ask_actions
    assert ask_actions.parse("Put the Home Depot receipts in the category Home") == {"kind": "category", "what": "Home Depot receipts", "target": "Home"}
    assert ask_actions.parse("file everything from Duke under the category Receipts") == {"kind": "category", "what": "everything from Duke", "target": "Receipts"}
    assert ask_actions.parse("put all the manuals in category Manuals.") == {"kind": "category", "what": "manuals", "target": "Manuals"}
    # moves are still moves, also into a folder with such a name when it's called a folder
    assert ask_actions.parse("put all receipts in Documents/Receipts") == {"kind": "move", "what": "receipts", "target": "Documents/Receipts"}
    assert ask_actions.parse("file everything from Duke under Bills") == {"kind": "move", "what": "everything from Duke", "target": "Bills"}
    assert ask_actions.parse("put the receipts in the folder category Home") == {"kind": "move", "what": "receipts", "target": "category Home"}
    assert ask_actions.parse("move the receipts in the category Home into Archive")["kind"] == "move"
    assert ask_actions.parse("set the category of the Home Depot receipts to Home") == {"kind": "category", "what": "Home Depot receipts", "target": "Home"}
    assert ask_actions.parse("tag everything in the category Home as house") == {"kind": "tag", "what": "everything in the category Home", "target": "house"}
    sf = _file("W1/In/policy.pdf", correspondent="State Farm", text_content="State Farm policy")
    text = "put everything from State Farm in the category Insurance"
    r = cl.post("/api/ask/plan", json={"text": text})
    assert r.status_code == 200, r.text
    p = r.json()["action"]
    assert p["kind"] == "category" and p["target"] == "Insurance" and p["ids"] == [sf]
    assert cl.post("/api/ask/apply", json={"text": text, "ids": p["ids"]}).json()["done"] == 1
    from onenas import db
    with db.connect() as c:
        assert c.execute("SELECT category FROM items WHERE id = %s", (sf,)).fetchone()["category"] == "Insurance"
    assert os.path.exists(os.path.join(NAS, "W1/In/policy.pdf"))            # and nothing moved


def _tags(*ids):
    from onenas import db
    with db.connect() as c:
        return {r["id"]: r["tags"] for r in c.execute("SELECT id, tags FROM items WHERE id = ANY(%s)", (list(ids),))}


def test_ask_keeps_a_change_to_its_folder(cl):
    """With "Only in <folder>" chosen, a change asked for in words was made to matching files on the whole NAS."""
    a = _file("W1/Bills/sf-home.pdf", correspondent="State Farm", text_content="State Farm policy")
    deep = _file("W1/Bills/2024/sf-boat.pdf", correspondent="State Farm", text_content="State Farm policy")
    b = _file("W1/Other/sf-car.pdf", correspondent="State Farm", text_content="State Farm policy")
    near = _file("W1/Bills2/sf-bike.pdf", correspondent="State Farm", text_content="State Farm policy")
    text = "tag everything from State Farm as insurance"
    p = cl.post("/api/ask/plan", json={"text": text, "folder": "W1/Bills"}).json()["action"]
    assert sorted(p["ids"]) == sorted([a, deep]) and p["count"] == 2 and p["folder"] == "W1/Bills"
    assert sorted(x["id"] for x in p["items"]) == sorted([a, deep])
    # the folder comes back as it's kept to, however it was written
    assert cl.post("/api/ask/plan", json={"text": text, "folder": " /W1//Bills/ "}).json()["action"]["folder"] == "W1/Bills"
    # no folder, or "" (what the iPhone app sends for everything): the whole NAS, and null says so
    for body in ({"text": text}, {"text": text, "folder": ""}, {"text": text, "folder": None}, {"text": text, "folder": "/"}):
        p = cl.post("/api/ask/plan", json=body).json()["action"]
        assert sorted(p["ids"]) == sorted([a, deep, b, near]) and p["folder"] is None, body
    # an underscore is a letter of the name, not "any letter"
    p = cl.post("/api/ask/plan", json={"text": text, "folder": "W1/Bi_ls"}).json()["action"]
    assert p["count"] == 0 and p["ids"] == [] and p["folder"] == "W1/Bi_ls"
    # a folder that can't be one: a change doesn't quietly become one to everything
    r = cl.post("/api/ask/plan", json={"text": text, "folder": "../x"})
    assert r.status_code == 400 and "isn't a folder" in r.json()["detail"]
    assert cl.post("/api/ask/apply", json={"text": text, "ids": [a, b], "folder": "../x"}).status_code == 400
    assert _tags(a, b) == {a: [], b: []}
    assert cl.post("/api/ask/plan", json={"text": "how much did I pay State Farm?", "folder": "../x"}).json() == {"action": None}
    # carried out for the files in the folder and no others, whatever ids come with it
    r = cl.post("/api/ask/apply", json={"text": text, "ids": [a, deep, b, near], "folder": "W1/Bills"}).json()
    assert r["done"] == 2 and r["failed"] == 2 and [e.split(":")[0] for e in r["errors"]] == ["W1/Bills2/sf-bike.pdf", "W1/Other/sf-car.pdf"]
    assert _tags(a, deep, b, near) == {a: ["insurance"], deep: ["insurance"], b: [], near: []}
    # a move takes the files of the folder to wherever was said
    os.makedirs(os.path.join(NAS, "W1/Sorted"), exist_ok=True)
    text = "move everything from State Farm into W1/Sorted/Insurance"
    p = cl.post("/api/ask/plan", json={"text": text, "folder": "W1/Other"}).json()["action"]
    assert p["ids"] == [b] and p["folder"] == "W1/Other" and p["items"] == [{"id": b, "path": "W1/Other/sf-car.pdf", "to": "W1/Sorted/Insurance/sf-car.pdf"}]
    assert cl.post("/api/ask/apply", json={"text": text, "ids": [a, b], "folder": "W1/Other"}).json()["done"] == 1
    assert os.path.exists(os.path.join(NAS, "W1/Sorted/Insurance/sf-car.pdf")) and os.path.exists(os.path.join(NAS, "W1/Bills/sf-home.pdf"))


def test_the_ask_page_sends_its_folder_with_a_change():
    s = _web("ask.ts")
    assert 'api<AskPlan>("/api/ask/plan", { method: "POST", body: { text, folder: S.askFolder || undefined } })' in s
    assert "body: { text: m.request, ids: m.action.ids, folder: m.action.folder ?? undefined }" in s
    assert "in <b>${esc(a.folder)}</b>" in s                         # and the card says where


def test_asking_again_gets_the_rest(cl, monkeypatch):
    """Past the most Ask changes in one go it said "ask again for the rest", and asking again found
    the same first files, saw they were done and said no files match."""
    from onenas import ask_actions
    monkeypatch.setattr(ask_actions, "LIMIT", 2)
    os.makedirs(os.path.join(NAS, "W1/Bills"), exist_ok=True)

    def rounds(text, ids):
        seen, said = [], []
        for _ in range(4):
            p = cl.post("/api/ask/plan", json={"text": text}).json()["action"]
            said.append((p["count"], p["too_many"]))
            assert len(p["ids"]) == p["count"] == len(p["items"]) and not set(p["ids"]) & set(seen)
            seen += p["ids"]
            if p["ids"]:
                assert cl.post("/api/ask/apply", json={"text": text, "ids": p["ids"]}).json()["done"] == p["count"]
        assert said == [(2, True), (2, True), (1, False), (0, False)], said
        assert sorted(seen) == sorted(ids)

    ids = [_file(f"W1/In/sf-{i}.pdf", correspondent="State Farm", text_content="State Farm policy") for i in range(5)]
    rounds("tag everything from State Farm as insurance", ids)
    assert set(map(tuple, _tags(*ids).values())) == {("insurance",)}
    rounds("set the category of everything from State Farm to Insurance", ids)
    # a move into a folder that comes before the files' own: the ones already there used to be found first
    rounds("move everything from State Farm into W1/Bills/SF", ids)
    assert sorted(os.listdir(os.path.join(NAS, "W1/Bills/SF"))) == [f"sf-{i}.pdf" for i in range(5)]
    # a file that is as asked already isn't counted or listed, wherever it comes in the order
    more = [_file(f"W1/In/duke-{i}.pdf", correspondent="Duke Energy", text_content="Duke Energy bill", tags=["paid"] if i < 3 else []) for i in range(5)]
    p = cl.post("/api/ask/plan", json={"text": "tag everything from Duke as paid"}).json()["action"]
    assert (p["count"], p["too_many"], p["ids"]) == (2, False, more[3:])


def test_undoing_an_ask_move_says_what_could_not_go_back(cl):
    """A file whose old place was taken meanwhile stayed where it was, and the card said "Undone." all the same."""
    from onenas import db
    jan = _file("W1/In/duke-jan.pdf", b"a", correspondent="Duke Energy", doc_type="bill", doc_date="2024-01-05", text_content="Duke Energy bill")
    feb = _file("W1/In/duke-feb.pdf", b"b", correspondent="Duke Energy", doc_type="bill", doc_date="2024-02-05", text_content="Duke Energy bill")
    os.makedirs(os.path.join(NAS, "W1/Bills"), exist_ok=True)
    text = "move all 2024 Duke bills into W1/Bills/Duke"
    p = cl.post("/api/ask/plan", json={"text": text}).json()["action"]
    r = cl.post("/api/ask/apply", json={"text": text, "ids": p["ids"]}).json()
    assert r["done"] == 2 and sorted(os.listdir(os.path.join(NAS, "W1/Bills/Duke"))) == ["duke-feb.pdf", "duke-jan.pdf"]
    open(os.path.join(NAS, "W1/In/duke-jan.pdf"), "wb").write(b"another file took its place")
    undo = f"/api/ask/actions/{r['action_id']}/undo"
    u = cl.post(undo).json()
    assert u["undone"] == 1 and len(u["skipped"]) == 1 and "already exists" in u["skipped"][0]["reason"]
    assert os.path.exists(os.path.join(NAS, "W1/In/duke-feb.pdf")) and os.path.exists(os.path.join(NAS, "W1/Bills/Duke/duke-jan.pdf"))
    assert open(os.path.join(NAS, "W1/In/duke-jan.pdf"), "rb").read() == b"another file took its place"
    with db.connect() as c:
        assert {x["id"]: x["path"] for x in c.execute("SELECT id, path FROM items WHERE id = ANY(%s)", ([jan, feb],))} == {
            jan: "W1/Bills/Duke/duke-jan.pdf", feb: "W1/In/duke-feb.pdf"}
        assert u["skipped"][0]["id"] == c.execute("SELECT id FROM moves WHERE item_id = %s", (jan,)).fetchone()["id"]      # its number in History
    # still stuck: the same answer, and nothing else moves
    u = cl.post(undo).json()
    assert u["undone"] == 0 and len(u["skipped"]) == 1 and os.path.exists(os.path.join(NAS, "W1/Bills/Duke/duke-jan.pdf"))
    # the place is free again: the rest goes back, and then there's nothing left to undo
    os.rename(os.path.join(NAS, "W1/In/duke-jan.pdf"), os.path.join(NAS, "W1/In/other.pdf"))
    assert cl.post(undo).json() == {"undone": 1, "skipped": []}
    assert open(os.path.join(NAS, "W1/In/duke-jan.pdf"), "rb").read() == b"a" and not os.path.exists(os.path.join(NAS, "W1/Bills/Duke/duke-jan.pdf"))
    r3 = cl.post(undo)
    assert r3.status_code == 404 and r3.json()["detail"] == "Nothing to undo"


def test_the_ask_card_keeps_undo_for_what_could_not_go_back():
    s = _web("ask.ts")
    assert "m.undone = !stuck.length" in s and "Undo the rest" in s and "put back. The other" in s
    assert "m.undone = true" not in s


def test_ask_counts_every_file_it_could_not_change(cl):
    """The card said "20 couldn't" however many had failed: only the first twenty are named."""
    for i in range(25):
        _file(f"W1/In/duke-{i:02d}.pdf", correspondent="Duke Energy", doc_type="bill", doc_date="2024-01-05", text_content="Duke Energy bill")
    os.makedirs(os.path.join(NAS, "W1/Bills"), exist_ok=True)
    text = "move all 2024 Duke bills into W1/Bills/Duke"
    p = cl.post("/api/ask/plan", json={"text": text}).json()["action"]
    assert p["count"] == 25
    for i in range(22):                                                # gone from where the plan saw them
        os.rename(os.path.join(NAS, f"W1/In/duke-{i:02d}.pdf"), os.path.join(NAS, f"W1/In/elsewhere-{i:02d}.pdf"))
    r = cl.post("/api/ask/apply", json={"text": text, "ids": p["ids"]}).json()
    assert r["done"] == 3 and len(r["errors"]) == 20 and r["failed"] == 22
    assert r["errors"][0] == "W1/In/duke-00.pdf: source no longer exists: W1/In/duke-00.pdf"
    assert sorted(os.listdir(os.path.join(NAS, "W1/Bills/Duke"))) == ["duke-22.pdf", "duke-23.pdf", "duke-24.pdf"]
    # nothing failed: it says none
    text = "tag all 2024 Duke bills as paid"
    p = cl.post("/api/ask/plan", json={"text": text}).json()["action"]
    r = cl.post("/api/ask/apply", json={"text": text, "ids": p["ids"]}).json()
    assert r["done"] == 25 and r["errors"] == [] and r["failed"] == 0
    assert "m.applied.failed ?? m.applied.errors.length" in _web("ask.ts")


def test_undoing_an_ask_change_keeps_what_was_done_by_hand_since(cl):
    """Undo wrote each file's whole tag list (or category) back as it was before, and its mark with it:
    tags added or taken off by hand since were lost, and the AI was free to overwrite a hand-edited file."""
    from onenas import db

    def now(*ids):
        with db.connect() as c:
            rows = {r["id"]: r for r in c.execute("SELECT id, tags, category, locked FROM items WHERE id = ANY(%s)", (list(ids),))}
        return [(rows[i]["tags"], rows[i]["category"], rows[i]["locked"]) for i in ids]

    def ask(text):
        p = cl.post("/api/ask/plan", json={"text": text}).json()["action"]
        r = cl.post("/api/ask/apply", json={"text": text, "ids": p["ids"]}).json()
        return sorted(p["ids"]), r

    def edit(i, **what):
        assert cl.patch(f"/api/items/{i}", json=what).status_code == 200

    def undo(r):
        return cl.post(f"/api/ask/actions/{r['action_id']}/undo")

    cols = dict(correspondent="State Farm", text_content="State Farm policy", tags=["old"], category="Home")
    more, less, same, mine, also = (_file(f"W1/In/{n}.pdf", **cols) for n in ("more", "less", "same", "mine", "also"))
    with db.connect() as c:
        c.execute("UPDATE items SET locked = true WHERE id = %s", (mine,))          # edited by hand before any of this
    # a tag
    ids, r = ask("tag everything from State Farm as insurance")
    assert ids == sorted([more, less, same, mine, also]) and r["done"] == 5
    assert now(same) == [(["old", "insurance"], "Home", True)]
    edit(more, tags=["old", "insurance", "2026"])                                 # one more by hand
    edit(less, tags=["kept"])                                                      # Ask's taken off by hand, and another's
    edit(also, category="Legal & Contracts")                                       # something else about it
    back = undo(r).json()
    assert now(more, less, same, mine, also) == [
        (["2026", "old"], "Home", True),                                           # only Ask's tag went, and the file stays its person's
        (["kept"], "Home", True),
        (["old"], "Home", False),                                                  # nobody touched these two since: as they were, mark and all
        (["old"], "Home", True),
        (["old"], "Legal & Contracts", True)]
    assert back == {"undone": 4, "skipped": []}                                    # `less` no longer has it: nothing to take back
    assert undo(r).status_code == 404
    # a category
    ids, r = ask("set the category of everything from State Farm to Insurance")
    assert ids == sorted([more, less, same, mine, also]) and r["done"] == 5 and now(same) == [(["old"], "Insurance", True)]
    edit(more, category="Legal & Contracts")                                       # filed somewhere else by hand
    edit(less, tags=["kept", "2026"])                                              # still where Ask put it, but edited
    back = undo(r).json()
    assert now(more, less, same, mine, also) == [
        (["2026", "old"], "Legal & Contracts", True),                              # left where its person filed it
        (["2026", "kept"], "Home", True),                                          # back, and still its person's
        (["old"], "Home", False),
        (["old"], "Home", True),
        (["old"], "Legal & Contracts", True)]
    assert back == {"undone": 4, "skipped": []}
    assert undo(r).status_code == 404
    # nothing of it left to take back: it says none, and it's over
    ids, r = ask("tag everything from State Farm as paid")
    for i in ids:
        edit(i, tags=["mine"])
    assert undo(r).json() == {"undone": 0, "skipped": []} and undo(r).status_code == 404
    assert [t for t, _, _ in now(*ids)] == [["mine"]] * len(ids)
    # the page says why fewer went back than were changed
    web = _web("ask.ts")
    assert "m.applied.done - r.undone" in web and "changed since and stay" in web


def test_two_ask_changes_undone_leave_no_mark(cl):
    """A tag, then a category, then both undone: the files stayed marked as edited by hand for good, so the AI and
    the rules passed them over from then on. The second change counted as something done since the first."""
    from onenas import db

    def now(*ids):
        with db.connect() as c:
            rows = {r["id"]: r for r in c.execute("SELECT id, tags, category, locked, updated_at FROM items WHERE id = ANY(%s)", (list(ids),))}
        return [(rows[i]["tags"], rows[i]["category"], rows[i]["locked"]) for i in ids], [rows[i]["updated_at"] for i in ids]

    def ask(text):
        p = cl.post("/api/ask/plan", json={"text": text}).json()["action"]
        return cl.post("/api/ask/apply", json={"text": text, "ids": p["ids"]}).json()

    def undo(r):
        u = cl.post(f"/api/ask/actions/{r['action_id']}/undo")
        assert u.status_code == 200, u.text
        return u.json()["undone"]

    cols = dict(correspondent="State Farm", text_content="State Farm policy", tags=["old"], category="Home")
    plain, before, between, after = ids = [_file(f"W1/In/{n}.pdf", **cols) for n in ("plain", "before", "between", "after")]
    with db.connect() as c:
        c.execute("UPDATE items SET locked = true WHERE id = %s", (before,))
    as_it_was, stamps = now(*ids)
    tag = ask("tag everything from State Farm as insurance")
    assert cl.patch(f"/api/items/{between}", json={"title": "Policy"}).status_code == 200                # by hand, between the two
    cat = ask("set the category of everything from State Farm to Insurance")
    assert tag["done"] == cat["done"] == 4 and now(*ids)[0] == [(["old", "insurance"], "Insurance", True)] * 4
    assert undo(cat) == 4
    assert now(*ids)[0] == [(["old", "insurance"], "Home", True)] * 4                                    # the tag's own mark is still there
    assert cl.patch(f"/api/items/{after}", json={"title": "Policy"}).status_code == 200
    assert undo(tag) == 4
    # nobody edited `plain`: it's as it was, and the AI may see to it again. The others are their person's
    assert now(*ids)[0] == [(["old"], "Home", locked) for locked in (False, True, True, True)]
    assert now(plain, before)[0] == as_it_was[:2] and now(plain, before)[1] == stamps[:2]
    # a change made before OneNAS kept the files' stamps is undone as well
    tag = ask("tag everything from State Farm as insurance")
    with db.connect() as c:
        c.execute("UPDATE ask_actions SET items = (SELECT jsonb_agg(x - 'stamp') FROM jsonb_array_elements(items) x) WHERE id = %s", (tag["action_id"],))
    assert undo(tag) == 4 and now(*ids)[0] == [(["old"], "Home", locked) for locked in (False, True, True, True)]


def test_ask_changes_can_be_undone_in_any_order(cl):
    """Every card on the Ask page keeps its Undo, and the upper one is as near as the lower: with the earlier change
    undone first, files kept its mark for good, and of two categories the first one came back."""
    from itertools import permutations
    from onenas import db

    def now(*ids):
        with db.connect() as c:
            rows = {r["id"]: r for r in c.execute("SELECT id, tags, category, locked, updated_at FROM items WHERE id = ANY(%s)", (list(ids),))}
        return [tuple(rows[i][k] for k in ("tags", "category", "locked", "updated_at")) for i in ids]

    cols = dict(correspondent="State Farm", text_content="State Farm policy", tags=["old"], category="Home")
    plain, before, edited = ids = [_file(f"W1/In/{n}.pdf", **cols) for n in ("plain", "before", "edited")]
    with db.connect() as c:
        c.execute("UPDATE items SET locked = true WHERE id = %s", (before,))
    as_it_was = now(plain, before)
    texts = ("tag everything from State Farm as insurance", "set the category of everything from State Farm to Insurance",
             "set the category of everything from State Farm to Receipts")
    for order in permutations(range(3)):
        made = []
        for k, text in enumerate(texts):
            p = cl.post("/api/ask/plan", json={"text": text}).json()["action"]
            made.append(cl.post("/api/ask/apply", json={"text": text, "ids": p["ids"]}).json())
            assert made[k]["done"] == 3
            if k == 1:                                                           # by hand, in between
                assert cl.patch(f"/api/items/{edited}", json={"title": "Policy"}).status_code == 200
        for n, k in enumerate(order):
            assert cl.post(f"/api/ask/actions/{made[k]['action_id']}/undo").status_code == 200
            if n < 2:                                                            # one of them is still there: so is its mark
                assert [r[2] for r in now(*ids)] == [True] * 3, (order, n)
        assert now(plain, before) == as_it_was, order                            # nothing left of any of them
        assert now(edited)[0][:3] == (["old"], "Home", True), order              # and this one stays its person's
        with db.connect() as c:
            c.execute("UPDATE items SET locked = false WHERE id = %s", (edited,))


# ---------------------------------------------------------------- Ask, when the AI gives no answer
def _ask(c, q="When is the Duke Energy bill due?"):
    r = c.post("/api/ask", json={"messages": [{"role": "user", "content": q}]})
    assert r.status_code == 200, r.text
    lines = [json.loads(x) for x in r.text.strip().split("\n")]
    return lines, [x["error"] for x in lines if "error" in x], "".join(x.get("t", "") for x in lines)


def _ai_at(monkeypatch, url):
    """The AI's address for the rest of a test: also when a request reads the settings again."""
    from onenas import config
    monkeypatch.setattr(config, "OLLAMA_URL", url)
    monkeypatch.setitem(config.SETTINGS, "ollama_url", ("OLLAMA_URL", lambda v: url, False))


class _Reply:
    """What the AI sends back to a question, for a test to make up."""
    def __init__(self, lines=(), status=200, said=None):
        self.lines, self.status_code, self.said = list(lines), status, said

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def json(self):
        if self.said is None:
            raise ValueError("not JSON")
        return self.said

    def raise_for_status(self):
        import requests
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} Error")

    def iter_lines(self):
        return iter(x if isinstance(x, bytes) else json.dumps(x).encode() for x in self.lines)


def _ai_says(monkeypatch, reply):
    """The AI's answer to a question is `reply`; whatever else is asked of it goes to the stand-in. Returns what the question was sent with."""
    from addon_ai import ask
    real, sent = ask.requests.post, {}

    def post(url, **kw):
        if not (url.endswith("/api/chat") and kw.get("stream")):
            return real(url, **kw)
        sent.update(kw)
        return reply
    monkeypatch.setattr(ask.requests, "post", post)
    return sent


def test_ask_says_in_words_why_the_ai_gave_no_answer(cl, monkeypatch):
    """"The AI stopped answering: MissingSchema" before an AI was chosen, "ConnectionError" with its computer off."""
    _file("W1/In/duke.pdf", title="Duke Energy bill", text_content="Duke Energy bill, due March 3")
    assert cl.post("/api/accounts", json={"name": "Bob", "password": OTHER, "role": "viewer"}).status_code == 200
    bob = _signin("Bob")
    lines, errors, text = _ask(cl)                                   # the stand-in AI answers: nothing to say
    assert errors == [] and text and lines[-1] == {"done": True}
    # no AI chosen yet: said so, with where to choose one, under the files that were found
    _ai_at(monkeypatch, "")
    lines, errors, text = _ask(cl)
    assert lines[0]["sources"][0]["path"] == "W1/In/duke.pdf" and text == "" and lines[-1] == {"done": True}
    assert errors == ["No AI is set up yet. Choose one on the AI page."]
    lines, errors, text = _ask(bob)
    assert errors == ["No AI is set up yet. The owner of this NAS can choose one."] and lines[-1] == {"done": True}
    lines, errors, text = _ask(cl, "Where are the zebras?")          # nothing found either: it's still the AI that's missing
    assert lines[0] == {"sources": []} and errors == ["No AI is set up yet. Choose one on the AI page."] and lines[-1] == {"done": True}
    # an address that isn't one
    for bad in ("127.0.0.1:9", "nas-ai"):
        _ai_at(monkeypatch, bad)
        lines, errors, text = _ask(cl)
        assert errors == ["The AI's address isn't one OneNAS can use: it should look like http://192.168.1.20:11434. Change it on the AI page."], bad
        assert _ask(bob)[1] == ["The AI's address isn't one OneNAS can use: it should look like http://192.168.1.20:11434. The owner of this NAS can change it."]
        assert lines[0]["sources"] and lines[-1] == {"done": True}
    # its computer is off (nothing listens there)
    _ai_at(monkeypatch, "http://127.0.0.1:9")
    lines, errors, text = _ask(cl)
    assert errors == ["The AI isn't answering right now."] and text == "" and lines[0]["sources"] and lines[-1] == {"done": True}


def test_ask_gives_the_ai_ten_seconds_to_be_there_and_passes_on_why_it_refused(cl, monkeypatch):
    _file("W1/In/duke.pdf", title="Duke Energy bill", text_content="Duke Energy bill, due March 3")
    sent = _ai_says(monkeypatch, _Reply(status=404, said={"error": "model 'gemma9' not found"}))
    lines, errors, text = _ask(cl)
    assert sent["timeout"] == (10, 600)                              # to connect, and for the answer: one number was both
    assert errors == ["The AI couldn't answer: model 'gemma9' not found"] and text == "" and lines[-1] == {"done": True}
    _ai_says(monkeypatch, _Reply(status=500, said={"error": "x" * 500}))
    assert _ask(cl)[1] == ["The AI couldn't answer: " + "x" * 200]
    for said in (None, {}, ["no"], {"error": ""}):                   # it doesn't say why
        _ai_says(monkeypatch, _Reply(status=502, said=said))
        lines, errors, text = _ask(cl)
        assert errors == ["The AI couldn't answer."] and lines[-1] == {"done": True}, said


def test_ask_says_so_when_the_ai_breaks_down_in_the_middle_of_an_answer(cl, monkeypatch):
    """The answer ended empty or half, without a word about why."""
    _file("W1/In/duke.pdf", title="Duke Energy bill", text_content="Duke Energy bill, due March 3")
    why = "model requires more system memory (5.6 GiB) than is available (3.2 GiB)"
    part = {"message": {"content": "Your bill "}, "done": False}
    # after part of the answer: the part stays, and the reason comes under it
    _ai_says(monkeypatch, _Reply([part, {"error": why}, {"message": {"content": "never said"}, "done": False}]))
    lines, errors, text = _ask(cl)
    assert text == "Your bill " and errors == ["The AI stopped in the middle of the answer: " + why] and lines[-1] == {"done": True}
    assert [k for x in lines for k in x] == ["sources", "t", "error", "done"]
    # before any of it
    _ai_says(monkeypatch, _Reply([{"error": why}]))
    lines, errors, text = _ask(cl)
    assert text == "" and errors == ["The AI couldn't answer: " + why] and lines[-1] == {"done": True}
    _ai_says(monkeypatch, _Reply([{"error": "y" * 500}]))
    assert _ask(cl)[1] == ["The AI couldn't answer: " + "y" * 200]
    # something that isn't the AI's kind of line: the reply ends properly, with a word about it
    for odd in (b"<html>", b"[1]"):
        _ai_says(monkeypatch, _Reply([odd]))
        lines, errors, text = _ask(cl)
        assert errors == ["The AI isn't answering right now."] and lines[-1] == {"done": True}, odd
        _ai_says(monkeypatch, _Reply([part, odd]))
        lines, errors, text = _ask(cl)
        assert text == "Your bill " and errors == ["The AI stopped answering."] and lines[-1] == {"done": True}, odd
    # an answer that comes whole is as it was
    _ai_says(monkeypatch, _Reply([part, {"message": {"content": "is due March 3 [1]."}, "done": False}, {"done": True}, {"error": "after the end"}]))
    lines, errors, text = _ask(cl)
    assert text == "Your bill is due March 3 [1]." and errors == [] and lines[-1] == {"done": True}


def test_ask_says_so_when_an_answer_just_ends(cl, monkeypatch):
    """Ollama hangs up without its closing line when a model only repeats itself, and closes an answer that got too
    long like any other: both looked like a whole answer. So did one with nothing in it."""
    _file("W1/In/duke.pdf", title="Duke Energy bill", text_content="Duke Energy bill, due March 3")
    part = {"message": {"content": "Your bill "}, "done": False}
    end = {"message": {"content": ""}, "done": True}
    for said, text, why in (
            ([part], "Your bill ", "The AI stopped in the middle of the answer."),
            ([], "", "The AI gave no answer."),
            ([part, {**end, "done_reason": "length"}], "Your bill ", "The answer got too long and was cut off here."),
            ([end], "", "The AI gave no answer."),
            ([{**end, "done_reason": "length"}], "", "The AI gave no answer."),              # it thought until there was no room left
            ([part, {**end, "done_reason": "stop"}], "Your bill ", None),
            ([{"message": {"content": "All of it at once."}, "done": True}], "All of it at once.", None)):
        _ai_says(monkeypatch, _Reply(said))
        lines, errors, got = _ask(cl)
        assert got == text and errors == ([why] if why else []) and lines[-1] == {"done": True}, said
        assert sum("done" in x for x in lines) == 1
    # another program at that address, with a "message" of its own kind: the reply isn't cut off
    for odd in ({"object": "error", "message": "no such route"}, {"message": ["?"]}):
        _ai_says(monkeypatch, _Reply([odd]))
        lines, errors, got = _ask(cl)
        assert errors == ["The AI isn't answering right now."] and lines[-1] == {"done": True}, odd
