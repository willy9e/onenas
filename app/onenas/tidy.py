"""Tidy names: a scan or download called scan0001.pdf, IMG_2231.jpg or document (3).pdf gets a
suggested name made from what OneNAS read in it, like "2026-03 Duke Energy bill.pdf". The new name
goes to Review like a filing suggestion: nothing is renamed until you approve it, and it can be
undone. Names that already say something are left alone, and so are photos in your photo folders.
"""
import os
import posixpath
import re

from . import config, doctypes

KINDS = ("pdf", "document", "spreadsheet", "presentation", "image", "email")
JUNK = re.compile(
    r"^(?:scan(?:ned)?|img|image|doc(?:ument)?|file|download(?:ed)?|untitled|new ?document|cam(?:scanner)?|"
    r"photo|dsc[nf]?|pxl|ocr|page|print|attachment|unnamed|export|copy|output|receipt|invoice|bill|statement)?"
    r"[\s_.-]*(?:\d[\d\s_.-]*)?$", re.I)
UUIDISH = re.compile(r"^[0-9a-f]{8,}(?:-[0-9a-f]{4,})*$", re.I)


def is_junk(name: str) -> bool:
    """A name that says nothing about what's in the file."""
    stem = os.path.splitext(name)[0].strip()
    stem = re.sub(r"\s*\(\d+\)$", "", stem)            # "document (3)"
    stem = re.sub(r"\s*copy$", "", stem, flags=re.I)
    return len(stem) < 3 or bool(JUNK.fullmatch(stem)) or bool(UUIDISH.fullmatch(stem))


def _clean(s: str, n: int = 60) -> str:
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", str(s or ""))
    return re.sub(r"\s+", " ", s).strip(" .-")[:n].strip()


def tidy_name(item: dict) -> str | None:
    """'2026-03 Duke Energy bill.pdf' from the date, sender and kind OneNAS read; None if too little is known."""
    ext = os.path.splitext(item["name"])[1].lower()
    d = item.get("doc_date")
    when = str(d)[:7] if d else ""            # a date or "2026-03-01" text: its year and month
    who = _clean(item.get("correspondent") or "", 40)
    what = _clean((item.get("doc_type") or "").replace("_", " "), 30).lower()
    if what in doctypes.VAGUE:
        what = ""
    title = _clean(item.get("title") or "", 60)
    parts = [p for p in (when, who, what) if p]
    if not who and not what:
        if not title or is_junk(title + ext):           # with its ending: a dot in "Dr. Smith referral" isn't where that begins
            return None
        parts = [p for p in (when, title) if p]
    if len(parts) < 2 and not title:
        return None
    if who and title and not what and title.lower() != who.lower() and who.lower() not in title.lower():
        parts.append(title)
    name = " ".join(parts)
    return (name + ext) if name and not is_junk(name + ext) else None


def wanted(item: dict) -> bool:
    return (config.TIDY_NAMES and item.get("kind") in KINDS and is_junk(item["name"])
            and not config.in_library(item["path"])
            and not (item.get("kind") == "image" and item.get("doc_type") in (None, "", "photo", "screenshot")))   # photos keep their camera names


def propose(conn, item: dict) -> int | None:
    """A Review suggestion to rename the file where it is. Returns its id, or None."""
    if not wanted(item):
        return None
    name = tidy_name(item)
    if not name or name == item["name"]:
        return None
    folder = posixpath.dirname(item["path"])
    target = posixpath.join(folder, name) if folder else name
    if os.path.exists(os.path.join(config.DATA_ROOT, target)):
        stem, ext = os.path.splitext(name)
        target = posixpath.join(folder, f"{stem} ({item['id']}){ext}") if folder else f"{stem} ({item['id']}){ext}"
    if conn.execute("SELECT 1 FROM suggestions WHERE item_id=%s AND (status='pending' OR (status='rejected' AND to_path=%s))",
                    (item["id"], target)).fetchone():
        return None
    row = conn.execute("INSERT INTO suggestions (item_id, from_path, to_path, reason, confidence) VALUES (%s, %s, %s, %s, %s) RETURNING id",
                       (item["id"], item["path"], target, "A tidier name, from what's in it", 0.95)).fetchone()
    return row["id"]


def backfill(conn, limit: int = 50) -> int:
    """Files read before (or without a move suggestion) whose names say nothing."""
    if not config.TIDY_NAMES:
        return 0
    rows = conn.execute("""SELECT id, path, name, kind, doc_date, correspondent, doc_type, title FROM items
                           WHERE status = 'done' AND NOT tidy_checked AND kind = ANY(%s)
                           ORDER BY id LIMIT %s""", (list(KINDS), limit)).fetchall()
    for r in rows:
        propose(conn, r)
        conn.execute("UPDATE items SET tidy_checked = true WHERE id = %s", (r["id"],))
    return len(rows)
