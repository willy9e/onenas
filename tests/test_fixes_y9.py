"""Faults in Review, History, copies, search, albums, photos and in what is counted. Each test here failed before its
fix. Where the fault is in a page of the web app (app/web/src, which has no tests of its own) the test reads the page's
source."""
import io
import json
import os
import re
import shutil
import time

import pytest
from psycopg.types.json import Jsonb

from conftest import ROOT, TEST_PASSWORD, add_addons, client, reset_db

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
    many, one = _between(acts, "  undoBatch:", "\n  }),"), _between(acts, "  undo:", "\n  }),")
    assert "historyUndone(m => m.batch === el.dataset.b && !left.has(m.id), here);" in many and "viewHistory()" not in many
    assert "historyUndone(m => m.id === Number(el.dataset.id), here);" in one


def test_undoing_a_put_back_shows_the_move_that_is(cl):
    """Undo on something that was put back from the Trash sends it there again as anything goes there: by a move of its
    own, the newest there is, with an Undo of its own. The page marked the row it was pressed on, and had no row for
    that one until it was opened again."""
    letter = _file("Y9/Docs/a.txt", b"a letter")
    assert cl.post("/api/fs/trash", json={"item_ids": [letter]}).status_code == 200
    assert cl.post("/api/trash/restore", json={"paths": [cl.get("/api/trash").json()["items"][0]["path"]]}).status_code == 200
    had, _ = _history(cl)
    said = cl.post(f"/api/moves/{had[0]['id']}/undo").json()
    now, _ = _history(cl)
    assert [m["id"] for m in now[1:]] == [m["id"] for m in had] and now[1]["undone_at"] and not now[0]["undone_at"]
    assert (now[0]["from_path"], now[0]["to_path"]) == ("Y9/Docs/a.txt", said["path"]) and said["path"].startswith("_to_delete/")
    # and by where it went the page knows that there's a row it hasn't got: pathText has another name only for what's in the Trash
    one = _between(_page("status.ts"), "\n  undo: el =>", "\n  historyOlder: el =>")
    assert "if (here() && pathText(r.path) !== r.path) await viewHistory();" in one


# ---------------------------------------------------------------- Duplicates: the folders that never count
def _copy(rel, same, size=1000, **cols):
    """A file as the index has it: every file with the same `same` holds the same, to the last byte."""
    cols = {"path": rel, "name": os.path.basename(rel), "ext": os.path.splitext(rel)[1].lower(), "status": "done", "size": size, "hash": same,
            "mtime": "2026-05-01T10:00:00+00:00", **cols}
    return _rows(f"INSERT INTO items ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id", *cols.values())[0]["id"]


def _copies():
    """Three sets of identical files. One is a set only by its copy in the backup folder, one has a copy there."""
    _copy("Y9/Films/film.mkv", "film", 90_000), _copy("Y9-Backups/film.mkv", "film", 90_000)
    lease = [_copy(f"Y9/Papers/{n}.pdf", "lease", 5000) for n in ("lease", "lease (1)")]
    _copy("Y9-Backups/lease.pdf", "lease", 5000)
    return lease, [_copy(f"Y9/Papers/notes{n}.txt", "notes", 10) for n in "12"]


def test_duplicates_counts_no_copy_in_a_folder_that_never_counts(cl, monkeypatch):
    """"Folders that never count" (where the backups are, say) took the copies in them off the page, and left them in
    its top line: "3 sets of identical files" stood over two. The page was cut out of all the sets, too: the one
    that frees most came first, and was a set only by its copy in the backup folder, so a first page of one was empty."""
    monkeypatch.setenv("ONENAS_MEMO", "1")          # answers are kept, as on a NAS: one account's must not reach another
    _account(cl, "Mom")
    lease, notes = _copies()
    every = (3, 90_000 + 2 * 5000 + 10)
    got = cl.get("/api/duplicates").json()
    assert (got["total_groups"], got["total_wasted"]) == every and [g["hash"] for g in got["groups"]] == ["film", "lease", "notes"]
    assert cl.put("/api/prefs", json={"dupes.exclude": ["Y9-Backups"]}).status_code == 200
    got = cl.get("/api/duplicates").json()
    assert (got["total_groups"], got["total_wasted"]) == (2, 5000 + 10)
    assert [(g["hash"], g["copies"], g["wasted"], sorted(f["id"] for f in g["files"])) for g in got["groups"]] == [
        ("lease", 2, 5000, lease), ("notes", 2, 10, notes)]
    # page by page, as the iPhone app reads it: every set once, and the end where the number says
    pages = [cl.get(f"/api/duplicates?limit=1&offset={o}").json() for o in range(3)]
    assert [[g["hash"] for g in p["groups"]] for p in pages] == [["lease"], ["notes"], []] and {p["total_groups"] for p in pages} == {2}
    # the option is each account's own: for somebody who didn't set it every copy counts, and the owner's stay the owner's
    mom = _signin("Mom").get("/api/duplicates").json()
    assert (mom["total_groups"], mom["total_wasted"]) == every and len(mom["groups"]) == 3
    assert cl.get("/api/duplicates").json()["total_groups"] == 2
    # a name that is taken as it's written: a folder called 100%_done isn't every folder that starts with 100
    _copy("Y9/100%_done/a.bin", "odd", 700), _copy("Y9/100 undone/a.bin", "odd", 700), _copy("Y9/Papers/a.bin", "odd", 700)
    assert cl.put("/api/prefs", json={"dupes.exclude": ["Y9-Backups", "/Y9/100%_done/"]}).status_code == 200
    got = cl.get("/api/duplicates").json()
    assert (got["total_groups"], got["total_wasted"]) == (3, 5000 + 700 + 10)
    assert next(g for g in got["groups"] if g["hash"] == "odd")["copies"] == 2


def test_analytics_counts_the_copies_that_duplicates_counts(cl, monkeypatch):
    """Analytics' "Duplicates" figure, which leads to that page, was of every copy on the NAS: of the ones in the
    folders that never count as well."""
    monkeypatch.setenv("ONENAS_MEMO", "1")          # the totals are kept once for everybody: this figure isn't one of them
    _account(cl, "Mom")
    _copies()
    figure = lambda who: who.get("/api/analytics").json()["index"]["cleanup"]["duplicates"]
    assert figure(cl) == {"files": 4, "bytes": 90_000 + 2 * 5000 + 10}
    assert cl.put("/api/prefs", json={"dupes.exclude": ["Y9-Backups"]}).status_code == 200
    assert figure(cl) == {"files": 2, "bytes": 5000 + 10}
    top = cl.get("/api/duplicates").json()
    assert top["total_wasted"] == figure(cl)["bytes"]                           # the two pages say the same
    assert figure(_signin("Mom")) == {"files": 4, "bytes": 90_000 + 2 * 5000 + 10}      # each account's own: Mom didn't set it
    assert figure(cl) == {"files": 2, "bytes": 5000 + 10}


