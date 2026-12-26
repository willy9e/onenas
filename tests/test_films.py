"""Movies and shows lying anywhere: found, suggested in Review as whole folders, moved and put back (films.py)."""
import json
import os
import shutil

import pytest
from conftest import client, reset_db

NAS = "/tmp/nas2"
VOL = "4TB"
MB = 1024 * 1024
MOVIES = ["Ant-Man 2015 Blu-ray 1080p x264 DTS-HighCode", "Ant-Man And The Wasp (2018) [BluRay] [1080p] [YTS.AM]", "Avengers Age of Ultron (2015) [1080p]",
          "Captain America Civil War 2016 1080p BluRay x264 DTS-JYK", "Captain.America.The First Avenger.2011.1080p.BluRay.AC3.x264-ETRG",
          "Guardians of the Galaxy Vol. 2 (2017) 720p BrRip x264 - VPPV", "The Avengers (2012)", "Thor.2011.1080p.BluRay.H264.AAC-RARBG", "WALL-E (2008) [1080p]"]
SAUL, KELLY = "Better Call Saul - Season 4 (2018) [720p]", "Surviving.R.Kelly.S01E01.WEB.x264-TBS[TGx]"


@pytest.fixture
def c(monkeypatch):
    reset_db()
    from onenas import config, db, films, storage
    db.init()
    config.invalidate()
    for d in (VOL, "Films", "Movies", "TV Shows", "Downloads", "Users"):
        shutil.rmtree(f"{NAS}/{d}", ignore_errors=True)
    os.makedirs(f"{NAS}/{VOL}")
    films._next = 0.0
    monkeypatch.setattr(storage, "_is_mounted", lambda full: True)          # the drive is plugged in
    monkeypatch.setattr(storage, "_only_its_folder", lambda *a: False)
    with db.connect() as conn:
        db.set_state(conn, "drives", json.dumps([{"path": "/mnt/@usb/sdd1", "name": VOL}]))
        yield conn
    shutil.rmtree(f"{NAS}/{VOL}", ignore_errors=True)


def put(c, path, length="2:03:10", size=2000 * MB, status="done", **meta):
    """A file on the disk (a few bytes) and in the index (with the size and length a real one has)."""
    full = f"{NAS}/{path}"
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w") as f:
        f.write(path)
    if length:
        meta["Length"] = length
    return c.execute("""INSERT INTO items (path, name, ext, size, mtime, status, meta) VALUES (%s, %s, %s, %s, now(), %s, %s) RETURNING id""",
                     (path, os.path.basename(path), os.path.splitext(path)[1].lower(), size, status, json.dumps(meta))).fetchone()["id"]


def drive(c):
    for m in MOVIES:
        put(c, f"{VOL}/{m}/{m}.mp4")
        put(c, f"{VOL}/{m}/{m}.srt", None, 90_000)
        put(c, f"{VOL}/{m}/RARBG.txt", None, 30)
    for n in range(1, 11):
        put(c, f"{VOL}/{SAUL}/Better Call Saul - S04E{n:02} - Smoke.mkv", "0:47:10", 380 * MB)
    put(c, f"{VOL}/{KELLY}/{KELLY}.mkv", "0:43:00", 600 * MB)
    put(c, f"{VOL}/Tyler Macbook Backup/Movies old/Heat (1995) [1080p] BluRay/Heat.mkv")
    put(c, f"{VOL}/Library/notes.txt", None, 100)


def find(c):
    from onenas import films
    films._next = 0.0
    return films.next_batch(c)


def waiting(c):
    return {r["from_path"]: r for r in c.execute("SELECT * FROM suggestions WHERE status = 'pending'").fetchall()}


def test_a_drive_full_of_movies_is_found(c):
    drive(c)
    assert find(c) == len(MOVIES) + 2
    w = waiting(c)
    assert {k: (r["to_path"], r["found"], r["folder"]) for k, r in w.items()} == {
        **{f"{VOL}/{m}": (f"{VOL}/Movies/{m}", "movie", True) for m in MOVIES},
        **{f"{VOL}/{s}": (f"{VOL}/TV Shows/{s}", "show", True) for s in (SAUL, KELLY)}}       # not the backup, nor the Library folder
    assert find(c) == 0 and len(waiting(c)) == len(w)                        # asked once


