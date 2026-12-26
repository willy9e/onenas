"""Names: those the AI suggests, those people type, and those that are looked up with a pattern. And what Browse is
answered when there was nothing to do. Each test here failed before its fix."""
import os
import posixpath
import threading
import time
from urllib.parse import urlparse

import pytest

from conftest import client, reset_db


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    """Signed in as the owner, with a NAS folder of its own: its top and its Trash are nobody else's."""
    reset_db()
    t = client(addons=())
    from onenas import config, memo
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    memo.forget()
    yield t
    memo.forget()


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _folder(rel):
    os.makedirs(_full(rel), exist_ok=True)


def _here(rel=""):
    return sorted(os.listdir(_full(rel)))


def _file(rel, body=b"x", **cols):
    """A file on the disk and in the index, read already. Its id."""
    from onenas import db, scanner
    os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
    with open(_full(rel), "wb") as f:
        f.write(body)
    with db.connect() as c:
        i = scanner.index_one(c, rel)
        cols = {"status": "done", **cols}
        c.execute(f"UPDATE items SET {', '.join(k + ' = %s' for k in cols)} WHERE id = %s", [*cols.values(), i])
    return i


def _rows(sql, *args):
    from onenas import db
    with db.connect() as c:
        return c.execute(sql, args).fetchall()


# ---------------------------------------------------------------- names the AI suggests
def test_a_suggested_name_with_a_dot_in_it_isnt_cut_short(cl):
    """Some of the AI's names come without the file's ending. They were cut at their last dot, as if that's where an
    ending began: "Dr. Smith referral" was proposed as "Dr.pdf"."""
    from onenas import organize
    _folder("L")

    def to(name, file="a.pdf"):
        return organize.build_target({"name": file}, {"suggested_folder": "L", "suggested_name": name})
    for name in ("Dr. Smith referral", "2024.01 bill", "Invoice no. 123", "Statement 2024.01", "Receipt from Amazon.com", "Letter to J.Smith", "Lease 2026"):
        assert to(name) == f"L/{name}.pdf"
    # Another file's ending still makes way for the file's own, which is kept as it's written
    assert to("bill.docx") == to("bill.txt") == to("bill.jpeg") == "L/bill.pdf" and to("bill.PDF") == "L/bill.PDF"
    assert to("bill.pdf", "scan0001.JPG") == "L/bill.JPG" and to("St. Mary bill.pdf", "scan0001.jpg") == "L/St. Mary bill.jpg"
    # and what's too long for the disk is cut before the ending, wherever its dots are
    assert to("Dr. " + "x" * 300) == "L/Dr. " + "x" * 232 + ".pdf"


def test_a_scan_gets_the_name_the_ai_gave_it_though_theres_a_dot_in_it(cl, monkeypatch):
    """The same on its way from the AI to the disk. For a scan whose own name says nothing there's one look more at the
    AI's name, whether that says anything: it was asked of "Dr" and of "2024", and the name was dropped."""
    from onenas import config, db, meaning, reading, tidy
    cl = client(addons=("ai",))
    from addon_ai import ollama
    names = {"scan0001.pdf": "Dr. Smith referral", "scan0002.pdf": "2024.01 bill", "referral.pdf": "Dr. Jones referral", "scan0003.pdf": "Scan 3"}
    monkeypatch.setattr(ollama, "embed", lambda t, kind="document": [0.1] * config.EMBED_DIM)
    monkeypatch.setattr(meaning, "ready", lambda: False)
    monkeypatch.setattr(ollama, "classify", lambda item, folders: {
        "summary": "A letter.", "title": None, "doc_type": None, "correspondent": None, "amount": None, "doc_date": None, "expires": None, "category": None,
        "tags": [], "suggested_folder": "Papers", "suggested_name": names[item["name"]], "confidence": 0.95, "reason": "It's a letter"})
    _folder("Papers")
    text = "all is well with you and yours, and there is nothing more to be done about it until you hear from us again"
    ids = {name: _file(f"In/{name}", status="extracted", text_content=text) for name in names}
    with db.connect() as c:
        assert reading.process_batch(c, ["Papers"], 9) == len(names)
    waiting = {r["item_id"]: r for r in _rows("SELECT id, item_id, to_path FROM suggestions WHERE status = 'pending'")}
    assert {name: waiting[i]["to_path"] for name, i in ids.items()} == {
        "scan0001.pdf": "Papers/Dr. Smith referral.pdf", "scan0002.pdf": "Papers/2024.01 bill.pdf", "referral.pdf": "Papers/Dr. Jones referral.pdf",
        "scan0003.pdf": "Papers/scan0003.pdf"}                          # that name says no more than its own
    assert cl.post(f"/api/suggestions/{waiting[ids['scan0001.pdf']]['id']}/approve", json={}).status_code == 200
    assert _here("Papers") == ["Dr. Smith referral.pdf"]

    # And the names OneNAS makes up itself, from who wrote it and what it is
    paper = {"name": "scan0001.pdf", "doc_date": None, "correspondent": "St. Mary Hospital", "doc_type": "bill", "title": None}
    assert tidy.tidy_name(paper) == "St. Mary Hospital bill.pdf"
    assert tidy.tidy_name({**paper, "correspondent": None, "doc_type": None, "title": "Dr. Smith referral"}) == "Dr. Smith referral.pdf"
    assert tidy.tidy_name({**paper, "correspondent": None, "doc_type": None, "title": "Scan 3"}) is None


