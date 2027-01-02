"""The film strip of a video: one picture of small frames, made once and kept in the cache (strips.py)."""
import json
import os
import shutil
import subprocess
import threading
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from conftest import client, reset_db

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="no ffmpeg")


def clip(path, seconds=90, size="320x180", gop=250):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=size={size}:rate=25:duration={seconds}",
                    "-c:v", "libx264", "-preset", "ultrafast", "-g", str(gop), "-keyint_min", str(gop), "-sc_threshold", "0",
                    "-pix_fmt", "yuv420p", path], check=True, capture_output=True, timeout=120)


@pytest.fixture(scope="module")
def clips(tmp_path_factory):
    d = tmp_path_factory.mktemp("clips")
    clip(str(d / "plain.mp4"))
    clip(str(d / "sparse.mp4"), gop=900)                  # a full picture only every 36 s
    clip(str(d / "tall.mp4"), seconds=60, size="180x320")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-display_rotation", "90", "-i", str(d / "plain.mp4"), "-c", "copy", str(d / "turned.mp4")],
                   check=True, capture_output=True, timeout=60)
    return d


@pytest.fixture
def nas(clips, monkeypatch, tmp_path):
    from nasby import config, db, strips
    reset_db()
    client(addons=())
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    shutil.rmtree(strips.DIR, ignore_errors=True)

    class Nas:
        root = tmp_path

        def video(self, path, of="plain.mp4"):
            full = tmp_path / path
            full.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(clips / of, full)
            with db.connect() as c:
                i = c.execute("INSERT INTO items (path, name, ext, size, mtime, status) VALUES (%s, %s, %s, %s, %s, 'done') RETURNING id",
                              (path, full.name, full.suffix, full.stat().st_size, datetime.fromtimestamp(full.stat().st_mtime, timezone.utc))).fetchone()["id"]
            return self.item(i)

        def item(self, i):
            with db.connect() as c:
                return c.execute("SELECT id, path, name, ext, mtime, kind FROM items WHERE id = %s", (i,)).fetchone()
    yield Nas()
    for _ in range(600):                      # a sheet still being made mustn't run into the next test
        if strips._thread is None:
            break
        time.sleep(0.1)


