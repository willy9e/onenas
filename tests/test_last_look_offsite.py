"""The last look at 0.27.0 before its release: what protects the NAS and what reaches outside. The off-site copy, backups, the
settings file, updates, checks and alerts, and what phones, mail and upload links send in. Nothing here reaches a network."""
import json
import os
import re

import test_fixes_x2 as x2
from conftest import ROOT, TEST_PASSWORD
from test_fixes_x15 import NAS, _choose, _file, _night, cl, there  # noqa: F401
from test_fixes_x2 import cl as nas  # noqa: F401


# ---------------------------------------------------------------- your files off-site
def test_a_chosen_folder_that_comes_up_empty_keeps_its_copy(cl, there):  # noqa: F811
    """A shared folder that's encrypted and not unlocked, or another disk in the main folder that isn't there, is an empty folder to
    OneNAS. The night's copy took all of it for deleted, and thirty days later it was gone there: of a vault that's opened twice a year,
    say, with a check mark on the page every night."""
    for i in range(12):
        _file(f"X15/Vault/{i:02}.pdf", f"paper {i}")
    _file("X15/Docs/gone.txt")
    _choose(cl, "X15/Vault", "X15/Docs")
    assert _night(cl)[0] and len(there.has("files:current/X15/Vault")) == 12
    os.rename(f"{NAS}/X15/Vault", f"{NAS}/X15/not unlocked")
    os.makedirs(f"{NAS}/X15/Vault/@eaDir/x")                            # what a NAS and a Mac leave in such a folder isn't anything of yours
    _file("X15/Vault/@eaDir/x/thumb.jpg")
    _file("X15/Vault/.DS_Store")
    os.unlink(f"{NAS}/X15/Docs/gone.txt")
    _file("X15/Docs/new.txt")
    went, page = _night(cl)
    assert went and page["status"]["state"] == "done" and len([p for p in there.has("files:current/X15/Vault") if p.endswith(".pdf")]) == 12
    assert "There's nothing in X15/Vault right now, so its copy stays as it is" in page["status"]["message"]
    assert there.has("files:current/X15/Docs") == ["a.txt", "new.txt"]  # the others go on as ever
    assert [p.partition("/")[2] for p in there.has("files:versions")] == ["X15/Docs/gone.txt"]
    # it's unlocked again, and its copy follows it as before
    os.rename(f"{NAS}/X15/Vault", f"{NAS}/X15/what was there meanwhile")
    os.rename(f"{NAS}/X15/not unlocked", f"{NAS}/X15/Vault")
    os.unlink(f"{NAS}/X15/Vault/03.pdf")
    went, page = _night(cl)
    assert went and there.has("files:current/X15/Vault") == [f"{i:02}.pdf" for i in range(12) if i != 3] and "nothing in" not in page["status"]["message"]


# ---------------------------------------------------------------- the file to send along with a problem
def test_diagnostics_names_nothing_in_a_private_or_a_locked_folder(cl):  # noqa: F811
    """It's made to be sent to somebody else. It listed the folders in an account's private one, four levels deep, and named the files in it that
    couldn't be read; and the last warnings name files from before their folder was locked."""
    from onenas import db
    assert cl.post("/api/accounts", json={"name": "Vera", "role": "viewer", "password": "a long made-up one"}).status_code == 200
    assert cl.put("/api/settings", json={"exclude_folders": ["Downloads", "Users/Vera/Health/Old", "Vault/will.odt files"]}).status_code == 200
    with db.connect() as c:
        def add(path, status="done", error=None):
            c.execute("INSERT INTO items (path, name, ext, size, status, error) VALUES (%s, %s, %s, 1, %s, %s)",
                      (path, os.path.basename(path), os.path.splitext(path)[1], status, error))
        add("Users/Vera/Health/Therapy/notes.xyzz")
        add("Users/Vera/Letters/Lawyer/first.xyzz")
        add("Users/Vera/Divorce/house.jpg", "extracted")
        add("X15/Docs/Deep/odd.xyzz")
        for path in ("Users/Vera/Health/Blood test.pdf", "X15/Docs/big one.pdf"):
            add(path, "error", f"couldn't open /data/{path}")
        db.set_state(c, "locked_folders", json.dumps(["Vault"]))
        db.set_state(c, "safety_hold", json.dumps({"by": "changes", "at": "2026-12-26T01:00:00+00:00", "text": "12 files got odd names in the last hour (like Vault/will.odt). Check that computer."}))
        for said in ("couldn't read Users/Vera/Health/Blood test.pdf: it's cut off", "couldn't read Vault/the will.odt: took too long", "couldn't read X15/Docs/big one.pdf: took too long"):
            c.execute("INSERT INTO log_lines (proc, level, name, text) VALUES ('worker', 'WARNING', 'onenas.extract', %s)", (said,))
    t = cl.get("/api/diagnostics").text
    assert "couldn't be read: " not in t                                # each part is in it
    assert not [w for w in ("Vera", "Health", "Therapy", "Lawyer", "Divorce", "Blood", "test.pdf", "will.odt") if w in t]
    assert "files of no known kind, by folder: Users/*** 2, X15/Docs/Deep 1" in t and "biggest folders, two levels down: Users/*** 4, X15/Docs 2" in t
    assert "exclude_folders: ['Downloads', 'Users/***', 'Vault/***']" in t and "(like Vault/***" in t and "couldn't read Users/***" in t and "couldn't read Vault/***" in t       # where it was still helps
    assert "couldn't read X15/Docs/big one.pdf: took too long" in t and "e.g. X15/Docs/big one.pdf" in t       # and what isn't private is named as ever


