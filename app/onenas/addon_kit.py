"""Small helpers add-ons share: reading form fields (text, dates, money, numbers) the same way
everywhere, and finding the documents that mention something (a car's plate, a person's name)."""
import re
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import HTTPException

from . import accounts, sensitive

DOC_COLS = "id, path, name, title, ext, kind, doc_type, correspondent, amount, doc_date, expires, mtime, size"


def text(v: Any, n: int = 200) -> str:
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(v or "")).strip()[:n]


def day(v: Any, what: str = "date") -> date | None:
    if v in (None, ""):
        return None
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        raise HTTPException(400, f"{what} isn't a date (YYYY-MM-DD)")


def typed_number(v: Any) -> str:
    """A number as somebody types it, the way Python reads one: "$1,234.50", "1.234,50" and "12,50" are all understood.
    Of a comma and a point, the one that comes last stands before the cents. A comma alone does too, unless three digits
    follow it: "1,234" is a thousand and more. (The iPhone app reads what's typed there the same way: DetailsEditor.swift.)
    A ValueError when it isn't a number."""
    if isinstance(v, (int, float)):
        return repr(v)
    s = re.sub(r"[\s'\u2019]+", " ", str(v)).replace("\u2212", "-")        # some have a blank or "'" between the thousands
    beside = " " + "".join(ch for ch in s if unicodedata.category(ch) == "Sc")      # the currency's sign, on either side of it
    s = s.strip(beside)
    sign, s = ("-", s[1:]) if s[:1] == "-" else ("", s[1:] if s[:1] == "+" else s)
    s = s.strip(beside)
    commas, points = s.count(","), s.count(".")
    if commas and points:
        mark = max(",.", key=s.rfind)
    elif commas == 1:
        before, after = s.split(",")
        mark = "," if len(after) != 3 or not before.strip("0") or " " in before else ""
    else:
        mark = "." if points == 1 else ""
    whole, _, cents = s.rpartition(mark) if mark else (s, "", "")
    # What's before the cents is by the thousand then: "12,50," is a slip of the finger, not 1250, and "12'50" or "12€50"
    # is twelve and a half where that's written. India has them by two after the first three: "1,00,000".
    first, *more = re.split("[,. ]", whole)
    if more and not (1 <= len(first) <= 3 and all(len(g) in (2, 3) for g in more[:-1]) and len(more[-1]) == 3):
        raise ValueError("not a number")
    whole = first + "".join(more)
    if not (whole + cents).isdecimal():
        raise ValueError("not a number")
    return f"{sign}{whole or 0}" + (f".{cents}" if cents else "")


def money(v: Any, what: str = "amount") -> Decimal | None:
    if v in (None, ""):
        return None
    try:
        d = Decimal(typed_number(v))
    except (ValueError, InvalidOperation):
        raise HTTPException(400, f"{what} isn't an amount")
    if abs(d) >= Decimal("1e10"):
        raise HTTPException(400, f"{what} is too large")
    return d.quantize(Decimal("0.01"))


def number(v: Any, what: str = "number", lo: float = 0, hi: float = 1e9, whole: bool = True) -> Any:
    if v in (None, ""):
        return None
    try:
        x = float(typed_number(v))
    except ValueError:
        raise HTTPException(400, f"{what} isn't a number")
    if not lo <= x <= hi:
        raise HTTPException(400, f"{what} is out of range")
    return int(round(x)) if whole else x


def words(v: Any, n: int = 20) -> list[str]:
    """A comma or newline separated list as clean words (keywords, tags)."""
    raw = v if isinstance(v, list) else re.split(r"[,\n]", str(v or ""))
    return [w for w in (text(x, 80) for x in raw) if len(w) >= 2][:n]


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def seen_sql(col: str) -> tuple[str, list[Any]]:
    """SQL (and parameters) that leaves out the rows that point, by this column, to a file in somebody else's private
    folder or to a picture this account hides. When that file is gone they're still for those who could see it: where it
    was is kept (gone_files, for each table whose schema asks for that). A folder that's locked by now is the owner's
    alone, and so is what was made of the files in it."""
    sc, sp = accounts.scope_sql("f.path")
    sc += sensitive.sql("f.")
    if not sc:
        return "", []
    shut = "" if accounts.is_owner() else """ OR EXISTS (SELECT 1 FROM state s, jsonb_array_elements_text(nullif(s.value, '')::jsonb) l
                                                         WHERE s.key = 'locked_folders' AND starts_with(f.path, l || '/'))"""
    return (f""" AND NOT EXISTS (SELECT 1 FROM items f WHERE f.id = {col} AND NOT (true{sc}))
                 AND NOT EXISTS (SELECT 1 FROM gone_files f WHERE f.item_id = {col} AND (NOT (true{sc}){shut})
                                                              AND NOT EXISTS (SELECT 1 FROM items i WHERE i.id = f.item_id))""", [*sp, *sp])


def without_unseen(conn, rows: list[dict[str, Any]], col: str = "item_id") -> list[dict[str, Any]]:
    """These rows, without the number of a file that this account may not see: somebody's private paper, or a picture it
    hides. The rest of the row stays. (The number of a file that isn't there stays: one in the Trash gets it back.)"""
    ids = [r[col] for r in rows if r.get(col)]
    if ids:
        there = {r["id"] for r in conn.execute("SELECT id FROM items WHERE id = ANY(%s)", (ids,))} - set(accounts.seen(conn, ids))
        for r in rows:
            if r.get(col) in there:
                r[col] = None
    return rows


def mentioning(conn, terms: list[str], limit: int = 200, extra: str = "", args: tuple = ()) -> list[dict[str, Any]]:
    """Documents whose name, title, sender or text mention any of the terms (3+ letters each),
    newest first, within what this account may see (without the pictures it hides)."""
    terms = [t for t in terms if len(t.strip()) >= 3]
    if not terms:
        return []
    sc, sp = accounts.scope_sql()
    sc += sensitive.sql()               # nor a sensitive picture, for an account that hides those
    likes = " OR ".join("(name ILIKE %s OR title ILIKE %s OR correspondent ILIKE %s OR left(text_content, 20000) ILIKE %s)" for _ in terms)
    params: list[Any] = []
    for t in terms:
        p = "%" + _esc(t.strip()) + "%"
        params += [p, p, p, p]
    return conn.execute(f"""SELECT {DOC_COLS} FROM items WHERE ({likes}) AND path NOT LIKE '\\_to\\_delete/%%'{sc}{extra}
                            ORDER BY coalesce(doc_date, mtime::date) DESC NULLS LAST LIMIT %s""",
                        (*params, *sp, *args, limit)).fetchall()
