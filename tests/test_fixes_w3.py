"""Faults found by reading and using the web app's pages: Analytics, Review, Duplicates, moving in,
importing, automations, a file's details, Music, the Map and the PDF tools. Where the fault is in the
page itself (app/web/src, which has no tests of its own) the test reads the page's source."""
import json
import os
import posixpath
import re
import shutil
import time

import pytest

from conftest import ROOT, client, reset_db


@pytest.fixture()
def cl():
    """A signed-in client on an empty library, with a folder of its own on the NAS (W3). Nothing of it is left
    afterwards, on the NAS or in the answers OneNAS keeps: the test files after this one scan the whole NAS."""
    from onenas import config, memo
    mine = [os.path.join(config.DATA_ROOT, d) for d in ("W3", "_to_delete/W3")]

    def clear():
        for d in mine:
            shutil.rmtree(d, ignore_errors=True)
        memo.forget()
    reset_db(); clear()
    os.makedirs(mine[0])
    yield client(addons=())
    clear()


def _page(name):
    """A page of the web app, as it is written."""
    with open(os.path.join(ROOT, "app", "web", "src", name), encoding="utf-8") as f:
        return f.read()


def _one(sql, *a):
    from onenas import db
    with db.connect() as c:
        return c.execute(sql, a).fetchone()


