import secrets
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pgvector.psycopg import register_vector

from . import config


PLACEHOLDER_PASSWORDS = {"change-me", "changeme", "password"}


def check_password():
    """Refuse to run with the example database password from .env.example."""
    from urllib.parse import urlsplit, unquote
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
        # Settings saved under their names from before 0.1.0 (when the code was called "hub")
        for old, new in (("hub_password_hash", "password_hash"), ("hub_url", "onenas_url")):
            conn.execute("INSERT INTO settings (key, value, updated_at) SELECT %s, value, updated_at FROM settings "
                         "WHERE key = %s ON CONFLICT (key) DO NOTHING", (new, old))
            conn.execute("DELETE FROM settings WHERE key = %s", (old,))


def connect():
    conn = psycopg.connect(config.DATABASE_URL, autocommit=True, row_factory=dict_row)
    register_vector(conn)
    return conn


def get_state(conn, key, default=None):
    row = conn.execute("SELECT value FROM state WHERE key = %s", (key,)).fetchone()
    return row["value"] if row else default


def set_state(conn, key, value):
    conn.execute(
        "INSERT INTO state (key, value) VALUES (%s, %s) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
        (key, None if value is None else str(value)),
    )
