"""Rename many files at once from a pattern like "{date} {from} {type}", with a preview first.

Files stay in their folders; only the name changes, and the extension is always kept. Every rename
is a move in History, all with one batch id, so the whole rename can be undone in one go."""
import os
import posixpath
import re
import time
import uuid
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request

from . import accounts, activity, config, db, livephoto, organize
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
    rows = c.execute(f"""SELECT id, path, name, ext, title, correspondent, doc_type, amount, doc_date, mtime, sensitive, {livephoto.KNOWN}
                         FROM items WHERE id = ANY(%s)""", (ids,)).fetchall()
    order = {i: k for k, i in enumerate(ids)}
    rows.sort(key=lambda r: order[r["id"]])
    names = livephoto.Names(c, rows)
    rows.sort(key=lambda r: r["id"] in names.photo)         # the clip of a Live Photo comes after its photo
    taken: set[str] = set()
    out: dict[int, dict] = {}
    for n, it in enumerate(rows, start=start):
        ext = os.path.splitext(it["name"])[1]
        row = out[it["id"]] = {"id": it["id"], "from": it["path"], "to": None, "error": None}
        if it["id"] in names.photo:             # and gets the name that this one got: for {n}, too, the two are one
            its = out[names.photo[it["id"]]]
            row["error"] = its["error"]
            if its["to"]:
                row["to"], row["same"] = posixpath.splitext(its["to"])[0] + ext, its["same"]
        elif config.in_library(it["path"]):
            row["error"] = "part of an app library"
        elif why := accounts.why_not("organize", it["path"]):
            row["error"] = why
        else:
            stem = render(pattern, it, n)
            if not stem:
                row["error"] = "the pattern leaves nothing for this file"
            else:
                base, ends = posixpath.join(posixpath.dirname(it["path"]), stem), [ext, *names.ends.get(it["id"], [])]
                at, k = base, 2
                while any((at + e).lower() in taken for e in ends) or (at + ext != it["path"] and (
                        os.path.exists(os.path.join(config.DATA_ROOT, at + ext)) or names.anothers(it, at + ext))):
                    at = f"{base} ({k})"
                    k += 1
                taken.update((at + e).lower() for e in ends)
                names.give(it, at + ext)
                row["to"] = at + ext
                row["same"] = at + ext == it["path"]
    return [out[i] for i in ids if i in out]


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
                organize.move(c, r["from"], r["to"], item_id=r["id"], batch=batch)
            except (organize.MoveError, OSError) as e:
                skipped.append({"id": r["id"], "reason": str(e)[:200]})
                continue
            done += 1
    if done:
        activity.log("move", f"Renamed {_files(done)} in bulk", request)
    return {"done": done, "skipped": skipped, "batch": batch if done else None}


@router.post("/api/moves/batch/{batch}/undo")
def undo(batch: str, request: Request):
    r = undo_batch(batch)
    total, mine = r["done"] + len(r["skipped"]), r["mine"]
    if mine:
        some = f"{mine:,} of " if mine < total else ""
        activity.log("move", f"Undid a bulk rename or move ({some}{_files(total)})", request)
    return {"done": r["done"], "skipped": r["skipped"]}


UNDOING = 770234                # with the batch's own number: one undo of it at a time. (770232 and 770233 are organize's)


@contextmanager
def _one_at_a_time(conn, batch: str) -> Iterator[bool]:
    """Around the undo of a batch: a second one waits until the first is through, though not for hours, as nobody does
    (organize.on_its_way). False when that one still isn't. Nothing is left behind if this stops half way: the
    database lets go of the lock when the connection ends. (Review's undo of many takes turns this way for each decision.)"""
    key, until = (UNDOING, zlib.crc32(batch.encode()) % 2 ** 31), time.monotonic() + organize.TURN
    while not (mine := conn.execute("SELECT pg_try_advisory_lock(%s::int, %s::int) AS mine", key).fetchone()["mine"]) and time.monotonic() < until:
        time.sleep(0.1)
    try:
        yield mine
    finally:
        if mine:
            try:
                conn.execute("SELECT pg_advisory_unlock(%s::int, %s::int)", key)
            except Exception:               # the connection is gone, and the lock with it
                pass


def undo_batch(batch: str) -> dict[str, Any]:
    """Undo every move of one rename, newest first. One that can't be undone is skipped. (Ask's own Undo comes here
    too, and writes a line of its own in the activity log.) Pressed on two devices at once, or again because the answer
    was slow, it's one undo: what the other has put back by now is done for both, and `mine` is how many this one did."""
    if not re.fullmatch(r"[\w-]{1,80}", batch):
        raise HTTPException(400, "bad batch")
    done, mine, skipped = 0, 0, []
    with db.connect() as c:
        sc, sp = accounts.view_sql(c, "from_path", "to_path")
        moves = c.execute(f"SELECT id, from_path, to_path FROM moves WHERE batch=%s AND undone_at IS NULL{sc} ORDER BY id DESC", (batch, *sp)).fetchall()
        with _one_at_a_time(c, batch) as free:
            for m in moves:
                if why := accounts.why_not(accounts.undoing(m["from_path"], m["to_path"]), m["from_path"], m["to_path"]):
                    skipped.append({"id": m["id"], "reason": why})
                    continue
                try:
                    if not free:
                        raise organize.MoveError(organize.BUSY)
                    organize.undo(c, m["id"])
                    mine += 1
                except (organize.MoveError, OSError) as e:
                    if not c.execute("SELECT 1 FROM moves WHERE id=%s AND undone_at IS NOT NULL", (m["id"],)).fetchone():
                        skipped.append({"id": m["id"], "reason": str(e)[:200]})
                        continue
                done += 1
    return {"done": done, "skipped": skipped, "mine": mine}
