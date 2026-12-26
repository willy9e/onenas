"""The tag and category a file gets for the kind of file it is (filetypes.py), and what Review says a group would do."""
import os
import re

from conftest import client, reset_db

D = "/tmp/nas2/Kinds"


def _fresh():
    from onenas import db
    reset_db()
    db.init()


def _read(*names, text=b"\x00\x01 nothing to read"):
    """Index and read these, by the rules (none has anything in it for an AI)."""
    from onenas import db, extract, reading, scanner
    os.makedirs(D, exist_ok=True)
    with db.connect() as c:
        for name in names:
            with open(f"{D}/{name}", "wb") as f:
                f.write(text)
            scanner.index_one(c, f"Kinds/{name}")
        c.commit()
        while extract.process_batch(c):
            pass
        while reading.process_plain(c, []):
            pass
        c.commit()
        return {r["name"]: r for r in c.execute("SELECT name, category, tags, status, error FROM items WHERE path LIKE 'Kinds/%'")}


def test_the_list_holds_together():
    from onenas import config, filetypes as f
    ends = [e for _, _, x in f.TYPES for e in x.split()]
    assert len(ends) == len(set(ends)) == len(f._EXT) > 1000, sorted({e for e in ends if ends.count(e) > 1})
    names = [n for _, _, x in f.NAMES for n in x.split()]
    assert len(names) == len(set(names))
    assert all(e == e.lower() and "." not in e for e in ends)
    lists = [*f.TYPES, *f.NAMES, *f.SHAPES]
    assert {cat for _, cat, _ in lists} <= set(config.CATEGORIES) and all(len(t) <= 40 and t == t.lower() and "," not in t for t, _, _ in lists)
    # pictures, videos, music, PDFs and office documents have File type, and none of these tags
    everyday = config.IMAGE_EXT | config.MEDIA_EXT | {".pdf", ".docx", ".xlsx", ".pptx", ".txt", ".md", ".csv", ".eml"}
    assert not everyday & set(f._EXT)


def test_what_a_name_says():
    from onenas import filetypes
    want = {"Windows11.ISO": "iso", "a.dmg": "disk image", "setup.exe": "installer", "feed.xml": "xml", "x.tmp": "temporary", "movie.mkv.part": "temporary", "~$Budget.xlsx": "temporary",
            "Dockerfile": "code", "main.py": "code", ".gitignore": "settings", "id_ed25519": "password or key", "Thumbs.db": "app data", "photos.db": "database", "a.r07": "archive",
            "big.7z.001": "archive", "a.part2.rar": "archive", "system.log.3": "log", "libx.so.1.2": "program file", "old.bak": "backup", "Inter.woff2": "font", "house.dwg": "cad",
            "Some/folder.iso/plain.pdf": None, "holiday.jpg": None, "letter.docx": None, "README": None, "what.isthis": None}
    got = {n: (t.tag if (t := filetypes.look(n)) else None) for n in want}
    assert got == want


def test_files_are_tagged_when_theyre_read():
    _fresh()
    got = _read("Windows11.iso", "DEBIAN.ISO", "left.tmp", "Inter.ttf", "what.isthis")
    assert {n: (r["category"], r["tags"], r["status"]) for n, r in got.items()} == {
        "Windows11.iso": ("Software & Installers", ["iso"], "done"), "DEBIAN.ISO": ("Software & Installers", ["iso"], "done"),
        "left.tmp": ("Other", ["temporary"], "done"), "Inter.ttf": ("Software & Installers", ["font"], "done"), "what.isthis": (None, [], "done")}, got
    c = client()
    assert c.get("/api/search", params={"tag": "iso"}).json()["total"] == 2
    assert c.get("/api/search", params={"category": "__none__", "folder": "Kinds"}).json()["total"] == 1


def test_your_own_rule_goes_before_it():
    from onenas import db, rules
    _fresh()
    with db.connect() as c:
        c.execute("INSERT INTO rules (name, field, match_type, pattern, set_category, add_tags) VALUES ('mine', 'any', 'ext', 'iso', 'Archives', '{windows}')")
        c.commit()
    rules.invalidate()                                  # they're kept for half a minute
    try:
        r = _read("Windows11.iso")["Windows11.iso"]
    finally:
        rules.invalidate()
    assert r["category"] == "Archives" and set(r["tags"]) == {"iso", "windows"}


