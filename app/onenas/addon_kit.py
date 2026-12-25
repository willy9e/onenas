"""Small helpers add-ons share: reading form fields (text, dates, money, numbers) the same way
everywhere, and finding the documents that mention something (a car's plate, a person's name)."""
import re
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


def money(v: Any, what: str = "amount") -> Decimal | None:
    if v in (None, ""):
        return None
    s = re.sub(r"[,$\s]", "", str(v))
    try:
        d = Decimal(s)
    except InvalidOperation:
        raise HTTPException(400, f"{what} isn't an amount")
    if abs(d) >= Decimal("1e10"):
        raise HTTPException(400, f"{what} is too large")
    return d.quantize(Decimal("0.01"))


def number(v: Any, what: str = "number", lo: float = 0, hi: float = 1e9, whole: bool = True) -> Any:
    if v in (None, ""):
        return None
    try:
        x = float(re.sub(r"[,\s]", "", str(v)))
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
    folder or to a picture this account hides. One whose file is gone stays: nothing says any more where that was."""
    sc, sp = accounts.scope_sql("f.path")
    sc += sensitive.sql("f.")
    return (f" AND NOT EXISTS (SELECT 1 FROM items f WHERE f.id = {col} AND NOT (true{sc}))", sp) if sc else ("", [])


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
