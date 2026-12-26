"""Copies of DVDs (VIDEO_TS folders): one movie in the Library, played as one, and found where they lie (dvd.py)."""
import os
import shutil
import subprocess

import pytest
from conftest import client
from test_films import MB, NAS, VOL, c, find, put, waiting  # noqa: F401  (c is the fixture)


def ifo(*times):
    """A VTS_xx_0.IFO with programs that last this long, as (hours, minutes, seconds)."""
    table = len(times).to_bytes(2, "big") + bytes(6)
    at, programs = 8 + 8 * len(times), b""
    for t in times:
        table += bytes(4) + (at + len(programs)).to_bytes(4, "big")
        programs += bytes(4) + bytes(int(str(x), 16) for x in t) + bytes(9)
    head = bytearray(4096)
    head[:12], head[0xCC:0xD0] = b"DVDVIDEO-VTS", (2).to_bytes(4, "big")
    return bytes(head) + table + programs


def disc(c, folder, length=(1, 58, 30), menus=True):  # noqa: F811
    """A disc with a trailer (set 01) and the movie (set 02, in three pieces). The id of the movie's first piece."""
    at = f"{folder}/VIDEO_TS"
    if menus:
        for n in ("VIDEO_TS.VOB", "VTS_01_0.VOB", "VTS_02_0.VOB"):
            put(c, f"{at}/{n}", "0:00:10", 5 * MB)
    put(c, f"{at}/VTS_01_1.VOB", "0:02:00", 90 * MB)
    ids = [put(c, f"{at}/VTS_02_{n}.VOB", "0:20:00", 1024 * MB) for n in (1, 2, 3)]
    put(c, f"{at}/VTS_02_0.IFO", None, 90_000)
    if length:
        with open(f"{NAS}/{at}/VTS_02_0.IFO", "wb") as f:
            f.write(ifo((0, 0, 30), length))
    return ids[0]


def sort(c):  # noqa: F811
    from onenas import library
    library._swept = 0.0
    while library.next_batch(c):
        pass


def test_a_disc_is_one_movie_in_the_library(c):  # noqa: F811
    i = disc(c, f"{VOL}/Movies/Heat (1995)")
    j = disc(c, f"{VOL}/Movies/Alien (1979)/Disc 1", None)
    sort(c)
    rows = c.execute("SELECT item_id, kind, title, year, duration FROM library ORDER BY title").fetchall()
    assert [tuple(r.values()) for r in rows] == [(j, "movie", "Alien", 1979, 1200.0), (i, "movie", "Heat", 1995, 7110.0)]


def test_pieces_listed_one_by_one_before_are_tidied_up(c):  # noqa: F811
    i = disc(c, f"{VOL}/Movies/Heat (1995)")
    c.execute("INSERT INTO library (item_id, kind, path, mtime, title, grp) SELECT id, 'movie', path, mtime, name, name FROM items WHERE ext = '.vob'")
    sort(c)
    assert [r["item_id"] for r in c.execute("SELECT item_id FROM library")] == [i]


def test_a_show_on_disc_keeps_its_title_sets(c):  # noqa: F811
    at = f"{VOL}/TV Shows/Fargo/Season 2/Disc 1/VIDEO_TS"
    for n in (1, 2):
        put(c, f"{at}/VTS_0{n}_0.VOB", "0:00:10", MB)
        for p in (1, 2):
            put(c, f"{at}/VTS_0{n}_{p}.VOB", "0:25:00", 900 * MB)
    sort(c)
    rows = c.execute("SELECT series, season, episode FROM library ORDER BY episode").fetchall()
    assert [(r["series"], r["season"], int(r["episode"])) for r in rows] == [("Fargo", 2, 1), ("Fargo", 2, 2)]


def test_discs_are_found_and_go_whole(c):  # noqa: F811
    disc(c, f"{VOL}/Heat (1995)")
    disc(c, f"{VOL}/THE_MATRIX", None)
    disc(c, f"{VOL}/My Best Friend's Life (1997)")
    find(c)
    w = waiting(c)
    assert {k: (r["to_path"], r["found"], r["folder"]) for k, r in w.items()} == {
        f"{VOL}/{m}": (f"{VOL}/Movies/{m}", "movie", True) for m in ("Heat (1995)", "THE_MATRIX", "My Best Friend's Life (1997)")}
    assert client().post(f"/api/suggestions/{w[f'{VOL}/Heat (1995)']['id']}/approve").status_code == 200
    assert len(os.listdir(f"{NAS}/{VOL}/Movies/Heat (1995)/VIDEO_TS")) == 8 and not os.path.exists(f"{NAS}/{VOL}/Heat (1995)")
    sort(c)
    assert [r["title"] for r in c.execute("SELECT title FROM library")] == ["Heat"]
    assert find(c) == 0