def test_one_set_of_identical_files_is_called_one_set():
    """The top line of Duplicates said "1 sets of identical files", and Analytics "1 extra copies"."""
    js = _between(_page("review.ts"), "export async function viewDupes()", "\n}\n")
    assert '<span id="dtop">${dupTop()}</span>' in js and "sets: d.total_groups" in js
    assert '<b>${dupNow.sets.toLocaleString()}</b> set${dupNow.sets === 1 ? "" : "s"} of identical files' in _page("review.ts")
    js = _between(_page("analytics.ts"), "export async function viewAnalytics()", "\n}\n")
    assert 'copies = `${extra.toLocaleString()} extra cop${extra === 1 ? "y" : "ies"}`;' in js and "extra copies" not in js
    assert '["Duplicates", fmtBytes(c.duplicates.bytes), copies, "#/dupes"]' in js and '`${copies} of ${extra === 1 ? "a file" : "files"} you already have`' in js


# ---------------------------------------------------------------- Review's History: Undo all
def test_undo_all_says_how_many_one_press_takes(cl, monkeypatch):
    """History in Review offered "Undo all 7,412 matching" and asked about 7,412 decisions. One press takes the newest
    5,000 of them: the page says so now, on the button and in its question, as Approve does."""
    from onenas.routes import review
    js = _page("review.ts")
    most = re.search(r"^const RVH_MOST = (\d+);", js, re.M)
    assert most and int(most[1]) == review.BULK_UNDO_MAX, "the page has to know how many one press takes"
    assert "const rvhSome = (n: number) => n > RVH_MOST ? `the newest ${RVH_MOST.toLocaleString()} of ${n.toLocaleString()}` : n.toLocaleString();" in js
    assert '<button class="sm" data-act="rvhUndoAll">Undo ${d.total > RVH_MOST ? "" : "all "}${rvhSome(d.total)}${filtered ? " matching" : ""}</button>' in _between(
        js, "export async function viewReviewHistory()", "\n}\n")
    # the question names what's picked when rows were ticked, and what one press takes when it's everything that matches
    ask = _between(js, "export function rvhBulk(", "\n}\n")
    assert "const what = `${rows ? n.toLocaleString() : rvhSome(n)} decision${n === 1 ? \"\" : \"s\"}`;" in ask
    assert 'and ${n > RVH_MOST ? `those ${RVH_MOST.toLocaleString()} go` : "everything goes"} back in Review.`' in ask      # not "everything" of 7,412

    # what those words rely on: it's the newest that are taken, and the rest are still there for the next press
    monkeypatch.setattr(review, "BULK_UNDO_MAX", 3)
    ids = [_rows("""INSERT INTO suggestions (item_id, from_path, to_path, status, decided_at)
                    VALUES (%s, %s, 'Y9/Bills/' || %s, 'rejected', now() - make_interval(mins => %s)) RETURNING id""",
                 _file(f"Y9/In/{k}.pdf"), f"Y9/In/{k}.pdf", f"{k}.pdf", k)[0]["id"] for k in range(1, 6)]
    assert cl.get("/api/suggestions/history").json()["total"] == 5
    r = cl.post("/api/suggestions/undo", json={"filter": {"status": "", "q": ""}})
    assert r.status_code == 200 and r.json()["done"] == 3, r.text
    assert [s["status"] for s in _rows("SELECT status FROM suggestions WHERE id = ANY(%s) ORDER BY id", ids)] == ["pending"] * 3 + ["rejected"] * 2
    assert cl.get("/api/suggestions/history").json()["total"] == 2


# ---------------------------------------------------------------- Live Photos: on the Map, in an album, on a person's page, among the look-alikes
HERE = {"geo:lat": "48.2", "geo:long": "16.37"}


def _live(stem="IMG_0068", place=True, folder="Y9/Trip"):
    """A Live Photo as an iPhone leaves it on the NAS: a photo, and three seconds of video of the same name."""
    geo = HERE if place else {}
    return (_file(f"{folder}/{stem}.HEIC", b"the still", meta=Jsonb(geo)),
            _file(f"{folder}/{stem}.MOV", b"three seconds", meta=Jsonb({"Length": "0:03", **geo})))


def test_a_live_photo_is_one_pin_on_the_map(cl):
    """A Live Photo on the NAS was two pins on the Map, one upon the other: the photo, and the three seconds of video
    that the photo plays."""
    photo, _ = _live()
    film = _file("Y9/Trip/Arrival.MOV", b"a film", meta=Jsonb({"Length": "1:42", **HERE}))          # nobody's half: it keeps its pin
    alone = _file("Y9/Trip/IMG_0070.MOV", b"three seconds", meta=Jsonb({"Length": "0:03", **HERE}))  # ...and so does one whose photo is gone
    _, lost = _live("IMG_0071")                                 # ...or whose photo doesn't know where it was taken: it's the pin there is
    assert _rows("UPDATE items SET meta = '{}' WHERE path = 'Y9/Trip/IMG_0071.HEIC' RETURNING id")
    def pins():
        from onenas import memo
        memo.forget()                   # found now: the Map keeps its list for five minutes
        return {f["id"]: f["name"] for f in cl.get("/api/map/points").json()["files"]}
    shown = {photo: "IMG_0068.HEIC", film: "Arrival.MOV", alone: "IMG_0070.MOV", lost: "IMG_0071.MOV"}
    assert pins() == shown
    # a photo that an account hides: its video is no pin of its own then either, as it's no picture in Photos
    hidden, _ = _live("IMG_0072")
    assert _rows("UPDATE items SET sensitive = true WHERE id = %s RETURNING id", hidden)
    assert pins() == {**shown, hidden: "IMG_0072.HEIC"}
    assert cl.put("/api/prefs", json={"photos.sensitive": "hide"}).status_code == 200
    assert pins() == shown


def test_an_album_says_which_of_its_photos_is_a_live_photo(cl):
    """In Browse, Search and Photos a Live Photo plays its few seconds; put in an album it was a still like any other."""
    photo, clip = _live(place=False)
    plain = _file("Y9/Trip/IMG_0100.JPG", b"a photo")
    aid = cl.post("/api/albums", json={"name": "Trip", "items": [photo, plain]}).json()["id"]
    in_album = lambda who, a: {i["id"]: i.get("live_id") for i in who.get(f"/api/albums/{a}").json()["items"]}
    assert {f["id"]: f.get("live_id") for f in cl.get("/api/browse", params={"path": "Y9/Trip"}).json()["files"]}[photo] == clip      # Browse does
    assert in_album(cl, aid) == {photo: clip, plain: None}
    # a smart album is a search, and Search says it too
    smart = cl.post("/api/albums", json={"name": "From the trip", "smart": {"folder": "Y9/Trip", "kind": "image"}}).json()["id"]
    assert in_album(cl, smart) == {photo: clip, plain: None}

    # An album shared with somebody lends them the files that were put in it, and no others: where they can't open
    # the video themselves the photo is a still, not one that says LIVE and plays nothing.
    mom = _account(cl, "Mom")
    _account(cl, "Dad")
    his, film = _live(place=False, folder="Users/Dad/Trip")
    as_dad, as_mom = _signin("Dad"), _signin("Mom")
    shared = as_dad.post("/api/albums", json={"name": "Dad's trip", "items": [his]}).json()["id"]
    assert as_dad.put(f"/api/albums/{shared}/share", json={"users": [mom]}).status_code == 200
    assert in_album(as_dad, shared) == {his: film}
    assert in_album(as_mom, shared) == {his: None} and as_mom.get(f"/api/file/{film}").status_code == 404
    assert as_mom.get(f"/api/albums/{shared}/file/{his}").status_code == 200          # the photo itself is lent to her


