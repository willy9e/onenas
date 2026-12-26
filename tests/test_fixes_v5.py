"""Fixes to the web app's Drives & folders, cloud drives, Smart features and settings file pages, and to its
password hints. The web app has no tests of its own, so what only a browser runs is pinned here by reading its
source (as test_lighter.py does), and whatever it leans on at the NAS is run for real."""
import os
import re
import time

import pytest

from conftest import ROOT, TEST_PASSWORD, client, reset_db

T7 = "/mnt/@usb/sdc1"


def _src(name):
    with open(os.path.join(ROOT, "app", "web", "src", name)) as f:
        return f.read()


def _part(src, start, end):
    """The text of one function: from where it starts to where the next thing starts."""
    a = src.index(start)
    return src[a:src.index(end, a + len(start))]


@pytest.fixture()
def nas(tmp_path, monkeypatch):
    """Signed in as the owner of a NAS with folders of its own. Its main folder is on /volume1."""
    reset_db()
    from onenas import config, storage
    (tmp_path / "files").mkdir()
    (tmp_path / "state" / "storage").mkdir(parents=True)
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path / "files"))
    monkeypatch.setattr(config, "EXCLUDE_FOLDERS", [])
    for k in ("MUSIC_FOLDER", "MEANING_SEARCH"):
        monkeypatch.setattr(config, k, getattr(config, k))        # saved by a test here: put back afterwards
    monkeypatch.setattr(storage, "STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("NAS_ROOT", "/volume1/homes/me")
    (tmp_path / "state" / "storage" / "checked").write_text("2026-12-24T09:00:00Z")
    _mounted()
    return client(addons=())


def _mounted(*paths):
    """What the NAS has mounted right now besides /volume1, as health.sh writes it down: a drive at each of these."""
    from onenas import storage
    lines = ["22 1 179:1 / / rw,relatime - ext4 /dev/mmcblk0p1 rw", "40 22 0:37 / /volume1 rw,relatime - btrfs /dev/mapper/vg1-volume_1 rw"]
    lines += [f"{50 + n} 22 8:{33 + 16 * n} / {p} rw,relatime - exfat /dev/disk/by-id/usb-{n} rw" for n, p in enumerate(paths)]
    with open(os.path.join(storage.STATE_DIR, "storage", "mountinfo"), "w") as f:
        f.write("\n".join(lines) + "\n")


# ---------------------------------------------------------------- Drives & folders
def test_save_leaves_a_drive_thats_unplugged_on_the_list(nas):
    """Save sends the list of volumes it reads from the table's rows. A drive that was unplugged had none, so saving
    anything on the page took it off the list, and OneNAS forgot its files with their tags, without a word."""
    _mounted(T7)
    assert nas.post("/api/storage/drives", json={"drives": [{"path": T7, "name": "T7"}]}).status_code == 200
    _mounted()
    d = nas.get("/api/storage").json()          # still on the NAS's list, and none of its volumes: what the row is made from
    assert d["drives"] == [{"path": T7, "name": "T7"}] and [v["path"] for v in d["volumes"]] == ["/volume1"]

    html = _part(_src("storage.ts"), "export function drivesHTML()", "\n}\n")
    away = re.search(r"st\.drives\.filter\(d => !st\.volumes\.some\(v => v\.path === d\.path\)\)\.map\(d => `(<tr>.*?</tr>)`\)", html, re.S)
    assert away, "no row for a drive that's on the list and not among the volumes"
    box, name = re.search(r'<input type="checkbox"[^>]*>', away[1])[0], re.search(r"<input data-drvname=[^>]*>", away[1])[0]
    assert 'data-drv="${esc(d.path)}"' in box and " checked" in box                           # read as the other rows are
    # under the name it has: the NAS takes no other for a drive that isn't there. Not `disabled`, which the tick beside it switches
    assert 'data-drvname="${esc(d.path)}"' in name and 'value="${esc(d.name)}"' in name and " readonly" in name and "disabled" not in name
    assert "not connected" in away[1]
    assert re.search(r"<tbody>\$\{rows \+ away \|\|", html)                                     # and it's in the table


def test_save_leaves_the_folders_to_leave_out_when_the_drives_cant_be_read(nas):
    """Like the drive above: when the NAS couldn't say which drives it has, the box was drawn empty, and Save emptied
    the list on the NAS with it. The settings the page has loaded anyway say what's on it."""
    assert nas.put("/api/settings", json={"exclude_folders": ["Backups/Old laptop"]}).status_code == 200
    assert nas.get("/api/settings").json()["values"]["exclude_folders"] == nas.get("/api/storage").json()["exclude_folders"] == ["Backups/Old laptop"]
    html = _part(_src("storage.ts"), "export function drivesHTML()", "\n}\n")
    assert "st?.exclude_folders ?? S.st?.values.exclude_folders ?? []" in html
    assert html.count("st?.exclude_folders") == 1                                             # the box and the folders to tap go by the same list


def test_the_page_asks_before_onenas_forgets_a_volumes_files(nas):
    """Unticking a volume, or typing another name for its folder, went through at once, and with it OneNAS forgot every
    file under the old name, tags and all. The page asks first now, by the NAS's own rule: the folders' names."""
    from onenas import db

    def after(*drives):
        assert nas.post("/api/storage/drives", json={"drives": [{"path": p, "name": n} for p, n in drives]}).status_code == 200
        with db.connect() as c:
            return [r["path"] for r in c.execute("SELECT path FROM items ORDER BY path")]

    again = "/mnt/@usb/sdd1"
    _mounted(T7, again)
    after((T7, "T7"))
    with db.connect() as c:
        c.execute("INSERT INTO items (path, name, size, status, tags) VALUES ('T7/a.jpg', 'a.jpg', 1, 'done', '{family}')")
    assert after((again, "T7")) == ["T7/a.jpg"]            # the same stick, plugged in again and mounted elsewhere: it keeps its files
    assert after((again, "Films")) == []                   # another name: they're forgotten there and then

    s = _src("storage.ts")
    asks = _part(s, "function forgets(", "\n}\n")
    assert "want.some(w => w.path === d.path || w.name === d.name)" in asks            # off the list
    assert "now.name !== d.name" in asks                                              # still on it, under another name
    assert "OneNAS forgets the files on " in asks and "are read in again as " in asks  # and it says what that means
    send = _part(s, "async function applyDrives(", "\n}\n")
    assert re.search(r"const (\w+) = forgets\(want\);\s+if \(\1 && !confirm\(\1\)\) return;", send)
    assert send.index("forgets(want)") < send.index('api("/api/storage/drives"')      # before anything is sent


def test_a_stick_thats_mounted_somewhere_else_can_have_its_folder_back(nas):
    """A stick is often mounted somewhere else when it's plugged in again. Its old place is a row of the table too now, so
    ticking the new one sent the folder's name twice, and the NAS refused the list till the old one was unticked. The
    page leaves the old one off by itself. It asks first: another drive with the same label looks just like that."""
    from onenas import db
    old, new = {"path": T7, "name": "T7"}, {"path": "/mnt/@usb/sdd1", "name": "T7"}
    _mounted(T7)
    assert nas.post("/api/storage/drives", json={"drives": [old]}).status_code == 200
    with db.connect() as c:
        c.execute("INSERT INTO items (path, name, size, status, tags) VALUES ('T7/a.jpg', 'a.jpg', 1, 'done', '{family}')")
    _mounted(new["path"])
    assert nas.post("/api/storage/drives", json={"drives": [new, old]}).status_code == 400      # the table with both of them ticked
    assert nas.post("/api/storage/drives", json={"drives": [new]}).status_code == 200
    with db.connect() as c:
        assert [r["tags"] for r in c.execute("SELECT tags FROM items WHERE path = 'T7/a.jpg'")] == [["family"]]

    s = _src("storage.ts")
    ticked = _part(s, "function chosen()", "\n}\n")
    assert "away: !!n?.readOnly" in ticked                                    # as drivesHTML draws the ones that aren't connected, and no other
    assert s.count(" readonly ") == 1
    assert "all.filter(d => !d.away || !all.some(o => !o.away && o.name === d.name))" in ticked
    assert "Is ${m.to} the drive that was at ${m.path}?" in _part(s, "function forgets(", "\n}\n")


def test_a_page_thats_still_open_doesnt_take_off_a_volume_added_somewhere_else(nas):
    """The page sends the whole list, as it has it. A volume that was added since the page was opened, with the iPhone app or
    in another window, isn't in that: any change made here took it off again, and OneNAS forgot its files. Nothing was
    asked either, because the page went by its own old list."""
    from onenas import db
    camera = "/mnt/@usb/sdd1"

    def send(*drives):
        assert nas.post("/api/storage/drives", json={"drives": [{"path": p, "name": n} for p, n in drives]}).status_code == 200

    _mounted(T7, camera)
    send((T7, "T7"))
    page = nas.get("/api/storage").json()["drives"]                            # what the table is drawn from
    send((T7, "T7"), (camera, "Camera"))
    with db.connect() as c:
        c.execute("INSERT INTO items (path, name, size, status, tags) VALUES ('Camera/p.jpg', 'p.jpg', 1, 'done', '{trip}')")
    assert nas.get("/api/storage").json()["drives"] != page                    # so the page can tell, if it looks before it sends
    send((T7, "Films"))                                                        # its change to T7, sent without looking
    with db.connect() as c:
        assert c.execute("SELECT count(*) AS n FROM items").fetchone()["n"] == 0

    s = _src("storage.ts")
    draws = _part(s, "export function drivesHTML()", "\n}\n")
    assert draws.index('id="exclf"') < draws.index("drawn = st.drives;") < draws.index('<table id="drvtable"') and s.count("drawn = ") == 1
    assert "!same(want, drawn)" in _part(s, "export async function saveDrivesIfChanged()", "\n}\n")
    asks = _part(s, "function forgets(", "\n}\n")
    assert "S.stor" not in asks and "drawn.filter(" in asks                    # what's asked and what's looked at are the same list
    look, send_it = _part(s, "async function applyDrives(", "\n}\n").split('await api("/api/storage/drives"')
    look = look[look.index("forgets(want)"):]                                  # last of all: a question can stay open for an hour
    assert 'const now = await api<Storage>("/api/storage");' in look and "!same(now.drives, drawn)" in look
    assert re.search(r"S\.stor = now; redraw\(\);\s+throw new Error\(", look) and "drives: want" in send_it


def test_a_page_opened_while_the_drives_are_being_applied_waits_for_them(nas):
    """"This page reloads by itself", said the note. Only the tab that pressed the button did: one opened or reloaded
    meanwhile never looked again, and the one that did reloaded after five minutes with nothing changed."""
    _mounted(T7)
    assert nas.post("/api/storage/drives", json={"drives": [{"path": T7, "name": "T7"}]}).status_code == 200
    assert nas.get("/api/storage").json()["pending"] is True      # what a page that's opened now is told, whoever made the choice

    s = _src("storage.ts")
    load = _part(s, "export async function loadStorage()", "\n}\n")          # every way onto the page goes through this
    assert re.search(r"if \(S\.stor\?\.pending && .*S\.stor\.updater && !wait && !ranOut\) waitForRestart\(\);", load)
    look = _part(s, "function waitForRestart()", "\n}\n")
    assert "clearInterval(wait);" in look and "wait !== mine" in look          # one wait at a time, and it ends once
    # it reloads when the drives are ready, and only then: a page that reloaded after a wait that ran out would begin another, for ever
    done, ran_out = look.split("ranOut = true;")
    assert s.count("location.reload()") == 1 and "location.reload()" in done and "!st.pending" in done
    assert '$maybe("#drvwait")' in ran_out                                    # the note says it's taking long, where it is
    assert 'id="drvwait"' in _part(s, "export function drivesHTML()", "\n}\n") and "It's taking longer than it should." in s


def test_the_drives_page_is_drawn_again_without_losing_whats_typed():
    """After "Index the ticked volumes" the page stayed as it was: no word that OneNAS restarts, and "Not indexed" on the
    volume just added. And wherever it was drawn again, or reloaded when the drives were ready, whatever was ticked or typed
    and not saved yet was gone. "Look again" drew it six seconds later, over whatever page was open by then."""
    s = _src("storage.ts")
    again = _part(s, "function redraw()", "\n}\n")
    assert 'const was = $maybe<HTMLTextAreaElement>("#exclf")' in again and "if (!was) return;" in again     # only this page has that box
    assert 'drawPart("drives", drivesHTML);' in again and "replaceWith(was)" in again
    # ticks and folder names go into the new table, but no other name for a drive that isn't connected any more
    assert re.search(r"mine = touched\(\).*drivesHTML\).*now\.checked = i\.checked; nameGoesWith\(now\);.*!now\.readOnly\) now\.value = i\.value;", again, re.S)
    assert "touched().length > 0" in _part(s, "const typed = ", "\n")          # so the wait's end below doesn't reload over them
    assert s.count("drivesHTML)") == 1 and ".innerHTML = drivesHTML" not in s   # and nothing else draws it
    assert _part(s, "async function applyDrives(", "\n}\n").rstrip().endswith("redraw();")
    for act in ("drvSys", "drvRefresh"):
        assert "redraw();" in _part(s, f"  {act}: ", "\n"), act
    ready = _part(s, "function waitForRestart()", "\n}\n").split("ranOut = true;")[0]
    assert re.search(r"if \(typed\(\)\) redraw\(\);\s+else if \(\$maybe\(\"#exclf\"\)\) location\.reload\(\);", ready)
    # settings.ts puts the page in one of two places, and draws it again there (drawPart)
    st = _src("settings.ts")
    assert 'id="ws-${p}"' in st and 'id="wz"' in st
    part = _part(st, "export function drawPart(", "\n}\n")
    assert "$maybe(`#ws-${k}`)" in part and '$maybe("#wz")' in part and "if (!box) return;" in part


# ---------------------------------------------------------------- cloud drives, and the other tests on that page
def test_a_cloud_drive_shows_once_its_added_however_its_test_goes(nas):
    """Adding a cloud drive adds it and then tests it. When the test's answer never came (an error page, a dropped
    connection), "Checking…" stayed, the form was still filled in and the new drive wasn't in the list. "Checking…"
    stayed too when the drive itself was refused."""
    drive = {"name": "GDrive", "type": "drive", "token": '{"access_token": "abc", "token_type": "Bearer", "refresh_token": "r", "expiry": "2027-01-01T00:00:00Z"}'}
    r = nas.post("/api/cloud", json={**drive, "token": "nope"})
    assert r.status_code == 400 and r.json()["detail"]                        # refused, in words: nothing was added
    assert nas.get("/api/connections").json()["cloud"] == []
    assert nas.post("/api/cloud", json=drive).status_code == 200
    assert [d["name"] for d in nas.get("/api/connections").json()["cloud"]] == ["GDrive"]      # it's there before any test
    assert nas.post("/api/cloud", json=drive).status_code == 400              # so Add, pressed once more, only says it's there already

    add = _part(_src("settings.ts"), "  cloudAdd: ", "\n  cloudRemove: ")
    posted, tested = add.split("/test`", 1)
    assert re.search(r'try \{ await api\("/api/cloud", .*\}\s*catch \(e\) \{ msg\.innerHTML = ""; throw e; \}', posted, re.S)
    assert tested.startswith(', { method: "POST" }).catch(failed);')
    assert 'api<ConnectionsState>("/api/connections").catch(() => null)' in tested and "Added. Reload the page to see it." in tested
    assert "if (msg.isConnected)" in tested                                   # a test can take a minute: another page may be open by then


def test_a_connection_test_that_cant_be_asked_for_says_so_where_its_answer_goes(nas):
    """The same next door: "Testing…" and "Sending…" stayed beside the button for good when the NAS refused the test itself."""
    for path in ("/api/notify/test", "/api/transcribe/test"):                  # nothing filled in yet
        r = nas.post(path, json={})
        assert r.status_code == 400 and r.json()["detail"].endswith("first."), path
    s = _src("connections.ts")
    assert "export const failed = (e: unknown): TestResult => ({ ok: false, message: errText(e) });" in s
    acts = s[s.index("export const actions = {"):]
    asked = re.findall(r"…[^`']*</span>';\s+(const t = await api<TestResult>\(.*)", acts)
    assert len(asked) == 4 and all(".catch(failed);" in a for a in asked), asked       # email, Immich, notifications, speech to text
    # Some take a minute. With another page open by then, "Cannot set properties of null" came up in place of the answer
    says = _part(s, "const answer = (t: TestResult, where: string)", "\n};\n")
    assert "if (at) at.innerHTML = " in says and "else toast(" in says
    assert acts.count("answer(t, \"#") == 4 and ".innerHTML = t.ok" not in acts
    # and "Looking…" on the same page, which finds Immich on the NAS
    look = _part(_src("search.ts"), "  detect: ", "\n  more: ")
    assert '.catch((e: unknown) => { msg.textContent = ""; throw e; })' in look and "if (!msg.isConnected) return;" in look


def test_the_line_about_system_volumes_says_whether_theyre_shown():
    """ "Advanced: 3 system volumes not shown" stayed as it was after "Show them in the list anyway"."""
    src = _src("storage.ts")
    line = _part(src, "<summary>Advanced: ", "</summary>")
    assert "system volume" in line and '${showSys ? "shown in the list" : "not shown"}' in line, line
    assert "showSys ?" in _part(src, 'data-act="drvSys">', "</button>")           # as the button under it does


# ---------------------------------------------------------------- the settings file
def test_loading_a_settings_file_says_what_happens_to_whats_here(nas):
    """The first choice read "Add what's missing, keep what's here", and every setting in the file still went over the
    one on this NAS. That's meant: on a rebuilt NAS the set-up steps have saved nearly every setting already, so keeping
    those would load almost nothing. It's the words that promised more than happens."""
    from onenas import db

    def place(seconds):
        with db.connect() as c:
            c.execute("""INSERT INTO listen_progress (who, item_id, position, duration) SELECT 'owner', id, %s, 4000 FROM items WHERE path = 'Books/a.m4b'
                         ON CONFLICT (who, item_id) DO UPDATE SET position = EXCLUDED.position""", (seconds,))

    with db.connect() as c:
        c.execute("INSERT INTO items (path, name, ext, status) VALUES ('Books/a.m4b', 'a.m4b', '.m4b', 'done')")
    nas.put("/api/settings", json={"music_folder": "Tunes"})
    place(120)
    text = nas.post("/api/config-backup/export", json={}).text
    for replace in (False, True):
        nas.put("/api/settings", json={"music_folder": "Elsewhere"})
        place(900)
        body = {"file": text, "replace": replace}
        p = nas.post("/api/config-backup/preview", json=body).json()
        assert "music_folder" in p["settings"]["change"] and p["play_positions"] == {"in_file": 1}
        assert nas.post("/api/config-backup/restore", json={**body, "password": TEST_PASSWORD}).status_code == 200
        assert nas.get("/api/settings").json()["values"]["music_folder"] == "Tunes"       # the file's, whichever is chosen
        with db.connect() as c:                                                           # and the place here stays, whichever is
            assert c.execute("SELECT position FROM listen_progress").fetchone()["position"] == 900

    page = _part(_src("security.ts"), "export async function cfgPreview()", "\n}\n")
    assert "keep what's here" not in page
    assert "Add the file's rules, searches, properties and playlists to the ones here</label>" in page
    assert re.search(r"\$\{p\.settings\.in_file \? `<div [^>]*>Settings come from the file either way\.</div>` : \"\"\}", page)
    assert """c.replace && k !== "play_positions" ? "replace what's here" : "added if missing\"""" in page


DUCK = "\U0001F986"          # one character to the NAS; JavaScript's .length says two


def test_a_passphrase_of_emoji_is_counted_as_the_nas_counts_it(nas):
    """Four to seven emoji passed the page's own "at least 8 characters", so the OneNAS password was asked for and
    typed, and only then did the NAS refuse the passphrase."""
    def export(phrase):
        return nas.post("/api/config-backup/export", json={"passphrase": phrase, "password": TEST_PASSWORD})
    r = export(DUCK * 7)
    assert r.status_code == 400 and r.json()["detail"] == "Use a passphrase of at least 8 characters"
    assert export(DUCK * 8).status_code == 200
    page = _part(_src("security.ts"), "  cfgExport: ", "\n  cfgPick: ")
    assert "if ([...p1].length < 8) { toast(" in page and "p1.length" not in page


def test_the_first_passwords_hint_counts_characters_as_the_nas_does():
    """Eight emoji were "Looks good" while the first password was typed (sixteen to a browser), and Create password
    was then refused by the NAS for being too short."""
    from onenas import auth
    emoji = [chr(ord(DUCK) + n) for n in range(16)]                        # all different: only the length is in question
    with pytest.raises(auth.PasswordError, match="at least 12 characters"):
        auth.check_strength("".join(emoji[:8]))
    with pytest.raises(auth.PasswordError, match="Mix upper and lower case"):
        auth.check_strength("".join(emoji[:12]))
    auth.check_strength("".join(emoji))
    hint = _part(_src("login.ts"), "  const weak = (p: string)", 'field("n1").oninput')
    assert "const n = [...p].length;" in hint and "p.length" not in hint
    assert "n < 12 ? `${12 - n} more character(s)`" in hint and "n < 16 && " in hint


# ---------------------------------------------------------------- Smart features
def test_an_old_error_isnt_shown_beside_a_smart_feature_thats_on(nas, tmp_path, monkeypatch):
    """The NAS keeps why the last Turn on failed until the next one. The model can come another way meanwhile (the AI
    add-on fetches the same one), and "Couldn't download it" then stayed in red beside a feature that says On."""
    from onenas import meaning

    def no_internet():
        raise OSError("no internet")

    for k, v in meaning._get.items():
        monkeypatch.setitem(meaning._get, k, v)                   # put back afterwards
    monkeypatch.setenv("MEANING_MODEL", str(tmp_path))
    monkeypatch.setattr(meaning, "download", no_internet)
    nas.put("/api/settings", json={"meaning_search": True})       # on, without its model yet: as a settings file brings it
    assert nas.post("/api/meaning/setup").status_code == 200
    for _ in range(100):
        m = nas.get("/api/meaning").json()
        if not m["downloading"]:
            break
        time.sleep(0.02)
    assert m["on"] and not m["ready"] and m["error"] == "Couldn't download it: no internet"      # now it's worth saying
    for _, name, size, _ in meaning.FILES.values():
        with open(tmp_path / name, "wb") as f:
            f.truncate(size)
    m = nas.get("/api/meaning").json()
    assert m["on"] and m["ready"] and m["error"]                  # it works, and the error is still there

    row = _part(_src("settings.ts"), "  const row = (d: Smart | null", "  box.innerHTML = ")
    assert '${d.error && !(d.ready && d.on) ? ` <span class="err">${esc(d.error)}</span>` : ""}' in row, row
    assert ': d.ready && d.on ? `<span class="chip">On' in row    # the same two that make it say On
