"""Faults found by reading and using the web app's lists and players: Review, Search, Photos, the Map, Music, the
Library, Ask, History, Browse and albums. Where the fault is in the page itself (app/web/src, which has no tests of
its own) the test reads the page's source."""
import os
import re
import shutil
from collections import Counter

import pytest

from conftest import ROOT, client, reset_db

OTHER = "Another-Strong-Pass-88"


@pytest.fixture()
def cl():
    """A signed-in client on an empty library, with a folder of its own on the NAS (X10). Nothing of it is left
    afterwards: the test files after this one scan the whole NAS."""
    from onenas import config, memo
    mine = [os.path.join(config.DATA_ROOT, d) for d in ("X10", "_to_delete/X10")]

    def clear():
        for d in mine:
            shutil.rmtree(d, ignore_errors=True)
        memo.forget()
    reset_db(); clear()
    os.makedirs(mine[0])
    yield client(addons=("ai",))
    clear()


def _page(name):
    """A page of the web app, as it is written."""
    with open(os.path.join(ROOT, "app", "web", "src", name), encoding="utf-8") as f:
        return f.read()


def _static(name):
    """A file the web app is served with as it is (its styles, the map's library)."""
    with open(os.path.join(ROOT, "app", "onenas", "static", name), encoding="utf-8") as f:
        return f.read()


def _between(text, start, end):
    """The part of a page from `start` up to the next `end`."""
    at = text.index(start)
    return text[at:text.index(end, at + len(start))]


def _one(sql, *a):
    from onenas import db
    with db.connect() as c:
        return c.execute(sql, a).fetchone()


def _file(rel, **cols):
    """A file on the NAS and in the index, as if it had been read."""
    from onenas import config, db
    full = os.path.join(config.DATA_ROOT, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    open(full, "wb").write(b"x")
    cols = {"path": rel, "name": os.path.basename(rel), "ext": os.path.splitext(rel)[1].lower(), "status": "done", "size": 1, **cols}
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id",
                         list(cols.values())).fetchone()["id"]


def _suggest(rel, to, conf=0.9, **cols):
    """A file waiting in Review, to go to `to`. Returns the suggestion's number."""
    from onenas import db
    iid = _file(rel, **cols)
    with db.connect() as c:
        return c.execute("INSERT INTO suggestions (item_id, from_path, to_path, confidence, reason) VALUES (%s, %s, %s, %s, 'x') RETURNING id",
                         (iid, rel, to, conf)).fetchone()["id"]


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


# ---------------------------------------------------------------- Review: "Approve selected" goes by what was typed
def test_a_typed_place_and_the_suggested_ones_can_be_approved_together(cl):
    """What "Approve selected" asks of the NAS when somebody typed another place for one of the files."""
    a, b, c = (_suggest(f"X10/in/{n}.pdf", f"X10/out/{n}.pdf") for n in "abc")
    os.makedirs(_full("X10/Taxes 2024"))
    r = cl.post(f"/api/suggestions/{a}/approve", json={"to_path": "X10/Taxes 2024"})             # a folder: into it
    assert r.status_code == 200 and r.json() == {"to_path": "X10/Taxes 2024/a.pdf"}
    assert cl.post("/api/suggestions/bulk", json={"action": "approve", "ids": [b, c]}).json() == {"done": [b, c], "failed": []}
    assert all(os.path.exists(_full(p)) for p in ("X10/Taxes 2024/a.pdf", "X10/out/b.pdf", "X10/out/c.pdf"))
    assert not os.path.exists(_full("X10/out/a.pdf"))
    assert cl.get("/api/suggestions").json() == []


def test_a_group_leaves_alone_what_was_sent_somewhere_else_before_it(cl):
    """What a group's "Approve 3" asks of the NAS when somebody typed another place for one of the three: that one first, by itself.
    One that can't go there still waits, and the group would take it to the suggested place: then the group isn't asked for."""
    a, b, c = (_suggest(f"X10/in/{n}.pdf", f"X10/out/{n}.pdf") for n in "abc")
    group = {"by": "to", "key": "X10/out", "upto": cl.get("/api/suggestions/groups", params={"by": "to"}).json()["newest"]}
    assert cl.post(f"/api/suggestions/{b}/approve", json={"to_path": "_to_delete/b.pdf"}).status_code >= 400
    assert sorted(s["id"] for s in cl.get("/api/suggestions").json()) == [a, b, c]
    assert cl.post(f"/api/suggestions/{b}/approve", json={"to_path": "X10/Taxes/b.pdf"}).json() == {"to_path": "X10/Taxes/b.pdf"}
    r = cl.post("/api/suggestions/bulk", json={"action": "approve", "group": group}).json()
    assert (sorted(r["done"]), r["failed"]) == ([a, c], []) and os.path.exists(_full("X10/Taxes/b.pdf"))


