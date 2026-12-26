"""What turned up when everything was tried together: an update from the released version on a NAS that has been in use."""
import os
from datetime import datetime, timezone

import pytest

from conftest import client, reset_db


@pytest.fixture()
def cl():
    reset_db()
    yield client(addons=())


def _item(path):
    return {"id": 1, "path": path, "name": os.path.basename(path), "mtime": datetime(2026, 5, 1, tzinfo=timezone.utc)}


BOOK = {"Artist": "Jonah Reyes", "Album": "Small Hours at Sea", "Title": "Chapter 1", "Track": "1"}


def test_an_audiobook_isnt_suggested_for_the_music_folder(cl, monkeypatch):
    """A book that is read aloud has an author and a title where a song has an artist and an album. The Library
    shows it as an audiobook where it is; filing it under Music would take it out of there."""
    from onenas import config, db, music
    # in a folder the Library takes for audiobooks by its name, whatever the file's kind
    for path in ("Audiobooks/Jonah Reyes/Small Hours at Sea/01 Chapter 1.mp3", "Audiobooks/Small Hours at Sea.m4b",
                 "Media/audio books/Small Hours at Sea/01.mp3", "Audio-Books/x.flac"):
        assert music.target(_item(path), BOOK) is None, path
    # an .m4b is an audiobook wherever it is
    assert music.target(_item("Downloads/Small Hours at Sea.m4b"), BOOK) is None
    # a song with the same kind of tags, anywhere else, is still filed
    folder, name, conf, _ = music.target(_item("Downloads/01 Chapter 1.mp3"), BOOK)
    assert (folder, name) == ("Music/Jonah Reyes/Small Hours at Sea", "01 Chapter 1.mp3") and conf >= 0.9
    # with the audiobook folders chosen in Settings, those count and the usual names no longer do: as in the Library
    monkeypatch.setattr(config, "AUDIOBOOK_FOLDERS", ["Read aloud"])
    assert music.target(_item("Read aloud/Jonah Reyes/01.mp3"), BOOK) is None
    assert music.target(_item("Read aloud 2/Jonah Reyes/01.mp3"), BOOK) is not None
    assert music.target(_item("Audiobooks/Jonah Reyes/01.mp3"), BOOK) is not None
    # and nothing is written to Review for one
    monkeypatch.setattr(config, "AUDIOBOOK_FOLDERS", [])
    with db.connect() as c:
        iid = c.execute("INSERT INTO items (path, name, ext, size, status) VALUES ('Audiobooks/Book/01.mp3', '01.mp3', '.mp3', 10, 'done') RETURNING id").fetchone()["id"]
        it = c.execute("SELECT id, path, name, mtime FROM items WHERE id = %s", (iid,)).fetchone()
        assert music.suggest(c, it, BOOK) is None
        assert c.execute("SELECT count(*) AS n FROM suggestions").fetchone()["n"] == 0


def test_suggestions_made_for_audiobooks_before_are_taken_out_of_review(cl, monkeypatch):
    """A NAS that was in use has them waiting in Review, where "Approve all" would still move the books. The first scan
    after the update takes out those that still wait, and only those: songs' suggestions, the AI's suggestion for the
    same audiobook and everything already decided stay."""
    from onenas import config, db, music, scanner
    rows = [("Audiobooks/Book/01.mp3", "Music/Jonah Reyes/Book/01.mp3", music.TAGS + "artist Jonah Reyes, album Book", "pending"),
            ("Audiobooks/Loose.mp3", "Audio/Recordings/2026/Loose.mp3", music.UNTAGGED, "pending"),
            ("Downloads/Book.m4b", "Music/Jonah Reyes/Book/Book.m4b", music.TAGS + "artist Jonah Reyes, album Book", "pending"),
            ("Downloads/Song.mp3", "Music/Mira Vale/Small Hours/Song.mp3", music.TAGS + "artist Mira Vale, album Small Hours", "pending"),
            ("Audiobooks/Other.mp3", "Audiobooks/Jonah Reyes/Other.mp3", "An audiobook by Jonah Reyes", "pending"),
            ("Audiobooks/Old/01.mp3", "Music/Jonah Reyes/Old/01.mp3", music.TAGS + "artist Jonah Reyes, album Old", "rejected"),
            ("Read aloud/Tale.mp3", "Music/Jonah Reyes/Tale/Tale.mp3", music.TAGS + "artist Jonah Reyes, album Tale", "pending")]
    with db.connect() as c:
        for src, to, why, status in rows:
            os.makedirs(os.path.dirname(os.path.join(config.DATA_ROOT, src)), exist_ok=True)
            open(os.path.join(config.DATA_ROOT, src), "wb").write(b"x" * 64)
            iid = c.execute("INSERT INTO items (path, name, ext, size, status, seen_at) VALUES (%s, %s, %s, 64, 'done', now()) RETURNING id",
                            (src, os.path.basename(src), os.path.splitext(src)[1])).fetchone()["id"]
            c.execute("INSERT INTO suggestions (item_id, from_path, to_path, reason, confidence, status) VALUES (%s, %s, %s, %s, 0.95, %s)", (iid, src, to, why, status))
        left = lambda: sorted(r["from_path"] for r in c.execute("SELECT from_path FROM suggestions"))
        scanner.scan(c)
        assert left() == ["Audiobooks/Old/01.mp3", "Audiobooks/Other.mp3", "Downloads/Song.mp3", "Read aloud/Tale.mp3"]
        # once: a suggestion somebody makes for an audiobook later isn't swept away at every scan
        c.execute("INSERT INTO suggestions (item_id, from_path, to_path, reason, confidence) SELECT id, path, 'Music/x.mp3', %s, 0.9 FROM items WHERE path = 'Audiobooks/Loose.mp3'",
                  (music.TAGS + "by hand",))
        scanner.scan(c)
        assert "Audiobooks/Loose.mp3" in left()
        # and again when the audiobook folders are chosen in Settings: what's in them now is left alone too
        monkeypatch.setattr(config, "AUDIOBOOK_FOLDERS", ["Read aloud"])
        scanner.scan(c)
        assert "Read aloud/Tale.mp3" not in left() and "Downloads/Song.mp3" in left()


def test_the_library_and_the_music_organizer_agree_on_what_an_audiobook_is(cl, monkeypatch):
    """One rule: what the Library lists as an audiobook is what the organizer leaves alone."""
    from onenas import config, db, library
    paths = ["Audiobooks/A/01.mp3", "audio_books/b.m4a", "Stuff/Audio Books/c.ogg", "Downloads/d.m4b", "Downloads/e.mp3", "Music/f.mp3",
             "My Audiobooks/g.mp3", "Audiobooks.old/h.mp3", "Read aloud/i.mp3"]
    for chosen in ([], ["Read aloud"]):
        monkeypatch.setattr(config, "AUDIOBOOK_FOLDERS", chosen)
        with db.connect() as c:
            c.execute("DELETE FROM items")
            for p in paths:
                c.execute("INSERT INTO items (path, name, ext, size, status) VALUES (%s, %s, %s, 10, 'done')", (p, os.path.basename(p), os.path.splitext(p)[1]))
            where, args = library._where()
            listed = {r["path"] for r in c.execute(f"SELECT i.path FROM items i WHERE ({where}) = 'audiobook'", args)}
        assert listed == {p for p in paths if library.is_audiobook(p)}, chosen
