"""Rename many files at once from a pattern like "{date} {from} {type}", with a preview first.

Files stay in their folders; only the name changes, and the extension is always kept. Every rename
is a move in History, all with one batch id, so the whole rename can be undone in one go."""
import os
import posixpath
import re
import uuid
from datetime import datetime

from fastapi import APIRouter, Body, HTTPException, Request

from . import accounts, activity, config, db, organize
from .routes.common import _id

router = APIRouter()
MAX_FILES = 2000
TOKEN = re.compile(r"\{(\w+)(?::(\d{1,2}))?\}")
TOKENS = {"name": "the current name", "date": "document date (or file date), 2026-12-14", "year": "year", "month": "month, 12",
          "title": "title the AI found", "from": "sender", "type": "document type", "amount": "amount, 84.20",
          "folder": "the folder it's in", "n": "counter: {n} or {n:3} for 001"}
BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


def _date(it):
    d = it.get("doc_date") or (it["mtime"].date() if it.get("mtime") else None)
    return d


def render(pattern, it, n):
    """The new name (without extension) for one file, or "" when nothing is left of it."""
    d = _date(it)
    stem = os.path.splitext(it["name"])[0]

    def val(m):
        k, w = m.group(1), m.group(2)
        v = {"name": stem, "date": d.isoformat() if d else "", "year": str(d.year) if d else "",
             "month": f"{d.month:02d}" if d else "", "title": it.get("title") or "", "from": it.get("correspondent") or "",
             "type": it.get("doc_type") or "", "amount": "" if it.get("amount") is None else f"{float(it['amount']):.2f}",
             "folder": posixpath.basename(posixpath.dirname(it["path"])), "n": str(n).zfill(int(w)) if w else str(n)}.get(k)
        return m.group(0) if v is None else v
    out = TOKEN.sub(val, pattern)
    out = re.sub(r"\s*:\s*", " - ", out)          # "Tenant: J. Smith" reads best as "Tenant - J. Smith"
    out = BAD.sub("-", out)
    # tidy what empty tokens leave behind: "2026-12-14  - statement" -> "2026-12-14 - statement"
    out = re.sub(r"\s+", " ", out)
    out = re.sub(r"(\s*[-_.,]\s*){2,}", lambda m: " - " if "-" in m.group(0) else m.group(0).strip()[0] + " ", out)
    out = re.sub(r"^[\s\-_.,]+|[\s\-_.,]+$", "", out)
    return organize.cut(out[:180], 200).rstrip(" .")          # 200 bytes: the ending and a (2) come on top


def plan(c, ids, pattern, start=1):
    if not isinstance(ids, list) or not ids or len(ids) > MAX_FILES or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
        raise HTTPException(400, f"pick 1 to {MAX_FILES} files")
    pattern = str(pattern or "").strip()
    if not pattern or len(pattern) > 200:
        raise HTTPException(400, "write a pattern, like {date} {from} {type}")
    for k, _ in TOKEN.findall(pattern):
        if k not in TOKENS:
            raise HTTPException(400, f"unknown {{{k}}}; use " + ", ".join("{" + t + "}" for t in TOKENS))
    ids = accounts.seen(c, ids)
    rows = c.execute("""SELECT id, path, name, ext, title, correspondent, doc_type, amount, doc_date, mtime FROM items
                        WHERE id = ANY(%s)""", (ids,)).fetchall()
    order = {i: k for k, i in enumerate(ids)}
    rows.sort(key=lambda r: order[r["id"]])
    taken, out = set(), []
    for n, it in enumerate(rows, start=start):
        ext = os.path.splitext(it["name"])[1]
        row = {"id": it["id"], "from": it["path"], "to": None, "error": None}
        if config.in_library(it["path"]):
            row["error"] = "part of an app library"
        else:
            stem = render(pattern, it, n)
            if not stem:
                row["error"] = "the pattern leaves nothing for this file"
            else:
                folder = posixpath.dirname(it["path"])
                to = posixpath.join(folder, stem + ext)
                k = 2
                while to.lower() in taken or (to != it["path"] and os.path.exists(os.path.join(config.DATA_ROOT, to))):
                    to = posixpath.join(folder, f"{stem} ({k}){ext}")
                    k += 1
                taken.add(to.lower())
                row["to"] = to
                row["same"] = to == it["path"]
        out.append(row)
    return out


@router.post("/api/rename/preview")
def preview(body: dict = Body(...)):
    with db.connect() as c:
        rows = plan(c, body.get("ids"), body.get("pattern"), _id(body, "start", "the number to count from", 1))
    return {"rows": rows, "changes": sum(1 for r in rows if r["to"] and not r.get("same")), "tokens": TOKENS}


def _files(n):
    return f"{n:,} file{'s' if n != 1 else ''}"


@router.post("/api/rename/apply")
def apply(request: Request, body: dict = Body(...)):
    batch = "rename-" + datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    done, skipped = 0, []
    with db.connect() as c:
        for r in plan(c, body.get("ids"), body.get("pattern"), _id(body, "start", "the number to count from", 1)):
            if r["error"] or r.get("same"):
                if r["error"]:
                    skipped.append({"id": r["id"], "reason": r["error"]})
                continue
            try:
                final = organize._move(r["from"], r["to"])
            except (organize.MoveError, OSError) as e:
                skipped.append({"id": r["id"], "reason": str(e)[:200]})
                continue
            c.execute("UPDATE items SET path=%s, name=%s, seen_at=now(), updated_at=now() WHERE id=%s",
                      (final, posixpath.basename(final), r["id"]))
            c.execute("INSERT INTO moves (item_id, from_path, to_path, batch) VALUES (%s, %s, %s, %s)",
                      (r["id"], r["from"], final, batch))
            done += 1
    if done:
        activity.log("move", f"Renamed {_files(done)} in bulk", request)
    return {"done": done, "skipped": skipped, "batch": batch if done else None}


@router.post("/api/moves/batch/{batch}/undo")
def undo(batch: str, request: Request):
    r = undo_batch(batch)
    done, left = r["done"], len(r["skipped"])
    if done:
        some = f"{done:,} of " if left else ""
        activity.log("move", f"Undid a bulk rename or move ({some}{_files(done + left)})", request)
    return r


def undo_batch(batch: str):
    """Undo every move of one rename, newest first. One that can't be undone is skipped. (Ask's own Undo comes here
    too, and writes a line of its own in the activity log.)"""
    if not re.fullmatch(r"[\w-]{1,80}", batch):
        raise HTTPException(400, "bad batch")
    done, skipped = 0, []
    with db.connect() as c:
        sc, sp = accounts.view_sql(c, "from_path", "to_path")
        for m in c.execute(f"SELECT id FROM moves WHERE batch=%s AND undone_at IS NULL{sc} ORDER BY id DESC", (batch, *sp)).fetchall():
            try:
                organize.undo(c, m["id"])
                done += 1
            except (organize.MoveError, OSError) as e:
                skipped.append({"id": m["id"], "reason": str(e)[:200]})
    return {"done": done, "skipped": skipped}