def test_every_button_that_approves_goes_by_the_place_typed_for_a_file():
    """Every ticked file went to the place OneNAS suggested, also one whose "To" box said something else by then, and so did
    those a group's "Approve 3" and "Approve all" took."""
    js = _page("review.ts")
    typed = _between(js, "function rvTyped(", "\n}\n")
    assert '$maybe<HTMLInputElement>(".rvto", row)' in typed and "box.value !== box.dataset.orig" in typed and "box?.value.trim()" in typed
    for button, among in (("rvBulk", 'v === "approve" && !!$maybe(".rvck:checked", row)'), ("rvGroup", 'v === "approve" && row.dataset.g === k'),
                          ("rvEverything", "() => true")):                       # rejecting has no place to go by
        press = _between(js, f"  {button}: ", "\n  },\n")
        before = press[:press.index("await ")]                                   # read before the first answer comes back
        assert "typed = rvTyped(" in before and among in before, button
    # those go one at a time, each to the place in its box, and one that's refused doesn't keep the others
    assert re.search(r"for \(const \[id, to_path\] of typed\) await api\(`/api/suggestions/\$\{id\}/approve`, "
                     r"\{ method: \"POST\", body: \{ to_path \} \}\)\.catch\(", _between(js, "async function rvSend(", "\n}\n"))
    # the other ticked ones go together as before, and what couldn't be moved of either is said in one message
    press = _between(js, "  rvBulk: ", "\n  },\n")
    assert "ids.filter(id => !typed.has(id))" in press and "await rvSend(typed)" in press
    assert '"/api/suggestions/bulk", { method: "POST", body: { action: v, ids: rest } }' in press
    assert press.count("alert(") == 1 and "suggested locations" not in press
    # a whole group comes after them, and only when all of them went: the NAS would take one that still waits along with it
    many = _between(js, "async function rvMany(", "\n}\n")
    assert "stuck = await rvSend(typed), stop = stuck.length > 0;" in many
    assert re.search(r"= stop \? \{ done: \[\], failed: stuck \} : await api<BulkResult>\(\"/api/suggestions/bulk\"", many) and "still waiting" in many
    for button in ("rvGroup", "rvEverything"):
        press = _between(js, f"  {button}: ", "\n  },\n")
        assert "await rvMany(" in press and "suggested locations${rvElsewhere(typed)}?" in press, button


def test_what_was_typed_for_a_file_that_still_waits_stays_in_its_box():
    """The page is drawn again after others were approved and after a rule. The suggested place was back in every box then, without a
    word, and the next Approve went by that."""
    js = _page("review.ts")
    draw = _between(js, "export async function viewReview()", "\n}\n")
    assert draw.index(".filter(b => b.value !== b.dataset.orig)") < draw.index("view().innerHTML = ") < draw.index("box.value = was.value")
    # the question about a rule stands in place of the row: its box waits there, for Cancel
    ask = _between(js, "export async function rvRulePrompt(", "\n}\n")
    assert ask.index('box = done ? null : $maybe(".rvto", row)') < ask.index("row.innerHTML = ") < ask.index("box.hidden = true; row.append(box);")


def test_a_rule_is_offered_for_the_folder_that_was_picked(cl):
    """Picking Bills/2024 from the list and pressing "Make a rule" offered to file such files in Bills: the last part of what
    was in the box was always taken for a file's name. Approve asks the NAS whether it's a folder, and so does this now."""
    s = _suggest("X10/In/duke.pdf", "X10/Bills/Duke/2024-01 Duke.pdf", correspondent="Duke Energy")
    os.makedirs(_full("X10/Bills/2024"))
    offer = lambda to: cl.get(f"/api/suggestions/{s}/rule", params={"to": to})
    for typed, folder in (("X10/Bills/2024", "X10/Bills/2024"), ("X10/Bills/2024/", "X10/Bills/2024"), ("X10/Bills/2024/duke.pdf", "X10/Bills/2024"),
                          ("X10/Bills/New/", "X10/Bills/New"), ("X10/Bills/Duke/2024-01 Duke.pdf", "X10/Bills/Duke")):
        r = offer(typed)
        assert r.status_code == 200 and r.json()["folder"] == folder, (typed, r.json())
        assert r.json()["describe"] == "files from Duke Energy"
    assert offer(" ").status_code == 400 and offer(" ").json()["detail"] == "Pick a folder for the rule first"
    # where Approve wouldn't put the file, a rule isn't offered to either, for the same reason
    refused = cl.post(f"/api/suggestions/{s}/approve", json={"to_path": "_to_delete/duke.pdf"})
    assert refused.status_code >= 400 and (offer("_to_delete/duke.pdf").status_code, offer("_to_delete/duke.pdf").json()) == (refused.status_code, refused.json())
    # and what the iPhone app asks with is taken as before: the folder itself
    assert cl.get(f"/api/suggestions/{s}/rule", params={"folder": "X10/Bills/2024"}).json()["folder"] == "X10/Bills/2024"


def test_make_a_rule_asks_with_all_that_is_in_the_box():
    js = _page("review.ts")
    act = next(line for line in js.splitlines() if line.startswith("  rvRule:"))
    assert re.search(r"rvRulePrompt\(id, \{ to: \$<HTMLInputElement>\(`\.rvto\[data-id=\"\$\{id\}\"\]`\)\.value \}", act) and ".replace(" not in act
    # after Approve the file is where it is: its folder is known
    assert "rvRulePrompt(id, { folder: dir(went) }, row, true)" in js


