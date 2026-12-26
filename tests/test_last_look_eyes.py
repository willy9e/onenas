"""A last look at 0.27.0 with fresh eyes: what a second reader found in everything that's to be released. Each test here
failed before its repair. The web app has no tests of its own, so what only a browser runs is read from its source."""
import json
import os
import re

import pytest

from conftest import ROOT, client, reset_db
from test_fixes_v3 import T7, nas  # noqa: F401  (a fixture)
from test_fixes_x12 import FILMS, ONENAS, REFUSED, _drives_page, _runs, box, volumes  # noqa: F401  (the last two are fixtures)
from test_fixes_x4 import _anon, _link, _phone


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    """Signed in as the owner of a NAS with folders of its own, set as OneNAS comes."""
    from onenas import config, memo
    reset_db()
    t = client(addons=())
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path / "files"))
    monkeypatch.setattr(config, "TRASH_DAYS", 30)
    monkeypatch.setattr(config, "APP_FILES", True)
    monkeypatch.setattr(config, "APP_FILES_KEEP", [])
    monkeypatch.setattr(config, "EXCLUDE_FOLDERS", [])
    os.makedirs(tmp_path / "files" / "In")
    memo.forget()
    yield t
    memo.forget()


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _write(*rels, body=b"x"):
    for rel in rels:
        os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
        with open(_full(rel), "wb") as f:
            f.write(body)


def _rows(sql, *a):
    from onenas import db
    with db.connect() as c:
        return c.execute(sql, a).fetchall()


def _listed():
    return sorted(r["path"] for r in _rows("SELECT path FROM items"))


def _scan(sub=None):
    from onenas import db, scanner
    with db.connect() as c:
        return scanner.scan(c, sub)


# ---------------------------------------------------------------- the updater, when Docker refuses to start OneNAS
# What Docker did, as its Compose does it: the scanner is made anew when its volumes aren't the ones that it runs with
SCANNER = """
  has=$(jq -r '.services.worker.volumes[]?.source' "$ST/drives.compose.yml")
  [ "$has" = "$(cat "$HOME/scanner" 2>/dev/null)" ] || { echo "$has" > "$HOME/scanner"; echo $has >> "$HOME/anew"; }
"""


def _anew(box):
    """The volumes that the scanner got each time it was made anew: whatever it was doing was cut off then."""
    f = box.at / "anew"
    said = f.read_text().splitlines() if f.exists() else []
    f.unlink(missing_ok=True)
    return said


@pytest.mark.parametrize("says", [
    "Error response from daemon: driver failed programming external connectivity on endpoint onenas-web-1 (4e1f): Bind for 0.0.0.0:8484 failed: port is already allocated",
    "Error response from daemon: failed to set up container networking: driver failed programming external connectivity on endpoint onenas-web-1 (4e1f): failed to bind host port 0.0.0.0:8484/tcp: address already in use",
    "Error response from daemon: driver failed programming external connectivity on endpoint onenas-web-1 (4e1f): failed to bind host port for 192.168.1.5:8484:172.18.0.4:8080/tcp: cannot assign requested address"])
def test_when_the_port_is_taken_the_scanner_isnt_started_anew_every_half_hour(volumes, nas, says):
    """Another app has OneNAS's port, or the address that OneNAS is to answer at isn't the NAS's. Every half hour the updater tried
    without the volumes, which has nothing to do with it, and then with them again. The scanner and the inbox, which do run
    then, were made anew each time, and whatever they were doing was cut off."""
    volumes.docker(ONENAS.replace("start() {\n", "start() {" + SCANNER + """
  [ -z "$TAKEN" ] || { rm -f "$HOME/onenas"; echo "$TAKEN" >&2; echo "$TAKEN" > "$HOME/stopped"; exit 1; }
""", 1))
    (volumes.at / "scanner").write_text(f"{T7}\n{FILMS}\n")
    (volumes.at / "onenas").unlink()                                    # the NAS has just come on, and Docker started all but the pages
    (volumes.at / "stopped").write_text(says)
    before = (volumes.st / "drives.compose.yml").read_text()
    volumes.turn(LATE="0", TAKEN=says)
    assert "OneNAS couldn't be started" in volumes.log() and _anew(volumes) == [], volumes.log()
    assert (volumes.st / "drives.compose.yml").read_text() == before and _drives_page(nas) == (False, None)
    volumes.turn(LATE="0")                                              # the port is free
    assert _runs(volumes) == ["v1", T7, FILMS] and _anew(volumes) == [] and _drives_page(nas) == (False, None)