def test_a_persons_page_says_which_of_their_photos_is_a_live_photo(cl):
    """...and so it was on a person's page in People."""
    photo, clip = _live(place=False)
    pid = _rows("INSERT INTO people (name) VALUES ('Bob') RETURNING id")[0]["id"]
    _rows("INSERT INTO faces (item_id, box, score, embedding, person_id) VALUES (%s, %s, 0.9, %s::vector, %s) RETURNING id",
          photo, [0.2, 0.2, 0.3, 0.3], str([0.1] * 128), pid)
    assert [(p["id"], p.get("live_id")) for p in cl.get(f"/api/people/{pid}").json()["photos"]] == [(photo, clip)]
    # the page draws them with the tile Photos has, which shows LIVE and plays the video
    js = _page("people.ts")
    assert "(P.page?.photos ?? []).map(ph => nasTile(ph))" in js and "live_id?: number" in _between(_page("photos.ts"), "export const nasTile = (", ") =>")


def _alike(rel, look, sharp, **cols):
    """A photo OneNAS has looked at: the ones with the same `look` look alike."""
    return _file(rel, os.urandom(40), phash=look, sharp=sharp, px=12_000_000, hash=os.path.basename(rel), **cols)


def test_similar_photos_says_which_is_a_live_photo(cl):
    """Among look-alikes a Live Photo was a still too, though its few seconds are what tells two takes apart."""
    live = _alike("Y9/Trip/IMG_0068.HEIC", 77, 9.0)
    clip = _file("Y9/Trip/IMG_0068.MOV", b"three seconds", meta=Jsonb({"Length": "0:03"}))
    still = _alike("Y9/Trip/IMG_0069.HEIC", 77, 5.0)
    got = cl.get("/api/similar").json()
    assert got["total"] == 1 and {p["id"]: p.get("live_id") for p in got["groups"][0]["photos"]} == {live: clip, still: None}


def test_albums_and_similar_photos_draw_a_live_photo_as_photos_does():
    """What the pages do with it: the tile says LIVE and carries the video's address, which is all the playing needs
    (photos.ts plays whatever is marked so, on a hover or a long press)."""
    album = _page("albums.ts")
    tile = _between(album, "function tileFor(", "\n}\n")
    assert 'const live = it.live_id && pref("photos.live") && !S.selecting ? it.live_id : null;' in tile      # the tick box sits where LIVE does
    assert '${live ? " islive" : ""}' in tile and '${live ? `data-live-src="/api/file/${live}"` : ""}' in tile
    assert '${live ? `<span class="livebadge">LIVE</span>` : ""}' in tile
    big = _between(album, "function lightbox(", "\n}\n")
    assert '<div class="lbmedia islive" data-live-src="/api/file/${live}" style="display:block">${still}<span class="livebadge">LIVE</span></div>' in big
    shot = _between(_page("similar.ts"), "const shot = (", "\n};\n")
    assert 'p.live_id && pref("photos.live")' in shot and 'data-live-src="/api/file/${p.live_id}"' in shot and '<span class="livebadge">LIVE</span>' in shot
    assert "live_id?: number" in _between(_page("types.ts"), "export interface SimilarGroup {", "\n")
    assert re.search(r"document\.addEventListener\(\"pointerdown\", e => \{\s*const el = \(e\.target as Element\)\.closest<HTMLElement>\(\"\.islive, \.hoverplay\"\);", _page("photos.ts"))


def _suggest(item, to):
    """A suggestion that waits in Review: this file, to there."""
    return _rows("INSERT INTO suggestions (item_id, from_path, to_path, confidence) SELECT id, path, %s, 0.9 FROM items WHERE id = %s RETURNING id",
                 to, item)[0]["id"]


def test_a_folder_typed_on_a_review_card_is_checked_as_new_folder_in_browse_checks_one(cl):
    """What's typed into a card's "To" box may name folders that aren't there yet, and the move makes them. They were
    made under any name at all, and a place no disk can make was answered in the disk's words, with the card failed."""
    os.makedirs(_full("Y9/Bills"))
    scan = _file("Y9/In/scan.pdf", b"%PDF-1.7")
    sid = _suggest(scan, "Y9/Bills/scan.pdf")
    yes = lambda to: (lambda r: (r.status_code, r.json().get("detail") or r.json()))(cl.post(f"/api/suggestions/{sid}/approve", json={"to_path": to}))
    names = 'Names can\'t be empty or use \\ / : * ? " < > |'
    assert cl.post("/api/fs/folder", json={"path": "Y9/Bills", "name": "What? *new* <2024>"}).json()["detail"] == names       # Browse says
    assert yes("Y9/Bills/What? *new* <2024>/scan.pdf") == (400, names)
    assert yes("Y9/Bills/2024/a: b/") == (400, names)                   # at any depth, and when a folder is all that's typed
    assert yes("Y9/Bills/" + "y" * 300 + "/scan.pdf") == (400, "That name is too long. Use a shorter one.")
    _file("Y9/Bills/note.txt", b"a note")
    assert yes("Y9/Bills/note.txt/2024/scan.pdf") == (400, "Y9/Bills/note.txt is a file, and files can only go into a folder")
    # Each was said before anything was tried: nothing is made, the file is where it was and its card waits as before
    assert sorted(os.listdir(_full("Y9/Bills"))) == ["note.txt"] and os.path.isfile(_full("Y9/In/scan.pdf"))
    assert _rows("SELECT status, error FROM suggestions WHERE id = %s", sid) == [{"status": "pending", "error": None}]

    # Of a locked folder nobody is told what's in it: that it's locked is all there is to say
    os.makedirs(_full("Y9/Vault"))
    with open(_full("Y9/Vault/secret.txt"), "wb") as f:
        f.write(b"a secret")
    assert cl.post("/api/locked", json={"path": "Y9/Vault"}).status_code == 200
    assert yes("Y9/Vault/secret.txt/2024/scan.pdf") == yes("Y9/Vault/nothing/2024/scan.pdf") == (400, "That's in a locked folder")

    # A folder that's there under such a name (the network share lets more through) is as good as any, and so is a new
    # one made in it
    os.makedirs(_full("Y9/Bills/Tax: 2024"))
    assert yes("Y9/Bills/Tax: 2024/Receipts/scan.pdf") == (200, {"to_path": "Y9/Bills/Tax: 2024/Receipts/scan.pdf"})
    assert os.path.isfile(_full("Y9/Bills/Tax: 2024/Receipts/scan.pdf"))