def test_a_file_decided_by_itself_counts_in_all_the_numbers_on_the_page():
    """Approving file by file left "5 waiting", "Approve all 5" and the group's "Approve 3" as they were when the page was drawn:
    more files than a press would take."""
    js = _page("review.ts")
    one = _between(js, "  rvOne: ", "\n  rvRule: ")
    assert "if (row) { rvLess(row.dataset.g ?? \"\", row.dataset.stays === \"1\", row.dataset.found);" in one, "only the number in the menu went along"
    less = _between(js, "function rvLess(", "\n}\n")
    for part in ("g.total--", "g.matching--", "x.n--", "rvWaiting(g)", "rvGroupHTML(x)", ".rvtabs .badge"):
        assert part in less, part
    draw = _between(js, "export async function viewReview()", "\n}\n")
    assert "rvCounts = g;" in draw and '<div class="toolbar" id="rvn">${rvWaiting(g)}</div>' in draw and "g.groups.map(x => rvGroupHTML(x)" in draw
    # after the last one on the page the next ones come, or "Nothing waiting for review.", but not over another page
    gone = _between(js, "function rvGone(", "\n}\n")
    assert "if (!row.isConnected) return;" in gone and 'if ($maybe("[data-sid]")) return;' in gone and "viewReview();" in gone


def test_the_page_knows_which_group_a_file_is_counted_in(cl):
    """That number goes along on the page itself, so it has to find a file's group as the NAS does (GROUP_BY in routes/review.py)."""
    _suggest("X10/In/a.pdf", "X10/Bills/2024/a.pdf", category="Bills"); _suggest("X10/In/b.pdf", "b.pdf"); _suggest("X10/In/Old/c", "X10/Bills/c", category="")
    key = _between(_page("review.ts"), "const rvKey = (", ";\n")
    folder = re.search(r"\(by === \"to\" \? s\.to_path : s\.from_path\)\.replace\(/(.+)/, \"\"\)", key)
    assert folder and 's.category || "(no category)"' in key
    of = lambda p: re.sub(folder[1].replace("\\/", "/"), "", p, count=1)
    rows = cl.get("/api/suggestions").json()
    assert len(rows) == 3
    for by, own in (("to", lambda s: of(s["to_path"])), ("from", lambda s: of(s["from_path"])), ("category", lambda s: s["category"] or "(no category)")):
        nas = {g["key"]: g["n"] for g in cl.get("/api/suggestions/groups", params={"by": by}).json()["groups"]}
        assert nas == dict(Counter(own(s) for s in rows)), by


# ---------------------------------------------------------------- Search: within one person's photos, and out of them again
def _account(cl, name, role, **more):
    """Somebody else on this NAS, signed in."""
    from fastapi.testclient import TestClient
    from onenas import api, auth
    assert cl.post("/api/accounts", json={"name": name, "password": OTHER, "role": role, **more}).status_code == 200
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


def test_whoever_may_search_a_persons_photos_may_read_whose_they_are(cl):
    """What the results page asks to name the person a search is kept to: the owner, a viewer, and somebody kept to a folder."""
    from onenas import db
    photos = [_file(f"X10/family/{n}.jpg") for n in "ab"]
    _file("X10/family/c.jpg")
    with db.connect() as c:
        anna = c.execute("INSERT INTO people (name) VALUES ('Anna') RETURNING id").fetchone()["id"]
        for i in photos:
            c.execute("INSERT INTO faces (item_id, box, score, embedding, person_id) VALUES (%s, %s, 0.95, %s::vector, %s)",
                      (i, [0.2, 0.2, 0.3, 0.3], str([0.1] * 128), anna))
    for who in (cl, _account(cl, "Vera", "viewer"), _account(cl, "Kit", "viewer", folders=["X10/family"])):
        r = who.get(f"/api/people/{anna}", params={"limit": 1})
        assert r.status_code == 200 and r.json()["person"]["name"] == "Anna"
        assert who.get("/api/search", params={"person": str(anna)}).json()["total"] == 2          # what "Search within" lists


def test_a_search_within_one_persons_photos_says_so():
    """A search from Anna's page ("Search within") keeps to her photos, and so did every search after it: the results
    page showed no sign of it, and nothing took her off again."""
    js = _page("search.ts")
    keys = {k: re.findall(r'"(\w+)"', re.search(rf"export const {k} = \[(.*?)\];", js)[1]) for k in ("FILTER_KEYS", "CSV_KEYS")}
    assert "person" in keys["FILTER_KEYS"] and "person" in keys["CSV_KEYS"]          # a chip with a cross for each: a search can have several
    chips = _between(js, "export function renderActiveFilters()", "\n}\n")
    assert re.search(r'if \(k === "person"\) label = `Photos of \$\{', chips)
    # by name, which the NAS is asked for: the address has only a number. The chips are drawn again when it comes
    ask = _between(js, "async function nameThem(", "\n}\n")
    assert "/api/people/${encodeURIComponent(id)}?limit=1" in ask and "renderActiveFilters()" in ask
    assert "nameThem(" in _between(js, "export async function viewSearch(", "\n}\n")


# ---------------------------------------------------------------- Photos: to the end of the timeline
def test_photos_goes_on_loading_while_the_end_is_still_in_view():
    """With small thumbnails, or on a very large screen, a page of photos doesn't fill the window. An observer speaks when
    the marker at the end comes into view or goes out of it, not while it stays there, so Immich's timeline ended after the
    second page. It has to be watched anew after each page, as it was for the NAS's own photos."""
    js = _page("photos.ts")
    watching = [f for f in re.findall(r"^(?:export )?async function \w+\(.*?^}", js, re.S | re.M) if "new IntersectionObserver(" in f]
    assert watching and all(re.search(r"io\.unobserve\(end\);.*await load\(\).*end\.isConnected.*io\.observe\(end\)", f, re.S) for f in watching)
    for timeline in ("export async function viewPhotos(", "async function nasTimeline("):
        assert re.search(r"\bawait byPages\(|new IntersectionObserver\(", _between(js, timeline, "\n}\n"))
    # "none yet" is for a timeline that has ended without a photo, not for a first page that has none
    for none in re.findall(r"if \(([^;]*)\) body\.innerHTML = `<div class=\"empty\">No \$\{what\}", js):
        assert "!grid" in none and "page === 1" not in none, none