@pytest.mark.parametrize("dead", ["", T7])
def test_a_start_that_works_in_the_end_isnt_called_a_failure(volumes, nas, dead):
    """Docker refused twice, with and without the volumes, and said nothing about any. Then they were put back, that worked, and
    the log said that OneNAS couldn't be started."""
    volumes.docker(ONENAS.replace("start() {\n", """start() {
  { [ -n "$DEAD" ] && grep -q "$DEAD" "$ST/drives.compose.yml"; } || [ ! -s "$HOME/refuses" ] || {
    sed -i.bak 1d "$HOME/refuses"; rm -f "$HOME/onenas"; echo "Error response from daemon: context deadline exceeded" | tee "$HOME/stopped" >&2; exit 1; }
""", 1))
    (volumes.at / "onenas").unlink()
    (volumes.at / "stopped").write_text("Error response from daemon: context deadline exceeded")
    (volumes.at / "refuses").write_text("once\ntwice\n")
    volumes.turn(LATE="0", DEAD=dead and f'"{dead}"', SAYS=REFUSED)
    assert _runs(volumes) == ["v1"] + [v for v in (T7, FILMS) if v != dead], volumes.log()
    assert "couldn't be started" not in volumes.log()
    # and the page says what is there, and why the other one isn't
    listed = json.loads((volumes.st / "drives.compose.yml").read_text())["services"]["web"]["volumes"]
    assert [v["source"] for v in listed] == [v for v in (T7, FILMS) if v != dead]
    assert _drives_page(nas) == ((True, REFUSED) if dead else (False, None))


# ---------------------------------------------------------------- programs' own files that somebody sends or puts back
PROGRAMS = ["backup.dump", "notes.tmp", "x.lock", "film.mp4.part", ".env", "db.sqlite3-wal", "3f786850e387550fdab836ed7e6dc881"]


def _sends(cl, how, folder, name):
    """One file sent into this folder. What's answered."""
    if how == "Browse":
        r = cl.post("/api/fs/upload", params={"path": folder, "name": name}, content=b"sent")
    elif how == "a phone":
        r = _anon().post("/api/send", params={"name": name}, content=b"sent", headers=_phone(cl, folder))
    else:
        r = _anon().put(_link(cl, folder), params={"name": name}, content=b"sent")
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("how", ["Browse", "a phone", "an upload link"])
def test_a_programs_file_that_somebody_sends_isnt_listed_for_an_hour(cl, how, monkeypatch):
    """Scans leave programs' own files out. One that came by an upload was put into the index all the same: it was in search
    and in What changed, and the next scan took it out again, though it was on the disk."""
    from onenas import config
    _write("app/docker-compose.yml")
    sent = [("In", n) for n in PROGRAMS] + [("app", "notes.txt"), ("app", "export.zip")]
    got = {f"{f}/{n}": _sends(cl, how, f, n) for f, n in [*sent, ("In", "letter.txt"), ("app", "photo.jpg")]}
    mine = ["In/letter.txt", "app/photo.jpg"]
    assert all(os.path.isfile(_full(f"{f}/{n}")) for f, n in sent)
    assert _listed() == mine
    if how == "Browse":                                                 # which says in What changed what came
        assert sorted(r["path"] for r in _rows("SELECT path FROM file_events")) == mine
    _scan()
    assert _listed() == mine                                            # as the scan has it
    if how == "Browse":                                                 # the page says so of the others
        assert {p for p, r in got.items() if r["id"] is None} == {f"{f}/{n}" for f, n in sent}
    # Settings: an app's folder that's indexed all the same, and then all of them
    monkeypatch.setattr(config, "APP_FILES_KEEP", ["app"])
    _sends(cl, how, "app", "more.txt")
    monkeypatch.setattr(config, "APP_FILES", False)
    _sends(cl, how, "In", "more.tmp")
    assert {"app/more.txt", "In/more.tmp"} <= set(_listed())
    _scan()
    assert {"app/more.txt", "In/more.tmp"} <= set(_listed())