def frames(sheet, note):
    from PIL import Image
    with Image.open(sheet) as im:
        assert im.format == "WEBP"
        cols, w, h = note["cols"], note["w"], note["h"]
        assert im.size == (cols * w, -(-note["count"] // cols) * h)
        rgb = im.convert("RGB")
        return [rgb.crop((i % cols * w, i // cols * h, i % cols * w + w, i // cols * h + h)) for i in range(note["count"])]


def made(item):
    from nasby import strips
    sheet, note = strips.paths(item)
    with open(note) as f:
        return sheet, json.load(f)


def test_layout():
    from nasby import strips
    assert strips.layout(7200, 1920, 1080) == {"step": 30, "count": 240, "cols": 16, "w": 160, "h": 90}
    assert strips.layout(90, 1080, 1920)["h"] == 160
    assert strips.layout(90, 1920, 1080) == {"step": 10, "count": 9, "cols": 9, "w": 160, "h": 90}
    assert strips.layout(3600, 1920, 800)["h"] % 2 == 0


def test_can(nas):
    from nasby import strips
    it = nas.video("V/a.mp4")
    assert strips.can(it, 90) and not strips.can(it, 59) and not strips.can(it, None)
    assert not strips.can({**it, "kind": "audio"}, 90)
    for n in (1, 2):
        (nas.root / "DVD" / "VIDEO_TS").mkdir(parents=True, exist_ok=True)
        (nas.root / "DVD" / "VIDEO_TS" / f"VTS_01_{n}.VOB").write_bytes(b"x" * 10)
    assert not strips.can({**it, "path": "DVD/VIDEO_TS/VTS_01_1.VOB"}, 3600)


def test_a_sheet_is_made(nas):
    from nasby import strips
    it = nas.video("V/a.mp4")
    assert strips.state(it) == {"state": "none", "step": 0, "count": 0, "cols": 0, "w": 0, "h": 0}
    assert strips.make(it)
    sheet, note = made(it)
    assert note == {"step": 10, "count": 9, "cols": 9, "w": 160, "h": 90}
    assert strips.state(it) == {"state": "ready", **note}
    assert sheet == os.path.join(strips.DIR, f"{it['id']}-{int(it['mtime'].timestamp())}-v1.webp")
    assert sorted(os.listdir(strips.DIR)) == sorted([os.path.basename(sheet), os.path.basename(sheet)[:-5] + ".json"])
    assert len(frames(sheet, note)) == 9


@pytest.mark.parametrize("of", ["sparse.mp4", "tall.mp4", "turned.mp4"])
def test_no_frame_is_missing_or_black(nas, of):
    from nasby import strips
    it = nas.video("V/a.mp4", of)
    assert strips.make(it)
    sheet, note = made(it)
    cells = frames(sheet, note)
    assert all(c.convert("L").getextrema()[1] > 100 for c in cells)
    if of != "sparse.mp4":                    # a tall picture keeps its shape, with black at the sides
        assert note["h"] == 160
        first = cells[0].convert("L")
        assert first.crop((0, 0, 20, 160)).getextrema()[1] < 40 and first.crop((40, 0, 120, 160)).getextrema()[1] > 100


def test_the_lock(nas):
    from nasby import strips
    it = nas.video("V/a.mp4")
    sheet = strips.paths(it)[0]
    os.makedirs(strips.DIR)
    open(sheet + ".making", "w").close()
    assert strips.state(it)["state"] == "making"
    assert not strips.make(it)
    assert os.listdir(strips.DIR) == [os.path.basename(sheet) + ".making"]
    old = time.time() - 31 * 60                          # left by a power cut
    os.utime(sheet + ".making", (old, old))
    assert strips.state(it)["state"] == "none"
    assert strips.make(it) and strips.state(it)["state"] == "ready"


def test_a_changed_file_gets_a_new_sheet(nas):
    from nasby import db, strips
    it = nas.video("V/a.mp4")
    strips.make(it)
    old = strips.paths(it)[0]
    later = time.time() + 100
    os.utime(nas.root / "V/a.mp4", (later, later))
    with db.connect() as c:
        c.execute("UPDATE items SET mtime = %s WHERE id = %s", (datetime.fromtimestamp(later, timezone.utc), it["id"]))
    it = nas.item(it["id"])
    assert strips.state(it)["state"] == "none"
    assert strips.make(it) and strips.state(it)["state"] == "ready"
    assert not os.path.exists(old) and not os.path.exists(old[:-5] + ".json")


def test_sweep_removes_only_a_deleted_items_sheet(nas):
    from nasby import db, strips
    kept, gone, away = nas.video("V/a.mp4"), nas.video("V/b.mp4"), nas.video("V/c.mp4")
    for it in (kept, gone, away):
        assert strips.make(it)
    os.unlink(nas.root / "V/c.mp4")                      # a drive that's away: the row stays
    with db.connect() as c:
        c.execute("DELETE FROM items WHERE id = %s", (gone["id"],))
        assert strips.sweep(c) == 1
        assert strips.sweep(c) == 0
    assert strips.state(kept)["state"] == "ready" and strips.state(away)["state"] == "ready"
    assert strips.state(gone)["state"] == "none"
    assert not any(n.startswith(f"{gone['id']}-") for n in os.listdir(strips.DIR))


@pytest.mark.parametrize("what", ["vanishes", "changes"])
def test_a_source_that_goes_or_changes_midway_leaves_no_sheet(nas, monkeypatch, what):
    from nasby import strips
    it = nas.video("V/a.mp4")

    def run(*a, **k):
        r = subprocess.run(*a, **k)
        if what == "vanishes":
            os.unlink(nas.root / "V/a.mp4")
        else:
            os.utime(nas.root / "V/a.mp4", (time.time() + 100,) * 2)
        return r
    monkeypatch.setattr(strips, "subprocess", SimpleNamespace(run=run, TimeoutExpired=subprocess.TimeoutExpired))
    assert not strips.make(it)
    assert os.listdir(strips.DIR) == []
    assert strips.state(it)["state"] == "none"


def test_a_missing_file_is_none_and_not_held_against_it(nas):
    from nasby import strips
    it = nas.video("V/a.mp4")
    os.rename(nas.root / "V/a.mp4", nas.root / "away")
    assert not strips.make(it)
    assert strips.ask(it)["state"] == "none"
    os.rename(nas.root / "away", nas.root / "V/a.mp4")
    assert strips.make(it)


def test_a_failure_says_why_and_waits(nas):
    from nasby import strips
    it = nas.video("V/a.mp4")
    (nas.root / "V/a.mp4").write_bytes(b"not a video at all")
    assert not strips.make(it)
    sheet = strips.paths(it)[0]
    with open(sheet + ".none") as f:
        assert f.read()
    assert sorted(os.listdir(strips.DIR)) == [os.path.basename(sheet) + ".none"]
    assert strips.ask(it)["state"] == "none" and strips._thread is None


def test_asked_twice_it_is_made_once(nas, monkeypatch):
    from nasby import strips
    it = nas.video("V/a.mp4")
    go, calls, real = threading.Event(), [], strips.make

    def slow(item):
        calls.append(item["id"])
        go.wait(20)
        return real(item)
    monkeypatch.setattr(strips, "make", slow)
    assert strips.ask(it)["state"] == "making"
    assert strips.ask(it)["state"] == "making"
    go.set()
    for _ in range(300):
        if strips.state(it)["state"] == "ready" and strips._thread is None:
            break
        time.sleep(0.1)
    assert strips.ask(it)["state"] == "ready" and calls == [it["id"]]


# ---------------------------------------------------------------- ahead of time
def _thumbs_done(conn):
    from nasby import db
    db.set_state(conn, "thumbs_ahead_top", str(conn.execute("SELECT max(id) AS m FROM items").fetchone()["m"]))
    db.set_state(conn, "thumbs_ahead_low", "0")


def test_ahead_newest_first_one_a_turn(nas):
    from nasby import background, db, strips
    old, new = nas.video("V/old.mp4"), nas.video("V/new.mp4")
    with db.connect() as c:
        _thumbs_done(c)
        assert background.strips_ahead(c) == 1
        assert strips.state(new)["state"] == "ready" and strips.state(old)["state"] == "none"
        assert db.get_state(c, "strips_ahead_low") == str(new["id"])
        assert background.strips_ahead(c) == 1
        assert strips.state(old)["state"] == "ready"
        assert background.strips_ahead(c) == 0 and background.strips_ahead(c) == 0
    later = nas.video("V/later.mp4")
    with db.connect() as c:
        _thumbs_done(c)
        assert background.strips_ahead(c) == 1
        assert strips.state(later)["state"] == "ready" and db.get_state(c, "strips_ahead_top") == str(later["id"])


def test_ahead_waits_while_a_video_is_converted(nas, monkeypatch, tmp_path):
    from nasby import background, db, player, strips
    it = nas.video("V/a.mp4")
    monkeypatch.setattr(player, "DIR", str(tmp_path / "hls"))
    os.makedirs(tmp_path / "hls" / "session")
    with db.connect() as c:
        _thumbs_done(c)
        assert background.strips_ahead(c) == 0
        assert strips.state(it)["state"] == "none" and db.get_state(c, "strips_ahead_top") is None
        old = time.time() - 600          # what a restart or a paused movie leaves behind holds nothing up
        os.utime(tmp_path / "hls" / "session", (old, old))
        assert background.strips_ahead(c) == 1


def test_ahead_waits_for_thumbnails(nas):
    from nasby import background, db, strips
    it = nas.video("V/a.mp4")
    with db.connect() as c:
        assert background.strips_ahead(c) == 0                 # no thumbnails yet
        db.set_state(c, "thumbs_ahead_top", str(it["id"]))
        db.set_state(c, "thumbs_ahead_low", str(it["id"] + 1))
        assert background.strips_ahead(c) == 0
        assert strips.state(it)["state"] == "none"


def test_ahead_sweeps_once_a_day(nas, monkeypatch):
    from nasby import background, db, strips
    calls = []
    monkeypatch.setattr(strips, "sweep", lambda conn: calls.append(1) or 0)
    with db.connect() as c:
        background.strips_ahead(c)
        background.strips_ahead(c)
        assert calls == [1]
        db.set_state(c, "strips_swept", str(int(time.time()) - 90000))
        background.strips_ahead(c)
    assert calls == [1, 1]
