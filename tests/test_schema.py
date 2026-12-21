"""Schema changes run on every start, so they must work on a new database and on one made by an
older version, and running them twice must change nothing."""
import os
from conftest import ROOT, reset_db


def _cols(c):
    return {r["column_name"] for r in c.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'items'")}


def test_new_database_has_no_source_column():
    reset_db()
    from onenas import db
    db.init(); db.init()
    with db.connect() as c:
        assert "source" not in _cols(c) and "external_url" not in _cols(c)


def test_upgrade_from_an_old_schema_drops_source_and_keeps_files():
    reset_db()
    import psycopg
    from onenas import config, db, scanner
    old = open(os.path.join(ROOT, "tests", "fixtures", "schema_old.sql")).read().replace("{EMBED_DIM}", "768")
    with psycopg.connect(config.DATABASE_URL, autocommit=True) as pc:
        pc.execute(old)
        pc.execute("INSERT INTO items (source, path, name, external_url) VALUES "
                   "('nas', 'Bills/a.pdf', 'a.pdf', NULL), ('paperless', 'Bills/a.pdf', 'a.pdf', 'http://p/1')")
    db.init()
    with db.connect() as c:
        assert "source" not in _cols(c) and "external_url" not in _cols(c)
        rows = c.execute("SELECT path FROM items").fetchall()
        assert [r["path"] for r in rows] == ["Bills/a.pdf"]
        assert c.execute("SELECT value FROM state WHERE key = 'migrated_drop_source_v012'").fetchone()
        # the scanner's upsert works against the new unique key
        c.execute("INSERT INTO items (path, name) VALUES ('Bills/a.pdf', 'a.pdf') ON CONFLICT (path) DO UPDATE SET name = 'b.pdf'")
        assert c.execute("SELECT name FROM items").fetchone()["name"] == "b.pdf"
    db.init()                                             # running it again changes nothing
    with db.connect() as c:
        assert c.execute("SELECT count(*) AS n FROM items").fetchone()["n"] == 1


def test_settings_saved_before_the_rename_keep_working():
    """The password and the "open OneNAS at" address were saved as hub_* before 0.1.0."""
    reset_db()
    import psycopg
    from psycopg.types.json import Jsonb
    from onenas import auth, config, db
    db.init()
    h = auth.hash_password("Correct-Horse-42-Battery")
    with psycopg.connect(config.DATABASE_URL, autocommit=True) as pc:
        pc.execute("DELETE FROM settings WHERE key IN ('password_hash', 'onenas_url')")
        pc.execute("INSERT INTO settings (key, value) VALUES ('hub_password_hash', %s), ('hub_url', %s)",
                   (Jsonb(h), Jsonb("http://nas.local:8484")))
    db.init(); db.init()
    with db.connect() as c:
        keys = {r["key"]: r["value"] for r in c.execute("SELECT key, value FROM settings")}
    assert keys["password_hash"] == h and keys["onenas_url"] == "http://nas.local:8484"
    assert "hub_password_hash" not in keys and "hub_url" not in keys


def test_failed_raw_files_are_retried_once_not_on_every_start():
    reset_db()
    from onenas import db
    db.init()
    with db.connect() as c:
        c.execute("DELETE FROM state WHERE key = 'migrated_raw_v07'")
        c.execute("INSERT INTO items (path, name, ext, status, error) VALUES ('Pics/a.cr3', 'a.cr3', '.cr3', 'error', 'x')")
    db.init()                                                  # first start after the update: retried
    with db.connect() as c:
        assert c.execute("SELECT status FROM items WHERE path = 'Pics/a.cr3'").fetchone()["status"] == "new"
        c.execute("UPDATE items SET status = 'error', error = 'still unreadable' WHERE path = 'Pics/a.cr3'")
    db.init()                                                  # later starts leave it alone
    with db.connect() as c:
        assert c.execute("SELECT status FROM items WHERE path = 'Pics/a.cr3'").fetchone()["status"] == "error"