def test_all_at_once_in_review_and_back(c):
    drive(c)
    find(c)
    cl = client()
    g = cl.get("/api/suggestions/groups").json()
    assert [(f["kind"], f["to"], f["n"]) for f in g["found"]] == [("movie", f"{VOL}/Movies", len(MOVIES)), ("show", f"{VOL}/TV Shows", 2)]
    assert cl.get("/api/library").json()["found"] == len(MOVIES) + 2
    r = cl.post("/api/suggestions/bulk", json={"action": "approve", "group": {"by": "to", "key": f"{VOL}/Movies", "found": "movie"}}).json()
    assert len(r["done"]) == len(MOVIES) and r["failed"] == []
    for m in MOVIES:
        assert sorted(os.listdir(f"{NAS}/{VOL}/Movies/{m}")) == sorted([f"{m}.mp4", f"{m}.srt", "RARBG.txt"])
        assert not os.path.exists(f"{NAS}/{VOL}/{m}")
    assert os.path.isdir(f"{NAS}/{VOL}/{SAUL}")                              # the shows wait still
    assert c.execute("SELECT count(*) AS n FROM items WHERE path LIKE %s", (f"{VOL}/Movies/%",)).fetchone()["n"] == 3 * len(MOVIES)
    from onenas import library
    while library.next_batch(c):
        pass
    assert {x["title"] for x in cl.get("/api/library/movies/list").json()["items"]} >= {"Ant-Man", "WALL-E", "The Avengers"}
    assert find(c) == 0
    # and back, from History
    one = f"{VOL}/{MOVIES[0]}"
    mv = next(m for m in cl.get("/api/moves").json() if m["from_path"] == one)
    assert mv["folder"] and cl.post(f"/api/moves/{mv['id']}/undo").status_code == 200
    assert len(os.listdir(f"{NAS}/{one}")) == 3 and not os.path.exists(f"{NAS}/{VOL}/Movies/{MOVIES[0]}")
    assert c.execute("SELECT count(*) AS n FROM items WHERE path LIKE %s", (one.replace("_", "\\_") + "/%",)).fetchone()["n"] == 3
    assert find(c) == 0                                                      # undone on purpose: not suggested again
    # the rest from Review's own History
    r = cl.post("/api/suggestions/undo", json={"filter": {"status": "approved", "q": ""}}).json()
    assert r["skipped"] == 0 and r["moved_back"] == len(MOVIES) - 1
    assert all(os.path.isdir(f"{NAS}/{VOL}/{m}") for m in MOVIES) and len(waiting(c)) == len(MOVIES) + 2


def test_home_videos_and_half_read_folders_are_left_alone(c):
    put(c, f"{VOL}/Clips/Beach 2018.mp4", "0:03:10", 200 * MB)
    put(c, f"{VOL}/Clips/Wedding 2018 1080p.mp4", "1:40:00")
    put(c, f"{VOL}/Clips/Birthday party (2019).mp4", "1:10:00")
    put(c, f"{VOL}/Clips/Trip (2017) 1080p.mov", "1:10:00", Make="Apple")
    put(c, f"{VOL}/Clips/screen 1920x1080.mp4", "0:30:00")
    put(c, "Photos/Heat (1995) [1080p]/Heat.mkv")
    put(c, f"{VOL}/Movies/Heat (1995)/Heat (1995).mkv")                      # where it belongs
    put(c, f"{VOL}/Alien (1979) [1080p]/Alien.mkv")
    put(c, f"{VOL}/Alien (1979) [1080p]/Alien cd2.mkv", None, status="new")  # not read yet
    assert find(c) == 0
    c.execute("UPDATE items SET status = 'done' WHERE kind = 'video'")
    put(c, f"{VOL}/Alien (1979) [1080p]/Alien.srt", None, 90_000, status="new")      # subtitles are in nobody's way
    assert find(c) == 1


def test_a_loose_movie_goes_with_its_subtitles_and_its_neighbours_stay(c):
    put(c, "Downloads/Heat.1995.1080p.BluRay.x264.mkv")
    put(c, "Downloads/Heat.1995.1080p.BluRay.x264.en.srt", None, 90_000)
    put(c, "Downloads/taxes.pdf", None, 9000)
    find(c)
    assert {k: (r["to_path"], r["folder"]) for k, r in waiting(c).items()} == {
        "Downloads/Heat.1995.1080p.BluRay.x264.mkv": ("Movies/Heat (1995)/Heat.1995.1080p.BluRay.x264.mkv", False),
        "Downloads/Heat.1995.1080p.BluRay.x264.en.srt": ("Movies/Heat (1995)/Heat.1995.1080p.BluRay.x264.en.srt", False)}