# ---------------------------------------------------------------- folders by their names
def test_photos_leaves_out_a_folder_with_a_comma_in_its_name(cl):
    """Both apps send the folders that Photos' options leave out as one text, with commas between them. A folder with a
    comma of its own was read as two that aren't there, and its photos were shown."""
    for rel in ("Photos/Smith, John/a.jpg", "Photos/Rome,Italy/b.jpg", "Photos/Smith/c.jpg", "Photos/Old/d.jpg", "Photos/Old 2/e.jpg", "Italy/f.jpg"):
        _file(rel)

    def shown(sent):
        return "".join(sorted(p["name"][0] for p in cl.get("/api/photos/nas", params={"exclude": sent}).json()["items"]))

    def chosen(*folders):                   # in Photos' options, one on each line
        assert cl.put("/api/prefs", json={"photos.exclude": list(folders)}).json()["prefs"]["photos.exclude"] == list(folders)
        return ",".join(folders)            # as the web app and the iPhone app send them
    assert shown("") == "abcdef"
    assert shown(chosen("Photos/Smith, John")) == "bcdef"
    assert shown(chosen("Photos/Old", "Photos/Smith, John", "Photos/Smith")) == "bef"
    assert shown(chosen("Photos/Rome,Italy")) == "acdef"                    # not the folder Italy, which nobody named
    assert shown(chosen("Photos/Rome,Italy", "/Photos/Old/")) == "acef"
    # Changed on another device since this page asked for its options: the list is read as it's written, with a comma and a
    # space for a part of the name
    chosen()
    assert shown("Photos/Smith, John,Photos/Old") == "bcef" and shown("Photos/Old,Photos/Smith") == "abef"


def test_photos_leaves_out_a_folder_with_a_backslash_in_its_name_and_not_another(cl):
    """A backslash is an ordinary character in a folder's name on a NAS, and one that says "take the next character as it
    is" in the pattern the database looks with."""
    for rel in ("Photos/Old\\New/a.jpg", "Photos/OldNew/b.jpg", "Photos/Old_New/c.jpg"):
        _file(rel)

    def shown(sent):
        return "".join(sorted(p["name"][0] for p in cl.get("/api/photos/nas", params={"exclude": sent}).json()["items"]))
    assert (shown("Photos/Old\\New"), shown("Photos/OldNew"), shown("Photos/Old_New")) == ("bc", "ac", "ab")


def test_only_the_inbox_itself_is_filed_without_asking_and_counted(cl, monkeypatch):
    """In the pattern a _ stands for any character, so an inbox called My_Scans had a folder My Scans in it too: with
    auto-filing on, what lay there went where the AI thought it belonged, and nobody had asked."""
    from onenas import config, db, intake, organize
    monkeypatch.setattr(config, "INBOX_FOLDER", "My_Scans")
    monkeypatch.setattr(config, "AUTO_FILE", True)
    _folder("Bills")
    ids = [_file(rel, rel.encode()) for rel in ("My_Scans/bill.pdf", "My Scans/water.pdf", "MyXScans/gas.pdf")]
    with db.connect() as c:
        for i in ids:
            it = c.execute("SELECT * FROM items WHERE id = %s", (i,)).fetchone()
            assert organize.propose(c, it, {"confidence": 0.99, "suggested_folder": "Bills", "suggested_name": "", "tags": [], "reason": "A bill"})
        assert (cl.get("/api/intake").json()["in_inbox"], intake.auto_file(c)) == (1, 1)
    assert _here("Bills") == ["bill.pdf"] and _here("My Scans") == ["water.pdf"] and _here("MyXScans") == ["gas.pdf"]


