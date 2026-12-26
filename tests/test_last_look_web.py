"""A last look at the web app before 0.27.0, as the people at home use it. The web app has no tests of its own, so what only a
browser runs is pinned here by reading its source (as test_fixes_w2.py does), and whatever it leans on at the NAS is run for real."""
import os
import re

import pytest

from conftest import ROOT, TEST_PASSWORD, client, reset_db

OTHER = "Another-Strong-Pass-88"


def _src(name):
    with open(os.path.join(ROOT, "app", "web", "src", name), encoding="utf-8") as f:
        return f.read()


def _part(src, start, end):
    """The text of one function: from where it starts to where the next thing starts."""
    a = src.index(start)
    return src[a:src.index(end, a + len(start))]


# ---------------------------------------------------------------- questions
def test_whatever_onenas_would_forget_is_asked_about_as_onenas_comes():
    """Which questions are asked is an option, and it comes as “Only before deleting or emptying”: any other is answered yes unseen.
    It goes by the question's words, and three that said what would be lost had none of them. “It's the new USB” pressed for a stick
    that's only away, or a drive's folder given another name, and OneNAS forgot every file there, with its tags, and hadn't asked."""
    how = re.search(r'how === "deletes" && !/(.+)/i\.test\(msg \?\? ""\)\) return true;', _src("prefs.ts"))
    asked = re.compile(how[1], re.I)
    st, sec = _src("storage.ts"), _src("security.ts")
    other = _part(st, "  drvOther: el => ", "\n  }),")
    forgets = _part(st, "function forgets(", "\n}\n").split("return [", 1)[1]
    questions = {
        "another disk in a drive's place": re.search(r"confirm\(`(.+?)`\)", other)[1],
        "a drive taken off the list": re.search(r"`(OneNAS forgets the files on .+?)` : \"\"", forgets)[1],
        "a drive's folder with another name": re.search(r"renamed\.map\(r => `(.+?)`\)", forgets)[1],
        "a drive that's mounted somewhere else": re.search(r"moved\.map\(m => `(.+?)`\)", forgets)[1],
        "a property that isn't in the settings file": re.search(r'properties\.here \? "(.+?)" : ""', _part(sec, "  cfgLoad: () => ", "askPassword"))[1],
    }
    assert [what for what, q in questions.items() if not asked.search(q)] == []


# ---------------------------------------------------------------- Home
def test_home_s_greeting_leaves_the_search_button_free_on_the_narrowest_phone():
    """Since the greeting stands in the top bar, a long day (“Wednesday, September 23”) pushed the squid beside it over the round search
    button on a phone that's 320 wide: a small one, or one set to show everything larger. Without the squid there's room for both."""
    with open(os.path.join(ROOT, "app", "onenas", "static", "app.css"), encoding="utf-8") as f:
        css = f.read()
    narrow = re.search(r"@media \(max-width:(\d+)px\)\{\.hello \.logo\{display:none\}\}", css)
    # the bar's edges, the search button, the two on the right, the gaps between; then the squid with its gap, and the longest day
    needs = 2 * 10 + 36 + (2 * 36 + 8) + 2 * 8 + (34 + 9) + 151
    assert narrow and int(narrow[1]) + 1 >= needs
    assert narrow.start() > css.index(".hello .logo{display:block}")          # or the phone's own rule goes over it


def test_a_recent_search_can_be_pressed_on_home_on_an_iphone():
    """On Home in a narrow window the search box is a round button until it has the focus. Safari doesn't give a pressed link the
    focus, it takes it away: the box shrank under the finger, with its list of recent searches, and the press came to nothing. The
    list can have the focus itself, so the box stays. Left without a press (“Done”, Tab), the list stood there as a strip."""
    assert "b.tabIndex = -1" in _part(_src("search.ts"), "function sugBox()", "\nexport function closeSuggest")
    with open(os.path.join(ROOT, "app", "onenas", "static", "app.css"), encoding="utf-8") as f:
        css = f.read()
    phone = _part(css, "/* phone */", "@media (min-width:821px){.tabbar")
    button = ".top.greets .q:has(input:placeholder-shown):not(:focus-within)"
    assert button + "{width:36px" in phone and button + " .sugbox{display:none}" in phone


# ---------------------------------------------------------------- the menu
def test_a_tab_with_a_long_name_has_it_under_its_icon():
    """What was “Library” is “Movies & books” now. Among a phone's five tabs that takes two lines, and whoever had it there found
    them standing to the left, under an icon that's in the middle."""
    with open(os.path.join(ROOT, "app", "onenas", "static", "app.css"), encoding="utf-8") as f:
        phone = _part(f.read(), "/* phone */", "@media (min-width:821px){.tabbar")
    assert re.search(r"\n  \.tabbar a\{[^}]*text-align:center", phone)


# ---------------------------------------------------------------- Movies & books
def test_read_pressed_twice_opens_one_reader():
    """Both presses waited for the book, and both opened a reader. The second lay over the first with nothing in it, and none of
    its buttons did anything, not even the one that closes it: only loading OneNAS anew helped."""
    shell = _part(_src("reader.ts"), "function shell(", "\nfunction closeReader()")
    assert "closeReader();" in shell and shell.index("closeReader();") < shell.index('createElement("div")')


