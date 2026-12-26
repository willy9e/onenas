import logging
import secrets
import threading
import time
from pathlib import Path
from typing import Any

import psycopg
from pgvector.psycopg import register_vector
from psycopg.rows import DictRow, dict_row
from psycopg.types.json import Jsonb

from . import config

log = logging.getLogger("onenas.db")

PLACEHOLDER_PASSWORDS = {"change-me", "changeme", "password"}


def check_password():
    """Refuse to run with the example database password from .env.example."""
    from urllib.parse import unquote, urlsplit
    pw = unquote(urlsplit(config.DATABASE_URL).password or "")
    if pw.lower() in PLACEHOLDER_PASSWORDS:
        raise SystemExit(
            "DB_PASSWORD in .env is still the example value. Set it to a long random value, for example "
            "the output of: openssl rand -hex 32. If the database was already created with the example "
            "password, change it there too: docker compose exec db psql -U <DB_USER> -c "
            "\"ALTER USER <DB_USER> PASSWORD '<the new value>'\"")


def init():
    """Create the schema (safe to run every start)."""
    check_password()
    sql = (Path(__file__).parent / "schema.sql").read_text()
    sql = sql.replace("{EMBED_DIM}", str(config.EMBED_DIM))
    with psycopg.connect(config.DATABASE_URL, autocommit=True) as conn:
        # One container at a time: the pages, the worker and the inbox all do this when they start, and on a
        # new database two of them making the same thing at once fails ("already exists") and the loser
        # starts over. The lock goes when this connection closes.
        conn.execute("SELECT pg_advisory_lock(770231)")
        conn.execute(sql)
        # Signing key for login sessions (created once)
        conn.execute("INSERT INTO settings (key, value) VALUES ('secret_key', %s) ON CONFLICT DO NOTHING",
                     (Jsonb(secrets.token_hex(32)),))
        # Private links for the calendar feed and Home Assistant (can be changed in Settings)
        for key in ("calendar_token", "ha_token"):
            conn.execute("INSERT INTO settings (key, value) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                         (key, Jsonb(secrets.token_urlsafe(24))))
        # The update source used to be a web setting; it's .env-only now, so drop any saved value
        conn.execute("DELETE FROM settings WHERE key IN ('update_repo', 'update_branch')")
        conn.execute("DELETE FROM state WHERE key = 'ollama_ok'")          # called ai_ok since 0.23.1
        # Settings saved under their names from before 0.1.0 (when the code was called "hub")
        for old, new in (("hub_password_hash", "password_hash"), ("hub_url", "onenas_url")):
            conn.execute("INSERT INTO settings (key, value, updated_at) SELECT %s, value, updated_at FROM settings "
                         "WHERE key = %s ON CONFLICT (key) DO NOTHING", (new, old))
            conn.execute("DELETE FROM settings WHERE key = %s", (old,))
        from . import accounts
        rows: Any = dict_row                # (the type of a connection says which rows it was made for)
        conn.row_factory = rows
        accounts.reconcile(conn)            # what an older OneNAS made or changed of the accounts


def delete_many(conn, table: str, where: str, params: tuple | list = (), size: int = 5000) -> int:
    """Delete what matches, a few thousand rows at a time: one statement for a million rows keeps the
    database busy for minutes, holds its log open and makes everything else wait. The rows are found
    once, then removed by id. After a big one the table is tidied, so the space is used again."""
    assert table in ("items", "file_events")
    ids = [r["id"] if isinstance(r, dict) else r[0] for r in conn.execute(f"SELECT id FROM {table} WHERE {where}", params).fetchall()]
    for i in range(0, len(ids), size):
        conn.execute(f"DELETE FROM {table} WHERE id = ANY(%s)", (ids[i:i + size],))
        if i and i % (size * 20) == 0:
            time.sleep(0.2)             # room for the page someone has open
    if len(ids) >= 50000 and conn.autocommit:
        try:
            conn.execute(f"VACUUM (ANALYZE) {table}")
        except psycopg.Error as e:
            log.info("couldn't tidy %s after removing %d rows: %s", table, len(ids), e)
    return len(ids)


def _open() -> psycopg.Connection[DictRow]:
    conn = psycopg.connect(config.DATABASE_URL, autocommit=True, row_factory=dict_row)
    register_vector(conn)
    return conn


# The web container reuses connections from a pool (use_pool(), called when the web app starts)
# instead of opening one for each request: opening one costs about as much as the queries of a
# typical page. The worker and intake keep their own long-lived connections and don't use it.
_pool = None
_pool_wanted = False
_pool_lock = threading.Lock()


def want_pool() -> None:
    """Use the pool in this process (the web app); it opens on the first connect()."""
    global _pool_wanted
    _pool_wanted = True


def use_pool(size: int = 16) -> None:
    global _pool
    with _pool_lock:
        if _pool is not None:
            return
        from psycopg_pool import ConnectionPool
        _pool = ConnectionPool(config.DATABASE_URL, min_size=2, max_size=size, open=True, timeout=3,
                               kwargs={"autocommit": True, "row_factory": dict_row, "prepare_threshold": None},
                               configure=register_vector, name="onenas-web",
                               check=ConnectionPool.check_connection)   # the database may have restarted


class _Pooled:
    """A connection borrowed from the pool. Used like a psycopg connection: `with db.connect() as c`
    (or close()) hands it back."""
    __slots__ = ("_c", "_back")

    def __init__(self, c, back):
        self._c, self._back = c, back

    def __getattr__(self, name):
        return getattr(self._c, name)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if self._back is not None:
            back, self._back = self._back, None
            back(self._c)

    def __del__(self):
        # Some code opens a connection and lets it go out of scope instead of closing it (a
        # plain connection closes itself then); hand a borrowed one back the same way.
        try:
            self.close()
        except Exception:
            pass


def connect() -> Any:          # a psycopg connection (dict rows), or one borrowed from the pool
    if _pool_wanted and _pool is None:
        try:
            use_pool()
        except Exception:
            pass
    p = _pool
    if p is not None:
        try:
            return _Pooled(p.getconn(), p.putconn)
        except Exception:                # pool busy or the database restarted: a connection of its own
            pass
    return _open()


def reconnect(conn=None) -> Any:
    """For the loops in the background: a connection in place of the one that failed (or a first one), as soon as there's a
    database to connect to. It's away for a moment when it's started again, or when a backup is put in its place. A loop
    that ended over that left its work undone until OneNAS was restarted: nothing else starts its thread again."""
    try:
        if conn is not None:
            conn.close()
    except Exception:
        pass
    said = False
    while True:
        try:
            return connect()
        except Exception as e:
            if not said:
                log.warning("the database can't be reached (%s); trying until it can", e)
                said = True
            time.sleep(5)


def get_state(conn, key, default=None):
    row = conn.execute("SELECT value FROM state WHERE key = %s", (key,)).fetchone()
    return row["value"] if row else default


def set_state(conn, key, value):
    """Save a value. The same value again writes nothing: loops call this all day, and each write wakes the disk."""
    v = None if value is None else str(value)
    conn.execute(
        "INSERT INTO state (key, value) SELECT %(k)s::text, %(v)s::text "
        "WHERE NOT EXISTS (SELECT 1 FROM state WHERE key = %(k)s AND value IS NOT DISTINCT FROM %(v)s::text) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", {"k": key, "v": v})
