"""Things seen on the screen (a picture marked as sensitive that stayed sharp where it stood, a switch without its knob, a
shadow with nothing to cast it, a wrong setting refused by a name that's on no page), what's left of a cloud drive's copy
that is ended in the middle of its files, a nightly backup that fails, and small faults of the web app's own pages."""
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


# a stand-in for rclone: four films on their way, of which one is through before it's told to end, beside a file that's whole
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


def _action(page, name):
    """What a button of that page does, up to the next one."""
    src = _src(page)
    at = src.index(f"\n  {name}: ")
    return src[at:re.compile(r"\n  \w+: ").search(src, at + 5).start()]


def test_a_view_saved_in_review_meanwhile_isnt_wiped_by_the_next_one(cl):
    """The saved views are one list for everybody, and a page sent back the list it had when it was opened: what somebody else had
    saved since was gone. And a 31st was left out without a word."""
    src = _src("review.ts")
    change = src[src.index("const changeViews ="):]
    change = change[:change.index("\n});\n")]
    assert "inTurn(" in change and 'method: "PUT", body: how(await api<ReviewView[]>("/api/review/views"))' in change
    assert src.count('"/api/review/views", { method') == 1
    for name in ("rvViewSave", "rvViewDel"):
        assert "await changeViews(now => " in _action("review.ts", name)
    thirty = [{"name": f"View {n}"} for n in range(30)]
    assert cl.put("/api/review/views", json=thirty).json() == thirty
    r = cl.put("/api/review/views", json=[*thirty, {"name": "One more"}])
    assert r.status_code == 400 and "Delete one first" in r.json()["detail"]
    assert cl.get("/api/review/views").json() == thirty


def test_a_restore_that_cant_be_brought_up_says_what_the_way_back_leads_to(monkeypatch):
    """The link to go back stood beside "What was here before an earlier restore is still kept", as if another one were meant."""
    from onenas import movein
    st = {"state": "swapped", "message": "Restored", "items": 3, "tries": movein.STUCK, "error": "relation already exists"}
    monkeypatch.setattr(movein, "status", lambda: dict(st))
    told = movein.shown()
    assert told["state"] == "failed" and told["stuck"] is True and "can't bring it up to date" in told["message"]
    st["tries"] = 0
    assert "stuck" not in movein.shown() and movein.shown()["state"] == "swapped"                        # still at it
    st.update(state="failed", message="The backup can't be read")
    assert "stuck" not in movein.shown()                                                                # nothing was changed: an earlier one is meant
    assert 'st?.state === "done" || settling || st?.stuck ? ' in _src("movein.ts")


def test_duplicates_and_similar_photos_go_on_after_the_last_card():
    """They show the first hundred sets, and the first sixty groups. With the last of those settled the page was empty, under a
    line that said how many are left."""
    dupes, similar = _src("review.ts"), _src("similar.ts")
    assert 'if (dupNow.sets && $maybe("#dgroups") && !$maybe(".dgroup")) await viewDupes();' in dupes
    assert "await dupNext();" in _action("review.ts", "dupResolve")
    # and after "in every set below", beside those that couldn't be moved: but not when none could, or it would go round and round
    assert 'if (n && $maybe("#dgroups") && dupNow.sets > $$(".dgroup").length) await guard(viewDupes);' in _action("review.ts", "dupAuto")
    assert "await simNext();" in _action("similar.ts", "simKeep") and "await simNext(); })" in similar[similar.index("\n  simSkip: "):]
    # the groups that were left for now don't come back at once: they're asked for on top, and taken out
    assert "/api/similar?limit=${Math.min(500, 60 + simLeft.size)}" in similar and "d.groups.filter(g => !simLeft.has(simKey(g)))" in similar


def test_folders_with_the_same_files_keep_up_with_the_sets_below_them():
    """Their numbers stayed as they were when the page was opened, also once nothing was in both any more."""
    src = _src("review.ts")
    again = src[src.index("function pairsAgain("):]
    again = again[:again.index("\n}\n")]
    assert 'if (card.querySelector("button:disabled")) continue;' in again and "card.outerHTML = pairHTML(p);" in again
    assert "card.remove()" not in again                       # nothing moves under a mouse on its way to the next set
    assert "pairsAgain();" in _action("review.ts", "dupResolve") and _action("review.ts", "dupAuto").count("pairsAgain();") == 1


