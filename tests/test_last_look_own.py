"""What the last look through everything before a release turned up, beside what its readers have in files of their own."""
import pathlib
import re

APP = pathlib.Path(__file__).resolve().parent.parent / "app"


def test_locking_a_folder_says_what_is_gone_for_good():
    """The question before it said that OneNAS forgets what it had indexed. That the tags, reminders and albums people gave
    those files go with it, and don't come back when the folder isn't locked any more, nobody was told."""
    js = (APP / "web/src/browse.ts").read_text()
    asked = js[js.index("  lockFolder:"):js.index("  unlockFolder:")]
    for word in ("tags", "details", "reminders", "albums", "earlier versions", "gone for good", "also if you stop locking"):
        assert word in asked, word
    # and so it is: they hang on the file's row, which locking takes away
    sql = (APP / "onenas/schema.sql").read_text()
    for table in ("album_items", "reminders", "file_versions"):
        assert re.search(rf"CREATE TABLE IF NOT EXISTS {table} \((?:(?!\n\);).)*REFERENCES items\(id\) ON DELETE CASCADE", sql, re.S), table


def test_leaving_a_folder_out_says_so_too():
    js = (APP / "web/src/storage.ts").read_text()
    note = js[js.index("Files already indexed in a folder you leave out"):]
    note = note[:note.index("</p>")]
    for word in ("tags", "reminders", "albums", "gone for good"):
        assert word in note, word


def test_approving_many_asks_first_as_its_option_says():
    """"Approving many at once" stands on "Ask first" as OneNAS comes, and nobody was asked: "Ask are you sure?" stands on "Only
    before deleting or emptying", and answered this question yes unseen. "Approve all" moves up to 5,000 files."""
    from onenas import prefs
    assert prefs.SPEC["review.confirm"][1] is True and prefs.SPEC["ui.confirm"][1] == "deletes"
    review, ui = ((APP / "web/src" / f).read_text() for f in ("review.ts", "prefs.ts"))
    assert 'const rvConfirm = (msg: string) => !pref("review.confirm") || askAnyway(msg);' in review
    assert review.count("if (!rvConfirm(") + review.count("&& !rvConfirm(") == review.count("rvConfirm(") == 4
    # the browser's own question, taken before applyUi puts its own in the way
    assert ui.index("const native = window.confirm.bind(window);") < ui.index("export const askAnyway") < ui.index("window.confirm = ")
    assert 'pref("ui.confirm") === "never" || native(msg)' in ui


def test_what_signs_others_out_or_loses_something_is_asked_first():
    """As OneNAS comes it asks only before something is deleted or emptied, and which questions those are goes by their words
    (prefs.ts, applyUi). These had none of them: the other accounts were signed out, their browsers forgot their offline files,
    a system volume was taken in and what had been drawn on a page was gone, without anybody seeing the question."""
    src = {f: (APP / "web/src" / f).read_text() for f in ("prefs.ts", "security.ts", "storage.ts", "pdf.ts")}
    words = re.compile(re.search(r'how === "deletes" && !/([^/]+)/i\.test', src["prefs.ts"])[1], re.I)
    for name, begins in (("security.ts", "Sign out every other browser and phone?"), ("storage.ts", "look like system volumes"),
                         ("pdf.ts", "Turn the page?"), ("pdf.ts", "Turn these pages?")):
        said = src[name][src[name].index(begins):]
        assert words.search(said[:re.search(r'["`]\)', said).start()]), begins


def test_the_option_for_disk_alerts_says_all_it_turns_off():
    """It was called "The NAS is almost full". Whoever took the tick out, tired of that one, wasn't told of a failing drive either,
    nor of a pool that has lost one, of files that were damaged on the disk, or of many that change at once."""
    label = re.search(r'\["disk", "([^"]+)"\]', (APP / "web/src/connections.ts").read_text())[1]
    for word in ("almost full", "failing", "damaged files", "changed at once"):
        assert word in label, word
    told = (APP / "onenas/notify.py").read_text()
    assert told.count('if "disk" in ev:') >= 4 and '"disk" in config.NOTIFY_EVENTS' in (APP / "onenas/changes.py").read_text()
    readme = (APP.parent / "README.md").read_text()
    assert "Settings → Alerts" not in readme and "Trouble with the disks" in readme          # it moved with the new menus


def test_leaving_a_folder_out_says_that_earlier_versions_go_too():
    """The note named the tags, reminders and albums of its files, not the earlier versions, which go with them (file_versions
    belongs to the row of a file). The README sent people who want to skip a name to a page that's no longer there."""
    page, readme = (APP / "web/src/storage.ts").read_text(), " ".join((APP.parent / "README.md").read_text().split())
    assert "their places in albums and their earlier versions are gone for good then" in page and "their earlier versions are gone for good then" in readme
    assert "Settings → Rules" not in readme and "Settings → General" not in readme


def test_home_says_when_it_could_not_be_loaded():
    """Without a connection, or with one request that failed, Home read as if the NAS were empty: "All caught up", "Nothing in the next
    60 days", "Nothing indexed yet. OneNAS looks for new files every few minutes." Each card says now what kept it from loading."""
    home = (APP / "web/src/home.ts").read_text()
    for card, empty in (("review", "All caught up."), ("due", "Nothing in the next"), ("recent", "Nothing indexed yet.")):
        assert re.search(rf'\.catch\(or<[^(]+>\("{card}", ', home), card
        assert re.search(rf': lost\.{card} \? missing\("{card}"\) : `<div class="hempty">[^`]*{empty}', home), card
    assert '.catch(or<DriveHealth | null>("storage", null))' in home and 'lost.storage && !side ? missing("storage")' in home
    assert 'if (mine("review") && !lost.review) S.pending = g.total;' in home          # and the menu keeps the count it had