# ---------------------------------------------------------------- the settings file
def test_a_settings_file_brings_the_folder_for_private_ones_to_another_nas(nas):  # noqa: F811
    """The files were copied there first, and it has accounts already, with nothing in their folders yet: what's private in the file's
    folder is private from then on. But nobody got one in there, and a link of Bob's to the folder around it showed everybody's
    private files, until OneNAS started again; typed into Settings, both are seen to at once."""
    from onenas import config
    x2._account(nas, "Ann"), x2._account(nas, "Bob")
    diary, ann, bob = x2._file("Family/Private/Ann/diary.txt"), x2._signin("Ann"), x2._signin("Bob")
    share = x2._links(bob, "Family")[0]
    text = json.dumps({"format": "onenas-settings", "version": 1, "settings": {"homes_folder": "Family/Private"}})
    assert nas.post("/api/config-backup/restore", json={"file": text, "password": TEST_PASSWORD}).status_code == 200 and config.HOMES_FOLDER == "Family/Private"
    assert bob.get(f"/api/items/{diary}").status_code == 404 and x2._finds(ann) == ["Family/Private/Ann/diary.txt"]
    assert x2._anyone().get(share).status_code == 404 and os.path.isdir(x2._full("Family/Private/Bob"))


# ---------------------------------------------------------------- where a sentence sends you
def test_sentences_name_the_parts_of_settings_as_they_are_called():
    """With the new menus Settings has other parts. The box to share something with a link sent people to People & sharing, which is
    Accounts and Sharing by now; and the pages about drives told of "Disk" alerts, where the box in Alerts said something else."""
    src = lambda name: open(os.path.join(ROOT, name), encoding="utf-8").read()
    web = [f"app/web/src/{n}" for n in sorted(os.listdir(os.path.join(ROOT, "app/web/src"))) if n.endswith(".ts")]
    page = src("app/web/src/settings.ts")
    parts = re.findall(r'\["\w+", "([^"]+)", \[', page[page.index("export const SET_GROUPS"):page.index("const OLD_GROUPS")])
    assert len(parts) == 11 and {"Accounts", "Sharing"} <= set(parts)
    others = ("API Keys", "Calendar", "General", "Developer settings")          # Immich's, an iPhone's, a Mac's and GitHub's own
    for name in ("README.md", ".env.example", *web):
        said = " ".join(line for line in src(name).split("\n") if not line.lstrip().startswith(("//", "/*", "*")))
        for place in re.findall(r"Settings →\s+([^→.,;:()\"'`<]+)", said.replace("&rarr;", "→").replace("&amp;", "&").replace("*", "")):
            assert place.startswith((*parts, *others)), (name, place)
    box = re.search(r'\["disk", "([^":]+)', src("app/web/src/connections.ts"))[1]
    for name in ("status.ts", "storage.ts"):
        assert f"alerts for “{box}” are on" in src(f"app/web/src/{name}")