def test_photos_that_could_not_be_fetched_are_not_taken_for_the_end():
    """One request that failed ended the timeline of the NAS's own photos for good, without a word. When it was the first,
    the page said "No photos found in the NAS's folders". Immich's ended the same way after its first page."""
    js = _page("photos.ts")
    for timeline in ("export async function viewPhotos(", "async function nasTimeline("):
        part = _between(js, timeline, "\n}\n")
        load = part[part.index("await byPages("):]
        assert "next: null" not in load, timeline                       # what a timeline that has ended answers
        assert "throw new Error(r.error)" in load or "r.error" not in load
    # it says that it failed and why, and goes on from there when it's asked to. Not by itself: that would never stop
    grow = _between(js, "async function byPages(", "\n}\n")
    said = grow[grow.index("errText("):]
    assert "couldn't be loaded" in said and "Try again" in said and re.search(r"\.onclick = \(\) => \{[^}]*more\(\);? \}", said)


# ---------------------------------------------------------------- Music and books: the place in what was playing
def test_starting_another_file_keeps_the_place_in_the_one_playing():
    """The audio says "pause" when it's paused and "ended" when it ends, and nothing when it's handed another file: a song
    started from an audiobook lost what was heard of the book since its place was last kept, up to 15 seconds."""
    js = _page("music.ts")
    play = _between(js, "export function playQueue(", "// Audiobooks, podcasts and other long audio")
    assert "leaveOff();" in play[:play.index("S.player = {")]              # while the player still knows what was playing
    leave = _between(js, "function leaveOff(", "\n}\n")
    assert re.search(r"!au\.ended\b.*savePos\(false\)", leave)               # not after its end: that has just been kept as finished
    # A long track's place comes from the NAS after it has loaded. Until then there is none to keep: it would be 0:00,
    # over the place it was left at
    loaded = _between(js, 'addEventListener("loadedmetadata"', "\n    });")
    ask = loaded.index("/api/music/position/")
    assert loaded.rfind("p.long = false;", 0, ask) > loaded.index("p.long = p.book || ")
    assert "}`).then(r => { p.long = true; " in loaded[ask:] and "finally" not in loaded               # nor when it couldn't say


def test_a_paused_books_place_isnt_told_again_when_the_player_is_left(cl):
    """Pausing a book tells the NAS its place. Told once more when a song was started or the player closed, it took back a "Mark as
    finished" that had been pressed in between: any place but the end says that the book isn't finished."""
    from onenas import db
    book = _file("X10/Audiobooks/Night Ferry.m4b")
    with db.connect() as c:
        c.execute("INSERT INTO library (item_id, kind, path, title, grp) SELECT id, 'audiobook', path, 'Night Ferry', path FROM items WHERE id = %s", (book,))
    done = lambda: cl.get("/api/library/audiobooks/one", params={"id": book}).json()["files"][0]["done"]
    place = {"position": 600.0, "duration": 3600.0}
    cl.put(f"/api/library/progress/{book}", json=place)
    cl.post("/api/library/seen", json={"ids": [book], "done": True})
    assert done() is True
    cl.put(f"/api/library/progress/{book}", json=place)
    assert done() is False
    js = _page("music.ts")
    leave = _between(js, "function leaveOff(", "\n}\n")
    assert "!(au.paused && isKept(au.currentTime))" in leave
    assert "leaveOff();" in js[js.index("  muClose: "):].split("\n")[0]
    # kept is what the NAS has answered to: a place that couldn't be told at the pause is told when the player's left
    save = _between(js, "export function savePos(", "\n}\n")
    assert "told = () => { p.kept = at; };" in save and save.count(".then(told).catch(") == 2
    # and it's one file's: the next one, paused at the same second, has its own to tell
    assert "player.kept = undefined;" in _between(js, "export function playQueue(", "let bar = ")


def test_a_book_marked_as_finished_while_it_plays_stays_finished(cl):
    """The player tells the NAS the place every 15 seconds and when it's closed, and a place says that the book isn't finished:
    "Mark as finished", pressed on the page of a book that played on below, was gone again seconds later."""
    from onenas import db
    book = _file("X10/Audiobooks/Credits.m4b")
    with db.connect() as c:
        c.execute("INSERT INTO library (item_id, kind, path, title, grp) SELECT id, 'audiobook', path, name, 'x10/credits' FROM items WHERE id = %s", (book,))
    at = lambda: [(f["position"], f["done"]) for f in cl.get("/api/library/audiobooks/one", params={"id": book}).json()["files"]]
    cl.post("/api/library/seen", json={"ids": [book], "done": True})
    assert at() == [(0, True)]
    cl.put(f"/api/library/progress/{book}", json={"position": 700, "duration": 900})          # so none may follow the mark
    assert at() == [(700, False)]
    seen = _between(_page("library.ts"), "const seen = ", "\n\n")
    assert seen.index('await api("/api/library/seen"') < seen.index("marked(ids, done);")
    js = _page("music.ts")
    marked = _between(js, "export function marked(", "\n}\n")
    assert "!ids.includes(p.cur.id)) return;" in marked and "else if (au.readyState > 0) p.long = !done;" in marked
    assert "!p.long) return;" in _between(js, "export function savePos(", "\n}\n")          # what isn't long has no place to keep
    assert "if (done && au.paused) p.kept = au.currentTime;" in marked                       # nor does closing the player keep one
    assert "if (S.player?.book) S.player.long = true;" in _between(js, "export function playOn(", "\n}\n")