def test_a_place_onenas_suggested_itself_goes_as_its_written(cl):
    """Only what somebody typed is checked so: a suggestion nobody changed is approved as it was before."""
    os.makedirs(_full("Y9/Bills"))
    scan = _file("Y9/In/scan.pdf", b"%PDF-1.7")
    sid = _suggest(scan, "Y9/Bills/Tax: 2024/scan.pdf")
    r = cl.post(f"/api/suggestions/{sid}/approve", json={"to_path": "Y9/Bills/Tax: 2024/scan.pdf"})          # the page sends the card's place back
    assert (r.status_code, r.json()) == (200, {"to_path": "Y9/Bills/Tax: 2024/scan.pdf"})


def test_changing_a_cards_file_name_doesnt_question_the_folder_onenas_suggested(cl):
    """A rule's folder can have such a name ("Tax: 2024"), and approving the card as it stands makes it. With only the
    file's name changed on the card it was refused, for a name nobody had typed."""
    os.makedirs(_full("Y9/Bills"))
    card = lambda n, folder: _suggest(_file(f"Y9/In/scan{n}.pdf", b"%PDF-1.7 " + str(n).encode()), f"{folder}/scan{n}.pdf")
    yes = lambda sid, to: (lambda r: (r.status_code, r.json().get("detail") or r.json()["to_path"]))(cl.post(f"/api/suggestions/{sid}/approve", json={"to_path": to}))
    names = 'Names can\'t be empty or use \\ / : * ? " < > |'
    # what's typed is checked as before: a folder in that one, another one beside it, and the same words in another place
    sid = card(1, "Y9/Bills/Tax: 2024")
    assert yes(sid, "Y9/Bills/Tax: 2024/Q1: spring/scan1.pdf") == yes(sid, "Y9/Bills/Tax: 2025/scan1.pdf") == (400, names)
    assert yes(sid, "Y9/Bills/Old/Tax: 2024/scan1.pdf") == (400, names) and os.listdir(_full("Y9/Bills")) == []
    # the suggested one isn't: with another name for the file, with none, or with a new folder in it
    preview = cl.get(f"/api/suggestions/{sid}/rule", params={"to": "Y9/Bills/Tax: 2024/Receipt.pdf"})        # "Always file ones like this here"
    assert (preview.status_code, preview.json().get("folder")) == (200, "Y9/Bills/Tax: 2024")
    assert yes(sid, "Y9/Bills/Tax: 2024/Receipt.pdf") == (200, "Y9/Bills/Tax: 2024/Receipt.pdf") and os.path.isfile(_full("Y9/Bills/Tax: 2024/Receipt.pdf"))
    assert yes(card(2, "Y9/Bills/Who?"), "Y9/Bills/Who?/") == (200, "Y9/Bills/Who?/scan2.pdf")
    assert yes(card(3, "Y9/Bills/What?"), "Y9/Bills/What?/2024/scan3.pdf") == (200, "Y9/Bills/What?/2024/scan3.pdf")


def test_keeping_one_of_similar_photos_says_how_many_were_gone_already(cl):
    """Similar photos' list can be minutes old on the page. A photo on it that went to the Trash meanwhile (in another
    tab, by somebody else) was passed over without a word: a card of three answered "Kept one; 1 in the Trash"."""
    best, second, third = (_alike(f"Y9/Burst/{n}.jpg", 91, sharp) for n, sharp in (("a", 9.0), ("b", 5.0), ("c", 4.0)))
    assert {p["id"] for p in cl.get("/api/similar").json()["groups"][0]["photos"]} == {best, second, third}       # what the page has
    assert cl.post("/api/fs/trash", json={"item_ids": [third]}).status_code == 200 and not os.path.exists(_full("Y9/Burst/c.jpg"))
    # It's counted, and not put among those that couldn't be moved: the page keeps those on the card to try again
    assert cl.post("/api/similar/keep", json={"keep": best, "remove": [second, third]}).json() == {"trashed": 1, "failed": [], "gone": 1}
    assert os.path.isfile(_full("_to_delete/Y9/Burst/b.jpg")) and os.path.isfile(_full("Y9/Burst/a.jpg"))
    # A number that's nobody's, or somebody else's, is the same to whoever asks. And when all were there, nothing is said
    one, two = _alike("Y9/Burst/d.jpg", 92, 9.0), _alike("Y9/Burst/e.jpg", 92, 5.0)
    assert cl.post("/api/similar/keep", json={"keep": one, "remove": [987654321]}).json() == {"trashed": 0, "failed": [], "gone": 1}
    assert cl.post("/api/similar/keep", json={"keep": one, "remove": [two]}).json() == {"trashed": 1, "failed": []}

    # The page adds it to what it says, also when some couldn't be moved
    keep = _between(_page("similar.ts"), "  simKeep: el =>", "\n  simSkip:")
    assert 'failed?: { id: number; error: string }[]; gone?: number }>("/api/similar/keep"' in keep
    assert 'const done = `Kept one; ${r.trashed} in the Trash${r.gone ? ` · ${r.gone} ${r.gone === 1 ? "was" : "were"} already gone` : ""}`;' in keep
    assert "if (!stuck.length) { toast(done); simLess(card); card?.remove(); await simNext(); return; }" in keep
    assert "toast(`${done} · ${stuck.length} couldn't be moved: ${stuck[0]?.error}`, 9000);" in keep