# ---------------------------------------------------------------- after a restore: folders that moved in a chain
def _restored(index, disk):
    """As a restore leaves it: the index knows `index` (path -> tag), this NAS has the files in `disk`."""
    from onenas import changes, config, db
    for rel in disk:
        full = os.path.join(config.DATA_ROOT, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        open(full, "w").write("x")
    with db.connect() as c:
        c.execute("DELETE FROM items")
        for p, tag in index.items():
            c.execute("INSERT INTO items (path, name, tags, status) VALUES (%s, %s, %s, 'done')", (p, p.rsplit("/", 1)[1], [tag]))
        db.set_state(c, "move_waiting", "1"); changes.hold(c, "restored", by="move")


def test_the_one_that_made_room_is_told_first(cl):
    """Photos is Pictures now, and Pictures is Old pictures. Told Pictures first, each file keeps its
    own tags. This is how the iPhone app tells them, one at a time; the web page tells them all at once."""
    _restored({"W3/Photos/a.jpg": "mine", "W3/Pictures/b.jpg": "theirs"}, ["W3/Pictures/a.jpg", "W3/Old pictures/b.jpg"])
    for old, new in (("W3/Pictures", "W3/Old pictures"), ("W3/Photos", "W3/Pictures")):
        assert cl.post("/api/move/folder", json={"from": old, "to": new}).status_code == 200
    assert _one("SELECT tags FROM items WHERE path = 'W3/Pictures/a.jpg'")["tags"] == ["mine"]
    assert _one("SELECT tags FROM items WHERE path = 'W3/Old pictures/b.jpg'")["tags"] == ["theirs"]
    assert _one("SELECT count(*) AS n FROM items")["n"] == 2


def test_move_page_tells_a_folder_once():
    js = _page("movein.ts")
    ready = js[js.index("mvReady:"):js.index("} satisfies Actions")]
    # all in one request, by the names the backup had, so the order the page lists them in doesn't matter
    assert ready.count('"/api/move/folder"') == 1 and "pairs: told.map(" in ready
    # Pressed twice it goes once, and whatever happens the page is drawn again from what the NAS has now: a
    # folder told a second time takes along what has since come to its name
    assert "if (telling) return;" in ready
    assert re.search(r"finally \{[^}]*await redraw\(\)", ready)


# ---------------------------------------------------------------- Analytics: "Show them" shows what the card counts
MB, GB = 1024 ** 2, 1024 ** 3


def _file(rel, **cols):
    """A file on the NAS and in the index, as if it had been read. `size` is what the index says, not what's on disk."""
    from onenas import config, db
    full = os.path.join(config.DATA_ROOT, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    open(full, "wb").write(b"x")
    cols = {"path": rel, "name": os.path.basename(rel), "ext": os.path.splitext(rel)[1].lower(), "status": "done", "size": 1, **cols}
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id",
                         list(cols.values())).fetchone()["id"]


def _show_them(title):
    """The search a "Show them" link on Analytics opens, read from the page: its parameters."""
    js = _page("analytics.ts")
    link = re.search(re.escape(f'"{title}"') + r'.*"#/search\?(.*), "Show them"\]', js)[1]
    link = re.sub(r'" \+ encodeURIComponent\((\w+)\)$', lambda m: re.search(rf'const {m[1]} = "([^"]*)"', js)[1] + '"', link)   # a list with a name
    link = re.sub(r'" \+ encodeURIComponent\("([^"]*)"\)$', r'\1"', link)
    assert link.endswith('"') and "${" not in link, link
    return dict(p.split("=", 1) for p in link[:-1].split("&"))


def test_search_takes_several_endings(cl):
    for name in ("a.dmg", "b.ISO", "c.deb", "d.pdf"):
        _file(f"W3/{name}")
    found = lambda ext: sorted(r["name"] for r in cl.get("/api/search", params={"folder": "W3", "ext": ext}).json()["results"])
    assert found(".dmg,.iso, deb") == ["a.dmg", "b.ISO", "c.deb"]
    assert found("pdf") == found(".PDF") == ["d.pdf"]                   # one ending, with its dot or without, as before
    assert found("mp3,") == [] and found("nope") == []
    assert cl.get("/api/facets", params={"folder": "W3", "ext": ".dmg,.iso"}).json()["kind"] == [{"v": "archive", "n": 2}]


def test_show_them_lists_the_installers_the_card_counts(cl):
    from onenas import analytics
    for i, ext in enumerate(analytics.INSTALLER_EXT):
        _file(f"W3/setup{i}{ext}", size=(i + 1) * MB)
    _file("W3/notes.pdf", size=50 * MB)
    card = cl.get("/api/analytics").json()["index"]["cleanup"]["installers"]
    assert card["files"] == len(analytics.INSTALLER_EXT) == 8
    link = _show_them("Installers and disk images")
    r = cl.get("/api/search", params=link).json()
    assert r["total"] == card["files"], f"the card counts {card['files']}, its link shows {r['total']}: {link}"
    assert {"." + e.strip().lstrip(".") for e in link["ext"].split(",")} == set(analytics.INSTALLER_EXT)
    assert [x["name"] for x in r["results"]][:2] == ["setup7.rpm", "setup6.deb"]            # the biggest first: they're there to be cleared


def test_a_search_for_certain_endings_finds_them_whatever_kinds_are_left_out():
    """Search's option "Never show these kinds (unless you filter for them)": an ending is a filter for its kind.
    With archives left out, the link to the installers showed neither the .dmg files nor the .iso ones."""
    rule = re.search(r"if \((.*)\) out\.not_kind = ", _page("search.ts"))[1]
    assert "!p.kind &&" in rule and "!p.ext &&" in rule


def test_show_them_lists_only_the_large_videos_largest_first(cl):
    for name, size in (("clip.mp4", 5 * MB), ("film.mkv", 3 * GB), ("long.mp4", 7 * GB), ("disk.iso", 9 * GB)):
        _file(f"W3/{name}", size=size)
    card = cl.get("/api/analytics").json()["index"]["cleanup"]["big_videos"]
    assert card["files"] == 2
    link = _show_them("Large videos (over 1 GB)")
    r = cl.get("/api/search", params=link).json()
    assert [x["name"] for x in r["results"]] == ["long.mp4", "film.mkv"], f"its link shows other files than the card counts: {link}"
    assert r["total"] == card["files"]


def test_links_to_search_ask_for_an_order_it_knows():
    """An order the search doesn't know isn't refused: it lists the newest first, which is how "sort=size" went unseen."""
    from onenas.routes.common import SORTS
    src = os.path.join(ROOT, "app", "web", "src")
    asked = {(name, m[1]) for name in sorted(os.listdir(src)) if name.endswith(".ts")
             for m in re.finditer(r'#/search\?[^"`\s]*?\bsort=(\w+)', _page(name))}
    assert ("home.ts", "newest") in asked                                # it does find them
    assert not {a for a in asked if a[1] not in (*SORTS, "relevance")}


# ---------------------------------------------------------------- Review: "Approve all" says how many it moves
def _waiting(n, conf=0.5, first=0, ext=".pdf"):
    """n files waiting in Review, each to go to a folder of its own."""
    from onenas import db
    with db.connect() as c:
        c.execute("""WITH f AS (INSERT INTO items (path, name, ext, size, status)
                                SELECT 'W3/in/f' || g || %s, 'f' || g || %s, %s, 1, 'done' FROM generate_series(%s::int, %s::int) g
                                RETURNING id, path, name)
                     INSERT INTO suggestions (item_id, from_path, to_path, confidence, reason)
                     SELECT id, path, 'W3/out/' || name || '/' || name, %s, 'x' FROM f""", (ext, ext, ext, first, first + n - 1, conf))


def _approve_all(cl, action="reject", **filters):
    """What Review's "Approve all" asks of the NAS (rejecting, so that no file has to be there to move)."""
    r = cl.post("/api/suggestions/bulk", json={"action": action, "group": {"all": True, **filters}})
    assert r.status_code == 200, r.text
    return len(r.json()["done"])


def test_review_counts_all_that_fit_not_only_the_groups_it_sends(cl):
    _waiting(201); _waiting(3, conf=0.95, first=1000); _waiting(1, conf=0.95, first=2000, ext=".jpg")
    g = cl.get("/api/suggestions/groups", params={"by": "to"}).json()
    assert len(g["groups"]) == 200 and sum(x["n"] for x in g["groups"]) == 200          # the page adds these up: 200
    assert g["total"] == 205
    assert g["matching"] == 205                                                          # and this is what one press takes
    sure = {"min_conf": 0.9, "max_conf": 1, "kind": "document", "src": "W3/in", "q": "f1"}
    assert cl.get("/api/suggestions/groups", params={"by": "from", **sure}).json()["matching"] == 3
    assert cl.get("/api/suggestions/groups", params={"by": "to", "kind": "image"}).json()["matching"] == 1
    assert cl.get("/api/suggestions/groups", params={"by": "to", "q": "nothing like it"}).json() == {"total": 205, "matching": 0, "newest": None, "groups": [], "found": []}
    assert _approve_all(cl, **sure) == 3
    assert cl.get("/api/suggestions/groups", params={"by": "to"}).json()["matching"] == 202
    assert _approve_all(cl) == 202


def test_approve_all_says_the_number_it_moves():
    js = _page("review.ts")
    draw = js[js.index("export async function viewReview()"):js.index("export async function viewDupes()")]
    assert "g.matching" in draw
    # the button used to say "Approve all N shown", N being the files of the 200 groups on the page
    button = re.search(r'<button[^>]*data-act="rvEverything"[^>]*>[^<]*</button>', draw)[0]
    assert "shown" not in button and re.search(r'data-n="\$\{\w+\}"', button)
    press = js[js.index("rvEverything:"):js.index("rvOne:")]
    assert ".rvgroups" not in press and "shown" not in press                             # nor does the question add up the page
    assert "el.dataset.n" in press


def test_approve_all_says_so_when_one_press_cannot_take_them_all(cl):
    """One press takes 5,000 at most, the surest first. The page has to know that number to say it."""
    m = re.search(r"const RV_MOST = ([\d_]+);", _page("review.ts"))
    assert m, "the page doesn't know how many files one press takes at most"
    most = int(m[1])
    _waiting(most, conf=0.9); _waiting(2, conf=0.3, first=most)
    assert cl.get("/api/suggestions/groups", params={"by": "from"}).json()["matching"] == most + 2
    assert _approve_all(cl) == most
    assert [round(s["confidence"], 1) for s in cl.get("/api/suggestions").json()] == [0.3, 0.3]     # the least sure are left


def test_a_press_takes_only_what_the_page_counted(cl):
    """Files go on being read while Review is open. One that came in after the page was drawn isn't in the number
    its buttons say, so they mustn't take it: it waits for the next look."""
    _waiting(3)
    page = cl.get("/api/suggestions/groups", params={"by": "from"}).json()
    assert (page["matching"], [x["n"] for x in page["groups"]]) == (3, [3])
    _waiting(2, conf=0.9, first=10)                                  # surer than the others, and they'd go first
    group = {"by": "from", "key": "W3/in", "upto": page["newest"]}
    r = cl.post("/api/suggestions/bulk", json={"action": "reject", "group": {**group, "min_conf": 0.9}}).json()
    assert r["done"] == []                                           # a group's own button, of what's surer: only the new ones are
    assert _approve_all(cl, upto=page["newest"]) == 3
    assert cl.get("/api/suggestions/groups", params={"by": "from"}).json()["matching"] == 2
    assert cl.post("/api/suggestions/bulk", json={"action": "reject", "group": {**group, "upto": "last"}}).status_code == 400
    assert _approve_all(cl) == 2                                     # the iPhone app doesn't say up to where: all that's waiting


def test_review_buttons_take_what_the_page_was_drawn_from():
    """They used to send the filters as they were at the press. Pressed while a changed filter was still loading,
    "Approve all 5" asked about 5 files and moved every one that was waiting."""
    js = _page("review.ts")
    draw = js[js.index("export async function viewReview()"):js.index("export async function viewDupes()")]
    asked = re.search(r"(\w+) = \{ by: S\.rv\.by, \.\.\.rvFilt\(\) \}", draw[:draw.index("await ")])         # noted before the answer comes
    assert asked and f"rvDrawn = {{ ...{asked[1]}, upto: g.newest }}" in draw
    for press, end in (("rvGroup:", "rvEverything:"), ("rvEverything:", "rvOne:")):
        body = js[js.index(press):js.index(end)]
        assert "...need(rvDrawn" in body and "rvFilt()" not in body and "S.rv.by," not in body
    # and with more files in a group than one press takes, its button says what it takes and its question both
    assert re.search(r'data-act="rvGroup" data-v="approve"[^>]*>Approve \$\{Math\.min\(x\.n, RV_MOST\)\.toLocaleString\(\)\}<', draw)
    assert "rvSome(n)" in js[js.index("rvGroup:"):js.index("rvEverything:")]


# ---------------------------------------------------------------- Music: a song after an audiobook is a song again
def test_a_song_after_a_book_starts_as_a_song():
    js = _page("music.ts")
    play = js[js.index("export function playQueue("):js.index("// Audiobooks, podcasts and other long audio")]
    # "is another list starting?" was asked after the player's state had been overwritten with the new song, so
    # the answer was always no: the book's speed, controls and cover stayed, and so did Shuffle from the old list
    assert "list.includes(S.player?.cur ?? x)" not in play
    now = play.index("S.player = {")
    assert re.search(r"\bwas = S\.player, same = was\?\.queue === list;", play[:now])
    assert "if (how || !same) player.book = !!how?.book;" in play[now:]
    assert re.search(r"if \(!same\) \{ player\.shuffle = false; player\.orig = undefined; \}", play[now:])
    # loading a file puts the speed back to the audio's default one, which a book had set to its own
    assert re.search(r"au\.defaultPlaybackRate = player\.book \? [^;]+ : 1;", play[:play.index("au.src = ")])


def test_a_file_that_had_not_loaded_yet_does_not_hand_its_place_to_the_next():
    """Where to start, and whether a place is kept, belong to one file. A book passed over while its disk was still
    waking up left both behind: the song played instead began at the book's place, or was skipped when it isn't
    that long; and another book, paused before it had loaded, had 0:00 saved over the place it was at."""
    js = _page("music.ts")
    play = js[js.index("export function playQueue("):js.index("// Audiobooks, podcasts and other long audio")]
    begin = play[play.index("S.player = {"):play.index("$maybe(")]
    assert "player.long = false; player.resumeAt = how?.at ?? null;" in begin
    # one that carries on from Music says where after the call, so that isn't lost
    assert re.search(r"playQueue\(\[x\], 0\); if \(S\.player\) S\.player\.resumeAt = x\.position;", js)


# ---------------------------------------------------------------- the Map: the NAS's own photos are photos
def test_map_points_say_what_kind_each_file_is(cl):
    """What the Map's "Photos & videos" goes by: the NAS's own pictures come among its files, each with its kind."""
    place = json.dumps({"geo:lat": "35.2271", "geo:long": "-80.8431"})
    for name in ("IMG_1.jpg", "clip.mov", "survey.pdf"):
        _file(f"W3/trip/{name}", meta=place)
    files = {f["name"]: f["kind"] for f in cl.get("/api/map/points").json()["files"] if f["folder"] == "W3/trip"}
    assert files == {"IMG_1.jpg": "image", "clip.mov": "video", "survey.pdf": "pdf"}


def test_map_shows_the_nas_own_photos_as_photos():
    js = _page("photos.ts")
    m = js[js.index("export async function viewMap("):js.index("// A thumbnail Immich hasn't made yet")]
    # "Photos & videos" was Immich's alone: the NAS's own were under "Files", and without Immich the tab was empty
    assert 'show !== "files" ? pts.immich : []), files = (show !== "media" ? pts.files : [])' not in m
    assert re.search(r'\.kind === "image" \|\| \w+\.kind === "video"', m)                # the iPhone app's rule (MapPins.swift)
    # they were counted as files too
    assert "pts.immich.length.toLocaleString()} photos & videos" not in m and "pts.files.length.toLocaleString()} files" not in m
    # what's left is "Other files", as the option has always called it
    assert '["files", "Other files"]' in m and '["files", "Other files"]' in _page("prefs.ts")
    # and an empty map speaks of Immich only where there is one
    assert "; Immich needs to finish reading them first.\" : \"\"" not in m
    assert re.search(r"S\.cfg\.immich \? \"[^\"]*Immich[^\"]*\" : \"", m)


# ---------------------------------------------------------------- Duplicates: what becomes of a copy set aside
def test_a_copy_set_aside_is_deleted_with_the_trash(cl, monkeypatch):
    """Why the page can't say "Nothing is deleted": a copy set aside is in the Trash, and the Trash empties itself."""
    from onenas import config, db, files
    keep = _file("W3/Papers/deed.pdf", hash="d" * 64)
    aside = lambda rel: cl.post("/api/duplicates/resolve", json={"keep_id": keep, "remove_ids": [_file(rel, hash="d" * 64)]}).json()
    now = time.time()
    long_ago = lambda full: now - (40 * 86400 if "/W3/" in full else 0)

    monkeypatch.setattr(config, "TRASH_DAYS", 30)
    r = aside("W3/Downloads/deed (1).pdf")
    assert r == {"moved": ["_to_delete/W3/Downloads/deed (1).pdf"], "failed": []}
    copy = os.path.join(config.DATA_ROOT, r["moved"][0])
    mine = [e for e in cl.get("/api/trash").json()["items"] if e["path"] == r["moved"][0]]
    assert os.path.exists(copy) and len(mine) == 1 and mine[0]["empties"]            # the Trash page says when
    monkeypatch.setattr(files, "_when", long_ago)
    with db.connect() as c:
        c.execute("UPDATE moves SET moved_at = now() - interval '40 days'")
    assert files.empty_old() == 1 and not os.path.exists(copy)
    monkeypatch.undo()

    monkeypatch.setattr(config, "TRASH_DAYS", 0)                                     # Settings: 0 keeps everything
    copy = os.path.join(config.DATA_ROOT, aside("W3/Desktop/deed copy.pdf")["moved"][0])
    monkeypatch.setattr(files, "_when", long_ago)
    assert files.empty_old() == 0 and os.path.exists(copy)
    assert os.path.exists(os.path.join(config.DATA_ROOT, "W3/Papers/deed.pdf"))      # the one that was kept, all along


def test_duplicates_says_how_long_the_trash_keeps_a_copy(cl, monkeypatch):
    from onenas import config
    for days in (30, 7, 0):
        monkeypatch.setattr(config, "TRASH_DAYS", days)
        assert cl.get("/api/duplicates").json()["trash_days"] == days


def test_duplicates_page_says_the_copies_go_to_the_trash():
    js = _page("review.ts")
    assert "Nothing is deleted. Empty that folder yourself" not in js
    dup = "".join(js[js.index(a):js.index(b)] for a, b in (("export async function viewDupes()", "export async function viewRules()"),
                                                           ("  fpKeep:", "  addExclude:"), ("  dupResolve:", "  ruleEdit:")))
    # it's the Trash (the page that lists it, puts things back and says when each goes), not a folder to empty yourself
    assert "_to_delete" not in dup and 'href="#/trash"' in dup
    assert re.search(r"trash_days \? `[^`]*deleted for good \$\{[^`]*days?[^`]*` : \"Nothing is deleted until you empty the Trash", dup)


# ---------------------------------------------------------------- Import: where Mail, Keep and Contacts go
def test_import_page_names_the_folders_things_really_go_to():
    from onenas import importer
    js = _page("import.ts")
    assert "Imports/Google/" not in js and "Imports/<source>/<product>" not in importer.__doc__      # no such folder
    for product in ("Mail", "Keep", "Contacts"):
        folder = posixpath.dirname(importer.target(f"Takeout/{product}/one.txt", "google", None))
        assert folder == f"Imports/Google {product}" and f"<code>{folder}</code>" in js
    assert importer.target("Apple export/Notes/one.txt", "icloud", None).startswith("Imports/iCloud/") and "<code>Imports/iCloud</code>" in js


# ---------------------------------------------------------------- Automations: one file is "it"
def test_automation_form_says_it_of_one_file():
    line = next(x for x in _page("automations.ts").splitlines() if "already here match" in x)
    # "1 file already here matches. They stay as they are": the second sentence was the same whatever the number
    assert ". They stay as they are; this is for ones that arrive from now on." not in line
    assert re.search(r'r\.matched === 1 \? "It stays as it is; this" : r\.matched \? "They stay as they are; this" : "This"\} is for ones that arrive', line)


# ---------------------------------------------------------------- a file's details: how far the NAS is with it
def test_file_details_say_the_status_in_plain_words():
    js = _page("preview.ts")
    assert "esc(it.status)" not in js                                   # the NAS's own word, as it's stored
    table = re.search(r"const STATUS_WORDS: Record<string, string> = \{([^}]*)\}", js)
    assert table, "the page has no words of its own for a file's status"
    words = dict(re.findall(r'(\w+): "([^"]*)"', table.group(1)))
    with open(os.path.join(ROOT, "app", "onenas", "schema.sql"), encoding="utf-8") as f:
        stored = re.search(r"status\s+TEXT NOT NULL DEFAULT 'new',\s*-- ([\w |]+)", f.read()).group(1).split(" | ")
    # every state a file can be in has its words, and they're the ones the iPhone app uses for it
    assert stored == ["new", "extracted", "done", "error"] and list(words) == stored
    assert list(words.values()) == ["Waiting to be read", "Read, waiting for its tags", "Fully processed", "Couldn't be read"]
    assert '<div>Status</div><div>${esc(STATUS_WORDS[it.status ?? ""] || it.status)}' in js     # a word it doesn't know: as stored


# ---------------------------------------------------------------- signing: "Use my saved one" and the tick
def test_use_my_saved_one_goes_by_the_tick():
    js = _page("pdf.ts")
    box = js[js.index("export function signature()"):js.index("/** Pick another PDF or picture by name */")]
    saved = box[box.index('const so = $maybe("#sgo", bg)'):box.index('$("#sgy", bg).onclick')]
    # with "Remember it in this browser" taken off, the saved one is used this once more and then forgotten
    assert re.search(r'keep = \$<HTMLInputElement>\("#sgk", bg\)\.checked', saved), "the saved-one button doesn't look at the tick"
    assert re.search(r'im\.onload = \(\) => \{ if \(!keep\) ls\("sign", ""\); end\(\{ url: old, ratio: im\.width / im\.height \}\); \}', saved)
    # and one that can't be shown any more isn't a button that does nothing
    assert re.search(r'im\.onerror = \(\) => \{ ls\("sign", ""\);[^}]*toast\(', saved)