def test_listen_goes_on_where_the_book_is_by_now():
    """The player goes on below a book's page. Pressing Carry on there again, an hour later, started at the place, and in the part,
    the book was at when the page was opened."""
    js = _page("library.ts")
    listen = _between(js, "async function listen(", "\n}\n")
    assert re.search(r"const d = at != null && one\?\.files\.some\([^;]*\) \? one : await api<LibOne>\(`/api/library/audiobooks/one\?id=\$\{id\}`\);", listen)     # a chapter's place is on the page
    assert "if (next) id = d.next ?? id;" in listen
    main = re.search(r'<button class="primary" data-act="libListen" data-id="\$\{nxt\.id\}"([^>]*)>', js)[1]
    assert 'data-next="1"' in main and "!!el.dataset.next" in js[js.index("  libListen:"):]
    # in the player already: it knows the place to the second, and the NAS hears of it now and then
    assert "left = f.done ? 0 : f.position;" in listen and listen.index("if (at == null && playOn(id, left)) return;") < listen.index("playQueue(")
    on = _between(_page("music.ts"), "export function playOn(", "\n}\n")
    assert "!!S.player?.book === book" in on and "S.player?.cur?.id === id" in on and "!au.ended" in on and "au.play()" in on
    # but paused here, and played on on the phone since or marked as finished: then it goes on where the NAS has it
    assert "(!au.paused || isKept(at))" in on


def test_the_other_ways_to_go_on_ask_where_it_is_by_now_too(cl):
    """The Library's front page and Music's "Continue listening" started where the file was when they were drawn as well: an
    audiobook's first part from its beginning again, though the second was playing in the player below."""
    from onenas import db
    parts = [_file(f"X10/Audiobooks/Tides/{n}.mp3") for n in (1, 2)]
    with db.connect() as c:
        for n, i in enumerate(parts, 1):
            c.execute("INSERT INTO library (item_id, kind, path, title, series, season, episode, grp) SELECT id, 'audiobook', path, name, 'Tides', 1, %s, 'x10/tides' FROM items WHERE id = %s", (n, i))
    put = lambda i, **body: cl.put(f"/api/library/progress/{i}", json=body)
    put(parts[0], position=30, duration=900)
    drawn = [g["id"] for g in cl.get("/api/library").json()["going"]]
    put(parts[0], done=True); put(parts[1], position=20, duration=900)
    book = cl.get("/api/library/audiobooks/one", params={"id": parts[0]}).json()
    assert drawn == [parts[0]] and book["next"] == parts[1] and [f["done"] for f in book["files"]] == [True, False]       # asked with the old part, it names the new one
    go = _page("library.ts")
    assert "await listen(g.id, undefined, true);" in go[go.index("  libGo: "):go.index("  libSeen: ")]
    resume = _between(_page("music.ts"), "  muResume: ", "\n  plAdd: ")
    ask = resume.index("await api<{ position: number }>(`/api/music/position/${was.id}`)")
    assert ask < resume.index("if (playOn(x.id, position, false)) return;") < resume.index("playQueue([x], 0)")


def test_a_film_an_episode_or_a_book_goes_on_where_it_is_by_now(cl):
    """The same for what's watched and read: with the page left open and the film watched on on the phone, "Resume" went back to
    the place from when the page was drawn, and the NAS had that one again from then on."""
    from onenas import db
    parts = [_file(f"X10/TV/Tides/S01E0{n}.mp4") for n in (1, 2)]
    with db.connect() as c:
        for n, i in enumerate(parts, 1):
            c.execute("INSERT INTO library (item_id, kind, path, title, series, season, episode, grp) SELECT id, 'episode', path, name, 'Tides', 1, %s, 'x10/tides show' FROM items WHERE id = %s", (n, i))
    put = lambda i, **body: cl.put(f"/api/library/progress/{i}", json=body)
    put(parts[0], position=30, duration=900)
    assert parts[0] in [g["id"] for g in cl.get("/api/library").json()["going"]]
    put(parts[0], done=True); put(parts[1], position=20, duration=900)
    show = cl.get("/api/library/shows/one", params={"id": parts[0]}).json()
    assert show["next"] == parts[1] and show["kind"] == "show"                        # asked with the old episode, it names the new one
    js = _page("library.ts")
    play = _between(js, "export async function playVideo(", "\n}\n")
    assert "at != null && shown ? shown : " in play and "if (next) id = d.next ?? id;" in play
    assert '?? await ask("shows");' in play                       # it can't be asked: said, not started at 0:00, which would be kept
    read = _between(js, "async function read(", "\n}\n")
    assert "await api<LibOne>(`/api/library/books/one?id=${id}`)" in read and "one?." not in read
    go = js[js.index("  libGo: "):js.index("  libSeen: ")]
    assert 'await playVideo(g.id, undefined, g.kind === "episode")' in go and "await read(g.id)" in go
    assert 'data-act="libPlay" data-id="${nxt.id}" data-next="1">' in js and "!!el.dataset.next)" in _between(js, "  libPlay: ", "\n")   # a show's own page