def test_a_size_typed_with_a_comma_is_searched_for(cl):
    """Search's size boxes ask a phone for its number keys, and where the language writes 0,5 those have no point: the
    half megabyte went to the NAS as typed, which reads a point only ("size_min isn't a number of megabytes")."""
    _file("Y9/Sizes/small.txt", b"x" * 10)
    _file("Y9/Sizes/large.bin", b"x" * (1024 * 1024))
    found = lambda q: cl.get(f"/api/search?folder=Y9/Sizes&{q}")
    assert found("size_min=0,5").status_code == 400                         # the NAS has it with a point, from the iPhone app too
    # the page makes it one, where there's no doubt what's meant
    js = _page("search.ts")
    rule = _between(js, "export const megabytes = (typed: string) =>", ";\n")
    is_decimal, could_be_thousands = (re.compile(x) for x in re.findall(r"/(\^[^/]+\$)/\.test\(typed\)", rule))
    assert rule.endswith('.test(typed) && !/^[+-]?[1-9]\\d{0,2},\\d{3}$/.test(typed) ? typed.replace(",", ".") : typed')
    megabytes = lambda typed: typed.replace(",", ".") if is_decimal.search(typed) and not could_be_thousands.search(typed) else typed
    assert [megabytes(t) for t in ("0,5", "1,5", ",5", "12,25", "0,125", "1000,5", "1,0245", "-0,5")] == \
        ["0.5", "1.5", ".5", "12.25", "0.125", "1000.5", "1.0245", "-0.5"]
    assert [megabytes(t) for t in ("0.5", "3", "1e3", "")] == ["0.5", "3", "1e3", ""]              # what was right stays
    # A comma that could as well part the thousands, or one beside a point, is anybody's guess: those go as they
    # were typed, and the NAS goes on saying that it can't read them
    for unsure in ("1,024", "12,345", "100,000", "1.024,5", "1,024.5", "1,024,000", "5,", "1 024,5"):
        assert megabytes(unsure) == unsure and found("size_min=" + unsure).status_code == 400, unsure
    assert 'if (act === "fin" && el.dataset.k) setParams({ [el.dataset.k]: el.dataset.k.startsWith("size_") ? megabytes(el.value.trim()) : el.value.trim() });' in _page("events.ts")
    # and what the page sends then finds what it should
    for typed, names in (("0,5", ["large.bin"]), ("1,5", []), (",5", ["large.bin"])):
        r = found("size_min=" + megabytes(typed))
        assert r.status_code == 200 and [x["name"] for x in r.json()["results"]] == names, typed


def test_a_folder_called_users_elsewhere_on_the_volume_is_nobodys_home(cl, monkeypatch):
    """The daily measuring walks the whole volume, where OneNAS's own folder is one of several. So that no other
    account's home folder is named, anything under a "Users/<name>" anywhere on the volume was left out for all but
    the owner: a share of that name beside OneNAS's folder, the backup on an old Mac's disk that was copied there."""
    from onenas import analytics, config, db
    _account(cl, "Ann"), _account(cl, "Bob")
    ann, bob = _signin("Ann"), _signin("Bob")
    top = _full("Y9/volume")
    monkeypatch.setattr(analytics, "VOLUME_HOST", "/volume1")
    volume = lambda who: who.get("/api/analytics").json()["volume"]
    folders = lambda who: {f["path"] for f in volume(who)["folders"]}
    backups = lambda who: {b["path"] for b in volume(who)["backups"]}

    def measure(walked, nas, *more):
        monkeypatch.setattr(analytics, "VOLUME", walked)
        monkeypatch.setattr(config, "DATA_ROOT", nas)
        for rel in ("nas/Users/Bob/Macs/Bob's MacBook.sparsebundle/bands/0", "nas/Users/Ann/a.bin", "nas/Shared/a.bin",
                    "Users/Guest/film.bin",                                 # the NAS's own share of that name
                    "Old Mac/Users/Bob/Backups.backupdb/2019/a.bin", *more):          # a disk that was copied here
            os.makedirs(os.path.dirname(f"{top}/{rel}"), exist_ok=True)
            with open(f"{top}/{rel}", "wb") as f:
                f.write(b"x")
        with db.connect() as c:
            analytics.scan_volume(c)
    measure(top, top + "/nas")
    macbook, old_mac = "/volume1/nas/Users/Bob/Macs/Bob's MacBook.sparsebundle", "/volume1/Old Mac/Users/Bob/Backups.backupdb"
    assert backups(cl) == backups(bob) == {macbook, old_mac}
    assert backups(ann) == {old_mac}                            # Bob's own stays his; the old Mac's is nobody's home
    assert folders(cl) == folders(ann) == folders(bob) == {"nas/Users", "nas/Shared", "Users/Guest", "Old Mac/Users"}
    assert volume(cl).keys() == volume(ann).keys() and not {"home", "host"} & volume(cl).keys()         # the answer is what it was

    # Where the walk can't say where OneNAS's folder is, nothing under a Users/<name> is named, as before: a measuring
    # from before it said so (the NAS keeps the last one), or one that stopped before it got there
    with db.connect() as c:
        kept = json.loads(db.get_state(c, "analytics_volume"))
        assert (kept.pop("home"), kept.pop("host")) == ("nas", "/volume1")
        db.set_state(c, "analytics_volume", json.dumps(kept))
    assert backups(ann) == set() and folders(ann) == {"nas/Users", "nas/Shared", "Old Mac/Users"} and backups(cl) == {macbook, old_mac}
    # Nor is a private folder named that shows a second time, as on pooled drives, where each drive is on the volume
    # beside the pool: there it's found by what's in it
    twice = "/volume1/disk1/nas/Users/Bob/Macs/Bob's MacBook.sparsebundle"
    measure(top, top + "/nas", "disk1/nas/Users/Bob/Macs/Bob's MacBook.sparsebundle/bands/0")
    assert backups(ann) == {old_mac} and backups(bob) == backups(cl) == {macbook, old_mac, twice}
    # And when the volume isn't there to be walked, OneNAS's own folder is: what's in it is whose it is
    measure("/tmp/does-not-exist", top + "/nas")
    assert folders(ann) == {"Users/Ann", "Shared"} and folders(bob) == {"Users/Bob", "Shared"} and folders(cl) == {"Users/Ann", "Users/Bob", "Shared"}
    assert backups(ann) == set() and backups(bob) == {"/volume1/Users/Bob/Macs/Bob's MacBook.sparsebundle"}


def test_a_backup_that_was_put_away_is_still_whose_it_was(cl, monkeypatch):
    """What goes into the Trash lies in there by the path it had, and so do the originals of scans. The backup of Bob's
    Mac, set aside from his home folder, is under _to_delete/Users/Bob then, which isn't in OneNAS's own Users: looked
    at like that it was nobody's, and Analytics named it to every account."""
    from onenas import analytics, config, db
    _account(cl, "Ann"), _account(cl, "Bob")
    ann, bob = _signin("Ann"), _signin("Bob")
    top, his, ours = _full("Y9/volume"), "Users/Bob/Macs/Bob's MacBook.sparsebundle", "Shared/Old Mac/Users/Bob/Backups.backupdb"
    monkeypatch.setattr(analytics, "VOLUME_HOST", "/volume1"), monkeypatch.setattr(config, "DATA_ROOT", top + "/nas")
    for rel in (f"nas/_to_delete/{his}", f"nas/_to_delete/{ours}", "nas/_originals/Users/Bob/Phone backup",
                f"disk1/nas/_to_delete/{his}",                                  # pooled drives: each is on the volume too
                "nas/Users/Bob/FileHistory", "nas/Drive 2/nas/Users/Bob/FileHistory"):          # a drive that has OneNAS's folder in it again
        os.makedirs(f"{top}/{rel}")
        with open(f"{top}/{rel}/a.bin", "wb") as f:
            f.write(b"x")

    def named(who):
        vol = who.get("/api/analytics").json()["volume"]
        return {b["path"] for b in vol["backups"]}, {f["path"] for f in vol["folders"]}
    for walked, nas in ((top, "/volume1/nas"), ("/tmp/does-not-exist", "/volume1")):          # the whole volume, and OneNAS's folder alone
        monkeypatch.setattr(analytics, "VOLUME", walked)
        with db.connect() as c:
            analytics.scan_volume(c)
        private = {f"{nas}/_to_delete/{his}", f"{nas}/Users/Bob/FileHistory", f"{nas}/Drive 2/nas/Users/Bob/FileHistory",
                   *([f"/volume1/disk1/nas/_to_delete/{his}"] if walked == top else ["/volume1/_originals/Users/Bob/Phone backup"])}
        assert named(cl)[0] == named(bob)[0] == {*private, f"{nas}/_to_delete/{ours}"}
        assert named(ann)[0] == {f"{nas}/_to_delete/{ours}"}            # a copied Mac's disk is nobody's home in the Trash either
        assert "nas/_to_delete" in named(ann)[1] or walked != top      # and how much room the Trash takes is told as before