def test_an_inbox_typed_the_way_of_windows_is_the_same_inbox_everywhere(cl, monkeypatch):
    """The inbox's own work took Papers\\In for the folder In in Papers, as was meant. The apps were told Papers\\In, a
    folder that isn't there to add files to, and the daily summary found nothing in it."""
    from onenas import config, db, intake, notify
    monkeypatch.setattr(config, "INBOX_FOLDER", "Inbox")                # put back when this test is over
    assert cl.put("/api/settings", json={"inbox_folder": "Papers\\In\\"}).status_code == 200
    _file("Papers/In/letter.pdf")
    assert intake.inbox_rel() == cl.get("/api/config").json()["inbox"] == cl.get("/api/intake").json()["inbox"] == "Papers/In"
    monkeypatch.setattr(config, "NOTIFY_EVENTS", ["review"])
    with db.connect() as c:
        assert "1 file in Papers/In." in (notify.digest(c) or ("", ""))[1]


def test_home_assistant_is_told_how_many_files_are_in_the_inbox(cl, monkeypatch):
    """It was always told 0: the name was looked for with a bracket on either side."""
    from onenas import config
    monkeypatch.setattr(config, "INBOX_FOLDER", "My_Scans")
    for rel in ("My_Scans/bill.pdf", "My_Scans/New/water.pdf", "My Scans/gas.pdf"):
        _file(rel)
    address = urlparse(cl.get("/api/connections").json()["ha_url"]).path
    assert cl.get(address).json()["inbox"] == 2


def test_another_road_to_a_folder_is_told_by_all_of_its_name(cl, monkeypatch):
    """A folder in a volume that's another volume again isn't indexed twice, or at all when that one is locked. With a
    backslash in its name, that was done to the folder of that name without it."""
    from onenas import db, scanner
    road, beside = _file("Usb/a\\b/x.txt"), _file("Usb/ab/x.txt")
    with db.connect() as c:
        scanner.forget_twice(c, {"Usb/a\\b"})
        assert [r["id"] for r in c.execute("SELECT id FROM items")] == [beside]
    # one that leads to a locked volume isn't walked, and what was known by it stays
    road = _file("Usb/a\\b/x.txt")
    os.remove(_full("Usb/ab/x.txt"))
    monkeypatch.setattr(scanner, "still_shut", lambda conn, met=(): {"Usb/a\\b"})
    with db.connect() as c:
        scanner.scan(c)
        assert [r["id"] for r in c.execute("SELECT id FROM items")] == [road]


def test_a_folder_looked_at_or_left_out_is_told_by_all_of_its_name(cl, monkeypatch):
    """The same for a look at one folder, which forgets what's gone from there, and for a folder that's left out: with a
    backslash in its name, the folder of that name without it lost its files' tags."""
    from onenas import config, db, scanner
    looked, beside = _file("My\\Scans/a.txt"), _file("MyScans/b.txt")
    with db.connect() as c:
        scanner.scan(c, "My\\Scans")
        assert {r["id"] for r in c.execute("SELECT id FROM items")} == {looked, beside}
        os.remove(_full("My\\Scans/a.txt"))
        scanner.scan(c, "My\\Scans")
        assert [r["id"] for r in c.execute("SELECT id FROM items")] == [beside]
        out = _file("My\\Scans/a.txt")
        monkeypatch.setattr(config, "EXCLUDE_FOLDERS", ["My\\Scans"])
        scanner.forget_excluded(c)
        assert [r["id"] for r in c.execute("SELECT id FROM items")] == [beside] != [out]


# ---------------------------------------------------------------- characters nobody sees
UNWRITABLE = "That name has a character that can't be written. Use another one."