def test_what_is_answered_for_a_programs_file_is_true(cl):
    """It's on the NAS, and nobody is told that it's anywhere it isn't."""
    assert _sends(cl, "Browse", "In", "backup.dump") == {"path": "In/backup.dump", "bytes": 4, "id": None}
    assert _sends(cl, "a phone", "In", "more.dump") == {"ok": True, "message": "Saved to In", "name": "more.dump"}
    assert _sends(cl, "an upload link", "In", "last.dump") == {"ok": True, "bytes": 4}
    assert sorted(os.listdir(_full("In"))) == ["backup.dump", "last.dump", "more.dump"]


@pytest.mark.parametrize("how", ["the Trash page", "Undo"])
def test_a_programs_file_comes_back_from_the_trash_as_scans_have_it(cl, how, monkeypatch):
    """Put back, it was listed until the next scan. But those that somebody did something with stay, and with all that's known of them."""
    from onenas import config, db, organize
    names = ["old.dump", "edited.dump", "album.dump", "played.dump", "letter.txt"]
    monkeypatch.setattr(config, "APP_FILES", False)                     # OneNAS listed them all, before it knew of programs' files
    _write(*(f"In/{n}" for n in names))
    _scan()
    ids = {r["name"]: r["id"] for r in _rows("SELECT id, name FROM items")}
    assert cl.patch(f"/api/items/{ids['edited.dump']}", json={"tags": ["keep"]}).status_code == 200
    with db.connect() as c:
        a = c.execute("INSERT INTO albums (name, owner) VALUES ('A', 'owner') RETURNING id").fetchone()["id"]
        c.execute("INSERT INTO album_items (album_id, item_id) VALUES (%s, %s)", (a, ids["album.dump"]))
        p = c.execute("INSERT INTO playlists (name) VALUES ('P') RETURNING id").fetchone()["id"]
        c.execute("INSERT INTO playlist_items (playlist_id, item_id, pos) VALUES (%s, %s, 1)", (p, ids["played.dump"]))
    monkeypatch.setattr(config, "APP_FILES", True)
    assert cl.post("/api/fs/trash", json={"item_ids": list(ids.values())}).json()["trashed"] == len(ids) and _listed() == []
    if how == "Undo":
        with db.connect() as c:
            for m in c.execute("SELECT id FROM moves ORDER BY id").fetchall():
                organize.undo(c, m["id"])
    else:
        r = cl.post("/api/trash/restore", json={"paths": [f"_to_delete/In/{n}" for n in names]}).json()
        assert r["restored"] == len(ids) and r["errors"] == []
    kept = {n: i for n, i in ids.items() if n != "old.dump"}
    for _ in range(2):                                                  # and after the next scan
        assert sorted(os.listdir(_full("In"))) == sorted(names)
        assert {r["name"]: r["id"] for r in _rows("SELECT id, name FROM items")} == kept
        assert _rows("SELECT tags FROM items WHERE name = 'edited.dump'")[0]["tags"] == ["keep"]
        assert len(_rows("SELECT 1 FROM album_items")) == len(_rows("SELECT 1 FROM playlist_items")) == 1 and not _rows("SELECT 1 FROM trash_kept")
        _scan()


def test_one_that_onenas_knew_nothing_of_isnt_listed_by_undo_either(cl):
    from onenas import db, organize
    _write("In/letter.txt", "In/backup.dump")
    with db.connect() as c:
        for n in ("letter.txt", "backup.dump"):
            organize.trash(c, f"In/{n}", None)
        assert _listed() == []
        for m in c.execute("SELECT id FROM moves ORDER BY id").fetchall():
            organize.undo(c, m["id"])
    assert sorted(os.listdir(_full("In"))) == ["backup.dump", "letter.txt"] and _listed() == ["In/letter.txt"]


