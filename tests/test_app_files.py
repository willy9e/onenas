"""Programs' own files stay out of the index (appfiles.py), and people's never do."""
import json
import os
import shutil

import pytest

from conftest import client, reset_db

NAS = "/tmp/nas_appfiles"


@pytest.fixture()
def nas(monkeypatch):
    from onenas import config, db
    shutil.rmtree(NAS, ignore_errors=True)
    os.makedirs(NAS)
    monkeypatch.setattr(config, "DATA_ROOT", NAS)
    monkeypatch.setattr(config, "APP_FILES", True)
    monkeypatch.setattr(config, "APP_FILES_KEEP", [])
    monkeypatch.setattr(config, "EXCLUDE_FOLDERS", [])
    reset_db()
    client()
    with db.connect() as c:
        yield c
    shutil.rmtree(NAS, ignore_errors=True)


def put(*paths):
    for p in paths:
        full = os.path.join(NAS, p)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write("x")


def indexed(c, sub=None):
    from onenas import scanner
    scanner.scan(c, sub)
    return {r["path"] for r in c.execute("SELECT path FROM items").fetchall()}


MAC = "4TB/Old Mac/me"
YOURS = {f"{MAC}/Desktop/Trip/a.jpg", f"{MAC}/Downloads/2025 taxes.pdf", f"{MAC}/Documents/notes.txt", f"{MAC}/Documents/readings.dat",
         f"{MAC}/Library/Mobile Documents/com~apple~CloudDocs/Lease.pdf", "Library/Dune.epub", "Library/History/Rome.pdf", "Caches/geocache.gpx"}
APPS = {f"{MAC}/Library/Application Support/Code/state.json", f"{MAC}/Library/Caches/x/pic.png", f"{MAC}/Library/Preferences/com.a.plist", f"{MAC}/Library/loose.db",
        f"{MAC}/.npm/_cacache/index", f"{MAC}/.zsh_history", f"{MAC}/anaconda3/conda-meta/history", f"{MAC}/anaconda3/bin/python", f"{MAC}/code/env/pyvenv.cfg",
        f"{MAC}/code/env/lib/a.py", "PC/Windows/System32/a.dll", "PC/Program Files/App/logo.png", "PC/Users/me/AppData/Local/x.log", "PC/Users/me/AppData/Roaming/y.json",
        "Phone/00008030/Manifest.db", "Phone/00008030/Info.plist", "Phone/00008030/ab/ab12", "Backups/db-2026-12-25.dump.age.part", "Backups/3f786850e387550fdab836ed7e6dc881de23001b"}


def test_a_laptops_backup_keeps_your_files_and_not_its_programs(nas):
    put(*YOURS, *APPS, "PC/Users/me/Documents/cv.docx")
    assert indexed(nas) == YOURS | {"PC/Users/me/Documents/cv.docx"}
    assert all(os.path.exists(os.path.join(NAS, p)) for p in APPS)             # nothing on the disk changes
    from onenas import db
    left = json.loads(db.get_state(nas, "app_files"))
    why = {f["path"]: f["why"] for f in left["folders"]}
    assert why[f"{MAC}/Library"] == "Mac settings and caches" and why[f"{MAC}/anaconda3"] == "Python and its packages"
    assert "Library" not in why and left["count"] == len(why) and left["files"] == 3


def test_an_app_on_the_nas_keeps_the_photos_in_it(nas):
    put("apps/immich/docker-compose.yml", "apps/immich/library/2024/a.heic", "apps/immich/library/2024/b.mov", "apps/immich/pg/base/1/1259", "apps/immich/config.json",
        "apps/immich/scans/deep/bill.pdf")
    assert indexed(nas) == {"apps/immich/library/2024/a.heic", "apps/immich/library/2024/b.mov", "apps/immich/scans/deep/bill.pdf"}
    # a compose file among your own folders, or in code of yours, doesn't make those an app's
    put("docker-compose.yml", "notes.dat", "me/compose.yaml", "me/Documents/x.dat", "me/y.dat", "work/site/compose.yaml", "work/site/.git/HEAD", "work/site/main.dat")
    assert {"notes.dat", "me/Documents/x.dat", "me/y.dat", "work/site/main.dat"} <= indexed(nas)