def test_a_folder_with_other_things_in_it_isnt_taken_along(c):
    put(c, f"{VOL}/Stuff/Heat (1995) 1080p BluRay.mkv")
    for n in range(9):
        put(c, f"{VOL}/Stuff/letter {n}.pdf", None, 9000)
    find(c)
    assert list(waiting(c)) == [f"{VOL}/Stuff/Heat (1995) 1080p BluRay.mkv"]


def test_seasons_go_as_one_show_and_a_folder_you_have_is_used(c):
    for s in (1, 2):
        put(c, f"{VOL}/Fargo/Season {s}/Fargo S0{s}E01.mkv", "0:50:00", 500 * MB)
    put(c, f"{VOL}/Alien (1979) [1080p]/Alien.mkv")
    os.makedirs(f"{NAS}/{VOL}/films")
    find(c)
    assert {k: r["to_path"] for k, r in waiting(c).items()} == {f"{VOL}/Fargo": f"{VOL}/TV Shows/Fargo",
                                                                f"{VOL}/Alien (1979) [1080p]": f"{VOL}/films/Alien (1979) [1080p]"}


def test_a_no_is_a_no_and_what_you_moved_yourself_is_forgotten(c):
    a, b = f"{VOL}/Alien (1979) [1080p]", f"{VOL}/Heat (1995) [1080p]"
    put(c, f"{a}/Alien.mkv")
    i = put(c, f"{b}/Heat.mkv")
    find(c)
    cl = client()
    assert cl.post(f"/api/suggestions/{waiting(c)[a]['id']}/reject").status_code == 200
    c.execute("UPDATE items SET path = %s WHERE id = %s", (f"{VOL}/Movies/x/Heat.mkv", i))
    assert find(c) == 0 and waiting(c) == {}


def test_a_folder_can_go_elsewhere_and_no_rule_is_made_of_it(c):
    a = f"{VOL}/Thor.2011.1080p.BluRay.H264-RARBG"
    put(c, f"{a}/Thor.mp4")
    find(c)
    cl, s = client(), waiting(c)[a]["id"]
    assert cl.get(f"/api/suggestions/{s}/rule").status_code == 400
    r = cl.post(f"/api/suggestions/{s}/approve", json={"to_path": f"{VOL}/Marvel/Thor"})
    assert r.status_code == 200 and r.json()["to_path"] == f"{VOL}/Marvel/Thor", r.text
    assert os.listdir(f"{NAS}/{VOL}/Marvel/Thor") == ["Thor.mp4"]


def test_a_locked_folder_inside_keeps_it_where_it_is(c):
    from onenas import db
    a = f"{VOL}/Alien (1979) [1080p]"
    put(c, f"{a}/Alien.mkv")
    os.makedirs(f"{NAS}/{a}/private")
    find(c)
    s = waiting(c)[a]["id"]
    db.set_state(c, "locked_folders", json.dumps([f"{a}/private"]))
    assert client().post(f"/api/suggestions/{s}/approve").status_code in (400, 409)
    assert os.path.exists(f"{NAS}/{a}/Alien.mkv")


def test_a_move_cut_short_is_recorded_at_the_next_start(c, monkeypatch):
    from onenas import organize
    a = f"{VOL}/Alien (1979) [1080p]"
    i = put(c, f"{a}/Alien.mkv")
    find(c)
    s = waiting(c)[a]["id"]
    with monkeypatch.context() as cut:
        cut.setattr(organize, "_record_surely", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt()))
        with pytest.raises(KeyboardInterrupt):
            organize.approve(c, s)
    assert organize.recover(c) == 1
    assert c.execute("SELECT path FROM items WHERE id = %s", (i,)).fetchone()["path"] == f"{VOL}/Movies/Alien (1979) [1080p]/Alien.mkv"
    assert c.execute("SELECT status FROM suggestions WHERE id = %s", (s,)).fetchone()["status"] == "approved"
    organize.reopen(c, s)
    assert os.path.exists(f"{NAS}/{a}/Alien.mkv")


def test_it_can_be_turned_off(c):
    drive(c)
    assert client().put("/api/settings", json={"movies_organize": False}).status_code == 200
    from onenas import config
    config.refresh(c, max_age=0)
    assert find(c) == 0