# ---------------------------------------------------------------- links that are over
@pytest.mark.parametrize("which, made, page", [
    ("/api/upload-links", {"folder": "In", "title": "Papers"}, "phone.ts"), ("/api/shares", {"path": "In"}, "security.ts")])
def test_a_link_that_had_ended_by_itself_isnt_said_to_be_turned_off(cl, which, made, page):
    """When an account was deleted, all of its links were turned off, also those that had ended long ago: the list said that
    they were turned off on that day. So it did when somebody pressed Turn off in a page that was open since before the end."""
    from onenas import db
    table = {"/api/upload-links": "upload_links", "/api/shares": "shares"}[which]
    password = "Correct-Horse-Staple-9"
    uid = cl.post("/api/accounts", json={"name": "Ann", "password": password, "role": "editor"}).json()["id"]
    ann = _anon()
    assert ann.post("/api/login", json={"name": "Ann", "password": password}).status_code == 200
    ended, pressed, runs = (ann.post(which, json={**made, "days": 30}).json()["id"] for _ in range(3))
    with db.connect() as c:
        c.execute(f"UPDATE {table} SET created_at = '2026-09-01', expires_at = '2026-10-01 12:00+00' WHERE id = ANY(%s)", ([ended, pressed],))
    assert ann.post(f"{which}/{pressed}/end").status_code == 200
    assert cl.delete(f"/api/accounts/{uid}").status_code == 200
    links = {r["id"]: r for r in cl.get(which).json()}
    assert not any(r["live"] or r["url"] for r in links.values())
    assert [links[i]["revoked_at"] for i in (ended, pressed)] == [None, None] and links[ended]["expires_at"].startswith("2026-10-01")
    assert links[runs]["revoked_at"] < links[runs]["expires_at"]        # this one was
    if table == "shares":                                               # as is one that would never have ended
        never = cl.post(which, json={**made, "days": None}).json()["id"]
        assert cl.post(f"{which}/{never}/end").status_code == 200
        assert next(r["revoked_at"] for r in cl.get(which).json() if r["id"] == never)
    with open(os.path.join(ROOT, "app", "web", "src", page), encoding="utf-8") as f:
        assert "x.revoked_at ? `turned off ${fmtDate(x.revoked_at)}` : `ended ${fmtDate(x.expires_at)}`" in f.read()


# ---------------------------------------------------------------- Home's search box in a window that's no phone's, but not wide
def _holds(css, width):
    """The rules of a stylesheet that hold in a window this wide, on the screen."""
    out, at = [], 0
    for m in re.finditer(r"@media ([^{]+)\{", css):
        if m.start() < at:
            continue
        end, deep = m.end(), 1
        while deep:
            deep += {"{": 1, "}": -1}.get(css[end], 0)
            end += 1
        out.append(css[at:m.start()])
        wide = {k: int(v) for k, v in re.findall(r"(max|min)-width:(\d+)px", m[1])}
        if wide and wide.get("min", 0) <= width <= wide.get("max", width):
            out.append(css[m.end():end - 1])
        at = end
    return "".join(out) + css[at:]


def test_homes_search_box_takes_the_bar_on_a_tablet_too():
    """With the greeting in the middle of the bar the box was 164 px wide on a tablet held upright, 118 beside "Update v0.28.0",
    also while somebody typed in it, and so was the list of what it finds. On a phone it had the whole bar then."""
    with open(os.path.join(ROOT, "app", "onenas", "static", "app.css"), encoding="utf-8") as f:
        css = f.read()
    typing = ".top.greets:has(.q:focus-within,.q input:not(:placeholder-shown))"
    for width in (375, 768, 834, 900, 1000, 1032):                      # phones, tablets held upright, half a screen
        now = _holds(css, width)
        assert typing + "{grid-template-columns:minmax(0,1fr) max-content}" in now and typing + " .hello{display:none}" in now, width
        assert " .q{max-width:none}" in now, width                       # 340 px are for beside the greeting
    assert typing not in _holds(css, 1280)                              # there's room for both