def test_small_faults_of_the_web_apps_pages():
    router, css = _src("router.ts"), _css()
    # the arrow of a folded heading, whose pages are shown all the same while one of them is open
    assert 'class="navgroup ${away ? "shut" : ""}"' in router and "const away = collapsed.has(id) && !its.some(i => i[0] === cur);" in router
    # Live Photos as stills, in a file's details too
    assert 'it.live_id && pref("photos.live")) media = ' in _src("preview.ts")
    # thirty days back from the day it is here, and not from London's
    assert "const back = localDay(new Date(Date.now() - 30 * 864e5));" in _src("drive.ts")
    # Clean-up's bar comes with the first tick
    assert ".cubar[hidden] { display: none; }" in css and css.index(".cubar {") < css.index(".cubar[hidden]")
    # the box a song was added from, and not the one that's open by the time the NAS answers
    pick = _action("music.ts", "plPick")
    assert 'box = el.closest(".modal-bg")' in pick and '$(".modal-bg")' not in pick and pick.count("box?.remove();") == 2
    # one press, one link; and it can be pressed again when it failed
    share = _action("security.ts", "shMake")
    assert share.index("el.disabled = true;") < share.index('"/api/shares"') < share.index(".finally(() => { el.disabled = false; });")
    # "Show older" goes on from the log that was drawn with the rest of Settings
    assert "loads.push(actLoad());" in _src("settings.ts") and "actURL" not in _src("settings.ts")
    load = _src("security.ts")
    load = load[load.index("export async function actLoad("):]
    assert "n = ++actAsked" in load[:400] and "if (n === actAsked) { act.d = d; actShown = n; }" in load[:600]
    # Rename waits for the names of what's typed
    names = _src("rename.ts")
    assert "const refresh = () => { clearTimeout(t); $<HTMLInputElement>(\"#rngo\", bg).disabled = true;" in names and "p !== pat.value" in names
    # a guest who drops a folder isn't sent to look at the network
    with open(os.path.join(ROOT, "app", "onenas", "static", "drop.js"), encoding="utf-8") as h:
        drop = h.read()
    assert "x.onerror = () => (f.size ? f.slice(0, 1) : f).arrayBuffer().then(" in drop and "If it's a folder" in drop


def test_a_hold_says_who_put_it_on(cl):
    """What changed told everybody "You put it on hold." when the owner had: another account read that it had done so itself."""
    from fastapi.testclient import TestClient
    from onenas import api
    assert cl.post("/api/accounts", json={"name": "Ed", "password": "editor-pass-1", "role": "editor"}).status_code == 200
    assert cl.post("/api/changes/hold", json={"on": True}).json()["hold"]["text"] == "You put it on hold."
    assert cl.get("/api/changes").json()["hold"]["text"] == "You put it on hold."
    ed = TestClient(api.app)
    assert ed.post("/api/login", json={"name": "Ed", "password": "editor-pass-1"}).status_code == 200
    assert ed.get("/api/changes").json()["hold"]["text"] == "The owner put it on hold."


def test_work_makes_way_as_long_as_one_of_the_two_loops_waits():
    """Two of the worker's loops wait while somebody uses OneNAS, and went by one flag: the first to stop waiting took it down
    for the other too, and jobs that should have stopped after one batch went on for a quarter of a minute."""
    from onenas import tasks
    with tasks.holding():
        with tasks.holding():
            assert tasks.snapshot()["paused"]
        assert tasks.snapshot()["paused"], "the first to go on said for both that nobody waits"
        done = []
        tasks._idle.pop(("t", "batch"), None)

        def batch():
            done.append(1)
            return 1
        batch.__qualname__ = "batch"
        assert tasks.run_for("thumbs", batch, seconds=5) == 1 and len(done) == 1
    assert not tasks.snapshot()["paused"]