@pytest.mark.parametrize("ch", ["\x00", "\n", "\t", "\x1b", "\x7f"])
def test_a_name_with_a_character_nobody_sees_is_refused(cl, ch):
    """A line end or a tab in the middle of a name was kept: a name that looks like another, and that nobody can type. A
    zero byte, which no disk takes, was a server error."""
    a, was = _file("Docs/a.txt"), cl.post("/api/fs/folder", json={"path": "", "name": "Taxes\n"}).json()["path"]
    assert was == "Taxes"                       # at an end it goes, like a space
    for where, asked in (("/api/fs/folder", {"path": "", "name": f"a{ch}b"}), ("/api/fs/rename", {"item_id": a, "name": f"a{ch}b.txt"}),
                         ("/api/fs/rename", {"path": was, "name": f"a{ch}b"})):
        r = cl.post(where, json=asked)
        assert (r.status_code, r.json()["detail"]) == (400, UNWRITABLE), (where, asked)
    assert _here() == ["Docs", "Taxes"] and _here("Docs") == ["a.txt"]


def test_a_file_thats_there_under_such_a_name_can_get_a_better_one(cl):
    """Put there over the network, or kept by an earlier version."""
    i = _file("Docs/water\tbill\n2024.pdf")
    assert cl.post("/api/fs/rename", json={"item_id": i, "name": "Water bill 2024.pdf"}).json()["path"] == "Docs/Water bill 2024.pdf"
    assert _here("Docs") == ["Water bill 2024.pdf"]


def test_a_pdf_thats_there_under_such_a_name_can_be_split_and_saved_anew(cl):
    """The names of the new files are made from its own. Nobody is asked for them when it's split, and what the apps offer
    for a copy has the character in it, unseen: neither is refused for it."""
    import io
    import pikepdf
    pdf, b = pikepdf.new(), io.BytesIO()
    for _ in range(2):
        pdf.add_blank_page(page_size=(612, 792))
    pdf.save(b)
    i = _file("Docs/Water\tbill\n2024.pdf", b.getvalue())
    r = cl.post("/api/pdf/split", json={"item": i, "every": 1})
    assert r.status_code == 200, r.text
    assert [x["path"] for x in r.json()["made"]] == ["Docs/Water bill 2024 - part 1.pdf", "Docs/Water bill 2024 - part 2.pdf"]
    page = {"pages": [{"item": i, "page": 0}]}
    for asked, made in (({**page, "name": "Water\tbill\n2024 (edited)"}, "Water bill 2024 (edited).pdf"), (page, "Water bill 2024 (edited) (2).pdf")):
        r = cl.post("/api/pdf/save", json=asked)
        assert (r.status_code, r.json().get("path")) == (200, f"Docs/{made}"), r.text


def test_a_file_thats_sent_with_such_a_name_is_taken_with_a_space_there(cl):
    """Nobody typed that name for OneNAS, or sees what's wrong with it: the file isn't refused for it."""
    _folder("In")
    name = "Water\tbill\x002024.pdf"
    link = urlparse(cl.post("/api/upload-links", json={"folder": "In", "ask_name": False}).json()["url"]).path
    key = cl.post("/api/phone", json={"name": "Phone", "folder": "In"}).json()["key"]
    sent = [cl.post("/api/fs/upload", params={"path": "In", "name": name}, content=b"from Browse"),
            cl.put(f"{link}/file", params={"name": name}, content=b"by a link"),
            cl.post("/api/send", params={"name": name}, content=b"from a phone", headers={"Authorization": f"Bearer {key}"})]
    assert [r.status_code for r in sent] == [200, 200, 200], [r.text for r in sent]
    assert _here("In") == ["Water bill 2024 (2).pdf", "Water bill 2024 (3).pdf", "Water bill 2024.pdf"]


def test_a_name_the_ai_gives_has_no_character_in_it_that_nobody_sees(cl):
    from onenas import organize
    _folder("Bills")
    asked = {"name": "scan.pdf"}
    for name in ("Water\nbill 2024.pdf", "Water\tbill\x002024", "\nWater bill 2024\n"):
        assert organize.build_target(asked, {"suggested_folder": "Bills", "suggested_name": name}) == "Bills/Water bill 2024.pdf", name
    assert organize.build_target(asked, {"suggested_folder": "Bills", "suggested_name": "\n"}) == "Bills/scan.pdf"


