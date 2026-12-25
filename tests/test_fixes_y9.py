"""Faults in Review, History, copies, search, albums, photos and in what is counted. Each test here failed before its
fix. Where the fault is in a page of the web app (app/web/src, which has no tests of its own) the test reads the page's
source."""
import os
import re
import shutil

import pytest

from conftest import ROOT, client, reset_db

OTHER = "Another-Strong-Pass-88"


def _sweep():
    """What these tests put under the data folder (and the home folders other tests left there)."""
    from onenas import config, memo
    for n in os.listdir(config.DATA_ROOT) if os.path.isdir(config.DATA_ROOT) else []:
        if n.startswith(("Y9", "Users", "_to_delete")):
            shutil.rmtree(os.path.join(config.DATA_ROOT, n), ignore_errors=True)
    memo.forget()


@pytest.fixture()
def cl():
    """A signed-in client on an empty library. Nothing of what a test puts on the NAS is left afterwards: the test
    files after this one scan all of it."""
    reset_db()
    _sweep()
    yield client(addons=())
    _sweep()


def _page(name):
    """A page of the web app, as it is written."""
    with open(os.path.join(ROOT, "app", "web", "src", name), encoding="utf-8") as f:
        return f.read()


def _between(text, start, end):
    """The part of a page from `start` up to the next `end`."""
    at = text.index(start)
    return text[at:text.index(end, at + len(start))]


def _rows(sql, *args):
    from onenas import db
    with db.connect() as c:
        return [dict(r) for r in c.execute(sql, args)]


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _file(rel, body=b"x", **cols):
    """A file on the NAS and in the index, as if it had been read."""
    os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
    with open(_full(rel), "wb") as f:
        f.write(body)
    cols = {"path": rel, "name": os.path.basename(rel), "ext": os.path.splitext(rel)[1].lower(), "status": "done", "size": len(body), **cols}
    return _rows(f"INSERT INTO items ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id", *cols.values())[0]["id"]


def _account(cl, name, role="editor", **more):
    assert cl.post("/api/accounts", json={"name": name, "password": OTHER, "role": role, **more}).status_code == 200
    return next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == name)


def _signin(name):
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


# ---------------------------------------------------------------- History: the moves before the newest 300
def _moved(n, ago, batch=None, where="Y9/In"):
    """n moves in History, the first of them `ago` seconds old and each a second older than the one before."""
    return [r["id"] for r in _rows(
        """INSERT INTO moves (from_path, to_path, moved_at, batch)
           SELECT %s || '/' || k || '.pdf', 'Y9/Bills/' || k || '.pdf', now() - make_interval(secs => %s + k), %s FROM generate_series(1, %s) k
           RETURNING id""", where, ago, batch, n)]


def _history(cl, **more):
    """What the History page gets when it asks as it does: the moves, and how many rows it makes of them (a rename or a
    move done in one go is one row)."""
    r = cl.get("/api/moves", params={"days": 90, "whole": 1, **more})
    assert r.status_code == 200, r.text[:300]
    got = r.json()
    return got, [m for i, m in enumerate(got) if not m["batch"] or m["batch"] not in {x["batch"] for x in got[:i]}]


def test_history_gives_the_moves_before_the_ones_it_has(cl):
    """320 files were filed today. History got the newest 300, said nothing of the rest, and had no way to them."""
    ids = _moved(320, 0)
    got, rows = _history(cl, limit=301)                       # one more than a part of the page holds: are there older ones?
    assert [m["id"] for m in got] == ids[:301] and len(rows) == 301
    older, _ = _history(cl, limit=301, before=ids[299])       # ...then the ones before the last row that's shown
    assert [m["id"] for m in older] == ids[300:]
    assert _history(cl, limit=301, before=ids[-1])[0] == []
    # asked as the iPhone app asks, and as an older page did, the answer is what it was: the newest, a plain list
    assert [m["id"] for m in cl.get("/api/moves", params={"days": 90}).json()] == ids[:300]
    assert [m["id"] for m in cl.get("/api/moves", params={"days": 90, "limit": 2000}).json()] == ids
    assert [m["id"] for m in cl.get("/api/moves", params={"days": 90, "limit": 5, "before": ids[9]}).json()] == ids[10:15]