def test_a_season_on_disc_is_a_show(c):  # noqa: F811
    disc(c, f"{VOL}/Fargo Season 1/Disc 1")
    disc(c, f"{VOL}/Fargo Season 1/Disc 2")
    find(c)
    assert {k: r["to_path"] for k, r in waiting(c).items()} == {f"{VOL}/Fargo Season 1": f"{VOL}/TV Shows/Fargo Season 1"}


def test_your_own_discs_and_nameless_ones_stay(c):  # noqa: F811
    for f in ("Our wedding", "Wedding (2004)", "Christmas 2003", "Home movies", "12-25-2004", "Backup/Heat (1995)"):
        disc(c, f"{VOL}/{f}")
    disc(c, f"{VOL}/Short (1999)", (0, 12, 0))
    disc(c, VOL)                                    # a VIDEO_TS at the top of the drive: nothing says what it is
    disc(c, "Downloads")
    assert find(c) == 0
    disc(c, f"{VOL}/Stuff/Heat (1995)")
    for n in range(12):
        put(c, f"{VOL}/Stuff/Heat (1995)/letter {n}.pdf", None, 9000)
    assert find(c) == 0                             # among other things: never one piece by itself


def test_the_length_is_the_discs_own_and_a_broken_one_does_no_harm(c):  # noqa: F811
    from onenas import dvd
    at = f"{VOL}/Movies/Heat (1995)"
    disc(c, at)
    p = f"{at}/VIDEO_TS/VTS_02_1.VOB"
    assert dvd.length(p) == 7110.0
    for b in (b"", b"DVDVIDEO-VTS", ifo((1, 2, 3))[:4100], b"DVDVIDEO-VTS" + b"\xff" * 5000):
        with open(f"{NAS}/{at}/VIDEO_TS/VTS_02_0.IFO", "wb") as f:
            f.write(b)
        assert dvd.length(p) is None


def test_only_the_first_piece_brings_the_others_and_no_name_can_add_a_file(c):  # noqa: F811
    from onenas import dvd
    at = f"{NAS}/{VOL}/Movies/Heat (1995)/VIDEO_TS"
    disc(c, f"{VOL}/Movies/Heat (1995)")
    assert [os.path.basename(p) for p in dvd.pieces(f"{at}/VTS_02_1.VOB")] == [f"VTS_02_{n}.VOB" for n in (1, 2, 3)]
    assert dvd.source(f"{at}/VTS_02_2.VOB") == f"{at}/VTS_02_2.VOB" and dvd.source(f"{at}/VTS_02_0.VOB") == f"{at}/VTS_02_0.VOB"
    os.remove(f"{at}/VTS_02_2.VOB")
    os.symlink("/etc/hosts", f"{at}/VTS_02_2.VOB")
    assert dvd.pieces(f"{at}/VTS_02_1.VOB") == [f"{at}/VTS_02_1.VOB"]
    odd = f"{NAS}/{VOL}/x|y"
    os.makedirs(odd)
    for n in (1, 2):
        shutil.copy(f"{at}/VTS_02_1.VOB", f"{odd}/VTS_01_{n}.VOB")
    assert dvd.source(f"{odd}/VTS_01_1.VOB") == f"{odd}/VTS_01_1.VOB"


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_the_pieces_play_as_one(c, tmp_path):  # noqa: F811
    from onenas import dvd, player
    i = disc(c, f"{VOL}/Movies/Heat (1995)", (0, 1, 0))
    at, whole = f"{NAS}/{VOL}/Movies/Heat (1995)/VIDEO_TS", tmp_path / "all.vob"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=720x480:r=30000/1001:d=60", "-f", "lavfi", "-i", "sine=d=60:r=48000",
                    "-target", "ntsc-dvd", str(whole)], check=True)
    b = whole.read_bytes()
    third = len(b) // 2048 // 3 * 2048
    for n, x in enumerate((b[:third], b[third:2 * third], b[2 * third:]), 1):
        with open(f"{at}/VTS_02_{n}.VOB", "wb") as f:
            f.write(x)
    cl = client()
    d = cl.get(f"/api/play/{i}").json()
    assert d["duration"] == 60.0 and d["video"]["codec"] == "mpeg2video" and len(d["audio"]) == 1
    full = dvd.source(f"{at}/VTS_02_1.VOB")
    plans, how, _ = player._plans(full, 45.0, 0, None, player.probe(full))
    out = tmp_path / "end.ts"                       # from well inside the third piece to the end
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", *plans[-1]["args"], "-f", "mpegts", str(out)], check=True, capture_output=True)
    secs = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)], capture_output=True, text=True).stdout)
    assert how == "convert" and 13 < secs < 17
    s = cl.post(f"/api/play/{i}/start", json={"at": 30}).json()
    assert cl.get(s["url"]).status_code == 200
    cl.post(f"/api/play/s/{s['session']}", json={"stop": True})