def test_what_is_in_a_file_goes_before_its_name(monkeypatch):
    from onenas import config, filetypes
    assert filetypes.fill("a.xml", {"tags": ["taxes"], "category": "Taxes & Finance"}) == {"tags": ["taxes", "xml"], "category": "Taxes & Finance"}
    assert filetypes.fill("a.xml", {"tags": ["xml"], "category": "Other"}) == {"tags": ["xml"], "category": "Projects & Code"}
    full = filetypes.fill("a.xml", {"tags": [str(i) for i in range(12)], "category": None})
    assert len(full["tags"]) == 12 and full["tags"][-1] == "xml"
    monkeypatch.setattr(config, "CATEGORIES", ["Home"])                  # not one of yours: the tag alone
    assert filetypes.fill("a.iso", {"tags": [], "category": None}) == {"tags": ["iso"], "category": None}


def test_the_files_from_before_are_tagged_once_and_yours_are_left(monkeypatch):
    from onenas import db, filetypes
    _fresh()
    with db.connect() as c:
        c.execute("DELETE FROM state WHERE key = 'filetypes_seen'")
        for name, cat, tags, locked in (("a.iso", None, [], False), ("b.iso", "Work", ["old", "iso"], False), ("c.iso", None, [], True),
                                        ("d.tmp", "Home", [], False), ("e.pdf", None, [], False)):
            c.execute("INSERT INTO items (path, name, ext, status, category, tags, locked) VALUES (%s, %s, %s, 'done', %s, %s, %s)",
                      (f"Kinds/{name}", name, name[1:], cat, tags, locked))
        assert filetypes.tag_older(c, size=2) == 2                       # in pieces
        now = {r["name"]: (r["category"], sorted(r["tags"])) for r in c.execute("SELECT name, category, tags FROM items")}
        assert now == {"a.iso": ("Software & Installers", ["iso"]), "b.iso": ("Work", ["iso", "old"]), "c.iso": (None, []),
                       "d.tmp": ("Home", ["temporary"]), "e.pdf": (None, [])}
        c.execute("UPDATE items SET tags = '{}' WHERE name = 'a.iso'")
        assert filetypes.tag_older(c) == 0                               # not again at each start
        monkeypatch.setattr(filetypes, "TYPES", [*filetypes.TYPES, ("new", "Other", "zzz")])
        assert filetypes.tag_older(c) == 1                               # but when the list has changed
        c.commit()


def test_a_group_says_how_many_it_would_only_rename():
    from onenas import db
    _fresh()
    with db.connect() as c:
        for i, (a, b) in enumerate((("In/x.pdf", "Home/x.pdf"), ("Home/scan1.pdf", "Home/Lease.pdf"), ("Home/scan2.pdf", "Home/Bill.pdf"))):
            item = c.execute("INSERT INTO items (path, name, ext, status) VALUES (%s, %s, '.pdf', 'done') RETURNING id", (a, os.path.basename(a))).fetchone()["id"]
            c.execute("INSERT INTO suggestions (item_id, from_path, to_path, reason, confidence) VALUES (%s, %s, %s, 'r', 0.9)", (item, a, b))
        # a whole folder that Review would file (films.py) is none of the files that only get another name
        c.execute("INSERT INTO suggestions (item_id, from_path, to_path, reason, confidence, folder, found) VALUES (%s, 'Home/Film', 'Home/Film (2020)', 'r', 0.9, true, 'movie')", (item,))
        c.commit()
    g = client().get("/api/suggestions/groups").json()["groups"]
    assert [(x["key"], x["n"], x["folders"], x["renames"]) for x in g] == [("Home", 4, 1, 2)]


def test_an_opened_group_shows_its_files_under_it():
    js = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app/web/src/review.ts")).read()
    assert "rvGroupHTML(x) + (x.key === S.rv.key ? rvPeekHTML(x, rows)" in js
    # the opened row is one more in the table, so a group's own row is found by its class
    assert re.search(r'\$\$\("\.rvgroups tr\.rvg"\)\[i\]', js)