def test_a_rename_done_in_one_go_is_one_row_of_history(cl):
    """Ten days ago one file was moved, yesterday 350 photos were renamed in one go. History's 300 moves were all of
    the rename: one row on the page, and the move before it could no longer be undone there."""
    old = _moved(1, 10 * 86400)
    rename = _moved(350, 86400, "rename-y9")
    got, rows = _history(cl, limit=301)
    assert [m["id"] for m in got] == rename + old and [m["id"] for m in rows] == [rename[0], old[0]]
    # each row counts as one, whatever it holds, and what was done in one go is never cut in two
    new = _moved(3, 0)
    got, rows = _history(cl, limit=4)
    assert [m["id"] for m in got] == new + rename and len(rows) == 4
    assert [m["id"] for m in _history(cl, limit=4, before=rows[-1]["id"])[0]] == old
    assert [m["id"] for m in _history(cl, limit=3)[0]] == new


def test_a_move_made_while_a_rename_ran_is_neither_left_out_nor_shown_twice(cl):
    """A rename of many files takes a while, and somebody else may move a file meanwhile. The rename's row is where
    its newest move is; what comes after that row is asked for by that move."""
    from onenas import db
    first, between, last = _moved(2, 60, "rename-y9"), _moved(1, 40), _moved(2, 20, "rename-y9")
    with db.connect() as c:                                   # two moves of the very same moment keep their order
        c.execute("UPDATE moves SET moved_at = (SELECT moved_at FROM moves WHERE id = %s) WHERE id = %s", (last[1], last[0]))
    got, rows = _history(cl, limit=1)
    assert sorted(m["id"] for m in got) == sorted(first + last) and [m["id"] for m in rows] == [last[1]]
    assert [m["id"] for m in _history(cl, limit=1, before=rows[0]["id"])[0]] == between
    assert _history(cl, limit=1, before=between[0])[0] == []


def test_history_in_parts_is_of_the_moves_an_account_may_see(cl):
    """Another account's History is made of the moves it may see, part by part: a row isn't counted for it, and
    then left out."""
    _account(cl, "Mom"), _account(cl, "Dad")
    mine, theirs = _moved(2, 30, "rename-y9"), _moved(2, 20, "rename-y9", where="Users/Dad/In")
    hidden, seen = _moved(3, 10, where="Users/Dad/In"), _moved(2, 0)
    mom = _signin("Mom")
    got, rows = _history(mom, limit=3)
    assert [m["id"] for m in got] == seen + mine and len(rows) == 3
    assert _history(mom, limit=3, before=rows[-1]["id"])[0] == []
    assert [m["id"] for m in _history(cl, limit=3)[0]] == seen + hidden[:1]              # the owner sees them all


def test_the_history_page_offers_the_older_moves():
    """What the page does with it: it asks for whole renames, a part at a time and one row more, and shows "Show older"
    when that row came. An Undo marks its row on the page as it is: asked anew, the page would be back at its newest
    part, and the row that was just undone off it."""
    js = _page("status.ts")
    part = _between(js, "async function historyPart(", "\n}\n")
    assert 'api<Move[]>(`/api/moves?days=${pref("history.days")}&whole=1&limit=${PART + 1}${last ? `&before=${last.id}` : ""}`)' in part
    assert "const here = onPage(\"history\"), last = older ? past.list[past.list.length - 1] : undefined;" in part
    assert "past = { list: [...(older ? past.list : []), ...list.slice(0, PART)], more: list.length > PART };" in part
    assert '${past.more ? `<div class="row" style="justify-content:center"><button class="sm" data-act="historyOlder">Show older</button></div>` : ""}' in _between(
        js, "function drawHistory()", "\n}\n")
    acts = js[js.index("export const actions"):]
    assert re.search(r"^  historyOlder: el => guard\(async \(\) => \{[^\n]*await historyPart\(true\);", acts, re.M)
    assert "viewHistory()" not in acts and acts.count("historyUndone(") == 2
    assert "historyUndone(m => m.batch === el.dataset.b && !left.has(m.id), here);" in _between(acts, "  undoBatch:", "\n  }),")
    assert re.search(r"^  undo: el => guard\(async \(\) => \{[^\n]*historyUndone\(m => m\.id === Number\(el\.dataset\.id\), here\);", acts, re.M)