# ---------------------------------------------------------------- Ask: the conversation this browser keeps
def test_ask_keeps_a_changes_card_as_it_is_now():
    """The conversation was kept only when an answer had come: after a reload a change's card was gone, or back to "not done
    yet" though it had been applied, and a tag or category can be undone only from its card. A cancelled one came back."""
    js = _page("ask.ts")
    act = lambda name: re.search(rf"^  {name}: .*?(?=^  \w+: |^\}} satisfies)", js, re.S | re.M)[0]
    ask = _between(js, "export async function sendAsk(", "\n}\n")
    assert "keepChat();" in ask[ask.index("action: p.action"):ask.index("return;")]      # the card as it's shown
    assert act("askApply").index("m.applied = await") < act("askApply").index("keepChat();")
    assert act("askCancel").index("S.chat.splice(") < act("askCancel").index("keepChat();")
    assert "keepChat();" in act("askUndo")[act("askUndo").index("finally {"):]
    # and wherever the conversation is emptied, or it would be back after the next reload
    for line in js[js.index("export async function viewAsk("):].splitlines():
        assert line.count("S.chat = [];") == line.count("S.chat = []; keepChat();"), line


def test_a_conversation_about_one_folder_is_there_after_a_reload_too():
    """With "Only in <folder>" the folder is in the address. A page that has just loaded took it for another folder than the
    one before, and emptied the conversation it had read back."""
    js = _page("ask.ts")
    ask = _between(js, "export async function sendAsk(", "\n}\n")
    assert '{ role: "user", content: text, folder: S.askFolder || undefined }' in ask and ask.count("S.chat.push(asked);") == 2
    read = next(line for line in js.splitlines() if "S.chat = JSON.parse(" in line)
    assert read.index("S.chat = JSON.parse(") < read.index("S.askFolder = S.chat.find(m => m.folder)?.folder;") < read.index("catch")
    assert "params.folder !== S.askFolder" in _between(js, "export async function viewAsk(", "\n}\n")


def test_a_changes_card_has_its_buttons_back_when_it_could_not_be_made():
    """With the NAS out of reach, Apply left the card at "Working…" with its button off until something else drew the
    conversation again. And drawn again while its change was still being made, it had its button back: a second press finds
    nothing left to change, and that answer has no Undo."""
    js = _page("ask.ts")
    act = lambda name: re.search(rf"^  {name}: .*?(?=^  \w+: |^\}} satisfies)", js, re.S | re.M)[0]
    apply = act("askApply")
    assert re.search(r"try \{ m\.applied = await [^\n]* \}\s*finally \{ working\.delete\(m\);[^}]* renderChat\(\); \}", apply), "drawn again only when it went well"
    assert apply.index("working.add(m);") < apply.index("m.applied = await")
    assert "working.has(m)" in apply[:apply.index("working.add(m);")]                    # not twice
    card = _between(js, "export function actionHTML(", "\n}\n")
    off = re.search(r"const (\w+) = working\.has\(m\) \? \" disabled\" : \"\";", card)[1]
    for button in ("askApply", "askCancel"):                                             # cancelled now, it would be done without a card
        assert re.search(rf'data-act="{button}" data-i="\$\{{i\}}"\$\{{{off}\}}>', card), button


# ---------------------------------------------------------------- History: files moved or renamed in one go
def test_moves_made_in_one_go_say_whether_the_files_went_to_another_folder(cl):
    """What History tells the two apart by: a bulk rename leaves each file in its folder, a move made by asking doesn't."""
    ids = [_file(f"X10/In/duke-{m}.pdf", correspondent="Duke Energy", doc_type="bill", doc_date="2024-01-05", text_content="Duke Energy bill") for m in ("jan", "feb")]
    assert cl.post("/api/rename/apply", json={"ids": ids, "pattern": "{name} 2024"}).json()["done"] == 2
    text = "move all 2024 Duke bills into X10/Bills/Duke"
    plan = cl.post("/api/ask/plan", json={"text": text}).json()["action"]
    assert cl.post("/api/ask/apply", json={"text": text, "ids": plan["ids"]}).json()["done"] == 2
    folders = {}
    for m in cl.get("/api/moves").json():
        folders.setdefault(m["batch"].split("-")[0], set()).add((os.path.dirname(m["from_path"]), os.path.dirname(m["to_path"])))
    assert folders == {"rename": {("X10/In", "X10/In")}, "ask": {("X10/In", "X10/Bills/Duke")}}