# ---------------------------------------------------------------- Settings
def test_the_weekly_email_is_sent_to_whoever_ticked_it():
    """Save sends what every box on the page holds, and a box to tick holds “on”, ticked or not: any Save under Connections, and the
    setup's step with the alerts, turned the weekly email on, and taking the tick out and saving never turned it off."""
    boxes = [t for name in ("connections.ts", "settings.ts", "security.ts", "storage.ts", "offfiles.ts", "people.ts")
             for t in re.findall(r"<input[^>]*>", _src(name)) if 'type="checkbox"' in t and "data-k=" in t]
    assert ["weekly_email" in b for b in boxes] == [True]                        # the only one that Save sends
    collect = _part(_src("settings.ts"), "export function wzCollect()", "\n}\n")
    assert 'if (el.type === "checkbox") v = el.checked;' in collect
    reset_db()
    with client(addons=()) as c:
        for on in (True, False):
            assert c.put("/api/settings", json={"weekly_email": on}).json()["values"]["weekly_email"] is on


def test_the_folder_in_the_bucket_is_the_one_that_was_typed():
    """Save sends the boxes that aren't shown too, and of two with one name the last. Copies to a bucket have a folder there, copies to
    another NAS one as well: its box, out of sight and still with the old name in it, was sent after the one that had been typed in."""
    html = _part(_src("security.ts"), "export function offsiteHTML()", "\n}\n")
    bucket, there = html.index('id="offS3"'), html.index('id="offSftp"')
    boxes = lambda part: set(re.findall(r'(?:txt|sec)\("(\w+)"', part))
    nas_only = html[there:html.index('id="offCommon"')]
    both = boxes(html[bucket:there]) & boxes(nas_only)
    assert both == {"offsite_path", "offsite_secret"}
    assert both == set(re.findall(r'\$\{k === "sftp" \? (?:txt|sec)\("(\w+)"', nas_only))


def test_the_setup_says_which_step_skips_names():
    """Drives & folders says where names are skipped wherever they are: “further down”, now that Settings has them on one page. In the
    first-time setup nothing is further down: the same words have to name the step that asks for it."""
    settings, storage = _src("settings.ts"), _src("storage.ts")
    assert re.search(r'SETUP_PARTS[^\n]*organize: \[[^]]*"scanning"', settings) and '["organize", "Organizing"]' in settings
    assert 'use ${parseHash().route === "setup" ? "the Organizing step" : "Scanning, further down"}.' in storage


@pytest.fixture()
def nas(tmp_path, monkeypatch):
    """Signed in as the owner of a NAS with a main folder of its own."""
    reset_db()
    from onenas import config
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    return client(addons=())


def _signin(name):
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


def test_nobodys_private_files_are_left_behind_for_the_others(nas):
    """Settings → People & sharing has a box for where everybody's private folders are, and it moves none: with another folder typed
    there, all accounts found and opened what each had in the one before. The owner was told “Saved”."""
    from onenas import config
    for name in ("Ann", "Bob"):
        assert nas.post("/api/accounts", json={"name": name, "role": "editor", "folders": "", "password": OTHER}).status_code == 200
    finds = lambda who: sorted(f["path"] for f in who.get("/api/search", params={"q": "diary"}).json()["results"])
    empty = nas.put("/api/settings", json={"homes_folder": "Private"})                   # nobody has anything there yet
    assert empty.status_code == 200 and config.HOMES_FOLDER == "Private"
    assert nas.post("/api/fs/upload", params={"path": "Private/Ann", "name": "diary.txt"}, content=b"mine").status_code == 200
    ann, bob = _signin("Ann"), _signin("Bob")
    assert (finds(ann), finds(bob)) == (["Private/Ann/diary.txt"], [])
    file = nas.post("/api/config-backup/export", json={}).json()
    r = nas.put("/api/settings", json={"homes_folder": "People", "trash_days": 12})
    assert finds(bob) == [] and config.HOMES_FOLDER == "Private"
    assert r.status_code == 409 and r.json()["detail"].startswith("Ann has files in Private, and the other accounts could open them there")
    assert nas.get("/api/settings").json()["values"]["trash_days"] != 12                 # as with any value that's refused, nothing was saved
    assert nas.put("/api/settings", json={"homes_folder": "Private"}).status_code == 200                 # what the page sends with every Save
    # done the way it says, everything goes along
    assert nas.post("/api/fs/rename", json={"path": "Private", "name": "People"}).status_code == 200 and config.HOMES_FOLDER == "People"
    assert (finds(ann), finds(bob)) == (["People/Ann/diary.txt"], [])
    # and the settings file from before that doesn't take it back
    assert nas.post("/api/config-backup/preview", json={"file": file}).json()["settings"]["skipped"] == ["homes_folder"]
    assert nas.post("/api/config-backup/restore", json={"file": file, "password": TEST_PASSWORD}).status_code == 200
    assert config.HOMES_FOLDER == "People" and finds(bob) == []