def test_a_folder_thats_to_be_made_has_no_character_in_it_that_nobody_sees(cl):
    """The one an AI suggests, a rule files into or a scan is to go to may not be there yet, and is made by that name. With
    a line end or a tab in it, it looked like any other, and nobody could type it."""
    from onenas import db, organize
    _folder("Bills/a\tb")
    to = lambda folder: organize.build_target({"name": "scan.pdf"}, {"suggested_folder": folder, "suggested_name": ""})
    assert to("Bills/Duke\tEnergy\n2024") == "Bills/Duke Energy 2024/scan.pdf"
    assert to("Bills/Duke\x00Energy") is None      # no disk takes that, and it isn't a name
    # one that's there under such a name is that one, and so is one that was saved before, whose drive may be away
    assert (to("Bills/a\tb"), to("Bills/a\tb/c\td")) == ("Bills/a\tb/scan.pdf", "Bills/a\tb/c d/scan.pdf")
    assert (organize.picked("Away/a\tb", ["Away/a\tb"]), organize.picked("Away/a\tb\n")) == ("Away/a\tb", "Away/a b")
    assert cl.post("/api/rules", json={"name": "Duke", "pattern": "duke", "target_folder": "Bills/Duke\tEnergy"}).json()["target_folder"] == "Bills/Duke Energy"
    i = _file("In/scan.pdf")
    with db.connect() as c:
        sid = organize.propose(c, c.execute("SELECT * FROM items WHERE id = %s", (i,)).fetchone(),
                               {"suggested_folder": "Bills/Duke\nEnergy", "suggested_name": "March", "confidence": 1.0, "reason": "a bill"})
    r = cl.post(f"/api/suggestions/{sid}/approve", json={})
    assert r.status_code == 200, r.text
    assert _here("Bills") == ["Duke Energy", "a\tb"] and _here("Bills/Duke Energy") == ["March.pdf"]


def test_a_zero_byte_is_refused_in_words_wherever_its_sent(cl):
    """No text in the database can hold one. A name or a search with one in it was "Internal Server Error", nearly
    wherever it was sent; nothing was kept of it."""
    i, n = _file("Docs/a.txt"), "a\x00b"
    for how, where, sent in (("GET", "/api/browse", {"params": {"path": n}}),
                             ("GET", "/api/photos/nas", {"params": {"exclude": n}}),
                             ("GET", "/api/activity", {"params": {"q": n}}),
                             ("POST", "/api/saved", {"json": {"name": n, "params": {"q": "tax"}}}),
                             ("POST", "/api/saved", {"json": {"name": "Taxes", "params": {"q": n}}}),
                             ("POST", "/api/albums", {"json": {"name": n}}),
                             ("POST", "/api/albums", {"json": {"name": "Rome", "smart": {"q": n}}}),
                             ("PATCH", f"/api/items/{i}", {"json": {"tags": [n]}}),
                             ("PUT", "/api/prefs", {"json": {"me.name": n}}),
                             ("PUT", "/api/settings", {"json": {"about": n}}),
                             ("POST", "/api/fs/folder", {"json": {"path": n, "name": "New"}}),
                             ("POST", "/api/fs/upload", {"params": {"path": n, "name": "b.txt"}, "content": b"b"}),
                             ("POST", "/api/fs/move", {"json": {"item_ids": [i], "to": n}}),
                             ("POST", "/api/fs/rename", {"json": {"path": n, "name": "New"}}),
                             ("POST", "/api/upload-links", {"json": {"folder": n}})):
        r = cl.request(how, where, **sent)
        assert r.status_code == 400 and isinstance(r.json()["detail"], str), (how, where, sent, r.text)
    assert (cl.get("/api/saved").json(), cl.get("/api/albums").json(), _here("Docs")) == ([], [], ["a.txt"])
    assert _rows("SELECT tags FROM items") == [{"tags": []}] and cl.get("/api/prefs").json()["prefs"]["me.name"] == ""


def test_any_other_fault_the_database_finds_is_still_a_server_error(cl, monkeypatch):
    import psycopg
    from onenas.routes import search

    def refused(*a, **k):
        raise psycopg.errors.InvalidTextRepresentation('invalid input syntax for type integer: "NUL (0x00)"')
    monkeypatch.setattr(search, "conn", refused)
    with pytest.raises(psycopg.errors.InvalidTextRepresentation):
        cl.get("/api/saved")