# ---------------------------------------------------------------- the bar at the top, and an answer that comes late
def _src(name):
    """A page of the web app, as it is written."""
    with open(os.path.join(ROOT, "app", "web", "src", name), encoding="utf-8") as f:
        return f.read()


def test_an_answer_that_comes_late_leaves_the_open_pages_bar_alone():
    """Approve in Review, for a file whose move takes a while, and then Home: when the answer came the menu was drawn as Review's,
    which was lit, and Home's greeting went, whatever page was open."""
    late = []
    for name in sorted(os.listdir(os.path.join(ROOT, "app", "web", "src"))):
        if not name.endswith(".ts"):
            continue
        s = _src(name)
        for m in re.finditer(r'renderNav\("(\w+)"\)', s):
            # a page draws the menu as its own where it's drawn itself: at once, or once it has seen that it's still the open one
            fn = s[s.rindex("\nexport ", 0, m.start()) + 1:m.start()]
            waits = fn.rfind("await ")
            if not re.match(r"export (async )?function view", fn) or waits >= 0 and "if (!here()) return;" not in fn[waits:]:
                late.append(f"{name}:{s.count(chr(10), 0, m.start()) + 1}")
    assert late == []
    rv = _src("review.ts")                  # and what's decided in Review counts in the menu at once, on whatever page
    assert len(re.findall(r"S\.pending = [^;]+; renderNav\(parseHash\(\)\.route\);", rv)) == 3


# ---------------------------------------------------------------- Shipping: saved, and then the NAS can't be reached
def test_shipping_says_so_when_its_page_cant_be_read_again():
    """ "Arrived" was stored, and then the connection broke: the page stayed as it was, with "Arrived" to press again, and said
    nothing. What's drawn anew has to be waited for, or guard() never hears that it failed."""
    with open(os.path.join(ROOT, "addons", "shipping", "web", "shipping.ts"), encoding="utf-8") as f:
        s = f.read()
    again = re.findall(r"([^;{}]*)\breload\(\)", s.split("const reload = ", 1)[1])
    assert len(again) == 3 and all(a.endswith(" if (here()) await ") for a in again)


# ---------------------------------------------------------------- a file dropped while Browse is still on its way
def test_a_file_dropped_before_browse_has_come_doesnt_go_into_the_folder_seen_last():
    """Browse counted as open from the moment it was pressed: until its folder had come, or for good when it couldn't be read, a
    file dropped on what was still Photos went into the folder that was seen last. (Tried in a browser.)"""
    js = _src("browse.ts")
    drop = js[js.index("export function dropUpload("):js.index("/** Why sending a file got no answer")]
    assert 'const browsing = () => onPage("browse")() && !!$maybe(".crumbs, .lockgate", el);' in drop
    # which is what every page of Browse starts with, and no other page has
    pages = js[js.index("export async function viewBrowse("):js.index("// Upload: the Upload button")] + js[js.index("export async function viewLocked("):]
    drawn = re.findall(r"view\(\)\.innerHTML = `\s*<div class=\"([\w-]+)\"", pages)
    assert len(drawn) == pages.count("view().innerHTML = ") == 4 and set(drawn) == {"crumbs", "lockgate"}
    webs = [os.path.join(ROOT, "app", "web", "src")] + [os.path.join(ROOT, "addons", x, "web") for x in os.listdir(os.path.join(ROOT, "addons")) if os.path.isdir(os.path.join(ROOT, "addons", x, "web"))]
    for web in webs:
        for name in os.listdir(web):
            if name.endswith(".ts") and name != "browse.ts":
                with open(os.path.join(web, name), encoding="utf-8") as f:
                    assert not re.search(r"class=\"[^\"]*\b(crumbs|lockgate)\b", f.read()), name