def test_history_doesnt_call_a_move_a_rename():
    """"Move all 2024 bills to Taxes", asked for in Ask, stood in History as "Renamed 12 files, e.g. a.pdf → a.pdf". The folder
    they went to was nowhere to be seen, and Undo asked about putting them "back to their old names"."""
    js = _page("status.ts")
    told = re.search(r"const (\w+) = all\.some\(x => dirOf\(x\.from_path\) !== dirOf\(x\.to_path\)\);", js)
    assert told, "whatever was done in one go is called a rename"
    row, moved = _between(js, "function batchRow(", "\n}\n"), told[1]
    assert told[0] in row and "batchRow(" in _between(js, "function drawHistory()", "\n}\n")
    assert f'${{{moved} ? "Moved" : "Renamed"}}' in row
    assert f"→ ${{{moved} ? place(m.to_path) : name(m.to_path)}}" in row               # e.g. a.pdf → Taxes
    assert f"→ ${{{moved} ? esc(x.to_path) : name(x.to_path)}}" in row                 # "show all": where each of them went
    assert f"""${{{moved} ? ' data-moved="1"' : ""}}""" in row
    undo = _between(js, "  undoBatch:", "\n  }),")
    ask, done = undo[:undo.index("await api")], undo[undo.index("toast("):]
    assert re.search(r'const back = \(one: boolean\) => moved \? [^;]*"where it was" : "where they were"[^;]*"to its old name" : "to their old names";', ask)
    assert "back ${back(n === 1)}?" in ask and "back ${back(r.done === 1)}" in done             # and one is one, also when the others were skipped


def test_history_doesnt_give_a_number_it_cant_know(cl):
    """The page got the newest 300 moves. Of 305 files renamed in one go it said "Renamed 300 files" and offered "Undo all 300",
    and Undo takes all of them back. It asks for what was done in one go whole now, however many files that was, so the
    number it names is the rename's own."""
    from onenas import db
    with db.connect() as c:
        for i in range(305):
            c.execute("INSERT INTO moves (from_path, to_path, batch) VALUES (%s, %s, 'rename-x10')", (f"X10/{i}.txt", f"X10/{i} b.txt"))
    js = _page("status.ts")
    asks = re.search(r'api<Move\[\]>\(`/api/moves\?days=\$\{pref\("history\.days"\)\}&whole=1&limit=\$\{(\w+) \+ 1\}', js)
    most = asks and re.search(rf"^const {asks[1]} = (\d+);", js, re.M)
    assert asks and most and int(most[1]) == 300
    got = cl.get("/api/moves", params={"days": 90, "whole": 1, "limit": int(most[1]) + 1}).json()             # as the page asks
    assert len(got) == 305 and {m["batch"] for m in got} == {"rename-x10"}
    # asked for move by move, as the iPhone app asks, the list ends in the middle of it: that app knows a full list may, and asks for more
    assert len(cl.get("/api/moves", params={"days": 90, "limit": 300}).json()) == 300
    row = _between(js, "function batchRow(", "\n}\n")
    assert "${all.length.toLocaleString()} file" in row and 'data-n="${open}"' in row
    assert '>Undo${open > 1 ? ` all ${open.toLocaleString()}` : ""}</button>' in row


# ---------------------------------------------------------------- Browse: into the Trash, or not
def test_the_nas_says_which_files_it_left_where_they_are(cl):
    """What Browse has to read in the answer: a file in an app's library doesn't go to the Trash."""
    ids = [_file(f"X10/Family.photoslibrary/originals/{i}.jpg") for i in range(25)]
    r = cl.post("/api/fs/trash", json={"item_ids": ids[:1]}).json()
    assert r["trashed"] == 0 and os.path.exists(_full("X10/Family.photoslibrary/originals/0.jpg"))
    assert r["errors"] == ["X10/Family.photoslibrary/originals/0.jpg: That's part of an app library (like a Lightroom catalog); changing it would break the app"]
    assert len(cl.post("/api/fs/trash", json={"item_ids": ids}).json()["errors"]) == 20                 # only the first twenty are named
    assert cl.post("/api/fs/trash", json={"item_ids": [987654321]}).json() == {"trashed": 0, "missing": 1, "errors": []}      # gone meanwhile: no error


def test_a_file_that_stays_where_it_is_isnt_said_to_be_in_the_trash():
    """Delete in a file's details said "In the Trash" and closed them, whatever the NAS had answered."""
    js = _page("browse.ts")
    one, some, folder = (_between(js, f"  {a}:", end) for a, end in (("fsTrashItem", "\n  fsTrashSel:"), ("fsTrashSel", "\n  fsTrashFolder:"), ("fsTrashFolder", "\n  lockFolder:")))
    refused = re.search(r"if \(r\.errors\.length\) \{ toast\(r\.errors\[0\][^)]*\); return; \}", one)
    assert refused and refused.start() < one.index("closePreview()")               # its details stay open
    assert 'r.trashed ? "In the Trash" : ' in one and 'r.trashed ? "In the Trash" : ' in folder and "r.errors[0]" in folder
    assert """stayed(r.errors, "couldn't go there")""" in some
    stayed = _between(js, "const stayed = ", "\n\n")
    assert "errors[0]" in stayed and '"20 or more"' in stayed


def test_moving_several_files_says_which_ones_stay_and_why():
    """ "Move to…" with several files said "Moved 0; 20 couldn't move. Undo it from History." about 25 that the NAS had refused, and
    not why it had."""
    move = _between(_page("browse.ts"), "  fsMoveSel:", "\n  fsTrashItem:")
    assert """stayed(r.errors, "couldn't be moved")""" in move
    assert "toast(r.moved ? `Moved ${r.moved}. Undo it from History. ${left}` : left || " in move           # nothing moved: nothing to undo


