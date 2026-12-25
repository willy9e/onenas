"""Four things seen on the screen: a picture marked as sensitive that stayed sharp where it stood, a switch without its
knob, a shadow with nothing to cast it, and a wrong setting that was refused by a name that's on no page. And what's left
of a cloud drive's copy that is ended in the middle of its files."""
import json
import os
import re
import time

import pytest

from conftest import client, reset_db
from test_fixes_y3 import LINUX, _add, _brought, _Copying, _full, _last_copies, _rclone_program, _wait, own  # noqa: F401

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def cl():
    reset_db()
    return client(addons=())


def _src(name):
    with open(os.path.join(ROOT, "app", "web", "src", name), encoding="utf-8") as h:
        return h.read()


def _css():
    with open(os.path.join(ROOT, "app", "onenas", "static", "app.css"), encoding="utf-8") as h:
        return h.read()


def test_a_picture_marked_as_sensitive_is_covered_where_it_stands():
    """"Mark as sensitive" said "it's blurred now", and the picture stayed sharp on the page behind until that was opened
    again. In an answer of Ask it stayed so for good: a conversation is kept with its photos as they came."""
    pv, ask = _src("preview.ts"), _src("ask.ts")
    marks = pv[pv.index("  markSensitive: el =>"):]
    marks = marks[:marks.index("\n  }),")]
    assert marks.index("/sensitive`, { method: \"POST\"") < marks.index("showMarked(id, on);")            # once the NAS has said yes
    shows = pv[pv.index("function showMarked("):]
    shows = shows[:shows.index("\n}\n")]
    assert shows.index("markInChat(id, on);") < shows.index('if (how === "show") return;')                # kept for when the option is changed
    assert 'a.classList.toggle("sens", on && how === "blur")' in shows and 'if (on && how === "hide") a.remove();' in shows
    keeps = ask[ask.index("export function markInChat("):]
    keeps = keeps[:keeps.index("\n}\n")]
    assert "p.sensitive = on;" in keeps and "keepChat();" in keeps
    # an account that hides such pictures: the browser may still have one from before
    assert """filter(p => !p.sensitive || pref("photos.sensitive") !== "hide")""" in ask and "m.photos.map(nasTile)" not in ask


def test_a_switch_shows_its_knob_with_any_color():
    """The knob is white. On a white of one's own, in the dark look, a switch that's on was a plain white pill."""
    look, css = _src("appearance.ts"), _css()
    assert ".toggle.on{background:var(--track,var(--fill))}" in css
    assert 'd.style.setProperty("--track", use.track);' in look
    assert "contrast(c, [255, 255, 255]) < 1.9" in look
    # the ready-made colors stay exactly as they are
    ready = next(x for x in look.splitlines() if "if (ACCENTS.some(([, h]) => h === pick))" in x)
    assert "{ fill: c, " in ready and "track: c }" in ready


def test_a_panel_thats_closed_casts_no_shadow_on_the_page():
    """A file's details, and Search's filters on a phone, wait just outside the window until they're opened. With the new
    look's wide shadow a band of it lay along the edge of every page."""
    css = _css()
    for panel in (".pv", ".facets"):
        closed = next(m[1] for m in re.finditer(r"%s\{([^}]*)\}" % re.escape(panel), css) if "translateX(" in m[1])
        assert "position:fixed" in closed and "box-shadow:" not in closed, panel
        opened = re.search(r"%s\.open\{([^}]*)\}" % re.escape(panel), css)
        assert opened and "transform:none" in opened[1] and "box-shadow:var(--shadow)" in opened[1], panel


def test_a_wrong_setting_is_refused_by_the_name_on_the_page(cl):
    """"bad value for ntfy_url": that's the setting's inner name, which stands on no page of Settings."""
    r = cl.put("/api/settings", json={"ntfy_url": "my topic", "trash_days": 31})
    assert (r.status_code, r.json()["detail"]) == (400, "bad value for ntfy_url")          # what the page goes by
    assert cl.get("/api/settings").json()["values"]["trash_days"] != 31                    # and nothing of it was saved, as it says
    page = _src("settings.ts")
    saves = page[page.index("export async function saveSettings("):]
    saves = saves[:saves.index("\n}\n")]
    assert "/^bad value for (\\w+)$/" in saves and "bringUp(field)" in saves and "Nothing was saved." in saves
    # both ways to save go by it
    assert _src("security.ts").count("saveSettings(") == 2 and '"/api/settings", {' not in _src("security.ts")