def test_leaving_them_out_later_is_not_a_deletion(nas, monkeypatch):
    from onenas import changes, config
    monkeypatch.setattr(config, "APP_FILES", False)
    monkeypatch.setattr(config, "MASS_CHANGE", 5)
    put(*YOURS, *APPS)
    assert indexed(nas) == YOURS | APPS                                          # turned off: everything, as before
    mine, album = f"{MAC}/Library/Preferences/com.a.plist", f"{MAC}/Library/Caches/x/pic.png"
    nas.execute("UPDATE items SET locked = true, tags = '{keep}' WHERE path = %s", (mine,))
    a = nas.execute("INSERT INTO albums (name, owner) VALUES ('A', 'owner') RETURNING id").fetchone()["id"]
    nas.execute("INSERT INTO album_items (album_id, item_id) SELECT %s, id FROM items WHERE path = %s", (a, album))
    monkeypatch.setattr(config, "APP_FILES", True)
    assert indexed(nas) == YOURS | {mine, album} == indexed(nas)                 # what you did something with stays, scan after scan
    assert nas.execute("SELECT tags FROM items WHERE path = %s", (mine,)).fetchone()["tags"] == ["keep"]
    assert nas.execute("SELECT count(*) AS n FROM file_events WHERE kind = 'deleted'").fetchone()["n"] == 0
    assert changes.watch(nas) is None and changes.held(nas) is None
    os.unlink(os.path.join(NAS, "Library/Dune.epub")); os.unlink(os.path.join(NAS, mine))
    assert indexed(nas) == YOURS - {"Library/Dune.epub"} | {album}               # what's really gone still counts
    assert {r["path"] for r in nas.execute("SELECT path FROM file_events WHERE kind = 'deleted'").fetchall()} == {"Library/Dune.epub", mine}


def test_leaving_out_a_big_backup_doesnt_look_like_an_empty_main_folder(nas, monkeypatch):
    """The first scan that leaves programs' files out finds next to nothing of what was known: with a laptop's backup, most of it was theirs.
    They're on the disk all the same, so nobody is asked whether the main folder is there, and nothing goes on hold."""
    from onenas import changes, config, scanner
    monkeypatch.setattr(config, "APP_FILES", False)
    apps = {f"{MAC}/Library/Caches/{n}/pic.png" for n in range(260)} | {f"{MAC}/Library/{n}/x.db" for n in ("Preferences", "Containers", "Keychains")}
    put(*apps, "Documents/a.pdf", "Documents/b.pdf")
    assert len(indexed(nas)) == 265
    monkeypatch.setattr(config, "APP_FILES", True)
    assert indexed(nas) == {"Documents/a.pdf", "Documents/b.pdf"}
    assert changes.held(nas) is None and scanner.main_away(nas) is None
    assert nas.execute("SELECT count(*) AS n FROM file_events WHERE kind = 'deleted'").fetchone()["n"] == 0


def test_a_main_folder_that_isnt_there_is_still_asked_about(nas):
    """Leaving programs' files out goes by what's on the disk: nothing is, so nothing is taken off the lists."""
    from onenas import changes
    known = {f"Documents/{n}.pdf" for n in range(30)}
    put(*known, *APPS)
    assert indexed(nas) == known
    shutil.move(os.path.join(NAS, "Documents"), NAS + "_away")
    shutil.move(os.path.join(NAS, "4TB"), NAS + "_away/4TB")
    try:
        assert indexed(nas) == known and (changes.held(nas) or {}).get("by") == "main"
    finally:
        shutil.rmtree(NAS + "_away", ignore_errors=True)


def test_index_it_anyway(nas, monkeypatch):
    from onenas import config
    put(*YOURS, *APPS)
    monkeypatch.setattr(config, "APP_FILES_KEEP", [f"{MAC}/Library/Application Support/Code", "PC/Windows"])
    assert indexed(nas) == YOURS | {f"{MAC}/Library/Application Support/Code/state.json", "PC/Windows/System32/a.dll"}


def test_a_scan_of_one_folder_agrees(nas):
    put(*YOURS, *APPS, "apps/x/compose.yml", "apps/x/data/a.bin", "apps/x/data/b.pdf")
    everything = indexed(nas)
    for sub in (MAC, f"{MAC}/Library", f"{MAC}/Library/Caches", f"{MAC}/Library/Mobile Documents", "apps/x/data", "PC/Windows/System32", "Library"):
        assert indexed(nas, sub) == everything, sub


def test_settings_say_what_was_left_out(nas):
    cl = client()
    put(*YOURS, *APPS)
    indexed(nas)
    d = cl.get("/api/storage").json()["app_files"]
    assert d["count"] > 5 and {"path": f"{MAC}/Library", "why": "Mac settings and caches"} in d["folders"]
    r = cl.put("/api/settings", json={"app_files": False, "app_files_keep": [f"/{MAC}/Library/", "../etc"]}).json()["values"]
    assert r["app_files"] is False and r["app_files_keep"] == [f"{MAC}/Library"]
    cl.put("/api/settings", json={"app_files": True, "app_files_keep": []})


def test_a_nas_systems_own_folders_are_left_out_at_the_top_of_a_drive_only(nas):
    put("ugos-adopt-backups/2026/fstab.txt", "@appstore/x/readme.txt", "@home/me/letter.txt", "Projects/ugos-notes/plan.txt", "ugos.txt")
    assert indexed(nas) == {"@home/me/letter.txt", "Projects/ugos-notes/plan.txt", "ugos.txt"}
    from onenas import appfiles
    assert appfiles.child("ugos-adopt-backups", set(), True) == "The NAS's own system" and not appfiles.child("ugos-adopt-backups", set())
    assert not any(appfiles.child(n, set(), True) for n in ("@home", "homes", "Backups", "ugosy", "docs"))
