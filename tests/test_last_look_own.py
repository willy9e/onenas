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