# a stand-in for rclone: four films on their way, of which one is through before it's told to end, and one is only read
FOUR = """for f in a b c d; do printf 'the first half of %s' $f > "$5/$f.mkv"; done; echo whole > "$5/e.txt"; said "e.txt: Copied (new)"
printf ', and the rest' >> "$5/d.mkv"; said "d.mkv: Copied (new)"; touch '{at}/half'
[ -f '{at}/whole' ] && for f in a b c; do printf 'the first half of %s, and the rest' $f > "$5/$f.mkv"; said "$f.mkv: Copied (new)"; done && exit 0
while [ ! -f '{at}/enough' ]; do sleep 0.05; done"""


@pytest.fixture()
def films(own, tmp_path, monkeypatch):  # noqa: F811
    from onenas import cloud
    assert _add(own).status_code == 200
    _rclone_program(tmp_path, monkeypatch, FOUR.replace("{at}", str(tmp_path)))
    monkeypatch.setattr(cloud, "LOOK_EVERY", 0.2)
    monkeypatch.setattr(cloud, "END_WITHIN", 0.3)                                    # half a minute, on the NAS
    monkeypatch.setattr(cloud, "_at_files", lambda p: [f"Cloud/GDrive/{f}.mkv" for f in "abcd"])            # as Linux tells it (/proc)
    return own


def _said(cl):
    return [r["detail"] for r in cl.get("/api/activity").json()["rows"]]


def _is(rel):
    with open(_full(rel)) as h:
        return h.read()


def test_half_a_file_of_a_removed_cloud_drive_doesnt_pass_for_the_whole(films, tmp_path):
    """"Files already copied stay on the NAS", and with them up to four that were on their way: cut off, under their own names,
    for good, since no later copy puts them right. Whoever then deletes them in the cloud has lost them."""
    from onenas import db, scanner
    with _Copying(tmp_path) as copy:
        _wait(lambda: (tmp_path / "half").exists(), "the copy never began")
        assert films.delete("/api/cloud/GDrive").status_code == 200
        assert copy.ends()
    assert _brought() == ["d.mkv", "e.txt"] and _is("Cloud/GDrive/d.mkv") == "the first half of d, and the rest"           # what's whole stays
    assert _brought("_to_delete/Cloud/GDrive") == ["a.mkv", "b.mkv", "c.mkv"] and _is("_to_delete/Cloud/GDrive/a.mkv") == "the first half of a"
    says = next(x for x in _said(films) if "GDrive was removed" in x)
    assert "a.mkv, b.mkv, c.mkv" in says and "d.mkv" not in says and "e.txt" not in says and says.endswith("that's in the Trash")
    with db.connect() as c:
        scanner.scan(c, "Cloud")
        listed = [r["path"] for r in c.execute("SELECT path FROM items WHERE path LIKE 'Cloud/GDrive/%%' ORDER BY path")]
    assert listed == ["Cloud/GDrive/d.mkv", "Cloud/GDrive/e.txt"]
    # and the question before it says so, when there is a copy under way
    assert "A copy is running now: a file that's on its way goes to the Trash as far as it has come" in _src("settings.ts")


def test_a_copy_that_goes_on_later_says_what_is_there_only_in_part(films, tmp_path, monkeypatch):
    """After six hours it's the next drive's turn. The next copy puts right what was cut off, so it stays where it is till then."""
    from onenas import cloud
    monkeypatch.setattr(cloud, "COPY_FOR", 0.5)
    with _Copying(tmp_path) as copy:
        assert copy.ends()
    went = _last_copies(films)["GDrive"]
    assert went["ok"] and went["more"] is True and went["part"] == ["a.mkv", "b.mkv", "c.mkv"]
    assert _brought() == ["a.mkv", "b.mkv", "c.mkv", "d.mkv", "e.txt"] and _brought("_to_delete") == []