# ---------------------------------------------------------------- the Map: pins that are close together
def test_the_map_groups_nearby_pins():
    """"Nearby pins: Group them" is on by default and did nothing. The option that switches grouping off from a zoom level on was
    passed as undefined, and the library asks whether it's null: its highest level became NaN, and every pin stood alone."""
    assert "null!==this.options.disableClusteringAtZoom&&(e=this.options.disableClusteringAtZoom-1)" in _static("vendor/leaflet/leaflet.markercluster.js")
    js = _page("photos.ts")
    assert not re.search(r"disableClusteringAtZoom:[^,}]*undefined", js)
    assert '...(pref("map.cluster") ? {} : { disableClusteringAtZoom: 1 })' in js
    # a group shows a photo that isn't blurred when it has one, then any picture; a group of trails has none at all
    group = _between(js, "iconCreateFunction: c => {", "\n    } });")
    assert re.search(r"all\.find\(o => o\.thumb && !o\.veil\) \?\? all\.find\(o => o\.thumb\);", group) and "first?.thumb" in group and "first?.veil" in group
    assert re.search(r"const thumbHTML = \(src: string \| undefined, .*\$\{src \? `<img src=", js)


def test_a_pins_picture_fills_its_frame():
    """Leaflet's own stylesheet sets the width of every picture in a pin to auto. It names a class more than app.css did, so a
    4:3 photo stuck out of its frame."""
    def weight(sel):                    # classes, then elements: which of two rules that both fit the browser goes by
        return len(re.findall(r"\.[\w-]+", sel)), len(re.findall(r"(?:^|\s)[a-z][\w-]*", sel))
    theirs = re.search(r"([^{}]*leaflet-marker-pane img[^{}]*)\{[^}]*width: auto", _static("vendor/leaflet/leaflet.css"))[1].split(",")
    theirs = next(s.strip() for s in theirs if "marker-pane img" in s)
    ours = re.search(r"^([^{}\n]*\.mthumb img)\{width:100%;height:100%", _static("app.css"), re.M)[1]
    assert weight(ours) > weight(theirs), (ours, theirs)


# ---------------------------------------------------------------- Albums: choosing files
def test_the_count_of_selected_files_in_an_album_goes_along():
    """Ticking files in an album left "0 selected" above them, whichever way they were ticked: by the box or by the picture."""
    js = _page("albums.ts")
    shown = re.search(r'<span class="small" id="(\w+)">\$\{S\.sel\.size\} selected</span>', js)
    assert shown, "nothing says where the count is"
    tick = _between(js, "const tick = (", "\n};\n")
    assert "S.sel.add(id)" in tick and "S.sel.delete(id)" in tick and f'"#{shown[1]}"' in tick and "`${S.sel.size} selected`" in tick
    for act in ("albumOpen", "albumPick"):
        part = _between(js, f"  {act}: ", "\n  album")
        assert "tick(" in part and "S.sel.add(" not in part, act


# ---------------------------------------------------------------- Similar photos: what a card's button frees
def test_a_similar_photos_card_says_what_its_button_frees_by_now():
    """"frees 9 MB" stayed on the card when all but one of its photos had gone to the Trash, and when another one was picked
    to be kept. The photos still on it, less the one that's kept, are what goes."""
    js = _page("similar.ts")
    keep, pick = _between(js, "  simKeep: ", "\n  simSkip: "), _between(js, "  simPick: ", "\n  simKeep: ")
    assert "sayFrees(el, g)" in keep, "the card goes on saying what all of them would have freed"
    assert keep.index("g.photos = g.photos.filter(") < keep.index("sayFrees(el, g)") and pick.index("g.best = ") < pick.index("sayFrees(el, g)")
    frees = _between(js, "const frees = (", ";\n")
    assert "g.photos" in frees and "p.id === g.best ? 0 : p.size" in frees
    assert "bytes_saved" not in js and "${frees(g)}" in _between(js, "export async function viewSimilar(", "\n}\n")


def test_what_a_card_frees_is_what_the_nas_says(cl):
    """The page adds that up itself now, from the sizes it's sent."""
    from onenas import db
    with db.connect() as c:
        for n, size in (("a", 900), ("b", 500), ("c", None)):
            iid = _file(f"X10/Trip/{n}.jpg", size=size, hash=n * 8)
            c.execute("UPDATE items SET phash = 12345, sharp = %s, px = 12000000 WHERE id = %s", (size or 1, iid))
    g, = cl.get("/api/similar").json()["groups"]
    assert g["bytes_saved"] == sum(p["size"] or 0 for p in g["photos"] if p["id"] != g["best"]) == 500


# ---------------------------------------------------------------- Settings, Backups: putting a folder back from off-site
def test_put_a_folder_back_says_that_the_storage_is_being_asked():
    """The storage may take ten minutes to say which nights it has. The page showed nothing of that, so the button seemed to do
    nothing; and when the answer came, what had been typed above it meanwhile was gone."""
    js = _page("offfiles.ts")
    act = _between(js, "  offfNights: ", "\n  offfRestore: ")
    assert "el.disabled = true; el.textContent = \"Asking the storage…\";" in act, "nothing says that the storage is being asked"
    assert act.index("el.disabled = true") < act.index("/api/offsite/files/versions") < act.index("finally { el.disabled = false; el.textContent = label; }")
    # only the card to choose from is drawn then
    assert '$maybe("#offfback")' in act and "innerHTML = backHTML()" in act and '<div id="offfback">${backHTML()}</div>' in js
    assert "offfFolder" in _between(js, "const backHTML = ", "\n};\n") and "outerHTML = offFilesHTML()" not in js