# ---------------------------------------------------------------- a folder as the AI writes it
@pytest.mark.parametrize("said", ["Taxes/2024 /", "Taxes/2024\n/", "Taxes/2024\t//", "/ Taxes/2024", " / Taxes/2024\u00a0/ ", "Taxes/2024", "/Taxes/2024/"])
def test_a_folder_that_the_ai_ends_with_a_space_and_a_slash_is_the_one_thats_there(cl, monkeypatch, said):
    """ "Taxes/2024 /" was taken for a folder with a space at the end of its name, which isn't there: the suggestion was dropped
    without a word. White space at the ends was taken off, but not when a slash came after it, or before it."""
    monkeypatch.syspath_prepend(os.path.join(ROOT, "addons", "ai"))
    from addon_ai import ollama
    from onenas import organize
    _write("Taxes/2024/a.pdf")
    idea = ollama.parse_result(json.dumps({"suggested_folder": said, "suggested_name": "Return", "confidence": 0.9}))
    assert organize.missing(idea["suggested_folder"]) == ""
    assert organize.build_target({"name": "scan.pdf"}, idea) == "Taxes/2024/Return.pdf"


# ---------------------------------------------------------------- names to skip
def test_skipping_a_name_says_what_is_gone_for_good(cl, monkeypatch):
    """As "Folders to leave out" does. Files under such a name leave the index with all that people gave them, also those that
    somebody edited or put in an album. The note under the box only said where to leave out one particular folder."""
    from onenas import config
    _write("Old papers/letter.txt", "In/bill.txt")
    _scan()
    letter = _rows("SELECT id FROM items WHERE name = 'letter.txt'")[0]["id"]
    assert cl.patch(f"/api/items/{letter}", json={"tags": ["keep"]}).status_code == 200
    was = config.EXCLUDE
    monkeypatch.setattr(config, "EXCLUDE", [*was, "Old*"])
    _scan()
    assert _listed() == ["In/bill.txt"] and os.path.isfile(_full("Old papers/letter.txt"))
    monkeypatch.setattr(config, "EXCLUDE", was)                         # taken out again: it's a new file
    _scan()
    assert [r["tags"] or [] for r in _rows("SELECT tags FROM items WHERE name = 'letter.txt'")] == [[]]
    page = _src("settings.ts")
    box = page[page.index('data-k="exclude_patterns"'):page.index("Always left alone, as one piece")]
    assert "drop out of search and Browse at the next scan" in box and "Nothing on the disk changes." in box
    assert "The tags, details and reminders you gave them, their places in albums and their earlier versions are gone for good then" in box


