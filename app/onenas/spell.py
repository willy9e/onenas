"""Typo-tolerant search.

OneNAS keeps a list of every word that appears in your files (names, titles, summaries and the
first part of each file's text), with how many files use it. When a search finds nothing, each
word that isn't in that list is swapped for the closest word that is ("insurence" -> "insurance"),
using Postgres's built-in trigram and edit-distance functions. No extra service is needed.
"""
import logging
import re

log = logging.getLogger("onenas.spell")

BATCH = 400               # files added to the word list per step
TEXT_CHARS = 50_000       # how much of each file's text is used for the word list
WORD_RE = r"^[[:alpha:]]{3,30}$"
_TOKEN = re.compile(r'"[^"]*"|\S+')
_OPERATORS = {"or", "and", "not"}


def index_words(conn, batch=BATCH):
    """Add the words of recently changed files to the word list. Returns how many files it read."""
    since = conn.execute("SELECT value FROM state WHERE key = 'words_through'").fetchone()
    since_ts, since_id = (since["value"].split("|") if since and "|" in (since["value"] or "") else ("-infinity", "0"))
    rows = conn.execute(
        "SELECT id, updated_at FROM items WHERE (updated_at, id) > (%s::timestamptz, %s::bigint) "
        "ORDER BY updated_at, id LIMIT %s", (since_ts, since_id, batch)).fetchall()
    if not rows:
        return 0
    ids = ",".join(str(int(r["id"])) for r in rows)
    inner = ("SELECT to_tsvector('simple', coalesce(name, '') || ' ' || coalesce(title, '') || ' ' || "
             "coalesce(summary, '') || ' ' || coalesce(correspondent, '') || ' ' || "
             f"left(coalesce(text_content, ''), {TEXT_CHARS})) FROM items WHERE id IN ({ids})")
    conn.execute(
        "INSERT INTO search_words (word, ndoc) "
        "SELECT word, ndoc FROM ts_stat(%s) WHERE word ~ %s "
        "ON CONFLICT (word) DO UPDATE SET ndoc = search_words.ndoc + EXCLUDED.ndoc",
        (inner, WORD_RE))
    last = rows[-1]
    conn.execute("INSERT INTO state (key, value) VALUES ('words_through', %s) "
                 "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                 (f"{last['updated_at'].isoformat()}|{last['id']}",))
    return len(rows)


def _max_edits(n):
    return 1 if n <= 5 else 2 if n <= 9 else 3


def _fix_word(conn, w):
    lw = w.lower()
    if conn.execute("SELECT 1 FROM search_words WHERE word = %s", (lw,)).fetchone():
        return None
    row = conn.execute(
        "SELECT word, levenshtein(word, %s) AS d FROM search_words "
        "WHERE word %% %s AND abs(length(word) - length(%s)) <= %s "
        "ORDER BY levenshtein(word, %s), ndoc DESC, similarity(word, %s) DESC LIMIT 1",
        (lw, lw, lw, _max_edits(len(lw)), lw, lw)).fetchone()
    if row and row["d"] <= _max_edits(len(lw)):
        return row["word"]
    return None


def correct(conn, q):
    """The query with misspelled words fixed, or None if nothing changed."""
    conn.execute("SELECT set_limit(0.25)")
    changed, out = False, []
    for tok in _TOKEN.findall(q or ""):
        word = tok.lstrip("-")
        if (tok.startswith('"') or len(word) < 4 or word.lower() in _OPERATORS
                or not re.fullmatch(r"[^\W\d_]+", word)):
            out.append(tok)
            continue
        fix = _fix_word(conn, word)
        if fix:
            changed = True
            out.append(tok[: len(tok) - len(word)] + fix)
        else:
            out.append(tok)
    return " ".join(out) if changed else None