# ---------------------------------------------------------------- what Browse is told when there was nothing to do
def test_a_move_that_moved_nothing_has_nothing_looked_through_again(cl):
    """Each move asked for a look through the whole NAS, also when the file was in that folder already or wasn't let go:
    minutes of work for the disks of a large one."""
    from onenas import db
    i = _file("Docs/a.txt")
    _folder("Docs/Sub")
    _folder("Else")

    def move(**what):
        with db.connect() as c:
            db.set_state(c, "scan_requested", "0")
        moved = cl.post("/api/fs/move", json=what).json()["moved"]
        return moved, _rows("SELECT value FROM state WHERE key = 'scan_requested'")[0]["value"]
    assert move(item_ids=[i], folders=["Docs/Sub"], to="Docs") == (0, "0")              # it's all there
    assert move(item_ids=[987654], folders=["Nope"], to="Else") == (0, "0")
    assert move(folders=["Docs"], to="Docs/Sub") == (0, "0")                            # refused: into itself
    assert move(item_ids=[i], to="Else") == (1, "1") and move(folders=["Docs/Sub"], to="Else") == (1, "1")


def test_what_a_move_finds_gone_is_looked_for_though_nothing_was_moved(cl):
    """Renamed over the network since the last look through the NAS: it's said not to be there any more, and Browse would go
    on showing it until the next one, up to an hour later. One that has another name in OneNAS too is no reason to look."""
    from onenas import db
    a, b, c = _file("Docs/a.txt"), _file("Docs/b.txt"), _file("Docs/Sub/c.txt")
    _file("Docs/Old/d.txt")
    _folder("Else")
    assert cl.post("/api/fs/rename", json={"path": "Docs/Old", "name": "New"}).status_code == 200
    os.rename(_full("Docs/a.txt"), _full("Docs/z.txt"))
    os.rename(_full("Docs/Sub"), _full("Docs/Sub 2"))
    for asked, look in (({"item_ids": [a]}, "1"), ({"item_ids": [c]}, "1"), ({"folders": ["Docs/Sub"]}, "1"),
                        ({"item_ids": [b], "folders": ["Docs/Old"]}, "0")):
        with db.connect() as conn:
            db.set_state(conn, "scan_requested", "0")
        assert cl.post("/api/fs/move", json={"to": "Docs" if b in asked.get("item_ids", ()) else "Else", **asked}).json()["moved"] == 0
        assert _rows("SELECT value FROM state WHERE key = 'scan_requested'") == [{"value": look}], asked


def test_a_folder_that_isnt_there_any_more_is_said_to_be_gone(cl, monkeypatch):
    """Renamed, or put in the Trash, a moment ago on another device. The answer was the same as for a folder that's in its
    place already, and that's what the page said it was."""
    from onenas import organize
    i = _file("Docs/a.txt")
    _folder("Docs/Sub")
    _folder("Else")

    def move(to, *ids, folders=()):
        return cl.post("/api/fs/move", json={"item_ids": ids, "folders": folders, "to": to}).json()
    assert move("Else", folders=["Docs/Nope"]) == {"moved": 0, "missing": 1, "errors": []}
    assert cl.post("/api/fs/trash", json={"folders": ["Docs/Nope"]}).json() == {"trashed": 0, "missing": 1, "errors": []}
    # not what's in that folder already, nor the top of the NAS, which nobody moves
    assert move("Docs", i, folders=["Docs/Sub"]) == move("Else", folders=["", "/"]) == {"moved": 0, "errors": []}
    # nor one that went while this waited for its turn
    with monkeypatch.context() as m:
        def went(*a, **k):
            raise organize.Gone("source no longer exists: Docs/Sub")
        m.setattr(organize, "move", went)
        assert move("Else", folders=["Docs/Sub"]) == {"moved": 0, "missing": 1, "errors": []}
        assert cl.post("/api/fs/trash", json={"folders": ["Docs/Sub"]}).json() == {"trashed": 0, "missing": 1, "errors": []}
    # some of what was asked for, files too
    assert move("Else", i, 987654, folders=["Docs/Nope", "Docs/Sub"]) == {"moved": 2, "missing": 2, "errors": []}
    assert cl.post("/api/fs/trash", json={"item_ids": [i, 987654]}).json() == {"trashed": 1, "missing": 1, "errors": []}