def test_a_small_picture_a_browser_kept_isnt_shown_for_another_file_after_a_restore(cl):
    """After a backup of another NAS is restored, a number that was one file's is another's, and a browser may keep a small
    picture for a week under its number. It keeps it for the sign-in it was fetched with (Vary: Cookie), and a sign-in is
    a row in the database: with another NAS's database in place there's none of this one's, so the browser signs in again,
    has another cookie, and asks for the picture anew. Nothing was changed for this: it's what holds it together."""
    from PIL import Image
    from onenas import auth
    buf = io.BytesIO()
    Image.new("RGB", (60, 40), "navy").save(buf, "JPEG")
    pic = _file("Y9/a.jpg", buf.getvalue())
    kept = cl.get(f"/api/thumb/{pic}")
    assert kept.status_code == 200 and kept.headers["cache-control"] == "private, max-age=604800"
    assert [v.strip().lower() for v in kept.headers["vary"].split(",")] == ["cookie"]
    # A restore puts the whole database of the backup in this one's place, sign-ins and all: it carries none over
    with open(os.path.join(ROOT, "backup", "backup.sh"), encoding="utf-8") as f:
        assert "sessions" not in f.read()
    before = cl.cookies.get(auth.COOKIE)
    assert before and [r["n"] for r in _rows("SELECT count(*) AS n FROM sessions")] == [1]
    _rows("DELETE FROM sessions RETURNING 1")                               # the other NAS never knew this browser
    assert cl.get(f"/api/thumb/{pic}").status_code == 401
    auth.reset_limits()
    assert cl.post("/api/login", json={"password": TEST_PASSWORD}).status_code == 200
    assert cl.cookies.get(auth.COOKIE) not in (None, before) and cl.get(f"/api/thumb/{pic}").status_code == 200


# ---------------------------------------------------------------- the clean-up, and a twin the bit-rot check found damaged
BACKUP, SHOT, RETAKE = "Y9/Phone backup/IMG_1.jpg", "Y9/P/IMG_1.jpg", "Y9/P/IMG_2.jpg"


def _shot(rel, body, minute, look, sharp):
    """A photo taken in one minute of an afternoon ten days ago, on the disk and in the index as a scan and the look at it
    leave it: what it looks like (64 bits), and how sharp it is."""
    from onenas import extract
    i = _file(rel, body, phash=look, sharp=sharp, px=12_000_000)
    then = time.time() - 10 * 86400 + minute * 60
    os.utime(_full(rel), (then, then))
    _rows("UPDATE items SET mtime = to_timestamp(%s), hash = %s WHERE id = %s RETURNING id", os.stat(_full(rel)).st_mtime, extract.file_hash(_full(rel), len(body)), i)
    return i


def _retaken(*firsts):
    """The first shot of something, once in each of these places, and the retake a minute later, which is sharper."""
    for n, rel in enumerate(firsts):
        _shot(rel, b"\xff\xd8 the first shot", n / 60, 0b1111, 100)
    _shot(RETAKE, b"\xff\xd8 the second shot, a retake", 1, 0b1100, 300)