def test_a_copy_cut_short_by_a_restart_says_so_until_the_next_one_is_through(films, tmp_path):
    """An update in the middle of a copy left up to four halves under the files' own names, and nothing said so until the copy that
    begins again by itself had got to them."""
    from onenas import cloud, db
    with db.connect() as c:                             # what an update leaves: the copy was under way, and its container is gone
        os.makedirs(_full("Cloud/GDrive"), exist_ok=True)
        cloud._into(c, next(r for r in cloud.remotes(c) if r["name"] == "GDrive"))
        db.set_state(c, "cloud_running", "1")
        cloud.cut_short(c)                              # OneNAS has started again: intake.cloud_loop's first steps
        assert json.loads(db.get_state(c, "cloud_into") or "null") is None
    went = _last_copies(films)["GDrive"]
    assert went["cut"] is True and went["ok"] is False and "restarted" in went["error"]
    page = _src("connections.ts")
    assert "st?.cut ?" in page and "a file that was on its way can be here only in part" in page
    (tmp_path / "whole").touch()
    with db.connect() as c:
        cloud.sync_all(c)
    went = _last_copies(films)["GDrive"]
    assert went["ok"] and "cut" not in went and "part" not in went and _is("Cloud/GDrive/a.mkv") == "the first half of a, and the rest"


@pytest.mark.skipif(not LINUX, reason="Linux tells which files a program has open")
def test_a_file_thats_only_read_isnt_one_thats_on_its_way(own, tmp_path):  # noqa: F811
    """rclone reads a file through when its date has changed, to see whether it's still the same: such a one is whole."""
    import subprocess
    from onenas import cloud
    os.makedirs(_full("Cloud"), exist_ok=True)
    with open(_full("Cloud/read.txt"), "w") as h:
        h.write("whole")
    p = subprocess.Popen(["sh", "-c", 'exec 3< "$1/read.txt" 4> "$1/written.txt"; touch "$2/open"; sleep 20', "sh", _full("Cloud"), str(tmp_path)])
    try:
        _wait(lambda: (tmp_path / "open").exists(), "it never began")
        time.sleep(0.05)
        assert cloud._at_files(p) == ["Cloud/written.txt"]
    finally:
        p.kill()
        p.wait()


def _nights(tmp_path, turns, fails):
    """The backup service for that many turns of its loop, a minute each, by a clock of its own that only its waits move.
    Gives the minutes at which it made a copy of the database. `fails` is the script's condition for one that fails."""
    import subprocess
    from test_backups import SCRIPT, _env
    env, at = _env(tmp_path), tmp_path / "clock"
    began = int(time.mktime(time.localtime()[:3] + (10, 0, 0, 0, 0, -1)))           # ten in the morning: midnight is far away
    at.write_text(str(began))
    (tmp_path / "st").mkdir()
    for name, does in {
        "date": f'read -r now < {at}; exec 2>/dev/null; /bin/date -r "$now" "$@" || /bin/date -d "@$now" "$@"',     # the Mac's, and Linux's
        "sleep": f'[ "$1" = 5 ] || exec /bin/sleep 60\nread -r now < {at}; echo $((now + 5)) > {at}; [ $((now + 5)) -lt {began + 60 * turns} ] || kill -9 $PPID',
        "pg_dump": f'read -r now < {at}; m=$(((now - {began}) / 60)); echo $m >> {tmp_path}/dumps\nif {fails}; then echo "No space left on device" >&2; exit 1; fi\n'
                   'while [ $# -gt 0 ]; do [ "$1" = -f ] && { echo dump > "$2"; }; shift; done',
    }.items():
        (tmp_path / "bin" / name).write_text("#!/bin/sh\n" + does + "\n")
        (tmp_path / "bin" / name).chmod(0o755)
    subprocess.run(["sh", SCRIPT], env={**env, "ONCE": "", "BACKUP_VERIFY_DAYS": "0"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=100, start_new_session=True)
    return [int(m) for m in (tmp_path / "dumps").read_text().split()]


def test_a_nightly_backup_that_fails_isnt_made_again_every_minute(tmp_path):
    """With the backup disk full it was, until midnight: more than a thousand whole copies of the database a day, for nothing."""
    dumps = _nights(tmp_path, 80, "true")
    assert len(dumps) == 4 and dumps[:2] == [0, 1] and 16 <= dumps[2] <= 17 and 60 <= dumps[3] - dumps[2] <= 61, dumps
    assert json.loads((tmp_path / "st" / "backup-status.json").read_text())["state"] == "failed"


def test_a_backup_that_can_be_made_again_later_the_same_day_is(tmp_path):
    """Somebody makes room on the disk in the middle of the morning: that night isn't left out."""
    dumps = _nights(tmp_path, 20, "[ $m -lt 5 ]")
    assert len(dumps) == 3 and 16 <= dumps[2] <= 17, dumps
    assert json.loads((tmp_path / "st" / "backup-status.json").read_text())["state"] == "done"