def test_a_name_left_as_it_is_asks_for_nothing():
    """What's typed is sent without the spaces at its ends, and "Old " was then taken for another name: pressing OK without
    changing anything renamed the folder, or was refused when an "Old" was there too."""
    with open(os.path.join(os.path.dirname(__file__), "..", "app", "web", "src", "browse.ts"), encoding="utf-8") as f:
        js = f.read()
    for action, following in (("fsRenameItem", "fsRenameFolder"), ("fsRenameFolder", "fsMoveFolder")):
        asks = js[js.index(f"\n  {action}:"):js.index(f"\n  {following}:")]
        assert ", old); if (!n || n === old || n.trim() === old) return;" in asks, action
        assert "name: n.trim()" in asks, action


# ---------------------------------------------------------------- "Undo all" pressed twice
def _renamed(cl, *names):
    """Files renamed in one go. The batch's id."""
    r = cl.post("/api/rename/apply", json={"ids": [_file(f"Rn/{n}.txt", n.encode()) for n in names], "pattern": "new {name}"}).json()
    assert r["done"] == len(names) and _here("Rn") == [f"new {n}.txt" for n in names]
    return r["batch"]


def _twice(monkeypatch, press, each=0.3):
    """What two presses are answered, when the second comes while the first is at its first file and takes `each` seconds over
    every one: [the first, the second]."""
    from onenas import organize
    undo, said, first = organize.undo, {}, []
    second = threading.Thread(target=lambda: said.update(second=press()), daemon=True)

    def slow(c, move):
        if not first:
            first.append(threading.get_ident())
            second.start()
        if threading.get_ident() == first[0]:
            second.join(each)
        return undo(c, move)
    with monkeypatch.context() as m:
        m.setattr(organize, "undo", slow)
        said["first"] = press()
        second.join(20)
    return [said["first"], said["second"]]


def test_undo_all_pressed_twice_at_once_puts_them_back_for_both(cl, monkeypatch):
    """On two devices, or again because the answer was slow: one of the two was told that its files were skipped, "move not
    found or already undone", as if they couldn't be put back."""
    batch = _renamed(cl, "a", "b", "c")
    assert _twice(monkeypatch, lambda: cl.post(f"/api/moves/batch/{batch}/undo").json()) == [{"done": 3, "skipped": []}] * 2
    assert _here("Rn") == ["a.txt", "b.txt", "c.txt"]
    # they went back once, and that's what the activity log says
    assert [x["detail"] for x in _rows("SELECT detail FROM activity WHERE detail LIKE 'Undid%%'")] == ["Undid a bulk rename or move (3 files)"]


def test_a_change_made_by_asking_undone_twice_at_once_is_undone_for_both(cl, monkeypatch):
    for n in ("a", "b", "c"):
        _file(f"In/duke {n}.txt", n.encode())
    _folder("Duke")
    ids = [x["id"] for x in _rows("SELECT id FROM items ORDER BY id")]
    r = cl.post("/api/ask/apply", json={"text": "move all duke into Duke", "ids": ids}).json()
    assert r["done"] == 3 and len(_here("Duke")) == 3, r
    assert _twice(monkeypatch, lambda: cl.post(f"/api/ask/actions/{r['action_id']}/undo").json()) == [{"undone": 3, "skipped": []}] * 2
    assert len(_here("In")) == 3 and _here("Duke") == [] and _rows("SELECT 1 FROM ask_actions WHERE undone_at IS NULL") == []
    assert [x["detail"] for x in _rows("SELECT detail FROM activity WHERE detail LIKE 'Undid%%'")] == ["Undid an Ask change (3 files)"]


def _decided(cl):
    """Five suggestions that were decided in Review, oldest first: the first one rejected, the others' files are in Bills."""
    _folder("Bills")
    ids = [_rows("INSERT INTO suggestions (item_id, from_path, to_path, confidence, reason) VALUES (%s, %s, %s, 0.9, 'A bill') RETURNING id",
                 _file(f"In/{n}.pdf", n.encode()), f"In/{n}.pdf", f"Bills/{n}.pdf")[0]["id"] for n in ("a", "b", "c", "d", "e")]
    for i in ids:
        assert cl.post(f"/api/suggestions/{i}/{'reject' if i == ids[0] else 'approve'}", json={}).status_code == 200
    return ids