def _rot(rel):
    """What a failing disk does to a file: other bytes in it, at the same size and date. The bit-rot check finds that."""
    from onenas import db, integrity
    st = os.stat(_full(rel))
    with open(_full(rel), "r+b") as f:
        f.write(b"\0" * (st.st_size // 2))
    os.utime(_full(rel), ns=(st.st_atime_ns, st.st_mtime_ns))
    with db.connect() as c:
        assert integrity.check_one(c, c.execute("SELECT * FROM items WHERE path = %s", (rel,)).fetchone()) == "bad"


def _cleanup(cl):
    """The clean-up's list, as its page is given it: for each of its sections, the files in it (their numbers by their places)."""
    return {g["key"]: {i["path"]: i["id"] for i in g["items"]} for g in cl.get("/api/cleanup").json()["groups"]}


def _clear(cl, listed, *rels):
    """These files ticked on that list, and "Move to Trash" pressed: how many went, and what is said of the others."""
    ticked = [(key, i) for key, files in listed.items() for rel, i in files.items() if rel in rels]
    assert len(ticked) == len(rels)
    r = cl.post("/api/cleanup/trash", json={"ids": [i for _, i in ticked], "similar": [i for key, i in ticked if key == "similar"]})
    assert r.status_code == 200, r.text[:300]
    return r.json()["trashed"], r.json()["errors"]


def _there(*rels):
    return [r for r in rels if os.path.isfile(_full(r))]


@pytest.mark.parametrize("damaged", (SHOT, BACKUP))
def test_the_clean_up_clears_a_photo_for_the_better_shot_though_its_twin_was_found_damaged(cl, damaged):
    """A damaged file is no copy of anything, so the clean-up lists its good twin for what else it is: the lesser one of two
    shots, with the retake to keep. Ticked there it stayed all the same, "the one that would stay may be damaged": but only
    when its place had the longer name of the two, which made it the one that's called the extra copy."""
    _retaken(SHOT, BACKUP)
    good = BACKUP if damaged == SHOT else SHOT
    _rot(damaged)
    listed = _cleanup(cl)
    assert {key: list(files) for key, files in listed.items()} == {"similar": [good]}
    assert _clear(cl, listed, good) == (1, [])
    assert _there(SHOT, BACKUP, RETAKE) == [damaged, RETAKE]


def test_all_that_the_clean_up_lists_goes_for_the_better_shot(cl):
    """The first shot is there three times, and one of those was found damaged. Of the two good ones the clean-up lists one as
    an extra copy and the other as the lesser shot: all of it ticked, both go. The damaged one and the retake stay."""
    album = "Y9/Phone backup/Album/IMG_1.jpg"
    _retaken(SHOT, BACKUP, album)
    _rot(SHOT)
    listed = _cleanup(cl)
    assert {key: list(files) for key, files in listed.items()} == {"duplicates": [album], "similar": [BACKUP]}
    assert _clear(cl, listed, album, BACKUP) == (2, [])
    assert _there(SHOT, BACKUP, album, RETAKE) == [SHOT, RETAKE]


@pytest.mark.parametrize("since", ("its twin was found damaged", "the retake was found damaged too", "the retake was deleted"))
def test_the_last_good_one_stays_in_the_clean_up_when_its_twin_was_found_damaged(cl, since):
    """What must not come of that. Ticked as an extra copy, on a list from before its twin was found damaged, it's the only
    good one there is by now: that a retake stays isn't what was asked. And ticked for the retake it goes only while that one
    is there, and a good one itself."""
    _retaken(SHOT, BACKUP)
    if since == "its twin was found damaged":
        listed = _cleanup(cl)
        assert {key: list(files) for key, files in listed.items()} == {"duplicates": [BACKUP], "similar": [SHOT]}
        _rot(SHOT)
    else:
        _rot(SHOT)
        listed = _cleanup(cl)
        assert {key: list(files) for key, files in listed.items()} == {"similar": [BACKUP]}
        if "damaged" in since:
            _rot(RETAKE)
        else:
            os.rename(_full(RETAKE), _full("Y9/elsewhere.jpg"))
    n, said = _clear(cl, listed, BACKUP)
    assert n == 0 and _there(SHOT, BACKUP) == [SHOT, BACKUP]
    assert len(said) == 1 and said[0].startswith(BACKUP + ": ") and "bit-rot check" in said[0] and "Status" in said[0]


def test_an_extra_copy_stays_in_the_clean_up_when_the_other_one_was_deleted_since(cl):
    """The same with a list from before the other copy was deleted: "one copy of each is kept" is what it was ticked on, and
    it went, as the last there was of that shot, for a retake that only looks like it. Ticked under Similar photos, on the
    list as it is then, it goes."""
    _retaken(SHOT, BACKUP)
    listed = _cleanup(cl)
    assert {key: list(files) for key, files in listed.items()} == {"duplicates": [BACKUP], "similar": [SHOT]}
    assert cl.post("/api/fs/trash", json={"item_ids": [listed["similar"][SHOT]]}).json()["trashed"] == 1
    assert _clear(cl, listed, BACKUP) == (0, [BACKUP + ": its other copy isn't there any more, so it stays"])
    assert _there(SHOT, BACKUP, RETAKE) == [BACKUP, RETAKE]
    listed = _cleanup(cl)
    assert {key: list(files) for key, files in listed.items()} == {"similar": [BACKUP]}
    assert _clear(cl, listed, BACKUP) == (1, []) and _there(SHOT, BACKUP, RETAKE) == [RETAKE]


def test_the_clean_up_says_which_were_ticked_under_similar_photos(cl):
    """The NAS is told by the page: the same file, ticked on one list or on the other, is asked for with the same number.
    Asked without that, as the iPhone app does, it's taken for an extra copy: the safe way."""
    _retaken(SHOT, BACKUP)
    _rot(SHOT)
    good = _cleanup(cl)["similar"][BACKUP]
    r = cl.post("/api/cleanup/trash", json={"ids": [good]}).json()
    assert r["trashed"] == 0 and "bit-rot check" in r["errors"][0] and _there(SHOT, BACKUP, RETAKE) == [SHOT, BACKUP, RETAKE]
    r = cl.post("/api/cleanup/trash", json={"ids": [good], "similar": ["all"]})
    assert r.status_code == 400 and "“similar” is a list of file numbers" in r.json()["detail"]
    press = _between(_page("cleanup.ts"), "cuTrash:", "toast(")
    assert 'g.key === "similar"' in press and "picked.has(id)" in press and "body: { ids: [...picked], similar }" in press


# ---------------------------------------------------------------- the activity log: what was done, not what was asked for
def _logged():
    """The activity log's lines about files, the first one first."""
    return [r["detail"] for r in _rows("SELECT detail FROM activity WHERE kind IN ('move', 'delete') ORDER BY id")]


def _said(cl, url, body, done):
    """Asks for something, sees that this many were done, and gives what the activity log says of it."""
    had = _logged()
    r = cl.post(url, json=body)
    assert r.status_code == 200, r.text[:300]
    n = r.json()[next(k for k in ("moved", "trashed", "done") if k in r.json())]
    assert (len(n) if isinstance(n, list) else n) == done, r.text[:300]
    return _logged()[len(had):]


def _saved_again(*rels):
    """Edited over the share since OneNAS last looked: what it's asked to do with these now, it refuses."""
    for rel in rels:
        with open(_full(rel), "ab") as f:
            f.write(b", and a page more")


def test_the_activity_log_says_how_many_copies_were_moved_and_nothing_when_none_were(cl):
    """ "Moved duplicate copies to the Trash" was written down whenever Duplicates was asked to, also when it refused each
    copy. A folder's copies set aside for another folder's weren't written down at all."""
    copy = lambda rel, x="d": _file(rel, b"%PDF a deed", hash=x * 64)
    keep, one, two = copy("Y9/Docs/deed.pdf"), copy("Y9/Desktop/deed.pdf"), copy("Y9/Downloads/deed.pdf")
    _saved_again("Y9/Desktop/deed.pdf", "Y9/Downloads/deed.pdf")
    ask = {"keep_id": keep, "remove_ids": [one, two]}
    assert _said(cl, "/api/duplicates/resolve", ask, 0) == []
    copy_back = lambda rel: open(_full(rel), "wb").write(b"%PDF a deed")
    copy_back("Y9/Desktop/deed.pdf")
    assert _said(cl, "/api/duplicates/resolve", ask, 1) == ["Moved 1 duplicate copy to the Trash"]
    more = [copy(f"Y9/Old/{n}/deed.pdf") for n in range(3)]
    assert _said(cl, "/api/duplicates/resolve", {"keep_id": keep, "remove_ids": more}, 3) == ["Moved 3 duplicate copies to the Trash"]

    # two folders with the same files
    for x in "abc":
        copy(f"Y9/Phone/{x}.pdf", x), copy(f"Y9/Backup/Phone/{x}.pdf", x)
    folders = {"keep": "Y9/Phone", "remove": "Y9/Backup/Phone"}
    _saved_again(*(f"Y9/Backup/Phone/{x}.pdf" for x in "abc"))
    assert _said(cl, "/api/duplicates/folders/resolve", folders, 0) == []
    copy_back("Y9/Backup/Phone/a.pdf"), copy_back("Y9/Backup/Phone/b.pdf")
    assert _said(cl, "/api/duplicates/folders/resolve", folders, 2) == ["Moved 2 duplicate copies from Y9/Backup/Phone to the Trash"]


def test_the_activity_log_has_no_line_for_what_wasnt_done(cl):
    """The same for the other things that are done to many files at once, and answer how many they were done to."""
    pdf = lambda n: _file(f"Y9/In/{n}.pdf", b"%PDF", title=f"Bill {n}")
    # Review: approving, rejecting and undoing many. The files of the first two are gone from the disk
    waiting = [_suggest(pdf(n), f"Y9/Bills/{n}.pdf") for n in range(5)]
    for n in (0, 1):
        os.remove(_full(f"Y9/In/{n}.pdf"))
    bulk = lambda action, ids: ("/api/suggestions/bulk", {"action": action, "ids": ids})
    assert _said(cl, *bulk("approve", waiting[:2]), 0) == []
    assert _said(cl, *bulk("approve", waiting[1:4]), 2) == ["Approved 2 filing suggestions"]
    assert _said(cl, *bulk("reject", waiting[2:4]), 0) == []                 # approved by now: too late to reject
    assert _said(cl, *bulk("reject", waiting[4:]), 1) == ["Rejected 1 filing suggestion"]
    undo = lambda ids: ("/api/suggestions/undo", {"ids": ids})
    assert _said(cl, *undo(waiting[2:5]), 3) == ["Undid 3 Review decisions"]
    assert _said(cl, *undo(waiting[2:5]), 0) == []

    # Tidy names, and undoing that. Of the first three files two are gone from the disk
    ids = [r["id"] for r in _rows("SELECT id FROM items WHERE path LIKE 'Y9/In/%%' ORDER BY path")]
    tidy = lambda ids: ("/api/rename/apply", {"ids": ids, "pattern": "{title} tidy"})
    assert _said(cl, *tidy(ids[:2]), 0) == []
    assert _said(cl, *tidy(ids), 3) == ["Renamed 3 files in bulk"]
    batch = _rows("SELECT batch FROM moves WHERE batch IS NOT NULL LIMIT 1")[0]["batch"]
    os.remove(_full("Y9/In/Bill 4 tidy.pdf"))
    assert _said(cl, f"/api/moves/batch/{batch}/undo", None, 2) == ["Undid a bulk rename or move (2 of 3 files)"]
    assert _said(cl, f"/api/moves/batch/{batch}/undo", None, 0) == []

    # Similar photos and the clean-up said "Moved 0"
    _retaken(SHOT, BACKUP)
    row = {r["path"]: r["id"] for r in _rows("SELECT id, path FROM items WHERE kind = 'image'")}
    _saved_again(SHOT, BACKUP)
    assert _said(cl, "/api/similar/keep", {"keep": row[RETAKE], "remove": [row[SHOT], row[BACKUP]]}, 0) == []
    assert _said(cl, "/api/cleanup/trash", {"ids": [row[SHOT], row[BACKUP]]}, 0) == []


def test_browse_and_the_trash_leave_no_line_for_what_wasnt_done(cl):
    """Browse wrote down "Moved 0 items to the Trash", and emptying an empty Trash that 0 items were deleted for good."""
    here, gone = (_file(f"Y9/In/{n}.pdf", b"%PDF") for n in ("here", "gone"))
    os.remove(_full("Y9/In/gone.pdf"))
    os.makedirs(_full("Y9/Bills"))
    move = lambda ids, to: ("/api/fs/move", {"item_ids": ids, "to": to})
    assert _said(cl, *move([gone], "Y9/Bills"), 0) == [] and _said(cl, *move([here], "Y9/In"), 0) == []       # that one is there already
    assert _said(cl, *move([here, gone], "Y9/Bills"), 1) == ["Moved 1 item to Y9/Bills"]
    trash = lambda ids: ("/api/fs/trash", {"item_ids": ids})
    assert _said(cl, *trash([gone]), 0) == []
    assert _said(cl, *trash([here, gone]), 1) == ["Moved 1 item to the Trash"]
    for left in (1, 0):
        had = _logged()
        assert cl.post("/api/trash/delete", json={"paths": ["_to_delete/Y9/Bills/here.pdf"]}).json()["deleted"] == left
        assert [x.split(" (")[0] for x in _logged()[len(had):]] == ["Deleted 1 item from the Trash for good"][:left]


# ---------------------------------------------------------------- what a page asks by itself isn't somebody using OneNAS
def _holds_off(monkeypatch, ask):
    """Whether thumbnails, faces and the other heavy work wait after this was asked, as they do for 20 seconds after
    somebody used OneNAS."""
    from onenas import background, db
    monkeypatch.setattr(background, "_last_seen", 0.0)
    with db.connect() as c:
        db.set_state(c, "ui_seen", "0")
    r = ask()
    assert r.status_code == 200, r.text[:300]
    with db.connect() as c:
        return background.busy(c)


def test_a_page_that_goes_on_asking_doesnt_hold_off_the_work_in_the_background(cl, monkeypatch):
    """Status, Import and some others no longer did. These still counted as somebody using OneNAS each time they asked
    again, every few seconds, so for as long as one was open the heavy work got a turn once a minute."""
    add_addons(("ai", "docedit", "remote"))
    from addon_docedit import docedit
    monkeypatch.setattr(docedit, "running", lambda: False)
    pages = {"AI, while a model is downloaded": ("/api/ai", "/api/ai/pull"),
             "Remote access": ("/api/remote",),
             "a document whose editor is still starting": ("/api/docedit/status",),
             "Updates, while one is installed": ("/api/updates",),
             "System check, while the database is compacted": ("/api/database",),
             "Status on the iPhone": ("/api/sidebar", "/api/stats", "/api/intake", "/api/backups", "/api/storage", "/api/drives",
                                      "/api/integrity", "/api/apps", "/api/selfcheck", "/api/updates")}
    held = {page: [p for p in asked if _holds_off(monkeypatch, lambda: cl.get(p))] for page, asked in pages.items()}
    assert {page: asked for page, asked in held.items() if asked} == {}
    # pressing something on one of them is using OneNAS, and so is opening Settings
    assert _holds_off(monkeypatch, lambda: cl.put("/api/ai", json={"vision_mode": "off"}))
    assert _holds_off(monkeypatch, lambda: cl.get("/api/settings")) and _holds_off(monkeypatch, lambda: cl.get("/api/connections"))


def test_an_app_can_say_that_its_page_asked_by_itself(cl, monkeypatch):
    """The iPhone app's Cloud drives asks for the settings and the connections again every 5 seconds while a copy runs. So
    does opening Settings, once: only the app can tell the two apart."""
    itself = {"X-OneNAS-By-Itself": "1"}
    assert [p for p in ("/api/settings", "/api/connections") if _holds_off(monkeypatch, lambda: cl.get(p, headers=itself))] == []
    assert _holds_off(monkeypatch, lambda: cl.put("/api/settings", json={"cloud_interval_hours": 6}, headers=itself))      # a change never is