# ---------------------------------------------------------------- the disk in one bar
def test_the_room_that_a_disk_keeps_back_isnt_called_not_measured(monkeypatch):
    """An ext4 disk keeps 5% of itself for the system. That's neither free nor used, and Analytics listed it as "Not measured",
    200 GB of it on a 4 TB disk where everything had been measured, as if files were in it that OneNAS couldn't see."""
    from types import SimpleNamespace
    from onenas import analytics
    block, all_, left = 4096, 1_000_000_000, 250_000_000
    monkeypatch.setattr(analytics.os, "statvfs", lambda p: SimpleNamespace(f_frsize=block, f_blocks=all_, f_bfree=left, f_bavail=left - all_ // 20))
    disk = analytics.disk_usage("/")
    measured = (all_ - left) * block
    assert disk == {"total": all_ * block, "used": measured, "free": (left - all_ // 20) * block}
    sum_ = re.search(r"const rest = (.+?) - parts\.reduce\(", _src("analytics.ts"))[1]             # as the page has it: "disk.used"
    assert eval(sum_, {"disk": SimpleNamespace(**disk)}) - measured == 0, sum_


# ---------------------------------------------------------------- the option for alerts on backups
def test_the_option_for_backup_alerts_says_all_it_turns_off():
    """It was called "A backup is overdue". Whoever took the tick out, tired of an old Time Machine, wasn't told either when the
    off-site backup or copy failed, nor when OneNAS's own backup couldn't be restored."""
    label = re.search(r'\["backup", "([^"]+)"\]', _src("connections.ts"))[1]
    for word in ("overdue", "off-site", "restored"):
        assert word in label, word
    asks = {}
    for name in ("notify.py", "offsite.py", "offsite_files.py"):
        with open(os.path.join(ROOT, "app", "onenas", name), encoding="utf-8") as f:
            asks[name] = len(re.findall(r'"backup" in (?:ev|config\.NOTIFY_EVENTS)\b', f.read()))
    assert asks == {"notify.py": 2, "offsite.py": 1, "offsite_files.py": 1}


# ---------------------------------------------------------------- what's asked, and what's answered yes without being shown
def _past(src, i, close):
    """Where the code from src[i] on is over: after the bracket `close`, when it's no bracket's or text's in between."""
    while src[i] != close:
        if src[i] in "\"'`":
            i = _text(src, i)[1]
        else:
            i = _past(src, i + 1, {"(": ")", "[": "]", "{": "}"}[src[i]]) if src[i] in "([{" else i + 1
    return i + 1


def _text(src, i):
    """The text whose first quote is src[i], and where it's over. For what's in ${…} it has "…": that isn't always there."""
    said, quote, i = "", src[i], i + 1
    while src[i] != quote:
        if quote == "`" and src.startswith("${", i):
            said, i = said + "…", _past(src, i + 2, "}")
        else:
            said, i = said + (" " if src[i] == "\\" else src[i]), i + (2 if src[i] == "\\" else 1)
    return said, i + 1


def _asks():
    """Every question of the web app's and the add-ons' pages: the page, how it's asked, and its words (or the name of what holds them)."""
    out, web = [], os.path.join(ROOT, "app", "web", "src")
    pages = [os.path.join(web, f) for f in os.listdir(web)]
    pages += [os.path.join(at, f) for at, _, files in os.walk(os.path.join(ROOT, "addons")) if os.path.basename(at) == "web" for f in files]
    for page in sorted(p for p in pages if p.endswith(".ts")):
        with open(page, encoding="utf-8") as f:
            src = f.read()
        for m in re.finditer(r"(?<![\w.])(?:window\.)?(confirm|askAnyway)\(", src):
            said = src[m.end():_past(src, m.end(), ")") - 1]
            out.append((os.path.basename(page), m[1], _text(said, 0)[0] if said[0] in "\"'`" else said))
    return out


def test_replacing_a_pdf_says_that_the_earlier_version_still_has_what_was_blacked_out():
    """ "Really gone", says the tool, and Replace keeps the file as it was under its Earlier versions, for everybody who may open the
    file. The question that said so was answered yes without being shown, as "Ask are you sure?" comes."""
    how = {said: way for page, way, said in _asks() if page == "pdf.ts" and said.startswith("Replace …?")}
    assert sorted(how.values()) == ["askAnyway", "confirm"]
    for said, way in how.items():
        assert ("blacked out" in said) == (way == "askAnyway"), said
    pdf = _src("pdf.ts")
    pdf = pdf[pdf.index("  pdReplace: "):pdf.index("  pdSplit: ")]
    assert "black ? askAnyway(" in pdf and "still has what you blacked out" in pdf[pdf.index("await saved("):]       # and said once it's done


def test_giving_a_person_a_name_that_is_taken_asks_before_they_are_merged():
    """The question whether to merge the two was answered yes without being shown, as "Ask are you sure?" comes, and all the photos
    of both were under one name: there's no way back from that (faces.py)."""
    asked = [(way, said) for page, way, said in _asks() if page == "people.ts"]
    assert [way for way, _ in asked] == ["askAnyway"] and "Merge them into one?" in asked[0][1] and "can't be undone" in asked[0][1]


def test_turning_off_the_way_in_that_you_came_by_is_asked_first():
    """Away from home, one press on "Turn off" and OneNAS was out of reach: the question that said so was answered yes without being
    shown, as "Ask are you sure?" comes."""
    [(way, said)] = [(way, said) for page, way, said in _asks() if page == "remote.ts"]
    assert way == "askAnyway" and said.startswith("here ? `Turn off ${n}? You're using it right now: ")


# As OneNAS comes ("Ask are you sure?": only before deleting or emptying), these are answered yes and nobody sees them. Each with why
# that's right: it can be undone, nothing of anybody's is lost, or it's what the option was chosen for. A new question that says
# nothing of deleting comes here with its reason, or is asked with askAnyway (prefs.ts).
UNSEEN = {
    ("accounts-page.ts", "Sign … out everywhere?"): "they sign in again with the password they have",
    ("ai.ts", "Turn off the AI on this NAS?"): "it's turned on again right there; what it read and its model stay",
    ("ai.ts", "Use the AI on this NAS instead of …?"): "turning it off puts the address from before back",
    ("apps.ts", "Restart …?"): "the app is back in a few seconds",
    ("automations.ts", "Do this for the … matching file"): "each move can be undone in History",
    ("menu-settings.ts", "Put the menu back the way it comes"): "how the menu looks, no file",
    ("pdf.ts", "Replace …? The one before is kept under its Earlier versions."): "it's put back from there; with something blacked out it's asked",
    ("phone.ts", "Turn off sending from …?"): "what it sent stays, and it's set up again in a minute",
    ("prefs.ts", "Put this section's options back to the defaults?"): "options, no file",
    ("review.ts", "msg"): "Undo in History, for many at once: the files go back where they were, and can be approved again",
    ("review.ts", "Move this file back where it was"): "the same for one file",
    ("safety.ts", "Put this version back?"): "the file as it is now is kept as a version first",
    ("safety.ts", "Put back the good copy OneNAS kept?"): "what it replaces is what the check found damaged",
    ("safety.ts", "Mark this file as changed on purpose?"): "the file and its kept versions stay as they are",
    ("security.ts", "Turn off this link?"): "a new one is made as quickly",
    ("security.ts", "Replace your filing rules, saved searches"): "the password is asked for next; where a property would go, it says removed, and is asked",
    ("settings.ts", "Try photo search on the graphics chip?"): "it's turned off again right there",
    ("settings.ts", "Make a new private link?"): "the new one stands there at once, for whatever used the old one",
    ("settings.ts", "Stop copying …?"): "what was copied stays; while a copy runs it speaks of the Trash, and is asked",
    ("status.ts", "Check every PDF and turn scans into searchable PDFs?"): "each original is kept in _originals",
    ("status.ts", "Put the …… file"): "Undo in History, once more: they can be moved or renamed again",
    ("updates.ts", "Restart OneNAS now?"): "it's back in half a minute",
    ("updates.ts", "Install …?"): "the button says so itself, and nothing is lost",
}


def test_what_is_answered_yes_without_being_shown_is_known():
    """ "Ask are you sure?" goes by the words of a question (prefs.ts, applyUi): one that says nothing of deleting is answered yes. Three
    that needed asking weren't shown that way. Words that are only in a question at times (in ${…}) don't count here."""
    from onenas import prefs
    assert prefs.SPEC["ui.confirm"][1] == "deletes"
    words = re.compile(re.search(r'how === "deletes" && !/([^/]+)/i\.test', _src("prefs.ts"))[1], re.I)
    asks = _asks()
    assert len(asks) > 60
    unseen = [(page, said) for page, way, said in asks if way == "confirm" and not words.search(said)]
    # this one's words are put together by forgets(), which says of every drive that goes or gets another name what OneNAS forgets
    unseen.remove(("storage.ts", "ask"))
    said = _src("storage.ts")
    said = said[said.index("function forgets("):said.index("async function applyDrives(")]
    assert len(re.findall(r"OneNAS (?:would )?forgets? ", said)) == 3
    new = [q for q in unseen if sum(q[0] == page and q[1].startswith(begins) for page, begins in UNSEEN) != 1]
    assert not new, f"answered yes without being shown: ask with askAnyway (prefs.ts), or say in UNSEEN why that's right: {new}"
    old = [k for k in UNSEEN if not any(page == k[0] and q.startswith(k[1]) for page, q in unseen)]
    assert not old, f"no longer there, or asked now: {old}"