def test_decisions_in_review_undone_twice_at_once_are_undone_for_both(cl, monkeypatch):
    """Review's History has an "Undo all" of its own. The second was told "3 skipped (nothing to undo: this suggestion is
    already waiting in Review)"."""
    ids = _decided(cl)
    os.remove(_full("Bills/b.pdf"))                 # one that can't be put back is skipped for both
    said = _twice(monkeypatch, lambda: cl.post("/api/suggestions/undo", json={"filter": {}}).json())
    assert [(r["done"], r["moved_back"], r["skipped"], [w["id"] for w in r["why"]]) for r in said] == [(4, 3, 1, ids[1:2])] * 2, said
    assert _here("In") == ["a.pdf", "c.pdf", "d.pdf", "e.pdf"] and _here("Bills") == []
    assert _rows("SELECT id FROM suggestions WHERE status <> 'pending'") == [{"id": ids[1]}]
    assert [x["detail"] for x in _rows("SELECT detail FROM activity WHERE detail LIKE 'Undid%%'")] == ["Undid 4 Review decisions"]


def test_a_file_thats_on_its_way_back_isnt_in_the_way_of_the_second_undo(cl, monkeypatch):
    """The file is back a moment before that's written down, and the second said of it "something already exists at the
    original location". And what both undid at the same moment was in the activity log twice."""
    _decided(cl)
    rename = os.rename
    monkeypatch.setattr(os, "rename", lambda src, dst: (rename(src, dst), time.sleep(0.2))[0])
    said = _twice(monkeypatch, lambda: cl.post("/api/suggestions/undo", json={"filter": {}}).json(), each=0)
    assert [(r["done"], r["moved_back"], r["skipped"]) for r in said] == [(5, 4, 0)] * 2, said
    assert len(_here("In")) == 5 and _here("Bills") == []
    lines = [x["detail"] for x in _rows("SELECT detail FROM activity WHERE detail LIKE 'Undid%%'")]
    assert sum(int(x.split()[1]) for x in lines) == 5, lines


def test_nobody_waits_for_hours_for_somebody_elses_undo(cl, monkeypatch):
    """Files that go back to another drive are copied, which can take that long. What's back by then counts all the same."""
    from onenas import organize
    batch = _renamed(cl, "a", "b", "c")
    monkeypatch.setattr(organize, "TURN", 1)
    first, second = _twice(monkeypatch, lambda: cl.post(f"/api/moves/batch/{batch}/undo").json(), each=0.7)
    assert first == {"done": 3, "skipped": []} and _here("Rn") == ["a.txt", "b.txt", "c.txt"]
    assert second["done"] == 1 and [x["reason"] for x in second["skipped"]] == [organize.BUSY] * 2


# ---------------------------------------------------------------- a new folder in one that has gone
def test_a_new_folder_doesnt_bring_back_the_one_that_was_renamed_meanwhile(cl):
    """Browse is open on a folder, which gets another name on another device, and then New folder is pressed: the folder was
    there again under its old name, with nothing in it but the new one, beside the one with all the files."""
    from onenas import files
    _file("Trips/Rome/a.txt")
    for was, now in (("Trips/Rome", "Italy"), ("Trips", "Travels")):                     # inside another one, and at the top
        assert cl.post("/api/fs/rename", json={"path": was, "name": now}).status_code == 200
    for gone in ("Trips", "Travels/Rome"):
        r = cl.post("/api/fs/folder", json={"path": gone, "name": "New", "there": True})
        assert (r.status_code, r.json().get("detail")) == files.AWAY, r.text
    assert _here() == ["Travels"] and _here("Travels") == ["Italy"]
    for path, made in (("Travels/Italy", "Travels/Italy/New"), ("", "New"), ("/", "Newer")):
        r = cl.post("/api/fs/folder", json={"path": path, "name": posixpath.basename(made), "there": True})
        assert (r.status_code, r.json()) == (200, {"path": made}) and os.path.isdir(_full(made))
    # Who doesn't ask for that still has the ones above it made: a phone's backup goes on when its folder's gone
    assert cl.post("/api/fs/folder", json={"path": "Photos/iPhone", "name": "2026"}).json() == {"path": "Photos/iPhone/2026"}


def test_browse_makes_a_new_folder_only_in_one_that_is_there():
    with open(os.path.join(os.path.dirname(__file__), "..", "app", "web", "src", "browse.ts"), encoding="utf-8") as f:
        js = f.read()
    assert '{ path: S.browsePath || "", name: n.trim(), there: true }' in js[js.index("\n  fsNewFolder:"):js.index("\n  fsUpload:")]
